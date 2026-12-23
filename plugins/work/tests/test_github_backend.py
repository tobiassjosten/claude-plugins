"""The github backend, verb by verb, against a fake repository and board.

The CLI runs in-process with the transport swapped for
github_fake.FakeGitHub, which checks every GraphQL request against GitHub's
schema. The real transport is tested against a local HTTP server. Nothing
here reaches GitHub, and gh is never run.
"""

import contextlib
import http.server
import io
import json
import os
import shlex
import socket
import subprocess
import threading
import unittest
from unittest import mock

import support
import github_fake
from github_fake import STATES, FakeGitHub
from workitem import cli, config, errors, gates
from workitem.backends import github

ANATOMY = """## Context
Why.

## Acceptance Criteria
- [ ] Returns rows
- [ ] Has a test
"""


def binding(**block):
    return {"version": 1, "backend": "github",
            "github": dict({"owner": "acme", "repo": "widgets", "project": 1}, **block),
            "states": dict(STATES)}


class GithubCase(unittest.TestCase):
    def setUp(self):
        self.repo = support.Repo()
        self.tree = self.repo.main
        self.bind()
        self.fake = FakeGitHub()
        self.tokens = []
        self.env = mock.patch.dict(os.environ, {"GITHUB_TOKEN": "ghp_test"})
        self.env.start()

        def transport(token, timeout=10):
            self.tokens.append((token, timeout))
            return self.fake

        self.patches = [mock.patch.object(github, "Transport", transport),
                        mock.patch.object(github, "_gh_token", lambda: "")]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        self.env.stop()
        self.repo.cleanup()

    def bind(self, **block):
        self.repo.write(self.tree, ".claude/work-item-source.json", json.dumps(binding(**block)))

    def bind_states(self, states):
        self.repo.write(self.tree, ".claude/work-item-source.json",
                        json.dumps(dict(binding(), states=states)))

    def run_cli(self, *argv, stdin=""):
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(stdin)), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--tree", self.tree, *argv])
        return code, json.loads(out.getvalue())

    def ok(self, *argv, stdin=""):
        code, body = self.run_cli(*argv, stdin=stdin)
        self.assertEqual(code, 0, body)
        return body

    def fails(self, code, *argv, stdin=""):
        got, body = self.run_cli(*argv, stdin=stdin)
        self.assertEqual(got, code, body)
        return body

    def now(self, title="Export", **kw):
        return self.fake.add_milestone(title, f"Status: now\nDone when: {title} ships\n", **kw)

    def mutations(self):
        return list(self.fake.mutations)


class ConfigTest(unittest.TestCase):
    def test_a_github_binding(self):
        self.assertEqual(config.validate(binding()), [])
        self.assertEqual(config.validate(binding(prefix="WID", auth_env="WORK_GITHUB_TOKEN")), [])
        cfg = config.Config(binding(), "/tmp")
        self.assertEqual((cfg.options["prefix"], cfg.options["auth_env"]), ("GH", "GITHUB_TOKEN"))

    def test_what_it_refuses(self):
        data = binding()
        del data["github"]["repo"]
        self.assertIn("github.repo: required", config.validate(data))
        for bad in ("1", 0, True):
            self.assertIn("github.project: must be a whole number, 1 or more",
                          config.validate(binding(project=bad)))
        self.assertTrue(any(e.startswith("github.prefix:") for e in config.validate(binding(prefix="gh-"))))
        self.assertTrue(any(e.startswith("github.auth_env:")
                            for e in config.validate(binding(auth_env="AWS_SECRET_ACCESS_KEY"))))
        data = binding()
        del data["states"]
        self.assertTrue(any(e.startswith("states: required") for e in config.validate(data)),
                        "a board's options are the team's own names")
        del data["github"]["project"]
        self.assertEqual(config.validate(data), [], "labels have default names")
        self.assertEqual(config.validate(dict(data, states={"todo": "ready"})), [])
        self.assertEqual(config.validate(dict(binding(), project_states={"now": "Now"})), [])

    def test_two_states_never_share_a_name(self):
        shared = dict(STATES, in_review="todo")
        self.assertEqual(config.validate(dict(binding(), states=shared)),
                         ["states: todo, in_review all name 'Todo'; each state needs a name of "
                          "its own"])
        labels = binding()
        del labels["github"]["project"]
        del labels["states"]
        # Without a board the defaults count: todo's label is "todo".
        self.assertEqual(config.validate(dict(labels, states={"backlog": "TODO"})),
                         ["states: todo, backlog all name 'todo'; each state needs a name of "
                          "its own"])
        self.assertEqual(config.validate(dict(labels, states={"done": "todo"})), [],
                         "done is a close reason there, never a label")
        # A closed issue reads by its close reason, never its Status.
        self.assertEqual(config.validate(dict(binding(), states=dict(STATES, canceled="Done"))),
                         [])
        self.assertEqual(config.validate(dict(binding(), states=dict(STATES, in_review="Done"))),
                         ["states: in_review, done all name 'Done'; each state needs a name of "
                          "its own"])


class OfflineTest(GithubCase):
    def test_capabilities_and_id_shape_stay_local(self):
        caps = self.ok("capabilities")
        self.assertEqual(list(caps["unsupported"]), ["project_comment"])
        self.assertTrue(caps["hierarchy"])
        self.assertEqual(self.fake.calls, [])

    def test_the_prefix_shapes_ids_for_the_gates(self):
        self.assertEqual(gates._backend_shape(config.load(self.tree)), (True, r"GH-\d+"))
        self.bind(prefix="WID")
        self.assertEqual(gates._backend_shape(config.load(self.tree)), (True, r"WID-\d+"))
        self.assertEqual(self.fake.calls, [])

    def test_an_id_from_elsewhere(self):
        body = self.fails(errors.USAGE, "get", "ENG-3")
        self.assertIn("ids are GH-<n>", body["message"])


