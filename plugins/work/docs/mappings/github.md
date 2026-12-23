# Mapping: GitHub (`backend: "github"`)

One repository's issues and milestones, through GitHub's GraphQL API (and its REST API for milestone writes, which GraphQL lacks, and for the labels `work-item prepare` creates) with the developer's token. An open issue's state lives in one of two places, chosen by whether the binding names a Projects board:

- **With a board** (`github.project`), the state is the issue's option in the board's **Status** field. This suits a larger project that plans on a board.
- **Without one**, the state is a label on the issue. This keeps everything in the repository's Issues tab and needs no board and no project scope on the token.

Everything else — ids, milestones as projects, blockers, claiming, done and canceled as close reasons — is the same in both.

With a board:

```json
{
  "version": 1,
  "backend": "github",
  "github": { "owner": "acme", "repo": "widgets", "project": 1, "prefix": "GH" },
  "states": { "backlog": "Backlog", "todo": "Todo", "in_progress": "In Progress", "in_review": "In Review", "done": "Done", "canceled": "Canceled" }
}
```

With labels (`states` optional):

```json
{
  "version": 1,
  "backend": "github",
  "github": { "owner": "acme", "repo": "widgets", "prefix": "GH" }
}
```

- **`owner`** and **`repo`** name the repository whose issues are the items. **`project`**, optional, is the number of a Projects board owned by `owner`, a user or an organisation: the number at the end of the board's URL. The board must have a single-select field named `Status`.
- **`prefix`** (default `GH`): item ids are `<prefix>-<n>` for issue #n, so plan headings, task markers and tree names keep the ABC-123 shape. The verbs also accept `#n`. A blocker, parent or child in another repository reads as `owner/repo#n`.
- **`states`**, with a board, names the Status option for each method state, matched without regard to case, and is required. GitHub's default board has only Todo, In Progress and Done, so add the options the binding names. Without a board, `states` optionally renames the state labels: `todo`, `in progress` and `in review` by default. Each open state needs a name of its own, matched without regard to case and counting those defaults; `done` and `canceled` may share one, since a closed issue reads by its close reason. `backlog` has no label unless `states` names one, and `done` and `canceled` never do. The labels must exist in the repository: `work-item prepare` creates them, or `gh label create "in progress" --repo acme/widgets`. Either way, a verb that needs a state the board or the repository lacks is refused before anything changes. `project_states` is not used: a milestone's status is written in fixed words (see below).
- **`auth_env`** names the variable holding the token, `GITHUB_TOKEN` by default: an upper-case name containing `GITHUB`. It is looked up in the environment, then `.env.local`, and without it the backend uses `gh auth token`. The token needs the repo scope, and with a board the project scope too: for gh's own, run `gh auth refresh -s project`. A fine-grained token needs Issues, and Projects for a board, read and write. Without a board the backend never reads the issues' board items, so a repo-scoped token is enough. It is sent only to api.github.com, as a bearer token, never along a redirect, and only when it is shaped like a GitHub token (`ghp_`, `github_pat_`, `gho_`, `ghu_`, `ghs_`).

## Preparing the repository

`work-item prepare` creates the state labels a label-only binding names that the repository lacks, each with a colour and a description saying what it means; `work-item prepare --check` only lists them, and `work-item doctor` reports them as `tracker-setup` findings. With a board it creates nothing: it reports a board the token can't see or that has no Status field, and each Status option the binding names that the board lacks, to add in the board's field settings. An option is never added through the API, because GitHub's only way to change a single-select field's options replaces them all, which can clear every item's Status.

## The fixed questions

1. **What is a project?** A milestone of the repository. Its id is the milestone's number. The verbs also accept its title when no other milestone shares it: a number is matched before any title, and a shared title is refused. An item names its project by title.
2. **Now, next and later?** A milestone has no status, so the backend keeps it in a header at the top of the milestone's description, one line per field, then a blank line, then the shared context:

   ```
   Status: now
   Priority: 1
   Done when: an editor can download last month's invoices as CSV

   Shared context, constraints and non-goals.
   ```

   `Status` is `later`, `next`, `now`, `done` or `dropped`. `done` and `dropped` close the milestone, and the others open it. An open milestone with no `Status` reads as `later`, and a closed one as `done` unless its `Status` says `dropped`.
