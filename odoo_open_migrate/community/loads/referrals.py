"""Referrals into Open HR (`pan_referrals`): who referred which applicant.

A referral is a link of an applicant to a user or an employee, that the Enterprise module put on
the applicant. Points are not money and are never turned into an amount. How many somebody had
left is not taken over: whether an ordered reward is a row with fewer points is not documented.
"""

import json

env = env(context={**env.context, "active_test": False, "tracking_disable": True}, su=True)
cr = env.cr
direct = Direct(kept, "Referrals", "")


def referrer():
    """(column of the applicant, whether it is a user)"""
    if not kept.has("hr_applicant"):
        return None, None
    cr.execute(
        f"SELECT name, relation FROM {kept.SCHEMA}.fields WHERE model = 'hr.applicant' "
        "AND ttype = 'many2one' AND relation IN ('res.users', 'hr.employee') "
        "AND (label ILIKE '%%referred%%' OR label ILIKE '%%referrer%%')"
    )
    found = [f for f in cr.fetchall() if f[0] in kept.columns("hr_applicant")]
    if len(found) != 1:
        kept.note("Referrals: who referred whom was not recognised. It is in the export only.")
        return None, None
    return found[0][0], found[0][1] == "res.users"


def employee_of(who, is_user, company):
    if not is_user:
        return env["hr.employee"].browse(who).exists()
    user = env["res.users"].browse(who).exists()
    of = env["hr.employee"].search([("user_id", "=", user.id)]) if user else env["hr.employee"]
    return of.filtered(lambda e: e.company_id == company)[:1]


column, is_user = referrer()
rows, taken, nobody = [], [], 0
for row in kept.todo("hr_applicant") if column else ():
    applicant = env["hr.applicant"].browse(row["id"]).exists()
    if not applicant or not row[column]:
        continue
    company = applicant.company_id or applicant.job_id.company_id or env.company
    employee = employee_of(row[column], is_user, company)
    if not employee:
        nobody += 1
        continue
    hired = applicant.stage_id.hired_stage and applicant.active
    refused = applicant.refuse_reason_id or not applicant.active
    state = "hired" if hired else "refused" if refused else "progress"
    told = {
        "employee": employee.id,
        "state": state,
        "amount": 0,
        "currency": company.currency_id.id,
    }
    rows.append({
        "active": True, "name": applicant.partner_name or applicant.display_name,
        "applicant_id": applicant.id, "job_id": applicant.job_id.id or None, "state": state,
        "date": applicant.create_date.date(), "employee_id": employee.id,
        "user_id": employee.user_id.id or None, "department_id": employee.department_id.id or None,
        "company_id": company.id, "currency_id": company.currency_id.id, "amount": 0,
        "told": json.dumps(told), "create_uid": 1, "create_date": applicant.create_date,
    })  # fmt: skip
    taken.append(applicant.id)
made = direct.insert("pan_referral", rows)
kept.carried("hr_applicant", taken)
if nobody:
    kept.note(f"Referrals: {nobody} were made by a user without an employee in the company of the "
              "applicant. They are in the export only.")  # fmt: skip
if made:
    kept.note("Referrals: points and rewards are not here. Agree with your people what to do with "
              "points that are left; the export has them.")  # fmt: skip
