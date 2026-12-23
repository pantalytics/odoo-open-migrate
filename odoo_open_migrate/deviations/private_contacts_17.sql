-- Private addresses that are nobody's home address.
--
-- 17.0 has no contacts of type "private". OpenUpgrade keeps a copy in the table
-- ou_res_partner_private, moves an employee's home address to the employee, and writes
-- ***** over the contact's own details, because everybody can read a contact in 17.0.
-- A private contact that no employee uses loses its details without a word. Showing them
-- to everybody is not ours to decide, so nothing is written: a warning names them.
DO $oom$
DECLARE
  ids text;
  home text := 'true';
BEGIN
  IF to_regclass('ou_res_partner_private') IS NULL THEN
    RETURN;
  END IF;
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
              AND table_name = 'hr_employee' AND column_name = 'address_home_id') THEN
    home := 'NOT EXISTS (SELECT 1 FROM hr_employee e WHERE e.address_home_id = o.id)';
  END IF;
  EXECUTE 'SELECT string_agg(o.id::text, '', '' ORDER BY o.id) FROM ou_res_partner_private o
            JOIN res_partner p ON p.id = o.id
            WHERE coalesce(o.street, o.street2, o.city, o.zip, o.vat, o.function, o.phone, o.mobile,
                           o.email, o.website, o.comment) IS NOT NULL AND ' || home INTO ids;
  IF ids IS NOT NULL THEN
    RAISE WARNING 'private_contacts_17: the details of these private contacts are hidden, they are kept in the table ou_res_partner_private: ids %', ids;
  END IF;
END
$oom$;
