"""Intrastat: the commodity code of a product (`hs.code` of the OCA, with our
`pan_accounting_intrastat`). The code is read by what it is: the one link of a product to a code of
Intrastat, and the text of that code. The rest of a declaration is filled in here, once.
"""

import re

TABLE = "product_template"
env = env(context={**env.context, "active_test": False, "tracking_disable": True}, su=True)
cr = env.cr

cr.execute(
    f"SELECT f.name, f.relation, t.name FROM {kept.SCHEMA}.fields f "
    f"JOIN {kept.SCHEMA}.tables t ON t.model = f.relation AND t.kind = 'table' "
    "WHERE f.model = 'product.template' AND f.ttype = 'many2one' "
    "AND f.relation LIKE '%%intrastat%%'"
)
found = [f for f in cr.fetchall() if f[0] in kept.columns(TABLE)]
if len(found) == 1:
    column, _model, codes = found[0]
    text = Shape(codes, "Intrastat").column(("char", "text"), "Code", "Commodity Code")
    said = {r["id"]: str(r[text] or "") for r in kept.rows(codes)} if text else {}
    here = {c.local_code: c.id for c in env["hs.code"].search([])}
    taken, odd = [], 0
    for row in kept.todo(TABLE):
        code = re.sub(r"[\s.]", "", said.get(row[column], ""))
        product = env["product.template"].browse(row["id"]).exists()
        if not row[column] or not product:
            continue
        if not re.fullmatch(r"\d{8}", code):
            odd += 1
            continue
        if code not in here:
            here[code] = env["hs.code"].create({"local_code": code, "company_id": False}).id
        product.hs_code_id = here[code]
        taken.append(row["id"])
    if taken:
        kept.carried(TABLE, taken)
        kept.note(f"Intrastat: {len(taken)} products have their commodity code. Choose the "
                  "region and the codes of the company before the first declaration.")  # fmt: skip
    if odd:
        kept.note(f"Intrastat: {odd} products had no commodity code of eight digits. Enter it on "
                  "the product.")  # fmt: skip
elif found or kept.has("product_template"):
    kept.note("Intrastat: the backup does not say in a way we know which commodity code a product "
              "has. Enter the codes from the export.")  # fmt: skip
