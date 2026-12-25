# Runs in `odoo shell` (runner/screens.py puts these files behind each other): which models and
# fields a piece of code, a domain or a template names that this Odoo does not have. Nothing is
# run: the text is parsed, and names are followed from what the code is given (`record`, `env`).
import ast
import json
import re

cr = env.cr
KEEPS_MODEL = {
    "browse", "search", "exists", "sudo", "with_context", "with_company", "with_user", "with_env",
    "filtered", "filtered_domain", "sorted", "create", "copy", "ensure_one", "union", "concat",
}  # fmt: skip
DATE_PARTS = {
    "year_number", "quarter_number", "month_number", "iso_week_number", "day_of_week",
    "day_of_month", "day_of_year", "hour_number", "minute_number", "second_number",
}  # fmt: skip


def has(model, name):
    if model not in env or name in env[model]._fields:
        return True
    return hasattr(type(env[model]), name) or name in ("env", "ids", "_ids", "pool")


class Names(ast.NodeVisitor):
    """Follow `roots` ({name: model}) through code; what does not exist is in `missing`."""

    def __init__(self, roots):
        self.known, self.missing = dict(roots), []

    def miss(self, model, name=None):
        found = {"model": model, "field": name}
        if found not in self.missing:
            self.missing.append(found)

    def model_of(self, node):
        """The model a piece of code gives records of, or None when that cannot be known."""
        if isinstance(node, ast.Name):
            return self.known.get(node.id)
        if isinstance(node, ast.Subscript):
            if self.is_env(node.value) and isinstance(node.slice, ast.Constant):
                name = node.slice.value
                if isinstance(name, str) and name not in env:
                    self.miss(name)
                    return None
                return name if isinstance(name, str) else None
            model = self.model_of(node.value)
            if model and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
                return self.through(model, node.slice.value)
            return model
        if isinstance(node, ast.Attribute):
            model = self.model_of(node.value)
            return self.through(model, node.attr) if model else None
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            model = self.model_of(node.func.value)
            if model and node.func.attr in KEEPS_MODEL:
                return model
            if model and node.func.attr == "mapped" and node.args:
                path = node.args[0]
                if isinstance(path, ast.Constant) and isinstance(path.value, str):
                    return self.follow(model, path.value)
        if isinstance(node, ast.BinOp):
            return self.model_of(node.left)
        if isinstance(node, ast.BoolOp):
            return self.model_of(node.values[-1])
        return None

    def is_env(self, node):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            return node.func.id == "env"
        if isinstance(node, ast.Name):
            return node.id == "env"
        return isinstance(node, ast.Attribute) and node.attr == "env"

    def through(self, model, name):
        if not has(model, name):
            self.miss(model, name)
            return None
        field = env[model]._fields.get(name)
        return field.comodel_name if field is not None and field.relational else None

    def follow(self, model, path):
        """`partner_id.country_id.code` from `model`; the model it ends on."""
        for name in str(path).split("."):
            if not model or name in ("id", ".id"):
                return model
            field = env[model]._fields.get(name) if model in env else None
            if field is None:
                self.miss(model, name)
                return None
            if field.type in ("date", "datetime", "properties"):
                return None
            model = field.comodel_name if field.relational else None
        return model

    def bind(self, target, model):
        if isinstance(target, ast.Name):
            self.known.pop(target.id, None)
            if model:
                self.known[target.id] = model

    def visit_For(self, node):
        self.visit(node.iter)
        self.bind(node.target, self.model_of(node.iter))
        for part in [*node.body, *node.orelse]:
            self.visit(part)

    def visit_comp(self, node):
        for part in node.generators:
            self.visit(part.iter)
            self.bind(part.target, self.model_of(part.iter))
        self.generic_visit(node)

    visit_ListComp = visit_SetComp = visit_GeneratorExp = visit_DictComp = visit_comp

    def visit_Assign(self, node):
        self.visit(node.value)
        for target in node.targets:
            if not isinstance(target, ast.Name):
                self.visit(target)
            self.bind(target, self.model_of(node.value))

    def visit_Attribute(self, node):
        self.model_of(node)
        self.generic_visit(node)

    visit_Subscript = visit_Attribute

    def visit_Call(self, node):
        if isinstance(node.func, ast.Attribute):
            model, name = self.model_of(node.func.value), node.func.attr
            if model and node.args:
                self.arguments(model, name, node.args[0])
        self.generic_visit(node)

    def arguments(self, model, name, first):
        if isinstance(first, ast.Lambda) and first.args.args:
            self.bind(first.args.args[0], None)
            self.known[first.args.args[0].arg] = model
        elif name in ("write", "create", "update") and isinstance(first, ast.Dict):
            keys = [k.value for k in first.keys if isinstance(k, ast.Constant)]
            for key in keys:
                if isinstance(key, str) and key not in env[model]._fields:
                    self.miss(model, key)
        elif name in ("mapped", "filtered", "sorted", "read") and isinstance(first, ast.Constant):
            if isinstance(first.value, str):
                self.follow(model, first.value.split(" ")[0])
        elif name.startswith("search") or name in ("filtered_domain", "read_group", "_read_group"):
            self.domain(model, first)

    def domain(self, model, node):
        """The first of each three in a domain is a path from `model`."""
        if not isinstance(node, ast.List | ast.Tuple | ast.BinOp):
            return
        parts = [node.left, node.right] if isinstance(node, ast.BinOp) else node.elts
        for part in parts:
            if isinstance(part, ast.Tuple | ast.List) and len(part.elts) == 3:
                left, operator, right = part.elts
                if isinstance(left, ast.Constant) and isinstance(left.value, str):
                    end = self.follow(model, left.value)
                    if isinstance(operator, ast.Constant) and operator.value in ("any", "not any"):
                        self.domain(end, right)
                    continue
            self.domain(model, part)


