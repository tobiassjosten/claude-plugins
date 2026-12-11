"""Cut tests/fixtures/linear-schema.graphql out of Linear's published schema.

    python3 linear_schema_subset.py <path to schema.graphql>

The full schema is Linear's own (github.com/linear/linear, MIT), at
packages/sdk/src/schema.graphql; download it by hand — this script reads only
the local file. It keeps the types the linear backend's operations touch, cut
as schema_subset.py describes. When the backend uses something not kept here,
the checker says so: add a root query or mutation to ROOT_FIELDS, any other
type to TYPES, and regenerate.
"""

import os
import sys

import schema_subset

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
HEADER = [
    "# The types the work plugin's linear backend touches, cut from Linear's",
    "# published schema (github.com/linear/linear, MIT,",
    "# packages/sdk/src/schema.graphql) by linear_schema_subset.py. Generated:",
    "# regenerate rather than edit.",
]


if __name__ == "__main__":
    schema_subset.main(sys.argv[1], ROOT_FIELDS, TYPES, HEADER, OUT)
