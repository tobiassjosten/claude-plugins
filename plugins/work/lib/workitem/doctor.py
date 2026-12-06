"""The board's breaches of the method's fixed rules, as data.

Each finding names its check, what it is about (an item, a project or a
tree's marker), the rule in docs/method.md it breaks, and its fix: either the
exact command that repairs it, or what a person has to decide first. Nothing
here applies a fix; `work-item doctor` reports, and a skill or the user acts.

The checks read only what the CLI models. Parent items and labels are not
modelled yet, so their rules are not checked here.

The CLI reads the board and passes it in, so the item and project checks are
tested on plain records. The marker checks also read each tree's git admin
files, to tell where a tree is and whether it is gone or locked.
"""

import os
import shlex
from datetime import date

from . import marker
from .checklist import headings
from .model import IN_FLIGHT, NEEDS_PROJECT, OPEN_PROJECT

SECTIONS = ("Context", "Acceptance Criteria", "Definition of Done")

ITEM_CHECKS = ("needs-project", "todo-outside-active", "placeholder-queued",
               "in-flight-outside-now", "todo-not-ready", "in-flight-unassigned")
PROJECT_CHECKS = ("no-done-when", "now-undated", "now-overrun", "now-too-long",
                  "now-finished", "closed-with-open-items")
MARKER_CHECKS = ("marker-stale", "marker-duplicate", "marker-gone-tree", "in-flight-unbound")
CHECKS = ITEM_CHECKS + PROJECT_CHECKS + MARKER_CHECKS

RULES = {
    "needs-project": "method.md § Every queued or worked item belongs to a project",
    "todo-outside-active": "method.md § Definition of Ready",
    "placeholder-queued": "method.md § Placeholders",
    "in-flight-outside-now": "method.md § Working and closing a project",
    "todo-not-ready": "method.md § Definition of Ready",
    "in-flight-unassigned": "method.md § The lifecycle",
    "no-done-when": "method.md § A project is a finite bet",
    "now-undated": "method.md § Project status is the roadmap",
    "now-overrun": "method.md § A project is a finite bet",
    "now-too-long": "method.md § A project is a finite bet",
    "now-finished": "method.md § Working and closing a project",
    "closed-with-open-items": "method.md § Working and closing a project",
    "marker-stale": "method.md § Trees and the task marker",
    "marker-duplicate": "method.md § Trees and the task marker",
    "marker-gone-tree": "method.md § Trees and the task marker",
    "in-flight-unbound": "method.md § Trees and the task marker",
}


def _subject_item(item):
    out = {"kind": "item", "id": item.id, "title": item.title}
    if item.url or item.path:
        out["url" if item.url else "path"] = item.url or item.path
    return out


def _subject_project(project):
    out = {"kind": "project", "id": project.id, "name": project.name}
    if project.url or project.path:
        out["url" if project.url else "path"] = project.url or project.path
    return out


def _finding(check, subject, message, fix):
    return {"check": check, "subject": subject, "message": message,
            "rule": RULES[check], "fix": fix}


def _command(*argv, where=None):
    out = {"command": list(argv)}
    if where:
        out["in"] = where
    return out


def _decide(text):
    return {"decide": text}


def _day(value):
    """A YYYY-MM-DD date at the start of `value`, or None when it holds none."""
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _unclaim(item_id, has_assignees, to):
    """How to undo an item's claim and put it in state `to`: in its source,
    and in the tree whose marker binds it."""
    steps = ([f"`work-item release {item_id}`"]  # unassigns, back to todo
             + ([f"`work-item move {item_id} {to}`"] if to != "todo" else [])
             if has_assignees else [f"`work-item move {item_id} {to}`"])
    return ", then ".join(steps + ["`task-marker clear` in the tree that holds it"])


def _project_of(item, projects):
    for project in projects:
        if item.project in (project.id, project.name):
            return project
    return None


