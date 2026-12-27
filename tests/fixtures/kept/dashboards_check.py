import json

Dashboard, Sheet, Revision = (
    env["spreadsheet.dashboard"],
    env["spreadsheet.spreadsheet"],
    env["spreadsheet.oca.revision"],
)
env["ir.attachment"].invalidate_model()


def cells(record):
    """What is in the finished spreadsheet: {cell: content}; nothing waits to be added to it."""
    data = record.get_spreadsheet_data()
    assert not data["revisions"], "the changes are in the spreadsheet itself"
    found = data["spreadsheet_raw"]["sheets"][0]["cells"]
    return {k: v if isinstance(v, str) else v["content"] for k, v in found.items()}


ours = Dashboard.browse(901)
start = {"A2": "=2+3"}
assert cells(ours) == {**start, "A1": "saved", "B3": "three"}, "what came after the saved state"
assert ours.spreadsheet_raw["revisionId"] == "r3", "the next change follows on the last"
of_odoo, edited = Dashboard.browse(902), Dashboard.search([("name", "=", "Stock of Odoo (edited)")])
assert cells(of_odoo) == {**start, "A1": "of Odoo"}, "Odoo's own stays"
assert len(edited) == 1 and edited.can_edit and edited.group_ids == of_odoo.group_ids
assert cells(edited) == {**start, "A1": "of Odoo", "B1": "changed"}
assert Dashboard.search_count([("dashboard_group_id", "=", 901)]) == 8
assert cells(Dashboard.browse(903)) == {**start, "A1": "of Odoo"}
seen = json.loads(ours.with_user(901)._get_serialized_readonly_dashboard())
assert seen["snapshot"]["sheets"][0]["cells"]["B3"] == "three", "a reader sees it at once"
theirs = Dashboard.browse(904)
assert cells(theirs) == {**start, "A1": "as it came", "B1": "ours"}, "in place, and taken back"
chart = theirs.spreadsheet_raw["sheets"][0]["figures"][0]["data"]
assert chart["dataSets"] == [{"backgroundColor": "#AA0000", "label": "Ours"}], "the look of a chart"
assert theirs.can_edit and not theirs.group_ids and not theirs.with_user(901).has_access("read")
assert cells(Dashboard.browse(905)) == {**start, "A1": "first", "B1": "good"}, "as far as it goes"
assert cells(Dashboard.browse(906)) == {**start, "A1": "first"}, "as it was last saved"
assert cells(Dashboard.browse(907)) == {**start, "A1": "first", "B1": "as always"}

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
assert cells(budget) == {**start, "A1": "Budget", "B1": "1200", "B2": "=B1*2"}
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
assert cells(prices)["A1"] == "New list" and "B1" not in cells(prices), (
    "a history that does not fit is left out"
)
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
assert not Revision.search_count([])

# with --then dashboards_gone, crm here and helpdesk not
(line,) = {n for n in said if n.startswith("Dashboards of Enterprise that are gone")}
assert line.split("its place: ")[1] == (
    "Books: Cash and receivables; Desk: none; Leads: Pipeline; Orders: none."
), line
