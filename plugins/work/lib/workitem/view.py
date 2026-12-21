"""`project-view`: one project's work at a glance, with the command that moves
each item on where one does.

It joins three things no single command shows together: the board (through the
backend's verbs, as `work-item` reads it), the task markers that tie trees to
items, and each tree's review records (`review-state`, `review-diff`). It only
reads. A board read that fails raises, so an unreadable board is never shown as
an empty project; a tree whose review state cannot be read says so on its item
rather than passing for clean.

`gather` does the reading and `build` the judging, which is pure, the way
queue.build is, so the sections are tested without a tracker or a tree.
"""

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from datetime import date

from . import gitutil, marker
from .backends import for_config
from .cli import load_binding
from .errors import NotFound, Usage, WorkItemError
from .model import IN_FLIGHT, OPEN, PLACEHOLDER, RESOLVED
from .queue import item_key

BIN = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "bin")

SECTIONS = (
    ("ship_next", "Ship next"),
    ("in_progress", "In progress"),
    ("waiting", "Waiting on you"),
    ("upcoming", "Upcoming"),
    ("backlog", "Backlog"),
    ("stale", "Stale"),
)

# Where a marker's tree sits, which decides how a finishing skill reaches it:
# `/work:ship <id>` and `/work:polish <id>` resolve their target only among the
# linked worktrees under <main>/.claude/worktrees/ (workspace-tree.md, §
# Targeting a tree from the main checkout); any other tree runs them bare, from
# inside it.
TASK_TREE, MAIN, OTHER = "task", "main", "other"


class Ambiguous(Usage):
    """No project named and several to infer: `choices` lists them, so a
    caller can ask which one was meant."""

    def __init__(self, message, choices):
        super().__init__(message)
        self.choices = choices

    def to_dict(self):
        return dict(super().to_dict(), choices=self.choices)


# -- tracker text --------------------------------------------------------------

# C0, DEL, C1, and the format characters that could hide, rewrite or reorder
# text on its way to a terminal: the same classes work-status's clean() strips.
_CONTROL = re.compile(
    "[\x00-\x1f\x7f-\x9f\u00ad\u061c\u180e\u200b-\u200f\u2028-\u202e"
    "\u2060-\u2064\u2066-\u206f\ufeff\ufff9-\ufffb\U000e0000-\U000e007f]")


def clean(text):
    """`text` on one line, every control and format character a space."""
    return " ".join(_CONTROL.sub(" ", str(text or "")).split())


def _md(text):
    """Cleaned text that cannot open or close Markdown link or code syntax."""
    return re.sub(r"([\\\[\]`*_<>])", r"\\\1", clean(text))


def _code(text):
    return "`" + clean(text).replace("`", "'") + "`"


def _link(title, url):
    title = _md(title) or "(untitled)"
    url = clean(url)
    if url and re.fullmatch(r"[^\s()<>]+", url):
        return f"[{title}]({url})"
    return title


def _where(record):
    """`url` and `path` of an item or project, each only when it has one."""
    return {k: v for k, v in (("url", record.url), ("path", record.path)) if v}


# -- review records ------------------------------------------------------------

_FIELD = re.compile(r"\b([a-z-]+)=(\S+)")


def _fields(line):
    return dict(_FIELD.findall(line))


def _lines(text):
    r"""`text`'s lines split on \n alone, as review-state's grep validates them:
    str.splitlines() also breaks on a lone \r, U+2028 and the like, which would
    read a line of free text as a record of its own. So the records are read
    with newline="", which leaves a lone \r in place. A CRLF ending is read as
    LF too, a leniency of this reader's own: review-state refuses any \r."""
    return [line[:-1] if line.endswith("\r") else line for line in (text or "").split("\n")]


def parse_ledger(text):
    """The (tree, from) pairs of the ledger's `converged:` entries."""
    out = []
    for line in _lines(text):
        if line.startswith("- converged: "):
            f = _fields(line)
            out.append((f.get("tree"), f.get("from")))
    return out


