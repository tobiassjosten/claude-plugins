# Setting up a project's work-item binding

`/work:migrate` follows these steps as its first one, when a project has no binding; it then checks the board and the repository, and records the setup it checked against in the binding's `"setup"` key.

A project tracks its work with this plugin once it commits `.claude/work-item-source.json`, the **binding**: which backend holds its items, where, and what the tracker calls each of the method's states. Without one the method is off in that project — the session-start notice says so in one line — while `/work:review`, `/work:polish`, `/work:commit`, `/work:ship` and the rest work regardless. Set a binding up only when the user asks for it.

1. Work out the binding from what the project already documents — `README.md`, `CLAUDE.md`, `AGENTS.md`, `docs/` — and from the repository: a Backlog.md board, a `TODO.md`, a directory of per-task markdown files, a tracker's MCP server in `.mcp.json`, a tracker named in the docs. The session-start notice lists the signals it found.
2. Decide: the backend (`linear`, `jira`, `backlog`, `todo` or `files`); its coordinates (Linear: team; Jira: site and project key; todo: the file; files: the directory); for linear or jira, the tracker's names for every method state (items: backlog, todo, in_progress, in_review, done, canceled; projects: later, next, now, done, dropped); the time box in days (default 7); and where the project's verification set is defined.
3. Ask the user, in one `AskUserQuestion`, only for what the documentation and repository leave open. Never guess a tracker's state names.
4. Write `.claude/work-item-source.json` (schema: `schema/work-item-source.schema.json` under the plugin root; the backend's mapping: `docs/mappings/`), then run `work-item config validate` and fix what it reports. The file is committed, so every worktree shares it; credentials never go in it.
5. If the project's `CLAUDE.md` states the method's rules itself (task workflow, issue template, hard rules), tell the user: they would apply twice, and moving onto the plugin includes removing them.

Run no `work-item` verb other than `config` until the file exists.
