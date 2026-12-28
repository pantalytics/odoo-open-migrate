# A second analytic plan, made by Odoo itself: that adds its column to every table with plans.
second = env["account.analytic.plan"].create({"name": "Regions"})
env["account.analytic.account"].browse(903).plan_id = second
env.cr.execute(
    f"ALTER TABLE oom_enterprise.e_budget_line RENAME x_plan_second TO {second._column_name()}"
)
env.cr.commit()
