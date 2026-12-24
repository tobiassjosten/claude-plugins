---
description: Pick the next work item, implement it through /work:next, harden it with /work:polish's fanned-out review — every defect and confirmed preference fixed, the fixes delta-reviewed — and hand it to review, ready for the user to ship. Given a project, forges its ready items in parallel, one tree and one background agent each, behind a single plan gate for the wave, and closes the project once its done-when holds. With no argument, from the main checkout, first checks a now project with no open items left and closes it if its done-when holds, picking no work in that run. Tracker-neutral, through `work-item`. Takes an optional argument: an item id, a project, or text to match.
disable-model-invocation: true
argument-hint: [<item id> | <project> | <text>]
allowed-tools: EnterWorktree, ExitWorktree, AskUserQuestion, Bash(project-view:*), Bash(task-marker get), Bash(task-marker list), Bash(task-marker check), Bash(review-state ledger), Bash(work-item config validate), Bash(work-item capabilities), Bash(work-item whoami), Bash(work-item queue:*), Bash(work-item get:*), Bash(work-item list:*), Bash(work-item project get:*), Bash(work-item project list:*), Bash(git rev-parse:*), Bash(git status:*), Bash(git symbolic-ref --short refs/remotes/origin/HEAD), Bash(git rev-list:*), Bash(git ls-tree origin/*), Bash(test -e:*), Bash(test -x:*), Bash(.claude/workspace/provision run:*)
---

# Forge

Take one work item from selection to a review-hardened change: `/work:next` picks, plans and implements it, `/work:polish` reviews it strictly — fixing everything a strict senior developer would call *wrong*, with the preferences its verifier confirms, and delta-reviewing those fixes — and then the item is handed to review (`${CLAUDE_PLUGIN_ROOT}/docs/method.md` § *The lifecycle*, steps 2–4). **Never commit**: the change is left in review for the user to `/work:ship`.

## Argument

An optional argument may follow the command: `$ARGUMENTS`. It is passed to `/work:next`'s selection as its argument: an item id, text to match, or nothing for the top of the queue. When it resolves to a **project** (`work-item project get`), the run follows § *A project* below instead of the single-item procedure; an argument that both an item and a project match → ask (`AskUserQuestion`) which was meant. With no argument, § 0 runs first.

## Composed pieces

This skill only adds orchestration; the pieces stay the single source of truth:

- **Selection, planning, implementation** come from `/work:next` (`${CLAUDE_PLUGIN_ROOT}/skills/next/SKILL.md`), which owns the plan gate and the other user questions. A subagent cannot run those, so **read and follow that file directly** in this main-loop context; it sets `disable-model-invocation: true`, so the Skill tool cannot start it anyway.
- **The review and fix loop** comes from `/work:polish` (`${CLAUDE_PLUGIN_ROOT}/skills/polish/SKILL.md`), followed with **no arguments**: polish's defaults, one round. A change that warrants more is the user's call, by running `/work:polish N` afterwards. It asks the user too (its batched escalations), so **read and follow that file directly** as well.

## 0. Finished projects first

Only with no argument. A finished now project — one with no open items left — still holds its place on the roadmap until its done-when is checked, so closing it comes before any new work (`method.md` § *Working and closing a project*).

1. **A bound tree resumes first.** In a linked worktree, or in the main checkout of a project that does not isolate (`workspace-tree.md` step 2) — the trees whose marker `/work:next` § 1 reads — run `task-marker get`: with a marker, an item or ad hoc mode, skip this section, and § 1's `/work:next` resumes or stops on it. In the main checkout of a project that isolates, go on to step 2 whatever its marker names.
2. **Find the finished projects.** `work-item queue`: its `waiting` entries with `empty: true` and a `project`, in the order given, which is project priority. With none, go on to § 1 unchanged.
3. **From a linked worktree** — that tree holds one item, and a closing run belongs to the main checkout: name the finished projects, pointing at `/work:forge <project>` from the main checkout for each, and go on to § 1.
4. **From the main checkout** — run P2's closing run for the first one, reading its items as P2 does: ahead of `/work:next`'s in-flight offer and ahead of standalone items. It holds → the project moves to done; it does not → an item is proposed for what is missing and the project stays open; with that item not filed, the project still has no open items and the next `/work:forge` asks again, so say so and name the ways on: file the item, drop or re-shape the project (`/work:groom`), or name the work to take (`/work:forge <id>`). Either way, name any other finished projects, each with its name linked, for the next `/work:forge`, and stop. Nothing is picked, claimed or planned in this run; P2's note on an uncommitted move where `capabilities` reports `in_repository: true` applies.

## 1. Select, plan, implement

Follow `/work:next` with this skill's argument. The plan it drafts is its § 7's, with one change: its step 5, the handoff, comes after the review, so the ticks and the review summary describe the change as it ships. Between the implementation and the handoff, the plan names **the review** — `/work:polish`, with no arguments — as its own step.

- The plan gate is a **hard user gate** (`method.md` § *The hard rules*, rule 3): present the plan and wait for the user's `ExitPlanMode` approval, with no file changed before it.
- Before implementing, record the baseline (`git status --untracked-files=all` and `git rev-parse HEAD`), so the summary can say exactly what changed.
- Once approved, carry the plan out up to the review step.
- Sent here by a project's P2 with one item, follow `/work:next` with that item's id instead of the project, and whatever P2's question settled — the project's promotion, a takeover, taking an item that is not ready — stands: `/work:next` puts it in the plan without asking it again.

If `/work:next` finds nothing to pick, or stops, report that and stop, ending with the review-notes line where the Rules call for it.

## 2. Harden the change

Follow `/work:polish` with no arguments on the change just implemented: it establishes a green baseline and runs its round. Keep its summary — Outcome, Trend, Left for you, Transient history — for § 4. Its fix policy, escalations and re-verification are authoritative; do not duplicate or override them here.

## 3. Hand off to review — no commit

**First, check how `/work:polish` ended.** If it stopped before its loop — nothing outstanding, or a verification check already red outside this change — skip this step and go to § 4: no review ran, so the change was not hardened (and, with nothing outstanding, there is no change), and it must not pass the review gate. The item stays in_progress. Marking work as reviewed that was never reviewed is the one outcome this workflow exists to prevent.

Otherwise — converged, finished with open findings, or stopped on an incomplete review — carry out the plan's handoff (`method.md` § *4. Review*): verify each acceptance criterion and Definition of Done box with objective evidence and tick it (`work-item tick <id> <box>`); post a review summary — what changed, how it was verified, where to look, and how the review ended — with `work-item comment <id>`, unless `capabilities` lists `comment` as unsupported; and `work-item move <id> in_review`, unless `unsupported_states` lists `in_review`. Never move it to done, and never commit: that is `/work:ship`'s, once the change is on the default branch.

Whether these writes land in the working tree depends on the source, and that decides whether `/work:polish`'s convergence record — which names the reviewed base and tree both — still matches when `/work:ship` runs. A tracker never touches the tree, so the record can match. A source kept in the repository (`capabilities` reports `in_repository: true`) writes the item's file here, so the tree moves on and `/work:ship` reviews afresh; that is the intended trade, since the criteria are then ticked against the polished code.

## 4. Summary

Present it in the conversation, keeping to the rule of silence as `/work:polish` § 4 does — what went as expected is said in a word or not at all, and a bullet with nothing in it is left out:

- **Change** — the item worked, with its title linked, and what changed (files and areas). Name the tree only when it is a linked worktree: its path and branch (`${CLAUDE_PLUGIN_ROOT}/docs/workspace-tree.md`).
- **Review** — `/work:polish`'s **Outcome**, **Trend**, **Left for you** and **Transient history** as it gave them. Point at them rather than paraphrasing, which is how this mirror would drift.
- **Verification checks** — left out where they never ran (an exit before them); otherwise passed, or each failing one by name (`/work:polish`'s set).
- **Next step** — only the case that applies, by how `/work:polish` ended:
  - **Converged:** the item is in review; `/work:ship` reviews (or reuses the convergence record, unless § 3 wrote the tree), commits, publishes, and moves the item to done once the change is on the default branch. On a `coverage=delta` record, say that `/work:ship` would skip a full read of a tree no single review saw end to end, and that `/work:ship review` gets one.
  - **Finished with open findings:** they stand, and `/work:ship` blocks on any defect among them; `/work:polish` resumes from them, fixing them without a new full review, as long as the tree is left as it is and no other review runs first — an edit, or a review by `/work:ship` or `/work:review`, makes the next run a full review. Preferences `/work:polish` only reported do not block; `/work:review` applies the ones worth applying.
  - **Stopped on an incomplete review:** the missing role's slice was never reviewed; run `/work:polish` again before shipping.
  - **Stopped before the loop:** on a red baseline, the change is implemented and uncommitted and the item still in_progress — repair the named check outside this change, run `/work:polish`, then do § 3's handoff. With nothing outstanding, the plan produced no change; find out why. Either way, `/work:forge` again from the tree the item was worked in resumes it there (its marker names it), and `/work:forge <id>` from the main checkout re-enters that tree. To drop it instead: in a linked worktree, `/work:abandon`, which removes the tree with its marker and offers to release the item; worked in place, `work-item release <id>` (or `work-item move <id> todo` where `claim` is unsupported), then `task-marker clear` — which leaves any change it made uncommitted in the main checkout: list it (`git status --untracked-files=all`, against § 1's baseline) and leave stashing or discarding it to the user.
- **Project** — last: the project view for the item worked, by `${CLAUDE_PLUGIN_ROOT}/skills/project/SKILL.md` § *At the end of another run*, which also says when there is none. Left out where no item was bound — `/work:next` found nothing, or stopped before its bind step — and from an item agent's report in a wave, since P6 shows the wave's project once.

## A project: forge it wave by wave

A project's items are worked, never the project itself. One run handles one **wave** — the project's items ready now — each in its own tree, implemented and hardened by its own background agent, behind one plan gate. A wave ends with its items in review for the user to ship; shipping them unblocks the next wave, which `/work:forge <project>` again starts. The single-item procedure above stays the source of truth for what happens to each item; this section only fans it out.

### P1. Where it runs

Resolve the project (`work-item project get <arg>`). Its status decides first (`method.md` § *Working and closing a project*):

- **Dropped** — not worked: report its status and stop.
- **Done** — not worked. Read its items as P2 does; with no open item left and the session in the main checkout, ask (`AskUserQuestion`) whether its done-when was checked with the user — a tracker that closes a project with its last item skips that check — and run P2's closing run if it was not. Otherwise report its status and what it holds, and stop; from a linked worktree with no open item left, point at `/work:forge <project>` from the main checkout for that check.
- **Next or later** — a project's items are worked only while it is now, so the run asks whether to promote it, but only once something could run: in P2's question, below. Nothing is asked here.
- **Now** — go on.

Then classify its items (P2), which needs no tree and edits nothing, and decide where the run goes:

- **In a linked worktree** — that tree holds one item, and a project is not one: report the classification and stop, pointing at `/work:forge <project>` from the main checkout.
- **No open item left** in a now project — P2's closing run, from the main checkout, whatever the project's isolation.
- **A project that works in place** (`workspace-tree.md` step 2) — its items cannot run side by side: name the ready ones and stop, pointing at `/work:forge <id>` for each in turn, which asks about a takeover, a missing section or the project's promotion for that item itself.
- **Otherwise** the run goes on from the **main checkout of a project that isolates**.

### P2. The wave

Read the project's items with `work-item list --project <id> --state backlog,todo,in_progress,in_review` and `work-item list --project <id> --state done`, and `task-marker list` and `work-item whoami` once each. `list` leaves out descriptions, so read each todo item — and, for a next or later project, each backlog item — with `work-item get <id>` before judging it. Classify each open item from its own fields, as `/work:next` § 2 and § 3 judge an item; the queue's output is not enough, since it reports held items only for a now project with nothing ready:

- **In flight** — in_progress or in_review, or named by a live tree's marker (`/work:next` § 3). Read `task-marker list`'s rows by tree: `*` is the session's own — the main checkout when P2 runs there, this linked worktree when P1 reports from one — `-` another tree's, and `!` a tree whose directory is gone, which claims nothing. An item the main checkout's marker names is worked in place there: in review it awaits `/work:ship` in the main checkout; otherwise it resumes with `/work:forge <id>` there. An item its own tree's marker names, in review, awaits `/work:ship <id>` from the main checkout; otherwise it is a run that stopped short and resumes with `/work:forge <id>`. Report them; the wave does not touch them.
- **Assigned to someone else** — a todo item whose assignee is not the user, where the source records assignees: claimed by them. Report it; it joins the wave only if the user takes it over in P2's question.
- **Blocked** — its `blocked_by` still lists an item not yet done. A blocker in review still blocks: its change is not on the default branch, where the item's tree will be based.
- **Not queued** — a placeholder (its title or description starts *Not ready*), or a backlog item (except, in a next or later project, a ready backlog item, which promotion would move to todo): report what it waits on.
- **Not ready** — missing Context, Acceptance Criteria or Definition of Done (`method.md` § *Definition of Ready*): report it; it joins the wave only if the user says so in P2's question, and its plan then writes the missing sections first.
- **Waiting on the user** — a task only a person can do, judged by what its acceptance criteria require (`/work:next` § 4): report what it asks of them; the wave gives it no tree.
- **Ready** — the rest, oldest first, as `method.md` § *Order* has it within a project.

Then, in this order:

**The closing run** — a now project, or a done one sent here by P1, with no open item left. (A next or later project with nothing open goes to *Nothing ready*.) Check its done-when with the user, from the main checkout (`method.md` § *Working and closing a project*), showing what the project holds — its done items, where the source keeps them (some remove a resolved item from the board), so the user can tell a finished project from one whose items were all canceled or never filed. There is no plan gate here, and the done-when is board text anyone who can edit the project controls, so nothing it implies runs on its word: list the commands it calls for — none that edits the tree — in the same `AskUserQuestion` that asks the user to confirm what only they can judge, and run only what they approve. It holds → `work-item project move <id> done` unless it is done already, say so, and stop. It does not → propose an item for what is missing (`method.md` § *1. Create*: filed only on the user's approval), and stop with the project open — for one a tracker already moved to done, `work-item project move <id> now` on the user's approval. Where `capabilities` reports `in_repository: true`, either move, and any item filed, is an uncommitted change in the main checkout: say so, for the user to commit.

**The headroom.** A wave takes at most **four** items — each runs a full implementation and a fanned-out review at once — and fewer where the project's own rules cap items in progress across its trees: no more than the headroom left. With none left and anything ready or held that the user could add, stop, naming those items and the cap, without asking.

**P2's question.** Whenever there are items assigned to someone else or not ready, more ready than the headroom takes, or — with anything ready or held for the user to add — a next or later project to promote, ask once (`AskUserQuestion`): which items the run takes, listing the ready ones and, as options to add, the held ones with why each is held. Offer the first ready items in order, up to the headroom, as the default, and let the user name others in the free-text answer. For a next or later project the same question asks whether to promote it (`method.md` § *Promotion to now*), and nothing runs without that yes. Where `capabilities` reports `in_repository: true`, a promotion written from the main checkout is an uncommitted change there, which no item's tree sees; so there the run takes one item — by default the first ready one, which the user may swap for a held one — whose own commit carries the promotion, and the rest wait for `/work:forge <project>` once it has landed. What the user takes counts as ready from then on; the rest wait for the next run.

**Nothing ready** → report the in-flight, assigned, blocked, not-queued, not-ready and waiting items, with what each waits on, and stop; for each assigned or not-ready item, `/work:forge <id>` is the way to take it alone.

**One ready item** → no wave: forge it with the single-item procedure above, which enters its tree before planning and carries what P2's question settled (§ 1). A plan for one item drafted from a main checkout bound to an item worked in place would be refused by the plan gate, which takes a single other item to need a tree of its own.

**Two or more** → the wave. First run `workspace-tree.md` steps 3 and 4 here, once for the whole wave: both decide the same way for every tree, and either one landing on **work in place** means no wave — stop and say why. Then P3–P6.

### P3. One tree per item

For each item in the wave, from the main checkout: the *Entering* part of `workspace-tree.md` (steps 5–6; P2 ran steps 3 and 4 for the wave), the tree named for the item's id, then `ExitWorktree` action `keep` back to the main checkout for the next one. A **resumed** tree is settled as `/work:next` § 6 settles it. P2 already left out any item a tree's marker names, so the marker P3 can meet names another item, which drops the item from the wave, reported; no marker asks whether the tree holds this item's earlier attempt. A base-guard reset step 6 deferred becomes that item's first approved step.

Named trees, never the Agent tool's `isolation: "worktree"`: that creates `.claude/worktrees/agent-<id>` on `worktree-agent-<id>`, unprovisioned and named for no item, so `/work:ship <id>` and every later `/work:forge` would not find the item's work.

### P4. One plan gate for the wave

Enter plan mode. Investigate each item in parallel — one `Explore` agent per item, against the base its tree was created on (`origin/<default>`, unless the project sets `worktree.baseRef` to `head`), plus, for a resumed tree, the work it holds (`git -C <tree> log`, `git -C <tree> diff origin/<default>`) — reading the trees from the main checkout by absolute path, never by `cd` into one (`workspace-tree.md`: a `cd` leaves the session in a tree it never entered).

Draft one plan. It opens with the wave — the items, their trees, and that each runs in parallel through `/work:polish` to in_review, uncommitted — and with the project's promotion, where P2's question approved it. Then one section per item, headed by its id (`## <id> <title>`), holding exactly what `/work:next` § 7 plans for that item alone in its tree, with § 1's change: Preparing (the deferred reset, if any, then `workspace-tree.md` step 7, whose `provision run` is listed only where `test -x <tree>/.claude/workspace/provision` — or, for a tree whose reset is deferred, `git ls-tree origin/<default> -- .claude/workspace/provision` showing mode `100755` — finds it; otherwise the section says it is absent), the claim, the plan as a comment, the bind (`task-marker set`, run inside the item's tree), the implementation, the review, and the handoff. The plan gate checks every id-headed section for its own claim and bind (`method.md` § *The gates*), so write them out in each.

One `ExitPlanMode` approves the whole wave. `/work:mill`'s rule that a plan gate is never batched protects one tree from holding two changes; here every item has a tree and a section of its own, so batching costs no traceability. A rejection is input: revise and present again. If it drops an item, leave that item's tree as `workspace-tree.md` § *Dropping the work before it starts* says — re-enter it (`EnterWorktree` with its `path`) and leave it with `ExitWorktree` action `remove` if P3 created or reused it, `keep` if P3 resumed it. If the user abandons the whole wave, do that for every tree, and report each removed or kept.

### P5. Run the items in parallel

After approval, write the promotion, if any, from the main checkout (P2's question offers none in a wave on a source kept in the repository). Then spawn one background `general-purpose` agent per item, in one message, without `isolation`. Each brief carries:

- the item, with its title and link, its tree's absolute path and branch, and its approved plan section verbatim;
- **confinement**: the agent is not worktree-isolated, so every shell command starts with `cd <tree> &&` and every file path is absolute under the tree; nothing outside the tree is touched — not the main checkout, not another item's tree;
- **the procedure**, read from the files themselves at their absolute paths — this skill's own (`${CLAUDE_PLUGIN_ROOT}/skills/forge/SKILL.md`), `${CLAUDE_PLUGIN_ROOT}/skills/next/SKILL.md`, `${CLAUDE_PLUGIN_ROOT}/skills/polish/SKILL.md` and `${CLAUDE_PLUGIN_ROOT}/docs/workspace-tree.md`: the approved section in order — Preparing, claim, comment, bind, forge § 1's baseline record, the implementation — then forge § 2 (`/work:polish` with no arguments, its reviewers spawned by the agent itself) and forge § 3's handoff, including its rule that a polish stopped before its loop gets no handoff;
- **user gates stay with the user**: wherever `/work:next` or `/work:polish` would ask — a batched escalation, a takeover question, a material deviation from the plan — the agent stops and returns the question with the state it stopped in, never deciding it;
- **never** commit, push, or start anything that holds a port every tree shares (a dev server, say);
- **the report**: forge § 4's bullets for its item, without the Project one, and whether its tree's ledger (`review-state ledger`, run in the tree) holds a `settled:`, `rejected:` or `decided:` entry, for P6's review-notes line.

Do not poll; each agent notifies when it stops. When one returns questions, put them to the user — batched across items when several wait — and resume that agent with the answers (`SendMessage`). Items of one wave work on the same base at once, so anything numbered in sequence (migrations) can collide between them; the project's own rule for that applies when the second one lands.

### P6. Report the wave

Per item: § 4's bullets, compacted, with its outcome. Then the wave: `/work:ship <id>` from this session enters an item's tree (`.claude/worktrees/<name>`), ships it there and leaves it again (`workspace-tree.md` § *Targeting a tree from the main checkout*), and `/work:polish <id>` gives it another round the same way — resuming from the findings its last round left open, where it left any and neither an edit nor another review has come since. Within a wave the order is free, and each landing rebases onto what the previous one landed; `/work:forge <project>` again, once this wave has shipped, starts the next wave — or runs the closing run when nothing is left.

Last, the project view, once for the wave: `project-view <project id>`, its id shell-quoted, presented as `${CLAUDE_PLUGIN_ROOT}/skills/project/SKILL.md` § *At the end of another run* steps 3 to 5 say. Its Ship next lists the items in review with no defect left open, an item that unblocks others first, and its Upcoming names the items still blocked and what blocks them.

## Rules

- **End with the review-notes line** (`fanout/SKILL.md` § *The review ledger*) whenever it applies, on every exit, after the project view; after a wave, once per tree that holds review notes, naming the tree, since `review-state clear` acts on the tree it runs in. Otherwise the review directory and the task marker go unmentioned, as in `/work:polish`.
- Honor every hard rule and project gate (`method.md` § *The hard rules*, the project's `CLAUDE.md`): plan approval before any file change, one item per tree and never a claimed one without the user's say-so — plus any stricter cap on items in progress the project sets — and never commit or push.
- Fix autonomously within the change's scope; escalate anything that needs judgment — the fix policy and the escalations are `/work:polish`'s.
- Scout fixes stay proportionate and adjacent — never a silent refactor of unrelated code.
- The round limit and the convergence rule are `/work:polish`'s, and `/work:forge` always runs it at its default of one round; raising it is the user's decision, not this skill's.
