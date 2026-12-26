from unittest.mock import patch

from odoo.exceptions import UserError

Campaign = env["automation.configuration"].with_context(active_test=False)
env.cr.execute("SELECT old, new FROM oom_enterprise.moved WHERE model = 'marketing.campaign'")
campaign = {old: Campaign.browse(new) for old, new in env.cr.fetchall()}
assert len(campaign) == 16 and {c.state for c in campaign.values()} == {"done"}

# Whom the filter of the backup finds, read from the rows of the fixture by hand: a list has its
# members, also who unsubscribed from it.
everybody = {9201, 9202, 9203, 9204, 9205, 9206, 9207}
same = {
    1: everybody,
    2: {9201, 9202, 9206},
    3: {9201, 9202, 9203, 9204, 9206},
    4: {9201, 9202, 9205, 9206},
    7: {9201, 9206},
    8: everybody,
    9: {9201, 9202, 9206},
    14: {9203, 9204, 9205, 9207},
    15: {9202},
}
found = {i: set(c._get_automation_records_to_create().ids) for i, c in campaign.items() if i != 13}
wrong = {i: (sorted(found[i]), sorted(ids)) for i, ids in same.items() if found[i] != ids}
assert not wrong, wrong


def told(i):
    return str(campaign[i].message_ids.mapped("body"))


# --- the conditions of the app: only where they change nothing
assert {i for i, c in campaign.items() if c.pan_all_contacts} == {1, 4, 5, 8, 14, 15}
assert {i: c.pan_mailing_list_ids.ids for i, c in campaign.items() if c.pan_mailing_list_ids} == {
    7: [51]
}
assert "Friends" in told(8) and "On the mail" in told(9) and "mailing lists" not in told(2).lower()
assert campaign[9]._pan_lists().ids == [51]

# --- a filter that names the user is about the responsible now, and says so
assert campaign[5].editable_domain == "[('create_uid', '=', uid)]" and found[5] == {9203, 9205}
assert "user.id" in told(5) and "names the user" in told(5)
only = campaign[16].automation_step_ids
assert only.domain == "[('create_uid', '!=', uid)]" and "names the user" in told(16)

# --- what cannot be read lets nobody in, and does not start
for i, word in ((6, "nothing_here"), (10, "ref("), (11, "user.partner_id")):
    assert campaign[i].editable_domain == "[(0, '=', 1)]" and not found[i], i
    assert "does not work here" in told(i) and word in told(i), i
assert campaign[12].editable_domain == "[(0, '=', 1)]" and not found[12]
assert "no_such_field" in campaign[13].editable_domain

# --- the responsible cannot see one of the two: named, with the numbers
assert found[16] == {9101} and "1 do not get in; 0 others do" in told(16), told(16)
assert not [i for i in campaign if i != 16 and "do not get in" in told(i)]

# --- started: those people are in, and no mail to who unsubscribed or was not in the audience
env.cr.commit()
went = []


def send(self, message, *args, **kw):
    went.append((str(message["Subject"]), message["To"]))
    return message["Message-Id"]


IrMail = type(env["ir.mail_server"])
starts = {i for i in campaign if i not in (6, 10, 11, 12, 13)}
with (
    patch.object(IrMail, "send_email", send),
    patch.object(IrMail, "_connect__", lambda *a, **k: None),
):
    for i, one in campaign.items():
        try:
            with env.cr.savepoint():
                one.with_user(9001).start_automation()
            assert i in starts, i
        except UserError:
            assert i not in starts, i
    env["automation.configuration"].cron_automation()
    env["automation.record.step"]._cron_automation_steps()
for i, people in same.items():
    got = env["automation.record"].search([("configuration_id", "=", campaign[i].id)])
    assert set(got.mapped("res_id")) == people, i
    mailed = {n for s, to in went for n in everybody if s == f"Mail {i}" and f"c{n}@" in to}
    # Out of one list and in another one: Mailing Lists and a filter both go by the one they are in.
    out = {2: {9202}, 3: {9202, 9204}, 4: {9202}, 7: set(), 9: {9202}}
    if i in out:
        assert mailed == people - out[i], (i, mailed)
print("OOM audience", len(went), "mails")
env.cr.rollback()
