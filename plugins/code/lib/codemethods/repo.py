"""The repository a command or hook acts on."""

import subprocess


def toplevel(path):
    """The git top level of `path`, else `path` itself."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"], cwd=path,
            capture_output=True, text=True, check=True, timeout=5,
        ).stdout.strip()
        return out or path
    except (OSError, subprocess.SubprocessError):
        return path
