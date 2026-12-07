"""A fake Linear workspace, standing in for the backend's transport.

It holds one team's issues, projects, comments and relations in memory and
answers the backend's operations the way Linear's API does: every request is
first checked against the schema subset (a mismatch fails the test), filters
are evaluated rather than ignored, connections page, and the answer carries
only the fields the operation selected. What it cannot vouch for is Linear's
behaviour beyond the schema; that is what a live check, asked for first, is
for. Imported, never collected.
"""

import itertools

import graphql_lite

SCHEMA = graphql_lite.Schema()  # parsed once, for every fake

ITEM_STATES = [("Triage", "triage"), ("Backlog", "backlog"), ("Todo", "unstarted"),
               ("In Progress", "started"), ("In Review", "started"), ("Done", "completed"),
               ("Canceled", "canceled")]
PROJECT_STATUSES = [("Backlog", "backlog"), ("Planned", "planned"), ("In Progress", "started"),
                    ("Paused", "paused"), ("Completed", "completed"), ("Canceled", "canceled")]

# The binding that names the fake's states.
STATES = {"backlog": "Backlog", "todo": "Todo", "in_progress": "In Progress",
          "in_review": "In Review", "done": "Done", "canceled": "Canceled"}
PROJECT_STATES = {"later": "Backlog", "next": "Planned", "now": "In Progress",
                  "done": "Completed", "dropped": "Canceled"}


class Failure(Exception):
    """A GraphQL error, answered as Linear answers one."""

    def __init__(self, message, code="INPUT_ERROR"):
        super().__init__(message)
        self.code = code


def connection(items, args):
    unread = set(args) - {"first", "after", "filter"}
    assert not unread, f"the fake does not model connection arguments {sorted(unread)}"
    first = args.get("first") or 50
    start = int(args.get("after") or 0)
    page = items[start:start + first]
    return {"nodes": page, "pageInfo": {"hasNextPage": start + first < len(items),
                                        "endCursor": str(start + first)}}


