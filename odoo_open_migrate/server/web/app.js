// Migrate: one step per screen (docs/plan.md 3.4). Vanilla JS, no build step: ui.js (pieces),
// screens.js (the screens), this file (the state, the actions, render and the poll).
// The URL keeps the job (#job=<id>) so a reload resumes, and the tab keeps it across a sign-in.
// Each screen a person moves to is a history entry, so Back goes to the screen before and,
// from a job's first screen, to the start page with Recent upgrades.
// Sign-in is the server's (a session cookie); the header shows who is signed in.
"use strict";

const app = document.getElementById("app");
let timer = null;
let lastScreen = null;
const STALE = new Set(["wrong_state", "fix_not_pending", "other_hop", "no_such_fix", "no_such_app"]);
const WRONG_ZIP = new Set(["no_manifest", "no_dump", "not_a_zip", "empty_file"]);
const MAKE_BACKUP = "In Odoo, make one with Backup, format zip (includes filestore).";

// -- the URL and the Back button ----------------------------------------------------

// The job this tab shows (null: the start page). The URL follows it once the job is here.
let wantJob = null;
// The next screen change came from the person (an action, an upload): it gets its own
// history entry. A change the poll brings (the run moved on) updates the entry it is on.
let pushNext = false;
// After Back onto an entry of the job on screen: the screen that entry was for.
let backTo = null;

function hashParams() { return new URLSearchParams(location.hash.slice(1)); }
function setJob(id) { wantJob = id || null; pushNext = true; }
function signIn() {
  if (wantJob) sessionStorage.setItem("migrate-resume", wantJob);
  location.href = `/auth/login?next=${encodeURIComponent(location.pathname)}`;
}

function syncHistory(name) {
  const id = ui.job ? ui.job.id : null;
  const st = history.state;
  const push = pushNext && st !== null;
  pushNext = false;
  if (st && st.job === id && st.screen === name) return;
  history[push ? "pushState" : "replaceState"]({ job: id, screen: name }, "", id ? `#job=${id}` : location.pathname);
}

// Back: an entry of the job on screen whose screen the job has left cannot be shown again
// (the server says where the job is), so it is passed over; the start page never is.
window.addEventListener("popstate", (e) => {
  const st = e.state || {};
  const id = st.job !== undefined ? st.job : hashParams().get("job");
  const same = ui.job && id && ui.job.id === id;
  ui.fresh = false; ui.chat = false; ui.menu = null; ui.alert = null; ui.removing = null;
  wantJob = id || null; pushNext = false;
  backTo = same && st.screen ? st.screen : null;
  if (!wantJob) { ui.job = null; ui.jobJson = null; ui.recent = null; render(); return; }
  ui.jobJson = null; refresh();
});

// -- the job and its milestones -----------------------------------------------------

// What a screen reader hears: only the moments that matter, once.
function milestones(prev, j) {
  const hop = j.hop || (j.error && j.error.hop);
  if (!prev || prev.id !== j.id) { if (j.state === "uploaded" && ui.fresh) announce("Backup uploaded"); return; }
  if (j.state === "running" && (prev.state !== "running" || prev.step[0] !== j.step[0])) announce(`Step ${j.step[0]} of ${j.step[1]}`);
  else if (j.state === "needs_fix" && prev.state !== "needs_fix") announce(`Paused at ${hopWords(hop)}`);
  else if (j.state === "needs_fix" && j.proposal && !prev.proposal) announce("The AI proposes a fix");
  else if (j.state === "done" && prev.state !== "done") announce(`Your ${odoo(j.target)} is ready`);
  else if (j.state === "needs_review" && prev.state !== "needs_review") announce(`Your ${odoo(j.target)} needs a look: ${j.problems.map((c) => c.name).join(", ")}`);
}

// A new answer from the API. The same answer again does no DOM work at all.
function setJobData(j) {
  if (backTo) {
    const was = backTo; backTo = null;
    if (screenName(j) !== was) { history.back(); return; }
  }
  const json = JSON.stringify(j);
  if (json === ui.jobJson) { pushNext = false; return poll(); }
  milestones(ui.job, j);
  if (ui.job && ui.job.state !== j.state) { ui.menu = null; ui.chat = false; ui.logs = {}; }
  if (!ui.job || ui.job.id !== j.id) { ui.mode = "test"; ui.folds = {}; ui.rowError = {}; ui.drafts = {}; }
  ui.job = j; ui.jobJson = json;
  render();
}

