// Migrate, the screens: one step each (docs/plan.md 3.4). Each returns the nodes for #app.
// Uses ui.js; the actions (act, upload, refresh) are in app.js.
"use strict";

// The apps a person gives code for: what we fetch ourselves (OCA's, Odoo's own themes) is not asked.
const otherApps = (j) => j.apps.filter((a) => a.kind === "other");
const UPLOAD_STOPS = new Set(["saas_series", "too_old", "too_new", "no_filestore"]);

const AI_REASON = {
  ai_key_refused: "The AI key was refused, so the AI cannot look for a fix.",
  ai_model_unknown: "The AI model is not available, so the AI cannot look for a fix.",
  ai_unreachable: "The AI did not answer, so there is no fix yet.",
  ai_rate_limited: "The AI is busy right now, so there is no fix yet.",
};
const STOP_TITLE = {
  saas_series: "Odoo Online version", too_old: "Older than Odoo 16",
  too_new: "Newer than the target", no_filestore: "No filestore in the backup", worker_restarted: "Interrupted", container_killed: "Stopped halfway",
  oca_fetch_failed: "An OCA app could not be fetched", open_app_fetch_failed: "An open app could not be fetched", code_missing: "App code missing", no_disk: "Out of disk space",
  restore_failed: "The backup did not restore", left_behind_refused: "The other data could not be saved", test_copy_failed: "The test copy could not be made", result_from_older_version: "Made by an older version", too_big: "Backup too big", empty_file: "Empty file",
};

const appsSub = (j) => `${odoo(j.source)} ${edition(j.edition)}, ${plural(j.modules, "app", "apps")}`;
const stem = (name) => String(name || "backup").replace(/\.zip$/i, "");

// The start page: a new backup, and this job under Recent upgrades.
function newBackup() {
  ui.job = null; ui.jobJson = null; ui.alert = null; ui.recent = null; ui.chat = false; ui.removing = null;
  setJob(null); render();
}

function helpLink() {
  return ui.support ? h("a", { class: "btn btn-outline", href: ui.support, target: "_blank", rel: "noopener", "data-focus": "help" }, "Get help") : null;
}

// The backup card's Change menu: another version (when there is one) or another backup.
function changeMenu(j, targets) {
  const items = targets.length > 1
    ? [...targets.map((t) => ({ label: `Upgrade to ${odoo(t)}`, current: t === j.target, run: () => pickTarget(t, false) })), "-"]
    : [];
  items.push({ label: "Choose another backup", run: newBackup });
  return menuButton("change-target", "Change", items, { kind: "ghost", small: true, right: true });
}

function logLink(j, kind = "primary") {
  return h("a", { class: `btn btn-${kind}`, href: `/api/jobs/${j.id}/log?lines=2000`, download: `${stem(j.filename)}-log.txt`, "data-focus": "download-log" }, "Download log");
}

// The log, fetched when the fold opens (GET /log), the error's last lines until then.
// Keyed by the hop's run, so a retry or a rerun shows its own log, not the one before.
function logFold(j) {
  const key = `${j.id}:${j.hop}:${(j.report.hops || []).length}`;
  const text = ui.logs[key];
  const load = async () => {
    if (ui.logs[key] !== undefined) return;
    ui.logs[key] = null;
    try { ui.logs[key] = await api("GET", `/jobs/${j.id}/log`, undefined, { text: true }); }
    catch { ui.logs[key] = (j.error && j.error.log_tail) || "There is no log for this upgrade."; }
    render();
  };
  if (ui.folds.log && text === undefined) setTimeout(load, 0);
  return fold("log", "Show the log", text == null ? h("div", { class: "skeleton", role: "status", "aria-label": "Loading the log" }, h("div"), h("div")) : h("pre", {}, text), load);
}

// -- 1. drop the backup ---------------------------------------------------------------

