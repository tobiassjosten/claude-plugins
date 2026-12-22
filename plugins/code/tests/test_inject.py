"""The hooks that inject a repository's declared methods: lib/codemethods/
inject.py against the fixture methods in fixtures/, and hooks/*.py end to
end."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parent.parent
HOOKS = PLUGIN / "hooks"
METHODS = Path(__file__).resolve().parent / "fixtures" / "methods"

sys.path.insert(0, str(PLUGIN / "lib"))

from codemethods import declaration, inject  # noqa: E402


def declared(*names):
    return {"version": 1, "methods": list(names)}


class Repo:
    """A scratch repository root holding `text` as its declaration, if any."""

    def __init__(self, text=None):
        self.dir = tempfile.TemporaryDirectory()
        self.path = self.dir.name
        if text is not None:
            os.makedirs(os.path.join(self.path, ".claude"))
            with open(declaration.path_in(self.path), "w", encoding="utf-8") as f:
                f.write(text if isinstance(text, str) else json.dumps(text))

    def __enter__(self):
        return self.path

    def __exit__(self, *exc):
        self.dir.cleanup()


def context(text, methods_dir=METHODS, report=True):
    with Repo(text) as root:
        return inject.context(root, methods_dir=str(methods_dir), report=report)


def paragraphs(text):
    """The text's paragraphs, the header (itself two) counted as one."""
    return text.replace(inject.HEADER, "\0").split("\n\n")


def hook(script, root, stdin="{}", script_path=None):
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
    if root is not None:
        env["CLAUDE_PROJECT_DIR"] = root
    proc = subprocess.run(
        [sys.executable, str(script_path or HOOKS / script)], input=stdin,
        capture_output=True, text=True, env=env, timeout=30,
    )
    return proc.returncode, proc.stdout, proc.stderr


class InjectionTest(unittest.TestCase):
    def test_injects_the_declared_methods_in_declared_order(self):
        text = context(declared("solid", "ddd"))
        self.assertEqual(text, "\n\n".join([
            inject.HEADER, "One reason to change.", "Model the domain first.",
        ]))

    def test_base_before_variants_and_each_file_once(self):
        text = context(declared("ddd-go", "ddd-cqrs", "ddd"))
        self.assertEqual(text, "\n\n".join([
            inject.HEADER, "Model the domain first.",
            "In Go, aggregates are structs.", "Split commands from queries.",
        ]))

    def test_frontmatter_is_not_injected(self):
        self.assertNotIn("base:", context(declared("ddd-go")))

    def test_no_declaration_is_nothing(self):
        self.assertEqual(context(None), "")
        self.assertEqual(context(None, report=False), "")

    def test_an_empty_declaration_is_nothing(self):
        self.assertEqual(context(declared()), "")


