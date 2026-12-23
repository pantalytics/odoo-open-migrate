-- A point of sale keeps the token it had. It is in the address of the self-order menu, so in
-- every QR code that is printed on a table; with a new one those open nothing.
DO $oom$
DECLARE
  n bigint;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
                  AND table_name = 'pos_config' AND column_name = 'oom_access_token') THEN
    RETURN;
  END IF;
  UPDATE pos_config SET access_token = oom_access_token
   WHERE oom_access_token <> '' AND access_token IS DISTINCT FROM oom_access_token
     AND oom_access_token NOT IN (SELECT oom_access_token FROM pos_config
                                   WHERE oom_access_token <> ''
                                   GROUP BY 1 HAVING count(*) > 1);
  GET DIAGNOSTICS n = ROW_COUNT;
  ALTER TABLE pos_config DROP COLUMN oom_access_token;
  RAISE NOTICE 'pos_tokens_18: % points of sale keep their token', n;
END $oom$;
