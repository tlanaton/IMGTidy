"""Local backend for the IMGTidy desktop app.

The Electron app starts this process, talks to it over http://127.0.0.1,
and shuts it down on exit. Nothing is reachable from other computers.
"""
from __future__ import annotations

import base64
import collections
import io
import heapq
import json
import logging
import re
import logging.handlers
import os
import shutil
import secrets
import socket
import sys
import threading
import time
import traceback
import uuid
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse, Response

from . import __version__, cache, db, scanner, image_library
from .config import ConfigError, _deep_merge, app_dir, enabled_models, load_settings, resolve_models, save_settings
from .models import ModelManager, model_fingerprint
from .search import Hit, Searcher, allowed_video_ids, attach_rows, audio_search, browse_ids, color_search, parse_color

MAX_RESULTS = 20000
TOKEN = os.environ.get("IMGTIDY_TOKEN") or secrets.token_hex(16)

# ---------------------------------------------------------------- logging

LOG_DIR = app_dir() / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
logger = logging.getLogger("imgtidy")
logger.setLevel(logging.INFO)
_fh = logging.handlers.RotatingFileHandler(LOG_DIR / "backend.log", maxBytes=2_000_000, backupCount=3,
                                           encoding="utf-8")
_fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
logger.addHandler(_fh)


class ProgressBar:
    """Stands in for tqdm; feeds the app's progress display."""

    def __init__(self, job, total, desc):
        self.job, self.total = job, total
        with job.lock:
            job.status.update(step=desc, done=0, total=total, step_started=time.time(), step_failed=0)

    def update(self, n=1):
        with self.job.lock:
            self.job.status["done"] += n

    def set_postfix_str(self, s):
        try:
            with self.job.lock:
                self.job.status["step_failed"] = int(str(s).split()[0])
        except (ValueError, IndexError):
            pass

    def close(self):
        pass


class IndexJob(threading.Thread):
    def __init__(self, backend, folder_ids, only=None, models=None, limit=None):
        super().__init__(daemon=True, name="indexer")
        self.backend = backend
        self.folder_ids, self.only, self.models, self.limit = folder_ids, only, models, limit
        self.lock = threading.Lock()
        self.indexer = None
        self.status = {
            "running": True, "stopping": False, "started": time.time(), "finished": None,
            "folder_n": 0, "folder_total": 0, "folder": "", "step": "Starting ...",
            "done": 0, "total": 0, "step_started": time.time(), "step_failed": 0,
            "result": None, "error": None,
        }

    def stop(self):
        with self.lock:
            self.status["stopping"] = True
        if self.indexer:
            self.indexer.stop.set()

    def snapshot(self):
        with self.lock:
            s = dict(self.status)
        el = time.time() - s["step_started"]
        s["rate"] = s["done"] / el if el > 1 and s["done"] else None
        s["eta"] = (s["total"] - s["done"]) / s["rate"] if s["rate"] else None
        return s

    def _on_folder(self, n, total, folder):
        with self.lock:
            self.status.update(folder_n=n, folder_total=total, folder=folder["name"],
                               step="Checking for new clips ...", done=0, total=0)

    def run(self):
        b = self.backend
        conn = None
        try:
            settings = load_settings()
            conn = db.connect(b.paths.database)
            if self.folder_ids:
                folders = [conn.execute("SELECT * FROM folders WHERE id=?", (i,)).fetchone()
                           for i in self.folder_ids]
                folders = [f for f in folders if f]
            else:
                folders = db.all_folders(conn)
            from .indexer import Indexer
            self.indexer = Indexer(conn, b.paths, settings, log=b.log, models=b.models,
                                   progress=lambda total, desc: ProgressBar(self, total, desc),
                                   on_folder=self._on_folder)
            if self.status["stopping"]:
                self.indexer.stop.set()
            finished = self.indexer.run(folders, only=self.only, model_keys=self.models, limit=self.limit)
            self.status["result"] = "finished" if finished else "stopped"
        except ConfigError as e:
            self.status["error"] = str(e)
            b.log(f"Indexing error: {e}")
        except Exception as e:
            self.status["error"] = f"{type(e).__name__}: {e}"
            b.log("Indexing crashed:\n" + traceback.format_exc())
        finally:
            if conn:
                conn.close()
            with self.lock:
                self.status.update(running=False, finished=time.time())
            if b.searcher:
                for idx in b.searcher.indexes.values():
                    idx.loaded_at = 0  # re-check search data on next search


class Task(threading.Thread):
    """A generic background job (moving cache, measuring sizes, cleanup)."""

    def __init__(self, backend, name, fn):
        super().__init__(daemon=True, name=name)
        self.backend, self.fn = backend, fn
        self.status = {"name": name, "running": True, "messages": [], "result": None, "error": None}

    def say(self, msg):
        self.status["messages"].append(str(msg))
        self.backend.log(f"[{self.status['name']}] {msg}")

    def run(self):
        try:
            self.status["result"] = self.fn(self.say)
        except Exception as e:
            self.status["error"] = str(e) if isinstance(e, (ConfigError, LookupError)) else f"{type(e).__name__}: {e}"
            self.backend.log(traceback.format_exc())
        finally:
            self.status["running"] = False


class Backend:
    def __init__(self):
        self.log_lines = collections.deque(maxlen=3000)
        self.lock = threading.RLock()
        self.views: collections.OrderedDict[str, dict] = collections.OrderedDict()
        self.job: IndexJob | None = None
        self.task: Task | None = None
        self.settings = None
        self.paths = None
        self.error = None
        self.models = None
        self.searcher = None
        self.search_conn = None
        self.search_lock = threading.Lock()
        self._stats_cache = (0, None)
        self.reload()
        threading.Thread(target=self._housekeeping, daemon=True).start()

    # --------------------------------------------------------- basics
    def log(self, msg):
        for line in str(msg).rstrip().splitlines() or [""]:
            line = line.rstrip()
            self.log_lines.append(f"{time.strftime('%H:%M:%S')} {line}")
            logger.info(line)

    def reload(self):
        with self.lock:
            self.settings = load_settings()
            if self.models is None:
                self.models = ModelManager(self.settings, self.log)
            else:
                self.models.settings = self.settings
            try:
                self.paths = cache.get_paths(self.settings)
                self.error = None
                c = db.connect(self.paths.database)
                try:
                    db.create_schema(c)
                finally:
                    c.close()
                if self.search_conn:
                    self.search_conn.close()
                self.search_conn = db.connect(self.paths.database, shared=True)
                self.searcher = Searcher(self.search_conn, self.paths, self.settings, self.log, self.models)
                threading.Thread(target=self._warm, daemon=True).start()
            except ConfigError as e:
                self.paths = None
                self.searcher = None
                self.error = str(e)
            self.views.clear()

    def _warm(self):
        try:
            keys = resolve_models(self.settings)
        except ConfigError:
            return
        for key in keys:
            try:
                if self.paths and cache.embeddings_file(self.paths, key).exists():
                    t = time.time()
                    with self.search_lock:
                        n = len(self.searcher.index(key))
                    self.log(f"Search data ready ({key}): {n:,} clips ({time.time() - t:.1f}s)")
            except Exception as e:
                self.log(f"Could not preload {key} search data: {e}")

    def _housekeeping(self):
        while True:
            time.sleep(30)
            try:
                mins = float(self.settings["app"].get("unload_models_after_min", 10))
                idle = time.time() - self.models.last_used
                busy = self.job is not None and self.job.is_alive()
                if mins > 0 and self.models.loaded and not busy and idle > mins * 60:
                    self.log("Freeing GPU memory (search idle)")
                    self.models.unload_all()
                parent = os.environ.get("IMGTIDY_PARENT_PID")
                if parent:
                    import psutil
                    if not psutil.pid_exists(int(parent)):
                        os._exit(0)
            except Exception:
                pass

    def need_library(self):
        if self.paths is None:
            raise HTTPException(409, self.error or "Library is not set up.")

    def conn(self):
        self.need_library()
        return db.connect(self.paths.database)

    def indexing(self):
        return self.job is not None and self.job.is_alive()

    def busy_task(self):
        return self.task is not None and self.task.is_alive()

    # --------------------------------------------------------- views
    def store_view(self, mode, hits, meta):
        vid = uuid.uuid4().hex[:12]
        self.views[vid] = {"mode": mode, "hits": hits, **meta}
        while len(self.views) > 30:
            self.views.popitem(last=False)
        return vid


B: Backend | None = None


