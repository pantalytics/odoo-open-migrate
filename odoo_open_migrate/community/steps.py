"""The two steps an Enterprise backup takes besides the versions.

- `STRIP`, first, on the version the backup is on: Enterprise's modules go, with
  Community's own code only, and what only they had is set aside.
- `OPEN_APPS`, last, on the target: the open apps that take over are installed, each
  load script puts the old data in, and what nobody took over is written to a zip.

They run in the same list as the version hops (`job.hops`), so a snapshot, a retry, a
fix and a failure work the same for them.
"""

STRIP = "Enterprise to Community"
OPEN_APPS = "Community to open apps"
ALL = (STRIP, OPEN_APPS)


def around(hops: list[str]) -> list[str]:
    """The steps of an Enterprise job around the version hops of a Community one."""
    return [STRIP, *hops, OPEN_APPS]


def versions(hops: list[str]) -> list[str]:
    """Only the version hops."""
    return [h for h in hops if h not in ALL]
