"""What stops a job before or during its run, said in words people read.

The reasons are fixed words the platform and the screens branch on; the
sentences beside them are for people (no codes, one or two sentences).
"""

import re

from . import backup as backup_mod
from . import hops as hops_mod

ENTERPRISE_NOT_YET = (
    "enterprise_not_yet",
    f"Odoo Enterprise can only become Community here from Odoo {hops_mod.NEWEST}. "
    "Upgrade it with Odoo first.",
)
NO_FILESTORE = (
    "no_filestore",
    "The backup has no filestore, so attachments would not come along. "
    "Make the backup with the filestore included.",
)


def odoo(version: str) -> str:
    """ "17.0" -> "Odoo 17", the way people say it."""
    return f"Odoo {version.split('.')[0]}"


def hop_words(hop: str) -> str:
    """ "17.0 to 18.0" -> "Odoo 17 to 18"; "19.0 to 19.0" -> "Enterprise to Community"."""
    if hops_mod.converts(hop):
        return "Enterprise to Community"
    a, b = hop.split(" to ")
    return f"{odoo(a)} to {b.split('.')[0]}"


def summary(tail: str) -> str:
    """The error in a few words: the last ERROR line of a log, without the logger."""
    lines = [ln.strip() for ln in tail.splitlines() if ln.strip()]
    errors = [ln for ln in lines if "ERROR" in ln] or lines
    # The runner's own last word (the SQL stopped) says less than the error before it.
    errors = [ln for ln in errors if "ERROR oom: the SQL stopped" not in ln] or errors
    if not errors:
        return ""
    line = errors[-1]
    match = re.search(r"ERROR\s+\S+:\s*(.+)$", line) or re.search(r"ERROR:?\s*(.+)$", line)
    text = match.group(1) if match else line
    return text[:160]


def refusal(b: backup_mod.Backup) -> tuple[str, str] | None:
    """Why a readable backup still cannot go through v1, or None."""
    enterprise = b.edition == backup_mod.ENTERPRISE
    if b.saas:
        return (
            "saas_series",
            f"This backup is from Odoo Online ({b.series}), which cannot be upgraded here yet.",
        )
    if b.major < hops_mod.OLDEST:
        return (
            "too_old",
            f"Odoo {b.major} is older than Odoo {hops_mod.OLDEST}, the oldest we take.",
        )
    if enterprise and b.major < hops_mod.NEWEST:
        return ENTERPRISE_NOT_YET
    if b.major == hops_mod.NEWEST and not enterprise:
        return (
            "same_version",
            f"This backup is already on Odoo {b.major}, the newest version. "
            "There is nothing to upgrade.",
        )
    if b.major > hops_mod.NEWEST:
        return ("too_new", f"This backup is on Odoo {b.major}, newer than Odoo {hops_mod.NEWEST}.")
    if not b.has_filestore:
        return NO_FILESTORE
    return None
