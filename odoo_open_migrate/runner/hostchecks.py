"""What this host's Docker can do for a job, looked at before one runs.

`check_docker`, `check_runtime` and `check_mounts` are asked at startup (`serve`); what they
refuse stops the server. `network_warning` is said there and does not stop it.

A job's network is `--internal`: nothing on it reaches the internet. Docker still gives its
bridge an address on the host, the gateway, and a container reaches what listens there on every
address (a database, an admin page), measured 2026-12-23. `gateway_mode_ipv4=isolated` takes
that address away (`gateway_options`); Docker has it from version 28 on. An older Docker takes
the option without a word or refuses the network, so the version decides, and the server says so.
"""

import re
import secrets
from pathlib import Path

from . import RunError, isolation

ISOLATED_FROM = 28  # the first Docker with the gateway mode `isolated`
BRIDGE = "com.docker.network.bridge.gateway_mode"
GATEWAY_OPEN = (
    "WARNING: Docker {} cannot close a job's network to this host (Docker {} can). Code from a "
    "backup can reach what listens on every address of this host. Update Docker, or close those "
    'ports for the ranges of Docker\'s networks: docs/deploy.md, "What a job can reach".'
)


class HostChecks:
    """Mixed into `DockerBase`; uses its `docker` and `image`."""

    def check_docker(self) -> None:
        if not self._docker_ok:
            if self.docker("info", "--format", "{{.ServerVersion}}", check=False).returncode:
                raise RunError("docker_missing", "the Docker daemon does not answer")
            self._docker_ok = True

    def check_mounts(self, *folders: Path) -> None:
        """The daemon sees each folder at the path this process sees it.

        The job containers bind-mount folders under the jobs and cache folders by
        their path here. In a container that talks to the host's daemon, each must
        be mounted at the same path on the host (docs/deploy.md); a file written
        here is read back through the daemon to prove it.
        """
        image = self.image(f"postgres:{self.postgres}")
        for folder in folders:
            path = Path(folder).resolve()
            path.mkdir(parents=True, exist_ok=True)
            token = secrets.token_hex(16)
            probe = path / ".oom-mount-probe"
            probe.write_text(token)
            try:
                proc = self.docker(
                    # --mount, not -v: a path the host does not have is an error, not made
                    *("run", "--rm", "--network", "none", *self.isolated(), "--mount"),
                    f"type=bind,source={path},target=/probe,readonly",
                    *("--entrypoint", "cat", image, "/probe/.oom-mount-probe"),
                    check=False,
                )
            finally:
                probe.unlink(missing_ok=True)
            if proc.returncode != 0 or (proc.stdout or "").strip() != token:
                raise RunError(
                    "mount_mismatch",
                    f"the Docker daemon does not see {path} as this process does: "
                    "mount it at the same path on the host and in the container",
                )

    def check_runtime(self) -> None:
        """`OOM_JOB_RUNTIME`, when set, is one the daemon lists (`runtime_missing`)."""
        if not self.runtime:
            return
        out = self.docker("info", "--format", "{{json .Runtimes}}", check=False).stdout or ""
        if self.runtime not in isolation.runtimes_listed(out):
            raise RunError(
                "runtime_missing",
                f"the Docker daemon has no runtime {self.runtime} (OOM_JOB_RUNTIME); "
                "install it and register it in daemon.json",
            )

    def server_version(self) -> str:
        """The daemon's version ("29.10.1"), asked once; "" when it does not say."""
        if not self._server:
            out = self.docker("version", "--format", "{{.Server.Version}}", check=False).stdout
            self._server = (out or "").strip()
        return self._server

    def isolates_gateway(self) -> bool:
        match = re.match(r"\d+", self.server_version())
        return bool(match) and int(match.group(0)) >= ISOLATED_FROM

    def gateway_options(self) -> list[str]:
        """For `docker network create`: the host has no address on the job's network."""
        if not self.isolates_gateway():
            return []
        return [a for ip in ("ipv4", "ipv6") for a in ("-o", f"{BRIDGE}_{ip}=isolated")]

    def network_warning(self) -> str:
        """What to say at startup when jobs can reach the host, else ""."""
        if self.isolates_gateway():
            return ""
        return GATEWAY_OPEN.format(self.server_version() or "here", ISOLATED_FROM)
