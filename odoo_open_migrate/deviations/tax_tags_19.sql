-- One tax tag per box of the VAT return, as Odoo 19 has it (docs/spikes/tax_tags_19.md).
--
-- Up to 18.0 a box has two tags, "+1a" and "-1a", and a journal item counts as
-- balance x tax_negate (tag) x tax_tag_invert (item). In 19.0 it has one, "1a",
-- and counts as balance x the sign of the report's formula. OpenUpgrade keeps
-- both old columns, so what an item counted for can still be read here.
--
-- 1. Items and taxes move from the two old tags to the one new tag.
-- 2. The Netherlands only: where 19.0 gives an item the other sign, its tag moves to
--    the opposite tax line of the same entry and tax, as Odoo 19 itself has it for
--    "21% R" (reverse charge). Elsewhere a changed sign can be a box that 19.0
--    redefined (Germany's 66), and a swap would be wrong.
-- 3. Every box is compared per company and month, posted entries only. One that
--    differs stops the hop: nothing here is kept.
-- 4. A tax that 19.0 counts the other way and that cannot be swapped is named in a
--    warning, which the report shows.
DO $oom$
DECLARE
  problem text;
  moved bigint;
  boxes bigint;
BEGIN
  IF to_regclass('account_report_expression') IS NULL
     OR to_regclass('account_account_tag_account_move_line_rel') IS NULL THEN
    RETURN;  -- no accounting in this database
  END IF;

  CREATE TEMP TABLE oom_box ON COMMIT DROP AS
  SELECT p.country_id, ltrim(e.formula, '-') AS box,
         min(CASE WHEN e.formula LIKE '-%' THEN -1 ELSE 1 END) AS sign,
         max(CASE WHEN e.formula LIKE '-%' THEN -1 ELSE 1 END) AS sign_max
    FROM account_report_expression e
    JOIN account_report_line l ON l.id = e.report_line_id
    JOIN account_report p ON p.id = l.report_id
   WHERE e.engine = 'tax_tags' AND coalesce(ltrim(e.formula, '-'), '') <> ''
   GROUP BY 1, 2;

  -- The old tags of a box that 19.0 still has. A box that is gone keeps its old tags.
  CREATE TEMP TABLE oom_tag ON COMMIT DROP AS
  SELECT t.id AS old_id, b.country_id, b.box, b.sign, b.sign_max, NULL::int AS new_id,
         CASE WHEN coalesce(t.tax_negate, t.name->>'en_US' LIKE '-%') THEN -1 ELSE 1 END AS negate
    FROM account_account_tag t
    JOIN oom_box b ON b.country_id IS NOT DISTINCT FROM t.country_id
                  AND b.box = substr(t.name->>'en_US', 2)
   WHERE t.applicability = 'taxes' AND t.name->>'en_US' ~ '^[+-]';

  IF NOT EXISTS (SELECT 1 FROM account_account_tag_account_move_line_rel r
                   JOIN oom_tag o ON o.old_id = r.account_account_tag_id)
     AND NOT EXISTS (SELECT 1 FROM account_account_tag_account_tax_repartition_line_rel r
                       JOIN oom_tag o ON o.old_id = r.account_account_tag_id) THEN
    RETURN;  -- nothing on an old tag: no VAT here, or already moved
  END IF;

  -- A report 19.0 did not rewrite (the customer's own) has no new tag yet.
  INSERT INTO account_account_tag (name, applicability, country_id, active, color,
                                   create_date, write_date)
  SELECT DISTINCT ON (o.country_id, o.box)
         (SELECT jsonb_object_agg(n.key, regexp_replace(n.value, '^[+-]', ''))
            FROM jsonb_each_text(t.name) n),
         'taxes', o.country_id, true, 0, now() AT TIME ZONE 'UTC', now() AT TIME ZONE 'UTC'
    FROM oom_tag o JOIN account_account_tag t ON t.id = o.old_id
   WHERE NOT EXISTS (
           SELECT 1 FROM account_account_tag u
            WHERE u.applicability = 'taxes' AND u.name->>'en_US' = o.box
              AND u.country_id IS NOT DISTINCT FROM o.country_id)
   ORDER BY o.country_id, o.box, o.old_id;

  UPDATE oom_tag o SET new_id = u.id
    FROM account_account_tag u
   WHERE u.applicability = 'taxes' AND u.name->>'en_US' = o.box
     AND u.country_id IS NOT DISTINCT FROM o.country_id;

  -- What every item counted for, before anything moves.
  CREATE TEMP TABLE oom_item ON COMMIT DROP AS
  SELECT r.account_move_line_id AS line_id, r.account_move_line_id AS to_line,
         o.new_id, o.country_id, o.box, o.sign, l.move_id, l.tax_line_id, l.company_id,
         date_trunc('month', l.date)::date AS month, l.parent_state = 'posted' AS posted,
         coalesce(l.balance, 0) AS balance,
         o.negate * CASE WHEN l.tax_tag_invert THEN -1 ELSE 1 END AS counted
    FROM account_account_tag_account_move_line_rel r
    JOIN oom_tag o ON o.old_id = r.account_account_tag_id
    JOIN account_move_line l ON l.id = r.account_move_line_id;

  WITH wrong AS (
    SELECT DISTINCT move_id, tax_line_id FROM oom_item
     WHERE counted <> sign AND balance <> 0 AND tax_line_id IS NOT NULL
  ), lines AS (
    SELECT l.id, l.move_id, l.tax_line_id, l.balance,
           row_number() OVER (PARTITION BY l.move_id, l.tax_line_id, l.balance ORDER BY l.id) AS n
      FROM account_move_line l JOIN wrong w USING (move_id, tax_line_id)
     WHERE l.balance <> 0
  )
  UPDATE oom_item i SET to_line = b.id
    FROM lines a JOIN lines b ON b.move_id = a.move_id AND b.tax_line_id = a.tax_line_id
                             AND b.balance = -a.balance AND b.n = a.n
   WHERE a.id = i.line_id AND i.counted <> i.sign
     AND i.country_id IN (SELECT id FROM res_country WHERE code = 'NL');

  DELETE FROM account_account_tag_account_move_line_rel r USING oom_tag o
   WHERE r.account_account_tag_id = o.old_id;
  INSERT INTO account_account_tag_account_move_line_rel (account_move_line_id,
                                                         account_account_tag_id)
  SELECT DISTINCT to_line, new_id FROM oom_item ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS moved = ROW_COUNT;

  -- Every box, company and month: what it counted, against what 19.0 reads now.
  WITH before AS (
    SELECT country_id, box, company_id, month, sum(balance * counted) AS v, count(*) AS n
      FROM oom_item WHERE posted GROUP BY 1, 2, 3, 4
  ), tags AS (
    SELECT DISTINCT new_id, country_id, box, sign, sign_max FROM oom_tag
  ), after AS (
    SELECT t.country_id, t.box, l.company_id, date_trunc('month', l.date)::date AS month,
           sum(coalesce(l.balance, 0) * t.sign) AS v, bool_or(t.sign <> t.sign_max) AS both_signs
      FROM tags t
      JOIN account_account_tag_account_move_line_rel r ON r.account_account_tag_id = t.new_id
      JOIN account_move_line l ON l.id = r.account_move_line_id
     WHERE l.parent_state = 'posted' GROUP BY 1, 2, 3, 4
  ), bad AS (
    SELECT coalesce(c.code, 'no country') || ' ' || coalesce(b.box, a.box) || ', company '
           || coalesce(b.company_id, a.company_id) || ', '
           || to_char(coalesce(b.month, a.month), 'YYYY-MM') AS what
      FROM before b
      FULL JOIN after a ON a.country_id IS NOT DISTINCT FROM b.country_id AND a.box = b.box
                       AND a.company_id = b.company_id AND a.month = b.month
      LEFT JOIN res_country c ON c.id = coalesce(b.country_id, a.country_id)
     WHERE coalesce(a.v, 0) <> coalesce(b.v, 0) OR a.both_signs
  )
  SELECT count(*) || ' differ, first: ' || (SELECT string_agg(what, '; ')
           FROM (SELECT what FROM bad ORDER BY what LIMIT 5) f)
    INTO problem FROM bad HAVING count(*) > 0;
  IF problem IS NOT NULL THEN
    RAISE EXCEPTION 'tax_tags_19: the VAT return would change. Boxes per month: %', problem;
  END IF;

  -- The taxes themselves, so a new invoice lands in the same box as before.
  -- A repartition line counts + for a "+" tag, whatever the document; 19.0 counts
  -- it by the side of the entry the tax writes on.
  CREATE TEMP TABLE oom_rep ON COMMIT DROP AS
  WITH used AS (
    SELECT id AS tax_id, type_tax_use AS use FROM account_tax
     WHERE type_tax_use IN ('sale', 'purchase')
    UNION
    SELECT f.child_tax, p.type_tax_use FROM account_tax_filiation_rel f
      JOIN account_tax p ON p.id = f.parent_tax
      JOIN account_tax c ON c.id = f.child_tax AND c.type_tax_use = 'none'
     WHERE p.type_tax_use IN ('sale', 'purchase')
  ), side AS (
    SELECT tax_id, min(use) AS use FROM used GROUP BY 1 HAVING count(DISTINCT use) = 1
  )
  SELECT p.id AS rep_id, p.id AS to_rep, o.new_id, o.box, o.country_id, p.tax_id,
         p.document_type, p.repartition_type, p.factor_percent, s.use IS NOT NULL
           AND o.negate <> o.sign * CASE WHEN (s.use = 'sale') = (p.document_type = 'invoice')
                                         THEN -1 ELSE 1 END AS wrong
    FROM account_account_tag_account_tax_repartition_line_rel r
    JOIN oom_tag o ON o.old_id = r.account_account_tag_id
    JOIN account_tax_repartition_line p ON p.id = r.account_tax_repartition_line_id
    LEFT JOIN side s ON s.tax_id = p.tax_id;

  WITH lines AS (
    SELECT id, tax_id, document_type, factor_percent,
           row_number() OVER (PARTITION BY tax_id, document_type, factor_percent ORDER BY id) AS n
      FROM account_tax_repartition_line
     WHERE repartition_type = 'tax' AND factor_percent <> 0
       AND tax_id IN (SELECT tax_id FROM oom_rep WHERE wrong)
  )
  UPDATE oom_rep i SET to_rep = b.id, wrong = false
    FROM lines a JOIN lines b ON b.tax_id = a.tax_id AND b.document_type = a.document_type
                             AND b.factor_percent = -a.factor_percent AND b.n = a.n
   WHERE a.id = i.rep_id AND i.wrong
     AND i.country_id IN (SELECT id FROM res_country WHERE code = 'NL');

  SELECT count(DISTINCT i.tax_id) || ' taxes, ids '
         || string_agg(DISTINCT i.tax_id::text, ', ')
    INTO problem FROM oom_rep i JOIN account_tax x ON x.id = i.tax_id
   WHERE i.wrong AND x.active HAVING count(*) > 0;
  IF problem IS NOT NULL THEN
    -- Posted entries are right (checked above), so this does not stop the hop: the
    -- localization has such taxes that a customer never used. The report names them.
    RAISE WARNING 'tax_tags_19: check these taxes by hand, a new invoice would count with the other sign: %',
      left(problem, 1000);
  END IF;

  DELETE FROM account_account_tag_account_tax_repartition_line_rel r USING oom_tag o
   WHERE r.account_account_tag_id = o.old_id;
  INSERT INTO account_account_tag_account_tax_repartition_line_rel (
    account_tax_repartition_line_id, account_account_tag_id)
  SELECT DISTINCT to_rep, new_id FROM oom_rep ON CONFLICT DO NOTHING;

  -- Archived, not deleted: another app may still point at them.
  UPDATE account_account_tag SET active = false WHERE id IN (SELECT old_id FROM oom_tag);

  SELECT count(DISTINCT new_id) INTO boxes FROM oom_tag;
  RAISE NOTICE 'tax_tags_19: % boxes, % tags on journal items, every box as before', boxes, moved;
END $oom$;
