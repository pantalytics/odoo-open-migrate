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
STRUCTURE: set[str] = set()
STRUCTURE_PREFIXES: tuple[str, ...] = ("ir.model", "ir.module")
# Models that became another one with ids of its own, and the column there that has the old id.
OTHER_IDS = {
    "hr.contract": "openupgrade_legacy_19_0_contract_id",
    "hr.candidate": "candidate_id",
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


def joined(old: str, new: str) -> bool:
    """One value put behind the other, or where there was none."""
    return old == "" or new.startswith(f"{old} // ")


def was_empty(old: str, new: str) -> bool:
    """The hop fills what was empty; what was there stays."""
    return old == ""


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
    # Columns that are there with another meaning: named as a field that went.
    dropped: set[tuple[str, str]] = field(default_factory=set)
    # Allowed only on a module's record that nobody changed.
    shipped: dict[tuple[str, str], Callable] = field(default_factory=dict)
    # Xml id to the fields OpenUpgrade writes again on it (data/renames.json).
    noupdate: dict[str, set[str]] = field(default_factory=dict)


_DAYS = {d: str(n) for n, d in enumerate(("mon", "tue", "wed", "thu", "fri", "sat", "sun"))}
_MONTHS = {
    m: str(n)
    for n, m in enumerate(
        ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1
    )
}

HOPS: dict[str, Known] = {
    "16.0 to 17.0": Known(),
    "17.0 to 18.0": Known(),
    "18.0 to 19.0": Known(
        allow={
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
            ("mrp_workorder", "state"): one_of({"waiting": "blocked", "pending": "blocked"}),
            ("project_task", "priority"): one_of({"1": "2"}),  # three stars now, one was high
            ("purchase_order", "access_token"): was_empty,
            # The paths follow `parent_id`, which is compared; the top category "All" and the
            # locations "Partners" and "Virtual Locations" are no parents any more.
            ("product_category", "complete_name"): ANY,
            ("product_category", "parent_path"): ANY,
            ("stock_location", "complete_name"): ends_with,
            ("stock_location", "parent_path"): ends_with,
            ("website_event_menu", "menu_type"): one_of({"location": "other"}),
            ("website_menu", "url"): was_empty,
            # The rule went: 19.0 supplies the subcontractor through the route it has already.
            ("stock_warehouse", "subcontracting_dropshipping_pull_id"): one_of({}, gone=True),
        },
        went={("mail_activity", "activity_type_id")},
        # A contract that was not in force has no contract dates: deviations/hr_contract_19.
        sql={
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
        shipped={("survey_user_input", "*"): ANY},  # a demo survey's answers, scored again
    ),
}


def for_hops(hops: list[str]) -> Known:
    renames = json.loads((Path(__file__).parent / "data" / "renames.json").read_text())
    out = Known(
        shipped={(m.replace(".", "_"), "*"): ANY for m in SETUP},
        allow={
            # A number of ir.model, given out again; the model's name beside it is compared.
            ("mail_activity", "res_model_id"): ANY,
            ("ir_act_server", "model_id"): ANY,
        },
    )
    for hop in hops:
        known = HOPS.get(hop, Known())
        out.sql |= known.sql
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