class ImageIndexJob(threading.Thread):
    """Serial, low-priority per-folder pipeline: thumbnails, metadata, then all enabled AI embeddings."""
    def __init__(self, folder_ids=None, max_images=None, profile="background", pause_editors=False, batch_size=None, low_priority=None, thumbnail_size=400, thumbnail_quality=78, cache_limit_bytes=None):
        super().__init__(daemon=True, name="image-indexer")
        self.folder_ids = list(folder_ids or [])
        self.max_images = max(1, int(max_images)) if max_images else None
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.pause_event = threading.Event()
        profiles = {"background": (1, .03, True), "balanced": (2, .005, True), "maximum": (4, 0, False)}
        if profile not in profiles:
            raise ConfigError("Invalid indexing profile.")
        self.profile = profile
        batch, self.delay, priority = profiles[profile]
        self.batch_size = max(1, min(8, int(batch_size if batch_size is not None else batch)))
        self.low_priority = priority if low_priority is None else bool(low_priority)
        self.thumbnail_size = max(160, min(800, int(thumbnail_size)))
        self.thumbnail_quality = max(45, min(95, int(thumbnail_quality)))
        self.cache_limit_bytes = None if cache_limit_bytes is None else max(0, int(cache_limit_bytes))
        self.pause_editors = bool(pause_editors)
        self.editor_check = 0.0
        self.active_editor = None
        self.status = {"running": True, "paused": False, "stopping": False,
                       "done": 0, "total": 0, "current": "", "errors": 0,
                       "folder_n": 0, "folder_total": 0, "folder": "", "step": "Preparing",
                       "started": time.time(), "finished": None, "profile": self.profile, "batch_size": self.batch_size, "pause_reason": "", "stage_done": 0, "stage_total": 0}

    def snapshot(self):
        with self.lock:
            snapshot = dict(self.status, pause_requested=self.pause_event.is_set())
            elapsed = time.monotonic() - snapshot.get("stage_started", time.monotonic())
            snapshot["images_per_second"] = snapshot.get("stage_done", 0) / max(elapsed, .001) if snapshot["running"] and not snapshot["paused"] else 0
            return snapshot

    def stop(self):
        self.stop_event.set()
        with self.lock:
            self.status["stopping"] = True

    def set_paused(self, paused):
        if paused:
            self.pause_event.set()
        else:
            self.pause_event.clear()

    def checkpoint(self):
        """Cooperative pause at safe boundaries; stop always interrupts waiting."""
        while not self.stop_event.is_set():
            if self.pause_editors and time.monotonic() >= self.editor_check:
                self.editor_check = time.monotonic() + 3
                try:
                    import psutil
                    names = {"resolve.exe", "adobe premiere pro.exe", "afterfx.exe", "resolve", "adobe premiere pro", "afterfx"}
                    self.active_editor = next((p.info["name"] for p in psutil.process_iter(["name"]) if (p.info.get("name") or "").lower() in names), None)
                except Exception:
                    self.active_editor = None
            reason = "Manually paused" if self.pause_event.is_set() else (f"Editing software running: {self.active_editor}" if self.active_editor else "")
            with self.lock:
                self.status.update(paused=bool(reason), pause_reason=reason)
            if not reason:
                return True
            self.stop_event.wait(.25)
        return False

    def run(self):
        import numpy as np
        from PIL import Image, ImageOps
        from . import person_detection as pd
        db_root = image_library_root()
        conn = image_library.connect_image_db(db_root / "images.db")
        process = None
        original_priority = None
        try:
            try:
                import psutil
                process = psutil.Process(os.getpid())
                original_priority = process.nice()
                if self.low_priority and os.name == "nt":
                    process.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
            except Exception:
                process = None

            folders = conn.execute(
                "SELECT id,name,path FROM image_folders WHERE removed=0 ORDER BY name COLLATE NOCASE"
            ).fetchall()
            if self.folder_ids:
                allowed = set(self.folder_ids)
                folders = [f for f in folders if int(f["id"]) in allowed]

            models = [
                (key, cfg) for key, cfg in (B.settings.get("models", {}) if B is not None else {}).items()
                if cfg.get("enabled", True) and cfg.get("backend") in ("open_clip", "transformers")
            ]
            # Discover new files automatically; registration alone does not scan.
            with self.lock:
                self.status.update(folder_total=len(folders), step="Scanning folders")
            online = []
            total = 0
            discovered = 0
            total_steps = 0
            fingerprints = {key: model_fingerprint(key, cfg) for key, cfg in models}
            for number, folder in enumerate(folders, 1):
                if not self.checkpoint():
                    return
                with self.lock:
                    self.status.update(folder_n=number, folder=folder["name"])
                result = image_library.scan_image_folder(conn, folder["id"])
                if result.offline:
                    with self.lock:
                        self.status["errors"] += 1
                    continue
                discovered += result.discovered
                conditions = ["i.indexed_at IS NULL", "i.dominant_rgb IS NULL"]
                args = [folder["id"]]
                for key, fingerprint in fingerprints.items():
                    conditions.append("NOT EXISTS (SELECT 1 FROM image_embeddings e WHERE e.image_id=i.id AND e.model_key=? AND e.fingerprint=?)")
                    args.extend((key, fingerprint))
                core = " OR ".join(conditions)
                # Separate detection-only work from existing thumbnail/embedding work.
                missing_person = "NOT EXISTS (SELECT 1 FROM person_measurements p WHERE p.image_id=i.id AND p.sha256=i.sha256 AND p.model=?)"
                sql = f"SELECT i.id,i.filename,({core}) AS core_needed,({missing_person}) AS person_needed FROM images i WHERE i.present=1 AND i.folder_id=? AND (({core}) OR ({missing_person})) ORDER BY i.id"
                model_args = args[1:]
                query_args = [*model_args,pd.MODEL,folder["id"],*model_args,pd.MODEL]
                if self.max_images is not None:
                    sql += " LIMIT ?"
                    query_args.append(self.max_images)
                work = conn.execute(sql, query_args).fetchall()
                if work:
                    rows = [r for r in work if r["core_needed"]]
                    people = [r for r in work if r["person_needed"] or r["core_needed"]]
                    online.append((number, folder, rows, people, len(work)))
                    total += len(work)
                    total_steps += len(rows)*(1+len(models))+len(people)
            with self.lock:
                self.status.update(total=total_steps, image_total=total,
                                   discovered=discovered, folder_n=0,
                                   skipped_folders=len(folders)-len(online))
            completed_images = 0
            for folder_n, folder, rows, people, work_count in online:
                if not self.checkpoint():
                    break
                folder_id = int(folder["id"])
                folder_name = str(folder["name"])
                with self.lock:
                    self.status.update(folder_n=folder_n, folder=folder_name, step="Creating thumbnails and metadata")

                with self.lock:
                    self.status.update(stage_done=0, stage_total=len(rows), stage_started=time.monotonic(), image_done=completed_images)
                # Finish the complete thumbnail/hash/metadata stage for this folder first.
                for row in rows:
                    if not self.checkpoint():
                        break
                    image_id, name = int(row["id"]), str(row["filename"])
                    with self.lock:
                        self.status["current"] = name
                    indexed = None
                    try:
                        indexed = conn.execute("SELECT indexed_at,dominant_rgb FROM images WHERE id=?", (image_id,)).fetchone()
                        if not indexed or indexed["indexed_at"] is None or indexed["dominant_rgb"] is None:
                            image_library.index_image(conn, image_id, db_root / "thumbnails", self.thumbnail_size, self.thumbnail_quality)
                        image_library.clear_image_failure(conn, image_id, "thumbnail")
                    except Exception as exc:
                        image_library.record_image_failure(conn, image_id, "thumbnail", f"{type(exc).__name__}: {exc}")
                        with self.lock:
                            self.status["errors"] += 1
                        B.log(f"Image indexing skipped {name}: {type(exc).__name__}: {exc}")
                    finally:
                        with self.lock:
                            self.status["done"] += 1
                            self.status["stage_done"] += 1

                    if not indexed or indexed["indexed_at"] is None or indexed["dominant_rgb"] is None:
                        self.stop_event.wait(self.delay)

                if not self.checkpoint():
                    break

                # Then complete each enabled AI model for this folder before moving on.
                for model_key, cfg in (models if rows else []):
                    if not self.checkpoint():
                        break
                    with self.lock:
                        self.status.update(step=f"Building {cfg.get('label', model_key)} embeddings", stage_done=0, stage_total=len(rows), stage_started=time.monotonic())
                    try:
                        with B.models.lock:
                            embedder = B.models.embedder(model_key)
                            fingerprint = embedder.fingerprint
                        # Use only the worklist identified during discovery.
                        pending = []
                        for item in rows:
                            pending.append(conn.execute(
                                "SELECT i.id,i.filename,i.thumbnail,f.path AS folder_path FROM images i JOIN image_folders f ON f.id=i.folder_id WHERE i.id=?", (item["id"],)
                            ).fetchone())
                        with self.lock:
                            self.status.update(stage_done=0, stage_total=len(pending), stage_started=time.monotonic())
                        batch = []
                        pixels = 0
                        def finish(n):
                            with self.lock:
                                self.status["done"] += n
                                self.status["stage_done"] += n

                        def failure(image_id, name, exc):
                            image_library.record_image_failure(conn, image_id, f"ai:{model_key}", f"{type(exc).__name__}: {exc}")
                            with self.lock:
                                self.status["errors"] += 1
                            B.log(f"AI image embedding skipped {name} ({model_key}): {type(exc).__name__}: {exc}")
                        def encode(group):
                            if not group: return
                            try:
                                with B.models.lock:
                                    current = B.models.embedder(model_key)
                                    vectors = current.encode_images([x[2] for x in group])
                                if len(vectors) != len(group):
                                    raise ValueError("Unexpected embedding batch length")
                            except Exception as exc:
                                if len(group) > 1:
                                    for item in group: encode([item])
                                else:
                                    failure(group[0][0], group[0][1], exc)
                                    finish(1)
                                return
                            for (image_id, name, image), vector in zip(group, vectors):
                                try:
                                    vector = np.asarray(vector, dtype=np.float16)
                                    conn.execute("INSERT OR REPLACE INTO image_embeddings(image_id,model_key,fingerprint,dim,vector,created_at) VALUES(?,?,?,?,?,?)", (image_id, model_key, fingerprint, int(vector.size), vector.tobytes(), time.time()))
                                    conn.commit()
                                    image_library.clear_image_failure(conn, image_id, f"ai:{model_key}")
                                except Exception as exc:
                                    failure(image_id, name, exc)
                                finally:
                                    finish(1)
                        def flush():
                            nonlocal batch, pixels
                            encode(batch)
                            for _, _, im in batch: im.close()
                            batch = []
                            pixels = 0
                            self.stop_event.wait(self.delay)
                        for row in pending:
                            if not self.checkpoint(): break
                            image_id, name = int(row["id"]), str(row["filename"])
                            with self.lock:
                                self.status["current"] = name
                            try:
                                if not row["thumbnail"] or conn.execute("SELECT 1 FROM image_embeddings WHERE image_id=? AND model_key=? AND fingerprint=?", (image_id, model_key, fingerprint)).fetchone():
                                    finish(1)
                                    continue
                                source = Path(row["folder_path"]) / name
                                with image_library.open_image(source) as opened:
                                    # Bound decoded batch size, including square-padding overhead.
                                    area = max(opened.size)**2
                                    if batch and pixels + area > 16_000_000:
                                        flush()
                                        if not self.checkpoint(): break
                                    image = ImageOps.exif_transpose(opened).convert("RGB")
                                batch.append((image_id, name, image)); pixels += area
                                if len(batch) >= self.batch_size or pixels >= 16_000_000:
                                    flush()
                            except Exception as exc:
                                failure(image_id, name, exc)
                                finish(1)
                        if batch:
                            if self.checkpoint(): flush()
                            else:
                                for _, _, im in batch: im.close()
                    except Exception as exc:
                        if B is not None: B.log(f"AI image model {model_key} unavailable: {type(exc).__name__}: {exc}")
                        with self.lock:
                            self.status["errors"] += 1
                        # Count this model's remaining images as skipped so progress can finish.
                        with self.lock:
                            self.status["done"] += max(0, len(rows) - self.status.get("stage_done", 0))

                if not self.checkpoint():
                    break
                if people:
                    self.analyse_people(conn, db_root, people)
                if not self.checkpoint():
                    break
                completed_images += work_count
                with self.lock:
                    self.status["image_done"] = completed_images
            # Opt-in maintenance only after a successful full indexing run.
            if (self.cache_limit_bytes is not None and self.max_images is None
                    and not self.stop_event.is_set() and not self.status.get("errors")
                    and not (image_ai_job and image_ai_job.is_alive())):
                with self.lock:
                    self.status.update(step="Maintaining preview cache", stage_done=0, stage_total=0)
                try:
                    with _thumbnail_repair_lock:
                        result = image_library.trim_preview_cache(conn, db_root, self.cache_limit_bytes)
                    with self.lock:
                        self.status["cache_trim"] = result
                except Exception as exc:
                    with self.lock:
                        self.status["cache_trim_error"] = str(exc)
        except Exception as exc:
            if B is not None: B.log(f"Image indexing failed: {type(exc).__name__}: {exc}")
            with self.lock:
                self.status["error"] = str(exc)
        finally:
            conn.close()
            if process is not None and original_priority is not None:
                try:
                    process.nice(original_priority)
                except Exception:
                    pass
            with self.lock:
                self.status.update(running=False, paused=False, pause_reason="", finished=time.time(), current="", step="Stopped" if self.stop_event.is_set() else "Complete")
                if not self.stop_event.is_set() and not self.status.get("error"):
                    self.status["folder_n"] = self.status["folder_total"]


    def analyse_people(self, conn, root, rows):
        from . import person_detection as pd
        from PIL import Image, ImageOps
        batch_size = {"background": 8, "balanced": 32, "maximum": 64}[self.profile]
        with self.lock:
            self.status.update(step="Analysing people", stage_done=0, stage_total=len(rows), stage_started=time.monotonic())
        def failed(row, exc):
            image_library.record_image_failure(conn, row["id"], "person", str(exc))
            with self.lock: self.status["errors"] += 1
        for start in range(0, len(rows), batch_size):
            if not self.checkpoint(): break
            chunk = rows[start:start+batch_size]
            valid, images = [], []
            try:
                for item in chunk:
                    row = conn.execute("SELECT i.*,f.path AS folder_path FROM images i JOIN image_folders f ON f.id=i.folder_id WHERE i.id=? AND i.present=1 AND f.removed=0", (item["id"],)).fetchone()
                    if not row or not row["sha256"] or not row["thumbnail"]: continue
                    if conn.execute("SELECT 1 FROM person_measurements WHERE image_id=? AND sha256=? AND model=?", (row["id"],row["sha256"],pd.MODEL)).fetchone(): continue
                    try:
                        path = safe_cached_preview(conn, root, row["id"], row["thumbnail"])
                        if path is None: raise ValueError("Invalid preview path")
                        # Trimmed or unreadable cache: use a transient resized original, never write it.
                        try:
                            with Image.open(path) as im: preview = im.convert("RGB")
                        except (OSError, ValueError):
                            folder = Path(row["folder_path"]).resolve()
                            source = (folder / row["filename"]).resolve()
                            if folder not in source.parents: raise ValueError("Original outside folder")
                            stat = source.stat()
                            if stat.st_size != row["size"] or abs(stat.st_mtime-row["mtime"]) >= 1: raise ValueError("Original changed; re-index")
                            with image_library.open_image(source) as im:
                                preview = ImageOps.exif_transpose(im).convert("RGB")
                                preview.thumbnail((self.thumbnail_size,self.thumbnail_size))
                        valid.append(row); images.append(preview)
                    except Exception as exc: failed(row, exc)
                if images:
                    with B.models.lock:
                        values, device = pd.detect(images)
                    if len(values) != len(valid): raise ValueError("Unexpected person detection output count")
                    conn.executemany("INSERT OR REPLACE INTO person_measurements VALUES(?,?,?,?,?)", [(r["id"],r["sha256"],pd.MODEL,*v) for r,v in zip(valid,values)])
                    conn.executemany("DELETE FROM image_failures WHERE image_id=? AND stage='person'", [(r["id"],) for r in valid])
                    conn.commit()
            except Exception as exc:
                # Stop the job on detector failure instead of retrying a failed download for every batch.
                conn.rollback()
                for row in valid: failed(row, exc)
                raise RuntimeError(f"Person detection unavailable: {exc}") from exc
            finally:
                for im in images: im.close()
            with self.lock:
                self.status["done"] += len(chunk)
                self.status["stage_done"] += len(chunk)
                self.status["image_done"] += len(chunk)
            self.stop_event.wait(self.delay)


