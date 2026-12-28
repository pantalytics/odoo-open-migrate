-- Enterprise's modules off, on the version the backup is on. Runs as the database's owner,
-- in one transaction, with `oom_enterprise.off` filled first (strip.py). What it does and
-- why in this order: docs/enterprise.md, "Taking Enterprise off".

CREATE TABLE oom_enterprise.tables (name text PRIMARY KEY, kept text NOT NULL, kind text NOT NULL, model text, module text);
CREATE TABLE oom_enterprise.fields (model text, name text, ttype text, relation text, label text, state text,
                                    link text, link_from text, link_to text, own jsonb, PRIMARY KEY (model, name));
CREATE TABLE oom_enterprise.carried (name text, id int, PRIMARY KEY (name, id));
CREATE TABLE oom_enterprise.selections (model text, field text, res_id int, value text);
CREATE TABLE oom_enterprise.views (id int PRIMARY KEY, name text, model text, arch text, why text);
CREATE TABLE oom_enterprise.notes (what text, n bigint);
CREATE TABLE oom_enterprise.boards (name text, module text);  -- Enterprise's dashboards that go
CREATE TABLE oom_enterprise.activity_types (id int PRIMARY KEY);  -- Enterprise's that stay, for what was done with them
CREATE TABLE oom_enterprise.employee_groups AS  -- what every employee had, before an open app switches a setting on
  WITH RECURSIVE has(id) AS (
    SELECT res_id FROM ir_model_data WHERE model = 'res.groups' AND module = 'base' AND name = 'group_user'
    UNION SELECT i.hid FROM has JOIN res_groups_implied_rel i ON i.gid = has.id)
  SELECT d.module || '.' || d.name AS name FROM has JOIN ir_model_data d ON d.model = 'res.groups' AND d.res_id = has.id;

CREATE FUNCTION oom_enterprise.kept_name(t text) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE WHEN length(t) <= 61 THEN 'e_' || t
              ELSE 'e_' || left(t, 50) || '_' || left(md5(t), 8) END $$;

CREATE FUNCTION oom_enterprise.is_table(t text) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                 WHERE n.nspname = 'public' AND c.relname = t AND c.relkind IN ('r', 'p')) $$;

CREATE FUNCTION oom_enterprise.has_column(t text, c text) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT EXISTS (SELECT 1 FROM information_schema.columns
                 WHERE table_schema = 'public' AND table_name = t AND column_name = c) $$;

-- Whether a dotted path of field names ("partner_id.country_id.code") still exists.
CREATE FUNCTION oom_enterprise.path_ok(start text, path text) RETURNS boolean LANGUAGE plpgsql STABLE AS $$
DECLARE part text; m text := start; f record;
BEGIN
  FOREACH part IN ARRAY string_to_array(trim(path), '.') LOOP
    IF part = 'id' THEN RETURN true; END IF;
    SELECT relation INTO f FROM ir_model_fields WHERE model = m AND name = part;
    IF NOT FOUND THEN RETURN false; END IF;
    m := f.relation;
  END LOOP;
  RETURN true;
END $$;

-- Who still owns what: an xml id of an installed module that stays. Studio and imports put
-- xml ids on Odoo's own models and fields too; those do not keep a model alive. Neither does an
-- app built on Enterprise, which gets one on every model it extends.
CREATE TEMP TABLE leaning ON COMMIT DROP AS
  WITH RECURSIVE l AS (
    SELECT name FROM oom_enterprise.off
    UNION SELECT m.name FROM l JOIN ir_module_module_dependency d ON d.name = l.name
            JOIN ir_module_module m ON m.id = d.module_id AND m.state IN ('installed', 'to upgrade'))
  SELECT name FROM l;
CREATE TEMP TABLE stays ON COMMIT DROP AS
  SELECT name FROM ir_module_module
   WHERE state IN ('installed', 'to upgrade') AND name NOT IN (SELECT name FROM leaning)
     AND name <> 'studio_customization';
CREATE TEMP TABLE owned ON COMMIT DROP AS
  SELECT d.model, d.res_id,
         bool_or(d.module IN (SELECT name FROM stays)) AS stays,
         bool_or(d.module IN (SELECT name FROM oom_enterprise.off)) AS off
    FROM ir_model_data d WHERE d.res_id IS NOT NULL GROUP BY 1, 2;
CREATE INDEX ON owned (model, res_id);

CREATE TEMP TABLE gone_models ON COMMIT DROP AS
  SELECT m.id, m.model, m.transient FROM ir_model m JOIN owned o ON o.model = 'ir.model' AND o.res_id = m.id
   WHERE o.off AND NOT o.stays AND m.state = 'base';
