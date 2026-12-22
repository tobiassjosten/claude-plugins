"""bin/code-methods and the shared resolution of methods and their variants,
against the fixture methods in fixtures/, and the plugin's own methods."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
CLI = PLUGIN / "bin/code-methods"
SCHEMA = PLUGIN / "schema/code-methods.schema.json"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
METHODS = FIXTURES / "methods"
ORPHAN = FIXTURES / "orphan"

sys.path.insert(0, str(PLUGIN / "lib"))

from codemethods import cli, declaration, methods  # noqa: E402


def run(*args, cwd=None):
    proc = subprocess.run(
        [sys.executable, str(CLI), *args], capture_output=True, text=True,
        cwd=cwd, timeout=30,
    )
    return proc.returncode, proc.stdout, proc.stderr


class Root:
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


def declared(*names):
    return {"version": 1, "methods": list(names)}


class ListTest(unittest.TestCase):
    def test_lists_methods_and_variants_with_their_base(self):
        code, out, _ = run("list", "--methods-dir", str(METHODS))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), [
            {"name": "ddd", "base": None, "fault": None, "problem": None},
            {"name": "ddd-cqrs", "base": "ddd", "fault": None, "problem": None},
            {"name": "ddd-go", "base": "ddd", "fault": None, "problem": None},
            {"name": "solid", "base": None, "fault": None, "problem": None},
        ])

    def test_names_what_keeps_a_name_from_being_declared(self):
        # A variant not named for its base, or one whose base is missing or
        # faulty, has no fault in its own file, but validate would reject
        # declaring it.
        with tempfile.TemporaryDirectory() as d:
            Path(d, "strict.md").write_text("---\nbase: solid\n---\n", encoding="utf-8")
            Path(d, "solid.md").write_text("x\n", encoding="utf-8")
            Path(d, "ddd-go.md").write_text("---\nbase: ddd\n---\n", encoding="utf-8")
            hexagonal = Path(d, "hexagonal.md")
            hexagonal.write_text("---\nbase hex\n---\n", encoding="utf-8")
            Path(d, "hexagonal-cqrs.md").write_text("---\nbase: hexagonal\n---\n", encoding="utf-8")
            code, out, _ = run("list", "--methods-dir", d)
        self.assertEqual(code, 0)
        bad = f"bad frontmatter in {hexagonal}: unsupported frontmatter line: 'base hex'"
        self.assertEqual(json.loads(out), [
            {"name": "ddd-go", "base": "ddd", "fault": None,
             "problem": "ddd-go: its base ddd is missing"},
            {"name": "hexagonal", "base": None, "fault": bad,
             "problem": f"hexagonal: {bad}"},
            {"name": "hexagonal-cqrs", "base": "hexagonal", "fault": None,
             "problem": f"hexagonal: {bad}"},
            {"name": "solid", "base": None, "fault": None, "problem": None},
            {"name": "strict", "base": "solid", "fault": None,
             "problem": "strict: names solid as its base, so must be named solid-<qualifier>"},
        ])

    def test_shows_a_files_fault(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "ddd-go.md")
            path.write_text("---\nbase ddd\n---\n", encoding="utf-8")
            code, out, _ = run("list", "--methods-dir", d)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), [{
            "name": "ddd-go", "base": None,
            "fault": f"bad frontmatter in {path}: unsupported frontmatter line: 'base ddd'",
            "problem": f"ddd-go: bad frontmatter in {path}: unsupported frontmatter line: 'base ddd'",
        }])

    def test_missing_default_methods_directory_is_a_fault(self):
        # Read as empty, it would blame every declared name instead.
        missing = "/nonexistent/plugin/methods"
        with unittest.mock.patch.object(methods, "DEFAULT_DIR", missing):
            with self.assertRaises(cli.Usage) as raised:
                cli._catalog(None)
        self.assertEqual(str(raised.exception), f"no methods directory at {missing}")

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads any directory")
    def test_an_unreachable_methods_directory_is_not_called_missing(self):
        parent = tempfile.mkdtemp()
        self.addCleanup(os.rmdir, parent)
        d = os.path.join(parent, "methods")
        os.mkdir(d)
        self.addCleanup(os.rmdir, d)
        os.chmod(parent, 0)
        self.addCleanup(os.chmod, parent, 0o700)
        code, out, _ = run("list", "--methods-dir", d)
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["message"],
                         f"cannot read the methods directory {d}: Permission denied")

    def test_missing_methods_directory_is_a_fault(self):
        code, out, err = run("list", "--methods-dir", "/nonexistent/methods")
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out), {"error": "usage", "message": "no methods directory at /nonexistent/methods"})
        self.assertEqual(err, "code-methods: no methods directory at /nonexistent/methods\n")

    def test_a_file_as_methods_directory_is_a_fault(self):
        code, out, _ = run("list", "--methods-dir", str(METHODS / "ddd.md"))
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["message"], f"no methods directory at {METHODS / 'ddd.md'}")

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads any directory")
    def test_unreadable_methods_directory_is_a_fault(self):
        d = tempfile.mkdtemp()
        self.addCleanup(os.rmdir, d)
        os.chmod(d, 0)
        self.addCleanup(os.chmod, d, 0o700)
        code, out, err = run("list", "--methods-dir", d)
        message = f"cannot read the methods directory {d}: Permission denied"
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out), {"error": "usage", "message": message})
        self.assertEqual(err, f"code-methods: {message}\n")

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads any file")
    def test_unreadable_method_file_is_a_fault(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "ddd.md")
            Path(path).write_text("x", encoding="utf-8")
            os.chmod(path, 0)
            code, out, _ = run("list", "--methods-dir", d)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), [
            {"name": "ddd", "base": None, "fault": f"cannot read {path}: Permission denied",
             "problem": f"ddd: cannot read {path}: Permission denied"},
        ])

    def test_default_is_the_plugins_own_directory(self):
        self.assertEqual(methods.DEFAULT_DIR, str(PLUGIN / "methods"))
        self.assertTrue(os.path.isdir(methods.DEFAULT_DIR))
        code, out, _ = run("list")
        self.assertEqual(code, 0)
        catalog = methods.available(methods.DEFAULT_DIR)
        self.assertEqual(json.loads(out), [
            {"name": m.name, "base": m.base, "fault": m.fault, "problem": None}
            for m in catalog.values()
        ])


class ValidateTest(unittest.TestCase):
    def validate(self, text, directory=METHODS):
        with Root(text) as root:
            return run("validate", "--methods-dir", str(directory), "--root", root)

    def assertInvalid(self, result, message):
        code, out, err = result
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out), {"error": "usage", "message": message})
        self.assertEqual(err, f"code-methods: {message}\n")

    def test_valid(self):
        code, out, _ = self.validate({"$schema": "x", **declared("ddd-go", "solid")})
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {"valid": True, "path": ".claude/code-methods.json"})

    def test_unknown_method(self):
        self.assertInvalid(self.validate(declared("ddd", "hexagonal")),
                           "invalid: hexagonal: unknown method (code-methods list shows the methods)")

    def test_invalid_json(self):
        code, out, _ = self.validate("{not json")
        self.assertEqual(code, 2)
        self.assertTrue(json.loads(out)["message"].startswith("invalid: .claude/code-methods.json is not valid JSON: "))

    def test_not_an_object(self):
        self.assertInvalid(self.validate("[]"), "invalid: .claude/code-methods.json must hold a JSON object")

    def test_wrong_version(self):
        self.assertInvalid(self.validate({"version": 2, "methods": []}), "invalid: version: must be 1")

    def test_boolean_version(self):
        self.assertInvalid(self.validate({"version": True, "methods": []}), "invalid: version: must be 1")

    def test_unknown_key(self):
        self.assertInvalid(self.validate({**declared("ddd"), "extra": 1}), 'invalid: "extra": unknown key')

    def test_unknown_key_reaches_the_terminal_escaped(self):
        code, out, err = self.validate({**declared("ddd"), "\u001b[2J": 1})
        self.assertEqual(code, 2)
        self.assertNotIn("\u001b", err)
        self.assertEqual(err, 'code-methods: invalid: "\\u001b[2J": unknown key\n')

    def test_non_string_schema(self):
        self.assertInvalid(self.validate({"$schema": 1, **declared("ddd")}), "invalid: $schema: must be a string")

    def test_methods_not_a_list(self):
        self.assertInvalid(self.validate({"version": 1, "methods": "ddd"}),
                           "invalid: methods: must be a list of method names")

    def test_methods_missing(self):
        self.assertInvalid(self.validate({"version": 1}), "invalid: methods: required")

    def test_version_missing(self):
        self.assertInvalid(self.validate({"methods": ["ddd"]}), "invalid: version: required")

    def test_each_required_key_is_enforced(self):
        schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
        catalog = methods.available(str(METHODS))
        for key in schema["required"]:
            data = declared("ddd")
            del data[key]
            self.assertEqual(declaration.validate(data, catalog), [f"{key}: required"])

    def test_bad_name_and_duplicate(self):
        rule = "(lower-case letters and digits, in words joined by '-')"
        self.assertInvalid(
            self.validate(declared("ddd", "ddd", "DDD", 3, "ddd\n")),
            'invalid: methods[1]: "ddd" is listed twice; '
            f'methods[2]: "DDD" is not a method name {rule}; '
            f"methods[3]: 3 is not a method name {rule}; "
            f'methods[4]: "ddd\\n" is not a method name {rule}',
        )

    def test_missing_base(self):
        self.assertInvalid(self.validate(declared("orphan-x"), ORPHAN), "invalid: orphan-x: its base orphan is missing")

    def test_no_declaration(self):
        with Root() as root:
            result = run("validate", "--methods-dir", str(METHODS), "--root", root)
            self.assertInvalid(result, f"no .claude/code-methods.json in {root}")

    def test_declaration_that_is_a_directory(self):
        with Root() as root:
            os.makedirs(declaration.path_in(root))
            result = run("validate", "--methods-dir", str(METHODS), "--root", root)
        self.assertInvalid(result, "invalid: .claude/code-methods.json is not a regular file")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no FIFOs here")
    def test_declaration_that_is_a_fifo_does_not_hang(self):
        with Root() as root:
            os.makedirs(os.path.join(root, ".claude"))
            os.mkfifo(declaration.path_in(root))
            result = run("validate", "--methods-dir", str(METHODS), "--root", root)
        self.assertInvalid(result, "invalid: .claude/code-methods.json is not a regular file")

    def test_oversized_declaration(self):
        text = json.dumps(declared("ddd")) + " " * declaration.MAX_BYTES
        self.assertInvalid(self.validate(text),
                           f"invalid: .claude/code-methods.json is over {declaration.MAX_BYTES} bytes")

    def test_root_defaults_to_the_git_top_level(self):
        with Root(declared("ddd")) as root:
            subprocess.run(["git", "init", "-q", root], check=True)
            sub = os.path.join(root, "src")
            os.makedirs(sub)
            code, _, _ = run("validate", "--methods-dir", str(METHODS), cwd=sub)
        self.assertEqual(code, 0)

    def test_root_outside_git_is_the_working_directory(self):
        with Root(declared("ddd")) as root:
            code, _, _ = run("validate", "--methods-dir", str(METHODS), cwd=root)
        self.assertEqual(code, 0)


class SchemaTest(unittest.TestCase):
    """The schema serves editors and validate() checks the same rules by hand,
    so the two must not drift apart."""

    def setUp(self):
        self.schema = json.loads(SCHEMA.read_text(encoding="utf-8"))

    def test_keys(self):
        self.assertEqual(set(self.schema["properties"]), set(declaration.KEYS))
        self.assertFalse(self.schema["additionalProperties"])
        self.assertEqual(set(self.schema["required"]), set(declaration.REQUIRED))

    def test_version(self):
        self.assertEqual(self.schema["properties"]["version"], {"const": declaration.VERSION})

    def test_name_pattern(self):
        items = self.schema["properties"]["methods"]["items"]
        self.assertEqual(items["pattern"], "^" + methods.NAME.pattern + "$")
        self.assertTrue(self.schema["properties"]["methods"]["uniqueItems"])


class NamesTest(unittest.TestCase):
    def test_strings_in_order_each_once(self):
        self.assertEqual(declaration.names({"methods": ["a", 3, "b", "a"]}), ["a", "b"])

    def test_not_a_list(self):
        self.assertEqual(declaration.names({"methods": "ddd"}), [])

    def test_missing(self):
        self.assertEqual(declaration.names({}), [])


class ResolveTest(unittest.TestCase):
    def setUp(self):
        self.catalog = methods.available(str(METHODS))

    def names(self, *declared_names):
        return [m.name for m in methods.resolve(list(declared_names), self.catalog)]

    def test_base_before_variant(self):
        self.assertEqual(self.names("ddd-go"), ["ddd", "ddd-go"])

    def test_shared_base_once(self):
        self.assertEqual(self.names("ddd-go", "ddd-cqrs"), ["ddd", "ddd-go", "ddd-cqrs"])

    def test_base_declared_after_its_variant_is_not_repeated(self):
        self.assertEqual(self.names("ddd-go", "ddd"), ["ddd", "ddd-go"])

    def test_declared_order_kept(self):
        self.assertEqual(self.names("solid", "ddd-cqrs"), ["solid", "ddd", "ddd-cqrs"])

    def test_unresolvable_names_left_out(self):
        catalog = methods.available(str(ORPHAN))
        self.assertEqual([m.name for m in methods.resolve(["orphan-x", "nope", "tdd"], catalog)], ["tdd"])
        self.assertEqual(methods.problems(catalog, ["orphan-x", "nope", "tdd"]), [
            "orphan-x: its base orphan is missing",
            "nope: unknown method (code-methods list shows the methods)",
        ])


class CatalogFaultTest(unittest.TestCase):
    def catalog(self, files, dirs=()):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        for name, text in files.items():
            Path(self.dir.name, name).write_text(text, encoding="utf-8")
        for name in dirs:
            os.makedirs(os.path.join(self.dir.name, name))
        return methods.available(self.dir.name)

    def path(self, name):
        return os.path.join(self.dir.name, name)

    def test_bases_cannot_cycle(self):
        # A base is a strict prefix of its variant, so a cycle breaks the
        # naming rule before it could loop.
        catalog = self.catalog({"a-b.md": "---\nbase: a\n---\n", "a.md": "---\nbase: a-b\n---\n"})
        self.assertEqual(methods.problems(catalog, ["a-b"]),
                         ["a: names a-b as its base, so must be named a-b-<qualifier>"])

    def test_variant_not_named_for_its_base(self):
        catalog = self.catalog({"ddd.md": "x", "go.md": "---\nbase: ddd\n---\n"})
        self.assertEqual(methods.problems(catalog, ["go"]),
                         ["go: names ddd as its base, so must be named ddd-<qualifier>"])

    def test_missing_base_blames_the_method_that_names_it(self):
        catalog = self.catalog({"a-b-c.md": "---\nbase: a-b\n---\n", "a-b.md": "---\nbase: a\n---\n"})
        self.assertEqual(methods.problems(catalog, ["a-b-c"]), ["a-b: its base a is missing"])

    def test_bad_name(self):
        catalog = self.catalog({"DDD.md": "x", "ddd_go.md": "x"})
        self.assertEqual(methods.problems(catalog), [
            "DDD: its name is not lower-case letters and digits, in words joined by '-'",
            "ddd_go: its name is not lower-case letters and digits, in words joined by '-'",
        ])

    def test_bad_frontmatter(self):
        catalog = self.catalog({"ddd.md": "---\nnot a key line\n---\n"})
        self.assertEqual(methods.problems(catalog), [
            f"ddd: bad frontmatter in {self.path('ddd.md')}: unsupported frontmatter line: 'not a key line'",
        ])

    def test_unclosed_frontmatter(self):
        catalog = self.catalog({"ddd.md": "---\nbase: x\n"})
        self.assertEqual(methods.problems(catalog), [
            f"ddd: bad frontmatter in {self.path('ddd.md')}: frontmatter is never closed",
        ])

    def test_shared_faulty_base_reported_once(self):
        catalog = self.catalog({
            "ddd.md": "---\nbad\n---\n",
            "ddd-go.md": "---\nbase: ddd\n---\n",
            "ddd-cqrs.md": "---\nbase: ddd\n---\n",
        })
        self.assertEqual(len(methods.problems(catalog, ["ddd-go", "ddd-cqrs"])), 1)

    def test_only_md_files_are_methods(self):
        catalog = self.catalog({"ddd.md": "x", "notes.txt": "x"}, dirs=["x.md"])
        self.assertEqual(list(catalog), ["ddd"])

    def test_blank_lines_and_comments_in_frontmatter(self):
        catalog = self.catalog({"ddd.md": "x", "ddd-go.md": "---\n\n# a variant\nbase: ddd\n---\n"})
        self.assertEqual(catalog["ddd-go"].base, "ddd")
        self.assertIsNone(catalog["ddd-go"].fault)

    def test_empty_base_means_no_base(self):
        catalog = self.catalog({"ddd.md": "---\nbase:\n---\n"})
        self.assertIsNone(catalog["ddd"].base)
        self.assertEqual(methods.problems(catalog), [])

    def test_quoted_base(self):
        catalog = self.catalog({"ddd.md": "x", "ddd-go.md": '---\nbase: "ddd"\n---\n'})
        self.assertEqual(catalog["ddd-go"].base, "ddd")

    def test_missing_directory_is_empty(self):
        self.assertEqual(methods.available("/nonexistent/methods"), {})


class PluginMethodsTest(unittest.TestCase):
    """The plugin's own methods, which the hooks inject in full."""

    # Each method is sized so that several fit in one hook's additionalContext,
    # which Claude Code caps at 10,000 characters (README.md).
    LIMIT = 2000

    def test_the_plugin_holds_its_methods(self):
        self.assertEqual(list(methods.available(methods.DEFAULT_DIR)),
                         ["ddd", "hexagonal", "solid"])

    def test_the_plugins_own_methods_have_no_problems(self):
        self.assertEqual(methods.problems(methods.available(methods.DEFAULT_DIR)), [])

    def test_no_method_is_over_the_limit(self):
        for path in sorted(Path(methods.DEFAULT_DIR).glob("*.md")):
            size = len(path.read_text(encoding="utf-8"))
            with self.subTest(path.name):
                self.assertLessEqual(
                    size, self.LIMIT,
                    f"{path.name} is {size} characters, over {self.LIMIT}")

    def test_a_declaration_of_them_all_is_valid(self):
        names = list(methods.available(methods.DEFAULT_DIR))
        with Root(declared(*names)) as root:
            code, out, _ = run("validate", "--root", root)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["valid"], True)


if __name__ == "__main__":
    unittest.main()
