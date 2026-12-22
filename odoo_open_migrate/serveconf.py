"""What `serve` reads from the environment besides who may in (identity.py, password.py).

- `OOM_CACHE_DIR`: the runner's cache (OpenUpgrade checkouts), an absolute
  path. Default `~/.cache/odoo-open-migrate`.
- `OOM_IMAGE_PREFIX`: where Odoo's and PostgreSQL's images are pulled from.
  Default `mirror.gcr.io/library`.
- `OOM_AI_CAP_EUR`: the most the AI may spend on one job, in euros. Default 25.
- `OOM_TRUSTED_PROXIES`: comma-separated addresses or networks whose
  `X-Forwarded-*` headers count. Default none.
- `OOM_GIT_SHA`: the commit the image was built from (build arg `GIT_SHA`),
  shown at `/version`. Default none (`null`).
- `OOM_JOB_MEMORY`: the memory of each job container (PostgreSQL, Odoo), as
  Docker writes it (`12g`, `8192m`), at least 1g; swap is held to the same.
  Default `12g`.
- `OOM_JOB_CPUS`: the CPUs of each job container, above 0. Default 6.
- `OOM_JOB_RUNTIME`: the Docker runtime of every job container (PostgreSQL,
  Odoo, the helpers that touch the backup), `runsc` (gVisor) in production;
  a name of lower-case letters, digits, `_` and `-`. Empty: Docker's default
  runtime. Start-up refuses one the daemon does not list (`runtime_missing`).
- `OOM_SUPPORT_URL`: where a person gets help (https, or mailto:), shown on
  the screens when a run stops without the AI. Default none (no link).
- `OOM_SOURCE_URL`: where the source of the running version is, the link at the
  bottom of every screen (https). Default this repository; whoever changes the
  code points it at theirs (AGPL-3.0, section 13).
- `OOM_UPLOAD_S3_ENDPOINT`, `_REGION`, `_BUCKET`, `_ACCESS_KEY`, `_SECRET_KEY`
  and optionally `_PATH_STYLE`: the bucket the browser uploads a backup to
  (odoo-open-file-upload's `Bucket.from_env`). None set: no bucket, uploads
  come in as multipart. Some but not all set: `misconfigured`.

A value that is set but does not fit is a `ConfigError` with a fixed reason,
never the default.
"""

import ipaddress
import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from odoo_open_file_upload import Bucket, BucketError

from .runner.dockerbase import JOB_CPUS, JOB_MEMORY, MIRROR

AI_CAP_EUR = 25.0
SOURCE_URL = "https://github.com/pantalytics/odoo-open-migrate"
UPLOAD_PREFIX = "OOM_UPLOAD_S3"  # Bucket.from_env adds the underscore
# A registry host (with an optional port) and a path, as Docker writes them: lower case.
_COMPONENT = r"[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*"
_PREFIX = re.compile(rf"^{_COMPONENT}(?::[0-9]{{1,5}})?(?:/{_COMPONENT})*$")
_SHA = re.compile(r"^[0-9a-f]{7,40}$")
_RUNTIME = re.compile(r"^[a-z0-9_-]+$")
_MEMORY = re.compile(r"^([0-9]+)([mg])$")


class ConfigError(Exception):
    def __init__(self, reason: str, detail: str):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class ServeConfig:
    cache_dir: Path | None = None
    image_prefix: str = MIRROR
    ai_cap_eur: float = AI_CAP_EUR
    trusted_proxies: list[str] = field(default_factory=list)
    commit: str | None = None
    job_memory: str = JOB_MEMORY
    job_cpus: float = JOB_CPUS
    job_runtime: str = ""
    support_url: str | None = None
    source_url: str = SOURCE_URL
    upload_bucket: Bucket | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "ServeConfig":
        env = os.environ if env is None else env
        return cls(
            cache_dir=_cache_dir(env.get("OOM_CACHE_DIR", "")),
            image_prefix=_image_prefix(env.get("OOM_IMAGE_PREFIX", "")),
            ai_cap_eur=_ai_cap(env.get("OOM_AI_CAP_EUR", "")),
            trusted_proxies=_proxies(env.get("OOM_TRUSTED_PROXIES", "")),
            commit=_commit(env.get("OOM_GIT_SHA", "")),
            job_memory=_job_memory(env.get("OOM_JOB_MEMORY", "")),
            job_cpus=_job_cpus(env.get("OOM_JOB_CPUS", "")),
            job_runtime=_job_runtime(env.get("OOM_JOB_RUNTIME", "")),
            support_url=_support_url(env.get("OOM_SUPPORT_URL", "")),
            source_url=_source_url(env.get("OOM_SOURCE_URL", "")),
            upload_bucket=_upload_bucket(env),
        )


