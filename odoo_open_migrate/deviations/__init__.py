"""Where every job deviates from OpenUpgrade, and why.

The order of a hop is OpenUpgrade, then these steps, then the job's recipe:
- OpenUpgrade is used as it is, at a pinned commit; we never patch it here.
- A step here repairs a mistake or a gap in OpenUpgrade that hits every
  database. It is temporary: it is offered to OCA, and goes when the pinned
  commit has it. `upstream` says where that stands.
- What only one database needs is a fix in that job's recipe. The recipe can
  leave a step here out (kind `skip`) and do it another way.

A step is one SQL file, `<name>.sql`, run in one transaction on the upgraded
copy. Where OpenUpgrade throws away what the repair needs, `<name>.pre.sql`
runs just before the recipe's own pre fixes and OpenUpgrade; a step has one of the
two or both. It must do nothing on a database it does not concern, and stop with
an exception rather than leave a changed figure behind. People read
docs/deviations.md; a test keeps the two lists equal.
"""

from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).parent


@dataclass(frozen=True)
class Deviation:
    name: str  # also the files: <name>.sql after OpenUpgrade, <name>.pre.sql before it
    hop: str  # "18.0 to 19.0"
    why: str
    upstream: str  # the issue or pull request at OCA/OpenUpgrade, or "not offered yet"

    def sql(self) -> str:
        """What runs after OpenUpgrade, or nothing."""
        return _read(f"{self.name}.sql")

    def pre_sql(self) -> str:
        """What runs before OpenUpgrade, or nothing."""
        return _read(f"{self.name}.pre.sql")


def _read(file: str) -> str:
    path = HERE / file
    return path.read_text() if path.exists() else ""


ALL = (
    Deviation(
        name="fleet_contract_names_17",
        hop="16.0 to 17.0",
        why="The name a person gave a vehicle contract is worked out again.",
        upstream="not offered yet",
    ),
    Deviation(
        name="payment_terms_17",
        hop="16.0 to 17.0",
        why="Payment terms on the end of a month get another due date.",
        upstream="not offered yet",
    ),
    Deviation(
        name="tax_group_accounts_17",
        hop="16.0 to 17.0",
        why="The payable and receivable accounts of a tax group are lost.",
        upstream="not offered yet",
    ),
    Deviation(
        name="invoice_pdf_17",
        hop="16.0 to 17.0",
        why="Any file attached to an invoice becomes the invoice that is mailed.",
        upstream="not offered yet",
    ),
    Deviation(
        name="open_transfers_17",
        hop="16.0 to 17.0",
        why="Open transfers hold too much: done is added to reserved, in the wrong unit.",
        upstream="not offered yet",
    ),
    Deviation(
        name="project_tasks_17",
        hop="16.0 to 17.0",
        why="Tasks in a closed stage are open again.",
        upstream="not offered yet",
    ),
    Deviation(
        name="server_actions_17",
        hop="16.0 to 17.0",
        why="Automations write an empty value where they wrote a fixed one.",
        upstream="not offered yet",
    ),
    Deviation(
        name="nl_company_registry_17",
        hop="16.0 to 17.0",
        why="The Dutch KVK and OIN numbers of contacts are left behind.",
        upstream="not offered yet",
    ),
    Deviation(
        name="private_contacts_17",
        hop="16.0 to 17.0",
        why="The details of private contacts that are no employee's are hidden without a word.",
        upstream="not offered yet",
    ),
    Deviation(
        name="leave_hours_17",
        hop="16.0 to 17.0",
        why="Time off requests from before the upgrade count for 0 hours.",
        upstream="not offered yet",
    ),
    Deviation(
        name="leave_days_18",
        hop="17.0 to 18.0",
        why="A time off request in hours that waits for approval gets another number of days.",
        upstream="not offered yet",
    ),
    Deviation(
        name="pos_tokens_18",
        hop="17.0 to 18.0",
        why="Every point of sale gets another token, and printed QR codes open nothing.",
        upstream="not offered yet",
    ),
    Deviation(
        name="fleet_contract_names_18",
        hop="17.0 to 18.0",
        why="The name a person gave a vehicle contract is worked out again.",
        upstream="not offered yet",
    ),
    Deviation(
        name="payments_18",
        hop="17.0 to 18.0",
        why="An internal transfer lands in the other bank's journal, and no payment is 'paid'.",
        upstream="not offered yet",
    ),
    Deviation(
        name="stock_dest_18",
        hop="17.0 to 18.0",
        why="A finished stock move, or one of a repair, gets the destination of its transfer.",
        upstream="not offered yet",
    ),
    Deviation(
        name="company_values_18",
        hop="17.0 to 18.0",
        why="Values per company are lost for fields without a script, or set for all companies.",
        upstream="not offered yet",
    ),
    Deviation(
        name="sale_analytic_18",
        hop="17.0 to 18.0",
        why="An open sales order loses its analytic account, so its invoice has none.",
        upstream="not offered yet",
    ),
    Deviation(
        name="tax_tags_19",
        hop="18.0 to 19.0",
        why="Journal items and taxes stay on the old VAT tags, so the VAT return is empty.",
        upstream="https://github.com/OCA/OpenUpgrade/issues/6200",
    ),
    Deviation(
        name="exchange_partial_19",
        hop="18.0 to 19.0",
        why="A paid invoice with an exchange difference is open again, its amount counted twice.",
        upstream="not offered yet",
    ),
    Deviation(
        name="stock_value_19",
        hop="18.0 to 19.0",
        why="Goods that left have a negative value, so later costs and returns are wrong.",
        upstream="not offered yet",
    ),
    Deviation(
        name="uom_factor_19",
        hop="18.0 to 19.0",
        why="A box of 10 becomes 0.1 unit; an imported unit loses its reference unit.",
        upstream="not offered yet",
    ),
    Deviation(
        name="sale_options_19",
        hop="18.0 to 19.0",
        why="Optional products count in the total of every order that has them.",
        upstream="not offered yet",
    ),
    Deviation(
        name="one_number_19",
        hop="18.0 to 19.0",
        why="A phone and a mobile that are the same number end up twice in one field.",
        upstream="not offered yet",
    ),
    Deviation(
        name="applicant_skills_19",
        hop="18.0 to 19.0",
        why="The hop stops on applicants' skills when the database was 17.0 before.",
        upstream="not offered yet",
    ),
    Deviation(
        name="enterprise_links_19",
        hop="18.0 to 19.0",
        why="Links between Enterprise's apps are marked to install, without code for them.",
        upstream="not offered yet",
    ),
    Deviation(
        name="fleet_contract_names_19",
        hop="18.0 to 19.0",
        why="The name a person gave a vehicle contract is worked out again.",
        upstream="not offered yet",
    ),
    Deviation(
        name="purchase_lock_19",
        hop="18.0 to 19.0",
        why="Purchase orders are locked by the company's setting, not as they were.",
        upstream="not offered yet",
    ),
    Deviation(
        name="hr_contract_19",
        hop="18.0 to 19.0",
        why="A cancelled or draft contract can become the employee's present one.",
        upstream="not offered yet",
    ),
    Deviation(
        name="fiscal_position_19",
        hop="18.0 to 19.0",
        why="A fiscal position can give another tax than it did; the step names them.",
        upstream="not offered yet",
    ),
)


def for_hop(hop: str) -> list[Deviation]:
    return [d for d in ALL if d.hop == hop]


def names(hop: str) -> list[str]:
    return [d.name for d in for_hop(hop)]
