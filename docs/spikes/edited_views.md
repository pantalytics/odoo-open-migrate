# Spike: a standard view somebody changed by hand, after the version hops

2026-12-23. Question: what do OpenUpgrade and Odoo's own update do with a change that a person made
in one of Odoo's own views, and can the job know which views had one?

## What ran

A fresh Community database with `sale_management`, `project`, `website_sale`, `stock` and `crm`
(admin only, no demo data) and one of Odoo's website themes on its website. In every view of a
module a comment was written as user 2: half through `arch_base`, which is what the view editor
does, half through `arch_db`, which is what a script does. Beside those: three website pages
changed in the website's own way (a copy per website), one standard view switched off, one with
another priority, one view of the customer's own on top of a standard one. Then the job as it
always runs, to 19.0, and the views of `ref` beside those of `work`.

## What came out

| From | Edited in a standard view | Text now the module's own, edit gone | View not in 19.0 | Edit still there (all `noupdate`) |
|---|---|---|---|---|
| 18.0 | 2274 | 2025 | 235 | 14 |
| 17.0 | 2084 | 1823 | 249 | 12 |
| 16.0 | 1766 | 1427 | 332 | 7 |

- **The update writes the module's text back.** A module's data file writes `arch` on every update
  and takes `arch_updated` off again. OpenUpgrade does not look at either.
- A `noupdate` view keeps the change, except where OpenUpgrade loads the new text itself.
- The website's own copies and the customer's own view stay as they were. A standard view that was
  switched off stays off.
- Not one check said so: check 1 counts records.

## Which views had a change

`arch_updated` is set by a write of `arch` or `arch_base` outside a module's update, so by the view
editor and the website builder. A write of `arch_db` does not set it: none of the views written
that way had it. For those there is `write_uid` (a module's update writes as user 1) with `arch_prev`, the text before the last
write. The two together found every view with a comment in it. They also found, on every version, the two that were
only switched off or got another priority (their `arch_prev` differed already), and up to two that
were saved without a change to their text. So a view found without Odoo's own mark
is reported as one that *may* have been changed. `base.user_groups_view` has the mark and no person
behind it, Odoo generates it.

## What the job does with it

It names each view (app, name) in `report.community.views` and puts its old text in
`left_behind.zip` (`editedviews.py`): 1763 on the 16.0 run, the 1759 of the table and those four. It does not put the change back: the new version's view is
another view, and on Enterprise's route, where the version stays the same, that is done and checked
view by view (docs/enterprise.md).

Written by Rutger's AI agent (Pantalytics), not reviewed by a human.
