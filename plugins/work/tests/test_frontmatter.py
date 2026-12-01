import unittest

import support  # noqa: F401
from workitem import frontmatter


class FrontmatterTest(unittest.TestCase):
    def test_round_trip(self):
        fields = {"id": "W-1", "title": "Add: the endpoint", "state": "todo", "priority": 2,
                  "blocked_by": ["W-2", "W 3"], "done": True, "created": "2026-11-30T09:00:00+00:00",
                  "count": "12"}
        text = frontmatter.join(fields, "body\n")
        back, body = frontmatter.split(text)
        self.assertEqual(back, fields)
        self.assertEqual(body, "body\n")

    def test_drops_empty_values(self):
        text = frontmatter.join({"a": None, "b": [], "c": "x"}, "")
        self.assertEqual(text, "---\nc: x\n---\n")

    def test_hand_written_values(self):
        fields, body = frontmatter.split("---\nname: 'it''s'\nlist: [a, b]\nnone:\n# note\n---\n\nrest")
        self.assertEqual(fields, {"name": "it's", "list": ["a", "b"], "none": None})
        self.assertEqual(body, "\nrest")

    def test_no_frontmatter(self):
        self.assertEqual(frontmatter.split("# Title\n"), ({}, "# Title\n"))

    def test_nested_yaml_is_refused(self):
        with self.assertRaises(ValueError):
            frontmatter.split("---\nkey:\n  nested: 1\n---\n")


if __name__ == "__main__":
    unittest.main()
