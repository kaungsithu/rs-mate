"""Test doubles for RSMate.

FakeRedshift stands in for redshift.database.Redshift: it records every
statement the model layer generates and returns canned rows, so unit tests
can assert the exact DDL/DCL that would run against a real cluster --
without needing one.
"""


class FakeRedshift:
    """Recording fake with the same interface the models use.

    responses: mapping of query substring -> rows (list of tuples) or a
    callable(query, args) -> rows. First matching substring wins.
    cmd_result: what execute_cmd returns (bool), or mapping substring->bool.
    """

    def __init__(self, responses=None, cmd_result=True):
        self.host = "fake-cluster"
        self.port = 5439
        self.name = "dev"
        self.user = "admin"
        self.pwd = "fake-password"
        self.responses = responses or {}
        self.cmd_result = cmd_result
        self.last_error = None
        self.queries = []   # (query, args) passed to execute_query
        self.commands = []  # SQL strings passed to execute_cmd

    def execute_query(self, query, args=None):
        self.queries.append((query, args))
        for needle, rows in self.responses.items():
            if needle in query:
                return rows(query, args) if callable(rows) else rows
        return []

    def execute_cmd(self, query, args=None):
        self.commands.append(query)
        self.last_error = None
        if isinstance(self.cmd_result, dict):
            result = True
            for needle, r in self.cmd_result.items():
                if needle in query:
                    result = r
                    break
        else:
            result = self.cmd_result
        if not result:
            self.last_error = 'Database error: fake command failure'
        return result

    def test_conn(self):
        return True
