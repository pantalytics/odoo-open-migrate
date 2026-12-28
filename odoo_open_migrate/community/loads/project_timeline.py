"""When a task was planned to start, into the project timeline of Open Planning
(`pan_project_timeline`).

    project_task.planned_date_begin    Planned Start

The end is the task's deadline, which is Community's own and stayed. A start after the deadline
cannot be there: such a task has its deadline only, and is counted.
"""

DONE = "project_task.planned_date_begin"  # so that a second run leaves what a person changed since
cr = env.cr

cr.execute(f"SELECT 1 FROM {kept.SCHEMA}.carried WHERE name = %s LIMIT 1", [DONE])
if not cr.fetchall() and "planned_date_begin" in kept.columns("project_task"):
    cr.execute(
        f"""
        UPDATE project_task t SET pan_planned_start = k.planned_date_begin
          FROM {kept._from("project_task")} k
         WHERE k.id = t.id AND k.planned_date_begin IS NOT NULL
               AND coalesce(k.planned_date_begin <= t.date_deadline, true)
        RETURNING t.id"""
    )
    kept.carried(DONE, [i for (i,) in cr.fetchall()])
    cr.execute(
        f"SELECT count(*) FROM {kept._from('project_task')} k JOIN project_task t ON t.id = k.id "
        "WHERE k.planned_date_begin > t.date_deadline"
    )
    if late := cr.fetchone()[0]:
        kept.note(f"Project: {late} tasks were planned to start after their deadline. They have "
                  "only the deadline here.")  # fmt: skip
    env.invalidate_all()
