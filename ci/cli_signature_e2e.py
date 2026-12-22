#!/usr/bin/env python3
"""세 제공자의 **실제 공식 최신 배포**를 CLI 가 없는 홈에 앱으로 깔아 본다 — 받기·서명·실행·상태 표시 (TOK-122).

    python3 ci/cli_signature_e2e.py                                         (실기기 job — 저장소의 소스)
    python3 ci/cli_signature_e2e.py dist/ClaudePet.app/Contents/MacOS/ClaudePet   (번들 job — 빌드한 앱)

앱의 설치 코드 그대로다(`--cli-signature-probe`, claude_pet.cli_signature_probe_main): 공식 매니페스트 → 받기 →
해시 → 한 엔트리 꺼내기 → cli_signature_ok → 앱 전용 bin. 홈은 임시 폴더이고 끝나면 지운다. 이 기기의 CLI 는
없는 것으로 친다 — 이미 깔린 CLI 가 "연결됨"으로 보이는 것은 앱의 설치 경로를 하나도 확인해 주지 않는다.
깐 것은 `--version` 으로만 실행하고(로그인하지 않는다), 앱이 그것을 찾아 설정 줄을 "설치 안 됨"에서 "로그인 필요"로
바꾸는지 본다. macOS 에서는 다른 아키텍처의 파일도 받아 서명만 본다.

왜 매번 진짜를 받는가: 제공사가 서명 팀이나 묶음의 모양을 바꾸면 사용자보다 CI 가 먼저 빨개져야 한다.
왜 글자 인코딩을 따지는가: 배포된 macOS 앱의 파이썬은 기본 인코딩이 US-ASCII 다. v1.4.1 까지 그 앱에서만 codesign
출력을 읽다 죽어 모든 설치가 "서명 불일치"로 끝났고, UTF-8 터미널에서 도는 확인은 그것을 볼 수 없었다. 그래서
소스로 돌 때도 자식 파이썬을 그 조건으로 띄우고, 그 조건이 아니면 실패로 친다.

네트워크 실패는 한 번 더 해 보고, 그래도 안 되면 이유를 찍고 **실패한다**(건너뛰지 않는다).
"""
import json
import locale
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FLAG = "--cli-signature-probe"
PROVIDERS = ("claude", "codex", "gemini")
TIMEOUT = 480
RETRY_WAIT = 15


def verdict(report):
    """프로브의 보고 → 문제 목록(없으면 통과)."""
    problems = []
    rows = report.get("results") or []
    for p in PROVIDERS:
        if not any(r.get("provider") == p and r.get("native") for r in rows):
            problems.append("%s: nothing was checked" % p)
    for r in rows:
        name = "%s (%s)" % (r.get("provider"), r.get("machine"))
        if not r.get("ok"):
            problems.append("%s: install refused — %s [%s]" % (name, r.get("kind"), r.get("detail")))
        elif not r.get("others_refused"):
            problems.append("%s: the check also accepts it as another vendor's file" % name)
        elif r.get("native"):
            if r.get("row_before") != ["ai_not_installed", "ai_btn_install"]:
                problems.append("%s: with no CLI the row says %s" % (name, r.get("row_before")))
            if not r.get("ran"):
                problems.append("%s: the installed CLI did not run (%s)" % (name, r.get("run_detail")))
            if not r.get("found"):
                problems.append("%s: the app does not find what it installed" % name)
            # 로그인 정보가 보이는 Gemini(Windows 자격 증명 관리자)는 읽기 전까지 "확인 중"이 맞다(TOK-61).
            want = ["ai_verifying", None] if r.get("signin_data") else ["ai_need_login", "ai_btn_login"]
            if r.get("row_after") != want:
                problems.append("%s: after installing, the row says %s, not %s" % (name, r.get("row_after"), want))
    return problems


def child_env(source):
    """앱이 Finder 에서 뜰 때처럼 로캘 변수를 뺀 환경. 소스로 돌 때(macOS)는 기본 인코딩을 번들과 같은 ASCII 로."""
    env = {k: v for k, v in os.environ.items()
           if k != "LANG" and not k.startswith("LC_") and k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
    if source and sys.platform != "win32":
        env.update(LC_ALL="C", PYTHONCOERCECLOCALE="0", PYTHONUTF8="0")
    return env


def ask(exe):
    """프로브를 한 번 돌린다 → 보고 dict 또는 None."""
    with tempfile.TemporaryDirectory(prefix="cp-cli-sign-", ignore_cleanup_errors=True) as tmp:
        tmp = os.path.realpath(tmp)
        out = os.path.join(tmp, "report.json")
        head = [exe] if exe else [sys.executable, os.path.abspath(__file__)]
        try:
            r = subprocess.run(head + [FLAG, out, "--into", tmp], env=child_env(exe is None),
                               stdin=subprocess.DEVNULL, timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            print("the probe did not answer within %d s" % TIMEOUT)
            return None
        try:
            with open(out, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError) as e:
            print("the probe wrote no report (exit code %s, %s)" % (r.returncode, type(e).__name__))
            return None


def core():
    sys.path.insert(0, ROOT)
    try:
        import claude_pet as cp
    except ImportError:
        from windows.win_core import import_core
        cp = import_core()
    return cp


def main(argv):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    if "--gemini-cred-probe" in argv:                # Windows: 앱이 진입 스크립트를 이 인자로 다시 띄운다
        return core().gemini_cred_probe_main()
    if FLAG in argv:                                 # 우리가 다시 띄운 자식 — 앱의 코드를 부르고 끝난다
        return core().cli_signature_probe_main(argv)
    if len(argv) > 2:
        print(__doc__)
        return 2
    exe = os.path.abspath(argv[1]) if len(argv) == 2 else None
    report = ask(exe)
    if report is not None and any(r.get("kind") == "network" for r in report.get("results") or []):
        print("a download failed (network) — trying once more in %d s" % RETRY_WAIT)
        time.sleep(RETRY_WAIT)
        report = ask(exe)
    if report is None:
        print("CLI signatures: FAILED")
        return 1
    print("asked: %s; default text encoding there: %s (here: %s)"
          % ("the built app" if exe else "the source", report.get("encoding"), locale.getpreferredencoding(False)))
    for r in report.get("results") or []:
        print("%-7s %-7s version=%-12s ok=%s kind=%s %s" % (r.get("provider"), r.get("machine"), r.get("version"),
                                                            r.get("ok"), r.get("kind"), r.get("detail")))
        if r.get("native"):
            print("        run: %s (%s); found by the app: %s; row: %s -> %s%s"
                  % (r.get("ran"), r.get("run_detail"), r.get("found"), r.get("row_before"), r.get("row_after"),
                     " (sign-in data on this machine)" if r.get("signin_data") else ""))
    problems = verdict(report)
    if exe is None and sys.platform == "darwin" and "UTF" in str(report.get("encoding")).upper():
        problems.append("the probe ran with a UTF-8 default encoding — that is not how the shipped app runs")
    for p in problems:
        print("FAIL ", p)
    print("CLI signatures:", "FAILED (%d)" % len(problems) if problems else "OK")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
