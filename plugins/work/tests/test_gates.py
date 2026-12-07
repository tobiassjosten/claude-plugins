"""The edit and plan gates, and ad hoc mode, against real repositories."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import support
from workitem import gates, marker
from workitem.errors import MarkerUnreadable
from workitem.backends.base import DEFAULT_ID_PATTERN


def run_gate(script, stdin):
    """Run a gate script as Claude Code does: (exit code, decision or None)."""
    out = subprocess.run([sys.executable, os.path.join(support.HOOKS, script)], input=stdin,
                         capture_output=True, text=True, env=support.env())
    return out.returncode, json.loads(out.stdout) if out.stdout.strip() else None


def denied(decision):
    return bool(decision) and decision["hookSpecificOutput"]["permissionDecision"] == "deny"


def hermetic(test):
    """Keep in-process git calls off the developer's own git config."""
    patcher = mock.patch.dict(os.environ, support.GIT_ENV)
    patcher.start()
    test.addCleanup(patcher.stop)


class EditGateTest(unittest.TestCase):
    def setUp(self):
        hermetic(self)
        self.repo = support.Repo(backend="todo", worktree=True)

    def tearDown(self):
        self.repo.cleanup()

    def edit(self, path, cwd=None, tool="Write"):
        key = "notebook_path" if tool == "NotebookEdit" else "file_path"
        return gates.edit_decision({"cwd": cwd or self.repo.main, "tool_name": tool,
                                    "tool_input": {key: path}})

    def test_unbound_tree_is_denied_with_both_ways_on(self):
        decision = self.edit(os.path.join(self.repo.main, "src", "new", "file.py"))
        self.assertTrue(denied(decision))
        reason = decision["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("/work:adhoc", reason)
        self.assertIn("Never start ad hoc mode yourself", reason)

    def test_bound_to_an_item_is_allowed(self):
        self.repo.mark(self.repo.main, "T-1", "A task")
        self.assertIsNone(self.edit(os.path.join(self.repo.main, "README.md")))

    def test_ad_hoc_is_allowed(self):
        self.repo.mark(self.repo.main, "fix-typo", "Fix a typo", source="AdHoc")
        self.assertIsNone(self.edit(os.path.join(self.repo.main, "README.md")))
        # Ad hoc mode alone allows it, whatever the source's case, id or none.
        gd = support.git(self.repo.main, "rev-parse", "--absolute-git-dir")
        with open(os.path.join(gd, "task.txt"), "w", encoding="utf-8") as f:
            f.write("SOURCE: AdHoc\nTITLE: Fix a typo\n")
        self.assertIsNone(self.edit(os.path.join(self.repo.main, "README.md")))

    def test_an_unreadable_marker_is_silence(self):
        gd = support.git(self.repo.main, "rev-parse", "--absolute-git-dir")
        os.makedirs(os.path.join(gd, "task.txt"))  # there, but no file to read
        self.assertIsNone(self.edit(os.path.join(self.repo.main, "a.py")))

    def test_the_repositorys_fsmonitor_never_runs(self):
        ran = os.path.join(self.repo.root, "fsmonitor-ran")
        hook = self.repo.write(self.repo.root, "fsmonitor.sh", f"#!/bin/sh\ntouch '{ran}'\n")
        os.chmod(hook, 0o755)
        support.git(self.repo.main, "config", "core.fsmonitor", hook)
        self.assertTrue(denied(self.edit(os.path.join(self.repo.main, "a.py"))))
        self.assertFalse(os.path.exists(ran))

    def test_decided_by_the_target_tree(self):
        self.repo.mark(self.repo.worktree, "T-1")
        # From the main checkout's session, into the bound worktree: allowed.
        self.assertIsNone(self.edit(os.path.join(self.repo.worktree, "a.py")))
        # From the bound worktree's session, into the unbound main checkout.
        self.assertTrue(denied(self.edit(os.path.join(self.repo.main, "a.py"), cwd=self.repo.worktree)))

    def test_silent_where_no_commit_reaches(self):
        outside = tempfile.mkdtemp()
        try:
            self.assertIsNone(self.edit(os.path.join(outside, "plan.md")))
        finally:
            os.rmdir(outside)
        self.assertIsNone(self.edit(os.path.join(self.repo.main, ".git", "task.txt")))
        self.assertIsNone(self.edit(os.path.join(self.repo.main, ".env.local")))  # ignored

    def test_silent_without_a_valid_binding(self):
        os.remove(os.path.join(self.repo.main, ".claude", "work-item-source.json"))
        self.assertIsNone(self.edit(os.path.join(self.repo.main, ".claude", "work-item-source.json")))
        self.repo.write(self.repo.main, ".claude/work-item-source.json", '{"version": 1}')
        self.assertIsNone(self.edit(os.path.join(self.repo.main, "a.py")))

    def test_relative_paths_and_notebooks(self):
        self.assertTrue(denied(self.edit("a.py")))
        self.assertTrue(denied(self.edit(os.path.join(self.repo.main, "n.ipynb"), tool="NotebookEdit")))

    def test_unresolved_symlinked_path(self):
        # A payload may name the repository through a symlinked directory, as
        # macOS's /var -> /private/var does, while git reports resolved paths.
        alias = os.path.join(self.repo.root, "alias")
        os.symlink(self.repo.main, alias)
        self.assertTrue(denied(self.edit(os.path.join(alias, "a.py"), cwd=alias)))

    def test_decided_on_the_file_a_symlink_changes(self):
        outside = os.path.join(self.repo.root, "outside")
        os.makedirs(outside)
        self.repo.write(self.repo.main, "a.py", "")
        os.symlink(os.path.join(self.repo.main, "a.py"), os.path.join(outside, "a.py"))
        self.assertTrue(denied(self.edit(os.path.join(outside, "a.py"), cwd=outside)))
        self.repo.mark(self.repo.worktree, "T-1")
        os.symlink(os.path.join(self.repo.main, "a.py"), os.path.join(self.repo.worktree, "link.py"))
        self.assertTrue(denied(self.edit(os.path.join(self.repo.worktree, "link.py"),
                                         cwd=self.repo.worktree)))

    def test_silent_when_git_cannot_name_the_git_directory(self):
        path = os.path.join(self.repo.main, "a.py")
        with mock.patch.object(gates.gitutil, "git_dir", return_value=""):
            self.assertIsNone(self.edit(path))
            self.assertIsNone(gates.plan_decision({"cwd": self.repo.main,
                                                   "tool_input": {"plan": "Edit it."}}))
        with mock.patch.object(gates.gitutil, "common_dir", return_value=""):
            self.assertIsNone(self.edit(path))

    def test_the_git_directory_itself(self):
        self.assertIsNone(self.edit(os.path.join(self.repo.main, ".git")))

    def test_relative_to_the_project_dir_without_a_cwd(self):
        with mock.patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": self.repo.main}):
            self.assertTrue(denied(gates.edit_decision({"tool_input": {"file_path": "a.py"}})))

    def test_a_failing_ignore_check_fails_open(self):
        missing = os.path.join(self.repo.root, "gone")
        self.assertTrue(gates._ignored(missing, os.path.join(missing, "a.py")))
        self.assertFalse(gates._ignored(self.repo.main, os.path.join(self.repo.main, "a.py")))

    def test_script_denies_and_fails_open(self):
        payload = {"cwd": self.repo.main, "tool_input": {"file_path": os.path.join(self.repo.main, "a")}}
        code, decision = run_gate("edit_gate.py", json.dumps(payload))
        self.assertEqual(code, 0)
        self.assertTrue(denied(decision))
        self.assertEqual(run_gate("edit_gate.py", "not json"), (0, None))
        self.assertEqual(run_gate("edit_gate.py", '{"tool_input": {"file_path": 3}}'), (0, None))


CLAIM = "1. `work-item claim {id}`, then `task-marker set --source files --id {id} --title X`."
BIND = "1. `sh ~/.claude/skills/task-marker.sh set --source todo --id {id} --title X`."


class PlanGateTest(unittest.TestCase):
    def setUp(self):
        hermetic(self)
        self.repo = support.Repo(backend="files")

    def tearDown(self):
        self.repo.cleanup()

    def plan(self, text):
        return gates.plan_decision({"cwd": self.repo.main, "tool_input": {"plan": text}})

    def test_claim_and_bind_pass(self):
        self.assertIsNone(self.plan("# Plan\n\n" + CLAIM.format(id="W-1")))

    def test_missing_claim_is_denied_where_the_source_claims(self):
        decision = self.plan("# Plan\n\n" + BIND.format(id="W-1"))
        self.assertTrue(denied(decision))
        self.assertIn("work-item claim", decision["hookSpecificOutput"]["permissionDecisionReason"])

    def test_todo_needs_only_the_bind(self):
        self.repo.configure("todo")
        self.assertIsNone(self.plan("# Plan\n\n" + BIND.format(id="T-1")))
        reason = self.plan("# Plan\n\nJust edit it.")["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("the bind", reason)
        self.assertNotIn("the claim", reason)

    def test_wave_plan_names_the_section_without_steps(self):
        text = ("# Wave\n\nW-3 blocks nothing; prose opens no section.\n\n"
                "## W-1 First\n\n" + CLAIM.format(id="W-1") + "\n\n### Steps\n\nwork\n\n"
                "## W-2 Second\n\nJust do it.\n")
        reason = self.plan(text)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("W-2", reason)
        self.assertNotIn("W-1", reason)
        self.assertNotIn("W-3", reason)

    def test_a_project_wave_plan_passes_with_each_items_own_steps(self):
        # The shape /work:forge drafts: the wave and the project's promotion
        # first, then one section per item, each claiming and binding its own.
        def section(iid, title):
            return (f"## {iid} {title}\n\n1. Preparing: `.claude/workspace/provision run` in "
                    f"`.claude/worktrees/{iid}`.\n2. `work-item claim {iid}`, the plan as "
                    f"`work-item comment {iid}`, then `task-marker set --source files --id {iid} "
                    f"--title '{title}'` in its tree.\n3. Implement.\n4. `/work:polish`.\n"
                    f"5. Tick, summarise, `work-item move {iid} in_review`.\n\n")
        text = ("# Wave for P\n\nTwo items, one tree each, in parallel through /work:polish.\n\n"
                "Promotion: `work-item project edit p --start 2026-12-06 --target 2026-12-13`, "
                "`work-item project move p now`.\n\n"
                + section("W-1", "First") + section("W-2", "Second"))
        self.assertIsNone(self.plan(text))
        reason = self.plan(text.replace("task-marker set --source files --id W-2", "bind W-2"))[
            "hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("W-2: the bind", reason)
        self.assertNotIn("W-1", reason)
        # From a main checkout bound to an item worked in place, the bound id's
        # section needs no steps of its own, and every other one is checked.
        self.repo.mark(self.repo.main, "W-9", "Bound")
        bound = text + "## W-9 Bound\n\nFinish it here.\n"
        self.assertIsNone(self.plan(bound))
        reason = self.plan(bound.replace("task-marker set --source files --id W-2", "bind W-2"))[
            "hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("W-2: the bind", reason)

    def test_passes(self):
        self.assertIsNone(self.plan("Groom the board.\n\nNo work item applies."))
        self.assertIsNone(self.plan("Groom the board.\n\n**No work item applies.**\n"))
        self.repo.mark(self.repo.main, "W-1", "Bound")
        self.assertIsNone(self.plan("Re-plan the rest."))

    def test_an_ad_hoc_tree_passes_any_plan(self):
        self.repo.mark(self.repo.main, "spike", "Spike", source="AdHoc")
        self.assertIsNone(self.plan("## W-2 Other\n\nDo.\n"))
        self.assertIsNone(self.plan("## W-2 A\n\nDo.\n\n## W-3 B\n\nDo.\n"))

    def test_every_deny_names_the_escape_for_board_work(self):
        reasons = [self.plan("Just edit it."), self.plan("## W-2 A\n\nDo.\n\n## W-3 B\n\nDo.\n")]
        self.repo.mark(self.repo.main, "W-1", "Bound")
        reasons.append(self.plan("## W-2 Other\n\nDo.\n"))
        for decision in reasons:
            self.assertIn("says \"No work item applies.\" on a line of its own",
                          decision["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertIsNone(self.plan("Groom them.\n\nNo work item applies.\n\n"
                                    "## W-2 A\n\nReword.\n\n## W-3 B\n\nSplit.\n"))

    def test_only_level_two_and_three_headings_open_a_section(self):
        text = ("# W-1 Wave\n\n## W-2 A\n\n" + CLAIM.format(id="W-2") + "\n\n#### W-4 Note\n\n"
                "Later.\n\n## W-3 B\n\n" + CLAIM.format(id="W-3") + "\n")
        self.assertIsNone(self.plan(text))

    def test_bound_tree_still_checks_a_wave(self):
        self.repo.mark(self.repo.main, "W-1", "Bound")
        self.assertTrue(denied(self.plan("## W-2 A\n\nDo.\n\n## W-3 B\n\nDo.\n")))

    def test_an_unreadable_marker_is_silence(self):
        gd = support.git(self.repo.main, "rev-parse", "--absolute-git-dir")
        os.makedirs(os.path.join(gd, "task.txt"))
        self.assertIsNone(self.plan("Just edit it."))

    def test_a_bound_tree_sends_another_item_to_its_own_tree(self):
        self.repo.mark(self.repo.main, "W-1", "Bound")
        reason = self.plan("## W-2 Other\n\n" + CLAIM.format(id="W-2") + "\n")[
            "hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("This tree is bound to W-1, and the plan is for W-2", reason)
        self.assertIn("W-2 needs a tree of its own", reason)

    def test_an_items_section_keeps_its_subheadings_and_ends_at_its_level(self):
        sub = ("## W-1 A\n\nWhy.\n\n### Steps\n\n" + CLAIM.format(id="W-1") + "\n\n"
               "## W-2 B\n\nWhy.\n\n### Steps\n\n" + CLAIM.format(id="W-2") + "\n")
        self.assertIsNone(self.plan(sub))
        after = ("## W-1 A\n\nWhy.\n\n## Notes\n\n" + CLAIM.format(id="W-1") + "\n\n"
                 "## W-2 B\n\n" + CLAIM.format(id="W-2") + "\n")
        reason = self.plan(after)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("W-1:", reason)
        self.assertNotIn("W-2:", reason)

    def test_bound_trees_own_section_needs_no_steps(self):
        self.repo.mark(self.repo.main, "W-3", "Bound")
        self.assertIsNone(self.plan("## W-3 Fix the parser\n\nRewrite it.\n"))
        reason = self.plan("## W-3 Mine\n\nRewrite it.\n\n## W-4 Other\n\nToo.\n")[
            "hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("W-4", reason)
        self.assertNotIn("W-3", reason)

    def test_escape_phrase_inside_a_sentence_does_not_count(self):
        text = ("## W-1 First\n\nDocs-only steps: no work item applies to them.\n\n"
                "## W-2 Second\n\nNo work item applies, really.\n")
        reason = self.plan(text)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("W-1", reason)
        self.assertIn("W-2", reason)

    def test_escape_phrase_inside_a_section_or_fence_does_not_count(self):
        in_section = ("## W-1 First\n\n" + CLAIM.format(id="W-1") + "\n\n"
                      "## W-2 Second\n\nNo work item applies.\n")
        reason = self.plan(in_section)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("W-2", reason)
        self.assertTrue(denied(self.plan("Edit it.\n\n```\nNo work item applies.\n```\n")))
        board = "No work item applies.\n\n## W-1 Groom\n\nReword it.\n\n## W-2 Groom\n\nToo.\n"
        self.assertIsNone(self.plan(board))

    def test_one_item_headed_by_its_id_may_keep_its_steps_anywhere(self):
        text = "## W-1 Fix it\n\nWhy.\n\n## Steps\n\n" + CLAIM.format(id="W-1") + "\n"
        self.assertIsNone(self.plan(text))
        self.assertTrue(denied(self.plan("## W-1 Fix it\n\n## Steps\n\nEdit.\n")))

    def test_the_deny_names_the_backend(self):
        reason = self.plan("Edit it.")["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("--source files", reason)

    def test_a_custom_prefix_opens_sections(self):
        for backend in ("files", "todo"):
            with self.subTest(backend=backend):
                self.repo.configure(backend, prefix="task")
                reason = self.plan("## task-1 A\n\nDo.\n\n## task-2 B\n\nDo.\n")[
                    "hookSpecificOutput"]["permissionDecisionReason"]
                self.assertIn("task-1:", reason)
                self.assertIn("task-2:", reason)

    def test_bind_without_the_sh_suffix(self):
        self.repo.configure("todo")
        self.assertIsNone(self.plan("1. `task-marker set --source todo --id T-1 --title X`"))

    def test_a_whitespace_plan_is_let_through(self):
        self.assertIsNone(self.plan("   \n"))

    def test_a_wave_on_a_source_without_claims_asks_only_for_the_bind(self):
        self.repo.configure("todo")
        reason = self.plan("## T-1 A\n\nDo.\n\n## T-2 B\n\nDo.\n")[
            "hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("T-1: the bind", reason)
        self.assertNotIn("claim", reason)

    def test_linked_headings_are_sections(self):
        text = ("## [W-1](work/W-1-a.md) \"A\"\n\n" + CLAIM.format(id="W-1") + "\n\n"
                "## [W-2](work/W-2-b.md) \"B\"\n\nJust do it.\n")
        reason = self.plan(text)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("W-2", reason)
        self.assertNotIn("W-1", reason)

    def test_a_section_never_borrows_a_nested_items_steps(self):
        text = "## W-1 Parent\n\nNothing.\n\n### W-2 Child\n\n" + CLAIM.format(id="W-2") + "\n"
        reason = self.plan(text)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("W-1", reason)
        self.assertNotIn("W-2:", reason)

    def test_a_fence_closes_only_on_a_long_enough_bare_run(self):
        steps = "## W-1 First\n\n" + CLAIM.format(id="W-1") + "\n\n"
        self.assertIsNone(self.plan(steps + "````\n```\n## W-3 Quoted\n````\n"))
        self.assertIsNone(self.plan(steps + "```py\nx\n``` trailing\n## W-3 Quoted\n```\n"))

    def test_a_fence_in_a_list_item_is_a_fence(self):
        text = ("1. An example of a board-only plan:\n\n    ```md\n    No work item applies.\n"
                "    ```\n\n2. Edit a.py\n")
        self.assertTrue(denied(self.plan(text)))

    def test_one_item_under_several_headings_is_one_item(self):
        text = "## W-1 Design\n\nWhy.\n\n## W-1 Steps\n\n" + CLAIM.format(id="W-1") + "\n"
        self.assertIsNone(self.plan(text))
        other = "\n## W-2 Other\n\n" + CLAIM.format(id="W-2") + "\n"
        self.assertIsNone(self.plan(text + other))
        reason = self.plan("## W-1 A\n\nx\n\n## W-1 B\n\ny\n" + other)[
            "hookSpecificOutput"]["permissionDecisionReason"]
        self.assertEqual(reason.count("W-1:"), 1)

    def test_a_fence_closes_only_on_its_own_kind(self):
        text = ("## W-1 First\n\n" + CLAIM.format(id="W-1") + "\n\n## W-2 Second\n\n"
                + CLAIM.format(id="W-2") + "\n\n```\n~~~\n## W-3 Quoted\n```\n")
        self.assertIsNone(self.plan(text))

    def test_headings_in_code_fences_are_text(self):
        text = ("## W-1 First\n\n" + CLAIM.format(id="W-1") + "\n\n```md\n## W-2 Example\n```\n")
        self.assertIsNone(self.plan(text))
        fenced_end = ("## W-1 First\n\n```\n# not a heading\n```\n\n" + CLAIM.format(id="W-1") + "\n")
        self.assertIsNone(self.plan(fenced_end))

    def test_silent_without_a_binding_or_a_plan(self):
        os.remove(os.path.join(self.repo.main, ".claude", "work-item-source.json"))
        self.assertIsNone(self.plan("Just edit it."))
        self.repo.configure("files")
        self.assertIsNone(gates.plan_decision({"cwd": self.repo.main, "tool_input": {}}))

    def tracker(self, backend, block):
        self.repo.write(self.repo.main, ".claude/work-item-source.json", json.dumps({
            "version": 1, "backend": backend, backend: block,
            "states": {s: s for s in ("backlog", "todo", "in_progress", "in_review", "done", "canceled")},
            "project_states": {s: s for s in ("later", "next", "now", "done", "dropped")},
        }))

    def linear(self, team):
        self.tracker("linear", {"team": team})

    def test_a_linear_team_key_or_the_bound_key_narrows_sections(self):
        headings = "## UTF-8 handling\n\nx\n\n## SHA-256 sums\n\ny\n"
        self.linear("ENG")
        steps = "\n1. `work-item claim ENG-1`, then `task-marker set --source linear --id ENG-1`.\n"
        self.assertIsNone(self.plan(headings + steps))
        self.linear("Engineering")  # a team by name: the bound item's key instead
        self.repo.mark(self.repo.main, "ENG-5", "Bound")
        self.assertIsNone(self.plan("# Re-plan ENG-5\n\n" + headings))

    def test_a_planned_tracker_claims_and_uses_tracker_keys(self):
        self.tracker("backlog", {})
        from workitem import config
        self.assertEqual(gates._backend_shape(config.load(self.repo.main)), (True, DEFAULT_ID_PATTERN))
        reason = self.plan("## ABC-12 Thing\n\n" + BIND.format(id="ABC-12") +
                           "\n\n## ABC-13 Other\n\n" + BIND.format(id="ABC-13"))[
            "hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("ABC-12: the claim", reason)

    def test_a_planned_tracker_narrows_to_the_bound_key(self):
        self.tracker("backlog", {})
        self.repo.mark(self.repo.main, "ENG-5", "Bound")
        from workitem import config
        self.assertEqual(gates._backend_shape(config.load(self.repo.main), "ENG-5"), (True, r"ENG-\d+"))
        self.assertIsNone(self.plan("# Re-plan ENG-5\n\n## UTF-8 handling\n\nx\n\n## SHA-256 sums\n\ny\n"))

    def test_jira_sections_follow_the_project_key(self):
        self.tracker("jira", {"site": "x.atlassian.net", "project_key": "WEB"})
        steps = "\n\n1. `work-item claim WEB-1`, then `task-marker set --source jira --id WEB-1`."
        self.assertIsNone(self.plan("## UTF-8 handling\n\nx\n\n### SHA-256 sums\n\ny" + steps))

    def test_script_denies_and_fails_open(self):
        payload = {"cwd": self.repo.main, "tool_input": {"plan": "Just edit it."}}
        code, decision = run_gate("plan_gate.py", json.dumps(payload))
        self.assertEqual(code, 0)
        self.assertTrue(denied(decision))
        self.assertEqual(run_gate("plan_gate.py", "[]"), (0, None))


class AdHocTest(unittest.TestCase):
    def setUp(self):
        hermetic(self)
        self.repo = support.Repo(backend="todo", worktree=True)

    def tearDown(self):
        self.repo.cleanup()

    def test_an_ad_hoc_marker_claims_no_item(self):
        self.repo.mark(self.repo.main, "T-1")
        self.repo.mark(self.repo.worktree, "T-2", source="adhoc")
        self.assertEqual(marker.claimed_ids(self.repo.main), {"T-1"})

    def test_a_gone_tree_claims_nothing(self):
        self.repo.mark(self.repo.main, "T-1")
        self.repo.mark(self.repo.worktree, "T-2")
        self.assertEqual(marker.claimed_ids(self.repo.main), {"T-1", "T-2"})
        shutil.rmtree(self.repo.worktree)
        self.assertEqual(marker.claimed_ids(self.repo.main), {"T-1"})

    def test_a_relative_gitdir_still_finds_the_tree(self):
        self.repo.mark(self.repo.worktree, "T-2")
        gd = support.git(self.repo.worktree, "rev-parse", "--absolute-git-dir")
        rel = os.path.relpath(os.path.join(self.repo.worktree, ".git"), gd)
        with open(os.path.join(gd, "gitdir"), "w") as f:
            f.write(rel + "\n")
        self.assertEqual(marker.claimed_ids(self.repo.main), {"T-2"})

    def test_an_unreadable_gitdir_keeps_the_claim(self):
        self.repo.mark(self.repo.worktree, "T-2")
        gd = support.git(self.repo.worktree, "rev-parse", "--absolute-git-dir")
        os.remove(os.path.join(gd, "gitdir"))
        shutil.rmtree(self.repo.worktree)
        self.assertEqual(marker.claimed_ids(self.repo.main), {"T-2"})

    def test_session_start_reports_ad_hoc_mode(self):
        self.repo.mark(self.repo.main, "fix-typo", "Fix the README typo", source="adhoc")
        _, text = support.hook("session_start.py", {"cwd": self.repo.main})
        self.assertIn("This tree's marker puts it in ad hoc mode: Fix the README typo", text)
        self.assertNotIn("claims no item", text)
        now = text.split("## Now", 1)[1]
        self.assertNotIn("This tree is bound to", now)
        self.assertNotIn("This tree is working", now)

    def test_ad_hoc_mode_on_an_unreadable_board(self):
        self.repo.write(self.repo.main, ".claude/work-item-source.json",
                        '{"version": 1, "backend": "backlog"}')
        self.repo.mark(self.repo.main, "spike", "Spike", source="adhoc")
        _, text = support.hook("session_start.py", {"cwd": self.repo.main})
        self.assertIn("puts it in ad hoc mode: Spike", text)
        self.assertIn("Treat the board as unknown", text)
        self.assertNotIn("This tree is bound to", text.split("## Now", 1)[1])

    def test_a_bound_tree_on_an_unreadable_board_names_its_item(self):
        self.repo.write(self.repo.main, ".claude/work-item-source.json",
                        '{"version": 1, "backend": "backlog"}')
        self.repo.mark(self.repo.main, "T-7", "Seven")
        _, text = support.hook("session_start.py", {"cwd": self.repo.main})
        now = text.split("## Now", 1)[1]
        self.assertIn("Treat the board as unknown", now)
        self.assertIn("This tree is bound to T-7.", now)

    def test_session_start_never_reads_an_unreadable_marker_as_none(self):
        gd = support.git(self.repo.main, "rev-parse", "--absolute-git-dir")
        os.makedirs(os.path.join(gd, "task.txt"))
        _, text = support.hook("session_start.py", {"cwd": self.repo.main})
        now = text.split("## Now", 1)[1]
        self.assertIn("task marker", now)
        self.assertIn("could not be read", now)
        self.assertNotIn("claims no item", now)

    def test_an_unreadable_marker_lists_in_flight_work_neutrally(self):
        self.repo.configure("files")
        support.cli(self.repo.main, "project", "create", "--name", "P", "--status", "now")
        _, item = support.cli(self.repo.main, "create", "--title", "Mine", "--project", "P")
        support.cli(self.repo.main, "claim", item["id"])
        gd = support.git(self.repo.main, "rev-parse", "--absolute-git-dir")
        os.makedirs(os.path.join(gd, "task.txt"))
        _, text = support.hook("session_start.py", {"cwd": self.repo.main})
        now = text.split("## Now", 1)[1]
        self.assertIn("one may be this tree's own", now)
        self.assertIn("(titles quoted from the source)", now)
        self.assertIn("Mine", now)
        self.assertNotIn("not claimed by this tree", now)

    def test_an_undecodable_marker_fails_loudly_rather_than_unclaimed(self):
        gd = support.git(self.repo.worktree, "rev-parse", "--absolute-git-dir")
        with open(os.path.join(gd, "task.txt"), "wb") as f:
            f.write(b"SOURCE: todo\nID: T-1\xff\n")
        with self.assertRaises(MarkerUnreadable) as caught:
            marker.claimed_ids(self.repo.main)
        self.assertEqual(caught.exception.message.count(os.path.join(gd, "task.txt")), 1)

    def test_an_unopenable_marker_fails_loudly_rather_than_unclaimed(self):
        gd = support.git(self.repo.worktree, "rev-parse", "--absolute-git-dir")
        os.makedirs(os.path.join(gd, "task.txt"))
        with self.assertRaises(MarkerUnreadable) as caught:
            marker.claimed_ids(self.repo.main)
        path = os.path.join(gd, "task.txt")
        self.assertEqual(caught.exception.message,
                         f"task marker {path} cannot be read (Is a directory). Leave it in place "
                         "for the user to repair: deleting it drops that tree's claim.")

    def test_queue_names_an_unreadable_marker_with_its_own_exit_code(self):
        gd = support.git(self.repo.worktree, "rev-parse", "--absolute-git-dir")
        os.makedirs(os.path.join(gd, "task.txt"))
        code, out = support.cli(self.repo.main, "queue")
        self.assertEqual(code, 8)
        self.assertEqual(out["error"], "marker_unreadable")
        self.assertIn(os.path.join(gd, "task.txt"), out["message"])

    def test_only_the_user_can_start_it(self):
        # /work:verify is the one command the model starts itself; fanout and
        # fix are procedures other skills follow, not commands.
        for name in sorted(os.listdir(os.path.join(support.PLUGIN, "skills"))):
            if name in ("verify", "fanout", "fix"):
                continue
            with open(os.path.join(support.PLUGIN, "skills", name, "SKILL.md"),
                      encoding="utf-8") as f:
                head = f.read().split("---")[1]
            self.assertIn("disable-model-invocation: true", head, name)


if __name__ == "__main__":
    unittest.main()
