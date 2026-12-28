products = env["product.template"].browse([901, 902, 903, 904])
assert [p.hs_code_id.local_code for p in products] == ["87120030", "87120030", False, False]
assert env["hs.code"].search_count([("local_code", "=", "87120030")]) == 1
assert any("2 products have their commodity code" in n for n in said), said
assert any("1 products had no commodity code of eight digits" in n for n in said), said
