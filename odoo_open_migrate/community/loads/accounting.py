"""Enterprise Accounting into Open Accounting (`pan_accounting`), part 1: assets.

Entries, payments, bank statements and reconciliations are Community's own and stay as they
are. This script gives the assets around them a place; `payments.py` does follow-up, batch
payments and budgets. What goes where:

    account_asset, state model   account.asset.profile
    account_asset                account.asset, with one line per depreciation entry. The posted
                                 entries become its posted lines, so nothing is booked again
    account_asset_group          account.asset.group
    depreciation still to come   Enterprise keeps draft entries that post themselves, OCA keeps
                                 lines that become an entry on their date. The draft entries
                                 become such lines, with the same date and amount, and go
    account_fiscal_year          account.fiscal.year

No posted entry is written, except the link from its items to the asset. Not carried, each
said in the report when the backup had it: loans, automatic transfers, the link of a deferral
to its bill (the entries of all three stay), pausing an asset (it waits without a plan), and
the parent of a value increase (it is named in the notes of the asset).
"""

from collections import defaultdict
from datetime import timedelta

from odoo import Command, fields
from psycopg2.extras import execute_values

quiet = "tracking_disable mail_create_nosubscribe mail_create_nolog mail_notrack no_reset_password"
quiet += " mail_auto_subscribe_no_notify"
env = env(context={**env.context, "active_test": False, **dict.fromkeys(quiet.split(), True)})
cr = env.cr
TODAY = fields.Date.context_today(env.user)


def select(table, where="TRUE", order="id"):
    """Kept rows of a table as large as Community's journal items: only the ones needed."""
    if not kept.has(table):
        return []
    cr.execute(f"SELECT * FROM {kept._from(table)} WHERE {where} ORDER BY {order}")
    names = [c.name for c in cr.description]
    return [dict(zip(names, row, strict=True)) for row in cr.fetchall()]


def todo(table, rows=None):
    """The rows an earlier run did not carry."""
    cr.execute("SELECT id FROM oom_enterprise.carried WHERE name = %s", (table,))
    done = {i for (i,) in cr.fetchall()}
    return [r for r in (kept.rows(table) if rows is None else rows) if r["id"] not in done]


def linked(table, first):
    """A many2many as {id in the column that starts with `first`: [ids of the other]}."""
    names = sorted(c for c in kept.columns(table) if c.endswith("_id"))
    left = next((c for c in names if c.startswith(first)), None)
    right = next((c for c in names if c != left), None)
    return kept.pairs(table, left, right) if left and right else {}


def batches(rows, size=500):
    return (rows[i : i + size] for i in range(0, len(rows), size))


companies = kept.alive("res.company", env["res.company"].search([]).ids)
root = env["res.company"].browse(min(companies))


def company_of(row):
    return row["company_id"] if row.get("company_id") in companies else root.id


# Assets ---------------------------------------------------------------------------------------

METHOD = {"degressive": "degressive", "degressive_then_linear": "degr-linear"}