function fail(err) {
  ui.busy = false;
  if (err && err.reason === "unauthorized") return signIn();
  if (err && err.reason === "no_job") { ui.job = null; ui.jobJson = null; wantJob = null; ui.recent = null; ui.alert = { kind: "bad", text: "This upgrade is no longer here. Upload the backup again." }; }
  else if (err && WRONG_ZIP.has(err.reason)) ui.alert = { kind: "bad", text: "This is not a full Odoo backup.", desc: `${sentence(err.detail)} ${MAKE_BACKUP}`, reason: err.reason };
  else ui.alert = { kind: "bad", text: sentence(err && err.detail) || NO_ANSWER };
  // The job moved on elsewhere (another tab, the run): show it as it is now.
  if (err && STALE.has(err.reason)) { ui.jobJson = null; setTimeout(refresh, 0); }
  render();
}

async function act(method, path, body, onError) {
  ui.busy = true; ui.alert = null; render();
  try { const j = await api(method, path, body); ui.busy = false; ui.menu = null; pushNext = true; setJobData(j); render(); }
  catch (err) { if (onError && onError(err) !== false) { ui.busy = false; render(); } else fail(err); }
}

// A code source's refusal stays on its own row, not at the top of the page.
function actApp(module, path, body) {
  delete ui.rowError[module];
  act("POST", path, body, (err) => {
    if (err.reason === "unauthorized" || err.reason === "no_job" || err.reason === "offline") return false;
    ui.rowError[module] = sentence(err.detail) || NO_ANSWER;
  });
}

// Start says which version this tab saw; another tab may have changed it.
function startJob(j) {
  act("POST", `/jobs/${j.id}/start`, { target: j.target }, (err) => {
    if (err.reason !== "target_changed") return false;
    ui.alert = { kind: "warn", text: "The version was changed in another tab." };
    ui.busy = false; ui.jobJson = null; refresh();
  });
}

async function pickTarget(target, autoStart) {
  const j = ui.job;
  ui.busy = true; ui.alert = null; render();
  try {
    let next = await api("POST", `/jobs/${j.id}/target`, { target });
    // While the backup is checked after upload, no auto-start: Start waits for the check.
    if (autoStart && next.state === "ready" && !otherApps(next).length && !next.checking && !next.report.community) next = await api("POST", `/jobs/${j.id}/start`, { target: next.target });
    ui.busy = false; ui.fresh = false; pushNext = true; setJobData(next); render();
  } catch (err) { fail(err); }
}

async function send(j, text) {
  ui.job.chat = [...j.chat, { role: "person", text }]; ui.busy = true; ui.focusNext = "chat-input"; render();
  try { const r = await api("POST", `/jobs/${j.id}/chat`, { text }); ui.busy = false; ui.focusNext = "chat-input"; setJobData(r.job); render(); }
  catch (err) { ui.drafts.chat = text; ui.focusNext = "chat-input"; ui.job = JSON.parse(ui.jobJson); fail(err); }
}

// The download starts once the server answers with the file; until then the button is busy.
async function download(j) {
  const url = `/api/jobs/${j.id}/result?mode=${ui.mode}`;
  ui.downloading = true; ui.alert = null; render();
  const ctl = new AbortController();
  try {
    const r = await fetch(url, { signal: ctl.signal });
    if (!r.ok) throw await r.json().catch(() => ({}));
    ctl.abort();
    location.href = url;
    setTimeout(() => { ui.downloading = false; render(); }, 1500);
  } catch (err) { ui.downloading = false; fail(err); }
}

// -- 1. the upload ------------------------------------------------------------------

