"""A repository's declaration of its methods: .claude/code-methods.json.

The schema (schema/code-methods.schema.json) serves editors; the standard
library has no JSON Schema validator, so validate() checks its rules by hand.
"""

import json
import os
import stat

from . import methods as methodsmod

PATH = os.path.join(".claude", "code-methods.json")
VERSION = 1
KEYS = ("$schema", "version", "methods")
REQUIRED = ("version", "methods")
# A declaration is a few lines; anything larger is not one, and reading it
# whole would stall the hooks that share this reader.
MAX_BYTES = 64 * 1024


def path_in(root):
    return os.path.join(root, PATH)


def read(root):
    """The parsed declaration. Raises FileNotFoundError when there is none,
    ValueError (with the reason) when it is unusable: not a regular file, over
    MAX_BYTES, unreadable, not JSON, or not a JSON object."""
    path = path_in(root)
    try:
        info = os.stat(path)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"{PATH} is not a regular file")
        if info.st_size > MAX_BYTES:
            raise ValueError(f"{PATH} is over {MAX_BYTES} bytes")
        with open(path, "rb") as f:
            raw = f.read(MAX_BYTES + 1)
    except FileNotFoundError:
        raise
    except OSError as e:
        raise ValueError(f"cannot read {PATH}: {e.strerror}") from e
    if len(raw) > MAX_BYTES:
        raise ValueError(f"{PATH} is over {MAX_BYTES} bytes")
    try:
        data = json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError as e:
        raise ValueError(f"cannot read {PATH}: {e}") from e
    except json.JSONDecodeError as e:
        raise ValueError(f"{PATH} is not valid JSON: {e}") from e
    if not isinstance(data, dict):
        raise ValueError(f"{PATH} must hold a JSON object")
    return data


def names(data):
    """The declared names that are strings, in order, each once — what the
    hooks will resolve even when validate() found problems elsewhere."""
    listed = data.get("methods")
    if not isinstance(listed, list):
        return []
    return list(dict.fromkeys(n for n in listed if isinstance(n, str)))


def validate(data, catalog):
    """Every problem with `data` against the schema and `catalog`, as readable
    strings; [] when it is valid. Text from the file is quoted with
    json.dumps, so a control character in it reaches a terminal escaped."""
    errors = [f"{json.dumps(key)}: unknown key" for key in data if key not in KEYS]
    if "$schema" in data and not isinstance(data["$schema"], str):
        errors.append("$schema: must be a string")
    missing = [key for key in REQUIRED if key not in data]
    errors.extend(f"{key}: required" for key in missing)
    version = data.get("version")
    if "version" not in missing and (isinstance(version, bool) or version != VERSION):
        errors.append(f"version: must be {VERSION}")
    if "methods" in missing:
        return errors
    listed = data["methods"]
    if not isinstance(listed, list):
        errors.append("methods: must be a list of method names")
        return errors
    seen = set()
    for i, name in enumerate(listed):
        if not methodsmod.is_name(name):
            errors.append(f"methods[{i}]: {json.dumps(name)} is not a method "
                          f"name ({methodsmod.NAME_RULE})")
        elif name in seen:
            errors.append(f"methods[{i}]: {json.dumps(name)} is listed twice")
        else:
            seen.add(name)
    valid = [n for n in names(data) if methodsmod.is_name(n)]
    errors.extend(methodsmod.problems(catalog, valid))
    return errors
