from odoo import fields, models
from odoo.release import version_info


class AssetGroup(models.Model):
    _name = "account.asset.group"
    _description = "Asset Group"

    name = fields.Char()
    company_id = fields.Many2one("res.company")


class Asset(models.Model):
    _name = "account.asset"
    _description = "Asset"
    _inherit = ["mail.thread", "mail.activity.mixin"]

    name = fields.Char()
    active = fields.Boolean(default=True)
    state = fields.Selection(
        [(k, k) for k in ("model", "draft", "open", "paused", "close", "cancelled")]
    )
    company_id = fields.Many2one("res.company", default=lambda s: s.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id", store=True)
    model_id = fields.Many2one("account.asset")
    parent_id = fields.Many2one("account.asset")
    asset_group_id = fields.Many2one("account.asset.group")
    account_asset_id = fields.Many2one("account.account")
    account_depreciation_id = fields.Many2one("account.account")
    account_depreciation_expense_id = fields.Many2one("account.account")
    journal_id = fields.Many2one("account.journal")
    original_value = fields.Monetary()
    salvage_value = fields.Monetary()
    book_value = fields.Monetary()
    already_depreciated_amount_import = fields.Monetary()
    acquisition_date = fields.Date()
    disposal_date = fields.Date()
    prorata_date = fields.Date()
    prorata_computation_type = fields.Selection(
        [(k, k) for k in ("none", "constant_periods", "daily_computation")]
    )
    method = fields.Selection([(k, k) for k in ("linear", "degressive", "degressive_then_linear")])
    method_number = fields.Integer(default=5)
    method_period = fields.Selection([("1", "Months"), ("12", "Years")], default="12")
    method_progress_factor = fields.Float(default=0.3)
    original_move_line_ids = fields.Many2many(
        "account.move.line", "asset_move_line_rel", "asset_id", "line_id"
    )
    depreciation_move_ids = fields.One2many("account.move", "asset_id")


class Move(models.Model):
    _inherit = "account.move"

    asset_id = fields.Many2one("account.asset")
    asset_move_type = fields.Selection(
        [(k, k) for k in ("depreciation", "sale", "purchase", "disposal")]
    )
    depreciation_value = fields.Monetary()
    asset_number_days = fields.Integer()
    asset_depreciation_beginning_date = fields.Date()


class Account(models.Model):
    _inherit = "account.account"

    create_asset = fields.Selection([(k, k) for k in ("no", "draft", "validate")])
    multiple_assets_per_line = fields.Boolean()
    if version_info[0] >= 18:
        asset_model_ids = fields.Many2many("account.asset")
    else:
        asset_model = fields.Many2one("account.asset")
