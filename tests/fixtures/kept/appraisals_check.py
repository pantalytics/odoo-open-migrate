Appraisal = env["hr.appraisal"].with_context(active_test=False)
new = dict(kept.now([("x.appraisal", i) for i in range(1, 6)]))
at = {i: Appraisal.browse(new["x.appraisal", i][1]) for i in range(1, 6)}
users = {u.login: u for u in env["res.users"].search([])}


def reads(login, i, name):
    """The text as this person gets it, "" when it is refused or empty."""
    env.invalidate_all()
    record = at[i].with_user(users[login])
    try:
        return str(record.read([name])[0][name] or "")
    except Exception:
        return ""


assert Appraisal.search_count([]) == 5
assert [at[i].state for i in range(1, 6)] == ["3_done", "2_pending", "1_new", "1_new", "1_new"]
assert [at[i].active for i in range(1, 6)] == [True, True, True, False, True]
assert str(at[1].date_close) == "2025-05-01" and at[1].manager_ids.name == "Mark"
assert at[1].pan_rating_id.name == "Strong"

# A private note is for who appraises. The employee and a colleague never get it, nor from SQL.
for i in range(1, 6):
    assert "PRITEXT" in reads("mark", i, "note"), i
    for login in ("emma", "cleo"):
        assert "PRITEXT" not in reads(login, i, "note"), (login, i)
env.cr.execute("SELECT count(*) FROM hr_appraisal WHERE coalesce(note, '') <> ''")
assert env.cr.fetchone() == (0,)
for name in ("employee_feedback", "manager_feedback", "note"):
    assert not reads("cleo", 1, name)
# Somebody above the employee who did not appraise is not made an appraiser.
assert users["boss"].employee_id not in Appraisal.search([]).manager_ids
# What was shared is, what was not is not.
assert "MANTEXT" in reads("emma", 1, "manager_feedback")
assert "MANTEXT" not in reads("emma", 2, "manager_feedback")
assert "EMPTEXT" in reads("mark", 1, "employee_feedback")
assert "EMPTEXT" not in reads("mark", 2, "employee_feedback")
# The rating as the feedback of the manager: the employee of an appraisal that is done knows it.
assert not reads("cleo", 1, "pan_rating_id")

# The picture in the private note is as private, and one of somebody else stays where it was.
env.cr.execute("SELECT v FROM oom_enterprise.test_ids")
[ids] = env.cr.fetchone()
picture, other = (env["ir.attachment"].browse(ids[k]) for k in ("picture", "other"))
assert picture.res_model == "pan.appraisal.text" and not picture.public
assert not other.res_model
for login in ("emma", "cleo"):
    assert not picture.with_user(users[login]).has_access("read"), login

# A note in the messages: nobody finds it on the appraisal.
assert not any("SECRET-NOTE" in (m.body or "") for a in at.values() for m in a.message_ids)
assert any("1 messages and notes were not carried" in n for n in said), said

goal = env["pan.appraisal.goal"].search([])
assert (goal.name, goal.progress, str(goal.deadline)) == ("Weld", "75", "2026-01-01")
assert not goal.with_user(users["cleo"]).has_access("read")
assert any("1 have a status we do not know" in n for n in said), said
