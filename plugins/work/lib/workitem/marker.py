"""Read the per-tree task markers that bind a tree to its one work item, or
to ad hoc mode.

A marker sits at `$(git rev-parse --absolute-git-dir)/task.txt` as `KEY: value`
lines (SOURCE, ID, TITLE, BRANCH, …), written only by task-marker.sh. This module
only reads them: this tree's, and every tree's of the repository, because the
markers are the only claim on this machine that sources without a claim state
(TODO.md, per-task files) have.

It is advisory: it records what a tree believes it owns, while the tracker
stays the authority. It may narrow what a hook acts on, never widen it.
"""

import glob
import os

from . import gitutil
from .errors import MarkerUnreadable


def parse(text):
    fields = {}
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip():
            fields[key.strip().upper()] = value.strip()
    return fields


def _read(path):
    """The marker fields at `path`, {} when there is no marker. A marker that
    is there but cannot be read raises, because reading it as no claim would
    offer its item to another tree."""
    try:
        with open(path, encoding="utf-8") as f:
            return parse(f.read())
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as e:
        reason = e.strerror if isinstance(e, OSError) and e.strerror else str(e)
        raise MarkerUnreadable(
            f"task marker {path} cannot be read ({reason}). Leave it in place for the user to "
            "repair: deleting it drops that tree's claim.") from e


def in_git_dir(git_dir):
    """The marker fields in `git_dir`: {} when it holds no marker, None when a
    marker is there but cannot be read, so a caller can tell the two apart."""
    try:
        return _read(os.path.join(git_dir, "task.txt"))
    except MarkerUnreadable:
        return None


def all_trees(tree):
    """Every marker in the repository: a list of field dicts with a GIT_DIR key."""
    common = gitutil.common_dir(tree)
    if not common:
        return []
    paths = [os.path.join(common, "task.txt"), *sorted(glob.glob(os.path.join(common, "worktrees", "*", "task.txt")))]
    out = []
    for path in paths:
        fields = _read(path)
        if fields.get("ID"):
            out.append(dict(fields, GIT_DIR=os.path.dirname(path)))
    return out


# The SOURCE of a tree the user put in ad hoc mode with /work:adhoc: bound to
# a change with no work item behind it, so its ID names no item to claim.
ADHOC = "adhoc"


def is_adhoc(fields):
    return fields.get("SOURCE", "").lower() == ADHOC


def claimed_ids(tree):
    return {m["ID"] for m in all_trees(tree) if not is_adhoc(m)}
