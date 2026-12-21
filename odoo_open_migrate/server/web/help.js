// Migrate, "How do I make a backup?": the clicks per host, beside the drop zone (with and
// without a bucket). Checked against each host's own docs on 2026-12-21, see
// docs/spikes/backup_howto_sources.md. Plain script, loaded after ui.js, before screens.js.
"use strict";

const BACKUP_HOSTS = [
  {
    id: "odoosh", name: "Odoo.sh",
    steps: [
      "Open your project on odoo.sh and pick the production branch.",
      "Open the Backups tab.",
      "Next to the backup you want, click Download Options and download it.",
    ],
    note: "Each backup holds the database and the filestore. Staging branches only have backups you made yourself; development branches have none.",
    guide: ["Odoo's guide", "https://www.odoo.com/documentation/19.0/administration/odoo_sh/getting_started/branches.html#backups"],
  },
  {
    id: "online", name: "Odoo Online",
    steps: [
      "Go to odoo.com/my/databases and sign in.",
      "Select your database and click Manage.",
      "Click Download Backup to get the zip.",
    ],
    note: "If Download Backup is greyed out, the database is too large to download there. Odoo Support can send it another way. We can only upgrade a database on a main version such as 17.0, not an in-between one such as 17.2.",
    guide: ["Odoo's guide", "https://www.odoo.com/documentation/19.0/administration/odoo_online.html#download-a-backup"],
  },
  {
    id: "cloudpepper", name: "Cloudpepper",
    steps: [
      "Open your instance in Cloudpepper and go to its Backups tab.",
      "Find the backup you want, click Options, then Download.",
    ],
    note: "The download holds both the database and the filestore.",
    guide: ["Cloudpepper's guide", "https://docs.cloudpepper.io/en/article/download-odoo-backups-database-files-ihra8a/"],
  },
];

// The three hosts as WAI-ARIA tabs; every panel is in the page, the others hidden.
function backupHelpBody(active, pick) {
  const tabs = h("div", { class: "tabs", role: "tablist", "aria-label": "Where your Odoo runs",
    onkeydown: (e) => {
      const at = BACKUP_HOSTS.findIndex((x) => x.id === active);
      const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
      let next = step ? (at + step + BACKUP_HOSTS.length) % BACKUP_HOSTS.length : null;
      if (e.key === "Home") next = 0;
      if (e.key === "End") next = BACKUP_HOSTS.length - 1;
      if (next !== null) { e.preventDefault(); pick(BACKUP_HOSTS[next].id); }
    } },
  BACKUP_HOSTS.map((x) => h("button", {
    type: "button", role: "tab", id: `tab-${x.id}`, class: "tab", "aria-controls": `panel-${x.id}`,
    "aria-selected": String(x.id === active), tabindex: x.id === active ? "0" : "-1", onclick: () => pick(x.id),
  }, x.name)));
  const panels = BACKUP_HOSTS.map((x) => h("div", {
    role: "tabpanel", id: `panel-${x.id}`, class: "stack tabpanel", "aria-labelledby": `tab-${x.id}`, hidden: x.id !== active,
  },
  h("ol", { class: "steps" }, x.steps.map((s) => h("li", {}, s))),
  h("p", { class: "muted" }, x.note),
  h("p", {}, h("a", { href: x.guide[1], target: "_blank", rel: "noopener" }, x.guide[0]))));
  return [tabs, ...panels];
}

// The dialog: Escape and Close shut it, focus goes back to the icon.
function backupHelpDialog() {
  let active = BACKUP_HOSTS[0].id;
  const body = h("div", { class: "stack" });
  const show = (id, focus) => {
    active = id;
    body.replaceChildren(...backupHelpBody(active, (next) => show(next, true)));
    if (focus) body.querySelector(`#tab-${active}`).focus();
  };
  const dlg = h("dialog", { class: "dialog dialog-help", "aria-labelledby": "help-title" },
    h("div", { class: "stack" },
      h("h2", { id: "help-title" }, "How do I make a backup?"),
      h("p", { class: "muted" }, "Download a backup zip that includes the filestore, then drop it here."),
      body,
      h("div", { class: "row-actions end" },
        h("button", { type: "button", class: "btn btn-outline", onclick: () => dlg.close() }, "Close"))));
  show(active, false);
  dlg.addEventListener("close", () => { dlg.remove(); ui.dialog = false; ui.focusNext = "backup-help"; render(); });
  ui.dialog = true;
  document.body.append(dlg);
  dlg.showModal();
  dlg.querySelector(`#tab-${active}`).focus();
}

// The small info button under the drop zone.
function backupHelpButton() {
  return h("div", { class: "help-line" },
    h("button", {
      type: "button", class: "btn btn-ghost btn-sm", "data-focus": "backup-help", "aria-haspopup": "dialog",
      onclick: () => backupHelpDialog(),
    }, icon("info", 16, "ico-muted"), "How do I make a backup?"));
}
