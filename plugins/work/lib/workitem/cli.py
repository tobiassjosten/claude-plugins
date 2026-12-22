"""`work-item`: the verbs skills and hooks call, whatever the tracker.

Output is JSON on stdout (`--format text` for people). A failure prints a JSON
object with `error`, `message` and, for an unsupported verb, `instead`, the
message also going to stderr, and exits with the code in errors.py — the exit
code is the contract.
"""

import argparse
import json
import os
import shlex
import sys

from . import config as configmod
from . import doctor, gitutil, marker, queue
from .backends import for_config
from .errors import Unsupported, Usage, WorkItemError
from .model import IN_FLIGHT, ITEM_STATES, OPEN, PROJECT_STATES


def _states(value, allowed):
    states = [s.strip() for s in value.split(",") if s.strip()]
    for state in states:
        if state not in allowed:
            raise argparse.ArgumentTypeError(f"{state!r} is not one of {', '.join(allowed)}")
    return states


def item_states(value):
    return _states(value, ITEM_STATES)


def project_states(value):
    return _states(value, PROJECT_STATES)


def parser():
    p = argparse.ArgumentParser(prog="work-item", description=__doc__.split("\n\n")[0])
    p.add_argument("--tree", help="the work tree (default: the git tree around the current directory)")
    p.add_argument("--format", choices=("json", "text"), default="json")
    sub = p.add_subparsers(dest="verb", required=True)

    cfg = sub.add_parser("config", help="show or validate .claude/work-item-source.json, "
                                        "or compare its setup with the plugin's")
    cfg.add_argument("action", choices=("show", "validate", "setup"))

    sub.add_parser("capabilities", help="what this backend supports, and what it does instead")
    sub.add_parser("whoami", help="the current user, as the tracker knows them")

    ls = sub.add_parser("list", help="list items")
    ls.add_argument("--state", type=item_states, help="comma-separated states")
    ls.add_argument("--project")
    ls.add_argument("--mine", action="store_true")
    ls.add_argument("--query")
    ls.add_argument("--no-project", action="store_true", help="only items in no project")

    get = sub.add_parser("get", help="one item")
    get.add_argument("id")
    get.add_argument("--comments", action="store_true")

    create = sub.add_parser("create", help="file a new item")
    create.add_argument("--title", required=True)
    create.add_argument("--state", choices=ITEM_STATES)
    create.add_argument("--project")
    create.add_argument("--blocked-by", action="append", default=[])
    create.add_argument("--description-stdin", action="store_true", help="read the description from stdin")

    edit = sub.add_parser("edit", help="change an item's title, project or description")
    edit.add_argument("id")
    edit.add_argument("--title")
    group = edit.add_mutually_exclusive_group()
    group.add_argument("--project")
    group.add_argument("--no-project", action="store_true")
    edit.add_argument("--description-stdin", action="store_true")
    edit.add_argument("--no-parent", action="store_true",
                      help="take the item out of its parent (a source with a hierarchy)")
    edit.add_argument("--remove-label", action="append", default=[], metavar="NAME",
                      help="remove a label by name; repeat for several")

    move = sub.add_parser("move", help="change an item's state and read it back")
    move.add_argument("id")
    move.add_argument("state", choices=ITEM_STATES)

    claim = sub.add_parser("claim", help="move to in_progress and assign to yourself")
    claim.add_argument("id")

    release = sub.add_parser("release", help="undo a claim: unassign, and move back to todo")
    release.add_argument("id")

    comment = sub.add_parser("comment", help="comment on an item; the body is read from stdin")
    comment.add_argument("id")
    comment.add_argument("--edit", metavar="COMMENT_ID", help="replace this comment instead")

    link = sub.add_parser("link", help="add or remove a blocker")
    link.add_argument("id")
    link.add_argument("--blocked-by", required=True)
    link.add_argument("--remove", action="store_true")

    tick = sub.add_parser("tick", help="tick a checklist box by index or unique text")
    tick.add_argument("id")
    tick.add_argument("box")
    tick.add_argument("--uncheck", action="store_true")

    prep = sub.add_parser("prepare", help="create what the tracker lacks for the binding, "
                                          "such as its state labels, and report the rest")
    prep.add_argument("--check", action="store_true", help="only report; change nothing")

    q = sub.add_parser("queue", help="the ready items, in the method's selection order")
    q.add_argument("--project")

    doc = sub.add_parser("doctor", help="the board's breaches of the method, each with its fix")
    doc.add_argument("--project", help="check only this project and its items")

    proj = sub.add_parser("project", help="projects: the bets work is shaped into")
    psub = proj.add_subparsers(dest="action", required=True)
    pl = psub.add_parser("list")
    pl.add_argument("--status", type=project_states)
    pg = psub.add_parser("get")
    pg.add_argument("id")
    pc = psub.add_parser("create")
    pc.add_argument("--name", required=True)
    pc.add_argument("--status", required=True, choices=("later", "next", "now"))
    pc.add_argument("--done-when")
    pc.add_argument("--priority", type=int)
    pc.add_argument("--description-stdin", action="store_true")
    pe = psub.add_parser("edit")
    pe.add_argument("id")
    pe.add_argument("--name")
    pe.add_argument("--done-when")
    pe.add_argument("--priority", type=int)
    pe.add_argument("--start", help="YYYY-MM-DD; the method reads no project dates")
    pe.add_argument("--target", help="YYYY-MM-DD; the method reads no project dates")
    pe.add_argument("--description-stdin", action="store_true")
    pm = psub.add_parser("move")
    pm.add_argument("id")
    pm.add_argument("status", choices=PROJECT_STATES)
    pcm = psub.add_parser("comment", help="the body is read from stdin")
    pcm.add_argument("id")
    return p


