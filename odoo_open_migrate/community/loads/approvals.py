"""Enterprise Approvals into Open Approvals (`pan_approvals`).

    approval_category            pan.approval.type, with its approvers, picture and numbers
    approval_request             pan.approval.request, with its state, history, files, activities
    approval_approver            pan.approval.approver: who was asked and what they said. A draft
                                 has none here: who its requester added is in Ask Also
    approval_product_line        pan.approval.line

approvals_purchase.py, after this one, links the lines to their vendors and orders.
It goes in with SQL: the app lets nobody write a state or an answer, and must not submit, number
or mail anything again. Somebody who still has to answer keeps the activity they had. When a
request was decided and when each answer was given had no column: the history says it, and
nothing is guessed here.
"""

import re
from collections import Counter, defaultdict

from psycopg2.extras import execute_values

TYPE, REQUEST = "pan.approval.type", "pan.approval.request"
STATES = {
    "new": "draft", "pending": "submitted", "approved": "approved", "refused": "refused",
    "cancel": "cancelled",
}  # fmt: skip
ANSWERS = {
    "new": "waiting", "waiting": "waiting", "pending": "pending", "approved": "approved",
    "refused": "refused", "cancel": "not_needed",
}  # fmt: skip
OPEN = ("waiting", "pending")
STRENGTH = ("not_needed", "waiting", "pending", "approved", "refused")
USES = ["date", "period", "quantity", "amount", "reference", "partner", "location"]
NEEDED = {"request_status", "category_id", "request_owner_id"}
LOG = ("create_uid", "create_date", "write_uid", "write_date")
# The columns of a type and a request that have a place, or need none.
KNOWN = """id company_id name description active sequence sequence_id sequence_code category_id
    automated_sequence approval_minimum approver_sequence approval_type manager_approval location
    requirer_document has_product has_payment_method partner_id request_owner_id reference reason
    request_status date date_start date_end date_confirmed quantity amount
    message_main_attachment_id create_uid create_date write_uid write_date"""

env = env(context={**env.context, "active_test": False})
cr = env.cr
count = Counter()
TABLES = {"request_status": "approval_request", "status": "approval_approver"}
odd = set()  # rows with a word we do not know: those are in the export too
NOTES = """
own|{} approval types let people approve a request of their own, as somebody did. Untick Own
 Requests on the type when that is not meant.
few|{} approval types ask for more approvals than they have approvers. Add approvers or lower the
 minimum, or nobody can submit.
payment|{} approval types showed a payment method. A request had no column for its value.
prefix|{} approval types share the prefix of their numbers with another one: two requests can get
 the same number. Give each its own.
sequence|{} approval types lost the counter of their numbers. It goes on after the highest number
 found.
word|{} settings or states of approvals had a value we do not know. Here they are as if
 empty, the old ones are in the export.
no type|{} requests have no approval type any more. They are in the export only.
no user|{} requests have no requester any more. OdooBot stands there.
no approver|{} approvers of requests or types are no user any more. They are left out, the history
 names them.
twice|{} approvers were on a request or type twice. The answer that counts most stays.
stuck|{} submitted requests have nobody left who can answer. Use Back to
 Draft or Cancel on them.
loose line|{} products belong to no request. They are in the export only.
no product|{} lines name a product that is not there any more. Their description stays.
archived|{} requests were archived. Requests have no archive here: they are in the list.
starter|The {} approval types that come with the app are archived: yours are there.
officer|{} people who could see all requests are Officer here, or Manager.
"""


def insert(table, rows):
    """Rows (dicts with the same keys) with new ids, in order. The new ids."""
    if not rows:
        return []
    cr.execute(
        "SELECT nextval(pg_get_serial_sequence(%s, 'id')) FROM generate_series(1, %s)",
        (table, len(rows)),
    )
    ids = [i for (i,) in cr.fetchall()]
    names = list(rows[0])
    execute_values(
        cr._obj,
        f'INSERT INTO "{table}" (id, {", ".join(names)}) VALUES %s',
        [(i, *(row[n] for n in names)) for i, row in zip(ids, rows, strict=True)],
        page_size=1000,
    )
    return ids