def parse_rounds(text, base):
    """The `round:` records with `base=` `base`, in order: each its `kind` and
    its counts as ints. A record with another base belongs to an earlier
    change."""
    out = []
    for line in _lines(text):
        fields = _fields(line)
        if line.startswith("- round: ") and fields.get("base") == base:
            record = {k: int(v) for k, v in fields.items()
                      if k not in ("base", "tree") and v.isdigit()}
            record["kind"] = fields.get("kind", "")
            out.append(record)
    return out


def open_defects(rounds):
    """Defects the last full review and the delta checks after it left
    neither fixed nor rejected: a clean delta check reads only the fixes, so
    it does not close what its full review left open. A record from before
    defects-fixed= existed cannot tell, so it counts none open."""
    fulls = [i for i, r in enumerate(rounds or []) if r.get("kind") == "full"]
    total = 0
    for r in (rounds or [])[fulls[-1] if fulls else 0:]:
        if "defects-fixed" in r:
            total += max(0, r.get("defects", 0) - r.get("rejected", 0) - r["defects-fixed"])
    return total


def review_state(tree):
    """{"converged": [(tree, from)…], "rounds": [{...}…], "snapshot",
    "base"} for the tree, or {"error": reason} when its records cannot be
    read. `base` is the FROM `/work:polish` stamps its records with, as
    `review-diff --from` prints it; None when there is nothing to review, so no
    record matches. Where it is the empty tree (no history shared with the
    target) `converged` is left empty, since `/work:ship` reviews such a change
    whatever the ledger says. It takes `origin/<default>` instead where a trunk
    project's tree pushed its branch under its own name, so there a record
    shown as converged may not spare it a review."""

    def run(*args):
        out = subprocess.run(args, cwd=tree, capture_output=True, text=True, timeout=60)
        return out.returncode, out.stdout.strip(), out.stderr.strip()

    def read(command):
        code, path, err = run(os.path.join(BIN, "review-state"), command)
        if code == 1:
            return ""
        if code != 0:
            raise OSError(err or f"review-state {command} exited {code}")
        # newline="": the text as written, for _lines to split as grep does.
        with open(path, encoding="utf-8", newline="") as f:
            return f.read()

    def must(*args):
        code, out, err = run(*args)
        if code != 0 or not out:
            raise OSError(err or " ".join(os.path.basename(a) for a in args[:2]) + " failed")
        return out

    try:
        ledger, rounds = read("ledger"), read("rounds")
        snapshot = must(os.path.join(BIN, "review-diff"), "--tree")
        code, base, err = run(os.path.join(BIN, "review-diff"), "--from")
        if code == 1:
            base = None
        elif code != 0 or not base:
            raise OSError(err or f"review-diff --from exited {code}")
        elif base == must("git", "hash-object", "-t", "tree", os.devnull):
            ledger = ""
    except (OSError, UnicodeDecodeError, subprocess.SubprocessError) as e:
        return {"error": str(e) or e.__class__.__name__}
    return {"converged": parse_ledger(ledger), "rounds": parse_rounds(rounds, base),
            "snapshot": snapshot, "base": base}


# -- judging -------------------------------------------------------------------


# A marker that claims an item but whose tree git cannot locate: its claim holds
# (marker.gone), so the item is neither here nor elsewhere.
UNLOCATED = object()
UNLOCATED_NOTE = "its tree cannot be located (task-marker list shows it as ?)"


def _review(state):
    """(how the last review ended, open defects) for a tree's review state:
    None for no tree here, UNLOCATED for a tree that cannot be found."""
    if state is None:
        return "no tree on this machine", 0
    if state is UNLOCATED:
        return UNLOCATED_NOTE, 0
    if "error" in state:
        return "review state unreadable: " + state["error"], 0
    mine = [t for t, f in state["converged"] if f == state["base"]]
    if state["snapshot"] in mine:
        return "converged", 0
    n = open_defects(state["rounds"])
    if n:
        return f"{n} open defect" + ("s" if n != 1 else ""), n
    if mine:
        return "changed since the review", 0
    if state["rounds"]:
        return "reviewed, not converged", 0
    return "not reviewed", 0


