from odoo import fields, models

EVERY = [("weeks", "weeks"), ("months", "months")]


class Line(models.Model):
    _inherit = "account.analytic.line"

    validated = fields.Boolean()


class Employee(models.Model):
    _inherit = "hr.employee"

    last_validated_timesheet_date = fields.Date()
    timesheet_manager_id = fields.Many2one("res.users")


class Company(models.Model):
    _inherit = "res.company"

    timesheet_mail_allow = fields.Boolean()
    timesheet_mail_delay = fields.Integer(default=3)
    timesheet_mail_interval = fields.Selection(EVERY, default="weeks")
    timesheet_mail_nextdate = fields.Datetime()
    timesheet_mail_employee_allow = fields.Boolean()
    timesheet_mail_employee_delay = fields.Integer(default=3)
    timesheet_mail_employee_interval = fields.Selection(EVERY, default="weeks")
    timesheet_mail_employee_nextdate = fields.Datetime()
