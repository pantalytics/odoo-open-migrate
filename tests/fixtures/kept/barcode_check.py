# What barcode.sql has to look like in Open Barcode. Runs after the load script, twice.
env = env(context={**env.context, "active_test": False})
NAMES = ("source", "destination", "pack", "extra", "all")
NEW = ("product", "tracking", "hide_lots")


def now(type_id):
    kind = env["stock.picking.type"].browse(type_id)
    others = (kind.pan_barcode_over, kind.pan_barcode_lot, kind.pan_barcode_typing)
    assert others == ("ask", "ask", True), "nobody asked for these"
    return tuple(kind[f"pan_barcode_{name}"] for name in NAMES)


START = ("optional", "optional", "optional", "ask", True)
assert now(9001) == START
assert now(9002) == ("required", "required", "required", "refuse", False)
assert now(9003) == ("optional", "optional", "optional", "refuse", False)
assert now(9004) == ("optional", "required", "optional", "ask", True)
assert now(9005) == START
assert now(9006) == START, "one that had nothing set"
assert now(9007) == ("required", "optional", "optional", "refuse", False)
assert not env["stock.picking.type"].browse(9007).active
env.cr.execute("SELECT array_agg(id ORDER BY id) FROM oom_enterprise.carried")
assert env.cr.fetchone() == ([9001, 9002, 9003, 9004, 9005, 9007],)
new = {
    i: tuple(env["stock.picking.type"].browse(i)[f"pan_barcode_{n}"] for n in NEW)
    for i in range(9001, 9008)
}
lots_hidden, start = ("optional", "optional", True), ("optional", "optional", False)
assert new[9002] == ("required", "required", False), new
assert new[9006] == start, "one that had nothing set"
assert {new[i] for i in (9001, 9003, 9004, 9005, 9007)} == {lots_hidden}, new
# Only what was put on a scanned location on a transfer that is still open.
env.cr.execute("SELECT id FROM stock_move_line WHERE pan_barcode_placed")
assert env.cr.fetchall() == [(9001,)]
assert not [n for n in said if "scan" in n and "word" not in n and "do not know" not in n], said
# A person who changes a setting afterwards keeps it, also when the step runs again.
env["stock.picking.type"].browse(9002).pan_barcode_pack = "optional"
