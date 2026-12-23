# ruff: noqa: F821, SIM905
"""Take Odoo Enterprise's modules out of a database, without their code.

Spike, not the product: docs/spikes/enterprise_to_community.md. For a COPY of
a 19.0 database, on Odoo's own Community image:

    odoo shell -d <copy> --no-http < enterprise_to_community.py
    odoo -d <copy> -u all --stop-after-init
"""

# A record of these models stays, whichever module's xml id it carries: only
# the xml id goes. Without this, uninstalling a module deletes the orders,
# products and contacts it once loaded.
BUSINESS = """
    sale.order
    sale.order.line
    project.project
    project.task
    project.task.type
    res.partner
    res.partner.bank
    product.product
    product.template
    product.pricelist
    product.pricelist.item
    product.attribute
    product.attribute.value
    product.template.attribute.line
    product.template.attribute.value
    product.supplierinfo
    stock.quant
    stock.lot
    stock.package
    stock.move
    stock.picking
    hr.employee
    hr.version
    hr.job
    resource.resource
    resource.calendar
    resource.calendar.attendance
    res.users
    purchase.order
    purchase.order.line
    mrp.bom
    mrp.bom.line
    mrp.production
    mrp.routing.workcenter
    mrp.workcenter
    account.journal
    account.analytic.account
    account.analytic.line
    account.move
    account.move.line
    account.payment
    crm.lead
    calendar.event
    mail.activity
    mail.message
    rating.rating
    website.page
    website.menu
""".split()

cr = env.cr
modules = env["ir.module.module"]
installed = modules.search([("state", "=", "installed")])
known = {m for m in installed.mapped("name") if modules.get_module_info(m)}
# Every installed module this image has no code for. Studio's own module never
# has code: it holds the customer's fields and views, and stays.
gone = sorted(set(installed.mapped("name")) - known - {"studio_customization"})

cr.execute(
    """
    SELECT m.model FROM ir_model m
     WHERE m.state = 'base'
       AND EXISTS (SELECT 1 FROM ir_model_data d
                    WHERE d.model = 'ir.model' AND d.res_id = m.id AND d.module = ANY(%s))
       AND NOT EXISTS (SELECT 1 FROM ir_model_data d
                    WHERE d.model = 'ir.model' AND d.res_id = m.id AND NOT d.module = ANY(%s))
    """,
    [gone, gone],
)
dead = [row[0] for row in cr.fetchall()]

cr.execute("DELETE FROM ir_model_data WHERE module = ANY(%s) AND model = ANY(%s)", [gone, BUSINESS])
kept = cr.rowcount

# Odoo's uninstall drops a table only for a model it has the code of. Before the
# uninstall, or their foreign keys hold on to records it has to remove.
dropped = 0
for model in dead:
    table = model.replace(".", "_")
    cr.execute(
        "SELECT relkind FROM pg_class WHERE relname = %s AND relnamespace = 'public'::regnamespace",
        [table],
    )
    row = cr.fetchone()
    if row:
        cr.execute('DROP {} "{}" CASCADE'.format("VIEW" if row[0] == "v" else "TABLE", table))
        dropped += 1

modules.search([("name", "in", gone)]).module_uninstall()
cr.commit()
print("modules out", len(gone), "tables dropped", dropped, "records kept", kept)
