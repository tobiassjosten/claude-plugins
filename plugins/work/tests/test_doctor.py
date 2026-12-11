import os
import re
import shutil
import unittest
from types import SimpleNamespace
from unittest import mock
from datetime import date, timedelta

import support
from test_gates import hermetic
from test_linear_backend import LinearCase
from workitem import cli, doctor, errors, marker
from workitem.model import Item, Project

TODAY = date(2026, 12, 5)
READY = "## Context\nwhy\n\n## Acceptance Criteria\n- [ ] a\n\n## Definition of Done\n- [ ] b\n"


def now(pid="p", **kw):
    kw.setdefault("start", "2026-12-01")
    kw.setdefault("target", "2026-12-08")
    kw.setdefault("done_when", "it ships")
    return Project(id=pid, name=pid.upper(), status="now", **kw)


def item(iid, state="todo", project="p", **kw):
    kw.setdefault("description", READY)
    return Item(id=iid, title=iid.lower(), state=state, project=project, **kw)


def check(projects, items, markers=(), mine=frozenset(), has_assignees=True, hierarchy=True,
          **kw):
    return doctor.run(projects, items, list(markers), TODAY, timebox_days=7,
                      has_assignees=has_assignees, mine=mine, hierarchy=hierarchy, **kw)


def found(result, name=None):
    return [(f["check"], f["subject"]["id"]) for f in result["findings"]
            if name is None or f["check"] == name]


class SetupTest(unittest.TestCase):
    def test_what_the_tracker_lacks(self):
        setup = [{"kind": "label", "name": "todo", "for": "todo", "creatable": True, "how": "x"},
                 {"kind": "status_option", "name": "Canceled", "for": "canceled",
                  "creatable": False, "how": "add it on the board"}]
        result = check([now()], [item("A-1")], setup=setup)
        self.assertEqual(found(result), [("tracker-setup", "label"), ("tracker-setup", "status_option")])
        label, option = result["findings"]
        self.assertEqual(label["fix"], {"command": ["work-item", "prepare"]})
        self.assertEqual(option["fix"], {"decide": "add it on the board"})
        self.assertIn("no status option 'Canceled' for the canceled state", option["message"])


class StateConflictTest(unittest.TestCase):
    def test_an_item_recording_two_states(self):
        result = check([now()], [item("A-1", "in_review", assignee="me",
                                      conflicting_states=["todo", "in_review"]), item("A-2")],
                       hierarchy=False)
        self.assertEqual(found(result, "state-conflict"), [("state-conflict", "A-1")])
        finding = result["findings"][0]
        self.assertEqual(finding["message"], "records todo, in_review at once, reading as in_review")
        self.assertEqual(finding["fix"], {"decide": "which state it is in: `work-item move A-1 "
                                                    "<state>` leaves only that state's record"})
        self.assertEqual(finding["rule"], "method.md § The lifecycle")
        self.assertIn("state-conflict", result["checked"])