_MARKER_REST = re.compile(r"^[\s*_>]*" + re.escape(PLACEHOLDER) + r"[\s*_]*(?:[—–-][\s*_]*placeholder)?(?:[\s*_]*(?:[:;,—–]+|[.-]+(?=[\s*_]|$)))*[\s*_]*",
                          re.I)


def waits_on(item):
    """What a placeholder waits on: the text after its Not ready marker in the
    description's opening line; else, when that line holds only the marker,
    the description's next line that is not a heading; else the text after
    the marker in the title; "placeholder" when none says anything."""
    lines = [line.strip() for line in item.description.splitlines() if line.strip()]
    if lines and _MARKER_REST.match(lines[0]):
        rest = _MARKER_REST.sub("", lines[0]).strip(" *_")
        if rest:
            return rest
        following = next((line for line in lines[1:] if not line.startswith("#")), "")
        if following:
            return following.strip(" *_")
    if _MARKER_REST.match(item.title):
        rest = _MARKER_REST.sub("", item.title).strip(" *_")
        if rest:
            return rest
    return "placeholder"


def _tree_name(item_id):
    """The task tree's name for an item, as workspace-tree.md step 5 derives it:
    the id reduced to the letters, digits, `.`, `_` and `-` EnterWorktree
    accepts, at most 64 characters."""
    return re.sub(r"[^A-Za-z0-9._-]+", "-", item_id)[:64]


def _forge(item_id, tree, place):
    """`/work:forge <id>` resumes an item from the main checkout, in place
    there or in the task tree named for it; a tree of any other name is
    resumed only by a session opened in it (next/SKILL.md, § Skip claimed
    items)."""
    own = place == TASK_TREE and os.path.basename(tree or "") == _tree_name(item_id)
    if tree and place != MAIN and not own:
        return {"command": "/work:forge", "run_in": tree}
    return {"command": f"/work:forge {item_id}"}


def _runnable(command):
    """True when `command` shows exactly as it runs: it holds no backtick,
    which a code span cannot show, and cleaning leaves it unchanged, which it
    does not for a control character or a run of spaces."""
    return "`" not in command and clean(command) == command


HELD_NOTE = "held by a running session or a lock: finish it from there"
INEXACT_NOTE = ("its command cannot be shown exactly (a backtick, control character or run "
                "of spaces in its id or tree path): run it by hand")


def _guard(command, held=False):
    """`command` as an entry's fields, or a note in its place where it would
    not run as shown: a by-id command for a held tree, whose work is the
    holding session's to finish and which is never entered from the main
    checkout (workspace-tree.md, § Targeting a tree from the main checkout,
    step 2), so ship and polish refuse it by id (step 3); or one that does not
    show exactly as it runs."""
    if held and "run_in" not in command:
        return {"note": HELD_NOTE}
    if not (_runnable(command["command"]) and _runnable(command.get("run_in", ""))):
        return {"note": INEXACT_NOTE}
    return command


def _finish(skill, item_id, tree, place):
    """The command that finishes an item in `tree`, and where to run it: from
    the main checkout by id for a task tree, else bare, inside the tree."""
    if place == TASK_TREE:
        return {"command": f"/work:{skill} {item_id}"}
    return {"command": f"/work:{skill}", "run_in": tree}