def in_code(text, roots):
    """What the Python in `text` names that does not exist; None when it does not parse."""
    names = Names(roots)
    try:
        tree = ast.parse((text or "").strip())
    except (SyntaxError, ValueError):
        return None
    names.visit(tree)
    return names.missing


def in_domain(text, model):
    if not text or not str(text).strip():
        return []
    names = Names({})
    try:
        names.domain(model, ast.parse(str(text).strip(), mode="eval").body)
    except (SyntaxError, ValueError):
        return []
    return names.missing


def in_context(text, model):
    """The fields a saved filter groups by or measures."""
    names = Names({})
    try:
        found = ast.literal_eval(str(text or "{}").strip())
    except (SyntaxError, ValueError):
        return []
    keys = ("group_by", "pivot_measures", "pivot_row_groupby", "pivot_column_groupby")
    paths = []
    for key in keys if isinstance(found, dict) else ():
        value = found.get(key) or []
        paths += [value] if isinstance(value, str) else value
    measure = found.get("graph_measure") if isinstance(found, dict) else None
    paths += [measure, *(found.get("graph_groupbys") or [])] if measure else []
    for path in paths:
        if isinstance(path, str) and path not in ("__count", "__count__"):
            names.follow(model, path.split(":")[0])
    return names.missing


EXPRESSION = re.compile(r"^t-(out|esc|raw|field|if|elif|foreach|value|options|att-.+|att)$")
FORMAT = re.compile(r"\{\{(.+?)\}\}|#\{(.+?)\}", re.S)


def in_template(root, roots):
    """What the expressions in a template (parsed) name that does not exist."""
    missing, known = [], dict(roots)

    def expression(text):
        names = Names(known)
        try:
            tree = ast.parse(text.strip(), mode="eval")
        except (SyntaxError, ValueError):
            return None
        names.visit(tree)
        missing.extend(m for m in names.missing if m not in missing)
        return names.model_of(tree.body)

    def walk(node):
        model = None
        for name, text in node.attrib.items():
            if EXPRESSION.match(name):
                found = expression(text)
                if name in ("t-foreach", "t-value"):
                    model = found
            elif "{{" in text or "#{" in text:
                for a, b in FORMAT.findall(text):
                    expression(a or b)
        bound = node.get("t-as") or node.get("t-set")
        if bound:
            known.pop(bound, None)
            if model:
                known[bound] = model
        for child in node:
            if isinstance(child.tag, str):
                walk(child)

    walk(root)
    return missing


def in_text(text, roots):
    """The same for a line with {{ object.name }} in it."""
    missing = []
    for a, b in FORMAT.findall(text or ""):
        missing += [m for m in in_code(a or b, roots) or [] if m not in missing]
    return missing
