# work

Plan, review and deliver work by one method, whatever the project tracks work in: week-sized projects as Now/Next/Later bets, items with Context, Acceptance Criteria and Definition of Done, a gated lifecycle from filing to done, one task per tree — and the review, commit and publish commands that carry a change from the tree to the default branch.

- **The method** — [`docs/method.md`](docs/method.md): the concepts, their reasons, and which parts are fixed or tunable.
- **The always-on rules** — [`docs/rules.md`](docs/rules.md): what every session and subagent carries in a project with a valid binding; [`docs/rules-always.md`](docs/rules-always.md): the tree and finish rules every session carries, bound or not.
- **Per tracker** — [`docs/mappings/`](docs/mappings/): how each source holds the method, and what degrades.

## Enabling it

Enable `work@tobiassjosten` user-wide (`enabledPlugins` in `~/.claude/settings.json`) to have the review and shipping commands in every repository, or per project in its `.claude/settings.json` (`.claude/settings.local.json` for a repository you don't commit to); see the [marketplace README](../../README.md#install). Either way, a project **opts in to tracked work** by committing its binding, `.claude/work-item-source.json`. Without one, the session-start hook says in one line that the method is off there — naming any tracker signals it sees (a `backlog/` directory, a `TODO.md`, a tracker server in `.mcp.json`) — followed by the tree and finish rules, and the gates stay silent; ask Claude to set a binding up when you want one, and it follows [`docs/setup.md`](docs/setup.md).

If the project's own `CLAUDE.md` states the method's rules (a task workflow, an issue template, hard rules), remove them when moving onto the plugin; otherwise they apply twice and may disagree.

## Commands

| Command | |
|---|---|
| `/work:shape <ideas>` | Triage a list of ideas against the board — promote, merge, fold, defer or kill each — challenge the survivors, and file each promoted one through `/work:add`. |
| `/work:add [what]` | File new work as ready items: one item, a placeholder, or a project of slices. Checks for duplicates, investigates, drafts, has `work:scrum-master` critique readiness and placement, and files only what you approve. |
| `/work:groom [shaping \| roadmap \| project]` | Propose how to shape the board's projects and order its roadmap — splits, new projects, re-slices, blocked-by, the overlap check, promotions, closing finished projects — and apply only what you approve. |
| `/work:next [id \| project \| text]` | Pick the next work item — this tree's own, in-flight work of yours left without a tree, or the top of the queue — or the one named; enter its tree, plan it, and on approval claim, bind and implement it, ending with the handoff to review. |
| `/work:forge [id \| project \| text]` | Pick, plan and implement an item through `/work:next`, harden it with `/work:polish`, and hand it to review, uncommitted. Given a project, forge its ready items in parallel, one tree each, behind one plan gate, and close the project once its done-when holds. With no argument, from the main checkout, a now project with no open items left goes first: its done-when is checked and the project closed if it holds, and that run picks no work. Ends with the project view (`/work:project`) of the item's project. |
| `/work:mill <id> …` | Run each item in turn from plan to pushed commit — `/work:next`, verification to green, `/work:ship now` — with no review. For items whose plan is the review. Ends with the project view of each project the items it started belong to. |
| `/work:adhoc <what>` | Put this tree in ad hoc mode (below). |
| `/work:project [project]` | Show a project's work — ship next, in progress, waiting on you, upcoming, backlog, and stale task markers — each item with its tree, how its last review ended where it is in flight, and the command that moves it on where one does. Read-only. |
| `/work:review` | Review everything not yet published, then fix the findings you pick, by class, and check the fixes. |
| `/work:polish [N [M]] [review] [target]` | Review and fix every defect, round after round, until a round finds none or N rounds are spent; record convergence so `/work:ship` can skip its own review, or the defects left open, which the next run resumes from instead of a new full review (`review` forces one). Ends with the project view of the bound item's project. |
| `/work:review-pr <ref>` | Review a GitHub pull request — `123`, `repo#123`, `owner/repo#123` or a URL — and optionally post the findings to it as a comment review (never an approval). |
| `/work:verify` | Run the project's verification set (its stated checks, else its toolchain's standard ones) and report each check. |
| `/work:commit` | Commit the outstanding changes as atomic commits in the project's message convention. Never pushes. |
| `/work:ship [review\|now] [target]` | Verify, commit, review what the publish would carry (or reuse `/work:polish`'s convergence record), publish by the project's branch model (rebasing onto a remote that moved, and resolving conflicts that are mechanical), watch the workflow runs, and move the bound item to done once it is on the default branch. Ends with the items it alone blocked, now unblocked, and the project view of the item's project. |
| `/work:abandon [tree]` | Remove a linked worktree whose work is dropped, after listing what that loses and asking once; return its item to the queue if you say so. |
| `/work:debrief` | At the end of a session, check that nothing it produced lives only in the conversation — decisions and their reasons, rejected alternatives, open questions, follow-ups, unverified assumptions, commitments — and that no work is left dangling; read the session's transcript after a compaction; propose a home for each gap and save only the ones you pick, keeping auto-memory for what no shared document should carry. |
| `/work:migrate [board \| repository]` | Bring a project in line with the plugin: set up its binding, check its board (parent items and topic labels included), and find the rules, skills and hooks of its own the plugin now states or replaces; apply what you approve, and record the setup it checked against. |
| `/work:release` | Draft and create a GitHub release from the default branch. |

All of them except `/work:verify` are only ever started by you (`disable-model-invocation`). Before this plugin they were the user's own `/next`, `/forge`, `/mill`, `/review`, `/polish`, `/review-pr`, `/commit`, `/ship`, `/abandon`, `/release`, `/plan-task` and `/shape`, and Lumus's own `/add-task` and `/groom`; `/focused-review` was not carried over. The hidden skills `work:fanout` (one complete review, full or delta) and `work:fix` (apply findings and delta-check them) are the procedures the review commands and `/work:ship` share, the agent `work:code-reviewer` is spawned by the fan-out in one role each, and the agent `work:scrum-master` critiques drafts for `/work:add` and analyzes the board for `/work:groom`, read-only.

The shared procedures for publishing and trees are [`docs/publish.md`](docs/publish.md) (branch model, pushing, integrating a linked worktree), [`docs/rebase.md`](docs/rebase.md) (rebasing onto a moved remote, and which conflicts it resolves), [`docs/workspace-tree.md`](docs/workspace-tree.md) (entering and targeting trees) and [`docs/workspace-hooks.md`](docs/workspace-hooks.md) (a project's own `provision` and `integrate` hook-points).

## The binding: `.claude/work-item-source.json`

Committed, so every worktree shares it. Credentials never go in it.

```json
{
  "$schema": "https://raw.githubusercontent.com/tobiassjosten/claude-plugins/main/plugins/work/schema/work-item-source.schema.json",
  "version": 1,
  "backend": "todo",
  "todo": { "path": "TODO.md" },
  "method": { "timebox_days": 7 },
  "verification": "CLAUDE.md § Verification"
}
```

| Key | Meaning |
|---|---|
| `backend` | `todo`, `files`, `linear` and `github` are implemented; `backlog` and `jira` are planned. |
| `<backend>` | The tracker's coordinates: `todo.path`/`prefix`; `files.dir`/`projects_dir`/`prefix`; `linear.team`/`workspace`/`auth_env`; `github.owner`/`repo`/`project` (optional)/`prefix`/`auth_env`; `jira.site`/`project_key`/`epic_type`/`auth_env`/`email_env`. |
| `states`, `project_states` | The tracker's names for the method's states (items: `backlog`, `todo`, `in_progress`, `in_review`, `done`, `canceled`; projects: `later`, `next`, `now`, `done`, `dropped`). Required for `linear` and `jira`. `github` needs `states` only with a Projects board (`github.project`), its milestones holding their status in fixed words; without a board its states are labels with default names; the file backends have fixed names. |
| `setup` | The plugin setup `/work:migrate` last checked the project against (default 0). Session start suggests `/work:migrate` while it is behind the plugin's; `work-item config setup` compares the two. |
| `method` | Tunables: `timebox_days` (default 7), `labels` (default false), `report` (default false). |
| `verification` | Where the project defines its verification set, which the Definition of Done points to. |

The full rules are in [`schema/work-item-source.schema.json`](schema/work-item-source.schema.json); `work-item config validate` checks them.

**Credentials** for API-backed trackers are a personal key per developer, named by `auth_env` (an upper-case name containing the tracker's, so a committed binding can't name an unrelated secret) and looked up in the environment, then the tree's `.env.local`, then the main checkout's `.env.local`. For Linear it is a personal API key, `LINEAR_API_KEY` by default; see [the Linear mapping](docs/mappings/linear.md). For GitHub it is a token with the repo scope, and the project scope for a Projects board (a fine-grained token: Issues, and Projects for a board, read and write), `GITHUB_TOKEN` by default, falling back to `gh auth token`; see [the GitHub mapping](docs/mappings/github.md).

## The `work-item` CLI

On the Bash tool's PATH while the plugin is enabled. JSON out (`--format text` for people); the exit code is the contract.

| Verb | |
|---|---|
| `config show` · `config validate` · `config setup` | The resolved binding; its errors; the setup it records against the plugin's |
| `capabilities` | What this backend supports, what to do instead where it can't, whether its items live in the repository (`in_repository`), and whether it has parent items and labels (`hierarchy`) |
| `whoami` | The current user |
| `list [--state s,…] [--project p] [--mine] [--query q] [--no-project]` | Items |
| `get <id> [--comments]` | One item, with its description and checklists |
| `create --title t [--state s] [--project p] [--blocked-by id]… [--description-stdin]` | File an item |
| `edit <id> [--title t] [--project p \| --no-project] [--description-stdin] [--no-parent] [--remove-label name]…` | Change one; the last two only where the source has a hierarchy, to undo a parent or a label |
| `move <id> <state>` | Change state and read it back |
| `claim <id>` | `in_progress` and assigned to you — how the source records a claim |
| `release <id>` | Undo a claim: unassigned and back to `todo` |
| `comment <id> [--edit <comment-id>]` | Comment from stdin |
| `link <id> --blocked-by <id> [--remove]` | Blockers |
| `tick <id> <index\|text> [--uncheck]` | Tick a checklist box |
| `queue [--project p]` | The ready items in the method's order — standalone items first (`project` null), oldest first, then the now projects' — what each now project waits on (`empty`: it has no open items), led by a `project`-null entry when standalone items are queued or claimed but none is ready, and the top next project; `--project` leaves standalone items out |
| `prepare [--check]` | What the tracker lacks for the binding — a state label, a board's status option, a team's workflow state — and, without `--check`, creates what the backend can create safely (GitHub's state labels) and reports the rest with how to add it. `{"created": [...], "missing": [...]}`, `missing` read again after creating. |
| `doctor [--project p]` | The board's breaches of the method's fixed rules, each with the rule it breaks and its fix: the exact command, or what you must decide first. A check it skips or runs only in part says why. Reports only; a board it cannot read fails with its exit code, never as one with nothing wrong. Its `tracker-setup` findings are what `prepare` would report. Parent items and labels are checked only on a source with a hierarchy (Linear, GitHub); labels only while `method.labels` is off. |
| `project list [--status s,…]` · `get` · `create --name n --status s [--done-when d] [--priority n]` · `edit` · `move <id> <status>` · `comment` | Projects |

| Exit | Meaning |
|---|---|
| 0 | ok |
| 1 | not found |
| 2 | usage, or no or invalid binding |
| 3 | unsupported by this backend — the JSON's `instead` says what to do |
| 4 | credential missing |
| 5 | credential rejected |
| 6 | backend unreachable or erroring |
| 7 | read-back mismatch: the change did not take |
| 8 | a tree's task marker is there but unreadable |

## Other commands on PATH

- `task-marker` — the per-tree binding to one work item, at `$(git rev-parse --absolute-git-dir)/task.txt`: `set`, `rebind`, `get`, `check`, `clear`, `list`, `trees`.
- `review-diff` — prepares a diff for review (`--tree` prints the working tree's snapshot hash, `--target` the publish target, `--from` the base auto mode reviews from, `--transient` history a push would carry unread).
- `review-state` — reads and writes the review directory, its ledger, its round records and its leftover findings.
- `push-runs` — finds the GitHub workflow runs a push started, and watches one.
- `landing` — the landing lock that lets several `/work:ship` sessions land from their own trees one at a time through the one main checkout, held by the Claude session process (pid and start time) and taken over once that session is gone; it also runs the generic route's fast-forward and push, restoring a failed push to the recorded commit rather than `ORIG_HEAD`, and logs what landed so an overtaken ship's rebase does not spend its budget.
- `rebase-onto` — rebases onto an `origin/` ref with rerere off and diff3 conflict markers, taking no other option: the one rebase `/work:ship` is allowed to start.
- `undeclared-ignored` — lists the gitignored entries removing a tree would delete that nothing declares disposable: what `/work:ship` asks about before it removes a tree.
- `project-view` — one project's items by section, from the board, the task markers and the review records, with the command that moves each on where one does: what `/work:project` shows (`--format json` for callers). With no project named it takes, in a linked worktree, the project of the item the tree is bound to; otherwise the one project this repository's trees hold, else the one project that is now. `--item <id>` shows that item's project instead, and nothing for an item in no project (`{"project": null}` with `--format json`): how `/work:forge`, `/work:polish`, `/work:ship` and `/work:mill` end their reports. It exits 2 with `choices` when several could be meant, and without them when none can.
- `session-transcript` — what a Claude Code session's own transcript records: `status <session-id>` whether and when the conversation was compacted, `text <session-id>` the conversation's text before the last compaction (`--all` for all of it), in parts (`--part K`), each entry opening with who it is from and its further lines indented. What `/work:debrief` reads to recover what a compaction summary dropped.
- `work-status` — the work segment for a status line (below).

`-h` prints each one's usage.

## Status line

A plugin cannot set Claude Code's status line, but `work-status` prints the part of one this plugin knows about, for your own status line script to paste in: `◆ ID title` for the item this tree is bound to (red, as `◆ ID @branch` or `◆ ?`, when the marker names another branch or no ID), and in a main checkout `⇡ a b c` for the task trees under `.claude/worktrees/` still holding work. One line or nothing, always exit 0, ANSI colours unless `--plain`; `--title-max N` clips the title (default 40). Tracker text is cleaned of control and bidi characters first.

The status line command gets neither `CLAUDE_PLUGIN_ROOT` nor, as documented, the plugin's `bin/` on its PATH, and an installed plugin's directory changes with each version. So the SessionStart hook records the current `bin/` in `~/.claude/work-plugin-bin`, and a status line finds the command there. It is one file for the machine, and the last session to start wins: a session that loads the plugin from a checkout (`--plugin-dir`, or a marketplace added from a local path) points every session's status line at that checkout's `bin/` until another session starts.

```bash
work_status=$(command -v work-status || printf '%s/work-status' "$(cat ~/.claude/work-plugin-bin 2>/dev/null)")
segment=$([ -x "$work_status" ] && "$work_status" --dir "$cwd")
```

`$cwd` is the session's working directory from the JSON the status line receives on stdin (`.workspace.current_dir`). A caller that prints through `printf '%b'` doubles the segment's backslashes first: `${segment//\\/\\\\}`.

## Settings worth adding

`/work:abandon` pre-approves the commands that destroy a tree's work, because its single question — after it has listed everything the removal would lose — is what licenses them. For a second prompt from the harness on the forced forms, keep them as `ask` rules in your own `~/.claude/settings.json`:

```json
{
  "permissions": {
    "ask": ["Bash(git worktree remove --force:*)", "Bash(git branch -D:*)", "Bash(git worktree unlock:*)"]
  }
}
```

`/work:ship` likewise pre-approves `work-item comment` and `work-item move`, so the note it posts and the move to done reach the tracker without a prompt once its gates have passed.

`/work:mill` pre-approves more, so that few prompts remain past each item's plan: the tracker writes `work-item claim`, `tick`, `release`, `move` and `comment`, and the git writes `commit`, `merge --ff-only`, `worktree remove` and `stash push`, among the rest of `/work:ship`'s and `/work:commit`'s grants. It grants no `git push` and no `integrate` call, and `/work:ship` runs `provision teardown` by an absolute path no grant matches, so a branch's push, a landing's hook and a tree's teardown still prompt unless your settings allow them. One push is pre-approved: `/work:ship` and `/work:mill` grant `landing`, so on the generic integration route the push of the default branch, which `landing land` runs under the landing lock, goes without a prompt — a prompt there would hold the lock, and every other ship shipping in parallel, until answered. Keep `Bash(landing land:*)` as an `ask` rule to be prompted for it anyway, and likewise any of the pre-approved commands above.

## State

Per tree, in `$(git rev-parse --absolute-git-dir)/`: the task marker (`task.txt`); in the main checkout, `dirty-notice`, the hash of the uncommitted set the Stop hook last reported, removed once the checkout is clean; and the review directory (`review/`) with the review runs, the **ledger** of settled, rejected and decided findings and convergence records, and the **round records** of every review of the change, and the **leftover findings** a `/work:polish` run left open for the next one to resume from. The review directory belongs to one change: `/work:ship` deletes it after a push. Per repository, in the common git directory (`git rev-parse --git-common-dir`): the landing lock `landing.lock`, a symbolic link naming its holder, and `landings`, the log of the last 200 landings made under it. `review-state record` also appends each round to `~/.claude/review-rounds.log` (or `$REVIEW_ROUNDS_LOG`), which outlives the change.

## Hooks

- **SessionStart** (startup, resume, clear, compact): with no binding, one line saying the method is off here and that `/work:migrate` sets one up, then the tree and finish rules (`docs/rules-always.md`) — 12 lines at most together — plus this tree's task marker if it has one; with an invalid binding, its errors, then the tree and finish rules; otherwise the always-on rules (`docs/rules.md`) followed by the tree and finish rules, this tree's task marker and item, the in-flight items assigned to you, and a notice whenever the board could not be read — an unreadable board must never look like an empty one — and, while the binding's `setup` is behind the plugin's, a line suggesting `/work:migrate`. In a main checkout, in every case, the task trees under `.claude/worktrees/` still holding uncommitted or unpublished work. It also keeps `~/.claude/work-plugin-bin` naming the plugin's `bin/`, for a status line (above).
- **SubagentStart**: in a project with a valid binding, the always-on rules and the tree and finish rules alone, because a subagent does not see session-start context; nothing without one.
- **PreToolUse on `Write|Edit|NotebookEdit`, the edit gate**: refuses a write to a file a commit could carry when that file's tree is bound to no work item and is not in ad hoc mode. Silent outside a repository, inside the git directory, for ignored files, and with no valid binding (so setup can write it). Writes through Bash are not gated; the Stop hook reports what they leave in an unbound main checkout of a project that isolates its work in trees.
- **PreToolUse on `ExitPlanMode`, the plan gate**: refuses a plan without its bookkeeping — `work-item claim` where the source claims, and `task-marker set` always — or, in a plan for several items headed by their ids (bare or linked), an item without its own under any of its headings, other than the item this tree is already bound to. In an already bound tree, refuses a plan for one other item, which needs a tree of its own, and checks the items of a plan for several. Passes in an ad hoc tree, in an already bound tree for its own item, and for a plan with "No work item applies." on a line of its own, outside every item's section and code fence.
- **Stop**: in a session in the main checkout of a project with a valid binding that isolates its work in trees (a `.claude/workspace/provision` or `integrate` hook-point, or a root `CLAUDE.md` or `AGENTS.md` that mentions worktrees — a word match), while that checkout is bound to no item and not in ad hoc mode, a non-blocking notice naming what `git status --untracked-files=all` finds uncommitted there, with the way on: `/work:adhoc` or `/work:next`, which asks whether those files are the work and, if they are, continues it in place in the main checkout; or discard them. A `todo` or `files` board's own files are left out, since the board skills leave those writes for you to commit. It closes the gap the edit gate leaves: writes through Bash, which it cannot see, and which would otherwise sit in no tree, missing from every new tree and from any tree's shipping. A dirty set is reported once — its hash is kept in the git directory as `dirty-notice` — and again only when it changes, or after the checkout has been clean. Silent in a linked worktree, so one session's work does not echo into every other's.

All of them fail open: an error inside a hook, or a failing git call, never stops a session or a tool call. The gates read local state only.

## Ad hoc mode

`/work:adhoc <what>` puts this tree in ad hoc mode, for a small change or exploratory work with no item behind it: the item bookkeeping is waived, and committing on instruction, approving items and one change per tree still hold. Only the user starts it: the skill sets `disable-model-invocation`, and the rules forbid Claude binding a tree to `adhoc` itself. It ends with the tree, or, in the main checkout, when `/work:ship` publishes the change. See [the method](docs/method.md#ad-hoc-mode).

## Development

```sh
(cd plugins/work/tests && python3 -m unittest discover)   # the Python suite, incl. the path guards
sh plugins/work/tests/review-diff.test.sh                  # about 1.5 minutes
sh plugins/work/tests/review-state.test.sh
sh plugins/work/tests/task-marker.test.sh
sh plugins/work/tests/push-runs.test.sh
sh plugins/work/tests/gh-pr.test.sh
```

`make check` at the root runs them all.