3. **The done-when?** The header's `Done when:` line, so it is one line. The rest of the description is the project's content.
4. **Order and blockers?**
   - **Across projects:** the header's `Priority`, 1 first. A milestone without one sorts last, by milestone number; a due date plays no part.
   - **Within a project:** GitHub's issue dependencies ("blocked by"). `work-item link` adds or removes one. An issue lists only its open blockers, in any repository.
   - **Age:** the issue's creation time.
5. **Ticking a box?** The `- [ ]` lines in the issue's body. `work-item tick` rewrites the body and reads it back.
6. **Claiming?** `work-item claim` assigns the issue to the token's owner and sets its state to `in_progress` — the board's option, or the label — then reads the state back. An issue with no milestone is claimed like any other. `work-item release` removes the issue's assignees and sets its state to `todo`, refusing an issue that is not in progress or in review, or is assigned to someone else.

### With a board

An open issue reads its Status option on the board. An open issue that is not on the board, or whose option the binding doesn't name, reads as `backlog`. An open issue on the `done` or `canceled` option was moved on the board without being closed: it reads as `in_review`, its `conflicting_states` lists `in_review` and the resolved state, and `work-item doctor` reports it as a `state-conflict` finding, which a move to `done` or `canceled` settles by closing it. A closed issue reads by its close reason, whatever its Status says: completed as `done`, not planned or duplicate as `canceled`. A board's built-in workflow that sets Status to Done on close therefore can't turn a canceled issue into a done one. `work-item create` puts the new issue on the board. `move` to `done` or `canceled` sets the Status and then closes the issue with the matching reason, and a move from either back to an open state reopens it first.

### With labels

An open issue reads its state label, and one with none reads as `backlog`. A closed issue reads by its close reason, as above. A move adds the new state's label and then removes the others, so the issue never reads as backlog in between; `work-item create` puts the label on in the same write that files the issue. A move to `done` or `canceled` removes the state labels and closes the issue with the matching reason.

Two moves racing can leave an issue with two state labels. It then reads as the state furthest along (in review, then in progress, then todo), the item's `conflicting_states` lists every state its labels record, and `work-item doctor` reports it as a `state-conflict` finding; a move to the state it is in leaves only that state's label. The item's `labels` never list a state label, only the issue's other labels, the ones the method has none of, and `work-item edit --remove-label` removes only those: a state changes through a move.

## What degrades

| Concept | On GitHub |
|---|---|
| project comment | Unsupported: a milestone has no comments. Comment on one of its issues, or add the note to the milestone's description. |
| project status, priority, done-when | Text in the milestone's description, not fields: editing the header by hand works, provided each line keeps its `Key: value` shape at the top. |
| start and target dates | Read back only, from a `Start:` header line and the milestone's due date left from before projects were undated; nothing writes either, and an edit leaves them as they are. |
| state labels | Without a board, labels are text anyone can add in GitHub's UI: one added by hand is read like one the backend set. |
| sub-issues and labels | The method has neither, but GitHub does, so an issue's `parent`, `children` and `labels` are read for `work-item doctor` to find; `edit --no-parent` and `--remove-label` undo them. Nothing files a sub-issue or adds a label. |
| assignees | An issue may have several; the first is the item's assignee, and `release` removes them all. |
| listing | A listing reads at most 2000 issues, milestones or comments on one issue, an issue at most 50 blockers or labels and 20 boards, and a repository at most 2000 labels. Past that it fails rather than truncating, since a cut-short listing would read as a smaller board. A listing of open states reads open issues only. |

## Testing

The backend is tested, with a board and with labels, against a fake repository (`tests/github_fake.py`), never against GitHub. Every GraphQL operation the backend sends the fake is checked against a subset of GitHub's published schema, `tests/fixtures/github-schema.graphql`, which `tests/fixtures/github_schema_subset.py` cuts from the full schema. The milestone writes and label creation are answered as REST answers them, and the HTTP transport itself is tested against a local server. What the fake can't vouch for is GitHub's behaviour beyond the schema, so run a live check against a real repository only after asking.