class ImageEmbeddingJob(threading.Thread):
    """Opt-in, low-priority local image embedding builder."""
    def __init__(self, model_key=None):
        super().__init__(daemon=True, name="image-ai-indexer")
        self.model_key = model_key or B.settings.get("default_model", "openclip")
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.status = {"running": True, "done": 0, "total": 0, "errors": 0, "current": "", "finished": None}

    def snapshot(self):
        with self.lock: return dict(self.status)

    def stop(self): self.stop_event.set()

    def run(self):
        import numpy as np
        from PIL import Image, ImageOps
        root = image_library_root()
        conn = image_library.connect_image_db(root / "images.db")
        proc = None; old = None
        try:
            try:
                import psutil
                proc = psutil.Process(os.getpid()); old = proc.nice()
                proc.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 10)
            except Exception: proc = None
            cfg = B.settings["models"].get(self.model_key)
            if not cfg or not cfg.get("enabled", True): raise ConfigError(f"AI model '{self.model_key}' is not enabled.")
            embedder = B.models.embedder(self.model_key)
            fingerprint = embedder.fingerprint
            rows = conn.execute("SELECT i.id,i.filename,f.path AS folder_path FROM images i JOIN image_folders f ON f.id=i.folder_id WHERE i.present=1 AND i.thumbnail IS NOT NULL AND NOT EXISTS (SELECT 1 FROM image_embeddings e WHERE e.image_id=i.id AND e.model_key=? AND e.fingerprint=?) ORDER BY i.id", (self.model_key,fingerprint)).fetchall()
            with self.lock: self.status["total"] = len(rows)
            for row in rows:
                if self.stop_event.is_set(): break
                name = row["filename"]
                with self.lock: self.status["current"] = name
                try:
                    path = Path(row["folder_path"]) / name
                    with image_library.open_image(path) as im:
                        try: im.seek(0)
                        except EOFError: pass
                        img = ImageOps.exif_transpose(im).convert("RGB")
                        vec = embedder.encode_images([img])[0]
                    vec = np.asarray(vec, dtype=np.float16)
                    conn.execute("INSERT OR REPLACE INTO image_embeddings(image_id,model_key,fingerprint,dim,vector,created_at) VALUES(?,?,?,?,?,?)", (int(row["id"]),self.model_key,fingerprint,int(vec.size),vec.tobytes(),time.time()))
                    conn.commit()
                except Exception as exc:
                    with self.lock: self.status["errors"] += 1
                    B.log(f"AI image embedding skipped {name}: {type(exc).__name__}: {exc}")
                with self.lock: self.status["done"] += 1
                time.sleep(0.03)
        except Exception as exc:
            B.log(f"AI image indexing failed: {type(exc).__name__}: {exc}")
            with self.lock: self.status["error"] = str(exc)
        finally:
            conn.close()
            if proc is not None and old is not None:
                try: proc.nice(old)
                except Exception: pass
            with self.lock: self.status.update(running=False, finished=time.time(), current="")


def image_library_root() -> Path:
    # Deliberately separate from TokTidy's video library/cache paths.
    settings = load_settings()
    configured = (settings.get("image_library") or {}).get("root")
    # New libraries live beside the IMGTidy installation (including portable
    # installs on another drive), not unconditionally under the Windows C: profile.
    default_base = Path(os.environ.get("IMGTIDY_DATA_ROOT", str(app_dir() / "IMGTidy Data")))
    if configured:
        root = Path(configured).expanduser()
    else:
        root = default_base / "Image Library"
        # Preserve libraries created by earlier builds under %APPDATA% rather
        # than silently switching to an empty folder. Users can move them with
        # the per-location controls in Settings when ready.
        legacy_root = app_dir() / "image-library"
        if (legacy_root / "images.db").is_file() and not (root / "images.db").exists():
            root = legacy_root
    root.mkdir(parents=True, exist_ok=True)
    return root


image_job: ImageIndexJob | None = None
image_ai_job: ImageEmbeddingJob | None = None
# Serialize job starts and destructive library operations.
image_mutation_lock = threading.RLock()
def serialized_image_mutation(fn):
    from functools import wraps
    @wraps(fn)
    def guarded(*args, **kwargs):
        with image_mutation_lock:
            return fn(*args, **kwargs)
    return guarded

def require_idle_image_jobs():
    if (image_job and image_job.is_alive()) or (image_ai_job and image_ai_job.is_alive()):
        raise ConfigError("Stop image indexing before removing folders, deleting or cleaning up images.")

def safe_cached_preview(conn, root, image_id, stored):
    if not stored: return None
    cache = Path(root).resolve() / "thumbnails"
    expected = cache / f"{image_id // 1000:04d}" / f"{image_id}.webp"
    if Path(stored) != expected or expected.resolve() != expected: return None
    for row in conn.execute("SELECT path FROM image_folders"):
        folder = Path(row[0]).resolve()
        if folder == cache or folder in cache.parents or cache in folder.parents: return None
    return expected