function upload(file) {
  const form = new FormData(); form.append("file", file);
  const xhr = new XMLHttpRequest();
  let said = 0;
  ui.upload = { name: file.name, sent: 0, total: file.size, xhr }; ui.alert = null; render();
  xhr.upload.onprogress = (e) => {
    if (!ui.upload) return;
    ui.upload.sent = e.loaded; render();
    const pct = Math.floor((100 * e.loaded) / (e.total || file.size || 1) / 25) * 25;
    if (pct > said && pct < 100) { said = pct; announce(`Upload ${pct} %`); }
  };
  xhr.onload = () => {
    let data = {};
    try { data = JSON.parse(xhr.responseText); } catch { data = { detail: "" }; }
    ui.upload = null;
    if (xhr.status === 201) { ui.fresh = true; ui.recent = null; setJob(data.id); setJobData(data); } else fail(data);
  };
  xhr.onerror = () => { ui.upload = null; fail({ detail: navigator.onLine ? NO_ANSWER : OFFLINE }); };
  xhr.onabort = () => { ui.upload = null; ui.focusNext = "choose"; render(); };
  xhr.open("POST", "/api/jobs");
  xhr.send(form);
}

function cancelUpload() {
  if (ui.upload && ui.upload.xhr) ui.upload.xhr.abort();
  else if (ui.upload && ui.upload.uppy) cancelBucket();
}

// -- 1, with a bucket: the shared drop zone (odoo-open-file-upload) ---------------------
// GET /api/health says "bucket": true. The bytes go from the browser straight to the
// bucket, every request signed by our server; once the object is there, POST
// /api/jobs/from-upload makes the job from it. A chosen file is checked first (POST
// /api/uploads/check: size, disk, open jobs), so a refusal comes before a byte is sent;
// once the bytes are in the bucket the server makes the job whatever the tab does, so
// there is no Cancel while it checks the backup. One token per upload: after a file is
// done, refused or cancelled the drop zone is mounted again with a new one.

const ASSETS = "/uploads/assets/";
const STOPPED = "The upload stopped. Try again.";
let assets = null;
const bucket = { el: null, uppy: null, token: null, words: {}, at: 0, broken: false, focus: false };

function loadAssets() {
  if (assets) return assets;
  for (const css of ["vendor/uppy/uppy.min.css", "upload.css"]) document.head.append(h("link", { rel: "stylesheet", href: ASSETS + css }));
  const script = (src) => new Promise((ok, no) => document.head.append(h("script", { src: ASSETS + src, onload: ok, onerror: no })));
  assets = script("vendor/uppy/uppy.min.js").then(() => script("upload.js"));
  assets.catch(() => { assets = null; });
  return assets;
}

const tooBig = (max) => `The backup is larger than ${Math.round(max / 2 ** 30)} GiB, the most we take.`;

// The drop zone's element. The same element on every render, so Uppy keeps its state;
// mounted once the scripts and a token are here. A token older than an hour is replaced.
function bucketZone() {
  if (bucket.broken) {
    return h("div", { class: "zone" },
      btn("choose", "Try again", () => { bucket.broken = false; ui.alert = null; ui.focusNext = "choose"; render(); }));
  }
  if (bucket.el && Date.now() - bucket.at < 3600e3) return bucket.el;
  dropBucket();
  const el = h("div", { class: "zone zone-s3", "onfile-upload:done": bucketDone, "onfile-upload:error": bucketError,
    "onfile-upload:waiting": bucketWaiting });
  bucket.el = el; bucket.at = Date.now();
  Promise.all([loadAssets(), api("POST", "/uploads")]).then(([, t]) => {
    if (bucket.el !== el) return;
    bucket.token = t.token;
    bucket.words = { too_large: tooBig(t.max_bytes), over_budget: tooBig(t.max_bytes) };
    bucket.uppy = FileUpload.mount(el, {
      endpoint: t.endpoint, maxFileSize: t.max_bytes, mode: "dragdrop", maxNumberOfFiles: 1, allowedFileTypes: [".zip"],
      messages: bucket.words, uppy: { autoProceed: false },
      locale: { strings: { dropHereOr: "Drop your Odoo backup here%{browse}", browse: "Choose backup" } },
    });
    const zone = el.querySelector(".uppy-DragDrop-container");
    if (zone) zone.dataset.focus = "choose";
    if (bucket.focus && zone) zone.focus();
    bucket.focus = false;
    watchUppy(bucket.uppy, t.max_bytes);
  }).catch((err) => {
    if (bucket.el !== el) return;
    bucket.el = null; bucket.broken = true;
    fail(err && err.reason ? err : { detail: NO_ANSWER });
  });
  return el;
}

