"""#44: 사용량 새로고침 워커가 쌓이지 않고, Claude Code 로그를 증분으로 읽는가.

두 갈래다.

1. **워커는 한 번에 하나.** 30초 타이머보다 느린 워커가 있으면 예전에는 틱마다 새 스레드가 뜨고
   세대가 올라가 결과가 계속 버려졌다. macOS ``refresh_`` 와 Windows ``PetWindow.refresh`` 를
   **소스에서 그대로 꺼내**, 막히는 가짜 ``compute_usage`` 와 함께 돌린다.
2. **``parse_usage_entries`` 증분 읽기.** 결과는 매번 전체 파싱(``full_parse`` — 바뀌기 전 알고리즘을
   그대로 옮긴 독립 판정자)과 같아야 하고, 바뀌지 않은 줄은 다시 해석하지 않아야 한다.

리뷰 1라운드에서 더한 것: 조회 중에 비운 캐시, 못 여는 파일, 홀로 선 CR — 이 세 갈래의 게이트는
1b57537(PR 의 첫 구현)에서 빨갛다. 리뷰 2라운드에서 더한 것: 학습하는 행과 응답 키의 짝(로그를 읽는
동안·뒤처진 조회), 같은 시각에 시작한 조회 — 90814cd 에서 빨갛다(겹침이 없는 두 건은 NOT A GATE).

게이트와 아닌 것: 동등성 시험(``IncrementalEquivalenceTests``)은 바뀌기 전 코드에서도 초록이다 —
전체 파싱은 자기 자신과 같다. **NOT A GATE / 회귀 방지**이고, 증분 구현이 틀렸을 때 잡는 것이 목적이다.
수정 전에 빨간 것은 워커 시험과 ``NoRereadTests`` 다.

합성 데이터만 쓴다. 진짜 ``~/.claude`` 는 읽지 않는다.
"""
import ast
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    import claude_pet as cp  # noqa: E402
except ImportError:          # Windows: fcntl 이 없어 코어를 윈도우 shim 으로 들인다(test_codex_usage.py 와 같다)
    from windows.win_core import import_core  # noqa: E402
    cp = import_core()
# 코어를 들인 **뒤에** — test_log_estimate 의 `import claude_pet` 은 Windows 에서 위 shim 이 먼저여야 한다.
from test_log_estimate import usage_record  # noqa: E402

CORE_SRC = ROOT / "claude_pet.py"
PORT_SRC = ROOT / "windows" / "claude_pet_win.py"
UTC = timezone.utc
SETTLE = 0.3          # 더 뜨는 워커가 없는지 지켜보는 시간


def wait_for(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


# ═════════════════════════════ 1. 워커는 한 번에 하나 ═════════════════════════════

class SlowUsage:
    """``compute_usage`` 대역: n 번째 호출은 ``release(n)`` 까지 막힌다. 결과의 entries 가 n 이다."""

    def __init__(self):
        self._lock = threading.Lock()
        self._gates = {}
        self._open = False
        self.calls = 0
        self.fail = set()

    def _gate(self, n):
        with self._lock:
            return self._gates.setdefault(n, threading.Event())

    def __call__(self, *args, **kwargs):
        with self._lock:
            self.calls += 1
            n = self.calls
        if not self._open:
            self._gate(n).wait(15)
        if n in self.fail:
            raise RuntimeError("synthetic failure")
        return {"now": datetime.now(UTC), "rows": [], "entries": n, "model_kw": "opus"}

    def release(self, n):
        self._gate(n).set()

    def open_all(self):
        self._open = True
        with self._lock:
            for gate in self._gates.values():
                gate.set()


def _function(tree_nodes, name):
    found = [n for n in tree_nodes if isinstance(n, ast.FunctionDef) and n.name == name]
    assert len(found) == 1, "expected exactly one def %s, found %d" % (name, len(found))
    return found[0]


def _exec_function(node, path, scope):
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), scope)
    return scope[node.name]


class _WorkerContract:
    """두 플랫폼에 같은 계약. 하위 클래스가 ``make()`` 로 refresh / applied / supersede 를 낸다."""

    def setUp(self):
        self.slow = SlowUsage()
        self.side_calls = []
        self.addCleanup(self.slow.open_all)       # 남은 워커가 있으면 풀어 준다
        self.make()

    def test_ticks_while_a_pass_runs_start_only_one_worker(self):
        self.refresh()
        self.assertTrue(wait_for(lambda: self.slow.calls == 1))
        self.refresh()
        time.sleep(SETTLE)
        self.assertEqual(self.slow.calls, 1, "a tick started a second worker while one was running")

    def test_a_slow_pass_is_applied_although_ticks_arrived(self):
        """Rival: 틱마다 세대를 올려 느린 워커의 결과가 영영 버려짐(이슈 #44 의 멈춘 게이지)."""
        self.refresh()
        self.assertTrue(wait_for(lambda: self.slow.calls == 1))
        self.refresh()
        self.refresh()
        self.slow.release(1)
        self.assertTrue(wait_for(lambda: self.applied() == 1),
                        "the running pass's result was not applied (applied=%r)" % self.applied())

    def test_any_number_of_requests_become_exactly_one_follow_up(self):
        """Rival: 건너뛴 요청을 잃어버림(follow-up 0번) / 요청마다 하나씩(follow-up 3번)."""
        self.refresh()
        self.assertTrue(wait_for(lambda: self.slow.calls == 1))
        for _ in range(3):
            self.refresh()
        time.sleep(SETTLE)
        self.assertEqual(self.slow.calls, 1)
        self.slow.release(1)
        self.assertTrue(wait_for(lambda: self.slow.calls == 2), "the pending request was lost")
        self.slow.release(2)
        self.assertTrue(wait_for(lambda: self.applied() == 2))
        time.sleep(SETTLE)
        self.assertEqual(self.slow.calls, 2, "more than one follow-up pass for one busy period")
        # 조용해진 뒤의 틱은 다시 워커를 띄운다.
        self.refresh()
        self.assertTrue(wait_for(lambda: self.slow.calls == 3), "the guard was never released")

    def test_a_superseding_request_drops_the_running_result_and_the_follow_up_applies(self):
        """설정 저장은 세대를 올린다: 옛 설정으로 돌던 패스는 버리고, 뒤이은 패스가 반영된다."""
        self.refresh()
        self.assertTrue(wait_for(lambda: self.slow.calls == 1))
        self.supersede()
        self.refresh()
        time.sleep(SETTLE)
        self.assertEqual(self.slow.calls, 1, "the save started a second concurrent worker")
        self.slow.release(1)
        self.assertTrue(wait_for(lambda: self.slow.calls == 2))
        self.assertIsNone(self.applied(), "a superseded result was applied")
        self.slow.release(2)
        self.assertTrue(wait_for(lambda: self.applied() == 2))

    def test_an_exception_releases_the_guard(self):
        """NOT A GATE — 수정 전에도 초록이다(잠금이 없었다). Rival: 예외 뒤 잠금이 남아 새로고침이 멈춤."""
        self.slow.fail.add(1)
        self.refresh()
        self.assertTrue(wait_for(lambda: self.slow.calls == 1))
        self.slow.release(1)
        time.sleep(SETTLE)
        self.refresh()
        self.assertTrue(wait_for(lambda: self.slow.calls == 2), "the guard stayed held after an exception")
        self.slow.release(2)
        self.assertTrue(wait_for(lambda: self.applied() == 2))

    def test_a_pending_request_survives_an_exception(self):
        self.slow.fail.add(1)
        self.refresh()
        self.assertTrue(wait_for(lambda: self.slow.calls == 1))
        self.refresh()
        time.sleep(SETTLE)
        self.assertEqual(self.slow.calls, 1)
        self.slow.release(1)
        self.assertTrue(wait_for(lambda: self.slow.calls == 2), "the pending request died with the failed pass")
        self.slow.release(2)
        self.assertTrue(wait_for(lambda: self.applied() == 2))

    def test_a_skipped_tick_still_starts_gemini_and_the_cli_update(self):
        """NOT A GATE. Rival: 사용량 워커가 도는 동안 Gemini 새로고침까지 건너뜀."""
        self.refresh()
        self.assertTrue(wait_for(lambda: self.slow.calls == 1))
        self.refresh()
        self.assertEqual(self.side_calls.count("gemini"), 2)
        self.assertEqual(self.side_calls.count("cli"), 2)


