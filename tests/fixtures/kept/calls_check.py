Call = env["voip.call"]
by = {c.phone_number[-1]: c for c in Call.search([])}
assert len(by) == 5
assert (by["7"].state, by["7"].type_call, by["7"].pan_duration) == ("terminated", "incoming", 0.5)
assert (by["7"].partner_id.name, by["7"].pbx_id.name) == ("Harbour Bakery", "Our lines")
assert str(by["7"].create_date) == "2025-03-01 09:00:00"
assert (by["8"].state, by["0"].state, by["1"].state) == ("missed", "aborted", "aborted")
assert not by["9"].user_id and not by["9"].partner_id
assert all(c.pan_company_id for c in by.values())
# Nobody reads a call of somebody else, nor one that is of nobody.
for login, own in (("anna", {"7", "0", "1"}), ("bram", {"8"})):
    user = env["res.users"].search([("login", "=", login)])
    assert {k for k, c in by.items() if c.with_user(user).has_access("read")} == own, login
    assert set(Call.with_user(user).search([]).ids) == {by[k].id for k in own}
pbx = env["voip.pbx"].search([("name", "=", "Our lines")])
assert (pbx.mode, pbx.domain, pbx.ws_server) == ("test", "pbx.example.com", "wss://pbx.example.com")
anna = env["res.users"].browse(901)
assert (anna.sudo().voip_username, anna.sudo().voip_pbx_id, anna.sudo().voip_password) == (
    "anna-line", pbx, False)  # fmt: skip
assert "HUSH" not in " ".join(said)
assert any("1 have to type their password again" in n for n in said), said
assert any("1 have no user here" in n for n in said), said
