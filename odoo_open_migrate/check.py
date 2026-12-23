"""Can this backup come to the target version, and how.

The answer is one path and, for a Community database, a verdict per
installed module per hop:

- `same_version`: already on the target major; nothing to upgrade.
- `to_community`: Enterprise on the target major; its modules go, the rest stays.
- `openupgrade`: Community, 16 to 18, and OpenUpgrade covers every installed
  module on every hop (status `Done` or `Nothing to do`).
- `not_yet`: Community, 16 to 18, and at least one module is not covered.
  The modules are named; nothing is upgraded.
- `odoo_upgrade_service`: Enterprise, 16 to 18. Odoo's own service upgrades
  Odoo's modules; it needs the database's subscription code, which the zip
  does not show, so the service is what says yes or no. Not in v1: this
  path always carries the stop `enterprise_not_yet`, so it is not ready
  (the same refusal the upload gives, stops.py).
- `too_new`: newer than the target, or a SaaS series (`saas~19.1`) above it.
  Odoo has no downgrade.
- `too_old`: below the first version we upgrade from.
- `saas_series`: an Odoo Online series between two majors (`saas~17.2`).
  Not in this first slice.

A zip without a filestore stops the move whatever the path: attachments,
images and reports would not come along.
"""

from dataclasses import dataclass, field

from .backup import ENTERPRISE, Backup
from .coverage import Hop, load_hop
from .hops import NEWEST, OLDEST
from .stops import ENTERPRISE_NOT_YET, NO_FILESTORE

TARGET = NEWEST

SAME_VERSION = "same_version"
TO_COMMUNITY = "to_community"
OPENUPGRADE = "openupgrade"
NOT_YET = "not_yet"
ODOO_SERVICE = "odoo_upgrade_service"
TOO_NEW = "too_new"
TOO_OLD = "too_old"
SAAS_SERIES = "saas_series"

READY_PATHS = (SAME_VERSION, TO_COMMUNITY, OPENUPGRADE, ODOO_SERVICE)


@dataclass(frozen=True)
class Step:
    hop: str
    module: str
    status: str
    note: str
    covered: bool


@dataclass(frozen=True)
class ModuleVerdict:
    module: str
    covered: bool
    steps: list[Step]

    @property
    def first_gap(self) -> Step | None:
        return next((s for s in self.steps if not s.covered), None)


@dataclass
class Check:
    source: str
    target: str
    edition: str
    path: str
    stops: list[tuple[str, str]] = field(default_factory=list)
    modules: list[ModuleVerdict] = field(default_factory=list)
    tables: list[dict] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return self.path in READY_PATHS and not self.stops

    @property
    def gaps(self) -> list[ModuleVerdict]:
        return [m for m in self.modules if not m.covered]


def trace(module: str, hops: list[Hop]) -> ModuleVerdict:
    """Follow one module through every hop, under the name it has on each."""
    steps: list[Step] = []
    name = module
    for hop in hops:
        row = hop.rows.get(name)
        if row is None:
            steps.append(Step(hop.name, name, "unknown", "not in OpenUpgrade's list", False))
            continue
        status = row.status or "not analysed"
        steps.append(Step(hop.name, name, status, row.note, row.covered))
        if row.removed and row.covered and row.moved_to:
            name = row.moved_to
    return ModuleVerdict(module, all(s.covered for s in steps), steps)


def check(backup: Backup, target: int = TARGET) -> Check:
    result = Check(
        source=backup.series,
        target=f"{target}.0",
        edition=backup.edition,
        path=TOO_OLD,
    )
    if not backup.has_filestore:
        result.stops.append(NO_FILESTORE)
    if backup.major > target or (backup.major == target and backup.saas):
        result.path = TOO_NEW
        return result
    if backup.major == target and backup.edition == ENTERPRISE:
        result.path = TO_COMMUNITY
        return result
    if backup.major == target:
        result.path = SAME_VERSION
        return result
    if backup.major < OLDEST:
        return result
    if backup.saas:
        # A SaaS series between two majors (saas~17.2) has no OpenUpgrade
        # branch, and this first slice does not send it to Odoo's service.
        result.path = SAAS_SERIES
        return result
    if backup.edition == ENTERPRISE:
        result.path = ODOO_SERVICE
        result.stops.append(ENTERPRISE_NOT_YET)
        return result
    hops = [load_hop(v) for v in range(backup.major, target)]
    result.tables = [
        {"hop": h.name, "source_url": h.source_url, "commit": h.commit, "fetched": h.fetched}
        for h in hops
    ]
    result.modules = [trace(m, hops) for m in sorted(backup.modules)]
    result.path = OPENUPGRADE if not result.gaps else NOT_YET
    return result


def as_dict(result: Check) -> dict:
    return {
        "source": result.source,
        "target": result.target,
        "edition": result.edition,
        "path": result.path,
        "ready": result.ready,
        "stops": [{"reason": r, "detail": d} for r, d in result.stops],
        "not_covered": [
            {
                "module": m.module,
                "hop": m.first_gap.hop,
                "status": m.first_gap.status,
                "note": m.first_gap.note,
            }
            for m in result.gaps
            if m.first_gap
        ],
        "modules": [
            {
                "module": m.module,
                "covered": m.covered,
                "steps": [
                    {"hop": s.hop, "as": s.module, "status": s.status, "note": s.note}
                    for s in m.steps
                ],
            }
            for m in result.modules
        ],
        "tables": result.tables,
    }
