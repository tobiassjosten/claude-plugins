"""Read the per-tree task markers that bind a tree to its one work item, or
to ad hoc mode.

A marker sits at `$(git rev-parse --absolute-git-dir)/task.txt` as `KEY: value`
lines (SOURCE, ID, TITLE, BRANCH, …), written only by task-marker. This module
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
    r"""The `KEY: value` fields of a marker's text. Lines split on \n alone, as
    task-marker's sed reads them: str.splitlines() also breaks on \v, \f,
    \x1c-\x1e, \x85, U+2028 and U+2029, which would let a tracker title
    holding one read back as fields of its own."""
    fields = {}
    for line in text.split("\n"):
        line = line[:-1] if line.endswith("\r") else line
        key, sep, value = line.partition(":")
        if sep and key.strip():
            fields[key.strip().upper()] = value.strip()
    return fields


def _read(path):
    """The marker fields at `path`, {} when there is no marker. A marker that
    is there but cannot be read raises, because reading it as no claim would
    offer its item to another tree."""
    try:
        # newline="": the text as written, for parse to split as sed does.
        with open(path, encoding="utf-8", newline="") as f:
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


# The key all_trees adds to the main checkout's marker: its work tree, which
# only git can tell (a separate git dir is not inside the tree it serves).
MAIN_TREE = "MAIN_TREE"


def all_trees(tree):
    """Every marker in the repository: a list of field dicts with a GIT_DIR key,
    and MAIN_TREE on the main checkout's."""
    common = gitutil.common_dir(tree)
    if not common:
        return []
    paths = [os.path.join(common, "task.txt"), *sorted(glob.glob(os.path.join(common, "worktrees", "*", "task.txt")))]
    out = []
    for path in paths:
        fields = _read(path)
        if fields.get("ID"):
            entry = dict(fields, GIT_DIR=os.path.dirname(path))
            # Only git names a tree: a MAIN_TREE written into a linked
            # tree's file is dropped, as GIT_DIR is overridden.
            entry.pop(MAIN_TREE, None)
            if entry["GIT_DIR"] == common:
                entry[MAIN_TREE] = gitutil.main_tree(tree)
            out.append(entry)
    return out


# The SOURCE of a tree the user put in ad hoc mode with /work:adhoc: bound to
# a change with no work item behind it, so its ID names no item to claim.
ADHOC = "adhoc"


def is_adhoc(fields):
    return fields.get("SOURCE", "").lower() == ADHOC


def backs(fields):
    """True when a tree's marker backs edits there: it names an item, or puts
    the tree in ad hoc mode. A marker with neither backs nothing."""
    return bool(fields.get("ID")) or is_adhoc(fields)


def tree_of(fields):
    """The work tree a marker from `all_trees` belongs to, or None when that
    cannot be told (a linked tree whose gitdir file is unreadable or empty)."""
    if MAIN_TREE in fields:
        return fields[MAIN_TREE] or None
    git_dir = fields.get("GIT_DIR", "")
    try:
        with open(os.path.join(git_dir, "gitdir"), encoding="utf-8") as f:
            target = f.read().strip()
    except (OSError, UnicodeDecodeError):
        return None
    if not target:
        return None
    # Relative to the admin directory under worktree.useRelativePaths.
    target = os.path.normpath(os.path.join(git_dir, target))
    if os.path.basename(target) == ".git":
        target = os.path.dirname(target)
    return target


def gone(fields):
    """True when the marker belongs to a tree whose directory is gone: its
    admin directory and marker linger until `git worktree prune`, but it claims
    nothing any more (the `!` rows of `task-marker list`). A tree that cannot
    be located is counted as present, so its claim holds."""
    tree = tree_of(fields)
    return tree is not None and not os.path.isdir(tree)


def claimed_ids(tree):
    """Every ID a tree's marker claims: not ad hoc trees', and not gone trees'."""
    return {m["ID"] for m in all_trees(tree) if not is_adhoc(m) and not gone(m)}
