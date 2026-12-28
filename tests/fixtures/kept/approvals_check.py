# What approvals.sql has to look like in Open Approvals. Runs after the load scripts, twice.
from datetime import date, datetime

env = env(context={**env.context, "active_test": False})
cr = env.cr


def one(sql, *args):
    cr.execute(sql, args)
    return cr.fetchone()[0]


def now(model):
    cr.execute("SELECT old, new FROM oom_enterprise.moved WHERE model = %s", (model,))
    return dict(cr.fetchall())


types, requests = now("approval.category"), now("approval.request")
T = {old: env["pan.approval.type"].browse(new) for old, new in types.items()}
R = {old: env["pan.approval.request"].browse(new) for old, new in requests.items() if old < 1000}


def asked(old):
    lines = R[old].approver_ids.sorted("sequence")
    return [(a.user_id.id - 9000, a.state, a.required) for a in lines]


# Nobody heard anything, and only what one person still has to do was added.
assert one("SELECT count(*) FROM mail_mail") == 0
assert one("SELECT count(*) FROM mail_message WHERE message_type = 'user_notification'") == 0
assert one("SELECT count(*) FROM mail_message WHERE model = 'pan.approval.request'") == 2

# Types
starters = env["pan.approval.type"].search([("id", "not in", list(types.values()))])
assert len(starters) == 8 and not any(starters.mapped("active"))
t = T[1]
assert (t.name, t.description, t.minimum, t.use_products, t.use_files) == (
    "Purchases", "Laptops", 2, "required", "required")  # fmt: skip
assert [(a.user_id.id, a.required) for a in t.approver_ids] == [(9004, True), (9003, True)]
assert (t.number_prefix, t.sequence_id.id, t.creates_order) == ("PREQ/", 9001, True)
assert (
    one("SELECT id FROM ir_attachment WHERE res_model = %s AND res_id = %s", t._name, t.id) == 90002
)
assert (T[2].use_manager, T[2].in_order, T[2].choose_approvers) == ("required", True, "optional")
assert (T[3].choose_approvers, T[3].allow_own, T[1].allow_own) == ("required", True, False)
assert (T[3].create_date, T[3].creates_order) == (datetime(2024, 1, 2, 8), False)
assert (T[4].active, T[4].minimum, T[4].use_files) == (False, 3, "optional")
assert (T[5].active, T[5].minimum, T[5].use_date, T[5].use_manager) == (True, 1, "no", "optional")
assert T[5].sequence_id.number_next_actual == 42

# Requests, in the order they were made: the list shows the last one first
assert sorted(requests, key=requests.get) == sorted(requests)
assert set(R) == {*range(101, 116)} - {108}
r = R[101]
assert (r.state, r.number, r.name, r.minimum, r.submit_round) == (
    "submitted",
    "PREQ/0007",
    "Purchases",
    2,
    1,
)
assert (r.submit_date, r.create_date, r.create_uid.id, r.decision_date) == (
    datetime(2025, 3, 1, 9, 30), datetime(2025, 3, 1, 9), 9005, False)  # fmt: skip
assert one("SELECT amount FROM pan_approval_request WHERE id = %s", r.id) * 1000 == 1234565
assert (r.quantity, r.partner_id.id, r.location, r.reference) == (2.5, 9009, "Hall 3", "R-1")
assert (str(r.reason), r.date_end) == ("<p>Because</p>", datetime(2025, 3, 12, 16))
assert asked(101) == [(4, "pending", False), (3, "approved", True)]
assert r.message_ids.ids == [90002, 90001] and r.file_ids.ids == [90001]
assert sorted(r.message_partner_ids.ids) == [9004, 9005]
assert sorted((x.name, x.quantity, x.product_id.id) for x in r.line_ids) == [
    ("Gone thing", 3, False), ("Laptop", 0.125, 9001), ("Something green", 1, False)]  # fmt: skip
