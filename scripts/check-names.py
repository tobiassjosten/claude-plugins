"""Check the naming rules that `claude plugin validate` does not.

- Each plugin's marketplace entry `name`, manifest `name` and directory name
  agree.
- No marketplace entry sets `version`: the manifest's is the only one.
- No SKILL.md frontmatter sets `name`, so each skill's name is its directory
  name and the two cannot disagree.

Adapted from the claude-stim marketplace's script of the same name. Prints every
problem and exits 1 if there is any.
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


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


def check_skills():
    for skill_file in sorted(ROOT.glob("plugins/*/skills/*/SKILL.md")):
        # A top-level key starts in column 0; block scalar lines are indented.
        if any(re.match(r"name\s*:", line) for line in frontmatter(skill_file)):
            yield (
                f"{skill_file.relative_to(ROOT)}: sets name in its frontmatter; "
                "remove it so the directory name is used"
            )


problems = [*check_plugins(), *check_skills()]
for problem in problems:
    print(problem, file=sys.stderr)
sys.exit(1 if problems else 0)