async function removeJob(r) {
  ui.busy = true; render();
  try {
    await api("DELETE", `/jobs/${r.id}`);
    ui.recent = ui.recent.filter((x) => x.id !== r.id);
    ui.focusNext = "choose";
  } catch (err) {
    ui.alert = { kind: "bad", text: sentence(err.detail) || NO_ANSWER };
  }
  ui.busy = false; ui.removing = null; render();
}

// Remove asks once more on its own row: the backup and its copies go for good.
function recentRow(r) {
  const open = (e) => { if (e.metaKey || e.ctrlKey || e.shiftKey) return; e.preventDefault(); setJob(r.id); ui.recent = null; refresh(); };
  const when = started(r.created_at);
  const what = h("a", { class: "what", href: `#job=${r.id}`, "data-focus": `recent:${r.id}`, onclick: open },
    h("b", {}, r.filename), h("span", {}, when ? `${journey(r)}, ${when}` : journey(r)));
  const agent = r.report.agent || {};
  const canRemove = r.state !== "running" && !agent.busy && !agent.chatting;
  if (ui.removing === r.id) {
    return h("li", {}, what,
      btn(`keep:${r.id}`, "Keep", () => { ui.removing = null; ui.focusNext = `remove:${r.id}`; render(); }, { kind: "ghost", small: true }),
      btn(`gone:${r.id}`, "Remove for good", () => removeJob(r), { kind: "outline", small: true }));
  }
  return h("li", {}, what, stateBadge(r),
    canRemove ? btn(`remove:${r.id}`, "Remove", () => { ui.removing = r.id; ui.focusNext = `gone:${r.id}`; render(); }, { kind: "ghost", small: true, attrs: { "aria-label": `Remove ${r.filename}` } }) : null);
}

function recentList() {
  if (ui.recent === null) { ui.recent = []; api("GET", "/jobs").then((r) => { ui.recent = r.jobs || []; render(); }).catch(() => {}); }
  const jobs = ui.recent.slice(0, 5);
  if (!jobs.length) return null;
  return h("section", { class: "recent", "aria-labelledby": "recent-title" },
    h("h2", { id: "recent-title" }, "Recent upgrades"),
    h("ul", { class: "rows" }, jobs.map(recentRow)));
}

// After the upload, while the server copies and reads the backup (bucket uploads only).
const CHECKING = "Checking your backup...";
const WAITING = "Connection lost. Trying again...";

