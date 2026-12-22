"""The method's selection order, computed the same way for every tracker.

Work is picked from standalone items — single items in no project — and from
Now projects. Standalone ready items come first, oldest first; then across
projects the order is project priority (unprioritised last, then the source's
own order), and within a project blocked-by alone, so unblocked items are
interchangeable and the oldest goes first. An item's own priority does not
order the queue. Placeholders, claimed items and items with a blocker are
passed over; a backend lists only an item's unresolved blockers, which may lie
outside `items`.

In-flight work comes before any of this, but resuming it is the caller's step
(`list --mine --state in_progress,in_review`), not the queue's.
"""


def _project_key(project):
    return (project.priority is None, project.priority or 0, project.order)


def item_key(item):
    return (item.created is None, item.created or "", item.order)


def _classify(members, claimed):
    """Split a group's todo items, oldest first, into picks and held entries,
    and list the group's in-flight ids."""
    todo = sorted((i for i in members if i.state == "todo"), key=item_key)
    picks, held = [], []
    for item in todo:
        blockers = item.blocked_by
        if item.is_placeholder():
            held.append({"id": item.id, "title": item.title, "reason": "placeholder"})
        elif item.id in claimed:
            held.append({"id": item.id, "title": item.title, "reason": "claimed by a tree"})
        elif blockers:
            held.append({"id": item.id, "title": item.title,
                         "reason": "blocked by " + ", ".join(blockers)})
        else:
            picks.append(item)
    in_flight = [i.id for i in members if i.state in ("in_progress", "in_review")]
    return picks, held, in_flight


def build(projects, items, claimed, only_project=None):
    """{"ready": [...], "waiting": [...], "next_project": ...}.

    `ready` lists pickable items in order, each with its project — null for a
    standalone item, which comes before every project's; `waiting` says for
    each Now project why it has nothing ready, its `empty` true when `items`
    holds none of the project's — the CLI passes open items only, so a project
    with none filed yet or with every item done or canceled — led, when
    standalone items are queued or claimed but none is ready, by an entry
    whose `project` is null; `next_project` names the top Next project, for
    when nothing is ready. With `only_project`, standalone items are left out.
    """
    now = sorted((p for p in projects if p.status == "now"), key=_project_key)
    if only_project:
        now = [p for p in now if only_project in (p.id, p.name)]

    ready, waiting = [], []
    # A standalone item in the backlog is the pool's, not the queue's: only
    # queued or claimed ones make a standalone group worth reporting.
    standalone = [] if only_project else [i for i in items if not i.project
                                          and i.state != "backlog"]
    if standalone:
        picks, held, in_flight = _classify(standalone, claimed)
        ready.extend({"project": None, "item": i.to_dict(full=False)} for i in picks)
        if not picks:
            waiting.append({"project": None, "held": held, "in_flight": in_flight,
                            "empty": False})

    for project in now:
        members = [i for i in items if i.project in (project.id, project.name)]
        picks, held, in_flight = _classify(members, claimed)
        ready.extend({"project": project.to_dict(full=False), "item": i.to_dict(full=False)} for i in picks)
        if not picks:
            waiting.append({
                "project": project.to_dict(full=False),
                "held": held,
                "in_flight": in_flight,
                "empty": not members,
            })

    upcoming = sorted((p for p in projects if p.status == "next"), key=_project_key)
    return {
        "ready": ready,
        "waiting": waiting,
        "next_project": upcoming[0].to_dict(full=False) if upcoming else None,
    }
