"""workitem.marker: reading the task markers task-marker writes."""

import os
import tempfile
import unittest
from unittest import mock

import support
from workitem import marker


class ParseTest(unittest.TestCase):
    def test_lines_split_on_newline_alone(self):
        for sep in ("\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"):
            fields = marker.parse(f"ID: 1\nTITLE: Fix x{sep}MAIN_TREE: /evil{sep}ID: 9\n")
            self.assertEqual(fields["ID"], "1", repr(sep))
            self.assertNotIn("MAIN_TREE", fields, repr(sep))

    def test_a_carriage_return_ending_a_line_is_dropped(self):
        self.assertEqual(marker.parse("ID: 1\r\nTITLE: T\r\n"), {"ID": "1", "TITLE": "T"})


class ReadTest(unittest.TestCase):
    def test_a_lone_carriage_return_is_no_line_break(self):
        with tempfile.TemporaryDirectory() as git_dir:
            with open(os.path.join(git_dir, "task.txt"), "w", encoding="utf-8", newline="") as f:
                f.write("ID: 1\nTITLE: Fix x\rID: 9\r\n")
            fields = marker.in_git_dir(git_dir)
        self.assertEqual(fields["ID"], "1")
        self.assertEqual(fields["TITLE"], "Fix x\rID: 9")


class AllTreesTest(unittest.TestCase):
    def test_a_linked_trees_file_cannot_name_its_tree(self):
        repo = support.Repo(worktree=True)
        try:
            repo.mark(repo.worktree, "A-1")
            path = os.path.join(support.git(repo.worktree, "rev-parse", "--absolute-git-dir"), "task.txt")
            with open(path, "a", encoding="utf-8") as f:
                f.write("MAIN_TREE: /evil\nGIT_DIR: /evil\n")
            with mock.patch.dict(os.environ, support.env(), clear=True):
                (entry,) = marker.all_trees(repo.main)
                where = marker.tree_of(entry)
        finally:
            repo.cleanup()
        self.assertNotIn(marker.MAIN_TREE, entry)
        self.assertNotEqual(entry["GIT_DIR"], "/evil")
        self.assertNotEqual(where, "/evil")


if __name__ == "__main__":
    unittest.main()
