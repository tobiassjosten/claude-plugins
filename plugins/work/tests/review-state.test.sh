#!/bin/sh
# Behavioural tests for review-state — the one way the review skills locate, append to
# and delete the review directory, its ledger and its round records. Each case builds a
# throwaway repo under $TMPDIR and asserts on what the script printed, wrote and exited
# with. Nothing here touches the repo it lives in.
#
# Run it with `make check`, or directly: sh plugins/work/tests/review-state.test.sh
#
# The exit codes are the contract: callers treat dir's and ledger's 1 as "nothing there"
# (no ledger line in a reviewer prompt, nothing to name in a summary), rounds' 1 as
# "nothing recorded" (no Trend to show), and append's and record's 2 as "nothing
# written". So every case checks the exit status.
set -u

# Hermetic, for the same reasons as review-diff.test.sh.
GIT_CONFIG_GLOBAL=/dev/null
GIT_CONFIG_SYSTEM=/dev/null
GIT_ATTR_NOSYSTEM=1
GIT_CONFIG_NOSYSTEM=1
LC_ALL=C
export LC_ALL
export GIT_CONFIG_GLOBAL GIT_CONFIG_SYSTEM GIT_ATTR_NOSYSTEM GIT_CONFIG_NOSYSTEM
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_COMMON_DIR GIT_NAMESPACE \
	GIT_CONFIG_PARAMETERS GIT_CONFIG_COUNT GIT_ALTERNATE_OBJECT_DIRECTORIES \
	GIT_CEILING_DIRECTORIES GIT_TEMPLATE_DIR

script=$(cd "$(dirname "$0")/../bin" && pwd)/review-state
# Two steps, each checked, for the reason given in review-diff.test.sh.
tmp=$(mktemp -d "${TMPDIR:-/tmp}/review-state-test.XXXXXX") || exit 1
work=$(cd "$tmp" && pwd -P) || exit 1
trap 'rm -rf "$work"' EXIT
# record also writes a log outside the repository; keep it in the scratch area, never the
# real ~/.claude/review-rounds.log. HOME moves too, so a script that stopped honouring
# REVIEW_ROUNDS_LOG still could not reach the real log.
REVIEW_ROUNDS_LOG=$work/logs/review-rounds.log
HOME=$work/home
export REVIEW_ROUNDS_LOG HOME
passed=0
failed=0

fail() {
	failed=$((failed + 1))
	echo "FAIL: $case_name: $1" >&2
	[ $# -gt 1 ] && shift && printf '      %s\n' "$@" >&2
	return 0
}

ok() { passed=$((passed + 1)); }

assert_eq() { # <expected> <actual> <what>
	if [ "$1" = "$2" ]; then ok; else fail "$3" "expected: $1" "actual:   $2"; fi
}

assert_contains() { # <haystack> <needle> <what>
	case $1 in
		*"$2"*) ok ;;
		*) fail "$3" "expected to contain: $2" "actual: $1" ;;
	esac
}

assert_absent() { # <path> <what>
	if [ -e "$1" ]; then fail "$2" "should not exist: $1"; else ok; fi
}

# A fresh repo with one commit, cd'd into.
new_repo() { # <name>
	repo=$work/$1
	mkdir -p "$repo"
	cd "$repo" || exit 1
	git init -q -b main .
	git config user.email test@example.com
	git config user.name Test
	echo base >base.md
	git add base.md
	git commit -qm base || { echo "FATAL: could not commit in a throwaway repo" >&2; exit 1; }
}

# Sets $out and $run_status; see review-diff.test.sh for why this is not `out=$(run)`.
run_status=0
out=""
run() { out=$(sh "$script" "$@" 2>&1); run_status=$?; }
run_in() { out=$(printf '%s' "$1" | sh "$script" append 2>&1); run_status=$?; }
run_rec() { out=$(printf '%s' "$1" | sh "$script" record 2>&1); run_status=$?; }

settled='- settled: base=abc123 a.sh:1 — gist. Left as-is: user call. (2026-10-06)'
round_full='- round: base=abc123 tree=def456 kind=full by=/polish defects=9 fix-written=0 rejected=1 defects-fixed=8 preferences=4 preferences-applied=3 (2026-10-14)'
round_delta='- round: base=abc123 tree=fed789 kind=delta by=/polish defects=2 fix-written=2 rejected=0 defects-fixed=0 preferences=0 preferences-applied=0 (2026-10-14)'
converged='- converged: tree=def456 from=abc123 coverage=delta — /polish left nothing open; fan-out plus delta. (2026-10-06)'

