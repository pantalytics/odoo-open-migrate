"""Enterprise's worksheets of quality checks into Open Quality (`pan_quality`), before quality.py.

    worksheet_template  pan.quality.template, with a question for every field a person filled in

A number is a measure, a box to tick is Pass or Fail, the rest is a text. What is filled in as a
file is no question: it is with the files of the check. No question is required, for a design had no
such rule for a check. The control points take their template in quality.py, and quality_answers.py
puts what was filled in on the checks.
"""

from collections import Counter

env = env(context={**env.context, "active_test": False, "tracking_disable": True}, su=True)
count = Counter()
KNOWN = """id create_uid create_date write_uid write_date name active sequence company_id model_id
    res_model action_id report_view_id color"""


def load_templates():
    designs = {r["id"]: r["model"] for r in fetch("designs")}
    rows = [
        row for row in kept.todo("worksheet_template")
        if any(f["relation"] == "quality.check" and is_link(f)
               for f in ASKED.get(designs.get(row["id"]), []))
    ]  # fmt: skip
    companies = kept.alive("res.company", {r.get("company_id") for r in rows})
    made = {}
    for row in rows:
        questions = quality_questions(designs[row["id"]])
        if not questions:
            count["none"] += 1
            continue
        template = env["pan.quality.template"].create({
            "name": kept.text(row["name"]) or f"Worksheet {row['id']}",
            "active": row.get("active") is not False,
            "company_id": row["company_id"] if row.get("company_id") in companies else False,
            "question_ids": [
                (0, 0, {"name": label_of(q), "answer_type": q["answer"], "required": False,
                        "sequence": at})
                for at, q in enumerate(questions)
            ],
        })  # fmt: skip
        made[row["id"]] = template.id
    kept.moved("worksheet.template", "pan.quality.template", made)
    kept.carried("worksheet_template", list(made))
    if made:
        kept.unplaced("worksheet_template", KNOWN.split(), "Quality: a worksheet template")
        kept.note(
            f"Quality: {len(made)} worksheet templates are here with their questions. When a "
            "worksheet passed by a rule of its own, that rule is not here: a check passes when "
            "no answer is Fail or outside its limits."
        )
    if count["none"]:
        kept.note(
            f"Quality: {count['none']} worksheet templates ask nothing a person fills in. "
            "Their control points are an instruction."
        )


if "worksheet_template" in {r["name"] for r in fetch("tables", "name")}:
    load_templates()
