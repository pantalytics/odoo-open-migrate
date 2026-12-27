"""Which bank accounts Enterprise fetched, for who connects them again (`pan_accounting_bank_sync`).

A connection cannot come along: it is a consent of the bank for Odoo's own service. Its keys were
thrown away before anything else happened (strip.sql). What is left is a list, `bank_connections` in
the export: the journal, its bank account, the last day there is a transaction of and until when the
consent ran. Nothing is made in the new Odoo, so nothing fetches by itself.

The first fetch after connecting starts on the last day that is there, and Open Accounting knows a
transaction of that day by its date and amount: the lines Enterprise fetched are not booked again.
"""

DONE = "bank_sync.journals"


def load_connections():
    if not kept.todo(DONE, [{"id": 1}]):
        return
    cr = kept.cr
    accounts = {r["id"]: r for r in kept.rows("account_online_account")}
    links = {r["id"]: r for r in kept.rows("account_online_link")}
    had = {r["id"]: r for r in kept.select("account_journal")}
    had = {i: r for i, r in had.items() if r.get("account_online_account_id") in accounts}
    cr.execute(
        f"CREATE TABLE {kept.SCHEMA}.e_bank_connections (id int, journal text, code text, "
        "company text, bank_account text, connected_account text, bank text, "
        "currency text, last_transaction date, "
        "last_fetched date, consent_until date, state text)"
    )
    cr.execute(
        f"INSERT INTO {kept.SCHEMA}.tables (name, kept, kind) "
        "VALUES ('bank_connections', 'e_bank_connections', 'rows')"
    )
    kept._tables["bank_connections"] = ("e_bank_connections", "rows")
    journals = kept.env["account.journal"].with_context(active_test=False)
    for journal in journals.browse(sorted(kept.alive("account.journal", had))):
        account = accounts[had[journal.id]["account_online_account_id"]]
        link = links.get(account.get("account_online_link_id"), {})
        line = kept.env["account.bank.statement.line"].search(
            [("journal_id", "=", journal.id)], order="date desc", limit=1
        )
        cr.execute(
            f"INSERT INTO {kept.SCHEMA}.e_bank_connections VALUES "
            "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                journal.id,
                journal.name,
                journal.code,
                journal.company_id.name,
                journal.bank_acc_number or None,
                account.get("account_number"),
                journal.bank_id.name or kept.text(link.get("name")) or None,
                (journal.currency_id or journal.company_id.currency_id).name,
                line.date or None,
                account.get("last_sync"),
                link.get("expiring_synchronization_date"),
                link.get("state"),
            ),
        )
    if had:
        kept.note(
            f"Bank accounts that were connected to a bank: {len(had)}. Connect each again on its "
            "journal, before the next bank transactions are needed. Which ones is in the download, "
            "in data/bank_connections.csv. What was fetched already is not fetched twice."
        )
    if unused := len(accounts) - len({r["account_online_account_id"] for r in had.values()}):
        kept.note(f"Accounts of a connected bank without a journal: {unused}, in the export only.")
    kept.carried(DONE, [1])


load_connections()
