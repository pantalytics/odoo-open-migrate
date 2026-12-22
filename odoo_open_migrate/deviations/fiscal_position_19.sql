-- Fiscal positions that would give another tax (docs/spikes/hop_18_19.md).
--
-- 18.0 has a table per fiscal position: this tax becomes that one, or no tax. 19.0
-- has the replaced taxes on the new tax itself, the same for every position, and no
-- way to say "no tax". So a position that removed a tax leaves it on, and one that
-- shares its new tax with another position takes over that position's replacements.
-- 19.0 cannot hold the old meaning without a tax of its own (a 0% one, or a copy).
-- Which one is an accountant's choice, so this step changes nothing and names them.
DO $oom$
DECLARE
  problem text;
BEGIN
  IF to_regclass('account_fiscal_position_tax') IS NULL
     OR to_regclass('account_tax_alternatives') IS NULL THEN
    RETURN;
  END IF;
  WITH old AS (
    SELECT o.position_id, o.tax_src_id AS src, o.tax_dest_id AS dest
      FROM account_fiscal_position_tax o
      JOIN account_fiscal_position p ON p.id = o.position_id AND p.active
  ), new AS (
    SELECT r.account_fiscal_position_id AS position_id, a.src_tax_id AS src, a.dest_tax_id AS dest
      FROM account_fiscal_position_account_tax_rel r
      JOIN account_tax_alternatives a ON a.dest_tax_id = r.account_tax_id
      JOIN account_fiscal_position p ON p.id = r.account_fiscal_position_id AND p.active
  ), pairs AS (
    SELECT position_id, src FROM old UNION SELECT position_id, src FROM new
  ), result AS (
    SELECT position_id, src,
           CASE WHEN EXISTS (SELECT 1 FROM old o WHERE (o.position_id, o.src) = (p.position_id, p.src))
                THEN (SELECT coalesce(array_agg(DISTINCT dest) FILTER (WHERE dest IS NOT NULL), '{}')
                        FROM old o WHERE (o.position_id, o.src) = (p.position_id, p.src))
                ELSE ARRAY[src] END AS before,
           coalesce((SELECT array_agg(DISTINCT dest) FROM new n
                      WHERE (n.position_id, n.src) = (p.position_id, p.src)), ARRAY[src]) AS after
      FROM pairs p
  )
  SELECT count(DISTINCT r.position_id) || ' fiscal positions, ids '
         || string_agg(DISTINCT r.position_id::text, ', ')
    INTO problem
    FROM result r JOIN account_tax t ON t.id = r.src AND t.active
   WHERE r.before <> r.after HAVING count(*) > 0;
  IF problem IS NOT NULL THEN
    RAISE WARNING 'fiscal_position_19: check these fiscal positions by hand, they give another tax than in 18.0: %',
      left(problem, 1000);
  END IF;
END $oom$;
