"""TOK-185 — the Verifier's gating tests for the local CI report (ci/local_ci, ci/check_local_report.py)
and for how the workflows use it.

Written by the Verifier, not the Developer (AGENTS.md §2). Nothing here reuses the checker's own
self-test or its fixture helpers: every report is produced by running the real ci/local_ci in a
throwaway repository, every verdict comes from the real command the local-report job runs
(python3 ci/check_local_report.py with the LOCAL_REPORT_* variables), and bad reports are made by
editing that output by hand, the way a person would.

What is held:
1. local-report refuses: no report, a report made before the code changed (fingerprint), a recorded
   failure, a required step skipped or missing.
2. Two branches cut from the same base, each with its own report, merge one after the other without
   a conflict, and the second one's head commit passes untouched. A branch adds or rewrites its own
   report file and touches no other: reports are nearly the same text, so deleting someone else's
   and adding one's own reads to git as a rename, and two such branches collide (rename/rename) -
   that is what the first round of these tests caught. The same holds for a second pull request
   from a branch that already merged once. The check has to run on the pull request's head commit:
   on the merged tree the same report is refused, so the workflows must check out the head commit.
3. Someone else's report (copied, renamed, relabelled) and a failing report whose verdict line was
   edited to say it passed are refused.
5. continue-on-error sits only on upload-artifact steps (plus steps named in KNOWN_QUIET_STEPS),
   never on a step that runs a check, never on a job.

Not held, because the check cannot hold it: a report in which every line was rewritten by hand to
say "passed", with the right fingerprint and branch, is accepted. The report is self-declared; the
jobs after local-report are what judge the code.

The file is the same in every repository that has ci/check_local_report.py; it finds the
repository root by walking up from where it lives.

    python3 -m unittest discover -s tests -v -p "test_local_ci_report_verifier.py"
"""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


def _root():
    for parent in Path(__file__).resolve().parents:
        if (parent / "ci" / "check_local_report.py").is_file() and (parent / ".github" / "workflows").is_dir():
            return parent
    raise RuntimeError("no repository with ci/check_local_report.py above " + __file__)


ROOT = _root()
CHECK = ROOT / "ci" / "check_local_report.py"
LOCAL_CI = ROOT / "ci" / "local_ci"
WORKFLOWS = ROOT / ".github" / "workflows"
REPORTS = "ci/local-reports"
REPO = "example/verifier"

# Steps that carried continue-on-error before TOK-185 and are not upload steps. A new name here is a
# decision to let a check fail quietly - it needs its own review.
KNOWN_QUIET_STEPS = {"Run the port's own suite (known-failing on real Windows)"}
# Jobs that do not wait for local-report: they judge the pull request itself, not its code.
KNOWN_UNGATED_JOBS = {"branch-flow"}

FLOW = """name: tests
on:
  pull_request:
jobs:
  local-report:
    runs-on: ubuntu-latest
    steps:
      - name: local CI report
        run: python3 ci/check_local_report.py
  unit:
    needs: local-report
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: gate
        run: sh gate.sh
      - name: extra
        run: sh extra.sh
"""


def _listing(gate=None):
    gate_step = {"step": "gate", "required": True}
    gate_step.update(gate or {})
    return {"format": 1, "repo": REPO, "base": "base", "exempt_heads": ["dev", "qa"],
            "jobs": [{"workflow": "tests.yml", "job": "unit", "steps": [gate_step, {"step": "extra", "required": False}]}],
            "not_checks": []}


