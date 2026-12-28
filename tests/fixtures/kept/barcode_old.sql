-- An older Enterprise Barcode, with Packages and Storage Locations off,, as strip.sql leaves them. Names are invented.
INSERT INTO ir_sequence (id, name, implementation, padding, number_next, number_increment, prefix, active)
SELECT i, 'Seq ' || i, 'no_gap', 5, 1, 1, 'T' || i || '/', true FROM generate_series(9001, 9008) i;
INSERT INTO stock_picking_type (id, name, code, sequence_code, sequence_id, company_id, warehouse_id, reservation_method, create_backorder,
  move_type, default_location_src_id, default_location_dest_id, active, product_label_format, lot_label_format, package_label_to_print,
  pan_barcode_source, pan_barcode_destination, pan_barcode_pack, pan_barcode_extra, pan_barcode_over, pan_barcode_lot, pan_barcode_typing, pan_barcode_all,
  pan_barcode_product, pan_barcode_tracking)
SELECT i, jsonb_build_object('en_US', 'Type ' || i), 'internal', 'T' || i, i, 1, w.id, 'at_confirm', 'ask', 'direct', w.lot_stock_id, w.lot_stock_id,
       i <> 9007, '2x7xprice', '4x12_lots', 'pdf', 'optional', 'optional', 'optional', 'ask', 'ask', 'ask', true, true, 'optional', 'optional'
  FROM generate_series(9001, 9008) i, (SELECT id, lot_stock_id FROM stock_warehouse ORDER BY id LIMIT 1) w;
CREATE TABLE oom_enterprise.e_stock_picking_type (id int, restrict_put_in_pack text, restrict_scan_source_location text);
INSERT INTO oom_enterprise.e_stock_picking_type VALUES (9001, 'mandatory', 'mandatory'), (9002, 'optional', 'no');
SELECT oom_enterprise.keep('stock_picking_type', 'columns');
