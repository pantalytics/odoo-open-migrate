from datetime import date, datetime

from odoo.exceptions import UserError, ValidationError
from odoo.tools import html2plaintext

cr = env.cr
orders = {o.pan_source_id: o for o in env["fsm.order"].with_context(active_test=False).search([])}
Template = env["pan.fsm.worksheet.template"].with_context(active_test=False)
boiler, old = (Template.search([("name", "=", n)]) for n in ("Boiler sheet", "Old sheet"))
assert len(Template.search([])) == 2, "the one of a quality check stays out"
assert boiler.active and boiler.sequence == 3 and boiler.company_id.id == 1
assert not old.active and boiler.create_date == datetime(2023, 1, 1, 8)

# The questions, in the order of the form as Studio left it.
asked = [(q.name, q.question_type) for q in boiler.question_ids.sorted("sequence")]
assert asked == [
    ("Before", "heading"), ("Valve closed", "check"), ("Pressure in bar", "number"),
    ("Serial number", "text"), ("Radiators", "number"), ("Condition", "choice"),
    ("Pictures", "heading"), ("Photo of the label", "photo"), ("Second photo", "photo"),
    ("Parts used", "long_text"), ("Next visit", "date"), ("Gas on at", "text"),
    ("Helped by", "text"), ("Kinds", "long_text"), ("Remarks", "long_text"),
    ("Tenant", "signature"),
], asked  # fmt: skip
questions = {q.name: q for q in boiler.question_ids}
assert questions["Pressure in bar"].required and not questions["Serial number"].required
assert questions["Valve closed"].help == "Turn it right"
assert questions["Condition"].option_ids.mapped("name") == ["Good", "Bad", "Bad (c)"]

# What was filled in on the job that is done.
done = orders[9401]
sheets = {s.template_id: s for s in done.pan_worksheet_ids}
assert set(sheets) == {boiler, old} and done.is_closed and done.signed_by == "Pat Porter"
answers = {a.name: a for a in sheets[boiler].answer_ids}
assert answers["Valve closed"].value_check == "yes"
assert answers["Pressure in bar"].value_number == 1.75
assert answers["Radiators"].number_filled and answers["Radiators"].value_number == 0
assert answers["Condition"].choice_id.name == "Bad (c)"
assert answers["Next visit"].value_date == date(2025, 4, 1)
assert answers["Gas on at"].value_text.startswith("2024-04-01 "), answers["Gas on at"].value_text
assert answers["Serial number"].value_text == "SN 12"
assert answers["Remarks"].value_text.split() == ["All", "*fine*", "See", "you"]
assert answers["Helped by"].value_text == "Sam Fitter"
assert set(answers["Kinds"].value_text.splitlines()) == {"Heating", "Cellar"}
assert answers["Parts used"].value_text == "Part: Valve, Pieces: 2\nPart: Seal, Pieces: 1"
assert answers["Photo of the label"].photo and answers["Tenant"].signature
assert answers["Second photo"].question_type == "text", "a file that is no picture"
assert answers["Certificate"].value_text == "cert.pdf"
assert answers["Old remark"].value_text == "from before", "on no form, and still an answer"
assert all(a.question_id == questions[n] for n, a in answers.items() if n in questions)
assert sheets[boiler].create_date == datetime(2024, 4, 1, 9, 30)
assert sheets[boiler].create_uid.id == 9102 and not any(a.filled_on for a in answers.values())
assert sheets[old].answer_ids.value_text == "First line\nSecond line"
files = env["ir.attachment"].search([("res_model", "=", "fsm.order"), ("res_id", "=", done.id)])
assert {"cert.pdf", "Second photo", "x_file", "loose.txt"} <= set(files.mapped("name")), files
assert "Looked at it" in "".join(done.message_ids.mapped("body"))
assert not env["mail.mail"].search([]), "nobody is mailed"

# The open one: half filled in, with a choice that is off the list. The next one is empty.
half = {a.name: a for a in orders[9402].pan_worksheet_ids.answer_ids}
assert half["Valve closed"].value_check == "no" and not half["Pressure in bar"].number_filled
assert half["Condition"].choice_id.name == "z" and len(half["Condition"].choice_ids) == 4
assert half["Helped by"].value_text == "res.partner 999999"
assert "Certificate" not in half and "Old remark" not in half
empty = orders[9403].pan_worksheet_ids
assert empty.template_id == boiler and len(empty.answer_ids) == 16 and empty.progress[0] == "0"
assert not orders[9404].pan_worksheet_ids and 9405 not in orders

text = "\n".join(said)
for words in (
    "Worksheets of quality checks have no place here: 1 templates and 2 filled in",
    "3 filled in worksheets", "1 jobs still to do", "1 finished jobs", "1 filled in worksheets are of",
    "4 questions of a worksheet are a text", "1 questions of a worksheet showed", "1 pictures",
    "1 signatures", "1 numbers", "1 projects gave", "2 files",
):  # fmt: skip
    assert words in text, (words, text)

# The report has all of it.
report = env.ref("pan_field_service.action_report_work_order")
html = report._render_qweb_html(report.report_name, done.ids)[0].decode()
page = html2plaintext(html)
for words in ("Boiler sheet", "Pressure in bar", "SN 12", "from before", "cert.pdf", "Valve"):
    assert words in page, (words, page)

# The work goes on: a new job of this kind gets the worksheet, and somebody fills it in.
env["fsm.order"].invalidate_model()
kind = env["fsm.order.type"].search([("name", "=", "On-site visits")])
assert kind.pan_worksheet_template_ids == boiler
new = env["fsm.order"].create({"location_id": done.location_id.id, "type": kind.id})
sheet = new.pan_worksheet_ids
assert sheet.template_id == boiler
sam = env["res.users"].browse(9102)
mine = {a.name: a.with_user(sam) for a in empty.answer_ids}
mine["Pressure in bar"].write({"value_number": 2.5})
mine["Valve closed"].write({"value_check": "yes"})
mine["Condition"].write({"choice_id": mine["Condition"].choice_ids[0].id})
assert mine["Pressure in bar"].filled_by_id == sam and mine["Condition"].answer == "Good"
try:
    with cr.savepoint():
        mine["Serial number"].write({"value_check": "yes"})
except (UserError, ValidationError):
    pass
else:
    raise AssertionError("an answer of another kind was taken")
cr.rollback()
