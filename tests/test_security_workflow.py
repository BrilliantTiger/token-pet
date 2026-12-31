"""TOK-83 — 보안 워크플로(``security.yml``)가 지켜야 하는 성질.

1. **포크의 PR 은 우리 PC 러너에 닿지 않는다.** 모든 job 이 같은 러너 식을 쓰고, 그 식은 포크의 PR 이면 저장소 변수를
   보기 전에 ``ubuntu-latest`` 를 고른다. 어떤 워크플로도 ``pull_request_target`` 을 쓰지 않는다.
2. **실패할 수 없는 검사는 검사가 아니다.** 모든 job 이 진짜 검사 앞에서 일부러 나쁜 견본을 같은 도구로 본다. 여기서는
   그 단계의 ``run:`` 본문을 꺼내 대역 도구로 실제로 돌린다 — 견본을 잡는 도구면 통과, 못 잡거나 죽는 도구면 실패여야 한다.
   판정 단계도 같은 식으로 본다: 문제를 찾았는데 초록으로 끝나면 안 된다.
3. **받는 도구는 판과 sha256 이 고정돼 있다.**

진짜 도구 · 네트워크는 쓰지 않는다. YAML 파서도 쓰지 않는다(stdlib 만). 꺼내는 방법은 옆 파일
(``test_security_gitleaks_scope.py``)과 같다.

저장소 루트에서:

    python3 -m unittest discover -s tests -v -p "test_security_workflow.py"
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

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
SECURITY_YML = WORKFLOWS / "security.yml"

JOBS = ("secrets", "deps", "sast", "workflows")

# 포크의 PR 이면 저장소 변수를 보기 전에 ubuntu-latest 를 고른다. 글자 그대로 고정한다.
GUARDED_RUNNER = (
    "${{ fromJSON((github.event_name == 'pull_request' && "
    "github.event.pull_request.head.repo.full_name != github.repository) && '\"ubuntu-latest\"' "
    "|| vars.CI_RUNNER_MACOS || '\"ubuntu-latest\"') }}"
)


def _text():
    return SECURITY_YML.read_text(encoding="utf-8")


def _code(text):
    """주석 줄을 뺀 본문(줄 전체가 주석인 것만 — run 본문 속의 '#' 은 건드리지 않는다)."""
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def _job(name):
    """jobs: 아래 두 칸 들여쓴 키로 나눈 잡 블록 하나."""
    body = _code(_text()).split("\njobs:\n", 1)[1]
    out, cur = [], None
    for line in body.splitlines():
        m = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
        if m:
            cur = m.group(1)
        elif cur == name:
            out.append(line)
    assert out, "security.yml 에 %s 잡이 없다" % name
    return "\n".join(out)


def _steps(name):
    """잡의 단계들 — (첫 줄, 단계 글) 의 목록."""
    chunks = re.split(r"(?m)^      - ", _job(name).split("    steps:\n", 1)[1])
    return [(c.splitlines()[0], c) for c in chunks if c.strip()]


def _run_body(step):
    """단계의 ``run: |`` 본문 — 들여쓰기를 걷어낸 스크립트."""
    lines = step.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^(\s*)run:\s*\|\s*$", line)
        if m:
            indent = len(m.group(1))
            chunk = []
            for nxt in lines[i + 1:]:
                if nxt.strip() and len(nxt) - len(nxt.lstrip()) <= indent:
                    break
                chunk.append(nxt)
            width = min(len(c) - len(c.lstrip()) for c in chunk if c.strip())
            return "\n".join(c[width:] for c in chunk) + "\n"
    return ""


def _step(job, marker):
    """이름에 marker 가 든 단계 하나의 run 본문."""
    found = [body for first, body in _steps(job) if marker in first]
    assert len(found) == 1, "%s 잡에 '%s' 단계는 하나여야 한다(지금 %d개)" % (job, marker, len(found))
    return _run_body(found[0])


class ForkPullRequestsStayOffOurRunners(unittest.TestCase):
    def test_every_job_uses_the_guarded_runner(self):
        text = _text()
        runners = re.findall(r"(?m)^    runs-on: (.+)$", text)
        jobs = re.findall(r"(?m)^  ([A-Za-z0-9_-]+):\s*$", text.split("\njobs:\n", 1)[1])
        self.assertEqual(tuple(jobs), JOBS)
        self.assertEqual(len(runners), len(jobs), "runs-on 이 없는 job 이 있다")
        for job, runner in zip(jobs, runners):
            self.assertEqual(runner, GUARDED_RUNNER, "%s 잡의 러너 식이 다르다" % job)

    def test_the_fork_condition_is_decided_before_the_variable(self):
        """식의 모양: (포크의 PR) && ubuntu || 변수 || ubuntu. 변수가 먼저 오면 포크의 PR 이 우리 PC 로 간다."""
        fork = GUARDED_RUNNER.index("head.repo.full_name != github.repository")
        self.assertLess(fork, GUARDED_RUNNER.index("vars."))
        self.assertIn("github.event_name == 'pull_request' &&", GUARDED_RUNNER[:fork])
        self.assertEqual(GUARDED_RUNNER.count("vars."), 1)

    def test_no_workflow_runs_on_pull_request_target(self):
        """pull_request_target 은 포크의 PR 을 이 저장소의 권한 · 러너로 돌린다."""
        for path in sorted(WORKFLOWS.glob("*.y*ml")):
            self.assertNotIn("pull_request_target", _code(path.read_text(encoding="utf-8")), path.name)

    def test_the_token_is_read_only_and_not_left_in_the_checkout(self):
        text = _code(_text())
        self.assertRegex(text, r"(?m)^permissions:\n  contents: read\n")
        self.assertNotRegex(text, r":\s*write\b")
        checkouts = [body for job in JOBS for first, body in _steps(job) if first.startswith("uses: actions/checkout@")]
        self.assertEqual(len(checkouts), len(JOBS))
        for body in checkouts:
            self.assertRegex(body, r"persist-credentials:\s*false\b")


class DownloadedToolsArePinned(unittest.TestCase):
    def test_every_download_is_checked_against_a_pinned_sha256(self):
        seen = 0
        for job in JOBS:
            for first, step in _steps(job):
                body = _run_body(step)
                if "curl " not in body:
                    continue
                seen += 1
                self.assertIn('if [ "$got" != "$want" ]; then', body, first)
                self.assertLess(body.index("curl "), body.index('"$got" != "$want"'), first)
                self.assertLess(body.index('"$got" != "$want"'), body.index("tar -x"), first)
        self.assertEqual(seen, 3, "gitleaks · trivy · zizmor 를 받는다")

    def test_versions_and_hashes_are_written_down(self):
        text = _text()
        for tool in ("GITLEAKS", "TRIVY", "ZIZMOR"):
            self.assertRegex(text, r'(?m)^  %s_VERSION: "\d+\.\d+\.\d+"$' % tool)
            for platform in ("DARWIN_ARM64", "LINUX_X64"):
                self.assertRegex(text, r"(?m)^  %s_SHA256_%s: [0-9a-f]{64}$" % (tool, platform))
        self.assertRegex(text, r'(?m)^  SEMGREP_VERSION: "\d+\.\d+\.\d+"$')
        self.assertIn('"semgrep==${SEMGREP_VERSION}"', text)

    def test_actions_are_pinned_to_a_commit(self):
        uses = re.findall(r"(?m)^\s+(?:- )?uses: (\S+)", _text())
        self.assertTrue(uses)
        for ref in uses:
            self.assertRegex(ref, r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")


class SelfTestsComeFirst(unittest.TestCase):
    """job 마다 자가 시험이 판정 앞에 있다. sast 는 한 번의 실행에 견본을 함께 넣는다(아래 SemgrepStep)."""

    ORDER = {
        "secrets": ("gitleaks 자가 시험", "gitleaks (PR 은"),
        "deps": ("trivy 자가 시험", "trivy (HIGH"),
        "workflows": ("zizmor 자가 시험", "zizmor (medium"),
    }

    def test_order(self):
        for job, (first, then) in self.ORDER.items():
            names = [name for name, _ in _steps(job)]
            a = [i for i, n in enumerate(names) if first in n]
            b = [i for i, n in enumerate(names) if then in n]
            self.assertEqual((len(a), len(b)), (1, 1), "%s: %r" % (job, names))
            self.assertLess(a[0], b[0], "%s 잡의 자가 시험이 판정 뒤에 있다" % job)

    def test_no_step_may_fail_quietly(self):
        """판정 단계는 조용히 실패할 수 없다. continue-on-error 는 결과 파일을 올리는 단계(upload-artifact)에만 둘 수 있다
        (TOK-185: 저장 한도가 차서 올리기만 실패해도 잡이 빨개 PR 을 만들 수 없었다). 그 단계는 run 이 없고, 판정은 앞 단계가
        이미 했다 — 앞 단계가 실패했으면 잡은 그대로 빨갛다."""
        text = _code(_text())
        self.assertNotRegex(text, r"\|\|\s*true\b")
        self.assertEqual(self._quiet_steps(text), [])
        quiet = sum(step.count("continue-on-error") for job in JOBS for _, step in _steps(job))
        self.assertEqual(text.count("continue-on-error"), quiet, "단계 밖(잡 · 워크플로)에 continue-on-error 가 있다")

    @staticmethod
    def _quiet_steps(text):
        """continue-on-error 가 있는데 올리기 단계가 아닌 단계들의 첫 줄."""
        bad = []
        for chunk in re.split(r"(?m)^      - ", text.split("\njobs:\n", 1)[1])[1:]:
            first, _, rest = chunk.partition("\n")
            step = first + "\n" + re.split(r"(?m)^ {0,5}\S", rest, maxsplit=1)[0]
            if "continue-on-error" not in step:
                continue
            upload = re.search(r"(?m)^(?:        )?uses: actions/upload-artifact@[0-9a-f]{40}\b", step)
            if not upload or re.search(r"(?m)^(?:        )?run:", step) or not re.search(r"(?m)^        continue-on-error: true\s*$", re.sub(r"\s+#.*", "", step)):
                bad.append(step.splitlines()[0])
        return bad

    def test_the_quiet_step_reader_objects_to_a_judging_step(self):
        """위 검사가 실패할 수 있는지: 판정 단계 · 다른 액션 · 식으로 준 값에 continue-on-error 를 심으면 걸려야 한다."""
        text = _code(_text())
        self.assertEqual(self._quiet_steps(text), [])
        planted = {
            "판정 단계": text.replace("        run: |\n", "        continue-on-error: true\n        run: |\n", 1),
            "다른 액션": re.sub(r"uses: actions/upload-artifact@", "uses: actions/cache@", text),
            "식": text.replace("continue-on-error: true", "continue-on-error: ${{ github.event_name == 'push' }}"),
        }
        for label, changed in planted.items():
            self.assertNotEqual(changed, text, label)
            self.assertNotEqual(self._quiet_steps(changed), [], label)

    def test_the_planted_event_text_is_not_an_expression_here(self):
        """견본 워크플로의 '$' 는 실행 때 붙인다. 이 파일에 그대로 있으면 GitHub 이 식으로 읽어 견본이 비어 버린다."""
        for job in JOBS:
            for first, step in _steps(job):
                self.assertNotIn("${{", _run_body(step), first)


@unittest.skipIf(sys.platform == "win32" or not shutil.which("bash"), "이 단계들은 bash 스크립트다")
class _StepCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.bin = self.tmp / "bin"
        self.work = self.tmp / "work"
        self.runner_temp = self.tmp / "runner-temp"
        for d in (self.bin, self.work, self.runner_temp):
            d.mkdir()

    def stub(self, name, script):
        path = self.bin / name
        path.write_text(script, encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)

    def run_step(self, body, **extra):
        script = self.tmp / "step.sh"
        script.write_text(body, encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}
        env.update({"PATH": str(self.bin) + os.pathsep + env.get("PATH", ""), "RUNNER_TEMP": str(self.runner_temp),
                    "HOME": str(self.tmp / "home")})
        env.pop("RUNNER_TOOL_CACHE", None)
        env.update(extra)
        # GitHub 이 ``shell: bash`` 단계를 돌리는 방식 그대로.
        return subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", str(script)], cwd=str(self.work),
                              env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)

    def assertPasses(self, done):
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def assertCannotFail(self, done):
        self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("this check cannot fail", done.stdout)


class GitleaksSelfTest(_StepCase):
    REPORT = 'report=""; prev=""; for a in "$@"; do [ "$prev" = "--report-path" ] && report="$a"; prev="$a"; done\n'

    def setUp(self):
        super().setUp()
        self.body = _step("secrets", "gitleaks 자가 시험")

    def test_a_gitleaks_that_catches_the_planted_key_passes(self):
        self.stub("gitleaks", "#!/bin/sh\n" + self.REPORT + 'printf "%s\\n" "$@" > "$RUNNER_TEMP/args"\n'
                  'echo \'[{"RuleID": "planted"}]\' > "$report"\nexit 1\n')
        self.assertPasses(self.run_step(self.body))
        args = (self.runner_temp / "args").read_text(encoding="utf-8").splitlines()
        planted = self.runner_temp / "gitleaks-planted"
        self.assertEqual(args[0], "git")
        self.assertEqual(args[-1], str(planted))
        self.assertIn("--log-opts", args)
        self.assertEqual(args[args.index("--exit-code") + 1], "1")
        self.assertNotIn("--config", args, "예외 파일이 없는데 --config 를 줬다")
        # 견본은 임시 저장소의 커밋 하나이고, 가짜 키는 거기에만 있다.
        log = subprocess.run(["git", "-C", str(planted), "log", "--format=%H"], capture_output=True, text=True)
        self.assertEqual(len(log.stdout.split()), 1)
        self.assertEqual(args[args.index("--log-opts") + 1], log.stdout.strip())
        self.assertRegex((planted / "settings.ini").read_text(encoding="utf-8"), r"AKIA[A-Z2-7]{16}\b")

    def test_the_repositorys_own_allowlist_is_part_of_the_self_test(self):
        (self.work / ".gitleaks.toml").write_text("[extend]\nuseDefault = true\n", encoding="utf-8")
        self.stub("gitleaks", "#!/bin/sh\n" + self.REPORT + 'printf "%s\\n" "$@" > "$RUNNER_TEMP/args"\n'
                  'echo \'[{"RuleID": "planted"}]\' > "$report"\nexit 1\n')
        self.assertPasses(self.run_step(self.body))
        args = (self.runner_temp / "args").read_text(encoding="utf-8").splitlines()
        self.assertEqual(args[args.index("--config") + 1], str(self.work / ".gitleaks.toml"))

    def test_a_gitleaks_that_finds_nothing_fails_the_job(self):
        self.stub("gitleaks", "#!/bin/sh\n" + self.REPORT + 'echo "[]" > "$report"\nexit 0\n')
        self.assertCannotFail(self.run_step(self.body))

    def test_a_gitleaks_that_dies_is_not_taken_for_a_catch(self):
        self.stub("gitleaks", "#!/bin/sh\necho 'fatal: something else' >&2\nexit 1\n")
        self.assertCannotFail(self.run_step(self.body))


class TrivySelfTest(_StepCase):
    def setUp(self):
        super().setUp()
        self.body = _step("deps", "trivy 자가 시험")

    def test_a_trivy_that_fails_on_the_planted_pin_passes(self):
        self.stub("trivy", '#!/bin/sh\nprintf "%s\\n" "$@" > "$RUNNER_TEMP/args"\necho "PyYAML CVE-0000-0000 CRITICAL"\nexit 1\n')
        self.assertPasses(self.run_step(self.body))
        args = (self.runner_temp / "args").read_text(encoding="utf-8").splitlines()
        planted = self.runner_temp / "trivy-planted"
        self.assertEqual(args[-1], str(planted))
        self.assertRegex((planted / "requirements.txt").read_text(encoding="utf-8"), r"^PyYAML==5\.3\n$")
        # 판정 단계와 같은 옵션이어야 자가 시험이 뜻이 있다.
        gate = _step("deps", "trivy (HIGH")
        for flag in ("--skip-db-update", "--scanners vuln", "--severity HIGH,CRITICAL", "--ignore-unfixed", "--exit-code 1"):
            self.assertIn(flag, gate)
            self.assertIn(flag, self.body)

    def test_a_trivy_that_sees_nothing_fails_the_job(self):
        self.stub("trivy", "#!/bin/sh\necho 'Total: 0'\nexit 0\n")
        self.assertCannotFail(self.run_step(self.body))

    def test_a_trivy_that_dies_is_not_taken_for_a_catch(self):
        self.stub("trivy", "#!/bin/sh\necho 'FATAL: could not open the database'\nexit 1\n")
        self.assertCannotFail(self.run_step(self.body))


class ZizmorSteps(_StepCase):
    VERSION = 'for a in "$@"; do [ "$a" = "--version" ] && { echo "zizmor 0.0.0"; exit 0; }; done\n'

    def test_a_zizmor_that_flags_the_planted_workflow_passes(self):
        self.stub("zizmor", '#!/bin/sh\nprintf "%s\\n" "$@" > "$RUNNER_TEMP/args"\n'
                  'echo "error[unpinned-uses]"; echo "error[template-injection]"\nexit 14\n')
        self.assertPasses(self.run_step(_step("workflows", "zizmor 자가 시험")))
        planted = self.runner_temp / "zizmor-planted"
        self.assertEqual((self.runner_temp / "args").read_text(encoding="utf-8").splitlines()[-1], str(planted))
        text = (planted / ".github" / "workflows" / "planted.yml").read_text(encoding="utf-8")
        self.assertIn("      - uses: actions/checkout@v4\n", text)
        self.assertIn('      - run: echo "${{ github.event.issue.title }}"\n', text)

    def test_a_zizmor_that_misses_either_problem_fails_the_job(self):
        for output, code in (("", 0), ("error[unpinned-uses]", 14), ("error[template-injection]", 14),
                             ("error[unpinned-uses] error[template-injection]", 12),
                             ("error[unpinned-uses] error[template-injection]", 1)):
            with self.subTest(output=output, code=code):
                self.stub("zizmor", "#!/bin/sh\necho '%s'\nexit %d\n" % (output, code))
                self.assertCannotFail(self.run_step(_step("workflows", "zizmor 자가 시험")))

    def test_the_verdict_follows_the_exit_code(self):
        body = _step("workflows", "zizmor (medium")
        for code, passes in ((0, True), (10, True), (11, True), (12, True), (13, False), (14, False), (1, False), (2, False)):
            with self.subTest(code=code):
                self.stub("zizmor", "#!/bin/sh\n" + self.VERSION + "exit %d\n" % code)
                done = self.run_step(body)
                self.assertEqual(done.returncode == 0, passes, done.stdout + done.stderr)

    def test_the_self_test_and_the_verdict_run_the_same_command(self):
        self.assertIn('zizmor --offline --no-progress "$planted" ', _step("workflows", "zizmor 자가 시험"))
        self.assertIn("zizmor --offline --no-progress . ", _step("workflows", "zizmor (medium"))


SEMGREP_STUB = """#!%s
import json, os, sys
if "--version" in sys.argv:
    print("0.0.0")
    sys.exit(0)
