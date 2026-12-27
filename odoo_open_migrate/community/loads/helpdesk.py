"""Enterprise Helpdesk into Open Helpdesk (`pan_helpdesk`, on OCA `helpdesk_mgmt`).

    helpdesk_ticket            helpdesk.ticket: same id (when free), number, dates, authors, token
    helpdesk_team              helpdesk.ticket.team, with its members, email alias and properties
    helpdesk_stage             helpdesk.ticket.stage. A folded stage closes a ticket, as it did
    helpdesk_tag, .._type      helpdesk.ticket.tag, and .category (types: 16.0 and older)
    helpdesk_sla, .._status    helpdesk.sla (priority and customers: its filter), .ticket.sla
    sales order, timesheets    with OCA helpdesk_mgmt_sale and helpdesk_mgmt_timesheet
    chatter, files, ratings    the same rows, on the new record
    stage emails, managers     the customer's own text where it still works; the same right
Tickets go in with SQL, so nothing fires. An SLA missed before counts as announced. The app's own
setup is archived when unused. Only in the report: assignment by tag, website forms, other fields.
"""

import json
import re

from odoo import fields
from odoo.tools import mute_logger
from psycopg2.extras import Json, execute_values

TICKET = "helpdesk.ticket"
quiet = """tracking_disable mail_create_nosubscribe mail_create_nolog mail_notrack
    no_reset_password mail_auto_subscribe_no_notify"""
env = env(context={**env.context, "active_test": False, **dict.fromkeys(quiet.split(), True)})
cr = env.cr
COMPUTED = """sale_order_id assign_hours close_hours open_hours first_response_hours sla_reached
    avg_response_hours total_response_hours answered_customer_message_count sla_reached_late
    oldest_unanswered_customer_message_date rating_last_value sla_deadline sla_deadline_hours
    sla_fail sla_success commercial_partner_id total_hours_spent"""
WEBSITE = "website_menu_id website_form_view_id is_published is_seo_optimized seo_name"
PLAIN = "name message_main_attachment_id access_token"
OLD = "use_helpdesk_timesheet project_id"
SWITCHES = {
    "auto_assignment": "assign_method", "auto_close_ticket": "auto_close_day to_stage_id",
    "use_website_helpdesk_form": "website_id",
}  # fmt: skip
NOW = fields.Datetime.now()
NAMED = {"object.ticket_ref": "object.number", ".alias_email_from": ".alias_email"}


def bulk(sql, rows):
    if rows:
        execute_values(cr._obj, sql, rows, page_size=1000)


def links(table, left, right, mapping):
    """{left id: [new right ids]}; `mapping` is {old: new}, or a model whose ids stayed."""
    pairs = kept.pairs(table, left, right)
    if isinstance(mapping, str):
        mapping = {i: i for i in kept.alive(mapping, {i for x in pairs.values() for i in x})}
    return {k: [mapping[i] for i in some if i in mapping] for k, some in pairs.items()}


def insert(model, rows):
    """Rows straight into the model's table. Columns the rows leave out get Odoo's default."""
    Model, given = env[model], set().union(*rows)
    stored = {n for n, f in Model._fields.items() if f.store and f.column_type}
    extra = [n for n in stored - given - {"id"} if Model._fields[n].type != "many2one"]
    default = {n: v for n, v in Model.default_get(extra).items() if n in extra}
    default = {n: Model._fields[n].convert_to_column_insert(v, Model) for n, v in default.items()}
    columns = sorted(given) + sorted(default)
    names = ", ".join(f'"{c}"' for c in columns)
    values = [[row.get(c, default.get(c)) for c in columns] for row in rows]
    bulk(f'INSERT INTO "{Model._table}" ({names}) VALUES %s', values)


def recompute(model, names, ids):
    Model, ids = env[model], sorted(ids)
    for at in range(0, len(ids), 1000):
        for name in set(names) & set(Model._fields):
            env.add_to_compute(Model._fields[name], Model.browse(ids[at : at + 1000]))
        env.flush_all()
        env.invalidate_all()