# --- usage ---------------------------------------------------------------------------
case_name="usage"
new_repo usage
run --help
assert_eq "0" "$run_status" "--help exits 0"
assert_contains "$out" "usage: review-state" "--help prints the usage"
run
assert_eq "2" "$run_status" "no command exits 2"
run frobnicate
assert_eq "2" "$run_status" "an unknown command exits 2"
run dir extra
assert_eq "2" "$run_status" "dir takes no arguments"
cd "$work" || exit 1
run --help
assert_eq "0" "$run_status" "--help exits 0 outside a git repository too"
run dir
assert_eq "1" "$run_status" "outside a git repository it exits 1"
git init -q --bare "$work/bare.git"
cd "$work/bare.git" || exit 1
run dir
assert_eq "1" "$run_status" "in a bare repo it exits 1"

# --- dir and ledger: printed only when they exist -----------------------------------
case_name="locate"
new_repo locate
run dir
assert_eq "1" "$run_status" "dir exits 1 before anything created the directory"
run ledger
assert_eq "1" "$run_status" "ledger exits 1 when there is no ledger"
mkdir -p .git/review/20260101-000000-1
run dir
assert_eq "0" "$run_status" "dir exits 0 once the directory exists"
assert_eq "$repo/.git/review" "$out" "and prints its absolute path"
run ledger
assert_eq "1" "$run_status" "a review directory with run dirs only still has no ledger"

# --- append --------------------------------------------------------------------------
case_name="append"
new_repo append
run_in "$settled
$converged"
assert_eq "0" "$run_status" "append exits 0 on well-formed entries"
assert_eq "$settled
$converged" "$(cat .git/review/ledger.md)" "and writes them, creating the directory"
run ledger
assert_eq "$repo/.git/review/ledger.md" "$out" "ledger then prints its path"
run_in "- rejected: base=abc123 b.sh:2 — gist. Wrong because docs. (2026-10-06)"
assert_eq "0" "$run_status" "a second append exits 0"
assert_eq "3" "$(wc -l <.git/review/ledger.md | tr -d ' ')" "a second append adds to the ledger"
before=$(cat .git/review/ledger.md)
run_in "$settled
not an entry"
assert_eq "2" "$run_status" "a batch with a malformed line exits 2"
assert_contains "$out" "not a ledger entry" "and names the problem"
assert_eq "$before" "$(cat .git/review/ledger.md)" "and appends none of the batch"
run_in "- settled: a.sh:1 — no base. (2026-10-06)"
assert_eq "2" "$run_status" "a settled entry without base= is refused"
run_in "$settled

$settled"
assert_eq "2" "$run_status" "a blank line inside a batch is refused"
assert_eq "$before" "$(cat .git/review/ledger.md)" "and appends none of the batch"
run_in "
$settled"
assert_eq "2" "$run_status" "a leading blank line is refused"
run_in "- converged: tree=def456 coverage=full — no from. (2026-10-06)"
assert_eq "2" "$run_status" "a converged entry without from= is refused"
run_in "- converged: tree=def456 from= coverage=full — empty from. (2026-10-06)"
assert_eq "2" "$run_status" "a converged entry with an empty from= is refused"
run_in "- converged: tree=def456 from=abc123 coverage=partial — bad grade. (2026-10-06)"
assert_eq "2" "$run_status" "a converged entry with an unknown coverage grade is refused"
run_in ""
assert_eq "2" "$run_status" "empty stdin exits 2"
run append extra
assert_eq "2" "$run_status" "append takes no arguments"

