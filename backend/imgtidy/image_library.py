"""Image-first library primitives for IMGTidy (isolated from legacy video tables).

This first image-backend milestone provides recursive discovery, metadata,
content hashing and disk-backed thumbnails. AI embeddings and UI/API wiring are
intentionally subsequent milestones.
"""
from __future__ import annotations

import hashlib
import os
import sqlite3
import time
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageOps, UnidentifiedImageError

# Optional HEIF decoder; normal installations do not require it.
try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass

IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff",
    ".gif", ".ico", ".avif", ".heic", ".heif", ".dng", ".cr2",
    ".cr3", ".nef", ".arw", ".raf", ".orf", ".rw2", ".psd", ".svg",
}
THUMBNAIL_MAX_SIDE = 400

RAW_EXTENSIONS = {".dng", ".cr2", ".cr3", ".nef", ".arw", ".raf", ".orf", ".rw2"}

@contextmanager
def open_image(path):
    """Use Pillow normally; optionally decode camera RAW files through rawpy."""
    path = Path(path)
    if path.suffix.lower() == ".svg":
        from .svg_decode import rasterize
        with rasterize(path) as im:
            yield im
    elif path.suffix.lower() in RAW_EXTENSIONS:
        try:
            import rawpy
        except ImportError as exc:
            raise RuntimeError("RAW decoding requires optional rawpy (see IMAGE_MILESTONE_17.md).") from exc
        with rawpy.imread(str(path)) as raw:
            pixels = raw.postprocess(use_camera_wb=True, output_bps=8)
        with Image.fromarray(pixels) as im:
            im.format = "RAW"
            yield im
    else:
        with Image.open(path) as im:
            yield im


