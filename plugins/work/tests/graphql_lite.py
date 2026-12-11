"""Just enough GraphQL to keep the backends honest without their trackers.

Parses the subset of the query language the backends write — named operations,
variables, nested fields with arguments, inline fragments on a union's or an
interface's types, no aliases, named fragments or directives — checks an
operation and its variables against a schema subset (Linear's in
fixtures/linear-schema.graphql by default, GitHub's in
fixtures/github-schema.graphql), and projects a fake's answer onto exactly the
fields the operation selected, so a backend reading a field it never asked for
fails here as it would against the tracker. Imported, never collected.
"""

import os
import re

SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "linear-schema.graphql")

TOKEN = re.compile(r'\s+|,|#[^\n]*|(?P<str>"(?:[^"\\]|\\.)*")|(?P<num>-?\d+(?:\.\d+)?)'
                   r'|(?P<name>[_A-Za-z]\w*)|(?P<punct>\.\.\.|[{}()\[\]:!$=])')

SCALARS = {"String": str, "ID": str, "Int": int, "Float": (int, float), "Boolean": bool,
           "DateTime": str, "TimelessDate": str, "UUID": str}


class Var:
    def __init__(self, name):
        self.name = name


class Enum:
    def __init__(self, name):
        self.name = name


class Str(str):
    """A string literal written in the query, which GraphQL never reads as an
    enum value, unlike a string passed in a variable."""


class Field:
    def __init__(self, name, args, selections):
        self.name, self.args, self.selections = name, args, selections


class Fragment:
    """An inline fragment, `... on Type { … }`: its selections apply only
    where the value is of `on`, or of a type implementing it."""

    def __init__(self, on, selections):
        self.on, self.selections = on, selections


class Operation:
    def __init__(self, kind, name, variables, selections):
        self.kind, self.name, self.variables, self.selections = kind, name, variables, selections


# -- the query language --------------------------------------------------------

def tokens(text):
    out, pos = [], 0
    while pos < len(text):
        m = TOKEN.match(text, pos)
        if not m:
            raise SyntaxError(f"unexpected {text[pos:pos + 20]!r}")
        pos = m.end()
        for kind in ("str", "num", "name", "punct"):
            if m.group(kind) is not None:
                out.append((kind, m.group(kind)))
    return out


class Parser:
    def __init__(self, text):
        self.toks, self.i = tokens(text), 0

    def peek(self):
        return self.toks[self.i][1] if self.i < len(self.toks) else None

    def token(self):
        if self.i >= len(self.toks):
            raise SyntaxError("unexpected end of the operation")
        return self.toks[self.i]

    def take(self, expected=None):
        kind, value = self.token()
        if expected is not None and value != expected:
            raise SyntaxError(f"expected {expected!r}, found {value!r}")
        self.i += 1
        return value

    def operation(self):
        kind = self.take()
        if kind not in ("query", "mutation"):
            raise SyntaxError(f"not an operation: {kind}")
        name = self.take()
        variables = {}
        if self.peek() == "(":
            self.take("(")
            while self.peek() != ")":
                self.take("$")
                var = self.take()
                self.take(":")
                variables[var] = self.type_ref()
            self.take(")")
        selections = self.selections()
        if self.i != len(self.toks):
            raise SyntaxError("text after the operation")
        return Operation(kind, name, variables, selections)

    def type_ref(self):
        if self.peek() == "[":
            self.take("[")
            inner = self.type_ref()
            self.take("]")
            out = f"[{inner}]"
        else:
            out = self.take()
        if self.peek() == "!":
            self.take("!")
            out += "!"
        return out

    def selections(self):
        self.take("{")
        out = []
        while self.peek() != "}":
            if self.peek() == "...":
                self.take("...")
                self.take("on")
                on = self.take()
                out.append(Fragment(on, self.selections()))
                continue
            name = self.take()
            args = {}
            if self.peek() == "(":
                self.take("(")
                while self.peek() != ")":
                    arg = self.take()
                    self.take(":")
                    args[arg] = self.value()
                self.take(")")
            nested = self.selections() if self.peek() == "{" else []
            out.append(Field(name, args, nested))
        self.take("}")
        return out

    def value(self):
        kind, value = self.token()
        if value == "$":
            self.take()
            return Var(self.take())
        if value == "{":
            self.take()
            out = {}
            while self.peek() != "}":
                key = self.take()
                self.take(":")
                out[key] = self.value()
            self.take("}")
            return out
        if value == "[":
            self.take()
            out = []
            while self.peek() != "]":
                out.append(self.value())
            self.take("]")
            return out
        self.take()
        if kind == "str":
            return Str(value[1:-1])
        if kind == "num":
            return float(value) if "." in value else int(value)
        return {"true": True, "false": False, "null": None}.get(value, Enum(value))


