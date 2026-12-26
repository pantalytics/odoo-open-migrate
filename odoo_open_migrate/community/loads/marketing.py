"""Enterprise Marketing Automation into Open Marketing Automation (on OCA `automation_oca`).

    marketing_campaign      automation.configuration, stopped: a person starts it. Its name, tags
                            and responsible are those of its UTM campaign, which stayed
    marketing_activity      automation.configuration.step, named after its UTM source
    its mail or text        the same mailing, with its design, traces and clicks: linked, not made
                            again. One that two activities share is copied for the second

marketing_people.py, after this one, brings the participants and what each of them had.

Who gets in stays the same: Enterprise's filter alone decided that. The app has more conditions
(Mailing Lists, All Contacts, the rights of the responsible), so each is set only where it changes
nothing, and `compare_audience` counts whom the filter found and the campaign does not.

The words below are what a database of 17.0 to 19.0 is taken to hold. One that is not in them is
named in the report and gets no place.
"""

import ast
from collections import Counter

from odoo.exceptions import AccessError
from odoo.fields import Domain
from odoo.orm.domains import DomainAnd
from odoo.tools import SQL, html_escape, mute_logger
from odoo.tools.safe_eval import safe_eval
from psycopg2.extras import execute_values

CAMPAIGN, STEP = "automation.configuration", "automation.configuration.step"
STATES = {"draft": "draft", "running": "done", "stopped": "done"}
TYPES = {"email": "mailing", "sms": "sms", "action": "action"}
TRIGGERS = {
    "begin": "start", "activity": "after_step",
    "mail_open": "mail_open", "mail_not_open": "mail_not_open",
    "mail_reply": "mail_reply", "mail_not_reply": "mail_not_reply",
    "mail_click": "mail_click", "mail_not_click": "mail_not_clicked", "mail_bounce": "mail_bounce",
    "sms_click": "sms_click", "sms_not_click": "sms_not_clicked", "sms_bounce": "sms_bounce",
}  # fmt: skip
UNITS = ("hours", "days", "weeks", "months")
NOBODY = "[(0, '=', 1)]"
CONTACT = "mailing.contact"

quiet = """tracking_disable mail_create_nosubscribe mail_create_nolog mail_notrack
    mail_auto_subscribe_no_notify"""
env = env(context={**env.context, "active_test": False, **dict.fromkeys(quiet.split(), True)})
cr = env.cr
count = Counter()
NOTES = """
running|{} campaigns were running. All campaigns are stopped here: start each when the old Odoo has
 stopped, or people get mails from both. Each participant goes on where it was.
model|{} campaigns are about records that are not in this Odoo ({}). They are in the export only.
nobody|{} campaigns have no responsible here: who starts one becomes that.
filter|{} filters of campaigns or activities do not work here: the campaign's chatter has the old
 text. Correct them before you start.
elsewhere|{} campaigns are about records of an app that was replaced. Their filters may name
 records by a number that is another one here: check them.
unique|{} campaigns kept participants unique by a field that is not here. Choose another before you
 start, or somebody who is in twice can get a mail twice.
favorite|{} campaigns used a favorite filter that is gone, and had no copy of it: they let nobody in
 until you give them a filter.
user|{} filters name the user who runs them. In the old Odoo that was the user of the scheduled
 action, mostly OdooBot. Here it is the campaign's responsible, so other people can fit: check the
 number of records before you start. The campaign's chatter has the old text.
everybody|{} campaigns are for mailing contacts and their filter does not ask for a mailing list.
 All Contacts is on, so the same people get in as before. Is one meant for a list, then choose it
 before you start.
listed|{} campaigns have their mailing list in the filter, and Mailing Lists is empty: that would
 also keep out who unsubscribed. Those get in as before, and get no mail.
mail lists|{} campaigns had mailing lists on their mails that are not in the filter. They did not
 decide who got in, so they are not on the campaign. Its chatter has their names.
other|{} campaigns find other people here than their filter does, because their responsible may not
 see all of them. The campaign's chatter has the numbers. Choose another responsible before you
 start.
saved|{} campaigns used a favorite filter. The campaign has the filter itself, no link to it.
kind|{} activities have no place here, with {} that follow them ({}). They are in the export; who
 was planned for one is cancelled there.
no mail|{} activities lost their mail or text message. Make a new one before you start.
no action|{} activities lost their server action. Choose one before you start.
shared|{} mails were used by more than one activity. Each activity has its own copy now.
loose|{} mailings of campaigns belong to no activity. They are in Email Marketing; those that were
 waiting to go out are drafts.
state|{} campaigns had a state we do not know ({}): they are stopped.
"""


