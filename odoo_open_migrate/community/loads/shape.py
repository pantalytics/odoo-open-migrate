"""Goes in front of a load script for an app whose columns nobody on our side has read.

Odoo's public documentation says what is on the screen, not what a column is called. The backup
does: its `ir_model_fields` has every field with its type, the model it points to and its label
(oom_enterprise.fields). So a table is found by the module it came from and the models it points
to, and a column by its type, its model and a label from the documentation. Only when exactly one
fits. What is not found is named in the report and stays in the export: never a guess.
"""


class Shape:
    def __init__(self, table, what):
        self.table, self.what = table, what
        self.model = table.replace("_", ".")
        self.columns = kept.columns(table)
        kept.cr.execute(
            f"SELECT name, ttype, relation, label FROM {kept.SCHEMA}.fields WHERE model = %s",
            (self.model,),
        )
        self.fields = [f for f in kept.cr.fetchall()]
        self.known = set()

    @classmethod
    def find(cls, module, *relations, what, own=()):
        """The one kept table of the Enterprise modules that start with `module` with a many2one to
        each of `relations`, and, in `own`, labels of which it has at least one each."""
        kept.cr.execute(
            f"SELECT name FROM {kept.SCHEMA}.tables WHERE kind = 'table' AND module LIKE %s "
            "ORDER BY name",
            (module.replace("_", r"\_") + "%",),
        )
        found = []
        for (name,) in kept.cr.fetchall():
            shape = cls(name, what)
            to = {relation for n, _t, relation, _l in shape.fields if n in shape.columns}
            if set(relations) <= to and all(shape.column(None, *labels) for labels in own):
                found.append(shape)
        for shape in found:
            shape.known.clear()
        return found[0] if len(found) == 1 else None

    def column(self, ttype, *labels, relation=None):
        """The one stored field of a type (or tuple of types) with one of these labels; without a
        label the one that points to `relation`. None when none or more than one fits."""
        types = (ttype,) if isinstance(ttype, str) else ttype
        wanted = {label.casefold() for label in labels}
        names = [
            name
            for name, kind, to, label in self.fields
            if name in self.columns
            and (types is None or kind in types)
            and (relation is None or to == relation)
            and (not wanted or (label or "").strip().casefold() in wanted)
        ]
        if len(names) != 1:
            return None
        self.known.add(names[0])
        return names[0]

    def ask(self, **columns):
        """{ours: (type, labels, relation)} as {ours: the column or None}, the ones that were not
        found named in the report."""
        out = {}
        for ours, (ttype, labels, relation) in columns.items():
            out[ours] = self.column(ttype, *labels, relation=relation)
            if out[ours] is None:
                kept.note(f"{self.what}: no field in the backup could be recognised as "
                          f"{(labels or [ours])[0]}. It is in the export only.")  # fmt: skip
        return out

    def rest(self):
        """Name the filled in columns that nothing asked for."""
        base = {"id", "create_uid", "write_uid", "create_date", "write_date", "active"}
        kept.unplaced(self.table, self.known | base, self.what)


def one_of(value, words):
    """The value of a selection as ours: `words` is {ours: the words the documentation has}. A
    number in front that only keeps them in order (`3_done`) does not count."""
    said = str(value or "").replace("_", " ").replace("-", " ").strip().casefold()
    bare = said.lstrip("0123456789 ")
    return next((ours for ours, some in words.items() if said in some or bare in some), None)
