"""Check 13 on rentals: what may differ is named by id, and only when it adds up.

OOM_DOCKER=1 pytest tests/integration/test_compare_rentals_sql.py   (about ten seconds)
"""

import json
import os
from types import SimpleNamespace

import pytest

from odoo_open_migrate.compare_opened import PARTS, rentals

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="needs OOM_DOCKER=1"),
]

# Line 1 is rented, line 2 is sold. Move 10: three numbers went out. 11: two still to go, for the
# rental; 12: one still to go, for the sale.
BEFORE = """
CREATE SCHEMA ref; SET search_path = ref;
CREATE TABLE sale_order_line (id int, order_id int, is_rental bool);
INSERT INTO sale_order_line VALUES (1, 100, true), (2, 200, false);
CREATE TABLE stock_move (id int, product_id int, sale_line_id int, picking_id int, state text,
  location_id int, location_dest_id int, quantity numeric, product_qty numeric,
  product_uom_qty numeric, packaging_uom_qty numeric, weight numeric, value numeric);
INSERT INTO stock_move VALUES (10, 5, 1, NULL, 'done', 8, 9, 3, 3, 3, 3, 0, 100),
  (11, 5, 1, 31, 'assigned', 8, 9, 2, 2, 2, 2, 0, 0),
  (12, 5, 2, 32, 'assigned', 8, 9, 1, 1, 1, 1, 0, 0);
CREATE TABLE stock_move_line (id int, move_id int, product_id int, location_id int, lot_id int,
  quantity_product_uom numeric);
INSERT INTO stock_move_line VALUES (20, 10, 5, 8, 1, 1), (21, 10, 5, 8, 2, 1), (22, 10, 5, 8, 3, 1),
  (23, 11, 5, 8, 4, 1), (24, 11, 5, 8, 5, 1), (25, 12, 5, 8, 6, 1);
CREATE TABLE stock_quant (id int, product_id int, location_id int, lot_id int,
  reserved_quantity numeric);
INSERT INTO stock_quant VALUES (54, 5, 8, 4, 1), (55, 5, 8, 5, 1), (56, 5, 8, 6, 1);
CREATE SCHEMA work; SET search_path = work;
CREATE TABLE sale_order_line AS
  SELECT id, order_id, is_rental AS pan_is_rental FROM ref.sale_order_line;
CREATE TABLE stock_move AS SELECT * FROM ref.stock_move;
CREATE TABLE stock_move_line AS SELECT * FROM ref.stock_move_line;
CREATE TABLE stock_quant AS SELECT * FROM ref.stock_quant;
"""
LOADED = """
SET search_path = work;
UPDATE stock_move SET quantity = 1, product_qty = 1, product_uom_qty = 1, packaging_uom_qty = 1,
  value = 33.34 WHERE id = 10;
INSERT INTO stock_move SELECT i, 5, 1, NULL, 'done', 8, 9, 1, 1, 1, 1, 0, 33.33
  FROM generate_series(70, 71) i;
UPDATE stock_move_line SET move_id = id + 49 WHERE id IN (21, 22);
UPDATE stock_move SET state = 'cancel', quantity = 0 WHERE id = 11;
UPDATE stock_move_line SET quantity_product_uom = 0 WHERE move_id = 11;
UPDATE stock_quant SET reserved_quantity = 0 WHERE id IN (54, 55);
"""
COLUMNS = {
    "sale_order_line": {"is_rental": "boolean"},
    "stock_move": dict.fromkeys(PARTS, "numeric"),
    "stock_move_line": {"quantity_product_uom": "numeric"},
}


def look(sql, damage="", columns=COLUMNS):
    proc = sql(BEFORE + LOADED + damage)
    assert proc.returncode == 0, proc.stderr

    def q(db, query):
        said = sql(f"SET search_path = {db}; SELECT coalesce(json_agg(r), '[]') FROM ({query}) r")
        assert said.returncode == 0, said.stderr
        return json.loads(said.stdout)

    made = {"stock.move": [["a serial number of its own", [70, 71]]]}
    return rentals(
        SimpleNamespace(
            job_dir=None,
            q=q,
            tables=lambda _db: {"pan_rental_handover"},
            both=lambda *_names: True,
            runner=SimpleNamespace(settled=lambda _dir: {"expected": {"made": made}}),
        ),
        columns,
    )


def test_only_what_a_rental_changed_is_named(sql):
    said = look(sql)
    assert said["sale_order_line", "qty_delivered_method"] == {1}
    assert said["stock_move", "state"] == {11} and said["stock_picking", "state"] == {31}
    assert said["sale_order", "delivery_status"] == {100}
    assert said["stock_move_line", "quantity"] == {23, 24}
    assert said["stock_quant", "reserved_quantity"] == {54, 55}
    assert said["stock_move_line", "move_id"] == {21, 22}
    assert said["stock_move", "value"] == {10} and said["stock_move", "quantity"] == {10, 11}


@pytest.mark.parametrize(
    "damage",
    [
        "UPDATE stock_move SET quantity = 2 WHERE id = 70",
        "UPDATE stock_move SET value = 33.3 WHERE id = 71",
        "UPDATE stock_move SET product_id = 6 WHERE id = 71",
        "UPDATE stock_move SET location_dest_id = 7 WHERE id = 70",
        "DELETE FROM stock_move WHERE id = 70",
    ],
)
def test_a_split_that_does_not_add_up_is_a_difference(sql, damage):
    said = look(sql, damage)
    assert ("stock_move", "value") not in said and ("stock_move_line", "move_id") not in said
    assert said["stock_move", "quantity"] == {11}


def test_more_or_less_set_free_than_was_held_is_a_difference(sql):
    said = look(sql, "UPDATE stock_quant SET reserved_quantity = 0.5 WHERE id = 55")
    assert said["stock_quant", "reserved_quantity"] == {54}


def test_a_transfer_that_is_not_cancelled_may_not_differ(sql):
    said = look(sql, "UPDATE stock_move SET state = 'waiting' WHERE id = 11")
    assert ("stock_move", "state") not in said and ("stock_picking", "state") not in said


def test_without_rental_nothing_is_named(sql):
    assert look(sql, columns={"sale_order_line": {}}) == {}
