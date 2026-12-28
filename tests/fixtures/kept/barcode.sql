-- The settings of Enterprise's Barcode on operation types, as strip.sql leaves them. Names are invented.
INSERT INTO ir_sequence (id, name, implementation, padding, number_next, number_increment, prefix, active)
SELECT i, 'Seq ' || i, 'no_gap', 5, 1, 1, 'T' || i || '/', true FROM generate_series(9001, 9008) i;
INSERT INTO stock_picking_type (id, name, code, sequence_code, sequence_id, company_id, warehouse_id, reservation_method, create_backorder,
  move_type, default_location_src_id, default_location_dest_id, active, product_label_format, lot_label_format, package_label_to_print,
  pan_barcode_source, pan_barcode_destination, pan_barcode_pack, pan_barcode_extra, pan_barcode_over, pan_barcode_lot, pan_barcode_typing, pan_barcode_all,
  pan_barcode_product, pan_barcode_tracking)
SELECT i, jsonb_build_object('en_US', 'Type ' || i), 'internal', 'T' || i, i, 1, w.id, 'at_confirm', 'ask', 'direct', w.lot_stock_id, w.lot_stock_id,
       i <> 9007, '2x7xprice', '4x12_lots', 'pdf', 'optional', 'optional', 'optional', 'ask', 'ask', 'ask', true, true, 'optional', 'optional'
  FROM generate_series(9001, 9008) i, (SELECT id, lot_stock_id FROM stock_warehouse ORDER BY id LIMIT 1) w;
INSERT INTO res_groups_implied_rel (gid, hid)
SELECT u.res_id, f.res_id FROM ir_model_data u, ir_model_data f WHERE u.module = 'base' AND u.name = 'group_user' AND u.model = 'res.groups'
   AND f.module = 'stock' AND f.name IN ('group_tracking_lot', 'group_stock_multi_locations') ON CONFLICT DO NOTHING;
CREATE TABLE oom_enterprise.e_stock_picking_type (id int, barcode_allow_extra_product bool, barcode_validation_after_dest_location bool,
  barcode_validation_all_product_packed bool, barcode_validation_full bool, restrict_put_in_pack text, restrict_scan_dest_location text,
  restrict_scan_product bool, restrict_scan_source_location text, restrict_scan_tracking_number text, show_reserved_sns bool);
INSERT INTO oom_enterprise.e_stock_picking_type VALUES
 (9001, true, false, false, true, 'optional', 'optional', false, 'no', 'optional', false),      -- the loosest
 (9002, false, true, true, false, 'mandatory', 'mandatory', true, 'mandatory', 'mandatory', true),  -- the strictest
 (9003, NULL, NULL, NULL, NULL, 'no', 'no', NULL, NULL, NULL, NULL),                            -- never set: Odoo reads no
 (9004, true, true, false, true, 'optional', 'optional', false, 'no', 'optional', false),       -- forced only by the tick
 (9005, true, false, false, true, 'sometimes', 'optional', false, 'no', 'optional', false),     -- a word we do not know
 (9007, false, false, false, false, 'optional', 'no', false, 'mandatory', 'optional', false),   -- archived
 (99999, false, true, true, false, 'mandatory', 'mandatory', true, 'mandatory', 'mandatory', true);  -- gone; 9006 has no row
SELECT oom_enterprise.keep('stock_picking_type', 'columns');
INSERT INTO stock_move_line (id, company_id, product_uom_id, location_id, location_dest_id, date, state, quantity)
SELECT i, 1, (SELECT min(id) FROM uom_uom), w.lot_stock_id, w.lot_stock_id, now(), CASE i WHEN 9003 THEN 'done' ELSE 'assigned' END, 1
  FROM generate_series(9001, 9003) i, (SELECT lot_stock_id FROM stock_warehouse ORDER BY id LIMIT 1) w;
CREATE TABLE oom_enterprise.e_stock_move_line (id int, location_processed bool);
INSERT INTO oom_enterprise.e_stock_move_line VALUES (9001, true), (9002, false), (9003, true), (99999, true);  -- in progress, not yet, done, gone
SELECT oom_enterprise.keep('stock_move_line', 'columns');
