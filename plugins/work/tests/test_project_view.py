"""bin/project-view: one project's work, by section, with the command that moves
each item on — judged by view.build, read by view.gather."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import support
from support import cli
from workitem import errors, view
from workitem.model import Item, Project

PROJECT_VIEW = os.path.join(support.PLUGIN, "bin", "project-view")
REVIEW_STATE = os.path.join(support.PLUGIN, "bin", "review-state")
REVIEW_DIFF = os.path.join(support.PLUGIN, "bin", "review-diff")

PROJECT = Project(id="p", name="Project view", status="now", target="2026-12-27",
                  url="https://example.test/p")


def item(item_id, state, created="2026-12-01", **kw):
    return Item(id=item_id, title=kw.pop("title", f"Item {item_id}"), state=state, project="p",
                created=created, url=f"https://example.test/{item_id}", **kw)


def mark(item_id, tree, gone=False, place=view.TASK_TREE, **extra):
    return dict({"SOURCE": "files", "ID": item_id, "TREE": tree, "GONE": gone, "PLACE": place,
                 "GIT_DIR": f"/git/{item_id}"}, **extra)


def built(open_items, done=(), markers=(), reviews=None, project=PROJECT, outside=None):
    return view.build(project, list(open_items), list(done), list(markers), reviews or {}, outside)


def section(result, key):
    return next((s["entries"] for s in result["sections"] if s["key"] == key), None)


def ids(result, key):
    return [e["id"] for e in section(result, key) or []]


def rounds(defects, rejected=0, fixed=0, base="aa", tree="bb", kind="full"):
    return (f"- round: base={base} tree={tree} kind={kind} by=/polish defects={defects} fix-written=0 "
            f"rejected={rejected} defects-fixed={fixed} preferences=0 preferences-applied=0 (2026-12-20)\n")


def state(converged=(), records="", snapshot="s", base="aa"):
    return {"converged": list(converged), "rounds": view.parse_rounds(records, base),
            "snapshot": snapshot, "base": base}


def hermetic():
    """The suite's git environment for code that shells out in-process, so a
    GIT_DIR or global config in the runner's environment never reaches it."""
    return mock.patch.dict(os.environ, support.env(), clear=True)


class ParseTest(unittest.TestCase):
    def test_the_rounds_of_this_base_only(self):
        text = rounds(4, base="aa") + rounds(9, base="other") + rounds(1, base="aa", kind="delta")
        self.assertEqual([(r["kind"], r["defects"]) for r in view.parse_rounds(text, "aa")],
                         [("full", 4), ("delta", 1)])
        self.assertEqual(view.parse_rounds(text, "zz"), [])

    def test_hash_fields_that_look_numeric_are_not_counts(self):
        parsed = view.parse_rounds(rounds(1, base="1234", tree="5678"), "1234")[0]
        self.assertNotIn("base", parsed)
        self.assertNotIn("tree", parsed)
        self.assertEqual(parsed["defects"], 1)

    def test_open_defects(self):
        def count(text):
            return view.open_defects(view.parse_rounds(text, "aa"))
        self.assertEqual(count(rounds(5, 1, 2)), 2)
        # Clamped: a record can count more fixed and rejected than found.
        self.assertEqual(count(rounds(1, 1, 1)), 0)
        # A clean delta check reads only the fixes: what its full review left
        # open stays open.
        self.assertEqual(count(rounds(3, 0, 1) + rounds(0, kind="delta")), 2)
        self.assertEqual(count(rounds(3, 0, 1) + rounds(2, 0, 1, kind="delta")), 3)
        # An earlier full review's leftovers are read again by the next one.
        self.assertEqual(count(rounds(4) + rounds(1, 0, 1)), 0)
        # A resumed round carries the earlier run's open defects and starts
        # the count afresh, as a full review does.
        self.assertEqual(count(rounds(4) + rounds(3, 0, 1, kind="resumed")), 2)
        self.assertEqual(count(rounds(4) + rounds(2, 0, 2, kind="resumed")
                               + rounds(1, 0, 0, kind="delta")), 1)
        # A record from before defects-fixed= existed cannot tell.
        self.assertEqual(view.open_defects([{"kind": "full", "defects": 4, "rejected": 0}]), 0)
        self.assertEqual(view.open_defects([]), 0)

    def test_converged_entries_carry_tree_and_from(self):
        ledger = ("- settled: base=aa x — y. (2026-12-20)\n"
                  "- converged: tree=t1 from=f1 coverage=full — clean. (2026-12-20)\n")
        self.assertEqual(view.parse_ledger(ledger), [("t1", "f1")])

    def test_records_split_on_newline_alone(self):
        for sep in ("\u2028", "\u2029", "\x85", "\x0b", "\x0c", "\x1c"):
            ledger = f"- settled: base=aa x{sep}- converged: tree=s from=aa coverage=full — y. (2026-12-20)\n"
            self.assertEqual(view.parse_ledger(ledger), [], repr(sep))
            text = rounds(1).rstrip("\n") + sep + rounds(5)
            self.assertEqual(len(view.parse_rounds(text, "aa")), 1, repr(sep))
        self.assertEqual(view._lines("a\rb\r\nc\n"), ["a\rb", "c", ""])

    def test_review_state_outside_a_work_tree_is_an_error_not_clean(self):
        with tempfile.TemporaryDirectory() as empty, hermetic():
            result = view.review_state(empty)
        self.assertIn("error", result)
        self.assertNotIn("converged", result)


