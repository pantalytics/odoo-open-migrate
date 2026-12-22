"""Where every job deviates from OpenUpgrade, and why.

The order of a hop is OpenUpgrade, then these steps, then the job's recipe:
- OpenUpgrade is used as it is, at a pinned commit; we never patch it here.
- A step here repairs a mistake or a gap in OpenUpgrade that hits every
  database. It is temporary: it is offered to OCA, and goes when the pinned
  commit has it. `upstream` says where that stands.
- What only one database needs is a fix in that job's recipe. The recipe can
  leave a step here out (kind `skip`) and do it another way.

A step is one SQL file, run in one transaction on the upgraded copy. It must
do nothing on a database it does not concern, and stop with an exception
rather than leave a changed figure behind. People read docs/deviations.md;
a test keeps the two lists equal.
"""

from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).parent


@dataclass(frozen=True)
class Deviation:
    name: str  # also the file: <name>.sql
    hop: str  # "18.0 to 19.0"
    why: str
    upstream: str  # the issue or pull request at OCA/OpenUpgrade, or "not offered yet"

    def sql(self) -> str:
        return (HERE / f"{self.name}.sql").read_text()


ALL = (
    Deviation(
        name="tax_tags_19",
        hop="18.0 to 19.0",
        why="Journal items and taxes stay on the old VAT tags, so the VAT return is empty.",
        upstream="https://github.com/OCA/OpenUpgrade/issues/6200",
    ),
)


def for_hop(hop: str) -> list[Deviation]:
    return [d for d in ALL if d.hop == hop]


def names(hop: str) -> list[str]:
    return [d.name for d in for_hop(hop)]
