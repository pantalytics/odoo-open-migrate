"""Quality check 1 after the open apps took over: the differences they are meant to make.

A draft depreciation entry of Enterprise becomes a line of the open app's asset, an asset model a
profile, and a script now and then adds a record of its own. The load scripts write down which
record became which (`kept.moved`, `kept.made`), settle.py passes that on by id
(`expected` in settled.json), and it is taken for an answer only when it adds up: every record the
check misses is named, each has a record of its own on the target, and that record is there.
"""


class Expected(str):
    """The reason of a difference that an open app is meant to make."""


LINES = {"account.move.line": ("account.move", "move_id")}  # goes with the record it is a line of


def _said(cmp) -> dict:
    return cmp.runner.settled(cmp.job_dir).get("expected", {}) if cmp.enterprise else {}


def _moved(cmp, model: str) -> dict[int, tuple[str, int]]:
    return {old: (there, new) for old, there, new in _said(cmp).get("moved", {}).get(model, [])}


def _there(cmp, present, now: dict[int, tuple[str, int]]) -> list[str] | None:
    """In words what the records in `now` are, or None when two are one, or one is not there."""
    by: dict[str, list[int]] = {}
    for model, new in now.values():
        by.setdefault(model, []).append(new)
    for model, ids in by.items():
        tables = cmp.tables("work")
        if model.replace(".", "_") not in tables or len(set(ids)) != len(ids):
            return None
        if present(cmp, "work", model, set(ids)) != set(ids):
            return None
    return [f"{len(ids)} became {model}" for model, ids in sorted(by.items())]


def renumbered(cmp, model: str) -> bool:
    """The open app has a model of the same name, with ids of its own (`account.asset`): the
    same id on both sides is then not the same record."""
    return any(there == model for there, _new in _moved(cmp, model).values())


def rewritten(cmp, model: str, ref: set[int], work: set[int], present) -> str | None:
    """Why `ref` of a renumbered model became `work`, or None when not every record is named."""
    moved = _moved(cmp, model)
    if ref != moved.keys() or work != {new for there, new in moved.values() if there == model}:
        return None
    words = _there(cmp, present, moved)
    return ", ".join(w for w in words or [] if not w.endswith(f" became {model}")) or None


def turned(cmp, model: str, gone: set[int], present) -> tuple[set[int], list[str]]:
    """Of `gone`, the records that are another record on the target, or a line of one, and why."""
    now = {old: there for old, there in _moved(cmp, model).items() if old in gone}
    if model in LINES and not now:
        parent, column = LINES[model]
        moved = _moved(cmp, parent)
        if not moved or not gone:
            return set(), []
        rows = cmp.q(
            "ref",
            f'SELECT t.id, t."{column}" AS parent FROM "{model.replace(".", "_")}" t '
            f"WHERE t.id IN ({', '.join(str(int(i)) for i in sorted(gone))})",
        )
        of = {r["id"]: r["parent"] for r in rows if r["parent"] in moved}
        parents = set(of.values())
        if present(cmp, "work", parent, parents) or not _there(
            cmp, present, {i: moved[i] for i in parents}
        ):
            return set(), []
        return set(of), [f"{len(of)} of {len(parents)} {parent} that became something else"]
    words = _there(cmp, present, now)
    return (set(now), words) if words else (set(), [])


def added(cmp, model: str, made: set[int]) -> tuple[set[int], list[str]]:
    """Of `made`, the records a load script made itself, and what for."""
    found, words = set(), []
    for why, ids in _said(cmp).get("made", {}).get(model, []):
        if here := made & set(ids):
            found |= here
            words.append(f"{len(here)} made for {why}")
    return found, words