class MacRefreshWorkerTests(_WorkerContract, unittest.TestCase):
    """``run_gui` 의 ``refresh_`` 를 그대로 꺼내 손으로 만든 scope 에서 돌린다."""

    def make(self, real=()):
        state = {"oauth": None, "codex": None, "gemini": None, "stats": None, "override": None,
                 "update": None, "refresh_generation": 0, "repaint": False}
        gui = _function(ast.parse(CORE_SRC.read_text(encoding="utf-8")).body, "run_gui")
        node = _function(list(ast.walk(gui)), "refresh_")
        scope = dict(vars(cp))
        stubs = {
            "state": state,
            "start_gemini_refresh": lambda s: self.side_calls.append("gemini"),
            "start_app_cli_updates": lambda: self.side_calls.append("cli"),
            "fetch_exact_usage": lambda: None, "fetch_codex_usage": lambda: None,
            "compute_usage": self.slow, "model_keyword_from_rows": lambda rows: None,
            "parse_codex_entries": lambda since: [], "learn_server_limits": lambda *a, **k: None,
            "claude_spikes": lambda *a, **k: {}, "codex_spikes": lambda *a, **k: {},
            "fetch_api_cost_today": lambda: None, "fetch_api_cost_month": lambda: None,
            "fetch_codex_cost_today": lambda: None, "fetch_codex_cost_month": lambda: None,
            "compute_codex_onboard_state": lambda *a, **k: None, "codex_auth_path": lambda: "unused",
            "read_codex_token": lambda *a, **k: None, "_find_codex_cli": lambda: None,
            "codex_home_exists": lambda *a, **k: False, "compute_onboard_state": lambda *a, **k: None,
            "claude_token_present": lambda: False, "session_reset_jump": lambda *a, **k: 0,
            "reset_watch_tick": lambda *a, **k: 0, "leftover_tick": lambda *a, **k: False,
            "_recovery_step": lambda *a, **k: None, "_run_update_check": lambda *a, **k: None,
            "set_override": lambda *a, **k: None, "OAUTH_EXTRA": {"credit": None},
            "_upd_cache": {"t": time.time(), "busy": False},
        }
        for name in real:
            del stubs[name]
        scope.update(stubs)
        refresh_ = _exec_function(node, CORE_SRC, scope)
        self.state = state
        self.refresh = lambda: refresh_(None, None)
        self.applied = lambda: (state["stats"] or {}).get("entries")
        self.value = lambda key: state.get(key)

        def supersede():          # save_settings 가 하는 두 줄
            gen = cp.begin_refresh_generation(state)
            cp.commit_refresh_result(state, gen, {"repaint": True})
        self.supersede = supersede


class _CoreProxy:
    """포트의 ``cp.`` 대역: 지정한 이름만 바꾸고 나머지는 진짜 코어."""

    def __init__(self, **overrides):
        self.__dict__.update(overrides)

    def __getattr__(self, name):
        return getattr(cp, name)


class WindowsRefreshWorkerTests(_WorkerContract, unittest.TestCase):
    """``PetWindow.refresh`` 를 그대로 꺼내 PySide6 없이 돌린다."""

    def make(self, real=()):
        window = SimpleNamespace(
            _refresh_lock=threading.Lock(), _refresh_gen=0, _pending=None,
            state={"update": ("9.9.9", "unused")},       # 업데이트 확인 갈래는 타지 않는다
            _recovery_step=lambda *a, **k: None, _reap_installer=lambda: None,
            _run_update_check=lambda: None)
        tree = ast.parse(PORT_SRC.read_text(encoding="utf-8"))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "PetWindow")
        node = _function(cls.body, "refresh")
        stubs = dict(
            start_gemini_refresh=lambda s: self.side_calls.append("gemini"),
            start_app_cli_updates=lambda: self.side_calls.append("cli"),
            fetch_exact_usage=lambda: None, fetch_codex_usage=lambda: None,
            compute_usage=self.slow, model_keyword_from_rows=lambda rows: None,
            parse_codex_entries=lambda since: [], learn_server_limits=lambda *a, **k: None,
            claude_spikes=lambda *a, **k: {}, codex_spikes=lambda *a, **k: {},
            fetch_api_cost_today=lambda: None, fetch_api_cost_month=lambda: None,
            fetch_codex_cost_today=lambda: None, fetch_codex_cost_month=lambda: None,
            compute_codex_onboard_state=lambda *a, **k: None, codex_auth_path=lambda: "unused",
            read_codex_token=lambda *a, **k: None, codex_home_exists=lambda *a, **k: False,
            compute_onboard_state=lambda *a, **k: None, claude_token_present=lambda: False,
            OAUTH_EXTRA={"credit": None})
        for name in real:
            del stubs[name]
        core = _CoreProxy(**stubs)
        scope = {"cp": core, "threading": threading, "sys": sys, "time": time,
                 "datetime": datetime, "timedelta": timedelta, "timezone": timezone,
                 "find_codex_cli": lambda: None}
        refresh = _exec_function(node, PORT_SRC, scope)
        self.window = window
        self.refresh = lambda: refresh(window)
        self.applied = lambda: ((window._pending or {}).get("stats") or {}).get("entries")
        self.value = lambda key: (window._pending or {}).get(key)

        def supersede():          # save_settings 가 하는 일
            with window._refresh_lock:
                window._refresh_gen += 1
                window._pending = None
        self.supersede = supersede


# ═════════════════════════════ 1b. 조회 중에 비운 캐시 ═════════════════════════════