@unittest.skipIf(sys.platform == "win32" or not shutil.which("bash") or not shutil.which("git"), "needs git and bash")
class _Repo(unittest.TestCase):
    """A throwaway repository on branch "base" with one required step (gate) and one optional step (extra)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="tok185-verifier-")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
                        GIT_AUTHOR_NAME="planted", GIT_AUTHOR_EMAIL="planted@example.invalid",
                        GIT_COMMITTER_NAME="planted", GIT_COMMITTER_EMAIL="planted@example.invalid",
                        PYTHONDONTWRITEBYTECODE="1", LOCAL_CI_CACHE=str(self.tmp / "cache"))
        for name in list(self.env):
            if name.startswith("LOCAL_REPORT_") or name.startswith("GITHUB_"):
                del self.env[name]
        self.git("init", "-q", "-b", "base")
        self.write(".github/workflows/tests.yml", FLOW)
        self.write("ci/local_ci_steps.json", json.dumps(_listing(), indent=2) + "\n")
        self.write("gate.sh", "exit 0\n")
        self.write("extra.sh", "exit 0\n")
        self.write("app.txt", "one\n")
        self.commit("base")

    # -- tools ------------------------------------------------------------------------------------
    def git(self, *args, ok=True):
        done = subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True, env=self.env)
        if ok and done.returncode != 0:
            self.fail("git %s: %s%s" % (" ".join(args), done.stdout, done.stderr))
        return done

    def write(self, rel, text):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD").stdout.strip()

    def local_ci(self):
        done = subprocess.run([sys.executable, str(LOCAL_CI), "--root", str(self.repo)], capture_output=True, text=True, env=self.env)
        return done.returncode, done.stdout + done.stderr

    def commit_reports(self, message="local CI report"):
        """What the docs tell a developer to do after ci/local_ci: git add -A ci/local-reports, commit."""
        self.git("add", "-A", REPORTS)
        self.git("commit", "-q", "-m", message)
        self.assertEqual(self.git("status", "--porcelain").stdout, "")
        return self.git("rev-parse", "HEAD").stdout.strip()

    def check(self, branch, head_repo=REPO):
        """The local-report job's command, with the variables the workflow gives it. (exit code, error lines)"""
        env = dict(self.env, LOCAL_REPORT_HEAD_REF=branch, LOCAL_REPORT_HEAD_REPO=head_repo, LOCAL_REPORT_REPO=REPO)
        done = subprocess.run([sys.executable, str(CHECK)], cwd=str(self.repo), capture_output=True, text=True, env=env)
        errors = [line for line in done.stdout.splitlines() if line.startswith("::error::")]
        self.assertEqual(done.returncode != 0, bool(errors), done.stdout + done.stderr)
        self.assertIn(done.returncode, (0, 1), done.stdout + done.stderr)
        return done.returncode, errors

    def branch_with_report(self, branch, change=None, start="base"):
        """Cut a branch, optionally change one file, run ci/local_ci, commit the report. Returns the head commit."""
        self.git("checkout", "-q", "-b", branch, start)
        if change:
            self.write(change, branch + "\n")
            self.commit("work on " + branch)
        code, out = self.local_ci()
        self.assertEqual(code, 0, out)
        return self.commit_reports()

    def reports(self, rev=None):
        if rev is None:
            folder = self.repo / REPORTS
            return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []
        out = self.git("ls-tree", "-r", "--name-only", rev, "--", REPORTS).stdout.split()
        return sorted(name[len(REPORTS) + 1:] for name in out)

    def report_file(self, branch):
        return self.repo / REPORTS / (branch + ".md")

    def edit_report(self, branch, old, new, count=1):
        path = self.report_file(branch)
        text = path.read_text(encoding="utf-8")
        self.assertEqual(text.count(old), count, "the report does not have %r %d time(s):\n%s" % (old, count, text))
        path.write_text(text.replace(old, new), encoding="utf-8")

    def assert_refused(self, branch, *words):
        """Refused, and for the stated reason: every error line holds one of the words, and every word appears."""
        code, errors = self.check(branch)
        self.assertEqual(code, 1, "the check passed a report it must refuse")
        for word in words:
            self.assertTrue(any(word in line for line in errors), "no error mentions %r: %r" % (word, errors))
        for line in errors:
            self.assertTrue(any(word in line for word in words), "an error for another reason: %r" % line)
        return errors

    def assert_passes(self, branch):
        code, errors = self.check(branch)
        self.assertEqual((code, errors), (0, []))


