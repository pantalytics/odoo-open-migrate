"""Enterprise Helpdesk into Open Helpdesk (`pan_helpdesk`, on OCA `helpdesk_mgmt`).

Both use the model name `helpdesk.ticket`; every other model has another name. What goes where:

    helpdesk_ticket            helpdesk.ticket: same id (when free), number, dates, authors, token
    helpdesk_team              helpdesk.ticket.team, with its members, email alias and properties
    helpdesk_stage             helpdesk.ticket.stage. A folded stage closes a ticket, as it did
    helpdesk_tag, .._type      helpdesk.ticket.tag, and .category (types: 16.0 and older)
    helpdesk_sla               helpdesk.sla: the priority and the customers become its filter
    helpdesk_sla_status        helpdesk.ticket.sla, with the deadline it had
    ticket sales order         the ticket's sales orders (OCA helpdesk_mgmt_sale)
    timesheets on tickets      account.analytic.line `ticket_id` (OCA helpdesk_mgmt_timesheet)
    chatter, files, ratings    the same rows, on the new record

Tickets go in with SQL: the id stays, 50.000 of them take a minute or two, and nothing fires
(no mail, no SLA recount, no assignment). An SLA missed before the move counts as announced, so
the SLA job does not put an activity on every old ticket. The setup `pan_helpdesk` comes with is
archived when no ticket uses it: the backup brings its own.

Not carried, each said in the report when the backup had it: assignment by tag, the mail
templates of stages (the app's own go in their place), team descriptions, website forms, and
every other field with a value this script does not know. The hours and counts are recounted.
"""

import re
from collections import Counter

from odoo import fields
from psycopg2.extras import Json, execute_values

TICKET = "helpdesk.ticket"
quiet = "tracking_disable mail_create_nosubscribe mail_create_nolog mail_notrack no_reset_password"
quiet += " mail_auto_subscribe_no_notify"
env = env(context={**env.context, "active_test": False, **dict.fromkeys(quiet.split(), True)})
cr = env.cr
COMPUTED = """sale_order_id assign_hours close_hours open_hours first_response_hours sla_reached
    avg_response_hours total_response_hours answered_customer_message_count sla_reached_late
    oldest_unanswered_customer_message_date rating_last_value sla_deadline sla_deadline_hours
    sla_fail sla_success commercial_partner_id total_hours_spent"""
WEBSITE = "website_menu_id website_form_view_id is_published is_seo_optimized seo_name"
NOW = fields.Datetime.now()


def links(table, left, right, mapping):
    """A kept many2many as {left id: [new right ids]}, without the ones that are gone.
    `mapping` is {old id: new id}, or the name of a model whose ids stayed."""
    pairs = kept.pairs(table, left, right)
    if isinstance(mapping, str):
        ids = kept.alive(mapping, {i for some in pairs.values() for i in some})
        mapping = {i: i for i in ids}
    return {k: [mapping[i] for i in some if i in mapping] for k, some in pairs.items()}


class Row(dict):
    """A kept row that remembers which fields were read, so the rest can be named."""

    read = set()  # noqa: RUF012

    def get(self, key, default=None):
        self.read.add(key)
        return super().get(key, default)


def leftover(rows, computed, label):
    """Name the fields that had a value and have no place here."""
    same = "id name message_main_attachment_id access_token create_uid write_uid create_date"
    known = Row.read | set(f"{same} write_date {computed}".split())
    count = Counter(k for r in rows for k, v in r.items() if v and k not in known)
    for name, n in sorted(count.items()):
        kept.note(f"{label}: the field {name} has no place here ({n} filled in).")
    Row.read.clear()


