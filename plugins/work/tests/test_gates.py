"""The edit and plan gates, and ad hoc mode, against real repositories."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

import support
from workitem import gates, marker
from workitem.backends.base import DEFAULT_ID_PATTERN


def run_gate(script, stdin):
    """Run a gate script as Claude Code does: (exit code, decision or None)."""
    out = subprocess.run([sys.executable, os.path.join(support.HOOKS, script)], input=stdin,
                         capture_output=True, text=True, env=support.env())
    return out.returncode, json.loads(out.stdout) if out.stdout.strip() else None


def denied(decision):
    return bool(decision) and decision["hookSpecificOutput"]["permissionDecision"] == "deny"


class EditGateTest(unittest.TestCase):
    def setUp(self):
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
        self.repo.mark(self.repo.main, "fix-typo", "Fix a typo", source="adhoc")
        self.assertIsNone(self.edit(os.path.join(self.repo.main, "README.md")))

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
        if not self.repo.main.startswith("/private/var/"):
            self.skipTest("needs macOS's /var -> /private/var")
        alias = self.repo.main[len("/private"):]
        self.assertTrue(denied(self.edit(os.path.join(alias, "a.py"), cwd=alias)))

    def test_script_denies_and_fails_open(self):
        payload = {"cwd": self.repo.main, "tool_input": {"file_path": os.path.join(self.repo.main, "a")}}
        code, decision = run_gate("edit_gate.py", json.dumps(payload))
        self.assertEqual(code, 0)
        self.assertTrue(denied(decision))
        self.assertEqual(run_gate("edit_gate.py", "not json"), (0, None))
        self.assertEqual(run_gate("edit_gate.py", '{"tool_input": {"file_path": 3}}'), (0, None))


CLAIM = "1. `work-item claim {id}`, then `task-marker.sh set --source files --id {id} --title X`."
BIND = "1. `sh ~/.claude/skills/task-marker.sh set --source todo --id {id} --title X`."


class PlanGateTest(unittest.TestCase):
    def setUp(self):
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

    def test_passes(self):
        self.assertIsNone(self.plan("Groom the board. No work item applies."))
        self.repo.mark(self.repo.main, "spike", "Spike", source="adhoc")
        self.assertIsNone(self.plan("Try it out."))
        self.repo.mark(self.repo.main, "W-1", "Bound")
        self.assertIsNone(self.plan("Re-plan the rest."))

    def test_bound_tree_still_checks_a_wave(self):
        self.repo.mark(self.repo.main, "W-1", "Bound")
        self.assertTrue(denied(self.plan("## W-2 Other\n\nJust do it.\n")))

    def test_silent_without_a_binding_or_a_plan(self):
        os.remove(os.path.join(self.repo.main, ".claude", "work-item-source.json"))
        self.assertIsNone(self.plan("Just edit it."))
        self.repo.configure("files")
        self.assertIsNone(gates.plan_decision({"cwd": self.repo.main, "tool_input": {}}))

    def test_a_planned_tracker_claims_and_uses_tracker_keys(self):
        self.repo.write(self.repo.main, ".claude/work-item-source.json", json.dumps({
            "version": 1, "backend": "linear", "linear": {"team": "T"},
            "states": {s: s for s in ("backlog", "todo", "in_progress", "in_review", "done", "canceled")},
            "project_states": {s: s for s in ("later", "next", "now", "done", "dropped")},
        }))
        from workitem import config
        self.assertEqual(gates._backend_shape(config.load(self.repo.main)), (True, DEFAULT_ID_PATTERN))
        reason = self.plan("## ABC-12 Thing\n\n" + BIND.format(id="ABC-12"))[
            "hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("ABC-12: the claim", reason)

    def test_script_denies_and_fails_open(self):
        payload = {"cwd": self.repo.main, "tool_input": {"plan": "Just edit it."}}
        code, decision = run_gate("plan_gate.py", json.dumps(payload))
        self.assertEqual(code, 0)
        self.assertTrue(denied(decision))
        self.assertEqual(run_gate("plan_gate.py", "[]"), (0, None))


class AdHocTest(unittest.TestCase):
    def setUp(self):
        self.repo = support.Repo(backend="todo", worktree=True)

    def tearDown(self):
        self.repo.cleanup()

    def test_an_ad_hoc_marker_claims_no_item(self):
        self.repo.mark(self.repo.main, "T-1")
        self.repo.mark(self.repo.worktree, "T-2", source="adhoc")
        self.assertEqual(marker.claimed_ids(self.repo.main), {"T-1"})

    def test_session_start_reports_ad_hoc_mode(self):
        self.repo.mark(self.repo.main, "fix-typo", "Fix the README typo", source="adhoc")
        _, text = support.hook("session_start.py", {"cwd": self.repo.main})
        self.assertIn("ad hoc mode, which the user started: Fix the README typo", text)
        self.assertNotIn("claims no item", text)

    def test_only_the_user_can_start_it(self):
        with open(os.path.join(support.PLUGIN, "skills", "adhoc", "SKILL.md"), encoding="utf-8") as f:
            head = f.read().split("---")[1]
        self.assertIn("disable-model-invocation: true", head)


if __name__ == "__main__":
    unittest.main()
