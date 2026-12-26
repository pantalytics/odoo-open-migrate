-- Links between Enterprise's apps stay off when Odoo merges the app they waited for.
--
-- 19.0 merges Employee Contracts into Employees. A database that ever saw Enterprise's code still
-- lists its links, "install with Employee Contracts and Planning" for one, and now everything one
-- waits for is there: Odoo marks it to be installed, has no code for it, and says so at every
-- update. The target is Community, so none of them is ever installed by itself.
DO $oom$
BEGIN
  IF to_regclass('ir_module_module') IS NULL THEN
    RETURN;
  END IF;
  UPDATE ir_module_module SET auto_install = false
   WHERE auto_install AND state NOT IN ('installed', 'to upgrade') AND license LIKE 'OEEL%';
END $oom$;
