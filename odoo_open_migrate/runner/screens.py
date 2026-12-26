"""Two things of ours that run inside Odoo besides the steps of a hop.

`KEEP`: `keep/oom_keep` is loaded beside Odoo's own code in every update of modules. It keeps a
record a module stops shipping when a person changed it or something of theirs refers to it.

`screens`: after the last step, the result is loaded once with the target's own Odoo, and every
screen, menu, filter, automation, template and page is looked at (screens/*.py). It changes one
thing: a view of the customer's own that no longer fits loses the parts that do not, or is
switched off, so its screen opens; the old text stays in the database.
"""

import json
import logging
import re
import shutil
from pathlib import Path

from .. import keep, screens
from . import RunError, fixes
from .dockerbase import CORE_ADDONS

log = logging.getLogger(__name__)

HERE = Path(screens.__file__).parent
PARTS = ("paths", "modern", "views", "refs", "pages")
KEEP = Path(keep.__file__).parent
KEEP_AT = "/keep"
KEEP_OFF = "Failed to load server-wide module `oom_keep`"
# The module is never installed; Odoo still writes down every module it finds.
FORGET_KEEP = (
    "DELETE FROM ir_model_data WHERE model = 'ir.module.module' AND name = 'module_oom_keep'; "
    "DELETE FROM ir_module_module WHERE name = 'oom_keep';"
)
LOADED_WITH = "loaded_with.json"  # in the job folder: the open apps' code and packages
_SAID = re.compile(r"^OOM screens (\{.*\})$", re.M)


def script(gone: dict[str, list[str]]) -> str:
    """The parts as one program; `GONE`: model to the fields the new version does not have."""
    text = "\n".join([f"GONE = {gone!r}", *((HERE / f"{p}.py").read_text() for p in PARTS)])
    return f"exec(compile({text!r}, 'oom', 'exec'), globals())\n"


class ScreenSteps:
    """Mixed into `DockerRunner`."""

    def with_keep(self, job_dir: Path, image: str, args, fh, *, mounts=(), addons=()) -> bool:
        """`odoo <args>` with `KEEP` beside it; False when Odoo ran without it.

        `KEEP` is copied into the job folder: the Docker daemon can mount that, and not a
        folder of this package when the server itself runs in a container (docs/deploy.md).
        Odoo only logs a server wide module it cannot load, and goes on without."""
        dest = Path(job_dir) / "keep"
        shutil.rmtree(dest, ignore_errors=True)
        shutil.copytree(KEEP, dest, ignore=shutil.ignore_patterns("__pycache__"))
        mounts = (*mounts, "-v", f"{dest.resolve()}:{KEEP_AT}:ro")
        fh.flush()
        start = fh.tell()
        rc = self.odoo(job_dir, image, args, fh, mounts=mounts, addons=tuple(addons))
        with open(fh.name, errors="replace") as log:
            log.seek(start)
            off = any(KEEP_OFF in line for line in log)
        fh.seek(0, 2)
        fh.write(f"oom: odoo exit {rc}\n")
        if off:
            fh.write("ERROR oom: oom_keep, which keeps the customer's records, did not load\n")
        return rc == 0 and not off

    def screens(self, job_dir: Path, target: str, addons: list[Path], gone: dict) -> dict:
        """What of `work` does not open or names what is gone; `{}` when it could not be seen."""
        job_dir, image = Path(job_dir), self.image(f"odoo:{target}")
        paths, mounts = list(addons), ()
        with_open = job_dir / LOADED_WITH
        if with_open.exists():
            kept = json.loads(with_open.read_text())
            paths, mounts = [Path(p) for p in kept["addons"]], tuple(kept["mounts"])
        self.changed(job_dir)
        where = ",".join([CORE_ADDONS, *(f"/mnt/addons/{i}" for i in range(len(paths)))])
        args = ["shell", *self.db_args(job_dir), "--no-http", f"--addons-path={where}"]
        args += ["--log-level=error", *fixes.NEUTRALIZE_ARGS]
        path = job_dir / "logs" / "screens.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w") as fh:
            rc = self.odoo(
                job_dir, image, args, fh, mounts=mounts, addons=tuple(paths), input=script(gone)
            )
        said = _SAID.findall(path.read_text(errors="replace"))
        if rc != 0 or not said:
            log.warning("the screens could not be looked at (exit %s)", rc)
            raise RunError("query_failed", "the screens could not be looked at, see screens.log")
        return json.loads(said[-1])
