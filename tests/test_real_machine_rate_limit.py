"""TOK-99: 실기기 확인(ci/real_machine_check.py)이 제공자의 요청 제한(HTTP 429)으로 거짓 실패하지 않는다.

가짜 응답만 쓴다 — 서버에 묻지 않고, 진짜 CLI·키체인·로그인 정보를 보지 않는다. 고정하는 것:
  · 429 → 서버가 알려 준 시간(Retry-After, 상한 있음)만큼 한 번 기다렸다 다시 읽고, 그때 값이 나오면 확인한 것이다.
  · 429 → 429 → 그 제공자는 "확인하지 못함(요청 제한)"이고 실패로 세지 않는다. 다시 읽기는 한 번뿐이다.
  · 제공자를 하나도 확인하지 못하면(전부 429 포함) 실패다.
  · 401 같은 인증 거절은 실패다.
  · 실기기 job 두 개에는 concurrency 가 걸려 있고, 진행 중인 job 을 취소하지 않는다.
"""
import importlib.util
import os
import re
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_check():
    spec = importlib.util.spec_from_file_location(
        "real_machine_check_under_test", os.path.join(ROOT, "ci", "real_machine_check.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rmc = load_check()


class FakeMachine:
    """installed 의 제공자만 깔려 있고 로그인돼 있다. answers[p] 는 읽을 때마다 하나씩 꺼내는 응답
    (행 개수, 오류 종류, 로그인을 요구받았는가). retry_after[p] 는 429 응답에 실린 Retry-After 값."""

    def __init__(self, answers, retry_after=None):
        self.answers = {p: list(a) for p, a in answers.items()}
        self.retry_after = retry_after or {}
        self.reads = {p: 0 for p in answers}
        self.sleeps = []

    def read(self, p):
        self.reads[p] += 1
        count, err, asked = self.answers[p].pop(0)
        if err == "http:429" and p in self.retry_after:
            rmc.RETRY_AFTER["last"] = self.retry_after[p]
        return count, err, asked

    def sleep(self, sec):
        self.sleeps.append(sec)

    def run(self):
        installed = set(self.answers)

        def row(p, inst, logged_in, job):
            if not inst:
                return {"status": "ai_not_installed", "button": "ai_btn_install"}
            if logged_in:
                return {"status": "ai_connected", "button": None}
            return {"status": "ai_need_login", "button": "ai_btn_login"}

        rejected = {p for p, a in self.answers.items() if any(x[2] for x in a)}
        with mock.patch.object(rmc.cp, "find_cli", lambda p: "/fake/" + p if p in installed else None), \
                mock.patch.object(rmc.cp, "ai_connect_row", row), \
                mock.patch.object(rmc.cp, "cli_logged_in", lambda p: p not in rejected), \
                mock.patch.object(rmc.cp, "new_ai_job", lambda: {}), \
                mock.patch.object(rmc.cp, "run_ai_connect", lambda p, job: None), \
                mock.patch.object(rmc, "signin_present", lambda p: p in installed), \
                mock.patch.object(rmc, "why_no_rows", lambda p: "fake"):
            return rmc.run_checks(locked=False, read=self.read, sleep=self.sleep)


class RateLimitTests(unittest.TestCase):
    def test_429_then_success_is_verified_after_one_wait(self):
        m = FakeMachine({"claude": [(0, "http:429", False), (3, None, False)]}, retry_after={"claude": "7"})
        verified, failures, limited = m.run()
        self.assertEqual(verified, 1)
        self.assertEqual(failures, [])
        self.assertEqual(limited, [])
        self.assertEqual(m.reads["claude"], 2)
        self.assertEqual(m.sleeps, [7])

    def test_retry_after_is_capped(self):
        m = FakeMachine({"claude": [(0, "http:429", False), (3, None, False)]}, retry_after={"claude": "86400"})
        m.run()
        self.assertEqual(m.sleeps, [rmc.RATE_LIMIT_MAX_WAIT])
        self.assertLessEqual(rmc.RATE_LIMIT_MAX_WAIT, 300)

    def test_429_without_header_waits_the_default(self):
        m = FakeMachine({"claude": [(0, "http:429", False), (3, None, False)]})
        m.run()
        self.assertEqual(m.sleeps, [rmc.RATE_LIMIT_DEFAULT_WAIT])
        self.assertGreater(rmc.RATE_LIMIT_DEFAULT_WAIT, 0)

    def test_retry_after_forms(self):
        cap, default = rmc.RATE_LIMIT_MAX_WAIT, rmc.RATE_LIMIT_DEFAULT_WAIT
        self.assertEqual(rmc.parse_retry_after("12"), 12)
        self.assertEqual(rmc.parse_retry_after("0"), 0)
        self.assertEqual(rmc.parse_retry_after("-5"), default)
        self.assertEqual(rmc.parse_retry_after("soon"), default)
        self.assertEqual(rmc.parse_retry_after(None), default)
        self.assertEqual(rmc.parse_retry_after("999999"), cap)
        # HTTP 날짜 형식: now 로부터 남은 초
        self.assertEqual(rmc.parse_retry_after("Wed, 21 Oct 2015 07:28:30 GMT", now=1445412480.0), 30)
        self.assertEqual(rmc.parse_retry_after("Wed, 21 Oct 2015 07:28:00 GMT", now=1445412500.0), 0)

    def test_429_twice_is_not_checked_and_not_a_failure(self):
        m = FakeMachine({"claude": [(0, "http:429", False), (0, "http:429", False)],
                         "codex": [(2, None, False)]})
        verified, failures, limited = m.run()
        self.assertEqual(verified, 1)
        self.assertEqual(failures, [])
        self.assertEqual(limited, ["claude"])
        self.assertEqual(m.reads["claude"], 2, "다시 읽기는 한 번뿐이다")

    def test_all_rate_limited_fails(self):
        m = FakeMachine({"claude": [(0, "http:429", False), (0, "http:429", False)],
                         "codex": [(0, "http:429", False), (0, "http:429", False)]})
        verified, failures, limited = m.run()
        self.assertEqual(verified, 0)
        self.assertEqual(sorted(limited), ["claude", "codex"])
        self.assertTrue(failures, "하나도 확인하지 못했으면 실패다")

    def test_401_fails_and_is_not_retried(self):
        m = FakeMachine({"claude": [(0, "http:401", True)], "codex": [(2, None, False)]})
        verified, failures, limited = m.run()
        self.assertTrue(any(f.startswith("claude:") for f in failures), failures)
        self.assertEqual(limited, [])
        self.assertEqual(m.reads["claude"], 1)
        self.assertEqual(m.sleeps, [])

    def test_other_errors_are_not_retried(self):
        m = FakeMachine({"claude": [(0, "http:500", False)], "codex": [(2, None, False)]})
        verified, failures, limited = m.run()
        self.assertEqual(m.reads["claude"], 1)
        self.assertEqual(m.sleeps, [])
        self.assertTrue(any(f.startswith("claude:") for f in failures), failures)


class ConcurrencyTests(unittest.TestCase):
    def job_block(self, text, name):
        m = re.search(r"^  %s:\n((?:    .*\n|\n)+)" % re.escape(name), text, re.M)
        self.assertIsNotNone(m, name)
        return m.group(1)

    def test_real_machine_jobs_do_not_run_twice_at_once(self):
        with open(os.path.join(ROOT, ".github", "workflows", "tests.yml"), encoding="utf-8") as f:
            text = f.read()
        groups = []
        for job in ("real-macos", "real-windows", "macos", "macos-bundle"):
            block = self.job_block(text, job)
            m = re.search(r"^    concurrency:\n      group: (\S+)\n      cancel-in-progress: false$", block, re.M)
            self.assertIsNotNone(m, "%s has no concurrency group with cancel-in-progress: false" % job)
            groups.append(m.group(1))
        self.assertEqual(len(set(groups)), len(groups), "jobs of one run must not share a group — the later one is cancelled")


if __name__ == "__main__":
    unittest.main()