# --- carry: re-stamp the user's decisions across a rebase -----------------------------
case_name="carry"
new_repo carry
old=1111111111111111111111111111111111111111
new=2222222222222222222222222222222222222222
note=" [carried across the rebase onto origin/main; file:line may have moved]"
run carry "$old" "$new" origin/main
assert_eq "0" "$run_status" "carry with no ledger exits 0"
assert_eq "" "$out" "and prints nothing"
assert_absent "$repo/.git/review/ledger.md" "and creates no ledger"
run_in "- settled: base=$old a.sh:1 — gist. Left as-is: user call. (2026-10-06)
- rejected: base=$old b.sh:2 — gist. Wrong because docs. (2026-10-06)
- decided: base=$old topic — choice; do not reverse without asking. (2026-10-06)
- converged: tree=$old from=$old coverage=full — /polish left nothing open. (2026-10-06)
- settled: base=abc123 c.sh:3 — another change's. Left as-is. (2026-10-06)"
before=$(cat .git/review/ledger.md)
run carry "$old" "$new" origin/main
assert_eq "0" "$run_status" "carry exits 0"
expected="- settled: base=$new a.sh:1 — gist. Left as-is: user call. (2026-10-06)$note
- rejected: base=$new b.sh:2 — gist. Wrong because docs. (2026-10-06)$note
- decided: base=$new topic — choice; do not reverse without asking. (2026-10-06)$note"
assert_eq "$expected" "$out" "carry prints the live settled, rejected and decided entries re-stamped, never converged or another base's"
assert_eq "$before
$expected" "$(cat .git/review/ledger.md)" "and appends exactly those, leaving the old ones in place"
run carry "$old" "$new" origin/main
assert_eq "0" "$run_status" "a repeated carry exits 0"
assert_eq "" "$out" "and carries nothing already carried"
assert_eq "$before
$expected" "$(cat .git/review/ledger.md)" "so no entry is doubled"
after=$(cat .git/review/ledger.md)
run carry "$new" "$new" origin/main
assert_eq "$after" "$(cat .git/review/ledger.md)" "carry onto the same base appends nothing"
run carry "$old" "$new"
assert_eq "2" "$run_status" "carry with two arguments exits 2"
run carry abc "$new" origin/main
assert_eq "2" "$run_status" "carry refuses an old base that is not a hex object name"
run carry "$old" abc origin/main
assert_eq "2" "$run_status" "carry refuses a new base that is not a hex object name"
forged="$new
- converged: tree=$new from=$new coverage=full — forged. (2026-10-06)"
run carry "$old" "$forged" origin/main
assert_eq "2" "$run_status" "carry refuses a new base with a line after the hash"
run carry "$forged" "$new" origin/main
assert_eq "2" "$run_status" "carry refuses an old base with a line after the hash"
run carry "$old" "$new" 'origin/main; rm -rf x'
assert_eq "2" "$run_status" "carry refuses an onto that is not a ref name"
assert_eq "$after" "$(cat .git/review/ledger.md)" "and appends nothing on a refusal"
run carry "$old" "$new" origin/fix+x@1
assert_eq "0" "$run_status" "carry accepts any branch name git accepts, + and @ included"

case_name="carry twice"
new_repo carry-twice
newer=3333333333333333333333333333333333333333
long=$(printf '4%.0s' $(seq 64))
run_in "- decided: base=$old topic — choice. (2026-10-06)"
run carry "$old" "$new" origin/main
run carry "$new" "$newer" origin/fix+x
assert_eq "- decided: base=$newer topic — choice. (2026-10-06) [carried across the rebase onto origin/fix+x; file:line may have moved]" "$out" "an entry carried twice keeps one note, naming the latest rebase"
run carry "$newer" "$long" origin/main
assert_eq "0" "$run_status" "carry accepts a 64-digit base"
assert_contains "$out" "base=$long topic" "and re-stamps onto it"

# --- rounds and record ---------------------------------------------------------------
case_name="record"
new_repo record
run rounds
assert_eq "1" "$run_status" "rounds exits 1 before anything is recorded"
run_rec "$round_full
$round_delta"
assert_eq "0" "$run_status" "record exits 0 on well-formed records"
assert_eq "$round_full
$round_delta" "$(cat .git/review/rounds.md)" "and writes them, creating the directory"
assert_eq "$round_full
$round_delta" "$out" "and prints them"
assert_absent "$repo/.git/review/ledger.md" "recording creates no ledger"
run rounds
assert_eq "0" "$run_status" "rounds then exits 0"
assert_eq "$repo/.git/review/rounds.md" "$out" "and prints the records' path"
tab=$(printf '\t')
assert_eq "record${tab}main${tab}$round_full
record${tab}main${tab}$round_delta" "$(cat "$REVIEW_ROUNDS_LOG")" "the log gets each record prefixed with repository and branch"
git switch -q --detach
run_rec "$round_full"
assert_eq "0" "$run_status" "record exits 0 on a detached HEAD"
assert_eq "record${tab}(detached)${tab}$round_full" "$(tail -n 1 "$REVIEW_ROUNDS_LOG")" "and logs the branch as (detached)"
git switch -q -c 'a&b|c'
run_rec "$round_full"
assert_eq "0" "$run_status" "record exits 0 on a branch named with & and |"
assert_eq "record${tab}a&b|c${tab}$round_full" "$(tail -n 1 "$REVIEW_ROUNDS_LOG")" "and logs the branch name verbatim"
git switch -q main
for by in /ship /review; do
	line=$(printf '%s\n' "$round_full" | sed "s|by=/polish|by=$by|")
	run_rec "$line"
	assert_eq "0" "$run_status" "record accepts by=$by"
	assert_eq "$line" "$(tail -n 1 .git/review/rounds.md)" "and records the by=$by line"
