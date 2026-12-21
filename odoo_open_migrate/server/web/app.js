// Migrate: one step per screen (docs/plan.md 3.4). Vanilla JS, no build step.
// The URL keeps the job (#job=<id>) so a reload resumes; #token=<t> is kept for the session.
"use strict";

const app = document.getElementById("app");
const ui = { job: null, menu: null, github: null, chat: false, busy: false, alert: null, upload: null };
let timer = null;

// -- helpers -------------------------------------------------------------------

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid);
  return el;
}

const SVG = {
  up: '<path d="M12 16V4m0 0l-5 5m5-5l5 5"/><path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/>',
  file: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/>',
  caret: '<path d="M6 9l6 6 6-6"/>',
  check: '<path d="M5 13l4 4L19 7"/>',
  pause: '<path d="M9 5v14M15 5v14"/>',
  cross: '<path d="M6 6l12 12M18 6L6 18"/>',
};

function icon(name, size = 16, color = "currentColor", width = 2) {
  const span = document.createElement("span");
  span.style.display = "inline-flex";
  span.innerHTML = `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="${color}" stroke-width="${width}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${SVG[name]}</svg>`;
  return span.firstChild;
}

const odoo = (v) => `Odoo ${String(v).split(".")[0]}`;
const hopWords = (hop) => { const [a, b] = hop.split(" to "); return `${odoo(a)} to ${b.split(".")[0]}`; };
const edition = (e) => (e === "enterprise" ? "Enterprise" : "Community");
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const sentence = (s) => { s = String(s || "").trim(); if (!s) return s; s = s[0].toUpperCase() + s.slice(1); return /[.!?]$/.test(s) ? s : s + "."; };

function size(bytes) {
  const units = [["GB", 1e9], ["MB", 1e6], ["KB", 1e3]];
  const [unit, div] = units.find(([, d]) => bytes >= d) || ["KB", 1e3];
  return [(b) => (b / div).toFixed(b / div < 10 ? 1 : 0), unit];
}

// -- the URL and the API ----------------------------------------------------------

function hashParams() { return new URLSearchParams(location.hash.slice(1)); }
function token() { return sessionStorage.getItem("migrate-token") || ""; }
function setJob(id) { history.replaceState(null, "", id ? `#job=${id}` : location.pathname); }

function headers(extra) {
  const t = token();
  return Object.assign(t ? { Authorization: `Bearer ${t}` } : {}, extra || {});
}

async function api(method, path, body) {
  const opts = { method, headers: headers() };
  if (body instanceof FormData) opts.body = body;
  else if (body !== undefined) { opts.body = JSON.stringify(body); opts.headers["Content-Type"] = "application/json"; }
  const r = await fetch(`/api${path}`, opts);
  const data = await r.json().catch(() => ({ reason: "bad_answer", detail: "The worker gave an answer we cannot read. Try again in a minute." }));
  if (!r.ok) throw data;
  return data;
}

function fail(err) {
  if (err && err.reason === "unauthorized") ui.alert = { kind: "bad", text: "Open this page with the worker's access token." };
  else if (err && err.reason === "no_job") { ui.job = null; setJob(null); ui.alert = { kind: "bad", text: "This upgrade is no longer here. Upload the backup again." }; }
  else ui.alert = { kind: "bad", text: sentence(err && err.detail) || "Our server did not answer. Try again in a minute." };
  ui.busy = false;
  render();
}

async function act(method, path, body) {
  ui.busy = true; ui.alert = null; render();
  try { ui.job = await api(method, path, body); ui.busy = false; ui.menu = null; render(); }
  catch (err) { fail(err); }
}

async function refresh() {
  const id = hashParams().get("job");
  if (!id) { ui.job = null; return render(); }
  try { ui.job = await api("GET", `/jobs/${id}`); render(true); } catch (err) { fail(err); }
}

function poll() {
  clearTimeout(timer);
  const j = ui.job;
  const thinking = j && j.state === "needs_fix" && j.report.agent && j.report.agent.busy;
  if (j && (j.state === "running" || thinking)) timer = setTimeout(refresh, 2000);
}

