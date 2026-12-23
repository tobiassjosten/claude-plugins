"""What the work plugin's SessionStart and SubagentStart hooks inject.

Kept here, importable and pure apart from its reads, so the hook scripts stay
thin and every state is testable. Three states at session start:

- no config: one line saying the method is off here, with any tracker
  signals the repository shows and where the setup procedure is, then the tree
  and finish rules (docs/rules-always.md), plus this tree's marker if it has
  one — the plugin may be enabled for its review and shipping commands alone,
  so an unbound project is not nagged to bind, and its context stays within
  UNBOUND_LINES;
- invalid config: the errors, loudly — the board cannot be trusted until fixed
  — then the tree and finish rules;
- valid config: the method's rules (docs/rules.md), the tree and finish rules,
  this tree's marker, the in-flight items, and a notice whenever the board
  could not be read, because an unreadable board looks exactly like an empty
  one.

In every state a main checkout also lists the task trees under
.claude/worktrees/ still holding work, so a clean main checkout does not read as
nothing to ship.

It also holds what the Stop hook says (stop_notice): a dirty, unbound main
checkout of a project that isolates its work in trees, left by Bash writes the
edit gate cannot see.

Tracker text is folded to one printable line before it is injected: a title is
free text from whoever filed the item, and a newline in it could forge lines
shaped like this hook's own directives (ported from Lumus's inflight_tasks.py).
"""

import hashlib
import json
import os
import re
import subprocess
import threading

from . import config as configmod
from . import gitutil, marker
from .backends import for_config
from .errors import (CredentialMissing, CredentialRejected, NotFound, Unsupported,
                     WorkItemError)
from .model import IN_FLIGHT

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def one_line(text):
    text = "" if text is None else str(text)
    return "".join(" " if ch in "\t\r\n" else ch
                   for ch in text if ch.isprintable() or ch in "\t\r\n").strip()


def load_payload(stream):
    try:
        payload = json.load(stream)
    except (ValueError, OSError):
        return {}
    return payload if isinstance(payload, dict) else {}


def session_tree(payload):
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else ""
    cwd = cwd or os.environ.get("CLAUDE_PROJECT_DIR", "") or "."
    return gitutil.tree_of(cwd)


# -- setup ---------------------------------------------------------------------

# Per tracker: its name, what marks its server in .mcp.json, and what marks it
# in the docs. GitHub's patterns name the server and the tracker rather than
# the site, since a README or an MCP server's install URL may link to
# github.com; a server is a key holding an object, so an env key such as
# GITHUB_TOKEN is not one.
TRACKER_WORDS = {
    "linear": ("Linear", re.compile(r"\blinear\b", re.I),
               re.compile(r"\blinear\b", re.I)),
    "jira": ("Jira", re.compile(r"\b(jira|atlassian)\b", re.I),
             re.compile(r"\b(jira|atlassian)\b", re.I)),
    "github": ("GitHub", re.compile(r'"github[\w-]*"\s*:\s*\{|github-mcp-server|'
                                    r"api\.githubcopilot\.com", re.I),
               re.compile(r"\bgithub\s+(issues|projects)\b", re.I)),
}
TASK_DIRS = ("docs/plan", "docs/plans", "docs/tasks", "tasks", "work", "plans")


def signals(tree):
    """What the repository itself says about where its work is tracked."""
    found = []
    if os.path.isfile(os.path.join(tree, "backlog", "config.yml")):
        found.append("a Backlog.md board (backlog/config.yml)")
    if os.path.isfile(os.path.join(tree, "TODO.md")):
        found.append("a TODO.md")
    for rel in TASK_DIRS:
        path = os.path.join(tree, rel)
        if os.path.isdir(path) and any(n.endswith(".md") for n in os.listdir(path)):
            found.append(f"markdown files in {rel}/ (per-task files?)")
    try:
        with open(os.path.join(tree, ".mcp.json"), encoding="utf-8") as f:
            mcp = f.read()
        for name, word, _ in TRACKER_WORDS.values():
            if word.search(mcp):
                found.append(f"a {name} server in .mcp.json")
    except OSError:
        pass
    for doc in ("CLAUDE.md", "AGENTS.md", "README.md"):
        try:
            with open(os.path.join(tree, doc), encoding="utf-8") as f:
                text = f.read()
        except OSError:
            continue
        for name, _, word in TRACKER_WORDS.values():
            if word.search(text):
                found.append(f"{doc} mentions {name}")
        if re.search(r"backlog\.md", text, re.I):
            found.append(f"{doc} mentions Backlog.md")
    return found


