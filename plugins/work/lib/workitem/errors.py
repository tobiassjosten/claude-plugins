"""The CLI's failures, each with the exit code that is its contract.

Callers — skills, hooks — decide on the exit code alone; the message is for the
person reading. Unsupported also carries `instead`: what the backend does in
place of the verb, so a skill can handle the gap explicitly rather than every
skill shrinking to the weakest tracker.
"""

OK = 0
NOT_FOUND = 1
USAGE = 2
UNSUPPORTED = 3
CREDENTIAL_MISSING = 4
CREDENTIAL_REJECTED = 5
BACKEND = 6
READ_BACK = 7
MARKER = 8


class WorkItemError(Exception):
    code = BACKEND
    kind = "backend"

    def __init__(self, message, instead=None):
        super().__init__(message)
        self.message = message
        self.instead = instead

    def to_dict(self):
        out = {"error": self.kind, "message": self.message}
        if self.instead:
            out["instead"] = self.instead
        return out


class NotFound(WorkItemError):
    code = NOT_FOUND
    kind = "not_found"


class Usage(WorkItemError):
    code = USAGE
    kind = "usage"


class Unsupported(WorkItemError):
    code = UNSUPPORTED
    kind = "unsupported"


class CredentialMissing(WorkItemError):
    code = CREDENTIAL_MISSING
    kind = "credential_missing"


class CredentialRejected(WorkItemError):
    code = CREDENTIAL_REJECTED
    kind = "credential_rejected"


class BackendError(WorkItemError):
    code = BACKEND
    kind = "backend"


class ReadBackMismatch(WorkItemError):
    code = READ_BACK
    kind = "read_back_mismatch"


class MarkerUnreadable(WorkItemError):
    """A tree's task marker is there but cannot be read, so which items the
    trees claim is unknown."""
    code = MARKER
    kind = "marker_unreadable"