function watchUppy(uppy, max) {
  let said = 0;
  // The upload starts once the server says the file can become a job.
  uppy.on("file-added", (file) => {
    ui.upload = { name: file.name, sent: 0, total: file.size, uppy }; ui.alert = null; render();
    const mine = () => ui.upload && ui.upload.uppy === uppy;
    api("POST", "/uploads/check", { size: file.size }).then(
      () => { if (mine()) uppy.upload().catch(() => {}); },
      (err) => { if (!mine()) return; ui.upload = null; dropBucket(); fail(err); });
  });
  uppy.on("upload-progress", (file, p) => {
    if (!ui.upload || ui.upload.uppy !== uppy) return;
    ui.upload.sent = p.bytesUploaded || 0; render();
    const pct = Math.floor((100 * ui.upload.sent) / (p.bytesTotal || file.size || 1) / 25) * 25;
    if (pct > said && pct < 100) { said = pct; announce(`Upload ${pct} %`); }
  });
  // Refused in the browser, before anything is sent: too big, or not a zip.
  uppy.on("restriction-failed", (file) => {
    ui.upload = null;
    if (file && file.size > max) fail({ reason: "too_big", detail: tooBig(max) });
    else fail({ reason: "not_a_zip", detail: "The file is not a zip." });
  });
}

// Forget the drop zone; the next render mounts a new one with a new token.
function dropBucket() {
  const uppy = bucket.uppy;
  bucket.el = null; bucket.uppy = null; bucket.token = null;
  if (uppy) { try { uppy.destroy(); } catch { /* already gone */ } }
}

function cancelBucket() {
  if (ui.upload && ui.upload.checking) return;
  if (bucket.uppy) bucket.uppy.cancelAll();
  ui.upload = null; bucket.focus = true; dropBucket(); render();
}

// On the zone itself: while the progress row is on screen the zone is out of the page,
// so its events do not reach document.
async function bucketDone(e) {
  const { key, name } = e.detail || {};
  const token = bucket.token;
  if (ui.upload) { ui.upload.checking = true; ui.upload.sent = ui.upload.total; render(); announce(CHECKING); }
  let data = {}, status = 0;
  try {
    const r = await fetch("/api/jobs/from-upload", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token, key, name }),
    });
    status = r.status;
    data = await r.json().catch(() => ({ detail: "" }));
  } catch {
    data = { detail: navigator.onLine ? NO_ANSWER : OFFLINE };
  }
  ui.upload = null; dropBucket();
  if (status === 201) { ui.fresh = true; ui.recent = null; setJob(data.id); setJobData(data); } else fail(data);
}

// The line is down and the upload goes on by itself (odoo-open-file-upload 0.1.3).
function bucketWaiting(e) {
  if (!ui.upload || ui.upload.checking) return;
  ui.upload.waiting = Boolean(e.detail && e.detail.waiting); render();
  if (ui.upload.waiting) announce(WAITING);
}

function bucketError(e) {
  const { reason, message } = e.detail || {};
  if (!ui.upload) return;
  const words = bucket.words[reason] || message || STOPPED;
  ui.upload = null; dropBucket();
  fail({ reason, detail: navigator.onLine ? words : OFFLINE });
}

// -- render and the poll --------------------------------------------------------------

function restoreFocus(id, sel) {
  const el = id && app.querySelector(`[data-focus="${CSS.escape(id)}"]`);
  if (!el) return false;
  el.focus({ preventScroll: true });
  if (sel && el.setSelectionRange) { try { el.setSelectionRange(...sel); } catch { /* not a text input */ } }
  return true;
}

