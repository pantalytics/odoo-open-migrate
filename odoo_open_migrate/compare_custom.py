"""Quality checks 9 and 14: does every screen open, and does what a person set up still work?

`runner.screens` loads the result with the new Odoo and looks (screens/*.py). Here its findings
become plain words: what it is, where it is in Odoo, which field is gone. An `attention` item
is `{"what", "where", "detail", "stops"}`; `stops` says something does not work until a person
has acted, and fails the check. A view that was switched off or adjusted does not: its screen
opens. The names in these items are the customer's own; `detail` of the check has only counts.

A look at the two databases alone adds what no screen can tell: the customer's own views,
filters and automations that are gone, and an automation that no longer watches the field it
waited for. Odoo's own views that a person had edited are editedviews.py's.
"""

from .compare_enterprise import worksheets
from .compare_sql import check, few

TECHNICAL = "Settings, Technical (with developer mode on), "
WHERE = {
    "view": TECHNICAL + "User Interface, Views",
    "filter": TECHNICAL + "User Interface, User-defined Filters",
    "menu": TECHNICAL + "User Interface, Menu Items",
    "window": TECHNICAL + "Actions, Window Actions",
    "action": TECHNICAL + "Actions, Server Actions",
    "report": TECHNICAL + "Actions, Reports",
    "automation": TECHNICAL + "Automation, Automation Rules",
    "cron": TECHNICAL + "Automation, Scheduled Actions",
    "template": TECHNICAL + "Email, Email Templates",
    "alias": TECHNICAL + "Email, Aliases",
    "field": TECHNICAL + "Database Structure, Fields",
    "rule": TECHNICAL + "Security, Record Rules",
    "export": "the export window of that list",
    "page": "Website, Site, Pages",
}
NAMES = {
    "view": "View", "filter": "Saved filter", "menu": "Menu", "window": "Window action",
    "action": "Server action", "report": "Report", "automation": "Automation rule",
    "cron": "Scheduled action", "template": "Message template", "alias": "Email alias",
    "field": "Custom field", "rule": "Record rule", "export": "Export template", "page": "Page",
}  # fmt: skip
# These run or are read by themselves: broken, they stop people or do nothing without a word.
STOPS = {"automation", "cron", "rule", "field", "alias"}
WHY = {
    "place": "the part of the standard screen it was placed on is not there any more",
    "field": "it uses a field that is not there any more",
    "model": "what it shows is not in the new version",
    "action": "the screen it opens is not there any more",
    "other": "the new version does not accept it",
}
# Of these the customer's own are named when they are gone. Table, kind, column with its name.
CONFIG = {
    "ir.ui.view": ("ir_ui_view", "view", "name"),
    "ir.filters": ("ir_filters", "filter", "name"),
    "ir.ui.menu": ("ir_ui_menu", "menu", "name"),
    "ir.actions.act_window": ("ir_act_window", "window", "name"),
    "ir.actions.server": ("ir_act_server", "action", "name"),
    "ir.actions.report": ("ir_act_report_xml", "report", "name"),
    "base.automation": ("base_automation", "automation", "name"),
    "mail.template": ("mail_template", "template", "name"),
    "ir.rule": ("ir_rule", "rule", "name"),
    "ir.exports": ("ir_exports", "export", "name"),
}
ON_MODEL = {"base_automation", "ir_act_server"}
MOST = 200  # items of one kind that are named; the rest is counted


def item(kind: str, name: str, detail: str, stops: bool = False) -> dict:
    return {"what": f'{NAMES[kind]} "{name}"', "where": WHERE[kind], "detail": detail,
            "stops": stops}  # fmt: skip


def missing_words(missing: list[dict]) -> str:
    fields = [f"{m['field']} (of {m['model']})" for m in missing if m["field"]]
    models = [m["model"] for m in missing if not m["field"] and not m.get("template")]
    parts = []
    if fields:
        word = "the field" if len(fields) == 1 else "the fields"
        parts.append(f"{word} {few(fields)}")
    if models:
        parts.append(f"{'the model' if len(models) == 1 else 'the models'} {few(models)}")
    if any(m.get("template") for m in missing):
        parts.append("its own template")
    return " and ".join(parts)


