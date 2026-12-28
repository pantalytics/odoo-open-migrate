"""What changed on an asset, into Open Accounting (`pan_accounting_asset_change`), after
accounting.py made the assets.

    a paused asset               on hold, with the change of type pause that Resume goes on from:
                                 it holds the plan from before, which is made again from what is
                                 left, the method and the time of the asset
    the parent of an increase    account.asset.pan_increase_of_id

The backup's own column does not say when an asset was paused; its chatter does, and comes along.
Here the pause starts on the day after the last posted depreciation, so nothing is skipped.
"""

from datetime import timedelta

from dateutil.relativedelta import relativedelta

env = env(context={**env.context, "active_test": False, "tracking_disable": True})
Asset = env["account.asset"]


def hold(asset, row):
    """False when the time of the asset is over: then there is no plan to go on with."""
    posted = asset._pan_rows()
    day = max((r.day for r in posted), default=None)
    day = day + timedelta(days=1) if day else asset.date_start
    months = int(row.get("method_period") or 1) * int(row.get("method_number") or 0)
    stop = asset.date_start + relativedelta(months=months, days=-1)
    if row.get("prorata_computation_type") in (None, "none"):
        stop += relativedelta(day=31)  # whole months, so it ends with one
    left = asset._pan_book_value(day)
    if stop <= day or asset.currency_id.compare_amounts(left, asset.salvage_value) <= 0:
        return False
    rows = posted + asset._pan_fresh(left, asset.salvage_value, day, stop)
    env["pan.asset.change"].sudo().create({
        "asset_id": asset.id, "change_type": "pause", "date": day,
        "value_before": left, "value_after": left, "end_before": rows[-1].stop,
        "salvage_before": asset.salvage_value, "salvage_after": asset.salvage_value,
        "before": {
            "vals": {
                "state": "open", "method_number": asset.method_number,
                "method_end": str(asset.method_end) if asset.method_end else False,
                "salvage_value": asset.salvage_value, "pan_on_hold": False, "pan_schedule": False,
            },
            "rows": [r.dump() for r in rows],
        },
    })  # fmt: skip
    asset.sudo().pan_on_hold = True
    asset._pan_set_rows(posted)
    return True


def main():
    rows = {r["id"]: r for r in kept.rows("account_asset") if r.get("state") != "model"}
    now = kept.now([("account.asset", i) for i in rows])
    new = {i: ident for (_m, i), (model, ident) in now.items() if model == "account.asset"}
    held = over = 0
    for old, ident in new.items():
        asset, row = Asset.browse(ident), rows[old]
        parent = Asset.browse(new.get(row.get("parent_id"), []))
        if parent and not asset.pan_increase_of_id and parent.company_id == asset.company_id:
            asset.sudo().pan_increase_of_id = parent
        if row["state"] == "paused" and not asset.pan_change_ids:
            done = hold(asset, row)
            held, over = held + done, over + (not done)
    if held:
        kept.note(f"Paused assets: {held} are on hold. Press Modify, Resume on the asset to go on, "
                  "and check the ending date it gets.")  # fmt: skip
    if over:
        kept.note(f"Paused assets whose time is over: {over} are running without planned "
                  "depreciation. Modify the ending date to write off the rest.")  # fmt: skip


main()
