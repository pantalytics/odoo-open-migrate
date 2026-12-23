from pathlib import Path

from odoo_open_migrate.recipe import Recipe


def test_a_reader_never_sees_a_half_written_recipe(tmp_path, monkeypatch):
    path = tmp_path / "recipe.json"
    Recipe().save(path)
    write, seen = Path.write_text, []

    def slow(self, text, *args, **kwargs):
        write(self, "")  # what a reader finds while the text is on its way
        seen.append(Recipe.load(path).fixes)
        return write(self, text, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", slow)
    Recipe().save(path)
    assert seen == [[]] and Recipe.load(path).fixes == []
