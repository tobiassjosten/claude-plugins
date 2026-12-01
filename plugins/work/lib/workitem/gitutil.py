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


def user_name(cwd):
    return _git(cwd, "config", "user.name")


def tree_of(cwd):
    """The tree root for `cwd`, or `cwd` itself outside a repository."""
    return toplevel(cwd) or os.path.abspath(cwd)