// -- shared pieces -------------------------------------------------------------------

function alertBox(kind, text, sub) {
  const color = { ok: "#45a557", warn: "#e8a317", bad: "#e5484d" }[kind];
  const name = { ok: "check", warn: "pause", bad: "cross" }[kind];
  return h("div", { class: "alert", role: kind === "bad" ? "alert" : "status" },
    icon(name, 16, color, 2.4), h("div", { class: "text" }, h("span", {}, text), sub ? h("span", { class: "sub" }, sub) : null));
}

function menuButton(id, label, items, { primary = true, onMain, small = false, right = false } = {}) {
  const open = ui.menu === id;
  const cls = `btn ${primary ? "btn-primary" : "btn-outline"}${small ? " btn-sm" : ""}`;
  const toggle = (e) => { e.stopPropagation(); ui.menu = open ? null : id; render(); };
  const list = open ? h("ul", { class: `menu${right ? " right" : ""}`, role: "menu" }, items.map((it) =>
    it === "-" ? h("li", { role: "separator" }, h("hr")) :
    h("li", {}, h("button", { type: "button", role: "menuitem", disabled: it.disabled, onclick: (e) => { e.stopPropagation(); ui.menu = null; it.run(); } },
      h("span", {}, it.label), it.why ? h("span", { class: "why" }, it.why) : null)))) : null;
  if (!onMain) {
    return h("div", { class: "drop" }, h("button", { type: "button", class: cls, "aria-haspopup": "menu", "aria-expanded": String(open), onclick: toggle, disabled: ui.busy },
      label, icon("caret")), list);
  }
  return h("div", { class: "split" },
    h("button", { type: "button", class: cls, onclick: onMain, disabled: ui.busy }, label),
    h("button", { type: "button", class: `${cls} caret`, "aria-label": "More options", "aria-haspopup": "menu", "aria-expanded": String(open), onclick: toggle, disabled: ui.busy }, icon("caret")),
    list);
}

function fileRow(name, sub) {
  return h("div", { class: "card file" }, icon("file", 20, "rgba(0,29,33,0.6)", 1.6),
    h("div", { class: "name" }, h("p", {}, name), sub ? h("p", {}, sub) : null));
}

function fold(title, ...body) {
  return h("details", { class: "fold" }, h("summary", {}, title, icon("caret")), ...body);
}

function badge(dot, text) { return h("span", { class: "badge" }, h("span", { class: `dot ${dot}`, "aria-hidden": "true" }), text); }

function appBadge(app, target) {
  if (app.state === "found") return badge("ok", `${target} found`);
  if (app.state === "left_out") return badge("", "Left out");
  return null;
}

function pickFile(accept, then) {
  const input = h("input", { type: "file", accept, hidden: true, onchange: () => input.files[0] && then(input.files[0]) });
  document.body.append(input); input.click(); setTimeout(() => input.remove(), 60000);
}

// -- 1. drop the backup ---------------------------------------------------------------

function upload(file) {
  const form = new FormData(); form.append("file", file);
  const xhr = new XMLHttpRequest();
  ui.upload = { name: file.name, sent: 0, total: file.size }; ui.alert = null; render();
  xhr.upload.onprogress = (e) => { ui.upload.sent = e.loaded; render(); };
  xhr.onload = () => {
    let data = {};
    try { data = JSON.parse(xhr.responseText); } catch { data = { detail: "" }; }
    ui.upload = null;
    if (xhr.status === 201) { ui.job = data; ui.fresh = true; setJob(data.id); render(); } else fail(data);
  };
  xhr.onerror = () => { ui.upload = null; fail({}); };
  xhr.open("POST", "/api/jobs");
  for (const [k, v] of Object.entries(headers())) xhr.setRequestHeader(k, v);
  xhr.send(form);
}

