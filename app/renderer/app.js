/* IMGTidy - app page logic.
 * Talks to the Python engine over HTTP and to Electron through window.imgtidy.
 */
'use strict';

// ====================================================================== helpers
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmtNum = (n) => (n ?? 0).toLocaleString();
const fmtTime = (t) => (t == null ? '' : `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}`);
const fmtSize = (b) => (!b ? '' : b >= 1e9 ? `${(b / 1e9).toFixed(2)} GB` : b >= 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.round(b / 1e3)} KB`);
const fmtDuration = (s) => {
  if (s == null || !isFinite(s)) return '';
  if (s < 90) return `${Math.round(s)} s`;
  if (s < 5400) return `${Math.round(s / 60)} min`;
  return `${(s / 3600).toFixed(1)} h`;
};
const fileUrl = (p) => `file:///${encodeURI(p.replace(/\\/g, '/').replace(/^\/+/, '')).replace(/#/g, '%23').replace(/\?/g, '%3F')}`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const show = (el, on = true) => (typeof el === 'string' ? $(el) : el).classList.toggle('hidden', !on);
const PREMIERE_RISKY = new Set(['webm', 'mkv', 'flv', 'ts', 'm2ts', 'mts', '3gp', 'wmv']);
const GAP = 10;

const S = {
  api: null,
  state: null,
  settings: null,
  folders: [],
  checked: new Set(),       // ticked folder ids (empty = all folders)
  folderFilter: '',
  mode: 'video',            // search bar: video | audio
  image: null,              // { path } or { data } for picture search
  view: null,               // current result list from the engine
  spec: { mode: 'browse' }, // what produced the current view
  page: 0,
  items: [],
  byId: new Map(),
  sel: new Set(),
  lastIdx: null,
  seed: Math.floor(Math.random() * 1e9),
  job: null,
  jobWasRunning: false,
  trio: [null, null, null],
  lastDrag: null,
  imageFolders: [], imageItems: [], imageOffset: 0, imageTotal: 0, imageFolderIds: null, imageQuery: '', imageSelected: new Set(), imageAnchor: null, imageMode: false, imagePoll: null, imageSearchSpec: null, imageSearchSeq: 0, imageIndexPhase: 'idle', imageWasRunning: false, imageAiWasRunning: false, imageModelQueue: [], imageModelPos: 0, imageResultsAll: [], imageSort: 'relevance', imageSortDesc: true,
};

// ====================================================================== engine calls
async function api(path, body, method) {
  const opt = { method: method || (body !== undefined ? 'POST' : 'GET'), headers: { 'x-imgtidy-token': S.api.token } };
  if (body !== undefined) {
    opt.headers['content-type'] = 'application/json';
    opt.body = JSON.stringify(body);
  }
  let res;
  for (let attempt = 0; ; attempt++) {
    try {
      res = await fetch(S.api.url + path, opt);
      break;
    } catch (e) {
      if (attempt >= 3) throw new Error('Lost connection to the IMGTidy engine.');
      await sleep(400 * (attempt + 1));
    }
  }
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { /* not json */ }
  if (!res.ok) {
    const err = new Error((data && data.detail) || text || `HTTP ${res.status}`);
    err.status = res.status;
    throw err;
  }
  return data;
}

// ====================================================================== small UI pieces
function toast(msg, kind = '', ms = 4500) {
  const t = document.createElement('div');
  t.className = `toast ${kind}`;
  t.textContent = msg;
  $('toasts').appendChild(t);
  setTimeout(() => t.remove(), kind === 'error' ? Math.max(ms, 9000) : ms);
  return t;
}
const fail = (e) => toast(e.message || String(e), 'error');

function confirmBox(title, text, okLabel = 'OK', danger = false) {
  return new Promise((resolve) => {
    $('dlgTitle').textContent = title;
    $('dlgText').textContent = text;
    $('dlgOk').textContent = okLabel;
    $('dlgOk').classList.toggle('danger', danger);
    show('dialog');
    const done = (v) => {
      show('dialog', false);
      $('dlgOk').onclick = $('dlgCancel').onclick = null;
      resolve(v);
    };
    $('dlgOk').onclick = () => done(true);
    $('dlgCancel').onclick = () => done(false);
  });
}

function openMenu(x, y, entries) {
  const m = $('menu');
  m.innerHTML = '';
  for (const e of entries) {
    if (e === '-') { m.appendChild(document.createElement('hr')); continue; }
    const b = document.createElement('button');
    b.textContent = e.label;
    b.disabled = !!e.disabled;
    if (e.danger) b.classList.add('danger');
    b.onclick = () => { closeMenu(); e.action(); };
    m.appendChild(b);
  }
  show(m);
  const r = m.getBoundingClientRect();
  m.style.left = `${Math.min(x, window.innerWidth - r.width - 6)}px`;
  m.style.top = `${Math.min(y, window.innerHeight - r.height - 6)}px`;
}
function closeMenu() { show('menu', false); }

function screen(name) {
  for (const id of ['boot', 'fatal', 'welcome', 'cacheProblem']) show(id, id === name);
  show('main', name === 'main');
}

// ====================================================================== start-up
async function boot() {
  screen('boot');
  $('bootMsg').textContent = 'Starting the engine…';
  const info = await window.imgtidy.backend();
  if (!info.ok) return showFatal(info.error, info.log);
  S.api = info;
  await route();
}

async function route(retried = false) {
  try {
    S.state = await api('/api/state');
    S.settings = await api('/api/settings');
  } catch (e) {
    if (!retried) {
      // the engine may have stopped; start a fresh one once before giving up
      $('bootMsg').textContent = 'Restarting the engine…';
      const info = await window.imgtidy.restartBackend();
      if (info.ok) { S.api = info; return route(true); }
    }
    return showFatal(e.message, await window.imgtidy.backendLog());
  }
  if (S.state.ready) return enterMain();
  if (S.settings.paths && S.settings.paths.database) {
    // hide command-line hints; the buttons below do the same thing
    $('cpMsg').textContent = cacheMessage(S.state.error);
    return screen('cacheProblem');
  }
  screen('welcome');
  wizardStep(1);
}

// The engine's messages include command-line hints; the app's buttons do the same job.
function cacheMessage(err) {
  return (err || '').split('\n')
    .filter((l) => !/^\s*imgtidy /.test(l) && !/^If you moved it/.test(l)).join('\n');
}

function showFatal(msg, log) {
  screen('fatal');
  $('fatalMsg').textContent = msg || 'Unknown error';
  $('fatalLog').textContent = (log || []).join('\n');
}

$('fatalRetry').onclick = async () => {
  screen('boot');
  $('bootMsg').textContent = 'Restarting the engine…';
  const info = await window.imgtidy.restartBackend();
  if (!info.ok) return showFatal(info.error, info.log);
  S.api = info;
  await route();
};
$('fatalCopy').onclick = async () => {
  const appInfo = await window.imgtidy.appInfo();
  await window.imgtidy.copyText(`IMGTidy start-up error\n${JSON.stringify(appInfo, null, 1)}\n\n${$('fatalMsg').textContent}\n\n${$('fatalLog').textContent}`);
  toast('Copied. Paste it into the chat.', 'ok');
};
$('fatalLogs').onclick = () => window.imgtidy.openLogs();

window.imgtidy.onBackendExit((d) => {
  showFatal(`The IMGTidy engine stopped unexpectedly (exit code ${d.code}). Press “Try again” to restart it; your library is safe.`, d.log);
});

// ====================================================================== first-run wizard
let wizardCache = null;
function wizardStep(n) {
  document.querySelectorAll('.wstep').forEach((el) => show(el, el.dataset.step === String(n)));
  document.querySelectorAll('.steps li').forEach((li) => {
    const s = Number(li.dataset.step);
    li.classList.toggle('current', s === n);
    li.classList.toggle('done', s < n);
  });
}

$('wPickCache').onclick = async () => {
  const [dir] = await window.imgtidy.pickFolder({ title: 'Where should the IMGTidy cache go?' });
  if (!dir) return;
  const base = dir.replace(/[\\/]+$/, '');
  // Use a folder named like "IMGTidy Cache" as-is; otherwise make one inside the chosen folder.
  wizardCache = /tok[\s_-]*tidy[\s_-]*cache$/i.test(base) ? base : `${base}\\IMGTidy Cache`;
  $('wCachePath').textContent = wizardCache;
  $('wCachePath').classList.remove('muted');
  $('wCreate').disabled = false;
};

$('wCreate').onclick = async () => {
  $('wCreate').disabled = true;
  try {
    S.state = await api('/api/setup/init', { cache: wizardCache });
    S.settings = await api('/api/settings');
    wizardStep(2);
  } catch (e) {
    fail(e);
    $('wCreate').disabled = false;
  }
};

$('wExisting').onclick = async () => {
  const file = await window.imgtidy.pickFile({ title: 'Find your library.db', filters: [{ name: 'IMGTidy library', extensions: ['db'] }] });
  if (!file) return;
  await relinkPart('database', file);
};

async function wizardAdd() {
  try {
    const dirs = await window.imgtidy.pickFolder({ title: 'Choose image folders', multi: true });
    if (!dirs || !dirs.length) return;
    await imageApi('/api/images/folders/add', { paths: dirs });
    const folders = await imageApi('/api/images/folders');
    $('wFolderList').innerHTML = folders.map((f) => `<li>${esc(f.name)} <span class="muted">— ${fmtNum(f.images || 0)} images</span></li>`).join('');
    $('wToStep3').disabled = folders.length === 0;
  } catch (e) { fail(e); }
}
$('wAddFolders').onclick = wizardAdd;
$('wAddParent').classList.add('hidden');
$('wToStep3').onclick = () => wizardStep(3);
$('wSkip').onclick = async () => { await route(); await openImagesWorkspace(); };
$('wIndexAll').onclick = async () => {
  try {
    await route();
    await imageApi('/api/images/folders/scan', {});
    await imageApi('/api/images/index/start', {});
    await openImagesWorkspace();
  } catch (e) { fail(e); await openImagesWorkspace(); }
};
$('wIndexTest').onclick = async () => { await route(); await openImagesWorkspace(); };

// ====================================================================== cache problem screen
async function relinkPart(part, path) {
  try {
    const st = await api('/api/cache/relink', { part, path });
    toast(`${part} relinked.`, 'ok');
    if (st.ready) await route();
    else $('cpMsg').textContent = cacheMessage(st.error);
  } catch (e) { fail(e); }
}
document.querySelectorAll('[data-relink]').forEach((b) => {
  b.onclick = async () => {
    const part = b.dataset.relink;
    let p;
    if (part === 'database') {
      p = await window.imgtidy.pickFile({ title: 'Find library.db', filters: [{ name: 'IMGTidy library', extensions: ['db'] }] });
    } else {
      [p] = await window.imgtidy.pickFolder({ title: `Find the ${part} folder` });
    }
    if (p) await relinkPart(part, p);
  };
});
$('cpRetry').onclick = () => route();
$('cpNew').onclick = async () => {
  const ok = await confirmBox('Start a new library?',
    'Your old cache stays on disk but will no longer be used. Your videos are never touched.', 'Start new', true);
  if (!ok) return;
  screen('welcome');
  wizardStep(1);
  $('wCreate').onclick = async () => {
    try {
      S.state = await api('/api/setup/init', { cache: wizardCache, force: true });
      wizardStep(2);
    } catch (e) { fail(e); }
  };
};

// ====================================================================== main screen
let mainStarted = false;
async function enterMain() {
  // IMGTidy opens directly into its image-first workspace. The inherited
  // video workspace remains isolated in the source for compatibility, but is
  // not the default user experience for this separate image application.
  screen('main');
  await openImagesWorkspace();
}

function prefs() { return S.settings.app; }

function applyPrefs() {
  const p = prefs();
  $('sortSel').value = p.sort || 'name';
  $('sortDir').textContent = p.sort_desc ? '↓' : '↑';
  $('hideUsed').checked = !!p.hide_used;
  $('showDetails').checked = !!p.show_details;
  document.body.classList.toggle('no-details', !p.show_details);
  $('tileSize').value = p.tile_width || 170;
  $('pageSize').value = p.page_size || 500;
  $('pageSizeOut').textContent = p.page_size || 500;
  syncSortControls();
}

const BOTH = 'both';
function modelLabel(key) {
  if (key === BOTH) return 'Both models';
  const m = S.state.models[key];
  return m ? m.label : '';
}

function fillModelSelect() {
  const models = S.state.models;
  const on = Object.entries(models).filter(([, m]) => m.enabled);
  let opts = on.map(([k, m]) => `<option value="${esc(k)}">${esc(m.label)}</option>`).join('');
  if (on.length > 1) opts += `<option value="${BOTH}">Both models</option>`;
  const current = $('modelSel').value;
  $('modelSel').innerHTML = opts || '<option value="">No model enabled</option>';
  const def = S.settings.default_model;
  const valid = (k) => (k === BOTH ? on.length > 1 : !!(models[k] && models[k].enabled));
  if (valid(def)) $('modelSel').value = def;
  else if (valid(current)) $('modelSel').value = current;
}

const savePrefs = (() => {
  let timer = null;
  let pending = {};
  return (patch) => {
    Object.assign(pending, patch);
    Object.assign(S.settings.app, patch);
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const body = { app: pending };
      pending = {};
      try { S.settings = await api('/api/settings', body); } catch (e) { fail(e); }
    }, 500);
  };
})();

// ====================================================================== folders
async function loadFolders() {
  try {
    S.folders = await api('/api/folders');
  } catch (e) { return fail(e); }
  const ids = new Set(S.folders.map((f) => f.id));
  for (const id of [...S.checked]) if (!ids.has(id)) S.checked.delete(id);
  renderFolders();
}

function renderFolders() {
  const q = S.folderFilter.toLowerCase();
  const list = S.folders.filter((f) => !q || f.name.toLowerCase().includes(q));
  $('folderList').innerHTML = list.map((f) => {
    const pct = f.clips ? Math.round((f.indexed / f.clips) * 100) : 0;
    const done = f.clips > 0 && f.indexed === f.clips;
    const flags = [];
    if (!f.online) flags.push('<span class="bad">offline</span>');
    if (f.failed) flags.push(`<span class="bad">${fmtNum(f.failed)} failed</span>`);
    if (!done && f.clips) flags.push(`${pct}% indexed`);
    if (f.searchable < f.clips && f.searchable > 0 && !done) flags.push(`${fmtNum(f.searchable)} searchable`);
    return `<li class="folder${S.checked.has(f.id) ? ' checked' : ''}${f.online ? '' : ' offline'}" data-id="${f.id}" title="${esc(f.path)}">
      <input type="checkbox" ${S.checked.has(f.id) ? 'checked' : ''} tabindex="-1">
      <span>${esc(f.name)}</span><em>${fmtNum(f.clips)}</em>
      <div class="mini${done ? '' : ' partial'}"><div style="width:${pct}%"></div></div>
      ${flags.length ? `<div class="flags">${flags.join(' · ')}</div>` : ''}
    </li>`;
  }).join('') || `<li class="muted small" style="padding:8px">${S.folders.length ? 'No folders match.' : 'No folders yet. Click + Add.'}</li>`;
  $('allFolders').checked = S.checked.size === 0;
  const total = S.folders.reduce((a, f) => a + f.clips, 0);
  $('allCount').textContent = fmtNum(total);
  const n = S.checked.size;
  $('ixScope').textContent = n ? `In ${n} ticked folder${n > 1 ? 's' : ''}` : 'In all folders';
  const failed = S.folders.reduce((a, f) => a + f.failed, 0);
  $('ixFailed').textContent = `${fmtNum(failed)} failed clip${failed === 1 ? '' : 's'}`;
  show('ixFailed', failed > 0);
}

$('folderFilter').oninput = (e) => { S.folderFilter = e.target.value; renderFolders(); };
$('allFolders').onchange = () => {
  S.checked.clear();
  renderFolders();
  rerun();
};
$('folderList').onclick = (e) => {
  const li = e.target.closest('.folder');
  if (!li) return;
  const id = Number(li.dataset.id);
  if (e.ctrlKey || e.target.type === 'checkbox') {
    if (S.checked.has(id)) S.checked.delete(id); else S.checked.add(id);
  } else {
    // plain click = just this folder (click again to go back to all)
    if (S.checked.size === 1 && S.checked.has(id)) S.checked.clear();
    else { S.checked.clear(); S.checked.add(id); }
  }
  renderFolders();
  rerun();
};
$('folderList').oncontextmenu = (e) => {
  const li = e.target.closest('.folder');
  if (!li) return;
  e.preventDefault();
  const f = S.folders.find((x) => x.id === Number(li.dataset.id));
  if (!f) return;
  const busy = S.job && S.job.running;
  openMenu(e.clientX, e.clientY, [
    { label: 'Index this folder', disabled: busy, action: () => startIndex({ ids: [f.id] }) },
    { label: 'Test run (first 50 clips)', disabled: busy, action: () => startIndex({ ids: [f.id], limit: 50 }) },
    { label: 'Show in Explorer', action: () => window.imgtidy.openPath(f.path) },
    '-',
    { label: 'Folder moved or renamed…', disabled: busy, action: () => relinkFolder(f) },
    { label: 'Clear used markers', action: () => resetUsed([f.id]) },
    '-',
    { label: 'Remove from library…', danger: true, disabled: busy, action: () => removeFolder(f) },
  ]);
};

async function addFolders(parent) {
  try {
    if (parent) {
      const [dir] = await window.imgtidy.pickFolder({ title: 'Choose the folder that contains your TikTok folders' });
      if (!dir) return;
      const r = await api('/api/folders/add', { parent: dir });
      toast(`Added ${r.added.length} folder(s)${r.skipped ? ` (skipped ${r.skipped} without videos or already added)` : ''}.`, 'ok');
    } else {
      const dirs = await window.imgtidy.pickFolder({ title: 'Choose TikTok folders', multi: true });
      if (!dirs.length) return;
      const r = await api('/api/folders/add', { paths: dirs });
      toast(`Added ${r.added.length} folder(s).`, 'ok');
    }
    await loadFolders();
    rerun();
  } catch (e) { fail(e); }
}
$('addFolderBtn').onclick = (e) => {
  const r = e.target.getBoundingClientRect();
  openMenu(r.left, r.bottom + 4, [
    { label: 'Add folders…', action: () => addFolders(false) },
    { label: 'Add every folder inside…', action: () => addFolders(true) },
  ]);
};

async function relinkFolder(f) {
  const [dir] = await window.imgtidy.pickFolder({ title: `Where is "${f.name}" now?` });
  if (!dir) return;
  try {
    const r = await api(`/api/folders/${f.id}/relink`, { path: dir });
    toast(`Relinked. ${r.summary}`, 'ok');
    await loadFolders();
    rerun();
  } catch (e) { fail(e); }
}

async function removeFolder(f) {
  const ok = await confirmBox(`Remove "${f.name}"?`,
    `IMGTidy will forget this folder and delete its previews and search data (${fmtNum(f.clips)} clips). Your videos are not touched.`,
    'Remove', true);
  if (!ok) return;
  try {
    await api(`/api/folders/${f.id}/remove`, {});
    S.checked.delete(f.id);
    await loadFolders();
    rerun();
  } catch (e) { fail(e); }
}

async function resetUsed(folderIds) {
  const what = folderIds ? `${folderIds.length} folder(s)` : 'the whole library';
  const ok = await confirmBox('Clear used markers?', `This clears the used markers in ${what}.`, 'Clear');
  if (!ok) return;
  try {
    const r = await api('/api/used/reset', folderIds ? { folder_ids: folderIds } : {});
    toast(`Cleared ${fmtNum(r.cleared)} markers.`, 'ok');
    rerun({ keepPage: true });
  } catch (e) { fail(e); }
}

// ====================================================================== indexing panel
async function startIndex({ ids, all, limit } = {}) {
  const folderIds = all ? null : (ids || (S.checked.size ? [...S.checked] : null));
  try {
    await api('/api/index/start', { folder_ids: folderIds, limit: limit || null });
    toast(limit ? `Test run started (first ${limit} clips per folder).` : 'Indexing started. You can keep working.', 'ok');
    pollIndex(true);
  } catch (e) { fail(e); }
}
$('ixStart').onclick = () => startIndex({});
$('ixTest').onclick = () => startIndex({ limit: 50 });
$('ixStop').onclick = async () => {
  $('ixStop').disabled = true;
  $('ixStop').textContent = 'Stopping after the current clips…';
  try { await api('/api/index/stop', {}); } catch (e) { fail(e); }
};
$('ixLogToggle').onclick = () => {
  const on = $('ixLog').classList.contains('hidden');
  show('ixLog', on);
  $('ixLogToggle').textContent = on ? 'Hide log' : 'Show log';
};
$('ixFailed').onclick = () => openSettings('library');

let pollTimer = null;
let pollTick = 0;
let pollGen = 0;
async function pollIndex(now) {
  clearTimeout(pollTimer);
  const gen = ++pollGen;
  if (now) await sleep(300);
  let st = null;
  try { st = await api('/api/index/status'); } catch { /* engine busy or gone */ }
  if (gen !== pollGen) return;
  if (st) {
    S.job = st.job;
    renderIndex(st);
    const running = !!(st.job && st.job.running);
    pollTick++;
    if (running && pollTick % 4 === 0) loadFolders();
    if (S.jobWasRunning && !running) {
      await loadFolders();
      const j = st.job;
      if (j.error) toast(`Indexing stopped with an error:\n${j.error}`, 'error');
      else toast(j.result === 'stopped' ? 'Indexing paused. Press "Index new clips" to continue.' : 'Indexing finished.', 'ok');
      if (S.spec.mode === 'browse') rerun({ keepPage: true });
    }
    S.jobWasRunning = running;
  }
  if (gen === pollGen) pollTimer = setTimeout(() => pollIndex(), S.job && S.job.running ? 1500 : 6000);
}

