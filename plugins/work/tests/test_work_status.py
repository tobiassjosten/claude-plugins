"""bin/work-status, the work segment a status line pastes in, and the pointer
the SessionStart hook keeps so a status line can find it."""

import os
import shutil
import subprocess
import sys
import unittest

import support
from support import git, hook

WORK_STATUS = os.path.join(support.PLUGIN, "bin", "work-status")


def status(tree, *args):
    out = subprocess.run([WORK_STATUS, *args], cwd=tree, capture_output=True,
                         text=True, env=support.env())
    return out.returncode, out.stdout.rstrip("\n")


def mark(tree, **fields):
    gd = git(tree, "rev-parse", "--path-format=absolute", "--absolute-git-dir")
    with open(os.path.join(gd, "task.txt"), "w", encoding="utf-8") as f:
        f.write("".join(f"{k}: {v}\n" for k, v in fields.items()))


def add_tree(repo, name, *flags):
    path = os.path.join(repo.main, ".claude", "worktrees", name)
    git(repo.main, "worktree", "add", "-q", *flags, path)
    return path


class WorkStatusTest(unittest.TestCase):
    def setUp(self):
        self.repo = support.Repo(worktree=True)

    def tearDown(self):
        self.repo.cleanup()

    def test_nothing_to_show_prints_nothing(self):
        self.assertEqual(status(self.repo.main, "--plain"), (0, ""))

    def test_outside_a_repository_prints_nothing(self):
        self.assertEqual(status(self.repo.root, "--plain"), (0, ""))

    def test_the_bound_item_with_its_title(self):
        mark(self.repo.worktree, SOURCE="linear", ID="ENG-1", TITLE="Fix: the colon case", BRANCH="wt")
        self.assertEqual(status(self.repo.worktree, "--plain"), (0, "◆ ENG-1 Fix: the colon case"))

    def test_tracker_text_is_cleaned_and_clipped(self):
        mark(self.repo.worktree, SOURCE="linear", ID="ENG-1",
             TITLE="Evil \x1b[31mred‮ title that goes on", BRANCH="wt")
        _, out = status(self.repo.worktree, "--plain", "--title-max", "14")
        self.assertEqual(out, "◆ ENG-1 Evil [31mred…")

    def test_a_marker_for_another_branch_or_without_id_is_flagged(self):
        mark(self.repo.worktree, SOURCE="linear", ID="ENG-1", BRANCH="elsewhere")
        self.assertEqual(status(self.repo.worktree, "--plain")[1], "◆ ENG-1 @elsewhere")
        mark(self.repo.worktree, SOURCE="linear", BRANCH="wt")
        self.assertEqual(status(self.repo.worktree, "--plain")[1], "◆ ?")

    def test_colour_by_default(self):
        mark(self.repo.worktree, SOURCE="linear", ID="ENG-1", BRANCH="elsewhere")
        self.assertIn("\033[31m", status(self.repo.worktree)[1])

    def test_every_control_and_format_class_becomes_a_space(self):
        # One character per class the filter names: C1 (CSI), soft hyphen,
        # Arabic letter mark, Mongolian vowel separator, zero-width space,
        # line separator, word joiner, isolate, BOM, interlinear annotation,
        # a language tag, DEL, and a tab.
        evil = "\u009b\u00ad\u061c\u180e\u200b\u2028\u2060\u2066\ufeff\ufff9\U000E0001\x7f\t"
        mark(self.repo.worktree, SOURCE="linear", ID="ENG-1", TITLE="a" + "b".join(evil) + "z", BRANCH="wt")
        _, out = status(self.repo.worktree, "--plain", "--title-max", "99")
        self.assertEqual(out, "◆ ENG-1 a " + " ".join(["b"] * (len(evil) - 1)) + " z")

    def test_title_max_zero_leaves_the_title_out(self):
        mark(self.repo.worktree, SOURCE="linear", ID="ENG-1", TITLE="Hello", BRANCH="wt")
        self.assertEqual(status(self.repo.worktree, "--plain", "--title-max", "0")[1], "◆ ENG-1")

    def test_dir_names_the_tree(self):
        mark(self.repo.worktree, SOURCE="linear", ID="ENG-1", TITLE="Hi", BRANCH="wt")
        self.assertEqual(status(self.repo.root, "--plain", "--dir", self.repo.worktree), (0, "◆ ENG-1 Hi"))

    @unittest.skipUnless(shutil.which("dash"), "dash not installed")
    def test_a_trailing_option_without_its_value_still_exits_0(self):
        for flag in ("--dir", "--title-max"):
            out = subprocess.run(["dash", WORK_STATUS, "--plain", flag], cwd=self.repo.main,
                                 capture_output=True, text=True, env=support.env())
            self.assertEqual((out.returncode, out.stderr), (0, ""), flag)

    def test_a_main_checkout_lists_the_trees_holding_work(self):
        self.repo.write(self.repo.worktree, "new.txt", "x\n")
        mark(self.repo.worktree, SOURCE="linear", ID="ENG-5", BRANCH="wt")
        self.assertEqual(status(self.repo.main, "--plain")[1], "⇡ ENG-5")
        self.assertEqual(status(self.repo.worktree, "--plain")[1], "◆ ENG-5")

    def test_trees_beyond_three_are_counted_and_unmarked_ones_go_by_name(self):
        for name in ("b", "c", "d"):
            self.repo.write(add_tree(self.repo, name), "new.txt", "x\n")
        self.repo.write(self.repo.worktree, "new.txt", "x\n")
        out = status(self.repo.main, "--plain")[1]
        self.assertEqual(out, "⇡ b c d +1")

    def test_held_and_unpublished_trees(self):
        origin = os.path.join(self.repo.root, "origin.git")
        git(self.repo.root, "init", "-q", "--bare", origin)
        git(self.repo.main, "remote", "add", "origin", origin)
        git(self.repo.main, "push", "-q", "origin", "main")
        self.repo.write(self.repo.worktree, "new.txt", "x\n")
        git(self.repo.worktree, "add", "new.txt")
        git(self.repo.worktree, "commit", "-q", "-m", "B")
        git(self.repo.main, "worktree", "lock", "--reason", "x", self.repo.worktree)
        self.assertEqual(status(self.repo.main, "--plain")[1], "⇡ wt*")
        self.assertIn("\033[2mwt\033[0m", status(self.repo.main)[1])

    def test_a_bound_main_checkout_shows_both_segments(self):
        mark(self.repo.main, SOURCE="linear", ID="ENG-9", BRANCH="main")
        self.repo.write(self.repo.worktree, "new.txt", "x\n")
        self.assertEqual(status(self.repo.main, "--plain")[1], "◆ ENG-9  ⇡ wt")