class ServerStub:
    """서버 대역. 첫 호출은 ``gate`` 가 열릴 때까지 막힌다. n 번째 호출의 답은 answers[n-1](None = 망 오류)."""

    def __init__(self, *answers):
        self.answers, self.calls, self.gate = answers, 0, threading.Event()
        self._lock = threading.Lock()

    def answer(self):
        with self._lock:
            self.calls += 1
            n = self.calls
        if n == 1:
            self.gate.wait(15)
        return self.answers[min(n, len(self.answers)) - 1]


class _Response:
    def __init__(self, body):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def serve(testcase, provider, server):
    """provider 의 **진짜** 조회 함수가 쓰는 서버 쪽만 대역으로 바꾼다. 캐시·상태는 끝나면 되돌린다."""
    patches = [mock.patch.dict(cp._oauth_cache, {"t": 0.0, "gauges": None, "ok_t": None}),
               mock.patch.dict(cp._codex_cache, {"t": 0.0, "rows": None, "ok_t": None}),
               mock.patch.dict(cp.OAUTH_STATUS), mock.patch.dict(cp.CODEX_STATUS),
               mock.patch.dict(cp._oauth_last_call), mock.patch.dict(cp.CODEX_WINDOWS),
               mock.patch.dict(os.environ)]

    def oauth():                       # _fetch_oauth_usage 대역 — 진짜처럼 실패 종류를 적는다
        pct = server.answer()
        cp.OAUTH_STATUS["last_error"] = None if pct is not None else "net"
        cp._oauth_last_call["transient"] = pct is None
        return None if pct is None else [("session", pct, None, None)]

    def urlopen(request, timeout=None):
        pct = server.answer()
        if pct is None:
            raise urllib.error.URLError("synthetic")
        window = {"used_percent": pct, "limit_window_seconds": 18000, "reset_at": 4102444800}
        return _Response(json.dumps({"rate_limit": {"primary_window": window}}).encode())

    if provider == "claude":
        patches += [mock.patch.object(cp, "_fetch_oauth_usage", oauth),
                    mock.patch.object(cp, "read_codex_auth", lambda path: (None, None))]
    else:
        patches += [mock.patch.object(cp.urllib.request, "urlopen", urlopen),
                    mock.patch.object(cp, "read_codex_auth", lambda path: ("synthetic", "synthetic"))]
    for patch in patches:
        patch.start()
        testcase.addCleanup(patch.stop)
    os.environ.pop("CLAUDE_PET_USE_CLI", None)
    testcase.addCleanup(server.gate.set)


class _ResetDuringFetch:
    """조회가 도는 동안 캐시를 비우면(``t = 0.0``) 뒤이은 패스가 서버에 다시 물어야 한다. 두 플랫폼 공통.

    Claude 는 더블클릭 갈래(비우고 새로 고침), Codex 는 설정 저장 갈래(세대를 올리고 비우고 새로 고침).
    """

    VALUE = {"claude": ("fetch_exact_usage", "oauth", "_oauth_cache"),
             "codex": ("fetch_codex_usage", "codex", "_codex_cache")}

    def setUp(self):
        self.slow = SlowUsage()
        self.slow.open_all()           # 여기서는 로그 쪽을 막지 않는다
        self.side_calls = []

    def reset_while_fetching(self, provider, first, second):
        fetch, key, cache = self.VALUE[provider]
        server = ServerStub(first, second)
        serve(self, provider, server)
        self.make(real=(fetch,))
        self.refresh()
        self.assertTrue(wait_for(lambda: server.calls == 1))
        getattr(cp, cache)["t"] = 0.0
        if provider == "codex":
            self.supersede()
        self.refresh()
        server.gate.set()
        self.assertTrue(wait_for(lambda: server.calls == 2),
                        "the follow-up pass never asked the server again")
        self.assertTrue(wait_for(lambda: (self.value(key) or [("", None)])[0][1] == second),
                        "the second answer was not applied: %r" % (self.value(key),))

    def test_claude_reset_during_a_failing_fetch(self):
        self.reset_while_fetching("claude", None, 22.0)

    def test_codex_reset_during_a_failing_fetch(self):
        self.reset_while_fetching("codex", None, 44)

    def test_claude_reset_during_a_succeeding_fetch(self):
        """NOT A GATE — 1b57537 에서도 초록이다: 성공한 조회는 ``t`` 를 다시 쓰지 않았다."""
        self.reset_while_fetching("claude", 11.0, 22.0)

    def test_codex_reset_during_a_succeeding_fetch(self):
        """NOT A GATE — 위와 같다."""
        self.reset_while_fetching("codex", 31, 44)


class MacResetDuringFetchTests(_ResetDuringFetch, unittest.TestCase):
    make = MacRefreshWorkerTests.make


class WindowsResetDuringFetchTests(_ResetDuringFetch, unittest.TestCase):
    make = WindowsRefreshWorkerTests.make


class OlderFetchTests(unittest.TestCase):
    """비운 뒤의 새 조회(로그인 직후의 직접 호출)가 먼저 끝나고, 옛 조회가 늦게 끝나도 새 값이 남는다."""

    def run_late_fetch(self, provider, late, fresh):
        fetch_name, _key, cache_name = _ResetDuringFetch.VALUE[provider]
        server = ServerStub(late, fresh)
        serve(self, provider, server)
        fetch, cache = getattr(cp, fetch_name), getattr(cp, cache_name)
        older = threading.Thread(target=fetch, daemon=True)
        older.start()
        self.assertTrue(wait_for(lambda: server.calls == 1))
        time.sleep(0.05)               # 두 조회의 시작 시각이 달라야 한다(Windows 시계 눈금 ~16ms)
        cache["t"] = 0.0
        value = lambda: (fetch() or [("", None)])[0][1]
        self.assertEqual(value(), fresh)
        server.gate.set()
        older.join(5)
        self.assertEqual(value(), fresh, "the older fetch overwrote the newer one")
        self.assertEqual(server.calls, 2)

    def test_claude_late_success(self):
        self.run_late_fetch("claude", 11.0, 22.0)

    def test_claude_late_failure(self):
        self.run_late_fetch("claude", None, 22.0)

    def test_codex_late_success(self):
        self.run_late_fetch("codex", 31, 44)

    def test_codex_late_failure(self):
        self.run_late_fetch("codex", None, 44)


class UsageRefreshHelperTests(unittest.TestCase):
    def test_a_thread_that_cannot_start_does_not_hold_the_guard(self):
        """Rival: 잠금을 잡은 뒤 start() 가 실패하면 새로고침이 영영 멈춤."""
        state = {}

        def refuse(*args, **kwargs):
            raise RuntimeError("can't start new thread")

        with mock.patch.object(cp, "threading", SimpleNamespace(Thread=refuse)):
            with self.assertRaises(RuntimeError):
                cp.start_usage_refresh(state, lambda: None)
        ran = threading.Event()
        self.assertTrue(cp.start_usage_refresh(state, ran.set))
        self.assertTrue(ran.wait(5))


# ═════════════════════ 1c. 학습하는 행과 응답 키의 짝 · 같은 시각의 조회 ═════════════════════
#
# 리뷰 2라운드: 워커는 조회한 행을 들고 로그를 읽은 뒤에야 캐시의 ``ok_t`` 를 읽었다. 그 사이 다른
# 응답이 캐시에 들어가면 옛 행이 새 키와 짝지어져, 새 응답의 학습이 건너뛰어졌다. 여기서는 **진짜**
# 조회 함수와 **진짜** ``learn_server_limits`` 를 두 플랫폼의 진짜 워커로 돌리고, 서버만 대역이다.

