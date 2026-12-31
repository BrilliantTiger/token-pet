"""TOK-185 — the local CI report check (ci/check_local_report.py) and ci/local_ci.

The order of work is: run ci/local_ci on your own machine, commit the report it writes
(ci/local-reports/<branch>.md), open the pull request; the workflow's first job, local-report, then
checks that report against the pull request's head commit.

A check that cannot fail is not a check. The script's own self-test builds temporary repositories
with planted reports — missing, made before the code changed (fingerprint differs), recording a
failure, a required step skipped or absent, wrong or missing header — and requires each to be
refused and the good ones accepted. It also runs ci/local_ci for real in a temporary repository:
a passing run whose committed report the check accepts, a failing run whose report records the
failure without leaking a path, and a refusal to run on uncommitted changes.

The second test holds this repository's own list (ci/local_ci_steps.json) against its workflows: a
run step added to a pull-request workflow without a line in the list fails here, before it can go
unchecked locally.
"""
import contextlib
import io
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "ci"))
import check_local_report  # noqa: E402


class LocalReportCheck(unittest.TestCase):
    def test_planted_reports_are_refused_and_good_ones_pass(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = check_local_report.self_test()
        self.assertEqual(code, 0, out.getvalue())
        self.assertNotIn("MISS", out.getvalue())
        self.assertGreaterEqual(out.getvalue().count("\nok  "), 19, out.getvalue())

    def test_the_step_list_matches_the_workflows(self):
        listing = check_local_report.load_steps(ROOT)
        self.assertEqual(check_local_report.coverage_problems(ROOT, listing), [])

    def test_every_listed_job_names_a_pull_request_workflow(self):
        flows = check_local_report.read_workflows(ROOT)
        for job in check_local_report.load_steps(ROOT)["jobs"]:
            self.assertIn(job["workflow"], flows, job)
            self.assertIn(job["job"], flows[job["workflow"]]["jobs"], job)


if __name__ == "__main__":
    unittest.main()
