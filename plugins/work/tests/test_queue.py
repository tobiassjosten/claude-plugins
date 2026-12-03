import unittest

import support  # noqa: F401
from workitem import queue
from workitem.model import Item, Project


def ids(result):
    return [r["item"]["id"] for r in result["ready"]]


class QueueTest(unittest.TestCase):
    def setUp(self):
        self.projects = [
            Project(id="b", name="B", status="now", priority=2, order=1),
            Project(id="a", name="A", status="now", priority=1, order=2),
            Project(id="u", name="U", status="now", priority=None, order=0),
            Project(id="n", name="N", status="next", priority=1, order=3),
            Project(id="l", name="L", status="later", order=4),
        ]

    def test_project_priority_then_age(self):
        items = [
            Item(id="B-1", title="b old", state="todo", project="b", created="2026-01-01"),
            Item(id="A-2", title="a new", state="todo", project="a", created="2026-03-01"),
            Item(id="A-1", title="a old", state="todo", project="a", created="2026-02-01"),
            Item(id="U-1", title="unprioritised", state="todo", project="u", created="2025-01-01"),
            Item(id="N-1", title="next project", state="todo", project="n"),
        ]
        self.assertEqual(ids(queue.build(self.projects, items, set())), ["A-1", "A-2", "B-1", "U-1"])

    def test_source_order_when_no_dates(self):
        items = [Item(id="T-9", title="x", state="todo", project="a", order=1),
                 Item(id="T-2", title="y", state="todo", project="a", order=2)]
        self.assertEqual(ids(queue.build(self.projects, items, set())), ["T-9", "T-2"])

    def test_held_items(self):
        items = [
            Item(id="A-1", title="blocked", state="todo", project="a", blocked_by=["A-2"]),
            Item(id="A-2", title="blocker", state="in_progress", project="a"),
            Item(id="A-3", title="Not ready — placeholder", state="todo", project="a"),
            Item(id="A-4", title="claimed", state="todo", project="a"),
        ]
        unblocked = Item(id="A-5", title="unblocked", state="todo", project="a")
        elsewhere = Item(id="A-6", title="blocked elsewhere", state="todo", project="a", blocked_by=["OPS-9"])
        self.assertEqual(ids(queue.build(self.projects, items + [unblocked, elsewhere], {"A-4"})), ["A-5"])
        result = queue.build(self.projects, items + [elsewhere], {"A-4"})
        reasons = {h["id"]: h["reason"] for w in result["waiting"] for h in w["held"]}
        self.assertEqual(reasons, {"A-1": "blocked by A-2", "A-3": "placeholder", "A-4": "claimed by a tree",
                                   "A-6": "blocked by OPS-9"})

    def test_waiting_and_next_project(self):
        items = [
            Item(id="A-1", title="blocked", state="todo", project="a", blocked_by=["A-2"]),
            Item(id="A-2", title="in flight", state="in_review", project="a"),
        ]
        result = queue.build(self.projects, items, set())
        self.assertEqual(result["ready"], [])
        waiting = {w["project"]["id"]: w for w in result["waiting"]}
        self.assertEqual(waiting["a"]["held"][0]["reason"], "blocked by A-2")
        self.assertEqual(waiting["a"]["in_flight"], ["A-2"])
        self.assertTrue(waiting["b"]["empty"])
        self.assertEqual(result["next_project"]["id"], "n")

    def test_one_project(self):
        items = [Item(id="A-1", title="a", state="todo", project="a"),
                 Item(id="B-1", title="b", state="todo", project="b")]
        self.assertEqual(ids(queue.build(self.projects, items, set(), only_project="B")), ["B-1"])


if __name__ == "__main__":
    unittest.main()
