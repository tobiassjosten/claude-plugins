"""A fake GitHub repository with a Projects board, standing in for the github
backend's transport.

It holds one repository's issues, milestones, labels, comments and
dependencies and one board's Status field in memory, and answers the backend's
GraphQL operations the way GitHub's API does: every request is first checked
against the schema subset (a mismatch fails the test), filters are evaluated
rather than ignored, connections page, and the answer carries only the fields
the operation selected. The milestone writes, which GitHub takes through REST
only, and label creation are answered as REST answers them. What it cannot
vouch for is GitHub's behaviour beyond the schema; that is what a live check,
asked for first, is for. Imported, never collected.
"""

import itertools
import os
from datetime import datetime, timedelta, timezone

import graphql_lite
from workitem.errors import NotFound, Usage

SCHEMA = graphql_lite.Schema(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                          "fixtures", "github-schema.graphql"))

# The binding that names the fake board's options.
STATES = {"backlog": "Backlog", "todo": "Todo", "in_progress": "In Progress",
          "in_review": "In Review", "done": "Done", "canceled": "Canceled"}
OPTIONS = ["Backlog", "Todo", "In Progress", "In Review", "Done", "Canceled"]


# Seeded timestamps count on from here, one minute apart, so they stay valid
# and in order however many are seeded.
EPOCH = datetime(2026, 11, 1, 9, 0, tzinfo=timezone.utc)


def stamp(n):
    return (EPOCH + timedelta(minutes=n)).strftime("%Y-%m-%dT%H:%M:%SZ")


class Failure(Exception):
    """A GraphQL error, answered as GitHub answers one."""

    def __init__(self, message, kind="UNPROCESSABLE"):
        super().__init__(message)
        self.kind = kind


def connection(items, args, allowed=()):
    unread = set(args) - {"first", "after", *allowed}
    assert not unread, f"the fake does not model connection arguments {sorted(unread)}"
    first = args.get("first")
    if not isinstance(first, int) or not 1 <= first <= 100:
        # GitHub refuses a connection without a page size of 1 to 100.
        raise Failure("You must provide a `first` or `last` value between 1 and 100 to "
                      "properly paginate", "MISSING_PAGINATION_BOUNDARIES")
    start = int(args.get("after") or 0)
    page = items[start:start + first]
    return {"nodes": page, "pageInfo": {"hasNextPage": start + first < len(items),
                                        "endCursor": str(start + first)}}


