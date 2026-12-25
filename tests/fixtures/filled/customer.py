"""Records of a customer's kind on every app of tests/integration/test_docker_damage.py, for
Odoo 16.0 to 19.0, run in `odoo shell`. Each part commits by itself; the last line says which
parts failed on this version."""

import datetime

from odoo import Command, fields

today = fields.Date.today()
nl = env.ref("base.nl")
admin = env.ref("base.user_admin")
env = env(
    user=admin.id,
    su=True,
    context=dict(env.context, tracking_disable=False, mail_create_nosubscribe=False),
)
SERIES = int(env["ir.module.module"].search([("name", "=", "base")]).latest_version.split(".")[0])
done, failed, K = [], [], {}


def part(fn):
    try:
        fn()
        env.flush_all()
        env.cr.commit()
        done.append(fn.__name__)
    except Exception as e:
        env.cr.rollback()
        env.invalidate_all()
        failed.append((fn.__name__, repr(e)[:300]))
    return fn


def vals(model, **kw):
    return {k: v for k, v in kw.items() if k in env[model]._fields}


def mk(model, **kw):
    return env[model].create(vals(model, **kw))


G = "groups_id" if SERIES < 19 else "group_ids"


@part
def partners():
    K["p"] = env["res.partner"]
    for i in range(30):
        c = mk(
            "res.partner",
            name=f"Customer {i} Ltd",
            is_company=True,
            country_id=nl.id,
            phone=f"+31 20 555 {i:04d}",
            mobile=f"+31 6 1234 {i:04d}" if i % 3 else False,
            email=f"info{i}@customer.example.com",
            vat=False,
            street=f"Street {i}",
            city="Utrecht",
            zip="3511 AA",
            ref=f"K{i}",
            comment="<p>note</p>",
            lang="en_US",
        )
        K["p"] |= c
        mk(
            "res.partner",
            name=f"Person {i}",
            parent_id=c.id,
            type="contact",
            email=f"c{i}@customer.example.com",
            function="Buyer",
            mobile="0612345678",
        )
        mk("res.partner", name=f"Delivery {i}", parent_id=c.id, type="delivery", street="Quay 1")
    K["tag"] = mk("res.partner.category", name="VIP")
    K["p"][:10].write({"category_id": [Command.link(K["tag"].id)]})
    K["p"][3].active = False
    K["p"][:4].write({"user_id": admin.id})


@part
def banks():
    for i in range(5):
        mk("res.partner.bank", acc_number=f"NL91ABNA041716430{i}", partner_id=K["p"][i].id)


@part
def reused_demo():
    # demo records the customer made his own
    p = env.ref("base.res_partner_2", raise_if_not_found=False)
    if p:
        p.write({"name": "Reused Ltd", "email": "reused@example.com"})
    q = env.ref("base.res_partner_3", raise_if_not_found=False)
    K["demo_partner"] = q


@part
def custom_fields():
    m = env["ir.model"]._get("res.partner")
    F = env["ir.model.fields"]
    F.create(
        {
            "name": "x_customer_code",
            "field_description": "Customer code",
            "model_id": m.id,
            "ttype": "char",
        }
    )
    F.create(
        {"name": "x_rebate", "field_description": "Rebate", "model_id": m.id, "ttype": "float"}
    )
    F.create(
        {
            "name": "x_country_code",
            "field_description": "Country code",
            "model_id": m.id,
            "ttype": "char",
            "related": "country_id.code",
        }
    )
    F.create(
        {
            "name": "x_length",
            "field_description": "Length",
            "model_id": m.id,
            "ttype": "integer",
            "compute": "for r in self: r['x_length'] = len(r.name or '')",
            "depends": "name",
            "store": True,
        }
    )
    mm = env["ir.model"].create({"name": "Machine", "model": "x_machine", "state": "manual"})
    F.create(
        {
            "name": "x_partner_id",
            "field_description": "Customer",
            "model_id": mm.id,
            "ttype": "many2one",
            "relation": "res.partner",
        }
    )
    F.create({"name": "x_hours", "field_description": "Hours", "model_id": mm.id, "ttype": "float"})
    env["ir.model.access"].create(
        {
            "name": "x_machine",
            "model_id": mm.id,
            "group_id": env.ref("base.group_user").id,
            "perm_read": True,
            "perm_write": True,
            "perm_create": True,
        }
    )
    F.create(
        {
            "name": "x_tags",
            "field_description": "Tags",
            "model_id": mm.id,
            "ttype": "many2many",
            "relation": "res.partner.category",
        }
    )