class LocalReportRefuses(_Repo):
    """Brief item 1. Each case starts from a report the real ci/local_ci wrote."""

    def test_a_real_passing_report_is_accepted_and_committing_it_changes_nothing(self):
        self.git("checkout", "-q", "-b", "tok-1-a")
        self.write("app.txt", "two\n")
        self.commit("work")
        code, out = self.local_ci()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.reports(), ["tok-1-a.md"])
        self.assert_passes("tok-1-a")          # written, not yet committed
        self.commit_reports()
        self.assert_passes("tok-1-a")          # committed: the fingerprint must not move
        text = self.report_file("tok-1-a").read_text(encoding="utf-8")
        self.assertIn("result: 통과", text)
        self.assertNotIn(str(self.tmp), text, "the report leaks a path of this machine")

    def test_no_report(self):
        self.git("checkout", "-q", "-b", "tok-1-a")
        self.write("app.txt", "two\n")
        self.commit("work, no local CI run")
        self.assert_refused("tok-1-a", "결과서(ci/local-reports/tok-1-a.md)가 없어요")

    def test_any_change_after_the_report_moves_the_fingerprint(self):
        """One fixture per kind of change. A fingerprint that hashed only file contents would miss the mode and the
        rename; one that skipped by a loose prefix or suffix would miss the three look-alike paths."""
        def content():
            self.write("app.txt", "changed\n")

        def added():
            self.write("new.txt", "new\n")

        def deleted():
            (self.repo / "app.txt").unlink()

        def mode():
            os.chmod(self.repo / "app.txt", os.stat(self.repo / "app.txt").st_mode | stat.S_IXUSR)

        def renamed():
            self.git("mv", "app.txt", "app2.txt")

        def sibling_file():
            self.write("ci/local-reports.md", "x\n")

        def sibling_folder():
            self.write("ci/local-reports-old/tok-1-a.md", "x\n")

        def nested_elsewhere():
            self.write("vendor/ci/local-reports/tok-1-a.md", "x\n")

        def step_list():
            self.write("ci/local_ci_steps.json", json.dumps(_listing(), indent=1) + "\n")

        kinds = [content, added, deleted, mode, renamed, sibling_file, sibling_folder, nested_elsewhere, step_list]
        for number, change in enumerate(kinds):
            with self.subTest(change=change.__name__):
                branch = "tok-2-%d" % number
                self.git("checkout", "-q", "base")
                self.branch_with_report(branch, "work.txt")
                self.assert_passes(branch)
                change()
                self.commit("a change after the report: " + change.__name__)
                self.assert_refused(branch, "지문")

    def test_another_branchs_report_in_the_folder_does_not_move_the_fingerprint(self):
        self.branch_with_report("tok-1-a", "work.txt")
        self.write(REPORTS + "/tok-9-other.md", "someone else's report, merged into base meanwhile\n")
        self.commit("another report arrives")
        self.assert_passes("tok-1-a")

    def test_a_failing_required_step_is_recorded_and_refused(self):
        self.git("checkout", "-q", "-b", "tok-1-a")
        self.write("gate.sh", "echo boom; exit 7\n")
        self.commit("the gate fails")
        code, out = self.local_ci()
        self.assertEqual(code, 1, out)
        self.commit_reports()
        self.assertIn("result: 실패", self.report_file("tok-1-a").read_text(encoding="utf-8"))
        self.assert_refused("tok-1-a", "전체 결과가 '실패'", "필수 단계 tests.yml › unit › gate 의 결과가 '실패'")

    def test_a_failing_optional_step_is_recorded_and_refused(self):
        self.git("checkout", "-q", "-b", "tok-1-a")
        self.write("extra.sh", "exit 3\n")
        self.commit("the optional step fails")
        code, out = self.local_ci()
        self.assertEqual(code, 1, out)
        self.commit_reports()
        self.assert_refused("tok-1-a", "전체 결과가 '실패'")

    def test_a_required_step_this_machine_skips_is_refused(self):
        self.git("checkout", "-q", "-b", "tok-1-a")
        self.write("ci/local_ci_steps.json", json.dumps(_listing({"local": False, "reason": "cannot run here"}), indent=2) + "\n")
        self.commit("the gate cannot run on this machine")
        code, out = self.local_ci()
        self.assertEqual(code, 1, out)
        self.commit_reports()
        self.assert_refused("tok-1-a", "전체 결과가 '실패'", "필수 단계 tests.yml › unit › gate 의 결과가 '건너뜀'")

    def test_a_passing_report_with_the_required_row_edited_to_skipped_or_removed(self):
        row = "| tests.yml | unit | gate | 필수 | 통과 |"
        edits = (("skipped", lambda b: self.edit_report(b, row, "| tests.yml | unit | gate | 필수 | 건너뜀 |")),
                 ("relabelled optional", lambda b: self.edit_report(b, row, "| tests.yml | unit | gate | - | 건너뜀 |")),
                 ("removed", lambda b: self.remove_row(b, "| tests.yml | unit | gate |")))
        for number, (label, edit) in enumerate(edits):
            with self.subTest(edit=label):
                branch = "tok-3-%d" % number
                self.git("checkout", "-q", "base")
                self.branch_with_report(branch, "work.txt")
                edit(branch)
                self.commit_reports("an edited report")
                self.assert_refused(branch, "필수 단계 tests.yml › unit › gate")

    def remove_row(self, branch, start):
        path = self.report_file(branch)
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        kept = [line for line in lines if not line.startswith(start)]
        self.assertEqual(len(lines) - len(kept), 1)
        path.write_text("".join(kept), encoding="utf-8")