def repair_thumbnail(source, target, size=400, quality=78):
    """Atomically regenerate only a preview, never update index records."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(suffix=".webp", dir=target.parent)
    os.close(fd)
    try:
        with open_image(source) as opened:
            image = ImageOps.exif_transpose(opened)
            image.thumbnail((size, size), Image.Resampling.LANCZOS)
            if image.mode not in ("RGB", "RGBA"):
                image = image.convert("RGBA" if "transparency" in image.info else "RGB")
            image.save(name, "WEBP", quality=quality, method=4)
        os.replace(name, target)
    finally:
        Path(name).unlink(missing_ok=True)


SCHEMA = """
CREATE TABLE IF NOT EXISTS image_folders (
    id INTEGER PRIMARY KEY, path TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name TEXT NOT NULL, added_at REAL NOT NULL, last_scan_at REAL,
    online INTEGER NOT NULL DEFAULT 1, removed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS images (
    id INTEGER PRIMARY KEY,
    folder_id INTEGER NOT NULL REFERENCES image_folders(id) ON DELETE CASCADE,
    filename TEXT NOT NULL COLLATE NOCASE, ext TEXT NOT NULL,
    size INTEGER NOT NULL, mtime REAL NOT NULL, present INTEGER NOT NULL DEFAULT 1,
    width INTEGER, height INTEGER, format TEXT, mode TEXT,
    sha256 TEXT, ahash TEXT, dominant_rgb TEXT, color_palette BLOB, thumbnail TEXT, indexed_at REAL,
    used INTEGER NOT NULL DEFAULT 0, used_at REAL,
    UNIQUE(folder_id, filename)
);
CREATE INDEX IF NOT EXISTS idx_images_folder ON images(folder_id, present);
CREATE INDEX IF NOT EXISTS idx_images_sha256 ON images(sha256);
CREATE INDEX IF NOT EXISTS idx_images_browse_name ON images(filename COLLATE NOCASE,id) WHERE present=1 AND thumbnail IS NOT NULL;
CREATE TABLE IF NOT EXISTS image_embeddings (
    image_id INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE,
    model_key TEXT NOT NULL, fingerprint TEXT NOT NULL, dim INTEGER NOT NULL,
    vector BLOB NOT NULL, created_at REAL NOT NULL,
    PRIMARY KEY(image_id, model_key)
);
CREATE INDEX IF NOT EXISTS idx_image_embeddings_model ON image_embeddings(model_key);
CREATE TABLE IF NOT EXISTS image_failures (
    image_id INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE,
    stage TEXT NOT NULL, error TEXT NOT NULL, failed_at REAL NOT NULL,
    PRIMARY KEY(image_id, stage)
);
CREATE TABLE IF NOT EXISTS person_measurements (
    image_id INTEGER PRIMARY KEY REFERENCES images(id) ON DELETE CASCADE,
    sha256 TEXT NOT NULL, model TEXT NOT NULL, confidence REAL NOT NULL, area REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sorting_decisions (
    sha256 TEXT PRIMARY KEY, decision TEXT NOT NULL CHECK(decision IN ('keep','reject')), updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sorting_examples (
    sha256 TEXT NOT NULL, model_key TEXT NOT NULL, fingerprint TEXT NOT NULL, dim INTEGER NOT NULL, vector BLOB NOT NULL,
    PRIMARY KEY(sha256,model_key,fingerprint)
);
CREATE TABLE IF NOT EXISTS duplicate_exclusions (
    id INTEGER PRIMARY KEY, image_a INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE,
    image_b INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE,
    created_at REAL NOT NULL, note TEXT,
    UNIQUE(image_a, image_b), CHECK(image_a < image_b)
);
"""


def connect_image_db(path: str | Path) -> sqlite3.Connection:
    """Open the separate image database; never reuses TokTidy's video DB."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=60)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.executescript(SCHEMA)
        # Additive migrations keep existing user libraries intact.
        if "removed" not in {r[1] for r in conn.execute("PRAGMA table_info(image_folders)")}:
            conn.execute("ALTER TABLE image_folders ADD COLUMN removed INTEGER NOT NULL DEFAULT 0")
        columns = {r[1] for r in conn.execute("PRAGMA table_info(images)")}
        if "used" not in columns:
            conn.execute("ALTER TABLE images ADD COLUMN used INTEGER NOT NULL DEFAULT 0")
        if "used_at" not in columns:
            conn.execute("ALTER TABLE images ADD COLUMN used_at REAL")
        if "dominant_rgb" not in columns:
            conn.execute("ALTER TABLE images ADD COLUMN dominant_rgb TEXT")
        if "color_palette" not in columns:
            conn.execute("ALTER TABLE images ADD COLUMN color_palette BLOB")
        conn.commit()
    except BaseException:
        conn.close()
        raise
    return conn


@dataclass
class ImageScanResult:
    folder: str
    discovered: int = 0
    added: int = 0
    changed: int = 0
    missing: int = 0
    offline: bool = False


def _iter_images(root: Path, extensions: set[str]) -> Iterable[tuple[str, os.stat_result]]:
    # os.walk is deliberately used without following directory symlinks, avoiding loops.
    for base, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [d for d in dirs if not (Path(base) / d).is_symlink()]
        for name in files:
            path = Path(base) / name
            if path.suffix.lower() not in extensions:
                continue
            try:
                st = path.stat()
                if path.is_file():
                    yield str(path.relative_to(root)), st
            except OSError:
                continue


def add_image_folder(conn: sqlite3.Connection, folder: str | Path) -> int:
    path = Path(folder).resolve()
    if not path.is_dir():
        raise NotADirectoryError(str(path))
    row = conn.execute("SELECT id,removed FROM image_folders WHERE path=?", (str(path),)).fetchone()
    if row:
        if row["removed"]:
            conn.execute("UPDATE image_folders SET removed=0,last_scan_at=NULL WHERE id=?", (row["id"],))
            conn.commit()
        return int(row["id"])
    cur = conn.execute(
        "INSERT INTO image_folders(path,name,added_at) VALUES(?,?,?)",
        (str(path), path.name or str(path), time.time()),
    )
    conn.commit()
    return int(cur.lastrowid)


def scan_image_folder(conn: sqlite3.Connection, folder_id: int,
                      extensions: set[str] | None = None) -> ImageScanResult:
    folder = conn.execute("SELECT * FROM image_folders WHERE id=? AND removed=0", (folder_id,)).fetchone()
    if not folder:
        raise LookupError(f"Unknown image folder id {folder_id}")
    root = Path(folder["path"])
    result = ImageScanResult(folder=folder["name"])
    if not root.is_dir():
        conn.execute("UPDATE image_folders SET online=0 WHERE id=?", (folder_id,))
        conn.commit()
        result.offline = True
        return result
    allowed = {e.lower() if e.startswith(".") else f".{e.lower()}" for e in (extensions or IMAGE_EXTENSIONS)}
    seen: set[str] = set()
    now = time.time()
    for relative, st in _iter_images(root, allowed):
        result.discovered += 1
        key = relative.casefold()
        seen.add(key)
        row = conn.execute(
            "SELECT id,size,mtime,present FROM images WHERE folder_id=? AND filename=?",
            (folder_id, relative),
        ).fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO images(folder_id,filename,ext,size,mtime) VALUES(?,?,?,?,?)",
                (folder_id, relative, Path(relative).suffix.lower(), st.st_size, st.st_mtime),
            )
            result.added += 1
        elif row["size"] != st.st_size or abs(row["mtime"] - st.st_mtime) >= 1:
            conn.execute(
                "UPDATE images SET size=?,mtime=?,present=1,width=NULL,height=NULL,format=NULL,"
                "mode=NULL,sha256=NULL,ahash=NULL,dominant_rgb=NULL,color_palette=NULL,thumbnail=NULL,indexed_at=NULL WHERE id=?",
                (st.st_size, st.st_mtime, row["id"]),
            )
            conn.execute("DELETE FROM image_embeddings WHERE image_id=?", (row["id"],))
            result.changed += 1
        elif not row["present"]:
            conn.execute("UPDATE images SET present=1 WHERE id=?", (row["id"],))
    rows = conn.execute("SELECT id,filename,present FROM images WHERE folder_id=?", (folder_id,)).fetchall()
    for row in rows:
        if row["present"] and row["filename"].casefold() not in seen:
            conn.execute("UPDATE images SET present=0 WHERE id=?", (row["id"],))
            result.missing += 1
    conn.execute("UPDATE image_folders SET online=1,last_scan_at=? WHERE id=?", (now, folder_id))
    conn.commit()
    return result


def _sha256(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while True:
            block = stream.read(chunk_size)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def _pixels(image):
    # Pillow 12.1+ exposes the replacement for getdata; retain Pillow 11 support.
    flattened = getattr(image, "get_flattened_data", None)
    return flattened() if flattened is not None else image.getdata()


def _average_hash(image: Image.Image, side: int = 8) -> str:
    gray = ImageOps.grayscale(image).resize((side, side), Image.Resampling.LANCZOS)
    values = list(_pixels(gray))
    average = sum(values) / len(values)
    bits = 0
    for value in values:
        bits = (bits << 1) | int(value >= average)
    return f"{bits:0{side * side // 4}x}"


def color_palette(image: Image.Image) -> bytes:
    """Compact weighted palette: RGB and pixel count (16-bit) per cluster."""
    import struct
    sample = image.copy()
    sample.thumbnail((48, 48), Image.Resampling.BOX)
    if sample.mode == "RGBA" or "transparency" in sample.info:
        rgba = sample.convert("RGBA")
        pixels = [p[:3] for p in _pixels(rgba) if p[3] >= 128]
        if not pixels:
            return b""
        sample = Image.new("RGB", (len(pixels), 1))
        sample.putdata(pixels)
    else:
        sample = sample.convert("RGB")
    quantized = sample.quantize(colors=16, method=Image.Quantize.MEDIANCUT)
    palette = quantized.getpalette()
    return b"".join(struct.pack("<BBBH", *palette[3*i:3*i+3], count)
                    for count, i in quantized.getcolors() if count)


def palette_score(palette: bytes, target: tuple[int, int, int]) -> float:
    """Rank by colour coverage, weighted by smooth RGB distance."""
    import math
    import struct
    total = score = 0
    for r, g, b, count in struct.iter_unpack("<BBBH", palette):
        d2 = (r-target[0])**2 + (g-target[1])**2 + (b-target[2])**2
        score += count * math.exp(-d2 / (2 * 55**2))
        total += count
    return score / total if total else 0.0


def index_image(conn: sqlite3.Connection, image_id: int, thumbnail_root: str | Path,
                max_side: int = THUMBNAIL_MAX_SIDE, quality: int = 78) -> dict:
    """Create a compact WebP thumbnail and basic metadata for one image.

    Original files are opened read-only and never modified. The source decode is
    transient; only the resized thumbnail is retained on disk.
    """
    row = conn.execute(
        "SELECT i.*,f.path AS folder_path FROM images i JOIN image_folders f ON f.id=i.folder_id "
        "WHERE i.id=? AND i.present=1", (image_id,),
    ).fetchone()
    if not row:
        raise LookupError(f"Image {image_id} is not present in the library")
    source = Path(row["folder_path"]) / row["filename"]
    if not source.is_file():
        raise FileNotFoundError(str(source))
    thumb_root = Path(thumbnail_root)
    thumb_dir = thumb_root / f"{image_id // 1000:04d}"
    thumb_dir.mkdir(parents=True, exist_ok=True)
    thumb_path = thumb_dir / f"{image_id}.webp"
    with open_image(source) as opened:
        # Multi-frame files use their first frame for the library thumbnail.
        try:
            opened.seek(0)
        except EOFError:
            pass
        image = ImageOps.exif_transpose(opened)
        width, height = image.size
        image_format, mode = opened.format, opened.mode
        ahash = _average_hash(image)
        # Average colour from a tiny RGB sample: inexpensive and stable for palette search.
        sample = image.convert("RGB").copy()
        sample.thumbnail((32, 32), Image.Resampling.BILINEAR)
        pixels = list(_pixels(sample))
        dominant_rgb = ",".join(str(round(sum(px[i] for px in pixels) / max(1, len(pixels)))) for i in range(3))
        palette = color_palette(image)
        image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        if image.mode not in ("RGB", "RGBA"):
            image = image.convert("RGBA" if "transparency" in image.info else "RGB")
        image.save(thumb_path, "WEBP", quality=quality, method=4)
    digest = _sha256(source)
    conn.execute(
        "UPDATE images SET width=?,height=?,format=?,mode=?,sha256=?,ahash=?,dominant_rgb=?,color_palette=?,thumbnail=?,indexed_at=? "
        "WHERE id=?",
        (width, height, image_format, mode, digest, ahash, dominant_rgb, palette, str(thumb_path), time.time(), image_id),
    )
    conn.commit()
    return {"id": image_id, "width": width, "height": height, "format": image_format,
            "thumbnail": str(thumb_path), "thumbnail_bytes": thumb_path.stat().st_size,
            "sha256": digest, "ahash": ahash}


def set_not_duplicate(conn: sqlite3.Connection, image_a: int, image_b: int,
                      note: str | None = None) -> None:
    """Persist a reversible pair-specific duplicate exclusion."""
    if image_a == image_b:
        raise ValueError("An image cannot be excluded as a duplicate of itself")
    a, b = sorted((int(image_a), int(image_b)))
    exists = conn.execute("SELECT COUNT(*) FROM images WHERE id IN (?,?)", (a, b)).fetchone()[0]
    if exists != 2:
        raise LookupError("Both images must exist in the library")
    conn.execute(
        "INSERT OR IGNORE INTO duplicate_exclusions(image_a,image_b,created_at,note) VALUES(?,?,?,?)",
        (a, b, time.time(), note),
    )
    conn.commit()


def remove_duplicate_exclusion(conn: sqlite3.Connection, image_a: int, image_b: int) -> bool:
    a, b = sorted((int(image_a), int(image_b)))
    cur = conn.execute("DELETE FROM duplicate_exclusions WHERE image_a=? AND image_b=?", (a, b))
    conn.commit()
    return cur.rowcount > 0


def are_marked_not_duplicate(conn: sqlite3.Connection, image_a: int, image_b: int) -> bool:
    a, b = sorted((int(image_a), int(image_b)))
    return conn.execute(
        "SELECT 1 FROM duplicate_exclusions WHERE image_a=? AND image_b=?", (a, b)
    ).fetchone() is not None


def mark_image_used(conn: sqlite3.Connection, image_id: int, used: bool = True) -> bool:
    cur = conn.execute("UPDATE images SET used=?, used_at=? WHERE id=? AND present=1",
                       (1 if used else 0, time.time() if used else None, int(image_id)))
    conn.commit()
    return cur.rowcount > 0


def reset_used_images(conn: sqlite3.Connection, folder_id: int | None = None) -> int:
    if folder_id is None:
        cur = conn.execute("UPDATE images SET used=0, used_at=NULL WHERE used=1")
    else:
        cur = conn.execute("UPDATE images SET used=0, used_at=NULL WHERE used=1 AND folder_id=?", (int(folder_id),))
    conn.commit()
    return cur.rowcount


def record_image_failure(conn: sqlite3.Connection, image_id: int, stage: str, error: str) -> None:
    conn.execute("INSERT OR REPLACE INTO image_failures(image_id,stage,error,failed_at) VALUES(?,?,?,?)",
                 (int(image_id), str(stage), str(error)[:1000], time.time()))
    conn.commit()


def clear_image_failure(conn: sqlite3.Connection, image_id: int, stage: str | None = None) -> None:
    if stage is None:
        conn.execute("DELETE FROM image_failures WHERE image_id=?", (int(image_id),))
    else:
        conn.execute("DELETE FROM image_failures WHERE image_id=? AND stage=?", (int(image_id), str(stage)))
    conn.commit()


def trim_preview_cache(conn, root, limit_bytes):
    """Explicit maintenance; remove only canonical, reproducible cached previews."""
    root = Path(root).resolve()
    cache = root / 'thumbnails'
    if cache.is_symlink() or cache.resolve() != cache:
        raise ValueError('Thumbnail directory must not be a symbolic link.')
    folders = [Path(r[0]).resolve() for r in conn.execute('SELECT path FROM image_folders')]
    if any(f == cache or f in cache.parents or cache in f.parents for f in folders):
        raise ValueError('An indexed folder overlaps the preview cache. No previews removed.')
    total = 0
    candidates = []
    for row in conn.execute('SELECT i.id,i.thumbnail,i.filename,i.size,i.mtime,i.color_palette,i.sha256,f.path FROM images i JOIN image_folders f ON f.id=i.folder_id WHERE i.present=1 AND i.thumbnail IS NOT NULL'):
        path = cache / f'{row["id"] // 1000:04d}' / f'{row["id"]}.webp'
        if Path(row['thumbnail']) != path or path.resolve() != path or path.is_symlink():
            continue
        try:
            st = path.stat()
            if not path.is_file(): continue
            if not row['color_palette'] or not row['sha256']: continue
            candidates.append((st.st_mtime, row['id'], path, st.st_size, Path(row['path']), row['filename'], row['size'], row['mtime']))
        except OSError:
            continue
    for base, dirs, files in os.walk(cache, followlinks=False):
        dirs[:] = [d for d in dirs if not (Path(base)/d).is_symlink()]
        for name in files:
            p = Path(base)/name
            try:
                if not p.is_symlink() and p.is_file(): total += p.stat().st_size
            except OSError: pass
    before = total
    removed = skipped = 0
    for _, _, path, size, folder, filename, source_size, mtime in sorted(candidates):
        if total <= limit_bytes: break
        try:
            source = (folder / filename).resolve()
            st = source.stat()
            if folder.resolve() not in source.parents or cache in source.parents or not source.is_file() or st.st_size != source_size or abs(st.st_mtime-mtime)>=1:
                skipped += 1; continue
            if path.resolve()!=path or path.is_symlink() or path.stat().st_size!=size:
                skipped += 1; continue
            path.unlink()
            total -= size; removed += 1
        except OSError:
            skipped += 1
    return {'before_bytes':before,'after_bytes':total,'removed':removed,'skipped':skipped,'target_met':total<=limit_bytes}
