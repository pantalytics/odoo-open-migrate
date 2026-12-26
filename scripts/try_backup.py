"""A backup zip through the pipeline in Docker as the server would, its databases kept.

    python scripts/try_backup.py <backup.zip> --work <folder> [--leave-out module ...]

To find out why a check failed: the server removes a job's databases when it is done, this
leaves `ref` and `work` in the container `oom-<job>-db`. Prints the checks that failed and
writes the whole report to <folder>/report-<job>.json. Afterwards `docker rm -f -v` the
containers and remove the volumes and network named `oom-<job>*`.
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from odoo_open_migrate.job import JobStore  # noqa: E402
from odoo_open_migrate.pipeline import Pipeline  # noqa: E402
from odoo_open_migrate.runner.docker import DockerRunner  # noqa: E402

DAY = 24 * 3600


class KeepingRunner(DockerRunner):
    def cleanup(self, job_dir: Path) -> None:
        """Nothing goes: the databases are what this is run for."""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("backup", type=Path)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--target", default="19.0")
    ap.add_argument("--leave-out", nargs="*", default=[])
    args = ap.parse_args()
    work = args.work.resolve()
    pipeline = Pipeline(JobStore(work / "jobs"), KeepingRunner(cache_dir=work / "cache"))
    with args.backup.open("rb") as fh:
        job = pipeline.upload(args.backup.name, fh)
    print("job", job.id, flush=True)
    checking = pipeline._checks.get(job.id)
    if checking:
        checking.join(DAY)
    pipeline.set_target(job.id, args.target)
    for module in args.leave_out:
        pipeline.leave_out(job.id, module)
    pipeline.start(job.id)
    job = pipeline.wait(job.id, timeout=DAY)
    print(job.state, job.error or "")
    (work / f"report-{job.id}.json").write_text(json.dumps(job.report, indent=1))
    for check in job.report.get("checks", []):
        if check.get("ok") is False:
            print(f"{check['n']} {check['name']}: {check['detail']}\n")
    return 0 if job.state == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
