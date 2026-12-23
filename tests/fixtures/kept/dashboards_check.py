import json

Dashboard, Sheet, Revision = (
    env["spreadsheet.dashboard"],
    env["spreadsheet.spreadsheet"],
    env["spreadsheet.oca.revision"],
)
env["ir.attachment"].invalidate_model()


def first(record):
    return record.spreadsheet_raw["sheets"][0]["cells"]["A1"]["content"]


def chain(record):
    data = record.get_spreadsheet_data()
    at = data["spreadsheet_raw"].get("revisionId", "START_REVISION")
    for message in data["revisions"]:
        assert message["serverRevisionId"] == at, "every change follows on the one before"
        assert message["type"] == "REMOTE_REVISION" and message["commands"]
        at = message["nextRevisionId"]
    return [m["nextRevisionId"] for m in data["revisions"]]


ours = Dashboard.browse(901)
assert first(ours) == "saved" and chain(ours) == ["r3"], "only what came after the saved state"
of_odoo, edited = Dashboard.browse(902), Dashboard.search([("name", "=", "Stock of Odoo (edited)")])
assert first(of_odoo) == "of Odoo" and not chain(of_odoo), "Odoo's own stays Odoo's own"
assert (
    len(edited) == 1
    and chain(edited) == ["q1"]
    and edited.can_edit
    and edited.group_ids == of_odoo.group_ids
)
assert Dashboard.search_count([("dashboard_group_id", "=", 901)]) == 4
assert not chain(Dashboard.browse(903))
assert json.loads(ours.with_user(901).spreadsheet_data)["sheets"][0]["name"] == "Plan"

sheets = {
    s.name: s
    for s in Sheet.search(
        [
            (
                "name",
                "in",
                ["Budget 2025", "Price list", "Nothing in it", "Quote sheet", "Shipped", "A bill"],
            )
        ]
    )
}
assert sorted(sheets) == ["Budget 2025", "Price list", "Quote sheet"], sorted(sheets)
budget, prices = sheets["Budget 2025"], sheets["Price list"]
assert first(budget) == "Budget" and chain(budget) == ["d1", "d2"]
assert budget.owner_id.id == 902 and budget.reader_ids.ids == [901] and not budget.reader_group_ids
assert (
    budget.spreadsheet_tag_ids.name == "Finance"
    and str(budget.create_date) == "2024-04-05 06:07:00"
)
assert "Agreed" in "".join(budget.message_ids.mapped("body"))
files = env["ir.attachment"].search(
    [("res_model", "=", "spreadsheet.spreadsheet"), ("res_id", "=", budget.id)]
)
assert files.mapped("name") == ["photo.png"], (
    "a picture in the sheet stays, the sheet is not a file beside itself"
)
assert first(prices) == "New list" and not chain(prices), "a history that does not fit is left out"
assert prices.owner_id == env.user, "an owner who is gone"
assert prices.reader_group_ids == env.ref("base.group_user")
assert sheets["Quote sheet"].spreadsheet_tag_ids.name == "Template"

# who could open it can, and nobody else
for user, name, may in (
    (901, "Budget 2025", "read"),
    (902, "Budget 2025", "write"),
    (901, "Price list", "read"),
    (901, "Quote sheet", "read"),
):
    assert sheets[name].with_user(user).has_access(may), (user, name, may)
assert not budget.with_user(901).has_access("write") and not prices.with_user(902).has_access(
    "write"
)
assert Revision.search_count([]) == 4