class SlowEntries(SlowUsage):
    """``SlowUsage`` 와 같되 창 안의 로그 1건(가중 1000)을 준다 — 학습 값이 생긴다."""

    def __call__(self, *args, **kwargs):
        got = super().__call__(*args, **kwargs)
        got["rows"] = [(got["now"] - timedelta(seconds=10), 1000.0, "opus", 1000.0)]
        return got


class LearnServer:
    """서버 대역. n 번째 답은 answers[n-1](None = 망 오류), ``block`` 의 호출은 release() 까지 막힌다."""

    def __init__(self, *answers, block=()):
        self.answers, self.block = answers, set(block)
        self.calls, self.gate = 0, threading.Event()
        self.reset = datetime.now(UTC) + timedelta(hours=1)
        self._lock = threading.Lock()

    def answer(self):
        with self._lock:
            self.calls += 1
            n = self.calls
        if n in self.block:
            self.gate.wait(15)
        return self.answers[min(n, len(self.answers)) - 1]


def serve_learning(testcase, provider, server):
    """``serve`` 와 같되 행이 학습되는 모양이다: 세션 라벨은 지금 로케일, 리셋 시각은 창 안."""
    serve(testcase, provider, server)

    def oauth():
        pct = server.answer()
        cp.OAUTH_STATUS["last_error"] = None if pct is not None else "net"
        cp._oauth_last_call["transient"] = pct is None
        return None if pct is None else [(cp.t("session"), pct, server.reset, None)]

    def urlopen(request, timeout=None):
        pct = server.answer()
        if pct is None:
            raise urllib.error.URLError("synthetic")
        window = {"used_percent": pct, "limit_window_seconds": 18000,
                  "reset_at": int(server.reset.timestamp())}
        return _Response(json.dumps({"rate_limit": {"primary_window": window}}).encode())

    patch = (mock.patch.object(cp, "_fetch_oauth_usage", oauth) if provider == "claude"
             else mock.patch.object(cp.urllib.request, "urlopen", urlopen))
    patch.start()
    testcase.addCleanup(patch.stop)


class _FrozenClock:
    """``claude_pet`` 이 보는 ``time`` 만 대신한다: ``time()`` 은 고정, 나머지는 진짜."""

    def __init__(self, at):
        self._at = at

    def time(self):
        return self._at

    def __getattr__(self, name):
        return getattr(time, name)


class _LearnKey:
    """학습하는 행과 키는 같은 응답의 것이고, 새 응답은 한 번만 배운다. 두 플랫폼·두 제공자.

    ``learn_lane`` 에 들어간 (레인, %) 를 그대로 적는다 — 값만 보면 '새 값을 두 번'과 '한 번'이
    같다(EMA 로 5,000 + 5,000 = 5,000).
    """

    LANE = {"claude": "session", "codex": "codex_session"}

    def setUp(self):
        self.slow = SlowEntries()
        self.side_calls, self.learned_calls = [], []
        self.addCleanup(self.slow.open_all)
        real = cp.learn_lane

        def record(learned, lane, pct, *args, **kwargs):
            self.learned_calls.append((lane, float(pct)))
            return real(learned, lane, pct, *args, **kwargs)

        for patch in (mock.patch.object(cp, "learn_lane", record), mock.patch.dict(cp.LEARNED_LIMITS)):
            patch.start()
            self.addCleanup(patch.stop)
        cp.LEARNED_LIMITS.clear()

    def start(self, provider, *answers, block=()):
        self.provider = provider
        self.fetch_name, _key, cache_name = _ResetDuringFetch.VALUE[provider]
        self.cache = getattr(cp, cache_name)
        self.server = LearnServer(*answers, block=block)
        serve_learning(self, provider, self.server)
        self.make(real=(self.fetch_name, "learn_server_limits"))

    def newer_response_during_the_pass(self):
        """설정 저장·로그인과 같은 일: 캐시를 비우고 직접 조회한 뒤 새로 고침을 청한다."""
        time.sleep(0.05)                  # 두 조회의 시작 시각이 달라야 한다(굵은 시계)
        self.cache["t"] = 0.0
        getattr(cp, self.fetch_name)()
        self.refresh()

    def assert_learned(self, *pcts):
        lane = self.LANE[self.provider]
        self.assertEqual(self.learned_calls, [(lane, float(p)) for p in pcts])

    def finish(self, passes):
        self.assertTrue(wait_for(lambda: self.applied() == passes),
                        "pass %d was never applied (applied=%r)" % (passes, self.applied()))

    # ── (a) 워커 자신의 조회가 뒤처진다: 새 응답이 먼저 끝난다 ──────────────────
    def superseded_fetch(self, provider, late):
        self.start(provider, late, 20, block=(1,))
        self.slow.open_all()
        self.refresh()
        self.assertTrue(wait_for(lambda: self.server.calls == 1))
        self.newer_response_during_the_pass()
        self.server.gate.set()
        self.finish(2)
        self.assert_learned(20)
        self.refresh()                    # 캐시 적중 — 다시 배우지 않는다
        self.finish(3)
        self.assert_learned(20)

    def test_claude_a_superseded_success_does_not_take_the_newer_key(self):
        """Rivals: 옛 행(10%)을 새 키와 짝지어 새 응답을 건너뜀(10,000) / 새 응답을 두 번 배움."""
        self.superseded_fetch("claude", 10)
        self.assertAlmostEqual(cp.LEARNED_LIMITS["session"], 5000.0)

    def test_codex_a_superseded_success_does_not_take_the_newer_key(self):
        self.superseded_fetch("codex", 10)

    def test_claude_a_superseded_failure_does_not_consume_the_newer_key(self):
        """Rival: 행이 없는 옛 패스가 새 키를 '이미 배움'으로 적어, 새 응답을 영영 건너뜀."""
        self.superseded_fetch("claude", None)

    def test_codex_a_superseded_failure_does_not_consume_the_newer_key(self):
        self.superseded_fetch("codex", None)

    # ── (b) 워커의 조회는 정상으로 저장됐고, 로그를 읽는 동안 새 응답이 들어온다 ──
    def newer_during_log_parse(self, provider):
        self.start(provider, 10, 20)
        self.refresh()
        self.assertTrue(wait_for(lambda: self.slow.calls == 1))     # 조회는 끝났고 로그를 읽는 중
        self.newer_response_during_the_pass()
        self.slow.release(1)
        self.assertTrue(wait_for(lambda: self.slow.calls == 2))
        self.slow.release(2)
        self.finish(2)
        self.assert_learned(20)

    def test_claude_a_newer_response_during_the_log_parse(self):
        self.newer_during_log_parse("claude")
        self.assertAlmostEqual(cp.LEARNED_LIMITS["session"], 5000.0)

    def test_codex_a_newer_response_during_the_log_parse(self):
        self.newer_during_log_parse("codex")

    # ── 겹침이 없을 때는 그대로다 ─────────────────────────────────────────
    def no_overlap(self, provider):
        """NOT A GATE — 수정 전에도 초록이다. Rival: 짝 검사가 정상 경로까지 막음."""
        self.start(provider, 10, None, 30)
        self.slow.open_all()
        for n, expected in ((1, (10,)), (2, (10,))):          # 첫 응답, 캐시 적중
            self.refresh()
            self.finish(n)
            self.assert_learned(*expected)
        self.cache["t"] = 0.0                                 # 일시 실패: 직전 값 유지, 다시 안 배움
        self.refresh()
        self.finish(3)
        self.assertEqual(self.server.calls, 2)
        self.assert_learned(10)
        self.cache["t"] = 0.0
        self.refresh()
        self.finish(4)
        self.assert_learned(10, 30)

    def test_claude_without_overlap_each_response_is_learned_once(self):
        self.no_overlap("claude")

    def test_codex_without_overlap_each_response_is_learned_once(self):
        self.no_overlap("codex")

    # ── 같은 time.time() 값 ────────────────────────────────────────────
    def same_clock_value(self, provider):
        clock = mock.patch.object(cp, "time", _FrozenClock(time.time()))
        clock.start()
        self.addCleanup(clock.stop)
        self.start(provider, 10, 20)
        self.slow.open_all()
        self.refresh()
        self.finish(1)
        self.cache["t"] = 0.0
        self.refresh()
        self.finish(2)
        self.assert_learned(10, 20)

    def test_claude_two_responses_with_one_clock_value_are_both_learned(self):
        """Rival: 학습 키가 조회 시작 시각이라, 같은 값이면 둘째 응답을 '이미 배움'으로 건너뜀."""
        self.same_clock_value("claude")

    def test_codex_two_responses_with_one_clock_value_are_both_learned(self):
        self.same_clock_value("codex")


