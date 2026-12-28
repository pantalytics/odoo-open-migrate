from datetime import datetime, timedelta

Ticket = env["helpdesk.ticket"].with_context(active_test=False)
tickets = Ticket.search([])
assert sorted(tickets.ids) == [101, 102, 103, 104, 105], tickets.ids
oven, invoice, gone, away, inside = (Ticket.browse(i) for i in range(101, 106))

# the ticket
assert (oven.number, invoice.number, gone.number) == ("00101", "00102", "00104")
assert oven.display_name == "00101 - Oven stays cold"
assert oven.partner_id.id == 9011 and oven.commercial_partner_id.id == 9010
assert oven.pan_partner_phone == "+31 10 000 0002" and oven.access_token == "token-101"
assert oven.email_cc == "boss@windmill.example.com"
assert oven.user_id.login == "rowan" and oven.create_uid.login == "rowan"
assert (oven.priority, oven.kanban_state, oven.color) == ("1", "blocked", 2)
assert oven.category_id.name == "Question"
assert "utm.medium" not in env or oven.channel_id.name == "Email"
assert oven.tag_ids.mapped("name") == ["Oven"] and len(invoice.tag_ids) == 2
assert dict(oven.properties) == {"a1b2c3d4e5f60718": "SN-0001"}, oven.properties
assert invoice.create_date == datetime(2024, 3, 1, 8, 30)
assert invoice.closed_date == datetime(2024, 3, 4, 10) and invoice.closed
assert invoice.write_date == datetime(2024, 3, 4, 10), invoice.write_date
assert not gone.partner_id and gone.partner_name == "Jo Gone" and not gone.user_id
assert not away.active and not away.team_id and away.priority == "0"

# the setup: the backup's own, and only that
teams = env["helpdesk.ticket.team"].search([])
assert teams.mapped("name") == ["Customer Care", "Repairs"], teams.mapped("name")
care, repairs = teams
if "is_published" in teams._fields:  # with the form on the website
    assert care.is_published and not repairs.is_published, "nobody outside hears of a private team"
    assert any("not for customers had a website form" in n for n in said), said
assert care.alias_name == "support" and repairs.alias_name == "repairs"
assert repairs.alias_contact == "partners"
assert care.user_ids.mapped("login") == ["rowan", "sky"] and care.use_sla
assert care.pan_assign_method == "round_robin" and repairs.pan_assign_method == "tags"
assert repairs.pan_private and not care.pan_private
assert care.create_date == datetime(2023, 1, 2, 8)
stages = env["helpdesk.ticket.stage"].search([])
names = ["New", "In Progress", "On Hold", "Solved", "Cancelled", "Taken off the team"]
assert stages.mapped("name") == names, stages.mapped("name")
assert len(set(stages.mapped("sequence"))) == 6
assert stages.filtered("closed").mapped("name") == ["Solved", "Cancelled"]
assert stages.filtered("unattended").name == "New"
assert stages.filtered("close_from_portal").name == "Solved"
assert [bool(s.mail_template_id) for s in stages] == [True, False, False, True, False, True]
received, solved, shop = stages.mapped("mail_template_id")
assert received.name == "Ticket: Received" and received.auto_delete, received.name
assert received._render_field("subject", [101])[101] == "We have it: 00101"
assert "team_id.alias_email or" in received.email_from
assert (
    "Our words for" in received.body_html
    and "00101" in received._render_field("body_html", [101])[101]
)
assert solved == env.ref("helpdesk_mgmt.closed_ticket_template")
assert received.use_default_to and not shop.use_default_to
assert shop.email_to == "shop@helpdesk.example.com"
assert sorted(shop.attachment_ids.mapped("name")) == ["map.txt", "terms.txt"]
assert received.attachment_ids.name == "terms.txt", "a file two templates send"
for mail in received | shop:  # each has its own, so deleting one mail takes no file of the other
    assert set(mail.attachment_ids.mapped("res_id")) == {mail.id}
    assert set(mail.attachment_ids.mapped("res_model")) == {"mail.template"}
