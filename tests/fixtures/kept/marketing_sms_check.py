from unittest.mock import patch

from odoo.addons.sms.tools.sms_api import SmsApi

env.cr.execute("SELECT model, old, new FROM oom_enterprise.moved")
now = {(model.removeprefix("marketing."), old): new for model, old, new in env.cr.fetchall()}
Step, Did = env["automation.configuration.step"], env["automation.record.step"]
campaign = env["automation.configuration"].browse(now["campaign", 1])
step = {i: Step.browse(now["activity", i]) for i in range(11, 15)}
did = {old: Did.browse(new) for (m, old), new in now.items() if m == "trace"}

assert [step[i].step_type for i in step] == ["sms", "sms", "action", "action"]
assert [step[i].trigger_type for i in step] == [
    "start",
    "sms_click",
    "sms_not_clicked",
    "sms_bounce",
]
assert step[11].pan_mailing_id.id == 901 and step[11].pan_mailing_id.body_plaintext == "Hello there"
assert step[11].pan_mailing_id.mailing_type == "sms"
figures = ("sent", "clicked", "bounced", "failed")
assert [step[11][f"pan_{f}_count"] for f in figures] == [3, 1, 1, 0], [
    step[11][f"pan_{f}_count"] for f in figures
]
assert did[1012].state == "scheduled" and not did[1012].scheduled_date

texts = []


def contact(_api, _endpoint, params, timeout=15):
    out = []
    for message in params["messages"]:
        for number in message["numbers"]:
            texts.append((number["number"], message["content"]))
            out.append({"uuid": number["uuid"], "state": "success", "credit": 1})
    return out


env.cr.commit()
with patch.object(SmsApi, "_contact_iap", contact):
    campaign.with_user(2).start_automation()
    for _ in range(3):
        env["automation.configuration"].cron_automation()
        Did._cron_automation_steps()
hello = sorted(number[-4:] for number, text in texts if "Hello there" in text)
assert hello == ["9204", "9205"], texts  # who was planned, and who is new
assert [number[-4:] for number, text in texts if "You clicked" in text] == ["9201"], texts
print("OOM texts", len(texts))