class ReadTest(GithubCase):
    def test_states_come_from_status_and_close_reason(self):
        m = self.now()
        self.fake.add_issue("Queued", "Todo", milestone=m)
        self.fake.add_issue("Working", "In Progress", milestone=m, assignee="tess")
        self.fake.add_issue("Off the board", on_board=False)
        self.fake.add_issue("Shipped", "Todo", closed="COMPLETED")
        self.fake.add_issue("Dropped", "Done", closed="NOT_PLANNED")
        self.fake.add_issue("Twin", "Todo", closed="DUPLICATE")
        self.fake.add_issue("No status", None)
        got = {i["title"]: i["state"] for i in self.ok("list")}
        self.assertEqual(got, {"Queued": "todo", "Working": "in_progress", "Off the board": "backlog",
                               "Shipped": "done", "Dropped": "canceled", "Twin": "canceled",
                               "No status": "backlog"})

    def test_an_item(self):
        m = self.now()
        parent = self.fake.add_issue("Parent", "Backlog")
        n = self.fake.add_issue("Child", "Todo", milestone=m, body=ANATOMY, assignee="tess",
                                parent=parent, labels=("bug",))
        open_blocker = self.fake.add_issue("Open blocker")
        done_blocker = self.fake.add_issue("Done blocker", closed="COMPLETED")
        foreign = self.fake.add_issue("Elsewhere", repository="acme/other")
        for b in (open_blocker, done_blocker, foreign):
            self.fake.block(b, n)
        item = self.ok("get", f"GH-{n}")
        self.assertEqual(item["id"], "GH-2")
        self.assertEqual(item["project"], "Export")
        self.assertEqual(item["blocked_by"], ["GH-3", "acme/other#5"])
        self.assertEqual((item["parent"], item["labels"], item["assignee"]), ("GH-1", ["bug"], "tess"))
        self.assertEqual(self.ok("get", "GH-1")["children"], ["GH-2"])
        self.assertEqual(self.ok("get", "#2")["id"], "GH-2")

    def test_a_missing_issue(self):
        self.assertIn("no GitHub issue GH-9", self.fails(errors.NOT_FOUND, "get", "GH-9")["message"])

    def test_filters(self):
        a, b = self.now("A"), self.now("B")
        self.fake.add_issue("Mine in A", "In Progress", milestone=a, assignee="tess")
        self.fake.add_issue("Theirs in B", "Todo", milestone=b, assignee="kim", body="needle")
        self.fake.add_issue("Loose", "Backlog")
        self.fake.add_issue("Closed", closed="COMPLETED", milestone=a)
        titles = lambda *argv: [i["title"] for i in self.ok("list", *argv)]
        self.assertEqual(titles("--mine"), ["Mine in A"])
        self.assertEqual(titles("--project", "A"), ["Mine in A", "Closed"])
        self.assertEqual(titles("--project", "2"), ["Theirs in B"])
        self.assertEqual(titles("--no-project"), ["Loose"])
        self.assertEqual(titles("--query", "NEEDLE"), ["Theirs in B"])
        self.assertEqual(titles("--state", "todo,in_progress"), ["Mine in A", "Theirs in B"])
        states = [v.get("states") for name, v in self.fake.calls if name == "WorkItemIssues"]
        self.assertEqual(states[-1], ["OPEN"], "open states read open issues only")
        self.assertEqual(titles("--state", "done,canceled"), ["Closed"])
        states = [v.get("states") for name, v in self.fake.calls if name == "WorkItemIssues"]
        self.assertEqual(states[-1], ["CLOSED"], "resolved states read closed issues only")

    def test_only_this_boards_status_counts(self):
        m = self.now()
        self.fake.add_issue("Two boards", "Todo", milestone=m, other_boards=[("board-9", "Done")])
        self.fake.add_issue("Elsewhere", on_board=False, other_boards=[("board-9", "In Progress")])
        got = {i["title"]: i["state"] for i in self.ok("list")}
        self.assertEqual(got, {"Two boards": "todo", "Elsewhere": "backlog"})

    def test_an_open_issue_on_a_resolved_option_is_a_conflict(self):
        # Dragged to Done on the board without being closed: still in review,
        # and doctor says so.
        m = self.now()
        n = self.fake.add_issue("Dragged", "Done", milestone=m, assignee="tess", body=ANATOMY)
        item = self.ok("get", f"GH-{n}")
        self.assertEqual((item["state"], item["conflicting_states"]), ("in_review", ["in_review", "done"]))
        self.assertEqual([i["title"] for i in self.ok("list", "--state", "in_review")], ["Dragged"])
        self.assertEqual(self.ok("list", "--state", "done"), [])
        conflict = [f for f in self.ok("doctor")["findings"] if f["check"] == "state-conflict"]
        self.assertEqual([(f["subject"]["id"], f["message"]) for f in conflict],
                         [(f"GH-{n}", "records in_review, done at once, reading as in_review")])
        item = self.ok("move", f"GH-{n}", "done")
        self.assertEqual((item["state"], item.get("conflicting_states")), ("done", None))
        self.assertEqual(self.fake.issues[n]["state"], "CLOSED")

    def test_names_match_whatever_their_case(self):
        # GitHub answers the repository in its own case; options and titles
        # are matched as the binding writes them, whatever the case.
        self.fake = FakeGitHub(options=["backlog", "todo", "in progress", "in review", "DONE",
                                        "canceled"])
        self.fake.repository["nameWithOwner"] = "Acme/Widgets"
        m = self.now()
        blocker = self.fake.add_issue("Blocker", "todo", milestone=m)
        n = self.fake.add_issue("Blocked", "in progress", milestone=m, assignee="tess")
        self.fake.block(blocker, n)
        item = self.ok("get", f"GH-{n}")
        self.assertEqual((item["state"], item["blocked_by"]), ("in_progress", [f"GH-{blocker}"]))
        self.assertEqual(self.ok("move", f"GH-{n}", "done")["state"], "done")
        self.assertEqual(self.ok("project", "get", "export")["name"], "Export")

    def test_an_issue_on_more_boards_than_one_read_holds(self):
        n = self.fake.add_issue("Crowded", "Todo",
                                other_boards=[(f"board-{i}", "Done") for i in range(2, 22)])
        body = self.fails(errors.BACKEND, "get", f"GH-{n}")
        self.assertEqual(body["message"], "GH-1 is on more Projects boards than one read holds; "
                                          "its state is refused rather than guessed")

    def test_more_blockers_or_labels_than_one_read_holds(self):
        n = self.fake.add_issue("Blocked")
        for i in range(51):
            self.fake.block(self.fake.add_issue(f"B{i}"), n)
        self.assertEqual(self.fails(errors.BACKEND, "get", f"GH-{n}")["message"],
                         "GH-1 has more blockers than one read holds; they are refused rather "
                         "than cut short")
        many = self.fake.add_issue("Labelled", labels=[f"l{i}" for i in range(51)])
        self.assertEqual(self.fails(errors.BACKEND, "get", f"GH-{many}")["message"],
                         f"GH-{many} has more labels than one read holds; they are refused "
                         "rather than cut short")

    def test_a_listing_pages_and_refuses_to_truncate(self):
        for n in range(150):
            self.fake.add_issue(f"I{n}", "Backlog", created=f"2026-10-01T00:{n // 60:02d}:{n % 60:02d}Z")
        self.assertEqual(len(self.ok("list")), 150)
        with mock.patch.object(github, "MAX_PAGES", 1):
            self.assertIn("refused rather than cut short", self.fails(errors.BACKEND, "list")["message"])

    def test_comments_and_milestones_page_and_refuse_to_truncate(self):
        n = self.fake.add_issue("Talked about")
        for i in range(150):
            self.fake._add_comment({"subjectId": self.fake.issues[n]["id"], "body": f"c{i}"})
            self.fake.add_milestone(f"M{i}")
        comments = self.ok("get", f"GH-{n}", "--comments")["comments"]
        self.assertEqual([c["body"] for c in comments], [f"c{i}" for i in range(150)])
        self.assertEqual(len(self.ok("project", "list")), 150)
        with mock.patch.object(github, "MAX_PAGES", 1):
            self.assertEqual(self.fails(errors.BACKEND, "get", f"GH-{n}", "--comments")["message"],
                             f"more than 100 comments on GH-{n}; read them on GitHub")
            self.assertEqual(self.fails(errors.BACKEND, "project", "list")["message"],
                             "more than 100 milestones; a read is refused rather than cut short. "
                             "Delete finished milestones on GitHub.")

    def test_comments(self):
        n = self.fake.add_issue("Talked about")
        first = self.ok("comment", f"GH-{n}", stdin="Plan: do it")
        self.assertEqual((first["body"], first["author"]), ("Plan: do it", "tess"))
        self.ok("comment", f"GH-{n}", "--edit", first["id"], stdin="Plan: done")
        got = self.ok("get", f"GH-{n}", "--comments")
        self.assertEqual([c["body"] for c in got["comments"]], ["Plan: done"])
        self.fails(errors.NOT_FOUND, "comment", f"GH-{n}", "--edit", "comment-99", stdin="x")

    def test_whoami(self):
        self.assertEqual(self.ok("whoami"), {"id": "user-1", "name": "tess", "full_name": "Tess Ter"})


