"""The CLI's contract: exit codes and error bodies, independent of a backend."""

import json
import unittest

import support
from support import cli
from workitem import errors


class CliTest(unittest.TestCase):
    def setUp(self):
        self.repo = support.Repo()

    def tearDown(self):
        self.repo.cleanup()

    def test_no_config(self):
        code, body = cli(self.repo.main, "list")
        self.assertEqual(code, errors.USAGE)
        self.assertEqual(body["error"], "usage")
        self.assertIn("work-item-source.json", body["message"])

    def test_validate(self):
        self.assertEqual(cli(self.repo.main, "config", "validate")[0], errors.USAGE)
        self.repo.write(self.repo.main, ".claude/work-item-source.json", json.dumps({"version": 1, "backend": "todo"}))
        self.assertEqual(cli(self.repo.main, "config", "validate"), (0, {"valid": True, "path": ".claude/work-item-source.json"}))
        self.repo.write(self.repo.main, ".claude/work-item-source.json", json.dumps({"version": 1, "backend": "linear"}))
        code, body = cli(self.repo.main, "config", "validate")
        self.assertEqual(code, errors.USAGE)
        self.assertIn("linear: required", body["message"])

    def test_config_show_fills_defaults(self):
        self.repo.configure("todo")
        _, body = cli(self.repo.main, "config", "show")
        self.assertEqual(body["todo"], {"path": "TODO.md", "prefix": "T"})
        self.assertEqual(body["method"]["timebox_days"], 7)

    def test_planned_backend_is_unsupported(self):
        self.repo.write(self.repo.main, ".claude/work-item-source.json", json.dumps({
            "version": 1, "backend": "backlog"}))
        code, body = cli(self.repo.main, "list")
        self.assertEqual(code, errors.UNSUPPORTED)
        self.assertIn("planned", body["instead"])

    def test_bad_arguments(self):
        self.repo.configure("todo")
        self.assertEqual(cli(self.repo.main, "list", "--state", "doing")[0], errors.USAGE)
        self.assertEqual(cli(self.repo.main, "move", "T-1", "finished")[0], errors.USAGE)
        self.assertEqual(cli(self.repo.main, "frobnicate")[0], errors.USAGE)

    def test_runs_from_a_subdirectory_and_with_tree(self):
        self.repo.configure("todo")
        self.repo.write(self.repo.main, "src/x.txt", "")
        cli(self.repo.main, "create", "--title", "From the root")
        _, items = cli(self.repo.main + "/src", "list")
        self.assertEqual([i["id"] for i in items], ["T-1"])
        _, items = cli(self.repo.root, "--tree", self.repo.main, "list")
        self.assertEqual([i["id"] for i in items], ["T-1"])

    def test_text_format(self):
        self.repo.configure("todo")
        cli(self.repo.main, "create", "--title", "Readable")
        _, text = cli(self.repo.main, "--format", "text", "list")
        self.assertEqual(text.strip(), "T-1  [backlog]  Readable")

    def test_read_back_mismatch_exit_code(self):
        from workitem import config
        from workitem.backends.files import FilesBackend
        from workitem.errors import ReadBackMismatch

        self.repo.configure("files")
        cli(self.repo.main, "project", "create", "--name", "P", "--status", "now")
        cli(self.repo.main, "create", "--title", "x", "--project", "p")

        class Stuck(FilesBackend):
            def set_state(self, item_id, state):
                pass  # a move that silently does nothing

        backend = Stuck(config.load(self.repo.main))
        with self.assertRaises(ReadBackMismatch) as raised:
            backend.move("W-1", "todo")
        self.assertEqual(raised.exception.code, errors.READ_BACK)

    def test_a_release_that_leaves_the_assignee_is_a_read_back_mismatch(self):
        from workitem import config
        from workitem.backends.files import FilesBackend
        from workitem.errors import ReadBackMismatch

        self.repo.configure("files")
        cli(self.repo.main, "project", "create", "--name", "P", "--status", "now")
        cli(self.repo.main, "create", "--title", "x", "--project", "p", "--state", "todo")
        cli(self.repo.main, "claim", "W-1")

        class Sticky(FilesBackend):
            def unassign(self, item_id):
                pass  # an unassign that silently does nothing

        backend = Sticky(config.load(self.repo.main))
        with self.assertRaises(ReadBackMismatch) as raised:
            backend.release("W-1")
        self.assertEqual(raised.exception.code, errors.READ_BACK)


if __name__ == "__main__":
    unittest.main()