class HierarchyTest(unittest.TestCase):
    def test_a_parent_becomes_a_project(self):
        result = check([now()], [item("A-1", "backlog", project=None, children=["A-2", "A-9"]),
                                 item("A-2", parent="A-1")])
        self.assertEqual(found(result), [("parent-item", "A-1")])
        fix = result["findings"][0]["fix"]["decide"]
        # Only the open child is moved; the closed one (A-9) is not listed to move.
        self.assertIn("for each open item under it (A-2)", fix)
        self.assertIn("`work-item edit <item> --project <project> --no-parent`", fix)
        self.assertIn("`work-item move A-1 canceled`", fix)

    def test_children_move_so_the_board_keeps_the_method(self):
        result = check([now()], [item("A-1", "backlog", project=None, children=["A-2"]),
                                 item("A-2", "todo", parent="A-1"),
                                 item("A-3", "in_progress", assignee="me", parent="A-1")])
        fix = result["findings"][0]["fix"]["decide"]
        self.assertIn("for each open item under it (A-2)", fix)
        self.assertIn("`work-item move <item> backlog` for a todo one", fix)
        self.assertIn("A-3 is claimed", fix)
        self.assertIn("promote the new project to now first", fix)

    def test_a_parent_with_nothing_open_under_it_is_cancelled(self):
        result = check([now()], [item("A-1", "backlog", project=None, children=["A-9"])])
        fix = result["findings"][0]["fix"]["decide"]
        self.assertNotIn("for each open item", fix)
        self.assertIn("`work-item move A-1 canceled`", fix)

    def test_parents_are_skipped_for_one_project(self):
        result = check([now()], [item("A-1", children=["A-2"])], only_project=now())
        self.assertEqual(found(result, "parent-item"), [])
        self.assertIn("parent-item", result["skipped"])

    def test_a_claimed_parent_is_finished_by_whoever_holds_it(self):
        result = check([now()], [item("A-1", "in_progress", assignee="me", children=["A-2"])])
        fix = result["findings"][0]["fix"]["decide"]
        self.assertIn("in_progress itself", fix)
        self.assertNotIn("canceled", fix)

    def test_labels_are_removed_when_they_are_off(self):
        result = check([now()], [item("A-1", labels=["export", "ui"])])
        self.assertEqual(found(result), [("labels-off", "A-1")])
        self.assertEqual(result["findings"][0]["fix"]["command"],
                         ["work-item", "edit", "A-1", "--remove-label", "export",
                          "--remove-label", "ui"])

    def test_labels_allowed_are_a_persons_call(self):
        result = check([now()], [item("A-1", labels=["export"])], labels_allowed=True)
        self.assertEqual(found(result), [])
        self.assertIn("labels-off", result["skipped"])
        self.assertIn("parent-item", result["checked"])

    def test_a_source_without_a_hierarchy_skips_both(self):
        result = check([now()], [item("A-1", children=["A-2"], labels=["x"])], hierarchy=False)
        self.assertEqual(found(result), [])
        self.assertEqual(set(result["skipped"]), {"parent-item", "labels-off"})


class CleanBoardTest(unittest.TestCase):
    def test_a_board_that_keeps_the_method_has_no_findings(self):
        result = check([now()], [item("A-1"), item("A-2", "in_progress", assignee="me"),
                                 item("A-3", "backlog", project=None, description="")])
        self.assertEqual(result["findings"], [])
        self.assertEqual(result["skipped"], {})
        self.assertEqual(result["checked"], list(doctor.CHECKS))

    def test_every_rule_names_a_section_of_the_method(self):
        with open(os.path.join(support.PLUGIN, "docs", "method.md"), encoding="utf-8") as f:
            sections = set(re.findall(r"^#+\s+(.*?)\s*$", f.read(), re.M))
        for check, rule in doctor.RULES.items():
            self.assertIn(rule.split("method.md § ", 1)[1], sections, check)

    def test_every_finding_carries_a_rule_and_a_fix(self):
        result = check([now(done_when=None)], [item("A-1", project=None)])
        for f in result["findings"]:
            self.assertTrue(f["rule"].startswith("method.md § "), f)
            self.assertTrue(("command" in f["fix"]) != ("decide" in f["fix"]), f)