planted = sys.argv[-1]
report = json.loads(open(os.environ["STUB_REPORT"], encoding="utf-8").read().replace("{PLANTED}", planted))
with open(sys.argv[sys.argv.index("--output") + 1], "w", encoding="utf-8") as f:
    json.dump(report, f)
""" % sys.executable


def _finding(path, severity="ERROR"):
    return {"path": path, "check_id": "rule", "start": {"line": 1}, "extra": {"severity": severity, "message": "m"}}


class SemgrepStep(_StepCase):
    PLANTED = [_finding("{PLANTED}/planted.py"), _finding("{PLANTED}/.github/workflows/planted.yml")]
    SCANNED = ["claude_pet.py", "{PLANTED}/planted.py", "{PLANTED}/.github/workflows/planted.yml"]

    def run_with(self, results, errors=(), scanned=None):
        report = {"results": results, "errors": list(errors), "paths": {"scanned": self.SCANNED if scanned is None else scanned}}
        path = self.tmp / "report.json"
        path.write_text(json.dumps(report), encoding="utf-8")
        self.stub("semgrep", SEMGREP_STUB)
        return self.run_step(_step("sast", "semgrep (ERROR"), STUB_REPORT=str(path))

    def test_clean_code_with_both_planted_files_flagged_passes(self):
        done = self.run_with(self.PLANTED)
        self.assertPasses(done)
        self.assertNotIn("planted", done.stdout, "견본의 결과가 요약에 섞였다")

    def test_warnings_are_written_down_but_do_not_fail(self):
        done = self.run_with(self.PLANTED + [_finding("claude_pet.py", "WARNING")])
        self.assertPasses(done)
        self.assertIn("WARNING claude_pet.py:1", done.stdout)

    def test_an_error_in_our_code_fails(self):
        done = self.run_with(self.PLANTED + [_finding("claude_pet.py")])
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("::error file=claude_pet.py,line=1::rule", done.stdout)

    def test_a_planted_file_that_is_not_flagged_fails_the_job(self):
        for kept in (self.PLANTED[:1], self.PLANTED[1:], [],
                     [_finding("{PLANTED}/planted.py", "WARNING"), self.PLANTED[1]]):
            with self.subTest(kept=[r["path"] for r in kept]):
                self.assertCannotFail(self.run_with(kept))

    WORKFLOW = """name: fixture
