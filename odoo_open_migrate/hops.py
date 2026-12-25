"""The way from a source major to a target major: always one version at a time.

17 to 19 is two hops, 17.0 to 18.0 and 18.0 to 19.0. There is no shortcut:
OpenUpgrade ships one branch per target major, and each hop's scripts expect
the database the previous hop left behind.

`TRIAL` is a major we are building and nobody can pick: `plan` and the runner
take it only when they are asked for it by name (`trial=True`), the screens and
`targets` never offer it (docs/spikes/hop_19_20.md).
"""

OLDEST = 16
NEWEST = 19
TRIAL = 20


class NoWay(Exception):
    """No way from source to target. `reason` is a fixed word."""

    def __init__(self, reason: str, detail: str):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


def newest(trial: bool = False) -> int:
    """The newest major we run, `TRIAL` only when asked for."""
    return max(NEWEST, TRIAL) if trial else NEWEST


def plan(source: int, target: int, trial: bool = False) -> list[tuple[str, str]]:
    """The hops from `source` to `target`, as ("17.0", "18.0") pairs, in order.

    None when it is on the target already: that job has the step `steps.SAME_VERSION`."""
    if target > newest(trial):
        raise NoWay(
            "target_unsupported",
            f"{target}.0 is newer than {newest(trial)}.0, the newest we run",
        )
    if source < OLDEST:
        raise NoWay("too_old", f"{source}.0 is older than {OLDEST}.0")
    if source > target:
        raise NoWay("too_new", f"{source}.0 is newer than {target}.0; Odoo has no downgrade")
    return [(f"{v}.0", f"{v + 1}.0") for v in range(source, target)]


def label(hop: tuple[str, str]) -> str:
    """ "17.0 to 18.0", the name a hop has in the report and the coverage tables."""
    return f"{hop[0]} to {hop[1]}"


def targets(source: int, enterprise: bool = False) -> list[int]:
    """The targets a backup on `source` can go to, newest first (the default first).

    An Enterprise backup comes out as Community on `NEWEST` only: that is the version the
    open apps are for. A backup on `NEWEST` already stays there: it is loaded, checked and
    packed again, no version changes.
    """
    if enterprise or source == NEWEST:
        return [NEWEST] if OLDEST <= source <= NEWEST else []
    return list(range(NEWEST, max(source, OLDEST - 1), -1)) if source >= OLDEST else []
