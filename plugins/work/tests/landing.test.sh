#!/bin/sh
# Behavioural tests for bin/landing — the lock that serializes landings from
# several /work:ship sessions in one main checkout, and the generic route's
# landing it runs under that lock. The cases run in throwaway repos under
# $TMPDIR, with a local bare repo as origin; WORK_LANDING_SESSION names each
# case's holder, since the suite itself may run under a Claude session.
#
# Run it with `make check`, or directly: sh plugins/work/tests/landing.test.sh
set -u

GIT_CONFIG_GLOBAL=/dev/null
GIT_CONFIG_SYSTEM=/dev/null
LC_ALL=C
export GIT_CONFIG_GLOBAL GIT_CONFIG_SYSTEM LC_ALL
unset GIT_DIR GIT_WORK_TREE WORK_LANDING_SESSION

script=$(cd "$(dirname "$0")/../bin" && pwd)/landing
tmp=$(mktemp -d "${TMPDIR:-/tmp}/landing-test.XXXXXX")
sleepers=
trap 'for p in $sleepers; do { kill "$p"; wait "$p"; } 2>/dev/null; done; rm -rf "$tmp"' EXIT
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

# A bare origin and a main checkout on main with one pushed commit.
setup() { # <name>
	git init -q --bare --initial-branch=main "$tmp/$1.git"
	git clone -q "$tmp/$1.git" "$tmp/$1" 2>/dev/null
	cd "$tmp/$1" || exit 1
	git config user.email test@example.com
	git config user.name Test
	commit base.md base base
	git push -q origin main
}

# A branch off main with one commit touching its own file, left unchecked-out.
branch() { # <name>
	git switch -q -c "$1" main
	commit "$1.md" "$1" "$1"
	git switch -q main
}

# A process that stands in for a live Claude session; its pid goes in $pid.
# Run it directly, never in $(...): the substitution would wait for it.
sleeper() {
	sleep 120 >/dev/null 2>&1 &
	pid=$!
	sleepers="$sleepers $pid"
}

run() { out=$("$script" "$@" 2>&1); status=$?; }

# --- the lock ---------------------------------------------------------------

setup lock
sleeper
s1=$pid
sleeper
s2=$pid

WORK_LANDING_SESSION=$s1 run acquire --wait 0
check 0 "$status" "acquire on a free lock"
WORK_LANDING_SESSION=$s1 run acquire --wait 0
check 0 "$status" "acquire again by the same holder"
WORK_LANDING_SESSION=$s2 run acquire --wait 1
check 1 "$status" "acquire while a live session holds it"
case $out in *"pid $s1"*) r=named ;; *) r="$out" ;; esac
check named "$r" "a busy acquire names the holder"
WORK_LANDING_SESSION=$s2 run release
check 1 "$status" "release by another session while the holder lives"
WORK_LANDING_SESSION=$s1 run status
case $out in "held pid $s1"*) r=held ;; *) r="$out" ;; esac
check held "$r" "status names the live holder"

kill "$s1" 2>/dev/null
wait "$s1" 2>/dev/null
WORK_LANDING_SESSION=$s2 run status
case $out in stale*) r=stale ;; *) r="$out" ;; esac
check stale "$r" "status of a lock whose holder is gone"
WORK_LANDING_SESSION=$s2 run acquire --wait 0
check 0 "$status" "a lock whose holder is gone is taken over"
case $out in *"took over"*) r=took ;; *) r="$out" ;; esac
check took "$r" "the takeover is reported"
WORK_LANDING_SESSION=$s2 run release
check 0 "$status" "release by the holder"
check free "$(WORK_LANDING_SESSION=$s2 "$script" status | head -n 1)" "free after release"

WORK_LANDING_SESSION=$s2 run land --branch main --default main
check 2 "$status" "land without the lock"
WORK_LANDING_SESSION=$s2 run release
check 0 "$status" "release of a free lock"
WORK_LANDING_SESSION=$s2 run acquire --wait abc
check 2 "$status" "acquire with a --wait that is not whole seconds"
rm -f .git/landings
"$script" overtaken --from "$(git rev-parse main)" --to "$(git rev-parse main~0)"
check 0 $? "overtaken: no log, and nothing moved"
commit moved.md moved moved
"$script" overtaken --from "$(git rev-parse main~1)" --to "$(git rev-parse main)"
check 1 $? "overtaken: no log"