def insert(model, rows):
    """Rows straight into the model's table. Columns the rows leave out get Odoo's default."""
    Model, given = env[model], set().union(*rows)
    column = lambda f: f.store and f.column_type and f.type != "many2one"  # noqa: E731
    extra = [n for n, f in Model._fields.items() if column(f) and n not in {*given, "id"}]
    default = {n: v for n, v in Model.default_get(extra).items() if n in extra}
    default = {n: Model._fields[n].convert_to_column_insert(v, Model) for n, v in default.items()}
    columns = sorted(given) + sorted(default)
    names = ", ".join(f'"{c}"' for c in columns)
    values = [[row[c] if c in row else default.get(c) for c in columns] for row in rows]
    bulk(f'INSERT INTO "{Model._table}" ({names}) VALUES %s', values)


def link(field, pairs):
    """Rows of a many2many of the ticket: [(ticket id, other id)]."""
    f = env[TICKET]._fields[field]
    into = f'"{f.relation}" ("{f.column1}", "{f.column2}")'
    bulk(f"INSERT INTO {into} VALUES %s ON CONFLICT DO NOTHING", sorted(set(pairs)))


def bulk(sql, rows):
    if rows:
        execute_values(cr._obj, sql, rows, page_size=1000)


def recompute(model, names, ids):
    Model, ids = env[model], sorted(ids)
    for at in range(0, len(ids), 1000):
        for name in set(names) & set(Model._fields):
            env.add_to_compute(Model._fields[name], Model.browse(ids[at : at + 1000]))
        env.flush_all()
        env.invalidate_all()


def make_room():
    """Archive the setup the app installed, unless somebody works with it already."""
    if not env[TICKET].search_count([], limit=1):
        env["helpdesk.sla"].search([]).active = False
        env["helpdesk.ticket.team"].search([]).write({"active": False, "alias_name": False})
        env["helpdesk.ticket.stage"].search([]).active = False


def load_teams(rows):
    Team, out = env["helpdesk.ticket.team"], {}
    members = links("helpdesk_team_res_users_rel", "helpdesk_team_id", "res_users_id", "res.users")
    calendars = kept.alive("resource.calendar", {r.get("resource_calendar_id") for r in rows})
    projects = kept.alive("project.project", {r.get("project_id") for r in rows})
    alias = {r["id"]: r for r in kept.rows("mail_alias")}
    domains = kept.alive("mail.alias.domain", {a.get("alias_domain_id") for a in alias.values()})
    methods = {"randomly": "round_robin", "balanced": "balanced"}
    for row in rows:
        automatic = row.get("auto_assignment")
        portal = row.get("use_website_helpdesk_form") or row.get("privacy_visibility") == "portal"
        values = {
            "name": kept.text(row["name"]), "sequence": row.get("sequence") or 10,
            "active": row.get("active") is not False, "company_id": row.get("company_id"),
            "color": row.get("color") or 0, "user_ids": [(6, 0, members.get(row["id"], []))],
            "use_sla": bool(row.get("use_sla")), "show_in_portal": bool(portal),
            "pan_assign_method": methods.get(automatic and row.get("assign_method"), "manual"),
        }  # fmt: skip
        if row.get("resource_calendar_id") in calendars:
            values["resource_calendar_id"] = row["resource_calendar_id"]
        if "allow_timesheet" in Team._fields and row.get("use_helpdesk_timesheet"):
            values["allow_timesheet"] = True
            if row.get("project_id") in projects:
                values["default_project_id"] = row["project_id"]
        mail = alias.get(row.get("alias_id"), {})
        if row.get("use_alias") is not False and mail.get("alias_name"):
            values["alias_name"] = mail["alias_name"]
            values["alias_contact"] = mail.get("alias_contact") or "everyone"
            if mail.get("alias_domain_id") in domains:
                values["alias_domain_id"] = mail["alias_domain_id"]
        Here = Team.with_company(row.get("company_id"))
        try:
            with cr.savepoint():
                team = Here.create(values)
                env.flush_all()
        except Exception:
            team = Here.create({**values, "alias_name": False})
            kept.note("A team's email address was taken by something else: set it by hand.")
        kept.translate(team, "name", row["name"])
        out[row["id"]] = team.id
        if automatic and row.get("assign_method") not in methods:
            kept.note("A team assigned tickets by tag: assign them by hand, or in turn.")
        if row.get("use_alias") is not False and row.get("alias_id") and not mail:
            kept.note("The email addresses of the teams were not kept: set them again.")
        if row.get("use_rating"):
            kept.note("Customer ratings were on: choose a rating email on the stage that asks.")
    env.flush_all()
    properties = "UPDATE helpdesk_ticket_team SET ticket_properties = %s WHERE id = %s"
    for row in rows:
        if row.get("ticket_properties"):
            cr.execute(properties, (Json(row["ticket_properties"]), out[row["id"]]))
    env.invalidate_all()
    kept.stamp(Team.browse(list(out.values())), rows)
    return out


