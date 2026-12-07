"""Cut tests/fixtures/linear-schema.graphql out of Linear's published schema.

    python3 linear_schema_subset.py <path to schema.graphql>

The full schema is Linear's own (github.com/linear/linear, MIT), at
packages/sdk/src/schema.graphql; download it by hand — this script reads only
the local file. It keeps the types the linear backend's operations touch, with
descriptions dropped and every field on one line, which is all the test
suite's GraphQL checker reads. When the backend uses something not kept here,
the checker says so: add a root query or mutation to ROOT_FIELDS, any other
type to TYPES, and regenerate.
"""

import os
import re
import sys

ROOT_FIELDS = {
    "Query": {"issue", "issues", "teams", "projectStatuses", "viewer"},
    "Mutation": {"issueCreate", "issueUpdate", "issueRelationCreate", "issueRelationDelete",
                 "commentCreate", "commentUpdate", "projectCreate", "projectUpdate"},
}
TYPES = [
    "Issue", "IssueConnection", "PageInfo", "WorkflowState", "WorkflowStateConnection",
    "Team", "TeamConnection", "User", "Project", "ProjectConnection", "ProjectStatus",
    "ProjectStatusConnection", "Comment", "CommentConnection", "IssueRelation",
    "IssueRelationConnection", "IssuePayload", "CommentPayload", "ProjectPayload",
    "IssueRelationPayload", "DeletePayload",
    "IssueFilter", "TeamFilter", "NullableUserFilter", "BooleanComparator",
    "WorkflowStateFilter", "StringComparator", "NullableStringComparator",
    "NullableProjectFilter", "EntityIdentifierIDComparator", "IDComparator",
    "IssueCreateInput", "IssueUpdateInput", "IssueRelationCreateInput", "ProjectCreateInput",
    "ProjectUpdateInput", "CommentCreateInput", "CommentUpdateInput",
    "IssueRelationType", "ProjectStatusType", "PaginationOrderBy",
    "IssueLabel", "IssueLabelConnection",
]
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "linear-schema.graphql")


def strip(text):
    """`text` without descriptions and without directives on its members."""
    text = re.sub(r'"""[\s\S]*?"""', "", text)
    text = re.sub(r'(?m)^\s*"(?:[^"\\]|\\.)*"\s*$', "", text)
    return re.sub(r'\s*@\w+\((?:[^()"]|"(?:[^"\\]|\\.)*")*\)|\s*@\w+\b(?! on )', "", text)


def blocks(text):
    """{name: (kind, [member lines joined to one line each])}."""
    out = {}
    for m in re.finditer(r"(?m)^(type|input|enum) (\w+)[^{\n]*\{\n([\s\S]*?)^\}", text):
        kind, name, body = m.groups()
        members, current = [], ""
        for line in body.splitlines():
            line = line.strip()
            if not line:
                continue
            current = f"{current} {line}".strip() if current else line
            if current.count("(") == current.count(")"):
                members.append(re.sub(r"\(\s+", "(", re.sub(r"\s+\)", ")", current)))
                current = ""
        out[name] = (kind, members)
    return out


def main(path):
    with open(path, encoding="utf-8") as f:
        text = strip(f.read())
    found = blocks(text)
    scalars = re.findall(r"(?m)^scalar (\w+)", text)
    lines = [
        "# The types the work plugin's linear backend touches, cut from Linear's",
        "# published schema (github.com/linear/linear, MIT,",
        "# packages/sdk/src/schema.graphql) by linear_schema_subset.py. Generated:",
        "# regenerate rather than edit.",
        "",
    ]
    lines += [f"scalar {s}" for s in scalars]
    for name in ["Query", "Mutation", *TYPES]:
        if name not in found:
            sys.exit(f"{name} is not in the schema")
        kind, members = found[name]
        if name in ROOT_FIELDS:
            members = [m for m in members if re.match(r"\w+", m).group() in ROOT_FIELDS[name]]
        lines += ["", f"{kind} {name} {{", *(f"  {m}" for m in members), "}"]
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
