-- 19.0 has one phone field; OpenUpgrade puts "phone // mobile" in it when the two differ
-- as text. A person whose phone and mobile are the same number, only written another way,
-- would get it twice, and nothing can dial or text that: they keep the phone as it was.
-- Two numbers that do differ stay together, and the result names how many (compare_links.py).
DO $oom$
DECLARE
  t text;
  n bigint;
BEGIN
  FOREACH t IN ARRAY ARRAY['res_partner', 'crm_lead'] LOOP
    IF (SELECT count(*) FROM information_schema.columns
         WHERE table_schema = 'public' AND table_name = t
           AND column_name IN ('phone', 'mobile', 'openupgrade_legacy_19_0_phone')) < 3 THEN
      CONTINUE;
    END IF;
    EXECUTE format($q$
      UPDATE %I SET phone = openupgrade_legacy_19_0_phone
       WHERE phone = openupgrade_legacy_19_0_phone || ' // ' || mobile
         AND regexp_replace(openupgrade_legacy_19_0_phone, '[^0-9+]', '', 'g')
           = regexp_replace(mobile, '[^0-9+]', '', 'g')
         AND mobile ~ '[0-9]'$q$, t);
    GET DIAGNOSTICS n = ROW_COUNT;
    RAISE NOTICE 'one_number_19: % rows of % keep one number', n, t;
  END LOOP;
END $oom$;
