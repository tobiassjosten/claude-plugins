# tobiassjosten — Claude Code plugins

A Claude Code plugin marketplace. Each plugin carries one way of working — how a change gets from idea to the default branch, how a project documents itself, how its code is designed and written — and lives here once, so a project opts in by enabling the plugin rather than by writing the rules into its own files.

| Plugin | What it carries | Enable | Status |
|---|---|---|---|
| [`work`](plugins/work/) | The method, the `work-item` CLI over every tracker, the rule hooks and gates, `/work:adhoc`; reviewing (`/work:review`, `/work:polish`, `/work:review-pr`, `/work:verify`) and delivering (`/work:commit`, `/work:ship`, `/work:abandon`, `/work:release`), checking a session can close (`/work:debrief`), the task marker and the worktree procedures, planning (`/work:shape`, `/work:add`, `/work:groom`), running work (`/work:next`, `/work:forge`, `/work:mill`), seeing a project's state (`/work:project`) and moving a project onto it (`/work:migrate`) | user-wide or per project | enabled |
| [`docs`](plugins/docs/) | The documentation standard (`docs:approach`) — small single-topic pages under `docs/`, precise indexes, thin `CLAUDE.md` files — and `/docs:init`, which points a project at it | per project, through `/docs:init`, or user-wide | available |
| [`code`](plugins/code/) | How code is designed and written — methods such as `ddd`, `hexagonal` and `solid` that a repository declares in `.claude/code-methods.json` — `/code:adopt`, which writes the declaration, and `code-methods`, which lists the methods and validates it | per project, or user-wide | in development |

Each plugin stands alone and is enabled on its own. Within one, the parts may lean on each other's files: `work`'s shipping runs its review, the review targets trees and names the task marker, and the method's gates read that marker. Across plugins, one reaches another only through its skills and its `bin/` commands, never its files, because `${CLAUDE_PLUGIN_ROOT}` names a plugin's own directory only; and where it uses another plugin, it detects the absence and degrades rather than assuming it.

## Install

Register the marketplace and install a plugin from the project's checkout, at project scope, so everyone working on it gets the same:

```sh
claude plugin marketplace add tobiassjosten/claude-plugins --scope project
claude plugin install work@tobiassjosten --scope project
```

Inside a session, `/plugin marketplace add` and `/plugin install` do the same and ask for the scope. `--scope user` writes `~/.claude/settings.json` instead, and `--scope local` the uncommitted `.claude/settings.local.json`. The commands do not set `autoUpdate`, so add it by hand; the project's committed `.claude/settings.json` then holds:

```json
{
  "extraKnownMarketplaces": {
    "tobiassjosten": {
      "source": { "source": "github", "repo": "tobiassjosten/claude-plugins" },
      "autoUpdate": true
    }
  },
  "enabledPlugins": {
    "work@tobiassjosten": true
  }
}
```

The marketplace applies once the folder is trusted. A project-level `false` overrides a user-level `true`, and `.claude/settings.local.json` overrides both, for opting out of a project-enabled plugin on one machine.

To move a project onto `work`, install it as above and run `/work:migrate`. A project that isolates its work in worktrees needs one detour: the project-scope settings are themselves a committed change, so they belong in a tree, and `/work:adhoc`, which opens one, needs the plugin first. So in the main checkout, both commands at local scope:

```sh
claude plugin marketplace add tobiassjosten/claude-plugins --scope local
claude plugin install work@tobiassjosten --scope local
```

Then start `/work:adhoc`, run the two project-scope commands in the tree it opens, run `/work:migrate` there, and ship the tree. Last, undo the local scope in the main checkout, naming the scope each time — `marketplace remove` without one removes the declaration from every scope, the committed one included:

```sh
claude plugin uninstall work@tobiassjosten --scope local
claude plugin marketplace remove tobiassjosten --scope local
```

`work` can equally be enabled user-wide, in `~/.claude/settings.json`, for its review and shipping commands everywhere. Tracked work is a separate opt-in: a project turns the method on by committing `.claude/work-item-source.json`, and without one the session-start hook says so in one line and the gates stay silent. See the [`work` README](plugins/work/README.md).

To put a project on `docs`, make the plugin available in a session there — installed at any scope as above, or loaded with `--plugin-dir` — and run `/docs:init`: along with the `docs/` structure and the `CLAUDE.md` pointer, it writes the project-scope marketplace and `docs@tobiassjosten` entries above for you. See the [`docs` README](plugins/docs/README.md).

## Develop

Load a plugin straight from this checkout, with no copy:

```sh
claude --plugin-dir ~/projects/tobiassjosten/claude-plugins/plugins/work
```

or add the checkout as a marketplace — a marketplace added from a local path loads its relative-path plugins in place, so edits take effect at the next session or after `/reload-plugins`, with no version bump:

```
/plugin marketplace add ~/projects/tobiassjosten/claude-plugins
```

Plugins installed from GitHub are copies in `~/.claude/plugins/cache/`; editing this checkout does not change them.

This repository enables the published `work` for its own sessions, in `.claude/settings.json`, so a session here runs that copy, not the checkout. To try edits here, turn it off on your machine in the uncommitted `.claude/settings.local.json` — `{"enabledPlugins": {"work@tobiassjosten": false}}` — and load the checkout with `--plugin-dir`. Use that rather than the local-path marketplace here: how it interacts with the project's GitHub marketplace of the same name is still to check (below).

Before every change:

```sh
make check    # claude plugin validate, the naming checks and their tests, every plugin's test suites
```

The suites are stdlib `unittest` and POSIX `sh` scripts (`tests/*.test.sh`) against throwaway git repositories; they never touch a live tracker. API-backed backends are tested against recorded or hand-written fixtures.