class ItemChecksTest(unittest.TestCase):
    def test_needs_project(self):
        result = check([now()], [item("A-1", project=None), item("A-2", "in_review", project=None),
                                 item("A-3", "backlog", project=None)])
        self.assertEqual(found(result, "needs-project"), [("needs-project", "A-1"),
                                                         ("needs-project", "A-2")])
        fixes = [f["fix"] for f in result["findings"] if f["check"] == "needs-project"]
        self.assertEqual(fixes[0], {"command": ["work-item", "move", "A-1", "backlog"]})
        self.assertIn("decide", fixes[1])

    def test_todo_outside_active(self):
        later = Project(id="l", name="L", status="later", done_when="x")
        nxt = Project(id="n", name="N", status="next", done_when="x")
        result = check([now(), later, nxt], [item("A-1", project="l"), item("A-2", project="n"),
                                             item("A-3", "backlog", project="l")])
        self.assertEqual(found(result, "todo-outside-active"), [("todo-outside-active", "A-1")])

    def test_items_join_projects_by_name_too(self):
        later = Project(id="l", name="Later one", status="later", done_when="x")
        result = check([now(), later], [item("A-1", project="Later one")])
        self.assertEqual(found(result, "todo-outside-active"), [("todo-outside-active", "A-1")])

    def test_a_worked_placeholder_without_assignees_clears_the_marker(self):
        result = check([now()], [item("A-1", "in_progress", description="Not ready — x\n")],
                       has_assignees=False)
        self.assertIn("(`work-item move A-1 backlog`, then `task-marker clear` in the tree that "
                      "holds it)", result["findings"][0]["fix"]["decide"])

    def test_placeholder_queued(self):
        result = check([now()], [item("A-1", description="Not ready — placeholder: texts\n"),
                                 item("A-2", "backlog", description="Not ready — placeholder\n")])
        self.assertEqual(found(result, "placeholder-queued"), [("placeholder-queued", "A-1")])
        self.assertEqual(found(result, "todo-not-ready"), [], "a placeholder is reported once")
        self.assertEqual(result["findings"][0]["fix"],
                         {"command": ["work-item", "move", "A-1", "backlog"]})

    def test_a_worked_placeholder_is_a_decision(self):
        result = check([now()], [item("A-1", "in_progress", assignee="me",
                                      description="Not ready — placeholder\n")])
        self.assertEqual(found(result), [("placeholder-queued", "A-1")])
        self.assertIn("(`work-item release A-1`, then `work-item move A-1 backlog`, then "
                      "`task-marker clear` in the tree that holds it)",
                      result["findings"][0]["fix"]["decide"])

    def test_in_flight_outside_now(self):
        nxt = Project(id="n", name="N", status="next", done_when="x")
        result = check([now(), nxt], [item("A-1", "in_progress", project="n", assignee="me"),
                                      item("A-2", "in_progress", assignee="me")])
        self.assertEqual(found(result, "in-flight-outside-now"), [("in-flight-outside-now", "A-1")])
        self.assertEqual(result["findings"][0]["fix"]["decide"],
                         "promote the project `N` to now, or undo the claim (`work-item release "
                         "A-1`, then `task-marker clear` in the tree that holds it)")
        later = Project(id="l", name="L", status="later", done_when="x")
        result = check([now(), later], [item("A-1", "in_review", project="l", assignee="me"),
                                        item("A-2")])
        self.assertEqual(found(result, "in-flight-outside-now"), [("in-flight-outside-now", "A-1")])
        # Released to todo, a later project's item would be todo-outside-active.
        self.assertIn("`work-item release A-1`, then `work-item move A-1 backlog`, then "
                      "`task-marker clear`", result["findings"][0]["fix"]["decide"])

    def test_todo_not_ready(self):
        fenced = "~~~\n## Context\n```\n## Acceptance Criteria\n## Definition of Done\n~~~\n"
        result = check([now()], [item("A-1", description="## Context\nx\n"),
                                 item("A-2", description=fenced),
                                 item("A-3", description="# context\n### Acceptance  criteria\n"
                                                         "## Definition of Done ##\n")])
        self.assertEqual(found(result, "todo-not-ready"), [("todo-not-ready", "A-1"),
                                                           ("todo-not-ready", "A-2")])
        self.assertIn("Acceptance Criteria, Definition of Done", result["findings"][0]["message"])

    def test_in_flight_unassigned(self):
        items = [item("A-1", "in_progress"), item("A-2", "in_review", assignee="me")]
        self.assertEqual(found(check([now()], items), "in-flight-unassigned"),
                         [("in-flight-unassigned", "A-1")])
        result = check([now()], items, has_assignees=False)
        self.assertEqual(found(result, "in-flight-unassigned"), [])
        self.assertIn("in-flight-unassigned", result["skipped"])
        self.assertNotIn("in-flight-unassigned", result["checked"])
        fix = [f["fix"] for f in check([now()], items)["findings"]][0]
        self.assertIn("work-item release A-1", fix["decide"])


