"""The methods a plugin directory holds, and the order they are injected in.

A method is `methods/<name>.md`. A variant is a method whose frontmatter names
another as its `base` (`base: ddd`); it is named `<base>-<qualifier>` and holds
only the difference, so injecting it means injecting its base first. The CLI
uses this module, and the hooks will too.
"""

import os
import re
from collections import namedtuple

from . import frontmatter

# Matched with fullmatch: `$` would also accept a trailing newline.
NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
NAME_RULE = "lower-case letters and digits, in words joined by '-'"

# The plugin's own methods: <plugin>/methods, two levels above this package.
DEFAULT_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))),
    "methods",
)

# base is None for a method that is no variant; fault is why the file cannot
# be used (a bad name, an unreadable file, bad frontmatter), else None.
Method = namedtuple("Method", "name base path fault")


def is_name(value):
    return isinstance(value, str) and NAME.fullmatch(value) is not None


def available(directory):
    """{name: Method} for every `<name>.md` file in `directory`, by name; {}
    when the directory is missing. Any other OSError from listing it is
    raised."""
    try:
        entries = os.listdir(directory)
    except (FileNotFoundError, NotADirectoryError):
        return {}
    found = {}
    for entry in entries:
        if not entry.endswith(".md"):
            continue
        name = entry[:-3]
        path = os.path.join(directory, entry)
        if not os.path.isfile(path):
            continue
        base, fault = None, None
        if not is_name(name):
            fault = f"its name is not {NAME_RULE}"
        else:
            try:
                with open(path, encoding="utf-8") as f:
                    text = f.read()
            except OSError as e:
                fault = f"cannot read {path}: {e.strerror}"
            except UnicodeDecodeError as e:
                fault = f"cannot read {path}: {e}"
            else:
                try:
                    base = frontmatter.split(text)[0].get("base")
                except ValueError as e:
                    fault = f"bad frontmatter in {path}: {e}"
        found[name] = Method(name, base, path, fault)
    # By name, not file name: "ddd-go.md" sorts before "ddd.md".
    return dict(sorted(found.items()))


def chain(name, catalog):
    """(names from the root base down to `name`, problem or None).

    The problem is the first reason the chain cannot be injected: an unknown
    method, an unusable file, a missing base, or a variant not named for its
    base. That last rule makes each base a strict prefix of its variant, so
    the chain always ends and needs no cycle check.
    """
    names, current = [], name
    while True:
        method = catalog.get(current)
        if method is None:
            if not names:
                return [], f"{name}: unknown method (code-methods list shows the methods)"
            return [], f"{names[-1]}: its base {current} is missing"
        if method.fault:
            return [], f"{current}: {method.fault}"
        names.append(current)
        if method.base is None:
            return list(reversed(names)), None
        if not current.startswith(method.base + "-"):
            return [], (f"{current}: names {method.base} as its base, so must "
                        f"be named {method.base}-<qualifier>")
        current = method.base


def problems(catalog, names=None):
    """Every reason one of `names` (default: every method in `catalog`) cannot
    be injected, one string each, in order and each once."""
    found = []
    for name in catalog if names is None else names:
        _, problem = chain(name, catalog)
        if problem and problem not in found:
            found.append(problem)
    return found


def resolve(names, catalog):
    """The Methods to inject for `names`, in order: each one's bases first,
    every file once. A name whose chain has a problem is left out; problems()
    says why."""
    order, seen = [], set()
    for name in names:
        links, problem = chain(name, catalog)
        if problem:
            continue
        for link in links:
            if link not in seen:
                seen.add(link)
                order.append(catalog[link])
    return order
