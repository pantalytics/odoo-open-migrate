# Runs in `odoo shell` after strip.sql, on the version the backup is on: the screens, rights
# and mail templates of Enterprise's modules, deleted through Odoo so what hangs on them goes
# too. A record of any other kind (a product, a tag, a stage) is the customer's by now: kept.
import logging as _logging

# The list was measured on a filled Enterprise 19.0 (docs/spikes/enterprise_to_community.md).
ONLY_ODOOS = (
    "account.payment.method", "account.report", "barcode.rule", "iap.service",
    "mail.activity.type", "onboarding.onboarding", "payment.method", "payment.provider",
    "website.configurator.feature", "website.menu", "website.snippet.filter",
    "ir.actions.", "ir.asset", "ir.cron", "ir.default", "ir.embedded.actions", "ir.exports",
    "ir.model.access", "ir.module.category", "ir.rule", "ir.ui.menu", "ir.ui.view",
    "base.automation", "digest.tip", "mail.message.subtype", "mail.template", "report.layout",
    "report.paperformat", "res.groups", "sms.template", "spreadsheet.dashboard", "theme.",
    "web_tour.tour", "website.page",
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


def name_dashboards(records):
    """What those that go were called, of the ones people saw: loads/dashboards_gone.py says
    which of ours takes their place."""
    cr.execute(
        "SELECT res_id, min(module) FROM ir_model_data WHERE model = 'spreadsheet.dashboard' "
        "AND res_id = ANY(%s) AND module IN (SELECT name FROM oom_enterprise.off) GROUP BY 1",
        (records.ids,),
    )
    module = dict(cr.fetchall())
    for one in records.with_context(lang="en_US"):
        # not every version can hide one
        if all(one[f] for f in ("active", "is_published") if f in one._fields):
            row = (one.name, module[one.id])
            cr.execute("INSERT INTO oom_enterprise.boards VALUES (%s, %s)", row)


def edited_exports(records):
    """Enterprise's own export templates that somebody changed, or the lines of those."""
    cr.execute(
        "SELECT e.id FROM ir_exports e JOIN ir_model_data d ON d.model = 'ir.exports' "
        "AND d.res_id = e.id WHERE d.module IN (SELECT name FROM oom_enterprise.off) "
        "AND (e.write_uid > 1 OR EXISTS (SELECT 1 FROM ir_exports_line l "
        "WHERE l.export_id = e.id AND (l.create_uid > 1 OR l.write_uid > 1)))"
    )
    theirs = {i for (i,) in cr.fetchall()}
    if records._name == "ir.exports":
        return records.browse(set(records.ids) & theirs)
    return records.filtered(lambda line: line.export_id.id in theirs)


def used_activity_types(types):
    """The kinds of activity that a message or an activity is of: those say what was asked and
    done (an approval, a signature), so they stay. Archived: nobody plans a new one with it."""
    cr.execute(
        "SELECT mail_activity_type_id FROM mail_message WHERE mail_activity_type_id = ANY(%(ids)s) "
        "UNION SELECT activity_type_id FROM mail_activity WHERE activity_type_id = ANY(%(ids)s)",
        {"ids": types.ids},
    )
    used = types.browse([i for (i,) in cr.fetchall()])
    used.write({"active": False})
    for one in used:
        cr.execute("INSERT INTO oom_enterprise.activity_types VALUES (%s)", (one.id,))
    return used


def payment_methods_out(methods):
    """A way to pay only Enterprise had (a SEPA file) is no choice for a new payment any more.
    A payment made with it keeps its name: Odoo only takes a line in use off its journal.
    Returns the methods those lines are of, which stay:
    in 17.0 the lines would go with them."""
    lines = env["account.payment.method.line"].search([("payment_method_id", "in", methods.ids)])
    for line in lines:
        other = line.journal_id._get_available_payment_method_lines(line.payment_type) - lines
        manual = other.filtered(lambda m: m.code == "manual")[:1] or other[:1]
        drafts = env["account.payment"].search(
            [("payment_method_line_id", "=", line.id), ("state", "=", "draft")]
        )
        if manual and drafts:
            drafts.write({"payment_method_line_id": manual.id})
    for name in (
        "property_outbound_payment_method_line_id",
        "property_inbound_payment_method_line_id",
    ):
        if name not in env["res.partner"]._fields:
            continue
        for company in env["res.company"].search([]):
            partners = env["res.partner"].with_company(company)
            partners.search([(name, "in", lines.ids)]).write({name: False})
    lines.unlink()
    env.flush_all()
    return lines.exists().payment_method_id


for model, ids in cr.fetchall():
    if model in env and model.startswith(ONLY_ODOOS):
        records = env[model].browse(ids).exists()
        if model == "spreadsheet.dashboard":
            records -= edited_dashboards(records)
            name_dashboards(records)
        if model.startswith("ir.exports"):
            records -= edited_exports(records)
        if model == "mail.activity.type":
            records -= used_activity_types(records)
        if model == "account.payment.method":
            records -= payment_methods_out(records)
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
# The moments a scheduled action that is gone should run: 19.0 has no place for one without.
cr.execute("DELETE FROM ir_cron_trigger WHERE cron_id IS NULL")
cr.commit()
print("OOM strip done")
