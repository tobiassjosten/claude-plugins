"""Linear as the work-item source, through its GraphQL API.

Items are the team's issues, projects its projects. The method's states map to
the team's own workflow states and project statuses by the names the config
gives (`states`, `project_states`); a name the config does not list is read by
its Linear type instead, so a team's extra state never reads as unknown. See
docs/mappings/linear.md for the whole mapping.

Every verb is a live call with the developer's personal API key (auth.py),
sent in `Authorization` verbatim, as Linear expects of a personal key. A
backend never reads the network in its constructor or in capabilities(): the
gates build one to learn its id shape and must stay local.

The operations are named (`query WorkItem…`) and use no aliases or fragments,
so the test suite can check each against Linear's published schema and answer
it from a fake (tests/linear_fake.py). Never test against a live workspace
without asking first.
"""

import http.client
import json
import re
import urllib.error
import urllib.request

from .. import auth
from ..errors import (BackendError, CredentialMissing, CredentialRejected, NotFound,
                      Usage, WorkItemError)
from ..model import ITEM_STATES, NEEDS_PROJECT, PROJECT_STATES, RESOLVED, Comment, Item, Project
from .base import DEFAULT_ID_PATTERN, Backend

API = "https://api.linear.app/graphql"

# A team given by its key, which prefixes the team's issue ids, rather than
# by its name.
KEY_RE = re.compile(r"^[A-Z][A-Z0-9]*$")

# How a state the config does not name reads, by its Linear type. A started
# state reads as in_progress, never in_review: review is a claim the user
# acts on, so only a state the config names as in_review can mean it.
ITEM_BY_TYPE = {"triage": "backlog", "backlog": "backlog", "unstarted": "todo",
                "started": "in_progress", "completed": "done", "canceled": "canceled"}
PROJECT_BY_TYPE = {"backlog": "later", "planned": "next", "started": "now",
                   "paused": "later", "completed": "done", "canceled": "dropped"}

# What a Linear personal API key starts with. Only a value shaped like one is
# ever sent: the binding, which anyone with commit access writes, names the
# variable, and must not be able to send some other secret to Linear.
KEY_PREFIX = "lin_api_"

# Linear's limit on a project's summary, which holds the done-when.
SUMMARY_MAX = 255

PAGE = 100
# Pages read before a listing gives up. A listing cut short would read as a
# smaller board, so running out is an error, never a silent truncation.
MAX_PAGES = 20
# Linear's project priorities: 0 none, then 1 urgent to 4 low.
PRIORITIES = range(0, 5)

ISSUE = """id identifier title description url createdAt
    state { name type }
    project { id name }
    assignee { id name displayName }
    inverseRelations(first: 50) {
      nodes { id type issue { identifier state { name type } } }
      pageInfo { hasNextPage }
    }
    parent { identifier }
    children(first: 50) { nodes { identifier } }
    labels(first: 50) { nodes { id name } pageInfo { hasNextPage } }"""

COMMENT = "id body createdAt user { name displayName }"

PROJECT = """id slugId name description content url priority sortOrder startDate targetDate
    status { name type }"""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect: following one would carry the key to wherever
    Location points, and a redirected POST loses its query anyway."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