function renderIndex(st) {
  const j = st.job;
  const running = !!(j && j.running);
  show('ixIdle', !running);
  show('ixRun', running);
  if (running) {
    $('ixFolder').textContent = j.folder_total ? `Folder ${j.folder_n} of ${j.folder_total}: ${j.folder}` : 'Starting…';
    $('ixStep').textContent = j.step || '';
    const pct = j.total ? (j.done / j.total) * 100 : 0;
    $('ixBar').style.width = `${pct}%`;
    const bits = [];
    if (j.total) bits.push(`${fmtNum(j.done)} / ${fmtNum(j.total)}`);
    if (j.rate) bits.push(j.rate >= 1 ? `${j.rate.toFixed(1)} clips/s` : `${(1 / j.rate).toFixed(1)} s/clip`);
    if (j.eta) bits.push(`~${fmtDuration(j.eta)} left in this step`);
    if (j.step_failed) bits.push(`${j.step_failed} failed`);
    $('ixNums').textContent = bits.join(' · ');
    $('ixStop').disabled = !!j.stopping;
    $('ixStop').textContent = j.stopping ? 'Stopping after the current clips…' : 'Stop';
  } else {
    $('ixStop').disabled = false;
    $('ixStop').textContent = 'Stop';
    if (j && j.finished) {
      const when = new Date(j.finished * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
      $('ixLast').textContent = j.error ? `Last run failed at ${when}.` :
        j.result === 'stopped' ? `Paused at ${when}. Press the button to continue.` : `Last run finished at ${when}.`;
    }
  }
  if (!$('ixLog').classList.contains('hidden')) {
    const atBottom = $('ixLog').scrollTop + $('ixLog').clientHeight >= $('ixLog').scrollHeight - 10;
    $('ixLog').textContent = (st.log || []).join('\n');
    if (atBottom) $('ixLog').scrollTop = $('ixLog').scrollHeight;
  }
}

// ====================================================================== search & views
function setMode(mode) {
  S.mode = mode;
  $('modeVideo').classList.toggle('on', mode === 'video');
  $('modeAudio').classList.toggle('on', mode === 'audio');
  document.body.classList.toggle('audio-mode', mode === 'audio');
  $('q').placeholder = mode === 'audio'
    ? 'Words someone says, e.g. outfit check'
    : "Describe what you're looking for, e.g. red dress + beach";
  $('q').focus();
}
$('modeVideo').onclick = () => setMode('video');
$('modeAudio').onclick = () => setMode('audio');

function runSearch() {
  const q = $('q').value.trim();
  if (S.mode === 'audio') {
    if (!q) return toast('Type a word or phrase to search for.');
    return runView({ mode: 'audio', query: q });
  }
  const exclude = $('qNot').value.split(',').map((s) => s.trim()).filter(Boolean);
  if (S.image) {
    return runView({ mode: 'image', image_path: S.image.path, image_data: S.image.data, exclude, label: S.image.name });
  }
  if (!q) return runView({ mode: 'browse' });
  return runView({ mode: 'text', query: q, exclude });
}
$('searchBtn').onclick = runSearch;
$('q').onkeydown = (e) => { if (e.key === 'Enter') runSearch(); };
$('qNot').onkeydown = (e) => { if (e.key === 'Enter') runSearch(); };
$('modelSel').onchange = () => { if (['text', 'image', 'similar'].includes(S.spec.mode)) rerun(); };

// ---------------------------------------------------------------------- colour picker
// In-app picker (the Windows colour dialog can't have an Apply button).
// Starts on white every time the app opens; Apply searches and keeps it open.
const ColorPicker = (() => {
  const PRESETS = [
    ['#ffffff', 'White'], ['#111111', 'Black'], ['#8a8a8a', 'Grey'], ['#d9c3a0', 'Beige'],
    ['#7a4a2a', 'Brown'], ['#d7262e', 'Red'], ['#f07b1f', 'Orange'], ['#f2d027', 'Yellow'],
    ['#3f9e45', 'Green'], ['#1fb5c9', 'Teal'], ['#2f5fd0', 'Blue'], ['#1c2a55', 'Navy'],
    ['#7b3fb8', 'Purple'], ['#f06aa6', 'Pink'],
  ];
  let h = 0, sat = 0, val = 1;   // white

  const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
  function toHex() {
    const f = (n) => {
      const k = (n + h / 60) % 6;
      return val - val * sat * Math.max(0, Math.min(k, 4 - k, 1));
    };
    return '#' + [f(5), f(3), f(1)].map((c) => Math.round(c * 255).toString(16).padStart(2, '0')).join('');
  }
  function fromHex(hex) {
    const m = /^#?([0-9a-f]{6}|[0-9a-f]{3})$/i.exec(hex.trim());
    if (!m) return false;
    let t = m[1];
    if (t.length === 3) t = t.split('').map((c) => c + c).join('');
    const [r, g, b] = [0, 2, 4].map((i) => parseInt(t.slice(i, i + 2), 16) / 255);
    const mx = Math.max(r, g, b), d = mx - Math.min(r, g, b);
    let hue = h;   // keep hue for greys so the slider doesn't jump
    if (d) {
      hue = mx === r ? ((g - b) / d) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
      hue = (hue * 60 + 360) % 360;
    }
    h = hue; sat = mx ? d / mx : 0; val = mx;
    return true;
  }
  function render(skipInput) {
    const hex = toHex();
    $('cpSV').style.backgroundColor = `hsl(${h}, 100%, 50%)`;
    $('cpSVKnob').style.left = `${sat * 100}%`;
    $('cpSVKnob').style.top = `${(1 - val) * 100}%`;
    $('cpHueKnob').style.left = `${(h / 360) * 100}%`;
    $('cpPreview').style.background = hex;
    $('colorDot').style.background = hex;
    if (!skipInput) { $('cpHex').value = hex.toUpperCase(); $('cpHex').classList.remove('bad'); }
    $('cpSwatches').querySelectorAll('button').forEach((b) => b.classList.toggle('on', b.dataset.hex === hex));
  }
  function drag(el, onMove) {
    el.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      el.setPointerCapture(e.pointerId);
      const move = (ev) => {
        const r = el.getBoundingClientRect();
        onMove(clamp((ev.clientX - r.left) / r.width, 0, 1), clamp((ev.clientY - r.top) / r.height, 0, 1));
        render();
      };
      move(e);
      el.onpointermove = move;
      el.onpointerup = el.onpointercancel = () => { el.onpointermove = null; };
    });
  }
  function apply() {
    if (!fromHex($('cpHex').value)) { $('cpHex').classList.add('bad'); return; }
    render();
    runView({ mode: 'color', color: toHex() });
  }
  function isOpen() { return !$('colorPop').classList.contains('hidden'); }
  function open() {
    show('colorPop', true);
    $('colorBtn').classList.add('open');
    $('colorBtn').setAttribute('aria-expanded', 'true');
    render();
    $('cpApply').focus();
  }
  function close(returnFocus) {
    if (!isOpen()) return;
    show('colorPop', false);
    $('colorBtn').classList.remove('open');
    $('colorBtn').setAttribute('aria-expanded', 'false');
    if (returnFocus) $('colorBtn').focus();
  }

  $('cpSwatches').innerHTML = PRESETS.map(([hex, name]) =>
    `<button data-hex="${hex}" title="${name}" aria-label="${name}" style="background:${hex}"></button>`).join('');
  $('cpSwatches').addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (b) { fromHex(b.dataset.hex); render(); }
  });
  $('cpSwatches').addEventListener('dblclick', (e) => { if (e.target.closest('button')) apply(); });
  drag($('cpSV'), (x, y) => { sat = x; val = 1 - y; });
  drag($('cpHue'), (x) => { h = Math.min(359.9, x * 360); });
  $('cpSV').addEventListener('keydown', (e) => {
    const d = e.shiftKey ? 0.1 : 0.02;
    const k = { ArrowLeft: [-d, 0], ArrowRight: [d, 0], ArrowUp: [0, d], ArrowDown: [0, -d] }[e.key];
    if (k) { e.preventDefault(); sat = clamp(sat + k[0], 0, 1); val = clamp(val + k[1], 0, 1); render(); }
    if (e.key === 'Enter') apply();
  });
  $('cpHue').addEventListener('keydown', (e) => {
    const d = (e.shiftKey ? 30 : 5) * ({ ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[e.key] || 0);
    if (d) { e.preventDefault(); h = (h + d + 360) % 360; render(); }
    if (e.key === 'Enter') apply();
  });
  $('cpHex').addEventListener('input', () => {
    const ok = fromHex($('cpHex').value);
    $('cpHex').classList.toggle('bad', !ok && $('cpHex').value.length >= 4);
    if (ok) render(true);
  });
  $('cpHex').addEventListener('keydown', (e) => { if (e.key === 'Enter') apply(); });
  $('cpApply').onclick = apply;
  $('colorBtn').onclick = () => (isOpen() ? close() : open());
  document.addEventListener('pointerdown', (e) => {
    if (isOpen() && !e.target.closest('.colorpick')) close();
  });
  render();
  return { isOpen, close };
})();

$('bannerClose').onclick = () => {
  $('q').value = '';
  $('qNot').value = '';
  setImage(null);
  runView({ mode: 'browse' });
};

let viewSeq = 0;
async function runView(spec, { keepPage = false } = {}) {
  if (!S.state || !S.state.ready) return;
  const seq = ++viewSeq;
  const p = prefs();
  const body = {
    ...spec,
    folders: S.checked.size ? [...S.checked] : null,
    hide_used: $('hideUsed').checked,
    model: $('modelSel').value || null,
    sort: p.sort, desc: p.sort_desc, seed: S.seed,
  };
  $('countInfo').textContent = spec.mode === 'browse' ? 'Loading…' : 'Searching…';
  const slow = setTimeout(() => {
    if (seq === viewSeq && ['text', 'image', 'similar'].includes(spec.mode)) {
      toast('Loading the AI model. The first search after a while takes a few seconds.', '', 6000);
    }
  }, 1500);
  try {
    const v = await api('/api/view', body);
    if (seq !== viewSeq) return;
    S.view = v;
    S.spec = spec;
    const pages = Math.max(1, Math.ceil(v.total / pageSize()));
    S.page = keepPage ? Math.min(S.page, pages - 1) : 0;
    renderBanner();
    await loadPage(keepPage);
  } catch (e) {
    if (seq === viewSeq) {
      fail(e);
      $('countInfo').textContent = '';
    }
  } finally {
    clearTimeout(slow);
  }
}

function rerun(opts = {}) { return runView(S.spec || { mode: 'browse' }, opts); }
function pageSize() { return Number(prefs().page_size) || 500; }

async function loadPage(keepScroll = false) {
  const size = pageSize();
  const offset = S.page * size;
  const scroll = $('viewport').scrollTop;
  try {
    const d = await api(`/api/view/${S.view.view_id}?offset=${offset}&limit=${size}`);
    S.items = d.items;
    S.byId = new Map(d.items.map((it) => [it.id, it]));
    S.sel.clear();
    S.lastIdx = null;
    Grid.setItems(d.items, S.spec.mode !== 'browse' ? offset : null);
    if (keepScroll) $('viewport').scrollTop = scroll;
    updateSelInfo();
    renderPager();
    renderEmpty();
  } catch (e) {
    if (e.status === 410) return rerun();
    fail(e);
  }
}

function renderPager() {
  const total = S.view ? S.view.total : 0;
  const size = pageSize();
  const pages = Math.max(1, Math.ceil(total / size));
  const from = total ? S.page * size + 1 : 0;
  const to = Math.min(total, (S.page + 1) * size);
  const noun = S.spec.mode === 'browse' ? 'clips' : 'results';
  $('countInfo').textContent = total ? `Showing ${fmtNum(from)}–${fmtNum(to)} of ${fmtNum(total)} ${noun}` : '';
  $('pageInfo').textContent = `Page ${S.page + 1} of ${pages}`;
  $('prevPage').disabled = S.page <= 0;
  $('nextPage').disabled = S.page >= pages - 1;
}
$('prevPage').onclick = () => { if (S.page > 0) { S.page--; loadPage(); } };
$('nextPage').onclick = () => { S.page++; loadPage(); };

function renderBanner() {
  const s = S.spec;
  const v = S.view;
  const label = modelLabel(v.model || $('modelSel').value);
  const took = v.took != null ? ` · ${v.took < 1 ? v.took.toFixed(2) : v.took.toFixed(1)} s` : '';
  let text = '';
  if (s.mode === 'text') {
    text = `Results for “${s.query}”${s.exclude && s.exclude.length ? `, not ${s.exclude.join(', ')}` : ''} · ${label}${took}`;
  } else if (s.mode === 'image') {
    text = `Clips that look like ${s.label || 'your image'} · ${label}${took}`;
  } else if (s.mode === 'similar') {
    text = `Similar to ${s.label || 'the chosen clips'} · ${label}${took}`;
  } else if (s.mode === 'audio') {
    text = `Clips where someone says “${s.query}”${took}`;
  } else if (s.mode === 'color') {
    text = `Clips with a lot of ${s.color}${took}`;
  }
  $('bannerText').textContent = text;
  show('banner', s.mode !== 'browse');
  $('note').textContent = v.note || '';
  show('note', !!v.note);
  $('sortSel').disabled = s.mode !== 'browse';
  $('sortDir').disabled = s.mode !== 'browse';
  $('sortSel').title = s.mode !== 'browse' ? 'Results are ordered by best match' : '';
  document.documentElement.style.setProperty('--info-h', s.mode === 'audio' ? '76px' : '58px');
}

function renderEmpty() {
  const e = $('empty');
  let html = '';
  if (!S.items.length) {
    if (!S.folders.length) {
      html = '<div><strong>Add your TikTok folders to get started</strong>Use “+ Add” in the sidebar, or drag folders from Explorer onto the sidebar.</div>';
    } else if (S.spec.mode === 'browse') {
      html = '<div><strong>No clips here</strong>These folders have no videos yet, or “Hide used” is hiding them.</div>';
    } else {
      html = '<div><strong>No matches</strong>If these folders aren\'t indexed yet, press “Index new clips” in the sidebar.</div>';
    }
  }
  e.innerHTML = html;
  show(e, !!html);
}

// ---------------------------------------------------------------------- sort / toolbar
function syncSortControls() {
  const shuffle = prefs().sort === 'shuffle';
  show('reshuffle', shuffle);
  $('sortDir').classList.toggle('hidden', shuffle);
}
$('sortSel').onchange = (e) => {
  savePrefs({ sort: e.target.value });
  syncSortControls();
  if (S.spec.mode === 'browse') rerun();
};
$('sortDir').onclick = () => {
  const desc = !prefs().sort_desc;
  savePrefs({ sort_desc: desc });
  $('sortDir').textContent = desc ? '↓' : '↑';
  if (S.spec.mode === 'browse') rerun();
};
$('reshuffle').onclick = () => { S.seed = Math.floor(Math.random() * 1e9); rerun(); };
$('hideUsed').onchange = (e) => { savePrefs({ hide_used: e.target.checked }); rerun(); };
$('showDetails').onchange = (e) => {
  savePrefs({ show_details: e.target.checked });
  document.body.classList.toggle('no-details', !e.target.checked);
  Grid.relayout();
};
$('tileSize').oninput = (e) => { prefs().tile_width = Number(e.target.value); Grid.relayout(); };
$('tileSize').onchange = (e) => savePrefs({ tile_width: Number(e.target.value) });
$('pageSize').oninput = (e) => { $('pageSizeOut').textContent = e.target.value; };
$('pageSize').onchange = (e) => {
  const first = S.page * pageSize();
  const size = Number(e.target.value);
  savePrefs({ page_size: size });
  const pages = Math.max(1, Math.ceil((S.view ? S.view.total : 0) / size));
  S.page = Math.min(pages - 1, Math.floor(first / size));
  loadPage();
};
$('refreshBtn').onclick = async () => { await loadFolders(); rerun({ keepPage: true }); };

// ---------------------------------------------------------------------- picture search
function setImage(img) {
  S.image = img;
  const box = $('imgDrop');
  box.classList.toggle('has', !!img);
  show('imgThumb', !!img);
  show('imgClear', !!img);
  $('imgLabel').textContent = img ? 'Picture' : 'Search by Image';
  if (img) $('imgThumb').src = img.data || fileUrl(img.path);
  else $('imgThumb').removeAttribute('src');
}
$('imgDrop').onclick = async (e) => {
  if (e.target.id === 'imgClear') return;
  const file = await window.imgtidy.pickFile({
    title: 'Search by picture',
    filters: [{ name: 'Images', extensions: ['jpg', 'jpeg', 'png', 'webp', 'bmp', 'gif'] }],
  });
  if (!file) return;
  setImage({ path: file, name: file.split(/[\\/]/).pop() });
  runSearch();
};
$('imgClear').onclick = (e) => {
  e.stopPropagation();
  setImage(null);
  if (S.spec.mode === 'image') runView({ mode: 'browse' });
};
document.addEventListener('paste', async (e) => {
  if (S.mode !== 'video' || !S.state || !S.state.ready) return;
  const items = [...(e.clipboardData ? e.clipboardData.items : [])];
  if (!items.some((i) => i.type.startsWith('image/'))) return;
  e.preventDefault();
  const data = await window.imgtidy.clipboardImage();
  if (!data) return;
  setImage({ data, name: 'the pasted image' });
  runSearch();
});

// ====================================================================== grid
const Grid = {
  items: [],
  nodes: new Map(),
  rankOffset: null,
  cols: 1,
  tileW: 170,
  mediaH: 300,
  rowH: 390,
  raf: null,

  init() {
    const vp = $('viewport');
    vp.addEventListener('scroll', () => this.schedule(), { passive: true });
    new ResizeObserver(() => this.relayout()).observe(vp);
    vp.addEventListener('mousedown', (e) => {
      if (e.target === vp || e.target.id === 'tiles' || e.target.id === 'spacer') { clearSelection(); }
    });
    const layer = $('tiles');
    layer.addEventListener('click', onTileClick);
    layer.addEventListener('dblclick', onTileDblClick);
    layer.addEventListener('contextmenu', onTileMenu);
    layer.addEventListener('dragstart', onTileDragStart);
  },

  schedule() {
    if (this.raf) return;
    this.raf = requestAnimationFrame(() => { this.raf = null; this.render(); });
  },

  setItems(items, rankOffset) {
    for (const n of this.nodes.values()) this.dispose(n);
    this.nodes.clear();
    $('tiles').innerHTML = '';
    this.items = items;
    this.rankOffset = rankOffset;
    $('viewport').scrollTop = 0;
    this.layout();
    this.render();
  },

  relayout() {
    this.layout();
    for (const n of this.nodes.values()) n._x = null; // force reposition
    this.render();
  },

  layout() {
    const vp = $('viewport');
    const width = Math.max(100, vp.clientWidth - 28);
    const target = Number(prefs().tile_width) || 170;
    this.cols = Math.max(1, Math.floor((width + GAP) / (target + GAP)));
    this.tileW = (width - GAP * (this.cols - 1)) / this.cols;
    this.mediaH = Math.round((this.tileW * 16) / 9);
    const cs = getComputedStyle(document.documentElement);
    const infoH = document.body.classList.contains('no-details') ? 0 : parseInt(cs.getPropertyValue('--info-h'), 10) || 58;
    const actionsH = parseInt(cs.getPropertyValue('--actions-h'), 10) || 30;
    this.tileH = this.mediaH + infoH + actionsH + 2;
    this.rowH = this.tileH + GAP;
    const rows = Math.ceil(this.items.length / this.cols);
    $('tiles').style.height = `${Math.max(0, rows * this.rowH - GAP)}px`;
  },

  render() {
    const vp = $('viewport');
    const top = Math.max(0, vp.scrollTop - 12);
    const h = vp.clientHeight;
    const rows = Math.ceil(this.items.length / this.cols);
    const first = Math.max(0, Math.floor(top / this.rowH) - 1);
    const last = Math.min(rows - 1, Math.floor((top + h) / this.rowH) + 1);
    const want = new Set();
    for (let r = first; r <= last; r++) {
      for (let c = 0; c < this.cols; c++) {
        const i = r * this.cols + c;
        if (i < this.items.length) want.add(i);
      }
    }
    for (const [i, n] of this.nodes) {
      if (!want.has(i)) { this.dispose(n); this.nodes.delete(i); }
    }
    const layer = $('tiles');
    for (const i of want) {
      let n = this.nodes.get(i);
      if (!n) {
        n = makeTile(this.items[i], i, this.rankOffset);
        layer.appendChild(n);
        this.nodes.set(i, n);
      }
      const x = (i % this.cols) * (this.tileW + GAP);
      const y = Math.floor(i / this.cols) * this.rowH;
      if (n._x !== x || n._y !== y || n._w !== this.tileW) {
        n.style.transform = `translate(${x}px, ${y}px)`;
        n.style.width = `${this.tileW}px`;
        n.style.height = `${this.tileH}px`;
        n.querySelector('.media').style.height = `${this.mediaH}px`;
        n._x = x; n._y = y; n._w = this.tileW;
      }
    }
    this.updatePlayback(top, h);
  },

  updatePlayback(top, h) {
    const max = Number(prefs().max_playing) || 48;
    let playing = 0;
    const sorted = [...this.nodes.entries()].sort((a, b) => a[0] - b[0]);
    for (const [i, n] of sorted) {
      const v = n.querySelector('video');
      if (!v) continue;
      const it = this.items[i];
      const rowTop = Math.floor(i / this.cols) * this.rowH;
      const visible = rowTop < top + h && rowTop + this.tileH > top;
      if (visible && it.preview && playing < max) {
        playing++;
        if (!v.getAttribute('src')) v.src = it.preview;
        if (v.paused) v.play().catch(() => {});
      } else if (!v.paused) {
        v.pause();
      }
    }
  },

  dispose(n) {
    const v = n.querySelector('video');
    if (v) {
      v.pause();
      v.removeAttribute('src');
      v.load();
    }
    n.remove();
  },

  refresh(id) {
    for (const [i, n] of this.nodes) {
      if (this.items[i].id === id) updateTileState(n, this.items[i]);
    }
  },

  refreshAll() {
    for (const [i, n] of this.nodes) updateTileState(n, this.items[i]);
  },

  nodeFor(id) {
    for (const [i, n] of this.nodes) if (this.items[i].id === id) return n;
    return null;
  },
};

