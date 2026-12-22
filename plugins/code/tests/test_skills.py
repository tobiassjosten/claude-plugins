"""The plugin's skills, against what their text promises."""

import json
import re
import sys
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN / "skills"
SCHEMA = PLUGIN / "schema/code-methods.schema.json"

sys.path.insert(0, str(PLUGIN / "lib"))

from codemethods import declaration, methods  # noqa: E402


class SkillsTest(unittest.TestCase):
    def test_only_the_user_can_start_them(self):
        # Each writes a file the repository commits, and the README promises
        # they add nothing to Claude's skill listing.
        skills = sorted(SKILLS.glob("*/SKILL.md"))
        self.assertTrue(skills)
        for skill in skills:
            head = skill.read_text(encoding="utf-8").split("---")[1]
            self.assertIn("disable-model-invocation: true", head, skill.parent.name)

    def test_adopts_new_declaration_passes_validate(self):
        # /code:adopt trusts its template to pass validate; a schema change
        # that the template misses must fail here, not in a user's repository.
        text = (SKILLS / "adopt/SKILL.md").read_text(encoding="utf-8")
        blocks = re.findall(r"```json\n(.*?)```", text, re.S)
        self.assertEqual(len(blocks), 1)
        catalog = methods.available(methods.DEFAULT_DIR)
        usable = next(n for n in catalog if methods.chain(n, catalog)[1] is None)
        data = json.loads(blocks[0].replace('"…"', json.dumps(usable)))
        self.assertEqual(declaration.validate(data, catalog), [])
        self.assertEqual(sorted(data), ["$schema", "methods", "version"])
        schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
        self.assertEqual(data["$schema"], schema["$id"])


if __name__ == "__main__":
    unittest.main()
