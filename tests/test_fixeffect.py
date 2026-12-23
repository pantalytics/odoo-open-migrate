"""What a fix does and what runs, said to the person before they say yes (fixeffect.py)."""

import pytest
from engine_fakes import Agent, backup_zip, install

from odoo_open_migrate.fixeffect import effect, runs
from odoo_open_migrate.job import JobStore
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.recipe import BadFix, Fix
from odoo_open_migrate.runner import fixes
from odoo_open_migrate.runner.fake import FakeRunner

HOP = "17.0 to 18.0"


def fix(kind, body, why="It is needed."):
    return Fix(hop=HOP, when="pre", kind=kind, body=body, why=why)


def test_an_uninstall_says_that_the_data_goes():
    said = effect(fix("uninstall", "sale"))
    assert said == "Uninstalls sale, and every app that needs it, and deletes their data."
    assert runs(fix("uninstall", "sale")) == fixes.uninstall_script("sale")
    assert "button_immediate_uninstall" in runs(fix("uninstall", "sale"))


def test_a_rename_and_a_skip_say_what_they_are():
    assert "Renames the app old_a to new_a" in effect(fix("rename", "old_a new_a"))
    assert runs(fix("rename", "old_a new_a")) == fixes.rename_sql("old_a new_a")
    assert "Leaves out our own step tax_tags_19" in effect(fix("skip", "tax_tags_19"))
    assert runs(fix("skip", "tax_tags_19")) == ""


@pytest.mark.parametrize(
    "body, said",
    [
        ("DELETE FROM sale_order", "Deletes rows from sale_order, and rows that hang on them."),
        ("delete/* x */from only  public.res_partner p", "Deletes rows from public.res_partner"),
        ('TRUNCATE "ir_cron"', "Empties ir_cron."),
        ("DROP TABLE IF EXISTS x_a", "Drops the table x_a with its data."),
        ("ALTER TABLE a DROP COLUMN b", "Drops the column b with its data. Changes how a is"),
        ("UPDATE a SET b = 1; UPDATE c SET d = 2", "Changes rows in a and c."),
        ("INSERT INTO a VALUES (1) ON CONFLICT DO  UPDATE SET b = 1", "Adds rows to a."),
        ("DO $$ BEGIN DELETE FROM a; END $$", "Deletes rows from a"),
        ("DO $$ BEGIN EXECUTE 'DELETE ' || 'FROM a'; END $$", "(EXECUTE), so read the SQL."),
        ('DELETE FROM U&"\\0061"', "Deletes rows from"),
        ("SELECT my_function()", "We cannot sum this SQL up, so read it before you say yes."),
        ("SELECT 1 -- DELETE FROM a", "We cannot sum this SQL up"),
    ],
)
def test_sql_says_what_goes_and_what_changes(body, said):
    assert said in effect(fix("sql", body))


def test_what_goes_is_said_before_what_changes():
    said = effect(fix("sql", "UPDATE a SET b = 1; INSERT INTO c VALUES (1); DELETE FROM d"))
    assert said.index("Deletes") < said.index("Changes") < said.index("Adds")


@pytest.mark.parametrize(
    "char",
    [
        *("\u202e", "\u2066", "\u200b", "\u200d", "\u00ad", "\ufeff", "\u2028", "\u00a0", "\u3000"),
        *("\x00", "\x08", "\x1b", "\u3164", "\u2800", "\ufe0f", "\ue000", "\U000e0041"),
    ],
)
@pytest.mark.parametrize("where", ["body", "why"])
def test_a_character_nobody_sees_is_refused(char, where):
    parts = {"body": "UPDATE a SET b = 'x'", "why": "It is needed."}
    parts[where] = parts[where].replace("e", f"e{char}", 1) + f"-- {char}"
    with pytest.raises(BadFix) as err:
        fix("sql", **parts).validate()
    assert err.value.reason == "hidden_text"
    assert f"U+{ord(char):04X}" in str(err.value)


def test_letters_of_every_language_and_plain_layout_pass():
    for text in ("'Café Zürich'", "'日本語 العربية עברית'", "'👍 €'", "\t'x'\r\n\n"):
        fix("sql", f"UPDATE a SET b = {text}").validate()


def test_the_job_shows_both_with_the_proposal(tmp_path, monkeypatch):
    install(monkeypatch)
    p = Pipeline(JobStore(tmp_path / "jobs"), FakeRunner(fail_hop="16.0 to 17.0"), Agent())
    job = p.upload("a.zip", backup_zip())
    job.state, job.hop, job.target = "needs_fix", "16.0 to 17.0", "19.0"
    p.store.save(job)
    p.propose_fix(job.id, when="pre", kind="uninstall", body="sale", why="It breaks.")
    said = p.view(job.id)["proposal"]
    assert "deletes their data" in said["effect"] and "sale" in said["runs"]
    assert p.view(job.id)["fixes"][0]["effect"] == said["effect"]
