"""Check the naming and listing rules that `claude plugin validate` does not.

- Each plugin's marketplace entry `name`, manifest `name` and directory name
  agree.
- No marketplace entry sets `version`: the manifest's is the only one.
- No SKILL.md frontmatter sets `name`, so each skill's name is its directory
  name and the two cannot disagree.
- Every SKILL.md has a `description`, and `description` plus `when_to_use`
  fits the 1,536 characters Claude Code's skill listing keeps of them; nothing
  else refuses a longer one, it just loses its tail.

Prints every problem and exits 1 if there is any.
"""

import json
import re
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Claude Code cuts a skill's combined description and when_to_use at this many
# characters in the skill listing (`skillListingMaxDescChars`, default 1536).
LISTING_CAP = 1536


def check_plugins():
    marketplace = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text())
    for entry in marketplace["plugins"]:
        plugin_dir = ROOT / entry["source"]
        manifest = json.loads((plugin_dir / ".claude-plugin/plugin.json").read_text())
        if not entry["name"] == manifest["name"] == plugin_dir.name:
            yield (
                f"plugin {entry['name']}: marketplace entry, manifest name "
                f"({manifest['name']}) and directory ({plugin_dir.name}) differ"
            )
        if "version" in entry:
            yield (
                f"plugin {entry['name']}: the marketplace entry sets version; "
                "set it in plugin.json only"
            )
        if not re.fullmatch(r"[1-9][0-9]*", str(manifest.get("version", ""))):
            yield (
                f"plugin {entry['name']}: plugin.json version must be a "
                "sequential integer string"
            )


def frontmatter(skill_file):
    lines = skill_file.read_text().splitlines()
    if not lines or lines[0] != "---":
        return []
    end = lines.index("---", 1) if "---" in lines[1:] else len(lines)
    return lines[1:end]


def field(lines, key):
    """The value of top-level `key` in frontmatter `lines`, or None if unset.

    Covers the YAML a SKILL.md uses: a plain scalar, its indented continuation
    lines folded by spaces, a single- or double-quoted one, and `|` or `>`
    block scalars. Close enough to count characters, not a YAML parser.
    """
    pattern = re.compile(rf"{re.escape(key)}\s*:(?:\s+(.*))?$")
    for start, line in enumerate(lines):
        match = pattern.match(line)
        if match:
            break
    else:
        return None
    value = (match.group(1) or "").strip()
    # A top-level key starts in column 0; everything indented below it, and
    # blank lines among it, belong to its value.
    rest = []
    for line in lines[start + 1:]:
        if line and not line[0].isspace():
            break
        rest.append(line)
    while rest and not rest[-1].strip():
        rest.pop()

    if value[:1] in ("|", ">"):
        body = textwrap.dedent("\n".join(rest))
        if value[0] == "|":
            return body
        # Folded: lines join with spaces, a blank line is a newline.
        paragraphs = re.split(r"\n\s*\n", body)
        return "\n".join(" ".join(p.split("\n")) for p in paragraphs)

    text = " ".join(part.strip() for part in [value, *rest] if part.strip())
    if len(text) >= 2 and text[0] == text[-1] == "'":
        return text[1:-1].replace("''", "'")
    if len(text) >= 2 and text[0] == text[-1] == '"':
        return re.sub(r"\\(.)", r"\1", text[1:-1])
    return text


def check_skills(root=ROOT):
    for skill_file in sorted(root.glob("plugins/*/skills/*/SKILL.md")):
        lines = frontmatter(skill_file)
        where = skill_file.relative_to(root)
        if field(lines, "name") is not None:
            yield (
                f"{where}: sets name in its frontmatter; "
                "remove it so the directory name is used"
            )
        description = field(lines, "description")
        if not description:
            yield (
                f"{where}: has no description; Claude Code would list the "
                "skill by its first line of content"
            )
            continue
        length = len(description) + len(field(lines, "when_to_use") or "")
        if length > LISTING_CAP:
            yield (
                f"{where}: description and when_to_use are {length} "
                f"characters; Claude Code's skill listing cuts them at "
                f"{LISTING_CAP}"
            )


def main():
    problems = [*check_plugins(), *check_skills()]
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