class BoardTest(GithubCase):
    def test_an_unusable_binding_is_not_an_empty_board(self):
        self.bind(project=7)
        self.assertIn("github.project", self.fails(errors.USAGE, "list")["message"])
        self.bind(owner="someone-else")
        self.assertIn("github.owner", self.fails(errors.USAGE, "list")["message"])
        self.bind()
        self.fake.status_field = False
        self.assertIn("no single-select field named Status", self.fails(errors.USAGE, "list")["message"])

    def test_an_organisation_board(self):
        self.fake.owner_kind = "Organization"
        self.fake.add_issue("Queued", "Todo")
        self.assertEqual(self.ok("list")[0]["state"], "todo")

    def test_release_refuses_a_board_without_todo_before_any_write(self):
        self.fake = FakeGitHub(options=["In Progress", "Done"])
        m = self.now()
        n = self.fake.add_issue("Working", "In Progress", milestone=m, assignee="tess")
        body = self.fails(errors.USAGE, "release", f"GH-{n}")
        self.assertIn("states.todo", body["message"])
        self.assertEqual(self.mutations(), [])
        self.assertEqual(self.ok("get", f"GH-{n}")["assignee"], "tess")

    def test_a_state_the_board_lacks(self):
        self.fake = FakeGitHub(options=["Todo", "Done"])
        m = self.now()
        n = self.fake.add_issue("Queued", "Todo", milestone=m)
        body = self.fails(errors.USAGE, "claim", f"GH-{n}")
        self.assertIn("states.in_progress", body["message"])
        self.assertEqual(self.mutations(), [], "refused before any write")


