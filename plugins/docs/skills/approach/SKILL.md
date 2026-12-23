---
description: The documentation standard — how a project's docs/ tree and its CLAUDE.md files are structured, sized, indexed and kept current. Use whenever you write, change, restructure or review documentation in docs/ or any CLAUDE.md file, decide where a piece of project knowledge belongs, or make a code change that introduces or changes a concept, pattern, domain term or convention a newcomer would need explained, so that its documentation lands in the same change.
---

# The documentation standard

A project's documentation is split into small pages, one idea each, sorted by concern and listed in indexes. You pick a page from its index line before opening it, so a task loads only the pages it needs instead of one large document. That holds only while the indexes are precise, pages link instead of repeating each other, and what is always loaded stays small. Every rule below serves one of those three.

## Entry points

- **Root `CLAUDE.md`**: thin, stable working instructions — what to do and avoid, a handful of commands. It is loaded into every session, so once it grows past a screen, move material into `docs/` and link to it. Don't `@`-import `README.md` or `docs/` files into it: an import loads the whole file every time.
- **Directory `CLAUDE.md`**: loads automatically when you work in its directory, so it suits instructions for that area only. Keep it short and link to the `docs/` pages that explain the concepts behind its instructions.
- **`README.md`**: the overview of the project for a newcomer: what it is, how to install, run and contribute. Deeper material belongs under `docs/`.
- **`docs/`**: durable knowledge, looked up on demand through [`docs/INDEX.md`](#indexes).

`docs/` explains, `CLAUDE.md` instructs. An instruction that needs a concept explained links to the page rather than explaining it inline.

## The four subdirectories

`docs/INDEX.md` links to four subdirectories, each with its own `INDEX.md`:

- **`architecture/`**: how the system is built — cross-cutting technical patterns and conventions that apply system-wide, such as dependency wiring, background jobs, layering, logging and error handling. Answers *"how is X implemented here, in general?"*. Load it when reasoning about how the system as a whole behaves. Where the project declares the coding methods it follows in `.claude/code-methods.json`, `architecture/` holds only what is particular to this project's use of them — where its aggregates live, which layers exist — never a copy of a method.
- **`design/`**: how one specific feature works — how it is built, its trade-offs and what to watch out for when changing it. Answers *"how does this feature work?"*. Load it when working on or near that feature.
- **`domain/`**: the business the system serves — terminology, business rules and external systems, true regardless of how the code is written. Load it when the task touches the domain.
- **`process/`**: how the project is worked on — developing, shipping, operating, the tooling around them. Answers *"what's the procedure for X?"*. Load it when the task is about a way of working rather than the system itself.

Add another subdirectory only when at least two documents belong together and fit none of these. Give it an `INDEX.md` and link it from `docs/INDEX.md`.

## Pages

- **One topic per page**, with a short kebab-case file name (`retries.md`, `report-statuses.md`). A page about authentication doesn't also cover billing: different tasks need them separately.
- **Keep it short**: aim for about 50 lines of content, with about 75 as the limit. Paragraphs are single lines, so a page of long paragraphs can be too big at fewer lines; the real test is whether it covers one idea. A page approaching the limit gets split, which usually shows it was more than one topic. The `## Why this way` section isn't counted (see *Why this way* below).
- **Concept first, then this project.** Say what the idea is in general terms and why it exists, then how this project applies it, linking to the packages and files that implement it. Link to code instead of copying it; copies go stale.
- **Link, never duplicate.** When pages relate, link them. A concrete value — a timeout, a threshold, a port, a schedule — lives in one place: where the code or config defines it, ideally as a named constant, or else the one canonical page that owns it, for a value no code holds. Every other page names it ("the upload size limit") and links to that place. The test: a page stating a value that could fall out of sync with the code or infrastructure should not hold the value, but point at whatever does.
- **Conventions are documented for their reason.** Write down a rule a newcomer could not infer from the code, and why it exists. Don't restate what a linter or the type system already enforces.

[`page-template.md`](page-template.md) is the skeleton for a new page.

### Why this way

Where a design choice had real alternatives, the page ends with a short `## Why this way` section that names what was rejected and why, so the same options aren't proposed again. Routine choices don't need one. There are no separate decision records.

- **One line per rejected alternative**: what it was and why not. The section doesn't count toward the page's length target; a section past about 50 lines is a sign the page covers more than one topic.
- **A changed decision moves, it doesn't vanish.** Edit the page in place to describe the new choice, and move the old one into the rejected alternatives with one line on why it was dropped: "we tried that and moved off it" is what stops it coming back.
- **Name each decision** with a short, stable `###` heading where the section records more than one, naming the question it settles rather than its answer, so the name survives a changed decision. Cite a decision by page path plus that name — "docs/design/media-renditions.md, Why this way: how unsupported formats are served" — or by page path plus "Why this way" where the section records one; never by `#anchor`, a slug that a search for the name misses. Renaming a decision, or giving the first one its heading once a second arrives, updates its citations in the same pull request.

## Indexes

- `docs/INDEX.md` links the subdirectories and any page that sits directly in `docs/`; each subdirectory's `INDEX.md` lists every page in it.
- Every entry is a link and a one-line description precise enough to decide whether to open the page without reading it: what it answers, not just its subject. "`retries.md` — which calls are retried, the backoff and where its limits are set, why writes are never retried" lets a reader skip or pick it; "`retries.md` — retries" does not.
- An entry that needs more than one sentence is a sign the page covers more than one idea.
- Update the index in the same change that adds, renames or removes a page.
- Once an index grows long, group its entries under headings.

## Working habits

- **Document in the same pull request as the change.** A change that introduces something a newcomer would need explained — a pattern, a domain term, a convention — adds or extends a page.
- **Prefer a new small page to a new section.** If you'd add a `## New section` with tangential material, it belongs on its own page.
- **Fix what a change makes wrong**, in the same pull request. A page that no longer matches the code is worse than none.
- **Point out gaps.** When a task needs something `docs/` doesn't explain, say so and propose a page.
- **Skip ephemera.** Task notes, conversation summaries and debugging logs don't belong. The test: would it still be useful in six months?
- **Follow-ups go to the tracker.** An improvement noticed outside the task's scope is neither a drive-by edit nor dropped: propose it for the project's tracker, by the `work` plugin's rules where that is enabled.

## What doesn't belong in docs/

- Git history: `git log` is authoritative.
- Per-task or per-PR context: that belongs in commit messages and pull request descriptions.
- Outstanding work and plans — a migration still underway, a refactoring to come: those belong in the project's tracker, on the item or project they concern (under the `work` plugin where it is enabled). `docs/` describes only what is true of the code.
- Secrets, credentials or personal data, in any form.

## Boundary

This standard describes how a project documents itself, not what the project is. Project-specific rules — build commands, deployment targets, domain constraints — go in the project's own `CLAUDE.md` or `docs/` pages.