def fetch(sql, params=()):
    cr.execute(sql, params)
    return cr.fetchall()


def fill(table, columns, rows):
    """A temporary table with what this script knows by now, for the SQL further on."""
    cr.execute(f"CREATE TEMP TABLE {table} ({columns}) ON COMMIT DROP")
    if rows:
        execute_values(cr._obj, f"INSERT INTO {table} VALUES %s", rows, page_size=1000)
    cr.execute(f"ANALYZE {table}")


class Row(dict):
    """A kept row that remembers which fields were read, so the rest can be named."""

    read = set()  # noqa: RUF012

    def get(self, key, default=None):
        self.read.add(key)
        return super().get(key, default)


def leftover(rows, computed, label):
    known = Row.read | set(f"id create_uid write_uid create_date write_date {computed}".split())
    for name, n in sorted(Counter(k for r in rows for k in r if r[k] and k not in known).items()):
        kept.note(f"{label}: the field {name} has no place here ({n} filled in).")
    Row.read.clear()


def plain(text):
    """(the filter for the app, whether it names the user). The app gives a filter `uid` and no
    records: `user.id` is that same number. Anything else of `user` stays, and does not work."""
    try:
        tree = ast.parse(text, mode="eval")
    except (SyntaxError, ValueError):
        return text, False
    names = [n for n in ast.walk(tree) if isinstance(n, ast.Name)]
    own = {n.id for n in names if not isinstance(n.ctx, ast.Load)}
    own |= {n.arg for n in ast.walk(tree) if isinstance(n, ast.arg)}
    if "user" in own or "uid" in own:  # a name the filter made itself
        return text, False
    named = any(n.id in ("user", "uid") for n in names)

    class Plain(ast.NodeTransformer):
        done = 0

        def visit_Attribute(self, node):
            self.generic_visit(node)
            if node.attr == "id" and isinstance(node.value, ast.Name) and node.value.id == "user":
                self.done += 1
                return ast.Name("uid", ast.Load())
            return node

    change = Plain()
    tree = change.visit(tree)
    return (ast.unparse(tree) if change.done else text), named


def works(campaign, text):
    """Whether a filter can be read (None when not even that) and finds records here."""
    try:
        with cr.savepoint(), mute_logger("odoo.sql_db", "odoo.osv.expression", "odoo.domains"):
            domain = Domain(safe_eval(text, campaign._get_eval_context()))
            env[campaign.model].search(domain, limit=1)
            return True
    except Exception:
        try:
            Domain(safe_eval(text, campaign._get_eval_context()))
        except Exception:
            return None
        return False


def log(campaign, text):
    campaign._message_log(body=html_escape(text))


def set_filter(campaign, record, field, old, name):
    """The filter as it was: whether it works, and whether it names the user. Starting refuses
    one that does not work; one that cannot even be read would break the screen, so that one
    lets nobody in."""
    old = (old or "").strip() or "[]"
    text, named = plain(old)
    found = works(campaign, text)
    record[field] = NOBODY if found is None else text
    if not found:
        count["filter"] += 1
        log(campaign, env._("This filter does not work here: %s", f"{name}: {old}"))
    elif named:
        count["user"] += 1
        log(campaign, env._("This filter names the user who runs it: %s", f"{name}: {old}"))
    return bool(found), named


def same_lists(campaign):
    """The lists of a filter that asks for members who did not unsubscribe, word for word what
    Mailing Lists does. Any other filter finds other people than that field."""
    domain, Contact = campaign._pan_filter(), env[CONTACT]
    parts = domain.children if isinstance(domain, DomainAnd) else [domain]
    found = []
    for part in parts:
        if getattr(part, "field_expr", "") != "subscription_ids" or part.operator != "any":
            continue
        ids = []
        for condition in Domain(part.value).iter_conditions():
            if condition.field_expr == "list_id" and condition.operator in ("in", "="):
                value = condition.value
                ids += [value] if isinstance(value, int) else value
        if not ids or not all(type(i) is int for i in ids):
            continue
        member = Domain("list_id", "in", ids) & Domain("opt_out", "=", False)
        ours = Domain("subscription_ids", "any", member)
        if ours.optimize(Contact) == part.optimize(Contact):
            found.append(kept.alive("mailing.list", ids))
    return sorted(found[0]) if len(found) == 1 else []