def link(model, field, pairs):
    """Rows of a many2many, in the table and columns the field has."""
    f = env[model]._fields[field]
    execute_values(
        cr._obj,
        f'INSERT INTO "{f.relation}" ({f.column1}, {f.column2}) VALUES %s ON CONFLICT DO NOTHING',
        sorted(set(pairs)),
        page_size=1000,
    )


def known(row, name, words, other=None):
    """What a word is here. None and a word we do not know give `other`."""
    word = row.get(name)
    if word and word not in words:
        count["word"] += 1
        odd.add((TABLES.get(name, "approval_category"), row["id"]))
    return words.get(word, other)


def carried(table, ids):
    kept.carried(table, [i for i in ids if (table, i) not in odd])


def people(*tables):
    """The users that are here, of everybody these rows name."""
    names = ("user_id", "request_owner_id", "create_uid", "write_uid")
    return kept.alive("res.users", {r.get(n) for t in tables for r in t for n in names})


def log(row):
    values = {name: row.get(name) for name in LOG}
    for name in ("create_uid", "write_uid"):
        values[name] = values[name] if values[name] in users else None
    return values


def in_order(rows):
    """By their place; one without a place comes last, as in Odoo."""
    return sorted(rows, key=lambda r: (r.get("sequence") is None, r.get("sequence"), r["id"]))


def one_each(rows):
    """Approvers that are here, each once, in their order: the strongest answer stays."""
    found = {}
    for row in in_order(rows):
        if row["user_id"] not in users:
            count["no approver"] += 1
            continue
        row = {**row, "state": known(row, "status", ANSWERS, "waiting")}
        first = found.setdefault(row["user_id"], row)
        if first is not row:
            count["twice"] += 1
            first["state"] = max(first["state"], row["state"], key=STRENGTH.index)
            first["required"] = first.get("required") or row.get("required")
    return list(found.values())


def grouped(rows, name):
    found = defaultdict(list)
    for row in rows:
        found[row[name]].append(row)
    return found


def numbers(row):
    """(prefix, id of the counter) of a type that numbers its requests, else (None, None)."""
    if not row.get("automated_sequence"):
        return None, None
    old = env["ir.sequence"].browse(kept.alive("ir.sequence", {row.get("sequence_id")}))
    prefix = (old.prefix or row.get("sequence_code")) if old else row.get("sequence_code")
    if not prefix:
        return None, None
    if not old:
        count["sequence"] += 1
        names = (number_of(r.get("name"), prefix) for r in requests_of[row["id"]])
        old = env["ir.sequence"].create(
            {
                "name": f"Approvals: {kept.text(row['name'])}",
                "code": "pan.approval.type",
                "prefix": prefix,
                "padding": 4,
                "company_id": False,
                "number_next": 1 + max((n for n in names if n), default=0),
            }
        )
        kept.made("ir.sequence", old.ids, "numbers of an approval type")
    return prefix, old.id


def number_of(name, prefix):
    """The number in a subject that is nothing but the number of the request."""
    found = re.fullmatch(re.escape(prefix) + r"(\d+)", name or "")
    return found and int(found[1])


