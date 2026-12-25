"""After settle.py: the files of Documents outlive what was parked (tests/fixtures/kept)."""

import base64

payslip = env["dms.file"].search([("name", "=", "payslip.txt")])
assert base64.b64decode(payslip.content) == b"payslip"
main = env["ir.attachment"].browse(7050).exists()  # the same one, now the file's own
assert (main.res_model, main.res_id, main.res_field) == ("dms.file", payslip.id, "content_file")
assert env["dms.file"].with_context(active_test=False).search_count([]) == 11
any_field = ["|", ("res_field", "=", False), ("res_field", "!=", False)]
assert not env["ir.attachment"].search([("res_model", "=like", "oom:%"), *any_field])
