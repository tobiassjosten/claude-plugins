"""Keep /docs:init's templates in step with the skill that copies them."""

import json
import posixpath
import re
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
ROOT = PLUGIN.parent.parent
INIT = PLUGIN / "skills/init"
TEMPLATES = INIT / "templates"

# A row of the skill's File | Template table: the installed path and the
# template it is copied from.
INSTALL_ROW = re.compile(r"^\| `(docs/[^`]+)` \| `\$\{CLAUDE_SKILL_DIR\}/templates/([^`]+)` \|$",
                         re.MULTILINE)
LINK = re.compile(r"\]\(([^)]+)\)")


def install_table():
    """Map each installed path to the template the skill copies there."""
    return dict(INSTALL_ROW.findall((INIT / "SKILL.md").read_text()))


# The passages that take over an earlier setup, which name a plan directory and
# temporary documents in order to report them: (file, heading that opens the
# passage, the line start that ends it).
TAKEOVER_PASSAGES = [
    ("skills/init/SKILL.md", "## 2. Take over an earlier setup", "\n## 3. "),
    ("README.md", "## Taking over an earlier setup", "\n## "),
]


def plugin_texts():
    """Every Markdown file of the plugin, with the takeover passages cut."""
    cuts = {PLUGIN / path: (start, end) for path, start, end in TAKEOVER_PASSAGES}
    for path in sorted(PLUGIN.rglob("*.md")):
        text = path.read_text()
        if path in cuts:
            start, end = cuts[path]
            head, found, tail = text.partition(start + "\n")
            assert found, f"{path}: no {start!r}"
            text = head + tail[tail.index(end) + 1:]
        yield path, text


class TemplatesTest(unittest.TestCase):
    def test_the_table_names_exactly_the_templates(self):
        table = install_table()
        self.assertTrue(table)
        self.assertEqual(set(table.values()), {p.name for p in TEMPLATES.glob("*.md")})

    def test_installed_links_resolve(self):
        table = install_table()
        for installed, template in table.items():
            for target in LINK.findall((TEMPLATES / template).read_text()):
                if target.startswith("https://"):
                    continue
                with self.subTest(file=installed, link=target):
                    resolved = posixpath.normpath(
                        posixpath.join(posixpath.dirname(installed), target))
                    self.assertIn(resolved, table)

    def test_the_index_links_every_installed_index(self):
        table = install_table()
        index = (TEMPLATES / table["docs/INDEX.md"]).read_text()
        linked = {posixpath.normpath(posixpath.join("docs", target))
                  for target in LINK.findall(index) if not target.startswith("https://")}
        self.assertEqual(linked, set(table) - {"docs/INDEX.md"})

    def test_the_index_links_the_standard_in_this_repository(self):
        index = (TEMPLATES / "INDEX.md").read_text()
        prefix = "https://github.com/tobiassjosten/claude-plugins/blob/main/"
        targets = [t for t in LINK.findall(index) if t.startswith(prefix)]
        self.assertEqual(targets, [prefix + "plugins/docs/skills/approach/SKILL.md"])
        self.assertTrue((ROOT / targets[0][len(prefix):]).is_file())

    def test_settings_name_this_marketplace_and_plugin(self):
        skill = (INIT / "SKILL.md").read_text()
        block = re.search(r"```json\n(.*?)```", skill, re.DOTALL).group(1)
        settings = json.loads(block)
        marketplace = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text())
        plugin = json.loads((PLUGIN / ".claude-plugin/plugin.json").read_text())
        self.assertEqual(list(settings["extraKnownMarketplaces"]), [marketplace["name"]])
        self.assertEqual(list(settings["enabledPlugins"]),
                         [f"{plugin['name']}@{marketplace['name']}"])

    def test_no_plan_directory_or_temporary_documents(self):
        for path, text in plugin_texts():
            with self.subTest(path=path.relative_to(PLUGIN)):
                self.assertNotIn("plan/", text)
                self.assertNotIn("## Temporary", text)


if __name__ == "__main__":
    unittest.main()