class Transport:
    """One GraphQL request per call, to Linear's API with a personal key."""

    def __init__(self, key, timeout, url=API):
        self.key = key
        self.url = url
        self.timeout = timeout

    def post(self, operation, query, variables):
        body = json.dumps({"operationName": operation, "query": query,
                           "variables": variables}).encode()
        request = urllib.request.Request(self.url, data=body, method="POST", headers={
            "Content-Type": "application/json", "Authorization": self.key})
        try:
            with _OPENER.open(request, timeout=self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise CredentialRejected(f"Linear refused the API key (HTTP {e.code})")
            if 300 <= e.code < 400:
                raise BackendError(f"Linear answered with a redirect (HTTP {e.code}); it is not "
                                   "followed, so the key stays with the configured endpoint")
            status = e.code
            try:
                raw = e.read()
            except (http.client.HTTPException, OSError):
                raise BackendError(f"Linear answered HTTP {status}, its answer cut short")
        except (urllib.error.URLError, OSError) as e:
            reason = getattr(e, "reason", e)
            raise BackendError(f"Linear is unreachable ({reason})")
        except http.client.HTTPException as e:
            raise BackendError(f"Linear's answer was cut short ({type(e).__name__})")
        else:
            status = None
        try:
            payload = json.loads(raw)
        except ValueError:
            if status:
                raise BackendError(f"Linear answered HTTP {status}")
            raise BackendError("Linear answered with something other than JSON")
        if not isinstance(payload, dict):
            raise BackendError("Linear answered with an unexpected shape")
        return payload


def _errors(payload):
    """Raise the CLI error for a GraphQL error response."""
    errors = payload.get("errors")
    if not errors:
        return
    first = errors[0] if isinstance(errors, list) and isinstance(errors[0], dict) else {}
    extensions = first.get("extensions") if isinstance(first.get("extensions"), dict) else {}
    message = str(extensions.get("userPresentableMessage") or first.get("message") or errors)
    code = str(extensions.get("code") or "")
    if code == "AUTHENTICATION_ERROR":
        raise CredentialRejected(f"Linear refused the API key ({message})")
    if re.search(r"not found|could not find", message, re.I):
        raise NotFound(message)
    if code == "RATELIMITED":
        raise BackendError(f"Linear's rate limit was hit ({message})")
    raise BackendError(f"Linear: {message}")


def _nodes(connection):
    return (connection or {}).get("nodes") or []


def _person(user):
    user = user or {}
    return user.get("displayName") or user.get("name")


def _comment(node):
    return Comment(id=node["id"], body=node.get("body") or "", author=_person(node.get("user")),
                   created=node.get("createdAt"))


class LinearBackend(Backend):
    name = "linear"
    INSTEAD = {}
    hierarchy = True
    timeout = 10

    def __init__(self, config, transport=None):
        super().__init__(config)
        self.team = config.options["team"]
        self.auth_env = config.options["auth_env"]
        self.state_names = {k: v for k, v in config.states.items()}
        self.status_names = {k: v for k, v in config.project_states.items()}
        self._transport = transport
        self._team_node = None
        self._workflow = None
        self._statuses = None
        self._viewer = None
        self._projects = None

    def id_pattern(self):
        if KEY_RE.match(self.team):
            return re.escape(self.team) + r"-\d+"
        return DEFAULT_ID_PATTERN

    def capabilities(self):
        out = super().capabilities()
        out["notes"] = [
            "project comment posts a comment on the Linear project",
            "project priority is Linear's: 1 urgent to 4 low, 0 for none",
            "a project's done-when is its summary (Linear's short description, "
            "at most 255 characters); --description-stdin sets its content",
        ]
        return out

    def setup_missing(self):
        """The workflow states and project statuses the binding names that the
        team or the workspace lacks. None is created: a team's workflow is an
        admin's to change. A team the key cannot see raises, once."""
        self._team_id()
        out = []
        for kind, states, names, find in (
                ("workflow_state", ITEM_STATES, self.state_names, self._state_id),
                ("project_status", PROJECT_STATES, self.status_names, self._status_id)):
            for state in states:
                try:
                    find(state)
                except Usage as e:
                    out.append({"kind": kind, "name": names.get(state, ""), "for": state,
                                "creatable": False,
                                "how": e.message + "; add it in Linear's settings, or map the "
                                       "state to one that exists"})
        return out

    # -- transport -------------------------------------------------------------

    def _call(self, operation, query, variables=None):
        if self._transport is None:
            key = auth.lookup(self.auth_env, self.tree)
            where = ("set it in the environment or in .env.local (this tree's or the main "
                     "checkout's); create a personal API key in Linear under Settings → "
                     "Security → Personal API keys")
            if not key:
                raise CredentialMissing(f"{self.auth_env} is not set", instead=where)
            if not key.startswith(KEY_PREFIX):
                raise CredentialRejected(
                    f"{self.auth_env} does not hold a Linear personal API key (one starts "
                    f"{KEY_PREFIX}), so it is not sent",
                    instead="replace its value with a personal API key from Linear's Settings → "
                            "Security → Personal API keys")
            self._transport = Transport(key, timeout=self.timeout)
        payload = self._transport.post(operation, query, variables or {})
        _errors(payload)
        data = payload.get("data")
        if not isinstance(data, dict):
            raise BackendError("Linear answered without data")
        return data

    def _mutate(self, operation, query, variables, field):
        result = self._call(operation, query, variables).get(field) or {}
        if not result.get("success"):
            raise BackendError(f"Linear did not apply the change ({operation})")
        return result

    # -- the team and its vocabulary ---------------------------------------------

    def _one_team(self, data):
        """The single team node the answer's `teams` holds."""
        teams = _nodes(data.get("teams"))
        if not teams:
            raise Usage(f"no Linear team {self.team!r} is visible to this API key (linear.team in "
                        "the binding; give the team's key or name)")
        if len(teams) > 1:
            raise Usage(f"{self.team!r} names more than one Linear team; give its key")
        return teams[0]

    def _too_many(self, what, narrow):
        return BackendError(f"more than {MAX_PAGES * PAGE} {what}; a read is refused rather "
                            f"than cut short. {narrow}")

    def _team_filter(self):
        """The team by its key when `team` is shaped like one, else by name:
        never both, so a listing can't take in two teams' issues."""
        if KEY_RE.match(self.team):
            return {"key": {"eq": self.team}}
        return {"name": {"eqIgnoreCase": self.team}}

    def _team_id(self):
        if self._team_node is None:
            data = self._call("WorkItemTeam", """
query WorkItemTeam($filter: TeamFilter) {
  teams(filter: $filter, first: 2) {
    nodes { id key name states(first: 100) { nodes { id name type } } }
  }
}""", {"filter": self._team_filter()})
            self._team_node = self._one_team(data)
            self._workflow = _nodes(self._team_node.get("states"))
        return self._team_node["id"]

    def _state_id(self, state):
        self._team_id()
        name = self.state_names.get(state, "")
        for node in self._workflow:
            if node["name"].casefold() == name.casefold():
                return node["id"]
        raise Usage(f"the team has no workflow state named {name!r} (states.{state} in the binding)")

    def _item_state(self, node):
        name = (node or {}).get("name") or ""
        for state, mapped in self.state_names.items():
            if mapped.casefold() == name.casefold():
                return state
        return ITEM_BY_TYPE.get((node or {}).get("type"), "backlog")

    def _status_id(self, status):
        if self._statuses is None:
            data = self._call("WorkItemProjectStatuses", """
query WorkItemProjectStatuses {
  projectStatuses(first: 100) { nodes { id name type } }
}""")
            self._statuses = _nodes(data.get("projectStatuses"))
        name = self.status_names.get(status, "")
        for node in self._statuses:
            if node["name"].casefold() == name.casefold():
                return node["id"]
        raise Usage(f"the workspace has no project status named {name!r} "
                    f"(project_states.{status} in the binding)")

    def _project_status(self, node):
        name = (node or {}).get("name") or ""
        for status, mapped in self.status_names.items():
            if mapped.casefold() == name.casefold():
                return status
        return PROJECT_BY_TYPE.get((node or {}).get("type"), "later")

    def _me(self):
        if self._viewer is None:
            self._viewer = self._call("WorkItemViewer", """
query WorkItemViewer { viewer { id name displayName } }""")["viewer"]
        return self._viewer

    # -- items -------------------------------------------------------------------

    def _item(self, node, order=0):
        relations = node.get("inverseRelations") or {}
        if (relations.get("pageInfo") or {}).get("hasNextPage"):
            raise BackendError(f"{node['identifier']} has more relations than one read "
                               "holds; its blockers are refused rather than cut short")
        blocked = [r["issue"]["identifier"] for r in _nodes(relations)
                   if r.get("type") == "blocks" and r.get("issue")
                   and self._item_state(r["issue"].get("state")) not in RESOLVED]
        # Children are read only to tell a parent: the first 50 say so, and
        # doctor finds the open ones by their own `parent`. Labels are read
        # whole, since their fix removes every one.
        if ((node.get("labels") or {}).get("pageInfo") or {}).get("hasNextPage"):
            raise BackendError(f"{node['identifier']} has more labels than one read holds; "
                               "they are refused rather than cut short")
        return Item(
            id=node["identifier"],
            title=node.get("title") or "",
            state=self._item_state(node.get("state")),
            project=(node.get("project") or {}).get("name"),
            blocked_by=blocked,
            parent=(node.get("parent") or {}).get("identifier"),
            children=[c["identifier"] for c in _nodes(node.get("children") or {})],
            labels=[label["name"] for label in _nodes(node.get("labels") or {})],
            created=node.get("createdAt"),
            assignee=_person(node.get("assignee")),
            description=node.get("description") or "",
            url=node.get("url"),
            order=order,
        )

    def _read_issue(self, item_id, operation, query, variables):
        """An issue query's answer, a missing issue named by `item_id`: Linear
        names only the kind of thing it could not find."""
        try:
            return self._call(operation, query, variables)
        except NotFound:
            raise NotFound(f"no Linear issue {item_id}")

    def _issue(self, item_id):
        data = self._read_issue(item_id, "WorkItemIssue", """
query WorkItemIssue($id: String!) {
  issue(id: $id) { %s }
}""" % ISSUE, {"id": item_id})
        node = data.get("issue")
        if not node:
            raise NotFound(f"no Linear issue {item_id}")
        return node

    def whoami(self):
        me = self._me()
        return {"id": me["id"], "name": me.get("displayName") or me["name"],
                "full_name": me["name"]}

    def list_items(self, states=None, project=None, mine=False, query=None, no_project=False):
        clauses = [{"team": self._team_filter()}]
        if states:
            # By the mapped names, and by type for the states the config does
            # not name; the exact method state is settled below.
            names = [self.state_names[s] for s in states if s in self.state_names]
            types = sorted({t for t, s in ITEM_BY_TYPE.items() if s in states})
            clauses.append({"or": [{"state": {"name": {"eqIgnoreCase": n}}} for n in names] +
                                  [{"state": {"type": {"in": types}}}]})
        if project:
            clauses.append({"project": {"id": {"eq": self._find_project(project)["id"]}}})
        if no_project:
            clauses.append({"project": {"null": True}})
        if mine:
            clauses.append({"assignee": {"isMe": {"eq": True}}})
        if query:
            clauses.append({"or": [{"title": {"containsIgnoreCase": query}},
                                   {"description": {"containsIgnoreCase": query}}]})
        nodes, after = [], None
        for _ in range(MAX_PAGES):
            # The team is read with the issues: an issue filter naming no team
            # matches nothing, which must not read as an empty board.
            data = self._call("WorkItemIssues", """
query WorkItemIssues($team: TeamFilter, $filter: IssueFilter, $after: String) {
  teams(filter: $team, first: 2) { nodes { id } }
  issues(filter: $filter, first: %d, after: $after) {
    nodes { %s }
    pageInfo { hasNextPage endCursor }
  }
}""" % (PAGE, ISSUE), {"team": self._team_filter(), "filter": {"and": clauses}, "after": after})
            self._one_team(data)
            connection = data.get("issues") or {}
            nodes.extend(_nodes(connection))
            info = connection.get("pageInfo") or {}
            if not info.get("hasNextPage"):
                break
            after = info.get("endCursor")
        else:
            raise self._too_many("issues", "Narrow the listing with list's --state, --project or "
                                           "--query; a project with this many open issues needs "
                                           "some moved out of it.")
        items = [self._item(node, order) for order, node in enumerate(nodes, 1)]
        return [i for i in items if not states or i.state in states]

    def get_item(self, item_id):
        return self._item(self._issue(item_id))

    def comments(self, item_id):
        out, after = [], None
        for _ in range(MAX_PAGES):
            data = self._read_issue(item_id, "WorkItemComments", """
query WorkItemComments($id: String!, $after: String) {
  issue(id: $id) {
    comments(first: %d, after: $after) {
      nodes { %s }
      pageInfo { hasNextPage endCursor }
    }
  }
}""" % (PAGE, COMMENT), {"id": item_id, "after": after})
            if not data.get("issue"):
                raise NotFound(f"no Linear issue {item_id}")
            connection = data["issue"].get("comments") or {}
            out.extend(_comment(node) for node in _nodes(connection))
            info = connection.get("pageInfo") or {}
            if not info.get("hasNextPage"):
                return sorted(out, key=lambda c: c.created or "")
            after = info.get("endCursor")
        raise self._too_many(f"comments on {item_id}", "Read them in Linear.")

    def _check_title(self, title):
        if not title.strip() or "\n" in title:
            raise Usage("a title is one non-empty line")
        return title.strip()

    def create_item(self, title, description="", state=None, project=None, blocked_by=()):
        title = self._check_title(title)
        state = state or "backlog"
        if state not in ITEM_STATES:
            raise Usage(f"{state!r} is not a state")
        if state in NEEDS_PROJECT and not project:
            raise Usage("a queued or worked item belongs to a project; pass --project, or file it as backlog")
        blockers = [self._issue(b)["id"] for b in blocked_by]
        new = {"teamId": self._team_id(), "title": title, "description": description,
               "stateId": self._state_id(state)}
        if project:
            new["projectId"] = self._find_project(project)["id"]
        created = self._mutate("WorkItemCreateIssue", """
mutation WorkItemCreateIssue($input: IssueCreateInput!) {
  issueCreate(input: $input) { success issue { id identifier } }
}""", {"input": new}, "issueCreate")["issue"]
        failed = []
        for name, blocker in zip(blocked_by, blockers):
            try:
                self._relate(blocker, created["id"])
            except WorkItemError as e:
                failed.append((name, e.message))
        if failed:
            identifier = created["identifier"]
            raise BackendError(
                f"{identifier} was created, but linking its blockers failed ("
                + "; ".join(f"{name}: {why}" for name, why in failed)
                + "); finish with " + " and ".join(
                    f"`work-item link {identifier} --blocked-by {name}`" for name, _ in failed)
                + " rather than creating it again")
        return self.get_item(created["identifier"])

    def _update(self, item_id, change):
        try:
            self._mutate("WorkItemUpdateIssue", """
mutation WorkItemUpdateIssue($id: String!, $input: IssueUpdateInput!) {
  issueUpdate(id: $id, input: $input) { success }
}""", {"id": item_id, "input": change}, "issueUpdate")
        except NotFound as e:
            # Only the issue is renamed: a project or state the input names
            # keeps Linear's own message.
            if re.search(r"\bissue\b", e.message, re.I):
                raise NotFound(f"no Linear issue {item_id}")
            raise

    def edit_item(self, item_id, title=None, project=None, clear_project=False, description=None,
                  clear_parent=False, remove_labels=()):
        change = {}
        if title is not None:
            change["title"] = self._check_title(title)
        if remove_labels:
            # By name, as get shows them: the ids are the issue's own labels'.
            ids = {label["name"]: label["id"]
                   for label in _nodes(self._issue(item_id).get("labels") or {})}
            missing = [name for name in remove_labels if name not in ids]
            if missing:
                raise Usage(f"{item_id} has no label {', '.join(missing)}")
            change["removedLabelIds"] = [ids[name] for name in remove_labels]
        if clear_parent:
            change["parentId"] = None
        if clear_project:
            if self.get_item(item_id).state in NEEDS_PROJECT:
                raise Usage("a queued or worked item belongs to a project; move it to backlog first")
            change["projectId"] = None
        elif project is not None:
            change["projectId"] = self._find_project(project)["id"]
        if description is not None:
            change["description"] = description
        self._update(item_id, change)
        return self.get_item(item_id)

    def set_state(self, item_id, state):
        if state in NEEDS_PROJECT and not self.get_item(item_id).project:
            raise Usage("a queued or worked item belongs to a project; set its project first")
        self._update(item_id, {"stateId": self._state_id(state)})

    def claim(self, item_id):
        """Refuse what can be checked before any write — an item with no
        project, a state the team lacks — so such a refusal leaves nothing
        behind on the shared board."""
        if not self.get_item(item_id).project:
            raise Usage("a queued or worked item belongs to a project; set its project first")
        self._state_id("in_progress")
        return super().claim(item_id)

    def assign_self(self, item_id):
        self._update(item_id, {"assigneeId": self._me()["id"]})

    def release(self, item_id):
        """Refuse a state the team lacks before any write, as claim does; the
        base class refuses the rest."""
        self._state_id("todo")
        return super().release(item_id)

    def unassign(self, item_id):
        self._update(item_id, {"assigneeId": None})

    def add_comment(self, item_id, body, edit=None):
        if not body.strip():
            raise Usage("an empty comment")
        if edit:
            if edit not in {c.id for c in self.comments(item_id)}:
                raise NotFound(f"no comment {edit} on {item_id}")
            node = self._mutate("WorkItemEditComment", """
mutation WorkItemEditComment($id: String!, $input: CommentUpdateInput!) {
  commentUpdate(id: $id, input: $input) {
    success comment { %s }
  }
}""" % COMMENT, {"id": edit, "input": {"body": body}}, "commentUpdate")["comment"]
        else:
            node = self._mutate("WorkItemComment", """
mutation WorkItemComment($input: CommentCreateInput!) {
  commentCreate(input: $input) {
    success comment { %s }
  }
}""" % COMMENT, {"input": {"issueId": self._issue(item_id)["id"], "body": body}},
                "commentCreate")["comment"]
        return _comment(node)

    def _relate(self, blocker_uuid, item_uuid):
        self._mutate("WorkItemBlock", """
mutation WorkItemBlock($input: IssueRelationCreateInput!) {
  issueRelationCreate(input: $input) { success }
}""", {"input": {"issueId": blocker_uuid, "relatedIssueId": item_uuid, "type": "blocks"}},
            "issueRelationCreate")

    def set_blocker(self, item_id, blocker_id, remove=False):
        item = self._issue(item_id)
        blocker = self._issue(blocker_id)
        if item["id"] == blocker["id"]:
            raise Usage("an item cannot block itself")
        self._item(item)  # refuses an issue with more relations than one read holds
        existing = [r for r in _nodes(item.get("inverseRelations"))
                    if r.get("type") == "blocks"
                    and (r.get("issue") or {}).get("identifier") == blocker["identifier"]]
        if remove:
            for relation in existing:
                self._mutate("WorkItemUnblock", """
mutation WorkItemUnblock($id: String!) {
  issueRelationDelete(id: $id) { success }
}""", {"id": relation["id"]}, "issueRelationDelete")
        elif not existing:
            self._relate(blocker["id"], item["id"])
        return self.get_item(item_id)

    # -- projects ----------------------------------------------------------------

    def _team_projects(self):
        """The team's projects in Linear's manual order, read once per run and
        again after a project changes."""
        if self._projects is None:
            self._projects = self._read_projects()
        return self._projects

    def _read_projects(self):
        out, after = [], None
        for _ in range(MAX_PAGES):
            data = self._call("WorkItemProjects", """
query WorkItemProjects($filter: TeamFilter, $after: String) {
  teams(filter: $filter, first: 2) {
    nodes {
      projects(first: %d, after: $after) {
        nodes { %s }
        pageInfo { hasNextPage endCursor }
      }
    }
  }
}""" % (PAGE, PROJECT), {"filter": self._team_filter(), "after": after})
            connection = self._one_team(data).get("projects") or {}
            out.extend(_nodes(connection))
            info = connection.get("pageInfo") or {}
            if not info.get("hasNextPage"):
                return sorted(out, key=lambda p: p.get("sortOrder") or 0)
            after = info.get("endCursor")
        raise self._too_many("projects", "Archive finished projects in Linear.")

    def _project(self, node, order=0):
        return Project(
            id=node["slugId"],
            name=node.get("name") or "",
            status=self._project_status(node.get("status")),
            priority=node.get("priority") or None,
            start=node.get("startDate"),
            target=node.get("targetDate"),
            done_when=node.get("description") or None,
            description=node.get("content") or "",
            url=node.get("url"),
            order=order,
        )

    def _find_project(self, ref):
        """The project node `ref` names: by its slug id or UUID, else by a name
        no other project shares — names are free text, so an id always wins
        and an ambiguous name is refused rather than guessed."""
        wanted = ref.strip().casefold()
        nodes = self._team_projects()
        for node in nodes:
            if wanted in (node["slugId"].casefold(), node["id"].casefold()):
                return node
        named = [node for node in nodes if (node.get("name") or "").casefold() == wanted]
        if len(named) > 1:
            raise Usage(f"{len(named)} Linear projects are named {ref!r}; give one's id "
                        "(" + ", ".join(node["slugId"] for node in named) + ")")
        if named:
            return named[0]
        raise NotFound(f"no Linear project {ref!r} in team {self.team}")

    def list_projects(self, statuses=None):
        out = [self._project(node, order) for order, node in enumerate(self._team_projects(), 1)]
        return [p for p in out if not statuses or p.status in statuses]

    def get_project(self, project_id):
        nodes = self._team_projects()
        node = self._find_project(project_id)
        return self._project(node, nodes.index(node) + 1)

    def _check_name(self, name):
        if not name.strip() or "\n" in name:
            raise Usage("a project name is one non-empty line")
        return name.strip()

    def _check_done_when(self, done_when):
        if done_when and len(done_when) > SUMMARY_MAX:
            raise Usage(f"a done-when is at most {SUMMARY_MAX} characters on Linear, where it is "
                        "the project's summary; put the rest in the description")

    def _check_priority(self, priority):
        if priority is not None and priority not in PRIORITIES:
            raise Usage("a Linear project priority is 1 (urgent) to 4 (low), or 0 for none")

    def create_project(self, name, status, done_when=None, description="", priority=None):
        name = self._check_name(name)
        if status not in ("later", "next", "now"):
            raise Usage("a new project starts later, next or now")
        self._check_priority(priority)
        self._check_done_when(done_when)
        new = {"name": name, "teamIds": [self._team_id()],
               "statusId": self._status_id(status), "content": description}
        if done_when:
            new["description"] = done_when
        if priority is not None:
            new["priority"] = priority
        self._projects = None
        created = self._mutate("WorkItemCreateProject", """
mutation WorkItemCreateProject($input: ProjectCreateInput!) {
  projectCreate(input: $input) { success project { slugId } }
}""", {"input": new}, "projectCreate")["project"]
        return self.get_project(created["slugId"])

    def _update_project(self, uuid, change):
        self._projects = None
        self._mutate("WorkItemUpdateProject", """
mutation WorkItemUpdateProject($id: String!, $input: ProjectUpdateInput!) {
  projectUpdate(id: $id, input: $input) { success }
}""", {"id": uuid, "input": change}, "projectUpdate")

    def edit_project(self, project_id, name=None, done_when=None, description=None,
                     priority=None, start=None, target=None):
        node = self._find_project(project_id)
        change = {}
        if name is not None:
            change["name"] = self._check_name(name)
        if done_when is not None:
            self._check_done_when(done_when)
            change["description"] = done_when
        if description is not None:
            change["content"] = description
        if priority is not None:
            self._check_priority(priority)
            change["priority"] = priority
        for key, value in (("startDate", start), ("targetDate", target)):
            if value is not None:
                change[key] = value or None
        self._update_project(node["id"], change)
        return self.get_project(node["slugId"])

    def set_project_status(self, project_id, status):
        node = self._find_project(project_id)
        self._update_project(node["id"], {"statusId": self._status_id(status)})

    def add_project_comment(self, project_id, body):
        if not body.strip():
            raise Usage("an empty comment")
        node = self._mutate("WorkItemProjectComment", """
mutation WorkItemProjectComment($input: CommentCreateInput!) {
  commentCreate(input: $input) {
    success comment { %s }
  }
}""" % COMMENT, {"input": {"projectId": self._find_project(project_id)["id"], "body": body}},
            "commentCreate")["comment"]
        return _comment(node)