line = R[102].line_ids
assert (line.name, line.vendor_id.id, line.purchase_line_ids.ids) == ("A fast one", 9009, [9001])
assert (R[102].state, R[102].to_order, R[102].partner_id.id) == ("approved", False, False)
assert (R[103].state, asked(103), R[103].optional_user_ids.ids) == ("draft", [], [9002])
assert not R[103].chosen_user_ids and not R[114].chosen_user_ids, "nobody had to say yes"
assert (R[103].submit_round, R[103].minimum, R[103].file_ids.ids) == (0, 0, [90003])
assert asked(104) == [(3, "pending", True), (4, "waiting", False)] and R[104].in_order
assert asked(105) == [(3, "refused", True), (4, "not_needed", False)] and R[105].state == "refused"
assert (R[106].state, asked(106)) == ("cancelled", [(3, "not_needed", False)])
assert R[107].allow_own and not R[101].allow_own
assert (R[109].user_id.id, R[109].state, R[109].approver_ids.ids) == (1, "submitted", [])
assert (R[110].minimum, R[111].state) == (1, "draft")
assert asked(112) == [(3, "approved", True)]
assert (R[113].number, R[114].optional_user_ids.ids) == ("LOST-0041", [9004])
assert (R[115].number, R[115].name) == (False, "PREQ/0010 with a story")
assert one("SELECT count(*) FROM pan_approval_request WHERE state = 'approved'") == 20003
assert one("SELECT count(*) FROM pan_approval_approver WHERE state = 'approved'") == 40005

# Activities: kept with their number and date, made only for who had none.
kind = env.ref("pan_approvals.mail_activity_type_approval")
ours = env["mail.activity"].search([("activity_type_id", "=", kind.id)])
assert {90001, 90003, 90004} < set(ours.ids) and len(ours) == 6
assert env["mail.activity"].browse(90001).date_deadline == date(2025, 3, 1)
assert env["mail.activity"].browse(90002).summary == "Call first"
assert not env["mail.activity"].browse(90005).activity_type_id
cr.execute("SELECT array_agg(id) FROM oom_enterprise.made WHERE model = 'mail.activity'")
assert set(cr.fetchone()[0]) == set(ours.ids) - {90001, 90003, 90004}

# Rights
manager, officer = (
    env.ref(f"pan_approvals.group_pan_approvals_{g}") for g in ("manager", "officer")
)
assert 9001 in manager.user_ids.ids and 9002 in officer.user_ids.ids
assert 9002 not in manager.all_user_ids.ids and 9003 not in officer.all_user_ids.ids

# What did not come along is in the export: not said to be carried.
cr.execute("SELECT name, id FROM oom_enterprise.carried")
carried = set(cr.fetchall())
assert not carried & {
    ("approval_request", 111),
    ("approval_approver", 17),
    ("approval_category", 5),
}
assert not carried & {
    ("approval_request", 108),
    ("approval_approver", 14),
    ("approval_product_line", 4),
}
assert {
    ("approval_request", 101),
    ("approval_approver", 1),
    ("approval_product_line", 1),
} <= carried


# The app goes on with it. Everything below is undone.
def told():
    env.flush_all()
    cr.execute("SELECT r.res_partner_id - 9000 FROM mail_notification r JOIN mail_message m "
               "ON m.id = r.mail_message_id AND m.message_type = 'user_notification' ORDER BY r.id")  # fmt: skip
    return [p for (p,) in cr.fetchall()]


def as_user(old, person):
    env.invalidate_all()
    record = R[old].with_user(9000 + person)
    return record.with_context(pan_submit_rounds=[[record.id, record.submit_round]])


as_user(115, 3).action_approve()
assert R[115].state == "submitted" and told() == [], "4 was asked in the old Odoo already"
as_user(115, 4).action_approve()
assert R[115].state == "approved" and told() == [5]
as_user(104, 3).action_approve()
assert R[104].state == "approved", "one approval was enough, and the one required gave it"
as_user(110, 3).action_approve()
assert R[110].state == "approved"
as_user(107, 3).action_approve()
assert R[107].state == "approved"
as_user(101, 4).action_refuse("Too dear")
assert R[101].state == "refused"
as_user(103, 5).action_submit()
assert (R[103].state, R[103].number) == ("submitted", "PREQ/0009"), "it keeps its number"
assert (T[1]._next_number(), T[5]._next_number()) == ("PREQ/0013", "LOST-0042"), "they go on"
as_user(101, 5).action_draft()
assert (R[101].state, R[101].number) == ("draft", "PREQ/0007")
cr.rollback()

# What has no place is said, and only that: of 19.0's own fields and of an archived request.
assert (
    "Approvals: 1 requests were archived. Requests have no archive here: they are in the list."
    in said
)
fields = [note for note in said if "has no place here for its field" in note]
assert fields == [
    "Approvals: an approval type has no place here for its field approval_properties_definition "
    "(1 filled in).",
    "Approvals: a request has no place here for its field approval_properties (1 filled in).",
], fields
