"""The code of Odoo's own website themes, from Odoo's public repository.

Odoo keeps its themes (LGPL-3) in https://github.com/odoo/design-themes, apart from
Community's code, so the image of the target has none of them. `modules.sort_apps` knows them
by name (`data/themes.json`, read by scripts/fetch_coverage.py) and marks each as found, at the
commit of that list. When the run starts the pipeline fetches the job's themes here, that commit
and those folders only, and puts each where the last hop finds it: `<job>/code/<theme>/<theme>/`.

A theme's manifest says `2.0.0`, not `19.0.2.0.0`: its series is its branch, so the version check
on a customer's code (`sources.verify`) does not fit it. The other checks do.

A failure is `FetchFailed` with `open_app_fetch_failed`, which a retry can cure.
"""

import os
import shutil
import subprocess
from pathlib import Path

from . import sources
from .job import App

REPO = "https://github.com/odoo/design-themes"
REASON = "open_app_fetch_failed"
TIMEOUT = 900  # seconds per git command


class FetchFailed(Exception):
    def __init__(self, detail: str):
        super().__init__(f"{REASON}: {detail}")
        self.reason = REASON
        self.detail = detail


def _git(folder: Path, *args: str) -> None:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "true"}
    try:
        done = subprocess.run(
            ["git", "-C", str(folder), *args],
            **{"capture_output": True, "text": True, "timeout": TIMEOUT, "env": env},
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        raise FetchFailed(f"Odoo's themes could not be fetched ({type(exc).__name__})") from None
    if done.returncode != 0:
        said = (done.stderr.strip().splitlines() or ["git gave no reason"])[-1]
        raise FetchFailed(f"Odoo's themes could not be fetched ({said})")


def fetch(job_dir: Path, apps: list[App]) -> None:
    """Put the code of `apps`, all themes of one commit, in the job's code folder."""
    if not apps:
        return
    url, _, commit = apps[0].source.rpartition("@")
    names = [a.module for a in apps]
    work = sources._workspace(job_dir)
    clone = work / "themes"
    clone.mkdir()
    try:
        _git(clone, "init", "-q")
        _git(clone, "remote", "add", "origin", url)
        _git(clone, "sparse-checkout", "set", *names)
        _git(clone, "fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", commit)
        _git(clone, "checkout", "-q", "--detach", "FETCH_HEAD")
        for name in names:
            try:
                sources.read_manifest(clone / name)
                sources._check_tree(clone / name)
            except sources.CodeRefused as exc:
                raise FetchFailed(f"{name} of Odoo's themes: {exc.detail}") from None
        for name in names:
            sources._place(job_dir, name, clone / name)
    finally:
        shutil.rmtree(work, ignore_errors=True)
