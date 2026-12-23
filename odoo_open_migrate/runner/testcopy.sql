-- After every installed module's own data/neutralize.sql (`odoo neutralize`): what those leave.
-- A table or column that is not there is skipped; nothing here depends on an app being installed.
DO $oom$ DECLARE
  c record;
BEGIN
  -- Odoo switches a live provider off and leaves one in test mode on, and both on the website.
  IF to_regclass('payment_provider') IS NOT NULL THEN
    UPDATE payment_provider SET state = 'disabled', is_published = false;
  END IF;
  -- Passwords and tokens of mail servers Odoo's own file switches off and leaves in the database.
  FOR c IN SELECT table_name, column_name FROM information_schema.columns
            WHERE table_schema = 'public' AND is_nullable = 'YES'
              AND table_name IN ('ir_mail_server', 'fetchmail_server')
              AND column_name IN ('password', 'google_gmail_access_token',
                'google_gmail_refresh_token', 'google_gmail_access_token_expiration',
                'microsoft_outlook_access_token', 'microsoft_outlook_refresh_token',
                'microsoft_outlook_access_token_expiration')
  LOOP
    EXECUTE format('UPDATE %I SET %I = NULL', c.table_name, c.column_name);
  END LOOP;
  -- OCA mail_gateway (WhatsApp and the like), which we install for Enterprise's WhatsApp and
  -- which has no neutralize.sql of its own.
  IF to_regclass('mail_gateway') IS NOT NULL THEN
    UPDATE mail_gateway SET token = 'test copy ' || id, webhook_key = NULL, webhook_secret = NULL;
  END IF;
END $oom$;