class FakeGitHub:
    def __init__(self, owner="acme", repo="widgets", number=1, owner_kind="User",
                 options=OPTIONS):
        self.ids = itertools.count(1)
        self.owner, self.repo, self.number, self.owner_kind = owner, repo, number, owner_kind
        self.repository = {"id": "repo-1", "nameWithOwner": f"{owner}/{repo}"}
        self.board = {"id": "board-1", "field": "field-1",
                      "options": [{"id": f"option-{i}", "name": n} for i, n in enumerate(options, 1)]}
        self.viewer = {"id": "user-1", "login": "tess", "name": "Tess Ter"}
        self.users = {self.viewer["id"]: self.viewer}
        self.issues, self.milestones, self.comments, self.labels = {}, {}, {}, {}
        # Every GraphQL operation as (name, variables), the names of the
        # mutations among them, and every REST request.
        self.calls, self.mutations, self.rest_calls = [], [], []
        # Hooks for failure cases: a whole answer to return instead, mutations
        # to refuse, the board's built-in workflow that sets Status to Done
        # whenever an issue closes, and a board without its Status field.
        self.answer = None
        self.refuse = set()
        self.close_sets_done = False
        self.status_field = True
        # Milestones come back newest first when set, as GitHub may return
        # them in any order the query does not fix.
        self.milestones_newest_first = False

    # -- seeding --------------------------------------------------------------

    def _id(self, kind):
        return f"{kind}-{next(self.ids)}"

    def option(self, name):
        return next(o for o in self.board["options"] if o["name"] == name)

    def user(self, login):
        for user in self.users.values():
            if user["login"] == login:
                return user
        user = {"id": self._id("user"), "login": login, "name": login.title()}
        self.users[user["id"]] = user
        return user

    def add_milestone(self, title, description="", due=None, state="OPEN"):
        number = len(self.milestones) + 1
        self.milestones[number] = {
            "id": self._id("milestone"), "number": number, "title": title,
            "description": description, "dueOn": due, "state": state,
            "url": f"https://github.com/{self.owner}/{self.repo}/milestone/{number}"}
        return self.milestones[number]

    def labelled(self, title, labels=(), **kw):
        """An issue as a label-only binding sees it: off any board, its
        state in its labels."""
        return self.add_issue(title, status=None, labels=labels, on_board=False, **kw)

    def add_issue(self, title, status="Todo", milestone=None, body="", assignee=None,
                  created=None, closed=None, parent=None, labels=(), on_board=True,
                  repository=None, other_boards=()):
        """`closed` is None for an open issue, else its close reason;
        `other_boards` are (board id, Status) of other boards it is on, which
        GitHub lists before this one's."""
        number = len(self.issues) + 1
        self.issues[number] = {
            "id": self._id("issue"), "number": number, "title": title, "body": body,
            "createdAt": created or stamp(number),
            "state": "CLOSED" if closed else "OPEN", "stateReason": closed,
            "milestone": milestone["number"] if milestone else None,
            "assignees": [self.user(assignee)["id"]] if assignee else [],
            "blockedBy": [], "parent": parent,
            "labels": [self.label(name)["id"] for name in labels],
            "item": self._id("item") if on_board else None,
            "status": self.option(status)["id"] if on_board and status else None,
            "repository": repository or self.repository["nameWithOwner"],
            "other_boards": list(other_boards),
        }
        return number

    def label(self, name):
        for label in self.labels.values():
            if label["name"] == name:
                return label
        label = {"id": self._id("label"), "name": name}
        self.labels[label["id"]] = label
        return label

    def block(self, blocker, blocked):
        self.issues[blocked]["blockedBy"].append(blocker)

    def _by_id(self, node_id):
        for issue in self.issues.values():
            if issue["id"] == node_id:
                return issue
        raise Failure(f"Could not resolve to a node with the global id of '{node_id}'", "NOT_FOUND")

    def _milestone_by_id(self, node_id):
        for milestone in self.milestones.values():
            if milestone["id"] == node_id:
                return milestone
        raise Failure(f"Could not resolve to a node with the global id of '{node_id}'", "NOT_FOUND")

    # -- views ----------------------------------------------------------------

    def _ref(self, issue):
        return {"id": issue["id"], "number": issue["number"], "state": issue["state"],
                "repository": {"nameWithOwner": issue["repository"]}}

    def _issue(self, issue):
        milestone = self.milestones.get(issue["milestone"]) if issue["milestone"] else None
        status = next((o["name"] for o in self.board["options"] if o["id"] == issue["status"]), None)

        def project_items(args):
            items = [{"id": f"elsewhere-{board}", "project": {"id": board},
                      "fieldValueByName": lambda a, name=name: (
                          {"__typename": "ProjectV2ItemFieldSingleSelectValue", "name": name}
                          if a["name"] == "Status" else None)}
                     for board, name in issue["other_boards"]]
            if issue["item"]:
                items.append({
                    "id": issue["item"], "project": {"id": self.board["id"]},
                    "fieldValueByName": lambda a: (
                        {"__typename": "ProjectV2ItemFieldSingleSelectValue", "name": status}
                        if a["name"] == "Status" and status else None)})
            return connection(items, args)

        return {
            "id": issue["id"], "number": issue["number"], "title": issue["title"],
            "body": issue["body"], "createdAt": issue["createdAt"], "state": issue["state"],
            # A duplicate reads as not planned unless asked for, as on GitHub.
            "stateReason": lambda args: (
                "NOT_PLANNED" if issue["stateReason"] == "DUPLICATE"
                and not args.get("enableDuplicate") else issue["stateReason"]),
            "url": f"https://github.com/{self.owner}/{self.repo}/issues/{issue['number']}",
            "milestone": ({"id": milestone["id"], "number": milestone["number"],
                           "title": milestone["title"]} if milestone else None),
            "assignees": lambda args: connection(
                [self.users[u] for u in issue["assignees"]], args),
            "blockedBy": lambda args: connection(
                [self._ref(self.issues[n]) for n in issue["blockedBy"]], args),
            "parent": self._ref(self.issues[issue["parent"]]) if issue["parent"] else None,
            "subIssues": lambda args: connection(
                [self._ref(i) for i in self.issues.values() if i["parent"] == issue["number"]], args),
            "labels": lambda args: connection([self.labels[i] for i in issue["labels"]], args),
            "projectItems": project_items,
            "comments": lambda args: connection(
                [self._comment(c) for c in self.comments.values() if c["issue"] == issue["number"]],
                args),
        }

    def _comment(self, comment):
        return {"id": comment["id"], "body": comment["body"], "createdAt": comment["createdAt"],
                "author": {"login": self.users[comment["author"]]["login"]}}

    def _issues(self, args):
        views = sorted(self.issues.values(), key=lambda i: i["createdAt"])
        views = [i for i in views if i["repository"] == self.repository["nameWithOwner"]]
        assert args.get("orderBy") in (None, {"field": "CREATED_AT", "direction": "ASC"})
        if args.get("states"):
            views = [i for i in views if i["state"] in args["states"]]
        filters = args.get("filterBy") or {}
        unread = set(filters) - {"milestoneNumber", "assignee"}
        assert not unread, f"the fake does not model issue filters {sorted(unread)}"
        if "milestoneNumber" in filters:
            # GitHub's own reading: null is no milestone, "*" any milestone.
            wanted = filters["milestoneNumber"]
            views = [i for i in views
                     if (i["milestone"] is None if wanted is None
                         else i["milestone"] is not None if wanted == "*"
                         else str(i["milestone"]) == wanted)]
        if "assignee" in filters:
            views = [i for i in views
                     if any(self.users[u]["login"] == filters["assignee"] for u in i["assignees"])]
        return connection([self._issue(i) for i in views], args,
                          allowed=("states", "filterBy", "orderBy"))

    def _repository(self, args):
        if (args["owner"], args["name"]) != (self.owner, self.repo):
            raise Failure(f"Could not resolve to a Repository with the name "
                          f"'{args['owner']}/{args['name']}'.", "NOT_FOUND")

        def issue(a):
            found = self.issues.get(a["number"])
            if not found or found["repository"] != self.repository["nameWithOwner"]:
                raise Failure(f"Could not resolve to an issue or pull request with the number "
                              f"of {a['number']}.", "NOT_FOUND")
            return self._issue(found)

        def milestones(a):
            assert a.get("states") == ["OPEN", "CLOSED"], a
            nodes = list(self.milestones.values())
            if self.milestones_newest_first:
                nodes.reverse()
            return connection(nodes, a, allowed=("states",))

        return dict(self.repository, issue=issue, issues=self._issues, milestones=milestones,
                    labels=lambda a: connection(list(self.labels.values()), a))

    def _owner(self, args):
        if args["login"] != self.owner:
            return None

        def project(a):
            if a["number"] != self.number:
                raise Failure(f"Could not resolve to a ProjectV2 with the number {a['number']}.",
                              "NOT_FOUND")
            return {"id": self.board["id"], "field": lambda f: (
                {"__typename": "ProjectV2SingleSelectField", "id": self.board["field"],
                 "options": self.board["options"]}
                if f["name"] == "Status" and self.status_field else None)}

        return {"__typename": self.owner_kind, "login": self.owner, "projectV2": project}

    # -- the transport --------------------------------------------------------

    def post(self, operation, query, variables):
        op = graphql_lite.parse(query)
        assert op.name == operation, (op.name, operation)
        errors = graphql_lite.validate(SCHEMA, op, variables)
        assert not errors, errors
        self.calls.append((operation, variables))
        if op.kind == "mutation":
            self.mutations.append(operation)
        if self.answer is not None:
            return self.answer
        try:
            root = self._query() if op.kind == "query" else self._mutation()
            return {"data": graphql_lite.execute(op, root, variables, SCHEMA)}
        except Failure as e:
            return {"data": None, "errors": [{"type": e.kind, "message": str(e)}]}

    def rest(self, method, path, body=None):
        self.rest_calls.append((method, path, body))
        if method == "POST" and path == f"/repos/{self.owner}/{self.repo}/labels":
            assert set(body) <= {"name", "color", "description"} and len(body["color"]) == 6, body
            if any(label["name"].casefold() == body["name"].casefold()
                   for label in self.labels.values()):
                raise Usage("GitHub refused the change (Validation Failed)")
            return dict(self.label(body["name"]), color=body["color"])
        base = f"/repos/{self.owner}/{self.repo}/milestones"
        assert set(body or {}) <= {"title", "state", "description", "due_on"}, body
        if (body or {}).get("title") and any(
                m["title"] == body["title"] for m in self.milestones.values()
                if path == base or path != f"{base}/{m['number']}"):
            raise Usage("GitHub refused the change (Validation Failed)")
        if method == "POST" and path == base:
            milestone = self.add_milestone(body["title"], body.get("description") or "")
            self._patch(milestone, body)
            return {"number": milestone["number"], "title": milestone["title"]}
        if method == "PATCH" and path.startswith(base + "/"):
            milestone = self.milestones.get(int(path.rsplit("/", 1)[1]))
            if not milestone:
                raise NotFound(f"GitHub has no {path} visible to this token")
            self._patch(milestone, body)
            return {"number": milestone["number"], "title": milestone["title"]}
        raise AssertionError(f"the fake does not model {method} {path}")

    def _patch(self, milestone, body):
        for key, field in (("title", "title"), ("description", "description")):
            if key in body:
                milestone[field] = body[key]
        if "state" in body:
            assert body["state"] in ("open", "closed")
            milestone["state"] = body["state"].upper()
        if "due_on" in body:
            milestone["dueOn"] = body["due_on"][:10] + "T08:00:00Z" if body["due_on"] else None

    def _query(self):
        return {"repository": self._repository, "repositoryOwner": self._owner,
                "viewer": dict(self.viewer)}

    def _mutation(self):
        def answer(name, handler):
            def run(args):
                if name in self.refuse:
                    raise Failure(f"{name} was refused")
                return dict(handler(args["input"]), clientMutationId=None)
            return run
        return {name: answer(name, handler) for name, handler in {
            "createIssue": self._create, "updateIssue": self._update,
            "closeIssue": self._close, "reopenIssue": self._reopen,
            "addProjectV2ItemById": self._add_item,
            "updateProjectV2ItemFieldValue": self._set_field,
            "addComment": self._add_comment, "updateIssueComment": self._edit_comment,
            "addAssigneesToAssignable": self._assign,
            "removeAssigneesFromAssignable": self._unassign,
            "addLabelsToLabelable": self._add_labels,
            "removeLabelsFromLabelable": self._remove_labels,
            "removeSubIssue": self._remove_sub_issue,
            "addBlockedBy": self._add_blocker, "removeBlockedBy": self._remove_blocker,
        }.items()}

    def _create(self, new):
        unread = set(new) - {"repositoryId", "title", "body", "milestoneId", "labelIds"}
        assert not unread, unread
        assert new["repositoryId"] == self.repository["id"]
        milestone = self._milestone_by_id(new["milestoneId"]) if new.get("milestoneId") else None
        number = self.add_issue(new["title"], status=None, milestone=milestone,
                                body=new.get("body") or "", on_board=False)
        issue = self.issues[number]
        for label in new.get("labelIds") or ():
            assert label in self.labels, label
            issue["labels"].append(label)
        return {"issue": {"id": issue["id"], "number": number}}

    def _update(self, change):
        issue = self._by_id(change["id"])
        if "title" in change:
            issue["title"] = change["title"]
        if "body" in change:
            issue["body"] = change["body"]
        if "milestoneId" in change:
            issue["milestone"] = (self._milestone_by_id(change["milestoneId"])["number"]
                                  if change["milestoneId"] else None)
        unread = set(change) - {"id", "title", "body", "milestoneId"}
        assert not unread, unread
        return {}

    def _close(self, args):
        issue = self._by_id(args["issueId"])
        if issue["state"] == "CLOSED":
            raise Failure("Issue is already closed")
        issue["state"], issue["stateReason"] = "CLOSED", args.get("stateReason") or "COMPLETED"
        if self.close_sets_done and issue["item"]:
            issue["status"] = self.option("Done")["id"]
        return {}

    def _reopen(self, args):
        issue = self._by_id(args["issueId"])
        issue["state"], issue["stateReason"] = "OPEN", "REOPENED"
        return {}

    def _add_item(self, args):
        assert args["projectId"] == self.board["id"]
        issue = self._by_id(args["contentId"])
        if not issue["item"]:
            issue["item"] = self._id("item")
        return {"item": {"id": issue["item"]}}

    def _set_field(self, args):
        assert args["projectId"] == self.board["id"] and args["fieldId"] == self.board["field"]
        issue = next((i for i in self.issues.values() if i["item"] == args["itemId"]), None)
        if not issue:
            raise Failure("Could not resolve the project item", "NOT_FOUND")
        option = args["value"].get("singleSelectOptionId")
        assert option in {o["id"] for o in self.board["options"]}, option
        issue["status"] = option
        return {}

    def _add_comment(self, args):
        issue = self._by_id(args["subjectId"])
        comment = {"id": self._id("comment"), "issue": issue["number"], "body": args["body"],
                   "createdAt": stamp(len(self.comments)),
                   "author": self.viewer["id"]}
        self.comments[comment["id"]] = comment
        return {"commentEdge": {"node": self._comment(comment)}}

    def _edit_comment(self, args):
        comment = self.comments.get(args["id"])
        if not comment:
            raise Failure("Could not resolve the comment", "NOT_FOUND")
        comment["body"] = args["body"]
        return {"issueComment": self._comment(comment)}

    def _assign(self, args):
        issue = self._by_id(args["assignableId"])
        for user in args["assigneeIds"]:
            if user not in issue["assignees"]:
                issue["assignees"].append(user)
        return {}

    def _unassign(self, args):
        issue = self._by_id(args["assignableId"])
        issue["assignees"] = [u for u in issue["assignees"] if u not in args["assigneeIds"]]
        return {}

    def _add_labels(self, args):
        issue = self._by_id(args["labelableId"])
        for label in args["labelIds"]:
            assert label in self.labels, label
            if label not in issue["labels"]:
                issue["labels"].append(label)
        return {}

    def _remove_labels(self, args):
        issue = self._by_id(args["labelableId"])
        issue["labels"] = [label for label in issue["labels"] if label not in args["labelIds"]]
        return {}

    def _remove_sub_issue(self, args):
        parent, child = self._by_id(args["issueId"]), self._by_id(args["subIssueId"])
        assert child["parent"] == parent["number"]
        child["parent"] = None
        return {}

    def _add_blocker(self, args):
        issue, blocker = self._by_id(args["issueId"]), self._by_id(args["blockingIssueId"])
        if blocker["number"] in issue["blockedBy"]:
            raise Failure("Issue is already blocked by that issue")
        issue["blockedBy"].append(blocker["number"])
        return {}

    def _remove_blocker(self, args):
        issue, blocker = self._by_id(args["issueId"]), self._by_id(args["blockingIssueId"])
        issue["blockedBy"].remove(blocker["number"])
        return {}
