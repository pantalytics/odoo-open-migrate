Rule = env["pan.duplicate.rule"].with_context(active_test=False)
rules = {
    r.name: r
    for r in Rule.search(
        [("name", "in", ["Same email", "Same name and phone", "Users", "Broken filter"])]
    )
}
assert set(rules) == {"Same email", "Same name and phone"}, list(rules)
email, both = rules["Same email"], rules["Same name and phone"]
assert email.active and email.res_model == "res.partner" and "is_company" in email.domain
assert (email.line_ids.field_id.name, email.line_ids.match) == ("email", "loose")
assert not both.active and both.line_ids.field_id.mapped("name") == ["name", "phone"]
assert (
    env["res.partner"].search_count([("name", "=ilike", "harbour bakery")]) == 2
)  # nothing merged
assert len(email._find()) == 1
asked = env["pan.format.rule"].with_context(active_test=False).search([])
done = {(r.field_id.name, r.action) for r in asked}
assert {("name", "spaces"), ("city", "name"), ("phone", "phone")} <= done, done
for text in ("1 rules compare several fields", "2 rules for duplicates have no place",
             "2 rules for formats have no place"):  # fmt: skip
    assert any(text in n for n in said), (text, said)
