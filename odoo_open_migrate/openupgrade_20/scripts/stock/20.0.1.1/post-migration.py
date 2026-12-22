# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from openupgradelib import openupgrade


def _stock_scrap_draft(env):
    """
    A scrap nobody confirmed yet is a draft move now. The reference is set after, as
    the move computes one of its own.
    """
    env.cr.execute("SELECT * FROM stock_scrap WHERE state = 'draft' ORDER BY id")
    moves = {}
    for scrap in env.cr.dictfetchall():
        locations = {
            "location_id": scrap["location_id"],
            "location_dest_id": scrap["scrap_location_id"],
        }
        product = {"product_id": scrap["product_id"], "uom_id": scrap["product_uom_id"]}
        line = {
            **locations,
            **product,
            "quantity": scrap["scrap_qty"],
            "lot_id": scrap["lot_id"],
            "package_id": scrap["package_id"],
            "owner_id": scrap["owner_id"],
        }
        move = (
            env["stock.move"]
            .with_company(scrap["company_id"])
            .create(
                {
                    **locations,
                    **product,
                    "company_id": scrap["company_id"],
                    "origin": scrap["origin"],
                    "picking_id": scrap["picking_id"],
                    "product_uom_qty": scrap["scrap_qty"],
                    "is_scrap": True,
                    "should_replenish_scrapped": scrap["should_replenish"],
                    "state": "draft",
                    "move_line_ids": [(0, 0, line)],
                }
            )
        )
        moves[move.id] = scrap["id"]
    env["stock.move"].flush_model()
    for move_id, scrap_id in moves.items():
        # The link is what the reasons below are found by
        openupgrade.logged_query(
            env.cr,
            """
            UPDATE stock_move sm SET scrap_id = ss.id, reference = ss.name
            FROM stock_scrap ss WHERE sm.id = %s AND ss.id = %s
            """,
            (move_id, scrap_id),
        )
    env["stock.move"].invalidate_model()


def _stock_scrap_reasons(cr):
    openupgrade.logged_query(
        cr,
        """
        INSERT INTO stock_move_stock_scrap_reason_tag_rel
            (stock_move_id, stock_scrap_reason_tag_id)
        SELECT sm.id, rel.stock_scrap_reason_tag_id
        FROM stock_scrap_stock_scrap_reason_tag_rel rel
        JOIN stock_move sm ON sm.scrap_id = rel.stock_scrap_id
        ON CONFLICT DO NOTHING
        """,
    )


def _stock_scrap_messages(cr):
    """
    Messages and files of a scrap go to its move, or they would be deleted with the model.
    A move has no chatter: they are kept, but 20.0 does not show them
    """
    for table, column in (("mail_message", "model"), ("ir_attachment", "res_model")):
        openupgrade.logged_query(
            cr,
            f"""
            UPDATE {table} t SET {column} = 'stock.move', res_id = sm.id
            FROM stock_move sm
            WHERE t.{column} = 'stock.scrap' AND sm.scrap_id = t.res_id AND sm.is_scrap
            """,
        )


def _stock_lot_partners(cr):
    """Who a lot was delivered to was computed, now it is stored"""
    openupgrade.logged_query(
        cr,
        """
        INSERT INTO res_partner_stock_lot_rel (stock_lot_id, res_partner_id)
        SELECT DISTINCT sml.lot_id, sp.partner_id
        FROM stock_move_line sml
        JOIN stock_picking sp ON sp.id = sml.picking_id
        JOIN stock_location sl ON sl.id = sml.location_dest_id
        WHERE sml.lot_id IS NOT NULL AND sml.state = 'done'
            AND sp.partner_id IS NOT NULL AND sl.usage = 'customer'
        ON CONFLICT DO NOTHING
        """,
    )


@openupgrade.migrate()
def migrate(env, version):
    openupgrade.load_data(env, "stock", "20.0.1.1/noupdate_changes.xml")
    _stock_scrap_draft(env)
    _stock_scrap_reasons(env.cr)
    _stock_scrap_messages(env.cr)
    _stock_lot_partners(env.cr)
