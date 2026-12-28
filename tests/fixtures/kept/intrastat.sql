-- Invented demo rows, with column names of our own.
INSERT INTO product_template (id, uom_id, type, service_tracking, tracking, name, active, sale_ok)
SELECT i, (SELECT min(id) FROM uom_uom), 'consu', 'no', 'none', '{"en_US": "Bicycle"}', true, true FROM generate_series(901, 904) i;
CREATE TABLE oom_enterprise.e_x_intrastat_code (id int, c_code text, c_kind text);
INSERT INTO oom_enterprise.e_x_intrastat_code VALUES (1, '8712 00 30', 'commodity'), (2, '87', 'commodity');
SELECT oom_enterprise.keep('x_intrastat_code');
CREATE TABLE oom_enterprise.e_product_template (id int, c_goods int);
INSERT INTO oom_enterprise.e_product_template VALUES (901, 1), (902, 1), (903, 2), (904, NULL), (77777, 1);
SELECT oom_enterprise.keep('product_template', 'columns');
INSERT INTO oom_enterprise.fields (model, name, ttype, relation, label) VALUES
  ('product.template', 'c_goods', 'many2one', 'x.intrastat.code', 'Commodity Code'),
  ('x.intrastat.code', 'c_code', 'char', NULL, 'Code'), ('x.intrastat.code', 'c_kind', 'char', NULL, 'Type');