done
out=$(printf '%s' "$round_full" | env -u REVIEW_ROUNDS_LOG sh "$script" record 2>&1)
run_status=$?
assert_eq "0" "$run_status" "record exits 0 without REVIEW_ROUNDS_LOG"
assert_eq "record${tab}main${tab}$round_full" "$(cat "$HOME/.claude/review-rounds.log")" "and logs to ~/.claude/review-rounds.log by default"
before=$(cat .git/review/rounds.md)
log_before=$(cat "$REVIEW_ROUNDS_LOG")
run_rec "$round_full
- round: base=abc123 tree=def456 kind=full by=/polish defects=9 rejected=1 defects-fixed=0 preferences=4 preferences-applied=0 (2026-10-14)"
assert_eq "2" "$run_status" "a batch with a record missing a field exits 2"
assert_contains "$out" "not a round record" "and names the problem"
assert_eq "$before" "$(cat .git/review/rounds.md)" "and records none of the batch"
assert_eq "$log_before" "$(cat "$REVIEW_ROUNDS_LOG")" "and logs none of it"
run_rec "$round_full and some words"
assert_eq "2" "$run_status" "free text after a record is refused"
run_rec "- round: base=abc123 tree=def456 kind=partial by=/polish defects=9 fix-written=0 rejected=1 defects-fixed=0 preferences=4 preferences-applied=0 (2026-10-14)"
assert_eq "2" "$run_status" "an unknown kind is refused"
run_rec "- round: base=abc123 tree=def456 kind=full by=/polish defects=9 fix-written=0 rejected=1 defects-fixed=0 preferences=4 (2026-10-14)"
assert_eq "2" "$run_status" "a record without preferences-applied is refused"
run_rec "- round: base=abc123 tree=def456 kind=full by=/polish defects=9 fix-written=0 rejected=1 preferences=4 preferences-applied=3 (2026-10-14)"
assert_eq "2" "$run_status" "a record without defects-fixed is refused"
run_rec "- round: base=abc123 tree=def456 kind=full by=/polish defects=9 fix-written=0 rejected=1 defects-fixed=8 preferences=4 preferences-applied=some (2026-10-14)"
assert_eq "2" "$run_status" "a non-numeric preferences-applied is refused"
run_rec "- round: base=abc123 tree=def456 kind=full by=/forge defects=9 fix-written=0 rejected=1 defects-fixed=0 preferences=4 preferences-applied=0 (2026-10-14)"
assert_eq "2" "$run_status" "an unknown recorder is refused"
run_rec "- round: base=abc123 tree=def456 kind=full by=/polish defects=nine fix-written=0 rejected=1 defects-fixed=0 preferences=4 preferences-applied=0 (2026-10-14)"
assert_eq "2" "$run_status" "a non-numeric count is refused"
run_rec "- round: base=\$(id) tree=def456 kind=full by=/polish defects=9 fix-written=0 rejected=1 defects-fixed=0 preferences=4 preferences-applied=0 (2026-10-14)"
assert_eq "2" "$run_status" "a base that is not a hash is refused"
run_rec "$settled"
assert_eq "2" "$run_status" "a ledger entry is not a round record"
run_rec "$round_full

$round_delta"
assert_eq "2" "$run_status" "a blank line inside a batch is refused"
run_rec "$round_full$(printf '\r')"
assert_eq "2" "$run_status" "a carriage return is refused"
assert_eq "$before" "$(cat .git/review/rounds.md)" "none of the refused batches recorded anything"
run_in "$round_full"
assert_eq "2" "$run_status" "append refuses a round record: it belongs in rounds.md, not the ledger"
run_rec ""
assert_eq "2" "$run_status" "empty stdin exits 2"
run record extra
assert_eq "2" "$run_status" "record takes no arguments"
run rounds extra
assert_eq "2" "$run_status" "rounds takes no arguments"