-- A design of a worksheet is a model of its own, made when somebody made the design: its answers are
-- of a job or a quality check and go with the designs, and so do the lists inside it that nobody
-- opens or points to from elsewhere. What the designs asked, and how the screen showed it, is kept.
CREATE TEMP TABLE gone_reports (id int) ON COMMIT DROP;
CREATE TABLE oom_enterprise.asked (id int, model text, name text, ttype text, relation text, relation_field text,
                                   label jsonb, help jsonb, required boolean, stored boolean, options jsonb);
CREATE TABLE oom_enterprise.shown (id int, model text, inherit_id int, priority int, arch jsonb);
CREATE TABLE oom_enterprise.designs (id int, model text);
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM gone_models WHERE model = 'worksheet.template')
     OR NOT oom_enterprise.has_column('worksheet_template', 'model_id') THEN RETURN; END IF;
  INSERT INTO gone_models
    WITH RECURSIVE sheets AS (
      SELECT m.id, m.model, m.transient FROM worksheet_template t JOIN ir_model m ON m.id = t.model_id AND m.state = 'manual'
      UNION
      SELECT m.id, m.model, m.transient FROM sheets s
        JOIN ir_model_fields f ON f.model = s.model AND f.ttype = 'one2many'
        JOIN ir_model m ON m.model = f.relation AND m.state = 'manual'
       WHERE NOT EXISTS (SELECT 1 FROM ir_model_fields o WHERE o.relation = m.model AND o.model NOT IN (s.model, m.model))
         AND NOT EXISTS (SELECT 1 FROM ir_act_window a WHERE a.res_model = m.model))
    SELECT * FROM sheets;
  INSERT INTO oom_enterprise.designs
    SELECT t.id, m.model FROM worksheet_template t JOIN ir_model m ON m.id = t.model_id AND m.state = 'manual';
  INSERT INTO oom_enterprise.asked
    SELECT f.id, f.model, f.name, f.ttype, f.relation, f.relation_field, to_jsonb(f.field_description),
           to_jsonb(f.help), coalesce(f.required, false), f.store,
           (SELECT jsonb_agg(jsonb_build_array(s.value, to_jsonb(s.name)) ORDER BY s.sequence, s.id)
              FROM ir_model_fields_selection s WHERE s.field_id = f.id)
      FROM ir_model_fields f JOIN ir_model m ON m.model = f.model AND m.state = 'manual'
     WHERE f.state = 'manual' AND f.model IN (SELECT model FROM gone_models);
  INSERT INTO oom_enterprise.shown
    SELECT v.id, v.model, v.inherit_id, v.priority, to_jsonb(v.arch_db) FROM ir_ui_view v
     WHERE v.type = 'form' AND v.active AND v.model IN (SELECT model FROM oom_enterprise.asked);
  IF oom_enterprise.has_column('worksheet_template', 'report_view_id') THEN
    INSERT INTO gone_reports SELECT report_view_id FROM worksheet_template WHERE report_view_id IS NOT NULL;
  END IF;
END $$;

CREATE TEMP TABLE gone_fields ON COMMIT DROP AS
  SELECT f.id, f.model, f.name, f.ttype, f.relation, f.relation_table, f.store, f.state
    FROM ir_model_fields f LEFT JOIN owned o ON o.model = 'ir.model.fields' AND o.res_id = f.id
   WHERE f.model IN (SELECT model FROM gone_models)
      OR (coalesce(o.off, false) AND NOT o.stays AND f.state = 'base'
          AND f.name NOT IN ('id', 'create_date', 'create_uid', 'write_date', 'write_uid', 'display_name'));

-- Custom fields that lean on something that goes: a relation to a model that goes, a related
-- or depends path through a field that goes. Until nothing new is found.
DO $$
DECLARE n int;
BEGIN
  LOOP
    INSERT INTO gone_fields
    SELECT f.id, f.model, f.name, f.ttype, f.relation, f.relation_table, f.store, f.state
      FROM ir_model_fields f
     WHERE f.state = 'manual' AND f.id NOT IN (SELECT id FROM gone_fields)
       AND (f.relation IN (SELECT model FROM gone_models)
            OR EXISTS (SELECT 1 FROM gone_fields g WHERE g.model = f.model AND g.name = split_part(f.related, '.', 1))
            OR (f.related LIKE '%.%' AND EXISTS (
                 SELECT 1 FROM ir_model_fields a JOIN gone_fields g
                     ON g.model = a.relation AND g.name = split_part(f.related, '.', 2)
                  WHERE a.model = f.model AND a.name = split_part(f.related, '.', 1)))
            OR EXISTS (SELECT 1 FROM unnest(string_to_array(f.depends, ',')) d JOIN gone_fields g
                        ON g.model = f.model AND g.name = split_part(trim(d), '.', 1))
            OR (f.ttype = 'one2many' AND EXISTS (SELECT 1 FROM gone_fields g
                  WHERE g.model = f.relation AND g.name = f.relation_field)));
    GET DIAGNOSTICS n = ROW_COUNT;
    EXIT WHEN n = 0;
  END LOOP;
