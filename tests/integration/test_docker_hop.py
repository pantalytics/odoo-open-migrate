"""One real hop in Docker: an 18.0 demo database to 19.0 (docs/plan.md 7, done 2).

Runs only with OOM_DOCKER=1 and a Docker daemon; pulls the official images
through the mirror. About five minutes on 4 vCPU when the images are here.

    OOM_DOCKER=1 pytest -m docker -s tests/integration
"""

import os
import secrets
import time
import zipfile

import pytest

from odoo_open_migrate import backup
from odoo_open_migrate.compare import quality
from odoo_open_migrate.runner.docker import DockerRunner

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="set OOM_DOCKER=1 to run"),
]

MODULES = ["base", "sale_management", "stock", "account"]

# Records of a customer's kind (no xml id) on top of the demo data, so the
# checks compare something: a partner with a file, a confirmed and invoiced
# sale, stock on hand, a user.
CUSTOMER = """\
partner = env['res.partner'].create({'name': 'Test Customer BV', 'is_company': True})
env['ir.attachment'].create({'name': 'note.txt', 'raw': b'kept across the hop',
                             'res_model': 'res.partner', 'res_id': partner.id})
product = env['product.product'].create({'name': 'Test Widget', 'type': 'consu',
                                         'is_storable': True, 'list_price': 50,
                                         'invoice_policy': 'order'})
order = env['sale.order'].create({'partner_id': partner.id,
    'order_line': [(0, 0, {'product_id': product.id, 'product_uom_qty': 2})]})
order.action_confirm()
invoice = order._create_invoices()
invoice.action_post()
stock = env['stock.warehouse'].search([('company_id', '=', env.company.id)], limit=1).lot_stock_id
env['stock.quant']._update_available_quantity(product, stock, 10)
env['res.users'].create({'name': 'Test Clerk', 'login': 'clerk@example.com',
    'groups_id': [(6, 0, [env.ref('sales_team.group_sale_salesman').id])]})
env.cr.commit()
print('OOM customer data', partner.id, order.name, invoice.name, invoice.amount_total)
"""


def test_hop_18_to_19(tmp_path):
    runner = DockerRunner(runtime=os.environ.get("OOM_JOB_RUNTIME", ""))
    tag = secrets.token_hex(3)
    seed, job, back = (tmp_path / f"{name}{tag}" for name in ("seed", "job", "back"))
    for folder in (seed, job, back):
        folder.mkdir()
    source_zip, result_zip = tmp_path / "demo-18.zip", job / "result.zip"
    times: dict[str, float] = {}

    def step(name, fn, *args):
        start = time.monotonic()
        out = fn(*args)
        times[name] = time.monotonic() - start
        return out

    try:
        step("demo 18.0", runner.make_demo, seed, "18.0", MODULES, CUSTOMER)
        step("pack 18.0", runner.pack, seed, source_zip, "18.0")
        runner.cleanup(seed)
        assert backup.read(source_zip).major == 18

        step("restore", runner.restore, job, source_zip)
        rows = runner.query(
            job, "ref", "SELECT count(*) AS n FROM res_partner WHERE name = 'Test Customer BV'"
        )
        assert rows == [{"n": 1}]
        # The job's network is internal: a container on it reaches PostgreSQL by name, nothing out.
        net, db = runner.names(job)["net"], runner.names(job)["db"]
        probe = (
            "import socket, sys\n"
            f"socket.create_connection(({db!r}, 5432), 5).close()\n"
            "try:\n    socket.create_connection(('1.1.1.1', 443), 5)\n"
            "except OSError:\n    sys.exit(0)\nsys.exit(3)\n"
        )
        image = runner.image("odoo:19.0")
        egress = runner.docker(
            *("run", "--rm", "--network", net, "--entrypoint", "python3", image, "-c", probe),
            check=False,
        )
        assert egress.returncode == 0, (egress.returncode, egress.stderr)
        step("snapshot", runner.snapshot, job, 0)
        result = step("hop 18.0 to 19.0", runner.hop, job, ("18.0", "19.0"), [], [], [], True)
        assert result.ok, result.error_tail
        assert result.log.exists()
        checks = step("quality", lambda: quality(runner, job, [result.log], hops=["18.0 to 19.0"]))
        step("pack 19.0", runner.pack, job, result_zip, "19.0")
        # The result restores like any backup, as 19.0, with the customer's partner.
        step("restore 19.0", runner.restore, back, result_zip)
        base = runner.query(
            back, "ref", "SELECT latest_version AS v FROM ir_module_module WHERE name = 'base'"
        )
        partner = runner.query(
            back, "ref", "SELECT count(*) AS n FROM res_partner WHERE name = 'Test Customer BV'"
        )
    finally:
        for folder in (seed, job, back):
            runner.cleanup(folder)

    packed = backup.read(result_zip)
    with zipfile.ZipFile(result_zip) as zf:
        names = zf.namelist()

    print("\n--- times")
    for name, seconds in times.items():
        print(f"{name:20} {seconds:6.0f} s")
    print(f"hop (runner's clock) {result.seconds:6.0f} s")
    print("--- checks")
    for c in checks:
        print(f"{c['n']:2} {c['ok']!s:5} {c['name']}: {c['detail'][:400]}")
    print(f"--- result: {result_zip.stat().st_size} bytes, {len(names)} files, {packed.version}")

    checks = {c["n"]: c for c in checks}
    assert sorted(checks) == [*range(1, 11), 13, 14]
    assert checks[7]["ok"] is not None and checks[10]["ok"] is None
    for n in (1, 2, 3, 4, 5, 6, 8, 9, 13, 14):
        assert checks[n]["ok"], checks[n]
    assert packed.major == 19 and packed.edition == backup.COMMUNITY
    assert base[0]["v"].startswith("19.0.") and partner == [{"n": 1}]
    assert names[0] == "dump.sql" and "manifest.json" in names
    assert any(n.startswith("filestore/") for n in names)
