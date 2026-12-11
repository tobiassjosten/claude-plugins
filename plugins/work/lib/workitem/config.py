"""The project's binding to its work-item source: `.claude/work-item-source.json`.

Committed, so every worktree has it. It names the backend, the tracker's
coordinates, the tracker's names for the method's states, and the method's
tunables. Credentials never go here (see auth.py).

Validated by hand against the same rules as schema/work-item-source.schema.json,
because a plugin cannot install a JSON Schema library; a test keeps the two in
step.
"""

import json
import os
import re

from .model import ITEM_STATES, PROJECT_STATES, RESOLVED

PATH = os.path.join(".claude", "work-item-source.json")
VERSION = 1
# The setup /work:migrate brings a project to. A binding records the one it
# was last checked against (`setup`, 0 when absent), and session start suggests
# /work:migrate while it is behind. Raise it only when /work:migrate gains a
# check, so that a release which changes nothing it checks does not nag.
SETUP = 2

BACKENDS = ("linear", "jira", "github", "backlog", "todo", "files")
# Trackers whose state names are the team's own: the config must name them all.
# GitHub's only with a Projects board: without one its states are labels, with
# default names (see backends/github.py).
NAMED_STATES = ("linear", "jira", "github")
# Of those, the ones whose project statuses are named too. GitHub's projects
# are milestones, whose status the backend writes in fixed words.
NAMED_PROJECT_STATES = ("linear", "jira")

TOP_KEYS = {"$schema", "version", "setup", "backend", "states", "project_states", "method",
            "verification", *BACKENDS}

BACKEND_KEYS = {
    "linear": {"required": {"team"}, "optional": {"auth_env", "workspace"}},
    "jira": {"required": {"site", "project_key"},
             "optional": {"auth_env", "email_env", "epic_type"}},
    "github": {"required": {"owner", "repo"}, "optional": {"project", "prefix", "auth_env"}},
    "backlog": {"required": set(), "optional": {"dir"}},
    "todo": {"required": set(), "optional": {"path", "prefix"}},
    "files": {"required": set(), "optional": {"dir", "projects_dir", "prefix"}},
}

# Keys naming the environment variable a credential is read from. The binding
# is committed, so whoever writes it picks the variable; requiring the
# tracker's name in it keeps a binding from pointing the CLI at an unrelated
# secret such as AWS_SECRET_ACCESS_KEY.
CREDENTIAL_KEYS = ("auth_env", "email_env")
# Keys holding a whole number rather than a string: the GitHub project's number.
INTEGER_KEYS = {("github", "project")}
# Id prefixes held to the shape their backend parses ids with: upper-case
# letters and digits, starting with a letter, as in `GH-12`.
PREFIX_KEYS = {("github", "prefix")}


def credential_name_ok(backend, name):
    return bool(re.fullmatch(r"[A-Z][A-Z0-9_]*", name)) and backend.upper() in name


METHOD_DEFAULTS = {"timebox_days": 7, "labels": False, "report": False}

BACKEND_DEFAULTS = {
    "linear": {"auth_env": "LINEAR_API_KEY"},
    "jira": {"auth_env": "JIRA_API_TOKEN", "email_env": "JIRA_EMAIL", "epic_type": "Epic"},
    "github": {"prefix": "GH", "auth_env": "GITHUB_TOKEN"},
    "backlog": {"dir": "backlog"},
    "todo": {"path": "TODO.md", "prefix": "T"},
    "files": {"dir": "work", "prefix": "W"},
}


class Config:
    def __init__(self, data, tree):
        self.data = data
        self.tree = tree
        self.backend = data["backend"]
        block = dict(BACKEND_DEFAULTS.get(self.backend, {}))
        block.update(data.get(self.backend) or {})
        if self.backend == "files" and "projects_dir" not in block:
            block["projects_dir"] = os.path.join(block["dir"], "projects")
        self.options = block
        self.method = dict(METHOD_DEFAULTS, **(data.get("method") or {}))
        self.states = data.get("states") or {}
        self.project_states = data.get("project_states") or {}
        self.setup = data.get("setup", 0)

    def to_dict(self):
        out = dict(self.data)
        out[self.backend] = self.options
        out["method"] = self.method
        return out


def path_in(tree):
    return os.path.join(tree, PATH)


def exists(tree):
    return os.path.isfile(path_in(tree))


def read(tree):
    """The parsed file, raising ValueError (with a reason) when it is unusable."""
    try:
        with open(path_in(tree), encoding="utf-8") as f:
            data = json.load(f)
    except OSError as e:
        raise ValueError(f"cannot read {PATH}: {e.strerror}") from e
    except json.JSONDecodeError as e:
        raise ValueError(f"{PATH} is not valid JSON: {e}") from e
    if not isinstance(data, dict):
        raise ValueError(f"{PATH} must hold a JSON object")
    return data


def _check_state_map(name, value, states, required, errors):
    if value is None:
        if required:
            errors.append(f"{name}: required for this backend; map every one of {', '.join(states)}")
        return
    if not isinstance(value, dict):
        errors.append(f"{name}: must be an object")
        return
    for key, mapped in value.items():
        if key not in states:
            errors.append(f"{name}.{key}: not a method state (one of {', '.join(states)})")
        elif not isinstance(mapped, str) or not mapped.strip():
            errors.append(f"{name}.{key}: must be a non-empty string")
    if required:
        missing = [s for s in states if s not in value]
        if missing:
            errors.append(f"{name}: missing {', '.join(missing)}")


