from odoo import models


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    def _timesheet_compute_delivered_quantity_domain(self):
        """Community's hook: with the option on, only approved hours are delivered."""
        domain = super()._timesheet_compute_delivered_quantity_domain()
        params = self.env["ir.config_parameter"].sudo()
        if params.get_param("sale.invoiced_timesheet") == "approved":
            domain = [*domain, ("validated", "=", True)]
        return domain
