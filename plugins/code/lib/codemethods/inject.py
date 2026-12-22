"""What the hooks put into context: the methods a repository declares.

context() builds the text one hook injects through `additionalContext`. Claude
Code caps that at CAP characters per hook and, past it, shows Claude only a
path and a preview, so the text stays under CAP: whole methods in resolved
order up to it, and one line naming the methods left out. A method is never
cut; where not even the names of those left out fit, that line is.
"""

import json
import os
import stat

from . import declaration, frontmatter, repo
from . import methods as methodsmod

CAP = 10_000
# The problem line is reported, not relied on, so it takes at most this much
# of the cap from the methods.
PROBLEM_MAX = 1_000

HEADER = ("# Coding methods\n\n"
          f"This repository declares these methods in `{declaration.PATH}`. "
          "Apply them to the code you write or change.")


def units(text):
    """Length in UTF-16 code units, as JavaScript counts a string: never less
    than the number of code points, so a text within CAP here is within it
    for Claude Code too."""
    return len(text.encode("utf-16-le")) // 2


def clip(text, limit):
    """`text` cut to at most `limit` units, ending in an ellipsis if cut."""
    if units(text) <= limit:
        return text
    out, used = [], 1
    for char in text:
        used += units(char)
        if used > limit:
            break
        out.append(char)
    return "".join(out) + "…"


def project_root(payload):
    """The repository the session runs in: the payload's cwd, else
    CLAUDE_PROJECT_DIR, else the working directory, raised to its git top
    level. The work plugin's hooks pick it in the same order, so in a linked
    worktree both read that worktree."""
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else ""
    start = cwd or os.environ.get("CLAUDE_PROJECT_DIR") or "."
    return repo.toplevel(start)


def load_payload(stream):
    """The hook's JSON input as a dict; {} when it is missing or not one."""
    try:
        payload = json.load(stream)
    except (ValueError, OSError):
        return {}
    return payload if isinstance(payload, dict) else {}


def emit(event, text):
    """The hook's output for `text`; "" when there is nothing to inject."""
    if not text:
        return ""
    return json.dumps({"hookSpecificOutput": {
        "hookEventName": event, "additionalContext": text}})


def _body(method):
    with open(method.path, encoding="utf-8") as f:
        return frontmatter.split(f.read())[1].strip()


def _problem_line(problems):
    """One line for `problems`, at most PROBLEM_MAX units. Only the list is
    cut, so the line always ends by pointing at the full one."""
    head = f"code: `{declaration.PATH}` has problems: "
    tail = (". `code-methods validate` shows them; tell the user, who can fix "
            "the file.")
    # The line names the file once, so a problem naming it says "the file".
    text = "; ".join(" ".join(p.replace(declaration.PATH, "the file").split())
                     for p in problems)
    return head + clip(text, PROBLEM_MAX - units(head) - units(tail)) + tail


def _overflow_line(left_out, with_paths=True):
    if with_paths:
        named = ", ".join(f"{m.name} ({m.path})" for m in left_out)
    else:
        # Every method file sits in one directory: name it once, first, so a
        # line cut short loses names rather than where to find them.
        where = os.path.dirname(left_out[0].path)
        named = (f"each <name>.md in {where}: "
                 + ", ".join(m.name for m in left_out))
    return (f"code: methods left out, in resolved order, to stay under Claude "
            f"Code's {CAP:,}-character hook cap or because their file could "
            f"not be read: {named}. Read them before writing code they "
            f"cover.")


def _assemble(lead, bodies, left_out, with_paths=True):
    parts = list(lead)
    if bodies or left_out:
        parts.append(HEADER)
    parts.extend(bodies)
    if left_out:
        parts.append(_overflow_line(left_out, with_paths))
    return "\n\n".join(parts)


def context(root, methods_dir=None, report=True):
    """The text to inject for the repository at `root`; "" when it declares
    nothing. `report` adds the problem line, for session start only."""
    problems, fault, unreadable, catalog, chosen = [], None, None, None, []
    try:
        data = declaration.read(root)
    except FileNotFoundError:
        return ""
    except ValueError as e:
        data, problems = None, [str(e)]
    directory = methods_dir or methodsmod.DEFAULT_DIR
    # available() reads a missing directory as empty, which would blame every
    # declared name on the declaration: it is the install's fault, as is a
    # directory that cannot be read, so either gets a line of its own and the
    # declared methods go unchecked.
    try:
        if stat.S_ISDIR(os.stat(directory).st_mode):
            catalog = methodsmod.available(directory)
        else:
            fault = "Not a directory"
    except OSError as e:
        fault = e.strerror or str(e)
    if fault:
        unreadable = clip(
            f"code: cannot read the plugin's methods directory {directory}: "
            f"{fault}, so no methods are injected. Tell the user, whose "
            f"install of the code plugin needs repair.", PROBLEM_MAX)
    if data is not None and catalog is not None:
        problems = declaration.validate(data, catalog)
        valid = [n for n in declaration.names(data) if methodsmod.is_name(n)]
        chosen = methodsmod.resolve(valid, catalog)
    lead = []
    if report and problems:
        lead.append(_problem_line(problems))
    if report and unreadable:
        lead.append(unreadable)

    bodies = []
    for method in chosen:
        try:
            bodies.append(_body(method))
        except (OSError, UnicodeDecodeError, ValueError):
            # The file changed since the catalog read it: stop here, so no
            # variant goes in without its base, and name the rest as left out.
            break

    # The most whole methods that fit, the overflow line counted in, which
    # names each left-out method's path where that fits and otherwise their
    # names and shared directory.
    for k in range(len(bodies), -1, -1):
        for with_paths in (True, False):
            text = _assemble(lead, bodies[:k], chosen[k:], with_paths)
            if units(text) <= CAP:
                return text
    # Not even the names fit: the overflow line is cut.
    return clip(_assemble(lead, [], chosen, with_paths=False), CAP)
