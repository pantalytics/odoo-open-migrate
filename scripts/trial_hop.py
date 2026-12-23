"""Run the hop we are building, 19.0 to 20.0, on a backup zip, with the quality checks.

    python scripts/trial_hop.py <19.0 backup.zip> <out.zip>

The only way to run this hop: the tool, its API and its MCP do not offer 20.0
(`hops.TRIAL`, docs/spikes/hop_19_20.md). Needs Docker. `scripts/make_test_zip.py
<zip> 19.0` makes a backup to try it with. Mail and scheduled actions are
off in the result, as the restore left them. The log stays beside the result. Exit code 0 when
the hop ran and every check passed, 1 otherwise.
"""

import secrets
import shutil
import sys
import tempfile
from pathlib import Path

from odoo_open_migrate import backup, compare, hops
from odoo_open_migrate.runner import RunError
from odoo_open_migrate.runner.docker import DockerRunner


def main(source: Path, out: Path) -> int:
    major = backup.read(source, source.name).major
    runner = DockerRunner(trial=True)
    with tempfile.TemporaryDirectory() as tmp:
        job = Path(tmp) / f"trial{secrets.token_hex(3)}"
        job.mkdir()
        logs = []
        try:
            steps = hops.plan(major, hops.TRIAL, trial=True)
            runner.restore(job, source)
            for step in steps:
                result = runner.hop(job, step, [], [], [])
                log = job / "logs" / f"{step[0]}-{step[1]}.log"
                logs.append(log)
                shutil.copy(log, out.with_name(f"{out.stem}-{log.name}"))
                print(f"{hops.label(step)}: {'ok' if result.ok else 'failed'}", flush=True)
                if not result.ok:
                    print(result.error_tail)
                    return 1
            checks = compare.quality(runner, job, logs)
            for c in checks:
                print(f"{c['n']:>2} {c['ok']!s:5} {c['name']}: {c['detail']}")
            runner.pack(job, out, f"{hops.TRIAL}.0")
        except (RunError, hops.NoWay) as exc:
            print(f"Refused ({exc.reason}): {exc}", file=sys.stderr)
            return 1
        finally:
            runner.cleanup(job)
    print(out)
    return 0 if all(c["ok"] is not False for c in checks) else 1


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.exit(main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()))
