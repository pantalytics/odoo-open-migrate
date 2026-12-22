-- The values an automation writes: "set Status to Done".
--
-- OpenUpgrade makes one action per field out of ir.server.object.lines, but copies the
-- value only when it is a Python expression. 17.0 runs an action on `value`, so every
-- fixed text, number, selection or record is written as empty.
-- An action that creates a record keeps only the name in 17.0; the others are named.
DO $oom$
DECLARE
  ids text;
BEGIN
  IF to_regclass('ir_server_object_lines') IS NULL
     OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
                     AND table_name = 'ir_act_server' AND column_name = 'old_ias_id') THEN
    RETURN;
  END IF;

  -- A record: one line each, also when several lines add to the same field.
  UPDATE ir_act_server
     SET value = split_part(resource_ref, ',', 2)
   WHERE old_ias_id IS NOT NULL AND state = 'object_write' AND evaluation_type = 'value'
     AND value IS NULL AND resource_ref LIKE '%,%';

  UPDATE ir_act_server a
     SET value = l.value
    FROM (SELECT DISTINCT ON (server_id, col1) server_id, col1, value
            FROM ir_server_object_lines WHERE evaluation_type <> 'equation'
           ORDER BY server_id, col1, id DESC) l
   WHERE l.server_id = a.old_ias_id AND l.col1 = a.update_field_id
     AND a.state = 'object_write' AND a.evaluation_type = 'value' AND a.value IS NULL;

  SELECT string_agg(DISTINCT a.id::text, ', ') INTO ids
    FROM ir_act_server a
    JOIN ir_server_object_lines l ON l.server_id = a.id
    LEFT JOIN ir_model_fields f ON f.id = l.col1
   WHERE a.state = 'object_create' AND (f.name IS DISTINCT FROM 'name' OR l.evaluation_type = 'equation');
  IF ids IS NOT NULL THEN
    RAISE WARNING 'server_actions_17: check these server actions by hand, 17.0 creates a record with a fixed name only: ids %', ids;
  END IF;
END
$oom$;
