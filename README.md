# tobiassjosten — Claude Code plugins

A Claude Code plugin marketplace for planning and delivering work by one method, the same way whatever a project tracks work in. The method — week-sized projects as Now/Next/Later bets, items with Context / Acceptance Criteria / Definition of Done, a gated lifecycle, one task per tree — lives here once, and a project opts in by enabling a plugin rather than by documenting the method itself.

| Plugin | What it carries | Enable | Status |
|---|---|---|---|
| [`work`](plugins/work/) | The method, the `work-item` CLI over every tracker, the rule hooks and gates, `/work:adhoc`; later the planning and work skills (`/work:next`, `/work:forge`, `/work:groom`, …) | per project | foundation, gates and the Linear backend |
| `delivery` | `/commit`, `/ship`, `/abandon`, the worktree procedure, the task marker | user-wide | planned |
| [`review`](plugins/review/) | `/review:change`, `/review:polish`, `/review:pr`, `/review:verify`, the fanned-out reviewers | user-wide | ported, not yet enabled |

`work` depends on `delivery` and `review`, and `delivery` on `review`. A plugin reaches another only through its skills and its `bin/` commands, never its files, because `${CLAUDE_PLUGIN_ROOT}` names a plugin's own directory only.

## Install

Register the marketplace and enable a plugin in a project's committed `.claude/settings.json`, so everyone working on it gets the same:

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

When `work` starts in a project with no `.claude/work-item-source.json`, its session-start hook has Claude work the binding out from the project's own documentation, ask only for what is not documented, and write the file. See the [`work` README](plugins/work/README.md).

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

Before every change:

```sh
make check    # claude plugin validate, the naming checks, every plugin's test suites
```

The suites are stdlib `unittest` and POSIX `sh` scripts (`tests/*.test.sh`) against throwaway git repositories; they never touch a live tracker. API-backed backends are tested against recorded or hand-written fixtures.

## Roll out

- Each plugin's `version` in its `.claude-plugin/plugin.json` is a sequential integer string. Bump it once per branch that changes the plugin, and only if the branch's version is not already above `main`'s. Changes outside `plugins/` and README-only changes need no bump. Never set `version` in a marketplace entry.
- Installs pick up a change when the version string changes: with `autoUpdate` on, at the next start; otherwise on `/plugin marketplace update`. A pinned version means pushed commits alone do not roll out.
- `scripts/check-names.py` keeps the marketplace entry, the manifest name and the directory name in step, and the version rules above.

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

Checked on 2026-12-03, the same way:

- A plugin agent is spawned with its **scoped name** as `subagent_type`: `review:code-reviewer` ran the plugin's agent while a user-level `code-reviewer` stayed registered beside it.
- `${CLAUDE_PLUGIN_ROOT}` is substituted in a plugin **agent's** body, and `${CLAUDE_SKILL_DIR}` in a skill's `` !`…` `` lines.
- A plugin's **`bin/` is on PATH inside a subagent** too, not only the main session.
- A skill with **`user-invocable: false`** is still loaded through the Skill tool by its scoped name (`review:fanout`).
- Skill **arguments count from zero**: the first is `$0`, `$1` the second (the docs say so; `/review:pr` passed an empty `$1` until it used `$0`). A failing `` !`…` `` command stops the skill with the command's error.

Still to check: how a user-level local-path marketplace and a project-level GitHub one under the same name `tobiassjosten` interact.

## License

[MIT](LICENSE).
