"""Quality check 6: who may come in, and what each may do.

Every user keeps their login, their password (its hash), their second step and whether they are
active; nobody comes who was not there. **A right that was added fails the check**, whoever got
it: a user who may do more than before is a leak. Rights are the effective ones, implied groups
included, by xml id (19.0 stores only the explicit ones, and a group can get another xml id); a
group the customer made goes by its id. What the new version gives of itself is in `GIVEN`, per
hop, measured. A right that went is named, and fails too when the target has the group.
"""

import json
from pathlib import Path

from .compare_sql import check, few, owned

RENAMES = json.loads((Path(__file__).parent / "data" / "renames.json").read_text())

# Rights a hop gives by itself, as (what the user has, what comes with it).
GIVEN: dict[str, dict[tuple[str, str], str]] = {
    "16.0 to 17.0": {
        (
            "hr_recruitment.group_hr_recruitment_user",
            "hr_recruitment.group_hr_recruitment_interviewer",
        ): ("an officer of recruitment, who sees every application, counts as interviewer"),
    },
    "18.0 to 19.0": {
        ("base.group_user", "project.group_project_recurring_tasks"): (
            "a setting, not a right: shows recurring tasks, on as soon as one project has them"
        ),
    },
}

# The same with the open apps: Enterprise's Accounting gives it too.
GIVEN_OPEN = {
    ("account.group_account_manager", "account.group_account_user"),
    ("account.group_account_manager", "account.group_account_readonly"),
    ("account.group_account_manager", "account.group_account_basic"),
    (
        "marketing_automation.group_marketing_automation_user",
        "mass_mailing.group_mass_mailing_user",
    ),
}

# A setting an open app turns on for everybody when it is installed: it shows the work orders and
# the work centers, which who used Shop Floor had, and gives no right on a record.
TURNED_ON = {"pan_shop_floor": {("base.group_user", "mrp.group_mrp_routings")}}

USERS = (
    "SELECT t.id, t.login, t.active, md5(coalesce(t.password, '')) AS password, "
    "md5(coalesce(to_jsonb(t) ->> 'totp_secret', '')) AS second_step, "
    f"{owned(repr('res.users'))} AS owned FROM res_users t"
)
COMPANIES = "SELECT user_id, cid FROM res_company_users_rel"
_ID = (
    "coalesce((SELECT min(d.module || '.' || d.name) FROM ir_model_data d JOIN ir_module_module m "
    "ON m.name = d.module WHERE d.model = 'res.groups' AND d.res_id = {0}), 'id ' || {0})"
)
GROUPS = (
    "WITH RECURSIVE eff(uid, gid) AS (SELECT uid, gid FROM res_groups_users_rel UNION "
    "SELECT e.uid, i.hid FROM eff e JOIN res_groups_implied_rel i ON i.gid = e.gid), "
    f"named AS (SELECT g.id, {_ID.format('g.id')} AS g FROM res_groups g) "
    "SELECT DISTINCT e.uid, n.g FROM eff e JOIN named n ON n.id = e.gid"
)
ALL_GROUPS = f"SELECT {_ID.format('g.id')} AS g FROM res_groups g"
_KEYS = "SELECT id, user_id FROM res_users_apikeys"


def renamed(group: str, hops: list[str]) -> str:
    for hop in hops:
        group = RENAMES.get(hop, {}).get("groups", {}).get(group, group)
    return group


