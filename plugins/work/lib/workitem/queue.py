"""The method's selection order, computed the same way for every tracker.

Work is only picked from Now projects. Across projects the order is project
priority (unprioritised last, then the source's own order); within a project it
is blocked-by alone, so unblocked items are interchangeable and the oldest goes
first. An item's own priority does not order the queue. Placeholders, claimed
items and items with a blocker are passed over; a backend lists only an item's
unresolved blockers, which may lie outside `items`.

In-flight work comes before any of this, but resuming it is the caller's step
(`list --mine --state in_progress,in_review`), not the queue's.
"""


def _project_key(project):
    return (project.priority is None, project.priority or 0, project.order)


def _item_key(item):
    return (item.created is None, item.created or "", item.order)


def build(projects, items, claimed, only_project=None):
    """{"ready": [...], "waiting": [...], "next_project": ...}.

    `ready` lists pickable items in order, each with its project; `waiting`
    says for each Now project why it has nothing ready, its `empty` true when
    `items` holds none of the project's — the CLI passes open items only, so a
    project with none filed yet or with every item done or canceled;
    `next_project` names the top Next project, for when nothing is ready.
    """
    now = sorted((p for p in projects if p.status == "now"), key=_project_key)
    if only_project:
        now = [p for p in now if only_project in (p.id, p.name)]

    ready, waiting = [], []
    for project in now:
        members = [i for i in items if i.project in (project.id, project.name)]
        todo = sorted((i for i in members if i.state == "todo"), key=_item_key)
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
        ready.extend({"project": project.to_dict(full=False), "item": i.to_dict(full=False)} for i in picks)
        if not picks:
            in_flight = [i.id for i in members if i.state in ("in_progress", "in_review")]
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
