// Migrate, the shared pieces: elements, words, the API, and the components every screen uses
// (buttons, menus, folds, alerts, badges). Plain script, loaded before screens.js and app.js.
"use strict";

// The state of the screens. `job` is the job as the API answers it; the rest is the browser's own.
const ui = {
  job: null, jobJson: null, busy: false, alert: null, upload: null, fresh: false,
  menu: null, menuFocus: false, focusNext: null, chat: false, dialog: false, downloading: false,
  mode: "test", folds: {}, logs: {}, drafts: {}, rowError: {}, recent: null, removing: null, support: null,
};

// -- elements ----------------------------------------------------------------------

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
  alert: '<path d="M12 4L2.5 20h19z"/><path d="M12 10v4"/><path d="M12 17h.01"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5"/><path d="M12 8h.01"/>',
};

// Colour comes from the class (CSS tokens), never from here.
function icon(name, size = 16, cls = "", width = 2) {
  const span = h("span", { class: `ico ${cls}`.trim(), "aria-hidden": "true" });
  span.innerHTML = `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${width}" stroke-linecap="round" stroke-linejoin="round">${SVG[name]}</svg>`;
  return span;
}

// -- words ------------------------------------------------------------------------

const major = (v) => String(v).split(".")[0];
const odoo = (v) => `Odoo\u00a0${major(v)}`;
const STEP = { "Enterprise to Community": "Enterprise to Community", "Community to open apps": "Installing the open apps", "Same version": "Loading the database" };
// A Community backup on the newest version already: checked and packed again, not upgraded.
const same = (j) => j.edition !== "enterprise" && major(j.source) === major(j.target || (j.targets || [])[0]);
const hopWords = (hop) => { if (STEP[hop]) return STEP[hop]; const [a, b] = String(hop).split(" to "); return `Odoo\u00a0${major(a)} to\u00a0${major(b)}`; };
const edition = (e) => (e === "enterprise" ? "Enterprise" : "Community");
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
// A sentence starts with a capital, but a file or module name is kept as it is (notes.zip, x_theme).
const sentence = (s) => {
  s = String(s || "").trim();
  if (!s) return s;
  if (/^[a-z]+[\s,:;]/.test(s + " ")) s = s[0].toUpperCase() + s.slice(1);
  return /[.!?]$/.test(s) ? s : s + ".";
};
// When a job was started: "today 14:02", else "21 Dec".
function started(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  if (d.toDateString() === new Date().toDateString()) return `today ${d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}`;
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}
// "Odoo 18 to 19"; an Enterprise backup says its edition too: "Odoo 19 Enterprise to 19 Community".
const route = (j) => (same(j) ? `${odoo(j.source)} Community` : j.edition === "enterprise" ? `${odoo(j.source)} Enterprise to ${major(j.target)} Community` : `${odoo(j.source)} to ${major(j.target)}`);
const journey = (j) => (j.target ? route(j) : `${odoo(j.source)} ${edition(j.edition)}`);

function size(bytes) {
  const units = [["GB", 1e9], ["MB", 1e6], ["KB", 1e3]];
  const [unit, div] = units.find(([, d]) => bytes >= d) || ["KB", 1e3];
  return [(b) => (b / div).toFixed(b / div < 10 ? 1 : 0), unit];
}

const OFFLINE = "Connection lost. Check your internet and try again.";
const NO_ANSWER = "Our server did not answer. Try again in a minute.";

// -- the API ----------------------------------------------------------------------

async function api(method, path, body, { text = false } = {}) {
  const opts = { method, headers: {} };
  if (body instanceof FormData) opts.body = body;
  else if (body !== undefined) { opts.body = JSON.stringify(body); opts.headers["Content-Type"] = "application/json"; }
  let r;
  try { r = await fetch(`/api${path}`, opts); } catch { throw { reason: "offline", detail: navigator.onLine ? NO_ANSWER : OFFLINE }; }
  if (r.ok && text) return r.text();
  const data = await r.json().catch(() => ({ reason: "bad_answer", detail: "The server gave an answer we cannot read. Try again in a minute." }));
  if (!r.ok) throw { status: r.status, ...data };
  return data;
}

// -- the status line for screen readers: milestones only ---------------------------

let liveTimer = null;
function announce(text) {
  const live = document.getElementById("live");
  if (!live) return;
  clearTimeout(liveTimer);
  live.textContent = "";
  liveTimer = setTimeout(() => { live.textContent = text; }, 50);
}

// -- the bottom line: the licence and where the source is (AGPL-3.0, section 13) --------

function sourceLine(url) {
  document.body.append(h("footer", { class: "foot" }, "Open source, AGPL-3.0. ",
    h("a", { href: url, target: "_blank", rel: "noopener" }, "Source code")));
}

// -- buttons ----------------------------------------------------------------------

// `id` keeps focus on the same button across renders. A disabled button stays focusable
// (aria-disabled), so focus is not dropped while the page is busy.
function btn(id, label, run, { kind = "primary", small = false, disabled = false, attrs = {} } = {}) {
  const off = disabled || ui.busy;
  return h("button", {
    type: "button", class: `btn btn-${kind}${small ? " btn-sm" : ""}`, "data-focus": id,
    "aria-disabled": off ? "true" : null, ...attrs,
    onclick: (e) => { if (off) { e.preventDefault(); return; } run(e); },
  }, label);
}

// -- menus (WAI-ARIA menu button) -------------------------------------------------

function closeMenu(focusId) { ui.menu = null; ui.focusNext = focusId; render(); }

