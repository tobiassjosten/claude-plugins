#!/bin/sh
# Behavioural tests for skills/review-pr/gh-pr.sh, the resolver /work:review-pr
# runs to turn the user's reference into the `gh pr` call that reads the pull
# request. A wrong turn here reads, or posts to, a different pull request, so
# every form it accepts is pinned by the exact arguments it hands gh.
#
# Run it with `make check`, or directly: sh plugins/work/tests/gh-pr.test.sh
#
# A fake gh on PATH prints its arguments one per line and answers the owner
# lookup with a fixed login; nothing here reaches GitHub.

set -u

script=$(cd "$(dirname "$0")/../skills/review-pr" && pwd)/gh-pr.sh
work=$(mktemp -d "${TMPDIR:-/tmp}/gh-pr-test.XXXXXX")
trap 'rm -rf "$work"' EXIT

mkdir "$work/bin"
cat >"$work/bin/gh" <<'EOF'
#!/bin/sh
if [ "$1 $2" = "repo view" ]; then
	echo octo
	exit 0
fi
for arg in "$@"; do printf '%s\n' "$arg"; done
EOF
chmod +x "$work/bin/gh"
PATH="$work/bin:$PATH"

passed=0 failed=0

# expect <description> <expected args, one per line> -- <script args...>
expect() {
	desc=$1 want=$2
	shift 3
	got=$(sh "$script" "$@")
	if [ "$got" = "$want" ]; then
		passed=$((passed + 1))
	else
		failed=$((failed + 1))
		printf 'FAIL: %s\n  want: %s\n  got:  %s\n' "$desc" "$(echo "$want" | tr '\n' ' ')" \
			"$(echo "$got" | tr '\n' ' ')"
	fi
}

nl='
'

expect "no reference is the current branch's PR" \
	"pr${nl}view${nl}--comments" -- view "" --comments
expect "a bare number" \
	"pr${nl}view${nl}123${nl}--comments" -- view 123 --comments
expect "a URL, its fragment stripped" \
	"pr${nl}diff${nl}https://github.com/a/b/pull/7" -- diff "https://github.com/a/b/pull/7#pullrequestreview-42"
expect "repo#N gets the current repo's owner" \
	"pr${nl}view${nl}5${nl}--repo${nl}octo/tools" -- view "tools#5"
expect "owner/repo#N passes through" \
	"pr${nl}view${nl}9${nl}--repo${nl}acme/web" -- view "acme/web#9"
expect "only the first token of the reference is used" \
	"pr${nl}view${nl}42" -- view "42 please look at the tests"
expect "a token that is no reference means the current branch's PR" \
	"pr${nl}view" -- view "focus on security"
expect "free text never reaches gh, even after a URL" \
	"pr${nl}diff${nl}https://github.com/a/b/pull/7" -- diff "https://github.com/a/b/pull/7 and more"

printf 'gh-pr.test.sh: %d passed, %d failed\n' "$passed" "$failed"
[ "$failed" -eq 0 ]