def set_audience(campaign, mailings, good):
    """The app starts no campaign on mailing contacts that does not say which: a list, a list in
    the filter, or All Contacts. `good`: the filter works."""
    if campaign.model != CONTACT:
        return
    if good:
        if lists := same_lists(campaign):
            campaign.pan_mailing_list_ids = [(6, 0, lists)]
        elif campaign._pan_names_list(campaign._pan_filter()):
            count["listed"] += 1
        else:
            count["everybody"] += 1
            campaign.pan_all_contacts = True
    more = mailings.contact_list_ids - (campaign._pan_lists() if good else env["mailing.list"])
    if more:
        count["mail lists"] += 1
        names = ", ".join(more.mapped("name"))
        log(campaign, env._("Mailing lists on the mails of this campaign: %s", names))


def compare_audience(campaigns, same):
    """Whom the filter finds, and who gets in with the rights of the responsible. `same`: the
    old ids of the campaigns whose filter works and does not name the user."""
    env.flush_all()
    for old in same:
        campaign = campaigns[old]
        if not campaign.pan_user_id:
            continue  # who starts it becomes that: nobody knows yet what they may see
        before = env[campaign.model].with_context(active_test=True)
        before = before._search(campaign._pan_filter()).select()
        try:
            with cr.savepoint():
                there = campaign._pan_env()
                domain = campaign._pan_domain(there, joining=True)
                after = there[campaign.model]._search(domain).select()
                sides = [
                    SQL("(%s) EXCEPT (%s)", *pair) for pair in ((before, after), (after, before))
                ]
                query = SQL(
                    "SELECT (SELECT count(*) FROM (%s) a), (SELECT count(*) FROM (%s) b)", *sides
                )
                [(less, more)] = env.execute_query(query)
        except AccessError:
            [(less,)] = env.execute_query(SQL("SELECT count(*) FROM (%s) a", before))
            more = 0
        if less or more:
            count["other"] += 1
            log(campaign, env._("Of the records its filter finds, %(less)s do not get in; %(more)s "
                                "others do.", less=less, more=more))  # fmt: skip


def load_campaigns(rows, mailings_of):
    """{old id: the campaign}, and the old ids of those whose audience can be compared."""
    Campaign, Model, out, gone, same = env[CAMPAIGN], env["ir.model"], {}, set(), []
    utms = env["utm.campaign"].browse(
        kept.alive("utm.campaign", {r.get("utm_campaign_id") for r in rows})
    )
    utms = {u.id: u for u in utms}  # fmt: skip
    filters = kept.alive("mailing.filter", {r.get("mailing_filter_id") for r in rows})
    unique = kept.alive("ir.model.fields", {r.get("unique_field_id") for r in rows})
    tags = {t.name: t.id for t in env["automation.tag"].search([])}
    for row in rows:
        model = row.get("model_name") or Model.browse(row.get("model_id")).exists().model
        if (
            model not in env
            or not env[model]._auto
            or not env["ir.model"]._get(model).is_mail_thread
        ):
            gone.add(model or "?")
            count["model"] += 1
            continue
        utm = utms.get(row.get("utm_campaign_id"), env["utm.campaign"])
        user = utm.user_id
        user = user if user.active and not user.share and user.id != 1 else env["res.users"]
        count["nobody"] += not user
        state = row.get("state")
        if state not in STATES:
            count["state"] += 1
            unknown.add(state)
        count["running"] += state == "running"
        campaign = Campaign.create({
            "name": utm.title or f"Campaign {row['id']}", "active": row.get("active") is not False,
            "model_id": Model._get_id(model), "is_periodic": True, "company_id": False,
            "state": STATES.get(state, "done"), "pan_user_id": user.id,
            "pan_utm_campaign_id": utm.id,
        })  # fmt: skip
        out[row["id"]] = campaign
        for tag in utm.tag_ids:
            if tag.name not in tags:
                made = env["automation.tag"].create({"name": tag.name, "color": tag.color})
                tags[tag.name] = made.id
            campaign.tag_ids = [(4, tags[tag.name])]
        domain, saved = row.get("domain"), row.get("mailing_filter_id")
        if saved in filters:
            count["saved"] += 1
            domain = domain or env["mailing.filter"].browse(saved).mailing_domain
        if saved and saved not in filters and not domain:
            count["favorite"] += 1  # no filter would be everybody
            campaign.editable_domain, good, named = NOBODY, False, False
        else:
            good, named = set_filter(campaign, campaign, "editable_domain", domain, campaign.name)
        if good and not named:
            same.append(row["id"])
        if wanted := row.get("unique_field_id"):
            field = env["ir.model.fields"].browse(wanted if wanted in unique else [])
            if field.model == model and field.store:
                campaign.field_id = field
            else:
                count["unique"] += 1
        mails = env["mailing.mailing"].browse(mailings_of.get(row["id"], []))
        set_audience(campaign, mails, good)
        count["elsewhere"] += kept._tables.get(model.replace(".", "_"), ("", ""))[1] == "table"
    places["model"] = ", ".join(sorted(gone))
    return out, same


