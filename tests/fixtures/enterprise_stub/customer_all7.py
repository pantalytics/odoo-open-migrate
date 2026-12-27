# ---- loans, deferrals, automatic transfers, fiscal categories and a bank connection, since 18.0.
# What the books say at the end of each of the next twelve months is worked out here, from the
# entries that Odoo's documentation describes, and goes along as text: check_books.py reads it.
if V >= 18:

    def ends(n):
        """The last day of the month n months from now"""
        return month + relativedelta(months=n, day=31)

    names = {
        "L": ("liability_non_current", "Loans, long term"),
        "S": ("liability_current", "Loans, short term"),
        "I": ("expense", "Interest on loans"),
        "C": ("expense", "Insurance"),
        "R": ("income", "Service contracts"),
        "P": ("asset_current", "Paid in advance"),
        "D": ("liability_current", "Received in advance"),
        "O": ("expense", "Office"),
        "O1": ("expense", "Office, shop"),
        "O2": ("expense", "Office, workshop"),
        "V": ("expense", "Vans"),
        "V1": ("expense", "Vans, first"),
        "B": ("asset_current", "Contra"),
    }
    book = {
        key: new("account.account", account_type=kind, code=f"97{n:02}00", name=name)
        for n, (key, (kind, name)) in enumerate(names.items())
    }
    planned = []  # (day, {account: amount}) of all that Enterprise books or will book

    def entry(day, items, posted=None, **links):
        """An entry on a day: posted when that is over, else a draft that posts itself"""
        partner = links.pop("partner", False)
        move = new(
            "account.move",
            journal_id=misc.id,
            date=day,
            line_ids=[
                (0, 0, {"account_id": book[k].id, "name": k, "balance": round(v, 2),
                        "partner_id": partner}) for k, v in items.items()
            ],
            **links,
        )  # fmt: skip
        planned.append((day, items))
        if day < today if posted is None else posted:
            move._post(soft=False)
        else:
            move.auto_post = "at_date"
        return move

    # -- loans: monthly, on the last day
    def loan(name, state, first, count, principal, skip=None, **more):
        """The first payment is at the end of month `first`"""
        record = new(
            "account.loan", name=name, state=state, date=ends(first - 1), duration=count,
            amount_borrowed=principal * count, journal_id=misc.id,
            long_term_account_id=book["L"].id, short_term_account_id=book["S"].id,
            expense_account_id=book["I"].id, skip_until_date=skip is not None and ends(skip), **more,
        )  # fmt: skip
        months = range(first, first + count)
        lines = {
            n: new("account.loan.line", loan_id=record.id, date=ends(n), principal=principal,
                   interest=5.25, payment=principal + 5.25) for n in months
        }  # fmt: skip
        for n in months:
            if state not in ("running", "closed") or (skip is not None and n < skip):
                continue
            of = {"generating_loan_line_id": lines[n].id}
            entry(ends(n), {"L": principal, "I": 5.25, "S": -principal - 5.25},
                  is_loan_payment_move=True, **of)  # fmt: skip
            if year := principal * sum(n < x <= n + 12 for x in months):
                moved = entry(ends(n), {"L": year, "S": -year}, **of)
                entry(
                    ends(n) + timedelta(days=1), {"L": -year, "S": year},
                    reversed_entry_id=moved.id, **of,
                )  # fmt: skip
        return record

    misc.loan_properties_definition = [{"name": "a1b2", "type": "char", "string": "Contract"}]
    building = loan(
        "New hall", "running", -4, 36, 1000.0, asset_group_id=workshop.id,
        loan_properties={"a1b2": "K-77"},
    )  # fmt: skip
    building.message_post(body="Fixed for five years")
    loan("Taken over", "running", -20, 48, 250.0, skip=-3)
    loan("Not yet", "draft", 1, 12, 100.0)
    loan("Paid", "closed", -14, 12, 50.0)
    loan("Never came", "cancelled", -2, 12, 70.0)

    # -- deferrals: out on the day of the invoice, a part back at the end of each month
    company.write(
        {
            "deferred_expense_journal_id": misc.id,
            "deferred_revenue_journal_id": misc.id,
            "deferred_expense_account_id": book["P"].id,
            "deferred_revenue_account_id": book["D"].id,
        }
    )

    def deferred(kind, account, later, day, first, last, amount):
        """An invoice for the months `first` to `last`, and its entries"""
        sign = 1 if kind == "in_invoice" else -1
        invoice = new(
            "account.move", move_type=kind, partner_id=bakery.id, invoice_date=day, date=day,
            invoice_line_ids=[(0, 0, {
                "name": "A year of it", "account_id": book[account].id, "price_unit": amount,
                "tax_ids": [(6, 0, [])], "deferred_start_date": ends(first).replace(day=1),
                "deferred_end_date": ends(last)})],
        )  # fmt: skip
        invoice._post(soft=False)
        planned.append((day, {account: sign * amount}))
        part = amount / (last - first + 1)
        entries = entry(day, {account: -sign * amount, later: sign * amount})
        for n in range(first, last + 1):
            entries |= entry(ends(n), {account: sign * part, later: -sign * part})
        invoice.deferred_move_ids = entries

    deferred("in_invoice", "C", "P", ends(-4) + timedelta(days=9), -3, 8, 1200.0)
    deferred("out_invoice", "R", "D", ends(-2) + timedelta(days=2), -1, 4, 600.0)

    # -- transfers. The cost of every month is there already, up to a year ahead
    for n in range(-5, 13):
        entry(ends(n) - timedelta(days=12), {"O": 1000.0, "B": -1000.0}, posted=True)
        entry(ends(n) - timedelta(days=12), {"V": 300.0, "B": -300.0}, posted=True,
              partner=bakery.id)  # fmt: skip
        entry(ends(n) - timedelta(days=11), {"V": 40.0, "B": -40.0}, posted=True)

    def transfer(name, state, source, *lines):
        return new(
            "account.transfer.model", name=name, state=state, frequency="month",
            journal_id=misc.id, date_start=ends(-5) + timedelta(days=1),
            account_ids=[(6, 0, book[source].ids)],
            line_ids=[(0, 0, {"account_id": book[to].id, "percent": percent,
                              "partner_ids": [(6, 0, who)]}) for to, percent, who in lines],
        )  # fmt: skip

    office = transfer("Office", "in_progress", "O", ("O1", 60.0, []), ("O2", 25.0, []))
    vans = transfer("Vans", "in_progress", "V", ("V1", 100.0, bakery.ids))
    transfer("Switched off", "disabled", "C", ("O2", 50.0, []))
    for n in range(-4, 13):
        parts = [
            (office, {"O": -850.0, "O1": 600.0, "O2": 250.0}),
            (vans, {"V": -300.0, "V1": 300}),
        ]
        for of, items in parts:
            if n < 0:  # the last one was made and not posted yet
                move = entry(ends(n), items, posted=n < -1, transfer_model_id=of.id)
                move.auto_post = "no"
            else:
                planned.append((ends(n), items))

    # -- fiscal categories
    old = V < 19
    category = "account.disallowed.expenses.category" if old else "account.fiscal.category"
    meals = new(category, name="Insurance and office", code="1201")
    for account in (book["C"], book["O1"]):
        account["disallowed_expenses_category_id" if old else "fiscal_category_id"] = meals
    for day, rate in (("2020-01-01", 31.0), (str(ends(-3).replace(day=1)), 20.0)):
        if old:
            new("account.disallowed.expenses.rate", category_id=meals.id, date_from=day, rate=rate)
            continue
        for account in (book["C"], book["O1"]):
            new(
                "account.account.fiscal.rate",
                related_account_id=account.id,
                date_from=day,
                rate=rate,
            )

    # -- a bank. Its keys may come out nowhere
    link = new(
        "account.online.link", name="Demo Bank", state="connected", client_id="KEY-client-77",
        refresh_token="KEY-refresh-77", access_token="KEY-access-77", provider_data="KEY-data-77",
        expiring_synchronization_date=today + timedelta(days=60),
    )  # fmt: skip
    link.with_context(tracking_disable=False).client_id = "KEY-client-78"
    link.message_post(body="No answer for KEY-client-78")
    online = new(
        "account.online.account", account_online_link_id=link.id, name="Current",
        online_identifier="KEY-account-77", account_number="NL91ABNA0417164300",
    )  # fmt: skip
    bank = env["account.journal"].search([("type", "=", "bank")], limit=1)
    bank.write({"account_online_account_id": online.id, "account_online_link_id": link.id})
    bank.message_post(body="Fetched with KEY-client-78")
    env["account.bank.statement.line"].create(
        {"journal_id": bank.id, "date": today - timedelta(days=1), "payment_ref": "x", "amount": 12}
    )

    # -- what the books must say, by account number and month
    said = {
        book[key].code: [
            round(sum(items.get(key, 0) for day, items in planned if day <= ends(n)), 2)
            for n in range(13)
        ]
        for key in book
    }
    env["ir.config_parameter"].sudo().set_param("demo.books", json.dumps(said))
    at(company, fiscalyear_lock_date=ends(-3))  # the demo's own bank lines are still open
env.cr.commit()
print("CUSTOMER all ok")
