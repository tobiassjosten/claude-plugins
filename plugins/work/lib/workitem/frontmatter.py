"""The small YAML subset the file backend's frontmatter uses.

`key: value` scalars and flow lists (`key: ["a", "b"]`), nothing nested. Values
are written as JSON where they need quoting, which YAML reads the same way, so
the files stay valid YAML for any other tool while needing no YAML library here.
"""

import json
import re

KEY = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*):(?:\s+(.*))?$")
PLAIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._/@+-]*$")


def _scalar(raw):
    raw = raw.strip()
    if raw == "" or raw in ("~", "null"):
        return None
    if raw in ("true", "false"):
        return raw == "true"
    if raw.startswith('"'):
        return json.loads(raw)
    if raw.startswith("'") and raw.endswith("'") and len(raw) >= 2:
        return raw[1:-1].replace("''", "'")
    if re.fullmatch(r"-?[0-9]+", raw):
        return int(raw)
    return raw


def _list(raw):
    try:
        value = json.loads(raw)
        if isinstance(value, list):
            return value
    except json.JSONDecodeError:
        pass
    inner = raw.strip()[1:-1].strip()
    return [_scalar(part) for part in inner.split(",")] if inner else []


def split(text):
    """(fields dict, body) — fields empty when the text has no frontmatter."""
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---", 3)
    if end == -1:
        return {}, text
    head = text[4:end]
    rest = text[end + 4:]
    body = rest[1:] if rest.startswith("\n") else rest
    fields = {}
    for line in head.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = KEY.match(line)
        if not match:
            raise ValueError(f"unsupported frontmatter line: {line!r}")
        key, raw = match.group(1), match.group(2) or ""
        fields[key] = _list(raw) if raw.strip().startswith("[") else _scalar(raw)
    return fields, body


def _dump_value(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, list):
        return json.dumps(value, ensure_ascii=False)
    value = str(value)
    if PLAIN.match(value) and value not in ("true", "false", "null") and not re.fullmatch(r"-?[0-9]+", value):
        return value
    return json.dumps(value, ensure_ascii=False)


def join(fields, body):
    """The text of a file with `fields` as frontmatter above `body`."""
    head = "".join(
        f"{key}: {_dump_value(value)}".rstrip() + "\n"
        for key, value in fields.items()
        if value is not None and value != []
    )
    return "---\n" + head + "---\n" + body