class MacLearnKeyTests(_LearnKey, unittest.TestCase):
    make = MacRefreshWorkerTests.make


class WindowsLearnKeyTests(_LearnKey, unittest.TestCase):
    make = WindowsRefreshWorkerTests.make


class SameStartValueTests(unittest.TestCase):
    """같은 ``time.time()`` 값에 시작한 두 조회: 늦게 끝난 옛 조회가 새 결과를 덮지 않는다."""

    def run_same_stamp(self, provider):
        fetch_name, _key, cache_name = _ResetDuringFetch.VALUE[provider]
        server = LearnServer(10, 20, block=(1,))
        serve_learning(self, provider, server)
        clock = mock.patch.object(cp, "time", _FrozenClock(time.time()))
        clock.start()
        self.addCleanup(clock.stop)
        fetch, cache = getattr(cp, fetch_name), getattr(cp, cache_name)
        older = threading.Thread(target=fetch, daemon=True)
        older.start()
        self.assertTrue(wait_for(lambda: server.calls == 1))
        cache["t"] = 0.0
        value = lambda: (fetch() or [("", None)])[0][1]
        self.assertEqual(value(), 20)
        server.gate.set()
        older.join(5)
        self.assertEqual(value(), 20, "the older fetch overwrote the newer one")
        self.assertEqual(server.calls, 2)

    def test_claude_same_start_value(self):
        self.run_same_stamp("claude")

    def test_codex_same_start_value(self):
        self.run_same_stamp("codex")


