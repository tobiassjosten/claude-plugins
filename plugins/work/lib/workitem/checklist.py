"""The Acceptance Criteria and Definition of Done checklists inside an item's
description, and ticking one of their boxes.

Every tracker the method runs on keeps them as `- [ ]` lines in a markdown
description (Linear has no separate field; Jira's ADF is converted before it
gets here), so ticking is a read-modify-write of the whole description. A box is
chosen by its 1-based index across the description, or by text that must match
exactly one box — an ambiguous match is refused rather than guessed.
"""

import re

from .errors import NotFound, Usage

# At any indentation: descriptions and plans nest fences in list items.
FENCE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})")
BOX = re.compile(r"^(\s*[-*+]\s+\[)([ xX])(\]\s+)(.*)$")
HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$")


def outside_fences(lines):
    """For each line, whether it is outside a fenced code block: a heading
    quoted in a fence is example text, not structure. As in CommonMark, a fence
    closes only on a run of the same character at least as long as its
    opening."""
    out, fence = [], None
    for line in lines:
        match = FENCE_RE.match(line)
        if fence is None:
            if match:
                fence = match.group(1)
            out.append(fence is None)
        else:
            if match and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence) \
                    and not line.strip().lstrip(fence[0]):
                fence = None
            out.append(False)
    return out


def _unfenced(description):
    """(line number, line) for every line outside a code fence."""
    lines = description.split("\n")
    for line_no, (line, live) in enumerate(zip(lines, outside_fences(lines))):
        if live:
            yield line_no, line


def headings(description):
    """The headings outside code fences, lowercased, whitespace collapsed."""
    out = []
    for _, line in _unfenced(description):
        heading = HEADING.match(line)
        if heading:
            out.append(re.sub(r"\s+", " ", heading.group(1)).strip().lower())
    return out


def boxes(description):
    """Every checkbox: dicts of index, section, checked, text and line."""
    out = []
    section = None
    for line_no, line in _unfenced(description):
        heading = HEADING.match(line)
        if heading:
            section = heading.group(1)
            continue
        box = BOX.match(line)
        if box:
            out.append({
                "index": len(out) + 1,
                "section": section,
                "checked": box.group(2) != " ",
                "text": box.group(4).strip(),
                "line": line_no,
            })
    return out


def _select(found, selector):
    if not found:
        raise NotFound("the description has no checklist")
    if selector.isdigit():
        index = int(selector)
        if not 1 <= index <= len(found):
            raise NotFound(f"no checkbox {index}; there are {len(found)}")
        return found[index - 1]
    wanted = selector.strip().lower()
    exact = [b for b in found if b["text"].lower() == wanted]
    if len(exact) == 1:
        return exact[0]
    partial = [b for b in found if wanted in b["text"].lower()]
    if len(partial) == 1:
        return partial[0]
    if not partial:
        raise NotFound(f"no checkbox matches {selector!r}")
    listing = "; ".join(f"{b['index']}: {b['text']}" for b in partial)
    raise Usage(f"{selector!r} matches {len(partial)} checkboxes ({listing}); pass its index")


def tick(description, selector, checked=True):
    """(new description, the box) with the selected box set to `checked`.

    Ticking a box already in that state returns the description unchanged.
    """
    box = _select(boxes(description), selector)
    lines = description.split("\n")
    match = BOX.match(lines[box["line"]])
    lines[box["line"]] = match.group(1) + ("x" if checked else " ") + match.group(3) + match.group(4)
    return "\n".join(lines), dict(box, checked=checked)
