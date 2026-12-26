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

A setting the backup did not have, in an older version, stays what the app starts with. Nothing is
required that cannot be done here: a location or package when the warehouse does not use them.
What the app has no setting for is named, never made up for with another one that is stricter.
"""

from collections import Counter

TYPE = "stock.picking.type"
env = env(context={**env.context, "active_test": False})
count = Counter()
NOTES = """
lot|{} operation types asked for a scan of the lot or serial number. Here it can be typed too.
product|{} operation types asked for a scan of the product. Here a quantity can be typed too:
 untick Type Quantities on the operation type to count by scanning only.
reserved|{} operation types showed the reserved lots and serial numbers. Here there is no such
 setting.
packages|{} operation types asked for a package, but Packages is off in Inventory: not required.
locations|{} operation types asked for a scan of a location, but Storage Locations is off in
 Inventory: not required.
word|{} settings of operation types had a value we do not know: they are in the export only.
busy|{} lines of transfers that are not done yet were put on a location with the scanner. Where
 the destination has to be scanned, scan it once more.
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
    count["lot"] += bool(asked(row, "restrict_scan_tracking_number"))
    count["product"] += bool(row.get("restrict_scan_product"))
    count["reserved"] += bool(row.get("show_reserved_sns"))
    return {name: value for name, value in values.items() if value is not None}


OURS = {
    "barcode_allow_extra_product", "barcode_validation_full", "restrict_scan_source_location",
    "restrict_scan_dest_location", "barcode_validation_after_dest_location",
    "restrict_put_in_pack", "barcode_validation_all_product_packed",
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
            f"SELECT count(*) FROM {kept._from('stock_move_line')} k "
            "JOIN stock_move_line l ON l.id = k.id "
            "WHERE k.location_processed AND l.state NOT IN ('done', 'cancel')"
        )
        count["busy"] = env.cr.fetchone()[0]
    for entry in NOTES.replace("\n ", " ").strip().splitlines():
        key, text = entry.split("|")
        if count[key]:
            kept.note(f"Barcode: {text.format(count[key])}")
