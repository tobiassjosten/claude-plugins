"""Pick the backend a project's config names."""

import re

from ..errors import Unsupported
from .base import DEFAULT_ID_PATTERN

PLANNED = {
    "jira": "the Jira backend is planned for a later release of the work plugin",
    "backlog": "the Backlog.md backend is planned for a later release of the work plugin",
}


def narrowed(pattern, bound=""):
    """`pattern`, or, where that is the bare ABC-123 shape — which also matches
    headings like UTF-8 — and `bound`, the item a tree is bound to, has that
    shape, a pattern for ids under `bound`'s key."""
    if pattern == DEFAULT_ID_PATTERN and re.match(DEFAULT_ID_PATTERN + "$", bound):
        return re.escape(bound.rsplit("-", 1)[0]) + r"-\d+"
    return pattern


def planned_shape(config, bound=""):
    """(needs_claim, id_pattern) for a backend not implemented yet: claiming,
    and ABC-123-shaped ids narrowed to Jira's project key, or else to the key
    of `bound`. Implementing a backend replaces this with its own answer."""
    if config.backend == "jira" and config.options.get("project_key"):
        return True, re.escape(config.options["project_key"]) + r"-\d+"
    return True, narrowed(DEFAULT_ID_PATTERN, bound)


def for_config(config):
    if config.backend == "todo":
        from .todo import TodoBackend
        return TodoBackend(config)
    if config.backend == "files":
        from .files import FilesBackend
        return FilesBackend(config)
    if config.backend == "linear":
        from .linear import LinearBackend
        return LinearBackend(config)
    if config.backend == "github":
        from .github import GithubBackend
        return GithubBackend(config)
    raise Unsupported(
        f"the {config.backend} backend is not implemented in this version of work-item",
        instead=PLANNED.get(config.backend, "") + "; use the tracker's own tools meanwhile",
    )
