# Research: what exists for upgrading an Odoo database

Checked 2026-12-17, web and public git. Every claim has its source; "not
found" means searched and not found. Vendor claims are the vendors' own words,
untested.

## 1. Odoo S.A.'s own upgrade: the scripts are private

- The client is public: `python <(curl -s https://upgrade.odoo.com/upgrade) test|production -d DB -t VERSION`.
  It uploads the database (not the filestore) over rsync/SSH, polls, downloads
  `dump.sql` plus a `filestore` folder to merge. Targets offered: 17.0 to 20.0.
  [upgrade docs](https://www.odoo.com/documentation/19.0/administration/upgrade.html), [upgrade.odoo.com](https://upgrade.odoo.com/)
- It needs an Enterprise subscription code (`database.enterprise_code` or
  `--contract`), otherwise "Your database must be registered to be eligible".
  No Community-only upgrade is offered; the result is an Enterprise database.
  [FAQ](https://www.odoo.com/documentation/13.0/administration/upgrade/faq.html)
- The JSON-RPC protocol is visible in the script (`upgrade/request/create`,
  `/process`, `/status`, `/logs`, `/wipe`, `api_version 0.2`) but is not a
  documented public API.
- Free with Enterprise: standard apps, Studio, custom code under a maintenance
  contract. Not covered: third-party modules, data cleaning.
- Enterprise Subscription Agreement §4.3: the customer submits upgrade
  requests; §4.6: the customer works with Odoo SA or an **Odoo Partner**.
  Nothing allows a non-partner third party to submit.
  [terms](https://www.odoo.com/documentation/19.0/legal/terms/enterprise.html)
- `odoo/upgrade-util` is public, LGPL-3.0, very active: helpers
  (`odoo.upgrade.util`) and test base classes (`UpgradeCase`), not the
  per-version scripts. [repo](https://github.com/odoo/upgrade-util)
- The per-version scripts (`github.com/odoo/upgrade`) are private (404). No
  public copy found.

**Can we rebuild it?** Not by copying: the scripts are not published and
nothing licenses them. Yes by writing our own, on public building blocks: Odoo's
source per version (to diff schemas), `upgrade-util` (LGPL) and OpenUpgrade
(AGPL), which is exactly that clean rebuild, done by the OCA since version 5.

## 2. OCA OpenUpgrade: the open engine, per hop

Coverage parsed from `docsource/modulesXXX-YYY.rst` on each branch
([repo](https://github.com/OCA/OpenUpgrade)). Blank = not covered.

| Hop | Last commit | Modules: done / nothing to do / blank | Notable gaps |
|---|---|---|---|
| 15 to 16 | 2026-12-10 | 97 / 157 / 248 | l10n_nl, mrp_subcontracting, pos_loyalty |
| 16 to 17 | 2026-12-11 | 105 / 169 / 298 | l10n_nl, mrp_subcontracting, pos_loyalty, account_peppol |
| 17 to 18 | 2026-12-12 | 95 / 182 / 345 | l10n_nl, l10n_de, account_peppol, payment_mollie |
| 18 to 19 | 2026-12-15 | 101 / 179 / 373 | l10n_nl, l10n_de, repair, sale_loyalty, account_debit_note, payment_mollie |
| 19 to 20 | 2026-12-15 | 0 / 0 / 681 | everything |

- Core apps (base, account, stock, mrp, sale, purchase, website, POS, hr,
  project, crm, mail) are covered in every hop 16 to 19. Most blanks are
  localisations: on 19.0, 237 of 243 `l10n_*` are blank.
- **l10n_nl is uncovered in every hop.** That is every Dutch customer.
- Run: one major per run, `--update all --load=base,web,openupgrade_framework
  --upgrade-path=openupgrade_scripts/scripts`. Old columns stay as
  `openupgrade_legacy_*`. The docs expect run, fix, rerun cycles.
  [run docs](https://github.com/OCA/OpenUpgrade/blob/documentation/docsource/040_run_migration.rst)
- Failure modes in open issues: constraint violations (#5491), missing records
  aborting a run (#5388, #5592), wrong values (#6128), website 500 after 19.0
  (#6129). [issues](https://github.com/OCA/OpenUpgrade/issues)
- Funding is fragile: v20 work paused 2026-12-09, OCA budget spent, resumes at
  50% crowdfunding. [OCA news](https://www.odoo-community.org/groups/crowdfunding-news-68/open-upgrade-v20-on-pause-16099)
- Wrappers: `odoo-openupgrade-wizard` (AGPL, Docker, v1.5.0 June 2026),
  hbrunn's `run-migration.py` (zip or URL in, Docker per version),
  onesteinbv/odoo-upgrader (Kubernetes). None has an API, MCP or AI loop.

**Judgement:** a core-apps-only Community database goes 16 to 19 today in three
runs. It breaks on localisations (l10n_nl), the long tail (loyalty, Peppol,
payment providers, repair on 19), third-party modules without a port, and data
quality. That retry loop is where an AI agent pays.

## 3. Custom and third-party modules

Is there a target version?
- **OCA:** PyPI is the dataset. `https://pypi.org/pypi/odoo-addon-<name>/json`
  gives repo and series (verified on `partner_firstname`: 15 to 20). Not yet
  released: check `<repo>@<target>/<module>/__manifest__.py`. Port in progress:
  the 231 "Migration to version 19.0" issues. Renamed or merged: OpenUpgrade
  `apriori.py`.
- **Odoo Apps store:** no public API. Odoo's own code POSTs to
  `apps.odoo.com/loempia/listdatamodules` (untested for third-party modules).
  Pages answer 403 to scripts. Paid modules cannot be downloaded: the customer
  supplies the target-version zip.
- **Customer's own:** their repository, a branch per version, or nothing.

Porting code:
- `OCA/odoo-module-migrator` (AGPL): rule-based hops up to 18 to 19 (attrs,
  tree to list, `_sql_constraints` to `models.Constraint`, `groups_id` to
  `group_ids`, ...), chains hops. `OCA/oca-port` ports commits between
  branches. Change lists: [ORM changelog](https://github.com/odoo/documentation/blob/19.0/content/developer/reference/backend/orm/changelog.rst),
  [OCA 19.0 wiki](https://github.com/OCA/maintainer-tools/wiki/Migration-to-version-19.0).
- A module's own data moves through `migrations/<version>/{pre,post,end}-*.py`,
  with `openupgradelib` or `upgrade-util` helpers.
- AI porting exists only small: OdooShift (MIT, rules then LLM, install check,
  3 retries, 0 stars) and ModuleDex `ai_module_migrator` ($59, own LLM key, no
  data). No Odoo-specific paper; Google reports 80% AI-authored changes in
  large code migrations ([arXiv 2501.06972](https://arxiv.org/html/2501.06972)).
- Test: install with `--test-enable`, then an upgrade with data
  (`UpgradeCase`: `prepare()` on old, `-u`, `check()` on new), then a log scan.

## 4. Who already sells this

| Name | What | Edition | Price |
|---|---|---|---|
| [OCU (winotto)](https://ocu.winotto.com/pricing) | Upload backup, pick version, download. Chains hops, neutralized test runs, EU. No custom code, no AI, closed | CE 15 to 20 | €99 per production run (launch), €990 offline Docker |
| [OEC.sh](https://oec.sh/odoo-upgrade) | Report plus hosted test copy; self-serve only without custom modules | CE 12 to 19 | $250 to 350 per hop; code porting quoted |
| [Odoo Upgrade Done](https://www.odooupgradedone.com/) | Agency, by hand | CE 13 to 19 | $5k to 15k |
| [Zoxron MCP](https://github.com/zoxron/zoxron-mcp) | MCP; data through Odoo's EE service | both | free tier |
| [ModuleDex](https://apps.odoo.com/apps/modules/20.0/ai_module_migrator) | AI ports module code, no data | - | $59 |
| Cloudpepper | No built-in upgrade; points to Odoo's service | both | - |
| Agencies (Cybrosys, Serpent, ...) | By hand | both | market $5k to 20k small, $20k to 50k mid |

**The gap:** nobody combines the database upgrade and the custom-module port in
one loop where an agent reads the error mid-run and fixes it. Nothing open
source with an API or MCP around OpenUpgrade. OCU is the closest to "zip in,
zip out" and is closed and stops at custom code.

## 5. Startups

No funded startup, YC company, Product Hunt launch or Show HN found in this
niche (YC hits are general ERP AI: Burnt, Trope, no Odoo). What exists is small:

| Name | What | Note |
|---|---|---|
| [OCU](https://trustmrr.com/startup/odoo-community-upgrade-tool) | Data, CE | Feb 2026, Estonia, solo founder, $2,905 verified revenue |
| [OdooShift](https://github.com/Raghav2706/odooshift) | Code only, rules plus optional LLM, install check | MIT, 0 stars; the one tested LLM broke what rules alone passed |
| [Auto Custom Module Upgrade Assistant](https://apps.odoo.com/apps/modules/19.0/auto_custom_module_up) | Code, upgrade scripts for 19 | $111, "cannot be guaranteed at 100%" |
| [odoo-migration-skill](https://deepwiki.com/trisetiohidayat/odoo-migration-skill) | Claude Code skill, modules and databases 8 to 19 | unverified (page answered 429) |
| [DeployMonkey](https://deploymonkey.com/blog/odoo-upgrade-migration-14-to-19), [CICDoo](https://cicdoo.com/guides/upgrade-odoo-17-to-18) | Hosts; upgrade by hand, AI in the marketing | no prices |

Second search, same day:
- [Tessera Labs](https://erp.today/erp-modernization-ai-tessera-labs-funding/):
  $60M led by Andreessen Horowitz for AI-native ERP modernization (SAP, Oracle,
  Dynamics class), aimed at the consulting and change-order cost. No Odoo
  mentioned. The best-funded startup near this space.
- Shamrock AI: $5M seed (Oct 2026), AI test automation for SAP S/4HANA
  migrations. No Odoo. (via [verastack roundup](https://verastack.dev/blog/funded-this-fortnight-back-office-agents/))
- Agent skills, not companies: [odoo-migration-copilot on mcp-odoo](https://skills.lc/tuanle96/mcp-odoo/tuanle96-mcp-odoo-skills-odoo-migration-copilot-skill-md)
  (hops 16 to 20, classifies upgrade-log failures, a human runs the upgrade),
  [odoo-upgrade skill](https://skills.lc/ahmed-lakosha/odoo-plugins/ahmed-lakosha-odoo-plugins-odoo-upgrade-plugin-odoo-upgrade-skill-md)
  (module code 14 to 19), [odoo-migration-openupgrade](https://skills.lc/wpmoo-org/odoo-skills/wpmoo-org-odoo-skills-skills-odoo-migration-openupgrade-skill-md).

Odoo Experience 2025 had an upgrade talk on hand-written scripts and an AI talk
on development; none on automated or AI-driven upgrades.

**Nobody builds open source plus MCP plus an agent that fixes errors mid-run.**
Open tools are data only (OpenUpgrade, wizard) or code only (OdooShift,
odoo-module-migrator); the only data-plus-MCP offer (Zoxron) is closed and
runs on Odoo's Enterprise service.