def build(project, open_items, done_items, markers, reviews, today, outside=None):
    """The view as a dict. `open_items` and `done_items` are the project's
    (done_items: done and canceled), `markers` every tree's marker as
    marker.all_trees gives them with TREE, GONE, LOCKED, HELD and PLACE added,
    `reviews` a review state per tree path, `today` an ISO date, and
    `outside` the open items outside the project that block one in it."""
    open_ids = {i.id.lower(): i for i in open_items}
    closed_ids = {i.id.lower(): i for i in done_items}
    known = dict({k.lower(): v for k, v in (outside or {}).items()}, **open_ids)
    live, stale = {}, []
    for m in markers:
        if marker.is_adhoc(m):
            continue
        key = m.get("ID", "").lower()
        item = open_ids.get(key) or closed_ids.get(key)
        if item is None:
            continue
        tree = m.get("TREE")
        out = dict({"id": item.id, "title": item.title}, **_where(item))
        if tree:
            out["tree"] = tree
        if m.get("GONE"):
            # git prunes no locked tree, so the lock goes first.
            if m.get("LOCKED"):
                out["note"] = "tree directory is gone, and the tree is locked"
                command = f"git worktree unlock {shlex.quote(tree)} && git worktree prune"
                if _runnable(command):
                    out["command"] = command
                else:
                    out["note"] += ": unlock it by hand (git worktree unlock), then git worktree prune"
            else:
                out["note"] = "tree directory is gone"
                out["command"] = "git worktree prune"
            stale.append(out)
        elif key in closed_ids:
            out["note"] = f"marker names an item that is {item.state}"
            if tree and _runnable(tree):
                # task-marker clear acts on the tree it runs in.
                out["command"] = "task-marker clear"
                out["run_in"] = tree
            elif tree:
                out["note"] += "; run task-marker clear in its tree by hand"
            else:
                out["note"] += f"; its tree cannot be located: remove {m.get('GIT_DIR', '')}/task.txt by hand"
            stale.append(out)
        else:
            live[key] = (tree, m.get("PLACE", OTHER), bool(m.get("HELD")))

    blocking = {b.lower() for i in open_items for b in i.blocked_by}
    sections = {key: [] for key, _ in SECTIONS}

    def entry(item, tree=None, **extra):
        out = dict({"id": item.id, "title": item.title, "state": item.state}, **_where(item))
        if tree:
            out["tree"] = tree
        out.update({k: v for k, v in extra.items() if v is not None})
        return out

    for item in sorted(open_items, key=item_key):
        claimed = item.id.lower() in live
        tree, place, held = live.get(item.id.lower(), (None, None, False))
        here = bool(tree)
        if item.is_placeholder():
            sections["waiting"].append(entry(item, tree, note=waits_on(item)))
        elif item.state in IN_FLIGHT:
            state = reviews.get(tree) if here else (UNLOCATED if claimed else None)
            review, n = _review(state)
            if n:
                sections["waiting"].append(entry(
                    item, tree, review=review, **(_guard(_finish("polish", item.id, tree, place), held) if here else {})))
            elif item.state == "in_review":
                sections["ship_next"].append(entry(
                    item, tree, review=review, unblocks=item.id.lower() in blocking,
                    **(_guard(_finish("ship", item.id, tree, place), held) if here else {})))
            else:
                # /work:forge <id> resumes it from the main checkout, also with
                # no tree (forge/SKILL.md, P2); an unlocated tree's claim stops
                # it.
                sections["in_progress"].append(entry(
                    item, tree, review=review, **(_guard(_forge(item.id, tree, place), held) if here or not claimed else {})))
        elif item.state == "todo" and claimed:
            sections["in_progress"].append(entry(
                item, tree, **(_guard(_forge(item.id, tree, place), held) if here else {"note": UNLOCATED_NOTE})))
        elif item.state == "todo" and item.blocked_by:
            blockers = []
            for b in item.blocked_by:
                blocker = known.get(b.lower())
                blockers.append(dict({"id": blocker.id, "title": blocker.title}, **_where(blocker))
                                if blocker else {"id": b})
            sections["upcoming"].append(entry(item, tree, blocked_by=blockers))
        elif item.state == "todo":
            sections["upcoming"].append(entry(item, tree, **_guard({"command": f"/work:forge {item.id}"})))
        elif item.state == "backlog":
            sections["backlog"].append(entry(item, tree))

    # One that others wait on first, then the oldest: sorted() is stable.
    sections["ship_next"].sort(key=lambda e: not e.get("unblocks"))
    # Ready before blocked, each oldest first.
    sections["upcoming"].sort(key=lambda e: "blocked_by" in e)
    sections["stale"] = stale

    target = (project.target or "")[:10]
    done = sum(1 for i in done_items if i.state == "done")
    head = {"id": project.id, "name": project.name, "status": project.status}
    head.update(_where(project))
    if target:
        head["target"] = target
    out = {
        "project": head,
        "done": done,
        "total": len(open_items) + done,
        "target_passed": bool(target) and target < today,
        "sections": [{"key": key, "title": title, "entries": sections[key]}
                     for key, title in SECTIONS if sections[key]],
    }
    if project.status == "now" and not open_items:
        # The closing run: its done-when checked with the user, from the main
        # checkout (forge/SKILL.md, P2).
        out["closing"] = _guard({"command": f"/work:forge {project.id}"})
    return out


