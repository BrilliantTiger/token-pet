#!/usr/bin/env python3
"""누르면 그 세션으로 — 실제 터미널로 확인하는 e2e (TOK-120). 실기기 job(real-macos / real-windows)이 돌린다.

앱 코드(claude_pet.session_go, build_session_menu)를 그대로 부르고, 이 스크립트가 직접 띄운 시험용 창·탭만 쓴다.
끝나면 그 창·탭을 닫는다. 확인할 수 없는 조건(Orca 없음, GUI 세션 없음, 자동화 거절)은 이유를 찍고 실패한다 —
조용히 건너뛰지 않는다.

macOS (서명된 앱처럼 PATH 를 /usr/bin:/bin:/usr/sbin:/sbin 로 줄인 채):
  orca      orca terminal create 로 시험 터미널 둘 → 첫째 handle 로 session_go → Orca 의 활성 탭이 그 탭인가
  menu      진짜 NSMenu 로 목록을 만들어 둘째 항목을 누른다 → 활성 탭이 둘째 탭인가
  terminal  Terminal.app 창 둘(tty 기록) → 뒤의 창으로 session_go → 맨 앞 창의 tty 가 맞는가
  iterm     iTerm2 가 있으면 같은 방식. 없으면 '미설치'(실패 아님 — 이 기기에 없는 앱은 확인 대상이 아니다)
  terminal·iterm 은 macOS 의 자동화 허락(사람이 한 번 누르는 창)이 있어야 확인된다. 허락이 없으면 FAIL 이 아니라
  '확인 못함'과 그 이유를 크게 찍는다 — 앱이 고르는 탭이 틀리면(맨 앞 창의 tty 가 다르면) 그때는 FAIL 이다.
  orca·menu(연규님이 실제로 쓰는 경로)는 반드시 PASS 여야 한다.
Windows:
  console   conhost 창 둘 → 뒤의 창의 cmd 프로세스 번호로 session_go → 맨 앞 창이 그 콘솔 창인가
"""
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
if sys.platform == "win32":
    sys.path.insert(0, os.path.join(ROOT, "windows"))
    import win_core  # noqa: E402
    cp = win_core.import_core()
