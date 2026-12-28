-- Invented demo rows, with table and column names of our own: found by type and label.
CREATE TABLE oom_enterprise.e_delivery_carrier (id int, c_a text, c_b text);
SELECT oom_enterprise.keep('delivery_carrier', 'columns');
UPDATE oom_enterprise.tables SET module = 'stock_delivery' WHERE name = 'delivery_carrier';
INSERT INTO oom_enterprise.fields (model, name, ttype, relation, label) VALUES
  ('delivery.carrier', 'c_a', 'char', NULL, 'Sendcloud Public Key'),
  ('delivery.carrier', 'c_b', 'char', NULL, 'Sendcloud Secret Key');
