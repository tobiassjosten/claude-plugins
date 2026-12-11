"""Cut tests/fixtures/github-schema.graphql out of GitHub's published schema.

    python3 github_schema_subset.py <path to schema.docs.graphql>

The full schema is GitHub's public one, published at
https://docs.github.com/public/fpt/schema.docs.graphql; download it by hand —
this script reads only the local file. It keeps the types the github backend's
operations touch, cut as schema_subset.py describes. When the backend uses
something not kept here, the checker says so: add a root query or mutation to
ROOT_FIELDS, any other type to TYPES, and regenerate.
"""

import os
import sys

import schema_subset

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
HEADER = [
    "# The types the work plugin's github backend touches, cut from GitHub's",
    "# published schema (https://docs.github.com/public/fpt/schema.docs.graphql)",
    "# by github_schema_subset.py. Generated: regenerate rather than edit.",
]


if __name__ == "__main__":
    schema_subset.main(sys.argv[1], ROOT_FIELDS, TYPES, HEADER, OUT)
