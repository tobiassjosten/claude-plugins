"""The plugin's files name each other by path, and those paths were rewritten
from the dotfiles layout this plugin was ported from. These checks catch what
such a rewrite leaves behind: a path into ~/.claude, a script called by its old
`.sh` name, a reviewer spawned by the unscoped agent name, or a path to
nothing."""

import os
import re
import unittest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The rounds log stays in ~/.claude, shared with the dotfiles copy while both
# exist; it is the one deliberate ~/.claude path.
ROUNDS_LOG = "/.claude/review-rounds.log"
HOME_CLAUDE = re.compile(r"(~|\$HOME|\$\{HOME\})/\.claude")
# A path the files name, up to a placeholder such as <lens>: a placeholder
# path is checked as far as its directory.
PATH_CHARS = r"[\w./-]+"


def sources():
    """(path relative to the plugin, text) for every file the plugin ships
    except its tests, which name the scripts in ways of their own."""
    for top in ("agents", "bin", "policy", "skills"):
        for root, _, files in os.walk(os.path.join(PLUGIN, top)):
            for name in files:
                path = os.path.join(root, name)
                with open(path, encoding="utf-8") as f:
                    yield os.path.relpath(path, PLUGIN), f.read()


def exists(base, found):
    return os.path.exists(os.path.join(base, found.rstrip(".")))


class PathsTest(unittest.TestCase):
    def test_nothing_points_into_the_old_layout(self):
        for rel, text in sources():
            for line in text.splitlines():
                rest = line.replace(ROUNDS_LOG, "")
                self.assertIsNone(HOME_CLAUDE.search(rest), f"{rel}: {line.strip()}")
            self.assertIsNone(re.search(r"\breview-(diff|state)\.sh\b", text), rel)

    def test_every_named_plugin_path_exists(self):
        for rel, text in sources():
            for found in re.findall(r"\$\{CLAUDE_PLUGIN_ROOT\}/(" + PATH_CHARS + ")", text):
                self.assertTrue(exists(PLUGIN, found), f"{rel}: {found}")
            skill_dir = os.path.dirname(os.path.join(PLUGIN, rel))
            for found in re.findall(r"\$\{CLAUDE_SKILL_DIR\}/(" + PATH_CHARS + ")", text):
                self.assertTrue(exists(skill_dir, found), f"{rel}: {found}")

    def test_every_backticked_cross_reference_exists(self):
        # The policy and skills name each other as `fanout/SKILL.md` (under
        # skills/) and `policy/core.md` (under the plugin root).
        for rel, text in sources():
            for found in re.findall(r"`(\w+/SKILL\.md)`", text):
                self.assertTrue(exists(os.path.join(PLUGIN, "skills"), found), f"{rel}: {found}")
            for found in re.findall(r"`(policy/" + PATH_CHARS + ")`", text):
                self.assertTrue(exists(PLUGIN, found), f"{rel}: {found}")

    def test_the_scripts_are_executable(self):
        for name in ("review-diff", "review-state"):
            self.assertTrue(os.access(os.path.join(PLUGIN, "bin", name), os.X_OK), name)
        self.assertTrue(os.access(os.path.join(PLUGIN, "skills", "pr", "gh-pr.sh"), os.X_OK))

    def test_reviewers_are_spawned_by_the_plugins_agent(self):
        spawns = 0
        for rel, text in sources():
            for kind in re.findall(r'subagent_type: "([^"]+)"', text):
                self.assertEqual(kind, "review:code-reviewer", rel)
                spawns += 1
            for line in text.splitlines():
                if re.search(r"\bspawn", line) and re.search(r"(?<![\w:])code-reviewer", line):
                    self.assertIn("review:code-reviewer", line, f"{rel}: {line.strip()[:120]}")
        self.assertGreaterEqual(spawns, 2, "the fan-out and the verifier both name the agent")


if __name__ == "__main__":
    unittest.main()
