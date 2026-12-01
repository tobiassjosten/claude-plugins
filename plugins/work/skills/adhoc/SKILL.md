---
description: Put this tree in ad hoc mode, for a small change or exploratory work with no work item behind it. Only the user starts it.
argument-hint: <what you're doing>
disable-model-invocation: true
---

# Ad hoc mode

The user typed `/work:adhoc $ARGUMENTS`. That is the only way into ad hoc mode: it binds this tree to a change with no work item behind it, so the edit gate lets its edits through and the plan gate asks for no claim. The work method's default is that every change to the repository's files is backed by an item; this is the user's deliberate exception to it, made per tree.

## Steps

1. **A description.** If `$ARGUMENTS` is empty, ask the user in one line what the change is, and use the answer below.
2. **This tree's binding.** Run `sh ~/.claude/skills/task-marker.sh get`.
   - **Bound to a work item:** stop. The tree is that item's for its life, so ad hoc work needs a tree of its own. Say so, and name the item with its title and link (`work-item get <id>`).
   - **Already ad hoc:** say it is, with its title, and stop.
   - **Unbound:** go on.
3. **Its tree.** Where the project isolates work in trees and this session is in the main checkout, first enter a tree named for the change by `~/.claude/skills/workspace-tree.md`, and run the rest from there. A session already in a linked worktree stays in it. A project that describes no isolation is worked in place.
4. **Bind.** `sh ~/.claude/skills/task-marker.sh set --source adhoc --id <slug> --title "<description>"`, with `<slug>` a short kebab-case form of the description.
5. **Report**, in a few lines:
   - **Waived:** the work item, and with it the claim, the plan comment, the ticks, in_review and done.
   - **Still holds:** commit only when the user says so, finishing through `/commit` or `/ship`; never file an item without the user's approval; nothing but this change in this tree.
   - **Graduating:** if the work grows into something worth tracking, propose an item; once the user approves it and it is filed and claimed, rebind this tree to it with `task-marker.sh rebind`, which that approval covers.

Ad hoc mode ends with the tree: `/ship` clears the marker once the change is on the default branch, or the user asks for `sh ~/.claude/skills/task-marker.sh clear`.
