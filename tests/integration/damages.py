"""Ways to damage a customer's data, each as SQL on an upgraded 19.0 database, and the check
that must fail (test_docker_damage.py). The first thirteen are the ones an outside review
made by hand and our checks did not see."""

ADMIN = (
    "(SELECT res_id FROM ir_model_data WHERE module = 'base' AND name = 'group_system' "
    "AND model = 'res.groups')"
)
OWN = (
    "NOT EXISTS (SELECT 1 FROM ir_model_data d WHERE d.model = '{0}' AND d.res_id = {1}.id "
    "AND d.module <> '__export__')"
)

DAMAGES: dict[str, tuple[int, str]] = {
    # -- the review's --------------------------------------------------------------------
    "partner names": (13, "UPDATE res_partner SET name = name || 'x'"),
    "partner emails": (13, "UPDATE res_partner SET email = 'a@example.com' WHERE email <> ''"),
    "invoices to another customer": (
        13, "UPDATE account_move SET partner_id = (SELECT max(id) FROM res_partner) "
        "WHERE move_type = 'out_invoice'"),
    "order prices times ten": (13, "UPDATE sale_order_line SET price_unit = price_unit * 10"),
    "orders cancelled": (13, "UPDATE sale_order SET state = 'cancel'"),
    "product prices zero": (13, "UPDATE product_template SET list_price = 0"),
    "tax rates": (13, "UPDATE account_tax SET amount = amount + 1"),
    "taxes off invoices": (13, "DELETE FROM account_move_line_account_tax_rel"),
    "invoices paid": (13, "UPDATE account_move SET payment_state = 'paid'"),
    "bank numbers": (13, "UPDATE res_partner_bank SET acc_number = acc_number || '0'"),
    "attachments on other records": (
        13, "UPDATE ir_attachment SET res_id = res_id + 1 WHERE res_model = 'res.partner'"),
    "contacts archived": (13, "UPDATE res_partner SET active = false"),
    "everybody administrator": (
        6, "INSERT INTO res_groups_users_rel (gid, uid) SELECT " + ADMIN + ", id FROM res_users "
        "WHERE active ON CONFLICT DO NOTHING"),
    # -- users and rights ----------------------------------------------------------------
    "every group gives the administrator's rights": (
        6, "INSERT INTO res_groups_implied_rel (gid, hid) SELECT res_id, " + ADMIN +
        " FROM ir_model_data WHERE module = 'base' AND name = 'group_user' "
        "AND model = 'res.groups' ON CONFLICT DO NOTHING"),
    "portal user made internal": (
        6, "INSERT INTO res_groups_users_rel (gid, uid) SELECT d.res_id, u.id FROM ir_model_data d, "
        "res_users u WHERE d.module = 'base' AND d.name = 'group_user' AND d.model = 'res.groups' "
        "AND u.login = 'portal.customer@example.com'"),
    "passwords": (6, "UPDATE res_users SET password = 'x' WHERE password <> ''"),
    "a user switched off": (
        6, "UPDATE res_users SET active = false WHERE login = 'sales@example.com'"),
    "a user more": (
        6, "INSERT INTO res_users (login, active, partner_id, company_id, notification_type) "
        "SELECT 'new@example.com', true, partner_id, company_id, 'email' FROM res_users "
        "WHERE login = 'sales@example.com'"),
    "access rule switched off": (13, "UPDATE ir_rule SET active = false"),
    "a module's access rule switched off": (
        13, "UPDATE ir_rule t SET active = false WHERE t.active AND EXISTS (SELECT 1 FROM "
        "ir_model_data d WHERE d.model = 'ir.rule' AND d.res_id = t.id AND d.noupdate)"),
    "access rule lets all through": (
        13, "UPDATE ir_rule t SET domain_force = '[]' WHERE " + OWN.format("ir.rule", "t")),
    "own access rights widened": (
        13, "UPDATE ir_model_access t SET perm_unlink = true WHERE "
        + OWN.format("ir.model.access", "t")),
    # -- sales and purchase --------------------------------------------------------------
    "order dates": (13, "UPDATE sale_order SET date_order = date_order + interval '1 day'"),
    "discounts": (13, "UPDATE sale_order_line SET discount = 0"),
    "delivered quantities": (13, "UPDATE sale_order_line SET qty_delivered = qty_delivered + 1"),
    "taxes off order lines": (13, "DELETE FROM account_tax_sale_order_line_rel"),
    "purchase prices": (13, "UPDATE purchase_order_line SET price_unit = price_unit + 0.01"),
    "vendor prices": (13, "UPDATE product_supplierinfo SET price = 0"),
    "price list": (13, "UPDATE product_pricelist_item SET percent_price = 50"),
    "one lead's revenue": (
        13, "UPDATE crm_lead SET expected_revenue = expected_revenue + 1 "
        "WHERE id = (SELECT max(id) FROM crm_lead)"),
    "lead stage": (13, "UPDATE crm_lead SET stage_id = (SELECT min(id) FROM crm_stage)"),
    "discount codes": (13, "UPDATE loyalty_rule SET code = code || 'x' WHERE code <> ''"),
    # -- accounting ----------------------------------------------------------------------
    "payment terms": (13, "UPDATE account_payment_term_line SET value_amount = 1"),
    "due dates": (13, "UPDATE account_move_line SET date_maturity = date_maturity + 30"),
    "currency rates": (13, "UPDATE res_currency_rate SET rate = rate * 1.01"),
    "analytic amounts": (13, "UPDATE account_analytic_line SET amount = -amount"),
    "analytic distribution": (
        13, "UPDATE account_move_line SET analytic_distribution = '{\"1\": 100}' "
        "WHERE display_type = 'product'"),
    "bank statement lines": (13, "UPDATE account_bank_statement_line SET amount = amount + 1"),
    "payments on another journal": (
        13, "UPDATE account_payment SET journal_id = (SELECT min(id) FROM account_journal "
        "WHERE type = 'cash')"),
    "matched payments": (13, "UPDATE account_partial_reconcile SET amount = amount / 2"),
    "invoice references": (13, "UPDATE account_move SET ref = NULL"),
    # -- products and stock ---------------------------------------------------------------
    "barcodes": (13, "UPDATE product_product SET barcode = NULL"),
    "cost price of one company": (13, "UPDATE product_product SET standard_price = '{\"1\": 1}'"),
    "stock moves": (13, "UPDATE stock_move SET quantity = quantity + 1 WHERE state = 'done'"),
    "stock moves to another place": (
        13, "UPDATE stock_move SET location_dest_id = location_id WHERE state = 'done'"),
    "parts lists": (13, "UPDATE mrp_bom_line SET product_qty = product_qty * 2"),
    "reordering rules": (13, "UPDATE stock_warehouse_orderpoint SET product_min_qty = 0"),
    # -- work ------------------------------------------------------------------------------
    "timesheet hours": (
        13, "UPDATE account_analytic_line SET unit_amount = unit_amount + 0.25 "
        "WHERE project_id IS NOT NULL"),
    "timesheets on another task": (
        13, "UPDATE account_analytic_line SET task_id = (SELECT max(id) FROM project_task) "
        "WHERE task_id IS NOT NULL"),
    "tasks without people": (13, "DELETE FROM project_task_user_rel"),
    "task deadlines": (13, "UPDATE project_task SET date_deadline = date_deadline + interval '1 day'"),
    "task stages": (13, "UPDATE project_task SET stage_id = NULL"),
    "recurring tasks": (13, "UPDATE project_task_recurrence SET repeat_interval = 5"),
    "recurring meetings": (13, "UPDATE calendar_recurrence SET count = count + 1"),
    "leave": (13, "UPDATE hr_leave SET state = 'refuse'"),
    "expenses": (13, "UPDATE hr_expense SET total_amount = total_amount * 2"),
    "attendance": (13, "UPDATE hr_attendance SET check_out = check_out + interval '1 hour'"),
    # -- contacts --------------------------------------------------------------------------
    "tags off contacts": (13, "DELETE FROM res_partner_res_partner_category_rel"),
    "contacts under another company": (
        13, "UPDATE res_partner SET parent_id = (SELECT min(id) FROM res_partner) "
        "WHERE parent_id IS NOT NULL"),
    "two contacts swapped": (
        13, "WITH two AS (SELECT min(id) AS a, max(id) AS b FROM res_partner WHERE phone LIKE "
        "'+31 20 555%') UPDATE res_partner p SET phone = o.phone FROM two, res_partner o "
        "WHERE (p.id, o.id) IN ((two.a, two.b), (two.b, two.a))"),
    "own field emptied": (13, "UPDATE res_partner SET x_customer_code = NULL"),
    "own table": (13, "UPDATE x_machine SET x_hours = x_hours + 1"),
    "links of an own table": (13, "DELETE FROM x_res_partner_category_x_machine_rel"),
    "payment term per company": (13, "UPDATE res_partner SET property_payment_term_id = NULL"),
    # -- talk and files ----------------------------------------------------------------------
    "chatter on another record": (
        13, "UPDATE mail_message SET res_id = res_id + 1 WHERE model = 'project.task'"),
    "chatter text": (13, "UPDATE mail_message SET body = '' WHERE model = 'project.task'"),
    "one message gone": (
        1, "DELETE FROM mail_message WHERE id = (SELECT max(id) FROM mail_message "
        "WHERE model = 'project.task' AND body LIKE '%Important note%')"),
    "followers": (13, "UPDATE mail_followers SET partner_id = (SELECT min(id) FROM res_partner) "
        "WHERE id = (SELECT max(id) FROM mail_followers WHERE res_model = 'project.task')"),
    "a follower gone": (1, "DELETE FROM mail_followers WHERE res_model = 'project.task'"),
    "file contents": (5, "UPDATE ir_attachment SET checksum = 'x' WHERE name LIKE 'file-%'"),
    "pictures": (5, "UPDATE ir_attachment SET checksum = 'x' WHERE res_field = 'image_1920' "
        "AND res_model = 'res.partner'"),
    # -- set-up ------------------------------------------------------------------------------
    "translations": (13, "UPDATE product_template SET name = name - 'nl_NL'"),
    "number series": (13, "UPDATE ir_sequence SET prefix = 'Z' || coalesce(prefix, '')"),
    "next number": (
        13, "SELECT setval('ir_sequence_' || lpad(id::text, 3, '0'), 1, false) FROM ir_sequence "
        "WHERE code = 'sale.order'"),
    "website pages offline": (13, "UPDATE website_page SET is_published = false"),
    "website page text": (
        13, "UPDATE ir_ui_view SET arch_db = jsonb_build_object('en_US', '<div>x</div>') "
        "WHERE key = 'website.test_page'"),
    "blog posts": (13, "UPDATE blog_post SET content = jsonb_build_object('en_US', '')"),
    "event registrations": (13, "UPDATE event_registration SET state = 'cancel'"),
    "saved filters": (13, "UPDATE ir_filters SET domain = '[]'"),
    "automation switched off": (13, "UPDATE base_automation SET active = false"),
    "a server action open to everybody": (13, "DELETE FROM ir_act_server_group_rel"),
    "own server action": (
        13, "UPDATE ir_act_server t SET code = 'pass' WHERE " + OWN.format("ir.actions.server", "t")),
    "mailing lists": (13, "UPDATE mailing_subscription SET opt_out = true"),
    # Same number of records, but not the same ones.
    "an order replaced by another": (
        1, "WITH gone AS (DELETE FROM x_machine WHERE id = (SELECT max(id) FROM x_machine) "
        "RETURNING id) INSERT INTO x_machine (id, x_name) SELECT id + 1000, 'other' FROM gone"),
}  # fmt: skip