def parse(text):
    return Parser(text).operation()


# -- the schema ----------------------------------------------------------------

class Schema:
    """{type name: (kind, {member: (type, {arg: type})})} from the subset,
    with the interfaces each type implements and each union's members."""

    def __init__(self, path=SCHEMA_PATH):
        self.types, self.scalars = {}, set(SCALARS)
        self.implements, self.unions = {}, {}
        current = None
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.rstrip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("scalar "):
                    self.scalars.add(line.split()[1])
                elif line.startswith("union "):
                    name, members = line[len("union "):].split(" = ", 1)
                    self.unions[name] = set(members.split(" | "))
                    self.types[name] = ("union", {})
                elif line.endswith("{"):
                    kind, name = line.split()[:2]
                    current = (kind, {})
                    self.types[name] = current
                    if " implements " in line:
                        self.implements[name] = set(re.findall(r"\w+", line.split(" implements ", 1)[1]))
                elif line == "}":
                    current = None
                elif current[0] == "enum":
                    current[1][line.strip()] = (None, {})
                else:
                    m = re.match(r"\s*(\w+)(?:\((.*)\))?: (\S+)( = \S+)?", line)
                    args = {name: optional(type_ref, default) for name, type_ref, default
                            in re.findall(r"(\w+): (\S+)( = \S+)?", m.group(2) or "")}
                    current[1][m.group(1)] = (optional(m.group(3), m.group(4)), args)

    def applies(self, on, type_name):
        """Whether a fragment on `on` applies to a value of type `type_name`."""
        return on == type_name or on in self.implements.get(type_name, ())

    def possible(self, abstract):
        """The object types a value of type `abstract` may be."""
        kind = self.types.get(abstract, ("",))[0]
        if kind == "union":
            return self.unions[abstract]
        if kind == "interface":
            return {name for name, ifaces in self.implements.items() if abstract in ifaces}
        return {abstract}


# Marks a type whose argument or input field has a default: it may be left out,
# and a nullable variable may fill it, but a null value is still refused, as a
# literal or through that variable.
DEFAULTED = "="


def optional(type_ref, default):
    return type_ref + DEFAULTED if default else type_ref


def named(type_ref):
    return type_ref.strip("[]!" + DEFAULTED)


def compatible(declared, wanted):
    """Whether a variable of type `declared` may fill an argument of type
    `wanted`: the same wrapping, and non-null wherever `wanted` is — except at
    a top level with a default."""
    if wanted.endswith(DEFAULTED):
        wanted = wanted[:-1].rstrip("!")
    if wanted.endswith("!"):
        if not declared.endswith("!"):
            return False
        wanted = wanted[:-1]
    if declared.endswith("!"):
        declared = declared[:-1]
    if wanted.startswith("["):
        return declared.startswith("[") and compatible(declared[1:-1], wanted[1:-1])
    return not declared.startswith("[") and declared == wanted


def _check_value(schema, value, type_ref, path, errors):
    type_ref = type_ref.rstrip(DEFAULTED)
    if value is None:
        if type_ref.endswith("!"):
            errors.append(f"{path}: null for {type_ref}")
        return
    inner = type_ref[:-1] if type_ref.endswith("!") else type_ref
    if inner.startswith("["):
        if not isinstance(value, list):
            errors.append(f"{path}: not a list for {type_ref}")
            return
        for i, entry in enumerate(value):
            _check_value(schema, entry, inner[1:-1], f"{path}[{i}]", errors)
        return
    if inner in schema.scalars:
        expected = SCALARS.get(inner)
        if expected and (not isinstance(value, expected) or
                         (inner != "Boolean" and isinstance(value, bool))):
            errors.append(f"{path}: {value!r} is not a {inner}")
        return
    if inner not in schema.types:
        errors.append(f"{path}: type {inner} is not in the schema subset")
        return
    kind, members = schema.types[inner]
    if kind == "enum":
        if isinstance(value, Str):
            errors.append(f"{path}: a quoted string for enum {inner}")
            return
        name = value.name if isinstance(value, Enum) else value
        if name not in members:
            errors.append(f"{path}: {name!r} is not a {inner}")
        return
    if not isinstance(value, dict):
        errors.append(f"{path}: not an object for {inner}")
        return
    for key, entry in value.items():
        if key not in members:
            errors.append(f"{path}.{key}: {inner} has no field {key}")
        else:
            _check_value(schema, entry, members[key][0], f"{path}.{key}", errors)
    for key, (type_ref_member, _) in members.items():
        if type_ref_member.endswith("!") and key not in value:
            errors.append(f"{path}.{key}: required by {inner}, missing")