def _cache_dir(value: str) -> Path | None:
    value = value.strip()
    if not value:
        return None
    if not Path(value).is_absolute():
        raise ConfigError("bad_cache_dir", f"OOM_CACHE_DIR must be an absolute path, not {value!r}")
    return Path(value)


def _image_prefix(value: str) -> str:
    value = value.strip().rstrip("/")
    if not value:
        return MIRROR
    if not _PREFIX.match(value):
        raise ConfigError(
            "bad_image_prefix",
            f"OOM_IMAGE_PREFIX must be a registry path such as {MIRROR}, not {value!r}",
        )
    return value


def _ai_cap(value: str) -> float:
    value = value.strip()
    if not value:
        return AI_CAP_EUR
    try:
        cap = float(value)
    except ValueError:
        cap = math.nan
    if not math.isfinite(cap) or cap <= 0:
        raise ConfigError(
            "bad_ai_cap", f"OOM_AI_CAP_EUR must be a number of euros above 0, not {value!r}"
        )
    return cap


def _proxies(value: str) -> list[str]:
    out = []
    for item in (p.strip() for p in value.split(",")):
        if not item:
            continue
        if item == "*":
            raise ConfigError(
                "bad_trusted_proxies",
                "OOM_TRUSTED_PROXIES may not be *: anyone could then say who they are; "
                "name the proxy's address or network",
            )
        try:
            out.append(str(ipaddress.ip_network(item)))
        except ValueError:
            raise ConfigError(
                "bad_trusted_proxies",
                f"OOM_TRUSTED_PROXIES: {item!r} is not an address or a network (10.0.0.0/8)",
            ) from None
    return out


def _commit(value: str) -> str | None:
    value = value.strip().lower()
    if not value:
        return None
    if not _SHA.match(value):
        raise ConfigError("bad_git_sha", f"OOM_GIT_SHA must be a git commit, not {value!r}")
    return value


def _job_memory(value: str) -> str:
    value = value.strip().lower()
    if not value:
        return JOB_MEMORY
    match = _MEMORY.match(value)
    mib = int(match[1]) * (1024 if match[2] == "g" else 1) if match else 0
    if mib < 1024:
        raise ConfigError(
            "bad_job_memory",
            f"OOM_JOB_MEMORY must be at least 1g, written as 12g or 8192m, not {value!r}",
        )
    return value


def _job_cpus(value: str) -> float:
    value = value.strip()
    if not value:
        return JOB_CPUS
    try:
        cpus = float(value)
    except ValueError:
        cpus = math.nan
    if not math.isfinite(cpus) or cpus <= 0:
        raise ConfigError(
            "bad_job_cpus", f"OOM_JOB_CPUS must be a number of CPUs above 0, not {value!r}"
        )
    return cpus


def _job_runtime(value: str) -> str:
    value = value.strip()
    if value and not _RUNTIME.match(value):
        raise ConfigError(
            "bad_job_runtime",
            f"OOM_JOB_RUNTIME must be a Docker runtime's name such as runsc, not {value!r}",
        )
    return value


def _support_url(value: str) -> str | None:
    value = value.strip()
    if not value:
        return None
    parts = urlsplit(value)
    web = parts.scheme == "https" and parts.netloc
    mail = parts.scheme == "mailto" and "@" in parts.path
    if not (web or mail) or any(c.isspace() or c in '<>"' for c in value):
        raise ConfigError(
            "bad_support_url",
            f"OOM_SUPPORT_URL must be an https:// or mailto: link, not {value!r}",
        )
    return value


def _source_url(value: str) -> str:
    value = value.strip()
    if not value:
        return SOURCE_URL
    parts = urlsplit(value)
    if parts.scheme != "https" or not parts.netloc or any(c.isspace() or c in '<>"' for c in value):
        raise ConfigError(
            "bad_source_url", f"OOM_SOURCE_URL must be an https:// link, not {value!r}"
        )
    return value


def _upload_bucket(env: Mapping[str, str]) -> Bucket | None:
    try:
        return Bucket.from_env(UPLOAD_PREFIX, env)
    except BucketError as exc:
        raise ConfigError(exc.reason, f"{exc.detail} (the upload bucket)") from None
    except ValueError as exc:
        raise ConfigError("misconfigured", f"{UPLOAD_PREFIX}_*: {exc}") from None
