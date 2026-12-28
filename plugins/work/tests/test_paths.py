"""The plugin's files name each other by path, and many of those paths were
rewritten from the dotfiles layout the review and delivery skills were ported
from. These checks catch what such a rewrite leaves behind: a path into
~/.claude/skills, a script called by its old `.sh` name, a reviewer spawned by
the unscoped agent name, or a path to nothing."""

import os
import re
import unittest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Where the dotfiles kept the skills and agents this plugin now carries. Other
# ~/.claude paths (the user's settings, the shared rounds log) are deliberate.
HOME_CLAUDE = re.compile(r"(~|\$HOME|\$\{HOME\})/\.claude/(skills|agents)/")
BIN = ("review-diff", "review-state", "task-marker", "push-runs", "work-item", "work-status", "rebase-onto", "undeclared-ignored", "landing", "project-view", "session-transcript")
# The commands that were `.sh` scripts in the dotfiles layout.
OLD_SH = ("review-diff", "review-state", "task-marker", "push-runs")
# The skill names a round record may carry: review-state record refuses any
# other, and they are the names from before the plugin (/ship for /work:ship).
ROUND_BY = {"/polish", "/ship", "/review"}
# A path the files name, up to a placeholder such as <lens>: a placeholder
# path is checked as far as its directory.
PATH_CHARS = r"[\w./-]+"


def sources(tops=("agents", "bin", "docs", "hooks", "skills")):
    """(path relative to the plugin, text) for every file the plugin ships
    under `tops`: by default all but its tests, which name the scripts in ways
    of their own, and its Python library, which names no file paths."""
    for top in tops:
        for root, _, files in os.walk(os.path.join(PLUGIN, top)):
            for name in files:
                if name.endswith(".pyc") or (name.endswith(".json") and top != "hooks"):
                    continue
                path = os.path.join(root, name)
                with open(path, encoding="utf-8") as f:
                    yield os.path.relpath(path, PLUGIN), f.read()


def exists(base, found):
    return os.path.exists(os.path.join(base, found.rstrip(".")))


