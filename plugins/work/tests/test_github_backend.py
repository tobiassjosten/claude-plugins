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
import threading
import unittest
from unittest import mock

import support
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
        return [name for name, _ in self.fake.calls if not name.startswith(("WorkItemBoard",
                "WorkItemIssue", "WorkItemViewer", "WorkItemMilestones", "WorkItemComments",
                "WorkItemLabels"))]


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

    def test_a_listing_pages_and_refuses_to_truncate(self):
        for n in range(150):
            self.fake.add_issue(f"I{n}", "Backlog", created=f"2026-10-01T00:{n // 60:02d}:{n % 60:02d}Z")
        self.assertEqual(len(self.ok("list")), 150)
        with mock.patch.object(github, "MAX_PAGES", 1):
            self.assertIn("refused rather than cut short", self.fails(errors.BACKEND, "list")["message"])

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

    def test_a_state_the_board_lacks(self):
        self.fake = FakeGitHub(options=["Todo", "Done"])
        m = self.now()
        n = self.fake.add_issue("Queued", "Todo", milestone=m)
        body = self.fails(errors.USAGE, "claim", f"GH-{n}")
        self.assertIn("states.in_progress", body["message"])
        self.assertEqual(self.mutations(), [], "refused before any write")


class WriteTest(GithubCase):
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
        self.assertIsNotNone(self.fake.issues[3]["item"], "backlog items are put on the board too")

    def test_create_refuses_before_writing(self):
        self.fails(errors.USAGE, "create", "--title", "Queued", "--state", "todo")
        self.fails(errors.NOT_FOUND, "create", "--title", "X", "--project", "Nope")
        self.fails(errors.NOT_FOUND, "create", "--title", "X", "--blocked-by", "GH-9")
        self.assertEqual(self.mutations(), [])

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

    def test_queued_items_need_a_project(self):
        n = self.fake.add_issue("Loose", "Backlog")
        self.fails(errors.USAGE, "move", f"GH-{n}", "todo")
        self.fails(errors.USAGE, "claim", f"GH-{n}")
        self.assertEqual(self.mutations(), [])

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
        self.fails(errors.USAGE, "edit", f"GH-{q}", "--no-project")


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

    def test_a_milestone_without_a_header(self):
        self.fake.add_milestone("Old", "Just notes.")
        self.fake.add_milestone("Closed", "", state="CLOSED")
        got = {p["name"]: p["status"] for p in self.ok("project", "list")}
        self.assertEqual(got, {"Old": "later", "Closed": "done"})
        self.assertEqual(self.ok("project", "get", "Old")["description"], "Just notes.")

    def test_edit(self):
        self.now()
        project = self.ok("project", "edit", "1", "--name", "CSV export", "--priority", "1",
                          "--start", "2026-12-14", "--target", "2026-12-18",
                          "--description-stdin", stdin="New context.")
        self.assertEqual((project["name"], project["priority"], project["start"], project["target"],
                          project["status"], project["done_when"]),
                         ("CSV export", 1, "2026-12-14", "2026-12-18", "now", "Export ships"))
        self.fails(errors.USAGE, "project", "edit", "1", "--target", "18/12")
        self.fails(errors.USAGE, "project", "edit", "1", "--done-when", "two\nlines")
        self.assertIsNone(self.ok("project", "edit", "1", "--target", "").get("target"))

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

    def test_graphql_errors(self):
        self.fake.answer = {"errors": [{"type": "INSUFFICIENT_SCOPES", "message": "needs project"}]}
        body = self.fails(errors.CREDENTIAL_REJECTED, "list")
        self.assertIn("gh auth refresh -s project", body["instead"])
        self.fake.answer = {"errors": [{"type": "RATE_LIMITED", "message": "slow down"}]}
        self.assertIn("rate limit", self.fails(errors.BACKEND, "list")["message"])


