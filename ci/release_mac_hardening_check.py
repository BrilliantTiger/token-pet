#!/usr/bin/env python3
"""서명된 앱이 남의 코드를 받아들이지 않는지 확인한다 (TOK-85). 소스가 아니라 **올릴 산출물**에게 묻는다.

    python3 ci/release_mac_hardening_check.py release/ClaudePet.zip release/ClaudePet-universal.zip

릴리스 워크플로의 mac 잡이 디스크 이미지를 만든 뒤, 올리기 전에 부른다. zip 마다 임시 폴더에 풀어 그 안의
ClaudePet.app 을 본다:

  1. Contents/MacOS 의 실행 파일마다, 서명에 든 권한(entitlements)이 저장소의 entitlements.plist 와 같고
     남의 코드를 들이는 권한(REFUSED)이 없다.
  2. 그 실행 파일마다 하드닝 런타임이 켜져 있다.
  3. 앱을 --cli-env-probe 로 실제로 띄운다(창·CLI·브라우저를 열지 않는 인자 — claude_pet.py). DYLD_PRINT_LIBRARIES 를
     준 채로:
       ① 종료 코드 0 이고 보고 파일이 생긴다 — 권한을 줄인 서명본이 자기 프레임워크와 확장 모듈을 읽고 뜬다.
       ② dyld 가 아무것도 찍지 않는다 — 이 프로세스는 DYLD_* 환경 변수를 받지 않는다.

3-② 는 이 기기의 dyld 가 보호된 프로세스에게 DYLD_* 를 주지 않을 때만 뜻이 있다. System Integrity Protection 을 끈
기기(GitHub 의 macOS 러너가 그렇다)는 하드닝 런타임으로 서명한 것에도 그 변수를 준다. 그래서 zip 을 보기 전에 시스템
실행 파일 하나(CONTROL)에게 먼저 묻고, 이 기기가 그 변수를 주는 기기면 **확인하지 못한 것으로 보고 실패한다** —
확인하지 못한 것을 내보내지 않는다.

보고 파일에는 러너의 환경 값이 들어 있다. 임시 폴더에만 쓰게 하고, 읽지도 찍지도 않고 지운다. 띄울 때의 HOME 도
임시 폴더다. 하나라도 어긋나면 종료 코드 1.
"""
import os
import plistlib
import re
import subprocess
import sys
import tempfile

CODESIGN = "/usr/bin/codesign"
DITTO = "/usr/bin/ditto"
APP_NAME = "ClaudePet.app"
MAIN_EXECUTABLE = "ClaudePet"
PROBE_FLAG = "--cli-env-probe"
# Apple 이 서명한 시스템 실행 파일. 보호를 지키는 기기의 dyld 는 이것에게 DYLD_* 를 주지 않는다.
CONTROL = "/usr/bin/true"
# 남의 코드를 서명된 프로세스 안으로 들이는 권한. entitlements.plist 에 다시 적혀도 여기서 막힌다.
REFUSED = (
    "com.apple.security.cs.disable-library-validation",        # 다른 팀이 서명했거나 서명이 없는 라이브러리를 읽는다
    "com.apple.security.cs.allow-dyld-environment-variables",  # DYLD_INSERT_LIBRARIES 같은 변수를 따른다
    "com.apple.security.get-task-allow",                       # 다른 프로세스가 붙어 메모리를 고친다
)
_FLAGS = re.compile(r"\bflags=0x[0-9a-fA-F]+\(([^)]*)\)")
_DYLD_LINE = re.compile(r"^dyld\[\d+\]: ", re.M)


def read_entitlements(xml_bytes):
    """codesign 이 찍은 권한 XML → dict. 권한 없이 서명한 것은 아무것도 찍지 않는다."""
    if not xml_bytes.strip():
        return {}
    found = plistlib.loads(xml_bytes)
    if not isinstance(found, dict):
        raise ValueError("the entitlements are not a dictionary")
    return found


def entitlement_problems(found, declared):
    """서명에 든 권한(found)을 저장소의 권한 파일(declared)과 견준다 → 문제 목록(없으면 빈 목록)."""
    problems = ["carries %s" % key for key in REFUSED if key in found]
    extra = sorted(set(found) - set(declared) - set(REFUSED))
    if extra:
        problems.append("carries entitlements that entitlements.plist does not declare: %s" % ", ".join(extra))
    missing = sorted(set(declared) - set(found))
    if missing:
        problems.append("lacks entitlements that entitlements.plist declares: %s" % ", ".join(missing))
    return problems


def has_hardened_runtime(signature):
    """codesign -d -v 가 찍은 글 → 하드닝 런타임으로 서명했는가."""
    m = _FLAGS.search(signature)
    return bool(m) and "runtime" in [flag.strip() for flag in m.group(1).split(",")]


def dyld_obeyed(stderr_text):
    """DYLD_PRINT_LIBRARIES 를 준 프로세스의 stderr → dyld 가 그 변수를 따랐는가(읽은 라이브러리를 찍었는가)."""
    return bool(_DYLD_LINE.search(stderr_text))


def signed_entitlements(path):
    r = subprocess.run([CODESIGN, "-d", "--entitlements", "-", "--xml", path], capture_output=True)
    if r.returncode != 0:
        raise RuntimeError("codesign could not read the entitlements")
    return read_entitlements(r.stdout)