class ProblemTest(unittest.TestCase):
    def test_unknown_name_is_one_line_and_the_rest_still_injected(self):
        text = context(declared("ddd", "tdd"))
        lines = [line for line in text.split("\n") if line.startswith("code:")]
        self.assertEqual(len(lines), 1)
        self.assertIn("tdd: unknown method", lines[0])
        self.assertIn("Model the domain first.", text)
        self.assertTrue(text.startswith("code:"))

    def test_several_problems_share_the_one_line(self):
        text = context({"version": 2, "methods": ["tdd", "Bad Name", "ddd"], "x": 1})
        lines = [line for line in text.split("\n") if line.startswith("code:")]
        self.assertEqual(len(lines), 1)
        for part in ('"x": unknown key', "version: must be 1", "tdd: unknown method",
                     '"Bad Name" is not a method name'):
            self.assertIn(part, lines[0])
        self.assertIn("Model the domain first.", text)

    def test_invalid_json_is_one_line_and_nothing_else(self):
        text = context("{not json")
        self.assertEqual(len(text.split("\n")), 1)
        self.assertTrue(text.startswith(
            "code: `.claude/code-methods.json` has problems: the file is not valid JSON: "))
        self.assertTrue(text.endswith(". `code-methods validate` shows them; tell the user, who can fix the file."))
        self.assertEqual(text.count(declaration.PATH), 1)
        self.assertNotIn(inject.HEADER, text)

    def test_a_non_object_is_one_line(self):
        text = context("[]")
        self.assertIn("must hold a JSON object", text)

    def test_the_problem_line_is_bounded(self):
        text = context(declared(*[f"m{i}" for i in range(500)]))
        self.assertLessEqual(inject.units(text), inject.PROBLEM_MAX)
        self.assertGreater(inject.units(text), inject.PROBLEM_MAX - 5)
        # The list is cut, never the pointer to the full one.
        self.assertTrue(text.endswith("…. `code-methods validate` shows them; tell the user, who can fix the file."))
        self.assertTrue(text.startswith("code: `.claude/code-methods.json` has problems: m0: unknown method"))

    def test_problems_that_leave_methods_injected_do_not_say_otherwise(self):
        text = context({"version": 2, "methods": ["ddd", "ddd"]})
        self.assertEqual(paragraphs(text)[0], (
            'code: `.claude/code-methods.json` has problems: version: must be 1; '
            'methods[1]: "ddd" is listed twice. `code-methods validate` shows them; tell the user, who can fix the file.'))
        self.assertIn("Model the domain first.", text)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads any directory")
    def test_an_unreadable_methods_directory_is_one_line(self):
        d = tempfile.mkdtemp()
        self.addCleanup(os.rmdir, d)
        os.chmod(d, 0)
        self.addCleanup(os.chmod, d, 0o700)
        unreadable = (
            f"code: cannot read the plugin's methods directory {d}: Permission "
            f"denied, so no methods are injected. Tell the user, whose install "
            f"of the code plugin needs repair.")
        # The install is at fault, so the declaration is not blamed.
        self.assertEqual(context(declared("ddd"), d), unreadable)
        # A declaration at fault too is reported as well, on its own line.
        both = paragraphs(context("{not json", d))
        self.assertEqual(len(both), 2)
        self.assertTrue(both[0].startswith(
            "code: `.claude/code-methods.json` has problems: the file is not valid JSON"))
        self.assertEqual(both[1], unreadable)
        # A subagent is told nothing.
        self.assertEqual(context(declared("ddd"), d, report=False), "")

    def test_a_missing_methods_directory_is_the_installs_fault(self):
        parent = tempfile.mkdtemp()
        self.addCleanup(os.rmdir, parent)
        d = os.path.join(parent, "methods")
        self.assertEqual(context(declared("ddd"), d), (
            f"code: cannot read the plugin's methods directory {d}: No such "
            f"file or directory, so no methods are injected. Tell the user, "
            f"whose install of the code plugin needs repair."))
        # A file where the directory should be is not called missing.
        Path(d).write_text("", encoding="utf-8")
        self.addCleanup(os.remove, d)
        self.assertIn(f"directory {d}: Not a directory, so", context(declared("ddd"), d))
        self.assertEqual(context(declared("ddd"), d, report=False), "")

    def test_the_problem_line_is_one_line_whatever_a_problem_holds(self):
        self.assertEqual(inject._problem_line(["a\nb  c", "d\te"]), (
            "code: `.claude/code-methods.json` has problems: a b c; d e. "
            "`code-methods validate` shows them; tell the user, who can fix the file."))

    def test_a_subagent_gets_the_methods_without_the_problem_line(self):
        text = context(declared("ddd", "tdd"), report=False)
        self.assertNotIn("code:", text)
        self.assertEqual(text, "\n\n".join([inject.HEADER, "Model the domain first."]))

    def test_a_subagent_gets_nothing_for_an_invalid_file(self):
        self.assertEqual(context("{not json", report=False), "")


class CapTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.methods = Path(self.dir.name)

    def write(self, name, size, base=None, char="x"):
        head = f"---\nbase: {base}\n---\n" if base else ""
        body = f"{name}:" + char * (size - len(name) - 1)
        (self.methods / f"{name}.md").write_text(head + body, encoding="utf-8")
        return body

    def test_whole_methods_up_to_the_cap_and_one_line_for_the_rest(self):
        bodies = [self.write(n, 3000) for n in ("a", "b", "c", "d")]
        text = context(declared("a", "b", "c", "d"), self.methods)
        self.assertLessEqual(inject.units(text), inject.CAP)
        for body in bodies[:3]:
            self.assertIn(body, text)
        parts = paragraphs(text)
        self.assertFalse(any(p.startswith("d:") for p in parts))
        last = parts[-1]
        self.assertTrue(last.startswith("code: methods left out"))
        self.assertIn(f"d ({self.methods / 'd.md'})", last)

    def test_stops_at_the_first_that_does_not_fit(self):
        self.write("a", 3000)
        self.write("b", 7000)
        self.write("c", 100)
        text = context(declared("a", "b", "c"), self.methods)
        self.assertIn("a:", text)
        head = text.split("code: methods left out")[0]
        self.assertTrue("b:" not in head and "c:" not in head)
        self.assertIn("b (", text)
        self.assertIn("c (", text)

    def test_a_variant_never_goes_in_without_its_base(self):
        # b cannot fit beside a, so b-x, which fits, must stay out with it.
        self.write("a", 9000)
        self.write("b", 9800)
        self.write("b-x", 50, base="b")
        text = context(declared("a", "b-x"), self.methods)
        parts = paragraphs(text)
        self.assertEqual([p[:2] for p in parts[1:-1]], ["a:"])
        self.assertTrue(parts[-1].startswith("code: methods left out"))
        # "b" then a space or comma is the base itself, never b-x.
        self.assertRegex(parts[-1], r"\bb[ ,].*\bb-x\b")

    def test_the_overflow_line_counts(self):
        # a fits under the cap beside the header, but not with the overflow
        # line that leaving out b would need.
        fixed = inject.units(inject.HEADER) + 2
        self.write("a", inject.CAP - fixed - 20)
        self.write("b", 200)
        text = context(declared("a", "b"), self.methods)
        self.assertLessEqual(inject.units(text), inject.CAP)
        last = paragraphs(text)[-1]
        self.assertTrue(last.startswith("code: methods left out"))
        self.assertIn(f"a ({self.methods / 'a.md'}), b ({self.methods / 'b.md'})", last)
        self.assertFalse(any(p.startswith("a:") for p in paragraphs(text)))

    def test_names_and_directory_when_the_paths_do_not_fit(self):
        deep = self.methods / ("d" * 200) / ("e" * 200)
        deep.mkdir(parents=True)
        self.methods = deep
        names = [f"m{i:02d}" for i in range(40)]
        for name in names:
            self.write(name, 1000)
        text = context(declared(*names), deep)
        self.assertLessEqual(inject.units(text), inject.CAP)
        parts = paragraphs(text)
        injected = [p for p in parts if p.startswith("m")]
        self.assertGreaterEqual(len(injected), 8)
        self.assertEqual([p[:3] for p in injected], names[:len(injected)])
        last = parts[-1]
        self.assertTrue(last.startswith("code: methods left out"))
        self.assertIn(f"each <name>.md in {deep}: " + ", ".join(names[len(injected):]) + ".", last)
        self.assertEqual(last.count(str(deep)), 1)

    def test_a_cut_overflow_line_keeps_the_directory(self):
        names = [f"a-method-with-a-rather-long-name-{i:03d}" for i in range(400)]
        for name in names:
            self.write(name, 50)
        text = context(declared(*names), self.methods)
        self.assertLessEqual(inject.units(text), inject.CAP)
        self.assertTrue(text.endswith("…"))
        last = paragraphs(text)[-1]
        self.assertIn(f"each <name>.md in {self.methods}: {names[0]}, ", last)

    def test_more_methods_beat_paths_in_the_overflow_line(self):
        # The left-out methods' names and directory fit beside 9 methods,
        # their paths beside fewer.
        deep = self.methods / ("d" * 150) / ("e" * 150)
        deep.mkdir(parents=True)
        self.methods = deep
        names = [f"m{i:02d}" for i in range(15)]
        for name in names:
            self.write(name, 1000)
        text = context(declared(*names), deep)
        self.assertLessEqual(inject.units(text), inject.CAP)
        parts = paragraphs(text)
        injected = [p for p in parts if p.startswith("m")]
        self.assertEqual([p[:3] for p in injected], names[:len(injected)])
        self.assertEqual(len(injected), 9)
        self.assertIn(f"each <name>.md in {deep}: " + ", ".join(names[9:]) + ".", parts[-1])

    def test_an_unreadable_method_is_named_with_the_rest(self):
        self.write("a", 100)
        self.write("b", 100)
        self.write("b-x", 100, base="b")
        real = inject._body

        def body(method):
            if method.name == "b":
                raise OSError("gone")
            return real(method)

        with mock.patch.object(inject, "_body", body):
            text = context(declared("a", "b-x"), self.methods)
        parts = paragraphs(text)
        self.assertEqual(parts[:2], ["\0", "a:" + "x" * 98])
        self.assertEqual(len(parts), 3)
        self.assertIn(f"b ({self.methods / 'b.md'}), b-x ({self.methods / 'b-x.md'})", parts[2])

    def test_the_problem_and_overflow_lines_count(self):
        # The method alone fits under the cap; with the problem line, not.
        self.write("a", 9800)
        self.assertNotIn("left out", context(declared("a"), self.methods))
        text = context(declared("a", "unknown"), self.methods)
        self.assertLessEqual(inject.units(text), inject.CAP)
        parts = paragraphs(text)
        self.assertTrue(parts[-1].startswith("code: methods left out"))
        self.assertIn("a (", parts[-1])
        self.assertTrue(all(not p.startswith("a:") for p in parts))

    def test_exactly_at_the_cap_fits(self):
        fixed = inject.units(inject.HEADER) + 2
        self.write("a", inject.CAP - fixed)
        text = context(declared("a"), self.methods)
        self.assertEqual(inject.units(text), inject.CAP)
        self.assertNotIn("left out", text)

    def test_counts_utf16_units(self):
        # An astral character is one code point but two UTF-16 units.
        fixed = inject.units(inject.HEADER) + 2
        self.write("a", (inject.CAP - fixed) // 2 + 10, char="\U0001F600")
        text = context(declared("a"), self.methods)
        self.assertIn("left out", text)
        self.assertLessEqual(inject.units(text), inject.CAP)


class HookTest(unittest.TestCase):
    def test_session_start_injects_the_plugins_own_methods(self):
        with Repo(declared("ddd", "tdd")) as root:
            code, out, err = hook("session_start.py", root,
                                  json.dumps({"hook_event_name": "SessionStart", "source": "compact"}))
        self.assertEqual((code, err), (0, ""))
        output = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "SessionStart")
        self.assertIn("# Domain-driven design", output["additionalContext"])
        # Session start, unlike a subagent, is told what is wrong.
        self.assertIn("tdd: unknown method", output["additionalContext"])

    def test_subagent_start_injects_the_same_methods(self):
        with Repo(declared("ddd", "tdd")) as root:
            code, out, _ = hook("subagent_start.py", root, json.dumps({"agent_type": "Explore"}))
        self.assertEqual(code, 0)
        output = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "SubagentStart")
        self.assertIn("# Domain-driven design", output["additionalContext"])
        self.assertNotIn("unknown method", output["additionalContext"])

    def test_the_payloads_cwd_wins_over_the_project_dir(self):
        with Repo(declared("solid")) as here, Repo(declared("ddd")) as project:
            code, out, _ = hook("session_start.py", project, json.dumps({"cwd": here}))
        self.assertEqual(code, 0)
        text = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("SOLID", text)
        self.assertNotIn("Domain-driven", text)

    def test_the_root_falls_back_to_the_project_dir(self):
        with Repo(declared("solid")) as root:
            code, out, _ = hook("session_start.py", root, json.dumps({"cwd": 7}))
        self.assertEqual(code, 0)
        self.assertIn("SOLID", json.loads(out)["hookSpecificOutput"]["additionalContext"])

    def test_the_root_is_raised_to_the_git_top_level(self):
        with Repo(declared("solid")) as root:
            subprocess.run(["git", "init", "-q", root], check=True)
            sub = os.path.join(root, "src", "deep")
            os.makedirs(sub)
            code, out, _ = hook("subagent_start.py", None, json.dumps({"cwd": sub}))
        self.assertEqual(code, 0)
        self.assertIn("SOLID", json.loads(out)["hookSpecificOutput"]["additionalContext"])

    def test_the_root_falls_back_to_the_working_directory(self):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(inject.repo, "toplevel", side_effect=lambda p: p):
            self.assertEqual(inject.project_root({}), ".")
            self.assertEqual(inject.project_root({"cwd": ""}), ".")

    def test_the_root_stays_as_given_when_git_does_not_answer(self):
        with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("git", 5)):
            self.assertEqual(inject.project_root({"cwd": "/some/where"}), "/some/where")

    def test_without_a_declaration_both_print_nothing(self):
        with Repo() as root:
            for script in ("session_start.py", "subagent_start.py"):
                self.assertEqual(hook(script, root), (0, "", ""))

    def test_garbage_on_stdin_still_works(self):
        with Repo(declared("ddd")) as root:
            for stdin in ("not json", "[1]", "", '{"hook_event_name": 3}'):
                code, out, _ = hook("session_start.py", root, stdin)
                self.assertEqual(code, 0)
                output = json.loads(out)["hookSpecificOutput"]
                self.assertEqual(output["hookEventName"], "SessionStart")
                self.assertIn("# Domain-driven design", output["additionalContext"])

    def test_fails_open_without_its_library(self):
        with tempfile.TemporaryDirectory() as d, Repo(declared("ddd")) as root:
            os.makedirs(os.path.join(d, "hooks"))
            for script in ("session_start.py", "subagent_start.py"):
                copy = Path(d, "hooks", script)
                shutil.copy(HOOKS / script, copy)
                self.assertEqual(hook(script, root, script_path=copy), (0, "", ""))

    def test_fails_open_on_an_exception(self):
        with tempfile.TemporaryDirectory() as d, Repo(declared("ddd")) as root:
            shutil.copytree(HOOKS, Path(d, "hooks"))
            lib = Path(d, "lib", "codemethods")
            lib.mkdir(parents=True)
            (lib / "__init__.py").write_text("")
            (lib / "inject.py").write_text(
                "def load_payload(stream):\n    return {}\n\n\n"
                "def project_root(payload):\n    raise RuntimeError('boom')\n")
            for script in ("session_start.py", "subagent_start.py"):
                self.assertEqual(hook(script, root, script_path=Path(d, "hooks", script)), (0, "", ""))

    def test_hooks_json_wires_both_scripts(self):
        hooks = json.loads((HOOKS / "hooks.json").read_text())["hooks"]
        self.assertEqual(set(hooks), {"SessionStart", "SubagentStart"})
        for event, script in (("SessionStart", "session_start.py"), ("SubagentStart", "subagent_start.py")):
            (entry,) = hooks[event]
            self.assertNotIn("matcher", entry)
            self.assertIn(f"/hooks/{script}", entry["hooks"][0]["command"])


class OwnMethodsTest(unittest.TestCase):
    def test_all_of_the_plugins_methods_fit_under_the_cap(self):
        from codemethods import methods
        names = list(methods.available(methods.DEFAULT_DIR))
        text = context(declared(*names), methods.DEFAULT_DIR)
        self.assertLessEqual(inject.units(text), inject.CAP)
        self.assertNotIn("left out", text)


if __name__ == "__main__":
    unittest.main()