function render() {
  const active = document.activeElement;
  const keep = active && app.contains(active) && active.dataset ? active.dataset.focus : null;
  const sel = active && active.tagName === "INPUT" ? [active.selectionStart, active.selectionEnd] : null;
  shownAlerts = new Set();
  const [name, nodes] = screen(ui.job);
  syncHistory(name);
  const out = nodes.filter(Boolean);
  if (ui.alert) out.unshift(alertBox(ui.alert.kind, ui.alert.text, ui.alert.desc, ui.alert.reason));
  app.replaceChildren(...out);
  seenAlerts = shownAlerts;
  const h1 = app.querySelector("h1");
  if (h1) h1.dataset.focus = "h1";
  document.title = h1 ? `${h1.textContent} - Migrate` : "Migrate";
  const key = `${ui.job ? ui.job.id : ""}:${name}:${ui.upload ? "up" : ""}`;
  const moved = lastScreen !== null && key !== lastScreen;
  lastScreen = key;
  if (!ui.dialog) {
    if (ui.menu && ui.menuFocus) {
      ui.menuFocus = false;
      const first = app.querySelector('.menu [role="menuitem"]:not([aria-disabled="true"])') || app.querySelector('.menu [role="menuitem"]');
      if (first) first.focus();
    } else if (ui.focusNext && restoreFocus(ui.focusNext)) ui.focusNext = null;
    else if (moved && h1) h1.focus({ preventScroll: true });
    else restoreFocus(keep, sel);
    ui.focusNext = null;
  }
  poll();
}

async function refresh() {
  const id = wantJob;
  if (!id) { ui.job = null; ui.jobJson = null; return render(); }
  if (ui.busy) return poll();
  try {
    const j = await api("GET", `/jobs/${id}`);
    if (wantJob !== id) return;
    if (ui.alert && ui.alert.text === OFFLINE) ui.alert = null;
    setJobData(j);
  } catch (err) { fail(err); }
}

// Every 2 s while the tab is visible, on every screen with a job: another tab, the run
// or the AI may have moved it on. An unchanged answer costs no DOM work.
function poll() {
  clearTimeout(timer);
  if (ui.job && document.visibilityState === "visible") timer = setTimeout(refresh, 2000);
}

// -- the page ----------------------------------------------------------------------

document.addEventListener("click", (e) => { if (ui.menu && !e.target.closest(".menu")) { ui.menu = null; render(); } });
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && ui.menu) closeMenu(`menu:${ui.menu}`); });
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") refresh(); });
window.addEventListener("offline", () => { ui.alert = { kind: "bad", text: OFFLINE }; render(); });
window.addEventListener("online", () => { if (ui.alert && ui.alert.text === OFFLINE) ui.alert = null; ui.jobJson = null; refresh(); });
// A file dropped beside the drop zone is not opened by the browser.
window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("drop", (e) => e.preventDefault());
window.addEventListener("beforeunload", (e) => { if (ui.upload) { e.preventDefault(); e.returnValue = ""; } });

async function account() {
  const me = await fetch("/api/me").then((r) => (r.ok ? r.json() : null)).catch(() => null);
  if (!me || me.mode === "local") return;
  const out = h("form", { class: "account", method: "post", action: "/auth/logout" },
    me.email ? h("span", { class: "who" }, me.email) : null,
    h("button", { type: "submit", class: "btn btn-ghost btn-sm" }, "Sign out"));
  document.querySelector(".top").append(out);
}

// The logo is the start page, without the job (Recent upgrades has it).
document.querySelector(".top .home").addEventListener("click", (e) => {
  if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
  e.preventDefault();
  if (!ui.upload) newBackup();
});

(function boot() {
  // Back from the job a link or a reload opened goes to the start page, not off the tool.
  const kept = sessionStorage.getItem("migrate-resume");
  sessionStorage.removeItem("migrate-resume");
  wantJob = hashParams().get("job") || kept || null;
  if (wantJob && !(history.state && history.state.job === wantJob)) {
    history.replaceState({ job: null, screen: "start" }, "", location.pathname);
    pushNext = true;
  }
  fetch("/api/health").then((r) => r.json()).then((d) => {
    sourceLine(d.source_url);
    ui.support = d.support_url || null; ui.bucket = d.bucket === true;
    if (ui.job || ui.bucket) render();
  }).catch(() => {});
  account();
  refresh();
})();
