# code

How a project's code is designed and written, as **methods** — `ddd`, `hexagonal`, `solid` — that a repository opts into. It sits beside [`work`](../work/), which carries how a change gets from idea to the default branch, and [`docs`](../docs/), which carries how a project documents itself.

A repository declares its methods in a committed file, for the plugin's hooks to put exactly those into every session and subagent there. No method is a skill, so a project that adopts none pays nothing for the plugin, not even a skill description in its listing.

**The scope test** for anything added to this plugin: does it change how the code is designed or written? Tooling, release and workflow belong elsewhere.

The hooks that inject the methods and `/code:adopt`, which writes the declaration, are still to come; today the plugin holds the methods, the declaration, its schema and the `code-methods` command.

## Enabling it

Enable `code@tobiassjosten` per project in its `.claude/settings.json`, or user-wide (`enabledPlugins` in `~/.claude/settings.json`); see the [marketplace README](../../README.md#install). Either way, a project **opts in to methods** by committing its declaration, `.claude/code-methods.json`. Without one, the plugin does nothing there.

## The declaration: `.claude/code-methods.json`

Committed, so everyone working on the repository, in every worktree, shares it.

```json
{
  "$schema": "https://raw.githubusercontent.com/tobiassjosten/claude-plugins/main/plugins/code/schema/code-methods.schema.json",
  "version": 1,
  "methods": ["ddd", "solid"]
}
```

| Key | Meaning |
|---|---|
| `version` | Always `1`. |
| `methods` | Method and variant names, each once, in the order they are injected. A variant brings its base with it. |
| `$schema` | Optional, for editors. |

The full rules are in [`schema/code-methods.schema.json`](schema/code-methods.schema.json); `code-methods validate` checks them, and that every name is a method the plugin has.

## Methods and variants

The plugin holds three methods:

- `ddd` — domain-driven design: the business's language in the code, behaviour on the domain objects, aggregates, value objects, domain events and bounded contexts.
- `hexagonal` — ports and adapters: a core free of infrastructure, ports the core owns, adapters at the edge wired at the composition root.
- `solid` — the five SOLID principles, as heuristics for where a design will hurt under change.

A method is one file, `methods/<name>.md`, written as directives with no introduction or background, since the hooks put it in full into every session and subagent of a repository that declares it. Each is at most 2,000 characters, which a test enforces: Claude Code caps a hook's `additionalContext` at 10,000 characters, which the methods a repository declares share with the hook's own lines. A **variant** builds on a base method and holds only the difference: it is named `<method>-<qualifier>` (`ddd-go`, `hexagonal-cqrs`) and names its base in its frontmatter:

```markdown
---
base: ddd
---
```

A declared variant brings its base with it, ahead of it, and each file comes once, however many declared variants share a base: `["ddd-go", "ddd-cqrs"]` resolves to `ddd`, `ddd-go`, `ddd-cqrs`. A variant whose base file is missing, or whose name does not start with `<base>-`, is a fault `code-methods validate` names.

## Commands on PATH

- `code-methods list` — every method and variant the plugin holds, as JSON: each with its `base` (`null` for a method that is no variant) and its `fault` (`null` unless the file cannot be used: a bad name, an unreadable file, bad frontmatter).
- `code-methods validate` — checks the repository's `.claude/code-methods.json` against the schema and the methods: exits 0 with `{"valid": true, …}` on a valid one, and otherwise exits 2 naming each fault — no declaration, invalid JSON, a schema violation, an unknown method, a variant whose base is missing — as `work-item config validate` does. `--root DIR` names the repository; by default it is the git top level of the working directory, else the working directory.

Both read the plugin's own `methods/`, or the directory `--methods-dir DIR` names, which must exist. `-h` prints the usage.

## Development

```sh
(cd plugins/code/tests && python3 -m unittest discover)   # code-methods and variant resolution against fixtures/, and the plugin's own methods
```

`make check` at the root runs it with the rest. The resolution of methods into injection order is `lib/codemethods/methods.py`, which the hooks will share with the command.
