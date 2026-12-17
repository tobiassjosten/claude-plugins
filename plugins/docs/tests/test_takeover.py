"""bin/docs-takeover, which finds an earlier documentation setup and carries
out the parts of its takeover the user approves."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
TAKEOVER = PLUGIN / "bin/docs-takeover"
INIT = PLUGIN / "skills/init/SKILL.md"

# A made-up predecessor: a plugin with its own approach skill and marketplace.
PLUGIN_POINTER = (
    "This repository follows an older standard. Use the `olddocs:approach` "
    "skill whenever you write documentation. "
    "[`docs/approach.md`](docs/approach.md) summarises it."
)
# A CLAUDE.md shaped like one that imports the standard's summary.
IMPORTED = (
    "# CLAUDE.md\n\n"
    "Instructions for this codebase.\n\n"
    "@README.md describes the project.\n\n"
    "@docs/approach.md describes how to work in this codebase.\n\n"
    "## Build / test / run\n\n"
    "make test\n"
)
OLD_SETTINGS = {
    "permissions": {"allow": ["Bash(make:*)"]},
    "statusLine": {"type": "command", "command": "echo Sjösten"},
    "extraKnownMarketplaces": {
        "example": {"source": {"source": "github", "repo": "example/plugins"}},
    },
    "enabledPlugins": {"olddocs@example": True},
}


# Git without the user's own configuration, which may sign every commit.
GIT_ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, env=GIT_ENV, check=True,
                          capture_output=True, text=True).stdout


class TakeoverTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "repo")
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.root)
        os.makedirs(self.home)
        git(self.root, "init", "-q")
        git(self.root, "config", "user.email", "test@example.com")
        git(self.root, "config", "user.name", "Test")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def put(self, rel, content):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if not isinstance(content, str):
            content = json.dumps(content, indent=2) + "\n"
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)

    def get(self, rel):
        with open(os.path.join(self.root, rel), encoding="utf-8") as f:
            return f.read()

    def commit(self):
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "fixture")

    def status(self):
        return git(self.root, "status", "--porcelain", "--untracked-files=all")

    def run_takeover(self, *args):
        env = dict(os.environ, HOME=self.home)
        return subprocess.run([str(TAKEOVER), *args], cwd=self.root, env=env,
                              capture_output=True, text=True)

    def detect(self):
        out = self.run_takeover("detect")
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def apply(self, *ids):
        out = self.run_takeover("apply", *ids)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)["applied"]

    def ids(self):
        return [p["id"] for p in self.detect()["proposals"]]

    def plugin_setup(self):
        self.put("docs/INDEX.md", "# Docs\n\n- [approach](approach.md)\n")
        self.put("docs/approach.md", "# Approach\n\nA summary.\n")
        self.put("CLAUDE.md", "# Project\n\nIntro.\n\n## Documentation\n\n"
                 + PLUGIN_POINTER + "\n\nKeep pages short.\n")
        self.put(".claude/settings.json", OLD_SETTINGS)
        self.commit()

    def own_pointer(self):
        skill = INIT.read_text()
        return re.search(r"```markdown\n(.*?)\n```", skill, re.DOTALL).group(1)

    def test_the_helper_adds_the_skills_pointer(self):
        self.put("CLAUDE.md", PLUGIN_POINTER + "\n")
        self.commit()
        self.apply("replace-pointer")
        self.assertEqual(self.get("CLAUDE.md"), self.own_pointer() + "\n")

    def test_a_plugin_pointer_is_taken_over(self):
        self.plugin_setup()
        self.assertEqual(self.ids(), [
            "remove-approach", "replace-pointer",
            "remove-plugin:olddocs@example", "remove-marketplace:example"])
        pointer = self.detect()["proposals"][1]
        self.assertEqual(pointer["text"], PLUGIN_POINTER)
        self.assertIn("Replace", pointer["description"])
        self.apply(*self.ids())
        self.assertFalse(os.path.exists(os.path.join(self.root, "docs/approach.md")))
        self.assertEqual(self.get("CLAUDE.md"),
                         "# Project\n\nIntro.\n\n## Documentation\n\n"
                         + self.own_pointer() + "\n\nKeep pages short.\n")
        self.assertEqual(self.get(".claude/settings.json"), json.dumps({
            "permissions": {"allow": ["Bash(make:*)"]},
            "statusLine": {"type": "command", "command": "echo Sjösten"},
            "extraKnownMarketplaces": {},
            "enabledPlugins": {}}, indent=2, ensure_ascii=False) + "\n")
        self.assertEqual(self.ids(), [])

    def test_an_import_pointer_is_taken_over(self):
        self.put("docs/approach.md", "# Approach\n")
        self.put("CLAUDE.md", IMPORTED)
        self.commit()
        self.assertEqual(self.ids(), ["remove-approach", "replace-pointer"])
        self.apply("replace-pointer")
        self.assertEqual(self.get("CLAUDE.md"), IMPORTED.replace(
            "@docs/approach.md describes how to work in this codebase.",
            self.own_pointer()))
        self.assertEqual(self.ids(), ["remove-approach"])

    def test_a_docs_setup_gets_no_proposal(self):
        self.put("docs/INDEX.md", "# Docs\n")
        self.put("CLAUDE.md", "## Documentation\n\n" + self.own_pointer() + "\n")
        self.put(".claude/settings.json", {
            "enabledPlugins": {"docs@tobiassjosten": True}})
        self.commit()
        self.assertEqual(self.detect(), {"proposals": [], "reports": []})

    def test_an_old_pointer_beside_the_own_one_is_only_removed(self):
        self.put("CLAUDE.md", self.own_pointer() + "\n\n" + PLUGIN_POINTER
                 + "\n\nMore.\n")
        self.commit()
        pointer = self.detect()["proposals"][0]
        self.assertEqual(pointer["text"], PLUGIN_POINTER)
        self.assertIn("Remove", pointer["description"])
        self.apply("replace-pointer")
        self.assertEqual(self.get("CLAUDE.md"), self.own_pointer() + "\n\nMore.\n")

    def assert_rewritten(self, before, text, after):
        """A CLAUDE.md holding before gets a pointer proposal quoting text,
        and becomes after once it is applied; OWN in either stands for this
        plugin's pointer."""
        self.put("CLAUDE.md", before.replace("OWN", self.own_pointer()))
        self.commit()
        self.assertEqual(self.detect()["proposals"][0]["text"], text)
        self.apply("replace-pointer")
        self.assertEqual(self.get("CLAUDE.md"), after.replace("OWN", self.own_pointer()))

    def test_a_heading_above_the_pointer_stays(self):
        self.assert_rewritten(
            "# P\n\n## Documentation\nUse the `olddocs:approach` skill.\n",
            "Use the `olddocs:approach` skill.",
            "# P\n\n## Documentation\n\nOWN\n")

    def test_imports_beside_the_pointer_stay(self):
        self.assert_rewritten(
            "# P\n\n@README.md\n@docs/approach.md\n@docs/other.md\n\nEnd.\n",
            "@docs/approach.md",
            "# P\n\n@README.md\n@docs/other.md\n\nOWN\n\nEnd.\n")

    def test_list_items_beside_the_pointer_stay(self):
        self.assert_rewritten(
            "## Rules\n- Use the `olddocs:approach` skill\n  for docs.\n"
            "- Run make test.\n",
            "- Use the `olddocs:approach` skill\n  for docs.",
            "## Rules\n- Run make test.\n\nOWN\n")

    def test_every_pointer_goes_and_the_last_byte_is_kept(self):
        self.assert_rewritten(
            "Intro.\n\n" + PLUGIN_POINTER + "\n\nMiddle.\n\n@docs/approach.md",
            PLUGIN_POINTER + "\n\n@docs/approach.md",
            "Intro.\n\nOWN\n\nMiddle.")

    def test_neighbouring_pointers_at_the_end_go_with_their_blank_lines(self):
        self.assert_rewritten(
            "OWN\n\n" + PLUGIN_POINTER + "\n\n@docs/approach.md\n",
            PLUGIN_POINTER + "\n\n@docs/approach.md",
            "OWN\n")

    def test_an_import_may_start_with_a_dot(self):
        self.assert_rewritten("@./docs/approach.md\n", "@./docs/approach.md", "OWN\n")

    def test_an_import_in_dot_claude_is_relative_to_it(self):
        self.put(".claude/CLAUDE.md", "@../docs/approach.md\n")
        self.commit()
        self.assertEqual(self.ids(), ["replace-pointer"])
        self.apply("replace-pointer")
        self.assertEqual(self.get(".claude/CLAUDE.md"),
                         self.own_pointer().replace("](docs/INDEX.md)",
                                                    "](../docs/INDEX.md)") + "\n")

    def test_a_pointer_in_a_code_fence_is_not_one(self):
        self.put("CLAUDE.md", "```markdown\n" + PLUGIN_POINTER + "\n```\n")
        self.commit()
        self.assertEqual(self.ids(), [])

    def test_a_claude_md_in_dot_claude_links_up(self):
        self.put(".claude/CLAUDE.md", PLUGIN_POINTER + "\n")
        self.commit()
        self.apply("replace-pointer")
        self.assertEqual(self.get(".claude/CLAUDE.md"),
                         self.own_pointer().replace("](docs/INDEX.md)",
                                                    "](../docs/INDEX.md)") + "\n")

    def test_outstanding_work_is_reported_and_left(self):
        self.plugin_setup()
        self.put("docs/plan/1-migrate.md", "# Migrate\n")
        self.put("docs/INDEX.md", "# Docs\n\n## Temporary\n\n"
                 "- [Migrate](plan/1-migrate.md) — the move to v2\n\n## Other\n")
        self.commit()
        reports = self.detect()["reports"]
        self.assertEqual([(r["kind"], r["path"]) for r in reports], [
            ("outstanding-work", "docs/plan/"),
            ("outstanding-work", "docs/INDEX.md")])
        self.assertEqual(reports[0]["entries"], ["docs/plan/1-migrate.md"])
        self.assertEqual(reports[1]["entries"],
                         ["- [Migrate](plan/1-migrate.md) — the move to v2"])
        self.apply(*self.ids())
        self.assertNotIn("docs/plan", self.status())
        self.assertNotIn("docs/INDEX.md", self.status())

    def test_a_marketplace_another_plugin_uses_is_kept(self):
        settings = json.loads(json.dumps(OLD_SETTINGS))
        settings["enabledPlugins"]["other@example"] = True
        self.put("CLAUDE.md", PLUGIN_POINTER + "\n")
        self.put(".claude/settings.json", settings)
        self.commit()
        found = self.detect()
        self.assertEqual([p["id"] for p in found["proposals"]],
                         ["replace-pointer", "remove-plugin:olddocs@example"])
        self.assertEqual([r["kind"] for r in found["reports"]], ["marketplace-kept"])
        self.assertIn("other@example", found["reports"][0]["detail"])
        self.apply("remove-plugin:olddocs@example")
        after = json.loads(self.get(".claude/settings.json"))
        self.assertIn("example", after["extraKnownMarketplaces"])
        self.assertEqual(after["enabledPlugins"], {"other@example": True})

    def test_a_marketplace_a_local_plugin_uses_is_kept(self):
        self.put("CLAUDE.md", PLUGIN_POINTER + "\n")
        self.put(".claude/settings.json", OLD_SETTINGS)
        self.put(".claude/settings.local.json",
                 {"enabledPlugins": {"other@example": True}})
        self.commit()
        found = self.detect()
        self.assertNotIn("remove-marketplace:example",
                         [p["id"] for p in found["proposals"]])
        self.assertEqual([r["detail"] for r in found["reports"]], [
            "The example marketplace stays: other@example in "
            ".claude/settings.local.json still uses it."])

    def test_this_plugins_marketplace_is_never_proposed(self):
        settings = {"extraKnownMarketplaces": {"tobiassjosten": {}},
                    "enabledPlugins": {"olddocs@tobiassjosten": True}}
        self.put("CLAUDE.md", PLUGIN_POINTER + "\n")
        self.put(".claude/settings.json", settings)
        self.commit()
        found = self.detect()
        self.assertEqual([p["id"] for p in found["proposals"]],
                         ["replace-pointer", "remove-plugin:olddocs@tobiassjosten"])
        self.assertEqual([r["kind"] for r in found["reports"]], ["marketplace-kept"])

    def test_an_undeclared_marketplace_is_not_proposed(self):
        self.put("CLAUDE.md", PLUGIN_POINTER + "\n")
        self.put(".claude/settings.json", {"enabledPlugins": {"olddocs@example": True}})
        self.commit()
        self.assertEqual(self.ids(), ["replace-pointer", "remove-plugin:olddocs@example"])

    def test_a_disabled_plugin_does_not_keep_the_marketplace(self):
        settings = json.loads(json.dumps(OLD_SETTINGS))
        settings["enabledPlugins"]["other@example"] = False
        self.put("CLAUDE.md", PLUGIN_POINTER + "\n")
        self.put(".claude/settings.json", settings)
        self.commit()
        self.assertIn("remove-marketplace:example", self.ids())

    def test_declining_every_proposal_changes_nothing(self):
        self.plugin_setup()
        self.assertTrue(self.ids())
        self.assertEqual(self.apply(), [])
        self.assertEqual(self.status(), "")

    def test_an_id_not_proposed_is_refused_whole(self):
        self.plugin_setup()
        out = self.run_takeover("apply", "remove-approach", "remove-plugin:x@y")
        self.assertEqual(out.returncode, 2)
        self.assertIn("remove-plugin:x@y", out.stderr)
        self.assertEqual(self.status(), "")

    def test_a_marketplace_needs_its_plugins_removal(self):
        self.plugin_setup()
        out = self.run_takeover("apply", "remove-marketplace:example")
        self.assertEqual(out.returncode, 2)
        self.assertIn("olddocs@example", out.stderr)
        self.assertEqual(self.status(), "")

    def test_other_settings_are_reported_and_left(self):
        self.plugin_setup()
        self.put(".claude/settings.local.json",
                 {"enabledPlugins": {"olddocs@example": True}})
        os.makedirs(os.path.join(self.home, ".claude"))
        user = os.path.join(self.home, ".claude/settings.json")
        with open(user, "w", encoding="utf-8") as f:
            json.dump({"enabledPlugins": {"olddocs@example": True}}, f)
        reports = self.detect()["reports"]
        self.assertEqual([(r["kind"], r["path"]) for r in reports], [
            ("approach-link", "docs/INDEX.md"),
            ("other-settings", ".claude/settings.local.json"),
            ("other-settings", "~/.claude/settings.json")])
        self.assertEqual(reports[0]["entries"], ["- [approach](approach.md)"])
        local = self.get(".claude/settings.local.json")
        self.apply(*self.ids())
        self.assertEqual(self.get(".claude/settings.local.json"), local)
        with open(user, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"enabledPlugins": {"olddocs@example": True}})

    def test_every_link_to_approach_md_is_reported(self):
        self.put("docs/approach.md", "# Approach\n")
        self.put("docs/INDEX.md", "- [a](approach.md)\n- [b](./approach.md#x)\n"
                 "- [c](other-approach.md)\n")
        self.commit()
        self.assertEqual(self.detect()["reports"][0]["entries"],
                         ["- [a](approach.md)", "- [b](./approach.md#x)"])

    def test_unparsable_settings_are_reported_not_proposed(self):
        self.put("CLAUDE.md", PLUGIN_POINTER + "\n")
        self.put(".claude/settings.json", "{ not json")
        self.commit()
        found = self.detect()
        self.assertEqual([p["id"] for p in found["proposals"]], ["replace-pointer"])
        self.assertEqual([r["kind"] for r in found["reports"]], ["unparsable-settings"])

    def test_an_opt_out_elsewhere_is_not_reported(self):
        self.put("CLAUDE.md", PLUGIN_POINTER + "\n")
        self.put(".claude/settings.local.json",
                 {"enabledPlugins": {"olddocs@example": False}})
        self.commit()
        self.assertEqual(self.detect()["reports"], [])

    def test_other_unparsable_or_odd_settings_are_reported(self):
        self.put("CLAUDE.md", PLUGIN_POINTER + "\n")
        self.put(".claude/settings.json", [])
        self.put(".claude/settings.local.json", "{ not json")
        self.commit()
        reports = self.detect()["reports"]
        self.assertEqual([(r["kind"], r["path"]) for r in reports], [
            ("unparsable-settings", ".claude/settings.json"),
            ("unparsable-settings", ".claude/settings.local.json")])
        self.assertEqual(reports[0]["detail"], "not a JSON object")

    def test_an_empty_plan_directory_is_reported(self):
        os.makedirs(os.path.join(self.root, "docs/plan"))
        self.assertEqual(self.detect()["reports"], [{
            "kind": "outstanding-work", "path": "docs/plan/",
            "detail": "An empty directory, left by an earlier standard for "
                      "outstanding work.",
            "entries": []}])

    def test_a_repeated_id_is_applied_once(self):
        self.plugin_setup()
        self.assertEqual(self.apply("remove-plugin:olddocs@example",
                                    "remove-plugin:olddocs@example"),
                         ["remove-plugin:olddocs@example"])

    def test_root_names_the_repository(self):
        self.plugin_setup()
        out = subprocess.run([str(TAKEOVER), "detect", "--root", self.root],
                             cwd=self.home, capture_output=True, text=True,
                             env=dict(os.environ, HOME=self.home))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(len(json.loads(out.stdout)["proposals"]), 4)

    def test_outside_a_repository_it_refuses(self):
        out = subprocess.run([str(TAKEOVER), "detect"], cwd=self.home,
                             capture_output=True, text=True,
                             env=dict(os.environ, HOME=self.home,
                                      GIT_CEILING_DIRECTORIES=self.tmp))
        self.assertEqual(out.returncode, 2)


if __name__ == "__main__":
    unittest.main()
