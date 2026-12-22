-- Units of measure keep their size (docs/spikes/hop_18_19.md).
--
-- 18.0: a box of 10 has factor 0.1 (how many boxes are one unit). 19.0: it has 10
-- (how many units are in it), relative to another unit. OpenUpgrade copies the
-- factor of a "bigger" unit as it is, so the box of 10 holds 0.1 unit, and it leaves
-- a unit with any xml id, an imported one too, without a reference unit.
--
-- Every unit is compared with its size in 18.0, against the reference unit of its
-- old category. One that differs by more than a thousandth (Odoo rounds some of its
-- own that much) is set again, relative to that reference unit.
DO $oom$
DECLARE
  problem text;
  fixed int := 0;
  n int;
BEGIN
  IF to_regclass('uom_uom') IS NULL OR NOT EXISTS (
       SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'uom_uom'
          AND column_name = 'openupgrade_legacy_19_0_factor') THEN
    RETURN;
  END IF;

  CREATE TEMP TABLE oom_uom ON COMMIT DROP AS
  SELECT u.id, r.id AS ref_id,
         (r.openupgrade_legacy_19_0_factor / u.openupgrade_legacy_19_0_factor)::numeric AS size
    FROM uom_uom u
    JOIN uom_uom r ON r.openupgrade_legacy_19_0_category_id = u.openupgrade_legacy_19_0_category_id
                  AND r.openupgrade_legacy_19_0_uom_type = 'reference'
   WHERE u.id <> r.id AND u.openupgrade_legacy_19_0_factor > 0;

  -- A unit that others are relative to moves them along: look again after each round.
  FOR i IN 1..10 LOOP
    CREATE TEMP TABLE oom_wrong ON COMMIT DROP AS
    SELECT w.id, w.ref_id, w.size
      FROM oom_uom w JOIN uom_uom u ON u.id = w.id JOIN uom_uom r ON r.id = w.ref_id
     WHERE u.factor IS NULL OR abs(u.factor / r.factor / w.size - 1) > 0.001;
    GET DIAGNOSTICS n = ROW_COUNT;
    IF n = 0 THEN
      DROP TABLE oom_wrong;
      EXIT;
    END IF;

    SELECT string_agg(w.id::text, ', ' ORDER BY w.id) INTO problem
      FROM oom_wrong w JOIN uom_uom r ON r.id = w.ref_id
     WHERE i = 10 OR '/' || r.parent_path LIKE '%/' || w.id || '/%';
    IF problem IS NOT NULL THEN
      RAISE EXCEPTION 'uom_factor_19: these units of measure would change size, ids: %', problem;
    END IF;

    UPDATE uom_uom u SET relative_uom_id = w.ref_id, relative_factor = w.size
      FROM oom_wrong w WHERE w.id = u.id;
    WITH RECURSIVE tree AS (
      SELECT id, relative_factor::numeric AS factor, id || '/' AS path
        FROM uom_uom WHERE relative_uom_id IS NULL
      UNION ALL
      SELECT u.id, u.relative_factor::numeric * t.factor, t.path || u.id || '/'
        FROM uom_uom u JOIN tree t ON t.id = u.relative_uom_id
    )
    UPDATE uom_uom u SET factor = t.factor, parent_path = t.path FROM tree t
     WHERE t.id = u.id
       AND (u.id IN (SELECT id FROM oom_wrong) OR u.parent_path IS DISTINCT FROM t.path
            OR abs(u.factor / t.factor - 1) > 0.000001);
    fixed := fixed + n;
    DROP TABLE oom_wrong;
  END LOOP;
  RAISE NOTICE 'uom_factor_19: % units of measure set to their size in 18.0', fixed;
END $oom$;