class SomeoneElsesReportOrAnEditedVerdict(_Repo):
    """Brief item 3."""

    def two(self):
        self.branch_with_report("tok-1-theirs", "theirs.txt")
        self.git("checkout", "-q", "-b", "tok-2-mine", "base")
        self.write("mine.txt", "mine\n")
        self.commit("my work, no local CI run")
        theirs = self.git("show", "tok-1-theirs:%s/tok-1-theirs.md" % REPORTS).stdout
        self.assertIn("result: 통과", theirs)
        return theirs

    def test_their_report_copied_as_it_is(self):
        theirs = self.two()
        self.write(REPORTS + "/tok-1-theirs.md", theirs)
        self.commit("copied")
        self.assert_refused("tok-2-mine", "결과서(ci/local-reports/tok-2-mine.md)가 없어요")

    def test_their_report_under_my_file_name(self):
        theirs = self.two()
        self.write(REPORTS + "/tok-2-mine.md", theirs)
        self.commit("copied and renamed")
        self.assert_refused("tok-2-mine", "브랜치가 'tok-1-theirs'", "지문")

    def test_their_report_under_my_name_with_the_branch_line_edited(self):
        theirs = self.two()
        self.assertEqual(theirs.count("branch: tok-1-theirs"), 1)
        self.write(REPORTS + "/tok-2-mine.md", theirs.replace("branch: tok-1-theirs", "branch: tok-2-mine"))
        self.commit("copied, renamed, relabelled")
        self.assert_refused("tok-2-mine", "지문")

    def test_my_own_report_from_before_i_changed_the_code(self):
        self.branch_with_report("tok-2-mine", "mine.txt")
        self.write("mine.txt", "changed after the report\n")
        self.commit("more work")
        self.assert_refused("tok-2-mine", "지문")

    def test_a_failing_report_with_only_the_verdict_line_edited(self):
        cases = (("gate.sh", ("실패한 단계가 적혀 있어요", "필수 단계 tests.yml › unit › gate 의 결과가 '실패'")),
                 ("extra.sh", ("실패한 단계가 적혀 있어요",)))
        for number, (script, words) in enumerate(cases):
            with self.subTest(failing=script):
                branch = "tok-4-%d" % number
                self.git("checkout", "-q", "-b", branch, "base")
                self.write(script, "exit 5\n")
                self.commit("a step fails")
                code, out = self.local_ci()
                self.assertEqual(code, 1, out)
                self.edit_report(branch, "result: 실패", "result: 통과")
                self.commit_reports("verdict edited by hand")
                self.assert_refused(branch, *words)

    def test_a_fork_cannot_use_the_promotion_exemption(self):
        """dev and qa are exempt only when the pull request comes from this repository."""
        self.git("checkout", "-q", "-b", "dev")
        self.assertEqual(self.check("dev"), (0, []))
        code, errors = self.check("dev", head_repo="someone/verifier")
        self.assertEqual(code, 1)
        self.assertTrue(any("결과서(ci/local-reports/dev.md)가 없어요" in line for line in errors), errors)


