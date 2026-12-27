-- Invented demo rows: entries made when the invoice was posted. Every date hangs on today.
SET search_path = oom_enterprise, public;
SELECT account(901, 'Insurance', 'expense'), account(902, 'Software', 'expense'), account(903, 'Service contracts', 'income'),
  account(904, 'Paid in advance', 'asset_current'), account(905, 'Received in advance', 'liability_current'),
  account(906, 'Suppliers', 'liability_payable'), account(907, 'Customers', 'asset_receivable'), account(908, 'Not for this', 'asset_fixed');
UPDATE account_account SET reconcile = true WHERE id IN (906, 907);
CREATE TABLE e_account_move_line (id int, deferred_start_date date, deferred_end_date date);
CREATE TABLE e_account_move_deferred_rel (original_move_id int, deferred_move_id int);
CREATE TABLE e_res_company (id int, deferred_expense_journal_id int, deferred_revenue_journal_id int, deferred_expense_account_id int,
  deferred_revenue_account_id int, generate_deferred_expense_entries_method text, generate_deferred_revenue_entries_method text,
  deferred_expense_amount_computation_method text, deferred_revenue_amount_computation_method text);
SELECT keep('account_move_line', 'columns'), keep('account_move_deferred_rel', 'rel'), keep('res_company', 'columns');
INSERT INTO e_res_company SELECT 1, id, id, 904, 905, 'on_validation', 'on_validation', 'month', 'full_months' FROM account_journal WHERE code = 'MISC';

-- 60001 a bill of three months ago for twelve months. 60002 two lines on one account, other periods.
-- 60003 an invoice for six months. 60004 a credit note. 60005 has dates and was never deferred.
-- 60006 has one date only. 60007 is over and was never deferred
SELECT entry(60001, month(-4) + 10, 'posted', '[[901, 1200], [906, -1200, {"type": "payment_term"}]]', kind => 'in_invoice', partner => 1);
SELECT entry(60002, month(-3) + 5, 'posted', '[[902, 600], [902, 300], [906, -900, {"type": "payment_term"}]]', kind => 'in_invoice', partner => 1);
SELECT entry(60003, month(-2) + 1, 'posted', '[[903, -600], [907, 600, {"type": "payment_term"}]]', kind => 'out_invoice', partner => 1);
SELECT entry(60004, month(-2) + 2, 'posted', '[[901, -90], [906, 90, {"type": "payment_term"}]]', kind => 'in_refund', partner => 1);
SELECT entry(60005, month(-2) + 3, 'posted', '[[902, 2400], [906, -2400, {"type": "payment_term"}]]', kind => 'in_invoice', partner => 1);
SELECT entry(60006, month(-2) + 4, 'posted', '[[902, 10], [906, -10, {"type": "payment_term"}]]', kind => 'in_invoice', partner => 1);
SELECT entry(60007, month(-9) + 4, 'posted', '[[902, 30], [906, -30, {"type": "payment_term"}]]', kind => 'in_invoice', partner => 1);
INSERT INTO e_account_move_line VALUES (6000101, month(-4) + 1, month(8)), (6000201, month(-3) + 1, month(2)), (6000202, month(-3) + 1, month(3)),
 (6000301, month(-2) + 1, month(4)), (6000401, month(-2) + 1, month(1)), (6000501, month(-2) + 1, month(10)), (6000601, month(-2) + 1, NULL),
 (6000701, month(-9) + 1, month(-6));

-- Its entries, by the documentation: all of it out on the day of the invoice, a part back each month
CREATE TEMP TABLE part AS SELECT * FROM (VALUES
 (60001, 901, 904, 100.0, -3, 8), (60002, 902, 904, 100, -2, 2), (60002, 902, 904, 50, -2, 3), (60003, 903, 905, -100, -1, 4), (60004, 901, 904, -30, -1, 1)
) v(bill, cost, later, amount, first, last);
UPDATE part SET amount = 600.0 / 5 WHERE amount = 100 AND bill = 60002;
CREATE TEMP TABLE n AS SELECT 61000 + row_number() OVER (ORDER BY bill, nr) AS id, * FROM (
  SELECT DISTINCT bill, nr FROM part, LATERAL generate_series(first - 1, last) nr) x;
SELECT entry(n.id::int, CASE WHEN nr = (SELECT min(first) - 1 FROM part p WHERE p.bill = n.bill) THEN b.date ELSE month(nr) END,
    CASE WHEN nr = (SELECT min(first) - 1 FROM part p WHERE p.bill = n.bill) OR month(nr) < CURRENT_DATE THEN 'posted' ELSE 'draft' END,
    CASE WHEN nr = (SELECT min(first) - 1 FROM part p WHERE p.bill = n.bill)
      THEN (SELECT jsonb_agg(x) FROM part p, LATERAL (VALUES (jsonb_build_array(cost, -amount * (last - first + 1))),
        (jsonb_build_array(later, amount * (last - first + 1)))) v(x) WHERE p.bill = n.bill)
      ELSE (SELECT jsonb_agg(x) FROM part p, LATERAL (VALUES (jsonb_build_array(cost, amount)), (jsonb_build_array(later, -amount))) v(x)
        WHERE p.bill = n.bill AND nr BETWEEN first AND last) END)
  FROM n JOIN account_move b ON b.id = n.bill;
INSERT INTO e_account_move_deferred_rel SELECT bill, id FROM n;
SELECT books();