@part
def custom_data():
    for i, p in enumerate(K["p"][:20]):
        p.write({"x_customer_code": f"C{i:03d}", "x_rebate": i * 1.5})
        env["x_machine"].create(
            {
                "x_name": f"Machine {i}",
                "x_partner_id": p.id,
                "x_hours": 12.5 * i,
                "x_tags": [Command.link(K["tag"].id)],
            }
        )


@part
def products():
    K["prod"] = env["product.product"]
    cat = K["cat"] = mk("product.category", name="Parts")
    st = {"type": "consu", "is_storable": True} if SERIES >= 18 else {"detailed_type": "product"}
    for i in range(12):
        K["prod"] |= env["product.product"].create(
            {
                "name": f"Part {i}",
                "default_code": f"PART-{i}",
                "list_price": 10.0 + i,
                "standard_price": 5.0 + i,
                "categ_id": cat.id,
                "barcode": f"87112312{i:05d}",
                "weight": 1.25,
                "description_sale": "fine",
                **st,
            }
        )
    a = mk("product.attribute", name="Paint")
    vs = [
        env["product.attribute.value"].create({"name": n, "attribute_id": a.id})
        for n in ("Red", "Blue")
    ]
    t = env["product.template"].create(
        {
            "name": "Painted thing",
            "list_price": 99,
            "attribute_line_ids": [
                Command.create(
                    {"attribute_id": a.id, "value_ids": [Command.set([v.id for v in vs])]}
                )
            ],
        }
    )
    t.product_variant_ids[0].product_template_attribute_value_ids.write({"price_extra": 7.5})
    for i, p in enumerate(K["prod"][:6]):
        env["product.supplierinfo"].create(
            {
                "partner_id": K["p"][10 + i].id,
                "product_tmpl_id": p.product_tmpl_id.id,
                "price": 3.33 + i,
                "min_qty": 5,
                "delay": 7,
            }
        )
    pl = K["pl"] = mk("product.pricelist", name="Wholesale")
    env["product.pricelist.item"].create(
        {
            "pricelist_id": pl.id,
            "compute_price": "percentage",
            "percent_price": 12.5,
            "applied_on": "3_global",
        }
    )
    env["product.pricelist.item"].create(
        {
            "pricelist_id": pl.id,
            "compute_price": "fixed",
            "fixed_price": 42.0,
            "applied_on": "1_product",
            "product_tmpl_id": K["prod"][0].product_tmpl_id.id,
        }
    )


@part
def translations():
    env["res.lang"]._activate_lang("nl_NL")
    K["prod"][0].with_context(lang="nl_NL").name = "Onderdeel nul"
    K["prod"][1].with_context(lang="nl_NL").description_sale = "Nederlandse tekst"


@part
def company_dependent():
    K["p"][0].write(
        {"property_payment_term_id": env["account.payment.term"].search([], limit=1).id}
    )
    if "property_product_pricelist" in env["res.partner"]._fields:
        K["p"][1].write({"property_product_pricelist": K["pl"].id})


@part
def terms():
    f = "nb_days" if SERIES >= 17 else "days"
    l1 = {"value": "percent", "value_amount": 30, f: 0}
    l2 = {
        "value": "percent" if SERIES >= 17 else "balance",
        "value_amount": 70 if SERIES >= 17 else 0,
        f: 30,
    }
    K["term"] = env["account.payment.term"].create(
        {"name": "30/70", "line_ids": [Command.create(l1), Command.create(l2)]}
    )


@part
def currency():
    usd = env.ref("base.EUR")
    usd.active = True
    for d, r in (("2024-01-01", 1.1), ("2025-01-01", 1.05)):
        env["res.currency.rate"].create(
            {"currency_id": usd.id, "name": d, "rate": r, "company_id": env.company.id}
        )


@part
def analytic():
    plan = mk("account.analytic.plan", name="Departments")
    K["aa"] = mk("account.analytic.account", name="Workshop", plan_id=plan.id, code="WP")
    for i in range(4):
        env["account.analytic.line"].create(
            {
                "name": f"Booking {i}",
                "account_id": K["aa"].id,
                "amount": -12.5 * i,
                "unit_amount": i,
                "date": today,
            }
        )