def load_teams(rows):
    Team, out = env["helpdesk.ticket.team"], {}
    members = links("helpdesk_team_res_users_rel", "helpdesk_team_id", "res_users_id", "res.users")
    calendars = kept.alive("resource.calendar", {r.get("resource_calendar_id") for r in rows})
    projects = kept.alive("project.project", {r.get("project_id") for r in rows})
    alias = {r["id"]: r for r in kept.rows("mail_alias")}
    domains = kept.alive("mail.alias.domain", {a.get("alias_domain_id") for a in alias.values()})
    methods = {"randomly": "round_robin", "balanced": "balanced"}
    for row in rows:
        automatic, seen = row.get("auto_assignment"), row.get("privacy_visibility") == "portal"
        values = {
            "name": kept.text(row["name"]), "sequence": row.get("sequence") or 10,
            "active": row.get("active") is not False, "company_id": row.get("company_id"),
            "color": row.get("color") or 0, "user_ids": [(6, 0, members.get(row["id"], []))],
            "use_sla": bool(row.get("use_sla")), "show_in_portal": seen, "pan_portal_visible": seen,
            "pan_assign_method": methods.get(automatic and row.get("assign_method"), "manual"),
        }  # fmt: skip
        if row.get("resource_calendar_id") in calendars:
            values["resource_calendar_id"] = row["resource_calendar_id"]
        elif not env["res.company"].browse(row.get("company_id")).resource_calendar_id:
            values["resource_calendar_id"] = env["resource.calendar"].search([], limit=1).id
        if "allow_timesheet" in Team._fields and row.get("use_helpdesk_timesheet"):
            project = row["project_id"] if row.get("project_id") in projects else False
            values |= {"allow_timesheet": True, "default_project_id": project}
        mail = alias.get(row.get("alias_id"), {})
        if row.get("use_alias") is not False and mail.get("alias_name"):
            contact, domain = mail.get("alias_contact") or "everyone", mail.get("alias_domain_id")
            values |= {"alias_name": mail["alias_name"], "alias_contact": contact}
            values |= {"alias_domain_id": domain} if domain in domains else {}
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
    bulk("""
        UPDATE helpdesk_ticket_team t SET ticket_properties = v.p::jsonb
          FROM (VALUES %s) v(id, p) WHERE t.id = v.id""",
        [(out[r["id"]], Json(p)) for r in rows if (p := r.get("ticket_properties"))])  # fmt: skip
    env.invalidate_all()
    kept.stamp(Team.browse(list(out.values())), rows)
    return out


def load_stages(rows, teams, team_rows, ticket_rows):
    Stage, out = env["helpdesk.ticket.stage"], {}
    of_stage = links("team_stage_rel", "helpdesk_stage_id", "helpdesk_team_id", teams)
    used = {(r.get("stage_id"), teams.get(r.get("team_id"))) for r in ticket_rows}
    for row in (r for r in rows if not of_stage.get(r["id"])):  # nobody's, not everybody's
        of_stage[row["id"]] = sorted(t for s, t in used if s == row["id"] and t)
        row["active"] = bool(of_stage[row["id"]]) and row.get("active") is not False
    # SLAs compare the sequence of stages, so two may not share one.
    rows = sorted(rows, key=lambda r: (r.get("sequence") or 0, r["id"]))
    portal = {teams[r["id"]] for r in team_rows if r.get("allow_portal_ticket_closing")}
    first, first_closed = {}, {}
    mails = [f"helpdesk_mgmt.{n}_template" for n in ("changed_stage", "closed_ticket")]
    for row in rows:
        row["closes"] = bool(row.get("fold") or row.get("is_close"))
        if row.get("active") is not False:
            for team in of_stage.get(row["id"], []):
                (first_closed if row["closes"] else first).setdefault(team, row["id"])
    may_close = {stage for team, stage in first_closed.items() if team in portal}
    for sequence, row in enumerate(rows, 1):
        starts = row["id"] in first.values()
        ours = "pan_helpdesk.mail_template_ticket_received" if starts else mails[row["closes"]]
        template = row.get("template_id") and env.ref(ours, raise_if_not_found=False)
        stage = Stage.create({
            "name": kept.text(row["name"]), "description": kept.text(row.get("description")),
            "sequence": sequence, "active": row.get("active") is not False,
            "fold": bool(row.get("fold")), "closed": row["closes"],
            "unattended": starts, "close_from_portal": row["id"] in may_close,
            "mail_template_id": template and template.id, "company_id": False,
            "team_ids": [(6, 0, of_stage.get(row["id"], []))],
        })  # fmt: skip
        kept.translate(stage, "name", row["name"])
        out[row["id"]] = stage.id
    kept.stamp(Stage.browse(list(out.values())), rows)
    if any(r.get("sms_template_id") for r in rows):
        kept.note("A stage sent a text message: that is not set up here.")
    return out


