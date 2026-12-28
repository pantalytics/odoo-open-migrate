account = env["pan.sendcloud.account"].search([])
assert len(account) == 1 and not account.connected
assert (account.sudo().public_key, account.sudo().secret_key) == ("pub", "HUSH")
from odoo.tests import new_test_user  # noqa: E402

user = new_test_user(env, "stock", groups="stock.group_stock_manager")
assert "secret_key" not in account.with_user(user).fields_get()  # only an administrator
assert "HUSH" not in " ".join(said)
assert env["delivery.carrier"].search_count([("delivery_type", "=", "fixed")]) >= 3
