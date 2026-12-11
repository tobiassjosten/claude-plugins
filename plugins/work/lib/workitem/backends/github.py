"""GitHub as the work-item source: a repository's issues, its milestones and,
optionally, a Projects board.

Items are the repository's issues, with ids `<prefix>-<n>` for issue #n. A
closed issue's state is its close reason. An open one's is, with a board
(`github.project`), its option in the board's Status field, and without one,
its state label; either is mapped by the names the config gives (`states`), the
labels defaulting to DEFAULT_LABELS. Reading a closed issue by its close reason
means a board automation that sets Status on close can't make a canceled issue
read as done. Projects are milestones. A milestone has no status, priority or
start, so those, with the done-when, are a fixed header at the top of its
description, written and read by this backend. See docs/mappings/github.md for
the whole mapping.

Every verb is a live call with the developer's token (auth.py, else `gh auth
token`), sent as a bearer token to api.github.com only and never along a
redirect. Issues, the board and the viewer go through GraphQL; milestones, which
GraphQL has no mutations for, and the labels `prepare` creates are written
through REST. A backend never reads the network in its constructor or in
capabilities(): the gates build one to learn its id shape and must stay local.

The GraphQL operations are named and use no aliases or named fragments, so the
test suite can check each against GitHub's published schema and answer it
from a fake (tests/github_fake.py). Never test against a live repository
without asking first.
"""

import http.client
import json
import re
import shlex
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request

from .. import auth
from ..errors import (BackendError, CredentialMissing, CredentialRejected, NotFound,
                      Usage, WorkItemError)
from ..model import ITEM_STATES, NEEDS_PROJECT, OPEN_PROJECT, RESOLVED, Comment, Item, Project
from .base import Backend

API = "https://api.github.com"

# What a GitHub token starts with: a classic or fine-grained personal token,
# an OAuth token such as gh's, a user-to-server or an installation token. Only
# a value shaped like one is ever sent: the binding, which anyone with commit
# access writes, names the variable, and must not be able to send some other
# secret to GitHub.
TOKEN_PREFIXES = ("ghp_", "github_pat_", "gho_", "ghu_", "ghs_")
SCOPE_HINT = ("the token needs the repo scope, and with a Projects board (github.project) "
              "the project scope too: for gh's own, run `gh auth refresh -s project`; a "
              "fine-grained token needs Issues, and Projects for a board, read and write")

# The board field holding the item states.
STATUS_FIELD = "Status"

# Without a board, the labels holding the open states, unless `states` names
# others. An open issue with none of them reads as backlog; `states.backlog` may
# name a label too, which a move to backlog puts on. Done and canceled are close
# reasons, never labels.
DEFAULT_LABELS = {"todo": "todo", "in_progress": "in progress", "in_review": "in review"}
LABEL_STATES = ("backlog", "todo", "in_progress", "in_review")
# What an open issue on a board's done or canceled option reads as: work not
# yet closed.
OPEN_ON_RESOLVED = "in_review"
# What `work-item prepare` gives a state label it creates: grey for the
# backlog, then blues darkening as the work moves on, and a description saying
# what it means.
LABEL_LOOK = {
    "backlog": ("ededed", "work-item: in the backlog, not yet queued"),
    "todo": ("c5def5", "work-item: queued in a project, ready to pick"),
    "in_progress": ("1d76db", "work-item: claimed and being worked"),
    "in_review": ("0b3d91", "work-item: awaiting review"),
}

# The milestone description's header, in the order it is written.
HEADER = (("status", "Status"), ("priority", "Priority"), ("start", "Start"),
          ("done_when", "Done when"))
HEADER_RE = re.compile(r"^(status|priority|start|done when):[ \t]*(.*)$", re.I)
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

PAGE = 100
# Pages read before a listing gives up. A listing cut short would read as a
# smaller board, so running out is an error, never a silent truncation.
MAX_PAGES = 20

# enableDuplicate: without it GitHub reports a duplicate's reason as not
# planned.
ISSUE_BASE = """id number title body url createdAt state stateReason(enableDuplicate: true)
    milestone { id number title }
    assignees(first: 10) { nodes { id login } }
    blockedBy(first: 50) {
      nodes { number state repository { nameWithOwner } }
      pageInfo { hasNextPage }
    }
    parent { id number repository { nameWithOwner } }
    subIssues(first: 50) { nodes { number repository { nameWithOwner } } }
    labels(first: 50) { nodes { id name } pageInfo { hasNextPage } }"""

# Read only with a board: reading an issue's project items needs the token's
# project scope, which a label-only binding does without.
PROJECT_ITEMS = """
    projectItems(first: 20) {
      nodes {
        id
        project { id }
        fieldValueByName(name: "Status") {
          ... on ProjectV2ItemFieldSingleSelectValue { name }
        }
      }
      pageInfo { hasNextPage }
    }"""

COMMENT = "id body createdAt author { login }"

MILESTONE = "id number title description dueOn state url"

BOARD = """projectV2(number: $number) {
        id
        field(name: "Status") {
          ... on ProjectV2SingleSelectField { id options { id name } }
        }
      }"""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect: following one would carry the token to wherever
    Location points."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


class _NoBoard(Usage):
    """The repository is there but its board is not: what `prepare` reports
    as missing, where a repository it cannot see is the binding's error."""


class _NoStatusField(_NoBoard):
    """The board is there but has no Status field."""


def _message(payload):
    if isinstance(payload, dict) and payload.get("message"):
        return str(payload["message"])
    return ""


