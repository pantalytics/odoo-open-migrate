# ---- sign: a signed contract about a ticket, one half way, one called off
role_a, role_b = env.ref("sign.role_customer"), env.ref("sign.role_company")
types = {n: env.ref(f"sign.type_{n}") for n in ("signature", "name", "date", "choice")}
contract_pdf = file("Contract.pdf", pdf("Contract", "Sign here"), mimetype="application/pdf")
template = new("sign.template", name="Contract.pdf", user_id=rowan.id)
template.tag_ids = new("sign.template.tag", name="NDA", color=2)
if V >= 19:
    part = new("sign.document", template_id=template.id, attachment_id=contract_pdf.id, num_pages=2)
    where = {"document_id": part.id}
else:
    template.attachment_id = contract_pdf
    where = {"template_id": template.id}
contract_pdf.write({"res_model": "sign.template", "res_id": template.id})
fields_of = {
    n: new(
        "sign.item",
        type_id=types[n].id,
        responsible_id=(role_a if n != "date" else role_b).id,
        page=2,
        posX=0.1,
        posY=y,
        width=0.2,
        height=0.05,
        **where,
    )
    for n, y in (("signature", 0.2), ("name", 0.3), ("date", 0.4), ("choice", 0.5))
}
fields_of["choice"].option_ids = [(0, 0, {"value": v}) for v in ("Monthly", "Yearly")]


def request(reference, state, about=None, **more):
    made = new("sign.request", reference=reference, template_id=template.id, state=state, **more)
    if about and "reference_doc" in made:
        made.reference_doc = f"{about._name},{about.id}"
    at(made, create_uid=rowan.id)
    for partner, role in ((kim, role_a), (sky.partner_id, role_b)):
        new(
            "sign.request.item",
            sign_request_id=made.id,
            partner_id=partner.id,
            role_id=role.id,
            signer_email=partner.email,
            state="completed" if state == "signed" else "sent",
            signing_date=today if state == "signed" else False,
        )
    return made


signed = request("Contract Kim", "signed", oven, completion_date=today)
half, off = request("Half way", "sent", lathe), request("Called off", "canceled")
rows = env["sign.request.item"].search([("sign_request_id", "=", signed.id)], order="id")
for step, (action, row) in enumerate((("open", rows[0]), ("sign", rows[0]), ("sign", rows[1]))):
    new(
        "sign.log",
        sign_request_id=signed.id,
        sign_request_item_id=row.id,
        partner_id=row.partner_id.id,
        log_date=now - timedelta(hours=3 - step),
        action=action,
        ip="192.0.2.9",
        log_hash=f"h{step}",
    )
result = file("Contract Kim.pdf", pdf("Signed", "by Kim"), signed, mimetype="application/pdf")
proof = file(
    "Certificate of completion.pdf", pdf("Certificate"), signed, mimetype="application/pdf"
)
signed.completed_document_attachment_ids = result | proof
signed.message_post(body="Everybody has signed")
signed.message_subscribe(kim.ids)

# ---- documents: files of other apps' records among its own
Document = env["documents.document"]
staff = env.ref("base.group_user")
if V >= 18:

    def folder(name, internal="view", **more):
        return new("documents.document", name=name, type="folder", access_internal=internal, **more)

    finance, bills = folder("Finance", "edit"), None
    bills = folder("Bills / 2025", folder_id=finance.id)
    hr = folder("HR", "none", owner_id=sky.id)
    new("documents.access", document_id=hr.id, partner_id=sky.partner_id.id, role="edit")
    of_south = folder("South papers", company_id=branch.id)
else:
    Folder = env["documents.folder"]
    managers = env.ref("documents.group_documents_manager")
    finance = Folder.create({"name": "Finance"})
    bills = Folder.create({"name": "Bills / 2025", "parent_folder_id": finance.id})
    bills.write({"group_ids": [(6, 0, managers.ids)], "read_group_ids": [(6, 0, staff.ids)]})
    hr = Folder.create({"name": "HR", "group_ids": [(6, 0, managers.ids)]})
    of_south = Folder.create({"name": "South papers", "company_id": branch.id})


def document(attachment, where, owner=None, about=None, **more):
    values = {"name": attachment.name, "type": "binary", "attachment_id": attachment.id}
    values |= {"folder_id": where.id, "owner_id": (owner or env.user).id, **more}
    if V >= 18:
        values.setdefault("access_internal", where.access_internal)
    made = Document.create(values)
    if about:
        made.write({"res_model": about._name, "res_id": about.id})
    elif not attachment.res_model:
        attachment.write({"res_model": "documents.document", "res_id": made.id})
    return made


