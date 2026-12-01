import unittest

import support  # noqa: F401
from workitem import checklist
from workitem.errors import NotFound, Usage

DESCRIPTION = """## Context
Why it matters.

## Acceptance Criteria
- [ ] Returns one row per invoice
- [x] Streams rows as CSV
  * [ ] Nested with another bullet

```
- [ ] inside a fence, not a box
```

## Definition of Done
- [ ] Tests added
- [ ] Docs updated"""


class BoxesTest(unittest.TestCase):
    def test_finds_boxes_with_sections_skipping_fences(self):
        found = checklist.boxes(DESCRIPTION)
        self.assertEqual([b["text"] for b in found], [
            "Returns one row per invoice", "Streams rows as CSV", "Nested with another bullet",
            "Tests added", "Docs updated",
        ])
        self.assertEqual(found[0]["section"], "Acceptance Criteria")
        self.assertEqual(found[3]["section"], "Definition of Done")
        self.assertTrue(found[1]["checked"])


class TickTest(unittest.TestCase):
    def test_by_index(self):
        out, box = checklist.tick(DESCRIPTION, "4")
        self.assertIn("- [x] Tests added", out)
        self.assertEqual(box["index"], 4)

    def test_by_unique_text(self):
        out, _ = checklist.tick(DESCRIPTION, "docs")
        self.assertIn("- [x] Docs updated", out)
        self.assertIn("- [ ] Tests added", out)

    def test_exact_match_beats_partial(self):
        text = "- [ ] Tests\n- [ ] Tests pass"
        out, _ = checklist.tick(text, "tests")
        self.assertEqual(out, "- [x] Tests\n- [ ] Tests pass")

    def test_ambiguous_text_is_refused(self):
        with self.assertRaises(Usage):
            checklist.tick(DESCRIPTION, "row")

    def test_unknown(self):
        with self.assertRaises(NotFound):
            checklist.tick(DESCRIPTION, "nothing like it")
        with self.assertRaises(NotFound):
            checklist.tick(DESCRIPTION, "9")
        with self.assertRaises(NotFound):
            checklist.tick("no boxes", "1")

    def test_untick_and_idempotence(self):
        out, _ = checklist.tick(DESCRIPTION, "2", checked=False)
        self.assertIn("- [ ] Streams rows as CSV", out)
        again, _ = checklist.tick(DESCRIPTION, "2")
        self.assertEqual(again, DESCRIPTION)

    def test_preserves_everything_else(self):
        out, _ = checklist.tick(DESCRIPTION, "3")
        self.assertEqual(out.replace("* [x] Nested", "* [ ] Nested"), DESCRIPTION)


if __name__ == "__main__":
    unittest.main()