# a stage no team had is not a stage of every team
assert care._get_applicable_stages() == stages[:5] and len(repairs._get_applicable_stages()) == 4
nobody = env["helpdesk.ticket.stage"].search([("active", "=", False), ("id", ">", stages[0].id)])
assert "Nobody uses it" in nobody.mapped("name") and inside.stage_id == stages[5]

# customers see what they saw: not the tickets of a team that was for colleagues
assert care.pan_portal_visible and care.show_in_portal
assert not repairs.pan_portal_visible and not repairs.show_in_portal
kim = env["res.users"].browse(9011)
assert kim.share and sorted(Ticket.with_user(kim).search([]).ids) == [101, 102, 104]
assert inside.attachment_ids.name == "inside.txt" and not inside.with_user(kim).has_access("read")
assert not repairs.close_inactive_tickets and repairs.inactive_tickets_day_limit_closing == 10
assert repairs.closing_ticket_stage.name == "Solved"

# SLAs, with the outcome they had
slas = env["helpdesk.sla"].search([], order="id")
assert slas.mapped("name") == ["Answer in 90 minutes", "Solve in two days"]
assert (slas[0].hours, slas[0].pan_minutes) == (1, 30) and slas[0].stage_id.name == "In Progress"
assert slas[1].ignore_stage_ids.name == "On Hold"
old = env["helpdesk.sla"].search([("active", "=", False), ("name", "=", "Old policy")])
assert old.tag_ids.name == "Oven"
assert oven.filtered_domain(eval(old.domain)) == oven.browse()
assert (oven | invoice).filtered_domain(eval(old.domain)[1:]) == (oven | invoice)
answer, solve = oven.ticket_sla_ids.sorted("id")
assert answer.state == "expired" and answer.pan_reached_date and answer.pan_breach_notified
assert solve.state == "in_progress" and oven.pan_sla_deadline == solve.deadline
assert invoice.ticket_sla_ids.state == "accomplished" and invoice.pan_sla_status == "done"
assert gone.ticket_sla_ids.sorted("id").mapped("state") == ["on_hold", "expired"]
assert solve.pan_warning_date and solve.pan_warning_date < solve.deadline
# OCA recounts to the same deadline, give or take a working-hours edge
deadline = solve.deadline
env.add_to_compute(solve._fields["deadline"], solve)
env.flush_all()
off = abs(solve.deadline - deadline)
assert off < timedelta(days=4), off
hours = care.resource_calendar_id.get_work_hours_count(*sorted((deadline, solve.deadline)))
assert hours < 0.02, hours

# chatter, file, follower, activity, rating
assert len(oven.message_ids) == 3, oven.message_ids.mapped("body")
assert abs(oven.pan_first_response_date - oven.last_stage_update) < timedelta(minutes=1)
assert oven.attachment_ids.name == "oven.txt"
assert oven.message_partner_ids.ids == [9011] and care.message_partner_ids.id == 9001
assert oven.activity_ids.summary == "Order a fuse"
rating = env["rating.rating"].search([("res_model", "=", "helpdesk.ticket")])
assert rating.res_id == 102 and rating.feedback == "Quick and kind"
assert rating.parent_res_id == care.id and invoice.rating_last_value == 5

# nothing went out, and the job for SLAs stays quiet about what was already missed
assert not env["mail.mail"].search([("model", "=", "helpdesk.ticket")])
env["helpdesk.ticket.sla"]._cron_pan_sla_check()
assert not Ticket.search([]).activity_ids.filtered(lambda a: "SLA" in (a.summary or ""))