def _check_github_names(states, board, errors):
    """GitHub reads an open issue's state from its option or label name, so
    two open states sharing one would read back as one of them. A closed
    issue reads by its close reason, so done and canceled may share an option
    with each other, never with an open state.
    Without a board the label states are checked as the backend names them,
    defaults included."""
    from .backends.github import DEFAULT_LABELS, LABEL_STATES
    states = states if isinstance(states, dict) else {}
    named = {k: v for k, v in states.items() if isinstance(v, str) and v.strip()}
    if not board:
        named = dict(DEFAULT_LABELS, **{k: v for k, v in named.items() if k in LABEL_STATES})
    by_name = {}
    for state, name in named.items():
        by_name.setdefault(name.strip().casefold(), []).append(state)
    for name, shared in by_name.items():
        if len(shared) > 1 and not set(shared) <= set(RESOLVED):
            errors.append(f"states: {', '.join(shared)} all name {named[shared[0]]!r}; each state "
                          "needs a name of its own")


def validate(data):
    """Every problem with `data`, as readable strings; [] when it is valid."""
    errors = []
    for key in data:
        if key not in TOP_KEYS:
            errors.append(f"{key}: unknown key")
    if data.get("version") != VERSION:
        errors.append(f"version: must be {VERSION}")
    setup = data.get("setup", 0)
    if isinstance(setup, bool) or not isinstance(setup, int) or setup < 0:
        errors.append("setup: must be a whole number, 0 or more")
    backend = data.get("backend")
    if backend not in BACKENDS:
        errors.append(f"backend: must be one of {', '.join(BACKENDS)}")
        return errors

    for other in BACKENDS:
        if other != backend and other in data:
            errors.append(f"{other}: block for a backend other than the configured {backend}")

    block = data.get(backend)
    rules = BACKEND_KEYS[backend]
    if block is None:
        if rules["required"]:
            errors.append(f"{backend}: required, with {', '.join(sorted(rules['required']))}")
    elif not isinstance(block, dict):
        errors.append(f"{backend}: must be an object")
    else:
        for key in sorted(rules["required"] - set(block)):
            errors.append(f"{backend}.{key}: required")
        for key in block:
            if key not in rules["required"] | rules["optional"]:
                errors.append(f"{backend}.{key}: unknown key")
            elif (backend, key) in INTEGER_KEYS:
                if isinstance(block[key], bool) or not isinstance(block[key], int) or block[key] < 1:
                    errors.append(f"{backend}.{key}: must be a whole number, 1 or more")
            elif (backend, key) in PREFIX_KEYS and not (
                    isinstance(block[key], str) and re.fullmatch(r"[A-Z][A-Z0-9]*", block[key])):
                errors.append(f"{backend}.{key}: must be upper-case letters and digits, "
                              "starting with a letter, e.g. GH")
            elif not isinstance(block[key], str) or not block[key].strip():
                errors.append(f"{backend}.{key}: must be a non-empty string")
            elif key in CREDENTIAL_KEYS and not credential_name_ok(backend, block[key]):
                errors.append(f"{backend}.{key}: must be an upper-case variable name containing "
                              f"{backend.upper()}, e.g. {BACKEND_DEFAULTS[backend][key]}")

    named = backend in NAMED_STATES and not (
        backend == "github" and "project" not in (block if isinstance(block, dict) else {}))
    _check_state_map("states", data.get("states"), ITEM_STATES, named, errors)
    _check_state_map("project_states", data.get("project_states"), PROJECT_STATES,
                     backend in NAMED_PROJECT_STATES, errors)
    if backend == "github" and isinstance(block, dict):
        _check_github_names(data.get("states"), "project" in block, errors)

    method = data.get("method")
    if method is not None:
        if not isinstance(method, dict):
            errors.append("method: must be an object")
        else:
            for key in method:
                if key not in METHOD_DEFAULTS:
                    errors.append(f"method.{key}: unknown key")
            days = method.get("timebox_days", 7)
            if not isinstance(days, int) or isinstance(days, bool) or not 1 <= days <= 60:
                errors.append("method.timebox_days: must be a whole number of days, 1 to 60")
            for key in ("labels", "report"):
                if key in method and not isinstance(method[key], bool):
                    errors.append(f"method.{key}: must be true or false")

    verification = data.get("verification")
    if verification is not None and (not isinstance(verification, str) or not verification.strip()):
        errors.append("verification: must be a non-empty string naming where the project's verification set is defined")
    return errors


def load(tree):
    """The tree's Config; ValueError when missing or invalid."""
    if not exists(tree):
        raise FileNotFoundError(path_in(tree))
    data = read(tree)
    errors = validate(data)
    if errors:
        raise ValueError("; ".join(errors))
    return Config(data, tree)


def load_valid(tree):
    """The tree's Config, or None when it has no binding or an invalid one:
    what the hooks that stay silent without a valid binding ask."""
    if not exists(tree):
        return None
    try:
        return load(tree)
    except (ValueError, OSError):
        return None
