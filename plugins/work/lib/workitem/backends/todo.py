"""A `TODO.md` file as the work-item source.

The format extends the one the older, pre-plugin `/next` read — plain content
lines are tasks; `#`, `-` and `>` lines and blank lines are structure — so a
TODO.md stays readable by both:

    # TODO

    ## Todo

    T-7 Fix the broken footer link

    ## Now: Billing export
    > Done when: an editor can download last month's invoices as CSV

    T-3 Add the CSV endpoint [blocked-by: T-2]
    - [ ] Returns one row per invoice
    - [ ] Covered by a handler test

    ## Backlog

    T-9 Look into the slow search page

A `## Now|Next|Later: <name>` section is a project, its `>` lines before the
first task are the project's fields, and `## Backlog` is the pool. `## Todo`
holds the standalone tasks: queued, with no project, file order as their age.
A file that already had a `## Todo` heading now reads its tasks as queued. A
task is a content line with a `<prefix>-<n>` id; the lines under it, up to the
next task or section, are its description. What TODO.md cannot hold, it says
so: no users or comments, no in-flight states (the task marker is the claim),
and a done or canceled task leaves the file, as the older `/next` always did.
See docs/mappings/todo.md.
"""

import os
import re

from ..errors import NotFound, Unsupported, Usage
from ..model import Item, Project
from .base import Backend

PROJECT_HEADING = re.compile(r"^##\s+(now|next|later)\s*:\s*(.+?)\s*$", re.I)
POOL_HEADING = re.compile(r"^##\s+backlog\s*$", re.I)
QUEUE_HEADING = re.compile(r"^##\s+todo\s*$", re.I)
SECTION_HEADING = re.compile(r"^##(\s|$)")
TAG = re.compile(r"\s*\[(blocked-by|backlog)(?::\s*([^\]]*))?\]\s*$", re.I)
META = re.compile(r"^>\s*(done when|priority|start|target)\s*:\s*(.*?)\s*$", re.I)

STATUS_LABEL = {"now": "Now", "next": "Next", "later": "Later"}
POOL = "## Backlog"
QUEUE = "## Todo"

NO_CLAIM = ("TODO.md has no claim state: bind the tree with its task marker "
            "(task-marker set), which is the whole claim")
NO_RELEASE = ("TODO.md has no claim state: the tree's task marker is the whole claim, so "
              "clear it (task-marker clear), or remove the tree")
NO_COMMENTS = ("TODO.md has no comments: record the plan in the plan file and "
               "the outcome in the commit message")


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def is_content(line):
    return bool(line.strip()) and line[0] not in "#->" and not line[0].isspace()


class Task:
    def __init__(self, line, prefix):
        self.body = []
        self.blocked_by = []
        self.backlog = False
        rest = line
        while True:
            tag = TAG.search(rest)
            if not tag:
                break
            if tag.group(1).lower() == "backlog":
                self.backlog = True
            else:
                self.blocked_by = [b.strip() for b in (tag.group(2) or "").split(",") if b.strip()] + self.blocked_by
            rest = rest[:tag.start()]
        match = re.match(r"^(%s-\d+)\s+(.*)$" % re.escape(prefix), rest)
        self.id = match.group(1) if match else None
        self.title = (match.group(2) if match else rest).strip()

    def line(self):
        out = f"{self.id} {self.title}" if self.id else self.title
        if self.blocked_by:
            out += f" [blocked-by: {', '.join(self.blocked_by)}]"
        if self.backlog:
            out += " [backlog]"
        return out


