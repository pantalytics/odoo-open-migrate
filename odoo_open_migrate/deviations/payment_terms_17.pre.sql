-- Payment terms on "end of month", before OpenUpgrade converts them.
--
-- 16.0 has months, days, end of month and days after; 17.0 has one delay type and a
-- number of days. OpenUpgrade turns "60 days, end of month" into the delay type
-- days_end_of_month_on_the, but leaves its number of days empty when "days after" is
-- empty (due at the end of the invoice's own month), forgets one month next to days,
-- and drops the end of month from two months or more.
--
-- Written as days, with "days after" filled in, OpenUpgrade converts all of these right.
-- 17.0 cannot count in months: a month becomes 30 days, as OpenUpgrade does elsewhere.
-- A term in use whose due date can shift by that is named in a warning.
DO $oom$
DECLARE
  terms text;
  used text := 'false';
BEGIN
  IF (SELECT count(*) FROM information_schema.columns
       WHERE table_schema = 'public' AND table_name = 'account_payment_term_line'
         AND column_name IN ('months', 'days', 'end_month', 'days_after')) < 4 THEN
    RETURN;
  END IF;

  IF to_regclass('account_move') IS NOT NULL THEN
    used := used || ' OR EXISTS (SELECT 1 FROM account_move m WHERE m.invoice_payment_term_id = l.payment_id)';
  END IF;
  IF to_regclass('ir_property') IS NOT NULL THEN
    used := used || ' OR EXISTS (SELECT 1 FROM ir_property p WHERE p.value_reference = ''account.payment.term,'' || l.payment_id)';
  END IF;
  EXECUTE 'SELECT string_agg(DISTINCT l.payment_id::text, '', '') FROM account_payment_term_line l
            WHERE l.months >= 1 AND NOT (l.end_month IS TRUE AND l.months = 1 AND coalesce(l.days, 0) = 0)
              AND (' || used || ')' INTO terms;

  UPDATE account_payment_term_line
     SET days = coalesce(days, 0) + 30 * months, months = 0
   WHERE end_month AND months >= 1 AND NOT (months = 1 AND coalesce(days, 0) = 0);
  UPDATE account_payment_term_line SET days_after = 0 WHERE end_month AND days_after IS NULL;

  IF terms IS NOT NULL THEN
    RAISE WARNING 'payment_terms_17: check these payment terms by hand, 17.0 counts a month as 30 days: ids %', terms;
  END IF;
END
$oom$;
