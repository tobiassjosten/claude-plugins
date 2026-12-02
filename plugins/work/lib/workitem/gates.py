"""The work plugin's PreToolUse gates: which files may be edited, and which
plans may be approved. Ported from Lumus's plan_gate.py and, for the path
handling, its main_tree_guard.py.

edit gate  (Write|Edit|NotebookEdit) — a write to a file a commit could carry
           needs the tree the file is in to be bound: to a work item, or to ad
           hoc mode the user started with /work:adhoc. Decided on the file the
           write actually changes, symlinks resolved, and on that file's tree,
           not the session's. Silent for anything a commit cannot carry: paths
           outside a repository, inside the git directory, or ignored by git.
plan gate  (ExitPlanMode) — an approved plan's first step is its bookkeeping,
           so the plan must name it: the claim (`work-item claim`) where the
           source supports claiming, and the bind (`task-marker set`) always. A
           plan for several items heads each item's sections with its id, and
           every item carries its own steps under one of them, except this
           tree's own item, already claimed and bound. In a bound tree, a plan
           for one other item is refused: that item needs a tree of its own. A
           plan in an ad hoc tree, or with "No work item applies." on a line of
           its own outside every item's section and code fence, passes.

Both deny through permissionDecision rather than an exit code, read no network
and fail open: no binding, an invalid one, an unreadable payload or a failing
git call means silence. The known gap is Bash: `sed -i` or a redirect writes
past the edit gate, and the rules still apply to it.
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

# The plan of board work that changes no files says so on a line of its own,
# outside every item's section and code fence; the phrase inside a sentence,
# a section or a fence does not count.
ESCAPE_RE = re.compile(r"^[\s>*_-]*no work item applies[\s.*_]*$", re.I)
# At any indentation: plans nest fences in list items.
FENCE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})")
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
    """True when git ignores `path`. A failing check-ignore (exit 128, a
    timeout) also answers True, so the gate fails open like everything else.
    Reading the index would run the repository's own core.fsmonitor command,
    before the user has approved the write: it is switched off."""
    try:
        out = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", top, "check-ignore",
                              "-q", path],
                             capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return True
    return out.returncode != 1


def _existing_dir(path):
    """The nearest existing directory above `path`: a write may create both the
    file and its parents."""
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
    it notebook_path; a relative path resolves against the payload's cwd, else
    CLAUDE_PROJECT_DIR, else the process's own."""
    tool_input = _tool_input(payload)
    path = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not isinstance(path, str) or not path:
        return ""
    if os.path.isabs(path):
        return path
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else ""
    return os.path.abspath(os.path.join(cwd or os.environ.get("CLAUDE_PROJECT_DIR", "") or ".",
                                        path))


def edit_decision(payload):
    """The JSON to print for a write, or None to stay silent."""
    path = target_path(payload)
    if not path:
        return None
    # The file the write changes: a symlink's own directory may sit outside
    # any repository, or in another tree than its target.
    path = os.path.realpath(path)
    directory = _existing_dir(path)
    top = gitutil.toplevel(directory) if directory else ""
    if not top or not _inside(top, path):
        return None
    # Without git's answer for the git directory, the gate cannot tell a
    # marker from no marker, nor .git from the work tree: stay silent.
    common, own_git_dir = gitutil.common_dir(directory), gitutil.git_dir(top)
    if not common or not own_git_dir or _inside(common, path):
        return None
    if _config(top) is None or _ignored(top, path):
        return None
    fields = marker.in_git_dir(own_git_dir)
    if fields is None or fields.get("ID") or marker.is_adhoc(fields):
        return None
    return deny(
        f"{path} is in {top}, which is bound to no work item, and the work method backs every "
        "change to a repository's files with one. Do not work around this through Bash. Stop and "
        "offer the user both ways on: plan an existing item, or propose filing one, and bind the "
        f"tree once its plan is approved; {ADHOC_HINT}.")


# -- plan gate -----------------------------------------------------------------

def _outside_fences(lines):
    """For each line, whether it is outside a fenced code block: a heading
    quoted in a fence is example text, not structure. As in CommonMark, a fence
    closes only on a run of the same character at least as long as its
    opening."""
    out, fence = [], None
    for line in lines:
        match = FENCE_RE.match(line)
        if fence is None:
            if match:
                fence = match.group(1)
            out.append(fence is None)
        else:
            if match and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence) \
                    and not line.strip().lstrip(fence[0]):
                fence = None
            out.append(False)
    return out