class ReviewStateTest(unittest.TestCase):
    def test_no_history_shared_with_the_target_reads_rounds_on_the_empty_tree(self):
        repo = support.Repo()
        try:
            main = repo.main
            support.git(main, "update-ref", "refs/remotes/origin/main", "HEAD")
            support.git(main, "checkout", "-q", "--orphan", "other")
            repo.write(main, "f.txt", "x\n")
            support.git(main, "add", ".")
            support.git(main, "commit", "-q", "-m", "orphan")
            empty = support.git(main, "hash-object", "-t", "tree", os.devnull)
            snapshot = subprocess.run([REVIEW_DIFF, "--tree"], cwd=main, capture_output=True, text=True,
                                      env=support.env(), check=True).stdout.strip()
            for args, line in (
                    (["append"], f"- converged: tree={snapshot} from={empty} coverage=full — clean. (2026-12-20)\n"),
                    (["record"], rounds(3, 0, 1, base=empty, tree="b1"))):
                subprocess.run([REVIEW_STATE, *args], cwd=main, input=line, capture_output=True, text=True,
                               check=True, env=support.env(REVIEW_ROUNDS_LOG=os.path.join(repo.root, "log")))
            with hermetic():
                result = view.review_state(main)
        finally:
            repo.cleanup()
        self.assertNotIn("error", result)
        self.assertEqual(result["base"], empty)
        self.assertEqual(result["converged"], [])
        self.assertEqual(view.open_defects(result["rounds"]), 2)

    def test_a_branch_ahead_of_its_target_is_based_on_the_merge_base(self):
        repo = support.Repo()
        try:
            main = repo.main
            support.git(main, "update-ref", "refs/remotes/origin/main", "HEAD")
            merge_base = support.git(main, "rev-parse", "HEAD^{tree}")
            support.git(main, "checkout", "-q", "-b", "work")
            repo.write(main, "f.txt", "x\n")
            support.git(main, "add", ".")
            support.git(main, "commit", "-q", "-m", "ahead")
            self.assertNotEqual(support.git(main, "rev-parse", "HEAD^{tree}"), merge_base)
            snapshot = subprocess.run([REVIEW_DIFF, "--tree"], cwd=main, capture_output=True, text=True,
                                      env=support.env(), check=True).stdout.strip()
            for args, line in (
                    (["append"], f"- converged: tree={snapshot} from={merge_base} coverage=full — clean. (2026-12-20)\n"),
                    (["record"], rounds(2, 0, 1, base=merge_base, tree="b1"))):
                subprocess.run([REVIEW_STATE, *args], cwd=main, input=line, capture_output=True, text=True,
                               check=True, env=support.env(REVIEW_ROUNDS_LOG=os.path.join(repo.root, "log")))
            with hermetic():
                result = view.review_state(main)
            # A lone \r is no line break to review-state's grep, so a record
            # after one inside free text is not read either.
            ledger = support.git(main, "rev-parse", "--absolute-git-dir") + "/review/ledger.md"
            with open(ledger, "a", encoding="utf-8", newline="") as f:
                f.write(f"- settled: base={merge_base} x\r- converged: tree=other from={merge_base} — y.\n")
            with hermetic():
                planted = view.review_state(main)
        finally:
            repo.cleanup()
        self.assertEqual(result["base"], merge_base)
        self.assertEqual(result["converged"], [(snapshot, merge_base)])
        self.assertEqual(planted["converged"], [(snapshot, merge_base)])
        self.assertEqual(view.open_defects(result["rounds"]), 1)
        self.assertEqual(view._review(result), ("converged", 0))


    def test_with_no_origin_a_committed_branch_reads_the_base_polish_records(self):
        repo = support.Repo()
        try:
            main = repo.main
            support.git(main, "checkout", "-q", "-b", "work")
            repo.write(main, "f.txt", "x\n")
            support.git(main, "add", ".")
            support.git(main, "commit", "-q", "-m", "ahead")
            env = support.env(REVIEW_ROUNDS_LOG=os.path.join(repo.root, "log"))
            base = subprocess.run([REVIEW_DIFF, "--from"], cwd=main, capture_output=True, text=True,
                                  env=env, check=True).stdout.strip()
            self.assertEqual(base, support.git(main, "merge-base", "main", "HEAD"))
            subprocess.run([REVIEW_STATE, "record"], cwd=main, input=rounds(2, 0, 1, base=base, tree="b1"),
                           capture_output=True, text=True, check=True, env=env)
            with hermetic():
                result = view.review_state(main)
        finally:
            repo.cleanup()
        self.assertEqual(result["base"], base)
        self.assertEqual(view.open_defects(result["rounds"]), 1)

    def test_nothing_to_review_matches_no_record(self):
        repo = support.Repo()
        try:
            with hermetic():
                result = view.review_state(repo.main)
        finally:
            repo.cleanup()
        self.assertNotIn("error", result)
        self.assertIsNone(result["base"])
        self.assertEqual(view._review(result), ("not reviewed", 0))


class PlaceTest(unittest.TestCase):
    def test_where_a_tree_sits(self):
        with tempfile.TemporaryDirectory() as root:
            root = os.path.realpath(root)
            main = os.path.join(root, "main")
            task = os.path.join(main, ".claude", "worktrees", "x")
            os.makedirs(os.path.join(task, "y"))
            os.makedirs(os.path.join(root, "sibling"))
            os.symlink(main, os.path.join(root, "link"))
            self.assertEqual(view._place(main, main), view.MAIN)
            self.assertEqual(view._place(task, main), view.TASK_TREE)
            self.assertEqual(view._place(os.path.join(root, "link", ".claude", "worktrees", "x"), main),
                             view.TASK_TREE)
            self.assertEqual(view._place(os.path.join(task, "y"), main), view.OTHER)
            self.assertEqual(view._place(os.path.join(root, "sibling"), main), view.OTHER)
            self.assertEqual(view._place(None, main), view.OTHER)