END $$;

INSERT INTO oom_enterprise.fields
  SELECT f.model, f.name, f.ttype, f.relation,
         CASE jsonb_typeof(to_jsonb(f.field_description)) WHEN 'object'
              THEN to_jsonb(f.field_description) ->> 'en_US' ELSE f.field_description::text END, f.state,
         f.relation_table, f.column1, f.column2,
         -- a field the customer made, whole: own_fields.py makes it again where the record is now
         CASE WHEN f.state = 'manual' THEN to_jsonb(f) || jsonb_build_object('selection',
           (SELECT jsonb_agg(jsonb_build_array(s.value, s.name) ORDER BY s.sequence, s.id)
              FROM ir_model_fields_selection s WHERE s.field_id = f.id)) END
    FROM ir_model_fields f WHERE f.id IN (SELECT id FROM gone_fields);

-- 1. Values of a Community selection that only Enterprise knows. The value is kept; the
--    record gets none, or what Community starts with where it must have one.
CREATE TEMP TABLE gone_values ON COMMIT DROP AS
  SELECT s.id, f.model, f.name, s.value FROM ir_model_fields_selection s
    JOIN ir_model_fields f ON f.id = s.field_id
    JOIN owned o ON o.model = 'ir.model.fields.selection' AND o.res_id = s.id
   WHERE o.off AND NOT o.stays AND f.state = 'base' AND f.id NOT IN (SELECT id FROM gone_fields);
DO $$
DECLARE v record; t text; n bigint; nullable boolean; first text;
BEGIN
  FOR v IN SELECT * FROM gone_values WHERE model NOT LIKE 'ir.%' LOOP
    t := replace(v.model, '.', '_');
    CONTINUE WHEN NOT oom_enterprise.is_table(t) OR NOT oom_enterprise.has_column(t, v.name);
    EXECUTE format('INSERT INTO oom_enterprise.selections SELECT %L, %L, id, %I::text FROM %I WHERE %I::text = %L',
                   v.model, v.name, v.name, t, v.name, v.value);
    GET DIAGNOSTICS n = ROW_COUNT;
    CONTINUE WHEN n = 0;
    SELECT is_nullable = 'YES' INTO nullable FROM information_schema.columns
     WHERE table_schema = 'public' AND table_name = t AND column_name = v.name;
    SELECT s.value INTO first FROM ir_model_fields_selection s JOIN ir_model_fields f ON f.id = s.field_id
     WHERE f.model = v.model AND f.name = v.name AND s.id NOT IN (SELECT id FROM gone_values)
     ORDER BY s.sequence, s.id LIMIT 1;
    EXECUTE format('UPDATE %I SET %I = %L WHERE %I::text = %L', t, v.name,
                   CASE WHEN v.model = 'account.journal' AND v.name = 'bank_statements_source' THEN 'undefined'
                        WHEN nullable THEN NULL ELSE first END, v.name, v.value);
    INSERT INTO oom_enterprise.notes VALUES ('selection:' || v.model || '.' || v.name || '=' || v.value, n);
  END LOOP;
END $$;

-- 2. Views: Enterprise's own, the ones built on them, the ones of its models and of its kinds.
CREATE TEMP TABLE gone_kinds ON COMMIT DROP AS
  SELECT value FROM gone_values WHERE model = 'ir.ui.view' AND name = 'type';
CREATE TEMP TABLE gone_views ON COMMIT DROP AS
  WITH RECURSIVE v AS (
    SELECT u.id, 0 AS depth FROM ir_ui_view u LEFT JOIN owned o ON o.model = 'ir.ui.view' AND o.res_id = u.id
     WHERE (o.off AND NOT o.stays) OR u.model IN (SELECT model FROM gone_models)
        OR u.type IN (SELECT value FROM gone_kinds)
        OR split_part(u.key, '.', 1) IN (SELECT name FROM oom_enterprise.off)
        OR u.id IN (SELECT id FROM gone_reports)
    UNION SELECT c.id, v.depth + 1 FROM ir_ui_view c JOIN v ON c.inherit_id = v.id WHERE v.depth < 50)
  SELECT id, max(depth) AS depth FROM v GROUP BY id;