class WriteTest(GithubCase):
    def test_done_and_canceled_may_share_an_option(self):
        self.bind_states(dict(STATES, canceled="Done"))
        self.fake = FakeGitHub(options=["Backlog", "Todo", "In Progress", "In Review", "Done"])
        done = self.fake.add_issue("Shipped", "Todo")
        dropped = self.fake.add_issue("Dropped", "Todo")
        self.assertEqual(self.ok("move", f"GH-{done}", "done")["state"], "done")
        self.assertEqual(self.ok("move", f"GH-{dropped}", "canceled")["state"], "canceled")
        self.assertEqual([self.ok("get", f"GH-{n}")["state"] for n in (done, dropped)],
                         ["done", "canceled"])

    def test_create(self):
        m = self.now()
        blocker = self.fake.add_issue("First", "Todo", milestone=m)
        item = self.ok("create", "--title", "Second", "--state", "todo", "--project", "Export",
                       "--blocked-by", f"GH-{blocker}", "--description-stdin", stdin=ANATOMY)
        self.assertEqual((item["id"], item["state"], item["project"], item["blocked_by"]),
                         ("GH-2", "todo", "Export", ["GH-1"]))
        self.assertEqual(item["description"], ANATOMY)
        loose = self.ok("create", "--title", "Idea")
        self.assertEqual((loose["state"], loose.get("project")), ("backlog", None))
        self.assertIsNotNone(self.fake.issues[int(loose["id"].split("-")[1])]["item"],
                             "backlog items are put on the board too")

    def test_create_refuses_before_writing(self):
        self.fails(errors.NOT_FOUND, "create", "--title", "X", "--project", "Nope")
        self.fails(errors.NOT_FOUND, "create", "--title", "X", "--blocked-by", "GH-9")
        self.assertEqual(self.mutations(), [])

    def test_a_create_whose_blocker_link_fails_says_how_to_finish(self):
        blocker = self.fake.add_issue("First")
        self.fake.refuse.add("addBlockedBy")
        body = self.fails(errors.BACKEND, "create", "--title", "Second", "--blocked-by",
                          f"GH-{blocker}")
        self.assertEqual(body["message"], "GH-2 was created, but linking its blockers failed "
                                          "(GH-1: GitHub: addBlockedBy was refused); finish with "
                                          "`work-item link GH-2 --blocked-by GH-1` rather than "
                                          "creating it again")

    def test_a_create_whose_board_step_fails_says_how_to_finish(self):
        self.fake.refuse.add("addProjectV2ItemById")
        body = self.fails(errors.BACKEND, "create", "--title", "Idea")
        self.assertIn("GH-1 was created", body["message"])
        self.assertIn("work-item move GH-1 backlog", body["message"])

    def test_move_closes_and_reopens_with_the_reason(self):
        m = self.now()
        n = self.fake.add_issue("Work", "In Progress", milestone=m)
        self.assertEqual(self.ok("move", f"GH-{n}", "done")["state"], "done")
        issue = self.fake.issues[n]
        self.assertEqual((issue["state"], issue["stateReason"]), ("CLOSED", "COMPLETED"))
        self.assertEqual(self.ok("move", f"GH-{n}", "canceled")["state"], "canceled")
        self.assertEqual(issue["stateReason"], "NOT_PLANNED")
        self.assertEqual(self.ok("move", f"GH-{n}", "todo")["state"], "todo")
        self.assertEqual(issue["state"], "OPEN")

    def test_a_repeated_resolved_move_closes_once(self):
        m = self.now()
        n = self.fake.add_issue("Work", "In Progress", milestone=m)
        self.ok("move", f"GH-{n}", "done")
        self.assertEqual(self.ok("move", f"GH-{n}", "done")["state"], "done")
        self.assertEqual(self.mutations().count("WorkItemClose"), 1)
        self.assertNotIn("WorkItemReopen", self.mutations())

    def test_a_refused_board_lookup_reopens_nothing(self):
        m = self.now()
        n = self.fake.add_issue("Crowded", "Done", milestone=m, closed="COMPLETED",
                                other_boards=[(f"board-{i}", "Done") for i in range(2, 22)])
        self.assertIn("refused rather than guessed",
                      self.fails(errors.BACKEND, "move", f"GH-{n}", "todo")["message"])
        self.assertEqual((self.fake.issues[n]["state"], self.mutations()), ("CLOSED", []))

    def test_a_board_automation_cannot_turn_canceled_into_done(self):
        self.fake.close_sets_done = True
        m = self.now()
        n = self.fake.add_issue("Dropped", "Todo", milestone=m)
        self.assertEqual(self.ok("move", f"GH-{n}", "canceled")["state"], "canceled")

    def test_an_issue_off_the_board_is_added_when_moved(self):
        m = self.now()
        n = self.fake.add_issue("Loose", on_board=False, milestone=m)
        self.assertEqual(self.ok("move", f"GH-{n}", "todo")["state"], "todo")
        self.assertIn("WorkItemAddToBoard", self.mutations())

    def test_a_standalone_item_is_queued_and_worked(self):
        item = self.ok("create", "--title", "Standalone", "--state", "todo")
        self.assertEqual((item["state"], item.get("project")), ("todo", None))
        n = self.fake.add_issue("Loose", "Backlog")
        for state in ("todo", "in_progress", "in_review", "todo"):
            self.assertEqual(self.ok("move", f"GH-{n}", state)["state"], state)
        claimed = self.ok("claim", f"GH-{n}")
        self.assertEqual((claimed["state"], claimed.get("project")), ("in_progress", None))
        self.assertEqual(self.ok("release", f"GH-{n}")["state"], "todo")

    def test_claim_and_release(self):
        m = self.now()
        n = self.fake.add_issue("Work", "Todo", milestone=m)
        item = self.ok("claim", f"GH-{n}")
        self.assertEqual((item["state"], item["assignee"]), ("in_progress", "tess"))
        item = self.ok("release", f"GH-{n}")
        self.assertEqual(item["state"], "todo")
        self.assertIsNone(self.ok("get", f"GH-{n}").get("assignee"))

    def test_release_leaves_someone_elses_claim(self):
        m = self.now()
        n = self.fake.add_issue("Theirs", "In Progress", milestone=m, assignee="kim")
        self.assertIn("assigned to kim", self.fails(errors.USAGE, "release", f"GH-{n}")["message"])

    def test_tick(self):
        n = self.fake.add_issue("Work", body=ANATOMY)
        self.ok("tick", f"GH-{n}", "2")
        self.assertIn("- [x] Has a test", self.fake.issues[n]["body"])

    def test_link(self):
        a, b = self.fake.add_issue("A"), self.fake.add_issue("B")
        self.assertEqual(self.ok("link", f"GH-{b}", "--blocked-by", f"GH-{a}")["blocked_by"], ["GH-1"])
        self.ok("link", f"GH-{b}", "--blocked-by", f"GH-{a}")  # already there: no second write
        self.assertEqual(self.mutations().count("WorkItemBlock"), 1)
        self.assertNotIn("blocked_by", self.ok("link", f"GH-{b}", "--blocked-by", f"GH-{a}", "--remove"))
        self.fails(errors.USAGE, "link", f"GH-{a}", "--blocked-by", f"GH-{a}")

    def test_edit(self):
        m = self.now()
        parent = self.fake.add_issue("Parent")
        n = self.fake.add_issue("Child", "Backlog", parent=parent, labels=("bug", "ui"))
        item = self.ok("edit", f"GH-{n}", "--title", "Renamed", "--project", "Export",
                       "--no-parent", "--remove-label", "bug")
        self.assertEqual((item["title"], item["project"], item.get("parent"), item["labels"]),
                         ("Renamed", "Export", None, ["ui"]))
        self.fails(errors.USAGE, "edit", f"GH-{n}", "--remove-label", "nope")
        self.assertIsNone(self.ok("edit", f"GH-{n}", "--no-project").get("project"))
        q = self.fake.add_issue("Queued", "Todo", milestone=m)
        item = self.ok("edit", f"GH-{q}", "--no-project")
        self.assertEqual((item["state"], item.get("project")), ("todo", None))