def _item_findings(items, projects, has_assignees):
    out = []
    for item in items:
        project = _project_of(item, projects) if item.project else None
        status = project.status if project else None
        subject = _subject_item(item)

        if item.state in NEEDS_PROJECT and not item.project:
            fix = (_command("work-item", "move", item.id, "backlog") if item.state == "todo"
                   else _decide("which now project it belongs to (`work-item edit "
                                f"{item.id} --project <project>`)"))
            out.append(_finding("needs-project", subject,
                                f"{item.state} but in no project", fix))

        if item.state == "todo" and status == "later":
            out.append(_finding("todo-outside-active", subject,
                                "todo in a later project, which queues nothing",
                                _command("work-item", "move", item.id, "backlog")))

        if item.is_placeholder() and item.state != "backlog":
            fix = (_command("work-item", "move", item.id, "backlog") if item.state == "todo"
                   else _decide("whether its material is there: remove the placeholder note, "
                                "or undo its claim and move it back to the backlog ("
                                + _unclaim(item.id, has_assignees, "backlog") + ")"))
            out.append(_finding("placeholder-queued", subject,
                                f"a placeholder in {item.state}; it stays in the backlog until "
                                "its material is there", fix))

        if item.state in IN_FLIGHT and status in ("next", "later"):
            # A later project queues nothing, so its item goes to the backlog.
            to = "backlog" if status == "later" else "todo"
            out.append(_finding("in-flight-outside-now", subject,
                                f"{item.state} in a {status} project",
                                _decide(f"promote the project `{project.name}` to now, or undo "
                                        f"the claim ({_unclaim(item.id, has_assignees, to)})")))

        if item.state == "todo" and not item.is_placeholder():
            present = headings(item.description)
            missing = [s for s in SECTIONS if s.lower() not in present]
            if missing:
                out.append(_finding("todo-not-ready", subject,
                                    "todo without " + ", ".join(missing),
                                    _decide("write the missing sections, or `work-item move "
                                            f"{item.id} backlog`")))

        if has_assignees and item.state in IN_FLIGHT and not item.assignee:
            out.append(_finding("in-flight-unassigned", subject,
                                f"{item.state} with no assignee",
                                _decide(f"who holds it: claim it, or `work-item release {item.id}`")))
    return out


def _project_findings(projects, items, today, timebox_days):
    out = []
    for project in projects:
        subject = _subject_project(project)
        members = [i for i in items if i.project in (project.id, project.name)]

        if project.status in OPEN_PROJECT and not (project.done_when or "").strip():
            out.append(_finding("no-done-when", subject, f"a {project.status} project with no done-when",
                                _decide(f"its outcome (`work-item project edit {project.id} "
                                        "--done-when <outcome>`)")))

        if project.status == "now":
            start, target = _day(project.start), _day(project.target)
            if not start or not target:
                problems = [f"no {n} date" if not raw else f"a {n} date `{raw}` that is not "
                            "YYYY-MM-DD"
                            for n, raw, d in (("start", project.start, start),
                                              ("target", project.target, target)) if not d]
                out.append(_finding("now-undated", subject, "now with " + " and ".join(problems),
                                    _decide(f"the dates (`work-item project edit {project.id} "
                                            "--start <YYYY-MM-DD> --target <YYYY-MM-DD>`)")))
            if target and target < today:
                out.append(_finding("now-overrun", subject,
                                    f"its target {target.isoformat()} has passed",
                                    _decide("re-slice it: what is left becomes a new project or "
                                            "goes back to the pool")))
            if start and target and (target - start).days > timebox_days:
                out.append(_finding("now-too-long", subject,
                                    f"{(target - start).days} days from start to target, over the "
                                    f"{timebox_days}-day time box",
                                    _decide("slice it into projects that each fit the time box")))
            if not members:
                out.append(_finding("now-finished", subject, "now with no open item left",
                                    _decide("check its done-when with the user, then `work-item "
                                            f"project move {project.id} done`, or file what "
                                            "is missing")))

        if project.status in ("done", "dropped") and members:
            ids = ", ".join(i.id for i in members)
            out.append(_finding("closed-with-open-items", subject,
                                f"{project.status} but still holds open items: {ids}",
                                _decide("move them to another project or the backlog, cancel "
                                        "them, or reopen the project")))
    return out