def users(cmp, hops: list[str]) -> dict:
    a, b = cmp.keyed("ref", USERS, ("id",)), cmp.keyed("work", USERS, ("id",))
    problems = []
    # The template users, like base.default_user that 19.0 drops, may go; no other.
    template = {k for k, r in a.items() if k not in b and r["owned"] and not r["active"]}
    gone = sorted(k[0] for k in a if k not in b and k not in template)
    if gone:
        problems.append(f"users gone: ids {few(gone)}")
    came = sorted(k[0] for k, r in b.items() if k not in a and (r["active"] or not r["owned"]))
    if came:
        problems.append(f"users that were not there: ids {few(came)}")
    for words, columns in (
        ("login or active changed", ("login", "active")),
        ("another password", ("password",)),
        ("another second step at sign-in", ("second_step",)),
    ):
        ids = sorted(k[0] for k in a.keys() & b.keys() if any(a[k][c] != b[k][c] for c in columns))
        if ids:
            problems.append(f"{words}: ids {few(ids)}")
    skip = {k[0] for k in template}
    ca, cb = (cmp.keyed(db, COMPANIES, ("user_id", "cid")) for db in ("ref", "work"))
    for words, more, less in (("lost a company", ca, cb), ("got a company", cb, ca)):
        ids = sorted({k[0] for k in more if k not in less and (k[0],) in a and k[0] not in skip})
        if ids:
            problems.append(f"{words}: user ids {few(ids)}")
    if cmp.both("res_users_apikeys"):
        ka, kb = (cmp.keyed(db, _KEYS, ("id", "user_id")) for db in ("ref", "work"))
        if kb.keys() - ka.keys():
            problems.append(f"{len(kb.keys() - ka.keys())} API keys that were not there")
        if ka.keys() - kb.keys():
            problems.append(f"{len(ka.keys() - kb.keys())} API keys gone")
    said, notes, n = _rights(cmp, hops, {k[0] for k in a.keys() & b.keys()})
    problems += said
    detail = f"{len(a)} users, {n} effective group memberships compared"
    if problems:
        detail += "; " + "; ".join(problems)
    detail += "".join(f"; {note}" for note in notes)
    if template:
        detail += f"; inactive template users dropped by the hop: ids {few(sorted(skip))}"
    return check(6, "Users, groups and companies", not problems, detail)


def _rights(cmp, hops: list[str], both: set[int]) -> tuple[list[str], list[str], int]:
    """What is wrong with the rights of the users on both sides, what is only told, and how
    many were compared."""
    had = {(r["uid"], renamed(r["g"], hops)) for r in cmp.q("ref", GROUPS)}
    has = {(r["uid"], r["g"]) for r in cmp.q("work", GROUPS)}
    was = {renamed(r["g"], hops) for r in cmp.q("ref", ALL_GROUPS)}
    now = {r["g"] for r in cmp.q("work", ALL_GROUPS)}
    given = {pair for hop in hops for pair in GIVEN.get(hop, {})}
    if cmp.enterprise:
        given |= GIVEN_OPEN
        there = "SELECT name FROM ir_module_module WHERE state = 'installed'"
        apps = {r.get("name") for r in cmp.q("work", there)}
        given |= {pair for app in apps & TURNED_ON.keys() for pair in TURNED_ON[app]}
    groups_of: dict[int, set[str]] = {}
    for uid, g in had:
        groups_of.setdefault(uid, set()).add(g)
    problems, notes, with_new = [], [], []
    # An open app gives its own rights to who runs Odoo, who can give themselves any.
    rulers = {u for u, gs in groups_of.items() if u == 1 or "base.group_system" in gs}
    lost = sorted(k for k in had - has if k[1] in now and k[0] in both)
    if lost:
        names = sorted({g for _, g in lost})
        problems.append(f"{len(lost)} group memberships lost, of {few(names, 4)}")
    added = []
    for uid, g in sorted(has - had):
        if uid not in both or any((x, g) in given for x in groups_of.get(uid, ())):
            continue
        (added if g in was or g.startswith("id ") else with_new).append((uid, g))
    if cmp.enterprise and (own := [(u, g) for u, g in added if u in rulers]):
        added = [x for x in added if x not in own]
        who, names = sorted({u for u, _ in own}), sorted({g for _, g in own})
        notes.append(f"with the open apps the administrators (ids {few(who)}) got {few(names)}")
    if added:
        who, names = sorted({u for u, _ in added}), sorted({g for _, g in added})
        problems.append(f"rights added for {len(who)} users (ids {few(who)}): {few(names)}")
    if with_new:
        names = sorted({g for _, g in with_new})
        notes.append(f"{len(names)} groups are new in this version: {few(names, 4)}")
    dropped = sorted({g for _, g in had if g not in now})
    if dropped:
        notes.append(f"{len(dropped)} groups not in the target version: {few(dropped, 4)}")
    return problems, notes, len(had)