class TwoBranchesFromOneBase(_Repo):
    """Brief item 2."""

    def setUp(self):
        super().setUp()
        # The base already holds the report of a pull request merged earlier.
        self.branch_with_report("tok-0-earlier", "earlier.txt")
        self.git("checkout", "-q", "base")
        self.git("merge", "-q", "--no-ff", "-m", "merge tok-0-earlier", "tok-0-earlier")
        self.assertEqual(self.reports("base"), ["tok-0-earlier.md"])

    def merge(self, branch, style):
        self.git("checkout", "-q", "base")
        if style == "merge":
            done = self.git("merge", "-q", "--no-ff", "-m", "merge " + branch, branch, ok=False)
        else:
            done = self.git("merge", "-q", "--squash", branch, ok=False)
            if done.returncode == 0:
                done = self.git("commit", "-q", "-m", "squash " + branch, ok=False)
        unmerged = self.git("diff", "--name-only", "--diff-filter=U").stdout.split()
        self.assertEqual((done.returncode, unmerged), (0, []), "merging %s (%s): %s%s" % (branch, style, done.stdout, done.stderr))

    def only_its_own_report(self, branch, start="base"):
        """Between where the branch was cut and its head, the report folder gained or changed this branch's file and
        nothing else - no other report deleted, renamed or rewritten."""
        changed = self.git("diff", "--no-renames", "--name-status", start + "..." + branch, "--", REPORTS).stdout.split("\n")
        changed = [line.split("\t") for line in changed if line]
        self.assertEqual([line[1] for line in changed], ["%s/%s.md" % (REPORTS, branch)], changed)
        self.assertIn(changed[0][0], ("A", "M"))

    def run_style(self, style):
        first = self.branch_with_report("tok-1-first", "one.txt")
        self.assertEqual(self.reports(), ["tok-0-earlier.md", "tok-1-first.md"])
        self.only_its_own_report("tok-1-first")
        second = self.branch_with_report("tok-2-second", "two.txt")
        self.assertEqual(self.reports(), ["tok-0-earlier.md", "tok-2-second.md"])
        self.only_its_own_report("tok-2-second")
        self.merge("tok-1-first", style)
        self.merge("tok-2-second", style)
        self.assertEqual(self.reports("base"), ["tok-0-earlier.md", "tok-1-first.md", "tok-2-second.md"])
        self.assertEqual(self.git("rev-parse", "tok-2-second").stdout.strip(), second, "the second branch was touched")
        # The second pull request, after the first one merged: its head commit is what it was.
        self.git("checkout", "-q", "--detach", second)
        self.assert_passes("tok-2-second")
        self.git("checkout", "-q", "--detach", first)
        self.assert_passes("tok-1-first")
        # The next branch off the new base merges cleanly too.
        self.branch_with_report("tok-3-third", "three.txt")
        self.only_its_own_report("tok-3-third")
        self.assert_passes("tok-3-third")
        self.merge("tok-3-third", style)
        self.assertEqual(self.reports("base"), ["tok-0-earlier.md", "tok-1-first.md", "tok-2-second.md", "tok-3-third.md"])

    def test_merge_commits(self):
        self.run_style("merge")

    def test_squash_merges(self):
        self.run_style("squash")

    def test_a_branch_cut_before_and_one_cut_after_the_first_merge(self):
        self.branch_with_report("tok-1-first", "one.txt")
        before = self.branch_with_report("tok-2-before", "two.txt")
        self.merge("tok-1-first", "merge")
        after = self.branch_with_report("tok-3-after", "three.txt")
        self.merge("tok-3-after", "merge")
        self.merge("tok-2-before", "merge")
        self.git("checkout", "-q", "--detach", before)
        self.assert_passes("tok-2-before")
        self.git("checkout", "-q", "--detach", after)
        self.assert_passes("tok-3-after")

    def test_a_second_pull_request_from_a_branch_that_already_merged(self):
        """The branch name is used again: its report file is already in the base and gets rewritten, while another
        pull request is open. Neither order of merging may conflict."""
        for number, order in enumerate((("tok-1-again", "tok-2-other"), ("tok-2-other", "tok-1-again"))):
            with self.subTest(order=order):
                again, other, base = "tok-%d-again" % number, "tok-%d-other" % number, "base-%d" % number
                self.git("checkout", "-q", "-b", base, "base")
                self.branch_with_report(again, "again-%d.txt" % number, start=base)
                self.git("checkout", "-q", base)
                self.git("merge", "-q", "--no-ff", "-m", "first pull request of " + again, again)
                other_head = self.branch_with_report(other, "other-%d.txt" % number, start=base)
                self.git("checkout", "-q", again)
                self.git("merge", "-q", base)
                self.write("again-%d.txt" % number, "second round\n")
                self.commit("second round on " + again)
                code, out = self.local_ci()
                self.assertEqual(code, 0, out)
                again_head = self.commit_reports()
                self.only_its_own_report(again, start=base)
                names = {"tok-1-again": again, "tok-2-other": other}
                for branch in (names[order[0]], names[order[1]]):
                    self.git("checkout", "-q", base)
                    done = self.git("merge", "-q", "--no-ff", "-m", "merge " + branch, branch, ok=False)
                    self.assertEqual(done.returncode, 0, "merging %s: %s%s" % (branch, done.stdout, done.stderr))
                self.git("checkout", "-q", "--detach", other_head)
                self.assert_passes(other)
                self.git("checkout", "-q", "--detach", again_head)
                self.assert_passes(again)

    def test_a_branch_name_that_is_not_ascii(self):
        self.git("checkout", "-q", "-b", "기능/로그인", "base")
        self.write("login.txt", "x\n")
        self.commit("work")
        code, out = self.local_ci()
        self.assertEqual(code, 0, out)
        self.commit_reports()
        self.assertEqual(self.reports(), ["tok-0-earlier.md", "기능_로그인.md"])
        self.assert_passes("기능/로그인")
        self.git("checkout", "-q", "-b", "기능/다른것", "base")
        self.assert_refused("기능/다른것", "결과서(ci/local-reports/기능_다른것.md)가 없어요")

    def test_the_same_report_is_refused_on_the_merged_tree(self):
        """Why local-report checks out the pull request's head commit: GitHub's default for a pull request is the
        merge with the base, and there the fingerprint is another one as soon as the base has moved."""
        self.branch_with_report("tok-1-first", "one.txt")
        second = self.branch_with_report("tok-2-second", "two.txt")
        self.merge("tok-1-first", "merge")
        self.git("checkout", "-q", "--detach", "base")
        self.git("merge", "-q", "--no-ff", "-m", "what refs/pull/N/merge would be", second)
        self.assert_refused("tok-2-second", "지문")
        self.git("checkout", "-q", "--detach", second)
        self.assert_passes("tok-2-second")