class BuildTest(unittest.TestCase):
    def test_sections_in_order_and_empty_ones_left_out(self):
        result = built([item("A-1", "in_review"), item("A-2", "todo")],
                       markers=[mark("A-1", "/t/a1")], reviews={"/t/a1": state()})
        self.assertEqual([s["key"] for s in result["sections"]], ["ship_next", "upcoming"])
        self.assertEqual(section(result, "ship_next")[0]["command"], "/work:ship A-1")
        self.assertEqual(section(result, "ship_next")[0]["tree"], "/t/a1")
        self.assertEqual(section(result, "upcoming")[0]["command"], "/work:forge A-2")

    def test_ship_next_puts_an_unblocking_item_first_then_the_oldest(self):
        result = built([item("A-1", "in_review", "2026-12-01"),
                        item("A-2", "in_review", "2026-12-03"),
                        item("A-3", "in_review", "2026-12-02"),
                        item("A-4", "todo", blocked_by=["A-2"])])
        self.assertEqual(ids(result, "ship_next"), ["A-2", "A-1", "A-3"])
        self.assertTrue(section(result, "ship_next")[0]["unblocks"])

    def test_how_the_last_review_ended(self):
        reviews = {
            "/t/1": state(converged=[("x", "aa"), ("snap1", "aa")], snapshot="snap1"),
            "/t/2": state(converged=[("old", "aa")], snapshot="new"),
            "/t/3": state(),
            "/t/4": {"error": "review-state: no work tree"},
            # Converged on these files, but over another base: ship would review
            # again, so it is not converged.
            "/t/6": state(converged=[("snap", "elsewhere")], snapshot="snap"),
            "/t/7": state(records=rounds(2, 0, 2)),
        }
        result = built([item(f"A-{n}", "in_review") for n in range(1, 9)],
                       markers=[mark(f"A-{n}", f"/t/{n}") for n in (1, 2, 3, 4, 6, 7)]
                       + [mark("A-8", None)], reviews=reviews)
        got = {e["id"]: e["review"] for e in section(result, "ship_next")}
        self.assertEqual(got, {"A-1": "converged", "A-2": "changed since the review",
                               "A-3": "not reviewed",
                               "A-4": "review state unreadable: review-state: no work tree",
                               "A-5": "no tree on this machine", "A-6": "not reviewed",
                               "A-7": "reviewed, not converged",
                               "A-8": "its tree cannot be located (task-marker list shows it as ?)"})
        ship = {e["id"]: e for e in section(result, "ship_next")}
        self.assertNotIn("command", ship["A-8"])
        self.assertNotIn("tree", ship["A-8"])

    def test_commands_follow_where_the_tree_is(self):
        result = built([item("A-1", "in_review"), item("A-2", "in_review"), item("A-3", "in_review"),
                        item("A-4", "in_review")],
                       markers=[mark("A-1", "/repo/.claude/worktrees/A-1"),
                                mark("A-2", "/repo", place=view.MAIN),
                                mark("A-3", "/elsewhere", place=view.OTHER)],
                       reviews={t: state() for t in ("/repo/.claude/worktrees/A-1", "/repo", "/elsewhere")})
        ship = {e["id"]: e for e in section(result, "ship_next")}
        self.assertEqual(ship["A-1"]["command"], "/work:ship A-1")
        self.assertNotIn("run_in", ship["A-1"])
        self.assertEqual((ship["A-2"]["command"], ship["A-2"]["run_in"]), ("/work:ship", "/repo"))
        self.assertEqual((ship["A-3"]["command"], ship["A-3"]["run_in"]), ("/work:ship", "/elsewhere"))
        self.assertNotIn("command", ship["A-4"])
        text = view.render(result, "/repo")
        self.assertIn("→ `/work:ship` in the main checkout", text)
        self.assertIn("→ `/work:ship` in `/elsewhere`", text)

    def test_open_defects_wait_on_you_with_polish(self):
        reviews = {
            "/t/1": state(records=rounds(5, 1, 2)),
            "/t/2": state(records=rounds(3, 1, 2)),
            "/t/3": state(records=rounds(1)),
            "/repo": state(records=rounds(1)),
            # A clean delta check does not close what its full review left.
            "/t/5": state(records=rounds(2, 0, 1) + rounds(0, kind="delta")),
        }
        result = built([item("A-1", "in_review"), item("A-2", "in_review"), item("A-3", "in_progress"),
                        item("A-4", "in_review"), item("A-5", "in_review")],
                       markers=[mark("A-1", "/t/1"), mark("A-2", "/t/2"), mark("A-3", "/t/3"),
                                mark("A-4", "/repo", place=view.MAIN), mark("A-5", "/t/5")],
                       reviews=reviews)
        waiting = {e["id"]: e for e in section(result, "waiting")}
        self.assertEqual(waiting["A-1"]["review"], "2 open defects")
        self.assertEqual(waiting["A-1"]["command"], "/work:polish A-1")
        self.assertEqual(waiting["A-3"]["review"], "1 open defect")
        self.assertEqual((waiting["A-5"]["review"], waiting["A-5"]["command"]),
                         ("1 open defect", "/work:polish A-5"))
        self.assertEqual((waiting["A-4"]["command"], waiting["A-4"]["run_in"]), ("/work:polish", "/repo"))
        self.assertEqual(ids(result, "ship_next"), ["A-2"])
        self.assertIsNone(section(result, "in_progress"))

    def test_placeholders_wait_on_you_with_what_they_wait_on(self):
        result = built([
            item("A-1", "backlog", title="Not ready — placeholder: icons",
                 description="**Not ready — placeholder**\n\n## Context\nWaits on the designer's icons."),
            item("A-2", "backlog", title="Not ready — placeholder: copy from marketing"),
            item("A-3", "todo", title="Export",
                 description="Not ready — placeholder: waits on the legal review"),
            item("A-4", "backlog", title="Not ready — placeholder"),
            item("A-5", "backlog", title="Not ready — placeholder", description="## Context\nWhy."),
            item("A-6", "backlog", title="Icons",
                 description="**Not ready — placeholder.** Waiting on the icons."),
            item("A-7", "backlog", title="Copy", description="Not ready — placeholder, waiting on copy"),
            item("A-8", "backlog", title="Logo",
                 description="**Not ready — placeholder.**\n\nWaiting on the logo."),
            item("A-9", "backlog", title="Env",
                 description="Not ready — placeholder\n.env values from ops"),
            item("A-10", "backlog", title="Env", description="Not ready — placeholder: .env values from ops"),
            item("A-11", "backlog", title="Flag", description="Not ready — placeholder — -v output from ops"),
            item("A-12", "backlog", title="Dash", description="Not ready — placeholder —waits on the dash"),
            item("A-13", "backlog", title="Colon", description="Not ready — placeholder:waiting on the colon"),
            item("A-14", "backlog", title="Not ready — placeholder: icons",
                 description="**Not ready — placeholder**\n\n## Context"),
        ])
        notes = {e["id"]: e["note"] for e in section(result, "waiting")}
        self.assertEqual(notes, {"A-1": "Waits on the designer's icons.",
                                 "A-2": "copy from marketing",
                                 "A-3": "waits on the legal review",
                                 "A-4": "placeholder", "A-5": "placeholder",
                                 "A-6": "Waiting on the icons.", "A-7": "waiting on copy",
                                 "A-8": "Waiting on the logo.", "A-9": ".env values from ops",
                                 "A-10": ".env values from ops", "A-11": "-v output from ops",
                                 "A-12": "waits on the dash", "A-13": "waiting on the colon",
                                 "A-14": "icons"})
        self.assertFalse(any("command" in e for e in section(result, "waiting")))

    def test_upcoming_ready_before_blocked_and_blocked_names_its_blockers(self):
        outside = {"B-9": Item(id="B-9", title="Other project's", state="todo", url="https://example.test/B-9")}
        result = built([item("A-1", "todo", "2026-12-01", blocked_by=["A-3", "B-9", "Z-1"]),
                        item("A-2", "todo", "2026-12-02"),
                        item("A-3", "in_progress")], outside=outside)
        upcoming = section(result, "upcoming")
        self.assertEqual([e["id"] for e in upcoming], ["A-2", "A-1"])
        self.assertNotIn("command", upcoming[1])
        self.assertEqual(upcoming[1]["blocked_by"], [
            {"id": "A-3", "title": "Item A-3", "url": "https://example.test/A-3"},
            {"id": "B-9", "title": "Other project's", "url": "https://example.test/B-9"},
            {"id": "Z-1"}])
        self.assertIn("blocked by `A-3` [Item A-3](https://example.test/A-3), "
                      "`B-9` [Other project's](https://example.test/B-9), `Z-1`", view.render(result))

    def test_backlog_items_get_their_own_section_without_a_command(self):
        result = built([item("A-1", "backlog"), item("A-2", "todo")])
        self.assertEqual([s["key"] for s in result["sections"]], ["upcoming", "backlog"])
        self.assertEqual(section(result, "backlog")[0]["id"], "A-1")
        self.assertNotIn("command", section(result, "backlog")[0])
        self.assertEqual(result["total"], 2)

    def test_in_progress_with_or_without_a_tree_and_a_todo_item_a_tree_holds(self):
        result = built([item("A-1", "in_progress"), item("A-2", "todo")], markers=[mark("A-2", "/t/A-2")])
        progress = section(result, "in_progress")
        self.assertEqual([(e["id"], e["command"]) for e in progress],
                         [("A-1", "/work:forge A-1"), ("A-2", "/work:forge A-2")])

    def test_forge_follows_where_the_tree_is(self):
        long_id = "L-" + "x" * 70
        result = built([item("A-1", "in_progress"), item("A-2", "todo"), item("A-3", "in_progress"),
                        item("A-4", "in_progress"), item("A-5", "todo"), item("A-6", "in_progress"),
                        item("A/7", "todo"), item("A-8", "todo"), item(long_id, "todo")],
                       markers=[mark("A-1", "/elsewhere/1", place=view.OTHER),
                                mark("A-2", "/elsewhere/2", place=view.OTHER),
                                mark("A-3", "/repo", place=view.MAIN), mark("A-4", None), mark("A-5", None),
                                mark("A-6", "/repo/.claude/worktrees/other-name"),
                                mark("A/7", "/repo/.claude/worktrees/A-7"),
                                mark("A-8", "/repo/.claude/worktrees/a-8"),
                                mark(long_id, "/repo/.claude/worktrees/" + long_id[:64])],
                       reviews={t: state() for t in ("/elsewhere/1", "/repo")})
        progress = {e["id"]: e for e in section(result, "in_progress")}
        self.assertEqual((progress["A-1"]["command"], progress["A-1"]["run_in"]), ("/work:forge", "/elsewhere/1"))
        self.assertEqual((progress["A-2"]["command"], progress["A-2"]["run_in"]), ("/work:forge", "/elsewhere/2"))
        self.assertEqual(progress["A-3"]["command"], "/work:forge A-3")
        self.assertNotIn("run_in", progress["A-3"])
        # An unlocated tree's claim stops /work:forge, so none is offered.
        self.assertNotIn("command", progress["A-4"])
        self.assertEqual(progress["A-5"]["note"], view.UNLOCATED_NOTE)
        self.assertNotIn("command", progress["A-5"])
        # A task tree not named for the item is resumed from inside it.
        self.assertEqual((progress["A-6"]["command"], progress["A-6"]["run_in"]),
                         ("/work:forge", "/repo/.claude/worktrees/other-name"))
        self.assertEqual(progress["A/7"]["command"], "/work:forge A/7")
        self.assertEqual(progress[long_id]["command"], f"/work:forge {long_id}")
        self.assertNotIn("run_in", progress[long_id])
        # The derived name is exact: a tree of another case is not the item's.
        self.assertEqual(progress["A-8"]["run_in"], "/repo/.claude/worktrees/a-8")

    def test_a_held_task_tree_gets_no_by_id_command(self):
        result = built([item("A-1", "in_review"), item("A-2", "in_review"), item("A-3", "in_progress"),
                        item("A-4", "in_review")],
                       markers=[mark("A-1", "/repo/.claude/worktrees/A-1", HELD=True),
                                mark("A-2", "/repo/.claude/worktrees/A-2"),
                                mark("A-3", "/repo/.claude/worktrees/A-3", HELD=True),
                                mark("A-4", "/elsewhere", place=view.OTHER, HELD=True)],
                       reviews={t: state() for t in ("/repo/.claude/worktrees/A-1", "/repo/.claude/worktrees/A-2",
                                                     "/repo/.claude/worktrees/A-3", "/elsewhere")})
        ship = {e["id"]: e for e in section(result, "ship_next")}
        self.assertEqual(ship["A-1"]["note"], view.HELD_NOTE)
        self.assertNotIn("command", ship["A-1"])
        self.assertEqual(ship["A-2"]["command"], "/work:ship A-2")
        # Run inside its tree, the bare command is the holder's to run.
        self.assertEqual((ship["A-4"]["command"], ship["A-4"]["run_in"]), ("/work:ship", "/elsewhere"))
        progress = section(result, "in_progress")[0]
        self.assertEqual((progress["id"], progress["note"]), ("A-3", view.HELD_NOTE))
        self.assertNotIn("command", progress)

    def test_a_command_that_cannot_show_as_it_runs_becomes_a_note(self):
        result = built([item("A-`1", "in_review"), item("A-2", "in_review"), item("A-  3", "todo")],
                       markers=[mark("A-`1", "/repo/.claude/worktrees/A-1"),
                                mark("A-2", "/my  trees/A-2", place=view.OTHER)],
                       reviews={"/repo/.claude/worktrees/A-1": state(), "/my  trees/A-2": state()})
        for e in section(result, "ship_next") + section(result, "upcoming"):
            self.assertNotIn("command", e, e["id"])
            self.assertEqual(e["note"], view.INEXACT_NOTE, e["id"])
        odd = Project(id="p`1", name="P", status="now")
        closing = built([], project=odd)["closing"]
        self.assertEqual(closing, {"note": view.INEXACT_NOTE})
        self.assertIn("No open item left: `/work:forge <project id>`", view.render(built([], project=odd)))
        stale = section(built([], done=[item("A-5", "done")], markers=[mark("A-5", "/a`b")]), "stale")[0]
        self.assertNotIn("command", stale)
        self.assertIn("run task-marker clear in its tree by hand", stale["note"])

    def test_ids_match_whatever_their_case(self):
        result = built([item("ABC-1", "in_review"), item("ABC-2", "todo", blocked_by=["abc-1"]),
                        item("ABC-3", "in_review", "2026-11-01")],
                       markers=[mark("abc-1", "/t/1")], reviews={"/t/1": state()})
        ship = section(result, "ship_next")
        self.assertEqual([e["id"] for e in ship], ["ABC-1", "ABC-3"])
        self.assertEqual((ship[0]["tree"], ship[0]["command"]), ("/t/1", "/work:ship ABC-1"))
        self.assertEqual(section(result, "upcoming")[0]["blocked_by"][0]["title"], "Item ABC-1")

    def test_a_now_project_with_nothing_open_points_at_its_closing_run(self):
        result = built([], done=[item("A-1", "done")])
        self.assertEqual(result["closing"], {"command": "/work:forge p"})
        self.assertIn("No open item left: `/work:forge p` in the main checkout", view.render(result))
        self.assertNotIn("closing", built([item("A-1", "todo")]))
        later = Project(id="p", name="P", status="later")
        self.assertNotIn("closing", built([], project=later))

    def test_header_counts_done_and_shows_no_dates(self):
        result = built([item("A-1", "todo")], done=[item("A-2", "done"), item("A-3", "canceled")])
        self.assertEqual((result["done"], result["total"]), (1, 2))
        self.assertNotIn("target_passed", result)
        self.assertNotIn("target", result["project"])
        text = view.render(result)
        self.assertIn("1 of 2 done\n", text + "\n")
        self.assertNotIn("target", text)
        self.assertNotIn("2026-12-27", text)

    def test_header_shows_the_done_when(self):
        project = Project(id="p", name="P", status="now", target="2026-12-27",
                          done_when="an editor can\nexport `CSV`")
        result = built([], project=project)
        self.assertEqual(result["project"]["done_when"], "an editor can\nexport `CSV`")
        head = view.render(result).splitlines()[0]
        self.assertEqual(head, "**P** — 0 of 0 done · done when: an editor can export \\`CSV\\`")
        self.assertNotIn("done_when", built([], project=Project(id="p", name="P", status="now",
                                                                   done_when="  "))["project"])

    def test_a_project_not_now_shows_its_status(self):
        project = Project(id="p", name="P", status="next", path="work/projects/p.md")
        text = view.render(built([], project=project))
        self.assertTrue(text.startswith("**[P](work/projects/p.md)** — 0 of 0 done · next"))
        self.assertEqual(built([], project=project)["project"]["path"], "work/projects/p.md")

    def test_a_gone_tree_or_a_closed_items_marker_is_stale_never_work(self):
        result = built([item("A-1", "in_review"), item("A-4", "todo")],
                       done=[item("A-2", "done"), item("A-3", "canceled")],
                       markers=[mark("A-1", "/gone", gone=True), mark("A-2", "/t/2"),
                                mark("A-3", None), mark("A-4", "/locked", gone=True, LOCKED=True),
                                mark("X-9", "/t/elsewhere")])
        stale = {e["id"]: e for e in section(result, "stale")}
        self.assertEqual(set(stale), {"A-1", "A-2", "A-3", "A-4"})
        self.assertEqual((stale["A-1"]["command"], stale["A-1"]["title"]), ("git worktree prune", "Item A-1"))
        self.assertEqual(stale["A-4"]["command"], "git worktree unlock /locked && git worktree prune")
        self.assertEqual((stale["A-2"]["command"], stale["A-2"]["run_in"]), ("task-marker clear", "/t/2"))
        self.assertNotIn("command", stale["A-3"])
        self.assertIn("remove /git/A-3/task.txt by hand", stale["A-3"]["note"])
        self.assertIn("→ `task-marker clear` in `/t/2`", view.render(result))
        ship = section(result, "ship_next")[0]
        self.assertNotIn("tree", ship)
        self.assertEqual(ship["review"], "no tree on this machine")
        self.assertEqual(ids(result, "upcoming"), ["A-4"])

    def test_ad_hoc_markers_are_ignored(self):
        result = built([item("A-1", "todo")], markers=[dict(mark("A-1", "/t/1"), SOURCE="adhoc")])
        self.assertEqual(ids(result, "upcoming"), ["A-1"])

    def test_render_cleans_tracker_text_and_links_titles(self):
        evil = item("A-1", "todo", title="Evil \x1b[31m]red‮ [x](javascript:y)")
        text = view.render(built([evil]))
        self.assertNotIn("\x1b", text)
        self.assertNotIn("\u202e", text)
        self.assertIn(r"[Evil \[31m\]red \[x\](javascript:y)](https://example.test/A-1)", text)
        self.assertIn("→ `/work:forge A-1`", text)
        self.assertTrue(text.startswith("**[Project view](https://example.test/p)** — 0 of 1 done"))

    def test_render_escapes_a_note_whatever_it_starts_with(self):
        for start in ("tree ", "blocked by "):
            evil = item("A-1", "backlog", title="Not ready — placeholder",
                        description=f"Not ready — placeholder: {start}\x1b[2J[click](https://evil.test) \u202eexe")
            text = view.render(built([evil]))
            self.assertNotIn("\x1b", text)
            self.assertNotIn("\u202e", text)
            self.assertNotIn("[click](", text)
            self.assertIn(r"\[click\](https://evil.test)", text)

    def test_render_keeps_links_code_spans_and_commands_whole(self):
        odd = Item(id="A-`1", title="Odd", state="todo", project="p", url="https://x.test/a b")
        bad = Item(id="A-2", title="Bad", state="todo", project="p", url="javascript:alert(1)")
        text = view.render(built([odd, bad]))
        self.assertNotIn("](https://x.test", text)
        self.assertNotIn("](javascript", text)
        self.assertIn("- `A-'1` Odd", text)
        self.assertIn("- `A-2` Bad", text)
        spaced = built([], done=[item("A-3", "done")],
                       markers=[mark("A-3", "/my trees/x", gone=True, LOCKED=True)])
        self.assertEqual(section(spaced, "stale")[0]["command"],
                         "git worktree unlock '/my trees/x' && git worktree prune")
        # A path the Markdown cannot show exactly gets no command to copy.
        for path in ("/r/a`;id;`", "/r/two  spaces"):
            entry = section(built([], done=[item("A-3", "done")],
                                  markers=[mark("A-3", path, gone=True, LOCKED=True)]), "stale")[0]
            self.assertNotIn("command", entry)
            self.assertIn("unlock it by hand", entry["note"])

    def test_render_shows_trees_relative_to_the_main_checkout_or_absolute(self):
        result = built([item("A-1", "in_progress"), item("A-2", "in_progress")],
                       markers=[mark("A-1", "/repo/.claude/worktrees/A-1"),
                                mark("A-2", "/elsewhere/t", place=view.OTHER)])
        text = view.render(result, "/repo")
        self.assertIn("tree `.claude/worktrees/A-1`", text)
        self.assertIn("tree `/elsewhere/t`", text)


