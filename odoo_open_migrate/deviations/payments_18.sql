-- The journal and the state of a payment, as its journal entry has them.
--
-- Up to 17.0 a payment had no journal or state of its own: both were read from its
-- journal entry. 18.0 stores them on the payment, and OpenUpgrade fills them:
-- 1. The journal: it takes the destination journal of an internal transfer, which is
--    the other side's bank. Both payments of a transfer land in the wrong journal.
-- 2. The state: it asks for `payment_state = 'paid'` on the payment's own entry, which
--    only an invoice ever has. No payment becomes 'paid', matched with the bank or not.
--    The rule here is `_compute_state` of 18.0's account.payment.
DO $oom$
DECLARE
  journals bigint;
  matched bigint;
  invoiced bigint;
BEGIN
  IF to_regclass('account_payment') IS NULL THEN
    RETURN;  -- no accounting in this database
  END IF;

  UPDATE account_payment p SET journal_id = m.journal_id
    FROM account_move m JOIN account_journal j ON j.id = m.journal_id
   WHERE m.id = p.move_id AND p.journal_id IS DISTINCT FROM m.journal_id
     AND j.type IN ('bank', 'cash', 'credit');
  GET DIAGNOSTICS journals = ROW_COUNT;

  UPDATE account_payment SET state = 'paid'
   WHERE state = 'in_process' AND move_id IS NOT NULL AND is_matched;
  GET DIAGNOSTICS matched = ROW_COUNT;

  WITH item AS (
    SELECT p.id AS payment_id, l.id AS line_id
      FROM account_payment p
      JOIN account_move_line l ON l.move_id = p.move_id
      JOIN account_account a ON a.id = l.account_id
     WHERE p.state = 'in_process' AND a.account_type IN ('asset_receivable', 'liability_payable')
  ), other AS (
    SELECT i.payment_id, r.credit_move_id AS line_id
      FROM item i JOIN account_partial_reconcile r ON r.debit_move_id = i.line_id
    UNION
    SELECT i.payment_id, r.debit_move_id
      FROM item i JOIN account_partial_reconcile r ON r.credit_move_id = i.line_id
  ), kind AS (
    SELECT o.payment_id, m.move_type LIKE 'out\_%' AS sale, bool_and(m.payment_state = 'paid') AS paid
      FROM other o
      JOIN account_move_line l ON l.id = o.line_id
      JOIN account_move m ON m.id = l.move_id
     WHERE m.move_type <> 'entry'
     GROUP BY 1, 2
  )
  UPDATE account_payment SET state = 'paid'
   WHERE id IN (SELECT payment_id FROM kind WHERE paid);
  GET DIAGNOSTICS invoiced = ROW_COUNT;

  IF journals + matched + invoiced > 0 THEN
    RAISE NOTICE 'payments_18: % journals put back, % payments paid (matched), % paid (their invoices are)',
      journals, matched, invoiced;
  END IF;
END $oom$;