function screenUpload() {
  if (ui.upload) {
    const { name, sent, total } = ui.upload;
    const [fmt, unit] = size(total);
    return [h("h1", {}, "Upgrade your Odoo"),
      h("div", { class: "card progress", role: "status", "aria-label": `Uploading ${name}` },
        h("div", { class: "file" }, icon("file", 20, "rgba(0,29,33,0.6)", 1.6), h("span", { class: "name" }, h("b", { style: "font-weight:500" }, name)),
          h("span", { class: "muted" }, `${fmt(sent)} of ${fmt(total)} ${unit}`)),
        h("div", { class: "bar" }, h("div", { style: `width:${total ? Math.round((100 * sent) / total) : 0}%` })))];
  }
  const zone = h("div", { class: "zone" },
    icon("up", 28, "rgba(0,29,33,0.6)", 1.6),
    h("p", { class: "muted" }, "Drop your Odoo backup here"),
    menuButton("upload", "Choose backup", [
      { label: "Choose a file", run: () => pickFile(".zip", upload) },
      { label: "Upload with the uploader", why: "Coming soon", disabled: true },
    ], { onMain: () => pickFile(".zip", upload) }));
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("over"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", (e) => { e.preventDefault(); zone.classList.remove("over"); if (e.dataTransfer.files[0]) upload(e.dataTransfer.files[0]); });
  return [h("h1", {}, "Upgrade your Odoo"), zone];
}

// -- 2. uploaded: pick the version ------------------------------------------------------

async function pickTarget(target) {
  const j = ui.job;
  ui.busy = true; ui.alert = null; render();
  try {
    ui.job = await api("POST", `/jobs/${j.id}/target`, { target });
    if (ui.job.state === "ready" && !otherApps(ui.job).length) ui.job = await api("POST", `/jobs/${j.id}/start`);
    ui.busy = false; render();
  } catch (err) { fail(err); }
}

function screenUploaded(j) {
  const [first, ...rest] = j.targets;
  const other = j.edition === "enterprise" ? "Community" : "Enterprise";
  return [
    ui.fresh ? alertBox("ok", "Backup uploaded") : null,
    h("h1", {}, "Upgrade your Odoo"),
    h("div", { class: "stack" },
      fileRow(j.filename, `${odoo(j.source)} ${edition(j.edition)}, ${plural(j.modules, "module", "modules")}`),
      h("div", {}, menuButton("target", `Upgrade to ${odoo(first)}`, [
        ...rest.map((t) => ({ label: `Upgrade to ${odoo(t)}`, run: () => pickTarget(t) })),
        ...(rest.length ? ["-"] : []),
        { label: `Switch to ${other}`, why: "Not yet", disabled: true },
      ], { onMain: () => pickTarget(first) }))),
  ];
}

// -- 3. new code, only when needed ---------------------------------------------------

const otherApps = (j) => j.apps.filter((a) => a.kind !== "oca");

function appRow(j, app) {
  const path = `/jobs/${j.id}/apps/${encodeURIComponent(app.module)}`;
  const kids = [h("span", { class: "what" }, h("b", {}, app.module), app.detail ? h("span", {}, sentence(app.detail)) : null)];
  if (app.state === "needs_code") {
    kids.push(menuButton(`app-${app.module}`, "Add code", [
      { label: "Upload zip", run: () => pickFile(".zip", (f) => { const form = new FormData(); form.append("file", f); act("POST", path, form); }) },
      { label: "Link GitHub repository", run: () => { ui.github = app.module; render(); } },
      { label: "Leave out this app", run: () => act("POST", path, { leave_out: true }) },
    ], { primary: false, small: true, right: true }));
  } else kids.push(appBadge(app, j.target));
  if (ui.github === app.module && app.state === "needs_code") {
    const input = h("input", { type: "url", placeholder: "https://github.com/owner/repo@19.0", "aria-label": `GitHub repository for ${app.module}` });
    const link = () => { if (input.value.trim()) { ui.github = null; act("POST", path, { github: input.value.trim() }); } };
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") link(); if (e.key === "Escape") { ui.github = null; render(); } });
    kids.push(h("div", { class: "inline" }, input,
      h("button", { type: "button", class: "btn btn-outline", onclick: link }, "Link"),
      h("button", { type: "button", class: "btn btn-ghost", onclick: () => { ui.github = null; render(); } }, "Cancel")));
    setTimeout(() => input.focus(), 0);
  }
  return h("li", {}, kids);
}

function screenApps(j) {
  const apps = otherApps(j);
  return [
    h("h1", {}, `${plural(apps.length, "app needs", "apps need")} new code`),
    h("ul", { class: "rows" }, apps.map((a) => appRow(j, a))),
    h("div", {}, h("button", { type: "button", class: "btn btn-primary", disabled: j.state !== "ready" || ui.busy, onclick: () => act("POST", `/jobs/${j.id}/start`) }, "Start upgrade")),
  ];
}

// -- 4. upgrading ------------------------------------------------------------------

function careFold(j) {
  const apps = otherApps(j);
  const gaps = j.report.not_analysed || [];
  const n = apps.length + gaps.length;
  if (!n) return null;
  return fold(`${n} of ${plural(j.modules, "module needs", "modules need")} care`,
    h("ul", { class: "rows" },
      apps.map((a) => h("li", {}, h("span", { class: "what" }, h("b", {}, a.module), h("span", {}, a.state === "left_out" ? "Left out of the upgrade" : a.source === "zip" ? "New code from a zip" : "New code from GitHub")), appBadge(a, j.target))),
      gaps.map((g) => h("li", {}, h("span", { class: "what" }, h("b", {}, g.module), h("span", {}, `Odoo, no upgrade script for ${hopWords(g.hop)}`)), badge("", "Not analysed")))));
}

function screenRunning(j) {
  const [step, of] = j.step;
  const pct = Math.round((100 * (j.done_hops.length + 0.5)) / Math.max(1, of));
  return [
    h("h1", {}, `Upgrading to ${odoo(j.target)}`),
    h("div", { class: "progress", role: "status", "aria-label": `Step ${step} of ${of}` },
      h("div", { class: "head" }, h("span", {}, j.hop ? hopWords(j.hop) : "Checking the result"), h("span", { class: "muted" }, `Step ${step} of ${of}`)),
      h("div", { class: "bar" }, h("div", { style: `width:${pct}%` }))),
    h("p", { class: "muted" }, "You can close this page."),
    careFold(j),
  ];
}

// -- 5. a question, only when needed -----------------------------------------------

async function send(j, text) {
  ui.job.chat = [...j.chat, { role: "person", text }]; ui.busy = true; render();
  try { const r = await api("POST", `/jobs/${j.id}/chat`, { text }); ui.job = r.job; ui.busy = false; render(); }
  catch (err) { fail(err); }
}

function chat(j) {
  const input = h("input", { type: "text", placeholder: "Ask about this error", "aria-label": "Your question" });
  const go = () => { const t = input.value.trim(); if (t && !ui.busy) send(j, t); };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
  setTimeout(() => input.focus(), 0);
  return h("div", { class: "stack" },
    h("div", { class: "thread" }, j.chat.map((m) => h("p", { class: `msg ${m.role}` }, m.text)),
      ui.busy ? h("div", { class: "skeleton", "aria-label": "The AI is writing" }, h("div"), h("div")) : null),
    h("div", { class: "inline" }, input, h("button", { type: "button", class: "btn btn-outline", onclick: go, disabled: ui.busy }, "Send")));
}

function screenFix(j) {
  const err = j.error || {};
  const raw = err.detail || `${hopWords(j.hop)} stopped`;
  const title = raw[0].toUpperCase() + raw.slice(1);
  const out = [alertBox("warn", `Paused at ${hopWords(j.hop)}`), h("h1", { class: title.length > 48 ? "long" : "" }, title)];
  if (!j.ai) {
    out.push(fold("Show the log", h("pre", {}, err.log_tail || "")));
    return out;
  }
  const fix = j.proposal;
  const thinking = j.report.agent && j.report.agent.busy;
  const ask = h("button", { type: "button", class: `btn ${fix ? "btn-outline" : "btn-primary"}`, onclick: () => { ui.chat = true; render(); } }, "Ask the AI");
  if (thinking) out.push(h("div", { class: "skeleton", "aria-label": "The AI is looking" }, h("div"), h("div")));
  else if (fix) {
    out.push(h("div", { class: "proposal" }, h("p", {}, fix.why), fold("Show the fix", h("pre", {}, fix.body))));
    out.push(h("div", { class: "row-actions" },
      h("button", { type: "button", class: "btn btn-primary", disabled: ui.busy, onclick: () => act("POST", `/jobs/${j.id}/fixes/${fix.id}/approve`) }, "Apply fix"),
      ui.chat ? null : ask));
  } else out.push(h("p", { class: "muted" }, "The AI has no fix for this yet."), ui.chat ? null : h("div", {}, ask));
  if (ui.chat) out.push(chat(j));
  return out;
}

// -- 6. done, and the ends that are not ---------------------------------------------

async function download(j) {
  if (!token()) { location.href = `/api/jobs/${j.id}/result`; return; }
  const r = await fetch(`/api/jobs/${j.id}/result`, { headers: headers() });
  if (!r.ok) return fail(await r.json().catch(() => ({})));
  const url = URL.createObjectURL(await r.blob());
  const a = h("a", { href: url, download: `${j.filename.replace(/\.zip$/i, "")}-odoo${j.target.split(".")[0]}.zip` });
  document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 60000);
}