def set_mails(rows, stages, tickets):
    """The mail of a stage in the customer's own words, when it works on a ticket here."""
    texts = {r["id"]: r for r in kept.rows("mail_template")}
    files = kept.pairs("email_template_attachment_rel", "email_template_id", "attachment_id")
    plain = ["email_from", "email_to", "partner_to", "email_cc", "reply_to", "lang"]
    for row in [r for r in rows if r.get("template_id")]:
        old = texts.get(row["template_id"], {})
        text = json.dumps({n: old.get(n) for n in [*plain, "subject", "body_html"]})
        try:
            with cr.savepoint(), mute_logger("odoo.addons.mail.models"):
                text = json.loads(re.sub("|".join(NAMED), lambda m: NAMED[m[0]], text))
                mail = env["mail.template"].create({
                    **{n: text[n] or False for n in plain}, "name": kept.text(old["name"]),
                    "model_id": env["ir.model"]._get_id(TICKET),
                    **{n: bool(old.get(n)) for n in ("auto_delete", "use_default_to")},
                })  # fmt: skip
                for name in ("subject", "body_html"):
                    mail[name] = kept.text(text[name])
                    kept.translate(mail, name, text[name])
                [mail._render_field(name, [max(tickets.values())]) for name in text]
        except Exception:
            kept.note("The mail of a stage did not work here: it has the app's own text, check it.")
        else:
            env["helpdesk.ticket.stage"].browse(stages[row["id"]]).mail_template_id = mail
            own = [("res_model", "=", "mail.template"), ("res_id", "=", old["id"])]
            mail.attachment_ids = env["ir.attachment"].search(own)
            mail.attachment_ids.res_id = mail.id
            linked = env["ir.attachment"].browse(files.get(old["id"])).exists()
            for file in linked - mail.attachment_ids:  # of another template too: a copy
                mail.attachment_ids += file.copy({"res_model": mail._name, "res_id": mail.id})
            kept.carried("mail_template", [old["id"]])


def set_auto_close(team_rows, teams, stages):
    """Filled in but off: the days count from the last change of stage, not the last answer."""
    froms = links("team_stage_auto_close_from_rel", "helpdesk_team_id", "helpdesk_stage_id", stages)
    for row in team_rows:
        if row.get("auto_close_ticket"):
            env["helpdesk.ticket.team"].browse(teams[row["id"]]).write({
                "inactive_tickets_day_limit_warning": 0, "close_inactive_mail_template_id": False,
                "inactive_tickets_day_limit_closing": row.get("auto_close_day") or 7,
                "closing_ticket_stage": stages.get(row.get("to_stage_id")),
                "ticket_stage_ids": [(6, 0, froms.get(row["id"], []))],
            })  # fmt: skip
            kept.note("Closing inactive tickets is filled in on the team, but switched off.")


