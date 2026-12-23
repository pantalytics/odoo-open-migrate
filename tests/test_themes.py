"""Odoo's own themes: known by name, their code fetched by us and never asked for."""

import subprocess
from types import SimpleNamespace

import pytest

from odoo_open_migrate import coverage, modules, themes
from odoo_open_migrate.job import App

GIT = ("git", "-c", "user.name=t", "-c", "user.email=t@example.com")


def test_a_theme_of_odoos_is_not_asked_for_and_pypi_is_not_asked_about_it():
    asked = []

    def pypi(name):
        asked.append(name)
        return []

    installed = {"website": "18.0.1.0", "theme_zap": "18.0.2.0.0", "theme_common": "18.0.1.1"}
    installed["theme_of_a_vendor"] = "18.0.1.0"
    apps = {a.module: a for a in modules.sort_apps(installed, "18.0", "19.0", pypi=pypi)}
    assert asked == ["theme_of_a_vendor"]
    assert apps["theme_of_a_vendor"].state == "needs_code"
    zap = apps["theme_zap"]
    commit = coverage.load_themes(19).commit
    assert (zap.kind, zap.state, zap.version) == ("theme", "found", "19.0")
    assert zap.source == f"https://github.com/odoo/design-themes@{commit}"
    assert apps["theme_common"].kind == "theme"


def test_every_series_we_take_has_its_list_at_a_commit():
    for major in (16, 17, 18, 19):
        found = coverage.load_themes(major)
        assert "theme_common" in found.modules and len(found.commit) == 40


@pytest.fixture
def repo(tmp_path):
    """A small repository of themes, made here."""
    root = tmp_path / "design-themes"
    for name in ("theme_common", "theme_zap", "theme_other"):
        (root / name / "static").mkdir(parents=True)
        (root / name / "__manifest__.py").write_text(f"{{'name': '{name}', 'version': '2.0.0'}}")
        (root / name / "static" / "a.txt").write_text(name)
    for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "themes"]):
        subprocess.run([*GIT, *args], cwd=root, check=True)
    subprocess.run([*GIT, "config", "uploadpack.allowAnySHA1InWant", "true"], cwd=root, check=True)
    subprocess.run([*GIT, "config", "uploadpack.allowFilter", "true"], cwd=root, check=True)
    head = subprocess.run([*GIT, "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True)
    return SimpleNamespace(url=root.as_uri(), commit=head.stdout.strip(), root=root)


def theme(name, repo, state="found"):
    return App(name, "theme", state=state, source=f"{repo.url}@{repo.commit}", version="19.0")


def test_the_themes_of_the_job_are_put_where_the_last_hop_finds_them(tmp_path, repo):
    job = tmp_path / "job"
    themes.fetch(job, [theme("theme_zap", repo), theme("theme_common", repo)])
    for name in ("theme_zap", "theme_common"):
        assert (job / "code" / name / name / "static" / "a.txt").read_text() == name
    assert sorted(p.name for p in (job / "code").iterdir()) == ["theme_common", "theme_zap"]


def test_a_theme_that_cannot_be_fetched_is_a_named_reason(tmp_path, repo):
    gone = SimpleNamespace(url=repo.url + "-gone", commit=repo.commit)
    with pytest.raises(themes.FetchFailed) as refused:
        themes.fetch(tmp_path / "job", [theme("theme_zap", gone)])
    assert refused.value.reason == "open_app_fetch_failed"
    with pytest.raises(themes.FetchFailed) as refused:
        themes.fetch(tmp_path / "job", [theme("theme_missing", repo)])
    assert "theme_missing" in refused.value.detail
    assert not list((tmp_path / "job" / "code").iterdir())


def test_a_theme_with_a_symlink_is_refused(tmp_path, repo):
    (repo.root / "theme_zap" / "link").symlink_to("/etc/passwd")
    subprocess.run([*GIT, "add", "."], cwd=repo.root, check=True)
    subprocess.run([*GIT, "commit", "-qm", "link"], cwd=repo.root, check=True)
    head = subprocess.run(
        [*GIT, "rev-parse", "HEAD"], cwd=repo.root, capture_output=True, text=True
    )
    repo.commit = head.stdout.strip()
    with pytest.raises(themes.FetchFailed):
        themes.fetch(tmp_path / "job", [theme("theme_zap", repo)])
