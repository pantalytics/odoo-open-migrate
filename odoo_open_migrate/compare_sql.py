"""What the quality checks share: whose a row is, and how a check reads."""

SHOW = 8


def owned(model: str, alias: str = "t") -> str:
    """SQL: the row `alias` of `model` has an xml id of an installed module."""
    return (
        "EXISTS (SELECT 1 FROM ir_model_data d JOIN ir_module_module mm ON mm.name = d.module "
        f"WHERE d.model = {model} AND d.res_id = {alias}.id)"
    )


def parent_owned(column: str, alias: str = "t") -> str:
    """SQL: the record the row `alias` is attached to has an xml id of an installed module."""
    return (
        "EXISTS (SELECT 1 FROM ir_model_data p JOIN ir_module_module pm ON pm.name = p.module "
        f"WHERE p.model = {alias}.{column} AND p.res_id = {alias}.res_id)"
    )


def check(n: int, name: str, ok: bool | None, detail: str) -> dict:
    return {"n": n, "name": name, "ok": ok, "detail": detail}


def few(items, show: int = SHOW) -> str:
    items = list(items)
    more = f" and {len(items) - show} more" if len(items) > show else ""
    return ", ".join(str(i) for i in items[:show]) + more
