from odoo import fields, models


class Workcenter(models.Model):
    _inherit = "mrp.workcenter"

    employee_ids = fields.Many2many("hr.employee")
    employee_costs_hour = fields.Monetary()


class Productivity(models.Model):
    _inherit = "mrp.workcenter.productivity"

    employee_id = fields.Many2one("hr.employee")
    currency_id = fields.Many2one(related="company_id.currency_id")
    employee_cost = fields.Monetary()


class Workorder(models.Model):
    _inherit = "mrp.workorder"

    employee_ids = fields.Many2many("hr.employee")
    employee_assigned_ids = fields.Many2many("hr.employee", "mrp_workorder_employee_assigned")
    employee_costs_hour = fields.Float()
    current_quality_check_id = fields.Many2one("quality.check")


class Production(models.Model):
    _inherit = "mrp.production"

    log_note = fields.Text()


class Operation(models.Model):
    _inherit = "mrp.routing.workcenter"

    employee_ratio = fields.Float(default=1)
    quality_point_ids = fields.One2many("quality.point", "operation_id")


class Point(models.Model):
    _inherit = "quality.point"

    operation_id = fields.Many2one("mrp.routing.workcenter")
    component_id = fields.Many2one("product.product")
    worksheet_document = fields.Binary(attachment=True)


class Check(models.Model):
    _inherit = "quality.check"

    production_id = fields.Many2one("mrp.production")
    workorder_id = fields.Many2one("mrp.workorder")
    employee_id = fields.Many2one("hr.employee")
    component_id = fields.Many2one("product.product")
    next_check_id = fields.Many2one("quality.check")
    previous_check_id = fields.Many2one("quality.check")
    is_deleted = fields.Boolean()
    worksheet_document = fields.Binary(attachment=True)


class Alert(models.Model):
    _inherit = "quality.alert"

    production_id = fields.Many2one("mrp.production")
    workorder_id = fields.Many2one("mrp.workorder")
    workcenter_id = fields.Many2one("mrp.workcenter")
