"""16.0 has stages and a recurrence; from 17.0 an order has a state and a plan."""

from odoo import fields, models
from odoo.release import version_info

NEW = version_info[0] >= 17
UNITS = [("day", "Days"), ("week", "Weeks"), ("month", "Months"), ("year", "Years")]
STATES = ["1_draft", "2_renewal", "3_progress", "4_paused", "5_renewed", "6_churn", "7_upsell"]


class CloseReason(models.Model):
    _name = "sale.order.close.reason"
    _description = "Close Reason"

    name = fields.Char(required=True, translate=True)


class Log(models.Model):
    _name = "sale.order.log"
    _description = "Subscription Log"

    order_id = fields.Many2one("sale.order", ondelete="cascade")
    event_type = fields.Char()
    event_date = fields.Date()
    effective_date = fields.Date()
    recurring_monthly = fields.Float()


if NEW:

    class Plan(models.Model):
        _name = "sale.subscription.plan"
        _description = "Plan"

        name = fields.Char(required=True, translate=True)
        active = fields.Boolean(default=True)
        billing_period_value = fields.Integer(default=1)
        billing_period_unit = fields.Selection(UNITS, default="month")
        billing_first_day = fields.Boolean()

else:

    class Recurrence(models.Model):
        _name = "sale.temporal.recurrence"
        _description = "Recurrence"

        name = fields.Char(translate=True)
        active = fields.Boolean(default=True)
        duration = fields.Integer(default=1)
        unit = fields.Selection(UNITS, default="month")

    class Stage(models.Model):
        _name = "sale.order.stage"
        _description = "Stage"

        name = fields.Char(required=True, translate=True)
        sequence = fields.Integer(default=10)
        category = fields.Selection([(k, k) for k in ("draft", "progress", "paused", "closed")])


class Order(models.Model):
    _inherit = "sale.order"

    is_subscription = fields.Boolean()
    start_date = fields.Date()
    next_invoice_date = fields.Date()
    end_date = fields.Date()
    subscription_id = fields.Many2one("sale.order")
    origin_order_id = fields.Many2one("sale.order")
    close_reason_id = fields.Many2one("sale.order.close.reason")
    if NEW:
        subscription_state = fields.Selection([(k, k) for k in STATES])
        plan_id = fields.Many2one("sale.subscription.plan")
    else:
        stage_id = fields.Many2one("sale.order.stage")
        recurrence_id = fields.Many2one("sale.temporal.recurrence")
        subscription_management = fields.Selection([(k, k) for k in ("create", "renew", "upsell")])


class Product(models.Model):
    _inherit = "product.template"

    recurring_invoice = fields.Boolean()
