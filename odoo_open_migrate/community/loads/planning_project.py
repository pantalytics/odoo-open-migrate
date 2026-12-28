"""The project and task of a shift into Open Planning: Projects (`pan_planning_project`), after
planning.py brought the shifts.

The backup itself says which field of a shift pointed to a project and which to a task. A shift
that waits to be sent again gets both as sent too, as planning.py does with the rest. A shift
template has the project that it had.
"""

cr = env.cr
DONE = "planning_slot.project_id"  # so that a second run leaves what a person changed since
NOTE = """Planning: {} shifts lost their project or task: it is gone, of another company, or the
 task is of another project."""


def load_projects():
    project = kept.pointing("planning_slot", "project.project", "project_id")
    task = kept.pointing("planning_slot", "project.task", "task_id")
    project, task = (f's."{name}"::int' if name else "NULL::int" for name in (project, task))
    cr.execute(
        f"""
        CREATE TEMP TABLE pl_project ON COMMIT DROP AS
        SELECT s.id AS old, n.id AS new, {project} AS had, {task} AS had_task,
               p.id AS project, CASE WHEN t.project_id = p.id
               AND coalesce(t.company_id, n.company_id) = n.company_id THEN t.id END AS task
          FROM {kept._from("planning_slot")} s
          JOIN {kept.SCHEMA}.moved m ON m.model = 'planning.slot' AND m.old = s.id
          JOIN pan_planning_shift n ON n.id = m.new
          LEFT JOIN project_task t ON t.id = {task}
          LEFT JOIN project_project p ON p.id = coalesce({project}, t.project_id)
               AND coalesce(p.company_id, n.company_id) = n.company_id
         WHERE coalesce({project}, {task}) IS NOT NULL;
        UPDATE pan_planning_shift n SET project_id = l.project, task_id = l.task,
               sent_project_id = CASE WHEN n.to_resend THEN l.project END,
               sent_task_id = CASE WHEN n.to_resend THEN l.task END
          FROM pl_project l WHERE l.new = n.id;
        SELECT old, had IS NOT NULL AND project IS NULL OR had_task IS NOT NULL AND task IS NULL
          FROM pl_project"""
    )
    rows = cr.fetchall()
    kept.carried(DONE, [old for old, _lost in rows])
    if lost := sum(lost for _old, lost in rows):
        kept.note(NOTE.replace("\n", "").format(lost))
    env.invalidate_all()


def load_template_projects():
    project = kept.pointing("planning_slot_template", "project.project", "project_id")
    if project:
        cr.execute(
            f"UPDATE pan_planning_template n SET project_id = p.id "
            f"FROM {kept._from('planning_slot_template')} t JOIN {kept.SCHEMA}.moved m "
            "ON m.model = 'planning.slot.template' AND m.old = t.id "
            f'JOIN project_project p ON p.id = t."{project}"::int WHERE n.id = m.new'
        )


cr.execute(f"SELECT 1 FROM {kept.SCHEMA}.carried WHERE name = %s LIMIT 1", [DONE])
if not cr.fetchall() and kept.has("planning_slot"):
    load_projects()
    load_template_projects()
