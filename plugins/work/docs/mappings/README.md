# Tracker mappings

How each work-item source holds the [method](../method.md). Every mapping answers the same questions, in the same order, so they can be compared and so a new one has a checklist:

1. **What is a project?**
2. **How are now, next and later represented?**
3. **Where does the done-when live?**
4. **How are order and blockers expressed?**
5. **How is a checklist box ticked?**
6. **How is an item claimed?**
7. **What degrades**, and what the `work-item` verbs do instead.

| Backend | Mapping | Status |
|---|---|---|
| `todo` | [todo.md](todo.md) | implemented |
| `files` | [files.md](files.md) | implemented |
| `linear` | [linear.md](linear.md), the reference mapping | implemented |
| `github` | [github.md](github.md) | implemented |
| `backlog` | Backlog.md | planned |
| `jira` | Jira | planned |

`work-item capabilities` reports, for the configured backend, which verbs it supports and the `instead` for each one it does not.
