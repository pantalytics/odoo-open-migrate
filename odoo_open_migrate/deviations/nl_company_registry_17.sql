-- The Dutch KVK and OIN numbers of a contact.
--
-- 16.0 has a field for each (l10n_nl). 17.0 dropped both and reads the "Company ID" and, for
-- an electronic invoice, the Peppol address. OpenUpgrade has no script for l10n_nl, so the
-- numbers stay behind in columns nothing reads. Nothing a person entered is overwritten: a
-- contact whose Company ID holds something else is named in a warning.
DO $oom$
DECLARE
  ids text;
BEGIN
  IF (SELECT count(*) FROM information_schema.columns
       WHERE table_schema = 'public' AND table_name = 'res_partner'
         AND column_name IN ('l10n_nl_kvk', 'l10n_nl_oin', 'company_registry')) < 3 THEN
    RETURN;
  END IF;

  SELECT string_agg(id::text, ', ' ORDER BY id) INTO ids
    FROM res_partner
   WHERE coalesce(company_registry, '') <> ''
     AND coalesce(nullif(l10n_nl_kvk, ''), nullif(l10n_nl_oin, '')) IS NOT NULL
     AND company_registry NOT IN (coalesce(l10n_nl_kvk, ''), coalesce(l10n_nl_oin, ''));

  UPDATE res_partner
     SET company_registry = coalesce(nullif(l10n_nl_kvk, ''), l10n_nl_oin)
   WHERE coalesce(company_registry, '') = ''
     AND coalesce(nullif(l10n_nl_kvk, ''), nullif(l10n_nl_oin, '')) IS NOT NULL;

  IF (SELECT count(*) FROM information_schema.columns
       WHERE table_schema = 'public' AND table_name = 'res_partner'
         AND column_name IN ('peppol_eas', 'peppol_endpoint')) = 2 THEN
    -- 16.0 sent the OIN when there was one, and the KVK number otherwise.
    EXECUTE $sql$
      UPDATE res_partner p
         SET peppol_eas = CASE WHEN p.l10n_nl_oin ~ '^\d{20}$' THEN '0190' ELSE '0106' END,
             peppol_endpoint = CASE WHEN p.l10n_nl_oin ~ '^\d{20}$' THEN p.l10n_nl_oin ELSE p.l10n_nl_kvk END
        FROM res_country c
       WHERE c.id = p.country_id AND c.code = 'NL' AND coalesce(p.peppol_endpoint, '') = ''
         AND (p.l10n_nl_oin ~ '^\d{20}$' OR p.l10n_nl_kvk ~ '^\d{8}$')
    $sql$;
  END IF;

  IF ids IS NOT NULL THEN
    RAISE WARNING 'nl_company_registry_17: check these contacts by hand, their Company ID is not their KVK or OIN number: ids %', ids;
  END IF;
END
$oom$;
