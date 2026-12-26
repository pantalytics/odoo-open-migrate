from unittest.mock import patch

Campaign = env["automation.configuration"].with_context(active_test=False)
Step, Person = env["automation.configuration.step"], env["automation.record"]
Did, Mailing = env["automation.record.step"], env["mailing.mailing"].with_context(active_test=False)
now = {}
env.cr.execute("SELECT model, old, new FROM oom_enterprise.moved")
for model, old, new in env.cr.fetchall():
    now[model.removeprefix("marketing."), old] = new
campaign = {i: Campaign.browse(now["campaign", i]) for i in (1, 2, 3, 5, 6)}
step = {i: Step.browse(now.get(("activity", i))) for i in range(11, 64)}
did = {old: Did.browse(new) for (m, old), new in now.items() if m == "trace"}
person = {old: Person.browse(new) for (m, old), new in now.items() if m == "participant"}

# --- campaigns: stopped, archived stays archived, the one on a gone model is not here
assert ("campaign", 4) not in now and Campaign.search_count(
    [("pan_utm_campaign_id", "in", list(range(701, 707)))]
) == 5
first = campaign[1]
assert (first.name, first.state, first.model, first.is_periodic) == (
    "Welcome",
    "done",
    "res.partner",
    True,
)
assert first.pan_user_id.id == 9001 and first.field_id.name == "email_normalized"
assert first.tag_ids.mapped("name") == ["Newcomers"] and first.create_date.year == 2026
assert first.pan_utm_campaign_id.id == 701 and "Said on the campaign" in str(
    first.message_ids.mapped("body")
)
assert campaign[2].active is False and campaign[2].state == "done"
assert campaign[3].state == "draft" and campaign[3].editable_domain == "[(0, '=', 1)]"
assert "nothing_here" in str(campaign[3].message_ids.mapped("body")) and not campaign[3].pan_user_id
assert campaign[5].state == "done" and "no_such_field" in campaign[5].editable_domain
assert not campaign[3].field_id

# --- the tree: also a follower with a lower place in the table than what it follows
assert (
    step[14].parent_id == step[13]
    and step[13].parent_id == step[12]
    and step[12].parent_id == step[11]
)
assert not step[17] and not step[18]
told = str(first.message_ids.mapped("body"))
assert "(whatsapp)" in told
# A text has a place only with the app for texts, which needs Odoo's SMS Marketing.
texts = "sms" in dict(Step._fields["step_type"].selection)
assert bool(step[20]) == texts and ("(sms)" in told) != texts
assert (step[15].trigger_type, step[15].trigger_interval, step[15].trigger_interval_type) == (
    "mail_not_open",
    3,
    "days",
)
assert (step[15].expiry, step[15].expiry_interval, step[15].expiry_interval_type) == (
    True,
    2,
    "days",
)
assert step[15].server_action_id.id == 9500 and step[15].domain == '[("name", "!=", False)]'
assert step[16].trigger_type == "mail_bounce" and step[13].trigger_type == "mail_click"
assert step[19].step_type == "action" and not step[19].server_action_id
assert step[12].name == "Act 602"

# --- the mails are the same ones, with their design; the shared one has a copy
assert [step[i].pan_mailing_id.id for i in (11, 12, 13)] == [901, 902, 903]
assert (
    step[12].pan_mailing_id.state == "draft"
    and step[11].pan_mailing_id.pan_configuration_id == first
)
assert "Design of 901" in step[11].pan_mailing_id.body_html
shared = step[14].pan_mailing_id | step[21].pan_mailing_id
assert (
    len(shared) == 2 and 904 in shared.ids and all("Design of 904" in m.body_html for m in shared)
)
assert (step[14] | step[21]).pan_mailing_id.campaign_id.ids == [701, 702]
dates = env["utm.campaign"].browse([701, 702]).mapped("ab_testing_schedule_datetime")
assert [d.year for d in dates] == [2020, 2020]
assert Mailing.browse(905).state == "draft" and not Mailing.browse(905).pan_automation_step_id
assert Mailing.browse(910).state == "done"


# --- participants and what they had
def of(i):
    return did[i].state, did[i].pan_reason or ""


