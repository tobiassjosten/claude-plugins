import os
import unittest
from unittest import mock

import support
from workitem import auth

NAME = "WORK_ITEM_TEST_KEY"


class LookupTest(unittest.TestCase):
    def setUp(self):
        self.repo = support.Repo(worktree=True)
        patcher = mock.patch.dict(os.environ, support.GIT_ENV)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop(NAME, None)

    def tearDown(self):
        self.repo.cleanup()

    def test_nothing_set(self):
        self.assertEqual(auth.lookup(NAME, self.repo.worktree), "")

    def test_environment_wins(self):
        self.repo.write(self.repo.worktree, ".env.local", f"{NAME}=from-file\n")
        with mock.patch.dict(os.environ, {NAME: " from-env "}):
            self.assertEqual(auth.lookup(NAME, self.repo.worktree), "from-env")

    def test_tree_env_file(self):
        self.repo.write(self.repo.worktree, ".env.local",
                        f"OTHER=1\nexport {NAME}=\"quoted\" # a comment\n")
        self.assertEqual(auth.lookup(NAME, self.repo.worktree), "quoted")

    def test_main_checkout_env_file_covers_a_worktree(self):
        self.repo.write(self.repo.main, ".env.local", f"{NAME}='main-key'\n")
        self.assertEqual(auth.lookup(NAME, self.repo.worktree), "main-key")

    def test_tree_file_before_main(self):
        self.repo.write(self.repo.main, ".env.local", f"{NAME}=main\n")
        self.repo.write(self.repo.worktree, ".env.local", f"{NAME}=tree\n")
        self.assertEqual(auth.lookup(NAME, self.repo.worktree), "tree")


if __name__ == "__main__":
    unittest.main()
