# What barcode.sql has to look like in Open Barcode. Runs after the load script, twice.
env = env(context={**env.context, "active_test": False})
NAMES = ("source", "destination", "pack", "extra", "all")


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
# A person who changes a setting afterwards keeps it, also when the step runs again.
env["stock.picking.type"].browse(9002).pan_barcode_pack = "optional"
