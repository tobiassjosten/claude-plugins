# code

How a project's code is designed and written, as **methods** — `ddd`, `hexagonal`, `solid` — that a repository opts into. It sits beside [`work`](../work/), which carries how a change gets from idea to the default branch, and [`docs`](../docs/), which carries how a project documents itself.

A repository declares its methods in a committed file, for the plugin's hooks to put exactly those into every session and subagent there. No method is a skill, so a project that adopts none pays nothing for the plugin, not even a skill description in its listing.

**The scope test** for anything added to this plugin: does it change how the code is designed or written? Tooling, release and workflow belong elsewhere.

The plugin holds the methods, the declaration, its schema, the hooks that inject what it declares, the `code-methods` command and `/code:adopt`, which writes the declaration. `/code:adopt` is invoked by the user only, so it adds nothing to Claude's skill listing either.

## Enabling it

Enable `code@tobiassjosten` per project in its `.claude/settings.json`, or user-wide (`enabledPlugins` in `~/.claude/settings.json`); see the [marketplace README](../../README.md#install). Either way, a project **opts in to methods** by committing its declaration, `.claude/code-methods.json`, which `/code:adopt` writes. Without one, the plugin does nothing there.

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

## `/code:adopt`

Writes or updates the repository's declaration, at its git top level.

- `/code:adopt ddd solid` adds the named methods and variants: an existing declaration keeps its methods in their order, with each new name appended, and a name already declared is skipped. A name the plugin does not hold, or that `code-methods list` gives a `problem`, is named, with the ones it can use, and nothing is written.
- `/code:adopt` alone lists the methods and variants the plugin holds, and what the declaration holds now, and asks which to declare; the answer becomes the whole list.

An existing declaration that `code-methods validate` faults is reported first: one whose faults lie outside its method names needs a hand edit, and `/code:adopt` alone rewrites a list that names a method the plugin cannot use. Either way it shows the resulting file and writes it only on approval. An update changes `methods` alone and keeps every other field as it stands; a new declaration gets `$schema`, `version` and `methods`. It then runs `code-methods validate`, and puts an update that fails it back as it was. The file is left for the user to commit.

## The hooks

Both read the declaration from the repository Claude Code runs in — the hook input's `cwd`, else `CLAUDE_PROJECT_DIR`, raised to its git top level, the order `work`'s hooks use — and print nothing where there is none.

- **SessionStart** (startup, resume, clear and compact) injects each declared method through `additionalContext`, as resolved above: each base before its variants, every file once, without its frontmatter, under a short header. A declaration with problems — an unknown method, a schema violation, a file that is not JSON — is reported in **one line**, `code: …`, with what `code-methods validate` would name, asking Claude to tell the user; the methods it names validly are still injected. A plugin whose own methods directory is missing or cannot be read gets a line of its own, since the fault is the install's, and no methods are injected.
- **SubagentStart** injects the same methods into every subagent, since what SessionStart injected does not reach one. The problem line is left to session start.

**The cap.** Claude Code caps each hook's `additionalContext` at 10,000 characters ([platform facts](../../README.md#platform-facts-this-relies-on)), and this plugin's output — header, problem line and overflow line included — counts on its own, apart from `work`'s. Over it, whole methods go in, in resolved order, up to the cap; at the first that does not fit, it and every later one are left out, so a variant never arrives without its base, and one line names them with their paths for Claude to read, or, where the paths do not fit, with the directory that holds them; where not even the names fit, the line is cut after the directory. A method whose file cannot be read is left out the same way, with every method after it. A method is never cut. The problem line takes at most 1,000 characters, cutting its list of problems rather than its pointer to `code-methods validate`. Length is counted in UTF-16 code units, as Claude Code counts it.

Both hooks **fail open**: an exception, wherever it arises, ends the hook with exit 0 and no output, and the session or subagent starts without the methods.

The logic is `lib/codemethods/inject.py`; `hooks/session_start.py` and `hooks/subagent_start.py` only call it.

## Commands on PATH

- `code-methods list` — every method and variant the plugin holds, as JSON: each with its `base` (`null` for a method that is no variant), its `fault` (`null` unless the file cannot be used: a bad name, an unreadable file, bad frontmatter) and its `problem` (`null` unless declaring it would fail `code-methods validate`: its fault, a base that is missing or cannot be used, or a variant not named for its base).
- `code-methods validate` — checks the repository's `.claude/code-methods.json` against the schema and the methods: exits 0 with `{"valid": true, …}` on a valid one, and otherwise exits 2 naming each fault — no declaration, invalid JSON, a schema violation, an unknown method, a method whose file cannot be used, a variant whose base is missing or cannot be used, a variant not named for its base — as `work-item config validate` does. `--root DIR` names the repository; by default it is the git top level of the working directory, else the working directory.

Both read the plugin's own `methods/`, or the directory `--methods-dir DIR` names, which must exist. `-h` prints the usage.

## Development

```sh
(cd plugins/code/tests && python3 -m unittest discover)   # code-methods, variant resolution and the hooks against fixtures/, and the plugin's own methods
```

`make check` at the root runs it with the rest. The resolution of methods into injection order is `lib/codemethods/methods.py`, which the hooks share with the command.
