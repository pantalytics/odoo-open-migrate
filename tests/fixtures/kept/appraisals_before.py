"""Invented people: Emma, her manager Mark, a colleague Cleo, and Hanna of HR."""

from odoo.tests import new_test_user

people = {}
for login, name, groups in (
    (("mark", "Mark", "base.group_user"), ("emma", "Emma", "base.group_user"),
     ("cleo", "Cleo", "base.group_user"), ("boss", "Boss", "base.group_user"),
     ("hanna", "Hanna", "hr.group_hr_manager"))
):  # fmt: skip
    user = new_test_user(env, login, groups=groups, name=name, password=f"{login}-{login}")
    people[login] = env["hr.employee"].create({"name": name, "user_id": user.id})
people["emma"].parent_id = people["boss"]
ids = {k: v.id for k, v in people.items()}
picture = env["ir.attachment"].create(
    {"name": "p.png", "raw": b"x", "res_model": "oom:x.appraisal", "res_id": 1, "public": True}
)
other = env["ir.attachment"].create({"name": "o.png", "raw": b"x"})
message = env["mail.message"].create({"body": "SECRET-NOTE", "message_type": "comment"})
env.flush_all()
env.cr.execute("UPDATE mail_message SET model = 'oom:x.appraisal', res_id = 1 WHERE id = %s",
               [message.id])  # fmt: skip
env.cr.execute("CREATE TABLE oom_enterprise.test_ids AS SELECT %s::jsonb AS v",
               [__import__("json").dumps(ids | {"picture": picture.id, "other": other.id})])  # fmt: skip
env.cr.execute(
    "INSERT INTO oom_enterprise.e_x_appraisal SELECT i, %s, %s, '2025-05-01', s, "
    "'EMPTEXT ' || i, 'MANTEXT ' || i, CASE WHEN i = 1 THEN %s ELSE 'PRITEXT ' || i END, e, m, r, "
    "true, 2, '2025-03-01 09:00', 2, '2025-03-01 09:00' FROM (VALUES (1, '3_done', true, true, 1), "
    "(2, '2_pending', false, false, NULL), (3, '1_new', false, false, NULL), "
    "(4, '4_cancel', true, true, NULL), (5, 'on_the_moon', true, false, NULL)) v(i, s, e, m, r)",
    [ids["emma"], 1,
     f'PRITEXT 1 <img src="/web/image/{picture.id}"/><img src="/web/image/{other.id}"/>'],
)  # fmt: skip
env.cr.execute("INSERT INTO oom_enterprise.e_x_appraisal_people SELECT i, %s FROM generate_series(1, 5) i",
               [ids["mark"]])  # fmt: skip
env.cr.execute("INSERT INTO oom_enterprise.e_x_goal VALUES (1, %s, 'Weld', '2026-01-01', '075', 'How', "
               "2, '2025-03-01', 2, '2025-03-01'), (2, 99999, 'Of nobody', NULL, '000', NULL, 2, "
               "'2025-03-01', 2, '2025-03-01')", [ids["emma"]])  # fmt: skip
env.cr.commit()