app = FastAPI(title="IMGTidy", version=__version__)
app.add_middleware(CORSMiddleware, allow_origins=["null"], allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def check_token(request: Request, call_next):
    if request.method != "OPTIONS" and request.url.path.startswith("/api/"):
        if not secrets.compare_digest(request.headers.get("x-imgtidy-token", "").encode("utf-8"), TOKEN.encode("utf-8")):
            return JSONResponse({"detail": "bad token"}, status_code=403)
    return await call_next(request)


@app.exception_handler(ConfigError)
async def config_error(request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=400)


@app.exception_handler(LookupError)
async def lookup_error(request, exc):
    if isinstance(exc, KeyError):
        B.log(traceback.format_exc())
        return JSONResponse({"detail": f"Internal error: {exc!r}"}, status_code=500)
    return JSONResponse({"detail": str(exc)}, status_code=400)


@app.exception_handler(Exception)
async def any_error(request, exc):
    B.log(f"Error in {request.url.path}:\n{traceback.format_exc()}")
    return JSONResponse({"detail": f"{type(exc).__name__}: {exc}"}, status_code=500)


# ---------------------------------------------------------------- state / setup

@app.get("/api/state")
def state():
    return {
        "version": __version__,
        "ready": B.paths is not None,
        "error": B.error,
        "paths": {p: str(B.paths.part(p)) for p in cache.ALL_PARTS} if B.paths else B.settings["paths"],
        "models": {k: {"label": m.get("label", k), "enabled": bool(m.get("enabled"))}
                   for k, m in B.settings["models"].items()},
        "default_model": B.settings.get("default_model"),
        "transcription": bool(B.settings["transcription"].get("enabled")),
        "app": B.settings["app"],
        "indexing": B.indexing(),
    }


@app.post("/api/setup/init")
def setup_init(p: dict = Body(...)):
    if not p.get("cache"):
        raise ConfigError("Choose a folder for the cache.")
    cache.init_cache(Path(p["cache"]), force=bool(p.get("force")))
    B.reload()
    B.log(f"Library created in {p['cache']}")
    return state()


@app.post("/api/cache/relink")
def cache_relink(p: dict = Body(...)):
    if B.indexing():
        raise ConfigError("Stop indexing first.")
    dest = cache.relink_cache(p["part"], Path(p["path"]))
    B.reload()
    B.log(f"Relinked {p['part']} to {dest}")
    return state()


@app.post("/api/cache/move")
def cache_move(p: dict = Body(...)):
    if B.indexing() or B.busy_task():
        raise ConfigError("Wait for indexing / the current task to finish first.")
    B.need_library()

    def work(say):
        if B.search_conn:
            B.search_conn.close()
            B.search_conn = None
        try:
            dest = cache.move_cache(p["part"], Path(p["dest"]), progress=say)
            say(f"Done. {p['part']} is now at {dest}")
            return str(dest)
        finally:
            B.reload()

    B.task = Task(B, f"Move {p['part']}", work)
    B.task.start()
    return {"started": True}


@app.post("/api/cache/measure")
def cache_measure():
    B.need_library()
    if B.busy_task():
        raise ConfigError("Another task is running.")

    def work(say):
        out = {}
        for part in cache.ALL_PARTS:
            path = B.paths.part(part)
            if part == "database":
                size = sum(Path(str(path) + s).stat().st_size for s in ("", "-wal") if Path(str(path) + s).exists())
                out[part] = {"path": str(path), "files": 1, "bytes": size}
            else:
                say(f"Measuring {part} ...")
                n, size = cache.dir_size(path)
                out[part] = {"path": str(path), "files": n, "bytes": size}
        say("Done.")
        return out

    B.task = Task(B, "Measure cache", work)
    B.task.start()
    return {"started": True}


@app.post("/api/cleanup")
def cleanup():
    B.need_library()
    if B.indexing() or B.busy_task():
        raise ConfigError("Wait for indexing / the current task to finish first.")

    def work(say):
        conn = db.connect(B.paths.database)
        try:
            n = scanner.purge_missing(conn, B.paths)
            say(f"Forgot {n:,} clips that no longer exist.")
        finally:
            conn.close()
        return n

    B.task = Task(B, "Clean up", work)
    B.task.start()
    return {"started": True}


@app.get("/api/task")
def task_status():
    return B.task.status if B.task else None


# ---------------------------------------------------------------- folders

def _folder_stats(conn):
    s = B.settings
    need = [db.META, db.FRAMES, db.PREVIEW, db.ANALYSIS] + [db.embed_stage(k) for k in enabled_models(s)]
    if s["transcription"].get("enabled"):
        need.append(db.TRANSCRIBE)
    stats = {}
    for r in conn.execute("SELECT folder_id, COUNT(*) n FROM videos WHERE present=1 GROUP BY folder_id"):
        stats[r[0]] = {"clips": r[1], "indexed": 0, "failed": 0, "searchable": 0}
    q = (f"SELECT v.folder_id, COUNT(*) FROM videos v WHERE v.present=1 AND "
         f"(SELECT COUNT(*) FROM stages s WHERE s.video_id=v.id AND s.status='done' "
         f"AND s.stage IN ({','.join('?' * len(need))})) = ? GROUP BY v.folder_id")
    for fid, n in conn.execute(q, [*need, len(need)]):
        stats.setdefault(fid, {"clips": 0, "failed": 0, "searchable": 0})["indexed"] = n
    for fid, n in conn.execute(
        "SELECT v.folder_id, COUNT(DISTINCT v.id) FROM stages s JOIN videos v ON v.id=s.video_id "
        "WHERE s.status='failed' AND v.present=1 GROUP BY v.folder_id"
    ):
        stats.setdefault(fid, {"clips": 0, "indexed": 0, "searchable": 0})["failed"] = n
    try:
        search_keys = resolve_models(s)
    except ConfigError:
        search_keys = [k for k in s["models"]][:1]
    # "Both models": a clip counts as searchable once any of them has it
    embed = [db.embed_stage(k) for k in search_keys]
    for fid, n in conn.execute(
        "SELECT v.folder_id, COUNT(DISTINCT v.id) FROM stages s JOIN videos v ON v.id=s.video_id "
        f"WHERE s.stage IN ({','.join('?' * len(embed))}) AND s.status='done' AND v.present=1 GROUP BY v.folder_id",
        embed,
    ):
        stats.setdefault(fid, {"clips": 0, "indexed": 0, "failed": 0})["searchable"] = n
    return stats


@app.get("/api/folders")
def folders():
    conn = B.conn()
    try:
        stats = _folder_stats(conn)
        out = []
        for f in db.all_folders(conn):
            st = stats.get(f["id"], {})
            out.append({
                "id": f["id"], "name": f["name"], "path": f["path"], "online": bool(f["online"]),
                "scanned": f["last_scan_at"] is not None,
                "clips": st.get("clips", 0), "indexed": st.get("indexed", 0),
                "failed": st.get("failed", 0), "searchable": st.get("searchable", 0),
            })
        return out
    finally:
        conn.close()


def _scan(conn, fid):
    f = conn.execute("SELECT * FROM folders WHERE id=?", (fid,)).fetchone()
    res = scanner.scan_folder(conn, B.paths, B.settings, f)
    B.log(res.summary())
    return res


@app.post("/api/folders/add")
def folders_add(p: dict = Body(...)):
    conn = B.conn()
    added = []
    try:
        paths = list(p.get("paths") or [])
        skipped = 0
        if p.get("parent"):
            parent = Path(p["parent"])
            exts = {e.lower() for e in B.settings["video_extensions"]}
            for x in sorted(parent.iterdir(), key=lambda d: d.name.lower()):
                if not x.is_dir() or re.sub(r"[\s_\-]", "", x.name.lower()) in {"imgtidycache", "toktidycache"}:
                    continue
                try:
                    has_video = any(e.is_file() and os.path.splitext(e.name)[1].lower() in exts
                                    for e in os.scandir(x))
                except OSError:
                    has_video = False
                if has_video and not (x / cache.ID_FILENAME).exists():
                    paths.append(str(x))
                else:
                    skipped += 1
        for path in paths:
            if not Path(path).is_dir():
                continue
            fid, created = db.add_folder(conn, Path(path))
            if created:
                added.append(fid)
                if not B.indexing():
                    _scan(conn, fid)
        B.log(f"Added {len(added)} folder(s)")
        return {"added": added, "skipped": skipped}
    finally:
        conn.close()


@app.post("/api/folders/scan")
def folders_scan(p: dict = Body(default={})):
    if B.indexing():
        raise ConfigError("Indexing is running; it checks folders automatically.")
    conn = B.conn()
    try:
        ids = p.get("folder_ids") or [f["id"] for f in db.all_folders(conn)]
        return {"results": [_scan(conn, i).summary() for i in ids]}
    finally:
        conn.close()


@app.post("/api/folders/{fid}/relink")
def folder_relink(fid: int, p: dict = Body(...)):
    if B.indexing():
        raise ConfigError("Stop indexing first.")
    conn = B.conn()
    try:
        f = conn.execute("SELECT * FROM folders WHERE id=?", (fid,)).fetchone()
        res = scanner.relink_folder(conn, B.paths, B.settings, f, Path(p["path"]))
        B.log("Relinked folder: " + res.summary())
        return {"summary": res.summary()}
    finally:
        conn.close()


@app.post("/api/folders/{fid}/remove")
def folder_remove(fid: int):
    if B.indexing():
        raise ConfigError("Stop indexing first.")
    conn = B.conn()
    try:
        conn.execute("UPDATE videos SET present=0 WHERE folder_id=?", (fid,))
        scanner.purge_missing(conn, B.paths, fid)
        conn.execute("DELETE FROM folders WHERE id=?", (fid,))
        conn.commit()
        B.views.clear()
        return {"ok": True}
    finally:
        conn.close()


@app.post("/api/used/reset")
def used_reset(p: dict = Body(default={})):
    conn = B.conn()
    try:
        ids = p.get("folder_ids")
        if ids:
            n = conn.execute(
                f"UPDATE videos SET used=0, used_at=NULL WHERE used=1 AND folder_id IN ({','.join('?' * len(ids))})",
                ids).rowcount
        else:
            n = conn.execute("UPDATE videos SET used=0, used_at=NULL WHERE used=1").rowcount
        conn.commit()
        return {"cleared": n}
    finally:
        conn.close()


@app.post("/api/clips/used")
def clips_used(p: dict = Body(...)):
    conn = B.conn()
    try:
        used = 1 if p.get("used", True) else 0
        ids = [int(i) for i in p.get("ids", [])]
        conn.executemany("UPDATE videos SET used=?, used_at=? WHERE id=?",
                         [(used, time.time() if used else None, i) for i in ids])
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@app.post("/api/clips/by-paths")
def clips_by_paths(p: dict = Body(...)):
    conn = B.conn()
    try:
        out = []
        for path in p.get("paths", []):
            row = db.find_video_by_path(conn, Path(path))
            if row:
                out.append(row["id"])
        return {"ids": out}
    finally:
        conn.close()


@app.post("/api/clips/get")
def clips_get(p: dict = Body(...)):
    conn = B.conn()
    try:
        hits = [Hit(video_id=int(i), score=0.0) for i in p.get("ids", [])]
        return {"items": _clip_dicts(conn, attach_rows(conn, hits))}
    finally:
        conn.close()


# ---------------------------------------------------------------- views (browse + search)

def _folder_ids(p):
    ids = p.get("folders")
    return [int(i) for i in ids] if ids else None


@app.post("/api/view")
def make_view(p: dict = Body(...)):
    B.need_library()
    mode = p.get("mode", "browse")
    fids = _folder_ids(p)
    hide_used = bool(p.get("hide_used"))
    model = p.get("model") or B.settings.get("default_model")
    keys = resolve_models(B.settings, model) if mode in ("text", "image", "similar") else None
    t = time.time()
    note = None
    conn = B.conn()
    try:
        if mode == "browse":
            ids = browse_ids(conn, fids, hide_used, p.get("sort", "name"), bool(p.get("desc")), p.get("seed"))
            hits = ids  # plain ids; turned into Hits when a page is requested
        elif mode == "audio":
            hits = audio_search(conn, p.get("query", ""), fids, MAX_RESULTS, hide_used)
            if not B.settings["transcription"].get("enabled"):
                note = "Transcription is turned off in Settings, so only already-transcribed clips can match."
        elif mode == "color":
            hits = color_search(conn, parse_color(p.get("color", "")), fids, MAX_RESULTS, hide_used)
        else:
            s = B.searcher
            with B.search_lock:
                if mode == "text":
                    hits = s.text(keys, p.get("query", ""), fids, p.get("exclude") or (),
                                  MAX_RESULTS, hide_used, raw=True)
                elif mode == "image":
                    if p.get("image_data"):
                        from PIL import Image
                        data = p["image_data"].split(",", 1)[-1]
                        with Image.open(io.BytesIO(base64.b64decode(data))) as source:
                            img = source.copy()
                    elif p.get("image_path"):
                        img = p["image_path"]
                    else:
                        raise ConfigError("Drop or paste an image first.")
                    try:
                        hits = s.image(keys, img, fids, p.get("exclude") or (), MAX_RESULTS, hide_used, raw=True)
                    finally:
                        if p.get("image_data"):
                            img.close()
                elif mode == "similar":
                    ids = [int(i) for i in p.get("clip_ids", [])]
                    if not ids:
                        raise ConfigError("No clip chosen.")
                    hits = s.similar(keys, ids, fids, MAX_RESULTS, hide_used, raw=True)
                else:
                    raise ConfigError(f"Unknown mode {mode}")
                if mode in ("text", "image"):
                    allowed = len(allowed_video_ids(conn, fids, hide_used))
                    if len(hits) < allowed:
                        note = (f"{allowed - len(hits):,} clip(s) in this selection aren't searchable "
                                "with the chosen model yet (still being indexed).")
        took = time.time() - t
        vid = B.store_view(mode, hits, {"model": model})
        return {"view_id": vid, "total": len(hits), "took": round(took, 3), "mode": mode, "note": note}
    finally:
        conn.close()


def _clip_dicts(conn, hits):
    if not hits:
        return []
    ids = [h.video_id for h in hits]
    stages: dict[int, set] = {}
    failed: dict[int, str] = {}
    for i in range(0, len(ids), 900):
        part = ids[i:i + 900]
        for vid, stage, status, error in conn.execute(
            f"SELECT video_id, stage, status, error FROM stages WHERE "
            f"video_id IN ({','.join('?' * len(part))}) AND (status='failed' OR stage IN ('preview','frames'))",
            part):
            if status == "done":
                stages.setdefault(vid, set()).add(stage)
            else:
                failed.setdefault(vid, f"{stage}: {error}")
    out = []
    for h in hits:
        r = h.row
        st = stages.get(h.video_id, set())
        path = Path(r["folder_path"]) / r["filename"]
        fi = h.frame_idx if h.frame_idx is not None else 0
        out.append({
            "id": h.video_id,
            "filename": r["filename"],
            "path": str(path),
            "folder_id": r["folder_id"],
            "folder": r["folder_name"],
            "ext": (r["ext"] or "").lstrip("."),
            "size": r["size"],
            "duration": r["duration"],
            "width": r["width"],
            "height": r["height"],
            "fps": r["fps"],
            "has_audio": bool(r["has_audio"]) if r["has_audio"] is not None else None,
            "used": bool(r["used"]),
            "failed": failed.get(h.video_id),
            "mtime": r["mtime"],
            "preview": cache.preview_path(B.paths, h.video_id).as_uri() if "preview" in st else None,
            "poster": cache.frame_path(B.paths, h.video_id, fi).as_uri() if "frames" in st else None,
            "icon": str(cache.frame_path(B.paths, h.video_id, 0)) if "frames" in st else None,
            "score": round(h.score, 4) if h.score else None,
            "time": h.time,
            "snippet": h.snippet,
            "brightness": r["brightness"],
            "motion": r["motion"],
            "pace": r["pace"],
            "colors": json.loads(r["colors"]) if r["colors"] else None,
        })
    return out


@app.get("/api/view/{view_id}")
def view_page(view_id: str, offset: int = 0, limit: int = 500):
    v = B.views.get(view_id)
    if v is None:
        raise HTTPException(410, "This result list expired; search again.")
    hits = v["hits"][offset:offset + max(1, min(limit, 5000))]
    if hits and not isinstance(hits[0], Hit):
        hits = [Hit(video_id=i, score=0.0) for i in hits]
    conn = B.conn()
    try:
        return {"total": len(v["hits"]), "offset": offset, "items": _clip_dicts(conn, attach_rows(conn, list(hits)))}
    finally:
        conn.close()


# ---------------------------------------------------------------- indexing

@app.post("/api/index/start")
def index_start(p: dict = Body(default={})):
    B.need_library()
    if B.indexing():
        raise ConfigError("Indexing is already running.")
    if B.busy_task():
        raise ConfigError("Wait for the current task to finish.")
    ids = p.get("folder_ids") or None
    B.job = IndexJob(B, ids, p.get("only"), p.get("models"), p.get("limit"))
    B.job.start()
    B.log(f"Indexing started ({'selected folders' if ids else 'all folders'})")
    return {"started": True}


@app.post("/api/index/stop")
def index_stop():
    if B.job:
        B.job.stop()
    return {"ok": True}


@app.get("/api/index/status")
def index_status():
    s = B.job.snapshot() if B.job else None
    return {"job": s, "log": list(B.log_lines)[-60:]}


@app.get("/api/failed")
def failed():
    conn = B.conn()
    try:
        rows = conn.execute(
            "SELECT v.id, v.filename, f.name folder, f.path, group_concat(s.stage, ', ') stages, "
            "max(s.error) error FROM stages s JOIN videos v ON v.id=s.video_id "
            "JOIN folders f ON f.id=v.folder_id WHERE s.status='failed' AND v.present=1 "
            "GROUP BY v.id ORDER BY f.name, v.filename LIMIT 2000").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@app.post("/api/failed/retry")
def failed_retry():
    conn = B.conn()
    try:
        n = conn.execute("DELETE FROM stages WHERE status='failed'").rowcount
        conn.commit()
        return {"reset": n}
    finally:
        conn.close()


@app.post("/api/models/reset")
def model_reset(p: dict = Body(...)):
    if B.indexing():
        raise ConfigError("Stop indexing first.")
    key = p["model"]
    from .embstore import EmbeddingStore
    f = cache.embeddings_file(B.paths, key)
    if f.exists():
        st = EmbeddingStore(f)
        st.clear()
        st.close()
    conn = B.conn()
    try:
        n = conn.execute("DELETE FROM stages WHERE stage=?", (db.embed_stage(key),)).rowcount
        conn.commit()
    finally:
        conn.close()
    B.models.unload(key)
    B.reload()
    return {"cleared": n}


# ---------------------------------------------------------------- settings / diagnostics

@app.get("/api/settings")
def get_settings():
    return B.settings


@app.post("/api/settings")
def set_settings(p: dict = Body(...)):
    p.pop("paths", None)  # paths change only through init / move / relink
    current = load_settings()
    before_models = json.dumps(current["models"], sort_keys=True)
    before_tr = json.dumps(current["transcription"], sort_keys=True)
    merged = _deep_merge(current, p)
    save_settings(merged)
    if json.dumps(merged["models"], sort_keys=True) != before_models or \
            json.dumps(merged["transcription"], sort_keys=True) != before_tr:
        if not B.indexing():
            B.models.unload_all()
    with B.lock:
        B.settings = load_settings()
        B.models.settings = B.settings
        if B.searcher:
            B.searcher.settings = B.settings
    return B.settings


@app.get("/api/ai-device")
def ai_device():
    from .diagnostics import ai_device_status
    with B.models.lock:
        loaded = {key: str(model.device) for key, model in B.models.loaded.items()
                  if key in ("siglip2", "openclip")}
    return ai_device_status(loaded)


@app.get("/api/diagnostics")
def diagnostics(whisper: bool = False):
    from .diagnostics import run_checks
    checks = run_checks(whisper)
    info = {"checks": checks, "log_file": str(LOG_DIR / "backend.log")}
    root = image_library_root()
    conn = image_library.connect_image_db(root / "images.db")
    try:
        info["images"] = conn.execute("SELECT COUNT(*) FROM images WHERE present=1").fetchone()[0]
        info["folders"] = conn.execute("SELECT COUNT(*) FROM image_folders WHERE removed=0").fetchone()[0]
        info["indexed_images"] = conn.execute("SELECT COUNT(*) FROM images WHERE present=1 AND indexed_at IS NOT NULL").fetchone()[0]
        info["stages"] = [list(r) for r in conn.execute("SELECT model_key, COUNT(*) FROM image_embeddings e JOIN images i ON i.id=e.image_id WHERE i.present=1 GROUP BY model_key")]
        info["failed_samples"] = [dict(r) for r in conn.execute("SELECT f.stage,f.error,i.filename FROM image_failures f JOIN images i ON i.id=f.image_id WHERE i.present=1 LIMIT 15")]
        checks.append(("OK", f"Image library: {root / 'images.db'}"))
    finally:
        conn.close()
    info["settings"] = {k: B.settings[k] for k in ("indexing", "models", "app", "image_library") if k in B.settings}
    info["models_loaded"] = B.models.loaded_keys()
    try:
        import torch
        if torch.cuda.is_available():
            info["vram_used_gb"] = round(torch.cuda.memory_allocated() / 2**30, 2)
    except Exception:
        pass
    info["log"] = list(B.log_lines)[-200:]
    return info


@app.get("/api/ping")
def ping():
    return {"ok": True}


# ---------------------------------------------------------------- image library API (isolated database; does not touch video tables)

@app.get("/api/images/storage")
def images_storage_get():
    root = image_library_root()
    return {"root": str(root), "database": str(root / "images.db"),
            "thumbnails": str(root / "thumbnails"), "embeddings": str(root / "images.db") + " (image_embeddings table)"}


@app.get("/api/images/storage/measure")
def images_storage_measure():
    """Read-only measurement: no eviction, original image access or indexing."""
    root = image_library_root()
    count = size = db_bytes = 0
    for base, dirs, files in os.walk(root / "thumbnails", followlinks=False):
        dirs[:] = [d for d in dirs if not (Path(base)/d).is_symlink()]
        for name in files:
            path = Path(base)/name
            try:
                if not path.is_symlink() and path.is_file():
                    size += path.stat().st_size
                    count += 1
            except OSError:
                continue
    for name in ("images.db", "images.db-wal", "images.db-shm"):
        try:
            db_bytes += (root/name).stat().st_size
        except OSError:
            pass
    return {"thumbnail_count": count, "thumbnail_bytes": size, "database_bytes": db_bytes}


@app.post("/api/images/storage/trim")
def images_storage_trim(p: dict = Body(...)):
    limit = int(p.get("limit_bytes", -1))
    if limit < 0: raise HTTPException(400, "Choose a non-negative cache capacity.")
    with _thumbnail_repair_lock:
        if (image_job and image_job.is_alive()) or (image_ai_job and image_ai_job.is_alive()):
            raise HTTPException(409, "Stop indexing before trimming previews.")
        root = image_library_root()
        conn = image_library.connect_image_db(root / "images.db")
        try:
            return image_library.trim_preview_cache(conn, root, limit)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        finally: conn.close()


@app.post("/api/images/storage/relink")
def images_storage_relink(p: dict = Body(...)):
    new_root = Path(p.get("root", "")).expanduser().resolve()
    if not (new_root / "images.db").is_file():
        raise ConfigError("The selected folder does not contain images.db.")
    if (image_job and image_job.is_alive()) or (image_ai_job and image_ai_job.is_alive()):
        raise ConfigError("Stop image indexing before changing the image library location.")
    old_root = image_library_root()
    # Thumbnail paths are absolute in the database; rewrite them when the whole cache was moved.
    conn = image_library.connect_image_db(new_root / "images.db")
    try:
        old_prefix, new_prefix = str(old_root.resolve()), str(new_root)
        rows = conn.execute("SELECT id,thumbnail FROM images WHERE thumbnail IS NOT NULL").fetchall()
        for row in rows:
            old_path = str(row["thumbnail"])
            if old_path.startswith(old_prefix):
                conn.execute("UPDATE images SET thumbnail=? WHERE id=?", (new_prefix + old_path[len(old_prefix):], row["id"]))
        conn.commit()
    finally: conn.close()
    settings = load_settings(); settings.setdefault("image_library", {})["root"] = str(new_root)
    save_settings(settings); B.settings = load_settings()
    return images_storage_get()


@app.post("/api/images/storage/move")
def images_storage_move(p: dict = Body(...)):
    if (image_job and image_job.is_alive()) or (image_ai_job and image_ai_job.is_alive()):
        raise ConfigError("Stop image indexing before moving the image library.")
    old_root = image_library_root().resolve()
    dest = Path(p.get("root", "")).expanduser().resolve()
    if dest == old_root or old_root in dest.parents:
        raise ConfigError("Choose a different destination outside the current image library.")
    if dest.exists() and any(dest.iterdir()):
        raise ConfigError("The destination folder must be empty.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists(): dest.rmdir()
    # Checkpoint SQLite WAL before copying the complete library.
    db_path = old_root / "images.db"
    if db_path.exists():
        conn = image_library.connect_image_db(db_path)
        try: conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally: conn.close()
    shutil.copytree(old_root, dest)
    if not (dest / "images.db").is_file():
        shutil.rmtree(dest, ignore_errors=True)
        raise ConfigError("The copied library did not contain images.db; the original was kept.")
    # The thumbnail column stores absolute paths; rewrite the copied database
    # before switching the configured root.
    copied_db = image_library.connect_image_db(dest / "images.db")
    try:
        rows = copied_db.execute("SELECT id,thumbnail FROM images WHERE thumbnail IS NOT NULL").fetchall()
        for row in rows:
            old_path = str(row["thumbnail"])
            if old_path.startswith(str(old_root)):
                copied_db.execute("UPDATE images SET thumbnail=? WHERE id=?", (str(dest) + old_path[len(str(old_root)):], row["id"]))
        copied_db.commit()
    finally: copied_db.close()
    settings = load_settings(); settings.setdefault("image_library", {})["root"] = str(dest)
    save_settings(settings); B.settings = load_settings()
    # Only remove the old copy after the new location is configured and verified.
    shutil.rmtree(old_root, ignore_errors=True)
    return images_storage_get()


@app.get("/api/images/failed")
def images_failed():
    root = image_library_root(); conn = image_library.connect_image_db(root / "images.db")
    try:
        rows = conn.execute("SELECT i.id,i.filename,i.ext,f.name AS folder_name,x.stage,x.error,x.failed_at FROM image_failures x JOIN images i ON i.id=x.image_id JOIN image_folders f ON f.id=i.folder_id WHERE i.present=1 ORDER BY x.failed_at DESC").fetchall()
        return [dict(r) for r in rows]
    finally: conn.close()


@app.post("/api/images/failed/retry")
def images_failed_retry():
    root = image_library_root(); conn = image_library.connect_image_db(root / "images.db")
    try:
        count = conn.execute("SELECT COUNT(*) FROM image_failures x JOIN images i ON i.id=x.image_id WHERE i.present=1").fetchone()[0]
        conn.execute("DELETE FROM image_failures WHERE image_id IN (SELECT id FROM images WHERE present=1)")
        conn.commit()
        return {"reset": int(count)}
    finally: conn.close()


@app.get("/api/images/state")
def images_state():
    root = image_library_root()
    conn = image_library.connect_image_db(root / "images.db")
    try:
        folders = conn.execute("SELECT COUNT(*) FROM image_folders WHERE removed=0").fetchone()[0]
        total = conn.execute("SELECT COUNT(*) FROM images WHERE present=1").fetchone()[0]
        indexed = conn.execute("SELECT COUNT(*) FROM images WHERE present=1 AND thumbnail IS NOT NULL").fetchone()[0]
        return {"database": str(root / "images.db"), "folders": folders,
                "images": total, "indexed": indexed,
                "indexing": bool(image_job and image_job.is_alive())}
    finally:
        conn.close()


@app.get("/api/images/folders")
def images_folders():
    root = image_library_root()
    conn = image_library.connect_image_db(root / "images.db")
    try:
        rows = conn.execute("SELECT f.*, COUNT(i.id) AS images, SUM(CASE WHEN i.thumbnail IS NOT NULL THEN 1 ELSE 0 END) AS indexed, (SELECT COUNT(DISTINCT x.image_id) FROM image_failures x JOIN images fi ON fi.id=x.image_id WHERE fi.folder_id=f.id AND fi.present=1) AS failed FROM image_folders f LEFT JOIN images i ON i.folder_id=f.id AND i.present=1 WHERE f.removed=0 GROUP BY f.id ORDER BY f.name COLLATE NOCASE").fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["display_name"] = Path(item["path"]).parent.name or item["name"]
            result.append(item)
        names = collections.Counter(item["display_name"].casefold() for item in result)
        for item in result:
            if names[item["display_name"].casefold()] > 1:
                item["display_name"] += " / " + item["name"]
        return result
    finally:
        conn.close()


@app.post("/api/images/folders/add")
@serialized_image_mutation
def images_folders_add(p: dict = Body(...)):
    paths = list(p.get("paths") or ([p["path"]] if p.get("path") else []))
    root = image_library_root()
    if p.get("parent"):
        parent = Path(p["parent"]).resolve()
        if not parent.is_dir():
            raise ConfigError("Choose an existing parent folder.")
        try:
            paths.extend(str(x) for x in sorted(parent.iterdir(), key=lambda x:x.name.casefold())
                         if x.is_dir() and not x.is_symlink() and not getattr(x, "is_junction", lambda:False)()
                         and not x.resolve().is_relative_to(root.resolve()))
        except OSError as exc:
            raise ConfigError(f"Could not list child folders: {exc}") from exc
    elif not paths:
        raise ConfigError("Choose at least one image folder.")
    conn = image_library.connect_image_db(root / "images.db")
    added = []
    skipped = 0
    try:
        for value in paths:
            try:
                path = Path(value).resolve()
                if path.is_relative_to(root.resolve()) or conn.execute("SELECT 1 FROM image_folders WHERE path=? AND removed=0", (str(path),)).fetchone():
                    skipped += 1
                    continue
                added.append(image_library.add_image_folder(conn, path))
            except (NotADirectoryError, OSError):
                skipped += 1
        return {"added": added, "skipped": skipped, "folders": images_folders()}
    finally:
        conn.close()


@app.post("/api/images/folders/remove")
@serialized_image_mutation
def images_folders_remove(p: dict = Body(...)):
    """Untrack a folder without touching any files; defer cleanup to Settings."""
    require_idle_image_jobs()
    fid = p.get("folder_id")
    if type(fid) is not int or fid <= 0:
        raise ConfigError("Choose a valid image folder.")
    conn = image_library.connect_image_db(image_library_root() / "images.db")
    try:
        with conn:
            cur = conn.execute("UPDATE image_folders SET removed=1 WHERE id=? AND removed=0", (fid,))
            if not cur.rowcount:
                raise ConfigError("Folder is not in the library.")
            count = conn.execute("UPDATE images SET present=0 WHERE folder_id=? AND present=1", (fid,)).rowcount
        return {"folder_id": fid, "hidden_images": count}
    finally:
        conn.close()


@app.post("/api/images/folders/scan")
@serialized_image_mutation
def images_folders_scan(p: dict = Body(default={})):
    if image_job and image_job.is_alive():
        raise ConfigError("Image indexing is running. Stop it before rescanning folders.")
    root = image_library_root()
    conn = image_library.connect_image_db(root / "images.db")
    try:
        ids = p.get("folder_ids") or [r[0] for r in conn.execute("SELECT id FROM image_folders WHERE removed=0")]
        results = []
        for fid in ids:
            result = image_library.scan_image_folder(conn, int(fid))
            results.append({"folder": result.folder, "discovered": result.discovered,
                            "added": result.added, "changed": result.changed,
                            "missing": result.missing, "offline": result.offline})
        return {"results": results}
    finally:
        conn.close()


@app.post("/api/images/index/start")
@serialized_image_mutation
def images_index_start(p: dict = Body(default={} )):
    global image_job
    require_idle_image_jobs()
    image_job = ImageIndexJob(p.get("folder_ids"), p.get("max_images"), p.get("profile", "background"), p.get("pause_editors", False), p.get("batch_size"), p.get("low_priority"), p.get("thumbnail_size", 400), p.get("thumbnail_quality", 78), p.get("cache_limit_bytes"))
    image_job.start()
    return {"started": True}


@app.post("/api/images/index/stop")
def images_index_stop():
    if image_job and image_job.is_alive():
        image_job.stop()
    return {"stopping": True}


@app.post("/api/images/index/pause")
def images_index_pause(p: dict = Body(...)):
    if not image_job or not image_job.is_alive():
        raise ConfigError("No active image indexing job.")
    image_job.set_paused(bool(p.get("paused", True)))
    return {"pause_requested": image_job.pause_event.is_set()}


@app.get("/api/images/index/status")
def images_index_status():
    return image_job.snapshot() if image_job else {"running": False, "done": 0, "total": 0, "errors": 0}


def image_folder_clause(folder_id=None, folder_ids=None):
    """None means all folders; an explicit empty list means no folders."""
    if folder_ids is None:
        return (" AND i.folder_id=?", [int(folder_id)]) if folder_id is not None else ("", [])
    if isinstance(folder_ids, str):
        folder_ids = folder_ids.split(",") if folder_ids else []
    ids = sorted(set(map(int, folder_ids)))
    if not ids:
        return " AND 0", []
    return " AND i.folder_id IN (" + ",".join("?" for _ in ids) + ")", ids


@app.get("/api/images")
def images_list(offset: int = 0, limit: int = 100, folder_id: int | None = None, q: str = "", folder_ids: str | None = None, sort: str = "name", desc: bool = False, hide_used: bool = False):
    limit = max(1, min(int(limit), 2000))
    offset = max(0, int(offset))
    root = image_library_root()
    conn = image_library.connect_image_db(root / "images.db")
    try:
        clauses = ["i.present=1", "i.thumbnail IS NOT NULL"]
        args = []
        scope, scope_args = image_folder_clause(folder_id, folder_ids)
        if scope: clauses.append(scope.removeprefix(" AND ")); args.extend(scope_args)
        if q.strip():
            clauses.append("i.filename LIKE ?"); args.append("%" + q.strip()[:200] + "%")
        if hide_used: clauses.append("i.used=0")
        where = " AND ".join(clauses)
        order = {"name":"i.filename COLLATE NOCASE", "relevance":"i.filename COLLATE NOCASE", "folder":"f.name COLLATE NOCASE", "modified":"i.mtime", "size":"i.size", "resolution":"COALESCE(i.width,0)*COALESCE(i.height,0)"}.get(sort,"i.filename COLLATE NOCASE")
        direction = "DESC" if desc else "ASC"
        conn.execute("BEGIN")  # consistent page/count while the indexer is writing
        total = conn.execute(f"SELECT COUNT(*) FROM images i WHERE {where}", args).fetchone()[0]
        rows = conn.execute(f"SELECT i.id,i.folder_id,i.filename,i.ext,i.size,i.width,i.height,i.format,i.thumbnail,i.used,i.mtime,f.name AS folder_name,f.path AS folder_path FROM images i JOIN image_folders f ON f.id=i.folder_id WHERE {where} ORDER BY {order} {direction},i.id ASC LIMIT ? OFFSET ?", args + [limit, offset]).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            item["path"] = str(Path(item.pop("folder_path")) / item["filename"])
            item["thumbnail_url"] = f"/api/images/{item['id']}/thumbnail"
            item.pop("thumbnail", None)
            items.append(item)
        return {"total": total, "offset": offset, "limit": limit, "items": items}
    finally:
        conn.close()


@app.post("/api/images/{image_id}/used")
def images_mark_used(image_id: int, p: dict = Body(default={})):
    root = image_library_root(); conn = image_library.connect_image_db(root / "images.db")
    try:
        if not image_library.mark_image_used(conn, image_id, bool(p.get("used", True))):
            raise HTTPException(404, "Image not found")
        return {"id": image_id, "used": bool(p.get("used", True))}
    finally: conn.close()


@app.post("/api/images/models/reset")
def images_models_reset(p: dict = Body(...)):
    model_key = str(p.get("model", ""))
    if model_key not in B.settings.get("models", {}):
        raise ConfigError("Choose a valid image search model.")
    if image_job and image_job.is_alive():
        raise ConfigError("Stop image indexing before clearing model search data.")
    root = image_library_root()
    conn = image_library.connect_image_db(root / "images.db")
    try:
        cur = conn.execute("DELETE FROM image_embeddings WHERE model_key=?", (model_key,))
        conn.commit()
        return {"cleared": cur.rowcount}
    finally:
        conn.close()


@app.post("/api/images/cleanup")
@serialized_image_mutation
def images_cleanup():
    """Forget images previously marked missing; originals are never touched."""
    require_idle_image_jobs()
    root = image_library_root()
    conn = image_library.connect_image_db(root / "images.db")
    removed = 0
    bytes_freed = 0
    try:
        rows = conn.execute("SELECT id,thumbnail FROM images WHERE present=0").fetchall()
        for row in rows:
            thumb = row["thumbnail"]
            if thumb:
                try:
                    path = safe_cached_preview(conn, root, row["id"], thumb)
                    if path and path.is_file():
                        size = path.stat().st_size
                        path.unlink()
                        bytes_freed += size
                except (OSError, ValueError):
                    pass
        removed = len(rows)
        conn.execute("DELETE FROM images WHERE present=0")
        conn.commit()
        return {"removed": removed, "bytes_freed": bytes_freed}
    finally:
        conn.close()


@app.post("/api/images/used/reset")
def images_reset_used(p: dict = Body(default={})):
    root = image_library_root(); conn = image_library.connect_image_db(root / "images.db")
    try:
        count = image_library.reset_used_images(conn, p.get("folder_id"))
        return {"reset": count}
    finally: conn.close()


@app.post("/api/images/ai/index/start")
@serialized_image_mutation
def images_ai_index_start(p: dict = Body(default={} )):
    global image_ai_job
    if image_ai_job and image_ai_job.is_alive(): raise ConfigError("AI image indexing is already running.")
    image_ai_job = ImageEmbeddingJob(p.get("model_key"))
    image_ai_job.start()
    return {"started": True, "model_key": image_ai_job.model_key}


@app.post("/api/images/ai/index/stop")
def images_ai_index_stop():
    if image_ai_job and image_ai_job.is_alive(): image_ai_job.stop()
    return {"stopping": True}


@app.get("/api/images/ai/index/status")
def images_ai_index_status():
    return image_ai_job.snapshot() if image_ai_job else {"running": False, "done": 0, "total": 0, "errors": 0}


IMAGE_SEARCH_LIMIT = 20000


def image_rank_limit(value):
    return max(1, min(int(value), IMAGE_SEARCH_LIMIT))


def ranked_image_items(conn, scores, limit):
    """Bounded top-K ranking, then hydrate only the winning image records.

    Score streams contain (image id, score); ties use ascending id. This keeps
    metadata and vector memory independent of total library size.
    """
    import math
    heap = []
    count = 0
    limit = image_rank_limit(limit)
    for image_id, score in scores:
        if not math.isfinite(score):
            continue
        count += 1
        entry = (float(score), -int(image_id))
        if len(heap) < limit:
            heapq.heappush(heap, entry)
        elif entry > heap[0]:
            heapq.heapreplace(heap, entry)
    ranked = sorted(heap, reverse=True)
    ids = [-negative_id for _, negative_id in ranked]
    by_id = {}
    for offset in range(0, len(ids), 400):
        chunk = ids[offset:offset+400]
        sql = "SELECT i.id,i.folder_id,i.filename,i.ext,i.size,i.width,i.height,i.format,i.used,i.mtime,f.name AS folder_name,f.path AS folder_path FROM images i JOIN image_folders f ON f.id=i.folder_id WHERE i.present=1 AND i.id IN (" + ",".join("?" for _ in chunk) + ")"
        for row in conn.execute(sql, chunk):
            item = dict(row)
            item["path"] = str(Path(item.pop("folder_path")) / item["filename"])
            item["thumbnail_url"] = f"/api/images/{item['id']}/thumbnail"
            by_id[item["id"]] = item
    return count, [dict(by_id[-negative_id], score=round(score,4)) for score, negative_id in ranked if -negative_id in by_id]


def image_vector_scores(rows, qv, least_similar=False):
    import numpy as np
    # Small, CPU-side blocks; einsum avoids a large multithreaded BLAS matrix.
    while True:
        batch = rows.fetchmany(128)
        if not batch:
            break
        ids, vectors = [], []
        for row in batch:
            try:
                v = np.frombuffer(row["vector"], dtype=np.float16)
            except (ValueError, TypeError):
                continue
            if v.size == qv.size:
                ids.append(row["image_id"]); vectors.append(v)
        if vectors:
            matrix = np.asarray(vectors, dtype=np.float32)
            values = np.einsum("ij,j->i", matrix, qv)
            for image_id, score in zip(ids, values):
                yield image_id, float(-score if least_similar else score)


def rank_image_embeddings(conn, qv, model_key, fingerprint, scope, scope_args, limit, exclude_id=None, least_similar=False):
    sql = "SELECT e.image_id,e.vector FROM image_embeddings e JOIN images i ON i.id=e.image_id WHERE e.model_key=? AND e.fingerprint=? AND i.present=1" + scope
    args = [model_key, fingerprint, *scope_args]
    if exclude_id is not None:
        sql += " AND e.image_id<>?"; args.append(exclude_id)
    return ranked_image_items(conn, image_vector_scores(conn.execute(sql,args), qv, least_similar), limit)


@app.post("/api/images/ai/search")
def images_ai_search(p: dict = Body(...)):
    import numpy as np
    query = str(p.get("query", "")).strip()
    if not query: raise ConfigError("Enter a description to search for.")
    if len(query) > 500: raise ConfigError("Search descriptions must be 500 characters or fewer.")
    model_key = str(p.get("model_key") or B.settings.get("default_model", "openclip"))
    with B.models.lock:
        embedder = B.models.embedder(model_key)
        qv = np.asarray(embedder.encode_queries([query])[0], dtype=np.float32)
        fingerprint = embedder.fingerprint
    conn = image_library.connect_image_db(image_library_root() / "images.db")
    try:
        scope, args = image_folder_clause(p.get("folder_id"), p.get("folder_ids"))
        count, items = rank_image_embeddings(conn,qv,model_key,fingerprint,scope,args,p.get("limit",100),least_similar=bool(p.get("least_similar",False)))
        return {"query":query,"model_key":model_key,"indexed":count,"items":items}
    finally: conn.close()


@app.post("/api/images/ai/search-by-image")
def images_ai_search_by_image(p: dict = Body(...)):
    """Search the image library using an external image file as the query."""
    import numpy as np
    from PIL import Image, ImageOps
    source_path = Path(str(p.get("image_path") or "")).expanduser().resolve()
    if not source_path.is_file():
        raise HTTPException(400, "Choose a valid image file to search with.")
    model_key = str(p.get("model_key") or B.settings.get("default_model", "openclip"))
    with image_library.open_image(source_path) as opened:
        try: opened.seek(0)
        except EOFError: pass
        query_image = ImageOps.exif_transpose(opened).convert("RGB")
        with B.models.lock:
            embedder = B.models.embedder(model_key)
            qv = np.asarray(embedder.encode_images([query_image])[0], dtype=np.float32)
            fingerprint = embedder.fingerprint
    conn = image_library.connect_image_db(image_library_root() / "images.db")
    try:
        scope, args = image_folder_clause(p.get("folder_id"), p.get("folder_ids"))
        count, items = rank_image_embeddings(conn,qv,model_key,fingerprint,scope,args,p.get("limit",500))
        return {"model_key":model_key,"indexed":count,"items":items}
    finally: conn.close()


@app.post("/api/images/ai/search-by-references")
def images_ai_references(p: dict = Body(...)):
    import numpy as np
    ids = list(dict.fromkeys(map(int, p.get("ids", []))))
    if not 1 <= len(ids) <= 3:
        raise HTTPException(400, "Choose one to three reference images.")
    model = str(p.get("model_key") or B.settings.get("default_model", "openclip"))
    with B.models.lock:
        fingerprint = B.models.embedder(model).fingerprint
    conn = image_library.connect_image_db(image_library_root() / "images.db")
    try:
        vectors = []
        for image_id in ids:
            row = conn.execute("SELECT e.vector FROM image_embeddings e JOIN images i ON i.id=e.image_id WHERE i.present=1 AND e.image_id=? AND e.model_key=? AND e.fingerprint=?", (image_id,model,fingerprint)).fetchone()
            if not row:
                raise HTTPException(400, "A reference image is not indexed for the selected model. Index it first.")
            v = np.frombuffer(row[0],dtype=np.float16).astype(np.float32)
            norm = np.linalg.norm(v)
            if not norm or not np.isfinite(norm): raise HTTPException(400,"Invalid reference embedding.")
            vectors.append(v/norm)
        qv = np.mean(vectors,axis=0)
        scope,args = image_folder_clause(p.get("folder_id"),p.get("folder_ids"))
        scope += " AND i.id NOT IN (" + ",".join("?" for _ in ids) + ")"
        count,items = rank_image_embeddings(conn,qv,model,fingerprint,scope,[*args,*ids],p.get("limit",20000))
        return {"items":items,"indexed":count,"model_key":model}
    finally: conn.close()


@app.post("/api/images/color-search")
def images_color_search(p: dict = Body(...)):
    """Rank indexed images by weighted colour coverage, with lazy palette migration."""
    try:
        raw=str(p.get("color") or "").strip().lstrip("#")
        if len(raw)==3: raw="".join(c*2 for c in raw)
        if len(raw)!=6: raise ValueError()
        target=tuple(int(raw[i:i+2],16) for i in (0,2,4))
    except ValueError:
        raise HTTPException(400,"Enter a valid six-digit hexadecimal colour.")
    root=image_library_root(); conn=image_library.connect_image_db(root/"images.db")
    try:
        sql="SELECT i.id,i.dominant_rgb,i.color_palette,i.thumbnail,i.mtime FROM images i WHERE i.present=1 AND i.thumbnail IS NOT NULL"
        scope, args = image_folder_clause(p.get("folder_id"), p.get("folder_ids")); sql += scope
        def scores():
            from PIL import Image
            import struct
            pending = 0
            for r in conn.execute(sql,args):
                try:
                    palette = r["color_palette"]
                    if palette is None:
                        path = Path(r["thumbnail"]).resolve()
                        if (root / "thumbnails").resolve() in path.parents and path.is_file():
                            with Image.open(path) as im:
                                palette = image_library.color_palette(im)
                            conn.execute("UPDATE images SET color_palette=? WHERE id=? AND mtime=? AND color_palette IS NULL", (palette,r["id"],r["mtime"]))
                            pending += 1
                            if pending >= 128:
                                conn.commit(); pending = 0
                        elif r["dominant_rgb"]:
                            rgb = tuple(int(x) for x in r["dominant_rgb"].split(","))
                            if len(rgb) != 3: continue
                            palette = struct.pack("<BBBH", *rgb, 1)
                        else: continue
                    yield r["id"], image_library.palette_score(palette, target)
                except (OSError, ValueError, TypeError, struct.error): continue
        count, items = ranked_image_items(conn,scores(),p.get("limit",20000))
        conn.commit()
        return {"color":"#"+raw.upper(),"indexed":count,"items":items}
    finally: conn.close()


@app.get("/api/images/ai/similar/{image_id}")
def images_ai_similar(image_id: int, limit: int = 100, model_key: str | None = None, folder_ids: str | None = None):
    import numpy as np
    model_key = model_key or B.settings.get("default_model", "openclip")
    embedder = B.models.embedder(model_key)
    root = image_library_root(); conn = image_library.connect_image_db(root / "images.db")
    try:
        source = conn.execute("SELECT e.vector,e.dim FROM image_embeddings e JOIN images i ON i.id=e.image_id WHERE i.present=1 AND e.image_id=? AND e.model_key=? AND e.fingerprint=?", (image_id,model_key,embedder.fingerprint)).fetchone()
        if not source: raise HTTPException(404, "This image has no current AI embedding. Build the AI index first.")
        qv=np.frombuffer(source["vector"],dtype=np.float16).astype(np.float32)
        scope, scope_args = image_folder_clause(None, folder_ids)
        count, items = rank_image_embeddings(conn,qv,model_key,embedder.fingerprint,scope,scope_args,limit,exclude_id=image_id)
        return {"source_id":image_id,"indexed":count,"items":items}
    finally: conn.close()


@app.post("/api/images/delete")
@serialized_image_mutation
def images_delete(p: dict = Body(...)):
    """Move selected originals to the OS recycle bin; never fall back to unlink()."""
    require_idle_image_jobs()
    ids = sorted({int(x) for x in (p.get("ids") or [])})
    if not ids:
        raise ConfigError("Select at least one image.")
    if len(ids) > 500:
        raise ConfigError("Delete at most 500 images at a time.")
    try:
        from send2trash import send2trash
    except ImportError as exc:
        raise HTTPException(503, "Recycle Bin support is unavailable. No files were deleted; install send2trash and try again.") from exc
    root = image_library_root()
    conn = image_library.connect_image_db(root / "images.db")
    moved, failures = [], []
    try:
        marks = ",".join("?" for _ in ids)
        rows = conn.execute("SELECT i.id,i.filename,i.thumbnail,i.size,i.mtime,i.sha256,f.path AS folder_path FROM images i JOIN image_folders f ON f.id=i.folder_id WHERE i.id IN (" + marks + ") AND i.present=1", ids).fetchall()
        for row in rows:
            if p.get('sorting_rejected'):
                expected=(p.get('expected_hashes') or {}).get(str(row['id']))
                decision=conn.execute('SELECT decision FROM sorting_decisions WHERE sha256=?',(row['sha256'],)).fetchone()
                if not expected or expected!=row['sha256'] or not decision or decision[0]!='reject':
                    failures.append({'id':row['id'],'error':'Image is no longer a confirmed sorting rejection.'});continue
            folder = Path(row["folder_path"]).resolve()
            original = folder / row["filename"]
            path = original.resolve()
            if original != path or folder not in path.parents or not path.is_file():
                failures.append({"id": row["id"], "error": "Original file is unavailable or outside its indexed folder."})
                continue
            try:
                st = path.stat()
                if not row["sha256"] or st.st_size != row["size"] or st.st_mtime != row["mtime"] or image_library._sha256(path) != row["sha256"]:
                    raise ValueError("Original changed or is not fully indexed. Re-index before deleting.")
                current = path.stat()
                if (current.st_size, current.st_mtime_ns, current.st_ino) != (st.st_size, st.st_mtime_ns, st.st_ino):
                    raise ValueError("Original changed during verification.")
                send2trash(str(path))
                conn.execute("UPDATE images SET present=0 WHERE id=?", (row["id"],))
                moved.append(int(row["id"]))
                conn.commit()
                thumb = safe_cached_preview(conn, root, row["id"], row["thumbnail"])
                if thumb:
                    try: thumb.unlink(missing_ok=True)
                    except OSError: pass
            except Exception as exc:
                failures.append({"id": row["id"], "error": str(exc)})
        conn.commit()
        return {"moved_to_recycle_bin": moved, "failures": failures}
    finally:
        conn.close()


@app.get("/api/images/{image_id}/original")
def images_original(image_id: int):
    """Serve the original image read-only for the in-app viewer."""
    root = image_library_root()
    conn = image_library.connect_image_db(root / "images.db")
    try:
        row = conn.execute(
            "SELECT i.filename, f.path AS folder_path FROM images i "
            "JOIN image_folders f ON f.id=i.folder_id WHERE i.id=? AND i.present=1",
            (image_id,),
        ).fetchone()
        if not row:
            raise LookupError("Image is no longer in the library.")
        folder = Path(row["folder_path"]).resolve()
        path = (folder / row["filename"]).resolve()
        if folder not in path.parents or not path.is_file():
            raise LookupError("Original image file is unavailable.")
        if path.suffix.lower() == ".svg":
            with image_library.open_image(path) as im:
                buffer = io.BytesIO()
                im.save(buffer, format="PNG")
            return Response(buffer.getvalue(), media_type="image/png", headers={"Cache-Control": "private, no-store"})
        return FileResponse(path, headers={"Cache-Control": "private, no-store"})
    finally:
        conn.close()


_thumbnail_repair_lock = threading.Lock()

@app.get("/api/images/{image_id}/thumbnail")
def images_thumbnail(image_id: int):
    root = image_library_root()
    conn = image_library.connect_image_db(root / "images.db")
    try:
        row = conn.execute("SELECT i.thumbnail,i.filename,i.size,i.mtime,f.path AS folder_path FROM images i JOIN image_folders f ON f.id=i.folder_id WHERE i.id=? AND i.present=1", (image_id,)).fetchone()
        if not row or not row["thumbnail"]:
            raise LookupError("Thumbnail is not available yet.")
        path = Path(row["thumbnail"]).resolve()
        expected = (root / "thumbnails").resolve()
        if expected not in path.parents:
            raise LookupError("Thumbnail cache path is invalid.")
        if not path.is_file():
            with _thumbnail_repair_lock:
                if not path.is_file():
                    # Only repair the application's canonical cache filename.
                    canonical = expected / f"{image_id // 1000:04d}" / f"{image_id}.webp"
                    if path != canonical:
                        raise LookupError("Thumbnail cache path is not canonical.")
                    if image_job and image_job.is_alive():
                        raise LookupError("Preview repair deferred while indexing is running.")
                    folder = Path(row["folder_path"]).resolve()
                    source = (folder / row["filename"]).resolve()
                    if folder not in source.parents or not source.is_file():
                        raise LookupError("Original image is unavailable.")
                    stat = source.stat()
                    if stat.st_size != row["size"] or abs(stat.st_mtime - row["mtime"]) >= 1:
                        raise LookupError("Original image changed; index it again before repairing its preview.")
                    image_library.repair_thumbnail(source, path)
        return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "private, max-age=86400"})
    finally:
        conn.close()