# -- the workflows of this repository ----------------------------------------------------------------
def _code_lines(text):
    return [line for line in text.splitlines() if not line.lstrip().startswith("#")]


def _indent(line):
    return len(line) - len(line.lstrip(" "))


def _jobs(text):
    """{job: its lines} from the jobs: block, comment lines dropped."""
    lines = _code_lines(text)
    try:
        start = lines.index("jobs:") + 1
    except ValueError:
        return {}
    jobs, name = {}, None
    for line in lines[start:]:
        if line.strip() and _indent(line) == 0:
            break
        found = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
        if found:
            name = found.group(1)
            jobs[name] = []
        elif name:
            jobs[name].append(line)
    return jobs


def _job_key(lines, key):
    """The value of a job-level key (4 spaces in), with its continuation lines, joined by spaces. None if absent."""
    for at, line in enumerate(lines):
        found = re.match(r"^    %s:(.*)$" % re.escape(key), line)
        if found:
            rest = [found.group(1).strip()]
            for more in lines[at + 1:]:
                if more.strip() and _indent(more) <= 4:
                    break
                rest.append(more.strip())
            return " ".join(part for part in rest if part)
    return None


GATED_IF = "!cancelled() && (needs.local-report.result == 'success' || needs.local-report.result == 'skipped')"


def local_report_problems(text):
    """What is wrong with how a workflow that has a local-report job uses it. [] when nothing is."""
    jobs = _jobs(text)
    if "local-report" not in jobs:
        return ["no local-report job"]
    problems = []
    body = "\n".join(jobs["local-report"])
    for needed in ("ref: ${{ github.event.pull_request.head.sha }}",
                   "LOCAL_REPORT_HEAD_REF: ${{ github.head_ref }}",
                   "LOCAL_REPORT_HEAD_REPO: ${{ github.event.pull_request.head.repo.full_name }}",
                   "LOCAL_REPORT_REPO: ${{ github.repository }}",
                   "run: python3 ci/check_local_report.py"):
        if len(re.findall(r"(?m)^\s*%s\s*$" % re.escape(needed), body)) != 1:
            problems.append("local-report: expected exactly one line %r" % needed)
    if "continue-on-error" in body or re.search(r"\|\|\s*true\b", body):
        problems.append("local-report may fail quietly")
    if _job_key(jobs["local-report"], "needs") is not None:
        problems.append("local-report waits for another job")
    needs = {}
    for job, lines in jobs.items():
        value = _job_key(lines, "needs")
        needs[job] = set(re.findall(r"[A-Za-z0-9_-]+", value)) if value else set()

    def reaches(job, seen=()):
        return "local-report" in needs[job] or any(reaches(n, seen + (job,)) for n in needs[job] if n in needs and n not in seen)

    for job, lines in jobs.items():
        if job == "local-report":
            continue
        if not reaches(job):
            if job not in KNOWN_UNGATED_JOBS:
                problems.append("%s does not wait for local-report" % job)
            continue
        condition = (_job_key(lines, "if") or "").strip()
        condition = re.sub(r"^>-?\s*", "", condition)
        condition = re.sub(r"^\$\{\{\s*(.*?)\s*\}\}$", r"\1", condition)
        if re.search(r"\b(always|failure)\(\)", condition):
            problems.append("%s runs even when local-report failed (always()/failure())" % job)
        elif "cancelled()" in condition and not (
                "local-report" in needs[job] and (condition == GATED_IF or condition.startswith(GATED_IF + " && ("))):
            problems.append("%s overrides the default success() without requiring local-report's result" % job)
        elif "needs.local-report.result" in condition and "cancelled()" not in condition:
            problems.append("%s reads local-report's result in an unexpected way" % job)
    return problems


