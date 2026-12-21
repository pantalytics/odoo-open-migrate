import json
import zipfile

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
        ({"raw": json.dumps({"version": "16.0", "modules": {"../x": "1"}})}, "bad_module_name"),
        ({"raw": json.dumps({"version": "16.0", "modules": {"Sale": "1"}})}, "bad_module_name"),
        ({"raw": json.dumps({"version": "16.0", "modules": {"a/b": "1"}})}, "bad_module_name"),
        (
            {
                "raw": json.dumps(
                    {"version": "16.0", "modules": {f"m{i}": "1" for i in range(5001)}}
                )
            },
            "too_many_modules",
        ),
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


def _zip_with_manifest(path, **info):
    """A backup zip whose manifest.json entry carries the given ZipInfo fields."""
    with zipfile.ZipFile(path, "w") as zf:
        entry = zipfile.ZipInfo("manifest.json")
        zf.writestr(entry, json.dumps({"version": "16.0", "modules": {"base": "1"}}))
        zf.writestr("dump.sql", "-- demo\n")
    raw = bytearray(path.read_bytes())
    if "flag_bits" in info:  # the general purpose flag, in the local and central header
        for sig, at in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
            i = raw.index(sig)
            raw[i + at] |= info["flag_bits"]
    if "compress_type" in info:
        for sig, at in ((b"PK\x03\x04", 8), (b"PK\x01\x02", 10)):
            i = raw.index(sig)
            raw[i + at : i + at + 2] = info["compress_type"].to_bytes(2, "little")
    if info.get("bad_crc"):
        i = raw.index(b'"version"')
        raw[i + 1] ^= 0x20
    path.write_bytes(bytes(raw))
    return path


@pytest.mark.parametrize(
    "info",
    [{"flag_bits": 0x1}, {"compress_type": 99}, {"bad_crc": True}],
    ids=["encrypted", "unknown_compression", "bad_crc"],
)
def test_a_damaged_or_encrypted_manifest_is_refused_with_a_reason(tmp_path, info):
    path = _zip_with_manifest(tmp_path / "backup.zip", **info)
    with pytest.raises(Refused) as exc:
        read(path)
    assert exc.value.reason == "manifest_unreadable"


def test_a_zip_with_a_broken_directory_is_not_a_zip(tmp_path):
    path = _zip_with_manifest(tmp_path / "backup.zip")
    raw = bytearray(path.read_bytes())
    i = raw.index(b"PK\x01\x02")
    raw[i : i + 4] = b"XX\x01\x02"  # the central directory no longer says what is in it
    path.write_bytes(bytes(raw))
    with pytest.raises(Refused) as exc:
        read(path)
    assert exc.value.reason == "not_a_zip"


def test_a_refusal_names_the_file_as_the_person_calls_it(tmp_path):
    path = tmp_path / "backup.zip"
    path.write_bytes(b"not a zip")
    with pytest.raises(Refused) as exc:
        read(path, "october.zip")
    assert exc.value.detail == "The file october.zip is not a zip"
    with pytest.raises(Refused) as exc:
        read(path)
    assert exc.value.detail == "The file is not a zip"


@pytest.mark.parametrize(
    ("change", "detail"),
    [
        (
            {"manifest": None},
            "The file notes.zip has no manifest.json at its top,"
            " and its dump.sql has no module table",
        ),
        ({"dump": False}, "The file notes.zip has no dump.sql at its top"),
    ],
)
def test_the_file_is_named_lower_case_as_sent(make_zip, change, detail):
    with pytest.raises(Refused) as exc:
        read(make_zip(**change), "notes.zip")
    assert exc.value.detail == detail


def _zip(path, entries, method=zipfile.ZIP_DEFLATED):
    with zipfile.ZipFile(path, "w", method) as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return path


def test_a_zip_bomb_is_refused_before_anything_is_unpacked(tmp_path):
    # 64 MiB of zeros packs to about 64 KiB: a ratio of about 1000 to 1
    bomb = _zip(tmp_path / "b.zip", [("manifest.json", "{}"), ("dump.sql", b"\0" * (64 << 20))])
    with pytest.raises(Refused) as err:
        read(bomb, "b.zip")
    assert err.value.reason == "zip_too_large_unpacked"


def test_a_zip_declaring_far_more_than_it_is_is_refused(tmp_path, monkeypatch):
    import odoo_open_migrate.backup as backup_mod

    monkeypatch.setattr(backup_mod, "MAX_TOTAL_RATIO", 2)
    path = _zip(tmp_path / "t.zip", [("dump.sql", b"abc" * 1000)])
    with pytest.raises(Refused) as err:
        read(path)
    assert err.value.reason == "zip_too_large_unpacked"


def test_a_manifest_over_a_mib_is_refused_before_it_is_parsed(tmp_path, monkeypatch):
    import odoo_open_migrate.backup as backup_mod

    big = '{"modules": {' + ", ".join(f'"m{i}": "1.0"' for i in range(100000)) + "}}"
    path = _zip(tmp_path / "m.zip", [("manifest.json", big), ("dump.sql", "-- x\n")])
    monkeypatch.setattr(backup_mod, "MAX_ENTRY_RATIO", 10**6)
    monkeypatch.setattr(backup_mod, "MAX_TOTAL_RATIO", 10**6)
    monkeypatch.setattr(json, "loads", lambda *a, **k: pytest.fail("parsed"))
    with pytest.raises(Refused) as err:
        read(path)
    assert err.value.reason == "manifest_unreadable" and "over 1048576 bytes" in err.value.detail
