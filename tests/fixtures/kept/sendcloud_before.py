product = env["product.product"].create({"name": "Delivery", "type": "service"})
carriers = env["delivery.carrier"].create([
    {"name": n, "product_id": product.id, "delivery_type": "fixed"} for n in ("A", "B", "C")
])  # fmt: skip
for carrier, keys in zip(carriers, (("pub", "HUSH"), ("pub", "HUSH"), (None, None)), strict=True):
    env.cr.execute("INSERT INTO oom_enterprise.e_delivery_carrier VALUES (%s, %s, %s)",
                   (carrier.id, *keys))  # fmt: skip
env.cr.commit()