class ProjectChecksTest(unittest.TestCase):
    def test_no_done_when(self):
        projects = [now(done_when="  "), Project(id="d", name="D", status="done")]
        self.assertEqual(found(check(projects, [item("A-1")]), "no-done-when"),
                         [("no-done-when", "p")])

    def test_now_undated(self):
        result = check([now(start=None), now("q", target="soon"), now("r", start=None, target=None)],
                       [item("A-1"), item("B-1", project="q"), item("C-1", project="r")])
        self.assertEqual(found(result, "now-undated"),
                         [("now-undated", "p"), ("now-undated", "q"), ("now-undated", "r")])
        self.assertEqual([f["message"] for f in result["findings"] if f["check"] == "now-undated"],
                         ["now with no start date",
                          "now with a target date `soon` that is not YYYY-MM-DD",
                          "now with no start date and no target date"])

    def test_now_overrun(self):
        result = check([now(target="2026-12-04"), now("q", start="2026-11-28", target="2026-12-05")],
                       [item("A-1"), item("B-1", project="q")])
        self.assertEqual(found(result, "now-overrun"), [("now-overrun", "p")])

    def test_now_too_long(self):
        result = check([now(start="2026-12-01", target="2026-12-09"),
                        now("q", start="2026-12-01T00:00:00Z", target="2026-12-08")],
                       [item("A-1"), item("B-1", project="q")])
        self.assertEqual(found(result, "now-too-long"), [("now-too-long", "p")])

    def test_now_finished(self):
        result = check([now(), now("q")], [item("A-1")])
        self.assertEqual(found(result, "now-finished"), [("now-finished", "q")])

    def test_closed_with_open_items(self):
        done = Project(id="d", name="D", status="done")
        dropped = Project(id="x", name="X", status="dropped")
        result = check([now(), done, dropped], [item("A-1"), item("D-1", "backlog", project="d"),
                                                 item("X-1", project="x")])
        self.assertEqual(found(result, "closed-with-open-items"),
                         [("closed-with-open-items", "d"), ("closed-with-open-items", "x")])
        self.assertIn("D-1", result["findings"][-2]["message"])

    def test_only_project_narrows_and_skips_the_markers(self):
        other = now("q", done_when=None)
        result = check([now(), other], [item("A-1"), item("B-1", project="q"),
                                        item("C-1", project=None)],
                       only_project=now(done_when=None))
        self.assertEqual(found(result), [("no-done-when", "p")])
        for name in doctor.MARKER_CHECKS:
            self.assertIn(name, result["skipped"])