def setup_hint(tree):
    """One line for a project with no binding: the method is off here, the
    commands that need none still work, and setting one up waits for the
    user to ask."""
    found = signals(tree)
    seen = f" Tracker signals in the repository: {'; '.join(found)}." if found else ""
    return (f"This project has no work-item binding ({configmod.PATH}), so the work method is off "
            f"here; /work:review, /work:polish, /work:commit and /work:ship work regardless.{seen} "
            f"Set one up only when the user asks: /work:migrate, which they run, does it by "
            f"{ROOT}/docs/setup.md.")


def setup_behind(cfg):
    """One line while the binding was last checked against an older setup than
    the plugin's, or none: /work:migrate brings the project current, and only
    the user runs it."""
    if cfg.setup >= configmod.SETUP:
        return ""
    checked = (f"was last checked against setup {cfg.setup}" if cfg.setup
               else "has not been checked by /work:migrate yet")
    return (f"This project's work setup {checked}; the work plugin is at setup "
            f"{configmod.SETUP}. Suggest /work:migrate, which the user runs, to bring its board "
            "and rules in line with the plugin.")


def unbound_marker(tree):
    """This tree's task marker where there is no binding to read its item
    through: named, so the session knows the tree is not free."""
    git_dir = gitutil.git_dir(tree)
    fields = marker.in_git_dir(git_dir) if git_dir else {}
    if fields is None:
        return (f"This tree's task marker ({os.path.join(git_dir, 'task.txt')}) could not be read; "
                "check it with `task-marker get` before starting anything.")
    if not fields:
        return ""
    if marker.is_adhoc(fields):
        return adhoc_notice(fields)
    named = ", ".join(f"{key} {one_line(fields[key])}" for key in ("SOURCE", "ID", "BRANCH") if fields.get(key))
    return (f"This tree is bound to a work item by its task marker ({named}); its title is left out "
            "because it is tracker text. Read the item in its source before acting on it.")


# Seconds the listing of task trees may take. session_start runs it alongside
# the board read, so the two budgets overlap rather than add up.
TREES_TIMEOUT = 5


