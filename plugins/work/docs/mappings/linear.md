# Mapping: Linear (`backend: "linear"`)

One Linear team's issues and projects, through Linear's GraphQL API with the developer's personal API key. Linear holds the method natively, so this is the reference mapping: nothing degrades, and every verb is supported.

```json
{
  "version": 1,
  "backend": "linear",
  "linear": { "team": "ENG" },
  "states": { "backlog": "Backlog", "todo": "Todo", "in_progress": "In Progress", "in_review": "In Review", "done": "Done", "canceled": "Canceled" },
  "project_states": { "later": "Backlog", "next": "Planned", "now": "In Progress", "done": "Completed", "dropped": "Canceled" }
}
```

- **`team`** is the team's key or its name. A value shaped like a key (`ENG`) matches team keys only, and any other value matches team names regardless of case. Give the key: issue ids carry it (`ENG-123`), so the plan gate can find an item's section from the binding alone. A team given by name leaves the gate to narrow ids to the key of the item the tree is bound to, which it can't do before the first claim.
- **`states`** names the team's workflow state for each method state, and **`project_states`** names the workspace's project status for each project state. Both are required, and names match without regard to case. A state the binding doesn't name, such as a team's extra QA state, reads by its Linear type: triage and backlog as backlog, unstarted as todo, started as in_progress, completed as done, canceled as canceled. A project status reads the same way: backlog and paused as later, planned as next, started as now, completed as done, canceled as dropped. Only a state the binding names `in_review` reads as in_review, because review is a claim the user acts on.
- **`auth_env`** names the variable holding the key, `LINEAR_API_KEY` by default: an upper-case name containing `LINEAR`. Create the key at linear.app → Settings → Security → Personal API keys. It is sent in `Authorization` verbatim, as Linear expects of a personal key, never along a redirect, and only when it starts `lin_api_`: the binding is committed, so whoever writes it picks the variable, and it must not be able to send some other secret to Linear. An OAuth access token, which needs a `Bearer` prefix, is not supported.
- **`workspace`** is accepted but unused: links come from the API.

`work-item prepare --check`, and `work-item doctor` as `tracker-setup` findings, report each workflow state or project status the binding names that the team or workspace lacks. Nothing is created: a team's workflow is an admin's to change.

## The fixed questions

1. **What is a project?** A Linear project the team belongs to. Its id is the project's slug id, the short hex at the end of its URL. The verbs also accept its UUID, or its name when no other project in the team shares it: an id is matched before any name, and a shared name is refused, so give the slug id. An item names its project by name.
2. **Now, next and later?** The project's status, by `project_states`.
3. **The done-when?** The project's summary, which is Linear's short description (at most 255 characters) shown under the project's name. Its content is the project's description: shared context, constraints and non-goals.
4. **Order and blockers?**
   - **Across projects:** order is the project's priority, from 1 (urgent) to 4 (low). No priority (0) sorts last. Ties are broken by Linear's manual project order.
   - **Within a project:** order comes from blocks relations; `work-item link` adds or removes one. An issue lists only its open blockers, in any team, so one blocked from another team is held too.
   - **Age:** the issue's creation time.
5. **Ticking a box?** The `- [ ]` lines in the issue's description. `work-item tick` rewrites the description and reads it back.
6. **Claiming?** `work-item claim` assigns the issue to the key's owner and moves it to the `in_progress` state, then reads it back. An issue with no project is claimed like any other. The skill then binds the task marker. `work-item release` undoes a claim: it unassigns the issue and moves it to the `todo` state, reading both back, and refuses before any write an issue that is not in progress or in review, is assigned to someone else, or whose team lacks the `todo` state.

## What degrades

Nothing in the method. The limits are Linear's:

| Concept | In Linear |
|---|---|
| project comment | A comment on the project, not a project update. |
| project priority | Only 0 to 4; `--priority` outside that is refused. Four priorities can't order more than four Now projects, so a tie falls back to Linear's manual order. |
| a long done-when | A summary holds at most 255 characters, so a longer done-when is refused as a usage error; keep it to one sentence and put the rest in the content. |
| sub-issues and labels | The method has neither, but Linear does, so an issue's `parent`, `children` and `labels` are read for `work-item doctor` to find; `edit --no-parent` and `--remove-label` undo them. Nothing files a sub-issue or adds a label. |
| listing | A listing reads at most 2000 issues, projects or comments on one issue, and an issue at most 50 relations or labels (of its children only the first 50 are read, enough to tell a parent: each child names its own); past that it fails rather than truncating, since a cut-short listing would read as a smaller board. `queue` reads the Now projects' open issues, one read per project, and, without `--project`, the queued or claimed issues with no project in one more. |

## Testing

The backend is tested against a fake workspace (`tests/linear_fake.py`), never against Linear. Every operation the backend sends the fake is checked against a subset of Linear's published schema, `tests/fixtures/linear-schema.graphql`, which `tests/fixtures/linear_schema_subset.py` cuts from the full schema. The fake answers with only the fields a request selected; the HTTP transport itself is tested against a local server. What the fake can't vouch for is Linear's behaviour beyond the schema, so run a live check against a real workspace only after asking.
