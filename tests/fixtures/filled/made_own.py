# For `odoo shell` on 18.0 with demo data: records with an xml id of an app, as demo data has
# them, that no app ships in 19.0. Each is used in one way only, or in none.
from odoo import Command

me = env(user=env.ref("base.user_admin").id)
mine = me["res.partner"].create({"name": "My own customer"})
order = me["sale.order"].create({"partner_id": mine.id})
for name, kind, more in (
    ("x_state", "many2one", {"relation": "res.country.state"}),
    ("x_states", "many2many", {"relation": "res.country.state"}),
    ("x_per_company", "many2one", {"relation": "res.country.state", "company_dependent": True}),
    ("x_about", "reference", {
        "selection_ids": [Command.create({"value": "res.country.state", "name": "State"})]}),
):  # fmt: skip
    me["ir.model.fields"].create({
        "name": name, "model_id": env.ref("base.model_res_partner").id, "ttype": kind,
        "field_description": name, **more,
    })  # fmt: skip
made = 0


def ship(record, way):
    """Gives the record the xml id of an app, and says it for the test."""
    global made
    made += 1
    env["ir.model.data"].create({
        "module": "sale_management", "name": f"demo_own_{made}", "model": record._name,
        "res_id": record.id, "noupdate": False,
    })  # fmt: skip
    print("OWN", record._table, way, record.id)
    return record.with_env(me)


def odoo_last(record):
    """What a scheduled action or the portal does: Odoo's own user is the last who wrote."""
    env.flush_all()
    env.cr.execute(f'UPDATE "{record._table}" SET write_uid = 1 WHERE id = %s', [record.id])
    env.invalidate_all()


def contact(way):
    return ship(env["res.partner"].create({"name": f"Demo {way}"}), way)


def state(way):
    names = {"name": f"State {way}", "code": f"X{made}", "country_id": env.ref("base.nl").id}
    return ship(env["res.country.state"].create(names), way)


# Contacts.
contact("never_touched")
contact("changed").name = "The real one"
both = contact("changed_and_then_by_odoo")
both.name = "Another real one"
odoo_last(both)
contact("noted").message_post(body="Called, wants a quote", message_type="comment")
order.message_post(
    body="Sent by mail", message_type="email", email_from="buyer@example.com",
    author_id=contact("wrote_a_mail").id,
)  # fmt: skip
order.message_subscribe(contact("follows").ids)
me["calendar.event"].create({
    "name": "Visit", "start": "2026-01-05 10:00:00", "stop": "2026-01-05 11:00:00",
    "partner_ids": [Command.set(contact("invited").ids)],
})  # fmt: skip
order.partner_shipping_id = contact("on_an_order")
me["res.users"].create({"login": "someone", "partner_id": contact("logs_in").id})

# Every other business record, and nobody touched any.
vendor = contact("a_vendor")
product = ship(env["product.product"].create({"name": "Demo product"}), "never_touched")
ship(product.product_tmpl_id.with_env(env), "never_touched")
ship(env["product.supplierinfo"].create({
    "partner_id": vendor.id, "price": 7, "product_tmpl_id": product.product_tmpl_id.id,
}), "never_touched")  # fmt: skip
for model in ("res.partner.category", "product.category", "project.project", "project.task.type",
              "project.tags", "hr.employee", "hr.department", "crm.team"):  # fmt: skip
    ship(env[model].create({"name": f"Demo {model}"}), "never_touched")
for model in ("account.journal", "account.tax"):
    ship(env[model].search([], limit=1).copy({"name": f"Demo {model}"}), "never_touched")
ship(env["ir.sequence"].create({"name": "Demo numbers"}), "never_touched")

# Set-up: it goes when nobody changed or uses it.
state("gone_never_touched")
state("changed").name = "My state"
mine.state_id = state("in_a_field")
mine.x_state = state("in_a_field_of_theirs")
mine.x_states = state("in_many_to_many")
mine.x_per_company = state("in_a_field_per_company")
mine.x_about = f"res.country.state,{state('in_a_reference').id}"
me["ir.attachment"].create({
    "name": "map.txt", "raw": b"x", "res_model": "res.country.state",
    "res_id": state("with_a_file").id,
})  # fmt: skip
partners = env.ref("base.model_res_partner").id
for way in ("gone_never_touched", "changed"):
    mail = ship(env["mail.template"].create({"name": f"Mail {way}", "model_id": partners}), way)
    if way == "changed":
        mail.subject = "Our own words"
kind = ship(env["mail.activity.type"].create({"name": "Call"}), "in_a_property")
me["project.project"].create({
    "name": "With a property", "task_properties_definition": [
        {"name": "kind", "string": "Kind", "type": "many2one", "comodel": "mail.activity.type"}],
})  # fmt: skip

# OpenUpgrade deletes this one by its name.
upsell = env.ref("sale.mail_act_sale_upsell").with_env(me)
upsell.name = "Our upsell"
print("OWN", upsell._table, "changed_and_deleted_by_name", upsell.id)
env.cr.commit()
print("OWN done")