INSERT INTO oom_enterprise.views
  SELECT v.id, v.name, v.model, v.arch_db::text, 'on Enterprise' FROM ir_ui_view v JOIN gone_views g USING (id)
    LEFT JOIN owned o ON o.model = 'ir.ui.view' AND o.res_id = v.id
   WHERE NOT coalesce(o.off, false) AND NOT coalesce(o.stays, false) OR v.arch_updated;
-- The views of a module that somebody changed by hand: the update of the modules writes the
-- module's own text back, on this version or on the way to the next. settle.py compares.
CREATE TABLE oom_enterprise.edited AS
  SELECT v.id, v.name, v.model, v.arch_db AS arch,
         (SELECT latest_version FROM ir_module_module WHERE name = 'base') AS base
    FROM ir_ui_view v
   WHERE (v.arch_updated OR coalesce(v.write_uid, 1) <> 1) AND v.id NOT IN (SELECT id FROM gone_views)
     AND EXISTS (SELECT 1 FROM ir_model_data d JOIN ir_module_module m ON m.name = d.module
                  WHERE d.model = 'ir.ui.view' AND d.res_id = v.id AND m.state IN ('installed', 'to upgrade')
                    AND m.name <> 'studio_customization' AND m.name NOT IN (SELECT name FROM oom_enterprise.off));
-- Of the other records that update writes again only the number a person changed is known.
DO $$
DECLARE t record;
BEGIN
  FOR t IN SELECT * FROM (VALUES ('ir_ui_menu', 'ir.ui.menu'), ('ir_act_window', 'ir.actions.act_window'),
                                 ('ir_act_report_xml', 'ir.actions.report'), ('ir_act_server', 'ir.actions.server'),
                                 ('ir_model_access', 'ir.model.access')) x(name, model) LOOP
    CONTINUE WHEN NOT oom_enterprise.has_column(t.name, 'write_uid');
    EXECUTE format('INSERT INTO oom_enterprise.notes SELECT %L, count(*) FROM %I r WHERE r.write_uid <> 1 '
                   'AND EXISTS (SELECT 1 FROM ir_model_data d WHERE d.model = %L AND d.res_id = r.id '
                   'AND NOT coalesce(d.noupdate, false) AND d.module IN (SELECT name FROM stays))',
                   'edited:' || t.model, t.name, t.model);
  END LOOP;
END $$;
DO $$
DECLARE d int;
BEGIN
  FOR d IN SELECT DISTINCT depth FROM gone_views ORDER BY depth DESC LOOP
    DELETE FROM ir_ui_view WHERE id IN (SELECT id FROM gone_views WHERE depth = d);
  END LOOP;
END $$;
DELETE FROM ir_act_window_view WHERE view_mode IN (SELECT value FROM gone_kinds);
UPDATE ir_act_window a SET view_mode = coalesce(
    (SELECT string_agg(trim(p), ',' ORDER BY i) FROM unnest(string_to_array(a.view_mode, ',')) WITH ORDINALITY x(p, i)
      WHERE trim(p) NOT IN (SELECT value FROM gone_kinds)), 'form')
 WHERE EXISTS (SELECT 1 FROM unnest(string_to_array(a.view_mode, ',')) p WHERE trim(p) IN (SELECT value FROM gone_kinds));

