# What timesheets.sql has to look like in Open Timesheets, after the load script, twice.
from datetime import date, datetime

env = env(context={**env.context, "active_test": False})
cr = env.cr
Line = env["account.analytic.line"]
lines = {i: Line.browse(9500 + i) for i in range(1, 7)}
assert {i: x.pan_approval_state for i, x in lines.items()} == {
    1: "approved", 2: "approved", 3: "open", 4: "open", 5: "time_off", 6: "open"
}  # fmt: skip
assert not lines[1].pan_approved_by_id and not lines[1].pan_approved_on
hours = "concat_ws('|', id, date, unit_amount, amount, name, task_id)"
cr.execute(
    f"SELECT hours = (SELECT md5(string_agg({hours}, ',' ORDER BY id)) FROM account_analytic_line),"
    " (SELECT count(*) FROM mail_mail WHERE id > mail) FROM oom_enterprise.test_before"
)
assert cr.fetchone() == (True, 0)

periods = env["pan.timesheet.approval"].search([])
assert [(p.employee_id.id, p.date_from, p.date_to) for p in periods] == [
    (9202, date(2025, 1, 1), date(2026, 3, 8))
]
people = {i: env["hr.employee"].browse(9200 + i) for i in range(1, 5)}
assert people[2].pan_timesheet_approver_id.id == 9001 and not people[3].pan_timesheet_approver_id
company = env["res.company"].browse(1)
assert (company.pan_timer_minimum, company.pan_timer_rounding) == (10, 15)
assert company.pan_remind_employee and company.pan_remind_employee_interval == "months"
assert company.pan_remind_employee_delay == 28 and not company.pan_remind_approver
assert company.pan_remind_employee_next > datetime.now()

timers = {t.user_id.id: t for t in env["pan.timesheet.timer"].search([])}
assert sorted(timers) == [9002, 9004]
cr.execute("SELECT timer_start FROM oom_enterprise.e_timer_timer WHERE id = 1")
assert timers[9002].started_on == cr.fetchone()[0] and timers[9002].task_id.id == 9401
assert timers[9004].name == "Work 4" and timers[9004].project_id.id == 9201
cr.execute("SELECT id FROM oom_enterprise.carried WHERE name = 'timer_timer' ORDER BY id")
assert cr.fetchall() == [(1,), (6,)]
text = "\n".join(said)
for words in (
    "2 hours that were validated are approved", "1 validated hours are of time off",
    "1 hours that nobody validated are of days that were closed",
    "1 employees had an approver without", "1 settings of the timer or of a reminder",
    "1 companies remind people", "2 timers were running", "1 people had more than one timer",
    "1 timers were paused", "2 running timers were on something",
):  # fmt: skip
    assert words in text, words

# The work goes on: stop the timer, write hours, approve a week. An approved one stays closed.
worker, boss = env["res.users"].browse(9002), env["res.users"].browse(9001)
Timer = env["pan.timesheet.timer"].with_user(worker)
before = Line.search([])
Timer.stop_timer(timers[9002].id)
new = Line.search([]) - before
assert len(new) == 1 and new.employee_id == people[2] and new.task_id.id == 9401
assert new.unit_amount in (1.0, 0.75), new.unit_amount  # 50 minutes, in steps of a quarter
try:
    with cr.savepoint():
        Line.with_user(worker).create(
            {"project_id": 9201, "task_id": 9401, "date": "2026-03-03", "unit_amount": 1,
             "employee_id": 9202}
        )  # fmt: skip
except Exception as error:
    assert "approved" in str(error), error
else:
    raise AssertionError("an approved week took more hours")
action = lines[4].with_user(boss).action_pan_approve()
wizard = env[action["res_model"]].with_user(boss).browse(action["res_id"])
wizard.action_approve()
env.invalidate_all()
assert lines[4].pan_approval_state == "approved" and lines[4].pan_approved_by_id == boss
cr.rollback()