def _stdin():
    return sys.stdin.read()


def load_binding(tree):
    try:
        return configmod.load(tree)
    except FileNotFoundError:
        raise Usage(f"no {configmod.PATH} in {tree}; /work:migrate sets one up")
    except ValueError as e:
        raise Usage(f"{configmod.PATH} is invalid: {e}")


def run(args):
    tree = os.path.abspath(args.tree) if args.tree else gitutil.tree_of(os.getcwd())

    if args.verb == "config":
        if args.action == "validate":
            if not configmod.exists(tree):
                raise Usage(f"no {configmod.PATH} in {tree}")
            try:
                errors = configmod.validate(configmod.read(tree))
            except ValueError as e:
                errors = [str(e)]
            if errors:
                raise Usage("invalid: " + "; ".join(errors))
            return {"valid": True, "path": configmod.PATH}
        if args.action == "setup":
            return {"recorded": load_binding(tree).setup, "current": configmod.SETUP}
        return load_binding(tree).to_dict()

    cfg = load_binding(tree)
    backend = for_config(cfg)
    v = args.verb

    if v == "capabilities":
        return backend.capabilities()
    if v == "whoami":
        return backend.whoami()
    if v == "list":
        items = backend.list_items(states=args.state, project=args.project, mine=args.mine,
                                   query=args.query, no_project=args.no_project)
        return [i.to_dict(full=False) for i in items]
    if v == "get":
        out = backend.get_item(args.id).to_dict()
        if args.comments:
            out["comments"] = [c.to_dict() for c in backend.comments(args.id)]
        return out
    if v == "create":
        description = _stdin() if args.description_stdin else ""
        return backend.create_item(args.title, description=description, state=args.state,
                                   project=args.project, blocked_by=args.blocked_by).to_dict()
    if v == "edit":
        description = _stdin() if args.description_stdin else None
        if (args.title is None and args.project is None and not args.no_project
                and description is None and not args.no_parent and not args.remove_label):
            raise Usage("nothing to change: pass --title, --project, --no-project, "
                        "--description-stdin, --no-parent or --remove-label")
        hierarchy = {}
        if args.no_parent or args.remove_label:
            if not backend.hierarchy:
                raise Unsupported(f"{backend.name} has no parent items or labels",
                                  instead=backend.NO_HIERARCHY)
            hierarchy = {"clear_parent": args.no_parent, "remove_labels": args.remove_label}
        return backend.edit_item(args.id, title=args.title, project=args.project,
                                 clear_project=args.no_project, description=description,
                                 **hierarchy).to_dict()
    if v == "move":
        return backend.move(args.id, args.state)
    if v == "claim":
        return backend.claim(args.id)
    if v == "release":
        return backend.release(args.id)
    if v == "comment":
        return backend.add_comment(args.id, _stdin(), edit=args.edit).to_dict()
    if v == "link":
        return backend.set_blocker(args.id, args.blocked_by, remove=args.remove).to_dict(full=False)
    if v == "tick":
        return backend.tick(args.id, args.box, checked=not args.uncheck)
    if v == "queue":
        # Only the Now projects' open items and the queued or claimed
        # standalone ones, the only ones the queue weighs: other projects'
        # items and years of done issues stay out of the read, and an item's
        # blocked_by already lists only its open blockers.
        only = backend.get_project(args.project).id if args.project else None
        projects = backend.list_projects()
        items = [item for p in projects if p.status == "now" and only in (None, p.id)
                 for item in backend.list_items(states=list(OPEN), project=p.id)]
        if only is None:
            items += backend.list_items(states=[s for s in OPEN if s != "backlog"],
                                        no_project=True)
        return queue.build(projects, items, marker.claimed_ids(tree), only_project=only)
    if v == "prepare":
        return backend.prepare(apply=not args.check)
    if v == "doctor":
        return _doctor(backend, cfg, tree, args.project)

    a = args.action
    if a == "list":
        return [p.to_dict(full=False) for p in backend.list_projects(statuses=args.status)]
    if a == "get":
        return backend.get_project(args.id).to_dict()
    if a == "create":
        description = _stdin() if args.description_stdin else ""
        return backend.create_project(args.name, args.status, done_when=args.done_when,
                                      description=description, priority=args.priority).to_dict()
    if a == "edit":
        description = _stdin() if args.description_stdin else None
        return backend.edit_project(args.id, name=args.name, done_when=args.done_when,
                                    description=description, priority=args.priority,
                                    start=args.start, target=args.target).to_dict()
    if a == "move":
        return backend.move_project(args.id, args.status)
    if a == "comment":
        return backend.add_project_comment(args.id, _stdin()).to_dict()
    raise Usage(f"unknown verb {v}")