# A live process whose start time differs from the lock's is a reused pid,
# not the holder: the lock is stale and taken over.
gitdir=$(pwd)/.git
ln -s "$s2;Thu Jan 1 00:00:00 1970;0;ship of old" "$gitdir/landing.lock"
WORK_LANDING_SESSION=$s2 run status
case $out in "stale ship of old, pid $s2"*) r=stale ;; *) r="$out" ;; esac
check stale "$r" "status: a reused pid is stale, with its label"
sleeper
s3=$pid
WORK_LANDING_SESSION=$s3 run acquire --wait 0
check 0 "$status" "acquire takes over a lock whose pid was reused"
WORK_LANDING_SESSION=$s3 run release

# A takeover in progress, marked by the guard directory, makes another taker
# back off; a guard left by a taker that died is cleared after a minute.
ln -s "$s1;Thu Jan 1 00:00:00 1970;0;" "$gitdir/landing.lock"
mkdir "$gitdir/landing.lock.takeover"
WORK_LANDING_SESSION=$s3 run acquire --wait 0
check 1 "$status" "acquire backs off from a takeover in progress"
check "$s1;Thu Jan 1 00:00:00 1970;0;" "$(readlink "$gitdir/landing.lock")" "the stale lock is left to the takeover in progress"
touch -t 200001010000 "$gitdir/landing.lock.takeover"
WORK_LANDING_SESSION=$s3 run acquire --wait 2
check 0 "$status" "acquire clears a guard its taker left, then takes over"
check no "$( [ -d "$gitdir/landing.lock.takeover" ] && echo yes || echo no)" "the abandoned guard is gone"
WORK_LANDING_SESSION=$s3 run release

# Lock text is data: a holder field that is not digits never reaches shell
# arithmetic, and such a lock counts as stale.
ln -s "x;y;a[\$(touch $tmp/ran)];z" "$gitdir/landing.lock"
WORK_LANDING_SESSION=$s3 run status
check no "$( [ -e "$tmp/ran" ] && echo yes || echo no)" "status never evaluates lock text"
case $out in stale*) r=stale ;; *) r="$out" ;; esac
check stale "$r" "status: lock text that is not a holder is stale"
rm -f "$gitdir/landing.lock"

# A holder that releases between a failed link and the read of its lock has
# freed it: acquire takes it rather than report no lock there. A readlink shim
# stands in for that release, removing the lock on its first call.
mkdir "$tmp/shim"
cat >"$tmp/shim/readlink" <<EOF
#!/bin/sh
if [ ! -e "$tmp/shim/released" ]; then
	: >"$tmp/shim/released"
	rm -f "\$1"
	exit 1
fi
exec "$(command -v readlink)" "\$@"
EOF
chmod +x "$tmp/shim/readlink"
WORK_LANDING_SESSION=$s2 run acquire --wait 0
out=$(PATH=$tmp/shim:$PATH WORK_LANDING_SESSION=$s3 "$script" acquire --wait 0 2>&1)
status=$?
check 0 "$status" "acquire takes a lock released between its link and its read"
case $(WORK_LANDING_SESSION=$s3 "$script" status) in "held pid $s3"*) r=held ;; *) r=other ;; esac
check held "$r" "the lock released mid-acquire is held by the new taker"
WORK_LANDING_SESSION=$s3 run release

# A lock that changes hands now and then during a wait never adds up to the
# limit on reads that find no lock: a successful read starts the count again.
# This shim fails every other read, leaving the lock in place, so a wait of a
# few seconds meets more failed reads than the limit, never two in a row.
mkdir "$tmp/flaky"
cat >"$tmp/flaky/readlink" <<EOF
#!/bin/sh
n=\$((\$(cat "$tmp/flaky/count" 2>/dev/null || echo 0) + 1))
echo "\$n" >"$tmp/flaky/count"
[ \$((n % 2)) -eq 1 ] && exit 1
exec "$(command -v readlink)" "\$@"
EOF
chmod +x "$tmp/flaky/readlink"
WORK_LANDING_SESSION=$s2 run acquire --wait 0
out=$(PATH=$tmp/flaky:$PATH WORK_LANDING_SESSION=$s3 "$script" acquire --wait 6 2>&1)
status=$?
check 1 "$status" "acquire stays busy through intermittent failed reads"
check yes "$( [ "$(cat "$tmp/flaky/count")" -gt 10 ] && echo yes || echo no)" "the flaky reads outnumbered the limit"
WORK_LANDING_SESSION=$s2 run release