class PathsTest(unittest.TestCase):
    def test_nothing_points_into_the_old_layout(self):
        # lib/ too: its gate and hook messages tell the agent which command to
        # run.
        old_names = re.compile(r"\b(" + "|".join(OLD_SH) + r")\.sh\b")
        for rel, text in sources(("agents", "bin", "docs", "hooks", "lib", "skills")):
            for line in text.splitlines():
                self.assertIsNone(HOME_CLAUDE.search(line), f"{rel}: {line.strip()[:120]}")
                self.assertIsNone(old_names.search(line), f"{rel}: {line.strip()[:120]}")

    def test_every_named_plugin_path_exists(self):
        for rel, text in sources():
            for found in re.findall(r"\$\{CLAUDE_PLUGIN_ROOT\}/(" + PATH_CHARS + ")", text):
                self.assertTrue(exists(PLUGIN, found), f"{rel}: {found}")
            skill_dir = os.path.dirname(os.path.join(PLUGIN, rel))
            for found in re.findall(r"\$\{CLAUDE_SKILL_DIR\}/(" + PATH_CHARS + ")", text):
                self.assertTrue(exists(skill_dir, found), f"{rel}: {found}")

    def test_every_backticked_cross_reference_exists(self):
        # The docs and skills name each other as `fanout/SKILL.md` (under
        # skills/), `docs/review/core.md` (under the plugin root) and
        # `publish.md` (under docs/).
        for rel, text in sources():
            for found in re.findall(r"`(\w[\w-]*/SKILL\.md)`", text):
                self.assertTrue(exists(os.path.join(PLUGIN, "skills"), found), f"{rel}: {found}")
            for found in re.findall(r"`(docs/" + PATH_CHARS + ")`", text):
                self.assertTrue(exists(PLUGIN, found), f"{rel}: {found}")
            for found in re.findall(r"`((?:publish|rebase|workspace-tree|workspace-hooks|method|rules)\.md)`", text):
                self.assertTrue(exists(os.path.join(PLUGIN, "docs"), found), f"{rel}: {found}")

    def test_the_scripts_are_executable(self):
        for name in BIN:
            self.assertTrue(os.access(os.path.join(PLUGIN, "bin", name), os.X_OK), name)
        self.assertTrue(os.access(os.path.join(PLUGIN, "skills", "review-pr", "gh-pr.sh"), os.X_OK))

    def test_round_records_name_a_skill_review_state_accepts(self):
        found = 0
        for rel, text in sources():
            for value in re.findall(r"by=<?(/[\w:|/-]+)>?", text):
                for name in value.split("|"):
                    self.assertIn(name, ROUND_BY, f"{rel}: by={value}")
                    found += 1
        self.assertGreater(found, 0)
        with open(os.path.join(PLUGIN, "bin", "review-state"), encoding="utf-8") as f:
            self.assertIn("by=/(polish|ship|review) ", f.read())

    def test_round_record_template_matches_what_review_state_accepts(self):
        # The fanout skill's template and review-state's pattern are the two
        # sides of the record format: a field on one side only would have every
        # real round record refused.
        with open(os.path.join(PLUGIN, "skills", "fanout", "SKILL.md"), encoding="utf-8") as f:
            template = re.search(r"^- round: .*$", f.read(), re.M).group(0)
        with open(os.path.join(PLUGIN, "bin", "review-state"), encoding="utf-8") as f:
            pattern = re.search(r"'\^- round: .*\$'", f.read()).group(0)
        self.assertEqual(re.findall(r"([\w-]+)=<", template), re.findall(r"([\w-]+)=", pattern))

    def test_commit_gives_the_review_notes_line_fanout_defines(self):
        # /work:commit keeps its own copy of the line the other skills take
        # from the fanout skill; the two must read the same.
        def line(name):
            with open(os.path.join(PLUGIN, "skills", name, "SKILL.md"), encoding="utf-8") as f:
                return re.search(r"\*this change's review notes remain [^*]+\*", f.read()).group(0)
        self.assertEqual(line("commit"), line("fanout"))

    def test_skills_are_named_with_the_plugins_namespace(self):
        # A bare /forge or /next reaches the user skill of that name where the
        # dotfiles still carry one. Each span kept speaks of the skills from
        # before the plugin, or of the names round records still use; it is cut
        # from its line, so the rest of that paragraph is still checked.
        names = "|".join(os.listdir(os.path.join(PLUGIN, "skills")))
        bare = re.compile(r"(?:^|[` (\"*\[])/(" + names + r")\b(?![/-])")
        kept = re.compile("|".join((
            r"older(, pre-plugin)? `/next`",
            r"before 2026-10-09 it was `/commit`",
            r"An opt-in naming `/ship`, `/commit`,",
            r"`/commit` integrated before this procedure moved to `/ship`",
            r"`/review` for `/work:review`, `/polish` for `/work:polish`, `/ship` for `/work:ship`",
            r"Before this plugin they were the user's own [^;]*;",
        )))
        files = list(sources(("agents", "bin", "docs", "hooks", "lib", "skills")))
        with open(os.path.join(PLUGIN, "README.md"), encoding="utf-8") as f:
            files.append(("README.md", f.read()))
        for rel, text in files:
            for line in text.splitlines():
                if bare.search(kept.sub("", line)):
                    self.fail(f"{rel}: {line.strip()[:120]}")

    def test_every_spawned_agent_is_one_the_plugin_ships(self):
        # Claude Code registers a plugin agent under its frontmatter name, so
        # the file's name must agree with it. An unscoped spawn, quoted or in
        # prose, would reach the user's own agent of that name, or nothing at
        # all; and an agent nothing spawns is dead weight.
        agents = {}
        for name in os.listdir(os.path.join(PLUGIN, "agents")):
            with open(os.path.join(PLUGIN, "agents", name), encoding="utf-8") as f:
                declared = re.search(r"^name: (\S+)$", f.read(), re.M)
            self.assertIsNotNone(declared, name)
            self.assertEqual(name, declared.group(1) + ".md")
            agents[declared.group(1)] = 0
        for rel, text in sources():
            for kind in re.findall(r'subagent_type: "([^"]+)"', text):
                self.assertIn(kind.partition("work:")[2], agents, f"{rel}: {kind}")
                self.assertTrue(kind.startswith("work:"), f"{rel}: {kind}")
                agents[kind[len("work:"):]] += 1
            for line in text.splitlines():
                if not re.search(r"\bspawn", line, re.I):
                    continue
                for name in agents:
                    if re.search(r"(?<![\w:])" + name + r"\b", line):
                        self.assertIn("work:" + name, line, f"{rel}: {line.strip()[:120]}")
        for name, spawns in agents.items():
            self.assertGreater(spawns, 0, f"nothing spawns work:{name}")
        self.assertGreaterEqual(agents["code-reviewer"], 2, "the fan-out and the verifier both name it")

    def test_every_scoped_skill_name_is_a_skill(self):
        # A misspelt /work:grom sends the reader to a command that does not
        # exist. `planned` holds any name used ahead of its skill.
        planned = set()
        skills = set(os.listdir(os.path.join(PLUGIN, "skills"))) | planned
        files = list(sources(("agents", "bin", "docs", "hooks", "lib", "skills")))
        for readme in (os.path.join(PLUGIN, "README.md"), os.path.join(PLUGIN, "..", "..", "README.md")):
            with open(readme, encoding="utf-8") as f:
                files.append((os.path.relpath(readme, PLUGIN), f.read()))
        for rel, text in files:
            for name in re.findall(r"/work:([a-z][a-z-]*)", text):
                self.assertIn(name, skills, f"{rel}: /work:{name}")

if __name__ == "__main__":
    unittest.main()