def _step_block(lines, at):
    """The lines of the step that owns line number at, or None when that line is not inside a step."""
    key = re.match(r"^(\s*)(- )?", lines[at])
    column = len(key.group(1)) + (2 if key.group(2) else 0)
    start = None
    for back in range(at, -1, -1):
        dash = re.match(r"^(\s*)- ", lines[back])
        if dash and len(dash.group(1)) == column - 2:
            start = back
            break
        if lines[back].strip() and _indent(lines[back]) < column - 2:
            break
    if start is None:
        return None
    end = start + 1
    while end < len(lines) and (not lines[end].strip() or _indent(lines[end]) > column - 2):
        end += 1
    return lines[start:end]


def _is_upload(block):
    text = "\n".join(block)
    return bool(re.search(r"(?m)^\s*(?:- )?uses:\s*actions/upload-artifact@", text)) and not re.search(r"(?m)^\s*(?:- )?run:", text)


def quiet_failure_problems(text, uploads_must_be_quiet=False):
    """Places where a failure would not turn the job red, other than the allowed ones. [] when there are none."""
    lines = _code_lines(text)
    problems = []
    for at, line in enumerate(lines):
        found = re.match(r"^\s*(?:- )?continue-on-error:\s*(.*)$", line)
        if not found:
            continue
        block = _step_block(lines, at)
        if block is None:
            problems.append("continue-on-error outside a step (a job or the workflow): %s" % line.strip())
            continue
        joined = "\n".join(block)
        name = re.search(r"(?m)^\s*(?:- )?name:\s*(.+?)\s*$", joined)
        value = found.group(1).split("#")[0].strip()
        if _is_upload(block) and value == "true":
            continue
        if name and name.group(1) in KNOWN_QUIET_STEPS and re.search(r"(?m)^\s*(?:- )?run:", joined):
            continue
        problems.append("continue-on-error on a step that is not an upload: %s" % (name.group(1) if name else block[0].strip()))
    if uploads_must_be_quiet:
        for at, line in enumerate(lines):
            if re.match(r"^\s*(?:- )?uses:\s*actions/upload-artifact@", line):
                block = _step_block(lines, at)
                if block is None or not re.search(r"(?m)^\s*continue-on-error:\s*true\s*(#.*)?$", "\n".join(block)):
                    problems.append("an upload step can still turn the job red: line %d" % (at + 1))
    return problems


GOOD_FLOW = """name: tests
on:
  pull_request:
jobs:
  local-report:
    if: github.event_name == 'pull_request'
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@0000000000000000000000000000000000000000
        with:
          ref: ${{ github.event.pull_request.head.sha }}
      - name: local CI report
        env:
          LOCAL_REPORT_HEAD_REF: ${{ github.head_ref }}
          LOCAL_REPORT_HEAD_REPO: ${{ github.event.pull_request.head.repo.full_name }}
          LOCAL_REPORT_REPO: ${{ github.repository }}
        run: python3 ci/check_local_report.py
  judge:
    needs: local-report
    if: ${{ !cancelled() && (needs.local-report.result == 'success' || needs.local-report.result == 'skipped') }}
    runs-on: ubuntu-latest
    steps:
      - name: scan
        run: scanner --exit-code 1 .
      - name: upload the scan result
        if: always()
        uses: actions/upload-artifact@0000000000000000000000000000000000000000
        continue-on-error: true # the upload alone may fail
        with:
          name: scan
          path: scan.json
  later:
    needs: judge
    runs-on: ubuntu-latest
    steps:
      - name: use it
        run: echo ok
"""


