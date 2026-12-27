"""Check 13 after Enterprise went: a record is compared with what it is now."""

from types import SimpleNamespace

import pytest

from odoo_open_migrate.compare_links import attention
from odoo_open_migrate.compare_opened import Opened

SAID = {
    "became": {
        "helpdesk.ticket": [[1, "helpdesk.ticket", 13, 3], [9, "helpdesk.ticket", 16, 1]],
        "helpdesk.team": [[1, "helpdesk.ticket.team", 4, 2]],
    },
    "views": [{"id": 77, "what": "adjusted"}],
    "selections": [{"model": "project.task", "field": "priority", "value": "9", "rows": 1}],
}
GONE = {"helpdesk.ticket", "helpdesk.team", "helpdesk.sla"}


class Cmp:
    job_dir = None
    enterprise = {"helpdesk"}  # noqa: RUF012
    runner = SimpleNamespace(settled=lambda _dir: SAID)

    def __init__(self, tables=()):
        self.names = set(tables)

    def tables(self, db):
        return self.names

    def opened(self):
        return set()

    def one_side(self, db):
        return GONE if db == "ref" else {"dms.file"}

    def both(self, *names):
        return set(names) <= self.names

    def q(self, db, sql):
        return [{"id": 5}] if sql.startswith("SELECT id") else [{"id": 2}]


def values(fields=None, columns=None):
    ref = SimpleNamespace(fields=fields or {}, columns=columns or {})
    known = SimpleNamespace(allow={}, sql={})
    return SimpleNamespace(ref=ref, work=ref, moves={}, lost_fields=[], known=known)


def test_a_record_is_found_under_its_new_id():
    opened = Opened(Cmp(), values())
    assert opened.now("helpdesk.ticket", 3) == ("helpdesk.ticket", 15)
    assert opened.now("helpdesk.ticket", 9) == ("helpdesk.ticket", 16)
    assert opened.now("helpdesk.ticket", 4) is None
    sql = opened.rows("helpdesk.ticket", "helpdesk.ticket", "helpdesk_ticket", ["id", "name"])
    assert "(1, 13, 3), (9, 16, 1)" in sql and 't."name"' in sql and opened.not_compared == []


def test_a_model_nobody_wrote_down_is_said_to_be_not_compared():
    opened = Opened(Cmp(), values())
    assert opened.rows("helpdesk.sla", "helpdesk.sla", "helpdesk_sla", ["id"]) is None
    assert opened.not_compared == ["helpdesk.sla"]


def test_what_points_to_a_record_points_to_what_it_became():
    fields = {
        "helpdesk.ticket": {
            "team_id": {"ttype": "many2one", "relation": "helpdesk.team"},
            "sla_id": {"ttype": "many2one", "relation": "helpdesk.sla"},
            "partner_id": {"ttype": "many2one", "relation": "res.partner"},
        }
    }
    v = values(fields)
    Opened(Cmp(), v).rules("helpdesk_ticket", "helpdesk.ticket", list(fields["helpdesk.ticket"]))
    team = v.known.allow["helpdesk_ticket", "team_id"]
    assert team("1", "4") and team("2", "5")
    assert not team("1", "5") and not team("1", "") and not team("", "4")
    assert v.known.allow["helpdesk_ticket", "sla_id"]("1", "8")  # nobody wrote it down
    assert ("helpdesk_ticket", "partner_id") not in v.known.allow


@pytest.mark.parametrize(
    "old, new, fine",
    [
        ("helpdesk.team,2", "helpdesk.ticket.team,5", True),
        ("helpdesk.team,2", "helpdesk.ticket.team,4", False),
        ("helpdesk.team,2", "", False),
        ("helpdesk.sla,2", "oom:helpdesk.sla,2", True),
        ("helpdesk.sla,2", "dms.file,9", True),
        ("helpdesk.team,2", "dms.file,9", False),
        ("res.partner,2", "res.partner,3", False),
    ],
)
def test_a_message_or_file_is_on_what_its_record_became(old, new, fine):
    v = values({"mail.message": {}}, {"mail_message": {"model": "varchar", "res_id": "int4"}})
    Opened(Cmp(), v).rules("mail_message", "mail.message", ["model", "res_id"])
    assert v.known.allow["mail_message", "res_id"](old, new) is fine
    assert 't."model", \',\', t."res_id"' in v.known.sql["mail_message", "res_id"][1]


def test_a_choice_only_enterprise_had_may_go_and_no_other():
    v = values({"project.task": {"priority": {"ttype": "selection"}}})
    Opened(Cmp(), v).rules("project_task", "project.task", ["priority"])
    rule = v.known.allow["project_task", "priority"]
    assert rule("9", "") and not rule("1", "")


def test_drafts_with_a_way_to_pay_of_enterprises_are_named():
    v = values()
    opened = Opened(Cmp(("account_payment", "account_payment_method_line")), v)
    assert opened.named["account_payment", "payment_method_line_id"] == {2}
    assert opened.attention()[0]["what"] == "1 draft payments have another way to pay"
    rule = v.known.allow["res_partner", "property_outbound_payment_method_line_id"]
    assert rule('{"1": 5}', "") and not rule('{"1": 6}', "") and not rule('{"1": 5}', "7")


