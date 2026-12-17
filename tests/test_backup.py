import json

import pytest

from odoo_open_migrate.backup import COMMUNITY, ENTERPRISE, Refused, read


def test_reads_a_community_backup(make_zip):
    backup = read(make_zip())
    assert (backup.major, backup.minor, backup.saas) == (16, 0, False)
    assert backup.edition == COMMUNITY
    assert backup.series == "16.0"
    assert "account" in backup.modules
    assert backup.has_filestore


def test_enterprise_is_read_from_web_enterprise(make_zip):
    assert read(make_zip("enterprise_18.json")).edition == ENTERPRISE


def test_enterprise_is_read_from_the_version_suffix(make_zip, manifest):
    body = manifest("community_16_covered.json") | {"version": "16.0+e"}
    assert read(make_zip(raw=json.dumps(body))).edition == ENTERPRISE


def test_saas_series(make_zip):
    backup = read(make_zip("saas_19_2.json"))
    assert (backup.major, backup.minor, backup.saas) == (19, 2, True)
    assert backup.series == "saas~19.2"


def test_version_info_is_the_last_resort(make_zip, manifest):
    body = manifest("community_16_covered.json")
    del body["version"], body["major_version"]
    assert read(make_zip(raw=json.dumps(body))).major == 16


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"manifest": None}, "no_manifest"),
        ({"dump": False}, "no_dump"),
        ({"raw": "{not json"}, "manifest_unreadable"),
        ({"raw": "[]"}, "manifest_unreadable"),
        ({"raw": json.dumps({"version": "16.0", "modules": {}})}, "no_modules"),
        ({"raw": json.dumps({"modules": {"base": "1"}})}, "version_unknown"),
    ],
)
def test_refusals_have_their_own_reason(make_zip, kwargs, reason):
    with pytest.raises(Refused) as exc:
        read(make_zip(**kwargs))
    assert exc.value.reason == reason


def test_not_a_zip(tmp_path):
    path = tmp_path / "backup.zip"
    path.write_bytes(b"PGDMP custom dump, not a zip")
    with pytest.raises(Refused) as exc:
        read(path)
    assert exc.value.reason == "not_a_zip"


def test_no_filestore_is_read_not_refused(make_zip):
    assert read(make_zip(filestore=False)).has_filestore is False
