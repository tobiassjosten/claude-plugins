# review

Judge a change before it ships. A review here is **fanned out**: one pass prepares the diff, then parallel reviewers each take a slice of the changed files (areas) or one cross-cutting procedure (claims, tests, contracts, ux, security), their coverage is checked, and their findings are merged into one list of Issues and Nitpicks, each marked `(defect)` or `(preference)` and carrying a fix. The plugin judges and fixes; it never commits, publishes or touches a tracker — that is `delivery`'s and `work`'s.

## Commands

| Command | |
|---|---|
| `/review:change` | Review everything not yet published, then fix the findings you pick, by class, and check the fixes. |
| `/review:polish [N [M]] [target]` | Review and fix every defect, round after round, until a round finds none or N rounds are spent; record convergence so `/ship` can skip its own review. |
| `/review:pr <ref>` | Review a GitHub pull request — `123`, `repo#123`, `owner/repo#123` or a URL — and optionally post the findings to it as a comment review (never an approval). |
| `/review:verify` | Run the project's verification set (its stated checks, else its toolchain's standard ones) and report each check. |

The first three are only ever started by the user (`disable-model-invocation`). Before this plugin they were `/review`, `/polish` and `/review-pr` in the user's own skills; `/focused-review` was not carried over.

## For other plugins

Plugins reach this one only through its skills and commands:

- **Skills** — `review:fanout` (produce one complete review, full or delta), `review:fix` (apply findings and delta-check them) and `review:verify` (the verification set). The first two are hidden from the `/` menu; load them with the Skill tool.
- **Commands on PATH** — `review-diff` prepares a diff for review (`--tree` prints the working tree's snapshot hash, `--target` the publish target, `--transient` history a push would carry unread); `review-state` reads and writes the review directory, its ledger and its round records. `-h` prints each one's usage.
- **The agent** — `review:code-reviewer`, spawned by the fan-out in one role each.

`/review:polish` uses `delivery`'s worktree procedure for a target argument and its task marker for its summary, only while that plugin is enabled; without it, it polishes the tree it runs in.

## State

Per tree, in `$(git rev-parse --absolute-git-dir)/review/`: the review runs, the **ledger** of settled, rejected and decided findings and convergence records, and the **round records** of every review of the change. It belongs to one change: `/ship` deletes it after a push. `review-state record` also appends each round to `~/.claude/review-rounds.log` (or `$REVIEW_ROUNDS_LOG`), which outlives the change.

## Development

```sh
(cd plugins/review/tests && python3 -m unittest discover)  # the path guards
sh plugins/review/tests/review-diff.test.sh                # about 1.5 minutes
sh plugins/review/tests/review-state.test.sh
sh plugins/review/tests/gh-pr.test.sh
```

`make check` at the root runs them all.
