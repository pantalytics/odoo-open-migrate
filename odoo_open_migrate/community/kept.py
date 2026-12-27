"""What an Enterprise backup had that Community has no place for: read, carried, counted.

This file is not imported by the worker: its text goes in front of every load script
(`loads/<name>.py`) and both run in `odoo shell` on the target version, with the
replacement apps installed. `env` is there, and `kept`, one instance of `Kept`.

Before Enterprise's modules are taken off (strip.py), every table only they had is copied
to the schema `oom_enterprise`, and so is every column they added to a table of Community's
(with the row's `id`). The copies have other names, so nothing in Odoo or OpenUpgrade
mistakes them for its own; `kept` finds them by the name they had. Ids are the old ones.
Community's own rows (partners, projects, sales orders, users) kept theirs, so a many2one
to one of them is still right, unless the row is gone: `alive` says which are.
"""

import json as _json


class _Row(dict):
    """A kept row that remembers which fields were read, so the rest can be named."""

    read = set()  # noqa: RUF012

    def get(self, key, default=None):
        self.read.add(key)
        return super().get(key, default)


class Kept:
    SCHEMA = "oom_enterprise"
    Row = _Row

    def __init__(self, env):
        self.env, self.cr = env, env.cr
        self.counts, self.notes = {}, []
        self.cr.execute(f"SELECT name, kept, kind FROM {self.SCHEMA}.tables")
        self._tables = {name: (kept, kind) for name, kept, kind in self.cr.fetchall()}
        self.cr.execute(
            f"CREATE TABLE IF NOT EXISTS {self.SCHEMA}.moved (model text, old int, "
            "new_model text, new int, PRIMARY KEY (model, old))"
        )
        self.cr.execute(
            f"CREATE TABLE IF NOT EXISTS {self.SCHEMA}.made "
            "(model text, id int, why text, PRIMARY KEY (model, id))"
        )
        self.cr.execute(
            f"CREATE TABLE IF NOT EXISTS {self.SCHEMA}.replaced "
            "(model text, id int, why text, PRIMARY KEY (model, id))"
        )

    def has(self, table):
        """Whether the backup had this Enterprise table, or Enterprise columns on this one."""
        return table in self._tables

    def _from(self, table):
        kept = self._tables[table][0]
        assert kept.replace("_", "").isalnum(), kept
        return f'{self.SCHEMA}."{kept}"'

    def columns(self, table):
        if not self.has(table):
            return set()
        self.cr.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name = %s",
            (self.SCHEMA, self._tables[table][0]),
        )
        return {name for (name,) in self.cr.fetchall()}

    def rows(self, table, order="id"):
        """Every kept row as a dict, [] when the backup had none. A column the backup
        did not have is not in the dict: read an optional one with `.get`."""
        if not self.has(table):
            return []
        by = ", ".join(f'"{c.strip()}"' for c in order.split(",")) if order else "1"
        self.cr.execute(f"SELECT * FROM {self._from(table)} ORDER BY {by}")
        names = [c.name for c in self.cr.description]
        return [dict(zip(names, row, strict=True)) for row in self.cr.fetchall()]

    def select(self, table, where="TRUE", order="id"):
        """Kept rows of a table as large as Community's journal items: only the ones needed."""
        if not self.has(table):
            return []
        self.cr.execute(f"SELECT * FROM {self._from(table)} WHERE {where} ORDER BY {order}")
        names = [c.name for c in self.cr.description]
        return [dict(zip(names, row, strict=True)) for row in self.cr.fetchall()]

    def todo(self, table, rows=None):
        """The rows an earlier run did not carry."""
        self.cr.execute(f"SELECT id FROM {self.SCHEMA}.carried WHERE name = %s", (table,))
        done = {i for (i,) in self.cr.fetchall()}
        return [r for r in (self.rows(table) if rows is None else rows) if r["id"] not in done]

    def properties(self, model, names):
        """{record id: {field: {company id as text: value}}}, the way a column holds a value
        per company since 18.0. Up to 17.0 each was a row of `ir_property` (strip.sql)."""
        out, columns = {}, {"many2one": "value_reference", "float": "value_float"}
        columns |= dict.fromkeys(("date", "datetime"), "value_datetime")
        columns |= dict.fromkeys(("integer", "boolean"), "value_integer")
        for row in self.rows("ir_property"):
            of, _comma, record = (row["res_id"] or "").partition(",")
            if of != model or row["field_name"] not in names or not row["company_id"]:
                continue
            value = row[columns.get(row["type"], "value_text")]
            if row["type"] == "many2one" and value:
                value = int(value.partition(",")[2])
            elif row["type"] == "date" and value:
                value = value.date()
            values = out.setdefault(int(record), {}).setdefault(row["field_name"], {})
            values[str(row["company_id"])] = value
            self.carried("ir_property", [row["id"]])
        return out

    def pairs(self, table, left, right):
        """A many2many table as {left id: [right ids]}."""
        out = {}
        for row in self.rows(table, order=f"{left}, {right}"):
            out.setdefault(row[left], []).append(row[right])
        return out

    def linked(self, model, name):
        """The many2many field `name` of `model` as {record id: [ids]}, by the table and columns
        that the backup says it is in."""
        self.cr.execute(
            f"SELECT link, link_from, link_to FROM {self.SCHEMA}.fields "
            "WHERE model = %s AND name = %s AND ttype = 'many2many'",
            (model, name),
        )
        found = self.cr.fetchone()
        if not found or not {found[1], found[2]} <= self.columns(found[0]):
            return {}
        return self.pairs(*found)

    def many(self, model, relation):
        """`linked` for the one many2many of `model` to `relation`, whatever its name was."""
        self.cr.execute(
            f"SELECT name FROM {self.SCHEMA}.fields "
            "WHERE model = %s AND relation = %s AND ttype = 'many2many'",
            (model, relation),
        )
        names = [n for (n,) in self.cr.fetchall()]
        return self.linked(model, names[0]) if len(names) == 1 else {}

    def pointing(self, table, relation, name):
        """The column of a kept `table` that pointed to a `relation`, by what the backup says of
        its own fields: `name` when there is one, or the only one there is, else None."""
        self.cr.execute(
            f"SELECT name FROM {self.SCHEMA}.fields "
            "WHERE model = %s AND relation = %s AND ttype = 'many2one'",
            (table.replace("_", "."), relation),
        )
        found = {n for (n,) in self.cr.fetchall()} & self.columns(table)
        return name if name in found else found.pop() if len(found) == 1 else None

    def alive(self, model, ids):
        """The ids of `model` that exist now, as a set."""
        ids = {i for i in ids if i}
        return set(self.env[model].sudo().browse(ids).exists().ids) if ids else set()

    def activity_types(self, ids):
        """Those of `ids` that are not Enterprise's: an old one is there for what was done with
        it (strip_records.py), and what is still to do gets the open app's own."""
        self.cr.execute(f"SELECT id FROM {self.SCHEMA}.activity_types")
        theirs = {i for (i,) in self.cr.fetchall()}
        return self.alive("mail.activity.type", ids) - theirs

    def called(self, relation, ids):
        """What records are called, here or in the backup: a list as long as `ids`."""
        ids, table, out = [i for i in ids if i], (relation or "").replace(".", "_"), {}
        if self._tables.get(table, ("", ""))[1] == "table":
            names = [c for c in ("name", "x_name") if c in self.columns(table)]
            rows = self.select(table, f"id = ANY(ARRAY{ids}::int[])") if names else []
            out = {r["id"]: self.text(r[names[0]]) for r in rows}
        elif relation in self.env:
            alive = sorted(self.alive(relation, ids))
            out = {r.id: r.display_name for r in self.env[relation].sudo().browse(alive)}
        return [out.get(i) or f"{relation} {i}" for i in ids]

    def moved(self, old_model, new_model, ids):
        """`ids`, {old id: new id}: what records of the backup are now. For `now`, and quality
        check 1 takes a record it misses for this one (compare_records.py)."""
        self.cr.execute(
            f"INSERT INTO {self.SCHEMA}.moved SELECT %s, o, %s, n "
            "FROM unnest(%s::int[], %s::int[]) AS t(o, n) "
            "ON CONFLICT (model, old) DO UPDATE SET new_model = excluded.new_model, "
            "new = excluded.new",
            (old_model, new_model, list(ids), list(ids.values())),
        )
        return ids

    def made(self, model, ids, why):
        """Records a script adds to a model of Community's by itself, and in a few words what
        for: quality check 1 counts these as expected."""
        self.cr.execute(
            f"INSERT INTO {self.SCHEMA}.made SELECT %s, unnest(%s::int[]), %s "
            "ON CONFLICT DO NOTHING",
            (model, list(ids), why),
        )

    def replaced(self, model, ids, why):
        """Drafts of the backup that are gone because the open app planned the same again, more
        or fewer of them: for quality check 1, which looks up that each was a draft."""
        self.cr.execute(
            f"INSERT INTO {self.SCHEMA}.replaced SELECT %s, unnest(%s::int[]), %s "
            "ON CONFLICT DO NOTHING",
            (model, list(ids), why),
        )

    def expected(self, most=5000, most_named=100_000):
        """For quality check 1, by id: {"moved": {model: [[old, new model, new]]}, "made":
        {model: [[why, ids]]}, "replaced": the same}. Moved: records of a model Community has too
        that are something else now, like a draft entry that is an asset's line. A model with more
        than `most` (`most_named` for the other two) is left out, and the check then only says that
        it differs."""
        self.cr.execute(
            "SELECT model, json_agg(json_build_array(old, new_model, new) ORDER BY old) "
            f"FROM {self.SCHEMA}.moved GROUP BY model "
            "HAVING bool_or(new_model <> model) AND count(*) <= %s",
            (most,),
        )
        moved = {model: rows for model, rows in self.cr.fetchall() if model in self.env}
        out = {"moved": moved}
        for name in ("made", "replaced"):
            self.cr.execute(
                f"SELECT model, why, array_agg(id ORDER BY id) FROM {self.SCHEMA}.{name} "
                "GROUP BY model, why HAVING count(*) <= %s ORDER BY model, why",
                (most_named,),
            )
            out[name] = {}
            for model, why, ids in self.cr.fetchall():
                out[name].setdefault(model, []).append([why, ids])
        return out

    def became(self):
        """For quality check 13, which compares each record with what it is now: {model: [[old,
        new model, new, n]]}, `n` records from the ids `old` and `new` on."""
        self.cr.execute(
            "SELECT model, min(old), new_model, min(new), count(*) FROM (SELECT *, old - "
            "row_number() OVER (PARTITION BY model, new_model, new - old ORDER BY old) AS run "
            f"FROM {self.SCHEMA}.moved) t GROUP BY model, new_model, new - old, run ORDER BY 1, 2"
        )
        out = {}
        for model, *run in self.cr.fetchall():
            out.setdefault(model, []).append(run)
        return out

    def now(self, refs):
        """{(model, id) of the backup: (model, id) here} for the records that are here.

        An open app may have a model of the same name (`account.asset`, `helpdesk.ticket`) and
        give its records ids of its own, so a record of an Enterprise model is only where the
        script that loaded it says: that one has to run first (plan.py).
        """
        wanted, out = {}, {}
        for model, old in {(m, i) for m, i in refs if m and i}:
            wanted.setdefault(model, []).append(old)
        for model, ids in wanted.items():
            if self._tables.get(model.replace(".", "_"), ("", ""))[1] == "table":
                self.cr.execute(
                    f"SELECT old, new_model, new FROM {self.SCHEMA}.moved "
                    "WHERE model = %s AND old = ANY(%s)",
                    (model, ids),
                )
                out.update({(model, old): (there, new) for old, there, new in self.cr.fetchall()})
            elif model in self.env:
                out.update({(model, i): (model, i) for i in self.alive(model, ids)})
        return out

    def text(self, value, lang="en_US"):
        """A translated column (jsonb since 16.0) as one string."""
        if isinstance(value, str) and value.startswith("{"):
            value = _json.loads(value)
        if isinstance(value, dict):
            return value.get(lang) or next(iter(value.values()), "")
        return value or ""

    def translate(self, record, field, value):
        """Write every language of a translated column that is active here."""
        if isinstance(value, str) and value.startswith("{"):
            value = _json.loads(value)
        if isinstance(value, dict):
            for lang, _name in self.env["res.lang"].get_installed():
                if value.get(lang):
                    record.with_context(lang=lang)[field] = value[lang]

    def stamp(self, records, rows):
        """Give created records the dates and authors they had. `rows` in the same order."""
        self.env.flush_all()
        users = self.alive(
            "res.users", {r.get(c) for r in rows for c in ("create_uid", "write_uid")}
        )
        for record, row in zip(records, rows, strict=True):
            self.cr.execute(
                f'UPDATE "{record._table}" SET create_date = coalesce(%s, create_date), '
                "write_date = coalesce(%s, write_date), create_uid = coalesce(%s, create_uid), "
                "write_uid = coalesce(%s, write_uid) WHERE id = %s",
                (
                    row.get("create_date"),
                    row.get("write_date"),
                    row.get("create_uid") if row.get("create_uid") in users else None,
                    row.get("write_uid") if row.get("write_uid") in users else None,
                    record.id,
                ),
            )
        records.invalidate_recordset()

    def chatter(self, old_model, new_model, ids):
        """Messages, followers, activities and files of the old records go to the new ones.

        `ids` is {old id: new id}. strip.py parked them under `oom:<old model>`. Anything
        `create` made itself (a "created" note, the followers it subscribed) stays beside them.
        The file of a field the new model has not got stays parked: there nobody would see it
        again, and settle.py exports what is parked.
        """
        self.env.flush_all()
        self.moved(old_model, new_model, ids)
        fields = self.env[new_model]._fields.items()
        binary = [name for name, field in fields if field.type in ("binary", "image")]
        parked = f"oom:{old_model}"
        model_id = self.env["ir.model"]._get_id(new_model)
        there = "FROM unnest(%s::int[], %s::int[]) AS t(old, new)"
        both = [list(ids), list(ids.values())]
        self.cr.execute(
            f"UPDATE mail_message m SET model = %s, res_id = t.new {there} "
            "WHERE m.model = %s AND m.res_id = t.old",
            [new_model, *both, parked],
        )
        moved = self.cr.rowcount
        self.cr.execute(
            f"DELETE FROM mail_followers f USING {there[5:]}, mail_followers g "
            "WHERE f.res_model = %s AND f.res_id = t.old AND g.res_model = %s "
            "AND g.res_id = t.new AND g.partner_id = f.partner_id",
            [*both, parked, new_model],
        )
        self.cr.execute(
            f"UPDATE mail_followers f SET res_model = %s, res_id = t.new {there} "
            "WHERE f.res_model = %s AND f.res_id = t.old",
            [new_model, *both, parked],
        )
        self.cr.execute(
            f"UPDATE ir_attachment a SET res_model = %s, res_id = t.new {there} "
            "WHERE a.res_model = %s AND a.res_id = t.old "
            "AND (a.res_field IS NULL OR a.res_field = ANY(%s))",
            [new_model, *both, parked, binary],
        )
        if "rating.rating" in self.env:
            self.cr.execute(
                "UPDATE rating_rating r SET res_model = %s, res_model_id = %s, res_id = t.new "
                f"{there} WHERE r.res_model = %s AND r.res_id = t.old",
                [new_model, model_id, *both, parked],
            )
        self._activities(old_model, new_model, model_id, ids)
        self.env.invalidate_all()
        return moved

    def _activities(self, old_model, new_model, model_id, ids):
        """Activities were set aside whole: deleting a model deletes its activities."""
        rows = [r for r in self.rows("mail_activity") if r["res_model"] == old_model]
        self.cr.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = 'mail_activity'"
        )
        now = {name for (name,) in self.cr.fetchall()}
        types = self.activity_types({r["activity_type_id"] for r in rows})
        users = self.alive("res.users", {r["user_id"] for r in rows})
        for row in rows:
            if row["res_id"] not in ids:
                continue
            new = {k: v for k, v in row.items() if k in now}
            new |= {"res_model": new_model, "res_model_id": model_id, "res_id": ids[row["res_id"]]}
            if row["activity_type_id"] not in types:
                new["activity_type_id"] = None
            if row["user_id"] and row["user_id"] not in users:
                new["user_id"] = self.env.uid
            for gone in (
                "calendar_event_id",
                "request_partner_id",
                "recommended_activity_type_id",
                "previous_activity_type_id",
            ):
                new.pop(gone, None)
            cols = ", ".join(f'"{c}"' for c in new)
            self.cr.execute(
                f"INSERT INTO mail_activity ({cols}) VALUES ({', '.join(['%s'] * len(new))}) "
                "ON CONFLICT (id) DO NOTHING",
                list(new.values()),
            )
        self.carried("mail_activity", [r["id"] for r in rows if r["res_id"] in ids])

    def carried(self, table, ids):
        """These rows have a place now: the export of what did not come along skips them."""
        ids = [i for i in ids if i]
        if ids:
            self.cr.execute(
                f"INSERT INTO {self.SCHEMA}.carried (name, id) "
                "SELECT %s, unnest(%s::int[]) ON CONFLICT DO NOTHING",
                (table, ids),
            )
        self.counts[table] = self.counts.get(table, 0) + len(ids)

    def needs(self, app, wanted):
        """Stop before anything is written when the open app is not the one this script was
        written for. `wanted`: {model: the methods and fields it uses}."""
        gone = [
            f"{model}.{name}"
            for model, names in wanted.items()
            for name in names.split()
            if model not in self.env or not hasattr(self.env[model], name)
        ]
        if gone:
            raise RuntimeError(
                f"open_app_does_not_fit: {app} at the pinned commit has no {', '.join(gone)}. "
                "Pin a commit that has it (community/repos.json)."
            )

    def portal_rule(self, parent, field, *models):
        """The records of `models` have the portal rules of the `parent` they belong to by
        `field`."""
        portal, Rule = self.env.ref("base.group_portal"), self.env["ir.rule"].sudo()
        of_parent = Rule.search([("model_id.model", "=", parent), ("groups", "in", portal.ids)])
        for model in models:
            where = [("model_id.model", "=", model), ("groups", "in", portal.ids)]
            if not Rule.search_count(where):
                for rule in of_parent:
                    rule = Rule.create({
                        "name": f"{model}: portal", "groups": [(6, 0, portal.ids)],
                        "model_id": self.env["ir.model"]._get_id(model),
                        "domain_force": f"[({field!r}, 'any', {rule.domain_force.strip()})]",
                    })  # fmt: skip
                    self.made("ir.rule", rule.ids, "access of portal users in an open app")

    def stop_timers(self):
        """OCA's hr_timesheet_time_control takes a line without hours but with a start for a timer
        that runs, and its installation gives every line a start: nobody could start work with
        two of them. The backup had no timer running, so such a line has no start here."""
        name = "account.analytic.line"
        if name in self.env and "date_time" in self.env[name]._fields:
            self.cr.execute(
                "UPDATE account_analytic_line SET date_time = NULL "
                "WHERE coalesce(unit_amount, 0) = 0"
            )

    def adopt_files(self):
        """Attachments of records that go, which a loaded file in Documents points to: they
        become the file's own content, or they would be deleted with the rest. Only after
        every load script: until then one of those may give the attachment its record."""
        if "dms.file" not in self.env:
            return
        self.env.flush_all()
        self.cr.execute(
            "SELECT f.id, a.id, a.res_model FROM dms_file f JOIN ir_attachment a "
            "ON a.id = f.attachment_id WHERE a.res_model LIKE 'oom:%' ORDER BY f.id"
        )
        for file, attachment, model in self.cr.fetchall():
            self.env["dms.file"].browse(file)._pan_adopt_attachment(
                attachment, from_models=(model,)
            )

    def note(self, text):
        """One plain sentence for the report: what did not come along, and why. Never a
        customer's value: names of fields and counts only."""
        if text not in self.notes:
            self.notes.append(text)

    def own(self):
        """The names of the fields the customer made that went with Enterprise's models:
        own_fields.py gives them a place, or the report names them."""
        self.cr.execute(f"SELECT name FROM {self.SCHEMA}.fields WHERE state <> 'base'")
        return {name for (name,) in self.cr.fetchall()}

    def leftover(self, rows, computed, label):
        """Name the fields of `Row`s that had a value, were not read and are not `computed`."""
        base = "id create_uid write_uid create_date write_date"
        known, left = _Row.read | self.own() | {*base.split(), *computed.split()}, {}
        for name in [k for row in rows for k in row if row[k] and k not in known]:
            left[name] = left.get(name, 0) + 1
        for name, n in sorted(left.items()):
            self.note(f"{label}: the field {name} has no place here ({n} filled in).")
        _Row.read.clear()

    def unplaced(self, table, known, what):
        """Name every other column of a kept table that is filled in: `known` are the ones a load
        script gives a place, or that need none."""
        for name in sorted(self.columns(table) - set(known) - self.own()):
            self.cr.execute(
                f"SELECT count(*) FROM {self._from(table)} t "
                "WHERE to_jsonb(t) ->> %s NOT IN ('false', '', '{}', '[]')",
                (name,),
            )
            if n := self.cr.fetchone()[0]:
                self.note(f"{what} has no place here for its field {name} ({n} filled in).")

    def done(self):
        self.env.flush_all()
        self.cr.commit()
        print("OOM load " + _json.dumps({"carried": self.counts, "notes": self.notes}))


kept = Kept(env)  # noqa: F821  (odoo shell's env)
