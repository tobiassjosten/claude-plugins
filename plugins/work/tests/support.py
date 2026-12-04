"""Shared fixtures for the work plugin's tests. Imported, never collected.

Tests run against real git repositories and worktrees, because what the CLI and
hooks get wrong when they get anything wrong is which tree they act on, and
only git draws that line (`--absolute-git-dir` vs `--git-common-dir`). Modelled
on Lumus's .claude/hooks/testsupport.py.
"""

import atexit
import json
import os
import shutil
import subprocess
import sys
import tempfile

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(PLUGIN, "lib")
BIN = os.path.join(PLUGIN, "bin", "work-item")
HOOKS = os.path.join(PLUGIN, "hooks")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

# Hermetic git: no global or system config, a fixed identity.
GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "Tester",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "Tester",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
}


# The SessionStart hook records the plugin's bin/ for status lines; under test
# it writes here, never to the user's ~/.claude.
BIN_POINTER = os.path.join(tempfile.mkdtemp(prefix="work-tests-"), "work-plugin-bin")
atexit.register(shutil.rmtree, os.path.dirname(BIN_POINTER), True)


def env(**extra):
    out = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    out.update(GIT_ENV)
    out["WORK_PLUGIN_BIN_POINTER"] = BIN_POINTER
    out.update(extra)
    return out


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True, env=env()).stdout.strip()


class Repo:
    """A main checkout, optionally with one linked worktree, in a temp dir."""

    def __init__(self, backend=None, worktree=False, **block):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.main = os.path.join(self.root, "main")
        os.makedirs(self.main)
        git(self.main, "init", "-q", "-b", "main")
        git(self.main, "config", "user.name", "Tester")
        self.write(self.main, ".gitignore", ".claude/worktrees/\n.env.local\n")
        git(self.main, "add", ".")
        git(self.main, "commit", "-q", "-m", "A")
        self.worktree = None
        if worktree:
            self.worktree = os.path.join(self.main, ".claude", "worktrees", "wt")
            git(self.main, "worktree", "add", "-q", "-b", "wt", self.worktree)
        if backend:
            self.configure(backend, **block)

    def configure(self, backend, tree=None, **block):
        data = {"version": 1, "backend": backend}
        if block:
            data[backend] = block
        self.write(tree or self.main, ".claude/work-item-source.json", json.dumps(data))
        if self.worktree and tree is None:
            self.write(self.worktree, ".claude/work-item-source.json", json.dumps(data))

    def write(self, tree, relative, body):
        path = os.path.join(tree, relative)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(body)
        return path

    def read(self, tree, relative):
        with open(os.path.join(tree, relative), encoding="utf-8") as f:
            return f.read()

    def mark(self, tree, item_id, title="", source="todo"):
        """Write a task marker the way task-marker does."""
        gd = git(tree, "rev-parse", "--path-format=absolute", "--absolute-git-dir")
        with open(os.path.join(gd, "task.txt"), "w", encoding="utf-8") as f:
            f.write(f"SOURCE: {source}\nID: {item_id}\nTITLE: {title}\nBRANCH: x\n")

    def cleanup(self):
        if self.worktree:
            subprocess.run(["git", "worktree", "remove", "--force", self.worktree],
                           cwd=self.main, capture_output=True, env=env())
        shutil.rmtree(self.root, ignore_errors=True)


def cli(tree, *args, stdin="", extra_env=None):
    """Run bin/work-item in `tree`: (exit code, parsed stdout or raw text)."""
    out = subprocess.run([sys.executable, BIN, *args], cwd=tree, input=stdin,
                         capture_output=True, text=True, env=env(**(extra_env or {})))
    try:
        body = json.loads(out.stdout) if out.stdout.strip() else None
    except json.JSONDecodeError:
        body = out.stdout
    return out.returncode, body


def hook(script, payload, extra_env=None):
    """Run a hook script with `payload` on stdin: (exit code, context text)."""
    out = subprocess.run([sys.executable, os.path.join(HOOKS, script)],
                         input=json.dumps(payload), capture_output=True, text=True,
                         env=env(**(extra_env or {})))
    text = ""
    if out.stdout.strip():
        text = json.loads(out.stdout)["hookSpecificOutput"]["additionalContext"]
    return out.returncode, text