def render(view, main=None):
    """The view as Markdown, tracker text cleaned. Tree paths under `main` are
    shown relative to it."""
    p = view["project"]
    head = (f"**{_link(p['name'], p.get('url') or p.get('path'))}** — "
            f"{view['done']} of {view['total']} done")
    if p.get("status") and p["status"] != "now":
        head += f" · {_md(p['status'])}"
    if p.get("target"):
        head += f" · target {_md(p['target'])}" + (" (passed)" if view["target_passed"] else "")
    lines = [head]
    closing = view.get("closing")
    if closing:
        run = _code(closing["command"]) if closing.get("command") else "`/work:forge <project id>`"
        lines += ["", "No open item left: " + run + " in the main checkout checks its done-when and closes it."
                  + ("" if closing.get("command") else " " + _md(closing["note"].capitalize() + "."))]

    def where(tree):
        if main and tree == main:
            return "the main checkout"
        if main and tree and tree.startswith(main.rstrip("/") + "/"):
            tree = os.path.relpath(tree, main)
        return _code(tree)

    for section in view["sections"]:
        lines += ["", f"### {section['title']}"]
        for e in section["entries"]:
            text = f"- {_code(e['id'])} {_link(e['title'], e.get('url') or e.get('path'))}"
            # Tracker and review text is escaped here; the blocker links and
            # tree paths below are built from escaped parts already.
            bits = [_md(b) for b in (e.get("review"), e.get("note")) if b]
            if e.get("blocked_by"):
                bits.append("blocked by " + ", ".join(
                    f"{_code(b['id'])} {_link(b['title'], b.get('url') or b.get('path'))}"
                    if b.get("title") else _code(b["id"]) for b in e["blocked_by"]))
            if e.get("tree"):
                bits.append("tree " + where(e["tree"]))
            text += "".join(" — " + b for b in bits)
            if e.get("command"):
                text += " → " + _code(e["command"])
                if e.get("run_in"):
                    text += " in " + where(e["run_in"])
            lines.append(text)
    return "\n".join(lines)


# -- reading -------------------------------------------------------------------


def _place(tree, main):
    if not tree or not main:
        return OTHER
    tree, main = os.path.realpath(tree), os.path.realpath(main)
    if tree == main:
        return MAIN
    if os.path.dirname(tree) == os.path.join(main, ".claude", "worktrees"):
        return TASK_TREE
    return OTHER


