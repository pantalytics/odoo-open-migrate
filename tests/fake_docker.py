"""A stand-in for the `docker` command: records every call, answers by rule."""

import os
import subprocess

from odoo_open_migrate.recipe import Fix


def sql_of(cmd, input=None):
    cmd = list(cmd)
    if "psql" in cmd and "-c" in cmd[cmd.index("psql") :]:
        return cmd[len(cmd) - 1 - cmd[::-1].index("-c") + 1]
    return input


class FakeDocker:
    def __init__(self):
        self.calls: list[dict] = []
        self.rules: list[tuple] = []  # (predicate, returncode, stdout)

    def on(self, predicate, returncode=0, stdout=""):
        """Answer calls for which `predicate(args, input)` holds; the latest rule wins."""
        self.rules.insert(0, (predicate, returncode, stdout))

    def run(self, cmd, input=None, stdout=None, stderr=None, text=None, timeout=None, **kw):
        self.calls.append({"cmd": list(cmd), "input": input})
        rc, out = 0, ""
        for predicate, returncode, answer in self.rules:
            if predicate(cmd, input):
                rc, out = returncode, answer(cmd, input) if callable(answer) else answer
                break
        if isinstance(stdout, int) and stdout >= 0:  # a pipe (the capped log)
            os.write(stdout, (out or "").encode())
            out = None
        elif stdout is not subprocess.PIPE and stdout is not None:
            stdout.write(out)
            out = None
        return subprocess.CompletedProcess(cmd, rc, out, "" if out is not None else None)

    def docker_calls(self, *start):
        return [c for c in self.calls if c["cmd"][1 : 1 + len(start)] == list(start)]

    def psql_inputs(self):
        """The SQL of each psql call: its `-c` argument (stdin only for a streamed dump)."""
        return [sql_of(c["cmd"], c["input"]) for c in self.calls if "psql" in c["cmd"]]

    def odoo_runs(self):
        return [c for c in self.calls if "/usr/bin/odoo" in c["cmd"]]


def has(*words):
    return lambda cmd, inp: all(w in cmd for w in words)


def fix(kind, body, when="pre", fid=None):
    f = Fix(hop="18.0 to 19.0", when=when, kind=kind, body=body, why="test", approved=True)
    if fid:
        f.id = fid
    return f
