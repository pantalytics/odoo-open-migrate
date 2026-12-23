"""Quality check 5 (compare_files.py): a file that is another file after the upgrade."""

from test_compare import FakeRunner

from odoo_open_migrate.compare import Compare


def check(tmp_path, ref: dict, work: dict) -> dict:
    """Both sides as {id: checksum}; the bucket's hash follows from them, as in PostgreSQL."""
    answers = {("*", ("pg_class",)): [{"t": "ir_attachment"}]}
    for side, files in (("ref", ref), ("work", work)):
        bucket = [{"b": 0, "n": len(files), "h": str(sorted(files.items()))}]
        rows = [{"id": i, "c": c} for i, c in files.items()]
        answers[(side, ("md5(string_agg",))] = bucket
        answers[(side, ("AS c FROM ir_attachment",))] = rows
    return Compare(FakeRunner(answers), tmp_path).attachments()


def test_the_same_files_pass(tmp_path):
    said = check(tmp_path, {1: "aa", 2: "bb"}, {1: "aa", 2: "bb"})
    assert said["ok"] is True and said["detail"].startswith("2 of the customer's attachments")


def test_a_file_with_another_checksum_fails_by_its_id(tmp_path):
    said = check(tmp_path, {1: "aa", 2: "bb"}, {1: "aa", 2: "changed"})
    assert said["ok"] is False
    assert "1 with another checksum: ids 2" in said["detail"] and "missing" not in said["detail"]


def test_a_file_that_is_gone_fails_by_its_id(tmp_path):
    said = check(tmp_path, {1: "aa", 2: "bb"}, {1: "aa"})
    assert said["ok"] is False and "1 missing: ids 2" in said["detail"]


def test_a_file_that_lost_its_checksum_is_a_changed_file(tmp_path):
    said = check(tmp_path, {7: "aa"}, {7: ""})
    assert said["ok"] is False and "1 with another checksum: ids 7" in said["detail"]