class PointerTest(unittest.TestCase):
    def setUp(self):
        self.repo = support.Repo()
        if os.path.exists(support.BIN_POINTER):
            os.remove(support.BIN_POINTER)

    def tearDown(self):
        self.repo.cleanup()

    def test_session_start_records_the_plugins_bin(self):
        hook("session_start.py", {"cwd": self.repo.main, "hook_event_name": "SessionStart"})
        with open(support.BIN_POINTER, encoding="utf-8") as f:
            self.assertEqual(f.read(), os.path.join(support.PLUGIN, "bin") + "\n")

    def test_a_failed_write_leaves_no_temp_file(self):
        os.makedirs(support.BIN_POINTER)  # a directory where the file goes
        try:
            hook("session_start.py", {"cwd": self.repo.main, "hook_event_name": "SessionStart"})
            left = [n for n in os.listdir(os.path.dirname(support.BIN_POINTER)) if n.endswith(".tmp")]
            self.assertEqual(left, [])
        finally:
            os.rmdir(support.BIN_POINTER)

    def test_a_stale_pointer_is_replaced(self):
        with open(support.BIN_POINTER, "w", encoding="utf-8") as f:
            f.write("/old/version/bin\n")
        hook("session_start.py", {"cwd": self.repo.main, "hook_event_name": "SessionStart"})
        with open(support.BIN_POINTER, encoding="utf-8") as f:
            self.assertEqual(f.read(), os.path.join(support.PLUGIN, "bin") + "\n")


if __name__ == "__main__":
    unittest.main()
