"""The todo backend, verb by verb, through the CLI as skills call it."""

import unittest

import support
from support import cli
from workitem import errors

EXISTING = """# TODO

> House notes for this file.

A legacy task with no id

## Now: Billing export
> Done when: invoices download as CSV
> Shared context line.

T-1 Add the invoices query
- [ ] Returns one row per invoice

T-2 Add the CSV endpoint [blocked-by: T-1]
- [ ] Streams rows
- [ ] Has a handler test

## Later: Search
> Done when: search is fast

T-3 Profile the search page

## Backlog

T-4 Look into flaky test
"""


class TodoTest(unittest.TestCase):
    def setUp(self):
        self.repo = support.Repo("todo")
        self.tree = self.repo.main
        self.repo.write(self.tree, "TODO.md", EXISTING)

    def tearDown(self):
        self.repo.cleanup()

    def todo(self):
        return self.repo.read(self.tree, "TODO.md")

    def test_untouched_file_round_trips(self):
        # A no-op edit must leave every byte the backend does not own alone.
        code, _ = cli(self.tree, "edit", "T-4", "--title", "Look into flaky test")
        self.assertEqual(code, 0)
        self.assertEqual(self.todo(), EXISTING)

    def test_list_and_derived_states(self):
        code, items = cli(self.tree, "list")
        self.assertEqual(code, 0)
        by_id = {i["id"]: i for i in items}
        self.assertEqual(by_id["T-1"]["state"], "todo")
        self.assertEqual(by_id["T-2"]["blocked_by"], ["T-1"])
        self.assertEqual(by_id["T-3"]["state"], "backlog")
        self.assertEqual(by_id["T-3"]["project"], "search")
        self.assertNotIn("project", by_id["T-4"])
        self.assertEqual(by_id["untagged:1"]["title"], "A legacy task with no id")

    def test_list_filters(self):
        _, items = cli(self.tree, "list", "--state", "todo")
        self.assertEqual([i["id"] for i in items], ["T-1", "T-2"])
        _, items = cli(self.tree, "list", "--project", "Search")
        self.assertEqual([i["id"] for i in items], ["T-3"])
        _, items = cli(self.tree, "list", "--no-project", "--query", "flaky")
        self.assertEqual([i["id"] for i in items], ["T-4"])
        code, body = cli(self.tree, "list", "--mine")
        self.assertEqual(code, errors.UNSUPPORTED)
        self.assertIn("instead", body)

    def test_get(self):
        code, item = cli(self.tree, "get", "t-2")
        self.assertEqual(code, 0)
        self.assertEqual(item["description"], "- [ ] Streams rows\n- [ ] Has a handler test")
        self.assertEqual(item["path"], "TODO.md")
        self.assertEqual(cli(self.tree, "get", "T-99")[0], errors.NOT_FOUND)

    def test_create_into_now_project_is_todo(self):
        code, item = cli(self.tree, "create", "--title", "Add the download button",
                         "--project", "billing-export", "--blocked-by", "T-2",
                         "--description-stdin", stdin="- [ ] Button downloads the CSV\n")
        self.assertEqual(code, 0)
        self.assertEqual((item["id"], item["state"]), ("T-5", "todo"))
        self.assertIn("T-5 Add the download button [blocked-by: T-2]\n- [ ] Button downloads the CSV\n\n## Later",
                      self.todo())

    def test_create_defaults_to_the_pool(self):
        _, item = cli(self.tree, "create", "--title", "Loose idea")
        self.assertEqual(item["state"], "backlog")
        self.assertTrue(self.todo().endswith("T-4 Look into flaky test\n\nT-5 Loose idea\n"))

    def test_create_refuses_what_the_method_forbids(self):
        self.assertEqual(cli(self.tree, "create", "--title", "x", "--project", "search", "--state", "todo")[0],
                         errors.USAGE)
        self.assertEqual(cli(self.tree, "create", "--title", "x", "--state", "in_progress",
                             "--project", "billing-export")[0], errors.UNSUPPORTED)
        self.assertEqual(cli(self.tree, "create", "--title", "x", "--project", "nope")[0], errors.NOT_FOUND)
        self.assertEqual(cli(self.tree, "create", "--title", "x", "--blocked-by", "T-77")[0], errors.NOT_FOUND)

    def test_backlog_in_a_now_project_is_tagged(self):
        code, item = cli(self.tree, "move", "T-1", "backlog")
        self.assertEqual((code, item["state"]), (0, "backlog"))
        self.assertIn("T-1 Add the invoices query [backlog]\n", self.todo())
        code, item = cli(self.tree, "move", "T-1", "todo")
        self.assertEqual((code, item["state"]), (0, "todo"))
        self.assertIn("T-1 Add the invoices query\n", self.todo())

    def test_todo_outside_a_bet_is_refused(self):
        self.assertEqual(cli(self.tree, "move", "T-3", "todo")[0], errors.USAGE)

    def test_in_flight_states_are_unsupported(self):
        for state in ("in_progress", "in_review"):
            code, body = cli(self.tree, "move", "T-1", state)
            self.assertEqual(code, errors.UNSUPPORTED)
            self.assertIn("task marker", body["instead"])
        code, body = cli(self.tree, "claim", "T-1")
        self.assertEqual(code, errors.UNSUPPORTED)
        code, body = cli(self.tree, "release", "T-1")
        self.assertEqual(code, errors.UNSUPPORTED)
        self.assertIn("task-marker clear", body["instead"])

    def test_done_removes_the_task_and_unblocks(self):
        code, body = cli(self.tree, "move", "T-1", "done")
        self.assertEqual(code, 0)
        self.assertTrue(body["removed"])
        self.assertNotIn("T-1 ", self.todo())
        self.assertIn("> Shared context line.\n\nT-2 Add the CSV endpoint", self.todo())
        _, q = cli(self.tree, "queue")
        self.assertEqual([r["item"]["id"] for r in q["ready"]], ["T-2"])
        self.assertNotIn("[blocked-by: T-1]", self.todo(), "a removed task's id leaves every tag")
        self.assertNotIn("blocked_by", cli(self.tree, "get", "T-2")[1])

    def test_a_reused_id_inherits_no_blocker(self):
        cli(self.tree, "link", "T-3", "--blocked-by", "T-4")
        # Removed by hand, as older tooling does: its tag stays behind.
        todo = self.todo()
        self.repo.write(self.tree, "TODO.md", todo.replace("T-4 Look into flaky test\n", ""))
        self.assertIn("[blocked-by: T-4]", self.todo())
        _, new = cli(self.tree, "create", "--title", "Unrelated")
        self.assertEqual(new["id"], "T-4", "the highest id is handed out again")
        self.assertNotIn("blocked_by", cli(self.tree, "get", "T-3")[1])
        self.assertNotIn("[blocked-by: T-4]", self.todo())

    def test_tick(self):
        code, body = cli(self.tree, "tick", "T-2", "handler")
        self.assertEqual(code, 0)
        self.assertEqual(body["box"]["index"], 2)
        self.assertIn("- [x] Has a handler test", self.todo())
        self.assertEqual(cli(self.tree, "tick", "T-2", "nothing")[0], errors.NOT_FOUND)

    def test_link(self):
        _, item = cli(self.tree, "link", "T-1", "--blocked-by", "T-4")
        self.assertEqual(item["blocked_by"], ["T-4"])
        _, item = cli(self.tree, "link", "T-2", "--blocked-by", "T-1", "--remove")
        self.assertNotIn("blocked_by", item)
        self.assertIn("T-2 Add the CSV endpoint\n", self.todo())
        self.assertEqual(cli(self.tree, "link", "T-1", "--blocked-by", "T-1")[0], errors.USAGE)

    def test_edit_moves_between_projects(self):
        _, item = cli(self.tree, "edit", "T-3", "--project", "billing-export")
        self.assertEqual((item["project"], item["state"]), ("billing-export", "backlog"))
        self.assertIn("T-3 Profile the search page [backlog]", self.todo())
        _, item = cli(self.tree, "edit", "T-3", "--no-project")
        self.assertEqual(item["state"], "backlog")
        self.assertNotIn("project", item)
        self.assertTrue(self.todo().endswith("T-4 Look into flaky test\n\nT-3 Profile the search page\n"),
                        "a backlog task with no project goes to the pool, its tag dropped")

    def test_a_todo_section_holds_standalone_tasks(self):
        text = EXISTING.replace("## Now: Billing export",
                                "## Todo\n\nT-5 Fix the footer link\nT-6 Not now [backlog]\n\n"
                                "## Now: Billing export")
        self.repo.write(self.tree, "TODO.md", text)
        _, items = cli(self.tree, "list", "--no-project")
        by_id = {i["id"]: i for i in items}
        self.assertEqual(by_id["T-5"]["state"], "todo")
        self.assertNotIn("project", by_id["T-5"])
        self.assertEqual(by_id["T-6"]["state"], "backlog")
        self.assertNotIn("project", by_id["T-6"])
        cli(self.tree, "edit", "T-5", "--title", "Fix the footer link")
        self.assertEqual(self.todo(), text, "a file with a `## Todo` section round-trips")
        code, item = cli(self.tree, "move", "T-6", "todo")
        self.assertEqual((code, item["state"]), (0, "todo"))
        self.assertIn("## Todo\n\nT-5 Fix the footer link\nT-6 Not now\n\n## Now", self.todo(),
                      "the tag is dropped and the task keeps its place")

    def test_the_todo_heading_ignores_case(self):
        self.repo.write(self.tree, "TODO.md", "# TODO\n\n## TODO\n\nT-1 Fix the footer link\n")
        _, item = cli(self.tree, "get", "T-1")
        self.assertEqual(item["state"], "todo")
        cli(self.tree, "create", "--title", "Fix the header", "--state", "todo")
        self.assertEqual(self.todo(), "# TODO\n\n## TODO\n\nT-1 Fix the footer link\n\nT-2 Fix the header\n")

    def test_a_line_with_no_id_is_never_queued(self):
        self.repo.write(self.tree, "TODO.md", EXISTING.replace(
            "## Now: Billing export",
            "## Todo\n\nBuy milk\nT-5 Fix the footer link\n\n## Now: Billing export").replace(
            "T-1 Add the invoices query\n", "Hand-written line\nT-1 Add the invoices query\n"))
        _, items = cli(self.tree, "list")
        by_title = {i["title"]: i for i in items}
        self.assertEqual(by_title["Buy milk"]["state"], "backlog")
        self.assertEqual(by_title["Hand-written line"]["state"], "backlog")
        _, q = cli(self.tree, "queue")
        self.assertEqual([r["item"]["id"] for r in q["ready"]], ["T-5", "T-1"])

    def test_create_todo_with_no_project_opens_the_todo_section(self):
        code, item = cli(self.tree, "create", "--title", "Fix the footer link", "--state", "todo")
        self.assertEqual(code, 0)
        self.assertEqual(item["state"], "todo")
        self.assertNotIn("project", item)
        self.assertIn("A legacy task with no id\n\n## Todo\nT-5 Fix the footer link\n\n## Now: Billing export",
                      self.todo())
        _, item = cli(self.tree, "create", "--title", "Fix the header", "--state", "todo")
        self.assertIn("## Todo\nT-5 Fix the footer link\n\nT-6 Fix the header\n\n## Now: Billing export",
                      self.todo())
        self.assertEqual(self.todo().count("## Todo"), 1)
        _, items = cli(self.tree, "list")
        self.assertEqual(next(i for i in items if i["id"] == "untagged:1")["state"], "backlog",
                         "the preamble's lines stay out of the new section")

    def test_create_todo_after_a_preamble_with_no_blank_line(self):
        self.repo.write(self.tree, "TODO.md", "# TODO\n## Now: A\n\nT-1 x\n")
        cli(self.tree, "create", "--title", "y", "--state", "todo")
        self.assertEqual(self.todo(), "# TODO\n\n## Todo\nT-2 y\n\n## Now: A\n\nT-1 x\n")

    def test_create_todo_in_an_empty_file(self):
        self.repo.write(self.tree, "TODO.md", "")
        cli(self.tree, "create", "--title", "First", "--state", "todo")
        self.assertEqual(self.todo(), "## Todo\nT-1 First\n")

    def test_edit_no_project_queues_a_todo_task(self):
        _, item = cli(self.tree, "edit", "T-1", "--no-project")
        self.assertEqual(item["state"], "todo")
        self.assertNotIn("project", item)
        self.assertIn("## Todo\nT-1 Add the invoices query\n- [ ] Returns one row per invoice\n\n## Now", self.todo())
        self.assertIn("> Shared context line.\n\nT-2 Add the CSV endpoint", self.todo())

    def test_an_edit_that_keeps_the_section_keeps_the_place(self):
        cli(self.tree, "create", "--title", "A", "--state", "todo")
        cli(self.tree, "create", "--title", "B", "--state", "todo")
        before = self.todo()
        for args in (("T-5", "--no-project"), ("T-1", "--project", "billing-export"), ("T-4", "--no-project")):
            code, _ = cli(self.tree, "edit", *args)
            self.assertEqual(code, 0, args)
            self.assertEqual(self.todo(), before, args)
        _, q = cli(self.tree, "queue")
        self.assertEqual([r["item"]["id"] for r in q["ready"]][:2], ["T-5", "T-6"])

    def test_a_todo_task_moved_into_a_later_project_is_backlog(self):
        _, item = cli(self.tree, "edit", "T-1", "--project", "search")
        self.assertEqual((item["project"], item["state"]), ("search", "backlog"))
        self.assertIn("T-3 Profile the search page\n\nT-1 Add the invoices query\n- [ ] Returns one row per invoice\n\n## Backlog",
                      self.todo())
        cli(self.tree, "create", "--title", "Fix the footer link", "--state", "todo")
        _, item = cli(self.tree, "edit", "T-5", "--project", "search")
        self.assertEqual((item["project"], item["state"]), ("search", "backlog"))
        self.assertIn("T-1 Add the invoices query\n- [ ] Returns one row per invoice\n\nT-5 Fix the footer link\n\n## Backlog",
                      self.todo())

    def test_a_task_in_a_plain_section_is_queued_standalone(self):
        self.repo.write(self.tree, "TODO.md", EXISTING + "\n## Notes\n\nT-9 Tidy the notes\n")
        code, item = cli(self.tree, "move", "T-9", "todo")
        self.assertEqual((code, item["state"]), (0, "todo"))
        self.assertNotIn("project", item)
        self.assertIn("## Todo\nT-9 Tidy the notes\n\n## Now", self.todo())
        self.assertTrue(self.todo().endswith("## Notes\n"))

    def test_standalone_tasks_move_between_sections(self):
        cli(self.tree, "create", "--title", "Fix the footer link", "--state", "todo")
        code, item = cli(self.tree, "move", "T-5", "backlog")
        self.assertEqual((code, item["state"]), (0, "backlog"))
        self.assertTrue(self.todo().endswith("T-4 Look into flaky test\n\nT-5 Fix the footer link\n"))
        self.assertNotIn("T-5 Fix the footer link [backlog]", self.todo())
        code, item = cli(self.tree, "move", "T-4", "todo")
        self.assertEqual((code, item["state"]), (0, "todo"))
        self.assertIn("## Todo\nT-4 Look into flaky test\n\n## Now", self.todo())
        _, item = cli(self.tree, "edit", "T-4", "--project", "billing-export")
        self.assertEqual((item["project"], item["state"]), ("billing-export", "todo"))
        self.assertIn("T-4 Look into flaky test\n\n## Later", self.todo())

    def test_queue_puts_the_todo_section_first(self):
        self.repo.write(self.tree, "TODO.md", EXISTING.replace(
            "## Now: Billing export",
            "## Todo\n\nT-5 Fix the footer link\nT-6 Fix the header [blocked-by: T-1]\n"
            "T-7 Fix the sidebar\n\n## Now: Billing export"))
        _, q = cli(self.tree, "queue")
        self.assertEqual([(r["item"]["id"], r["project"] and r["project"]["id"]) for r in q["ready"]],
                         [("T-5", None), ("T-7", None), ("T-1", "billing-export")])
        _, q = cli(self.tree, "queue", "--project", "billing-export")
        self.assertEqual([r["item"]["id"] for r in q["ready"]], ["T-1"])
        self.repo.mark(self.tree, "T-5")
        cli(self.tree, "move", "T-7", "backlog")
        _, q = cli(self.tree, "queue")
        self.assertEqual([r["item"]["id"] for r in q["ready"]], ["T-1"])
        self.assertIsNone(q["waiting"][0]["project"])
        self.assertEqual({h["id"]: h["reason"] for h in q["waiting"][0]["held"]}["T-5"], "claimed by a tree")
        self.assertEqual([h["id"] for h in q["waiting"][0]["held"]], ["T-5", "T-6"])

    def test_comments_are_unsupported(self):
        code, body = cli(self.tree, "comment", "T-1", stdin="plan")
        self.assertEqual(code, errors.UNSUPPORTED)
        self.assertIn("plan file", body["instead"])

    def test_queue(self):
        _, q = cli(self.tree, "queue")
        self.assertEqual([r["item"]["id"] for r in q["ready"]], ["T-1"])

    def test_queue_project_is_resolved(self):
        for ref in ("Billing export", "billing-export"):
            _, q = cli(self.tree, "queue", "--project", ref)
            self.assertEqual([r["item"]["id"] for r in q["ready"]], ["T-1"], ref)
        self.assertEqual(cli(self.tree, "queue", "--project", "nope")[0], errors.NOT_FOUND)

    def test_queue_skips_a_claimed_task(self):
        self.repo.mark(self.tree, "T-1")
        _, q = cli(self.tree, "queue")
        self.assertEqual(q["ready"], [])
        self.assertEqual(q["waiting"][0]["held"][0]["reason"], "claimed by a tree")

    def test_projects(self):
        _, projects = cli(self.tree, "project", "list")
        self.assertEqual([(p["id"], p["status"], p["priority"]) for p in projects],
                         [("billing-export", "now", 1), ("search", "later", 1)])
        _, project = cli(self.tree, "project", "get", "billing-export")
        self.assertEqual(project["done_when"], "invoices download as CSV")
        self.assertEqual(project["description"], "Shared context line.")

    def test_dates_left_on_a_project_stay_fields(self):
        self.repo.write(self.tree, "TODO.md", EXISTING.replace(
            "> Done when: invoices download as CSV\n",
            "> Done when: invoices download as CSV\n> Start: 2026-11-30\n> Target: 2026-12-07\n"))
        _, project = cli(self.tree, "project", "get", "billing-export")
        self.assertEqual((project["start"], project["target"], project["done_when"],
                          project["description"]),
                         ("2026-11-30", "2026-12-07", "invoices download as CSV",
                          "Shared context line."))

    def test_an_edit_leaves_stored_dates_as_they_are(self):
        self.repo.write(self.tree, "TODO.md", EXISTING.replace(
            "> Done when: invoices download as CSV\n",
            "> Done when: invoices download as CSV\n> Start: 2026-11-30\n> Target: 2026-12-07\n"))
        code, project = cli(self.tree, "project", "edit", "billing-export", "--name", "Invoices",
                            "--done-when", "CSV downloads", "--description-stdin",
                            stdin="New context.\n")
        self.assertEqual(code, 0, project)
        self.assertEqual((project["name"], project["done_when"], project["description"],
                          project["start"], project["target"]),
                         ("Invoices", "CSV downloads", "New context.", "2026-11-30", "2026-12-07"))
        self.assertIn("## Now: Invoices\n> Done when: CSV downloads\n> Start: 2026-11-30\n"
                      "> Target: 2026-12-07\n> New context.\n", self.todo())
        _, project = cli(self.tree, "project", "edit", "invoices", "--done-when", "")
        self.assertNotIn("done_when", project)
        self.assertIn("## Now: Invoices\n> Start: 2026-11-30\n> Target: 2026-12-07\n"
                      "> New context.\n", self.todo())

    def test_project_lifecycle(self):
        code, project = cli(self.tree, "project", "create", "--name", "Onboarding", "--status", "next",
                            "--done-when", "a new editor can log in", "--description-stdin", stdin="Why.\n")
        self.assertEqual((code, project["id"]), (0, "onboarding"))
        self.assertIn("## Next: Onboarding\n> Done when: a new editor can log in\n> Why.\n\n## Backlog", self.todo())
        _, project = cli(self.tree, "project", "move", "onboarding", "now")
        self.assertEqual(project["status"], "now")
        _, project = cli(self.tree, "project", "move", "onboarding", "done")
        self.assertTrue(project["removed"])
        self.assertNotIn("Onboarding", self.todo())

    def test_project_with_tasks_cannot_close(self):
        self.assertEqual(cli(self.tree, "project", "move", "search", "dropped")[0], errors.USAGE)

    def test_project_priority_is_unsupported(self):
        code, body = cli(self.tree, "project", "edit", "search", "--priority", "1")
        self.assertEqual(code, errors.UNSUPPORTED)
        self.assertIn("order of the sections", body["instead"])

    def test_promoting_a_project_queues_its_tasks(self):
        cli(self.tree, "project", "move", "search", "now")
        _, item = cli(self.tree, "get", "T-3")
        self.assertEqual(item["state"], "todo")

    def test_missing_file_is_an_empty_board(self):
        self.repo.write(self.tree, "TODO.md", "")
        _, items = cli(self.tree, "list")
        self.assertEqual(items, [])
        _, item = cli(self.tree, "create", "--title", "First")
        self.assertEqual(item["id"], "T-1")
        self.assertEqual(self.todo(), "## Backlog\nT-1 First\n")

    def test_capabilities(self):
        _, caps = cli(self.tree, "capabilities")
        self.assertIn("tick", caps["supported"])
        self.assertIn("comment", caps["unsupported"])
        self.assertIn("in_progress", caps["unsupported_states"])
        self.assertTrue(caps["in_repository"])


if __name__ == "__main__":
    unittest.main()