# Something at the lock path that is not a landing lock is neither replaced
# nor waited on: acquire stops at once, whatever its --wait, and says so.
: >"$gitdir/landing.lock"
started_at=$(date +%s)
WORK_LANDING_SESSION=$s3 run acquire --wait 10
check 2 "$status" "acquire stops on a lock path it cannot link or read"
check yes "$( [ $(($(date +%s) - started_at)) -lt 5 ] && echo yes || echo no)" "acquire stops on it before its wait runs out"
case $out in *"something that is not a landing lock is there"*) r=named ;; *) r="$out" ;; esac
check named "$r" "acquire says what blocks the lock path"
rm -f "$gitdir/landing.lock"
mkdir "$gitdir/landing.lock"
WORK_LANDING_SESSION=$s3 run acquire --wait 0
check 2 "$status" "acquire stops on a directory at the lock path"
check "" "$(ls "$gitdir/landing.lock")" "acquire leaves no link inside a directory at the lock path"
rmdir "$gitdir/landing.lock"
mkdir "$tmp/elsewhere"
ln -s "$tmp/elsewhere" "$gitdir/landing.lock"
WORK_LANDING_SESSION=$s3 run acquire --wait 0
check 2 "$status" "acquire stops on a link to a directory at the lock path"
check "" "$(ls "$tmp/elsewhere")" "acquire leaves no link inside a directory the lock path points to"
rm -f "$gitdir/landing.lock"

# --for labels the holder for whoever waits.
WORK_LANDING_SESSION=$s3 "$script" acquire --wait 0 --for 'ship of feature' >/dev/null 2>&1
WORK_LANDING_SESSION=$s2 run acquire --wait 0
case $out in *"held by another session: ship of feature, pid $s3"*) r=named ;; *) r="$out" ;; esac
check named "$r" "a busy acquire names the holder's label"
WORK_LANDING_SESSION=$s2 run land --branch main --default main
case $out in *"held by another session"*) r=live ;; *) r="$out" ;; esac
check live "$r" "land names a live holder"
kill "$s3" 2>/dev/null
wait "$s3" 2>/dev/null
WORK_LANDING_SESSION=$s2 run land --branch main --default main
check 2 "$status" "land under a lock whose holder is gone"
case $out in *"its holder is gone"*) r=gone ;; *) r="$out" ;; esac
check gone "$r" "land says the holder is gone"
WORK_LANDING_SESSION=$s2 run release
check 0 "$status" "release of a lock whose holder is gone"

# Without WORK_LANDING_SESSION the holder is found by walking up from the
# command, so separate invocations from one parent share it.
out=$(sh -c '"$1" acquire --wait 0 && "$1" status && "$1" release' sh "$script" 2>&1)
check 0 $? "the holder walk: acquire, status and release from one parent"
check free "$("$script" status | head -n 1)" "the holder walk: free afterwards"

# --- land outcomes ----------------------------------------------------------

setup outcomes
sleeper
s=$pid
export WORK_LANDING_SESSION=$s
"$script" acquire --wait 0 >/dev/null 2>&1

# Landed: main fast-forwards and is pushed.
branch one
before=$(git rev-parse main)
run land --branch one --default main
check 0 "$status" "land: exit status of a landing"
check "result: landed" "$(printf '%s\n' "$out" | tail -n 1)" "land: result of a landing"
check "$(git rev-parse one)" "$(git rev-parse origin/main)" "land: origin has the branch"
check "$(git rev-parse one)" "$(git rev-parse main)" "land: main has the branch"
"$script" overtaken --from "$before" --to "$(git rev-parse one)"
check 0 $? "overtaken: one logged landing"

# Refused push: a pre-receive hook rejects it. main is reset to the recorded
# commit even though ORIG_HEAD was rewritten meanwhile, as another session's
# merge would.
branch two
recorded=$(git rev-parse main)
printf '#!/bin/sh\nexit 1\n' >"$tmp/outcomes.git/hooks/pre-receive"
chmod +x "$tmp/outcomes.git/hooks/pre-receive"
# This checkout's pre-push hook runs after the fast-forward, before the push:
# there it points ORIG_HEAD elsewhere.
printf '#!/bin/sh\ngit update-ref ORIG_HEAD %s\n' "$(git rev-parse one~1)" \
	>.git/hooks/pre-push