-- 3. Chatter, files and ratings on records that go: parked under another model name, so
--    deleting the model leaves them alone and a load script can bring them back.
DO $$
DECLARE t record;
BEGIN
  FOR t IN SELECT * FROM (VALUES ('mail_message', 'model'), ('mail_followers', 'res_model'),
                                 ('ir_attachment', 'res_model'), ('rating_rating', 'res_model')) x(name, col) LOOP
    IF oom_enterprise.is_table(t.name) THEN
      EXECUTE format('UPDATE %I SET %I = ''oom:'' || %I WHERE %I IN (SELECT model FROM gone_models)',
                     t.name, t.col, t.col, t.col);
    END IF;
  END LOOP;
  -- The field changes in that chatter, and those of a field that goes on any record: the name of
  -- the field goes with it. 16.0 calls the column `field` and deletes the row with the field.
  IF oom_enterprise.is_table('mail_tracking_value') THEN
    EXECUTE format('CREATE TABLE oom_enterprise.e_mail_tracking_value AS
      SELECT t.*, m.model AS record_model, m.res_id AS record_id, m.date AS message_date, f.name AS field_name,
             CASE jsonb_typeof(to_jsonb(f.field_description)) WHEN ''object''
                  THEN to_jsonb(f.field_description) ->> ''en_US'' ELSE f.field_description::text END AS field_label
        FROM mail_tracking_value t JOIN mail_message m ON m.id = t.mail_message_id
        LEFT JOIN ir_model_fields f ON f.id = t.%I
       WHERE m.model LIKE ''oom:%%'' OR f.id IN (SELECT id FROM gone_fields)',
      CASE WHEN oom_enterprise.has_column('mail_tracking_value', 'field_id') THEN 'field_id' ELSE 'field' END);
    INSERT INTO oom_enterprise.tables VALUES
      ('mail_tracking_value', 'e_mail_tracking_value', 'rows', 'mail.tracking.value');
  END IF;
  IF oom_enterprise.is_table('mail_activity') THEN
    CREATE TABLE oom_enterprise.e_mail_activity AS
      SELECT * FROM mail_activity WHERE res_model IN (SELECT model FROM gone_models);
    INSERT INTO oom_enterprise.tables VALUES ('mail_activity', 'e_mail_activity', 'rows', 'mail.activity');
    DELETE FROM mail_activity WHERE res_model IN (SELECT model FROM gone_models);
  END IF;
  -- What a load script needs of Community's tables, and goes with the models and groups: the
  -- address of a team, the text and the files of its mails, who had which of Enterprise's rights.
  -- An automation or a server action somebody made on such a model: its text goes to the export.
  FOR t IN SELECT * FROM (VALUES
      ('base_automation', 'rows', 'base.automation', 'model_id IN (SELECT id FROM gone_models)
         AND id NOT IN (SELECT res_id FROM owned WHERE model = ''base.automation'' AND (off OR stays))'),
      ('ir_act_server', 'rows', 'ir.actions.server', 'model_id IN (SELECT id FROM gone_models)
         AND id NOT IN (SELECT res_id FROM owned WHERE model IN (''ir.actions.server'', ''ir.cron'') AND (off OR stays))'),
      ('mail_alias', 'rows', 'mail.alias', 'alias_model_id IN (SELECT id FROM gone_models) OR alias_parent_model_id IN (SELECT id FROM gone_models)'),
      ('mail_template', 'rows', 'mail.template', 'model_id IN (SELECT id FROM gone_models)'),
      ('sms_template', 'rows', 'sms.template', 'model_id IN (SELECT id FROM gone_models)'),
      ('email_template_attachment_rel', 'pairs', 'mail.template',
       'email_template_id IN (SELECT id FROM mail_template WHERE model_id IN (SELECT id FROM gone_models))')) x(name, kind, model, col) LOOP
    -- 16.0 has an automation's model and text on its server action.
    CONTINUE WHEN t.name = 'base_automation' AND NOT oom_enterprise.has_column(t.name, 'model_id');
    IF oom_enterprise.is_table(t.name) THEN
      EXECUTE format('CREATE TABLE oom_enterprise.%I AS SELECT * FROM %I WHERE %s',
                     oom_enterprise.kept_name(t.name), t.name, t.col);
      INSERT INTO oom_enterprise.tables VALUES (t.name, oom_enterprise.kept_name(t.name), t.kind, t.model);
    END IF;
  END LOOP;
  CREATE TABLE oom_enterprise.e_res_groups_users_rel AS
    SELECT r.uid, r.gid, d.module || '.' || d.name AS group_name FROM res_groups_users_rel r
      JOIN ir_model_data d ON d.model = 'res.groups' AND d.res_id = r.gid
     WHERE d.module IN (SELECT name FROM oom_enterprise.off);
  INSERT INTO oom_enterprise.tables VALUES ('res_groups_users_rel', 'e_res_groups_users_rel', 'pairs', 'res.groups');
  -- Since 19.0 only the groups somebody was given are here. A right of Community's that came with
  -- one of Enterprise's (Inventory with Quality) is theirs by itself from now on.
  IF oom_enterprise.is_table('res_groups_implied_rel') THEN
    INSERT INTO res_groups_users_rel (uid, gid)
      WITH RECURSIVE theirs AS (
        SELECT res_id AS id FROM ir_model_data WHERE model = 'res.groups' GROUP BY res_id
        HAVING bool_and(module IN (SELECT name FROM oom_enterprise.off))
      ), had(uid, gid) AS (
        SELECT uid, gid FROM res_groups_users_rel
        UNION SELECT h.uid, i.hid FROM had h JOIN res_groups_implied_rel i ON i.gid = h.gid
      ), has(uid, gid) AS (
        SELECT uid, gid FROM res_groups_users_rel WHERE gid NOT IN (SELECT id FROM theirs)
        UNION SELECT h.uid, i.hid FROM has h JOIN res_groups_implied_rel i ON i.gid = h.gid
         WHERE i.hid NOT IN (SELECT id FROM theirs)
      )
      SELECT uid, gid FROM had WHERE gid NOT IN (SELECT id FROM theirs) EXCEPT SELECT uid, gid FROM has;
  END IF;
  -- Up to 17.0 a value per company is a row here, not a column of its table.
  IF oom_enterprise.is_table('ir_property') THEN
    CREATE TABLE oom_enterprise.e_ir_property AS
      SELECT p.*, g.model AS field_model, g.name AS field_name FROM ir_property p JOIN gone_fields g ON g.id = p.fields_id;
    INSERT INTO oom_enterprise.tables VALUES ('ir_property', 'e_ir_property', 'rows', 'ir.property');
    DELETE FROM ir_property WHERE fields_id IN (SELECT id FROM gone_fields);
  END IF;
END $$;

-- 4. The tables: SQL views dropped, Enterprise's columns copied and dropped, its tables moved.
DO $$
DECLARE t text; r record; cols text; filled text; called text;
BEGIN
  FOR r IN SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relkind IN ('v', 'm')
              AND c.relname IN (SELECT replace(model, '.', '_') FROM gone_models) LOOP
    EXECUTE format('DROP VIEW IF EXISTS %I CASCADE', r.relname);
  END LOOP;
  -- Constraints and indexes only Enterprise declared, on tables that stay.
  -- Read first, then altered: a foreign key to ir_model cannot go while a query reads it.
  CREATE TEMP TABLE gone_constraints ON COMMIT DROP AS
           SELECT DISTINCT c.name, replace(m.model, '.', '_') AS tab
             FROM ir_model_constraint c JOIN ir_module_module mm ON mm.id = c.module JOIN ir_model m ON m.id = c.model
            WHERE mm.name IN (SELECT name FROM oom_enterprise.off)
              AND NOT EXISTS (SELECT 1 FROM ir_model_constraint c2 JOIN ir_module_module m2 ON m2.id = c2.module
                               WHERE c2.name = c.name AND m2.name IN (SELECT name FROM stays));
  FOR r IN SELECT name, tab FROM gone_constraints LOOP
    IF oom_enterprise.is_table(r.tab) THEN
      EXECUTE format('ALTER TABLE %I DROP CONSTRAINT IF EXISTS %I', r.tab, r.name);
    END IF;
  END LOOP;
  FOR r IN SELECT model, array_agg(name ORDER BY name) AS names FROM gone_fields g
            WHERE model NOT IN (SELECT model FROM gone_models) AND store AND ttype NOT IN ('one2many', 'many2many')
            GROUP BY model LOOP
    t := replace(r.model, '.', '_');
    CONTINUE WHEN NOT oom_enterprise.is_table(t);
    SELECT string_agg(quote_ident(column_name), ', '), string_agg(quote_ident(column_name) || ' IS NOT NULL', ' OR ')
      INTO cols, filled FROM information_schema.columns
     WHERE table_schema = 'public' AND table_name = t AND column_name = ANY (r.names);
    CONTINUE WHEN cols IS NULL;
    -- Rows of this table may be set aside already (section 3).
    called := t || CASE WHEN EXISTS (SELECT 1 FROM oom_enterprise.tables WHERE name = t) THEN '_columns' ELSE '' END;
    EXECUTE format('CREATE TABLE oom_enterprise.%I AS SELECT id, %s FROM %I WHERE %s',
                   oom_enterprise.kept_name(called), cols, t, filled);
    INSERT INTO oom_enterprise.tables VALUES (called, oom_enterprise.kept_name(called), 'columns', r.model);
    EXECUTE format('ALTER TABLE %I %s', t, (SELECT string_agg(format('DROP COLUMN %I CASCADE', column_name), ', ')
      FROM information_schema.columns
     WHERE table_schema = 'public' AND table_name = t AND column_name = ANY (r.names)));
  END LOOP;
  -- What a wizard remembers for an hour is nobody's data.
  FOR r IN SELECT replace(model, '.', '_') AS name FROM gone_models WHERE transient LOOP
    IF oom_enterprise.is_table(r.name) THEN EXECUTE format('DROP TABLE %I CASCADE', r.name); END IF;
  END LOOP;
  FOR r IN SELECT replace(model, '.', '_') AS name, 'table' AS kind, model FROM gone_models
           UNION
           SELECT DISTINCT g.relation_table, 'pairs', min(g.model) OVER (PARTITION BY g.relation_table)
             FROM gone_fields g WHERE g.ttype = 'many2many' AND g.relation_table IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM ir_model_fields f WHERE f.relation_table = g.relation_table
                               AND f.id NOT IN (SELECT id FROM gone_fields)) LOOP
    CONTINUE WHEN NOT oom_enterprise.is_table(r.name);
    INSERT INTO oom_enterprise.tables VALUES (r.name, oom_enterprise.kept_name(r.name), r.kind, r.model)
      ON CONFLICT DO NOTHING;
    CONTINUE WHEN NOT FOUND;
    EXECUTE format('ALTER TABLE public.%I SET SCHEMA oom_enterprise', r.name);
    EXECUTE format('ALTER TABLE oom_enterprise.%I RENAME TO %I', r.name, oom_enterprise.kept_name(r.name));
  END LOOP;
  -- No foreign key may cross the border: it would block or cascade a delete on either side.
  FOR r IN SELECT c.conname, c.conrelid::regclass AS tab FROM pg_constraint c
             JOIN pg_class a ON a.oid = c.conrelid JOIN pg_class b ON b.oid = c.confrelid
            WHERE c.contype = 'f' AND 'oom_enterprise'::regnamespace IN (a.relnamespace, b.relnamespace) LOOP
    EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I', r.tab, r.conname);
  END LOOP;
END $$;

-- The keys to somebody's bank are carried nowhere: not in the new database, not in the export.
-- Of a connection only what a person needs to make it again stays, by the columns named here, so
-- one this list does not know goes too. Where the chatter quotes a key, the key is taken out.
CREATE FUNCTION oom_enterprise.of_a_connection(c text) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT c IN ('id', 'name', 'state', 'active', 'company_id', 'currency_id', 'account_online_link_id',
               'account_number', 'balance', 'provider_type', 'last_sync', 'last_refresh', 'auto_sync',
               'expiring_synchronization_date', 'create_date', 'create_uid', 'write_date', 'write_uid') $$;
DO $$
DECLARE r record; k text;
BEGIN
  CREATE TEMP TABLE bank_keys (value text) ON COMMIT DROP;
  FOR r IN SELECT x.kept, c.column_name AS col, c.data_type AS kind FROM oom_enterprise.tables x
             JOIN information_schema.columns c ON c.table_schema = 'oom_enterprise' AND c.table_name = x.kept
            WHERE x.name IN ('account_online_link', 'account_online_account')
              AND NOT oom_enterprise.of_a_connection(c.column_name) LOOP
    IF r.kind IN ('text', 'character varying') THEN
      EXECUTE format('INSERT INTO bank_keys SELECT DISTINCT %I FROM oom_enterprise.%I WHERE length(%I) >= 8', r.col, r.kept, r.col);
    END IF;
    EXECUTE format('ALTER TABLE oom_enterprise.%I DROP COLUMN %I CASCADE', r.kept, r.col);
  END LOOP;
  IF EXISTS (SELECT 1 FROM oom_enterprise.tables WHERE name = 'mail_tracking_value') THEN
    WITH gone AS (DELETE FROM oom_enterprise.e_mail_tracking_value
        WHERE record_model IN ('oom:account.online.link', 'oom:account.online.account')
          AND NOT oom_enterprise.of_a_connection(coalesce(field_name, '')) RETURNING id)
    DELETE FROM mail_tracking_value v USING gone WHERE v.id = gone.id;
  END IF;
  IF oom_enterprise.is_table('mail_message') THEN
    FOR k IN SELECT value FROM bank_keys LOOP
      UPDATE mail_message SET body = replace(body, k, '***'), subject = replace(subject, k, '***')
       WHERE (model LIKE 'oom:account.online.%' OR model = 'account.journal')
         AND (position(k IN coalesce(body, '')) > 0 OR position(k IN coalesce(subject, '')) > 0);
    END LOOP;
  END IF;
END $$;

-- Which module each came from, for the report.
UPDATE oom_enterprise.tables t SET module = (
  SELECT d.module FROM ir_model_data d WHERE d.module IN (SELECT name FROM oom_enterprise.off)
     AND (d.model = 'ir.model' AND d.res_id = (SELECT id FROM gone_models WHERE model = t.model)
          OR t.kind = 'columns' AND d.model = 'ir.model.fields'
             AND d.res_id IN (SELECT id FROM gone_fields WHERE model = t.model))
   ORDER BY d.id LIMIT 1);

-- 5. Odoo's own books about them. A row of someone else's that points to a model or field that
--    goes is not deleted with it: the pointer is emptied, except on what is only about that model.
DELETE FROM ir_model_constraint WHERE module IN (SELECT id FROM ir_module_module WHERE name IN (SELECT name FROM oom_enterprise.off));
DELETE FROM ir_model_relation WHERE module IN (SELECT id FROM ir_module_module WHERE name IN (SELECT name FROM oom_enterprise.off));
DO $$
DECLARE r record; n bigint; about text[] := ARRAY['mail_template', 'mail_alias', 'mail_activity', 'mail_activity_type',
  'sms_template', 'base_automation', 'mail_compose_message', 'mail_activity_plan', 'mail_activity_schedule'];
BEGIN
  DELETE FROM ir_filters WHERE model_id::text IN (SELECT model FROM gone_models);
  DELETE FROM ir_cron WHERE ir_actions_server_id IN
    (SELECT id FROM ir_act_server WHERE model_id IN (SELECT id FROM gone_models));
  FOR r IN SELECT a.relname AS tab, att.attname AS col, NOT att.attnotnull AS nullable,
                  b.relname AS target, c.confdeltype AS how
             FROM pg_constraint c JOIN pg_class a ON a.oid = c.conrelid JOIN pg_class b ON b.oid = c.confrelid
             JOIN pg_attribute att ON att.attrelid = c.conrelid AND att.attnum = c.conkey[1]
            WHERE c.contype = 'f' AND b.relnamespace = 'public'::regnamespace
              AND b.relname IN ('ir_model', 'ir_model_fields') LOOP
    CONTINUE WHEN r.how = 'c' AND (r.tab LIKE 'ir\_%' OR r.tab = ANY (about)) OR r.how = 'n';
    IF r.nullable THEN
      EXECUTE format('UPDATE %I SET %I = NULL WHERE %I IN (SELECT id FROM %s)', r.tab, r.col, r.col,
                     CASE r.target WHEN 'ir_model' THEN 'gone_models' ELSE 'gone_fields' END);
    ELSE
      EXECUTE format('DELETE FROM %I WHERE %I IN (SELECT id FROM %s)', r.tab, r.col,
                     CASE r.target WHEN 'ir_model' THEN 'gone_models' ELSE 'gone_fields' END);
      GET DIAGNOSTICS n = ROW_COUNT;
      IF n > 0 THEN INSERT INTO oom_enterprise.notes VALUES ('rows:' || r.tab, n); END IF;
    END IF;
  END LOOP;
END $$;
INSERT INTO oom_enterprise.notes SELECT 'server_actions', count(*) FROM ir_act_server WHERE model_id IN (SELECT id FROM gone_models)
  AND id NOT IN (SELECT res_id FROM owned WHERE model IN ('ir.actions.server', 'ir.cron') AND (off OR stays));
DELETE FROM ir_model_fields WHERE id IN (SELECT id FROM gone_fields);
DELETE FROM ir_model WHERE id IN (SELECT id FROM gone_models);
DELETE FROM ir_model_fields_selection WHERE id IN (SELECT id FROM gone_values);
DELETE FROM ir_act_window WHERE res_model IN (SELECT model FROM gone_models);
DELETE FROM ir_model_data d USING gone_models g WHERE d.model = 'ir.model' AND d.res_id = g.id;
DELETE FROM ir_model_data d USING gone_fields g WHERE d.model = 'ir.model.fields' AND d.res_id = g.id;
DELETE FROM ir_model_data d USING gone_values g WHERE d.model = 'ir.model.fields.selection' AND d.res_id = g.id;
DELETE FROM ir_model_data d USING gone_views g WHERE d.model = 'ir.ui.view' AND d.res_id = g.id;
DELETE FROM ir_model_data d WHERE d.module IN (SELECT name FROM oom_enterprise.off)
  AND d.model IN ('ir.model.constraint', 'ir.model.relation', 'ir.model.inherit');
DELETE FROM ir_model_data WHERE model IN (SELECT model FROM gone_models);
DELETE FROM ir_config_parameter WHERE key LIKE 'database.%' AND key NOT IN
  ('database.uuid', 'database.secret', 'database.create_date', 'database.is_neutralized');

-- 6. The modules. An app that leaned on one and gets new code would still ask for it: Odoo
--    follows these rows before it reads the new manifest. Studio's own "module" only holds the customer's changes: they stay, it goes.
UPDATE ir_module_module SET state = 'uninstalled', latest_version = NULL, auto_install = false
 WHERE name IN (SELECT name FROM oom_enterprise.off) OR name = 'studio_customization';
DELETE FROM ir_module_module_dependency WHERE name IN (SELECT name FROM oom_enterprise.off);
-- One that was never installed waits for two apps to be there, and a later version may merge one.
UPDATE ir_module_module SET auto_install = false WHERE auto_install AND license LIKE 'OEEL%';
