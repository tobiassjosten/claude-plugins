"""The frontmatter of a method file: flat `key: value` lines between `---`
fences at the top of the file, nothing nested.

The code plugin's own reader: a plugin never reaches into another's files, so
it does not borrow the work plugin's.
"""

import re

KEY = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*):(?:\s+(.*))?$")


def _scalar(raw):
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
        return raw[1:-1]
    return raw or None


def split(text):
    """(fields, body); fields is {} when the text has no frontmatter.

    Blank lines and `#` comments inside the fences are skipped. Raises
    ValueError on any other line that is not `key: value`, or on an opening
    fence that is never closed.
    """
    if not text.startswith("---\n"):
        return {}, text
    lines = text[4:].split("\n")
    for i, line in enumerate(lines):
        if line.rstrip() == "---":
            head, body = lines[:i], "\n".join(lines[i + 1:])
            break
    else:
        raise ValueError("frontmatter is never closed")
    fields = {}
    for line in head:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = KEY.match(line)
        if not match:
            raise ValueError(f"unsupported frontmatter line: {line!r}")
        fields[match.group(1)] = _scalar(match.group(2) or "")
    return fields, body
