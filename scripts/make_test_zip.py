"""Make a filled Odoo 18.0 Community backup zip, to try the tool with by hand.

    python scripts/make_test_zip.py <out.zip>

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

SERIES = "18.0"
APPS = ["sale_management", "purchase", "stock", "account", "project", "website", "l10n_nl"]

CUSTOMER = """\
from odoo import Command, fields

company, today, nl = env.ref('base.demo_company_nl'), fields.Date.today(), env.ref('base.nl')
env = env(context=dict(env.context, allowed_company_ids=company.ids))
assert company.chart_template == 'nl', company.chart_template

def tax(kind):
    return env['account.tax'].search([('company_id', '=', company.id), ('amount', '=', 21),
        ('type_tax_use', '=', kind), ('amount_type', '=', 'percent')], limit=1)

def partner(name):
    return env['res.partner'].create({'name': name, 'is_company': True, 'country_id': nl.id})

def validate(picking):
    for move in picking.move_ids:
        move.write({'quantity': move.product_uom_qty, 'picked': True})
    picking.button_validate()
    assert picking.state == 'done', picking.state

def pay(move):
    env['account.payment.register'].with_context(
        active_model='account.move', active_ids=move.ids).create({})._create_payments()
    assert move.payment_state in ('paid', 'in_payment'), move.payment_state

customer, vendor = partner('Test Customer BV'), partner('Test Vendor BV')
product = env['product.product'].create({'name': 'Test Widget', 'type': 'consu',
    'is_storable': True, 'list_price': 50, 'standard_price': 30, 'invoice_policy': 'order',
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
    'groups_id': [Command.set([env.ref('base.group_user').id,
                               env.ref('sales_team.group_sale_salesman').id])]})
env.cr.commit()
print('OOM made', invoices.mapped('amount_total'), bill.amount_total, product.qty_available)
"""


def main(out: Path) -> None:
    runner = DockerRunner()
    with tempfile.TemporaryDirectory() as tmp:
        job = Path(tmp) / f"testzip{secrets.token_hex(3)}"
        job.mkdir()
        try:
            runner.make_demo(job, SERIES, APPS, CUSTOMER)
            runner.pack(job, out, SERIES)
        except RunError as exc:
            logs = sorted(job.rglob(f"demo-{SERIES}.log"))
            sys.exit(f"{exc}\n{logs[0].read_text()[-3000:] if logs else ''}")
        finally:
            runner.cleanup(job)
    print(f"{out} ({out.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]).resolve())