class LabelCase(GithubCase):
    """A binding without a board: the open states are labels."""

    def setUp(self):
        super().setUp()
        self.bind()
        for name in ("todo", "in progress", "in review", "bug"):
            self.fake.label(name)

    def bind(self, **block):
        data = binding(**block)
        del data["github"]["project"]
        del data["states"]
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
        got = {i["title"]: (i["state"], i.get("labels")) for i in self.ok("list")}
        self.assertEqual(got, {"Loose": ("backlog", None), "Queued": ("todo", None),
                               "Working": ("in_progress", ["bug"]),
                               "Racing": ("in_review", ["todo", "in review"]),
                               "Shipped": ("done", None)})
        self.assertNotIn("WorkItemBoard", [name for name, _ in self.fake.calls])

    def test_no_project_scope_is_needed(self):
        self.fake.labelled("Loose")
        self.ok("list")
        queries = [v for name, v in self.fake.calls if name in ("WorkItemIssues", "WorkItemIssue")]
        self.assertTrue(queries)
        self.assertIn("issue", self.ok("capabilities")["notes"][0])
        # projectItems is never selected: the fake's schema check would
        # accept it, so check the query text the backend builds.
        self.assertNotIn("projectItems", github.GithubBackend(config.load(self.tree)).issue_fields)

    def test_moves_swap_the_state_label(self):
        m = self.now()
        n = self.fake.labelled("Work", ("todo", "bug"), milestone=m)
        item = self.ok("claim", f"GH-{n}")
        self.assertEqual((item["state"], item["assignee"]), ("in_progress", "tess"))
        self.assertEqual(self.names(n), ["bug", "in progress"])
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
        self.repo.write(self.tree, ".claude/work-item-source.json", json.dumps(dict(
            json.loads(self.repo.read(self.tree, ".claude/work-item-source.json")),
            states={"todo": "ready"})))
        m = self.now()
        n = self.fake.labelled("Loose", milestone=m)
        body = self.fails(errors.USAGE, "move", f"GH-{n}", "todo")
        self.assertIn("gh label create 'ready'", body["message"])
        self.assertEqual(self.mutations(), [])

    def test_a_mapped_backlog_label(self):
        self.fake.label("icebox")
        self.repo.write(self.tree, ".claude/work-item-source.json", json.dumps(dict(
            json.loads(self.repo.read(self.tree, ".claude/work-item-source.json")),
            states={"backlog": "icebox"})))
        n = self.fake.labelled("Cold", ("icebox",))
        self.assertEqual(self.ok("get", f"GH-{n}")["state"], "backlog")
        self.assertNotIn("labels", self.ok("get", f"GH-{n}"))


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
        self.assertEqual(self.mutations(), [])

    def test_a_missing_board_is_reported(self):
        self.bind(project=7)
        missing = self.ok("prepare", "--check")["missing"]
        self.assertEqual([(m["kind"], m["creatable"]) for m in missing], [("board", False)])

    def test_a_complete_board_lacks_nothing(self):
        self.assertEqual(self.ok("prepare", "--check"), {"created": [], "missing": []})


class Handler(http.server.BaseHTTPRequestHandler):
    """Answers each request with the next canned (status, body) of the server."""

    def _answer(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else None
        self.server.seen.append((self.command, self.path, dict(self.headers), body))
        status, text = self.server.answers.pop(0)
        self.send_response(status)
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

    def answer(self, status, body):
        self.server.answers.append((status, body))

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
                                    (200, "<html>", errors.BackendError),
                                    (200, "[]", errors.BackendError)):
            self.answer(status, body)
            with self.assertRaises(error, msg=(status, body)):
                self.transport.rest("PATCH", "/repos/a/b/milestones/1", {})

    def test_a_redirect_is_not_followed(self):
        self.answer(302, "{}")
        with self.assertRaises(errors.BackendError) as caught:
            self.transport.post("WorkItemViewer", "query WorkItemViewer { viewer { id } }", {})
        self.assertIn("redirect (HTTP 302)", caught.exception.message)
        self.assertEqual(len(self.server.seen), 1, "the token went nowhere else")


if __name__ == "__main__":
    unittest.main()
