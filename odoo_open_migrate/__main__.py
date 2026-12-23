"""Command line: `check` a backup zip, or `serve` the tool, the API and MCP.

    python -m odoo_open_migrate check <backup.zip> [--json]
    python -m odoo_open_migrate serve [--jobs DIR] [--host H] [--port N] [--fake] [--no-ai]

`check` reads the zip's manifest and says which path the database takes to
the target version and, for Community, which installed modules OpenUpgrade
does not cover on which hop. Exit codes: 0 ready, 1 not ready (the path or a
stop says why), 2 the zip was refused (the reason is a fixed word).
"""

import argparse
import json
import os
import sys
from dataclasses import replace
from pathlib import Path

from .backup import COMMUNITY, ENTERPRISE, Backup, Refused, read
from .backup_dump import STUDIO, enterprise
from .check import TARGET, as_dict, check
from .community.plan import as_dicts
from .hops import NEWEST, OLDEST
from .modules import community_modules

SENTENCES = {
    "same_version": "Community {target} already: no version to upgrade. "
    "The job loads it, checks it and packs it again.",
    "openupgrade": "Community {source} to {target} with OpenUpgrade: every module is covered.",
    "not_yet": "{source} to {target}: not yet. OpenUpgrade does not cover {n} module(s).",
    "enterprise_to_community": "Enterprise {source} to Community {target}: Enterprise's apps "
    "are taken off, open apps take over what they can.",
    "too_new": "{source} is newer than {target}. Odoo has no downgrade.",
    "too_old": "{source} is older than this engine upgrades from (16.0).",
    "saas_series": "{source} is an Odoo Online series between two versions; not supported yet.",
}

VERDICTS = {
    "replaced": "an open app takes over, with the data",
    "partly": "an open app takes over part of it",
    "lost": "no open app, the data is exported",
}


def render(result: dict) -> str:
    lines = [
        SENTENCES[result["path"]].format(
            source=result["source"], target=result["target"], n=len(result["not_covered"])
        )
    ]
    lines += [
        f"Stops the move: {s['detail'].rstrip('.')} ({s['reason']})." for s in result["stops"]
    ]
    for gap in result["not_covered"]:
        note = f", {gap['note']}" if gap["note"] else ""
        lines.append(f"  {gap['module']}: {gap['status']} on {gap['hop']}{note}")
    for app in result.get("enterprise_apps", []):
        if app["verdict"] != "not_needed":
            lines.append(f"  {app['app']}: {VERDICTS[app['verdict']]}. {app['note']}".rstrip())
    lines.append("Ready." if result["ready"] else "Not ready.")
    return "\n".join(lines)


def read_as_the_server(path: Path) -> tuple[Backup, list[str]]:
    """The backup and its Enterprise modules, judged as an upload is (enterprisesteps.py): an
    Enterprise build with no Enterprise module is Community, Studio's own is not looked at."""
    backup = read(path, path.name)
    if backup.edition != ENTERPRISE or backup.saas or not OLDEST <= backup.major <= NEWEST:
        return backup, []
    theirs = enterprise(path, community_modules(backup.series)).modules
    if not theirs:
        return replace(backup, edition=COMMUNITY), []
    modules = {m: v for m, v in backup.modules.items() if m != STUDIO}
    return replace(backup, modules=modules), theirs


def cmd_check(args: argparse.Namespace) -> int:
    try:
        backup, theirs = read_as_the_server(Path(args.zip))
    except Refused as exc:
        if args.json:
            print(json.dumps({"refused": exc.reason, "detail": exc.detail}))
        else:
            print(f"Refused ({exc.reason}): {exc.detail}.", file=sys.stderr)
        return 2
    result = as_dict(check(backup, TARGET, theirs))
    if theirs:
        result["enterprise_apps"] = as_dicts(theirs)
    print(json.dumps(result, indent=1) if args.json else render(result))
    return 0 if result["ready"] else 1


