# Plan: the migrate factory

Status: v1 built (section 7), 2026-12-21; going live as one server (section
7). Sections 3 to 6 are the design, with the v1 changes in section 7. Evidence
behind every choice: [research.md](research.md). Designs (backend architecture and the
tool's six screens): [canvas](https://claude.ai/artifact/RZactwijcyCRwVitqiKVHQ),
private to Rutger until shared.

## 1. Goal

An older Odoo Community database becomes a working database on a newer
version, without an implementation partner and without anyone having to know
how OpenUpgrade works. A zip goes in, a zip comes out, plus a report that
proves the data is the same. When something breaks halfway an AI agent fixes
it and the run goes on.

Measured by: a member moves their Odoo 16, 17 or 18 onto our Odoo 19 hosting
in one afternoon, from a chat, and the quality test (section 5) passes.

Why us: OCU does zip in, zip out for €99 but stops at custom code; agencies
charge $5k to 20k by hand. Nobody does data and the apps' new code in one checked loop with an
agent fixing errors, and nothing open source wraps OpenUpgrade with an API or
MCP (research.md, sections 4 and 5).

## 2. Who uses it: user stories

| # | As | I want | So that |
|---|---|---|---|
| U1 | **owner of an older Community Odoo** (a member of MCP Pro) | to say "move my Odoo here" in Claude and get it running on 19 at Pantalytics | I get our hosting and AI without paying an agency for the upgrade |
| U2 | same | to hear before anything moves what comes along, which apps need new code and what cannot come | I decide with the facts, not after the fact |
| U3 | same | a test run I can click through, that sends no mail | I check my own data before we switch |
| U4 | same | the switch itself to replay the test exactly, during a freeze of at most a few hours | my business stops as short as possible |
| U5 | same | my custom modules to come along: I point to their new code, the tool checks it | I do not lose what I paid for before |
| U6 | **Pantalytics consultant** | to run the same for a customer, and step in when the agent gives up | an implementation project gets the upgrade for a fixed, low price |
| U7 | **Pantalytics hosting** | to upgrade every hosted instance from 19 to 20 when 20 is ready | our yearly upgrade is a job, not a project (own-hosting.md) |
| U8 | **anyone self-hosting** | to run the factory with my own AI client over MCP, without Pantalytics | it is open source that works on its own |

v1 covers U1 to U5. U6 comes with it for free (same tools). U7 waits for
OpenUpgrade 20 (paused). U8 works because the factory has its own MCP.

## 3. Design

### 3.1 The pieces

```
  member's AI (Claude)                     self-hoster's AI
        |                                         |
   MCP Pro /mcp  --forwards migrate_* -->  factory /mcp  +  HTTP API
   (admin repo,                              (this repo, AGPL)
    hosting tools)                                 |
        |                               per job, two throwaway servers
   hosting agent                        +----------------+ +----------------+
   (imports the zip)                    | OLD: source    | | NEW: target    |
                                        | version, zip   | | version,       |
                                        | restored,      | | OpenUpgrade    |
                                        | reference      | | hop by hop     |
                                        +----------------+ +----------------+
```

- **Factory**: this repo. Takes orders, makes the two servers, runs the hops,
  keeps the job and its recipe, serves the `migrate_*` tools. Talks only to
  the links in the order. Keeps nothing after the job.
- **Old server**: the source version with the zip restored. The reference for
  the quality test, and the source for copying across what cannot be upgraded
  in place.
- **New server**: OpenUpgrade one major per hop, a snapshot after each hop.
- **Identity**: Pantalytics' Zitadel through OIDC, the same accounts as MCP
  Pro; the code is generic OIDC and each job is its signer-in's (API.md, Auth).
- **MCP Pro**: forwards the `migrate_*` tools on its one `/mcp`, like
  `vault_proxy.py` does for the vault. `hosting_migrate_check` stops saying
  "upgrade first" and starts the job; the result goes into
  `hosting_backup_upload`.

### 3.2 A job

1. **Check** (seconds, no servers): manifest and modules sorted into core
   (with OpenUpgrade coverage per hop), OCA (PyPI), Apps store, custom,
   unknown. Answer: can come, needs new code, cannot come. (U2)
2. **Modules**: a target-version build for every non-core module: found,
   from OCA, or pointed to by the customer (zip or GitHub), and checked
   (section 3.6). (U5)
3. **Hops**: always one version at a time. 17 to 20 is 17 to 18, 18 to 19,
   19 to 20, each with OpenUpgrade, our own steps, the job's recipe and a
   snapshot. What standard Odoo changed between two versions is OpenUpgrade's
   per-hop script; a general mistake in it is repaired by a step of our own
   until OCA has the fix ([deviations.md](deviations.md), which also says per
   layer what is upgraded by whom); what one database needs is in its recipe.
   The person only picks the target.
4. **Compare**: old against new (section 5).
5. **Pack**: the new zip and the report, to the links.

Every run ends in two zips of the same database, and the person chooses at the
end (API.md "Test copy or go live"): a test copy, on which Odoo's own
`neutralize` ran (no mail, no crons, no payments, no webhooks; U3), and one to
go live with. In the platform's own door (section on the worker API),
`mode=production` replays the recipe of a passed test without the agent;
if it needs the agent, it is not a production run (U4).

### 3.3 When it breaks

The job stops at `needs_fix` with the error, the log around it and the hop.
The agent may then: read the log, query the working copy read-only, add a fix
(a pre or post script for this hop, a module mapping, a module to drop, a
branch for a module, one of our own steps to leave out), and rerun the hop from its snapshot. Every fix lands in
the job's **recipe**. After the tries (section 4) the job stops at
`gave_up` with what is left, for a person (U6).

### 3.4 The tool, one step per screen

A small tool of its own, Apple-simple, built to brand.pantalytics.com (Product
UI, light mode, Murecho). Progressive disclosure: each screen asks one thing,
the next appears only when the last is done
([canvas](https://claude.ai/artifact/RZactwijcyCRwVitqiKVHQ), approved by
Rutger 2026-12-21):

1. **Drop the backup.** A title and a drop zone with Choose backup; below it
   the person's recent upgrades, so a closed tab is never a lost job. While
   it uploads: progress and Cancel upload. When the server has a bucket
   (`OOM_UPLOAD_S3_*`), the drop zone is the shared one from
   pantalytics/odoo-open-file-upload: the browser sends the backup to the
   bucket in parts, the server only signs, then copies the file into the
   job and deletes it from the bucket. Without a bucket the backup comes in
   as multipart, as before (API.md, "Uploads through a bucket").
   Once the zip is in, a check runs before anything can act on it: the
   backup is read, and `dump.sql` goes through the restore's own filter as
   a dry run, with no database and no container (`precheck.py`), in the
   background (the screen says Checking your backup), within the
   restore's own 8 hours. A dump
   with a psql command, a COPY to or from a program or an extension we do
   not install is refused there, with the filter's own word, instead of in
   the first hop. The restore's isolation stays the real boundary.
   Under the drop zone, with or without a bucket, How to create a backup
   opens the clicks per host (Odoo.sh, Odoo Online, Cloudpepper), each
   checked against the host's own docs (docs/spikes/backup_howto_sources.md).
2. **Uploaded.** A notification, Backup uploaded. The file shows with what we
   found in it (Odoo 16 Community, 84 apps), then one button: Upgrade to
   Odoo 19. Other target versions sit in the menu on that button; the edition
   is read from the backup, not asked.
3. **New code, only when needed.** Apps not from Odoo or OCA are listed
   (Odoo's own website themes are Odoo's: the tool fetches those itself)
   (2 apps need new code). Each has Add code: upload a zip, link a GitHub
   repository (a small dialog), or leave the app out; each choice can be
   changed. Start upgrade once each has one. While the backup is checked after
   upload, Start waits (Checking your backup). There is no consent checkbox:
   the terms of service a person accepts at sign-up cover it, and a box
   would keep an AI from starting a job over MCP (decided 2026-12-22,
   replacing the box of 2026-12-21; the check after upload stays).
4. **Upgrading.** One progress bar, Step n of the hops. Silent when healthy;
   the apps that need care are folded. The page can be closed: the job is on
   the start page.
5. **A question, only when needed.** When the AI has a fix, the run pauses:
   the title is the fix in one plain sentence, the fix itself is shown, with
   Apply fix, Ask the AI and Try again; the raw error is in Show the log.
   Without a fix or without AI: Try again, Download log and Upload another
   backup. Try again runs the step once more from its snapshot, for a cause
   that has passed or that we have mended.
6. **Done.** Download Odoo 19 backup; the checks are folded (8 run in v1,
   9 and 10 later), with the apps that were left out. Moving the live Odoo is
   a fresh backup through the same recipe.

Stopped jobs (failed, gave up) say why in one line, offer Try again when the
reason can pass on a second try, and Download log otherwise.

The same steps are tools on the factory's MCP server, so a member can do all
of it from Claude through MCP Pro as well.

### 3.5 The chat

The chat in screen 5 is an agent inside the factory, not a separate product.

- **One set of tools, two doors.** The agent uses the same tools the
  factory serves on `/mcp`: read the log, query the working copy read-only,
  propose a fix, run again from the last snapshot. The chat in the tool and a
  member's own Claude over MCP do exactly the same things.
- **The model:** Claude, through the Anthropic API on our key, the same
  pattern as the admin's `agents/` (limits, a row per run). Sonnet for the
  loop, a larger model only when a fix fails twice.
- **The person decides.** The agent proposes a fix in plain words and adds it
  to the recipe only after a yes. It never writes to the source zip or the
  old Odoo; a fix takes effect only on the next run, on a copy.
- **Guardrails:** read-only SQL, a cost cap per job (section 4), every tool
  call logged on the job. Prompts carry the error, the log around it and the
  few rows involved, never a whole table. Log text is redacted line by line
  before it leaves the job (quoted values out, names kept). Query rows are
  not redacted: the rows a query returns (at most 20, each value cut at 200
  characters) are sent to the model provider, by design, and the agent's
  system prompt says so. Model provider with no training on our data; the
  job deletes its chat with the rest.

### 3.6 Edition and modules not from Odoo

**Edition.** The result is always Community (decided 2026-12-23). An
Enterprise backup comes in too, 16 to 19, and open apps take over what they
can: [enterprise.md](enterprise.md).

**Modules not from Odoo** get their own step, before any hop. The check
finds them in the backup; for each the tool needs the code of the target
version, and we verify where it is:

| Kind | Where the new code comes from | What the tool does |
|---|---|---|
| OCA | OCA, on PyPI and GitHub | fetches the target release from PyPI itself when the run starts (the wheel of the version found, checked against PyPI's SHA-256), asks nothing |
| Apps store (a vendor's app) | the vendor | asks: Upload zip, Link GitHub repository, or Leave out this app |
| Own code (written for this customer) | whoever wrote it | asks the same |

The check on what the customer gives: the module is there, its manifest says
the target version, it installs on a clean target Odoo, its own tests pass.
Then it runs with the customer's data in the hops. We do not port code we do
not own: a vendor's app is their code and licence, own code is the
developer's. The AI fixes data and upgrade errors in the recipe, not modules.
The tool screen for this step only appears when there are such modules.

## 4. Limits

| Limit | v1 value | Why |
|---|---|---|
| Versions in | 16.0, 17.0, 18.0 | OpenUpgrade covers core in these hops |
| Version out | 19.0 | what our hosting runs; 20 waits for OpenUpgrade |
| Edition | Community out, both in | decided 2026-12-23, see enterprise.md |
| Size | zip up to 10 GiB (lowered from 20 GiB on 2026-12-22, owner) | the hosting agent's import limit |
| Time per job | 8 hours wall clock | one working day; a freeze must fit in an evening |
| Tries | 5 fixes per hop | then a person |
| AI cost | €25 per job cap, logged per job | a fix loop must not run away |
| Server cost | both servers removed at the end, hard stop 24 h after start | nothing left running |
| Our own steps after OpenUpgrade | listed in deviations.md, offered upstream | a general mistake is fixed once, not per job |
| What the agent may change | only the job's recipe | never OpenUpgrade, Odoo or the source zip |
| Data | stays in the job; only ids, model names and counts in logs and analytics | customer data never leaves the job |
| Mail | a test copy is what you get unless you choose to go live | a copy of a live Odoo must not send |
| Not in v1 | 20, Apps store fetching, copy-across route | later, on demand |

## 5. Quality test: when is a zip good

A job passes only if all of these hold. The report shows each line.

**Data, old against new (the reference server):**
1. Record count per model equal, or the difference is on an expected list
   (models merged or renamed by the hop, with the mapping named).
2. Trial balance per account per fiscal year equal to the cent.
3. Open receivables and payables per partner equal.
4. Stock quantity per product per location equal; stock value equal.
5. Every attachment present, filestore checksums equal.
6. Users, their passwords, second step, companies and effective rights equal: a
   right that was added fails, whoever got it; one that went is named.
13. Every stored value of every record equal, the links between records, the values
    per company and the customer's own fields and tables included, minus a short
    list of measured differences per hop ([checks.md](checks.md)).

**Working Odoo:**
7. Upgrade log without ERROR; warnings listed in the report.
8. Every installed module installed, none `to upgrade` or broken.
9. Every screen opens: every active view put together and checked by the new Odoo,
   every menu's screen asked for as the browser does, website and portal pages.
10. Smoke flow in the test copy: quotation, sales order, delivery, invoice,
    payment, reconciled. Same for a purchase. Website pages answer 200.
11. Every app the customer pointed to installs on the target and passes its
    own tests and an upgrade with the customer's data.

14. What a person set up still works: automations, server and scheduled actions,
    filters, templates, reports, rules and own fields name nothing that is gone.

**Process:**
12. A production run with the test's recipe passes without the agent.

**The test set (before v1 ships):**
- A demo database per start version (16, 17, 18) with sales, purchase,
  stock, accounting, project, website and l10n_nl installed: all 12 checks
  pass, in a test that runs locally.
- Our own Pantalytics Odoo: all 12 pass, and the hosting agent imports it.
- One hop broken on purpose: the agent fixes it through the MCP tools and the
  job passes. Proof the loop works.

## 6. Open questions, with the default taken

1. **Who pays the AI?** Default: the chat in the tool runs on our key,
   within the per-job cap; a member's own Claude over MCP pays for itself.
2. **Price for the member?** Default: free while in beta, part of moving onto
   our hosting; the factory stays free and open.
3. **Copy-across route (API to API)?** Default: not in v1. It loses posted
   accounting, mail history and ids; only for what in-place cannot do.
4. **Where do servers run?** Default: Hetzner, the OpenTofu module our
   hosting already uses, project of its own so jobs cannot touch hosting.
5. **Own code nobody can port?** Default: the tool says so and the app can
   be left out; a Pantalytics consultant can port it as paid work, outside
   the tool.
6. **Enterprise?** Decided 2026-12-23: Enterprise in, Community out. No
   Enterprise code and no upgrade service of Odoo's is used (enterprise.md).

## 7. v1 build: goal and done

**Goal.** A Community 16, 17 or 18 backup zip (since 2026-12-23 also 19, without a
version hop: [spike](spikes/same_version.md)) goes in through the tool (six
screens) or the MCP tools, comes out as a 19.0 zip with a report, and the AI
proposes fixes that a person approves.

**Done when, with evidence:**
1. `pytest` passes: check, hop plan, module sorting, code sources, recipe,
   job store, API, MCP tools, agent loop (model mocked).
2. A real hop runs locally in Docker on a demo database (18.0 to 19.0, the
   official images and OpenUpgrade 19.0), with the quality checks that need
   no second server (1 to 8) in the report, and the zip comes out. Test log
   in the PR.
3. A broken hop (a fix the recipe needs) stops at `needs_fix`, the agent
   proposes the fix, a yes adds it to the recipe, and the rerun passes.
4. The six screens run against the API; screenshots at 1440 and 390 wide, and
   the lazy-user check on each.
5. ruff, 500 lines per file, no em dashes in user text, nothing private in
   the repository (public, AGPL).

**Changed from section 3.1 for v1:** one worker, two databases in one
PostgreSQL (the restored source as the reference, the copy that is upgraded)
instead of two servers. The old Odoo server is only needed for the
copy-across route, which is not in v1. Making the worker on Hetzner and the
forwarding in MCP Pro live in the platform repository, not here.

**Going live (decided by Rutger 2026-12-21):** one always-on server at
migrate.pantalytics.com, one job at a time, behind Pantalytics' Zitadel
(OIDC, same accounts as MCP Pro), deployed from the platform repository like
MCP Pro (branch claude/migrate-live there, staging first, prod after
Rutger's yes). The container is in this repository (Dockerfile,
docs/deploy.md). The worker server per job stays the later target.