def load_stages(rows, teams, team_rows):
    Stage, out = env["helpdesk.ticket.stage"], {}
    of_stage = links("team_stage_rel", "helpdesk_stage_id", "helpdesk_team_id", teams)
    # SLAs compare the sequence of stages, so two may not share one.
    rows = sorted(rows, key=lambda r: (r.get("sequence") or 0, r["id"]))
    portal = {teams[r["id"]] for r in team_rows if r.get("allow_portal_ticket_closing")}
    first, first_closed = {}, {}
    for row in rows:
        row["closes"] = bool(row.get("fold") or row.get("is_close"))
        if row.get("active") is not False:
            for team in of_stage.get(row["id"], []):
                (first_closed if row["closes"] else first).setdefault(team, row["id"])
    may_close = {stage for team, stage in first_closed.items() if team in portal}
    for sequence, row in enumerate(rows, 1):
        template = "helpdesk_mgmt.changed_stage_template"
        if row["id"] in first.values():
            template = "pan_helpdesk.mail_template_ticket_received"
        elif row["closes"]:
            template = "helpdesk_mgmt.closed_ticket_template"
        template = row.get("template_id") and env.ref(template, raise_if_not_found=False)
        if template:
            kept.note("Stages that mailed the customer now use the app's own text: check it there.")
        stage = Stage.create({
            "name": kept.text(row["name"]), "description": kept.text(row.get("description")),
            "sequence": sequence, "active": row.get("active") is not False,
            "fold": bool(row.get("fold")), "closed": row["closes"],
            "unattended": row["id"] in first.values(), "close_from_portal": row["id"] in may_close,
            "mail_template_id": template and template.id, "company_id": False,
            "team_ids": [(6, 0, of_stage.get(row["id"], []))],
        })  # fmt: skip
        kept.translate(stage, "name", row["name"])
        out[row["id"]] = stage.id
    kept.stamp(Stage.browse(list(out.values())), rows)
    if any(r.get("sms_template_id") for r in rows):
        kept.note("A stage sent a text message: that is not set up here.")
    return out


def set_auto_close(team_rows, teams, stages):
    """Filled in but off: OCA counts from the last stage, so a fresh answer would not count."""
    Team = env["helpdesk.ticket.team"]
    table = "team_stage_auto_close_from_rel"
    froms = links(table, "helpdesk_team_id", "helpdesk_stage_id", stages)
    for row in team_rows:
        if row.get("auto_close_ticket"):
            Team.browse(teams[row["id"]]).write({
                "inactive_tickets_day_limit_warning": 0, "close_inactive_mail_template_id": False,
                "inactive_tickets_day_limit_closing": row.get("auto_close_day") or 7,
                "closing_ticket_stage": stages.get(row.get("to_stage_id")),
                "ticket_stage_ids": [(6, 0, froms.get(row["id"], []))],
            })  # fmt: skip
            kept.note("Closing inactive tickets is filled in on the team but switched off: it now "
                      "counts days since the last change of stage.")  # fmt: skip


def load_simple(table, model, extra=()):
    """Tags and types: a name, and a color where the model has one."""
    out, rows = {}, kept.rows(table)
    for row in rows:
        values = {f: row[f] for f in extra if row.get(f) is not None}
        record = env[model].create({"name": kept.text(row["name"]), "company_id": False, **values})
        kept.translate(record, "name", row["name"])
        out[row["id"]] = record.id
    kept.stamp(env[model].browse(list(out.values())), rows)
    return out


