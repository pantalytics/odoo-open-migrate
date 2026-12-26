"""A campaign's filter in words the open app evaluates: `user.id` is `uid` there, nothing else is."""

import ast
from pathlib import Path

import pytest

LOAD = Path(__file__).parent.parent / "odoo_open_migrate/community/loads/marketing.py"


def plain(text):
    """The function of the load script, which itself needs Odoo to run."""
    tree = ast.parse(LOAD.read_text())
    tree.body = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "plain"]
    space = {"ast": ast}
    exec(compile(tree, "marketing", "exec"), space)
    return space["plain"](text)


@pytest.mark.parametrize(
    ("text", "expected", "named"),
    [
        ('[("user_id", "=", user.id)]', "[('user_id', '=', uid)]", True),
        ('[("user_id", "=", uid)]', '[("user_id", "=", uid)]', True),
        ('[("user_id.id", "=", 3)]', '[("user_id.id", "=", 3)]', False),
        ('[("name", "=", "user.id")]', '[("name", "=", "user.id")]', False),
        # what a record of the user says is not known here: it stays, and does not work
        (
            '[("a", "=", user.id), ("b", "=", user.name)]',
            "[('a', '=', uid), ('b', '=', user.name)]",
            True,
        ),
        ('[("a", "=", user.partner_id.id)]', '[("a", "=", user.partner_id.id)]', True),
        # a name the filter made itself is not the user
        (
            '[("id", "in", [user.id for user in []])]',
            '[("id", "in", [user.id for user in []])]',
            False,
        ),
        ('[("id", "=", ', '[("id", "=", ', False),
    ],
)
def test_only_the_number_of_the_user_is_rewritten(text, expected, named):
    assert plain(text) == (expected, named)
