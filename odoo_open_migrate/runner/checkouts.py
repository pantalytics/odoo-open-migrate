"""OpenUpgrade and openupgradelib, checked out once per commit into the runner's cache."""

import json
import re
import shutil
import subprocess
from pathlib import Path

from . import RunError
from .streams import last_line

OPENUPGRADE_GIT = "https://github.com/OCA/OpenUpgrade.git"
OPENUPGRADELIB_GIT = "https://github.com/OCA/openupgradelib.git"
# openupgradelib master as measured in the spike (docs/spikes/l10n_nl.md).
OPENUPGRADELIB_COMMIT = "3d0e6e0435ba1cca74a4003b15c3f16c382c122b"
DATA_DIR = Path(__file__).parent.parent / "data"
_SERIES = re.compile(r"^(\d+)\.0$")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")


class Checkouts:
    """A mixin: `self.cache` and `self.oulib_commit` are DockerBase's."""

    cache: Path
    oulib_commit: str

    # -- OpenUpgrade checkouts ------------------------------------------------

    def openupgrade(self, source: str, target: str) -> Path:
        """OpenUpgrade's target branch, at the commit this hop's coverage table was read from."""
        a, b = _SERIES.match(source), _SERIES.match(target)
        table = DATA_DIR / f"{a.group(1)}-{b.group(1)}.json" if a and b else None
        if table is None or not table.exists():
            raise RunError(
                "openupgrade_fetch_failed",
                f"no OpenUpgrade commit is pinned for {source} to {target}",
            )
        commit = json.loads(table.read_text()).get("commit", "")
        if not _COMMIT.match(commit):
            raise RunError("openupgrade_fetch_failed", f"{table.name} pins no commit")
        return self.checkout(OPENUPGRADE_GIT, "OpenUpgrade", commit)

    def openupgradelib(self) -> Path:
        return self.checkout(OPENUPGRADELIB_GIT, "openupgradelib", self.oulib_commit)

    def checkout(self, url: str, name: str, commit: str) -> Path:
        """`url` at `commit` in the cache, fetched once (the commit alone, no history)."""
        if not _COMMIT.match(commit):
            raise RunError("openupgrade_fetch_failed", f"{name}: {commit!r} is not a commit")
        dest = self.cache / f"{name}-{commit}"
        if dest.is_dir():
            return dest
        tmp = self.cache / f".{name}-{commit}.tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        for args in (
            ["init", "-q"],
            ["fetch", "-q", "--depth", "1", url, commit],
            ["checkout", "-q", "--detach", "FETCH_HEAD"],
        ):
            try:
                proc = subprocess.run(
                    ["git", "-C", str(tmp), *args], capture_output=True, text=True, timeout=900
                )
            except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
                shutil.rmtree(tmp, ignore_errors=True)
                raise RunError("openupgrade_fetch_failed", f"{name}: {exc}") from None
            if proc.returncode != 0:
                shutil.rmtree(tmp, ignore_errors=True)
                raise RunError("openupgrade_fetch_failed", f"{name}: {last_line(proc.stderr)}")
        tmp.rename(dest)
        return dest
