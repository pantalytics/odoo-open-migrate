from odoo import fields, models


class Campaign(models.Model):
    _name = "marketing.campaign"
    _description = "Marketing Campaign"
    _inherits = {"utm.campaign": "utm_campaign_id"}

    utm_campaign_id = fields.Many2one("utm.campaign", required=True, ondelete="restrict")
    active = fields.Boolean(default=True)
    state = fields.Selection([(k, k) for k in ("draft", "running", "stopped")])
    model_id = fields.Many2one("ir.model", ondelete="cascade")
    model_name = fields.Char()
    unique_field_id = fields.Many2one("ir.model.fields", ondelete="set null")
    mailing_filter_id = fields.Many2one("mailing.filter", ondelete="set null")
    domain = fields.Char()
    last_sync_date = fields.Datetime()


class Activity(models.Model):
    _name = "marketing.activity"
    _description = "Marketing Activity"
    _inherits = {"utm.source": "source_id"}

    source_id = fields.Many2one("utm.source", required=True, ondelete="restrict")
    campaign_id = fields.Many2one("marketing.campaign", ondelete="cascade")
    parent_id = fields.Many2one("marketing.activity", ondelete="cascade")
    activity_type = fields.Selection([(k, k) for k in ("email", "action")])
    mass_mailing_id = fields.Many2one("mailing.mailing", ondelete="set null")
    server_action_id = fields.Many2one("ir.actions.server", ondelete="set null")
    interval_number = fields.Integer()
    interval_type = fields.Char()
    validity_duration = fields.Boolean()
    validity_duration_number = fields.Integer()
    validity_duration_type = fields.Char()
    activity_domain = fields.Char(default="[]")
    trigger_type = fields.Char()


class Participant(models.Model):
    _name = "marketing.participant"
    _description = "Marketing Participant"

    campaign_id = fields.Many2one("marketing.campaign", ondelete="cascade")
    model_id = fields.Many2one("ir.model", ondelete="cascade")
    model_name = fields.Char()
    res_id = fields.Integer()
    state = fields.Selection([(k, k) for k in ("running", "completed", "unlinked")])
    is_test = fields.Boolean()


class Trace(models.Model):
    _name = "marketing.trace"
    _description = "Marketing Trace"

    participant_id = fields.Many2one("marketing.participant", ondelete="cascade")
    activity_id = fields.Many2one("marketing.activity", ondelete="cascade")
    parent_id = fields.Many2one("marketing.trace", ondelete="cascade")
    res_id = fields.Integer()
    state = fields.Char()
    state_msg = fields.Char()
    is_test = fields.Boolean()
    schedule_date = fields.Datetime()


class Mailing(models.Model):
    _inherit = "mailing.mailing"

    use_in_marketing_automation = fields.Boolean()


class MailingTrace(models.Model):
    _inherit = "mailing.trace"

    marketing_trace_id = fields.Many2one("marketing.trace", ondelete="cascade")