class PlantedWorkflows(unittest.TestCase):
    """The two readers above must object to each planted fault and accept the good workflow - otherwise the
    tests of the real workflows below prove nothing."""

    def change(self, old, new):
        self.assertEqual(GOOD_FLOW.count(old), 1, old)
        return GOOD_FLOW.replace(old, new)

    def test_the_good_workflow_is_accepted(self):
        self.assertEqual(local_report_problems(GOOD_FLOW), [])
        self.assertEqual(quiet_failure_problems(GOOD_FLOW, uploads_must_be_quiet=True), [])

    def test_local_report_faults(self):
        gated = "    if: ${{ !cancelled() && (needs.local-report.result == 'success' || needs.local-report.result == 'skipped') }}\n"
        faults = {
            "merged tree instead of the head commit": self.change("          ref: ${{ github.event.pull_request.head.sha }}\n", ""),
            "the head branch is not passed": self.change("          LOCAL_REPORT_HEAD_REF: ${{ github.head_ref }}\n", ""),
            "the base branch passed as the head": self.change("${{ github.head_ref }}", "${{ github.base_ref }}"),
            "the check is not run": self.change("        run: python3 ci/check_local_report.py\n", "        run: echo skipped\n"),
            "the check may fail quietly": self.change("        run: python3 ci/check_local_report.py\n",
                                                       "        run: python3 ci/check_local_report.py || true\n"),
            "the check step continues on error": self.change("      - name: local CI report\n",
                                                              "      - name: local CI report\n        continue-on-error: true\n"),
            "a job does not wait": self.change("    needs: local-report\n" + gated, ""),
            "a job runs whatever happened": self.change(gated, "    if: always()\n"),
            "a job runs unless cancelled": self.change(gated, "    if: ${{ !cancelled() }}\n"),
            "a job also runs after a failure": self.change(
                gated, "    if: ${{ !cancelled() && (needs.local-report.result == 'success' || needs.local-report.result == 'skipped'"
                       " || needs.local-report.result == 'failure') }}\n"),
            "no local-report job": GOOD_FLOW.replace("  local-report:\n", "  some-other-name:\n", 1),
        }
        for label, text in faults.items():
            with self.subTest(fault=label):
                self.assertNotEqual(local_report_problems(text), [], label)

    def test_a_job_behind_a_gated_job_is_gated(self):
        ungated = self.change("  later:\n    needs: judge\n", "  later:\n")
        self.assertEqual(local_report_problems(ungated), ["later does not wait for local-report"])

    def test_quiet_failure_faults(self):
        faults = {
            "the judging step continues on error": self.change("      - name: scan\n", "      - name: scan\n        continue-on-error: true\n"),
            "the job continues on error": self.change("    needs: local-report\n", "    needs: local-report\n    continue-on-error: true\n"),
            "an upload step that also runs a script": self.change("        with:\n          name: scan\n",
                                                                   "        run: scanner .\n        with:\n          name: scan\n"),
            "an expression instead of true": self.change("continue-on-error: true # the upload alone may fail",
                                                          "continue-on-error: ${{ github.event_name == 'push' }}"),
            "another action continues on error": self.change("uses: actions/upload-artifact@", "uses: some/scanner-action@"),
        }
        for label, text in faults.items():
            with self.subTest(fault=label):
                self.assertNotEqual(quiet_failure_problems(text), [], label)
        loud = self.change("        continue-on-error: true # the upload alone may fail\n", "")
        self.assertEqual(quiet_failure_problems(loud), [])
        self.assertNotEqual(quiet_failure_problems(loud, uploads_must_be_quiet=True), [])


class ThisRepositorysWorkflows(unittest.TestCase):
    def flows(self):
        out = {}
        for path in sorted(WORKFLOWS.glob("*.y*ml")):
            out[path.name] = path.read_text(encoding="utf-8")
        self.assertIn("tests.yml", out)
        return out

    def test_tests_yml_checks_the_report_first_and_on_the_head_commit(self):
        self.assertEqual(local_report_problems(self.flows()["tests.yml"]), [])

    def test_every_workflow_with_a_local_report_job_uses_it_the_same_way(self):
        for name, text in self.flows().items():
            if "local-report" in _jobs(text):
                with self.subTest(workflow=name):
                    self.assertEqual(local_report_problems(text), [])

    def test_only_upload_steps_may_fail_quietly(self):
        """Brief item 5, every workflow of the repository."""
        for name, text in self.flows().items():
            with self.subTest(workflow=name):
                self.assertEqual(quiet_failure_problems(text), [])

    def test_the_upload_steps_of_the_pull_request_workflows_cannot_turn_a_job_red(self):
        """What TOK-185 asked for: a full artifact store must not make tests or security red."""
        for name in ("tests.yml", "security.yml"):
            text = self.flows().get(name)
            if text is None:
                continue
            with self.subTest(workflow=name):
                self.assertEqual(quiet_failure_problems(text, uploads_must_be_quiet=True), [])


if __name__ == "__main__":
    unittest.main()
