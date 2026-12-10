"""A directory of per-task markdown files as the work-item source.

Each item is `<dir>/<id>-<slug>.md`: frontmatter for its fields, the issue
anatomy as its body, and its comments appended under a closing `## Log`. Each
project is `<projects_dir>/<slug>.md` the same way, its body the shared context.
Every verb is supported; what degrades is that the files live on a branch, so a
claim made in one tree is invisible to the others until it is integrated — the
task markers are what other trees on this machine see. See
docs/mappings/files.md.
"""

import datetime
import glob
import os
import re

from .. import frontmatter, gitutil
from ..errors import NotFound, Usage
from ..model import ITEM_STATES, NEEDS_PROJECT, PROJECT_STATES, RESOLVED, Comment, Item, Project
from .base import Backend

LOG = "## Log"
ENTRY = re.compile(r"^### (c\d+)(?: · ([^·]*?))?(?: · (.*?))?\s*$")


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60].strip("-")


def now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def split_log(body):
    """(description, [Comment]) from a body that may end in a `## Log`."""
    lines = body.split("\n")
    if LOG not in lines:
        return body.strip("\n"), []
    at = len(lines) - 1 - lines[::-1].index(LOG)
    description = "\n".join(lines[:at]).strip("\n")
    comments, current = [], None
    for line in lines[at + 1:]:
        entry = ENTRY.match(line)
        if entry:
            current = Comment(id=entry.group(1), body="", created=(entry.group(2) or "").strip() or None,
                              author=(entry.group(3) or "").strip() or None)
            comments.append(current)
        elif current is not None:
            current.body += line + "\n"
    for comment in comments:
        comment.body = comment.body.strip("\n")
    return description, comments


def join_log(description, comments):
    body = description.strip("\n") + "\n"
    if comments:
        body += "\n" + LOG + "\n"
        for c in comments:
            head = f"### {c.id}"
            if c.created:
                head += f" · {c.created}"
            if c.author:
                head += f" · {c.author}"
            body += f"\n{head}\n\n{c.body.strip()}\n"
    return body