def load_types():
    companies = kept.alive("res.company", {c.get("company_id") for c in kinds.values()})
    rows, approvers = [], []
    for old, kind in kinds.items():
        lines = one_each(type_approvers[old])
        manager = known(kind, "manager_approval", {"approver": "optional", "required": "required"})
        named = len(lines) + bool(manager)
        kind["prefix"], kind["counter"] = numbers(kind)
        minimum = max(kind.get("approval_minimum") or 1, 1)
        count["few"] += 0 < named < minimum
        count["payment"] += kind.get("has_payment_method") in ("required", "optional")
        same = {"required": "required", "optional": "optional", "no": "no"}
        files = known(kind, "requirer_document", same, "optional")
        # The words in every language are written after this, by the ORM.
        rows.append(
            {
                "name": '{"en_US": "-"}',
                "sequence": 10 if kind.get("sequence") is None else kind["sequence"],
                "active": kind.get("active") is not False,
                "company_id": kind["company_id"] if kind.get("company_id") in companies else None,
                **{f"use_{use}": known(kind, f"has_{use}", same, "no") for use in USES},
                "use_products": known(kind, "has_product", same, "no"),
                "use_files": files,
                "use_manager": manager or "no",
                # The requester could always add somebody.
                "choose_approvers": "optional" if named else "required",
                "minimum": minimum,
                "in_order": bool(kind.get("approver_sequence")),
                "allow_own": old in own,
                **log(kind),
            }
        )
        approvers.append(lines)
    ids = dict(zip(kinds, insert("pan_approval_type", rows), strict=True))
    lines = [
        {
            "type_id": ids[old],
            "user_id": line["user_id"],
            "sequence": n,
            "required": bool(line.get("required")),
            **log(line),
        }
        for old, found in zip(kinds, approvers, strict=True)
        for n, line in enumerate(found, 1)
    ]
    insert("pan_approval_type_approver", lines)
    env.invalidate_all()
    count["own"] = len(own)
    prefixes = Counter(kind["prefix"] for kind in kinds.values() if kind["prefix"])
    count["prefix"] = sum(n for n in prefixes.values() if n > 1)
    quiet = env[TYPE].with_context(tracking_disable=True)
    for old, new in ids.items():
        for name in ("name", "description"):
            value = kinds[old].get(name)
            if isinstance(value, dict | str) and value:
                record = quiet.browse(new)
                record[name] = kept.text(value)
                kept.translate(record, name, value)
        if quiet.browse(new).name == "-":
            quiet.browse(new).name = f"Approval Type {old}"
    env.flush_all()
    # After the names: the app writes a type's name on its counter, and that stays as it was.
    cr.executemany(
        "UPDATE pan_approval_type SET number_prefix = %s, sequence_id = %s WHERE id = %s",
        [(kinds[old]["prefix"], kinds[old]["counter"], new) for old, new in ids.items()],
    )
    kept.chatter("approval.category", TYPE, ids)
    carried("approval_category", ids)
    carried("approval_category_approver", [r["id"] for old in ids for r in type_approvers[old]])
    return ids


def first(here, *ids):
    return next((i for i in ids if i in here), None)


def makers(row):
    return {row.get("request_owner_id"), row.get("create_uid")} - {None}


def rules_of(row, kind, asked, state):
    """The minimum, the order and own requests, as they are for this request."""
    said = Counter(a["state"] for a in asked)
    # Never more than there are people, or than did: the type may have changed since.
    minimum = min(max(kind.get("approval_minimum") or 1, 1), len(asked) or 1)
    if state == "approved" and said["approved"]:
        minimum = min(minimum, said["approved"])
    turns = bool(kind.get("approver_sequence"))
    if state == "submitted" and said["pending"] + said["waiting"] > 1:
        turns = said["pending"] == 1 and bool(said["waiting"])
    return minimum, turns, any(a["user_id"] in makers(row) for a in asked)


def load_requests(types):
    requests = [r for r in all_requests if r.get("category_id") in types]  # by id: newest last
    count["no type"] = len(all_requests) - len(requests)
    count["archived"] = sum(r.get("active") is False for r in requests)
    companies = {c.id: c for c in env["res.company"].search([])}
    partners = kept.alive("res.partner", {r.get("partner_id") for r in requests})
    names = {new: env[TYPE].browse(new).name for new in types.values()}
    rows, lines_of = [], {}
    for row in requests:
        kind, new_type = kinds[row["category_id"]], types[row["category_id"]]
        asked = one_each(approvers_of[row["id"]])
        state = known(row, "request_status", STATES, "draft")
        minimum, turns, allow_own = rules_of(row, kind, asked, state)
        if state not in ("draft", "submitted"):
            for line in asked:
                line["state"] = "not_needed" if line["state"] in OPEN else line["state"]
        elif state == "submitted":
            count["stuck"] += not any(a["state"] == "pending" for a in asked)
        lines_of[row["id"]] = asked
        owner = first(users, row.get("request_owner_id"), row.get("create_uid"))
        count["no user"] += owner is None
        company = first(companies, row.get("company_id"), kind.get("company_id"), *companies)
        is_number = kind["prefix"] and number_of(row.get("name"), kind["prefix"]) is not None
        sent = state != "draft"
        rows.append(
            {
                "name": names[new_type] if is_number or not row.get("name") else row["name"],
                "number": row["name"] if is_number else None,
                "type_id": new_type,
                "user_id": owner or 1,
                "company_id": company,
                "currency_id": companies[company].currency_id.id,
                "state": state,
                **{n: row.get(n) for n in ("date", "date_start", "date_end", "amount", "quantity")},
                **{n: row.get(n) for n in ("reference", "location", "reason")},
                "partner_id": row["partner_id"] if row.get("partner_id") in partners else None,
                "submit_date": row.get("date_confirmed"),
                "submit_round": int(sent),
                "minimum": minimum if sent else 0,
                "in_order": sent and turns,
                "allow_own": sent and allow_own,
                **log(row),
            }
        )
    ids = dict(zip((r["id"] for r in requests), insert("pan_approval_request", rows), strict=True))
    state = {r["id"]: vals["state"] for r, vals in zip(requests, rows, strict=True)}
    insert(
        "pan_approval_approver",
        [
            {
                "request_id": ids[old],
                "user_id": a["user_id"],
                "sequence": n,
                "required": bool(a.get("required")),
                "counts": True,
                "state": a["state"],
                **log(a),
            }
            for old, asked in lines_of.items()
            if state[old] != "draft"
            for n, a in enumerate(asked, 1)
        ],
    )
    env.invalidate_all()
    choose(requests, ids, state, lines_of)
    carried("approval_request", ids)
    carried("approval_approver", [r["id"] for old in ids for r in approvers_of.get(old, ())])
    return ids, state