def signature_text(path):
    r = subprocess.run([CODESIGN, "-d", "-v", path], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("codesign could not read the signature")
    return r.stderr


def run_with_dyld_print(argv, home, timeout=120):
    """argv 를 DYLD_PRINT_LIBRARIES=1 과 임시 HOME 으로 띄운다 → (종료 코드, stderr 글)."""
    env = {"HOME": home, "TMPDIR": home, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
           "DYLD_PRINT_LIBRARIES": "1"}
    r = subprocess.run(argv, env=env, cwd=home, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.PIPE, timeout=timeout)
    return r.returncode, r.stderr.decode("utf-8", "replace")


def machine_restricts_dyld(home):
    """이 기기의 dyld 가 보호된 프로세스에게 DYLD_* 를 주지 않는가 — CONTROL 에게 묻는다.

    False 면(System Integrity Protection 을 끈 기기) 서명된 앱이 그 변수를 따르는지는 여기서 알 수 없다.
    """
    try:
        rc, err = run_with_dyld_print([CONTROL], home, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return rc == 0 and not dyld_obeyed(err)


def info_plist_problems(app):
    """번들의 Info.plist 에 자동화 허락 문구(NSAppleEventsUsageDescription)가 있는가(TOK-120). 없으면 하드닝
    런타임 앱의 Apple 이벤트(Terminal·iTerm 의 그 탭으로)는 허락 창 없이 거절된다."""
    try:
        with open(os.path.join(app, "Contents", "Info.plist"), "rb") as f:
            info = plistlib.load(f)
    except Exception as e:
        return ["Contents/Info.plist could not be read (%s)" % type(e).__name__]
    text = info.get("NSAppleEventsUsageDescription")
    if not isinstance(text, str) or not text.strip():
        return ["Info.plist lacks NSAppleEventsUsageDescription — Apple events to Terminal/iTerm would be refused"]
    return []


def check_app(app, declared, work):
    """풀어 놓은 ClaudePet.app 하나 → 문제 목록."""
    problems = list(info_plist_problems(app))
    macos = os.path.join(app, "Contents", "MacOS")
    try:
        names = sorted(n for n in os.listdir(macos)
                       if os.path.isfile(os.path.join(macos, n)) and not os.path.islink(os.path.join(macos, n)))
    except OSError:
        names = []
    if MAIN_EXECUTABLE not in names:
        return ["Contents/MacOS/%s is missing" % MAIN_EXECUTABLE]
    for name in names:
        path = os.path.join(macos, name)
        try:
            problems += ["%s %s" % (name, p) for p in entitlement_problems(signed_entitlements(path), declared)]
            if not has_hardened_runtime(signature_text(path)):
                problems.append("%s is not signed with the hardened runtime" % name)
        except Exception as e:                      # 읽지 못한 서명은 통과가 아니다
            problems.append("%s: %s (%s)" % (name, e, type(e).__name__))
    home = os.path.join(work, "home")
    os.makedirs(home)
    report = os.path.join(work, "probe.json")
    try:
        rc, err = run_with_dyld_print([os.path.join(macos, MAIN_EXECUTABLE), PROBE_FLAG, report], home)
    except subprocess.TimeoutExpired:
        return problems + ["the signed app did not finish %s in time" % PROBE_FLAG]
    wrote = os.path.isfile(report) and os.path.getsize(report) > 0
    if os.path.exists(report):
        os.remove(report)
    if rc != 0 or not wrote:
        problems.append("the signed app did not start (%s exit %s, report %s)"
                        % (PROBE_FLAG, rc, "written" if wrote else "missing"))
        for line in err.splitlines()[-15:]:         # dyld 가 왜 못 읽었는지 — 환경 값은 여기 없다
            print("      | " + line[:300])
    if dyld_obeyed(err):
        problems.append("the signed app obeys DYLD_* environment variables")
    return problems


def main(argv):
    zips = argv[1:]
    if not zips:
        print("usage: python3 ci/release_mac_hardening_check.py <ClaudePet.zip> [<ClaudePet-universal.zip> ...]")
        return 2
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, os.pardir, "entitlements.plist"), "rb") as f:
        declared = plistlib.load(f)
    with tempfile.TemporaryDirectory() as control_home:
        if not machine_restricts_dyld(control_home):
            print("FAIL  this machine hands DYLD_* variables to protected programs (is System Integrity Protection off?)"
                  " - whether the signed app ignores them cannot be checked here")
            return 1
    failed = 0
    for z in zips:
        name = os.path.basename(z)
        with tempfile.TemporaryDirectory() as work:
            out = os.path.join(work, "unzipped")
            r = subprocess.run([DITTO, "-x", "-k", z, out], capture_output=True, text=True)
            app = os.path.join(out, APP_NAME)
            if r.returncode != 0 or not os.path.isdir(app):
                problems = ["could not open it as a zip that holds %s" % APP_NAME]
            else:
                problems = check_app(app, declared, work)
        for p in problems:
            print("FAIL  %s: %s" % (name, p))
        if problems:
            failed += 1
            print("%s: FAILED (%d)" % (name, len(problems)))
        else:
            print("%s: OK — hardened runtime, declared entitlements only, DYLD_* ignored, starts" % name)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