else:
    os.environ["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"      # GUI 앱이 받는 PATH
    import claude_pet as cp  # noqa: E402

RESULTS = []


def report(name, ok, how):
    RESULTS.append((name, ok, how))
    print("%-9s %s  %s" % (name, {True: "PASS", False: "FAIL", None: "N/A "}[ok], how), flush=True)


class NoConsent(Exception):
    """macOS 의 자동화 허락이 없다(허락 창이 떠서 기다리거나 -1743 거절) — 이 기기의 사람이 한 번 허락해야 한다."""


def osa(script, timeout=20):
    try:
        r = subprocess.run(["/usr/bin/osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise NoConsent("응답 없음 %d초 — 자동화 허락 창이 떠서 기다리는 중일 수 있다" % timeout)
    if r.returncode != 0:
        if "-1743" in r.stderr:
            raise NoConsent("자동화가 거절됐다(-1743) — 시스템 설정 › 개인정보 보호 및 보안 › 자동화")
        raise RuntimeError("osascript: " + (r.stderr.strip()[-200:] or "exit %d" % r.returncode))
    return r.stdout.strip()


# ── Orca ──────────────────────────────────────────────────────────────────────────────
def orca_json(orca, *args):
    r = subprocess.run([orca, *args, "--json"], capture_output=True, text=True, timeout=30, env=cp.child_env())
    if r.returncode != 0:
        raise RuntimeError("orca %s: exit %d %s" % (args[0:2], r.returncode, (r.stderr or r.stdout).strip()[-200:]))
    return json.loads(r.stdout)


def orca_active_tab(orca, worktree):
    data = orca_json(orca, "terminal", "list", "--worktree", worktree, "--include-visual-layouts")
    text = json.dumps(data)
    tabs = set()

    def walk(o):
        if isinstance(o, dict):
            if o.get("activeTabId"):
                tabs.add(o["activeTabId"])
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(data)
    return tabs, text


def orca_token_pet_worktree(orca):
    """시험 탭을 둘 곳: Orca 에 등록된 이 저장소(token-pet / claude-pet)의 본 작업 폴더. 남의 저장소에는 두지 않는다."""
    rows = orca_json(orca, "worktree", "ps")["result"]["worktrees"]
    mine = [w for w in rows if w.get("repo") in ("token-pet", "claude-pet") and not w.get("isArchived")
            and w.get("hostId", "local") == "local"]
    mine.sort(key=lambda w: (not w.get("isMainWorktree"), w.get("repo") != "token-pet"))
    return ("id:" + mine[0]["worktreeId"]) if mine else None


def check_orca():
    orca = cp.find_orca_cli()
    if not orca:
        report("orca", False, "orca CLI 를 짧은 PATH 와 알려진 자리에서 찾지 못했다 (Orca 가 설치돼 있어야 한다)")
        report("menu", False, "orca 없음 — 목록 경로를 확인할 수 없다")
        return
    made = []
    try:
        worktree = os.environ.get("TP_E2E_ORCA_WORKTREE") or orca_token_pet_worktree(orca)
        if not worktree:
            report("orca", False, "Orca 에 token-pet 저장소의 작업 폴더가 없다 — 시험 탭을 둘 곳이 없다")
            report("menu", False, "orca 시험 탭 없음 — 목록 경로를 확인할 수 없다")
            return
        for n in ("tp-e2e-a", "tp-e2e-b"):
            r = orca_json(orca, "terminal", "create", "--worktree", worktree, "--title", n)
            t = r["result"]["terminal"]
            made.append((t["handle"], t.get("tabId")))
        if not all(tab for _h, tab in made):
            show = [orca_json(orca, "terminal", "show", "--terminal", h)["result"]["terminal"]["tabId"] for h, _t in made]
            made = [(h, tab) for (h, _x), tab in zip(made, show)]
        (ha, ta), (hb, tb) = made
        # 1) 하나 — 앱의 session_go 로 첫째 탭
        orca_json(orca, "terminal", "switch", "--terminal", hb)
        time.sleep(1.0)
        ok = cp.session_go({"handle": ha, "term": "Orca", "tty": None})
        time.sleep(1.5)
        tabs, _ = orca_active_tab(orca, worktree)
        report("orca", bool(ok) and ta in tabs,
               "session_go → %s, 활성 탭이 시험 탭 a %s (orca terminal list --include-visual-layouts 의 activeTabId)"
               % (ok, "맞음" if ta in tabs else "아님"))
        # 2) 목록 — 진짜 NSMenu 의 둘째 항목을 누른다
        check_menu(orca, worktree, [{"sid": "a", "state": "wait", "since": time.monotonic(), "folder": "a",
                                     "handle": ha, "term": "Orca", "tty": None},
                                    {"sid": "b", "state": "done", "since": time.monotonic(), "folder": "b",
                                     "handle": hb, "term": "Orca", "tty": None}], tb)
    except Exception as e:
        report("orca", False, "%s: %s" % (type(e).__name__, str(e)[:300]))
    finally:
        for h, _t in made:
            subprocess.run([orca, "terminal", "close", "--terminal", h], capture_output=True, timeout=30,
                           env=cp.child_env())


def check_menu(orca, worktree, rows, want_tab):
    try:
        from AppKit import NSApplication
        from Foundation import NSObject
    except ImportError as e:
        report("menu", False, "pyobjc 를 불러오지 못했다 (%s)" % e)
        return
    NSApplication.sharedApplication()
    went = []

    class Picker(NSObject):
        def sessionPick_(self, sender):              # 앱의 Handler.sessionPick_ → session_pick_row 와 같은 일
            went.append(cp.session_go(rows[int(sender.tag())]))
    target = Picker.alloc().init()
    m = cp.build_session_menu(rows, target, time.monotonic())
    m.performActionForItemAtIndex_(1)
    time.sleep(1.5)
    tabs, _ = orca_active_tab(orca, worktree)
    report("menu", went == [True] and want_tab in tabs,
           "NSMenu performActionForItemAtIndex_(1) → session_go %s, 활성 탭이 시험 탭 b %s"
           % (went, "맞음" if want_tab in tabs else "아님"))


# ── Terminal.app / iTerm2 ────────────────────────────────────────────────────────────
def check_terminal():
    tid = 'application id "com.apple.Terminal"'
    ttys = []
    try:
        for _ in range(2):
            ttys.append(osa('tell %s\n set t to do script ""\n delay 0.5\n return tty of t\nend tell' % tid))
        time.sleep(0.5)
        target = ttys[0]                              # 둘째 창이 앞에 있다 — 뒤의 첫째 창으로 간다
        ok = cp.session_go({"handle": None, "term": "Apple_Terminal", "tty": os.path.basename(target)})
        time.sleep(1.0)
        front = osa('tell %s to return tty of selected tab of front window' % tid)
        report("terminal", bool(ok) and front == target,
               "session_go → %s, 맨 앞 창의 tty 가 시험 창 1 의 것 %s" % (ok, "맞음" if front == target else "아님"))
    except NoConsent as e:
        report("terminal", None, "확인 못함 — %s. 이 기기에서 한 번 허락하면 다음 실행부터 확인된다" % e)
    except Exception as e:
        report("terminal", False, "%s: %s" % (type(e).__name__, str(e)[:300]))
    finally:
        for t in ttys:
            try:
                osa('tell %s\n repeat with w in windows\n if tty of selected tab of w is "%s" then close w\n'
                    ' end repeat\nend tell' % (tid, t))
            except Exception:
                pass


def check_iterm():
    if not any(os.path.isdir(p) for p in ("/Applications/iTerm.app", os.path.expanduser("~/Applications/iTerm.app"))):
        report("iterm", None, "미설치")
        return
    iid = 'application id "com.googlecode.iterm2"'
    ttys = []
    try:
        for _ in range(2):
            ttys.append(osa('tell %s\n set w to (create window with default profile)\n delay 0.5\n'
                            ' return tty of current session of w\nend tell' % iid))
        target = ttys[0]
        ok = cp.session_go({"handle": None, "term": "iTerm.app", "tty": os.path.basename(target)})
        time.sleep(1.0)
        front = osa('tell %s to return tty of current session of current window' % iid)
        report("iterm", bool(ok) and front == target,
               "session_go → %s, 맨 앞 창의 tty 가 시험 창 1 의 것 %s" % (ok, "맞음" if front == target else "아님"))
    except NoConsent as e:
        report("iterm", None, "확인 못함 — %s. 이 기기에서 한 번 허락하면 다음 실행부터 확인된다" % e)
    except Exception as e:
        report("iterm", False, "%s: %s" % (type(e).__name__, str(e)[:300]))
    finally:
        for t in ttys:
            try:
                osa('tell %s\n repeat with w in windows\n if tty of current session of w is "%s" then close w\n'
                    ' end repeat\nend tell' % (iid, t))
            except Exception:
                pass


# ── Windows ──────────────────────────────────────────────────────────────────────────
def windows_desktop_locked():
    """잠긴 화면(또는 입력 데스크톱이 없는 세션)에서는 Windows 가 어떤 창도 앞으로 보내지 않는다 → 이유 또는 None."""
    import ctypes
    u32 = ctypes.windll.user32
    u32.OpenInputDesktop.restype = ctypes.c_void_p
    h = u32.OpenInputDesktop(0, False, 0x0100)          # DESKTOP_SWITCHDESKTOP
    if not h:
        return "입력 데스크톱을 열 수 없다(화면 잠김 또는 다른 세션)"
    try:
        if not u32.SwitchDesktop(ctypes.c_void_p(h)):
            return "화면이 잠겨 있다(SwitchDesktop 실패)"
    finally:
        u32.CloseDesktop(ctypes.c_void_p(h))
    return None


def check_windows_console():
    import ctypes
    u32 = ctypes.windll.user32
    procs = []
    locked = windows_desktop_locked()
    if locked:
        report("console", None, "확인 못함 — %s. 이 PC 에 로그인한 화면이 풀려 있어야 창을 앞으로 보낼 수 있다" % locked)
        return
    try:
        buf = ctypes.create_unicode_buffer(260)
        ctypes.windll.kernel32.GetSystemDirectoryW(buf, 260)   # 환경 값이 아니라 OS 에게 묻는다
        conhost = os.path.join(buf.value, "conhost.exe")
        cmd = os.path.join(buf.value, "cmd.exe")
        for n in ("a", "b"):
            procs.append(subprocess.Popen([conhost, cmd, "/k", "title tp-e2e-" + n]))
            time.sleep(1.5)
        # conhost 의 자식 cmd 를 찾는다 — session_go 는 Claude Code(여기서는 cmd) 의 번호를 받는다
        out = subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                              "Get-CimInstance Win32_Process -Filter \"ParentProcessId=%d\" | "
                              "Select-Object -ExpandProperty ProcessId" % procs[0].pid],
                             capture_output=True, text=True, timeout=60).stdout.split()
        if not out:
            report("console", False, "시험 콘솔의 cmd 프로세스를 찾지 못했다")
            return
        pid = int(out[0])
        # 앱(GUI, 콘솔 없음)과 같은 조건에서 부른다 — 이 스크립트는 러너의 콘솔을 물고 있어 AttachConsole 이 실패한다.
        code = ("import sys; sys.path[:0] = [%r, %r]; import win_core; cp = win_core.import_core(); "
                "import ctypes; k = ctypes.windll.kernel32; a = k.AttachConsole(%d); print('attach', bool(a), 'hwnd', bool(k.GetConsoleWindow())); k.FreeConsole(); "
                "print('RESULT', cp.session_go({'handle': None, 'term': '-', 'tty': 'p%d'}, platform='win32', orca=None))"
                % (ROOT, os.path.join(ROOT, "windows"), pid, pid))
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                           creationflags=0x00000008)          # DETACHED_PROCESS
        ok = "RESULT True" in (r.stdout or "")
        if not ok:
            print("      | " + ((r.stdout or "") + (r.stderr or ""))[-600:].replace("\n", "\n      | "))
        time.sleep(1.0)
        fg = u32.GetForegroundWindow()
        buf = ctypes.create_unicode_buffer(256)
        u32.GetWindowTextW(fg, buf, 256)
        report("console", bool(ok) and "tp-e2e-a" in buf.value,
               "session_go → %s, 맨 앞 창 제목에 tp-e2e-a %s (GetForegroundWindow)"
               % (ok, "있음" if "tp-e2e-a" in buf.value else "없음"))
    except Exception as e:
        report("console", False, "%s: %s" % (type(e).__name__, str(e)[:300]))
    finally:
        for p in procs:
            subprocess.run(["taskkill.exe", "/PID", str(p.pid), "/T", "/F"], capture_output=True)


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    if sys.platform == "darwin":
        check_orca()
        check_terminal()
        check_iterm()
    elif sys.platform == "win32":
        check_windows_console()
    else:
        print("FAIL  이 e2e 는 macOS·Windows 실기기에서만 돈다")
        return 1
    failed = [n for n, ok, _h in RESULTS if ok is False]
    print("session jump e2e: %s" % ("FAILED " + ", ".join(failed) if failed else "OK"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
