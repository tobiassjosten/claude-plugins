"""The files backend, verb by verb, through the CLI as skills call it."""

import os
import unittest

import support
from support import cli
from workitem import errors

ANATOMY = """## Context
Why.

## Acceptance Criteria
- [ ] Returns rows
- [ ] Has a test

## Definition of Done
- [ ] Verification passes
"""


class FilesTest(unittest.TestCase):
    def setUp(self):
        self.repo = support.Repo("files", worktree=True)
        self.tree = self.repo.main
        cli(self.tree, "project", "create", "--name", "Billing export", "--status", "now",
            "--done-when", "CSV: downloadable", "--priority", "2")
        cli(self.tree, "project", "create", "--name", "Search", "--status", "now", "--priority", "1")
        cli(self.tree, "project", "create", "--name", "Onboarding", "--status", "next")

    def tearDown(self):
        self.repo.cleanup()

    def create(self, title, *args, body=ANATOMY):
        code, item = cli(self.tree, "create", "--title", title, "--description-stdin", *args, stdin=body)
        self.assertEqual(code, 0, item)
        return item

    def test_create_and_get(self):
        item = self.create("Add endpoint", "--project", "billing-export", "--state", "todo")
        self.assertEqual((item["id"], item["state"], item["project"]), ("W-1", "todo", "billing-export"))
        self.assertEqual(item["path"], os.path.join("work", "W-1-add-endpoint.md"))
        _, got = cli(self.tree, "get", "W-1")
        self.assertEqual(got["description"], ANATOMY.strip("\n"))
        self.assertIn("created", got)

    def test_a_standalone_item_is_queued_and_worked(self):
        code, item = cli(self.tree, "create", "--title", "x", "--state", "todo")
        self.assertEqual((code, item["state"], item.get("project")), (0, "todo", None))
        self.create("Pool item")
        for state in ("todo", "in_progress", "in_review"):
            code, item = cli(self.tree, "move", "W-2", state)
            self.assertEqual((code, item["state"]), (0, state))
        self.assertEqual(cli(self.tree, "move", "W-2", "todo")[0], 0)
        code, item = cli(self.tree, "claim", "W-2")
        self.assertEqual((code, item["state"]), (0, "in_progress"))
        code, item = cli(self.tree, "release", "W-2")
        self.assertEqual((code, item["state"]), (0, "todo"))

    def test_claim_assigns_and_reads_back(self):
        self.create("Add endpoint", "--project", "billing-export", "--state", "todo")
        code, item = cli(self.tree, "claim", "W-1")
        self.assertEqual((code, item["state"], item["assignee"]), (0, "in_progress", "Tester"))
        _, mine = cli(self.tree, "list", "--mine", "--state", "in_progress,in_review")
        self.assertEqual([i["id"] for i in mine], ["W-1"])

    def test_release_unassigns_and_requeues(self):
        self.create("Add endpoint", "--project", "billing-export", "--state", "todo")
        cli(self.tree, "claim", "W-1")
        code, item = cli(self.tree, "release", "W-1")
        self.assertEqual((code, item["state"]), (0, "todo"), item)
        _, got = cli(self.tree, "get", "W-1")
        self.assertIsNone(got.get("assignee"))
        _, mine = cli(self.tree, "list", "--mine")
        self.assertEqual(mine, [])

    def test_release_refuses_an_item_that_is_not_your_claim(self):
        self.create("Add endpoint", "--project", "billing-export", "--state", "todo")
        code, body = cli(self.tree, "release", "W-1")
        self.assertEqual(code, errors.USAGE, body)
        self.assertIn("not claimed", body["message"])
        cli(self.tree, "claim", "W-1")
        path = os.path.join(self.tree, "work", "W-1-add-endpoint.md")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace("assignee: Tester", "assignee: Someone"))
        code, body = cli(self.tree, "release", "W-1")
        self.assertEqual(code, errors.USAGE, body)
        _, got = cli(self.tree, "get", "W-1")
        self.assertEqual((got["state"], got["assignee"]), ("in_progress", "Someone"))

    def test_comments_and_editing_the_plan(self):
        self.create("Add endpoint", "--project", "billing-export")
        _, c1 = cli(self.tree, "comment", "W-1", stdin="Plan: one")
        cli(self.tree, "comment", "W-1", stdin="Progress\n\nwith a paragraph")
        _, edited = cli(self.tree, "comment", "W-1", "--edit", c1["id"], stdin="Plan: two")
        self.assertEqual(edited["body"], "Plan: two")
        _, got = cli(self.tree, "get", "W-1", "--comments")
        self.assertEqual([c["body"] for c in got["comments"]], ["Plan: two", "Progress\n\nwith a paragraph"])
        self.assertEqual(got["description"], ANATOMY.strip("\n"))
        self.assertEqual(cli(self.tree, "comment", "W-1", "--edit", "c9", stdin="x")[0], errors.NOT_FOUND)
        self.assertEqual(cli(self.tree, "comment", "W-1", stdin="  ")[0], errors.USAGE)

    def test_tick_keeps_the_log(self):
        self.create("Add endpoint", "--project", "billing-export")
        cli(self.tree, "comment", "W-1", stdin="- [ ] a box in a comment is not a criterion")
        code, body = cli(self.tree, "tick", "W-1", "has a test")
        self.assertEqual((code, body["box"]["section"]), (0, "Acceptance Criteria"))
        _, got = cli(self.tree, "get", "W-1", "--comments")
        self.assertIn("- [x] Has a test", got["description"])
        self.assertEqual(len(got["comments"]), 1)

    def test_link_and_queue(self):
        self.create("Schema", "--project", "billing-export", "--state", "todo")
        self.create("Endpoint", "--project", "billing-export", "--state", "todo", "--blocked-by", "W-1")
        self.create("Index", "--project", "search", "--state", "todo")
        self.create("Placeholder", "--project", "search", "--state", "todo",
                    body="Not ready — placeholder: waiting on copy\n")
        _, q = cli(self.tree, "queue")
        self.assertEqual([r["item"]["id"] for r in q["ready"]], ["W-3", "W-1"])
        cli(self.tree, "move", "W-1", "done")
        self.assertNotIn("blocked_by", cli(self.tree, "get", "W-2")[1], "a done blocker is not listed")
        self.assertIn("W-1", self.repo.read(self.tree, "work/W-2-endpoint.md"), "but stays in the file")
        _, q = cli(self.tree, "queue", "--project", "Billing Export")
        self.assertEqual([r["item"]["id"] for r in q["ready"]], ["W-2"])
        self.assertEqual(cli(self.tree, "queue", "--project", "nope")[0], errors.NOT_FOUND)
        self.assertEqual(cli(self.tree, "link", "W-2", "--blocked-by", "W-1", "--remove")[0], 0)
        self.assertNotIn("W-1", self.repo.read(self.tree, "work/W-2-endpoint.md"))

    def test_a_canceled_or_differently_cased_blocker_is_resolved(self):
        self.create("Blocker", "--project", "billing-export", "--state", "todo")
        self.create("Other blocker", "--project", "billing-export", "--state", "todo")
        self.create("Endpoint", "--project", "billing-export", "--state", "todo")
        self.repo.write(self.tree, "work/W-3-endpoint.md", self.repo.read(self.tree, "work/W-3-endpoint.md")
                        .replace("state: todo", 'state: todo\nblocked_by: ["w-1", "W-2"]'))
        cli(self.tree, "move", "W-1", "done")
        cli(self.tree, "move", "W-2", "canceled")
        self.assertNotIn("blocked_by", cli(self.tree, "get", "W-3")[1])
        _, q = cli(self.tree, "queue")
        self.assertEqual([r["item"]["id"] for r in q["ready"]], ["W-3"])

    def test_a_blocker_that_names_no_item_still_blocks(self):
        self.create("Endpoint", "--project", "billing-export", "--state", "todo")
        self.repo.write(self.tree, "work/W-1-endpoint.md",
                        self.repo.read(self.tree, "work/W-1-endpoint.md").replace("state: todo", 'state: todo\nblocked_by: ["W-99"]'))
        self.assertEqual(cli(self.tree, "get", "W-1")[1]["blocked_by"], ["W-99"])
        _, q = cli(self.tree, "queue")
        self.assertEqual(q["ready"], [])
        self.assertEqual(cli(self.tree, "link", "W-1", "--blocked-by", "W-98", "--remove")[0], errors.NOT_FOUND)
        self.assertEqual(cli(self.tree, "link", "W-1", "--blocked-by", "w-99", "--remove")[0], 0)
        self.assertNotIn("W-99", self.repo.read(self.tree, "work/W-1-endpoint.md"))

    def test_a_now_project_with_every_item_done_reads_empty(self):
        self.create("Schema", "--project", "billing-export", "--state", "todo")
        cli(self.tree, "move", "W-1", "done")
        _, q = cli(self.tree, "queue", "--project", "billing-export")
        self.assertTrue(q["waiting"][0]["empty"])

    def test_queue_honours_markers_from_every_tree(self):
        self.create("Schema", "--project", "billing-export", "--state", "todo")
        self.repo.mark(self.repo.worktree, "W-1", source="files")
        _, q = cli(self.tree, "queue")
        self.assertEqual(q["ready"], [])
        self.assertEqual(q["next_project"]["id"], "onboarding")

    def test_queue_puts_standalone_items_first(self):
        self.create("Schema", "--project", "search", "--state", "todo")
        self.create("Loose fix", "--state", "todo")
        self.create("Pool idea")
        _, q = cli(self.tree, "queue")
        self.assertEqual([(r["project"] or {}).get("id") for r in q["ready"]], [None, "search"])
        self.assertEqual([r["item"]["id"] for r in q["ready"]], ["W-2", "W-1"])
        _, q = cli(self.tree, "queue", "--project", "search")
        self.assertEqual([r["item"]["id"] for r in q["ready"]], ["W-1"])

    def test_edit(self):
        self.create("Add endpoint", "--project", "billing-export")
        _, item = cli(self.tree, "edit", "W-1", "--title", "Add the endpoint", "--project", "search")
        self.assertEqual((item["title"], item["project"]), ("Add the endpoint", "search"))
        cli(self.tree, "move", "W-1", "todo")
        _, item = cli(self.tree, "edit", "W-1", "--no-project")
        self.assertEqual((item["state"], item.get("project")), ("todo", None))
        self.assertEqual(cli(self.tree, "edit", "W-1")[0], errors.USAGE)

    def test_every_state_reads_back(self):
        self.create("Add endpoint", "--project", "billing-export")
        for state in ("todo", "in_progress", "in_review", "done", "canceled", "backlog"):
            code, item = cli(self.tree, "move", "W-1", state)
            self.assertEqual((code, item["state"]), (0, state))

    def test_dates_left_on_a_project_still_read(self):
        path = os.path.join(self.tree, "work", "projects", "billing-export.md")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertTrue(text.startswith("---\n"), text)
        with open(path, "w", encoding="utf-8") as f:
            f.write("---\nstart: 2026-11-30\ntarget: 2026-12-07\n" + text[4:])
        _, project = cli(self.tree, "project", "edit", "billing-export", "--priority", "3")
        self.assertEqual((project["start"], project["target"], project["priority"]),
                         ("2026-11-30", "2026-12-07", 3))

    def test_projects(self):
        _, projects = cli(self.tree, "project", "list", "--status", "now")
        self.assertEqual([p["id"] for p in projects], ["billing-export", "search"])
        _, project = cli(self.tree, "project", "edit", "billing-export", "--priority", "3")
        self.assertEqual(project["priority"], 3)
        self.assertEqual(project["done_when"], "CSV: downloadable")
        _, c = cli(self.tree, "project", "comment", "billing-export", stdin="Done-when checked with the user")
        self.assertEqual(c["id"], "c1")
        _, project = cli(self.tree, "project", "move", "billing-export", "done")
        self.assertEqual(project["status"], "done")
        self.assertEqual(cli(self.tree, "project", "create", "--name", "Search", "--status", "now")[0],
                         errors.USAGE)

    def test_files_without_frontmatter_are_ignored(self):
        self.repo.write(self.tree, "work/README.md", "# How we track work\n")
        _, items = cli(self.tree, "list")
        self.assertEqual(items, [])

    def test_whoami_and_capabilities(self):
        self.assertEqual(cli(self.tree, "whoami")[1], {"name": "Tester"})
        _, caps = cli(self.tree, "capabilities")
        self.assertEqual(caps["unsupported"], {})
        self.assertTrue(caps["in_repository"])


if __name__ == "__main__":
    unittest.main()