def load_steps(rows, campaigns, mailings):
    """{old id: the activity, or None for one that has no place here}. One whose activity
    before it has no place has none either: nobody can say what it should wait for."""
    Step, out, why = env[STEP], {}, Counter()
    names = env["utm.source"].browse(kept.alive("utm.source", {r.get("source_id") for r in rows}))
    names = {s.id: s.name for s in names}
    actions = kept.alive("ir.actions.server", {r.get("server_action_id") for r in rows})
    kinds = {value for value, _label in Step._fields["step_type"].selection}
    triggers = Step._trigger_types()
    known = {r["id"] for r in rows}
    after = {}
    for row in rows:
        after.setdefault(
            row.get("parent_id") if row.get("parent_id") in known else None, []
        ).append(row)
    todo = list(after.get(None, []))
    while todo:
        row = todo.pop(0)
        todo += after.get(row["id"], [])
        campaign, before = campaigns[row["campaign_id"]], out.get(row.get("parent_id"))
        kind, trigger = row.get("activity_type"), row.get("trigger_type")
        lasts = row.get("validity_duration_type")
        out[row["id"]] = None
        if row.get("parent_id") in known and not before:
            count["follow"] += 1
            continue
        name = names.get(row.get("source_id")) or f"Activity {row['id']}"
        wrong = [
            value or "empty"
            for value, fits in (
                (kind, TYPES.get(kind) in kinds), (trigger, TRIGGERS.get(trigger) in triggers),
                (row.get("interval_type"), row.get("interval_type") in UNITS),
            ) if not fits
        ]  # fmt: skip
        if row.get("validity_duration") and lasts not in UNITS:
            wrong.append(lasts or "empty")
        if (trigger == "begin") == bool(before):
            wrong.append(f"{trigger} {'after another' if before else 'with nothing before it'}")
        if wrong:
            count["kind"] += 1
            why.update(wrong)
            body = env._("This activity has no place here: %s", f"{name} ({', '.join(wrong)})")
            campaign._message_log(body=html_escape(body))
            continue
        action = row.get("server_action_id") if kind == "action" else None
        count["no action"] += kind == "action" and action not in actions
        count["no mail"] += kind != "action" and row.get("mass_mailing_id") not in mailings
        step = Step.create({
            "name": name, "configuration_id": campaign.id, "parent_id": before and before.id,
            "step_type": TYPES[kind], "trigger_type": TRIGGERS[trigger],
            "trigger_interval": row.get("interval_number") or 0,
            "trigger_interval_type": row["interval_type"],
            "expiry": bool(row.get("validity_duration")),
            "expiry_interval": row.get("validity_duration_number") or 0,
            "expiry_interval_type": lasts if lasts in UNITS else "hours",
            "server_action_id": action if action in actions else False,
            "mail_author_id": (campaign.pan_user_id or env.user).partner_id.id,
        })  # fmt: skip
        set_filter(campaign, step, "domain", row.get("activity_domain"), name)
        out[row["id"]] = step
    places["kind"] = ", ".join(sorted(why))
    return out


