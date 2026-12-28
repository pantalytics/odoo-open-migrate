"""Records straight into the tables of an open app, for a load script that cannot use `create`.

`create` would number a record again, plan activities, mail people or book something. This text
goes between kept.py and the load scripts that `plan.DIRECT` names, as `direct`.
"""

import re as _re
from json import dumps as _dumps
from json import loads as _loads


class Direct:
    def __init__(self, kept, app, words):
        """`app` stands in front of each note; `words` are the notes: `key|text with {}`, a line
        that starts with a space goes on with the one before."""
        self.kept, self.env, self.cr, self.app = kept, kept.env, kept.env.cr, app
        self.cr.execute("SELECT id FROM res_users")
        self.users = {i for (i,) in self.cr.fetchall()}
        self.count = {}
        lines = words.replace("\n ", " ").strip().splitlines()
        self.words = dict(line.split("|") for line in lines)
        self.odd = set()  # (table, id) of rows with a value we do not know: the export has it

    # -- what was there ------------------------------------------------------------------------

    def once(self, name):
        """Whether this part ran before: a second run leaves what a person changed since."""
        self.cr.execute(f"SELECT 1 FROM {self.kept.SCHEMA}.carried WHERE name = %s", (name,))
        if self.cr.fetchall():
            return False
        self.kept.carried(name, [1])
        return True

    def map(self, old_model):
        """{old id: new id} of what an earlier script made of a model of the backup."""
        self.cr.execute(
            f"SELECT old, new FROM {self.kept.SCHEMA}.moved WHERE model = %s", (old_model,)
        )
        return dict(self.cr.fetchall())

    def user(self, uid):
        return uid if uid in self.users else None

    def log(self, row):
        """Who made and changed it, and when."""
        return {
            "create_uid": self.user(row.get("create_uid")),
            "create_date": row.get("create_date"),
            "write_uid": self.user(row.get("write_uid")),
            "write_date": row.get("write_date"),
        }

    def in_order(self, rows):
        """By their place; one without a place comes last, as in Odoo."""
        return sorted(
            rows, key=lambda r: (r.get("sequence") is None, r.get("sequence") or 0, r["id"])
        )

    def word(self, table, row, name, words, other):
        """What a word is here. One we do not know gives `other` and is counted."""
        said = row.get(name)
        if said and said not in words:
            self.add("word")
            self.odd.add((table, row["id"]))
        return words.get(said, other)

    def words_of(self, value):
        """A text as a translated column holds it, with English in it: Odoo asks for that."""
        if isinstance(value, str):
            value = _loads(value) if value.startswith("{") else {"en_US": value}
        if not value:
            return None
        return _dumps({"en_US": self.kept.text(value)} | value, ensure_ascii=False)

    # -- into the tables -----------------------------------------------------------------------

    def insert(self, table, rows, over=()):
        """The ids that `rows`, dicts with the same keys, got. `over`: ids of records the app came
        with, which the first rows are written over."""
        if not rows:
            return []
        self.env.flush_all()
        over, names = list(over)[: len(rows)], list(rows[0])
        sets = ", ".join(f'"{n}" = %s' for n in names)
        for i, row in zip(over, rows, strict=False):
            self.cr.execute(f'UPDATE "{table}" SET {sets} WHERE id = %s', [*row.values(), i])
        rows, cols = rows[len(over) :], ", ".join(f'"{n}"' for n in ("id", *names))
        self.cr.execute(
            "SELECT nextval(pg_get_serial_sequence(%s, 'id')) FROM generate_series(1, %s)",
            (table, len(rows)),
        )
        ids = [i for (i,) in self.cr.fetchall()]
        one = "(" + ", ".join(["%s"] * (len(names) + 1)) + ")"
        for at in range(0, len(rows), 500):
            some = rows[at : at + 500]
            values = [v for i, row in zip(ids[at:], some, strict=False) for v in (i, *row.values())]
            marks = ", ".join([one] * len(some))
            self.cr.execute(f'INSERT INTO "{table}" ({cols}) VALUES {marks}', values)
        self.env.invalidate_all()
        return [*over, *ids]

    def link(self, model, field, pairs):
        """{(record, other)} of a many2many, in the table and columns it has here."""
        f, pairs = self.env[model]._fields[field], sorted(set(pairs))
        for at in range(0, len(pairs), 1000):
            some = pairs[at : at + 1000]
            self.cr.execute(
                f'INSERT INTO "{f.relation}" ("{f.column1}", "{f.column2}") VALUES '
                f"{', '.join(['(%s, %s)'] * len(some))} ON CONFLICT DO NOTHING",
                [i for pair in some for i in pair],
            )
        self.env.invalidate_all()

    def named(self, table, model, more=lambda row: {}, over=()):
        """A table with little more than a name, into `model`. {old id: new id}"""
        rows = self.in_order(self.kept.rows(table))
        vals = [
            {
                "name": self.words_of(row.get("name")) or self.words_of(f"{table} {row['id']}"),
                **more(row),
                **self.log(row),
            }
            for row in rows
        ]
        new = self.insert(self.env[model]._table, vals, over)
        ids = dict(zip((r["id"] for r in rows), new, strict=True))
        self.kept.moved(table.replace("_", "."), model, ids)
        self.kept.carried(table, ids)
        return ids

    def tags(self, table, model):
        """Tags, of which a name is there once: the second of two becomes the first."""
        rows, first, at = self.kept.rows(table), {}, {}
        for row in rows:
            name = self.words_of(row.get("name")) or self.words_of(f"Tag {row['id']}")
            if name in first:
                self.add("tag")
            else:
                first[name] = {"name": name, "color": row.get("color") or 0, **self.log(row)}
            at[row["id"]] = list(first).index(name)
        new = self.insert(self.env[model]._table, list(first.values()))
        ids = {old: new[i] for old, i in at.items()}
        self.kept.moved(table.replace("_", "."), model, ids)
        self.kept.carried(table, ids)
        return ids

    def mailboxes(self, table):
        """{old id: what its email address says here} of the rows of a table with an address."""
        aliases = {r["id"]: r for r in self.kept.rows("mail_alias") if r.get("alias_name")}
        domains = {a.get("alias_domain_id") for a in aliases.values()}
        domains = self.kept.alive("mail.alias.domain", domains)
        out = {}
        for row in self.kept.rows(table):
            alias = aliases.get(row.get("alias_id"))
            if alias:
                domain = alias.get("alias_domain_id")
                out[row["id"]] = {
                    "alias_name": alias["alias_name"],
                    "alias_contact": alias.get("alias_contact") or "everyone",
                } | ({"alias_domain_id": domain} if domain in domains else {})
        return out

    def addresses(self, table, model, ids):
        """The email addresses of `table` on the records of `model` it became; `address` counts
        the ones that are somebody else's now."""
        for old, values in self.mailboxes(table).items():
            if old in ids:
                record = self.env[model].browse(ids[old])
                try:
                    with self.cr.savepoint():
                        record.write(values)
                        self.env.flush_all()
                except Exception:  # the address is taken, or not one any more
                    self.env.invalidate_all()
                    self.add("address")

    # -- what the app came with ----------------------------------------------------------------

    def starters(self, module, model):
        """The records of `model` the app came with, in their order."""
        data = self.env["ir.model.data"].search([("module", "=", module), ("model", "=", model)])
        records = self.env[model].browse(data.mapped("res_id")).exists()
        return records.sorted(lambda r: (r.sequence, r.id))

    def retire(self, module, records, keep):
        """Delete records the app came with. Their xml ids point to `keep` from now on: an update
        of the app makes a record again that it cannot find."""
        self.cr.execute(
            "UPDATE ir_model_data SET res_id = %s "
            "WHERE module = %s AND model = %s AND res_id = ANY(%s)",
            (keep, module, records._name, records.ids),
        )
        self.env.registry.clear_cache()
        records.unlink()

    def count_on(self, code, table):
        """The next number of a sequence comes after the highest there is."""
        sequence = self.env["ir.sequence"].search([("code", "=", code)], limit=1)
        self.cr.execute(f'SELECT name FROM "{table}" WHERE name LIKE %s', [f"{sequence.prefix}%"])
        shape = _re.compile(_re.escape(sequence.prefix) + r"(\d+)")
        found = [shape.fullmatch(name) for (name,) in self.cr.fetchall()]
        last = max((int(m[1]) for m in found if m), default=0)
        if last >= sequence.number_next_actual:
            sequence.number_next_actual = last + 1

    def access(self, module, rights):
        """`rights`, {right of Enterprise: group of the app}: who had one gets the other, unless
        it brings a right they did not have. Those are counted, a person gives it."""
        had, left = {}, set()
        for row in self.kept.rows("res_groups_users_rel", order="uid"):
            had.setdefault(row["group_name"], set()).add(row["uid"])
        data = self.env["ir.model.data"].search(
            [("module", "=", module), ("model", "=", "res.groups")]
        )
        ours = self.env["res.groups"].browse(data.mapped("res_id"))
        for right, name in rights.items():
            group = self.env.ref(f"{module}.{name}")
            more = group.all_implied_ids - ours
            people = self.env["res.users"].browse(sorted(had.get(right, set()) & self.users))
            for user in people:
                if user.share or group in user.all_group_ids:
                    continue
                if more <= user.all_group_ids:
                    group.write({"user_ids": [(4, user.id)]})
                else:
                    left.add(user.id)
        self.add("user", len(left))

    # -- the report ----------------------------------------------------------------------------

    def add(self, key, n=1):
        self.count[key] = self.count.get(key, 0) + int(n)

    def carried(self, table, ids):
        self.kept.carried(table, [i for i in ids if (table, i) not in self.odd])

    def say(self):
        for key, text in self.words.items():
            if self.count.get(key):
                self.kept.note(f"{self.app}: {text.format(self.count[key])}")