def cmd_serve(args: argparse.Namespace) -> int:
    """The tool at /, the API at /api, MCP at /mcp. No sign-in: localhost only.

    Without `--fake`, Docker must answer first (`docker_missing`, exit 2) and
    see the jobs and cache folders at the paths this process sees them
    (`mount_mismatch`). The rest of the settings: serveconf.py. One line says
    when the AI is off, and why.
    """
    from .serveconf import ConfigError, ServeConfig
    from .server.identity import OIDC, IdentityError, Settings, loopback
    from .server.password import Password, PasswordSettings

    try:
        conf = ServeConfig.from_env()
        shared = PasswordSettings.from_env()  # refuses a password beside OIDC
        settings = None if shared else Settings.from_env()
        signin = Password(shared) if shared else OIDC(settings).discover() if settings else None
    except (ConfigError, IdentityError) as exc:
        print(f"Refused ({exc.reason}): {exc.detail}.", file=sys.stderr)
        return 2
    if signin is None and not loopback(args.host):
        print(
            "Refused (no_token): set OOM_PASSWORD, or OOM_OIDC_ISSUER and the rest "
            "(API.md, Auth), to listen beyond localhost.",
            file=sys.stderr,
        )
        return 2
    import uvicorn

    from .job import JobStore
    from .pipeline import Pipeline
    from .server.api import create_app

    if args.fake:
        from .runner.fake import FakeAgent, FakeRunner

        runner = FakeRunner(delay=1.5, fail_hop=args.fake_fail or None)
        agent = None if args.no_ai else FakeAgent()
    else:
        from .agent import Agent
        from .runner import RunError
        from .runner.docker import DockerRunner

        runner = DockerRunner(
            cache_dir=conf.cache_dir,
            image_prefix=conf.image_prefix,
            memory=conf.job_memory,
            cpus=conf.job_cpus,
            runtime=conf.job_runtime,
        )
        try:
            runner.check_docker()
            runner.check_runtime()
            runner.check_mounts(Path(args.jobs), runner.cache)
        except RunError as exc:
            print(f"Refused ({exc.reason}): {exc.detail}.", file=sys.stderr)
            return 2
        if warning := runner.network_warning():
            print(warning, file=sys.stderr)
        has_key = bool(os.environ.get("ANTHROPIC_API_KEY"))
        agent = None if args.no_ai or not has_key else Agent(cap_eur=conf.ai_cap_eur)
    if agent is None:
        why = "--no-ai was given" if args.no_ai else "ANTHROPIC_API_KEY is not set"
        print(f"The AI is off: {why}. A failed hop shows its error, and no fix is proposed.")
    from .server.bucket_upload import hide_tokens_in_access_log, startup_line

    print(startup_line(conf.upload_bucket))
    hide_tokens_in_access_log()  # an upload token is in the signer routes' path
    app = create_app(
        Pipeline(JobStore(Path(args.jobs)), runner, agent),
        signin,
        commit=conf.commit,
        support_url=conf.support_url,
        source_url=conf.source_url,
        bucket=conf.upload_bucket,
    )
    # X-Forwarded-For/-Proto count only from OOM_TRUSTED_PROXIES; links and cookies follow
    # OOM_BASE_URL either way, never a request header.
    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        log_level="info",
        proxy_headers=bool(conf.trusted_proxies),
        forwarded_allow_ips=conf.trusted_proxies or None,
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="odoo_open_migrate")
    sub = parser.add_subparsers(dest="command", required=True)
    p_check = sub.add_parser("check", help="say how a backup zip comes to the target version")
    p_check.add_argument("zip", help="an Odoo backup zip (dump.sql, filestore/, manifest.json)")
    p_check.add_argument("--json", action="store_true", help="answer as JSON")
    p_check.set_defaults(func=cmd_check)
    p_serve = sub.add_parser("serve", help="serve the tool, the HTTP API and MCP")
    p_serve.add_argument("--jobs", default="jobs", help="the folder that holds the jobs")
    p_serve.add_argument("--host", default="127.0.0.1", help="the address to listen on")
    p_serve.add_argument("--port", type=int, default=8070, help="the port to listen on")
    p_serve.add_argument("--fake", action="store_true", help="pretend: no Docker, a fixed AI")
    p_serve.add_argument(
        "--fake-fail",
        default="17.0 to 18.0",
        metavar="HOP",
        help='with --fake, the hop that fails until a fix is approved ("" for none)',
    )
    p_serve.add_argument("--no-ai", action="store_true", help="run without the AI")
    p_serve.set_defaults(func=cmd_serve)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
