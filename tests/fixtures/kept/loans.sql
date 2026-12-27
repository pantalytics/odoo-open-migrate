-- Invented demo rows. Every date hangs on today, so the check holds on any day.
-- Enterprise's way: on a payment day the payment (long debit principal, interest, short credit) and
-- the principal of the next twelve months from long to short, and the day after that one back.
SELECT oom_enterprise.account(901, 'Loans, long term', 'liability_non_current');
SELECT oom_enterprise.account(902, 'Loans, short term', 'liability_current');
SELECT oom_enterprise.account(903, 'Interest', 'expense');
UPDATE account_account SET reconcile = true WHERE id = 902;
SET search_path = oom_enterprise, public;

CREATE TABLE e_account_loan (id int, name text, company_id int, state text, active bool, date date, skip_until_date date,
  duration int, amount_borrowed numeric, interest numeric, long_term_account_id int, short_term_account_id int,
  expense_account_id int, journal_id int, asset_group_id int, loan_properties jsonb,
  create_uid int, create_date timestamp, write_uid int, write_date timestamp);
CREATE TABLE e_account_loan_line (id int, loan_id int, date date, principal numeric, interest numeric, payment numeric,
  create_uid int, create_date timestamp, write_uid int, write_date timestamp);
CREATE TABLE e_account_move (id int, generating_loan_line_id int, is_loan_payment_move bool);
SELECT keep('account_loan'), keep('account_loan_line'), keep('account_move', 'columns');

INSERT INTO e_account_loan SELECT v.id, v.name, 1, v.state, v.active, v.start, v.skip, v.n, v.amount, 0, 901, 902, 903,
  (SELECT id FROM account_journal WHERE code = 'MISC'), v.grp, v.props, 2, '2024-03-01 09:00', 2, '2024-03-02 09:00'
FROM (VALUES
 -- 1 runs for 36 months, 8 paid. 2 was there before Odoo: entries from a day on. 3 is a draft, 4 is
 -- paid, 5 closed after 6 of 12, 6 cancelled, 7 borrowed nothing, 8 lost a payment, 9 has one
 -- due today that is still a draft, and 10 starts next month
 (1, 'Building', 'running', true, month(-8), NULL::date, 36, 36000.0, 5, '{"a": 1}'::jsonb),
 (2, 'Lathe', 'running', true, month(-20), month(-5), 48, 48000, NULL, NULL),
 (3, 'Van', 'draft', true, month(0), NULL, 12, 1200, NULL, NULL),
 (4, 'Desk', 'closed', false, month(-13), NULL, 12, 1200, NULL, NULL),
 (5, 'Press', 'closed', true, month(-9), NULL, 12, 1200, NULL, NULL),
 (6, 'Boat', 'cancelled', true, month(-3), NULL, 12, 1200, NULL, NULL),
 (7, 'Nothing', 'draft', true, month(0), NULL, 0, 0, NULL, NULL),
 (8, 'Oven', 'running', true, month(-5), NULL, 24, 2400, NULL, NULL),
 (9, 'Roof', 'running', true, CURRENT_DATE - 60, NULL, 24, 2400, NULL, NULL),
 (10, 'Shed', 'running', true, month(0) + 1, NULL, 24, 2400, NULL, NULL)
) v(id, name, state, active, start, skip, n, amount, grp, props);
INSERT INTO e_account_loan_line SELECT l.id * 100 + i, l.id,
  CASE l.id WHEN 9 THEN (CURRENT_DATE + (i - 2) * interval '1 month')::date
            ELSE month((extract(year FROM age(date_trunc('month', l.date), date_trunc('month', CURRENT_DATE))) * 12
                        + extract(month FROM age(date_trunc('month', l.date), date_trunc('month', CURRENT_DATE))))::int + i) END,
  l.amount_borrowed / l.duration, 10 + (l.duration - i), 0, 2, '2024-03-01 09:00', 2, '2024-03-01 09:00'
FROM e_account_loan l, generate_series(1, l.duration) i;

-- The entries of each line, by the documentation: posted up to yesterday, drafts from today on.
-- Which side of twelve months a 29 February is on, it does not say: here it is within
CREATE TEMP TABLE n AS SELECT li.*, l.name, 10000 + row_number() OVER (ORDER BY li.id) * 3 AS e,
    (SELECT coalesce(sum(x.principal), 0) FROM e_account_loan_line x WHERE x.loan_id = li.loan_id
        AND x.date > li.date AND x.date - interval '1 year' <= li.date) AS year
  FROM e_account_loan_line li JOIN e_account_loan l ON l.id = li.loan_id
 WHERE l.state IN ('running', 'closed') AND li.date >= coalesce(l.skip_until_date, li.date)
   AND NOT (l.id = 5 AND li.id > 506) AND li.id <> 803;
SELECT entry(e::int, date, CASE WHEN date < CURRENT_DATE THEN 'posted' ELSE 'draft' END,
    jsonb_build_array(jsonb_build_array(901, principal), jsonb_build_array(903, interest), jsonb_build_array(902, -principal - interest))) FROM n;
SELECT entry(e::int + 1, date, CASE WHEN date < CURRENT_DATE THEN 'posted' ELSE 'draft' END,
    jsonb_build_array(jsonb_build_array(901, year), jsonb_build_array(902, -year))) FROM n WHERE year > 0;
SELECT entry(e::int + 2, date + 1, CASE WHEN date + 1 < CURRENT_DATE THEN 'posted' ELSE 'draft' END,
    jsonb_build_array(jsonb_build_array(901, -year), jsonb_build_array(902, year)), e::int + 1) FROM n WHERE year > 0;
INSERT INTO e_account_move SELECT m.id, n.id, m.id = n.e FROM n JOIN account_move m ON m.id IN (n.e, n.e + 1, n.e + 2);

INSERT INTO mail_message (id, model, res_id, message_type, body, date) VALUES
  (9001, 'oom:account.loan', 1, 'comment', '<p>Fixed for five years</p>', '2024-05-01 10:00');
SELECT setval('mail_message_id_seq', 100000);
SELECT books();
