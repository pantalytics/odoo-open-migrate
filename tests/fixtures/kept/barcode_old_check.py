# barcode_old.sql: settings of a version that had fewer, and features that are off.
env = env(context={**env.context, "active_test": False})
for type_id in range(9001, 9009):
    kind = env["stock.picking.type"].browse(type_id)
    names = ("source", "destination", "pack", "extra", "all")
    assert tuple(kind[f"pan_barcode_{name}"] for name in names) == (
        "optional", "optional", "optional", "ask", True,
    ), type_id  # fmt: skip
