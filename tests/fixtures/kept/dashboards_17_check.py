# who may do what: 901 owns all, 902 had Documents and Planning, 903 managed Documents,
# 904 has Invoicing, 905 had nothing, 906
# had Documents and works for another company
may = {}
for sheet in env["spreadsheet.spreadsheet"].search([("name", "=like", "Sheet _")]):
    assert sheet.owner_id.id == 901
    may[sheet.name, sheet.spreadsheet_tag_ids.name] = "".join(
        "w" if sheet.with_user(u).has_access("write") else
        "r" if sheet.with_user(u).has_access("read") else "-" for u in range(901, 907)
    )  # fmt: skip
assert may == {
    ("Sheet 1", "Open"): "www---",  # no groups on the folder: everyone with Documents
    ("Sheet 2", "Finance"): "wwwr--",  # a group that is gone writes, one that is here reads
    ("Sheet 3", "Own only"): "w-w---",
    ("Sheet 4", "Own changes"): "wrw---",
    ("Sheet 5", "Unknown"): "w-w---",  # a group nobody knows: not opened to anyone else
    ("Sheet 6", "Branch"): "-----w",  # no company of its own: that of the folder
    ("Sheet 7", "In branch"): "-----w",  # or of the folder above it
}, may
