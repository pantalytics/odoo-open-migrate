# ---- marketing automation: a welcome in three steps, and one about tickets
rowan.write({GROUPS: [(4, env.ref("marketing_automation.group_marketing_automation_user").id)]})
readers = new("mailing.list", name="Readers")
people = env["mailing.contact"].create(
    [
        {"name": f"Reader {n}", "email": f"reader{n}@list.example.com", "list_ids": readers.ids}
        for n in range(1, 5)
    ]
)
people[3].subscription_ids.opt_out = True


def campaign(title, model, domain, state, **more):
    model_id = env["ir.model"]._get_id(model)
    values = {"title": title, "user_id": rowan.id, "domain": domain, "state": state, **more}
    return new("marketing.campaign", model_id=model_id, model_name=model, **values)


def activity(
    of, name, trigger, kind="email", after=None, number=0, unit="hours", mail=None, **more
):
    if mail:
        more["mass_mailing_id"] = mail.id
    elif kind in ("email", "sms"):
        more["mass_mailing_id"] = new(
            "mailing.mailing",
            subject=name,
            mailing_type="sms" if kind == "sms" else "mail",
            body_plaintext=name,
            body_html=f"<p>{name}</p>",
            mailing_model_id=of.model_id.id,
            mailing_domain="[]",
            use_in_marketing_automation=True,
            campaign_id=of.utm_campaign_id.id,
            email_from="news@list.example.com",
        ).id
        at(env["mailing.mailing"].browse(more["mass_mailing_id"]), state="sending")
    return new(
        "marketing.activity",
        campaign_id=of.id,
        name=name,
        trigger_type=trigger,
        activity_type=kind,
        parent_id=after and after.id,
        interval_number=number,
        interval_type=unit,
        **more,
    )


def step(who, what, state, after=None, went=None, **more):
    made = new(
        "marketing.trace",
        participant_id=who.id,
        res_id=who.res_id,
        activity_id=what.id,
        parent_id=after and after.id,
        state=state,
        **more,
    )
    if went:
        env["mailing.trace"].create(
            {
                "trace_type": "sms" if what.activity_type == "sms" else "mail",
                "sms_number": "+32470000001" if what.activity_type == "sms" else False,
                "model": who.model_name,
                "res_id": who.res_id,
                "email": env[who.model_name].browse(who.res_id).email,
                "mass_mailing_id": what.mass_mailing_id.id,
                "trace_status": went,
                "sent_datetime": now - timedelta(days=3),
                "open_datetime": now - timedelta(days=2) if went == "open" else False,
                "marketing_trace_id": made.id,
            }
        )
    return made


def participants(of, records, state="running"):
    model = {"model_id": of.model_id.id, "model_name": of.model_name}
    return [
        new("marketing.participant", campaign_id=of.id, res_id=r.id, state=state, **model)
        for r in records
    ]


noted = new(
    "ir.actions.server",
    name="Note the reader",
    model_id=env["ir.model"]._get_id("mailing.contact"),
    state="code",
    code="record.write({'company_name': 'noted'})",
)
welcome = campaign(
    "Welcome, reader",
    "mailing.contact",
    f"[('list_ids', 'in', {readers.ids})]",
    "running",
    unique_field_id=env["ir.model.fields"]._get("mailing.contact", "email_normalized").id,
)
hello = activity(welcome, "Hello reader", "begin")
more_news = activity(welcome, "More for you", "mail_open", after=hello, number=1, unit="days")
note = activity(
    welcome, "Note them", "mail_not_open", "action", hello, 5, "days", server_action_id=noted.id
)
first, second, third = participants(welcome, people[:3])
sent = step(first, hello, "processed", went="open", schedule_date=now - timedelta(days=3))
step(first, more_news, "scheduled", sent, schedule_date=now - timedelta(days=1))
step(first, note, "canceled", sent, state_msg="Opened")
sent = step(second, hello, "processed", went="sent", schedule_date=now - timedelta(days=3))
step(second, more_news, "scheduled", sent)
step(second, note, "scheduled", sent, schedule_date=now + timedelta(days=2))
step(third, hello, "scheduled", schedule_date=now - timedelta(days=1))
old = campaign("Old welcome", "mailing.contact", "[]", "stopped", active=False)
# The same mail in both: what it sent for this one has to stay with this one.
old_hello = activity(old, "Old hello", "begin", mail=hello.mass_mailing_id)
(once,) = participants(old, people[:1], "completed")
step(once, old_hello, "processed", went="open", schedule_date=now - timedelta(days=30))
# A list or something that is no list, and a filter that names the user. The list 'Others' on the
# mail was no condition of who gets in.
people[0].company_name = "Bakery"
baker = env["mailing.contact"].create({"name": "No reader", "company_name": "Bakery"})
either = campaign(
    "Readers or bakers",
    "mailing.contact",
    f"['|', ('list_ids', 'in', {readers.ids}), ('company_name', '=', 'Bakery')]",
    "draft",
)
asked = activity(either, "Hello all", "begin")
asked.mass_mailing_id.contact_list_ids = new("mailing.list", name="Others")
activity(
    campaign("My readers", "mailing.contact", "[('create_uid', '=', user.id)]", "draft"),
    "Hello mine",
    "begin",
)
# Texts, about contacts: one was clicked, one was not delivered.
texts = campaign("Text them", "res.partner", "[('phone', '!=', False)]", "running")
text = activity(texts, "First text", "begin", "sms")
clicked = activity(texts, "Second text", "sms_click", "sms", after=text)
for who, went in zip(participants(texts, bakery | kim), ("sent", "bounce"), strict=True):
    sent = step(who, text, "processed", went=went, schedule_date=now - timedelta(days=3))
    step(who, clicked, "scheduled" if went == "sent" else "canceled", sent)
# About records of an app that goes: their ids are others afterwards.
tickets = campaign("Ask about tickets", "helpdesk.ticket", "[]", "running")
closing = new(
    "ir.actions.server",
    name="Say thanks",
    model_id=env["ir.model"]._get_id("mail.message"),
    state="code",
    code="pass",
)
ask = activity(tickets, "Say thanks", "begin", "action", server_action_id=closing.id)
for who in participants(tickets, oven | secret, "completed"):
    step(who, ask, "processed", schedule_date=now - timedelta(days=3))
# Odoo's demo file of SMS Marketing clicks again on every update; a customer has no demo data.
env["ir.module.module"].search([("name", "=", "mass_mailing_sms")]).demo = False
