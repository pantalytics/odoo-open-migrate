-- Invented demo rows, with column names of our own: the script finds them by type and label.
INSERT INTO res_partner (id, name, complete_name, active, autopost_bills, commercial_partner_id, type, email)
SELECT i, n, n, true, 'ask', i, 'contact', m FROM (VALUES (901, 'Harbour Bakery', 'bakery@example.com'),
  (902, 'Fern Street Cycles', 'cycles@example.com'), (903, 'Steel Supply', NULL)) v(i, n, m);
INSERT INTO res_partner_bank (id, acc_number, sanitized_acc_number, partner_id, active) SELECT i, a, a, p, true FROM (VALUES
  (901, 'NL91ABNA0417164300', 901), (902, 'BE68539007547034', 902), (903, '12345', 903)) v(i, a, p);
INSERT INTO account_payment (id, name, payment_type, partner_type, partner_id, amount, currency_id, journal_id, company_id, state, date, payment_method_line_id, payment_method_id)
SELECT i, 'PAY/' || i, 'inbound', 'customer', 901, 10, c.currency_id, j.id, 1, s, d::date, l.id, l.payment_method_id
FROM (VALUES (901, 'paid', '2026-02-01'), (902, 'in_process', '2026-05-01'), (903, 'draft', '2026-08-01')) v(i, s, d), res_company c,
  account_journal j JOIN LATERAL (SELECT l.* FROM account_payment_method_line l JOIN account_payment_method m ON m.id = l.payment_method_id
    WHERE l.journal_id = j.id AND m.payment_type = 'inbound' LIMIT 1) l ON true WHERE c.id = 1 AND j.type = 'bank' LIMIT 3;

CREATE TABLE oom_enterprise.e_x_mandate AS SELECT v.*, 1 AS c_firm, 2 AS create_uid, '2025-01-02 09:00'::timestamp AS create_date FROM (VALUES
  (1, 'RUM-1', 901, 901, '2025-01-01'::date, NULL::date, 'active', 'CORE', false, NULL),
  (2, 'RUM-2', 902, 902, '2025-02-01', '2030-01-01'::date, 'active', 'B2B', true, 'By phone'),
  (3, 'RUM-3', 902, 902, '2024-02-01', NULL, 'revoked', 'CORE', false, NULL),
  (4, 'RUM-4', 903, 903, '2025-02-01', NULL, 'active', 'CORE', false, NULL),      -- no IBAN
  (5, 'RUM-1', 902, 902, '2025-02-01', NULL, 'active', 'CORE', false, NULL),      -- the same reference
  (6, repeat('R', 40), 902, 902, '2025-02-01', NULL, 'active', 'CORE', false, NULL),
  (7, 'RUM-7', 902, 901, '2025-02-01', NULL, 'active', 'CORE', false, NULL),      -- somebody else's account
  (8, 'RUM-8', 902, 902, '2025-02-01', NULL, 'closed', 'CORE', false, NULL),
  (9, 'RUM-9', 902, 902, '2025-02-01', NULL, 'on_the_moon', 'CORE', false, NULL)) v(id, c_ref, c_who, c_iban, c_from, c_to, c_status, c_kind, c_once, c_how);
SELECT oom_enterprise.keep('x_mandate');
UPDATE oom_enterprise.tables SET module = 'account_sepa_direct_debit', model = 'x.mandate' WHERE name = 'x_mandate';
CREATE TABLE oom_enterprise.e_account_payment AS SELECT id, 1 AS c_mandate FROM account_payment WHERE id > 900;
SELECT oom_enterprise.keep('account_payment', 'columns');
CREATE TABLE oom_enterprise.e_res_company AS SELECT 1 AS id, 'NL 42 ZZZ 123456780001' AS c_ident;
SELECT oom_enterprise.keep('res_company', 'columns');
INSERT INTO oom_enterprise.fields (model, name, ttype, relation, label) VALUES
  ('x.mandate', 'c_ref', 'char', NULL, 'Identifier'), ('x.mandate', 'c_who', 'many2one', 'res.partner', 'Customer'),
  ('x.mandate', 'c_iban', 'many2one', 'res.partner.bank', 'IBAN'), ('x.mandate', 'c_firm', 'many2one', 'res.company', 'Company'),
  ('x.mandate', 'c_from', 'date', NULL, 'Start Date'), ('x.mandate', 'c_to', 'date', NULL, 'End Date'),
  ('x.mandate', 'c_status', 'selection', NULL, 'State'), ('x.mandate', 'c_kind', 'selection', NULL, 'SDD Scheme'),
  ('x.mandate', 'c_once', 'boolean', NULL, 'One-off Mandate'), ('x.mandate', 'c_how', 'char', NULL, 'How it was agreed'),
  ('account.payment', 'c_mandate', 'many2one', 'x.mandate', 'Mandate'), ('res.company', 'c_ident', 'char', NULL, 'Creditor Identifier');
INSERT INTO mail_message (model, res_id, body, message_type) VALUES ('oom:x.mandate', 1, 'Signed at the counter', 'comment');
SELECT setval(pg_get_serial_sequence(t, 'id'), 100000) FROM unnest(ARRAY['res_partner', 'res_partner_bank', 'account_payment']) t;
