"""What a person needs to connect again is in the export, and the first fetch adds nothing twice."""

import json
from datetime import date, timedelta
from unittest.mock import patch

import requests

env.cr.execute(
    "SELECT code, connected_account, bank, last_transaction, state, consent_until "
    "FROM oom_enterprise.e_bank_connections ORDER BY code"
)
found = env.cr.fetchall()
assert [r[0] for r in found] == ["BD1", "BD2"], found
assert found[0][1:3] == ("NL91ABNA0417164300", "Demo Bank") and found[0][3] is None, found
assert found[1][1] == "NL20INGB0001234567" and found[1][4] == "disconnected", found
assert not env["online.bank.statement.provider"].search([]), "nothing fetches by itself"

# -- somebody connects the first one again. Enterprise had fetched up to yesterday
journal = env["account.journal"].browse(901)
env.company.currency_id = journal.currency_id or env.company.currency_id
yesterday = date.today() - timedelta(days=1)
DAYS = [(yesterday - timedelta(days=9), 40.0), (yesterday, 121.0), (yesterday, -50.5)]
for day, amount in DAYS:
    env["account.bank.statement.line"].create(
        {"journal_id": 901, "date": day, "payment_ref": "As Enterprise wrote it", "amount": amount}
    )
bank = [*DAYS, (yesterday, 8.0), (date.today(), 5.0)]


class Answer:
    status_code = 200

    def __init__(self, data):
        self.text = json.dumps(data)


def answer(url, **kwargs):
    if url.endswith("/token"):
        return Answer({"access_token": "t", "expires_in": 1799})
    if url.endswith("/accounts"):
        return Answer({"data": [{"id": "a", "attributes": {"reference": "NL91ABNA0417164300"}}]})
    rows = [] if (kwargs.get("params") or {}).get("after") else list(enumerate(bank))[::-1]
    return Answer({"data": [
        {"id": f"tx-{n}", "attributes": {
            "executionDate": f"{day}T10:00:00.000Z", "valueDate": f"{day}T10:00:00.000Z",
            "amount": amount, "currency": env.company.currency_id.name, "description": "Transfer",
            "remittanceInformation": "As the bank writes it", "counterpartName": "Demo",
            "counterpartReference": "NL20INGB0001234567"}} for n, (day, amount) in rows
    ]})  # fmt: skip


env.user.group_ids += env.ref("account.group_account_manager")
env.cr.commit = lambda: None
with patch.object(requests, "get", answer), patch.object(requests, "post", answer):
    env["pan.bank.connect"].with_context(default_journal_id=901).create(
        {"journal_id": 901, "client": "client", "secret": "secret"}
    ).action_connect()
lines = env["account.bank.statement.line"].search([("journal_id", "=", 901)])
assert sorted(lines.mapped("amount")) == sorted(a for _d, a in bank), lines.mapped("amount")
