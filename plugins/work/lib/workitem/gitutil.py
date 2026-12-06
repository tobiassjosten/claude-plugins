"""The git facts the CLI and hooks need: which tree, and which is the main
checkout.

Every call fails soft to "" — outside a repository the caller falls back on the
directory it was given. Ported from Lumus's .claude/hooks/worktree.py.
"""

import os
import subprocess


def _git(cwd, *args):
    try:
        out = subprocess.run(
            ["git", "-C", cwd, *args],
            capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def toplevel(cwd):
    return _git(cwd, "rev-parse", "--show-toplevel")


def git_dir(cwd):
    return _git(cwd, "rev-parse", "--path-format=absolute", "--absolute-git-dir")


def common_dir(cwd):
    return _git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")


def main_checkout(cwd):
    """The main checkout's root, or "" outside a repository."""
    common = common_dir(cwd)
    return os.path.dirname(common) if common else ""


def main_tree(cwd):
    """The main checkout's work tree, or "" when git cannot say. Unlike
    main_checkout, right for a separate git dir run from the main checkout,
    where `git worktree list` names the git dir instead; from a linked tree
    it is what that list gives first."""
    common = common_dir(cwd)
    if common and git_dir(cwd) == common:
        return toplevel(cwd)
    for line in _git(cwd, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            return line[len("worktree "):]
        break
    return ""


def user_name(cwd):
    return _git(cwd, "config", "user.name")


def tree_of(cwd):
    """The tree root for `cwd`, or `cwd` itself outside a repository."""
    return toplevel(cwd) or os.path.abspath(cwd)