class FailingBackend:
    """Resolves the project, then fails to list its items or read one."""

    def get_project(self, ref):
        return PROJECT

    def list_items(self, **kw):
        raise errors.BackendError("the tracker answered 502")

    def get_item(self, item_id):
        raise errors.BackendError("the tracker answered 502")


class CrossRepoBackend:
    """One item blocked by an id this backend cannot look up, as GitHub's
    owner/repo#n for an issue in another repository."""

    def get_project(self, ref):
        return PROJECT

    def list_items(self, states=None, project=None):
        if "done" in states:
            return []
        return [item("A-1", "todo", blocked_by=["other/repo#7"])]

    raises = errors.Usage

    def get_item(self, item_id):
        raise self.raises(f"{item_id!r} cannot be read here")


class InferBackend:
    """Items by id for _resolve: one live in P, one closed in Q, and any
    other id malformed for this source."""

    projects = {"p": PROJECT, "q": Project(id="q", name="Q", status="now")}
    items = {"A-1": item("A-1", "in_review"), "Q-1": Item(id="Q-1", title="Done", state="done", project="q")}

    def get_item(self, item_id):
        if item_id not in self.items:
            raise errors.Usage(f"{item_id!r} is not an item id here")
        return self.items[item_id]

    def get_project(self, ref):
        return self.projects[ref]

    def list_projects(self, statuses=None):
        return list(self.projects.values())