def _spans(lines, live, id_pattern):
    """(id, start, end) for every per-item section: a level-2 or level-3
    heading outside a fence that starts with an item id, bare or as a link
    (`## [T-1](url) Title`), running to the next heading at its level or
    above, or the next item's heading, so one section never borrows another's
    steps. An id anywhere else — a blocker in prose — opens no section."""
    section_re = re.compile(r"^(#{2,3})\s+\[?(%s)\b" % id_pattern)
    found = []
    for index, line in enumerate(lines):
        match = section_re.match(line) if live[index] else None
        if not match:
            continue
        level, end = len(match.group(1)), len(lines)
        for later in range(index + 1, len(lines)):
            heading = HEADING_RE.match(lines[later]) if live[later] else None
            if heading and (len(heading.group(1)) <= level or section_re.match(lines[later])):
                end = later
                break
        found.append((match.group(2), index, end))
    return found


def _escaped(lines, live, spans):
    """True when "No work item applies." stands on a line of its own outside
    every fence and every item's section."""
    inside = set()
    for _, start, end in spans:
        inside.update(range(start, end))
    return any(live[i] and i not in inside and ESCAPE_RE.match(line)
               for i, line in enumerate(lines))


def missing_steps(text, needs_claim, backend):
    out = []
    if needs_claim and not CLAIM_RE.search(text):
        out.append("the claim (`work-item claim <id>`)")
    if not BIND_RE.search(text):
        out.append(f"the bind (`task-marker.sh set --source {backend} --id <id> --title <title>`)")
    return out


KEY_RE = re.compile(r"^[A-Z][A-Z0-9]*$")


def _backend_shape(cfg, bound=""):
    """(needs_claim, id_pattern) for the configured backend. For a backend not
    implemented yet (Linear, Jira, Backlog.md) it assumes claiming and
    ABC-123-shaped ids, narrowed to a key where one is known: Jira's project
    key, a Linear team given by its key, or else the key of the item this tree
    is bound to. A bare ABC-123 pattern also matches headings like UTF-8."""
    try:
        backend = for_config(cfg)
    except WorkItemError:
        key = ""
        if cfg.backend == "jira":
            key = cfg.options.get("project_key", "")
        elif cfg.backend == "linear" and KEY_RE.match(cfg.options.get("team", "")):
            key = cfg.options["team"]
        if not key and re.match(DEFAULT_ID_PATTERN + "$", bound):
            key = bound.rsplit("-", 1)[0]
        return True, (re.escape(key) + r"-\d+") if key else DEFAULT_ID_PATTERN
    return "claim" in backend.capabilities()["supported"], backend.id_pattern()


def plan_decision(payload):
    """The JSON to print for an ExitPlanMode call, or None to let it through."""
    plan = _tool_input(payload).get("plan")
    if not isinstance(plan, str) or not plan.strip():
        return None
    tree = session_tree(payload)
    cfg = _config(tree)
    git_dir = gitutil.git_dir(tree) if cfg else ""
    if not git_dir:
        return None
    fields = marker.in_git_dir(git_dir)
    if fields is None or marker.is_adhoc(fields):
        return None
    # This tree's own item was claimed and bound when it was planned first.
    bound = fields.get("ID", "")

    needs_claim, id_pattern = _backend_shape(cfg, bound)
    lines = plan.splitlines()
    live = _outside_fences(lines)
    spans = _spans(lines, live, id_pattern)
    if _escaped(lines, live, spans):
        return None
    claims = "claims it where the source supports claiming, " if needs_claim else ""

    ids = {ident for ident, _, _ in spans}
    if len(ids) < 2:
        # One item, headed by its id or not: its steps may sit anywhere.
        if bound and (not ids or ids == {bound}):
            return None
        if bound:
            other = next(iter(ids))
            return deny(
                f"This tree is bound to {bound}, and the plan is for {other}. A tree serves one "
                f"item for its life, so {other} needs a tree of its own: plan it there, where its "
                f"first step claims and binds it. If the plan is for {bound} after all, head it "
                "with that id or with none.")
        lacking = missing_steps(plan, needs_claim, cfg.backend)
        if not lacking:
            return None
        return deny(
            "The plan lacks its bookkeeping step: " + " and ".join(lacking) + ". By the work "
            f"method, an approved plan's first step {claims}records the plan as a comment where "
            "the source has comments, and binds this tree (`work-item capabilities` says what "
            "this source does instead). Add the step and resubmit. A plan that changes no files, "
            "such as board work, says \"No work item applies.\" on a line of its own, outside "
            "every item's section and code fence; "
            f"{ADHOC_HINT}.")

    # An item may span several headings; its steps may sit under any of them.
    bodies = {}
    for ident, start, end in spans:
        bodies.setdefault(ident, []).extend(lines[start + 1:end])
    lacking = []
    for ident, body in bodies.items():
        if ident == bound:
            continue
        steps = missing_steps("\n".join(body), needs_claim, cfg.backend)
        if steps:
            lacking.append(f"{ident}: " + " and ".join(steps))
    if not lacking:
        return None
    return deny(
        "These items lack their own bookkeeping step — " + "; ".join(lacking) + ". In a plan for "
        f"several items, every item headed by its id {'claims and ' if needs_claim else ''}binds "
        "itself, under any of its headings, each in its own tree. Add the steps to each item named "
        "and resubmit.")
