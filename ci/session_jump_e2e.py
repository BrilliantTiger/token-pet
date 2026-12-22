#!/usr/bin/env python3
"""누르면 그 세션으로 — 실제 터미널로 확인하는 e2e (TOK-120). 실기기 job(real-macos / real-windows)이 돌린다.

앱 코드(claude_pet.session_go, build_session_menu)를 그대로 부르고, 이 스크립트가 직접 띄운 시험용 창·탭만 쓴다.
끝나면 그 창·탭을 닫는다. 확인할 수 없는 조건(Orca 없음, GUI 세션 없음, 자동화 거절)은 이유를 찍고 실패한다 —
조용히 건너뛰지 않는다.

macOS (서명된 앱처럼 PATH 를 /usr/bin:/bin:/usr/sbin:/sbin 로 줄인 채):
  orca      orca terminal create 로 시험 터미널 둘 → 첫째 handle 로 session_go → Orca 의 활성 탭이 그 탭인가
  menu      진짜 NSMenu 로 목록을 만들어 둘째 항목을 누른다 → 활성 탭이 둘째 탭인가
  many      (TOK-127) 세션 넷이 함께 떠 있다 — 같은 폴더 둘, 다른 폴더 하나, 그리고 프로필 설정(CLAUDE_CONFIG_DIR)으로 뜬
            진짜 Claude Code 하나. 각 터미널 안에서 앱이 넣는 진짜 훅이 돌고, 받은 값만으로 판(WaitBoard)을 만든다.
            한 실행에서 목록의 줄을 연달아 고른다(나중 것, 첫째, …) → 매번 그 줄의 탭이 활성 탭인가
  desktop   (TOK-127) 데스크톱 앱(Code)의 예약 실행으로 온 줄을 고른다 → Claude.app 이 맨 앞 앱인가
  terminal  Terminal.app 창 둘(tty 기록) → 뒤의 창으로 session_go → 맨 앞 창의 tty 가 맞는가
  iterm     iTerm2 가 있으면 같은 방식. 없으면 '미설치'(실패 아님 — 이 기기에 없는 앱은 확인 대상이 아니다)
  terminal·iterm 은 macOS 의 자동화 허락(사람이 한 번 누르는 창)이 있어야 확인된다. 허락이 없으면 FAIL 이 아니라
  '확인 못함'과 그 이유를 크게 찍는다 — 앱이 고르는 탭이 틀리면(맨 앞 창의 tty 가 다르면) 그때는 FAIL 이다.
  orca·menu(연규님이 실제로 쓰는 경로)는 반드시 PASS 여야 한다.
Windows:
  console   conhost 창 둘 → 뒤의 창의 cmd 프로세스 번호로 session_go → 맨 앞 창이 그 콘솔 창인가

--app <ClaudePet.app> 이면 그 번들의 파이썬과 번들 안의 claude_pet.py 로 다시 띄워 돈다 — 소스가 아니라 빌드된 앱을 본다.
"""
import json
import os
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if "--app" in sys.argv:
    res = os.path.join(os.path.abspath(sys.argv[sys.argv.index("--app") + 1]), "Contents", "Resources")
    lib = os.path.join(res, "lib")
    ver = next(n for n in sorted(os.listdir(lib)) if n.startswith("python3."))
    env = dict(os.environ, TP_E2E_BUNDLE=res, PYTHONHOME=res, PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=os.pathsep.join(
        [res, os.path.join(lib, ver.replace(".", "") + ".zip"), os.path.join(lib, ver),
         os.path.join(lib, ver, "lib-dynload"), os.path.join(lib, ver, "site-packages")]))
    exe = os.path.join(os.path.dirname(res), "MacOS", "python")
    os.execve(exe, [exe, os.path.abspath(__file__)], env)
BUNDLE = os.environ.pop("TP_E2E_BUNDLE", None)
for _k in ("PYTHONHOME", "PYTHONPATH"):
    if BUNDLE:
        os.environ.pop(_k, None)                     # 자식 프로세스에 번들의 파이썬 환경을 넘기지 않는다
if not BUNDLE:
    sys.path.insert(0, ROOT)
if sys.platform == "win32":
    sys.path.insert(0, os.path.join(ROOT, "windows"))
    import win_core  # noqa: E402
    cp = win_core.import_core()
