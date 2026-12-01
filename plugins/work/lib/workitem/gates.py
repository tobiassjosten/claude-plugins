"""The work plugin's PreToolUse gates: which files may be edited, and which
plans may be approved. Ported from Lumus's plan_gate.py and, for the path
handling, its main_tree_guard.py.

edit gate  (Write|Edit|NotebookEdit) — a write to a file a commit could carry
           needs the tree the file is in to be bound: to a work item, or to ad
           hoc mode the user started with /work:adhoc. Decided on the target's
           tree, not the session's, so a session writing an absolute path into
           another tree answers to that tree's marker. Silent for anything a
           commit cannot carry: paths outside a repository, inside the git
           directory, or ignored by git.
plan gate  (ExitPlanMode) — an approved plan's first step is its bookkeeping,
           so the plan must name it: the claim (`work-item claim`) where the
           source supports claiming, and the bind (`task-marker set`) always. A
           wave plan heads each item's section with its id, and every section
           carries its own steps. A plan in an ad hoc tree, in a tree already
           bound, or stating that no work item applies passes.

Both deny through permissionDecision rather than an exit code, read no network
and fail open: no binding, an invalid one, an unreadable payload or any error
means silence. The known gap is Bash: `sed -i` or a redirect writes past the
edit gate, and the rules still apply to it.
"""

import os
import re
import subprocess

from . import config as configmod
from . import gitutil, marker
from .backends import for_config
from .backends.base import DEFAULT_ID_PATTERN
from .errors import WorkItemError
from .hookctx import session_tree

ESCAPE = "no work item applies"
CLAIM_RE = re.compile(r"work-item\s+claim\b")
BIND_RE = re.compile(r"task-marker(?:\.sh)?\s+set\b")
HEADING_RE = re.compile(r"^(#{1,6})\s")

ADHOC_HINT = ("or, for a small change or exploratory work, the user types `/work:adhoc <what>` to "
              "put the tree in ad hoc mode. Never start ad hoc mode yourself, and never bind a "
              "tree with --source adhoc")


def deny(reason):
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason,
    }}


def _tool_input(payload):
    value = payload.get("tool_input")
    return value if isinstance(value, dict) else {}


def _config(tree):
    """The tree's binding, or None when it has none or an invalid one."""
    if not configmod.exists(tree):
        return None
    try:
        return configmod.load(tree)
    except (ValueError, OSError):
        return None


def _inside(top, path):
    """True when `path` is `top` or below it, symlinks resolved on both sides
    (git reports /private/var where a payload may say /var on macOS)."""
    try:
        top, path = os.path.realpath(top), os.path.realpath(path)
        return os.path.commonpath([top, path]) == top
    except (ValueError, OSError):
        return False


def _ignored(top, path):
    """True when git ignores `path`; False on any error, the stricter answer."""
    try:
        out = subprocess.run(["git", "-C", top, "check-ignore", "-q", path],
                             capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return False
    return out.returncode == 0


def _existing_dir(path):
    """The nearest directory at or above `path` that exists: a write may create
    both the file and its parents."""
    directory = os.path.dirname(path)
    while directory and not os.path.isdir(directory):
        parent = os.path.dirname(directory)
        if parent == directory:
            break
        directory = parent
    return directory


# -- edit gate -----------------------------------------------------------------

def target_path(payload):
    """The absolute file the tool is about to write, or "". NotebookEdit names
    it notebook_path; a relative path resolves against the session's cwd."""
    tool_input = _tool_input(payload)
    path = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not isinstance(path, str) or not path:
        return ""
    if os.path.isabs(path):
        return path
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else ""
    return os.path.join(cwd or os.environ.get("CLAUDE_PROJECT_DIR", "") or ".", path)


def edit_decision(payload):
    """The JSON to print for a write, or None to stay silent."""
    path = target_path(payload)
    if not path:
        return None
    directory = _existing_dir(path)
    top = gitutil.toplevel(directory) if directory else ""
    if not top or not _inside(top, path):
        return None
    common = gitutil.common_dir(directory)
    if common and _inside(common, path):
        return None
    if _ignored(top, path):
        return None
    if _config(top) is None:
        return None
    fields = marker.this_tree(top)
    if fields.get("ID") or marker.is_adhoc(fields):
        return None
    return deny(
        f"{path} is in {top}, which is bound to no work item, and the work method backs every "
        "change to a repository's files with one. Do not work around this through Bash. Stop and "
        "offer the user both ways on: plan an existing item, or propose filing one, and bind the "
        f"tree once its plan is approved; {ADHOC_HINT}.")


# -- plan gate -----------------------------------------------------------------

def sections(plan, id_pattern):
    """(id, body) for every per-item section: a level-2 or level-3 heading that
    starts with an item id, running to the next heading at its level or above.
    An id anywhere else — a blocker in prose — opens no section."""
    section_re = re.compile(r"^(#{2,3})\s+(%s)\b" % id_pattern)
    lines = plan.splitlines()
    found = []
    for index, line in enumerate(lines):
        match = section_re.match(line)
        if not match:
            continue
        level = len(match.group(1))
        body = []
        for following in lines[index + 1:]:
            heading = HEADING_RE.match(following)
            if heading and len(heading.group(1)) <= level:
                break
            body.append(following)
        found.append((match.group(2), "\n".join(body)))
    return found


def missing_steps(text, needs_claim):
    out = []
    if needs_claim and not CLAIM_RE.search(text):
        out.append("the claim (`work-item claim <id>`)")
    if not BIND_RE.search(text):
        out.append("the bind (`task-marker.sh set --source <backend> --id <id> --title <title>`)")
    return out


def _backend_shape(cfg):
    """(needs_claim, id_pattern) for the configured backend. A backend not
    implemented yet is a tracker, which claims and uses tracker keys."""
    try:
        backend = for_config(cfg)
    except WorkItemError:
        return True, DEFAULT_ID_PATTERN
    return "claim" in backend.capabilities()["supported"], backend.id_pattern()


def plan_decision(payload):
    """The JSON to print for an ExitPlanMode call, or None to let it through."""
    plan = _tool_input(payload).get("plan")
    if not isinstance(plan, str) or not plan.strip():
        return None
    tree = session_tree(payload)
    cfg = _config(tree)
    if cfg is None:
        return None
    if ESCAPE in plan.lower():
        return None
    fields = marker.this_tree(tree)
    if marker.is_adhoc(fields):
        return None

    needs_claim, id_pattern = _backend_shape(cfg)
    per_item = sections(plan, id_pattern)
    if not per_item:
        if fields.get("ID"):
            return None  # this tree's bookkeeping is already done
        lacking = missing_steps(plan, needs_claim)
        if not lacking:
            return None
        return deny(
            "The plan lacks its bookkeeping step: " + " and ".join(lacking) + ". By the work "
            "method, an approved plan's first step claims the item where the source supports it, "
            "records the plan as a comment where the source has comments, and binds this tree "
            "(`work-item capabilities` says what this source does instead). Add the step and "
            "resubmit. A plan that changes no files, such as board work, says \"no work item "
            f"applies\"; {ADHOC_HINT}.")

    lacking = [(ident, steps) for ident, body in per_item
               for steps in [missing_steps(body, needs_claim)] if steps]
    if not lacking:
        return None
    named = "; ".join(f"{ident}: " + " and ".join(steps) for ident, steps in lacking)
    return deny(
        "These item sections lack their own bookkeeping step — " + named + ". In a plan for "
        "several items, every section headed by an item id claims and binds that item itself, "
        "each in its own tree. Add the steps to each section named and resubmit.")
