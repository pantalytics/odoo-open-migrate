"""What a fix does, for the person who says yes to it: one sentence, and the text that runs.

`shown(fix)` is the fix with two more words, on the screens, in the API and in MCP:

- `effect`: what happens to the data, made from the fix itself and never from what the AI says
  about it (`why` is the AI's). For `sql` it is read from the text: what is deleted, emptied,
  dropped, changed or added, by table. Words in a string or a DO block count, since a DO block
  can run them. What cannot be read from the text is said to be so.
- `runs`: what the runner runs, letter for letter: the SQL of an `sql` or `rename` fix, the
  Python of an `uninstall`, and nothing for a `skip`, which runs nothing.
"""

import re

from . import sqltext
from .recipe import Fix
from .runner import fixes

NAME = r'((?:"[^"]+"|[A-Za-z_]\w*)(?:\s*\.\s*(?:"[^"]+"|[A-Za-z_]\w*))?)'
MAX_NAMES = 6
# In the order they are told: what loses data first.
VERBS = [
    ("Deletes rows from {}, and rows that hang on them", r"\bDELETE\s+FROM\s+(?:ONLY\s+)?", NAME),
    ("Empties {}", r"\bTRUNCATE\s+(?:TABLE\s+)?(?:ONLY\s+)?", NAME),
    ("Drops the table {} with its data", r"\bDROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?", NAME),
    ("Drops the column {} with its data", r"\bDROP\s+COLUMN\s+(?:IF\s+EXISTS\s+)?", NAME),
    ("Changes rows in {}", r"(?<!\bDO\s)(?<!\bFOR\s)\bUPDATE\s+(?:ONLY\s+)?", NAME),
    ("Changes rows in {}", r"\bMERGE\s+INTO\s+(?:ONLY\s+)?", NAME),
    ("Adds rows to {}", r"\bINSERT\s+INTO\s+", NAME),
    ("Changes how {} is built", r"\bALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?", NAME),
    ("Drops {}", r"\bDROP\s+(?!TABLE\b|COLUMN\b)", r"([A-Za-z]+(?:\s+[A-Za-z_\"][\w\"]*)?)"),
]
UNREAD = "a table that only the SQL itself says"
BUILT = "Part of it is put together while it runs (EXECUTE), so read the SQL"
NOTHING = "We cannot sum this SQL up, so read it before you say yes"


def effect(fix: Fix) -> str:
    body = fix.body.strip()
    if fix.kind == "uninstall":
        return f"Uninstalls {body}, and every app that needs it, and deletes their data."
    if fix.kind == "rename":
        old, new = body.split()
        return f"Renames the app {old} to {new}. Its data stays and belongs to {new}."
    if fix.kind == "skip":
        return f"Leaves out our own step {body} on this version step. It changes no data itself."
    return _sql_effect(body)


def runs(fix: Fix) -> str:
    if fix.kind == "sql":
        return fix.body
    if fix.kind == "rename":
        return fixes.rename_sql(fix.body)
    return fixes.uninstall_script(fix.body) if fix.kind == "uninstall" else ""


def shown(fix: Fix) -> dict:
    return fix.__dict__ | {"effect": effect(fix), "runs": runs(fix)}


def _sql_effect(body: str) -> str:
    text = "".join(" " if k == sqltext.COMMENT else t for k, t in sqltext.split(body))
    text = re.sub(r"\s+", " ", text)
    said: dict[str, list[str]] = {}
    for sentence, verb, name in VERBS:
        verbs = len(re.findall(verb, text, re.I))
        if not verbs:
            continue
        found = [m.group(1).replace('"', "") for m in re.finditer(verb + name, text, re.I)]
        names = said.setdefault(sentence, [])
        names += [n for n in dict.fromkeys(found) if n not in names]
        if len(found) < verbs:
            names.append(UNREAD)
    out = [sentence.format(_few(names)) for sentence, names in said.items()]
    if re.search(r"\bEXECUTE\b", text, re.I):
        out.append(BUILT)
    return ". ".join(out or [NOTHING]) + "."


def _few(names: list[str]) -> str:
    more = len(names) - MAX_NAMES
    if more > 0:
        return f"{', '.join(names[:MAX_NAMES])} and {more} more"
    return " and ".join([", ".join(names[:-1]), names[-1]]) if len(names) > 1 else names[0]