function metaLines(it) {
  const a = [];
  if (it.duration != null) a.push(fmtTime(it.duration));
  if (it.width) a.push(`${it.width}×${it.height}`);
  const b = [];
  if (it.fps) b.push(`${Math.round(it.fps * 100) / 100} fps`);
  b.push(fmtSize(it.size));
  return [a.join(' · ') || 'Not indexed yet', b.filter(Boolean).join(' · ')];
}

function makeTile(it, i, rankOffset) {
  const n = document.createElement('div');
  n.className = 'tile';
  n.draggable = true;
  n.dataset.idx = i;
  const ext = (it.ext || '').toLowerCase();
  const badges = [];
  if (PREMIERE_RISKY.has(ext)) badges.push(`<span class="badge warn" title="Premiere may not import this format">${esc(ext.toUpperCase())}</span>`);
  if (rankOffset != null) badges.push(`<span class="badge rank">#${rankOffset + i + 1}</span>`);
  let media;
  if (it.preview) {
    media = `<video muted loop playsinline preload="metadata" disablepictureinpicture ${it.poster ? `poster="${esc(it.poster)}"` : ''}></video>`;
  } else if (it.poster) {
    media = `<img class="poster" src="${esc(it.poster)}" alt=""><div class="ph"></div>`;
  } else if (it.failed) {
    media = `<div class="ph" title="${esc(it.failed)}">Couldn't read this file<br>(see Settings → Library → Failed clips)</div>`;
  } else {
    media = '<div class="ph">Not indexed yet</div>';
  }
  const ml = metaLines(it);
  const match = it.time != null ? `<button class="match" data-act="seek" title="Jump to the matching moment">▶ ${fmtTime(it.time)}</button>` : '';
  n.innerHTML = `
    <div class="media">${media}<div class="badges"><span class="badge used hidden">Used</span>${badges.join('')}</div>${match}</div>
    <div class="info">
      <div class="name" title="${esc(it.path)}">${esc(it.filename)}</div>
      <div class="meta">${esc(ml[0])}</div>
      <div class="meta" title="Folder: ${esc(it.folder)}">${esc(ml[1])} · <span class="folder-name">${esc(it.folder)}</span></div>
      ${it.snippet ? `<div class="snip" title="${esc(it.snippet)}">“${esc(it.snippet)}”</div>` : ''}
    </div>
    <div class="actions">
      <button data-act="open" title="Play the original file">Open</button>
      <button data-act="similar" title="Find clips like this one">Similar</button>
      <button data-act="more" class="more" title="More">⋯</button>
    </div>`;
  updateTileState(n, it);
  return n;
}

function updateTileState(n, it) {
  n.classList.toggle('selected', S.sel.has(it.id));
  n.classList.toggle('used', !!it.used);
  const b = n.querySelector('.badge.used');
  if (b) b.classList.toggle('hidden', !it.used);
}

// ---------------------------------------------------------------------- tile interaction
function tileFromEvent(e) {
  const n = e.target.closest('.tile');
  if (!n) return null;
  const i = Number(n.dataset.idx);
  return { n, i, it: Grid.items[i] };
}

function selectedItems() {
  return Grid.items.filter((it) => S.sel.has(it.id));
}

function updateSelInfo() {
  const n = S.sel.size;
  $('selInfo').textContent = n ? `${n} selected — drag any of them into Premiere` : '';
  show('selClear', n > 0);
}

function clearSelection() {
  if (!S.sel.size) return;
  S.sel.clear();
  Grid.refreshAll();
  updateSelInfo();
}
$('selClear').onclick = clearSelection;

function onTileClick(e) {
  const t = tileFromEvent(e);
  if (!t) return;
  const act = e.target.closest('[data-act]');
  if (act) {
    e.stopPropagation();
    const a = act.dataset.act;
    if (a === 'open') openOriginal(t.it);
    else if (a === 'similar') findSimilar(S.sel.has(t.it.id) && S.sel.size > 1 ? selectedItems() : [t.it]);
    else if (a === 'more') tileMenu(t, e.clientX, e.clientY);
    else if (a === 'seek') seekTile(t.n, t.it);
    return;
  }
  if (e.shiftKey && S.lastIdx != null) {
    const [a, b] = [Math.min(S.lastIdx, t.i), Math.max(S.lastIdx, t.i)];
    if (!e.ctrlKey) S.sel.clear();
    for (let k = a; k <= b; k++) S.sel.add(Grid.items[k].id);
  } else if (e.ctrlKey) {
    if (S.sel.has(t.it.id)) S.sel.delete(t.it.id); else S.sel.add(t.it.id);
    S.lastIdx = t.i;
  } else {
    S.sel.clear();
    S.sel.add(t.it.id);
    S.lastIdx = t.i;
  }
  Grid.refreshAll();
  updateSelInfo();
}

function onTileDblClick(e) {
  const t = tileFromEvent(e);
  if (t && !e.target.closest('[data-act]')) openOriginal(t.it);
}

function onTileMenu(e) {
  const t = tileFromEvent(e);
  if (!t) return;
  e.preventDefault();
  if (!S.sel.has(t.it.id)) {
    S.sel.clear();
    S.sel.add(t.it.id);
    S.lastIdx = t.i;
    Grid.refreshAll();
    updateSelInfo();
  }
  tileMenu(t, e.clientX, e.clientY);
}

function tileMenu(t, x, y) {
  const group = S.sel.has(t.it.id) ? selectedItems() : [t.it];
  const many = group.length > 1;
  const anyUnused = group.some((it) => !it.used);
  openMenu(x, y, [
    { label: 'Open original', action: () => openOriginal(t.it) },
    { label: 'Show in Explorer', action: () => window.imgtidy.showInFolder(t.it.path) },
    { label: many ? `Find clips similar to these ${group.length}` : 'Find similar clips', action: () => findSimilar(group) },
    { label: 'Add to Splitscreen View', action: () => group.slice(0, 3).forEach(addToTrio) },
    '-',
    anyUnused
      ? { label: many ? `Mark ${group.length} as used` : 'Mark as used', action: () => markUsed(group.map((i) => i.id), true) }
      : { label: many ? `Mark ${group.length} as not used` : 'Mark as not used', action: () => markUsed(group.map((i) => i.id), false) },
    { label: many ? 'Copy file paths' : 'Copy file path', action: () => { window.imgtidy.copyText(group.map((i) => i.path).join('\n')); toast('Copied.', 'ok', 1500); } },
    '-',
    { label: 'Select all on this page', action: () => { Grid.items.forEach((it) => S.sel.add(it.id)); Grid.refreshAll(); updateSelInfo(); } },
  ]);
}

async function openOriginal(it) {
  const err = await window.imgtidy.openPath(it.path);
  if (err) toast(`Couldn't open the file: ${err}`, 'error');
}

function seekTile(n, it) {
  const v = n.querySelector('video');
  if (!v || it.time == null) return;
  if (!v.getAttribute('src')) v.src = it.preview;
  const go = () => { v.currentTime = it.time; v.play().catch(() => {}); };
  if (v.readyState >= 1) go(); else v.addEventListener('loadedmetadata', go, { once: true });
}

function findSimilar(items) {
  if (!items.length) return;
  const label = items.length === 1 ? items[0].filename : `${items.length} clips`;
  setImage(null);
  runView({ mode: 'similar', clip_ids: items.map((i) => i.id), label });
}

async function markUsed(ids, used, quiet = false) {
  if (!ids.length) return;
  try {
    await api('/api/clips/used', { ids, used });
    for (const id of ids) {
      const it = S.byId.get(id);
      if (it) it.used = used;
      Grid.refresh(id);
      S.trio.forEach((c) => { if (c && c.id === id) c.used = used; });
    }
    if (!quiet) toast(used ? `Marked ${ids.length} as used.` : `Marked ${ids.length} as not used.`, 'ok', 1800);
  } catch (e) { fail(e); }
}

function onTileDragStart(e) {
  const t = tileFromEvent(e);
  if (!t) return;
  e.preventDefault();
  let group;
  if (S.sel.has(t.it.id)) {
    group = selectedItems();
  } else {
    S.sel.clear();
    S.sel.add(t.it.id);
    S.lastIdx = t.i;
    Grid.refreshAll();
    updateSelInfo();
    group = [t.it];
  }
  nativeDrag(group, t.it.icon);
}

function nativeDrag(group, icon) {
  group = group.filter(Boolean);
  if (!group.length) return;
  window.imgtidy.startDrag(group.map((i) => i.path), icon || (group[0] && group[0].icon));
  const autoMark = !!prefs().auto_mark_used;
  const toMark = group.filter((i) => !i.used).map((i) => i.id);
  S.lastDrag = { at: Date.now(), paths: new Set(group.map((i) => i.path)), marked: autoMark ? toMark : [] };
  if (autoMark && toMark.length) markUsed(toMark, true, true);
}

// ====================================================================== drops (trio, picture search, folders)
function dropTargetKind(el) {
  if (!el) return null;
  if (el.closest('.slot')) return 'slot';
  if (el.closest('#imgDrop')) return 'image';
  if (el.closest('.sidebar')) return 'folders';
  if (el.closest('#welcome')) return 'folders';
  return 'other';
}

