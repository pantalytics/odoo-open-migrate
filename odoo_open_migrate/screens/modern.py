# After paths.py, in the same `odoo shell`. The customer's own views in the way the new version
# writes them: 18.0 calls a <tree> a <list>, and 17.0 took `attrs` and `states` out for an
# expression per attribute. Nothing is left out here; what cannot be written so stays as it is,
# and views.py says what then.
from lxml import etree

MODIFIERS = ("invisible", "readonly", "required", "column_invisible")


class NotSimple(Exception):
    """A condition this does not know how to write as an expression."""


def leaf(node):
    """One ('field', 'operator', value) of a domain as an expression."""
    if not isinstance(node, ast.Tuple | ast.List) or len(node.elts) != 3:
        raise NotSimple
    name, operator, value = node.elts
    if not all(isinstance(n, ast.Constant) for n in (name, operator)):
        raise NotSimple
    name, operator, text = name.value, operator.value, ast.unparse(value)
    if not isinstance(name, str):  # (1, '=', 1), always; (0, '=', 1), never
        return f"{name} {'==' if operator == '=' else operator} {text}"
    if isinstance(value, ast.List | ast.Tuple) and operator in ("=", "!="):
        operator = "in" if operator == "=" else "not in"
    if isinstance(value, ast.Constant) and operator in ("=", "==", "!=", "<>"):
        same = operator in ("=", "==")
        if value.value in (True, False, None) and not isinstance(value.value, int | float):
            return f"not {name}" if same else name
        if value.value is True or value.value is False:
            return name if value.value is same else f"not {name}"
    operators = {"=": "==", "==": "==", "<>": "!=", "!=": "!="}
    if operator not in (*operators, "in", "not in", "<", ">", "<=", ">="):
        raise NotSimple
    return f"{name} {operators.get(operator, operator)} {text}"


def expression(node):
    """A domain (or a plain value) as the expression 17.0 wants."""
    if not isinstance(node, ast.List | ast.Tuple):
        return ast.unparse(node)
    if not node.elts:
        return "True"

    def take(items):
        """One term from the front of a domain in prefix notation."""
        if not items:
            raise NotSimple
        first = items.pop(0)
        if isinstance(first, ast.Constant) and first.value in ("&", "|", "!"):
            if first.value == "!":
                return f"not ({take(items)})"
            word = "and" if first.value == "&" else "or"
            return f"({take(items)} {word} {take(items)})"
        return leaf(first)

    items, terms = list(node.elts), []
    while items:
        terms.append(take(items))
    return " and ".join(terms)


def conditions(text):
    """`attrs` as {attribute: expression}."""
    tree = ast.parse(text.strip(), mode="eval").body
    if not isinstance(tree, ast.Dict):
        raise NotSimple
    out = {}
    for key, value in zip(tree.keys, tree.values, strict=True):
        if not isinstance(key, ast.Constant) or key.value not in MODIFIERS:
            raise NotSimple
        out[key.value] = expression(value)
    return out


def by_state(text):
    states = [s.strip() for s in text.split(",") if s.strip()]
    return f"state not in {states!r}"


def put(node, name, text):
    old = (node.get(name) or "").strip()
    if old in ("1", "True", "true"):
        return
    node.set(name, text if old in ("", "0", "False", "false") else f"({old}) or ({text})")


def modern(root):
    """Rewrite in place; True when anything was."""
    before = etree.tostring(root)
    for node in root.iter():
        if not isinstance(node.tag, str):
            continue
        if node.tag == "tree":
            node.tag = "list"
        if node.get("expr"):
            node.set("expr", re.sub(r"(?<![\w@-])tree(?![\w-])", "list", node.get("expr")))
        try:
            if node.get("attrs") is not None:
                for name, text in conditions(node.get("attrs") or "{}").items():
                    put(node, name, text)
                del node.attrib["attrs"]
            if node.get("states") is not None:
                put(node, "invisible", by_state(node.get("states")))
                del node.attrib["states"]
        except (NotSimple, SyntaxError, ValueError):
            continue
    for node in [n for n in root.iter("attribute") if n.get("name") in ("attrs", "states")]:
        try:
            text = node.text or "{}"
            new = conditions(text) if node.get("name") == "attrs" else {"invisible": by_state(text)}
        except (NotSimple, SyntaxError, ValueError):
            continue
        parent, at = node.getparent(), node.getparent().index(node)
        for name, value in new.items():
            extra = etree.Element("attribute", name=name)
            extra.text = value
            parent.insert(at, extra)
        parent.remove(node)
    return etree.tostring(root) != before
