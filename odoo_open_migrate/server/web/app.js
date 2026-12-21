// Migrate: one step per screen (docs/plan.md 3.4). Vanilla JS, no build step: ui.js (pieces),
// screens.js (the screens), this file (the state, the actions, render and the poll).
// The URL keeps the job (#job=<id>) so a reload resumes, and the tab keeps it across a sign-in.
// Sign-in is the server's (a session cookie); the header shows who is signed in.
"use strict";

const app = document.getElementById("app");
let timer = null;
let lastScreen = null;
const STALE = new Set(["wrong_state", "fix_not_pending", "other_hop", "no_such_fix", "no_such_app"]);

// -- the URL ----------------------------------------------------------------------

function hashParams() { return new URLSearchParams(location.hash.slice(1)); }
function setJob(id) {
  if (id) sessionStorage.setItem("migrate-job", id); else sessionStorage.removeItem("migrate-job");
  history.replaceState(null, "", id ? `#job=${id}` : location.pathname);
}
function signIn() { location.href = `/auth/login?next=${encodeURIComponent(location.pathname)}`; }

// -- the job and its milestones -----------------------------------------------------

// What a screen reader hears: only the moments that matter, once.
function milestones(prev, j) {
  const hop = j.hop || (j.error && j.error.hop);
  if (!prev || prev.id !== j.id) { if (j.state === "uploaded" && ui.fresh) announce("Backup uploaded"); return; }
  if (j.state === "running" && (prev.state !== "running" || prev.step[0] !== j.step[0])) announce(`Step ${j.step[0]} of ${j.step[1]}`);
  else if (j.state === "needs_fix" && prev.state !== "needs_fix") announce(`Paused at ${hopWords(hop)}`);
  else if (j.state === "needs_fix" && j.proposal && !prev.proposal) announce("The AI proposes a fix");
  else if (j.state === "done" && prev.state !== "done") announce(`Your ${odoo(j.target)} is ready`);
}

// A new answer from the API. The same answer again does no DOM work at all.
function setJobData(j) {
  const json = JSON.stringify(j);
  if (json === ui.jobJson) return poll();
  milestones(ui.job, j);
  if (ui.job && ui.job.state !== j.state) { ui.menu = null; ui.chat = false; ui.logs = {}; }
  if (!ui.job || ui.job.id !== j.id) { ui.folds = {}; ui.rowError = {}; ui.drafts = {}; }
  ui.job = j; ui.jobJson = json;
  render();
}

function fail(err) {
  ui.busy = false;
  if (err && err.reason === "unauthorized") return signIn();
  if (err && err.reason === "no_job") { ui.job = null; ui.jobJson = null; setJob(null); ui.alert = { kind: "bad", text: "This upgrade is no longer here. Upload the backup again." }; }
  else ui.alert = { kind: "bad", text: sentence(err && err.detail) || NO_ANSWER };
  // The job moved on elsewhere (another tab, the run): show it as it is now.
  if (err && STALE.has(err.reason)) { ui.jobJson = null; setTimeout(refresh, 0); }
  render();
}

async function act(method, path, body, onError) {
  ui.busy = true; ui.alert = null; render();
  try { const j = await api(method, path, body); ui.busy = false; ui.menu = null; setJobData(j); render(); }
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
    if (autoStart && next.state === "ready" && !otherApps(next).length) next = await api("POST", `/jobs/${j.id}/start`, { target: next.target });
    ui.busy = false; ui.fresh = false; setJobData(next); render();
  } catch (err) { fail(err); }
}

async function send(j, text) {
  ui.job.chat = [...j.chat, { role: "person", text }]; ui.busy = true; ui.focusNext = "chat-input"; render();
  try { const r = await api("POST", `/jobs/${j.id}/chat`, { text }); ui.busy = false; ui.focusNext = "chat-input"; setJobData(r.job); render(); }
  catch (err) { ui.drafts.chat = text; ui.focusNext = "chat-input"; ui.job = JSON.parse(ui.jobJson); fail(err); }
}

// The download starts once the server answers with the file; until then the button is busy.
async function download(j) {
  const url = `/api/jobs/${j.id}/result`;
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

function cancelUpload() { if (ui.upload && ui.upload.xhr) ui.upload.xhr.abort(); }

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
  const out = nodes.filter(Boolean);
  if (ui.alert) out.unshift(alertBox(ui.alert.kind, ui.alert.text));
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
  const id = hashParams().get("job");
  if (!id) { ui.job = null; ui.jobJson = null; return render(); }
  if (ui.busy) return poll();
  try {
    const j = await api("GET", `/jobs/${id}`);
    if (hashParams().get("job") !== id) return;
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
window.addEventListener("hashchange", () => { ui.fresh = false; ui.chat = false; ui.menu = null; ui.jobJson = null; ui.recent = null; refresh(); });
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") refresh(); });
window.addEventListener("offline", () => { ui.alert = { kind: "bad", text: OFFLINE }; render(); });
window.addEventListener("online", () => { if (ui.alert && ui.alert.text === OFFLINE) ui.alert = null; ui.jobJson = null; refresh(); });
// A file dropped beside the drop zone is not opened by the browser.
window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("drop", (e) => e.preventDefault());
window.addEventListener("beforeunload", (e) => { if (ui.upload) { e.preventDefault(); e.returnValue = ""; } });

async function account() {
  const me = await fetch("/api/me").then((r) => (r.ok ? r.json() : null)).catch(() => null);
  if (!me || me.mode !== "oidc") return;
  const out = h("form", { class: "account", method: "post", action: "/auth/logout" },
    me.email ? h("span", { class: "who" }, me.email) : null,
    h("button", { type: "submit", class: "btn btn-ghost btn-sm" }, "Sign out"));
  document.querySelector(".top").append(out);
}

(function boot() {
  const kept = sessionStorage.getItem("migrate-job");
  if (!hashParams().get("job") && kept) setJob(kept);
  account();
  refresh();
})();
