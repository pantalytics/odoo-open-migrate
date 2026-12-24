"""Where an app's new code comes from, and the check on it (docs/plan.md 3.6).

An app that is not Odoo's own and not on OCA needs its code for the target
version. The person gives a zip or a public GitHub repository, or leaves the
app out. We never port code: we check that what we got is the module, for
the target version, and put it where the hops find it:

    <job>/code/<module>/<module>/__manifest__.py

The check reads `__manifest__.py` with `ast.literal_eval` and never runs it.
Every refusal is a `CodeRefused` with a fixed reason:

- `not_a_zip`, `unsafe_code` (an absolute path, `..` or a symlink),
  `too_big` (over 200 MB, packed or unpacked)
- `not_github` (a GitHub link may leave out `https://` or say `http://`; any
  other host is refused), `clone_failed`, `no_git`
- `not_a_module` (no `__manifest__.py`), `manifest_unreadable`,
  `wrong_version`, `module_missing` (a module, but not this one)
"""

import ast
import io
import os
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from .job import FULL, App

MAX_BYTES = 200 * 1024 * 1024
CLONE_TIMEOUT = 300  # seconds
MANIFEST = "__manifest__.py"

_GITHUB = re.compile(
    r"^https://github\.com/(?P<owner>[A-Za-z0-9][A-Za-z0-9-]*)/(?P<repo>[A-Za-z0-9._-]+?)"
    r"(?:\.git)?(?:/tree/(?P<tree>[^\s]+?)|@(?P<at>[^\s/@][^\s@]*))?/?$"
)
_BRANCH = re.compile(r"^[A-Za-z0-9._][A-Za-z0-9._/-]*$")


class CodeRefused(Exception):
    """The code given for an app cannot be used. `reason` is a fixed word."""

    def __init__(self, reason: str, detail: str):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


def code_dir(job_dir: Path, module: str) -> Path:
    """The folder the hops add to the addons path for this app."""
    return Path(job_dir) / "code" / module


def _workspace(job_dir: Path) -> Path:
    root = Path(job_dir) / "code"
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=".new-", dir=root))


def read_manifest(folder: Path) -> dict:
    path = folder / MANIFEST
    if not path.is_file():
        raise CodeRefused("not_a_module", f"{folder.name} has no {MANIFEST}")
    try:
        data = ast.literal_eval(path.read_text(encoding="utf-8"))
    except (ValueError, SyntaxError, UnicodeDecodeError, MemoryError, RecursionError):
        raise CodeRefused(
            "manifest_unreadable", f"{folder.name}/{MANIFEST} is not a plain dictionary"
        ) from None
    if not isinstance(data, dict):
        raise CodeRefused("manifest_unreadable", f"{folder.name}/{MANIFEST} is not a dictionary")
    return data


def verify(folder: Path, module: str, target: str) -> str:
    """Check the module folder; return the version its manifest says."""
    if folder.name != module:
        raise CodeRefused("module_missing", f"found module {folder.name}, not {module}")
    manifest = read_manifest(folder)
    version = manifest.get("version")
    if not isinstance(version, str) or not version.strip():
        raise CodeRefused(
            "wrong_version", f"the manifest of {module} gives no version; {target} is needed"
        )
    if not version.startswith(target + "."):
        raise CodeRefused(
            "wrong_version", f"the manifest of {module} says version {version}, not {target}"
        )
    return version


def _place(job_dir: Path, module: str, folder: Path) -> Path:
    """Move a verified module folder to its place, replacing code given before."""
    dest = code_dir(job_dir, module)
    root = (Path(job_dir) / "code").resolve()
    where = dest.resolve()
    if where == root or not where.is_relative_to(root):
        raise CodeRefused("unsafe_code", f"{module} is not a name the code folder can take")
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    shutil.move(str(folder), dest / module)
    return dest / module


def _find(root: Path, module: str) -> Path:
    """The module folder at the top of `root` or one level down."""
    for candidate in (root / module, *(p / module for p in sorted(root.iterdir()) if p.is_dir())):
        if (candidate / MANIFEST).is_file():
            return candidate
    others = sorted({p.parent.name for p in root.glob(f"*/{MANIFEST}")})
    others += sorted({p.parent.name for p in root.glob(f"*/*/{MANIFEST}")})
    if others:
        raise CodeRefused("module_missing", f"no module {module} here; found {', '.join(others)}")
    raise CodeRefused("not_a_module", f"no folder with a {MANIFEST} for {module}")


# The zip --------------------------------------------------------------------


