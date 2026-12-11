"""Cut a schema subset for the test suite's GraphQL checker out of a tracker's
published schema. Shared by github_schema_subset.py and
linear_schema_subset.py, which name the root fields and types their backend
touches; run those, not this.

Descriptions and directives are dropped and every member is joined to one line,
which is all the checker reads. A type keeps the interfaces it implements, and
a union its members, so the checker can tell which inline fragments apply.
"""

import re
import sys


def strip(text):
    """`text` without descriptions and without directives."""
    text = re.sub(r'"""[\s\S]*?"""', "", text)
    text = re.sub(r'(?m)^\s*"(?:[^"\\]|\\.)*"\s*$', "", text)
    return re.sub(r'\s*@\w+\((?:[^()"]|"(?:[^"\\]|\\.)*")*\)|\s*@\w+\b(?! on )', "", text)


def blocks(text):
    """{name: (kind, header suffix, [member lines joined to one line each])};
    a union's suffix lists its members, and it has no member lines."""
    out = {}
    for m in re.finditer(r"(?m)^(type|input|enum|interface) (\w+)([^{]*)\{\n([\s\S]*?)^\}", text):
        kind, name, header, body = m.groups()
        implements = re.findall(r"\w+", header.split("implements", 1)[1]) if "implements" in header else []
        members, current = [], ""
        for line in body.splitlines():
            line = line.strip()
            if not line:
                continue
            current = f"{current} {line}".strip() if current else line
            if current.count("(") == current.count(")"):
                members.append(re.sub(r"\(\s+", "(", re.sub(r"\s+\)", ")", current)))
                current = ""
        suffix = f" implements {' & '.join(implements)}" if implements else ""
        out[name] = (kind, suffix, members)
    for m in re.finditer(r"(?m)^union (\w+)\s*=[ \t]*([^\n]*(?:\n[ \t]*\|[^\n]*)*)", text):
        out[m.group(1)] = ("union", " = " + " | ".join(re.findall(r"\w+", m.group(2))), None)
    return out


def cut(text, root_fields, types, header):
    """The subset of the schema `text`: the `header` comment lines, its
    scalars, then Query and Mutation narrowed to `root_fields` and every type
    in `types`, in that order. Exits naming the first type `text` lacks."""
    text = strip(text)
    found = blocks(text)
    lines = [*header, ""]
    lines += [f"scalar {s}" for s in re.findall(r"(?m)^scalar (\w+)", text)]
    for name in ["Query", "Mutation", *types]:
        if name not in found:
            sys.exit(f"{name} is not in the schema")
        kind, suffix, members = found[name]
        if kind == "union":
            lines += ["", f"union {name}{suffix}"]
            continue
        if name in root_fields:
            members = [m for m in members if re.match(r"\w+", m).group() in root_fields[name]]
        lines += ["", f"{kind} {name}{suffix} {{", *(f"  {m}" for m in members), "}"]
    return "\n".join(lines) + "\n"


def main(path, root_fields, types, header, out):
    """Read the published schema at `path` and write its subset to `out`."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    with open(out, "w", encoding="utf-8") as f:
        f.write(cut(text, root_fields, types, header))
