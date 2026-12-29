# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Community Discussions",
    "summary": "Community page in Odoo showing this app's GitHub Discussions",
    "version": "19.0.1.0.0",
    "category": "Productivity",
    "author": "Pantalytics B.V.",
    "website": "https://github.com/pantalytics/odoo-open-migrate",
    "license": "LGPL-3",
    "depends": ["helpdesk"],
    "data": [
        "views/community_views.xml",
    ],
    "assets": {
        "web.assets_backend": ["pan_community/static/src/js/community_action.js"],
    },
    "installable": True,
    "auto_install": True,
}
