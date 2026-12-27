from odoo import fields, models


def choice(*values):
    return fields.Selection([(v, v) for v in values])


class Resource(models.Model):
    _name = "appointment.resource"
    _description = "Appointment Resource"

    name = fields.Char()
    active = fields.Boolean(default=True)
    sequence = fields.Integer()
    description = fields.Html()
    capacity = fields.Integer(default=1)
    shareable = fields.Boolean()
    company_id = fields.Many2one("res.company")
    resource_id = fields.Many2one("resource.resource")
    resource_calendar_id = fields.Many2one("resource.calendar")


class Question(models.Model):
    _name = "appointment.question"
    _description = "Appointment Question"

    name = fields.Char(translate=True)
    active = fields.Boolean(default=True)
    sequence = fields.Integer()
    placeholder = fields.Char()
    question_type = choice("char", "text", "phone", "select", "radio", "checkbox")
    question_required = fields.Boolean()
    extra_comment = fields.Html()
    is_default = fields.Boolean()
    is_reusable = fields.Boolean(default=True)
    answer_ids = fields.One2many("appointment.answer", "question_id")


class Answer(models.Model):
    _name = "appointment.answer"
    _description = "Appointment Answer"

    name = fields.Char(translate=True)
    question_id = fields.Many2one("appointment.question")
    sequence = fields.Integer()


class Type(models.Model):
    _name = "appointment.type"
    _description = "Appointment Type"
    _inherit = ["mail.thread", "mail.activity.mixin"]

    name = fields.Char(translate=True)
    active = fields.Boolean(default=True)
    sequence = fields.Integer()
    category = choice("recurring", "punctual", "custom", "anytime")
    is_published = fields.Boolean()
    appointment_tz = fields.Char()
    appointment_duration = fields.Float(default=1)
    slot_creation_interval = fields.Float(default=1)
    schedule_based_on = choice("users", "resources")
    is_auto_assign = fields.Boolean()
    is_date_first = fields.Boolean()
    min_schedule_hours = fields.Float(default=1)
    max_schedule_days = fields.Integer(default=15)
    min_cancellation_hours = fields.Float(default=1)
    start_datetime = fields.Datetime()
    end_datetime = fields.Datetime()
    allow_guests = fields.Boolean()
    auto_confirm = fields.Boolean(default=True)
    manage_capacity = fields.Boolean()
    user_capacity = fields.Integer(default=1)
    manual_confirmation_percentage = fields.Float(default=1)
    message_intro = fields.Html(translate=True)
    message_confirmation = fields.Html(translate=True)
    location_id = fields.Many2one("res.partner")
    question_ids = fields.Many2many("appointment.question")
    reminder_ids = fields.Many2many("calendar.alarm")
    resource_ids = fields.Many2many("appointment.resource")
    staff_user_ids = fields.Many2many("res.users")


class Slot(models.Model):
    _name = "appointment.slot"
    _description = "Appointment Slot"

    appointment_type_id = fields.Many2one("appointment.type")
    slot_type = choice("recurring", "unique")
    weekday = choice(*"1234567")
    start_hour = fields.Float()
    end_hour = fields.Float()
    allday = fields.Boolean()
    start_datetime = fields.Datetime()
    end_datetime = fields.Datetime()
    restrict_to_user_ids = fields.Many2many("res.users")
    restrict_to_resource_ids = fields.Many2many("appointment.resource")


class Invite(models.Model):
    _name = "appointment.invite"
    _description = "Appointment Invite"

    short_code = fields.Char()
    access_token = fields.Char()
    appointment_type_ids = fields.Many2many("appointment.type")
    resources_choice = choice("current_user", "all_assigned_resources", "specific_resources")
    staff_user_ids = fields.Many2many("res.users")
    resource_ids = fields.Many2many("appointment.resource")


class Event(models.Model):
    _inherit = "calendar.event"

    appointment_type_id = fields.Many2one("appointment.type")
    appointment_status = choice("request", "booked", "attended", "no_show", "cancelled")
    appointment_booker_id = fields.Many2one("res.partner")
    appointment_invite_id = fields.Many2one("appointment.invite")
    appointment_resource_ids = fields.Many2many("appointment.resource")


class Line(models.Model):
    _name = "appointment.booking.line"
    _description = "Appointment Booking Line"

    calendar_event_id = fields.Many2one("calendar.event", ondelete="cascade")
    appointment_type_id = fields.Many2one("appointment.type")
    appointment_resource_id = fields.Many2one("appointment.resource")
    capacity_reserved = fields.Integer(default=1)
    capacity_used = fields.Integer(default=1)


class Input(models.Model):
    _name = "appointment.answer.input"
    _description = "Appointment Answer Input"

    calendar_event_id = fields.Many2one("calendar.event", ondelete="cascade")
    appointment_type_id = fields.Many2one("appointment.type")
    question_id = fields.Many2one("appointment.question")
    partner_id = fields.Many2one("res.partner")
    value_answer_id = fields.Many2one("appointment.answer")
    value_text_box = fields.Text()
