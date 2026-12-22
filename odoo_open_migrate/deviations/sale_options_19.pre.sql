-- Optional products stay optional (docs/spikes/hop_18_19.md).
--
-- 18.0 keeps the optional products of a quotation apart from its lines. In 19.0 they
-- are lines in an optional section, with quantity 0 until the customer takes one.
-- OpenUpgrade makes those lines with the proposed quantity, so they count: the total
-- of every order with an option goes up, confirmed and invoiced ones too. With
-- quantity 0 before OpenUpgrade runs it makes the lines as 19.0 has them.
-- The proposed quantity stays readable in the old table, column oom_quantity.
DO $oom$
DECLARE
  t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['sale_order_option', 'sale_order_template_option'] LOOP
    IF to_regclass(t) IS NOT NULL THEN
      EXECUTE format('ALTER TABLE %I ADD COLUMN IF NOT EXISTS oom_quantity numeric', t);
      EXECUTE format('UPDATE %I SET oom_quantity = coalesce(oom_quantity, quantity), '
                     'quantity = 0', t);
    END IF;
  END LOOP;
END $oom$;
