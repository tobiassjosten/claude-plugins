"""The method's vocabulary: item and project states, and the records the verbs
return.

The CLI speaks only these canonical names. A tracker's own names live in the
project's config (`states`, `project_states`) and never leak past a backend.
"""

from dataclasses import asdict, dataclass, field
from typing import List, Optional

ITEM_STATES = ("backlog", "todo", "in_progress", "in_review", "done", "canceled")
PROJECT_STATES = ("later", "next", "now", "done", "dropped")

# An item in one of these no longer blocks anything.
RESOLVED = ("done", "canceled")
OPEN = tuple(s for s in ITEM_STATES if s not in RESOLVED)
# Queued or worked: an item in one of these belongs to a project.
NEEDS_PROJECT = ("todo", "in_progress", "in_review")
# Claimed: being worked or awaiting the user's review.
IN_FLIGHT = ("in_progress", "in_review")
# A project that is still a bet rather than a closed one.
OPEN_PROJECT = ("now", "next", "later")

PLACEHOLDER = "Not ready"


@dataclass
class Item:
    id: str
    title: str
    state: str
    project: Optional[str] = None
    # The item's unresolved blockers only: a blocker done or canceled, or gone
    # from a source that removes resolved items, is left out.
    blocked_by: List[str] = field(default_factory=list)
    # Only a source with a hierarchy (capabilities' "hierarchy") fills these
    # three: the method has no parent items and no topic labels, so they are
    # read to find the ones a board still holds. `children` may be only the
    # first of them: enough to tell a parent, while each child names its own.
    parent: Optional[str] = None
    children: List[str] = field(default_factory=list)
    labels: List[str] = field(default_factory=list)
    # The states an item records at once, e.g. two GitHub state labels, or an
    # open GitHub issue on a done board option; `state` is the one it reads as.
    conflicting_states: List[str] = field(default_factory=list)
    created: Optional[str] = None
    assignee: Optional[str] = None
    description: str = ""
    url: Optional[str] = None
    path: Optional[str] = None
    # Position in the source, for sources whose only age is their order.
    order: int = 0

    def is_placeholder(self):
        """An item still waiting on material, never queued or picked."""
        first = (self.description.strip().splitlines() or [""])[0]
        return self.title.startswith(PLACEHOLDER) or first.lstrip("*_> ").startswith(PLACEHOLDER)

    def to_dict(self, full=True):
        out = asdict(self)
        out.pop("order")
        if not full:
            out.pop("description")
        return {k: v for k, v in out.items() if v not in (None, [])}


@dataclass
class Project:
    id: str
    name: str
    status: str
    priority: Optional[int] = None
    start: Optional[str] = None
    target: Optional[str] = None
    done_when: Optional[str] = None
    description: str = ""
    url: Optional[str] = None
    path: Optional[str] = None
    order: int = 0

    def to_dict(self, full=True):
        out = asdict(self)
        out.pop("order")
        if not full:
            out.pop("description")
        return {k: v for k, v in out.items() if v not in (None, "", [])}


@dataclass
class Comment:
    id: str
    body: str
    author: Optional[str] = None
    created: Optional[str] = None

    def to_dict(self):
        return {k: v for k, v in asdict(self).items() if v is not None}