# the people can work: the next ticket goes on in number, team, stage, assignee
rowan = env["res.users"].browse(9001)
assert rowan.has_group("helpdesk_mgmt.group_helpdesk_user")
assert not rowan.has_group("helpdesk_mgmt.group_helpdesk_manager")
assert env["res.users"].browse(9002).has_group("helpdesk_mgmt.group_helpdesk_manager")
new = Ticket.with_user(rowan).create(
    {"name": "Fresh", "description": "<p>Now.</p>", "team_id": care.id, "priority": "1"}
)
assert new.number == "00105" and new.id > 105, (new.number, new.id)
assert new.stage_id.name == "New" and new.user_id.login == "sky", new.user_id.login
assert set(new.ticket_sla_ids.sla_id.mapped("name")) == set(slas.mapped("name"))

if "sale_order_ids" in Ticket._fields:
    assert oven.sale_order_ids.name == "S6001"
if "ticket_id" in env["account.analytic.line"]._fields if "account.analytic.line" in env else False:
    assert oven.timesheet_ids.ids == [7001] and oven.total_hours == 1.5
    assert oven.timesheet_ids.ticket_partner_id.id == 9011
# the fields the customer made are on the ticket, with what they said
assert oven.x_studio_floor == "Second" and oven.x_kind == "gas" and oven.x_cost == 12.5
assert oven.x_machine_id.id == 9010 and not invoice.x_machine_id, "that contact is gone"
assert str(oven.x_next) == "2024-05-01" and oven.x_about == invoice
assert dict(Ticket._fields["x_kind"].selection) == {"gas": "Gas", "power": "Power"}
assert oven.with_context(lang="en_US").x_label == "Big"
env.cr.execute("SELECT x_label ->> 'nl_NL' FROM helpdesk_ticket WHERE id = 101")
assert env.cr.fetchone() == ("Groot",)
assert sorted(oven.x_people.ids) == [9010, 9011] and not invoice.x_people
assert env["res.partner"].browse(9010).x_ticket_id == invoice
assert oven.x_contact_ids.ids == [9011]
assert "x_total" not in Ticket._fields, "worked out by a formula: in the export, and named"
env.cr.execute("SELECT name FROM oom_enterprise.fields WHERE state = 'manual' ORDER BY 1")
assert env.cr.fetchall() == [("x_ok",), ("x_total",)]
assert "x_ok" not in Ticket._fields, "the question of a worksheet"
machine = [n for n in said if "x_machine_id" in n]
assert len(machine) == 1 and "with its value on 1 record." in machine[0], machine
assert any("Floor (x_studio_floor) was required" in n for n in said), said
# what is switched off is no loss; what was on is named
off = ("auto_close_day", "assign_method", "x_studio_floor has no place")
assert not [n for n in said if any(o in n for o in off)], said

# what Open Helpdesk has beside OCA's
line = repairs.pan_tag_line_ids
assert line.tag_ids.mapped("name") == ["Oven"] and line.user_ids.login == "sky"  # one is gone
assert not care.pan_tag_line_ids
if "pan_sms_template_id" in stages._fields:
    text = stages[1].pan_sms_template_id
    assert text._render_field("body", [101])[101] == "We work on 00101" and text.name == "Busy"
    assert not stages[2].pan_sms_template_id
    assert any("A stage sent a text message that does not work" in n for n in said), said
if "stock.picking" in env:
    assert env["stock.picking"].browse(8001).pan_ticket_id == oven
    assert repairs.pan_use_returns and not care.pan_use_returns
assert oven.pan_first_response_hours is not False and oven.pan_respond_count >= 1

# a private team stays private: who is no member does not see its tickets
rowan, sky = (env["res.users"].search([("login", "=", n)]) for n in ("rowan", "sky"))
hidden = env["helpdesk.ticket"].create({"name": "Quiet", "description": "-", "team_id": repairs.id})
assert not hidden.with_user(rowan).search([("id", "=", hidden.id)])
assert hidden.with_user(sky).search([("id", "=", hidden.id)])
assert oven.with_user(rowan).search([("id", "=", oven.id)])
env.cr.rollback()