class MarkerChecksTest(unittest.TestCase):
    def setUp(self):
        hermetic(self)
        self.repo = support.Repo(backend="todo", worktree=True)

    def tearDown(self):
        self.repo.cleanup()

    def markers(self):
        return marker.all_trees(self.repo.main)

    def test_stale_duplicate_and_gone(self):
        self.repo.mark(self.repo.main, "A-1")
        self.repo.mark(self.repo.worktree, "A-9")
        result = check([now()], [item("A-1")], self.markers(), this_tree=self.repo.main)
        self.assertEqual(found(result), [("marker-stale", "A-9")])
        fix = result["findings"][0]["fix"]
        self.assertEqual(fix["command"], ["task-marker", "clear"])
        self.assertEqual(os.path.realpath(fix["in"]), os.path.realpath(self.repo.worktree))

        self.repo.mark(self.repo.worktree, "A-1")
        result = check([now()], [item("A-1")], self.markers())
        self.assertEqual(found(result), [("marker-duplicate", "A-1")])

        shutil.rmtree(self.repo.worktree)
        result = check([now()], [item("A-1")], self.markers())
        self.assertEqual(found(result), [("marker-gone-tree", "A-1")])
        self.assertEqual(result["findings"][0]["fix"], {"command": ["git", "worktree", "prune"]})

    def test_a_locked_gone_tree_names_the_unlock(self):
        spaced = os.path.join(self.repo.root, "a tree")
        support.git(self.repo.main, "worktree", "add", "-q", "-b", "spaced", spaced)
        self.repo.mark(spaced, "A-1")
        support.git(self.repo.main, "worktree", "lock", spaced)
        shutil.rmtree(spaced)
        result = check([now()], [item("A-1")], self.markers())
        self.assertEqual(found(result), [("marker-gone-tree", "A-1")])
        self.assertIn(f"(`git worktree unlock '{spaced}'`, then `git worktree prune`)",
                      result["findings"][0]["fix"]["decide"])

    def test_a_stale_marker_in_a_tree_that_cannot_be_located_gets_no_command(self):
        self.repo.mark(self.repo.worktree, "A-9")
        gd = support.git(self.repo.worktree, "rev-parse", "--absolute-git-dir")
        open(os.path.join(gd, "gitdir"), "w").close()  # empty: no tree to name
        self.assertIsNone(marker.tree_of(self.markers()[0]))
        result = check([now()], [item("A-1")], self.markers())
        self.assertEqual(found(result), [("marker-stale", "A-9")])
        self.assertEqual(result["findings"][0]["subject"], {"kind": "marker", "id": "A-9",
                                                            "git_dir": gd})
        self.assertEqual(result["findings"][0]["fix"],
                         {"decide": f"its tree cannot be located; remove {gd}/task.txt by hand "
                                    "once you know which tree it was"})
        text = cli._doctor_text(result)
        self.assertIn(f"marker-stale  marker A-9\n  git dir: {gd}\n", text)
        self.assertNotIn("tree:", text)

        self.repo.mark(self.repo.main, "A-9")
        result = check([now()], [item("A-9")], self.markers())
        self.assertEqual(found(result), [("marker-duplicate", "A-9")])
        dup = result["findings"][0]["subject"]
        self.assertEqual(dup["git_dirs"], [gd])
        self.assertEqual([os.path.realpath(t) for t in dup["trees"]],
                         [os.path.realpath(self.repo.main)])
        self.assertIn(f"\n  git dir: {gd}\n", cli._doctor_text(result))

    def test_the_main_checkout_is_told_by_its_git_dir_not_its_name(self):
        self.repo.mark(self.repo.main, "A-1")
        main = self.markers()[0]
        self.assertEqual(os.path.realpath(marker.tree_of(main)), os.path.realpath(self.repo.main))
        # When git cannot say where the main checkout is, its claim holds.
        with mock.patch.object(marker.gitutil, "main_tree", return_value=""):
            main = self.markers()[0]
            self.assertEqual(marker.claimed_ids(self.repo.main), {"A-1"})
        self.assertIsNone(marker.tree_of(main))
        self.assertFalse(marker.gone(main))

    def test_a_separate_git_dir_names_its_own_tree(self):
        tree = os.path.join(self.repo.root, "worktrees")  # named like a linked tree's parent
        support.git(self.repo.root, "init", "-q", "--separate-git-dir",
                    os.path.join(self.repo.root, "sep.git"), tree)
        self.repo.mark(tree, "S-1")
        fields = marker.all_trees(tree)[0]
        self.assertEqual(os.path.realpath(marker.tree_of(fields)), os.path.realpath(tree))
        self.assertEqual(marker.claimed_ids(tree), {"S-1"})

    def test_a_gone_trees_marker_leaves_its_item_unbound(self):
        self.repo.mark(self.repo.worktree, "A-2")
        shutil.rmtree(self.repo.worktree)
        result = check([now()], [item("A-2", "in_progress", assignee="me")], self.markers(),
                       mine={"A-2"})
        self.assertEqual(found(result), [("marker-gone-tree", "A-2"), ("in-flight-unbound", "A-2")])

    def test_an_ad_hoc_marker_is_never_stale(self):
        self.repo.mark(self.repo.main, "spike", source="adhoc")
        self.assertEqual(found(check([now()], [item("A-1")], self.markers())), [])

    def test_another_trees_marker_is_not_judged_on_a_repository_source(self):
        self.repo.mark(self.repo.main, "A-8")
        self.repo.mark(self.repo.worktree, "A-9")
        result = check([now()], [item("A-1")], self.markers(), this_tree=self.repo.main,
                       check_other_trees=False)
        self.assertEqual(found(result), [("marker-stale", "A-8")])

    def test_in_flight_unbound(self):
        self.repo.mark(self.repo.main, "A-1")
        items = [item("A-1", "in_progress", assignee="me"), item("A-2", "in_review", assignee="me"),
                 item("A-3", "in_progress", assignee="them")]
        result = check([now()], items, self.markers(), mine={"A-1", "A-2"})
        self.assertEqual(found(result), [("in-flight-unbound", "A-2")])
        result = check([now()], items, self.markers(), mine=None)
        self.assertEqual(found(result), [])
        self.assertIn("in-flight-unbound", result["skipped"])


