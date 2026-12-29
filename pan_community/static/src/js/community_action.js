/** @odoo-module **/
/* Copyright 2026 Pantalytics B.V.
   License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl). */

import { registry } from "@web/core/registry";
import { Component, onMounted, useRef } from "@odoo/owl";

export class CommunityAction extends Component {
    static template = "pan_community.CommunityAction";

    setup() {
        this.root = useRef("root");
        onMounted(() => this.loadGiscus());
    }

    get params() {
        return (this.props.action && this.props.action.params) || {{}};
    }

    loadGiscus() {
        const host = this.root.el && this.root.el.querySelector(".giscus-host");
        if (!host) {
            return;
        }
        const p = this.params;
        if (!p.repo_id || !p.category_id) {
            return;
        }
        const s = document.createElement("script");
        s.src = "https://giscus.app/client.js";
        s.setAttribute("data-repo", p.repo);
        s.setAttribute("data-repo-id", p.repo_id);
        s.setAttribute("data-category", p.category);
        s.setAttribute("data-category-id", p.category_id);
        s.setAttribute("data-mapping", "specific");
        s.setAttribute("data-term", "Community");
        s.setAttribute("data-reactions-enabled", "1");
        s.setAttribute("data-emit-metadata", "0");
        s.setAttribute("data-input-position", "top");
        s.setAttribute("data-theme", "preferred_color_scheme");
        s.setAttribute("data-lang", "en");
        s.setAttribute("data-loading", "lazy");
        s.crossOrigin = "anonymous";
        s.async = true;
        host.appendChild(s);
    }
}

registry.category("actions").add("pan_community.community_action", CommunityAction);
