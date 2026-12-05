#!/bin/sh
# Behavioural tests for bin/undeclared-ignored — the list of ignored entries
# /work:ship asks about before it removes a tree. The cases run in throwaway
# repos under $TMPDIR, with a local bare repo as origin.
#
# Run it with `make check`, or directly:
# sh plugins/work/tests/undeclared-ignored.test.sh
set -u

GIT_CONFIG_GLOBAL=/dev/null
GIT_CONFIG_SYSTEM=/dev/null
LC_ALL=C
export GIT_CONFIG_GLOBAL GIT_CONFIG_SYSTEM LC_ALL
unset GIT_DIR GIT_WORK_TREE

script=$(cd "$(dirname "$0")/../bin" && pwd)/undeclared-ignored
tmp=$(mktemp -d "${TMPDIR:-/tmp}/undeclared-ignored-test.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
passed=0
failed=0

check() { # <expected> <actual> <what>
	if [ "$1" = "$2" ]; then
		passed=$((passed + 1))
	else
		failed=$((failed + 1))
		printf 'FAIL: %s\n  expected: %s\n  actual:   %s\n' "$3" "$1" "$2" >&2
	fi
}

# A clone of a fresh origin whose main ignores everything the cases create,
# and, when $2 is given, lists it as .claude/workspace/disposable.
setup() { # <name> [<disposable list>]
	git init -q --bare "$tmp/$1.git"
	git clone -q "$tmp/$1.git" "$tmp/$1" 2>/dev/null
	cd "$tmp/$1" || exit 1
	git config user.email test@example.com
	git config user.name Test
	git checkout -q -b main
	printf '%s\n' '.env*' notes.txt '.claude/bin/' '.claude/settings.local.json' \
		'__pycache__/' .pytest_cache/ .mypy_cache/ .ruff_cache/ .DS_Store link \
		mixed/ 'å*' >.gitignore
	mkdir -p sub
	echo code >sub/code.py
	git add .gitignore sub/code.py
	if [ $# -gt 1 ]; then
		mkdir -p .claude/workspace
		printf '%s\n' "$2" >.claude/workspace/disposable
		git add .claude/workspace/disposable
	fi
	git commit -qm base
	git push -q origin main
}

run() { out=$(sh "$script" "$@" 2>&1); status=$?; }

# The ignored files every case's tree holds: declared, built-in, a symlink and
# hand-made.
populate() {
	echo x >.env.worktree
	mkdir -p .claude/bin sub/__pycache__
	echo x >.claude/bin/tool
	echo x >sub/__pycache__/code.pyc
	for cache in .pytest_cache .mypy_cache .ruff_cache; do
		mkdir -p "$cache"
		echo x >"$cache/x"
	done
	echo x >.DS_Store
	ln -s "$tmp" link
	echo secret >.env
	echo mine >notes.txt
}

setup declared '.env.worktree
.claude/bin/'
populate
run main
check 0 "$status" "a tree with a project list exits 0"
check ".env
notes.txt" "$out" "only the undeclared entries are printed: not the project's list, the built-in caches or the symlink"
mkdir -p sub/deep
cd sub/deep || exit 1
run main
check ".env
notes.txt" "$out" "paths are relative to the tree's root, wherever it is run from"
cd "$tmp/declared" || exit 1

setup nolist
populate
run main
# Nothing under .claude/ is tracked here, so git lists it as one directory.
check ".claude/
.env
.env.worktree
notes.txt" "$out" "with no project list, only the built-in caches and the symlink are dropped"

setup everything '.env*
notes.txt
.claude/bin/'
populate
run main
check 0 "$status" "a tree with nothing undeclared exits 0"
check "" "$out" "and prints nothing: nothing to ask about"

setup localref '.env.worktree'
populate
git branch -q origin/main
git switch -q origin/main 2>/dev/null
printf '%s\n' '*' >.claude/workspace/disposable
git commit -qam 'widen the list' 2>/dev/null
git switch -q main 2>/dev/null
run main
check ".claude/bin/
.env
notes.txt" "$out" "a local branch named origin/main cannot widen the list: only the remote-tracking ref is read"

setup nonascii
echo x >åtgärder.txt
ln -s "$tmp" ålänk
run main
check "åtgärder.txt" "$out" "a non-ASCII name prints as written, and a non-ASCII symlink is dropped"

setup brokenindex
populate
printf 'garbage' >.git/index
run main
check 3 "$status" "a listing git cannot make exits 3, never 0 with an empty list"

setup branchcopy '.env.worktree'
populate
printf '%s\n' '.env.worktree' '.env' 'notes.txt' '.claude/bin/' >.claude/workspace/disposable
run main
check ".claude/bin/
.env
notes.txt" "$out" "the tree's own copy of the list is never read, only origin's"

setup mixed 'mixed/keep.txt'
mkdir mixed
echo x >mixed/keep.txt
echo x >mixed/hand.txt
run main
check "mixed/" "$out" "a directory holding a declared and an undeclared file is listed once, as a whole"

setup usage
run
check 2 "$status" "no argument exits 2"
run ""
check 2 "$status" "an empty argument exits 2"
run main extra
check 2 "$status" "a second argument exits 2"
run nosuch
check 1 "$status" "a default branch origin lacks exits 1"
run --help
check 0 "$status" "--help exits 0"
check "usage: undeclared-ignored <default>" "$out" "and prints the usage"
mkdir "$tmp/outside"
cd "$tmp/outside" || exit 1
GIT_CEILING_DIRECTORIES=$tmp
export GIT_CEILING_DIRECTORIES
run main
check 1 "$status" "outside a work tree exits 1"

echo "undeclared-ignored.test.sh: $passed passed, $failed failed"
[ "$failed" -eq 0 ]
