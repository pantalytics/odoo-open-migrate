"""Invented: Anna referred two people, Bram has no employee."""

from odoo.tests import new_test_user

anna = new_test_user(env, "anna", groups="base.group_user", name="Anna")
bram = new_test_user(env, "bram", groups="base.group_user", name="Bram")
env["hr.employee"].create({"name": "Anna", "user_id": anna.id})
job = env["hr.job"].create({"name": "Welder"})
hired = env["hr.recruitment.stage"].search([("hired_stage", "=", True)], limit=1)
Applicant = env["hr.applicant"]
some = Applicant.create([
    {"partner_name": "Jan", "job_id": job.id}, {"partner_name": "Piet", "job_id": job.id},
    {"partner_name": "Kees", "job_id": job.id}, {"partner_name": "Own way", "job_id": job.id},
])  # fmt: skip
some[1].stage_id = hired
for applicant, user in zip(some, (anna, anna, bram, None), strict=True):
    env.cr.execute("INSERT INTO oom_enterprise.e_hr_applicant VALUES (%s, %s)",
                   (applicant.id, user and user.id))  # fmt: skip
env.cr.commit()
