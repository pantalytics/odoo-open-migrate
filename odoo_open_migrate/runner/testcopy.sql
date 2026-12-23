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
  -- The scheduled action that tells Odoo S.A. about the database (its uuid, users, company). It is
  -- off by now; run by hand it would call out. Emptied, not deleted: an update of `mail` would
  -- make a new one, switched on.
  IF to_regclass('ir_cron') IS NOT NULL THEN
    UPDATE ir_act_server a SET code = '# test copy'
      FROM ir_cron c JOIN ir_model_data d ON d.model = 'ir.cron' AND d.res_id = c.id
     WHERE a.id = c.ir_actions_server_id
       AND d.module = 'mail' AND d.name = 'ir_cron_module_update_notification';
  END IF;
END $oom$;
