"""The two results of a run, started for real beside something that listens.

A Community 19.0 database with a mail server, a waiting mail with and without that server, an
incoming mail server, an enabled payment provider with its key, and an automation that calls a
webhook goes through a job. Both results are restored again, on a network with a listener for
SMTP, IMAP and HTTP, and in both everything that can start is started by hand: every scheduled
action, the mails, the automation, the webhook. From the test copy nothing may arrive, and no
name outside may even be looked up; from the one to go live with all three must arrive, which
is what shows that the listener works.

    OOM_DOCKER=1 pytest -m docker -s tests/integration/test_docker_testcopy.py
"""

import json
import os
import secrets
import shutil
import time

import pytest

from odoo_open_migrate.job import JobStore
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.runner.docker import DockerRunner
from odoo_open_migrate.runner.dockerbase import DATA

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="set OOM_DOCKER=1 to run"),
]

SEED = """\
partner = env.ref('base.model_res_partner')
server = env['ir.mail_server'].create({'name': 'Mail', 'smtp_host': 'sink', 'smtp_port': 2525,
    'smtp_user': 'post', 'smtp_pass': 'secret-smtp'})
env['fetchmail.server'].create({'name': 'In', 'server': 'sink', 'port': 1143, 'is_ssl': False,
    'server_type': 'imap', 'user': 'post', 'password': 'secret-imap', 'state': 'done'})
for more in ({}, {'mail_server_id': server.id}):
    env['mail.mail'].create({'subject': 'Waiting', 'email_from': 'a@example.com',
        'email_to': 'b@example.com', 'body_html': 'x', 'auto_delete': False, **more})
hook = {'name': 'Hook', 'model_id': partner.id, 'state': 'webhook',
    'webhook_url': 'http://sink:8080/hook'}
env['ir.actions.server'].create(hook)
rule = env['base.automation'].create({'name': 'Rule', 'model_id': partner.id,
    'trigger': 'on_create_or_write'})
env['ir.actions.server'].create({**hook, 'name': 'Rule hook', 'base_automation_id': rule.id,
    'usage': 'base_automation'})
env['payment.provider'].search([('code', '=', 'stripe')], limit=1).write({'state': 'enabled',
    'is_published': True, 'stripe_publishable_key': 'pk', 'stripe_secret_key': 'secret-pay'})
env.cr.commit()
print('OOM seeded')
"""

# Everything that can start, by hand; every name that is looked up is written down.
START = """\
import socket
real = socket.getaddrinfo
def asked(host, *a, **k):
    print('OOM looks up', host, flush=True)
    return real(host, *a, **k)
socket.getaddrinfo = asked
socket.setdefaulttimeout(15)
def attempt(what, run):
    try:
        run(); env.cr.commit(); said = 'ran'
    except Exception as exc:
        env.cr.rollback(); said = type(exc).__name__ + ' ' + str(exc)[:120].replace('\\n', ' ')
    print('OOM did', what, '|', said, flush=True)
mails = env['mail.mail'].search([('subject', '=', 'Waiting')])
print('OOM mails', len(mails))
for mail in mails:
    attempt('mail', mail.send)
def fresh():
    env['mail.mail'].create({'subject': 'New', 'email_from': 'a@example.com',
        'email_to': 'b@example.com', 'body_html': 'x'}).send(raise_exception=True)
attempt('new mail', fresh)
attempt('automation', lambda: env['res.partner'].create({'name': 'Test Customer BV'}))
partner = env['res.partner'].search([], limit=1)
for action in env['ir.actions.server'].search([('state', '=', 'webhook')]):
    ctx = {'active_model': 'res.partner', 'active_id': partner.id, 'active_ids': partner.ids}
    attempt('webhook', action.with_context(**ctx).run)
for box in env['fetchmail.server'].with_context(active_test=False).search([]):
    attempt('incoming mail', box.fetch_mail)
for cron in env['ir.cron'].with_context(active_test=False).search([], order='id'):
    attempt('cron ' + cron.cron_name, cron.method_direct_trigger)
print('OOM finished')
"""

LISTEN = """\
import socket, threading
HELLO = {2525: b'220 sink ESMTP\\r\\n', 1143: b'* OK sink\\r\\n', 8080: b''}
def serve(port):
    s = socket.create_server(('', port))
    while True:
        c, _ = s.accept()
        print('CAME', port, flush=True)
        threading.Thread(target=talk, args=(c, port), daemon=True).start()
def talk(c, port):
    c.settimeout(20)
    data = False
    try:
        c.sendall(HELLO[port])
        while line := c.recv(65536):
            if port == 8080:
                c.sendall(b'HTTP/1.1 200 OK\\r\\nContent-Length: 2\\r\\n\\r\\nok'); return
            if port == 1143:
                c.sendall(line.split()[0] + b' NO no\\r\\n'); continue
            word = line[:4].upper()
            if word == b'DATA': data = True; c.sendall(b'354 go\\r\\n'); continue
            if data:
                if line.endswith(b'\\r\\n.\\r\\n'):
                    data = False; print('MAIL', flush=True); c.sendall(b'250 ok\\r\\n')
                continue
            if word == b'EHLO': c.sendall(b'250-sink\\r\\n250 AUTH PLAIN LOGIN\\r\\n'); continue
            c.sendall(b'235 ok\\r\\n' if word == b'AUTH' else b'250 ok\\r\\n')
    except OSError:
        pass
    finally:
        c.close()
for port in HELLO:
    threading.Thread(target=serve, args=(port,)).start()
"""

FETCH = """\
import time, urllib.request
for _ in range(90):
    try:
        print(urllib.request.urlopen('http://127.0.0.1:8069/web/login', timeout=60).read().decode())
        break
    except OSError:
        time.sleep(1)
"""