chmod +x .git/hooks/pre-push
run land --branch two --default main
check 10 "$status" "land: a rejected push is refused"
check "result: refused" "$(printf '%s\n' "$out" | tail -n 1)" "land: result of a rejected push"
check "$recorded" "$(git rev-parse main)" "land: main reset to the recorded commit, not ORIG_HEAD"
check "$recorded" "$(git rev-parse origin/main)" "land: nothing pushed"
rm -f "$tmp/outcomes.git/hooks/pre-receive" .git/hooks/pre-push

# Retry: origin moved after the checks, so the push is rejected as non-fast-
# forward and the moved tip is not in the branch.
git clone -q "$tmp/outcomes.git" "$tmp/other" 2>/dev/null
(
	cd "$tmp/other" || exit 1
	git config user.email test@example.com
	git config user.name Test
	commit other.md other other
	git push -q origin main
)
run land --branch two --default main
check 11 "$status" "land: a moved remote asks for a retry"
check "result: retry" "$(printf '%s\n' "$out" | tail -n 1)" "land: result of a moved remote"
check "$recorded" "$(git rev-parse main)" "land: main restored after a moved remote"

# Refused fast-forward: main has moved past the branch's base.
git merge -q --ff-only origin/main
run land --branch two --default main
check 10 "$status" "land: a declined fast-forward is refused"
check "result: refused" "$(printf '%s\n' "$out" | tail -n 1)" "land: result of a declined fast-forward"
check "$(git rev-parse origin/main)" "$(git rev-parse main)" "land: main unchanged after a declined fast-forward"

# overtaken: a foreign commit breaks the chain.
"$script" overtaken --from "$before" --to "$(git rev-parse origin/main)"
check 1 $? "overtaken: a commit no landing logged"

# Landed anyway: the push reports failure after it landed. The pre-push hook
# pushes the tip itself, then fails the push it was called for.
branch three
recorded=$(git rev-parse main)
tip=$(git rev-parse three)
printf '#!/bin/sh\ngit push --no-verify -q origin %s:refs/heads/main\nexit 1\n' "$tip" \
	>.git/hooks/pre-push
chmod +x .git/hooks/pre-push
run land --branch three --default main
check 0 "$status" "land: a failed push that landed anyway"
check "result: landed" "$(printf '%s\n' "$out" | tail -n 1)" "land: result of a push that landed anyway"
check "$recorded" "$(git rev-parse main)" "land: main left at the recorded commit after landing anyway"
check "$tip" "$(git rev-parse origin/main)" "land: origin has the tip after landing anyway"
"$script" overtaken --from "$recorded" --to "$tip"
check 0 $? "land: a push that landed anyway is logged"
git merge -q --ff-only origin/main

# Unknown: the push fails and so does the fetch that would check it.
branch four
recorded=$(git rev-parse main)
printf '#!/bin/sh\nmv %s %s\nexit 1\n' "$tmp/outcomes.git" "$tmp/outcomes.away" \
	>.git/hooks/pre-push
run land --branch four --default main
check 12 "$status" "land: a failed push whose check fails"
check "result: unknown" "$(printf '%s\n' "$out" | tail -n 1)" "land: result of an unknown outcome"
check "$recorded" "$(git rev-parse main)" "land: main restored before an unknown outcome"
mv "$tmp/outcomes.away" "$tmp/outcomes.git"

# Failure: the push fails and the reset is refused, since the hook left an
# uncommitted edit to a file the reset would change.
printf '#!/bin/sh\necho edited >four.md\nexit 1\n' >.git/hooks/pre-push
run land --branch four --default main
check 1 "$status" "land: a failed push whose reset is refused"
check "result: failure" "$(printf '%s\n' "$out" | tail -n 1)" "land: result of a refused reset"
case $out in *"could not be reset to $recorded"*) r=named ;; *) r="$out" ;; esac
check named "$r" "land: a refused reset names the commit to restore"
rm -f .git/hooks/pre-push
git checkout -q -- four.md
git reset -q --keep "$recorded"

# record: logs a landing under the lock, with abbreviated commits made whole.
c1=$(git rev-parse main~1)
c2=$(git rev-parse main)
run record --from "$(git rev-parse --short main~1)" --to "$(git rev-parse --short main)"
check 0 "$status" "record: under the lock"
"$script" overtaken --from "$c1" --to "$c2"
check 0 $? "record: overtaken follows a recorded landing"
run record --from nosuchcommit --to "$c2"
check 2 "$status" "record: a --from that is not a commit"
"$script" release >/dev/null 2>&1
run record --from "$c1" --to "$c2"
check 2 "$status" "record: without the lock"
"$script" overtaken --from "$c2" --to "$c2"
check 0 $? "overtaken: from and to the same commit"