# ---------------------------------------------------------------- entry

def main():
    global B
    import uvicorn
    B = Backend()
    B.log(f"IMGTidy backend {__version__} starting (Python {sys.version.split()[0]})")
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", int(os.environ.get("IMGTIDY_PORT", "0"))))
    sock.listen(128)  # accept (queue) connections right away, before announcing readiness
    port = sock.getsockname()[1]
    config = uvicorn.Config(app, log_level="warning", access_log=False)
    server = uvicorn.Server(config)
    print(f"IMGTIDY_READY {port}", flush=True)
    server.run(sockets=[sock])



@app.post('/api/images/sorting/person-batch')
@serialized_image_mutation
def images_sorting_person_batch(p: dict = Body(...)):
    from . import person_detection as pd
    from PIL import Image
    if (image_job and image_job.is_alive()) or (image_ai_job and image_ai_job.is_alive()):
        raise ConfigError("Stop image indexing before analysing people.")
    root=image_library_root()
    scope,args=image_folder_clause(folder_ids=p.get('folder_ids'))
    cursor=max(0,int(p.get('cursor',0)))
    if p.get('pause_editors'):
        import psutil
        names={'resolve.exe','adobe premiere pro.exe','afterfx.exe','resolve','adobe premiere pro','afterfx'}
        if any((proc.info.get('name') or '').lower() in names for proc in psutil.process_iter(['name'])):
            return {'paused':True,'cursor':cursor}
    batch={'background':8,'balanced':32,'maximum':64}.get(p.get('profile'),8)
    conn=image_library.connect_image_db(root/'images.db')
    try:
        base=""" FROM images i JOIN image_folders f ON f.id=i.folder_id
            LEFT JOIN sorting_decisions d ON d.sha256=i.sha256
            LEFT JOIN person_measurements m ON m.image_id=i.id AND m.sha256=i.sha256 AND m.model=?
            WHERE i.present=1 AND f.removed=0 AND i.sha256 IS NOT NULL AND i.thumbnail IS NOT NULL
            AND d.decision IS NULL AND m.image_id IS NULL"""+scope
        total=conn.execute('SELECT COUNT(*)'+base,[pd.MODEL,*args]).fetchone()[0] if cursor==0 else None
        rows=conn.execute('SELECT i.id,i.sha256,i.thumbnail'+base+' AND i.id>? ORDER BY i.id LIMIT ?',[pd.MODEL,*args,cursor,batch]).fetchall()
        if not rows:return {'done':True,'processed':0,'failed':0,'cursor':cursor,'remaining':conn.execute('SELECT COUNT(*)'+base,[pd.MODEL,*args]).fetchone()[0]}
        valid=[]; images=[]
        for row in rows:
            try:
                path=safe_cached_preview(conn,root,row['id'],row['thumbnail'])
                if path is None:continue
                with Image.open(path) as im:images.append(im.convert('RGB'))
                valid.append(row)
            except (OSError,ValueError):continue
        device=None
        if images:
            with B.models.lock:
                values,device=pd.detect(images)
            if len(values)!=len(valid):raise RuntimeError('Unexpected person detection output count')
            conn.executemany('INSERT OR REPLACE INTO person_measurements VALUES(?,?,?,?,?)',[(r['id'],r['sha256'],pd.MODEL,*v) for r,v in zip(valid,values)])
            conn.commit()
        return {'done':False,'processed':len(valid),'failed':len(rows)-len(valid),'cursor':rows[-1]['id'],'device':device,'total':total}
    finally:conn.close()


