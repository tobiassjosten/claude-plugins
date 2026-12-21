"""`code-methods`: the code plugin's methods and a repository's declaration.

  code-methods list [--methods-dir DIR]
  code-methods validate [--methods-dir DIR] [--root DIR]

Output is JSON on stdout. `list` prints every method and variant the methods
directory holds, with its base and, for a file that cannot be used, its fault.
`validate` checks the repository's .claude/code-methods.json against the
schema and the methods directory. A failure prints {"error", "message"}, the
message also going to stderr, and exits 2, as `work-item config validate`
does.

The methods directory is --methods-dir, else the plugin's own; the root is
--root, else the git top level of the working directory, else the working
directory.
"""

import argparse
import json
import os
import subprocess
import sys

from . import declaration
from . import methods as methodsmod


class Usage(Exception):
    code = 2


def parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--methods-dir", metavar="DIR", help="read methods "
                        "from DIR (default: the plugin's own)")
    p = argparse.ArgumentParser(prog="code-methods")
    sub = p.add_subparsers(dest="verb", required=True)
    sub.add_parser("list", parents=[common], help="every method and variant, "
                   "with its base and any fault")
    val = sub.add_parser("validate", parents=[common], help=f"check "
                         f"{declaration.PATH}")
    val.add_argument("--root", metavar="DIR", help="the repository (default: "
                     "the git top level of the working directory, else the "
                     "working directory)")
    return p


def _root(cwd):
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"], cwd=cwd,
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        return out or cwd
    except (OSError, subprocess.CalledProcessError):
        return cwd


def _catalog(override):
    # A directory named on the command line must exist: read as empty, it
    # would make validate blame every declared name instead of the path.
    if override is not None and not os.path.isdir(override):
        raise Usage(f"no methods directory at {override}")
    directory = override or methodsmod.DEFAULT_DIR
    try:
        return methodsmod.available(directory)
    except OSError as e:
        raise Usage(f"cannot read the methods directory {directory}: {e.strerror}")


def run(args):
    catalog = _catalog(args.methods_dir)
    if args.verb == "list":
        return [{"name": m.name, "base": m.base, "fault": m.fault}
                for m in catalog.values()]
    root = os.path.abspath(args.root) if args.root else _root(os.getcwd())
    try:
        data = declaration.read(root)
    except FileNotFoundError:
        raise Usage(f"no {declaration.PATH} in {root}")
    except ValueError as e:
        raise Usage(f"invalid: {e}")
    errors = declaration.validate(data, catalog)
    if errors:
        raise Usage("invalid: " + "; ".join(errors))
    return {"valid": True, "path": declaration.PATH}


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        result = run(args)
    except Usage as e:
        print(json.dumps({"error": "usage", "message": str(e)}, ensure_ascii=False))
        print(f"code-methods: {e}", file=sys.stderr)
        return e.code
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0