assert of(1001) == ("done", "") and did[1001].mail_status == "open" and did[1001].mail_clicked_on
assert of(1002)[0] == "scheduled" and str(did[1002].scheduled_date) == "2026-01-02 09:30:00"
assert of(1003) == ("cancel", "Parent activity mail opened")
assert of(1012)[0] == "scheduled" and not did[1012].scheduled_date and not did[1012].expiry_date
assert of(1013)[0] == "rejected" and "activity filter" in of(1013)[1]
assert did[1021].mail_status == "bounce" and of(1023)[0] == "done"
assert of(1031)[0] == "error" and "no address" in did[1031].error_trace
assert (
    of(1041) == ("cancel", "Record deleted")
    and person[105].pan_end_reason == "deleted"
    and not person[105].res_id
)
assert [did[i].parent_position for i in (1051, 1052, 1053, 1054)] == [0, 1, 2, 3]
assert of(1055) == ("cancel", "The participant had finished") and person[106].state == "done"
assert of(1061) == ("cancel", "It was planned twice") and person[107].is_orphan_record
assert (
    person[101].res_id == 9101 and person[101].state == "run" and not person[101].is_orphan_record
)
assert person[108].is_test and did[1072].is_test
assert of(1081)[0] == "error" and "may have gone out" in of(1081)[1]
assert of(1091)[0] == "scheduled" and of(1101) == ("cancel", "Unknown state: paused")
assert of(1111)[0] == "cancel" and person[111].pan_end_reason == "removed"
assert (
    of(1122) == ("cancel", "This activity has no place here")
    and not did[1122].configuration_step_id
)
assert [of(1123)[0], of(1124)[0]] == ["scheduled", "cancel"] and did[
    1123
].configuration_step_id == step[15]
assert str(did[1123].expiry_date) == "2026-01-06 09:00:00" and did[1125].name == "Deleted activity"
assert (
    of(1133) == ("cancel", "It was planned twice")
    and person[115].state == "done"
    and person[116].is_orphan_record
)
assert "Said on the participant" in str(
    env["mail.message"]
    .search([("model", "=", "automation.record"), ("res_id", "=", person[101].id)])
    .mapped("body")
)

# --- the figures are the old ones: on the traces, each on its own activity
Trace = env["mailing.trace"]
assert (
    Trace.browse(5001).pan_record_step_id == did[1001]
    and Trace.browse(5201).pan_record_step_id == did[2001]
)
assert Trace.browse(5054).mass_mailing_id == step[14].pan_mailing_id
assert Trace.browse(5201).mass_mailing_id == step[21].pan_mailing_id
assert env["link.tracker.click"].browse(4102).mass_mailing_id == step[21].pan_mailing_id
assert env["link.tracker.click"].browse(4101).mass_mailing_id.id == 901
figures = ("sent", "opened", "clicked", "bounced", "failed")
assert [step[11][f"pan_{f}_count"] for f in figures] == [6, 2, 1, 1, 2]
assert [step[14][f"pan_{f}_count"] for f in figures] == [1, 0, 0, 0, 0]
assert [step[21][f"pan_{f}_count"] for f in figures] == [1, 1, 1, 0, 0]
assert [step[61][f"pan_{f}_count"] for f in figures] == [5000, 2500, 0, 0, 0]
assert Did.search_count([("configuration_id", "=", campaign[6].id)]) == 15000
assert (
    Did.search_count([("configuration_id", "=", campaign[6].id), ("state", "=", "scheduled")])
    == 5000
)
env.cr.execute(
    "SELECT count(*) FROM automation_record_step WHERE id > nextval('automation_record_step_id_seq')"
)
assert env.cr.fetchone()[0] == 0

# --- who may work with it
assert env["res.users"].browse(9001).has_group("mass_mailing.group_mass_mailing_user")


# --- the responsible starts it: each goes on where it was, and nobody gets a mail twice
env.cr.commit()
step[19].server_action_id = 9500
step[20].unlink()  # it has no text to send
went = []


def send(self, message, *args, **kw):
    went.append((message["To"], str(message["Subject"])))
    return message["Message-Id"]


IrMail = type(env["ir.mail_server"])
had = {
    t.email
    for t in Trace.search(
        [("mass_mailing_id", "=", 901), ("trace_status", "not in", ("error", "cancel"))]
    )
}
assert "reader9101@mk.example.com" in had
with (
    patch.object(IrMail, "send_email", send),
    patch.object(IrMail, "_connect__", lambda *a, **k: None),
):
    first.with_user(9001).start_automation()
    for _ in range(3):
        env["automation.configuration"].cron_automation()
        Did._cron_automation_steps()
    env["mail.mail"].search([("state", "=", "outgoing")]).send()
hello = [to for to, subject in went if "Hello" in subject]
again = [to for to in hello if any(address in to for address in had)]
assert not again, again
assert len(hello) == len(set(hello)) and any("reader9108@" in to for to in hello), hello
opened = [to for to, subject in went if "You opened" in subject]
assert len(opened) == 1 and "reader9101@" in opened[0], opened
assert not any("reader9105@" in to for to, _s in went), went
assert not any("reader9106@" in to and "You opened" in s for to, s in went), went
assert first.state != "done" and did[1012].state == "scheduled" and did[1055].state == "cancel"
assert not any("reader9113@" in to for to, _s in went), went
# A mail of before the move that is opened now still leads to what waits for it.
Trace.browse(5011).set_opened()
assert did[1012].state == "scheduled" and did[1012].scheduled_date
print("OOM started", first.state, len(went), sorted({s for _t, s in went}))
env.cr.rollback()
