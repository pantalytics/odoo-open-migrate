-- The PDF of an invoice is the one Odoo made, not any file attached to it.
--
-- OpenUpgrade marks the main attachment of every customer invoice as its invoice PDF, also
-- a photo or the customer's purchase order. 17.0 then mails that file as the invoice and
-- never makes the real one. 16.0 names its own PDF after the invoice's number; any other
-- file goes back to being an ordinary attachment. 17.0 makes the PDF when it needs one.
DO $oom$
BEGIN
  IF to_regclass('account_move') IS NULL THEN
    RETURN;
  END IF;
  UPDATE ir_attachment a
     SET res_field = NULL
    FROM account_move m
   WHERE a.res_model = 'account.move' AND a.res_id = m.id
     AND a.res_field = 'invoice_pdf_report_file'
     AND (m.state = 'draft' OR a.mimetype IS DISTINCT FROM 'application/pdf'
          OR a.name IS DISTINCT FROM replace(m.name, '/', '_') || '.pdf');
END
$oom$;
