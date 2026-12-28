ids = {m: env["ir.model"]._get(m).id for m in ("res.partner", "res.users")}
for i, name, body, lang, cat, model, head, text in (
    (
        1,
        "order_ready",
        "Hello {{1}}, from {{2}}",
        "en_US",
        "utility",
        "res.partner",
        "text",
        "Order",
    ),
    (2, "no_language", "Hello", "xx_XX", "utility", "res.partner", "none", None),
    (3, "with_photo", "Look", "nl", "marketing", "res.partner", "image", None),
):
    env.cr.execute("INSERT INTO oom_enterprise.e_x_text VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 1, 'Bye', "
                   "'approved', 2, '2025-03-01', 2, '2025-03-01')",
                   (i, name, body, lang, cat, ids[model], head, text))  # fmt: skip
env.cr.commit()
