import unittest

import check

SPEC = {
    "run": {"max_files_changed": 3, "allowed_paths": ["jobs/"], "forbidden_paths": [".github/"]},
    "checks": {
        "diff_must_contain": [{"name": "sendmail", "pattern": "sendMail", "files": "jobs/"}],
        "diff_must_not_contain": [{"name": "no-teams", "pattern": r"(?i)(?<![a-z])teams(?![a-z])", "blocker": True}],
    },
}
DIFF = """diff --git a/jobs/pool.py b/jobs/pool.py
--- a/jobs/pool.py
+++ b/jobs/pool.py
@@ -1 +1,2 @@
-old sendMail
+new line
diff --git a/docs/specs/x.md b/docs/specs/x.md
--- /dev/null
+++ b/docs/specs/x.md
@@ -0,0 +1 @@
+No Teams channel.
"""


class EvalCheck(unittest.TestCase):
    def rows(self, added, changed=("jobs/pool.py",), final=False):
        return {n: s for s, _, n, _ in check.evaluate(SPEC, list(changed), added, final, run_cmds=False)}

    def test_added_lines_only(self):
        self.assertEqual(check.added_lines(DIFF), {"jobs/pool.py": ["new line"], "docs/specs/x.md": ["No Teams channel."]})

    def test_docs_excluded_from_default_scope_and_pending_until_final(self):
        rows = self.rows(check.added_lines(DIFF))
        self.assertEqual(rows["no-teams"], "PASS")
        self.assertEqual(rows["sendmail"], "PENDING")
        self.assertEqual(self.rows(check.added_lines(DIFF), final=True)["sendmail"], "FAIL")

    def test_blocker_in_code_fails(self):
        rows = check.evaluate(SPEC, ["jobs/a.py"], {"jobs/a.py": ["post_to_teams()"]}, False, run_cmds=False)
        _, failed = check.report("x", SPEC, rows)
        self.assertTrue(failed)

    def test_forbidden_path_and_case_selection(self):
        self.assertEqual(self.rows({}, changed=[".github/x.yml"])["forbidden-paths"], "FAIL")
        self.assertEqual(check.select_case(None, "Refs #1\n\nEval-Case: budget-warning-per-pool\n"),
                         "budget-warning-per-pool")
        self.assertIsNone(check.select_case(None, "no marker"))


if __name__ == "__main__":
    unittest.main()
