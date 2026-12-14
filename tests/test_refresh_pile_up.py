"""#44: 사용량 새로고침 워커가 쌓이지 않고, Claude Code 로그를 증분으로 읽는가.

두 갈래다.

1. **워커는 한 번에 하나.** 30초 타이머보다 느린 워커가 있으면 예전에는 틱마다 새 스레드가 뜨고
   세대가 올라가 결과가 계속 버려졌다. macOS ``refresh_`` 와 Windows ``PetWindow.refresh`` 를
   **소스에서 그대로 꺼내**, 막히는 가짜 ``compute_usage`` 와 함께 돌린다.
2. **``parse_usage_entries`` 증분 읽기.** 결과는 매번 전체 파싱(``full_parse`` — 바뀌기 전 알고리즘을
   그대로 옮긴 독립 판정자)과 같아야 하고, 바뀌지 않은 줄은 다시 해석하지 않아야 한다.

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

    def make(self):
        state = {"oauth": None, "codex": None, "gemini": None, "stats": None, "override": None,
                 "update": None, "refresh_generation": 0, "repaint": False}
        gui = _function(ast.parse(CORE_SRC.read_text(encoding="utf-8")).body, "run_gui")
        node = _function(list(ast.walk(gui)), "refresh_")
        scope = dict(vars(cp))
        scope.update({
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
        })
        refresh_ = _exec_function(node, CORE_SRC, scope)
        self.state = state
        self.refresh = lambda: refresh_(None, None)
        self.applied = lambda: (state["stats"] or {}).get("entries")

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

    def make(self):
        window = SimpleNamespace(
            _refresh_lock=threading.Lock(), _refresh_gen=0, _pending=None,
            state={"update": ("9.9.9", "unused")},       # 업데이트 확인 갈래는 타지 않는다
            _recovery_step=lambda *a, **k: None, _reap_installer=lambda: None,
            _run_update_check=lambda: None)
        tree = ast.parse(PORT_SRC.read_text(encoding="utf-8"))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "PetWindow")
        node = _function(cls.body, "refresh")
        core = _CoreProxy(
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
        scope = {"cp": core, "threading": threading, "sys": sys, "time": time,
                 "datetime": datetime, "timedelta": timedelta, "timezone": timezone,
                 "find_codex_cli": lambda: None}
        refresh = _exec_function(node, PORT_SRC, scope)
        self.window = window
        self.refresh = lambda: refresh(window)
        self.applied = lambda: ((window._pending or {}).get("stats") or {}).get("entries")

        def supersede():          # save_settings 가 하는 일
            with window._refresh_lock:
                window._refresh_gen += 1
                window._pending = None
        self.supersede = supersede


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
    """T0 + seconds 의 assistant 줄 하나(dict). 가중 합은 out × 5."""
    obj = {"type": "assistant",
           "timestamp": (T0 + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z"),
           "requestId": rid,
           "message": {"id": mid, "model": model, "usage": {"input_tokens": 0, "output_tokens": out}}}
    if text is not None:
        obj["message"]["content"] = text
    return obj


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
        """같은 파일 객체, 크기는 커졌지만 앞부분이 다르다. Rival: 커졌으니 뒤만 읽음."""
        self.write("a.jsonl", record(0, 1, "a", "1"))
        self.check()
        self.write("a.jsonl", record(1, 2, "b", "2"), record(2, 3, "c", "3"))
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
