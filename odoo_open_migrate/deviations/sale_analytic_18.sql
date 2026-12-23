-- The analytic account of a sales order, on the lines still to invoice.
--
-- 17.0 has it on the order and adds it, for 100%, to every invoice line it makes
-- (`_set_analytic_distribution` of sale.order.line). 18.0 has no such field: an invoice
-- line gets what the order line has. OpenUpgrade leaves the account behind, so every
-- open order would be invoiced without it. Here the lines get what 17.0 would have put
-- on the invoice. A line that is already invoiced, or cancelled, is left alone.
DO $oom$
DECLARE
  n bigint;
BEGIN
  IF (SELECT count(*) FROM information_schema.columns
       WHERE table_schema = 'public'
         AND ((table_name = 'sale_order' AND column_name = 'analytic_account_id')
           OR (table_name = 'sale_order_line' AND column_name = 'analytic_distribution'))) < 2 THEN
    RETURN;  -- no sales in this database
  END IF;

  UPDATE sale_order_line l
     SET analytic_distribution = coalesce(l.analytic_distribution, '{}'::jsonb)
         || jsonb_build_object(a.id::text,
              coalesce((l.analytic_distribution->>a.id::text)::numeric, 0) + 100)
    FROM sale_order o JOIN account_analytic_account a ON a.id = o.analytic_account_id
   WHERE o.id = l.order_id AND l.display_type IS NULL
     AND o.state <> 'cancel' AND l.invoice_status IS DISTINCT FROM 'invoiced';
  GET DIAGNOSTICS n = ROW_COUNT;
  IF n > 0 THEN
    RAISE NOTICE 'sale_analytic_18: % order lines carry the analytic account of their order', n;
  END IF;
END $oom$;