## Roll out

- Each plugin's `version` in its `.claude-plugin/plugin.json` is a sequential integer string. Bump it once per branch that changes the plugin, and only if the branch's version is not already above `main`'s. Changes outside `plugins/` and README-only changes need no bump. Never set `version` in a marketplace entry.
- Installs pick up a change when the version string changes: with `autoUpdate` on, at the next start; otherwise on `/plugin marketplace update`. A pinned version means pushed commits alone do not roll out.
- `scripts/check-names.py` keeps the marketplace entry, the manifest name and the directory name in step, and the version rules above. It also fails a skill with no `description`, or whose `description` and `when_to_use` together exceed the 1,536 characters Claude Code's skill listing keeps (below).

## Platform facts this relies on

Checked on 2026-11-30 (Claude Code CLI, `claude -p --plugin-dir` in a scratch repository) rather than taken from memory:

- **SessionStart** fires on `startup`, `resume` and `compact`, so the rules survive compaction.
- **SessionStart context does not reach subagents.** A general-purpose subagent saw none of it; a **SubagentStart** hook's context it did see. `work` therefore injects its rules on both.
- A plugin's **`bin/`** is on the Bash tool's PATH: `work-item` runs as a bare command.
- From the docs: hooks receive `CLAUDE_PLUGIN_ROOT`, `CLAUDE_PLUGIN_DATA` and `CLAUDE_PROJECT_DIR`; `${CLAUDE_PLUGIN_ROOT}` also resolves in skill, command and agent markdown; plugins may declare `dependencies` in `plugin.json`, installed automatically.

Checked on 2026-12-01, the same way:

- A skill with **`disable-model-invocation: true`** cannot be run through the Skill tool: Claude gets an error telling it to ask the user to type the command. `/work:adhoc` relies on it.
- A **bare skill name does not resolve** to a plugin skill: under `claude -p`, `/adhoc` reached Claude as plain text while `/work:adhoc` ran the skill. Plugin skills are invoked by their namespaced name.
- A **PreToolUse `deny`** with a reason reaches Claude, which reports the reason and the ways on rather than working around it.
- `claude -p` offers no ExitPlanMode, so the plan gate is checked by its tests only; its `tool_input.plan` input is the one Lumus's plan gate has relied on.

Checked on 2026-12-03, the same way, while the review commands were a plugin of their own named `review`:

- A plugin agent is spawned with its **scoped name** as `subagent_type`: `review:code-reviewer` ran the plugin's agent while a user-level `code-reviewer` stayed registered beside it.
- `${CLAUDE_PLUGIN_ROOT}` is substituted in a plugin **agent's** body, and `${CLAUDE_SKILL_DIR}` in a skill's `` !`…` `` lines.
- A plugin's **`bin/` is on PATH inside a subagent** too, not only the main session.
- A skill with **`user-invocable: false`** is still loaded through the Skill tool by its scoped name (`review:fanout`).
- Skill **arguments count from zero**: the first is `$0`, `$1` the second (the docs say so; `/review:pr` passed an empty `$1` until it used `$0`). A failing `` !`…` `` command stops the skill with the command's error.

Checked on 2026-12-16, from the docs (code.claude.com/docs/en/hooks) rather than a run:

- A hook's **`additionalContext` is capped at 10,000 characters**. Past that, Claude Code saves the text to a file and shows Claude only its path and a 2,000-character preview, without asking it to read the file. The cap is per hook, so `code` keeps its own output under it, apart from `work`'s: whole methods up to the cap, and one line naming the rest.

Checked on 2026-12-17, from the docs (code.claude.com/docs/en/skills) rather than a run:

- The **skill listing cuts each skill's `description` and `when_to_use`**, combined, at 1,536 characters; nothing refuses a longer one. The settings reference names `skillListingMaxDescChars` (default `1536`) as the setting that changes the cap — read through a summary of that page, not verbatim. A skill with `disable-model-invocation: true` has no description in Claude's context at all; `check-names.py` holds it to the cap anyway, since the flag can be dropped.

Checked on 2026-12-28, with `claude -p --plugin-dir` in a scratch repository, a probe skill, and a session resumed, compacted with `/compact` and resumed again:

- **`${CLAUDE_SESSION_ID}` is substituted in a skill's body**, with the id `--output-format json` reports; it is not set in the environment of the skill's shell commands. The id stays the same across `--resume` and a compaction.
- **The transcript** is `~/.claude/projects/<project>/<session-id>.jsonl`, `<project>` the session's working directory with every `/` and `.` turned into `-`; the same path reaches hooks as `transcript_path`. **A compaction keeps it whole**: it appends a `system` entry with `subtype` `compact_boundary` (its `compactMetadata` gives the trigger, `manual` or `auto`), then the summary as a `user` entry marked `isCompactSummary`, after everything that came before. Transcripts run to tens of megabytes, mostly request blobs, so `work`'s `session-transcript` finds one by its file name and prints only the conversation's text. What Claude Code adds to the user's turn — a background task's report, a command's printed output — is a `user` entry too, told apart by its `origin.kind` (`human` for what the user typed, `task-notification` for a task's report). The format is Claude Code's own and undocumented, so the helper refuses a transcript with no conversation entry it can parse, or whose compaction boundaries and summaries do not pair up, rather than report it uncompacted.
- **After a compaction the model sees the summary** opening *This session is being continued from a previous conversation*, and SessionStart fires with `source` `compact`. No hook is needed for `/work:debrief` to tell a compacted conversation, since the transcript records it.

Still to check: how a user-level local-path marketplace and a project-level GitHub one under the same name `tobiassjosten` interact.

## License

[MIT](LICENSE).