class FilesBackend(Backend):
    in_repository = True
    name = "files"
    INSTEAD = {}

    def __init__(self, config):
        super().__init__(config)
        self.dir = os.path.join(self.tree, config.options["dir"])
        self.projects_dir = os.path.join(self.tree, config.options["projects_dir"])
        self.prefix = config.options["prefix"]

    def board_paths(self):
        return (self.config.options["dir"], self.config.options["projects_dir"])

    def id_pattern(self):
        return re.escape(self.prefix) + r"-\d+"

    def capabilities(self):
        out = super().capabilities()
        out["notes"] = [
            "the files live on a branch: a claim is visible to other trees only "
            "once integrated, so the task markers are the claim other trees see",
        ]
        return out

    # -- file I/O ------------------------------------------------------------

    def _read(self, path):
        with open(path, encoding="utf-8") as f:
            fields, body = frontmatter.split(f.read())
        return fields, body

    def _write(self, path, fields, body):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(frontmatter.join(fields, body))
        os.replace(tmp, path)

    def _rel(self, path):
        return os.path.relpath(path, self.tree)

    def _item_files(self):
        out = []
        for path in sorted(glob.glob(os.path.join(self.dir, "*.md"))):
            try:
                fields, body = self._read(path)
            except (OSError, ValueError):
                continue
            if fields.get("id"):
                out.append((path, fields, body))
        return out

    def _find(self, item_id):
        for path, fields, body in self._item_files():
            if str(fields["id"]).lower() == item_id.lower():
                return path, fields, body
        raise NotFound(f"no item {item_id} in {self._rel(self.dir)}/")

    @staticmethod
    def _resolved_ids(files):
        """The ids of the done or canceled items, lower-cased. A blocker naming
        no item stays listed: files keeps resolved items, so it is no proof."""
        return {str(f["id"]).lower() for _, f, _ in files if f.get("state") in RESOLVED}

    def _item(self, path, fields, body, order, resolved):
        description, _ = split_log(body)
        blocked = fields.get("blocked_by") or []
        blocked = [str(b) for b in blocked] if isinstance(blocked, list) else [str(blocked)]
        return Item(
            id=str(fields["id"]),
            title=str(fields.get("title") or ""),
            state=fields.get("state") if fields.get("state") in ITEM_STATES else "backlog",
            project=fields.get("project") or None,
            blocked_by=[b for b in blocked if b.lower() not in resolved],
            created=str(fields["created"]) if fields.get("created") else None,
            assignee=fields.get("assignee") or None,
            description=description,
            path=self._rel(path),
            order=order,
        )

    def _project_files(self):
        out = []
        for path in sorted(glob.glob(os.path.join(self.projects_dir, "*.md"))):
            try:
                fields, body = self._read(path)
            except (OSError, ValueError):
                continue
            if fields.get("status"):
                out.append((path, fields, body))
        return out

    def _find_project(self, ref):
        wanted = ref.strip().lower()
        for path, fields, body in self._project_files():
            pid = os.path.splitext(os.path.basename(path))[0]
            if wanted in (pid.lower(), str(fields.get("name", "")).lower()):
                return path, fields, body
        raise NotFound(f"no project {ref!r} in {self._rel(self.projects_dir)}/")

    def _project(self, path, fields, body, order):
        description, _ = split_log(body)
        priority = fields.get("priority")
        return Project(
            id=os.path.splitext(os.path.basename(path))[0],
            name=str(fields.get("name") or ""),
            status=fields.get("status") if fields.get("status") in PROJECT_STATES else "later",
            priority=priority if isinstance(priority, int) else None,
            start=str(fields["start"]) if fields.get("start") else None,
            target=str(fields["target"]) if fields.get("target") else None,
            done_when=fields.get("done_when") or None,
            description=description,
            path=self._rel(path),
            order=order,
        )

    def _project_id(self, ref):
        path, _, _ = self._find_project(ref)
        return os.path.splitext(os.path.basename(path))[0]

    # -- items -----------------------------------------------------------------

    def whoami(self):
        name = gitutil.user_name(self.tree) or os.environ.get("USER", "")
        if not name:
            raise NotFound("no git user.name or $USER to identify you by")
        return {"name": name}

    def list_items(self, states=None, project=None, mine=False, query=None, no_project=False):
        wanted_project = self._project_id(project) if project else None
        me = self.whoami()["name"] if mine else None
        out = []
        files = self._item_files()
        resolved = self._resolved_ids(files)
        for order, (path, fields, body) in enumerate(files, 1):
            item = self._item(path, fields, body, order, resolved)
            if states and item.state not in states:
                continue
            if wanted_project and item.project != wanted_project:
                continue
            if no_project and item.project:
                continue
            if me and item.assignee != me:
                continue
            if query and query.lower() not in (item.title + "\n" + item.description).lower():
                continue
            out.append(item)
        return out

    def get_item(self, item_id):
        files = self._item_files()
        for order, (path, fields, body) in enumerate(files, 1):
            if str(fields["id"]).lower() == item_id.lower():
                return self._item(path, fields, body, order, self._resolved_ids(files))
        raise NotFound(f"no item {item_id} in {self._rel(self.dir)}/")

    def comments(self, item_id):
        _, _, body = self._find(item_id)
        return split_log(body)[1]

    def _next_id(self):
        numbers = [0]
        for _, fields, _ in self._item_files():
            match = re.match(r"^%s-(\d+)$" % re.escape(self.prefix), str(fields["id"]))
            if match:
                numbers.append(int(match.group(1)))
        return f"{self.prefix}-{max(numbers) + 1}"

    def create_item(self, title, description="", state=None, project=None, blocked_by=()):
        if not title.strip() or "\n" in title:
            raise Usage("a title is one non-empty line")
        state = state or "backlog"
        if state not in ITEM_STATES:
            raise Usage(f"{state!r} is not a state")
        project_id = self._project_id(project) if project else None
        if state in NEEDS_PROJECT and not project_id:
            raise Usage("a queued or worked item belongs to a project; pass --project, or file it as backlog")
        for blocker in blocked_by:
            self._find(blocker)
        item_id = self._next_id()
        fields = {
            "id": item_id,
            "title": title.strip(),
            "state": state,
            "project": project_id,
            "blocked_by": list(blocked_by),
            "created": now(),
        }
        path = os.path.join(self.dir, f"{item_id}-{slug(title)}.md")
        self._write(path, fields, join_log(description, []))
        return self.get_item(item_id)

    def edit_item(self, item_id, title=None, project=None, clear_project=False, description=None):
        path, fields, body = self._find(item_id)
        old_description, comments = split_log(body)
        if title is not None:
            if not title.strip() or "\n" in title:
                raise Usage("a title is one non-empty line")
            fields["title"] = title.strip()
        if clear_project:
            if fields.get("state") in NEEDS_PROJECT:
                raise Usage("a queued or worked item belongs to a project; move it to backlog first")
            fields["project"] = None
        elif project is not None:
            fields["project"] = self._project_id(project)
        self._write(path, fields, join_log(old_description if description is None else description, comments))
        return self.get_item(item_id)

    def set_state(self, item_id, state):
        path, fields, body = self._find(item_id)
        if state in NEEDS_PROJECT and not fields.get("project"):
            raise Usage("a queued or worked item belongs to a project; set its project first")
        fields["state"] = state
        self._write(path, fields, body)

    def assign_self(self, item_id):
        path, fields, body = self._find(item_id)
        fields["assignee"] = self.whoami()["name"]
        self._write(path, fields, body)

    def unassign(self, item_id):
        path, fields, body = self._find(item_id)
        fields.pop("assignee", None)
        self._write(path, fields, body)

    def add_comment(self, item_id, body, edit=None):
        if not body.strip():
            raise Usage("an empty comment")
        path, fields, file_body = self._find(item_id)
        description, comments = split_log(file_body)
        if edit:
            for comment in comments:
                if comment.id == edit:
                    comment.body = body
                    comment.created = now()
                    break
            else:
                raise NotFound(f"no comment {edit} on {item_id}")
            result = comment
        else:
            result = Comment(id=f"c{len(comments) + 1}", body=body, created=now(),
                             author=gitutil.user_name(self.tree) or None)
            comments.append(result)
        self._write(path, fields, join_log(description, comments))
        return result

    def set_blocker(self, item_id, blocker_id, remove=False):
        path, fields, body = self._find(item_id)
        blocked = [str(b) for b in (fields.get("blocked_by") or [])]
        if remove:
            # A listed blocker need not exist: one naming no item still blocks,
            # and this is how it is cleared. An id that is neither listed nor
            # an item is a typo, refused like on every other backend.
            kept = [b for b in blocked if b.lower() != blocker_id.lower()]
            if len(kept) == len(blocked):
                self._find(blocker_id)
            blocked = kept
        else:
            _, blocker, _ = self._find(blocker_id)
            if str(blocker["id"]).lower() == item_id.lower():
                raise Usage("an item cannot block itself")
            if str(blocker["id"]) not in blocked:
                blocked.append(str(blocker["id"]))
        fields["blocked_by"] = blocked
        self._write(path, fields, body)
        return self.get_item(item_id)

    # -- projects ----------------------------------------------------------------

    def list_projects(self, statuses=None):
        out = []
        for order, (path, fields, body) in enumerate(self._project_files(), 1):
            project = self._project(path, fields, body, order)
            if not statuses or project.status in statuses:
                out.append(project)
        return out

    def get_project(self, project_id):
        for order, (path, fields, body) in enumerate(self._project_files(), 1):
            pid = os.path.splitext(os.path.basename(path))[0]
            if project_id.strip().lower() in (pid.lower(), str(fields.get("name", "")).lower()):
                return self._project(path, fields, body, order)
        raise NotFound(f"no project {project_id!r} in {self._rel(self.projects_dir)}/")

    def create_project(self, name, status, done_when=None, description="", priority=None):
        if not name.strip() or "\n" in name:
            raise Usage("a project name is one non-empty line")
        if status not in ("later", "next", "now"):
            raise Usage("a new project starts later, next or now")
        pid = slug(name)
        if not pid:
            raise Usage("a project name needs a letter or digit")
        path = os.path.join(self.projects_dir, pid + ".md")
        if os.path.exists(path):
            raise Usage(f"a project {pid} exists")
        fields = {"name": name.strip(), "status": status, "priority": priority,
                  "done_when": done_when or None}
        self._write(path, fields, join_log(description, []))
        return self.get_project(pid)

    def edit_project(self, project_id, name=None, done_when=None, description=None,
                     priority=None, start=None, target=None):
        path, fields, body = self._find_project(project_id)
        old_description, comments = split_log(body)
        if name is not None:
            if not name.strip() or "\n" in name:
                raise Usage("a project name is one non-empty line")
            fields["name"] = name.strip()
        for key, value in (("done_when", done_when), ("start", start), ("target", target)):
            if value is not None:
                fields[key] = value or None
        if priority is not None:
            fields["priority"] = priority
        self._write(path, fields, join_log(old_description if description is None else description, comments))
        return self.get_project(os.path.splitext(os.path.basename(path))[0])

    def set_project_status(self, project_id, status):
        path, fields, body = self._find_project(project_id)
        fields["status"] = status
        self._write(path, fields, body)

    def add_project_comment(self, project_id, body):
        if not body.strip():
            raise Usage("an empty comment")
        path, fields, file_body = self._find_project(project_id)
        description, comments = split_log(file_body)
        comment = Comment(id=f"c{len(comments) + 1}", body=body, created=now(),
                          author=gitutil.user_name(self.tree) or None)
        comments.append(comment)
        self._write(path, fields, join_log(description, comments))
        return comment
