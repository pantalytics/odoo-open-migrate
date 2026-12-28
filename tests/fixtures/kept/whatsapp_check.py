gateway = env["mail.gateway"].search([("gateway_type", "=", "whatsapp")])
assert len(gateway) == 1 and gateway.member_ids.ids == [2]
assert (gateway.whatsapp_from_phone, gateway.whatsapp_account_id, gateway.pan_app_id) == (
    "111", "222", "333")  # fmt: skip
assert "HUSH" not in str(gateway.sudo().read()) and "HUSH" not in " ".join(said)
found = {t.name: t for t in env["mail.whatsapp.template"].search([])}
assert set(found) == {"order_ready", "with_photo"}
assert {t.state for t in found.values()} == {"draft"}  # only Meta says that one is approved
order = found["order_ready"]
assert (order.language, order.category, order.footer) == ("en_US", "utility", "Bye")
assert (order.pan_header_type, order.header) == ("text", "Order")
filled = [
    (v.pan_source, v.field_name or "", v.sample_value) for v in order.variable_ids.sorted("name")
]
assert filled == [("field", "name", "Ann"), ("user_name", "", "Bob")], filled
assert any("1 variables of templates have to be filled in again" in n for n in said), said
assert any("1 templates had a file above the text" in n for n in said), said
assert any("1 templates could not come along" in n for n in said), said