else:
    os.environ["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"      # GUI 앱이 받는 PATH
    import claude_pet as cp  # noqa: E402

if BUNDLE and os.path.realpath(os.path.dirname(cp.__file__)) != os.path.realpath(BUNDLE):
    sys.exit("FAIL  번들이 아닌 claude_pet 을 불러왔다")
print("claude_pet: %s" % ("빌드된 .app 안" if BUNDLE else "소스"), flush=True)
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


def orca_token_pet_worktrees(orca):
    """시험 탭을 둘 곳들: Orca 에 등록된 이 저장소(token-pet / claude-pet)의 작업 폴더. 남의 저장소에는 두지 않는다."""
    rows = orca_json(orca, "worktree", "ps")["result"]["worktrees"]
    mine = [w for w in rows if w.get("repo") in ("token-pet", "claude-pet") and not w.get("isArchived")
            and w.get("hostId", "local") == "local"]
    mine.sort(key=lambda w: (not w.get("isMainWorktree"), w.get("repo") != "token-pet"))
    return ["id:" + w["worktreeId"] for w in mine]


def orca_token_pet_worktree(orca):
    return next(iter(orca_token_pet_worktrees(orca)), None)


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


def pick_row(rows, i):
    """진짜 NSMenu 의 i 번째 줄을 누른다 — 앱의 Handler.sessionPick_ → session_start 와 같은 일 → session_go 의 결과."""
    from AppKit import NSApplication
    from Foundation import NSObject
    NSApplication.sharedApplication()
    went = []
    try:
        cls = pick_row.cls
    except AttributeError:
        class RowPicker(NSObject):
            def sessionPick_(self, sender):
                self.pick(int(sender.tag()))
        cls = pick_row.cls = RowPicker
    target = cls.alloc().init()
    target.pick = lambda n: went.append(cp.session_go(rows[n], locate=cp.wait_session_place,
                                                      unknown=lambda: went.append("unknown")))
    cp.build_session_menu(rows, target, time.monotonic()).performActionForItemAtIndex_(i)
    return went


def check_many():
    orca, claude = cp.find_orca_cli(), cp.find_cli("claude")
    if not (orca and claude):
        report("many", False, "orca %s, claude %s — 둘 다 있어야 한다" % (bool(orca), bool(claude)))
        return
    made, box, sock = [], os.path.realpath(tempfile.mkdtemp(prefix="tp-e2e-")), None
    real_expand = os.path.expanduser
    try:
        wts = os.environ.get("TP_E2E_ORCA_WORKTREES", "").split() or orca_token_pet_worktrees(orca)
        if len(wts) < 2:
            report("many", False, "Orca 에 이 저장소의 작업 폴더가 둘 있어야 다른 폴더의 세션을 확인한다(지금 %d)" % len(wts))
            return
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        # 임시 HOME 과 그 안의 Orca 프로필 — 앱이 '아는 설정 파일 전부'에 훅을 넣는 그 함수로 넣는다. 진짜 설정은 열지 않는다.
        home = os.path.join(box, "home")
        prof = os.path.join(home, "Library", "Application Support", "orca", "claude-profiles", "p1", "home")
        os.makedirs(prof)
        os.makedirs(os.path.join(home, ".claude"))
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        os.path.expanduser = lambda p: home + p[1:] if p == "~" or p.startswith("~/") else real_expand(p)
        try:
            installed = cp.install_wait_hooks(port=port)
        finally:
            os.path.expanduser = real_expand
        if installed != (True, None) or not cp.wait_hooks_installed(os.path.join(prof, "settings.json")):
            report("many", False, "프로필 설정에 훅이 들어가지 않았다 %s" % (installed,))
            return
        hook = cp.wait_hook_command("done", port=port)
        for n, wt in enumerate((wts[0], wts[0], wts[1], wts[0])):
            script = os.path.join(box, "run%d.sh" % n)
            with open(script, "w", encoding="utf-8") as f:
                if n < 3:
                    f.write("printf '{\"session_id\":\"tp-e2e-%d\"}' | /bin/sh -c %s\n" % (n, shlex.quote(hook)))
                else:                                # 진짜 Claude Code — 가짜 서버 주소라 요청은 나가지 않고, 훅만 돈다
                    f.write("cd %s && HOME=%s CLAUDE_CONFIG_DIR=%s ANTHROPIC_API_KEY=e2e-not-a-key "
                            "ANTHROPIC_BASE_URL=http://127.0.0.1:9 CLAUDE_CODE_MAX_RETRIES=0 %s -p hi\n"
                            % tuple(shlex.quote(x) for x in (box, home, prof, claude)))
            t = orca_json(orca, "terminal", "create", "--worktree", wt, "--title", "tp-e2e-many-%d" % n)["result"]["terminal"]
            made.append((t["handle"], t.get("tabId") or orca_json(
                orca, "terminal", "show", "--terminal", t["handle"])["result"]["terminal"]["tabId"], wt))
        time.sleep(3.0)
        for n, (h, _tab, _wt) in enumerate(made):
            orca_json(orca, "terminal", "send", "--terminal", h, "--text",
                      "/bin/sh " + shlex.quote(os.path.join(box, "run%d.sh" % n)), "--enter")
        got, until = {}, time.time() + 60
        while len(got) < 4 and time.time() < until:
            sock.settimeout(max(0.1, until - time.time()))
            try:
                msg = cp.parse_wait_message(sock.recv(512))
            except socket.timeout:
                break
            if msg and msg[0] != "end":
                got.setdefault(msg[2], msg)
        handles = [h for h, _t, _w in made]
        if sorted(got, key=str) != sorted(handles):
            report("many", False, "네 터미널의 이벤트가 모두 와야 한다 — 온 것 %d, 프로필 세션 %s"
                   % (len(set(got) & set(handles)), "옴" if handles[3] in got else "안 옴"))
            return
        board = cp.WaitBoard()
        now = time.monotonic()
        for n, h in enumerate(handles):              # 0, 1, 2, 3 순서로 끝났다
            m = got[h]
            board.note("done", m[1], now - 4 + n, handle=m[2], term=m[3], tty=m[4])
        rows = board.sessions(now, done_on=True, wait_on=True, resolve=lambda sid: "tp-e2e")
        order = [handles.index(r["handle"]) for r in rows]
        ok = order == [3, 2, 1, 0]
        print("      | 줄  끝난 순서  고름의 결과  그 줄의 탭이 활성 탭", flush=True)
        for i in (2, 3, 0, 1, 2, 0):                 # 한 실행에서 연달아 — 첫 이동 뒤의 것들이 핵심이다
            h, tab, wt = made[order[i]]
            went = pick_row(rows, i)
            time.sleep(1.5)
            hit = tab in orca_active_tab(orca, wt)[0]
            ok = ok and went == [True] and hit
            print("      | %d   %d번째%s  %s  %s" % (i + 1, order[i] + 1, "(프로필)" if order[i] == 3 else "", went, hit), flush=True)
        report("many", ok, "세션 넷(같은 폴더·다른 폴더·프로필 설정)이 쌓인 채 여섯 번 연달아 고름")
    except Exception as e:
        report("many", False, "%s: %s" % (type(e).__name__, str(e)[:300]))
    finally:
        for h, _t, _w in made:
            subprocess.run([orca, "terminal", "close", "--terminal", h], capture_output=True, timeout=30,
                           env=cp.child_env())
        if sock:
            sock.close()
        shutil.rmtree(box, ignore_errors=True)


def check_desktop():
    if subprocess.run(["/usr/bin/open", "-Ra", "Claude"], capture_output=True).returncode != 0:
        report("desktop", None, "Claude 데스크톱 앱 미설치")
        return
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind(("127.0.0.1", 0))
        sock.settimeout(10)
        env = dict(cp.child_env(), CLAUDE_CODE_ENTRYPOINT="claude-desktop", CLAUDE_CODE_HOST_SCHEDULED_RUN="1",
                   ORCA_TERMINAL_HANDLE="term_inherited", TERM_PROGRAM="Orca")
        subprocess.run(["/bin/sh", "-c", cp.wait_hook_command("done", port=sock.getsockname()[1])],
                       input=b'{"session_id":"tp-e2e-desktop"}', env=env, timeout=20)
        m = cp.parse_wait_message(sock.recv(512))
        subprocess.run(["/usr/bin/open", "-b", "com.apple.finder"], timeout=20)
        time.sleep(1.0)
        now = time.monotonic()
        rows = [{"sid": "o", "state": "done", "since": now, "folder": "o", "handle": "term_none", "term": "Orca", "tty": None},
                {"sid": m[1], "state": "done", "since": now, "folder": "d", "handle": m[2], "term": m[3], "tty": m[4]}]
        went = pick_row(rows, 1)
        front = ""
        for _ in range(10):
            time.sleep(1.0)
            asn = subprocess.run(["/usr/bin/lsappinfo", "front"], capture_output=True, text=True).stdout.strip()
            front = subprocess.run(["/usr/bin/lsappinfo", "info", "-only", "bundleid", asn],
                                   capture_output=True, text=True).stdout
            if cp.SESSION_DESKTOP_ID in front:
                break
        report("desktop", went == [True] and cp.SESSION_DESKTOP_ID in front and cp.session_is_scheduled(rows[1]),
               "예약 실행의 훅 값 %s → session_go %s, 맨 앞 앱이 Claude.app %s"
               % (m[2:4], went, "맞음" if cp.SESSION_DESKTOP_ID in front else "아님 (%s)" % front.strip()[-80:]))
    except Exception as e:
        report("desktop", False, "%s: %s" % (type(e).__name__, str(e)[:300]))
    finally:
        sock.close()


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
        check_many()
        check_desktop()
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