function screenDone(j) {
  const checks = j.report.checks || [];
  const passed = checks.filter((c) => c.ok === true).length;
  const failed = checks.filter((c) => c.ok === false).length;
  const title = failed ? `${passed} of ${checks.length} checks passed` : `${plural(passed, "check", "checks")} passed`;
  return [
    h("div", { class: "done-mark" }, icon("check", 24, "#45a557", 2.4)),
    h("h1", {}, `Your ${odoo(j.target)} is ready`),
    h("div", {}, h("button", { type: "button", class: "btn btn-primary", onclick: () => download(j) }, `Download ${odoo(j.target)} backup`)),
    checks.length ? fold(title, h("ul", { class: "rows" }, checks.map((c) => h("li", {},
      h("span", { class: "what" }, h("b", {}, c.name), c.ok === false && c.detail ? h("span", {}, sentence(c.detail)) : null),
      c.ok === null ? h("span", { class: "muted" }, "Not run") : badge(c.ok ? "ok" : "bad", c.ok ? "Passed" : "Failed"))))) : null,
  ];
}

function screenEnd(j) {
  const err = j.error || {};
  return [
    alertBox(j.state === "gave_up" ? "warn" : "bad", sentence(err.detail) || "This upgrade stopped."),
    h("div", {}, h("button", { type: "button", class: "btn btn-outline", onclick: () => { ui.job = null; ui.alert = null; setJob(null); render(); } }, "Upload another backup")),
  ];
}

