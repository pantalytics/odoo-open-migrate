"""Which open modules a backup has something for. Asked of the database after Enterprise went.

Enterprise puts the fields of a deferral on every invoice line and installs its bank connections
by itself, so that a module is installed says nothing. These open modules are only installed when
the kept tables (`oom_enterprise`) have a row for them: a company without a loan gets no menu for
loans.
"""

from . import plan as plan_mod

SCHEMA = "oom_enterprise"
# {open module: [(kept table, what a row has to be)]}: one row of one of them is enough. A `where`
# may only use the columns named after it: older versions have other tables and fewer columns.
WITH = {
    "pan_accounting_loan": [("account_loan", "TRUE", ())],
    "pan_accounting_deferral": [
        ("account_move_deferred_rel", "TRUE", ()),
        ("account_move_line", "deferred_end_date IS NOT NULL", ("deferred_end_date",)),
    ],
    "pan_accounting_transfer": [("account_transfer_model", "TRUE", ())],
    "pan_accounting_fiscal_category": [
        ("account_fiscal_category", "TRUE", ()),
        ("account_disallowed_expenses_category", "TRUE", ()),
    ],
    "pan_accounting_bank_sync": [
        ("account_journal", "account_online_account_id IS NOT NULL", ("account_online_account_id",))
    ],
}
# A repository that only such a module needs.
REPOS = {"pan_accounting_deferral": ["https://github.com/OCA/account-closing"]}

COLUMNS = (
    "SELECT coalesce(json_object_agg(name, columns), '{}') FROM (SELECT t.name, "
    "json_agg(json_build_array(t.kept, c.column_name)) AS columns "
    f"FROM {SCHEMA}.tables t JOIN information_schema.columns c "
    f"ON c.table_schema = '{SCHEMA}' AND c.table_name = t.kept GROUP BY t.name) x"
)


def question(install: list[str], columns: dict[str, list[list[str]]]) -> str:
    """SQL: a JSON list of the modules of `WITH` in `install` that have a row. `columns` is the
    answer to COLUMNS."""
    asked = []
    for module in install:
        some = []
        for table, where, needs in WITH.get(module, []):
            pairs = columns.get(table, [])
            if pairs and set(needs) <= {column for _kept, column in pairs}:
                some.append(f'EXISTS (SELECT 1 FROM {SCHEMA}."{pairs[0][0]}" WHERE {where})')
        if some:
            asked.append(f"('{module}', {' OR '.join(some)})")
    if not asked:
        return "SELECT '[]'"
    return (
        "SELECT coalesce(json_agg(m), '[]') "
        f"FROM (VALUES {', '.join(asked)}) x(m, wanted) WHERE wanted"
    )


def only(plan: plan_mod.Plan, found: list[str]) -> plan_mod.Plan:
    """The plan without the modules the backup has nothing for, and without what only they need."""
    gone = {m for m in plan.install if m in WITH and m not in found}
    repos = {url for m in gone for url in REPOS.get(m, [])}
    return plan_mod.Plan(
        [m for m in plan.install if m not in gone],
        [r for r in plan.repos if r not in repos],
        [n for n in plan.loads if plan_mod.LOADS[n] not in gone],
    )
