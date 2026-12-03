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

SCHEMA = graphql_lite.Schema()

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

    # -- seeding ------------------------------------------------------------------

    def _uuid(self, kind):
        return f"{kind}-{next(self.ids)}"

    def state(self, name):
        return next(s for s in self.states if s["name"] == name)

    def status(self, name):
        return next(s for s in self.statuses if s["name"] == name)

    def add_project(self, name, status="In Progress", priority=0, summary="", content="",
                    sort_order=None):
        uuid = self._uuid("project")
        self.projects[uuid] = {
            "id": uuid, "slugId": f"{len(self.projects) + 1:04x}abcd", "name": name,
            "description": summary, "content": content, "priority": priority,
            "sortOrder": float(len(self.projects) if sort_order is None else sort_order),
            "startDate": None, "targetDate": None, "statusId": self.status(status)["id"],
        }
        return self.projects[uuid]

    def add_issue(self, title, state="Todo", project=None, description="", assignee=None,
                  created=None):
        uuid = self._uuid("issue")
        number = len(self.issues) + 1
        self.issues[uuid] = {
            "id": uuid, "number": number, "title": title, "description": description,
            "stateId": self.state(state)["id"], "projectId": project["id"] if project else None,
            "assigneeId": assignee, "createdAt": created or f"2026-11-{number:02d}T09:00:00.000Z",
        }
        return self.identifier(self.issues[uuid])

    def identifier(self, issue):
        return f"{self.team['key']}-{issue['number']}"

    def block(self, blocker, blocked):
        uuid = self._uuid("relation")
        self.relations[uuid] = {"id": uuid, "type": "blocks", "issueId": self._find(blocker)["id"],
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
        return next(dict(s, team=self._team()) for s in self.states if s["id"] == uuid)

    def _team(self, team=None):
        team = team or self.team
        out = dict(team)
        out["states"] = lambda args: connection([dict(s) for s in self.states], args)
        out["projects"] = lambda args: connection(
            sorted((self._project(p) for p in self.projects.values()),
                   key=lambda p: p["sortOrder"]) if team is self.team else [], args)
        return out

    def _issue(self, issue):
        out = {k: v for k, v in issue.items() if k not in ("stateId", "projectId", "assigneeId", "number")}
        out["identifier"] = self.identifier(issue)
        out["url"] = f"https://linear.app/fake/issue/{out['identifier'].lower()}"
        out["state"] = self._state(issue["stateId"])
        out["project"] = self._project(self.projects[issue["projectId"]]) if issue["projectId"] else None
        out["assignee"] = self._user(issue["assigneeId"])
        out["team"] = self._team()
        out["comments"] = lambda args: connection(
            [self._comment(c) for c in self.comments.values() if c.get("issueId") == issue["id"]], args)
        out["inverseRelations"] = lambda args: connection(
            [self._relation(r) for r in self.relations.values() if r["relatedIssueId"] == issue["id"]], args)
        return out

    def _relation(self, relation):
        return {"id": relation["id"], "type": relation["type"],
                "issue": self._issue(self.issues[relation["issueId"]]),
                "relatedIssue": self._issue(self.issues[relation["relatedIssueId"]])}

    def _project(self, project):
        out = {k: v for k, v in project.items() if k != "statusId"}
        out["url"] = f"https://linear.app/fake/project/{project['slugId']}"
        out["status"] = next(dict(s) for s in self.statuses if s["id"] == project["statusId"])
        return out

    def _comment(self, comment):
        return {"id": comment["id"], "body": comment["body"], "createdAt": comment["createdAt"],
                "user": self._user(comment["userId"])}

    # -- filters --------------------------------------------------------------------------

    def matches(self, view, condition):
        for key, value in condition.items():
            if key == "and":
                if not all(self.matches(view, c) for c in value):
                    return False
            elif key == "or":
                if not any(self.matches(view, c) for c in value):
                    return False
            elif not self._compare(view.get(key) if isinstance(view, dict) else view, key, value):
                return False
        return True

    def _compare(self, actual, key, value):
        if isinstance(value, dict) and set(value) & {"eq", "in", "eqIgnoreCase", "containsIgnoreCase", "null", "isMe"}:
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
                    ok = operand.lower() in (actual or "").lower()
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
        return {name: (lambda handler: lambda args: dict(handler(args), success=True))(handler)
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
            elif key in ("name", "description", "content", "priority", "startDate", "targetDate"):
                project[key] = value

    def _project_update(self, args):
        project = self.projects.get(args["id"])
        if project is None:
            raise Failure("Entity not found: Project")
        self._apply_project(project, args["input"])
        return {"project": self._project(project)}
