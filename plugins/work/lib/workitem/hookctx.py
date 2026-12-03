"""What the work plugin's SessionStart and SubagentStart hooks inject.

Kept here, importable and pure apart from its reads, so the hook scripts stay
thin and every state is testable. Three states at session start:

- no config: a setup brief, carrying the signals already detected, so the
  session works the binding out from what the project documents and asks the
  user only for the rest;
- invalid config: the errors, loudly — the board cannot be trusted until fixed;
- valid config: the always-on rules, this tree's marker, the in-flight items,
  and a notice whenever the board could not be read, because an unreadable
  board looks exactly like an empty one.

Tracker text is folded to one printable line before it is injected: a title is
free text from whoever filed the item, and a newline in it could forge lines
shaped like this hook's own directives (ported from Lumus's inflight_tasks.py).
"""

import json
import os
import re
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

TRACKER_WORDS = {
    "linear": re.compile(r"\blinear\b", re.I),
    "jira": re.compile(r"\b(jira|atlassian)\b", re.I),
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
        for tracker, word in TRACKER_WORDS.items():
            if word.search(mcp):
                found.append(f"a {tracker} server in .mcp.json")
    except OSError:
        pass
    for doc in ("CLAUDE.md", "AGENTS.md", "README.md"):
        try:
            with open(os.path.join(tree, doc), encoding="utf-8") as f:
                text = f.read()
        except OSError:
            continue
        for tracker, word in TRACKER_WORDS.items():
            if word.search(text):
                found.append(f"{doc} mentions {tracker.capitalize()}")
        if re.search(r"backlog\.md", text, re.I):
            found.append(f"{doc} mentions Backlog.md")
    return found


def setup_brief(tree):
    found = signals(tree)
    seen = "; ".join(found) if found else "none — nothing in the repository names a tracker"
    return f"""The work plugin is enabled in this project, but the project has no {configmod.PATH} yet, so the work method cannot run. Set it up first, before other work, unless the user asks to postpone it:

1. Work out the binding from what the project already documents — README.md, CLAUDE.md, AGENTS.md, docs/ — and from the repository. Signals found at session start: {seen}.
2. Decide: the backend (one of {", ".join(configmod.BACKENDS)}); its coordinates (Linear: team; Jira: site and project key; todo: the file; files: the directory); for linear or jira, the tracker's names for every method state (items: backlog, todo, in_progress, in_review, done, canceled; projects: later, next, now, done, dropped); the time box in days (default 7); and where the project's verification set is defined.
3. Ask the user, in one AskUserQuestion, only for what the documentation and repository leave open. Never guess a tracker's state names.
4. Write {configmod.PATH} (schema: {ROOT}/schema/work-item-source.schema.json; the backend's mapping: {ROOT}/docs/mappings/), then run `work-item config validate` and fix what it reports. The file is committed, so every worktree shares it; credentials never go in it.
5. If the project's CLAUDE.md states the method's rules itself (task workflow, issue template, hard rules), tell the user: they would apply twice, and moving onto the plugin includes removing them.

Mention once that setup is pending if the user's request is unrelated; do not run any work-item verb other than config until the file exists."""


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
# Seconds the board reads may take in all, well inside the hook's 15 s: a
# socket timeout bounds neither DNS nor a request's sum of reads, and a hook
# killed at its limit prints nothing — not even the rules.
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
            "to it with `task-marker.sh rebind`, which the user's approval of the item prompts.")


def status(cfg, tree):
    """This tree's binding and the in-flight work, as context text."""
    git_dir = gitutil.git_dir(tree)
    mine = marker.in_git_dir(git_dir) if git_dir else {}
    out, unknown = [], mine is None
    if unknown:
        # Never let an unreadable marker read as an unbound tree.
        out.append(f"This tree's task marker ({os.path.join(git_dir, 'task.txt')}) could not be "
                   "read, so which item it is bound to is unknown. Check it with "
                   "`task-marker.sh get` before planning or starting anything.")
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
                   "tree's marker, so one may equally be claimed by nobody. Check `task-marker.sh list` "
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
    if not configmod.exists(tree):
        return setup_brief(tree)
    try:
        cfg = configmod.load(tree)
    except ValueError as e:
        return (f"The work plugin's {configmod.PATH} is invalid: {one_line(e)}. The board cannot be "
                "read until it is fixed; fix it first and confirm with `work-item config validate`.")
    return rules(cfg) + "\n## Now\n\n" + status(cfg, tree)


def subagent_start(payload):
    tree = session_tree(payload)
    try:
        cfg = configmod.load(tree)
    except (FileNotFoundError, ValueError):
        return ""
    return rules(cfg)


def emit(event, text):
    if not text:
        return ""
    return json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}})