class Section:
    def __init__(self, heading):
        self.heading = heading
        self.nodes = []  # str (a raw line) or Task
        project = PROJECT_HEADING.match(heading) if heading else None
        self.status = project.group(1).lower() if project else None
        self.name = project.group(2) if project else None

    @property
    def is_project(self):
        return self.status is not None

    @property
    def is_queue(self):
        """The `## Todo` section, of queued tasks with no project."""
        return bool(self.heading) and bool(QUEUE_HEADING.match(self.heading))

    @property
    def is_bet(self):
        """A now or next project, whose tasks are todo unless tagged."""
        return self.status in ("now", "next")

    def detach(self, task):
        """Remove `task`, and the blank line that separated it, so none pile
        up."""
        index = self.nodes.index(task)
        del self.nodes[index]
        if index < len(self.nodes) and self.nodes[index] == "" and (
                index == 0 or self.nodes[index - 1] == ""):
            del self.nodes[index]

    def tasks(self):
        return [n for n in self.nodes if isinstance(n, Task)]

    def meta_lines(self):
        """Indexes of the `>` lines before the first task."""
        out = []
        for i, node in enumerate(self.nodes):
            if isinstance(node, Task):
                break
            if node.startswith(">"):
                out.append(i)
        return out

    def meta(self):
        fields, description = {}, []
        for i in self.meta_lines():
            line = self.nodes[i]
            match = META.match(line)
            if match:
                fields[match.group(1).lower()] = match.group(2)
            else:
                description.append(line[1:].strip())
        return fields, "\n".join(description).strip()

    def set_meta(self, key, value):
        label = {"done when": "Done when", "start": "Start", "target": "Target"}[key]
        for i in self.meta_lines():
            match = META.match(self.nodes[i])
            if match and match.group(1).lower() == key:
                if value:
                    self.nodes[i] = f"> {label}: {value}"
                else:
                    del self.nodes[i]
                return
        if value:
            self.nodes.insert(self._meta_end(), f"> {label}: {value}")

    def set_description(self, text):
        for i in reversed(self.meta_lines()):
            if not META.match(self.nodes[i]):
                del self.nodes[i]
        at = self._meta_end()
        for offset, line in enumerate(text.strip().splitlines() if text else []):
            self.nodes.insert(at + offset, f"> {line}".rstrip())

    def _meta_end(self):
        lines = self.meta_lines()
        if lines:
            return lines[-1] + 1
        return 0

    def append(self, task):
        while self.nodes and self.nodes[-1] == "":
            self.nodes.pop()
        if self.nodes:
            self.nodes.append("")
        self.nodes.append(task)
        self.nodes.append("")


class Document:
    def __init__(self, text, prefix):
        self.prefix = prefix
        lines = text.split("\n") if text else []
        if text.endswith("\n"):
            lines.pop()
        self.preamble = Section(None)
        self.sections = []
        current = self.preamble
        task = None
        for line in lines:
            if SECTION_HEADING.match(line):
                current = Section(line)
                self.sections.append(current)
                task = None
            elif is_content(line):
                task = Task(line, prefix)
                current.nodes.append(task)
            elif task is not None:
                task.body.append(line)
            else:
                current.nodes.append(line)
        # A task's trailing blank lines are layout, not description.
        for section in [self.preamble, *self.sections]:
            nodes = []
            for node in section.nodes:
                nodes.append(node)
                if isinstance(node, Task):
                    blanks = 0
                    while node.body and not node.body[-1].strip():
                        node.body.pop()
                        blanks += 1
                    nodes.extend([""] * blanks)
            section.nodes = nodes

    def text(self):
        out = []
        for section in [self.preamble, *self.sections]:
            if section.heading is not None:
                out.append(section.heading)
            for node in section.nodes:
                if isinstance(node, Task):
                    out.append(node.line())
                    out.extend(node.body)
                else:
                    out.append(node)
        # The file ends in exactly one newline, however many blank lines the
        # last edit left behind.
        while out and out[-1] == "":
            out.pop()
        return "\n".join(out) + "\n" if out else ""

    def all_sections(self):
        return [self.preamble, *self.sections]

    def projects(self):
        return [s for s in self.sections if s.is_project]

    def find_task(self, task_id):
        for section in self.all_sections():
            for task in section.tasks():
                if task.id and task.id.lower() == task_id.lower():
                    return section, task
        raise NotFound(f"no task {task_id} in TODO.md")

    def find_project(self, ref):
        wanted = ref.strip().lower()
        for section in self.projects():
            if wanted in (section.name.lower(), slug(section.name)):
                return section
        raise NotFound(f"no project {ref!r} in TODO.md")

    def pool(self, create=True):
        for section in self.sections:
            if POOL_HEADING.match(section.heading):
                return section
        if not create:
            return None
        section = Section(POOL)
        if self.sections and self.sections[-1].nodes and self.sections[-1].nodes[-1] != "":
            self.sections[-1].nodes.append("")
        elif not self.sections and self.preamble.nodes and self.preamble.nodes[-1] != "":
            self.preamble.nodes.append("")
        self.sections.append(section)
        return section

    def queue(self, create=True):
        """The `## Todo` section; created as the first section, after the
        preamble, so no line already in the file joins it."""
        for section in self.sections:
            if section.is_queue:
                return section
        if not create:
            return None
        section = Section(QUEUE)
        if self.preamble.nodes and self.preamble.nodes[-1] != "":
            self.preamble.nodes.append("")
        self.sections.insert(0, section)
        return section

    def next_id(self):
        numbers = [0]
        for section in self.all_sections():
            for task in section.tasks():
                if task.id:
                    numbers.append(int(task.id.rsplit("-", 1)[1]))
        return f"{self.prefix}-{max(numbers) + 1}"


