-- Tasks that were closed stay closed.
--
-- In 16.0 a task is closed when its stage is folded (is_closed). In 17.0 its state says
-- so. OpenUpgrade closes only the tasks that were also marked ready or blocked, so a task
-- in "Done" with the plain grey dot is open again, and whatever waits for it is blocked.
-- It also reopens a closed task that has an open dependency; Odoo 17 itself does not.
DO $oom$
BEGIN
  IF (SELECT count(*) FROM information_schema.columns
       WHERE table_schema = 'public' AND table_name = 'project_task'
         AND column_name IN ('is_closed', 'kanban_state', 'state')) < 3 THEN
    RETURN;
  END IF;

  UPDATE project_task
     SET state = CASE kanban_state WHEN 'blocked' THEN '1_canceled' ELSE '1_done' END
   WHERE is_closed AND kanban_state IN ('normal', 'done', 'blocked')
     AND state NOT IN ('1_done', '1_canceled');

  UPDATE project_task t
     SET state = CASE t.kanban_state WHEN 'done' THEN '03_approved'
                                     WHEN 'blocked' THEN '02_changes_requested'
                                     ELSE '01_in_progress' END
   WHERE t.state = '04_waiting_normal'
     AND NOT EXISTS (SELECT 1 FROM task_dependencies_rel r JOIN project_task d ON d.id = r.depends_on_id
                      WHERE r.task_id = t.id AND d.state NOT IN ('1_done', '1_canceled'));
END
$oom$;