@app.post('/api/images/sorting/rank')
def images_sorting_rank(p: dict = Body(...)):
    from . import sorting
    import numpy as np
    require_idle_image_jobs()
    profile=p.get('profile') or {}
    scope,args=image_folder_clause(folder_ids=p.get('folder_ids'))
    conn=image_library.connect_image_db(image_library_root()/'images.db')
    try:
        keys=p.get('model_keys') or [B.settings.get('default_model','openclip')]
        queries=[]
        pairs=sorting.prompt_pairs(profile)
        with B.models.lock:
            for key in dict.fromkeys(keys):
                if key not in B.settings['models'] or not B.settings['models'][key].get('enabled'): continue
                emb=B.models.embedder(key)
                vectors=np.asarray(emb.encode_queries([text for pair,_ in pairs for text in pair]),np.float32)
                prior=sum(w*(vectors[2*i]-vectors[2*i+1]) for i,(_,w) in enumerate(pairs))
                queries.append((key,emb.fingerprint,prior))
        if not queries: raise ConfigError('Enable an AI model and index your images first.')
        conn.execute('BEGIN')
        groups={}
        ranked=sorting.rank(conn,queries,scope,args,profile.get('learning',True), profile.get('framing','prominent') if profile.get('person_detection',False) else None, profile.get('resolution','720'),grouping=groups)
        pending=conn.execute("SELECT COUNT(*) FROM images i JOIN image_folders f ON f.id=i.folder_id LEFT JOIN sorting_decisions d ON d.sha256=i.sha256 WHERE i.present=1 AND f.removed=0 AND d.decision IS NULL"+scope,args).fetchone()[0]
        return {'items':[dict(it,sorting_group=groups[it['id']]) for it in sorting.items(conn,ranked)],'unranked':max(0,pending-len(ranked)),'stats':sorting.stats(conn)}
    finally: conn.close()