window.addEventListener('dragover', (e) => {
  e.preventDefault();
  const kind = dropTargetKind(e.target);
  document.querySelectorAll('.over').forEach((x) => x.classList.remove('over'));
  if (kind === 'slot') e.target.closest('.slot').classList.add('over');
  if (kind === 'image') $('imgDrop').classList.add('over');
  const internal = S.lastDrag && Date.now() - S.lastDrag.at < 60000;
  show('dropHint', kind === 'folders' && !internal);
  e.dataTransfer.dropEffect = 'copy';
});
window.addEventListener('dragleave', (e) => {
  if (!e.relatedTarget) {
    show('dropHint', false);
    document.querySelectorAll('.over').forEach((x) => x.classList.remove('over'));
  }
});
window.addEventListener('drop', async (e) => {
  e.preventDefault();
  show('dropHint', false);
  document.querySelectorAll('.over').forEach((x) => x.classList.remove('over'));
  const files = [...e.dataTransfer.files].map((f) => ({ path: window.imgtidy.pathForFile(f), type: f.type, name: f.name }))
    .filter((f) => f.path);
  const kind = dropTargetKind(e.target);

  // A clip dragged out of this app landed back inside it: it didn't go to Premiere
  const last = S.lastDrag;
  const internal = last && Date.now() - last.at < 60000 && files.length && files.every((f) => last.paths.has(f.path));
  if (internal) {
    if (last.marked.length) markUsed(last.marked, false, true);
    S.lastDrag = null;
  }

  if (kind === 'slot') {
    const slot = Number(e.target.closest('.slot').dataset.slot);
    if (!files.length) return;
    try {
      const { ids } = await api('/api/clips/by-paths', { paths: files.slice(0, 3).map((f) => f.path) });
      if (!ids.length) return toast('That file isn\'t in your library yet.');
      const { items } = await api('/api/clips/get', { ids });
      items.forEach((it, k) => setTrioSlot(Math.min(2, slot + k), it));
    } catch (err) { fail(err); }
    return;
  }
  if (kind === 'image' || (!internal && files.length === 1 && /^image\//.test(files[0].type) && kind === 'other')) {
    const img = files.find((f) => /^image\//.test(f.type) || /\.(jpe?g|png|webp|bmp|gif)$/i.test(f.path));
    if (!img) return toast('Drop a picture (jpg, png, webp) to search by image.');
    setMode('video');
    setImage({ path: img.path, name: img.name });
    runSearch();
    return;
  }
  if (kind === 'folders' && !internal && files.length) {
    try {
      const r = await api('/api/folders/add', { paths: files.map((f) => f.path) });
      if (!r.added.length) return toast('Nothing new to add. Drop folders, not files.');
      toast(`Added ${r.added.length} folder(s).`, 'ok');
      if (!$('welcome').classList.contains('hidden')) {
        const folders = await api('/api/folders');
        $('wFolderList').innerHTML = folders.map((f) => `<li>${esc(f.name)} <span class="muted">— ${fmtNum(f.clips)} clips</span></li>`).join('');
        $('wToStep3').disabled = folders.length === 0;
      } else {
        await loadFolders();
        rerun();
      }
    } catch (err) { fail(err); }
  }
});

// ====================================================================== trio
$('trioBtn').onclick = () => toggleTrio();
$('trioClose').onclick = () => toggleTrio(false);
function toggleTrio(on) {
  const el = $('trio');
  const next = on === undefined ? el.classList.contains('hidden') : on;
  show(el, next);
  $('trioBtn').classList.toggle('primary', next);
  if (next) renderTrio();
  else el.querySelectorAll('video').forEach((v) => v.pause());
}

function addToTrio(it) {
  const k = S.trio.findIndex((c) => !c);
  if (k === -1) {
    toast('Splitscreen View is full. Remove a clip first.');
    return;
  }
  setTrioSlot(k, it);
}

function setTrioSlot(k, it) {
  S.trio[k] = it;
  toggleTrio(true);
}

function renderTrio() {
  document.querySelectorAll('.slot').forEach((slot) => {
    const k = Number(slot.dataset.slot);
    const it = S.trio[k];
    const v = slot.querySelector('video');
    if (v) { v.pause(); v.removeAttribute('src'); v.load(); }
    if (!it) {
      slot.innerHTML = `<span class="small">Clip ${k + 1}</span>`;
      slot.draggable = false;
      return;
    }
    slot.draggable = true;
    slot.innerHTML = `
      ${it.preview ? `<video muted loop playsinline autoplay ${it.poster ? `poster="${esc(it.poster)}"` : ''} src="${esc(it.preview)}"></video>` : '<span class="small">No preview yet</span>'}
      <div class="slot-bar">
        <span title="${esc(it.path)}">${esc(it.filename)}</span>
        <button data-slot-act="open" title="Open original">Open</button>
        <button data-slot-act="remove" class="x" title="Remove">×</button>
      </div>`;
  });
  const n = S.trio.filter(Boolean).length;
  $('trioSimilar').disabled = n === 0;
  $('trioRestart').disabled = n === 0;
  $('trioDragAll').style.opacity = n ? 1 : 0.4;
}

document.querySelector('.trio-slots').addEventListener('click', (e) => {
  const b = e.target.closest('[data-slot-act]');
  if (!b) return;
  const k = Number(e.target.closest('.slot').dataset.slot);
  if (b.dataset.slotAct === 'remove') { S.trio[k] = null; renderTrio(); }
  if (b.dataset.slotAct === 'open') openOriginal(S.trio[k]);
});
document.querySelector('.trio-slots').addEventListener('dragstart', (e) => {
  const slot = e.target.closest('.slot');
  if (!slot) return;
  const it = S.trio[Number(slot.dataset.slot)];
  e.preventDefault();
  if (it) nativeDrag([it], it.icon);
});
$('trioDragAll').addEventListener('dragstart', (e) => {
  e.preventDefault();
  const clips = S.trio.filter(Boolean);
  if (clips.length) nativeDrag(clips, clips[0].icon);
});
$('trioRestart').onclick = () => {
  const vids = [...document.querySelectorAll('.slot video')];
  vids.forEach((v) => { v.pause(); v.currentTime = 0; });
  vids.forEach((v) => v.play().catch(() => {}));
};
$('trioSimilar').onclick = () => findSimilar(S.trio.filter(Boolean));
$('trioClear').onclick = () => { S.trio = [null, null, null]; renderTrio(); };

// ====================================================================== settings
document.querySelectorAll('.tabs button').forEach((b) => { b.onclick = () => selectTab(b.dataset.tab); });
async function refreshAiDevice() {
  const el = $('aiDeviceStatus');
  el.textContent = 'Checking AI device…';
  try {
    const d = await api('/api/ai-device');
    const available = d.device === 'cuda' ? `NVIDIA GPU available: ${d.gpu} (CUDA ${d.cuda})` :
      d.device === 'cpu' ? `CPU mode — ${d.cuda ? 'CUDA GPU unavailable' : 'CPU-only PyTorch build'}` : 'AI device could not be determined';
    const loaded = Object.entries(d.loaded || {}).map(([k,v]) => `${k === 'siglip2' ? 'SigLIP 2' : 'OpenCLIP'}: ${v}`).join(', ');
    el.textContent = available + (loaded ? ` | Loaded models: ${loaded}` : ' | No AI model loaded yet') + (d.error ? ` | ${d.error}` : '');
  } catch (e) { el.textContent = 'Could not check AI device: ' + (e.message || String(e)); }
}
$('aiDeviceRefresh').onclick = refreshAiDevice;

function selectTab(name) {
  document.querySelectorAll('.tabs button').forEach((b) => b.classList.toggle('on', b.dataset.tab === name));
  document.querySelectorAll('.tab').forEach((t) => show(t, t.dataset.tab === name));
  if (name === 'ai') refreshAiDevice();
  if (name === 'library') {
    if (S.imageMode) { show('imageCacheTools', true); show('cacheParts', false); show('cleanupBtn', false); show('measureBtn', false); show('imageStorageParts', true); show('imageFailedGroup', true); loadImageFailed(); renderImageStorage(); }
    else { show('imageCacheTools', false); show('cacheParts', true); show('cleanupBtn', true); show('measureBtn', true); renderCacheParts(); }
  }
}
$('settingsBtn').onclick = () => openSettings('general');
$('imgSettings').onclick = () => openSettings('general');
$('settingsClose').onclick = () => closeSettings();
$('settings').addEventListener('mousedown', (e) => { if (e.target.id === 'settings') closeSettings(); });

function getPath(obj, path) { return path.split('.').reduce((o, k) => (o == null ? undefined : o[k]), obj); }

async function openSettings(tab) {
  try { S.settings = await api('/api/settings'); } catch (e) { return fail(e); }
  $('settings').classList.toggle('image-settings', !!S.imageMode);
  // model list
  const models = S.settings.models;
  $('setDefaultModel').innerHTML = Object.entries(models)
    .map(([k, m]) => `<option value="${esc(k)}">${esc(m.label || k)}</option>`).join('')
    + `<option value="${BOTH}">Both models</option>`;
  $('modelToggles').innerHTML = Object.entries(models).map(([k, m]) => `
    <div class="row">
      <label class="switch" style="flex:1"><input type="checkbox" data-setting="models.${esc(k)}.enabled"> Index and search with ${esc(m.label || k)}</label>
      <button data-reset-model="${esc(k)}" class="link">Clear its search data…</button>
    </div>`).join('');
  document.querySelectorAll('[data-reset-model]').forEach((b) => {
    b.onclick = async () => {
      const k = b.dataset.resetModel;
      const ok = await confirmBox('Clear search data?',
        S.imageMode ? `All ${models[k].label || k} image embeddings will be removed and rebuilt during the next image indexing run. Thumbnails and original images are kept.` : `All ${models[k].label || k} search data will be deleted and rebuilt from the saved frames on the next index run. Your previews and frames are kept.`, 'Clear', true);
      if (!ok) return;
      try { const r = S.imageMode ? await imageApi('/api/images/models/reset', { model: k }) : await api('/api/models/reset', { model: k }); toast(`Cleared ${fmtNum(r.cleared)} ${S.imageMode ? 'images' : 'clips'}.`, 'ok'); } catch (e) { fail(e); }
    };
  });
  document.querySelectorAll('#settings [data-setting]').forEach((input) => {
    const v = getPath(S.settings, input.dataset.setting);
    if (input.type === 'checkbox') input.checked = !!v;
    else input.value = v ?? '';
  });
  if (S.imageMode) {
    const generalChecks = document.querySelectorAll('.tab[data-tab="general"] label.switch');
    if (generalChecks[0]) generalChecks[0].lastChild.textContent = ' Show image details (dimensions, format, file size)';
    if (generalChecks[1]) generalChecks[1].lastChild.textContent = ' Mark images as used when I drag them out';
    const imageDetails = $('imgShowDetails');
    if (imageDetails) document.querySelector('[data-setting="app.show_details"]').checked = imageDetails.checked;
    const transcriptionGroup=document.querySelector('.tab[data-tab="ai"] .group'); if(transcriptionGroup) transcriptionGroup.style.display='none';
    document.querySelectorAll('.tab[data-tab="general"] label.line').forEach(label=>{const key=label.querySelector('[data-setting]')?.dataset.setting; if(key==='app.max_playing') label.style.display='none';});
    const indexTab = document.querySelector('.tab[data-tab="indexing"]');
    if (indexTab) {
      show('imageIndexOptions',true);
      indexTab.querySelectorAll(':scope > label, :scope > p').forEach(el=>el.style.display='none');
    }
  } else {
    show('imageIndexOptions',false); document.querySelectorAll('.tab[data-tab="indexing"] > label, .tab[data-tab="indexing"] > p').forEach(el=>el.style.display='');
  }
  show('settings');
  selectTab(tab || 'general');
}

function closeSettings() {
  show('settings', false);
}

document.getElementById('settings').addEventListener('change', async (e) => {
  const input = e.target.closest('[data-setting]');
  if (!input) return;
  const key = input.dataset.setting;
  let value;
  if (input.type === 'checkbox') value = input.checked;
  else if (input.dataset.type === 'int') value = parseInt(input.value, 10);
  else if (input.dataset.type === 'float') value = parseFloat(input.value);
  else value = input.value;
  if (typeof value === 'number' && Number.isNaN(value)) return;
  const patch = {};
  const parts = key.split('.');
  let o = patch;
  parts.slice(0, -1).forEach((p) => { o[p] = {}; o = o[p]; });
  o[parts[parts.length - 1]] = value;
  try {
    S.settings = await api('/api/settings', patch);
    S.state = await api('/api/state');
    if (key.startsWith('models.') || key === 'default_model') fillModelSelect();
    if (key === 'app.show_details') { if (S.imageMode) { $('imgShowDetails').checked = !!value; document.body.classList.toggle('img-no-details', !value); try { localStorage.setItem('imgtidy.showImageDetails', value ? '1' : '0'); } catch {} } else { applyPrefs(); Grid.relayout(); } }
    if (key === 'app.max_playing') Grid.render(); if(key==='app.gif_autoplay' && S.imageMode) renderImageResults();
    toast('Saved.', 'ok', 1200);
  } catch (err) { fail(err); }
});

$('resetUsedSel').onclick = () => {
  if (!S.checked.size) return toast('Tick one or more folders in the sidebar first.');
  resetUsed([...S.checked]);
};
$('resetUsedAll').onclick = () => resetUsed(null);
$('forgetDeletedImages').onclick = async () => {
  const ok = await confirmBox('Forget deleted images?', 'Remove missing and untracked image records, cached thumbnails and their AI search vectors from the IMGTidy library? Original files are not touched.', 'Forget deleted images', true);
  if (!ok) return;
  try { const r = await imageApi('/api/images/cleanup', {}); toast(`Forgot ${fmtNum(r.removed)} missing or untracked image(s); reclaimed ${fmtSize(r.bytes_freed)}.`, 'ok'); await refreshImageFolders(); await refreshImageState(); await loadImagePage(true, true); } catch (e) { fail(e); }
};

// ---------------------------------------------------------------------- library & cache tab
const PART_LABELS = { database: 'Library file', frames: 'Frames', previews: 'Previews', embeddings: 'Search data' };
function renderCacheParts(sizes) {
  const paths = S.state.paths || {};
  $('cacheParts').innerHTML = Object.keys(PART_LABELS).map((p) => {
    const sz = sizes && sizes[p] ? ` <span class="muted">(${fmtSize(sizes[p].bytes) || '0 KB'}, ${fmtNum(sizes[p].files)} files)</span>` : '';
    return `<div class="cachepart"><strong>${PART_LABELS[p]}</strong>
      <code title="${esc(paths[p])}">${esc(paths[p] || '')}</code>${sz ? `<span>${sz}</span>` : '<span></span>'}
      <span><button data-move="${p}">Move…</button> <button data-relink2="${p}" class="link">Moved it myself…</button></span></div>`;
  }).join('');
  document.querySelectorAll('[data-move]').forEach((b) => {
    b.onclick = async () => {
      const part = b.dataset.move;
      const [dir] = await window.imgtidy.pickFolder({ title: `Move ${PART_LABELS[part].toLowerCase()} to…` });
      if (!dir) return;
      const ok = await confirmBox(`Move ${PART_LABELS[part].toLowerCase()}?`,
        `Everything will be copied to ${dir}, checked, and only then removed from the old place. This can take a long time for previews and frames.`, 'Move');
      if (!ok) return;
      try { await api('/api/cache/move', { part, dest: dir }); watchTask(); } catch (e) { fail(e); }
    };
  });
  document.querySelectorAll('[data-relink2]').forEach((b) => {
    b.onclick = async () => {
      const part = b.dataset.relink2;
      const p = part === 'database'
        ? await window.imgtidy.pickFile({ title: 'Find library.db', filters: [{ name: 'IMGTidy library', extensions: ['db'] }] })
        : (await window.imgtidy.pickFolder({ title: `Find the ${part} folder` }))[0];
      if (!p) return;
      try {
        S.state = await api('/api/cache/relink', { part, path: p });
        renderCacheParts();
        toast('Relinked.', 'ok');
      } catch (e) { fail(e); }
    };
  });
}

$('measureBtn').onclick = async () => {
  try { await api('/api/cache/measure', {}); watchTask((res) => renderCacheParts(res)); } catch (e) { fail(e); }
};
$('cleanupBtn').onclick = async () => {
  const ok = await confirmBox('Forget deleted clips?',
    'Clips that no longer exist on disk are removed from the library, along with their previews and search data. Tip: press “Index new clips” first so moved clips are recognised.', 'Forget them');
  if (!ok) return;
  try { await api('/api/cleanup', {}); watchTask(() => { loadFolders(); rerun({ keepPage: true }); }); } catch (e) { fail(e); }
};

async function watchTask(onDone) {
  show('taskOut');
  for (;;) {
    let t;
    try { t = await api('/api/task'); } catch (e) { fail(e); return; }
    if (!t) return;
    $('taskOut').textContent = t.messages.join('\n') + (t.error ? `\nError: ${t.error}` : '');
    if (!t.running) {
      if (t.error) toast(t.error, 'error');
      else {
        S.state = await api('/api/state');
        if (onDone) onDone(t.result);
      }
      if (S.state.ready) renderCacheParts(t.name === 'Measure cache' ? t.result : undefined);
      return;
    }
    await sleep(800);
  }
}

// ---------------------------------------------------------------------- image storage and failed-image maintenance
async function renderImageStorage() {
  try {
    const d=await imageApi('/api/images/storage');
    const rows=[
      ['Library folder',d.root,'root'],
      ['Library database',d.database,'database'],
      ['Thumbnail previews',d.thumbnails,'thumbnails'],
      ['AI embeddings',d.embeddings,'embeddings']
    ];
    $('imageStoragePaths').innerHTML=rows.map(([label,path,part])=>`<div class="image-storage-part"><strong>${esc(label)}</strong><code title="${esc(path)}">${esc(path)}</code><span><button data-img-storage-move="${part}">Move…</button> <button data-img-storage-relink="${part}" class="link">I moved it myself…</button></span></div>`).join('');
    // The image library currently stores its database, thumbnail tree and
    // embedding table as one coordinated bundle. Each row exposes the controls
    // requested, while moving/relinking any component keeps the bundle intact.
    document.querySelectorAll('[data-img-storage-move]').forEach(button=>button.onclick=async()=>{
      const part=button.dataset.imgStorageMove;
      const [parent]=await window.imgtidy.pickFolder({title:`Choose destination for ${part} (the complete image data bundle moves together)`});
      if(!parent)return;
      const dest=parent.replace(/[\\/]+$/,'')+'\\IMGTidy Image Library';
      const ok=await confirmBox('Move image library?',`The database, previews and AI embeddings are stored as one coordinated library. Move the complete library to ${dest}?`, 'Move library');
      if(!ok)return;
      try{await imageApi('/api/images/storage/move',{root:dest});toast('Image library moved successfully.','ok');await renderImageStorage();}catch(e){fail(e);}
    });
    document.querySelectorAll('[data-img-storage-relink]').forEach(button=>button.onclick=async()=>{
      const [root]=await window.imgtidy.pickFolder({title:'Select the new IMGTidy Image Library folder containing images.db'});
      if(!root)return;
      try{await imageApi('/api/images/storage/relink',{root});toast('Image library location updated.','ok');await renderImageStorage();}catch(e){fail(e);}
    });
  } catch(e) { $('imageStoragePaths').textContent=e.message||String(e); }
}
try { const v=localStorage.getItem('imgtidy.cacheTarget'); if(v!==null) $('imgCacheLimit').value=v; } catch {}
try { $('imgAutoTrim').checked=localStorage.getItem('imgtidy.autoTrim')==='true'; } catch {}
$('imgAutoTrim').onchange=()=>{try{localStorage.setItem('imgtidy.autoTrim',String($('imgAutoTrim').checked));}catch{}};
$('imgCacheLimit').onchange=()=>{try{localStorage.setItem('imgtidy.cacheTarget',$('imgCacheLimit').value);}catch{}};
$('imgTrimStorage').onclick=async()=>{
  const input=$('imgCacheLimit'), n=Number(input.value);
  if(!input.value || !Number.isFinite(n) || n<0 || n>100000){toast('Enter a valid cache target.','error');return;}
  if(!await confirmBox('Trim cached previews?', `Remove reproducible cached previews until the cache reaches ${n} GiB, where possible? Original images and AI data are not deleted.`, 'Trim previews', false))return;
  const b=$('imgTrimStorage');b.disabled=true;$('imgStorageMeasurement').textContent='Trimming previews…';
  try{const r=await imageApi('/api/images/storage/trim',{limit_bytes:Math.floor(n*1073741824)});$('imgStorageMeasurement').textContent=`Removed ${fmtNum(r.removed)} previews. ${r.target_met?'Target reached.':'Target not reached; protected or unrecognised files retained.'} Remaining: ${(r.after_bytes/1073741824).toFixed(2)} GiB.`;}catch(e){fail(e);$('imgStorageMeasurement').textContent=e.message||String(e);}finally{b.disabled=false;}
};
$('imgMeasureStorage').onclick=async()=>{const b=$('imgMeasureStorage');b.disabled=true;$('imgStorageMeasurement').textContent='Measuring…';try{const r=await imageApi('/api/images/storage/measure');const mib=n=>(n/1048576).toLocaleString(undefined,{maximumFractionDigits:1})+' MiB';$('imgStorageMeasurement').textContent=`Previews: ${fmtNum(r.thumbnail_count)} files · ${mib(r.thumbnail_bytes)} | Database (including AI data): ${mib(r.database_bytes)} | Total: ${mib(r.thumbnail_bytes+r.database_bytes)}`;}catch(e){$('imgStorageMeasurement').textContent=e.message||String(e);}finally{b.disabled=false;}};
async function loadImageFailed() {
  try { const rows=await imageApi('/api/images/failed'); $('imageFailedList').innerHTML=rows.length?rows.map(r=>`<div class="image-failed-row"><strong>${esc(r.filename)}</strong> <span class="muted">in ${esc(r.folder_name)}</span><small>${esc(r.stage)}: ${esc(r.error)}</small></div>`).join(''):'<div class="muted">No failed images.</div>'; }
  catch(e) { $('imageFailedList').textContent=e.message||String(e); }
}
$('imageFailedRefresh').onclick=loadImageFailed;
$('imageFailedRetry').onclick=async()=>{try{const r=await imageApi('/api/images/failed/retry',{});toast(`${fmtNum(r.reset)} failed stages will be retried on the next index run.`,'ok');await loadImageFailed();}catch(e){fail(e);}};

// ---------------------------------------------------------------------- diagnostics tab
let lastDiag = null;
$('diagRun').onclick = async () => {
  $('diagRun').disabled = true;
  $('diagList').innerHTML = '<li class="muted">Running checks…</li>';
  try {
    lastDiag = await api('/api/diagnostics');
    $('diagList').innerHTML = lastDiag.checks.map(([st, msg]) => `<li class="${st}"><b>${st}</b> ${esc(msg)}</li>`).join('');
    $('diagLog').textContent = lastDiag.log.join('\n');
  } catch (e) { fail(e); } finally { $('diagRun').disabled = false; }
};
$('diagCopy').onclick = async () => {
  const appInfo = await window.imgtidy.appInfo();
  let d = lastDiag;
  if (!d) { try { d = await api('/api/diagnostics'); } catch { d = null; } }
  const engineLog = await window.imgtidy.backendLog();
  const lines = [
    '=== IMGTidy diagnostics ===',
    `App: ${JSON.stringify(appInfo)}`,
    '',
    '--- Checks ---',
    ...(d ? d.checks.map(([s, m]) => `${s.padEnd(5)} ${m}`) : ['(engine not reachable)']),
    '',
    d ? `Images: ${d.images}  Indexed: ${d.indexed_images}  Folders: ${d.folders}  Models in GPU: ${(d.models_loaded || []).join(', ') || 'none'}  VRAM used: ${d.vram_used_gb ?? '?'} GB` : '',
    d ? `Stages: ${JSON.stringify(d.stages)}` : '',
    '',
    '--- Index job ---',
    JSON.stringify(S.imageIndexStatus || S.job),
    '',
    '--- Failed samples ---',
    ...(d && d.failed_samples ? d.failed_samples.map((f) => `${f.filename} ${f.stage}: ${f.error}`) : []),
    '',
    '--- Settings ---',
    d ? JSON.stringify(d.settings, null, 1) : '',
    '',
    '--- Engine log ---',
    ...(d ? d.log : []),
    '',
    '--- Engine console ---',
    ...engineLog.slice(-80),
  ];
  await window.imgtidy.copyText(lines.join('\n'));
  toast('Diagnostics copied. Paste them into the chat.', 'ok');
};
$('diagLogs').onclick = () => window.imgtidy.openLogs();

// ====================================================================== keyboard
document.addEventListener('keydown', (e) => {
  const typing = e.target.matches('input, select, textarea');
  if (e.key === 'Escape') {
    if (!$('menu').classList.contains('hidden')) return closeMenu();
    if (ColorPicker.isOpen()) return ColorPicker.close(true);
    if (!$('dialog').classList.contains('hidden')) return $('dlgCancel').click();
    if (!$('settings').classList.contains('hidden')) return closeSettings();
    if (!typing) clearSelection();
    return;
  }
  if (e.ctrlKey && e.key.toLowerCase() === 'f') {
    e.preventDefault();
    $('q').focus();
    $('q').select();
    return;
  }
  if (typing || $('main').classList.contains('hidden')) return;
  if (e.ctrlKey && e.key.toLowerCase() === 'a') {
    e.preventDefault();
    Grid.items.forEach((it) => S.sel.add(it.id));
    Grid.refreshAll();
    updateSelInfo();
  } else if (e.key === 'Enter' && S.sel.size === 1) {
    openOriginal(selectedItems()[0]);
  } else if (e.altKey && e.key === 'ArrowRight' && !$('nextPage').disabled) {
    $('nextPage').click();
  } else if (e.altKey && e.key === 'ArrowLeft' && !$('prevPage').disabled) {
    $('prevPage').click();
  }
});
document.addEventListener('mousedown', (e) => {
  if (!e.target.closest('#menu')) closeMenu();
});
window.addEventListener('blur', closeMenu);

// ====================================================================== go

// ====================================================================== image library workspace (TokTidy-layout adaptation)
const IMG_PAGE_SIZE = 2000;
async function imageApi(path, body, method) { return api(path, body, method); }
function imagePageSize() { return Number($('imgPageSize')?.value || IMG_PAGE_SIZE); }
function imageFolderLabel(f) {
  const p = String(f.path || '').replace(/[\\/]+$/, '');
  const bits = p.split(/[\\/]/).filter(Boolean);
  return f.display_name || (bits.length > 1 ? bits[bits.length - 2] : (f.name || bits[0] || 'Images'));
}
async function initImagesWorkspace() {
  try { await refreshImageFolders(); await refreshImageState(); } catch (e) { console.warn('Image workspace initialisation:', e); }
}
async function openImagesWorkspace() {
  S.imageMode = true;
  for (const id of ['topbar','legacyBody','trio']) show(id, false);
  show('imagesWorkspace', true);
  await refreshImageFolders();
  await refreshImageState();
  const enabledImageModels=Object.entries(S.state.models || {}).filter(([,m])=>m.enabled); $('imgModelSel').innerHTML = enabledImageModels.map(([k,m])=>`<option value="${esc(k)}">${esc(m.label || k)}</option>`).join('') + (enabledImageModels.length>1 ? `<option value="both">Both models</option>` : '');
  if (S.state.default_model) $('imgModelSel').value = S.state.default_model;
  document.documentElement.style.setProperty('--img-tile-width', `${$('imgTileSize').value}px`);
  $('imgPageSizeOut').textContent = imagePageSize();
  await loadImagePage(true);
  try {
    const st=await imageApi('/api/images/index/status');
    if(st.running){S.imageIndexPhase='metadata';S.imageWasRunning=true;$('imgIndex').textContent='Stop indexing';show('imgIndexProgress',true);}
  } catch {}
  pollImageIndex();
}
function closeImagesWorkspace() {
  S.imageMode = false;
  show('imagesWorkspace', false);
  show('topbar', true); show('legacyBody', true);
  if (S.imagePoll) { clearTimeout(S.imagePoll); S.imagePoll = null; }
}
async function refreshImageState() {
  const st = await imageApi('/api/images/state');
  $('imgLibrarySummary') && ($('imgLibrarySummary').textContent = `${fmtNum(st.images)} images · ${fmtNum(st.indexed)} thumbnails ready`);
  $('imgAllCount').textContent = fmtNum(st.images);
}
function folderIsSelected(id){return S.imageFolderIds!==null&&S.imageFolderIds.includes(id);}
function imageOrigin(it){const folder=S.imageFolders.find(f=>f.id===it.folder_id);return folder?imageFolderLabel(folder):it.folder_name||'Unknown folder';}
function sortImageFolders(folders) {
  const collator=new Intl.Collator(undefined,{sensitivity:'base',numeric:true});
  return [...folders].sort((a,b)=>collator.compare(imageFolderLabel(a),imageFolderLabel(b)) || collator.compare(String(a.path||''),String(b.path||'')) || a.id-b.id);
}
let imageFolderRequest=0;
async function refreshImageFolders() {
  const request=++imageFolderRequest;
  const folders = await imageApi('/api/images/folders'); if(request!==imageFolderRequest)return; S.imageFolders=sortImageFolders(folders);
  const q = ($('imgFolderFilter')?.value || '').trim().toLowerCase();
  $('imgFolderList').innerHTML = S.imageFolders.filter(f=>!q || imageFolderLabel(f).toLowerCase().includes(q) || String(f.path||'').toLowerCase().includes(q)).map(f => {
    const label=imageFolderLabel(f);
    const imageCount=Number(f.images||0), indexedCount=Number(f.indexed||0), pct=imageCount?Math.round(indexedCount/imageCount*100):0;
    return `<li class="folder${folderIsSelected(f.id) ? ' checked' : ''}${f.failed ? ' image-folder-failed' : ''}" data-image-folder="${f.id}" title="${esc(label)} — ${esc(f.path || f.name)}"><input type="checkbox" aria-label="${esc(label)}" ${folderIsSelected(f.id)?'checked':''}><span>${esc(label)}</span><em>${fmtNum(imageCount)}</em><div class="mini" title="${pct}% indexed"><div style="width:${pct}%"></div></div>${f.failed ? `<small class="flags"><span class="bad">${fmtNum(f.failed)} failed</span></small>` : ''}</li>`;
  }).join('');
  $('imgAllFolders').classList.toggle('checked', S.imageFolderIds===null);
  const all=$('imgAllFolders').querySelector('input'); all.checked=S.imageFolderIds===null; all.indeterminate=false;
}
async function addImageFolders(children=false) {
  let defaultPath;
  try { defaultPath=localStorage.getItem('imgtidy.lastImageFolder') || undefined; } catch {}
  const paths = await window.imgtidy.pickFolder({ title: children ? 'Choose a parent folder containing image folders' : 'Choose image folders', multi: !children, defaultPath });
  if (!paths || !paths.length) return;
  try { localStorage.setItem('imgtidy.lastImageFolder',paths[paths.length-1]); } catch {}
  const result = await imageApi('/api/images/folders/add', children ? {parent: paths[0]} : {paths});
  await refreshImageFolders(); await refreshImageState();
  toast(`Added ${result.added.length} image folder(s).${result.skipped ? ` ${result.skipped} already added or unavailable.` : ''}`, 'ok');
}
async function scanImageFolders() {
  if(S.imageFolderIds?.length===0){toast('Select at least one folder.','error');return;}
  $('imgScan').disabled = true;
  try {
    const result = await imageApi('/api/images/folders/scan', { folder_ids: S.imageFolderIds || [] });
    const added = result.results.reduce((n, r) => n + r.added, 0);
    const found = result.results.reduce((n, r) => n + r.discovered, 0);
    toast(`Scan complete: ${fmtNum(found)} images found, ${fmtNum(added)} new.`, 'ok');
    await refreshImageFolders(); await refreshImageState(); await loadImagePage(true);
  } catch (e) { fail(e); } finally { $('imgScan').disabled = false; }
}
function imageIndexOptions(){return {profile:$('imgIndexProfile').value,batch_size:Number($('imgIndexBatch').value),low_priority:$('imgIndexLow').checked,pause_editors:$('imgIndexEditors').checked,thumbnail_size:Number($('imgThumbnailSize').value),thumbnail_quality:Number($('imgThumbnailQuality').value)};}
function saveImageIndexOptions(){try{localStorage.setItem('imgtidy.indexOptions',JSON.stringify(imageIndexOptions()));}catch{}}
$('imgIndexProfile').onchange=()=>{const p=$('imgIndexProfile').value;$('imgIndexBatch').value=({background:1,balanced:2,maximum:4})[p];$('imgIndexLow').checked=p!=='maximum';saveImageIndexOptions();};
for(const id of ['imgIndexBatch','imgIndexLow','imgIndexEditors','imgThumbnailSize','imgThumbnailQuality']) $(id).onchange=saveImageIndexOptions;
try{const p=JSON.parse(localStorage.getItem('imgtidy.indexOptions')||'null');if(p){$('imgIndexProfile').value=p.profile;$('imgIndexBatch').value=String(p.batch_size);$('imgIndexLow').checked=p.low_priority;$('imgIndexEditors').checked=p.pause_editors;if(p.thumbnail_size)$('imgThumbnailSize').value=String(p.thumbnail_size);if(p.thumbnail_quality)$('imgThumbnailQuality').value=String(p.thumbnail_quality);}}catch{}
let manualIndexPause=false;
$('imgPauseIndex').onclick=async()=>{try{const res=await imageApi('/api/images/index/pause',{paused:!manualIndexPause});manualIndexPause=res.pause_requested;$('imgPauseIndex').textContent=manualIndexPause?'Resume indexing':'Pause indexing';}catch(e){fail(e);}};
async function startImageIndex() {
  try {
    if (S.imageIndexPhase !== 'idle') {
      await imageApi('/api/images/index/stop', {});
      $('imgIndex').textContent='Stopping after current image…';
      return;
    }
    if(S.imageFolderIds?.length===0){toast('Select at least one folder.','error');return;}
    const n=Number($('imgCacheLimit').value);
    if($('imgAutoTrim').checked && (!$('imgCacheLimit').value || !Number.isFinite(n) || n<0 || n>100000))throw new Error('Enter a valid preview cache target in Settings.');
    await imageApi('/api/images/index/start', { folder_ids: S.imageFolderIds || [], ...imageIndexOptions(), cache_limit_bytes:$('imgAutoTrim').checked?Math.floor(n*1073741824):null });
    S.imageIndexPhase='metadata'; S.imageWasRunning=true;
    $('imgIndex').textContent='Stop indexing'; show('imgIndexProgress',true);
    pollImageIndex();
  } catch (e) { fail(e); }
}
async function pollImageIndex() {
  if (!S.imageMode) return;
  try {
    const st=await imageApi('/api/images/index/status');
    S.imageIndexStatus=st;
    const pct=st.total?Math.min(100,st.done/st.total*100):0;
    $('imgProgressBar').style.width=`${pct}%`;
    $('imgProgressFolder').textContent=st.error?'Indexing error':st.paused?'Indexing paused':st.step || 'Indexing images…';
    $('imgProgressText').textContent=`Folders ${fmtNum(st.folder_n||0)} / ${fmtNum(st.folder_total||0)} · Images ${fmtNum(st.image_done||0)} / ${fmtNum(st.image_total||0)}`;
    $('imgStageText').textContent=st.running?(st.pause_reason || (st.step==='Scanning folders'?'Discovering images…':`${fmtNum(st.stage_done||0)} / ${fmtNum(st.stage_total||0)} in this stage · ${Number(st.images_per_second||0).toFixed(1)} images/s`))+(st.errors?` · ${st.errors} errors`:''):(st.error||`${fmtNum(st.errors||0)} errors`);
    for(const id of ['imgIndexProfile','imgIndexBatch','imgIndexLow','imgIndexEditors','imgThumbnailSize','imgThumbnailQuality']) $(id).disabled=!!st.running;
    show('imgPauseIndex',!!st.running);
    manualIndexPause=!!st.pause_requested;$('imgPauseIndex').textContent=manualIndexPause?'Resume indexing':'Pause indexing';
    if(st.running) S.imageWasRunning=true;
    else if(S.imageWasRunning && st.finished) {
      manualIndexPause=false;$('imgPauseIndex').textContent='Pause indexing';
      S.imageWasRunning=false; S.imageIndexPhase='idle';
      $('imgIndex').textContent='Index new images';
      await refreshImageFolders(); await refreshImageState();
      if(sortingActive){toast('Index updated. Refresh Sorting ranking when ready.');}
      else if(S.imageSearchSpec) await loadImagePage(true);
      else await loadImagePage(true,true);
      if(st.cache_trim_error)toast('Cache maintenance skipped: '+st.cache_trim_error,'error');
      else if(st.cache_trim)toast(`Cache maintenance removed ${fmtNum(st.cache_trim.removed)} previews. ${st.cache_trim.target_met?'Target reached.':'Target not reached.'}`,'ok');
      toast(st.error?`Indexing ended with an error: ${st.error}`:st.step==='Stopped'?'Image indexing stopped.':st.errors?`Indexing finished with ${st.errors} errors. See failed images or log.`:st.image_total===0?(st.discovered?'All selected folders are up to date.':'No supported images found in selected folders.'):'Image indexing completed.',st.error||st.errors?'error':'ok');
    }
  } catch(e) { console.warn(e); }
  if(S.imageMode && S.imageIndexPhase!=='idle') S.imagePoll=setTimeout(pollImageIndex,350);
}
function sortImageResults(items) {
  const mode=$('imgSortSel').value, desc=$('imgSortDir').textContent==='↓';
  const arr=[...items];
  const val=(it)=> mode==='name'?String(it.filename||'').toLowerCase():mode==='folder'?imageOrigin(it).toLowerCase():mode==='modified'?Number(it.mtime||0):mode==='size'?Number(it.size||0):mode==='resolution'?Number(it.width||0)*Number(it.height||0):Number(it.score||0);
  if(mode!=='relevance' || !S.imageSearchSpec) arr.sort((a,b)=>{const x=val(a),y=val(b);return (x<y?-1:x>y?1:0)*(desc?-1:1);});
  return arr;
}
let gridPreviewUrls=new Set(),gridPreviewGeneration=0,gridPreviewObserver=null,gridRenderedSorting=false;
function renderImageResults() {
  ++gridPreviewGeneration;
  gridPreviewObserver?.disconnect();gridPreviewObserver=null;
  const dup=S.imageSearchSpec?.mode==='duplicates';
  const sorting=S.imageSearchSpec?.mode==='sorting';
  const reuse=sorting&&gridRenderedSorting;
  if(!reuse){for(const url of gridPreviewUrls)URL.revokeObjectURL(url);gridPreviewUrls.clear();}
  gridRenderedSorting=sorting;
  const visible=S.imageResultsAll.filter(it=>sorting || dup || !$('imgHideUsed')?.checked || !it.used);
  const browsing=!S.imageSearchSpec;
  const size=imagePageSize(), total=browsing?S.imageTotal:visible.length, pages=Math.max(1,Math.ceil(total/size));
  S.imageOffset=Math.min(S.imageOffset,Math.max(0,(pages-1)*size));
  const items=browsing?S.imageResultsAll:(dup||sorting?visible:sortImageResults(visible)).slice(S.imageOffset,S.imageOffset+size);
  $('imgResultCount').textContent=S.imageSearchSpec ? `${fmtNum(total)} results` : `${fmtNum(total)} images indexed`;
  $('imgResultCount').title=browsing?'Browse all pages; Ctrl+A and Shift selection apply to the current page.':'Number of returned images in the current view.';
  $('imgPageInfo').textContent=`Page ${Math.floor(S.imageOffset/size)+1} of ${pages}`;
  $('imgPageInfo').title=browsing?'Normal browsing selects images on the current page only.':'Search and duplicate selections span all returned pages.';
  $('imgPageJump').max=pages;$('imgPageJump').value=Math.floor(S.imageOffset/size)+1;
  $('imgPrev').disabled=S.imageOffset<=0; $('imgNext').disabled=S.imageOffset+size>=total;
  const tileMarkup=(it,i)=>`${dup&&(i===0||items[i-1].duplicate_group!==it.duplicate_group)?`<div class="dup-group-heading">${esc(it.duplicate_kind)} group ${it.duplicate_group} · review before deleting</div>`:``}<article class="image-tile${S.imageSelected.has(it.id)?' selected':''}" data-image-id="${it.id}" tabindex="0" draggable="true"><div class="image-thumb ${it.height>it.width?'portrait':'landscape'}">${dup&&it.recommended?'<span class="dup-recommended">Best quality</span>':''}${it.used?'<span class="used-indicator">Used</span>':''}<img data-thumb-id="${it.id}" data-ext="${esc(it.ext||'')}" alt="" loading="lazy"></div><div class="image-tile-info"><strong title="${esc(it.filename)}">${esc(String(it.filename||'').split(/[\\\\/]/).pop())}</strong><span>${fmtNum(it.width||0)} × ${fmtNum(it.height||0)} · ${fmtSize(it.size)}${dup?` · ${esc(it.format||it.ext||'')}`:``}${it.score!=null?` · ${Math.round(it.score*100)}% match`:''}</span><span class="image-origin" title="${esc(it.path||imageOrigin(it))}">Folder: ${esc(imageOrigin(it))}</span></div><div class="image-tile-actions">${sorting?`<button data-image-act="keep" ${$('sortingView').value==='keep'?'disabled':''}>Keep</button><button data-image-act="reject" ${$('sortingView').value==='reject'?'disabled':''}>Reject</button>`:`<button data-image-act="open" title="Open original in default image application">Open</button>${dup?'<button data-image-act="not-duplicate">Not duplicate</button>':'<button data-image-act="similar">Similar</button>'}`}</div></article>`;
  if(reuse){
    const grid=$('imgGrid'), wanted=new Set(items.map(x=>x.id)), old=new Map();
    for(const node of [...grid.children]){const id=Number(node.dataset.imageId);if(wanted.has(id))old.set(id,node);else{const url=node.querySelector('img')?.src;if(gridPreviewUrls.delete(url))URL.revokeObjectURL(url);node.remove();}}
    let cursor=grid.firstElementChild;
    for(let i=0;i<items.length;i++){const it=items[i];let node=old.get(it.id);if(!node){const template=document.createElement('template');template.innerHTML=tileMarkup(it,i);node=template.content.firstElementChild;}
      if(node!==cursor)grid.insertBefore(node,cursor);cursor=node.nextElementSibling;}
  }else $('imgGrid').innerHTML=items.map(tileMarkup).join('');
  show('imgEmpty',!total);
  if(!total) $('imgEmpty').innerHTML=sorting?'<div><strong>No images in this review queue</strong>Refresh ranking or switch to Rejected / Kept.</div>':'<div><strong>No matching images</strong>Try a different description or add/index another folder.</div>';
  loadImageThumbnails(items).catch(()=>{});
  updateImageSelection();
}
async function loadImagePage(reset=false, preserveSearch=false) {
  if(imageDeletionBusy||duplicateBusy)return;
  if(reset) S.imageOffset=0;
  if(sortingActive) return loadSorting();
  if($('imgDupMode').checked) return runDuplicates(true);
  const spec=preserveSearch?null:S.imageSearchSpec;
  if(!spec) return loadBrowsePage();
  return applyImageSearch(spec);
}
async function loadImageThumbnail(it) {
  const img=document.querySelector(`[data-thumb-id="${it.id}"]`); if(!img || img.dataset.loaded) return;img.dataset.loaded='pending';
  try {
    const gifAuto=String(it.ext||'').toLowerCase()==='.gif'&&(S.settings?.app?.gif_autoplay!==false);
    const targetUrl=gifAuto?`/api/images/${it.id}/original`:it.thumbnail_url;
    const res=await fetch(S.api.url+targetUrl,{headers:{'x-imgtidy-token':S.api.token}});
    if(!res.ok)throw new Error('Thumbnail unavailable');const blob=await res.blob();
    if(!img.isConnected)return;
    const url=URL.createObjectURL(blob);gridPreviewUrls.add(url);img.src=url;img.dataset.loaded='1';
    if(!gifAuto)img.closest('.image-thumb').style.setProperty('--preview-bg',`url("${url}")`);
  }catch{img.closest('.image-thumb')?.classList.add('thumb-error');}
}
async function loadImageThumbnails(items) {
  const generation=gridPreviewGeneration,byId=new Map(items.map(it=>[it.id,it]));
  const queue=[];let active=0;
  const pump=()=>{
    if(generation!==gridPreviewGeneration)return;
    while(active<6&&queue.length){const item=queue.shift();active++;loadImageThumbnail(item).finally(()=>{active--;pump();});}
  };
  if(typeof IntersectionObserver==='undefined'){queue.push(...items);pump();return;}
  gridPreviewObserver=new IntersectionObserver(entries=>{
    if(generation!==gridPreviewGeneration)return;
    for(const entry of entries){if(!entry.isIntersecting)continue;gridPreviewObserver.unobserve(entry.target);const item=byId.get(Number(entry.target.dataset.thumbId));if(item)queue.push(item);}
    pump();
  },{root:$('imgViewport'),rootMargin:'400px 0px'});
  $('imgGrid').querySelectorAll('[data-thumb-id]').forEach(img=>{if(!img.dataset.loaded)gridPreviewObserver.observe(img);});
}
function updateImageSelection() {
  document.querySelectorAll('.image-tile').forEach(el=>el.classList.toggle('selected',S.imageSelected.has(Number(el.dataset.imageId))));
  $('imgSelectionCount').textContent=S.imageSelected.size?`${S.imageSelected.size} selected${!S.imageSearchSpec?' on this page':''}`:'';
  show('imgClearSelection',S.imageSelected.size>0);
  show('imgCompare',true);$('imgCompare').disabled=false;$('imgCompare').title='Open Splitscreen View (up to three images)';
  updateDuplicateActions();
  if(typeof updateSortingControls==='function')updateSortingControls();
}
async function openOriginalImage(id) {
  try {
    const it = S.imageResultsAll.find(x => x.id === id);
    if (!it?.path) throw new Error('The original image path is unavailable. Re-scan this folder.');
    const err = await window.imgtidy.openImage(it.path);
    if (err) throw new Error(err);
  } catch (e) { fail(e); }
}
async function viewFullImage(id) {
  try {
    const r=await fetch(S.api.url+`/api/images/${id}/original`,{headers:{'x-imgtidy-token':S.api.token}});
    if(!r.ok) throw new Error(await r.text());
    const blob=await r.blob(),url=URL.createObjectURL(blob),im=$('imageViewerImg');
    if(im.dataset.objectUrl) URL.revokeObjectURL(im.dataset.objectUrl);
    im.dataset.objectUrl=url;im.dataset.imageId=String(id); im.src=url;
    const it=S.imageResultsAll.find(x=>x.id===id);
    $('imageViewerCaption').textContent=it?`${it.filename} · ${it.width} × ${it.height} · ${fmtSize(it.size)}`:'';
    show('imageViewer',true);
  } catch(e){fail(e);}
}
const IMAGE_SEARCH_LIMIT=20000;
async function loadBrowsePage(){
  if(imageDeletionBusy||duplicateBusy)return;
  const seq=++S.imageSearchSeq;
  S.imageSearchSpec=null; S.imageSelected.clear(); S.imageAnchor=null;
  $('imgGrid').classList.add('searching'); $('imgResultCount').textContent='Loading images…';show('imgBanner',false);updateImageSelection();
  const params=new URLSearchParams({offset:String(Math.max(0,S.imageOffset)),limit:String(imagePageSize()),sort:$('imgSortSel').value,desc:String($('imgSortDir').textContent==='↓'),hide_used:String($('imgHideUsed').checked)});
  if(S.imageFolderIds!==null)params.set('folder_ids',S.imageFolderIds.join(','));
  try{
    let data=await imageApi('/api/images?'+params.toString());
    if(seq!==S.imageSearchSeq)return;
    const last=Math.max(0,Math.floor(Math.max(0,data.total-1)/imagePageSize())*imagePageSize());
    if(S.imageOffset>last){S.imageOffset=last;params.set('offset',String(last));data=await imageApi('/api/images?'+params.toString());}
    if(seq!==S.imageSearchSeq)return;
    S.imageResultsAll=data.items||[];S.imageTotal=data.total||0;renderImageResults();
  }catch(e){if(seq===S.imageSearchSeq){S.imageResultsAll=[];S.imageTotal=0;renderImageResults();fail(e);}}
  finally{if(seq===S.imageSearchSeq){$('imgGrid').classList.remove('searching');updateDuplicateActions();}}
}
function changeImagePage(offset){
  if(imageDeletionBusy||duplicateBusy)return;
  S.imageOffset=Math.max(0,offset);
  if(!S.imageSearchSpec)return loadBrowsePage();
  renderImageResults();
}
async function fetchImageSearch(spec){
  const folder_ids=S.imageFolderIds===null?null:[...S.imageFolderIds];
  const querySuffix=folder_ids===null?'':`&folder_ids=${encodeURIComponent(folder_ids.join(','))}`;
  if(!spec)throw new Error('No active search.');
  if(spec.mode==='color'){
    const data=await imageApi('/api/images/color-search',{color:spec.color,folder_ids,limit:IMAGE_SEARCH_LIMIT});
    return {items:data.items||[],banner:`Images with colours closest to ${spec.color.toUpperCase()} · ${fmtNum(data.items.length)} of ${fmtNum(data.indexed)} ranked images`};
  }
  const model=spec.model_key||$('imgModelSel').value||S.state.default_model;
  const keys=model==='both'?Object.keys(S.state.models||{}).filter(k=>S.state.models[k].enabled):[model];
  if(!keys.length)throw new Error('Enable at least one AI model.');
  const mergedSearch=async (path,body,limit=IMAGE_SEARCH_LIMIT)=>{
    const batches=await Promise.all(keys.map(k=>body?imageApi(path,{...body,folder_ids,model_key:k,limit}):imageApi(`${path}?limit=${limit}&model_key=${encodeURIComponent(k)}${querySuffix}`)));
    const merged=new Map();for(const batch of batches)for(const it of batch.items||[]){const prev=merged.get(it.id);if(prev)prev._scores.push(Number(it.score||0));else merged.set(it.id,{...it,_scores:[Number(it.score||0)]});}
    return [...merged.values()].map(it=>({...it,score:it._scores.reduce((a,b)=>a+b,0)/it._scores.length})).sort((a,b)=>b.score-a.score||a.id-b.id).slice(0,limit);
  };
  if(spec.mode==='image'){
    const items=await mergedSearch('/api/images/ai/search-by-image',{image_path:spec.imagePath});
    return {items,banner:`Visually similar to ${spec.fileName||'selected image'} · ${modelLabel(model)||model} · ${fmtNum(items.length)} matches`};
  }
  if(spec.referenceIds){const items=await mergedSearch('/api/images/ai/search-by-references',{ids:spec.referenceIds});return {items,banner:`Similar to ${spec.referenceIds.length} comparison image(s) · ${fmtNum(items.length)} matches`};}
  if(spec.similarId){const items=await mergedSearch(`/api/images/ai/similar/${spec.similarId}`);return {items,banner:`Images visually similar to selected image · ${fmtNum(items.length)} matches`};}
  const started=performance.now(),query=spec.query||'',exclude=spec.exclude||'';
  // A Not-only query ranks the least similar embeddings instead of just the first page of filenames.
  if(!query&&exclude){const items=await mergedSearch('/api/images/ai/search',{query:exclude,least_similar:true});return {items:items.map(({score,...item})=>item),banner:`Least similar to “${exclude}” · ${modelLabel(model)||model} · ${fmtNum(items.length)} ranked images (up to ${fmtNum(IMAGE_SEARCH_LIMIT)})`};}
  const positive=await mergedSearch('/api/images/ai/search',{query});
  const negative=exclude?await mergedSearch('/api/images/ai/search',{query:exclude},500):[];
  const negIds=new Set(negative.map(x=>x.id));
  const items=[...positive.filter(x=>!negIds.has(x.id)),...positive.filter(x=>negIds.has(x.id))];
  return {items,banner:`Results for “${query||'all images'}”${exclude?` · Not: ${exclude}`:''} · ${modelLabel(model)||model} · ${fmtNum(items.length)} ranked images (up to ${fmtNum(IMAGE_SEARCH_LIMIT)}) · ${((performance.now()-started)/1000).toFixed(2)} s`};
}
async function applyImageSearch(spec){
  if(imageDeletionBusy||duplicateBusy||sortingActive)return;
  if($('imgDupMode').checked){duplicatePrevious={spec,items:[],banner:''};return runDuplicates(true);}
  if(!spec){S.imageOffset=0;return loadBrowsePage();}
  const seq=++S.imageSearchSeq;S.imageSearchSpec=spec;S.imageSelected.clear();S.imageAnchor=null;updateImageSelection();
  $('imgResultCount').textContent='Searching…';$('imgGrid').classList.add('searching');
  try{
    const data=await fetchImageSearch(spec);if(seq!==S.imageSearchSeq)return;
    S.imageResultsAll=data.items;S.imageTotal=data.total??data.items.length;S.imageOffset=0;S.imageSelected.clear();S.imageAnchor=null;
    $('imgBannerText').textContent=data.banner;show('imgBanner',!!spec);renderImageResults();
  }catch(e){if(seq===S.imageSearchSeq){S.imageResultsAll=[];renderImageResults();fail(e);}}
  finally{if(seq===S.imageSearchSeq){$('imgGrid').classList.remove('searching');updateDuplicateActions();}}
}
async function showSimilarImages(id){return applyImageSearch({similarId:id,model_key:$('imgModelSel').value||S.state.default_model});}
async function rerunImageSpecialSearch(spec){return spec.mode==='duplicates'?runDuplicates(true):applyImageSearch(spec);}
async function runImageAiSearch(queryOverride,notOverride){
  if(imageDeletionBusy||duplicateBusy)return;
  const query=(queryOverride!==undefined?queryOverride:$('imgAiQuery').value).trim();
  const exclude=(notOverride!==undefined?notOverride:$('imgNotQuery').value).trim();
  clearImageReference();return applyImageSearch(query||exclude?{query,exclude,model_key:$('imgModelSel').value||S.state.default_model}:null);
}
$('imagesNavBtn').onclick=openImagesWorkspace;
$('imgBack').onclick=()=>{ if(imageDeletionBusy||duplicateBusy)return;if($('imgDupMode').checked){if(imageDeletionBusy||duplicateBusy)return;$('imgDupMode').checked=false;leaveDuplicateMode();return;} $('imgDupMode').checked=false;show('imgDupControls',false); ++S.imageSearchSeq; $('imgGrid').classList.remove('searching'); clearImageReference(); $('imgAiQuery').value=''; $('imgNotQuery').value=''; S.imageSearchSpec=null; S.imageOffset=0; loadImagePage(true,true); };
$('imgAddFolders').onclick=(e)=>{const r=e.currentTarget.getBoundingClientRect();openMenu(r.left,r.bottom+4,[{label:'Add a folder…',action:()=>addImageFolders().catch(fail)},{label:'Add all folders inside a folder…',action:()=>addImageFolders(true).catch(fail)}]);};
$('imgScan').onclick=scanImageFolders;
$('imgIndex').onclick=startImageIndex;
$('imgTestRun').onclick=async()=>{try{if(S.imageIndexPhase!=='idle')return;if(S.imageFolderIds?.length===0){toast('Select at least one folder.','error');return;}await imageApi('/api/images/index/start',{folder_ids:S.imageFolderIds||[],max_images:10,...imageIndexOptions()});S.imageIndexPhase='metadata';S.imageWasRunning=true;$('imgIndex').textContent='Stop indexing';show('imgIndexProgress',true);pollImageIndex();toast('Test run started: first 10 images per selected folder.','ok');}catch(e){fail(e);}};
$('imgShowLog').onclick=()=>window.imgtidy.openLogs();
async function changeImageFolders(ids){
  if(imageDeletionBusy||duplicateBusy){await refreshImageFolders();return;}
  S.imageFolderIds=ids;S.imageSelected.clear();S.imageAnchor=null;
  const pending=loadImagePage(true);await refreshImageFolders();await pending;
}
$('imgAllFolders').onclick=e=>{if(e.target.tagName!=='INPUT')return;changeImageFolders(S.imageFolderIds===null?[]:null).catch(fail);};
$('imgFolderList').onclick=e=>{const b=e.target.closest('[data-image-folder]');if(!b)return;const id=Number(b.dataset.imageFolder);
  // Checkboxes toggle membership; clicking a folder name while All is active focuses it.
  const current=S.imageFolderIds===null?[]:S.imageFolderIds;
  const ids=current.includes(id)?current.filter(x=>x!==id):[...current,id];
  changeImageFolders(ids).catch(fail);
};
async function resetUsed(folderId) {
  const label=folderId==null?'all folders':(S.imageFolders.find(f=>f.id===folderId)?.display_name||'this folder');
  const ok=await confirmBox('Reset used tags?',`Remove the Used indicator from all images in ${label}?`,'Reset used tags');
  if(!ok)return;
  try { const r=await imageApi('/api/images/used/reset',{folder_id:folderId}); toast(`Reset ${fmtNum(r.reset)} used tag(s).`,'ok'); if(S.imageSearchSpec) await loadImagePage(true); else await loadImagePage(true,true); await refreshImageFolders(); }
  catch(err){fail(err);}
}
async function removeImageFolder(id) {
  if(imageDeletionBusy||duplicateBusy||$('imgGrid').classList.contains('searching'))return toast('Finish the current operation first.','error');
  const folder=S.imageFolders.find(f=>f.id===id);if(!folder)return;
  const ok=await confirmBox('Remove folder from IMGTidy?',`Remove ${imageFolderLabel(folder)} from the library? No original files or folders will be deleted. Cached thumbnails and AI data can be cleared later using Forget deleted images in Settings.`,'Remove folder');
  if(!ok||imageDeletionBusy||duplicateBusy||$('imgGrid').classList.contains('searching'))return;
  imageDeletionBusy=true;updateDuplicateActions();
  let removed=false;
  try {
    await imageApi('/api/images/folders/remove',{folder_id:id});removed=true;
    if(S.imageFolderIds!==null)S.imageFolderIds=S.imageFolderIds.filter(fid=>fid!==id);
    S.imageSelected.clear();S.imageAnchor=null;
    if(compareItems.some(it=>it?.folder_id===id))$('compareClose').click();
    // Reference-based searches may point to a now-untracked image; reset them.
    const spec=$('imgDupMode').checked?duplicatePrevious?.spec:S.imageSearchSpec;
    if(spec?.similarId||spec?.referenceIds){if($('imgDupMode').checked)duplicatePrevious=null;else S.imageSearchSpec=null;}
    await refreshImageFolders();await refreshImageState();
    toast('Folder removed from IMGTidy. Original files are untouched.','ok');
  } catch(e){fail(e);} finally {imageDeletionBusy=false;updateDuplicateActions();}
  if(removed)await loadImagePage(true);
}
$('imgAllFolders').addEventListener('contextmenu',e=>{e.preventDefault();openMenu(e.clientX,e.clientY,[{label:'Reset all used tags',action:()=>resetUsed(null)}]);});
$('imgFolderList').addEventListener('contextmenu',e=>{const row=e.target.closest('[data-image-folder]');if(!row)return;e.preventDefault();const id=Number(row.dataset.imageFolder);openMenu(e.clientX,e.clientY,[{label:'Open folder',action:async()=>{await changeImageFolders([id]);}},{label:'Reset used tags in this folder',action:()=>resetUsed(id)},'-',{label:'Remove folder…',action:()=>removeImageFolder(id).catch(fail)}]);});
$('imgAiSearch').onclick=()=>runImageAiSearch();
$('imgModelSel').onchange=()=>{if(sortingActive){toast('Model changed. Refresh ranking to apply.');return;}if($('imgDupMode').checked&&$('imgDupKind').value==='ai'&&!duplicatePrevious?.spec&&!imageDeletionBusy&&!duplicateBusy)return runDuplicates();const spec=$('imgDupMode').checked?duplicatePrevious?.spec:S.imageSearchSpec;if(spec&&spec.mode!=='color'&&!imageDeletionBusy&&!duplicateBusy)applyImageSearch({...spec,model_key:$('imgModelSel').value});};
let imageReferenceUrl=null;
function clearImageReference(){
  if(imageReferenceUrl) URL.revokeObjectURL(imageReferenceUrl);
  imageReferenceUrl=null; $('imgSearchThumb').removeAttribute('src'); show('imgSearchThumb',false); show('imgSearchClear',false); $('imgSearchLabel').textContent='Search by Image'; $('imgSearchDrop').classList.remove('has');
}
async function searchReference(file){
  if(!file)return;
  if(imageDeletionBusy||duplicateBusy)return;
  const imagePath=window.imgtidy.pathForFile(file); if(!imagePath){toast('Could not read image path.','error');return;}
  clearImageReference();$('imgAiQuery').value='';$('imgNotQuery').value=''; imageReferenceUrl=URL.createObjectURL(file); $('imgSearchThumb').src=imageReferenceUrl; show('imgSearchThumb'); show('imgSearchClear'); $('imgSearchDrop').classList.add('has'); $('imgSearchLabel').textContent=file.name;
  await applyImageSearch({mode:'image',imagePath,fileName:file.name,model_key:$('imgModelSel').value||S.state.default_model});
}
$('imgSearchDrop').onclick=e=>{if(!e.target.closest('#imgSearchClear')) $('imgSearchFile').click();};
$('imgSearchDrop').onkeydown=e=>{if(e.target===$('imgSearchDrop') && ['Enter',' '].includes(e.key)){e.preventDefault();$('imgSearchFile').click();}};
$('imgSearchFile').onchange=e=>{const f=e.target.files[0]; searchReference(f); e.target.value='';};
for(const ev of ['dragenter','dragover','dragleave','drop']) $('imgSearchDrop').addEventListener(ev,e=>{e.preventDefault();e.stopPropagation();$('imgSearchDrop').classList.toggle('over',ev==='dragenter'||ev==='dragover');if(ev==='drop')searchReference(e.dataTransfer.files[0]);});
$('imgSearchClear').onclick=e=>{e.stopPropagation();if(imageDeletionBusy||duplicateBusy)return;clearImageReference();$('imgAiQuery').value='';$('imgNotQuery').value='';applyImageSearch(null);};
const ImageColorPicker = (() => {
  const PRESETS = [
    ['#ffffff', 'White'], ['#111111', 'Black'], ['#8a8a8a', 'Grey'], ['#d9c3a0', 'Beige'],
    ['#7a4a2a', 'Brown'], ['#d7262e', 'Red'], ['#f07b1f', 'Orange'], ['#f2d027', 'Yellow'],
    ['#3f9e45', 'Green'], ['#1fb5c9', 'Teal'], ['#2f5fd0', 'Blue'], ['#1c2a55', 'Navy'],
    ['#7b3fb8', 'Purple'], ['#f06aa6', 'Pink'],
  ];
  let h = 0, sat = 0, val = 1;   // white

  const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
  function toHex() {
    const f = (n) => {
      const k = (n + h / 60) % 6;
      return val - val * sat * Math.max(0, Math.min(k, 4 - k, 1));
    };
    return '#' + [f(5), f(3), f(1)].map((c) => Math.round(c * 255).toString(16).padStart(2, '0')).join('');
  }
  function fromHex(hex) {
    const m = /^#?([0-9a-f]{6}|[0-9a-f]{3})$/i.exec(hex.trim());
    if (!m) return false;
    let t = m[1];
    if (t.length === 3) t = t.split('').map((c) => c + c).join('');
    const [r, g, b] = [0, 2, 4].map((i) => parseInt(t.slice(i, i + 2), 16) / 255);
    const mx = Math.max(r, g, b), d = mx - Math.min(r, g, b);
    let hue = h;   // keep hue for greys so the slider doesn't jump
    if (d) {
      hue = mx === r ? ((g - b) / d) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
      hue = (hue * 60 + 360) % 360;
    }
    h = hue; sat = mx ? d / mx : 0; val = mx;
    return true;
  }
  function render(skipInput) {
    const hex = toHex();
    $('im_cpSV').style.backgroundColor = `hsl(${h}, 100%, 50%)`;
    $('im_cpSVKnob').style.left = `${sat * 100}%`;
    $('im_cpSVKnob').style.top = `${(1 - val) * 100}%`;
    $('im_cpHueKnob').style.left = `${(h / 360) * 100}%`;
    $('im_cpPreview').style.background = hex;
    $('im_colorDot').style.background = hex;
    if (!skipInput) { $('im_cpHex').value = hex.toUpperCase(); $('im_cpHex').classList.remove('bad'); }
    $('im_cpSwatches').querySelectorAll('button').forEach((b) => b.classList.toggle('on', b.dataset.hex === hex));
  }
  function drag(el, onMove) {
    el.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      el.setPointerCapture(e.pointerId);
      const move = (ev) => {
        const r = el.getBoundingClientRect();
        onMove(clamp((ev.clientX - r.left) / r.width, 0, 1), clamp((ev.clientY - r.top) / r.height, 0, 1));
        render();
      };
      move(e);
      el.onpointermove = move;
      el.onpointerup = el.onpointercancel = () => { el.onpointermove = null; };
    });
  }
  function apply() {
    if (!fromHex($('im_cpHex').value)) { $('im_cpHex').classList.add('bad'); return; }
    render();
    if(imageDeletionBusy||duplicateBusy)return;clearImageReference();$('imgAiQuery').value='';$('imgNotQuery').value='';applyImageSearch({mode:'color',color:toHex()});close();
  }
  function isOpen() { return !$('im_colorPop').classList.contains('hidden'); }
  function open() {
    show('im_colorPop', true);
    $('im_colorBtn').classList.add('open');
    $('im_colorBtn').setAttribute('aria-expanded', 'true');
    render();
    $('im_cpApply').focus();
  }
  function close(returnFocus) {
    if (!isOpen()) return;
    show('im_colorPop', false);
    $('im_colorBtn').classList.remove('open');
    $('im_colorBtn').setAttribute('aria-expanded', 'false');
    if (returnFocus) $('im_colorBtn').focus();
  }

  $('im_cpSwatches').innerHTML = PRESETS.map(([hex, name]) =>
    `<button data-hex="${hex}" title="${name}" aria-label="${name}" style="background:${hex}"></button>`).join('');
  $('im_cpSwatches').addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (b) { fromHex(b.dataset.hex); render(); }
  });
  $('im_cpSwatches').addEventListener('dblclick', (e) => { if (e.target.closest('button')) apply(); });
  drag($('im_cpSV'), (x, y) => { sat = x; val = 1 - y; });
  drag($('im_cpHue'), (x) => { h = Math.min(359.9, x * 360); });
  $('im_cpSV').addEventListener('keydown', (e) => {
    const d = e.shiftKey ? 0.1 : 0.02;
    const k = { ArrowLeft: [-d, 0], ArrowRight: [d, 0], ArrowUp: [0, d], ArrowDown: [0, -d] }[e.key];
    if (k) { e.preventDefault(); sat = clamp(sat + k[0], 0, 1); val = clamp(val + k[1], 0, 1); render(); }
    if (e.key === 'Enter') apply();
  });
  $('im_cpHue').addEventListener('keydown', (e) => {
    const d = (e.shiftKey ? 30 : 5) * ({ ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[e.key] || 0);
    if (d) { e.preventDefault(); h = (h + d + 360) % 360; render(); }
    if (e.key === 'Enter') apply();
  });
  $('im_cpHex').addEventListener('input', () => {
    const ok = fromHex($('im_cpHex').value);
    $('im_cpHex').classList.toggle('bad', !ok && $('im_cpHex').value.length >= 4);
    if (ok) render(true);
  });
  $('im_cpHex').addEventListener('keydown', (e) => { if (e.key === 'Enter') apply(); });
  $('im_cpApply').onclick = apply;
  $('im_colorBtn').onclick = () => (isOpen() ? close() : open());
  document.addEventListener('pointerdown', (e) => {
    if (isOpen() && !e.target.closest('.colorpick')) close();
  });
  render();
  return { isOpen, close };
})();
$('imgAiQuery').addEventListener('keydown',e=>{if(e.key==='Enter')runImageAiSearch();});
$('imgNotQuery').addEventListener('keydown',e=>{if(e.key==='Enter')runImageAiSearch();});
$('imgPrev').onclick=()=>changeImagePage(S.imageOffset-imagePageSize());
$('imgNext').onclick=()=>changeImagePage(S.imageOffset+imagePageSize());
$('imgPageJump').onchange=()=>{const page=Math.max(1,Math.min(Number($('imgPageJump').max)||1,Math.floor(Number($('imgPageJump').value)||1)));changeImagePage((page-1)*imagePageSize());};
$('imgPageSize').oninput=()=>{$('imgPageSizeOut').textContent=imagePageSize();};
$('imgPageSize').onchange=()=>{saveImageViewPrefs();changeImagePage(0);};
$('imgTileSize').oninput=()=>{document.documentElement.style.setProperty('--img-tile-width',`${$('imgTileSize').value}px`);saveImageViewPrefs();};
$('imgSortSel').onchange=()=>changeImagePage(0);
$('imgSortDir').onclick=()=>{$('imgSortDir').textContent=$('imgSortDir').textContent==='↑'?'↓':'↑';changeImagePage(0);};
$('imgShowDetails').onchange=e=>{document.body.classList.toggle('img-no-details',!e.target.checked);try{localStorage.setItem('imgtidy.showImageDetails',e.target.checked?'1':'0');}catch{}};
try { const detailPref=localStorage.getItem('imgtidy.showImageDetails'); if(detailPref!==null){$('imgShowDetails').checked=detailPref==='1';document.body.classList.toggle('img-no-details',detailPref!=='1');} } catch {}
$('imgHideUsed').onchange=()=>{saveImageViewPrefs();if($('imgDupMode').checked)return runDuplicates(true);changeImagePage(0);};
function saveImageViewPrefs(){try{localStorage.setItem('imgtidy.imageViewPrefs',JSON.stringify({pageSize:imagePageSize(),tileSize:Number($('imgTileSize').value),hideUsed:$('imgHideUsed').checked}));}catch{}}
try{const p=JSON.parse(localStorage.getItem('imgtidy.imageViewPrefs')||'null');if(p){if(Number.isFinite(p.pageSize))$('imgPageSize').value=String(Math.max(50,Math.min(2000,p.pageSize)));if(Number.isFinite(p.tileSize))$('imgTileSize').value=String(Math.max(150,Math.min(360,p.tileSize)));$('imgHideUsed').checked=p.hideUsed===true;}}catch{}
$('imgPageSizeOut').textContent=imagePageSize();
document.documentElement.style.setProperty('--img-tile-width',`${$('imgTileSize').value}px`);
async function installImageDecoder(kind){
  if(!await confirmBox('Install optional decoder?', 'Download and install '+(kind==='heif'?'HEIC / HEIF':kind==='svg'?'SVG':'RAW')+' support into IMGTidy’s Python environment? Restart IMGTidy afterwards.', 'Install'))return;
  const buttons=[$('imgInstallHeif'),$('imgInstallRaw'),$('imgInstallSvg')];buttons.forEach(b=>b.disabled=true);
  $('imgDecoderStatus').textContent='Installing…';
  try{const st=await imageApi('/api/images/index/status');if(st.running)throw new Error('Stop indexing before installing a decoder.');await window.imgtidy.installDecoder(kind);$('imgDecoderStatus').textContent='Installed. Restart IMGTidy before indexing these formats.';}catch(e){$('imgDecoderStatus').textContent='Installation failed: '+e.message;}finally{buttons.forEach(b=>b.disabled=false);}
}
$('imgInstallHeif').onclick=()=>installImageDecoder('heif');
$('imgInstallRaw').onclick=()=>installImageDecoder('raw');
$('imgInstallSvg').onclick=()=>installImageDecoder('svg');
$('imgRefresh').onclick=()=>loadImagePage(true);
$('imgFolderFilter').oninput=refreshImageFolders;
$('imgClearSelection').onclick=()=>{S.imageSelected.clear();updateImageSelection();};
$('imgGrid').addEventListener('click',e=>{
  if(imageDeletionBusy||duplicateBusy||$('imgGrid').classList.contains('searching'))return;
  const action=e.target.closest('[data-image-act]');
  const tile=e.target.closest('.image-tile'); if(!tile)return;
  const id=Number(tile.dataset.imageId);
  if(action){if(['keep','reject'].includes(action.dataset.imageAct)){sortingDecide([id],action.dataset.imageAct);return;}if(action.dataset.imageAct==='open')openOriginalImage(id);else if(action.dataset.imageAct==='not-duplicate') excludeDuplicateImage(id);else showSimilarImages(id);return;}
  if(e.detail>1){viewFullImage(id);return;}
  if($('imgDupMode').checked && ($('imgGrid').classList.contains('searching')||duplicateBusy||!duplicateReady))return;
  const ids=[...S.imageResultsAll].map(x=>x.id),idx=ids.indexOf(id);
  if(e.shiftKey && S.imageAnchor!=null){const a=ids.indexOf(S.imageAnchor),lo=Math.min(a,idx),hi=Math.max(a,idx);S.imageSelected.clear();ids.slice(lo,hi+1).forEach(x=>S.imageSelected.add(x));}
  else if(e.ctrlKey||e.metaKey){S.imageSelected.has(id)?S.imageSelected.delete(id):S.imageSelected.add(id);S.imageAnchor=id;}
  else {S.imageSelected.clear();S.imageSelected.add(id);S.imageAnchor=id;}
  updateImageSelection();if(sortingActive)tile.focus({preventScroll:true});
});
$('imgGrid').addEventListener('dragstart', e => {
  if($('imgGrid').classList.contains('searching')||imageDeletionBusy||duplicateBusy){e.preventDefault();return;}
  const tile=e.target.closest('.image-tile'); if(!tile) return;
  const id=Number(tile.dataset.imageId), item=S.imageResultsAll.find(x=>x.id===id);
  if(!$('imageCompare').classList.contains('hidden') && !e.altKey && item){
    if(!S.imageSelected.has(id)){if(!e.ctrlKey&&!e.metaKey&&!e.shiftKey)S.imageSelected.clear();S.imageSelected.add(id);S.imageAnchor=id;updateImageSelection();}
    e.dataTransfer.setData('application/x-imgtidy-image',String(id));e.dataTransfer.effectAllowed='copy';return;
  }
  // Cancel Chromium's internal DOM drag. Electron's main process starts a real
  // Windows file drag so Resolve, Premiere and Explorer receive the original.
  e.preventDefault();
  if(!item?.path) { toast('The original image path is unavailable. Re-scan this folder.','error'); return; }
  if(!S.imageSelected.has(id)){
    if(!e.ctrlKey&&!e.metaKey&&!e.shiftKey)S.imageSelected.clear();
    S.imageSelected.add(id);S.imageAnchor=id;updateImageSelection();
  }
  try { window.imgtidy.startDrag([item.path]); }
  catch(err) { toast(`Could not start file drag: ${err.message||err}`,'error'); return; }
  if(S.settings?.app?.auto_mark_used !== false) {
    item.used=1;
    if(!tile.querySelector('.used-indicator')) tile.querySelector('.image-thumb')?.insertAdjacentHTML('afterbegin','<span class="used-indicator">Used</span>');
    imageApi(`/api/images/${id}/used`, {used:true}).catch(err=>console.warn('Could not persist used tag:',err));
  }
});
$('imgGrid').addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.target.closest('button')){const t=e.target.closest('.image-tile');if(t)viewFullImage(Number(t.dataset.imageId));}});
$('imageViewerClose').onclick=()=>{const im=$('imageViewerImg');if(im.dataset.objectUrl)URL.revokeObjectURL(im.dataset.objectUrl);im.removeAttribute('src');delete im.dataset.imageId;show('imageViewer',false);};
$('imageViewer').addEventListener('click',e=>{if(e.target.id==='imageViewer')$('imageViewerClose').click();});
document.addEventListener('keydown',e=>{
  if(!S.imageMode)return;
  if(sortingActive && $('imageViewer').classList.contains('hidden') && ['Delete','Backspace'].includes(e.key))return;
  if(e.key==='Escape' && !$('imageCompare').classList.contains('hidden') && $('imageViewer').classList.contains('hidden')){$('compareClose').click();return;}
  if(e.target.closest?.('#imageCompare'))return;
  if(e.key==='Escape' && !$('imageViewer').classList.contains('hidden')){$('imageViewerClose').click();return;}
  if((e.key==='Delete'||e.key==='Backspace')&&S.imageSelected.size&&!['INPUT','TEXTAREA'].includes(document.activeElement.tagName)){e.preventDefault();deleteSelectedImages();}
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='a'&&!['INPUT','TEXTAREA'].includes(document.activeElement.tagName)){e.preventDefault();if(imageDeletionBusy||duplicateBusy||$('imgGrid').classList.contains('searching'))return;if($('imgDupMode').checked){selectNonBestDuplicates();return;}S.imageResultsAll.forEach(it=>S.imageSelected.add(it.id));updateImageSelection();}
});
let imageDeletionBusy=false;
async function deleteSelectedImages() {
  if(sortingActive)return recycleSorting();
  if(imageDeletionBusy||duplicateBusy||$('imgGrid').classList.contains('searching')||($('imgDupMode').checked&&!duplicateReady)){toast('Finish the current search before deleting images.','error');return;}
  const ids=[...S.imageSelected]; if(!ids.length)return;
  const seq=S.imageSearchSeq, isDup=$('imgDupMode').checked, selected=new Set(ids);
  const best=isDup?S.imageResultsAll.filter(x=>selected.has(x.id)&&x.recommended).length:0;
  imageDeletionBusy=true;updateDuplicateActions();
  let moved=[], failures=0;
  try{
    const ok=await confirmBox('Move images to Recycle Bin?',`Move ${ids.length} selected image(s) to the Windows Recycle Bin?${best?` WARNING: ${best} selected image(s) are marked Best quality.`:''}${isDup&&$('imgDupKind').value!=='exact'?' Visual matches may be different images; review them before confirming.':''} Original files will not be permanently deleted.`,'Move to Recycle Bin',true);
    if(!ok)return;
    if(seq!==S.imageSearchSeq||$('imgGrid').classList.contains('searching')){toast('The results changed. Please select images again.','error');return;}
    // Keep the existing API's 500-file limit, but allow one confirmed bulk action.
    for(let i=0;i<ids.length;i+=500){
      const batch=ids.slice(i,i+500);
      const result=await imageApi('/api/images/delete',{ids:batch});
      moved.push(...result.moved_to_recycle_bin);failures+=batch.length-result.moved_to_recycle_bin.length;
    }
    toast(`${fmtNum(moved.length)} image(s) moved to Recycle Bin.${failures?` ${fmtNum(failures)} not moved.`:''}`,failures?'error':'ok');
  }catch(e){fail(e);if(moved.length)toast(`${fmtNum(moved.length)} images already moved before the error.`,'error');}
  finally{
    if(moved.length){const removed=new Set(moved);if(duplicateSearchScope!==null)duplicateSearchScope=duplicateSearchScope.filter(id=>!removed.has(id));if(duplicatePrevious)duplicatePrevious.items=duplicatePrevious.items.filter(x=>!removed.has(x.id));S.imageSelected.clear();}
    imageDeletionBusy=false;updateDuplicateActions();
    if(moved.length){await refreshImageFolders();await refreshImageState();await loadImagePage(true);}
  }
}
// Three persistent comparison slots; full-resolution blobs are released on replacement/close.
const compareItems=[null,null,null], compareViews=[null,null,null];
function releaseCompare(i){const v=compareViews[i];if(v){v.abort.abort();if(v.url)URL.revokeObjectURL(v.url);}compareViews[i]=null;}
function applyCompare(v){if(!v||!v.img.naturalWidth)return;const w=v.stage.clientWidth,h=v.stage.clientHeight;if(!w||!h)return;const fit=Math.min(w/v.img.naturalWidth,h/v.img.naturalHeight);const scale=v.actual?1:fit*v.zoom;v.img.style.width=`${v.img.naturalWidth*scale}px`;v.img.style.height=`${v.img.naturalHeight*scale}px`;v.img.style.transform=`translate(${v.x*w}px,${v.y*h}px)`;v.info.textContent=`${Math.round(scale*100)}%`;}
function compareTargets(v){return $('compareSync').checked?compareViews.filter(Boolean):[v];}
function resetCompare(v,actual=false){for(const t of compareTargets(v)){t.zoom=1;t.actual=actual;t.x=t.y=0;applyCompare(t);}}
function setCompareSlot(i,item){compareItems[i]=item;renderCompareSlot(i);}
function renderCompareSlot(i){
  $('compareSimilar').disabled=sortingActive||!compareItems.some(Boolean);
  releaseCompare(i);const slot=$('compareSlots').children[i],item=compareItems[i];if(!slot)return;
  slot.innerHTML=`<div class="compare-label" title="${esc(item?.path||'')}">${item?esc(item.filename):'Slot '+(i+1)}</div><div class="compare-stage" tabindex="0"><span class="compare-placeholder">${item?'Loading full-resolution image…':'Drop an image here'}</span></div><div class="compare-meta muted small">${item?`${fmtNum(item.width||0)} × ${fmtNum(item.height||0)} · ${fmtSize(item.size)} · ${esc(imageOrigin(item))}`:'Empty slot'}</div><div class="compare-actions"><button data-c="fit" ${item?'':'disabled'}>Fit</button><button data-c="actual" ${item?'':'disabled'}>100%</button><span class="compare-zoom small muted"></span><span class="spacer"></span><button data-c="swap" ${i===2?'disabled':''} title="Swap with next slot">⇄</button><button data-c="clear" ${item?'':'disabled'} title="Clear slot">×</button></div>`;
  const stage=slot.querySelector('.compare-stage');slot.ondragover=e=>{if(e.dataTransfer.types.includes('application/x-imgtidy-image')){e.preventDefault();e.dataTransfer.dropEffect='copy';}};slot.ondrop=e=>{const id=Number(e.dataTransfer.getData('application/x-imgtidy-image'));const it=S.imageResultsAll.find(x=>x.id===id);if(it){e.preventDefault();setCompareSlot(i,it);}};
  slot.onclick=e=>{const act=e.target.closest('[data-c]')?.dataset.c;if(act==='clear')setCompareSlot(i,null);if(act==='swap'&&i<2){[compareItems[i],compareItems[i+1]]=[compareItems[i+1],compareItems[i]];renderCompareSlot(i);renderCompareSlot(i+1);}if(act==='fit'||act==='actual'){const v=compareViews[i];if(v)resetCompare(v,act==='actual');}};
  if(!item)return;const img=document.createElement('img');img.draggable=false;img.alt='';const v={img,stage,info:slot.querySelector('.compare-zoom'),abort:new AbortController(),url:null,zoom:1,actual:false,x:0,y:0};compareViews[i]=v;
  img.onload=()=>{if(compareViews[i]!==v)return;stage.querySelector('.compare-placeholder')?.remove();applyCompare(v);};img.onerror=()=>{if(compareViews[i]===v){stage.querySelector('.compare-placeholder').textContent='Unable to display this image';}};
  stage.append(img);fetch(S.api.url+`/api/images/${item.id}/original`,{headers:{'x-imgtidy-token':S.api.token},signal:v.abort.signal}).then(r=>{if(!r.ok)throw Error('Unavailable');return r.blob();}).then(blob=>{if(compareViews[i]!==v)return;v.url=URL.createObjectURL(blob);img.src=v.url;}).catch(()=>{if(compareViews[i]===v)stage.querySelector('.compare-placeholder').textContent='Original unavailable';});
  stage.onwheel=e=>{e.preventDefault();if(!img.naturalWidth)return;const fit=Math.min(stage.clientWidth/img.naturalWidth,stage.clientHeight/img.naturalHeight);const z=Math.max(.1,Math.min(20,(v.actual?1/fit:v.zoom)*(e.deltaY<0?1.12:1/1.12)));for(const t of compareTargets(v)){t.actual=false;t.zoom=z;applyCompare(t);}};
  let drag=null;stage.onpointerdown=e=>{if(e.button!==0||!img.naturalWidth)return;drag={x:e.clientX,y:e.clientY};stage.setPointerCapture(e.pointerId);};stage.onpointermove=e=>{if(!drag)return;const dx=(e.clientX-drag.x)/stage.clientWidth,dy=(e.clientY-drag.y)/stage.clientHeight;drag={x:e.clientX,y:e.clientY};for(const t of compareTargets(v)){t.x+=dx;t.y+=dy;applyCompare(t);}};stage.onpointerup=stage.onpointercancel=stage.onlostpointercapture=()=>drag=null;
}
function openImageComparison(){if(!$('imageCompare').classList.contains('hidden'))return;const chosen=[...S.imageSelected].slice(0,3).map(id=>S.imageResultsAll.find(x=>x.id===id)).filter(Boolean);for(let i=0;i<3;i++)compareItems[i]=chosen[i]||null;show('imageCompare',true);$('compareSlots').innerHTML='<section class="compare-slot"></section>'.repeat(3);for(let i=0;i<3;i++)renderCompareSlot(i);}
$('imgCompare').onclick=openImageComparison;
$('compareSimilar').onclick=()=>{if(sortingActive)return;const referenceIds=[...new Set(compareItems.filter(Boolean).map(x=>x.id))];if(referenceIds.length)return applyImageSearch({referenceIds,model_key:$('imgModelSel').value||S.state.default_model});};
$('compareFit').onclick=()=>compareViews.filter(Boolean).forEach(v=>resetCompare(v));
$('compareActual').onclick=()=>compareViews.filter(Boolean).forEach(v=>resetCompare(v,true));
$('compareClose').onclick=()=>{show('imageCompare',false);for(let i=0;i<3;i++){releaseCompare(i);compareItems[i]=null;}$('compareSlots').innerHTML='';};
new ResizeObserver(()=>compareViews.forEach(applyCompare)).observe($('compareSlots'));
$('imgGrid').addEventListener('contextmenu',e=>{const tile=e.target.closest('.image-tile');if(!tile)return;const it=S.imageResultsAll.find(x=>x.id===Number(tile.dataset.imageId));if(!it)return;e.preventDefault();openMenu(e.clientX,e.clientY,[0,1,2].map(i=>({label:`Add to Splitscreen slot ${i+1}`,action:()=>{openImageComparison();setCompareSlot(i,it);}})));});
boot().catch((e) => showFatal(e.message, []));