def choose(requests, ids, state, lines_of):
    """Who the requester added goes in Ask Also, or in Optional Approvers when not required: of a
    draft, and where the type names nobody."""
    chosen = []
    for row in requests:
        old, category = row["id"], row["category_id"]
        by_type = {a["user_id"] for a in type_approvers[category]}
        manager = kinds[category].get("manager_approval")
        if state[old] != "draft" and (by_type or manager):
            continue
        if manager and lines_of[old]:
            by_type |= set(env[REQUEST].browse(ids[old])._manager().ids)
        chosen += [(ids[old], a) for a in lines_of[old] if a["user_id"] not in by_type]
    for name, required in (("chosen_user_ids", True), ("optional_user_ids", False)):
        asked = [(i, a["user_id"]) for i, a in chosen if bool(a.get("required")) == required]
        link(REQUEST, name, asked)


def load_lines(ids):
    rows = kept.rows("approval_product_line")
    mine = [r for r in rows if r.get("approval_request_id") in ids]
    count["loose line"] = len(rows) - len(mine)
    products = kept.alive("product.product", {r.get("product_id") for r in mine})
    units = kept.alive("uom.uom", {r.get("product_uom_id") for r in mine})
    vals_list = []
    for row in mine:
        product = row["product_id"] if row.get("product_id") in products else None
        count["no product"] += bool(row.get("product_id")) and not product
        name, unit = row.get("description"), row.get("product_uom_id")
        if product and not (name and unit in units):
            record = env["product.product"].browse(product)
            name, unit = name or record.display_name, unit if unit in units else record.uom_id.id
        vals_list.append(
            {
                "request_id": ids[row["approval_request_id"]],
                "sequence": 10,
                "product_id": product,
                "name": name,
                "quantity": row.get("quantity") or 0,
                "uom_id": unit if unit in units or product else None,
                **log(row),
            }
        )
    new = insert("pan_approval_line", vals_list)
    lines = dict(zip((r["id"] for r in mine), new, strict=True))
    kept.moved("approval.product.line", "pan.approval.line", lines)
    carried("approval_product_line", lines)


