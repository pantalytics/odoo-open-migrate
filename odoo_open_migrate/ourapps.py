"""Pantalytics' own open apps in a backup: their code comes from their public repository.

They are not on PyPI, so `modules.sort_apps` finds them `other`, and the person would be asked
for code that is ours. `data/ours.json` says which repository has which module; the branch is
the target's. Where that has no such branch the app stays `needs_code`, with why.
"""

import json
from collections.abc import Callable
from pathlib import Path

from .job import App

OURS: dict[str, str] = json.loads((Path(__file__).parent / "data" / "ours.json").read_text())


def with_code(
    job_dir: Path, apps: list[App], target: str, take: Callable, refused: type[Exception]
) -> list[App]:
    """`apps` with the code of ours put in the job's folder; `take` is `sources.from_github`."""
    out = []
    for app in apps:
        if app.state == "needs_code" and app.module in OURS:
            try:
                app = take(job_dir, app, OURS[app.module], target)
            except refused as exc:
                app.detail = exc.detail
        out.append(app)
    return out
