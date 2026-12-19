#!/bin/sh
# Behavioural tests for bin/rebase-onto — the one rebase command /work:ship is
# granted, so that no option can ride along after the ref. The cases run in
# throwaway repos under $TMPDIR, with a local bare repo as origin.
#
# Run it with `make check`, or directly: sh plugins/work/tests/rebase-onto.test.sh
set -u

GIT_CONFIG_GLOBAL=/dev/null
GIT_CONFIG_SYSTEM=/dev/null
LC_ALL=C
export GIT_CONFIG_GLOBAL GIT_CONFIG_SYSTEM LC_ALL
unset GIT_DIR GIT_WORK_TREE

script=$(cd "$(dirname "$0")/../bin" && pwd)/rebase-onto
tmp=$(mktemp -d "${TMPDIR:-/tmp}/rebase-onto-test.XXXXXX")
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

commit() { # <file> <content> <message>
	printf '%s\n' "$2" >"$1"
	git add "$1"
	git commit -qm "$3"
}

# origin/main one commit ahead of a local main with a commit of its own; the
# two touch the same line of seq.md when $1 is "conflict", different files
# otherwise.
setup() { # <name> <clean|conflict>
	git init -q --bare --initial-branch=main "$tmp/$1.git"
	git clone -q "$tmp/$1.git" "$tmp/$1" 2>/dev/null
	cd "$tmp/$1" || exit 1
	git config user.email test@example.com
	git config user.name Test
	git config rerere.enabled true
	git checkout -q -b main
	commit seq.md v=3 base
	git push -q origin main
	commit seq.md v=4 upstream
	git push -q origin main
	git reset -q --hard HEAD~1
	if [ "$2" = conflict ]; then
		commit seq.md v=5 mine
	else
		commit other.md x mine
	fi
}

run() { out=$(sh "$script" "$@" 2>&1); status=$?; }

setup clean clean
run origin/main
check 0 "$status" "a clean rebase onto origin/main exits 0"
check "upstream" "$(git log -1 --format=%s HEAD~1)" "and replays this work onto origin's commit"

setup bad clean
before=$(git rev-parse HEAD)
run origin/main --exec 'touch pwned'
check 2 "$status" "a second argument is refused"
check "$before" "$(git rev-parse HEAD)" "and nothing is rebased"
check no "$( [ -e pwned ] && echo yes || echo no )" "and no --exec runs"
run --exec=true
check 2 "$status" "an option in place of the ref is refused"
run main
check 2 "$status" "a ref outside origin/ is refused"
run origin/
check 2 "$status" "origin/ alone is refused"
run 'origin/a b'
check 2 "$status" "a ref name git rejects is refused"
run
check 2 "$status" "no argument is refused"
run --help
check 0 "$status" "--help exits 0"

setup conflict conflict
# Give rerere a resolution to replay: a plain rebase, with rerere on, resolved
# and continued, so it records how this conflict was resolved; then back to
# the commits as they were.
tip=$(git rev-parse HEAD)
git rebase -q origin/main >/dev/null 2>&1
printf 'v=6\n' >seq.md
git add seq.md
git -c core.editor=true rebase --continue >/dev/null 2>&1
# A postimage, not just the rr-cache directory: rerere writes the preimage as
# soon as the conflict happens, and the resolution only on the commit.
check yes "$(ls .git/rr-cache/*/postimage >/dev/null 2>&1 && echo yes || echo no)" "rerere recorded the resolution (the case's premise)"
git reset -q --hard "$tip"
run origin/main
check 1 "$status" "a conflict stops the rebase with git's status"
check yes "$(grep -q '^<<<<<<<' seq.md && echo yes || echo no)" "and leaves the markers in place, the recorded resolution not replayed"
git rebase --abort

# diff3 markers whatever the repository's own conflict style: the ancestor
# section is what docs/rebase.md classifies a hunk against.
git config merge.conflictStyle merge
run origin/main
check 1 "$status" "a conflict stops the rebase under a repository's merge style"
check yes "$(grep -q '^||||||| ' seq.md && echo yes || echo no)" "and its markers carry the ancestor section"
check yes "$(grep -qx 'v=3' seq.md && echo yes || echo no)" "holding the ancestor's line"
git rebase --abort

echo "rebase-onto.test.sh: $passed passed, $failed failed"
[ "$failed" -eq 0 ]
