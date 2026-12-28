"""3-way matching on bills (`pan_accounting_three_way_match`).

In Odoo the setting installs the module, so a backup that has it had it on for every company. What
a bill says is worked out again here. An answer somebody chose by hand cannot be told from one that
was worked out, so it is not taken over.
"""

companies = env["res.company"].sudo().search([]).filtered(lambda c: not c.pan_three_way_match)
if companies:
    companies.with_context(tracking_disable=True).pan_three_way_match = True
    kept.note("Bills say again whether they should be paid, from what was ordered and received. "
              "Where somebody had chosen Yes or No by hand, choose it again.")  # fmt: skip
