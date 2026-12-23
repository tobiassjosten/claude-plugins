# Mapping: a `TODO.md` file (`backend: "todo"`)

One markdown file in the repository, `TODO.md` by default (`todo.path`). The format extends the one the older, pre-plugin `/next` read — plain content lines are tasks; `#`, `-` and `>` lines and blank lines are structure — so the file stays readable by hand and by older tooling alike.

```markdown
# TODO

## Todo

T-11 Fix the broken footer link

## Now: Billing export
> Done when: an editor can download last month's invoices as CSV
> Shared context for the project's tasks, as many `>` lines as it needs.

T-2 Add the invoices query
- [ ] Returns one row per invoice in the period

T-3 Add the CSV endpoint [blocked-by: T-2]
- [ ] Streams the query's rows as CSV
- [ ] Covered by a handler test

## Later: Search speed-up
> Done when: the search page answers in under 300 ms

## Backlog

T-9 Look into the slow search page
T-10 Not ready — placeholder: waiting on the copy for the empty state
```

A task's id is `<prefix>-<n>` (`todo.prefix`, default `T`), assigned by `work-item create`, which first clears that id from any `[blocked-by: …]` tag a removed task left behind. A content line without one is listed as `untagged:<n>`, reads as backlog wherever it sits, and cannot be addressed until it is given one by hand (the next free number).

## The fixed questions

1. **What is a project?** A `## Now|Next|Later: <name>` section. Its id is the name's slug (`billing-export`). `## Todo` is no project: it holds the standalone tasks, queued with no project.
2. **Now, next and later?** The word before the colon in the heading. `work-item project move` rewrites it.
3. **The done-when?** The section's `> Done when:` line. The other `>` lines before its first task are the project's description; `> Start:` and `> Target:`, where a project still has them, its dates, which the method no longer reads.
4. **Order and blockers?** Project priority is the order of the sections with the same status, top first — there is no priority field, so `--priority` is unsupported and sections are reordered by hand. Within a project, a task's `[blocked-by: T-2, T-4]` tag, of which the CLI lists only the tasks still in the file; among unblocked tasks, file order is age.
5. **Ticking a box?** The `- [ ]` lines under a task are its description; `work-item tick` rewrites the line.
6. **Claiming?** TODO.md has no claim state and no users. The tree's task marker **is** the whole claim: `work-item claim` and `work-item release` exit 3 with that `instead`: the skill binds the marker to claim, and clears it (or removes the tree) to release.

## What degrades

| Method concept | In TODO.md |
|---|---|
| todo vs backlog | Derived: a task with an id in a now or next project or in `## Todo` is todo, anywhere else backlog. A task in a now or next project that is not ready carries a `[backlog]` tag. Promoting a later project makes its tasks todo at once, so placeholders must say so (`Not ready — placeholder`), which the queue passes over. |
| standalone items | The `## Todo` section holds them: todo with no project, file order as their age; one tagged `[backlog]` there is backlog. `create --state todo` with no project writes there, creating the section first, after the file's title and notes, when it is missing; `edit --no-project` on a todo task and `move <id> todo` on a pool task move it there; `move <id> backlog` moves it to `## Backlog`, and `edit --project` to that project's section. A file that already had a `## Todo` heading now reads its tasks as queued: rename the heading to keep them in the pool. |
| in_progress, in_review | Not stored. `move` to either exits 3; the task marker records the claim, and the plan file and the session record the review. |
| done, canceled | The task's lines are removed, as the older `/next` always did; `move` confirms by reading back that it is gone. History is in git. |
| done, dropped projects | The section is removed — refused while it still holds tasks. |
| comments | None. The plan lives in the plan file; the outcome in the commit message. `comment` exits 3. |
| users, `--mine`, `whoami` | None; the markers (`task-marker list`) are the only claims. |
| cross-tree visibility | The file lives on a branch, so a change made in one tree is invisible to the others until integrated — another reason the markers are the claim. |
