# What planning_links.sql has to look like in Open Planning: Projects and Sales.
env = env(context={**env.context, "active_test": False})
cr = env.cr
cr.execute("SELECT old, new FROM oom_enterprise.moved WHERE model = 'planning.slot'")
shifts = {old: env["pan.planning.shift"].browse(new) for old, new in cr.fetchall()}
is_ = {
    old: (s.project_id.id, s.task_id.id, s.sale_line_id.id, s.sale_order_id.id)
    for old, s in shifts.items()
}
usual = (9201, 9401, 9701, 9601)
assert is_ == {
    1: usual,
    2: (9202, 9403, False, False),
    3: (9201, 9402, False, False),
    4: (9201, False, False, False),
    **dict.fromkeys((5, 6, 7, 8), (False,) * 4),
    10: usual,
    11: usual,
    12: (9201, 9402, 9701, 9601),
    13: usual,
}, is_
sent = {old: (s.sent_project_id.id, s.sent_task_id.id) for old, s in shifts.items()}
assert sent.pop(2) == (9202, 9403) and set(sent.values()) == {(False, False)}
rows = {r.shift_id: r for r in env["pan.planning.schedule"].search([])}
assert len(rows) == 12
assert all(
    (rows[s].project_id, rows[s].task_id, rows[s].start) == (s.project_id, s.task_id, s.start)
    for s in shifts.values()
)
# The app itself finds nothing that was changed, and nothing of another company.
every = env["pan.planning.shift"].search([])
every._check_project_company()
every._check_sale_company()
every._mark_changed()
assert every.filtered("to_resend") <= shifts[2]
line = shifts[1].sale_line_id
assert line.pan_planned_hours == 40 and line.order_id.pan_planned_hours == 40

# A new shift of the repeat is for the same; the one for another task was changed by hand.
repeat = shifts[10].repeat_id
assert repeat.shift_ids.filtered("repeat_changed") == shifts[12]
assert repeat.first_step == 0
repeat._generate()
made = env["pan.planning.shift"].search([]) - every
assert made and {
    (s.project_id.id, s.task_id.id, s.sale_line_id.id, s.sale_order_id.id) for s in made
} == {usual}
assert not made.filtered(lambda s: s.start <= shifts[13].start)
env.cr.rollback()
