# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import logging
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from markupsafe import Markup
from odoo import SUPERUSER_ID, release
from odoo.exceptions import ValidationError
from openupgradelib import openupgrade

_logger = logging.getLogger(__name__)


def _odoo_converter():
    """
    Odoo's own conversion of access rights and rules, as it ran it on its modules
    (`odoo-bin upgrade_code`). The file name is no module name, hence the loader
    """
    path = Path(release.__file__).parent / "upgrade_code" / "19.4-00-ir-access.py"
    spec = spec_from_file_location("openupgrade_ir_access_converter", path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _legacy_records(env, converter):
    """The active access rights and rules of 19.0, the user's own marked to migrate"""
    everyone = env.ref("base.group_everyone").id
    groups = set(env["res.groups"].with_context(active_test=False).search([]).ids)
    models = dict(env["ir.model"].search([]).mapped(lambda m: (m.id, m.model)))
    perms = {"c": "perm_create", "r": "perm_read", "u": "perm_write", "d": "perm_unlink"}
    records = []
    for table, model, domain in (
        ("ir_model_access", "ir.model.access", "NULL"),
        ("ir_rule", "ir.rule", "domain_force"),
    ):
        env.cr.execute(
            f"""
            SELECT id, name, model_id, {domain} AS domain, legacy_group_ids,
                legacy_custom, {", ".join(perms.values())}
            FROM {openupgrade.get_legacy_name(table)}
            WHERE active ORDER BY id
            """
        )
        for row in env.cr.dictfetchall():
            if row["model_id"] not in models:
                continue  # the model is gone
            operations = {op for op, column in perms.items() if row[column]}
            group_ids = [g for g in row["legacy_group_ids"] if g in groups]
            if (row["legacy_group_ids"] and not group_ids) or not operations:
                continue  # it was for groups that are gone, or for nothing
            if not group_ids:
                # A permission is for everyone; a rule restricts everyone
                group_ids = [everyone if model == "ir.model.access" else None]
            for group_id in group_ids:
                records.append(
                    converter.Access(
                        id=f"{model},{row['id']}",
                        name=row["name"] or f"{model},{row['id']}",
                        model=row["model_id"],
                        group=group_id,
                        operations=operations,
                        domain=(row["domain"] or "").strip(),
                        type=model,
                        should_migrate=row["legacy_custom"],
                    )
                )
    return records


def _ir_access(env):
    """
    Convert the access rights and rules a user made; the modules brought their own.
    A rule that is no longer valid stops the migration: without it, more people would
    see more records than before.
    """
    converter = _odoo_converter()
    records = _legacy_records(env, converter)
    if not any(record.should_migrate for record in records):
        return
    user_types = tuple(
        env.ref(f"base.{name}").id
        for name in ("group_everyone", "group_user", "group_portal", "group_public")
    )
    definitions = env["res.groups"]._get_group_definitions()
    accesses = converter.convert(records, definitions, user_types)
    accesses = converter.remove_redundant(accesses, definitions)
    for access in accesses:
        source = access.from_rule or access.from_perm
        try:
            env["ir.access"].create(
                {
                    "name": access.name,
                    "model_id": access.model,
                    "group_id": access.group or False,
                    "operation": "".join(op for op in "crud" if op in access.operations),
                    "domain": access.domain or False,
                }
            )
        except ValidationError as error:
            raise ValidationError(
                env._(
                    "%(source)s cannot be converted to 20.0, correct or archive it in 19.0"
                    " first: %(error)s",
                    source=source.id,
                    error=error,
                )
            ) from error
    _logger.info("Converted the user's own access rights to %s ir.access", len(accesses))


def _report_changed_rules(env):
    """
    Rules of a module that a person changed (most are noupdate, so the change stayed)
    come back in 20.0 as the module has them. Name them, somebody has to look.
    """
    env.cr.execute(
        f"""
        SELECT id, active FROM {openupgrade.get_legacy_name("ir_rule")}
        WHERE NOT legacy_custom AND (write_uid <> %s OR NOT active) ORDER BY id
        """,
        [SUPERUSER_ID],
    )
    for rule_id, active in env.cr.fetchall():
        _logger.warning(
            "ir.rule %s of a module was %s by a user in 19.0. 20.0 has the module's own "
            "ir.access again, please check it by hand.",
            rule_id,
            "changed" if active else "archived",
        )


def _registry_identifier(env, country_code, value):
    """
    The identifier of 20.0 that the company registry of 19.0 was: the first one of the
    country that is a company's number and accepts the value
    """
    Partner = env["res.partner"]
    candidates = sorted(
        (metadata.get("sequence", 100), key)
        for key, metadata in Partner._get_all_additional_identifiers_metadata().items()
        if metadata.get("category") == "EN" and country_code in (metadata.get("countries") or ())
    )
    for _sequence, key in candidates:
        if Partner._validate_identifier(key, value)["valid"]:
            return key
    return None


def _res_partner(env):
    """
    company_registry is one of the additional identifiers now, by country. company_name
    is gone. A value 20.0 has no place for goes in the notes of the contact.
    """
    env.cr.execute(
        """
        SELECT rp.id, rc.code, NULLIF(TRIM(rp.company_registry), ''),
            CASE WHEN rp.parent_id IS NULL THEN NULLIF(TRIM(rp.company_name), '') END
        FROM res_partner rp LEFT JOIN res_country rc ON rc.id = rp.country_id
        WHERE TRIM(rp.company_registry) <> ''
            OR TRIM(rp.company_name) <> '' AND rp.parent_id IS NULL
        ORDER BY rp.id
        """
    )
    for partner_id, country_code, registry, company_name in env.cr.fetchall():
        partner = (
            env["res.partner"]
            .with_context(tracking_disable=True, mail_notrack=True)
            .browse(partner_id)
        )
        notes = []
        if registry:
            key = _registry_identifier(env, country_code, registry)
            identifiers = partner.additional_identifiers or {}
            if key and key not in identifiers:
                partner.additional_identifiers = {**identifiers, key: registry}
            elif not key:
                notes.append(f"Company ID: {registry}")
        if company_name:
            notes.append(f"Company: {company_name}")
        if notes:
            partner.comment = (partner.comment or Markup()) + Markup().join(
                Markup("<p>%s</p>") % note for note in notes
            )


@openupgrade.migrate()
def migrate(env, version):
    _ir_access(env)
    _report_changed_rules(env)
    _res_partner(env)