def test_what_a_contract_invoices_now_is_not_invoiced_from_the_order():
    opened = Opened(Cmp(("sale_order_line", "contract_line")), values())
    assert opened.named["sale_order_line", "qty_to_invoice"] == {2}
    assert opened.named["sale_order", "invoice_status"] == {2}


class Mailings(Cmp):
    """Mails 1 to 3 were of campaigns, 4 was not; 3 was sent off by somebody after the load."""

    def q(self, db, sql):
        if "pan_automation_step_id" in sql:
            ids = [1, 4]
        elif "state = 'draft'" in sql:
            ids = [1, 2, 4]
        elif "use_in_marketing_automation" in sql:
            ids = [1, 2, 3]
        elif "marketing_trace_id" in sql:
            ids = [10, 11]
        elif "link_tracker_click" in sql:
            ids = [20]
        else:
            ids = [11, 12] if "pan_mailing_id = t.mass_mailing_id" in sql else [99]
        return [{"id": i} for i in ids]


def test_only_the_mail_of_a_campaign_may_become_a_draft_for_nobody():
    flagged = {
        "mailing_mailing": {"use_in_marketing_automation": "boolean"},
        "mailing_trace": {"marketing_trace_id": "integer"},
    }
    named = Opened(Mailings(("automation_record_step",)), values(columns=flagged)).named
    assert named["mailing_mailing", "state"] == {1, 2}
    assert named["mailing_mailing", "mailing_domain"] == {1}
    assert named["mailing_trace", "mass_mailing_id"] == {11}
    assert named["link_tracker_click", "mass_mailing_id"] == {20}
    without = Opened(Mailings(("automation_record_step",)), values()).named
    assert ("mailing_mailing", "state") not in without
    assert ("mailing_mailing", "state") not in Opened(Cmp(), values(columns=flagged)).named


def test_who_has_to_approve_keeps_the_activity_with_another_type():
    """The kind of activity may differ, whose it is and for when may not."""
    opened = Opened(Cmp(("mail_activity",)), values())
    assert ("mail_activity", "activity_type_id") not in opened.named
    cmp = Cmp(("mail_activity",))
    said = cmp.runner.settled(cmp.job_dir)
    said["became"] = {**said.get("became", {}), "approval.request": [[1, "x", 1, 1]]}
    cmp.runner.settled = lambda _job: said
    named = Opened(cmp, values()).named
    assert named["mail_activity", "activity_type_id"] and named["mail_activity", "automated"]
    assert not {("mail_activity", c) for c in ("user_id", "date_deadline")} & set(named)


def test_a_report_that_was_a_version_of_enterprises_stands_alone():
    assert Opened(Cmp(("account_report",)), values()).named["account_report", "root_report_id"]
    assert ("account_report", "root_report_id") not in Opened(Cmp(), values()).named


def test_a_file_of_a_worksheet_is_on_the_work_order_of_that_worksheet():
    said = {"became": {"x_sheet": [[1, "pan.fsm.worksheet", 40, 2]]}}

    class Sheets(Cmp):
        runner = SimpleNamespace(settled=lambda _dir: said)

        def one_side(self, db):
            return {"x_sheet"} if db == "ref" else {"pan.fsm.worksheet"}

        def q(self, db, sql):
            if db == "work":
                return [{"id": 40, "order_id": 7}, {"id": 41, "order_id": 8}]
            return [{"id": 5}] if "res_field IS NOT NULL" in sql else []

    opened = Opened(Sheets(("ir_attachment", "pan_fsm_worksheet")), values())
    assert opened._about("x_sheet,1", "fsm.order,7") and opened._about("x_sheet,2", "fsm.order,8")
    assert not opened._about("x_sheet,1", "fsm.order,8")  # the order of another worksheet
    assert not opened._about("x_sheet,1", "project.task,7")
    assert opened.named["ir_attachment", "name"] == {5}  # and no other file has another name


def test_a_field_only_enterprise_had_is_in_the_app_or_the_download_not_nowhere():
    class Version(Cmp):
        def q(self, db, sql):
            if "ir.model.fields" not in sql:
                return []
            assert "bool_and(d.module IN ('helpdesk'))" in sql  # one of Community's has it too
            return [{"model": "mrp.bom", "name": "version"}]

    v = values()
    v.opened = opened = Opened(Version(), v)
    v.went, v.renamed, v.links_made, v.work = [], {}, {}, v.ref
    field = {"label": "Version", "records": 3, "own": False}
    v.lost_fields = [{"model": "mrp.bom", "field": f, **field} for f in ("version", "old")]
    theirs, *_ = opened.attention()
    assert theirs["detail"] == "Version (version of mrp.bom)." and "open app" in theirs["where"]
    (gone,) = [i for i in attention(v) if "nowhere" in i["where"]]
    assert "(old, on 3)" in gone["detail"] and "version" not in gone["detail"].split(":")[1]
