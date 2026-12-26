"""The participants of Enterprise's Marketing Automation, after marketing.py brought its campaigns.

    marketing_participant   automation.record, tests too (marked as a test: no job runs those)
    marketing_trace         automation.record.step, tied to its mailing.trace: the figures of an
                            activity are counted on those

With SQL, so nothing is planned or sent, and thousands take seconds. Nobody gets a mail twice:
what was done is done, and a planned activity stays planned only when it is certain that it
still has to run. Any other is cancelled with its reason, and counted in the report.

The states below are what a database of 17.0 to 19.0 is taken to hold. One that is not in them is
named in the report, and what has it is cancelled.
"""

from collections import Counter

from psycopg2.extras import execute_values

PARTICIPANT = ("running", "completed", "unlinked")
TRACE = {
    "scheduled": "scheduled", "processed": "done", "rejected": "rejected", "error": "error",
    "canceled": "cancel", "cancelled": "cancel",
}  # fmt: skip

cr = env.cr
count = Counter()
NOTES = """
twice|{} participants were in a campaign twice for one record. One goes on, the others are history.
over|{} planned activities were of participants who had finished: cancelled, so nobody is surprised.
again|{} activities were planned for a participant who had them planned or done: cancelled.
went|{} activities were still planned although their mail had gone: an error to look at, not sent
 again.
dated|{} planned activities had no date. They count from the activity before them.
state|{} participants or activities had a state we do not know ({}): their planned activities are
 cancelled.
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


def column(table, name, kind):
    """The column `name` of the kept `table`, called t in the query, or nothing."""
    return f't."{name}"' if name in kept.columns(table) else f"NULL::{kind}"


def find_records(campaigns):
    """mk_record: where the record of each participant is now."""
    fill("mk_record", "model text, old int, new int, PRIMARY KEY (model, old)", [])
    for model in {c.model for c in campaigns.values()}:
        ours = [old for old, c in campaigns.items() if c.model == model]
        ids = f"SELECT DISTINCT res_id FROM {PARTICIPANTS} WHERE campaign_id = ANY(%s)"
        if kept._tables.get(model.replace(".", "_"), ("", ""))[1] == "table":
            wanted = [(model, i) for (i,) in fetch(ids, [ours])]
            now = {
                old: new for (_, old), (there, new) in kept.now(wanted).items() if there == model
            }
            if now:
                execute_values(cr._obj, "INSERT INTO mk_record VALUES %s",
                               [(model, o, n) for o, n in now.items()])  # fmt: skip
            continue
        cr.execute(
            f'INSERT INTO mk_record SELECT %s, r.id, r.id FROM "{env[model]._table}" r '
            f"WHERE r.id IN ({ids})",
            [model, ours],
        )
    cr.execute("ANALYZE mk_record")


def load_participants(campaigns):
    find_records(campaigns)
    test = f"coalesce({column('marketing_participant', 'is_test', 'bool')}, false)"
    # Two for one record: the one that came furthest goes on.
    cr.execute(
        f"""
        CREATE TEMP TABLE mk_person ON COMMIT DROP AS
        SELECT t.id AS old, t.id + (SELECT coalesce(max(id), 0) FROM automation_record) AS new,
               c.new AS campaign, c.model, r.new AS res, t.state, {test} AS is_test,
               NOT {test} AND r.new IS NOT NULL AND row_number() OVER (
                 PARTITION BY c.new, r.new, {test} ORDER BY coalesce(d.n, 0) DESC,
                 t.state = 'running' DESC, t.id) > 1 AS twice,
               t.create_uid, t.create_date, t.write_uid, t.write_date
          FROM {PARTICIPANTS} t JOIN mk_campaign c ON c.old = t.campaign_id
          LEFT JOIN mk_record r ON r.model = c.model AND r.old = t.res_id
          LEFT JOIN (SELECT participant_id, count(*) AS n FROM {TRACES}
                      WHERE state = 'processed' GROUP BY 1) d ON d.participant_id = t.id;
        ALTER TABLE mk_person ADD PRIMARY KEY (old);
        ANALYZE mk_person;
        INSERT INTO automation_record (id, configuration_id, model, res_id, state, is_test,
               is_orphan_record, pan_end_reason, create_uid, create_date, write_uid, write_date)
        SELECT p.new, p.campaign, p.model, CASE WHEN NOT p.twice THEN p.res END, 'done', p.is_test,
               p.twice OR p.res IS NULL,
               CASE WHEN p.res IS NULL THEN 'deleted'
                    WHEN p.twice OR p.state = 'unlinked' THEN 'removed' END,
               a.id, p.create_date, b.id, p.write_date
          FROM mk_person p LEFT JOIN res_users a ON a.id = p.create_uid
          LEFT JOIN res_users b ON b.id = p.write_uid
         ORDER BY p.new"""
    )
    count["twice"] = fetch("SELECT count(*) FROM mk_person WHERE twice")[0][0]
    strange = fetch(
        "SELECT coalesce(state, 'empty'), count(*) FROM mk_person "
        "WHERE state IS NULL OR state <> ALL(%s) GROUP BY 1",
        [list(PARTICIPANT)],
    )
    unknown.update(state for state, _n in strange)
    count["state"] += sum(n for _state, n in strange)


def load_traces():
    """What each participant had and has to get, with how its mail went."""
    said, linked = column("marketing_trace", "state_msg", "text"), kept.has("mailing_trace")
    mails = "SELECT NULL::int AS trace, NULL::int AS mailing LIMIT 0"
    if linked:
        mails = (
            f"SELECT marketing_trace_id AS trace, id AS mailing FROM {kept._from('mailing_trace')}"
        )
    known = ", ".join(f"('{old}', '{new}')" for old, new in TRACE.items())
    cr.execute(
        f"""
        CREATE TEMP TABLE mk_mail ON COMMIT DROP AS
          SELECT DISTINCT ON (l.trace) l.trace, m.trace_status AS status, m.sent_datetime AS sent,
                 m.open_datetime AS opened, m.reply_datetime AS replied,
                 m.links_click_datetime AS clicked
            FROM ({mails}) l JOIN mailing_trace m ON m.id = l.mailing
           ORDER BY l.trace, m.id DESC;
        ALTER TABLE mk_mail ADD PRIMARY KEY (trace);
        ANALYZE mk_mail;
        CREATE TEMP TABLE mk_trace ON COMMIT DROP AS
        SELECT t.id AS old,
               t.id + (SELECT coalesce(max(id), 0) FROM automation_record_step) AS new,
               p.new AS person, p.campaign, t.activity_id, t.parent_id, k.new AS state,
               t.state AS was, {said} AS reason, t.schedule_date AS planned,
               p.is_test, p.res IS NULL AS deleted, p.twice, p.state = 'running' AS goes_on,
               p.res IS NOT NULL AND bool_or(k.new IN ('done', 'error')) OVER (
                 PARTITION BY p.campaign, p.is_test, p.res, t.activity_id) AS had,
               row_number() OVER (PARTITION BY t.participant_id, t.activity_id ORDER BY
                 array_position(ARRAY['done', 'error', 'scheduled'], k.new), t.id) AS nth,
               t.create_uid, t.create_date, t.write_uid, t.write_date
          FROM {TRACES} t JOIN mk_person p ON p.old = t.participant_id
          LEFT JOIN (VALUES {known}) k(old, new) ON k.old = t.state;
        ALTER TABLE mk_trace ADD PRIMARY KEY (old);
        ANALYZE mk_trace;
        CREATE TEMP TABLE mk_end ON COMMIT DROP AS
          SELECT t.old, CASE
                 WHEN t.state IS NULL THEN 'state' WHEN t.state <> 'scheduled' THEN NULL
                 WHEN s.new IS NULL THEN 'kind' WHEN t.deleted THEN 'deleted'
                 WHEN t.twice OR t.had OR t.nth > 1 THEN 'again'
                 WHEN NOT coalesce(t.goes_on, false) THEN 'over'
                 WHEN m.status NOT IN ('cancel', 'error') THEN 'went' END AS why
            FROM mk_trace t LEFT JOIN mk_step s ON s.old = t.activity_id
            LEFT JOIN mk_mail m ON m.trace = t.old;
        ALTER TABLE mk_end ADD PRIMARY KEY (old);
        ANALYZE mk_end;
        INSERT INTO automation_record_step (id, record_id, configuration_id, configuration_step_id,
               name, step_type, trigger_type, state, pan_reason, error_trace, scheduled_date,
               expiry_date, processed_on, is_test, do_not_wait, pan_not_sent, pan_run,
               parent_position, mail_status, mail_opened_on, mail_clicked_on, mail_replied_on,
               create_uid, create_date, write_uid, write_date)
        SELECT t.new, t.person, t.campaign, CASE WHEN t.nth = 1 THEN s.new END,
               coalesce(s.name, 'Deleted activity'), s.step_type, coalesce(s.trigger_type, 'start'),
               CASE WHEN e.why = 'went' THEN 'error' WHEN e.why IS NOT NULL THEN 'cancel'
                    ELSE t.state END,
               left(coalesce(CASE e.why
                 WHEN 'state' THEN 'Unknown state: ' || coalesce(t.was, 'empty')
                 WHEN 'kind' THEN 'This activity has no place here'
                 WHEN 'deleted' THEN 'Record deleted' WHEN 'again' THEN 'It was planned twice'
                 WHEN 'over' THEN 'The participant had finished'
                 WHEN 'went' THEN 'It may have gone out: check before you retry'
                 END, t.reason), 500),
               CASE WHEN t.state = 'error' THEN t.reason END, t.planned,
               CASE WHEN t.state = 'scheduled' AND e.why IS NULL THEN t.planned + s.expiry END,
               CASE WHEN t.state <> 'scheduled' OR e.why IS NOT NULL OR t.state IS NULL
                    THEN coalesce(m.sent, t.write_date, t.planned, t.create_date) END,
               t.is_test, false, false, 0, 0,
               CASE WHEN NOT s.mails OR t.state <> 'done' THEN NULL
                    WHEN m.status IN ('open', 'reply', 'bounce') THEN m.status
                    WHEN m.status IN ('cancel', 'error') THEN NULL ELSE 'sent' END,
               m.opened, m.clicked, m.replied, a.id, t.create_date, b.id, t.write_date
          FROM mk_trace t JOIN mk_end e ON e.old = t.old
          LEFT JOIN mk_step s ON s.old = t.activity_id
          LEFT JOIN mk_mail m ON m.trace = t.old LEFT JOIN res_users a ON a.id = t.create_uid
          LEFT JOIN res_users b ON b.id = t.write_uid
         ORDER BY t.new;
        UPDATE automation_record_step n SET parent_id = p.new
          FROM mk_trace t JOIN mk_trace p ON p.old = t.parent_id WHERE n.id = t.new;
        WITH RECURSIVE deep(id, at) AS (
          SELECT n.id, 0 FROM automation_record_step n JOIN mk_trace t ON t.new = n.id
           WHERE n.parent_id IS NULL
          UNION ALL SELECT n.id, d.at + 1 FROM deep d JOIN automation_record_step n
             ON n.parent_id = d.id)
        UPDATE automation_record_step n SET parent_position = d.at
          FROM deep d WHERE d.id = n.id AND d.at > 0"""
    )
    # Planned without a date, and it does not wait for the recipient: nothing would ever run it.
    cr.execute(
        """
        UPDATE automation_record_step n
           SET scheduled_date = coalesce(b.processed_on, r.create_date) + s.wait,
               expiry_date = coalesce(b.processed_on, r.create_date) + s.wait + s.expiry
          FROM mk_trace t JOIN mk_step s ON s.old = t.activity_id
          JOIN automation_record r ON r.id = t.person
          LEFT JOIN mk_trace p ON p.old = t.parent_id
          LEFT JOIN automation_record_step b ON b.id = p.new
         WHERE n.id = t.new AND n.state = 'scheduled' AND n.scheduled_date IS NULL
           AND NOT s.waits"""
    )
    count["dated"] = cr.rowcount
    cr.execute(
        """
        UPDATE automation_record r SET state = 'run' WHERE EXISTS (SELECT 1 FROM
          automation_record_step n WHERE n.record_id = r.id AND n.state = 'scheduled');
        SELECT setval(pg_get_serial_sequence('automation_record', 'id'), max(id))
          FROM automation_record HAVING max(id) IS NOT NULL;
        SELECT setval(pg_get_serial_sequence('automation_record_step', 'id'), max(id))
          FROM automation_record_step HAVING max(id) IS NOT NULL"""
    )
    for why, n in fetch("SELECT why, count(*) FROM mk_end WHERE why IS NOT NULL GROUP BY 1"):
        if why not in ("kind", "deleted"):
            count[why] += n
    unknown.update(s for (s,) in fetch(
        "SELECT DISTINCT coalesce(was, 'empty') FROM mk_trace WHERE state IS NULL"))  # fmt: skip


def link_mails():
    """A mail that went belongs to the activity it went for: the figures are counted on it. The
    ones of an activity that got a copy of a shared mail (marketing.py) belong to that copy."""
    if not kept.has("mailing_trace"):
        return
    rows = f"{kept._from('mailing_trace')} l JOIN mk_trace t ON t.old = l.marketing_trace_id"
    cr.execute(
        f"""
        UPDATE mailing_trace m SET pan_record_step_id = t.new FROM {rows} WHERE m.id = l.id;
        UPDATE mailing_trace m SET mass_mailing_id = c.mailing FROM {rows}
          JOIN mk_step c ON c.old = t.activity_id
         WHERE m.id = l.id AND c.mailing <> c.was AND m.mass_mailing_id = c.was;
        UPDATE link_tracker_click k SET mass_mailing_id = m.mass_mailing_id
          FROM mailing_trace m JOIN mk_step c ON c.mailing = m.mass_mailing_id
         WHERE k.mailing_trace_id = m.id AND c.mailing <> c.was AND k.mass_mailing_id = c.was"""
    )
    kept.carried("mailing_trace", [i for (i,) in fetch(f"SELECT l.id FROM {rows}")])


def write_down():
    for old, new, table, name in (
        ("marketing.participant", "automation.record", "mk_person", "marketing_participant"),
        ("marketing.trace", "automation.record.step", "mk_trace", "marketing_trace"),
    ):
        some = fetch(
            f"SELECT DISTINCT p.old, p.new FROM {table} p JOIN (SELECT res_id FROM mail_message "
            "WHERE model = %s UNION SELECT res_id FROM ir_attachment WHERE res_model = %s) m "
            "ON m.res_id = p.old",
            [f"oom:{old}"] * 2,
        )
        if some:
            kept.chatter(old, new, dict(some))
        cr.execute(
            f"INSERT INTO {kept.SCHEMA}.moved SELECT %s, old, %s, new FROM {table} "
            "ON CONFLICT DO NOTHING",
            [old, new],
        )
        kept.carried(name, [i for (i,) in fetch(f"SELECT old FROM {table}")])


def know_steps():
    """mk_step: every activity of a campaign that came, `new` empty for one without a place."""
    now, rows = here("marketing.activity"), []
    for row in kept.rows("marketing_activity"):
        if row["campaign_id"] not in campaigns:
            continue
        old, step = row["id"], env["automation.configuration.step"].browse(now.get(row["id"]))
        if not step:
            name = f"Activity {old} ({row.get('activity_type') or 'empty'})"
            trigger = "after_step" if row.get("parent_id") else "start"
            rows.append((old, None, name, None, trigger, False, False, None, None, None, None))
            continue
        lasts = f"{step.expiry_interval} {step.expiry_interval_type}" if step.expiry else None
        rows.append((
            old, step.id, step.name, step.step_type, step.trigger_type, step.step_type in MAILS,
            step._pan_waits(), f"{step.trigger_interval} {step.trigger_interval_type}", lasts,
            row.get("mass_mailing_id"), step.pan_mailing_id.id or None,
        ))  # fmt: skip
    fill(
        "mk_step",
        """old int PRIMARY KEY, new int, name text, step_type text, trigger_type text,
         mails bool, waits bool, wait interval, expiry interval, was int, mailing int""",
        rows,
    )


def here(model):
    return dict(fetch(f"SELECT old, new FROM {kept.SCHEMA}.moved WHERE model = %s", [model]))


unknown = set()
MAILS = {*env["automation.configuration"]._pan_mailing_step_types(), "sms"}
campaigns = {old: env["automation.configuration"].browse(new)
             for old, new in here("marketing.campaign").items()}  # fmt: skip
if campaigns and kept.has("marketing_participant") and not here("marketing.participant"):
    PARTICIPANTS, TRACES = kept._from("marketing_participant"), kept._from("marketing_trace")
    fill("mk_campaign", "old int PRIMARY KEY, new int, model text",
         [(old, c.id, c.model) for old, c in campaigns.items()])  # fmt: skip
    know_steps()
    load_participants(campaigns)
    load_traces()
    link_mails()
    write_down()
    env.invalidate_all()
    for entry in NOTES.replace("\n ", " ").strip().splitlines():
        key, text = entry.split("|")
        if count[key]:
            text = text.format(count[key], ", ".join(sorted(unknown)))
            kept.note(f"Marketing Automation: {text}")