@part
def sales():
    K["so"] = env["sale.order"]
    for i in range(8):
        so = env["sale.order"].create(
            {
                "partner_id": K["p"][i].id,
                "client_order_ref": f"PO{i}",
                "pricelist_id": K["pl"].id if i % 2 or SERIES < 17 else False,
                "payment_term_id": K["term"].id,
                "order_line": [
                    Command.create(
                        {
                            "product_id": K["prod"][i].id,
                            "product_uom_qty": i + 1,
                            "price_unit": 12.34 + i,
                            "discount": 5 if i % 2 else 0,
                        }
                    ),
                    Command.create({"display_type": "line_note", "name": "remark"}),
                ],
            }
        )
        if i < 6:
            so.action_confirm()
        if i == 7:
            so.with_context(disable_cancel_warning=True).action_cancel()
        K["so"] |= so


@part
def invoices():
    K["inv"] = env["account.move"]
    if not env["account.journal"].search(
        [("type", "=", "sale"), ("company_id", "=", env.company.id)]
    ):
        env.ref("l10n_nl.l10nnl_chart_template").try_loading(company=env.company)  # 16.0
    for so in K["so"][:4]:
        for l in so.order_line.filtered("product_id"):
            l.qty_delivered = l.product_uom_qty
    for i in range(6):
        inv = env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": K["p"][i].id,
                "invoice_date": today,
                "ref": f"REF{i}",
                "invoice_payment_term_id": K["term"].id if i == 2 else False,
                "invoice_line_ids": [
                    Command.create(
                        {"product_id": K["prod"][i].id, "quantity": 2, "price_unit": 100.0 + i}
                    )
                ],
            }
        )
        if i < 5:
            inv.action_post()
        K["inv"] |= inv
    bill = env["account.move"].create(
        {
            "move_type": "in_invoice",
            "partner_id": K["p"][12].id,
            "invoice_date": today,
            "ref": "SUP-1",
            "invoice_line_ids": [
                Command.create({"product_id": K["prod"][2].id, "quantity": 3, "price_unit": 9.99})
            ],
        }
    )
    bill.action_post()
    ref = env["account.move"].create(
        {
            "move_type": "out_refund",
            "partner_id": K["p"][2].id,
            "invoice_date": today,
            "invoice_line_ids": [
                Command.create({"product_id": K["prod"][2].id, "quantity": 1, "price_unit": 50})
            ],
        }
    )
    ref.action_post()


@part
def payments():
    for inv in K["inv"][:2]:
        env["account.payment.register"].with_context(
            active_model="account.move", active_ids=inv.ids
        ).create({})._create_payments()
    j = env["account.journal"].search([("type", "=", "bank")], limit=1)
    env["account.bank.statement.line"].create(
        {
            "journal_id": j.id,
            "date": today,
            "payment_ref": "Transfer 123",
            "amount": 111.0,
            "partner_id": K["p"][5].id,
        }
    )


@part
def purchases():
    for i in range(4):
        po = env["purchase.order"].create(
            {
                "partner_id": K["p"][10 + i].id,
                "partner_ref": f"LR{i}",
                "order_line": [
                    Command.create(
                        {"product_id": K["prod"][i].id, "product_qty": 10, "price_unit": 4.5 + i}
                    )
                ],
            }
        )
        if i < 3:
            po.button_confirm()
        if i < 2:
            for pick in po.picking_ids:
                for m in pick.move_ids:
                    if SERIES < 17:
                        m.quantity_done = m.product_uom_qty
                    else:
                        m.write({"quantity": m.product_uom_qty, "picked": True})
                pick.button_validate()


@part
def crm():
    st = env["crm.stage"].create({"name": "Offer made", "sequence": 9})
    for i in range(8):
        l = mk(
            "crm.lead",
            name=f"Chance {i}",
            type="opportunity",
            partner_id=K["p"][i].id,
            expected_revenue=1000.0 * i,
            probability=10 * i,
            stage_id=st.id,
            user_id=admin.id,
            phone="0201234567",
            mobile="0687654321",
            email_from="x@y.example.com",
            recurring_revenue=10 * i,
        )
        if i == 7:
            l.action_set_lost()