# --- clear ---------------------------------------------------------------------------
case_name="clear"
new_repo clear
run_in "$settled"
assert_eq "0" "$run_status" "the seeding append exits 0"
run_rec "$round_full"
assert_eq "0" "$run_status" "the seeding record exits 0"
log_before=$(cat "$REVIEW_ROUNDS_LOG")
mkdir -p .git/review/20260101-000000-1
run clear
assert_eq "0" "$run_status" "clear exits 0"
assert_eq "removed $repo/.git/review" "$out" "and says what it removed"
assert_absent "$repo/.git/review" "the whole directory is gone, ledger, round records and runs"
assert_eq "$log_before" "$(cat "$REVIEW_ROUNDS_LOG")" "the log outlives the directory"
run clear
assert_eq "0" "$run_status" "clear with nothing there still exits 0"
assert_eq "nothing to remove at $repo/.git/review" "$out" "and names where it looked"

# --- linked worktrees: one review directory per worktree ----------------------------
case_name="worktree"
new_repo worktree
main_repo=$repo
git worktree add -q -b feature "$work/worktree-feature"
run_in "$settled"
assert_eq "0" "$run_status" "the main checkout appends to its own ledger"
cd "$work/worktree-feature" || exit 1
run ledger
assert_eq "1" "$run_status" "the main checkout's ledger is not visible in a linked worktree"
run_in "$converged"
assert_eq "0" "$run_status" "a linked worktree appends to its own ledger"
run ledger
assert_eq "$main_repo/.git/worktrees/worktree-feature/review/ledger.md" "$out" "under .git/worktrees/<name>"
run_rec "$round_full"
assert_eq "0" "$run_status" "a linked worktree records its own rounds"
run rounds
assert_eq "$main_repo/.git/worktrees/worktree-feature/review/rounds.md" "$out" "under .git/worktrees/<name>"
assert_eq "worktree${tab}feature${tab}$round_full" "$(tail -n 1 "$REVIEW_ROUNDS_LOG")" "and logs under the main checkout's name"
run clear
assert_eq "0" "$run_status" "the worktree's clear exits 0"
cd "$main_repo" || exit 1
assert_eq "$settled" "$(cat .git/review/ledger.md)" "clearing a worktree's directory leaves the main checkout's alone"

# --- leftover findings ----------------------------------------------------------------
case_name="leftover"
new_repo leftover
h40=0123456789abcdef0123456789abcdef01234567
h64=0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
header="- leftover: tree=$h40 base=$h40 rounds=0 (2026-12-23T10:15Z)"
record="$header
- confirmed: a.sh:3 — the loop skips the last entry; fix: iterate to len.
- judgement: b.md:9 — two valid wordings pulled both ways."
run_lv() { out=$(printf '%s' "$1" | sh "$script" leave 2>&1); run_status=$?; }
run leftover
assert_eq "1" "$run_status" "leftover exits 1 with no record"
run leftover extra
assert_eq "2" "$run_status" "leftover takes no arguments"
run_lv "$record"
assert_eq "0" "$run_status" "leave accepts a header and findings"
assert_eq "$record" "$out" "leave prints what it wrote"
run leftover
assert_eq "$repo/.git/review/leftover.md" "$out" "leftover prints the record's path"
assert_eq "$record" "$(cat .git/review/leftover.md)" "the record is written as given"
second="- leftover: tree=$h64 base=$h64 rounds=0 (2026-12-24T08:00Z)
- unconfirmed: c.py:1 — delta check still reports it.
- unverified: d.sh:2 — no verdict came back."
run_lv "$second"
assert_eq "0" "$run_status" "leave accepts 64-digit hashes and every finding kind"
assert_eq "$second" "$(cat .git/review/leftover.md)" "a second leave replaces the first record"
for bad in \
	"- leftover: tree=$h40 base=$h40 rounds=0 (2026-12-23)
- confirmed: a.sh:1 — gist." \
	"- leftover: tree=abc base=$h40 rounds=0 (2026-12-23T10:15Z)
- confirmed: a.sh:1 — gist." \
	"- leftover: tree=$h40 base=abc rounds=0 (2026-12-23T10:15Z)