// -- render ------------------------------------------------------------------------

function screen(j) {
  if (!j) return screenUpload();
  switch (j.state) {
    case "uploaded": return screenUploaded(j);
    case "needs_code": return screenApps(j);
    case "ready": return otherApps(j).length ? screenApps(j) : screenUploaded(j);
    case "running": return screenRunning(j);
    case "needs_fix": return screenFix(j);
    case "done": return screenDone(j);
    default: return screenEnd(j);
  }
}

function render(fromPoll) {
  const typing = document.activeElement && document.activeElement.tagName === "INPUT" && document.activeElement.value;
  if (fromPoll && typing) return poll(); // a poll never wipes what the person is typing
  const out = screen(ui.job).filter(Boolean);
  if (ui.alert) out.unshift(alertBox(ui.alert.kind, ui.alert.text));
  app.replaceChildren(...out);
  poll();
}

document.addEventListener("click", () => { if (ui.menu) { ui.menu = null; render(); } });
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && ui.menu) { ui.menu = null; render(); } });
window.addEventListener("hashchange", () => { ui.fresh = false; ui.chat = false; refresh(); });

(function boot() {
  const params = hashParams();
  if (params.get("token")) { sessionStorage.setItem("migrate-token", params.get("token")); setJob(params.get("job")); }
  refresh();
})();