def validate(schema, op, variables):
    """Every way `op` and `variables` disagree with the schema; [] if none."""
    errors, used = [], set()

    def walk(selections, type_name, path):
        if type_name not in schema.types:
            errors.append(f"{path}: type {type_name} is not in the schema subset")
            return
        members = schema.types[type_name][1]
        for field in selections:
            if isinstance(field, Fragment):
                here = f"{path}(... on {field.on})"
                if field.on not in schema.types:
                    errors.append(f"{here}: type {field.on} is not in the schema subset")
                elif not schema.possible(type_name) & schema.possible(field.on):
                    errors.append(f"{here}: {field.on} can never be a {type_name}")
                else:
                    walk(field.selections, field.on, here)
                continue
            here = f"{path}.{field.name}"
            if schema.types[type_name][0] == "union":
                errors.append(f"{here}: {type_name} is a union; select through a fragment")
                continue
            if field.name not in members:
                errors.append(f"{here}: {type_name} has no field {field.name}")
                continue
            type_ref, params = members[field.name]
            for arg, value in field.args.items():
                if arg not in params:
                    errors.append(f"{here}({arg}): no such argument")
                elif isinstance(value, Var):
                    used.add(value.name)
                    declared = op.variables.get(value.name)
                    if declared is None:
                        errors.append(f"{here}({arg}): ${value.name} is not declared")
                    elif not compatible(declared, params[arg]):
                        errors.append(f"{here}({arg}): ${value.name} is {declared}, "
                                      f"wants {params[arg].rstrip(DEFAULTED)}")
                    elif (params[arg].endswith("!" + DEFAULTED) and not declared.endswith("!")
                          and value.name in variables and variables[value.name] is None):
                        # A non-null variable's null is reported with the
                        # variables below; this is the case they cannot see.
                        errors.append(f"{here}({arg}): ${value.name} is null for "
                                      f"{params[arg].rstrip(DEFAULTED)}")
                else:
                    _check_value(schema, value, params[arg], f"{here}({arg})", errors)
            for arg, type_ref_arg in params.items():
                if type_ref_arg.endswith("!") and arg not in field.args:
                    errors.append(f"{here}: required argument {arg} missing")
            target = named(type_ref)
            leaf = target in schema.scalars or schema.types.get(target, ("",))[0] == "enum"
            if leaf and field.selections:
                errors.append(f"{here}: {target} has no fields to select")
            elif not leaf and not field.selections:
                errors.append(f"{here}: {target} needs a selection")
            elif not leaf:
                walk(field.selections, target, here)

    walk(op.selections, "Query" if op.kind == "query" else "Mutation", op.name)
    for name, type_ref in op.variables.items():
        if name not in used:
            errors.append(f"${name} is declared but unused")
        _check_value(schema, variables.get(name), type_ref, f"${name}", errors)
    for name in variables:
        if name not in op.variables:
            errors.append(f"${name} is passed but not declared")
    return errors


# -- answering -----------------------------------------------------------------

def _arg(value, variables):
    if isinstance(value, Var):
        return variables.get(value.name)
    if isinstance(value, Enum):
        return value.name
    if isinstance(value, dict):
        return {k: _arg(v, variables) for k, v in value.items()}
    if isinstance(value, list):
        return [_arg(v, variables) for v in value]
    return value


def execute(op, root, variables, schema=None):
    """The `data` of the answer: each selected field read from `root`, a dict
    whose values may be callables taking the field's arguments. A value of a
    union or interface type names its type in `__typename`, which decides the
    fragments that apply to it (by `schema`'s interfaces, when given)."""

    def project(value, selections):
        if not selections or value is None:
            return value
        if isinstance(value, list):
            return [project(v, selections) for v in value]
        out = {}
        for field in selections:
            if isinstance(field, Fragment):
                typename = value.get("__typename")
                assert typename, "a fake's value for an abstract type names its __typename"
                if field.on == typename or (schema and schema.applies(field.on, typename)):
                    out.update(project(value, field.selections))
                continue
            entry = value[field.name]
            if callable(entry):
                entry = entry({k: _arg(v, variables) for k, v in field.args.items()})
            out[field.name] = project(entry, field.selections)
        return out

    return project(root, op.selections)