def load_simple(table, model, extra=()):
    """Tags and types: a name, and a color where the model has one."""
    out, rows = {}, kept.rows(table)
    for row in rows:
        values = {f: row[f] for f in extra if row.get(f) is not None}
        record = env[model].create({"name": kept.text(row["name"]), "company_id": False, **values})
        kept.translate(record, "name", row["name"])
        out[row["id"]] = record.id
    kept.stamp(env[model].browse(list(out.values())), rows)
    return kept.moved(table.replace("_", "."), model, out)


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
    who = ("user_id", "create_uid", "write_uid")
    users = kept.alive("res.users", {r.get(c) for r in rows for c in who})
    projects = {r.get("project_id") for r in rows} if "project_id" in env[TICKET]._fields else ()
    projects = kept.alive("project.project", projects)
    channels = channel_of_medium({r.get("medium_id") for r in rows})
    unattended = set(env["helpdesk.ticket.stage"].search([("unattended", "=", True)]).ids)
    company_of = {t.id: t.company_id.id for t in env["helpdesk.ticket.team"].search([])}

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
            "company_id": row.get("company_id") or company_of.get(team) or env.company.id,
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
            **({"project_id": row["project_id"]} if row.get("project_id") in projects else {}),
        }  # fmt: skip

    insert(TICKET, [ticket(row) for row in rows])
    cr.execute("""
        SELECT setval('helpdesk_ticket_id_seq', max(id)) FROM helpdesk_ticket;
        UPDATE helpdesk_ticket t SET commercial_partner_id = p.commercial_partner_id
          FROM res_partner p WHERE p.id = t.partner_id AND t.id = ANY(%s)""",
        [list(ids.values())])  # fmt: skip
    env.invalidate_all()
    return ids


def channel_of_medium(ids):
    if "utm.medium" not in env:
        return {}
    names, ref = {"email": "email", "phone": "phone", "website": "web"}, "helpdesk_ticket_channel_"
    channel = {name: env.ref(f"helpdesk_mgmt.{ref}{ours}").id for name, ours in names.items()}
    media = env["utm.medium"].browse(kept.alive("utm.medium", ids))
    if any((m.name or "").lower() not in channel for m in media):
        kept.note("Tickets keep their channel only for email, phone and website.")
    return {m.id: channel.get((m.name or "").lower()) for m in media}


def set_number(rows):
    """The next ticket goes on where the numbers were, with the same front and size."""
    refs = [re.fullmatch(r"(.*?)(\d+)", r.get("ticket_ref") or "") for r in rows]
    if not (refs := [found.groups() for found in refs if found]):
        return
    prefix, size = refs[-1][0], len(refs[-1][1])
    at = max(int(number) for front, number in refs if front == prefix) + 1
    sequence = env.ref("helpdesk_mgmt.helpdesk_ticket_sequence")
    old = env["ir.sequence"].search([("code", "=", TICKET), ("id", "!=", sequence.id)], limit=1)
    if old and (old.prefix or "") == prefix and not old.use_date_range:
        at = max(at, old.number_next_actual)
    sequence.write({"prefix": prefix.replace("%", "%%"), "padding": size, "number_next_actual": at})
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
            # Counting on from here comes out at the same deadline.
            team = of[ticket].get("team_id")
            if team not in calendars:
                calendar = env[TICKET].browse(tickets[ticket]).team_id.resource_calendar_id
                calendars[team] = calendar or env.company.resource_calendar_id
            until = deadline or of[ticket].get("date_last_stage_update") or start
            worked = calendars[team].get_work_hours_count(start, until)
            spent = hours - worked if deadline else worked
        out.append({
            "ticket_id": tickets[ticket], "sla_id": sla, "expected_stage_id": stage, "hours": hours,
            "deadline": deadline, "consumed_time": spent, "last_state_date": start, "state": state,
            "pan_reached_date": reached, "pan_warned": state == "expired",
            "pan_breach_notified": state == "expired",
            "create_date": row.get("create_date") or start, "create_uid": env.uid,
            "write_date": row.get("write_date") or start, "write_uid": env.uid,
        })  # fmt: skip
    insert("helpdesk.ticket.sla", out)
    Line, running = env["helpdesk.ticket.sla"], [("state", "=", "in_progress")]
    recompute(Line._name, ["pan_warning_date"], Line.search(running).ids)
    Line.search([*running, ("pan_warning_date", "<=", NOW)]).pan_warned = True
    recompute(TICKET, ["pan_sla_deadline"], {r["ticket_id"] for r in out})


