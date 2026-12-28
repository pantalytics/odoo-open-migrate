"""What was filled in on Enterprise's worksheets of quality checks, after quality_checks.py.

    a record of a design's model  `questions` and `answers` of its pan.quality.check
    its pictures and signature    files of the check, as its messages are messages of the check

An open check asks what its template asks. The result of a check stays what it was, whatever the
answers say: a box nobody ticked is no answer, for there an empty box and a no were the same.
"""

from collections import Counter

from psycopg2.extras import Json

CHECK = "pan.quality.check"
env = env(context={**env.context, "active_test": False, "tracking_disable": True}, su=True)
cr = env.cr
count = Counter()


def asked_of(questions):
    """The questions as a check keeps them."""
    return [
        {"name": label_of(q), "answer_type": q["answer"], "minimum": 0, "maximum": 0,
         "unit": False, "required": False}
        for q in questions
    ]  # fmt: skip


def answer(design, question, row):
    value, state = row.get(question["name"]), "none"
    if question["answer"] == "pass_fail":
        count["box"] += value is not True
        value = state = "pass" if value else None
    elif question["answer"] == "text" and question["kind"] == "choice":
        value = options_of(question).get(value, value) or None
    elif question["answer"] == "text":
        value = design.text(question, row) or None
    return {"name": label_of(question), "value": value, "state": state or "none"}


def give_files(design, checks):
    """A file of a field is a file of the check now, with the question as its name."""
    fields = {f["name"]: f for f in ASKED.get(design.model, [])}
    for (row, name), file in design.files.items():
        if row in checks and name in fields:
            called = label_of(fields[name])
            cr.execute(
                "UPDATE ir_attachment SET res_model = %s, res_id = %s, res_field = NULL, "
                "name = %s WHERE id = %s",
                (CHECK, checks[row], called, file.id),
            )
            count["file"] += 1


def load(design, questions, link):
    said = Json(asked_of(questions))
    rows = {r["id"]: r for r in design.rows if r.get(link) in checks}
    count["nowhere"] += len(design.rows) - len(rows)
    for row in rows.values():  # of two on one check the last one counts
        answers = Json([answer(design, q, row) for q in questions])
        cr.execute(
            "UPDATE pan_quality_check SET questions = %s, answers = %s WHERE id = %s",
            (said, answers, checks[row[link]]),
        )
    of = {i: checks[r[link]] for i, r in rows.items()}
    give_files(design, of)
    kept.chatter(design.model, CHECK, of)
    kept.carried(design.table, list(rows))
    count["done"] += len(rows)
    env.invalidate_all()


def ask_the_rest():
    """A check with a worksheet nobody filled in: what its template asks."""
    empty = env[CHECK].search([("test_type", "=", "worksheet"), ("template_id", "!=", False)])
    for check in empty.filtered(lambda c: not c.questions):
        cr.execute(
            "UPDATE pan_quality_check SET questions = %s WHERE id = %s",
            (Json(check.template_id.questions), check.id),
        )
    env.invalidate_all()


NOTES = """
done|{} filled in worksheets are on their quality check, with every answer.
box|{} boxes on worksheets of quality checks were not ticked. Here they have no answer: the backup
 does not say whether that meant no.
file|{} pictures and files of worksheets are with the files of their quality check.
nowhere|{} filled in worksheets are of a quality check that is not there any more. They are in the
 export only.
"""
templates = {}
cr.execute(f"SELECT old, new FROM {kept.SCHEMA}.moved WHERE new_model = 'pan.quality.template'")
templates = dict(cr.fetchall())
if templates:
    cr.execute(f"SELECT old, new FROM {kept.SCHEMA}.moved WHERE model = 'quality.check'")
    checks = dict(cr.fetchall())
    models = {r["id"]: r["model"] for r in fetch("designs")}
    zone = env.company.resource_calendar_id.tz or "UTC"
    for old in templates:
        model = models[old]
        link = next(f["name"] for f in ASKED[model] if f["relation"] == "quality.check")
        load(Design(model, zone), quality_questions(model), link)
    ask_the_rest()
    for entry in NOTES.replace("\n ", " ").strip().splitlines():
        key, text = entry.split("|")
        if count[key]:
            kept.note(f"Quality: {text.format(count[key])}")
