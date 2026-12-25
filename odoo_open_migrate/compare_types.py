"""What compare_values.py knows of one database, and how it writes a value as text.

`text_sql` makes one text of a column such that the same value gives the same text in both
databases, whatever PostgreSQL type each has for it. What it cannot settle in SQL, `same` does
on the two texts.
"""

import json
import re
from html import unescape

from .compare_data import TECHNICAL
from .compare_records import TABLES

_TAG, _BREAK = re.compile(r"</?[a-zA-Z][^>]*>"), re.compile(r"<br\s*/?>")
_NAME = re.compile(r"^[a-z0-9_]+$")
_NUMBERS = ("numeric", "float8", "float4")
_WHOLE = ("int2", "int4", "int8")
_TEXTS = ("varchar", "text", "bpchar", "name")
_JSON = ("jsonb", "json")
_TIMES = ("timestamp", "timestamptz")
# Models check 1 does not count, as a hop makes and drops rows of them; what stays is compared.
VALUES_TOO = {"ir.attachment", "ir.config_parameter", "ir.default", "mail.tracking.value"}
# Columns that hold the name of a model, which a hop may rename.
MODEL_NAMES = {"model", "res_model", "model_name", "parent_res_model", "mailing_model_real"}


class Side:
    """The tables, models and fields of `ref` or `work`, each read once."""

    def __init__(self, cmp, db: str):
        self.cmp, self.db = cmp, db
        self.columns: dict[str, dict[str, str]] = {}  # table to column to its type
        for r in cmp.q(
            db,
            "SELECT c.relname AS t, a.attname AS c, y.typname AS y FROM pg_class c "
            "JOIN pg_namespace s ON s.oid = c.relnamespace AND s.nspname = 'public' "
            "JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped "
            "JOIN pg_type y ON y.oid = a.atttypid WHERE c.relkind = 'r'",
        ):
            if _NAME.match(r["t"]) and _NAME.match(r["c"]):
                self.columns.setdefault(r["t"], {})[r["c"]] = r["y"]
        self.fields: dict[str, dict[str, dict]] = {}  # model to field to what it is
        for r in cmp.q(
            db,
            "SELECT f.model, f.name, f.ttype, coalesce(f.store, false) AS stored, f.state, "
            "f.relation, f.relation_table AS link, f.column1 AS a, f.column2 AS b, "
            "coalesce(to_jsonb(f.field_description) ->> 'en_US', f.name) AS label "
            "FROM ir_model_fields f JOIN ir_model m ON m.id = f.model_id "
            "WHERE m.transient IS NOT TRUE",
        ):
            self.fields.setdefault(r["model"], {})[r["name"]] = {**r, "own": r["state"] == "manual"}
        self.models = {m for m in self.fields if self.table_of(m)} - (TECHNICAL - VALUES_TOO)

    def table_of(self, model: str) -> str | None:
        table = TABLES.get(model, model.replace(".", "_"))
        return table if table in self.columns else None

    def owned(self, only: str = "true") -> dict[str, set[int]]:
        """Model to the ids with an xml id of an installed module."""
        out: dict[str, set[int]] = {}
        for r in self.cmp.q(
            self.db,
            "SELECT d.model, json_agg(DISTINCT d.res_id) AS ids FROM ir_model_data d "
            "JOIN ir_module_module m ON m.name = d.module AND m.state = 'installed' "
            f"WHERE {only} AND d.res_id IS NOT NULL GROUP BY 1",
        ):
            out[r["model"]] = set(r["ids"])
        return out

    def shipped(self) -> dict[str, set[int]]:
        """The ones among them the module writes again on every update."""
        return self.owned("d.noupdate IS NOT TRUE")


def text_sql(column: str, mine: str, other: str, moves: dict[str, str]) -> str:
    """SQL: the value of `t.column`, of type `mine`, as text; '' for none, false and 0.

    `other` is its type in the other database, `moves` the models that have another name there.
    """
    q = f't."{column}"'
    if mine == "bool":
        yes = "true" if other in _JSON else "t"
        return f"CASE WHEN {q} THEN '{yes}' ELSE '' END"
    if mine in _WHOLE:
        return f"coalesce(nullif({q}, 0)::text, '')"
    if mine in _NUMBERS:
        return f"coalesce(nullif(trim_scale(round({q}::numeric, 6)), 0)::text, '')"
    if mine in _TEXTS:
        if column in MODEL_NAMES:
            named = {a: b for a, b in moves.items() if a != b and "'" not in a + b}
            if named:
                whens = " ".join(f"WHEN '{a}' THEN '{b}'" for a, b in sorted(named.items()))
                return f"coalesce(CASE {q} {whens} ELSE {q} END, '')"
        return f"coalesce({q}, '')"
    if mine in _TIMES:
        return f"coalesce({q}::date::text, '')" if other == "date" else f"coalesce({q}::text, '')"
    if mine in _JSON:
        if other and other not in _JSON:  # one value, now per language or per company
            return (
                "coalesce((SELECT string_agg(DISTINCT v.value, chr(31)) FROM jsonb_each_text(CASE "
                f"WHEN jsonb_typeof({q}::jsonb) = 'object' THEN {q}::jsonb ELSE '{{}}' END) v "
                "WHERE v.value NOT IN ('', 'false', '0')), '')"
            )
        return f"coalesce(nullif(nullif({q}::jsonb::text, '{{}}'), 'false'), '')"
    if mine == "bytea":
        return f"coalesce(md5({q}), '')"
    return f"coalesce({q}::text, '')"


def _loads(text: str):
    try:
        return json.loads(text)
    except ValueError:
        return None


def in_english(text: str) -> str:
    """A translated value as it reads, not as its column keeps it."""
    said = _loads(text)
    return (said.get("en_US") or next(iter(said.values()), "")) if isinstance(said, dict) else text


def _plain(html: str) -> str:
    text = _TAG.sub(" ", _BREAK.sub(" ", html))
    return " ".join(unescape(text).split())


def _same_text(old: str, new: str) -> bool:
    """Equal, or the text became a piece of HTML that says the same."""
    if old == new or (not old and not new):
        return True
    return new[:1] == "<" and old[:1] != "<" and " ".join(old.split()) == _plain(new)


def same(old: str, new: str) -> bool:
    """The two texts say the same: a number written another way, a text that became HTML, or one
    per language or company that has every value it had (a language more is no loss)."""
    if not old and not new:
        return True
    if chr(31) in new and chr(31) not in old:
        return any(_same_text(old, x) for x in new.split(chr(31)))
    if old[:1] in "{[" and new[:1] in "{[" and old and new:
        a, b = _loads(old), _loads(new)
        if isinstance(a, dict) and isinstance(b, dict):
            return all(
                b.get(k) == v
                or (isinstance(v, str) and v and v in b.values())  # under another language
                or (not v and not b.get(k))
                or (isinstance(v, str) and isinstance(b.get(k), str) and _same_text(v, b[k]))
                for k, v in a.items()
            )
        return a is not None and a == b
    if _same_text(old, new):
        return True
    try:
        return abs(float(old or 0) - float(new or 0)) < 1e-6
    except ValueError:
        return False