own = document(file("price list.txt", b"cheap"), finance, rowan, partner_id=bakery.id)
own.tag_ids = new(
    "documents.tag",
    name="2025",
    **(
        {}
        if V >= 18
        else {"facet_id": new("documents.facet", name="Year", folder_id=finance.id).id}
    ),
)
own.message_post(body="Still right?")
own.activity_schedule(todo, summary="Check the prices", user_id=rowan.id)
own.favorited_ids = [(4, rowan.id)]
document(file("price list.txt", b"dear"), finance, sky)
document(file("old.txt", b"old"), finance, sky, active=False)
document(file("salaries.txt", b"secret"), hr, sky)
document(file("south.txt", b"south"), of_south, sky)
document(file("of someone who left.txt", b"left"), finance, left, partner_id=gone.id)
for attachment, about in (
    (note, oven),
    (result, signed),
    (slip_file, slip),
    (Files.search([("name", "=", "manual lathe.txt")]), lathe),
    (Files.search([("name", "=", "site.txt")]), job),
):
    # the payslip is not for everybody
    document(attachment, hr if about == slip else finance, sky, about)
order_file = file("order.txt", b"order", repair)
document(order_file, bills, rowan, repair)
file("wages.txt", b"in the archive", oven)  # an attachment Documents never saw
new(
    "documents.document",
    name="Handbook",
    type="url",
    url="https://docs.example.com",
    folder_id=finance.id,
)

# ---- spreadsheets
BOOK = {
    "version": 1,
    "revisionId": "START_REVISION",
    "sheets": [{"id": "s1", "name": "Plan", "cells": {"A1": {"content": "Sales"}}}],
}


def change(row, content):
    cell = {"type": "UPDATE_CELL", "sheetId": "s1", "col": 1, "row": row, "content": content}
    return json.dumps(
        {"type": "REMOTE_REVISION", "version": 1, "clientId": "x", "commands": [cell]}
    )


book = json.dumps(BOOK).encode()
board = new(
    "spreadsheet.dashboard",
    name="Our week",
    dashboard_group_id=new("spreadsheet.dashboard.group", name="Shop floor").id,
    group_ids=[(6, 0, staff.ids)],
)
column = "spreadsheet_binary_data" if "spreadsheet_binary_data" in board else "data"
board[column] = base64.b64encode(book)
for name, module in (("Desk numbers", "helpdesk"), ("Signed", "sign")):  # as Enterprise ships one
    shipped = board.copy({"name": name})
    env["ir.model.data"].create(
        {"module": module, "name": "a_board", "model": shipped._name, "res_id": shipped.id}
    )
sheet = document(
    file("Budget 2025", book, mimetype="application/o-spreadsheet"),
    finance,
    sky,
    handler="spreadsheet",
)
for record in (board, sheet):
    parent = False
    for i in range(2):
        parent = new(
            "spreadsheet.revision",
            res_model=record._name,
            res_id=record.id,
            commands=change(i, f"change {i + 1}"),
            parent_revision_id=parent and parent.id,
            **({"revision_uuid": f"{record._name}-{i}"} if V >= 18 else {}),
        )
new("spreadsheet.template", name="Quote sheet", spreadsheet_binary_data=base64.b64encode(book))

# ---- knowledge
Article = env["knowledge.article"]
handbook = Article.create(
    {
        "name": "Handbook",
        "icon": "📘",
        "category": "workspace",
        "internal_permission": "write",
        "last_edition_uid": rowan.id,
        "last_edition_date": now,
    }
)
picture = file("oven.png", base64.b64decode(PNG), handbook)
ovens = Article.create(
    {
        "name": "Ovens",
        "category": "workspace",
        "parent_id": handbook.id,
        "body": f'<p>See <a href="/knowledge/article/{handbook.id}">the handbook</a>.</p>'
        f'<p><img src="/web/image/{picture.id}"/></p>',
        "last_edition_uid": left.id,
        "last_edition_date": now,
    }
)
diary = Article.create(
    {
        "name": "Diary",
        "category": "private",
        "internal_permission": "none",
        "body": "<p>Mine</p>",
        "last_edition_uid": rowan.id,
        "last_edition_date": now,
    }
)
new(
    "knowledge.article.member",
    article_id=diary.id,
    partner_id=rowan.partner_id.id,
    permission="write",
)
Article.create(
    {"name": "Old rules", "category": "workspace", "internal_permission": "read", "active": False}
)
handbook.message_post(body="Who keeps this up to date?")
new("knowledge.article.favorite", article_id=handbook.id, user_id=rowan.id)

# ---- who left: the user and their contact are archived, their work is not
left.active = False
left.partner_id.active = False
# ---- Studio on an app that goes, and a view of an open one edited by hand
env["ir.model.fields"].create(
    {
        "name": "x_studio_shelf",
        "model_id": env["ir.model"]._get_id("documents.document"),
        "ttype": "char",
        "field_description": "Shelf",
    }
)
own["x_studio_shelf"] = "B4"
