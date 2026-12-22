# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import ast
import logging
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from markupsafe import Markup
from odoo import release
from odoo.exceptions import ValidationError
from odoo.fields import Domain
from odoo.tools.safe_eval import safe_eval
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


def _create_access(env, source, vals):
    """
    A rule that is no longer valid stops the migration: without it, more people would
    see more records than before.
    """
    try:
        env["ir.access"].with_context(tracking_disable=True).create(vals)
    except ValidationError as error:
        raise ValidationError(
            env._(
                "%(source)s cannot be converted to 20.0, correct or archive it in 19.0 "
                "first: %(error)s",
                source=source,
                error=error,
            )
        ) from error


def _one_term(env, rule, model_name):
    """
    The domain of a rule as Python code for a list that is one term, to put after a "|".
    The operators are counted in the code, as its values depend on the user
    """
    try:
        value = safe_eval(rule.domain or "[]", env["ir.access"]._eval_context())
        Domain(value).validate(env[model_name].sudo())
        tree = ast.parse(rule.domain or "[]", mode="eval").body
        if not isinstance(tree, ast.List):
            raise ValueError("not a list")
    except Exception as error:
        raise ValidationError(
            env._(
                "%(source)s cannot be combined with the other rules in 20.0, correct or "
                "archive it in 19.0 first: %(error)s",
                source=rule.id,
                error=error,
            )
        ) from error
    operators = [node.value for node in tree.elts if isinstance(node, ast.Constant)]
    binary = sum(operator in ("&", "|") for operator in operators)
    terms = len(tree.elts) - len(operators)
    if not terms:
        return "[(1, '=', 1)]"
    missing = ["&"] * (terms - 1 - binary)
    code = ast.unparse(tree)
    return f"{missing} + {code}" if missing else code


def _restrict_by_group_rules(env, converter, records):
    """
    In 19.0 the rules of a user's groups also limited what a module let the user do. In
    20.0 an access of a group only adds. So where a user made a rule for a group, a
    restriction says what 19.0 did: who has such a group gets the records of any of the
    rules of his groups, and nothing changes for others.
    """
    models = dict(env["ir.model"].search([]).mapped(lambda m: (m.id, m.model)))
    rules = {}  # by model and operation, the groups of every rule
    for record in records:
        if record.type != "ir.rule" or not record.group:
            continue
        for operation in record.operations:
            groups = rules.setdefault((record.model, operation), {})
            groups.setdefault(record.id, (record, set()))[1].add(record.group)
    restrictions = {}  # the operations with the same rules together
    for (model, operation), by_rule in rules.items():
        if any(
            rule.should_migrate and not converter.is_true_domain(rule.domain)
            for rule, _groups in by_rule.values()
        ):
            restrictions.setdefault((model, tuple(by_rule)), (by_rule, set()))[1].add(operation)
    for (model, _ids), (by_rule, operations) in restrictions.items():
        mine = [
            (rule, groups)
            for rule, groups in by_rule.values()
            if rule.should_migrate and not converter.is_true_domain(rule.domain)
        ]
        limited = sorted(set().union(*(groups for _rule, groups in mine)))
        terms = [
            f"({_one_term(env, rule, models[model])}"
            f" if set({sorted(groups)}) & set(user.all_group_ids.ids)"
            " else [(0, '=', 1)])"
            for rule, groups in by_rule.values()
        ]
        combined = " + ".join([str(["|"] * (len(terms) - 1)), *terms])
        _create_access(
            env,
            ", ".join(rule.id for rule, _groups in mine),
            {
                "name": f"{', '.join(rule.name for rule, _groups in mine)} (19.0)",
                "model_id": model,
                "operation": "".join(op for op in "crud" if op in operations),
                "domain": f"{combined} if set({limited}) & set(user.all_group_ids.ids) else []",
            },
        )


def _ir_access(env):
    """Convert the access rights and rules a user made; the modules brought their own"""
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
        _create_access(
            env,
            (access.from_rule or access.from_perm).id,
            {
                "name": access.name,
                "model_id": access.model,
                "group_id": access.group or False,
                "operation": "".join(op for op in "crud" if op in access.operations),
                "domain": access.domain or False,
            },
        )
    _restrict_by_group_rules(env, converter, records)
    _logger.info("Converted the user's own access rights to %s ir.access", len(accesses))


def _archived_access(env):
    """
    An access right of a module that a user archived stays archived. An archived rule does
    not: its successor may be what gives the access. Without the rule people saw more, so
    this is the safe side, but somebody has to look.
    """
    env.cr.execute(
        f"""
        SELECT legacy_xmlid FROM {openupgrade.get_legacy_name("ir_model_access")}
        WHERE NOT active AND legacy_xmlid IS NOT NULL ORDER BY id
        """
    )
    for (xmlid,) in env.cr.fetchall():
        access = env.ref(xmlid, raise_if_not_found=False)
        if access and access._name == "ir.access":
            access.active = False
        else:
            _logger.warning(
                "Access right %s was archived in 19.0 and has another name in 20.0: "
                "archive its successor by hand.",
                xmlid,
            )
    env.cr.execute(
        f"""
        SELECT legacy_xmlid FROM {openupgrade.get_legacy_name("ir_rule")}
        WHERE NOT active AND legacy_xmlid IS NOT NULL ORDER BY id
        """
    )
    for (xmlid,) in env.cr.fetchall():
        _logger.warning(
            "Rule %s was archived in 19.0. 20.0 has the module's own ir.access again, "
            "please check it by hand.",
            xmlid,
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
    is gone. A value 20.0 has no place for goes in the notes of the contact. Nothing of
    this goes in the chatter, nor what 20.0 computes from it (the Peppol endpoint).
    """
    env = env(context=dict(env.context, tracking_disable=True, mail_notrack=True))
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
        partner = env["res.partner"].browse(partner_id)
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
    env.flush_all()


@openupgrade.migrate()
def migrate(env, version):
    _ir_access(env)
    _archived_access(env)
    _res_partner(env)