// Duplicate review: scope is always the highlighted folder intersected with the
// search results active when entering this mode. No search means every indexed image.
let duplicateSearchScope=null, duplicatePrevious=null, duplicateReady=false, duplicateBusy=false;
function updateDuplicateActions(){
  const busy=!duplicateReady||duplicateBusy||imageDeletionBusy||$('imgGrid').classList.contains('searching');
  $('imgDupMode').disabled=imageDeletionBusy||duplicateBusy;
  $('imgDupSelect').disabled=busy||!S.imageResultsAll.some(x=>!x.recommended);
  $('imgDupDelete').disabled=busy||!S.imageSelected.size;
  $('imgDupExcludeAll').disabled=busy||!S.imageResultsAll.length;
  $('imgDupExcludeAll').textContent=S.imageSelected.size?'Mark selected as not duplicates':'Mark all as not duplicates';
  $('imgDupKind').disabled=imageDeletionBusy||duplicateBusy;
}
function selectNonBestDuplicates(){
  if(!$('imgDupMode').checked||!duplicateReady||duplicateBusy||imageDeletionBusy||$('imgGrid').classList.contains('searching'))return;
  S.imageSelected=new Set(S.imageResultsAll.filter(x=>!x.recommended).map(x=>x.id));
  S.imageAnchor=null;updateImageSelection();
}
async function runDuplicates(refreshScope=false){
  if(!$('imgDupMode').checked)return;
  show('imgDupThresholdWrap',$('imgDupKind').value==='ai');
  const spec={mode:'duplicates',kind:$('imgDupKind').value,ids:duplicateSearchScope,folder_ids:S.imageFolderIds===null?null:[...S.imageFolderIds]};
  const seq=++S.imageSearchSeq;duplicateReady=false;
  S.imageSearchSpec=spec;S.imageResultsAll=[];S.imageOffset=0;S.imageSelected.clear();S.imageAnchor=null;
  renderImageResults();$('imgGrid').classList.add('searching');show('imgEmpty',false);updateDuplicateActions();
  const folderNames=spec.folder_ids?.map(id=>imageFolderLabel(S.imageFolders.find(x=>x.id===id)||{}));
  const scope=(folderNames===undefined?'All folders':folderNames.length===1?folderNames[0]:`${folderNames.length} selected folders`)+(duplicatePrevious?.spec?' · current search results':'');
  $('imgDupScopeLabel').textContent=scope;
  $('imgResultCount').textContent='Finding duplicates…';$('imgBannerText').textContent=`Finding duplicates · ${scope}`;show('imgBanner',true);
  try{
    if(refreshScope){
      const search=duplicatePrevious?.spec;
      if(search){const result=await fetchImageSearch(search);if(seq!==S.imageSearchSeq||!$('imgDupMode').checked)return;duplicatePrevious.items=result.items;duplicatePrevious.banner=result.banner;duplicateSearchScope=result.items.filter(x=>!$('imgHideUsed').checked||!x.used).map(x=>x.id);}
      else duplicateSearchScope=null;
      spec.ids=duplicateSearchScope;
    }
    const dupModel=$('imgModelSel').value==='both'?Object.keys(S.state.models||{}).find(k=>S.state.models[k].enabled):$('imgModelSel').value;
    const data=await imageApi('/api/images/duplicates',{mode:spec.kind,folder_ids:spec.folder_ids,ids:spec.ids,model_key:dupModel,threshold:Number($('imgDupThreshold').value)});
    if(seq!==S.imageSearchSeq||!$('imgDupMode').checked)return;
    S.imageResultsAll=data.groups.flat();duplicateReady=true;
    $('imgBannerText').textContent=`${fmtNum(data.groups.length)} duplicate candidate groups · ${fmtNum(data.scanned)} images checked · ${scope}${data.candidate_cap_reached?' · candidate bucket limit reached':''}${data.approximate?' · approximate AI matching':''}${data.ai_indexed==null?'':` · ${fmtNum(data.ai_indexed)} AI-indexed · ${modelLabel(dupModel)||dupModel}`}`;
    renderImageResults();
    if(!S.imageResultsAll.length)$('imgEmpty').innerHTML='<div><strong>No duplicate groups found</strong>Choose another folder or detection type.</div>';
  }catch(e){if(seq===S.imageSearchSeq){$('imgResultCount').textContent='Duplicate search failed';fail(e);}}finally{if(seq===S.imageSearchSeq){$('imgGrid').classList.remove('searching');updateDuplicateActions();}}
}
async function leaveDuplicateMode(){
  if(typeof syncLibraryModes==='function')syncLibraryModes();
  ++S.imageSearchSeq;duplicateReady=false;$('imgGrid').classList.remove('searching');show('imgDupControls',false);show('imgDupExclusions',false);show('imgDupRestore',false);
  const previous=duplicatePrevious;duplicatePrevious=null;duplicateSearchScope=null;
  S.imageSelected.clear();S.imageAnchor=null;S.imageOffset=0;S.imageSearchSpec=previous?.spec||null;
  await applyImageSearch(previous?.spec||null);
}
$('imgDupMode').onchange=()=>{
  if(typeof syncLibraryModes==='function')syncLibraryModes();
  if($('imgDupMode').checked){
    if($('imgGrid').classList.contains('searching')||imageDeletionBusy){$('imgDupMode').checked=false;toast('Finish the current operation first.','error');return;}
    duplicatePrevious={spec:S.imageSearchSpec,items:S.imageResultsAll.slice(),folder_ids:S.imageFolderIds,banner:$('imgBannerText').textContent};
    duplicateSearchScope=S.imageSearchSpec?S.imageResultsAll.filter(x=>!$('imgHideUsed').checked||!x.used).map(x=>x.id):null;
    show('imgDupControls',true);runDuplicates();
  }else leaveDuplicateMode();
};
$('imgDupKind').onchange=()=>runDuplicates(true);
$('imgDupThreshold').onchange=()=>{if($('imgDupThreshold').checkValidity())runDuplicates();};
$('imgDupSelect').onclick=selectNonBestDuplicates;
$('imgDupDelete').onclick=()=>{if($('imgDupMode').checked)deleteSelectedImages();};
// Saved exclusions only remove candidates from this snapshot; no new similarity scan.
// Group order and remaining members stay stable. Drop groups with fewer than two members.
function applyDuplicateExclusionsLocally(ids){
  const removed=new Set(ids), groups=new Map();
  for(const item of S.imageResultsAll){
    if(!groups.has(item.duplicate_group))groups.set(item.duplicate_group,[]);
    groups.get(item.duplicate_group).push(item);
  }
  S.imageResultsAll=[...groups.values()].flatMap(group=>{
    const remaining=group.filter(item=>!removed.has(item.id));
    if(remaining.length<2)return [];
    if(remaining.length===group.length)return group;
    // Retain the server's ranked order; promote first survivor if the best was excluded.
    return remaining.map((item,i)=>({...item,recommended:i===0}));
  });
  // Avoid accidental deletion of old selections after recommendations change.
  S.imageSelected.clear();S.imageAnchor=null;
  const count=new Set(S.imageResultsAll.map(x=>x.duplicate_group)).size;
  $('imgBannerText').textContent=$('imgBannerText').textContent.replace(/^.*? duplicate candidate groups/,`${fmtNum(count)} duplicate candidate groups`);
  renderImageResults();
  if(!S.imageResultsAll.length)$('imgEmpty').innerHTML='<div><strong>No duplicate groups remaining</strong>Start a new search to find more candidates.</div>';
  updateImageSelection();
}
$('imgDupExcludeAll').onclick=async()=>{
  if(!duplicateReady||duplicateBusy||imageDeletionBusy||$('imgGrid').classList.contains('searching'))return;
  const selected=new Set(S.imageSelected), all=!selected.size, groups=new Map();
  for(const item of S.imageResultsAll){if(!groups.has(item.duplicate_group))groups.set(item.duplicate_group,{ids:[],anchors:[]});const g=groups.get(item.duplicate_group);g.ids.push(item.id);if(all||selected.has(item.id))g.anchors.push(item.id);}
  const payload=[...groups.values()].filter(g=>g.anchors.length);
  if(!payload.length)return;
  const seq=S.imageSearchSeq;duplicateBusy=true;updateDuplicateActions();
  try{if(!await confirmBox('Save duplicate exclusions?',`Exclude ${all?'all current duplicate candidates':`${selected.size} selected image(s)`} from their current groups? This does not delete any files. You can restore pairs in Manage exclusions.`,'Save exclusions'))return;
    if(seq!==S.imageSearchSeq)return;
    await imageApi('/api/images/duplicate-exclusions',{groups:payload});toast('Duplicate exclusions saved.','ok');if(seq===S.imageSearchSeq&&$('imgDupMode').checked){applyDuplicateExclusionsLocally(payload.flatMap(g=>g.anchors));if(!$('imgDupExclusions').classList.contains('hidden'))await refreshDuplicateExclusions();}
  }catch(e){fail(e);}finally{duplicateBusy=false;updateDuplicateActions();}
};
async function excludeDuplicateImage(id){
  if(!$('imgDupMode').checked||!duplicateReady||duplicateBusy||imageDeletionBusy||$('imgGrid').classList.contains('searching'))return;
  const item=S.imageResultsAll.find(x=>x.id===id);if(!item)return;
  const peers=S.imageResultsAll.filter(x=>x.duplicate_group===item.duplicate_group&&x.id!==id).map(x=>x.id);
  if(!peers.length)return;
  const seq=S.imageSearchSeq;duplicateBusy=true;updateDuplicateActions();
  try{
    await imageApi('/api/images/duplicate-exclusions',{anchor_id:id,peer_ids:peers});
    toast('Excluded from this group. Restore in Manage exclusions.','ok');
    if(seq===S.imageSearchSeq&&$('imgDupMode').checked){applyDuplicateExclusionsLocally([id]);if(!$('imgDupExclusions').classList.contains('hidden'))await refreshDuplicateExclusions();}
  }catch(e){fail(e);}finally{duplicateBusy=false;updateDuplicateActions();}
}
async function refreshDuplicateExclusions(){
  try{const data=await imageApi('/api/images/duplicate-exclusions');const sel=$('imgDupExclusions');sel.replaceChildren();for(const it of data.items){const opt=document.createElement('option');opt.value=`${it.image_a},${it.image_b}`;opt.textContent=`${it.name_a} ↔ ${it.name_b}`;sel.append(opt);}show('imgDupExclusions',true);show('imgDupRestore',true);$('imgDupRestore').disabled=!data.items.length;if(!data.items.length){const opt=document.createElement('option');opt.textContent='No exclusions';sel.append(opt);}}catch(e){fail(e);}
}
$('imgDupManage').onclick=refreshDuplicateExclusions;
$('imgDupRestore').onclick=async()=>{if(duplicateBusy||imageDeletionBusy||!duplicateReady||!$('imgDupMode').checked)return;duplicateBusy=true;updateDuplicateActions();try{const ids=$('imgDupExclusions').value.split(',').map(Number);await imageApi('/api/images/duplicate-exclusions',{ids,restore:true});await refreshDuplicateExclusions();if($('imgDupMode').checked)await runDuplicates();}catch(e){fail(e);}finally{duplicateBusy=false;updateDuplicateActions();}};

