"""Enterprise's own dashboards that went with it (strip_records.py), each with the one that takes
its place: of Open Dashboards, which has one for each app that is there, or Community's own.

    accounting              Finance, and Cash and receivables
    subscriptions           Contracts, when OCA's contracts are there
    crm, helpdesk, rental, planning, timesheets, marketing, manufacturing with quality, sales
                            the one with that name
    stock                   Community's Warehouse Metrics
    purchase, field service, sign, documents: none

One that somebody changed is not gone: dashboards.py. Nothing is written here.
"""

cr = env.cr

# (a word of the name of Enterprise's module, the dashboards here); the first word that fits.
INSTEAD = [
    ("purchase", []), ("fsm", []), ("industry", []), ("sign", []), ("documents", []),
    ("subscription", ["contracts"]), ("renting", ["rental"]), ("rental", ["rental"]),
    ("helpdesk", ["helpdesk"]), ("timesheet", ["timesheets"]), ("planning", ["planning"]),
    ("quality", ["manufacturing"]), ("mrp", ["manufacturing"]), ("marketing", ["marketing"]),
    ("crm", ["crm"]), ("account", ["finance", "receivables"]),
    ("accountant", ["finance", "receivables"]), ("stock", ["warehouse"]), ("sale", ["sales"]),
]  # fmt: skip
WAREHOUSE = "spreadsheet_dashboard_stock_account.spreadsheet_dashboard_warehouse_metrics"


def here(key):
    """What the dashboard is called here, or None when there is none that people see."""
    xml_id = WAREHOUSE if key == "warehouse" else f"pan_dashboards.dashboard_{key}"
    one = env.ref(xml_id, raise_if_not_found=False)
    seen = one and one.active and one.is_published
    return one.with_context(lang="en_US").name if seen else None


cr.execute("SELECT DISTINCT name, module FROM oom_enterprise.boards ORDER BY 1, 2")
gone = []
for name, module in cr.fetchall():
    words = module.split("_")
    keys = next((keys for word, keys in INSTEAD if word in words), [])
    gone.append(f"{name}: {' and '.join(filter(None, map(here, keys))) or 'none'}")
if gone:
    kept.note("Dashboards of Enterprise that are gone, each with the one that takes its place: "
              f"{'; '.join(dict.fromkeys(gone))}.")  # fmt: skip
