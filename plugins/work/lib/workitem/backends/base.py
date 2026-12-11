"""The verb interface every backend implements.

A backend overrides the verbs its tracker supports. Each one it does not support
stays as the default here, which raises Unsupported with the `instead` text from
INSTEAD — what the method does in its place on that tracker — so a skill can
handle the gap explicitly. `capabilities()` reports both sides.

Composite verbs (`claim`, `release`, `tick`, the read-back in `move`) are built
here from the primitives, so every backend gets the same semantics.
"""

from .. import checklist
from ..errors import NotFound, ReadBackMismatch, Unsupported, Usage
from ..model import ITEM_STATES, NEEDS_PROJECT, PROJECT_STATES

VERBS = (
    "whoami", "list", "get", "create", "edit", "move", "claim", "release", "comment",
    "link", "tick", "project_list", "project_get", "project_create",
    "project_edit", "project_move", "project_comment",
)


# A tracker key such as ABC-123, the default shape of an item id.
DEFAULT_ID_PATTERN = r"[A-Z][A-Z0-9]*-\d+"


class Backend:
    name = "base"
    # verb -> what to do instead, for the verbs this backend does not support.
    INSTEAD = {}
    # Whether the items live in the repository's own files: a claim made in a
    # tree is then on that tree's branch, and a write is an uncommitted change.
    in_repository = False
    # Seconds a blocking network operation may take, for a backend that talks
    # to a tracker; the file backends ignore it.
    timeout = None
    # Whether the source has parent items and labels, which the method does
    # without: a backend that has them reads them, so doctor can find the ones
    # a board still holds, and `edit` can undo them.
    hierarchy = False
    NO_HIERARCHY = "this source has no parent items or labels, so there is none to undo"

    def __init__(self, config):
        self.config = config
        self.tree = config.tree

    # -- capability reporting -------------------------------------------------

    def id_pattern(self):
        """A regex for one item id, to find per-item sections in a plan."""
        return DEFAULT_ID_PATTERN

    def unsupported(self, verb):
        raise Unsupported(f"{self.name} does not support {verb.replace('_', ' ')}",
                          instead=self.INSTEAD.get(verb))

    def board_paths(self):
        """The repository-relative files and directories the board is written
        to, for a backend whose items live in the repository: its writes are
        uncommitted changes the board skills leave for the user to commit."""
        return ()

    def capabilities(self):
        return {
            "backend": self.name,
            "in_repository": self.in_repository,
            "supported": [v for v in VERBS if v not in self.INSTEAD],
            "unsupported": {v: self.INSTEAD[v] for v in VERBS if v in self.INSTEAD},
            "hierarchy": self.hierarchy,
        }

    # -- the tracker's own setup ---------------------------------------------

    def setup_missing(self):
        """What the tracker lacks for this binding: one record per missing
        thing, {"kind", "name", "for", "creatable", "how"} — `for` the method
        state it serves (None for a record that serves no single state),
        `creatable` whether create_missing() can add it, `how` what a person
        does otherwise. A source with no vocabulary of its own lacks nothing.
        A binding target that cannot be read — the team or the repository the
        binding names — raises its error rather than being reported missing."""
        return []

    def create_missing(self, missing):
        """Create the creatable records of `missing`; a backend with any
        overrides this."""
        return []

    def prepare(self, apply=True):
        """{"created": [...], "missing": [...]}: with `apply`, create what can
        be created and report what is still missing after, read again."""
        missing = self.setup_missing()
        created = []
        if apply and any(m["creatable"] for m in missing):
            created = self.create_missing([m for m in missing if m["creatable"]])
            missing = self.setup_missing()
        return {"created": created, "missing": missing}

    # -- primitives a backend overrides --------------------------------------

    def whoami(self):
        self.unsupported("whoami")

    def list_items(self, states=None, project=None, mine=False, query=None, no_project=False):
        self.unsupported("list")

    def get_item(self, item_id):
        self.unsupported("get")

    def comments(self, item_id):
        self.unsupported("comment")

    def create_item(self, title, description="", state=None, project=None, blocked_by=()):
        self.unsupported("create")

    def edit_item(self, item_id, title=None, project=None, clear_project=False, description=None,
                  clear_parent=False, remove_labels=()):
        # The CLI passes the last two only to a backend with `hierarchy`.
        self.unsupported("edit")

    def set_state(self, item_id, state):
        self.unsupported("move")

    def assign_self(self, item_id):
        self.unsupported("claim")

    def unassign(self, item_id):
        self.unsupported("release")

    def add_comment(self, item_id, body, edit=None):
        self.unsupported("comment")

    def set_blocker(self, item_id, blocker_id, remove=False):
        self.unsupported("link")

    def list_projects(self, statuses=None):
        self.unsupported("project_list")

    def get_project(self, project_id):
        self.unsupported("project_get")

    def create_project(self, name, status, done_when=None, description="", priority=None):
        self.unsupported("project_create")

    def edit_project(self, project_id, name=None, done_when=None, description=None,
                     priority=None, start=None, target=None):
        self.unsupported("project_edit")

    def set_project_status(self, project_id, status):
        self.unsupported("project_move")

    def add_project_comment(self, project_id, body):
        self.unsupported("project_comment")

    # -- composites, the same on every backend -------------------------------

    def move(self, item_id, state):
        """Set the state, then read it back: a move by name can silently no-op."""
        if state not in ITEM_STATES:
            raise Usage(f"{state!r} is not a state; one of {', '.join(ITEM_STATES)}")
        self.set_state(item_id, state)
        return self._read_back_state(item_id, state)

    def _read_back_state(self, item_id, state):
        try:
            item = self.get_item(item_id)
        except NotFound:
            if state in ("done", "canceled") and self.removes_resolved():
                return {"id": item_id, "state": state, "removed": True}
            raise
        if item.state != state:
            raise ReadBackMismatch(f"{item_id} reads back as {item.state}, not {state}")
        return item.to_dict(full=False)

    def removes_resolved(self):
        """Whether a done or canceled item leaves the source entirely."""
        return False

    def claim(self, item_id):
        """Move to in_progress and assign to self: how this tracker records a claim."""
        self.assign_self(item_id)
        return self.move(item_id, "in_progress")

    def release(self, item_id):
        """Undo a claim: unassign, then back to todo, the state the queue
        selects from, reading both back. Refuses, before writing anything, an
        item that is not claimed — not in_progress or in_review, or assigned to
        someone else — and one the move back to todo would refuse, so a refusal
        never leaves an item half released."""
        if "release" in self.INSTEAD:
            self.unsupported("release")
        item = self.get_item(item_id)
        if item.state not in ("in_progress", "in_review"):
            raise Usage(f"{item_id} is {item.state}, not claimed: nothing to release")
        if item.assignee and item.assignee != self.whoami()["name"]:
            raise Usage(f"{item_id} is assigned to {item.assignee}, not to you: leave it to them")
        if "todo" in NEEDS_PROJECT and not item.project:
            raise Usage("a queued item belongs to a project; set its project first")
        self.unassign(item_id)
        out = self.move(item_id, "todo")
        if self.get_item(item_id).assignee:
            raise ReadBackMismatch(f"{item_id} is still assigned after release")
        return out

    def tick(self, item_id, selector, checked=True):
        item = self.get_item(item_id)
        description, box = checklist.tick(item.description, selector, checked)
        if description != item.description:
            self.edit_item(item_id, description=description)
            after = checklist.boxes(self.get_item(item_id).description)
            if box["index"] > len(after) or after[box["index"] - 1]["checked"] != checked:
                raise ReadBackMismatch(f"checkbox {box['index']} of {item_id} did not change")
        return {"id": item_id, "box": {k: box[k] for k in ("index", "section", "checked", "text")}}

    def move_project(self, project_id, status):
        if status not in PROJECT_STATES:
            raise Usage(f"{status!r} is not a project status; one of {', '.join(PROJECT_STATES)}")
        self.set_project_status(project_id, status)
        try:
            project = self.get_project(project_id)
        except NotFound:
            if status in ("done", "dropped") and self.removes_resolved():
                return {"id": project_id, "status": status, "removed": True}
            raise
        if project.status != status:
            raise ReadBackMismatch(f"{project_id} reads back as {project.status}, not {status}")
        return project.to_dict(full=False)
