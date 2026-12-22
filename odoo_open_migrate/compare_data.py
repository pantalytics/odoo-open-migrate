"""The data behind quality check 1 (compare.py): models it leaves out, and models a hop moves.

`TECHNICAL`: rows the upgrade itself writes or rewrites, not data a customer
entered. `MOVES`: models that a hop renames or merges into another.
"""

# Rows the upgrade itself writes or rewrites, not data a customer entered.
TECHNICAL = {
    "ir.attachment",  # check 5
    "ir.config_parameter",  # versions and neutralizing write keys
    "ir.cron.trigger",
    "ir.default",  # modules set defaults from code
    "ir.logging",
    "ir.model.constraint",
    "ir.model.data",  # the xml ids themselves
    "ir.model.fields",
    "ir.model.fields.selection",
    "ir.model.relation",
    "ir.module.module.dependency",
    "ir.profile",
    "bus.bus",
    "bus.presence",
    "mail.tracking.value",  # follows its mail.message, which is counted
    "res.users.apikeys",
    "res.users.log",
}

# Of these models only some rows are the customer's (SQL on the row `t`); the rest
# comes with a localization (docs/spikes/tax_tags_19.md).
ONLY = {
    # The boxes of the VAT return: made from the report, compared by deviations/tax_tags_19.
    "account.account.tag": "t.applicability IS DISTINCT FROM 'taxes'",
    # Expressions on a line of a module's report: many had no xml id before 19.0.
    "account.report.expression": (
        "NOT EXISTS (SELECT 1 FROM ir_model_data rd JOIN ir_module_module rm "
        "ON rm.name = rd.module WHERE rd.model = 'account.report.line' "
        "AND rd.res_id = t.report_line_id)"
    ),
}

# Rows OpenUpgrade adds itself: more of them, by exactly that many, is explained.
ADDED = {
    # website 19.0 end-migration: the footer colour, one file per website that had none.
    "ir.asset": "t.path LIKE '/\\_custom/%/user\\_color\\_palette.scss'",
}

# Settings Odoo makes itself when a module is updated: new ones are no loss and no
# duplicate of something the customer entered (the numbering of a warehouse's new
# operation types; the one line a payment term without lines gets).
HOP_MAKES = {"ir.sequence", "account.payment.term.line"}

# Lines that go when a hop removes the record they belong to, and that record came with
# a module: 17.0 drops the 35 and 38 hour schedules where nothing refers to them.
PARENTS = {
    "resource.calendar.attendance": ("resource.calendar", "calendar_id"),
    "ir.actions.server.history": ("ir.actions.server", "action_id"),
}

# Lines Odoo makes itself with a record of a module: the versions of the code of a
# server action. The same line on a record of the customer's stays a difference.
MADE_WITH_PARENT = {"ir.actions.server.history"}

# Rows a hop takes out because the target has no such thing, and keeps in a table of its
# own: model to that table and what the rows are (SQL on its row `t`). 20.0 has no lunch
# lines and no titles for the two weeks (openupgrade_20, resource pre-migration).
KEPT_ASIDE = {
    "resource.calendar.attendance": (
        "openupgrade_legacy_20_0_resource_calendar_attendance",
        "t.day_period = 'lunch' OR t.display_type IS NOT NULL",
    ),
}

# Rows a hop makes of something else: model to what of, and which rows those are (SQL on
# the target's row `t`; through to_jsonb, as an older target has no such column).
# 19.0 to 20.0, by the scripts in openupgrade_20.
_SCRAP = "(to_jsonb({0}) ->> 'is_scrap')::bool AND to_jsonb({0}) ->> 'scrap_id' IS NOT NULL"
MADE_OF = {
    "account.account": (
        "account.group",
        "NOT t.active AND t.id IN "
        "(SELECT (to_jsonb(c) ->> 'parent_id')::int FROM account_account c)",
    ),
    "payment.method": (
        "payment.method, one per provider",
        "to_jsonb(t) ->> 'provider_id' IS NOT NULL AND EXISTS "
        "(SELECT 1 FROM payment_method o WHERE o.code = t.code AND o.id <> t.id)",
    ),
    "resource.calendar": (
        "resources without one",
        "to_jsonb(t) ->> 'calendar_type' = 'undefined' AND t.id IN "
        "(SELECT calendar_id FROM resource_resource) "
        "AND NOT EXISTS (SELECT 1 FROM resource_calendar_attendance a WHERE a.calendar_id = t.id)",
    ),
    "stock.move": ("draft stock.scrap", _SCRAP.format("t")),
    "stock.move.line": (
        "draft stock.scrap",
        f"t.move_id IN (SELECT m.id FROM stock_move m WHERE {_SCRAP.format('m')})",
    ),
}

# Models that a hop renames or merges into another, from OCA/OpenUpgrade's
# upgrade_analysis.txt at the commits in data/*.json ("obsolete model X
# (renamed to Y)" and "(merged to Y)", transient and abstract left out),
# plus the merges done by its migration scripts (marked).
MOVES = {
    # 16.0 to 17.0
    "hr.leave.stress.day": "hr.leave.mandatory.day",
    "mail.channel": "discuss.channel",
    "mail.channel.member": "discuss.channel.member",
    "mail.channel.rtc.session": "discuss.channel.rtc.session",
    "mailing.contact.subscription": "mailing.subscription",
    "payment.icon": "payment.method",
    "restaurant.printer": "pos.printer",
    "repair.line": "stock.move",
    # 17.0 to 18.0
    "google.calendar.credentials": "res.users.settings",
    "hr.applicant.skill": "hr.candidate.skill",
    "l10n_es_edi_facturae_adm_centers.ac_role_type": "l10n_es_edi_facturae.ac_role_type",
    "l10n_es_edi_facturae.certificate": "certificate.certificate",
    "l10n_es_edi.certificate": "certificate.certificate",
    "l10n_es_edi_verifactu.certificate": "certificate.certificate",
    "mail.notification.web.push": "mail.push",
    "mail.partner.device": "mail.push.device",
    "mail.shortcode": "mail.canned.response",
    "microsoft.calendar.credentials": "res.users.settings",
    "mrp.document": "product.document",
    "pos.combo": "product.combo",
    "pos.combo.line": "product.combo.item",
    # 18.0 to 19.0
    "hr.contract": "hr.version",
    "hr.attendance.overtime": "hr.attendance.overtime.line",
    "hr.candidate": "hr.applicant",
    "web_editor.converter.test": "html_editor.converter.test",
    "web_editor.converter.test.sub": "html_editor.converter.test.sub",
    "product.packaging": "product.uom",
    "procurement.group": "stock.reference",
    "stock.package_level": "stock.package.history",
    "stock.quant.package": "stock.package",
    "stock.valuation.layer": "product.value",
    "hr.candidate.skill": "hr.applicant.skill",
    "sale.order.option": "sale.order.line",  # script: sale_management post-migration
    "sale.order.template.option": "sale.order.template.line",  # script, as above
    # 19.0 to 20.0, by a script in openupgrade_20
    "website.base.unit": "product.base.unit",
}

# Moves that carry only some of the source's rows, so the destination's count
# says nothing about loss. stock_account's 19.0.1.1 post-migration
# (`product_value`) copies only the layers with no stock move (manual
# valuations) into product.value; 19.0 values the rest from the moves.
PARTIAL = {"stock.valuation.layer"}