class Transport:
    """One request per call to GitHub's API: GraphQL through `post`, REST
    through `rest`."""

    def __init__(self, token, timeout, url=API):
        self.token = token
        self.url = url.rstrip("/")
        self.timeout = timeout

    def _send(self, method, path, body, graphql=False):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.url + path, data=data, method=method, headers={
            "Content-Type": "application/json", "Accept": "application/vnd.github+json",
            "Authorization": "bearer " + self.token, "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "work-item"})
        status = None
        try:
            with _OPENER.open(request, timeout=self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as e:
            status = e.code
            if 300 <= status < 400:
                raise BackendError(f"GitHub answered with a redirect (HTTP {status}); it is not "
                                   "followed, so the token stays with the configured endpoint")
            try:
                raw = e.read()
            except (http.client.HTTPException, OSError):
                raw = b""
            remaining = e.headers.get("X-RateLimit-Remaining") if e.headers else None
            try:
                detail = _message(json.loads(raw))
            except ValueError:
                detail = ""
            if status == 401:
                raise CredentialRejected(f"GitHub refused the token (HTTP 401{': ' + detail if detail else ''})",
                                         instead=SCOPE_HINT)
            # 429 is always a rate limit; a 403 is one when GitHub says so.
            if status == 429 or (status == 403 and (remaining == "0"
                                                    or "rate limit" in detail.lower())):
                raise BackendError(f"GitHub's rate limit was hit ({detail or f'HTTP {status}'})")
            if status == 403:
                raise CredentialRejected(f"GitHub refused the request (HTTP 403{': ' + detail if detail else ''})",
                                         instead=SCOPE_HINT)
            if status == 404:
                raise NotFound(f"GitHub has no {path} visible to this token")
            if status == 422:
                raise Usage(f"GitHub refused the change ({detail or 'HTTP 422'})")
            if not raw:
                raise BackendError(f"GitHub answered HTTP {status}, its answer cut short")
        except (urllib.error.URLError, OSError) as e:
            reason = getattr(e, "reason", e)
            raise BackendError(f"GitHub is unreachable ({reason})")
        except http.client.HTTPException as e:
            raise BackendError(f"GitHub's answer was cut short ({type(e).__name__})")
        try:
            payload = json.loads(raw)
        except ValueError:
            if status:
                raise BackendError(f"GitHub answered HTTP {status}")
            raise BackendError("GitHub answered with something other than JSON")
        # GraphQL may answer an error status with an `errors` body, which
        # _errors reads; REST's error statuses are all errors.
        if status and not (graphql and isinstance(payload, dict) and "errors" in payload):
            raise BackendError(f"GitHub answered HTTP {status}"
                               + (f": {_message(payload)}" if _message(payload) else ""))
        return payload

    def post(self, operation, query, variables):
        payload = self._send("POST", "/graphql", {"operationName": operation, "query": query,
                                                  "variables": variables}, graphql=True)
        if not isinstance(payload, dict):
            raise BackendError("GitHub answered with an unexpected shape")
        return payload

    def rest(self, method, path, body=None):
        payload = self._send(method, path, body)
        if not isinstance(payload, dict):
            raise BackendError("GitHub answered with an unexpected shape")
        return payload


def _errors(payload):
    """Raise the CLI error for a GraphQL error response."""
    errors = payload.get("errors")
    if not errors:
        return
    first = errors[0] if isinstance(errors, list) and isinstance(errors[0], dict) else {}
    message = str(first.get("message") or errors)
    kind = str(first.get("type") or "")
    if kind in ("INSUFFICIENT_SCOPES", "FORBIDDEN"):
        raise CredentialRejected(f"GitHub refused the token ({message})", instead=SCOPE_HINT)
    if kind == "NOT_FOUND":
        raise NotFound(message)
    if kind == "RATE_LIMITED":
        raise BackendError(f"GitHub's rate limit was hit ({message})")
    raise BackendError(f"GitHub: {message}")


def _gh_token():
    """gh's own token for github.com, or "" without gh or a login."""
    if not shutil.which("gh"):
        return ""
    try:
        out = subprocess.run(["gh", "auth", "token", "--hostname", "github.com"],
                             capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def _nodes(connection):
    return (connection or {}).get("nodes") or []


def _comment(node):
    return Comment(id=node["id"], body=node.get("body") or "",
                   author=(node.get("author") or {}).get("login"), created=node.get("createdAt"))


def parse_description(text):
    """({status, priority, start, done_when}, context) from a milestone's
    description: the header lines at its top, then the rest."""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    header, i = {}, 0
    while i < len(lines):
        m = HEADER_RE.match(lines[i].strip())
        if not m:
            break
        key = m.group(1).lower().replace(" ", "_")
        header[key] = m.group(2).strip()
        i += 1
    if header and i < len(lines) and not lines[i].strip():
        i += 1
    return header, "\n".join(lines[i:]).strip()


def render_description(header, context):
    lines = [f"{label}: {header[key]}" for key, label in HEADER
             if header.get(key) not in (None, "")]
    context = (context or "").strip()
    if lines and context:
        return "\n".join(lines) + "\n\n" + context + "\n"
    if lines:
        return "\n".join(lines) + "\n"
    return context + "\n" if context else ""


class GithubBackend(Backend):
    name = "github"
    INSTEAD = {
        "project_comment": "a milestone has no comments: comment on one of its issues, or "
                           "add the note to the milestone's description with "
                           "`work-item project edit --description-stdin`",
    }
    hierarchy = True
    timeout = 10

    def __init__(self, config, transport=None):
        super().__init__(config)
        options = config.options
        self.owner = options["owner"]
        self.repo = options["repo"]
        self.project_number = options.get("project")
        self.board_mode = self.project_number is not None
        self.prefix = options["prefix"]
        self.auth_env = options["auth_env"]
        if self.board_mode:
            self.state_names = dict(config.states)
        else:
            self.state_names = dict(DEFAULT_LABELS, **{
                k: v for k, v in config.states.items() if k in LABEL_STATES})
        self.issue_fields = ISSUE_BASE + (PROJECT_ITEMS if self.board_mode else "")
        self._transport = transport
        self._token_source = None
        self._board_node = None
        self._viewer = None
        self._milestones = None

    def id_pattern(self):
        return re.escape(self.prefix) + r"-\d+"

    def capabilities(self):
        out = super().capabilities()
        where = ("its Status on the Projects board" if self.board_mode else
                 "its state label (" + ", ".join(
                     f"{s}: {n!r}" for s, n in self.state_names.items()) + ")")
        out["notes"] = [
            f"items are the repository's issues; an open issue's state is {where}, a closed "
            "one's its close reason",
            "projects are milestones: status, priority, start and done-when are header "
            "lines at the top of the milestone's description, the target its due date",
            "project priority is any whole number, 1 first",
        ]
        return out

    # -- ids ------------------------------------------------------------------

    @property
    def slug(self):
        return f"{self.owner}/{self.repo}"

    def _number(self, item_id):
        text = str(item_id).strip()
        m = (re.fullmatch(re.escape(self.prefix) + r"-(\d+)", text, re.I)
             or re.fullmatch(r"#(\d+)", text))
        if not m:
            raise Usage(f"{item_id!r} is not an item id here: ids are {self.prefix}-<n>, "
                        f"for issue #n of {self.slug}")
        return int(m.group(1))

    def _ref(self, node):
        """The id of an issue node, or owner/repo#n for one in another
        repository."""
        where = ((node.get("repository") or {}).get("nameWithOwner") or self.slug)
        if where.casefold() == self.slug.casefold():
            return f"{self.prefix}-{node['number']}"
        return f"{where}#{node['number']}"

    # -- transport ------------------------------------------------------------

    def _connect(self):
        if self._transport is None:
            token = auth.lookup(self.auth_env, self.tree)
            source = self.auth_env
            if not token:
                token, source = _gh_token(), "gh auth token"
            if not token:
                raise CredentialMissing(
                    f"{self.auth_env} is not set and gh has no login for github.com",
                    instead="run `gh auth login` (and, with a Projects board, `gh auth refresh -s "
                            f"project`), or set {self.auth_env} in the environment or in "
                            ".env.local (this tree's or the main checkout's) to a token; "
                            + SCOPE_HINT)
            self._token_source = source
            if not token.startswith(TOKEN_PREFIXES):
                raise CredentialRejected(
                    f"{source} does not give a GitHub token (one starts ghp_, github_pat_, gho_, "
                    "ghu_ or ghs_), so it is not sent", instead=self._replace_hint())
            self._transport = Transport(token, timeout=self.timeout)
        return self._transport

    def _replace_hint(self):
        if self._token_source == self.auth_env:
            return (f"replace {self.auth_env}'s value with a GitHub token, or unset it to use "
                    "gh's login")
        return f"log gh in again with `gh auth login`, or set {self.auth_env} to a GitHub token"

    def _refused(self, e):
        """`e`, naming where the refused token came from: a GITHUB_TOKEN
        exported for other tools is sent before gh's own, and the fix
        differs."""
        if self._token_source is None:
            return e
        # A token refused here has a token's shape but GitHub refused it:
        # expired, revoked or without the access it needs.
        hint = (f"give {self.auth_env} a valid token with that access, or unset it to use "
                "gh's login"
                if self._token_source == self.auth_env else self._replace_hint())
        return CredentialRejected(f"{e.message}; the token came from {self._token_source}",
                                  instead=f"{e.instead}; or {hint}" if e.instead else hint)

    def _call(self, operation, query, variables=None):
        transport = self._connect()
        try:
            payload = transport.post(operation, query, variables or {})
            _errors(payload)
        except CredentialRejected as e:
            raise self._refused(e)
        data = payload.get("data")
        if not isinstance(data, dict):
            raise BackendError("GitHub answered without data")
        return data

    def _rest(self, method, path, body=None):
        transport = self._connect()
        try:
            return transport.rest(method, path, body)
        except CredentialRejected as e:
            raise self._refused(e)

    def _repo_path(self, suffix):
        """A REST path under the bound repository, its owner and name quoted."""
        return "/repos/%s/%s/%s" % (urllib.parse.quote(self.owner, safe=""),
                                    urllib.parse.quote(self.repo, safe=""), suffix)

    def _repo_vars(self, **extra):
        return dict({"owner": self.owner, "repo": self.repo}, **extra)

    # -- the board and its vocabulary -----------------------------------------

    def _board(self):
        """{repository, project, field, options}, or without a board
        {repository, labels}: the node ids the writes need, read once per
        run."""
        if self._board_node is None and not self.board_mode:
            self._board_node = self._read_labels()
        if self._board_node is None:
            try:
                data = self._call("WorkItemBoard", """
query WorkItemBoard($owner: String!, $repo: String!, $number: Int!) {
  repository(owner: $owner, name: $repo) { id }
  repositoryOwner(login: $owner) {
    ... on User {
      %s
    }
    ... on Organization {
      %s
    }
  }
}""" % (BOARD, BOARD), self._repo_vars(number=self.project_number))
            except NotFound as e:
                # One query reads both; GitHub's message names which it could
                # not resolve.
                error = _NoBoard if "ProjectV2" in e.message else Usage
                raise error(f"{e.message} (github.owner, github.repo and github.project in the "
                            "binding name the repository and its Projects board)")
            repository = data.get("repository")
            if not repository:
                raise Usage(f"no repository {self.slug} is visible to this token "
                            "(github.owner and github.repo in the binding)")
            project = (data.get("repositoryOwner") or {}).get("projectV2")
            if not project:
                raise _NoBoard(f"{self.owner} has no Projects board #{self.project_number} "
                               "visible to this token (github.project in the binding)")
            field = project.get("field") or {}
            if not field.get("id"):
                raise _NoStatusField(f"Projects board #{self.project_number} has no "
                                     f"single-select field named {STATUS_FIELD}, which holds "
                                     "the item states")
            self._board_node = {"repository": repository["id"], "project": project["id"],
                                "field": field["id"], "options": field.get("options") or []}
        return self._board_node

    def _read_labels(self):
        labels, after = [], None
        for _ in range(MAX_PAGES):
            try:
                data = self._call("WorkItemLabels", """
query WorkItemLabels($owner: String!, $repo: String!, $after: String) {
  repository(owner: $owner, name: $repo) {
    id
    labels(first: %d, after: $after) {
      nodes { id name }
      pageInfo { hasNextPage endCursor }
    }
  }
}""" % PAGE, self._repo_vars(after=after))
            except NotFound as e:
                raise Usage(f"{e.message} (github.owner and github.repo in the binding)")
            repository = data.get("repository")
            if not repository:
                raise Usage(f"no repository {self.slug} is visible to this token "
                            "(github.owner and github.repo in the binding)")
            connection = repository.get("labels") or {}
            labels.extend(_nodes(connection))
            info = connection.get("pageInfo") or {}
            if not info.get("hasNextPage"):
                return {"repository": repository["id"], "labels": labels}
            after = info.get("endCursor")
        raise BackendError(f"more than {MAX_PAGES * PAGE} labels in {self.slug}; a read is "
                           "refused rather than cut short")

    def _marker(self, state):
        """What records `state` on an open issue: the board's option id, or
        the state label's id; None for a state no label records (done,
        canceled, and backlog unless `states` names a label for it). Refuses
        a state the board or the repository lacks, before any write."""
        if self.board_mode:
            return self._option_id(state)
        # Without a board state_names holds only LABEL_STATES, so done and
        # canceled have no name.
        name = self.state_names.get(state)
        if not name:
            return None
        for label in self._board()["labels"]:
            if label["name"].casefold() == name.casefold():
                return label["id"]
        raise Usage(f"{self.slug} has no label {name!r} for the {state} state: run `work-item "
                    "prepare` to create the binding's state labels, or create this one with "
                    f"`{self._label_command(name)}`, or map states.{state} in the binding to a "
                    "label the repository has")

    def _label_command(self, name):
        """The gh command creating label `name` in the bound repository,
        quoted for a shell: the name is the binding's, which anyone with
        commit access writes."""
        return f"gh label create {shlex.quote(name)} --repo {shlex.quote(self.slug)}"

    def setup_missing(self):
        """What the board or the repository lacks for the binding. A
        repository the token cannot see fails as the binding's error."""
        if self.board_mode:
            try:
                self._board()
            except _NoStatusField as e:
                return [{"kind": "status_field", "name": STATUS_FIELD, "for": None,
                         "creatable": False, "how": e.message}]
            except _NoBoard as e:
                return [{"kind": "board", "name": f"#{self.project_number}", "for": None,
                         "creatable": False, "how": e.message}]
            out, seen = [], set()
            for state in ITEM_STATES:
                name = self.state_names.get(state, "")
                # One record per option, however many states name it.
                if name.casefold() in seen:
                    continue
                try:
                    self._option_id(state)
                except Usage:
                    seen.add(name.casefold())
                    out.append({"kind": "status_option", "name": name, "for": state,
                                "creatable": False,
                                "how": f"add the option {name!r} to the {STATUS_FIELD} field of "
                                       f"Projects board #{self.project_number} in the board's "
                                       f"field settings, or map states.{state} to an option it "
                                       "has; an option is never added through the API, which "
                                       "replaces every option and can clear the items' Status"})
            return out
        have = {label["name"].casefold() for label in self._board()["labels"]}
        out = []
        for state, name in self.state_names.items():
            if name and name.casefold() not in have:
                # One record per label, however many states name it.
                have.add(name.casefold())
                out.append({"kind": "label", "name": name, "for": state, "creatable": True,
                            "how": f"`{self._label_command(name)}`, or `work-item prepare`"})
        return out

    def create_missing(self, missing):
        created = []
        path = self._repo_path("labels")
        for entry in missing:
            if entry["kind"] != "label":
                continue
            color, description = LABEL_LOOK[entry["for"]]
            self._rest("POST", path, {"name": entry["name"], "color": color,
                                      "description": description})
            created.append({"kind": "label", "name": entry["name"], "for": entry["for"]})
        self._board_node = None
        return created

    def _state_labels(self, node):
        """(state, label node) for each state label on the issue."""
        out = []
        for label in _nodes(node.get("labels")):
            for state, name in self.state_names.items():
                if name.casefold() == label["name"].casefold():
                    out.append((state, label))
        return out

    def _option_id(self, state):
        name = self.state_names.get(state, "")
        for option in self._board()["options"]:
            if option["name"].casefold() == name.casefold():
                return option["id"]
        raise Usage(f"the board's {STATUS_FIELD} field has no option {name!r} (states.{state} "
                    "in the binding): add the option on the board, or map the state to one it has")

    def _status_state(self, name):
        for state, mapped in self.state_names.items():
            if mapped.casefold() == (name or "").casefold():
                return state
        return "backlog"

    def _board_item(self, node):
        """The issue's item on the board, or None when it is not on it."""
        items = node.get("projectItems") or {}
        project = self._board()["project"]
        for entry in _nodes(items):
            if (entry.get("project") or {}).get("id") == project:
                return entry
        if (items.get("pageInfo") or {}).get("hasNextPage"):
            raise BackendError(f"{self._ref(node)} is on more Projects boards than one read "
                               "holds; its state is refused rather than guessed")
        return None

    @staticmethod
    def _closed_state(node):
        """A closed issue's state, by its close reason."""
        return "canceled" if node.get("stateReason") in ("NOT_PLANNED", "DUPLICATE") else "done"

    def _item_state(self, node):
        if node.get("state") == "CLOSED":
            return self._closed_state(node)
        if not self.board_mode:
            # Several state labels, which a race between two moves can leave,
            # read as the furthest along; _item reports them all as the
            # item's conflicting states, which doctor's state-conflict check
            # reports.
            found = {state for state, _ in self._state_labels(node)}
            return next((s for s in reversed(LABEL_STATES) if s in found), "backlog")
        state = self._board_status(node)
        # An open issue on a resolved option was moved on the board without
        # being closed: it reads as still in review, and _item reports both
        # as its conflicting states.
        return OPEN_ON_RESOLVED if state in RESOLVED else state

    def _board_status(self, node):
        """The state the issue's board Status maps to; backlog when it is not
        on the board or its option is unmapped."""
        entry = self._board_item(node)
        if entry is None:
            return "backlog"
        return self._status_state((entry.get("fieldValueByName") or {}).get("name"))

    def _me(self):
        if self._viewer is None:
            self._viewer = self._call("WorkItemViewer", """
query WorkItemViewer { viewer { id login name } }""")["viewer"]
        return self._viewer

    # -- items ----------------------------------------------------------------

    def _item(self, node, order=0):
        ref = self._ref(node)
        blockers = node.get("blockedBy") or {}
        if (blockers.get("pageInfo") or {}).get("hasNextPage"):
            raise BackendError(f"{ref} has more blockers than one read holds; they are "
                               "refused rather than cut short")
        if ((node.get("labels") or {}).get("pageInfo") or {}).get("hasNextPage"):
            raise BackendError(f"{ref} has more labels than one read holds; they are refused "
                               "rather than cut short")
        assignees = _nodes(node.get("assignees"))
        parent = node.get("parent")
        return Item(
            id=ref,
            title=node.get("title") or "",
            state=self._item_state(node),
            project=(node.get("milestone") or {}).get("title"),
            blocked_by=[self._ref(b) for b in _nodes(blockers) if b.get("state") == "OPEN"],
            parent=self._ref(parent) if parent else None,
            # Read only to tell a parent: the first 50 say so, and doctor
            # finds the open ones by their own `parent`.
            children=[self._ref(c) for c in _nodes(node.get("subIssues"))],
            labels=self._topic_labels(node),
            conflicting_states=self._conflicting_states(node),
            created=node.get("createdAt"),
            assignee=assignees[0]["login"] if assignees else None,
            description=node.get("body") or "",
            url=node.get("url"),
            order=order,
        )

    def _topic_label_nodes(self, node):
        """The issue's label nodes but its state labels: what the method
        calls labels, which doctor reports."""
        if self.board_mode:
            return _nodes(node.get("labels"))
        stated = {label["id"] for _, label in self._state_labels(node)}
        return [label for label in _nodes(node.get("labels")) if label["id"] not in stated]

    def _topic_labels(self, node):
        return [label["name"] for label in self._topic_label_nodes(node)]

    def _conflicting_states(self, node):
        """An open issue's states when it carries more than one state label,
        in LABEL_STATES order, or when its board Status is a resolved one;
        [] otherwise."""
        if node.get("state") == "CLOSED":
            return []
        if self.board_mode:
            state = self._board_status(node)
            return [OPEN_ON_RESOLVED, state] if state in RESOLVED else []
        found = {state for state, _ in self._state_labels(node)}
        return [s for s in LABEL_STATES if s in found] if len(found) > 1 else []

    def _issue(self, item_id):
        number = self._number(item_id)
        try:
            data = self._call("WorkItemIssue", """
query WorkItemIssue($owner: String!, $repo: String!, $number: Int!) {
  repository(owner: $owner, name: $repo) {
    issue(number: $number) { %s }
  }
}""" % self.issue_fields, self._repo_vars(number=number))
        except NotFound:
            raise NotFound(f"no GitHub issue {item_id} (#{number} of {self.slug})")
        node = (data.get("repository") or {}).get("issue")
        if not node:
            raise NotFound(f"no GitHub issue {item_id} (#{number} of {self.slug})")
        return node

    def whoami(self):
        me = self._me()
        return {"id": me["id"], "name": me["login"], "full_name": me.get("name") or me["login"]}

    def list_items(self, states=None, project=None, mine=False, query=None, no_project=False):
        self._board()  # an unusable binding must not read as an empty board
        wanted = set(states or ())
        variables = self._repo_vars(states=None, filter=None, after=None)
        if wanted and not wanted & set(RESOLVED):
            variables["states"] = ["OPEN"]
        elif wanted and wanted <= set(RESOLVED):
            variables["states"] = ["CLOSED"]
        filters = {}
        if project:
            filters["milestoneNumber"] = str(self._find_project(project)["number"])
        if mine:
            filters["assignee"] = self._me()["login"]
        if filters:
            variables["filter"] = filters
        nodes = []
        for _ in range(MAX_PAGES):
            data = self._call("WorkItemIssues", """
query WorkItemIssues($owner: String!, $repo: String!, $states: [IssueState!], $filter: IssueFilters, $after: String) {
  repository(owner: $owner, name: $repo) {
    issues(first: %d, after: $after, states: $states, filterBy: $filter, orderBy: {field: CREATED_AT, direction: ASC}) {
      nodes { %s }
      pageInfo { hasNextPage endCursor }
    }
  }
}""" % (PAGE, self.issue_fields), variables)
            connection = (data.get("repository") or {}).get("issues") or {}
            nodes.extend(_nodes(connection))
            info = connection.get("pageInfo") or {}
            if not info.get("hasNextPage"):
                break
            variables["after"] = info.get("endCursor")
        else:
            raise BackendError(f"more than {MAX_PAGES * PAGE} issues; a read is refused rather "
                               "than cut short. Narrow the listing with list's --state, --project "
                               "or --mine.")
        items = [self._item(node, order) for order, node in enumerate(nodes, 1)]
        if no_project:
            items = [i for i in items if not i.project]
        if query:
            needle = query.casefold()
            items = [i for i in items
                     if needle in i.title.casefold() or needle in i.description.casefold()]
        return [i for i in items if not wanted or i.state in wanted]

    def get_item(self, item_id):
        return self._item(self._issue(item_id))

    def comments(self, item_id):
        number = self._number(item_id)
        out, after = [], None
        for _ in range(MAX_PAGES):
            try:
                data = self._call("WorkItemComments", """
query WorkItemComments($owner: String!, $repo: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $repo) {
    issue(number: $number) {
      comments(first: %d, after: $after) {
        nodes { %s }
        pageInfo { hasNextPage endCursor }
      }
    }
  }
}""" % (PAGE, COMMENT), self._repo_vars(number=number, after=after))
            except NotFound:
                raise NotFound(f"no GitHub issue {item_id} (#{number} of {self.slug})")
            issue = (data.get("repository") or {}).get("issue")
            if not issue:
                raise NotFound(f"no GitHub issue {item_id} (#{number} of {self.slug})")
            connection = issue.get("comments") or {}
            out.extend(_comment(node) for node in _nodes(connection))
            info = connection.get("pageInfo") or {}
            if not info.get("hasNextPage"):
                return sorted(out, key=lambda c: c.created or "")
            after = info.get("endCursor")
        raise BackendError(f"more than {MAX_PAGES * PAGE} comments on {item_id}; read them on "
                           "GitHub")

    def _check_title(self, title):
        if not title.strip() or "\n" in title:
            raise Usage("a title is one non-empty line")
        return title.strip()

    def _mutate(self, operation, query, variables):
        return self._call(operation, query, variables)

    def _add_to_board(self, content_id):
        board = self._board()
        data = self._mutate("WorkItemAddToBoard", """
mutation WorkItemAddToBoard($input: AddProjectV2ItemByIdInput!) {
  addProjectV2ItemById(input: $input) { item { id } }
}""", {"input": {"projectId": board["project"], "contentId": content_id}})
        item = (data.get("addProjectV2ItemById") or {}).get("item")
        if not item:
            raise BackendError("GitHub did not add the issue to the board")
        return item["id"]

    def _set_status(self, board_item_id, state):
        board = self._board()
        self._mutate("WorkItemSetStatus", """
mutation WorkItemSetStatus($input: UpdateProjectV2ItemFieldValueInput!) {
  updateProjectV2ItemFieldValue(input: $input) { clientMutationId }
}""", {"input": {"projectId": board["project"], "itemId": board_item_id,
                 "fieldId": board["field"], "value": {"singleSelectOptionId": self._option_id(state)}}})

    def _close(self, issue_id, state):
        self._mutate("WorkItemClose", """
mutation WorkItemClose($input: CloseIssueInput!) {
  closeIssue(input: $input) { clientMutationId }
}""", {"input": {"issueId": issue_id,
                 "stateReason": "COMPLETED" if state == "done" else "NOT_PLANNED"}})

    def _reopen(self, issue_id):
        self._mutate("WorkItemReopen", """
mutation WorkItemReopen($input: ReopenIssueInput!) {
  reopenIssue(input: $input) { clientMutationId }
}""", {"input": {"issueId": issue_id}})

    def _apply_state(self, node, state):
        """Record `state` on `node` — its board Status, or its state label —
        and open or close the issue to match: reopen first and close last, so
        a board automation reacting to either can't overwrite the Status this
        sets before the close reason, which a closed issue's state is read
        from, is in place. The board item is found before the reopen, so a
        refusal there changes nothing."""
        entry = self._board_item(node) if self.board_mode else None
        closed = node.get("state") == "CLOSED"
        if closed and (state not in RESOLVED or self._closed_state(node) != state):
            self._reopen(node["id"])
            closed = False
        if not self.board_mode:
            self._relabel(node, state)
            if state in RESOLVED and not closed:
                self._close(node["id"], state)
            return
        board_item_id = entry["id"] if entry else self._add_to_board(node["id"])
        self._set_status(board_item_id, state)
        if state in RESOLVED and not closed:
            self._close(node["id"], state)

    def _relabel(self, node, state):
        """Leave `state`'s label, if it has one, as the issue's only state
        label: add it, then remove the others, so the issue never reads as
        backlog in between. A resolved state keeps no state label."""
        wanted = self._marker(state)
        have = {label["id"] for _, label in self._state_labels(node)}
        if wanted and wanted not in have:
            self._mutate("WorkItemAddLabels", """
mutation WorkItemAddLabels($input: AddLabelsToLabelableInput!) {
  addLabelsToLabelable(input: $input) { clientMutationId }
}""", {"input": {"labelableId": node["id"], "labelIds": [wanted]}})
        stale = sorted(have - {wanted})
        if stale:
            self._remove_labels(node["id"], stale)

    def _remove_labels(self, issue_id, label_ids):
        self._mutate("WorkItemRemoveLabels", """
mutation WorkItemRemoveLabels($input: RemoveLabelsFromLabelableInput!) {
  removeLabelsFromLabelable(input: $input) { clientMutationId }
}""", {"input": {"labelableId": issue_id, "labelIds": label_ids}})

    def create_item(self, title, description="", state=None, project=None, blocked_by=()):
        title = self._check_title(title)
        state = state or "backlog"
        if state not in ITEM_STATES:
            raise Usage(f"{state!r} is not a state")
        if state in NEEDS_PROJECT and not project:
            raise Usage("a queued or worked item belongs to a project; pass --project, or file it as backlog")
        board = self._board()
        marker = self._marker(state)
        milestone = self._find_project(project) if project else None
        blockers = [self._issue(b) for b in blocked_by]
        new = {"repositoryId": board["repository"], "title": title, "body": description}
        if milestone:
            new["milestoneId"] = milestone["id"]
        if marker and not self.board_mode:
            # The state label goes on with the issue, in the same write.
            new["labelIds"] = [marker]
        data = self._mutate("WorkItemCreateIssue", """
mutation WorkItemCreateIssue($input: CreateIssueInput!) {
  createIssue(input: $input) { issue { id number } }
}""", {"input": new})
        created = (data.get("createIssue") or {}).get("issue")
        if not created:
            raise BackendError("GitHub did not create the issue")
        ref = f"{self.prefix}-{created['number']}"
        try:
            if self.board_mode:
                self._apply_state(dict(created, state="OPEN"), state)
            elif state in RESOLVED:
                self._close(created["id"], state)
        except WorkItemError as e:
            raise BackendError(f"{ref} was created, but setting its state failed "
                               f"({e.message}); finish with `work-item move {ref} {state}` "
                               "rather than creating it again")
        failed = []
        for name, blocker in zip(blocked_by, blockers):
            try:
                self._block(created["id"], blocker["id"])
            except WorkItemError as e:
                failed.append((name, e.message))
        if failed:
            raise BackendError(
                f"{ref} was created, but linking its blockers failed ("
                + "; ".join(f"{name}: {why}" for name, why in failed)
                + "); finish with " + " and ".join(
                    f"`work-item link {ref} --blocked-by {name}`" for name, _ in failed)
                + " rather than creating it again")
        return self.get_item(ref)

    def edit_item(self, item_id, title=None, project=None, clear_project=False, description=None,
                  clear_parent=False, remove_labels=()):
        node = self._issue(item_id)
        change = {}
        if title is not None:
            change["title"] = self._check_title(title)
        if description is not None:
            change["body"] = description
        if clear_project:
            if self._item(node).state in NEEDS_PROJECT:
                raise Usage("a queued or worked item belongs to a project; move it to backlog first")
            change["milestoneId"] = None
        elif project is not None:
            change["milestoneId"] = self._find_project(project)["id"]
        label_ids = []
        if remove_labels:
            # By name, as get shows them: a state label is not one, and
            # changes only through a move.
            ids = {label["name"]: label["id"] for label in self._topic_label_nodes(node)}
            if not self.board_mode:
                states = {label["name"].casefold(): state
                          for state, label in self._state_labels(node)}
                for name in remove_labels:
                    if name.casefold() in states:
                        raise Usage(f"{name!r} is {item_id}'s {states[name.casefold()]} state "
                                    f"label; a state changes through a move: work-item move "
                                    f"{item_id} <state>")
            missing = [name for name in remove_labels if name not in ids]
            if missing:
                raise Usage(f"{item_id} has no label {', '.join(missing)}")
            label_ids = [ids[name] for name in remove_labels]
        if change:
            self._mutate("WorkItemUpdateIssue", """
mutation WorkItemUpdateIssue($input: UpdateIssueInput!) {
  updateIssue(input: $input) { clientMutationId }
}""", {"input": dict(change, id=node["id"])})
        if label_ids:
            self._remove_labels(node["id"], label_ids)
        if clear_parent and node.get("parent"):
            self._mutate("WorkItemRemoveParent", """
mutation WorkItemRemoveParent($input: RemoveSubIssueInput!) {
  removeSubIssue(input: $input) { clientMutationId }
}""", {"input": {"issueId": node["parent"]["id"], "subIssueId": node["id"]}})
        return self.get_item(item_id)

    def set_state(self, item_id, state):
        node = self._issue(item_id)
        if state in NEEDS_PROJECT and not node.get("milestone"):
            raise Usage("a queued or worked item belongs to a project; set its project first")
        self._marker(state)
        self._apply_state(node, state)

    def claim(self, item_id):
        """Refuse what can be checked before any write — an item with no
        project, a state the board lacks — so such a refusal leaves nothing
        behind on the shared board."""
        if not self.get_item(item_id).project:
            raise Usage("a queued or worked item belongs to a project; set its project first")
        self._marker("in_progress")
        return super().claim(item_id)

    def assign_self(self, item_id):
        node = self._issue(item_id)
        self._mutate("WorkItemAssign", """
mutation WorkItemAssign($input: AddAssigneesToAssignableInput!) {
  addAssigneesToAssignable(input: $input) { clientMutationId }
}""", {"input": {"assignableId": node["id"], "assigneeIds": [self._me()["id"]]}})

    def release(self, item_id):
        """Refuse a state the board lacks before any write, as claim does; the
        base class refuses the rest."""
        self._marker("todo")
        return super().release(item_id)

    def unassign(self, item_id):
        node = self._issue(item_id)
        ids = [a["id"] for a in _nodes(node.get("assignees"))]
        if ids:
            self._mutate("WorkItemUnassign", """
mutation WorkItemUnassign($input: RemoveAssigneesFromAssignableInput!) {
  removeAssigneesFromAssignable(input: $input) { clientMutationId }
}""", {"input": {"assignableId": node["id"], "assigneeIds": ids}})

    def add_comment(self, item_id, body, edit=None):
        if not body.strip():
            raise Usage("an empty comment")
        if edit:
            if edit not in {c.id for c in self.comments(item_id)}:
                raise NotFound(f"no comment {edit} on {item_id}")
            data = self._mutate("WorkItemEditComment", """
mutation WorkItemEditComment($input: UpdateIssueCommentInput!) {
  updateIssueComment(input: $input) { issueComment { %s } }
}""" % COMMENT, {"input": {"id": edit, "body": body}})
            node = (data.get("updateIssueComment") or {}).get("issueComment")
        else:
            data = self._mutate("WorkItemComment", """
mutation WorkItemComment($input: AddCommentInput!) {
  addComment(input: $input) { commentEdge { node { %s } } }
}""" % COMMENT, {"input": {"subjectId": self._issue(item_id)["id"], "body": body}})
            node = (((data.get("addComment") or {}).get("commentEdge") or {}).get("node"))
        if not node:
            raise BackendError("GitHub did not apply the comment")
        return _comment(node)

    def _block(self, issue_id, blocker_id, remove=False):
        if remove:
            self._mutate("WorkItemUnblock", """
mutation WorkItemUnblock($input: RemoveBlockedByInput!) {
  removeBlockedBy(input: $input) { clientMutationId }
}""", {"input": {"issueId": issue_id, "blockingIssueId": blocker_id}})
        else:
            self._mutate("WorkItemBlock", """
mutation WorkItemBlock($input: AddBlockedByInput!) {
  addBlockedBy(input: $input) { clientMutationId }
}""", {"input": {"issueId": issue_id, "blockingIssueId": blocker_id}})

    def set_blocker(self, item_id, blocker_id, remove=False):
        item = self._issue(item_id)
        blocker = self._issue(blocker_id)
        if item["id"] == blocker["id"]:
            raise Usage("an item cannot block itself")
        # Refuses an issue with more blockers than one read holds.
        self._item(item)
        existing = any(self._ref(b) == self._ref(blocker)
                       for b in _nodes(item.get("blockedBy")))
        if remove and existing:
            self._block(item["id"], blocker["id"], remove=True)
        elif not remove and not existing:
            self._block(item["id"], blocker["id"])
        return self.get_item(item_id)

    # -- projects -------------------------------------------------------------

    def _repo_milestones(self):
        """The repository's milestones, open and closed, read once per run and
        again after one changes."""
        if self._milestones is None:
            out, after = [], None
            for _ in range(MAX_PAGES):
                data = self._call("WorkItemMilestones", """
query WorkItemMilestones($owner: String!, $repo: String!, $after: String) {
  repository(owner: $owner, name: $repo) {
    milestones(first: %d, after: $after, states: [OPEN, CLOSED]) {
      nodes { %s }
      pageInfo { hasNextPage endCursor }
    }
  }
}""" % (PAGE, MILESTONE), self._repo_vars(after=after))
                repository = data.get("repository")
                if not repository:
                    raise Usage(f"no repository {self.slug} is visible to this token "
                                "(github.owner and github.repo in the binding)")
                connection = repository.get("milestones") or {}
                out.extend(_nodes(connection))
                info = connection.get("pageInfo") or {}
                if not info.get("hasNextPage"):
                    break
                after = info.get("endCursor")
            else:
                raise BackendError(f"more than {MAX_PAGES * PAGE} milestones; a read is refused "
                                   "rather than cut short. Delete finished milestones on GitHub.")
            self._milestones = sorted(out, key=lambda m: ((m.get("dueOn") or "9999"), m["number"]))
        return self._milestones

    def _project(self, node, order=0):
        header, context = parse_description(node.get("description"))
        written = (header.get("status") or "").lower()
        if node.get("state") == "CLOSED":
            status = "dropped" if written == "dropped" else "done"
        else:
            status = written if written in OPEN_PROJECT else "later"
        priority = header.get("priority")
        return Project(
            id=str(node["number"]),
            name=node.get("title") or "",
            status=status,
            priority=int(priority) if priority and priority.isdigit() and int(priority) else None,
            start=header.get("start") or None,
            target=(node.get("dueOn") or "")[:10] or None,
            done_when=header.get("done_when") or None,
            description=context,
            url=node.get("url"),
            order=order,
        )

    def _find_project(self, ref):
        """The milestone `ref` names: by its number, else by a title no other
        milestone shares — titles are free text, so a number always wins and
        an ambiguous title is refused rather than guessed."""
        wanted = str(ref).strip()
        nodes = self._repo_milestones()
        number = wanted.lstrip("#")
        if number.isdigit():
            for node in nodes:
                if node["number"] == int(number):
                    return node
        named = [node for node in nodes if (node.get("title") or "").casefold() == wanted.casefold()]
        if len(named) > 1:
            raise Usage(f"{len(named)} milestones are titled {ref!r}; give one's number ("
                        + ", ".join(str(node["number"]) for node in named) + ")")
        if named:
            return named[0]
        raise NotFound(f"no milestone {ref!r} in {self.slug}")

    def list_projects(self, statuses=None):
        out = [self._project(node, order) for order, node in enumerate(self._repo_milestones(), 1)]
        return [p for p in out if not statuses or p.status in statuses]

    def get_project(self, project_id):
        nodes = self._repo_milestones()
        node = self._find_project(project_id)
        return self._project(node, nodes.index(node) + 1)

    def _check_name(self, name):
        if not name.strip() or "\n" in name:
            raise Usage("a project name is one non-empty line")
        return name.strip()

    def _check_line(self, what, value):
        if value and "\n" in value:
            raise Usage(f"a {what} is one line here, where it heads the milestone's description; "
                        "put the rest in the description")

    def _check_priority(self, priority):
        if priority is not None and (isinstance(priority, bool) or not isinstance(priority, int)
                                     or priority < 0):
            raise Usage("a project priority is a whole number, 1 first, or 0 for none")

    def _check_date(self, what, value):
        if value and not DATE_RE.match(value):
            raise Usage(f"a {what} date is YYYY-MM-DD")

    def _milestone_path(self, number=None):
        base = self._repo_path("milestones")
        return base if number is None else f"{base}/{number}"

    def _write_milestone(self, number, change):
        self._milestones = None
        try:
            return self._rest("PATCH" if number else "POST", self._milestone_path(number), change)
        except NotFound:
            raise NotFound(f"no milestone {number} in {self.slug}" if number
                           else f"no repository {self.slug} is visible to this token")

    def create_project(self, name, status, done_when=None, description="", priority=None):
        name = self._check_name(name)
        if status not in ("later", "next", "now"):
            raise Usage("a new project starts later, next or now")
        self._check_priority(priority)
        self._check_line("done-when", done_when)
        header = {"status": status, "priority": str(priority) if priority else None,
                  "done_when": done_when}
        created = self._write_milestone(None, {
            "title": name, "state": "open",
            "description": render_description(header, description)})
        if not isinstance(created.get("number"), int):
            raise BackendError("GitHub did not create the milestone")
        return self.get_project(str(created["number"]))

    def edit_project(self, project_id, name=None, done_when=None, description=None,
                     priority=None, start=None, target=None):
        node = self._find_project(project_id)
        header, context = parse_description(node.get("description"))
        change = {}
        if name is not None:
            change["title"] = self._check_name(name)
        if done_when is not None:
            self._check_line("done-when", done_when)
            header["done_when"] = done_when
        if description is not None:
            context = description
        if priority is not None:
            self._check_priority(priority)
            header["priority"] = str(priority) if priority else None
        if start is not None:
            self._check_date("start", start)
            header["start"] = start or None
        if target is not None:
            self._check_date("target", target)
            # Noon UTC, so the due date reads back as the same day wherever
            # GitHub's UI is viewed from.
            change["due_on"] = f"{target}T12:00:00Z" if target else None
        if not header.get("status"):
            header["status"] = self._project(node).status
        change["description"] = render_description(header, context)
        self._write_milestone(node["number"], change)
        return self.get_project(str(node["number"]))

    def set_project_status(self, project_id, status):
        node = self._find_project(project_id)
        header, context = parse_description(node.get("description"))
        header["status"] = status
        self._write_milestone(node["number"], {
            "description": render_description(header, context),
            "state": "closed" if status in ("done", "dropped") else "open"})