class ProjectTest(GithubCase):
    def test_create_and_read_back(self):
        project = self.ok("project", "create", "--name", "Export", "--status", "now",
                          "--done-when", "editors can download CSV", "--priority", "2",
                          "--description-stdin", stdin="Shared context.")
        self.assertEqual({k: project[k] for k in ("id", "name", "status", "priority", "done_when")},
                         {"id": "1", "name": "Export", "status": "now", "priority": 2,
                          "done_when": "editors can download CSV"})
        self.assertEqual(self.fake.milestones[1]["description"],
                         "Status: now\nPriority: 2\nDone when: editors can download CSV\n\nShared context.\n")
        self.assertEqual(self.ok("project", "get", "Export")["description"], "Shared context.")

    def test_a_hand_edited_header(self):
        self.fake.add_milestone("Edited", "status: NOW\r\npriority: soon\r\n\r\nNotes")
        project = self.ok("project", "get", "Edited")
        self.assertEqual((project["status"], project.get("priority"), project["description"]),
                         ("now", None, "Notes"))
        self.fake.add_milestone("Zero", "Status: next\nPriority: 0\n")
        self.assertIsNone(self.ok("project", "get", "Zero").get("priority"))

    def test_a_milestone_without_a_header(self):
        self.fake.add_milestone("Old", "Just notes.")
        self.fake.add_milestone("Closed", "", state="CLOSED")
        got = {p["name"]: p["status"] for p in self.ok("project", "list")}
        self.assertEqual(got, {"Old": "later", "Closed": "done"})
        self.assertEqual(self.ok("project", "get", "Old")["description"], "Just notes.")

    def test_edit(self):
        self.now()
        project = self.ok("project", "edit", "1", "--name", "CSV export", "--priority", "1",
                          "--description-stdin", stdin="New context.")
        self.assertEqual((project["name"], project["priority"], project["status"],
                          project["done_when"]),
                         ("CSV export", 1, "now", "Export ships"))
        self.fails(errors.USAGE, "project", "edit", "1", "--done-when", "two\nlines")

    def test_an_edit_leaves_stored_dates_as_they_are(self):
        self.fake.add_milestone("Dated", "Status: now\nStart: 2026-12-14\nDone when: it ships\n",
                                due="2026-12-21T12:00:00Z")
        project = self.ok("project", "edit", "1", "--priority", "2")
        self.assertNotIn("due_on", self.fake.rest_calls[-1][2])
        self.assertEqual((project["priority"], project["start"], project["target"]),
                         (2, "2026-12-14", "2026-12-21"))

    def test_move(self):
        self.now()
        self.assertEqual(self.ok("project", "move", "1", "done")["status"], "done")
        self.assertEqual(self.fake.milestones[1]["state"], "CLOSED")
        self.assertEqual(self.ok("project", "move", "1", "dropped")["status"], "dropped")
        self.assertEqual(self.ok("project", "move", "1", "next")["status"], "next")
        self.assertEqual(self.fake.milestones[1]["state"], "OPEN")

    def test_comment_is_unsupported(self):
        self.now()
        body = self.fails(errors.UNSUPPORTED, "project", "comment", "1", stdin="Note")
        self.assertIn("description", body["instead"])

    def test_queue(self):
        low = self.fake.add_milestone("Low", "Status: now\nPriority: 2\n")
        high = self.fake.add_milestone("High", "Status: now\nPriority: 1\n")
        self.fake.add_milestone("Upcoming", "Status: next\n")
        first = self.fake.add_issue("Low one", "Todo", milestone=low)
        self.fake.add_issue("High one", "Todo", milestone=high)
        blocked = self.fake.add_issue("High blocked", "Todo", milestone=high)
        self.fake.block(first, blocked)
        result = self.ok("queue")
        self.assertEqual([r["item"]["id"] for r in result["ready"]], ["GH-2", "GH-1"])
        self.assertEqual(result["next_project"]["name"], "Upcoming")

    def test_queue_puts_standalone_issues_first(self):
        now = self.fake.add_milestone("Now", "Status: now\n")
        self.fake.add_issue("In the project", "Todo", milestone=now)
        self.fake.add_issue("Standalone", "Todo")
        self.fake.add_issue("Pool", "Backlog")
        self.fake.calls.clear()
        result = self.ok("queue")
        self.assertEqual([(r["item"]["id"], r["project"] and r["project"]["name"])
                          for r in result["ready"]], [("GH-2", None), ("GH-1", "Now")])
        filters = [(v.get("filter") or {}).get("milestoneNumber", "absent")
                   for name, v in self.fake.calls if name == "WorkItemIssues"]
        self.assertEqual(filters, [str(now["number"]), None],
                         "one read for the Now milestone, one for issues with no milestone")

    def test_a_title_two_milestones_share_is_refused(self):
        self.now()
        self.now()
        body = self.fails(errors.USAGE, "project", "get", "Export")
        self.assertEqual(body["message"], "2 milestones are titled 'Export'; give one's number (1, 2)")

    def test_a_number_wins_over_a_title(self):
        self.fake.add_milestone("Alpha")
        self.fake.add_milestone("1")
        self.assertEqual(self.ok("project", "get", "1")["name"], "Alpha")

    def test_unprioritised_projects_follow_their_numbers_not_due_dates(self):
        self.fake.milestones_newest_first = True
        first = self.fake.add_milestone("First", "Status: now\n", due="2026-12-20T08:00:00Z")
        undated = self.fake.add_milestone("Undated", "Status: now\n")
        soon = self.fake.add_milestone("Soon", "Status: now\n", due="2026-12-10T08:00:00Z")
        self.fake.add_issue("In first", "Todo", milestone=first)
        self.fake.add_issue("In undated", "Todo", milestone=undated)
        self.fake.add_issue("In soon", "Todo", milestone=soon)
        self.assertEqual([p["name"] for p in self.ok("project", "list")],
                         ["First", "Undated", "Soon"])
        self.assertEqual([r["item"]["title"] for r in self.ok("queue")["ready"]],
                         ["In first", "In undated", "In soon"])

    def test_a_start_line_left_in_the_header_still_reads(self):
        self.fake.add_milestone("Dated", "Status: now\nStart: 2026-12-14\nDone when: it ships\n\n"
                                "Context.", due="2026-12-21T12:00:00Z")
        project = self.ok("project", "get", "Dated")
        self.assertEqual((project["status"], project["start"], project["target"],
                          project["done_when"], project["description"]),
                         ("now", "2026-12-14", "2026-12-21", "it ships", "Context."))

    def test_an_unknown_project(self):
        self.assertIn("no milestone", self.fails(errors.NOT_FOUND, "project", "get", "9")["message"])