def load_slas(teams, stages, tags, types):
    Sla, out, rows = env["helpdesk.sla"], {}, kept.rows("helpdesk_sla")
    of = lambda table, col, ids: links(table, "helpdesk_sla_id", col, ids)  # noqa: E731
    skip = of("helpdesk_sla_helpdesk_stage_rel", "helpdesk_stage_id", stages)
    tag = of("helpdesk_sla_helpdesk_tag_rel", "helpdesk_tag_id", tags)
    kind = of("helpdesk_sla_helpdesk_ticket_type_rel", "helpdesk_ticket_type_id", types)
    who = of("helpdesk_sla_res_partner_rel", "res_partner_id", "res.partner")
    for row in rows:
        minutes = round((row.get("time") or 0) * 60)
        domain = [("priority", "=", row["priority"])] if row.get("priority") else []
        if ids := who.get(row["id"]):
            domain += ["|", ("partner_id", "in", ids), ("commercial_partner_id", "in", ids)]
        team = teams.get(row.get("team_id"))
        out[row["id"]] = Sla.create({
            "name": kept.text(row["name"]), "company_id": row.get("company_id"),
            "active": row.get("active") is not False and bool(team),
            "team_ids": [(6, 0, [team] if team else [])],
            "stage_id": stages.get(row.get("stage_id")),
            "ignore_stage_ids": [(6, 0, skip.get(row["id"], []))],
            "tag_ids": [(6, 0, tag.get(row["id"], []))],
            "category_ids": [(6, 0, kind.get(row["id"], []))],
            "hours": minutes // 60, "pan_minutes": minutes % 60, "domain": repr(domain),
            "note": kept.text(row.get("description")),
        }).id  # fmt: skip
    kept.stamp(Sla.browse(list(out.values())), rows)
    return out


def load_tickets(rows, teams, stages, types):
    taken = set(env[TICKET].search([]).ids)
    cr.execute("SELECT coalesce(max(id), 0) FROM helpdesk_ticket")
    top = max([cr.fetchone()[0], *(r["id"] for r in rows)])
    ids = {r["id"]: r["id"] if r["id"] not in taken else (top := top + 1) for r in rows}
    partners = kept.alive("res.partner", {r.get("partner_id") for r in rows})
    known = {r.get(c) for r in rows for c in ("user_id", "create_uid", "write_uid")}
    users = kept.alive("res.users", known)
    channels = channel_of_medium({r.get("medium_id") for r in rows})
    unattended = set(env["helpdesk.ticket.stage"].search([("unattended", "=", True)]).ids)
    cr.execute("SELECT id, company_id FROM helpdesk_ticket_team")
    company_of, home = dict(cr.fetchall()), env.company.id

    def ticket(row):
        team, stage = teams.get(row.get("team_id")), stages.get(row.get("stage_id"))
        who = lambda c: row.get(c) if row.get(c) in users else None  # noqa: E731
        created = row.get("create_date") or NOW
        return {
            "id": ids[row["id"]], "number": row.get("ticket_ref") or f"{row['id']:05d}",
            "name": row.get("name") or "/", "description": row.get("description") or "",
            "team_id": team, "stage_id": stage, "unattended": stage in unattended,
            "category_id": types.get(row.get("ticket_type_id")),
            "channel_id": channels.get(row.get("medium_id")), "user_id": who("user_id"),
            "company_id": row.get("company_id") or company_of.get(team) or home,
            "partner_id": row.get("partner_id") if row.get("partner_id") in partners else None,
            "partner_name": row.get("partner_name"), "partner_email": row.get("partner_email"),
            "pan_partner_phone": row.get("partner_phone"), "email_cc": row.get("email_cc"),
            "priority": row.get("priority") or "0", "color": row.get("color") or 0,
            "kanban_state": row.get("kanban_state") or "normal",
            "active": row.get("active") is not False, "access_token": row.get("access_token"),
            "assigned_date": row.get("assign_date"), "closed_date": row.get("close_date"),
            "last_stage_update": row.get("date_last_stage_update") or created,
            "properties": Json(row["properties"]) if row.get("properties") else None,
            "create_date": created, "write_date": row.get("write_date") or created,
            "create_uid": who("create_uid"), "write_uid": who("write_uid"),
        }  # fmt: skip

    insert(TICKET, [ticket(row) for row in rows])
    cr.execute("""
        SELECT setval(pg_get_serial_sequence('helpdesk_ticket', 'id'), max(id))
          FROM helpdesk_ticket;
        UPDATE helpdesk_ticket t SET commercial_partner_id = p.commercial_partner_id
          FROM res_partner p WHERE p.id = t.partner_id AND t.id = ANY(%s)""",
        [list(ids.values())])  # fmt: skip
    env.invalidate_all()
    return ids