def keep_activities(ids):
    """Who has to answer keeps the activity that asked it, now of this app: without one the next
    answer would make a new one and send a mail. Enterprise's own type of activity is gone."""
    ours = env.ref("pan_approvals.mail_activity_type_approval").id
    rows = [
        r for r in kept.rows("mail_activity")
        if r["res_model"] == "approval.request" and r["res_id"] in ids
    ]  # fmt: skip
    types = kept.activity_types({r["activity_type_id"] for r in rows})
    lost = [r["id"] for r in rows if r["activity_type_id"] and r["activity_type_id"] not in types]
    cr.execute(
        """UPDATE mail_activity SET activity_type_id = %s, automated = true WHERE id IN (
             SELECT min(m.id) FROM mail_activity m
               JOIN pan_approval_request r ON r.id = m.res_id AND r.state = 'submitted'
               JOIN pan_approval_approver a ON a.request_id = r.id AND a.user_id = m.user_id
                AND a.state = 'pending'
              WHERE m.id = ANY(%s) AND m.active IS NOT FALSE GROUP BY m.res_id, m.user_id)""",
        (ours, lost),
    )
    cr.execute(
        """INSERT INTO mail_activity (res_model, res_model_id, res_id, res_name, user_id, active,
                  activity_type_id, automated, date_deadline, create_uid, write_uid, create_date,
                  write_date)
           SELECT %s, %s, r.id, r.name, a.user_id, true, %s, true,
                  coalesce(r.submit_date, r.create_date, now())::date, 1, 1, now(), now()
             FROM pan_approval_request r JOIN pan_approval_approver a ON a.request_id = r.id
            WHERE r.state = 'submitted' AND a.state = 'pending' AND r.id = ANY(%s)
              AND NOT EXISTS (SELECT 1 FROM mail_activity m WHERE m.res_model = %s
                    AND m.res_id = r.id AND m.user_id = a.user_id AND m.activity_type_id = %s)
           RETURNING id""",
        (REQUEST, env["ir.model"]._get_id(REQUEST), ours, list(ids.values()), REQUEST, ours),
    )
    kept.made("mail.activity", [i for (i,) in cr.fetchall()], "who still has to approve")


def keep_files(ids):
    """What was sent in is proof: every file on a request is one of its Files."""
    cr.execute(
        "SELECT res_id, id FROM ir_attachment "
        "WHERE res_model = %s AND res_id = ANY(%s) AND res_field IS NULL",
        (REQUEST, list(ids.values())),
    )
    link(REQUEST, "file_ids", cr.fetchall())


def access():
    had = defaultdict(set)
    for row in kept.rows("res_groups_users_rel", order="uid"):
        had[row["group_name"]].add(row["uid"])
    boss = had["approvals.group_approval_manager"]
    for name, uids in (("manager", boss), ("officer", had["approvals.group_approval_user"] - boss)):
        group = env.ref(f"pan_approvals.group_pan_approvals_{name}")
        found = env["res.users"].browse(sorted(kept.alive("res.users", uids)))
        found = found.filtered(lambda u, group=group: not u.share and group not in u.all_group_ids)
        group.write({"user_ids": [(4, u.id) for u in found]})
        count["officer"] += len(found)


cr.execute(f"SELECT 1 FROM {kept.SCHEMA}.moved WHERE model = 'approval.category' LIMIT 1")
done = cr.fetchall()
if not done and kept.has("approval_request") and NEEDED - kept.columns("approval_request"):
    kept.note(
        "Approvals: this version keeps the status of a request in another way than we know. "
        "All of it is in the export only."
    )
elif not done and kept.has("approval_category"):
    kinds = {row["id"]: row for row in kept.rows("approval_category")}
    rows_of_types = kept.rows("approval_category_approver")
    all_requests, all_approvers = kept.rows("approval_request"), kept.rows("approval_approver")
    users = people(kinds.values(), rows_of_types, all_requests, all_approvers)
    users |= people(kept.rows("approval_product_line"))
    type_approvers = grouped(rows_of_types, "category_id")
    requests_of = grouped(all_requests, "category_id")
    approvers_of = grouped(all_approvers, "request_id")
    own = {
        row["category_id"] for row in all_requests
        if row.get("category_id") in kinds
        and any(a["user_id"] in makers(row) and a["user_id"] in users
                and a.get("status") in ("pending", "approved") for a in approvers_of[row["id"]])
    }  # fmt: skip
    starters = env["ir.model.data"].search([("module", "=", "pan_approvals"), ("model", "=", TYPE)])
    starters = env[TYPE].browse(starters.mapped("res_id")).exists()
    types = load_types()
    if types:
        starters.with_context(tracking_disable=True).active = False
        count["starter"] = len(starters)
    requests, states = load_requests(types)
    load_lines(requests)
    kept.chatter("approval.request", REQUEST, requests)
    keep_activities(requests)
    keep_files(requests)
    access()
    known = KNOWN.split() + [f"has_{use}" for use in USES]
    kept.unplaced("approval_category", known, "Approvals: an approval type")
    kept.unplaced("approval_request", known, "Approvals: a request")
    env.invalidate_all()
    for entry in NOTES.replace("\n ", " ").strip().splitlines():
        key, text = entry.split("|")
        if count[key]:
            kept.note(f"Approvals: {text.format(count[key])}")
