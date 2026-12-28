"""The Sendcloud keys of a delivery method into Open Shipping (`pan_shipping`): one account per
company and pair of keys, not connected. Which product of Sendcloud a method was cannot be read:
its numbers are of an older version of their service. Somebody chooses the methods again."""

env = env(context={**env.context, "active_test": False}, su=True)
shape = Shape("delivery_carrier", "Sendcloud")
public = shape.column("char", "Sendcloud Public Key", "Public Key")
secret = shape.column("char", "Sendcloud Secret Key", "Secret Key")
if public and secret:
    Account, done = env["pan.sendcloud.account"], []
    first = env["res.company"].search([], order="id", limit=1)
    there = {(a.company_id.id, a.public_key, a.secret_key) for a in Account.search([])}
    for row in kept.todo("delivery_carrier"):
        carrier = env["delivery.carrier"].browse(row["id"]).exists()
        if not carrier or not row[public] or not row[secret]:
            continue
        key = ((carrier.company_id or first).id, row[public], row[secret])
        if key not in there:
            there.add(key)
            Account.create(dict(zip(("company_id", "public_key", "secret_key"), key, strict=True)))
        done.append(row["id"])
    kept.carried("delivery_carrier", done)
    if done:
        kept.note("Sendcloud: your keys are there. Open Sendcloud Accounts, press Connect and "
                  "choose your shipping methods again.")  # fmt: skip
elif kept.has("delivery_carrier"):
    kept.note("Sendcloud: the keys were not recognised in the backup. Enter them once.")
