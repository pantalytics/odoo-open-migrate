"""After customer.py: what a person made in Odoo that names `mobile`, a field 19.0 has not."""


@part
def breaks():
    form = env.ref("base.view_partner_form")
    m = env["ir.model"]._get("res.partner")
    env["ir.ui.view"].create(
        {
            "name": "Mobile twice",
            "model": "res.partner",
            "inherit_id": form.id,
            "arch": '<xpath expr="//field[@name=\'vat\']" position="after"><field name="mobile"/><field name="x_rebate"/></xpath>',
        }
    )
    env["ir.ui.view"].create(
        {
            "name": "After mobile",
            "model": "res.partner",
            "inherit_id": form.id,
            "arch": '<field name="mobile" position="after"><field name="x_country_code"/></field>',
        }
    )
    env["ir.filters"].create(
        {"name": "With a mobile", "model_id": "res.partner", "domain": "[('mobile', '!=', False)]"}
    )
    env["mail.template"].create(
        {
            "name": "Call me",
            "model_id": m.id,
            "subject": "Hello {{ object.name }}",
            "body_html": '<p>We call <t t-out="object.mobile"/></p>',
        }
    )
    env["ir.actions.server"].create(
        {
            "name": "Clean mobile",
            "model_id": m.id,
            "state": "code",
            "code": "for r in records:\n    r.write({'mobile': (r.mobile or '').strip()})",
        }
    )
    env["ir.cron"].create(
        {
            "name": "Mobile check",
            "model_id": m.id,
            "state": "code",
            "code": "model.search([('mobile', '=', False)], limit=1)",
            "interval_number": 1,
            "interval_type": "days",
        }
    )
    F = env["ir.model.fields"]
    watch = F.search([("model", "=", "res.partner"), ("name", "=", "mobile")])
    if SERIES >= 17:
        ba = env["base.automation"].create(
            {
                "name": "Mobile changed",
                "model_id": m.id,
                "trigger": "on_create_or_write",
                "trigger_field_ids": [Command.set(watch.ids)],
                "filter_domain": "[('mobile', '!=', False)]",
            }
        )
        env["ir.actions.server"].create(
            {
                "name": "Mobile changed",
                "model_id": m.id,
                "state": "code",
                "code": "x = record.mobile",
                "base_automation_id": ba.id,
                "usage": "base_automation",
            }
        )
    F.create(
        {
            "name": "x_mobile_too",
            "field_description": "Mobile too",
            "model_id": m.id,
            "ttype": "char",
            "related": "mobile",
        }
    )
    F.create(
        {
            "name": "x_has_mobile",
            "field_description": "Has mobile",
            "model_id": m.id,
            "ttype": "boolean",
            "compute": "for r in self: r['x_has_mobile'] = bool(r.mobile)",
            "depends": "mobile",
        }
    )


env.cr.commit()
print("BROKEN failed", failed)
