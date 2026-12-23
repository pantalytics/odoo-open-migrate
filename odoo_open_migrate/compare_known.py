"""The differences in a value that a hop is meant to make (compare_values.py)."""

from collections.abc import Callable
from dataclasses import dataclass, field

NOT_VALUES = {"id", "write_date", "write_uid"}
STRUCTURE: set[str] = set()
STRUCTURE_PREFIXES: tuple[str, ...] = ("ir.model", "ir.module")
OTHER_IDS: set[str] = set()
PROGRAM = ("ir.", "res.groups", "mail.message.subtype")  # parts of Odoo itself, not named when gone


def ANY(old: str, new: str) -> bool:
    return True


@dataclass
class Known:
    allow: dict[tuple[str, str], Callable] = field(default_factory=dict)
    sql: dict[tuple[str, str], tuple] = field(default_factory=dict)


def for_hops(hops: list[str]) -> Known:
    return Known()
