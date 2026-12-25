"""The steps of a job that are not a version hop.

An Enterprise backup takes two around the versions:

- `STRIP`, first, on the version the backup is on: Enterprise's modules go, with
  Community's own code only, and what only they had is set aside.
- `OPEN_APPS`, last, on the target: the open apps that take over are installed, each
  load script puts the old data in, and what nobody took over is written to a zip.

A Community backup that is on the target already takes one, and no hop:

- `SAME_VERSION`: the apps left out go, the database is loaded once on the target with
  the code of every app, and the apps not from Odoo are updated to the code given.

They run in the same list as the version hops (`job.hops`), so a snapshot, a retry, a
fix and a failure work the same for them.
"""

STRIP = "Enterprise to Community"
OPEN_APPS = "Community to open apps"
SAME_VERSION = "Same version"
ALL = (STRIP, OPEN_APPS, SAME_VERSION)


def around(hops: list[str]) -> list[str]:
    """The steps of an Enterprise job around the version hops of a Community one."""
    return [STRIP, *hops, OPEN_APPS]


def versions(hops: list[str]) -> list[str]:
    """Only the version hops."""
    return [h for h in hops if h not in ALL]