@app.post('/api/images/sorting/review')
def images_sorting_review(p: dict = Body(...)):
    from . import sorting
    scope,args=image_folder_clause(folder_ids=p.get('folder_ids'))
    decision=p.get('decision','reject')
    if decision not in ('keep','reject'): raise HTTPException(400,'Invalid review type.')
    conn=image_library.connect_image_db(image_library_root()/'images.db')
    try:
        ranked=[(r[0],0.) for r in conn.execute("SELECT i.id FROM images i JOIN image_folders f ON f.id=i.folder_id JOIN sorting_decisions d ON d.sha256=i.sha256 WHERE i.present=1 AND f.removed=0 AND d.decision=?"+scope+" ORDER BY i.id",[decision,*args])]
        return {'items':sorting.items(conn,ranked),'stats':sorting.stats(conn)}
    finally: conn.close()


@app.post('/api/images/sorting/decide')
@serialized_image_mutation
def images_sorting_decide(p: dict = Body(...)):
    from . import sorting
    require_idle_image_jobs()
    conn=image_library.connect_image_db(image_library_root()/'images.db')
    try:
        previous=sorting.decide(conn,p.get('entries'),p.get('decision'))
        return {'previous':previous,'stats':sorting.stats(conn)}
    except (ValueError,TypeError,KeyError) as exc: raise HTTPException(400,str(exc)) from exc
    finally: conn.close()


