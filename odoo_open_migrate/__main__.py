"""Command line: `python -m odoo_open_migrate check <backup.zip> [--json]`.

`check` reads the zip's manifest and says which path the database takes to
the target version and, for Community, which installed modules OpenUpgrade
does not cover on which hop. Exit codes: 0 ready, 1 not ready (the path or a
stop says why), 2 the zip was refused (the reason is a fixed word).
"""

import argparse
import json
import sys
from pathlib import Path

from .backup import Refused, read
from .check import TARGET, as_dict, check

SENTENCES = {
    "same_version": "Already on {target}. Nothing to upgrade.",
    "openupgrade": "Community {source} to {target} with OpenUpgrade: every module is covered.",
    "not_yet": "Community {source} to {target}: not yet. OpenUpgrade does not cover {n} module(s).",
    "odoo_upgrade_service": "Enterprise {source} to {target} through Odoo's upgrade service.",
    "too_new": "{source} is newer than {target}. Odoo has no downgrade.",
    "too_old": "{source} is older than this engine upgrades from (16.0).",
    "saas_series": "{source} is an Odoo Online series between two versions; not supported yet.",
}


def render(result: dict) -> str:
    lines = [
        SENTENCES[result["path"]].format(
            source=result["source"], target=result["target"], n=len(result["not_covered"])
        )
    ]
    lines += [f"Stops the move: {s['detail']} ({s['reason']})." for s in result["stops"]]
    for gap in result["not_covered"]:
        note = f", {gap['note']}" if gap["note"] else ""
        lines.append(f"  {gap['module']}: {gap['status']} on {gap['hop']}{note}")
    lines.append("Ready." if result["ready"] else "Not ready.")
    return "\n".join(lines)


def cmd_check(args: argparse.Namespace) -> int:
    try:
        backup = read(Path(args.zip))
    except Refused as exc:
        if args.json:
            print(json.dumps({"refused": exc.reason, "detail": exc.detail}))
        else:
            print(f"Refused ({exc.reason}): {exc.detail}.", file=sys.stderr)
        return 2
    result = as_dict(check(backup, target=TARGET))
    print(json.dumps(result, indent=1) if args.json else render(result))
    return 0 if result["ready"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="odoo_open_migrate")
    sub = parser.add_subparsers(dest="command", required=True)
    p_check = sub.add_parser("check", help="say how a backup zip comes to the target version")
    p_check.add_argument("zip", help="an Odoo backup zip (dump.sql, filestore/, manifest.json)")
    p_check.add_argument("--json", action="store_true", help="answer as JSON")
    p_check.set_defaults(func=cmd_check)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
