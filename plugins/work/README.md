# work

Plan and deliver tracked work by one method, whatever the project tracks work in: week-sized projects as Now/Next/Later bets, items with Context, Acceptance Criteria and Definition of Done, a gated lifecycle from filing to done, and one task per tree.

- **The method** — [`docs/method.md`](docs/method.md): the concepts, their reasons, and which parts are fixed or tunable.
- **The always-on rules** — [`docs/rules.md`](docs/rules.md): what every session and subagent carries.
- **Per tracker** — [`docs/mappings/`](docs/mappings/): how each source holds the method, and what degrades.

## Enabling it

Enable `work@tobiassjosten` in the project's `.claude/settings.json` (see the [marketplace README](../../README.md#install)). At the first session the hook finds no `.claude/work-item-source.json` and has Claude set one up: work the binding out from the project's README, CLAUDE.md, docs and repository signals (a `backlog/` directory, a `TODO.md`, a tracker server in `.mcp.json`), ask you only for what is not documented, write the file and validate it.

If the project's own `CLAUDE.md` states the method's rules (a task workflow, an issue template, hard rules), remove them when moving onto the plugin; otherwise they apply twice and may disagree.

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
| `backend` | `todo`, `files` and `linear` are implemented; `backlog` and `jira` are planned. |
| `<backend>` | The tracker's coordinates: `todo.path`/`prefix`; `files.dir`/`projects_dir`/`prefix`; `linear.team`/`workspace`/`auth_env`; `jira.site`/`project_key`/`epic_type`/`auth_env`/`email_env`. |
| `states`, `project_states` | The tracker's names for the method's states (items: `backlog`, `todo`, `in_progress`, `in_review`, `done`, `canceled`; projects: `later`, `next`, `now`, `done`, `dropped`). Required for `linear` and `jira`; the file backends have fixed names. |
| `method` | Tunables: `timebox_days` (default 7), `labels` (default false), `report` (default false). |
| `verification` | Where the project defines its verification set, which the Definition of Done points to. |

The full rules are in [`schema/work-item-source.schema.json`](schema/work-item-source.schema.json); `work-item config validate` checks them.

**Credentials** for API-backed trackers are a personal key per developer, named by `auth_env` (`LINEAR_API_KEY` by default; an upper-case name containing the tracker's, so a committed binding can't name an unrelated secret) and looked up in the environment, then the tree's `.env.local`, then the main checkout's `.env.local`. For Linear it is a personal API key; see [the Linear mapping](docs/mappings/linear.md).

## The `work-item` CLI

On the Bash tool's PATH while the plugin is enabled. JSON out (`--format text` for people); the exit code is the contract.

| Verb | |
|---|---|
| `config show` · `config validate` | The resolved binding; its errors |
| `capabilities` | What this backend supports, and what to do instead where it can't |
| `whoami` | The current user |
| `list [--state s,…] [--project p] [--mine] [--query q] [--no-project]` | Items |
| `get <id> [--comments]` | One item, with its description and checklists |
| `create --title t [--state s] [--project p] [--blocked-by id]… [--description-stdin]` | File an item |
| `edit <id> [--title t] [--project p \| --no-project] [--description-stdin]` | Change one |
| `move <id> <state>` | Change state and read it back |
| `claim <id>` | `in_progress` and assigned to you — how the source records a claim |
| `comment <id> [--edit <comment-id>]` | Comment from stdin |
| `link <id> --blocked-by <id> [--remove]` | Blockers |
| `tick <id> <index\|text> [--uncheck]` | Tick a checklist box |
| `queue [--project p]` | The ready items in the method's order, what each now project waits on (`empty`: it has no open items), and the top next project |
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

## Hooks

- **SessionStart** (startup, resume, clear, compact): with no binding, the setup brief; with an invalid one, its errors; otherwise the always-on rules, this tree's task marker and item, the in-flight items assigned to you, and a notice whenever the board could not be read — an unreadable board must never look like an empty one.
- **SubagentStart**: the always-on rules alone, because a subagent does not see session-start context.
- **PreToolUse on `Write|Edit|NotebookEdit`, the edit gate**: refuses a write to a file a commit could carry when that file's tree is bound to no work item and is not in ad hoc mode. Silent outside a repository, inside the git directory, for ignored files, and with no valid binding (so setup can write it). Writes through Bash are not gated.
- **PreToolUse on `ExitPlanMode`, the plan gate**: refuses a plan without its bookkeeping — `work-item claim` where the source claims, and `task-marker.sh set` always — or, in a plan for several items headed by their ids (bare or linked), an item without its own under any of its headings, other than the item this tree is already bound to. In an already bound tree, refuses a plan for one other item, which needs a tree of its own, and checks the items of a plan for several. Passes in an ad hoc tree, in an already bound tree for its own item, and for a plan with "No work item applies." on a line of its own, outside every item's section and code fence.

All of them fail open: an error inside a hook, or a failing git call, never stops a session or a tool call. The gates read local state only.

## Ad hoc mode

`/work:adhoc <what>` puts this tree in ad hoc mode, for a small change or exploratory work with no item behind it: the item bookkeeping is waived, and committing on instruction, approving items and one change per tree still hold. Only the user starts it: the skill sets `disable-model-invocation`, and the rules forbid Claude binding a tree to `adhoc` itself. It ends with the tree. `/ship` does not handle an ad hoc marker yet. See [the method](docs/method.md#ad-hoc-mode).

## Development

```sh
cd plugins/work/tests && python3 -m unittest discover
```
