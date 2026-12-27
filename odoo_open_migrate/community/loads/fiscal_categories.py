"""Enterprise's fiscal categories into Open Accounting's (`pan_accounting_fiscal_category`).

    the category       pan.fiscal.category, one per company that uses it
    its accounts       the accounts of that category. Enterprise has the category on the account
    its rates          pan.fiscal.rate, a percentage from a day on

Up to 18.0 a rate belongs to the category (they are called disallowed expenses there), in 19.0 to
the account. Open Accounting has it on the category. So a category whose accounts have different
percentages becomes one category for each set of percentages, with the account codes in its name:
the report comes to the same amounts.

Nothing is booked, it is a report. Not carried, each said in the report: that a category asks for a
vehicle, percentages per vehicle, and a percentage on an account without a category.
"""

from collections import defaultdict

quiet = "tracking_disable mail_create_nosubscribe mail_create_nolog mail_notrack"
env = env(context={**env.context, "active_test": False, **dict.fromkeys(quiet.split(), True)})
cr = env.cr
ACCOUNT = "account.account"


def names():
    """(model of the category, the column on the account), by what the backup says."""
    cr.execute(
        "SELECT relation, name FROM oom_enterprise.fields WHERE model = %s AND ttype = 'many2one' "
        "AND relation IN ('account.fiscal.category', 'account.disallowed.expenses.category')",
        (ACCOUNT,),
    )
    return cr.fetchone() or (None, None)


def rate_tables(model):
    """[(table, column, what it points to)] of the tables with a rate from a day on."""
    out = []
    for table in sorted(kept._tables):
        if {"rate", "date_from"} <= kept.columns(table):
            on_account = kept.pointing(table, ACCOUNT, "related_account_id")
            on_category = kept.pointing(table, model, "category_id")
            if on_category or on_account:
                out.append((table, on_category or on_account, bool(on_category)))
            elif rows := kept.rows(table):
                kept.note(f"Percentages per vehicle: {len(rows)} are in the export only.")
    return out


def root_of(company):
    return env["res.company"].browse(company).root_id.id


def load_categories():
    model, column = names()
    rows = kept.todo(model.replace(".", "_")) if model else []
    if not rows:
        return
    accounts = defaultdict(list)
    linked = kept.select("account_account", f'"{column}" IS NOT NULL')
    alive = kept.alive(ACCOUNT, [r["id"] for r in linked])
    for row in linked:
        if row["id"] in alive:
            accounts[row[column]].append(row["id"])
    of = {a: c for c, some in accounts.items() for a in some}
    # {(on a category, its id): {(company or None, day): (rate, table, id)}}
    rates, wrong, nowhere = defaultdict(dict), 0, 0
    for table, to, on_category in rate_tables(model):
        for r in kept.rows(table):
            if not r["date_from"] or not 0 <= (r["rate"] or 0) <= 100:
                wrong += 1
            elif not on_category and r[to] not in of:
                nowhere += 1
            else:
                found = rates[on_category, r[to]]
                found[r.get("company_id"), r["date_from"]] = (r["rate"] or 0, table, r["id"])

    def schedule(company, category, account):
        """((day, rate), ...) that counts for an account, and the rows it came from."""
        out = {}
        for key in ((True, category), (False, account)):
            for own in (False, True):  # a rate of the company itself comes over one of all
                for (of_company, day), said in rates.get(key, {}).items():
                    if bool(of_company) == own and (not own or root_of(of_company) == company):
                        out[day] = said
        return tuple(sorted((day, said[0]) for day, said in out.items())), out.values()

    new, carried, split = {}, defaultdict(set), 0
    for row in rows:
        of_company = root_of(row["company_id"]) if row.get("company_id") else None
        groups = defaultdict(list)
        for account in env[ACCOUNT].browse(sorted(accounts[row["id"]])):
            for company in sorted({root_of(c) for c in account.company_ids.ids}):
                if of_company in (None, company):
                    days, from_rows = schedule(company, row["id"], account.id)
                    groups[company, days].append(account.id)
                    for _rate, table, rate_id in from_rows:
                        carried[table].add(rate_id)
        if not groups:
            company = of_company or root_of(env.company.id)
            days, from_rows = schedule(company, row["id"], None)
            groups[company, days] = []
            for _rate, table, rate_id in from_rows:
                carried[table].add(rate_id)
        made = env["pan.fiscal.category"]
        for (company, days), some in groups.items():
            category = env["pan.fiscal.category"].with_company(company).create({
                "code": row.get("code") or False, "name": kept.text(row["name"]) or "/",
                "company_id": company, "active": row.get("active") is not False,
                "account_ids": [(6, 0, some)],
                "rate_ids": [(0, 0, {"date_from": day, "rate": rate}) for day, rate in days],
            })  # fmt: skip
            kept.translate(category, "name", row["name"])
            if sum(c == company for c, _days in groups) > 1:
                split += 1
                codes = ", ".join(env[ACCOUNT].with_company(company).browse(some).mapped("code"))
                for lang, _label in env["res.lang"].get_installed():
                    named = category.with_context(lang=lang)
                    named.name = f"{named.name} ({codes})"
            made |= category
        kept.stamp(made, [row] * len(made))
        new[row["id"]] = made[0].id
    kept.moved(model, "pan.fiscal.category", new)
    kept.carried(model.replace(".", "_"), list(new))
    kept.carried("account_account", list(of))
    for table, ids in carried.items():
        kept.carried(table, sorted(ids))
    say(rows, carried, split, wrong, nowhere)


def say(rows, carried, split, wrong, nowhere):
    if any(carried.values()):
        kept.note("Fiscal categories: the percentage is taken as the part that is not deductible. "
                  "Check one against your last fiscal report.")  # fmt: skip
    if split:
        kept.note(f"Fiscal categories with accounts that have different percentages: {split} "
                  "categories came of them, each with its account codes in the name.")  # fmt: skip
    if vehicles := sum(bool(r.get("car_category")) for r in rows):
        kept.note(f"Fiscal categories that ask for a vehicle: {vehicles}. They came along, but do "
                  "not ask for one.")  # fmt: skip
    if wrong:
        kept.note(f"Fiscal percentages below 0, above 100 or without a day: {wrong} not carried.")
    if nowhere:
        kept.note(f"Fiscal percentages on an account without a category: {nowhere} not carried.")


load_categories()