@app.post('/api/images/sorting/export')
@serialized_image_mutation
def images_sorting_export(p: dict = Body(...)):
    from . import sorting
    conn=image_library.connect_image_db(image_library_root()/'images.db')
    try:
        return {'path':str(sorting.export_learning(conn,p['directory']))}
    except (ValueError,TypeError,KeyError,OSError) as exc:raise HTTPException(400,str(exc)) from exc
    finally:conn.close()


@app.post('/api/images/sorting/import')
@serialized_image_mutation
def images_sorting_import(p: dict = Body(...)):
    from . import sorting
    import sqlite3
    require_idle_image_jobs()
    conn=image_library.connect_image_db(image_library_root()/'images.db')
    try:
        return {'stats':sorting.import_learning(conn,p['path'])}
    except (ValueError,TypeError,KeyError,OSError,sqlite3.Error) as exc:raise HTTPException(400,str(exc)) from exc
    finally:conn.close()


@app.post('/api/images/sorting/reset')
@serialized_image_mutation
def images_sorting_reset():
    require_idle_image_jobs()
    conn=image_library.connect_image_db(image_library_root()/'images.db')
    try:
        conn.execute('DELETE FROM sorting_examples'); conn.execute('DELETE FROM sorting_decisions');conn.commit()
        return {'ok':True}
    finally: conn.close()


@app.post('/api/images/duplicates')
def images_duplicates(p: dict = Body(...)):
    from .image_duplicates import find_groups
    conn = image_library.connect_image_db(image_library_root() / 'images.db')
    try:
        return find_groups(conn, p.get('mode','exact'), p.get('folder_id'), p.get('ids'), int(p.get('distance',4)), folder_ids=p.get('folder_ids'), model_key=p.get('model_key'), threshold=float(p.get('threshold',0.98)))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        conn.close()

@app.get('/api/images/duplicate-exclusions')
def images_duplicate_exclusions():
    conn = image_library.connect_image_db(image_library_root() / 'images.db')
    try:
        return {'items':[dict(r) for r in conn.execute('''SELECT e.image_a,e.image_b,a.filename AS name_a,b.filename AS name_b
            FROM duplicate_exclusions e JOIN images a ON a.id=e.image_a JOIN images b ON b.id=e.image_b ORDER BY e.created_at DESC''')]}
    finally:
        conn.close()

@app.post('/api/images/duplicate-exclusions')
def images_duplicate_exclusion(p: dict = Body(...)):
    conn = image_library.connect_image_db(image_library_root() / 'images.db')
    try:
        if 'groups' in p:
            # Explicit group membership, not a global exclusion across unrelated groups.
            groups = [(set(map(int, g['ids'])), set(map(int, g['anchors']))) for g in p['groups']]
            if any(not anchors <= ids for ids, anchors in groups):
                raise HTTPException(400, 'Invalid group selection.')
            existing = {r[0] for r in conn.execute('SELECT id FROM images WHERE present=1')}
            if any(not ids <= existing for ids, anchors in groups):
                raise HTTPException(409, 'The duplicate group has changed. Refresh and try again.')
            # Bound the quadratic operation; no partial writes if the limit is exceeded.
            count = sum(len(a)*(len(ids)-len(a)) + len(a)*(len(a)-1)//2 for ids,a in groups)
            if count > 100000:
                raise HTTPException(400, 'Too many exclusion pairs. Select smaller groups and retry.')
            now = time.time()
            with conn:
                for ids, anchors in groups:
                    conn.executemany('INSERT OR IGNORE INTO duplicate_exclusions(image_a,image_b,created_at) VALUES(?,?,?)',
                        ((min(a,b),max(a,b),now) for a in anchors for b in ids if a != b and (b not in anchors or a < b)))
            return {'ok': True, 'excluded': count}
        if 'anchor_id' in p:
            anchor = int(p['anchor_id'])
            peers = {int(x) for x in p.get('peer_ids', [])} - {anchor}
            if not peers:
                raise HTTPException(400, 'Select an image in a duplicate group.')
            existing = {r[0] for r in conn.execute('SELECT id FROM images WHERE present=1')}
            if not (peers | {anchor}) <= existing:
                raise HTTPException(409, 'The duplicate group has changed. Refresh and try again.')
            with conn:
                conn.executemany('INSERT OR IGNORE INTO duplicate_exclusions(image_a,image_b,created_at) VALUES(?,?,?)',
                    ((min(anchor, peer), max(anchor, peer), time.time()) for peer in peers))
            return {'ok': True, 'excluded': len(peers)}
        ids = sorted(set(int(x) for x in p.get('ids',[])))
        if not 2 <= len(ids) <= 100: raise HTTPException(400,'Select 2–100 images.')
        for i,a in enumerate(ids):
            for b in ids[i+1:]:
                if p.get('restore'): image_library.remove_duplicate_exclusion(conn,a,b)
                else: image_library.set_not_duplicate(conn,a,b)
        return {'ok':True}
    finally:
        conn.close()

if __name__ == "__main__":
    main()
