"""The screens' choices, rendered in node with a stand-in DOM (tests/screens_harness.js)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
HARNESS = Path(__file__).parent / "screens_harness.js"
HOPS = ["16.0 to 17.0", "17.0 to 18.0", "18.0 to 19.0"]

pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")


def render(*jobs, ui=None) -> list[dict]:
    data = json.dumps({"ui": ui or {}, "jobs": list(jobs)})
    done = subprocess.run(
        [NODE, str(HARNESS)], input=data, capture_output=True, text=True, timeout=30, check=True
    )
    return json.loads(done.stdout)


def job(state="failed", reason="", retryable=False, runs=0, **more) -> dict:
    data = {
        "id": "j1", "filename": "acme.zip", "source": "16.0", "edition": "community",
        "target": "19.0", "modules": 3, "state": state, "hops": HOPS, "hop": HOPS[0],
        "done_hops": [], "apps": [], "tries": {}, "chat": [], "ai": False, "proposal": None,
        "retryable": retryable,
        "report": {"hops": [{"hop": HOPS[0], "ok": False, "seconds": 1, "log": "x"}] * runs},
        "error": {"reason": reason, "detail": "it broke", "hop": HOPS[0], "log_tail": "TAIL"}
        if reason else None,
    }  # fmt: skip
    return data | more


def test_try_again_follows_the_servers_retryable():
    shown = render(job(reason="image_pull_failed", retryable=True))[0]
    assert "Try again" in shown["buttons"]
    shown = render(job(reason="worker_restarted", retryable=False))[0]
    assert "Try again" not in shown["buttons"]


def test_a_paused_job_offers_try_again_beside_a_fix_and_without_one():
    fix = {"id": "f1", "hop": HOPS[0], "when": "pre", "kind": "sql", "body": "x", "why": "y"}
    paused = {"state": "needs_fix", "reason": "hop_failed", "runs": 1, "retryable": True}
    alone, beside = render(job(**paused), job(**paused, proposal=fix))
    assert "Try again" in alone["buttons"]
    assert beside["buttons"].index("Apply fix") < beside["buttons"].index("Try again")
    looking = job(**paused, ai=True)
    looking["report"]["agent"] = {"busy": True}
    assert "Try again" not in render(looking)[0]["buttons"]


def test_a_refused_zip_of_other_data_has_a_title_of_its_own():
    shown = render(job(reason="left_behind_refused", hop="Community to open apps"))[0]
    assert "The other data could not be saved" in shown["text"]


def test_no_log_to_download_before_a_hop_ran_only_the_errors_lines():
    shown = render(job(reason="pack_failed"))[0]
    assert not [a for a in shown["links"] if a["text"] == "Download log"]
    assert "TAIL" in shown["text"]
    shown = render(job(reason="pack_failed", runs=1))[0]
    link = next(a for a in shown["links"] if a["text"] == "Download log")
    assert link["href"] == "/api/jobs/j1/log?lines=2000"


def test_the_log_fold_shows_the_newest_run_of_the_hop():
    first = job(state="needs_fix", reason="hop_failed", runs=1)
    again = job(state="needs_fix", reason="hop_failed", runs=2)
    one, two = render(first, again, ui={"folds": {"log": True}})
    assert "LOG 1" in one["text"]
    assert "LOG 2" in two["text"] and "LOG 1" not in two["text"]


def test_what_needs_attention_is_named_with_the_broken_first():
    look = {"what": 'View "Mine"', "where": "Views", "detail": "Switched off.", "stops": False}
    stop = {"what": 'Automation rule "Call"', "where": "Rules", "detail": "Gone.", "stops": True}
    checks = [
        {"n": 9, "name": "Every screen opens", "ok": True, "detail": "", "attention": [look]},
        {"n": 14, "name": "Automations", "ok": False, "detail": "x", "attention": [stop]},
    ]
    shown = render(job(state="needs_review", report={"checks": checks}))[0]["text"]
    assert "2 things need attention" in shown
    assert (
        shown.index("Does not work") < shown.index('View "Mine"') < shown.index("Needs attention")
    )
    assert "Where: Rules." in shown
    checks = [checks[0] | {"attention": []}]
    none = render(job(state="done", report={"checks": checks}))[0]["text"]
    assert "attention" not in none


def test_a_tax_in_another_box_stands_above_the_download_and_not_among_the_rest():
    tax = {
        "what": "1 tax goes to another box of the VAT return", "where": "Taxes", "stops": False,
        "detail": "New entries land in the new box.", "first": True,
        "list": ["21% ST O: box 1c, now box 1a"],
    }  # fmt: skip
    rest = {"what": 'View "Mine"', "where": "Views", "detail": "Off.", "stops": False}
    check = {"n": 13, "name": "Values", "ok": True, "detail": "", "attention": [rest, tax]}
    shown = render(job(state="done", report={"checks": [check]}))[0]["text"]
    assert shown.index("box 1c, now box 1a") < shown.index("What is it for?")
    assert "1 thing needs attention" in shown and shown.count("another box") == 1


def test_a_check_that_did_not_finish_is_not_a_check_that_was_not_run():
    checks = [
        {"n": 1, "name": "Trial balance", "ok": True, "detail": ""},
        {"n": 6, "name": "Users", "ok": None, "detail": "check_timeout"},
        {"n": 7, "name": "Stock", "ok": None, "detail": "check_failed"},
        {"n": 9, "name": "Every view renders", "ok": None, "detail": "not run in v1"},
    ]
    shown = render(job(state="done", report={"checks": checks}))[0]["text"]
    assert "1 of 4 checks passed, 2 not finished, 1 not run" in shown
    assert "Stopped on an error, so this was not compared" in shown
    assert "Took too long to finish" in shown and "Not finished" in shown
    assert "not run in v1" not in shown.lower()


def test_the_ai_rate_limited_has_its_own_words():
    agent = {"busy": False, "reason": "ai_rate_limited", "detail": "the AI is busy"}
    shown = render(job(state="needs_fix", reason="hop_failed", ai=True, report={"agent": agent}))
    assert "The AI is busy right now, so there is no fix yet." in shown[0]["text"]


def recent(**more) -> dict:
    return (
        job(state="needs_fix", reason="hop_failed", created_at="2026-12-21T10:02:00+00:00") | more
    )


def test_recent_upgrades_say_when_and_offer_remove_except_while_running():
    rows = [recent(id="a"), recent(id="b", state="running"), recent(id="c", state="done")]
    shown = render(None, ui={"recent": rows})[0]
    assert shown["screen"] == "start"
    assert shown["buttons"].count("Remove") == 2  # not for the running one
    assert "21 Dec" in shown["text"] or "today" in shown["text"]
    assert "Stopped" in shown["text"] and "Paused" not in shown["text"]  # no AI, no proposal
    asking = render(None, ui={"recent": rows, "removing": "a"})[0]
    assert "Remove for good" in asking["buttons"] and "Keep" in asking["buttons"]


def test_the_backup_card_offers_another_backup():
    for state in ("uploaded", "needs_code"):
        apps = [
            {
                "module": "x_theme",
                "kind": "other",
                "state": "needs_code",
                "source": "",
                "detail": "",
            }
        ]
        shown = render(job(state=state, apps=apps, targets=["19.0"]), ui={"menu": "change-target"})
        assert "Choose another backup" in shown[0]["buttons"], state


def test_code_reset_by_another_version_is_said_in_one_line():
    apps = [
        {"module": "x_quote", "kind": "other", "state": "needs_code", "source": "", "detail": ""}
    ]
    reset = {"code_reset": {"target": "19.0", "modules": ["x_quote"]}}
    shown = render(job(state="needs_code", target="18.0", apps=apps, targets=[], report=reset))
    assert "Your app code was for Odoo 19; add it again for Odoo 18." in shown[0]["text"]


def test_get_help_only_with_a_support_link():
    stopped = job(state="needs_fix", reason="hop_failed", runs=1)
    assert "Get help" not in [a["text"] for a in render(stopped)[0]["links"]]
    links = render(stopped, ui={"support": "https://help.example.com"})[0]["links"]
    assert {"text": "Get help", "href": "https://help.example.com"} in links
    assert links[0]["text"] == "Download log"  # still the main action


def test_done_says_how_to_restore():
    shown = render(job(state="done", report={"checks": []}))[0]["text"]
    assert "How to restore it" in shown and "Upload backup" in shown


def test_a_file_name_is_never_capitalised():
    shown = render(
        job(
            reason="pack_failed",
            **{"error": {"reason": "x", "detail": "notes.zip is odd", "hop": ""}},
        )
    )
    assert "notes.zip is odd." in shown[0]["text"]


def test_while_the_server_checks_an_upload_there_is_nothing_to_cancel():
    up = {"name": "acme.zip", "sent": 50, "total": 100}
    sending = render(None, ui={"upload": up})[0]
    assert "Cancel upload" in sending["buttons"]
    checking = render(None, ui={"upload": up | {"checking": True}})[0]
    assert "Checking your backup..." in checking["text"]
    assert "Cancel upload" not in checking["buttons"]


def test_the_start_page_says_how_to_make_a_backup_with_and_without_a_bucket():
    for bucket in (False, True):
        shown = render(None, ui={"bucket": bucket})[0]
        assert "How to create a backup" in shown["buttons"], bucket


def test_how_to_make_a_backup_names_three_hosts_and_links_their_guides():
    data = json.dumps({"call": "backupHelpBody('odoosh', () => {})", "jobs": []})
    done = subprocess.run(
        [NODE, str(HARNESS)], input=data, capture_output=True, text=True, timeout=30, check=True
    )
    shown = json.loads(done.stdout)[0]
    assert shown["buttons"] == ["Odoo.sh", "Odoo Online", "Cloudpepper"]
    assert shown["hidden"] == 2  # one panel shows, the other two wait behind their tab
    links = {a["text"]: a["href"] for a in shown["links"]}
    assert links["Cloudpepper's guide"].startswith("https://docs.cloudpepper.io/")
    hrefs = [a["href"] for a in shown["links"] if a["text"] == "Odoo's guide"]
    assert len(hrefs) == 2 and all(
        h.startswith("https://www.odoo.com/documentation/") for h in hrefs
    )
    assert "Download Options" in shown["text"] and "Download Backup" in shown["text"]
    assert "filestore" in shown["text"] and "\u2014" not in shown["text"]


def test_a_ready_job_starts_without_a_box():
    apps = [{"module": "x_theme", "kind": "other", "state": "left_out", "source": "", "detail": ""}]
    shown = render(job(state="ready", targets=["19.0"], apps=apps))[0]
    assert "Start upgrade" in shown["buttons"] and "Start upgrade" not in shown["disabled"]
    assert "I have the right" not in shown["text"]
    plain = render(job(state="ready", targets=["19.0"]))[0]  # no apps: the version menu starts it
    assert "Upgrade to Odoo\xa019" in plain["buttons"] and not plain["disabled"]


def test_while_the_backup_is_checked_nothing_starts():
    shown = render(job(state="ready", targets=["19.0"], checking=True))[0]
    assert "Checking your backup" in shown["text"] and "Start upgrade" in shown["disabled"]
    shown = render(job(state="uploaded", targets=["19.0"], checking=True))[0]
    assert "Checking your backup" in shown["text"]


def test_a_done_or_failed_job_says_when_it_is_removed():
    at = "2026-12-29T10:00:00+00:00"
    done, failed, fix = render(
        job(state="done", report={"checks": []}, delete_at=at),
        job(reason="pack_failed", delete_at=at),
        job(state="needs_fix", reason="hop_failed", delete_at=at),
    )
    assert "Removed on 29 Dec." in done["text"]
    assert "Removed on 29 Dec." in failed["text"]
    assert "Removed on" not in fix["text"]


def test_a_backup_on_the_newest_version_is_not_called_an_upgrade():
    same = {"source": "19.0", "hops": ["Same version"], "hop": "Same version", "targets": ["19.0"]}
    gone = [{"module": "x_a", "kind": "other", "state": "left_out", "source": "", "detail": ""}]
    picked, apps, running, done = render(
        job(state="uploaded", **same),
        job(state="ready", apps=gone, **same),
        job(state="running", step=[1, 1], **same),
        job(state="done", **same | {"report": {"checks": []}}),
    )
    assert "Continue with Odoo\xa019" in picked["buttons"]
    assert "Start" in apps["buttons"] and "Ready to start" in apps["text"]
    assert "Odoo 19 Community" in apps["text"].replace("\xa0", " ")
    assert "Loading the database" in running["text"] and "Checking your Odoo" in running["text"]
    for shown in (picked, apps, running):
        body = shown["text"].replace("Upgrade your Odoo", "")
        assert "pgrad" not in body.replace("Left out of the upgrade", ""), shown["screen"]
    assert "19 is ready" in done["text"]


def test_an_upload_that_waits_for_the_connection_says_so():
    def upload(**more):
        up = {"name": "acme.zip", "sent": 5 * 2**20, "total": 10 * 2**20, **more}
        data = json.dumps({"ui": {"upload": up}, "call": "screenUpload()", "jobs": []})
        done = subprocess.run(
            [NODE, str(HARNESS)], input=data, capture_output=True, text=True, timeout=30, check=True
        )
        return json.loads(done.stdout)[0]

    assert " of " in upload()["text"]
    waiting = upload(waiting=True)
    assert "Connection lost. Trying again..." in waiting["text"] and " of " not in waiting["text"]
    assert "Cancel upload" in waiting["buttons"]


# -- the done screen: test copy or go live, and a check that failed --------------------------

LIVE = {
    "starts": {"mail_servers": 1, "scheduled_actions": 12, "payment_providers": 2, "webhooks": 0},
    "was_test_copy": False,
}


def finished(state="done", problems=(), live=None, **more) -> dict:
    report = {"checks": [], "result": {"test": {}, "live": LIVE | (live or {})}}
    return job(state=state, report=report, problems=list(problems), **more)


def test_the_done_screen_asks_test_copy_or_go_live_and_test_is_the_default():
    shown = render(finished())[0]
    assert "Test copy" in shown["text"] and "Go live" in shown["text"]
    assert "Mail, scheduled actions, payments and webhooks are off" in shown["text"]
    assert "Download test copy" in shown["buttons"]
    live = render(finished(), ui={"mode": "live"})[0]
    assert "Download to go live" in live["buttons"]


def test_going_live_says_what_starts_again():
    text = render(finished())[0]["text"]
    assert "1 mail server, 12 scheduled actions and 2 payment providers" in text
    assert "webhooks." not in text.partition("starts again")[2]
    text = render(finished(live={"was_test_copy": True}))[0]["text"]
    assert "Your backup was a test copy already" in text
    text = render(finished(live={"starts": {}}))[0]["text"]
    assert "Nothing was on, so nothing starts again" in text


def test_a_failed_check_is_in_the_title_the_icon_and_the_first_line():
    bad = {"n": 2, "name": "Trial balance", "detail": "2 months differ", "failed": True}
    slow = {"n": 5, "name": "Attachments", "detail": "check_timeout", "failed": False}
    failed, unsure = render(finished("needs_review", [bad, slow]), finished("needs_review", [slow]))
    for shown in (failed, unsure):
        assert shown["screen"] == "done"
        assert "is ready" not in shown["text"] and "Check your Odoo" in shown["text"]
        assert "ico-ok" not in shown["icons"]
    assert "1 check failed: Trial balance" in failed["text"] and "ico-bad" in failed["icons"]
    assert "Not checked to the end: Attachments" in unsure["text"]
    assert "ico-ok" in render(finished())[0]["icons"]


# -- a fix says what it does -----------------------------------------------------------------


def paused(**fix) -> dict:
    base = {"id": "f1", "hop": HOPS[0], "when": "pre", "kind": "sql", "body": "x", "why": "y"}
    fix = base | fix
    return job(state="needs_fix", reason="hop_failed", ai=True, proposal=fix)


def test_a_fix_shows_its_kind_its_effect_and_what_runs():
    effect = "Uninstalls sale, and every app that needs it, and deletes their data."
    shown = render(paused(kind="uninstall", body="sale", effect=effect, runs="THE SCRIPT"))[0]
    assert effect in shown["text"] and "THE SCRIPT" in shown["text"]
    assert "Odoo's own uninstall of an app, run before this step." in shown["text"]


def test_a_long_blank_stretch_in_a_fix_is_named():
    down = render(paused(effect="e", runs="UPDATE a;" + "\n" * 60 + "DELETE FROM b"))[0]["text"]
    assert "[59 blank lines]" in down and "DELETE FROM b" in down
    right = render(paused(effect="e", runs="UPDATE a;" + " " * 300 + "DELETE FROM b"))[0]["text"]
    assert "[300 spaces]" in right and "DELETE FROM b" in right


def test_leaving_an_app_out_says_that_its_data_goes():
    apps = [{"module": "x_a", "kind": "other", "state": "needs_code", "source": "", "detail": ""}]
    shown = render(job(state="needs_code", targets=["19.0"], apps=apps), ui={"menu": "app-x_a"})
    assert "Leave out this app Deletes its data" in shown[0]["text"]
