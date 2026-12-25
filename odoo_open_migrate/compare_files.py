"""Quality check 5: the customer's attachments, by checksum, ref against work."""

from .compare_sql import check, few, owned, parent_owned

BUCKET = 5000
MAX_BUCKETS = 20  # looks into at most this many buckets that differ

# The customer's files: stored, not a generated asset (those have a url), on no record of a module.
ATTACHMENTS = (
    "t.type = 'binary' AND t.url IS NULL AND coalesce(t.res_model, '') <> 'ir.ui.view' "
    f"AND NOT {owned(repr('ir.attachment'))} AND NOT {parent_owned('res_model')}"
)


def attachments(cmp) -> dict:
    if not cmp.both("ir_attachment"):
        return check(5, "Attachments", False, "ir_attachment is missing")
    where = {d: ATTACHMENTS + cmp.on_both(d, "res_model") for d in ("ref", "work")}
    a, b = (
        cmp.keyed(
            db,
            f"SELECT id / {BUCKET} AS b, count(*) AS n, "
            "md5(string_agg(id::text || ':' || coalesce(checksum, ''), ',' ORDER BY id)) AS h "
            f"FROM ir_attachment t WHERE {where[db]} GROUP BY 1",
            ("b",),
        )
        for db in ("ref", "work")
    )
    total = sum(r["n"] for r in a.values())
    missing, changed = [], []
    differ = [key for key, row in sorted(a.items()) if b.get(key, {}).get("h") != row["h"]]
    for key in differ[:MAX_BUCKETS]:
        low = int(key[0]) * BUCKET  # a range, so the index on id is used
        old, new = (
            {
                r["id"]: r["c"]
                for r in cmp.q(
                    db,
                    "SELECT id, coalesce(checksum, '') AS c FROM ir_attachment t "
                    f"WHERE t.id >= {low} AND t.id < {low + BUCKET} AND {where[db]}",
                )
            }
            for db in ("ref", "work")
        )
        missing += [i for i in old if i not in new]
        changed += [i for i in old if i in new and new[i] != old[i]]
    sheets = _dashboards(cmp, changed)
    changed = [i for i in changed if i not in sheets]
    detail = f"{total} of the customer's attachments compared by checksum"
    if missing:
        detail += f"; {len(missing)} missing: ids {few(sorted(missing))}"
    if changed:
        detail += f"; {len(changed)} with another checksum: ids {few(sorted(changed))}"
    if sheets:
        detail += f"; {len(sheets)} edited dashboards with their edits written into the file"
    rest = len(differ) - MAX_BUCKETS
    if rest > 0:
        detail += f"; {rest} more ranges of {BUCKET} ids differ, not looked into"
    detail += "; files on disk are not opened in v1"
    ok = False if missing or changed else (None if rest > 0 else True)
    return check(5, "Attachments", ok, detail)


def _dashboards(cmp, changed: list[int]) -> set[int]:
    """Of `changed`, the sheets of dashboards that were edited with Enterprise: the edits were
    beside the file, and the open app has them in it (community/loads/dashboards.py)."""
    if not changed or not cmp.enterprise or "spreadsheet_revision" not in cmp.tables("ref"):
        return set()
    rows = cmp.q(
        "ref",
        f"SELECT t.id FROM ir_attachment t WHERE t.id IN ({', '.join(map(str, changed))}) "
        "AND t.res_model = 'spreadsheet.dashboard' AND t.res_field = 'spreadsheet_binary_data' "
        "AND EXISTS (SELECT 1 FROM spreadsheet_revision r WHERE r.res_model = t.res_model "
        "AND r.res_id = t.res_id)",
    )
    return {r["id"] for r in rows}
