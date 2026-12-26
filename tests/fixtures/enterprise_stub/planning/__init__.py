from odoo import fields, models


class Role(models.Model):
    _name = "planning.role"
    _description = "Planning Role"

    name = fields.Char(translate=True)
    active = fields.Boolean(default=True)
    color = fields.Integer()
    sequence = fields.Integer()


class Template(models.Model):
    _name = "planning.slot.template"
    _description = "Shift Template"

    active = fields.Boolean(default=True)
    sequence = fields.Integer()
    role_id = fields.Many2one("planning.role")
    start_time = fields.Float()
    end_time = fields.Float()
    duration_days = fields.Integer(default=1)


class Recurrency(models.Model):
    _name = "planning.recurrency"
    _description = "Planning Recurrence"

    company_id = fields.Many2one("res.company")
    repeat_interval = fields.Integer(default=1)
    repeat_unit = fields.Selection([(k, k) for k in ("day", "week", "month", "year")])
    repeat_type = fields.Selection([(k, k) for k in ("forever", "until", "x_times")])
    repeat_until = fields.Datetime()
    repeat_number = fields.Integer()
    last_generated_end_datetime = fields.Datetime()


class Slot(models.Model):
    _name = "planning.slot"
    _description = "Planning Shift"

    name = fields.Text()
    resource_id = fields.Many2one("resource.resource")
    employee_id = fields.Many2one("hr.employee")
    user_id = fields.Many2one("res.users")
    company_id = fields.Many2one("res.company")
    role_id = fields.Many2one("planning.role")
    template_id = fields.Many2one("planning.slot.template")
    recurrency_id = fields.Many2one("planning.recurrency")
    access_token = fields.Char()
    state = fields.Selection([(k, k) for k in ("draft", "published")])
    was_copied = fields.Boolean()
    request_to_switch = fields.Boolean()
    publication_warning = fields.Boolean()
    start_datetime = fields.Datetime()
    end_datetime = fields.Datetime()
    allocated_hours = fields.Float()
    allocated_percentage = fields.Float()


class Planning(models.Model):
    _name = "planning.planning"
    _description = "Schedule"

    company_id = fields.Many2one("res.company")
    access_token = fields.Char()
    include_unassigned = fields.Boolean()
    start_datetime = fields.Datetime()
    end_datetime = fields.Datetime()


class Resource(models.Model):
    _inherit = "resource.resource"

    role_ids = fields.Many2many("planning.role", "resource_resource_planning_role_rel")
    default_role_id = fields.Many2one("planning.role")