on: push
%(defaults)sjobs:
  linux:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@0000000000000000000000000000000000000000
      - name: a bash step
        run: |
          echo one
          echo two
      - name: a cmd step on linux
        shell: cmd
        run: echo three
  windows:
    runs-on: ${{ fromJSON(vars.CI_RUNNER_WINDOWS || '"windows-latest"') }}
    steps:
      - name: a powershell step
        run: python -m pip install (Select-String -Path requirements.txt -Pattern '^Pillow==').Line
      - name: a bash step on windows
        shell: bash
        run: echo four
"""

    def unread(self, line, defaults=""):
        """.github/workflows/fixture.yml 의 그 줄을 semgrep 이 못 읽었다고 할 때의 결과."""
        folder = self.work / ".github" / "workflows"
        folder.mkdir(parents=True, exist_ok=True)
        text = self.WORKFLOW % {"defaults": defaults}
        (folder / "fixture.yml").write_text(text, encoding="utf-8")
        number = next(i for i, l in enumerate(text.splitlines(), 1) if line in l)
        error = {"path": ".github/workflows/fixture.yml", "level": "warn", "type": ["PartialParsing", []], "message": "m",
                 "spans": [{"start": {"line": number}, "end": {"line": number}}]}
        return number, self.run_with(self.PLANTED, errors=[error])

    def test_a_bash_step_that_was_not_read_to_the_end_fails(self):
        for line in ("echo two", "run: |", "echo four"):
            with self.subTest(line=line):
                number, done = self.unread(line)
                self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertIn("::error file=.github/workflows/fixture.yml,line=%d::" % number, done.stdout)

    def test_a_step_that_is_not_bash_is_written_down_and_does_not_fail(self):
        """semgrep 의 셸 규칙은 run 본문을 Bash 로만 읽는다. PowerShell · cmd 단계는 그 규칙이 읽는 대상이 아니다."""
        for line, shell in (("Select-String", "pwsh"), ("echo three", "cmd")):
            with self.subTest(line=line):
                number, done = self.unread(line)
                self.assertPasses(done)
                self.assertIn("- NOT READ .github/workflows/fixture.yml:%d (%s step" % (number, shell), done.stdout)

    def test_a_default_shell_decides_for_steps_that_name_none(self):
        workflow = "defaults:\n  run:\n    shell: bash\n"
        number, done = self.unread("Select-String", defaults=workflow)
        self.assertNotEqual(done.returncode, 0, "기본 셸이 bash 인 워크플로의 단계인데 통과했다")
        number, done = self.unread("echo three", defaults=workflow)
        self.assertPasses(done)

    def test_an_unread_workflow_that_cannot_be_looked_up_fails(self):
        gone = {"path": ".github/workflows/gone.yml", "level": "warn", "type": ["PartialParsing", []], "message": "m"}
        done = self.run_with(self.PLANTED, errors=[gone])
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("::error file=.github/workflows/gone.yml,line=1::", done.stdout)
        # 견본 워크플로를 못 읽은 것은 우리 워크플로의 문제가 아니다(그 경우는 위의 "잡지 못했다"로 드러난다).
        planted = dict(gone, path="{PLANTED}/.github/workflows/planted.yml")
        self.assertPasses(self.run_with(self.PLANTED, errors=[planted]))

    def test_seeing_none_of_our_files_fails(self):
        done = self.run_with(self.PLANTED, scanned=self.SCANNED[1:])
        self.assertNotEqual(done.returncode, 0)

    def test_the_planted_files_are_bad_in_the_way_the_rules_look_for(self):
        self.run_with(self.PLANTED)
        planted = self.runner_temp / "semgrep-planted"
        self.assertIn("shell=True", (planted / "planted.py").read_text(encoding="utf-8"))
        self.assertIn('      - run: echo "${{ github.event.issue.title }}"\n',
                      (planted / ".github" / "workflows" / "planted.yml").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