# The log keeps its last 200 landings.
"$script" acquire --wait 0 >/dev/null 2>&1
i=0
while [ "$i" -lt 205 ]; do
	"$script" record --from "$c1" --to "$c2"
	i=$((i + 1))
done
check 200 "$(wc -l <.git/landings | tr -d ' ')" "the log is trimmed to 200 landings"

# land's usage errors.
git switch -q four
run land --branch four --default main
check 2 "$status" "land: not on the default branch"
git switch -q main
run land --branch nosuch --default main
check 2 "$status" "land: a branch that does not exist"
run land --branch four --default 'bad..name'
check 2 "$status" "land: a default that is not a branch name"
"$script" release >/dev/null 2>&1
unset WORK_LANDING_SESSION

# --- two landings at once ----------------------------------------------------

setup race
branch a
branch b
base=$(git rev-parse main)
# Each lander: wait for the lock, sync, rebase its branch if origin moved,
# land, release. Its busy acquires, its taking of the lock, its landing and
# the moment before it releases are lines in the one log, in the order taken,
# so the checks read the ordering the lock imposed from the log itself.
# A lander logs each busy acquire, and any other exit before it stops. The
# first in holds the lock until the other has logged a busy acquire, so the
# second is seen to wait, not timed to.
cat >"$tmp/lander.sh" <<'EOF'
WORK_LANDING_SESSION=$$
export WORK_LANDING_SESSION
cd "$1" || exit 1
while :; do
	out=$("$2" acquire --wait 1 2>&1)
	status=$?
	case $status in
	0) break ;;
	1) echo "$3 busy" >>"$4" ;;
	*)
		printf '%s acquire %s: %s\n' "$3" "$status" "$out" >>"$4"
		exit 2
		;;
	esac
done
echo "$3 in" >>"$4"
i=0
while ! grep -q -v "^$3 " "$4" && [ "$i" -lt 30 ]; do
	sleep 1
	i=$((i + 1))
done
git fetch -q origin
git merge -q --ff-only origin/main
if ! git merge-base --is-ancestor origin/main "$3"; then
	git -c core.editor=true rebase -q main "$3" >/dev/null 2>&1
	git switch -q main
fi
"$2" land --branch "$3" --default main >/dev/null 2>&1
echo "$3 landed $?" >>"$4"
echo "$3 out" >>"$4"
"$2" release >/dev/null 2>&1
EOF
# Each lander rebases its own branch in the one checkout, as the race is about
# the landing, not the rebase; the lock serializes both here.
sh "$tmp/lander.sh" "$tmp/race" "$script" a "$tmp/race.log" &
p1=$!
sh "$tmp/lander.sh" "$tmp/race" "$script" b "$tmp/race.log" &
p2=$!
wait "$p1" "$p2"
check "" "$(grep ' acquire ' "$tmp/race.log")" "race: no acquire failed"
check 2 "$(grep -c ' landed 0$' "$tmp/race.log")" "race: both landed"
check "$(git rev-parse origin/main)" "$(git rev-parse main)" "race: main equals origin/main"
# The log with busy lines dropped must read: one lander in, landed, out, then
# the other in, landed, out; and the second must have logged a busy acquire
# before its in.
first=$(awk '$2 == "in" { print $1; exit }' "$tmp/race.log")
second=$(awk -v f="$first" '$2 == "in" && $1 != f { print $1; exit }' "$tmp/race.log")
steps=$(awk '$2 != "busy" { printf "%s %s;", $1, $2 }' "$tmp/race.log")
check "$first in;$first landed;$first out;$second in;$second landed;$second out;" "$steps" "race: the landings did not overlap"
waited=$(awk -v s="$second" '$1 == s && $2 == "busy" { b = 1 } $1 == s && $2 == "in" { print (b ? "waited" : "did not wait"); exit }' "$tmp/race.log")
check waited "$waited" "race: the second waited for the first to release"
check free "$("$script" status | head -n 1)" "race: the lock is free afterwards"
"$script" overtaken --from "$base" --to "$(git rev-parse origin/main)"
check 0 $? "race: the move from the base is all logged landings"

printf 'landing: %d passed, %d failed\n' "$passed" "$failed"
[ "$failed" -eq 0 ]