def _safe_members(zf: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    total = 0
    for info in zf.infolist():
        path = PurePosixPath(info.filename.replace("\\", "/"))
        if path.is_absolute() or ".." in path.parts or re.match(r"^[A-Za-z]:", info.filename):
            raise CodeRefused("unsafe_code", f"the zip holds a path outside it: {info.filename}")
        if stat.S_ISLNK(info.external_attr >> 16):
            raise CodeRefused("unsafe_code", f"the zip holds a symlink: {info.filename}")
        total += info.file_size
        if total > MAX_BYTES:
            raise CodeRefused("too_big", "the zip unpacks to more than 200 MB")
    return zf.infolist()


def _extract(zf: zipfile.ZipFile, members: list[zipfile.ZipInfo], into: Path) -> None:
    """Unpack, counting the bytes really written: a zip can lie about its sizes."""
    written = 0
    for info in members:
        target = into.joinpath(*PurePosixPath(info.filename.replace("\\", "/")).parts)
        if info.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(info) as src, open(target, "wb") as out:
            while chunk := src.read(1024 * 1024):
                written += len(chunk)
                if written > MAX_BYTES:
                    raise CodeRefused("too_big", "the zip unpacks to more than 200 MB")
                out.write(chunk)


def from_zip(job_dir: Path, app: App, data: bytes | BinaryIO, target: str) -> App:
    """Take the app's code from an uploaded zip (bytes, or a seekable file). Raises
    `CodeRefused`; a zip over 200 MB is refused before it is opened."""
    source = io.BytesIO(data) if isinstance(data, bytes | bytearray) else data
    size = source.seek(0, io.SEEK_END)
    source.seek(0)
    if size > MAX_BYTES:
        raise CodeRefused("too_big", "the zip is larger than 200 MB")
    work = _workspace(job_dir)
    try:
        try:
            zf = zipfile.ZipFile(source)
        except zipfile.BadZipFile:
            raise CodeRefused("not_a_zip", "the upload is not a zip file") from None
        with zf:
            try:
                _extract(zf, _safe_members(zf), work)
            except (zipfile.BadZipFile, NotImplementedError, OSError) as exc:
                if getattr(exc, "errno", None) in FULL:
                    raise  # ours, not the zip's
                raise CodeRefused("not_a_zip", f"the zip cannot be unpacked ({exc})") from None
        folder = _find(work, app.module)
        version = verify(folder, app.module, target)
        _place(job_dir, app.module, folder)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return replace(app, state="found", source="zip", version=version, detail="")


# GitHub ---------------------------------------------------------------------


def parse_github(url: str, target: str) -> tuple[str, str, str]:
    """(owner, repo, branch) from a github.com URL; the branch defaults to the target.

    `http://github.com/...`, `github.com/...` and `www.github.com` are read as
    `https://github.com/...`; a trailing slash is dropped.
    """
    match = _GITHUB.match(normalise_github(url))
    if not match:
        raise CodeRefused(
            "not_github",
            "give a link like https://github.com/owner/repo, with /tree/<branch> or @<branch>",
        )
    branch = match.group("tree") or match.group("at") or target
    branch = branch.rstrip("/")
    if not _BRANCH.match(branch) or ".." in branch:
        raise CodeRefused("not_github", f"{branch} is not a branch name we accept")
    return match.group("owner"), match.group("repo"), branch


def normalise_github(url: str) -> str:
    text = url.strip().rstrip("/")
    text = re.sub(r"^http://", "https://", text, flags=re.IGNORECASE)
    if not re.match(r"^[a-z][a-z0-9+.-]*://", text, flags=re.IGNORECASE):
        text = "https://" + text
    return re.sub(
        r"^https://(www\.)?github\.com/", "https://github.com/", text, flags=re.IGNORECASE
    )


def _check_tree(folder: Path) -> None:
    total = 0
    for path in folder.rglob("*"):
        if path.is_symlink():
            raise CodeRefused("unsafe_code", f"the repository holds a symlink: {path.name}")
        if path.is_file():
            total += path.stat().st_size
            if total > MAX_BYTES:
                raise CodeRefused("too_big", "the module is more than 200 MB")


def from_github(
    job_dir: Path,
    app: App,
    url: str,
    target: str,
    git: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> App:
    """Take the app's code from a public GitHub repository. Raises `CodeRefused`."""
    owner, repo, branch = parse_github(url, target)
    clone_url = f"https://github.com/{owner}/{repo}.git"
    work = _workspace(job_dir)
    clone = work / "repo"
    failed = CodeRefused(
        "clone_failed",
        f"could not clone branch {branch} of github.com/{owner}/{repo};"
        " only public repositories work for now",
    )
    try:
        try:
            done = git(
                [
                    *("git", "clone", "--depth", "1", "--branch", branch, "--single-branch"),
                    *("--", clone_url, str(clone)),
                ],
                capture_output=True,
                text=True,
                timeout=CLONE_TIMEOUT,
                env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "true"},
                check=False,
            )
        except FileNotFoundError:
            raise CodeRefused("no_git", "git is not installed on this worker") from None
        except subprocess.TimeoutExpired:
            raise failed from None
        if done.returncode != 0 or not clone.is_dir():
            raise failed
        if (clone / MANIFEST).is_file():
            if repo != app.module:
                name = read_manifest(clone).get("name", repo)
                raise CodeRefused(
                    "module_missing", f"the repository is module {repo} ({name}), not {app.module}"
                )
            folder = clone
        else:
            folder = clone / app.module
            if not (folder / MANIFEST).is_file():
                others = sorted(p.parent.name for p in clone.glob(f"*/{MANIFEST}"))
                if others:
                    raise CodeRefused(
                        "module_missing",
                        f"no module {app.module} at the top of the repository;"
                        f" found {', '.join(others)}",
                    )
                raise CodeRefused("not_a_module", f"no folder {app.module} with a {MANIFEST}")
        shutil.rmtree(folder / ".git", ignore_errors=True)
        _check_tree(folder)
        if folder == clone:
            folder = clone.rename(work / app.module)
        version = verify(folder, app.module, target)
        _place(job_dir, app.module, folder)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    source = f"https://github.com/{owner}/{repo}@{branch}"
    return replace(app, state="found", source=source, version=version, detail="")


def leave_out(app: App) -> App:
    """The person leaves this app out: it is not installed on the target."""
    return replace(app, state="left_out", source="", version="", detail="")
