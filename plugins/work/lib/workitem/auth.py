"""A developer's tracker credential: a personal key, never in the committed
config.

Looked up in the environment, then the tree's `.env.local`, then the main
checkout's — the last so a linked worktree finds the key without relying on a
symlink someone has to provision. Ported from Lumus's linear_inflight.api_key.
"""

import os

from . import gitutil


def _from_env_file(path, name):
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("export "):
                    line = line[len("export "):].lstrip()
                if line.startswith(name + "="):
                    value = line.split("=", 1)[1]
                    if " #" in value:  # a trailing inline comment
                        value = value.split(" #", 1)[0]
                    return value.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def lookup(name, tree):
    """The value of credential `name` for `tree`, or "" when it is not set."""
    value = os.environ.get(name, "").strip()
    if value:
        return value
    value = _from_env_file(os.path.join(tree, ".env.local"), name)
    if value:
        return value
    main = gitutil.main_checkout(tree)
    if main and os.path.realpath(main) != os.path.realpath(tree):
        return _from_env_file(os.path.join(main, ".env.local"), name)
    return ""
