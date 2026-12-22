-- The accounts of a tax group: 16.0 keeps them per company, 17.0 on the group itself.
--
-- OpenUpgrade copies them with a key that never matches ("account.tax.group.5", where
-- 16.0 writes "account.tax.group,5"), and before the group's company is written. What a
-- person set is lost, and the company's default as well for any company but the first.
-- The accounts kept by the step before OpenUpgrade are put on the group: the group's own
-- account wins, the company's default only fills an empty field.
DO $oom$
DECLARE
  f text;
  origin text := 'g.id';
BEGIN
  IF to_regclass('oom_tax_group_account') IS NULL THEN
    RETURN;
  END IF;
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
              AND table_name = 'account_tax_group' AND column_name = 'original_tax_group_id') THEN
    origin := 'coalesce(g.original_tax_group_id, g.id)';  -- a group OpenUpgrade copied per company
  END IF;
  FOREACH f IN ARRAY ARRAY['tax_payable_account_id', 'tax_receivable_account_id',
                           'advance_tax_payment_account_id'] LOOP
    EXECUTE format(
      'UPDATE account_tax_group g SET %1$I = coalesce(
          (SELECT k.account_id FROM oom_tax_group_account k JOIN account_account a ON a.id = k.account_id
            WHERE k.field = %1$L AND k.group_id = %2$s AND a.company_id = g.company_id
              AND (k.company_id = g.company_id OR k.company_id IS NULL)
            ORDER BY k.company_id NULLS LAST LIMIT 1),
          g.%1$I,
          (SELECT k.account_id FROM oom_tax_group_account k JOIN account_account a ON a.id = k.account_id
            WHERE k.field = %1$L AND k.group_id IS NULL AND a.company_id = g.company_id
              AND (k.company_id = g.company_id OR k.company_id IS NULL)
            ORDER BY k.company_id NULLS LAST LIMIT 1))', f, origin);
  END LOOP;
  DROP TABLE oom_tax_group_account;
END
$oom$;
