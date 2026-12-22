"""`code-methods`: the code plugin's methods and a repository's declaration.

  code-methods list [--methods-dir DIR]
  code-methods validate [--methods-dir DIR] [--root DIR]

Output is JSON on stdout. `list` prints every method and variant the methods
directory holds, with its base, for a file that cannot be used its fault, and
for each name its problem: why declaring it would fail validate, if it would.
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
import stat
import sys

from . import declaration, repo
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
                   "with its base, any fault and any problem")
    val = sub.add_parser("validate", parents=[common], help=f"check "
                         f"{declaration.PATH}")
    val.add_argument("--root", metavar="DIR", help="the repository (default: "
                     "the git top level of the working directory, else the "
                     "working directory)")
    return p


def _catalog(override):
    # The methods directory, named or the plugin's own, must exist: read as
    # empty, it would make validate blame every declared name instead of the
    # path.
    directory = override or methodsmod.DEFAULT_DIR
    try:
        info = os.stat(directory)
    except (FileNotFoundError, NotADirectoryError):
        raise Usage(f"no methods directory at {directory}")
    except OSError as e:
        raise Usage(f"cannot read the methods directory {directory}: {e.strerror}")
    if not stat.S_ISDIR(info.st_mode):
        raise Usage(f"no methods directory at {directory}")
    try:
        return methodsmod.available(directory)
    except OSError as e:
        raise Usage(f"cannot read the methods directory {directory}: {e.strerror}")


def run(args):
    catalog = _catalog(args.methods_dir)
    if args.verb == "list":
        # problem is why declaring the name would fail validate: its own
        # fault, a base that is missing or cannot be used, a variant not named
        # for its base.
        return [{"name": m.name, "base": m.base, "fault": m.fault,
                 "problem": methodsmod.chain(m.name, catalog)[1]}
                for m in catalog.values()]
    root = os.path.abspath(args.root) if args.root else repo.toplevel(os.getcwd())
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
