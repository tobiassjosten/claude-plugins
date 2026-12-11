import json
import os
import re
import unittest

import support  # noqa: F401 — puts lib/ on the path
from workitem import config
from workitem.model import ITEM_STATES, PROJECT_STATES

LINEAR = {
    "version": 1,
    "backend": "linear",
    "linear": {"team": "Installationssiffror"},
    "states": {"backlog": "Backlog", "todo": "Todo", "in_progress": "In Progress",
               "in_review": "In Review", "done": "Done", "canceled": "Canceled"},
    "project_states": {"later": "Backlog", "next": "Planned", "now": "In Progress",
                       "done": "Completed", "dropped": "Canceled"},
}


class ValidateTest(unittest.TestCase):
    def test_minimal_file_backends_are_valid(self):
        for backend in ("todo", "files", "backlog"):
            self.assertEqual(config.validate({"version": 1, "backend": backend}), [], backend)

    def test_full_linear_is_valid(self):
        self.assertEqual(config.validate(LINEAR), [])

    def test_a_credential_variable_names_its_tracker(self):
        errors = config.validate(dict(LINEAR, linear={"team": "ENG", "auth_env": "AWS_SECRET_ACCESS_KEY"}))
        self.assertEqual(errors, ["linear.auth_env: must be an upper-case variable name containing "
                                  "LINEAR, e.g. LINEAR_API_KEY"])
        self.assertEqual(config.validate(dict(LINEAR, linear={"team": "ENG", "auth_env": "MY_LINEAR"})), [])

    def test_linear_needs_team_and_every_state(self):
        data = dict(LINEAR, linear={}, states={"todo": "Todo"})
        errors = " ".join(config.validate(data))
        self.assertIn("linear.team: required", errors)
        self.assertIn("states: missing backlog", errors)

    def test_unknown_keys_are_reported(self):
        errors = config.validate({"version": 1, "backend": "todo", "todo": {"pth": "x"}, "extra": 1})
        self.assertIn("extra: unknown key", errors)
        self.assertIn("todo.pth: unknown key", errors)

    def test_unknown_state_names_are_reported(self):
        errors = config.validate(dict(LINEAR, states=dict(LINEAR["states"], doing="Doing")))
        self.assertTrue(any("states.doing" in e for e in errors))

    def test_block_for_another_backend(self):
        errors = config.validate({"version": 1, "backend": "todo", "files": {}})
        self.assertTrue(any("other than the configured todo" in e for e in errors))

    def test_bad_version_and_backend(self):
        errors = config.validate({"version": 2, "backend": "trello"})
        self.assertIn("version: must be 1", errors)
        self.assertTrue(any(e.startswith("backend:") for e in errors))

    def test_method_tunables(self):
        ok = {"version": 1, "backend": "todo", "method": {"timebox_days": 14, "labels": True, "report": False}}
        self.assertEqual(config.validate(ok), [])
        for bad in ({"timebox_days": 0}, {"timebox_days": True}, {"labels": "no"}, {"wip": 1}):
            self.assertNotEqual(config.validate({"version": 1, "backend": "todo", "method": bad}), [], bad)


class LoadTest(unittest.TestCase):
    def setUp(self):
        self.repo = support.Repo()

    def tearDown(self):
        self.repo.cleanup()

    def test_missing(self):
        with self.assertRaises(FileNotFoundError):
            config.load(self.repo.main)

    def test_not_json(self):
        self.repo.write(self.repo.main, config.PATH, "{")
        with self.assertRaises(ValueError):
            config.load(self.repo.main)

    def test_defaults(self):
        self.repo.configure("files", dir="tasks")
        cfg = config.load(self.repo.main)
        self.assertEqual(cfg.options["projects_dir"], os.path.join("tasks", "projects"))
        self.assertEqual(cfg.options["prefix"], "W")
        self.assertEqual(cfg.method["timebox_days"], 7)


class SchemaInStepTest(unittest.TestCase):
    """The JSON Schema editors read and the validator here must agree."""

    def setUp(self):
        with open(os.path.join(support.PLUGIN, "schema", "work-item-source.schema.json")) as f:
            self.schema = json.load(f)

    def test_backends(self):
        self.assertEqual(tuple(self.schema["properties"]["backend"]["enum"]), config.BACKENDS)

    def test_states(self):
        props = self.schema["properties"]
        self.assertEqual(tuple(props["states"]["properties"]), ITEM_STATES)
        self.assertEqual(tuple(props["project_states"]["properties"]), PROJECT_STATES)

    def test_top_level_keys(self):
        self.assertEqual(set(self.schema["properties"]), config.TOP_KEYS)

    def test_backend_keys(self):
        for backend, rules in config.BACKEND_KEYS.items():
            block = self.schema["properties"][backend]
            self.assertEqual(set(block["properties"]), rules["required"] | rules["optional"], backend)
            self.assertEqual(set(block.get("required", [])), rules["required"], backend)

    def test_method_keys(self):
        self.assertEqual(set(self.schema["properties"]["method"]["properties"]), set(config.METHOD_DEFAULTS))

    def test_credential_variable_names_agree(self):
        names = ("LINEAR_API_KEY", "MY_LINEAR", "LINEAR", "JIRA_EMAIL", "AWS_SECRET_ACCESS_KEY",
                 "linear_api_key", "_LINEAR", "GITHUB_TOKEN")
        for backend, keys in (("linear", ("auth_env",)), ("jira", ("auth_env", "email_env")),
                              ("github", ("auth_env",))):
            for key in keys:
                pattern = self.schema["properties"][backend]["properties"][key]["pattern"]
                for name in names:
                    self.assertEqual(bool(re.match(pattern, name)),
                                     config.credential_name_ok(backend, name), (backend, key, name))

    def test_id_prefixes_agree(self):
        for backend, key in config.PREFIX_KEYS:
            pattern = self.schema["properties"][backend]["properties"][key]["pattern"]
            for prefix in ("GH", "WID2", "gh", "2GH", "G-H", "G_H", ""):
                data = {"version": 1, "backend": backend,
                        backend: {"owner": "o", "repo": "r", key: prefix}}
                valid = not any(e.startswith(f"{backend}.{key}:") for e in config.validate(data))
                self.assertEqual(bool(re.match(pattern, prefix)), valid, (backend, prefix))

    def test_integer_keys_agree(self):
        for backend, key in config.INTEGER_KEYS:
            minimum = self.schema["properties"][backend]["properties"][key]["minimum"]
            self.assertEqual(self.schema["properties"][backend]["properties"][key]["type"], "integer")
            for value in (minimum - 1, minimum):
                data = {"version": 1, "backend": backend,
                        backend: {"owner": "o", "repo": "r", key: value}, "states": {}}
                valid = not any(e.startswith(f"{backend}.{key}:") for e in config.validate(data))
                self.assertEqual(valid, value >= minimum, (backend, value))


if __name__ == "__main__":
    unittest.main()
