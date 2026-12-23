"""Make a filled Odoo Community backup zip, to try the tool with by hand.

    python scripts/make_test_zip.py <out.zip> [16.0 | 17.0 | 18.0 | 19.0]

18.0 is the default; 17.0 goes through two hops, 16.0 through all three; 19.0
is for the hop to 20.0, which is off by default (docs/spikes/hop_19_20.md).

Needs Docker. Odoo's demo data with sales, purchase, stock, accounting,
project, website and l10n_nl (docs/plan.md, "The test set"), plus records of
a customer's kind (no xml id), so the quality checks have something to
compare. Those are in "NL Company", which l10n_nl's demo data makes with the
Dutch chart; the main company always gets the generic one from account's.
The zip is not committed: make it when needed.
"""

import secrets
import sys
import tempfile
from pathlib import Path

from odoo_open_migrate.runner import RunError
from odoo_open_migrate.runner.docker import DockerRunner

APPS = ["sale_management", "purchase", "stock", "account", "project", "website", "l10n_nl"]

CUSTOMER = """\
from odoo import Command, fields

company, today, nl = env.ref('COMPANY'), fields.Date.today(), env.ref('base.nl')
env = env(context=dict(env.context, allowed_company_ids=company.ids))
assert company.CHART, company.name
if not env['stock.warehouse'].search([('company_id', '=', company.id)]):  # 19.0 makes none
    env['stock.warehouse'].create({'name': 'NL', 'code': 'NL', 'company_id': company.id})

def tax(kind):
    return env['account.tax'].search([('company_id', '=', company.id), ('amount', '=', 21),
        ('type_tax_use', '=', kind), ('amount_type', '=', 'percent')], limit=1)

def partner(name):
    return env['res.partner'].create({'name': name, 'is_company': True, 'country_id': nl.id})

def validate(picking):
    for move in picking.move_ids:
        move.write(DONE)
    picking.button_validate()
    assert picking.state == 'done', picking.state

def pay(move):
    env['account.payment.register'].with_context(
        active_model='account.move', active_ids=move.ids).create({})._create_payments()
    assert move.payment_state in ('paid', 'in_payment'), move.payment_state

customer, vendor = partner('Test Customer BV'), partner('Test Vendor BV')
product = env['product.product'].create({'name': 'Test Widget', STORABLE,
    'list_price': 50, 'standard_price': 30, 'invoice_policy': 'order',
    'taxes_id': [Command.set(tax('sale').ids)],
    'supplier_taxes_id': [Command.set(tax('purchase').ids)]})

# Bought and received: 20. The bill is posted and stays open.
purchase = env['purchase.order'].create({'partner_id': vendor.id, 'order_line': [
    Command.create({'product_id': product.id, 'product_qty': 20, 'price_unit': 30})]})
purchase.button_confirm()
validate(purchase.picking_ids)
purchase.action_create_invoice()
bill = purchase.invoice_ids
bill.write({'invoice_date': today, 'ref': 'TEST-BILL-1'})
bill.action_post()

# Sold, delivered and invoiced twice: one paid, one open.
invoices = env['account.move']
for quantity in (2, 3):
    order = env['sale.order'].create({'partner_id': customer.id, 'order_line': [
        Command.create({'product_id': product.id, 'product_uom_qty': quantity})]})
    order.action_confirm()
    validate(order.picking_ids)
    invoice = order._create_invoices()
    invoice.action_post()
    invoices += invoice
pay(invoices[0])

project = env['project.project'].create({'name': 'Test Project', 'partner_id': customer.id})
task = env['project.task'].create({'name': 'Test Task', 'project_id': project.id})
task.message_post(body='A note on the task')
for record in (customer, task, invoices[1]):
    env['ir.attachment'].create({'name': 'note.txt', 'raw': b'kept across the hop',
                                 'res_model': record._name, 'res_id': record.id})
env['website.page'].create({'name': 'Test page', 'url': '/test-page', 'type': 'qweb',
    'key': 'website.test_page', 'is_published': True,
    'website_id': env['website'].search([], limit=1).id,
    'arch': '<t t-name="website.test_page"><t t-call="website.layout">'
            '<div id="wrap"><h1>Test page</h1></div></t></t>'})
env['res.users'].create({'name': 'Test Clerk', 'login': 'clerk@example.com',
    'GROUPS': [Command.set([env.ref('base.group_user').id,
                               env.ref('sales_team.group_sale_salesman').id])]})
env.cr.commit()
print('OOM made', invoices.mapped('amount_total'), bill.amount_total, product.qty_available)
"""

# What the script calls by another name per version.
WORDS = {
    "16.0": {
        "COMPANY": "l10n_nl.demo_company_nl",
        "CHART": "chart_template_id",
        "STORABLE": "'detailed_type': 'product'",
        "DONE": "{'quantity_done': move.product_uom_qty}",
        "GROUPS": "groups_id",
    },
    "17.0": {
        "COMPANY": "l10n_nl.demo_company_nl",
        "CHART": "chart_template == 'nl'",
        "STORABLE": "'detailed_type': 'product'",
        "DONE": "{'quantity': move.product_uom_qty, 'picked': True}",
        "GROUPS": "groups_id",
    },
    "18.0": {
        "COMPANY": "base.demo_company_nl",
        "CHART": "chart_template == 'nl'",
        "STORABLE": "'type': 'consu', 'is_storable': True",
        "DONE": "{'quantity': move.product_uom_qty, 'picked': True}",
        "GROUPS": "groups_id",
    },
    "19.0": {
        "COMPANY": "base.demo_company_nl",
        "CHART": "chart_template == 'nl'",
        "STORABLE": "'type': 'consu', 'is_storable': True",
        "DONE": "{'quantity': move.product_uom_qty, 'picked': True}",
        "GROUPS": "group_ids",
    },
}


def main(out: Path, series: str) -> None:
    script = CUSTOMER
    for word, value in WORDS[series].items():
        script = script.replace(word, value)
    runner = DockerRunner()
    with tempfile.TemporaryDirectory() as tmp:
        job = Path(tmp) / f"testzip{secrets.token_hex(3)}"
        job.mkdir()
        try:
            runner.make_demo(job, series, APPS, script)
            runner.pack(job, out, series)
        except RunError as exc:
            logs = sorted(job.rglob(f"demo-{series}.log"))
            sys.exit(f"{exc}\n{logs[0].read_text()[-3000:] if logs else ''}")
        finally:
            runner.cleanup(job)
    print(f"{out} ({out.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3) or sys.argv[2:] not in ([], *([s] for s in WORDS)):
        sys.exit(__doc__)
    main(Path(sys.argv[1]).resolve(), (sys.argv[2:] or ["18.0"])[0])
