field = lambda model, name: env["ir.model.fields"]._get(model, name).id  # noqa: E731
partner, lead = env["ir.model"]._get("res.partner").id, env["ir.model"]._get("res.users").id
for i, name, model, domain, active in (
    (1, "Same email", partner, "[('is_company', '=', True)]", True),
    (2, "Same name and phone", partner, "[]", True), (3, "Users", lead, "[]", True),
    (4, "Broken filter", partner, "[('nowhere', '=', 1)]", True),
):  # fmt: skip
    env.cr.execute("INSERT INTO oom_enterprise.e_x_look VALUES (%s, %s, %s, %s, %s, 80)",
                   (i, name, model, domain, active))  # fmt: skip
for i, rule, f, match in (
    (1, 1, field("res.partner", "email"), "accent"), (2, 2, field("res.partner", "name"), "exact"),
    (3, 2, field("res.partner", "phone"), "exact"), (4, 3, field("res.users", "login"), "exact"),
    (5, 4, field("res.partner", "email"), "exact"),
):  # fmt: skip
    env.cr.execute(
        "INSERT INTO oom_enterprise.e_x_look_at VALUES (%s, %s, %s, %s)", (i, rule, f, match)
    )
for i, f, action, trim, case in (
    (1, field("res.partner", "name"), "trim", "superfluous", None),
    (2, field("res.partner", "name"), "trim", "all", None),
    (3, field("res.partner", "city"), "case", None, "first"),
    (4, field("res.partner", "phone"), "phone", None, None),
    (5, field("res.partner", "comment"), "html", None, None),
):  # fmt: skip
    env.cr.execute("INSERT INTO oom_enterprise.e_x_tidy VALUES (%s, %s, %s, %s, %s)",
                   (i, f, action, trim, case))  # fmt: skip
env["res.partner"].create(
    [
        {"name": n, "email": e, "is_company": True}
        for n, e in (
            ("Harbour Bakery", "bakery@example.com"),
            ("Harbour bakery", "Bakery@example.com"),
        )
    ]
)
env.cr.commit()
