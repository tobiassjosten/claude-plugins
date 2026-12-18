import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parent.parent / "check-names.py"
spec = importlib.util.spec_from_file_location("check_names", SCRIPT)
check_names = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_names)

CAP = check_names.LISTING_CAP


class FieldTest(unittest.TestCase):
    def field(self, text, key="description"):
        return check_names.field(text.splitlines(), key)

    def test_plain(self):
        self.assertEqual(self.field("description: Do a thing."), "Do a thing.")

    def test_plain_continued(self):
        text = "description: Do a\n  thing, then\n  another.\nother: x"
        self.assertEqual(self.field(text), "Do a thing, then another.")

    def test_quoted(self):
        self.assertEqual(self.field("description: 'it''s'"), "it's")
        self.assertEqual(self.field('description: "say \\"hi\\""'), 'say "hi"')

    def test_literal_block(self):
        text = "description: |\n  one\n  two\n\nother: x"
        self.assertEqual(self.field(text), "one\ntwo")

    def test_folded_block(self):
        text = "description: >-\n  one\n  two\n\n  three\nother: x"
        self.assertEqual(self.field(text), "one two\nthree")

    def test_absent(self):
        self.assertIsNone(self.field("other: x"))
        self.assertIsNone(self.field("descriptions: x"))

    def test_indented_key_is_not_top_level(self):
        self.assertIsNone(self.field("other: |\n  description: x"))


class CheckSkillsTest(unittest.TestCase):
    def problems(self, frontmatter):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill = root / "plugins/p/skills/s/SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text(f"---\n{frontmatter}\n---\n\n# S\n")
            return list(check_names.check_skills(root))

    def test_at_the_cap_passes(self):
        self.assertEqual(self.problems("description: " + "x" * CAP), [])

    def test_over_the_cap_fails_naming_the_skill(self):
        [problem] = self.problems("description: " + "x" * (CAP + 1))
        self.assertIn("plugins/p/skills/s/SKILL.md", problem)
        self.assertIn(str(CAP + 1), problem)

    def test_when_to_use_counts_toward_the_cap(self):
        text = "description: " + "x" * (CAP - 10) + "\nwhen_to_use: " + "y" * 11
        [problem] = self.problems(text)
        self.assertIn(str(CAP + 1), problem)

    def test_missing_description_fails(self):
        [problem] = self.problems("when_to_use: sometimes")
        self.assertIn("plugins/p/skills/s/SKILL.md: has no description", problem)

    def test_empty_description_fails(self):
        [problem] = self.problems("description:")
        self.assertIn("has no description", problem)

    def test_name_still_refused(self):
        [problem] = self.problems("name: s\ndescription: Do it.")
        self.assertIn("sets name", problem)


class MainTest(unittest.TestCase):
    """main() is what makes the check a gate: any problem means exit 1."""

    def run_main(self, problems):
        stderr = io.StringIO()
        with mock.patch.object(check_names, "check_plugins", lambda: iter(problems)), \
                mock.patch.object(check_names, "check_skills", lambda: iter([])), \
                contextlib.redirect_stderr(stderr):
            return check_names.main(), stderr.getvalue()

    def test_a_problem_fails_and_is_printed(self):
        self.assertEqual(self.run_main(["plugin p: wrong"]), (1, "plugin p: wrong\n"))

    def test_no_problem_passes_silently(self):
        self.assertEqual(self.run_main([]), (0, ""))


if __name__ == "__main__":
    unittest.main()
