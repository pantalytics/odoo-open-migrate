-- Invented demo rows. Two connected journals, one that lost its consent, one never connected.
SET search_path = oom_enterprise, public;
CREATE TABLE e_account_online_link (id int, name text, company_id int, state text, provider_type text, expiring_synchronization_date date);
CREATE TABLE e_account_online_account (id int, account_online_link_id int, name text, account_number text, last_sync date, currency_id int, balance float);
CREATE TABLE e_account_journal (id int, bank_statements_source text, account_online_account_id int, account_online_link_id int);
SELECT keep('account_online_link'), keep('account_online_account'), keep('account_journal', 'columns');
INSERT INTO account_account (id, name, account_type, code_store, active, reconcile) VALUES
 (901, '{"en_US": "Bank demo"}', 'asset_cash', '{"1": "101901"}', true, false), (902, '{"en_US": "Bank old"}', 'asset_cash', '{"1": "101902"}', true, false),
 (903, '{"en_US": "Suspense"}', 'asset_current', '{"1": "101903"}', true, false);
INSERT INTO account_account_res_company_rel (account_account_id, res_company_id) SELECT i, 1 FROM generate_series(901, 903) i;
INSERT INTO res_partner_bank (id, acc_number, sanitized_acc_number, partner_id, company_id, active, allow_out_payment, sequence)
  SELECT 901, 'NL91ABNA0417164300', 'NL91ABNA0417164300', partner_id, 1, true, false, 1 FROM res_company WHERE id = 1;
INSERT INTO account_journal (id, name, code, type, company_id, active, default_account_id, suspense_account_id, bank_account_id, invoice_reference_type, invoice_reference_model, reconcile_mode)
 VALUES (901, '{"en_US": "Bank demo"}', 'BD1', 'bank', 1, true, 901, 903, 901, 'invoice', 'odoo', 'edit'),
        (902, '{"en_US": "Bank old"}', 'BD2', 'bank', 1, true, 902, 903, NULL, 'invoice', 'odoo', 'edit');
INSERT INTO e_account_online_link VALUES (1, 'Demo Bank', 1, 'connected', 'demo', '2027-01-31'), (2, 'Old Bank', 1, 'disconnected', 'demo', NULL);
INSERT INTO e_account_online_account VALUES (11, 1, 'Current', 'NL91ABNA0417164300', CURRENT_DATE - 1, 1, 100),
 (12, 2, 'Savings', 'NL20INGB0001234567', '2026-01-05', 1, 5), (13, 1, 'Not used', '3', NULL, 1, 0);
INSERT INTO e_account_journal VALUES (901, 'online_sync', 11, 1), (902, 'online_sync', 12, 2);
SELECT setval('account_journal_id_seq', 1000), setval('res_partner_bank_id_seq', 1000), setval('account_account_id_seq', 1000);
