import io
import subprocess
import zipfile
from pathlib import Path

import pytest

from odoo_open_migrate.job import App
from odoo_open_migrate.sources import (
    CodeRefused,
    code_dir,
    from_github,
    from_zip,
    leave_out,
    parse_github,
)

APP = App("my_app", "other", detail="needs code")


def manifest(version="19.0.1.0.0", name="My app"):
    return repr({"name": name, "version": version, "depends": ["base"]})


def zip_of(files: dict[str, str | bytes], symlinks=()) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, body in files.items():
            zf.writestr(name, body)
        for name in symlinks:
            info = zipfile.ZipInfo(name)
            info.external_attr = (0o120777) << 16
            zf.writestr(info, "/etc/passwd")
    return buf.getvalue()


def refused(fn, *args, **kwargs) -> CodeRefused:
    with pytest.raises(CodeRefused) as exc:
        fn(*args, **kwargs)
    return exc.value


# The zip ------------------------------------------------------------------


@pytest.mark.parametrize("prefix", ["", "my_app-19.0/"])
def test_zip_at_top_or_one_down(tmp_path, prefix):
    data = zip_of(
        {
            f"{prefix}my_app/__manifest__.py": manifest(),
            f"{prefix}my_app/models/a.py": "x = 1\n",
        }
    )
    app = from_zip(tmp_path, APP, data, "19.0")
    assert (app.state, app.source, app.version, app.detail) == ("found", "zip", "19.0.1.0.0", "")
    placed = code_dir(tmp_path, "my_app") / "my_app"
    assert (placed / "models" / "a.py").read_text() == "x = 1\n"
    assert APP.state == "needs_code"  # the input is not changed
    assert [p.name for p in (tmp_path / "code").iterdir()] == ["my_app"]  # no workspace left


def test_zip_replaces_code_given_before(tmp_path):
    from_zip(
        tmp_path, APP, zip_of({"my_app/__manifest__.py": manifest(), "my_app/old.py": ""}), "19.0"
    )
    from_zip(tmp_path, APP, zip_of({"my_app/__manifest__.py": manifest("19.0.2.0.0")}), "19.0")
    assert not (code_dir(tmp_path, "my_app") / "my_app" / "old.py").exists()


@pytest.mark.parametrize(
    ("files", "symlinks", "reason"),
    [
        ({"../evil.py": "x"}, (), "unsafe_code"),
        ({"/abs/my_app/__manifest__.py": "x"}, (), "unsafe_code"),
        ({"my_app/__manifest__.py": manifest()}, ("my_app/link",), "unsafe_code"),
        ({"readme.txt": "hi"}, (), "not_a_module"),
        ({"other_app/__manifest__.py": manifest()}, (), "module_missing"),
        ({"my_app/__manifest__.py": "{'version': __import__('os')}"}, (), "manifest_unreadable"),
        ({"my_app/__manifest__.py": "['a']"}, (), "manifest_unreadable"),
        ({"my_app/__manifest__.py": manifest("18.0.1.0.0")}, (), "wrong_version"),
        ({"my_app/__manifest__.py": "{'name': 'x'}"}, (), "wrong_version"),
    ],
)
def test_zip_refusals(tmp_path, files, symlinks, reason):
    exc = refused(from_zip, tmp_path, APP, zip_of(files, symlinks), "19.0")
    assert exc.reason == reason
    assert not code_dir(tmp_path, "my_app").exists()


def test_wrong_version_says_what_it_found(tmp_path):
    data = zip_of({"my_app/__manifest__.py": manifest("17.0.3.1.0")})
    assert "17.0.3.1.0" in refused(from_zip, tmp_path, APP, data, "19.0").detail


def test_manifest_is_never_run(tmp_path):
    marker = tmp_path / "ran"
    body = f"open({str(marker)!r}, 'w') or {{'version': '19.0.1.0.0'}}"
    data = zip_of({"my_app/__manifest__.py": body})
    assert refused(from_zip, tmp_path, APP, data, "19.0").reason == "manifest_unreadable"
    assert not marker.exists()


def test_not_a_zip(tmp_path):
    assert refused(from_zip, tmp_path, APP, b"not a zip", "19.0").reason == "not_a_zip"


def test_zip_too_big(tmp_path, monkeypatch):
    monkeypatch.setattr("odoo_open_migrate.sources.MAX_BYTES", 100)
    data = zip_of({"my_app/__manifest__.py": manifest(), "my_app/big.bin": b"0" * 200})
    assert refused(from_zip, tmp_path, APP, data, "19.0").reason == "too_big"


def test_zip_from_a_file_object(tmp_path):
    data = zip_of({"my_app/__manifest__.py": manifest()})
    path = tmp_path / "up.zip"
    path.write_bytes(data)
    with path.open("rb") as fh:
        app = from_zip(tmp_path, APP, fh, "19.0")
    assert app.state == "found"
    assert (code_dir(tmp_path, "my_app") / "my_app" / "__manifest__.py").is_file()


def test_a_packed_zip_over_the_cap_is_refused_before_it_is_opened(tmp_path, monkeypatch):
    monkeypatch.setattr("odoo_open_migrate.sources.MAX_BYTES", 100)
    # not even a zip: the size is checked first, so this is too_big, not not_a_zip
    assert refused(from_zip, tmp_path, APP, io.BytesIO(b"x" * 101), "19.0").reason == "too_big"


def test_code_lands_only_under_the_code_folder(tmp_path):
    from odoo_open_migrate.sources import _place

    folder = tmp_path / "work" / "x"
    folder.mkdir(parents=True)
    for bad in ("..", "../../etc", ""):
        assert refused(_place, tmp_path, bad, folder).reason == "unsafe_code"


