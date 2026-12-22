// Renders screens.js in node with a small stand-in DOM, for tests/test_screens.py.
// stdin: {"ui": {...}, "jobs": [job, ...]}; stdout: per job what the screen shows.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

class El {
  constructor(tag) { this.tag = tag; this.attrs = {}; this.kids = []; this.className = ""; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return this.attrs[k]; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener() {}
  append(...kids) { this.kids.push(...kids); }
  set innerHTML(v) { this.html = v; }
  get classList() { return { add() {}, remove() {}, toggle() {} }; }
}

const text = (n) => (n instanceof El ? n.kids.map(text).join(" ") : String(n));
function walk(n, out) {
  if (!(n instanceof El)) return out;
  if (n.tag === "a") out.links.push({ text: text(n).trim(), href: n.attrs.href });
  if (n.tag === "button") out.buttons.push(text(n).trim());
  if (n.tag === "button" && n.attrs["aria-disabled"] === "true") out.disabled.push(text(n).trim());
  if (n.tag === "input" && n.attrs.type === "checkbox") out.checkboxes.push("checked" in n.attrs);
  n.kids.forEach((k) => walk(k, out));
  return out;
}

const web = path.join(__dirname, "..", "odoo_open_migrate", "server", "web");
const ctx = vm.createContext({ document: { createElement: (t) => new El(t) }, setTimeout: (f) => f(), console });
for (const f of ["ui.js", "help.js", "screens.js"]) vm.runInContext(fs.readFileSync(path.join(web, f), "utf8"), ctx, { filename: f });
vm.runInContext("var fetched = 0; function render() {} function cancelUpload() {} function bucketZone() { return null; } api = async () => `LOG ${++fetched}`;", ctx);

(async () => {
  const input = JSON.parse(fs.readFileSync(0, "utf8"));
  vm.runInContext(`Object.assign(ui, ${JSON.stringify(input.ui || {})})`, ctx);
  const out = [];
  if (input.call) {
    const root = new El("root");
    root.append(...[vm.runInContext(input.call, ctx)].flat().filter((n) => n != null));
    out.push({ screen: input.call, text: text(root).replace(/\s+/g, " "), ...walk(root, { links: [], buttons: [], disabled: [], checkboxes: [] }), hidden: root.kids.filter((n) => "hidden" in n.attrs).length });
  }
  for (const job of input.jobs) {
    ctx.job = job;
    vm.runInContext("screen(job)", ctx);
    await new Promise((r) => setImmediate(r));
    const [name, nodes] = vm.runInContext("screen(job)", ctx);
    const root = new El("root");
    root.append(...[nodes].flat().filter((n) => n != null));
    out.push({ screen: name, text: text(root).replace(/\s+/g, " "), ...walk(root, { links: [], buttons: [], disabled: [], checkboxes: [] }) });
  }
  process.stdout.write(JSON.stringify(out));
})();
