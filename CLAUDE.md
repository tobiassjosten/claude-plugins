# claude-plugins

The `tobiassjosten` Claude Code plugin marketplace. [README.md](README.md) covers what the plugins are, installing, developing and rolling out; this file holds the rules for changing them.

## Conventions

- **Layout.** One directory per plugin under `plugins/`, listed in `.claude-plugin/marketplace.json`; the entry's `name`, the manifest's `name` and the directory name agree, and no `SKILL.md` sets `name`, while every one sets a `description` that, with any `when_to_use`, fits the 1,536 characters Claude Code's skill listing keeps (`scripts/check-names.py`). A plugin's name is its namespace and never changes.
- **Versioning.** `version` in `plugin.json` is a sequential integer string, bumped once per branch that changes the plugin under `plugins/`. Never in a marketplace entry.
- **Stdlib only.** Plugin code is Python 3.9+ with the standard library, or POSIX sh — a plugin cannot install dependencies. Hooks are fast and fail open, except where a silent failure would read as an answer (an unreadable board must never look like an empty one).
- **Across plugins.** A plugin reaches another only through that plugin's skills and `bin/` commands, never by path into its files. Where it uses an optional plugin, it detects the absence and degrades rather than assuming it.
- **Tracker-neutral.** Skills and hooks call `work-item` verbs and never name a tracker; tracker specifics live in a backend under `plugins/work/lib/workitem/backends/` and its mapping in `plugins/work/docs/mappings/`, which answers the fixed questions in that directory's README.
- **Prose.** Markdown is never hard-wrapped; code comments wrap at 80 columns.
- **Output.** A skill's report keeps to the rule of silence: what went as expected is said in a word or not at all, and a section with nothing in it is left out rather than filled with "none". It answers whether the run worked, how to fix it if not, and what comes next if so. It speaks of a project's checks as its verification checks, never by their commands, unless one failed.

## Verification

`make check` must pass: `claude plugin validate` for the marketplace and each plugin, `check-names.py` and its tests in `scripts/tests/`, and each plugin's `unittest` suite and `tests/*.test.sh` shell suites. The README notices `claude plugin validate` prints concern submission to Anthropic's plugin directory only.

## Live systems

The CLI's Linear and GitHub backends talk to live trackers, and so will the planned Jira one. Develop and test them against the file backends and fixtures; never run `work-item` — or any script — against a live tracker, read-only included, without asking first.

The one exception is this repository's own work: its items live in its GitHub issues, bound in `.claude/work-item-source.json`, and the `work` plugin's hooks and `/work:*` skills may read and write them there through `work-item` — its milestones and state labels included.

## Scope

Commit only in this repository. Changes the plugins imply elsewhere — the dotfiles' skills and global `CLAUDE.md`, Lumus's own rules and hooks — are proposed, and made in those repositories' own sessions.
