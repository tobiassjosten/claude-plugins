"""The schema checker and the fakes hold the backends to what their trackers
accept, so they are tested too: a check that passes everything would vouch for
nothing."""

import unittest

import support  # noqa: F401
import graphql_lite
from github_fake import SCHEMA as GITHUB
from linear_fake import FakeLinear

SCHEMA = graphql_lite.Schema()


def errors(query, variables=None):
    return graphql_lite.validate(SCHEMA, graphql_lite.parse(query), variables or {})


class ValidateTest(unittest.TestCase):
    def test_a_valid_operation(self):
        self.assertEqual(errors("query Q($id: String!) { issue(id: $id) { id identifier } }", {"id": "x"}), [])

    def test_unknown_fields_and_arguments(self):
        self.assertIn("Q.issue.nope: Issue has no field nope",
                      errors("query Q($id: String!) { issue(id: $id) { nope } }", {"id": "x"}))
        self.assertIn("Q.viewer(first): no such argument", errors("query Q { viewer(first: 1) { id } }"))

    def test_a_nullable_variable_cannot_fill_a_required_argument(self):
        self.assertIn("Q.issue(id): $id is String, wants String!",
                      errors("query Q($id: String) { issue(id: $id) { id } }", {"id": "x"}))

    def test_an_input_missing_a_required_member(self):
        found = errors("mutation M($input: IssueCreateInput!) { issueCreate(input: $input) { success } }",
                       {"input": {"title": "t"}})
        self.assertIn("$input.teamId: required by IssueCreateInput, missing", found)

    def test_literals(self):
        self.assertIn("Q.issue.comments(orderBy): a quoted string for enum PaginationOrderBy",
                      errors('query Q($id: String!) { issue(id: $id) { comments(orderBy: "createdAt") '
                             '{ nodes { id } } } }', {"id": "x"}))
        self.assertIn("$input.sortOrder: True is not a Float",
                      errors("mutation M($input: IssueUpdateInput!) { issueUpdate(id: \"x\", input: $input) "
                             "{ success } }", {"input": {"sortOrder": True}}))

    def test_arguments_and_selections(self):
        self.assertIn("Q.issue: required argument id missing", errors("query Q { issue { id } }"))
        self.assertIn("Q.viewer: User needs a selection", errors("query Q { viewer }"))
        self.assertIn("Q.viewer.id: ID has no fields to select", errors("query Q { viewer { id { x } } }"))

    def test_a_non_null_argument_with_a_default_is_optional(self):
        self.assertEqual(errors("query Q { viewer { supportsAgentSessions } }"), [])
        self.assertEqual(errors("query Q($b: Boolean) { viewer { supportsAgentSessions(forCurrentUser: $b) } }",
                                {"b": True}), [], "a nullable variable may fill it")
        self.assertIn("Q.viewer.supportsAgentSessions(forCurrentUser): null for Boolean!",
                      errors("query Q { viewer { supportsAgentSessions(forCurrentUser: null) } }"))
        through = "query Q($b: Boolean) { viewer { supportsAgentSessions(forCurrentUser: $b) } }"
        self.assertIn("Q.viewer.supportsAgentSessions(forCurrentUser): $b is null for Boolean!",
                      errors(through, {"b": None}))
        self.assertEqual(errors(through), [], "an omitted variable leaves the default")
        self.assertEqual(errors(through.replace("$b: Boolean", "$b: Boolean!"), {"b": None}),
                         ["$b: null for Boolean!"], "one message per null")
        self.assertIn("Q.viewer.supportsAgentSessions(forCurrentUser): $b is String, wants Boolean!",
                      errors(through.replace("$b: Boolean", "$b: String"), {"b": "x"}))

    def test_variables(self):
        self.assertIn("Q.issue(id): $id is not declared", errors("query Q { issue(id: $id) { id } }"))
        self.assertIn("$x is declared but unused", errors("query Q($x: String) { viewer { id } }"))
        self.assertIn("$y is passed but not declared", errors("query Q { viewer { id } }", {"y": 1}))
        self.assertIn("$id: null for String!", errors("query Q($id: String!) { issue(id: $id) { id } }"))

    def test_values(self):
        update = "mutation M($input: ProjectUpdateInput!) { projectUpdate(id: \"x\", input: $input) { success } }"
        self.assertIn("$input.teamIds: not a list for [String!]", errors(update, {"input": {"teamIds": "t"}}))
        relate = ("mutation M($input: IssueRelationCreateInput!) { issueRelationCreate(input: $input) "
                  "{ success } }")
        bad = {"issueId": "a", "relatedIssueId": "b", "type": "blocking"}
        self.assertIn("$input.type: 'blocking' is not a IssueRelationType", errors(relate, {"input": bad}))
        self.assertEqual(errors(relate, {"input": dict(bad, type="blocks")}), [])

    def test_a_truncated_query_is_a_syntax_error(self):
        with self.assertRaises(SyntaxError):
            graphql_lite.parse("query Q { viewer { id }")


