-- The accounts of a tax group, kept before OpenUpgrade drops them (the step after puts them back).
DO $oom$
BEGIN
  DROP TABLE IF EXISTS oom_tax_group_account;
  IF to_regclass('account_tax_group') IS NULL OR to_regclass('ir_property') IS NULL THEN
    RETURN;
  END IF;
  CREATE TABLE oom_tax_group_account AS
  SELECT substr(f.name, 10) AS field, p.company_id,
         nullif(split_part(coalesce(p.res_id, ''), ',', 2), '')::int AS group_id,
         split_part(p.value_reference, ',', 2)::int AS account_id
    FROM ir_property p
    JOIN ir_model_fields f ON f.id = p.fields_id
   WHERE f.model = 'account.tax.group' AND p.value_reference LIKE 'account.account,%'
     AND f.name IN ('property_tax_payable_account_id', 'property_tax_receivable_account_id',
                    'property_advance_tax_payment_account_id');
END
$oom$;
