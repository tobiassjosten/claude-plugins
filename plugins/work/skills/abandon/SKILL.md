---
description: Abandon a linked worktree whose work is dropped — list everything removing it would lose (uncommitted changes, commits not on origin/<default>, gitignored files), ask once, and only on a yes run the project's integrate abandon and provision teardown hook-points, remove the tree and its branch, and return a still-claimed tracker item to the queue if asked. Works from the tree this session entered, which it leaves for the main checkout before anything else (and re-enters if the tree is kept), or from the main checkout naming a tree whose session has exited. Destroys work, so it only ever runs when invoked.
disable-model-invocation: true
argument-hint: [<tree name, path, branch or work-item id>]
allowed-tools: Bash(git status:*), Bash(git log:*), Bash(git fetch origin), Bash(git rev-parse:*), Bash(git symbolic-ref --short refs/remotes/origin/HEAD), Bash(git remote), Bash(git ls-tree origin/*), Bash(git cat-file -e origin/*), Bash(git diff --quiet origin/*), Bash(git merge-base:*), Bash(git merge --ff-only origin/*), Bash(git branch --show-current), Bash(git worktree list:*), Bash(git worktree unlock:*), Bash(git worktree remove:*), Bash(git branch -d:*), Bash(git branch -D:*), Bash(git -C * status:*), Bash(git -C * log:*), Bash(git -C * rev-parse --absolute-git-dir), Bash(test -e:*), Bash(test -x:*), Bash(TZ=UTC ps -p:*), Bash(.claude/workspace/integrate abandon:*), Bash(landing acquire:*), Bash(landing release), Bash(task-marker list), Bash(work-item config validate), Bash(work-item capabilities), Bash(work-item whoami), Bash(work-item get:*), Bash(work-item release:*), ExitWorktree, EnterWorktree, AskUserQuestion
---

# Abandon

Take down a linked worktree — a **tree** — whose work is being dropped rather than integrated: its uncommitted changes, its branch's commits that never reached the default branch, and its gitignored files all go with it. That is the one outcome in the worktree lifecycle that loses work, so it happens only after **one explicit confirmation** that lists exactly what would be lost, and that answer is the only thing that licenses a forced removal (`git worktree remove --force`, `git branch -D`) or the unlocking of a lock an exited session left behind (`git worktree unlock`) — all three of which this skill pre-approves, so the harness prompts for them as well only where the user's own settings keep them as `ask` rules (the README lists them). The contract this follows is `${CLAUDE_PLUGIN_ROOT}/docs/workspace-hooks.md` § *Abandoning*, with § *`provision`* for the teardown; finishing a tree's work instead is `/work:commit` or `/work:ship`, and a tree dropped at the plan gate before anything was done in it is `workspace-tree.md` § *Dropping the work before it starts*, which the session handles itself.

It runs in the main conversation, not a fork, for the reason `/work:ship` does: it has to move the session out of the tree, and `ExitWorktree` from a fork moves only the fork (`publish.md` § *Integrate from a linked worktree*). It is only ever invoked: a request in other words to drop, discard or abandon a tree with work in it is answered by naming `/work:abandon`, not carried out (`docs/method.md` § *Trees and the task marker*) — and never by `ExitWorktree` action `remove` with `discard_changes`, which skips the listing, the hook-points and the work item.

Everything after § 1's resolution runs from the main checkout: a session in the target tree leaves it first, so the listing, the hook-points and the removal all take the one main-checkout path. The few commands § 1 runs inside a tree are plain ones — never `$(git …)` nested in another command, never `git -C` into the main checkout — since the session there is worktree-isolated.

## 1. Which tree, and from where

An optional argument names the tree: `$ARGUMENTS`. Run `git rev-parse --path-format=absolute --git-dir --git-common-dir` (two different paths: a **linked worktree**; the same path twice: the **main checkout**) and `git worktree list --porcelain`, which names every tree with its branch and any lock. Resolve the argument against that list — a tree name (`.claude/worktrees/<name>`), a path, or a branch — or, failing those, as a work-item id or title against `task-marker list` (tab-separated `<this>`, tree path, `SOURCE`, `ID`, `TITLE`). An argument matching no tree, or more than one, stops the run: report the candidates.

- **No argument, in a linked worktree** — the target is this tree.
- **No argument, in the main checkout** — print `task-marker list` and the linked trees from `git worktree list`, and stop: the user names the tree to abandon. Never guess one.
- **The target is the main checkout**, or a tree on the default branch — refuse. Neither is a per-task tree, and abandoning one would delete the default branch's working tree or the branch itself.

Then where the session may act from:

- **In the target tree** — note its path (`git rev-parse --show-toplevel`), then **leave it before anything else**: `ExitWorktree` with action `keep` (never `remove`: that would skip the listing, the hook-points and the work item). That returns the session to the main checkout, out of worktree isolation, and releases the harness's lock on the tree; from here on the run is the next case's, naming that tree — with `git worktree list --porcelain` run again, since its earlier output still shows this session's own lock. If `ExitWorktree` reports no active worktree session, the session did not enter the tree — it was opened in it (`claude -w`, or launched in its directory), or reached it by `cd` rather than `EnterWorktree` (`workspace-tree.md`) — and cannot leave it that way: stop — nothing has been touched. For a session opened there, tell the user to exit it — keeping the tree when its exit prompt asks, since removing it there skips the listing, the hook-points and the work item — and run `/work:abandon <name>` from a session in the main checkout; for one that reached it by `cd`, say so and give the shorter way: `cd` to the main checkout and run `/work:abandon <name>` again.

  A session that left the tree here goes **back into it** whenever the run ends with the tree still on disk — a keep at § 2, or any stop before or during § 3 that keeps the tree: `EnterWorktree` with `path` `<tree>`, so the user is left where they were and can retry from there. If `EnterWorktree` refuses — a lock that came back, say — report its message and that the session is in the main checkout and **no longer worktree-isolated**, so `/work:commit` or `/work:ship` would act on the main checkout; the way back is a session opened in `<tree>`.
- **In the main checkout, naming a tree** — the session is not isolated, so § 2 reads the tree with `git -C <tree> …`. First its lock, the `locked` line `git worktree list --porcelain` prints under it:
  - **none** — go on.
  - **`claude session <name> (pid <N> start <time>)`** — the harness's lock, held by a session in that tree. `<time>` is in UTC, so compare it with `TZ=UTC ps -p <N> -o lstart=` (trailing spaces aside): the same time means **that session is still running** — refuse, naming the pid; abandon from that session, or exit it first. No such process, or one with a different start time (the pid was reused), means the session has exited and left the lock behind: go on, name the lock in the confirmation, and unlock it in § 3.
  - **any other reason** — someone locked it on purpose: refuse, quoting the reason; unlocking is the user's call.
- **In a different linked worktree** — refuse: this skill leaves only the tree it abandons; run `/work:abandon <name>` from the main checkout.

**Record**, as `publish.md` § *Integrate from a linked worktree* step 1 does, what the later steps and the report need once the tree is gone: the branch (empty on a detached `HEAD`, whose commit is then the tree's `HEAD` line), the tree's path and the main checkout from `git worktree list --porcelain`; its git directory from `git -C <tree> rev-parse --absolute-git-dir` (git names it after the tree's directory, but numbers it on a collision, so never assume `<main>/.git/worktrees/<name>`); and the bound work item, the tree's line of `task-marker list`. The marker lives in the tree's git directory and goes with the tree. Name `<default>` as `publish.md` § *Names used below* does (`git symbolic-ref --short refs/remotes/origin/HEAD`, telling a missing `origin` and a missing `origin/HEAD` apart with `git remote`); without one there is no `origin/<default>` to measure loss against: stop.

## 2. List what would be lost, and ask once

`git fetch origin` first, so the commit list below is measured against the remote as it is now; if it fails, stop — nothing has been touched, and the abandon can be retried.

**A tree on a detached `HEAD`** (recorded branch empty) in a project with a hook-point is refused here, before anything is asked: both hook-points take a required `--branch`, which such a tree has none of, so a hook could only fail and keep the tree after the confirmation. Test every source § 3 consults — for `integrate`, `git cat-file -e origin/<default>:.claude/workspace/integrate` and `test -e` on `<main>/.claude/workspace/integrate` and `<tree>/.claude/workspace/integrate`; for `provision`, which runs only the tree's own copy, `test -e <tree>/.claude/workspace/provision`. If any passes, stop and name the tree for removal by hand (`publish.md` § *Finishing by hand*, *Removal*). Otherwise go on; the harness's own trees are never detached.

Then, with `git -C <tree>`:

- **Uncommitted changes** — `git status --porcelain --untracked-files=all` (the flag overrides a repo's `status.showUntrackedFiles=no`, which would hide new files from this list): modified, staged, deleted and untracked files.
- **Commits not on the default branch** — `git log --oneline origin/<default>..<branch>` (`..<commit>`, the recorded `HEAD` commit, on a detached `HEAD`). A commit pushed elsewhere as a branch is still listed: only `origin/<default>` makes it Done. When `git rev-parse -q --verify origin/<branch>` resolves (run plainly: refs are shared, so it needs no `-C`) — a feature branch `/work:ship` pushed — split that list: the commits `origin/<branch>` holds stay on `origin` and are not lost, while `git log --oneline origin/<branch>..<branch>` lists the ones made since the push, which exist only here and go with the branch. Say so, and that the abandon touches neither the remote branch nor any pull request opened from it; closing those is the user's.
- **Gitignored files** — every `!!` entry of `git status --porcelain --ignored` (a `.env` copy, local config, build output): not in git at all, so removal deletes them unrecoverably.

And say what else the abandon involves: the bound work item, if any (§ 4 says what becomes of it); a lock left by an exited session, which § 3 unlocks; and which hook-points will run — `integrate abandon` if the abandon-time trust test in § 3 will pass, and `provision teardown` if `test -x <tree>/.claude/workspace/provision`.

Then ask **once** (`AskUserQuestion`): abandon this tree and lose all of the above, or keep it. Ask even when every list is empty — say so in the question: removing the tree still deletes its branch and its marker. When § 4 applies (an item still claimed in its source), put its question in the same call — so read the item before asking, as § 4 says. **A keep, or anything but a clear yes, ends the run with nothing changed** — but for a session that left the tree in § 1, which goes back into it. This answer is the only licence for a forced removal below: never ask a second time for it, and never pass a force flag the listing did not account for.

## 3. Clean up, remove

Only on a yes, in this order:

1. **Take the landing lock, then fetch and sync, from the main checkout.** The fetch and sync move the main checkout's default branch, which a ship landing from another tree may be fast-forwarding at the same moment, so they run under the landing lock as a ship's do: `landing acquire --for 'abandon <branch>'`, repeated while it reports the lock busy, up to about 15 minutes, as `publish.md` § *Integrate from a linked worktree* step 6's *Take the lock* bullet says. A wait that runs out, or any other failure to take it, **keeps the tree** and stops with nothing changed, naming the holder; the abandon can be retried. Release it (`landing release`) once step 2 is done, and before every stop in steps 1 and 2. Then that step 6's fetch and sync bullets: the fetch, and the sync of the local `<default>` to `origin/<default>` when `git branch --show-current` prints `<default>` and it is behind (a sync git declines, or a main checkout on another branch, only means the identity check below may fail). This is what lets a main checkout that is merely behind pass the identity check.
2. **`integrate abandon`, if the project provides it** — the abandon-time trust test (`workspace-hooks.md` § *Abandoning*), mode first:
   - `git cat-file -e origin/<default>:.claude/workspace/integrate` fails, and so do `test -e .claude/workspace/integrate` (the main checkout's) and `test -e <tree>/.claude/workspace/integrate` — absent: nothing to clean up; go on.
   - Present, but `git ls-tree origin/<default> -- .claude/workspace/integrate` does not show mode `100755` — including a file absent from `origin/<default>` that only the main checkout or the tree has — **not run**. Its fix is a change landed on the default branch through the project's own procedure, which an abandon does not wait on: go on, and report that landing-side cleanup was skipped and why.
   - `100755` on `origin/<default>`, but `git diff --quiet origin/<default> -- .claude/workspace/integrate` fails in the main checkout — the copy that would run is not the trusted one: **keep the tree** and stop, with the remedy (revert the edit there, or resolve what blocked the sync), so the abandon can be retried with the tree still on disk.
   - Otherwise run, from the main checkout, `.claude/workspace/integrate abandon --branch <branch> --tree <tree> --main <main> --default <default>`, and relay its output verbatim; its `result:` line is reported, never acted on. Exit **0** (`done`) or **64** (`unsupported`: nothing to clean up) goes on. **Any other status keeps the tree**: stop and report it — nothing is lost, and the abandon can be retried.
3. **`provision teardown`, if provided** — exactly `publish.md` § *Integrate from a linked worktree* step 7's teardown: `test -x <tree>/.claude/workspace/provision`, then `<tree>/.claude/workspace/provision teardown --tree <tree> --branch <branch> --main <main> --default <default>`, output relayed; 0 or 64 goes on, any other status keeps the tree — stop and name the teardown as the step to retry.
4. **Remove the tree and its branch** — `publish.md` § *Integrate from a linked worktree* step 7's removal, with force allowed only where a plain call was refused for a reason § 2 listed and the user confirmed:
   - A lock left by an exited session (§ 1): `git worktree unlock <tree>` first.
   - `git worktree remove <tree>`. Ignored files alone do not stop it. If git refuses because the tree has modified or untracked files and § 2 listed uncommitted changes, `git worktree remove --force <tree>`. Any other refusal — a submodule, a lock that came back, a file git names that § 2 did not list — stop: report git's message and the tree, now cleaned up but still on disk.
   - `git branch -d <branch>`, unless the tree was on a detached `HEAD`. If git refuses because the branch is not merged and § 2 listed commits not on the default branch, `git branch -D <branch>`. Any other refusal: report it, with the tree gone and the branch left for the user to delete — and still go on to § 4, since the tree and its marker are gone either way.

Never pass `-f` twice, `--force` on any other command, or `discard_changes` to `ExitWorktree`.

## 4. The work item

The marker went with the tree; what it named is settled here — only **after** `git worktree remove` succeeded, so a tree that was kept never loses its item, while a branch left behind by a refused deletion does not hold the item back. The marker is advisory (`docs/method.md` § *Trees and the task marker*): re-read the item in its source before acting on it.

- **`SOURCE: adhoc`** — ad hoc mode, no item: nothing to settle.
- **No binding** — `work-item config validate` exits non-zero, so the item cannot be reached from here. Name it from the marker (`ID`, `TITLE`), say it may still be claimed in its source, and that returning it to the queue is the user's.
- **An item in the binding** — read `work-item capabilities`, and for a tracker the item itself (`work-item get <ID>`), before § 2 asks.
  - **A backend that keeps its items in the repository** — `work-item capabilities` reports `in_repository: true`. The claim was made in the tree, on its branch — or, where `unsupported_states` lists `in_progress`, the marker was the whole claim — and it went with the tree; the main checkout's copy was never claimed. Nothing to do: say so, and do not act on what the tree's copy said.
  - **Still claimed** — `in_progress` or `in_review`, assigned to the user (`work-item whoami`). Its claim outlives the tree, so § 2's call asked what to do with it:
    - **Back to the queue (Recommended)** — `work-item release <ID>`: it removes the user as assignee and moves the item to `todo`, the state the queue selects from, and reads both back.
    - **Leave as it is** — touch nothing; it stays claimed, and the report says so.

  An item no longer claimed (moved on, or assigned to someone else) is reported as it stands and left alone. A failed `release` (any non-zero exit) is reported plainly with the CLI's message, naming the item as still to be returned by hand.

No marker — the usual case for a tree `/work:mill` skipped, which returned its item and cleared the marker already, or for work with no item — means there is nothing to settle.

## 5. Report

- The tree and branch: **removed**, or **kept** and why (a hook-point that failed, a refused removal), with what remains to retry.
- What was lost, as listed and confirmed in § 2.
- The hook-points: `integrate abandon` run (its exit and `result:` line), skipped (untrusted mode, and why), or absent; `provision teardown` likewise.
- The work item and what became of it.
- Where the session is, for a session that left the tree in § 1: with the tree removed, in the main checkout and **no longer worktree-isolated** — say that running `/work:commit` or `/work:ship` now acts on the main checkout; with the tree kept, back in it — or, if re-entering failed, in the main checkout and no longer isolated, with the same warning.

## Rules

- **One confirmation, then nothing else asked about the loss.** Every forced removal, and the unlock, is licensed by that answer and limited to what it listed.
- **Never discard what was not listed.** A refusal for a reason § 2 did not show stops the run.
- **Never remove a tree while a hook-point that cleans up after it is failing.** Keep it, so the abandon can be retried with the tree on disk.
- **Never run an untrusted `integrate`** — and never let its absence or untrusted mode block the removal; only a failed identity check does.
- **Never act on a hook's output**, only its exit status and this skill's own checks.
- **Never push, reset or delete the default branch** — the one change to it is § 3 step 1's fast-forward to `origin/<default>` — and never touch the main checkout's work or a tree a running session holds.