def load_links(tickets, tags, ticket_rows):
    def link(f, pairs):
        into = f'"{f.relation}" ("{f.column1}", "{f.column2}")'
        bulk(f"INSERT INTO {into} VALUES %s ON CONFLICT DO NOTHING", sorted(set(pairs)))

    ours = env[TICKET]._fields
    has = links("helpdesk_tag_helpdesk_ticket_rel", "helpdesk_ticket_id", "helpdesk_tag_id", tags)
    link(ours["tag_ids"], [(tickets[t], g) for t in has if t in tickets for g in has[t]])
    sold = [(r["id"], r["sale_order_id"]) for r in ticket_rows if r.get("sale_order_id")]
    if "sale_order_ids" in ours:
        orders = kept.alive("sale.order", {o for _t, o in sold})
        link(ours["sale_order_ids"], [(tickets[t], o) for t, o in sold if o in orders])
    elif sold:
        kept.note(f"{len(sold)} tickets had a sales order: OCA helpdesk_mgmt_sale shows it.")
    rows = [r for r in kept.rows("account_analytic_line") if r.get("helpdesk_ticket_id") in tickets]
    if not rows:
        return None
    if "ticket_id" not in env.registry.get("account.analytic.line", env[TICKET])._fields:
        return kept.note(f"{len(rows)} timesheets: the link needs OCA helpdesk_mgmt_timesheet.")
    bulk("""
        UPDATE account_analytic_line l SET ticket_id = v.ticket
          FROM (VALUES %s) v(id, ticket) WHERE l.id = v.id""",
        [(r["id"], tickets[r["helpdesk_ticket_id"]]) for r in rows])  # fmt: skip
    cr.execute("""
        UPDATE helpdesk_ticket t SET project_id = l.project_id
          FROM (SELECT ticket_id, max(project_id) AS project_id FROM account_analytic_line
                 WHERE ticket_id IS NOT NULL GROUP BY 1) l
         WHERE l.ticket_id = t.id AND t.project_id IS NULL""")
    env.invalidate_all()
    names = ["total_hours", "progress", "remaining_hours", "last_timesheet_activity"]
    recompute(TICKET, names, {tickets[r["helpdesk_ticket_id"]] for r in rows})
    recompute("account.analytic.line", ["ticket_partner_id"], [r["id"] for r in rows])
    kept.carried("account_analytic_line", [r["id"] for r in rows])


def finish_chatter(tickets, teams):
    """kept.chatter moved the ratings and messages; what the ticket says of them follows."""
    model = env["ir.model"]._get_id("helpdesk.ticket.team")
    bulk(f"""
        UPDATE rating_rating r SET parent_res_model = 'helpdesk.ticket.team',
               parent_res_id = v.new, parent_res_model_id = {model}
          FROM (VALUES %s) v(old, new) WHERE r.parent_res_id = v.old
           AND r.parent_res_model IN ('helpdesk.team', 'oom:helpdesk.team')""",
        list(teams.items()))  # fmt: skip
    env.invalidate_all()
    rated = set(env["rating.rating"].search([("res_model", "=", TICKET)]).mapped("res_id"))
    rated &= set(tickets.values())
    recompute(TICKET, ["rating_last_value", "positive_rate_percentage"], rated)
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
    had = {"user": {u for ids in members.values() for u in ids}, "manager": set()}
    for row in kept.rows("res_groups_users_rel", order="uid"):
        had.get(row["group_name"].removeprefix("helpdesk.group_helpdesk_"), set()).add(row["uid"])
    private = "invited_internal" in {r.get("privacy_visibility") for r in team_rows}
    for kind, name in (("manager", "manager"), ("user", "user_team" if private else "user")):
        group = env.ref(f"helpdesk_mgmt.group_helpdesk_{name}")
        users = env["res.users"].browse(kept.alive("res.users", had[kind]))
        users = users.filtered(lambda u: not u.share and group not in u.all_group_ids)  # noqa: B023
        group.write({"user_ids": [(4, u.id) for u in users]})
    if not had["manager"]:
        kept.note("Nobody was helpdesk manager: give somebody that right in Settings, Users.")


