# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import logging

from openupgradelib import openupgrade

_logger = logging.getLogger(__name__)


def _product_template_attribute_exclusion(env):
    """
    What a value excludes is on the value itself now, and only for its own product.
    An exclusion could be for another product too (an optional one): name those.
    """
    openupgrade.logged_query(
        env.cr,
        """
        INSERT INTO product_template_attribute_excluded_value_ids_rel (
            product_template_attribute_value_id,
            excluded_product_template_attribute_value_id
        )
        SELECT DISTINCT e.product_template_attribute_value_id,
            rel.product_template_attribute_value_id
        FROM product_template_attribute_exclusion e
        JOIN product_attr_exclusion_value_ids_rel rel
            ON rel.product_template_attribute_exclusion_id = e.id
        JOIN product_template_attribute_value ptav
            ON ptav.id = e.product_template_attribute_value_id
        WHERE ptav.product_tmpl_id = e.product_tmpl_id
        ON CONFLICT DO NOTHING
        """,
    )
    env.cr.execute(
        """
        SELECT e.id, ptav.product_tmpl_id, e.product_tmpl_id
        FROM product_template_attribute_exclusion e
        JOIN product_template_attribute_value ptav
            ON ptav.id = e.product_template_attribute_value_id
        WHERE ptav.product_tmpl_id <> e.product_tmpl_id
        """
    )
    for exclusion_id, template_id, other_id in env.cr.fetchall():
        _logger.warning(
            "Attribute exclusion %s of product %s was for product %s, which 20.0 does not have",
            exclusion_id,
            template_id,
            other_id,
        )


@openupgrade.migrate()
def migrate(env, version):
    _product_template_attribute_exclusion(env)
