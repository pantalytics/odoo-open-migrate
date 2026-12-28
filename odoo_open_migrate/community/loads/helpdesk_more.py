"""What Open Helpdesk has beside OCA's, after helpdesk.py.

    who gets a ticket by its tag    pan.helpdesk.team.tag, one line per tag and its members
    a stage that sent a text        pan_sms_template_id, with the customer's own text
    the website form of a team      on, with the app's own form: the page itself is Enterprise's
    refunds, returns, repairs,      the switches of a team, and `pan_ticket_id` on what was made
    coupons                         from a ticket
    working hours of a ticket       counted by the app from the messages and stages

Which column pointed to a ticket, and what a switch was called, is asked of the backup itself.
"""

import json

from odoo.exceptions import UserError
from odoo.tools import mute_logger

TICKET, TEAM = "helpdesk.ticket", "helpdesk.ticket.team"
DONE = "helpdesk.more"
env = env(context={**env.context, "active_test": False, "tracking_disable": True}, su=True)
cr = env.cr


def map_of(model):
    cr.execute(f"SELECT old, new FROM {kept.SCHEMA}.moved WHERE model = %s", (model,))
    return dict(cr.fetchall())


def by_tag():
    """The lines of members per tag, of the teams that assigned that way."""
    wanted = {
        r["id"]: teams[r["id"]] for r in kept.rows("helpdesk_team")
        if r.get("auto_assignment") and r.get("assign_method") == "tags" and r["id"] in teams
    }  # fmt: skip
    if not wanted:
        return
    cr.execute(
        f"SELECT f.model FROM {kept.SCHEMA}.fields f JOIN {kept.SCHEMA}.tables t "
        "ON t.model = f.model AND t.kind = 'table' WHERE f.model NOT IN "
        "('helpdesk.ticket', 'helpdesk.sla', 'helpdesk.team') GROUP BY f.model "
        "HAVING bool_or(f.ttype = 'many2one' AND f.relation = 'helpdesk.team') "
        "AND bool_or(f.relation = 'helpdesk.tag') AND bool_or(f.relation = 'res.users' "
        "AND f.ttype = 'many2many')"
    )
    models, lines = [m for (m,) in cr.fetchall()], 0
    tags = map_of("helpdesk.tag")
    if len(models) == 1:
        table = models[0].replace(".", "_")
        team_of = kept.pointing(table, "helpdesk.team", "team_id")
        tag_of = kept.pointing(table, "helpdesk.tag", "tag_id")
        tags_of, users_of = kept.many(models[0], "helpdesk.tag"), kept.many(models[0], "res.users")
        there = kept.alive("res.users", {u for some in users_of.values() for u in some})
        done = []
        for row in kept.rows(table):
            old = tags_of.get(row["id"]) or ([row[tag_of]] if tag_of and row[tag_of] else [])
            some = [tags[t] for t in old if t in tags]
            users = [u for u in users_of.get(row["id"], []) if u in there]
            if team_of and row[team_of] in wanted and some and users:
                env["pan.helpdesk.team.tag"].create({
                    "team_id": wanted[row[team_of]], "tag_ids": [(6, 0, some)],
                    "user_ids": [(6, 0, users)],
                })  # fmt: skip
                done.append(row["id"])
        kept.carried(table, done)
        lines = len(done)
    if lines:
        env[TEAM].browse(wanted.values()).write({"pan_assign_method": "tags"})
    else:
        kept.note("A team assigned tickets by tag: choose the members per tag on the team.")


def text_messages():
    if "pan_sms_template_id" not in env["helpdesk.ticket.stage"]._fields:
        return
    column = kept.pointing("helpdesk_stage", "sms.template", "sms_template_id")
    texts = {r["id"]: r for r in kept.rows("sms_template")}
    last = env[TICKET].search([], order="id DESC", limit=1)
    for row in kept.rows("helpdesk_stage") if column else ():
        if not row[column] or row["id"] not in stages:
            continue
        old = texts.get(row[column])
        try:
            with cr.savepoint(), mute_logger("odoo.addons.mail.models"):
                said = json.dumps(old["body"]).replace("object.ticket_ref", "object.number")
                sms = env["sms.template"].create({
                    "name": kept.text(old["name"]), "body": kept.text(json.loads(said)),
                    "model_id": env["ir.model"]._get_id(TICKET),
                })  # fmt: skip
                kept.translate(sms, "body", json.loads(said))
                sms._render_field("body", last.ids)
        except Exception:  # no text in the backup, or one that asks for what is not here
            kept.note("A stage sent a text message that does not work here: choose one on it.")
        else:
            env["helpdesk.ticket.stage"].browse(stages[row["id"]]).pan_sms_template_id = sms
            kept.carried("sms_template", [old["id"]])


def switches():
    """The switches of a team by the name the documentation has for them."""
    Team, shape = env[TEAM], Shape("helpdesk_team", "Helpdesk: a team")
    asked = {"Refunds": "pan_use_refunds", "Returns": "pan_use_returns",
             "Repairs": "pan_use_repairs", "Coupons": "pan_use_coupons"}  # fmt: skip
    columns = {
        ours: shape.column("boolean", label)
        for label, ours in asked.items() if ours in Team._fields
    }  # fmt: skip
    opened = 0
    for row in kept.rows("helpdesk_team"):
        team = Team.browse(teams.get(row["id"], []))
        values = {ours: bool(row[theirs]) for ours, theirs in columns.items() if theirs}
        form = row.get("use_website_helpdesk_form") and row.get("is_published")
        if team and values:
            team.write(values)
        if team and form and "is_published" in Team._fields:
            site = next(iter(kept.alive("website", {row.get("website_id")})), False)
            try:
                with cr.savepoint():  # the app refuses it for a team that is not for customers
                    team.write({"is_published": True, "website_id": site})
                    env.flush_all()
                opened += 1
            except UserError:
                env.invalidate_all()
                kept.note("A team that is not for customers had a website form. It is off.")
    if opened:
        kept.note(f"{opened} helpdesk teams have their form on the website again. It is the form "
                  "of the app: look at its questions, and at the menu of the website.")  # fmt: skip


def documents():
    """What was made from a ticket still says so."""
    for model in ("account.move", "stock.picking", "repair.order", "loyalty.card"):
        if model not in env or "pan_ticket_id" not in env[model]._fields:
            continue
        table = env[model]._table
        column = kept.pointing(table, TICKET, "helpdesk_ticket_id")
        if column:
            pairs = {r["id"]: r[column] for r in kept.rows(table) if r[column]}
        else:
            pairs = {i: t for t, some in sorted(kept.many(TICKET, model).items()) for i in some}
        pairs = {i: tickets[t] for i, t in pairs.items() if t in tickets}
        cr.execute(
            f"UPDATE {table} d SET pan_ticket_id = v.ticket "
            "FROM unnest(%s::int[], %s::int[]) AS v(id, ticket) WHERE v.id = d.id RETURNING d.id",
            (list(pairs), list(pairs.values())),
        )
        if column:
            kept.carried(table, [i for (i,) in cr.fetchall()])
    env.invalidate_all()


cr.execute(f"SELECT 1 FROM {kept.SCHEMA}.carried WHERE name = %s", (DONE,))
if not cr.fetchall():
    teams, stages = map_of("helpdesk.team"), map_of("helpdesk.stage")
    tickets = map_of(TICKET)
    by_tag()
    text_messages()
    switches()
    documents()
    if tickets:
        env[TICKET]._pan_fill_times()
    kept.carried(DONE, [1])