// Sorting uses a stable, explicitly refreshed snapshot. Decisions never re-run ranking.
let sortingActive=false, sortingSnapshot=[], sortingUndoStack=[], sortingBusy=false, sortingStats={}, sortingUnranked=0, sortingPendingCache=null, sortingLoadedView='pending', sortingGroup='all';
function sortingScopeKey(){return JSON.stringify(S.imageFolderIds===null?null:[...S.imageFolderIds].sort((a,b)=>a-b));}
function syncLibraryModes(){
  for(const [id,active] of [['imgModeImages',!sortingActive&&!$('imgDupMode').checked],['imgModeDuplicates',!sortingActive&&$('imgDupMode').checked],['imgModeSorting',sortingActive]])$(id).setAttribute('aria-pressed',String(active));
  document.body.classList.toggle('sorting-mode',sortingActive);
  show('imgSortingControls',sortingActive);show('sortingGroups',sortingActive);if(!sortingActive){show('sortingPrefs',false);for(const id of ['imgModeImages','imgModeDuplicates','imgModeSorting'])$(id).disabled=false;}else updateSortingControls();
}
async function switchLibraryMode(mode){
  if(imageDeletionBusy||duplicateBusy||sortingBusy||$('imgGrid').classList.contains('searching'))return toast('Finish the current operation first.');
  if(mode==='sorting'){
    if(sortingActive)return;
    if($('imgDupMode').checked){$('imgDupMode').checked=false;await leaveDuplicateMode();}
    sortingActive=true;sortingGroup='all';sortingUndoStack=[];sortingPendingCache=null;$('sortingView').value='pending';syncLibraryModes();await loadSorting();return;
  }
  if(sortingActive){sortingActive=false;sortingSnapshot=[];sortingUndoStack=[];sortingPendingCache=null;syncLibraryModes();S.imageSearchSpec=null;S.imageOffset=0;await loadBrowsePage();}
  const checked=mode==='duplicates';if($('imgDupMode').checked!==checked){$('imgDupMode').checked=checked;$('imgDupMode').onchange();}syncLibraryModes();
}
for(const [id,mode] of [['imgModeImages','images'],['imgModeDuplicates','duplicates'],['imgModeSorting','sorting']])$(id).onclick=()=>switchLibraryMode(mode).catch(fail);
function sortingProfile(){return {framing:$('sortingFraming').value,clothing:$('sortingClothing').value,face:$('sortingFace').value,learning:$('sortingLearning').checked,person_detection:$('sortingPersonUse').checked,resolution:$('sortingResolution').value};}
try{const p=JSON.parse(localStorage.getItem('imgtidy.sortingProfile')||'null');if(p){for(const [id,key] of [['sortingFraming','framing'],['sortingClothing','clothing'],['sortingFace','face'],['sortingResolution','resolution']])if([...$(id).options].some(o=>o.value===p[key]))$(id).value=p[key];$('sortingLearning').checked=p.learning!==false;$('sortingPersonUse').checked=p.person_detection!==false;}}catch{}
for(const id of ['sortingFraming','sortingClothing','sortingFace','sortingLearning','sortingPersonUse','sortingResolution'])$(id).onchange=()=>{try{localStorage.setItem('imgtidy.sortingProfile',JSON.stringify(sortingProfile()));}catch{}toast('Preferences saved. Refresh ranking to apply.');};
$('sortingPrefsBtn').onclick=()=>show('sortingPrefs',$('sortingPrefs').classList.contains('hidden'));
try{const limit=localStorage.getItem('imgtidy.sortingLimit');if([...$('sortingLimit').options].some(o=>o.value===limit))$('sortingLimit').value=limit;}catch{}
const sortingGroupKeys=['Low','Mid','High'];
// Backend adaptive bands are frozen until refresh. Missing labels are uncertain.
function assignSortingGroups(items){
  return items.map(item=>({...item,sorting_group:sortingGroupKeys.includes(item.sorting_group)?item.sorting_group:'Mid'}));
}
function updateSortingGroups(){
  const cached=sortingPendingCache?.scope===sortingScopeKey()?sortingPendingCache:null;
  const counts={Low:0,Mid:0,High:0};
  if(cached)for(const it of cached.items)if(it.sorting_group in counts)counts[it.sorting_group]++;
  for(const key of sortingGroupKeys){
    $('sortingCount'+key).textContent=cached?fmtNum(counts[key]):'—';
    $('sortingGroup'+key).setAttribute('aria-pressed',String($('sortingView').value==='pending'&&sortingGroup===key));
  }
}
function showSortingSnapshot(){
  if(sortingLoadedView==='pending'&&sortingPendingCache?.scope===sortingScopeKey())sortingPendingCache.items=sortingSnapshot;
  updateSortingGroups();
  const pending=$('sortingView').value==='pending';
  const filtered=pending&&sortingGroup!=='all'?sortingSnapshot.filter(it=>it.sorting_group===sortingGroup):sortingSnapshot;
  let limit=$('sortingLimit').value;
  let n=!pending||limit==='all'?filtered.length:limit.endsWith('%')?Math.ceil(filtered.length*parseInt(limit)/100):Number(limit);
  S.imageResultsAll=filtered.slice(0,n);S.imageTotal=S.imageResultsAll.length;
  const visibleIds=new Set(S.imageResultsAll.map(it=>it.id));S.imageSelected=new Set([...S.imageSelected].filter(id=>visibleIds.has(id)));
  $('sortingStats').textContent=`${fmtNum(sortingStats.keep||0)} kept · ${fmtNum(sortingStats.reject||0)} rejected (learned examples, all folders)`;
  $('imgBannerText').textContent=$('sortingView').value==='pending'?`${({all:"All pending",Low:"Likely unsuitable",Mid:"Needs review",High:"Likely suitable"})[sortingGroup]} · ${fmtNum(filtered.length)} ranked (adaptive groups) · ${fmtNum(sortingUnranked)} not ranked (index needed)`:`${$('sortingView').value==='reject'?'Rejected':'Kept'} images in selected folders`;
  show('imgBanner',true);renderImageResults();
}
async function loadSorting(useCached=false){
  if(!sortingActive||sortingBusy||imageDeletionBusy)return;
  const scope=sortingScopeKey(),view=$('sortingView').value;
  if(sortingPendingCache?.scope!==scope)sortingPendingCache=null;
  if(view==='pending'&&useCached&&sortingPendingCache){
    ++S.imageSearchSeq;sortingLoadedView=view;sortingUndoStack=[];sortingSnapshot=sortingPendingCache.items;sortingUnranked=sortingPendingCache.unranked;S.imageSearchSpec={mode:'sorting'};S.imageSelected.clear();S.imageOffset=0;
    // Clear the old queue's tiles even if ids overlap after a reclassification.
    gridRenderedSorting=false;showSortingSnapshot();$('imgGrid').classList.remove('searching');updateSortingControls();return;
  }
  if(view==='pending')sortingPendingCache=null;
  updateSortingGroups();
  sortingLoadedView=view;
  const seq=++S.imageSearchSeq;sortingSnapshot=[];sortingUndoStack=[];S.imageSearchSpec={mode:'sorting'};S.imageResultsAll=[];S.imageSelected.clear();S.imageOffset=0;
  $('imgGrid').classList.add('searching');renderImageResults();$('imgResultCount').textContent='Ranking images…';updateSortingControls();
  try{
    const folder_ids=S.imageFolderIds;
    const model=$('imgModelSel').value, model_keys=model==='both'?Object.keys(S.state.models||{}).filter(k=>S.state.models[k].enabled):[model||S.state.default_model];
    const result=await imageApi(view==='pending'?'/api/images/sorting/rank':'/api/images/sorting/review',{folder_ids,model_keys,profile:sortingProfile(),decision:view});
    if(seq!==S.imageSearchSeq||!sortingActive)return;
    sortingSnapshot=view==='pending'?assignSortingGroups(result.items):result.items;sortingStats=result.stats;sortingUnranked=result.unranked||0;if(view==='pending')sortingPendingCache={scope,items:sortingSnapshot,original:sortingSnapshot.slice(),unranked:sortingUnranked};showSortingSnapshot();
  }catch(e){if(seq===S.imageSearchSeq){showSortingSnapshot();fail(e);}}
  finally{if(seq===S.imageSearchSeq){$('imgGrid').classList.remove('searching');updateDuplicateActions();updateSortingControls();}}
}
function updateSortingControls(){if(!sortingActive)return;const busy=sortingBusy||imageDeletionBusy||$('imgGrid').classList.contains('searching'),view=$('sortingView').value,selected=S.imageSelected.size>0;for(const id of ['sortingView','sortingRank','sortingLimit','sortingReset','sortingExport','sortingImport','imgModeImages','imgModeDuplicates','imgModeSorting'])$(id).disabled=busy; $('sortingKeep').disabled=busy||!selected||view==='keep';$('sortingReject').disabled=busy||!selected||view==='reject';$('sortingRecycle').disabled=busy||!selected||view!=='reject';for(const key of sortingGroupKeys)$('sortingGroup'+key).disabled=busy;}
function updatePendingCache(hashes,decision){
  if(sortingLoadedView==='pending'||!sortingPendingCache||sortingPendingCache.scope!==sortingScopeKey())return;
  sortingPendingCache.items=sortingPendingCache.items.filter(it=>!hashes.has(it.sha256));
  if(decision==='pending'){
    const restored=sortingPendingCache.original.filter(it=>hashes.has(it.sha256));
    const ids=new Set(sortingPendingCache.items.map(it=>it.id));sortingPendingCache.items.push(...restored.filter(it=>!ids.has(it.id)));
    sortingPendingCache.items.sort((a,b)=>a.sorting_score-b.sorting_score||a.id-b.id);
    if(new Set(restored.map(it=>it.sha256)).size<hashes.size)toast('Returned to pending. Refresh ranking to include newly pending images.');
  }
}
function sortingAvailable(){return sortingActive&&!sortingBusy&&!imageDeletionBusy&&!duplicateBusy&&!$('imgGrid').classList.contains('searching');}
async function sortingDecide(ids,decision){
  if(!sortingAvailable()||!ids.length||decision===$('sortingView').value)return;
  const selectedIds=new Set(ids);const chosen=sortingSnapshot.filter(x=>selectedIds.has(x.id));if(!chosen.length)return;
  const index=Math.max(0,S.imageResultsAll.findIndex(x=>x.id===chosen[0].id));
  sortingBusy=true;duplicateBusy=true;updateSortingControls();let done=[];
  try{
    for(let i=0;i<chosen.length;i+=500){
      const batch=chosen.slice(i,i+500),result=await imageApi('/api/images/sorting/decide',{entries:batch.map(({id,sha256})=>({id,sha256})),decision});
      sortingStats=result.stats;
      const hashes=new Set(batch.map(x=>x.sha256));
      const affected=[],remaining=[];for(let position=0;position<sortingSnapshot.length;position++){const item=sortingSnapshot[position];if(hashes.has(item.sha256))affected.push({item,position});else remaining.push(item);}
      done.push({batch,previous:result.previous,affected});sortingSnapshot=remaining;updatePendingCache(hashes,decision);
    }
  }catch(e){fail(e);}finally{
    if(done.length)sortingUndoStack.push(done);S.imageSelected.clear();showSortingSnapshot();sortingBusy=false;duplicateBusy=false;updateDuplicateActions();updateSortingControls();
    const nextIndex=Math.min(index,S.imageResultsAll.length-1),next=S.imageResultsAll[nextIndex];if(next){S.imageSelected.add(next.id);S.imageAnchor=next.id;if(nextIndex<S.imageOffset||nextIndex>=S.imageOffset+imagePageSize())changeImagePage(Math.floor(nextIndex/imagePageSize())*imagePageSize());updateImageSelection();document.querySelector(`[data-image-id="${next.id}"]`)?.focus({preventScroll:true});}
  }
  return done.length>0;
}
async function undoSorting(){
  if(!sortingAvailable()||!sortingUndoStack.length)return;
  sortingBusy=true;duplicateBusy=true;updateSortingControls();const record=sortingUndoStack.pop();
  try{for(const entry of [...record].reverse()){
    const groups=new Map();for(const item of entry.batch){const d=entry.previous[item.sha256];if(!groups.has(d))groups.set(d,[]);groups.get(d).push({id:item.id,sha256:item.sha256});}
    for(const [decision,entries] of groups){const res=await imageApi('/api/images/sorting/decide',{decision,entries});sortingStats=res.stats;updatePendingCache(new Set(entries.map(it=>it.sha256)),decision);}
    for(const {item,position} of entry.affected)if(!sortingSnapshot.some(x=>x.id===item.id))sortingSnapshot.splice(position,0,item);
  }S.imageSelected.clear();showSortingSnapshot();}catch(e){fail(e);toast('Undo may be incomplete. Refresh ranking to reconcile saved decisions.','error');}finally{sortingBusy=false;duplicateBusy=false;updateDuplicateActions();updateSortingControls();}
}
async function recycleSorting(){
  if(!sortingAvailable()||$('sortingView').value!=='reject')return toast('Open the Rejected queue and select images to recycle.');
  const chosen=sortingSnapshot.filter(x=>S.imageSelected.has(x.id));if(!chosen.length)return;
  sortingBusy=true;duplicateBusy=true;imageDeletionBusy=true;updateSortingControls();let moved=[];
  try{if(!await confirmBox('Recycle rejected images?',`Move ${chosen.length} selected rejected image(s) to the Windows Recycle Bin? Learned examples will be retained.`, 'Move to Recycle Bin',true))return;
    for(let i=0;i<chosen.length;i+=500){const batch=chosen.slice(i,i+500);const result=await imageApi('/api/images/delete',{ids:batch.map(x=>x.id),sorting_rejected:true,expected_hashes:Object.fromEntries(batch.map(x=>[x.id,x.sha256]))});moved.push(...result.moved_to_recycle_bin);}
    toast(`${fmtNum(moved.length)} recycled; ${fmtNum(chosen.length-moved.length)} not moved.`);
  }catch(e){fail(e);}finally{const removed=new Set(moved);sortingSnapshot=sortingSnapshot.filter(x=>!removed.has(x.id));S.imageSelected.clear();sortingUndoStack=[];showSortingSnapshot();sortingBusy=false;duplicateBusy=false;imageDeletionBusy=false;updateDuplicateActions();updateSortingControls();await refreshImageFolders();await refreshImageState();}
}
for(const key of sortingGroupKeys)$('sortingGroup'+key).onclick=()=>{
  if(!sortingAvailable())return;
  const pending=$('sortingView').value==='pending';
  sortingGroup=pending&&sortingGroup===key?'all':key;
  S.imageSelected.clear();S.imageOffset=0;
  if(!pending){$('sortingView').value='pending';loadSorting(true);}
  else{showSortingSnapshot();updateSortingControls();}
};
$('sortingRank').onclick=()=>{if(sortingAvailable()){$('sortingView').value='pending';loadSorting();}};$('sortingView').onchange=()=>{if(sortingActive&&!sortingBusy&&!imageDeletionBusy)loadSorting(true);};$('sortingLimit').onchange=()=>{if(sortingAvailable()){try{localStorage.setItem('imgtidy.sortingLimit',$('sortingLimit').value);}catch{}S.imageOffset=0;showSortingSnapshot();}};
$('sortingKeep').onclick=()=>sortingDecide([...S.imageSelected],'keep');$('sortingReject').onclick=()=>sortingDecide([...S.imageSelected],'reject');$('sortingRecycle').onclick=recycleSorting;
$('sortingExport').onclick=async()=>{if(!sortingAvailable())return;sortingBusy=true;duplicateBusy=true;updateSortingControls();try{const paths=await window.imgtidy.pickFolder({title:'Choose a folder for the learning backup',multi:false});if(paths?.length){const result=await imageApi('/api/images/sorting/export',{directory:paths[0]});toast('Learning backup saved: '+result.path,'ok',8000);}}catch(e){fail(e);}finally{sortingBusy=false;duplicateBusy=false;updateDuplicateActions();updateSortingControls();}};
$('sortingImport').onclick=()=>{if(sortingAvailable())$('sortingImportFile').click();};
$('sortingImportFile').onchange=async e=>{const file=e.target.files[0];e.target.value='';if(!file||!sortingAvailable())return;const path=window.imgtidy.pathForFile(file);if(!path)return;sortingBusy=true;duplicateBusy=true;updateSortingControls();let restored=false;try{if(await confirmBox('Restore learning backup?', 'Replace all current Sorting decisions and learned examples with this backup? Original files are unaffected. Export your current learning first if you want to keep it.','Restore backup',true)){await imageApi('/api/images/sorting/import',{path});restored=true;sortingPendingCache=null;sortingSnapshot=[];sortingUndoStack=[];sortingStats={};showSortingSnapshot();toast('Learning backup restored. Refresh ranking to apply.','ok');}}catch(e){fail(e);}finally{sortingBusy=false;duplicateBusy=false;updateDuplicateActions();updateSortingControls();}if(restored){$('sortingView').value='pending';await loadSorting();}};
$('sortingReset').onclick=async()=>{if(!sortingAvailable())return;sortingBusy=true;duplicateBusy=true;updateSortingControls();try{if(await confirmBox('Reset sorting decisions and examples?','Forget all Keep and Reject decisions and learned examples, including deleted images? No original files will be deleted.','Reset learning',true)){await imageApi('/api/images/sorting/reset',{});sortingSnapshot=[];sortingUndoStack=[];sortingPendingCache=null;sortingStats={};showSortingSnapshot();}}catch(e){fail(e);}finally{sortingBusy=false;duplicateBusy=false;updateDuplicateActions();updateSortingControls();}};
document.addEventListener('keydown',e=>{
  if(!sortingActive||!S.imageMode||!sortingAvailable()||!$('dialog').classList.contains('hidden')||e.repeat||['INPUT','TEXTAREA','SELECT','BUTTON'].includes(e.target.tagName)||e.target.closest?.('#imageCompare'))return;
  const key=e.key.toLowerCase(),ids=[...S.imageSelected];
  if(!$('imageViewer').classList.contains('hidden')){
    const id=Number($('imageViewerImg').dataset.imageId);
    if(['j','k'].includes(key)&&!e.ctrlKey&&!e.metaKey&&!e.altKey&&sortingSnapshot.some(it=>it.id===id)){
      e.preventDefault();e.stopImmediatePropagation();const decision=key==='k'?'keep':'reject';if(decision===$('sortingView').value)return;
      $('imageViewerClose').click();sortingDecide([id],decision).then(ok=>{if(ok&&sortingActive&&S.imageSelected.size===1)viewFullImage([...S.imageSelected][0]);});
    }
    return;
  }
  if((e.ctrlKey||e.metaKey)&&key==='z'){e.preventDefault();e.stopImmediatePropagation();undoSorting();return;}
  if(e.ctrlKey||e.metaKey||e.altKey)return;
  if(['j','k'].includes(key)&&ids.length){e.preventDefault();e.stopImmediatePropagation();sortingDecide(ids,key==='k'?'keep':'reject');}
  else if(key===' '&&ids.length===1){e.preventDefault();e.stopImmediatePropagation();viewFullImage(ids[0]);}
  else if(['arrowleft','arrowright'].includes(key)){e.preventDefault();e.stopImmediatePropagation();const index=S.imageResultsAll.findIndex(x=>x.id===ids[0]);const it=S.imageResultsAll[Math.max(0,Math.min(S.imageResultsAll.length-1,index+(key==='arrowright'?1:-1)))];if(it){S.imageSelected=new Set([it.id]);S.imageAnchor=it.id;changeImagePage(Math.floor(S.imageResultsAll.indexOf(it)/imagePageSize())*imagePageSize());document.querySelector(`[data-image-id="${it.id}"]`)?.focus();}}
},true);