def channel_of_medium(ids):
    if "utm.medium" not in env:
        return {}
    ref = "helpdesk_mgmt.helpdesk_ticket_channel_"
    channel = {"email": env.ref(ref + "email").id, "phone": env.ref(ref + "phone").id}
    channel["website"] = env.ref(ref + "web").id
    media = env["utm.medium"].browse(kept.alive("utm.medium", ids))
    if any((m.name or "").lower() not in channel for m in media):
        kept.note("Tickets keep their channel only for email, phone and website.")
    return {m.id: channel.get((m.name or "").lower()) for m in media}


def set_number(rows):
    """The next ticket goes on where the numbers were, with the same front and width."""
    refs = [re.fullmatch(r"(.*?)(\d+)", r.get("ticket_ref") or "") for r in rows]
    if not (refs := [found.groups() for found in refs if found]):
        return
    prefix, width = refs[-1][0], len(refs[-1][1])
    at = max(int(number) for front, number in refs if front == prefix) + 1
    sequence = env.ref("helpdesk_mgmt.helpdesk_ticket_sequence")
    old = env["ir.sequence"].search([("code", "=", TICKET), ("id", "!=", sequence.id)], limit=1)
    if old and (old.prefix or "") == prefix and not old.use_date_range:
        at = max(at, old.number_next_actual)
    sequence.write({"prefix": prefix.replace("%", "%%"), "padding": width})
    sequence.number_next_actual = at
    if re.search(r"\d", prefix):
        kept.note("Ticket numbers had digits in front, a year perhaps: check the sequence.")


def load_sla_status(tickets, slas, ticket_rows):
    of = {r["id"]: r for r in ticket_rows}
    cr.execute("SELECT id, stage_id, hours + coalesce(pan_minutes, 0) / 60.0 FROM helpdesk_sla")
    policy, calendars, out = {i: (s, float(h)) for i, s, h in cr.fetchall()}, {}, []
    for row in kept.rows("helpdesk_sla_status"):
        ticket, sla = row.get("ticket_id"), slas.get(row.get("sla_id"))
        if ticket not in tickets or not sla:
            continue
        stage, hours = policy[sla]
        deadline, reached = row.get("deadline"), row.get("reached_datetime")
        start, spent = of[ticket].get("create_date") or NOW, 0.0
        state = "accomplished" if reached else "in_progress" if deadline else "on_hold"
        if deadline and (reached or NOW) > deadline:
            state = "expired"
        if state in ("on_hold", "in_progress"):
            # So that OCA, counting on from here, comes out at the same deadline.
            team = of[ticket].get("team_id")
            if team not in calendars:
                calendar = env[TICKET].browse(tickets[ticket]).team_id.resource_calendar_id
                calendars[team] = calendar or env.company.resource_calendar_id
            until = deadline or of[ticket].get("date_last_stage_update") or start
            worked = calendars[team].get_work_hours_count(start, until)
            spent = hours - worked if deadline else worked
        late = state == "expired"
        out.append({
            "ticket_id": tickets[ticket], "sla_id": sla, "expected_stage_id": stage, "hours": hours,
            "deadline": deadline, "consumed_time": spent, "last_state_date": start, "state": state,
            "pan_reached_date": reached, "pan_warned": late, "pan_breach_notified": late,
            "create_date": row.get("create_date") or start, "create_uid": env.uid,
            "write_date": row.get("write_date") or start, "write_uid": env.uid,
        })  # fmt: skip
    insert("helpdesk.ticket.sla", out)
    Line = env["helpdesk.ticket.sla"]
    running = [("state", "=", "in_progress")]
    recompute(Line._name, ["pan_warning_date"], Line.search(running).ids)
    Line.search([*running, ("pan_warning_date", "<=", NOW)]).pan_warned = True
    recompute(TICKET, ["pan_sla_deadline"], {r["ticket_id"] for r in out})