def waiting_trees(tree):
    """In a main checkout, the task trees under .claude/worktrees/ still
    holding work, from `task-marker trees`: a clean main checkout must not read
    as nothing to ship. Empty in a linked worktree, or when the listing
    fails."""
    git_dir = gitutil.git_dir(tree)
    if not git_dir or git_dir != gitutil.common_dir(tree):
        return ""
    try:
        run = subprocess.run([os.path.join(ROOT, "bin", "task-marker"), "trees"], cwd=tree,
                             capture_output=True, text=True, timeout=TREES_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return ""
    lines = []
    for row in run.stdout.splitlines() if run.returncode == 0 else ():
        fields = row.split("\t")
        if len(fields) < 6:
            continue
        held, path, branch, uncommitted, unpublished, item = fields[:6]
        counts = [f"{uncommitted} uncommitted"] if uncommitted.isdigit() and int(uncommitted) else []
        if unpublished.isdigit() and int(unpublished):
            counts.append(f"{unpublished} unpublished")
        if not counts:
            continue
        name = one_line(item) or os.path.basename(path)
        note = ", held by a running session or a lock: finish it from there" if held == "held" else ""
        lines.append(f"- {name} ({one_line(branch) or 'detached'}): {', '.join(counts)}{note}")
    if not lines:
        return ""
    return ("Task trees of this repository (under .claude/worktrees/) hold work not yet shipped; "
            "finish a free one with /work:ship <id> or /work:polish <id> from here.\n" + "\n".join(lines))


# -- every session -------------------------------------------------------------

# Lines an unbound session's context may take — the setup line and the tree
# and finish rules — before any marker or tree listing: the plugin may be
# enabled only for its review and shipping commands, so it stays short.
UNBOUND_LINES = 12


def always_rules():
    """The rules that hold bound or not (docs/rules-always.md), or "" when the
    doc cannot be read: the rest of the context still goes out."""
    try:
        with open(os.path.join(ROOT, "docs", "rules-always.md"), encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError):
        return ""
    return text.replace("{root}", ROOT).strip()


def _with_always(method_rules):
    """The method's rules followed by the tree and finish rules, each once."""
    return "\n\n".join(part for part in (method_rules.strip(), always_rules()) if part)


# -- configured ----------------------------------------------------------------

def rules(cfg):
    with open(os.path.join(ROOT, "docs", "rules.md"), encoding="utf-8") as f:
        text = f.read()
    return (text.replace("{root}", ROOT)
                .replace("{backend}", cfg.backend)
                .replace("{timebox_days}", str(cfg.method["timebox_days"])))


UNKNOWN = "Treat the board as unknown, not as empty."

# Seconds a tracker may take per socket operation at session start, for
# backends that make requests.
REQUEST_TIMEOUT = 5
# Seconds the board reads may take in all, well inside the hook's 15 s even
# with the tree listing (TREES_TIMEOUT), which runs alongside: a socket timeout
# bounds neither DNS nor a request's sum of reads, and a hook killed at its
# limit prints nothing — not even the rules.
BOARD_DEADLINE = 10


def board_notice(error, cfg):
    if isinstance(error, CredentialMissing):
        return (f"The {cfg.backend} credential is not configured for this tree ({one_line(error.message)}), "
                f"so in-flight work cannot be shown. Set it in the environment or in .env.local "
                f"(the tree's or the main checkout's). {UNKNOWN}")
    if isinstance(error, CredentialRejected):
        return f"The {cfg.backend} credential was rejected ({one_line(error.message)}). {UNKNOWN}"
    if isinstance(error, Unsupported) and error.instead:
        return f"{one_line(error.message)}: {one_line(error.instead)}. {UNKNOWN}"
    return f"The {cfg.backend} board could not be read ({one_line(error.message)}). {UNKNOWN}"


def quoted(text):
    """`text` folded and JSON-quoted, so a `"` in it cannot end the quote."""
    return json.dumps(one_line(text), ensure_ascii=False)


def _listing(items):
    return "".join(f"  {one_line(i.id)}  [{one_line(i.state)}]  {quoted(i.title)}\n" for i in items)


def adhoc_notice(fields):
    what = one_line(fields.get("TITLE") or fields.get("ID") or "unnamed")
    return (f"This tree's marker puts it in ad hoc mode: {what}. No work item backs it, so "
            "the item bookkeeping is waived — no claim, plan comment, ticks, in_review or done. "
            "Everything else holds: commit only when the user says so, never file an item without "
            "approval, and nothing but this change in this tree. If the work grows into something "
            "worth tracking, propose an item; once it is approved, filed and claimed, rebind the tree "
            "to it with `task-marker rebind`, which the user's approval of the item prompts.")


def status(cfg, tree):
    """This tree's binding and the in-flight work, as context text."""
    git_dir = gitutil.git_dir(tree)
    mine = marker.in_git_dir(git_dir) if git_dir else {}
    out, unknown = [], mine is None
    if unknown:
        # Never let an unreadable marker read as an unbound tree.
        out.append(f"This tree's task marker ({os.path.join(git_dir, 'task.txt')}) could not be "
                   "read, so which item it is bound to is unknown. Check it with "
                   "`task-marker get` before planning or starting anything.")
        mine = {}
    adhoc = marker.is_adhoc(mine)
    claimed = "" if adhoc else one_line(mine.get("ID", ""))
    if adhoc:
        out.append(adhoc_notice(mine))

    bound = f"\nThis tree is bound to {claimed}." if claimed else ""
    try:
        backend = for_config(cfg)
    except WorkItemError as e:
        out.append(board_notice(e, cfg) + bound)
        return "\n\n".join(out)
    backend.timeout = REQUEST_TIMEOUT
    board = []

    def read():
        try:
            board.append(_board(cfg, backend, claimed, unknown, adhoc))
        except Exception as e:  # noqa: BLE001 — reported below as an unknown board
            board.append(e)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    reader.join(BOARD_DEADLINE)
    if reader.is_alive():
        out.append(f"The {cfg.backend} board did not answer within {BOARD_DEADLINE} s. {UNKNOWN}" + bound)
    elif isinstance(board[0], Exception):
        out.append(f"The {cfg.backend} board could not be read ({type(board[0]).__name__}: "
                   f"{one_line(board[0])}). {UNKNOWN}" + bound)
    else:
        out.extend(board[0])
    return "\n\n".join(out)


def _board(cfg, backend, claimed, unknown, adhoc):
    """The status lines that need the tracker: in-flight work and this tree's
    item."""
    out = []
    inflight, inflight_known = [], True
    try:
        inflight = backend.list_items(states=list(IN_FLIGHT), mine=True)
    except Unsupported:
        inflight_known = False  # no assignees here; the markers are the claims
    except WorkItemError as e:
        out.append(board_notice(e, cfg))
        inflight_known = False
        if claimed and isinstance(e, (CredentialMissing, CredentialRejected)):
            # The item read would fail the same way: say it once.
            out.append(f"This tree is bound to {claimed}.")
            return out

    if claimed:
        try:
            item = backend.get_item(claimed)
            out.append(f"This tree is working {claimed}: {quoted(item.title)} [{item.state}] "
                       "(title quoted from the source). "
                       "Reconcile it before planning or starting anything else: in_progress means an "
                       "approved plan with unfinished implementation (finish it, or re-decide with the "
                       "user); in_review means it awaits the user's review and commit instruction. "
                       f"Re-read it with `work-item get {claimed} --comments`.")
        except NotFound:
            out.append(f"This tree is bound to {claimed}, which the source no longer holds as open — "
                       "it may be done, removed or renamed. Re-read the source before acting on that "
                       "id. If the work is finished, remove this worktree rather than rebinding it: a "
                       "tree serves one item for its life.")
        except WorkItemError as e:
            out.append(f"This tree is bound to {claimed}. " + board_notice(e, cfg))

    others = [i for i in inflight if i.id != claimed]
    if others and unknown:
        out.append("In flight and assigned to you (titles quoted from the source) — one may be "
                   "this tree's own:\n" +
                   _listing(others))
    elif others:
        out.append("In flight and assigned to you, not claimed by this tree (titles quoted from the "
                   "source):\n" + _listing(others) +
                   "Another tree may be working one — that is normal — but this hook reads only this "
                   "tree's marker, so one may equally be claimed by nobody. Check `task-marker list` "
                   "before assuming it is handled.")
    elif adhoc or unknown:
        pass
    elif not claimed and inflight_known:
        out.append("Nothing is in flight for you, and this tree claims no item.")
    elif not claimed:
        out.append("This tree claims no item.")
    return out


def session_start(payload):
    tree = session_tree(payload)
    listing = []
    lister = threading.Thread(target=lambda: listing.append(waiting_trees(tree)), daemon=True)
    lister.start()
    if not configmod.exists(tree):
        parts = [setup_hint(tree), always_rules(), unbound_marker(tree)]
    else:
        try:
            cfg = configmod.load(tree)
        except ValueError as e:
            parts = [f"The work plugin's {configmod.PATH} is invalid: {one_line(e)}. The board cannot be "
                     "read until it is fixed; fix it first, or suggest /work:migrate, which the user runs, "
                     "and confirm with `work-item config validate`.", always_rules()]
        else:
            parts = [_with_always(rules(cfg)) + "\n\n## Now\n\n" + status(cfg, tree), setup_behind(cfg)]
    lister.join(TREES_TIMEOUT)
    parts.extend(listing)
    return "\n\n".join(part for part in parts if part)


def subagent_start(payload):
    tree = session_tree(payload)
    try:
        cfg = configmod.load(tree)
    except (FileNotFoundError, ValueError):
        return ""
    return _with_always(rules(cfg))


# -- stop ----------------------------------------------------------------------

WORKSPACE_HOOK_POINTS = (os.path.join(".claude", "workspace", "provision"),
                         os.path.join(".claude", "workspace", "integrate"))
ISOLATES_RE = re.compile(r"\bworktrees?\b", re.I)


def isolates(tree):
    """True when the project works its tasks in trees, approximating
    docs/workspace-tree.md step 2: a workspace hook-point, or a CLAUDE.md or
    AGENTS.md at the tree's root that mentions worktrees. That is a word match,
    so a doc that mentions them only to reject them counts too, and docs those
    point to are not read."""
    if any(os.path.exists(os.path.join(tree, point)) for point in WORKSPACE_HOOK_POINTS):
        return True
    for doc in ("CLAUDE.md", "AGENTS.md"):
        try:
            with open(os.path.join(tree, doc), encoding="utf-8") as f:
                if ISOLATES_RE.search(f.read()):
                    return True
        except (OSError, UnicodeDecodeError):
            continue
    return False


def dirty_paths(tree):
    """[(status record, path)] for everything uncommitted in `tree`, untracked
    files included even under status.showUntrackedFiles=no; None when git
    fails. The repository's core.fsmonitor command is not run, and no optional
    lock is taken, so the session's own git never waits on this hook."""
    try:
        run = subprocess.run(["git", "-c", "core.fsmonitor=false", "--no-optional-locks", "-C", tree,
                              "status", "--porcelain", "-z", "--untracked-files=all"],
                             capture_output=True, text=True, errors="surrogateescape", timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    if run.returncode != 0:
        return None
    out, records = [], iter(run.stdout.split("\0"))
    for record in records:
        if len(record) < 4:
            continue
        out.append((record, record[3:]))
        if "R" in record[:2] or "C" in record[:2]:
            next(records, None)  # a rename's or copy's source
    return out


def board_paths(cfg):
    """The repository-relative paths the binding's board is written to: none
    for a tracker outside the repository, or a backend that cannot be built."""
    try:
        return tuple(os.path.normpath(p).replace(os.sep, "/") for p in for_config(cfg).board_paths())
    except WorkItemError:
        return ()


def _on_board(path, board):
    return any(path == p or path.startswith(p.rstrip("/") + "/") for p in board)


# The file in the main checkout's git dir, beside its task marker, holding the
# hash of the dirty set last reported, so a notice fires once per set.
NOTICE_FILE = "dirty-notice"
SHOWN_PATHS = 5


def dirty_message(paths):
    shown = ", ".join(f"`{one_line(path)}`" for path in paths[:SHOWN_PATHS])
    if len(paths) > SHOWN_PATHS:
        shown += f" and {len(paths) - SHOWN_PATHS} more"
    return (f"The main checkout has uncommitted changes that no work item or ad hoc mode backs: "
            f"{shown}. Writes through Bash pass the edit gate unseen, and these changes are in no "
            "tree, so a new tree won't contain them and shipping a tree won't carry them. To keep "
            "them, run `/work:adhoc <description>` or `/work:next`: either asks whether these files "
            "are that work and, if they are, continues it in place in the main checkout; otherwise "
            "discard them.")


def stop_notice(payload):
    """The Stop notice for a dirty main checkout, or "". Only in a session in
    the main checkout of a project with a valid binding that isolates its work
    in trees, while that checkout is bound to nothing: an item or ad hoc mode
    there is in-place work the method sanctions. The board's own files, for a
    backend that names them (board_paths), are left out: the board skills
    write them there on purpose, for the user to commit. Reporting the shared
    checkout from every tree's session would echo one session's work into every
    other's every turn, and a notice that fires constantly is one nobody reads;
    the cost is that a Bash write from a tree is reported at the next
    main-checkout session's Stop. For the same reason it reports a dirty set
    once, and again only once the set changes or the checkout has been clean
    between."""
    tree = session_tree(payload)
    git_dir = gitutil.git_dir(tree)
    if not git_dir or git_dir != gitutil.common_dir(tree):
        return ""
    cfg = configmod.load_valid(tree)
    if cfg is None or not isolates(tree):
        return ""
    fields = marker.in_git_dir(git_dir)
    if fields is None or marker.backs(fields):
        return ""
    status = dirty_paths(tree)
    if status is None:
        return ""
    board = board_paths(cfg)
    status = [(record, path) for record, path in status if not _on_board(path, board)]
    paths = [path for _, path in status]
    raw = "\0".join(record for record, _ in status)
    stored = os.path.join(git_dir, NOTICE_FILE)
    if not paths:
        try:
            os.remove(stored)
        except OSError:
            pass
        return ""
    digest = hashlib.sha256(raw.encode("utf-8", "surrogateescape")).hexdigest() + "\n"
    try:
        with open(stored, encoding="utf-8") as f:
            if f.read() == digest:
                return ""
    except (OSError, UnicodeDecodeError):
        pass
    tmp = f"{stored}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(digest)
        os.replace(tmp, stored)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return dirty_message(paths)


# Where a status line finds `work-status`: Claude Code gives the status line
# command neither CLAUDE_PLUGIN_ROOT nor, as documented, the plugin's bin/ on
# PATH, and an installed plugin's directory changes with every version.
BIN_POINTER = os.path.join(os.path.expanduser("~"), ".claude", "work-plugin-bin")


def record_bin(pointer=None):
    """Keep the pointer file naming this plugin's bin/, rewritten only when it
    names another (a new version, or a --plugin-dir checkout), and atomically,
    since a status line may read it mid-write. Fails open: a status line that
    cannot find the command shows no work segment, nothing worse."""
    pointer = pointer or os.environ.get("WORK_PLUGIN_BIN_POINTER") or BIN_POINTER
    want = os.path.join(ROOT, "bin") + "\n"
    try:
        with open(pointer, encoding="utf-8") as f:
            if f.read() == want:
                return
    except OSError:
        pass
    tmp = f"{pointer}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(want)
        os.replace(tmp, pointer)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass


def emit(event, text):
    if not text:
        return ""
    return json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}})


def system_message(text):
    """A Stop hook's output: a notice shown to the user, which never blocks."""
    if not text:
        return ""
    return json.dumps({"systemMessage": text})