def screens(seen: dict) -> dict:
    """Check 9 from what `runner.screens` saw."""
    items, broken, mended = [], 0, 0
    again = [v["name"] for v in seen.get("views", []) if v["what"] == "rewritten"]
    if again:
        items.append(
            {"what": f"{len(again)} of your own views written the new way", "stops": False,
             "where": WHERE["view"],
             "detail": f"{few(again)}: Odoo changed how a list and a condition are written. "
             f"Nothing was left out. The old text is in a switched off view with the same name "
             'and "(before the upgrade)" behind it.'}
        )  # fmt: skip
    for v in seen.get("views", []):
        if v["what"] == "rewritten":
            continue
        why = WHY[v["why"]] if v["why"] in WHY else WHY["other"]
        if v["missing"]:
            why = f"it uses {missing_words(v['missing'])}, not in the new version"
        name = v["name"] + (f" (on {v['on']})" if v["on"] else "")
        if v["what"] == "broken":
            broken += 1
            items.append(item("view", name, f"This screen does not open: {why}.", stops=True))
        elif v["what"] == "adjusted":
            mended += 1
            what = f"Left out what no longer fits: {why}. The rest of it works."
            kept = f'The old text is in the switched off view "{v["name"]} (before the upgrade)".'
            items.append(item("view", name, f"{what} {kept}"))
        else:
            mended += 1
            kept = "Its text is still there, so it can be mended and switched on again."
            items.append(item("view", name, f"Switched off so the screen opens: {why}. {kept}"))
    for a in seen.get("actions", []):
        broken += 1
        items.append(
            item("menu", a["name"], f"It does not open: {WHY.get(a['why'], WHY['other'])}.", True)
        )
    for p in seen.get("pages", []):
        broken += 1
        who = "a visitor" if p["who"] == "visitor" else "a portal user"
        items.append(item("page", p["url"], f"Gives {who} an error.", stops=True))
    looked = seen.get("looked", {})
    detail = (
        f"{looked.get('views', 0)} screens, {looked.get('menus', 0)} menus and "
        f"{looked.get('pages', 0)} pages opened"
    )
    detail += f"; {broken} do not open" if broken else ""
    detail += f"; {len(again)} of your own views written the new way" if again else ""
    detail += f"; {mended} of your own views adjusted or switched off" if mended else ""
    if left := seen.get("not_looked"):
        detail += f"; not looked at: {few(left)}"
    ok = False if broken else (None if left else True)
    return {**check(9, "Every screen opens", ok, detail), "attention": items}


def set_up(cmp, seen: dict) -> dict:
    """Check 14: automations, filters, templates, reports, own fields and scheduled actions."""
    items = []
    for r in seen.get("refs", []):
        words = missing_words(r["missing"])
        items.append(
            item(r["kind"], r["name"], f"It uses {words}, not in the new version.",
                 stops=r["kind"] in STOPS)
        )  # fmt: skip
    gone = _gone(cmp)
    items += gone + _watched(cmp)
    stop = sum(i["stops"] for i in items)
    n = sum(v for k, v in seen.get("looked", {}).items() if "." in k)
    detail = f"{n} automations, filters, templates, reports, rules and own fields looked at"
    if items:
        detail += f"; {len(items)} need attention, {stop} of them do not work as they are"
    return {
        **check(14, "Automations, filters and templates", not stop, detail),
        "attention": items,
    }


def _own(table: str, model: str) -> str:
    return (
        f"NOT EXISTS (SELECT 1 FROM ir_model_data d JOIN ir_module_module m ON m.name = d.module "
        f"WHERE d.model = '{model}' AND d.res_id = t.id AND d.module <> 'studio_customization')"
    )


