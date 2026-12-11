"""Cut tests/fixtures/github-schema.graphql out of GitHub's published schema.

    python3 github_schema_subset.py <path to schema.docs.graphql>

The full schema is GitHub's public one, published at
https://docs.github.com/public/fpt/schema.docs.graphql; download it by hand —
this script reads only the local file. It keeps the types the github backend's
operations touch, with descriptions and directives dropped and every member on
one line, which is all the test suite's GraphQL checker reads. A type keeps the
interfaces it implements, and a union its members, so the checker can tell
which inline fragments apply. When the backend uses something not kept here,
the checker says so: add a root query or mutation to ROOT_FIELDS, any other
type to TYPES, and regenerate.
"""

import os
import re
import sys

ROOT_FIELDS = {
    "Query": {"repository", "repositoryOwner", "viewer"},
    "Mutation": {"createIssue", "updateIssue", "closeIssue", "reopenIssue",
                 "addProjectV2ItemById", "updateProjectV2ItemFieldValue", "addComment",
                 "updateIssueComment", "addAssigneesToAssignable",
                 "removeAssigneesFromAssignable", "addLabelsToLabelable",
                 "removeLabelsFromLabelable",
                 "removeSubIssue", "addBlockedBy", "removeBlockedBy"},
}
TYPES = [
    "Repository", "RepositoryOwner", "User", "Organization", "ProjectV2",
    "ProjectV2FieldConfiguration", "ProjectV2SingleSelectField",
    "ProjectV2SingleSelectFieldOption", "ProjectV2Item", "ProjectV2ItemConnection",
    "ProjectV2ItemFieldValue", "ProjectV2ItemFieldSingleSelectValue",
    "Issue", "IssueConnection", "IssueState", "IssueStateReason", "IssueClosedStateReason",
    "IssueFilters", "Milestone", "MilestoneConnection", "MilestoneState", "PageInfo",
    "UserConnection", "LabelConnection", "Label", "IssueComment", "IssueCommentConnection",
    "IssueCommentEdge", "Actor", "IssueOrder", "IssueOrderField", "OrderDirection",
    "CreateIssueInput", "CreateIssuePayload", "UpdateIssueInput", "UpdateIssuePayload",
    "CloseIssueInput", "CloseIssuePayload", "ReopenIssueInput", "ReopenIssuePayload",
    "AddProjectV2ItemByIdInput", "AddProjectV2ItemByIdPayload",
    "UpdateProjectV2ItemFieldValueInput", "UpdateProjectV2ItemFieldValuePayload",
    "ProjectV2FieldValue", "AddCommentInput", "AddCommentPayload",
    "UpdateIssueCommentInput", "UpdateIssueCommentPayload",
    "AddAssigneesToAssignableInput", "AddAssigneesToAssignablePayload",
    "RemoveAssigneesFromAssignableInput", "RemoveAssigneesFromAssignablePayload",
    "AddLabelsToLabelableInput", "AddLabelsToLabelablePayload",
    "RemoveLabelsFromLabelableInput", "RemoveLabelsFromLabelablePayload",
    "RemoveSubIssueInput", "RemoveSubIssuePayload", "AddBlockedByInput",
    "AddBlockedByPayload", "RemoveBlockedByInput", "RemoveBlockedByPayload",
]
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "github-schema.graphql")


def strip(text):
    """`text` without descriptions and without directives."""
    text = re.sub(r'"""[\s\S]*?"""', "", text)
    text = re.sub(r'(?m)^\s*"(?:[^"\\]|\\.)*"\s*$', "", text)
    return re.sub(r'\s*@\w+\((?:[^()"]|"(?:[^"\\]|\\.)*")*\)|\s*@\w+\b(?! on )', "", text)


def blocks(text):
    """{name: (kind, header suffix, [member lines joined to one line each])}."""
    out = {}
    for m in re.finditer(r"(?m)^(type|input|enum|interface) (\w+)([^{]*)\{\n([\s\S]*?)^\}", text):
        kind, name, header, body = m.groups()
        implements = re.findall(r"\w+", header.split("implements", 1)[1]) if "implements" in header else []
        members, current = [], ""
        for line in body.splitlines():
            line = line.strip()
            if not line:
                continue
            current = f"{current} {line}".strip() if current else line
            if current.count("(") == current.count(")"):
                members.append(re.sub(r"\(\s+", "(", re.sub(r"\s+\)", ")", current)))
                current = ""
        suffix = f" implements {' & '.join(implements)}" if implements else ""
        out[name] = (kind, suffix, members)
    for m in re.finditer(r"(?m)^union (\w+)\s*=[ \t]*([^\n]*(?:\n[ \t]*\|[^\n]*)*)", text):
        out[m.group(1)] = ("union", " = " + " | ".join(re.findall(r"\w+", m.group(2))), None)
    return out


def main(path):
    with open(path, encoding="utf-8") as f:
        text = strip(f.read())
    found = blocks(text)
    scalars = re.findall(r"(?m)^scalar (\w+)", text)
    lines = [
        "# The types the work plugin's github backend touches, cut from GitHub's",
        "# published schema (https://docs.github.com/public/fpt/schema.docs.graphql)",
        "# by github_schema_subset.py. Generated: regenerate rather than edit.",
        "",
    ]
    lines += [f"scalar {s}" for s in scalars]
    for name in ["Query", "Mutation", *TYPES]:
        if name not in found:
            sys.exit(f"{name} is not in the schema")
        kind, suffix, members = found[name]
        if kind == "union":
            lines += ["", f"union {name}{suffix}"]
            continue
        if name in ROOT_FIELDS:
            members = [m for m in members if re.match(r"\w+", m).group() in ROOT_FIELDS[name]]
        lines += ["", f"{kind} {name}{suffix} {{", *(f"  {m}" for m in members), "}"]
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