class ResolveTest(unittest.TestCase):
    def test_malformed_and_closed_markers_count_for_no_project(self):
        repo = support.Repo()
        try:
            markers = [mark("A-1", "/t/1"), mark("Q-1", "/t/2"), mark("other/repo#3", "/t/3")]
            with hermetic():
                project = view._resolve(InferBackend(), repo.main, None, markers)
        finally:
            repo.cleanup()
        self.assertEqual(project.id, "p")


class GatherTest(unittest.TestCase):
    def test_a_blocker_the_backend_cannot_look_up_is_shown_bare(self):
        repo = support.Repo()
        try:
            with hermetic():
                result = view.gather(repo.main, CrossRepoBackend(), "p")
        finally:
            repo.cleanup()
        self.assertEqual(section(result, "upcoming")[0]["blocked_by"], [{"id": "other/repo#7"}])

    def test_a_blocker_no_longer_on_the_board_is_shown_bare(self):
        backend = CrossRepoBackend()
        backend.raises = errors.NotFound
        repo = support.Repo()
        try:
            with hermetic():
                result = view.gather(repo.main, backend, "p")
        finally:
            repo.cleanup()
        self.assertEqual(section(result, "upcoming")[0]["blocked_by"], [{"id": "other/repo#7"}])

    def test_a_board_read_that_fails_for_an_item_raises(self):
        repo = support.Repo()
        try:
            with self.assertRaises(errors.BackendError), hermetic():
                view.gather(repo.main, FailingBackend(), item_id="a")
        finally:
            repo.cleanup()

    def test_a_board_read_that_fails_raises_rather_than_showing_an_empty_project(self):
        repo = support.Repo()
        try:
            with self.assertRaises(errors.BackendError), hermetic():
                view.gather(repo.main, FailingBackend(), "p")
        finally:
            repo.cleanup()


