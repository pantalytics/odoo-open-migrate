from pathlib import Path

import pytest

from odoo_open_migrate import deviations
from odoo_open_migrate.compare import Compare
from odoo_open_migrate.recipe import BadFix, Fix, Recipe
from odoo_open_migrate.stops import summary

DOC = Path(__file__).parents[1] / "docs" / "deviations.md"
HOP = "18.0 to 19.0"


def test_every_step_is_written_down_and_has_its_file():
    text = DOC.read_text()
    for d in deviations.ALL:
        assert f"### `{d.name}`" in text and d.hop in text and d.upstream in text
        assert d.sql().strip() or d.pre_sql().strip()
    assert text.count("\n### `") == len(deviations.ALL)
    files = {p.name.split(".")[0] for p in Path(deviations.__file__).parent.glob("*.sql")}
    assert files == {d.name for d in deviations.ALL}


def test_a_skip_names_a_step_of_its_hop():
    recipe = Recipe()
    fix = recipe.propose(Fix(HOP, "post", "skip", "tax_tags_19", "no VAT return in this Odoo"))
    assert recipe.skipped(HOP) == set()  # not before a person says yes
    recipe.approve(fix.id)
    assert recipe.skipped(HOP) == {"tax_tags_19"} and recipe.skipped("17.0 to 18.0") == set()
    for hop, body in ((HOP, "nope"), ("17.0 to 18.0", "tax_tags_19")):
        with pytest.raises(BadFix) as exc:
            Fix(hop, "post", "skip", body, "x").validate()
        assert exc.value.reason == "bad_skip"


def test_a_warning_of_our_own_step_fails_check_7_in_its_words(tmp_path):
    log = tmp_path / "18.0-19.0.log"
    log.write_text("WARNING:  tax_tags_19: check these taxes by hand: 1 taxes, ids 7\nCONTEXT: x\n")
    result = Compare.log([log])
    assert result["ok"] is False
    assert result["detail"].startswith("check these taxes by hand: 1 taxes, ids 7; 0 error lines")


def test_the_step_is_named_when_it_stops_the_hop():
    tail = (
        "ERROR:  tax_tags_19: the VAT return would change\nCONTEXT:  PL/pgSQL\n"
        "ERROR oom: the SQL stopped (exit 1), nothing of it was kept\n"
    )
    assert summary(tail) == "tax_tags_19: the VAT return would change"