class FilesCliTest(unittest.TestCase):
    def setUp(self):
        hermetic(self)
        self.repo = support.Repo(backend="files")
        self.tree = self.repo.main
        support.cli(self.tree, "project", "create", "--name", "P", "--status", "now")

    def tearDown(self):
        self.repo.cleanup()

    def test_doctor_reads_the_whole_board(self):
        support.cli(self.tree, "create", "--title", "Bare", "--project", "P", "--state", "todo")
        code, out = support.cli(self.tree, "doctor")
        self.assertEqual(code, 0, out)
        self.assertIn(("todo-not-ready", "W-1"), found(out))
        self.assertIn(("no-done-when", "p"), found(out))
        self.assertIn(("now-undated", "p"), found(out))
        # A board of files has no parent items or labels to find.
        self.assertEqual(out["skipped"], {c: "this backend has no parent items or labels"
                                          for c in ("parent-item", "labels-off")})
        subjects = {f["check"]: f["subject"] for f in out["findings"]}
        self.assertTrue(subjects["todo-not-ready"]["path"].endswith(".md"))
        self.assertIn("W-1", os.path.basename(subjects["todo-not-ready"]["path"]))
        self.assertTrue(os.path.isfile(os.path.join(self.tree, subjects["no-done-when"]["path"])))

    def test_doctor_for_one_project(self):
        support.cli(self.tree, "project", "create", "--name", "Q", "--status", "later",
                    "--done-when", "x")
        code, out = support.cli(self.tree, "doctor", "--project", "Q")
        self.assertEqual(code, 0, out)
        self.assertEqual(found(out), [])
        code, out = support.cli(self.tree, "doctor", "--project", "Nope")
        self.assertEqual(code, errors.NOT_FOUND, out)

    def test_text_output(self):
        code, out = support.cli(self.tree, "--format", "text", "doctor")
        self.assertEqual(code, 0)
        self.assertIn("no-done-when  project p P\n  a now project with no done-when\n"
                      "  rule: method.md § A project is a finite bet\n  fix: decide:", out)

    def test_text_output_of_a_clean_board_and_a_command_fix(self):
        today = date.today()
        support.cli(self.tree, "project", "edit", "p", "--done-when", "x",
                    "--start", today.isoformat(), "--target", (today + timedelta(7)).isoformat())
        support.cli(self.tree, "create", "--title", "Ready", "--project", "P", "--state", "todo",
                    "--description-stdin", stdin=READY)
        code, out = support.cli(self.tree, "--format", "text", "doctor", "--project", "P")
        self.assertEqual(code, 0, out)
        self.assertTrue(out.startswith("no findings\nskipped parent-item: this backend has no "
                                       "parent items or labels\n"), out)
        self.assertIn("skipped marker-stale: the repository's markers are checked without "
                      "--project\n", out)
        support.cli(self.tree, "create", "--title", "Later", "--project", "P", "--state", "todo",
                    "--description-stdin", stdin="Not ready — placeholder\n")
        code, out = support.cli(self.tree, "--format", "text", "doctor", "--project", "P")
        self.assertEqual(code, 0, out)
        self.assertIn("placeholder-queued  item W-2 Later\n  a placeholder in todo; it stays in the "
                      "backlog until its material is there\n  rule: method.md § Placeholders\n"
                      "  fix: work-item move W-2 backlog\n",
                      out)


