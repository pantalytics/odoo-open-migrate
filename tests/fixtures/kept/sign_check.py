import base64
import hashlib
import json
from datetime import datetime

env = env(context=dict(env.context, active_test=False))
Request, File = env["sign.oca.request"], env["ir.attachment"]
rowan, sky = env["res.users"].browse(9001), env["res.users"].browse(9002)


def request(name):
    found = Request.search([("name", "=", name)])
    assert len(found) == 1, (name, Request.search([]).mapped("name"))
    return found


def document(record):
    found = File.search(
        [("res_model", "=", record._name), ("res_id", "=", record.id), ("res_field", "=", "data")]
    )
    assert len(found) == 1, found
    return found


def content(old):
    return File.browse(old).raw


# the signed one: its files as they were, its people, its log
done = request("Lease Kim")
assert done.state == "2_signed" and done.pan_imported and done.user_id == rowan
assert done.record_ref == env["res.partner"].browse(9010)
assert document(done).raw == content(7011) and document(done).checksum == "done"
shown = File.search(
    [("res_model", "=", "sign.oca.request"), ("res_id", "=", done.id), ("res_field", "=", False)]
)
assert set(shown.ids) == {7011, 7012}, shown.mapped("name")
assert shown.filtered(lambda f: f.id == 7012).name == "Certificate of completion - 2024-02-03.pdf"
assert done.pan_signed_attachment_id.id == 7011
assert base64.b64decode(done.pan_signed_pdf) == content(7011)
assert done.pan_file_hash == hashlib.sha256(content(7011)).hexdigest()
assert not any(shown.mapped("access_token"))
# whoever sent it reads the signed PDF and the certificate, and can not change or delete them
for file in shown.with_user(rowan):
    assert file.raw and not file.has_access("write") and not file.has_access("unlink")
assert (
    done.pan_completed_on
    == datetime(2024, 2, 3, 11, 30)
    == max(done.signer_ids.mapped("signed_on"))
)
kim = done.signer_ids.filtered(lambda s: s.partner_id.id == 9011)
assert kim.signed_on == datetime(2024, 2, 2, 8, 17, 5) and kim.role_id.name == "Customer"
assert kim.pan_email == "kim@old.example.com" and round(kim.latitude, 1) == 52.1
assert not kim.altered_hash and not kim.inalterable_hash
assert (done.signer_ids - kim).pan_identified_by == "Code by SMS to +31600000000"
log = env["sign.oca.request.log"].search([("request_id", "=", done.id)], order="date")
assert log.mapped("action") == ["create", "view", "sign", "sign"], log.mapped("action")
assert (
    log[2].signer_id == kim
    and log[2].ip == "192.0.2.9"
    and log[2].pan_hash == "h3"
    and log[2].partner_id.id == 9011
)
assert log[0].uid == rowan and log[0].date == datetime(2024, 2, 1, 10)
assert str(done.create_date) == "2024-02-01 10:00:00" and done.pan_tag_ids.name == "NDA"
assert "Everybody has signed" in "".join(done.message_ids.mapped("body"))
assert {9001, 9010} <= set(done.message_partner_ids.ids)

# the waiting one: a draft that nobody was mailed about, ready to send
wait = request("Waiting.pdf")
assert (
    wait.state == "1_draft"
    and not wait.pan_last_sent
    and not any(wait.signer_ids.mapped("signed_on"))
)
assert document(wait).raw == content(7001) and len(wait.signatory_data) == 4
assert wait.pan_reminder_days == 7 and str(wait.pan_valid_until) == "2099-01-01"
assert not any(wait.signer_ids.mapped("access_token"))
assert request("Stopped").state == "3_cancel" and not request("Stopped").record_ref
lost = request("Lost")
assert lost.state == "2_signed" and lost.signer_ids.partner_id.email == "left@example.com"
assert not lost.signer_ids.partner_id.active and not lost.data
assert Request.search_count([]) == 4

# templates
lease = env["sign.oca.template"].search([("name", "=", "Lease.pdf")])
assert document(lease).id == 7001 and lease.pan_valid_days == 60 and lease.pan_tag_ids.name == "HR"
at = {i.field_id.name: i for i in lease.item_ids}
assert set(at) == {"Signature", "Name", "Date", "Selection"}, set(at)
assert (
    at["Date"].field_id == env.ref("pan_sign.sign_field_date")
    and at["Date"].role_id.name == "Landlord"
)
choice = at["Selection"]
assert choice.field_id.field_type == "pan_selection" and choice.pan_options == "Monthly\nYearly"
assert at["Signature"].page == 2
assert round(at["Signature"].position_y) == 80 and round(at["Signature"].width) == 20
both = env["sign.oca.template"].search([("name", "=", "Two parts")])
assert document(both).file_size > lease.env["ir.attachment"].browse(7003).file_size
kinds = [(i.field_id.field_type, i.page, i.pan_group) for i in both.item_ids]
assert sorted(kinds, key=str) == sorted([
    ("signature", 1, False), ("text", 3, False), ("pan_radio", 1, "radio-5"),
    ("pan_radio", 1, "radio-5"), ("text", 1, False), ("pan_initial", 1, False),
], key=str), kinds  # fmt: skip
assert any("a choice without choices" in n for n in said), said  # a button on its own
assert lease.pan_redirect_url == "https://example.com/thanks" and not both.pan_redirect_url
assert any("a page without https" in n for n in said), said
asks = {r.name: r.pan_extra_auth for r in lease.item_ids.role_id}
if "sms" in dict(env["sign.oca.role"]._fields["pan_extra_auth"].selection):
    assert asks == {"Customer": False, "Landlord": "sms"}, asks
else:
    assert not any(asks.values()) and any("extra step that is not here" in n for n in said), said
assert wait.pan_cc_ids.ids == [9010] and not env["mail.mail"].search([])
assert File.browse(7003).res_model == "res.partner"

# who sees what
lee = env["res.users"].browse(9003)
assert rowan.has_group("sign_oca.sign_oca_group_user")
assert not rowan.has_group("sign_oca.sign_oca_group_manager")
assert sky.has_group("sign_oca.sign_oca_group_admin")
assert not lee.has_group("sign_oca.sign_oca_group_user")
assert not Request.with_user(lee).search([])
assert done.with_user(rowan).read(["state", "pan_signed_attachment_id"])
assert set(Request.with_user(rowan).search([]).ids) == {done.id, wait.id}
assert len(Request.with_user(sky).search([])) == 4
assert env["sign.oca.template"].with_user(rowan).search([]) == lease
assert env["sign.oca.template"].with_user(sky).search([]) == lease | both

# nothing went out, and the reminders have nothing to say
Request._cron_pan_sign_reminders()
assert not env["mail.mail"].search([]) and wait.state == "1_draft"
# and work goes on: send the waiting one, sign it
wait.signer_ids.role_id.pan_extra_auth = False  # a code by SMS needs a phone number
wait.with_user(rowan).action_send()
assert wait.state == "0_sent" and env["mail.mail"].search_count([]) == 2
for signer in wait.signer_ids:
    items = {
        k: dict(v, value="Kim")
        for k, v in json.loads(json.dumps(wait.signatory_data)).items()
        if v["role_id"] == signer.role_id.id and v["field_type"] == "text"
    }
    if signer.role_id.name == "Landlord":
        signer.with_user(sky).sudo().action_sign(items)
assert len(wait.signer_ids.filtered("signed_on")) == 1
env.cr.rollback()