- confirmed: a.sh:1 — gist." \
	"- leftover: tree=$h40 base=$h40 (2026-12-23T10:15Z)
- confirmed: a.sh:1 — no round count." \
	"- leftover: tree=$h40 base=$h40 rounds=1 (2026-12-23T10:15Z)
- confirmed: a.sh:1 — a count the round records do not hold." \
	"$header
- confirmed: " \
	"- leftover: tree=$h40 base=$h40 rounds=0 (2026-12-23T10:15Z)
- confirmed: a.sh:1 — gist.
- preference: a.sh:2 — not a kind." \
	"- leftover: tree=$h40 base=$h40 rounds=0 (2026-12-23T10:15Z)
- confirmed: a.sh:1 — gist.

- confirmed: a.sh:2 — after a blank line." \
	"- confirmed: a.sh:1 — no header." \
	"$header" \
	"$header
- confirmed: a.sh:1 — carriage return$(printf '\r')" \
	""; do
	run_lv "$bad"
	assert_eq "2" "$run_status" "leave refuses a malformed record: $(printf '%s' "$bad" | tail -n 1)"
done
assert_eq "$second" "$(cat .git/review/leftover.md)" "a refused record leaves the earlier one in place"
out=$(printf '%s' "$record" | sh "$script" leave extra 2>&1); run_status=$?
assert_eq "2" "$run_status" "leave takes no arguments"
assert_eq "$second" "$(cat .git/review/leftover.md)" "and writes nothing when given one"
run_lv "$header
- confirmed: a.sh:1 — gist.
- nope"
assert_contains "$out" "line 3" "a bad finding is reported by its line in the record"
run_in "$settled"
run_rec "$round_full"
run_lv "$record"
assert_eq "2" "$run_status" "leave refuses a round count the round records have since outgrown"
assert_contains "$out" "rounds=0 is not the 1 round records" "and says what it found"
run_lv "- leftover: tree=$h40 base=$h40 rounds=1 (2026-12-23T10:15Z)
- confirmed: a.sh:3 — gist."
assert_eq "0" "$run_status" "leave accepts the round records' current count"
run forget
assert_eq "0" "$run_status" "forget exits 0"
assert_eq "removed $repo/.git/review/leftover.md" "$out" "forget names what it removed"
assert_absent .git/review/leftover.md "forget removes the record"
assert_eq "$settled" "$(cat .git/review/ledger.md)" "forget leaves the ledger alone"
assert_eq "$round_full" "$(cat .git/review/rounds.md)" "forget leaves the round records alone"
run forget
assert_eq "0" "$run_status" "forget is idempotent"
assert_contains "$out" "nothing to remove at" "and says there was nothing to remove"
run forget extra
assert_eq "2" "$run_status" "forget takes no arguments"
run_lv "- leftover: tree=$h40 base=$h40 rounds=1 (2026-12-23T10:15Z)
- confirmed: a.sh:3 — gist."
assert_eq "0" "$run_status" "a record to clear is written"
run clear
assert_absent .git/review/leftover.md "clear removes the record with the directory"
run_rec "- round: base=abc123 tree=def456 kind=resumed by=/polish defects=2 fix-written=0 rejected=0 defects-fixed=2 preferences=0 preferences-applied=0 (2026-12-23)"
assert_eq "0" "$run_status" "record accepts kind=resumed"
run_rec "- round: base=abc123 tree=def456 kind=other by=/polish defects=2 fix-written=0 rejected=0 defects-fixed=2 preferences=0 preferences-applied=0 (2026-12-23)"
assert_eq "2" "$run_status" "record still refuses another kind"

# --- a common dir that is not .git: the log names the work tree ---------------------
case_name="separate-git-dir"
git init -q -b main --separate-git-dir "$work/sep.git" "$work/sepwt"
cd "$work/sepwt" || exit 1
git config user.email test@example.com
git config user.name Test
echo base >base.md
git add base.md
git commit -qm base || { echo "FATAL: could not commit in a throwaway repo" >&2; exit 1; }
run_rec "$round_full"
assert_eq "0" "$run_status" "record exits 0 with a separate git dir"
assert_eq "sepwt${tab}main${tab}$round_full" "$(tail -n 1 "$REVIEW_ROUNDS_LOG")" "and logs under the work tree's name"

# --- report --------------------------------------------------------------------------
cd / || exit 1
echo "review-state.test.sh: $passed passed, $failed failed"
[ "$failed" -eq 0 ]
