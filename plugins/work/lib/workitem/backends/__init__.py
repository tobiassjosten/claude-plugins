"""Pick the backend a project's config names."""

from ..errors import Unsupported

PLANNED = {
    "linear": "the Linear backend is planned for the next release of the work plugin",
    "jira": "the Jira backend is planned for a later release of the work plugin",
    "backlog": "the Backlog.md backend is planned for a later release of the work plugin",
}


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
