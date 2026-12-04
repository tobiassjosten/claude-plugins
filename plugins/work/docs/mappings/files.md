# Mapping: a directory of per-task files (`backend: "files"`)

One markdown file per item in `files.dir` (default `work/`), and one per project in `files.projects_dir` (default `<dir>/projects/`). Frontmatter holds the fields; the body holds the anatomy; comments are appended under a closing `## Log`.

```markdown
---
id: W-3
title: Add the CSV endpoint
state: in_progress
project: billing-export
blocked_by: ["W-2"]
created: "2026-11-30T09:18:11+00:00"
assignee: Tobias
---
## Context
…

## Acceptance Criteria
- [x] Streams the query's rows as CSV
- [ ] Covered by a handler test

## Definition of Done
- [ ] …

## Log

### c1 · 2026-11-30T09:20:00+00:00 · Tobias

Plan: …
```

```markdown
---
name: Billing export
status: now
priority: 1
done_when: an editor can download last month's invoices as CSV
start: 2026-11-30
target: 2026-12-07
---
Shared context, constraints and non-goals for the project's items.
```

Item files are named `<id>-<slug>.md`; the id is `<prefix>-<n>` (`files.prefix`, default `W`), assigned by `work-item create`. The frontmatter is a small YAML subset (scalars and flow lists) that any YAML reader also accepts.

## The fixed questions

1. **What is a project?** A file in the projects directory; its id is the file name without `.md`.
2. **Now, next and later?** The project's `status` field: `now`, `next`, `later`, `done` or `dropped`.
3. **The done-when?** The project's `done_when` field; its body is the shared context.
4. **Order and blockers?** The project's `priority` (1 first; unprioritised last). An item's `blocked_by` list; the CLI lists only the blockers not done or canceled. Age is `created`.
5. **Ticking a box?** The `- [ ]` lines in the item's body; `work-item tick` rewrites the file.
6. **Claiming?** `work-item claim` sets `state: in_progress` and `assignee` (git `user.name`), then the skill binds the task marker. `work-item release` undoes it: it removes `assignee` and sets `state: todo` — refusing an item that is not in progress or in review, or is assigned to someone else — and reads both back. A claim made in a tree is on that tree's branch, so `/work:abandon` leaves the main checkout's copy alone.

## What degrades

Every verb is supported. What degrades is visibility: the files live on a branch, so a claim, a state change or a comment made in one tree is invisible to the other trees until that branch is integrated. The task markers on this machine are what other trees see, so never pick an item another tree's marker names. A done item stays as a file with `state: done`; history is in git.