class CredentialTest(GithubCase):
    def test_a_missing_token(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("GITHUB_TOKEN")
            body = self.fails(errors.CREDENTIAL_MISSING, "list")
        self.assertIn("gh auth login", body["instead"])

    def test_gh_is_the_fallback(self):
        with mock.patch.dict(os.environ), mock.patch.object(github, "_gh_token", lambda: "gho_from_gh"):
            os.environ.pop("GITHUB_TOKEN")
            self.ok("list")
        self.assertEqual(self.tokens[-1][0], "gho_from_gh")

    def test_only_a_github_token_is_ever_sent(self):
        self.bind(auth_env="OTHER_GITHUB")
        with mock.patch.dict(os.environ, {"OTHER_GITHUB": "lin_api_not_github"}):
            body = self.fails(errors.CREDENTIAL_REJECTED, "list")
        self.assertIn("does not give a GitHub token", body["message"])
        self.assertEqual((self.tokens, self.fake.calls), ([], []))

    def test_a_token_from_gh_that_is_not_a_token(self):
        with mock.patch.dict(os.environ), mock.patch.object(github, "_gh_token", lambda: "bogus"):
            os.environ.pop("GITHUB_TOKEN")
            body = self.fails(errors.CREDENTIAL_REJECTED, "list")
        self.assertIn("gh auth token does not give a GitHub token", body["message"])
        self.assertEqual(body["instead"], "log gh in again with `gh auth login`, or set "
                                          "GITHUB_TOKEN to a GitHub token")

    def test_graphql_errors(self):
        self.fake.answer = {"errors": [{"type": "INSUFFICIENT_SCOPES", "message": "needs project"}]}
        body = self.fails(errors.CREDENTIAL_REJECTED, "list")
        self.assertEqual(body["message"], "GitHub refused the token (needs project); the token "
                                          "came from GITHUB_TOKEN")
        self.assertIn("gh auth refresh -s project", body["instead"])
        self.assertTrue(body["instead"].endswith("; or give GITHUB_TOKEN a valid token with "
                                                 "that access, or unset it to use gh's login"))
        self.fake.answer = {"errors": [{"type": "FORBIDDEN", "message": "no access"}]}
        self.assertIn("refused the token (no access)",
                      self.fails(errors.CREDENTIAL_REJECTED, "list")["message"])
        self.fake.answer = {"errors": [{"type": "RATE_LIMITED", "message": "slow down"}]}
        self.assertIn("rate limit", self.fails(errors.BACKEND, "list")["message"])

    def test_a_refusal_of_gh_token_names_gh(self):
        self.fake.answer = {"errors": [{"type": "INSUFFICIENT_SCOPES", "message": "needs project"}]}
        with mock.patch.dict(os.environ), mock.patch.object(github, "_gh_token", lambda: "gho_x"):
            os.environ.pop("GITHUB_TOKEN")
            body = self.fails(errors.CREDENTIAL_REJECTED, "list")
        self.assertTrue(body["message"].endswith("; the token came from gh auth token"))
        self.assertTrue(body["instead"].endswith("; or log gh in again with `gh auth login`, or "
                                                 "set GITHUB_TOKEN to a GitHub token"))


class LabelCase(GithubCase):
    """A binding without a board: the open states are labels."""

    def setUp(self):
        super().setUp()
        for name in ("todo", "in progress", "in review", "bug"):
            self.fake.label(name)

    def bind(self, states=None, **block):
        data = binding(**block)
        del data["github"]["project"]
        del data["states"]
        if states:
            data["states"] = states
        self.repo.write(self.tree, ".claude/work-item-source.json", json.dumps(data))

    def names(self, number):
        return sorted(self.fake.labels[i]["name"] for i in self.fake.issues[number]["labels"])


class LabelModeTest(LabelCase):
    def test_states_come_from_labels_and_close_reason(self):
        m = self.now()
        self.fake.labelled("Loose")
        self.fake.labelled("Queued", ("todo",), milestone=m)
        self.fake.labelled("Working", ("in progress", "bug"), milestone=m)
        self.fake.labelled("Racing", ("todo", "in review"), milestone=m)
        self.fake.labelled("Shipped", ("in progress",), closed="COMPLETED")
        got = {i["title"]: (i["state"], i.get("labels"), i.get("conflicting_states"))
               for i in self.ok("list")}
        self.assertEqual(got, {"Loose": ("backlog", None, None), "Queued": ("todo", None, None),
                               "Working": ("in_progress", ["bug"], None),
                               "Racing": ("in_review", None, ["todo", "in_review"]),
                               "Shipped": ("done", None, None)})
        self.assertNotIn("WorkItemBoard", [name for name, _ in self.fake.calls])

    def test_doctor_reports_two_state_labels_with_a_move(self):
        m = self.now()
        self.fake.labelled("Racing", ("todo", "in review", "bug"), milestone=m, body=ANATOMY)
        findings = {f["check"]: f for f in self.ok("doctor")["findings"]
                    if f["subject"].get("id") == "GH-1"}
        self.assertEqual(findings["state-conflict"]["fix"],
                         {"decide": "which state it is in: `work-item move GH-1 <state>` leaves "
                                    "only that state's record"})
        self.assertEqual(findings["labels-off"]["fix"],
                         {"command": ["work-item", "edit", "GH-1", "--remove-label", "bug"]},
                         "labels-off never strips a state label")

    def test_no_project_scope_is_needed(self):
        self.fake.labelled("Loose")
        self.ok("list")
        self.assertEqual([name for name, _ in self.fake.calls], ["WorkItemLabels", "WorkItemIssues"])
        self.assertIn("state label", self.ok("capabilities")["notes"][0])
        # projectItems is never selected: the fake's schema check would
        # accept it, so check the query text the backend builds.
        self.assertNotIn("projectItems", github.GithubBackend(config.load(self.tree)).issue_fields)

    def test_moves_swap_the_state_label(self):
        m = self.now()
        n = self.fake.labelled("Work", ("todo", "bug"), milestone=m)
        item = self.ok("claim", f"GH-{n}")
        self.assertEqual((item["state"], item["assignee"]), ("in_progress", "tess"))
        self.assertEqual(self.names(n), ["bug", "in progress"])
        # The new label first, so the issue never reads as backlog between.
        self.assertEqual(self.mutations(),
                         ["WorkItemAssign", "WorkItemAddLabels", "WorkItemRemoveLabels"])
        self.assertEqual(self.ok("move", f"GH-{n}", "in_review")["state"], "in_review")
        self.assertEqual(self.ok("move", f"GH-{n}", "done")["state"], "done")
        self.assertEqual((self.names(n), self.fake.issues[n]["stateReason"]), (["bug"], "COMPLETED"))
        self.assertEqual(self.ok("move", f"GH-{n}", "backlog")["state"], "backlog")
        self.assertEqual(self.fake.issues[n]["state"], "OPEN")
        self.assertEqual(self.ok("move", f"GH-{n}", "todo")["state"], "todo")

    def test_release(self):
        m = self.now()
        n = self.fake.labelled("Work", ("in progress",), milestone=m, assignee="tess")
        self.assertEqual(self.ok("release", f"GH-{n}")["state"], "todo")
        self.assertEqual(self.names(n), ["todo"])

    def test_a_state_label_is_not_removed_by_edit(self):
        n = self.fake.labelled("Work", ("in progress", "bug"), milestone=self.now())
        body = self.fails(errors.USAGE, "edit", f"GH-{n}", "--remove-label", "in progress")
        self.assertEqual(body["message"], f"'in progress' is GH-{n}'s in_progress state label; a "
                                          f"state changes through a move: work-item move GH-{n} "
                                          "<state>")
        self.assertEqual((self.mutations(), self.names(n)), ([], ["bug", "in progress"]))

    def test_labels_match_whatever_their_case(self):
        self.fake.labels.clear()
        for name in ("Todo", "In Progress", "In Review"):
            self.fake.label(name)
        n = self.fake.labelled("Work", ("In Progress",), milestone=self.now())
        self.assertEqual(self.ok("get", f"GH-{n}")["state"], "in_progress")
        self.assertEqual(self.ok("move", f"GH-{n}", "todo")["state"], "todo")
        self.assertEqual(self.names(n), ["Todo"])
        self.assertEqual(self.ok("prepare", "--check"), {"created": [], "missing": []})

    def test_a_race_is_resolved_by_the_next_move(self):
        m = self.now()
        n = self.fake.labelled("Racing", ("todo", "in progress"), milestone=m)
        self.ok("move", f"GH-{n}", "in_review")
        self.assertEqual(self.names(n), ["in review"])

    def test_create_labels_in_the_same_write(self):
        self.now()
        item = self.ok("create", "--title", "Queued", "--state", "todo", "--project", "Export")
        self.assertEqual(item["state"], "todo")
        self.assertEqual(self.mutations(), ["WorkItemCreateIssue"])
        self.assertEqual(self.ok("create", "--title", "Idea")["state"], "backlog")
        self.assertEqual(self.ok("create", "--title", "Never", "--state", "canceled")["state"], "canceled")

    def test_a_missing_label_is_refused_before_any_write(self):
        self.bind(states={"todo": "ready"})
        m = self.now()
        n = self.fake.labelled("Loose", milestone=m)
        body = self.fails(errors.USAGE, "move", f"GH-{n}", "todo")
        self.assertEqual(body["message"], "acme/widgets has no label 'ready' for the todo state: "
                                          "run `work-item prepare` to create the binding's state "
                                          "labels, or create this one with `gh label create ready "
                                          "--repo acme/widgets`, or map states.todo in the "
                                          "binding to a label the repository has")
        self.assertEqual(self.mutations(), [])

    def test_a_label_hint_is_quoted_for_a_shell(self):
        name = "it's $(touch pwned)"
        self.bind(states={"todo": name})
        n = self.fake.labelled("Loose", milestone=self.now())
        body = self.fails(errors.USAGE, "move", f"GH-{n}", "todo")
        self.assertIn(f"`gh label create {shlex.quote(name)} --repo acme/widgets`", body["message"])
        how = [m["how"] for m in self.ok("prepare", "--check")["missing"]]
        self.assertEqual(how, [f"`gh label create {shlex.quote(name)} --repo acme/widgets`, or "
                               "`work-item prepare`"])

    def test_a_mapped_backlog_label(self):
        self.fake.label("icebox")
        self.bind(states={"backlog": "icebox"})
        n = self.fake.labelled("Cold", ("icebox",))
        self.assertEqual(self.ok("get", f"GH-{n}")["state"], "backlog")
        self.assertNotIn("labels", self.ok("get", f"GH-{n}"))
        warm = self.fake.labelled("Warm", ("todo", "bug"), milestone=self.now())
        self.assertEqual(self.ok("move", f"GH-{warm}", "backlog")["state"], "backlog")
        self.assertEqual(self.names(warm), ["bug", "icebox"])
        new = self.ok("create", "--title", "Idea")
        self.assertEqual(self.names(int(new["id"].split("-")[1])), ["icebox"])

    def test_an_unusable_binding_is_not_an_empty_board(self):
        self.bind(owner="someone-else")
        self.assertIn("github.owner", self.fails(errors.USAGE, "list")["message"])

    def test_labels_page(self):
        self.fake.labels.clear()
        for i in range(120):
            self.fake.label(f"area-{i}")
        for name in ("todo", "in progress", "in review"):
            self.fake.label(name)
        n = self.fake.labelled("Loose", milestone=self.now())
        self.assertEqual(self.ok("move", f"GH-{n}", "todo")["state"], "todo")
        with mock.patch.object(github, "MAX_PAGES", 1):
            self.assertEqual(self.fails(errors.BACKEND, "list")["message"],
                             "more than 100 labels in acme/widgets; a read is refused rather "
                             "than cut short")

    def test_a_repeated_resolved_move_closes_once(self):
        n = self.fake.labelled("Work", ("in progress",), milestone=self.now())
        self.ok("move", f"GH-{n}", "canceled")
        self.assertEqual(self.ok("move", f"GH-{n}", "canceled")["state"], "canceled")
        self.assertEqual(self.mutations().count("WorkItemClose"), 1)
        self.assertNotIn("WorkItemReopen", self.mutations())


class PrepareTest(LabelCase):
    def setUp(self):
        super().setUp()
        self.fake.labels.clear()
        self.fake.label("bug")

    def test_check_reports_and_changes_nothing(self):
        result = self.ok("prepare", "--check")
        self.assertEqual(result["created"], [])
        self.assertEqual([(m["name"], m["for"], m["creatable"]) for m in result["missing"]],
                         [("todo", "todo", True), ("in progress", "in_progress", True),
                          ("in review", "in_review", True)])
        self.assertEqual(self.fake.rest_calls, [])

    def test_prepare_creates_the_labels_once(self):
        result = self.ok("prepare")
        self.assertEqual(([c["name"] for c in result["created"]], result["missing"]),
                         (["todo", "in progress", "in review"], []))
        self.assertTrue(all(call[2]["description"].startswith("work-item:")
                            for call in self.fake.rest_calls))
        self.assertEqual(self.ok("prepare"), {"created": [], "missing": []})
        self.assertEqual(len(self.fake.rest_calls), 3)

    def test_a_backlog_label_is_created_grey(self):
        self.bind(states={"backlog": "icebox"})
        created = self.ok("prepare")["created"]
        self.assertEqual([c["name"] for c in created], ["todo", "in progress", "in review", "icebox"])
        bodies = {call[2]["name"]: call[2] for call in self.fake.rest_calls}
        self.assertEqual(bodies["icebox"], {"name": "icebox", "color": "ededed",
                                            "description": "work-item: in the backlog, not yet "
                                                           "queued"})

    def test_doctor_reports_what_prepare_fixes(self):
        findings = [f for f in self.ok("doctor")["findings"] if f["check"] == "tracker-setup"]
        self.assertEqual(len(findings), 3)
        self.assertEqual(findings[0]["fix"], {"command": ["work-item", "prepare"]})


class BoardPrepareTest(GithubCase):
    def test_missing_options_are_reported_never_created(self):
        self.fake = FakeGitHub(options=["Todo", "In Progress", "Done"])
        result = self.ok("prepare")
        self.assertEqual(result["created"], [])
        self.assertEqual([m["for"] for m in result["missing"]], ["backlog", "in_review", "canceled"])
        self.assertIn("never added through the API", result["missing"][0]["how"])
        self.assertEqual((self.mutations(), self.fake.rest_calls), ([], []))

    def test_a_missing_board_is_reported(self):
        self.bind(project=7)
        missing = self.ok("prepare", "--check")["missing"]
        self.assertEqual([(m["kind"], m["creatable"]) for m in missing], [("board", False)])
        self.bind()
        self.fake.status_field = False
        missing = self.ok("prepare", "--check")["missing"]
        self.assertEqual([(m["kind"], m["name"]) for m in missing], [("status_field", "Status")])
        self.assertIn("has no single-select field named Status", missing[0]["how"])

    def test_one_record_per_missing_option(self):
        # done and canceled may share an option; missing, it is one record.
        self.bind_states(dict(STATES, canceled="Done"))
        self.fake = FakeGitHub(options=["Backlog", "Todo", "In Progress", "In Review"])
        missing = self.ok("prepare", "--check")["missing"]
        self.assertEqual([(m["kind"], m["name"], m["for"]) for m in missing],
                         [("status_option", "Done", "done")])

    def test_a_repository_it_cannot_see_is_the_bindings_error(self):
        self.bind(repo="gadgets")
        self.assertIn("github.repo", self.fails(errors.USAGE, "prepare", "--check")["message"])

    def test_a_complete_board_lacks_nothing(self):
        self.assertEqual(self.ok("prepare", "--check"), {"created": [], "missing": []})


class GhTokenTest(unittest.TestCase):
    def test_gh_fails_open(self):
        with mock.patch.object(github.shutil, "which", return_value=None):
            self.assertEqual(github._gh_token(), "")
        with mock.patch.object(github.shutil, "which", return_value="/usr/bin/gh"):
            for outcome in (subprocess.CompletedProcess([], 1, "", "not logged in"),
                            subprocess.TimeoutExpired("gh", 5), OSError("gone")):
                run = mock.Mock(side_effect=outcome) if isinstance(outcome, Exception) \
                    else mock.Mock(return_value=outcome)
                with mock.patch.object(github.subprocess, "run", run):
                    self.assertEqual(github._gh_token(), "", outcome)
            ok = subprocess.CompletedProcess([], 0, "gho_abc\n", "")
            with mock.patch.object(github.subprocess, "run", return_value=ok) as run:
                self.assertEqual(github._gh_token(), "gho_abc")
            self.assertEqual(run.call_args.args[0],
                             ["gh", "auth", "token", "--hostname", "github.com"])


class FakeTest(unittest.TestCase):
    def test_a_connection_needs_a_page_size_github_accepts(self):
        for args in ({}, {"first": 0}, {"first": 101}):
            with self.assertRaises(github_fake.Failure, msg=args):
                github_fake.connection([], args)
        self.assertEqual(github_fake.connection([1, 2, 3], {"first": 2})["nodes"], [1, 2])


class Handler(http.server.BaseHTTPRequestHandler):
    """Answers each request with the next canned (status, body, headers) of
    the server."""

    def _answer(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else None
        self.server.seen.append((self.command, self.path, dict(self.headers), body))
        status, text, extra = self.server.answers.pop(0)
        self.send_response(status)
        for name, value in extra.items():
            self.send_header(name, value)
        if 300 <= status < 400:
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/elsewhere")
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(text.encode())

    do_GET = do_POST = do_PATCH = _answer

    def log_message(self, *args):
        pass


class HttpTransportTest(unittest.TestCase):
    def setUp(self):
        self.server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self.server.seen, self.server.answers = [], []
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05},
                         daemon=True).start()
        self.transport = github.Transport("ghp_test", 5, url=f"http://127.0.0.1:{self.server.server_port}")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def answer(self, status, body, headers=None):
        self.server.answers.append((status, body, headers or {}))

    def test_graphql_with_a_bearer_token(self):
        self.answer(200, '{"data": {"viewer": {"id": "u"}}}')
        self.assertEqual(self.transport.post("WorkItemViewer", "query WorkItemViewer { viewer { id } }", {}),
                         {"data": {"viewer": {"id": "u"}}})
        method, path, headers, body = self.server.seen[0]
        self.assertEqual((method, path), ("POST", "/graphql"))
        self.assertEqual(headers["Authorization"], "bearer ghp_test")
        self.assertEqual(body["operationName"], "WorkItemViewer")

    def test_rest(self):
        self.answer(200, '{"number": 3}')
        self.assertEqual(self.transport.rest("PATCH", "/repos/a/b/milestones/3", {"state": "open"}),
                         {"number": 3})
        self.assertEqual(self.server.seen[0][:2], ("PATCH", "/repos/a/b/milestones/3"))

    def test_failures(self):
        for status, body, error in ((401, "{}", errors.CredentialRejected),
                                    (403, '{"message": "Resource not accessible"}', errors.CredentialRejected),
                                    (403, '{"message": "API rate limit exceeded"}', errors.BackendError),
                                    (404, '{"message": "Not Found"}', errors.NotFound),
                                    (422, '{"message": "Validation Failed"}', errors.Usage),
                                    (500, "", errors.BackendError),
                                    (502, '{"errors": [{"message": "x"}]}', errors.BackendError),
                                    (200, "<html>", errors.BackendError),
                                    (200, "[]", errors.BackendError)):
            self.answer(status, body)
            with self.assertRaises(error, msg=(status, body)):
                self.transport.rest("PATCH", "/repos/a/b/milestones/1", {})

    def test_rate_limits(self):
        self.answer(429, '{"message": "x"}')
        with self.assertRaises(errors.BackendError) as caught:
            self.transport.rest("PATCH", "/repos/a/b/milestones/1", {})
        self.assertEqual(caught.exception.message, "GitHub's rate limit was hit (x)")
        self.answer(403, '{"message": "Forbidden"}', {"X-RateLimit-Remaining": "0"})
        with self.assertRaises(errors.BackendError) as caught:
            self.transport.post("WorkItemViewer", "query WorkItemViewer { viewer { id } }", {})
        self.assertEqual(caught.exception.message, "GitHub's rate limit was hit (Forbidden)")

    def test_graphql_errors_with_an_error_status_reach_the_caller(self):
        answer = {"errors": [{"type": "NOT_FOUND", "message": "gone"}]}
        self.answer(502, json.dumps(answer))
        self.assertEqual(self.transport.post("WorkItemViewer",
                                             "query WorkItemViewer { viewer { id } }", {}), answer)

    def test_a_redirect_is_not_followed(self):
        self.answer(302, "{}")
        with self.assertRaises(errors.BackendError) as caught:
            self.transport.post("WorkItemViewer", "query WorkItemViewer { viewer { id } }", {})
        self.assertIn("redirect (HTTP 302)", caught.exception.message)
        self.assertEqual(len(self.server.seen), 1, "the token went nowhere else")


