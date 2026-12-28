"""Enterprise Barcode's settings per operation type into Open Barcode (`pan_barcode`).

Barcodes, packagings, nomenclatures and transfers are Community's own and stayed. What went is how
strict scanning is, on the operation type (stock.picking.type, the same record):

    barcode_allow_extra_product              Products Not on the Transfer: ask or refuse
    barcode_validation_full                  Validate Without Scanning
    restrict_scan_source_location            Scan Source Location, required when mandatory
    restrict_scan_dest_location,             Scan Destination Location, required when mandatory or
    barcode_validation_after_dest_location     forced
    restrict_put_in_pack,                    Put in Pack, required when mandatory or forced
    barcode_validation_all_product_packed
    restrict_scan_product                    Scan Product, required
    restrict_scan_tracking_number            Scan Lot/Serial Number, required when mandatory
    show_reserved_sns                        Hide Reserved Lots, the other way round

A line of an open transfer that was put on a scanned location still is (`location_processed`).

A setting the backup did not have, in an older version, stays what the app starts with. Nothing is
required that cannot be done here: a location or package when the warehouse does not use them.
"""

from collections import Counter

TYPE = "stock.picking.type"
env = env(context={**env.context, "active_test": False})
count = Counter()
NOTES = """
packages|{} operation types asked for a package, but Packages is off in Inventory: not required.
locations|{} operation types asked for a scan of a location, but Storage Locations is off in
 Inventory: not required.
word|{} settings of operation types had a value we do not know: they are in the export only.
"""
WORDS = {"no", "optional", "mandatory"}


def is_on(group):
    """Whether everybody has a feature that Odoo keeps as a right."""
    return env.ref(group) in env.ref("base.group_user").all_implied_ids


def asked(row, name):
    """True or False for a setting with a word, None when the backup had none."""
    word = row.get(name)
    if word and word not in WORDS:
        count["word"] += 1
        return None
    return word and word == "mandatory"


def required(row, words, forced, feature):
    """The value for a scan that some of the settings ask for, None when there were none."""
    said = [asked(row, words)]
    if forced in row:
        said.append(bool(row[forced]))
    if all(s is None for s in said):
        return None
    if any(said) and not features[feature]:
        off[feature].add(row["id"])
        return "optional"
    return "required" if any(said) else "optional"


def settings(row):
    values = {
        "pan_barcode_source": required(row, "restrict_scan_source_location", "", "locations"),
        "pan_barcode_destination": required(
            row, "restrict_scan_dest_location", "barcode_validation_after_dest_location",
            "locations",
        ),
        "pan_barcode_pack": required(
            row, "restrict_put_in_pack", "barcode_validation_all_product_packed", "packages"
        ),
    }  # fmt: skip
    if "barcode_allow_extra_product" in row:
        values["pan_barcode_extra"] = "ask" if row["barcode_allow_extra_product"] else "refuse"
    if "barcode_validation_full" in row:
        values["pan_barcode_all"] = bool(row["barcode_validation_full"])
    lot = asked(row, "restrict_scan_tracking_number")
    if lot is not None:
        values["pan_barcode_tracking"] = "required" if lot else "optional"
    if "restrict_scan_product" in row:
        values["pan_barcode_product"] = "required" if row["restrict_scan_product"] else "optional"
    if "show_reserved_sns" in row:
        values["pan_barcode_hide_lots"] = not row["show_reserved_sns"]
    return {name: value for name, value in values.items() if value is not None}


OURS = {
    "barcode_allow_extra_product", "barcode_validation_full", "restrict_scan_source_location",
    "restrict_scan_dest_location", "barcode_validation_after_dest_location",
    "restrict_put_in_pack", "barcode_validation_all_product_packed", "restrict_scan_product",
    "restrict_scan_tracking_number", "show_reserved_sns",
}  # fmt: skip
off = {"packages": set(), "locations": set()}
features = {
    "packages": is_on("stock.group_tracking_lot"),
    "locations": is_on("stock.group_stock_multi_locations"),
}
env.cr.execute(f"SELECT 1 FROM {kept.SCHEMA}.carried WHERE name = 'stock_picking_type' LIMIT 1")
if not env.cr.fetchall() and OURS & kept.columns("stock_picking_type"):
    rows = kept.rows("stock_picking_type")
    alive = kept.alive(TYPE, {r["id"] for r in rows})
    for row in rows:
        if row["id"] in alive:
            env[TYPE].browse(row["id"]).write(settings(row))
    kept.carried("stock_picking_type", sorted(alive))
    count.update({feature: len(types) for feature, types in off.items()})
    if "location_processed" in kept.columns("stock_move_line"):
        env.cr.execute(
            f"UPDATE stock_move_line l SET pan_barcode_placed = true "
            f"FROM {kept._from('stock_move_line')} k WHERE k.id = l.id "
            "AND k.location_processed AND l.state NOT IN ('done', 'cancel')"
        )
        env.invalidate_all()
    for entry in NOTES.replace("\n ", " ").strip().splitlines():
        key, text = entry.split("|")
        if count[key]:
            kept.note(f"Barcode: {text.format(count[key])}")