def _gone(cmp) -> list[dict]:
    """What a person made and is not in the result any more."""
    items = []
    for model, (table, kind, column) in CONFIG.items():
        if not cmp.both(table):
            continue
        # Through to_jsonb: an automation of 16.0 has its name on its server action.
        name = f"to_jsonb(t) -> '{column}'"
        rows = cmp.q(
            "ref",
            f"SELECT t.id, coalesce({name} ->> 'en_US', {name} #>> '{{}}') AS name "
            f"FROM {table} t WHERE {_own(table, model)}",
        )
        if not rows:
            continue
        left = {r["id"] for r in cmp.q("work", f"SELECT id FROM {table}")}
        if model == "ir.ui.view":  # what stood on Enterprise's screens is named with those
            left |= cmp.views_named()
        if model == "ir.actions.act_window":  # the list of a worksheet goes with its design
            left |= _of_worksheets(cmp)
        went = [r for r in rows if r["id"] not in left][:MOST]
        on = _on_enterprise(cmp, table) if went and table in ON_MODEL else {}
        for r in went:
            words = "You made this, and it is not in the new version."
            if model_name := on.get(r["id"]):
                words = (
                    f"You made this for {model_name}, which went with Enterprise: it does nothing "
                    "now. What it did is in the download of what did not come along, "
                    "data/ir_act_server.csv. Make it again in the open app."
                )
            items.append(item(kind, r["name"] or r["id"], words, stops=True))
    return items


def _on_enterprise(cmp, table: str) -> dict[int, str]:
    """{id: the model} of what stood on a model of Enterprise; strip.sql saves the text."""
    if not cmp.enterprise:
        return {}
    of = "to_jsonb(t) ->> 'model_id'"
    if table == "base_automation":  # 16.0 has the model on its server action
        of = (
            f"coalesce({of}, (SELECT a.model_id::text FROM ir_act_server a "
            "WHERE a.id::text = to_jsonb(t) ->> 'action_server_id'))"
        )
    sql = f"SELECT t.id, m.model FROM {table} t JOIN ir_model m ON m.id::text = {of}"
    gone = cmp.one_side("ref")
    return {r["id"]: r["model"] for r in cmp.q("ref", sql) if r["model"] in gone}


def _of_worksheets(cmp) -> set[int]:
    """The windows Enterprise made for the designs of its worksheets."""
    if not (designs := worksheets(cmp)):
        return set()
    names = ", ".join(f"'{m}'" for m in sorted(designs))
    sql = (
        "SELECT a.id FROM ir_act_window a JOIN worksheet_template t ON t.action_id = a.id "
        f"WHERE a.res_model IN ({names})"
    )
    return {r["id"] for r in cmp.q("ref", sql)}


def _watched(cmp) -> list[dict]:
    """An automation that waited for a change of a field that is gone: it now runs on every
    change, or never."""
    link = "base_automation_onchange_fields_rel"
    if not cmp.both("base_automation", link):
        return []
    sql = (
        "SELECT a.id, json_agg(f.name) AS fields, max(coalesce(to_jsonb(a.name) ->> 'en_US', "
        "to_jsonb(a.name) #>> '{}')) AS name, max(m.model) AS model FROM base_automation a "
        f"JOIN {link} l ON l.base_automation_id = a.id JOIN ir_model_fields f "
        "ON f.id = l.ir_model_fields_id JOIN ir_model m ON m.id = f.model_id "
        "WHERE a.active GROUP BY 1"
    )
    # 16.0 keeps an automation's name on its server action.
    if "name" not in {
        r["c"]
        for r in cmp.q(
            "ref",
            "SELECT column_name AS c FROM information_schema.columns "
            "WHERE table_name = 'base_automation'",
        )
    }:
        sql = sql.replace("to_jsonb(a.name)", "to_jsonb(s.name)").replace(
            f"JOIN {link}", f"JOIN ir_act_server s ON s.id = a.action_server_id JOIN {link}"
        )
    before = {r["id"]: r for r in cmp.q("ref", sql)}
    if not before:
        return []
    ids = ", ".join(map(str, before))
    now: dict[int, set] = {}
    for r in cmp.q(
        "work",
        f"SELECT l.base_automation_id AS id, f.name FROM {link} l JOIN ir_model_fields f "
        f"ON f.id = l.ir_model_fields_id WHERE l.base_automation_id IN ({ids})",
    ):
        now.setdefault(r["id"], set()).add(r["name"])
    items = []
    for i, r in before.items():
        lost = [f for f in r["fields"] if f not in now.get(i, set())]
        if lost:
            words = missing_words([{"model": r["model"], "field": f} for f in lost])
            what = "it now runs on every change" if not now.get(i) else "it no longer does"
            items.append(
                item("automation", r["name"], f"It waited for a change of {words}; {what}.", True)
            )
    return items