# GitHub -------------------------------------------------------------------


class FakeGit:
    """Stands in for subprocess.run: writes `layout` where git would clone."""

    def __init__(self, layout: dict[str, str] | None, returncode=0):
        self.layout = layout or {}
        self.returncode = returncode
        self.calls = []

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        if self.returncode == 0:
            dest = Path(args[-1])
            for name, body in self.layout.items():
                path = dest / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(body)
            (dest / ".git").mkdir(parents=True, exist_ok=True)
        return subprocess.CompletedProcess(args, self.returncode, "", "fatal: not found")


def test_github_module_at_top_of_repo(tmp_path):
    git = FakeGit({"my_app/__manifest__.py": manifest(), "other/__manifest__.py": manifest()})
    app = from_github(tmp_path, APP, "https://github.com/acme/addons", "19.0", git=git)
    assert (app.state, app.source, app.version) == (
        "found",
        "https://github.com/acme/addons@19.0",
        "19.0.1.0.0",
    )
    args, kwargs = git.calls[0]
    assert args[:6] == ["git", "clone", "--depth", "1", "--branch", "19.0"]
    assert "https://github.com/acme/addons.git" in args
    assert kwargs["env"]["GIT_TERMINAL_PROMPT"] == "0"
    placed = code_dir(tmp_path, "my_app")
    assert sorted(p.name for p in placed.iterdir()) == ["my_app"]


def test_github_repo_is_the_module(tmp_path):
    git = FakeGit({"__manifest__.py": manifest(), "models/a.py": ""})
    app = from_github(
        tmp_path, APP, "https://github.com/acme/my_app/tree/19.0-fix", "19.0", git=git
    )
    assert app.source == "https://github.com/acme/my_app@19.0-fix"
    placed = code_dir(tmp_path, "my_app") / "my_app"
    assert (placed / "models" / "a.py").exists()
    assert not (placed / ".git").exists()


@pytest.mark.parametrize(
    ("url", "branch"),
    [
        ("https://github.com/o/r", "19.0"),
        ("https://github.com/o/r.git", "19.0"),
        ("https://github.com/o/r/", "19.0"),
        ("https://github.com/o/r@18.0", "18.0"),
        ("https://github.com/o/r/tree/feature/x", "feature/x"),
    ],
)
def test_parse_github(url, branch):
    assert parse_github(url, "19.0") == ("o", "r", branch)


@pytest.mark.parametrize(
    "url",
    [
        "https://gitlab.com/o/r",
        "gitlab.com/o/r",
        "http://github.com.evil.example/o/r",
        "git@github.com:o/r.git",
        "https://github.com/o",
        "https://github.com/o/r@-upload-pack=x",
        "https://github.com/o/r/blob/19.0/a.py",
        "file:///etc",
    ],
)
def test_only_github_https(tmp_path, url):
    git = FakeGit({})
    assert refused(from_github, tmp_path, APP, url, "19.0", git=git).reason == "not_github"
    assert git.calls == []


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/o/r",
        "github.com/o/r",
        "www.github.com/o/r/",
        "HTTPS://GitHub.com/o/r",
        "https://github.com/o/r/",
    ],
)
def test_github_links_without_https_are_read_as_https(url):
    assert parse_github(url, "19.0") == ("o", "r", "19.0")


def test_clone_failed_says_public_only(tmp_path):
    exc = refused(
        from_github,
        tmp_path,
        APP,
        "https://github.com/o/r",
        "19.0",
        git=FakeGit({}, returncode=128),
    )
    assert exc.reason == "clone_failed"
    assert "public repositories" in exc.detail


def test_clone_timeout_is_clone_failed(tmp_path):
    def git(args, **kwargs):
        raise subprocess.TimeoutExpired(args, 1)

    exc = refused(from_github, tmp_path, APP, "https://github.com/o/r", "19.0", git=git)
    assert exc.reason == "clone_failed"


@pytest.mark.parametrize(
    ("url", "layout", "reason"),
    [
        ("https://github.com/o/r", {"other/__manifest__.py": manifest()}, "module_missing"),
        ("https://github.com/o/other", {"__manifest__.py": manifest()}, "module_missing"),
        ("https://github.com/o/r", {"README.md": "hi"}, "not_a_module"),
        ("https://github.com/o/r", {"my_app/__manifest__.py": manifest("16.0.1")}, "wrong_version"),
        ("https://github.com/o/r", {"my_app/__manifest__.py": "nope("}, "manifest_unreadable"),
    ],
)
def test_github_refusals(tmp_path, url, layout, reason):
    assert refused(from_github, tmp_path, APP, url, "19.0", git=FakeGit(layout)).reason == reason
    assert not code_dir(tmp_path, "my_app").exists()


def test_github_symlink_refused(tmp_path):
    def git(args, **kwargs):
        dest = Path(args[-1])
        (dest / "my_app").mkdir(parents=True)
        (dest / "my_app" / "__manifest__.py").write_text(manifest())
        (dest / "my_app" / "leak").symlink_to("/etc/passwd")
        return subprocess.CompletedProcess(args, 0)

    exc = refused(from_github, tmp_path, APP, "https://github.com/o/r", "19.0", git=git)
    assert exc.reason == "unsafe_code"


def test_leave_out():
    app = leave_out(App("my_app", "other", state="found", source="zip", version="19.0.1"))
    assert (app.state, app.source, app.version) == ("left_out", "", "")
