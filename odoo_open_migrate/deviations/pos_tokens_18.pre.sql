-- The access token of each point of sale, that OpenUpgrade gives a new one (pos_tokens_18.sql).
DO $oom$
BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
              AND table_name = 'pos_config' AND column_name = 'access_token') THEN
    ALTER TABLE pos_config ADD COLUMN IF NOT EXISTS oom_access_token varchar;
    UPDATE pos_config SET oom_access_token = access_token;
  END IF;
END $oom$;