function menuKeys(e, id) {
  const items = [...e.currentTarget.querySelectorAll('[role="menuitem"]')];
  const at = items.indexOf(document.activeElement);
  const go = (i) => { e.preventDefault(); items[(i + items.length) % items.length].focus(); };
  if (e.key === "ArrowDown") go(at + 1);
  else if (e.key === "ArrowUp") go(at - 1);
  else if (e.key === "Home") go(0);
  else if (e.key === "End") go(items.length - 1);
  else if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); e.stopPropagation(); closeMenu(`menu:${id}`); }
}

function menuList(id, items, right) {
  return h("ul", { class: `menu${right ? " right" : ""}`, role: "menu", "aria-labelledby": `menu-${id}`, onkeydown: (e) => menuKeys(e, id) },
    items.map((it, i) => it === "-" ? h("li", { role: "separator", class: "sep" }) :
      h("li", { role: "none" }, h("button", {
        type: "button", role: "menuitem", tabindex: "-1", "data-focus": `item:${id}:${i}`, "aria-disabled": it.disabled ? "true" : null,
        "aria-current": it.current ? "true" : null,
        onclick: (e) => { e.stopPropagation(); if (it.disabled) return; ui.menu = null; ui.focusNext = `menu:${id}`; it.run(); render(); },
      }, h("span", {}, it.label), it.why ? h("span", { class: "why" }, it.why) : it.current ? icon("check", 14) : null))));
}

// A menu on its own button, or (with onMain) a split button: the main action and its menu.
function menuButton(id, label, items, { kind = "primary", onMain, small = false, right = false } = {}) {
  const open = ui.menu === id;
  const toggle = (e) => { e.stopPropagation(); if (ui.busy) return; ui.menu = open ? null : id; ui.menuFocus = !open; ui.focusNext = open ? `menu:${id}` : null; render(); };
  const trigger = (cls, content, extra) => h("button", {
    type: "button", class: cls, id: `menu-${id}`, "data-focus": `menu:${id}`, "aria-haspopup": "menu", "aria-expanded": String(open),
    "aria-disabled": ui.busy ? "true" : null, onclick: toggle,
    onkeydown: (e) => { if (e.key === "ArrowDown" && !open) { e.preventDefault(); toggle(e); } }, ...extra,
  }, content);
  const cls = `btn btn-${kind}${small ? " btn-sm" : ""}`;
  const list = open ? menuList(id, items, right) : null;
  if (!onMain) return h("div", { class: "drop" }, trigger(cls, [label, icon("caret")]), list);
  return h("div", { class: "split" }, btn(`main:${id}`, label, onMain, { kind, small }),
    trigger(`${cls} caret`, icon("caret"), { "aria-label": "More options" }), list);
}

// -- rows, folds, alerts, badges --------------------------------------------------

function fileRow(name, sub, ...extra) {
  return h("div", { class: "card file" }, icon("file", 20, "ico-muted", 1.6),
    h("div", { class: "name" }, h("p", {}, name), sub ? h("p", {}, sub) : null), ...extra);
}

function progressBar(pct, label) {
  const n = Math.max(0, Math.min(100, Math.round(pct)));
  return h("div", { class: "bar", role: "progressbar", "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": String(n), "aria-label": label },
    h("div", { style: `width:${n}%` }));
}

// The open state lives in ui.folds, so a render (a poll) never closes a fold.
function fold(id, title, body, onOpen) {
  const d = h("details", { class: "fold", open: !!ui.folds[id] },
    h("summary", { "data-focus": `fold:${id}` }, h("span", {}, title), icon("caret")), ...[body].flat());
  d.addEventListener("toggle", () => { ui.folds[id] = d.open; if (d.open && onOpen) onOpen(); });
  return d;
}

// role=alert only the first time an error shows, so a render does not read it again.
let seenAlerts = new Set();
let shownAlerts = new Set();
function alertBox(kind, title, desc, reason, more) {
  const name = { ok: "check", warn: "pause", bad: "cross" }[kind];
  const key = `${kind}:${title}:${desc || ""}`;
  shownAlerts.add(key);
  const role = kind === "bad" && !seenAlerts.has(key) ? "alert" : null;
  return h("div", { class: `alert alert-${kind}`, role, "data-reason": reason || null },
    icon(name, 16, `ico-${kind}`, 2.4),
    h("div", { class: "text" }, h("span", { class: "title" }, title), desc ? h("span", { class: "desc" }, desc) : null, more || null));
}

function badge(dot, text) { return h("span", { class: "badge" }, h("span", { class: `dot ${dot}`.trim(), "aria-hidden": "true" }), text); }

function appBadge(app, target) {
  if (app.state === "found") return badge("ok", `${odoo(target)} found`);
  if (app.state === "left_out") return badge("", "Left out");
  return null;
}

const STATE_BADGE = {
  uploaded: ["warn", "Pick a version"], needs_code: ["warn", "Needs code"], ready: ["warn", "Ready to start"],
  running: ["", "Upgrading"], needs_fix: ["warn", "Paused"], done: ["ok", "Done"], needs_review: ["bad", "Check failed"], failed: ["bad", "Failed"], gave_up: ["bad", "Stopped"],
};
// A job paused with no fix to offer and no AI to ask has stopped, as far as the person is concerned.
function stateBadge(j) {
  if (j.state === "needs_fix" && !j.proposal && !j.ai) return badge("bad", "Stopped");
  return badge(...(STATE_BADGE[j.state] || ["", j.state]));
}

function pickFile(accept, then) {
  const input = h("input", { type: "file", accept, hidden: true, onchange: () => input.files[0] && then(input.files[0]) });
  document.body.append(input); input.click(); setTimeout(() => input.remove(), 60000);
}
