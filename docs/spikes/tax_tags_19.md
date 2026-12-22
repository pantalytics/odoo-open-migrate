# Spike: the VAT return is empty after 18.0 to 19.0

Question: a filled Dutch 18.0 database came through the hop, but quality
check 1 failed on `account.account.tag` (50 to 75). Noise, or a loss?

**Answer, measured 2026-12-22: a loss, and not only for the Netherlands.**
After the hop every box of the VAT return that had an amount in 18.0 reads
nothing in 19.0: 19 of 19 Dutch boxes and 26 of 26 Belgian ones. A new
invoice made in 19.0 is not read either. Invoices, balances and the trial
balance are right; only the link to the VAT return is lost.

`l10n_be` is on OpenUpgrade's list as covered, so a module's status does not
tell whether its VAT return survives.

**Repaired the same day** by our own step `tax_tags_19`
([deviations.md](../deviations.md)): 45 of 45 boxes as before, and new
invoices are read. For which countries, see "Other countries".

## Why

Up to 18.0 every box has two tags, `+1a (omzet)` and `-1a (omzet)`. 19.0 has
one, `1a (omzet)`, and the sign moved to the report's formula
(`-1a (omzet)`). The hop creates the new tags, but the journal items and the
taxes stay on the old ones, which no report line reads. OpenUpgrade notes
`account.account.tag / tax_negate: DEL` as "NOTHING TO DO", and has no script
that touches the tags, at the pinned commit and on its 19.0 branch of
2026-12-22 (`a40ddc1a`).

## What ran

`python docs/spikes/tax_tags_19.py <filled-18.zip> <folder>` on the zip of
`scripts/make_test_zip.py`, with the images and commits the engine pins:

1. Restore, install `l10n_be`, and post one invoice of 1000 and one credit
   note of 300 for each active tax of the Dutch and the Belgian demo company
   (100 documents).
2. Sum each box as 18.0 defines it: the line's balance, turned by
   `tax_negate` on the tag and by `tax_tag_invert` on the line.
3. The hop with OpenUpgrade alone (ok). Sum each box as 19.0 defines it: the balance of the
   lines with the tag the formula names, turned when the formula starts with
   a minus.
4. The same with the old tags read as the new one (sign dropped), to see
   whether merging them would be enough.
5. Our step, and the sums again.
6. A new 21% invoice in each company in 19.0.

The sums follow the field definitions. Odoo's own VAT report is Enterprise
and did not run.

## What came out

| | Boxes with an amount in 18.0 | Same in 19.0 | With the tags merged | With our step |
|---|---|---|---|---|
| Netherlands | 19 | 0 | 17 | 19 |
| Belgium | 26 | 0 | 26 | 26 |

The two that differ are one tax. For `21% R` (reverse charge, purchases)
19.0 swapped which of its two tax lines goes to box 2a and which to 5b:

| Box | 18.0 | Merged |
|---|---|---|
| 2a (BTW) | 147.00 | -147.00 |
| 5b (BTW) | 1974.00 | 1680.00 |

So the repair is the merge, on journal items and on taxes, plus a swap for this
tax.

Checked a second way, with Odoo 19's own code
(`account.report.expression._get_matching_tags()`) on the migrated database:

| Posted journal items with a tax tag | Read after OpenUpgrade | Read after our step |
|---|---|---|
| Netherlands: 121 | 0 | 121 |
| Belgium: 68 | 0 | 68 |

## Other countries

Read from the tax templates in the 18.0 and 19.0 images, not run: per tax, does
its tag count with the same sign after a merge, and if not, what does Odoo 19's
own template for that tax say?

- No box of the 97 localizations is read with both signs, so a box has one sign.
- Most taxes keep their sign: merging is enough.
- The Netherlands (1 tax), Luxembourg (63) and a few others have taxes that 19.0
  swapped. The swap gives what 19.0's own template has.
- Germany, Croatia and Hungary have taxes where the swap would be wrong: 19.0
  redefined the box. Germany's 66, input VAT, was shown as a negative amount
  and is now positive.
- In France, Greece, Austria and others 19.0 changed some taxes in another way.

The database does not tell these cases apart. The step therefore swaps only in
the Netherlands, where it was run, and elsewhere stops when a posted amount
would change.

## The other red lines of the same run

All harmless:

- `account.report.expression` 11 to 0: the subtotals of the Dutch VAT return
  had no xml id in 18.0 and have one in 19.0. There are 36 expressions before
  and after.
- `ir.asset` 0 to 2: OpenUpgrade's `website` script writes one colour file
  per website.
- `chart template False unknown`, twice: a demo company without a chart of
  accounts (see l10n_nl.md, finding 4).
- 9 failed deletes: demo contacts that demo orders still use, so they stay.

## Not covered

- A run for a country other than the Netherlands and Belgium.
- The hops 16.0 to 17.0 and 17.0 to 18.0.
- Real customer data.