class FragmentTest(unittest.TestCase):
    """Inline fragments on GitHub's unions and interfaces, which its schema
    subset keeps for this."""

    def errors(self, query, variables=None):
        return graphql_lite.validate(GITHUB, graphql_lite.parse(query), variables or {})

    OWNER = "query Q($login: String!) { repositoryOwner(login: $login) { %s } }"
    FIELD = ('query Q($o: String!, $r: String!, $n: Int!) { repository(owner: $o, name: $r) '
             '{ issue(number: $n) { projectItems(first: 1) { nodes '
             '{ fieldValueByName(name: "Status") { %s } } } } } }')
    REPO = {"o": "acme", "r": "app", "n": 1}

    def test_a_fragment_on_a_type_the_interface_may_be(self):
        self.assertEqual(self.errors(self.OWNER % "login ... on User { name }", {"login": "x"}), [])
        self.assertEqual(self.errors(self.FIELD % "... on ProjectV2ItemFieldSingleSelectValue "
                                     "{ name }", self.REPO), [])

    def test_a_fragment_on_a_type_outside_the_subset(self):
        self.assertEqual(self.errors(self.OWNER % "... on Nope { login }", {"login": "x"}),
                         ["Q.repositoryOwner(... on Nope): type Nope is not in the schema subset"])

    def test_a_fragment_that_can_never_match(self):
        self.assertEqual(self.errors(self.OWNER % "... on Milestone { title }", {"login": "x"}),
                         ["Q.repositoryOwner(... on Milestone): Milestone can never be a "
                          "RepositoryOwner"])

    def test_a_union_is_selected_through_a_fragment(self):
        self.assertEqual(self.errors(self.FIELD % "id", self.REPO),
                         ["Q.repository.issue.projectItems.nodes.fieldValueByName.id: "
                          "ProjectV2ItemFieldValue is a union; select through a fragment"])


class ExecuteTest(unittest.TestCase):
    def run_op(self, query, root, variables=None):
        return graphql_lite.execute(graphql_lite.parse(query), root, variables or {})

    def test_only_selected_fields_come_back(self):
        root = {"viewer": {"id": 1, "name": "x", "email": "private"}}
        self.assertEqual(self.run_op("query Q { viewer { id } }", root), {"viewer": {"id": 1}})

    def test_lists_and_arguments(self):
        seen = []
        root = {"teams": lambda args: seen.append(args) or {"nodes": [{"id": "a", "key": "A"}, {"id": "b", "key": "B"}]}}
        got = self.run_op("query Q($f: TeamFilter) { teams(filter: $f, first: 2) { nodes { key } } }", root,
                          {"f": {"key": {"eq": "A"}}})
        self.assertEqual(got, {"teams": {"nodes": [{"key": "A"}, {"key": "B"}]}})
        self.assertEqual(seen, [{"filter": {"key": {"eq": "A"}}, "first": 2}])

    def test_fragments_apply_by_typename(self):
        query = ("query Q($login: String!) { repositoryOwner(login: $login) "
                 "{ login ... on User { name } ... on Organization { description } } }")
        user = {"repositoryOwner": {"__typename": "User", "login": "ann", "name": "Ann",
                                    "description": "unused"}}
        self.assertEqual(self.run_op(query, user, {"login": "ann"}),
                         {"repositoryOwner": {"login": "ann", "name": "Ann"}})

    def test_a_fragment_on_an_interface_applies_through_the_schema(self):
        op = graphql_lite.parse("query Q($login: String!) { repositoryOwner(login: $login) "
                                "{ ... on RepositoryOwner { login } } }")
        root = {"repositoryOwner": {"__typename": "User", "login": "ann"}}
        self.assertEqual(graphql_lite.execute(op, root, {"login": "ann"}, GITHUB),
                         {"repositoryOwner": {"login": "ann"}})
        self.assertEqual(graphql_lite.execute(op, root, {"login": "ann"}),
                         {"repositoryOwner": {}}, "without a schema, no interface is known")


class FakeTest(unittest.TestCase):
    def test_an_unmodelled_comparator_fails_loudly(self):
        fake = FakeLinear()
        for view, condition in (({"title": "abc"}, {"title": {"eq": "abc", "neq": "zz"}}),
                                ({"title": "abc"}, {"title": {"eq": "nope", "neq": "zz"}}),
                                ({"title": None}, {"title": {"neq": "x"}}),
                                ({"project": None}, {"project": {"name": {"startsWith": "x"}}})):
            with self.assertRaises(AssertionError, msg=condition):
                fake.matches(view, condition)


if __name__ == "__main__":
    unittest.main()