def _marker_findings(markers, items, mine, this_tree, check_other_trees):
    out = []
    open_ids = {i.id for i in items}
    seen = {}
    for fields in markers:
        if marker.is_adhoc(fields):
            continue
        ident = fields.get("ID", "")
        tree = marker.tree_of(fields)
        # A tree that cannot be located is named by its git dir instead.
        subject = ({"kind": "marker", "id": ident, "tree": tree} if tree is not None
                   else {"kind": "marker", "id": ident, "git_dir": fields.get("GIT_DIR", "")})
        if fields.get("TITLE"):
            subject["title"] = fields["TITLE"]
        if marker.gone(fields):
            # git prunes no locked tree, so the lock goes first; the lock may be
            # a session's that outlived it, or the user's on purpose.
            fix = (_decide("whether its lock still matters "
                           f"(`git worktree unlock {shlex.quote(tree)}`, "
                           "then `git worktree prune`)")
                   if os.path.exists(os.path.join(fields.get("GIT_DIR", ""), "locked"))
                   else _command("git", "worktree", "prune"))
            out.append(_finding("marker-gone-tree", subject,
                                "its tree's directory is gone; the marker claims nothing", fix))
            continue
        seen.setdefault(ident, []).append(subject)
        own = (tree is not None and this_tree is not None
               and os.path.realpath(tree) == os.path.realpath(this_tree))
        if ident not in open_ids and (own or check_other_trees):
            # `task-marker clear` acts on the tree it runs in, so it is given
            # only for a tree that can be named.
            fix = (_command("task-marker", "clear", where=tree) if tree is not None
                   else _decide(f"its tree cannot be located; remove {subject['git_dir']}/task.txt "
                                "by hand once you know which tree it was"))
            out.append(_finding("marker-stale", subject,
                                "names an item that is not open on the board", fix))
    for ident, holders in seen.items():
        if len(holders) > 1:
            dup = {"kind": "marker", "id": ident,
                   "trees": [h["tree"] for h in holders if "tree" in h]}
            git_dirs = [h["git_dir"] for h in holders if "git_dir" in h]
            if git_dirs:
                dup["git_dirs"] = git_dirs
            out.append(_finding("marker-duplicate", dup,
                                f"{len(holders)} trees' markers name one item",
                                _decide("which tree holds it; clear the others' markers")))
    if mine is not None:
        bound = {f.get("ID") for f in markers if not marker.is_adhoc(f) and not marker.gone(f)}
        for item in items:
            if item.id in mine and item.state in IN_FLIGHT and item.id not in bound:
                out.append(_finding("in-flight-unbound", _subject_item(item),
                                    f"{item.state}, assigned to you, and no tree's marker names it",
                                    _decide(f"resume it (`/work:next {item.id}`) or `work-item "
                                            f"release {item.id}`")))
    return out


def run(projects, items, markers, today, timebox_days, has_assignees, mine,
        this_tree=None, check_other_trees=True, only_project=None):
    """{"findings": [...], "checked": [...], "skipped": {check: why},
    "notes": {check: how it was narrowed}}.

    `items` are the board's open items; `markers` are `marker.all_trees`
    records; `mine` is the set of in-flight ids assigned to the user, or None
    when the backend cannot say. `check_other_trees` is false for a source kept
    in the repository, where another tree's item may live only on its branch.
    `only_project` narrows the item and project checks to one project, and
    skips the marker checks, which are about the whole repository.
    """
    skipped = {}
    if not has_assignees:
        skipped["in-flight-unassigned"] = "this backend records no assignee"
    if only_project is not None:
        projects = [only_project]
        items = [i for i in items if i.project in (only_project.id, only_project.name)]
        for check in MARKER_CHECKS:
            skipped[check] = "the repository's markers are checked without --project"
    elif mine is None:
        skipped["in-flight-unbound"] = "this backend cannot tell which items are yours"
    notes = {}
    if only_project is None and not check_other_trees:
        notes["marker-stale"] = ("judged for this tree's marker only: each tree sees its own "
                                 "branch's copy of the source, so run doctor in the others")

    findings = (_item_findings(items, projects, has_assignees)
                + _project_findings(projects, items, today, timebox_days))
    if only_project is None:
        findings += _marker_findings(markers, items, mine, this_tree, check_other_trees)
    return {
        "findings": findings,
        "checked": [c for c in CHECKS if c not in skipped],
        "skipped": skipped,
        "notes": notes,
    }