class TodoCliTest(unittest.TestCase):
    """A TODO.md board: kept in the repository, no assignees, no "mine"."""

    def setUp(self):
        hermetic(self)
        self.repo = support.Repo(backend="todo", worktree=True)

    def tearDown(self):
        self.repo.cleanup()

    def test_only_this_trees_marker_is_judged(self):
        self.repo.mark(self.repo.main, "T-8")
        self.repo.mark(self.repo.worktree, "T-9")
        code, out = support.cli(self.repo.main, "doctor")
        self.assertEqual(code, 0, out)
        self.assertEqual(found(out), [("marker-stale", "T-8")])
        self.assertEqual(os.path.realpath(out["findings"][0]["fix"]["in"]),
                         os.path.realpath(self.repo.main))
        self.assertIn("in-flight-unassigned", out["skipped"])
        self.assertIn("in-flight-unbound", out["skipped"])
        self.assertIn("marker-stale", out["notes"])

    def test_text_output_names_the_trees_and_the_skipped_checks(self):
        self.repo.mark(self.repo.main, "T-8")
        code, out = support.cli(self.repo.main, "--format", "text", "doctor")
        self.assertEqual(code, 0, out)
        self.assertIn(f"marker-stale  marker T-8\n  tree: {os.path.realpath(self.repo.main)}\n"
                      "  names an item that is not open on the board\n"
                      "  rule: method.md § Trees and the task marker\n"
                      "  fix: task-marker clear  (in ", out)
        self.assertIn("note marker-stale: judged for this tree's marker only", out)
        self.assertIn("skipped in-flight-unbound: this backend cannot tell which items are yours",
                      out)


class LinearCliTest(LinearCase):
    def test_doctor_on_linear(self):
        p = self.fake.add_project("P", summary="ships")
        self.fake.add_issue("Mine, unbound", state="In Progress", project=p, assignee="user-1",
                            description=READY)
        code, out = self.run_cli("doctor")
        self.assertEqual(code, 0, out)
        self.assertEqual(found(out, "in-flight-unbound"), [("in-flight-unbound", "ENG-1")])
        self.assertIn("parent-item", out["checked"])
        self.assertEqual([c for c, _ in found(out, "now-undated")], ["now-undated"])
        self.assertTrue(out["findings"][0]["subject"]["url"].startswith("https://"))
        self.assertEqual(out["notes"], {})

    def test_parents_and_labels_on_linear(self):
        self.fake.add_issue("Effort", state="Backlog", labels=["export", "ui"])
        self.fake.add_issue("Slice", state="Backlog", parent="ENG-1")
        code, out = self.run_cli("doctor")
        self.assertEqual(code, 0, out)
        self.assertEqual(found(out, "parent-item"), [("parent-item", "ENG-1")])
        self.assertEqual(found(out, "labels-off"), [("labels-off", "ENG-1")])
        # The fix doctor names is one the CLI runs.
        fix = next(f["fix"]["command"] for f in out["findings"] if f["check"] == "labels-off")
        self.assertEqual(self.run_cli(*fix[1:])[0], 0)
        self.assertEqual(found(self.run_cli("doctor")[1], "labels-off"), [])

    def test_labels_allowed_in_the_binding_skip_their_check(self):
        self.bind(method={"labels": True})
        self.fake.add_issue("Effort", state="Backlog", labels=["export"])
        code, out = self.run_cli("doctor")
        self.assertEqual(code, 0, out)
        self.assertEqual(found(out, "labels-off"), [])
        self.assertIn("labels-off", out["skipped"])

    def test_a_failed_read_of_your_items_is_never_cannot_tell(self):
        class Board:
            in_repository = False

            def get_project(self, ref):
                return None

            def list_projects(self):
                return []

            hierarchy = False

            def capabilities(self):
                return {"supported": ["claim"]}

            def list_items(self, states=None, project=None, mine=False):
                if mine:
                    raise errors.BackendError("rate limited")
                return []

        cfg = SimpleNamespace(method={"timebox_days": 7})
        with self.assertRaises(errors.BackendError):
            cli._doctor(Board(), cfg, self.tree, None)

    def test_an_unreadable_board_is_never_a_clean_one(self):
        self.fake.answer = {"errors": [{"message": "Too many", "extensions": {"code": "RATELIMITED"}}]}
        code, out = self.run_cli("doctor")
        self.assertEqual(code, errors.BACKEND)
        self.assertNotIn("findings", out)


if __name__ == "__main__":
    unittest.main()
