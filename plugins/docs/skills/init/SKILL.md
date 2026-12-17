---
description: Set up the current repository for the documentation standard — the docs/ index structure, a pointer in CLAUDE.md and the project settings that offer the docs plugin to everyone who trusts the repository. Never overwrites existing files and is safe to run again.
disable-model-invocation: true
---

# Set up the documentation standard

Set up the repository you are in for the standard that the `docs:approach` skill describes. Load that skill first: the judgement calls below follow it.

The rule throughout: **never overwrite or rewrite an existing file.** Create what is missing. An existing file is changed in only three ways, each additive: missing lines in `docs/INDEX.md`, the pointer paragraph in `CLAUDE.md`, and the two settings entries in `.claude/settings.json`. Everything else that exists is left as it is and reported. Moving existing `CLAUDE.md` content into `docs/` is a later job for the repository, not part of this.

Running this again on a repository it already set up must change nothing.

## 1. Find the repository and survey it

Run `git rev-parse --show-toplevel` and work from that directory; if it fails, stop and say this is not a git repository. Before writing anything, note what exists:

- every file under `docs/`;
- the project's `CLAUDE.md`: `CLAUDE.md` at the root, or else `.claude/CLAUDE.md`;
- `.claude/settings.json`.

## 2. Create the docs/ structure

Create each of these that is missing, copying the text verbatim from the template beside this skill:

| File | Template |
| :- | :- |
| `docs/INDEX.md` | `${CLAUDE_SKILL_DIR}/templates/INDEX.md` |
| `docs/architecture/INDEX.md` | `${CLAUDE_SKILL_DIR}/templates/architecture-INDEX.md` |
| `docs/design/INDEX.md` | `${CLAUDE_SKILL_DIR}/templates/design-INDEX.md` |
| `docs/domain/INDEX.md` | `${CLAUDE_SKILL_DIR}/templates/domain-INDEX.md` |
| `docs/process/INDEX.md` | `${CLAUDE_SKILL_DIR}/templates/process-INDEX.md` |

If `docs/INDEX.md` already existed, don't replace it. Add only what it lacks, worded as in the template:

- the template's sentence linking the standard's full text, as a paragraph of its own directly below the index's first heading, when the index has no link to `plugins/docs/skills/approach/SKILL.md`;
- a link line per subdirectory, from the template's *Subdirectories* list, appended to the end of the index's `## Subdirectories` section, which is created at the end of the file if there is none. A link counts as present when the index already links to that path.

If a subdirectory's `INDEX.md` existed, leave it. If a subdirectory holds pages its index does not list, report them.

## 3. Place existing docs that fit nowhere

Look at every file directly in `docs/` other than `INDEX.md`, and every directory other than the four. Read enough of each to classify it. Don't move, rename or edit any of them:

- **`approach.md`** — a summary of a documentation standard, left by an earlier setup. Under this one the standard is linked, not copied, so the page only duplicates it: report it as removable once its content has been checked for anything project-specific.
- **Outstanding work** — a plan, a migration, a transition, a to-do list: anything describing what is not yet true of the code. Under the standard it belongs in the project's tracker, not in `docs/`. Report it as work to move there — into the `work` plugin's tracker where the project has a `.claude/work-item-source.json` — and leave the file as it is.
- **An index under another name**, such as `docs/README.md` listing the pages: leave it and report it as superseded by `docs/INDEX.md`, for the user to delete or reduce to a link.
- **A page on one topic that fits no single subdirectory** — which the standard allows directly in `docs/`: leave it, and report it only when `docs/INDEX.md` does not link it.
- **Anything else**: report it with the subdirectory you would move it to, and why.

## 4. Add the CLAUDE.md pointer

If the project's `CLAUDE.md` already contains `` `docs:approach` `` — with the backticks, so another plugin's `…:approach` skill does not count — leave it alone. Otherwise add this paragraph exactly:

```markdown
This repository follows the documentation standard of the `docs` plugin. Use the `docs:approach` skill whenever you write or change documentation, or make a change that introduces something a newcomer would need explained, and document it in the same pull request. [`docs/INDEX.md`](docs/INDEX.md) is the entry point: choose pages by their index line and open only the ones the task needs.
```

When `CLAUDE.md` lives in `.claude/`, write the link as `../docs/INDEX.md`.

- If the file has a `## Documentation` heading, insert the paragraph directly below it, before the existing content. Leave the rest of the section as it is, but read it: report rules it repeats from the standard, and links to an index other than `docs/INDEX.md`, for the user to reconcile.
- Otherwise append `## Documentation` and the paragraph at the end of the file, after one blank line.
- With no `CLAUDE.md` at all, create `CLAUDE.md` at the root holding only that heading and paragraph.

While reading `CLAUDE.md`, note sections that explain concepts rather than give instructions, or that make it longer than a screen. Report them as candidates to move into `docs/` later, with the subdirectory each would go to. Don't move them.

## 5. Merge the plugin settings

Everyone who works on the repository gets the plugin through its `.claude/settings.json`: once they trust the folder, Claude Code offers to install the marketplace and the plugin. Read the file if it exists and parse it as JSON; if it doesn't parse, change nothing and report it. Starting from its content, or from `{}`, ensure:

```json
{
  "extraKnownMarketplaces": {
    "tobiassjosten": {
      "source": { "source": "github", "repo": "tobiassjosten/claude-plugins" },
      "autoUpdate": true
    }
  },
  "enabledPlugins": {
    "docs@tobiassjosten": true
  }
}
```

- Add only the missing entries. Keep every other key and entry, and their order.
- An existing `tobiassjosten` marketplace entry with a different source: leave it and report it. One with the same source but no `autoUpdate`: leave it as it is.
- `"docs@tobiassjosten": false`: a deliberate opt-out. Leave it and report it.
- Write only if something was added, with 2-space indentation and a trailing newline.

## 6. Summarise

End with three lists, leaving out any that is empty:

- **Created**: each new file.
- **Changed**: each existing file and exactly what was added to it.
- **Left for you**: the files and sections reported above, each with what to do about it.

When this run created or changed anything, close *Left for you* with: the new and changed files are uncommitted, to be reviewed and committed with the repository's usual workflow. When it added the settings entries, also: everyone working on the repository must trust the folder to be offered the plugin.

On a run that changed nothing, say in one line that the repository was already set up, and list only what is left for the user.