class CutShortHandler(http.server.BaseHTTPRequestHandler):
    status = 200

    def do_POST(self):
        # Read the request first: closing a socket with unread bytes in its
        # receive buffer sends an RST, which can reach the client before it
        # reads the short body and turn "cut short" into "unreachable".
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(self.status)
        self.send_header("Content-Length", "100")
        self.end_headers()
        self.wfile.write(b'{"data"')

    def log_message(self, *args):
        pass


class SocketFailuresTest(unittest.TestCase):
    QUERY = "query WorkItemViewer { viewer { id } }"

    def test_an_answer_cut_short(self):
        server = http.server.HTTPServer(("127.0.0.1", 0), CutShortHandler)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05},
                         daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        transport = github.Transport("ghp_test", 5, url=f"http://127.0.0.1:{server.server_port}")
        with self.assertRaises(errors.BackendError) as caught:
            transport.post("WorkItemViewer", self.QUERY, {})
        self.assertEqual(caught.exception.message, "GitHub's answer was cut short (IncompleteRead)")
        CutShortHandler.status = 500
        self.addCleanup(setattr, CutShortHandler, "status", 200)
        with self.assertRaises(errors.BackendError) as caught:
            transport.post("WorkItemViewer", self.QUERY, {})
        self.assertEqual(caught.exception.message, "GitHub answered HTTP 500, its answer cut short")

    def test_the_timeout_reaches_the_request(self):
        listener = socket.socket()
        self.addCleanup(listener.close)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)  # accepted by the backlog, never answered
        transport = github.Transport("ghp_test", 0.3,
                                     url=f"http://127.0.0.1:{listener.getsockname()[1]}")
        outcome = []

        def post():
            try:
                transport.post("WorkItemViewer", self.QUERY, {})
            except errors.BackendError as e:
                outcome.append(e.message)

        # In a thread, so a timeout that never reaches the socket fails this
        # test rather than hanging the suite.
        caller = threading.Thread(target=post, daemon=True)
        caller.start()
        caller.join(5)
        self.assertFalse(caller.is_alive(), "the request outlived its timeout")
        self.assertIn("unreachable", outcome[0])

    def test_an_unreachable_server(self):
        closed = github.Transport("ghp_test", 5, url="http://127.0.0.1:9")
        with self.assertRaises(errors.BackendError) as caught:
            closed.post("WorkItemViewer", self.QUERY, {})
        self.assertIn("GitHub is unreachable", caught.exception.message)


if __name__ == "__main__":
    unittest.main()