def load_links(tickets, tags, ticket_rows):
    table = "helpdesk_tag_helpdesk_ticket_rel"
    tagged = links(table, "helpdesk_ticket_id", "helpdesk_tag_id", tags)
    link("tag_ids", [(tickets[t], g) for t, ids in tagged.items() for g in ids if t in tickets])
    sold = [(r["id"], r["sale_order_id"]) for r in ticket_rows if r.get("sale_order_id")]
    if "sale_order_ids" in env[TICKET]._fields:
        orders = kept.alive("sale.order", {o for _t, o in sold})
        link("sale_order_ids", [(tickets[t], o) for t, o in sold if o in orders])
    elif sold:
        kept.note(f"{len(sold)} tickets had a sales order: OCA helpdesk_mgmt_sale shows it.")


def load_timesheets(tickets):
    rows = [r for r in kept.rows("account_analytic_line") if r.get("helpdesk_ticket_id") in tickets]
    if not rows:
        return
    if "ticket_id" not in env.registry.get("account.analytic.line", env[TICKET])._fields:
        kept.note(f"{len(rows)} timesheet lines were on a ticket: the lines are there, the link "
                  "needs OCA helpdesk_mgmt_timesheet.")  # fmt: skip
        return
    bulk("""
        UPDATE account_analytic_line l SET ticket_id = v.ticket
          FROM (VALUES %s) v(id, ticket) WHERE l.id = v.id""",
        [(r["id"], tickets[r["helpdesk_ticket_id"]]) for r in rows])  # fmt: skip
    # The ticket names the project of its hours; without one, OCA would empty it on them.
    cr.execute("""
        UPDATE helpdesk_ticket t SET project_id = l.project_id
          FROM (SELECT ticket_id, max(project_id) AS project_id FROM account_analytic_line
                 WHERE ticket_id IS NOT NULL GROUP BY 1) l
         WHERE l.ticket_id = t.id AND t.project_id IS NULL""")
    env.invalidate_all()
    names = "total_hours progress remaining_hours last_timesheet_activity"
    recompute(TICKET, names.split(), {tickets[r["helpdesk_ticket_id"]] for r in rows})
    recompute("account.analytic.line", ["ticket_partner_id"], [r["id"] for r in rows])
    kept.carried("account_analytic_line", [r["id"] for r in rows])


def finish_ratings(tickets, teams):
    """kept.chatter moved the ratings; their team and the ticket's own figures follow."""
    model = env["ir.model"]._get_id("helpdesk.ticket.team")
    bulk(f"""
        UPDATE rating_rating r SET parent_res_model = 'helpdesk.ticket.team',
               parent_res_id = v.new, parent_res_model_id = {model}
          FROM (VALUES %s) v(old, new) WHERE r.parent_res_id = v.old
           AND r.parent_res_model IN ('helpdesk.team', 'oom:helpdesk.team')""",
        list(teams.items()))  # fmt: skip
    env.invalidate_all()
    cr.execute("SELECT DISTINCT res_id FROM rating_rating WHERE res_model = %s", (TICKET,))
    rated = {i for (i,) in cr.fetchall()} & set(tickets.values())
    recompute(TICKET, ["rating_last_value", "positive_rate_percentage"], rated)


