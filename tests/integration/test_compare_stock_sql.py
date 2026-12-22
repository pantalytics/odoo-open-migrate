"""Check 4's cost prices, read the way 16.0 and 17.0 keep them, on a real PostgreSQL.

OOM_DOCKER=1 pytest tests/integration/test_compare_stock_sql.py   (about ten seconds)
"""

import os

import pytest

from odoo_open_migrate import compare_stock

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="needs OOM_DOCKER=1"),
]


def test_the_price_in_ir_property_reads_as_the_price_on_the_product(sql):
    proc = sql("""
        CREATE TABLE res_company (id int);
        CREATE TABLE ir_model_fields (id int, model text, name text);
        CREATE TABLE ir_property (fields_id int, company_id int, res_id text, value_float float);
        INSERT INTO res_company VALUES (1), (2);
        INSERT INTO ir_model_fields VALUES (7, 'product.product', 'standard_price'),
          (8, 'res.partner', 'credit');
        INSERT INTO ir_property VALUES (7, NULL, 'product.product,5', 3),
          (7, 2, 'product.product,5', 4.5), (7, 1, 'product.product,6', 0),
          (7, 1, NULL, 9), (8, 1, 'res.partner,5', 1);
    """)
    assert proc.returncode == 0, proc.stderr
    before = sql(compare_stock.PROPERTY_PRICES)
    assert before.returncode == 0, before.stderr
    assert before.stdout.split() == ["5|1|3.0000", "5|2|4.5000", "6|1|0.0000"]
