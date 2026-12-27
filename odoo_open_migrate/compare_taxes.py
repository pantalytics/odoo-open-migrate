"""Check 13 after Enterprise went: the taxes that Dutch Bookkeeping corrects when it is installed.

`pan_l10n_nl_books` goes over the taxes of a company with the Dutch chart, once: one that is
still as Odoo made it may get another box of the VAT return, another tax that it stands in for
across the border, or another text on the invoice. It leaves a tax alone that somebody changed.
Percentages, accounts and entries stay, and are compared like any other value.

That is a change in what the next return says, so it is no failure and never silent: the report
names each tax and its boxes. Only the taxes of that chart may differ, and only in these three.
"""

APP = "pan_l10n_nl_books"
# The taxes of the Dutch chart that Odoo made for a company: 1_btw_21, of `account` since 17.0.
OF_THE_CHART = (
    "SELECT t.id FROM account_tax t JOIN res_company c ON c.id = t.company_id "
    "JOIN ir_model_data d ON d.model = 'account.tax' AND d.res_id = t.id "
    "AND d.module IN ('account', 'l10n_nl') AND d.name LIKE t.company_id || '\\_btw\\_%' "
    "WHERE c.parent_id IS NULL"
)
NAME = "coalesce(to_jsonb({0}.name) ->> 'en_US', to_jsonb({0}.name) #>> '{{}}')"
BOXES = "account_account_tag_account_tax_repartition_line_rel"
WHERE = "Invoicing, Configuration, Taxes"


class Taxes:
    def __init__(self, cmp, fields: dict, now: dict):
        self.cmp = cmp
        self.ids: set[int] = set()
        self.lines: set[int] = set()
        name = "original_tax_ids"  # 19.0; before it a fiscal position has lines
        self.instead = [f.get("account.tax", {}).get(name) for f in (fields, now)]
        if APP not in cmp.opened() or not cmp.both("account_tax", BOXES):
            return
        self.ids = {r["id"] for r in cmp.q("ref", OF_THE_CHART)}
        if self.ids:
            some = f"SELECT id FROM account_tax_repartition_line WHERE tax_id IN ({self._some()})"
            self.lines = {r["id"] for r in cmp.q("ref", some)}

    def _some(self) -> str:
        return ", ".join(map(str, sorted(self.ids)))

    def linked(self, model: str, name: str) -> set[int]:
        """The records whose links in this field the app may have changed."""
        if (model, name) == ("account.tax", "original_tax_ids"):
            return self.ids
        return self.lines if (model, name) == ("account.tax.repartition.line", "tag_ids") else set()

    def attention(self) -> list[dict]:
        if not self.ids:
            return []
        items = []
        if moved := self._moved():
            items.append(
                {"what": f"{_taxes(len(moved))} to another box of the VAT return",
                 "where": WHERE, "stops": False, "first": True, "list": moved,
                 "detail": "Posted entries and past returns do not change, but new entries land "
                 "in the new box. Have your accountant check them."}
            )  # fmt: skip
        if swapped := self._swapped():
            items.append(
                {"what": f"{_taxes(len(swapped))} in the place of another tax than before",
                 "where": WHERE, "stops": False, "first": True, "list": swapped,
                 "detail": "Posted entries and past returns do not change, but a new invoice can "
                 "get another tax than before. Have your accountant check them."}
            )  # fmt: skip
        if came := self._came():
            what = "tax was" if len(came) == 1 else "taxes were"
            items.append(
                {"what": f"{len(came)} {what} added", "where": WHERE, "stops": False,
                 "first": True, "list": came,
                 "detail": "Dutch Bookkeeping has them, for what had no tax or the wrong one."}
            )  # fmt: skip
        return items

    def _names(self) -> dict[int, str]:
        """The name of each tax, with its company when there are more with these taxes."""
        out = {}
        for db in ("work", "ref"):  # the customer's own name for it last
            sql = (
                f"SELECT t.id, {NAME.format('t')} AS name, c.name AS company FROM account_tax t "
                "JOIN res_company c ON c.id = t.company_id"
            )
            rows = self.cmp.q(db, sql)
            many = len({r["company"] for r in rows if r["id"] in self.ids}) > 1
            out |= {r["id"]: f"{r['name']} ({r['company']})" if many else r["name"] for r in rows}
        return out

    def _boxes(self, db: str, ids: set[int]) -> dict[int, set]:
        """The boxes of the VAT return that each tax fills."""
        rows = self.cmp.q(
            db,  # 18.0 has a box twice, + and -
            f"SELECT DISTINCT t.id, ltrim({NAME.format('g')}, '+-') AS box FROM account_tax t "
            "JOIN account_tax_repartition_line l ON l.tax_id = t.id "
            f"JOIN {BOXES} r ON r.account_tax_repartition_line_id = l.id "
            "JOIN account_account_tag g ON g.id = r.account_account_tag_id "
            f"WHERE t.id IN ({', '.join(map(str, sorted(ids)))})",
        )
        here: dict[int, set] = {}
        for r in rows:
            here.setdefault(r["id"], set()).add(r["box"].split(" ")[0])
        return here

    def _moved(self) -> list[str]:
        """'21% ST O: box 1a, 1c, now box 1a' of every tax with another box."""
        sides = [self._boxes(db, self.ids) for db in ("ref", "work")]
        return self._said(*sides, "box ", "no box")

    def _replaces(self, db: str) -> dict[int, set]:
        """The taxes that each tax stands in for, by name."""
        f = self.instead[db == "work"]
        if not f and self.cmp.both("account_fiscal_position_tax"):
            f = {"link": "account_fiscal_position_tax", "a": "tax_dest_id", "b": "tax_src_id"}
        here: dict[int, set] = {}
        if not f or f["link"] not in self.cmp.tables(db):
            return here
        names = self._names()
        sql = f'SELECT DISTINCT "{f["a"]}" AS a, "{f["b"]}" AS b FROM "{f["link"]}"'
        for r in self.cmp.q(db, f'{sql} WHERE "{f["a"]}" IS NOT NULL'):
            here.setdefault(r["a"], set()).add(names.get(r["b"], str(r["b"])))
        return here

    def _swapped(self) -> list[str]:
        """'0% EX: for 21% ST, now for 9% ST' of every tax that replaces others than it did."""
        return self._said(self._replaces("ref"), self._replaces("work"), "for ", "for no tax")

    def _came(self) -> list[str]:
        """'0% EX S: no box, for 21% ST S' of every tax that the app added."""
        ids = {r["id"] for r in self.cmp.q("work", OF_THE_CHART)}
        had = {r["id"] for r in self.cmp.q("ref", "SELECT id FROM account_tax")}
        if not (new := ids - had):
            return []
        names, boxes, instead = self._names(), self._boxes("work", new), self._replaces("work")
        out = []
        for i in sorted(new):
            box = "box " + ", ".join(sorted(boxes[i])) if boxes.get(i) else "no box"
            of = ", for " + ", ".join(sorted(instead[i])) if instead.get(i) else ""
            out.append(f"{names[i]}: {box}{of}")
        return out

    def _said(self, old: dict, new: dict, word: str, none: str) -> list[str]:
        names, out = self._names(), []
        for i in sorted(self.ids):
            was, now = old.get(i, set()), new.get(i, set())
            if was != now and i in names:
                a, b = (word + ", ".join(sorted(x)) if x else none for x in (was, now))
                out.append(f"{names[i]}: {a}, now {b}")
        return out


def _taxes(n: int) -> str:
    return "1 tax goes" if n == 1 else f"{n} taxes go"
