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
- **`auth_env`** names the variable holding the key, `LINEAR_API_KEY` by default. Create the key at linear.app → Settings → Security → Personal API keys. It is sent in `Authorization` verbatim, as Linear expects of a personal key. An OAuth access token, which needs a `Bearer` prefix, is not supported.
- **`workspace`** is accepted but unused: links come from the API.

## The fixed questions

1. **What is a project?** A Linear project the team belongs to. Its id is the project's slug id, the short hex at the end of its URL. The verbs also accept its name or UUID, and an item names its project by name.
2. **Now, next and later?** The project's status, by `project_states`.
3. **The done-when?** The project's summary, which is Linear's short description (at most 255 characters) shown under the project's name. Its content is the project's description: shared context, constraints and non-goals.
4. **Order and blockers?**
   - **Across projects:** order is the project's priority, from 1 (urgent) to 4 (low). No priority (0) sorts last. Ties are broken by Linear's manual project order.
   - **Within a project:** order comes from blocks relations; `work-item link` adds or removes one.
   - **Age:** the issue's creation time.
5. **Ticking a box?** The `- [ ]` lines in the issue's description. `work-item tick` rewrites the description and reads it back.
6. **Claiming?** `work-item claim` assigns the issue to the key's owner and moves it to the `in_progress` state, then reads it back. The skill then binds the task marker.

## What degrades

Nothing in the method. The limits are Linear's:

| Concept | In Linear |
|---|---|
| project comment | A comment on the project, not a project update. |
| project priority | Only 0 to 4; `--priority` outside that is refused. Four priorities can't order more than four Now projects, so a tie falls back to Linear's manual order. |
| a long done-when | Linear refuses a summary over 255 characters; keep the done-when to one sentence and put the rest in the content. |
| listing | A listing reads at most 2000 issues or projects and fails rather than truncating: a cut-short listing would read as a smaller board. `queue` reads open issues only. |

## Testing

The backend is tested against a fake workspace (`tests/linear_fake.py`), never against Linear. Every request the tests make is checked against a subset of Linear's published schema, `tests/fixtures/linear-schema.graphql`, which `tests/fixtures/linear_schema_subset.py` cuts from the full schema. The fake answers with only the fields a request selected. What the fake can't vouch for is Linear's behaviour beyond the schema, so run a live check against a real workspace only after asking.
