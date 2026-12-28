"""The differences in a value that a hop is meant to make (compare_values.py).

Every entry was measured on a filled database of that version and has its reason beside it;
docs/checks.md has them in a table. Nothing is here because it was in the way: a difference
nobody can explain stays a failure.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

NOT_VALUES = {"id", "write_date", "write_uid"}
# Parts of the program: made from the code by every update.
STRUCTURE = {
    "ir.model", "ir.model.fields", "ir.model.fields.selection", "ir.model.constraint",
    "ir.model.relation", "ir.model.data", "ir.model.inherit", "mail.message.subtype",
}  # fmt: skip
STRUCTURE_PREFIXES: tuple[str, ...] = ("ir.module",)
STRICT = {("ir_rule", "active")}  # a rule of a module that is off lets everybody see all

# Models that became another one with ids of its own, and the column there that has the old id.
OTHER_IDS = {
    "hr.contract": "openupgrade_legacy_19_0_contract_id",
    "hr.candidate": "candidate_id",
    "repair.line": "old_repair_line_id",
    "sale.order.template.option": "openupgrade_legacy_19_0_option_id",
    "sale.order.option": "",  # nothing keeps it: check 1 counts them
}
PROGRAM = ("ir.", "res.groups", "mail.message.subtype")  # parts of Odoo itself, not named when gone

# Set-up a module ships and that is no business record. On a row nobody changed (its last
# writer is Odoo itself) the module's new text or setting is what an upgrade is for. A row a
# person changed is compared like any other.
SETUP = {
    "account.account.tag", "account.reconcile.model", "chatbot.script.step", "decimal.precision",
    "digest.tip", "gamification.badge", "gamification.challenge", "gamification.goal.definition",
    "hr.contract.type", "hr.leave.type", "hr.payroll.structure.type", "hr.recruitment.stage",
    "ir.actions.server", "ir.cron", "ir.rule", "ir.ui.view", "mail.activity.type",
    "mail.message.subtype", "mail.template", "onboarding.onboarding.step", "payment.method",
    "payment.provider", "res.country", "res.country.state", "res.currency", "res.groups",
    "slide.channel.tag.group", "sms.template", "stock.route", "uom.uom", "website.menu",
}  # fmt: skip


# Fields that are not there under any name while what they said still is, in another field or
# record, or is worked out from others: not named on the result.
CARRIED = {
    ("res.partner", "mobile"), ("crm.lead", "mobile"),  # beside the phone, named by itself
    ("hr.applicant", "candidate_id"), ("hr.expense", "accounting_date"),
    ("account.move", "expense_sheet_id"), ("account.move.line", "tax_tag_invert"),
    ("mrp.production", "lot_producing_id"), ("uom.uom", "category_id"), ("uom.uom", "uom_type"),
    ("sale.order.template.option", "quantity"), ("sale.order.template.option", "uom_id"),
    ("hr.contract", "state"), ("hr.contract", "kanban_state"), ("hr.contract", "notes"),
    ("hr.employee", "contract_id"), ("hr.employee", "first_contract_date"),
    ("hr.employee", "contract_warning"), ("stock.picking", "date"), ("stock.move", "name"),
    ("stock.move", "is_done"), ("stock.move", "order_finished_lot_id"),
    ("product.template", "uom_po_id"), ("event.question", "event_id"),
    ("event.question", "event_type_id"), ("res.groups", "category_id"),
    ("pos.session", "sequence_number"),
}  # fmt: skip
CARRIED_NAMES = (
    "procurement_group_id", "group_id", "sale_warn", "invoice_warn", "picking_warn",
    "purchase_warn", "sale_line_warn", "purchase_line_warn", "legend_normal", "legend_blocked",
    "legend_done", "kanban_state_label", "sale_id",
)  # fmt: skip


def ANY(old: str, new: str) -> bool:
    return True


def one_of(pairs: dict[str, str | tuple], gone: bool = False) -> Callable:
    """Each old value has one new one, or one of a few; with `gone` it may be empty too."""

    def rule(old: str, new: str) -> bool:
        may = pairs.get(old, old)
        return new in (may if isinstance(may, tuple) else (may,)) or (gone and new == "")

    return rule


def image_size(old: str, new: str) -> bool:
    """An image field that is kept in another size."""
    return old == new or (old.startswith("image_") and new.startswith("image_"))


def joined(old: str, new: str) -> bool:
    """One value put behind the other, or where there was none."""
    return old == "" or new.startswith(f"{old} // ")


def was_empty(old: str, new: str) -> bool:
    """The hop fills what was empty; what was there stays."""
    return old == ""


def menu_link(old: str, new: str) -> bool:
    """Filled where it was empty. The top of a website's menu is no link: 19.0 says `#` there from
    the moment an item is put under it, as the open apps do with theirs."""
    return old == new or old == "" or (old, new) == ("/default-main-menu", "#")


def ends_with(old: str, new: str) -> bool:
    """A path that lost its first part, because the record at the top went."""
    return old.endswith(new)


def _drop(data: dict) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for name, fields in data.items():
        out.setdefault(name, set()).update(fields)
        out.setdefault(f"{name}_product_template", set()).update(fields)  # its template's name
    return out


@dataclass
class Known:
    allow: dict[tuple[str, str], Callable] = field(default_factory=dict)
    sql: dict[tuple[str, str], tuple] = field(default_factory=dict)
    # Links that may be empty on anyone's record when the shipped record they named went.
    went: set[tuple[str, str]] = field(default_factory=set)
    # Names that Odoo's own update writes again on what came with the chart of accounts: named.
    chart: set[tuple[str, str]] = field(default_factory=set)
    # Many2many table to SQL on the target: the links (a, b) that Odoo adds itself, named.
    made: dict[str, str] = field(default_factory=dict)
    # Rows that became something else (SQL on the source's row `t`), not compared by value.
    leave_out: dict[str, str] = field(default_factory=dict)
    # Columns that are there with another meaning: named as a field that went.
    dropped: set[tuple[str, str]] = field(default_factory=set)
    # Table to what is allowed there on a module's record that nobody changed.
    shipped: dict[str, Callable] = field(default_factory=dict)
    # Xml id to the fields OpenUpgrade writes again on it (data/renames.json).
    noupdate: dict[str, set[str]] = field(default_factory=dict)


_DAYS = {d: str(n) for n, d in enumerate(("mon", "tue", "wed", "thu", "fri", "sat", "sun"))}
_MONTHS = {
    m: str(n)
    for n, m in enumerate(
        ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1
    )
}

# The usual tax of a company, on a product that has no other one of that company.
_DEFAULT_TAX = (
    "SELECT r.prod_id AS a, r.tax_id AS b FROM {link} r JOIN account_tax x ON x.id = r.tax_id "
    "JOIN res_company c ON c.id = x.company_id AND c.account_{use}_tax_id = x.id "
    "WHERE NOT EXISTS (SELECT 1 FROM {link} o JOIN account_tax y ON y.id = o.tax_id "
    "WHERE o.prod_id = r.prod_id AND y.company_id = x.company_id AND y.id <> x.id)"
)
_SOLD_IN = (
    "CASE WHEN t.active AND EXISTS (SELECT 1 FROM pos_session s WHERE s.config_id = t.id) "
    "THEN 't' ELSE '' END"
)
_NOT_AUTOMATION = (
    "CASE WHEN t.usage = 'base_automation' THEN '' ELSE "
    "coalesce(to_jsonb(t.name) ->> 'en_US', to_jsonb(t.name) #>> '{}', '') END"
)

HOPS: dict[str, Known] = {
    "16.0 to 17.0": Known(
        allow={
            ("account_payment_term_line", "value"): one_of({"balance": "percent"}),
            ("account_payment_term_line", "value_amount"): was_empty,  # of the balance: the rest
            ("account_tax_group", "country_id"): was_empty,
            ("forum_forum", "default_order"): one_of(
                {"write_date desc": "last_activity_date desc"}
            ),
            ("hr_contract", "hr_responsible_id"): was_empty,  # required now
            ("hr_leave_accrual_level", "added_value_type"): one_of(
                {"days": "day", "hours": "hour"}
            ),
            ("hr_leave_accrual_level", "action_with_unused_accruals"): one_of({"postponed": "all"}),
            ("ir_attachment", "res_field"): one_of({"data": "spreadsheet_binary_data"}),
            ("ir_cron", "cron_name"): ANY,  # follows the name of its action
            ("mail_message", "message_type"): one_of({"email": ("email", "email_outgoing")}),
            ("mail_tracking_value", "field"): ANY,  # a number of ir.model.fields, given out again
            ("mail_tracking_value", "old_value_float"): was_empty,  # had a column for money
            ("mail_tracking_value", "new_value_float"): was_empty,
            # One field for the planned and the real date.
            ("mrp_production", "date_start"): was_empty,
            ("mrp_production", "date_finished"): was_empty,
            ("product_pricelist", "sequence"): ANY,  # numbered again, in the order they had
            ("repair_order", "schedule_date"): was_empty,
            ("res_partner", "company_registry"): was_empty,  # had a field for the Netherlands
            ("stock_move", "quantity_done"): was_empty,  # what is reserved counts as well now
            ("stock_picking_type", "code"): one_of({"incoming": ("incoming", "dropship")}),
        },
        # 17.0 has no private contacts: their details are hidden, which check 7 says.
        leave_out={"res_partner": "t.type = 'private'"},
        chart={("account_fiscal_position", "name"), ("account_tax_group", "name")},
        # What a part of a repair costs is on the sales order of the repair in 17.0.
        dropped={("repair_line", "price_unit")},
        made={
            "product_taxes_rel": _DEFAULT_TAX.format(link="product_taxes_rel", use="sale"),
            "product_supplier_taxes_rel": _DEFAULT_TAX.format(
                link="product_supplier_taxes_rel", use="purchase"
            ),
        },
        sql={
            # Each company has groups of its own now, made from the ones they shared.
            ("account_tax", "tax_group_id"): (
                None,
                "coalesce((SELECT coalesce(to_jsonb(g) ->> 'original_tax_group_id', g.id::text) "
                "FROM account_tax_group g WHERE g.id = t.tax_group_id), '')",
            ),
            # The project's plan has the column it had, every other plan one of its own.
            ("account_analytic_line", "account_id"): (
                None,
                "coalesce(t.account_id::text, (SELECT min(p.value) FROM "
                "jsonb_each_text(to_jsonb(t)) p WHERE p.key ~ '^x_plan[0-9]+_id$'), '')",
            ),
            # A shop where nothing was ever sold is archived when there is a restaurant.
            ("pos_config", "active"): (_SOLD_IN, _SOLD_IN),
            # The name an automation had is on the automation itself, which is compared.
            ("ir_act_server", "name"): (_NOT_AUTOMATION, _NOT_AUTOMATION),
        },
    ),
    "17.0 to 18.0": Known(
        allow={
            ("account_analytic_plan", "complete_name"): ANY,  # follows the plan's name
            # A transfer is two payments now, each with its own journal, which is compared.
            ("account_payment", "destination_journal_id"): ANY,
            # The outstanding account that was the company's default (deviations/payments_18).
            ("account_payment_method_line", "payment_account_id"): was_empty,
            ("fleet_vehicle", "name"): ANY,  # made of brand, model and plate
            # The candidate has one number, the mobile one where there were two: named.
            ("hr_applicant", "partner_phone"): ANY,
            ("hr_applicant", "partner_phone_sanitized"): ANY,
            ("hr_applicant", "phone_sanitized"): was_empty,
            ("hr_leave", "duration_display"): ANY,  # days and hours put in words
            ("ir_ui_view", "type"): one_of({"tree": "list"}),
            # The field that changed is written out where it is not there any more.
            ("mail_tracking_value", "field_id"): one_of({}, gone=True),
            ("mail_tracking_value", "field_info"): was_empty,
            ("product_template", "service_tracking"): one_of({"no": ("no", "event")}),
            ("project_task", "progress"): ANY,  # a part of 1, no longer of 100
            ("purchase_requisition", "state"): one_of(
                {"in_progress": "confirmed", "ongoing": "confirmed", "open": "confirmed"}
            ),
            # The analytic account of the order, on its lines (deviations/sale_analytic_18).
            ("sale_order_line", "analytic_distribution"): was_empty,
            ("stock_picking_type", "default_location_src_id"): was_empty,  # now required
            ("stock_picking_type", "default_location_dest_id"): was_empty,
            # Worked out from the forecast, kept apart from what a person filled in.
            ("stock_warehouse_orderpoint", "qty_to_order"): ANY,
        },
        # The PDF before and after a quotation, now records of their own; check 5 has the files.
        leave_out={"ir_attachment": "t.res_field IN ('sale_header', 'sale_footer')"},
        sql={
            # "Storable" is a mark on goods now, not a type; no such column without Inventory.
            ("product_template", "type"): (
                None,
                "CASE WHEN t.type = 'consu' AND to_jsonb(t) ->> 'is_storable' = 'true' "
                "THEN 'product' ELSE t.type END",
            ),
        },
    ),
    "18.0 to 19.0": Known(
        # The account new product categories value stock on, taken from the chart of accounts and
        # never set by a person: the chart of 19.0 has another one.
        leave_out={
            "ir_default": "coalesce(t.write_uid, 1) = 1 AND EXISTS (SELECT 1 "
            "FROM ir_model_fields f WHERE f.id = t.field_id "
            "AND f.name = 'property_stock_valuation_account_id')"
        },
        allow={
            ("ir_default", "json_value"): one_of({'"manual_periodic"': '"periodic"'}),
            # The boxes of the VAT return: "+1a" and "-1a" are one tag "1a" now. Whether each
            # line kept its box and its sign is measured in docs/spikes/tax_tags_19.md.
            ("account_account_tag", "active"): one_of({"t": ""}),
            ("account_account_tag_account_move_line_rel", ""): ANY,
            ("account_account_tag_account_tax_repartition_line_rel", ""): ANY,
            # The mobile number has no field of its own any more; it goes beside the phone.
            ("res_partner", "phone"): joined,
            ("crm_lead", "phone"): joined,
            ("res_partner", "employee"): was_empty,  # now also set on who has an employee file
            ("crm_lead", "automated_probability"): ANY,  # worked out by Odoo, from all leads
            # The candidate went into the application, which had these itself.
            ("hr_candidate", "user_id"): ANY,
            ("hr_candidate", "create_date"): ANY,
            ("hr_candidate", "create_uid"): ANY,
            ("hr_candidate", "phone_sanitized"): was_empty,
            # The expense has the state of its report now, which is no record any more.
            ("hr_expense", "state"): one_of(
                {
                    "reported": ("draft", "submitted"),
                    "approved": ("approved", "posted"),
                    "done": ("posted", "in_payment", "paid"),
                }
            ),
            # A version is named after the employee; a department or a job it had none of is
            # the employee's.
            ("hr_contract", "department_id"): was_empty,
            ("hr_contract", "job_id"): was_empty,
            ("hr_expense", "product_uom_id"): ANY,  # follows the product, whose unit changed
            ("hr_leave_accrual_level", "week_day"): one_of(_DAYS),
            ("hr_leave_accrual_level", "first_month"): one_of(_MONTHS),
            ("hr_leave_accrual_level", "second_month"): one_of(_MONTHS),
            ("hr_leave_accrual_level", "yearly_month"): one_of(_MONTHS),
            ("hr_leave_accrual_plan", "carryover_month"): one_of(_MONTHS),
            ("sale_order", "delivery_status"): one_of({"": "cancel"}),  # all of it called off
            ("mrp_workorder", "state"): one_of({"waiting": "blocked", "pending": "blocked"}),
            ("project_task", "priority"): one_of({"1": "2"}),  # three stars now, one was high
            # The paths follow `parent_id`, which is compared; the top category "All" and the
            # locations "Partners" and "Virtual Locations" are no parents any more.
            ("product_category", "complete_name"): ANY,
            ("product_category", "parent_path"): ANY,
            ("stock_location", "complete_name"): ends_with,
            ("stock_location", "parent_path"): ends_with,
            ("website_event_menu", "menu_type"): one_of({"location": "other"}),
            ("website_menu", "url"): menu_link,
            # The rule went: 19.0 supplies the subcontractor through the route it has already.
            ("stock_warehouse", "subcontracting_dropshipping_pull_id"): one_of({}, gone=True),
        },
        went={("mail_activity", "activity_type_id")},
        # A contract that was not in force has no contract dates: deviations/hr_contract_19.
        sql={
            # 19.0 finds the invoice of a payment without such a rule, and archives it.
            ("account_reconcile_model", "active"): (
                "CASE WHEN t.active AND to_jsonb(t) ->> 'rule_type' <> 'invoice_matching' "
                "THEN 't' ELSE '' END",
                None,
            ),
            ("hr_contract", "date_start"): (
                None,
                "coalesce(t.contract_date_start, t.date_version)::text",
            ),
            ("hr_contract", "date_end"): (
                None,
                "coalesce(CASE WHEN t.contract_date_start IS NULL THEN to_jsonb(t) ->> "
                "'oom_date_end' ELSE t.contract_date_end::text END, '')",
            ),
        },
        dropped={("hr_contract", "name")},
        shipped={"survey_user_input": ANY},  # a demo survey's answers, scored again
    ),
}


_SHARED = (
    "CASE WHEN t.partner_share AND NOT EXISTS (SELECT 1 FROM res_users u "
    "WHERE u.partner_id = t.id) THEN 't' ELSE '' END"
)


def for_hops(hops: list[str]) -> Known:
    renames = json.loads((Path(__file__).parent / "data" / "renames.json").read_text())
    out = Known(
        allow={
            # A number of ir.model, given out again; the model's name beside it is compared.
            ("mail_activity", "res_model_id"): ANY,
            ("rating_rating", "res_model_id"): ANY,
            ("res_partner", "partner_share"): was_empty,  # its user, never used, went
            ("rating_rating", "parent_res_model_id"): ANY,
            # A change of a field that is gone: the message has its name (`field_info`).
            ("mail_tracking_value", "field_id"): one_of({}, gone=True),
            ("ir_act_server", "model_id"): ANY,
            ("ir_model_access", "model_id"): ANY,
            # Of a file its record, name and kind are compared here, its content by check 5.
            ("ir_attachment", "store_fname"): ANY,
            ("ir_attachment", "checksum"): ANY,
            ("ir_attachment", "file_size"): ANY,
            ("ir_attachment", "index_content"): ANY,
            ("ir_attachment", "mimetype"): ANY,
            ("ir_attachment", "res_field"): image_size,
            # The secret in a link; one that had none gets it.
            ("account_move", "access_token"): was_empty,
            ("purchase_order", "access_token"): was_empty,
        },
        # Everybody is in the channels that a module made: Odoo adds who is not when it writes
        # a group of theirs. Either way round, as the field is on the contact and the channel.
        made={
            "discuss_channel_member": " UNION ALL ".join(
                f"SELECT t.{a}_id AS a, t.{b}_id AS b FROM discuss_channel_member t "
                "WHERE t.partner_id IS NOT NULL AND EXISTS (SELECT 1 FROM ir_model_data d "
                "WHERE d.model = 'discuss.channel' AND d.res_id = t.channel_id)"
                for a, b in (("partner", "channel"), ("channel", "partner"))
            )
        },
        # Odoo works it out from the user, and leaves an archived one out only at times.
        sql={("res_partner", "partner_share"): (_SHARED, _SHARED)},
    )
    for hop in hops:
        known = HOPS.get(hop, Known())
        out.sql |= known.sql
        out.leave_out |= known.leave_out
        out.chart |= known.chart
        out.made |= known.made
        out.went |= known.went
        out.dropped |= known.dropped
        for mine, theirs in ((out.allow, known.allow), (out.shipped, known.shipped)):
            for key, rule in theirs.items():
                mine[key] = _either(mine[key], rule) if key in mine else rule
        for name, fields in _drop(renames.get(hop, {}).get("noupdate", {})).items():
            out.noupdate.setdefault(name, set()).update(fields)
    return out


def _either(a: Callable, b: Callable) -> Callable:
    return ANY if ANY in (a, b) else lambda old, new: a(old, new) or b(old, new)
