import json

from odoo_open_migrate.__main__ import main
from odoo_open_migrate.backup import read
from odoo_open_migrate.check import as_dict, check, trace
from odoo_open_migrate.coverage import load_hop
from odoo_open_migrate.stops import NO_FILESTORE


def run(make_zip, name, **kwargs):
    return check(read(make_zip(name, **kwargs)))


def test_community_all_covered_is_openupgrade(make_zip):
    result = run(make_zip, "community_16_covered.json")
    assert result.path == "openupgrade"
    assert result.ready
    assert [len(m.steps) for m in result.modules] == [3] * len(result.modules)
    assert [t["hop"] for t in result.tables] == ["16.0 to 17.0", "17.0 to 18.0", "18.0 to 19.0"]


def test_uncovered_modules_are_named_with_their_hop(make_zip):
    result = as_dict(run(make_zip, "community_16_l10n_nl.json"))
    assert result["path"] == "not_yet"
    assert not result["ready"]
    gaps = {g["module"]: g for g in result["not_covered"]}
    assert set(gaps) == {"l10n_nl", "my_custom_module"}
    assert gaps["l10n_nl"] == {
        "module": "l10n_nl",
        "hop": "16.0 to 17.0",
        "status": "not analysed",
        "note": "",
    }
    assert gaps["my_custom_module"]["status"] == "unknown"


def test_a_merged_module_is_followed_under_its_new_name(make_zip, manifest):
    body = manifest("community_16_covered.json")
    body["modules"]["account_sequence"] = "16.0.1.0"
    result = check(read(make_zip(raw=json.dumps(body))))
    verdict = next(m for m in result.modules if m.module == "account_sequence")
    assert [s.module for s in verdict.steps] == ["account_sequence", "account", "account"]
    assert verdict.covered


def test_odoos_own_module_without_a_row_is_not_unknown():
    hops = [load_hop(17), load_hop(18)]
    steps = [(s.module, s.status) for s in trace("payment_ogone", hops).steps]
    assert steps == [("payment_ogone", "not analysed"), ("payment_worldline", "not analysed")]
    assert trace("my_own", hops).first_gap.status == "unknown"


def test_a_module_odoo_dropped_is_a_gap_whatever_its_row_says():
    """OpenUpgrade has `Nothing to do` for membership: 19.0 has no code for it."""
    gap = trace("membership", [load_hop(18)]).first_gap
    assert gap.status == "dropped" and "19.0 does not have it" in gap.note
    gap = trace("spreadsheet_dashboard_purchase", [load_hop(17)]).first_gap
    assert "spreadsheet_dashboard_purchase_oca is not Odoo's" in gap.note


def test_enterprise_goes_to_community_without_its_own_modules(make_zip):
    path = make_zip("enterprise_18.json")
    result = check(read(path), enterprise=["helpdesk", "web_enterprise"])
    assert result.path == "enterprise_to_community"
    assert result.ready
    assert [m.module for m in result.modules] == ["account", "base"]


def test_enterprise_on_the_target_already_still_has_work(make_zip, manifest):
    body = manifest("enterprise_18.json") | {"version": "19.0+e", "major_version": "19.0"}
    result = check(read(make_zip(raw=json.dumps(body))), enterprise=["helpdesk", "web_enterprise"])
    assert result.path == "enterprise_to_community" and result.ready


def test_saas_above_the_target_is_too_new(make_zip):
    assert run(make_zip, "saas_19_2.json").path == "too_new"


def test_same_version(make_zip, manifest, capsys):
    body = manifest("community_16_covered.json") | {"version": "19.0", "major_version": "19.0"}
    path = make_zip(raw=json.dumps(body))
    result = check(read(path))
    assert result.path == "same_version" and result.ready
    assert main(["check", str(path)]) == 0
    out = capsys.readouterr().out
    assert "Community 19.0 already" in out and "Ready." in out and "Nothing" not in out


def test_too_old(make_zip, manifest):
    body = manifest("community_16_covered.json") | {"version": "15.0", "major_version": "15.0"}
    assert check(read(make_zip(raw=json.dumps(body)))).path == "too_old"


def test_saas_between_majors(make_zip, manifest):
    body = manifest("community_16_covered.json") | {
        "version": "saas~17.2",
        "major_version": "saas~17.2",
    }
    assert check(read(make_zip(raw=json.dumps(body)))).path == "saas_series"


def test_no_filestore_stops_a_ready_path(make_zip):
    result = run(make_zip, "community_16_covered.json", filestore=False)
    assert result.path == "openupgrade"
    assert result.stops == [NO_FILESTORE]
    assert not result.ready


def test_cli_exit_codes_and_json(make_zip, capsys):
    assert main(["check", str(make_zip()), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["path"] == "openupgrade"
    assert main(["check", str(make_zip("community_16_l10n_nl.json"))]) == 1
    out = capsys.readouterr().out
    assert "l10n_nl: not analysed on 16.0 to 17.0" in out
    assert main(["check", str(make_zip(dump=False)), "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["refused"] == "no_dump"


def test_the_versions_come_from_the_hop_plan():
    from odoo_open_migrate import check as check_mod
    from odoo_open_migrate import hops

    assert (check_mod.TARGET, check_mod.OLDEST) == (hops.NEWEST, hops.OLDEST)


def test_no_filestore_has_one_sentence_for_the_check_and_the_upload(make_zip):
    from odoo_open_migrate.stops import refusal

    backup = read(make_zip("community_16_covered.json", filestore=False))
    assert check(backup).stops == [refusal(backup)]
