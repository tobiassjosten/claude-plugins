"""The linear backend, verb by verb, against a fake workspace.

The CLI runs in-process with the transport swapped for linear_fake.FakeLinear,
which checks every request against Linear's schema. The real transport is
tested against a local HTTP server. Nothing here reaches Linear.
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
from linear_fake import PROJECT_STATES, STATES, FakeLinear
from workitem import cli, config, errors, gates, hookctx
from workitem.backends import linear

ANATOMY = """## Context
Why.

## Acceptance Criteria
- [ ] Returns rows
- [ ] Has a test
"""


def binding(team="ENG", **extra):
    data = {"version": 1, "backend": "linear", "linear": dict({"team": team}, **extra),
            "states": dict(STATES), "project_states": dict(PROJECT_STATES)}
    return data


class LinearCase(unittest.TestCase):
    def setUp(self):
        self.repo = support.Repo()
        self.tree = self.repo.main
        self.bind()
        self.fake = FakeLinear()
        self.keys = []
        self.env = mock.patch.dict(os.environ, {"LINEAR_API_KEY": "lin_api_test"})
        self.env.start()

        def transport(key, timeout=10):
            self.keys.append((key, timeout))
            return self.fake

        self.transport = mock.patch.object(linear, "Transport", transport)
        self.transport.start()

    def tearDown(self):
        self.transport.stop()
        self.env.stop()
        self.repo.cleanup()

    def bind(self, **change):
        data = binding()
        data.update(change)
        self.repo.write(self.tree, ".claude/work-item-source.json", json.dumps(data))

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

    def backend(self):
        return linear.LinearBackend(config.load(self.tree))


class ItemsTest(LinearCase):
    def setUp(self):
        super().setUp()
        self.billing = self.fake.add_project("Billing export", priority=2, summary="CSV downloadable")

    def test_create_and_get(self):
        item = self.ok("create", "--title", "Add endpoint", "--state", "todo", "--project",
                       "Billing export", "--description-stdin", stdin=ANATOMY)
        self.assertEqual((item["id"], item["state"], item["project"]), ("ENG-1", "todo", "Billing export"))
        got = self.ok("get", "ENG-1")
        self.assertEqual(got["description"], ANATOMY)
        self.assertEqual(got["url"], "https://linear.app/fake/issue/eng-1")
        self.assertIn("created", got)
        self.assertEqual(self.keys[0], ("lin_api_test", 10))

    def test_queued_items_need_a_project(self):
        self.assertEqual(self.run_cli("create", "--title", "x", "--state", "todo")[0], errors.USAGE)
        self.fake.add_issue("Pool item", state="Backlog")
        self.assertEqual(self.run_cli("move", "ENG-1", "todo")[0], errors.USAGE)
        self.assertEqual(self.run_cli("create", "--title", "two\nlines")[0], errors.USAGE)

    def test_claim_assigns_and_reads_back(self):
        self.fake.add_issue("Add endpoint", project=self.billing)
        item = self.ok("claim", "ENG-1")
        self.assertEqual((item["state"], item["assignee"]), ("in_progress", "tess"))
        mine = self.ok("list", "--mine", "--state", "in_progress,in_review")
        self.assertEqual([i["id"] for i in mine], ["ENG-1"])
        self.assertEqual(self.ok("whoami"), {"id": "user-1", "name": "tess", "full_name": "Tess Ter"})

    def test_a_move_that_does_not_take_is_a_read_back_mismatch(self):
        self.fake.add_issue("Add endpoint", project=self.billing)
        self.fake.ignore_state_changes = True
        code, body = self.run_cli("move", "ENG-1", "in_review")
        self.assertEqual(code, errors.READ_BACK, body)

    def test_states_the_binding_does_not_name_read_by_type(self):
        self.fake.states.append({"id": "state-qa", "name": "QA", "type": "started"})
        self.fake.add_issue("Untriaged", state="Triage")
        self.fake.add_issue("In QA", project=self.billing)
        self.fake.issue("ENG-2")["stateId"] = "state-qa"
        self.fake.add_issue("Reviewing", state="In Review", project=self.billing)
        self.assertEqual(self.ok("get", "ENG-1")["state"], "backlog")
        self.assertEqual(self.ok("get", "ENG-2")["state"], "in_progress")
        listed = self.ok("list", "--state", "in_progress")
        self.assertEqual([i["id"] for i in listed], ["ENG-2"])
        self.assertEqual([i["id"] for i in self.ok("list", "--state", "in_review")], ["ENG-3"])

    def test_a_state_the_team_lacks_is_a_binding_error(self):
        states = dict(STATES, in_review="Code Review")
        self.bind(states=states)
        self.fake.add_issue("Add endpoint", project=self.billing)
        code, body = self.run_cli("move", "ENG-1", "in_review")
        self.assertEqual(code, errors.USAGE)
        self.assertIn("'Code Review' (states.in_review", body["message"])

    def test_list_filters(self):
        self.fake.add_issue("Add CSV endpoint", project=self.billing)
        self.fake.add_issue("Loose", state="Backlog", description="mentions csv too")
        self.fake.add_issue("Shipped", state="Done", project=self.billing)
        self.assertEqual([i["id"] for i in self.ok("list", "--no-project")], ["ENG-2"])
        self.assertEqual([i["id"] for i in self.ok("list", "--project", "billing export")], ["ENG-1", "ENG-3"])
        self.assertEqual([i["id"] for i in self.ok("list", "--query", "CSV")], ["ENG-1", "ENG-2"])
        self.assertEqual([i["id"] for i in self.ok("list", "--state", "todo,done")], ["ENG-1", "ENG-3"])

    def test_edit(self):
        self.fake.add_issue("Old", state="Backlog")
        item = self.ok("edit", "ENG-1", "--title", "New", "--project", self.billing["slugId"])
        self.assertEqual((item["title"], item["project"]), ("New", "Billing export"))
        self.assertNotIn("project", self.ok("edit", "ENG-1", "--no-project"))
        self.ok("move", "ENG-1", "backlog")
        self.ok("edit", "ENG-1", "--project", "Billing export")
        self.ok("move", "ENG-1", "todo")
        self.assertEqual(self.run_cli("edit", "ENG-1", "--no-project")[0], errors.USAGE)

    def test_comments_and_editing_the_plan(self):
        self.fake.add_issue("Add endpoint", project=self.billing)
        plan = self.ok("comment", "ENG-1", stdin="Plan: v1")
        self.ok("comment", "ENG-1", stdin="Progress")
        self.ok("comment", "ENG-1", "--edit", plan["id"], stdin="Plan: v2")
        got = self.ok("get", "ENG-1", "--comments")
        self.assertEqual([c["body"] for c in got["comments"]], ["Plan: v2", "Progress"])
        self.assertEqual(got["comments"][0]["author"], "tess")
        self.assertEqual(self.run_cli("comment", "ENG-1", stdin="  ")[0], errors.USAGE)
        self.assertEqual(self.run_cli("comment", "ENG-1", "--edit", "nope", stdin="x")[0], errors.NOT_FOUND)

    def test_blockers(self):
        self.fake.add_issue("Blocker", project=self.billing)
        self.fake.add_issue("Blocked", project=self.billing)
        self.assertEqual(self.ok("link", "ENG-2", "--blocked-by", "ENG-1")["blocked_by"], ["ENG-1"])
        self.ok("link", "ENG-2", "--blocked-by", "ENG-1")
        self.assertEqual(len(self.fake.relations), 1, "linking twice adds one relation")
        self.assertNotIn("blocked_by", self.ok("link", "ENG-2", "--blocked-by", "ENG-1", "--remove"))
        self.assertEqual(self.run_cli("link", "ENG-1", "--blocked-by", "ENG-1")[0], errors.USAGE)
        created = self.ok("create", "--title", "Third", "--blocked-by", "ENG-1")
        self.assertEqual(created["blocked_by"], ["ENG-1"])

    def test_tick(self):
        self.fake.add_issue("Add endpoint", project=self.billing, description=ANATOMY)
        box = self.ok("tick", "ENG-1", "Has a test")["box"]
        self.assertEqual((box["index"], box["checked"]), (2, True))
        self.assertIn("- [x] Has a test", self.fake.issue("ENG-1")["description"])

    def test_missing_items(self):
        self.assertEqual(self.run_cli("get", "ENG-9")[0], errors.NOT_FOUND)
        self.assertEqual(self.run_cli("link", "ENG-9", "--blocked-by", "ENG-8")[0], errors.NOT_FOUND)
        self.assertEqual(self.run_cli("list", "--project", "Nope")[0], errors.NOT_FOUND)

    def test_queue(self):
        search = self.fake.add_project("Search", priority=1)
        unprioritised = self.fake.add_project("Docs", priority=0)
        self.fake.add_project("Onboarding", status="Planned")
        self.fake.add_issue("Billing first", project=self.billing)
        self.fake.add_issue("Search blocker", state="In Progress", project=search)
        self.fake.add_issue("Search blocked", project=search)
        self.fake.block("ENG-2", "ENG-3")
        self.fake.add_issue("Docs item", project=unprioritised)
        self.fake.add_issue("Done blocker", state="Done", project=unprioritised)
        self.fake.add_issue("Docs unblocked", project=unprioritised)
        self.fake.block("ENG-5", "ENG-6")
        result = self.ok("queue")
        self.assertEqual([r["item"]["id"] for r in result["ready"]], ["ENG-1", "ENG-4", "ENG-6"])
        self.assertEqual(result["waiting"][0]["held"][0]["reason"], "blocked by ENG-2")
        self.assertEqual(result["next_project"]["name"], "Onboarding")
        listed = [c for c in self.fake.calls if c[0] == "WorkItemIssues"]
        self.assertNotIn("Done", json.dumps(listed[-1][1]), "the queue reads open items only")


class ProjectsTest(LinearCase):
    def test_create_list_get_edit_move(self):
        made = self.ok("project", "create", "--name", "Billing export", "--status", "now",
                       "--done-when", "an editor downloads CSV", "--priority", "2",
                       "--description-stdin", stdin="Shared context.")
        self.assertEqual((made["status"], made["done_when"], made["priority"]),
                         ("now", "an editor downloads CSV", 2))
        self.assertEqual(self.ok("project", "get", made["id"])["description"], "Shared context.")
        self.assertEqual(self.ok("project", "get", "billing EXPORT")["id"], made["id"])
        edited = self.ok("project", "edit", made["id"], "--start", "2026-12-01", "--target",
                         "2026-12-08", "--priority", "0")
        self.assertEqual((edited["start"], edited["target"]), ("2026-12-01", "2026-12-08"))
        self.assertNotIn("priority", edited)
        self.assertEqual(self.ok("project", "move", made["id"], "done")["status"], "done")
        self.assertEqual([p["name"] for p in self.ok("project", "list", "--status", "done")],
                         ["Billing export"])
        self.assertEqual(self.ok("project", "list", "--status", "now"), [])

    def test_statuses_the_binding_does_not_name_read_by_type(self):
        self.fake.add_project("Parked", status="Paused")
        self.assertEqual(self.ok("project", "list")[0]["status"], "later")

    def test_limits(self):
        self.assertEqual(self.run_cli("project", "create", "--name", "X", "--status", "now",
                                      "--priority", "5")[0], errors.USAGE)
        code, body = self.run_cli("project", "create", "--name", "X", "--status", "now",
                                  "--done-when", "x" * 256)
        self.assertEqual(code, errors.BACKEND, body)
        self.bind(project_states=dict(PROJECT_STATES, now="Active"))
        code, body = self.run_cli("project", "create", "--name", "Y", "--status", "now")
        self.assertEqual(code, errors.USAGE)
        self.assertIn("project_states.now", body["message"])

    def test_project_comment(self):
        project = self.fake.add_project("Billing export")
        comment = self.ok("project", "comment", project["slugId"], stdin="Week one went well.")
        self.assertEqual((comment["body"], comment["author"]), ("Week one went well.", "tess"))
        stored = next(iter(self.fake.comments.values()))
        self.assertEqual(stored["projectId"], project["id"])


class TransportFailuresTest(LinearCase):
    def test_a_missing_key(self):
        self.env.stop()
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("LINEAR_API_KEY", None)
            code, body = self.run_cli("list")
        self.env.start()
        self.assertEqual(code, errors.CREDENTIAL_MISSING)
        self.assertIn("LINEAR_API_KEY", body["message"])

    def test_the_key_comes_from_the_named_variable_or_env_local(self):
        self.bind(linear={"team": "ENG", "auth_env": "MY_LINEAR"})
        self.repo.write(self.tree, ".env.local", "MY_LINEAR=lin_api_local\n")
        self.ok("list")
        self.assertEqual(self.keys[-1][0], "lin_api_local")

    def test_graphql_errors(self):
        self.fake.answer = {"errors": [{"message": "Authentication required",
                                        "extensions": {"code": "AUTHENTICATION_ERROR"}}]}
        self.assertEqual(self.run_cli("list")[0], errors.CREDENTIAL_REJECTED)
        self.fake.answer = {"errors": [{"message": "Too many", "extensions": {"code": "RATELIMITED"}}]}
        code, body = self.run_cli("list")
        self.assertEqual(code, errors.BACKEND)
        self.assertIn("rate limit", body["message"])
        self.fake.answer = {"data": None}
        self.assertEqual(self.run_cli("list")[0], errors.BACKEND)

    def test_teams(self):
        self.bind(linear={"team": "engineering"})
        self.fake.add_issue("x", state="Backlog")
        self.assertEqual(len(self.ok("list")), 1, "a team by name, in any case")
        self.bind(linear={"team": "Nope"})
        self.assertEqual(self.run_cli("project", "list")[0], errors.NOT_FOUND)
        self.bind(linear={"team": "OPS"})
        self.fake.extra_teams.append({"id": "team-2", "key": "OPS", "name": "ENG"})
        self.assertEqual(self.ok("list"), [], "a key matches by key alone, never a name")

    def test_pages_are_followed_and_never_silently_cut(self):
        for n in range(5):
            self.fake.add_issue(f"Item {n}", state="Backlog")
        with mock.patch.object(linear, "PAGE", 2):
            self.assertEqual(len(self.ok("list")), 5)
            with mock.patch.object(linear, "MAX_PAGES", 2):
                code, body = self.run_cli("list")
        self.assertEqual(code, errors.BACKEND, body)


class LocalTest(LinearCase):
    """What must not touch the network: the gates build a backend too."""

    def test_capabilities_and_id_shape_are_local(self):
        caps = self.ok("capabilities")
        self.assertEqual(caps["unsupported"], {})
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(self.backend().id_pattern(), r"ENG-\d+")
        self.bind(linear={"team": "Engineering"})
        cfg = config.load(self.tree)
        self.assertEqual(gates._backend_shape(cfg, "ENG-4"), (True, r"ENG-\d+"))
        self.assertEqual(self.fake.calls, [])


class SessionStartTest(LinearCase):
    def test_in_flight_work_and_the_bound_item(self):
        billing = self.fake.add_project("Billing export")
        self.fake.add_issue("Mine", state="In Progress", project=billing, assignee="user-1")
        self.fake.add_issue("Also mine", state="In Review", project=billing, assignee="user-1")
        self.fake.add_issue("Not mine", state="In Progress", project=billing)
        self.repo.mark(self.tree, "ENG-1", "Mine", source="linear")
        text = hookctx.status(config.load(self.tree), self.tree)
        self.assertIn("This tree is working ENG-1: Mine [in_progress]", text)
        self.assertIn("ENG-2  [in_review]  Also mine", text)
        self.assertNotIn("Not mine", text)
        self.assertEqual({timeout for _, timeout in self.keys}, {hookctx.REQUEST_TIMEOUT})
        self.assertLessEqual(len(self.fake.calls), 2)

    def test_an_unreadable_board_is_unknown(self):
        self.fake.answer = {"errors": [{"message": "Authentication required",
                                        "extensions": {"code": "AUTHENTICATION_ERROR"}}]}
        text = hookctx.status(config.load(self.tree), self.tree)
        self.assertIn("unknown, not as empty", text)


class Handler(http.server.BaseHTTPRequestHandler):
    """Answers each POST with the next canned (status, body) of the server."""

    def do_POST(self):
        self.server.seen.append((dict(self.headers), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
        status, body = self.server.answers.pop(0)
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args):
        pass


class HttpTransportTest(unittest.TestCase):
    def setUp(self):
        self.server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self.server.seen, self.server.answers = [], []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.transport = linear.Transport("lin_api_test", url=f"http://127.0.0.1:{self.server.server_port}/", timeout=5)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def post(self, status, body):
        self.server.answers.append((status, body))
        return self.transport.post("WorkItemViewer", "query WorkItemViewer { viewer { id } }", {})

    def test_sends_the_key_verbatim(self):
        self.assertEqual(self.post(200, '{"data": {"viewer": {"id": "u"}}}'), {"data": {"viewer": {"id": "u"}}})
        headers, body = self.server.seen[0]
        self.assertEqual(headers["Authorization"], "lin_api_test")
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertEqual(body["operationName"], "WorkItemViewer")

    def test_failures(self):
        with self.assertRaises(errors.CredentialRejected):
            self.post(401, "{}")
        self.assertIn("errors", self.post(400, '{"errors": [{"message": "bad"}]}'))
        with self.assertRaises(errors.BackendError):
            self.post(500, "")
        with self.assertRaises(errors.BackendError):
            self.post(200, "<html>")
        with self.assertRaises(errors.BackendError):
            self.post(200, "[]")
        self.tearDown()
        with self.assertRaises(errors.BackendError):
            self.transport.post("WorkItemViewer", "query WorkItemViewer { viewer { id } }", {})
        self.setUp()


if __name__ == "__main__":
    unittest.main()
