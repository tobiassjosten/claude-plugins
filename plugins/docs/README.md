# docs

How a project documents itself: small single-topic pages under `docs/`, sorted into four subdirectories and listed in precise indexes, with thin `CLAUDE.md` files that link into them, so a task loads only the pages it needs. The standard lives here once, in a skill; a project gets only pointers to it — a paragraph in `CLAUDE.md` and a link in `docs/INDEX.md` — so nothing per project needs syncing when the standard changes.

- **The standard** — [`skills/approach/SKILL.md`](skills/approach/SKILL.md), the authoritative text, with [`page-template.md`](skills/approach/page-template.md), the skeleton for a new page.
- **The setup** — [`skills/init/SKILL.md`](skills/init/SKILL.md) and the [templates](skills/init/templates/) it copies.

## Enabling it

Run `/docs:init` in the project: besides setting up `docs/`, it enables `docs@tobiassjosten` in the project's committed `.claude/settings.json`, so everyone who trusts the repository is offered the plugin. Enabling it by hand works as for any plugin here; see the [marketplace README](../../README.md#install). User-wide (`enabledPlugins` in `~/.claude/settings.json`) makes the standard apply in every repository, set up or not.

Outstanding work has no place in `docs/` under the standard: it belongs in the project's tracker, which the [`work`](../work/) plugin carries where it is enabled. Without `work`, the standard says "the project's tracker" and means whatever the project uses.

## Skills

| Skill | |
|---|---|
| `docs:approach` | The standard. Claude loads it on its own whenever it writes, changes, restructures or reviews documentation in `docs/` or a `CLAUDE.md` file, or makes a code change that introduces something a newcomer would need explained. |
| `/docs:init` | Set up the repository it is run in. Only ever started by you (`disable-model-invocation`). |

## What `/docs:init` writes

- `docs/INDEX.md` and the four subdirectories' `INDEX.md` files — `architecture/`, `design/`, `domain/`, `process/`. `docs/INDEX.md` links the standard's full text here, for readers without Claude; no copy of the standard goes into the project.
- A `## Documentation` paragraph in `CLAUDE.md` telling Claude to follow `docs:approach` and document in the same pull request.
- The `tobiassjosten` marketplace and `docs@tobiassjosten` in `.claude/settings.json`.

Apart from a takeover you approve (below), it never overwrites an existing file: it adds to `docs/INDEX.md`, `CLAUDE.md` and `.claude/settings.json` only what is missing, and reports anything else — a plan or other outstanding work found in `docs/`, a page directly in `docs/` that `docs/INDEX.md` does not link, a `CLAUDE.md` section that explains rather than instructs — for you to decide. It is safe to run again, and ends with what it created, what it changed and what it left for you.

## Taking over an earlier setup

A project set up by an earlier documentation standard — a `docs/approach.md` summarising it, and a `CLAUDE.md` pointer naming another plugin's `…:approach` skill or `@`-importing `docs/approach.md` — is recognised by that structure, whatever the standard was called. Before setting anything up, `/docs:init` proposes the takeover and writes only what you approve: deleting `docs/approach.md`, replacing the old pointer with this plugin's, and removing the plugin that pointer names from `enabledPlugins` in `.claude/settings.json`, with its marketplace entry when no other enabled plugin uses that marketplace and it is not the one this plugin comes from. A `docs/plan/` directory or `## Temporary` entries in `docs/INDEX.md` are reported as work to move into your tracker, and the old plugin's entries in `.claude/settings.local.json` or your user settings as yours to remove; it changes none of them. Declining the pointer's replacement stops the run with nothing written, since setting up beside the old pointer would leave `CLAUDE.md` pointing at two standards.

The detection and the edits are [`bin/docs-takeover`](bin/docs-takeover), which the skill calls: `docs-takeover detect` lists the proposals as JSON without writing, and `docs-takeover apply <id>...` carries out the chosen ones.

## Development

```sh
(cd plugins/docs/tests && python3 -m unittest discover)   # the templates match the skill; docs-takeover
```

`make check` at the root runs it with the rest. The skills themselves are prose: check a change to `/docs:init` by running it with `claude -p --plugin-dir plugins/docs '/docs:init'` in a scratch repository, empty and with existing files.
