"""Odoo's own views that a person changed by hand and the version hops wrote back.

A module's update writes the module's own text over a view, on every hop, and nothing in Odoo or
OpenUpgrade says that somebody's change went with it (docs/spikes/edited_views.md). So when every
hop of a Community backup passed, the views of `ref` that a person changed are laid beside `work`:
each that has another text now is in `report.community.views`, and its whole old text in
`left_behind.zip` as `views/<id>-<model>-<name>.xml`, the way an Enterprise backup has it
(community/settle.py).

Changed by a person: Odoo marked the text as changed outside its module (`arch_updated`, what the
view editor and the website builder set). Without that mark, but written last by somebody else
than the system and with another text before it (`arch_prev`), it may be: a script that wrote
`arch_db` past Odoo's own mark looks the same as a view that was only switched off after an update.
Those are named with `MAYBE`. `base.user_groups_view` is left out: Odoo makes its text itself.

Nothing is put back: the change was made on another version's view, and only a person can say
where it belongs now.
"""

import re
import zipfile
from pathlib import Path

from .runner import Runner

BACK = "put back to the standard view"
MAYBE = "may have been changed by hand, is the standard view now"
GONE = "not in the new Odoo"
MANY = 1_000_000  # rows; the runner caps the bytes
BATCH = 40  # texts per query

EDITED = """\
SELECT v.id, v.name, coalesce(v.model, '') AS model, min(d.module) AS app, v.arch_updated AS marked,
       md5(v.arch_db->>'en_US') AS h
  FROM ir_ui_view v
  JOIN ir_model_data d ON d.model = 'ir.ui.view' AND d.res_id = v.id
  JOIN ir_module_module m ON m.name = d.module AND m.state = 'installed'
 WHERE (v.arch_updated OR (coalesce(v.write_uid, 1) <> 1
                           AND v.arch_prev IS DISTINCT FROM v.arch_db->>'en_US'))
   AND NOT (d.module = 'base' AND d.name = 'user_groups_view')
 GROUP BY v.id"""
NOW = "SELECT id, md5(arch_db->>'en_US') AS h FROM ir_ui_view"
TEXTS = "SELECT id, arch_db AS arch FROM ir_ui_view WHERE id IN ({})"


def lost(runner: Runner, job_dir: Path) -> list[dict]:
    """`[{"id", "model", "what", "app", "name"}]`, by app and name."""
    edited = runner.query(job_dir, "ref", EDITED, MANY)
    if not edited:
        return []
    now = {r["id"]: r["h"] for r in runner.query(job_dir, "work", NOW, MANY)}
    return [
        {
            "id": r["id"],
            "model": r["model"],
            "what": GONE if r["id"] not in now else BACK if r["marked"] else MAYBE,
            "app": r["app"],
            "name": r["name"],
        }
        for r in sorted(edited, key=lambda r: (r["app"], r["name"], r["id"]))
        if now.get(r["id"]) != r["h"]
    ]


def pack(runner: Runner, job_dir: Path, views: list[dict], out: Path) -> None:
    """The whole old text of each into the zip `out`, one file per language that differs."""
    tmp = out.with_name(out.name + ".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
        for start in range(0, len(views), BATCH):
            some = {v["id"]: v for v in views[start : start + BATCH]}
            ids = ", ".join(str(int(i)) for i in some)
            for row in runner.query(job_dir, "ref", TEXTS.format(ids), BATCH):
                view, texts = some[row["id"]], row["arch"] or {}
                path = f"views/{view['id']}-{_safe(view['model'] + '-' + view['name'])}"
                first = texts.get("en_US") or next(iter(texts.values()), "")
                zf.writestr(f"{path}.xml", f"<!-- {view['app']}: {view['what']} -->\n{first}")
                for lang, text in texts.items():
                    if text != first:
                        zf.writestr(f"{path}.{_safe(lang)}.xml", text)
    tmp.replace(out)


def _safe(text: str) -> str:
    """One part of a path in the zip, as community/settle.py writes it."""
    return re.sub(r"[^\w. -]+", "_", text)[-80:].strip(". ") or "_"