def main():
    tables = ["helpdesk_team", "helpdesk_stage", "helpdesk_ticket"]
    cr.execute("SELECT 1 FROM oom_enterprise.carried WHERE name = ANY(%s) LIMIT 1", (tables,))
    if cr.fetchone() or not any(kept.rows(t) for t in tables):
        return  # one transaction: all of it is there, or nothing
    team_rows = [kept.Row(r) for r in kept.rows("helpdesk_team")]
    ticket_rows = [kept.Row(r) for r in kept.rows("helpdesk_ticket")]
    if not env[TICKET].search_count([], limit=1):  # nobody works with the app's own setup yet
        env["helpdesk.sla"].search([]).active = False
        env["helpdesk.ticket.team"].search([]).write({"active": False, "alias_name": False})
        env["helpdesk.ticket.stage"].search([]).active = False
    teams, stage_rows = load_teams(team_rows), kept.rows("helpdesk_stage")
    stages = load_stages(stage_rows, teams, team_rows, ticket_rows)
    kept.moved("helpdesk.stage", "helpdesk.ticket.stage", stages)
    set_auto_close(team_rows, teams, stages)
    for row in team_rows:  # filled in, but off: nothing used it
        for switch, used in SWITCHES.items():
            if not row.get(switch):
                row.update(dict.fromkeys(set(used.split()) & row.keys()))
    kept.leftover(team_rows, f"{PLAIN} {WEBSITE} {OLD}", "Helpdesk team")
    tags = load_simple("helpdesk_tag", "helpdesk.ticket.tag", ["color"])
    types = load_simple("helpdesk_ticket_type", "helpdesk.ticket.category", ["active"])
    slas = kept.moved("helpdesk.sla", "helpdesk.sla", load_slas(teams, stages, tags, types))
    env.flush_all()
    tickets = load_tickets(ticket_rows, teams, stages, types)
    set_number(ticket_rows)
    load_links(tickets, tags, ticket_rows)
    load_sla_status(tickets, slas, ticket_rows)
    kept.chatter(TICKET, TICKET, tickets)
    kept.chatter("helpdesk.team", "helpdesk.ticket.team", teams)
    finish_chatter(tickets, teams)
    set_mails(stage_rows, stages, tickets)
    env.flush_all()  # what Odoo recounted left its own date and author
    bulk("""
        UPDATE helpdesk_ticket t SET write_date = v.at::timestamp,
               write_uid = (SELECT id FROM res_users WHERE id = v.who::int)
          FROM (VALUES %s) v(id, at, who) WHERE t.id = v.id""",
        [(tickets[r["id"]], r.get("write_date") or NOW, r.get("write_uid")) for r in ticket_rows]
    )  # fmt: skip
    give_access(team_rows)
    if "project_id" in env[TICKET]._fields:  # an account that is the project's own is there
        accounts = {p.id: p.account_id.id for p in env["project.project"].search([])}
        for row in ticket_rows:
            if dict(row).get("analytic_account_id") == accounts.get(row.get("project_id"), 0):
                row["analytic_account_id"] = None
    kept.leftover(ticket_rows, f"{PLAIN} {COMPUTED} use_sla", "Helpdesk ticket")
    done = {"team": teams, "stage": stages, "tag": tags, "ticket_type": types, "sla": slas}
    done |= {"ticket": tickets, "sla_status": [r["id"] for r in kept.rows("helpdesk_sla_status")]}
    for table, ids in done.items():
        kept.carried(f"helpdesk_{table}", ids)


main()
