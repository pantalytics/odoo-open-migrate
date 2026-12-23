-- Values per company (ir.property) that OpenUpgrade did not carry over.
--
-- 18.0 keeps a value per company in a jsonb column on the record, {company: value},
-- and the default in ir.default. OpenUpgrade moves ir.property field by field, and
-- 1. leaves out fields nobody wrote a script for: the subcontracting location of a
--    vendor (mrp_subcontracting), l10n_vn, and any app that comes without one;
-- 2. leaves out a record's value without a company. Up to 17.0 that one counted for
--    every company that had none of its own.
-- ir_property is still there after the hop. Only what is missing is filled in: a
-- value that did arrive, or that another step set, stays as it is.
DO $oom$
DECLARE
  f record;
  val text;
  ok text;
  n bigint;
  filled bigint := 0;
  defaults bigint := 0;
BEGIN
  IF to_regclass('ir_property') IS NULL OR to_regclass('ir_default') IS NULL THEN
    RETURN;
  END IF;

  FOR f IN
    SELECT o.id AS old_id, w.id AS new_id, w.name, w.ttype, w.model,
           replace(w.model, '.', '_') AS tab, replace(w.relation, '.', '_') AS rel
      FROM ir_model_fields o
      -- The pricelist of a partner is the one field that got another name.
      JOIN ir_model_fields w ON w.model = o.model
       AND w.name = CASE WHEN o.model = 'res.partner' AND o.name = 'property_product_pricelist'
                         THEN 'specific_property_product_pricelist' ELSE o.name END
      JOIN information_schema.columns c ON c.table_schema = 'public'
       AND c.table_name = replace(w.model, '.', '_') AND c.column_name = w.name
       AND c.data_type = 'jsonb'
     WHERE w.company_dependent AND EXISTS (SELECT 1 FROM ir_property p WHERE p.fields_id = o.id)
     ORDER BY w.model, w.name
  LOOP
    ok := 'true';
    IF f.ttype = 'many2one' THEN
      CONTINUE WHEN to_regclass(quote_ident(f.rel)) IS NULL;
      val := $$split_part(p.value_reference, ',', 2)::integer$$;
      -- A value that points at a deleted record counted as empty.
      ok := format('(coalesce(p.value_reference, '''') = '''' OR EXISTS (SELECT 1 FROM %I x
                     WHERE x.id = split_part(p.value_reference, '','', 2)::integer))', f.rel);
      val := format('CASE WHEN coalesce(p.value_reference, '''') <> '''' THEN %s END', val);
    ELSE
      val := CASE f.ttype
        WHEN 'float' THEN 'p.value_float' WHEN 'integer' THEN 'p.value_integer'
        WHEN 'boolean' THEN 'coalesce(p.value_integer, 0) <> 0'
        WHEN 'date' THEN 'p.value_datetime::date' WHEN 'datetime' THEN 'p.value_datetime'
        WHEN 'char' THEN 'p.value_text' WHEN 'text' THEN 'p.value_text'
        WHEN 'selection' THEN 'p.value_text' WHEN 'html' THEN 'p.value_text' END;
      CONTINUE WHEN val IS NULL;  -- binary: 17.0 kept it as an attachment
    END IF;

    -- A company's own value goes before the one without a company, as 17.0 read them.
    EXECUTE format($q$
      WITH missing AS (
        SELECT DISTINCT ON (t.id, c.id) t.id, c.id AS company_id, to_jsonb(%1$s) AS v
          FROM ir_property p
          JOIN %2$I t ON p.res_id = %3$L || ',' || t.id
          JOIN res_company c ON c.id = p.company_id OR p.company_id IS NULL
         WHERE p.fields_id = %4$s AND %5$s
           AND NOT coalesce(t.%6$I ? c.id::text, false)
         ORDER BY t.id, c.id, p.company_id NULLS LAST, p.id DESC
      ), per AS (
        SELECT id, jsonb_object_agg(company_id::text, coalesce(v, 'null'::jsonb)) AS vals
          FROM missing GROUP BY 1
      )
      UPDATE %2$I t SET %6$I = coalesce(t.%6$I, '{}'::jsonb) || per.vals
        FROM per WHERE per.id = t.id
      $q$, val, f.tab, f.model, f.old_id, ok, f.name);
    GET DIAGNOSTICS n = ROW_COUNT;
    filled := filled + n;
    IF n > 0 THEN
      RAISE NOTICE 'company_values_18: % on % records', f.model || '.' || f.name, n;
    END IF;

    -- The default. OpenUpgrade drops the one of the pricelist on purpose: 18.0 computes it.
    CONTINUE WHEN f.old_id <> f.new_id;
    EXECUTE format($q$
      INSERT INTO ir_default (field_id, company_id, json_value, create_uid, write_uid,
                              create_date, write_date)
      SELECT DISTINCT ON (p.company_id) %1$s, p.company_id, to_jsonb(%2$s)::text, 1, 1,
             now() AT TIME ZONE 'UTC', now() AT TIME ZONE 'UTC'
        FROM ir_property p
       WHERE p.fields_id = %1$s AND p.res_id IS NULL AND %3$s AND (%2$s) IS NOT NULL
         AND NOT EXISTS (SELECT 1 FROM ir_default d
                          WHERE d.field_id = %1$s AND d.user_id IS NULL AND d.condition IS NULL
                            AND d.company_id IS NOT DISTINCT FROM p.company_id)
       ORDER BY p.company_id, p.id DESC
      $q$, f.new_id, val, ok);
    GET DIAGNOSTICS n = ROW_COUNT;
    defaults := defaults + n;
  END LOOP;

  IF filled + defaults > 0 THEN
    RAISE NOTICE 'company_values_18: % records and % defaults filled', filled, defaults;
  END IF;
END $oom$;
