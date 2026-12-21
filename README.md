# odoo-open-migrate

Moves an Odoo database to a newer Odoo version, from the backup zip Odoo itself makes.
You drop the zip; it checks what can come along, asks for the new code of apps that are not Odoo's, upgrades one version at a time with OCA OpenUpgrade, and hands back a zip for the new version with a report that compares old and new.
When a step fails, an AI proposes a fix; it runs only after you say yes.
The database keeps its edition. This first version upgrades Community 16, 17 and 18 to 19.
It runs on a throwaway server per job. Licence: AGPL-3.0.
Sign-in is any OpenID Connect provider (`OOM_OIDC_*`, see [API.md](API.md)); without one it serves localhost only.

```bash
pip install -e .
python -m odoo_open_migrate check <backup.zip>
python -m odoo_open_migrate serve --fake   # the tool's screens, with a pretend runner
```