class TodoBackend(Backend):
    in_repository = True
    name = "todo"
    INSTEAD = {
        "whoami": "TODO.md has no users; the task markers (task-marker list) are the only claims",
        "claim": NO_CLAIM,
        "release": NO_RELEASE,
        "comment": NO_COMMENTS,
        "project_comment": NO_COMMENTS,
    }

    def __init__(self, config):
        super().__init__(config)
        self.relpath = config.options["path"]
        self.path = os.path.join(self.tree, self.relpath)
        self.prefix = config.options["prefix"]

    def id_pattern(self):
        return re.escape(self.prefix) + r"-\d+"

    def board_paths(self):
        return (self.relpath,)

    def capabilities(self):
        out = super().capabilities()
        out["unsupported_states"] = {"in_progress": NO_CLAIM, "in_review": NO_CLAIM}
        out["notes"] = [
            "a done or canceled task is removed from TODO.md",
            "project priority is the order of the sections; reorder them by hand",
            "lines without an id are listed as untagged, read as backlog and cannot be addressed",
            "a todo task with no project sits in the `## Todo` section",
        ]
        return out

    def removes_resolved(self):
        return True

    # -- file I/O --------------------------------------------------------------

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                return Document(f.read(), self.prefix)
        except FileNotFoundError:
            return Document("", self.prefix)

    def _save(self, doc):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(doc.text())
        os.replace(tmp, self.path)

    # -- mapping -------------------------------------------------------------

    def _state(self, section, task):
        # A line with no id cannot be claimed or moved, so it is never queued.
        if task.id and (section.is_bet or section.is_queue) and not task.backlog:
            return "todo"
        return "backlog"

    @staticmethod
    def _live(doc):
        """The ids of the tasks still in the file: a done or canceled task is
        removed."""
        return {t.id.lower() for s in doc.all_sections() for t in s.tasks() if t.id}

    def _item(self, section, task, order, live):
        return Item(
            id=task.id or f"untagged:{order}",
            title=task.title,
            state=self._state(section, task),
            project=slug(section.name) if section.is_project else None,
            blocked_by=[b for b in task.blocked_by if b.lower() in live],
            description="\n".join(task.body).strip("\n"),
            path=self.relpath,
            order=order,
        )

    def _project(self, section, doc):
        fields, description = section.meta()
        same = [s for s in doc.projects() if s.status == section.status]
        return Project(
            id=slug(section.name),
            name=section.name,
            status=section.status,
            priority=same.index(section) + 1,
            start=fields.get("start") or None,
            target=fields.get("target") or None,
            done_when=fields.get("done when") or None,
            description=description,
            path=self.relpath,
            order=doc.sections.index(section),
        )

    # -- items -----------------------------------------------------------------

    def list_items(self, states=None, project=None, mine=False, query=None, no_project=False):
        if mine:
            raise Unsupported("TODO.md has no assignees", instead=self.INSTEAD["whoami"])
        doc = self._load()
        if project:
            doc.find_project(project)  # NotFound for an unknown project
        out, order, live = [], 0, self._live(doc)
        for section in doc.all_sections():
            for task in section.tasks():
                order += 1
                item = self._item(section, task, order, live)
                if states and item.state not in states:
                    continue
                if project and item.project != slug(doc.find_project(project).name):
                    continue
                if no_project and item.project:
                    continue
                if query and query.lower() not in (item.title + "\n" + item.description).lower():
                    continue
                out.append(item)
        return out

    def get_item(self, item_id):
        doc = self._load()
        section, task = doc.find_task(item_id)
        order = 0
        for s in doc.all_sections():
            for t in s.tasks():
                order += 1
                if t is task:
                    return self._item(section, task, order, self._live(doc))
        raise NotFound(item_id)  # unreachable

    def _place(self, doc, task, state, project, clear_project=False):
        """Put `task` in the section `project` names for `state`: with no
        project, `## Todo` for todo and the pool for backlog."""
        if state in ("in_progress", "in_review"):
            raise Unsupported(f"TODO.md cannot hold {state}", instead=NO_CLAIM)
        if state in ("done", "canceled"):
            raise Usage(f"a new task cannot start {state}")
        if project and not clear_project:
            section = doc.find_project(project)
        else:
            section = doc.queue() if state == "todo" else doc.pool()
        if state == "todo" and not (section.is_bet or section.is_queue):
            raise Usage("a task is todo only in a Now or Next project or with no project; "
                        "promote the project, or file it as backlog")
        task.backlog = state == "backlog" and section.is_bet
        section.append(task)
        return section

    def create_item(self, title, description="", state=None, project=None, blocked_by=()):
        if not title.strip() or "\n" in title:
            raise Usage("a title is one non-empty line")
        doc = self._load()
        task = Task(f"{doc.next_id()} {title.strip()}", self.prefix)
        if task.id is None:
            raise Usage("the title could not be tagged")
        for blocker in blocked_by:
            doc.find_task(blocker)
        # The id may have been a task's that was removed by hand, leaving its
        # tags behind: none of them may now point at this one.
        for section in doc.all_sections():
            for other in section.tasks():
                other.blocked_by = [b for b in other.blocked_by if b.lower() != task.id.lower()]
        task.blocked_by = list(blocked_by)
        task.body = description.strip("\n").split("\n") if description.strip() else []
        if state is None:
            in_bet = project and doc.find_project(project).is_bet
            state = "todo" if in_bet else "backlog"
        self._place(doc, task, state, project)
        self._save(doc)
        return self.get_item(task.id)

    def edit_item(self, item_id, title=None, project=None, clear_project=False, description=None):
        doc = self._load()
        section, task = doc.find_task(item_id)
        if title is not None:
            if not title.strip() or "\n" in title:
                raise Usage("a title is one non-empty line")
            task.title = title.strip()
        if description is not None:
            task.body = description.strip("\n").split("\n") if description.strip() else []
        if project is not None or clear_project:
            state = self._state(section, task)
            target = None if clear_project else doc.find_project(project)
            # Todo stays todo with no project, in `## Todo`; a project that is
            # not a bet takes it as backlog.
            if state == "todo" and target is not None and not target.is_bet:
                state = "backlog"
            if target is None:
                target = doc.queue(create=False) if state == "todo" else doc.pool(create=False)
            # A task already in the section the edit names keeps its place,
            # and with it its age.
            if target is not section:
                section.detach(task)
                self._place(doc, task, state, project, clear_project)
        self._save(doc)
        return self.get_item(item_id)

    def set_state(self, item_id, state):
        doc = self._load()
        section, task = doc.find_task(item_id)
        if state in ("in_progress", "in_review"):
            raise Unsupported(f"TODO.md cannot hold {state}", instead=NO_CLAIM)
        if state in ("done", "canceled"):
            # Its id may be handed out again, by create or by hand: no tag may
            # keep pointing at it.
            for other_section in doc.all_sections():
                for other in other_section.tasks():
                    other.blocked_by = [b for b in other.blocked_by if b.lower() != task.id.lower()]
            section.detach(task)
        elif state == "todo":
            if section.is_project and not section.is_bet:
                raise Usage("a task is todo only in a Now or Next project or with no project; "
                            "promote or change its project first")
            task.backlog = False
            if not (section.is_bet or section.is_queue):
                # In the pool, or another section that is no project: it is
                # queued standalone.
                section.detach(task)
                doc.queue().append(task)
        elif state == "backlog":
            task.backlog = section.is_bet
            if section.is_queue:
                section.detach(task)
                doc.pool().append(task)
        self._save(doc)

    def set_blocker(self, item_id, blocker_id, remove=False):
        doc = self._load()
        _, task = doc.find_task(item_id)
        _, blocker = doc.find_task(blocker_id)
        if blocker is task:
            raise Usage("a task cannot block itself")
        if remove:
            task.blocked_by = [b for b in task.blocked_by if b.lower() != blocker.id.lower()]
        elif blocker.id not in task.blocked_by:
            task.blocked_by.append(blocker.id)
        self._save(doc)
        return self.get_item(item_id)

    # -- projects ----------------------------------------------------------------

    def list_projects(self, statuses=None):
        doc = self._load()
        return [self._project(s, doc) for s in doc.projects()
                if not statuses or s.status in statuses]

    def get_project(self, project_id):
        doc = self._load()
        return self._project(doc.find_project(project_id), doc)

    def create_project(self, name, status, done_when=None, description="", priority=None):
        if priority is not None:
            raise Unsupported("TODO.md has no project priority field",
                              instead="project priority is the order of the sections; place it by hand")
        if status not in STATUS_LABEL:
            raise Usage("a new project starts later, next or now")
        if not name.strip() or "\n" in name or ":" in name:
            raise Usage("a project name is one line without a colon")
        doc = self._load()
        try:
            doc.find_project(name)
            raise Usage(f"a project named {name!r} exists")
        except NotFound:
            pass
        section = Section(f"## {STATUS_LABEL[status]}: {name.strip()}")
        if done_when:
            section.set_meta("done when", done_when)
        if description:
            section.set_description(description)
        section.nodes.append("")
        pool = doc.pool(create=False)
        at = doc.sections.index(pool) if pool else len(doc.sections)
        previous = doc.sections[at - 1] if at else doc.preamble
        if previous.nodes and previous.nodes[-1] != "":
            previous.nodes.append("")
        doc.sections.insert(at, section)
        self._save(doc)
        return self.get_project(slug(name))

    def edit_project(self, project_id, name=None, done_when=None, description=None,
                     priority=None, start=None, target=None):
        if priority is not None:
            raise Unsupported("TODO.md has no project priority field",
                              instead="project priority is the order of the sections; reorder them by hand")
        doc = self._load()
        section = doc.find_project(project_id)
        if name is not None:
            if not name.strip() or ":" in name or "\n" in name:
                raise Usage("a project name is one line without a colon")
            section.name = name.strip()
            section.heading = f"## {STATUS_LABEL[section.status]}: {section.name}"
        for key, value in (("done when", done_when), ("start", start), ("target", target)):
            if value is not None:
                section.set_meta(key, value)
        if description is not None:
            section.set_description(description)
        self._save(doc)
        return self.get_project(slug(section.name))

    def set_project_status(self, project_id, status):
        doc = self._load()
        section = doc.find_project(project_id)
        if status in ("done", "dropped"):
            left = [t.id or t.title for t in section.tasks()]
            if left:
                raise Usage(f"{section.name} still holds {', '.join(left)}; finish, move or drop them first")
            doc.sections.remove(section)
        else:
            section.status = status
            section.heading = f"## {STATUS_LABEL[status]}: {section.name}"
        self._save(doc)
