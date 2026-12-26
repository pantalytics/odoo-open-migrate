"""Which filters of a campaign Enterprise could read: values only. Any other let nobody in, measured
on its 18.0 and 19.0 (docs/enterprise.md), so it may not let anybody in here either."""

import ast
from pathlib import Path

import pytest

LOAD = Path(__file__).parent.parent / "odoo_open_migrate/community/loads/marketing.py"


def is_plain(text):
    """The function of the load script, which itself needs Odoo to run."""
    tree = ast.parse(LOAD.read_text())
    tree.body = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "is_plain"]
    space = {"ast": ast}
    exec(compile(tree, "marketing", "exec"), space)
    return space["is_plain"](text)


@pytest.mark.parametrize(
    ("text", "plain"),
    [
        ("[]", True),
        ('["|", ("a", "=", -1), ("b", "in", [1, 2])]', True),
        ('[("user_id.id", "=", 3), ("active", "=", False)]', True),
        ('[("name", "=", "user.id")]', True),
        ('[("user_id", "=", user.id)]', False),
        ('[("user_id", "=", uid)]', False),
        ('[("create_date", ">", context_today())]', False),
        ('[("id", "in", [user.id for user in []])]', False),
        ('[("id", "=", ', False),
    ],
)
def test_a_filter_is_plain_when_it_holds_values_only(text, plain):
    assert is_plain(text) is plain
