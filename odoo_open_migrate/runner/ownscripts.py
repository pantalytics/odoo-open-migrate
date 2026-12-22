"""Our migration scripts for a target OpenUpgrade has no scripts for yet.

`odoo_open_migrate/openupgrade_<major>/scripts/<module>/<version>/` has the
layout of `openupgrade_scripts/scripts` and is laid over a copy of it in the job
folder, which becomes Odoo's one `--upgrade-path`. Two folders on that path do not
work: Odoo skips one without a single script, as OpenUpgrade's is for 20.0, and
its noupdate files would not be found (docs/spikes/hop_19_20.md). Ours are written
to be offered to OCA.

Once OpenUpgrade, at a newer pinned commit, has a script for a module and version
we have one for too, both would run: that stops the hop with
`own_scripts_overlap`, and ours goes.
"""

import shutil
from pathlib import Path

from . import RunError

PACKAGE = Path(__file__).parent.parent


def folder(target: str) -> Path | None:
    """Our scripts for the hop to `target` ("20.0"), or None when there are none."""
    path = PACKAGE / f"openupgrade_{target.split('.')[0]}" / "scripts"
    return path if path.is_dir() else None


def scripts(root: Path) -> set[str]:
    """`<module>/<version>` of every folder with a migration script in `root`."""
    return {
        f.parent.relative_to(root).as_posix()
        for stage in ("pre", "post", "end")
        for f in Path(root).glob(f"*/*/{stage}-*.py")
    }


def place(job_dir: Path, target: str, openupgrade: Path) -> Path | None:
    """OpenUpgrade's scripts with ours over them, in the job folder, which the Docker
    daemon can mount (docs/deploy.md); None when we have none for `target`."""
    source = folder(target)
    if source is None:
        return None
    theirs = Path(openupgrade) / "openupgrade_scripts" / "scripts"
    both = scripts(source) & scripts(theirs)
    if both:
        raise RunError("own_scripts_overlap", f"OpenUpgrade has these too: {sorted(both)}")
    dest = Path(job_dir) / "own_scripts"
    shutil.rmtree(dest, ignore_errors=True)
    shutil.copytree(theirs, dest)
    skip = shutil.ignore_patterns("__pycache__")
    shutil.copytree(source, dest, ignore=skip, dirs_exist_ok=True)
    return dest
