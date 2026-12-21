"""A stand-in for the `docker` command: records every call, answers by rule."""

import subprocess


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
        if stdout is not subprocess.PIPE and stdout is not None:
            stdout.write(out)
            out = None
        return subprocess.CompletedProcess(cmd, rc, out, "" if out is not None else None)

    def docker_calls(self, *start):
        return [c for c in self.calls if c["cmd"][1 : 1 + len(start)] == list(start)]

    def psql_inputs(self):
        return [c["input"] for c in self.calls if "psql" in c["cmd"]]

    def odoo_runs(self):
        return [c for c in self.calls if "/usr/bin/odoo" in c["cmd"]]
