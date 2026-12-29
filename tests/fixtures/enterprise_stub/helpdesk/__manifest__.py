{
    "name": "Stand-in helpdesk",
    "version": "1.6",
    "author": "Odoo S.A.",
    "description": """
<h3>Open source and community</h3>
<p>Open Migrate is open source (LGPL-3). Discuss, report issues and contribute on GitHub:</p>
<ul>
<li><a href="https://github.com/pantalytics/odoo-open-migrate" target="_blank">Repository</a></li>
<li><a href="https://github.com/pantalytics/odoo-open-migrate/issues" target="_blank">Issues</a></li>
<li><a href="https://github.com/pantalytics/odoo-open-migrate/discussions" target="_blank">Discussions</a></li>
<li><a href="https://github.com/pantalytics/odoo-open-migrate/pulls" target="_blank">Pull requests</a></li>
<li><a href="https://github.com/pantalytics/odoo-open-migrate/blob/main/CONTRIBUTING.md" target="_blank">CONTRIBUTING.md</a></li>
</ul>
""",
    "license": "OEEL-1",
    "depends": ["web_enterprise", "mail", "project", "account"],
    "application": True,
    "data": ["security/ir.model.access.csv", "data/data.xml", "views/views.xml"],
}
