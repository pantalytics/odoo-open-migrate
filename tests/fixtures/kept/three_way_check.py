assert all(env["res.company"].search([]).mapped("pan_three_way_match"))
assert len([n for n in said if "should be paid" in n]) == 1, said