function screenUpload() {
  if (ui.upload) {
    const { name, sent, total, checking, waiting } = ui.upload;
    const [fmt, unit] = size(total);
    const pct = total ? (100 * sent) / total : 0;
    // Once the bytes are in, the server makes the job: nothing left to cancel.
    if (checking) {
      return [h("h1", { tabindex: "-1" }, "Upgrade your Odoo"),
        h("div", { class: "stack" },
          fileRow(name, CHECKING),
          progressBar(100, CHECKING))];
    }
    return [h("h1", { tabindex: "-1" }, "Upgrade your Odoo"),
      h("div", { class: "stack" },
        fileRow(name, waiting ? WAITING : `${fmt(sent)} of ${fmt(total)} ${unit}`),
        progressBar(pct, `Uploading ${name}`),
        h("div", {}, btn("cancel-upload", "Cancel upload", cancelUpload, { kind: "outline" })))];
  }
  if (ui.bucket) return [h("h1", { tabindex: "-1" }, "Upgrade your Odoo"), h("div", { class: "stack" }, bucketZone(), backupHelpButton()), recentList()];
  const zone = h("div", { class: "zone" },
    icon("up", 28, "ico-muted", 1.6),
    h("p", { class: "muted" }, "Drop your Odoo backup here"),
    btn("choose", "Choose backup", () => pickFile(".zip", upload)));
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("over"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", (e) => { e.preventDefault(); zone.classList.remove("over"); if (e.dataTransfer.files[0]) upload(e.dataTransfer.files[0]); });
  return [h("h1", { tabindex: "-1" }, "Upgrade your Odoo"), h("div", { class: "stack" }, zone, backupHelpButton()), recentList()];
}

// -- 2. uploaded: pick the version ------------------------------------------------------

function screenUploaded(j) {
  const [first, ...rest] = j.targets;
  const to = j.edition === "enterprise" ? " Community" : "";
  return [
    ui.fresh ? alertBox("ok", "Backup uploaded") : null,
    h("h1", { tabindex: "-1" }, "Upgrade your Odoo"),
    h("div", { class: "stack" },
      fileRow(j.filename, appsSub(j), changeMenu(j, [])),
      checkingLine(j),
      h("div", {}, menuButton("target", same(j) ? `Continue with ${odoo(first)}` : `Upgrade to ${odoo(first)}${to}`, [
        ...rest.map((t) => ({ label: `Upgrade to ${odoo(t)}`, run: () => pickTarget(t, true) })),
      ], { onMain: () => pickTarget(first, true) }))),
  ];
}

// -- 3. new code, only when needed ---------------------------------------------------

function githubDialog(j, app) {
  const path = `/jobs/${j.id}/apps/${encodeURIComponent(app.module)}`;
  const input = h("input", { type: "url", id: "gh-url", placeholder: `https://github.com/owner/repo@${j.target}`, autocomplete: "off", "aria-describedby": "gh-err" });
  const err = h("p", { class: "field-error", id: "gh-err", hidden: true });
  const say = (text) => { err.textContent = text; err.hidden = false; err.setAttribute("role", "alert"); input.setAttribute("aria-invalid", "true"); input.focus(); };
  const link = h("button", { type: "submit", class: "btn btn-primary" }, "Link repository");
  let linking = false;
  const dlg = h("dialog", { class: "dialog", "aria-labelledby": "gh-title" },
    h("form", { class: "stack", novalidate: true, onsubmit: async (e) => {
      e.preventDefault();
      if (linking) return;
      const url = input.value.trim();
      if (!url) return say("Paste the address of the repository.");
      linking = true;
      link.setAttribute("aria-busy", "true"); link.setAttribute("aria-disabled", "true"); link.textContent = "Linking";
      try { const job = await api("POST", path, { github: url }); dlg.close(); setJobData(job); }
      catch (ex) {
        if (ex.reason === "unauthorized" || ex.reason === "no_job") { dlg.close(); fail(ex); }
        else say(sentence(ex.detail) || NO_ANSWER);
      } finally { linking = false; link.removeAttribute("aria-busy"); link.removeAttribute("aria-disabled"); link.textContent = "Link repository"; }
    } },
      h("h2", { id: "gh-title" }, `Link GitHub repository for ${app.module}`),
      h("label", { class: "sr-only", for: "gh-url" }, "Repository address"),
      h("div", { class: "field" }, input, err),
      h("div", { class: "row-actions end" },
        h("button", { type: "button", class: "btn btn-outline", onclick: () => dlg.close() }, "Cancel"), link)));
  dlg.addEventListener("close", () => { dlg.remove(); ui.dialog = false; ui.focusNext = `menu:app-${app.module}`; render(); });
  ui.dialog = true;
  document.body.append(dlg);
  dlg.showModal();
  input.focus();
}

function codeMenu(j, app, label, kind) {
  const path = `/jobs/${j.id}/apps/${encodeURIComponent(app.module)}`;
  return menuButton(`app-${app.module}`, label, [
    { label: "Upload zip", run: () => pickFile(".zip", (f) => { const form = new FormData(); form.append("file", f); actApp(app.module, path, form); }) },
    { label: "Link GitHub repository", run: () => setTimeout(() => githubDialog(j, app), 0) },
    { label: "Leave out this app", why: "Deletes its data", run: () => actApp(app.module, path, { leave_out: true }) },
  ], { kind, small: true, right: true });
}

function appRow(j, app) {
  const error = ui.rowError[app.module];
  return h("li", {},
    h("span", { class: "what" }, h("b", {}, app.module), app.detail ? h("span", {}, sentence(app.detail)) : null),
    appBadge(app, j.target),
    app.state === "needs_code" ? codeMenu(j, app, "Add code", "outline") : codeMenu(j, app, "Change", "ghost"),
    error ? h("p", { class: "field-error row-error", role: "alert" }, error) : null);
}

// While the backup is checked after upload (report.check), nothing can start.
function checkingLine(j) {
  if (!j.checking) return null;
  return h("p", { class: "muted checking", role: "status" }, "Checking your backup. A large one can take a while.");
}

// Enterprise's apps, and what becomes of each: before the start only what an app loses is
// explained, afterwards (in a fold) every one.
const VERDICT = { replaced: ["ok", "Open app"], partly: ["warn", "Partly"], lost: ["", "Export only"] };
function communityFold(j, open) {
  const apps = ((j.report.community || {}).apps || []).filter((a) => VERDICT[a.verdict]);
  if (!apps.length) return null;
  const list = h("ul", { class: "rows" }, apps.map((a) => h("li", {},
    h("span", { class: "what" }, h("b", {}, a.app), a.note && !(open && a.verdict === "replaced") ? h("span", {}, sentence(a.note)) : null), badge(...VERDICT[a.verdict]))));
  return open ? list : fold("enterprise", plural(apps.length, "Enterprise app", "Enterprise apps"), list);
}

// What the open apps have no place for, or needs setting by hand (report.community.remarks).
function remarksFold(j) {
  const remarks = (j.report.community || {}).remarks || [];
  if (!remarks.length) return null;
  return fold("remarks", plural(remarks.length, "note", "notes"),
    h("ul", { class: "rows" }, remarks.map((r) => h("li", {}, h("span", { class: "what" }, h("span", {}, sentence(r)))))));
}

// Odoo's own views somebody changed by hand: the new version has its own text for them.
function viewsFold(j) {
  const said = j.report.community || {};
  const views = said.views || [];
  if (said.views_unknown) return fold("views", "Changed views not compared",
    h("p", {}, "We could not look which changes to Odoo's own views are lost."));
  if (!views.length) return null;
  return fold("views", plural(views.length, "changed view is not as it was", "changed views are not as they were"),
    [h("p", {}, "The text of each as it was is in the other data."),
      h("ul", { class: "rows" }, views.map((v) => h("li", {}, h("span", { class: "what" },
        h("b", {}, v.app ? `${v.app}: ${v.name}` : v.name), h("span", {}, sentence(v.what))))))]);
}

function screenApps(j) {
  const apps = otherApps(j);
  const left = apps.filter((a) => a.state === "needs_code").length;
  const reset = j.report.code_reset;
  const again = reset && apps.some((a) => a.state === "needs_code" && reset.modules.includes(a.module));
  return [
    h("h1", { tabindex: "-1" }, left ? `${plural(left, "app needs", "apps need")} new code` : same(j) ? "Ready to start" : `Ready to upgrade to ${odoo(j.target)}${j.report.community ? " Community" : ""}`),
    fileRow(j.filename, route(j), changeMenu(j, j.targets)),
    again ? alertBox("warn", `Your app code was for ${odoo(reset.target)}; add it again for ${odoo(j.target)}.`) : null,
    apps.length ? h("ul", { class: "rows" }, apps.map((a) => appRow(j, a))) : null,
    left ? null : communityFold(j, true),
    checkingLine(j),
    h("div", { class: "row-actions center" },
      btn("start", same(j) ? "Start" : "Start upgrade", () => startJob(j), { disabled: j.state !== "ready" || j.checking }),
      left ? h("span", { class: "muted" }, `${plural(left, "app", "apps")} left`) : null),
  ];
}

// -- 4. upgrading ------------------------------------------------------------------

function careFold(j) {
  const apps = otherApps(j);
  const gaps = j.report.not_analysed || [];
  const n = apps.length + gaps.length;
  if (!n) return null;
  return fold("care", `${n} of ${j.modules} apps ${n === 1 ? "needs" : "need"} care`,
    h("ul", { class: "rows" },
      apps.map((a) => h("li", {}, h("span", { class: "what" }, h("b", {}, a.module), h("span", {}, a.state === "left_out" ? "Left out of the upgrade, its data is deleted" : a.source === "zip" ? "New code from a zip" : "New code from GitHub")), appBadge(a, j.target))),
      gaps.map((g) => h("li", {}, h("span", { class: "what" }, h("b", {}, g.module), h("span", {}, `Odoo's own, no upgrade script for ${hopWords(g.hop)}`)), badge("", "Not analysed")))));
}

function screenRunning(j) {
  const [step, of] = j.step;
  const pct = (100 * (j.done_hops.length + 0.5)) / Math.max(1, of);
  return [
    h("h1", { tabindex: "-1" }, `${same(j) ? "Checking your" : "Upgrading to"} ${odoo(j.target)}`),
    h("div", { class: "progress" },
      h("div", { class: "head" }, h("span", {}, j.hop ? hopWords(j.hop) : "Checking the result"), h("span", { class: "muted" }, `Step ${step} of ${of}`)),
      progressBar(pct, `Step ${step} of ${of}`)),
    h("p", { class: "muted" }, "You can close this page."),
    careFold(j),
  ];
}

// -- 5. a question, only when needed -----------------------------------------------

function chat(j) {
  const input = h("input", { type: "text", placeholder: "Ask about this error", "aria-label": "Your question", "data-focus": "chat-input", value: ui.drafts.chat || "" });
  input.addEventListener("input", () => { ui.drafts.chat = input.value; });
  const go = () => { const t = input.value.trim(); if (t && !ui.busy) { ui.drafts.chat = ""; send(j, t); } };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
  // The proposal is on screen already: the AI's first message, before any question, repeats it.
  let msgs = j.chat;
  const firstPerson = msgs.findIndex((m) => m.role === "person");
  if (j.proposal) msgs = msgs.filter((m, i) => m.role !== "ai" || (firstPerson >= 0 && i > firstPerson));
  return h("div", { class: "stack" },
    h("div", { class: "thread", role: "log", "aria-label": "Chat with the AI" },
      msgs.map((m) => m.role === "ai" ? h("div", { class: "msg ai" }, h("span", { class: "who" }, "AI"), h("p", {}, m.text)) : h("p", { class: "msg person" }, m.text)),
      ui.busy ? h("div", { class: "skeleton", role: "status", "aria-label": "The AI is writing" }, h("div"), h("div")) : null),
    h("div", { class: "inline" }, input, btn("send", "Send", go, { kind: "outline" })));
}

const FIX_KIND = { sql: "SQL on the database", uninstall: "Odoo's own uninstall of an app", rename: "SQL that renames an app", skip: "One of our own steps left out" };

// A fix as it runs, with every long blank stretch named: what comes after it is out of sight.
function showBlanks(text) {
  const out = [];
  let from = 0;
  for (const m of text.matchAll(/\n(?:[ \t]*\n){4,}|[ \t]{40,}/g)) {
    const lines = m[0].split("\n").length - 2;
    out.push(text.slice(from, m.index), h("mark", {}, lines > 0 ? `[${lines} blank lines]` : `[${m[0].length} spaces]`));
    if (lines > 0) out.push("\n");
    from = m.index + m[0].length;
  }
  return [...out, text.slice(from)];
}

function screenFix(j) {
  const err = j.error || {};
  const hop = hopWords(j.hop || err.hop);
  const fix = j.proposal;
  const agent = j.report.agent || {};
  const retry = (kind) => j.retryable ? btn("retry", "Try again", () => act("POST", `/jobs/${j.id}/retry`), { kind }) : null;
  const title = fix ? sentence(fix.why) : `The upgrade stopped at ${hop}`;
  const out = [
    fix ? h("p", { class: "eyebrow" }, icon("pause", 14, "ico-warn", 2.4), `Paused at ${hop}`) : null,
    h("h1", { tabindex: "-1", class: title.length > 48 ? "long" : "" }, title),
  ];
  if (agent.busy) {
    out.push(h("div", { class: "stack", role: "status" }, h("p", { class: "muted" }, "The AI is looking for a fix"),
      h("div", { class: "skeleton", "aria-hidden": "true" }, h("div"), h("div"))));
  } else if (fix) {
    out.push(h("div", { class: "fix" },
      h("p", {}, h("b", {}, "What it does: "), fix.effect),
      h("p", { class: "muted" }, `${FIX_KIND[fix.kind] || "The fix"}, run ${fix.when === "post" ? "after" : "before"} this step.`),
      fix.runs ? h("pre", { tabindex: "0", "aria-label": "Exactly what runs" }, showBlanks(fix.runs)) : null));
    out.push(h("div", { class: "row-actions" },
      btn("apply", "Apply fix", () => act("POST", `/jobs/${j.id}/fixes/${fix.id}/approve`)),
      ui.chat ? null : btn("ask", "Ask the AI", () => { ui.chat = true; ui.focusNext = "chat-input"; render(); }, { kind: "outline" }),
      retry("outline")));
    if (ui.chat) out.push(chat(j));
  } else {
    const why = !j.ai ? null : AI_REASON[agent.reason] || (agent.reason ? sentence(agent.detail) : "The AI has no fix for this.");
    if (why) out.push(h("p", { class: "muted" }, why));
    const ask = j.ai && !ui.chat ? btn("ask", "Ask the AI", () => { ui.chat = true; ui.focusNext = "chat-input"; render(); }, { kind: "outline" }) : null;
    out.push(h("div", { class: "row-actions" }, retry("primary"), logLink(j, j.retryable ? "outline" : "primary"), ask, j.ai ? null : helpLink(), btn("another", "Upload another backup", newBackup, { kind: "outline" })));
    if (j.ai && ui.chat) out.push(chat(j));
  }
  out.push(logFold(j));
  return out;
}

// -- 6. done, and the ends that are not ---------------------------------------------

// ok null: a check v1 does not run ("not run in v1"), or one that ran and did not finish.
const NOT_IN_V1 = "not run in v1";
const CHECK_DETAIL = { check_timeout: "Took too long to finish", check_failed: "Stopped on an error, so this was not compared", check_too_big: "Too much differs to look at, so this was not compared" };
const notFinished = (c) => c.ok === null && c.detail !== NOT_IN_V1;
const checkDetail = (c) => (c.ok === false || notFinished(c)) && c.detail ? CHECK_DETAIL[c.detail] || sentence(c.detail) : null;

function checksTitle(checks) {
  const passed = checks.filter((c) => c.ok === true).length;
  const failed = checks.filter((c) => c.ok === false).length;
  const unfinished = checks.filter(notFinished).length;
  const notRun = checks.filter((c) => c.ok === null && !notFinished(c)).length;
  return [`${passed} of ${checks.length} checks passed`, failed ? `${failed} failed` : null,
    unfinished ? `${unfinished} not finished` : null, notRun ? `${notRun} not run` : null].filter(Boolean).join(", ");
}

function checkBadge(c) {
  if (c.ok === null) return badge("", notFinished(c) ? "Not finished" : "Not run");
  return badge(c.ok ? "ok" : "bad", c.ok ? "Passed" : "Failed");
}

// When the server removes the job (expiry.py: 7 days after it was last touched).
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function removedOn(j) {
  const at = j.delete_at ? new Date(j.delete_at) : null;
  if (!at || isNaN(at)) return null;
  return h("p", { class: "muted removed-on" }, `Removed on ${at.getDate()} ${MONTHS[at.getMonth()]}.`);
}

// What starts again when the person goes live, from the finished database itself.
const STARTS = [
  ["mail_servers", "mail server", "mail servers"], ["incoming_mail", "incoming mail server", "incoming mail servers"],
  ["scheduled_actions", "scheduled action", "scheduled actions"], ["payment_providers", "payment provider", "payment providers"],
  ["webhooks", "webhook", "webhooks"], ["waiting_emails", "email waiting to be sent", "emails waiting to be sent"],
];
function startsAgain(live) {
  if (live.was_test_copy) return "Your backup was a test copy already, so nothing starts again in this one either.";
  const list = STARTS.filter(([key]) => (live.starts || {})[key]).map(([key, one, many]) => plural(live.starts[key], one, many));
  if (!list.length) return "As it was in your backup. Nothing was on, so nothing starts again.";
  const last = list.pop();
  return `As it was in your backup. This starts again: ${list.length ? `${list.join(", ")} and ${last}` : last}.`;
}

// Test copy or go live: the same finished database twice, so the choice costs no new run.
function modeChoice(j) {
  const live = (j.report.result || {}).live || {};
  const option = (mode, label, desc) => h("label", { class: "choice" },
    h("input", { type: "radio", name: "mode", value: mode, checked: ui.mode === mode, "data-focus": `mode-${mode}`,
      onchange: () => { ui.mode = mode; ui.focusNext = `mode-${mode}`; render(); } }),
    h("span", { class: "text" }, h("b", {}, label), h("span", {}, desc)));
  return h("fieldset", { class: "choices" }, h("legend", {}, "What is it for?"),
    option("test", "Test copy", "To look around in. Mail, scheduled actions, payments and webhooks are off, and Odoo shows a banner that says so."),
    option("live", "Go live", startsAgain(live)));
}

// What a person made in Odoo that no longer works or was changed so it does (`attention` of the
// checks, compare_custom.py): what it is, where to find it, what is wrong with it.
// `first`: it changes what the person files or pays, so it stands above the choice, whole.
const attention = (j, first) => (j.report.checks || []).flatMap((c) => c.attention || []).filter((i) => !!i.first === first);
const attentionFirst = (j) => attention(j, true).map((i) => alertBox(i.stops ? "bad" : "warn", i.what, i.detail, null, [
  h("ul", { class: "desc" }, (i.list || []).map((line) => h("li", {}, line))),
  h("span", { class: "desc" }, sentence(`Where: ${i.where}`))]));

function attentionFold(j) {
  const items = attention(j, false);
  if (!items.length) return null;
  const list = [...items.filter((i) => i.stops), ...items.filter((i) => !i.stops)];
  return fold("attention", `${plural(list.length, "thing needs", "things need")} attention`,
    h("ul", { class: "rows" }, list.map((i) => h("li", {},
      h("span", { class: "what" }, h("b", {}, i.what), h("span", {}, i.detail), h("span", {}, sentence(`Where: ${i.where}`))),
      badge(i.stops ? "bad" : "warn", i.stops ? "Does not work" : "Needs attention")))));
}

function screenDone(j) {
  const checks = j.report.checks || [];
  const leftOut = otherApps(j).filter((a) => a.state === "left_out");
  const rows = [
    ...checks.map((c) => h("li", {}, h("span", { class: "what" }, h("b", {}, c.name), checkDetail(c) ? h("span", {}, checkDetail(c)) : null), checkBadge(c))),
    ...leftOut.map((a) => h("li", {}, h("span", { class: "what" }, h("b", {}, a.module), h("span", {}, "Left out of the upgrade, its data is deleted")), badge("", "Left out"))),
  ];
  const label = ui.mode === "live" ? "Download to go live" : "Download test copy";
  const problems = j.problems || [];
  const wrong = problems.filter((c) => c.failed);
  const names = problems.map((c) => c.name).join(", ");
  const left = (j.report.community || {}).left_behind;
  return [
    h("div", { class: "done-mark" }, problems.length ? icon("alert", 24, wrong.length ? "ico-bad" : "ico-warn", 2) : icon("check", 24, "ico-ok", 2.4)),
    h("h1", { tabindex: "-1" }, problems.length ? `Check your ${odoo(j.target)} first` : `Your ${odoo(j.target)} is ready`),
    problems.length ? alertBox(wrong.length ? "bad" : "warn",
      wrong.length ? `${plural(wrong.length, "check", "checks")} failed: ${wrong.map((c) => c.name).join(", ")}` : `Not checked to the end: ${names}`,
      "Your data may not be complete. Look at the checks below before you use this.") : null,
    ...attentionFirst(j),
    modeChoice(j),
    h("div", { class: "row-actions" },
      btn("download", ui.downloading ? "Preparing download" : label, () => download(j), { disabled: ui.downloading, attrs: { "aria-busy": ui.downloading ? "true" : null } }),
      left ? h("a", { class: "btn btn-outline", href: `/api/jobs/${j.id}/left-behind`, download: "", "data-focus": "left-behind" }, "Download other data") : null,
      btn("another", "Upgrade another backup", newBackup, { kind: "outline" })),
    attentionFold(j),
    communityFold(j),
    remarksFold(j),
    viewsFold(j),
    rows.length ? fold("report", checks.length ? checksTitle(checks) : plural(leftOut.length, "app left out", "apps left out"), h("ul", { class: "rows" }, rows)) : null,
    fold("restore", "How to restore it", h("ul", { class: "restore" },
      h("li", {}, h("b", {}, "Odoo database manager: "), "Restore, and pick this zip."),
      h("li", {}, h("b", {}, "Pantalytics hosting: "), "Backups, then Upload backup."))),
    removedOn(j),
  ];
}

function screenEnd(j) {
  const err = j.error || {};
  const atUpload = j.state === "failed" && UPLOAD_STOPS.has(err.reason);
  const hop = err.hop || j.hop;
  const tries = (j.tries || {})[hop] || 0;
  const title = j.state === "gave_up" ? `${plural(tries || 5, "fix", "fixes")} did not help` : STOP_TITLE[err.reason] || (hop ? `Stopped at ${hopWords(hop)}` : "Stopped");
  // A log to download only once a hop ran; before that, at most the error's last lines.
  const hasLog = !atUpload && (j.report.hops || []).length > 0;
  const tail = !atUpload && !hasLog && err.log_tail ? fold("log", "Show the log", h("pre", {}, err.log_tail)) : null;
  const retry = j.state === "failed" && j.retryable === true;
  const main = retry ? btn("retry", "Try again", () => act("POST", `/jobs/${j.id}/retry`)) : hasLog ? logLink(j) : null;
  return [
    h("h1", { tabindex: "-1" }, atUpload ? "This backup cannot be upgraded yet" : "Upgrade stopped"),
    fileRow(j.filename, j.target ? route(j) : appsSub(j)),
    alertBox("bad", title, sentence(err.detail) || null),
    h("div", { class: "row-actions" }, main, helpLink(), btn("another", "Upload another backup", newBackup, { kind: main ? "outline" : "primary" })),
    hasLog ? logFold(j) : tail,
    j.state === "failed" ? removedOn(j) : null,
  ];
}

// Which screen a job is on; the history entries are named by it.
function screenName(j) {
  if (!j) return "start";
  switch (j.state) {
    case "uploaded": return "uploaded";
    case "needs_code": return "apps";
    // A job with no apps to show starts from the version menu, once its check is done.
    case "ready": return otherApps(j).length || j.checking || j.report.community ? "apps" : "uploaded";
    case "running": return "running";
    case "needs_fix": return "fix";
    case "done": case "needs_review": return "done";
    default: return "end";
  }
}

const SCREENS = { start: screenUpload, uploaded: screenUploaded, apps: screenApps, running: screenRunning, fix: screenFix, done: screenDone, end: screenEnd };
function screen(j) { const name = screenName(j); return [name, SCREENS[name](j)]; }