def schedule(row):
    """How the asset depreciates, in OCA's words."""
    number, monthly = row.get("method_number") or 1, str(row.get("method_period")) != "12"
    method = METHOD.get(row.get("method"), "linear")
    vals = {
        "method": method,
        "method_progress_factor": row.get("method_progress_factor") or 0.3,
        "method_number": number,
        "method_time": "year",
        "method_period": "month" if monthly else "year",
        "prorata": row.get("prorata_computation_type", row.get("prorata")) not in ("none", False),
        "days_calc": row.get("prorata_computation_type") == "daily_computation",
    }
    if monthly and (method == "degr-linear" or number % 12 == 0):
        vals["method_number"] = -(-number // 12)
    elif monthly:
        vals |= {"method_time": "number", "prorata": True}
    return vals


ACCOUNTS = ("account_asset_id", "account_depreciation_id", "account_depreciation_expense_id")


class Profiles:
    """OCA's assets take their accounts and journal from a profile. An Enterprise asset has
    them itself: it gets the profile of its model when they are the same, else one of its own
    kind that is made once."""

    def __init__(self, rows):
        self.accounts = kept.alive("account.account", {r.get(c) for r in rows for c in ACCOUNTS})
        self.journals = kept.alive("account.journal", {r.get("journal_id") for r in rows})
        self.found, self.other, self.made = {}, {}, []

    def key(self, row):
        three = [row.get(c) if row.get(c) in self.accounts else None for c in ACCOUNTS]
        some = next((a for a in three if a), None)
        if not some:
            return None
        company, journal = company_of(row), row.get("journal_id")
        if journal not in self.journals:
            if company not in self.other:
                domain = [("type", "=", "general"), ("company_id", "=", company)]
                self.other[company] = env["account.journal"].search(domain, limit=1).id
            journal = self.other[company]
        # an asset without an account of its own is kept on its depreciation account
        three = [three[0] or three[1] or some, three[1] or three[0] or some, three[2] or some]
        return (company, *three, journal) if journal else None

    def make(self, row, key, name, **more):
        company, asset, depreciation, expense, journal = key
        vals = {
            "name": name,
            "company_id": company,
            "account_asset_id": asset,
            "account_depreciation_id": depreciation,
            "account_expense_depreciation_id": expense,
            "journal_id": journal,
            **schedule(row),
            **more,
        }
        profile = env["account.asset.profile"].with_company(company).create(vals)
        self.made.append(profile.id)
        return profile

    def of(self, row, models):
        key = self.key(row)
        if not key:
            return None
        model = models.get(row.get("model_id"))
        if model and model[0] == key:
            return model[1]
        if key not in self.found:
            account = env["account.account"].with_company(key[0]).browse(key[1])
            self.found[key] = self.make(row, key, account.name).id
        return self.found[key]


def load_models(rows, profiles):
    """Asset models. Creating one makes it the default of its account, which would turn the
    next bill into an asset: only an account that did that before keeps it."""
    options = {r["id"]: r for r in select("account_account")}
    chosen = linked("account_account_account_asset_rel", "account_account")
    models, done = {}, []
    for row in rows:
        key = profiles.key(row)
        if not key:
            continue
        percent = row.get("salvage_value_pct")
        more = {"salvage_type": "percent", "salvage_value": percent * 100} if percent else {}
        more["active"] = row.get("active") is not False
        profile = profiles.make(row, key, kept.text(row["name"]) or "/", **more)
        kept.stamp(profile, [row])
        models[row["id"]] = (key, profile.id)
        done.append(row["id"])
    if len(done) < len(rows):
        kept.note(f"Asset models without any account: {len(rows) - len(done)} not carried.")
    kept.carried("account_asset", done)
    kept.moved("account.asset", "account.asset.profile", {i: models[i][1] for i in done})
    automatic = {}
    for account, row in options.items():
        first = next((m for m in chosen.get(account, [row.get("asset_model")]) if m in models), 0)
        if first and row.get("create_asset") in ("draft", "validate"):
            automatic[account] = profile = env["account.asset.profile"].browse(models[first][1])
            profile.open_asset = row["create_asset"] == "validate"
            profile.asset_product_item = bool(row.get("multiple_assets_per_line"))
    return models, automatic


def set_defaults(automatic, profiles):
    for profile in env["account.asset.profile"].browse(profiles.made):
        account = profile.account_asset_id.with_company(profile.company_id)
        account.asset_profile_id = automatic.get(account.id, False)


def load_assets():
    rows = todo("account_asset")
    if not rows:
        return
    profiles = Profiles(rows)
    models, automatic = load_models([r for r in rows if r["state"] == "model"], profiles)
    rows = [r for r in rows if r["state"] != "model"]
    groups = {}
    for row in todo("account_asset_group"):
        vals = {"name": kept.text(row["name"])[:64], "company_id": company_of(row)}
        groups[row["id"]] = env["account.asset.group"].create(vals).id
    kept.moved("account.asset.group", "account.asset.group", groups)
    kept.carried("account_asset_group", list(groups))

    moves = defaultdict(list)
    kept_moves = select("account_move", "asset_id IS NOT NULL")
    ids = tuple(m["id"] for m in kept_moves) or (0,)
    cr.execute("SELECT id, state, date FROM account_move WHERE id IN %s", (ids,))
    now = {i: (state, date) for i, state, date in cr.fetchall()}
    for move in kept_moves:
        if move["id"] in now and now[move["id"]][0] != "cancel":
            move["state"], move["date"] = now[move["id"]]
            moves[move["asset_id"]].append(move)
    book = booked([m["id"] for some in moves.values() for m in some])

    names = {r["id"]: r["name"] for r in rows}
    new, lines, drop, done = {}, [], [], []
    for some in batches(rows, 200):
        make = []
        for row in some:
            profile = profiles.of(row, models)
            if profile:
                make.append((row, asset_vals(row, profile, groups, names, moves[row["id"]])))
        created = env["account.asset"].create([vals for _row, vals in make])
        kept.stamp(created, [row for row, _vals in make])
        for asset, (row, vals) in zip(created, make, strict=True):
            new[row["id"]] = asset.id
            done.append(row["id"])
            some_lines, some_drop = depreciation(row, asset, vals, moves[row["id"]], book)
            lines += some_lines
            drop += some_drop
    if len(done) < len(rows):
        kept.note(f"Assets without any account: {len(rows) - len(done)} not carried.")
    kept.moved("account.move", "account.asset.line", insert_lines(lines))
    link_items(new, moves)
    set_defaults(automatic, profiles)
    for some in batches(drop):
        drafts = env["account.move"].browse(some)
        drafts.with_context(force_delete=True, unlink_from_asset=True).unlink()
    kept.chatter("account.asset", "account.asset", new)
    kept.carried("account_asset", done)
    kept.carried("account_move", [m["id"] for a in new for m in moves[a]])
    compare(rows, new)
    say_what_is_locked(new)
    env.ref("account_asset_management.ir_cron_assets_generator").sudo().active = True


def say_what_is_locked(new):
    """The nightly job passes over these: a locked period stays as it is."""
    waiting = env["account.asset.line"].search([
        ("asset_id", "in", list(new.values())), ("type", "=", "depreciate"),
        ("init_entry", "=", False), ("move_check", "=", False), ("line_date", "<=", TODAY),
    ])  # fmt: skip
    locked = sum(
        bool(x.company_id._get_violated_lock_dates(
            x.line_date, False, x.asset_id.profile_id.journal_id))
        for x in waiting
    )  # fmt: skip
    if locked:
        kept.note(f"Depreciation in a locked period: {locked} lines are not posted. Open the "
                  "period, or post them from the asset on the first open day.")  # fmt: skip


def booked(ids):
    """{(entry, account): credit less debit}, for entries without a depreciation value."""
    out = {}
    for some in batches(ids, 10000):
        cr.execute(
            "SELECT move_id, account_id, -sum(balance) FROM account_move_line "
            "WHERE move_id IN %s GROUP BY move_id, account_id",
            (tuple(some),),
        )
        out |= {(move, account): amount for move, account, amount in cr.fetchall()}
    return out


def asset_vals(row, profile, groups, names, moves):
    start = row.get("acquisition_date") or row.get("prorata_date")
    if row.get("prorata_computation_type") not in (None, "none"):
        start = row.get("prorata_date") or start
    start = start or min((m["date"] for m in moves), default=TODAY)
    note = ""
    if row.get("parent_id") in names:
        note = f"Increase of the value of: {kept.text(names[row['parent_id']])}"
    return {
        "name": kept.text(row["name"]) or "/",
        "profile_id": profile,
        "company_id": company_of(row),
        "purchase_value": row.get("original_value") or 0.0,
        "salvage_value": row.get("salvage_value") or 0.0,
        "date_start": start,
        "active": row.get("active") is not False and row["state"] != "cancelled",
        "analytic_distribution": row.get("analytic_distribution") or False,
        "group_ids": [Command.set([groups[g] for g in [row.get("asset_group_id")] if g in groups])],
        "note": note,
        **schedule(row),
    }


def depreciation(row, asset, vals, moves, book):
    """The asset's lines, as rows for `insert_lines` with {row: the draft entry it replaces},
    and the draft entries that go."""
    money = asset.company_id.currency_id.round
    base = money(vals["purchase_value"] - vals["salvage_value"])
    key = asset.profile_id.account_depreciation_id.id
    posted, planned, removal, drop = [], [], [], []
    for move in sorted(moves, key=lambda m: (m["date"], m["id"])):
        kind = move.get("asset_move_type") or "depreciation"
        amount = move.get("depreciation_value")
        amount = book.get((move["id"], key), 0.0) if amount is None else amount
        if kind in ("sale", "disposal"):
            removal += [move] if move["state"] == "posted" else []
        elif kind in ("depreciation", "negative_revaluation"):
            line = [money(float(amount)), move["date"], move["id"], move.get("asset_number_days")]
            if move["state"] == "posted":
                posted.append(line)
            else:
                planned.append([*line[:2], None, line[3]])
                drop.append(move["id"])
    out, before = [], money(row.get("already_depreciated_amount_import") or 0.0)
    if before:
        first = min((p[1] for p in posted + planned), default=vals["date_start"])
        out.append([before, max(first - timedelta(days=1), vals["date_start"]), None, 0, True])
    state = {"draft": "draft", "cancelled": "draft", "close": "close"}.get(row["state"], "open")
    left = money(base - before - sum(p[0] for p in posted))
    if row["state"] in ("paused", "close", "cancelled"):
        planned = []  # nothing is booked on a paused or closed asset
    first = len(out) + len(posted)
    became = {first + n: move for n, (_line, move) in enumerate(zip(planned, drop, strict=False))}
    rows = [(*line, "depreciate") for line in out]
    rows += [(*line, False, "depreciate") for line in posted + planned]
    if row["state"] == "close" and (left or removal):
        # sold or scrapped: what was left was written off with the last entry
        date = row.get("disposal_date") or (removal[-1]["date"] if removal else TODAY)
        move = removal[-1]["id"] if removal else None
        rows.append((left, date, move, 0, not move, "remove"))
        state = "removed"
        cr.execute("UPDATE account_asset SET date_remove = %s WHERE id = %s", (date, asset.id))
    if row["state"] == "paused":
        kept.note("Paused assets are running without planned depreciation: press Compute on "
                  "the asset to go on.")  # fmt: skip
    cr.execute("UPDATE account_asset SET state = %s WHERE id = %s", (state, asset.id))
    return [(asset, base, rows, became)], drop


def insert_lines(assets):
    """With SQL: OCA works an asset's lines out again for each line that is created.
    {draft entry: the line it became}."""
    count = sum(len(rows) for _asset, _base, rows, _became in assets)
    drafts = {}
    if not count:
        return drafts
    cr.execute("SELECT nextval('account_asset_line_id_seq') FROM generate_series(1, %s)", (count,))
    ids, values = iter([i for (i,) in cr.fetchall()]), []
    for asset, base, rows, became in assets:
        gone, previous = 0.0, None
        for number, (amount, date, move, days, init, kind) in enumerate(rows, 1):
            line = next(ids)
            if number - 1 in became:
                drafts[became[number - 1]] = line
            depreciates = kind == "depreciate"
            left = base - gone - amount if depreciates else 0.0
            values.append((
                line, asset.id, f"{asset.id}/{number}", previous, amount, date, days or 0, move,
                bool(move), init, kind, left, gone if depreciates else 0.0, asset.company_id.id,
                asset.company_id.currency_id.id, env.uid, env.uid, TODAY, TODAY,
            ))  # fmt: skip
            gone, previous = gone + amount, line
    execute_values(
        cr,
        "INSERT INTO account_asset_line (id, asset_id, name, previous_id, amount, line_date, "
        "line_days, move_id, move_check, init_entry, type, remaining_value, depreciated_value, "
        "company_id, currency_id, create_uid, write_uid, create_date, write_date) VALUES %s",
        values,
        page_size=1000,
    )
    env.invalidate_all()
    assets = env["account.asset"].browse([asset.id for asset, *_rest in assets])
    for name in ("value_residual", "value_depreciated"):
        env.add_to_compute(assets._fields[name], assets)
    env.flush_all()
    return drafts


def link_items(new, moves):
    """The items of the asset's entries and of its bill point at the asset, as OCA wants."""
    pairs = [(new[a], m["id"]) for a in new for m in moves[a] if m["state"] == "posted"]
    link = (
        "UPDATE account_move_line l SET asset_id = v.asset, asset_profile_id = a.profile_id "
        "FROM (VALUES %s) v (asset, item) JOIN account_asset a ON a.id = v.asset WHERE "
    )
    if pairs:
        execute_values(cr, link + "l.move_id = v.item", pairs)
    bills = linked("asset_move_line_rel", "asset")
    pairs = [(new[a], line) for a, some in bills.items() if a in new for line in some]
    if pairs:
        execute_values(cr, link + "l.id = v.item", pairs)
    env.invalidate_all()


def compare(rows, new):
    """The book value the backup had, next to what the entries leave."""
    children = defaultdict(float)
    for row in rows:
        children[row.get("parent_id")] += float(row.get("book_value") or 0)
    other = 0
    for row in rows:
        if row["id"] in new and row["state"] in ("open", "paused") and "book_value" in row:
            asset = env["account.asset"].browse(new[row["id"]])
            old = float(row["book_value"] or 0) - children[row["id"]]
            value = asset.value_residual + asset.salvage_value
            other += bool(asset.currency_id.compare_amounts(old, value))
    if other:
        kept.note(f"Assets whose book value differs from their posted entries: {other}. "
                  "The entries were followed.")  # fmt: skip


# The rest --------------------------------------------------------------------------------------


def load_fiscal_years():
    rows = todo("account_fiscal_year")
    for row in rows:
        vals = {n: row[n] for n in ("name", "date_from", "date_to")}
        year = env["account.fiscal.year"].create({**vals, "company_id": company_of(row)})
        kept.stamp(year, [row])
    kept.carried("account_fiscal_year", [r["id"] for r in rows])


STAYS = {
    "account_loan": "Loans: {} not carried. The entries they made are there, and a draft entry "
    "still posts itself on its date.",
    "account_transfer_model": "Automatic transfers: {} not carried. Their entries are there.",
    "account_move_deferred_rel": "Deferred entries: {} are there, and post on their date, but the "
    "bill or invoice no longer lists them.",
}


def say_what_stays():
    for table, text in STAYS.items():
        if kept.has(table):
            cr.execute(f"SELECT count(*) FROM {kept._from(table)}")
            count = cr.fetchone()[0]
            if count:
                kept.note(text.format(count))


load_assets()
load_fiscal_years()
say_what_stays()