def make_backup(runner, folder, out):
    job = folder / f"seed{secrets.token_hex(3)}"
    try:
        apps = ["sale_management", "crm", "base_automation", "payment_stripe", "website_sale"]
        runner.make_demo(job, "19.0", apps)
        with (job / "logs" / "seed.log").open("w") as fh:
            args = ["shell", *runner.db_args(job), "--no-http"]
            image = runner.image("odoo:19.0")
            assert runner.odoo(job, image, args, fh, input=SEED) == 0
        assert "OOM seeded" in (job / "logs" / "seed.log").read_text()
        runner.pack(job, out, "19.0")
    finally:
        runner.cleanup(job)
        shutil.rmtree(job, ignore_errors=True)


def started(runner, folder, result):
    """What arrived and what was looked up when all of `result` is started by hand."""
    job = folder / f"copy{secrets.token_hex(3)}"
    job.mkdir()
    names = runner.names(job)
    sink, web = names["net"] + "-sink", names["net"] + "-web"
    image = runner.image("odoo:19.0")
    label = ("--label", names["label"], "--network", names["net"])
    try:
        runner.restore(job, result)
        on = json.loads((job / "active_before.json").read_text())  # before our restore's switch
        runner.reactivate(job)
        secret = {
            "smtp": "SELECT max(smtp_pass) AS v FROM ir_mail_server",
            "imap": "SELECT max(password) AS v FROM fetchmail_server",
            "pay": "SELECT max(stripe_secret_key) AS v FROM payment_provider",
        }
        secrets_in = {k: runner.query(job, "work", sql)[0]["v"] for k, sql in secret.items()}
        sql = "SELECT state, is_published FROM payment_provider WHERE state <> 'disabled'"
        providers = runner.query(job, "work", sql)
        runner.docker(
            *("run", "-d", "--name", sink, *label, "--network-alias", "sink"),
            *("--entrypoint", "python3", image, "-u", "-c", LISTEN),
        )
        with (job / "logs" / "start.log").open("w") as fh:
            args = ["shell", *runner.db_args(job), "--no-http"]
            assert runner.odoo(job, image, args, fh, input=START) == 0
        said = (job / "logs" / "start.log").read_text().splitlines()
        time.sleep(2)
        came = runner.docker("logs", sink).stdout.split("\n")
        runner.docker(
            *("run", "-d", "--name", web, *label, *("-v", f"{names['data']}:{DATA}")),
            *("--entrypoint", "/usr/bin/odoo", image, *runner.db_args(job)),
        )
        page = runner.docker("exec", web, "python3", "-c", FETCH, timeout=300).stdout
    finally:
        runner.docker("rm", "-f", "-v", sink, web, check=False)
        runner.cleanup(job)
        shutil.rmtree(job, ignore_errors=True)
    lines = [line.split("OOM ", 1)[1] for line in said if "OOM " in line]
    assert "finished" in lines
    ours = {names["db"], "sink", "localhost", "127.0.0.1"}
    looked = {x.removeprefix("looks up ") for x in lines if x.startswith("looks up")}
    return {
        "on": {k: len(v or []) for k, v in on.items()},
        "came": {p: came.count(f"CAME {p}") for p in (2525, 1143, 8080)},
        "mails": came.count("MAIL"),
        "outside": sorted(str(x) for x in looked - ours),
        "did": [x for x in lines if x.startswith("did")],
        "secrets": secrets_in,
        "providers": providers,
        "banner": "o_neutralize" in page or "neutralized" in page.lower(),
        "page": len(page),
    }


def test_nothing_leaves_a_test_copy_and_going_live_starts_it_all(tmp_path):
    runner = DockerRunner()
    source = tmp_path / "source.zip"
    make_backup(runner, tmp_path, source)
    p = Pipeline(JobStore(tmp_path / "jobs"), runner)
    with source.open("rb") as fh:
        job = p.upload("acme.zip", fh)
    p.set_target(job.id, "19.0")
    while p.view(job.id)["checking"]:
        time.sleep(1)
    p.start(job.id)
    job = p.wait(job.id, 3600)
    assert job.state == "done", (job.error, job.report.get("checks"))
    starts = job.report["result"]["live"]["starts"]
    print("--- starts", starts)
    assert starts["mail_servers"] == starts["incoming_mail"] == starts["payment_providers"] == 1
    assert starts["webhooks"] == 2 and starts["waiting_emails"] >= 2
    assert starts["scheduled_actions"] > 10

    live = started(runner, tmp_path, p.result(job.id, "live"))
    test = started(runner, tmp_path, p.result(job.id, "test"))
    for name, got in (("live", live), ("test", test)):
        print("---", name, {k: v for k, v in got.items() if k != "did"})
        print("\n".join(got["did"]))

    assert live["mails"] >= 3 and live["came"][1143] and live["came"][8080] >= 2
    assert live["secrets"] == {"smtp": "secret-smtp", "imap": "secret-imap", "pay": "secret-pay"}
    assert live["providers"] == [{"state": "enabled", "is_published": True}]
    assert live["on"]["ir_cron"] == starts["scheduled_actions"]
    assert live["page"] and not live["banner"]

    assert (test["came"], test["mails"]) == ({2525: 0, 1143: 0, 8080: 0}, 0)
    assert test["outside"] == ["invalid"] or test["outside"] == []  # Odoo's dummy mail server
    assert test["secrets"] == {"smtp": None, "imap": None, "pay": None}
    assert test["providers"] == [] and test["on"]["ir_cron"] == 1  # Odoo's own cleaning up
    assert test["banner"]