def _held(main):
    """The real paths of the task trees `task-marker trees` reports held. Empty
    when it cannot say: a by-id command for a held tree then stops on its own,
    which is no harm done."""
    try:
        out = subprocess.run([os.path.join(BIN, "task-marker"), "trees"], cwd=main,
                             capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return set()
    rows = (r.split("\t") for r in out.stdout.splitlines()) if out.returncode == 0 else ()
    return {os.path.realpath(r[1]) for r in rows if len(r) > 1 and r[0] == "held"}


def _markers(tree):
    main = gitutil.main_tree(tree)
    held = _held(main) if main else set()
    out = []
    for m in marker.all_trees(tree):
        where = marker.tree_of(m)
        m = dict(m, TREE=where, GONE=marker.gone(m), PLACE=_place(where, main),
                 LOCKED=os.path.exists(os.path.join(m.get("GIT_DIR", ""), "locked")),
                 HELD=bool(where) and os.path.realpath(where) in held)
        out.append(m)
    return out


def _choices(projects):
    return [dict({"id": p.id, "name": p.name}, **_where(p)) for p in projects]


def _resolve(backend, tree, arg, markers):
    """The project named, else the bound item's in a linked worktree, else
    the one project the repository's trees hold, else the one now project."""
    if arg:
        return backend.get_project(arg)
    projects = {}

    def project_of(item_id):
        # An id the backend cannot read (another tracker's, left from before
        # /work:migrate) or an item already closed counts for no project.
        try:
            item = backend.get_item(item_id)
        except (NotFound, Usage):
            return None
        if not item.project or item.state in RESOLVED:
            return None
        if item.project not in projects:
            projects[item.project] = backend.get_project(item.project)
        return projects[item.project]

    git_dir = gitutil.git_dir(tree)
    if git_dir != gitutil.common_dir(tree):
        own = marker.in_git_dir(git_dir) or {}
        if own.get("ID") and not marker.is_adhoc(own):
            found = project_of(own["ID"])
            if found:
                return found
    found = {}
    for m in markers:
        if not marker.is_adhoc(m) and not m["GONE"]:
            project = project_of(m["ID"])
            if project:
                found.setdefault(project.id, project)
    if len(found) == 1:
        return next(iter(found.values()))
    if found:
        raise Ambiguous("this repository's trees hold items of several projects: name one",
                        _choices(found.values()))
    now = backend.list_projects(statuses=["now"])
    if len(now) == 1:
        return now[0]
    if now:
        raise Ambiguous("no tree here holds a project's item, and several projects are now: name one",
                        _choices(now))
    raise Usage("no tree here holds a project's item, and no project is now: name one")


def gather(tree, backend, arg=None, today=None, item_id=None):
    """The view of the project named by `arg`, inferred without one, or, with
    `item_id`, of that item's project: None when the item is in no project, so
    a finishing skill shows nothing for work outside one. A resolved item still
    gets its project's view: /work:ship reads it after the move to done."""
    if item_id is not None:
        found = backend.get_item(item_id)
        if not found.project:
            return None
        project = backend.get_project(found.project)
        markers = _markers(tree)
    else:
        markers = _markers(tree)
        project = _resolve(backend, tree, arg, markers)
    open_items = backend.list_items(states=list(OPEN), project=project.id)
    done_items = backend.list_items(states=["done", "canceled"], project=project.id)
    ids = {i.id.lower() for i in open_items}
    outside = {}
    for item in open_items:
        for b in item.blocked_by:
            if b.lower() not in ids and b not in outside:
                # An id the backend cannot look up (GitHub's owner/repo#n for
                # another repository) is shown bare, like one it cannot find.
                try:
                    outside[b] = backend.get_item(b)
                except (NotFound, Usage):
                    pass
    in_flight = {i.id.lower() for i in open_items if i.state in IN_FLIGHT}
    reviews = {}
    for m in markers:
        if m["TREE"] and not m["GONE"] and m.get("ID", "").lower() in in_flight:
            reviews[m["TREE"]] = review_state(m["TREE"])
    return build(project, open_items, done_items, markers, reviews,
                 today or date.today().isoformat(), outside)


def parser():
    p = argparse.ArgumentParser(
        prog="project-view",
        description="Show one project's work — ship next, in progress, waiting on you, upcoming, "
                    "backlog and stale markers — with the command that moves each item on where "
                    "one does.")
    p.add_argument("project", nargs="?", help="a project id or name; inferred when left out")
    p.add_argument("--item", metavar="ID",
                   help="show the project of this item instead; for an item in no project, no output "
                        "(with --format json, {\"project\": null})")
    p.add_argument("--format", choices=("text", "json"), default="text",
                   help="text: Markdown for people (the default); json: for callers")
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    tree = gitutil.tree_of(os.getcwd())
    try:
        if args.item is not None and args.project:
            raise Usage("name a project or an item (--item), not both")
        if args.item is not None and not args.item.strip():
            raise Usage("--item needs an item id")
        view = gather(tree, for_config(load_binding(tree)), args.project, item_id=args.item)
    except WorkItemError as e:
        print(json.dumps(e.to_dict(), ensure_ascii=False))
        print(f"project-view: {e.message}", file=sys.stderr)
        return e.code
    if view is None:
        if args.format == "json":
            print(json.dumps({"project": None}))
        return 0
    if args.format == "json":
        print(json.dumps(view, indent=2, ensure_ascii=False))
    else:
        print(render(view, gitutil.main_tree(tree)))
    return 0