def _doctor(backend, cfg, tree, project):
    """The whole open board, read once: a read that fails raises, so a board
    that could not be read never comes back as one with nothing wrong."""
    only = backend.get_project(project) if project else None
    projects = backend.list_projects()
    # For one project, only its items: the marker checks, the only ones that
    # need the rest, are skipped then.
    items = backend.list_items(states=list(OPEN), project=only.id if only else None)
    supported = backend.capabilities()["supported"]
    mine, markers = None, []
    if only is None:
        try:
            mine = {i.id for i in backend.list_items(states=list(IN_FLIGHT), mine=True)}
        except Unsupported:
            pass
        markers = marker.all_trees(tree)
    return doctor.run(
        projects, items, markers, setup=backend.setup_missing(),
        has_assignees="claim" in supported, mine=mine, this_tree=tree,
        # A source kept in the repository shows each tree its own branch's
        # items, so another tree's marker may name one this tree cannot see.
        check_other_trees=not backend.in_repository,
        only_project=only, hierarchy=backend.hierarchy,
        labels_allowed=cfg.method.get("labels", False))


def _doctor_text(result):
    lines = []
    for f in result["findings"]:
        s = f["subject"]
        name = s.get("title") or s.get("name") or ""
        # A marker finding is about a tree, or for a duplicate several; a tree
        # that cannot be located goes by its git dir.
        where = "".join(f"\n  tree: {t}" for t in s.get("trees") or [s.get("tree")] if t)
        where += "".join(f"\n  git dir: {g}" for g in s.get("git_dirs") or [s.get("git_dir")] if g)
        fix = f["fix"]
        how = (shlex.join(fix["command"]) + (f"  (in {fix['in']})" if fix.get("in") else "")
               if "command" in fix else "decide: " + fix["decide"])
        lines.append(f"{f['check']}  {s['kind']} {s['id']} {name}".rstrip()
                     + f"{where}\n  {f['message']}\n  rule: {f['rule']}\n  fix: {how}")
    if not lines:
        lines.append("no findings")
    for check, why in result["skipped"].items():
        lines.append(f"skipped {check}: {why}")
    for check, how in result.get("notes", {}).items():
        lines.append(f"note {check}: {how}")
    return "\n".join(lines)


def _text(value):
    if isinstance(value, dict) and "findings" in value and "checked" in value:
        return _doctor_text(value)
    if isinstance(value, list):
        lines = []
        for entry in value:
            if isinstance(entry, dict) and "title" in entry:
                where = f"  ({entry['project']})" if entry.get("project") else ""
                lines.append(f"{entry['id']}  [{entry.get('state', '')}]  {entry['title']}{where}")
            elif isinstance(entry, dict) and "name" in entry:
                lines.append(f"{entry['id']}  [{entry.get('status', '')}]  {entry['name']}")
            else:
                lines.append(json.dumps(entry, ensure_ascii=False))
        return "\n".join(lines)
    return json.dumps(value, indent=2, ensure_ascii=False)


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        result = run(args)
    except WorkItemError as e:
        print(json.dumps(e.to_dict(), ensure_ascii=False))
        print(f"work-item: {e.message}" + (f" (instead: {e.instead})" if e.instead else ""), file=sys.stderr)
        return e.code
    print(_text(result) if args.format == "text" else json.dumps(result, indent=2, ensure_ascii=False))
    return 0