def run(tree, *args):
    out = subprocess.run([sys.executable, PROJECT_VIEW, *args], cwd=tree, capture_output=True,
                         text=True, env=support.env())
    return out.returncode, out.stdout, out.stderr


class ProjectViewTest(unittest.TestCase):
    """End to end through the files backend, its board outside both trees so
    the main checkout and the linked worktree read the same one."""

    def setUp(self):
        self.repo = support.Repo(worktree=True)
        board = os.path.join(self.repo.root, "board")
        self.repo.configure("files", dir=os.path.join(board, "items"),
                            projects_dir=os.path.join(board, "projects"))
        for name in ("Views", "Other"):
            self.assertEqual(cli(self.repo.main, "project", "create", "--name", name, "--status", "now")[0], 0)
        self.a = self.create("Show the view", "views", "in_review")
        self.b = self.create("Wire it in", "views", "todo", "--blocked-by", self.a)
        self.c = self.create("Elsewhere", "other", "todo")

    def tearDown(self):
        self.repo.cleanup()

    def create(self, title, project, state, *args):
        flags = ["--project", project] if project else []
        code, out = cli(self.repo.main, "create", "--title", title, *flags, "--state", state, *args)
        self.assertEqual(code, 0, out)
        return out["id"]

    def test_from_a_linked_worktree_the_bound_items_project(self):
        self.repo.mark(self.repo.worktree, self.a, source="files")
        code, out, err = run(self.repo.worktree, "--format", "json")
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual(result["project"]["name"], "Views")
        ship = section(result, "ship_next")[0]
        self.assertEqual((ship["id"], ship["tree"], ship["review"], ship["command"]),
                         (self.a, self.repo.worktree, "not reviewed", f"/work:ship {self.a}"))
        self.assertEqual(section(result, "upcoming")[0]["blocked_by"][0]["id"], self.a)

    def test_review_records_decide_how_the_review_ended(self):
        self.repo.mark(self.repo.worktree, self.a, source="files")
        wt = self.repo.worktree

        def sh(*args, **kw):
            return subprocess.run(args, cwd=wt, capture_output=True, text=True, check=True,
                                  env=support.env(**kw.pop("env", {})), **kw).stdout.strip()

        tree = sh(REVIEW_DIFF, "--tree")
        base = sh("git", "rev-parse", "HEAD^{tree}")
        sh(REVIEW_STATE, "append",
           input=f"- converged: tree={tree} from={base} coverage=full — clean. (2026-12-20)\n")
        self.assertEqual(section(json.loads(run(wt, "--format", "json")[1]), "ship_next")[0]["review"],
                         "converged")
        self.repo.write(wt, "new.txt", "changed\n")
        self.assertEqual(section(json.loads(run(wt, "--format", "json")[1]), "ship_next")[0]["review"],
                         "changed since the review")
        sh(REVIEW_STATE, "record", input=rounds(2, 0, 1, base=base, tree="b1"),
           env={"REVIEW_ROUNDS_LOG": os.path.join(self.repo.root, "rounds.log")})
        waiting = section(json.loads(run(wt, "--format", "json")[1]), "waiting")[0]
        self.assertEqual((waiting["review"], waiting["command"]), ("1 open defect", f"/work:polish {self.a}"))

    def test_from_the_main_checkout_the_project_its_trees_hold(self):
        self.repo.mark(self.repo.worktree, self.a, source="files")
        # A marker for an item no longer on the board, and a gone tree's holding
        # another project's item, do not make it ambiguous.
        self.repo.mark(self.repo.main, "W-99", source="files")
        gone = os.path.join(self.repo.main, ".claude", "worktrees", "gone")
        support.git(self.repo.main, "worktree", "add", "-q", "-b", "gone", gone)
        self.repo.mark(gone, self.c, source="files")
        os.rename(gone, gone + "-moved")
        code, out, err = run(self.repo.main)
        self.assertEqual(code, 0, err)
        self.assertIn("**[Views](../board/projects/views.md)** — 0 of 2 done", out)
        self.assertIn("### Ship next", out)
        self.assertIn("tree `.claude/worktrees/wt`", out)

    def test_a_tree_locked_on_purpose_is_held(self):
        self.repo.mark(self.repo.worktree, self.a, source="files")
        support.git(self.repo.main, "worktree", "lock", "--reason", "kept for a demo", self.repo.worktree)
        code, out, err = run(self.repo.main, "views", "--format", "json")
        self.assertEqual(code, 0, err)
        ship = section(json.loads(out), "ship_next")[0]
        self.assertEqual((ship["id"], ship["note"]), (self.a, view.HELD_NOTE))
        self.assertNotIn("command", ship)

    def test_a_locked_tree_whose_directory_is_gone_is_unlocked_before_pruning(self):
        locked = os.path.join(self.repo.main, ".claude", "worktrees", "locked")
        support.git(self.repo.main, "worktree", "add", "-q", "-b", "locked", locked)
        self.repo.mark(locked, self.b, source="files")
        support.git(self.repo.main, "worktree", "lock", locked)
        os.rename(locked, locked + "-moved")
        code, out, err = run(self.repo.main, "views", "--format", "json")
        self.assertEqual(code, 0, err)
        stale = section(json.loads(out), "stale")[0]
        self.assertEqual((stale["id"], stale["command"]),
                         (self.b, f"git worktree unlock {locked} && git worktree prune"))

    def test_from_the_main_checkout_several_projects_ask(self):
        self.repo.mark(self.repo.worktree, self.a, source="files")
        self.repo.mark(self.repo.main, self.c, source="files")
        code, out, _ = run(self.repo.main)
        self.assertEqual(code, 2)
        self.assertEqual(sorted(c["name"] for c in json.loads(out)["choices"]), ["Other", "Views"])

    def test_with_no_tree_holding_an_item_several_now_projects_ask(self):
        code, out, _ = run(self.repo.main)
        self.assertEqual(code, 2)
        self.assertEqual(sorted(c["id"] for c in json.loads(out)["choices"]), ["other", "views"])

    def test_with_no_tree_holding_an_item_the_one_now_project_is_shown(self):
        self.assertEqual(cli(self.repo.main, "project", "move", "other", "later")[0], 0)
        code, out, err = run(self.repo.main)
        self.assertEqual(code, 0, err)
        self.assertIn("**[Views]", out)

    def test_with_no_now_project_it_asks_for_a_name_without_choices(self):
        for project in ("views", "other"):
            self.assertEqual(cli(self.repo.main, "project", "move", project, "later")[0], 0)
        code, out, _ = run(self.repo.main)
        self.assertEqual(code, 2)
        body = json.loads(out)
        self.assertNotIn("choices", body)
        self.assertIn("no project is now", body["message"])

    def test_a_linked_worktree_with_no_project_falls_back_on_the_repository(self):
        loose = self.create("No project", None, "backlog")
        for source, ident in (("adhoc", "fix-typo"), ("files", loose)):
            self.repo.mark(self.repo.worktree, ident, source=source)
            code, out, _ = run(self.repo.worktree)
            self.assertEqual(code, 2, source)
            self.assertEqual(sorted(c["id"] for c in json.loads(out)["choices"]), ["other", "views"])

    def test_a_named_project(self):
        code, out, err = run(self.repo.main, "other")
        self.assertEqual(code, 0, err)
        self.assertIn("### Upcoming", out)
        self.assertIn(f"`/work:forge {self.c}`", out)

    def test_an_unknown_project_is_not_found(self):
        code, out, _ = run(self.repo.main, "no-such-project")
        self.assertEqual(code, errors.NOT_FOUND)
        self.assertEqual(json.loads(out)["error"], "not_found")

    def test_an_item_shows_its_projects_view_from_either_tree(self):
        # The worktree is bound to an item of Views: --item still wins.
        self.repo.mark(self.repo.worktree, self.a, source="files")
        for tree in (self.repo.main, self.repo.worktree):
            code, out, err = run(tree, "--item", self.c, "--format", "json")
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["project"]["name"], "Other")
        code, out, err = run(self.repo.main, "--item", self.b)
        self.assertEqual(code, 0, err)
        self.assertIn("Views", out.splitlines()[0])
        self.assertIn("### Ship next", out)

    def test_an_item_in_no_project_shows_nothing(self):
        loose = self.create("Loose", None, "backlog")
        code, out, err = run(self.repo.main, "--item", loose)
        self.assertEqual((code, out), (0, ""), err)
        code, out, err = run(self.repo.main, "--item", loose, "--format", "json")
        self.assertEqual((code, json.loads(out)), (0, {"project": None}), err)

    def test_a_done_item_still_shows_its_project_counted_done(self):
        self.assertEqual(cli(self.repo.main, "move", self.a, "done")[0], 0)
        code, out, err = run(self.repo.main, "--item", self.a, "--format", "json")
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual((result["project"]["name"], result["done"], result["total"]), ("Views", 1, 2))
        self.assertEqual(ids(result, "upcoming"), [self.b])

    def test_an_unknown_item_is_not_found(self):
        code, out, _ = run(self.repo.main, "--item", "no-such-item")
        self.assertEqual(code, errors.NOT_FOUND)
        self.assertEqual(json.loads(out)["error"], "not_found")

    def test_an_item_and_a_project_together_are_a_usage_error(self):
        code, out, _ = run(self.repo.main, "views", "--item", self.a)
        self.assertEqual(code, errors.USAGE)
        self.assertIn("--item", json.loads(out)["message"])

    def test_an_empty_item_is_a_usage_error_never_an_inferred_project(self):
        for args in (("--item", ""), ("--item", " "), ("views", "--item", "")):
            code, out, _ = run(self.repo.main, *args)
            self.assertEqual(code, errors.USAGE, args)
            self.assertNotIn("sections", json.loads(out))

    def test_no_binding_points_at_migrate(self):
        os.remove(os.path.join(self.repo.main, ".claude", "work-item-source.json"))
        code, out, _ = run(self.repo.main, "views")
        self.assertEqual(code, errors.USAGE)
        self.assertIn("/work:migrate", json.loads(out)["message"])


if __name__ == "__main__":
    unittest.main()
