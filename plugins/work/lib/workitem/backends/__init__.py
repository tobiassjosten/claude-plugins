"""Pick the backend a project's config names."""

import re

from ..errors import Unsupported
from .base import DEFAULT_ID_PATTERN

PLANNED = {
    "linear": "the Linear backend is planned for the next release of the work plugin",
    "jira": "the Jira backend is planned for a later release of the work plugin",
    "backlog": "the Backlog.md backend is planned for a later release of the work plugin",
}

# A Linear team given by its key, which prefixes the team's issue ids.
KEY_RE = re.compile(r"^[A-Z][A-Z0-9]*$")


def planned_shape(config, bound=""):
    """(needs_claim, id_pattern) for a backend not implemented yet: claiming,
    and ABC-123-shaped ids narrowed to a key where one is known — Jira's
    project key, a Linear team given by its key, or else the key of `bound`,
    the item a tree is bound to. A bare ABC-123 pattern also matches headings
    like UTF-8. Implementing a backend replaces this with its own answer."""
    key = ""
    if config.backend == "jira":
        key = config.options.get("project_key", "")
    elif config.backend == "linear" and KEY_RE.match(config.options.get("team", "")):
        key = config.options["team"]
    if not key and re.match(DEFAULT_ID_PATTERN + "$", bound):
        key = bound.rsplit("-", 1)[0]
    return True, (re.escape(key) + r"-\d+") if key else DEFAULT_ID_PATTERN


def for_config(config):
    if config.backend == "todo":
        from .todo import TodoBackend
        return TodoBackend(config)
    if config.backend == "files":
        from .files import FilesBackend
        return FilesBackend(config)
    raise Unsupported(
        f"the {config.backend} backend is not implemented in this version of work-item",
        instead=PLANNED.get(config.backend, "") + "; use the tracker's own tools meanwhile",
    )
