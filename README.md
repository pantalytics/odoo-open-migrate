# odoo-open-migrate

Moves an Odoo database to a newer Odoo version, from the backup zip Odoo itself makes.
You give it the zip; it checks what can come along, upgrades the database one version at a time, and hands back a zip for the new version.
Community databases are upgraded with OCA OpenUpgrade; Enterprise databases go through Odoo's own upgrade service with the customer's subscription.
The database keeps its edition: Community stays Community, Enterprise stays Enterprise.
It runs on a throwaway server per job and talks to nothing but the links it is given. Licence: AGPL-3.0.
