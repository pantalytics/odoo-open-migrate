# Runs in `odoo shell` after strip.sql, on the version the backup is on: the screens, rights
# and mail templates of Enterprise's modules, deleted through Odoo so what hangs on them goes
# too. A record of any other kind (a product, a tag, a stage) is the customer's by now: kept.
import logging as _logging

# The list was measured on a filled Enterprise 19.0 (docs/spikes/enterprise_to_community.md).
ONLY_ODOOS = (
    "account.payment.method", "account.report", "barcode.rule", "iap.service",
    "mail.activity.type", "onboarding.onboarding", "payment.method", "payment.provider",
    "website.configurator.feature", "website.menu", "website.snippet.filter",
    "ir.actions.", "ir.asset", "ir.cron", "ir.default", "ir.embedded.actions", "ir.model.access",
    "ir.module.category", "ir.rule", "ir.ui.menu", "ir.ui.view", "base.automation", "digest.tip",
    "mail.message.subtype", "mail.template", "report.layout", "report.paperformat", "res.groups",
    "sms.template", "spreadsheet.dashboard", "theme.", "web_tour.tour", "website.page",
)  # fmt: skip
_logging.getLogger("odoo.models.unlink").setLevel(_logging.WARNING)
env = env(context=dict(env.context, _force_unlink=True, active_test=False, prefetch_fields=False))
cr = env.cr
cr.execute(
    "SELECT d.model, array_agg(d.res_id ORDER BY d.id DESC) FROM ir_model_data d "
    "WHERE d.module IN (SELECT name FROM oom_enterprise.off) AND NOT EXISTS "
    "(SELECT 1 FROM ir_model_data o WHERE o.model = d.model AND o.res_id = d.res_id "
    " AND o.module NOT IN (SELECT name FROM oom_enterprise.off)) "
    # a scheduled action holds its server action, so it goes first
    "GROUP BY d.model ORDER BY (d.model = 'res.groups'), (d.model <> 'ir.cron'), max(d.id) DESC"
)
left = {}


def delete(records):
    try:
        with cr.savepoint():
            records.unlink()
            env.flush_all()
    except Exception:
        env.invalidate_all()
        if len(records) == 1:
            left[records._name] = left.get(records._name, 0) + 1
            return
        half = len(records) // 2
        delete(records[:half])
        delete(records[half:])


def edited_dashboards(records):
    """Enterprise's own dashboards that somebody changed: the customer's work by now."""
    cr.execute(
        "SELECT kept FROM oom_enterprise.tables WHERE name = 'spreadsheet_revision' "
        "AND kind = 'table'"
    )
    if not (table := cr.fetchone()):
        return records.browse()
    cr.execute(
        f'SELECT DISTINCT res_id FROM oom_enterprise."{table[0]}" '
        "WHERE res_model = 'spreadsheet.dashboard'"
    )
    return records.browse(set(records.ids) & {i for (i,) in cr.fetchall()})


for model, ids in cr.fetchall():
    if model in env and model.startswith(ONLY_ODOOS):
        records = env[model].browse(ids).exists()
        if model == "spreadsheet.dashboard":
            records -= edited_dashboards(records)
        if records:
            delete(records)
for model, n in left.items():
    cr.execute("INSERT INTO oom_enterprise.notes VALUES (%s, %s)", (f"left:{model}", n))
cr.execute(
    "DELETE FROM ir_model_data WHERE module IN (SELECT name FROM oom_enterprise.off) "
    "AND (model LIKE 'ir.%' AND model NOT IN ('ir.attachment', 'ir.sequence') "
    "     OR model IN ('mail.template', 'res.groups', 'base.automation'))"
)
# A user's home screen or a menu that pointed to a screen that is gone.
cr.execute(
    "UPDATE res_users SET action_id = NULL "
    "WHERE action_id IS NOT NULL AND action_id NOT IN (SELECT id FROM ir_actions)"
)
cr.execute(
    "UPDATE ir_ui_menu SET action = NULL WHERE action IS NOT NULL "
    "AND split_part(action, ',', 2)::int NOT IN (SELECT id FROM ir_actions)"
)
cr.commit()
print("OOM strip done")