class FakeLinear:
    def __init__(self, key="ENG", name="Engineering"):
        self.ids = itertools.count(1)
        self.team = {"id": "team-1", "key": key, "name": name}
        self.states = [{"id": f"state-{i}", "name": n, "type": t}
                       for i, (n, t) in enumerate(ITEM_STATES, 1)]
        self.statuses = [{"id": f"status-{i}", "name": n, "type": t}
                         for i, (n, t) in enumerate(PROJECT_STATUSES, 1)]
        self.viewer = {"id": "user-1", "name": "Tess Ter", "displayName": "tess"}
        self.users = {self.viewer["id"]: self.viewer}
        self.issues, self.projects, self.comments, self.relations = {}, {}, {}, {}
        self.extra_teams = []
        self.calls = []
        # Hooks for failure cases: a whole answer to return instead, or
        # state changes Linear accepts but an automation reverts.
        self.answer = None
        self.ignore_state_changes = False
        self.refuse = set()
        self.refuse_blockers = set()
        self.labels = {}

    # -- seeding ------------------------------------------------------------------

    def _uuid(self, kind):
        return f"{kind}-{next(self.ids)}"

    def state(self, name):
        return next(s for s in self.states if s["name"] == name)

    def status(self, name):
        return next(s for s in self.statuses if s["name"] == name)

    def add_project(self, name, status="In Progress", priority=0, summary="", content="",
                    sort_order=None, team=None):
        uuid = self._uuid("project")
        self.projects[uuid] = {
            "id": uuid, "slugId": f"{len(self.projects) + 1:04x}abcd", "name": name,
            "description": summary, "content": content, "priority": priority,
            "sortOrder": float(len(self.projects) if sort_order is None else sort_order),
            "startDate": None, "targetDate": None, "statusId": self.status(status)["id"],
            "teamId": team or self.team["id"],
        }
        return self.projects[uuid]

    def add_issue(self, title, state="Todo", project=None, description="", assignee=None,
                  created=None, team=None, parent=None, labels=()):
        uuid = self._uuid("issue")
        number = len(self.issues) + 1
        self.issues[uuid] = {
            "id": uuid, "number": number, "title": title, "description": description,
            "stateId": self.state(state)["id"], "projectId": project["id"] if project else None,
            "assigneeId": assignee, "createdAt": created or f"2026-11-{number:02d}T09:00:00.000Z",
            "teamId": team or self.team["id"],
            "parentId": self._find(parent)["id"] if parent else None,
            "labelIds": [self.label(name)["id"] for name in labels],
        }
        return self.identifier(self.issues[uuid])

    def label(self, name):
        """The workspace label called `name`, made on first use."""
        for label in self.labels.values():
            if label["name"] == name:
                return label
        uuid = self._uuid("label")
        self.labels[uuid] = {"id": uuid, "name": name}
        return self.labels[uuid]

    def _team_of(self, issue):
        return next(t for t in [self.team, *self.extra_teams] if t["id"] == issue["teamId"])

    def identifier(self, issue):
        return f"{self._team_of(issue)['key']}-{issue['number']}"

    def block(self, blocker, blocked, kind="blocks"):
        uuid = self._uuid("relation")
        self.relations[uuid] = {"id": uuid, "type": kind, "issueId": self._find(blocker)["id"],
                                "relatedIssueId": self._find(blocked)["id"]}

    def issue(self, identifier):
        return self._find(identifier)

    # -- views: what the API exposes ---------------------------------------------------

    def _find(self, ref):
        for issue in self.issues.values():
            if ref in (issue["id"], self.identifier(issue)):
                return issue
        raise Failure("Entity not found: Issue")

    def _user(self, uuid):
        return dict(self.users[uuid]) if uuid else None

    def _state(self, uuid):
        return next(dict(s) for s in self.states if s["id"] == uuid)

    def _team(self, team=None):
        team = team or self.team
        out = dict(team)
        out["states"] = lambda args: connection([dict(s) for s in self.states], args)
        # In insertion order, not Linear's manual order: the backend sorts.
        out["projects"] = lambda args: connection(
            [self._project(p) for p in self.projects.values() if p["teamId"] == team["id"]], args)
        return out

    def _issue(self, issue):
        out = {k: v for k, v in issue.items()
               if k not in ("stateId", "projectId", "assigneeId", "number", "teamId",
                            "parentId", "labelIds")}
        out["identifier"] = self.identifier(issue)
        out["url"] = f"https://linear.app/fake/issue/{out['identifier'].lower()}"
        out["state"] = self._state(issue["stateId"])
        out["project"] = self._project(self.projects[issue["projectId"]]) if issue["projectId"] else None
        out["assignee"] = self._user(issue["assigneeId"])
        out["team"] = self._team(self._team_of(issue))
        # Newest first, so the backend's own ordering is what a test sees.
        out["comments"] = lambda args: connection(
            [self._comment(c) for c in reversed(list(self.comments.values()))
             if c.get("issueId") == issue["id"]], args)
        out["inverseRelations"] = lambda args: connection(
            [self._relation(r) for r in self.relations.values() if r["relatedIssueId"] == issue["id"]], args)
        # Lazy, like the connections: a parent's view holds its children's.
        out["parent"] = lambda args: (self._issue(self.issues[issue["parentId"]])
                                      if issue["parentId"] else None)
        out["children"] = lambda args: connection(
            [self._issue(c) for c in self.issues.values() if c["parentId"] == issue["id"]], args)
        out["labels"] = lambda args: connection(
            [dict(self.labels[uuid]) for uuid in issue["labelIds"]], args)
        return out

    def _relation(self, relation):
        return {"id": relation["id"], "type": relation["type"],
                "issue": self._issue(self.issues[relation["issueId"]]),
                "relatedIssue": self._issue(self.issues[relation["relatedIssueId"]])}

    def _project(self, project):
        out = {k: v for k, v in project.items() if k not in ("statusId", "teamId")}
        out["url"] = f"https://linear.app/fake/project/{project['slugId']}"
        out["status"] = next(dict(s) for s in self.statuses if s["id"] == project["statusId"])
        return out

    def _comment(self, comment):
        return {"id": comment["id"], "body": comment["body"], "createdAt": comment["createdAt"],
                "user": self._user(comment["userId"])}

    # -- filters --------------------------------------------------------------------------

    def matches(self, view, condition):
        self._check_modelled(condition)
        for key, value in condition.items():
            # A filter on a field the views lack would read as null and match
            # nothing, silently: fail instead.
            assert key in ("and", "or") or not isinstance(view, dict) or key in view, \
                f"the fake's views have no {key!r} to filter on"
            if key == "and":
                if not all(self.matches(view, c) for c in value):
                    return False
            elif key == "or":
                if not any(self.matches(view, c) for c in value):
                    return False
            elif not self._compare(view.get(key) if isinstance(view, dict) else view, key, value):
                return False
        return True

    # The comparators the fake evaluates. Any other key of a comparator input
    # fails the test before anything is evaluated, whatever the data.
    MODELLED = {"eq", "in", "eqIgnoreCase", "containsIgnoreCase", "null", "isMe"}
    COMPARATORS = {name for t in ("StringComparator", "NullableStringComparator", "IDComparator",
                                  "EntityIdentifierIDComparator", "BooleanComparator")
                   for name in SCHEMA.types[t][1]} | {"isMe"}

    def _check_modelled(self, condition):
        """Fail on any unmodelled comparator anywhere in `condition`, before a
        null field or a failed operator could cut the evaluation short."""
        if isinstance(condition, list):
            for entry in condition:
                self._check_modelled(entry)
        elif isinstance(condition, dict):
            unmodelled = set(condition) & self.COMPARATORS - self.MODELLED
            if unmodelled:
                raise AssertionError(f"the fake does not model comparator {', '.join(sorted(unmodelled))}")
            for entry in condition.values():
                self._check_modelled(entry)

    def _compare(self, actual, key, value):
        if isinstance(value, dict) and set(value) & self.MODELLED:
            for op, operand in value.items():
                if op == "null":
                    ok = (actual is None) == operand
                elif op == "isMe":
                    ok = (actual is not None and actual["id"] == self.viewer["id"]) == operand["eq"]
                elif actual is None:
                    ok = False
                elif op == "eq":
                    ok = actual == operand
                elif op == "in":
                    ok = actual in operand
                elif op == "eqIgnoreCase":
                    ok = actual.lower() == operand.lower()
                else:
                    ok = operand.lower() in actual.lower()
                if not ok:
                    return False
            return True
        return actual is not None and self.matches(actual, value)

    # -- the API ----------------------------------------------------------------------------

    def post(self, operation, query, variables):
        op = graphql_lite.parse(query)
        assert op.name == operation, (op.name, operation)
        errors = graphql_lite.validate(SCHEMA, op, variables)
        assert not errors, errors
        self.calls.append((operation, variables))
        if self.answer is not None:
            return self.answer
        try:
            root = self._query() if op.kind == "query" else self._mutation()
            return {"data": graphql_lite.execute(op, root, variables)}
        except Failure as e:
            return {"data": None, "errors": [{"message": str(e), "extensions": {"code": e.code}}]}

    def _query(self):
        def issues(args):
            views = [self._issue(i) for i in self.issues.values()]
            return connection([v for v in views if self.matches(v, args.get("filter") or {})], args)

        def teams(args):
            views = [self._team(t) for t in [self.team, *self.extra_teams]]
            return connection([v for v in views if self.matches(v, args.get("filter") or {})], args)

        return {
            "issue": lambda args: self._issue(self._find(args["id"])),
            "issues": issues,
            "teams": teams,
            "projectStatuses": lambda args: connection([dict(s) for s in self.statuses], args),
            "viewer": dict(self.viewer),
        }

    def _mutation(self):
        def answer(name, handler):
            # A mutation named in `refuse`, or a relation from a blocker named
            # in `refuse_blockers`, is answered as Linear answers one it did not
            # apply: success false, no entity, nothing changed.
            def run(args):
                blocker = ((args.get("input") or {}).get("issueId") if name == "issueRelationCreate" else None)
                if name in self.refuse or (blocker and self.identifier(self._find(blocker)) in self.refuse_blockers):
                    return {"success": False, "issue": None, "comment": None, "project": None,
                            "issueRelation": None}
                return dict(handler(args), success=True)
            return run
        return {name: answer(name, handler)
                for name, handler in {
                    "issueCreate": self._issue_create, "issueUpdate": self._issue_update,
                    "issueRelationCreate": self._relation_create,
                    "issueRelationDelete": self._relation_delete,
                    "commentCreate": self._comment_create, "commentUpdate": self._comment_update,
                    "projectCreate": self._project_create, "projectUpdate": self._project_update,
                }.items()}

    def _issue_create(self, args):
        new = args["input"]
        assert new["teamId"] == self.team["id"]
        identifier = self.add_issue(new["title"], description=new.get("description") or "")
        issue = self._find(identifier)
        self._apply_issue(issue, new)
        return {"issue": self._issue(issue)}

    def _apply_issue(self, issue, change):
        for key, value in change.items():
            if key == "stateId":
                if not any(s["id"] == value for s in self.states):
                    raise Failure("Entity not found: WorkflowState")
                if not self.ignore_state_changes:
                    issue["stateId"] = value
            elif key == "projectId":
                if value is not None and value not in self.projects:
                    raise Failure("Entity not found: Project")
                issue["projectId"] = value
            elif key == "parentId":
                if value is not None:
                    self._find(value)
                issue["parentId"] = value
            elif key == "removedLabelIds":
                for uuid in value:
                    if uuid not in issue["labelIds"]:
                        raise Failure("Entity not found: IssueLabel")
                issue["labelIds"] = [u for u in issue["labelIds"] if u not in value]
            elif key in ("title", "description", "assigneeId"):
                issue[key] = value

    def _issue_update(self, args):
        issue = self._find(args["id"])
        self._apply_issue(issue, args["input"])
        return {"issue": self._issue(issue)}

    def _relation_create(self, args):
        new = args["input"]
        uuid = self._uuid("relation")
        self.relations[uuid] = {"id": uuid, "type": new["type"], "issueId": self._find(new["issueId"])["id"],
                                "relatedIssueId": self._find(new["relatedIssueId"])["id"]}
        return {"issueRelation": self._relation(self.relations[uuid])}

    def _relation_delete(self, args):
        if self.relations.pop(args["id"], None) is None:
            raise Failure("Entity not found: IssueRelation")
        return {}

    def _comment_create(self, args):
        new = args["input"]
        uuid = self._uuid("comment")
        comment = {"id": uuid, "body": new["body"], "userId": self.viewer["id"],
                   "createdAt": f"2026-12-01T10:{len(self.comments):02d}:00.000Z"}
        if new.get("issueId"):
            comment["issueId"] = self._find(new["issueId"])["id"]
        elif new.get("projectId") in self.projects:
            comment["projectId"] = new["projectId"]
        else:
            raise Failure("Entity not found: Project")
        self.comments[uuid] = comment
        return {"comment": self._comment(comment)}

    def _comment_update(self, args):
        comment = self.comments.get(args["id"])
        if comment is None:
            raise Failure("Entity not found: Comment")
        comment["body"] = args["input"]["body"]
        return {"comment": self._comment(comment)}

    def _project_create(self, args):
        new = args["input"]
        assert new["teamIds"] == [self.team["id"]]
        project = self.add_project(new["name"])
        self._apply_project(project, new)
        return {"project": self._project(project)}

    def _apply_project(self, project, change):
        for key, value in change.items():
            if key == "statusId":
                if not any(s["id"] == value for s in self.statuses):
                    raise Failure("Entity not found: ProjectStatus")
                project["statusId"] = value
            elif key == "description" and value and len(value) > 255:
                raise Failure("description must be shorter than or equal to 255 characters")
            elif key in ("startDate", "targetDate") and value == "":
                raise Failure(f"{key} must be a date")
            elif key in ("name", "description", "content", "priority", "startDate", "targetDate"):
                project[key] = value

    def _project_update(self, args):
        project = self.projects.get(args["id"])
        if project is None:
            raise Failure("Entity not found: Project")
        self._apply_project(project, args["input"])
        return {"project": self._project(project)}
