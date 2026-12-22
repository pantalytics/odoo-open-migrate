"""Spike: do the VAT return's boxes survive 18.0 to 19.0? See tax_tags_19.md.

    python docs/spikes/tax_tags_19.py <filled-18.zip> <empty work folder>

The zip is what `scripts/make_test_zip.py` makes. Needs Docker, about four minutes.
"""

import json
import sys
from pathlib import Path

from odoo_open_migrate import deviations
from odoo_open_migrate.recipe import Fix
from odoo_open_migrate.runner.docker import DockerRunner
from odoo_open_migrate.runner.dockerbase import CORE_ADDONS

# In 18.0: one posted invoice (1000) and one credit note (300) per active tax.
FILL = """
from odoo import Command
companies = env['res.company'].search([('chart_template', 'in', ('nl', 'be_comp'))])
posted = 0
for c in companies:
    env_c = env(context=dict(env.context, allowed_company_ids=[c.id]))
    partner = env_c['res.partner'].create({'name': 'Tag Test ' + c.name})
    for tax in env_c['account.tax'].search(
        [('company_id', '=', c.id), ('type_tax_use', 'in', ('sale', 'purchase'))]
    ):
        side = 'out' if tax.type_tax_use == 'sale' else 'in'
        for kind, price in (('invoice', 1000), ('refund', 300)):
            line = {'name': tax.name, 'price_unit': price, 'tax_ids': [Command.set(tax.ids)]}
            env_c['account.move'].create({
                'move_type': f'{side}_{kind}', 'partner_id': partner.id,
                'invoice_date': '2026-11-10', 'ref': f'{tax.id}-{kind}',
                'invoice_line_ids': [Command.create(line)],
            }).action_post()
            posted += 1
env.cr.commit()
print('OOM', companies.mapped('chart_template'), posted, 'posted')
"""

# In 19.0: the tags a new invoice gets, and whether a report line reads them.
NEW = """
from odoo import Command
for chart in ('nl', 'be_comp'):
    c = env['res.company'].search([('chart_template', '=', chart)], limit=1)
    env_c = env(context=dict(env.context, allowed_company_ids=[c.id], lang='en_US'))
    tax = env_c['account.tax'].search(
        [('company_id', '=', c.id), ('type_tax_use', '=', 'sale'), ('amount', '=', 21)], limit=1)
    line = {'name': 'new', 'price_unit': 1000, 'tax_ids': [Command.set(tax.ids)]}
    move = env_c['account.move'].create({
        'move_type': 'out_invoice', 'partner_id': c.partner_id.id,
        'invoice_line_ids': [Command.create(line)]})
    move.action_post()
    for tag in move.line_ids.tax_tag_ids:
        print('OOM new invoice', chart, tag.name, 'read by a report line:',
              bool(tag.report_expression_id))
env.cr.rollback()
"""

NAME = "t.name->>'en_US'"
FROM = """
  FROM account_account_tag t JOIN res_country c ON c.id = t.country_id
  JOIN account_account_tag_account_move_line_rel r ON r.account_account_tag_id = t.id
  JOIN account_move_line l ON l.id = r.account_move_line_id
 WHERE t.applicability = 'taxes' AND l.parent_state = 'posted' GROUP BY 1, 2"""
# 18.0: the sign is on the tag (tax_negate) and on the line (tax_tag_invert).
OLD_SQL = f"""SELECT c.code AS cc, substr({NAME}, 2) AS box,
  sum(l.balance * (CASE WHEN t.tax_negate THEN -1 ELSE 1 END)
                * (CASE WHEN l.tax_tag_invert THEN -1 ELSE 1 END)) AS v {FROM}"""
# 19.0: the sign is on the report's formula, the tag has none.
SIGN_SQL = """SELECT DISTINCT c.code AS cc, ltrim(e.formula, '-') AS box,
  CASE WHEN e.formula LIKE '-%' THEN -1 ELSE 1 END AS sign
  FROM account_report_expression e JOIN account_report_line l ON l.id = e.report_line_id
  JOIN account_report p ON p.id = l.report_id JOIN res_country c ON c.id = p.country_id
 WHERE e.engine = 'tax_tags'"""


def main(backup: Path, folder: Path) -> None:
    runner, job = DockerRunner(), folder / "taxtags"
    job.mkdir(parents=True)

    def q(db: str, sql: str) -> list[dict]:
        wrapped = f"SELECT coalesce(json_agg(x), '[]') FROM ({sql}) x"
        return json.loads(runner.owner_psql(job, db, wrapped, reason="docker_failed"))

    def odoo(series: str, args: list[str], script: str = "") -> None:
        base = [*runner.db_args(job), "--no-http", f"--addons-path={CORE_ADDONS}"]
        log = folder / f"odoo-{series}.log"
        with log.open("a") as fh:
            head = ["shell", *base] if script else base
            image = runner.image(f"odoo:{series}")
            if runner.odoo(job, image, [*head, *args], fh, input=script or None):
                raise SystemExit(f"odoo {series} failed, see {log}")
        if script:
            print(*(ln for ln in log.read_text().splitlines() if ln.startswith("OOM")), sep="\n")

    try:
        runner.restore(job, backup)
        odoo("18.0", ["--stop-after-init", "-i", "l10n_be"])
        odoo("18.0", [], FILL)
        old = {(r["cc"], r["box"]): r["v"] for r in q("work", OLD_SQL)}
        # OpenUpgrade alone first: our own step is left out, then run by hand below.
        skip = Fix("18.0 to 19.0", "post", "skip", "tax_tags_19", "measure", approved=True)
        hop = runner.hop(job, ("18.0", "19.0"), [], [skip], [], True)
        print("hop ok:", hop.ok, f"{hop.seconds:.0f} s")
        sign = {(r["cc"], r["box"]): r["sign"] for r in q("work", SIGN_SQL)}

        def boxes(tag: str) -> dict:
            rows = q("work", f"SELECT c.code AS cc, {tag} AS box, sum(l.balance) AS v {FROM}")
            return {(r["cc"], r["box"]): r["v"] for r in rows}

        after, merged = boxes(NAME), boxes(f"regexp_replace({NAME}, '^[+-]', '')")
        with (folder / "own-step.log").open("w") as fh:
            own = runner._sql(job, deviations.for_hop("18.0 to 19.0")[0].sql(), fh)
        print("own step ok:", own, (folder / "own-step.log").read_text().strip())
        repaired = boxes(NAME)
        print("country | box | 18.0 | 19.0 | 19.0 tags only merged | 19.0 with our step")
        for key, value in sorted(old.items()):
            s = sign.get(key)
            if s is None:
                print(*key, value, "no such box in 19.0", sep=" | ")
                continue
            sides = [s * side.get(key, 0) for side in (after, merged, repaired)]
            print(*key, value, *sides, "" if sides[2] == value else "DIFFERS", sep=" | ")
        odoo("19.0", [], NEW)
    finally:
        runner.cleanup(job)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
