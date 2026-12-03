"""TOK-76 — 보안 CI 의 gitleaks 는 이 실행이 맡은 커밋만 본다.

`security.yml` 의 `secrets` 잡은 모든 브랜치를 받은 뒤(fetch-depth: 0) gitleaks 를 돈다. gitleaks 는
`--log-opts` 가 없으면 `git log --all` 을 훑으므로, 한 브랜치의 한 줄이 상관없는 PR 의 검사까지 빨갛게
만들었다. 여기서 고정하는 범위:

- `pull_request` — 그 PR 의 커밋만(base..head, 머지 커밋 제외).
- `push`(새 브랜치의 첫 push 포함) · `schedule` · `workflow_dispatch` — 체크아웃한 HEAD 의 이력만.

두 가지로 본다.

1. **글자**(정적): gitleaks 호출에 `--log-opts` 가 있고 `--all` 이 없으며, 이벤트 값은 env 로만 들어온다.
2. **실제 실행**: 워크플로에서 그 단계의 `run:` 본문을 꺼내 bash 로 돌린다. `gitleaks` 는 받은 인자를
   적어 두기만 하는 대역이고, 저장소는 임시 폴더에 만든 것이다. 대역이 받은 `--log-opts` 를 gitleaks 가
   하듯 공백으로 잘라 `git log` 에 넘겨, 그 범위에 든 커밋을 센다 — 옆 브랜치의 커밋이 들면 실패다.

진짜 gitleaks · 네트워크 · 이 저장소의 git 기록은 쓰지 않는다. YAML 파서도 쓰지 않는다(stdlib 만).
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECURITY_YML = ROOT / ".github" / "workflows" / "security.yml"
ZERO_SHA = "0" * 40


def _code(text):
    """주석을 뺀 본문. 주석에 적힌 `--all` 같은 낱말이 검사에 걸리면 안 된다."""
    return "\n".join(re.sub(r"(^|\s)#.*$", "", line) for line in text.splitlines())


def _job(text, name):
    """jobs: 아래 두 칸 들여쓴 키로 나눈 잡 블록 하나."""
    body = _code(text).split("\njobs:\n", 1)[1]
    out, cur = [], None
    for line in body.splitlines():
        m = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
        if m:
            cur = m.group(1)
        elif cur == name:
            out.append(line)
    assert out, "security.yml 에 %s 잡이 없다" % name
    return "\n".join(out)


def _steps(job):
    """잡 블록을 단계(`      - ` 로 시작)별 글로 나눈다."""
    return [s for s in re.split(r"(?m)^      - ", job.split("    steps:\n", 1)[1]) if s.strip()]


def _run_body(step):
    """단계의 `run: |` 본문 — 들여쓰기를 걷어낸 스크립트."""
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


def _scan_step():
    """secrets 잡에서 저장소를 `gitleaks git` 으로 훑는 단계. 정확히 하나여야 한다.

    그 앞의 자가 시험 단계(TOK-83)는 임시 저장소의 견본을 훑는 것이라 뺀다 — 그 단계는 test_security_workflow.py 가 본다.
    """
    steps = [s for s in _steps(_job(SECURITY_YML.read_text(encoding="utf-8"), "secrets"))
             if re.search(r"\bgitleaks\s+(git|detect|dir|protect)\b", _run_body(s))
             and "자가 시험" not in s.splitlines()[0]]
    assert len(steps) == 1, "gitleaks 로 저장소를 훑는 단계는 하나여야 한다(지금 %d개)" % len(steps)
    return steps[0]


class GitleaksScopeShape(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.step = _scan_step()
        cls.body = _run_body(cls.step)

    def test_every_gitleaks_scan_passes_log_opts(self):
        """`--log-opts` 가 없는 호출은 `git log --all` — 모든 브랜치 — 로 돈다."""
        calls = [l for l in self.body.splitlines() if re.match(r"\s*gitleaks\s+(git|detect|dir|protect)\b", l)]
        self.assertEqual(len(calls), 1, calls)
        self.assertRegex(calls[0], r"^\s*gitleaks git\b")
        self.assertRegex(calls[0], r'--log-opts "\$scope"')

    def test_all_refs_are_never_asked_for(self):
        """범위를 주고도 `--all` · `--branches` · `--remotes` · `--glob` 을 섞으면 다시 모든 브랜치다."""
        job = _job(SECURITY_YML.read_text(encoding="utf-8"), "secrets")
        for flag in ("--all", "--branches", "--remotes", "--glob", "--tags"):
            self.assertNotRegex(job, r"(?<![\w-])%s(?![\w-])" % re.escape(flag))

    def test_event_values_arrive_through_env_only(self):
        """run 본문에 ${{ }} 를 넣으면 이벤트 값이 스크립트 글자로 들어간다(주입). env 로만 받는다."""
        self.assertNotIn("${{", self.body)
        for line in ("EVENT_NAME: ${{ github.event_name }}",
                     "PR_BASE_SHA: ${{ github.event.pull_request.base.sha }}",
                     "PR_HEAD_SHA: ${{ github.event.pull_request.head.sha }}"):
            self.assertIn(line, self.step)

    def test_full_history_is_still_fetched(self):
        """얕은 체크아웃이면 base..head 의 끝이 없어 범위를 셀 수 없다."""
        job = _job(SECURITY_YML.read_text(encoding="utf-8"), "secrets")
        self.assertRegex(job, r"fetch-depth:\s*0\b")


class GitleaksScopeBehaviour(unittest.TestCase):
    """꺼낸 run 본문을 임시 저장소에서 실제로 돌린다.

    저장소 모양(커밋 이름 = 파일 이름):

        dev:   base ── dev2
                 ├── pr1 ── pr2 ── (dev2 머지) ── pr3      ← PR 브랜치 `pr`
                 └── other                                  ← 상관없는 브랜치 `other`
    """

    @classmethod
    def setUpClass(cls):
        cls.script = _run_body(_scan_step())
        cls.bash = shutil.which("bash")
        cls.git = shutil.which("git")
        assert cls.bash and cls.git, "이 검사는 bash 와 git 이 있어야 돈다"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.args_file = self.tmp / "gitleaks-args"
        shim = self.bin / "gitleaks"
        shim.write_text('#!/bin/sh\n[ "$1" = version ] && exit 0\nfor a in "$@"; do printf \'%s\\n\' "$a"; done > "$SHIM_OUT"\n',
                        encoding="utf-8")
        shim.chmod(0o755)
        self.env = {
            "PATH": str(self.bin) + os.pathsep + os.environ.get("PATH", ""),
            "HOME": str(self.tmp), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
            "RUNNER_TEMP": str(self.tmp), "SHIM_OUT": str(self.args_file),
        }
        self.sha = {}
        self._git("init", "-q", "-b", "dev")
        self._commit("base")
        self._git("checkout", "-q", "-b", "pr")
        self._commit("pr1")
        self._commit("pr2")
        self._git("checkout", "-q", "-b", "other", self.sha["base"])
        self._commit("other")
        self._git("checkout", "-q", "dev")
        self._commit("dev2")
        self._git("checkout", "-q", "pr")
        self._git("merge", "-q", "--no-ff", "-m", "merge dev", "dev")
        self.sha["merge"] = self._git("rev-parse", "HEAD")
        self._commit("pr3")

    def _git(self, *args):
        return subprocess.run([self.git, *args], cwd=self.repo, env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def _commit(self, name):
        (self.repo / name).write_text(name + "\n", encoding="utf-8")
        self._git("add", name)
        self._git("commit", "-q", "-m", name)
        self.sha[name] = self._git("rev-parse", "HEAD")

    def _run(self, **event):
        """워크플로의 `shell: bash` 와 같은 옵션으로 돌린다."""
        return subprocess.run([self.bash, "--noprofile", "--norc", "-eo", "pipefail", "-c", self.script],
                              cwd=self.repo, env={**self.env, **event}, capture_output=True, text=True)

    def _scanned(self):
        """대역이 받은 인자로 gitleaks 가 볼 커밋 — `--log-opts` 값을 gitleaks 처럼 공백으로 잘라 git log 에 준다."""
        args = self.args_file.read_text(encoding="utf-8").splitlines()
        self.assertEqual(args[0], "git", args)
        self.assertIn("--log-opts", args)
        opts = args[args.index("--log-opts") + 1].split(" ")
        self.assertNotIn("--all", opts)
        self.assertNotIn("", opts, "gitleaks 는 공백 하나로 자른다 — 빈 인자가 생기면 git log 가 다르게 읽는다")
        return set(self._git("log", "--format=%H", *opts).split())

    def _names(self, shas):
        by_sha = {v: k for k, v in self.sha.items()}
        return {by_sha[s] for s in shas}

    def test_pull_request_scans_only_its_own_commits(self):
        """옆 브랜치(other) · base 쪽 커밋(base, dev2) · base 를 머지해 넣은 커밋이 들면 안 된다."""
        r = self._run(EVENT_NAME="pull_request", PR_BASE_SHA=self.sha["dev2"], PR_HEAD_SHA=self.sha["pr3"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self._names(self._scanned()), {"pr1", "pr2", "pr3"})

    def test_pull_request_range_does_not_follow_the_checkout(self):
        """PR 실행의 체크아웃은 base 와 합친 머지 커밋이다. HEAD 가 어디든 범위는 base..head 다."""
        self._git("checkout", "-q", "other")
        r = self._run(EVENT_NAME="pull_request", PR_BASE_SHA=self.sha["dev2"], PR_HEAD_SHA=self.sha["pr3"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self._names(self._scanned()), {"pr1", "pr2", "pr3"})

    def test_pull_request_with_stale_base_still_skips_base_side_commits(self):
        """base 가 PR 을 딴 자리(base)에 머물러 있어도, 머지로 들어온 base 쪽 변경(dev2)의 머지 커밋은 빠진다."""
        r = self._run(EVENT_NAME="pull_request", PR_BASE_SHA=self.sha["base"], PR_HEAD_SHA=self.sha["pr3"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        scanned = self._scanned()
        self.assertNotIn(self.sha["merge"], scanned)
        self.assertNotIn(self.sha["other"], scanned)
        self.assertNotIn(self.sha["base"], scanned)

    def test_pull_request_without_usable_commits_fails_before_scanning(self):
        """base · head 를 모르면 범위 없이(= 전부) 훑거나 아무것도 안 훑고 초록이 되면 안 된다."""
        for base, head in (("", self.sha["pr3"]), (self.sha["dev2"], ""), (ZERO_SHA, self.sha["pr3"]),
                           (self.sha["dev2"], "--all"), ("dev", "pr")):
            with self.subTest(base=base, head=head):
                r = self._run(EVENT_NAME="pull_request", PR_BASE_SHA=base, PR_HEAD_SHA=head)
                self.assertNotEqual(r.returncode, 0)
                self.assertFalse(self.args_file.exists(), "gitleaks 가 불렸다")

    def test_push_scans_the_pushed_branch_history_only(self):
        """push 된 브랜치(HEAD)에서 닿는 커밋만. 옆 브랜치의 커밋이 들면 안 된다."""
        r = self._run(EVENT_NAME="push", GITHUB_SHA=self.sha["pr3"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self._names(self._scanned()), {"base", "dev2", "pr1", "pr2", "merge", "pr3"})

    def test_first_push_of_a_new_branch_is_scanned(self):
        """새 브랜치의 첫 push 는 before 가 0000… 이다. 그 값에 기대지 않으므로 같은 범위가 나온다."""
        self._git("checkout", "-q", "other")
        r = self._run(EVENT_NAME="push", GITHUB_SHA=self.sha["other"], GITHUB_EVENT_BEFORE=ZERO_SHA)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self._names(self._scanned()), {"base", "other"})

    def test_other_events_scan_head_history_only(self):
        for event in ("workflow_dispatch", "schedule"):
            with self.subTest(event=event):
                self._git("checkout", "-q", "dev")
                r = self._run(EVENT_NAME=event)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(self._names(self._scanned()), {"base", "dev2"})

    def test_stale_pr_values_do_not_narrow_a_push(self):
        """PR 이 아닌 실행에 PR 값이 남아 있어도(재사용된 env) 범위는 HEAD 의 이력이다."""
        r = self._run(EVENT_NAME="push", PR_BASE_SHA=self.sha["pr2"], PR_HEAD_SHA=self.sha["pr3"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(self.sha["base"], self._scanned())


if __name__ == "__main__":
    unittest.main()