def set_first_response(tickets):
    cr.execute("""
        UPDATE helpdesk_ticket t SET pan_first_response_date = m.date FROM (
          SELECT m.res_id, min(m.date) AS date FROM mail_message m
            JOIN res_users u ON u.partner_id = m.author_id AND NOT u.share
           WHERE m.model = %s AND m.message_type IN ('comment', 'email') AND m.subtype_id = %s
           GROUP BY 1) m WHERE m.res_id = t.id AND t.id = ANY(%s)""",
        (TICKET, env.ref("mail.mt_comment").id, list(tickets.values())))  # fmt: skip
    env.invalidate_all()


def give_access(team_rows):
    members = links("helpdesk_team_res_users_rel", "helpdesk_team_id", "res_users_id", "res.users")
    if not members:
        return
    private = any(r.get("privacy_visibility") == "invited_internal" for r in team_rows)
    right = "Team tickets" if private else "User"
    group = env.ref("helpdesk_mgmt.group_helpdesk_user" + ("_team" if private else ""))
    users = env["res.users"].browse({u for ids in members.values() for u in ids})
    users = users.filtered(lambda u: not u.share and u.active and group not in u.all_group_ids)
    group.write({"user_ids": [(4, u.id) for u in users]})
    kept.note(f"Members of a helpdesk team got the access right {right}. Give the managers theirs "
              "in Settings, Users.")  # fmt: skip


def main():
    tables = ["helpdesk_team", "helpdesk_stage", "helpdesk_ticket"]
    cr.execute("SELECT 1 FROM oom_enterprise.carried WHERE name = ANY(%s) LIMIT 1", (tables,))
    if cr.fetchone() or not any(kept.rows(t) for t in tables):
        return  # one transaction: all of it is there, or nothing
    team_rows = [Row(r) for r in kept.rows("helpdesk_team")]
    ticket_rows = [Row(r) for r in kept.rows("helpdesk_ticket")]
    make_room()
    teams = load_teams(team_rows)
    stages = load_stages(kept.rows("helpdesk_stage"), teams, team_rows)
    set_auto_close(team_rows, teams, stages)
    leftover(team_rows, WEBSITE + " use_helpdesk_timesheet project_id", "Helpdesk team")
    tags = load_simple("helpdesk_tag", "helpdesk.ticket.tag", ["color"])
    types = load_simple("helpdesk_ticket_type", "helpdesk.ticket.category", ["active"])
    slas = load_slas(teams, stages, tags, types)
    env.flush_all()
    tickets = load_tickets(ticket_rows, teams, stages, types)
    set_number(ticket_rows)
    load_links(tickets, tags, ticket_rows)
    load_sla_status(tickets, slas, ticket_rows)
    load_timesheets(tickets)
    kept.chatter(TICKET, TICKET, tickets)
    kept.chatter("helpdesk.team", "helpdesk.ticket.team", teams)
    finish_ratings(tickets, teams)
    set_first_response(tickets)
    env.flush_all()  # what Odoo recounted left its own date and author
    bulk("""
        UPDATE helpdesk_ticket t SET write_date = v.at::timestamp,
               write_uid = (SELECT id FROM res_users WHERE id = v.who::int)
          FROM (VALUES %s) v(id, at, who) WHERE t.id = v.id""",
        [(tickets[r["id"]], r.get("write_date") or NOW, r.get("write_uid")) for r in ticket_rows]
    )  # fmt: skip
    give_access(team_rows)
    leftover(ticket_rows, COMPUTED + " use_sla", "Helpdesk ticket")
    done = {"team": teams, "stage": stages, "tag": tags, "ticket_type": types, "sla": slas}
    done |= {"ticket": tickets, "sla_status": [r["id"] for r in kept.rows("helpdesk_sla_status")]}
    for table, ids in done.items():
        kept.carried(f"helpdesk_{table}", ids)


main()