def link_mailings(rows, steps, mailings):
    """An activity owns its mailing, which only the campaign sends: a draft for Email Marketing.
    With SQL, or the app would copy a mailing that is no draft, away from its traces."""
    owner, copies = {}, []
    for row in rows:
        step, mailing = steps.get(row["id"]), row.get("mass_mailing_id")
        if not step or step.step_type not in MAILS or mailing not in mailings:
            continue
        if mailing in owner:
            # Without a campaign: a new mailing writes its own A/B test date on the one it has.
            bare = {"name": False, "campaign_id": False, "ab_testing_enabled": False}
            copy = env["mailing.mailing"].browse(mailing).copy(bare)
            copies.append(copy.id)
            mailing = copy.id
            count["shared"] += 1
            kept.made("mailing.mailing", copy.ids, "an activity that shared its mail")
            kept.made("utm.source", copy.source_id.ids, "an activity that shared its mail")
        owner[mailing] = step
    env.flush_all()
    fill("mk_mailing", "id int, step int, campaign int",
         [(m, s.id, s.configuration_id.id) for m, s in owner.items()])  # fmt: skip
    cr.execute(
        """
        UPDATE automation_configuration_step s SET pan_mailing_id = m.id
          FROM mk_mailing m WHERE m.step = s.id;
        UPDATE mailing_mailing t SET pan_automation_step_id = m.step,
               pan_configuration_id = m.campaign, state = 'draft', mailing_domain = %s
          FROM mk_mailing m WHERE m.id = t.id;
        UPDATE mailing_mailing t SET campaign_id = c.pan_utm_campaign_id
          FROM automation_configuration c WHERE c.id = t.pan_configuration_id AND t.id = ANY(%s)""",
        [NOBODY, copies],
    )
    flagged = [
        r["id"] for r in kept.rows("mailing_mailing") if r.get("use_in_marketing_automation")
    ]
    loose = sorted(kept.alive("mailing.mailing", flagged) - owner.keys())
    count["loose"] = len(loose)
    cr.execute(
        "UPDATE mailing_mailing SET state = 'draft' "
        "WHERE id = ANY(%s) AND state IN ('in_queue', 'sending')",
        [loose],
    )
    kept.carried("mailing_mailing", flagged)
    env.invalidate_all()


def give_access():
    """Who worked with Marketing Automation works with Email Marketing's campaigns."""
    had = {r["uid"] for r in kept.rows("res_groups_users_rel", order="uid")
           if r["group_name"].startswith("marketing_automation.")}  # fmt: skip
    group = env.ref("mass_mailing.group_mass_mailing_user")
    users = env["res.users"].browse(kept.alive("res.users", had))
    users = users.filtered(lambda u: not u.share and group not in u.all_group_ids)
    group.write({"user_ids": [(4, u.id) for u in users]})


def say():
    fills = {"model": [places["model"]], "kind": [count["follow"], places["kind"]]}
    fills["state"] = [", ".join(sorted(str(s) for s in unknown))]
    for entry in NOTES.replace("\n ", " ").strip().splitlines():
        key, text = entry.split("|")
        if count[key]:
            kept.note("Marketing Automation: " + text.format(count[key], *fills.get(key, [])))


unknown, places = set(), {}
MAILS = {*env[CAMPAIGN]._pan_mailing_step_types(), "sms"}
campaign_rows = [Row(r) for r in kept.rows("marketing_campaign")]
if campaign_rows and not fetch(
    f"SELECT 1 FROM {kept.SCHEMA}.moved WHERE model = 'marketing.campaign' LIMIT 1"
):  # one transaction: all of it is there, or nothing
    step_rows = [Row(r) for r in kept.rows("marketing_activity")]
    mailings = kept.alive("mailing.mailing", {r.get("mass_mailing_id") for r in step_rows})
    mailings_of = {}
    for r in step_rows:
        if r.get("mass_mailing_id") in mailings:
            mailings_of.setdefault(r["campaign_id"], []).append(r["mass_mailing_id"])
    campaigns, same = load_campaigns(campaign_rows, mailings_of)
    leftover(campaign_rows, "last_sync_date model_id", "Campaign")
    step_rows = [r for r in step_rows if r["campaign_id"] in campaigns]
    steps = load_steps(step_rows, campaigns, mailings)
    link_mailings(step_rows, steps, mailings)
    computed = "campaign_id interval_standardized mass_mailing_id_mailing_type domain require_sync"
    leftover([r for r in step_rows if steps[r["id"]]], computed, "Activity of a campaign")
    kept.chatter("marketing.campaign", CAMPAIGN, {old: c.id for old, c in campaigns.items()})
    kept.chatter("marketing.activity", STEP, {old: s.id for old, s in steps.items() if s})
    kept.carried("marketing_campaign", list(campaigns))
    kept.carried("marketing_activity", [old for old, step in steps.items() if step])
    kept.stamp(
        env[CAMPAIGN].concat(*campaigns.values()),
        [r for r in campaign_rows if r["id"] in campaigns],
    )
    kept.stamp(env[STEP].concat(*(steps[r["id"]] for r in step_rows if steps[r["id"]])),
               [r for r in step_rows if steps[r["id"]]])  # fmt: skip
    give_access()
    compare_audience(campaigns, same)
    say()