class _PausingCache(dict):
    """``pause`` 스레드가 저장 전 확인에서 ``fetch_id`` 를 읽은 **뒤** ``resume`` 까지 한 번 멈춘다.

    값을 읽고 나서 막는다 — 읽기 전에 막으면 새 조회가 번호를 먼저 바꿔 옛 저장이 거절되고,
    경쟁이 드러나지 않는다.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.pause = None
        self.paused, self.resume = threading.Event(), threading.Event()

    def get(self, key, default=None):
        value = super().get(key, default)
        if key == "fetch_id" and threading.current_thread() is self.pause:
            self.pause = None
            self.paused.set()
            self.resume.wait(10)
        return value


class PausedStoreTests(unittest.TestCase):
    """옛 조회가 저장 전 확인과 쓰기 사이에서 멈춰도, 그 사이에 시작한 새 조회의 값·학습 키·ttl 이 남는다.

    Rivals: 확인과 쓰기가 따로(옛 값이 덮음) / 저장만 잠금(늦은 실패의 60초 ttl 이 새 조회의 180초를
    덮음) / 시작만 잠금(옛 값이 덮음). 새 조회는 확인·쓰기가 한 단계면 옛 저장이 끝날 때까지 기다리므로
    끝나기를 짧게만 기다린 뒤 옛 조회를 놓아 준다.
    """

    ROWS = {"claude": "gauges", "codex": "rows"}

    def run_paused_store(self, provider, late):
        """late: 늦게 저장하는 옛 조회의 답(None = 일시 실패, 직전 10% 를 유지해 저장한다)."""
        fetch_name, _key, cache_name = _ResetDuringFetch.VALUE[provider]
        server = LearnServer(10, late, 20)
        serve_learning(self, provider, server)
        cache = _PausingCache(getattr(cp, cache_name))
        patch = mock.patch.object(cp, cache_name, cache)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(cache.resume.set)
        fetch = getattr(cp, fetch_name)
        fetch()                                  # 직전 성공 값 10%
        cache["t"] = 0.0
        older = threading.Thread(target=fetch, daemon=True)
        cache.pause = older
        older.start()
        self.assertTrue(cache.paused.wait(5), "the older store never checked the cache")
        cache["t"] = 0.0                         # 설정 저장·로그인처럼 비우고 새로 조회한다
        newer = threading.Thread(target=fetch, daemon=True)
        newer.start()
        newer.join(1.0)
        cache.resume.set()
        older.join(5)
        newer.join(5)
        self.assertFalse(older.is_alive() or newer.is_alive(), "a fetch never finished")
        self.assertEqual(server.calls, 3)
        self.assertEqual(
            {"pct": cache[self.ROWS[provider]][0][1],
             "key of the newer fetch": (cache["ok_t"], cache["ok_id"]) == (cache["t"], cache["fetch_id"]),
             "ttl": cache["ttl"]},
            {"pct": 20, "key of the newer fetch": True, "ttl": cp.OAUTH_CACHE_SEC})

    def test_claude_late_success(self):
        self.run_paused_store("claude", 15)

    def test_claude_late_transient_failure(self):
        self.run_paused_store("claude", None)

    def test_codex_late_success(self):
        self.run_paused_store("codex", 15)

    def test_codex_late_transient_failure(self):
        self.run_paused_store("codex", None)


# ═════════════════════════════ 2. 로그 증분 읽기 ═════════════════════════════

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
EARLY = T0 - timedelta(days=1)


def full_parse(since):
    """바뀌기 전 ``parse_usage_entries`` 그대로 — 파일을 매번 처음부터 읽는다. 시험의 판정자."""
    entries, seen = [], {}
    for path in cp._iter_log_files():
        try:
            if datetime.fromtimestamp(os.path.getmtime(path), tz=UTC) < since:
                continue
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(obj, dict):
                        continue
                    msg = obj.get("message")
                    if msg is None:
                        msg = {}
                    if not isinstance(msg, dict):
                        continue
                    usage = msg.get("usage")
                    if usage is None:
                        usage = obj.get("usage")
                    if not isinstance(usage, dict) or not usage:
                        continue
                    ts_raw = obj.get("timestamp")
                    if not isinstance(ts_raw, str) or not ts_raw:
                        continue
                    try:
                        ts = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
                    except ValueError:
                        continue
                    if ts.tzinfo is None:
                        continue
                    if ts < since:
                        continue
                    weighed = cp._weigh_usage(usage)
                    if weighed is None:
                        continue
                    total, noncache = weighed
                    if total <= 0:
                        continue
                    model = msg.get("model")
                    if model is None:
                        model = ""
                    if not isinstance(model, str):
                        continue
                    entry = (ts, total, model.lower(), noncache)
                    mid, rid = msg.get("id"), obj.get("requestId")
                    if not all(x is None or isinstance(x, str) for x in (mid, rid)):
                        continue
                    key = (mid, rid)
                    if key == (None, None):
                        entries.append(entry)
                        continue
                    idx = seen.get(key)
                    if idx is None:
                        seen[key] = len(entries)
                        entries.append(entry)
                    else:
                        prev = entries[idx]
                        if (total, ts) > (prev[1], prev[0]):
                            entries[idx] = entry
        except OSError:
            continue
    entries.sort(key=lambda e: e[0])
    return entries


def record(seconds, out, mid="m1", rid="r1", model="claude-opus-5", text=None):
    """T0 + seconds 의 assistant 줄 하나 — 모양은 usage_record() 가 정한다. 가중 합은 out × 5."""
    return usage_record(timestamp=T0 + timedelta(seconds=seconds), message_id=mid, request_id=rid,
                        model=model, output_tokens=out, content=text)


def line_of(obj):
    return json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n"


class _Corpus(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        patch = mock.patch.object(cp, "LOG_DIRS", [temp.name])
        patch.start()
        self.addCleanup(patch.stop)

    def path(self, name):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def write_bytes(self, name, data):
        self.path(name).write_bytes(data)

    def append_bytes(self, name, data):
        with open(self.path(name), "ab") as f:
            f.write(data)

    def write(self, name, *records):
        self.write_bytes(name, b"".join(line_of(r) for r in records))

    def append(self, name, *records):
        self.append_bytes(name, b"".join(line_of(r) for r in records))

    def check(self, since=EARLY):
        got = cp.parse_usage_entries(since)
        self.assertEqual(got, full_parse(since))
        return got

    def totals(self, rows):
        return [row[1] for row in rows]


class IncrementalEquivalenceTests(_Corpus):
    """NOT A GATE / 회귀 방지: 바뀌기 전 코드에서도 초록. 증분 구현이 전체 파싱과 갈리는 것을 잡는다."""

    def test_appends_new_files_and_subagents(self):
        self.write("p/a.jsonl", record(0, 1, "a", "1"), record(5, 2, "b", "2"))
        self.assertEqual(self.totals(self.check()), [5.0, 10.0])
        self.append("p/a.jsonl", record(10, 3, "c", "3"))
        self.assertEqual(self.totals(self.check()), [5.0, 10.0, 15.0])
        self.write("p/s/subagents/x.jsonl", record(3, 4, "d", "4"))
        self.assertEqual(self.totals(self.check()), [5.0, 20.0, 10.0, 15.0])
        self.append("p/a.jsonl", record(15, 0, "e", "5"), record(20, 6, None, None),
                    record(20, 6, None, None))
        self.assertEqual(len(self.check()), 6)          # 0 토큰 줄은 빠지고 키 없는 줄은 둘 다 센다

    def test_streaming_duplicates_across_passes_keep_the_largest(self):
        """[5, 200, 50]: 먼저 온 것(5)·나중 것(50)·새로 붙은 조각 안의 최대(50)가 모두 200 과 다르다."""
        self.write("a.jsonl", record(0, 1))
        self.assertEqual(self.totals(self.check()), [5.0])
        self.append("a.jsonl", record(1, 40))
        self.assertEqual(self.totals(self.check()), [200.0])
        self.append("a.jsonl", record(2, 10))
        self.assertEqual(self.totals(self.check()), [200.0])

    def test_the_same_key_in_two_files_is_one_request(self):
        self.write("a.jsonl", record(0, 10), record(1, 1, "b", "2"))
        self.write("b.jsonl", record(2, 40))
        self.assertEqual(self.totals(self.check()), [5.0, 200.0])
        self.append("a.jsonl", record(3, 80))
        self.assertEqual(self.totals(self.check()), [5.0, 400.0])

    def test_equal_totals_the_later_timestamp_wins_across_passes(self):
        self.write("a.jsonl", record(0, 7, model="claude-early"))
        self.check()
        self.append("a.jsonl", record(9, 7, model="claude-late"))
        self.assertEqual(self.check()[0][2], "claude-late")
        self.append("a.jsonl", record(4, 7, model="claude-middle"))
        self.assertEqual(self.check()[0][2], "claude-late")
        self.append("a.jsonl", record(9, 7, model="claude-same-time"))     # 완전 동률 → 먼저 온 줄
        self.assertEqual(self.check()[0][2], "claude-late")

    def test_since_moving_forward_past_the_winning_row_keeps_the_later_smaller_one(self):
        """불변식 3: 창 밖 줄이 키를 선점하면 안 된다. (t=0, 500) 이 빠지면 (t=100, 50) 이 남는다."""
        self.write("a.jsonl", record(0, 100), record(100, 10), record(200, 3, "old", "o"))
        self.assertEqual(self.totals(self.check()), [500.0, 15.0])
        self.assertEqual(self.totals(self.check(T0 + timedelta(seconds=50))), [50.0, 15.0])
        self.assertEqual(self.totals(self.check(T0 + timedelta(seconds=150))), [15.0])
        self.assertEqual(self.check(T0 + timedelta(seconds=300)), [])

    def test_since_moving_backwards_brings_the_old_rows_back(self):
        self.write("a.jsonl", record(0, 1, "a", "1"), record(100, 2, "b", "2"))
        self.assertEqual(self.totals(self.check(T0 + timedelta(seconds=50))), [10.0])
        self.assertEqual(self.totals(self.check(EARLY)), [5.0, 10.0])

    def test_a_trailing_partial_line_is_counted_once_when_completed(self):
        whole = line_of(record(5, 9, "b", "2"))
        self.write("a.jsonl", record(0, 1, "a", "1"))
        self.check()
        self.append_bytes("a.jsonl", whole[:25])
        self.assertEqual(self.totals(self.check()), [5.0])
        self.append_bytes("a.jsonl", whole[25:])
        self.assertEqual(self.totals(self.check()), [5.0, 45.0])
        self.assertEqual(self.totals(self.check()), [5.0, 45.0])

    def test_complete_json_without_a_newline_counts_like_a_full_parse(self):
        whole = line_of(record(5, 9, None, None))
        self.write_bytes("a.jsonl", whole[:-1])            # 줄바꿈만 아직 없다
        self.assertEqual(self.totals(self.check()), [45.0])
        self.assertEqual(self.totals(self.check()), [45.0])
        self.append_bytes("a.jsonl", b"\n")               # 같은 줄이 완성됨 — 두 번 세면 안 된다
        self.assertEqual(self.totals(self.check()), [45.0])
        self.append_bytes("a.jsonl", line_of(record(6, 2, None, None))[:-1])
        self.assertEqual(self.totals(self.check()), [45.0, 10.0])

    def test_a_tail_split_inside_a_multibyte_character(self):
        whole = line_of(record(5, 9, "b", "2", text="한글 토큰"))
        cut = whole.index("한".encode("utf-8")) + 1
        self.write("a.jsonl", record(0, 1, "a", "1"))
        self.check()
        self.append_bytes("a.jsonl", whole[:cut])
        self.assertEqual(self.totals(self.check()), [5.0])
        self.append_bytes("a.jsonl", whole[cut:])
        self.assertEqual(self.totals(self.check()), [5.0, 45.0])

    def test_line_endings_and_odd_bytes_split_like_text_mode(self):
        """CRLF · 홀로 선 CR · 문자열 안의 U+2028(splitlines 는 여기서 자른다) · 깨진 UTF-8."""
        a = line_of(record(0, 1, "a", "1"))[:-1]
        b = line_of(record(1, 2, "b", "2"))[:-1]
        c = line_of(record(2, 3, "c", "3", text="x\u2028y\u0085z"))[:-1]
        d = line_of(record(3, 4, "d", "4", text="ok")).replace(b"ok", b"o\xff\xfek")
        self.write_bytes("a.jsonl", a + b"\r\n" + b + b"\r" + c + b"\n\n" + d)
        self.assertEqual(self.totals(self.check()), [5.0, 10.0, 15.0, 20.0])
        self.append_bytes("a.jsonl", line_of(record(4, 5, "e", "5"))[:-1] + b"\r")
        self.assertEqual(self.totals(self.check()), [5.0, 10.0, 15.0, 20.0, 25.0])
        self.append_bytes("a.jsonl", b"\n" + line_of(record(5, 6, "f", "6")))
        self.assertEqual(len(self.check()), 6)

    def test_a_truncated_file_is_read_again(self):
        self.write("a.jsonl", record(0, 1, "a", "1"), record(1, 2, "b", "2"))
        self.check()
        self.write("a.jsonl", record(2, 3, "c", "3"))
        self.assertEqual(self.totals(self.check()), [15.0])

    def _bump_mtime(self, name, previous):
        os.utime(self.path(name), ns=(previous.st_atime_ns, previous.st_mtime_ns + 1_000_000_000))

    def test_a_same_size_rewrite_is_read_again(self):
        """앞 줄만 바뀌고 마지막 줄(읽은 자리 앞 바이트)은 그대로다. Rival: 크기가 같으니 그대로 둠 /
        커지지 않았는데도 읽은 자리부터 이어 읽음."""
        self.write("a.jsonl", record(0, 1, "a", "1"), record(1, 3, "b", "2"))
        self.check()
        before = os.stat(self.path("a.jsonl"))
        self.write("a.jsonl", record(0, 2, "a", "1"), record(1, 3, "b", "2"))
        self.assertEqual(os.stat(self.path("a.jsonl")).st_size, before.st_size)
        self._bump_mtime("a.jsonl", before)
        self.assertEqual(self.totals(self.check()), [10.0, 15.0])

    def test_a_rewrite_in_place_that_grew_is_read_again(self):
        """같은 파일 객체, 크기는 커졌지만 앞부분이 다르다. Rival: 커졌으니 뒤만 읽음.

        ``text`` 는 줄 끝에 실린다: usage_record() 의 줄은 0 인 캐시 필드로 끝나 값이 달라도 마지막 64바이트가
        같으므로, 그대로 두면 감지하지 않는다고 적어 둔 경우(읽은 자리 앞이 같은 채 커짐)가 된다."""
        self.write("a.jsonl", record(0, 1, "a", "1", text="v1"))
        self.check()
        self.write("a.jsonl", record(1, 2, "b", "2", text="v2"), record(2, 3, "c", "3"))
        self.assertEqual(self.totals(self.check()), [10.0, 15.0])

    def test_a_replaced_file_with_the_same_size_and_mtime_is_read_again(self):
        """원자적 교체(새 파일 객체). Rival: 크기·mtime 만 비교."""
        self.write("a.jsonl", record(0, 1, "a", "1"))
        self.check()
        before = os.stat(self.path("a.jsonl"))
        self.write("new.tmp", record(0, 2, "a", "1"))
        os.utime(self.path("new.tmp"), ns=(before.st_atime_ns, before.st_mtime_ns))
        os.replace(self.path("new.tmp"), self.path("a.jsonl"))
        after = os.stat(self.path("a.jsonl"))
        self.assertEqual((after.st_size, after.st_mtime_ns), (before.st_size, before.st_mtime_ns))
        self.assertEqual(self.totals(self.check()), [10.0])

    def test_a_deleted_file_drops_out(self):
        self.write("a.jsonl", record(0, 1, "a", "1"))
        self.write("b.jsonl", record(1, 2, "b", "2"))
        self.check()
        os.remove(self.path("a.jsonl"))
        self.assertEqual(self.totals(self.check()), [10.0])

    def test_a_file_that_falls_out_of_the_window_and_returns(self):
        self.write("a.jsonl", record(0, 1, "a", "1"))
        self.check()
        old = (EARLY - timedelta(days=1)).timestamp()
        os.utime(self.path("a.jsonl"), (old, old))
        self.assertEqual(self.check(), [])
        os.utime(self.path("a.jsonl"), None)
        self.assertEqual(self.totals(self.check()), [5.0])

    def test_callers_cannot_disturb_the_next_pass(self):
        self.write("a.jsonl", record(0, 1, "a", "1"))
        self.check().clear()
        self.assertEqual(self.totals(self.check()), [5.0])


class NoRereadTests(_Corpus):
    """바뀌지 않은 줄은 다시 해석하지 않는다. 수정 전에 빨갛다."""

    def decodes(self, since=EARLY):
        real = json.loads
        calls = []
        with mock.patch.object(cp.json, "loads",
                               side_effect=lambda *a, **k: calls.append(1) or real(*a, **k)):
            rows = cp.parse_usage_entries(since)
        return len(calls), rows

    def test_an_unchanged_corpus_is_not_decoded_again(self):
        self.write("a.jsonl", record(0, 1, "a", "1"), record(1, 2, "b", "2"))
        self.write("p/b.jsonl", record(2, 3, "c", "3"))
        first, rows = self.decodes()
        self.assertEqual(first, 3)
        again, rows_again = self.decodes()
        self.assertEqual(again, 0, "an unchanged corpus was decoded again")
        self.assertEqual(rows_again, rows)

    def test_only_the_appended_line_is_decoded(self):
        self.write("a.jsonl", *[record(i, 1, "m%d" % i, "r") for i in range(20)])
        self.decodes()
        self.append("a.jsonl", record(30, 1, "z", "r"))
        calls, rows = self.decodes()
        self.assertEqual(calls, 1, "old lines were decoded again after an append")
        self.assertEqual(len(rows), 21)

    def test_a_moving_window_does_not_decode_again(self):
        self.write("a.jsonl", record(0, 1, "a", "1"), record(100, 2, "b", "2"))
        self.decodes()
        calls, rows = self.decodes(T0 + timedelta(seconds=50))
        self.assertEqual(calls, 0, "moving the window forward decoded the files again")
        self.assertEqual(self.totals(rows), [10.0])


def make_unreadable(testcase, path):
    """path 를 정말로 못 열게 한다 → 풀어 주는 함수. Windows 는 공유 모드 0, 그 밖은 권한 0."""
    held = []
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.restype = wintypes.HANDLE
        kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.CreateFileW(str(path), 0x80000000, 0, None, 3, 0x80, None)
        testcase.assertNotEqual(handle, wintypes.HANDLE(-1).value, ctypes.get_last_error())
        held.append(lambda: kernel.CloseHandle(handle))
    else:
        mode = os.stat(path).st_mode
        os.chmod(path, 0)
        held.append(lambda: os.chmod(path, mode))

    def release():
        while held:
            held.pop()()

    testcase.addCleanup(release)
    try:
        open(path, "rb").close()
    except OSError:
        return release
    release()
    testcase.skipTest("이 계정은 잠근 파일도 연다(root) — 못 여는 파일을 만들 수 없다")


class UnreadableFileTests(_Corpus):
    """전체 파싱은 못 여는 파일을 건너뛴다. 바뀌지 않아 캐시에 있는 파일도 같아야 한다."""

    def test_a_cached_file_that_cannot_be_opened_drops_out_until_it_can(self):
        self.write("a.jsonl", record(0, 1, "a", "1"))
        self.write("b.jsonl", record(1, 2, "b", "2"))
        self.assertEqual(self.totals(self.check()), [5.0, 10.0])
        release = make_unreadable(self, self.path("a.jsonl"))
        self.assertEqual(self.totals(self.check()), [10.0])
        release()
        self.assertEqual(self.totals(self.check()), [5.0, 10.0])


def cr_line(obj):
    return line_of(obj)[:-1] + b"\r"


class CarriageReturnTests(_Corpus):
    """텍스트 모드는 홀로 선 "\r" 에서도 줄을 나눈다 — 증분 읽기도 거기까지를 읽은 것으로 친다."""

    decodes = NoRereadTests.decodes

    def test_an_append_to_a_cr_only_log_does_not_decode_the_old_lines(self):
        """마지막 바이트의 "\r" 은 뒤에 "\n" 이 올 수 있어 아직 읽지 않은 줄로 둔다. 그래서 1줄을 덧붙인
        뒤의 해석은 2번이다(남겨 둔 마지막 줄 + 새 줄). 1b57537 은 11번(파일 전체)이었다."""
        self.write_bytes("a.jsonl", b"".join(cr_line(record(i, 1, "m%d" % i, "r")) for i in range(10)))
        self.assertEqual(self.decodes()[0], 10)
        self.append_bytes("a.jsonl", cr_line(record(30, 2, "z", "r")))
        calls, rows = self.decodes()
        self.assertEqual(calls, 2, "a CR-only log was decoded again from the start")
        self.assertEqual(rows, full_parse(EARLY))
        self.assertEqual(self.totals(rows), [5.0] * 10 + [10.0])

    def test_a_crlf_cut_between_two_appends(self):
        """NOT A GATE. "\r" 까지 쓰이고 "\n" 이 다음에 오는 경우 — 줄이 둘로 세어지거나 사라지면 안 된다."""
        first, second, third = (line_of(record(i, i + 1, "m%d" % i, "r"))[:-1] for i in range(3))
        self.write_bytes("a.jsonl", first + b"\r")
        self.assertEqual(self.totals(self.check()), [5.0])
        self.append_bytes("a.jsonl", b"\n" + second + b"\r")
        self.assertEqual(self.totals(self.check()), [5.0, 10.0])
        self.append_bytes("a.jsonl", b"\n" + third + b"\r\n")
        self.assertEqual(self.totals(self.check()), [5.0, 10.0, 15.0])
        self.assertEqual(self.totals(self.check()), [5.0, 10.0, 15.0])


class CompactRowTests(_Corpus):
    """캐시를 작게 담는 표현(#44 메모리)이 값을 바꾸지 않는다. NOT A GATE — 1b57537 에서도 초록."""

    def row(self, seconds, mid, rid, out, tz=UTC, cache_read=0):
        at = T0 + timedelta(seconds=seconds, microseconds=123457)
        return usage_record(timestamp=at.astimezone(tz), message_id=mid, request_id=rid,
                            output_tokens=out, cache_read_input_tokens=cache_read)

    def test_each_row_keeps_its_own_utc_offset(self):
        kst = timezone(timedelta(hours=9))

        def stamps(rows):
            return [row[0].isoformat() for row in rows]    # == 는 순간값만 봐서 시간대를 못 가린다

        self.write("a.jsonl", self.row(0, "m1", "r1", 1), self.row(1, "m2", "r2", 2, kst, cache_read=3))
        self.assertEqual(stamps(self.check()), stamps(full_parse(EARLY)))
        self.append("a.jsonl", self.row(2, "m3", "r3", 3, kst), self.row(3, "m4", "r4", 4))
        self.assertEqual(stamps(self.check()), stamps(full_parse(EARLY)))

    def test_ids_that_only_look_alike_stay_apart(self):
        self.write("a.jsonl",
                   self.row(0, None, "r", 1), self.row(1, "", "r", 2),
                   self.row(2, "a\0b", "c", 3), self.row(3, "a", "b\0c", 4))
        self.assertEqual(self.totals(self.check()), [5.0, 10.0, 15.0, 20.0])


class CacheBoundTests(_Corpus):
    """캐시는 창 안의 줄만 들고 있다(구현 검사 — 내부 이름에 기댄다)."""

    def held(self):
        return sum(len(f.rows) for f in cp._usage_log_cache.values())

    def test_rows_and_files_outside_the_window_are_dropped(self):
        self.write("a.jsonl", record(0, 1, "a", "1"), record(100, 2, "b", "2"))
        self.write("b.jsonl", record(1, 3, "c", "3"))
        cp.parse_usage_entries(EARLY)
        self.assertEqual(self.held(), 3)
        cp.parse_usage_entries(T0 + timedelta(seconds=50))
        self.assertEqual(self.held(), 1)
        os.remove(self.path("a.jsonl"))
        cp.parse_usage_entries(T0 + timedelta(seconds=50))
        self.assertEqual(sorted(os.path.basename(p) for p in cp._usage_log_cache), ["b.jsonl"])


if __name__ == "__main__":
    unittest.main()
