#!/usr/bin/env python3
"""
Token Pet — Codex Pets 스타일 투명 오버레이 펫 + Claude 토큰 사용량
=====================================================================
- 창 프레임/타이틀 없음, 배경 완전 투명 (펫과 게이지만 화면에 떠 있음)
- 스프라이트: ~/.codex/pet-runs/patch-entp-cat/frames 의 내장 고양이 프레임 사용
- 게이지 3종: 현재 세션 / 주간 전체 / 주간 Opus — 남은량 + 리셋 카운트다운
- 한도 도달 정도에 따라 펫 모션이 변함 (모션별 고유 속도/반복 설정)
    <50%  idle(평온)  /  50~85% waiting(초조)  /  ≥85% failed(패닉)
    드래그하면 방향에 맞춰 running-left/right, 더블클릭 waving, 리셋 감지 시 jumping
    스스로 돌아다님: 걷기 running-left/right, 구경·따라다니기 review, 모니터 사이 점프 jumping

실행:
  pip3 install pyobjc-framework-Cocoa   # 최초 1회
  python3 claude_pet.py                  # 펫 실행
  python3 claude_pet.py --report         # GUI 없이 사용량 출력

렌더링: macOS 네이티브 AppKit (잔상 없는 진짜 투명 오버레이)
"""

import json
import math
import os
import platform
import random
import re
import sys
import glob
import array
import itertools
import time
import ctypes
import hashlib
import errno
import fcntl
import plistlib
import shutil
import signal
import threading
import subprocess
import ssl
import stat
import tempfile
import zipfile
import urllib.request
import urllib.error
import urllib.parse
from collections import namedtuple
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

# HTTPS 인증서 검증 — 빌드에 쓴 파이썬마다 시스템 CA 위치가 달라(특히 python.org
# universal2 빌드는 CA 번들이 없어) 정확 모드(OAuth)·업데이트 확인 등 모든 HTTPS가
# CERTIFICATE_VERIFY_FAILED로 죽는다. certifi 번들을 명시적으로 써서 어떤 빌드에서도
# 검증되도록 전역 오프너를 설치한다(urlopen/urlretrieve 모두 이 컨텍스트를 사용).
#
# 리디렉션도 이 오프너가 정한다(TOK-86). urllib 의 기본 처리는 요청 헤더를 리디렉션 대상에게 그대로 다시
# 보낸다 — Authorization·x-api-key 가 든 요청을 서버가 다른 주소로 돌리면 AI 로그인 토큰·Admin 키가 그
# 주소로 나간다. 그래서 인증 헤더가 든 요청은 같은 출처(스킴·호스트·포트)로 가는 리디렉션만 따르고, 그 밖은
# 따르지 않는다(호출한 쪽은 그 3xx 를 HTTPError 로 받아 실패로 처리한다). 인증 헤더가 없는 요청은 예전처럼
# 따른다 — 릴리스 자산 내려받기는 다른 호스트로 넘어가야 끝난다.
_CREDENTIAL_HEADERS = ("authorization", "x-api-key", "cookie", "proxy-authorization")
_DEFAULT_PORTS = {"http": 80, "https": 443}


def _same_origin(a, b):
    """두 주소의 스킴·호스트·포트가 같은가. http·https 가 아니거나 읽을 수 없는 주소는 같지 않다."""
    try:
        x, y = urllib.parse.urlsplit(a), urllib.parse.urlsplit(b)
        origins = [(u.scheme.lower(), (u.hostname or "").lower(), u.port or _DEFAULT_PORTS[u.scheme.lower()])
                   for u in (x, y)]
    except (ValueError, KeyError):
        return False
    return bool(origins[0][1]) and origins[0] == origins[1]


class _CredentialRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if any(k.lower() in _CREDENTIAL_HEADERS for k in req.headers) \
                and not _same_origin(req.full_url, newurl):
            return None                 # 따르지 않는다 → urllib 이 이 3xx 를 HTTPError 로 올린다
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _install_https_opener():
    handlers = [_CredentialRedirectHandler()]      # TLS 컨텍스트를 못 만들어도 이것은 항상 건다
    try:
        import certifi
        handlers.append(urllib.request.HTTPSHandler(
            context=ssl.create_default_context(cafile=certifi.where())))
    except Exception:
        try:
            handlers.append(urllib.request.HTTPSHandler(context=ssl.create_default_context()))
        except Exception:
            pass
    urllib.request.install_opener(urllib.request.build_opener(*handlers))

_install_https_opener()

# ──────────────────────────── 설정 ────────────────────────────
def _default_pet_dir():
    # 1) 환경변수 → 2) 스크립트 옆 frames (앱 번들 내장) → 3) codex 펫 폴더
    env = os.environ.get("CLAUDE_PET_SPRITES")
    if env:
        return os.path.expanduser(env)
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "frames")
    if os.path.isdir(here):
        return here
    # 앱 번들(py2app/수동)에서: Contents/Resources/frames
    try:
        from Foundation import NSBundle
        rp = NSBundle.mainBundle().resourcePath()
        if rp:
            cand = os.path.join(str(rp), "frames")
            if os.path.isdir(cand):
                return cand
    except Exception:
        pass
    return os.path.expanduser("~/.codex/pet-runs/patch-entp-cat/frames")

PET_DIR = _default_pet_dir()
PET_SCALE_DOWN = int(os.environ.get("CLAUDE_PET_SCALE_DOWN", 1))  # 1=원본 크기

# 요약 필 글꼴 — Pretendard SemiBold(OFL 1.1, fonts/LICENSE-Pretendard.txt)를 앱에 내장한다.
# 사용자 결정 2026-09-12: "한국어 폰트는 이제 pretendard를 내장해서 사용할 수 있도록 해" + "UI 는 맥과
# Windows 100% 동일" — 두 플랫폼이 같은 파일로 같은 글리프를 그린다(라틴·숫자·기호도 이 글꼴).
# 번들 안에서는 Info.plist 의 ATSApplicationFontsPath(=fonts)가 등록하고, 소스 실행에서는 run_gui 가
# CoreText 로 프로세스 범위에 등록한다. 못 찾으면 시스템 모노 글꼴로 조용히 내려간다.
SUMMARY_FONT_FILE = "Pretendard-SemiBold.ttf"   # TrueType 판(Pretendard 의 alternative/) — CFF(OTF)는 Windows 에서 작은 크기가 거칠게 보였다
SUMMARY_FONT_NAME = "Pretendard-SemiBold"      # PostScript 이름 (NSFont.fontWithName_size_)


def bundled_font_path():
    """내장 요약 글꼴 파일 경로. 스크립트 옆 fonts/ → 앱 번들 Resources/fonts → None."""
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", SUMMARY_FONT_FILE)
    if os.path.isfile(here):
        return here
    try:
        from Foundation import NSBundle
        rp = NSBundle.mainBundle().resourcePath()
        if rp:
            cand = os.path.join(str(rp), "fonts", SUMMARY_FONT_FILE)
            if os.path.isfile(cand):
                return cand
    except Exception:
        pass
    return None

def bundled_logo_path(name):
    """제공자 마크 파일 경로. 스크립트 옆 logos/ → 앱 번들 Resources/logos → None.

    bundled_font_path 와 같은 모양이고, 같은 이유로 두 자리를 본다: 소스 실행과 번들이
    같은 파일을 읽어야 한다. fonts/ 는 이 두 자리 중 번들 쪽이 빠져서 "소스에서는
    멀쩡한데 번들에서만 사라지는" 실패를 한 적이 있다.
    """
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        SUMMARY_LOGO_DIR, name)
    if os.path.isfile(here):
        return here
    try:
        from Foundation import NSBundle
        rp = NSBundle.mainBundle().resourcePath()
        if rp:
            cand = os.path.join(str(rp), SUMMARY_LOGO_DIR, name)
            if os.path.isfile(cand):
                return cand
    except Exception:
        pass
    return None


# 유저가 직접 펫을 넣는 폴더. 여기 아래에 <이름>/ 폴더를 만들고 그 안에
#   pet.json + spritesheet.webp
# 두 파일을 넣으면 우클릭 → 펫 메뉴에 자동으로 나타난다. (앱 업데이트에도 안 지워짐)
USER_PETS_DIR = os.path.expanduser("~/.claude_pet/pets")
USER_PET_HOME = os.path.expanduser("~/.claude_pet")

# 앱에 동봉해 배포하는 펫 자산 트리(.claude_pet/). 홈에 없는 것만 채워 넣는다.
BUNDLED_PET_README = ("README.md", "README.ko.md", "README.ja.md", "README.es.md")
BUNDLED_PET_IDS = ("dog", "elephant", "fox", "scorpion")
# 펫 하나가 가진 파일 — 레포에 추적되는 것과 정확히 같다. 소스 폴더를 통째로
# 훑지 않고 이 목록만 복사한다(빌드 때 섞여 든 .DS_Store 같은 게 딸려가지 않게).
BUNDLED_PET_SHEET = "spritesheet.webp"      # 배포 펫이 쓰는 유일한 시트 이름
BUNDLED_PET_FILES = ("pet.json", BUNDLED_PET_SHEET, "preview.png")


def _default_bundled_pet_dir():
    """동봉된 .claude_pet 트리 위치. frames 와 같은 방식으로 찾는다.

    1) 스크립트 옆 .claude_pet (레포에서 바로 실행)
    2) 앱 번들 Contents/Resources/.claude_pet
    """
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".claude_pet")
    if os.path.isdir(here):
        return here
    try:
        from Foundation import NSBundle
        rp = NSBundle.mainBundle().resourcePath()
        if rp:
            cand = os.path.join(str(rp), ".claude_pet")
            if os.path.isdir(cand):
                return cand
    except Exception:
        pass
    return here


# ── 덮어쓰기가 '구조적으로' 불가능한 게시(publish) 원시연산 ───────────────
# 무엇이든 "없으면 만든다"를 lexists 확인 뒤 rename/copy 로 구현하면, 확인과
# 실행 사이에 생긴 사용자 파일을 지운다(TOCTOU). 파일은 os.link, 폴더는
# renameatx_np(RENAME_EXCL) 로 — 둘 다 대상이 있으면 커널이 EEXIST 로 거절한다.
RENAME_EXCL = 0x00000004          # sys/stdio.h


def _load_renameatx_np():
    """int renameatx_np(int, const char*, int, const char*, unsigned int)"""
    try:
        fn = ctypes.CDLL(None, use_errno=True).renameatx_np
    except (OSError, AttributeError):
        return None                                   # 이 OS 에는 없음
    fn.argtypes = [ctypes.c_int, ctypes.c_char_p,
                   ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    fn.restype = ctypes.c_int
    return fn


_RENAMEATX_NP = _load_renameatx_np()


def _publish_dir_noreplace(dir_fd, src_name, dst_name):
    """dir_fd 안에서 src_name → dst_name. 성공 True / 대상이 이미 있으면 False.

    dir_fd 기준(=경로가 아니라 열어 둔 폴더 기준)이라, 중간에 부모 폴더가
    심볼릭 링크로 바뀌어도 엉뚱한 곳에 쓰지 않는다.
    """
    if _RENAMEATX_NP is not None:
        ctypes.set_errno(0)
        rc = _RENAMEATX_NP(dir_fd, os.fsencode(src_name),
                           dir_fd, os.fsencode(dst_name), RENAME_EXCL)
        if rc == 0:
            return True
        err = ctypes.get_errno()
        if err == errno.EEXIST:
            return False                              # 사용자 것이 이미 있다
        raise OSError(err, os.strerror(err), src_name, None, dst_name)
    # 원자적 게시 수단이 없으면 아무것도 하지 않는다(fail-closed). 여기서
    # '확인 후 rename' 같은 것으로 물러서면, 확인과 rename 사이에 생긴 사용자
    # 폴더를 지운다 — 좁아졌을 뿐 같은 사고다. 안 깔리는 편이 지우는 것보다 낫다.
    raise OSError(errno.ENOSYS,
                  "atomic no-replace directory publish is unavailable")


# ── 이름이 아니라 '그 객체'를 잡는 원시연산 ───────────────────────────────
#
# 이 파일에서 같은 사고가 여러 군데에서 같은 모양으로 났다: **신원을 확인하고,
# 그다음 '이름'으로 행동한다.** 확인과 행동 사이에 그 이름이 다른 객체를
# 가리키게 되면, 지워지거나 게시되는 것은 우리가 승인한 그 객체가 아니다.
# mkdir→open, lstat→rmtree, stat→rm -rf, O_EXCL→link, test ! -e→mv 는 전부
# 같은 결함의 다른 표기다.
#
# 규칙은 하나다. **이름이 아니라 객체를 들고 있는다.** 만들 때
# (st_dev, st_ino) 를 적어 두거나 fd 를 그대로 들고, 이후의 모든 사용(열기·
# 게시·정리)에서 fstat 으로 대조한다. 커널이 핸들 기준 연산을 주는 자리
# (dir_fd/openat, renameatx_np, O_NOFOLLOW)에서는 그 핸들로 행동하고, 주지 않는
# 자리에서는 **행동하지 않는다** — 어긋나면 남의 것도, 밀려난 우리 것도 그대로
# 두고 보고만 남긴다. 지운 것과 게시한 것은 되돌릴 수 없고, 남은 쓰레기는
# 되돌릴 수 있다.
#
# 신원 대조가 '틈을 없앤다'고 읽지 말 것. 틈을 없애는 것은 fd 로 행동하는
# 구조이고, 대조는 그 구조가 닿지 못하는 마지막 한 걸음(unlink/rmdir/rename 의
# 이름 해석)에서 창을 좁히고 fail-closed 로 넘어뜨리는 장치다.

def _ident(st):
    """stat 결과에서 '그 객체'를 가리키는 값. 이름은 여기 들어가지 않는다."""
    return (st.st_dev, st.st_ino)


def _ident_of_fd(fd):
    try:
        return _ident(os.fstat(fd))
    except OSError:
        return None


def _open_dir_ident_at(dir_fd, name, ident):
    """dir_fd 안 name 을 O_NOFOLLOW 로 열고, ident 인 그 폴더일 때만 fd 를 준다.

    ident 가 None 이면 대조하지 않는다(신원을 아직 모르는 첫 열기용).
    """
    try:
        fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                     dir_fd=dir_fd)
    except OSError:
        return None
    if ident is not None and _ident_of_fd(fd) != tuple(ident):
        os.close(fd)
        return None
    return fd


def _open_file_ident_at(dir_fd, name, ident):
    """같은 것을 평범한 파일에 대해. 정규 파일이 아니면 None.

    O_NONBLOCK 은 FIFO·장치 파일에서 open 자체가 매달리는 것을 막는다.
    """
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                     dir_fd=dir_fd)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
    except OSError:
        os.close(fd)
        return None
    if (not stat.S_ISREG(st.st_mode)
            or (ident is not None and _ident(st) != tuple(ident))):
        os.close(fd)
        return None
    return fd


def _is_ident_at(dir_fd, name, ident, directory=True):
    """지금 이 이름이 여전히 ident 인 그 객체인가."""
    if ident is None:
        return False
    opener = _open_dir_ident_at if directory else _open_file_ident_at
    fd = opener(dir_fd, name, ident)
    if fd is None:
        return False
    os.close(fd)
    return True


def _unlink_ident_at(dir_fd, name, ident):
    """ident 인 '그 객체'일 때만 dir_fd 안의 name 을 지운다.

    파일에는 fd 기준 unlink 가 없다(unlinkat 도 이름을 받는다). 그래서 열어
    확인한 뒤 이름으로 지우는 이 한 걸음만은 창이 남는다 — 남길 수 있는 최소가
    이것이다. 대신 확인을 통과하지 못하면 아무것도 지우지 않는다. ident 가
    None, 즉 '무엇을 만들었는지 모른다'는 것도 통과하지 못하는 경우다.
    """
    if not _is_ident_at(dir_fd, name, ident, directory=False):
        return False
    try:
        os.unlink(name, dir_fd=dir_fd)
        return True
    except OSError:
        return False


def _fresh_mkdir_ident(fd):
    """방금 mkdir 한 폴더를 연 fd 가 정말 '그 폴더'인지 본다 → 신원 또는 None.

    mkdir 은 핸들을 주지 않는다. 그래서 mkdir 과 open 사이는 이 파일에서 유일하게
    핸들로 닫을 수 없는 틈이다 — 커널이 주지 않는 연산을 만들어 낼 수는 없으니,
    대신 '우리가 방금 만든 빈 폴더'만 가지는 성질로 판별하고 어긋나면 거절한다:
    우리 소유이고, 그룹·기타 권한 비트가 하나도 없고(0o700 으로 만든다 — umask 는
    비트를 지우기만 하므로 어떤 umask 에서도 이 성질은 유지된다), 하위 디렉터리가
    없고(st_nlink == 2), 비어 있다.

    **이것은 판별이지 증명이 아니다.** 같은 사용자가 같은 성질의 폴더를 그 이름에
    놓을 수 있다. 그래도 값이 있는 이유는 넘어지는 방향이 정해져 있기 때문이다:
    거짓 양성의 결과는 '이번에 이 펫을 안 깐다'(다음 실행에서 다시 시도한다)이고,
    거짓 음성의 결과는 '남의 폴더에 쓰고 지운다'다.
    """
    try:
        st = os.fstat(fd)
    except OSError:
        return None
    if not stat.S_ISDIR(st.st_mode):
        return None
    if st.st_uid != os.geteuid():
        return None
    if st.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        return None
    if st.st_nlink != 2:
        return None
    try:
        if os.listdir(fd):
            return None
    except OSError:
        return None
    return _ident(st)


def _same_dir(fd, path):
    """열어 둔 fd 와 지금 그 경로가 가리키는 것이 같은 폴더인가.

    O_NOFOLLOW 로 안전하게 열어도, 그 '직후' 폴더를 치우고 같은 이름의 심볼릭
    링크를 놓으면 이후의 경로 기반 작업은 링크 너머로 간다. 쓰기 전에 fd 와
    경로의 (inode, device) 가 같은지 대조해 그 바꿔치기를 잡는다.
    """
    try:
        a, b = os.fstat(fd), os.stat(path)
    except OSError:
        return False
    return (a.st_ino, a.st_dev) == (b.st_ino, b.st_dev)


def seed_bundled_pet_assets(source_root=None, dest_root=None):
    """동봉 펫 자산을 ~/.claude_pet 에 "없는 것만" 채운다.

    · 루트 README*.md 는 ~/.claude_pet/ 바로 아래로 (pets/ 아래가 아니다 —
      discover_pets() 가 펫이 아닌 폴더를 무시해서 잘못 넣어도 조용히 묻힌다).
    · 펫은 폴더 단위로 판단한다. ~/.claude_pet/pets/dog 이 이미 있으면 안을
      들여다보지 않고 통째로 건너뛴다 — 사용자가 고친 펫이 반쯤 덮이는 일 방지.
    · 이미 있는 것은 절대 덮어쓰지 않고, 무엇도 지우지 않는다.

    대상 폴더를 O_NOFOLLOW 로 한 번 열고, 그 뒤의 모든 작업(pets 생성·열기,
    README, 스테이징, 게시)을 그 fd 기준으로만 한다. '확인'은 이미 지나간
    순간의 이야기라 아무리 촘촘히 넣어도 확인과 사용 사이가 남지만, fd 는
    이름이 아니라 폴더 그 자체를 잡고 있어서 이름을 심볼릭 링크로 바꿔치기해도
    우리 작업이 링크 너머를 따라가지 않는다. 안전은 검사가 아니라 이 구조가
    보장한다.

    아래 _same_dir 호출 네 개의 역할은 **같지 않다.** 하나는 막고 셋은 보고만
    한다:

    · 루트를 연 직후의 첫 호출은 **막는다.** 어긋나면 그 자리에서 돌아가고
      아무것도 깔지 않는다. 여는 그 순간에 바꿔치기가 있었다는 뜻이라, 뒤따르는
      작업이 사용자가 말한 그 폴더에서 일어난다고 말할 수 없기 때문이다.
    · pets 를 연 직후의 호출은 진단 기준점일 뿐이고 결과를 보지 않는다.
    · 시딩이 끝난 뒤의 두 호출(pets, 루트)은 report["errors"] 에 남기기만 하고
      그대로 진행한다. 그때는 이미 열어 둔 fd 안쪽에 안전하게 다 쓴 뒤라, 남은
      문제는 '안전'이 아니라 '사용자가 기대한 자리인가'다.

    이 구분을 '전부 진단'으로 뭉뚱그려 적어 두면 다음 사람이 첫 호출을 지워도
    되는 중복으로 읽는다. 그 한 줄은 되돌릴 수 없는 조기 반환을 들고 있다.
    """
    src = str(source_root) if source_root else _default_bundled_pet_dir()
    dst = str(dest_root) if dest_root else USER_PET_HOME
    report = {"copied": [], "skipped": [], "errors": []}
    try:
        if os.path.islink(dst):
            report["errors"].append("dest-root-is-symlink")
            return report
        if not os.path.isdir(src):
            report["errors"].append("no-source")
            return report
        pets_dst = os.path.join(dst, "pets")
        # 경로로 하는 마지막 일은 루트를 만드는 것 하나뿐이다. pets 는 아래에서
        # root_fd 기준으로 만든다 — 여기서 경로로 한 번 더 만들면, 그 사이 루트가
        # 심볼릭 링크로 바뀌었을 때 링크 너머에 폴더를 만들어 버린다.
        os.makedirs(dst, exist_ok=True)
        try:
            root_fd = os.open(dst, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError as e:
            report["errors"].append(
                f"dest root is not a real directory ({e.strerror})")
            return report
        try:
            if not _same_dir(root_fd, dst):
                report["errors"].append("dest root was replaced while opening it")
                return report
            try:
                os.mkdir("pets", 0o755, dir_fd=root_fd)
            except FileExistsError:
                pass
            try:
                pets_fd = os.open("pets",
                                  os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                  dir_fd=root_fd)
            except OSError as e:
                report["errors"].append(
                    f"pets is not a real directory ({e.strerror})")
                return report
            try:
                _same_dir(pets_fd, pets_dst)   # 진단 기준점(결과에 의존하지 않음)
                _seed_readmes(src, root_fd, report)
                _seed_pets(src, pets_fd, report)
                # 여기까지 쓴 것은 전부 위 fd 안쪽 = 처음에 연 그 폴더다. 그 사이
                # 이름이 바뀌었는지는 안전과는 무관하지만(이미 안전하게 썼다),
                # 사용자가 기대한 자리에 없을 수 있으므로 보고에는 남긴다.
                if not _same_dir(pets_fd, pets_dst):
                    report["errors"].append(
                        "pets was replaced during seeding; assets went to the "
                        "directory that was opened, not to the new one")
            finally:
                os.close(pets_fd)
            if not _same_dir(root_fd, dst):
                report["errors"].append(
                    "dest root was replaced during seeding; assets went to the "
                    "directory that was opened, not to the new one")
        finally:
            os.close(root_fd)
    except Exception as e:
        report["errors"].append(str(e))
    return report


def _copy_into_fd(src_path, dir_fd, name):
    """번들의 파일 하나를 dir_fd 안에 name 으로 새로 만든다 → 그 파일의 신원.

    대상 쪽은 전부 fd 기준이다. 경로 문자열로 쓰면, 안전하게 열어 둔 폴더가
    그 사이 심볼릭 링크로 바뀌었을 때 링크 너머(사용자 홈 밖)에 써 버린다.
    shutil.copy2 는 dir_fd 를 받지 못하므로 우리 소유의 스크래치에 먼저
    복사해(원본 읽기·mtime 보존은 그쪽에 맡기고) 내용만 fd 안으로 옮긴다.

    돌려주는 (st_dev, st_ino) 는 **O_EXCL 이 준 신원**이다. O_EXCL 로 만든
    그 열림은 우리가 만든 객체를 가리키는 것이 커널에 의해 보장되므로, 이
    파일에서 신원을 가장 확실하게 얻을 수 있는 자리다. 호출부는 게시·정리
    직전에 이 값과 대조한다.

    도중에 실패하면 방금 만든 그 파일을 신원 기준으로 되돌리고 예외를 다시
    던진다. 정리를 호출부에 미루면 호출부는 이 신원을 알 방법이 없어 결국
    '이름으로' 지우게 되고, 그 사이 이름이 남의 것을 가리키면 남의 파일을
    지운다.
    """
    scratch = tempfile.mkdtemp()
    ident = None
    ok = False
    try:
        tmp = os.path.join(scratch, os.path.basename(name))
        shutil.copy2(src_path, tmp)          # 소스 읽기 + mtime 보존
        st = os.stat(tmp)
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644,
                     dir_fd=dir_fd)
        with os.fdopen(fd, "wb") as out, open(tmp, "rb") as inp:
            ident = _ident_of_fd(out.fileno())
            shutil.copyfileobj(inp, out)
            # 시각도 '이름'이 아니라 열려 있는 fd 에 찍는다. 닫은 뒤 이름으로
            # 찍으면, 그 사이 이름이 바뀌어도 모르는 채 남의 파일 시각을 건드린다
            # — fd 로 바꾼 코드의 맨 끝에 이런 호출 하나가 남기 쉽다.
            os.utime(out.fileno(), ns=(st.st_atime_ns, st.st_mtime_ns))
        ok = True
        return ident
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
        if not ok:
            # 만들지 못했으면(예: O_EXCL 이 거절) ident 가 None 이고,
            # _unlink_ident_at 은 그때 아무것도 하지 않는다 — 그 이름에 이미
            # 있던 남의 것을 지우지 않는다는 뜻이다.
            _unlink_ident_at(dir_fd, name, ident)


def _unlink_at(dir_fd, name):
    try:
        os.unlink(name, dir_fd=dir_fd)
    except OSError:
        pass


def _remove_stage_at(dir_fd, stage, ident=None):
    """dir_fd 안의 스테이징 폴더를 통째로 지운다(전부 fd 기준).

    ident 는 그 폴더를 만들 때 적어 둔 (st_dev, st_ino) 다. 지금 그 이름이
    가리키는 것이 그 객체가 아니면 **아무것도 하지 않는다** — 안으로 들어가지도,
    지우지도 않는다. ident 를 모르면(None) 같은 이유로 손대지 않는다: 모르는
    것을 지우는 것이 바로 막으려는 사고다.

    안을 비우는 일은 _empty_dir_at 에 맡긴다 — 전부 '신원을 확인한 그 fd'
    기준이라 이름이 다시 해석되지 않고, 하위 폴더까지 재귀한다.

    한때 여기에 '한 겹만 지우는' 사본이 따로 있었다: listdir 이 준 이름마다
    unlink 를 한 번 부르는 것이 전부여서, 하위 폴더가 하나라도 있으면 unlink 가
    실패하고(삼켜지고) 이어지는 rmdir 도 실패해(삼켜지고) 스테이지가 그대로
    남았다. 그 이름에는 os.urandom(5).hex() 가 들어가 실행마다 달라지므로,
    남은 스테이지는 이후 어떤 실행도 다시 찾아 지울 수 없다. 지금
    BUNDLED_PET_FILES 가 전부 평평한 파일이라 아직 일어난 적이 없을 뿐,
    중첩된 자산이 하나 들어오는 날 바로 일어난다. 그래서 약한 사본을 없애고
    재귀하는 쪽 하나만 남긴다 — 이 docstring 이 말하는 '통째로'가 실제로
    참이 되는 것도 그 덕이다.

    마지막 rmdir 하나만 이름을 쓰고(POSIX 에 '이 아이노드를 지워라'가 없다),
    그 직전에 한 번 더 대조한다. 창이 좁아질 뿐 닫히지는 않지만, 그 시점의
    대상은 우리가 방금 비운 빈 폴더이므로 최악의 경우에 사라지는 것도 남의 빈
    디렉터리 하나지 남의 자료가 아니다.
    """
    fd = _open_dir_ident_at(dir_fd, stage, ident) if ident is not None else None
    if fd is None:
        return
    try:
        _empty_dir_at(fd)
    finally:
        os.close(fd)
    if not _is_ident_at(dir_fd, stage, ident):
        return
    try:
        os.rmdir(stage, dir_fd=dir_fd)
    except OSError:
        pass


def _stage_name(tag):
    return ".seed-%s-%s" % (tag, os.urandom(5).hex())


def _seed_readmes(src, root_fd, report):
    """루트 README 4개를 root_fd 안에 없는 것만 만든다(전부 fd 기준)."""
    for name in BUNDLED_PET_README:
        s = os.path.join(src, name)
        if os.path.islink(s) or not os.path.isfile(s):
            report["skipped"].append(name)
            continue
        try:
            os.lstat(name, dir_fd=root_fd)     # 이미 있으면 손대지 않는다
            report["skipped"].append(name)
            continue
        except FileNotFoundError:
            pass
        except OSError as e:
            report["errors"].append(f"{name}: {e}")
            continue
        tmp = _stage_name(name)
        staged = None
        try:
            # 임시 파일에 다 쓴 뒤 link 로 붙인다. link 는 대상이 있으면 커널이
            # EEXIST 로 거절하므로 덮어쓰기가 원천적으로 불가능하다. link 를 못
            # 쓰면 그냥 포기한다(fail-closed) — 최종 경로에 바로 쓰는 대안은
            # 중간에 죽으면 잘린 파일을 남기고, 그 파일은 "이미 있음" 규칙에
            # 걸려 영영 고쳐지지 않는다.
            #
            # link 는 '이름'을 해석한다. O_EXCL 이 준 신원과 대조하지 않으면,
            # 다 쓴 뒤 게시하기 전 사이에 그 임시 이름이 남의 파일로 바뀌었을 때
            # **남의 내용이 사용자의 README 로 게시되고, 이어지는 정리가 남의
            # 파일을 지운다.** 그래서 게시 직전과 정리 직전에 모두 대조한다.
            staged = _staged_file_ident(root_fd, tmp, s,
                                        _copy_into_fd(s, root_fd, tmp))
            if staged is None:
                report["errors"].append(
                    f"{name}: the staged copy is not the file we wrote, "
                    f"not published")
                continue
            try:
                os.link(tmp, name, src_dir_fd=root_fd, dst_dir_fd=root_fd)
            except FileExistsError:            # 그 사이에 생겼으면 양보
                report["skipped"].append(name)
            else:
                if _is_ident_at(root_fd, name, staged, directory=False):
                    report["copied"].append(name)
                else:
                    # 여기까지 오면 방금 만든 그 이름은 우리 파일이 아니라 남의
                    # 아이노드를 가리키는 링크다. 우리가 만든 그 링크 하나만
                    # 거둔다 — 남의 파일은 자기 이름으로 그대로 남는다.
                    _unlink_at(root_fd, name)
                    report["errors"].append(
                        f"{name}: the published link is not the staged file, "
                        f"withdrawn")
        except Exception as e:
            report["errors"].append(f"{name}: {e}")
        finally:
            _unlink_ident_at(root_fd, tmp, staged)


def _staged_file_ident(dir_fd, name, src_path, made=None):
    """게시 직전, 스테이징한 그 임시 파일이 정말 우리가 쓴 것인지 본다.

    두 가지를 함께 본다.

    1. **신원.** 만들 때 O_EXCL 로 얻은 (st_dev, st_ino) 와, 지금 이 이름이
       가리키는 객체가 같은가. 이쪽이 본래의 대조다.
    2. **내용.** 번들 원본과 바이트 단위로 같은가. 신원을 알 수 없을 때의 보루이자
       (호출부가 신원을 못 받은 경우), 도중에 죽어 잘린 파일을 게시하지 않게
       하는 장치다.

    어느 하나라도 어긋나면 None 이고, 그때 호출부는 게시하지 않으며 그 이름에
    있는 것에도 손대지 않는다.
    """
    fd = _open_file_ident_at(dir_fd, name, made)
    if fd is None:
        return None
    try:
        with os.fdopen(os.dup(fd), "rb") as staged, open(src_path, "rb") as orig:
            while True:
                a, b = staged.read(65536), orig.read(65536)
                if a != b:
                    return None
                if not a:
                    break
        return _ident_of_fd(fd)
    except OSError:
        return None
    finally:
        os.close(fd)


def _log_seed_report(report):
    """시딩 결과를 디버그 로그에 남긴다 — 개수와 분류만.

    거절(원자적 게시 수단이 없어 아무것도 깔지 않은 경우)이 조용하면 아무도
    모른 채 펫만 안 생긴다. 그렇다고 경로나 이름을 찍으면 안 된다 — 오류
    문자열에는 예외가 들고 온 경로가 섞여 있고, 경로는 프로젝트 폴더 이름을
    담고 있다. 그래서 사유는 분류해서 개수로만 센다.
    """
    if not report:
        return
    errors = report.get("errors") or ()
    unsupported = sum(1 for e in errors if "unavailable" in str(e))
    _dbg("seed: %d copied, %d skipped, %d refused (%d no atomic primitive)"
         % (len(report.get("copied") or ()), len(report.get("skipped") or ()),
            len(errors), unsupported))


def _bad_pet_metadata(pet_dir, pet_id):
    """게시 전 pet.json 검사. 문제가 있으면 사유 문자열, 없으면 None.

    깨진/수상한 메타데이터는 게시하지 않는다. 한 번 게시되면 폴더 단위 skip
    때문에 다시는 고쳐지지 않고, 메뉴에는 뜨는데 로드는 실패하는 펫이 된다.
    spritesheetPath 는 펫 폴더 안의 파일 이름이어야 한다 — '../' 로 폴더 밖을
    가리키는 시트는 배포물이 아니라 남의 파일을 읽으라는 뜻이다.
    """
    try:
        with open(os.path.join(pet_dir, "pet.json"), "rb") as f:
            meta = json.load(f)
    except Exception as e:
        return f"unreadable pet.json ({type(e).__name__})"
    if not isinstance(meta, dict):
        return "pet.json is not an object"
    if str(meta.get("id") or pet_id) != pet_id:
        return f"pet.json id {meta.get('id')!r} does not match the folder name"
    sheet = meta.get("spritesheetPath") or "spritesheet.webp"
    if not isinstance(sheet, str) or os.path.isabs(sheet) or os.sep in sheet \
            or sheet in ("", ".", "..") or sheet != os.path.basename(sheet):
        return f"spritesheetPath {sheet!r} escapes the pet folder"
    # 배포 펫의 시트는 정확히 BUNDLED_PET_SHEET 하나다. 다른 이름을 가리키면
    # (안 깔리는 파일이든, pet.json·preview.png 처럼 시트가 아닌 파일이든)
    # 게시된 펫은 못 읽는 시트를 가리키게 된다 — 메뉴에는 뜨는데 고르면 로드에
    # 실패하고, 폴더 단위 skip 때문에 영영 그 상태로 남는다.
    if sheet != BUNDLED_PET_SHEET:
        return (f"spritesheetPath {sheet!r} is not the distributed sheet "
                f"({BUNDLED_PET_SHEET})")
    sheet_path = os.path.join(pet_dir, sheet)
    if os.path.islink(sheet_path) or not os.path.isfile(sheet_path):
        return f"spritesheetPath {sheet!r} is not a file in the pet folder"
    # 규약 버전도 우리가 그릴 수 있는 것이어야 한다. 모르는 버전을 깔아 두면
    # 격자 해석이 어긋나 깨진 그림이 나오거나 아예 못 읽는다.
    ver = meta.get("spriteVersionNumber", meta.get("spriteVersion"))
    if ver is not None and (isinstance(ver, bool) or not isinstance(ver, int)
                            or ver not in PET_LAYOUTS):
        return f"unsupported spriteVersionNumber {ver!r}"
    return None


def _seed_pets(src, pets_fd, report):
    """동봉 펫들을 pets_fd(=~/.claude_pet/pets) 아래에 없는 것만 채운다.

    대상 쪽 작업은 전부 pets_fd 기준이다 — 경로로 만들면 그 사이 pets 가
    심볼릭 링크로 바뀌었을 때 스테이징이 링크 너머에 만들어진다(지웠다 해도
    이미 쓴 것이다).
    """
    for pet in BUNDLED_PET_IDS:
        s = os.path.join(src, "pets", pet)
        rel = "pets/" + pet
        try:
            os.lstat(pet, dir_fd=pets_fd)      # 이미 있으면 통째로 건너뛴다
            report["skipped"].append(rel)
            continue
        except FileNotFoundError:
            pass
        except OSError as e:
            report["errors"].append(f"{rel}: {e}")
            continue
        if os.path.islink(s) or not os.path.isdir(s):
            report["skipped"].append(rel)
            continue
        # fail-closed: 세 파일이 모두 '진짜 파일'로 있어야 게시한다. 하나라도
        # 없거나 심볼릭 링크면 아예 만들지 않는다 — 반쪽 펫을 만들어 버리면
        # 폴더 단위 skip 때문에 다음 실행에서도 고쳐지지 않고, _is_pet_dir 이
        # pet.json 만 보고 유효하다고 판정해 메뉴에 깨진 펫으로 남는다.
        bad = [f for f in BUNDLED_PET_FILES
               if os.path.islink(os.path.join(s, f))
               or not os.path.isfile(os.path.join(s, f))]
        if bad:
            report["errors"].append(
                f"{rel}: incomplete source, not published ({', '.join(bad)})")
            continue
        why = _bad_pet_metadata(s, pet)
        if why:
            report["errors"].append(f"{rel}: {why}, not published")
            continue
        # 옆의 임시 폴더에 세 파일을 다 채운 뒤에야 제자리로 옮긴다. 곧바로
        # pets/dog 을 만들어 놓고 채우면, 도중에 실패했을 때 파일이 반만 든
        # pets/dog 이 남는다 — 폴더 단위로 건너뛰므로 다음 실행에서도 "이미 있는
        # 펫"으로 보여 영영 안 고쳐지고, 메뉴에는 깨진 펫으로 뜬다.
        # 한 펫이 실패해도 나머지는 계속 채운다.
        # mkdir 은 핸들을 주지 않으므로 '만든 것'과 '연 것'이 같다는 보장이
        # 없다. 그 사이에 이름을 빼앗기면, 예전 코드는 남의 폴더에 배포 파일을
        # 쏟아붓고(우리 것인 줄 알고) 마지막에 통째로 지웠다. 그래서 연 직후에
        # _fresh_mkdir_ident 로 판별하고, 그 뒤의 모든 동작(복사·게시·정리)을
        # 그 신원에 묶는다. 판별에 실패하면 그 이름에 있는 것에 손대지 않고
        # 이 펫만 건너뛴다.
        stage = _stage_name(pet)
        stage_ident = None
        published = False
        try:
            os.mkdir(stage, 0o700, dir_fd=pets_fd)
            stage_fd = os.open(stage, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                               dir_fd=pets_fd)
            try:
                stage_ident = _fresh_mkdir_ident(stage_fd)
                if stage_ident is None:
                    report["errors"].append(
                        f"{rel}: the staging folder is not the one we created, "
                        f"not published")
                    continue
                for entry in BUNDLED_PET_FILES:      # 배포하는 세 파일만
                    _copy_into_fd(os.path.join(s, entry), stage_fd, entry)
                os.fchmod(stage_fd, 0o755)   # 판별이 끝난 뒤에 제 권한으로
            finally:
                os.close(stage_fd)
            # 대상이 있으면 커널이 거절하므로, 복사하는 사이에 그 펫이
            # 생겼어도(다른 인스턴스/사용자) 양보한다. 옮기는 쪽 이름도 게시
            # 직전에 대조한다 — renameatx_np 는 대상 이름만 지켜 주지, 원본
            # 이름이 그 사이 남의 것으로 바뀐 경우까지 막아 주지는 않는다.
            if not _is_ident_at(pets_fd, stage, stage_ident):
                report["errors"].append(
                    f"{rel}: the staging folder was replaced before publish, "
                    f"not published")
                continue
            if _publish_dir_noreplace(pets_fd, stage, pet):
                published = True
                report["copied"].append(rel)
            else:
                report["skipped"].append(rel)
        except Exception as e:
            report["errors"].append(f"{rel}: {e}")
        finally:
            if not published:        # 실패분·양보분 모두 흔적 없이 치운다
                _remove_stage_at(pets_fd, stage, stage_ident)


# 상태 목록. idle 은 필수, 나머지는 없으면 idle 로 대체된다.
_PET_FALLBACK_STATES = ("waiting", "failed", "waving", "running",
                        "running-left", "running-right", "jumping", "review")

# spritesheet.webp 의 고정 격자 규약. spriteVersionNumber 별로 관리.
#   시트는 8열 × 11행 격자(각 칸=시트폭/8 × 시트높이/11). 각 상태는 한 행의
#   0번 칸부터 count 개 프레임을 차지하고, 나머지 칸은 투명하게 비어 있다.
#   (행 9·10 은 앱이 쓰지 않는 여분 상태 — 무시)
PET_SHEET_COLS = 8
PET_SHEET_ROWS = 11
PET_LAYOUT_V2 = {              # state: (row, frame_count)
    "idle":          (0, 7),
    "running-right": (1, 8),
    "running-left":  (2, 8),
    "waving":        (3, 4),
    "jumping":       (4, 5),
    "failed":        (5, 8),
    "waiting":       (6, 6),
    "running":       (7, 6),
    "review":        (8, 6),
}
PET_LAYOUTS = {2: PET_LAYOUT_V2}


def _pet_layout(meta):
    ver = meta.get("spriteVersionNumber") or meta.get("spriteVersion") or 2
    try:
        ver = int(ver)
    except (TypeError, ValueError, OverflowError):
        ver = 2                 # 숫자가 아닌 규약 버전은 기본 규약으로 그린다 — 펫 하나가 로드를 예외로 끝내지 않게
    return PET_LAYOUTS.get(ver, PET_LAYOUT_V2)


def _pet_json_path(d):
    return os.path.join(d, "pet.json")


def _read_pet_json(d):
    try:
        with open(_pet_json_path(d), encoding="utf-8") as f:   # pet.json 은 UTF-8 (Windows 기본은 cp949)
            meta = json.load(f)
    except Exception:
        return None
    # 객체가 아닌 pet.json(목록·문자열·숫자)은 읽지 못한 것과 같이 다룬다. 펫 폴더는 사용자가 넣는 입력이라,
    # 그 한 파일 때문에 meta.get 이 예외로 끝나 펫 목록(discover_pets)과 앱 시작이 막히면 안 된다(TOK-84).
    return meta if isinstance(meta, dict) else None


_DRIVE_PREFIX = re.compile(r"^[A-Za-z]:")


def _pet_sheet_path(pet_dir, meta):
    """pet.json 의 spritesheetPath → 펫 폴더 안에 있는 시트 파일의 경로. 폴더 밖을 가리키면 None.

    펫 폴더는 사용자가 넣는 입력이다(내려받은 zip 을 그대로 푼 경우가 많다). 그 안의 pet.json 이 고르는
    시트는 그 폴더 안의 파일이어야 한다 — 절대 경로, 드라이브·네트워크 경로, '..', 폴더 밖으로 나가는 링크는
    받지 않는다. 같은 pet.json 이 macOS 와 Windows 에서 같은 판정을 받도록 '/' 와 '\\' 를 둘 다 구분자로 본다.
    macOS·Windows 로더가 시트 경로를 얻는 곳은 여기 하나다(TOK-84).
    """
    name = meta.get("spritesheetPath") or BUNDLED_PET_SHEET
    if not isinstance(name, str) or "\x00" in name:
        return None
    if name[0] in "/\\" or _DRIVE_PREFIX.match(name) or os.path.isabs(name):
        return None
    if ".." in name.replace("\\", "/").split("/"):
        return None
    path = os.path.join(pet_dir, name)
    try:
        root = os.path.realpath(pet_dir)
        inside = os.path.commonpath([root, os.path.realpath(path)])
    except (OSError, ValueError):       # ValueError: Windows 에서 서로 다른 드라이브
        return None
    if os.path.normcase(inside) != os.path.normcase(root):
        return None
    return path


def _is_pet_dir(d):
    """유효한 펫 폴더인지. 신형(pet.json) 또는 구형(idle/ PNG 폴더) 둘 다 인정."""
    if not os.path.isdir(d):
        return False
    if os.path.isfile(_pet_json_path(d)):
        return True
    idle = os.path.join(d, "idle")
    return os.path.isdir(idle) and bool(glob.glob(os.path.join(idle, "*.png")))


_PETS_README = """\
Token Pet — 펫 추가하는 법 / How to add a pet
================================================

이 폴더(~/.claude_pet/pets) 안에 펫 이름으로 폴더를 하나 만들고,
그 안에 아래 두 파일을 넣으면 우클릭 → 펫 메뉴에 자동으로 나타납니다.
(앱을 재시작할 필요 없이, 메뉴를 다시 열면 바로 보입니다.)

Make a folder named after your pet inside this directory, put these two
files in it, and it shows up in the right-click → Pet menu automatically.

    pets/
      dog/
        pet.json
        spritesheet.webp

    zip 을 풀어 pets/dog/dog/pet.json 처럼 한 단계 더 깊어져도 인식합니다 (__MACOSX 는 무시).
    A zip extracted one level too deep (pets/dog/dog/pet.json) is recognized too; __MACOSX is ignored.

── pet.json ──────────────────────────────────────────────────────
{
  "id": "dog",
  "displayName": "Dog",          // 메뉴에 보일 이름 (없으면 폴더 이름)
  "description": "...",          // (선택) 설명
  "spriteVersionNumber": 2,      // 스프라이트 규약 버전
  "spritesheetPath": "spritesheet.webp"
}

── spritesheet.webp ──────────────────────────────────────────────
투명 배경(알파)의 한 장짜리 스프라이트시트. spriteVersionNumber 2 규약:
· 8열 × 11행 격자 (각 칸 = 시트폭/8 × 시트높이/11, 보통 1536×2288 → 192×208)
· 각 상태는 한 행의 왼쪽부터 채워지고 남는 칸은 비워 둡니다:
    행0 idle(7)  행1 running-right(8)  행2 running-left(8)
    행3 waving(4)  행4 jumping(5)  행5 failed(8)
    행6 waiting(6)  행7 running(6)  행8 review(6)

Transparent single-image sheet, spriteVersionNumber 2 convention:
8 cols × 11 rows grid; each state fills a row left-to-right (counts above).
"""


def _write_pets_readme(base):
    """펫 폴더 포맷 안내를 폴더 안에 남긴다(없거나 비어 있을 때만 생성).

    UTF-8 을 명시한다 — Windows 의 기본 인코딩(cp949)으로는 안내문의 문자 일부를 못 써서 0 바이트 파일만
    남았다(실기기 관찰 2026-09-12). 그래서 비어 있는 README 는 없는 것으로 보고 다시 쓴다.
    """
    path = os.path.join(base, "README.txt")
    try:
        if os.path.exists(path) and os.path.getsize(path) > 0:
            return
        with open(path, "w", encoding="utf-8") as f:
            f.write(_PETS_README)
    except Exception:
        pass


_PET_JUNK_DIRS = ("__MACOSX",)   # zip 을 풀면 딸려 오는 부산물 — 펫 후보로 보지 않는다


def _nested_pet_dir(d):
    """pets/<이름>/ 자체가 펫 폴더가 아닐 때, 한 단계 아래의 펫 폴더 → 경로 또는 None.

    zip 안에 이미 <이름>/ 폴더가 들어 있는 채로 "<이름>" 폴더에 풀면 pets/<이름>/<이름>/pet.json 이 된다
    (사용자 사례 2026-09-12: hello-kitty/hello-kitty/, 옆에 __MACOSX/). 그 한 단계만 내려가 본다 —
    점으로 시작하는 폴더와 __MACOSX 는 무시하고, 펫 폴더가 정확히 하나면 그것, 여럿이면 바깥 이름과 같은
    것, 그래도 못 고르면 None(어느 것인지 짐작하지 않는다). 두 단계 이상은 보지 않는다.
    """
    try:
        subs = sorted(os.listdir(d))
    except Exception:
        return None
    cands = []
    for sub in subs:
        if sub.startswith(".") or sub in _PET_JUNK_DIRS:
            continue
        p = os.path.join(d, sub)
        if os.path.isdir(p) and not os.path.islink(p) and _is_pet_dir(p):
            cands.append(p)
    if len(cands) == 1:
        return cands[0]
    same = [p for p in cands if os.path.basename(p) == os.path.basename(d)]
    return same[0] if len(same) == 1 else None


def discover_pets():
    """선택 가능한 펫 목록 [{'id','name','dir'}]. 첫 항목이 기본(내장) 펫.

    · 내장 : 앱에 포함된 frames/ (PET_DIR) — 기존 고양이
    · 사용자: ~/.claude_pet/pets/<이름>/ 아래 각 폴더 (유저가 직접 넣음).
             예) pets/dog/ 안에 pet.json + spritesheet.webp
             pets/dog/dog/ 처럼 한 단계 더 깊어도(zip 을 그대로 푼 경우) 인식한다 — _nested_pet_dir.
             id 는 언제나 바깥 폴더 이름이고, dir 은 실제 pet.json 이 있는 폴더다.
    """
    pets = []
    seen = set()
    if _is_pet_dir(PET_DIR):
        pets.append({"id": "default", "name": t("pet_default"), "dir": PET_DIR})
        seen.add("default")
    try:
        names = sorted(os.listdir(USER_PETS_DIR))
    except Exception:
        names = []
    for name in names:
        if name.startswith(".") or name in _PET_JUNK_DIRS or name in seen:
            continue
        d = os.path.join(USER_PETS_DIR, name)
        if not _is_pet_dir(d):
            d = _nested_pet_dir(d)
            if d is None:
                continue
        meta = _read_pet_json(d) or {}
        disp = meta.get("displayName") or meta.get("name") or name
        pets.append({"id": name, "name": str(disp), "dir": d})
        seen.add(name)
    return pets

SESSION_HOURS = 5
REFRESH_SEC = 30

APP_VERSION = "1.5.1"                # CFBundleShortVersionString 과 일치해야 한다
GITHUB_REPO = "BrilliantTiger/token-pet"  # 자동 업데이트 확인용
UPDATE_CHECK_SEC = 3600             # 새 릴리즈 확인 주기(1시간). 시작 시엔 확인하지 않고 한 주기 뒤부터 — run_gui 참조
_upd_cache = {"t": 0.0, "busy": False}

# 교체 스크립트가 '새 앱이 정말 떴는지' 확인할 때 쓰는 시간들. 여기 상수로 두는
# 이유는 튜닝이 아니라 시험 가능성이다 — 예전에는 스크립트 본문의 `sleep 0.5`
# 같은 문자열을 밖에서 찾아 바꿔야만 빨리 돌릴 수 있었고, 그러면 확인 대상인
# 스크립트와 실제로 돌린 스크립트가 달라진다(치환이 빗나가면 조용히 20초를
# 기다리다 죽는다). 값만 낮춰서 '같은 스크립트'를 돌릴 수 있어야 한다.
#
# 기본값은 지금까지의 운영값 그대로다: 0.5초 간격으로 40번(=최대 20초) 기다려
# 새 pid 를 찾고, 찾은 뒤 3초 두었다가 그 pid 가 아직 살아 있는지 본다.
UPDATE_ACK_POLLS = int(os.environ.get("CLAUDE_PET_ACK_POLLS", 40))
UPDATE_ACK_INTERVAL = float(os.environ.get("CLAUDE_PET_ACK_INTERVAL", 0.5))
UPDATE_ACK_SETTLE = float(os.environ.get("CLAUDE_PET_ACK_SETTLE", 3))

# 업데이트 zip 내려받기의 한계값.
#
# 이 셋은 '느린 회선을 배려하는 값'이 아니라 '거래가 끝나기는 하는가'를 보장하는
# 값이다. 내려받기는 업데이트 잠금 '안'에서 일어나므로(그건 의도된 것이다 —
# install_github_update 의 주석 참고), 여기서 영영 멈추면 잠금이 프로세스가
# 사는 내내 붙들린다. 그러면 이후의 모든 업데이트가 잠금을 못 잡고 조용히
# 실패하고, 사용자가 버튼을 몇 번을 눌러도 아무 일도 일어나지 않는다 — 앱을
# 껐다 켜는 것 말고는 빠져나갈 길이 없다. 서명 도구에 타임아웃을 두는 이유와
# 같은 이유이고(_run_signing_tool), 그쪽에는 있고 여기에는 없었다.
#
#  · TIMEOUT  소켓 한 번의 읽기/연결에 걸리는 한계. 연결이 죽은 경우를 잡는다.
#  · DEADLINE 내려받기 전체의 벽시계 한계. 소켓 타임아웃만으로는 '아주 느리게
#             조금씩 보내는' 서버를 못 막는다 — 매 읽기가 제때 오면 타임아웃은
#             영원히 안 걸린다. 끝나는 것을 보장하는 건 이쪽이다.
#  · MAX      받을 수 있는 최대 바이트. 우리 배포물은 100MB 를 넘지 않는다.
#             크기를 안 막으면 응답 하나로 디스크를 채울 수 있다.
UPDATE_DOWNLOAD_TIMEOUT = float(
    os.environ.get("CLAUDE_PET_DOWNLOAD_TIMEOUT", 30))
UPDATE_DOWNLOAD_DEADLINE = float(
    os.environ.get("CLAUDE_PET_DOWNLOAD_DEADLINE", 600))
UPDATE_DOWNLOAD_MAX = int(
    os.environ.get("CLAUDE_PET_DOWNLOAD_MAX", 400 * 1024 * 1024))

# 런타임 설정 — 환경변수가 기본값, ~/.claude_pet.json(설정 UI)이 덮어씀
RUNTIME = {
    "mode": "sub",   # Claude: "sub"=구독(로그인 계정의 서버 값) / "api"=Admin API 비용
    "spike_mult": 1.0,          # 급증 민감도 배율 (0.5=민감, 1=보통, 2=둔감)
    "greet": os.environ.get("CLAUDE_PET_FOLLOW", "1") != "0",
    # 조용한 동행: 펫이 가끔 스스로 돌아다니고, 활동이 있으면 다가와 바라본다.
    # 우클릭 메뉴의 체크 항목으로 켜고 끈다(설정 창 키가 아니라 자기 키만 쓴다).
    "roam": os.environ.get("CLAUDE_PET_ROAM", "1") != "0",
    "admin_key": os.environ.get("ANTHROPIC_ADMIN_KEY", ""),
    "api_budget": 0.0,          # API 모드 월 예산($), 0이면 게이지 없음
    # 토큰 자동 갱신·복구. 만료가 임박하거나 서버가 토큰을 거부했을 때 Claude Code 를
    # launchd 아래에서 한 번 돌려(우리 자식이 아니다) CLI 가 스스로 갱신하게 둔다.
    # 우리는 절대 갱신하지 않는다 — 회전된 토큰을 되쓸 수 있는 쪽이 CLI 뿐이라서다.
    "auto_recover": os.environ.get("CLAUDE_PET_AUTO_RECOVER", "1") != "0",
    # 크레딧 행을 금액으로 보일지 %로 보일지. 기본은 금액(사용자 결정 2026-09-20).
    # 금액을 읽을 수 없는 응답에서는 money 여도 %로 떨어진다(credit_row_text 참조).
    "credit_display": "money",      # "money" | "pct"
    # 제공자별 표시 설정(사용자 결정 2026-10-05: "codex도 동일하게 설정 가능하게").
    # 게이지를 하나도 고르지 않은 제공자는 표시 꺼짐과 같다(provider_shown).
    "show_claude": True,
    "claude_gauges": ["session", "weekly", "model", "credit"],
    "show_codex": True,
    "codex_mode": "sub",        # Codex: "sub"=구독(로그인 계정) / "api"=OpenAI Admin API 비용
    "codex_gauges": ["session", "weekly"],
    # OpenAI Admin API 키 — Anthropic Admin 키(admin_key)와 같은 처리: ~/.claude_pet.json 에 평문.
    "openai_admin_key": "",
    "codex_budget": 0.0,        # Codex API 모드 월 예산($), 0이면 예산 표시 없음
    # Gemini(Antigravity CLI, agy) — Claude 와 같은 모양: 세션 → 주간(TOK-63 사용자 결정 2026-11-20).
    # 게이지: "session"(Gemini 묶음의 세션 창) / "weekly"(Gemini 묶음의 주간 창) /
    # "group"(Claude·GPT 묶음의 세션·주간). 1.2.1 까지의 "gemini"·"limits" 는 세션 + 주간으로 읽는다.
    "show_gemini": True,
    "gemini_gauges": ["session", "weekly"],
    # Claude Code 세션 알림(TOK-95) — 베타(TOK-127, 기본 꺼짐)를 켜야 아래 둘이 뜻을 갖는다. 켜면 설정 파일에 훅 줄을 넣는다.
    "session_beta": False,
    "wait_alert": False,
    "done_alert": False,
    # 주간·모델별 주간·Gemini 게이지의 리셋에도 반응한다(TOK-92) — 점프와 강조색. 세션 점프는 이 키와 무관하다.
    "reset_react": True,
    # 토큰 소비 말풍선(TOK-118) — 이 컴퓨터의 시간당 토큰 소비가 평소(중위값)의 usage_bubble_mult 배 이상이면 말풍선.
    # 주간 페이스 단어(TOK-94 의 weekly_pace)는 없어졌다 — 옛 키는 읽지도 지우지도 않는다.
    "usage_bubble": True,
    "usage_bubble_mult": 2.0,
    # 리셋 전 남는 한도(TOK-93) — 주간 리셋까지 leftover_hours 이하·사용률 leftover_pct 이하면 한 주기에 한 번 손 흔들기.
    "leftover_alert": True,
    "leftover_hours": 6.0,
    "leftover_pct": 50.0,
}
# 사용량 한도·모델 키워드·주간 리셋 설정은 없어졌다(사용자 결정 2026-10-05: "추정 로그치
# 적는건 이제 없애자"). 옛 ~/.claude_pet.json 에 그 키가 남아 있어도 읽지 않고, 지우지도 않는다.
_RUNTIME_CONFIG_KEYS = ("mode", "spike_mult", "greet", "roam", "admin_key", "api_budget",
                        "auto_recover", "credit_display", "show_claude", "claude_gauges",
                        "show_codex", "codex_mode", "codex_gauges", "openai_admin_key",
                        "codex_budget", "show_gemini", "gemini_gauges", "lang",
                        "session_beta", "wait_alert", "done_alert", "reset_react", "usage_bubble",
                        "usage_bubble_mult", "leftover_alert", "leftover_hours", "leftover_pct")


def apply_config(cfg):
    for k in _RUNTIME_CONFIG_KEYS:
        if k in cfg:
            RUNTIME[k] = cfg[k]
    # 손으로 고친 파일의 "false" 같은 값은 진짜 bool 로, 목록이 아닌 게이지는 기본값으로
    # 정규화해 둔다 — RUNTIME 을 읽는 모든 곳이 같은 뜻을 보게(provider_shown 과 같은 규칙).
    for p in ("claude", "codex", "gemini"):
        if "show_" + p in cfg:
            RUNTIME["show_" + p] = config_bool(RUNTIME.get("show_" + p), True)
        if p + "_gauges" in cfg:
            RUNTIME[p + "_gauges"] = provider_gauges(RUNTIME, p)
    set_lang(RUNTIME.get("lang"))

# ─────────────────────── 다국어 (i18n) ───────────────────────
SUPPORTED_LANGS = ("en", "ko", "ja", "es")
LANG_NAMES = {"en": "English", "ko": "한국어", "ja": "日本語", "es": "Español"}
# 우클릭 메뉴 항목 제목의 글자 수 상한. 메뉴는 화면 아무 데서나 열리므로 제목이 길면
# 그 자리에서 잘린다 — 번역이 영어보다 길어지는 로케일에서 먼저 터진다.
MENU_TITLE_MAX = 24

def _system_lang():
    try:
        from Foundation import NSLocale
        for pl in (NSLocale.preferredLanguages() or []):
            code = str(pl).split("-")[0].split("_")[0].lower()
            if code in SUPPORTED_LANGS:
                return code
    except Exception:
        pass
    return "en"

L = {"lang": _system_lang()}

def set_lang(code):
    L["lang"] = code if code in SUPPORTED_LANGS else _system_lang()

def t(key, **kw):
    d = TR.get(L["lang"]) or TR["en"]
    s = d.get(key)
    if s is None:
        s = TR["en"].get(key, key)
    return s.format(**kw) if kw else s

TR = {
  "en": {
    "session": "Session", "weekly": "Weekly", "credit": "Credit", "model": "Model",
    "reset_done": "reset", "cd_days": "{d}d {h}h", "cd_hm": "{h}h {m}m",
    "cd_m": "{m}m", "reset_prefix": "reset ", "used": "used", "exact_mode_server": "Exact mode (server values)", "today_api": "Today API",
    "loading": "loading…", "today": "Today", "this_month": "This month", "token_expired": "Token expired — run Claude Code once to restore usage",
    "need_admin_key": "Right-click → Settings to enter an Admin API key",
    "api_key_rejected": "⚠ Admin API key rejected — check the key in Settings",
    "api_unreachable": "⚠ Usage temporarily unavailable — retrying",
    "scanning": "Waiting for usage…",
    "onb_install": "Claude Code not installed",
    "onb_login": "Claude Code — sign-in needed",
    "menu_install_cc": "⬇︎ Install Claude Code…",
    "menu_login_cc": "🔑 Sign in to Claude Code…",
    "term_installing": "▶ Installing Claude Code…",
    "term_installing_codex": "▶ Installing Codex…",
    "term_need_npm": "npm was not found — install Node.js (https://nodejs.org) first, then try again.",
    "term_login": "▶ Signing in — a browser will open, please log in.",
    "term_done": "✅ Done. You can close this window; Token Pet will show usage shortly.",
    "menu_settings": "Settings…", "menu_toggle": "Show/hide the usage pill",
    "menu_reset_size": "Reset size", "menu_quit": "Quit Token Pet",
    "menu_roam": "Roam the screen",
    "menu_autostart": "Start at sign-in",
    "menu_auto_recover": "Auto-refresh token",
    "menu_credit_money": "Credits in money",
    "autostart_title": "Start at sign-in",
    "autostart_approval": "macOS needs your approval: System Settings → General → Login Items.",
    "autostart_open_settings": "Open Login Items",
    "autostart_fail": "Could not change the sign-in setting.",
    "autostart_unavailable": "Start at sign-in (not available here)",
    "menu_update": "⬆︎ Install v{v}",
    "menu_check_update": "⬆︎ Check for updates…",
    "upd_title": "Token Pet update",
    "upd_current": "You're on the latest version (v{v}).",
    "upd_failed": "Could not check for updates. Try again later.",
    "upd_install_failed": "The update could not be installed. Try again later.",
    "upd_busy": "An update check is already running.",
    "menu_uninstall": "Uninstall completely…",
    "menu_pets": "Pet", "pet_default": "Cat 🐱",
    "pet_add": "➕ Add a pet… (open folder)",
    "unin_title": "Uninstall Token Pet?",
    "unin_body": ("This deletes the app and all of its settings:\n\n{items}\n\n"
                  "Your Claude Code login and its data (~/.claude) are NOT touched.\n"
                  "This cannot be undone."),
    "unin_ok": "Delete", "unin_cancel": "Cancel",
    "unin_fail": "Uninstall failed. Drag Token Pet to the Trash manually.",
    "unin_devmode": ("Running from source, not an installed app — nothing to "
                     "uninstall. Settings files were removed."),
    "settings_title": "Token Pet Settings", "s_data_source": "Data source",
    "s_mode_sub": "Subscription", "s_mode_api": "API (Admin API cost)",
    "s_spike_sens": "Spike alert sensitivity", "s_sens_high": "High (alert on small use)",
    "s_sens_normal": "Normal", "s_sens_low": "Low (alert only on heavy use)",
    "s_greet": "Wave when the mouse comes close", "s_sec_alerts": "Alerts", "s_reset_react": "Also react to weekly and per-model resets", "s_leftover_alert": "Wave once when a lot is left before a reset", "s_leftover_hours": "Hours before reset", "s_leftover_pct": "Used at most (%)", "s_err_leftover": "Hours before reset must be above 0 and at most 168, and the percentage between 0 and 100.", "s_usage_bubble": "Speak up when tokens burn faster than usual", "s_usage_bubble_mult": "Times the usual", "s_err_bubble": "The multiple must be above 1 and at most 10.", "bubble_fast": "{provider} is burning tokens faster than usual", "bubble_santa": "Get your Santa pet", "menu_santa": "🎅 Get your Santa pet", "s_admin_key": "Admin API key",
    "s_wait_sec": "Beta", "s_session_beta": "Claude Code session alerts (Beta)", "s_wait_alert": "Alert when a session waits for approval",
    "s_done_alert": "Alert when a task finishes",
    "s_wait_note": "Adds the Token Pet lines below to \"hooks\" in ~/.claude/settings.json and your Orca profiles ({n} files); turning it off removes only those lines. They send this app the event type, a session ID and where the session runs.",
    "sess_where_unknown": "Can't tell where that session is", "sess_scheduled": "scheduled",
    "wait_n": "⏳ Waiting {n}", "done_n": "✓ Done {n}",
    "sess_bubble_wait": "Claude Code is waiting for you", "sess_bubble_done": "Claude Code finished its work",
    "sess_bubble_wait_n": "{n} Claude Code sessions are waiting for you", "sess_bubble_done_n": "{n} Claude Code sessions finished",
    "sess_bubble_mixed": "Claude Code: waiting {w} · done {d}",
    "sess_wait": "waiting for you", "sess_done": "done", "sess_ago_now": "just now",
    "sess_ago_min": "{n} min ago", "sess_ago_hour": "{n} h ago",
    "s_auto_hint": "To bring the terminal tab forward, allow Token Pet in System Settings › Privacy & Security › Automation.",
    "menu_wait_folder": "⏳ Waiting for approval · {name}",
    "s_err_hooks": "Couldn't update ~/.claude/settings.json (it may not be valid JSON), so nothing was saved.",
    "s_budget": "API monthly budget ($)", "s_save": "Save", "s_language": "Language",
    "s_pet": "Pet",
    "s_err_title": "Settings were not saved",
    "s_err_save": "Could not write the settings file. Nothing was changed.",
    "s_err_budget": ("API monthly budget: enter a number of 0 or more. "
                     "Nothing was saved."),
    "s_sec_claude": "Claude Code", "s_sec_codex": "Codex",
    "s_show_in_pill": "Show in the pill", "s_gauges": "Gauges",
    "s_gauge_session": "Session", "s_gauge_weekly": "Weekly",
    "s_gauge_model": "Per model", "s_gauge_credit": "Credit",
    "s_codex_mode_sub": "Subscription",
    "s_codex_mode_api": "API (OpenAI Admin cost)",
    "s_openai_key": "OpenAI Admin API key", "s_codex_budget": "API monthly budget ($)",
    "s_err_codex_budget": ("Codex API monthly budget: enter a number of 0 or more. "
                           "Nothing was saved."),
    "no_providers": "Nothing to show — turn on Claude Code or Codex in Settings",
    "codex_need_admin_key": "Codex: right-click → Settings to enter an OpenAI Admin API key",
    "codex_token_expired": "Codex token expired — run codex once to restore usage",
    "gemini": "Gemini", "gemini_group": "Claude·GPT",
    "menu_gemini_login": "🔑 Sign in to Gemini (agy)…",
    "s_sec_gemini": "Gemini (Antigravity)", "s_gauge_group": "Claude·GPT",
    # 설정 "AI 연결" — 세 CLI 를 앱 안에서 받고 로그인(계약 v7-I)
    "ai_sec": "AI connections",
    "ai_not_installed": "Not installed",
    "ai_need_login": "Sign-in needed",
    "ai_connected": "Connected",
    "ai_downloading": "Downloading {pct}%",
    "ai_verifying": "Verifying",
    "ai_login_browser": "Sign in in your browser",
    "ai_login_paste": "Paste the code into the open window",
    "ai_btn_install": "Install",
    "ai_btn_login": "Sign in",
    "ai_btn_cancel": "Cancel",
    "ai_btn_retry": "Try again",
    "ai_hint_claude": "Shows the same limits as claude.ai. The official CLI is downloaded from Anthropic.",
    "ai_hint_codex": "Shows Codex usage only, not ChatGPT chats. The official CLI is downloaded from OpenAI.",
    "first_title": "Welcome to Token Pet",
    "first_lead": "Choose the AIs you use. They are shown on the pill, and when needed the app installs the official CLI and opens its sign-in window.",
    "first_claude": "Claude", "first_codex": "ChatGPT (Codex)", "first_gemini": "Gemini (Antigravity)",
    "first_hint_claude": "Shows the session and weekly limits that claude.ai chats and Claude Code share.",
    "first_hint_codex": "Shows Codex usage only. OpenAI does not publish ChatGPT chat limits.",
    "first_hint_gemini": "Shows Antigravity (agy CLI and IDE) limits only. gemini.google.com chats are counted separately and are not shown.",
    "first_start": "Start", "first_later": "Later",
    "ai_hint_gemini": "Shows Antigravity limits only — separate from gemini.google.com chats.",
    "ai_gemini_guide": "Sign in in the browser, then paste the code it shows into the open window and press Enter.",
    "term_gemini_step1": "① Pick your account and sign in in the browser.",
    "term_gemini_step2": "② Copy the code the browser shows.",
    "term_gemini_step3": "③ Paste it into this window and press Enter.",
    "term_gemini_done": "✅ Done — you can close this window.",
    "term_gemini_failed": "❌ Sign-in did not finish — check the error above.",
    "term_gemini_cert_hint": "If the error above mentions certificate or x509, it is a certificate error: company security software or a proxy may be intercepting the connection.",
    "ai_unreadable": "Connected · can't read usage now",
    "ai_hint_unreadable": "You are signed in. Retrying automatically.",
    "ai_hint_cert": "Certificate error — security software or a proxy may be intercepting the connection. Retrying automatically.",
    "ai_hint_error": "Error: {err}",
    "ai_fail_unsupported": "This computer is not supported",
    "ai_fail_manifest": "The download server gave an unexpected answer",
    "ai_fail_network": "Could not reach the download server",
    "ai_fail_hash": "The downloaded file was damaged",
    "ai_fail_archive": "The downloaded file could not be unpacked",
    "ai_fail_signature": "Not signed by the expected publisher",
    "ai_fail_signcheck": "Could not check the publisher signature",
    "ai_hint_signature": "Nothing was installed. This app does not know this signature — please wait for a Token Pet update.",
    "ai_hint_signcheck": "Nothing was installed. Try again; if it repeats, please wait for a Token Pet update.",
    "ai_fail_locked": "The file is in use — close the CLI and retry",
    "ai_fail_denied": "Sign-in was declined",
    "ai_fail_timeout": "Sign-in took too long",
    "ai_fail_failed": "Sign-in did not finish",
    "codex_api_key_rejected": "⚠ Codex: OpenAI Admin API key rejected — check the key in Settings",
    "codex_api_unreachable": "⚠ Codex usage temporarily unavailable — retrying",
    "menu_install_codex": "⬇︎ Install Codex…",
    "menu_login_codex": "🔑 Sign in to Codex…",
    "r_codex": "Codex (server values)", "r_spike": "Spike now",
    "r_no_server_rows": "No server values yet — sign in to Claude Code or Codex (or set an Admin API key in API mode).",
    "r_title": "Token Pet usage report", "r_exact": "Exact mode (server values)",
    "r_reset": "reset",
    "r_last_activity": "Last activity", "r_today_cost": "Today API cost",
  },
  "ko": {
    "session": "세션", "weekly": "주간", "credit": "크레딧", "model": "모델",
    "reset_done": "리셋됨", "cd_days": "{d}d {h}h", "cd_hm": "{h}h {m}m",
    "cd_m": "{m}m", "reset_prefix": "리셋 ", "used": "사용", "exact_mode_server": "정확 모드 (서버 계산 값)", "today_api": "오늘 API",
    "loading": "조회 중…", "today": "오늘", "this_month": "이번 달", "token_expired": "토큰 만료 — Claude Code 한번 실행하면 사용량 복구",
    "need_admin_key": "우클릭 → 설정에서 Admin API 키를 입력하세요",
    "api_key_rejected": "⚠ Admin API 키가 거부됨 — 설정에서 키를 확인하세요",
    "api_unreachable": "⚠ 사용량을 잠시 가져올 수 없음 — 다시 시도하는 중",
    "scanning": "사용량을 기다리는 중…",
    "onb_install": "Claude Code 미설치",
    "onb_login": "Claude Code 로그인 필요",
    "menu_install_cc": "⬇︎ Claude Code 설치…",
    "menu_login_cc": "🔑 Claude Code 로그인…",
    "term_installing": "▶ Claude Code를 설치합니다…",
    "term_installing_codex": "▶ Codex를 설치합니다…",
    "term_need_npm": "npm 을 찾지 못했습니다 — Node.js(https://nodejs.org)를 먼저 설치한 뒤 다시 시도하세요.",
    "term_login": "▶ 로그인합니다 — 브라우저가 열리면 로그인하세요.",
    "term_done": "✅ 완료됐습니다. 이 창은 닫아도 되며, 곧 Token Pet에 사용량이 표시됩니다.",
    "menu_settings": "설정…", "menu_toggle": "사용량 필 접기/펴기",
    "menu_reset_size": "크기 원래대로", "menu_quit": "Token Pet 종료",
    "menu_roam": "화면 돌아다니기",
    "menu_autostart": "로그인 시 자동 실행",
    "menu_auto_recover": "토큰 자동 갱신",
    "menu_credit_money": "크레딧 금액으로",
    "autostart_title": "로그인 시 자동 실행",
    "autostart_approval": "macOS 승인이 필요합니다: 시스템 설정 → 일반 → 로그인 항목",
    "autostart_open_settings": "로그인 항목 열기",
    "autostart_fail": "로그인 시 자동 실행 설정을 바꾸지 못했습니다.",
    "autostart_unavailable": "로그인 시 자동 실행 (여기서는 사용 불가)",
    "menu_uninstall": "완전 삭제…",
    "menu_pets": "펫", "pet_default": "고양이 🐱",
    "pet_add": "➕ 펫 추가… (폴더 열기)",
    "unin_title": "Token Pet을 완전히 삭제할까요?",
    "unin_body": ("앱과 모든 설정을 지웁니다:\n\n{items}\n\n"
                  "Claude Code 로그인과 데이터(~/.claude)는 건드리지 않습니다.\n"
                  "되돌릴 수 없습니다."),
    "unin_ok": "삭제", "unin_cancel": "취소",
    "unin_fail": "삭제 실패. Token Pet을 휴지통으로 직접 옮겨주세요.",
    "unin_devmode": ("설치된 앱이 아니라 소스에서 실행 중이라 지울 앱이 없습니다. "
                     "설정 파일은 삭제했습니다."),
    "menu_update": "⬆︎ 새 버전 v{v} 설치",
    "menu_check_update": "⬆︎ 업데이트 확인…",
    "upd_title": "Token Pet 업데이트",
    "upd_current": "최신 버전입니다 (v{v}).",
    "upd_failed": "업데이트를 확인하지 못했습니다. 잠시 후 다시 시도하세요.",
    "upd_install_failed": "업데이트를 설치하지 못했습니다. 잠시 후 다시 시도하세요.",
    "upd_busy": "이미 업데이트를 확인하는 중입니다.",
    "settings_title": "Token Pet 설정", "s_data_source": "데이터 소스",
    "s_mode_sub": "구독 (로그인 계정)", "s_mode_api": "API (Admin API 비용)",
    "s_spike_sens": "급증 알림 민감도", "s_sens_high": "민감 (조금만 써도 경보)",
    "s_sens_normal": "보통", "s_sens_low": "둔감 (많이 써야 경보)",
    "s_greet": "마우스가 가까이 오면 인사하기", "s_sec_alerts": "알림", "s_reset_react": "주간·모델별 리셋에도 반응", "s_leftover_alert": "리셋 전에 한도가 많이 남았으면 한 번 손 흔들기", "s_leftover_hours": "리셋 몇 시간 전", "s_leftover_pct": "사용률 몇 % 이하", "s_err_leftover": "리셋 몇 시간 전은 0 보다 크고 168 이하, 사용률은 0~100 이어야 합니다.", "s_usage_bubble": "토큰 소비가 평소보다 빠르면 말풍선으로 알리기", "s_usage_bubble_mult": "평소의 몇 배부터", "s_err_bubble": "배수는 1 보다 크고 10 이하여야 합니다.", "bubble_fast": "{provider} 토큰 소비가 평소보다 빨라요", "bubble_santa": "산타 펫 받으러 가기", "menu_santa": "🎅 산타 펫 받으러 가기", "s_admin_key": "Admin API 키",
    "s_wait_sec": "베타", "s_session_beta": "Claude Code 세션 알림 (Beta)", "s_wait_alert": "승인 대기 알림",
    "s_done_alert": "작업 끝 알림",
    "s_wait_note": "켜면 ~/.claude/settings.json 과 Orca 프로필 설정(모두 {n}개)의 \"hooks\" 에 아래 Token Pet 줄을 넣고, 끄면 그 줄만 뺍니다. 이 앱에는 이벤트 종류, 세션 구분 값, 세션이 도는 곳만 보냅니다.",
    "sess_where_unknown": "이 세션은 어디 있는지 몰라요", "sess_scheduled": "예약",
    "wait_n": "⏳ 대기 {n}", "done_n": "✓ 완료 {n}",
    "sess_bubble_wait": "Claude Code 가 답을 기다려요", "sess_bubble_done": "Claude Code 작업이 끝났어요",
    "sess_bubble_wait_n": "Claude Code 세션 {n}개가 답을 기다려요", "sess_bubble_done_n": "Claude Code 세션 {n}개의 작업이 끝났어요",
    "sess_bubble_mixed": "Claude Code: 답 기다림 {w} · 끝남 {d}",
    "sess_wait": "답 기다림", "sess_done": "끝남", "sess_ago_now": "방금",
    "sess_ago_min": "{n}분 전", "sess_ago_hour": "{n}시간 전",
    "s_auto_hint": "터미널 탭을 앞으로 띄우려면 시스템 설정 › 개인정보 보호 및 보안 › 자동화에서 Token Pet 을 허용하세요.",
    "menu_wait_folder": "⏳ 승인 대기 · {name}",
    "s_err_hooks": "~/.claude/settings.json 을 고칠 수 없어 저장하지 않았습니다(JSON 형식이 아닐 수 있습니다).",
    "s_budget": "API 월 예산 ($)", "s_save": "저장", "s_language": "언어",
    "s_pet": "펫",
    "s_err_title": "설정을 저장하지 못했습니다",
    "s_err_save": "설정 파일을 쓰지 못했습니다. 아무것도 바뀌지 않았습니다.",
    "s_err_budget": "API 월 예산: 0 이상 숫자를 입력하세요. 저장하지 않았습니다.",
    "s_sec_claude": "Claude Code", "s_sec_codex": "Codex",
    "s_show_in_pill": "필에 표시", "s_gauges": "보일 게이지",
    "s_gauge_session": "세션", "s_gauge_weekly": "주간",
    "s_gauge_model": "모델별", "s_gauge_credit": "크레딧",
    "s_codex_mode_sub": "구독 (로그인 계정)",
    "s_codex_mode_api": "API (OpenAI Admin 비용)",
    "s_openai_key": "OpenAI Admin API 키", "s_codex_budget": "API 월 예산 ($)",
    "s_err_codex_budget": "Codex API 월 예산: 0 이상 숫자를 입력하세요. 저장하지 않았습니다.",
    "no_providers": "표시할 제공자가 없어요 — 설정에서 Claude Code 나 Codex 를 켜세요",
    "codex_need_admin_key": "Codex: 우클릭 → 설정에서 OpenAI Admin API 키를 입력하세요",
    "codex_token_expired": "Codex 토큰 만료 — codex 한번 실행하면 사용량 복구",
    "gemini": "Gemini", "gemini_group": "Claude·GPT",
    "menu_gemini_login": "🔑 Gemini 로그인(agy)…",
    "s_sec_gemini": "Gemini (Antigravity)", "s_gauge_group": "Claude·GPT",
    # 설정 "AI 연결" — 세 CLI 를 앱 안에서 받고 로그인(계약 v7-I)
    "ai_sec": "AI 연결",
    "ai_not_installed": "설치 안 됨",
    "ai_need_login": "로그인 필요",
    "ai_connected": "연결됨",
    "ai_downloading": "받는 중 {pct}%",
    "ai_verifying": "확인 중",
    "ai_login_browser": "브라우저에서 로그인하세요",
    "ai_login_paste": "열린 창에 붙여 넣으세요",
    "ai_btn_install": "설치",
    "ai_btn_login": "로그인",
    "ai_btn_cancel": "취소",
    "ai_btn_retry": "다시 시도",
    "ai_hint_claude": "claude.ai 와 같은 한도를 보여 줍니다. 공식 CLI 를 Anthropic 서버에서 받습니다.",
    "ai_hint_codex": "ChatGPT 대화가 아니라 Codex 사용량만 보여 줍니다. 공식 CLI 를 OpenAI 서버에서 받습니다.",
    "first_title": "Token Pet 시작하기",
    "first_lead": "쓰는 AI 를 고르세요. 고른 AI 는 필에 보이고, 필요하면 앱이 공식 CLI 를 설치하고 로그인 창을 띄웁니다.",
    "first_claude": "Claude", "first_codex": "ChatGPT (Codex)", "first_gemini": "Gemini (Antigravity)",
    "first_hint_claude": "claude.ai 채팅과 Claude Code 가 함께 쓰는 세션·주간 한도가 보입니다.",
    "first_hint_codex": "Codex 사용량만 보입니다. ChatGPT 채팅 한도는 OpenAI 가 공개하지 않습니다.",
    "first_hint_gemini": "Antigravity(agy CLI·IDE) 한도만 보입니다. gemini.google.com 채팅 사용량은 따로라 보이지 않습니다.",
    "first_start": "시작", "first_later": "나중에",
    "ai_hint_gemini": "Antigravity 한도만 보여 줍니다. gemini.google.com 채팅과는 별개입니다.",
    "ai_gemini_guide": "브라우저에서 로그인하고, 코드가 나오면 열린 창에 붙여 넣은 뒤 Enter 를 누르세요.",
    "term_gemini_step1": "① 브라우저에서 계정을 고르고 로그인하세요.",
    "term_gemini_step2": "② 브라우저에 나온 코드를 복사하세요.",
    "term_gemini_step3": "③ 이 창에 붙여 넣고 Enter 를 누르세요.",
    "term_gemini_done": "✅ 완료 — 창을 닫아도 됩니다.",
    "term_gemini_failed": "❌ 로그인하지 못했어요 — 위 오류를 확인하세요.",
    "term_gemini_cert_hint": "위 오류에 certificate 나 x509 가 있으면 인증서 오류예요: 회사 보안 프로그램·프록시가 연결을 가로채고 있을 수 있어요.",
    "ai_unreadable": "연결됨 · 지금은 사용량을 못 읽음",
    "ai_hint_unreadable": "로그인돼 있어요. 자동으로 다시 읽습니다.",
    "ai_hint_cert": "인증서 오류 — 회사 보안 프로그램·프록시가 연결을 가로채고 있을 수 있어요. 자동으로 다시 읽습니다.",
    "ai_hint_error": "오류: {err}",
    "ai_fail_unsupported": "이 컴퓨터는 지원하지 않습니다",
    "ai_fail_manifest": "받는 서버의 답이 예상과 다릅니다",
    "ai_fail_network": "받는 서버에 연결하지 못했습니다",
    "ai_fail_hash": "받은 파일이 손상됐습니다",
    "ai_fail_archive": "받은 파일을 풀지 못했습니다",
    "ai_fail_signature": "제작사 서명이 예상과 다릅니다",
    "ai_fail_signcheck": "제작사 서명을 확인하지 못했습니다",
    "ai_hint_signature": "설치하지 않았습니다. 앱이 아는 서명과 달라요. Token Pet 업데이트를 기다려 주세요.",
    "ai_hint_signcheck": "설치하지 않았습니다. 다시 시도해도 같으면 Token Pet 업데이트를 기다려 주세요.",
    "ai_fail_locked": "파일이 사용 중입니다 — CLI 를 닫고 다시 시도하세요",
    "ai_fail_denied": "로그인이 거부됐습니다",
    "ai_fail_timeout": "로그인 시간이 지났습니다",
    "ai_fail_failed": "로그인이 끝나지 않았습니다",
    "codex_api_key_rejected": "⚠ Codex: OpenAI Admin API 키가 거부됨 — 설정에서 키를 확인하세요",
    "codex_api_unreachable": "⚠ Codex 사용량을 잠시 가져올 수 없음 — 다시 시도하는 중",
    "menu_install_codex": "⬇︎ Codex 설치…",
    "menu_login_codex": "🔑 Codex 로그인…",
    "r_codex": "Codex (서버 계산 값)", "r_spike": "지금 급증",
    "r_no_server_rows": "아직 서버 값이 없어요 — Claude Code 또는 Codex 에 로그인하세요(API 모드면 Admin API 키를 넣으세요).",
    "r_title": "Token Pet 사용량 리포트", "r_exact": "정확 모드 (서버 계산 값)",
    "r_reset": "리셋",
    "r_last_activity": "마지막 활동", "r_today_cost": "오늘 API 비용",
  },
  "ja": {
    "session": "セッション", "weekly": "週間", "credit": "クレジット", "model": "モデル",
    "reset_done": "リセット済み", "cd_days": "{d}d {h}h", "cd_hm": "{h}h {m}m",
    "cd_m": "{m}m", "reset_prefix": "リセット ", "used": "使用", "exact_mode_server": "正確モード（サーバー値）", "today_api": "本日API",
    "loading": "取得中…", "today": "今日", "this_month": "今月", "token_expired": "トークン期限切れ — Claude Code を一度実行すると使用量が復帰",
    "need_admin_key": "右クリック → 設定で Admin API キーを入力してください",
    "api_key_rejected": "⚠ Admin API キーが拒否されました — 設定でキーを確認してください",
    "api_unreachable": "⚠ 使用量を一時的に取得できません — 再試行中",
    "scanning": "使用量を待っています…",
    "onb_install": "Claude Code 未インストール",
    "onb_login": "Claude Code ログインが必要",
    "menu_install_cc": "⬇︎ Claude Code をインストール…",
    "menu_login_cc": "🔑 Claude Code にログイン…",
    "term_installing": "▶ Claude Code をインストールします…",
    "term_installing_codex": "▶ Codex をインストールします…",
    "term_need_npm": "npm が見つかりません — 先に Node.js (https://nodejs.org) をインストールしてから、もう一度お試しください。",
    "term_login": "▶ ログインします — ブラウザが開いたらログインしてください。",
    "term_done": "✅ 完了しました。このウィンドウは閉じて構いません。まもなく使用量が表示されます。",
    "menu_settings": "設定…", "menu_toggle": "使用量ピルの表示/非表示",
    "menu_reset_size": "サイズを元に戻す", "menu_quit": "Token Pet を終了",
    "menu_roam": "画面を歩き回る",
    "menu_autostart": "サインイン時に自動起動",
    "menu_auto_recover": "トークン自動更新",
    "menu_credit_money": "クレジットを金額で",
    "autostart_title": "サインイン時に自動起動",
    "autostart_approval": "macOS の承認が必要です: システム設定 → 一般 → ログイン項目",
    "autostart_open_settings": "ログイン項目を開く",
    "autostart_fail": "サインイン時の起動設定を変更できませんでした。",
    "autostart_unavailable": "サインイン時に自動起動（ここでは利用不可）",
    "menu_uninstall": "完全に削除…",
    "menu_pets": "ペット", "pet_default": "ネコ 🐱",
    "pet_add": "➕ ペットを追加…（フォルダを開く）",
    "unin_title": "Token Pet を完全に削除しますか？",
    "unin_body": ("アプリとすべての設定を削除します:\n\n{items}\n\n"
                  "Claude Code のログインとデータ (~/.claude) には触れません。\n"
                  "元に戻せません。"),
    "unin_ok": "削除", "unin_cancel": "キャンセル",
    "unin_fail": "削除に失敗しました。Token Pet を手動でゴミ箱に移動してください。",
    "unin_devmode": ("インストール済みアプリではなくソースから実行中のため、"
                     "削除するアプリはありません。設定ファイルは削除しました。"),
    "menu_update": "⬆︎ 新バージョン v{v} をインストール",
    "menu_check_update": "⬆︎ アップデートを確認…",
    "upd_title": "Token Pet アップデート",
    "upd_current": "最新バージョンです (v{v})。",
    "upd_failed": "アップデートを確認できませんでした。しばらくしてからもう一度お試しください。",
    "upd_install_failed": "アップデートをインストールできませんでした。しばらくしてからもう一度お試しください。",
    "upd_busy": "すでにアップデートを確認中です。",
    "settings_title": "Token Pet 設定", "s_data_source": "データソース",
    "s_mode_sub": "サブスク (ログイン中)", "s_mode_api": "API (Admin API コスト)",
    "s_spike_sens": "急増アラート感度", "s_sens_high": "高 (少しの使用でも警告)",
    "s_sens_normal": "普通", "s_sens_low": "低 (大量使用時のみ警告)",
    "s_greet": "マウスが近づいたら手を振る", "s_sec_alerts": "通知", "s_reset_react": "週間・モデル別のリセットにも反応", "s_leftover_alert": "リセット前に上限が多く残っていたら一度手を振る", "s_leftover_hours": "リセットの何時間前", "s_leftover_pct": "使用率が何%以下", "s_err_leftover": "リセットの何時間前は0より大きく168以下、使用率は0〜100にしてください。", "s_usage_bubble": "トークン消費がいつもより速いと吹き出しで知らせる", "s_usage_bubble_mult": "いつもの何倍から", "s_err_bubble": "倍率は1より大きく10以下にしてください。", "bubble_fast": "{provider}のトークン消費がいつもより速いです", "bubble_santa": "サンタペットをもらいに行く", "menu_santa": "🎅 サンタペットをもらいに行く", "s_admin_key": "Admin API キー",
    "s_wait_sec": "ベータ", "s_session_beta": "Claude Code セッション通知 (Beta)", "s_wait_alert": "承認待ちを知らせる",
    "s_done_alert": "作業の完了を知らせる",
    "s_wait_note": "オンにすると ~/.claude/settings.json と Orca プロファイル(計{n}件)の \"hooks\" に下の Token Pet の行を追加し、オフにするとその行だけを削除します。このアプリにはイベントの種類、セッション識別子、実行場所だけを送ります。",
    "sess_where_unknown": "このセッションの場所がわかりません", "sess_scheduled": "予約",
    "wait_n": "⏳ 待ち {n}", "done_n": "✓ 完了 {n}",
    "sess_bubble_wait": "Claude Code が返事を待っています", "sess_bubble_done": "Claude Code の作業が終わりました",
    "sess_bubble_wait_n": "Claude Code のセッション{n}件が返事を待っています", "sess_bubble_done_n": "Claude Code のセッション{n}件が終わりました",
    "sess_bubble_mixed": "Claude Code: 待ち {w} · 完了 {d}",
    "sess_wait": "返事待ち", "sess_done": "完了", "sess_ago_now": "たった今",
    "sess_ago_min": "{n}分前", "sess_ago_hour": "{n}時間前",
    "s_auto_hint": "ターミナルのタブを前面に出すには、システム設定 › プライバシーとセキュリティ › オートメーションで Token Pet を許可してください。",
    "menu_wait_folder": "⏳ 承認待ち · {name}",
    "s_err_hooks": "~/.claude/settings.json を変更できなかったため保存しませんでした（JSON 形式でない可能性があります）。",
    "s_budget": "API 月次予算 ($)", "s_save": "保存", "s_language": "言語",
    "s_pet": "ペット",
    "s_err_title": "設定を保存できませんでした",
    "s_err_save": "設定ファイルを書き込めませんでした。何も変更していません。",
    "s_err_budget": ("API 月次予算: 0 以上の数値を入力してください。"
                     "保存していません。"),
    "s_sec_claude": "Claude Code", "s_sec_codex": "Codex",
    "s_show_in_pill": "ピルに表示", "s_gauges": "表示するゲージ",
    "s_gauge_session": "セッション", "s_gauge_weekly": "週間",
    "s_gauge_model": "モデル別", "s_gauge_credit": "クレジット",
    "s_codex_mode_sub": "サブスク (ログイン中)",
    "s_codex_mode_api": "API (OpenAI Admin コスト)",
    "s_openai_key": "OpenAI Admin API キー", "s_codex_budget": "API 月次予算 ($)",
    "s_err_codex_budget": ("Codex API 月次予算: 0 以上の数値を入力してください。"
                           "保存していません。"),
    "no_providers": "表示するプロバイダがありません — 設定で Claude Code か Codex をオンにしてください",
    "codex_need_admin_key": "Codex: 右クリック → 設定で OpenAI Admin API キーを入力してください",
    "codex_token_expired": "Codex トークン期限切れ — codex を一度実行すると使用量が復帰",
    "gemini": "Gemini", "gemini_group": "Claude·GPT",
    "menu_gemini_login": "🔑 Gemini にログイン(agy)…",
    "s_sec_gemini": "Gemini (Antigravity)", "s_gauge_group": "Claude·GPT",
    # 설정 "AI 연결" — 세 CLI 를 앱 안에서 받고 로그인(계약 v7-I)
    "ai_sec": "AI 接続",
    "ai_not_installed": "未インストール",
    "ai_need_login": "ログインが必要",
    "ai_connected": "接続済み",
    "ai_downloading": "ダウンロード中 {pct}%",
    "ai_verifying": "確認中",
    "ai_login_browser": "ブラウザでログインしてください",
    "ai_login_paste": "開いたウィンドウに貼り付けてください",
    "ai_btn_install": "インストール",
    "ai_btn_login": "ログイン",
    "ai_btn_cancel": "キャンセル",
    "ai_btn_retry": "再試行",
    "ai_hint_claude": "claude.ai と同じ上限を表示します。公式 CLI を Anthropic のサーバーから取得します。",
    "ai_hint_codex": "ChatGPT の会話ではなく Codex の使用量だけを表示します。公式 CLI を OpenAI から取得します。",
    "first_title": "Token Pet をはじめる",
    "first_lead": "使っている AI を選んでください。選んだ AI はピルに表示され、必要ならアプリが公式 CLI をインストールしてサインイン画面を開きます。",
    "first_claude": "Claude", "first_codex": "ChatGPT (Codex)", "first_gemini": "Gemini (Antigravity)",
    "first_hint_claude": "claude.ai のチャットと Claude Code が共有するセッション・週間の上限を表示します。",
    "first_hint_codex": "Codex の使用量だけを表示します。ChatGPT のチャット上限は OpenAI が公開していません。",
    "first_hint_gemini": "Antigravity(agy CLI・IDE)の上限だけを表示します。gemini.google.com のチャットは別枠のため表示されません。",
    "first_start": "開始", "first_later": "あとで",
    "ai_hint_gemini": "Antigravity の上限だけを表示します。gemini.google.com のチャットとは別です。",
    "ai_gemini_guide": "ブラウザでログインし、表示されたコードを開いたウィンドウに貼り付けて Enter を押してください。",
    "term_gemini_step1": "① ブラウザでアカウントを選んでログインしてください。",
    "term_gemini_step2": "② ブラウザに表示されたコードをコピーしてください。",
    "term_gemini_step3": "③ このウィンドウに貼り付けて Enter を押してください。",
    "term_gemini_done": "✅ 完了 — このウィンドウは閉じて構いません。",
    "term_gemini_failed": "❌ ログインできませんでした — 上のエラーを確認してください。",
    "term_gemini_cert_hint": "上のエラーに certificate や x509 とあれば証明書エラーです。会社のセキュリティソフトやプロキシが接続を傍受している可能性があります。",
    "ai_unreadable": "接続済み · 今は使用量を読めません",
    "ai_hint_unreadable": "ログイン済みです。自動で読み直します。",
    "ai_hint_cert": "証明書エラー — セキュリティソフトやプロキシが接続を傍受している可能性があります。自動で読み直します。",
    "ai_hint_error": "エラー: {err}",
    "ai_fail_unsupported": "このコンピューターには対応していません",
    "ai_fail_manifest": "ダウンロードサーバーの応答が想定と違います",
    "ai_fail_network": "ダウンロードサーバーに接続できません",
    "ai_fail_hash": "ダウンロードしたファイルが壊れています",
    "ai_fail_archive": "ダウンロードしたファイルを展開できません",
    "ai_fail_signature": "発行元の署名が想定と違います",
    "ai_fail_signcheck": "発行元の署名を確認できません",
    "ai_hint_signature": "インストールしていません。想定と違う署名です。Token Pet の更新をお待ちください。",
    "ai_hint_signcheck": "インストールしていません。再試行しても同じなら、Token Pet の更新をお待ちください。",
    "ai_fail_locked": "ファイルが使用中です — CLI を閉じて再試行してください",
    "ai_fail_denied": "ログインが拒否されました",
    "ai_fail_timeout": "ログインが時間切れになりました",
    "ai_fail_failed": "ログインが完了しませんでした",
    "codex_api_key_rejected": "⚠ Codex: OpenAI Admin API キーが拒否されました — 設定でキーを確認してください",
    "codex_api_unreachable": "⚠ Codex の使用量を一時的に取得できません — 再試行中",
    "menu_install_codex": "⬇︎ Codex をインストール…",
    "menu_login_codex": "🔑 Codex にログイン…",
    "r_codex": "Codex（サーバー値）", "r_spike": "現在の急増",
    "r_no_server_rows": "サーバー値はまだありません — Claude Code または Codex にログインしてください（API モードでは Admin API キーを設定してください）。",
    "r_title": "Token Pet 使用量レポート", "r_exact": "正確モード（サーバー値）",
    "r_reset": "リセット",
    "r_last_activity": "最終アクティビティ", "r_today_cost": "本日のAPIコスト",
  },
  "es": {
    "session": "Sesión", "weekly": "Semanal", "credit": "Crédito", "model": "Modelo",
    "reset_done": "reiniciado", "cd_days": "{d}d {h}h", "cd_hm": "{h}h {m}m",
    "cd_m": "{m}m", "reset_prefix": "reinicio ", "used": "usado", "exact_mode_server": "Modo exacto (valores del servidor)", "today_api": "API hoy",
    "loading": "cargando…", "today": "Hoy", "this_month": "Este mes", "token_expired": "Token expirado — ejecuta Claude Code una vez para restaurar el uso",
    "need_admin_key": "Clic derecho → Ajustes para introducir una clave de Admin API",
    "api_key_rejected": "⚠ Clave de Admin API rechazada — revísala en Ajustes",
    "api_unreachable": "⚠ Uso no disponible temporalmente — reintentando",
    "scanning": "Esperando el uso…",
    "onb_install": "Claude Code no instalado",
    "onb_login": "Claude Code: inicia sesión",
    "menu_install_cc": "⬇︎ Instalar Claude Code…",
    "menu_login_cc": "🔑 Iniciar sesión en Claude Code…",
    "term_installing": "▶ Instalando Claude Code…",
    "term_installing_codex": "▶ Instalando Codex…",
    "term_need_npm": "No se encontró npm — instala primero Node.js (https://nodejs.org) y vuelve a intentarlo.",
    "term_login": "▶ Iniciando sesión — se abrirá el navegador, inicia sesión.",
    "term_done": "✅ Listo. Puedes cerrar esta ventana; Token Pet mostrará el uso en breve.",
    "menu_settings": "Ajustes…", "menu_toggle": "Mostrar/ocultar la píldora",
    "menu_reset_size": "Restablecer tamaño", "menu_quit": "Salir de Token Pet",
    "menu_roam": "Pasear por la pantalla",
    "menu_autostart": "Abrir al iniciar sesión",
    "menu_auto_recover": "Auto-renovar token",
    "menu_credit_money": "Créditos en importe",
    "autostart_title": "Abrir al iniciar sesión",
    "autostart_approval": "macOS necesita tu aprobación: Ajustes del Sistema → General → Ítems de inicio",
    "autostart_open_settings": "Abrir Ítems de inicio",
    "autostart_fail": "No se pudo cambiar el inicio al iniciar sesión.",
    "autostart_unavailable": "Abrir al iniciar sesión (no disponible aquí)",
    "menu_uninstall": "Desinstalar por completo…",
    "menu_pets": "Mascota", "pet_default": "Gato 🐱",
    "pet_add": "➕ Añadir mascota… (abrir carpeta)",
    "unin_title": "¿Desinstalar Token Pet?",
    "unin_body": ("Se eliminarán la app y todos sus ajustes:\n\n{items}\n\n"
                  "Tu sesión de Claude Code y sus datos (~/.claude) no se tocan.\n"
                  "Esto no se puede deshacer."),
    "unin_ok": "Eliminar", "unin_cancel": "Cancelar",
    "unin_fail": "Error al desinstalar. Arrastra Token Pet a la Papelera manualmente.",
    "unin_devmode": ("Se está ejecutando desde el código fuente, no como app "
                     "instalada. Se eliminaron los archivos de ajustes."),
    "menu_update": "⬆︎ Instalar v{v}",
    "menu_check_update": "⬆︎ Buscar actualizaciones…",
    "upd_title": "Actualización de Token Pet",
    "upd_current": "Ya tienes la última versión (v{v}).",
    "upd_failed": "No se pudo comprobar si hay actualizaciones. Inténtalo más tarde.",
    "upd_install_failed": "No se pudo instalar la actualización. Inténtalo más tarde.",
    "upd_busy": "Ya se está comprobando si hay actualizaciones.",
    "settings_title": "Ajustes de Token Pet", "s_data_source": "Fuente de datos",
    "s_mode_sub": "Suscripción", "s_mode_api": "API (coste de Admin API)",
    "s_spike_sens": "Sensibilidad de picos", "s_sens_high": "Alta (alerta con poco uso)",
    "s_sens_normal": "Normal", "s_sens_low": "Baja (alerta solo con uso alto)",
    "s_greet": "Saludar cuando el ratón se acerca", "s_sec_alerts": "Avisos", "s_reset_react": "Reaccionar también a reinicios semanales y por modelo", "s_leftover_alert": "Saludar una vez si queda mucho antes del reinicio", "s_leftover_hours": "Horas antes del reinicio", "s_leftover_pct": "Uso máximo (%)", "s_err_leftover": "Las horas antes del reinicio deben ser mayores que 0 y como máximo 168, y el porcentaje entre 0 y 100.", "s_usage_bubble": "Avisar con un bocadillo si el gasto de tokens se acelera", "s_usage_bubble_mult": "Veces lo habitual", "s_err_bubble": "El múltiplo debe ser mayor que 1 y como máximo 10.", "bubble_fast": "{provider} gasta tokens más rápido de lo habitual", "bubble_santa": "Consigue tu mascota Santa", "menu_santa": "🎅 Conseguir tu mascota Santa", "s_admin_key": "Clave de Admin API",
    "s_wait_sec": "Beta", "s_session_beta": "Avisos de sesión de Claude Code (Beta)", "s_wait_alert": "Avisar cuando espera aprobación",
    "s_done_alert": "Avisar cuando termina una tarea",
    "s_wait_note": "Añade las líneas de abajo a \"hooks\" en ~/.claude/settings.json y los perfiles de Orca ({n} archivos); al apagarlo se quitan solo esas. Envían a esta app el evento, el ID de sesión y dónde corre.",
    "sess_where_unknown": "No sé dónde está esa sesión", "sess_scheduled": "programada",
    "wait_n": "⏳ Espera {n}", "done_n": "✓ Listo {n}",
    "sess_bubble_wait": "Claude Code te está esperando", "sess_bubble_done": "Claude Code terminó su trabajo",
    "sess_bubble_wait_n": "{n} sesiones de Claude Code te esperan", "sess_bubble_done_n": "{n} sesiones de Claude Code terminaron",
    "sess_bubble_mixed": "Claude Code: espera {w} · listo {d}",
    "sess_wait": "esperándote", "sess_done": "terminado", "sess_ago_now": "ahora",
    "sess_ago_min": "hace {n} min", "sess_ago_hour": "hace {n} h",
    "s_auto_hint": "Para traer la pestaña del terminal al frente, permite Token Pet en Ajustes del Sistema › Privacidad y seguridad › Automatización.",
    "menu_wait_folder": "⏳ Esperando aprobación · {name}",
    "s_err_hooks": "No se pudo modificar ~/.claude/settings.json (puede que no sea JSON válido); no se guardó nada.",
    "s_budget": "Presupuesto API ($)", "s_save": "Guardar", "s_language": "Idioma",
    "s_pet": "Mascota",
    "s_err_title": "No se guardó la configuración",
    "s_err_save": ("No se pudo escribir el archivo de configuración. No se "
                   "cambió nada."),
    "s_err_budget": ("Presupuesto mensual de API: introduce un número mayor o "
                     "igual que 0. No se guardó nada."),
    "s_sec_claude": "Claude Code", "s_sec_codex": "Codex",
    "s_show_in_pill": "Mostrar en la píldora", "s_gauges": "Indicadores",
    "s_gauge_session": "Sesión", "s_gauge_weekly": "Semanal",
    "s_gauge_model": "Por modelo", "s_gauge_credit": "Crédito",
    "s_codex_mode_sub": "Suscripción",
    "s_codex_mode_api": "API (coste OpenAI Admin)",
    "s_openai_key": "Clave Admin de OpenAI",
    "s_codex_budget": "Presupuesto API ($)",
    "s_err_codex_budget": ("Presupuesto mensual de API de Codex: introduce un número "
                           "mayor o igual que 0. No se guardó nada."),
    "no_providers": "Nada que mostrar — activa Claude Code o Codex en Ajustes",
    "codex_need_admin_key": "Codex: clic derecho → Ajustes para introducir una clave de OpenAI Admin API",
    "codex_token_expired": "Token de Codex expirado — ejecuta codex una vez para restaurar el uso",
    "gemini": "Gemini", "gemini_group": "Claude·GPT",
    "menu_gemini_login": "🔑 Iniciar sesión en Gemini (agy)…",
    "s_sec_gemini": "Gemini (Antigravity)", "s_gauge_group": "Claude·GPT",
    # 설정 "AI 연결" — 세 CLI 를 앱 안에서 받고 로그인(계약 v7-I)
    "ai_sec": "Conexiones de IA",
    "ai_not_installed": "No instalado",
    "ai_need_login": "Falta iniciar sesión",
    "ai_connected": "Conectado",
    "ai_downloading": "Descargando {pct}%",
    "ai_verifying": "Verificando",
    "ai_login_browser": "Inicia sesión en el navegador",
    "ai_login_paste": "Pega el código en la ventana abierta",
    "ai_btn_install": "Instalar",
    "ai_btn_login": "Iniciar sesión",
    "ai_btn_cancel": "Cancelar",
    "ai_btn_retry": "Reintentar",
    "ai_hint_claude": "Muestra los mismos límites que claude.ai. La CLI oficial se descarga de Anthropic.",
    "ai_hint_codex": "Muestra solo el uso de Codex, no los chats de ChatGPT. La CLI oficial se descarga de OpenAI.",
    "first_title": "Empieza con Token Pet",
    "first_lead": "Elige las IA que usas. Se muestran en la píldora y, si hace falta, la app instala la CLI oficial y abre su ventana de inicio de sesión.",
    "first_claude": "Claude", "first_codex": "ChatGPT (Codex)", "first_gemini": "Gemini (Antigravity)",
    "first_hint_claude": "Muestra los límites de sesión y semanales que comparten los chats de claude.ai y Claude Code.",
    "first_hint_codex": "Muestra solo el uso de Codex. OpenAI no publica los límites de chat de ChatGPT.",
    "first_hint_gemini": "Muestra solo los límites de Antigravity (CLI agy e IDE). Los chats de gemini.google.com van aparte y no se muestran.",
    "first_start": "Empezar", "first_later": "Más tarde",
    "ai_hint_gemini": "Muestra solo los límites de Antigravity, aparte de los chats de gemini.google.com.",
    "ai_gemini_guide": "Inicia sesión en el navegador, pega el código que aparece en la ventana abierta y pulsa Enter.",
    "term_gemini_step1": "① Elige tu cuenta e inicia sesión en el navegador.",
    "term_gemini_step2": "② Copia el código que muestra el navegador.",
    "term_gemini_step3": "③ Pégalo en esta ventana y pulsa Enter.",
    "term_gemini_done": "✅ Listo: ya puedes cerrar esta ventana.",
    "term_gemini_failed": "❌ No se pudo iniciar sesión: revisa el error de arriba.",
    "term_gemini_cert_hint": "Si el error de arriba menciona certificate o x509, es un error de certificado: el software de seguridad de la empresa o un proxy puede estar interceptando la conexión.",
    "ai_unreadable": "Conectado · no se puede leer el uso",
    "ai_hint_unreadable": "Has iniciado sesión. Se reintenta solo.",
    "ai_hint_cert": "Error de certificado: un programa de seguridad o un proxy puede interceptar la conexión. Se reintenta solo.",
    "ai_hint_error": "Error: {err}",
    "ai_fail_unsupported": "Este equipo no es compatible",
    "ai_fail_manifest": "El servidor de descarga respondió algo inesperado",
    "ai_fail_network": "No se pudo conectar con el servidor de descarga",
    "ai_fail_hash": "El archivo descargado está dañado",
    "ai_fail_archive": "No se pudo descomprimir el archivo descargado",
    "ai_fail_signature": "La firma del editor no es la esperada",
    "ai_fail_signcheck": "No se pudo comprobar la firma del editor",
    "ai_hint_signature": "No se instaló nada. La app no conoce esta firma: espera una actualización de Token Pet.",
    "ai_hint_signcheck": "No se instaló nada. Reintenta; si se repite, espera una actualización de Token Pet.",
    "ai_fail_locked": "El archivo está en uso: cierra la CLI y reintenta",
    "ai_fail_denied": "Se rechazó el inicio de sesión",
    "ai_fail_timeout": "El inicio de sesión tardó demasiado",
    "ai_fail_failed": "El inicio de sesión no terminó",
    "codex_api_key_rejected": "⚠ Codex: clave de OpenAI Admin API rechazada — revísala en Ajustes",
    "codex_api_unreachable": "⚠ Uso de Codex no disponible por ahora — reintentando",
    "menu_install_codex": "⬇︎ Instalar Codex…",
    "menu_login_codex": "🔑 Iniciar sesión en Codex…",
    "r_codex": "Codex (valores del servidor)", "r_spike": "Pico ahora",
    "r_no_server_rows": "Aún no hay valores del servidor: inicia sesión en Claude Code o Codex (o pon una clave de Admin API en modo API).",
    "r_title": "Informe de uso de Token Pet", "r_exact": "Modo exacto (valores del servidor)",
    "r_reset": "reinicio",
    "r_last_activity": "Última actividad", "r_today_cost": "Coste de API hoy",
  },
}

# Codex 레인의 **표시 이름은 Claude 게이지와 같은 창 이름**이다 — `session` 은 5시간 창,
# `weekly` 는 7일 창이고, 그것은 제공자가 아니라 창의 성질이다. 어느 제공자의 줄인지는
# **로고가 말한다**(그래서 `Codex ` 접두사를 뺐다). 그런데 접두사를 떼면서 en/es 의
# 대소문자가 어긋나 한 필 안에 `Weekly 17%` 와 `weekly 73%` 가 같이 떴다 — 접두사를 뺀
# 이유였던 비대칭이 대소문자로 되살아난 것이다.
#
# 그래서 값을 **복사하지 않고 파생시킨다.** 늘 같아야 하는 값을 두 번 적을 이유가 없다.
# 한 번 적고 물려주면 어긋날 수가 없고, "두 값이 같은지" 보는 게이트도 필요 없어진다 —
# 게이트는 어긋난 **뒤에** 알려 주지만, 이건 어긋나지를 못한다.
#
# 키는 남긴다. `codex_*` 는 파서가 내는 **레인 식별자**이고(CODEX_LANES), 창 길이로 레인을
# 정하는 계약이 그 이름 위에 서 있다. Codex 가 Claude 에 없는 창(예: 월간)을 갖게 되면
# 그 레인만 자기 이름을 가지면 된다 — 그때 이 표에서 그 키를 빼면 그만이다.
for _lang in TR:
    for _window in ("session", "weekly"):
        TR[_lang]["codex_" + _window] = TR[_lang][_window]
    # Gemini 의 Claude·GPT 묶음도 같은 이유로 그 로케일의 `session`·`weekly` 표기를 물려받는다 — 창의
    # 이름은 제공자가 달라도 하나다(TOK-63: "5시간이 세션이잖아! 용어 통일좀 해"). Gemini 묶음의 행은
    # 접두사 없이 t("session")·t("weekly") 그대로다.
    for _window in ("session", "weekly"):
        TR[_lang]["gemini_group_" + _window] = TR[_lang]["gemini_group"] + " " + TR[_lang][_window]


# 모션별 (프레임 간격 ms, 반복, 루프 후 휴식 ms) — 평소엔 얌전히!
# 휴식 중엔 첫 프레임으로 정지. idle은 8초에 한 번만 숨쉬기/깜빡임.
STATE_CFG = {
    "idle":          (430, True,  25000),  # 25초에 한 번만 숨쉬기
    "waiting":       (340, True,  12000),  # 가끔만 꼼지락
    "failed":        (260, True,  6000),   # 패닉도 6초에 한 번만
    "waving":        (200, False, 0),      # 인사 — 한 번만
    "jumping":       (150, False, 0),      # 점프 — 한 번만
    "running-left":  (90,  True,  0),      # 달릴 때만 연속 재생
    "running-right": (90,  True,  0),
    "running":       (90,  True,  0),
    "review":        (360, True,  20000),
}
DEFAULT_CFG = (400, True, 15000)

# 소비 급증 기본 임계치(%): 최근 5분 소비가 한도의 몇 %를 넘으면 경보
# 실제 임계치 = 기본값 × RUNTIME["spike_mult"] (설정 UI의 민감도)
# 세션 1%는 활발한 정상 사용의 5분 burn과 거의 붙어 있어 오탐이 잦았다 →
# 2%로 올려 안전마진 확보. (base=활동 버킷 평균으로 2.5배 게이트도 정상화)
SPIKE_BASE = {"session": 2.0, "weekly": 0.5, "opus": 2.0,
              # Codex 레인 — Claude 의 같은 창(세션·주간)과 같은 값(사양 §3.2)
              "codex_session": 2.0, "codex_weekly": 0.5}

CONFIG_PATH = os.path.expanduser("~/.claude_pet.json")

def load_config():
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

_UNCHECKED = object()          # save_config(expect_stamp=...) 의 "확인 안 함"


def _config_stamp():
    """설정 파일의 정체(inode, mtime, 크기). 없으면 None."""
    try:
        st = os.stat(CONFIG_PATH)
        return (st.st_ino, st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def save_config(cfg, expect_stamp=_UNCHECKED):
    """설정을 원자적으로 저장한다. 성공 True / 실패 False.

    같은 디렉터리에 임시 파일을 쓰고 flush+fsync 한 뒤 os.replace 로 바꾼다.
    (다른 디렉터리에 쓰면 rename 이 원자적이지 않다.) 중간에 실패해도 기존
    파일은 그대로 남는다 — 저장이 실패했는데 설정만 반쯤 날아가는 일 방지.

    expect_stamp 를 주면 compare-and-swap 이 된다: 바꿔치기 직전에 파일이
    그 정체 그대로일 때만 쓰고, 그 사이 누가 썼으면 아무것도 하지 않고 False.
    (읽고 → 합치고 → 쓰는 사이에 남이 쓴 값을 덮어쓰는 것을 막는다.)
    """
    tmp = None
    try:
        d = os.path.dirname(CONFIG_PATH) or "."
        os.makedirs(d, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".claude_pet.", suffix=".tmp", dir=d)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cfg, f)
            f.flush()
            os.fsync(f.fileno())
        if expect_stamp is not _UNCHECKED and _config_stamp() != expect_stamp:
            return False           # 그 사이에 누가 썼다 → 덮어쓰지 않는다
        os.replace(tmp, CONFIG_PATH)
        return True
    except Exception:
        return False
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.remove(tmp)
            except Exception:
                pass


# 설정 창이 '소유'하는 키 — 저장할 때 이 키들만 디스크에 얹는다.
# x/y(드래그)·scale(크기)은 여기 없다: 그 경로들이 각자 자기 키만 쓴다.
SETTINGS_OWNED_KEYS = ("pet", "lang", "mode", "admin_key", "api_budget",
                       "spike_mult", "greet", "auto_recover", "credit_display",
                       "show_claude", "claude_gauges", "show_codex", "codex_mode",
                       "codex_gauges", "openai_admin_key", "codex_budget",
                       "show_gemini", "gemini_gauges", "session_beta", "wait_alert", "done_alert",
                       "reset_react", "usage_bubble", "usage_bubble_mult", "leftover_alert",
                       "leftover_hours", "leftover_pct")


def _config_lock_path():
    return CONFIG_PATH + ".lock"


class _config_lock:
    """설정 읽기→쓰기 전체를 감싸는 프로세스 간 잠금(flock).

    설정 파일 자체에 걸면 안 된다 — 우리 저장이 os.replace 로 inode 를 바꾸는
    순간 잠금은 사라진 옛 inode 에 남고, 다른 인스턴스가 새 inode 를 그냥
    잠글 수 있다. 그래서 절대 지우거나 바꾸지 않는 별도 파일에 건다.
    flock 은 프로세스가 죽으면 커널이 풀어 주므로 잠금이 영구히 남지 않는다
    (O_EXCL 잠금 파일은 크래시 한 번에 영영 잠긴 채로 남는다).
    """

    def __enter__(self):
        self.fd = None
        try:
            self.fd = os.open(_config_lock_path(),
                              os.O_RDWR | os.O_CREAT, 0o600)
            fcntl.flock(self.fd, fcntl.LOCK_EX)
        except OSError:
            if self.fd is not None:
                os.close(self.fd)
                self.fd = None      # 잠글 수 없어도 저장은 진행(CAS 가 남는다)
        return self

    def __exit__(self, *exc):
        if self.fd is not None:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_UN)
            finally:
                os.close(self.fd)
        return False


CONFIG_MERGE_RETRIES = 4


def merge_config_updates(updates):
    """디스크의 최신 설정을 다시 읽어 updates 만 얹어 저장한다 → (ok, merged).

    설정 dict 는 앱 시작 때 한 번 읽은 스냅샷이라, 통째로 다시 쓰면 그 뒤에
    다른 경로(다른 인스턴스/외부 편집)가 바꾼 키가 옛 값으로 되돌아간다
    (lost update). 드래그는 x/y, 크기는 scale, 펫 교체는 pet, 설정 창은 자기
    필드만 넘기고, 나머지 키는 디스크에 있는 최신 값을 그대로 살린다.

    실제로 보장하는 것만 적는다(넘겨짚은 보장은 다음 사람이 그대로 믿는다):
      · os.replace  : 찢어진 파일(쓰다 만 JSON)은 생기지 않는다 — 보장.
      · flock       : ClaudePet 인스턴스끼리는 상호 배제된다 — 보장.
                      단, 이 잠금을 따르는 쪽에만 해당한다.
      · CAS + 재시도: 잠금을 따르지 않는 쪽(외부 편집기 등)이 읽기와 쓰기 사이에
                      쓴 값을 '대체로' 살려 낸다 — best-effort 이지 보장이 아니다.
                      확인과 replace 사이는 여전히 남고, 재시도 횟수도 유한하다.
    """
    merged = None
    with _config_lock():
        for _ in range(CONFIG_MERGE_RETRIES):
            stamp = _config_stamp()
            merged = dict(load_config())
            merged.update(updates)      # UI 가 가진 키는 UI 가 이긴다
            if save_config(merged, expect_stamp=stamp):
                return True, merged
    return False, None


# ─────────────── 설정값 검증 (설정 창 저장 전) ───────────────
# 받아들이는 숫자 표기: 부호 + 숫자 + (소수점 숫자). 지수(1e999999999)도,
# 자릿수 구분/오타로 섞인 기호(8,5 · 1%2)도 받지 않는다. 예전처럼 ','·'%'를
# 그냥 빼 버리면 "8,5"가 85로, "1%2"가 12로 조용히 둔갑했다.
_NUM_RE = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)$")
_MAX_NUM_DIGITS = 18            # 상식 밖 자릿수는 입력 실수로 본다


def _to_decimal(raw):
    """설정 창 입력 → Decimal. 허용 표기가 아니면 None."""
    txt = str(raw).strip()
    if not txt or not _NUM_RE.match(txt):
        return None
    if sum(ch.isdigit() for ch in txt) > _MAX_NUM_DIGITS:
        return None
    try:
        v = Decimal(txt)
    except (InvalidOperation, ValueError, ArithmeticError):
        return None
    if not v.is_finite():          # 방어적 — 위 정규식이면 이미 유한하다
        return None
    return v


def _budget_value(raw):
    """예산 칸 → 0 이상의 float, 아니면 None. 이상한 값을 0 으로 떨어뜨리지 않는다 —
    사용자는 저장했다고 믿는데 다른 값이 들어가 있는 것이 제일 나쁜 모양이다."""
    b = _to_decimal(raw)
    if b is None or b < 0:
        return None
    return float(b)


# 게이지 분류 — 설정의 체크박스와 필의 필터가 같은 이름을 쓴다(claude_gauge_class 참조).
CLAUDE_GAUGES = ("session", "weekly", "model", "credit")
CODEX_GAUGES = ("session", "weekly")
GEMINI_GAUGES = ("session", "weekly", "group")
# 1.2.1 까지 저장된 Gemini 게이지 이름 → 지금 이름. "gemini"(대표 한 줄)와 "limits"(한도마다)는 둘 다
# Gemini 묶음의 세션 + 주간이다 — 업데이트한 사용자의 줄이 사라지지 않는다.
GEMINI_GAUGE_LEGACY = {"gemini": ("session", "weekly"), "limits": ("session", "weekly")}
# 게이지 값이 목록이 아닐 때(손으로 고친 설정) 쓰는 기본값. Claude·Codex 는 전부, Gemini 는 세션 + 주간 —
# 기본값 RUNTIME["gemini_gauges"] 와 같다(Claude·GPT 묶음이 망가진 설정 하나로 쏟아지지 않게).
PROVIDER_GAUGE_DEFAULTS = {"claude": CLAUDE_GAUGES, "codex": CODEX_GAUGES, "gemini": ("session", "weekly")}


def _gauge_list(value, allowed):
    """폼의 게이지 선택 → allowed 순서의 리스트. 모르는 이름은 버린다(빈 리스트도 유효)."""
    chosen = set(value) if isinstance(value, (list, tuple, set)) else set()
    return [g for g in allowed if g in chosen]


def _gemini_gauge_list(value):
    """Gemini 게이지 선택 → GEMINI_GAUGES 순서의 리스트. 옛 이름(GEMINI_GAUGE_LEGACY)은 지금 이름으로 읽는다."""
    chosen = set()
    for g in value if isinstance(value, (list, tuple, set)) else ():
        if isinstance(g, str):
            chosen.update(GEMINI_GAUGE_LEGACY.get(g, (g,)))
    return _gauge_list(chosen, GEMINI_GAUGES)


# ─────────── 설정 저장 트랜잭션 (AppKit 없이 검증 가능) ───────────
# 폼에서 읽은 '문자열/기본형'만으로 계획을 세우고, 그 계획이 통째로 성공했을
# 때만 반영한다. 창(위젯)에 붙어 있으면 전체 원자성·상태 갱신·창 수명주기를
# 시험할 수가 없어서, 검증과 반영을 이렇게 떼어 놓는다.
# 폼 키: pet, lang, mode, admin_key, api_budget, spike_mult, greet,
#        show_claude, claude_gauges, show_codex, codex_mode, codex_gauges,
#        openai_admin_key, codex_budget, show_gemini, gemini_gauges, reset_react, usage_bubble,
#        leftover_alert, leftover_hours, leftover_pct
def plan_settings_save(base_cfg, form):
    """폼 → (plan, error). 전부 통과해야 plan 이 나온다(부분 적용은 존재 불가).

    plan = {"updates": {설정 창이 소유한 키만}, "pet": 선택된 펫 id 또는 None}
    error 가 있으면 plan 은 None 이고, 호출자는 아무것도 건드리지 않은 채
    창을 열어 둔다. 예외는 던지지 않는다 — 거절은 반환값이다.

    로그는 읽지 않는다. 사용량 숫자는 언제나 서버 값이라 역산할 한도가 없다(사양 §1).
    옛 한도·모델·주간 리셋 키는 소유하지 않으므로 updates 에 실리지 않고, 디스크에
    남아 있던 값은 merge_config_updates 가 그대로 둔다.
    """
    form = form or {}
    api_budget = _budget_value(form.get("api_budget", ""))
    if api_budget is None:
        return None, t("s_err_budget")
    codex_budget = _budget_value(form.get("codex_budget", ""))
    if codex_budget is None:
        return None, t("s_err_codex_budget")
    # 남는 한도 알림(TOK-93)의 두 값 — 폼에 있을 때만 본다. 하나라도 못 쓰면 저장 전체를 거절한다(예산과 같다).
    leftover = {}
    if "leftover_hours" in form or "leftover_pct" in form:
        hours = _leftover_form_value(form.get("leftover_hours", LEFTOVER_HOURS), 0.0,
                                     LEFTOVER_MAX_HOURS, True)
        pct = _leftover_form_value(form.get("leftover_pct", LEFTOVER_PCT), 0.0, 100.0, False)
        if hours is None or pct is None:
            return None, t("s_err_leftover")
        leftover = {"leftover_hours": hours, "leftover_pct": pct}
    # 토큰 소비 말풍선(TOK-118)의 배수 — 1 보다 크고 10 이하. 못 쓰면 저장 전체를 거절한다.
    if "usage_bubble_mult" in form:
        try:
            mult = float(str(form.get("usage_bubble_mult")).strip())
        except (TypeError, ValueError):
            mult = None
        if mult is None or not math.isfinite(mult) or not (BURN_MULT_MIN < mult <= BURN_MULT_MAX):
            return None, t("s_err_bubble")
        leftover["usage_bubble_mult"] = mult
    # 설정 창이 소유한 키만 가져온다 — 통째로 쓰면 드래그(x/y)·크기(scale)가
    # 그 사이 디스크에 쓴 값을 시작 스냅샷으로 되돌린다.
    draft = {k: base_cfg[k] for k in SETTINGS_OWNED_KEYS if k in base_cfg}
    for key in ("lang", "spike_mult", "admin_key", "openai_admin_key"):
        if key in form:
            draft[key] = form[key]
    for key in ("mode", "codex_mode"):
        if key in form:
            draft[key] = "api" if form[key] == "api" else "sub"
    for key in ("greet", "show_claude", "show_codex", "show_gemini", "session_beta", "wait_alert", "done_alert",
                "reset_react", "usage_bubble", "leftover_alert"):
        if key in form:
            draft[key] = bool(form[key])
    # 베타를 처음 켰는데 두 알림이 모두 꺼져 있으면 둘 다 켠다 — 켜고도 아무 일이 없는 상태를 만들지 않는다(TOK-127).
    if (form.get("session_beta") and not config_bool(base_cfg.get("session_beta"), False)
            and not (config_bool(draft.get("wait_alert"), False) or config_bool(draft.get("done_alert"), False))):
        draft["wait_alert"] = draft["done_alert"] = True
    if "claude_gauges" in form:
        draft["claude_gauges"] = _gauge_list(form["claude_gauges"], CLAUDE_GAUGES)
    if "codex_gauges" in form:
        draft["codex_gauges"] = _gauge_list(form["codex_gauges"], CODEX_GAUGES)
    if "gemini_gauges" in form:
        draft["gemini_gauges"] = _gemini_gauge_list(form["gemini_gauges"])
    if form.get("pet"):
        draft["pet"] = form["pet"]
    draft["api_budget"] = api_budget
    draft["codex_budget"] = codex_budget
    draft.update(leftover)
    return {"updates": draft, "pet": form.get("pet") or None}, None


def apply_settings_plan(plan, cfg, apply_fn=None, set_pet_fn=None, prev_pet=None):
    """계획을 실제로 반영한다 → (ok, merged).

    디스크 기록이 성공한 뒤에야 cfg 를 건드린다. 실패하면 cfg 는 한 글자도
    바뀌지 않고 (False, None) — 창을 닫지 않고 오류만 보여 주면 된다.
    """
    if not plan:
        return False, None
    ok, merged = merge_config_updates(plan["updates"])
    if not ok:
        return False, None
    cfg.clear()
    cfg.update(merged)              # 메모리 설정을 디스크와 일치시킨다
    if apply_fn is not None:
        apply_fn(cfg)
    pet = plan.get("pet")
    if pet and pet != prev_pet and set_pet_fn is not None:
        set_pet_fn(pet)             # 라이브 교체는 바뀐 경우에만
    return True, merged

# ─────────────────────── Claude Code 세션 알림 (TOK-95) ───────────────────────
# 설정에서 켤 때만 ~/.claude/settings.json 의 "hooks" 에 Token Pet 줄을 넣고, 끄거나 완전 삭제할 때
# 그 줄만 뺀다. 다른 훅·설정은 바이트 단위로 그대로 둔다 — 파일을 다시 직렬화하지 않고, 넣은
# 글자만 넣고 그 글자만 지운다(_wait_hooks_edit). 훅 명령은 앱 경로를 담지 않는다(sh·nc 또는
# PowerShell 뿐) — 앱이 지워지고 줄이 남아도 없는 명령을 부르지 않고, 받는 쪽이 없는 UDP 하나로 끝난다.
#
# 훅 → 앱 통로: 127.0.0.1 UDP 한 줄 "tokenpet1 <종류> <세션 id>". 받는 값은 이 둘뿐이다 —
# 프롬프트·명령·폴더·대화는 훅 안에서 버리고 보내지 않는다. 앱은 세션 id 를 메모리에서만 세고
# 파일에 남기지 않는다(WaitBoard). 모든 훅은 "async": true(Claude Code 가 기다리지 않는다)이고
# 명령은 언제나 exit 0 이라, 앱이 꺼져 있거나 통로가 막혀도 Claude Code 를 막거나 늦추지 않는다.
#
# 이벤트(Claude Code 2.1.346 의 문서와 동작으로 확인, 2026-12-13):
#   PermissionRequest            권한 대화가 뜨는 순간 → wait
#   Notification(permission_prompt|elicitation_dialog|elicitation_url_dialog)
#                                승인·입력을 6초쯤 기다렸다(샌드박스 네트워크 요청 포함) → wait
#   PostToolBatch                도구 묶음이 끝났다(허용·거부 모두) → resume
#   UserPromptSubmit / Interrupt / StopFailure   다시 움직이거나 턴이 끝났다 → resume
#   Stop                         Claude 가 응답을 끝냈다 → done
#   SessionEnd                   세션이 끝났다 → end
WAIT_HOOK_PORT = 47615
WAIT_HOOK_MAGIC = "tokenpet1"
WAIT_HOOK_MARK = "token-pet-hook"      # 우리가 넣은 명령마다 들어 있는 표식 — 뺄 때 이것으로 찾는다
WAIT_HOOK_TIMEOUT = 5                  # 초. async 라 Claude Code 가 기다리지는 않는다
WAIT_KINDS = ("wait", "resume", "done", "end")
WAIT_HOOK_EVENTS = (
    ("PermissionRequest", None, "wait"),
    ("Notification", "permission_prompt|elicitation_dialog|elicitation_url_dialog", "wait"),
    ("PostToolBatch", None, "resume"),
    ("UserPromptSubmit", None, "resume"),
    ("Interrupt", None, "resume"),
    ("StopFailure", None, "resume"),
    ("Stop", None, "done"),
    ("SessionEnd", None, "end"),
)
WAIT_GRACE_SEC = 10        # 이 안에 풀리면 보이지 않는다(터미널 앞에서 바로 누른 경우)
WAIT_REWAVE_SEC = 180      # 대기가 풀릴 때까지 이 간격으로 다시 손을 흔든다
WAIT_PEEK_SEC = 8          # 접힌 필을 잠시 펼쳐 보이는 시간
DONE_SHOW_SEC = 180        # "끝남 N" 을 두는 시간
WAIT_MAX_SESSIONS = 64     # 기억하는 세션 수 상한(메모리만)
_WAIT_SID_RE = re.compile(r"[A-Za-z0-9_-]{1,128}")
WAIT_FOLDER_MAX = 40           # 메뉴에 보일 폴더 이름의 최대 글자 수(넘으면 …)
WAIT_FOLDER_MENU_MAX = 8       # 메뉴 맨 위에 올릴 폴더 줄 수 상한
WAIT_FOLDER_SCAN_BYTES = 65536 # 기록 파일의 끝(없으면 앞)에서 cwd 를 찾을 때 읽는 양
_WAIT_MSG_RE = re.compile(r"tokenpet1 (wait|resume|done|end) ([A-Za-z0-9_-]{1,128})")
# 새 형식(TOK-118): 세션이 어디서 도는지도 함께 — Orca 터미널 handle, 터미널 앱(TERM_PROGRAM), 제어 터미널
# (macOS 는 ps 의 tty 이름, Windows 는 "p<Claude Code 프로세스 번호>"). 모르면 "-". 메모리에서만 쓴다.
WAIT_HOOK_MAGIC2 = "tokenpet2"
_WAIT_MSG2_RE = re.compile(r"tokenpet2 (wait|resume|done|end) ([A-Za-z0-9_-]{1,128}) "
                           r"(-|[A-Za-z0-9_-]{1,128}) (-|[A-Za-z0-9._-]{1,64}) (-|[A-Za-z0-9]{1,32})")


def claude_settings_path(home=None):
    """사용자 범위 Claude Code 설정 파일. 시험은 home= 으로 임시 폴더를 넘긴다."""
    return os.path.join(home or os.path.expanduser("~"), ".claude", "settings.json")


def claude_settings_paths():
    """훅을 넣고 뺄 Claude Code 설정 파일 전부(TOK-127) — ~/.claude 가 첫째, 이 앱의 CLAUDE_CONFIG_DIR, 그리고 Orca 프로필들.

    Orca 프로필로 도는 Claude Code 는 CLAUDE_CONFIG_DIR 이 …/orca/claude-profiles/<id>/home 이라 ~/.claude/settings.json 을
    읽지 않는다. 같은 파일을 가리키는 것(링크)은 한 번만 넣는다. 없는 폴더는 만들지 않는다."""
    out = [claude_settings_path()]
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    if env and os.path.isdir(env):
        out.append(os.path.join(env, "settings.json"))
    base = (os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~/AppData/Roaming"), "orca")
            if sys.platform == "win32" else os.path.expanduser("~/Library/Application Support/orca"))
    root = os.path.join(base, "claude-profiles")
    try:
        names = sorted(os.listdir(root))
    except OSError:
        names = []
    for name in names:
        home = os.path.join(root, name, "home")
        if os.path.isdir(home):
            out.append(os.path.join(home, "settings.json"))
    seen, uniq = set(), []
    for p in out:
        real = os.path.normcase(os.path.realpath(p))
        if real not in seen:
            seen.add(real)
            uniq.append(p)
    return uniq


def wait_hook_command(kind, platform=None, port=WAIT_HOOK_PORT):
    """훅 하나의 명령 문자열. stdin(JSON)에서 session_id 만 뽑아 UDP 한 줄로 보내고 언제나 0 으로 끝난다.

    macOS: sh + /usr/bin 의 grep·head·sed·nc. Windows: PowerShell("shell": "powershell").
    session_id 는 Claude Code 가 넘기는 JSON 의 최상위 첫 키다 — 첫 일치만 쓴다(도구 입력 안의 같은
    이름은 그 뒤에 온다). 문자열 안의 따옴표는 \" 로 이스케이프돼 있어 키로 잘못 읽히지 않는다.
    """
    if kind not in WAIT_KINDS:
        raise ValueError(kind)
    platform = platform or sys.platform
    port = int(port)
    if platform == "win32":
        # 어디서 도는지(TOK-118): Orca handle, 터미널(Windows Terminal 이면 WindowsTerminal, 아니면 "-" — 창은 프로세스
        # 사슬로 찾으므로 TERM_PROGRAM 은 쓰지 않는다), 이 훅을 띄운 Claude Code 의 프로세스 번호("p<번호>").
        # claude-desktop: Claude 데스크톱 앱의 세션(TOK-127) — 터미널이 없다. 예약 실행이면 끝에 1.
        # 설정 창에 그대로 보이므로 짧게 쓴다(560 자 이하 — tests/test_session_jump.py).
        return ("$ErrorActionPreference=0;"
                "if([Console]::In.ReadToEnd() -match '\"session_id\"\\s*:\\s*\"([\\w-]{1,128})\"'){$s=$Matches[1]; "
                "$h=$env:ORCA_TERMINAL_HANDLE; if($h -notmatch '^[\\w-]+$'){$h='-'};"
                "$g=if($env:WT_SESSION){'WindowsTerminal'}else{'-'};"
                "$e=$env:CLAUDE_CODE_ENTRYPOINT; if($e -eq 'claude-desktop'){$h='-';"
                "$g=$e+$env:CLAUDE_CODE_HOST_SCHEDULED_RUN};"
                "$y=(gcim Win32_Process -Filter \"ProcessId=$PID\").ParentProcessId; "
                "$b=[byte[]][char[]]\"%s %s $s $h $g p$y\"; "
                "$n=(New-Object Net.Sockets.UdpClient).Send($b,$b.Length,'127.0.0.1',%d)}; exit 0 # %s"
                % (WAIT_HOOK_MAGIC2, kind, port, WAIT_HOOK_MARK))
    return ("s=$(LC_ALL=C /usr/bin/grep -o '\"session_id\"[[:space:]]*:[[:space:]]*\"[A-Za-z0-9_-]*\"' "
            "| /usr/bin/head -n 1 | LC_ALL=C /usr/bin/sed 's/.*\"\\([A-Za-z0-9_-]\\{1,128\\}\\)\"$/\\1/'); "
            # 어디서 도는지(TOK-118): Orca handle·제어 터미널은 모양이 틀리면 "-", 터미널 앱 이름은 허용 글자만 남긴다.
            "h=\"$ORCA_TERMINAL_HANDLE\"; case \"$h\" in ''|*[!A-Za-z0-9_-]*) h=-;; esac; "
            "g=$(printf %%s \"$TERM_PROGRAM\" | LC_ALL=C /usr/bin/tr -cd 'A-Za-z0-9._-' | /usr/bin/cut -c1-64); "
            # Claude 데스크톱 앱의 세션(TOK-127) — 터미널이 없다(물려받은 handle 은 버린다). 예약 실행이면 끝에 1.
            "[ \"$CLAUDE_CODE_ENTRYPOINT\" = claude-desktop ] && h=- && g=claude-desktop${CLAUDE_CODE_HOST_SCHEDULED_RUN:+1}; "
            "y=$(/bin/ps -o tty= -p \"$PPID\" 2>/dev/null | LC_ALL=C /usr/bin/tr -d ' '); "
            "case \"$y\" in ''|*[!A-Za-z0-9]*) y=-;; esac; "
            "[ -n \"$s\" ] && printf '%s %s %%s %%s %%s %%s' \"$s\" \"$h\" \"${g:--}\" \"$y\" "
            "| /usr/bin/nc -u -w 1 127.0.0.1 %d >/dev/null 2>&1; "
            "exit 0 # %s" % (WAIT_HOOK_MAGIC2, kind, port, WAIT_HOOK_MARK))


def wait_hook_handler(kind, platform=None, port=WAIT_HOOK_PORT):
    """settings.json 에 들어가는 훅 처리기 하나(dict)."""
    platform = platform or sys.platform
    h = {"type": "command", "command": wait_hook_command(kind, platform, port),
         "async": True, "timeout": WAIT_HOOK_TIMEOUT}
    if platform == "win32":
        h["shell"] = "powershell"
    return h


def wait_hook_groups(platform=None, port=WAIT_HOOK_PORT):
    """[(이벤트 이름, matcher 그룹 dict)] — 넣을 줄 전부, 순서대로."""
    out = []
    for event, matcher, kind in WAIT_HOOK_EVENTS:
        grp = {}
        if matcher:
            grp["matcher"] = matcher
        grp["hooks"] = [wait_hook_handler(kind, platform, port)]
        out.append((event, grp))
    return out


def wait_hook_preview(platform=None):
    """설정 창에 보여 줄 '넣을 내용' — 이벤트와 명령 그대로."""
    lines = ["~/.claude/settings.json › \"hooks\"  (async, timeout %ds)" % WAIT_HOOK_TIMEOUT]
    by_kind = {}
    for event, matcher, kind in WAIT_HOOK_EVENTS:
        by_kind.setdefault(kind, []).append(event + ("(%s)" % matcher if matcher else ""))
    for kind in WAIT_KINDS:
        lines.append("%s → %s" % (", ".join(by_kind.get(kind, ())), kind))
    lines.append(wait_hook_command("wait", platform).replace(" wait ", " <kind> ", 1))
    return "\n".join(lines)


def _is_wait_handler(h):
    return (isinstance(h, dict) and h.get("type") == "command"
            and isinstance(h.get("command"), str) and WAIT_HOOK_MARK in h["command"])


def _is_wait_group(g):
    """우리가 넣은 matcher 그룹인가 — 처리기가 모두 우리 것일 때만(사용자 처리기가 섞이면 건드리지 않는다)."""
    hs = g.get("hooks") if isinstance(g, dict) else None
    return isinstance(hs, list) and bool(hs) and all(_is_wait_handler(h) for h in hs)


class _JNode:
    __slots__ = ("kind", "start", "end", "items", "value")

    def __init__(self, kind, start):
        self.kind, self.start, self.end, self.items, self.value = kind, start, start, [], None


_JNUM_RE = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][-+]?\d+)?")


def _jparse(text):
    """엄격한 JSON → 위치를 기억하는 트리. 객체 items = [(키, 키 시작, 값 노드)], 배열 items = [노드].

    다시 직렬화하지 않고 글자 자리만 고치기 위해서다. 중복 키는 거절한다(어느 쪽이 쓰이는지 애매하다).
    """
    from json.decoder import scanstring
    n = len(text)

    def ws(i):
        while i < n and text[i] in " \t\r\n":
            i += 1
        return i

    def value(i):
        i = ws(i)
        if i >= n:
            raise ValueError("eof")
        c = text[i]
        if c == "{":
            node = _JNode("obj", i)
            i = ws(i + 1)
            keys = set()
            if i < n and text[i] == "}":
                node.end = i + 1
                return node
            while True:
                i = ws(i)
                if i >= n or text[i] != '"':
                    raise ValueError("key")
                kstart = i
                key, i = scanstring(text, i + 1, True)
                if key in keys:
                    raise ValueError("dup")
                keys.add(key)
                i = ws(i)
                if i >= n or text[i] != ":":
                    raise ValueError("colon")
                v = value(i + 1)
                node.items.append((key, kstart, v))
                i = ws(v.end)
                if i < n and text[i] == ",":
                    i += 1
                    continue
                if i < n and text[i] == "}":
                    node.end = i + 1
                    return node
                raise ValueError("obj")
        if c == "[":
            node = _JNode("arr", i)
            i = ws(i + 1)
            if i < n and text[i] == "]":
                node.end = i + 1
                return node
            while True:
                v = value(i)
                node.items.append(v)
                i = ws(v.end)
                if i < n and text[i] == ",":
                    i += 1
                    continue
                if i < n and text[i] == "]":
                    node.end = i + 1
                    return node
                raise ValueError("arr")
        node = _JNode("val", i)
        if c == '"':
            node.value, node.end = scanstring(text, i + 1, True)
            return node
        for lit, val in (("true", True), ("false", False), ("null", None)):
            if text.startswith(lit, i):
                node.value, node.end = val, i + len(lit)
                return node
        m = _JNUM_RE.match(text, i)
        if not m:
            raise ValueError("value")
        node.value, node.end = m.group(0), m.end()
        return node

    root = value(0)
    if ws(root.end) != n:
        raise ValueError("trailing")
    return root


def _jmember(obj, key):
    for k, _ks, v in obj.items:
        if k == key:
            return v
    return None


def _jdelete_ranges(container, doomed, start_of, end_of):
    """container.items 에서 doomed(인덱스 집합)를 지울 글자 범위들. 끼워 넣을 때 쓴 모양의 정확한 역이다:
    앞 항목 뒤에 ", X" 로 붙였으면 [앞 끝, X 끝) 을, 맨 앞이면 [X 시작, 다음 남는 항목 시작) 을 지운다."""
    items = container.items
    ranges = []
    lead = 0
    while lead < len(items) and lead in doomed:
        lead += 1
    if lead:
        end = start_of(items[lead]) if lead < len(items) else end_of(items[lead - 1])
        ranges.append((start_of(items[0]), end))
    for k in sorted(doomed):
        if k >= lead:
            ranges.append((end_of(items[k - 1]), end_of(items[k])))
    return ranges


def _wait_hooks_strip(text):
    """우리 줄을 뺀 글자 → (새 글자, 뺀 그룹 수). 틀린 모양이면 ValueError."""
    root = _jparse(text)
    if root.kind != "obj":
        raise ValueError("root")
    hooks = _jmember(root, "hooks")
    if hooks is None:
        return text, 0
    if hooks.kind != "obj":
        raise ValueError("hooks")
    m_start = lambda it: it[1]
    m_end = lambda it: it[2].end
    ranges, removed, dead_members = [], 0, set()
    for idx, (event, _ks, arr) in enumerate(hooks.items):
        if arr.kind != "arr":
            continue
        ours = set()
        for j, el in enumerate(arr.items):
            if el.kind == "obj":
                try:
                    obj = json.loads(text[el.start:el.end])
                except ValueError:
                    continue
                if _is_wait_group(obj):
                    ours.add(j)
        if not ours:
            continue
        removed += len(ours)
        if len(ours) == len(arr.items):
            dead_members.add(idx)
        else:
            ranges += _jdelete_ranges(arr, ours, lambda n: n.start, lambda n: n.end)
    if dead_members:
        if len(dead_members) == len(hooks.items):
            # hooks 가 통째로 우리 것만 남았다 — hooks 키를 지운다(넣을 때 새로 만든 모양의 역).
            hk = [i for i, it in enumerate(root.items) if it[0] == "hooks"]
            ranges += _jdelete_ranges(root, set(hk), m_start, m_end)
        else:
            ranges += _jdelete_ranges(hooks, dead_members, m_start, m_end)
    for a, b in sorted(ranges, reverse=True):
        text = text[:a] + text[b:]
    return text, removed


def _wait_hooks_insert(text, groups):
    """우리 줄을 붙인 글자. 같은 이벤트 배열이 있으면 끝에 ", 그룹" 을, 없으면 hooks 끝에 새 키를,
    hooks 가 없으면 최상위 끝에 "hooks" 를 붙인다. 다른 글자는 한 자도 바꾸지 않는다."""
    root = _jparse(text)
    if root.kind != "obj":
        raise ValueError("root")
    dump = lambda o: json.dumps(o, ensure_ascii=False)
    by_event = {}
    for event, grp in groups:
        by_event.setdefault(event, []).append(dump(grp))
    edits = []

    def append(node, piece):
        if node.items:
            last = node.items[-1]
            edits.append(((last[2].end if node.kind == "obj" else last.end), ", " + piece))
        else:
            edits.append((node.start + 1, piece))

    hooks = _jmember(root, "hooks")
    if hooks is None:
        body = ", ".join("%s: [%s]" % (dump(ev), ", ".join(gs)) for ev, gs in by_event.items())
        append(root, '"hooks": {%s}' % body)
    else:
        if hooks.kind != "obj":
            raise ValueError("hooks")
        for ev, gs in by_event.items():
            arr = _jmember(hooks, ev)
            if arr is None:
                append(hooks, "%s: [%s]" % (dump(ev), ", ".join(gs)))
            elif arr.kind != "arr":
                raise ValueError("event")
            else:
                for g in gs:
                    append(arr, g)
    for pos, piece in sorted(edits, key=lambda e: e[0], reverse=True):
        text = text[:pos] + piece + text[pos:]
    return text


def _settings_read(path):
    """(실제 경로, 글자, BOM, 원래 바이트). 파일이 없으면 글자 None."""
    real = os.path.realpath(path)
    try:
        with open(real, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return real, None, b"", None
    bom = b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b""
    return real, raw[len(bom):].decode("utf-8"), bom, raw


def _settings_write(real, data, expect_raw):
    """같은 폴더의 임시 파일 → os.replace. 읽은 뒤 누가 고쳤으면 쓰지 않는다(Claude Code 와 겹침)."""
    d = os.path.dirname(real)
    os.makedirs(d, exist_ok=True)
    try:
        with open(real, "rb") as f:
            now_raw = f.read()
        mode = os.stat(real).st_mode & 0o7777
    except FileNotFoundError:
        now_raw, mode = None, 0o600
    if now_raw != expect_raw:
        raise OSError("changed")
    fd, tmp = tempfile.mkstemp(prefix=".settings.json.tokenpet-", dir=d)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, real)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _every_settings(one):
    """설정 파일마다 one(path) → 첫째(~/.claude)의 결과. 프로필 파일 하나가 틀렸다고 나머지를 막지 않는다 — 그 파일만 그대로 둔다."""
    first = None
    for i, p in enumerate(claude_settings_paths()):
        res = one(p)
        if i == 0:
            first = res
            if not res[0]:
                return res               # ~/.claude 를 못 고치면 저장을 거절한다 — 프로필도 건드리지 않는다
        elif not res[0]:
            _dbg("wait hooks: a profile was left alone", res[1])
    return first


def install_wait_hooks(path=None, platform=None, port=WAIT_HOOK_PORT):
    """우리 줄을 넣는다 → (ok, None | "invalid" | "io"). 이미 같은 줄이 있으면 아무것도 쓰지 않는다.
    옛 판이 넣은 줄(표식이 같은 줄)은 먼저 빼고 새로 넣는다. path 가 없으면 아는 설정 파일 전부(claude_settings_paths)."""
    if path is None:
        return _every_settings(lambda p: install_wait_hooks(p, platform, port))
    groups = wait_hook_groups(platform, port)
    try:
        real, text, bom, raw = _settings_read(path)
        if text is None:
            new = json.dumps({"hooks": {ev: [g for e, g in groups if e == ev]
                                        for ev in dict.fromkeys(e for e, _g in groups)}},
                             ensure_ascii=False, indent=2) + "\n"
            _settings_write(real, new.encode("utf-8"), None)
            return True, None
        try:
            stripped, _n = _wait_hooks_strip(text)
            new = _wait_hooks_insert(stripped, groups)
        except ValueError:
            return False, "invalid"
        if new != text:
            _settings_write(real, bom + new.encode("utf-8"), raw)
        return True, None
    except (OSError, UnicodeDecodeError) as e:
        _dbg("wait hooks: install failed", type(e).__name__)
        return False, "io"


def remove_wait_hooks(path=None):
    """우리 줄만 뺀다 → (ok, None | "invalid" | "io"). 파일이 없거나 우리 줄이 없으면 쓰지 않는다.
    path 가 없으면 아는 설정 파일 전부."""
    if path is None:
        return _every_settings(remove_wait_hooks)
    try:
        real, text, bom, raw = _settings_read(path)
        if text is None:
            return True, None
        try:
            new, n = _wait_hooks_strip(text)
        except ValueError:
            return False, "invalid"
        if n:
            _settings_write(real, bom + new.encode("utf-8"), raw)
        return True, None
    except (OSError, UnicodeDecodeError) as e:
        _dbg("wait hooks: remove failed", type(e).__name__)
        return False, "io"


def wait_hooks_installed(path=None):
    """우리 줄이 하나라도 있는가. 읽을 수 없으면 False."""
    try:
        _real, text, _bom, _raw = _settings_read(path or claude_settings_path())
        return bool(text) and _wait_hooks_strip(text)[1] > 0
    except (OSError, ValueError, UnicodeDecodeError):
        return False


def _alert_switches(runtime):
    return tuple(config_bool(runtime.get(k), False) for k in ("wait_alert", "done_alert"))


def session_alerts_on(runtime):
    """(승인 대기를 보일까, 작업 끝을 보일까). 베타(session_beta)가 꺼져 있으면 둘 다 아니다 — 두 포트가 이것만 본다(TOK-127)."""
    return _alert_switches(runtime) if config_bool(runtime.get("session_beta"), False) else (False, False)


def wait_hooks_wanted(runtime):
    """설정상 훅이 있어야 하는가 — 베타가 켜져 있고 두 알림 중 하나라도 켜져 있으면."""
    return any(session_alerts_on(runtime))


def sync_wait_hooks(want, path=None, platform=None):
    """저장할 때: 켜면 넣고 끄면 뺀다 → None(성공) 또는 오류 TR 키 "s_err_hooks"."""
    ok, _err = (install_wait_hooks(path, platform) if want else remove_wait_hooks(path))
    return None if ok else "s_err_hooks"


def wait_hooks_save(prev_runtime, updates, path=None, platform=None, tr=None):
    """설정 저장 때 훅을 맞춘다 → None(됐다 / 할 일 없음) 또는 보여 줄 오류 문장.

    앞뒤 모두 꺼져 있으면 settings.json 을 열지도 않는다. 오류는 저장 전체를 거절한다(호출자가 그대로 보인다)."""
    # 베타 전(1.4.1 까지)에 알림을 켰던 사람의 줄은 베타가 꺼진 채 저장할 때 빠진다.
    if not (any(_alert_switches(prev_runtime)) or wait_hooks_wanted(updates)):
        return None
    key = sync_wait_hooks(wait_hooks_wanted(updates), path, platform)
    return (tr or t)(key) if key else None


def parse_wait_message(data):
    """UDP 한 줄 → (종류, 세션 id, Orca handle, 터미널 앱, 제어 터미널) 또는 None. 모르는 칸은 None.
    모양이 정확히 맞을 때만 받는다. 옛 형식(tokenpet1 종류 세션)도 받는다."""
    if not isinstance(data, (bytes, bytearray)) or len(data) > 512:
        return None
    try:
        s = bytes(data).decode("ascii").strip()
    except UnicodeDecodeError:
        return None
    m = _WAIT_MSG2_RE.fullmatch(s)
    if m:
        h, term, tty = (None if v == "-" else v for v in m.group(3, 4, 5))
        return (m.group(1), m.group(2), h, term, tty)
    m = _WAIT_MSG_RE.fullmatch(s)
    return (m.group(1), m.group(2), None, None, None) if m else None


def wait_folder_label(cwd):
    """경로 → 메뉴에 보일 폴더 이름(끝 한 칸) 또는 None. '/' 와 '\\' 둘 다 구분자로 본다(Windows 기록).
    제어 문자는 버리고 WAIT_FOLDER_MAX 글자에서 자른다."""
    if not isinstance(cwd, str):
        return None
    parts = [p for p in re.split(r"[\\/]+", cwd) if p]
    if not parts:
        return None
    name = "".join(ch for ch in parts[-1] if ch.isprintable()).strip()
    if not name:
        return None
    if len(name) > WAIT_FOLDER_MAX:
        name = name[:WAIT_FOLDER_MAX - 1] + "…"
    return name


def _transcript_place(path):
    """기록 파일 하나에서 가장 최근 "cwd" 와 그 줄의 "entrypoint" → (cwd, entrypoint) 또는 None. 끝부분을 먼저, 없으면
    앞부분을 본다. 읽기만 하고, 값은 메모리에서만 쓴다(기록에 남기지 않는다)."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - WAIT_FOLDER_SCAN_BYTES))
            tail = f.read(WAIT_FOLDER_SCAN_BYTES)
            head = b""
            if size > WAIT_FOLDER_SCAN_BYTES:
                f.seek(0)
                head = f.read(WAIT_FOLDER_SCAN_BYTES)
    except OSError:
        return None
    for chunk in (tail, head):
        for raw in reversed(chunk.split(b"\n")):
            if b'"cwd"' not in raw:
                continue
            try:
                rec = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                continue
            cwd = rec.get("cwd") if isinstance(rec, dict) else None
            if wait_folder_label(cwd):
                return cwd, rec.get("entrypoint")
    return None


def wait_session_place(sid, dirs=None):
    """세션 id → (cwd, entrypoint) 또는 None. 훅이 '어디서 도는지'를 못 준 세션의 갈 곳을 찾을 때만 쓴다(TOK-127)."""
    if not isinstance(sid, str) or not _WAIT_SID_RE.fullmatch(sid):
        return None
    for d in (LOG_DIRS if dirs is None else dirs):
        try:
            entries = sorted(os.listdir(d))
        except OSError:
            continue
        for e in entries:
            p = os.path.join(d, e, sid + ".jsonl")
            if os.path.isfile(p):
                place = _transcript_place(p)
                if place:
                    return place
    return None


def wait_session_folder(sid, dirs=None):
    """세션 id → 그 세션의 폴더 이름 또는 None (TOK-115).

    Claude Code 가 쓰는 로컬 기록 <LOG_DIRS>/<프로젝트>/<세션 id>.jsonl 의 "cwd" 에서 끝 한 칸만 가져온다.
    훅은 폴더를 보내지 않는다 — 통로는 여전히 종류와 세션 값뿐이다. 결과는 호출자(WaitBoard)가 메모리에만
    든다: 파일에 쓰거나 기록에 남기거나 어디로 보내지 않는다. 세션 값은 모양을 확인한 뒤에만 파일 이름에
    쓰므로 기록 폴더 밖을 가리킬 수 없다.
    """
    place = wait_session_place(sid, dirs)
    return wait_folder_label(place[0]) if place else None


def wait_folder_menu_titles(folders):
    """[(폴더 이름, 세션 수)] → 우클릭 메뉴 맨 위에 넣을 글자들(누를 수 없는 안내). 많으면 앞에서 자른다."""
    out = []
    for name, n in list(folders)[:WAIT_FOLDER_MENU_MAX]:
        s = t("menu_wait_folder", name=name)
        out.append(s + (" ×%d" % n if n > 1 else ""))
    return out


class WaitBoard:
    """세션별 마지막 신호 → 보일 개수와 펫 동작. 메모리에만 있다(파일에 쓰지 않는다). 앱을 다시 켜면 빈다.

    note() 는 받는 스레드가, step() 은 화면 쪽이 부른다 — 잠금 하나로 둘을 가른다.
    기다리는 세션의 폴더 이름(TOK-115)도 여기, 메모리에만 든다 — 대기 하나에 한 번 찾고, 대기가 풀리면 버린다.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._s = {}                 # sid → [상태("wait"|"run"|"done"), 그 상태가 된 시각]
        self._last_wave = None
        self._waved = set()          # 이미 손을 흔든 (sid, since)
        self._jumped = set()         # 이미 뛴 (sid, since)
        self._folder = {}            # (sid, since) → 폴더 이름 또는 None(찾았지만 모름)
        self._where = {}             # sid → {"handle", "term", "tty"} — 누르면 데려갈 곳(TOK-118, 메모리만)
        self._said = set()           # 이미 말풍선으로 알린 (sid, since)

    def note(self, kind, sid, now, handle=None, term=None, tty=None):
        with self._lock:
            if kind == "end":
                self._s.pop(sid, None)
                self._where.pop(sid, None)
                self._drop_folders()
                return
            if handle or term or tty:
                self._where[sid] = {"handle": handle, "term": term, "tty": tty}
            cur = self._s.get(sid)
            state = {"wait": "wait", "resume": "run", "done": "done"}.get(kind)
            if state is None:
                return
            if cur is not None and cur[0] == state == "wait":
                return               # 같은 대기의 두 번째 신호(알림) — 시작 시각은 그대로
            self._s[sid] = [state, now]
            if len(self._s) > WAIT_MAX_SESSIONS:
                oldest = min(self._s, key=lambda k: self._s[k][1])
                self._s.pop(oldest, None)
            self._drop_folders()

    def _drop_folders(self):
        live = {(sid, t0) for sid, (st, t0) in self._s.items() if st in ("wait", "done")}
        for k in [k for k in self._folder if k not in live]:
            del self._folder[k]
        for sid in [sid for sid in self._where if sid not in self._s]:
            del self._where[sid]

    def clear(self):
        with self._lock:
            self._s.clear()
            self._last_wave = None
            self._waved.clear()
            self._jumped.clear()
            self._folder.clear()
            self._where.clear()
            self._said.clear()

    def waiting_folders(self, now, wait_on=True, resolve=None):
        """보이는 대기의 [(폴더 이름, 세션 수)] — 대기가 시작된 순서, 같은 이름은 하나로. 모르는 폴더는 뺀다.
        resolve(sid) 는 대기 하나에 한 번만 부른다(잠금 밖에서 — 파일을 읽을 수 있다)."""
        resolve = resolve or wait_session_folder
        with self._lock:
            visible = sorted(((t0, sid) for sid, (st, t0) in self._s.items()
                              if wait_on and st == "wait" and now - t0 >= WAIT_GRACE_SEC))
            todo = [(sid, t0) for t0, sid in visible if (sid, t0) not in self._folder]
        found = {}
        for sid, t0 in todo:
            try:
                found[(sid, t0)] = resolve(sid)
            except Exception:
                found[(sid, t0)] = None
        with self._lock:
            for k, name in found.items():
                if self._s.get(k[0]) == ["wait", k[1]]:
                    self._folder[k] = name
            names = [self._folder.get((sid, t0)) for t0, sid in visible]
        counts = {}
        for name in names:
            if name:
                counts[name] = counts.get(name, 0) + 1
        return list(counts.items())

    def counts(self, now, done_on=False, wait_on=True):
        """(보일 승인 대기 수, 보일 끝남 수)."""
        with self._lock:
            w = sum(1 for st, t0 in self._s.values()
                    if wait_on and st == "wait" and now - t0 >= WAIT_GRACE_SEC)
            d = sum(1 for st, t0 in self._s.values()
                    if done_on and st == "done" and 0 <= now - t0 < DONE_SHOW_SEC)
            return w, d

    def step(self, now, done_on=False, wait_on=True):
        """→ {"wait": n, "done": n, "wave": bool, "jump": bool}. wave 는 새 대기가 보이기 시작할 때와
        대기가 남아 있는 동안 WAIT_REWAVE_SEC 마다, jump 는 끝남 하나에 한 번."""
        with self._lock:
            visible = [(sid, t0) for sid, (st, t0) in self._s.items()
                       if wait_on and st == "wait" and now - t0 >= WAIT_GRACE_SEC]
            fresh_done = [(sid, t0) for sid, (st, t0) in self._s.items()
                          if done_on and st == "done" and 0 <= now - t0 < DONE_SHOW_SEC]
            wave = False
            if visible:
                new = [v for v in visible if v not in self._waved]
                if new or self._last_wave is None or now - self._last_wave >= WAIT_REWAVE_SEC:
                    wave = True
                    self._last_wave = now
                    self._waved.update(visible)
            else:
                self._last_wave = None
            jump = False
            for v in fresh_done:
                if v not in self._jumped:
                    jump = True
                    self._jumped.add(v)
            new_wait = [sid for sid, t0 in sorted(visible, key=lambda v: v[1]) if (sid, t0) not in self._said]
            new_done = [sid for sid, t0 in sorted(fresh_done, key=lambda v: v[1]) if (sid, t0) not in self._said]
            self._said.update(visible)
            self._said.update(fresh_done)
            live = {(sid, t0) for sid, (_st, t0) in self._s.items()}
            self._waved &= live
            self._jumped &= live
            self._said &= live
            return {"wait": len(visible), "done": len(fresh_done), "wave": wave, "jump": jump,
                    "new_wait": new_wait, "new_done": new_done}

    def sessions(self, now, done_on=False, wait_on=True, resolve=None):
        """보이는 대기와 막 끝난 세션 → [{"sid","state","since","folder","handle","term","tty"}], 대기 먼저·최근 것 먼저.
        폴더는 세션 하나에 한 번만 찾는다(잠금 밖에서). 전부 메모리에만 있다."""
        resolve = resolve or wait_session_folder
        with self._lock:
            rows = [(sid, st, t0) for sid, (st, t0) in self._s.items()
                    if (wait_on and st == "wait" and now - t0 >= WAIT_GRACE_SEC)
                    or (done_on and st == "done" and 0 <= now - t0 < DONE_SHOW_SEC)]
            todo = [(sid, t0) for sid, _st, t0 in rows if (sid, t0) not in self._folder]
        found = {}
        for sid, t0 in todo:
            try:
                found[(sid, t0)] = resolve(sid)
            except Exception:
                found[(sid, t0)] = None
        with self._lock:
            for k, name in found.items():
                cur = self._s.get(k[0])
                if cur is not None and cur[1] == k[1]:
                    self._folder[k] = name
            out = []
            for sid, st, t0 in rows:
                w = self._where.get(sid) or {}
                out.append({"sid": sid, "state": st, "since": t0,
                            "folder": self._folder.get((sid, t0), found.get((sid, t0))),
                            "handle": w.get("handle"), "term": w.get("term"), "tty": w.get("tty")})
        out.sort(key=lambda r: (r["state"] != "wait", -r["since"]))
        return out


# ── 승인 대기·작업 끝 말풍선과 "누르면 그 세션으로"(TOK-118) ──────────────────────────────────────────
SESSION_BUBBLE_FOLDER_MAX = 16      # 말풍선에 붙는 폴더 이름의 최대 글자 수(넘으면 …)
SESSION_LIST_MAX = 12               # 누르면 뜨는 목록의 줄 수 상한
# TERM_PROGRAM → 앞으로 띄울 앱(macOS). 정확한 탭을 찾을 수 있는 것은 Terminal·iTerm 둘이다.
SESSION_TERM_APPS = {
    "Apple_Terminal": "Terminal", "iTerm.app": "iTerm", "vscode": "Visual Studio Code",
    "ghostty": "Ghostty", "WarpTerminal": "Warp", "WezTerm": "WezTerm", "Hyper": "Hyper",
    "Tabby": "Tabby", "zed": "Zed", "cursor": "Cursor", "Orca": "Orca",
}
# 앱 이름 → 번들 ID. 이름은 기기마다 다를 수 있어(iTerm.app 의 AppleScript 이름은 "iTerm2" 가 아닐 수 있다)
# 아는 앱은 번들 ID 로 부르고 띄운다(TOK-120).
SESSION_APP_IDS = {
    "Terminal": "com.apple.Terminal", "iTerm": "com.googlecode.iterm2", "Orca": "com.stablyai.orca",
    "Visual Studio Code": "com.microsoft.VSCode", "Ghostty": "com.mitchellh.ghostty", "Warp": "dev.warp.Warp-Stable",
    "WezTerm": "com.github.wez.wezterm", "Cursor": "com.todesktop.230313mzl4w4u92",
}
# 어디서 도는지 모르는 세션(옛 형식 이벤트 등) — 돌고 있는 터미널 앱 중 이 순서로 첫째를 앞으로(TOK-120).
# (pgrep 이 보는 프로세스 이름, 앱 이름)
SESSION_GUESS_APPS = (("Orca", "Orca"), ("iTerm2", "iTerm"), ("Terminal", "Terminal"),
                      ("ghostty", "Ghostty"), ("stable", "Warp"), ("wezterm-gui", "WezTerm"))
# GUI 앱의 PATH(/usr/bin:/bin:/usr/sbin:/sbin)에는 orca 가 없다 — 알려진 자리에서도 찾는다(TOK-120).
ORCA_CLI_PLACES_MAC = ("/Applications/Orca.app/Contents/Resources/bin/orca",
                       "~/Applications/Orca.app/Contents/Resources/bin/orca",
                       "/opt/homebrew/bin/orca", "/usr/local/bin/orca", "~/.local/bin/orca")
ORCA_CLI_PLACES_WIN = (r"%LOCALAPPDATA%\Programs\Orca\resources\bin\orca.cmd",
                       r"%LOCALAPPDATA%\Programs\Orca\resources\bin\orca.exe",
                       r"%ProgramFiles%\Orca\resources\bin\orca.cmd",
                       r"%ProgramFiles%\Orca\resources\bin\orca.exe")
# Windows: Claude Code 의 부모 사슬에서 창을 가진 이 프로그램을 만나면 그 창을 앞으로.
SESSION_WIN_HOSTS = ("windowsterminal.exe", "code.exe", "cursor.exe", "wezterm-gui.exe", "alacritty.exe",
                     "conemu64.exe", "conemu.exe", "mintty.exe", "tabby.exe", "hyper.exe", "orca.exe",
                     "claude.exe")          # 데스크톱 앱. CLI 도 claude.exe 지만 창이 없어 그냥 지나간다
SESSION_AUTOMATION = {"denied": False}   # macOS 가 자동화(Apple 이벤트)를 거절했다 — 설정 창 안내 한 줄


# Claude 데스크톱 앱(Code)의 세션 — 터미널이 없다. 훅이 term 으로 이 이름을 보내고, 예약 실행이면 끝에 "1" 이 붙는다.
# 이미 있는 Code 세션을 여는 공식 링크는 없다(지원 문서의 claude:// 는 새 세션만, 2026-12-22 확인) — 앱을 앞으로까지만.
SESSION_DESKTOP_TERM = "claude-desktop"
SESSION_DESKTOP_ID = "com.anthropic.claudefordesktop"


def session_is_desktop(s):
    return str(s.get("term") or "").startswith(SESSION_DESKTOP_TERM)


def session_is_scheduled(s):
    """데스크톱 앱의 예약 실행인가 — 이름 뒤에 CLAUDE_CODE_HOST_SCHEDULED_RUN 값이 붙어 온다."""
    return session_is_desktop(s) and s["term"][len(SESSION_DESKTOP_TERM):] not in ("", "0", "false")


def orca_terminal_for_cwd(terminals, cwd):
    """orca terminal list 의 줄들과 세션 폴더 → 그 폴더에서 도는 Claude 터미널의 handle, 또는 None. 순수.
    가장 깊은 워크트리를 고르고, 거기에 Claude 터미널이 둘 이상이면 아무것도 고르지 않는다(엉뚱한 곳으로 가지 않게)."""
    if not cwd:
        return None
    norm = lambda p: str(p).replace("\\", "/").rstrip("/")
    cwd, best, found = norm(cwd), -1, []
    for row in terminals or ():
        if not isinstance(row, dict) or not row.get("connected") or row.get("agentIdentity") != "claude":
            continue
        wt, h = norm(row.get("worktreePath") or ""), row.get("handle")
        if not (wt and isinstance(h, str) and _WAIT_SID_RE.fullmatch(h)) or not (cwd == wt or cwd.startswith(wt + "/")):
            continue
        if len(wt) > best:
            best, found = len(wt), []
        if len(wt) == best:
            found.append(h)
    return found[0] if len(found) == 1 else None


def _bubble_folder(name):
    if not name:
        return None
    name = str(name)
    return name if len(name) <= SESSION_BUBBLE_FOLDER_MAX else name[:SESSION_BUBBLE_FOLDER_MAX - 1] + "…"


def session_bubble_text(wait_folders, done_folders):
    """새로 답을 기다리기 시작한 세션들과 막 끝난 세션들의 폴더 이름(모르면 None) → 말풍선 한 줄 또는 None.
    여럿이 한꺼번이면 하나로 묶는다."""
    w, d = list(wait_folders or ()), list(done_folders or ())
    if w and d:
        return t("sess_bubble_mixed").format(w=len(w), d=len(d))
    if len(w) > 1:
        return t("sess_bubble_wait_n").format(n=len(w))
    if len(d) > 1:
        return t("sess_bubble_done_n").format(n=len(d))
    if not (w or d):
        return None
    text = t("sess_bubble_wait" if w else "sess_bubble_done")
    name = _bubble_folder((w or d)[0])
    return text + (SUMMARY_SEP + name if name else "")


def session_jump_plan(sessions):
    """누른 순간의 세션들 → None(아무것도) | ("go", 세션) | ("list", 세션들)."""
    sessions = list(sessions or ())
    if not sessions:
        return None
    if len(sessions) == 1:
        return ("go", sessions[0])
    return ("list", sessions[:SESSION_LIST_MAX])


def _session_ago(now, since):
    sec = max(0.0, float(now) - float(since))
    if sec < 60:
        return t("sess_ago_now")
    if sec < 3600:
        return t("sess_ago_min").format(n=int(sec // 60))
    return t("sess_ago_hour").format(n=int(sec // 3600))


def session_list_titles(sessions, now):
    """목록 줄들: "폴더 · 상태 · 얼마 전". 폴더를 모르면 Claude Code. 예약 실행이면 폴더 뒤에 "예약"."""
    return ["%s%s · %s · %s" % (s.get("folder") or "Claude Code",
                              SUMMARY_SEP + t("sess_scheduled") if session_is_scheduled(s) else "",
                              t("sess_wait" if s.get("state") == "wait" else "sess_done"),
                              _session_ago(now, s.get("since", now)))
            for s in sessions]


def _applescript_str(v):
    """AppleScript 문자열 하나 — 역슬래시와 따옴표를 이스케이프한다."""
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def session_tty_path(tty):
    """ps 의 tty 이름(ttys003) → /dev/ttys003. 모양이 틀리면 None."""
    if not isinstance(tty, str) or not re.fullmatch(r"[A-Za-z0-9]{1,32}", tty) or tty.startswith("p") and tty[1:].isdigit():
        return None
    return "/dev/" + tty


def session_tab_script(app, tty_path):
    """Terminal·iTerm 에서 tty 가 같은 탭(세션)을 골라 그 창을 맨 앞으로 하는 AppleScript, 또는 None.
    찾으면 "ok", 없으면 "none" 을 돌려준다."""
    q = _applescript_str(tty_path)
    if app == "Terminal":
        return ('tell application id "com.apple.Terminal"\n'
                '  repeat with w in windows\n'
                '    repeat with tb in tabs of w\n'
                '      if tty of tb is %s then\n'
                '        set selected of tb to true\n'
                '        set index of w to 1\n'
                '        activate\n'
                '        return "ok"\n'
                '      end if\n'
                '    end repeat\n'
                '  end repeat\n'
                'end tell\n'
                'return "none"' % q)
    if app == "iTerm":
        return ('tell application id "com.googlecode.iterm2"\n'
                '  repeat with w in windows\n'
                '    repeat with tb in tabs of w\n'
                '      repeat with se in sessions of tb\n'
                '        if tty of se is %s then\n'
                '          select w\n'
                '          tell tb to select\n'
                '          tell se to select\n'
                '          activate\n'
                '          return "ok"\n'
                '        end if\n'
                '      end repeat\n'
                '    end repeat\n'
                '  end repeat\n'
                'end tell\n'
                'return "none"' % q)
    return None


def find_orca_cli(platform=None, env=None, which=None, isfile=None):
    """orca CLI 의 경로(없으면 None). PATH 먼저, 그다음 알려진 자리(Orca.app 번들 안 포함) — 서명된 앱은
    GUI 의 짧은 PATH 로 뜨므로 PATH 만 보면 Orca 안의 세션으로 갈 수 없었다(TOK-120)."""
    platform = platform or sys.platform
    env = os.environ if env is None else env
    which = which or (lambda n: shutil.which(n, path=env.get("PATH")))
    isfile = isfile or (lambda p: os.path.isfile(p) and (platform == "win32" or os.access(p, os.X_OK)))
    found = which("orca")
    if found:
        return found
    if platform == "win32":
        places = []
        for p in ORCA_CLI_PLACES_WIN:
            var = p[1:p.index("%", 1)]
            if env.get(var):
                places.append(env[var] + p[p.index("%", 1) + 1:])
    else:
        home = env.get("HOME") or os.path.expanduser("~")
        places = [home + p[1:] if p.startswith("~") else p for p in ORCA_CLI_PLACES_MAC]
    for p in places:
        if isfile(p):
            return p
    return None


def _mac_open_app(app):
    """macOS 에서 그 앱을 앞으로 하는 argv — 아는 앱은 번들 ID 로."""
    bid = SESSION_APP_IDS.get(app)
    return ["/usr/bin/open", "-b", bid] if bid else ["/usr/bin/open", "-a", app]


def session_go_plan(s, platform=None, orca=None):
    """세션 하나 → 해 볼 단계들 [(역할, argv)]. 역할:
      switch  Orca 터미널로 바꾸기 — 실패(닫힌 터미널 등)해도 다음 단계(Orca 앱 앞으로)로 간다
      tab     정확한 탭으로 가는 AppleScript — "ok" 면 끝, "none"(닫혔다)·오류(권한 거절)면 다음 단계
      app     그 앱을 앞으로 — 되면 끝
      guess   어디서 도는지 모른다 — argv 는 [(프로세스 이름, 앱 이름)], 돌고 있는 첫째 앱을 앞으로
      window  Windows: Claude Code 프로세스 번호에서 창을 찾아 앞으로 — argv 대신 번호
    갈 곳이 하나도 없으면 [] — '조용히 아무것도 안 함'을 줄이려고 macOS 는 언제나 guess 까지 간다."""
    platform = platform or sys.platform
    handle, term, tty = s.get("handle"), s.get("term"), s.get("tty")
    steps = []
    if session_is_desktop(s):                 # Claude 데스크톱 앱 — 터미널로는 절대 가지 않는다(TOK-127)
        if platform != "win32":
            return [("app", ["/usr/bin/open", "-b", SESSION_DESKTOP_ID])]
        handle = None
    if handle and orca:
        steps.append(("switch", [orca, "terminal", "switch", "--terminal", handle]))
    if platform == "win32":
        if isinstance(tty, str) and re.fullmatch(r"p[0-9]{1,10}", tty):
            steps.append(("window", int(tty[1:])))
        return steps
    if handle or term == "Orca":
        steps.append(("app", _mac_open_app("Orca")))
        return steps
    app = SESSION_TERM_APPS.get(term or "")
    if not app:
        steps.append(("guess", list(SESSION_GUESS_APPS)))
        return steps
    path = session_tty_path(tty)
    script = session_tab_script(app, path) if path else None
    if script:
        steps.append(("tab", ["/usr/bin/osascript", "-e", script]))
    steps.append(("app", _mac_open_app(app)))
    return steps


def session_go(s, run=None, platform=None, orca="find", focus=None, locate=None, unknown=None):
    """세션 하나로 데려간다 → True(그 탭·창·앱을 앞으로 했다) / False(갈 곳이 없었다).
    run 은 subprocess.run 모양, focus(pid) 는 Windows 창 찾기 — 시험은 대역을 넘긴다.
    단계마다 결과를 앱 로그에 남긴다(역할·종료 코드만 — handle·경로·tty 는 남기지 않는다).
    locate(sid) → (cwd, entrypoint) | None: 갈 곳을 모르거나 그 터미널이 닫혔을 때 기록으로 찾는다(TOK-127).
    그래도 정확한 자리를 못 찾으면 앱까지만 앞으로 하고 unknown() 으로 알린다."""
    run = run or subprocess.run
    platform = platform or sys.platform
    if orca == "find":
        orca = find_orca_cli(platform)
    if s.get("handle") and not orca:
        _dbg("session go: orca cli not found")
    went = lost = False
    kw = {"creationflags": _spawn_no_window_flags()} if platform == "win32" else {}

    def call(argv):
        try:
            return run(argv, capture_output=True, timeout=10, env=child_env(), **kw)
        except Exception as e:
            _dbg("session go: step failed", type(e).__name__)
            return None

    def orca_tab():
        """기록의 폴더 → 그 폴더의 Claude 터미널 handle(하나로 정해질 때만)."""
        place = locate(s.get("sid")) if locate else None
        if not (place and orca):
            return None
        r = call([orca, "terminal", "list", "--json"])
        try:
            rows = json.loads(r.stdout)["result"]["terminals"]
        except (AttributeError, KeyError, TypeError, ValueError):
            rows = None
        return orca_terminal_for_cwd(rows, place[0])

    if locate and not s.get("handle") and s.get("term") in (None, "Orca"):
        place = locate(s.get("sid"))
        if place and place[1] == SESSION_DESKTOP_TERM:
            s = dict(s, term=SESSION_DESKTOP_TERM)
        else:
            handle = orca_tab()
            lost = handle is None
            s = dict(s, handle=handle)
        _dbg("session go: looked up", "desktop" if session_is_desktop(s) else bool(s.get("handle")))

    def finish(ok):
        if unknown and (lost or not ok):
            unknown()
        return ok

    for role, argv in session_go_plan(s, platform, orca):
        if role == "window":
            try:
                ok = bool((focus or (lambda p: win_focus_pid(p, console=not session_is_desktop(s))))(argv))
            except Exception as e:
                _dbg("session go: window failed", type(e).__name__)
                ok = False
            _dbg("session go: window", ok)
            lost = lost and not ok
            return finish(ok or went)
        if role == "guess":
            for proc, app in argv:
                r = call(["/usr/bin/pgrep", "-xq", proc])
                if r is not None and getattr(r, "returncode", 1) == 0:
                    r = call(_mac_open_app(app))
                    ok = r is not None and getattr(r, "returncode", 1) == 0
                    _dbg("session go: guess", app, ok)
                    if ok:
                        return finish(True)
            _dbg("session go: no terminal app running")
            continue
        r = call(argv)
        rc = getattr(r, "returncode", 1) if r is not None else None
        _dbg("session go:", role, "rc", rc)
        if role == "switch":
            went = rc == 0                    # 실패(닫힌 터미널)해도 Orca 앱은 앞으로
            if not went and locate and not lost:
                other = orca_tab()
                if other and other != argv[-1]:
                    r = call(argv[:-1] + [other])
                    went = r is not None and getattr(r, "returncode", 1) == 0
                    _dbg("session go: switch again", went)
                lost = not went
            continue
        if role == "tab":
            out = (getattr(r, "stdout", b"") or b"") if r is not None else b""
            out = out.decode("utf-8", "replace") if isinstance(out, bytes) else str(out)
            if rc == 0 and out.strip() == "ok":
                return finish(True)
            if rc != 0:
                SESSION_AUTOMATION["denied"] = True  # 자동화 권한 거절 등 — 앱까지만
            continue                           # 탭이 닫혔거나 거절 — 앱까지는 간다
        if role == "app" and rc == 0:
            return finish(True)
    if not went:
        _dbg("session go: nowhere to go")
    return finish(went)


def session_qmenu(parent, rows, now, go, menu_cls):
    """Windows: 세션 목록 QMenu(menu_cls 는 PySide6 의 QMenu — 코어는 Qt 를 임포트하지 않는다).
    항목마다 triggered → go(그 세션). 시험은 진짜 QMenu 로 trigger() 한다(TOK-120)."""
    m = menu_cls(parent)
    for title, one in zip(session_list_titles(rows, now), rows):
        act = m.addAction(title)
        act.triggered.connect(lambda _c=False, o=one: go(o))
    return m


def build_session_menu(rows, target, now, action="sessionPick:"):
    """macOS: 세션 목록 NSMenu — 줄마다 tag = 순번, target·action 은 부른 쪽 것. 고르면 target 의
    sessionPick_ 이 tag 로 그 세션을 데려간다(TOK-120: 시험은 진짜 NSMenu 로 누른다)."""
    from AppKit import NSMenu, NSMenuItem
    m = NSMenu.alloc().init()
    m.setAutoenablesItems_(False)
    for i, title in enumerate(session_list_titles(rows, now)):
        it = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, action, "")
        it.setTag_(i)
        it.setTarget_(target)
        it.setEnabled_(True)
        m.addItem_(it)
    return m


def win_window_for_pid(pid, procs, windows_of, console_window_of=None, depth=10):
    """Windows: Claude Code 프로세스 번호 → 앞으로 띄울 창(HWND) 또는 None. 순수 — 시험은 대역을 넘긴다.
    procs: {pid: (부모 pid, 실행 파일 이름)}. 부모 사슬을 올라가며 SESSION_WIN_HOSTS 의 창을 먼저 찾고,
    없으면 그 프로세스의 콘솔 창(console_window_of)을 쓴다. explorer.exe 같은 남의 창은 고르지 않는다."""
    seen, p = set(), pid
    for _ in range(depth):
        if p is None or p in seen or p not in procs:
            break
        seen.add(p)
        ppid, name = procs[p]
        name = str(name).lower()
        if name in SESSION_WIN_HOSTS and not (name == "claude.exe" and p == pid):   # 자기 자신(CLI)은 데스크톱 앱이 아니다
            ws = windows_of(p)
            if ws:
                return ws[0]
        p = ppid
    if console_window_of is not None:
        return console_window_of(pid) or None
    return None


def win_focus_pid(pid, console=True):
    """Windows: win_window_for_pid 로 찾은 창을 앞으로 → True/False. 다른 플랫폼은 False.
    console=False 면 콘솔 창은 보지 않는다(데스크톱 앱 세션의 콘솔은 숨어 있다)."""
    if sys.platform != "win32":
        return False
    import ctypes.wintypes as wt
    k32, u32 = ctypes.windll.kernel32, ctypes.windll.user32

    class PE(ctypes.Structure):
        _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                    ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", wt.DWORD),
                    ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD), ("szExeFile", ctypes.c_wchar * 260)]
    procs = {}
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)
    if snap in (0, -1, ctypes.c_void_p(-1).value):
        return False
    try:
        e = PE()
        e.dwSize = ctypes.sizeof(PE)
        ok = k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            procs[int(e.th32ProcessID)] = (int(e.th32ParentProcessID), e.szExeFile)
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)

    def windows_of(p):
        found = []
        proto = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

        def cb(hwnd, _l):
            owner = wt.DWORD()
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value == p and u32.IsWindowVisible(hwnd) and not u32.GetWindow(hwnd, 4):
                found.append(hwnd)
            return True
        u32.EnumWindows(proto(cb), 0)
        return found

    def console_window_of(p):
        if not k32.AttachConsole(int(p)):
            return None
        try:
            return k32.GetConsoleWindow() or None
        finally:
            k32.FreeConsole()

    hwnd = win_window_for_pid(pid, procs, windows_of, console_window_of if console else None)
    if not hwnd:
        return False
    try:
        u32.AllowSetForegroundWindow(-1)
        if u32.IsIconic(hwnd):
            u32.ShowWindow(hwnd, 9)                  # SW_RESTORE
        fg = u32.GetForegroundWindow()
        ft = u32.GetWindowThreadProcessId(fg, None)
        me = k32.GetCurrentThreadId()
        attached = bool(ft) and ft != me and u32.AttachThreadInput(me, ft, True)
        try:
            u32.BringWindowToTop(hwnd)
            ok = bool(u32.SetForegroundWindow(hwnd))
            if not ok or u32.GetForegroundWindow() != hwnd:
                # 앞으로 가져오기 잠금(우리 앱이 방금 입력을 받은 앱이 아닐 때) — ALT 를 한 번 눌렀다 떼면 풀린다(TOK-120).
                u32.keybd_event(0x12, 0, 0, 0)
                u32.keybd_event(0x12, 0, 2, 0)
                u32.BringWindowToTop(hwnd)
                ok = bool(u32.SetForegroundWindow(hwnd)) or u32.GetForegroundWindow() == hwnd
            _dbg("session go: windows focus", ok)
        finally:
            if attached:
                u32.AttachThreadInput(me, ft, False)
        return ok
    except Exception:
        return False


WAIT_HOOK_RECHECK_SEC = 300        # 새 Orca 프로필·옛 훅 줄을 다시 보는 간격


def _wait_hooks_stale(text, platform=None):
    """우리 줄이 하나도 없거나, 지금 판과 다른 우리 줄이 있는가. 사용자가 일부만 지운 것은 그대로 둔다."""
    ours = [h.get("command") for groups in (json.loads(text).get("hooks") or {}).values() if isinstance(groups, list)
            for grp in groups if _is_wait_group(grp) for h in grp["hooks"]]
    now = {wait_hook_command(k, platform) for k in WAIT_KINDS}
    return not ours or any(c not in now for c in ours)


def upgrade_wait_hooks(runtime, path=None, platform=None):
    """앱 시작 때와 그 뒤 주기로: 베타를 켠 사용자의 설정 파일에서 옛 Token Pet 줄을 새 형식으로 바꾸고, 새로 생긴 Orca
    프로필에 줄을 넣는다 → 썼는가. 다른 줄·글자는 그대로. 꺼져 있거나 ~/.claude 에 우리 줄이 없으면(사용자가 뺐다) 손대지 않는다."""
    if not wait_hooks_wanted(runtime) or not wait_hooks_installed(path):
        return False
    wrote = False
    for p in ([path] if path else claude_settings_paths()):
        try:
            _real, text, _bom, _raw = _settings_read(p)
            if text is not None and not _wait_hooks_stale(text, platform):
                continue
        except (OSError, ValueError, AttributeError):   # 못 읽거나 틀린 파일은 그대로 둔다
            continue
        wrote = bool(install_wait_hooks(p, platform)[0]) or wrote
    return wrote


def wait_hooks_recheck(state, runtime, now):
    """화면 쪽이 0.5초마다 부른다: 켜져 있으면 처음 한 번과 WAIT_HOOK_RECHECK_SEC 마다 upgrade_wait_hooks 를 뒤에서 → 스레드 또는 None."""
    if not wait_hooks_wanted(runtime) or now < state.get("hook_check_at", now):
        return None
    state["hook_check_at"] = now + WAIT_HOOK_RECHECK_SEC
    th = threading.Thread(target=lambda: upgrade_wait_hooks(runtime), daemon=True, name="hook-upgrade")
    th.start()
    return th


def wait_summary_segment(n_wait, n_done):
    """필 첫 줄 맨 앞에 붙는 구간 ("notice", [(TR 키, n), ...]) 또는 None(보일 게 없음)."""
    items = [(k, n) for k, n in (("wait_n", n_wait), ("done_n", n_done)) if n and n > 0]
    return ("notice", items) if items else None


def start_wait_listener(board, port=WAIT_HOOK_PORT, clock=None):
    """127.0.0.1 UDP 에서 훅 신호를 받아 board 에 적는 데몬 스레드 → 소켓(닫으면 멈춘다) 또는 None.

    포트를 못 열면(다른 프로그램이 쓰는 중) None — 기능만 조용히 쉬고 앱은 그대로다.
    """
    import socket
    clock = clock or time.monotonic
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", int(port)))
    except OSError as e:
        _dbg("wait listener: bind failed", type(e).__name__)
        try:
            sock.close()
        except Exception:
            pass
        return None

    def loop():
        while True:
            try:
                data, addr = sock.recvfrom(512)
            except OSError:
                return               # 닫혔다
            if not addr or addr[0] != "127.0.0.1":
                continue
            msg = parse_wait_message(data)
            if msg:
                board.note(msg[0], msg[1], clock(), handle=msg[2], term=msg[3], tty=msg[4])

    threading.Thread(target=loop, daemon=True, name="wait-listener").start()
    return sock


LOG_DIRS = [
    os.path.expanduser("~/.claude/projects"),
    os.path.expanduser("~/.config/claude/projects"),
]

# ─────────────────────── 로그 파싱 ───────────────────────

def _iter_log_files():
    for d in LOG_DIRS:
        if os.path.isdir(d):
            yield from glob.glob(os.path.join(d, "**", "*.jsonl"), recursive=True)


def _usage_number(src, key):
    """usage 안의 수치 하나 → 유한한 수. 없으면 0, 못 쓰는 값이면 None.

    이 파일들은 Claude Code 가 쓰고 우리는 읽기만 한다. 그래서 문자열이나
    nan/inf 가 한 칸 들어오는 일을 '있을 수 없는 일'로 두면 안 된다 — 예전에는
    그런 줄 하나가 곱셈에서 TypeError 를 내며 집계 전체를 죽였다.
    bool 을 걸러 내는 것은 파이썬에서 True 가 int 이기 때문이다(True*5 = 5).
    """
    v = src.get(key)
    if v is None:
        return 0                       # 없는 칸은 0 — 정상이다
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None                    # 문자열 등 — 이 줄은 못 쓴다
    if v != v or v in (float("inf"), float("-inf")):
        return None                    # nan / ±inf
    if v < 0:
        return None                    # 음수 토큰 수는 있을 수 없다
    if isinstance(v, int):
        # 파이썬 int 는 자릿수 제한이 없어서 float 로 못 옮기는 값이 올 수 있다.
        # 그대로 두면 곱셈에서 OverflowError 가 나며 집계가 죽는다.
        try:
            float(v)
        except OverflowError:
            return None
    return v


def _weigh_usage(usage):
    """usage → (total, noncache) 비용 가중 토큰. 못 쓰는 줄이면 None.

    실제 한도는 비용 기준으로 차감되는 것으로 보이므로 API 단가 비율로 가중
    (입력1/출력5/캐시읽기0.1) → 사용 패턴(캐시 비중)이 바뀌어도 학습한 급증 한도가 유지됨.
    캐시 쓰기는 TTL별 단가가 달라(5m 1.25 / 1h 2.0) usage["cache_creation"]
    세부 값으로 나눠 가중하고, 없으면 구버전 로그로 보고 평면 필드×1.25.

    수치 칸 중 하나라도 수가 아니거나 유한하지 않으면 (0 이나 추측값으로
    때우지 않고) None 을 돌려준다 — 그 줄만 버리고 나머지는 그대로 센다.
    """
    w_in = _usage_number(usage, "input_tokens")
    out = _usage_number(usage, "output_tokens")
    cw_flat = _usage_number(usage, "cache_creation_input_tokens")
    cr = _usage_number(usage, "cache_read_input_tokens")
    if None in (w_in, out, cw_flat, cr):
        return None
    w_out = out * 5.0
    cc = usage.get("cache_creation")
    if cc is not None and not isinstance(cc, dict):
        return None                    # 있는데 dict 가 아니면 못 쓰는 줄
    if isinstance(cc, dict):
        cw_5m = _usage_number(cc, "ephemeral_5m_input_tokens")
        cw_1h = _usage_number(cc, "ephemeral_1h_input_tokens")
        if None in (cw_5m, cw_1h):
            return None
        rest = max(0, cw_flat - cw_5m - cw_1h)   # 분류 안 된 나머지는 5m 단가로
        w_cw = cw_5m * 1.25 + cw_1h * 2.0 + rest * 1.25
    else:
        w_cw = cw_flat * 1.25                    # 구버전 로그 호환
    w_cr = cr * 0.1
    noncache = w_in + w_out + w_cw
    total = noncache + w_cr
    # 각 칸은 유한해도 곱하고 더하다 inf 가 될 수 있다(예: 1e308 × 5).
    # 그런 줄을 합계에 넣으면 그 뒤 게이지가 전부 inf 가 된다.
    if total != total or total in (float("inf"), float("-inf")):
        return None
    return total, noncache


# 파일마다 읽은 자리와 뽑아 둔 줄(#44). 30초마다 7일치 로그를 처음부터 다시 해석하면 로그가 많은
# 환경에서는 한 번에 1분이 넘는다. 그래서 덧붙은 바이트만 읽고, 결과는 매번 이 캐시에서 전체 파싱과 같은
# 순서·같은 규칙으로 다시 만든다. 창(since) 밖의 줄과 사라진 파일은 들고 있지 않는다.
_usage_log_cache = {}                  # 경로 → _UsageLogFile
_usage_log_lock = threading.Lock()
_USAGE_MARK_BYTES = 64                 # 읽은 자리 바로 앞 바이트 — 같은 파일이 제자리에서 다시 쓰였는지 본다


class _UsageRows:
    """해석한 줄들을 열(column)로 담는다. 한 칸은 (key, ts, total, noncache, model) 이다.

    줄마다 튜플 둘, 키 튜플 하나와 id 문자열 둘, 수 객체 둘을 따로 두면 그 껍데기가 내용보다 크다(#44).
    그래서 필드별 목록에 나눠 담고, 가중치는 array 에, 키는 bytes 하나(_usage_key)로 둔다.
    """
    __slots__ = ("key", "ts", "total", "noncache", "model")

    def __init__(self, key=(), ts=(), total=(), noncache=(), model=()):
        self.key = list(key)
        self.ts = list(ts)
        self.total = array.array("d", total)
        self.noncache = array.array("d", noncache)
        self.model = list(model)

    def __len__(self):
        return len(self.key)

    def columns(self):
        return self.key, self.ts, self.total, self.noncache, self.model

    def add(self, key, ts, total, noncache, model):
        if self.key and key == self.key[-1]:
            key = self.key[-1]           # 같은 요청의 이어지는 줄은 키를 한 번만 든다
        self.key.append(key)
        self.ts.append(ts)
        self.total.append(total)
        self.noncache.append(noncache)
        self.model.append(model)

    def copy(self):
        return _UsageRows(*self.columns())

    def since(self, start):
        """start 이후의 줄만. 뺄 것이 없으면 자신을 그대로 준다."""
        if not self.ts or min(self.ts) >= start:
            return self
        keep = [i for i, ts in enumerate(self.ts) if ts >= start]
        return _UsageRows(*([column[i] for i in keep] for column in self.columns()))


class _UsageLogFile:
    """로그 파일 하나의 캐시.

    rows 는 줄 끝("\n" 또는 홀로 선 "\r")까지 온 줄(다시 읽지 않는다), tail 은 아직 끝나지 않은 마지막
    줄이다 — 전체 파싱처럼 세되 offset 을 넘기지 않아, 줄이 완성되면 그 자리부터 다시 읽는다.
    """
    __slots__ = ("ident", "size", "mtime_ns", "offset", "mark", "floor", "rows", "tail")


def _usage_key(mid, rid):
    """(message.id, requestId) → 중복 판단 키 하나. 둘 다 없으면 None(판단 불가).

    둘 다 문자열이면 NUL 로 이은 bytes(작다), 그 밖(하나가 없거나 NUL 이 든 값)은 튜플 그대로 — bytes 와
    튜플은 서로 같아지지 않고, 어느 쪽도 다른 (mid, rid) 를 같은 키로 만들지 않는다.
    """
    if mid is not None and rid is not None and "\0" not in mid and "\0" not in rid:
        return (mid + "\0" + rid).encode("utf-8", "surrogatepass")
    if mid is None and rid is None:
        return None
    return (mid, rid)


def _usage_row(line, since):
    """로그 한 줄 → (key, ts, total, noncache, model). 셀 것이 없으면 None. key 는 _usage_key."""
    line = line.strip()
    if not line:
        return None
    try:
        obj = json.loads(line)
    except json.JSONDecodeError:
        return None
    # 한 줄의 '모양'부터 확인한다. 이 파일은 Claude Code 가 쓰고
    # 우리는 읽기만 하므로, 예상 못 한 타입이 들어오면 그 줄만
    # 버리고 나머지는 계속 센다 — 예외로 집계를 통째로 죽이지 않는다.
    if not isinstance(obj, dict):
        return None
    msg = obj.get("message")
    if msg is None:
        msg = {}
    if not isinstance(msg, dict):
        return None
    usage = msg.get("usage")
    if usage is None:
        usage = obj.get("usage")
    if not isinstance(usage, dict) or not usage:
        return None
    ts_raw = obj.get("timestamp")
    if not isinstance(ts_raw, str) or not ts_raw:
        return None
    try:
        ts = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    # 시간대 없는 값은 창(aware)과 비교하면 TypeError 가 난다
    if ts.tzinfo is None:
        return None
    # 창 밖 레코드가 중복 키를 먼저 선점하면 창 안의 같은
    # 메시지가 통째로 사라지므로 시간 검사를 먼저 한다
    if ts < since:
        return None
    # 못 쓰는 줄은 여기서 버린다 — 중복 키를 건드리기 전에.
    # 나중에 버리면 그 줄이 (message.id, requestId) 를 선점해
    # 같은 메시지의 멀쩡한 줄이 '중복'으로 사라진다.
    weighed = _weigh_usage(usage)
    if weighed is None:
        return None
    total, noncache = weighed
    if total <= 0:
        return None
    model = msg.get("model")
    if model is None:
        model = ""
    if not isinstance(model, str):
        return None               # 모델 이름이 문자열이 아니면 못 쓰는 줄
    mid, rid = msg.get("id"), obj.get("requestId")
    # 키로 쓸 값은 문자열이어야 한다. 리스트/딕셔너리가 오면
    # seen 에 넣는 순간 TypeError 로 집계가 통째로 죽는다.
    if not all(x is None or isinstance(x, str) for x in (mid, rid)):
        return None
    return _usage_key(mid, rid), ts, total, noncache, sys.intern(model.lower())


def _refresh_usage_log(path, since, cached):
    """path 의 캐시를 지금 파일에 맞춘다 → _UsageLogFile, 창 밖 파일이면 None. OSError 는 올려 보낸다.

    크기·mtime·파일 객체가 그대로면 열리는지만 보고 읽지 않는다(못 여는 파일은 전체 파싱처럼 OSError 로
    건너뛴다). 같은 파일이 커졌고 읽은 자리 앞 바이트가 같으면 덧붙은
    부분만 읽는다. 그 밖(줄어듦·교체·커지지 않고 바뀜·제자리 다시 쓰기·창이 뒤로 감)은 처음부터 읽는다.
    """
    st = os.stat(path)
    if datetime.fromtimestamp(st.st_mtime, tz=timezone.utc) < since:
        return None
    ident = (st.st_dev, st.st_ino)
    if cached is not None and (cached.ident != ident or since < cached.floor):
        cached = None
    if cached is not None and (st.st_size, st.st_mtime_ns) == (cached.size, cached.mtime_ns):
        open(path, "rb").close()
        if since > cached.floor:       # 창이 앞으로 갔다 — 빠진 줄은 메모리에서만 버린다
            cached.rows = cached.rows.since(since)
            cached.tail = cached.tail.since(since)
            cached.floor = since
        return cached
    with open(path, "rb") as f:
        offset, mark, rows = 0, b"", _UsageRows()
        if cached is not None and st.st_size > cached.size:
            f.seek(cached.offset - len(cached.mark))
            if f.read(len(cached.mark)) == cached.mark:
                offset, mark = cached.offset, cached.mark
                rows = cached.rows.since(since)
                if rows is cached.rows:
                    rows = rows.copy()         # 읽다 실패해도 캐시의 것은 그대로
        f.seek(offset)
        tail = _UsageRows()
        # 바이너리로 먼저 자르고 그다음 해독한다 — 읽은 경계가 글자 중간에 걸리지 않는다.
        for raw in f:
            # 바이너리 반복은 b"\n" 에서만 끊는다. 텍스트 모드는 홀로 선 "\r" 에서도 줄을 나누므로, "\n" 없이
            # 끝난 덩어리(파일 끝)는 마지막 "\r" 까지를 읽은 줄로 친다. 맨 끝 바이트의 "\r" 은 뒤에 "\n" 이
            # 올 수 있어 남겨 둔다.
            end = len(raw) if raw.endswith(b"\n") else raw.rfind(b"\r", 0, len(raw) - 1) + 1
            for out, part in ((rows, raw[:end]), (tail, raw[end:])):
                # 텍스트 모드의 줄 나누기와 같게 "\r" 도 줄 끝이다(str.splitlines 는 U+2028 에서도 잘라 다르다).
                for line in part.decode("utf-8", "ignore").replace("\r", "\n").split("\n"):
                    row = _usage_row(line, since)
                    if row is not None:
                        out.add(*row)
            offset += end
            mark = (mark + raw[max(0, end - _USAGE_MARK_BYTES):end])[-_USAGE_MARK_BYTES:]
    fresh = _UsageLogFile()
    fresh.ident, fresh.size, fresh.mtime_ns = ident, st.st_size, st.st_mtime_ns
    fresh.offset, fresh.mark, fresh.floor = offset, mark, since
    fresh.rows, fresh.tail = rows, tail
    return fresh


def parse_usage_entries(since: datetime):
    """since 이후의 (timestamp, total_tokens, model, noncache). 메시지 중복 제거.

    Claude Code는 콘텐츠 블록마다 한 줄씩 기록해서 같은
    (message.id, requestId)가 여러 번 나오는데, 앞줄은 스트리밍 도중의
    부분 스냅샷이다. 그래서 먼저 온 줄이 아니라 가중 합이 가장 큰 줄
    (동률이면 더 늦은 timestamp)만 남긴다.

    파일은 덧붙은 부분만 다시 읽는다(_refresh_usage_log). 중복 제거는 파일별로 미리 하지 않고 여기서
    파일·줄 순서대로 매번 다시 한다 — 창이 움직이면 어느 줄이 남는지가 바뀌기 때문이다.
    """
    entries, seen = [], {}
    with _usage_log_lock:
        live = {}
        for path in _iter_log_files():
            try:
                log = _refresh_usage_log(path, since, _usage_log_cache.get(path))
            except OSError:
                continue
            if log is None:
                continue
            live[path] = log
            for rows in (log.rows, log.tail):
                for key, ts, total, noncache, model in zip(*rows.columns()):
                    entry = (ts, total, model, noncache)
                    if key is None:       # 키가 없으면 중복 판단 불가 → 그대로 집계
                        entries.append(entry)
                        continue
                    idx = seen.get(key)
                    if idx is None:
                        seen[key] = len(entries)
                        entries.append(entry)
                    else:
                        prev = entries[idx]
                        if (entry[1], entry[0]) > (prev[1], prev[0]):
                            entries[idx] = entry
        # 이번에 보지 못한 파일(지워졌거나 창 밖)은 버린다.
        _usage_log_cache.clear()
        _usage_log_cache.update(live)
    entries.sort(key=lambda e: e[0])
    return entries


# 상위 티어 모델 패밀리, 최신 우선 (모델별 주간 한도가 걸리는 대상)
PREMIUM_FAMILIES = ["fable", "mythos", "opus"]

def _detect_model_keyword(wk_entries, all_entries):
    """모델별 급증 레인의 대상 자동 감지 — 서버의 모델별 행이 없을 때만 쓴다.
    주어진 창에서 사용된 가장 최신 상위 티어 (없으면 전체 로그에서)."""
    for pool in (wk_entries, all_entries):
        for fam in PREMIUM_FAMILIES:          # 최신 우선
            if any(fam in e[2] and e[1] > 0 for e in pool):
                return fam
    return "opus"


# ─────────────── 급증 감지 (로그는 이것에만 쓴다) ───────────────
# 사용자 결정 2026-10-05: "추정 로그치 적는건 이제 없애자 … 로그로 급증감지만 살려놔".
# 필의 숫자는 언제나 서버 값이고, 로그는 "평소보다 갑자기 많이" 쓰는지만 본다.
#
# 급증의 바닥값(limit × base_pct × mult / 100)에 쓰는 limit 은 사람이 넣지 않는다.
# 서버가 준 사용률과 그 창 안의 로그 가중 합으로 역산해 메모리에만 둔다(learn_lane).
# **학습값이 없는 레인은 급증을 판정하지 않는다** — 근거 없는 기본 한도로 오경보를 내느니
# 알림이 없는 쪽이 낫다(예전의 8M/60M/15M 은 공식값이 아닌 추정치였다).
#
# 레인: session / weekly / opus(Claude 모델별 — 키 이름은 역사적 이름이다), codex_session /
# codex_weekly. 이 dict 는 RUNTIME 이 아니고 저장되지도 않는다 — RUNTIME 에 넣으면 설정
# 저장이 그것을 디스크로 옮길 수 있고, 그러면 없어진 한도 키가 되살아난다.
LEARNED_LIMITS = {}

LEARN_ALPHA = 0.3        # 지수이동평균 가중치 — 새 표본에 0.3
_LEARN_FETCH_SLOT = "_fetch_keys"   # learned 안에서 제공자별 마지막 학습 응답 키를 두는 자리
LEARN_MIN_PCT = 5.0      # 이보다 작은 사용률에서는 분모가 작아 역산이 폭주한다
SPIKE_GATE = 2.5         # 직전 활동 속도의 몇 배부터 급증인가

# 창 길이(초). Claude 는 세션 5시간·주간 7일·모델별 7일. Codex 는 서버가 준 창 길이를 쓰고,
# 그 값을 모를 때만 이 값으로 떨어진다(codex_window_seconds).
CLAUDE_LANE_WINDOWS = {"session": SESSION_HOURS * 3600, "weekly": 7 * 86400,
                       "opus": 7 * 86400}
CODEX_LANE_WINDOWS = {"codex_session": SESSION_HOURS * 3600, "codex_weekly": 7 * 86400}


def _finite_nonneg(value):
    """수 하나 → 유한한 0 이상 float, 아니면 None(bool·문자열·nan·inf·음수)."""
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        v = float(value)
    except (OverflowError, ValueError):
        return None
    if not math.isfinite(v) or v < 0:
        return None
    return v


def is_spike(burn, base, limit, base_pct, mult=1.0):
    """최근 5분 소비(burn)가 급증인가.

    floor = limit × base_pct × mult / 100. burn 이 floor 이상이고 직전 활동 속도(base)의
    2.5배 이상(base 가 작으면 floor/5 를 하한으로)일 때만 급증이다.
    limit 이 없거나 0 이하이면 판정하지 않는다(False) — 학습 전에는 알림이 없다.
    """
    lim = _finite_nonneg(limit)
    if not lim:
        return False
    floor = lim * base_pct * (mult or 1.0) / 100
    return burn >= floor and burn >= SPIKE_GATE * max(base, floor / 5)


def learn_limit(prev, pct, total, alpha=LEARN_ALPHA):
    """서버 사용률 pct(0–100)와 그 창의 로그 가중 합 total → 새 한도. 배울 게 없으면 prev.

    limit = total / (pct/100), 직전 값이 있으면 prev + α × (표본 − prev).
    pct < 5 이거나 total 이 0 이면 배우지 않는다 — 0 한도는 모든 burn 을 급증으로 만든다.
    """
    p = _finite_nonneg(pct)
    tot = _finite_nonneg(total)
    if p is None or tot is None or p < LEARN_MIN_PCT or tot <= 0:
        return prev
    sample = tot / (p / 100.0)
    if not math.isfinite(sample) or sample <= 0:
        return prev
    base = _finite_nonneg(prev)
    if not base:
        return sample
    return base + alpha * (sample - base)


def window_total(entries, reset, window_seconds, model_kw=None):
    """리셋 시각 reset 과 창 길이로 정한 창(reset − window 이후)의 로그 **총** 가중 합.

    서버 %는 비용 전체 기준으로 보이므로 noncache 가 아니라 total(엔트리의 두 번째 값)을
    쓴다. model_kw 를 주면 모델 이름에 그 키워드가 든 엔트리만 센다(모델별 레인).
    """
    start = reset - timedelta(seconds=window_seconds)
    return sum(e[1] for e in entries
               if e[0] >= start and (model_kw is None or model_kw in e[2]))


def learn_lane(learned, lane, pct, reset, window_seconds, entries, model_kw=None):
    """한 레인의 한도를 learned[lane] 에 학습한다(제자리 갱신). 새 값 또는 None.

    배울 게 없으면(리셋 시각을 모름·창 길이를 모름·p < 5·T = 0) 키를 만들지 않는다 —
    키가 없다는 사실이 '학습 전에는 급증 없음'을 떠받친다.
    """
    if not isinstance(reset, datetime) or not window_seconds:
        return learned.get(lane)
    value = learn_limit(learned.get(lane), pct,
                        window_total(entries or (), reset, window_seconds, model_kw))
    if value is None:
        return None
    learned[lane] = value
    return value


def model_keyword_from_rows(rows):
    """서버 모델별 행(_label_order 2 또는 5)의 라벨에서 모델 패밀리를 정한다. 없으면 None.

    라벨이 패밀리 이름 그대로("Fable")이거나 그것을 품은 문장("Claude Opus 5 weekly")이어도
    읽힌다. 패밀리를 찾지 못한 모델 행은 건너뛴다.
    """
    for row in rows or ():
        try:
            label = str(row[0])
        except (TypeError, IndexError):
            continue
        if _label_order(label) not in (2, 5):
            continue
        low = label.lower()
        for fam in PREMIUM_FAMILIES + ["sonnet", "haiku"]:
            if fam in low:
                return fam
    return None


def _burn_windows(entries, now, model_kw=None):
    """(직전 5분 burn, 그 앞 25분의 활동 버킷 평균). 둘 다 noncache(캐시 읽기 제외).

    직전 25분을 5분 버킷 5개로 나눠, 활동이 있던 버킷만 평균한다. 유휴 구간(0)을
    평균에 넣으면 base 가 실제 활동 속도보다 낮게 잡혀 2.5배 게이트가 무력화된다.
    """
    five_ago = now - timedelta(minutes=5)
    thirty_ago = now - timedelta(minutes=30)
    burn = 0.0
    buckets = [0.0] * 5
    for e in entries:
        if model_kw is not None and model_kw not in e[2]:
            continue
        if e[0] >= five_ago:
            burn += e[3]
        elif e[0] >= thirty_ago:
            idx = int((e[0] - thirty_ago).total_seconds() // 300)
            if 0 <= idx < 5:
                buckets[idx] += e[3]
    active = [b for b in buckets if b > 0]
    return burn, (sum(active) / len(active) if active else 0.0)


def claude_spikes(entries, now, model_kw, learned=None, mult=1.0):
    """Claude 급증 → {"session", "weekly", "opus"}: bool. 학습값이 없는 레인은 False.

    세션·주간은 모든 엔트리, 모델별(opus — 역사적 키 이름)은 model_kw 가 든 엔트리의 burn.
    """
    learned = LEARNED_LIMITS if learned is None else learned
    burn_all, base_all = _burn_windows(entries, now)
    burn_opus, base_opus = _burn_windows(entries, now, model_kw)
    return {
        "session": is_spike(burn_all, base_all, learned.get("session"),
                            SPIKE_BASE["session"], mult),
        "weekly":  is_spike(burn_all, base_all, learned.get("weekly"),
                            SPIKE_BASE["weekly"], mult),
        "opus":    is_spike(burn_opus, base_opus, learned.get("opus"),
                            SPIKE_BASE["opus"], mult),
    }


def compute_usage(runtime=None, model_keyword=None):
    """급증 감지용 로그 스냅샷. **사용량 게이지는 내지 않는다** — 숫자는 서버 값이다.

    model_keyword: 모델별 레인의 대상(서버의 모델별 행에서 정한 것, model_keyword_from_rows).
    없으면 로그에서 자동 감지한다. runtime 은 spike_mult 만 읽는다.
    급증 판정은 LEARNED_LIMITS 의 학습값으로만 한다 — 학습 전 레인은 언제나 False.
    """
    rt = RUNTIME if runtime is None else runtime
    now = datetime.now(timezone.utc)
    entries = parse_usage_entries(now - timedelta(days=7))
    kw = str(model_keyword or "").lower().strip()
    if not kw:
        kw = _detect_model_keyword(entries, entries)

    # 소비 급증 감지 — "평소보다 갑자기 많이" 쓸 때만.
    # 캐시 읽기 토큰은 제외(항상 커서 오탐 유발)하고,
    # 최근 5분 소비가 (a) 한도 대비 임계치 이상 AND (b) 직전 활동 속도의 2.5배 이상
    burn_all = _burn_windows(entries, now)[0]
    burn_opus = _burn_windows(entries, now, kw)[0]
    try:
        mult = float(rt.get("spike_mult", 1.0)) or 1.0
    except (TypeError, ValueError):
        mult = 1.0
    spikes = claude_spikes(entries, now, kw, mult=mult)
    return {
        "burn_5m": burn_all,
        "burn_5m_opus": burn_opus,
        "spikes": spikes,
        "model_kw": kw,
        "last_activity": entries[-1][0] if entries else None,
        # 창 안에서 실제로 집계된 항목 수. 0 은 '쓰지 않았다'가 아니라 '읽을 게 없다'는
        # 뜻이다(온보딩 판정이 쓴다 — compute_onboard_state).
        "entries": len(entries),
        # 엔트리 자체. 새로고침 워커가 한도를 학습할 때 같은 패스의 로그를 다시 읽지 않고
        # 쓴다(learn_server_limits). 필·리포트는 이것을 숫자로 보여 주지 않는다.
        "rows": entries,
        "now": now,
    }

# ─────────────────────── Admin API (선택) ───────────────────────

# 마지막 비용 조회가 어떻게 실패했는지. OAUTH_STATUS["last_error"] 와 같은 뜻, 같은 어휘다
# ("http:<code>" | "net" | "parse", 성공하면 None) — 새 패턴을 만들지 않는다.
#
# 이것이 있어야 하는 이유는 '모르는 것'과 '실패한 것'이 다른 사실이기 때문이다. 전에는
# fetch_api_cost 가 모든 예외를 삼키고 None 을 돌려줬고, roam_summary 는 그 None 을
# ("status", "loading") 으로 옮겼다. 그래서 키를 잘못 넣은 사용자는 "잠시만 기다리세요" 를
# 영원히 봤다 — 실패를 무해해 보이는 상태로 위장한 것이고, 토큰이 거부됐는데 세션 ≈0% 를
# 그리던 Claude 쪽 결함과 같은 부류다.
#
# **키 값은 여기 들어가지 않는다.** 남기는 것은 실패의 종류뿐이다(CLAUDE.md Privacy).
API_STATUS = {"last_error": None}

# 마지막 OAuth 응답의 extra_usage 원본(크레딧 행이 만들어졌을 때만). 금액 문자열을
# **표시 시점의** RUNTIME["credit_display"] 로 만들기 위해 남긴다 — 파싱 시점에 문자열로
# 굳히면 180초 캐시 동안 옛 모드가 그대로 남는다.
#
# 이 값을 읽는 것은 새로고침 워커뿐이고, roam_summary_text 는 state 로 받는다. 어댑터가
# 새 모듈 전역을 이름으로 참조하면 창 없는 시험(손수 만든 스코프)이 깨지기 때문이다.
OAUTH_EXTRA = {"credit": None}


def api_error_kind(last_error):
    """마지막 비용 조회 실패의 종류 → "key" | "transient" | None.

    가르는 기준은 심각도가 아니라 **사용자가 할 일이 있느냐**다. 401/403 은 키를 고치면
    되는 상태이고("key"), 나머지 실패는 고칠 키가 없다("transient") — 5xx 도, 망 장애도,
    깨진 본문도 사용자 쪽에서 할 수 있는 일이 없다. 그 둘을 한 문구로 묶으면 둘 중 하나는
    반드시 거짓 안내가 된다: 망이 끊겼을 뿐인 사람에게 "설정에서 키를 확인하세요" 는
    멀쩡한 키를 의심하게 만들고, 키가 거부된 사람에게 "잠시 후 다시 시도합니다" 는
    영영 오지 않을 성공을 기다리게 한다.

    실패가 없으면 None — '아직 조회 중'은 실패가 아니다.
    """
    if not last_error:
        return None
    return "key" if last_error in ("http:401", "http:403") else "transient"


def fetch_api_cost(start_dt):
    """start_dt(UTC)부터 지금까지 비용(USD). 키가 없거나 조회가 실패하면 None.

    실패하면 그 **종류**를 API_STATUS["last_error"] 에 남기고, 성공하면 None 으로 되돌린다.
    일시적 장애 뒤에 경고가 눌러앉으면 그것도 거짓말이라 초기화가 기록만큼 중요하다.

    키가 아예 없는 것은 실패가 아니다 — 안내(need_admin_key) 대상이므로 last_error 를
    건드리지 않는다. 있던 기록을 지우지도 않는다: 키를 지웠다고 지난 조회가 성공한 것이
    되지는 않는다.

    전송 실패와 본문 해석 실패는 따로 잡는다. 둘을 한 try 로 묶으면 JSON 오류가 "net" 으로
    보고되고, 사용자가 할 일이 있는 경우(키)와 없는 경우(망)를 가르는 근거가 사라진다.
    _dbg 줄에는 상태 코드와 예외 클래스 이름만 쓴다 — 키도, 응답 본문도 쓰지 않는다.
    """
    key = RUNTIME.get("admin_key", "")
    if not key:
        return None
    url = ("https://api.anthropic.com/v1/organizations/cost_report"
           f"?starting_at={start_dt:%Y-%m-%dT%H:%M:%SZ}&bucket_width=1d")
    req = urllib.request.Request(url, headers={
        "x-api-key": key, "anthropic-version": "2023-06-01"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        # HTTPError 는 URLError 의 하위형이라 반드시 먼저 잡는다. 401/403 이 여기 섞이면
        # 거부된 키가 망 장애로 보고된다.
        API_STATUS["last_error"] = "http:%s" % e.code
        _dbg("api cost: http", e.code)
        return None
    except Exception as e:
        API_STATUS["last_error"] = "net"
        _dbg("api cost: net", type(e).__name__)
        return None
    try:
        data = json.loads(raw.decode())
        total = 0.0
        for b in data.get("data", []):
            for item in b.get("results", []):
                amt = item.get("amount")
                total += float(amt.get("value", 0)) if isinstance(amt, dict) else float(amt or 0)
    except Exception as e:
        API_STATUS["last_error"] = "parse"
        _dbg("api cost: parse", type(e).__name__)
        return None
    API_STATUS["last_error"] = None
    return total


def fetch_api_cost_today():
    now = datetime.now(timezone.utc)
    return fetch_api_cost(now.replace(hour=0, minute=0, second=0, microsecond=0))


def fetch_api_cost_month():
    now = datetime.now(timezone.utc)
    return fetch_api_cost(now.replace(day=1, hour=0, minute=0, second=0, microsecond=0))


# ─────────────── Codex API 비용 (OpenAI Admin API, 선택) ───────────────
# Anthropic 쪽(fetch_api_cost / API_STATUS)과 대칭이다. 실패 종류의 어휘도 같아서
# api_error_kind 를 그대로 쓴다("http:<code>" | "net" | "parse", 성공하면 None).
# 키는 RUNTIME["openai_admin_key"] — ~/.claude_pet.json 에 평문으로 저장된다(Admin 키와 같은 처리).
# **키 값은 상태에도 _dbg 에도 남기지 않는다**(CLAUDE.md Privacy).
CODEX_API_STATUS = {"last_error": None}
CODEX_COST_URL = "https://api.openai.com/v1/organization/costs"
CODEX_COST_MAX_PAGES = 12      # 페이지 처리의 안전 상한 — 31일 버킷이면 보통 한 장이다


def fetch_codex_cost(start_dt):
    """start_dt(UTC)부터 지금까지 OpenAI 조직 비용(USD). 키가 없거나 조회가 실패하면 None.

    응답은 data[].results[].amount.value 를 모두 더한다. has_more 이면 next_page 를
    page= 로 넘겨 다음 장을 읽는다. 키가 없는 것은 실패가 아니다(안내 대상) — 상태를
    건드리지 않는다. 전송 실패와 본문 해석 실패는 따로 분류한다(fetch_api_cost 와 같은 이유).
    """
    key = RUNTIME.get("openai_admin_key", "")
    if not key:
        return None
    base = {"start_time": str(int(start_dt.timestamp())), "bucket_width": "1d", "limit": "31"}
    headers = {"Authorization": "Bearer " + key, "Accept": "application/json"}
    total, page = 0.0, None
    for _ in range(CODEX_COST_MAX_PAGES):
        query = dict(base)
        if page:
            query["page"] = page
        req = urllib.request.Request(CODEX_COST_URL + "?" + urllib.parse.urlencode(query),
                                     headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            CODEX_API_STATUS["last_error"] = "http:%s" % e.code
            _dbg("codex cost: http", e.code)
            return None
        except Exception as e:
            CODEX_API_STATUS["last_error"] = "net"
            _dbg("codex cost: net", type(e).__name__)
            return None
        try:
            data = json.loads(raw.decode("utf-8"))
            for bucket in data.get("data") or []:
                for item in bucket.get("results") or []:
                    amt = item.get("amount")
                    total += float(amt.get("value", 0)) if isinstance(amt, dict) else float(amt or 0)
            page = data.get("next_page") if data.get("has_more") else None
        except Exception as e:
            CODEX_API_STATUS["last_error"] = "parse"
            _dbg("codex cost: parse", type(e).__name__)
            return None
        if not page:
            break
    else:
        # 상한까지 읽고도 다음 장이 남았다 — 잘린 합을 비용으로 보이지 않는다. 키 문제가
        # 아니므로 api_error_kind 는 transient(일시적으로 못 가져옴)로 읽는다.
        CODEX_API_STATUS["last_error"] = "pages"
        _dbg("codex cost: page cap", CODEX_COST_MAX_PAGES)
        return None
    CODEX_API_STATUS["last_error"] = None
    return total


# '오늘'과 '이번 달'의 정의는 Anthropic 쪽(fetch_api_cost_today/month)과 같다 — 두 제공자의
# 비용이 같은 기준으로 나란히 보이게.
def fetch_codex_cost_today():
    now = datetime.now(timezone.utc)
    return fetch_codex_cost(now.replace(hour=0, minute=0, second=0, microsecond=0))


def fetch_codex_cost_month():
    now = datetime.now(timezone.utc)
    return fetch_codex_cost(now.replace(day=1, hour=0, minute=0, second=0, microsecond=0))

# ─────────────── OAuth 사용량 API (정확 모드) ───────────────
# Claude Code의 /usage 명령이 쓰는 것과 같은 엔드포인트.
# 성공하면 서버가 계산한 정확한 %를 그대로 표시한다. 실패(토큰 없음/429 등)하면
# 숫자 대신 상태 문구를 보인다 — 로그 추정으로 내려가지 않는다(2026-10-05).

OAUTH_USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
OAUTH_CACHE_SEC = 180   # 과호출 시 429 → 3분 캐시 필수
# 실패한 조회는 이만큼만 캐시한다(성공과 429는 OAUTH_CACHE_SEC 그대로). 일시적 네트워크
# 장애나 5xx 뒤에 3분 내내 숫자 없는 상태에 머물지 않기 위함. 429만은 예외 — 위 캐시가
# 존재하는 이유가 바로 과호출이라, 429 뒤에 더 빨리 다시 두드리면 안 된다.
OAUTH_FAIL_RETRY_SEC = 60
OAUTH_TOKEN_RETRY = 120   # 토큰 못 읽었을 때 재시도 간격(초)
# 키체인을 조용히 다루기 위한 한도. 키체인 비밀값을 읽는 일 자체가 프롬프트의 기회다 — 로그인
# 키체인이 잠겨 있거나, Claude Code 가 항목을 다시 쓰는 찰나이거나, 항목의 접근 목록이 바뀐
# 순간이면 macOS 가 SecurityAgent 창을 띄운다. v1.1.0 까지는 만료 확인이 30초마다 비밀값을
# 복호화했다(하루 2,880번). 이제 만료 시각은 마지막으로 읽은 값을 기억해 두고 쓴다.
KEYCHAIN_FACTS_TTL = 1800          # 평소 만료 확인용 재조회 간격(초)
KEYCHAIN_FACTS_MIN_INTERVAL = 60   # 만료가 가까울 때도 이보다 자주 읽지 않는다(초)
KEYCHAIN_PROMPT_WINDOW_SEC = 120   # 사용자가 직접 누른 뒤 네이티브 프롬프트를 허용하는 창(초)
_kSecUnlockStateStatus = 1
_keychain_facts = {"blob": None, "t": 0.0, "t_try": 0.0}
_keychain_prompt_until = [0.0]


def keychain_locked():
    """기본 키체인이 잠겨 있으면 True, 열려 있으면 False, 모르면 None.

    SecKeychainGetStatus 는 상태만 묻는다 — 비밀값을 읽지 않고, 어떤 창도 띄우지 않는다
    (실측: 4ms 이내, rc 0). 잠긴 키체인에 security 로 비밀값을 물으면 '키체인 암호' 창이
    뜨므로, 비밀값을 읽는 모든 자동 경로가 이걸 먼저 본다."""
    if sys.platform != "darwin":
        return None
    try:
        import ctypes
        Sec = ctypes.CDLL("/System/Library/Frameworks/Security.framework/Security")
        Sec.SecKeychainGetStatus.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        Sec.SecKeychainGetStatus.restype = ctypes.c_int32
        st = ctypes.c_uint32(0)
        if Sec.SecKeychainGetStatus(None, ctypes.byref(st)) != 0:
            return None
        return not (st.value & _kSecUnlockStateStatus)
    except Exception:
        return None


def allow_keychain_prompt():
    """사용자가 직접 무언가를 눌렀다 — 잠깐 동안만 네이티브 키체인 프롬프트를 허용한다.

    네이티브 읽기는 'ClaudePet 이 키체인에 접근하려 합니다' 창을 띄울 수 있는 유일한 경로다.
    자동 경로(30초 새로고침, 401 강제 재조회)는 절대 그 창을 띄우지 않는다. 창은 사용자가
    펫을 더블클릭해 새로 고치거나 필의 상태 문구를 눌렀을 때, 그 직후에만 뜰 수 있다.

    같은 누름이 Gemini(agy) 사용량도 바로 다시 받게 한다(_gemini_cache["click"]) — 키체인과는
    상관없다: Gemini 는 agy 에게 묻고, 앱은 agy 의 키체인 항목을 읽지 않는다."""
    _keychain_prompt_until[0] = time.time() + KEYCHAIN_PROMPT_WINDOW_SEC
    request_gemini_refresh()


def request_gemini_refresh():
    """사용자가 직접 눌렀다 — Gemini(agy) 사용량을 다음 새로고침에서 바로 다시 받게 한다.

    깃발만 올린다(_gemini_cache 의 click·click_check). 마지막 실행에서 GEMINI_CLICK_MIN_SEC(60초)이
    지나지 않았으면 그때까지 기다리고, 한 번의 누름은 한 번의 실행에만 쓰인다(fetch_gemini_usage).
    키체인과 무관하다 — Windows 포트는 allow_keychain_prompt 대신 이것을 부른다."""
    _gemini_cache["click"] = True
    _gemini_cache["click_check"] = True


def _keychain_prompt_allowed():
    return time.time() < _keychain_prompt_until[0]


def _reset_keychain_quiet_state():
    """기억한 키체인 값과 프롬프트 창을 비운다(시험과 재시작 경계용)."""
    _keychain_facts.update({"blob": None, "t": 0.0, "t_try": 0.0})
    _keychain_prompt_until[0] = 0.0


def _security_read_blob(timeout):
    """security CLI 로 claudeAiOauth 객체를 읽는다. 키체인이 잠겨 있으면 아예 묻지 않는다.

    성공하면 _keychain_facts 에 기억해 둔다 — 만료 확인(oauth_token_facts)이 30초마다
    비밀값을 다시 복호화하지 않고 이 값을 쓴다."""
    if keychain_locked() is True:
        _dbg("keychain: locked; security read skipped")
        return None
    _keychain_facts["t_try"] = time.time()
    try:
        r = subprocess.run(
            ["security", "find-generic-password",
             "-s", "Claude Code-credentials", "-w"],
            capture_output=True, **_tool_text(), timeout=timeout)
        if r.returncode == 0 and r.stdout.strip():
            obj = json.loads(r.stdout.strip()).get("claudeAiOauth")
            if isinstance(obj, dict):
                _keychain_facts["blob"] = obj
                _keychain_facts["t"] = time.time()
                return obj
    except Exception:
        pass
    return None
_oauth_cache = {"t": 0.0, "gauges": None, "ok_t": None}   # ok_t: 마지막 '성공' 응답 시각(급증 한도 학습 키, ok_id 는 그 조회 번호)
# 토큰은 성공 시 메모리에 캐시 — 재조회 시 macOS 허용 프롬프트가 반복되기 때문.
# 만료(401)로 실패할 때만 force=True로 다시 읽는다.
# 못 읽으면 "포기"하지 않고 next_retry 이후 다시 시도한다 → 새로 설치/업데이트해
# 아직 Claude Code 인증 전이거나 키체인 허용 전이어도, 나중에 인증/허용하면
# 재시작 없이 정확 모드로 자동 복구된다. declined=사용자가 명시적으로 거부.
#
# src: 토큰이 어디서 왔는지("file"|"cli"|"native"|None). 자동 재검증이 프롬프트 없는
#      경로만 타도록 고르는 근거다.
# file_sig: src=="file"일 때 credentials 파일의 (st_mtime_ns, st_size, st_ino).
#      다음 읽기에서 서명이 달라졌거나 파일이 사라졌으면 캐시를 버리고 새로 읽는다 —
#      Claude Code가 토큰을 갱신해도 재시작 없이 따라가는 신호다. Windows는 파일이
#      유일한 소스라 이것만이 회전 신호다.
# suspect: 인증 외 실패(5xx/429/네트워크/파싱) 뒤 True. 다음 읽기에서 프롬프트 없는
#      소스(파일, 그리고 cli에서 온 토큰이면 security CLI)로만 재검증하고 내린다.
#      네이티브 키체인은 자동 재검증에서 절대 타지 않는다(v0.16의 재프롬프트 회귀).
_oauth_token_cache = {"tok": None, "next_retry": 0.0, "declined": False,
                      "src": None, "file_sig": None, "suspect": False}
_oauth_token_lock = threading.Lock()

# 키체인 API 상태 코드 (Security.framework)
_SEC_ITEM_NOT_FOUND = -25300   # 항목 없음 (아직 Claude Code 로그인 전 등)
_SEC_AUTH_FAILED = -25293      # 사용자가 프롬프트에서 '거부' 클릭
_SEC_USER_CANCELED = -128      # 사용자가 프롬프트를 닫음(취소)
# 아래 둘은 "프롬프트를 띄우지 못하고 조용히 실패"하는 코드다. 사용자가 거부한 게
# 아니므로 반드시 CLI 폴백으로 구제해야 한다. 이걸 거부와 같이 취급해 폴백을
# 막아버린 게 "새 머신에서 권한 요청이 아예 안 뜨고 정확 모드가 안 되던" 원인.
_SEC_INTERACTION_NOT_ALLOWED = -25308
_SEC_INTERACTION_REQUIRED = -25315
# 사용자가 명시적으로 거부/취소한 경우에만 재프롬프트를 자제한다.
_SEC_DENIED = (_SEC_AUTH_FAILED, _SEC_USER_CANCELED)


def _tool_text():
    """자식 프로세스의 출력을 글자로 읽는 법 — subprocess.run 에 그대로 펼쳐 넣는다. text=True 를 쓰지 않는다.

    py2app 번들의 파이썬은 기본 인코딩이 US-ASCII 다(LANG 이 있어도). text=True 는 그 인코딩으로 엄격하게 읽어서,
    출력에 ASCII 밖의 글자가 하나만 있어도 UnicodeDecodeError 로 죽는다. v1.4.1 까지 macOS 의 CLI 설치가 전부 그렇게
    막혔다: codesign -dv 의 "Timestamp=… 7:27:45\u202fAM" (TOK-122). 소스로 돌리면 UTF-8 이라 보이지 않는다."""
    if sys.platform == "win32":
        return {"text": True, "errors": "replace"}      # Windows 의 도구는 그 기기의 코드 페이지로 쓴다
    return {"encoding": "utf-8", "errors": "replace"}


def _dbg(*a):
    """CLAUDE_PET_DEBUG=1 이면 ~/claudepet_debug.log 에 한 줄 기록.
    새 머신에서 정확 모드가 왜 실패하는지 추측 대신 데이터로 잡기 위한 계측."""
    if not os.environ.get("CLAUDE_PET_DEBUG"):
        return
    try:
        with open(os.path.expanduser("~/claudepet_debug.log"), "a", encoding="utf-8") as f:
            f.write("%.3f " % time.time() + " ".join(str(x) for x in a) + "\n")
    except Exception:
        pass


def _credentials_path():
    """~/.claude/.credentials.json — 일부 설치는 키체인 대신 여기에 토큰을 둔다."""
    return os.path.expanduser("~/.claude/.credentials.json")


def _stat_sig(st):
    return (st.st_mtime_ns, st.st_size, st.st_ino)


def _credentials_sig():
    """credentials 파일의 서명 (st_mtime_ns, st_size, st_ino). 파일이 없으면 None.

    세 필드가 모두 필요하다: 제자리 덮어쓰기는 mtime_ns만, 원자적 rename은 ino만
    바꾸고, 같은 길이의 토큰은 size를 바꾸지 않는다. 초 단위 mtime은 같은 초 안의
    갱신을 놓친다.
    """
    try:
        return _stat_sig(os.stat(_credentials_path()))
    except OSError:
        return None


def _read_credentials_file():
    """(token, sig) — 파일이 없거나 못 읽으면 (None, None). 무프롬프트.

    stat을 open보다 먼저 한다: 그 사이에 파일이 바뀌면 옛 서명 + 새 내용이 되고,
    다음 읽기에서 서명 불일치로 한 번 더 읽을 뿐이다. 반대 순서(읽고 나서 stat)는
    새 서명 + 옛 토큰이 되어 다음 갱신까지 옛 토큰을 계속 낸다.
    """
    path = _credentials_path()
    try:
        sig = _stat_sig(os.stat(path))
        with open(path, encoding="utf-8") as f:
            tok = (json.load(f).get("claudeAiOauth") or {}).get("accessToken")
    except Exception:
        return None, None
    return (tok or None), sig


def _token_from_file():
    """~/.claude/.credentials.json (일부 설치는 키체인 대신 파일에 저장) — 무프롬프트."""
    return _read_credentials_file()[0]


def _token_from_cli():
    """security CLI로 키체인 읽기 — 이미 허용된 머신이면 조용히 성공.
    네이티브가 프롬프트조차 못 띄우고 실패하는 환경의 안전망이다.
    앱이 멈추지 않도록 timeout을 둔다(프롬프트가 뜨면 CLI는 그대로 대기하므로).
    키체인이 잠겨 있으면 묻지 않는다(_security_read_blob)."""
    obj = _security_read_blob(60)
    tok = (obj or {}).get("accessToken")
    return tok if isinstance(tok, str) and tok else None


def _keychain_token_native():
    """네이티브 Security API로 'Claude Code-credentials' 키체인 항목을 읽는다.

    접근 주체가 앱(ClaudePet) 자신이라, 아직 허용 안 한 새 머신에서는
    "ClaudePet이 키체인에 접근하려 합니다" 프롬프트가 확실히 뜬다(사용자가
    "항상 허용"하면 다음부턴 자동). security CLI를 서브프로세스로 띄우는
    방식은 하드닝 런타임 하 새 머신에서 프롬프트가 안 뜨는 경우가 있어 이
    네이티브 경로를 우선한다. service만으로 매칭(account=NULL).
    반환 (status, token): 0=성공, -25300=항목없음, 그 외=거부/오류.
    """
    try:
        import ctypes
        Sec = ctypes.CDLL("/System/Library/Frameworks/Security.framework/Security")
        Sec.SecKeychainFindGenericPassword.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32, ctypes.c_char_p,
            ctypes.c_uint32, ctypes.c_char_p,
            ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_void_p]
        Sec.SecKeychainFindGenericPassword.restype = ctypes.c_int32
        Sec.SecKeychainItemFreeContent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        # 이 프로세스에서 키체인 UI를 띄우는 걸 명시적으로 허용한다. 기본값은 보통
        # 허용이지만, 꺼져 있으면 프롬프트 없이 -25308로 조용히 실패한다.
        try:
            Sec.SecKeychainSetUserInteractionAllowed.argtypes = [ctypes.c_bool]
            Sec.SecKeychainSetUserInteractionAllowed.restype = ctypes.c_int32
            Sec.SecKeychainSetUserInteractionAllowed(True)
        except Exception:
            pass
        svc = b"Claude Code-credentials"
        length = ctypes.c_uint32()
        data = ctypes.c_void_p()
        st = Sec.SecKeychainFindGenericPassword(
            None, len(svc), svc, 0, None,
            ctypes.byref(length), ctypes.byref(data), None)
        if st != 0:
            return st, None
        try:
            raw = ctypes.string_at(data.value, length.value)
        finally:
            Sec.SecKeychainItemFreeContent(None, data)
        obj = json.loads(raw.decode("utf-8", "ignore"))
        return 0, (obj.get("claudeAiOauth") or {}).get("accessToken")
    except Exception:
        return -1, None


NATIVE_WAIT_SEC = 25    # 프롬프트 응답을 이만큼만 기다린다(응답 자체엔 타임아웃 없음)
_native_state = {"thread": None, "result": None}


def _keychain_token_native_bounded(wait=None):
    """네이티브 키체인 읽기를 데몬 스레드에 맡기고 wait 초만 기다린다.

    왜 필요한가: 네이티브 호출은 프롬프트가 떠 있는 동안 무한 대기한다. 그런데
    이 앱은 accessory(메뉴바 없는 백그라운드) 앱이라 SecurityAgent 패널이 다른
    창 뒤에 가려 사용자가 못 볼 수 있다. 그러면 호출 스레드가 _oauth_token_lock을
    영원히 쥔 채 멈추고, 이후 모든 폴링이 non-blocking acquire 실패로 즉시
    빠져나가 next_retry조차 세우지 못한다 = 재시도 로직이 통째로 죽는다.

    그래서 기다리는 쪽에만 한도를 둔다. 사용자가 10분 뒤에 '허용'을 눌러도 그
    스레드는 살아서 결과를 _native_state에 남기고, 다음 폴링이 그걸 주워간다.
    반환 (status, token). status가 None이면 '아직 응답 대기 중'이라는 뜻이다.
    """
    # 기본인자로 박으면 정의 시점에 고정돼 조정이 불가능하다 — 여기서 읽는다.
    wait = NATIVE_WAIT_SEC if wait is None else wait
    ns = _native_state
    th = ns["thread"]
    if th is None or not th.is_alive():
        if ns["result"] is not None:        # 지난번 늦게 도착한 결과 수거
            r, ns["result"] = ns["result"], None
            return r
        def work():
            try:
                ns["result"] = _keychain_token_native()
            except Exception:
                ns["result"] = (-1, None)
        th = threading.Thread(target=work, daemon=True)
        ns["thread"] = th
        th.start()
    th.join(wait)
    if th.is_alive():
        return None, None                  # 프롬프트 응답 대기 중 — 이번엔 넘어간다
    r, ns["result"] = ns["result"], None
    return r if r else (-1, None)


def _read_oauth_token(force=False):
    """Claude Code OAuth 토큰: 파일 → security CLI → 네이티브 키체인 API 순.

    순서가 핵심이다. 무프롬프트로 성공하는 경로를 먼저 태우고, 프롬프트가
    필요한 경로를 최후로 미룬다:

      1. 파일 ~/.claude/.credentials.json — 있으면 키체인을 아예 안 건드린다.
      2. security CLI — 이 항목은 Claude Code가 `security` 로 만들기 때문에
         항목 ACL의 신뢰 앱에 /usr/bin/security 가 있고 파티션이 "apple-tool:"
         뿐이다. Apple 서명 툴이라 어느 머신에서든 무프롬프트로 통과한다.
      3. 네이티브 API — 여기서만 "ClaudePet이 키체인에 접근하려 합니다"
         프롬프트가 뜰 수 있다. Developer ID 서명인 이 앱은 파티션이 안 맞아
         키체인 암호를 요구받고, UI를 못 띄우면 -25308로 조용히 죽기 때문에
         1순위로 쓰면 안 된다(예전 버전이 이래서 정확 모드가 안 켜졌다).

    네이티브 호출 자체엔 timeout이 없어 사용자가 언제 누르든 받지만
    (_keychain_token_native_bounded 참고), '기다리는 쪽'은 NATIVE_WAIT_SEC
    초로 제한해 락이 영영 물리지 않게 한다.

    못 읽으면 '영구 포기'하지 않고 OAUTH_TOKEN_RETRY초 뒤 다시 시도한다 —
    아직 Claude Code 인증 전이거나 키체인 허용 전이어도 나중에 인증/허용하면
    재시작 없이 정확 모드로 자동 복구된다. 사용자가 명시적으로 '거부'하면
    (declined) 그 실행 동안 키체인은 다시 묻지 않는다.
    401 만료 시엔 force=True — 이땐 만료된 파일 토큰을 다시 집어 무한루프에
    빠지지 않도록 파일을 건너뛰고 키체인부터 읽는다.

    캐시된 토큰을 그냥 돌려주지 않는 경우가 둘 있다(둘 다 프롬프트 없는 경로만 탄다):
      - src=="file"인데 파일 서명이 바뀌었거나 파일이 사라졌다 → 캐시를 버리고
        새로 읽는다. Claude Code가 토큰을 갱신하면 재시작 없이 따라간다.
      - suspect(인증 외 조회 실패 뒤) → _revalidate_oauth_token()으로 파일과
        (cli 출처면) security CLI만 다시 묻는다. 네이티브 키체인은 타지 않는다.
    force(401)로 걸어서도 대체 토큰을 못 찾으면 거부된 토큰을 캐시에서 지운다 —
    쿨다운 동안 죽은 토큰을 계속 돌려주지 않기 위해서다.
    """
    c = _oauth_token_cache
    if not force and c["tok"] and c["src"] == "file":
        sig = _credentials_sig()
        if sig != c["file_sig"]:
            # 파일이 갱신됐거나(서명 변경) 사라졌다(None). 캐시를 버리고 새로 읽는다.
            _dbg("read_oauth: file sig changed; vanished?", sig is None)
            _forget_oauth_token(c)
    if c["tok"] and not force:
        if c["suspect"]:
            return _revalidate_oauth_token(c)
        return c["tok"]
    if not force and time.time() < c["next_retry"]:
        return None                        # 재시도 쿨다운 중
    # 1) 파일 — 무프롬프트. 락 '밖'에서 먼저 본다. 네이티브가 프롬프트 때문에
    #    락을 쥐고 있어도 이 경로는 막히지 않아야 하기 때문.
    #    단 force(=401 만료)면 건너뛴다. 만료된 파일 토큰을 계속 집어오면
    #    401 → force → 같은 파일 → 401 루프에 빠진다.
    if not force:
        tok, sig = _read_credentials_file()
        _dbg("read_oauth: file tok?", bool(tok))
        if tok:
            _remember_oauth_token(c, tok, "file", sig)
            return tok
    if not _oauth_token_lock.acquire(blocking=False):
        # 다른 스레드가 읽는 중(프롬프트 대기). force(=401)면 지금 캐시된 토큰은
        # 서버가 방금 거부한 그 토큰이므로 돌려주지 않는다.
        return None if force else c["tok"]
    try:
        if c["tok"] and not force:
            return c["tok"]
        tok, src, sig = None, None, None
        if sys.platform == "darwin":
            # 2) security CLI — 이게 1순위여야 한다. 이 키체인 항목은 Claude Code가
            #    `security` 로 만들기 때문에 항목 ACL의 신뢰 앱 목록에 /usr/bin/security
            #    가 들어 있고, 파티션도 "apple-tool:" 하나뿐이다. 즉 Apple 서명 툴인
            #    security 는 어느 머신에서든 프롬프트 없이 통과한다(실측 15ms, rc=0).
            #    반대로 Developer ID로 서명된 ClaudePet 은 파티션(teamid:...)이 안 맞아
            #    키체인 '암호' 프롬프트를 요구하고, UI를 못 띄우면 -25308로 조용히 죽는다.
            #    예전엔 네이티브를 앞에 뒀던 탓에, 프롬프트 없이 성공하던 유일한 경로를
            #    뒤로 밀어내고 프롬프트가 필요한 경로를 먼저 타고 있었다.
            tok, src = _token_from_cli(), "cli"
            _dbg("read_oauth: cli tok?", bool(tok))
            # 3) 네이티브 — 최후 수단. CLI가 막힌 환경에서, 그리고 사용자가 방금 직접
            #    누른 경우(allow_keychain_prompt)에만 쓴다. 여기서만 "ClaudePet이 키체인에
            #    접근하려 합니다" 프롬프트가 뜰 수 있다. 자동 경로 — 401 강제 재조회 포함 —
            #    는 이 창을 띄우지 않는다: 8시간마다 오는 만료 순간에 CLI 가 한 번 비기만
            #    해도 모든 맥에 창이 뜨던 경로다.
            if (not tok and not c["declined"] and _keychain_prompt_allowed()
                    and keychain_locked() is not True):   # 잠긴 키체인은 사용자가 눌러도 묻지 않는다
                _keychain_prompt_until[0] = 0.0   # 한 번 누름에 한 번만 — 창을 닫는다
                st, tok = _keychain_token_native_bounded()
                src = "native"
                _dbg("read_oauth: native st", st, "tok?", bool(tok))
                if st is None:
                    # 프롬프트가 떠 있고 아직 응답이 없다. 실패도 거부도 아니다.
                    c["next_retry"] = time.time() + OAUTH_TOKEN_RETRY
                    if force:
                        _forget_oauth_token(c)   # 거부된 토큰은 쿨다운 동안 내지 않는다
                    return None
                if not tok and st in _SEC_DENIED:
                    c["declined"] = True   # 명시적 거부/취소만 존중
        # 4) force 로 위가 다 실패했으면 마지막으로 파일이라도 본다.
        if not tok and force:
            tok, sig = _read_credentials_file()
            src = "file"
        if tok:
            _remember_oauth_token(c, tok, src, sig)
        else:
            c["next_retry"] = time.time() + OAUTH_TOKEN_RETRY   # 나중에 다시 시도
            if force:
                _forget_oauth_token(c)       # 거부된 토큰은 쿨다운 동안 내지 않는다
        _dbg("read_oauth: final tok?", bool(tok), "src", src if tok else None,
             "declined?", c["declined"])
        return tok
    finally:
        _oauth_token_lock.release()


def _forget_oauth_token(c):
    """캐시된 토큰을 잊는다(출처·서명·suspect 포함). declined와 next_retry는 그대로."""
    c["tok"] = None
    c["src"] = None
    c["file_sig"] = None
    c["suspect"] = False


def _remember_oauth_token(c, tok, src, sig=None):
    c["tok"] = tok
    c["src"] = src
    c["file_sig"] = sig if src == "file" else None
    c["suspect"] = False
    c["next_retry"] = 0.0


def _revalidate_oauth_token(c):
    """인증 외 조회 실패 뒤의 자동 재검증 — 프롬프트 없는 소스만.

    파일을 먼저 본다(키체인 설치에 파일이 새로 생겼을 수 있다). 토큰이 security
    CLI에서 왔으면 CLI도 다시 묻는다(Claude Code가 항목을 다시 썼을 수 있다).
    네이티브 키체인은 여기서 절대 타지 않는다 — 그 경로만 프롬프트를 띄울 수 있고,
    '한 번 허용'한 사용자를 네트워크 장애 때마다 다시 묻는 것이 v0.16의 회귀였다.
    바뀐 토큰이 있으면 교체하고, 없으면 캐시된 토큰을 그대로 쓴다. suspect는
    어느 쪽이든 내린다(같은 실패가 반복되면 다음 실패가 다시 올린다).
    """
    if not _oauth_token_lock.acquire(blocking=False):
        return c["tok"]                    # 다른 스레드가 읽는 중 — 있는 걸로 간다
    try:
        if not c["tok"] or not c["suspect"]:
            return c["tok"]
        old_src = c["src"]
        tok, sig = _read_credentials_file()
        src = "file"
        if not tok and old_src == "cli" and sys.platform == "darwin":
            tok, sig, src = _token_from_cli(), None, "cli"
        c["suspect"] = False
        if tok:
            _dbg("read_oauth: revalidate src", src, "changed?", tok != c["tok"])
            _remember_oauth_token(c, tok, src, sig)
        else:
            _dbg("read_oauth: revalidate found nothing; keep src", old_src)
        return c["tok"]
    finally:
        _oauth_token_lock.release()


def _oauth_label(key):
    k = key.lower()
    if "five_hour" in k or "session" in k:
        return (t("session"), 0)
    if "seven_day" in k or "weekly" in k:
        for fam in PREMIUM_FAMILIES + ["sonnet", "haiku"]:
            if fam in k:
                return (fam.capitalize(), 2)
        return (t("weekly"), 1)
    if "extra" in k or "credit" in k:
        return (t("credit"), 9)   # 추가 사용량(크레딧) — 주요 3개 있으면 잘림
    return (key, 5)


def _parse_reset_ts(raw):
    """resets_at(ISO8601 또는 epoch) → aware datetime. 실패 시 None."""
    if raw is None:
        return None
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        try:
            return datetime.fromtimestamp(float(raw), tz=timezone.utc)
        except (TypeError, ValueError):
            return None


def _rows_from_limits(data):
    """신규 limits 배열 → [(order, label, pct, reset_dt)].

    서버가 세션/주간/모델별 한도를 limits 배열(kind + percent + scope.model)로
    보낸다. 모델별 주간 한도(kind=weekly_scoped)는 여기에만 있고 레거시
    seven_day_opus 등은 null로 오므로, 이 배열을 정확 모드의 1순위로 읽는다.
    """
    limits = data.get("limits")
    if not isinstance(limits, list):
        return []
    out = []
    for lim in limits:
        if not isinstance(lim, dict):
            continue
        kind = str(lim.get("kind") or "").lower()
        try:
            pct = float(lim.get("percent") or 0)
        except (TypeError, ValueError):
            continue
        rdt = _parse_reset_ts(lim.get("resets_at"))
        if "session" in kind or "five_hour" in kind:
            label, order = t("session"), 0
        elif "extra" in kind or "credit" in kind:
            label, order = t("credit"), 9
        elif "scoped" in kind or "model" in kind:
            # 모델별 주간 한도(최상위 모델). 라벨은 서버가 준 값을 그대로 쓴다
            # (display_name 우선, 없으면 id). 서버 표기를 가공하지 않는다.
            scope_model = (lim.get("scope") or {}).get("model") or {}
            model = scope_model.get("display_name") or scope_model.get("id") or ""
            if not model:
                continue
            label, order = str(model), 2
        elif "weekly" in kind or "seven" in kind:
            label, order = t("weekly"), 1
        else:
            continue
        out.append((order, label, min(100.0, max(0.0, pct)), rdt))
    # 모델별 주간 한도(order 2)는 서버가 resets_at을 null로 주기도 한다.
    # 주간 사이클과 함께 리셋되므로 주간(order 1)의 리셋 시각을 물려준다.
    weekly_rdt = next((r[3] for r in out if r[0] == 1 and r[3]), None)
    if weekly_rdt is not None:
        out = [(o, l, p, (weekly_rdt if o == 2 and rd is None else rd))
               for (o, l, p, rd) in out]
    return out


def _rows_from_utilization(data):
    """레거시 폴백: utilization 필드를 관용적으로 훑는다 (구버전 응답용)."""
    found = []

    def walk(obj, hint):
        if isinstance(obj, list):
            for item in obj:
                walk(item, hint)
            return
        if not isinstance(obj, dict):
            return
        if "utilization" in obj:
            util = obj.get("utilization")
            # 크레딧/추가사용량이 비활성이면 utilization=null, is_enabled=false로 온다.
            # null(=미설정)과 0.0(=설정됐으나 0% 사용)은 다르다 — five_hour/seven_day는
            # 미사용 시 0.0으로 오므로 0% 행을 그대로 보여야 하지만, null은 행 자체를
            # 만들지 않는다. (안 그러면 크레딧 없는 사용자에게 "Credit 0%"가 뜸)
            if util is None or obj.get("is_enabled") is False:
                return
            try:
                pct = float(util)
            except (TypeError, ValueError):
                return
            # utilization은 이미 퍼센트(0~100) 단위. 스케일 변환하지 않는다.
            rdt = _parse_reset_ts(obj.get("resets_at") or obj.get("reset_at")
                                  or obj.get("resets"))
            model_hint = str(obj.get("model") or obj.get("name") or
                             obj.get("label") or "")
            label, order = _oauth_label(f"{hint}_{model_hint}".lower())
            found.append((order, label, min(100.0, max(0.0, pct)), rdt))
        else:
            for k, v in obj.items():
                walk(v, f"{hint}_{k}" if hint else k)

    walk(data, "")
    return found


def _parse_oauth_usage(data):
    """OAuth 응답 → [(label, pct, reset_dt, reset_text)] 최대 PILL_ROWS.

    1순위: 신규 limits 배열(세션/주간/모델별). + extra_usage(크레딧, 활성 시).
    limits가 없는 구버전 응답이면 레거시 utilization 필드로 폴백.
    """
    found = _rows_from_limits(data)
    # 레거시 폴백의 조건은 '**게이지**가 없다' 이지 'found 가 비었다' 가 아니다. 크레딧을
    # 먼저 넣고 나중에 `if not found` 로 물으면, 크레딧이 들어간 순간 폴백이 영영 안 돌아
    # 구버전 응답에서 게이지 3행이 통째로 사라진다. 그 판단을 크레딧을 넣기 **전에** 굳힌다.
    had_gauges = bool(found)

    # 크레딧 행을 만들지 말지의 게이트. 묻는 것은 둘이다: **사용자가 손으로 껐는가**,
    # 그리고 **보여 줄 숫자가 있는가**(켜져 있어도 수치가 null 이면 0% 를 지어내지 않는다).
    #
    # **`is_enabled` 를 게이트로 쓰면 안 된다.** 서버는 두 가지를 다른 필드로 말한다:
    #
    #     user_disabled : 사용자가 손으로 껐는가        ← 게이트는 이것
    #     is_enabled    : 지금 실제로 쓸 수 있는가      ← 한도를 다 쓰면 조직이 내린다
    #
    # 사용자가 2026-09-20 에 신고한 상태가 정확히 user_disabled=false + is_enabled=false
    # + spend_limit_reached=true 였다. 즉 is_enabled 로 막으면 **신고된 바로 그 상황이
    # 다시 안 보인다** — 한도를 다 썼다는 가장 알아야 할 사실이, 바로 그 사실 때문에
    # 화면에서 지워진다. 켜고 끄는 것은 사용자가 수동으로 하는 일이고, 조직이 한도로
    # 내린 것은 '끈 것'이 아니다.
    #
    # 이 게이트를 is_enabled 로 바꾸는 변경은 버그 수정이 아니라 사용자 결정을 뒤집는
    # 일이므로 사용자에게 다시 물어야 한다. (실제로 한 번 뒤집혔다가 되돌아왔다.)
    extra = data.get("extra_usage")
    OAUTH_EXTRA["credit"] = None
    if isinstance(extra, dict) and not extra.get("user_disabled"):
        try:
            cpct = float(extra["utilization"])
        except (TypeError, ValueError, KeyError):
            cpct = None
        if cpct is not None and math.isfinite(cpct):
            found.append((9, t("credit"), min(100.0, max(0.0, cpct)),
                          _parse_reset_ts(extra.get("resets_at"))))
            OAUTH_EXTRA["credit"] = extra

    if not had_gauges:                  # 구버전 응답 폴백 (크레딧은 그대로 둔다)
        found.extend(_rows_from_utilization(data))

    found.sort(key=lambda x: x[0])
    # 같은 라벨 중복 제거. (label, pct, reset_dt, reset_text)
    seen, rows = set(), []
    for _, label, pct, rdt in found:
        if label in seen:
            continue
        seen.add(label)
        rows.append((label, pct, rdt, None))
    return rows[:PILL_ROWS] or None


# 통화 기호. 없는 통화는 코드를 그대로 뒤에 붙인다 — 모르는 통화에 $ 를 붙이는 것보다
# "1500 XYZ" 가 낫다. 이 표는 표기 편의일 뿐이고 금액 계산에는 쓰이지 않는다.
CURRENCY_SIGNS = {"USD": "$", "EUR": "\u20ac", "GBP": "\u00a3", "JPY": "\u00a5", "KRW": "\u20a9"}


def credit_facts(extra):
    """extra_usage → {"used", "limit", "pct", "currency"}. 읽을 수 없는 값은 None.

    **금액은 마이너 단위로 온다.** 2026-09-20 실측으로 확정했다: 같은 응답에서
    spend.used.amount_minor 가 10066 이고 exponent 가 2 인데 extra_usage.used_credits
    도 10066.0 이다. 즉 같은 값을 같은 단위로 말하고 있고 decimal_places 가 그 지수다.
    그대로 달러로 읽으면 $100.66 이 $10,066 이 된다 — 100배다.

    **decimal_places 가 없으면 금액을 지어내지 않는다.** 지수를 모르는 채로 고르는
    기본값은 어떤 통화에서든 반드시 틀리고(JPY 는 0이다), 틀린 금액은 없는 금액보다
    나쁘다. 그때는 used/limit 이 None 이고 호출자는 %로 떨어진다.
    currency 도 서버 값을 그대로 쓴다 — $ 를 하드코딩하지 않는다.
    """
    blank = {"used": None, "limit": None, "pct": None, "currency": None}
    if not isinstance(extra, dict):
        return blank
    places = extra.get("decimal_places")
    scale = (10 ** places if isinstance(places, int) and not isinstance(places, bool)
             and 0 <= places <= 8 else None)

    def money(value):
        if scale is None or isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        v = float(value) / scale
        return v if math.isfinite(v) else None

    pct = extra.get("utilization")
    if isinstance(pct, bool) or not isinstance(pct, (int, float)) or not math.isfinite(float(pct)):
        pct = None
    return {"used": money(extra.get("used_credits")),
            "limit": money(extra.get("monthly_limit")),
            "pct": None if pct is None else float(pct),
            "currency": extra.get("currency")}


CREDIT_DISPLAY_MODES = ("money", "pct")
CREDIT_DISPLAY_DEFAULT = "money"


def credit_display_mode(mode):
    """저장된 표시 모드를 아는 값으로 정규화한다. 모르는 값이면 기본값.

    설정 파일은 사람이 손으로 고칠 수 있다. 모르는 값을 그대로 흘리면 필이 무엇을
    그릴지 아무도 모르는 상태가 되므로, 읽는 자리에서 한 번 막는다.
    """
    return mode if mode in CREDIT_DISPLAY_MODES else CREDIT_DISPLAY_DEFAULT


def credit_display_next(mode):
    """토글이 다음에 갈 값. **두 값 사이만** 오간다.

    세 번째 값이 들어가면 렌더러가 무엇을 그릴지 알 수 없다. 모르는 값에서 누르면
    기본값에서 누른 것처럼 움직인다 — 사용자가 한 번 눌러 정상 상태로 빠져나온다.
    """
    return "pct" if credit_display_mode(mode) == "money" else "money"


def credit_row_text(extra, mode="money"):
    """크레딧 행에 쓸 문자열. mode 는 RUNTIME["credit_display"] — "money"(기본) | "pct".

    **금액을 알 수 없으면 money 모드라도 %로 떨어진다.** 빈칸을 보여 주느니 아는 사실을
    보여 준다 — 이 저장소가 반복해서 지키는 원칙("모르는 것과 0은 다르다")의 다른 쪽
    얼굴이다. 둘 다 없으면 빈 문자열이고, 그때는 행 자체가 만들어지지 않는다.
    """
    facts = credit_facts(extra)
    if credit_display_mode(mode) == "money" and facts["used"] is not None:
        places = extra.get("decimal_places") if isinstance(extra, dict) else None
        digits = places if isinstance(places, int) and 0 <= places <= 8 else 2
        amount = "%.*f" % (digits, facts["used"])
        cur = facts["currency"] or ""
        sign = CURRENCY_SIGNS.get(cur)
        return "%s%s" % (sign, amount) if sign else ("%s %s" % (amount, cur)).strip()
    pct = facts["pct"]
    return "%.0f%%" % pct if pct is not None else ""


def _label_order(label):
    if label == t("session"):
        return 0
    if label == t("weekly"):
        return 1
    if label == t("credit"):
        return 9
    if label.lower() in PREMIUM_FAMILIES + ["sonnet", "haiku"]:
        return 2
    return 5


# 정확 모드 상태 — 토큰 만료(401 지속) 시 폴백 필에 안내를 띄우기 위함.
# last_error: 마지막 조회 실패의 종류("http:<code>"|"net"|"parse"), 성공하면 None.
#   필에는 그리지 않는다(roam_summary_text의 memo 키도 그대로). fetch_exact_usage가
#   실패 캐시 길이를 정할 때와 디버그 로그에만 쓴다.
OAUTH_STATUS = {"auth_error": False, "last_error": None}
# 이번 _fetch_oauth_usage 호출이 일시 실패(429·5xx·네트워크·파싱)로 끝났는가. last_error 는 토큰이
# 없어 요청을 보내지 않은 호출에서도 직전 값이 남아 있으므로, "이번 호출"의 판단은 여기서 한다.
_oauth_last_call = {"transient": False}


def drop_reset_rows(rows):
    """일시 실패로 유지하는 직전 행에서 리셋 시각이 이미 지난 레인을 뺀다. 남는 게 없으면 None.

    리셋이 지난 창의 옛 % (예: 95%)는 이제 틀린 값이다 — '리셋됨' 옆에 남겨 두지 않는다.
    리셋 시각이 없는 행은 판단할 근거가 없으니 그대로 둔다. 현재 시각은 모듈의 datetime.now 로 읽는다."""
    now = datetime.now(timezone.utc)
    kept = []
    for r in rows or ():
        reset = r[2] if len(r) > 2 else None
        if isinstance(reset, datetime):
            if reset.tzinfo is None:
                reset = reset.replace(tzinfo=timezone.utc)
            if reset <= now:
                continue
        kept.append(r)
    return kept or None


def is_transient_fetch_error(err):
    """조회 실패 종류가 일시적인가 — 429, 5xx, 네트워크(시간 초과 포함), 파싱. 401/403 은 아니다.

    일시 실패 뒤에는 직전에 성공한 서버 값을 그대로 보여 준다(fetch_exact_usage·fetch_codex_usage).
    토큰 거부는 값을 지워야 '토큰 만료' 상태가 보이므로 여기에 들지 않는다."""
    if err in ("net", "parse", "http:429"):
        return True
    if isinstance(err, str) and err.startswith("http:"):
        try:
            return 500 <= int(err[5:]) <= 599
        except ValueError:
            return False
    return False


def _fetch_oauth_usage():
    """OAuth 사용량을 한 번 조회한다. 실패하면 None.

    결과에 따른 토큰 캐시 처리:
      200      → suspect·auth_error·last_error 모두 내린다.
      401/403  → 키체인에서 1회 강제 재조회 후 재시도. 그래도 없거나 또 거부되면
                 auth_error. 재조회가 아무것도 못 찾았으면 죽은 토큰은 캐시에서 지운다
                 (_read_oauth_token(force=True)가 락 안에서 지우고, 락이 바빠 재조회를
                 못 한 경우는 여기서 같은 토큰일 때만 지운다).
      그 외     → 토큰은 그대로 두되 suspect를 올린다. 다음 읽기가 프롬프트 없는
                 소스로 재검증한다. last_error에 종류를 남긴다.
    _dbg 줄에는 상태 코드·클래스 이름·불리언만 쓴다. 토큰이나 응답 본문은 절대 안 쓴다.
    """
    _oauth_last_call["transient"] = False
    tok = _read_oauth_token()
    if not tok:
        return None
    c = _oauth_token_cache
    for attempt in (0, 1):
        req = urllib.request.Request(OAUTH_USAGE_URL, headers={
            "Authorization": f"Bearer {tok}",
            "User-Agent": "claude-code/2.1.0",   # 없으면 429 버킷에 걸림
            "anthropic-beta": "oauth-2025-04-20",
            "Accept": "application/json",
        })
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            code = e.code
            OAUTH_STATUS["last_error"] = "http:%s" % code
            _dbg("oauth fetch: http", code, "attempt", attempt)
            if code in (401, 403):
                # 토큰 만료 추정 → 키체인에서 1회 재조회 후 재시도 (그래도 실패면 포기)
                if attempt == 0:
                    fresh = _read_oauth_token(force=True)
                    if fresh:
                        tok = fresh
                        continue
                    # 대체 토큰이 없다 — 거부된 토큰을 계속 내지 않는다(락이 바빠
                    # 재조회를 못 했을 때만 여기 남는다; 걸었다면 이미 지워졌다).
                    if c["tok"] == tok:
                        _forget_oauth_token(c)
                # 재조회한 토큰도 거부 = 키체인 토큰 자체가 만료
                OAUTH_STATUS["auth_error"] = True
                return None
            c["suspect"] = True
            _oauth_last_call["transient"] = is_transient_fetch_error("http:%s" % code)
            return None
        except Exception as e:
            # URLError·socket.timeout·SSL·연결 끊김 등 전송 단계 실패 전부
            OAUTH_STATUS["last_error"] = "net"
            c["suspect"] = True
            _oauth_last_call["transient"] = True
            _dbg("oauth fetch: net", type(e).__name__, "attempt", attempt)
            return None
        try:
            rows = _parse_oauth_usage(json.loads(raw.decode()))
        except Exception as e:
            OAUTH_STATUS["last_error"] = "parse"
            c["suspect"] = True
            _oauth_last_call["transient"] = True
            _dbg("oauth fetch: parse", type(e).__name__)
            return None
        OAUTH_STATUS["auth_error"] = False
        OAUTH_STATUS["last_error"] = None
        c["suspect"] = False
        _dbg("oauth fetch: ok rows", len(rows) if rows else 0)
        return rows
    return None


def _find_claude_cli():
    # ~/.local/bin/claude 가 네이티브 설치 기본 위치다. Finder로 띄운 앱은 PATH가
    # 최소(/usr/bin:/bin 등)라 shutil.which 가 이걸 못 찾으므로 명시적으로 넣는다.
    # 앱 전용 bin 은 **마지막**이다 — 사용자가 깐 것이 먼저(계약 v7-I2). 그것도 실행해도 되는 파일일 때만.
    cands = [shutil.which("claude"),
             os.path.expanduser("~/.local/bin/claude"),
             os.path.expanduser("~/.claude/local/claude"),
             "/opt/homebrew/bin/claude", "/usr/local/bin/claude"]
    if sys.platform == "win32":
        cands = [shutil.which("claude"), shutil.which("claude.exe"),
                 os.path.join(_win_home(), ".local", "bin", "claude.exe")]
    for p in cands:
        if p and os.path.exists(p):
            return p
    return _app_cli("claude")


CLAUDE_INSTALL_URL = "https://claude.ai/install.sh"   # Anthropic 공식(홈 디렉터리 설치)


def compute_onboard_state(oauth, has_token):
    """구독 모드에서 온보딩이 필요한지 판정. 반환: None | 'install' | 'login'.

    - API 모드: Claude Code 불필요 → None.
    - 서버 행이 있거나 OAuth 토큰이 있으면 → None. 토큰은 있는데 행이 없으면 장애이지
      로그인 문제가 아니다 — 로그인하라고 말하면 거짓 안내가 된다.
    - 로그는 판단에 쓰지 않는다(2026-10-05 2차): 최근 로그가 있어도 토큰이 없으면 숫자를
      볼 길이 없으니 안내가 필요하다.
    - claude 실행 파일이 없으면 'install', 있으면(로그인만 필요) 'login'.
    has_token 은 프롬프트가 뜰 수 없는 확인에서 와야 한다(claude_token_present).
    """
    forced = os.environ.get("CLAUDE_PET_FORCE_ONBOARD")   # 시각 테스트용: install|login
    if forced in ("install", "login"):
        return forced
    if RUNTIME.get("mode") == "api":
        return None
    if oauth or has_token:
        return None
    return "login" if _find_claude_cli() else "install"


def claude_token_present():
    """Claude OAuth 토큰이 있는가 — **키체인 프롬프트가 뜰 수 없는** 확인만 한다.

    이미 읽어 둔 토큰(캐시, 출처 무관)이나 자격증명 파일. 30초마다 불리는 자리라 키체인 API 는
    타지 않는다(v0.16 재프롬프트 회귀). 새로고침은 fetch_exact_usage 를 먼저 부르므로 키체인
    사용자의 토큰은 그때 이미 캐시에 있다.
    """
    if _oauth_token_cache.get("tok") or _token_from_file():
        return True
    # 키체인이 잠겨 있으면 읽지 못했을 뿐 로그인이 없는 게 아니다 — '로그인 필요'로 오판하지 않는다.
    return keychain_locked() is True


# 자식 프로세스에 물려주면 안 되는 인증서 변수(TOK-61). py2app 으로 만든 앱은 자기 환경에
# SSL_CERT_FILE·SSL_CERT_DIR=<번들>/Contents/Resources/openssl.ca/no-such-file 을 넣는다. 앱이 띄운 agy 와
# 앱이 연 Terminal 이 그 값을 물려받으면, Go 로 만든 agy 가 없는 경로에서 루트 인증서를 찾다가
# "x509: certificate signed by unknown authority" 로 끝난다(대표님 Mac mini, 1.2.0 실측 — 앱 밖 터미널의
# agy 는 정상). 소스로 돌릴 때는 이 변수가 없어 개발·CI 에서는 보이지 않았다.
_SSL_ENV_KEYS = ("SSL_CERT_FILE", "SSL_CERT_DIR")


def _ssl_env_value_bad(value):
    """그 인증서 경로를 자식에게 넘기면 안 되는가 — 앱 번들 안을 가리키거나, 가리키는 것이 없다.
    사용자가 직접 정한 값(회사 CA 묶음처럼 실제로 있는 파일)은 그대로 둔다."""
    value = str(value or "")
    if not value:
        return True
    if ".app/Contents/" in value.replace("\\", "/"):
        return True
    try:
        return not os.path.exists(value)
    except (OSError, ValueError):
        return True


def child_env(base_env=None):
    """자식 프로세스에 넘길 환경 — base_env(없으면 os.environ)의 **사본**에서 못 쓸 SSL_CERT_FILE·
    SSL_CERT_DIR 을 뺀 것. 앱 자신의 환경(os.environ)과 앱 자신의 HTTPS 는 건드리지 않는다."""
    env = dict(os.environ if base_env is None else base_env)
    for key in [k for k in env if k.upper() in _SSL_ENV_KEYS]:
        if _ssl_env_value_bad(env[key]):
            env.pop(key, None)
    return env


# 로그인 창 스크립트의 맨 앞 줄 — Terminal 이 이미 그 값을 물려받은 채 떠 있을 수 있다. 같은 기준이다:
# 번들 안을 가리키거나 없는 경로일 때만 지운다.
_SSL_UNSET_SH = "".join(
    'case "${%s:-}" in "") ;; *.app/Contents/*) unset %s ;; *) [ -e "$%s" ] || unset %s ;; esac\n' % (k, k, k, k)
    for k in _SSL_ENV_KEYS)
_SSL_UNSET_PS = ("foreach ($n in 'SSL_CERT_FILE','SSL_CERT_DIR') { $v = [Environment]::GetEnvironmentVariable($n); "
                 "if ($v -and (($v -like '*.app/Contents/*') -or -not (Test-Path -LiteralPath $v))) "
                 "{ Remove-Item -ErrorAction SilentlyContinue ('Env:' + $n) } }")


def _run_in_terminal(cmd):
    """새 Terminal 창에서 cmd(bash)를 실행한다.

    .command 임시 파일을 열어 띄운다. osascript 로 Terminal 을 제어하는 방식은
    '터미널을 제어하려 합니다' 자동화 권한을 또 물어보므로, 그 프롬프트가 없는
    파일 열기 방식을 쓴다. Terminal 은 로그인 셸로 열려 ~/.local/bin 이 PATH에
    들어오므로 방금 설치한 claude 도 바로 잡힌다. 스크립트는 끝나면 자신을 지운다.
    """
    import tempfile
    fd, path = tempfile.mkstemp(suffix=".command", prefix="token-pet-")  # 창 제목이 된다(TOK-22)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("#!/bin/bash\n" + _SSL_UNSET_SH + cmd + '\nrm -f -- "$0"\n')
    os.chmod(path, 0o755)
    subprocess.Popen(["/usr/bin/open", "-a", "Terminal", path], env=child_env())


def start_claude_install():
    """Claude Code 설치 → 이어서 로그인까지 Terminal 에서 진행."""
    import shlex
    q = shlex.quote     # bash 가 글자 그대로 읽게 — 큰따옴표 인용(json.dumps)은 $( )·백틱·$VAR 를 실행·치환한다(TOK-86)
    cmd = (
        f"echo {q(t('term_installing'))}\n"
        f"curl -fsSL {CLAUDE_INSTALL_URL} | bash\n"
        "echo\n"
        f"echo {q(t('term_login'))}\n"
        '"$HOME/.local/bin/claude" auth login\n'
        "echo\n"
        f"echo {q(t('term_done'))}\n"
    )
    _run_in_terminal(cmd)


def start_claude_login():
    """설치돼 있으나 로그인만 필요한 경우."""
    binp = _find_claude_cli() or os.path.expanduser("~/.local/bin/claude")
    import shlex
    q = shlex.quote
    cmd = (
        f"echo {q(t('term_login'))}\n"
        f"{q(binp)} auth login\n"
        "echo\n"
        f"echo {q(t('term_done'))}\n"
    )
    _run_in_terminal(cmd)


# ─────────────── Codex 온보딩 (우클릭 메뉴) ───────────────
# Claude 쪽(compute_onboard_state / start_claude_*)과 대칭이다. **Codex 토큰을 우리가 갱신하지는
# 않는다** — Codex CLI 가 스스로 갱신하고, 우리가 auth.json 을 쓰면 사용자의 로그인을 망가뜨릴 수
# 있다(읽기 전용 원칙). 우리가 하는 일은 설치·로그인을 Terminal 에서 열어 주는 것까지다.
CODEX_NPM_PACKAGE = "@openai/codex"   # OpenAI 공식 npm 패키지


def _find_codex_cli():
    # Finder 로 띄운 앱은 PATH 가 최소라 shutil.which 가 npm 전역 설치를 못 찾을 수 있다.
    # 앱 전용 bin 은 마지막(계약 v7-I2).
    cands = [shutil.which("codex"), "/opt/homebrew/bin/codex", "/usr/local/bin/codex",
             os.path.expanduser("~/.npm-global/bin/codex"),
             os.path.expanduser("~/.local/bin/codex")]
    if sys.platform == "win32":
        # npm 전역 설치는 %APPDATA%\\npm 에 codex.cmd 를 둔다(확장자 없는 sh 스크립트는 실행할 수 없다).
        # 앱이 그 폴더가 PATH 에 들어가기 전에 시작됐을 수 있어 직접도 본다.
        cands = [shutil.which("codex.cmd"), shutil.which("codex.exe")]
        if os.environ.get("APPDATA"):
            cands.append(os.path.join(os.environ["APPDATA"], "npm", "codex.cmd"))
        cands.append(os.path.join(_win_home(), ".local", "bin", "codex.exe"))
    for p in cands:
        if p and os.path.exists(p):
            return p
    return _app_cli("codex")


def compute_codex_onboard_state(show_codex, codex_mode, has_token, cli_present,
                                codex_home_exists):
    """Codex 온보딩 → None | 'install' | 'login'.

    Codex 를 필에 안 보이거나, API 모드이거나(로그인 불필요), 이미 토큰이 있으면 None.
    **Codex 를 쓰는 사람에게만** 항목을 낸다(2026-10-05 2차): CLI 가 있으면 'login',
    CLI 는 없지만 Codex 홈(~/.codex 또는 $CODEX_HOME)이 있으면 'install', 둘 다 없으면 None —
    Codex 를 써 본 적 없는 사용자의 메뉴에는 아무것도 더하지 않는다.
    """
    if not show_codex or codex_mode == "api" or has_token:
        return None
    if cli_present:
        return "login"
    return "install" if codex_home_exists else None


def start_codex_install():
    """Codex 설치(npm) → 이어서 로그인까지 Terminal 에서 진행. start_claude_install 과 같은 방식."""
    import shlex
    q = shlex.quote
    cmd = (
        f"echo {q(t('term_installing_codex'))}\n"
        f"command -v npm >/dev/null 2>&1 || echo {q(t('term_need_npm'))}\n"
        f"npm install -g {CODEX_NPM_PACKAGE}\n"
        "echo\n"
        f"echo {q(t('term_login'))}\n"
        "codex login\n"
        "echo\n"
        f"echo {q(t('term_done'))}\n"
    )
    _run_in_terminal(cmd)


def start_codex_login():
    """설치돼 있으나 로그인만 필요한 경우. 찾은 CLI 의 폴더를 PATH 앞에 두고 `codex login`."""
    binp = _find_codex_cli()
    import shlex
    q = shlex.quote
    path_line = f'export PATH={q(os.path.dirname(binp))}:"$PATH"\n' if binp else ""
    cmd = (
        f"echo {q(t('term_login'))}\n"
        f"{path_line}"
        "codex login\n"
        "echo\n"
        f"echo {q(t('term_done'))}\n"
    )
    _run_in_terminal(cmd)


_CLI_LINE = re.compile(
    r"Current (session|week \(([^)]*)\)):\s*(\d+(?:\.\d+)?)% used"
    r"(?:\s*·\s*resets (.*))?")

_MONTHS = {m: i + 1 for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
     "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}


def _parse_cli_reset(txt):
    """'Jul 18 at 8pm' / 'Jul 13 at 2:10pm' → 로컬 타임존 datetime."""
    m = re.match(r"([A-Z][a-z]{2})\.?\s+(\d{1,2})\s+at\s+"
                 r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", txt.strip(), re.I)
    if not m:
        return None
    mon = _MONTHS.get(m.group(1).capitalize())
    if not mon:
        return None
    day = int(m.group(2))
    hour = int(m.group(3)) % 12
    if m.group(5).lower() == "pm":
        hour += 12
    minute = int(m.group(4) or 0)
    now_local = datetime.now().astimezone()
    try:
        dt = now_local.replace(month=mon, day=day, hour=hour,
                               minute=minute, second=0, microsecond=0)
    except ValueError:
        return None
    if dt < now_local - timedelta(days=1):   # 연말 넘어가는 경우
        dt = dt.replace(year=dt.year + 1)
    return dt


def _fetch_cli_usage():
    """`claude -p /usage` 출력 파싱 — OAuth 실패 시 폴백.

    주의: claude CLI는 Claude Code 전체(Node 앱)를 자식으로 띄워 홈/프로젝트/
    여러 폴더를 스캔한다. 그 접근이 부모(ClaudePet)에 귀속돼 macOS가 다운로드/
    사진/네트워크볼륨 등 보호폴더 접근 프롬프트를 띄운다. OAuth 정확 모드가
    이미 세션/주간/모델/크레딧을 주므로 기본은 OFF. 켜려면 CLAUDE_PET_USE_CLI=1.
    """
    if os.environ.get("CLAUDE_PET_USE_CLI", "0") != "1":
        return None
    cli = _find_claude_cli()
    if not cli:
        return None
    try:
        r = subprocess.run([cli, "-p", "/usage"], capture_output=True,
                           **_tool_text(), timeout=90, env=child_env())
    except Exception:
        return None
    rows = []
    for line in (r.stdout or "").splitlines():
        m = _CLI_LINE.search(line)
        if not m:
            continue
        if m.group(1) == "session":
            label = t("session")
        else:
            scope = (m.group(2) or "").strip().lower()
            label = t("weekly") if scope.startswith("all") else (m.group(2) or t("model")).strip()
        txt = (m.group(4) or "").strip() or None
        rdt = None
        if txt:
            txt = re.sub(r"\s*\([^)]*\)\s*$", "", txt)  # (Asia/Seoul) 제거
            rdt = _parse_cli_reset(txt)   # 카운트다운 표시용
        rows.append((label, float(m.group(3)), rdt, txt))
    return rows[:PILL_ROWS] or None


# ─────────────────── 토큰 자동 갱신·복구 ───────────────────
#
# 문제: 액세스 토큰 수명은 8시간이고, 갱신하는 주체는 Claude Code 다. **돌고 있는**
# Claude Code 세션은 만료가 가까워지면 스스로 갱신한다 — 쓰지 않고 있어도 그렇다
# (관측: 2026-09-20, 윈도우, n=1. 외부 워처가 528 샘플·8시간 45분·샘플링 공백 0건으로
# 지켜본 결과, 8시간 동안 입력도 API 호출도 없던 세션이 만료 262초 전에 갱신했고 새
# expiresAt 은 파일을 쓴 시각 + 정확히 8시간이었다). 그러니 이 기능이 실제로 푸는 문제는
# "게으른 갱신"이 아니라 그 앞 조건이다 — **Claude Code 를 아예 띄우지 않은 사용자에겐
# 갱신할 주체가 없다.** 며칠 안 쓰면 죽은 토큰만 남고 정확 모드가 꺼진다. PR #9 가 그
# 상태를 정직하게(token_expired) 말하게 했고, 여기는 그다음 — 애초에 죽지 않게 하고,
# 죽으면 되살린다. REFRESH_MARGIN_SEC 가 이 범위를 지키는 장치다: CLI 가 있는 환경에서는
# 우리 차례가 오기 전에 CLI 가 먼저 끝내므로 아무 일도 일어나지 않는다.
#
# 이 모듈이 절대 하지 않는 세 가지, 셋 다 실제로 데인 적이 있어서다:
#
# 1. **우리가 직접 갱신하지 않는다.** refresh 토큰은 쓸 때마다 회전하고, 회전된 것을
#    같은 저장소에 되써 넣어야 한다. 이 맥에서 저장소는 파일이 아니라 키체인이고,
#    Claude Code 가 소유한 항목을 우리가 안전하게 덮어쓸 수 없다. 못 쓰는 쪽이 갱신을
#    시도하면 회전분이 유실돼 사용자가 재로그인해야 한다(2026-07 실제 발생). 위 관측이
#    그 회전을 직접 보여 줬다 — 그 한 번의 갱신에서 refresh 토큰 지문이 바뀌었고,
#    자격증명 파일은 원자적 rename 으로 교체됐다(ino 변경, size 동일). 원칙은 CodexBar 가
#    문서에 못박은 것과 같다: read-only tokens, CLI-owned refresh. 그래서 우리는 CLI 를
#    한 번 돌릴 뿐이고, 쓰는 것은 전부 CLI 가 한다.
#
# 2. **macOS 에서는 claude 를 직계 자식으로 띄우지 않는다.** 2026-07-13, `_fetch_cli_usage()`
#    가 그렇게 했고 Claude Code(Node 앱)의 홈/프로젝트 스캔이 부모인 ClaudePet 에 귀속돼
#    macOS 가 보호폴더 프롬프트를 쏟아냈다. 이 맥의 TCC DB 에 com.yeongyu.claudepet
#    거부 8건(2026-07-13 22:08~23:08 KST)이 그대로 남아 있고, 같은 날 커밋 67849e4 가
#    CLI 경로를 옵트인으로 내렸다. 그래서 여기서는 launchctl 로 launchd 에 일을 맡긴다.
#
#    두 경로를 같은 서명 번들 안에서 나란히 돌려 확인했다(2026-09-19, 이 레포에서 빌드한
#    Developer ID 번들을 launchd 가 띄운 상태에서 `ls ~/Downloads` 를 두 방식으로):
#      직계 자식        → 20초 제한까지 매달렸다가 TimeoutExpired. 즉 접근이 ClaudePet 에
#                        귀속됐고, 메뉴바도 Dock 도 없는 이 앱은 그 판정 UI 를 띄울 수 없다.
#      launchctl 경유   → ppid=1(launchd), 곧바로 "Operation not permitted".
#    두 번째가 우리가 원하는 성질이다 — 우리 자손이 아니니 귀속 사슬에 ClaudePet 이 들어갈
#    자리가 없고, 대신 스폰된 쪽이 자기 자격으로 판정받는다. **그 성질은 거기까지다.**
#    귀속을 끊는다고 프롬프트가 사라지지는 않는다 — 판정이 CLI 이름으로 옮겨 갈 뿐이고,
#    그 실험의 대상은 `ls` 였지 claude 가 아니었다. v0.26 은 둘을 같은 것으로 읽고 나갔고,
#    CLI 가 자기 이름으로 프롬프트를 띄웠다(3 참조). 윈도우에는 TCC 가 없어 이 간접화가
#    필요 없고(직계 자식으로 권한 프롬프트 0/11), 거기서 막아야 하는 것은 콘솔 **창**이다 —
#    _spawn_no_window_flags() 참조.
#
# 3. **CLI 를 `/` 에서 띄우지 않고, 한 번의 시도를 여러 번의 실행으로 불리지 않는다.**
#    v0.26 이 둘 다 했다. 2026-09-30 사용자가 Apple Music·네트워크 등의 권한 요청이 다시
#    뜬다고 보고했고, 원인이 이 둘이었다.
#
#    **문서 사실** (launchctl(1)): `submit` 에는 작업 디렉터리를 정하는 인자가 없고, 문서는
#    그 job 을 "실패하면(in the event of failure) 계속 살려 둔다"고 적는다.
#
#    **관측된 것** (2026-09-30, 이 맥, CLI 2.1.284 한 버전). v0.26 의 복구 job 이 띄운 CLI 는
#    `/` 에서 돌았다 — Claude Code 가 `/` 의 세션을 적는 `~/.claude/projects/-/` 에 복구
#    실행분 세션 37개(09-19~09-30)가 있다.
#    05:28~06:52 tccd 로그의 AUTHREQ_PROMPTING 14건이 전부 그 job 이 띄운 PID 7개에서
#    나왔고, 책임 프로세스는 모두 CLI 자신(버전별 경로)이었다. 서비스는 Apple Music·네트워크
#    볼륨(마운트된 것은 없었다)·다운로드·문서·데스크탑·다른 앱의 데이터. 같은 CLI 를 launchd
#    로 띄워 작업 디렉터리만 바꾼 대조 실행에서, 빈 전용 디렉터리는 TCC 요청 0건(exit 0,
#    5초)이었고 `/` 는 — 보호 위치를 샌드박스로 먼저 막아 프롬프트가 뜰 수 없게 한 채 —
#    5초 안에 ~/Music·~/Pictures·/Volumes·/home·~/Documents 아래를 읽으려 했다. 그 실행은
#    토큰을 갱신하지 않았으니, `/` 하나로 충분했다는 뜻이다. 고친 뒤의 경로(아래 plist
#    job)로 같은 CLI 를 한 번 돌렸을 때도 spawn 1회, exit 0(4.5초), 재실행 없음, TCC 요청
#    0건이었다.
#    **관측되지 않은 것**: 전용 디렉터리에서 실제 갱신까지 일어나는 실행(강제할 방법이
#    없다), 그리고 다른 CLI 버전.
#
#    **그래서 코드는** CLI 를 recovery_cli_cwd() 에서 띄운다. 관측에서 끌어낸 불변식이
#    아니라 알려진 촉발 조건을 없애는 조치다 — 미래의 CLI 가 작업 디렉터리와 상관없이 보호
#    위치를 읽기 시작하면 다시 뜬다. 그리고 사용자가 답해서 끝낼 수 있는 프롬프트도 아니었다:
#    TCC 는 이 CLI 를 버전별 경로로 기억했다 — 이 맥 TCC DB 에 네 버전(2.1.271·2.1.278·
#    2.1.283·2.1.284)이 네 개의 따로 된 행으로 있고, 넷 다 따로 물었다. 한 버전에 준 답이 다음
#    버전으로 이어지지 않았다는 뜻이다. 촉발하지 않는 것만이 답이다.
#
#    되살리기는 문서보다 넓었다(관측, 같은 날): 06:15:29 에 시작한 시도의 launchd 로그에 CLI
#    spawn 이 세 번 찍혔다 — 앞의 둘은 48초씩 돌고 exit(0) 으로 끝나자마자 다시 떴고("because
#    inefficient"), 세 번째는 120초 제한에서 job 을 내리자 SIGKILL 로 끝났다. /usr/bin/true 를
#    submit 한 프로브도 exit 0 인데 24초 사이에 세 번 돌았다. 로그인 job 이었다면 끝난 로그인이
#    다시 떠 브라우저를 또 열었을 것이다(추론 — 관측되지 않았다). 그래서 KeepAlive 를 끈 일회성
#    job 을 plist 로 bootstrap 하고(_run_refresh_job), 시도 도중에 앱이 꺼져 남았을 v0.26 의
#    job 은 시작할 때 내린다(clear_stale_launchd_jobs).
#
# 시점은 주기가 아니라 만료 기준이다. expiresAt 은 프롬프트 없이 읽히고 수명이 8시간이라
# 만료 임박에 한 번이면 하루 세 번이 상한이고, 실제로는 CLI 를 쓰는 사용자에게 0 에
# 가깝다(마진이 그렇게 잡혀 있다). 30초 틱마다 Node 앱을 띄우는 것과는 다른 세계다.
#
# **우리 스폰이 갱신을 일으킨다 — 측정됐다. 다만 전 구간이 아니다.** 한때 여기 "아직
# 관측되지 않았다"고 적혀 있던 전제이고, 이제 절반은 사실로 확인됐다. 두 쪽을 붙여 읽되
# 섞지는 말 것:
#
#   **관측된 것** (2026-09-20, 윈도우). 외부 워처 — Claude Code 밖에서, WMI 로 띄워
#   세션 트리 밖에 둔 pythonw — 가 무인으로 헤드리스 `claude -p /usage` 를 한 번 띄웠고
#   (exit 0, 1.84초), **스폰 +0.78초에 자격증명 파일이 다시 쓰였다**: accessToken 과
#   refreshToken 지문이 둘 다 바뀌고 만료가 −0.173h → +7.975h 로 옮겨 갔다(재시도 0회).
#   귀속도 깨끗하다 — 스폰 직전 샘플과 이후 2초 간격 45개 샘플(88.3초) 전부
#   `claude_pids: []` 라, 그 구간에 갱신을 대신 해 줬을 다른 claude.exe 가 없었다.
#   같은 시각 생긴 트랜스크립트 크기(4519 B)도 알려진 `claude -p` 프로브 크기(4494 B)와
#   거의 같아 교차 확인된다.
#
#   **관측되지 않은 것.** 그 실험의 발화 조건은 `expiresAt + 10분` 이었다. 즉 검증된
#   명제는 "**이미 만료된** 토큰에 대해 우리 스폰이 0.8초 안에 갱신을 유발한다" 이고,
#   **이 기능이 실제로 발화하는 지점인 만료 120초 *전*은 직접 검증되지 않았다.** 그 사전
#   구간도 될 것이라고 볼 근거는 있다 — CLI 자신의 갱신 마진이 262초로 측정됐으니
#   T−120초에 띄운 CLI 는 시작하자마자 자기 마진 안이라고 판단할 것이다. 하지만 그것은
#   **추론이지 측정이 아니다.** 사전 구간이 다르게 행동하는 것으로 드러나면 선제 경로는
#   값을 잃지만, 반응 경로(만료 후)는 위에서 그대로 측정된 그 경로이고 가드도 그대로다.

# 만료 이 시간 전부터 선제 갱신을 건다. **CLI 보다 늦게 도착하도록** 고른 값이다.
#
# 2026-09-20, 윈도우, n=2. **상주하는 Claude Code 세션은 만료 4분 안팎에 스스로 갱신한다:**
#   · 외부 워처가 528 샘플·8시간 45분·공백 0건으로 지켜본 세션 — 8시간 동안 입력도 API
#     호출도 없이 완전히 idle 이었는데 **만료 262초(4.37분) 전**에 갱신했다.
#   · 같은 날 05:42:37 의 두 번째 사례 — 원래 만료 3.7~4.7분 전이고, 그 시점 센서스에
#     상주 claude.exe 가 있었다.
# CLI 의 마진이 정확히 얼마인지는 이 두 표본으로 알 수 없다(단정하지 말 것). 아는 것은
# "만료 4분 안팎 지점에는 이미 갱신했다" 뿐이고, 그것으로 충분하다.
#
# 300 은 두 사례 어느 쪽보다도 이르다(첫 사례보다 38초, 두 번째의 이른 끝보다도 앞선다).
# 그 값으로는 Claude Code 를 쓰는 사용자마다 CLI 가 어차피 할 갱신을 우리가 매번 가로채
# Node 앱을 한 번 더 띄우게 된다(윈도우에선 한 번에 프로세스 트리 최대 7개). 그래서 120
# 으로 내린다 — 두 사례 중 **가장 이른** 지점(3.7분 ≈ 222초)에서도 100초 넘게 뒤라,
# 관측이 1분 남짓 틀렸더라도 경쟁이 되살아나지 않는다.
#
# 아래쪽 한계도 있다: 새로고침 워커가 REFRESH_SEC(30초)마다 도는 자리라, 120 이면 만료
# 전에 네 번의 기회가 남는다. 한 번쯤 놓쳐도(스레드가 바쁘거나 기계가 잤거나) 괜찮고,
# 3.6~4.2초짜리 스폰에는 남는 시간이다. 더 줄이면 기회가 두 번 이하로 떨어진다.
#
# 이 값이 하는 일은 결국 이 기능의 범위를 좁히는 것이다: CLI 가 있는 환경에서는 우리
# 차례가 올 때 토큰이 이미 신선해 아무 일도 일어나지 않고, 8시간 넘게 Claude Code 를
# 한 번도 띄우지 않은 사용자 — 애초에 이 기능이 있는 이유 — 에게만 우리가 뜬다.
#
# ("살아 있는 claude 프로세스가 있으면 스폰하지 않는다"는 가드는 검토 후 기각됐다.
#  멈춘 CLI 가 복구를 영원히 막는 실패 모드를 만들고 플랫폼마다 프로세스 열거가 필요한데,
#  마진 하나로 같은 결과를 얻는다.)
REFRESH_MARGIN_SEC = 120
RECOVERY_TIMEOUT_SEC = 120        # 한 번의 시도를 기다려 주는 상한(실측 3.6~4.2초)
LOGIN_TIMEOUT_SEC = 300           # 로그인 한 번의 상한(실측 21초 — 브라우저에서 꾸물대는 몫, 2단계 인증 포함)
RECOVERY_DELAYS_SEC = (0, 300, 900)   # 거부당한 뒤 재시도 시각 — 첫 거부 기준. 총 3회
RECOVERY_COOLDOWN_SEC = 900       # 선제 갱신의 최소 간격(참고: CodexBar 백그라운드 15분)

RECOVERY_JOB_LABEL = "me.yeongyu.claudepet.token-refresh"
LOGIN_JOB_LABEL = "me.yeongyu.claudepet.login"
RECOVERY_CACHE_DIR = "~/Library/Caches/me.yeongyu.claudepet"
LAUNCHCTL = "/bin/launchctl"
# WMI 에 넘길 명령줄을 환경변수로 건넨다. PowerShell 인용 규칙을 통과시키지 않는 것이
# 요점이다 — 경로에 공백·작은따옴표가 있어도 문자열이 그대로 도착한다. 작업 디렉터리도
# 같은 규칙으로 건넨다.
WIN_SPAWN_ENV = "CLAUDEPET_SPAWN_CMDLINE"
WIN_SPAWN_CWD_ENV = "CLAUDEPET_SPAWN_CWD"


def _windows_system32(name):
    """%SystemRoot%\\System32\\<name> — PATH 를 믿지 않는다(윈도우 포트의 규칙과 같다)."""
    root = os.environ.get("SystemRoot") or "C:\\Windows"
    return "\\".join([root, "System32", name])


def _windows_cmd_exe():
    """cmd.exe 의 절대경로. %ComSpec% 가 표준이고, 없으면 System32 에서 찾는다."""
    return os.environ.get("ComSpec") or _windows_system32("cmd.exe")


def _windows_powershell_exe():
    return "\\".join([_windows_system32("WindowsPowerShell"), "v1.0", "powershell.exe"])


def _recovery_cache_dir():
    """스폰 출력이 떨어질 디렉터리. macOS 는 UPDATE_LOCK_DIR 과 같은 자리,
    윈도우는 포트의 cache_dir 과 같은 %LOCALAPPDATA%\\me.yeongyu.claudepet 이다."""
    if sys.platform == "win32":
        base = (os.environ.get("LOCALAPPDATA")
                or os.path.join(os.path.expanduser("~"), "AppData", "Local"))
        return os.path.join(base, "me.yeongyu.claudepet")
    return os.path.expanduser(RECOVERY_CACHE_DIR)


def _recovery_io_paths(stem):
    """스폰이 쓸 (stdout, stderr) **절대경로**. 상대경로는 안 된다 — CLI 가 도는 작업
    디렉터리(recovery_cli_cwd)는 이 디렉터리가 아니고, 거기에 우리 파일을 두지 않는다."""
    d = _recovery_cache_dir()
    return os.path.join(d, stem + ".out"), os.path.join(d, stem + ".err")


def recovery_cli_cwd():
    """CLI 가 뜰 작업 디렉터리 — 우리 캐시 아래 전용 디렉터리의 **절대경로**.

    만들지는 않는다(순수 함수다). 만드는 것은 _run_refresh_job 의 몫이다. `/` 에서 뜬 CLI
    가 보호 위치를 읽은 것이 2026-09-30 의 권한 프롬프트였다(모듈 주석 3). 캐시 디렉터리
    자체가 아닌 것은 거기에 .out/.err/.plist 가 떨어지기 때문이다 — CLI 가 도는 자리에
    우리 파일을 두지 않는다. 윈도우에서도 같은 자리를 쓴다: WMI 가 만든 프로세스는 따로
    정하지 않으면 WmiPrvSE 의 작업 디렉터리를 물려받고, 그 자리는 우리 것이 아니다.
    2026-09-30 윈도우 11 한 대에서 잰 값은 system32 도 아닌 프린터 드라이버 폴더
    (System32\\DriverStore\\FileRepository\\ntprint.inf_amd64_…\\Amd64)였고, Claude Code 가
    그 폴더 이름으로 적은 세션 파일이 2026-09-23 부터 27개 쌓여 있었다(파일마다 출처를
    가리지는 않았다). 고친 뒤 같은 기계의 스폰 6회는 전부 이 디렉터리 이름으로 세션을 적었다.
    """
    return os.path.join(_recovery_cache_dir(), "cli")


def new_recovery_state():
    """복구 사이클의 초기 상태.

    attempts/gave_up 은 계약이고 나머지는 일정 계산용이다. 재시작하면 이 상태가
    새로 만들어지므로, 포기한 사용자도 앱을 다시 켜면 한 번 더 시도한다.
    """
    return {"attempts": 0, "gave_up": False, "first_at": None,
            "last_spawn": None, "token_sig": None, "login_expired": False}


def cli_says_login_expired(text):
    """CLI 출력이 '다시 로그인해야 한다'고 말하는가.

    부분일치는 안 된다 — "Run /login to switch accounts." 같은 안내 줄에 걸리면
    멀쩡한 토큰을 두고 사이클을 끊어 버린다. 만료를 **단언하는** 문구만 본다.
    """
    return bool(_CLI_EXPIRED_RE.search(text or ""))


_CLI_EXPIRED_RE = re.compile(
    r"(?:\b(?:login|session|credentials?|token)\s+(?:has\s+)?expired\b"
    r"|\binvalid\s+api\s+key\b)", re.I)


def recovery_note_output(rec, text):
    """스폰한 CLI 가 뭐라고 했는지 기록한다 → 새 상태.

    로그인 자체가 만료됐다면 남은 시도는 전부 헛일이다(갱신할 근거가 없다). 그 자리에서
    사이클을 닫는다. 출력의 나머지는 보지 않고 어디에도 남기지 않는다.
    """
    r = dict(rec)
    if cli_says_login_expired(text):
        r["login_expired"] = True
        r["gave_up"] = True
    return r


def recovery_tick(rec, now, *, auth_error, token_sig, cli_present, enabled,
                  creds_have_oauth, expires_at):
    """지금 무엇을 해야 하는가 → (새 상태, None | "spawn" | "giveup" | "onboard_install").

    순수 함수다. 판단만 하고 아무것도 띄우지 않는다 — 띄우는 것은 호출자 몫이고, 그래야
    이 규칙 전체가 창 없이 시험된다.

    인자
      auth_error        서버가 토큰을 거부했다(OAUTH_STATUS["auth_error"]).
      token_sig         지금 쥐고 있는 토큰의 지문. 달라졌다 = 갱신이 실제로 일어났다.
      cli_present       claude 실행 파일이 있는가.
      enabled           RUNTIME["auto_recover"].
      creds_have_oauth  저장소에 claudeAiOauth 객체가 있는가.
      expires_at        토큰 만료 시각(tz-aware) 또는 None(모름).

    두 경로가 있고 서로 독립이다:

    * **선제** — 만료까지 REFRESH_MARGIN_SEC 미만이면 한 번 띄운다. 만료가 가깝다는
      이유만으로 매 틱 띄우면 안 되므로 RECOVERY_COOLDOWN_SEC 를 둔다. expires_at 이
      None 이면 **만료로 치지 않는다** — 못 읽었다는 것과 죽었다는 것은 다른 사실이고,
      섞으면 기동할 때마다 Node 앱을 띄우게 된다.
    * **반응** — 그래도 거부당했으면 첫 거부 기준 RECOVERY_DELAYS_SEC 에 맞춰 3회.
      다 쓰면 포기하고, 같은 토큰으로는 다시 띄우지 않는다.

    사이클을 푸는 길은 셋이다: 성공(auth_error 가 내려감), 토큰 교체(token_sig 변경),
    재시작(new_recovery_state).

    막는 길도 셋이고 전부 fail-closed다: 설정이 꺼져 있음, claudeAiOauth 부재
    (갱신할 대상이 없을 뿐 아니라, 그 상태에서 CLI 를 백그라운드로 돌리면 브라우저가
    떠 버린다 — CodexBar PR #1848), 그리고 claude 미설치(이건 설치 안내로 돌린다).
    """
    r = dict(rec)
    if r.get("token_sig") != token_sig:
        # 토큰이 바뀌었다 = 누군가 갱신에 성공했다. 사이클을 처음부터 연다.
        r.update(attempts=0, gave_up=False, first_at=None, last_spawn=None,
                 login_expired=False, token_sig=token_sig)
    if not auth_error:
        # 서버가 받아 주는 토큰이다. 반응 경로의 카운터를 푼다(선제 쿨다운은 남긴다).
        r.update(attempts=0, gave_up=False, first_at=None, login_expired=False)
    if not enabled or r["gave_up"] or not creds_have_oauth:
        return r, None

    if auth_error:
        if r["attempts"] >= len(RECOVERY_DELAYS_SEC):
            r["gave_up"] = True
            return r, "giveup"
        first_at = r["first_at"] or now
        if (now - first_at).total_seconds() < RECOVERY_DELAYS_SEC[r["attempts"]]:
            return r, None
        if not cli_present:
            return r, "onboard_install"
        r["first_at"] = first_at
        r["attempts"] += 1
        r["last_spawn"] = now
        return r, "spawn"

    if expires_at is None:
        return r, None
    if (expires_at - now).total_seconds() > REFRESH_MARGIN_SEC:
        return r, None
    last = r.get("last_spawn")
    if last is not None and (now - last).total_seconds() < RECOVERY_COOLDOWN_SEC:
        return r, None
    if not cli_present:
        return r, "onboard_install"
    r["last_spawn"] = now
    return r, "spawn"


def recovery_spawn_argv(cli_path):
    """갱신을 유발할 명령 → 떼어 낸 job 이 **실행할** argv.

    이 argv 를 우리가 직접 돌리는 일은 없다. CLI 를 우리 자손으로 띄우지 않는다는 성질은
    양쪽 플랫폼에 같이 걸려 있고, 그 성질을 사는 곳은 _run_refresh_job 한 곳이다 — macOS 는
    launchd 의 일회성 job, 윈도우는 WMI. 그러니 macOS 에서 argv[0] 이 claude 인 것은
    정상이다. 예전에는 여기가 `launchctl submit …` 을 돌려줘서 "argv[0] 이 claude 가
    아니다"가 분리의 증거처럼 읽혔지만, argv 모양은 분리를 증명하지 못한다(윈도우에서 먼저
    드러났다 — 맨 앞이 cmd.exe 여도 직계 자식으로 띄울 수 있다).

      macOS   CLI 그대로. launchd 가 recovery_cli_cwd() 에서 한 번 띄운다(모듈 주석 3).
      Windows `cmd.exe /c` 를 한 겹 둔다. 장식이 아니라 두 가지를 산다: npm 설치판의
              `claude.cmd`·`claude.bat` 이 CreateProcess 로는 직접 뜨지 않는다는 것과,
              타임아웃 때 `taskkill /T` 가 걸 수 있는 안정된 트리 뿌리가 생긴다는 것.

    터미널 창은 어느 쪽에서도 띄우지 않는다. 윈도우에서 이 문장은 저절로 참이 되지
    않았다 — 이렇게 적어 두고도, 기본 터미널이 Windows Terminal 인 기계에서 시작 정보
    (ProcessStartupInformation) 없이 띄운 WMI 스폰 5/5 가 CLI 가 도는 3~4초 동안 보이는 창을
    띄웠다(cwd 수정 전 코드와 후 코드 모두 — 측정은 _win_wmi_create). 지금은 거기서 콘솔을
    SW_HIDE 로 띄워 막는다.

    `-p /usage` 를 쓰는 이유는 출력이 아니라 **부수효과**를 노려서다: 이 한 번이 CLI 의
    갱신을 일으킨다. 만료된 토큰에 대해서는 측정됐고(스폰 +0.78초에 두 지문이 모두 교체),
    만료 **전** 구간은 아직 추론이다 — 위 모듈 주석의 '관측된 것 / 관측되지 않은 것' 을
    그대로 읽을 것. 출력을 게이지에 연결하지는 않는다 — 수치는 OAuth API 가 계속 맡는다.
    CLI 의 수치 줄은
    usage API 가 429 일 때 조용히 사라지므로 더 약한 출처다. 모델은 호출되지 않아 할당량을
    쓰지 않는다(2026-09-19 실측: macOS 세션 로그 3개에 assistant 턴 0건 / Windows 11회분
    88행에 message.usage 0행).

    cli_path 는 **절대경로여야 한다**(_find_claude_cli 가 그렇게 준다). 윈도우의
    CreateProcess 는 자식에게 넘긴 env 가 아니라 **호출자의** PATH 로 이미지를 찾으므로,
    bare "claude" 에 기대면 GUI 앱의 최소 PATH 에서 조용히 실패한다.
    """
    if sys.platform != "darwin":
        return [_windows_cmd_exe(), "/c", str(cli_path), "-p", "/usage"]
    return [str(cli_path), "-p", "/usage"]


def login_spawn_argv(cli_path):
    """로그인 → argv. 터미널 창 없이, 브라우저만 뜬다.

    `--claudeai` 를 명시하는 것이 중요하다 — TTY 가 없으니 "구독/API 중 고르세요"
    화면이 뜨면 거기서 그대로 멈추고, 사용자에겐 '눌렀는데 아무 일도 안 일어남'으로
    보인다. 2026-09-19 실측: 제어 터미널 없이 21초 만에 스스로 exit 0 했고 토큰이
    교체됐다. 붙여넣기 UI 는 필요 없다.

    떼어 내는 방법도 작업 디렉터리도 복구 스폰과 같다(_run_refresh_job). macOS 에서 브라우저를
    여는 것 자체는 /usr/bin/open 이라 무해하지만 CLI 가 `/` 에서 뜨면 보호 위치를 읽는 것은
    똑같으므로, 같은 전용 디렉터리에서 띄운다. 한 번만 도는 것은 여기서 더 중요하다 —
    로그인이 다시 뜨면 브라우저가 또 열린다(v0.26 의 submit job 은 exit 0 으로 끝나도 다시
    떴다 — 모듈 주석 3).

    **윈도우에서 로그인 모양은 돌려 보지 않았다.** 이 경로도 WMI 가 띄운다(_run_refresh_job).
    같은 Create 로 띄운 복구 모양은 전부 대화형 세션(세션 1)에 떴다 — 2026-09-30 윈도우 11
    한 대, 스폰 7회. 그래서 브라우저가 세션 0 에 갇힐 걱정은 복구 쪽 측정으로 줄었지만,
    로그인 자체로 확인한 것은 아니다. 콘솔을 숨기는 SW_HIDE(_win_wmi_create)는 WMI 가 만든
    cmd.exe 의 콘솔 창에만 걸리므로 그 아래에서 claude 가 기본 브라우저를 따로 여는 것은
    막지 않을 것이다 — **추론이다, 재 보지 않았다.** 윈도우에서 이 항목을 처음 돌려 보는
    사람은 브라우저가 실제로 뜨는지부터 확인해라.
    """
    if sys.platform != "darwin":
        return [_windows_cmd_exe(), "/c", str(cli_path), "auth", "login", "--claudeai"]
    return [str(cli_path), "auth", "login", "--claudeai"]


def _launchctl_job_alive(label):
    """label 의 job 이 아직 돌고 있는가. launchctl list 는 끝난 job 에 PID 를 안 적는다."""
    try:
        r = subprocess.run([LAUNCHCTL, "list", label],
                           capture_output=True, **_tool_text(), timeout=10)
    except Exception:
        return False
    return r.returncode == 0 and '"PID"' in (r.stdout or "")


def _launchd_gui_domain():
    """우리 job 이 올라가는 launchd 도메인 — 로그인 세션의 gui/<uid>."""
    return "gui/%d" % os.getuid()


def _launchctl_bootout(label):
    """label 의 job 을 내린다. 돌고 있으면 끝내고, 없으면 아무 일도 없다.

    bootstrap 한 job 도, v0.26 이 `submit` 으로 올려 둔 같은 이름의 job 도 이것으로
    내려간다 — 업데이트 직후 옛 job 이 남아 있으면 같은 label 의 bootstrap 이 거부된다.
    """
    try:
        subprocess.run([LAUNCHCTL, "bootout", "%s/%s" % (_launchd_gui_domain(), label)],
                       capture_output=True, timeout=10)
    except Exception:
        pass


def _launchd_job_spec(label, argv, cwd, out, err):
    """일회성 launchd job 의 정의(plist 로 쓸 dict). 순수 함수다.

    두 키가 이 job 의 존재 이유다(모듈 주석 3):
      WorkingDirectory  CLI 를 `/` 가 아니라 우리 전용 디렉터리에서 띄운다.
      KeepAlive=False   끝나면 끝이다. v0.26 의 `submit` job 은 exit 0 으로 끝나도 다시
                        떴고, 로그에 남은 시도 하나에서 CLI 가 세 번 떴다(모듈 주석 3).
    ProcessType 은 두지 않는다 — launchd 기본값인 이 job 으로 CLI 가 4.5초 만에 exit 0
    했고(2026-09-30, 2.1.284, 1회), 바꿀 근거가 없다.
    """
    return {
        "Label": label,
        "ProgramArguments": [str(a) for a in argv],
        "WorkingDirectory": cwd,
        "StandardOutPath": out,
        "StandardErrorPath": err,
        "RunAtLoad": True,
        "KeepAlive": False,
    }


def _spawn_no_window_flags():
    """윈도우에서 콘솔 창이 뜨지 않게 하는 creationflags. 그 밖의 플랫폼은 0.

    CREATE_NO_WINDOW(0x08000000). 플래그 없이 띄우면 창이 실제로 뜬다(실측 2/2에서
    PseudoConsoleWindow 관측). DETACHED_PROCESS 도 창은 막지만 콘솔 자체가 없어지므로,
    Node 가 기대하는 환경에 더 가깝고 한 번 실행에 최대 7개까지 붙는 자식들(bash·conhost·
    cmd)의 창까지 같이 막아 주는 CREATE_NO_WINDOW 를 쓴다.

    이 플래그가 닿는 것은 우리가 subprocess 로 직접 띄우는 보조 도구(PowerShell·tasklist·
    taskkill)뿐이다. WMI 가 만드는 CLI 트리의 창은 _win_wmi_create 의 SW_HIDE 가 맡는다 —
    같은 값을 Win32_ProcessStartup.CreateFlags 로 넘기면 Create 가 21 로 거부해 아무것도
    뜨지 않는다(실측, 그쪽 docstring).
    """
    return 0x08000000 if sys.platform == "win32" else 0


def _drain_job_output(stem):
    """스폰이 남긴 stdout/stderr 파일을 읽고 **지운다** → 합친 문자열.

    지우는 이유: 읽고 나면 쓸 데가 없고, `/usage` 출력이라 전사 내용은 없어도 남겨 둘
    이유가 없다. 다음 실행이 옛 출력을 자기 것으로 오해하는 것도 막는다.
    """
    text = ""
    for p in _recovery_io_paths(stem):
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                text += f.read()
        except OSError:
            pass
        try:
            os.remove(p)
        except OSError:
            pass
    return text


def _win_run_helper(argv, timeout=60):
    """윈도우 보조 도구(powershell/tasklist/taskkill)를 조용히 한 번 돌린다 → CompletedProcess|None.

    간접화의 대상이 아니다 — 이것들은 우리 자식이어도 괜찮은 짧은 도구고, 막아야 하는
    것은 창뿐이다.
    """
    try:
        return subprocess.run(argv, capture_output=True, **_tool_text(), timeout=timeout,
                              stdin=subprocess.DEVNULL,
                              creationflags=_spawn_no_window_flags())
    except Exception as e:
        _dbg("recovery: helper failed", os.path.basename(str(argv[0])), type(e).__name__)
        return None


def _win_wmi_create(cmdline, cwd=None):
    """WMI Win32_Process.Create 로 명령줄 하나를 띄운다 → 스폰된 PID, 실패하면 None.

    **왜 WMI 인가.** 맥에서 launchctl 을 고른 이유와 같은 자리다: 뜨는 프로세스가 우리
    자손이 아니어야 한다. WMI 가 띄운 프로세스의 부모는 WmiPrvSE.exe 이고, 윈도우 피어가
    자기 워처를 정확히 이 방식으로 띄워 '세션이 죽어도 살아남는다'를 확인했다.
    PowerShell 로 부르지만 PowerShell 은 즉시 끝나는 중개일 뿐 CLI 의 부모가 아니다.

    **PID 를 반드시 받아야 한다.** 간접화의 대가가 그것이다 — 자식이 우리 자손이 아니니
    우리 쪽 Popen 객체로는 아무것도 못 잡는다. Create 가 돌려주는 ProcessId 가 나중에
    taskkill 이 걸 유일한 손잡이다.

    명령줄은 환경변수로 건넨다. PowerShell 인용을 거치지 않으므로 경로에 공백이나
    작은따옴표가 있어도 그대로 도착한다. cwd 가 있으면 CurrentDirectory 도 같은 방식으로
    건넨다 — 없으면 뜨는 프로세스는 WmiPrvSE 의 작업 디렉터리를 물려받는다(recovery_cli_cwd
    참조: 잰 값은 프린터 드라이버 폴더였다).

    **콘솔 창은 SW_HIDE 로 숨긴다 — Win32_ProcessStartup{ShowWindow=0} 을 cwd 와 상관없이
    언제나 ProcessStartupInformation 으로 넘긴다.**
    관측(2026-09-30, 윈도우 11 10.0.26200 한 대, 기본 터미널 = Windows Terminal 콘솔 위임):
      · 그것 없이: WMI 가 만든 cmd.exe 의 콘솔이 Windows Terminal 로 위임돼, CLI 가 도는
        3~4초 동안 보이는 창이 떴다 — 5/5(cwd 수정 전 코드와 후 코드 모두).
      · ShowWindow=0 으로: 보이는 창 0/2. 클래식 conhost 창이 생기지만 끝까지 보이지 않았고
        위임(OpenConsole.exe)이 일어나지 않았다. PID·트리·출력·세션 파일 자리는 같았고
        남은 프로세스도 없었다.
      · CreateFlags=0x08000000(CREATE_NO_WINDOW)은 혼자서도, ShowWindow 와 같이도 Create 가
        ReturnValue 21 로 거부해 아무것도 뜨지 않았다(4/4). **넣지 말 것** — "안전하게 하나
        더"로 보이지만 스폰을 통째로 죽인다.
    관측되지 않은 것: 다른 윈도우 버전, 기본 터미널이 conhost 인 기계, 로그인 모양.
    """
    fields = "CommandLine=$env:%s" % WIN_SPAWN_ENV
    if cwd:
        fields += "; CurrentDirectory=$env:%s" % WIN_SPAWN_CWD_ENV
    fields += "; ProcessStartupInformation=$si"
    script = ("$si = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly "
              "-Property @{ShowWindow=[uint16]0}; "
              "$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create "
              "-Arguments @{%s}; "
              "if ($r.ReturnValue -ne 0) { exit 1 }; "
              "[Console]::Out.Write($r.ProcessId)" % fields)
    argv = [_windows_powershell_exe(), "-NoProfile", "-NonInteractive",
            "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
            "-Command", script]
    env = dict(os.environ)
    env[WIN_SPAWN_ENV] = cmdline
    if cwd:
        env[WIN_SPAWN_CWD_ENV] = cwd
    try:
        r = subprocess.run(argv, capture_output=True, **_tool_text(), timeout=60,
                           stdin=subprocess.DEVNULL, env=env,
                           creationflags=_spawn_no_window_flags())
    except Exception as e:
        _dbg("recovery: wmi create failed", type(e).__name__)
        return None
    if r.returncode != 0:
        _dbg("recovery: wmi create rc", r.returncode)
        return None
    try:
        pid = int((r.stdout or "").strip())
    except ValueError:
        _dbg("recovery: wmi create gave no pid")
        return None
    return pid if pid > 0 else None


def _win_pid_alive(pid):
    r = _win_run_helper([_windows_system32("tasklist.exe"),
                         "/FI", "PID eq %d" % pid, "/NH", "/FO", "CSV"], timeout=30)
    return bool(r) and ('"%d"' % pid) in (r.stdout or "")


def _win_kill_tree(pid):
    """스폰된 **그** PID 를 뿌리로 트리째 없앤다.

    `/T` 가 있어야 한다. 우리가 받은 PID 는 cmd.exe 한 겹이고 claude.exe 와 그 밑의
    bash·conhost 는 그 자손이다 — 윈도우는 부모가 죽어도 자식이 살아남으므로(피어 실측)
    뿌리만 죽이면 고아 트리가 그대로 남는다. 한 번 실행에 최대 7개다.
    """
    _win_run_helper([_windows_system32("taskkill.exe"),
                     "/F", "/T", "/PID", str(pid)], timeout=30)


def _job_wait(alive, timeout, cancel=None, fine=False):
    """떼어 낸 job 이 끝나기를 기다린다 → "exit"(스스로 끝남) | "timeout" | "cancelled".

    alive() 는 프로세스를 띄워 묻는 비싼 확인이다(launchctl list / tasklist). 복구 스폰은 예전대로 2초마다
    묻는다. fine 이면(사용자가 지켜보는 로그인) cancel() 을 0.1초마다, alive() 를 1초마다 본다 — [취소]가
    2초 잠이 끝나기를 기다리지 않게. 기한에 닿으면 마지막으로 한 번 더 물어, 막 끝난 job 을 시간 초과로
    적지 않는다."""
    deadline = time.time() + timeout
    if not fine:
        while time.time() < deadline:
            time.sleep(2.0)
            if not alive():
                return "exit"
        return "timeout"
    next_alive = time.time() + 1.0
    while True:
        if cancel is not None and cancel():
            return "cancelled"
        now = time.time()
        if now >= deadline:
            return "timeout" if alive() else "exit"
        if now >= next_alive:
            next_alive = now + 1.0
            if not alive():
                return "exit"
        time.sleep(0.1)


def _win_app_claude_cmdline(argv, out):
    """Windows: 앱이 깐 claude 를 띄울 명령줄 — 그 CLI 의 자체 업데이터를 끄는 두 변수를 먼저 `set` 한다.
    앱이 깐 claude 가 아니면 None(예전 명령줄을 그대로 쓴다).

    WMI 가 만든 프로세스는 우리 환경을 물려받지 않는다. 그래서 cmd.exe 한 겹 안에서 변수를 정하고 같은
    줄에서 CLI 를 띄운다: `cmd.exe /d /s /c "set "A=1" && set "B=1" && <CLI …> > out 2>&1"`. `/s` 는 맨 앞과
    맨 뒤 따옴표만 벗기고 나머지를 그대로 읽는다. **진짜 Windows 에서 돌려 보지 않았다.**"""
    argv = [str(a) for a in argv]
    inner = argv[2:] if len(argv) > 2 and argv[1].lower() == "/c" else argv
    extra = cli_env("claude", inner[0] if inner else "", base_env={})
    if not extra:
        return None
    sets = " && ".join('set "%s=%s"' % (k, v) for k, v in sorted(extra.items()))
    body = "%s && %s > %s 2>&1" % (sets, subprocess.list2cmdline(inner), subprocess.list2cmdline([out]))
    return '%s /d /s /c "%s"' % (subprocess.list2cmdline([_windows_cmd_exe()]), body)


def _run_refresh_job(argv, label, stem, timeout, cancel=None, outcome=None):
    """argv 를 떼어 낸 job 으로 **한 번** 돌리고 끝날 때까지(최대 timeout) 기다렸다가
    출력을 돌려준다. argv 는 *_spawn_argv 가 준, job 이 실행할 명령이다.

    반환은 문자열이고, 띄우는 것 자체가 실패하면 None 이다(호출자가 폴백을 고를 수 있게).
    플랫폼 분기는 **여기와 *_spawn_argv 두 곳뿐**이고, 양쪽이 같은 성질을 산다 —
    **CLI 는 우리 자손이 아니고, recovery_cli_cwd() 에서 한 번 돈다.** argv 를 우리가
    직접 실행하는 경로는 어디에도 없다.

    * macOS — KeepAlive 를 끈 일회성 job 을 plist 로 써서 gui 도메인에 bootstrap 한다
      (부모 = launchd, ppid 1). `launchctl submit` 은 쓰지 않는다: 작업 디렉터리를 정할 수
      없고(그래서 CLI 가 `/` 에서 떴다), 끝난 job 을 exit 0 이어도 다시 띄운다(모듈 주석 3). 출력은
      launchd 가 파일로 적어 주므로 그 파일을 읽고 지운다. 다 끝났든 제한을 넘겼든
      bootout 이 job 을 내리고, 아직 돌고 있으면 끝낸다. plist 도 지운다.
    * Windows — argv 를 명령줄로 조립해 WMI 가 같은 작업 디렉터리에서, 콘솔 창을 숨긴 채
      (SW_HIDE — _win_wmi_create) 띄운다(부모 = WmiPrvSE.exe). 출력은 명령줄 안의
      리디렉션으로 파일에 받는다. 여기서 놓치기 쉬운 것이 정리다: 간접화했으니 우리에겐
      Popen 객체가 없고, **WMI 가 돌려준 PID 만이 손잡이다.** 제한을 넘기면 그 PID 를
      뿌리로 `taskkill /F /T` 한다.

    **윈도우 경로는 측정됐다 — 갈래별로** (2026-09-30, 윈도우 11 10.0.26200 한 대, 네이티브
    claude.exe). 돌아 본 갈래: WMI 스폰, PID 배선, 리디렉션, PID 가 사라질 때까지의 폴링, 출력
    파일 읽고 지우기 — 출력을 받은 스폰 7회(cwd 수정 전 코드 1회 포함) 모두 트리가 대화형
    세션에 떴고 끝난 뒤 남은 프로세스가 0이었다. 그리고 Create 가 거부되는 갈래 — CreateFlags
    실험 4회에서 None 을 돌려주고 아무것도 남기지 않았다. 돌지 않은 갈래: 제한 시간을 넘겨
    `taskkill /F /T` 로 트리를 끝내는 경로(가장 긴 실행이 17초였다)와 `claude.cmd`(npm
    설치판) — `cmd.exe /c` 한 겹이 그것까지 받아 내도록 넣었지만 그 기계는 네이티브 claude.exe
    였다.
    """
    # cancel/outcome 은 사용자가 지켜보는 로그인만 넘긴다: 취소를 바로 보고, 어떻게 끝났는지
    # (outcome["ended"] = "exit" | "timeout" | "cancelled")를 돌려준다. 복구 스폰은 넘기지 않는다.
    fine = cancel is not None or outcome is not None
    if sys.platform != "darwin":
        out, err = _recovery_io_paths(stem)
        cwd = recovery_cli_cwd()
        try:
            os.makedirs(cwd, exist_ok=True)      # 출력이 떨어질 부모 디렉터리도 같이 생긴다
        except OSError:
            pass
        for p in (out, err):
            try:
                os.remove(p)
            except OSError:
                pass
        # 출력은 cmd 의 리디렉션으로 받는다. list2cmdline 이 공백 있는 경로만 인용하고
        # `>` 와 `2>&1` 은 그대로 두므로 cmd 가 연산자로 읽는다.
        cmdline = (_win_app_claude_cmdline(argv, out)
                   or subprocess.list2cmdline(list(argv) + [">", out, "2>&1"]))
        pid = _win_wmi_create(cmdline, cwd=cwd)
        if pid is None:
            return None
        ended = _job_wait(lambda: _win_pid_alive(pid), timeout, cancel, fine=fine)
        if outcome is not None:
            outcome["ended"] = ended
        if ended != "exit":
            _win_kill_tree(pid)
        return _drain_job_output(stem)
    out, err = _recovery_io_paths(stem)
    cwd = recovery_cli_cwd()
    plist = os.path.join(_recovery_cache_dir(), stem + ".plist")

    def _drop_plist():
        try:
            os.remove(plist)
        except OSError:
            pass

    try:
        os.makedirs(cwd, mode=0o700, exist_ok=True)   # 출력이 떨어질 부모도 같이 생긴다
        for p in (out, err):
            try:
                os.remove(p)
            except OSError:
                pass
        fd = os.open(plist, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            spec = _launchd_job_spec(label, argv, cwd, out, err)
            # 앱이 깐 claude 는 앱이 갱신한다(update_app_cli) — 그 CLI 의 자체 업데이터를 끈다. 사용자가
            # 깐 claude 에는 넣지 않는다(cli_env).
            extra = {k: v for k, v in cli_env("claude", argv[0] if argv else "", base_env={}).items()}
            if extra:
                spec["EnvironmentVariables"] = extra
            plistlib.dump(spec, f)
        _launchctl_bootout(label)      # 같은 label 의 옛 job(v0.26 의 submit 포함)을 먼저 내린다
        r = subprocess.run([LAUNCHCTL, "bootstrap", _launchd_gui_domain(), plist],
                           capture_output=True, **_tool_text(), timeout=30)
        if r.returncode != 0:
            _dbg("recovery: bootstrap rc", r.returncode)
            _launchctl_bootout(label)
            _drop_plist()
            return None
    except Exception as e:
        _dbg("recovery: bootstrap failed", type(e).__name__)
        _launchctl_bootout(label)
        _drop_plist()
        return None
    ended = _job_wait(lambda: _launchctl_job_alive(label), timeout, cancel, fine=fine)
    if outcome is not None:
        outcome["ended"] = ended
    # 제한을 넘겼든 제때 끝났든(취소됐든) 여기서 내린다. bootout 은 아직 돌고 있는 job 을 끝낸다 —
    # 붙어 있는 자식이 다음 시도를 영원히 막는 상태를 만들지 않는다.
    _launchctl_bootout(label)
    _drop_plist()
    return _drain_job_output(stem)


def _blob_expiry_epoch(obj):
    raw = (obj or {}).get("expiresAt")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool) and raw > 0:
        return float(raw) / 1000.0
    return None


def _oauth_blob_noprompt():
    """저장소의 claudeAiOauth 객체(dict) 또는 None. **프롬프트가 뜰 수 있는 경로는 타지 않는다.**

    파일 → (기억해 둔 키체인 값) → security CLI 순이다. 네이티브 키체인 API 는 여기서 절대
    쓰지 않는다 — 30초마다 불리는 자리에서 그 경로를 타면 v0.16 의 재프롬프트 회귀가 그대로
    돌아온다. security CLI 도 매번 부르지 않는다: 비밀값 복호화는 그 자체로 프롬프트의
    기회라서, 마지막으로 읽은 값을 KEYCHAIN_FACTS_TTL 동안 쓰고, 만료가 가까울 때만
    KEYCHAIN_FACTS_MIN_INTERVAL 간격으로 다시 읽는다. 키체인이 잠겨 있으면 기억한 값을 쓴다
    (없으면 None) — 잠긴 동안 '로그인 정보 없음'으로 오판하지 않기 위해서다.
    """
    try:
        with open(_credentials_path(), encoding="utf-8") as f:
            obj = json.load(f).get("claudeAiOauth")
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    if sys.platform != "darwin":
        return None
    kf = _keychain_facts
    now = time.time()
    if kf["blob"] is not None:
        age = now - kf["t"]
        exp = _blob_expiry_epoch(kf["blob"])
        near = exp is not None and exp - now <= REFRESH_MARGIN_SEC
        fresh_enough = age < KEYCHAIN_FACTS_TTL and not (near and age >= KEYCHAIN_FACTS_MIN_INTERVAL)
        if fresh_enough:
            return kf["blob"]
    elif now - kf["t_try"] < KEYCHAIN_FACTS_MIN_INTERVAL:
        return None                        # 방금 물어봤는데 없었다 — 30초마다 다시 두드리지 않는다
    if keychain_locked() is True:
        return kf["blob"]
    obj = _security_read_blob(15)
    if obj is None:
        kf["blob"] = None   # 항목이 사라졌거나 못 읽었다 — 다음 시도는 t_try 간격을 지킨다
    return obj


def oauth_token_facts():
    """(creds_have_oauth, expires_at, token_sig) — recovery_tick 이 필요한 사실들.

    expires_at 은 tz-aware UTC 또는 None(모름). token_sig 는 액세스 토큰의 지문이고
    토큰 자체가 아니다 — 회전을 감지하는 데만 쓰고 어디에도 기록하지 않는다.
    """
    obj = _oauth_blob_noprompt()
    if not obj:
        return False, None, None
    exp = None
    raw = obj.get("expiresAt")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool) and raw > 0:
        try:
            exp = datetime.fromtimestamp(float(raw) / 1000.0, timezone.utc)
        except (OverflowError, OSError, ValueError):
            exp = None
    tok = obj.get("accessToken")
    sig = (hashlib.sha256(tok.encode("utf-8")).hexdigest()[:16]
           if isinstance(tok, str) and tok else None)
    return True, exp, sig


_recovery_busy = threading.Lock()


def recovery_spawn_allowed(action, locked):
    """복구 판단이 'spawn' 이어도 키체인이 잠겨 있으면 띄우지 않는다.

    띄우는 claude CLI 는 키체인 항목을 스스로 읽고 쓴다 — 잠긴 키체인에서는 그게 '키체인 암호'
    창을 띄운다. 잠금이 풀리면 다음 주기가 다시 판단한다."""
    return action == "spawn" and locked is not True


def run_token_refresh(rec_holder, key="recovery"):
    """갱신 스폰을 백그라운드 스레드에서 한 번 돌리고, 출력을 상태에 반영한다.

    rec_holder 는 state 같은 매핑이고 key 자리에 복구 상태를 들고 있다. 이미 한 번이
    돌고 있으면 아무것도 하지 않는다 — 붙어 있는 자식이 쌓이면 그게 재앙이다.
    """
    cli = _find_claude_cli()
    if not cli:
        return False
    if not _recovery_busy.acquire(blocking=False):
        return False

    def work():
        try:
            text = _run_refresh_job(recovery_spawn_argv(cli), RECOVERY_JOB_LABEL,
                                    "token-refresh", RECOVERY_TIMEOUT_SEC)
            _dbg("recovery: finished, output?", text is not None)
            if text:
                rec_holder[key] = recovery_note_output(rec_holder[key], text)
        finally:
            _recovery_busy.release()
    threading.Thread(target=work, daemon=True).start()
    return True


def start_claude_login_background():
    """터미널 없이 로그인 — 창 대신 브라우저가 뜨고 CLI 가 스스로 끝낸다. 띄우지 못했으면 False.

    **메인 스레드에서 부르면 안 된다.** 로그인이 끝날 때까지(최대 LOGIN_TIMEOUT_SEC)
    막힌다. 반환값이 False 인 것은 '로그인 실패' 가 아니라 '띄우지도 못했다' 는 뜻이고,
    그때만 호출자가 예전의 터미널 창 경로로 내려간다.
    """
    cli = _find_claude_cli()
    if not cli:
        return False
    return _run_refresh_job(login_spawn_argv(cli), LOGIN_JOB_LABEL, "login",
                            LOGIN_TIMEOUT_SEC) is not None


def clear_stale_launchd_jobs():
    """앱이 시작할 때 한 번, 우리 label 로 남은 옛 launchd job 을 내린다(macOS). 예외는 없다.

    v0.26 은 `launchctl submit` 으로 job 을 올렸다. 그 job 을 내리는 것은 시도를 연
    _run_refresh_job 뿐이라, 시도 도중에 앱이 업데이트되거나 종료되면 내려 줄 쪽이 사라진다.
      관측(2026-09-30, 이 맥): submit job 은 exit 0 으로 끝나도 launchd 가 다시 띄운다 —
        /usr/bin/true 를 submit 한 프로브가 24초 사이에 세 번 돌았다("spawn scheduled").
      관측되지 않은 것: 업데이트·종료로 실제로 남은 job. 그런 job 은 CLI 를 `/` 에서 거듭
        띄울 것이고(모듈 주석 3), 로그인 job 이면 브라우저를 다시 열 것이다 — 추론이다.
      그래서: 다음 복구 시도가 시작하며 내릴 때(만료 기준이라 최대 8시간 뒤)까지 기다리지
        않고 앱이 시작할 때 내린다. 메인 스레드에서 부르지 않는다 — launchctl 을 기다린다.

    로그인 label 은 언제나 내린다 — 로그인은 필을 눌러야 시작되는데 이것은 뜨자마자 돈다.
    복구 label 은 _recovery_busy 를 잡았을 때만 내린다. 못 잡았다면 시도가 도는 중이고, 그
    시도는 시작할 때 이미 옛 job 을 내렸다 — 여기서 내리면 그 시도의 job 을 죽이게 된다.
    """
    if sys.platform != "darwin":
        return
    try:
        _launchctl_bootout(LOGIN_JOB_LABEL)
        if _recovery_busy.acquire(blocking=False):
            try:
                _launchctl_bootout(RECOVERY_JOB_LABEL)
            finally:
                _recovery_busy.release()
    except Exception as e:
        _dbg("recovery: stale job cleanup failed", type(e).__name__)


def summary_click_action(*, status_key, in_pill, click_count, moved):
    """요약 필 클릭이 무엇을 뜻하는가 → None | "login" | "install" | "recover" | "settings".

    상태 문구가 떠 있을 때만 클릭이 뜻을 갖는다. 기존 상호작용을 건드리지 않는 것이
    이 함수의 절반이다 — 더블클릭은 즉시 갱신 몫이고, 드래그는 클릭이 아니며, 필 밖은
    접기 버튼과 펫의 몫이다.

    "설정에서 확인하세요" 라고 써 놓고 눌러도 아무 일이 없으면 그것은 안내가 아니다.
    그래서 키를 말하는 두 문구는 설정을 연다 — 키가 거부된 상태(api_key_rejected)와
    아직 안 넣은 상태(need_admin_key). 같은 곳을 가리키는 문구인데 하나만 열리면 그게
    더 헷갈린다.

    **일시 오류(api_unreachable)는 여기 없다.** 설정을 열어 봐야 사용자가 고칠 것이
    없고, 열리는 창은 '네가 뭔가 잘못 넣었다'는 뜻으로 읽힌다.
    """
    if moved or not in_pill or click_count != 1:
        return None
    return {"onb_login": "login", "onb_install": "install",
            "token_expired": "recover",
            "api_key_rejected": "settings", "need_admin_key": "settings",
            "no_providers": "settings"}.get(status_key)


# 사용량 캐시(Claude·Codex)의 규율(#44): ``t``(조회 시작 시각, 신선도 판정용)와 ``fetch_id``(조회 번호)는 조회를
# **시작할 때**만 쓰고, ``t`` 는 **비울 때**(0)도 쓴다. 설정 저장·더블클릭·로그인이 도는 조회 도중에 비우거나
# 새 조회를 시작하면 옛 조회의 결과는 들어가지 않는다. 시작 시각이 같은 두 조회는 번호로 가른다.
# 실패를 짧게 캐시하는 것은 ``t`` 가 아니라 ``ttl`` 로 한다.
# 저장은 확인과 쓰기가 한 단계다(``_usage_cache_lock``, 시작의 쓰기도 같은 잠금) — 그 사이에 새 조회가 시작해
# 저장하지 못한다. 잠금은 이 dict 조작에만 건다(망·CLI·파일 작업은 밖). 비우기(``t = 0``)는 잠그지 않는다:
# 저장은 ``t`` 를 쓰지 않으므로, 확인과 쓰기 사이에 비워도 저장 직후에 비운 것과 같다.
_usage_fetch_ids = itertools.count(1)      # next() 는 한 번의 C 호출이라 두 스레드가 같은 번호를 받지 않는다
_usage_cache_lock = threading.Lock()


def _usage_cache_fresh(cache, now):
    return now - cache["t"] < cache.get("ttl", OAUTH_CACHE_SEC)


def _usage_cache_begin(cache, now):
    """조회 하나를 시작하고 (시작 시각, 번호) 를 돌려준다. 저장할 때 이 값을 넘긴다."""
    stamp = (now, next(_usage_fetch_ids))
    with _usage_cache_lock:
        cache.update(ttl=OAUTH_CACHE_SEC, t=now, fetch_id=stamp[1])   # 조회 중인 동안 다른 호출자는 이전 값을 받는다
    return stamp


def _usage_cache_store(cache, stamp, got):
    """stamp 조회의 결과를 넣는다. 그 사이 캐시를 비웠거나 새 조회가 시작됐으면 넣지 않는다."""
    with _usage_cache_lock:
        if (cache["t"], cache.get("fetch_id")) == stamp:
            cache.update(got)


def fetch_exact_usage():
    """정확 사용량 [(label, pct, reset_dt, reset_text)] 최대 4줄.
    OAuth 우선, 모델별(Fable 등) 줄이 없으면 CLI(claude -p /usage)에서 보충.
    180초 캐시 (과호출 시 429). 실패한 조회는 OAUTH_FAIL_RETRY_SEC(60초)만 캐시하되
    429는 예외로 180초를 그대로 둔다 — 캐시가 존재하는 이유가 과호출이다.
    일시 실패(429·5xx·네트워크·파싱, is_transient_fetch_error)면 직전에 성공한 값을 그대로
    돌려준다 — 서버가 잠깐 답하지 않았다고 숫자가 사라지지 않게. 401/403 은 값을 지운다
    (그래야 '토큰 만료' 상태가 보인다)."""
    now = time.time()
    if _usage_cache_fresh(_oauth_cache, now):
        return _oauth_cache["gauges"]
    stamp = _usage_cache_begin(_oauth_cache, now)
    prev = _oauth_cache.get("gauges")
    got = {}                         # 캐시에 넣을 것 — 끝에 한 번에(_usage_cache_store)
    rows = _fetch_oauth_usage()
    if rows is None:
        err = OAUTH_STATUS.get("last_error")
        if err and err != "http:429":
            got["ttl"] = OAUTH_FAIL_RETRY_SEC      # 실패는 짧게 캐시한다
        rows = _fetch_cli_usage()
        if not rows and prev and _oauth_last_call["transient"] \
                and not OAUTH_STATUS.get("auth_error"):
            # 일시 실패 — 직전 서버 값 유지(gauges·ok_t 는 그대로라 급증 한도를 다시 배우지 않는다).
            # 리셋이 지난 레인만 빼고, 거른 결과를 캐시에도 넣어 다음 캐시 적중에도 빠져 있게 한다.
            kept = drop_reset_rows(prev)
            got["gauges"] = kept
            _usage_cache_store(_oauth_cache, stamp, got)
            return kept
        if rows:
            got["ok_t"], got["ok_id"] = stamp   # CLI 폴백(옵트인)이 낸 새 값도 성공이다
    else:
        got["ok_t"], got["ok_id"] = stamp       # 성공 응답 — 이 값이 급증 한도 학습 키다
        if not any(_label_order(r[0]) == 2 for r in rows):
            # OAuth 응답에 모델별 항목이 없으면 CLI에서 Fable 줄 보충
            cli = _fetch_cli_usage() or []
            have = {r[0] for r in rows}
            for r in cli:
                if r[0] not in have:
                    rows.append(r)
    if rows:
        rows = sorted(rows, key=lambda r: _label_order(r[0]))[:PILL_ROWS]
    got["gauges"] = rows
    _usage_cache_store(_oauth_cache, stamp, got)
    return rows


# ─────────────── Codex(OpenAI) 사용량 — 읽기만 하는 관찰자 ───────────────
#
# 엔드포인트와 필드 대응은 우리가 발명한 것이 아니다. 같은 일을 하는 구현 둘을
# 2026-09-19 에 교차확인했고 둘이 일치한다: Orca(로컬 앱)와 CodexBar(문서 docs/codex.md)
# 모두 chatgpt.com 의 wham/usage 를 부르고 rate_limit.primary_window 를 세션,
# secondary_window 를 주간 레인으로 읽는다. 자격증명은 $CODEX_HOME 또는 홈의 .codex 아래
# auth.json 이다.
#
# **요청에는 토큰과 계정이 둘 다 필요하다.** 토큰만 보내면 서버는 Codex 가 쓰는 계정이
# 아닌 다른 계정 문맥으로 답한다 — 2026-09-30 사용자가 "codex 토큰 사용량 정확하지가
# 않아"라고 보고한 원인이 그것이었다. 같은 순간 같은 토큰으로(2026-09-30T00:19Z) 토큰만
# 보내면 account_id 가 빈 값, 주간 used_percent 100 에 limit_reached 였고,
# ChatGPT-Account-Id 헤더에 auth.json 의 tokens.account_id 를 실으면 76 이었다. Codex CLI
# 가 자기 세션 파일에 적어 둔 마지막 한도 스냅샷도 같은 창 같은 리셋 시각에 76.0 이다 —
# 헤더가 Codex CLI 자신이 보는 계정을 고른다. (2026-09-13 조사도 이 엔드포인트가 토큰과
# 계정 id 를 함께 받는다고 적었는데, 구현이 뒤의 것을 빠뜨렸었다.)
#
# 원칙 셋, 전부 Claude 쪽과 같다:
#   1. 읽기만 한다. 그 파일의 주인은 Codex CLI 이고, 회전된 자격증명을 되쓸 수 없는 쪽이
#      갱신을 시도하면 사용자가 재로그인하게 된다. 우리는 관찰자지 ADE 가 아니다.
#   2. 0% 를 지어내지 않는다. 자격증명이 없거나 응답에 쓸 수치가 없으면 행을 **아예 그리지
#      않는다** — 0% 행은 "안 썼다"로 읽히기 때문이다.
#   3. 토큰 값은 로그에도 예외 메시지에도 반환값에도 남기지 않는다(CLAUDE.md Privacy).
#      계정 id 도 같다. 경로도 남기지 않는다 — 경로는 신원 정보다.

def codex_auth_path(env=None, home=None):
    """Codex 자격증명 파일의 경로. CODEX_HOME 이 있으면 그 아래, 없으면 홈의 .codex 아래.

    env/home 을 주입받는 이유는 둘이다. 테스트가 실제 환경을 읽지 않아도 되고, 맥과
    윈도우에서 이 함수가 같은 뜻이 되는지를 양쪽 CI 에서 같은 픽스처로 확인할 수 있다.
    공백뿐인 CODEX_HOME 은 설정된 것이 아니다 — 그걸 루트로 삼으면 상대경로가 되어
    프로세스의 작업 디렉터리 아래를 보게 된다.
    """
    env = os.environ if env is None else env
    root = (env.get("CODEX_HOME") or "").strip()
    if not root:
        root = os.path.join(os.path.expanduser("~") if home is None else home, ".codex")
    return os.path.join(root, "auth.json")


def codex_home_exists(env=None, home=None):
    """Codex 홈 디렉터리(codex_auth_path 가 사는 곳: $CODEX_HOME, 없으면 <home>/.codex)가 있는가."""
    return os.path.isdir(os.path.dirname(codex_auth_path(env=env, home=home)))


def read_codex_auth(path):
    """auth.json 에서 (OAuth 액세스 토큰, 계정 id) 를 읽는다. 쓸 토큰이 없으면 (None, None) —
    예외는 내보내지 않는다.

    없는 파일, 깨진 JSON, tokens 가 없는 파일(API 키만 있는 설치), 공백뿐인 토큰은 모두
    '토큰 없음'이다. 셋을 구분해 봐야 할 일이 다르지 않고, 구분해서 보고하려면 경로나
    본문을 로그에 흘려야 한다. 남기는 것은 개수와 모양뿐이다.

    계정 id 는 tokens.account_id 가 공백이 아닌 문자열일 때만 쓰고, 아니면 None 이다. 없다고
    토큰까지 버리지는 않는다 — 그때는 예전처럼 헤더 없이 묻는다(모듈 주석 참조). 한 번 읽어
    둘을 함께 돌려주는 것은, Codex CLI 가 파일을 다시 쓰는 사이에 두 번 읽어 새 토큰과 옛
    계정이 짝지어지는 일을 만들지 않으려는 것이다.
    """
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        _dbg("codex auth: unreadable", type(e).__name__)
        return None, None
    tokens = data.get("tokens") if isinstance(data, dict) else None
    if not isinstance(tokens, dict):
        _dbg("codex auth: no oauth tokens")
        return None, None
    tok = tokens.get("access_token")
    if not isinstance(tok, str) or not tok.strip():
        _dbg("codex auth: blank token")
        return None, None
    acct = tokens.get("account_id")
    acct = acct.strip() if isinstance(acct, str) and acct.strip() else None
    return tok.strip(), acct


def read_codex_token(path):
    """auth.json 에서 OAuth 액세스 토큰만 읽어 돌려준다. 없으면 None — 예외는 내보내지 않는다.

    규칙은 read_codex_auth 그대로다. 요청에는 계정 id 도 필요하니 fetch_codex_usage 는
    그쪽을 쓴다.
    """
    return read_codex_auth(path)[0]


def _codex_pct(value):
    """used_percent → 0..100 실수, 못 쓰면 None.

    문자열은 숫자로 바꾸지 않는다(bool 도 마찬가지 — 파이썬에서 True 는 int 다). 범위를
    벗어난 값은 버리지 않고 자른다: 서버가 102% 를 주는 것은 '한도를 넘었다'는 뜻이지
    '모른다'는 뜻이 아니다.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    v = float(value)
    if not math.isfinite(v):
        return None
    return max(0.0, min(100.0, v))


def _codex_reset_dt(value):
    """reset_at(에폭 초) → UTC datetime, 못 쓰면 None. 리셋 시각이 없어도 수치 행은 살린다."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(float(value), timezone.utc)
    except Exception:
        return None


# 레인(세션/주간)은 **창 길이**로 정한다. 창이 들어 있던 키 이름으로 정하지 않는다.
#
# 2026-09-20 에 실제로 물린 버그가 그것이다. 여기 한때
# `(("primary_window", "codex_session"), ("secondary_window", "codex_weekly"))` 가 있었고,
# 관측된 계정의 primary_window.limit_window_seconds 는 604800(7일)이었다. 화면에는
# "Codex 세션 68%" 가 떴고 실제로는 주간 68% 였다. 빠진 것도 잘린 것도 아니라 **틀린**
# 것이라, 사용자가 화면만 보고는 알아낼 방법이 없었다 — 잘린 행은 잘린 게 보이지만
# 잘못 붙은 라벨은 맞아 보인다. 키 이름으로 되돌리지 말 것.
#
# 각 레인은 (TR 키, 최소 초, 최대 초). 구간을 쓰는 이유는 정확히 두 가지다:
#   · 값이 조금 달라졌다고 행을 잃지 않는다(604800 이 606000 이 되어도 주간이다).
#   · 그러면서도 두 레인이 서로를 삼킬 수 없다 — 12시간과 5일 사이는 어느 쪽도 아니다.
# 어느 구간에도 안 들어가는 길이는 **버린다**. 이름 붙일 근거가 없는 창이고, 모르는
# 창을 '세션'이라고 부르는 것은 0% 를 지어내는 것과 같은 종류의 거짓말이다. 새 창이
# 생기면 그때 관측값을 보고 여기에 한 줄 더한다(행 수는 어디에도 고정돼 있지 않다 —
# Codex 는 5시간 세션 한도를 가진 적이 있고 언제 다시 생겨도 이 표만 고치면 된다).
CODEX_LANES = (
    ("codex_session", 3600, 12 * 3600),              # 관측 기준값 5시간(18000초)
    ("codex_weekly", 5 * 86400, 9 * 86400),          # 관측 기준값 7일(604800초)
)


def _codex_window_seconds(value):
    """limit_window_seconds → 양의 float, 못 읽으면 None.

    bool 은 int 라서 명시적으로 막는다(True 가 1초짜리 창이 되면 곤란하다). 문자열·NaN·
    inf·0 이하도 전부 '못 읽음'이다 — 추측하지 않고 창을 버리는 쪽이 옳다.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        seconds = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(seconds) or seconds <= 0:
        return None
    return seconds


def _codex_lane(seconds):
    """창 길이(초) → TR 키, 어느 레인도 아니면 None."""
    for label, lo, hi in CODEX_LANES:
        if lo <= seconds <= hi:
            return label
    return None


def parse_codex_usage(payload, now=None, windows=None):
    """wham/usage 응답 → [(label, pct, reset_dt, reset_text)] 또는 None.

    label 은 TR 키다 — 옮기는 것은 렌더 쪽(roam_summary_codex)의 일이라, 언어를 바꿔도
    캐시된 행이 옛 언어로 남지 않는다.

    **라벨은 `limit_window_seconds` 에서 나온다.** 창이 어느 키에 들어 있었는지는 보지
    않는다 — 관측된 계정은 7일 창을 `primary_window` 에 담아 보냈고, 키로 이름을 붙이던
    옛 코드가 그것을 "Codex 세션" 이라고 표시했다(CODEX_LANES 주석 참조).

    버리는 규칙은 하나다: **이름 붙일 근거가 없는 창은 그 창만 버린다.** 근거가 없는
    경우는 둘 — 창 길이를 못 읽거나(없음·문자열·bool·NaN·0 이하), 읽었는데 아는 레인
    어디에도 안 들어가거나. 수치를 못 읽는 창도 마찬가지로 그 창만 버린다. 중립 "Codex"
    행으로 대신하지 않는다: 어느 창인지 모르는 퍼센트는 사용자가 해석할 수 없다.

    창 개수는 고정돼 있지 않다. `secondary_window: None` 인 계정(관측된 모양)은 한 행만
    내고, 세션 창이 다시 생기면 두 행이 된다.

    순서는 **세션 → 주간** 으로 고정한다. 페이로드의 키 순서를 따라가면 같은 두 창이
    계정마다 다른 순서로 보인다. Claude 필이 세션·주간 순인 것(_label_order)과 같은 규칙이다.

    쓸 행이 하나도 없으면 빈 목록이 아니라 None 을 준다 — 호출자가 '행 없음'과 '0% 행'을
    헷갈릴 자리를 만들지 않는다.

    windows 에 dict 를 주면 레인별 창 길이(초)를 거기 적는다. 행 모양(4-튜플)을 바꾸지 않고
    급증 한도 학습(learn_server_limits)에 창 길이를 넘기는 통로다.
    """
    limits = payload.get("rate_limit") if isinstance(payload, dict) else None
    if not isinstance(limits, dict):
        return None
    now = datetime.now(timezone.utc) if now is None else now
    order = {label: i for i, (label, _lo, _hi) in enumerate(CODEX_LANES)}
    rows = []
    for key, window in limits.items():
        # 창을 담는 키는 *_window 다. 키 이름이 정하는 것은 '여기 창이 있다' 까지고,
        # 그게 어느 레인인지는 정하지 않는다. 새 키(tertiary_window…)도 그대로 읽힌다.
        if not (isinstance(key, str) and key.endswith("_window")):
            continue
        if not isinstance(window, dict):
            continue          # secondary_window: None — 창이 하나뿐인 정상 계정이다
        seconds = _codex_window_seconds(window.get("limit_window_seconds"))
        if seconds is None:
            continue
        label = _codex_lane(seconds)
        if label is None:
            continue
        pct = _codex_pct(window.get("used_percent"))
        if pct is None:
            continue
        reset = _codex_reset_dt(window.get("reset_at"))
        if windows is not None:
            windows[label] = seconds
        rows.append((label, pct, reset, fmt_countdown(reset, now) if reset else None))
    rows.sort(key=lambda r: order.get(r[0], len(order)))
    return rows or None


_codex_cache = {"t": 0.0, "rows": None, "ok_t": None}   # ok_t: 마지막 '성공' 응답 시각
# Codex 조회 상태 — OAUTH_STATUS 와 같은 모양. auth_error: 마지막 조회가 401/403 이었다(성공하거나
# 토큰이 아예 없으면 내린다 — 자격증명이 없는 것은 만료가 아니다). last_error: 마지막 실패의 종류.
CODEX_STATUS = {"auth_error": False, "last_error": None}
# 마지막 응답의 레인별 창 길이(초) — parse_codex_usage 가 적고 codex_window_seconds 가 읽는다.
CODEX_WINDOWS = {}


def fetch_codex_usage():
    """Codex 사용량 행 [(label, pct, reset_dt, reset_text)], 읽을 게 없으면 None.

    엔드포인트는 Orca 와 CodexBar 가 함께 쓰는 https://chatgpt.com/backend-api/wham/usage 하나다.
    캐시 규율은 Claude 쪽과 같다: 성공과 429 는 OAUTH_CACHE_SEC(180초) 그대로, 그 밖의 실패는
    OAUTH_FAIL_RETRY_SEC(60초)만 — 캐시가 존재하는 이유가 과호출이라 429 만 줄이면 안 된다.
    조회하는 동안 다른 호출자는 직전 값을 받는다.
    토큰은 읽기만 한다. 만료됐다면 되살리는 것은 Codex CLI 의 일이고, 우리는 그 자리에서
    행을 지우고 CODEX_STATUS["auth_error"] 를 올릴 뿐이다(필은 codex_token_expired 상태를 보인다) —
    자격증명을 되쓸 수 없는 쪽이 갱신을 시도하면 사용자가 재로그인한다.
    일시 실패(429·5xx·네트워크·파싱)면 직전에 성공한 행을 그대로 돌려준다(Claude 쪽과 같다).

    요청에는 auth.json 의 계정 id 를 ChatGPT-Account-Id 헤더로 싣는다. Codex CLI 가 보내는
    것과 같고, 빠지면 서버가 다른 계정 문맥으로 답한다(모듈 주석: 같은 순간 100% 대 76%).
    계정 id 가 없는 auth.json 이면 예전처럼 헤더 없이 묻는다.
    """
    now = time.time()
    if _usage_cache_fresh(_codex_cache, now):
        return _codex_cache["rows"]
    stamp = _usage_cache_begin(_codex_cache, now)
    prev = _codex_cache.get("rows")
    tok, acct = read_codex_auth(codex_auth_path())
    # 토큰이 아예 없으면 만료가 아니다(자격증명 없음 = 행도 상태도 없음) — 깃발을 내린다.
    CODEX_STATUS["auth_error"] = bool(tok) and CODEX_STATUS["auth_error"]
    if not tok:
        _usage_cache_store(_codex_cache, stamp, {"rows": None})
        return None
    headers = {"Authorization": "Bearer " + tok,
               "Accept": "application/json",
               "User-Agent": "claude-pet"}
    if acct:
        headers["ChatGPT-Account-Id"] = acct
    req = urllib.request.Request(
        "https://chatgpt.com/backend-api/wham/usage", headers=headers)
    rows, err = None, None
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        err = "http:%s" % e.code
        _dbg("codex fetch: http", e.code)
    except Exception as e:
        err = "net"
        _dbg("codex fetch: net", type(e).__name__)
    else:
        try:
            rows = parse_codex_usage(json.loads(raw.decode("utf-8")), windows=CODEX_WINDOWS)
        except Exception as e:
            err = "parse"
            _dbg("codex fetch: parse", type(e).__name__)
    got = {}
    if rows is None and err and err != "http:429":
        got["ttl"] = OAUTH_FAIL_RETRY_SEC
    if err is None:
        CODEX_STATUS["auth_error"] = False
        CODEX_STATUS["last_error"] = None
        got["ok_t"], got["ok_id"] = stamp
    else:
        CODEX_STATUS["last_error"] = err
        if err in ("http:401", "http:403"):
            CODEX_STATUS["auth_error"] = True
        elif prev and is_transient_fetch_error(err):
            _dbg("codex fetch: kept last rows", len(prev))
            # 일시 실패 — 직전 서버 값 유지(ok_t 는 그대로 → 다시 배우지 않음), 리셋 지난 레인은 뺀다.
            kept = drop_reset_rows(prev)
            got["rows"] = kept               # 다음 캐시 적중에도 리셋 지난 레인은 빠져 있다
            _usage_cache_store(_codex_cache, stamp, got)
            return kept
    got["rows"] = rows
    _usage_cache_store(_codex_cache, stamp, got)
    _dbg("codex fetch: rows", len(rows or ()))
    return rows


def codex_window_seconds(lane):
    """Codex 레인의 창 길이(초). 서버가 준 값이 있으면 그것, 없으면 관측 기준값."""
    return CODEX_WINDOWS.get(lane) or CODEX_LANE_WINDOWS.get(lane)


# ─────────────── Gemini(Antigravity CLI, agy) 사용량 — agy 에게 묻는다 ───────────────
#
# 사용량은 `agy -p "/usage" --output-format json` 의 답에서 읽는다(계약 v2~v5, 2026-11-18). 앱은 agy 의
# 키체인 **비밀값**도, cloudcode-pa HTTP 도 쓰지 않는다 — 토큰을 보지 않으므로 만료·갱신은 전부 agy 의
# 일이다. 키체인에 묻는 것은 항목이 **있는지**와 그 수정 시각뿐이다(`-w` 없는 find-generic-password —
# 비밀값을 열지 않으므로 창이 뜨지 않는다).
#
# 관측(2026-11-18, 이 저장소 주인의 Mac 한 대, agy 1.5.10, 계정 하나 — 표본이지 불변식이 아니다):
#   · 그 명령은 5초쯤 걸리고 모델 토큰을 쓰지 않았다(usage 가 전부 0).
#   · 답은 {"status": "SUCCESS", "command": {"data": {"groups": [{"name", "buckets": [{"id", "window",
#     "remaining_fraction", "reset_time"}]}]}}} 모양이고, 묶음은 "Gemini Models"(버킷 gemini-weekly·
#     gemini-5h)와 "Claude and GPT models"(3p-weekly·3p-5h) 둘이었다.
#   · 전에 쓰던 HTTP 두 엔드포인트에는 Gemini 묶음의 값이 없었다(모델별 비율이 1.0 에 머물렀다).
#   · agy 1.5.11 은 SSH 를 감지하면(SSH_TTY·SSH_CLIENT·SSH_CONNECTION 중 하나라도 있으면) 토큰
#     저장소를 키체인에서 파일로 바꾼다 — 로그에 "Using file-based token storage because SSH session
#     detected". 그래서 SSH_TTY=1 로 띄우면 키체인으로 로그인된 사용자가 "Authentication required" 가
#     된다(같은 때 SSH_* 없이는 SUCCESS). 브라우저를 막으려고 SSH_TTY 를 쓸 수 없는 까닭이다.
#   · 로그인하지 않은 agy 는(agy 쪽 검토 세션의 샌드박스 재현과 바이너리 확인 — 우리가 직접 본 것이
#     아니다) stdout 없이 stderr 에 "Authentication required. Please visit the URL to log in: …" 를 쓰고
#     60초를 기다리며, SSH_* 환경변수가 없으면 기본 브라우저에 로그인 탭을 연다. `-p /usage` 를 띄우는
#     것 자체가 그 절차를 시작한다. `/logout` 뒤에도 키체인 항목은 남는다(token: null).
#
# 원칙:
#   1. 0% 를 지어내지 않는다. 쓸 비율이 없는 버킷은 행을 만들지 않고, 쓸 게 없으면 None.
#   2. agy 는 프로세스다 — 자주 띄우지 않는다. 자동으로는 GEMINI_AUTO_SEC(300초)에 한 번 이하,
#      사용자가 펫·필을 누른 뒤에는 바로, 단 마지막 실행에서 GEMINI_CLICK_MIN_SEC(60초)은 지나야 한다.
#      Gemini 를 숨기면 띄우지 않는다(start_gemini_refresh), 주 새로고침 경로에서 기다리지도 않는다.
#   3. 셸을 거치지 않고, 중립 폴더(gemini_cli_cwd)에서, GEMINI_AGY_TIMEOUT 안에 끝나게, 브라우저를
#      열지 못하게(_agy_env — PATH 맨 앞의 아무것도 하지 않는 `open`), 자기 프로세스 그룹으로 띄우고,
#      끝낼 때는 그룹째 끝내고 거둔다.
#   5. **로그인 안 된 agy 를 띄우지 않는다**(대표님: "로그인 안 하면 표시 안 하면 되는 거야! 왜 로그인을
#      재시도해"). 항목도 폴백 파일도 없으면 실행 0회·필에 아무것도 없음·우클릭 메뉴에 "Gemini
#      로그인(agy)". 항목은 있는데 agy 가 로그인을 요구하면 그 즉시 끝내고 자동 실행을 멈춘다 — 지문
#      (키체인 mdat + 폴백 파일)이 바뀌거나 사용자가 누를 때까지.
#   4. agy 의 출력(계정·대화 내용이 섞일 수 있다)은 로그(_dbg)·예외·상태 어디에도 남기지 않는다 —
#      종료 코드와 실패의 종류만 남긴다.
# Windows 에서는 아직 읽지 않는다(later issue) — 지금은 macOS 에서만 띄운다.

GEMINI_AGY_ARGS = ("-p", "/usage", "--output-format", "json")
GEMINI_AGY_TIMEOUT = 30        # agy 한 번의 상한(초) — 관측된 5초의 여섯 배
GEMINI_AUTO_SEC = 300          # 자동 실행 사이의 최소 간격
GEMINI_CLICK_MIN_SEC = 60      # 사용자가 눌러도 이보다 자주 띄우지 않는다
GEMINI_FAIL_RETRY_SEC = 60     # 로그인 요구가 아닌 실패 뒤 자동으로 다시 읽기까지 — 로그인돼 있으면 곧 다시 읽는다
GEMINI_CHECK_SEC = 300         # 읽지 않는 동안(로그인 안 됨·멈춤) 로그인 지문을 다시 보는 간격
GEMINI_SECURITY_TIMEOUT = 5    # 존재 확인(security) 한 번의 상한(초)
GEMINI_KEYCHAIN_SERVICE = "gemini"          # agy 의 키체인 항목 — 있는지만 본다
GEMINI_KEYCHAIN_ACCOUNT = "antigravity"
GEMINI_FALLBACK_NAME = "antigravity-oauth-token"   # agy 의 파일 폴백 저장소(존재·mtime 만 본다)
# Windows(계약 v7-W): agy 는 토큰을 자격 증명 관리자의 일반 자격 증명 "gemini:antigravity" 에 둔다
# (go-keyring 의 service + ":" + user). 앱 본체는 그 항목을 읽지 않는다 — 앱 자신을 숨은 인자로 다시
# 띄운 짧은 자식(gemini_cred_probe_main)이 있는지와 LastWritten 만 알려 준다.
GEMINI_CRED_TARGET = "gemini:antigravity"
GEMINI_CRED_PROBE_FLAG = "--gemini-cred-probe"
GEMINI_APP_DIRNAME = "me.yeongyu.claudepet"        # %LOCALAPPDATA% 아래의 앱 전용 폴더
GEMINI_FAKE_OPEN_DIRNAME = "fake-open"             # 그 안의, 아무것도 하지 않는 rundll32.exe 의 폴더
# 일시 실패 때 직전 행을 보여 주는 한도 — 마지막 성공에서 이만큼 지나면 옛 값을 내린다.
GEMINI_KEEP_SEC = 1800
# agy 가 뜰 폴더의 이름(개인 임시 폴더 아래). 비어 있는 전용 폴더다.
GEMINI_CLI_DIRNAME = "claudepet-agy"

# t: 마지막으로 agy 를 띄운 시각, ok_t: 마지막 '성공' 응답 시각, click: 60초 하한만 지키고 바로 읽으라
# (사용자가 눌렀거나 로그인 지문이 바뀌었다 — fetch_gemini_usage 가 띄우며 내린다), click_check: 누른
# 뒤 로그인 지문을 아직 다시 보지 않았다, cwd: 임시 폴더의 고정 이름을 쓸 수 없을 때 한 번 만든 폴더.
# open_dir: 아무것도 하지 않는 `open` 을 둔 폴더(_gemini_fake_open_dir).
# check_t: 마지막으로 로그인 지문을 본 시각, login: 그때의 판단(None 모름 | True | False), marker: 그
# 지문, auth_failed_marker: agy 가 로그인을 요구했을 때의 지문 — None 이 아니면 자동 실행이 멈춰 있다.
_gemini_cache = {"t": 0.0, "rows": None, "ok_t": None, "click": False, "click_check": False,
                 "cwd": None, "check_t": 0.0, "login": None, "marker": None,
                 "auth_failed_marker": None, "open_dir": None,
                 # cause: 마지막 실패의 까닭("cert" | None), error_text: 그때 agy 가 낸 오류의 끝쪽(화면용).
                 "cause": None, "error_text": None}
# Gemini 조회 상태. last_error: None(성공) | "not_installed"(agy 없음) | "timeout" | "agy_failed"
# (0 아닌 종료·실행 실패) | "parse"(JSON 이 아니거나 쓸 버킷이 없다) | "status"(SUCCESS 가 아닌 답) |
# "login"(로그인 안 됨 — 항목이 없거나 agy 가 로그인을 요구했다). auth_error 는 "login" 일 때만 True —
# 필에는 아무것도 보이지 않고, 우클릭 메뉴에 "Gemini 로그인(agy)" 이 뜬다(compute_gemini_onboard_state).
GEMINI_STATUS = {"auth_error": False, "last_error": None}
# 로그인 요구가 아닌 실패 — 로그인은 돼 있고 지금 못 읽었을 뿐이다. [로그인] 을 띄우는 까닭이 아니다(TOK-61).
_GEMINI_TRANSIENT = ("timeout", "agy_failed", "parse", "status")
# 버킷 표 {bucket id: (window 또는 None, Gemini 묶음인가)} — 조회 경로(fetch_gemini_usage)가
# agy_usage_buckets 로 꺼내 적고, 필 구간(gemini_summary_segment)이 게이지와 라벨을 고를 때 읽는다.
# 파서(parse_agy_usage)는 이 표를 건드리지 않는다(순수). bucket id 의 모양에서 창을 짐작하지 않는다
# (관측된 id "gemini-5h" 는 우연히 창을 담고 있을 뿐이다).
GEMINI_BUCKETS = {}
# 새로고침 워커가 Gemini 를 자기 스레드에서 받는 중인가(start_gemini_refresh) — 한 번에 하나만.
_gemini_refresh = {"busy": False}

# RFC 3339(소수 초 0–9 자리, UTC 면 Z). datetime.fromisoformat 은 파이썬 버전마다 받는 소수 초
# 자릿수와 'Z' 가 달라 직접 읽는다.
_RFC3339_RE = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})[Tt ](\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,9}))?"
    r"([Zz]|[+-]\d{2}:\d{2})")


def _parse_rfc3339(value):
    """RFC 3339 문자열 → aware UTC datetime, 못 읽으면 None. 소수 초는 마이크로초로 자른다."""
    if not isinstance(value, str):
        return None
    m = _RFC3339_RE.fullmatch(value.strip())
    if not m:
        return None
    y, mo, d, h, mi, s, frac, tz = m.groups()
    us = int(frac[:6].ljust(6, "0")) if frac else 0
    if tz in ("Z", "z"):
        offset = timedelta(0)
    else:
        offset = timedelta(hours=int(tz[1:3]), minutes=int(tz[4:6]))
        if tz[0] == "-":
            offset = -offset
    try:
        dt = datetime(int(y), int(mo), int(d), int(h), int(mi), int(s), us,
                      tzinfo=timezone(offset))
        return dt.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def _gemini_fraction(value):
    """remaining_fraction → [0,1] 실수, 못 쓰면 None.

    숫자와 숫자 문자열을 받는다. bool 은 int 지만 비율이 아니고, NaN·inf·숫자 아닌 문자열·없음은
    '모른다'다 — 0 도 1 도 아니므로 그 버킷은 행을 내지 않는다. 범위 밖은 버리지 않고 자른다
    (Codex 의 102% 와 같은 규칙)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        try:
            v = float(value.strip())
        except ValueError:
            return None
    elif isinstance(value, (int, float)):
        v = float(value)
    else:
        return None
    if not math.isfinite(v):
        return None
    return max(0.0, min(1.0, v))


def _gemini_used_pct(fraction):
    """남은 비율 → 쓴 퍼센트(float)."""
    return 100.0 - fraction * 100.0


def _agy_payload(payload):
    """agy 의 답(dict 또는 JSON 문자열) → dict, 아니면 None. 예외를 내지 않는다."""
    if isinstance(payload, (str, bytes, bytearray)):
        try:
            payload = json.loads(payload)
        except Exception:
            return None
    return payload if isinstance(payload, dict) else None


_GEMINI_WINDOW_WORDS = {"hourly": 3600, "daily": 86400, "weekly": 7 * 86400, "monthly": 30 * 86400}
_GEMINI_WINDOW_UNITS = {"m": 60, "h": 3600, "d": 86400, "w": 7 * 86400}


def gemini_window_seconds(window):
    """버킷의 window 글자("5h", "weekly", "7d" …) → 창 길이(초), 모르면 None(순수). bucket id 는 읽지 않는다."""
    if not isinstance(window, str):
        return None
    w = window.strip().lower()
    if w in _GEMINI_WINDOW_WORDS:
        return _GEMINI_WINDOW_WORDS[w]
    m = re.fullmatch(r"(\d{1,6})\s*([mhdw])", w)
    if not m or int(m.group(1)) <= 0:
        return None
    return int(m.group(1)) * _GEMINI_WINDOW_UNITS[m.group(2)]


def gemini_window_kind(window):
    """버킷의 window → "session"(하루보다 짧은 창) | "weekly"(7일 창) | None(그 밖·모르는 창).
    Claude·Codex 와 같은 창 이름이다 — 짧은 창은 어느 제공자든 세션이다(TOK-63). 월간 같은 창에
    "주간" 을 붙이지 않는다: 이름을 모르는 창은 묶음 이름만 보인다."""
    seconds = gemini_window_seconds(window)
    if seconds is None:
        return None
    if seconds < 86400:
        return "session"
    return "weekly" if seconds == 7 * 86400 else None


def _agy_usage_entries(payload):
    """SUCCESS 응답의 버킷들 → [(bucket id, Gemini 묶음인가, window 또는 None, 비율 또는 None, 리셋)].
    SUCCESS 가 아니거나 모양이 다르면 [].

    순서는 서버 순서가 **아니다**(TOK-63 — agy 는 주간을 먼저 준다): Gemini 묶음이 먼저, 나머지 묶음이
    그 아래(묶음끼리는 서버 순서), 한 묶음 안에서는 **창이 짧은 것부터**(세션 → 주간), 창을 모르는 버킷은
    그 묶음의 끝. 같은 창 길이끼리만 서버 순서가 남는다.

    Gemini 묶음 = 버킷 id 가 "gemini-" 로 시작하는 버킷을 가진 묶음. 그런 묶음이 응답 어디에도 없을
    때에만 이름에 "Gemini" 가 든 묶음(대소문자 무시)을 Gemini 묶음으로 본다. id 가 문자열이 아니거나
    빈 버킷은 뺀다(행 라벨을 만들 수 없다). `"disabled": true` 인 버킷도 뺀다 — 0행 계산에서도 행에서도."""
    obj = _agy_payload(payload)
    if obj is None or obj.get("status") != "SUCCESS":
        return []
    command = obj.get("command")
    data = command.get("data") if isinstance(command, dict) else None
    groups = data.get("groups") if isinstance(data, dict) else None
    parsed = []            # [(이름, [버킷 dict])]
    for g in groups if isinstance(groups, list) else ():
        if not isinstance(g, dict):
            continue
        gb = g.get("buckets")
        buckets = [b for b in (gb if isinstance(gb, list) else ())
                   if isinstance(b, dict) and isinstance(b.get("id"), str) and b["id"].strip()
                   and b.get("disabled") is not True]
        parsed.append((g.get("name"), buckets))
    by_id = [any(b["id"].startswith("gemini-") for b in buckets) for _name, buckets in parsed]
    if any(by_id):
        is_gemini = by_id
    else:
        is_gemini = [isinstance(name, str) and "gemini" in name.lower() for name, _b in parsed]
    keyed = []
    for gi, ((_name, buckets), gem) in enumerate(zip(parsed, is_gemini)):
        for bi, b in enumerate(buckets):
            window = b.get("window")
            window = window.strip() if isinstance(window, str) and window.strip() else None
            seconds = gemini_window_seconds(window)
            keyed.append(((not gem, gi, seconds is None, seconds or 0, bi),
                          (b["id"], bool(gem), window, _gemini_fraction(b.get("remaining_fraction")),
                           _parse_rfc3339(b.get("reset_time")))))
    keyed.sort(key=lambda pair: pair[0])
    return [entry for _key, entry in keyed]


def parse_agy_usage(payload):
    """`agy -p "/usage" --output-format json` 의 답 → [(label, pct, reset_dt, None)] 또는 None.

    순수 함수다 — 모듈 상태를 읽지도 쓰지도 않고, 어떤 입력에도 예외를 내지 않는다. payload 는 dict
    또는 JSON 문자열. pct 는 **쓴** 비율(0–100), reset_dt 는 aware UTC 또는 None.
    **버킷 하나에 행 하나**: "gemini_group:<bucket id>". 대표 "gemini" 행은 없다 — 같은 값을 한 번 더
    보이게 할 뿐이었다(TOK-63). 순서는 _agy_usage_entries 의 것: Gemini 묶음의 세션 → 주간, 그 아래
    나머지 묶음의 세션 → 주간. 서버가 어떤 순서로 보내도 같다.
    쓸 수 있는 비율이 없는 버킷은 행을 내지 않는다(0%·100% 를 지어내지 않는다). status 가 "SUCCESS" 가
    아니거나 쓸 버킷이 하나도 없으면 None. 어느 버킷이 Gemini 묶음이고 창이 무엇인지는
    agy_usage_buckets 가 같은 답에서 따로 꺼낸다."""
    usable = [e for e in _agy_usage_entries(payload) if e[3] is not None]
    if not usable:
        return None
    return [("gemini_group:" + bucket_id, _gemini_used_pct(frac), reset, None)
            for bucket_id, _gem, _window, frac, reset in usable]


def agy_usage_buckets(payload):
    """같은 답 → {bucket id: (window 또는 None, Gemini 묶음인가)}(순수). 쓸 게 없으면 {}."""
    return {bucket_id: (window, gem)
            for bucket_id, gem, window, _frac, _reset in _agy_usage_entries(payload)}


def _gemini_edge_rules():
    """테스트·계약이 정하지 않은 경계의 규칙을 **한곳에** 모은다(Coordinator 결정, agy 동의 —
    2026-11-18 확정). 아래 코드는 이 표만 읽는다. 경계 f(ANTIGRAVITY_APP_DATA_DIR 아래의 폴백 파일)는
    뺐다 — agy CLI 는 그 변수를 토큰 파일 위치로 쓰지 않는다.

      a fallback_gone_is_change  멈춘 동안 폴백 파일이 **사라지는** 것도 지문 변화로 본다.
      b menu_login_retries       우클릭 "Gemini 로그인(agy)" 을 누른 것을 재시도 신호로 본다(False:
                                 복구는 지문 변화가 맡는다).
      c run_when_locked_unknown  키체인이 잠긴 채 시작해 직전 판단이 없을 때 agy 를 띄운다(False: 안 띄움).
      d security_unknown         존재 확인이 0·44 밖의 코드로 끝났을 때 — "skip"(그 주기를 건너뛰고 직전
                                 행·깃발 유지) | "present" | "absent".
      e no_agy_status            agy 가 설치돼 있지 않을 때의 last_error — "not_installed" | "login".
                                 agy 가 없으면 키체인도 보지 않으므로 항목이 있든 없든 이 값이다.
      g no_color                 백그라운드 agy 의 env 에 NO_COLOR=1 도 넣는다.
    """
    return {"fallback_gone_is_change": True, "menu_login_retries": False,
            "run_when_locked_unknown": False, "security_unknown": "skip",
            "no_agy_status": "not_installed", "no_color": True}


def _win_home():
    """Windows 의 사용자 홈 — %USERPROFILE%, 없으면 expanduser."""
    return os.environ.get("USERPROFILE") or os.path.expanduser("~")


def _win_local_appdata():
    """%LOCALAPPDATA%, 없으면 홈 아래의 AppData\\Local."""
    return os.environ.get("LOCALAPPDATA") or os.path.join(_win_home(), "AppData", "Local")


def _win_app_dir():
    """앱 전용 폴더 %LOCALAPPDATA%\\me.yeongyu.claudepet (만들지는 않는다)."""
    return os.path.join(_win_local_appdata(), GEMINI_APP_DIRNAME)


def _find_agy_cli():
    """agy 실행 파일의 경로, 없으면 None. PATH 에서 찾고, 없으면 실행 가능한 ~/.local/bin/agy —
    Finder 가 띄운 앱의 PATH 는 짧아서 사용자의 셸이 찾는 자리를 못 볼 수 있다."""
    found = shutil.which("agy")
    if found:
        return found
    if sys.platform == "win32":
        # 계약 v7-W1: 공식 설치 위치 → ~/.local/bin → 앱 전용 bin(마지막 — 사용자가 깐 것이 먼저다).
        for path in (os.path.join(_win_local_appdata(), "agy", "bin", "agy.exe"),
                     os.path.join(_win_home(), ".local", "bin", "agy.exe")):
            if os.path.isfile(path):
                return path
        return _app_cli("gemini")
    local = os.path.join(os.path.expanduser("~"), ".local", "bin", "agy")
    if os.path.isfile(local) and os.access(local, os.X_OK):
        return local
    return _app_cli("gemini")


def gemini_cli_cwd():
    """agy 가 뜰 작업 폴더 — 개인 임시 폴더 아래의 빈 전용 폴더(없으면 만든다).

    앱의 작업 폴더(번들의 Contents/Resources)나 `/` 에서 CLI 를 띄우지 않는다 — claude CLI 가 `/` 에서
    보호 위치를 읽어 권한 창을 띄운 일이 있다(recovery_cli_cwd 의 주석). 고정 이름의 폴더가 우리 것이
    아니면(다른 사용자의 것·링크·파일) 새 임시 폴더를 한 번 만들어 쓴다. 그것도 안 되면 홈."""
    path = os.path.join(tempfile.gettempdir(), GEMINI_CLI_DIRNAME)
    try:
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:
            pass
        st = os.lstat(path)
        if stat.S_ISDIR(st.st_mode) and (sys.platform == "win32" or st.st_uid == os.getuid()):
            return path
    except OSError:
        pass
    made = _gemini_cache.get("cwd")
    if made and os.path.isdir(made):
        return made
    try:
        made = tempfile.mkdtemp(prefix=GEMINI_CLI_DIRNAME + "-")
    except OSError:
        return os.path.expanduser("~")
    _gemini_cache["cwd"] = made
    return made


# ── 로그인 여부 — agy 를 띄우지 않고 본다 ──

_GEMINI_MDAT_RE = re.compile(r'"mdat"<[^>]*>=(?:0x[0-9A-Fa-f]*\s+)?"([^"\\]+)')


def _gemini_item_mdat():
    """agy 키체인 항목이 있는가, 그리고 그 수정 시각 → (있음 True | 없음 False | 모름 None, mdat 문자열
    또는 None).

    `-w`·`-g` 없는 find-generic-password 다 — 비밀값을 열지 않으므로 창이 뜨지 않는다. 종료 0 = 있음,
    44 = 없음, 그 밖(시간 초과·실행 실패 포함)은 모름. 출력에서 꺼내는 것은 "mdat" 줄의 시각뿐이고,
    출력 자체는 어디에도 남기지 않는다. Windows 에서는 자격 증명 관리자 프로브(_gemini_cred_probe)가
    같은 모양으로 답한다 — 지문은 LastWritten."""
    if sys.platform == "win32":
        return _gemini_cred_probe()
    try:
        r = subprocess.run(["security", "find-generic-password", "-s", GEMINI_KEYCHAIN_SERVICE,
                            "-a", GEMINI_KEYCHAIN_ACCOUNT],
                           capture_output=True, **_tool_text(), timeout=GEMINI_SECURITY_TIMEOUT)
    except Exception as e:
        _dbg("gemini login: security did not answer", type(e).__name__)
        return None, None
    if r.returncode == 0:
        m = _GEMINI_MDAT_RE.search(r.stdout or "")
        return True, (m.group(1) if m else None)
    if r.returncode == 44:
        return False, None
    _dbg("gemini login: security rc", r.returncode)
    return None, None


def _gemini_fallback_paths(rules):
    """agy 의 파일 폴백 저장소(키체인을 못 쓰는 환경)가 있을 자리들 — 늘 홈 아래 한 곳이다
    (agy CLI 는 ANTIGRAVITY_APP_DATA_DIR 를 토큰 파일 위치로 쓰지 않는다)."""
    home = _win_home() if sys.platform == "win32" else os.path.expanduser("~")
    return [os.path.join(home, ".gemini", "antigravity-cli", GEMINI_FALLBACK_NAME)]


# ── Windows: 자격 증명 관리자 프로브 ──
#
# Win32 에는 비밀값을 복호화하지 않고 메타데이터만 주는 호출이 없다(CredReadW 는 blob 까지 한 덩어리로
# 돌려준다). 그래서 **앱 본체는 부르지 않는다**: 앱 자신을 숨은 인자로 다시 띄운 짧은 자식이 한 건만
# 읽고, blob 을 파이썬 객체로 만들지 않은 채 지우고(RtlZeroMemory) 놓은(CredFree) 뒤 표준출력에
# `1 <LastWritten>` 또는 `0` 만 쓴다. 목록을 훑는 호출과 명령줄 도구는 쓰지 않는다 — 앞의 것은 다른
# 자격 증명의 비밀값까지 메모리에 올리고, 뒤의 것은 종료 코드가 언제나 0 이고 수정 시각을 주지 않는다.

def parse_gemini_cred_probe(text):
    """프로브 자식의 표준출력 → (True, LastWritten 정수) | (False, None) | (None, None)(모름).

    뜻이 있는 모양은 `1 <음이 아닌 정수>` 와 `0` 둘뿐이다(앞뒤 공백·줄바꿈 허용). 순수, 예외 없음."""
    try:
        if isinstance(text, (bytes, bytearray)):
            text = bytes(text).decode("ascii")
        if not isinstance(text, str):
            return None, None
        body = text.strip()
        if body == "0":
            return False, None
        parts = body.split(" ")
        if (len(parts) == 2 and parts[0] == "1" and parts[1].isascii() and parts[1].isdigit()
                and len(parts[1]) <= 20):
            return True, int(parts[1])
    except Exception:
        pass
    return None, None


def _gemini_cred_last_written():
    """자격 증명 관리자에서 GEMINI_CRED_TARGET 한 건을 읽어 (True, LastWritten) | (False, None) |
    (None, None). 자식 프로세스에서만 부른다. blob 은 파이썬 객체로 만들지 않는다 — 주소와 길이만 받아
    그 자리에서 0 으로 덮고 놓는다."""
    import ctypes
    from ctypes import wintypes

    class CREDENTIALW(ctypes.Structure):
        _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
                    ("TargetName", ctypes.c_void_p), ("Comment", ctypes.c_void_p),
                    ("LastWrittenLow", wintypes.DWORD), ("LastWrittenHigh", wintypes.DWORD),
                    ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.c_void_p),
                    ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
                    ("Attributes", ctypes.c_void_p), ("TargetAlias", ctypes.c_void_p),
                    ("UserName", ctypes.c_void_p)]

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    read = advapi.CredReadW
    read.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                     ctypes.POINTER(ctypes.POINTER(CREDENTIALW))]
    read.restype = wintypes.BOOL
    free = advapi.CredFree
    free.argtypes = [ctypes.c_void_p]
    free.restype = None
    wipe = kernel.RtlZeroMemory
    wipe.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    wipe.restype = None
    pcred = ctypes.POINTER(CREDENTIALW)()
    if not read(GEMINI_CRED_TARGET, 1, 0, ctypes.byref(pcred)):      # 1 = CRED_TYPE_GENERIC
        if ctypes.get_last_error() == 1168:                          # ERROR_NOT_FOUND — 이것만 '없음'
            return False, None
        return None, None
    try:
        cred = pcred.contents
        stamp = (int(cred.LastWrittenHigh) << 32) | int(cred.LastWrittenLow)
        if cred.CredentialBlob and cred.CredentialBlobSize:
            wipe(cred.CredentialBlob, cred.CredentialBlobSize)
        return True, stamp
    finally:
        free(pcred)


def gemini_cred_probe_main():
    """자식 쪽 본체(앱을 GEMINI_CRED_PROBE_FLAG 로 다시 띄웠을 때) → 종료 코드.

    표준출력에 `1 <LastWritten>` 또는 `0` 만 쓴다. 모르는 결과면 아무것도 쓰지 않는다(부모는 '모름').
    창 없는 빌드의 자식은 파이썬의 표준출력 객체가 없을 수 있어 파일 기술자 1 에 직접 쓴다."""
    try:
        present, stamp = _gemini_cred_last_written()
    except Exception:
        return 2
    if present is True:
        line = "1 %d\n" % stamp
    elif present is False:
        line = "0\n"
    else:
        return 2
    try:
        os.write(1, line.encode("ascii"))
    except OSError:
        return 2
    return 0


def _gemini_probe_argv():
    """프로브 자식의 argv — 앱 자신 + 숨은 인자. 배포판에서는 exe 하나, 소스 실행에서는 인터프리터와
    지금 도는 진입 스크립트(Windows 포트의 것 — 코어를 직접 실행할 수는 없다)."""
    if getattr(sys, "frozen", False):
        return [sys.executable, GEMINI_CRED_PROBE_FLAG]
    script = getattr(sys.modules.get("__main__"), "__file__", None) or __file__
    return [sys.executable, os.path.abspath(script), GEMINI_CRED_PROBE_FLAG]


def _gemini_cred_probe():
    """부모 쪽: 프로브 자식을 한 번 띄워 (있음 True | 없음 False | 모름 None, LastWritten 또는 None).
    창 없이(CREATE_NO_WINDOW), 짧은 상한 안에. 답이 두 모양 밖이면(죽음·멈춤·뜻 모를 줄) 모름."""
    try:
        r = subprocess.run(_gemini_probe_argv(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, timeout=GEMINI_SECURITY_TIMEOUT,
                           cwd=gemini_cli_cwd(), creationflags=_spawn_no_window_flags())
    except Exception as e:
        _dbg("gemini login: probe did not answer", type(e).__name__)
        return None, None
    if r.returncode != 0:
        _dbg("gemini login: probe rc", r.returncode)
        return None, None
    return parse_gemini_cred_probe(r.stdout)


def _gemini_login_marker(rules):
    """로그인 지문 (키체인 항목이 있는가, 그 mdat, ((폴백 파일이 있는가, mtime_ns), …)), 모르면 None.

    폴백 파일은 읽지 않는다 — 있는지와 수정 시각만 본다."""
    present, mdat = _gemini_item_mdat()
    if present is None:
        if rules["security_unknown"] == "skip":
            return None
        present = rules["security_unknown"] == "present"
    files = []
    for path in _gemini_fallback_paths(rules):
        try:
            st = os.stat(path)
            files.append((True, st.st_mtime_ns) if stat.S_ISREG(st.st_mode) else (False, None))
        except OSError:
            files.append((False, None))
    return (bool(present), mdat, tuple(files))


def _gemini_marker_logged_in(marker):
    """지문이 '로그인돼 있을 수 있다'를 말하는가 — 키체인 항목이나 폴백 파일이 하나라도 있다.
    (로그아웃 뒤에도 항목은 남으므로 True 가 '로그인됨'은 아니다 — 그건 agy 를 띄워 봐야 안다.)"""
    return bool(marker) and bool(marker[0] or any(f[0] for f in marker[2]))


def _gemini_marker_changed(old, new, rules):
    """agy 가 로그인을 요구했을 때의 지문(old)과 지금(new)이 다른가."""
    if old == new:
        return False
    if not rules["fallback_gone_is_change"] and len(old[2]) == len(new[2]):
        files = tuple(o if (o[0] and not n[0]) else n for o, n in zip(old[2], new[2]))
        return (new[0], new[1], files) != old
    return True


def compute_gemini_onboard_state(runtime=None):
    """우클릭 메뉴의 "Gemini 로그인(agy)" 깃발 — "login" 또는 None(compute_codex_onboard_state 의 짝).

    Gemini 를 보이게 했고, agy 가 설치돼 있고, 로그인이 안 돼 있을 때(GEMINI_STATUS["auth_error"] —
    항목이 없거나 agy 가 로그인을 요구했다)만 "login". agy 가 없으면 눌러도 열 것이 없으니 내지 않는다."""
    if sys.platform not in ("darwin", "win32"):
        return None
    if not provider_shown(RUNTIME if runtime is None else runtime, "gemini"):
        return None
    if not GEMINI_STATUS.get("auth_error"):
        return None
    return "login" if _find_agy_cli() else None


def start_gemini_login():
    """Gemini 로그인 — **보이는 창**에서 agy 를 연다(사용자가 직접 로그인한다). 대표님 결정 2026-11-19.

    agy 는 브라우저에서 로그인한 뒤 화면에 나온 코드를 **진짜 터미널에 붙여 넣어야** 끝난다(파이프로 띄운
    agy 는 그 코드를 받지 못한다 — Windows 실측). 그래서 창을 띄워 두고 맨 위에 할 일 세 줄을 먼저 찍는다
    (앱 언어로): ① 브라우저에서 로그인 ② 코드를 복사 ③ 이 창에 붙여 넣고 Enter.

    창에서 도는 것은 `agy -p /usage --output-format json` 이다(v8-G1). 인자 없는 `agy`(TUI)는 대체 화면으로
    바뀌어 그 세 줄을 가린다. 이 명령은 화면을 바꾸지 않고, 로그인이 없으면 브라우저를 열고 코드를 받는다.
    **stdout(JSON 본문)만 버린다** — stderr(로그인 안내·붙여 넣기 프롬프트)는 창에 보여야 한다. 끝나면 agy
    의 종료 코드로 끝맺는다: 0 이면 "완료", 아니면 "로그인하지 못했어요 — 위 오류를 확인하세요" 와 인증서
    오류일 때의 안내 한 줄(TOK-61). **0 이 아닌 종료에 시간 초과 문구를 찍지 않는다** — 1.2.0 은 인증서
    오류로 곧바로 끝난 agy 뒤에 "시간이 지났어요" 를 찍었다. agy 의 stderr 는 건드리지 않는다(파이프로
    돌리면 터미널이 아니게 된다 — 로그인이 그 터미널에 기대고, 로그인 안 된 agy 로 확인해 볼 수도 없다).
    그래서 창은 오류 글자를 읽지 못하고, 인증서 안내는 "위 오류에 certificate·x509 가 있으면" 으로 적는다.
    창은 닫지 않는다.

    SSH_* 는 지우고(있으면 agy 가 토큰을 파일에 둔다) AGY_CLI_DISABLE_AUTO_UPDATE=1 을 준다. 가짜
    open/rundll32(_agy_env)는 쓰지 않는다 — 로그인에서는 브라우저가 열려야 한다. macOS 는 Terminal, Windows
    는 새 콘솔 창(PowerShell)이다. 앱의 성공 판정은 종료 코드가 아니라 로그인 지문의 변화다
    (_run_gemini_login) — 이 창의 프로세스는 앱의 자식이 아니다."""
    binp = _find_agy_cli()
    if not binp:
        return
    steps = [t("term_gemini_step1"), t("term_gemini_step2"), t("term_gemini_step3")]
    done, failed, cert = t("term_gemini_done"), t("term_gemini_failed"), t("term_gemini_cert_hint")
    args = list(GEMINI_AGY_ARGS)
    if _gemini_edge_rules()["menu_login_retries"]:
        request_gemini_refresh()
    if sys.platform == "win32":
        ps = lambda x: "'" + str(x).replace("'", "''") + "'"
        script = "; ".join(
            [_SSL_UNSET_PS] + ["Write-Host " + ps(x) for x in steps] + ["Write-Host ''"]
            + ["& " + " ".join(ps(x) for x in [binp] + args) + " | Out-Null",
               "if ($LASTEXITCODE -eq 0) { Write-Host %s } else { Write-Host %s; Write-Host %s }"
               % (ps(done), ps(failed), ps(cert))])
        subprocess.Popen([_windows_powershell_exe(), "-NoProfile", "-NoExit", "-Command", script],
                         creationflags=0x00000010,                 # CREATE_NEW_CONSOLE — 보이는 창
                         cwd=gemini_cli_cwd(), env=cli_env("gemini", binp))
        return
    import shlex
    q = shlex.quote
    cmd = _SSL_UNSET_SH + "".join("echo %s\n" % q(x) for x in steps) + "echo\n"
    cmd += "unset SSH_CLIENT SSH_TTY SSH_CONNECTION\nexport AGY_CLI_DISABLE_AUTO_UPDATE=1\n"
    cmd += " ".join(q(x) for x in [binp] + args) + " > /dev/null\n"
    cmd += "if [ $? -eq 0 ]; then echo %s; else echo %s; echo %s; fi\n" % (q(done), q(failed), q(cert))
    _run_in_terminal(cmd)


# ── agy 실행 ──

# agy 가 로그인을 요구할 때 stderr 에 쓰는 말(합의안 v5). 소문자로 비교한다. 오프라인 토큰 갱신 실패
# ("authentication failed: token refresh failed due to network error", "authentication failed or timed
# out")는 여기에 걸리지 않아야 한다 — 그건 일시 실패다. stdout 은 두 경우가 같아서 보지 않는다.
_AGY_LOGIN_HINTS = ("authentication required", "visit the url to log in", "run 'agy'")
_AGY_OUTPUT_CAP = 1 << 20      # 읽어 두는 출력의 상한(바이트) — 넘는 것은 읽고 버린다


def _agy_wants_login(stderr):
    """stderr(bytes 또는 str)가 로그인하라는 말인가."""
    if isinstance(stderr, (bytes, bytearray)):
        stderr = bytes(stderr).decode("utf-8", errors="replace")
    text = (stderr or "").lower()
    return any(h in text for h in _AGY_LOGIN_HINTS)


# 로그인 요구가 아닌 실패의 까닭(TOK-61). 인증서 오류는 따로 안내한다 — 회사 보안 프로그램·프록시가 연결을
# 가로챌 때 Go 가 내는 말("tls: failed to verify certificate: x509: …"). 소문자로 비교한다.
_AGY_CERT_HINTS = ("x509", "certificate")
_AGY_ERROR_TEXT_CAP = 60       # 설정 줄에 보여 주는 오류 글자의 상한 — 안내 칸(세 줄)에 들어가야 한다


def _agy_failure_cause(stderr):
    """로그인 요구가 아닌 실패의 stderr → "cert"(인증서 오류) 또는 None. 순수."""
    text = (stderr or "").lower()
    return "cert" if any(h in text for h in _AGY_CERT_HINTS) else None


def _agy_error_text(stderr):
    """실패한 agy 의 stderr → 설정 줄에 **그대로** 보여 줄 짧은 오류 글자(마지막 줄의 끝쪽), 없으면 None. 순수.

    Go 의 오류는 "바깥: … : 가장 안쪽 원인" 꼴이라 끝쪽이 원인이다. ": " 로 나눈 뒤쪽 토막을 상한까지 잇고,
    그래도 길면 끝에서 자른다. 화면에만 쓴다 — 디버그 로그에는 넣지 않는다(주소가 들어 있을 수 있다)."""
    lines = [ln.strip() for ln in (stderr or "").splitlines() if ln.strip()]
    if not lines:
        return None
    line = " ".join(lines[-1].split())
    if len(line) <= _AGY_ERROR_TEXT_CAP:
        return line
    parts, kept = line.split(": "), []
    for part in reversed(parts):
        if len(": ".join([part] + kept)) > _AGY_ERROR_TEXT_CAP:
            break
        kept.insert(0, part)
    if kept:
        return "…" + ": ".join(kept)
    return "…" + line[-_AGY_ERROR_TEXT_CAP:]


_GEMINI_FAKE_OPEN = "#!/bin/sh\nexit 0\n"


def _gemini_fake_open_ok(folder):
    """folder 가 우리 전용 폴더(진짜 폴더, 0700, 소유자 본인)이고 그 안의 `open` 이 우리가 쓴 그대로인가."""
    try:
        st = os.lstat(folder)
        if not (stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid()
                and stat.S_IMODE(st.st_mode) == 0o700):
            return False
        path = os.path.join(folder, "open")
        fst = os.lstat(path)
        if not (stat.S_ISREG(fst.st_mode) and fst.st_uid == os.getuid()
                and stat.S_IMODE(fst.st_mode) == 0o700):
            return False
        with open(path, encoding="utf-8") as f:
            return f.read(len(_GEMINI_FAKE_OPEN) + 1) == _GEMINI_FAKE_OPEN
    except (OSError, ValueError):
        return False


def _gemini_fake_open_dir():
    """아무것도 하지 않는 `open` 하나만 든 전용 폴더의 경로, 만들 수 없으면 None.

    로그인이 필요해진 agy 는 `open <주소>` 로 기본 브라우저에 로그인 탭을 연다. 백그라운드 실행의 PATH
    맨 앞에 이 폴더를 두면 그 `open` 이 여기서 끝난다 — 인자를 무시하고 0 으로. 폴더는 한 번 만들어
    다시 쓰되(mkdtemp, 0700), **부를 때마다 확인한다**: 폴더나 파일이 지워졌거나(임시 폴더는 시스템이
    치울 수 있다) 우리가 쓴 그대로가 아니면 새 폴더를 다시 만든다. 없으면 PATH 의 다음 open
    (/usr/bin/open)으로 넘어가 브라우저가 열리기 때문이다. 앱은 이 폴더를 지우지 않는다 — 떠 있는 agy 가
    쓰는 중일 수 있다."""
    folder = _gemini_cache.get("open_dir")
    if folder and _gemini_fake_open_ok(folder):
        return folder
    try:
        folder = tempfile.mkdtemp(prefix="claudepet-open-")      # 0700
        fd = os.open(os.path.join(folder, "open"),
                     os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o700)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(_GEMINI_FAKE_OPEN)
        os.chmod(os.path.join(folder, "open"), 0o700)            # umask 와 무관하게
    except OSError as e:
        _dbg("gemini fetch: fake open not made", type(e).__name__)
        return None
    if not _gemini_fake_open_ok(folder):
        return None
    _gemini_cache["open_dir"] = folder
    return folder


def _file_sha256(path):
    """파일의 (크기, SHA-256 16진수) — 청크로 읽는다."""
    h = hashlib.sha256()
    size = 0
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1 << 16)
            if not chunk:
                break
            h.update(chunk)
            size += len(chunk)
    return size, h.hexdigest()


def _gemini_fake_rundll_dir():
    """Windows: 아무것도 하지 않는 `rundll32.exe` 하나만 든 앱 전용 폴더의 경로, 만들 수 없으면 None.

    Windows 의 agy 는 `rundll32 url.dll,FileProtocolHandler <주소>` 로 브라우저를 연다 — 절대 경로가
    아니라 이름으로. 백그라운드 실행의 PATH 맨 앞에 이 폴더를 두면 그 이름이 여기서 끝난다. 파일은
    **이 기기의 지금 System32\\systray.exe 의 사본**이다(GUI 서브시스템, 인자를 무시하고 창 없이 0 으로
    끝난다 — agy 협의 5 의 Windows 11 실측). 배치 파일(.cmd/.bat)은 쓰지 않는다: cmd.exe 가 로그인 주소의
    `&` 를 명령으로 읽는다.

    **부를 때마다** 그 systray.exe 와 크기·SHA-256 을 대조해 다르면 다시 복사한다(고정 해시 상수는 두지
    않는다 — Windows 업데이트가 systray.exe 를 바꾼다). 폴더에 다른 것이 있으면 치운다(PATHEXT 에서
    .com 은 .exe 보다 먼저 잡힌다). systray.exe 가 없으면 None — 브라우저를 막지 못한 채로는 띄우지 않는다."""
    source = _windows_system32("systray.exe")
    app_dir = _win_app_dir()
    folder = os.path.join(app_dir, GEMINI_FAKE_OPEN_DIRNAME)
    target = os.path.join(folder, "rundll32.exe")
    try:
        want = _file_sha256(source)
        if _is_reparse_point(folder) or _is_reparse_point(app_dir):
            _dbg("gemini: fake-open folder is a reparse point")
            return None                           # 정션 — 다른 곳으로 이어진 폴더는 쓰지 않는다
        if os.path.islink(folder) or (os.path.lexists(folder) and not os.path.isdir(folder)):
            os.unlink(folder)
        os.makedirs(folder, exist_ok=True)
        if _is_reparse_point(folder):
            return None
        for name in os.listdir(folder):
            if name.lower() == "rundll32.exe":
                continue
            extra = os.path.join(folder, name)
            if os.path.isdir(extra) and not os.path.islink(extra):
                shutil.rmtree(extra)
            else:
                os.unlink(extra)
        ok = False
        if os.path.lexists(target):
            if stat.S_ISREG(os.lstat(target).st_mode):
                ok = _file_sha256(target) == want
            if not ok:
                os.unlink(target)
        if not ok:
            # 폴더 밖(앱 전용 폴더)에 써 두고 옮긴다 — 폴더 안에는 언제나 rundll32.exe 하나뿐이다.
            fd, staged = tempfile.mkstemp(prefix="rundll32-", suffix=".tmp", dir=app_dir)
            try:
                with os.fdopen(fd, "wb") as out, open(source, "rb") as src:
                    shutil.copyfileobj(src, out, 1 << 16)
                os.replace(staged, target)
            except BaseException:
                try:
                    os.unlink(staged)
                except OSError:
                    pass
                raise
            if not (stat.S_ISREG(os.lstat(target).st_mode) and _file_sha256(target) == want):
                return None
    except OSError as e:
        _dbg("gemini fetch: fake rundll32 not made", type(e).__name__)
        return None
    return folder


def _agy_env(rules):
    """백그라운드 agy 의 환경(os.environ 의 **사본** — 앱 자신의 환경은 바꾸지 않는다), 만들 수 없으면 None.

      · SSH_CLIENT·SSH_TTY·SSH_CONNECTION 은 사본에서 지운다 — agy 는 SSH 를 감지하면 토큰 저장소를
        키체인에서 파일로 바꿔 로그인된 사용자를 "로그인 필요"로 본다(위 머리 주석의 관측).
      · PATH 맨 앞에 아무것도 하지 않는 `open` 의 폴더(_gemini_fake_open_dir) — 로그인이 필요해진 agy 가
        브라우저를 열지 못한다. 나머지 PATH 는 원래 순서 그대로.
      · NO_COLOR=1 — stderr 의 로그인 문구에 색 코드가 섞이지 않게.
      · AGY_CLI_DISABLE_AUTO_UPDATE=1 — 조회용 실행이 agy 의 자동 업데이터를 띄우지 않게. 로그인 요구나
        시간 초과로 트리를 끊을 때 업데이터가 실행 파일을 바꾸는 도중에 죽는 일을 막는다(계약 v7-W4).
      · Windows: 가짜 open 대신 아무것도 하지 않는 rundll32.exe 의 폴더(_gemini_fake_rundll_dir), 그리고
        NoDefaultCurrentDirectoryInExePath=1 — 작업 폴더의 같은 이름이 먼저 잡히지 않게.
    가짜 open 을 만들지 못하면 None — 브라우저를 막지 못한 채로는 띄우지 않는다."""
    win = sys.platform == "win32"
    folder = _gemini_fake_rundll_dir() if win else _gemini_fake_open_dir()
    if folder is None:
        return None
    env = child_env()          # 번들이 넣은 SSL_CERT_FILE·SSL_CERT_DIR 은 물려주지 않는다(TOK-61)
    for key in [k for k in env if k.upper() in ("SSH_CLIENT", "SSH_TTY", "SSH_CONNECTION")]:
        env.pop(key, None)
    path_key = "PATH"
    if win:
        path_key = next((k for k in env if k.upper() == "PATH"), "PATH")
        env["NoDefaultCurrentDirectoryInExePath"] = "1"
    env[path_key] = folder + os.pathsep + env.get(path_key, os.defpath)
    if rules["no_color"]:
        env["NO_COLOR"] = "1"
    env["AGY_CLI_DISABLE_AUTO_UPDATE"] = "1"
    return env


def _agy_drain(stream, chunks):
    """파이프를 끝까지 읽어 chunks 에 쌓는다(리더 스레드). 상한을 넘으면 읽기만 하고 버린다."""
    size = 0
    try:
        fd = stream.fileno()
        while True:
            data = os.read(fd, 65536)
            if not data:
                return
            if size < _AGY_OUTPUT_CAP:
                chunks.append(data)
                size += len(data)
    except (OSError, ValueError):
        return


def _agy_kill_group(proc):
    """agy 와 그것이 띄운 것들을 한꺼번에 끝낸다. agy 는 자기 세션의 리더로 떴으므로(start_new_session)
    그룹 id 가 pid 와 같다. Windows 에는 프로세스 그룹 신호가 없다 — **agy 가 살아 있을 때**
    System32 의 taskkill /PID <pid> /T /F 로 트리를 끝낸다(죽은 pid 로는 자식을 못 찾는다, 계약 v7-W5).
    이미 끝난 agy 에는 아무것도 하지 않는다."""
    if sys.platform == "win32":
        if proc.poll() is not None:
            return
        try:
            subprocess.run([_windows_system32("taskkill.exe"), "/PID", str(proc.pid), "/T", "/F"],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=15,
                           creationflags=_spawn_no_window_flags())
        except Exception as e:
            _dbg("gemini fetch: taskkill failed", type(e).__name__)
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        try:
            proc.kill()
        except OSError:
            pass


def _agy_reap(proc):
    """끝낸 프로세스를 거둔다(wait) — 좀비를 남기지 않는다."""
    for _ in range(2):
        try:
            proc.wait(timeout=5)
            return
        except subprocess.TimeoutExpired:
            if sys.platform == "win32":
                try:
                    proc.kill()               # taskkill 이 못 끝냈다 — 적어도 agy 자신은 끝낸다
                except OSError:
                    pass
            else:
                _agy_kill_group(proc)
        except Exception as e:
            _dbg("gemini fetch: reap failed", type(e).__name__)
            return
    _dbg("gemini fetch: agy would not die")


def _agy_exec(agy, rules):
    """agy 를 한 번 띄워 끝까지 지켜본다 → (종료 코드 또는 None, stdout 글자, stderr 글자,
    "login" | "timeout" | None). 띄우지 못하면 None.

    자기 세션(프로세스 그룹)으로 띄우고, 두 파이프를 스레드로 읽으면서 기다린다. stderr 에 로그인하라는
    말이 보이면 **그 즉시** 그룹을 끝낸다 — 그 실행이 agy 의 로그인 절차(60초 대기)를 열어 둔 것이다.
    GEMINI_AGY_TIMEOUT 을 넘겨도 끝낸다. 어느 경우든 거둔 뒤에 돌아온다. 상한은 time.monotonic 으로 잰다."""
    env = _agy_env(rules)          # 띄우기 직전에 — 가짜 open 이 지워졌으면 여기서 다시 만든다
    if env is None:
        return None
    try:
        if sys.platform == "win32":
            how = {"creationflags": _spawn_no_window_flags()}      # 콘솔 창 없이
        else:
            how = {"start_new_session": True}
        proc = subprocess.Popen([agy] + list(GEMINI_AGY_ARGS), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                cwd=gemini_cli_cwd(), env=env, **how)
    except Exception as e:
        _dbg("gemini fetch: agy did not run", type(e).__name__)
        return None
    out, err = [], []
    readers = [threading.Thread(target=_agy_drain, args=(proc.stdout, out), daemon=True),
               threading.Thread(target=_agy_drain, args=(proc.stderr, err), daemon=True)]
    for th in readers:
        th.start()
    deadline = time.monotonic() + GEMINI_AGY_TIMEOUT
    ended = None
    while True:
        if _agy_wants_login(b"".join(list(err))):
            ended = "login"
            break
        if proc.poll() is not None:
            break
        if time.monotonic() >= deadline:
            ended = "timeout"
            break
        time.sleep(0.05)
    if ended is not None:
        _agy_kill_group(proc)
        _agy_reap(proc)
    else:
        # 스스로 끝났다(poll 이 거뒀다). 리더가 곧 끝나지 않으면 agy 가 남긴 자식이 파이프를 쥐고 있는
        # 것이다 — 그때만 그룹을 끝낸다(그룹에 산 프로세스가 있는 동안 그 id 는 다른 것이 될 수 없다).
        for th in readers:
            th.join(1.0)
        if any(th.is_alive() for th in readers):
            _agy_kill_group(proc)
    for th in readers:
        th.join(2.0)
    if not any(th.is_alive() for th in readers):
        for stream in (proc.stdout, proc.stderr):
            try:
                stream.close()
            except Exception:
                pass
    stdout = b"".join(list(out)).decode("utf-8", errors="replace")
    stderr = b"".join(list(err)).decode("utf-8", errors="replace")
    return proc.returncode, stdout, stderr, ended


def _run_agy_usage(agy, rules):
    """agy 를 한 번 띄워 (rows, err, buckets) 로. err 는 GEMINI_STATUS["last_error"] 의 어휘, 성공이면
    None. 예외를 내지 않는다. agy 의 출력은 여기 밖으로 나가지 않는다(행과 버킷 표만 나간다).

    로그인 판정은 stderr 로만 한다(_agy_wants_login) — 60초를 다 기다린 로그인 요구와 오프라인 갱신
    실패는 stdout 이 같다."""
    res = _agy_exec(agy, rules)
    if res is None:
        return None, "agy_failed", None
    rc, stdout, stderr, ended = res
    if ended == "login" or _agy_wants_login(stderr):
        _dbg("gemini fetch: agy asks for a login")
        return None, "login", None
    # 로그인 요구가 아닌 실패의 까닭과 오류 글자 — 설정 줄이 보여 준다(TOK-61). 성공하면 조회 경로가 지운다.
    _gemini_cache["cause"] = _agy_failure_cause(stderr)
    _gemini_cache["error_text"] = _agy_error_text(stderr)
    if ended == "timeout":
        _dbg("gemini fetch: agy timed out")
        return None, "timeout", None
    obj = _agy_payload(stdout.strip())
    if obj is not None and obj.get("status") != "SUCCESS":
        _dbg("gemini fetch: agy answered without SUCCESS, rc", rc)
        return None, ("agy_failed" if rc != 0 else "status"), None
    if rc != 0:
        _dbg("gemini fetch: agy rc", rc)
        return None, "agy_failed", None
    rows = parse_agy_usage(obj)
    if rows is None:
        _dbg("gemini fetch: no usable answer")
        return None, "parse", None
    return rows, None, agy_usage_buckets(obj)


def fetch_gemini_usage():
    """Gemini(agy) 사용량 행 [(label, pct, reset_dt, None)], 읽을 게 없으면 None. macOS 와 Windows 에서.

    새로고침(30초)마다 불리지만 프로세스는 드물게 띄운다. 차례:

    1. agy 가 없으면(_find_agy_cli) 아무것도 띄우지 않는다 — None, "not_installed".
    2. **로그인 여부를 agy 없이 본다**(_gemini_login_marker — `-w` 없는 키체인 존재 확인 + 폴백 파일).
       로그인 안 된 agy 를 띄우는 것 자체가 agy 의 로그인 절차를 시작하기 때문이다. 확인하는 때: 읽을
       차례가 됐을 때(바로 그 직전), 읽지 않는 동안(로그인 안 됨·멈춤)에는 GEMINI_CHECK_SEC(300초)마다,
       사용자가 누른 뒤에는 바로. 키체인이 잠겨 있으면 묻지 않고 직전 판단을 쓴다.
    3. 항목도 폴백 파일도 없으면 agy 를 띄우지 않는다 — 행을 지우고 "login"/auth_error True.
    4. 있으면 읽는다: 마지막 실행에서 GEMINI_AUTO_SEC(300초)이 지났을 때, 또는 사용자가 누른 뒤이고
       GEMINI_CLICK_MIN_SEC(60초)이 지났을 때. 그 사이에는 기억한 행. 한 번의 누름은 한 번의 실행에만
       쓰인다. 실패한 실행도 실행으로 센다.
    5. agy 가 로그인을 요구하면(_run_agy_usage 가 그 즉시 끝낸다) 행을 지우고 "login"/auth_error True,
       그때의 지문을 기억하고(auth_failed_marker) **자동 실행을 멈춘다**. 다시 읽는 것은 지문이 달라졌을
       때(사용자가 로그인을 마쳐 agy 가 키체인을 다시 썼다 — 클릭 없이 다음 확인에서)와 사용자가 눌렀을
       때뿐이다. 로그인 절차를 자동으로 다시 시작하지 않는다.
    6. 그 밖의 실패("timeout"·"agy_failed"·"parse"·"status" — 오프라인 토큰 갱신 실패 포함)는 일시
       실패다: 직전에 성공한 행이 있고 마지막 성공에서 GEMINI_KEEP_SEC 이 지나지 않았으면 리셋 지난
       레인만 빼고 그 행을 돌려준다.
       로그인할 일이 아니다 — [로그인] 을 띄우지 않고(gemini_link_state), GEMINI_FAIL_RETRY_SEC(60초)
       뒤에 누르지 않아도 다시 읽는다(TOK-61).
    """
    if sys.platform not in ("darwin", "win32"):
        return None
    rules = _gemini_edge_rules()
    c = _gemini_cache
    now = time.time()
    agy = _find_agy_cli()
    if agy is None:
        # 띄운 것이 없으니 실행 시각은 그대로 둔다 — 설치하면 다음 새로고침에서 바로 본다.
        _dbg("gemini fetch: agy not installed")
        GEMINI_STATUS["auth_error"] = rules["no_agy_status"] == "login"
        GEMINI_STATUS["last_error"] = rules["no_agy_status"]
        c["rows"] = None
        return None

    since_run = now - c["t"]
    floor_ok = not (0 <= since_run < GEMINI_CLICK_MIN_SEC)

    # 로그인 요구가 아닌 실패(네트워크·인증서·서버) 뒤에는 5분을 기다리지 않고 곧 다시 읽는다(TOK-61).
    auto_sec = GEMINI_FAIL_RETRY_SEC if GEMINI_STATUS.get("last_error") in _GEMINI_TRANSIENT else GEMINI_AUTO_SEC

    def run_due():
        return bool((c.get("click") and floor_ok) or not (0 <= since_run < auto_sec))

    reading = c.get("login") is True and c.get("auth_failed_marker") is None
    if reading:
        check_due = run_due()                 # 읽기 직전에 본다 — 지문이 실행과 같은 때의 것이게
    else:
        check_due = bool(c.get("click_check")
                         or not (0 <= now - c["check_t"] < GEMINI_CHECK_SEC))
    if check_due:
        c["click_check"] = False
        if keychain_locked() is True:
            _dbg("gemini login: keychain locked; keeping the last answer")
            if c.get("login") is None and rules["run_when_locked_unknown"]:
                c["login"] = True
        else:
            marker = _gemini_login_marker(rules)
            if marker is None:
                # 모름 — 이 주기를 건너뛴다. 직전 행·상태는 그대로.
                c["check_t"] = now
                if reading:
                    c["t"] = now
                return c["rows"]
            c["check_t"] = now
            c["marker"] = marker
            c["login"] = _gemini_marker_logged_in(marker)
            failed = c.get("auth_failed_marker")
            if failed is not None and _gemini_marker_changed(failed, marker, rules):
                _dbg("gemini login: marker changed; reading again")
                c["auth_failed_marker"] = None
                c["click"] = True             # 누른 것과 같이 — 60초 하한만 지키고 바로 읽는다
    if c.get("login") is not True:
        if c.get("login") is False:
            GEMINI_STATUS["auth_error"] = True
            GEMINI_STATUS["last_error"] = "login"
            c["auth_failed_marker"] = None
            c["rows"] = None
        return c["rows"]
    if c.get("auth_failed_marker") is not None:
        if not (c.get("click") and floor_ok):
            return None                       # 멈춤 — 지문이 그대로고 누르지도 않았다
    elif not run_due():
        return c["rows"]

    c["t"] = now
    c["click"] = False     # 띄우기 전에 내린다 — 도는 동안의 누름은 다음 실행으로 남는다
    prev = c.get("rows")
    c["cause"] = c["error_text"] = None       # 이번 실행의 것만 남긴다(_run_agy_usage 가 실패 때 적는다)
    rows, err, buckets = _run_agy_usage(agy, rules)
    if err is None or err == "login":
        c["cause"] = c["error_text"] = None
    if err is None:
        # 버킷 표를 조회 경로가 나른다(파서는 순수하다). 새 값을 먼저 넣고 사라진 버킷만 뺀다 —
        # 다른 스레드가 읽는 사이 표가 잠깐 비지 않게.
        GEMINI_BUCKETS.update(buckets)
        for stale in [k for k in GEMINI_BUCKETS if k not in buckets]:
            GEMINI_BUCKETS.pop(stale, None)
        GEMINI_STATUS["auth_error"] = False
        GEMINI_STATUS["last_error"] = None
        c["ok_t"] = now
        c["auth_failed_marker"] = None
    elif err == "login":
        GEMINI_STATUS["auth_error"] = True
        GEMINI_STATUS["last_error"] = err
        # 지문을 모르면(잠긴 채 띄운 경우) 빈 지문으로 멈춘다 — 다음 확인의 지문은 그것과 다르다.
        c["auth_failed_marker"] = c.get("marker") or (False, None, ())
    else:
        GEMINI_STATUS["auth_error"] = False
        GEMINI_STATUS["last_error"] = err
        c["auth_failed_marker"] = None
        ok_t = c.get("ok_t")
        if prev and ok_t is not None and 0 <= now - ok_t < GEMINI_KEEP_SEC:
            # 일시 실패 — 직전 값 유지(ok_t 는 그대로), 리셋 지난 레인은 뺀다.
            kept = drop_reset_rows(prev)
            _dbg("gemini fetch: kept last rows", len(kept or ()))
            c["rows"] = kept
            return kept
    c["rows"] = rows
    _dbg("gemini fetch: rows", len(rows or ()))
    return rows


def start_gemini_refresh(state, runtime=None):
    """Gemini 사용량을 주 새로고침과 **따로**, 자기 데몬 스레드에서 받아 state["gemini"] 에 넣는다.

    agy 가 느리거나 멈춰도(GEMINI_AGY_TIMEOUT 까지) Claude·Codex 값이 그만큼 늦게 들어오지 않게
    하려는 것이다. Gemini 를 보이지 않으면(provider_shown) 아무것도 하지 않는다 — 숨긴 사용자를 위해
    agy 를 띄우지도, 키체인을 확인하지도 않는다. 한 번에 하나만 돈다(_gemini_refresh["busy"]); 앞의
    것이 아직 끝나지 않았으면 이번 새로고침은 건너뛴다. 받은 뒤 우클릭 메뉴의 로그인 깃발
    (state["gemini_onboard"])을 맞추고 state["repaint"] 를 올린다. 시작했으면 True."""
    rt = RUNTIME if runtime is None else runtime
    if not provider_shown(rt, "gemini"):
        state["gemini_onboard"] = None
        return False
    if _gemini_refresh.get("busy"):
        return False
    _gemini_refresh["busy"] = True

    def work():
        try:
            state["gemini"] = fetch_gemini_usage()
            state["gemini_onboard"] = compute_gemini_onboard_state(rt)
        except Exception as e:
            _dbg("gemini refresh: failed", type(e).__name__)
        finally:
            _gemini_refresh["busy"] = False
            state["repaint"] = True

    threading.Thread(target=work, daemon=True).start()
    return True


# ─────────────── 세 CLI 를 앱 안에서 받고 로그인까지 (계약 v7-I, 2026-11-19) ───────────────
#
# 대표님: "cli가 설치 안되어잇음 설치 가능하게 해놔야지 사람이 설정에서 설치 버튼 누르면 알아서 설치되게끔
# 그리고 로그인까지 마무리 시켜야지". 설정 창 "AI 연결" 구역의 버튼 하나가 받기 → 확인 → 로그인을 잇는다.
#
#   1. **사용자가 버튼을 눌렀을 때만** 받고 로그인한다. 새로고침·토큰 복구·Gemini 조회 경로에서 여기로
#      오는 길은 없다(로그인 창을 스스로 다시 띄우지 않는다). 하루 한 번의 갱신(update_app_cli)만 예외이고,
#      그것도 앱이 깐 CLI 에 한한다.
#   2. 이미 있으면 쓰고 받지 않는다. 찾기 순서의 마지막이 앱 전용 bin 이다 — 사용자가 깐 것이 먼저다.
#   3. 앱 전용 bin 에만 둔다(macOS ~/Library/Application Support/me.yeongyu.claudepet/bin, Windows
#      %LOCALAPPDATA%\me.yeongyu.claudepet\bin). 사용자의 PATH·셸 설정·레지스트리는 건드리지 않고, 공식
#      설치 스크립트(install.sh/ps1)와 `claude install` 은 실행하지 않는다 — 그것들이 셸 설정과 ~/.local/bin
#      을 고친다.
#   4. 받는 곳은 각 제공사의 공식 서버뿐이고 앱에 동봉하지 않는다. staging 에 청크로 받으며 해시를 대조하고,
#      아카이브에서는 기대한 한 엔트리만 꺼내고, **코드 서명**(그 제공사의 팀/주체)까지 확인한 뒤에만 같은
#      볼륨에서 os.replace 로 바꿔 넣는다. 어느 단계든 실패하면 staging 을 비우고 옛 파일은 그대로 둔다.
#   5. 로그인은 공식 CLI 자신이 한다. 앱은 토큰을 만들지도 읽지도 않고, 성공은 저장소 지문으로만 본다.
#   6. 로그(_dbg)에는 종류·상태·종료 코드만 — 주소(서명된 쿼리가 붙는다)·경로·토큰은 남기지 않는다.

CLI_PROVIDERS = ("claude", "codex", "gemini")
# 설정 창 오른쪽 칸의 탭(TOK-116, 연규님 결정 2026-12-17: 폭 820 유지, 알림은 탭으로). 창은 820 × 652 이고 오른쪽 칸
# (440..820)은 "AI 연결"·"알림" 두 탭이다. 알림 탭에는 리셋 반응·남는 한도(TOK-92·93)·토큰 소비 말풍선(TOK-118)과
# Claude Code 세션 알림(TOK-95)이 들어간다. 자리는 이 표 하나에서 두 포트가 함께 읽는다(AppKit 좌표: y 는 아래에서).
SETTINGS_TABS = (("ai", "ai_sec"), ("alerts", "s_sec_alerts"))   # (탭 이름, 제목 TR 키) — 첫째가 처음 보이는 탭
SETTINGS_TAB_X = 440
SETTINGS_TAB_W = 372        # 440..812 — 스페인어 체크 글자(약 362pt)가 들어가는 폭
# (위젯 이름, 종류, TR 키, x, PHT 에서 뺀 y, 폭, 높이). wait_preview 는 아래 끝까지 늘어난다(settings_tab_rect).
ALERTS_TAB_LAYOUT = (
    ("reset_react", "check", "s_reset_react", 440, 78, SETTINGS_TAB_W, 22),
    ("leftover_alert", "check", "s_leftover_alert", 440, 102, SETTINGS_TAB_W, 22),
    ("leftover_hours_label", "label", "s_leftover_hours", 460, 128, 200, 20),
    ("leftover_hours", "field", None, 670, 130, 60, 22),
    ("leftover_pct_label", "label", "s_leftover_pct", 460, 154, 200, 20),
    ("leftover_pct", "field", None, 670, 156, 60, 22),
    ("usage_bubble", "check", "s_usage_bubble", 440, 180, SETTINGS_TAB_W, 22),
    ("usage_bubble_mult_label", "label", "s_usage_bubble_mult", 460, 206, 200, 20),
    ("usage_bubble_mult", "field", None, 670, 208, 60, 22),
    ("wait_head", "head", "s_wait_sec", 440, 236, SETTINGS_TAB_W, 20),
    ("session_beta", "check", "s_session_beta", 440, 260, SETTINGS_TAB_W, 22),
    ("wait_alert", "check", "s_wait_alert", 460, 282, SETTINGS_TAB_W - 20, 22),
    ("done_alert", "check", "s_done_alert", 460, 304, SETTINGS_TAB_W - 20, 22),
    ("wait_note", "note", "s_wait_note", 440, 378, SETTINGS_TAB_W, 72),   # 스페인어가 Windows 10pt 로 네 줄(68px). 자동화가 거절되면 s_auto_hint
    ("wait_preview", "preview", None, 440, None, SETTINGS_TAB_W, None),
)
_SETTINGS_PREVIEW_BOTTOM = 12


def settings_tab_bar_rect(pht):
    """탭 막대의 (x, y, 폭, 높이) — AppKit 좌표(y 는 아래에서). 예전 칸 제목 자리(PHT − 40)에 놓인다."""
    return (SETTINGS_TAB_X, pht - 42, SETTINGS_TAB_W, 24)


def settings_tab_rect(name, pht):
    """알림 탭 위젯 하나의 (x, y, 폭, 높이) — AppKit 좌표. 두 포트가 이것만 쓴다(Windows 는 y 를 뒤집는다)."""
    for n, _kind, _key, x, top, w, h in ALERTS_TAB_LAYOUT:
        if n != name:
            continue
        if top is None:              # 훅 미리 보기: 설명 아래 8 부터 창 아래 끝(12)까지
            note = settings_tab_rect("wait_note", pht)
            return (x, _SETTINGS_PREVIEW_BOTTOM, w, note[1] - 8 - _SETTINGS_PREVIEW_BOTTOM)
        return (x, pht - top, w, h)
    raise KeyError(name)

AI_ROW_PITCH = 100          # 설정 "AI 연결" 한 줄의 높이(pt) — 이름·상태·안내(세 줄까지)가 들어가는 최소에 가깝게
AI_PROVIDER_NAMES = {"claude": "Claude Code", "codex": "Codex (ChatGPT)", "gemini": "Gemini (Antigravity)"}
_CLI_EXE = {"claude": "claude", "codex": "codex", "gemini": "agy"}
CLI_APP_BIN_MACOS = "~/Library/Application Support/me.yeongyu.claudepet"   # 이 아래 bin/
CLAUDE_RELEASES_URL = "https://downloads.claude.ai/claude-code-releases"
CODEX_CHANNEL_URL = "https://releases.openai.com/codex/channels/latest"
CODEX_GITHUB_URL = "https://api.github.com/repos/openai/codex/releases/latest"
AGY_MANIFEST_URL = "https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/"
# macOS: Developer ID 의 TeamIdentifier. claude·agy 는 agy 조사 보고의 실측, codex 는 이 Mac 에서 공식
# 자산을 받아 codesign -dv 로 본 값(2026-11-19, rust-v0.170.0 대).
CLI_TEAM_IDS = {"claude": "Q6L2SF6YDW", "codex": "2DC432GLL2", "gemini": "EQHXZ8M8AV"}
# Windows: Authenticode 서명 인증서 주체의 O.
CLI_AUTHENTICODE_ORGS = {"claude": "Anthropic, PBC", "codex": "OpenAI OpCo, LLC", "gemini": "Google LLC"}
CLI_LOGIN_TIMEOUT_SEC = {"claude": 300, "codex": 300}   # 앱이 끊는 상한. Gemini 는 앱이 끊지 않는다
GEMINI_LOGIN_HINT_SEC = 300      # 표시용 — 지나면 "다시 시도" 안내로 바뀔 뿐, 창도 프로세스도 건드리지 않는다
GEMINI_ROW_KICK_SEC = 5          # 설정 창이 열려 있는 동안 Gemini 읽기를 걸어 보는 간격(띄우는 간격이 아니다)
GEMINI_LOGIN_POLL_SEC = 1.5      # 로그인을 기다리는 동안 지문을 다시 보는 간격
CODEX_LOGIN_CANCEL_URL = "http://127.0.0.1:1455/cancel"
CLI_UPDATE_SEC = 86400           # 앱이 깐 CLI 의 새 버전 확인 — 하루에 한 번 이하
CLI_DOWNLOAD_CHUNK = 1 << 16
CLI_HTTP_TIMEOUT = 30
CLI_SIGN_TIMEOUT = 60
_CLI_VERSION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.+-]{0,63}$")
_CLI_HEX_RE = re.compile(r"^[0-9A-Fa-f]+$")


class CliInstallError(Exception):
    """받기·설치의 실패. kind ∈ unsupported | manifest | network | hash | archive |
    signature(다른 서명) | signcheck(서명을 확인하지 못함) | cancelled | locked. 메시지에는 종류만 담는다(주소·경로를 넣지 않는다)."""

    def __init__(self, kind):
        super().__init__(kind)
        self.kind = kind


def app_cli_bin_dir():
    """앱 전용 bin 의 경로(만들지는 않는다)."""
    if sys.platform == "win32":
        return os.path.join(_win_app_dir(), "bin")
    return os.path.join(os.path.expanduser(CLI_APP_BIN_MACOS), "bin")


def app_cli_path(provider):
    """앱 전용 bin 안의 실행 파일 경로 — claude / codex / agy (Windows 는 .exe)."""
    name = _CLI_EXE[provider] + (".exe" if sys.platform == "win32" else "")
    return os.path.join(app_cli_bin_dir(), name)


def app_cli_ok(path):
    """앱 전용 bin 의 파일을 실행해도 되는가 — lstat 로: 보통 파일, 링크(재해석 지점) 아님, 소유자 본인."""
    try:
        st = os.lstat(path)
    except (OSError, ValueError, TypeError):
        return False
    if not stat.S_ISREG(st.st_mode):
        return False
    if sys.platform == "win32":
        return not (getattr(st, "st_file_attributes", 0) & 0x400)     # FILE_ATTRIBUTE_REPARSE_POINT
    return st.st_uid == os.getuid()


def _app_cli(provider):
    """앱 전용 bin 의 그 CLI — 실행해도 되는 것일 때만 경로, 아니면 None."""
    path = app_cli_path(provider)
    return path if app_cli_ok(path) else None


def find_cli(provider):
    """그 제공자의 CLI 경로, 없으면 None. 사용자가 깐 것이 먼저, 앱 전용 bin 은 마지막."""
    if provider == "claude":
        return _find_claude_cli()
    if provider == "codex":
        return _find_codex_cli()
    if provider == "gemini":
        return _find_agy_cli()
    return None


def _find_user_cli(provider):
    """사용자가 직접 깐 CLI(앱 전용 bin 밖) — 있으면 그것을 쓰고 받지 않는다."""
    found = find_cli(provider)
    if found and os.path.normcase(os.path.abspath(found)) == \
            os.path.normcase(os.path.abspath(app_cli_path(provider))):
        return None
    return found


# ── 무엇을 어디서 받는가 ──

def _cli_platform(system, machine):
    """(system, machine) → "mac-arm" | "mac-x64" | "win-x64", 지원하지 않으면 CliInstallError."""
    system = str(system or "")
    machine = str(machine or "").lower()
    if system == "Darwin" and machine in ("arm64", "aarch64"):
        return "mac-arm"
    if system == "Darwin" and machine in ("x86_64", "amd64"):
        return "mac-x64"
    if system == "Windows" and machine in ("amd64", "x86_64"):
        return "win-x64"
    raise CliInstallError("unsupported")


def _cli_get(http_get, url):
    """매니페스트 한 건 → bytes. 서버가 답하지 않으면 "network"."""
    try:
        body = http_get(url)
    except CliInstallError:
        raise
    except Exception:
        raise CliInstallError("network") from None
    if isinstance(body, str):
        body = body.encode("utf-8")
    if not isinstance(body, (bytes, bytearray)):
        raise CliInstallError("manifest")
    return bytes(body)


def _cli_json(body):
    try:
        obj = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise CliInstallError("manifest") from None
    if not isinstance(obj, dict):
        raise CliInstallError("manifest")
    return obj


def _cli_version(value):
    """버전 문자열 — 영문·숫자·`.`·`+`·`-` 만. 주소에 끼워 넣으므로 그 밖의 글자는 거절한다."""
    if not isinstance(value, str) or not _CLI_VERSION_RE.match(value) or ".." in value:
        raise CliInstallError("manifest")
    return value


def _cli_digest(value, length):
    if not (isinstance(value, str) and len(value) == length and _CLI_HEX_RE.match(value)):
        raise CliInstallError("manifest")
    return value.lower()


def _cli_https(value):
    if not (isinstance(value, str) and value.startswith("https://") and len(value) < 2048
            and not any(c.isspace() for c in value)):
        raise CliInstallError("manifest")
    return value


def cli_release_info(provider, http_get, system=None, machine=None):
    """공식 매니페스트에서 받을 파일을 정한다 → {"version", "url", "alg", "digest", "archive", "member"}.

    http_get(url) → bytes. 믿을 수 없는 매니페스트는 받기 전에 거절한다(CliInstallError "manifest"),
    서버가 답하지 않으면 "network", 지원하지 않는 플랫폼이면 서버에 묻지도 않고 "unsupported".

      · Claude Code: …/latest(버전) → …/{버전}/manifest.json 의 그 플랫폼 → …/{버전}/{플랫폼}/{binary}, SHA-256.
      · Codex: releases.openai.com 의 채널(답하지 않을 때만 GitHub 의 releases/latest) → 그 플랫폼의 단일
        CLI 자산과 그 digest(SHA-256). 아카이브 안의 한 엔트리가 실행 파일이다.
      · agy: 그 플랫폼의 매니페스트 → url 과 SHA-512. macOS 는 tar.gz 의 `antigravity`, Windows 는 exe 하나."""
    plat = _cli_platform(platform.system() if system is None else system,
                         platform.machine() if machine is None else machine)
    if provider == "claude":
        key, binary = {"mac-arm": ("darwin-arm64", "claude"), "mac-x64": ("darwin-x64", "claude"),
                       "win-x64": ("win32-x64", "claude.exe")}[plat]
        try:
            latest = _cli_get(http_get, CLAUDE_RELEASES_URL + "/latest").decode("ascii").strip()
        except UnicodeDecodeError:
            raise CliInstallError("manifest") from None
        version = _cli_version(latest)
        manifest = _cli_json(_cli_get(http_get, "%s/%s/manifest.json" % (CLAUDE_RELEASES_URL, version)))
        entry = (manifest.get("platforms") or {}).get(key) if isinstance(manifest.get("platforms"), dict) \
            else None
        if not isinstance(entry, dict) or entry.get("binary") != binary:
            raise CliInstallError("manifest")
        return {"version": version, "url": "%s/%s/%s/%s" % (CLAUDE_RELEASES_URL, version, key, binary),
                "alg": "sha256", "digest": _cli_digest(entry.get("checksum"), 64),
                "archive": None, "member": None}
    if provider == "codex":
        asset, member, archive = {
            "mac-arm": ("codex-aarch64-apple-darwin.tar.gz", "codex-aarch64-apple-darwin", "tar.gz"),
            "mac-x64": ("codex-x86_64-apple-darwin.tar.gz", "codex-x86_64-apple-darwin", "tar.gz"),
            "win-x64": ("codex-x86_64-pc-windows-msvc.exe.zip", "codex-x86_64-pc-windows-msvc.exe", "zip"),
        }[plat]
        try:
            body = _cli_get(http_get, CODEX_CHANNEL_URL)
        except CliInstallError as e:
            if e.kind != "network":
                raise
            body = _cli_get(http_get, CODEX_GITHUB_URL)
        release = _cli_json(body)
        tag = release.get("tag_name")
        if not isinstance(tag, str):
            raise CliInstallError("manifest")
        version = _cli_version(tag[len("rust-v"):] if tag.startswith("rust-v") else tag.lstrip("v"))
        assets = release.get("assets")
        found = [a for a in assets if isinstance(a, dict) and a.get("name") == asset] \
            if isinstance(assets, list) else []
        if len(found) != 1:
            raise CliInstallError("manifest")
        digest = found[0].get("digest")
        if not (isinstance(digest, str) and digest.startswith("sha256:")):
            raise CliInstallError("manifest")
        return {"version": version, "url": _cli_https(found[0].get("browser_download_url")),
                "alg": "sha256", "digest": _cli_digest(digest[len("sha256:"):], 64),
                "archive": archive, "member": member}
    if provider == "gemini":
        key = {"mac-arm": "darwin_arm64", "mac-x64": "darwin_amd64", "win-x64": "windows_amd64"}[plat]
        manifest = _cli_json(_cli_get(http_get, AGY_MANIFEST_URL + key + ".json"))
        win = plat == "win-x64"
        return {"version": _cli_version(manifest.get("version")), "url": _cli_https(manifest.get("url")),
                "alg": "sha512", "digest": _cli_digest(manifest.get("sha512"), 128),
                "archive": None if win else "tar.gz", "member": None if win else "antigravity"}
    raise CliInstallError("unsupported")


# ── 받기 ──

def _cli_http_get(url):
    """기본 http_get — 공식 매니페스트 한 건(작다). TLS 는 앱이 이미 쓰는 검증된 오프너를 그대로 쓴다."""
    req = urllib.request.Request(url, headers={"User-Agent": "ClaudePet", "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=CLI_HTTP_TIMEOUT) as resp:
        return resp.read(1 << 22)


def _cli_open(url):
    """기본 opener — 받을 파일의 응답(read(n)·close()·length)."""
    req = urllib.request.Request(url, headers={"User-Agent": "ClaudePet", "Accept": "*/*"})
    return urllib.request.urlopen(req, timeout=CLI_HTTP_TIMEOUT)


def _is_reparse_point(path):
    """Windows: path 가 재해석 지점(정션·심볼릭 링크)인가 — app_cli_ok 와 같은 기준. 없으면 False."""
    try:
        return bool(getattr(os.lstat(path), "st_file_attributes", 0) & 0x400)
    except (OSError, ValueError, TypeError):
        return False


def _cli_staging_dir():
    """앱 bin 안의 staging/ — 둘 다 0700 으로 만들어 돌려준다. 받는 파일과 최종 자리가 같은 볼륨이다."""
    bin_dir = app_cli_bin_dir()
    staging = os.path.join(bin_dir, "staging")
    for folder in (bin_dir, staging):
        os.makedirs(folder, mode=0o700, exist_ok=True)
        if os.path.islink(folder) or not os.path.isdir(folder):
            raise OSError("not a directory")
        if sys.platform != "win32":
            os.chmod(folder, 0o700)
        elif _is_reparse_point(folder):
            raise OSError("reparse point")        # 정션 — 다른 곳으로 이어진 폴더에 실행 파일을 쓰지 않는다
    return staging


def _cli_staging_new(mode=0o600):
    """staging 에 난수 이름의 새 파일을 만든다(O_EXCL) → (fd, 경로)."""
    staging = _cli_staging_dir()
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    for _ in range(8):
        path = os.path.join(staging, os.urandom(8).hex())
        try:
            return os.open(path, flags, mode), path
        except FileExistsError:
            continue
    raise OSError("no free staging name")


def _cli_unlink(path):
    try:
        if path:
            os.unlink(path)
    except OSError:
        pass


def cli_stage_download(url, alg, digest, opener, progress=None, cancel=None):
    """url 을 staging 의 새 파일로 받으며 해시한다 → 그 경로. 청크로 읽는다(수백 MB 를 메모리에 올리지 않는다).

    opener(url) → read(n)·close()·length 를 가진 응답. progress(받은 바이트, 전체 또는 None), cancel() → bool.
    해시가 다르면 "hash", 연결이 끊기면 "network", 취소면 "cancelled" — 어느 경우든 받던 파일은 지운다."""
    try:
        fd, path = _cli_staging_new()
    except OSError:
        raise CliInstallError("locked") from None
    resp = None
    done = False
    try:
        with os.fdopen(fd, "wb") as out:
            try:
                resp = opener(url)
            except CliInstallError:
                raise
            except Exception:
                raise CliInstallError("network") from None
            total = getattr(resp, "length", None)
            total = total if isinstance(total, int) and total > 0 else None
            h = hashlib.new(alg)
            got = 0
            while True:
                if cancel is not None and cancel():
                    raise CliInstallError("cancelled")
                try:
                    chunk = resp.read(CLI_DOWNLOAD_CHUNK)
                except Exception:
                    raise CliInstallError("network") from None
                if not chunk:
                    break
                h.update(chunk)
                out.write(chunk)
                got += len(chunk)
                if progress is not None:
                    progress(got, total)
        if total is not None and got != total:
            raise CliInstallError("network")
        if h.hexdigest().lower() != str(digest).lower():
            _dbg("cli install: hash mismatch")
            raise CliInstallError("hash")
        done = True
        return path
    except CliInstallError:
        raise
    except OSError:
        raise CliInstallError("network") from None
    finally:
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass
        if not done:
            _cli_unlink(path)


def cli_extract_one(archive_path, kind, member, dest_path):
    """아카이브에서 이름이 member 인 **한 엔트리만** 보통 파일로 dest_path 에 꺼낸다.

    통째로 푸는 호출은 쓰지 않는다 — 다른 엔트리(`..` 경로·절대 경로·링크)는 어디에도 풀리지 않는다.
    그 이름의 엔트리가 정확히 하나가 아니거나, 보통 파일이 아니거나(링크·폴더), 아카이브가 깨졌으면
    "archive" 이고 아무것도 남기지 않는다. 이름은 글자 그대로 비교한다(정규화하지 않는다)."""
    import tarfile
    import zlib
    wrote = False
    ok = False
    try:
        if kind == "tar.gz":
            with tarfile.open(archive_path, mode="r:gz") as tf:
                hits = [m for m in tf.getmembers() if m.name == member]
                if len(hits) != 1 or not hits[0].isreg():
                    raise CliInstallError("archive")
                src = tf.extractfile(hits[0])
                if src is None:
                    raise CliInstallError("archive")
                wrote = True
                with src, open(dest_path, "xb") as out:
                    shutil.copyfileobj(src, out, CLI_DOWNLOAD_CHUNK)
        elif kind == "zip":
            with zipfile.ZipFile(archive_path) as zf:
                hits = [i for i in zf.infolist() if i.filename == member]
                if len(hits) != 1 or hits[0].is_dir() or stat.S_ISLNK(hits[0].external_attr >> 16):
                    raise CliInstallError("archive")
                wrote = True
                with zf.open(hits[0]) as src, open(dest_path, "xb") as out:
                    shutil.copyfileobj(src, out, CLI_DOWNLOAD_CHUNK)
        else:
            raise CliInstallError("archive")
        ok = True
    except CliInstallError:
        raise
    except (tarfile.TarError, zipfile.BadZipFile, zlib.error, EOFError, OSError, ValueError,
            RuntimeError, NotImplementedError):
        raise CliInstallError("archive") from None
    finally:
        if wrote and not ok:
            _cli_unlink(dest_path)


# ── 코드 서명 ──

def _dn_values(subject, key):
    """인증서 주체("CN=…, O=\"A, B\", C=US")에서 key 의 값들. 따옴표 안의 쉼표는 값의 일부다."""
    parts, cur, quoted = [], [], False
    for ch in subject:
        if ch == '"':
            quoted = not quoted
            cur.append(ch)
        elif ch == "," and not quoted:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    out = []
    for part in parts:
        name, sep, value = part.strip().partition("=")
        if not sep or name.strip().upper() != key:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
            value = value[1:-1].replace('""', '"')
        out.append(value)
    return out


def authenticode_ok(provider, status, subject):
    """Windows: Authenticode 상태가 "Valid" 이고 서명 인증서 주체의 O 가 그 제공사와 **통째로** 같은가."""
    org = CLI_AUTHENTICODE_ORGS.get(provider)
    if org is None or status != "Valid" or not isinstance(subject, str):
        return False
    orgs = _dn_values(subject, "O")
    return bool(orgs) and all(o == org for o in orgs)


_WIN_AUTHENTICODE_PS = (
    "$s = Get-AuthenticodeSignature -LiteralPath $env:CLAUDEPET_SIGN_PATH; "
    "[Console]::Out.WriteLine([string]$s.Status); "
    "if ($s.SignerCertificate) { [Console]::Out.WriteLine($s.SignerCertificate.Subject) }")


def cli_signing_requirement(team):
    """macOS 코드 서명 요구 문자열 — Apple 사슬의 Developer ID Application 인증서이고 그 OU 가 team."""
    return ('=anchor apple generic and certificate 1[field.1.2.840.113635.100.6.2.6] exists '
            'and certificate leaf[field.1.2.840.113635.100.6.1.13] exists '
            'and certificate leaf[subject.OU] = "%s"' % team)


# 마지막 확인의 답 {제공자: "ok" | "mismatch"(다른 서명) | "unchecked"(확인하지 못함)} — 화면의 문구를 고른다.
_cli_sign_last = {}
_cli_sign_note = {}      # 그 확인에서 본 것(팀 ID·종료 코드·상태) — 로그와 CI 프로브용


def _cli_team_word(output):
    """codesign -dv 의 출력 → 로그에 적을 팀. 팀 ID 모양이 아니면 값을 옮기지 않는다."""
    found = [x.strip() for x in re.findall(r"^TeamIdentifier=(.*)$", output, re.M)]
    if len(found) != 1 or found[0] == "not set":
        return "none"
    return found[0] if re.match(r"^[A-Z0-9]{10}$", found[0]) else "other"


def _cli_signature_check(provider, path):
    """→ (답, 로그에 적을 것). 답은 _cli_sign_last 의 값. 로그에는 팀 ID·종료 코드·상태만 — 경로와 출력 원문은 없다."""
    if sys.platform == "darwin":
        team = CLI_TEAM_IDS.get(provider)
        if not team:
            return "unchecked", "no team"
        # 요구(-R)가 없으면 ad-hoc 서명도 통과하고, TeamIdentifier 줄은 ad-hoc 서명에도 써 넣을 수 있다.
        # Apple 이 발급한 Developer ID 사슬 + leaf 의 OU 가 그 제공사의 팀일 것을 **검증에** 건다.
        v = subprocess.run(["/usr/bin/codesign", "--verify", "--strict",
                            "-R", cli_signing_requirement(team), str(path)],
                           capture_output=True, **_tool_text(), timeout=CLI_SIGN_TIMEOUT)
        if v.returncode not in (0, 1, 3):             # 1 = 서명이 틀렸다, 3 = 요구에 맞지 않는다. 그 밖은 확인 실패
            return "unchecked", "codesign rc %s" % v.returncode
        d = subprocess.run(["/usr/bin/codesign", "-dv", str(path)],
                           capture_output=True, **_tool_text(), timeout=CLI_SIGN_TIMEOUT)
        seen = _cli_team_word((d.stderr or "") + "\n" + (d.stdout or ""))
        note = "codesign rc %s team %s want %s" % (v.returncode, seen, team)
        if v.returncode != 0:
            return "mismatch", note
        if d.returncode != 0:
            return "unchecked", note
        return ("ok" if seen == team else "mismatch"), note
    if sys.platform == "win32":
        # PSModulePath 는 지운다(어느 철자든): 앱이 PowerShell 7 에서 떴으면 그 값이 7 의 모듈 폴더를
        # 가리켜 powershell.exe(5.1)가 Get-AuthenticodeSignature 의 모듈을 읽지 못한다(실기기 2026-11-19).
        env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
        env["CLAUDEPET_SIGN_PATH"] = str(path)
        r = subprocess.run([_windows_powershell_exe(), "-NoProfile", "-NonInteractive", "-Command",
                            _WIN_AUTHENTICODE_PS],
                           capture_output=True, **_tool_text(), timeout=CLI_SIGN_TIMEOUT, env=env,
                           stdin=subprocess.DEVNULL, creationflags=_spawn_no_window_flags())
        lines = [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip()]
        if r.returncode != 0 or not lines:
            return "unchecked", "powershell rc %s" % r.returncode
        status = lines[0] if re.match(r"^[A-Za-z]{1,32}$", lines[0]) else "other"
        orgs = _dn_values(lines[1], "O") if len(lines) == 2 else []
        note = "status %s org %s" % (status, re.sub(r"[^\w .,&-]", "", orgs[0])[:64] if orgs else "none")
        return ("ok" if len(lines) == 2 and authenticode_ok(provider, lines[0], lines[1]) else "mismatch"), note
    return "unchecked", "platform"


def cli_signature_ok(provider, path):
    """받은 실행 파일의 코드 서명이 그 제공사의 것인가. 확인할 수 없으면 False(설치하지 않는다).

    macOS: `/usr/bin/codesign --verify --strict -R <요구>` 가 0 이고 TeamIdentifier 가 그 제공사의 팀.
    Windows: Authenticode 가 Valid 이고 주체의 O 가 그 제공사(authenticode_ok). 해시는 매니페스트 서버가
    내주는 값이라, 서버가 뚫렸을 때의 두 번째 방어선이 이것이다. 왜 False 인지는 _cli_sign_last 에 남긴다."""
    try:
        answer, note = _cli_signature_check(provider, path)
    except Exception as e:
        answer, note = "unchecked", type(e).__name__
    _cli_sign_last[provider], _cli_sign_note[provider] = answer, note
    if answer != "ok":
        _dbg("cli install: signature", provider, answer, note)
    return answer == "ok"


# ── 설치·갱신 ──

def _app_cli_meta_path(provider):
    return os.path.join(app_cli_bin_dir(), ".%s.json" % _CLI_EXE[provider])


def read_app_cli_meta(provider):
    """앱이 그 CLI 를 깔거나 갱신하며 남긴 메타 {"version", "checked"(초)}, 없으면 None.
    버전을 알려고 CLI 를 띄우지 않는다 — 이 파일에서 읽는다."""
    try:
        with open(_app_cli_meta_path(provider), encoding="utf-8") as f:
            obj = json.load(f)
    except (OSError, ValueError, KeyError):
        return None
    if not isinstance(obj, dict) or not isinstance(obj.get("version"), str):
        return None
    checked = obj.get("checked")
    return {"version": obj["version"],
            "checked": float(checked) if isinstance(checked, (int, float)) and not isinstance(checked, bool)
            else 0.0}


def _write_app_cli_meta(provider, version, checked):
    """메타를 staging 에 써서 바꿔 넣는다. 실패해도 설치는 된 것이다 — 다음 갱신 확인이 다시 받을 뿐이다."""
    staged = None
    try:
        fd, staged = _cli_staging_new()
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"version": version, "checked": float(checked)}, f)
        os.replace(staged, _app_cli_meta_path(provider))
        staged = None
    except OSError as e:
        _dbg("cli install: meta not written", type(e).__name__)
    finally:
        _cli_unlink(staged)


def _install_app_cli(provider, info, opener, progress, cancel):
    """info(cli_release_info 의 답)대로 받아 확인하고 앱 전용 bin 에 바꿔 넣는다 → 최종 경로.
    실패는 CliInstallError. 어느 경우든 staging 에 만든 것은 지운다."""
    made = []
    try:
        staged = cli_stage_download(info["url"], info["alg"], info["digest"], opener,
                                    progress=progress, cancel=cancel)
        made.append(staged)
        binary = staged
        if info.get("archive"):
            try:
                fd, binary = _cli_staging_new()
            except OSError:
                raise CliInstallError("locked") from None
            os.close(fd)
            os.unlink(binary)                 # 이름만 잡는다 — 꺼내는 쪽이 새로 만든다(O_EXCL)
            made.append(binary)
            cli_extract_one(staged, info["archive"], info["member"], binary)
        if cancel is not None and cancel():
            raise CliInstallError("cancelled")
        if sys.platform != "win32":
            os.chmod(binary, 0o755)
        else:
            # Authenticode 확인은 확장자로 파일 종류를 고른다 — 난수 이름 그대로면 서명을 읽지 못한다.
            os.rename(binary, binary + ".exe")
            binary += ".exe"
            made.append(binary)
        _cli_sign_last.pop(provider, None)
        try:
            signed = cli_signature_ok(provider, binary) is True
        except Exception as e:
            _dbg("cli install: signature check raised", type(e).__name__)
            _cli_sign_last[provider] = "unchecked"
            signed = False
        if not signed:
            raise CliInstallError("signcheck" if _cli_sign_last.get(provider) == "unchecked" else "signature")
        if cancel is not None and cancel():
            raise CliInstallError("cancelled")
        final = app_cli_path(provider)
        try:
            if os.path.islink(final) or os.path.isdir(final) or \
                    (sys.platform == "win32" and (_is_reparse_point(final)
                                                  or _is_reparse_point(os.path.dirname(final)))):
                raise CliInstallError("locked")
            os.replace(binary, final)         # 같은 볼륨(staging → bin) — 반쪽 파일이 보이지 않는다
        except PermissionError:
            raise CliInstallError("locked") from None     # Windows: 실행 중인 파일
        return final
    except CliInstallError:
        raise
    except OSError as e:
        _dbg("cli install: file error", type(e).__name__)
        raise CliInstallError("locked") from None
    finally:
        for path in made:
            _cli_unlink(path)


def install_cli(provider, http_get=None, opener=None, system=None, machine=None, progress=None,
                cancel=None):
    """그 제공자의 공식 CLI 를 앱 전용 bin 에 깐다 → (True, 경로) | (False, kind). 예외를 내지 않는다.

    사용자가 이미 깐 것이 있으면 서버에 묻지도 않고 그 경로를 돌려준다. 아무것도 실행하지 않는다
    (서명 확인의 codesign 만 뜬다)."""
    try:
        if provider not in CLI_PROVIDERS:
            return False, "unsupported"
        user = _find_user_cli(provider)
        if user:
            return True, user
        info = cli_release_info(provider, http_get or _cli_http_get, system=system, machine=machine)
        final = _install_app_cli(provider, info, opener or _cli_open, progress, cancel)
        _write_app_cli_meta(provider, info["version"], time.time())
        _dbg("cli install: done", provider)
        return True, final
    except CliInstallError as e:
        _dbg("cli install: failed", provider, e.kind)
        return False, e.kind
    except Exception as e:
        _dbg("cli install: failed", provider, type(e).__name__)
        return False, "network"


def app_cli_update_due(provider, now):
    """앱이 깐 그 CLI 의 새 버전을 지금 확인할 차례인가 — 앱이 깐 것이고(메타 + 앱 bin 의 파일), 사용자가
    따로 깐 것이 없고, 마지막 확인에서 하루가 지났을 때만."""
    meta = read_app_cli_meta(provider)
    if meta is None or _app_cli(provider) is None or _find_user_cli(provider):
        return False
    return not (0 <= now - meta["checked"] < CLI_UPDATE_SEC)


def update_app_cli(provider, http_get=None, opener=None, now=None, system=None, machine=None,
                   cancel=None):
    """앱이 깐 CLI 를 공식 최신 버전으로 바꾼다 → 바꿨으면 True. 예외를 내지 않는다.

    하루에 한 번 이하(app_cli_update_due), 버전이 메타와 다를 때만 설치와 같은 받기·확인으로 교체한다.
    사용자가 깐 CLI 는 건드리지 않는다. 바꿔 넣을 수 없으면(Windows 에서 실행 중 — 잠금) 그 주기는 조용히
    건너뛴다. 확인한 시각은 결과와 상관없이 남긴다 — 실패를 하루 안에 되풀이하지 않는다."""
    try:
        now = time.time() if now is None else now
        if provider not in CLI_PROVIDERS or not app_cli_update_due(provider, now):
            return False
        meta = read_app_cli_meta(provider)
        version, changed = meta["version"], False
        try:
            info = cli_release_info(provider, http_get or _cli_http_get, system=system, machine=machine)
            if info["version"] != meta["version"]:
                _install_app_cli(provider, info, opener or _cli_open, None, cancel)
                version, changed = info["version"], True
        except CliInstallError as e:
            _dbg("cli update: skipped", provider, e.kind)
        _write_app_cli_meta(provider, version, now)
        return changed
    except Exception as e:
        _dbg("cli update: failed", provider, type(e).__name__)
        return False


_cli_update_busy = {"on": False}


def start_app_cli_updates():
    """앱이 깐 CLI 들의 하루 한 번 갱신을 자기 데몬 스레드에서 돌린다(새로고침 워커가 부른다). 확인할
    차례인 것이 없으면 아무것도 띄우지 않는다. 한 번에 하나만."""
    if _cli_update_busy["on"]:
        return False
    now = time.time()
    due = [p for p in CLI_PROVIDERS if app_cli_update_due(p, now)]
    if not due:
        return False
    _cli_update_busy["on"] = True

    def work():
        try:
            for p in due:
                update_app_cli(p)
        finally:
            _cli_update_busy["on"] = False

    threading.Thread(target=work, daemon=True).start()
    return True


# ── 로그인 ──

def cli_login_argv(provider, path):
    """그 CLI 의 공식 로그인 명령. Gemini 는 보이는 창에서 `agy -p /usage --output-format json` 을 띄운다
    (start_gemini_login) — 로그인이 없으면 그 명령이 브라우저를 열고, 브라우저가 보여 준 코드를 진짜
    터미널에 붙여 넣어야 끝난다(Windows 실측 2026-11-19). 인자 없는 `agy`(TUI)는 대체 화면으로 바뀌어
    창 맨 위의 안내를 가린다."""
    if provider == "claude":
        return login_spawn_argv(path)
    if provider == "codex":
        return [path, "login"]
    return [path] + list(GEMINI_AGY_ARGS)


def cli_env(provider, path, base_env=None):
    """그 CLI 를 띄울 환경 — base_env(없으면 os.environ)의 **사본**. 앱의 환경은 바꾸지 않는다.

      · 모두: 못 쓸 SSL_CERT_FILE·SSL_CERT_DIR 을 뺀다(child_env — py2app 번들이 넣은 없는 경로).
      · gemini: SSH_* 를 지운다(있으면 agy 가 토큰을 파일에 둔다), AGY_CLI_DISABLE_AUTO_UPDATE=1.
        조회용 env(_agy_env)와 달리 가짜 open 을 PATH 에 넣지 않는다 — 로그인에서는 브라우저가 떠야 한다.
      · 앱 전용 bin 의 claude: DISABLE_AUTOUPDATER=1, DISABLE_INSTALLATION_CHECKS=1 — 앱이 깐 것은 앱이
        갱신한다(update_app_cli). 사용자가 깐 claude 에는 넣지 않는다."""
    env = child_env(base_env)
    if provider == "gemini":
        for key in [k for k in env if k.upper() in ("SSH_CLIENT", "SSH_TTY", "SSH_CONNECTION")]:
            env.pop(key, None)
        env["AGY_CLI_DISABLE_AUTO_UPDATE"] = "1"
    elif provider == "claude":
        try:
            ours = os.path.normcase(os.path.abspath(str(path))) == \
                os.path.normcase(os.path.abspath(app_cli_path("claude")))
        except (OSError, ValueError, TypeError):
            ours = False
        if ours:
            env["DISABLE_AUTOUPDATER"] = "1"
            env["DISABLE_INSTALLATION_CHECKS"] = "1"
    return env


def gemini_link_state():
    """Gemini(agy) 의 연결 상태 — 기억해 둔 것만 본다(아무것도 띄우지 않는다).

      "connected"   읽었다(또는 일시 실패 동안 직전 값을 보여 주고 있다).
      "unreadable"  로그인 정보가 있고 agy 가 로그인을 요구하지 않았는데 지금 못 읽었다(네트워크·서버·시간 초과).
      "cert"        같은 상태인데 까닭이 인증서 오류다.
      "login"       로그인 정보가 없거나 agy 가 로그인을 요구했다 — **[로그인] 이 뜨는 유일한 상태**(TOK-61).
      "unknown"     아직 모른다(확인 전·읽는 중, 또는 로그인 정보를 확인할 수 없었다).

    1.2.0 은 "마지막 조회 성공"만 봐서, 로그인돼 있는데 조회가 인증서 오류로 실패한 사용자에게 [로그인] 을
    띄웠다. 대표님: "이미 로그인되어있으면 … 로그인이 왜 필요해! 그냥 바로 로딩되서 가져와야지!"."""
    c = _gemini_cache
    if GEMINI_STATUS.get("auth_error"):
        return "login"
    err = GEMINI_STATUS.get("last_error")
    if c.get("ok_t") is not None and (err is None or c.get("rows")):
        return "connected"
    if c.get("login") is True and err in _GEMINI_TRANSIENT:
        return "cert" if c.get("cause") == "cert" else "unreadable"
    return "unknown"


def cli_logged_in(provider):
    """그 제공자에 로그인돼 있는가 — 창이 뜰 수 없는 확인만. False 일 때만 [로그인] 이 뜬다.
    로그인 정보가 남아 있어도 서버가 거절한 상태(auth_error)면 아니다: 그때는 [로그인] 이 떠야 한다.

    claude: claude_token_present. codex: auth.json 의 토큰. gemini: gemini_link_state 가 "connected" 이거나
    "unreadable"/"cert"(로그인 정보가 있고 agy 가 로그인을 요구하지 않았다 — 네트워크·인증서 오류로 못 읽은
    것은 로그인할 일이 아니다). agy 는 로그아웃해도 키체인 항목을 남기므로, 항목만 있고 아직 한 번도 띄워
    보지 않았으면 False("unknown" — 설정 줄은 "확인 중" 을 보여 주며 바로 읽는다)."""
    try:
        if provider == "claude":
            return bool(claude_token_present()) and not OAUTH_STATUS.get("auth_error")
        if provider == "codex":
            # 토큰 파일이 있어도 서버가 거절했으면(만료) 연결된 것이 아니다 — 사용량을 읽을 수 없다.
            return bool(read_codex_token(codex_auth_path())) and not CODEX_STATUS.get("auth_error")
        if provider == "gemini":
            return gemini_link_state() in ("connected", "unreadable", "cert")
    except Exception as e:
        _dbg("cli login: state unknown", provider, type(e).__name__)
    return False


def _cli_login_cwd():
    """로그인 CLI 가 뜰 빈 전용 폴더(복구 스폰과 같은 자리)."""
    path = recovery_cli_cwd()
    os.makedirs(path, exist_ok=True)
    return path


def _cli_kill_tree(proc):
    """우리가 띄운 로그인 CLI 와 그 자식들을 끝내고 거둔다."""
    try:
        if proc.poll() is None:
            if sys.platform == "win32":
                subprocess.run([_windows_system32("taskkill.exe"), "/PID", str(proc.pid), "/T", "/F"],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=15,
                               creationflags=_spawn_no_window_flags())
            else:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except OSError:
                    proc.kill()
    except Exception as e:
        _dbg("cli login: kill failed", type(e).__name__)
    try:
        proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
            proc.wait(timeout=5)
        except Exception:
            pass


def _run_codex_login(path, cancel):
    """`codex login` 을 터미널 없이 띄워 끝까지 지켜본다. 브라우저는 codex 가 연다."""
    if cli_logged_in("codex"):
        return "already"          # 그 명령은 시작하자마자 기존 토큰을 지운다 — **유효한** 로그인만 지킨다
    try:
        how = ({"creationflags": _spawn_no_window_flags()} if sys.platform == "win32"
               else {"start_new_session": True})
        proc = subprocess.Popen(cli_login_argv("codex", path), stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                cwd=_cli_login_cwd(), env=cli_env("codex", path), **how)
    except Exception as e:
        _dbg("cli login: codex did not run", type(e).__name__)
        return "failed"
    deadline = time.monotonic() + CLI_LOGIN_TIMEOUT_SEC["codex"]
    ended = None
    while proc.poll() is None:
        if cancel is not None and cancel():
            ended = "cancelled"
            break
        if time.monotonic() >= deadline:
            ended = "timeout"
            break
        time.sleep(0.1)
    if ended is not None:
        # 먼저 codex 에게 끝내라고 한다(로컬 콜백 서버의 /cancel), 그 뒤에 트리를 끝낸다.
        try:
            with urllib.request.urlopen(CODEX_LOGIN_CANCEL_URL, timeout=2):
                pass
        except Exception:
            pass
        _cli_kill_tree(proc)
        _dbg("cli login: codex", ended)
        return ended
    rc = proc.returncode
    _dbg("cli login: codex rc", rc)
    if rc != 0:
        return "denied"
    # 여기서는 토큰만 본다 — 직전의 거절 표시(auth_error)는 run_ai_connect 가 성공 뒤에 지운다.
    return "ok" if read_codex_token(codex_auth_path()) else "failed"


def _claude_login_marker():
    """Claude Code 로그인 저장소의 지문 (키체인 항목이 있는가, 그 mdat, 자격증명 파일의 서명) — 비밀값을
    읽지 않는다(`-w`·`-g` 없는 find-generic-password, 파일은 stat 만). 모르는 것은 None 으로 둔다."""
    present, mdat = None, None
    if sys.platform == "darwin":
        try:
            r = subprocess.run(["security", "find-generic-password", "-s", "Claude Code-credentials"],
                               capture_output=True, **_tool_text(), timeout=GEMINI_SECURITY_TIMEOUT)
            if r.returncode == 0:
                m = _GEMINI_MDAT_RE.search(r.stdout or "")
                present, mdat = True, (m.group(1) if m else None)
            elif r.returncode == 44:
                present = False
        except Exception as e:
            _dbg("cli login: claude marker unknown", type(e).__name__)
    try:
        sig = _credentials_sig()
    except Exception:
        sig = None
    return (present, mdat, sig)


def _run_claude_login(path, cancel=None):
    """Claude 는 기존의 떼어 낸 job 경로로 — CLI 가 우리 자식이 아니다(_run_refresh_job).
    [취소]는 바로 먹는다: 대기 루프가 cancel 을 보고 job 을 내린다("cancelled"). 기한을 넘기면 "timeout"."""
    if cli_logged_in("claude"):
        return "already"
    before = _claude_login_marker()
    outcome = {}
    out = _run_refresh_job(login_spawn_argv(path), LOGIN_JOB_LABEL, "login",
                           CLI_LOGIN_TIMEOUT_SEC["claude"], cancel=cancel, outcome=outcome)
    if outcome.get("ended") == "cancelled":
        return "cancelled"
    if claude_token_present():
        return "ok"
    after = _claude_login_marker()
    if after != before and (after[0] or after[2]):
        return "ok"               # 키체인 사용자: 토큰은 아직 읽지 않았지만 CLI 가 항목을 다시 썼다
    if outcome.get("ended") == "timeout":
        return "timeout"
    _dbg("cli login: claude left no token; spawned", out is not None)
    return "failed"


def _gemini_read_now(cancel=None):
    """Gemini 사용량을 **지금** 한 번 읽는다(60초 하한과 무관하게) — 사용자가 [로그인] 을 눌렀을 때의 확인.
    새로고침 스레드가 읽는 중이면 끝나기를 기다렸다가 읽는다. 취소되면 읽지 않고 False."""
    deadline = time.monotonic() + GEMINI_AGY_TIMEOUT + 5
    while _gemini_refresh.get("busy") and time.monotonic() < deadline:
        if cancel is not None and cancel():
            return False
        time.sleep(0.1)
    _gemini_refresh["busy"] = True
    try:
        _gemini_cache.update(t=0.0, click=True, click_check=True)
        fetch_gemini_usage()
    finally:
        _gemini_refresh["busy"] = False
    return True


def _gemini_login_precheck(marker, cancel=None):
    """로그인 창을 띄워도 되는가 → None(띄운다) | "already" | "unreadable" | "cancelled" (TOK-61).

    **로그인 정보가 있으면, agy 가 로그인을 요구한 경우가 아닌 한 창을 띄우지 않는다.**
      · 로그인 정보가 없다(항목도 폴백 파일도 없다), 또는 있는지 알 수 없다 → 띄운다. agy 는 띄우지 않는다.
      · agy 가 이미 로그인을 요구했고 지문이 그때 그대로다 → 띄운다(로그인 안 된 agy 를 또 띄우지 않는다).
      · 그 밖(로그인 정보가 있다) → 숨은 조회를 한 번 해 본다: 읽히면 "already", agy 가 로그인을 요구하면
        띄우고, 다른 이유(네트워크·인증서·서버)로 실패하면 "unreadable" — 설정 줄이 그 오류를 보여 준다."""
    if not _gemini_marker_logged_in(marker):
        return None
    failed = _gemini_cache.get("auth_failed_marker")
    if GEMINI_STATUS.get("auth_error") and failed is not None and failed == marker:
        return None
    if not _gemini_read_now(cancel):
        return "cancelled"
    state = gemini_link_state()
    if state == "connected":
        return "already"
    if state == "login":
        return None
    return "unreadable"


def _run_gemini_login(cancel, on_window=None):
    """보이는 창에서 agy 를 띄우고(start_gemini_login) 로그인 지문이 **바뀔 때까지** 기다린다. 띄우기 전에
    _gemini_login_precheck 가 막을 수 있다 — 로그인돼 있으면 창 없이 "already"/"unreadable" 로 끝난다.

    앱은 agy 를 직접 띄우지 않고, 창을 닫지 않고, 코드를 다루지 않는다. 끝나는 길은 셋: 지문이 바뀌었다
    ("ok"), 사용자가 취소했다("cancelled"), GEMINI_LOGIN_HINT_SEC 이 지났다("timeout" — "다시 시도" 안내로
    바뀔 뿐 창은 그대로 둔다; 그 뒤에 로그인을 마치면 조회 경로의 지문 확인이 알아챈다)."""
    rules = _gemini_edge_rules()
    before = _gemini_login_marker(rules)
    held = _gemini_login_precheck(before, cancel)
    if held is not None:
        return held
    if on_window is not None:
        on_window()
    start_gemini_login()
    start = time.monotonic()
    next_check = start + min(GEMINI_LOGIN_POLL_SEC, 0.5)
    while True:
        if cancel is not None and cancel():
            return "cancelled"
        now = time.monotonic()
        if now - start >= GEMINI_LOGIN_HINT_SEC:
            return "timeout"
        if now >= next_check:
            next_check = now + GEMINI_LOGIN_POLL_SEC
            marker = _gemini_login_marker(rules)
            if marker is not None:
                if before is None:
                    before = marker           # 처음에는 몰랐다 — 지금 본 것을 기준으로 삼는다
                elif marker != before and _gemini_marker_logged_in(marker):
                    return "ok"
        time.sleep(0.1)


def run_cli_login(provider, cancel=None, on_window=None):
    """그 제공자의 공식 로그인을 한 번 → "ok" | "already" | "denied" | "timeout" | "cancelled" | "failed" |
    "not_installed" | "unreadable"(Gemini 만 — 로그인돼 있는데 지금 사용량을 못 읽었다; 창을 띄우지 않았다).
    끝날 때까지 막힌다 — 메인 스레드에서 부르지 않는다. 예외를 내지 않는다. on_window: Gemini 의 로그인
    창을 실제로 띄우기 직전에 한 번 불린다(그 전까지는 확인 중이다)."""
    try:
        path = find_cli(provider)
        if not path:
            return "not_installed"
        if provider == "claude":
            return _run_claude_login(path, cancel)
        if provider == "codex":
            return _run_codex_login(path, cancel)
        if provider == "gemini":
            return _run_gemini_login(cancel, on_window)
    except Exception as e:
        _dbg("cli login: failed", provider, type(e).__name__)
    return "failed"


# ── 설정 "AI 연결" ──

_AI_FAIL_REASONS = ("unsupported", "manifest", "network", "hash", "archive", "signature", "signcheck",
                    "locked", "denied", "timeout", "failed")


def new_ai_job():
    """한 제공자의 설치·로그인 진행 상태. phase: None | "download" | "verify" | "login" | "failed"."""
    return {"phase": None, "pct": None, "reason": None}


def ai_connect_detail(provider):
    """ai_connect_row 에 넘길 덧붙임 → None | (kind, 오류 글자 또는 None). 기억해 둔 것만 본다.

    Gemini 만 낸다: ("unreadable" | "cert", agy 가 낸 오류의 끝쪽) — 로그인돼 있고 지금 못 읽었다;
    ("checking", None) — agy 는 있고 로그인 정보를 아직 확인하지 않았거나, 있는 것을 알고 첫 조회를 기다린다."""
    if provider != "gemini":
        return None
    state = gemini_link_state()
    if state in ("unreadable", "cert"):
        return state, _gemini_cache.get("error_text")
    if state == "unknown" and GEMINI_STATUS.get("last_error") != "not_installed" and (
            _gemini_cache.get("login") is True or not _gemini_cache.get("check_t")):
        return "checking", None
    return None


def gemini_row_refresh():
    """설정 창이 열려 있는 동안(1초마다 불린다) Gemini 를 자기 스레드에서 읽게 한다 → 시작했으면 True.

    Gemini 를 필에서 숨겼으면 주 새로고침은 agy 를 띄우지 않는다 — 그래도 "AI 연결" 줄은 로그인돼 있는지
    알아야 한다([로그인] 을 잘못 띄우지 않으려면). 얼마나 자주 띄우는지는 fetch_gemini_usage 가 정한다
    (자동 5분, 실패 뒤 60초, 로그인 안 됨이면 띄우지 않는다). 연결된 뒤에는 아무것도 하지 않는다."""
    if sys.platform not in ("darwin", "win32"):
        return False
    if gemini_link_state() == "connected" or _gemini_refresh.get("busy"):
        return False
    now = time.monotonic()
    if now - _gemini_refresh.get("row_t", -1e9) < GEMINI_ROW_KICK_SEC:
        return False
    _gemini_refresh["row_t"] = now
    _gemini_refresh["busy"] = True

    def work():
        try:
            fetch_gemini_usage()
        except Exception as e:
            _dbg("gemini row refresh: failed", type(e).__name__)
        finally:
            _gemini_refresh["busy"] = False

    threading.Thread(target=work, daemon=True).start()
    return True


def ai_connect_row(provider, installed, logged_in, job=None, detail=None):
    """설정 "AI 연결" 의 한 줄 → {"status", "button", "pct", "hint", "error"} (TR 키, 버튼은 없으면 None;
    error 는 그대로 보여 줄 오류 글자 또는 None). 순수.

    쉬는 상태: 설치 안 됨 [설치] → 로그인 필요 [로그인] → 연결됨(버튼 없음 — Codex 는 로그인 명령이 기존
    토큰을 지운다). 진행 중: 받는 중 n% / 확인 중 / 로그인 안내 + [취소]. 실패: 짧은 이유 + [다시 시도].
    detail(ai_connect_detail): 연결됐지만 지금 못 읽으면 "연결됨 · 지금은 사용량을 못 읽음" + 그 오류(버튼
    없음 — 로그인할 일이 아니다); 로그인 정보를 확인하는 중이면 "확인 중"(버튼 없음)."""
    row = {"status": None, "button": None, "pct": None, "hint": "ai_hint_" + provider, "error": None}
    phase = (job or {}).get("phase")
    kind, error = detail if isinstance(detail, tuple) and len(detail) == 2 else (None, None)
    if logged_in:
        if kind in ("unreadable", "cert"):
            row.update(status="ai_unreadable", error=error,
                       hint="ai_hint_cert" if kind == "cert" else "ai_hint_unreadable")
        else:
            row["status"] = "ai_connected"
    elif phase == "download":
        row.update(status="ai_downloading", button="ai_btn_cancel", pct=(job or {}).get("pct"))
    elif phase == "verify":
        row.update(status="ai_verifying", button="ai_btn_cancel")
    elif phase == "login":
        if provider == "gemini":
            row.update(status="ai_login_paste", button="ai_btn_cancel", hint="ai_gemini_guide")
        else:
            row.update(status="ai_login_browser", button="ai_btn_cancel")
    elif phase == "failed":
        reason = (job or {}).get("reason")
        row.update(status="ai_fail_" + (reason if reason in _AI_FAIL_REASONS else "failed"),
                   button="ai_btn_retry")
        if reason in ("signature", "signcheck"):
            row["hint"] = "ai_hint_" + reason            # 사용자가 고칠 수 없는 것 — 무엇을 하면 되는지를 그 자리에
    elif installed and kind == "checking":
        row["status"] = "ai_verifying"
    elif installed:
        row.update(status="ai_need_login", button="ai_btn_login")
    else:
        row.update(status="ai_not_installed", button="ai_btn_install")
    return row


def ai_connect_text(row):
    """ai_connect_row 의 줄 → (상태 글자, 버튼 글자 또는 None, 안내 글자) — 지금 언어로."""
    status = t(row["status"])
    if row["status"] == "ai_downloading":
        pct = row.get("pct")
        status = status.replace("{pct}", "%d" % pct if isinstance(pct, (int, float)) else "…")
    hint = t(row["hint"])
    if row.get("error"):
        hint += " " + t("ai_hint_error").replace("{err}", str(row["error"]))
    return status, (t(row["button"]) if row.get("button") else None), hint


def run_ai_connect(provider, job, cancel=None):
    """[설치]/[로그인] 한 번: 없으면 받고, 이어서 로그인 창까지 → 결과 문자열. 메인 스레드 밖에서 부른다.

    job(dict)에 진행 상태를 적는다 — 화면이 그것을 읽는다. 실패하면 거기서 멈추고 이유를 남긴다(로그인을
    스스로 다시 띄우지 않는다). 취소는 실패가 아니다 — 원래 상태로 돌아간다. 성공하면 세 제공자의
    사용량을 바로 다시 받게 한다."""
    def finish(result, failed=None):
        if failed:
            job.update(phase="failed", pct=None, reason=failed)
        else:
            job.update(phase=None, pct=None, reason=None)
        return result

    try:
        if not find_cli(provider):
            job.update(phase="download", pct=None, reason=None)

            def progress(done, total):
                if total:
                    pct = int(done * 100 // total)
                    job.update(phase="verify" if done >= total else "download", pct=min(100, pct))

            ok, res = install_cli(provider, progress=progress, cancel=cancel)
            if not ok:
                return finish(res, None if res == "cancelled" else res)
        if cli_logged_in(provider):
            return finish("already")
        if provider == "gemini":
            # 창을 띄우기 전에 로그인돼 있는지부터 본다 — 그동안은 "확인 중", 창이 뜰 때 "붙여 넣으세요".
            job.update(phase="verify", pct=None, reason=None)
            res = run_cli_login(provider, cancel=cancel,
                                on_window=lambda: job.update(phase="login", pct=None, reason=None))
        else:
            job.update(phase="login", pct=None, reason=None)
            res = run_cli_login(provider, cancel=cancel)
        if res in ("ok", "already"):
            _oauth_cache["t"] = 0.0
            _codex_cache["t"] = 0.0
            _gemini_cache["auth_failed_marker"] = None
            request_gemini_refresh()
            stale_claude = False
            if res == "ok":
                # 방금 로그인했다 — 직전 실패가 남긴 표시를 지워 줄이 바로 "연결됨"이 되고 바로 읽게 한다.
                if provider == "gemini":
                    _gemini_cache["t"] = 0
                    _gemini_cache["ok_t"] = time.time()
                    GEMINI_STATUS["auth_error"] = False
                    GEMINI_STATUS["last_error"] = None
                elif provider == "codex":
                    CODEX_STATUS["auth_error"] = False
                elif provider == "claude":
                    stale_claude = bool(_oauth_token_cache.get("next_retry") or _oauth_token_cache.get("declined")
                                        or OAUTH_STATUS.get("auth_error"))
                    _oauth_token_cache["next_retry"] = 0
                    _oauth_token_cache["declined"] = False
                    OAUTH_STATUS["auth_error"] = False
            out = finish(res)
            if stale_claude:
                # 직전 401 의 쿨다운·거절 표시가 새 토큰 읽기를 막고 있었다 — 여기서 한 번 읽어 푼다.
                # (막힌 것이 없었으면 다음 새로고침이 읽는다. 호출자가 끝나자마자 새로고침을 건다.)
                try:
                    fetch_exact_usage()
                except Exception as e:
                    _dbg("ai connect: read after login failed", type(e).__name__)
            return out
        if res in ("cancelled", "unreadable"):
            # "unreadable": 로그인돼 있는데 지금 못 읽었다 — 실패가 아니다. 줄이 그 오류를 보여 준다.
            return finish(res)
        return finish(res, res if res in _AI_FAIL_REASONS else "failed")
    except Exception as e:
        _dbg("ai connect: failed", provider, type(e).__name__)
        return finish("failed", "failed")


def _ai_job_begin(provider, job):
    """일을 시작하는 순간의 단계 표시 — CLI 가 있으면 확인(Gemini)·로그인, 없으면 받는 중."""
    found = find_cli(provider)
    job.update(phase=("verify" if provider == "gemini" else "login") if found else "download",
               pct=None, reason=None)


def start_ai_connect(provider, job, cancel=None, done=None):
    """run_ai_connect 를 데몬 스레드에서 돌린다 → 시작했으면 True. 그 제공자의 일이 이미 돌고 있으면
    (받는 중·확인 중·로그인 중) 아무것도 하지 않는다 — 두 번 눌러도 한 번만 받는다."""
    if job.get("phase") in ("download", "verify", "login"):
        return False
    _ai_job_begin(provider, job)

    def work():
        result = run_ai_connect(provider, job, cancel=cancel)
        if done is not None:
            try:
                done(result)
            except Exception as e:
                _dbg("ai connect: callback failed", type(e).__name__)

    threading.Thread(target=work, daemon=True).start()
    return True


# ─────────────── 첫 실행 화면 — 쓰는 AI 고르기 (TOK-49) ───────────────
# 설정 파일이 없을 때(처음 켠 것) 한 번 "쓰는 AI 를 고르세요" 창을 띄운다. 고른 AI 는 필 표시 설정
# (show_claude / show_codex / show_gemini)이 되고, 아직 연결되지 않은 AI 는 설정의 "AI 연결"과 같은
# 흐름(run_ai_connect)으로 **하나씩 차례로** 설치·로그인한다 — 브라우저·창이 한꺼번에 뜨지 않게.
# 진행 상황(받는 중·로그인 기다림·완료·실패와 다시 시도)은 설정 창의 "AI 연결" 칸이 보여 준다.
# 창을 [나중에]·X 로 닫아도 다시 묻지 않는다(FIRST_RUN_KEY). 기존 사용자는 설정 파일이 있으므로 보지 않는다.
FIRST_RUN_KEY = "onboarded"
FIRST_RUN_SHOW_KEYS = (("claude", "show_claude"), ("codex", "show_codex"), ("gemini", "show_gemini"))
FIRST_RUN_W, FIRST_RUN_H = 520, 384
# (이름, 종류, TR 키, x, 위에서 잰 아래 끝, 폭, 높이) — AppKit 좌표로 바꾸면 y = FIRST_RUN_H − top.
# Windows 는 위에서 잰 위 끝(top − h)을 쓴다. 두 포트가 이 표만 읽는다(first_run_rect).
FIRST_RUN_LAYOUT = (
    ("title", "head", "first_title", 20, 40, 480, 22),
    ("lead", "lead", "first_lead", 20, 112, 480, 64),
    ("claude", "check", "first_claude", 20, 144, 480, 22),
    ("claude_hint", "note", "first_hint_claude", 40, 182, 460, 36),
    ("codex", "check", "first_codex", 20, 214, 480, 22),
    ("codex_hint", "note", "first_hint_codex", 40, 252, 460, 36),
    ("gemini", "check", "first_gemini", 20, 284, 480, 22),
    ("gemini_hint", "note", "first_hint_gemini", 40, 322, 460, 36),
    ("later", "button", "first_later", 290, 368, 100, 30),
    ("start", "button", "first_start", 400, 368, 100, 30),
)


def first_run_rect(name):
    """첫 실행 창 위젯 하나의 (x, y, 폭, 높이) — AppKit 좌표(y 는 아래에서)."""
    for n, _kind, _key, x, bottom, w, h in FIRST_RUN_LAYOUT:
        if n == name:
            return (x, FIRST_RUN_H - bottom, w, h)
    raise KeyError(name)


def config_file_exists():
    """설정 파일이 있는가 — 첫 실행 판단(first_run_due)에 넘긴다."""
    return os.path.exists(CONFIG_PATH)


def first_run_due(cfg, config_exists):
    """처음 켠 것인가 → 첫 실행 창을 띄울지. 설정 파일이 이미 있으면(기존 사용자) 띄우지 않는다.

    앱이 뜬 **직후**(아무것도 쓰기 전)에 한 번 판단한다 — 창이 뜨기 전에 위치·크기 저장이 파일을
    만들어도 판단이 바뀌지 않게."""
    if config_exists:
        return False
    return not config_bool((cfg or {}).get(FIRST_RUN_KEY), False)


def first_run_defaults(installed, logged_in):
    """처음 체크해 둘 AI — 이 컴퓨터에 CLI 가 있거나 로그인돼 있는 것. 아무것도 없으면 Claude 하나."""
    picks = {p: bool((installed or {}).get(p) or (logged_in or {}).get(p)) for p in CLI_PROVIDERS}
    if not any(picks.values()):
        picks["claude"] = True
    return picks


def first_run_updates(chosen):
    """설정에 얹을 값. chosen 이 None 이면 [나중에]: 표시 설정은 그대로 두고, 다시 묻지 않게만 적는다."""
    updates = {FIRST_RUN_KEY: True}
    if chosen is not None:
        for provider, key in FIRST_RUN_SHOW_KEYS:
            updates[key] = bool(chosen.get(provider))
    return updates


def first_run_queue(chosen, logged_in):
    """설치·로그인할 차례 — 고른 것 중 아직 연결되지 않은 것만, CLI_PROVIDERS 순서로."""
    return [p for p in CLI_PROVIDERS
            if (chosen or {}).get(p) and not (logged_in or {}).get(p)]


def apply_first_run(chosen, cfg, apply_fn=None):
    """첫 실행 창의 답을 저장하고 반영한다 → 저장했으면 True. 디스크 기록이 성공한 뒤에야 cfg 를 바꾼다."""
    ok, merged = merge_config_updates(first_run_updates(chosen))
    if not ok:
        return False
    cfg.clear()
    cfg.update(merged)
    if apply_fn is not None:
        apply_fn(cfg)
    return True


def start_first_run_connects(queue, jobs, cancels, done=None):
    """first_run_queue 의 차례를 데몬 스레드 하나에서 **하나씩** 돌린다 → 시작했으면 True.

    앞 것이 끝나야(성공·실패·취소) 다음 것을 시작한다. 그 사이 사용자가 설정 줄에서 같은 제공자를
    직접 시작했으면(이미 돌고 있으면) 건너뛰고, 취소한 제공자도 건너뛴다. 실패해도 다음으로 간다 —
    실패한 줄에는 이유와 [다시 시도]가 남는다. 자동으로 다시 시도하지 않는다."""
    queue = [p for p in queue if p in jobs]
    if not queue:
        return False

    def work():
        for provider in queue:
            job = jobs[provider]
            cancel = (cancels or {}).get(provider)
            if job.get("phase") in ("download", "verify", "login"):
                continue
            if cancel is not None and cancel():
                continue
            _ai_job_begin(provider, job)
            result = run_ai_connect(provider, job, cancel=cancel)
            if done is not None:
                try:
                    done(result)
                except Exception as e:
                    _dbg("first run: callback failed", type(e).__name__)

    threading.Thread(target=work, daemon=True).start()
    return True


# ─────────────── Codex 세션 로그 (급증 감지 전용) ───────────────
# 사용자 결정 2026-10-05: "그럼 코덱스도 로그로 급증감지가 되어야겠지". Codex CLI 가 이
# 컴퓨터에 남기는 세션 로그를 **읽기만** 하고, 숫자만 꺼낸다(본문·경로·세션 id 는 어디에도
# 남기지 않는다 — CLAUDE.md Privacy). 필의 Codex 숫자는 여전히 서버 값이다.
#
# 한 줄의 모양(Codex CLI 가 쓰는 것):
#   {"type": "event_msg", "timestamp": ISO,
#    "payload": {"type": "token_count",
#                "info": {"last_token_usage": {...}, "total_token_usage": {...}}}}
# info 가 null 인 줄은 건너뛴다.

def codex_sessions_root(env=None, home=None):
    """Codex 세션 로그 루트. codex_auth_path 와 같은 루트 규칙(CODEX_HOME, 없으면 홈의 .codex)."""
    return os.path.join(os.path.dirname(codex_auth_path(env=env, home=home)), "sessions")


def _weigh_codex_usage(usage):
    """last_token_usage → (total, noncache), 못 쓰는 줄이면 None.

    Claude 와 같은 비율: (input − cached)×1(음수면 0) + cached×0.1 + cache_write×1.25 +
    output×5. reasoning_output_tokens 는 **더하지 않는다** — output 에 이미 포함된 값으로
    보이지만 그것은 관측이지 보장이 아니므로, 이중 계산을 피하는 보수적 선택이다.
    noncache = total − cached×0.1. 칸 하나라도 수가 아니면(문자열·bool·nan·inf·음수)
    그 줄 전체를 버린다(_weigh_usage 와 같은 원칙).
    """
    if not isinstance(usage, dict):
        return None
    vals = [_usage_number(usage, k) for k in ("input_tokens", "cached_input_tokens",
                                              "cache_write_input_tokens", "output_tokens")]
    if None in vals:
        return None
    inp, cached, cw, out = vals
    noncache = max(0, inp - cached) * 1.0 + cw * 1.25 + out * 5.0
    total = noncache + cached * 0.1
    if not math.isfinite(total):
        return None
    return total, noncache


def parse_codex_entries(since, root=None):
    """since 이후 Codex 토큰 이벤트 → [(timestamp, total, "codex", noncache)], 시각 순.

    중복: 같은 파일 안에서 total_token_usage.total_tokens 가 같은 이벤트는 한 번만 센다
    (Codex 는 같은 token_count 를 두 번 쓰는 일이 있다). 파일이 다르면 다른 세션이다.
    시각 필터를 **먼저** 적용하고 그다음 중복 집합을 본다 — 창 밖 이벤트가 키를 선점하면
    창 안의 같은 이벤트가 사라진다(JSONL 불변식 3과 같은 이유). 못 쓰는 줄도 키를 잡기
    전에 버린다. 파일 mtime 은 프리필터일 뿐이고 레코드 시각이 진짜 기준이다(불변식 6).
    """
    root = codex_sessions_root() if root is None else root
    entries = []
    files = skipped = 0
    if not os.path.isdir(root):
        return entries
    for path in glob.glob(os.path.join(root, "**", "*.jsonl"), recursive=True):
        try:
            if datetime.fromtimestamp(os.path.getmtime(path), tz=timezone.utc) < since:
                continue
            files += 1
            seen = set()
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    # 대부분의 줄은 메시지·도구 호출이다. 해석하기 전에 문자열로 거른다 —
                    # 결과는 같고(token_count 이벤트는 그 글자를 반드시 품는다) 비용만 준다.
                    if '"token_count"' not in line:
                        continue
                    line = line.strip()
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        skipped += 1
                        continue
                    if not isinstance(obj, dict) or obj.get("type") != "event_msg":
                        continue
                    payload = obj.get("payload")
                    if not isinstance(payload, dict) or payload.get("type") != "token_count":
                        continue
                    info = payload.get("info")
                    if not isinstance(info, dict):
                        continue                  # info: null — 아직 셀 것이 없다
                    ts_raw = obj.get("timestamp")
                    if not isinstance(ts_raw, str) or not ts_raw:
                        continue
                    try:
                        ts = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
                    except ValueError:
                        continue
                    if ts.tzinfo is None or ts < since:
                        continue
                    weighed = _weigh_codex_usage(info.get("last_token_usage"))
                    if weighed is None:
                        skipped += 1
                        continue
                    total, noncache = weighed
                    if total <= 0:
                        continue
                    tot = info.get("total_token_usage")
                    key = tot.get("total_tokens") if isinstance(tot, dict) else None
                    if isinstance(key, bool) or not isinstance(key, (int, float)):
                        key = None                # 키가 없으면 중복 판단 불가 → 그대로 집계
                    if key is not None:
                        if key in seen:
                            continue
                        seen.add(key)
                    entries.append((ts, total, "codex", noncache))
        except OSError:
            continue
    entries.sort(key=lambda e: e[0])
    _dbg("codex logs: files", files, "rows", len(entries), "skipped", skipped)
    return entries


def codex_spikes(entries, now, learned=None, mult=None):
    """Codex 급증 → {"codex_session": bool, "codex_weekly": bool}.

    Claude 와 같은 창(직전 5분 burn, 그 앞 25분 활동 버킷 평균)과 같은 규칙(is_spike).
    burn 은 noncache. 학습값이 없는 레인은 언제나 False 다.
    """
    learned = LEARNED_LIMITS if learned is None else learned
    if mult is None:
        try:
            mult = float(RUNTIME.get("spike_mult", 1.0)) or 1.0
        except (TypeError, ValueError):
            mult = 1.0
    burn, base = _burn_windows(entries or (), now)
    return {lane: is_spike(burn, base, learned.get(lane), SPIKE_BASE[lane], mult)
            for lane in ("codex_session", "codex_weekly")}


def learn_server_limits(oauth_rows, codex_rows, entries, codex_entries, learned=None,
                        model_kw=None, claude_fetch=None, codex_fetch=None,
                        claude_cache=None, codex_cache=None):
    """서버 행(사용률·리셋 시각)과 같은 창의 로그로 레인별 급증 한도를 학습한다(사양 §3.3).

    Claude: 세션 행 → "session"(5시간), 주간 행 → "weekly"(7일), model_kw 패밀리의 모델별 행 →
    "opus"(7일, 그 모델의 엔트리만). Codex: codex_session / codex_weekly 행 → 같은 이름의 레인,
    창 길이는 서버가 준 limit_window_seconds(codex_window_seconds). 분류마다 첫 행만 쓴다.
    리셋 시각이 없는 행은 배우지 않는다 — 창의 시작을 정할 수 없다.

    claude_fetch / codex_fetch: 그 서버 응답을 가리키는 키(캐시된 응답의 조회 시각). 직전
    학습 때와 같은 키면 그 제공자는 건너뛴다 — 30초 새로고침이 180초 캐시의 같은 행에 EMA 를
    몇 번이고 다시 걸지 않게(2026-10-05 2차). None 이면 언제나 배운다(--report 같은 1회 호출).
    키는 learned 안의 _LEARN_FETCH_SLOT 에 제공자별로 남는다(레인 이름과 겹치지 않는다).

    claude_cache / codex_cache: 그 행을 꺼낸 사용량 캐시. 주면 행이 **지금** 캐시에 있는 바로 그 객체일
    때만 배운다. 워커는 조회한 뒤 로그를 읽고서야 여기에 오므로, 그 사이 다른 조회(로그인 직후의 직접
    호출 등)가 캐시를 바꿨거나 이 조회의 저장이 거절됐으면 행과 claude_fetch 는 다른 응답의 것이다.
    그때는 배우지도 키를 적지도 않는다(새 응답은 뒤의 패스가 배운다). 학습 키에는 캐시의 ok_id 도
    넣는다 — 같은 time.time() 값에 시작한 두 응답을 가른다. None 이면 따지지 않는다(--report).
    """
    learned = LEARNED_LIMITS if learned is None else learned
    seen = learned.setdefault(_LEARN_FETCH_SLOT, {})

    def fresh(provider, rows, key, cache, field):
        if cache is not None:
            ok_id = cache.get("ok_id")          # 아래 확인보다 먼저 읽는다
            if cache.get(field) is not rows:
                return False
        if key is None:
            return True
        if cache is not None:
            key = (key, ok_id)
        if provider in seen and seen[provider] == key:
            return False
        seen[provider] = key
        return True

    if not fresh("claude", oauth_rows, claude_fetch, claude_cache, "gauges"):
        oauth_rows = None
    if not fresh("codex", codex_rows, codex_fetch, codex_cache, "rows"):
        codex_rows = None
    done = set()
    for row in oauth_rows or ():
        try:
            label, pct, reset = row[0], row[1], row[2]
        except (TypeError, IndexError):
            continue
        cls = claude_gauge_class(str(label))
        if cls == "model":
            low = str(label).lower()
            if not model_kw or model_kw not in low:
                continue
            lane, kw = "opus", model_kw
        elif cls in ("session", "weekly"):
            lane, kw = cls, None
        else:
            continue
        if lane in done:
            continue
        done.add(lane)
        learn_lane(learned, lane, pct, reset, CLAUDE_LANE_WINDOWS[lane], entries, kw)
    for row in codex_rows or ():
        try:
            lane, pct, reset = row[0], row[1], row[2]
        except (TypeError, IndexError):
            continue
        if lane not in CODEX_LANE_WINDOWS or lane in done:
            continue
        done.add(lane)
        learn_lane(learned, lane, pct, reset, codex_window_seconds(lane), codex_entries)
    return learned


# ─────────────── 자동 업데이트 (GitHub 릴리즈) ───────────────

def _ver_tuple(v):
    out = []
    for part in str(v).split("."):
        num = "".join(ch for ch in part if ch.isdigit())
        out.append(int(num) if num else 0)
    return tuple(out)


# 아키텍처별 '정확한 파일명' 허용 목록. 거르는 폴백이 아니라 이름을 못 박는다.
# Intel(x86_64)에서 도는 건 universal 뿐이라 arm 전용 zip 으로 내려가면 안 된다
# — 받아서 깔고 나서야 실행이 안 된다. 목록에 없는 이름(diagnostics.zip 등)은
# 앱이 아니므로 어떤 경우에도 업데이트가 되지 않는다.
UPDATE_ASSET_NAMES = {
    "arm64": ("claudepet.zip", "claudepet-universal.zip"),
    "x86_64": ("claudepet-universal.zip",),
}


def select_update_asset(assets, machine):
    """릴리즈 자산 목록에서 이 기기에 설치 가능한 것 하나 → (url, name, arch).

    고를 게 없거나 고르면 안 되는 상황이면 None. 무엇을 왜 골랐는지 호출부에서
    그대로 볼 수 있도록 이름과 아키텍처를 함께 돌려준다.
    """
    allowed = UPDATE_ASSET_NAMES.get(str(machine))
    if not allowed:
        # 모르는 아키텍처에 arm/universal 을 찍어 주는 건 추측이다.
        print(f"[update] rejected: unknown architecture ({machine!r})")
        return None
    by_name = {}
    for a in assets or ():
        name = (a.get("name") or "").strip().lower()
        if name not in allowed:
            continue
        if name in by_name:
            # 두 자산이 같은 허용 이름으로 정규화되면 어느 쪽이 진짜인지 알 수
            # 없다. 임의로 하나를 집는 건 선택이 아니라 추측이다.
            print(f"[update] rejected: two assets normalize to {name!r}")
            return None
        by_name[name] = a.get("browser_download_url") or ""
    for name in allowed:
        url = by_name.get(name)
        if not url:
            continue
        parts = urllib.parse.urlparse(url)
        if parts.scheme != "https" or not parts.netloc:
            # 평문 HTTP 는 중간에서 바꿔치기할 수 있다. 서명 검사가 뒤에 있어도
            # 여기서 막는다 — 받지 않는 게 가장 싸다.
            print(f"[update] rejected: {name} is not served over https")
            return None
        return (url, name, str(machine))
    return None


def _no_update_choice(status):
    """받을 게 없다고 끝나는 경로. 지난 번 고른 자산 기록은 지우고 나간다.

    남겨 두면 '이번에 고른 것'과 '예전에 골랐던 것'을 구분할 수 없다 — 진단을
    보는 쪽에서 이미 지나간 선택을 지금 것으로 읽는다.
    """
    _upd_cache["choice"] = None
    return (status, None, None)


def check_github_update():
    """최신 릴리즈 확인 → (status, tag, url).

    status 는 셋 중 하나:
      'update'  새 버전 있음 — tag, url 둘 다 값이 있다.
      'current' 최신임      — tag, url 은 None.
      'failed'  확인 실패    — tag, url 은 None. (네트워크/파싱 오류, 받을 zip 없음)
    호출부는 'failed' 일 때 재확인 쿨다운을 찍지 않는다. 예전에는 실패도 성공과
    구분되지 않아, 한 번 실패하면 6시간 내내 다시 확인하지 않았다.
    """
    try:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest",
            headers={"Accept": "application/vnd.github+json",
                     "User-Agent": "claude-pet"})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.loads(r.read().decode())
        tag = (data.get("tag_name") or "").lstrip("vV")
        if not tag:
            return _no_update_choice("failed")
        if _ver_tuple(tag) <= _ver_tuple(APP_VERSION):
            return _no_update_choice("current")
        import platform
        chosen = select_update_asset(data.get("assets", []), platform.machine())
        # 새 버전인데 이 기기에서 쓸 zip 이 없으면 설치가 불가능하다
        # → 실패로 보고(쿨다운을 태우지 않고) 다음에 다시 확인한다.
        if not chosen:
            return _no_update_choice("failed")
        url, name, arch = chosen
        # 고른 근거를 남긴다. 반환값 모양은 호출부가 의존하므로 건드리지 않고,
        # '무엇을 왜 골랐는지'는 여기로 뺀다.
        _upd_cache["choice"] = {"asset": name, "arch": arch, "url": url,
                                "tag": tag}
        print(f"[update] asset={name} arch={arch}")
        return ("update", tag, url)
    except Exception:
        return _no_update_choice("failed")


# ─────────── 사용량 새로고침 세대 (겹친 요청 정리) ───────────
# 저장 직후처럼 새로고침이 겹치면, 먼저 시작해 늦게 끝난 요청이 새 결과를
# 덮어써 "방금 보정한 값이 옛 값으로 되돌아" 보였다. 요청마다 세대 번호를 받고,
# 커밋 시점에 여전히 최신 세대일 때만 state 에 반영한다.

# 세대 발급과 커밋은 같은 잠금 아래에서 통째로 일어나야 한다. 확인과 반영이
# 나뉘어 있으면, 옛 워커가 "내 세대가 최신"까지 통과한 뒤 반영하기 직전에 새
# 워커가 끼어들어 먼저 반영해 버리고, 그 위를 옛 결과가 덮어쓴다.
_refresh_lock = threading.RLock()


def begin_refresh_generation(state):
    with _refresh_lock:
        gen = int(state.get("refresh_generation") or 0) + 1
        state["refresh_generation"] = gen
        return gen


def commit_refresh_result(state, generation, values):
    """generation 이 아직 최신이면 values 를 state 에 반영하고 True."""
    with _refresh_lock:
        if generation != state.get("refresh_generation"):
            return False
        state.update(values)
        return True


def start_usage_refresh(state, work):
    """사용량 새로고침 work() 를 백그라운드에서 **한 번에 하나만** 돌린다. 새로 띄웠으면 True (#44).

    돌고 있는 동안의 요청은 띄우지 않고 '한 번 더' 표시만 남긴다. 몇 번을 요청했든, 돌던 work 가 끝나면
    (예외로 끝나도) 정확히 한 번 더 부른다 — 워커가 쌓이지 않고 요청도 사라지지 않는다.
    세대 번호는 work 가 **시작할 때 스스로** 받는다. 건너뛴 틱은 세대를 올리지 않으므로 느린 패스의
    결과도 반영되고, 설정 저장처럼 세대를 올리는 요청만 돌던 패스의 결과를 버리게 한다.
    """
    with _refresh_lock:
        if state.get("usage_refresh_running"):
            state["usage_refresh_again"] = True
            return False
        state["usage_refresh_running"] = True
        state["usage_refresh_again"] = False

    def release():
        with _refresh_lock:
            state["usage_refresh_running"] = False

    def run():
        try:
            while True:
                try:
                    work()
                except Exception as e:      # 한 번의 실패가 뒤따를 패스를 없애지 않는다
                    print(f"[refresh] failed: {type(e).__name__}", file=sys.stderr)
                # 표시 확인과 잠금 해제는 한 잠금 안에서 — 그 사이의 요청이 사라지지 않게.
                with _refresh_lock:
                    if not state["usage_refresh_again"]:
                        state["usage_refresh_running"] = False
                        return
                    state["usage_refresh_again"] = False
        except BaseException:
            release()
            raise

    try:
        threading.Thread(target=run, daemon=True).start()
    except BaseException:       # 스레드를 못 만들었는데 잠금이 남으면 새로고침이 영영 멈춘다
        release()
        raise
    return True


# 두 경로를 '한 번에' 맞바꾼다(renamex_np + RENAME_SWAP). mv 두 번으로 바꾸면
# 그 사이에 설치 경로가 잠깐 비고, 하필 거기서 죽으면 사용자에게는 앱이 아예
# 없다. 교환에는 그 틈이 없다 — 어느 순간에 보아도 설치 경로에는 옛 앱이거나
# 새 앱이 있다. 셸에는 이 기능이 없어 번들에 동봉된 python 으로 부른다.
_EXCHANGE_PY = (
    "import ctypes,ctypes.util,sys;"
    "l=ctypes.CDLL(ctypes.util.find_library('c'),use_errno=True);"
    "f=l.renamex_np;"
    "f.argtypes=[ctypes.c_char_p,ctypes.c_char_p,ctypes.c_uint];"
    "sys.exit(0 if f(sys.argv[1].encode(),sys.argv[2].encode(),2)==0 else 1)"
)


# 우리가 만든 '그 객체'만 지운다 — 이름이 아니라 (dev,ino) 로, 그리고 경로
# 문자열이 아니라 열어 둔 fd 로.
#
# 셸의 `stat` + `rm -rf` 는 이 일을 할 수 없다. 그 두 줄은 검사와 사용이 갈라진
# 전형적인 check-then-act 이고, 창은 이론이 아니다: stat 이 신원을 확인한 뒤
# rm 이 그 '이름'을 다시 해석하기 전에 그 자리가 남의 트리로 바뀌면, rm -rf 는
# 확인받은 적 없는 트리를 통째로 지운다. 게다가 rm 은 내려가는 도중의 각 하위
# 디렉터리에 대해서도 같은 검사를 하지 않는다 — 트리 중간의 한 폴더만 바꿔치기
# 해도 그 아래가 전부 사라진다. 신원 대조를 '지우기 직전'으로 옮기는 것만으로는
# 부족하고, 대조한 그 객체를 손에 든 채로 지워야 한다.
#
# 그래서 이 프로그램은:
#   - 부모를 O_NOFOLLOW|O_DIRECTORY 로 열고, 자식도 O_NOFOLLOW 로 연 뒤
#     fstat 으로 신원을 확인한다(경로를 다시 해석하지 않는다),
#   - 내려갈 때마다 lstat 으로 본 신원과 실제로 연 fd 의 신원이 같은지 보고,
#     다르면 **그 아래로 내려가지 않는다** — 바꿔치기된 트리를 재귀 삭제하는
#     일은 일어나지 않는다,
#   - 모든 삭제는 dir_fd 기준(unlinkat/rmdir at)이라 이름이 뒤늦게 바뀌어도
#     우리가 연 그 디렉터리 안에서만 일어난다,
#   - 어디서든 어긋나면 **남긴다.** 남은 폴더는 다음에 지울 수 있지만, 남의
#     트리를 지운 것은 되돌릴 수 없다. 실패는 언제나 '지우지 않음'으로 접힌다.
#
# **독립 실행이다 — 설치된 옛 소스를 import 하지 않는다.** 이 코드가 도는
# 시점에는 옛 번들이 이미 옮겨졌거나 교체되었을 수 있어서, `import claude_pet`
# 은 그 자리에 지금 있는 무엇이든(혹은 아무것도 아닌 것을) 불러오게 된다.
# 필요한 것은 표준 모듈 세 개뿐이고, 전부 시작하자마자 불러 둔다.
#
# 인자: argv[1] 지울 경로, argv[2] "dev,ino" 형식의 기대 신원.
# 종료 코드 0 은 '그 객체를 지웠다', 그 밖의 모든 값은 '지우지 않았다'.
_DISCARD_PY = """
import os, stat, sys

O_DIR = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY


def ident(st):
    return "%d,%d" % (st.st_dev, st.st_ino)


def purge(dfd):
    # dfd 는 '신원을 이미 확인한' 디렉터리다. 그 안의 이름만 다룬다.
    for name in os.listdir(dfd):
        st = os.lstat(name, dir_fd=dfd)
        if stat.S_ISDIR(st.st_mode):
            fd = os.open(name, O_DIR, dir_fd=dfd)
            try:
                # 열어서 얻은 것이 방금 lstat 으로 본 그것인가. 아니면 남의
                # 트리다 — 내려가지 않고 통째로 실패한다.
                if ident(os.fstat(fd)) != ident(st):
                    raise OSError("identity changed under traversal")
                purge(fd)
            finally:
                os.close(fd)
            os.rmdir(name, dir_fd=dfd)
        else:
            # 심볼릭 링크도 여기로 온다. unlink 는 링크를 따라가지 않는다.
            os.unlink(name, dir_fd=dfd)


def discard(path, want):
    if not want:
        return 1
    name = os.path.basename(path)
    if not name or name in (".", ".."):
        return 1
    parent = os.path.dirname(path) or "/"
    pfd = os.open(parent, O_DIR)
    try:
        st = os.lstat(name, dir_fd=pfd)
        if not stat.S_ISDIR(st.st_mode):
            # O_NONBLOCK 을 같이 준다 — 그 자리에 FIFO 가 있으면 O_RDONLY 만으로
            # 는 여는 데서 영영 멈춘다.
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                         dir_fd=pfd)
            try:
                if ident(os.fstat(fd)) != want:
                    return 1
                os.unlink(name, dir_fd=pfd)
            finally:
                os.close(fd)
            return 0
        fd = os.open(name, O_DIR, dir_fd=pfd)
        try:
            if ident(os.fstat(fd)) != want:
                return 1
            purge(fd)
        finally:
            os.close(fd)
        # 마지막 이름을 지우기 직전에 한 번 더 연다. 비우는 동안에도 이름은
        # 우리 것이 아니었으므로, 방금 비운 그것이 아직 거기 있을 때만 rmdir
        # 한다. rmdir 은 '비어 있는 디렉터리'만 지우므로, 이 대조까지 통과한
        # 뒤에 바뀌더라도 사라질 수 있는 것은 빈 디렉터리 하나뿐이다.
        fd = os.open(name, O_DIR, dir_fd=pfd)
        try:
            if ident(os.fstat(fd)) != want:
                return 1
            os.rmdir(name, dir_fd=pfd)
        finally:
            os.close(fd)
        return 0
    finally:
        os.close(pfd)


try:
    rc = discard(sys.argv[1], sys.argv[2])
except Exception:
    # 무엇이 어긋났든 결론은 하나다: 지우지 않는다.
    rc = 1
sys.exit(rc)
"""


# 같은 APP 을 건드리는 업데이터는 한 번에 하나만. 이름을 다르게 짓는 것으로는
# 부족하다 — 그건 '경로 충돌'만 막고, 두 거래가 검사·교체·확인·정리 사이를
# 서로 끼어드는 것은 그대로 둔다. 잠금은 fd 를 셸이 들고 있는 동안 유지되므로
# 프로세스가 죽으면(SIGKILL 포함) 커널이 놓아 준다. O_EXCL 잠금 파일이었다면
# 죽은 주인의 흔적이 영영 남아, 그걸 걷어내려면 pid/mtime 추측이 필요해지고
# 그 추측이 다시 경합을 만든다 — 설정 저장 쪽에서 이미 같은 이유로 flock 을
# 쓴다.
#
# 잠금은 '셸이 아니라 파이썬에서' 잡는다. 이게 이 파일에서 가장 여러 번 틀렸던
# 자리라 이유를 남긴다.
#
# 셸에서 `exec 9>"$LOCK"` 로 잡으면 두 가지를 할 수 없다.
#
#  1. O_NOFOLLOW. /bin/sh 의 리다이렉션에는 그런 게 없다. 잠금 경로는 앱 이름에서
#     그대로 나와 완전히 예측 가능하므로, 그 자리에 심볼릭 링크를 미리 놓아 두면
#     `9>` 는 링크를 따라가 '대상 파일을 0바이트로 자른다'. 즉 경합을 막으려고
#     넣은 장치가, 공격자 한 명과 동시성 0 으로 남의 파일을 지우는 도구가 된다.
#     막으려던 경합은 업데이터 둘이 겹쳐야 일어난다 — 훨씬 비싼 쪽을 새로 만든
#     셈이다.
#  2. 연 뒤에 그 fd 의 정체를 확인하는 일. O_NOFOLLOW 는 '무엇을 따라갔는가'만
#     막고 '무엇을 얻었는가'는 말해 주지 않는다. 그 자리에 FIFO·장치 파일·
#     디렉터리·남의 소유 파일이 있으면 각각 다른 방식으로 잠금이 무력해진다
#     (FIFO 는 열다가 영영 멈출 수도 있다). 그래서 fstat 으로 '지금 손에 든
#     그 fd' 가 우리가 만든 평범한 파일인지 본다. 경로를 미리 검사하는 것은
#     같은 일이 아니다 — 검사한 경로와 연 객체가 같다는 보장이 없다.
#
# 파이썬 쪽은 둘 다 할 수 있고, 거래가 시작되는 자리도 원래 여기다.
# 잠긴 fd 는 pass_fds 로 교체 셸에 그대로 물려주므로, 잠금은 검사·교체·확인·
# 정리 전체를 덮고 그 셸이 죽으면(SIGKILL 포함) 커널이 놓아 준다. O_EXCL 잠금
# 파일이었다면 죽은 주인의 흔적이 영영 남아, 그걸 걷어내려면 pid/mtime 추측이
# 필요해지고 그 추측이 다시 경합을 만든다 — 설정 저장 쪽에서 이미 같은 이유로
# flock 을 쓴다.
# 잠금 뿌리도 '이름'이 아니라 '열어 둔 그 폴더'로 들고 있는다.
#
# 잎(잠금 파일)에만 신원을 걸면 뿌리에서 무너진다. 거래 A 가 잠금을 잡은 뒤
# 누가 캐시 폴더를 rename 하고 같은 이름으로 새 폴더를 만들면, 거래 B 는 그
# **새** 폴더 안의 **다른** 파일을 flock 하고 통과한다 — 두 업데이터가 서로를
# 전혀 보지 못한 채 같은 앱을 교체한다. 직렬화 장치가 있는 채로 직렬화만
# 사라지는 형태다.
#
# 그래서 확인을 통과한 뿌리 디렉터리 fd 를 프로세스가 사는 동안 들고 있고,
# 이후의 모든 잠금은 경로를 다시 해석하지 않고 그 fd 기준으로(openat) 연다.
# 이름이 바뀌어도 우리는 계속 처음 그 폴더의 같은 잎을 잡으므로 flock 이 실제로
# 부딪친다.
#
# **범위를 분명히 해 둔다: 이것은 한 프로세스 안에서만 성립한다.** 뿌리가
# 바뀐 뒤에 새로 뜬 프로세스는 새 폴더를 열고 새 잎을 잡는다. 그 갈래를 막으려면
# '이름으로 열지 않고도 같은 객체에 닿는 안정된 앵커'가 필요한데, 사용자 홈
# 아래에는 그런 자리가 없다(무엇이든 rename 할 수 있다). 프로세스 밖의 이
# 창은 남겨 둔 채, 프로세스 안의 갈래는 닫는 쪽을 골랐다.
_LOCK_ROOT = {"path": None, "fd": None}
_LOCK_ROOT_MUTEX = threading.Lock()


def _lock_root_fd(root, fresh=False):
    """확인을 통과한 잠금 뿌리의 디렉터리 fd. 못 믿으면 None.

    같은 경로에 대해 한 번 열어 확인한 fd 를 계속 쓴다. fresh=True 면 들고 있던
    것을 버리고 다시 연다 — 그 폴더가 실제로 사라졌을 때만 쓴다.
    """
    with _LOCK_ROOT_MUTEX:
        if not fresh and _LOCK_ROOT["path"] == root and _LOCK_ROOT["fd"] is not None:
            return _LOCK_ROOT["fd"]
        # 자리를 만드는 것은 '실제로 잠글 때'인 여기뿐이다. 경로를 계산하는 쪽은
        # 아무것도 만들지 않는다 — 그 구분이 없으면 잠금 경로를 들여다보기만 하는
        # 코드까지 폴더를 만들어 버린다.
        try:
            os.makedirs(root, mode=0o700, exist_ok=True)
        except OSError:
            pass                # 못 만들면 아래 open 이 실패하고 fail-closed 다
        # O_NOFOLLOW 로 한 번 열고, 연 fd 를 fstat 으로 확인한다. 경로를 미리
        # 검사하는 것은 같은 일이 아니다 — 검사한 경로와 연 객체가 같다는 보장이
        # 없다.
        try:
            dfd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError:
            print("[update] refused: the update lock directory is not a plain "
                  "directory we can own")
            return None
        try:
            dst = os.fstat(dfd)
        except OSError:
            os.close(dfd)
            return None
        if (not stat.S_ISDIR(dst.st_mode)
                or dst.st_uid != os.geteuid()
                or dst.st_mode & (stat.S_IWGRP | stat.S_IWOTH)):
            print("[update] refused: the update lock directory is not a "
                  "private directory we own")
            os.close(dfd)
            return None
        old = _LOCK_ROOT["fd"]
        _LOCK_ROOT["path"], _LOCK_ROOT["fd"] = root, dfd
        if old is not None:
            try:
                os.close(old)   # 뿌리는 한 번에 하나만 들고 있는다
            except OSError:
                pass
        return dfd


def _note_lock_reason(reason, word):
    """실패 이유를 담을 리스트가 주어졌을 때만 한 낱말을 덧붙인다."""
    if reason is not None:
        reason.append(word)


def _acquire_update_lock(app_path, reason=None):
    """업데이트 거래 잠금을 잡는다 → 잠긴 fd, 못 잡으면 None.

    None 은 '다른 업데이터가 진행 중' 또는 '잠금 경로를 믿을 수 없음' 둘 다를
    뜻한다. 둘 다 이번 업데이트를 하지 않는 것이 옳은 답이라, 인앱 갈래는
    구분하지 않는다.

    reason 에 리스트를 주면 실패한 이유를 한 낱말로 덧붙인다 — "busy"(다른
    업데이터가 들고 있다) 또는 "untrusted"(자리를 믿을 수 없다). 이 구분이
    필요한 곳은 그 둘을 서로 다른 종료 상태로 알려야 하는
    --with-update-lock 하나뿐이고, 그래서 두 번째 잠금 경로를 만드는 대신
    이 통로를 여기에 냈다. reason 이 None 이면 동작은 이전과 같다.
    """
    lock = _update_lock_path(app_path)
    root, name = os.path.dirname(lock), os.path.basename(lock)
    for fresh in (False, True):
        dfd = _lock_root_fd(root, fresh=fresh)
        if dfd is None:
            _note_lock_reason(reason, "untrusted")
            return None
        try:
            # O_NONBLOCK 은 FIFO·장치 파일에서 open 자체가 매달리는 것을 막는다.
            # 정규 파일에는 아무 영향이 없다.
            fd = os.open(name,
                         os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW
                         | os.O_NONBLOCK,
                         0o600, dir_fd=dfd)
        except OSError as e:
            # O_CREAT 를 주고도 ENOENT 라면 잎이 아니라 '들고 있던 뿌리'가
            # 사라졌다는 뜻이다(지워졌다). 그때만 다시 연다 — 그 외의 실패는
            # 링크였거나(ELOOP) 열 수 없는 무언가였다는 뜻이고, 어느 쪽이든
            # 진행하지 않는다. 이 구분이 없으면 '수상해서 거절'이 '다시 열어
            # 통과'로 바뀌어 위의 보장이 사라진다.
            if e.errno == errno.ENOENT and not fresh:
                continue
            print("[update] refused: the update lock path is not a plain file "
                  "we can own")
            _note_lock_reason(reason, "untrusted")
            return None
        return _lock_verified_fd(fd, reason=reason)
    _note_lock_reason(reason, "untrusted")
    return None


def _lock_verified_fd(fd, reason=None):
    """열려 있는 fd 를 확인하고 잠근다 → 성공하면 fd, 아니면 None(+닫는다).

    reason 은 _acquire_update_lock 의 것과 같다.
    """
    ok = False
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            print("[update] refused: the update lock is not a regular file")
            _note_lock_reason(reason, "untrusted")
            return None
        if st.st_uid != os.geteuid():
            print("[update] refused: the update lock is owned by another user")
            _note_lock_reason(reason, "untrusted")
            return None
        if st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            print("[update] refused: the update lock is writable by others")
            _note_lock_reason(reason, "untrusted")
            return None
        # 여기서만 잠근다. 위 확인을 통과하지 못한 fd 에 잠금을 걸면 '무엇을
        # 직렬화하고 있는지 모르는 잠금'이 된다.
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            # 대개 다른 업데이터가 이미 들고 있다는 뜻이다(EWOULDBLOCK).
            _note_lock_reason(reason, "busy")
            return None
        ok = True
        return fd
    finally:
        # 잠그지 못하고 나가는 모든 경로에서 fd 를 닫는다. 열어 둔 채 돌아가면
        # 새로고침마다 fd 가 하나씩 쌓여, 업데이트를 못 하는 앱이 결국 fd 를
        # 다 써 버린다.
        if not ok:
            os.close(fd)


def _lock_root_ident():
    """지금 들고 있는 잠금 뿌리 fd 가 가리키는 '그 폴더'의 "dev,ino". 없으면 "".

    경로로 lstat 을 다시 하지 않는다. 그 이름이 지금도 우리가 잠근 그 폴더라는
    보장은 없고, 이 값은 '지워도 되는 것'을 정하는 데 쓰인다 — 이름으로 물어
    이름으로 지우면 대조하는 의미가 없다. fd 는 이름이 아니라 폴더 그 자체를
    잡고 있으므로 여기서 나온 값은 우리가 잠근 그 객체의 것이다.

    빈 문자열은 '모른다'는 뜻이고, 받는 쪽(완전 삭제 셸의 discard)은 모르는
    것을 지우지 않는다.
    """
    with _LOCK_ROOT_MUTEX:
        fd = _LOCK_ROOT["fd"]
    if fd is None:
        return ""
    ident = _ident_of_fd(fd)
    return "" if ident is None else "%d,%d" % ident


# 우리가 소유한 캐시 폴더. UNINSTALL_PATHS 에 이미 들어 있어서 완전 삭제가
# 통째로 지운다 — 잠금 파일을 여기 두면 '이 파일을 지워도 되는가'라는 질문이
# 아예 생기지 않는다.
UPDATE_LOCK_DIR = "~/Library/Caches/me.yeongyu.claudepet"


def _update_lock_path(app_path):
    """이 APP 의 업데이트 거래를 직렬화하는 잠금 파일. APP 하나당 하나.

    번들 '안'에 두지 않는 이유는 분명하다 — 교체는 번들을 통째로 맞바꾸므로
    안에 두면 거래 도중에 잠금 파일이 다른 파일로 바뀐다.

    한동안은 설치본 '옆'(예: /Applications/.claudepet-update-….lock)에 두었는데,
    그 자리는 공개된 데다 이름이 완전히 예측 가능하다. 그래서 그 이름에 이미
    무언가 있을 때 '우리 잠금인지 남의 파일인지' 구분할 방법이 없었고, 완전
    삭제가 그걸 지워도 되는지도 대답할 수 없었다. 두 질문 모두 '우리가 소유한
    자리'에 두면 사라진다: 여기 있는 파일은 우리가 만든 것이고, 지우는 것도
    우리 것을 지우는 것이다. 남의 예측 가능한 이름을 두고 소유권을 다투는 대신
    다투지 않아도 되는 자리로 옮기는 쪽이 맞다.

    경로를 만드는 곳이 두 군데면 한쪽만 바뀌어 지워지지 않는 잔여물이 생기므로
    여기 한 곳에서만 만든다.

    **이 함수는 순수하다 — 아무것도 만들지 않는다.** 한때 여기서 캐시 폴더를
    makedirs 했는데, 그 한 줄 때문에 '잠금 경로가 어디인지 계산해 보는' 모든
    코드가 사용자의 진짜 홈에 폴더를 만들었다. 경로를 묻는 것과 자리를 만드는
    것은 다른 일이다. 폴더는 실제로 잠글 때(_acquire_update_lock)만 만든다.

    기준 폴더는 UPDATE_LOCK_DIR 을 호출 시점에 읽는다 — 모듈을 불러올 때 굳혀
    두지 않으므로, 시험이 그 상수를 임시 폴더로 바꿔 끼우면 그대로 따라간다.
    """
    root = os.path.expanduser(UPDATE_LOCK_DIR)
    return os.path.join(root, "update-%s.lock" % os.path.basename(app_path))


def _path_ident_str(path):
    """지금 그 자리에 있는 객체의 "dev,ino". 없으면 빈 문자열.

    셸에 신원을 넘길 때 쓰는 표기이고, `/usr/bin/stat -f %d,%i` 가 찍는 것과
    같은 모양이다. 빈 문자열은 '모른다'는 뜻이고, 스크립트는 모르는 것을
    지우지도 교체하지도 않는다.
    """
    try:
        st = os.lstat(str(path))
    except OSError:
        return ""
    return "%d,%d" % (st.st_dev, st.st_ino)


def _run_with_update_lock(argv):
    """--with-update-lock <APP_PATH> -- <COMMAND> [ARGS...] → 종료 상태.

    <APP_PATH> 의 업데이트 거래 잠금을 잡고, 그 잠금을 든 채로 <COMMAND> 를
    돌리고, 자식이 끝나면 놓는다. 셸(build_app.sh)이 인앱 업데이트와 '같은
    객체'로 직렬화하는 유일한 통로다.

    **셸은 이 잠금을 직접 들 수 없고, 그것이 이 래퍼가 있는 이유다.** 경로만
    알려 주면(`exec 9> "$(… --update-lock-path …)"`) 셸은 O_NOFOLLOW 없이 이름을
    다시 해석해 열고, 연 fd 를 fstat 으로 확인하지도 않는다 —
    _acquire_update_lock 이 하지 않기로 한 바로 그 열기다. 게다가 macOS 에는
    flock(1) 이 없어서 셸에는 그 객체를 잠글 수단 자체가 없다. 그래서 잠금은
    파이썬이 들고, 셸은 그 안에서 자식으로 돈다.

    잠금은 여기서 잡은 fd 하나뿐이고, **그 fd 는 자식에게 물려주지 않는다**
    (subprocess 가 표준 셋 밖의 디스크립터를 전부 닫는다). 부모가 자식을 기다렸다
    놓으므로 잠금은 자식의 수명 전체를 덮는다 — 자식이 들 필요가 없다. 오히려
    물려주면 자식이 낳은 손자까지 같은 열림을 들게 되어, 래퍼가 끝나 놓았다고
    믿은 뒤에도 살아남은 손자가 잠금을 계속 붙들 수 있다. flock 은 마지막 close
    에 풀리기 때문이다. 놓는 것은 아래 finally 의 close 하나다.

    종료 상태:
      100  다른 업데이터가 이미 잠금을 들고 있다.
      101  잠금 자리를 믿을 수 없거나 안전하게 잡지 못했다.
      127  <COMMAND> 를 실행할 수 없었다.
      2    사용법이 틀렸다(`--` 가 없거나 명령이 비어 있다). 자식은 뜨지 않았다.
      그 외에는 자식의 종료 상태 그대로. 신호로 죽었으면 128+신호.

    **호출하는 쪽에 대한 경고: 자식이 스스로 100 이나 101 로 끝나면 잠금 실패와
    구별되지 않는다.** 종료 상태는 하나뿐이고, 이 래퍼에는 그 둘을 갈라 줄
    통로가 없다. 100/101 을 자기 뜻으로 쓰는 명령을 이 아래에 두지 말 것.
    """
    try:
        i = argv.index("--with-update-lock")
    except ValueError:
        return 2
    rest = argv[i + 1:]
    if len(rest) < 3 or rest[1] != "--":
        print("usage: claude_pet.py --with-update-lock <APP_PATH> -- "
              "<COMMAND> [ARGS...]")
        return 2
    app_path, cmd = rest[0], rest[2:]
    # 잡는 길은 인앱 업데이트가 쓰는 그 하나다. 여기서 두 번째 잠금 경로를
    # 만들면 두 길이 서로 다른 검사를 하게 되고, 직렬화는 있는 것처럼 보이면서
    # 없어진다. 이유만 리스트로 돌려받는다.
    reason = []
    lock_fd = _acquire_update_lock(app_path, reason=reason)
    if lock_fd is None:
        return 100 if "busy" in reason else 101
    try:
        try:
            rc = subprocess.call(cmd)
        except OSError:
            return 127
        # 신호로 죽은 자식은 음수로 온다. 셸이 읽는 표기로 바꾼다.
        return rc if rc >= 0 else 128 - rc
    finally:
        # 자식이 끝난 뒤에 놓는다. 이 fd 가 마지막 사본이므로 여기서 실제로
        # 풀린다 — 자식이 죽어도 부모가 들고 있는 동안은 잠긴 채다.
        try:
            os.close(lock_fd)
        except OSError:
            pass


def _update_replace_script(app_path, newapp, workdir, staged=None,
                           lock_fd=None, stage_id=None, app_id=None,
                           work_id=None):
    """앱 교체 → 재실행 확인 → 임시 폴더 정리까지의 /bin/sh 명령을 만든다.

    lock_fd 는 _acquire_update_lock() 이 이미 잡아 둔 잠금 디스크립터의 번호다.
    이 스크립트는 잠금을 '잡지 않는다' — 물려받아 들고만 있는다. 그래서 잠금은
    이 스크립트가 시작하기 전부터 유효하고, 스크립트가 죽으면 커널이 놓아 준다.
    None 이면 잠금 없이 도는 스크립트가 나온다(직접 호출하는 시험용).

    예전 스크립트는 `rm -rf <설치된 앱>` 으로 시작해 ditto 로 새 앱을 부어 넣고,
    각 단계를 `;` 로 이었다. 복사가 실패하면 앱은 이미 지워진 뒤라 사용자에게는
    아무것도 남지 않았다. 순서를 뒤집는다:

      1. 새 앱을 먼저 옆(같은 볼륨)에 완성해 두고
      2. 같은 볼륨인지 교체 '직전에' 확인한 뒤
      3. 설치본과 원자적으로 맞바꾼다 (설치 경로가 비는 순간이 없다)
      4. 새 앱이 실제로 떠서 살아 있는 걸 확인할 때까지 되돌릴 준비를 유지한다
      5. 어긋나면 되돌리고, 되돌리지 못하면 옛 앱을 '지우지 않고' 남긴다

    `set -e` 라서 어느 단계든 실패하면 즉시 멈추고, trap 이 뒷정리를 한다.
    """
    import shlex
    q = shlex.quote
    parent = os.path.dirname(app_path) or "/"
    # 거래마다 고유한 이름. pid 로 만들면 같은 pid 안에서 두 번 눌렀을 때 두
    # 설치가 같은 STAGE/BACKUP 을 쓰고, 한쪽이 다른 쪽의 backup 을 지운다.
    tag = f"{os.getpid()}-{os.urandom(4).hex()}"
    # 임시 이름은 설치 경로와 '다른 접두어'여야 한다. <app>.new 처럼 이름을
    # 덧붙이면 rm 대상 문자열이 설치 경로를 그대로 품게 된다.
    stage = str(staged) if staged else os.path.join(parent,
                                                    f".claudepet-new-{tag}")
    backup = os.path.join(parent, f".claudepet-old-{tag}")
    # APP 하나당 하나. 거래마다 바뀌면 잠금이 아니다.
    #
    # 스크립트는 이 경로를 '열지 않는다'. 그래도 LOCK= 로 적어 두는 이유는, 이
    # 거래를 어느 잠금이 지키고 있는지가 스크립트만 보고 알 수 있어야 하기
    # 때문이다 — 완전 삭제와 진단이 그 이름을 읽는다.
    lock = _update_lock_path(app_path)
    # 실행 중에 닫아야 할 fd. 잠금을 물려받았으면 그 번호, 아니면 관례상 9.
    close_fd = 9 if lock_fd is None else int(lock_fd)
    # pgrep -f 는 인자를 '정규식'으로 읽는다. 설치 경로를 그대로 끼워 넣으면
    # 경로 안의 문자가 메타문자로 해석된다 — /Applications/ClaudePet.app 의
    # '.' 만으로도 이미 아무 글자에나 맞는 패턴이 되고, 경로에 '+' '(' '['
    # 가 들어가면 패턴이 깨지거나 엉뚱한 프로세스를 잡는다. 매칭에 쓸 때는
    # 반드시 이 이스케이프한 값을 쓰고, 표시나 파일 조작에는 $APP 을 쓴다.
    app_re = re.sub(r"([.^$*+?()\[\]{}|\\])", r"\\\1", str(app_path))
    # 이 거래가 손대도 되는 객체들의 신원. 호출부가 '잠금을 잡은 뒤에' 읽어
    # 넘겨준 값이 우선이고, 넘어오지 않았으면 여기서 읽는다. 어느 쪽이든 값은
    # 스크립트가 뜨기 전에 정해지고, 스크립트는 그 뒤로 이름이 무엇을 가리키게
    # 되든 이 값과 맞을 때만 교체하고 지운다.
    #
    # **호출부가 준 값만 쓴다. 없으면 여기서 죽는다 — stat 으로 지어내지 않는다.**
    # 예전에는 `app_id or _path_ident_str(app_path)` 였다. 그 폴백이 바로 이
    # 방어를 무력하게 만드는 자리다: 신원을 '지금 그 이름에 있는 것'에서 다시
    # 유도하면, 검증한 객체가 아니라 유도한 순간의 객체에 묶인다. 그러면 대조는
    # 자기 자신과 하는 대조가 되어 언제나 통과한다. 신원은 잠금을 잡고 번들을
    # 검증한 그 거래만이 말할 수 있고, 여기서는 받아 적을 뿐이다.
    app_id = str(app_id or "")
    work_id = str(work_id or "")
    if not app_id or not work_id:
        raise ValueError(
            "update script requires the app and work identities from the "
            "caller that holds the lock")
    stage_id = str(stage_id or "") or (_path_ident_str(stage) if staged else "")
    return "\n".join((
        "set -e",
        f"APP={q(app_path)}",
        f"NEW={q(newapp)}",
        f"STAGE={q(stage)}",
        f"BACKUP={q(backup)}",
        f"WORK={q(workdir)}",
        f"LOCK={q(lock)}",
        # 정규식으로 쓸 때의 $APP. 파일을 만지는 자리에는 절대 쓰지 않는다.
        f"APPRE={q(app_re)}",
        # 지워도 되는 것을 '이름'이 아니라 '아이노드'로 안다. 이름은 우리가 만든
        # 뒤에도 남이 차지할 수 있지만, dev+ino 는 우리가 만든 그 객체를 가리킨다.
        # 비어 있으면 '모른다'는 뜻이고, 모르는 것은 지우지 않는다.
        f"STAGEID={q(stage_id)}",
        # 교체되는 '그 설치본'과, 정리해도 되는 '그 임시 폴더'의 신원. 둘 다
        # 이름만으로는 말할 수 없는 것이라 파이썬이 읽어서 넘긴다.
        f"APPID={q(app_id)}",
        f"WORKID={q(work_id)}",
        "BACKUPID=",
        f"SELFPID={os.getpid()}",
        f"EXCHANGE={q(_EXCHANGE_PY)}",
        f"DISCARD={q(_DISCARD_PY)}",
        "KEEP_BACKUP=",
        # 옛 앱이 지금 어느 경로에 있는지. 비어 있으면 아직 교체 전이다.
        # 교환 경로에서는 $STAGE, 이동 폴백에서는 $BACKUP 이 된다.
        "OLD_PATH=",
        # ── 실행 문법(launch grammar). 이 파일 밖에 계약이 있다. ──
        #
        # 이 스크립트가 앱을 띄우는 자리는 **정확히 두 곳뿐이고**, 둘 다 아래
        # $LAUNCH 라는 하나의 정의에서 나온다:
        #
        #     `$LAUNCH "$APP"`            — 성공 경로의 launch
        #     `( $LAUNCH "$RESTORED" )`   — 실패 경로의 relaunch
        #
        # **바깥의 시험 하네스는 이 두 줄을 '이 철자 그대로' 찾아 치환한다.**
        # 그래서 어느 한쪽의 철자를 바꾸면(변수 이름, 따옴표, 서브셸, 무엇이든)
        # 그 치환들이 조용히 아무것도 못 찾게 된다. 그때 일어나는 일은 시험이
        # 빨개지는 것이 **아니다** — 치환에 실패한 하네스는 고장을 넣은 줄 알고
        # 그대로 진행하면서 **실제 번들을 진짜로 띄운다.** 이 저장소는 그렇게
        # 쌓인 LaunchServices 등록을 이미 한 번 치웠다.
        #
        # 따라서 이 줄들을 건드리는 변경은 **바깥의 치환 지점까지 같은 변경 안에서
        # 함께 고치기 전에는 끝난 것이 아니다.** $LAUNCH 를 다른 이름으로 바꾸고
        # 싶다면, 이 파일에서 할 일은 절반뿐이라는 뜻이다.
        #
        # 그리고 **두 줄의 철자는 서로 달라야 한다.** 고장 주입이 '그 문자열이 든
        # **첫** 줄'을 바꾸는데 relaunch 의 정의가 launch 자리보다 위에 나오므로,
        # 두 줄이 같으면 "launch 에 고장을 넣었다"가 실제로는 relaunch 를 바꾼다.
        # 실행 시점에는 RESTORED="$APP" 이라 인자로도 두 호출을 구별할 수 없으니,
        # 남은 구별 수단은 이 철자뿐이다.
        #
        # (예전 주석은 여기까지 오지 못하고 '일부러 다르게 썼다'는 의도만 적었다.
        # 그래서 아무도 스텁할 수 없는 launch 가 이 파일에 오래 살아남았다.
        # 의도를 적는 것으로는 부족하다 — 결과를 적을 것.)
        "LAUNCH=open",
        # $1 은 실행할 python, $2·$3 은 맞바꿀 두 경로.
        #
        # $1 은 반드시 '컴파일된 바이너리'여야 한다. 셸 스크립트를 여기에 두면
        # 교환이 영영 멈춘다: /bin/sh 는 스크립트 파일을 조금씩 읽어 가며
        # 실행하는데, 그 파일이 든 디렉터리가 발밑에서 바뀌면 읽던 자리를
        # 잃는다(로그도 타임아웃도 없이 매달린다). Mach-O 는 커널이 vnode 로
        # 잡고 있어 디렉터리 이름이 바뀌어도 이미지가 살아 있다. 번들의
        # Contents/MacOS/python 이 진짜 바이너리라서 지금 안전한 것이지,
        # 우연이 아니다 — 여기를 셸 래퍼로 '단순화'하면 하필 사용자의 앱이
        # 교체 중인 그 지점에서 진단 없는 무한 대기가 된다.
        "exchange() {",
        '  [ -x "$1" ] || return 1',
        '  "$1" -c "$EXCHANGE" "$2" "$3" 2>/dev/null || return 1',
        "}",
        # 새 앱이 정말 '새로' 떠서 살아 있는지.
        #
        # 두 겹으로 막는다. 첫째, 패턴을 실행 경로 시작에 못 박는다 — 이
        # 스크립트 자신의 명령줄에도 앱 경로가 통째로 들어 있어서(sh -c
        # '<스크립트>'), 앵커가 없으면 업데이터가 자기 자신을 보고 "떴다"고
        # 판정한다. 두 번째 패턴도 같은 이유로 앵커가 필요하다: argv[0] 이
        # python 이고 argv[1] 이 우리 스크립트인 꼴만 받는다(launcher.c 가
        # 번들 밖 python 으로 폴백한 경우). 앵커 없이 두면
        # `sh -c '... /Contents/Resources/claude_pet.py'` 같은 아무 프로세스나
        # 통과한다 — 첫 패턴에서 막은 구멍이 폴백으로 되살아난다.
        #
        # 둘째, 그리고 이쪽이 본질이다. 교환은 '제자리'에서 일어나므로 경로가
        # 그대로다 — 즉 그 경로에서 '이미 돌고 있던' 프로세스는 무엇이든 이
        # 패턴을 만족시킨다. 업데이트를 띄운 바로 그 앱이 그런 프로세스다.
        # 그래서 open 직전에 매칭되는 pid 를 찍어 두고(BEFORE), 그 목록에 없는
        # pid 가 나타났을 때만 인정한다. 앵커는 문자열이 헐겁게 맞는 걸 막고,
        # 스냅숏은 '원래 있던 프로세스'가 답을 대신하는 걸 막는다. 서로 다른
        # 것을 막으므로 둘 다 필요하다.
        #
        # `|| true` 가 둘 다 붙어 있어야 한다. pgrep 은 '못 찾으면' 1 로 끝나는데,
        # 이 스크립트는 set -e 라서 첫 pgrep 이 아무것도 못 찾는 순간 그룹 전체가
        # 거기서 중단된다 — 즉 두 번째 pgrep 이 아예 실행되지 않는다. 그리고
        # 첫 패턴이 못 찾는 상황이야말로 폴백이 필요한 바로 그 상황이므로,
        # 이 두 글자가 없으면 폴백 패턴은 '이미 첫 패턴이 맞았을 때'만 돌 수 있는
        # 죽은 코드가 된다. 실제로 그랬다: 번들 밖 python 으로 뜬 앱은 정상적으로
        # 떴는데도 확인을 못 받아 그대로 롤백됐고, BEFORE 스냅숏에도 그런 pid 는
        # 한 번도 들어간 적이 없어 스냅숏이 그 갈래를 지켜 준 적도 없다.
        #
        # 그리고 pgrep -f 가 보는 것은 커널이 잘라 둔 명령줄이다. 커널은 인자
        # 문자열을 정해진 크기까지만 보관하고, 그 뒤는 애초에 존재하지 않는다 —
        # pgrep 이 자르는 게 아니라서 옵션으로 되돌릴 수 없다. 그래서 여기의
        # 두 패턴은 둘 다 '앞에서부터' 맞도록 앵커를 달았다. 앵커에는 느슨한
        # 매칭을 막는 이유가 이미 있지만, 잘림에 대해서도 같은 앵커가 답이다:
        # 뒤쪽에 오는 조각으로 판정하는 패턴을 쓰면 설치 경로가 긴 사용자에게만
        # 확인이 실패하고, 그 사용자의 정상적인 업데이트가 매번 롤백된다.
        # 이 자리에 패턴을 더할 때는 판정에 쓰는 부분이 명령줄의 앞쪽인지부터
        # 볼 것.
        "matching_pids() {",
        '  { /usr/bin/pgrep -f "^$APPRE/Contents/MacOS/" 2>/dev/null || true;',
        '    /usr/bin/pgrep -f'
        ' "^[^ ]*[Pp]ython[^ ]* $APPRE/Contents/Resources/claude_pet\\.py"'
        " 2>/dev/null || true; } | sort -u",
        "}",
        # 어디서 실패하든: 이미 교체까지 갔으면 원래 앱을 되돌린다. 되돌리기도
        # 원자적 교환이 우선이고, 그때 쓰는 python 은 '옛 앱'의 것이다 — 새
        # 번들이 망가져서 여기까지 왔는데 그 번들에 기대면 안 된다.
        "rollback() {",
        '  if [ -z "$OLD_PATH" ] || [ ! -d "$OLD_PATH" ]; then return 0; fi',
        '  if [ -d "$APP" ] && exchange "$OLD_PATH/Contents/MacOS/python" '
        '"$APP" "$OLD_PATH"; then',
        # 교환은 맞바꿈이다 — 되돌린 뒤 $OLD_PATH 에 들어 있는 것은 옛 앱이
        # 아니라 방금 밀려난 '실패한 새 번들'이다. 지워도 되는 대상의 id 를 그
        # 실체로 다시 세운다. 안 세우면 그 자리의 id 는 지금 $APP 에 있는 옛
        # 앱을 가리키게 되어 정리가 아무것도 못 지우고(그게 discard 의 규칙이다),
        # 실패한 업데이트마다 앱 번들 하나가 설치 폴더에 그대로 쌓인다.
        '    NEWID="$(/usr/bin/stat -f %d,%i "$OLD_PATH" 2>/dev/null || true)"',
        '    if [ "$OLD_PATH" = "$BACKUP" ]; then BACKUPID="$NEWID";',
        '    else STAGEID="$NEWID"; fi',
        "    return 0",
        "  fi",
        # 이동 폴백. 교체 쪽에서는 이 모양을 없앴는데 여기는 남긴다 — 판단이
        # 다르기 때문이다. 앞으로 나아가지 못하는 것은 이번 업데이트를 거르면
        # 그만이지만, 여기서 못 되돌리면 사용자에게 앱이 하나도 남지 않는다.
        # 마지막 수단에는 틈이 있어도 수단이 있는 편이 낫다.
        #
        # 비켜 둘 자리를 실제로 비운다. $BACKUP 은 위에서 mkdir 로 차지해 둔 빈
        # 폴더라 rmdir 로 사라진다. 실패하는 것 자체는 사고가 아니라 바로 아래
        # 존재 검사가 답할 질문이므로 여기서 멈추지 않는다.
        '  rmdir "$BACKUP" 2>/dev/null || true',
        # 자리가 실제로 빈 것을 보고 나서만 옮긴다. 비어 있지 않은 이름으로
        # mv 하면 실패가 아니라 '그 안으로 들어가며 성공'한다 — 실패한 새 번들이
        # 남의 트리 속에 묻히고, APP 은 사라진 것으로 보여 아래 판정이 어긋난다.
        '  if [ -e "$APP" ] && [ ! -e "$BACKUP" ]; then',
        # 비켜 두는 그 객체의 신원을 적어 둔다. 안 적으면 정리는 '모르는 것'에
        # 손대지 않으므로(그게 discard 의 규칙이다) 실패한 업데이트마다 앱 번들
        # 하나가 설치 폴더에 그대로 쌓인다. 실제로 그랬다: 실패한 새 앱이
        # $BACKUP 으로 가는데 BACKUPID 는 끝까지 비어 있어서, 롤백은 제대로
        # 되고 그 번들만 영영 남았다.
        '    DEADID="$(/usr/bin/stat -f %d,%i "$APP" 2>/dev/null || true)"',
        '    if mv "$APP" "$BACKUP" 2>/dev/null; then BACKUPID="$DEADID"; fi',
        "  fi",
        # 여기가 핵심이다. 위에서 옮기지 못했으면 APP 은 '디렉터리로 남아 있고',
        # 그 상태에서 mv "$OLD_PATH" "$APP" 은 실패하지 않는다 — 옛 앱을 APP
        # '안으로' 밀어 넣으며 성공해 버린다. 그러면 옛 앱은 되돌아오지도
        # 남지도 않은 채 새 번들 속에 묻히고 KEEP_BACKUP 도 서지 않는다.
        # 그래서 APP 이 실제로 없어진 걸 확인한 뒤에만 되돌린다.
        '  if [ -e "$APP" ]; then KEEP_BACKUP=1; return 0; fi',
        # 되돌리기가 실패하면 OLD_PATH 가 앱의 '유일한 사본'이다. 그걸 지우면
        # 사용자에게는 아무것도 남지 않고, 앱이 없으니 다시 받을 수도 없다.
        '  mv "$OLD_PATH" "$APP" 2>/dev/null || KEEP_BACKUP=1',
        "}",
        # 우리가 만든 그 객체일 때만 지운다.
        #
        # 예전에는 정리가 `rm -rf "$STAGE" "$BACKUP"` 이었다. 이름만 보고 지우는
        # 것이라, 그 이름을 우리가 만들지 않았거나 중간에 남이 차지했으면 남의
        # 트리를 통째로 날린다. dev+ino 를 적어 두고 지우기 직전에 대조하면
        # '이름이 같은 다른 것'은 절대 지워지지 않는다. id 를 모르면($2 가 비면)
        # 손대지 않는다 — 모르는 것을 지우는 것이 바로 막으려는 사고다.
        # 그리고 그 대조는 셸에서 할 수 없다. `stat` 로 보고 `rm -rf` 로 지우는
        # 것은 검사와 사용이 갈라진 모양이라, 그 사이에 이름이 남의 것으로
        # 바뀌면 확인받은 적 없는 트리를 통째로 지운다. 창을 좁히는 것으로는
        # 답이 되지 않는다 — 대조한 그 객체를 손에 든 채로 지워야 하고, 그러려면
        # openat/unlinkat 이 필요한데 /bin/sh 에는 그것이 없다. 그래서 삭제는
        # $DISCARD 프로그램이 하고(위 _DISCARD_PY 참조) 셸은 부르기만 한다.
        #
        # 실행하는 python 은 서명까지 확인한 **새 번들**의 것이다. 그리고
        # 실패는 전부 한 방향으로 접는다: 도우미가 없거나, 실행하지 못하거나,
        # 0 이 아닌 값으로 끝나면 **그 객체를 남긴다.** 남은 폴더는 다음에
        # 지울 수 있지만 남의 트리를 지운 것은 되돌릴 수 없으므로, '지우기'로
        # 되돌아가는 폴백은 두지 않는다.
        #
        # 잠금 fd 는 이 자식에게 물려주지 않는다. 이 프로세스는 셸보다 오래
        # 살지 않으니 지금은 새는 자리가 아니지만, flock 은 '그 열림을 가리키는
        # 마지막 fd 가 닫힐 때' 풀리므로 한 번이라도 오래 사는 자식에게 새면
        # 모두가 놓았다고 믿는 잠금이 계속 잡혀 있게 된다. 여기서 닫는다.
        "discard() {",
        '  [ -n "$2" ] || return 0',
        '  [ -e "$1" ] || return 0',
        '  [ -x "$NEW/Contents/MacOS/python" ] || return 0',
        f'  "$NEW/Contents/MacOS/python" -c "$DISCARD" "$1" "$2"'
        f' {close_fd}>&- 2>/dev/null || return 0',
        "}",
        # 실패로 끝났을 때 앱을 '다시 띄운다'.
        #
        # 여기까지 오면 사용자에게는 앱이 하나도 떠 있지 않다. 업데이트를 시작할
        # 때 옛 앱은 자리를 비켜 주려고 스스로 종료했고, 새 앱은 뜨지 못했거나
        # 확인을 받지 못해 되돌려졌다. 롤백은 지금까지 '디스크를 원래대로'만
        # 돌려놨을 뿐이라, 파일은 제자리인데 사용자 화면에서는 앱이 그냥 사라진
        # 것으로 보였다. 되돌려 놓을 것에는 '돌고 있던 상태'도 들어간다.
        #
        # 띄우는 방법은 위에서 정한 $LAUNCH 하나에서 온다. 이 줄과 아래 launch
        # 줄의 '글자'를 다르게 두는 이유도 거기 적어 두었다 — 시험 하네스의
        # 첫-등장 치환 때문이고, 이 relaunch 정의가 launch 자리보다 먼저 나온다.
        #
        # **이 스크립트 문자열을 밖에서 고쳐 쓰는 것은 시험뿐이다.** 제품 쪽
        # 호출부는 install_github_update 하나이고, 만들어진 문자열을 그대로
        # Popen(["/bin/sh", "-c", ...]) 에 넘긴다 — 어떤 후처리도 없다. 예전
        # 주석은 이걸 '밖에서 리터럴을 바꿔치기하는 자리가 있다'고만 적어 두어,
        # 제품 경로에도 그런 치환이 있는 것처럼 읽혔다.
        "relaunch() {",
        '  if [ ! -d "$APP" ]; then return 0; fi',
        # 되돌린 '그 앱'일 때만 띄운다.
        #
        # 여기까지 오는 길은 실패한 거래이고, 그 사이 설치 경로의 '이름'은 아무도
        # 잠그지 않았다. 이름만 보고 띄우면, 롤백이 옛 앱을 제자리에 돌려놓지
        # 못한 경우나 그 자리를 다른 무엇이 차지한 경우에 **남의 번들을 우리가
        # 대신 실행한다** — 사용자에게는 우리가 띄운 것으로 보인다.
        #
        # 정상 경로에서 이 대조는 언제나 통과한다: 성공한 롤백은 옛 앱을 제자리에
        # 돌려놓고, 그 옛 앱의 신원이 바로 $APPID 다. 통과하지 못한다는 것은
        # 지금 그 이름에 있는 것이 우리가 되돌린 그것이 아니라는 뜻이므로,
        # 띄우지 않는 쪽이 맞다.
        '  if [ "$(/usr/bin/stat -f %d,%i "$APP" 2>/dev/null || true)"'
        ' != "$APPID" ]; then return 0; fi',
        '  RESTORED="$APP"',
        # 잠금 fd 는 여기서도 물려주지 않는다 — 아래 launch 와 같은 이유다.
        f'  ( $LAUNCH "$RESTORED" ) {close_fd}>&- 2>/dev/null || true',
        "}",
        "cleanup() {",
        "  rc=$?",
        # 되돌린 '뒤에' 다시 띄운다. 순서가 중요하다 — 롤백 전에 띄우면 실패한
        # 새 번들이 뜬다.
        '  if [ "$rc" -ne 0 ]; then rollback; relaunch; fi',
        # 임시 폴더도 다른 모든 삭제와 같은 규율로 지운다: 이름이 아니라 호출부가
        # 넘겨준 신원으로.
        #
        # 한때 이 줄은 `rm -rf "$WORK"` 였고, 그것을 '원칙 있는 예외'로 정당화하는
        # 주장이 있었다 — $WORK 는 0700 인 사용자 전용 $TMPDIR 안이라 남과 이름을
        # 다투는 자리가 아니고, 파이썬과 이 셸이 같은 자리를 두 번 지우지도
        # 않는다는 것이다. 그 주장은 '위험'에 대해서는 옳았지만 결론이 틀렸다:
        # 예외의 근거는 신원을 얻는 비용이었는데, WORKID 는 이미 계산되어 이미 이
        # 스크립트에 적혀 있었다. 값을 손에 들고 쓰지 않는 것이 이 릴리스가
        # 되풀이해서 찾아낸 바로 그 모양이다 — 방어의 모든 조각이 있는데 대조만
        # 없는 것. 비용이 없으면 예외도 없다.
        #
        # **$WORK 는 반드시 맨 마지막에 지운다.** 삭제를 수행하는 프로그램은 새
        # 번들의 python 으로 도는데($NEW/Contents/MacOS/python), $NEW 는 $WORK
        # **안에** 있다. 이 줄이 위에 있으면 $WORK 를 지우는 순간 그 python 이
        # 함께 사라지고, 뒤따르는 $STAGE·$BACKUP 삭제는 도우미가 없어 전부
        # '남긴다'로 접힌다 — 성공한 업데이트마다 옛 앱 번들 하나와 빈 폴더
        # 하나가 설치 폴더에 그대로 쌓인다. 순서가 정책을 조용히 뒤집는 자리다.
        # 되돌리지 못했으면 앱 쪽은 아무것도 지우지 않는다. 이때 $OLD_PATH 는 옛
        # 앱의 유일한 사본이고, 어디 있는지 알려 주지 않으면 사용자 눈에는
        # 쓰레기로 보여 결국 지워진다. ($WORK 는 이 갈래에서도 우리 것이므로
        # 지운다 — 아래 정상 갈래와 같은 이유로 마지막에.)
        '  if [ -n "$KEEP_BACKUP" ]; then',
        "    printf '[update] previous app kept for recovery: %s\\n'"
        ' "$OLD_PATH" >> "$HOME/claudepet_debug.log" 2>/dev/null || true',
        '    discard "$WORK" "$WORKID"',
        "    return 0",
        "  fi",
        # 여기 왔다는 건 제자리의 앱이 우리가 남기려던 그 앱이라는 뜻이다
        # (성공했으면 새 앱, 되돌렸으면 옛 앱). 그때만 임시본을 버린다.
        # 앱이 제자리에 없으면 전부 남긴다 — 지저분한 폴더가 앱을 잃는 것보다
        # 낫다.
        '  if [ -e "$APP" ]; then discard "$STAGE" "$STAGEID";'
        ' discard "$BACKUP" "$BACKUPID"; fi',
        '  discard "$WORK" "$WORKID"',
        "}",
        "trap cleanup EXIT",
        # 이 APP 에 대한 거래는 통째로 직렬화되어 있다 — 다만 그 잠금을 여는 일은
        # 여기서 하지 않는다. _acquire_update_lock() 이 O_NOFOLLOW 로 열고
        # fstat 으로 정체를 확인한 뒤 flock 까지 걸어서 넘겨준 fd 를, 이 셸은
        # pass_fds 로 물려받아 '들고만' 있다. 그래서 잠금은 이 스크립트가 뜨기도
        # 전부터 유효하고, 이 셸이 어떤 식으로 죽든(SIGKILL 포함) 커널이 놓아
        # 준다. 셸이 직접 열려고 하면 O_NOFOLLOW 도 fstat 확인도 할 수 없어,
        # 예측 가능한 경로에 링크 하나만 놓아 두면 남의 파일이 잘려 나갔다.
        #
        # 여기서 잠금에 대해 해야 할 유일한 일은 '아래 launch 에서 물려주지 않는
        # 것'이다. 그건 그 자리에 적혀 있다.
        "sleep 1.5",
        'test -d "$NEW"',                       # 새 앱이 실제로 풀렸는지
        # 교체 대상의 신원을 '모른 채로' 시작하지 않는다.
        #
        # APPID 는 파이썬이 잠금을 잡은 뒤에 읽어 넘긴 (dev,ino) 다. 비어 있다는
        # 것은 그 순간 그 자리에 아무것도 없었거나 읽지 못했다는 뜻이고, 그러면
        # 아래 교체는 '그 이름에 지금 있는 것'을 상대하게 된다. 아직 아무것도
        # 만들지 않은 여기서 멈춘다 — 실제 대조는 교체 직전 $OLDID 자리에서 한다.
        'test -n "$APPID"',
    ) + ((
        # Python 쪽에서 이미 옆에 만들어 두고 검사까지 끝낸 스테이지를 쓴다.
        # 여기서 다시 복사하면 '검사한 트리'와 '설치되는 트리'가 갈라진다.
        'test -d "$STAGE/Contents/MacOS"',
    ) if staged else (
        # 이름을 '치우지' 않고 '차지'한다.
        #
        # 예전에는 여기가 `rm -rf "$STAGE"` 였다 — 이름이 겹쳤다는 이유만으로 그
        # 자리에 있는 것을 통째로 지우는 한 줄이고, 아래 BACKUP 에서 이미 한 번
        # 없앤 바로 그 모양이다. mkdir 에는 그 틈이 없다: '이미 있는지 보는 일'과
        # '만드는 일'이 한 번의 원자적 동작이라, 이미 있으면 실패하고 set -e 가
        # 여기서 멈춘다. 그때까지 우리는 아무것도 지우지도 바꾸지도 않았다.
        'mkdir "$STAGE"',
        # 차지한 그것의 신원을 ditto 로 채우기 '전에' 적는다. 채운 뒤에 읽으면
        # 그 사이 이름이 남의 것으로 바뀐 경우 남의 id 를 적게 되고, 정리가 그
        # 남의 것을 지운다.
        'STAGEID="$(/usr/bin/stat -f %d,%i "$STAGE" 2>/dev/null || true)"',
        'test -n "$STAGEID"',
        # 진짜 ditto 는 '이미 있는' 대상 디렉터리에 내용을 부어 넣는다. 파이썬
        # 쪽 스테이지 예약도 같은 성질에 기대고 있다.
        '/usr/bin/ditto "$NEW" "$STAGE"',       # 옆에 완성본을 먼저 만든다
    )) + (
        'xattr -dr com.apple.quarantine "$STAGE" 2>/dev/null || true',
        'test -d "$STAGE/Contents/MacOS"',      # 복사가 온전한지 확인 후에야 교체
        # 교체 직전에 같은 볼륨인지 본다. 다른 볼륨이면 원자적 교환 자체가
        # 불가능하고, mv 도 복사로 풀려 중간 상태가 길게 노출된다.
        'test "$(/usr/bin/stat -f %d "$STAGE")" = '
        '"$(/usr/bin/stat -f %d "$APP")"',
        # ── 여기가 이 스크립트의 신원 관문이다. 무엇을 차지하거나 만들기 전에 온다.
        #
        # 밀려날 '그 앱'의 신원을 읽고, 그것이 호출부가 잠금 안에서 보고 넘겨준
        # APPID 와 같은지 본다. 이 대조가 없으면 교환은 '그 이름에 지금 있는 것'을
        # 상대한다 — 잠금은 다른 인앱 업데이터는 막아 주지만 설치 폴더의 '이름'을
        # 잠그지는 않으므로, 검증과 교환 사이에 수동 설치(build_app.sh)나 다른
        # 무엇이 그 자리를 차지했다면 **남의 번들이 우리 스테이지와 맞바뀐다.**
        # 그 방어에 필요한 값은 줄곧 계산되어 이 스크립트에 적혀 있었고, 읽는
        # 곳만 없었다.
        #
        # **어긋나면 남의 것에 손대지 않는다.** set -e 가 여기서 멈추고, 그 시점에
        # 우리는 아직 $BACKUP 을 차지하지도 $APP 을 건드리지도 않았다. trap 의
        # 정리는 우리가 만든 것만(신원이 맞는 $STAGE·$BACKUP) 거두므로 그 자리를
        # 차지한 객체는 그대로 남는다 — 남의 번들은 우리가 치울 것이 아니고,
        # 실패한 업데이트보다 남의 것을 지우는 쪽이 나쁘다.
        #
        # 순서를 바꾸지 말 것: 이 대조가 mkdir "$BACKUP" 아래로 내려가면, 거절할
        # 수 있는 단계가 이미 자리를 차지한 단계 뒤에 오게 된다.
        'OLDID="$(/usr/bin/stat -f %d,%i "$APP" 2>/dev/null || true)"',
        'test "$OLDID" = "$APPID"',
        # BACKUP 이름을 '확인'하지 않고 '차지'한다.
        #
        # 처음에는 여기가 `rm -rf "$BACKUP"` 이었다 — 이름이 겹쳤다는 이유만으로
        # 남의 폴더를 통째로 지우는 한 줄이었다. 그다음이 `test ! -e "$BACKUP"`
        # 이었고, 지우지는 않게 됐지만 확인과 사용이 갈라진 것은 그대로였다:
        # 이 test 와 아래 mv 사이에 그 이름이 채워지면 `mv "$APP" "$BACKUP"` 은
        # 실패하지 않고 '그 폴더 안으로' 앱을 밀어 넣으며 성공한다. 그러면 옛
        # 앱은 남의 트리 속에 묻히고, 롤백도 정리도 그걸 찾지 못한다.
        #
        # mkdir 에는 그 틈이 없다 — '이미 있는지 보는 일'과 '만드는 일'이 한 번의
        # 원자적 동작이다. 이미 있으면 실패하고 set -e 가 여기서 멈추므로 접는
        # 결과는 test 와 같다. 다른 것은 성공했을 때다: 그 이름은 거래가 끝날
        # 때까지 우리 것이고, 남이 뒤늦게 차지할 수 없다.
        'mkdir "$BACKUP"',
        # 차지한 그 빈 폴더의 신원. 이걸 적어 두지 않으면 성공한 업데이트가
        # 자기가 만든 빈 폴더를 못 지운 채 설치 폴더에 남긴다 — 정리는 id 를
        # 모르는 것에 손대지 않기 때문이다. 아래 이동 폴백에서는 이 이름에 옛
        # 앱이 들어오므로 그때 옛 앱의 id 로 다시 세운다.
        'BACKUPID="$(/usr/bin/stat -f %d,%i "$BACKUP" 2>/dev/null || true)"',
        # 읽지 못했으면 여기서 멈춘다. 빈 BACKUPID 로 계속 가면 정리는 '모르는
        # 것에 손대지 않는' 규칙에 걸려 방금 만든 폴더를 못 지우고, 무엇보다 그
        # 사실이 APP 을 건드리기 시작한 뒤에야 드러난다. 아직 APP 이 그대로인
        # 지금 멈추는 편이 낫다.
        'test -n "$BACKUPID"',
        # $OLDID 는 위 신원 관문에서 이미 읽고 대조한 값이다 — 밀려나는 '그 앱'의
        # 신원이고, 교환 뒤에는 STAGE 에, 이동 폴백에서는 BACKUP 에 그 객체가
        # 들어간다. 정리는 이 id 와 맞을 때만 지운다. 여기서 다시 stat 하지
        # 않는다: 다시 읽으면 대조한 값과 쓰는 값이 갈라져, 관문을 통과한 뒤
        # 바뀐 것을 그대로 집어 든다.
        # ── 맞바꿀 '이쪽'의 신원 관문. $APPID 쪽과 대칭이고, 교환 직전에 온다.
        #
        # 위에 이미 `stat -f %d` 로 같은 볼륨인지 보는 줄이 있지만 **그것은 신원이
        # 아니다.** 같은 볼륨의 다른 객체는 그 검사를 그대로 통과한다 — 즉 검증을
        # 마친 스테이지가 그 이름에서 밀려나고 남의 트리가 들어와도 볼륨만 같으면
        # 통과하고, 교환은 '그 이름에 지금 있는 것'을 설치 경로와 맞바꾼다.
        # 그러면 사용자의 앱 자리에 우리가 검사한 적 없는 번들이 들어앉는다.
        # 볼륨 검사는 원자적 교환이 가능한지를 묻는 것이고, 여기는 그것이 우리
        # 것인지를 묻는다. 서로 다른 질문이라 둘 다 있어야 한다.
        #
        # 대조 대상은 호출부(또는 위 mkdir 직후)가 적어 둔 $STAGEID 다. 여기서
        # 다시 유도하지 않는다 — 유도한 값과 대조하면 자기 자신과의 대조가 되어
        # 언제나 통과한다. 모르면($STAGEID 가 비면) 멈춘다. 이 시점의 $APP 은
        # 아직 옛 앱 그대로라 trap 이 그것을 다시 띄운다.
        'test -n "$STAGEID"',
        'test "$(/usr/bin/stat -f %d,%i "$STAGE" 2>/dev/null || true)"'
        ' = "$STAGEID"',
        # 설치본의 python 을 먼저 쓴다(지금까지 돌던 것이라 확실하다). 그 번들에
        # python 이 없으면 — 옛 빌드가 그럴 수 있다 — 서명까지 확인한 새 번들의
        # 것으로 한 번 더 시도한다. 둘 다 실패하면 여기서 끝낸다.
        'if exchange "$APP/Contents/MacOS/python" "$STAGE" "$APP" || '
        'exchange "$STAGE/Contents/MacOS/python" "$STAGE" "$APP"; then',
        # 교환 뒤 STAGE 에는 옛 앱이 그대로 들어 있다. 이름을 바꾸지 않는다 —
        # 예전에는 여기서 mv "$STAGE" "$BACKUP" 을 했는데, 그 mv 가 실패하면
        # BACKUP 은 없고 OLD_PATH 도 안 서서 롤백이 아무것도 못 찾고, 정리가
        # STAGE(=옛 앱의 유일한 사본)를 지워 버렸다. 실패할 수 있는 단계를
        # 지키는 것보다 없애는 쪽이 낫다.
        '  OLD_PATH="$STAGE"',
        # 교환은 제자리 맞바꿈이라 STAGE 에 들어 있는 것은 더 이상 우리가 만든
        # 스테이지가 아니라 방금 밀려난 옛 앱이다. 지워도 되는 대상의 id 도
        # 그에 맞춰 옮긴다 — 안 옮기면 성공한 업데이트가 뒷정리를 못 한다.
        '  STAGEID="$OLDID"',
        "else",
        # 원자적 교환이 안 되면 **앞으로 나아가지 않는다.** $APP 을 건드리기
        # 전에 끝낸다.
        #
        # 예전에는 여기에 이동 폴백이 있었다: `rmdir "$BACKUP"` 로 자리를 비우고
        # `mv "$APP" "$BACKUP"`, `mv "$STAGE" "$APP"`. 그 모양은 두 가지를 같이
        # 들여왔다. 하나는 설치 경로가 잠깐 비는 구간이고, 다른 하나 — 이쪽이
        # 실제로 지금 고치는 것 — 은 rmdir 과 mv 사이의 틈이다. rmdir 이 비운
        # 그 이름을 그 사이에 누가 차지하면 `mv "$APP" "$BACKUP"` 은 실패하지
        # 않고 '그 폴더 안으로' 옛 앱을 밀어 넣으며 성공한다. 그러면 옛 앱은
        # 남의 트리 속에 묻히고 롤백도 정리도 그것을 찾지 못한다. mkdir 로
        # 이름을 '차지'해 둔 이유가 바로 그 틈을 없애는 것이었는데, rmdir 이
        # 차지를 되돌려 놓아 같은 틈을 다시 열었다.
        #
        # 이제 새 번들은 검증된 자기 python 을 반드시 갖고 있어야 하므로,
        # 원자적 교환은 기대가 아니라 계약이다. 계약이 지켜지지 않으면 이번
        # 업데이트를 거르는 것이 답이다 — 폴백이 남아서 하는 일은 그 틈을
        # 들여오는 것뿐이다. 못 하면 안 한다.
        #
        # 여기서 exit 하면 trap 이 돈다. $OLD_PATH 는 아직 비어 있어 rollback 은
        # 아무것도 되돌리지 않고(되돌릴 것이 없다), relaunch 가 손대지 않은 옛
        # 앱을 다시 띄우며, 정리는 우리가 만든 $STAGE·$BACKUP·$WORK 만 거둔다.
        #
        # (rollback 쪽의 마지막 수단 이동은 남겨 둔다. 판단이 다르기 때문이다 —
        # 앞으로 못 나아가는 것은 이번 업데이트를 거르면 그만이지만, 되돌리지
        # 못하면 사용자에게 앱이 하나도 남지 않는다.)
        '  exit 1',
        "fi",
        # open 직전에 '이미 이 경로에서 돌고 있던' pid 를 찍어 둔다. 교환은
        # 제자리에서 일어나 경로가 그대로이므로, 이걸 안 찍으면 업데이트를
        # 띄운 그 앱이 자기 자신을 새 앱으로 인정해 버린다.
        'BEFORE="$SELFPID $(matching_pids | tr "\\n" " ")"',
        # 잠금 fd 를 닫은 서브셸 안에서 띄운다.
        #
        # flock 은 '그 열림을 가리키는 마지막 fd 가 닫힐 때' 풀린다. 여기서 뜨는
        # 자식이 잠금 fd 를 물려받으면, 잠금은 이 셸이 끝난 뒤에도 그 자식(=방금
        # 띄운 앱)이 사는 내내 붙들려 있다. 그러면 다음 업데이트부터는 잠금을
        # 영영 못 잡아 아무 일도 일어나지 않고, 프로세스가 죽으면 커널이 풀어
        # 준다는 성질도 같이 사라진다 — 잠금이 있는 채로 잠금이 하는 일만
        # 없어지는, 가장 알아채기 어려운 형태의 고장이다. 그리고 이건 예외 상황이
        # 아니라 업데이트가 '성공'할 때마다 지나가는 정상 경로다.
        #
        # LaunchServices(`open`)로 뜨는 앱은 물려받지 않지만, 이 자리를 직접
        # exec 하는 형태로 바꾸는 순간 그대로 그 사고가 난다. 그래서 '지금은
        # 안전하니 놔둔다'가 아니라 여기서 닫는다.
        #
        # 닫기는 `$LAUNCH` 줄이 아니라 감싼 서브셸에 건다. 그 줄은 시험이 통째로
        # 다른 명령으로 치환하는 자리라, 줄 끝에 리다이렉션을 붙이면 치환된
        # 명령에 딸려 들어간다. 또 ack 는 이 launch '뒤에' 오고 계속 잠금 안에
        # 있어야 하므로, 닫는 범위는 서브셸까지이고 이 셸의 잠금 fd 는 그대로
        # 열려 있다.
        "(",
        '$LAUNCH "$APP"',
        f") {close_fd}>&-",
        # 여기부터가 '띄웠다'가 아니라 '떴다'의 확인이다. 확인될 때까지 롤백
        # 경로를 살려 둔다. 확인 못 하면 set -e 로 빠져나가 trap 이 되돌린다.
        "ACK=",
        "i=0",
        # 숫자는 '%g' 로 찍는다. float 을 그대로 넣으면 3 이 "3.0" 이 되고,
        # 그러면 스크립트 문자열을 들여다보는 쪽에서 "sleep 3" 을 찾다가
        # "sleep 3.0" 의 앞부분만 맞아 뒤에 ".0" 이 남는 식으로 어긋난다.
        f"while [ $i -lt {UPDATE_ACK_POLLS} ]; do",
        f"  sleep {'%g' % UPDATE_ACK_INTERVAL}",
        "  for p in $(matching_pids); do",
        '    case " $BEFORE " in *" $p "*) continue;; esac',
        '    ACK="$p"',
        "    break",
        "  done",
        '  if [ -n "$ACK" ]; then break; fi',
        "  i=$((i+1))",
        "done",
        'test -n "$ACK"',
        # 떴다가 곧바로 죽는 번들도 있다. 잠깐 두고 '같은 그 pid' 가 아직
        # 살아 있는지 본다 — 다른 프로세스가 대신 답하지 못하게.
        f"sleep {'%g' % UPDATE_ACK_SETTLE}",
        'kill -0 "$ACK" 2>/dev/null',
    ))


# 앱 번들 신원 — 업데이트로 받은 것이 정말 이 앱인지 확인할 때 쓴다.
BUNDLE_ID = "me.yeongyu.claudepet"
TEAM_ID = "RXGNVSLYF5"          # Developer ID Application: Yeongyu Yang


# 서명자를 못 박는 요구사항. 권한 문자열을 우리가 파싱해 비교하는 대신
# codesign 자신의 요구사항 언어로 검사시킨다 — 인증서 필드(subject.OU =
# Team ID)를 직접 지정하므로 이름이 비슷한 인증서로는 만족시킬 수 없다.
#
# 앞의 '=' 는 반드시 있어야 한다. "이건 파일 경로가 아니라 요구사항 원문"이라는
# 표시라서, 빠지면 codesign 이 문자열을 파일 경로로 보고
# 'No such file or directory / invalid requirement specification' 으로 죽는다
# — 즉 모든 번들을 거부한다. 서명 검사는 하드 리젝이라 그러면 정상 배포본까지
# 전부 거부되어 업데이트가 영구히 막힌다(그 코드를 고치려면 업데이트가 필요한데
# 그 업데이트가 막힌다). 실제로 그렇게 나간 적이 있다.
#
# OU 를 감싼 따옴표는 '있어도 되고 없어도 되는' 쪽이다. 실측하면
# `-R '=... leaf[subject.OU] = RXGNVSLYF5'` 도 rc=0 이다(Team ID 가 영숫자라
# 요구사항 언어의 식별자로 그대로 읽힌다). 따옴표는 두는 게 안전하니 두되,
# '따옴표가 빠지면 죽는다'고 적어 두지는 않는다 — 사실이 아닌 주석은 다음
# 사람이 재확인 대신 그대로 믿는다는 점에서 위의 '=' 만큼 위험하다.
#
# 바꾸기 전에 반드시 실제 codesign 으로 확인할 것 — mock 은 이 문자열을
# 검증하지 못한다. tests/test_signing_contract.py 가 그 확인을 들고 있다.
CODESIGN_REQUIREMENT = (
    '=anchor apple generic and certificate leaf[subject.OU] = "%s"' % TEAM_ID)


def codesign_argv(app_path):
    return ["/usr/bin/codesign", "--verify", "--deep", "--strict",
            "-R", CODESIGN_REQUIREMENT, str(app_path)]


def spctl_argv(app_path):
    # --type execute 가 없으면 다른 정책으로 평가되고, -vv 가 없으면 origin 이
    # 안 찍힌다 — 누가 서명했는지는 origin 에만 있다.
    return ["/usr/sbin/spctl", "--assess", "--type", "execute", "-vv",
            str(app_path)]


def stapler_argv(app_path):
    # stapler 는 stock 머신의 PATH 에 없다. xcrun 을 거쳐야 한다.
    return ["/usr/bin/xcrun", "stapler", "validate", str(app_path)]


def lipo_argv(path):
    return ["/usr/bin/lipo", "-archs", str(path)]


# Mach-O cputype → lipo 가 쓰는 이름. cpusubtype 까지 봐야 갈라지는 건 arm64 뿐이다.
_MACHO_CPU_NAMES = {
    0x01000007: "x86_64",
    0x00000007: "i386",
    0x0100000C: "arm64",
    0x0000000C: "arm",
}
# 'arm64' 를 요구할 때 만족시키는 슬라이스 이름들.
#
# arm64e 는 포인터 인증이 켜진 arm64 변종이고, Apple Silicon 에서 돈다.
# platform.machine() 은 그런 기기에서도 'arm64' 를 돌려주므로, 이름을 글자
# 그대로 비교하면 arm64e 만 든 번들이 '돌지 않는다'고 거부된다 — 실제로는 돈다.
# 우리 배포물은 x86_64 + arm64 라서 지금 이 갈래로 들어오는 번들은 없지만,
# 그때 우연히 맞는 것과 일부러 맞는 것은 다르다. 받아 주는 철자를 여기 적어 둔다.
# 반대 방향은 넣지 않는다: arm64e 를 요구하는 기기에 arm64 슬라이스만 있는
# 번들은 실제로 못 돌 수 있다.
_ARCH_ALIASES = {"arm64": ("arm64", "arm64e")}


def _macho_arches(path):
    """파일의 Mach-O 슬라이스 이름들 → set. Mach-O 가 아니면 빈 set.

    lipo 를 부르지 않고 헤더를 직접 읽는 이유는 두 가지다. 첫째, 외부 도구가
    없거나 대답하지 못하는 상황에서도 아키텍처는 판정할 수 있어야 한다. 둘째,
    이 함수는 '이게 Mach-O 이긴 한가'에도 답한다 — 셸 스크립트를 실행 파일
    자리에 놓으면 여기서 빈 set 이 나온다. 교환에 쓰는 헬퍼가 스크립트면
    디렉터리가 발밑에서 바뀔 때 읽던 자리를 잃고 진단 없이 매달리므로, 그건
    반드시 걸러야 하는 모양이다.
    """
    try:
        with open(path, "rb") as f:
            head = f.read(8)
            if len(head) < 8:
                return set()
            magic = int.from_bytes(head[:4], "big")
            # fat 바이너리. 헤더는 항상 big-endian 이다.
            if magic in (0xCAFEBABE, 0xCAFEBABF):
                count = int.from_bytes(head[4:8], "big")
                if count > 64:              # 말이 안 되는 값 — 신뢰하지 않는다
                    return set()
                wide = magic == 0xCAFEBABF
                size = 32 if wide else 20
                blob = f.read(size * count)
                out = set()
                for i in range(count):
                    rec = blob[i * size:(i + 1) * size]
                    if len(rec) < 8:
                        break
                    cpu = int.from_bytes(rec[:4], "big")
                    sub = int.from_bytes(rec[4:8], "big")
                    name = _slice_name(cpu, sub)
                    if name:
                        out.add(name)
                return out
            # thin 바이너리. 64비트만 우리 대상이지만 32비트도 이름은 낸다.
            for endian, magics in (("little", (0xCFFAEDFE, 0xCEFAEDFE)),
                                   ("big", (0xFEEDFACF, 0xFEEDFACE))):
                if magic in magics:
                    cpu = int.from_bytes(head[4:8], endian)
                    sub = int.from_bytes(f.read(4) or b"\0\0\0\0", endian)
                    name = _slice_name(cpu, sub)
                    return {name} if name else set()
    except OSError:
        return set()
    return set()


def _slice_name(cpu, sub):
    name = _MACHO_CPU_NAMES.get(cpu)
    # arm64 는 cpusubtype 하위 바이트가 2 면 arm64e 다(상위 바이트는 능력 플래그).
    if name == "arm64" and (sub & 0x00FFFFFF) == 2:
        return "arm64e"
    return name


def _bundle_exe_name(app_path, plist):
    """Info.plist 가 지목하는 주 실행 파일의 '이름' → str, 이름이 아니면 None.

    CFBundleExecutable 은 Contents/MacOS 안의 '파일 이름'이지 경로가 아니다.
    그런데 값을 그대로 os.path.join 에 넘기면 번들이 자기 신원 검사의 대상을
    직접 고를 수 있게 된다: "../evil" 은 Contents/evil 로 풀리고,
    "../../../../bin/sh" 는 번들 밖으로 나가며, 절대경로는 join 이 앞을 통째로
    버려 그 경로가 그대로 대상이 된다. 세 경우 모두 '번들 안의 주 실행 파일을
    보았다'는 검사의 전제가 무너진다 — 지금 이것들을 막고 있는 건 아키텍처
    검사가 /bin/sh 에서 Mach-O 헤더를 못 찾는다는 무관한 사실뿐이고, 그건
    이 검사가 한 일이 아니다. 그래서 여기서 이름의 모양부터 못 박는다.

    빈 값은 거부가 아니다 — 키가 없으면 macOS 자신이 번들 이름으로 떨어지므로,
    관례대로 만들어진 멀쩡한 번들을 막지 않도록 같은 폴백을 쓴다.
    """
    name = str(plist.get("CFBundleExecutable") or "")
    if not name:                         # 키가 없으면 번들 이름 관례를 따른다
        name = os.path.basename(str(app_path))
        if name.endswith(".app"):
            name = name[:-4]
        return name
    if "/" in name or os.sep in name:
        print("[update] rejected: CFBundleExecutable is a path, not a name")
        return None
    return name


def _has_required_arches(app_path, want, run=None):
    """실행 파일이 이 기기에서 '실제로' 돌 수 있는지 lipo 로 확인한다.

    자산 이름은 라벨일 뿐이다. claudepet-universal.zip 이라는 이름을 달고
    arm 슬라이스만 들어 있어도 이름 검사는 통과하고, 교체가 끝난 뒤에야
    '열리지 않는 앱'으로 드러난다 — 그때는 이미 옛 앱을 치운 뒤다.

    want 는 호출부(=내려받기를 승인한 거래)가 정한다. 번들에게 무엇이어야
    하냐고 묻지 않는다 — 그렇게 물으면 어떤 번들이든 자기 대답으로 통과한다.
    """
    # 빈 want 는 '아무 아키텍처나 좋다'가 아니라 '기준을 못 받았다'는 뜻이다.
    # 그때 True 를 돌려주면 이 함수 전체가 조용히 무력해진다 — 실제로 그렇게
    # 한 번 죽었다(그때는 want 가 None 이었고, 지금 이 자리는 () 다). 같은
    # 모양이 같은 결과를 내지 않도록, 기준이 없으면 거부한다. 기준을 이 함수가
    # 지어내지도 않는다 — 그건 번들에게 묻는 것과 한 걸음 차이다.
    want = [str(a).strip() for a in (want or ()) if str(a).strip()]
    if not want:
        print("[update] rejected: no architecture requirement to check against")
        return False
    app_path = str(app_path)
    try:
        with open(os.path.join(app_path, "Contents", "Info.plist"), "rb") as f:
            plist = plistlib.load(f)
    except Exception as e:
        print(f"[update] rejected: unreadable Info.plist ({type(e).__name__})")
        return False
    exe_name = _bundle_exe_name(app_path, plist)
    if exe_name is None:
        return False
    # 동봉 python 은 '있으면 검사한다'가 아니라 반드시 검사한다. 조건부로
    # 넣으면 그 파일을 빼는 것만으로 이 검사를 건너뛸 수 있고, 없는 번들은
    # 아래에서 '아무도 있다고 말해 주지 않음'으로 떨어져 거부된다 — 그 거부가
    # 옳다. 이유는 _identity_paths_are_regular_files 에 적어 두었다.
    targets = [os.path.join(app_path, "Contents", "MacOS", exe_name),
               os.path.join(app_path, "Contents", "MacOS", "python")]
    for target in targets:
        # 출처가 둘이다.
        #
        #  · 헤더 — 우리가 직접 읽는다. 이게 권威다. 도구가 없어도 답이 나오고,
        #    Mach-O 가 아닌 것(셸 스크립트 등)은 빈 집합으로 드러난다.
        #  · lipo — 두 번째 의견. 아무 말도 못 하면(rc≠0 이거나 출력이 비면)
        #    '기권'으로 본다. 기권을 '슬라이스가 없다'로 읽으면 도구를 못 부르는
        #    환경에서 멀쩡한 번들이 전부 거부된다.
        #
        # 판정: 말을 한 출처 중 하나라도 '없다'고 하면 거부하고, 아무도 '있다'고
        # 말해 주지 않으면(=둘 다 침묵) 역시 거부한다. 침묵을 통과로 두면
        # 실행 파일 자리에 Mach-O 가 아닌 것을 놓아 검사를 건너뛸 수 있다.
        header = _macho_arches(target)
        rc, out = (run or _run_signing_tool)(lipo_argv(target))
        lipo_have = set(out.split()) if rc == 0 else set()

        affirmed = False
        for source in (header, lipo_have):
            if not source:
                continue                    # 기권
            for a in want:
                if not (set(_ARCH_ALIASES.get(a, (a,))) & source):
                    print(f"[update] rejected: bundle has no {a} slice")
                    return False
            affirmed = True
        if not affirmed:
            print("[update] rejected: could not read the architectures of a "
                  "bundled executable")
            return False
    return True


def _identity_paths_are_regular_files(app_path):
    """번들의 '정체'를 정하는 두 파일은 링크가 아닌 보통 파일이어야 한다.

    Info.plist 와 주 실행 파일이 그 둘이다. .claude_pet 트리의 링크 금지
    규칙 밖에 있어서, 여기만 링크로 바꿔 두면 신원 검사가 엉뚱한 파일을 읽는다.
    """
    app_path = str(app_path)
    plist_path = os.path.join(app_path, "Contents", "Info.plist")
    if os.path.islink(plist_path) or not os.path.isfile(plist_path):
        print("[update] rejected: Info.plist is not a regular file")
        return False
    try:
        with open(plist_path, "rb") as f:
            plist = plistlib.load(f)
    except Exception as e:
        print(f"[update] rejected: unreadable Info.plist ({type(e).__name__})")
        return False
    exe_name = _bundle_exe_name(app_path, plist)
    if exe_name is None:
        return False
    exe = os.path.join(app_path, "Contents", "MacOS", exe_name)
    if os.path.islink(exe) or not os.path.isfile(exe):
        print("[update] rejected: main executable is not a regular file")
        return False
    # 교환 헬퍼도 '번들의 정체'에 속한다.
    #
    # 교체는 Contents/MacOS/python 으로 renamex_np(RENAME_SWAP) 을 부른다.
    # 그게 없으면 교체는 mv 두 번짜리 폴백으로 내려가고, 그 갈래에는 설치
    # 경로가 실제로 비는 구간이 있다 — 하필 거기서 죽으면 사용자에게는 앱이
    # 아예 없다. 그리고 그 자리에 셸 스크립트가 놓이면 훨씬 나쁘다: /bin/sh 는
    # 스크립트를 조금씩 읽어 가며 실행하는데 디렉터리가 발밑에서 바뀌면 읽던
    # 자리를 잃고, 로그도 타임아웃도 없이 영영 매달린다. 그래서 '있으면 좋은
    # 것'이 아니라 없으면 거부한다. 'Mach-O 인가'는 여기서 묻지 않는다 —
    # _has_required_arches 가 '아무 출처도 슬라이스를 확언하지 못하면 거부'로
    # 이미 그 모양을 걸러낸다.
    #
    # **현실적인 고장은 '없음'이 아니라 '있는데 조금 틀림'이다.** 설치된 v0.19
    # 를 직접 들여다보면 Contents/MacOS/python 이 -rwxr-xr-x 의 Mach-O arm64 로
    # 실제로 들어 있다. 그러니 '옛 빌드에는 없다'를 전제로 이 검사를 무르면 안
    # 된다 — 그 전제는 사실이 아니다. 반대로, 파일이 있고 정규 파일이고 슬라이스
    # 까지 맞는데 실행 비트만 빠진 번들은 얼마든지 만들어질 수 있고, 그때
    # 교환은 그냥 안 된다. os.path.exists() 는 그 넷 중 무엇도 보지 못한다
    # (링크를 따라가고, 디렉터리에도 True 를 준다).
    #
    # 그래서 lstat 으로 본다: 링크가 아니고, 정규 파일이고, 실행 가능해야 한다.
    # 'Mach-O 인가'와 '이 기기의 슬라이스가 있는가'는 _has_required_arches 가
    # 같은 검증 안에서 답한다(그쪽 targets 에 무조건 들어간다). 둘 다
    # validate_update_app 안, 교체 셸을 띄우기 '전'에 끝난다.
    #
    # 하드 리젝이라 빌드가 이 파일을 빼면 모든 클라이언트의 업데이트가 막힌다.
    # 그게 이 검사의 값이기도 하다: 빠진 채로 나가는 것이 더 나쁜 결과다.
    helper = os.path.join(app_path, "Contents", "MacOS", "python")
    try:
        hst = os.lstat(helper)
    except OSError:
        print("[update] rejected: bundled exchange helper "
              "(Contents/MacOS/python) is missing")
        return False
    if not stat.S_ISREG(hst.st_mode):
        # 링크(끊어진 것 포함)·디렉터리·장치 파일이 전부 여기서 걸린다.
        print("[update] rejected: bundled exchange helper "
              "(Contents/MacOS/python) is not a regular file")
        return False
    if not hst.st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH):
        print("[update] rejected: bundled exchange helper "
              "(Contents/MacOS/python) is not executable")
        return False
    return True


def _run_signing_tool(argv, timeout=60):
    """서명 도구 한 번 실행 → (returncode, 출력). 못 돌리면 (None, "").

    타임아웃이 있는 이유: 이 함수는 새로고침 스레드에서 불린다. 도구가 멈추면
    예전에는 스레드째로 걸렸다.
    """
    try:
        p = subprocess.run(argv, capture_output=True, **_tool_text(),
                           timeout=timeout)
    except Exception as e:
        print(f"[update] rejected: {os.path.basename(argv[0])} could not run "
              f"({type(e).__name__})")
        return (None, "")
    out = p.stdout if isinstance(p.stdout, str) else ""
    err = p.stderr if isinstance(p.stderr, str) else ""
    return (p.returncode, err + out)


def _signature_is_ours(app_path, run=None):
    """서명이 유효하고 '우리 Team ID' 인지. 확인 자체를 못 하면 False."""
    rc, _out = (run or _run_signing_tool)(codesign_argv(app_path))
    if rc != 0:
        print("[update] rejected: signature missing, invalid, or not ours")
        return False
    return True


def _signed_by_us(app_path, run=None):
    """Gatekeeper 평가 + '누구 것인지'까지. 확인 자체를 못 하면 False.

    rc 만 보면 아무 의미가 없다. spctl 은 공증된 남의 앱도 통과시킨다 —
    Chrome 이 rc=0 에 source=Notarized Developer ID 까지 그대로 나온다. 그래서
    origin 의 Team ID 를 확인해야 하고, 그게 이 검사의 유일한 판별 신호다.

    그 신호는 origin '줄'에서 읽어야 한다. 예전에는 출력 전체에 대고
    `TEAM_ID not in out` 를 봤는데, spctl 출력의 첫 줄은 평가한 '경로'다:

        /Applications/ClaudePet.app: accepted
        source=Notarized Developer ID
        origin=Developer ID Application: Yeongyu Yang (RXGNVSLYF5)

    즉 판별 신호를 파일 이름이 대신 낼 수 있었다 — 번들을
    `/tmp/RXGNVSLYF5.app` 로 옮겨 두면 origin 이 무엇이든 통과한다. 우리가
    검사 대상의 경로를 정하는 지금 갈래로는 닿지 않지만, 검사의 유일한
    판별 신호가 검사 대상의 이름으로 만들어질 수 있다는 것 자체가 결함이고,
    닿지 않는다는 사실은 이 함수가 아니라 호출부가 들고 있는 성질이다.

    괄호까지 요구하지는 않는다. 실측한 origin 은 `... (RXGNVSLYF5)` 이지만,
    그 표기를 Apple 이 약속한 적은 없다 — 약속받지 않은 모양에 하드 리젝을
    걸면 표기가 바뀌는 날 모든 클라이언트의 업데이트가 영구히 막힌다(위
    CODESIGN_REQUIREMENT 의 '=' 와 같은 사고다). 줄을 좁히는 것만으로 파일
    이름이 신호를 대신하는 길은 이미 사라진다.
    """
    rc, out = (run or _run_signing_tool)(spctl_argv(app_path))
    if rc != 0:
        print("[update] rejected: not notarized / rejected by Gatekeeper")
        return False
    origin = None
    for line in str(out).splitlines():
        line = line.strip()
        if line.startswith("origin="):
            origin = line[len("origin="):]
            break
    if origin is None:
        # -vv 를 줬는데도 origin 이 없다는 건 '누가 서명했는지 모른다'는 뜻이다.
        print("[update] rejected: Gatekeeper reported no origin")
        return False
    if TEAM_ID not in origin:
        print("[update] rejected: Gatekeeper did not attribute the app to us")
        return False
    return True


def _ticket_is_stapled(app_path, run=None):
    """공증 티켓이 번들에 붙어 있는지. 확인 자체를 못 하면 False.

    공증은 됐지만 티켓이 안 붙은 번들은 네트워크가 없을 때 실행이 막힌다.
    """
    rc, out = (run or _run_signing_tool)(stapler_argv(app_path))
    if rc != 0:
        print("[update] rejected: no stapled notarization ticket")
        return False
    if "The validate action worked" not in out:
        print("[update] rejected: stapler did not confirm the ticket")
        return False
    return True


def _bundle_tree_is_contained(root):
    """번들 트리의 모든 경로가 번들 안에 머무는지.

    심볼릭 링크 자체를 금지하지는 않는다. py2app 번들에는 Python.framework 의
    링크(Versions/Current 등)가 반드시 들어 있어서, 전면 금지는 우리가 내보내는
    배포본을 전부 거부한다 — 위 '=' 빠진 요구사항과 똑같이, 합성 테스트는 다
    통과하면서 업데이트만 영구히 죽는 모양이다. 금지하는 건 '밖으로 나가는'
    링크다: 절대경로 대상, 그리고 번들 밖으로 풀리는 대상.

    **하드링크는 이 검사가 볼 수 없다 — 원리상 그렇다.** 하드링크는 같은
    아이노드에 붙은 또 하나의 '이름'이지 다른 곳을 가리키는 표지가 아니라서,
    번들 안의 하드링크는 realpath 를 취해도 번들 안이다. 즉 아래 봉쇄 검사는
    통과하는데 그 파일의 내용은 번들 밖의 파일과 같은 실체다. 여기에 검사를
    더 붙여서 막을 수 있는 성질이 아니니(st_nlink>1 은 우리 배포물의 정상
    파일에도 붙을 수 있다) 막지 않고 한계로 적어 둔다.

    지금 이 한계로 들어올 길은 없다. 번들은 zip 으로만 오고 zip 포맷에는
    하드링크 멤버가 없어서, 푼 트리에 하드링크가 생길 수 없다. 그러니 이건
    '뚫려 있는 구멍'이 아니라 '전달 수단이 바뀌면 다시 봐야 하는 자리'다 —
    tar 나 ditto 아카이브처럼 하드링크를 실어 나르는 포맷을 받게 되면
    _zip_members_are_safe 자리에서 그 포맷의 링크를 막아야 하고, 이 함수가
    대신 잡아 주리라 기대하면 안 된다.
    """
    root = os.path.abspath(str(root))
    real_root = os.path.realpath(root)
    if os.path.islink(root):
        print("[update] rejected: bundle root is a symlink")
        return False
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for name in list(dirnames) + list(filenames):
            p = os.path.join(dirpath, name)
            if os.path.islink(p) and os.path.isabs(os.readlink(p)):
                print("[update] rejected: absolute symlink target in bundle")
                return False
            real = os.path.realpath(p)
            if real != real_root and not real.startswith(real_root + os.sep):
                print("[update] rejected: bundle path resolves outside "
                      "the bundle")
                return False
    return True


def _seed_tree_has_no_symlink(res):
    """.claude_pet 트리에는 링크가 하나도 없어야 한다.

    프레임워크 링크와 규칙이 다른 이유는 출처다. 저 링크들은 Apple 과 py2app
    이 만든 것이고 우리가 손대지 않으며 상대경로로 번들 안에 머문다. 이 트리는
    '우리 것'이고 시더가 사용자 홈으로 복사하는 원본이며, 우리가 넣은 링크는
    하나도 없다 — 그러니 여기 링크가 있다는 건 우리가 만든 게 아니라는 뜻이다.
    조상 폴더 하나만 링크여도 그 아래는 전부 평범한 파일로 보이는데 실제로는
    링크 너머 남의 파일이고, _default_bundled_pet_dir 은 isdir() 이 링크를
    따라가 True 가 되므로 그대로 시드 원본이 된다.
    """
    res = str(res)
    if not os.path.lexists(res):
        return True                    # 자산 누락은 경고지 거부가 아니다
    if os.path.islink(res):
        print("[update] rejected: bundled path is a symlink (.claude_pet)")
        return False
    for dirpath, dirnames, filenames in os.walk(res, followlinks=False):
        for name in list(dirnames) + list(filenames):
            p = os.path.join(dirpath, name)
            if os.path.islink(p):
                rel = os.path.relpath(p, res)
                print(f"[update] rejected: bundled path is a symlink ({rel})")
                return False
    return True


def validate_update_app(app_path, expect_version, run=None, expect_arches=None):
    """받은 .app 이 '우리 앱의 그 버전'이 맞는지 교체 전에 확인한다.

    확인하는 것: 번들 ID · 버전 · 트리 봉쇄 · 코드 서명 · 공증 · 티켓.
    하나라도 어긋나면 False — 엉뚱하거나 손상된 번들로 멀쩡한 설치본을
    갈아치우지 않기 위해서다. 동봉 펫 자산이 '빠진' 것만은 진단으로 넘긴다:
    그것 때문에 업데이트를 막으면 옛 클라이언트가 영영 갇힌다(빌드 쪽에서
    막을 수 있는 실수라 여기서 하드 게이트를 걸 이유가 없다).

    run 은 서명 도구를 부르는 자리(argv → (rc, 출력)). 기본은 실제 실행이고,
    테스트가 여기에 끼어들어 '우리가 만든 argv' 를 그대로 확인할 수 있다.
    도구를 못 돌리면 rc 가 None 이라 전부 거부로 떨어진다(fail-closed).
    """
    app_path = str(app_path)
    # 기대 버전 없이는 통과시키지 않는다. 예전에는 None 이면 버전 검사를
    # 통째로 건너뛰었는데, 그건 '아무 버전이나 좋다'와 같은 말이라 태그와
    # 다른 번들이 그대로 설치될 수 있었다.
    if not str(expect_version or "").strip():
        print("[update] rejected: no expected version to verify against")
        return False
    try:
        with open(os.path.join(app_path, "Contents", "Info.plist"), "rb") as f:
            plist = plistlib.load(f)
    except Exception as e:
        print(f"[update] unreadable Info.plist: {type(e).__name__}")
        return False
    if plist.get("CFBundleIdentifier") != BUNDLE_ID:
        print("[update] rejected: bundle identifier does not match")
        return False
    # 두 버전 키가 모두 태그와 같아야 한다. 하나만 봐 주면 한쪽이 낡은 번들이
    # 통과하고, 업데이터는 그 낡은 값을 기준으로 다시 업데이트를 권한다.
    want = str(expect_version).strip()
    for key in ("CFBundleShortVersionString", "CFBundleVersion"):
        if str(plist.get(key) or "") != want:
            print(f"[update] rejected: {key} does not match the release tag")
            return False
    # 서명 검사보다 먼저, 트리가 번들 밖으로 새는지부터 본다 — 프로세스를
    # 띄우지 않고 끝나고, 매니페스트에 없는 경로의 링크는 여기서만 걸린다.
    if not _bundle_tree_is_contained(app_path):
        return False
    if not _identity_paths_are_regular_files(app_path):
        return False
    # 이름이 universal 이어도 슬라이스가 없으면 이 기기에서 안 돈다.
    #
    # 호출부가 아무 말이 없으면 '이 기기'를 기준으로 삼는다. 예전에는 그냥
    # 검사를 건너뛰었는데, 그건 '아키텍처는 무엇이든 좋다'와 같은 말이라
    # 여기서 이 기기에서 뜨지도 못할 번들이 그대로 통과했다. 기준을 기기에
    # 묻는 것은 번들에 묻는 것과 다르다 — 번들에 물으면 어떤 번들이든 자기
    # 대답으로 통과한다.
    if expect_arches is None:
        import platform
        expect_arches = (platform.machine(),)
    if not _has_required_arches(app_path, expect_arches, run):
        return False
    # '유효하게 서명됨'만으로는 부족하다 — Developer ID 는 누구나 받을 수 있으니
    # 서명자가 우리인지(Team ID)까지 못 박는다. 그래서 -R 로 요구사항을 준다.
    if not _signature_is_ours(app_path, run):
        return False
    # 서명이 우리 것이어도 공증을 안 받았을 수 있다 → Gatekeeper 평가까지.
    if not _signed_by_us(app_path, run):
        return False
    # 공증됐어도 티켓이 안 붙어 있으면 오프라인에서 실행이 막힌다.
    if not _ticket_is_stapled(app_path, run):
        return False
    # 동봉 자산 점검. 빠진 것과 심볼릭 링크는 무게가 다르다:
    #   · 빠진 파일 → 그 펫만 안 깔릴 뿐이므로 진단만 남기고 통과. 이것 때문에
    #     업데이트 자체를 막으면 사용자는 옛 버전에 갇힌다.
    #   · 심볼릭 링크 → 서명된 배포물에는 있을 이유가 없다. 링크는 번들 밖
    #     아무 곳이나 가리킬 수 있으니 거부한다.
    res = os.path.join(app_path, "Contents", "Resources", ".claude_pet")
    # 잎(파일)만 보면 안 된다. 조상 폴더 하나가 링크면 그 아래 파일은 전부
    # 평범한 정규 파일로 보이지만, 실제로는 링크 너머의 남의 파일이다. 매니페스트
    # 경로만 훑는 것도 부족하다 — 목록에 없는 자리의 링크가 그대로 통과한다.
    # 그래서 이 트리는 통째로 훑고, 링크가 하나라도 있으면 거부한다.
    if not _seed_tree_has_no_symlink(res):
        return False
    members = [(name, os.path.join(res, name)) for name in BUNDLED_PET_README]
    members += [(f"pets/{pet}/{name}", os.path.join(res, "pets", pet, name))
                for pet in BUNDLED_PET_IDS for name in BUNDLED_PET_FILES]
    missing = [rel for rel, p in members if not os.path.isfile(p)]
    if missing:
        print(f"[update] bundled pet assets incomplete ({len(missing)} paths); "
              "seeding will skip them")
    return True


def poll_github_update(state, now=None):
    """새 버전 확인 1회 → status. 쿨다운/보류 상태를 규칙대로 갱신한다.

    · status != 'failed' 일 때만 재확인 쿨다운(_upd_cache["t"])을 찍는다.
      (예전에는 확인 '전에' 찍어서, 한 번 실패하면 6시간 내내 재확인이 막혔다)
    · status == 'update' 일 때만 state["update"] 에 (버전, zip_url) 을 넣는다.
    """
    status, tag, url = check_github_update()
    if status != "failed":
        _upd_cache["t"] = time.time() if now is None else now
    if status == "update":
        # (버전, zip_url) 그대로 둔다. 고른 자산의 이름·아키텍처는
        # _upd_cache["choice"] 가 들고 있고 install_github_update 가 거기서
        # 읽는다 — 이 튜플의 모양은 다른 곳에서 기대하는 계약이라 늘리지 않는다.
        state["update"] = (tag, url)
    return status


def _zip_members_are_safe(zip_path):
    """풀기 '전에' 아카이브를 본다. 밖으로 나가는 게 하나라도 있으면 거부.

    푼 뒤에 검사하면 늦다 — 번들 밖으로 나가는 멤버는 임시 폴더 바깥에 이미
    쓰인 뒤이고, 우리가 훑는 건 풀린 .app 안쪽뿐이라 영영 안 보인다. 즉 풀고
    나서 트리가 깨끗한 것은 '탈출이 없었다'는 증거가 아니라 탈출의 '결과'다.

    이름만 보는 것으로는 부족하다. 심볼릭 링크 멤버는 이름이 아니라 '내용'이
    가리키는 곳으로 나간다: 링크 하나를 멀쩡한 상대 이름으로 넣고, 그 아래
    경로에 멤버를 하나 더 넣으면, 이름에는 '..' 도 절대경로도 없는데 풀 때
    링크를 '통과해' 바깥에 쓰인다. 그래서 링크는 이름이 아니라 external_attr
    의 모드로 찾아내고, 대상까지 읽어 본다.

    py2app 번들이 정상적으로 담고 있는 프레임워크 링크(상대경로, 번들 안)는
    통과시킨다 — 그걸 막으면 우리 배포본이 전부 거부되어 업데이트가 영구히
    죽는다.
    """
    try:
        with zipfile.ZipFile(zip_path) as zf:
            infos = zf.infolist()
            links = {}
            for info in infos:
                mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode):
                    links[info.filename.rstrip("/")] = zf.read(info).decode(
                        "utf-8", "replace")
    except Exception as e:
        print(f"[update] rejected: unreadable archive ({type(e).__name__})")
        return False
    names = [i.filename for i in infos]
    for name in names:
        if name.startswith("/") or os.path.isabs(name):
            print("[update] rejected: archive member is an absolute path")
            return False
        if ".." in name.replace("\\", "/").split("/"):
            print("[update] rejected: archive member escapes the archive root")
            return False
    for link, target in links.items():
        if target.startswith("/") or os.path.isabs(target):
            print("[update] rejected: archive symlink points to an absolute "
                  "path")
            return False
        # 링크가 놓일 자리에서 대상을 풀어 본다. 아카이브 루트 밖으로 나가면
        # 그 링크를 통해 무엇이든 바깥에 쓸 수 있다.
        landing = os.path.normpath(
            os.path.join(os.path.dirname(link), target))
        if landing == ".." or landing.startswith("../"):
            print("[update] rejected: archive symlink escapes the archive root")
            return False
    # 링크를 '통과하는' 멤버. 대상이 안쪽이어도, 링크 밑에 쓰는 것은 우리가
    # 검사한 트리가 아닌 곳에 쓰는 것이다 — 안전을 증명할 수 없으면 거부한다.
    for name in names:
        clean = name.rstrip("/")
        for link in links:
            if clean != link and clean.startswith(link + "/"):
                print("[update] rejected: archive member is written through "
                      "a symlink")
                return False
    return True


def _download_update_zip(zip_url, dest):
    """업데이트 zip 을 받는다. 반드시 '끝난다' — 성공이든 예외든.

    urllib.request.urlretrieve 를 쓰지 않는 이유는 하나다: 그 함수에는 타임아웃을
    줄 자리가 없다. 이 파일의 다른 모든 HTTPS 호출은 timeout=10 을 주는데
    (fetch_api_cost, _fetch_oauth_usage, check_github_update) 여기만 없었고,
    socket.setdefaulttimeout 도 어디에도 없어서 이 한 줄만 None 을 물려받았다.

    그게 왜 보통의 멈춤보다 나쁜지는 위 UPDATE_DOWNLOAD_* 에 적어 두었다 —
    이 호출은 업데이트 잠금 안에 있다.

    **실패는 잠금을 놓는다. 그건 의도한 것이다.** 예외는 호출부의 finally 까지
    올라가 lock_fd 를 닫으므로, 다음 시도는 정상적으로 잠금을 다시 잡는다.
    받다 실패한 것은 되돌릴 상태를 아무것도 남기지 않으니(임시 폴더도 같은
    finally 가 지운다) 재시도를 막을 이유가 없다. 여기서 잠금을 붙들어 두는
    설계는 '한 번 끊긴 회선'을 '영구 고장'으로 바꾸는 것뿐이다.
    """
    deadline = time.monotonic() + UPDATE_DOWNLOAD_DEADLINE
    total = 0
    with urllib.request.urlopen(
            zip_url, timeout=UPDATE_DOWNLOAD_TIMEOUT) as r, \
            open(dest, "wb") as f:
        while True:
            chunk = r.read(64 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > UPDATE_DOWNLOAD_MAX:
                raise OSError("update download exceeded the size limit")
            if time.monotonic() > deadline:
                # 소켓 타임아웃은 매 읽기가 제때 오면 영원히 안 걸린다.
                # 끝나는 것을 보장하는 건 이 검사다.
                raise OSError("update download exceeded the time limit")
            f.write(chunk)
    return total


def _empty_dir_at(dfd):
    """열려 있는 디렉터리 fd '아래'를 비운다(그 디렉터리 자신은 남긴다).

    모든 동작이 fd 기준(dir_fd=)이라 경로 문자열을 다시 해석하지 않는다.
    중간에 조상 이름이 바뀌어도 우리가 지우는 것은 계속 '열어 둔 그 객체'
    아래다. 하위 디렉터리도 O_NOFOLLOW 로 열어 들어가므로 링크를 따라
    번들 밖으로 나가지 않는다.

    **그 보장은 조상에만 걸려 있었지 자식에는 걸려 있지 않았다.** 여기서 자식을
    고르는 것은 listdir 이 준 '이름'이고, lstat 으로 종류를 본 뒤 다시 그 이름으로
    열거나 지웠다 — 그 사이에 자식 이름이 바뀌면 남의 트리를 지우거나 그 안으로
    내려간다. 그래서 lstat 이 준 신원을 자식마다 들고, 실제 동작 직전에 대조한다:
    디렉터리는 열어서 fstat 으로(이쪽은 핸들이라 확실하다), 파일은 열어서
    fstat 으로 확인한 뒤 지운다. 어긋나면 그 자식은 통째로 건너뛴다.
    """
    for name in os.listdir(dfd):
        try:
            st = os.lstat(name, dir_fd=dfd)
        except OSError:
            continue
        ident = _ident(st)
        if stat.S_ISDIR(st.st_mode):
            sub = _open_dir_ident_at(dfd, name, ident)
            if sub is None:
                continue        # 링크·다른 객체로 바뀌었거나 사라졌다
            try:
                _empty_dir_at(sub)
            finally:
                os.close(sub)
            if not _is_ident_at(dfd, name, ident):
                continue
            try:
                os.rmdir(name, dir_fd=dfd)
            except OSError:
                pass
        elif stat.S_ISREG(st.st_mode):
            if not _unlink_ident_at(dfd, name, ident):
                continue
        else:
            # 심볼릭 링크·FIFO·소켓·장치 노드는 열어서 신원을 볼 수 없다
            # (O_NOFOLLOW 가 링크를 거절하고, FIFO 는 열다가 매달릴 수 있다).
            # 핸들이 없으면 lstat 을 한 번 더 해 대조하는 것이 남은 최선이고,
            # 그것으로 닫히는 것이 아니라 좁아질 뿐이라는 것도 그대로다.
            # 이 갈래에서 사라질 수 있는 최악은 남의 링크·특수 파일 하나다.
            try:
                if _ident(os.lstat(name, dir_fd=dfd)) != ident:
                    continue
                os.unlink(name, dir_fd=dfd)
            except OSError:
                pass


def _discard_owned_dir(path, expect_ino):
    """(st_dev, st_ino) 가 expect_ino 인 '그 디렉터리'만 지운다 → 지웠으면 True.

    lstat 으로 확인한 뒤 shutil.rmtree(path) 하는 방식과 다르다. 그 방식은
    확인한 '이름'을 다시 해석하므로, 확인과 삭제 사이에 그 이름이 남의 것으로
    바뀌면 남의 트리를 통째로 지운다. lstat 을 한 번 더 하는 것으로는 창이
    좁아질 뿐 닫히지 않는다 — 매번 다시 여는 것은 매번 다시 해석하는 것이다.

    그래서 이름이 아니라 '열어 둔 객체'를 지운다: 부모를 O_NOFOLLOW 로 열고,
    그 부모 fd 기준으로 대상을 O_NOFOLLOW 로 열고, fstat 으로 신원을 확인한 뒤,
    그 fd 아래를 통째로 비운다. 확인한 fd 와 비우는 fd 가 같은 것이라 그 사이에
    끼어들 이름이 없다.

    마지막 rmdir 하나만 이름을 쓴다. 그건 피할 수 없다 — POSIX 에는 '이
    아이노드를 지워라'가 없다. 대신 그 시점의 대상은 '비어 있는 디렉터리'이고
    rmdir 은 비어 있을 때만 성공하므로, 최악의 경우에도 사라지는 것은 남의 빈
    디렉터리 하나지 남의 자료가 아니다. 이 남은 창을 없애려면 커널이 주지 않는
    연산이 필요하다.
    """
    path = str(path)
    parent, name = os.path.dirname(path) or "/", os.path.basename(path)
    if not name:
        return False
    try:
        pfd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return False
    try:
        # 우리가 만든 그것이 아니면 남긴다 — 폴더 하나가 남는 것이 남의 자료를
        # 지우는 것보다 낫다. 확인과 사용이 같은 fd 라 그 사이에 끼어들 이름이
        # 없다.
        fd = _open_dir_ident_at(pfd, name, expect_ino)
        if fd is None:
            return False
        try:
            _empty_dir_at(fd)
        finally:
            os.close(fd)
        # rmdir 직전에 한 번 더 대조한다. 위에서 적었듯 이 한 걸음의 창은 닫히지
        # 않지만, 좁히지 않을 이유도 없다.
        if not _is_ident_at(pfd, name, expect_ino):
            return False
        try:
            os.rmdir(name, dir_fd=pfd)
        except OSError:
            return False
        return True
    finally:
        os.close(pfd)


def _discard_owned_path(path):
    """지금 그 자리에 있는 '그 객체'만 지운다 → 지웠으면 True.

    종류를 가리지 않는다(파일·폴더·링크·특수 파일). lstat 으로 종류와 신원을
    한 번에 읽고, 실제 삭제 직전에 그 신원과 대조한다 — 이름으로 확인하고
    이름으로 지우면 그 사이에 바뀐 것을 지운다.

    갈래마다 닿을 수 있는 보장이 다르고, 그 차이가 이 함수의 전부다:

    · 폴더  → _discard_owned_dir. 부모를 O_NOFOLLOW 로 열고, 대상을 열어
      fstat 으로 확인한 뒤 '그 fd 아래를' 비운다.
    · 정규 파일 → _unlink_ident_at. 열어서 신원을 확인한 뒤 이름으로 지운다.
    · 링크·FIFO·소켓·장치 노드 → 열어서 신원을 볼 수 없다(O_NOFOLLOW 가 링크를
      거절하고, FIFO 는 열다가 매달릴 수 있다). lstat 을 한 번 더 해 대조하는
      것이 남은 최선이고, 창이 닫히는 게 아니라 좁아질 뿐이라는 것도 그대로다.
      **이 갈래를 빼면 안 된다** — 사용자가 ~/.claude_pet.json 을 다른 곳으로
      심볼릭 링크해 두었을 때 완전 삭제가 그 링크를 남긴다. 지우는 것은 링크
      하나지 그 너머가 아니다.
    """
    path = str(path)
    parent, name = os.path.dirname(path) or "/", os.path.basename(path)
    if not name:
        return False
    try:
        st = os.lstat(path)
    except OSError:
        return False
    ident = _ident(st)
    if stat.S_ISDIR(st.st_mode):
        return _discard_owned_dir(path, ident)
    try:
        pfd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return False
    try:
        if stat.S_ISREG(st.st_mode):
            return _unlink_ident_at(pfd, name, ident)
        try:
            if _ident(os.lstat(name, dir_fd=pfd)) != ident:
                return False
            os.unlink(name, dir_fd=pfd)
            return True
        except OSError:
            return False
    finally:
        os.close(pfd)


def install_github_update(zip_url, app_path=None, expect_version=None,
                          expect_arches=None, expect_asset=None):
    """새 zip 다운로드 → 현재 앱 번들 교체 → 재실행 예약. 성공 시 True(=종료해야 함).

    expect_version(릴리즈 태그)은 필수다. 비어 있으면 아무것도 받지 않고
    False — 확인할 기준이 없는 설치는 '아무 번들이나 좋다'와 같은 말이다.

    expect_asset / expect_arches 는 '자산을 고른 그 거래'가 정한 값이고, 여기서
    다시 만들어 내지 않는다. 아래로 내려가며 다시 유도한 값은 결국 번들 자신이
    대답할 수 있는 값이 되고, 번들이 대답할 수 있는 검사는 언제나 통과한다.
    check_github_update() 가 고른 근거를 _upd_cache["choice"] 에 남기므로,
    호출부가 넘겨주지 않았을 때만 그 기록에서 읽는다 — 기록에서 읽는 것은
    '고른 그 거래'를 그대로 쓰는 것이지 다시 유도하는 것이 아니다.
    """
    # 검사 기준이 없으면 내려받기도 전에 멈춘다.
    if not str(expect_version or "").strip():
        print("[update] refused: no expected version to verify against")
        return False
    choice = _upd_cache.get("choice") or {}
    if expect_asset is None:
        expect_asset = choice.get("asset")
    if expect_arches is None and choice.get("arch"):
        expect_arches = (choice["arch"],)
    # 이름과 아키텍처가 서로 맞는지 여기서 한 번 더 못 박는다.
    #
    # 자산은 '이름'으로 고르고, 설치는 '아키텍처'로 검사한다. 그 둘은
    # UPDATE_ASSET_NAMES 라는 하나의 표에서 나왔는데, 고른 뒤로는 따로 여행한다
    # — 중간 어디선가 한쪽만 바뀌어도 알아채는 곳이 없었다. 고를 때 쓴 그 표에
    # 다시 비춰 보면, 이름과 아키텍처가 어긋난 조합은 여기서 멈춘다.
    #
    # URL 의 마지막 경로 조각을 이름과 비교하는 방법은 쓰지 않는다. 그건
    # GitHub 이 자산 URL 을 어떻게 짓는지에 기대는 것이라 우리 불변식이 아니다.
    if expect_asset and expect_arches:
        for arch in expect_arches:
            allowed = UPDATE_ASSET_NAMES.get(str(arch))
            if not allowed or str(expect_asset).strip().lower() not in allowed:
                print("[update] refused: the selected asset name does not "
                      "match the architecture it was selected for")
                return False
    # 서명 검사가 뒤에 있어도 평문 HTTP 는 받지 않는다. 안 받는 게 가장 싸다.
    if urllib.parse.urlparse(str(zip_url)).scheme != "https":
        print("[update] refused: update url is not https")
        return False
    if app_path is None:
        try:
            from Foundation import NSBundle
            app_path = str(NSBundle.mainBundle().bundlePath())
        except Exception:
            return False
    if not str(app_path).endswith(".app"):
        return False
    # 거래를 여는 첫 동작이 잠금이다. 내려받기까지 덮는 것은 의도한 것이다 —
    # 잠금이 스테이징 직전에야 걸리면, 그 전까지 두 업데이터가 나란히 받아
    # 놓고 한쪽만 통과하는 낭비가 생기고, 무엇보다 '거래의 시작'과 '직렬화의
    # 시작'이 어긋나 어디까지가 보호 구간인지 말할 수 없게 된다.
    lock_fd = _acquire_update_lock(app_path)
    if lock_fd is None:
        return False               # 다른 업데이터가 진행 중이거나 잠금이 수상하다
    # mkdtemp 는 반드시 try '안'이다.
    #
    # 밖에 두면 여기서 OSError 가 났을 때(TMPDIR 이 사라졌거나 디스크가 찼거나)
    # 아래 finally 가 아예 실행되지 않아 잠금 fd 가 이 프로세스에 그대로 남는다.
    # 그러면 flock 은 살아 있는데 그걸 들고 아무 일도 하지 않는 상태가 되어,
    # 이 프로세스가 사는 동안 이후의 모든 업데이트가 잠금을 못 잡고 조용히
    # 실패한다 — 잠금이 있는 채로 잠금이 하는 일만 없어지는, 가장 알아채기
    # 어려운 형태의 고장이다. 예외를 던지고 나가는 것도 실패지만, 다음 주기에
    # 다시 시도할 수 있는 실패와 다시는 못 하는 실패는 다르다.
    #
    # d 를 먼저 None 으로 두는 것도 같은 이유다. mkdtemp 가 실패하면 finally 가
    # 아직 만들어지지 않은 이름을 지우려 들면 안 된다.
    d = None
    d_ino = None
    ok = False
    try:
        d = tempfile.mkdtemp()
        # 만들자마자 신원을 잡는다. 아래 finally 는 이 값으로만 지운다 —
        # 신원을 나중에 다시 구하면 그 사이에 바뀐 것을 잡는다.
        d_ino = _ident(os.lstat(d))
        zp = os.path.join(d, "u.zip")
        _download_update_zip(zip_url, zp)
        if not _zip_members_are_safe(zp):
            return False               # 푸는 순간 밖에 쓰이므로 풀기 전에 막는다
        subprocess.run(["/usr/bin/ditto", "-x", "-k", zp, d], check=True)
        newapp = os.path.join(d, "ClaudePet.app")
        if not os.path.isdir(newapp):
            return False
        # 거래도 기록도 아무 말이 없을 때만 이 기기에 묻는다. 번들에는 절대
        # 묻지 않는다 — 번들에게 "너는 무슨 아키텍처여야 하니" 라고 물으면
        # 어떤 번들이든 자기 대답으로 통과한다.
        if expect_arches is None:
            import platform
            expect_arches = (platform.machine(),)
        if not validate_update_app(newapp, expect_version,
                                   expect_arches=expect_arches):
            return False               # 신원/버전/서명/아키텍처 불일치 → 그대로
        # 여기까지는 '푼 것'을 검사했을 뿐이다. 교체되는 건 그게 아니라 설치
        # 경로 옆에 만든 복사본이므로, 그 복사를 여기서 직접 만들고 '그것을'
        # 다시 통째로 검사한다. 검사한 트리와 설치되는 트리가 같아야 한다 —
        # 검사 뒤에 또 한 번 복사하면 그 사이의 변조는 아무도 못 본다.
        #
        # 스테이지 이름을 '차지해서' 얻는다. 예전에는 이름을 짓자마자
        # shutil.rmtree(stage, ignore_errors=True) 를 돌렸는데, 그건 그 이름에
        # 이미 무언가 있으면 통째로 지운다는 뜻이다. 이름에는 pid 가 들어가므로
        # pid 가 재사용되거나 앞선 실행이 남긴 폴더가 있으면 실제로 겹치고,
        # 그때 지워지는 것이 사용자의 것이 아니라는 보장은 어디에도 없다.
        # 겹친 이름은 지우지 않는다 — 비켜서 다른 이름을 고른다.
        #
        # 이름은 '.app' 으로 끝나야 한다. 번들 검사와 macOS 자신이 그 접미사로
        # 번들 여부를 판단하는 자리가 있어서, 접미사가 없으면 검사 대상이 평범한
        # 폴더로 취급되는 갈래가 생긴다.
        parent = os.path.dirname(app_path) or "/"
        stage = None
        stage_ino = None
        for _ in range(8):
            candidate = os.path.join(
                parent,
                f".claudepet-new-{os.getpid()}-{os.urandom(4).hex()}.app")
            try:
                os.mkdir(candidate, 0o700)
            except OSError:
                continue        # 이미 누가 쓰는 이름 — 건드리지 않고 넘어간다
            # 여기서 rmdir 하지 않는다. 한때 '차지했다가 곧바로 비우고' ditto 에게
            # 없는 경로를 넘겼는데, 그러면 비운 순간부터 ditto 가 다시 만들 때까지
            # 이름이 무주공산이 되어 차지한 의미가 사라진다 — 확인과 사용이 갈라진
            # check-then-use 다. 차지한 그 디렉터리를 그대로 쓴다. 진짜 ditto 는
            # 이미 있는 대상 디렉터리에 내용을 부어 넣는다.
            #
            # 차지한 '그것'이 정말 우리가 만든 것인지 여기서 못 박는다. 잠금 fd 에
            # 쓴 것과 같은 규율이다: 만든 직후에 lstat 으로 확인하고 아이노드를
            # 적어 둔다. 아래 정리는 그 아이노드일 때만 지우므로, 중간에 이름이
            # 남의 것으로 바뀌어 있으면 우리는 아무것도 지우지 않는다.
            #
            # **이 검사는 '경합 창을 좁히는 장치'이지 검증이 아니다.** 바로 위
            # os.mkdir 이 성공했다는 건 이 순간 이 이름이 우리 것이라는 뜻이고,
            # 그러니 정상 경로에서 이 lstat 은 언제나 통과한다 — 통과시키려고
            # 있는 게 아니라, mkdir 과 lstat 사이에 이름이 바뀌는 그 좁은 창을
            # 닫으려고 있다. 그러니 이 갈래를 '거짓을 넣으면 거부되는지'로
            # 시험할 수 없고, 시험이 안 된다고 해서 죽은 코드도 아니다. 값은
            # 여기서 나오지 않고 아래 stage_ino 대조에서 나온다: 우리가 만든
            # 아이노드가 아니면 정리가 아무것도 지우지 않는다.
            #
            # 실패하면 만들어 둔 candidate 를 지우지 않고 그대로 나간다.
            # 여기까지 왔다는 건 '그 이름에 있는 것이 우리 것이라고 말할 수
            # 없다'는 뜻이고, 그럴 때 지우는 것이 바로 이 검사가 막으려는
            # 사고다. 빈 폴더 하나가 남는 편이 낫다.
            try:
                st = os.lstat(candidate)
                if (not stat.S_ISDIR(st.st_mode)
                        or st.st_uid != os.geteuid()
                        or st.st_mode & (stat.S_IWGRP | stat.S_IWOTH)):
                    print("[update] refused: the staging reservation is not a "
                          "private directory we own")
                    return False
                stage_ino = (st.st_dev, st.st_ino)
            except OSError:
                return False
            stage = candidate
            break
        if stage is None:
            # 여기까지 왔다면 남의 것을 지우거나 이번 업데이트를 거르거나
            # 둘 중 하나다. 거른다 — 다음 주기에 다시 시도한다.
            print("[update] refused: could not claim a staging name")
            return False
        staged_ok = False
        try:
            # ditto 는 반드시 이 try '안'이다.
            #
            # 밖에 두면 복사가 도중에 실패했을 때(디스크가 차거나 원본이
            # 사라지거나) 아래 finally 가 실행되지 않아, 우리가 예약해서 우리가
            # 절반쯤 채운 스테이지가 설치 폴더 옆에 그대로 남는다. 바깥 finally
            # 는 임시 폴더(d)만 치우지 이 자리는 모른다. mkdtemp 를 try 안으로
            # 옮긴 것과 같은 결함이다: 오래 남는 것을 만드는 줄이, 그것을
            # 치우는 블록 밖에 있었다.
            subprocess.run(["/usr/bin/ditto", newapp, stage], check=True)
            if not validate_update_app(stage, expect_version,
                                       expect_arches=expect_arches):
                print("[update] rejected: the staged copy does not match what "
                      "was validated")
                return False
            # 잠긴 fd 를 그대로 물려준다. pass_fds 는 자식에서 '같은 번호'로
            # 열려 있게 해 주므로, 스크립트가 닫아야 할 번호를 알 수 있다.
            # 이 시점부터 잠금의 주인은 저 셸이다 — 여기서 닫으면 안 된다.
            subprocess.Popen(
                ["/bin/sh", "-c",
                 _update_replace_script(
                     app_path, newapp, d, staged=stage, lock_fd=lock_fd,
                     # 우리가 예약한 그 디렉터리의 신원. 셸의 정리는 이 값과
                     # 맞을 때만 지운다 — 이름만 보고 지우지 않는다.
                     stage_id="%d,%d" % stage_ino,
                     # 셸이 만질 나머지 두 객체의 신원도 여기서 정해서 넘긴다.
                     # 스크립트 안에서 stat 으로 유도하게 두면 '검증한 그것'이
                     # 아니라 '그때 그 이름에 있던 것'에 묶인다 — 넘기지 않으면
                     # _update_replace_script 가 거부한다(폴백 없음).
                     #
                     #  · app_id — 잠금을 잡고 번들을 검증한 이 거래가 본 설치본.
                     #    잠금은 여기서 셸로 그대로 넘어가므로, 이 값과 셸이
                     #    교환 직전에 읽는 값 사이에 우리 쪽 업데이터는 끼어들 수
                     #    없다. 남는 것은 잠금 밖의 침입뿐이고 그게 대조의 대상이다.
                     #  · work_id — 방금 mkdtemp 로 만든 그 폴더. 여기서 셸의
                     #    정리까지 이 이름을 다시 만드는 코드는 없으므로, 이 값은
                     #    셸이 나중에 지우는 바로 그 객체를 가리킨다.
                     app_id=_path_ident_str(app_path),
                     work_id=_path_ident_str(d))],
                pass_fds=(lock_fd,))
            staged_ok = True
            ok = True
            return True
        finally:
            # 스테이지를 넘기지 못했으면 여기서 치운다. 넘겼으면 셸의 것이다.
            # ditto 가 실패해 절반만 채워졌을 때도 여기로 온다.
            #
            # 한때 여기가 `lstat 으로 확인 → shutil.rmtree(stage)` 였다. 확인은
            # 옳았지만 삭제가 '확인한 이름'을 다시 해석했고, 그 사이에 그 이름이
            # 남의 것으로 바뀌면 남의 트리를 통째로 지웠다 — 확인을 한 번 더
            # 하는 것으로는 창이 좁아질 뿐 닫히지 않는다. _discard_owned_dir 은
            # 확인한 fd '그것'을 비우므로 확인과 삭제가 갈라지지 않는다.
            if not staged_ok and stage is not None and stage_ino is not None:
                _discard_owned_dir(stage, stage_ino)
    except Exception:
        return False
    finally:
        # 성공하면 위 셸이 다 쓰고 나서 지운다(여기서 지우면 원본이 사라진다).
        # 다운로드/해제/실행 어디서 실패했든 임시 폴더는 여기서 정리한다.
        # 위 try 안의 return 은 전부 이 자리를 지나므로, 넘기기 전에 빠져나가는
        # 갈래가 임시 폴더를 남기는 일은 없다.
        #
        # 이름이 아니라 mkdtemp 직후에 잡아 둔 신원으로 지운다. 셸 쪽 $WORK 를
        # 넘겨준 신원(WORKID)으로 지우는 것과 같은 규칙이고 이유도 같다 —
        # 이름으로 확인하고 이름으로 지우면 그 사이에 바뀐 것을 지운다.
        #
        # finally 안이므로 여기서는 무엇도 던지면 안 된다. _discard_owned_dir 은
        # 실패를 False 로 돌려주지만, 그 안의 os.open/os.close 가 예상 밖의
        # 예외를 낼 여지까지 여기서 삼킨다. 신원을 잡지 못했으면(d_ino 가 None)
        # 지우지 않는다 — 남는 것은 임시 폴더 하나이고, 이름만 보고 지우는 것보다
        # 낫다.
        if d is not None and d_ino is not None and not ok:
            try:
                _discard_owned_dir(d, d_ino)
            except Exception:
                pass
        # 넘겼든 못 넘겼든 '우리 쪽 사본'은 반드시 닫는다.
        #
        # pass_fds 는 자식에게 같은 열림을 가리키는 별도의 디스크립터를 준다.
        # flock 은 그 열림을 가리키는 '마지막' 디스크립터가 닫힐 때 풀리므로,
        # 부모가 자기 사본을 들고 있으면 자식이 죽어도 잠금이 풀리지 않는다 —
        # 자식 쪽에서 고친 fd 상속 결함과 정확히 같은 것이 부모 쪽에 남는 꼴이다.
        # 넘긴 뒤 잠금의 주인은 자식 하나뿐이어야 한다.
        try:
            os.close(lock_fd)
        except OSError:
            pass


# ─────────────────── 클린 삭제(완전 제거) ───────────────────
# 지우는 건 "ClaudePet이 만든 것"뿐이다. 절대 건드리지 않는 것:
#   ~/.claude/            Claude Code 본체의 설정·자격증명 (이름이 비슷하지만 남의 것)
#   키체인 "Claude Code-credentials"  ClaudePet은 읽기만 한다. 지우면 사용자가
#                                     Claude Code에서 로그아웃돼 버린다.
# ~/.claude_pet.json 과 ~/.claude/ 는 완전히 다른 경로다. 혼동 금지.
UNINSTALL_PATHS = (
    CONFIG_PATH,                                                    # ~/.claude_pet.json
    CONFIG_PATH + ".lock",       # 설정 저장 잠금 파일 (merge_config_updates)
    "~/claudepet_debug.log",
    "~/Library/Preferences/me.yeongyu.claudepet.plist",
    "~/Library/Saved Application State/me.yeongyu.claudepet.savedState",
    # 업데이트 잠금이 사는 폴더. 경로를 여기 다시 적지 않고 상수를 쓴다 —
    # 같은 경로를 두 곳에 적어 두면 한쪽만 바뀌는 날 지워지지 않는 잔여물이
    # 생기고(_update_lock_path 의 주석이 경계하는 바로 그것), 시험이 그 상수를
    # 임시 폴더로 바꿔 끼워도 이쪽만 사용자의 진짜 홈을 가리키게 된다.
    UPDATE_LOCK_DIR,
    # 앱 전용 bin(앱이 받은 CLI)·staging 이 사는 폴더(계약 v7-I7). 사용자가 깐 CLI 와 각 CLI 의 로그인
    # 정보(~/.claude, ~/.codex, ~/.gemini)는 여기에 없다 — 그대로 둔다.
    CLI_APP_BIN_MACOS,
)


def uninstall_targets():
    """실제로 존재하는 삭제 대상만 추린다(확인창 표시용 겸 삭제용)."""
    out = []
    for p in UNINSTALL_PATHS:
        p = os.path.expanduser(p)
        if os.path.lexists(p):
            out.append(p)
    return out


# 설치본 번들의 이름. 업데이트 잠금 이름이 이 basename 에서 나오므로
# (_update_lock_path), 경로를 모르는 개발 모드에서도 '설치본이 쓰는 그 잠금'을
# 이 이름으로 가리킬 수 있다. 두 곳에 따로 적으면 한쪽만 바뀌는 날 두 실행이
# 서로 다른 파일을 잠그고, 직렬화는 있는 것처럼 보이면서 없어진다.
INSTALLED_BUNDLE_NAME = "ClaudePet.app"


def app_bundle_path():
    """설치된 ClaudePet.app 번들 경로. 아니면 None.

    소스에서 직접 실행하면(개발 모드) NSBundle은 파이썬 자신의 번들
    (예: .../Resources/Python.app)을 돌려준다 — '.app으로 끝나는가'만 보면
    사용자의 파이썬 설치본을 지우는 사고가 난다. 그래서 번들 식별자까지
    확인한다. 이 검사를 통과하지 못하면 아무것도 지우지 않는다.
    """
    try:
        from Foundation import NSBundle
        b = NSBundle.mainBundle()
        p = str(b.bundlePath() or "")
        bid = str(b.bundleIdentifier() or "")
    except Exception:
        return None
    if bid != "me.yeongyu.claudepet":        # ← 가장 중요한 가드
        return None
    if not p.endswith(".app") or os.path.basename(p) != INSTALLED_BUNDLE_NAME:
        return None
    if not os.path.isdir(p) or os.path.islink(p):
        return None
    return p


# ─────────────────────── 로그인 시 자동 실행 (SMAppService) ───────────────────────
# 우클릭 메뉴의 체크 항목 하나가 전부다. 설정 파일에는 아무것도 적지 않는다 — OS 의
# 등록 상태가 유일한 진실이라, 사용자가 시스템 설정에서 끄면 여기서도 꺼진 것으로
# 보이고, 앱이 몰래 다시 켜는 일이 없다.
#
# SMAppService.status() 가 돌려주는 정수. 프레임워크 상수와 같은 값이지만 여기 다시
# 적는다 — 프레임워크가 없는 곳(macOS 12, 시험)에서도 순수 함수들은 돌아가야 한다.
SM_STATUS_NOT_REGISTERED = 0
SM_STATUS_ENABLED = 1
SM_STATUS_REQUIRES_APPROVAL = 2
SM_STATUS_NOT_FOUND = 3

# 3(NotFound) 은 설치본에서 "off" 다 — "unavailable" 이 아니다. SDK 헤더는 NotFound 를
# "An error occurred and no such service could be found" 라고 적어서 첫 구현(794c66f 에서
# 병합)은 그대로 "unavailable" 로 보냈고, 그 결과 새로 설치한 모든 사용자에게 항목이
# '(여기서는 사용 불가)' 로 비활성으로 떠서 켤 수 없었다 — 실제 번들 화면에서 확인됐다.
# 하드웨어 관측(Coordinator, 2026-09-13, macOS 26.5 / Darwin 25.5, Developer ID 서명 번들을
# 번들 자신의 인터프리터에서 조사 — 기기 하나, 조사 한 번): 한 번도 등록한 적 없는 번들의
# status() 는 3 이고, 거기서 registerAndReturnError_ 는 (True, None) 을 돌려주며 상태는
# 1 이 된다; 해제하면 0 이다. 등록이 되는 상태는 '등록 안 됨' 이지 오류가 아니다. 다른
# macOS 가 같은 자리에서 0 을 돌려주는지는 이 관측으로는 모른다 — 그래서 0 과 3 이 같은
# 상태로 간다. 어떤 3 이 정말 헤더가 말하는 오류라면, 사용자는 켤 수 있는 항목을 누르고
# 등록이 (False, err) 로 실패해 autostart_fail 창을 본다 — 켤 수 없는 항목보다 낫다.
# 0~3 밖의 값은 여전히 "unavailable" 이다.
_AUTOSTART_STATE_BY_STATUS = {
    SM_STATUS_NOT_REGISTERED: "off",
    SM_STATUS_ENABLED: "on",
    SM_STATUS_REQUIRES_APPROVAL: "approval",
    SM_STATUS_NOT_FOUND: "off",          # 한 번도 등록한 적 없는 설치본 — 위 주석
}


def autostart_state(status, is_bundle):
    """SMAppService 상태값 → 메뉴 상태 ("on" | "off" | "approval" | "unavailable").

    설치본: 0 → "off", 1 → "on", 2 → "approval", 3 → "off". 3(NotFound) 이 "off" 인
    이유는 _AUTOSTART_STATE_BY_STATUS 위 주석에 있다 — 한 번도 등록한 적 없는 번들이
    돌려주는 값이고, 거기서 등록이 된다. 설치본이 아니면(소스 실행) 상태값이 무엇이든
    "unavailable" 이다: 소스에서 본 mainAppService 는 파이썬 자신의 서비스라 그 값은
    우리 것이 아니다. 0~3 밖의 모르는 상태값도 "unavailable" — 켜져 있다고 단정하고
    해제를 누르게 하지도, 무슨 뜻인지 모르는 값에서 등록을 부르지도 않는다. 3 은
    모르는 값이 아니다.
    """
    if not is_bundle:
        return "unavailable"
    return _AUTOSTART_STATE_BY_STATUS.get(status, "unavailable")


def autostart_service():
    """SMAppService.mainAppService(), 없으면 None.

    프레임워크는 호출 시점에 가져온다(app_bundle_path 의 in-function import 와 같은
    선례). macOS 12 에는 SMAppService 클래스가 없고, py2app 이 프레임워크를 빠뜨린
    번들도 같은 모양으로 실패한다 — 어느 쪽이든 항목이 비활성으로 보일 뿐 앱은
    뜬다. mainAppService 를 부르는 곳은 이 함수 하나다.
    """
    try:
        from ServiceManagement import SMAppService
    except Exception:
        return None
    try:
        return SMAppService.mainAppService()
    except Exception:
        return None


def autostart_current():
    """(service, is_bundle) — 메뉴와 핸들러가 같은 규칙으로 서비스를 고른다.

    설치본이 아니면 서비스는 None 이다: 소스 실행의 mainAppService 는 파이썬 자신의
    서비스라 status() 조차 부르지 않는다. 결과는 그대로 autostart_read_state /
    autostart_toggle 의 인자다.
    """
    is_bundle = bool(app_bundle_path())
    return (autostart_service() if is_bundle else None), is_bundle


def autostart_read_state(service, is_bundle):
    """지금 상태 — 메뉴가 state["autostart_read"] 훅으로 읽는 값.

    설치본이 아니거나 서비스가 없으면 서비스를 전혀 건드리지 않고 "unavailable"
    (status() 조차) — 소스 실행에서 읽히는 값은 파이썬 자신의 것이다. status() 가
    예외를 던져도 "unavailable" — 프레임워크가 오작동한 것이지 상태가 아니다. 새로
    설치해 한 번도 등록한 적 없는 번들은 status() 가 3(NotFound) 을 돌려주고, 그것은
    "off" 다(autostart_state) — 항목은 체크 없이 활성으로 보이고, 누르면 등록된다.
    """
    if not is_bundle or service is None:
        return "unavailable"
    try:
        status = service.status()
    except Exception:
        return "unavailable"
    return autostart_state(status, is_bundle)


def autostart_toggle(service, is_bundle):
    """메뉴 클릭 한 번. 반환 (새 상태, 오류 키 | None).

    꺼져 있으면(상태 0 또는 3) 등록, 켜져 있으면(1) 해제. 3(NotFound) 은 새 설치가
    시작하는 자리다 — 한 번도 등록한 적 없는 번들이 돌려주는 값이고, 하드웨어에서 거기서
    등록이 (True, None) 으로 성공해 1 이 됐다(_AUTOSTART_STATE_BY_STATUS 위 주석). 그래서
    3 에서 이 함수는 registerAndReturnError_ 를 부른다; 3 을 "unavailable" 로 보던 첫
    구현은 여기서 아무것도 부르지 않고 ("unavailable", None) 을 돌려줘 항목을 켤 수
    없었다. 새 상태는 부른 뒤 서비스에서 **다시 읽는다**
    — 등록이 승인 대기(2)로 떨어질 수 있어서, "등록했으니 켜졌다" 고 가정하면 사용자에게
    승인 안내를 못 한다. 실패((False, err))는 상태를 바꾸지 않고 "autostart_fail" 로
    보고한다. 승인 대기 상태에서는 아무것도 부르지 않고 "approval" 을 돌려준다 —
    호출자가 승인 안내창을 띄운다. 해제해 버리면 사용자가 켜려고 누른 등록이 사라진다.
    설치본이 아니거나 서비스가 없으면 ("unavailable", None), 서비스는 건드리지 않는다.
    0~3 밖의 모르는 상태값도 ("unavailable", None) — status() 는 읽었지만 등록·해제는
    부르지 않는다. 설정 파일·RUNTIME 에는 아무것도 쓰지 않는다.
    """
    state = autostart_read_state(service, is_bundle)
    if state in ("unavailable", "approval"):
        return state, None
    try:
        if state == "on":
            ok, err = service.unregisterAndReturnError_(None)
        else:
            ok, err = service.registerAndReturnError_(None)
    except Exception as e:
        ok, err = False, e
    if not ok:
        _dbg("autostart: toggle from", state, "failed:", _autostart_err_summary(err))
        return state, "autostart_fail"
    return autostart_read_state(service, is_bundle), None


def uninstall_autostart(service):
    """완전 삭제 전에 로그인 항목을 해제한다. 반환 오류 키 | None.

    등록돼 있을 때(1, 2)만 해제한다. 등록한 적 없는 사용자(0, 3)에게 해제를 부르면
    OS 가 실패를 돌려주고, 그 실패로 삭제를 거절하면 그 사용자는 지울 수 없다.
    해제 실패는 "autostart_fail" — do_uninstall 은 이것을 받으면 아무것도 지우지
    않는다(로그인 항목이 사라진 번들을 가리키게 두지 않는다).
    """
    if service is None:
        return None
    try:
        status = service.status()
    except Exception:
        return "autostart_fail"      # 등록 여부를 모른 채 지우지 않는다
    if status not in (SM_STATUS_ENABLED, SM_STATUS_REQUIRES_APPROVAL):
        return None
    try:
        ok, err = service.unregisterAndReturnError_(None)
    except Exception as e:
        ok, err = False, e
    if not ok:
        _dbg("autostart: uninstall unregister failed:", _autostart_err_summary(err))
        return "autostart_fail"
    return None


def _autostart_err_summary(err):
    """디버그 로그용 요약 — 도메인과 코드만. 설명문은 경로를 품을 수 있어 적지 않는다."""
    try:
        return "%s/%s" % (err.domain(), err.code())
    except Exception:
        return type(err).__name__


def autostart_open_login_items():
    """시스템 설정 → 일반 → 로그인 항목을 연다(승인 안내창의 버튼). 반환 성공 여부."""
    try:
        from ServiceManagement import SMAppService
        SMAppService.openSystemSettingsLoginItems()
        return True
    except Exception:
        return False


def _uninstall_cleanup_script(app, app_id, lock_dir, lock_id):
    """앱 번들 → 잠금 폴더 순으로, '신원이 맞을 때만' 지우는 /bin/sh 명령.

    실행 중인 자기 번들은 스스로 지울 수 없어서, 분리된 셸이 종료를 기다렸다
    지운다. 그 기다리는 구간이 이 스크립트의 위험한 자리다: 잠금은 다른
    업데이터를 막아 주지만 설치 폴더의 '이름'을 잠그지는 않으므로, 그 사이에
    그 자리를 무엇이 차지하면 `rm -rf <이름>` 은 남의 트리를 지운다. 그래서
    파이썬이 잠금 안에서 읽어 넘긴 (dev,ino) 와 맞을 때만 지운다 — 업데이트
    교체 셸의 discard() 와 같은 규율이고, 이유도 같다. 비어 있으면 '모른다'는
    뜻이고, 모르는 것은 지우지 않는다.

    **순서가 중요하다.** 잠금 폴더를 먼저 지우면 우리가 이 셸에 물려준 잠금이
    이름을 잃어, 뒤이어 오는 업데이터가 새 아이노드에 새 잠금을 잡고 그대로
    통과한다. 앱을 지운 '뒤에' 지운다.

    set -e 는 쓰지 않는다. 두 대상은 서로 독립이라, 앞이 못 지웠다는 이유로
    뒤를 거를 이유가 없다.
    """
    import shlex
    q = shlex.quote
    return "\n".join((
        "sleep 2",
        "discard() {",
        '  [ -n "$2" ] || return 0',
        '  [ -e "$1" ] || return 0',
        '  if [ "$(/usr/bin/stat -f %d,%i "$1" 2>/dev/null)" = "$2" ]; then',
        '    /bin/rm -rf "$1"',
        "  fi",
        "}",
        "discard %s %s" % (q(str(app)), q(str(app_id))),
        "discard %s %s" % (q(str(lock_dir)), q(str(lock_id))),
    ))


def do_uninstall():
    """설정 파일 삭제 + (설치본이면) 앱 번들 삭제 예약.
    반환 (앱_삭제_예약됨, 오류메시지). True면 호출자가 즉시 종료해야 한다.

    완전 삭제와 업데이트는 같은 두 대상(앱 번들, 캐시 폴더)을 반대 방향으로
    만지므로 서로 직렬화되어야 한다. 겹치면 무엇이 남을지 아무도 말할 수 없다:
    업데이트가 원자적 교환을 하는 사이에 `rm -rf`가 들어오면 새 번들의 반쪽만
    지워지고, 반대로 캐시 폴더를 먼저 지우면 진행 중인 업데이트가 쥐고 있던
    잠금 파일이 이름째 사라져 — 뒤이어 오는 업데이터는 새 아이노드에 새 잠금을
    잡고 통과한다. 즉 직렬화 장치 자체가 조용히 없어진다.

    그래서 업데이트와 '같은 잠금'을 여기서도 잡는다. 못 잡으면 지우지 않고
    물러난다 — 업데이트가 진행 중이라는 뜻이고, 그때 옳은 답은 기다리는
    것이지 반쯤 지우는 것이 아니다.

    **순서가 이 함수의 계약이다: 아직 거절할 수 있는 단계는 전부, 되돌릴 수
    없는 단계보다 먼저 온다.**

      1. 잠금을 잡는다. 못 잡으면 아무것도 지우지 않고 물러난다.
      2. 지울 번들의 신원을 잠금 안에서 읽는다. 못 읽으면 역시 아무것도 지우지
         않고 물러난다 — 무엇을 지울지 모르는 채로 시작하지 않는다.
      2½. 로그인 항목을 해제한다(uninstall_autostart). 실패하면 아무것도 지우지
         않고 물러난다 — 앱은 지워졌는데 로그인 항목이 그 자리를 가리키는 상태를
         만들지 않는다. 설치본(app)일 때만이다: 소스 실행이 읽는 서비스는 파이썬
         자신의 것이라 건드리지 않는다.
      3. 번들을 지울 분리된 셸을 **먼저** 띄운다. Popen 이 실패하면 그때까지
         지운 것이 하나도 없으므로 설치는 통째로 그대로다.
      4. 그다음에야 사용자 쪽 파일들을 지운다.

    3과 4의 순서가 예전에는 반대였다. 그래서 Popen 이 실패하면 앱은 그대로인데
    설정·로그·기본 설정만 사라진, 어느 쪽으로도 온전하지 않은 설치가 남았다.
    이 파일이 여러 곳에서 되풀이하는 그 성질과 같다 — 아직 거절할 수 있는 것이
    이미 부순 것 뒤에 오면 안 된다.

    **개발 모드(설치본 없음)에서도 잠금을 잡는다.** 지우는 대상에 업데이트 잠금
    폴더가 들어 있어서다. 잡지 않고 지우면 진행 중인 설치본의 업데이트가 쥐고
    있던 잠금 파일이 이름째 사라지고, 위 docstring 이 경계하는 바로 그 경로가
    열린다 — 소스에서 띄운 실행이 설치본의 직렬화를 조용히 없앤다. 경로를 모를
    뿐 잠금의 이름은 알 수 있다(INSTALLED_BUNDLE_NAME).
    """
    app = app_bundle_path()
    lock_fd = _acquire_update_lock(app or INSTALLED_BUNDLE_NAME)
    if lock_fd is None:
        return False, "update in progress"
    try:
        # 잠금을 들고 있는 동안에는 잠금 폴더를 지우지 않는다. 지우면 그 순간
        # 직렬화가 풀린다 — 분리된 셸이 앱을 지운 뒤에 같이 지운다.
        # Claude Code 훅 줄(TOK-95)을 뺀다 — 우리 줄만, 다른 훅·설정은 그대로. 실패해도 삭제를 막지 않는다:
        # 그 줄은 앱 경로를 담지 않아(sh·nc 뿐) 남아도 없는 명령을 부르지 않고, 받는 쪽 없는 UDP 하나로 끝난다.
        hooks_ok, _hooks_err = remove_wait_hooks()
        if not hooks_ok:
            _dbg("uninstall: wait hooks not removed", _hooks_err)
        keep = os.path.expanduser(UPDATE_LOCK_DIR)
        if app:
            # 신원은 잠금을 잡은 '뒤에' 읽는다. 잠금 밖에서 읽은 값은 그 사이
            # 업데이트가 번들을 통째로 맞바꿨을 수 있어 지금 그 자리에 있는
            # 것을 가리키지 않는다.
            app_id = _path_ident_str(app)
            if not app_id:
                # 무엇을 지울지 모르는 채로는 시작하지 않는다. 여기서 물러나면
                # 지운 것이 없으므로 설치는 그대로다.
                return False, "could not identify the installed app bundle"
            # 로그인 항목 해제 — 아직 거절할 수 있는 마지막 단계. 잠금 안에서,
            # 셸을 띄우기 전에. 실패하면 지운 것이 없으므로 설치는 그대로다.
            err = uninstall_autostart(autostart_service())
            if err:
                return False, err
            # 잠긴 fd 를 그 셸에 그대로 물려준다(업데이트 교체 셸과 같은
            # 방식이다). 여기서 놓아 버리면 '앱을 지우는 2초'가 무방비가 되어,
            # 그 사이에 시작한 업데이터가 잠금을 잡고 이미 사라지는 중인 앱을
            # 교체하려 든다. 셸이 어떻게 죽든 커널이 놓아 주므로 잔여 잠금은
            # 남지 않는다.
            sh = _uninstall_cleanup_script(app, app_id, keep,
                                           _lock_root_ident())
            try:
                subprocess.Popen(["/bin/sh", "-c", sh], pass_fds=(lock_fd,))
            except Exception as e:
                # 아직 아무것도 지우지 않았다 — 설치는 통째로 그대로다.
                return False, str(e)
        # 여기부터가 되돌릴 수 없는 구간이다. 이름이 아니라 '지금 그 자리에 있는
        # 그 객체'를 지운다(_discard_owned_path). 예전에는 isdir 로 갈라
        # shutil.rmtree(p) / os.remove(p) 였는데, 둘 다 확인한 '이름'을 다시
        # 해석하므로 그 사이 그 이름이 남의 것이 되면 남의 것을 지웠다.
        for p in uninstall_targets():
            if p == keep:
                continue
            _discard_owned_path(p)
        if not app:
            # 개발 모드에는 뒤처리할 셸이 없다. 잠금 폴더는 다른 대상을 모두
            # 지운 뒤, 잠금을 아직 배타적으로 들고 있는 이 자리에서 마지막으로
            # 지운다 — 우리가 들고 있는 동안에는 다른 거래가 그 안에 있을 수
            # 없고, 이 함수가 돌아간 뒤에 오는 거래는 새로 만들어 쓴다.
            _discard_owned_path(keep)
            return False, None      # 개발 모드 — 지울 앱 없음(설정만 지움)
        return True, None
    finally:
        # 넘겼든 못 넘겼든 우리 쪽 사본은 닫는다. 넘긴 뒤 잠금의 주인은 저 셸
        # 하나여야 한다 — 부모가 사본을 들고 있으면 셸이 죽어도 잠금이 풀리지
        # 않는다. (여기까지 왔으면 앱은 곧 사라지지만, 그래도 규율은 같다.)
        try:
            os.close(lock_fd)
        except OSError:
            pass


# ─────────────────────── 유틸 ───────────────────────

def fmt_tokens(n):
    if n >= 1_000_000:
        return f"{n/1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n/1_000:.0f}K"
    return str(int(n))


def fmt_countdown(reset, now):
    if not reset:
        return "-"
    d = reset - now
    if d.total_seconds() <= 0:
        return t("reset_done")
    h, rem = divmod(int(d.total_seconds()), 3600)
    m = rem // 60
    if h >= 24:
        return t("cd_days", d=h // 24, h=h % 24)
    return t("cd_hm", h=h, m=m) if h else t("cd_m", m=m)


def worst_pct(rows):
    """서버 행 중 가장 높은 사용률. 크레딧은 게이지가 아니라 뺀다. 행이 없으면 None."""
    vals = [float(r[1]) for r in rows or ()
            if len(r) > 1 and _roam_valid_pct(r[1]) and _label_order(str(r[0])) < 9]
    return max(vals) if vals else None


def mood_for(stats, rows=None, runtime=None, codex_rows=None, gemini_rows=None):
    """펫 기분. 어느 제공자든 로그 급증이면 failed, 아니면 서버 사용률로 — 서버 행이 없으면 idle.

    rows 는 Claude 서버 행, codex_rows 는 Codex 행, gemini_rows 는 Gemini 행(급증 감지는 없다 —
    사용률만 든다). **필에 보이는 제공자의 고른 게이지만** 센다
    (2026-10-05 2차) — 숨긴 90% 세션 행이 펫을 겁먹게 하면 이유가 화면에 없다.
    로그는 사용률을 말하지 않는다(사양 §1). 그래서 서버 행이 없을 때 로그에서 기분을 만들지 않는다.
    """
    rt = RUNTIME if runtime is None else runtime
    if provider_spiking(stats, "claude", rt) or provider_spiking(stats, "codex", rt):
        return "failed"
    shown = []
    if rows and provider_shown(rt, "claude"):
        shown += filter_claude_rows(list(rows), provider_gauges(rt, "claude")) or []
    if codex_rows and provider_shown(rt, "codex"):
        shown += filter_codex_rows(list(codex_rows), provider_gauges(rt, "codex")) or []
    if gemini_rows and provider_shown(rt, "gemini"):
        shown += filter_gemini_rows(list(gemini_rows), provider_gauges(rt, "gemini")) or []
    pct = worst_pct(shown)
    if pct is None:
        return "idle"
    if pct >= 85:
        return "failed"
    if pct >= 50:
        return "waiting"
    return "idle"


# ─────────────────── 픽셀 지오메트리 (GUI/미리보기 공용) ───────────────────

# 논리 창의 기본 가로 내용 폭. **"요약 필의 최대 너비"가 아니다** — 한때 그 이름이었고,
# 그래서 이 숫자가 필을 자르는 유일한 원인이었다. 필은 원래부터 가변폭인데
# (roam_pill_rect 의 max(SUMMARY_MIN_W, text_w + 2*PILL_PAD)) 그 위에 얹힌 이 상한이
# 물리 법칙처럼 취급됐고, 접힘·잘림 로직이 전부 그 위에 설계됐다. 사용자 지적이 옳았다:
# "폭이 가변이면 안 짤릴 거 아니야".
#
# 지금 필의 상한은 **화면**이다(roam_pill_rect 가 넘겨받는 논리 창 W). 이 값이 남아 있는
# 이유는 하나뿐이다: geom() 이 창을 만들 때 아직 아무 글자도 재지 않은 상태라, 첫 프레임의
# 창 크기를 정할 출발점이 필요하다. 내용이 이보다 넓으면 창이 넓어지면 되고, 좁으면 필은
# SUMMARY_MIN_W 까지 좁아진다 — 짧은 내용에 넓은 필이 붙어 있는 것이 제일 안 유려하다.
PILL_W = 300
PILL_PAD = 13         # 필 내부 패딩
PILL_ROWS = 4         # 서버 응답에서 받아 두는 최대 행 수: 세션 / 주간 / 모델(Fable 등) / 크레딧 (fetch_exact_usage)
# 요약 필에 쓰는 **게이지** 행 수(세션·주간·모델). 크레딧은 게이지가 아니라 이 한도 밖이고,
# 그래서 크레딧이 켜져 있어도 모델 행을 밀어내지 않는다 — roam_summary 참조.
SUMMARY_GAUGE_ROWS = 3
def pill_h(lines=2):
    """줄 수 → 요약 필 높이. 표시는 요약 필 하나뿐이다(사용자 결정 2026-09-12: "그거로 통일하자").

    **높이는 줄 수의 함수여야 한다.** 예전에는 인자 없이 언제나 SUMMARY_H2(두 줄)를
    돌려줬고, 그래서 세 줄짜리 내용이 두 줄 높이 안에 그려져 사용자에게는 잘린 것으로
    보였다. 제공자가 둘이 되고 넘치는 줄이 접히면서 3~5줄이 일상이 됐다.

    기본값 2 는 옛 호출부(논리 창 띠를 잡는 자리)가 그대로 동작하게 둔 것이다 — 그쪽은
    아직 내용을 모르는 시점에 불린다.
    """
    try:
        n = int(lines)
    except (TypeError, ValueError):
        n = 2
    return SUMMARY_PAD_V * 2 + SUMMARY_LINE_H * max(1, n)
GAP = 6               # 펫-필 간격
BTN_R = 13            # 접기 버튼 반지름

PILL_BG = "#1C1C1F"
TXT_MAIN = "#F2F2F7"
TXT_SUB = "#98989F"
COL_OK, COL_WARN, COL_BAD = "#32D74B", "#FFD60A", "#FF453A"


# ─────────────── 조용한 동행(quiet companion) — 순수 상태기계 ───────────────
# 펫이 스스로 화면을 돌아다니는 규칙. AppKit 을 모른다: 시간·커서·경계·플래그를
# 전부 인자로 받고 "어디에 있어야 하고 어떤 애니메이션이어야 하는가" 만 값으로
# 돌려준다. 창을 옮기고 override 를 켜는 것은 run_gui() 안의 어댑터(roam_tick)다.
# 설계 문서: docs-design/quiet-companion.md (따라다니기·모니터 점프: docs-design/companion-play-20260909.md).
# 게이트: tests/test_companion_motion.py, tests/test_free_roaming.py, tests/test_companion_play.py.
#
# 좌표는 **창 중심**의 스크린 포인트(y 는 위로). radius 는 창 전체의 외접원 반지름
# (hypot(W/2, H/2)) 이라, "커서까지 radius + 여백" 은 창의 어느 픽셀도 커서에
# 닿지 않는다는 뜻이다. 시간은 단조 초(float). 난수는 rng.uniform(a, b) 만 쓴다.
#
# 여기 이름들은 AppKit 없이 exec 될 수 있어야 한다 — math/random/namedtuple 과
# 이 절의 정의만 참조한다(다른 모듈 레벨 이름을 끌어오면 그 시험이 깨진다).

ROAM_DEFAULTS = {
    "rest_min_s": 45.0, "rest_max_s": 90.0,   # 쉬는 시간: rng.uniform(min, max)
    "approach_cooldown_s": 180.0,             # 구경(approach) 최소 간격
    "wander_cooldown_s": 300.0,               # 산책(wander) 최소 간격
    "walk_speed": 55.0,                       # pt/s
    "approach_stop": 150.0,                   # 커서와 창 외접원 사이 최소 거리 (radius 를 더해 중심 기준으로 쓴다)
    "approach_max": 360.0,                    # 한 번 이동 상한 — 더 멀면 여기까지만 가서 멀리서 본다
    "look_s": 6.0,                            # 바라보기(review) 지속
    "wander_enabled": True,                   # 산책: 현재 모니터의 허용 rect 전체에서 랜덤 목적지
    "wander_tries": 6,                        # 산책 후보 재추첨 상한(너무 가깝거나 커서·경로와 겹치면 다음 후보)
    "wander_pause_s": 2.0,
    "activity_window_s": 20.0,                # 최근 이 시간 안에 커서 이동/활동 힌트가 있으면 '활동 중'
    "cursor_move_px": 12.0, "cursor_sample_s": 1.0,   # 1 Hz 샘플 사이 이보다 작은 이동은 무시
    "cursor_margin_px": 24.0,                 # 이동 중 창 외접원과 커서 사이의 안전 여백
    "max_dt_s": 0.25,                         # step 당 이동 시간 상한 — 늦은 tick 이 순간이동이 되지 않게
    "gap_s": 5.0,                             # 이보다 긴 공백(잠자기·메뉴)이면 그 자리에 서고 휴식
    "min_trip_px": 60.0, "arrive_px": 2.0,
    # 따라다니기(follow): 가끔 10~20 초 동안 움직이는 커서의 최신 좌표를 여백을 두고 천천히 쫓는다
    "follow_p": 0.35,                         # 자격(활동 중·커서·쿨다운 경과)일 때 follow 를 고를 확률 — 계획 step 에서 uniform(0, 1) 1회
    "follow_min_s": 10.0, "follow_max_s": 20.0,   # 에피소드 길이 rng.uniform(min, max); 시작 때 고정, 10 초 미만 없음
    "follow_cooldown_s": 420.0,               # follow 최소 간격(실제 시작 뒤). 초기값은 now — 첫 정상 휴식부터 자격
    "follow_speed": 45.0,                     # pt/s, 걷기보다 느리게
    "follow_slack_px": 20.0,                  # 여백(approach_stop + radius) 안쪽 이 폭에서는 서서 바라본다 (떨림 방지)
    "follow_turn_px": 8.0,                    # 좌우 방향 전환 히스테리시스
    "follow_cross_s": 3.0,                    # 커서가 같은 다른 화면에 이만큼 머물러야 건너간다 (대상 화면 ID 에 묶인 체류)
    "follow_min_left_s": 5.0,                 # 남은 에피소드가 이보다 짧으면 건너가지 않는다
    "follow_max_jumps": 1,                    # 에피소드당 점프 상한 — 왕복 없음
    # 모니터 사이 점프(jump): 산책 계획 때 다른 화면의 안전한 착지 후보로 건너간다
    "jump_enabled": True,
    "jump_p": 0.5,                            # 다른 화면이 있고 쿨다운이 지났을 때 산책이 점프가 될 확률 — uniform(0, 1) 1회
    "jump_cooldown_s": 600.0,                 # 점프 최소 간격(실제 시작 뒤). 초기값은 now
    "jump_tries": 6,                          # 착지 후보 재추첨 상한 (시도당 uniform x, y 2회)
    "jump_prep_s": 0.75,                      # 출발 효과: jumping 스프라이트 한 바퀴(5 프레임 × 150 ms) + 창 fade-out, pos 불변
    "jump_land_s": 0.5,                       # 착지 효과: 애니메이션 없음 + 창 fade-in
}

# pos    = (x, y) 지금 창 중심 (항상 채움)
# anim   = None | "running-left" | "running-right" | "review" | "jumping"
# moved  = 이 step 에 pos 가 바뀌었는가
# away   = |pos − home| > arrive_px — 수동 재시작 위치에서 떨어져 있는가. 자동 계획(_plan)과 표시 복원(RoamDisplay)
#          은 이 값을 쓰지 않는다. 어댑터의 roam_resync 만 참조한다(나가 있으면 pos 를, 집이면 창 중심을 기준으로 재정렬)
# phase  = "rest" | "out" | "look" | "follow" | "jump"
# effect = None | "takeoff" | "landing" — 점프의 출발/착지 효과. 어댑터가 창 alpha 로 그린다. 끝에 붙은 필드라
#          다섯 인자로 만드는 옛 호출도 그대로 된다(기본값 None)
RoamOut = namedtuple("RoamOut", "pos anim moved away phase effect", defaults=(None,))

# 화면 레코드 — 어댑터가 매 tick 현재 화면을 포함한 모든 화면을 준다.
#   id     = 안정 식별자 (어댑터: NSScreenNumber)
#   frame  = (x0, y0, x1, y1) 실제 화면 rect — 커서가 어느 화면에 있는지는 이걸로 판정한다
#   bounds = (x0, y0, x1, y1) 논리 full 창이 통째로 들어가는 중심 허용 rect — 착지·pos 는 이 안에서만.
# 둘은 분리해 쓴다: bounds 를 radius 로 넓혀 frame 을 짐작하면 화면 사이 빈틈의 커서를 이웃 화면으로 오인한다.
RoamScreen = namedtuple("RoamScreen", "id frame bounds")


def _roam_dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _roam_clamp(p, bounds):
    x0, y0, x1, y1 = bounds
    return (min(max(float(p[0]), x0), x1), min(max(float(p[1]), y0), y1))


def _roam_seg_dist(p, a, b):
    """점 p 에서 선분 ab 까지의 거리."""
    ax, ay = a
    bx, by = b
    vx, vy = bx - ax, by - ay
    ln = vx * vx + vy * vy
    if ln <= 0.0:
        return _roam_dist(p, a)
    u = ((p[0] - ax) * vx + (p[1] - ay) * vy) / ln
    u = min(max(u, 0.0), 1.0)
    return _roam_dist(p, (ax + vx * u, ay + vy * u))


def _roam_inside(p, rect):
    x0, y0, x1, y1 = rect
    return x0 <= p[0] <= x1 and y0 <= p[1] <= y1


def _roam_valid_rect(rect):
    """뒤집히지 않은 rect 인가 — 뒤집힌 bounds 는 창이 그 화면보다 크다는 뜻이다."""
    x0, y0, x1, y1 = rect
    return x0 <= x1 and y0 <= y1


def _roam_rect_dist(p, rect):
    """점 p 에서 rect 까지의 거리 (안이면 0)."""
    return _roam_dist(p, _roam_clamp(p, rect))


def _roam_screen_at(screens, p):
    """p 를 실제 frame 에 담는 화면의 id. 화면 사이 빈틈이면 None."""
    for scr in screens:
        if _roam_inside(p, scr.frame):
            return scr.id
    return None


def _roam_find_screen(screens, sid):
    for scr in screens:
        if scr.id == sid:
            return scr
    return None


class Roamer:
    """펫의 자율 이동 상태기계 — rest → (out | follow | jump) → look → rest (그 자리에서).

    · rest   지금 있는 자리에서 쉰다. 휴식이 끝나면 활동이 있고 cooldown 이 지났을 때
             가끔(follow_p) 따라다니기(follow)를, 아니면 구경(approach)을, 아니면 산책
             (wander — 다른 화면이 있으면 가끔(jump_p) 점프)을 계획한다. 계획한 step 에는
             움직이지 않는다. 쉬는 동안 조작(아래 플래그)이 있으면 휴식 시각을 다시 잰다.
    · out    목표를 향해 walk_speed 로 걷는다. 목표는 출발 때 한 번 정하고 다시
             계산하지 않는다(커서를 쫓지 않는다).
    · follow 시작 때 고정한 마감(follow_min_s~follow_max_s)까지 매 step 커서의 최신 좌표를
             쫓는다: 커서에서 approach_stop + radius 만큼 떨어진 자리를 목표로 follow_speed
             로 다가가고, 그 안쪽(+follow_slack_px)이면 서서 바라본다(review). 커서가 다른
             화면에 follow_cross_s 이상 머물면 에피소드당 한 번 같은 jump 경로로 건너가
             이어 간다. 마감이 오면 구경 도착처럼 look(review) 뒤 그 자리에서 쉰다.
             커서가 없어지면 그 자리 정지(자연 완료 아님).
    · jump   다른 화면으로 건너간다: off(jumping 애니메이션 + takeoff 효과, jump_prep_s,
             pos 불변) → 전송 직전 재검사(대상 화면이 아직 있고 착지가 그 최신 bounds 안이며
             최신 커서가 착지의 배제 영역 밖) → 한 step 에 원자적 위치 교체(moved) →
             land(landing 효과, jump_land_s) → 산책이면 look, follow 였으면 follow 계속.
             재검사에 걸리면 취소하고 지금 자리에 선다. 한 화면 안에서는 점프하지 않는다.
    · look   구경/follow 는 review 애니메이션으로 look_s 동안, 산책은 idle 로 잠깐 선다.
             끝나면 **그 자리에서** 쉰다 — 집으로 돌아가는 leg 는 없다.
    home 은 사용자가 드래그로 놓은 '재시작 위치' 일 뿐이다: 자동 이동(점프 포함)은 home 을
    바꾸지도, home 으로 되돌아가지도 않는다. 산책 목적지는 현재 화면 bounds(논리 full 창이
    통째로 들어가는 중심 허용 rect) 전체에서, 착지는 고른 다른 화면의 bounds 안에서 균등 랜덤이다.

    화면: step 의 screens(RoamScreen 목록, 현재 화면 포함)가 비어 있지 않으면 현재 화면은
    이 모델이 확정한다(screen 속성) — pos 를 frame 에 담는 화면, 없으면 bounds 가 가장
    가까운 화면. 처음 screens 를 받을 때, 수동 배치(set_home/release) 뒤, 현재 id 가 목록에서
    사라졌을 때 다시 해석한다. 착지 뒤 현재 화면은 착지 화면이고 다음 경계 검사(R8)도 그
    bounds 를 쓴다 — 어댑터의 win.screen() 이 곧바로 바뀌는지에 기대지 않는다. screens 가
    비어 있으면 bounds 인자의 단일 화면이다(점프 없음).

    **모든 phase 에서 사용자가 우선이다.** enabled=False(설정 off·Reduce Motion),
    dragging, blocked(hover·남의 애니메이션), busy(설정 창·메뉴·spike), 그리고
    gap_s 보다 긴 tick 공백은 **그 자리에 즉시 서고** 휴식을 새로 추첨한다 —
    집으로 순간이동하지도, 옛 목표를 이어 걷지도 않는다(전송 전이면 원래 화면, 뒤면 착지
    화면에 남는다). 걷기(out)에서 현재 커서와 [pos, 목표] 선분의 거리가 radius + 여백보다
    작으면 그 자리에 서고 휴식한다(우회하지 않는다). 커서는 언제든 펫 위로 올 수 있으므로
    보장하는 것은 두 가지다: 펫이 **자기 이동으로** 커서의 배제 영역에 들어가지 않고, 커서가
    경로·자리에 침범한 tick 에는 움직이지 않는다. 자동 이동은 좌표를 저장하지 않는다.
    """

    def __init__(self, home, now, rng=None, cfg=None, radius=0.0):
        self.cfg = dict(ROAM_DEFAULTS)
        if cfg:
            self.cfg.update(cfg)
        self.rng = rng if rng is not None else random.Random()
        self.radius = float(radius)
        self.home = (float(home[0]), float(home[1]))
        self.pos = self.home
        self.phase = "rest"
        self.kind = None                  # None | "approach" | "wander"
        # 마지막으로 rest 가 된 이유가 '자연 완료' 인가. 생성·구경/산책 멈춤 만료·
        # 휴식 끝 재추첨·수동 배치(set_home)면 True, hold·공백·guard·경계·단순 클릭으로
        # 그 자리에 선 것이면 False. 표시 계층이 "구경 중 hover 로 멈춘 것" 과 "구경이
        # 끝난 것" 을 이 값으로 구별한다.
        self.settled = True
        self._target = None
        self._anim = None
        self._last_now = float(now)
        self._next_at = float(now)
        self._look_until = float(now)
        self._approach_ok_at = float(now)
        self._wander_ok_at = float(now)
        self._follow_ok_at = float(now)      # 첫 정상 휴식부터 자격 — 초기 제외 기간 없음
        self._jump_ok_at = float(now)
        self._last_active = float("-inf")
        self._sample = None
        self._sample_at = float("-inf")
        # 화면 — screens 를 받기 전엔 None (단일 화면 bounds 모드)
        self.screen = None
        # follow 에피소드: 마감(시작 때 고정), 이번 에피소드의 점프 횟수, 다른 화면 체류 (id, since)
        self._follow_until = float(now)
        self._follow_jumps = 0
        self._cross = None
        # jump: 단계 "off"|"land", 대상 화면 id, 착지점, 전송 시각, 착지 효과 끝, 착지 뒤 갈 곳("look"|"follow")
        self._jump_stage = None
        self._jump_screen = None
        self._jump_to = None
        self._jump_at = float(now)
        self._land_until = float(now)
        self._jump_next = None
        self._effect = None
        self._arm(float(now))

    # ── 읽기 ──
    @property
    def away(self):
        return _roam_dist(self.pos, self.home) > self.cfg["arrive_px"]

    def _out(self, moved):
        return RoamOut(self.pos, self._anim, bool(moved), self.away, self.phase, self._effect)

    # ── 내부 전이 ──
    def _arm(self, now):
        """휴식 재추첨. next_at 전에는 어떤 step 도 움직이지 않는다."""
        self._next_at = now + self.rng.uniform(self.cfg["rest_min_s"],
                                               self.cfg["rest_max_s"])

    def _stop(self, now, settled=False):
        """그 자리에 선다. 목표·종류·애니메이션을 버리고 휴식으로.

        settled=True 는 '자연 완료'(구경/산책 멈춤 만료·수동 배치), False 는 hold·공백·
        guard·경계·단순 클릭으로 멈춘 것. 값은 self.settled 로 읽힌다.
        """
        self.phase = "rest"
        self.kind = None
        self.settled = bool(settled)
        self._target = None
        self._anim = None
        self._clear_play()
        self._arm(now)

    def _clear_play(self):
        """follow 체류·jump 진행·효과를 버린다 (정지·look 전이에서)."""
        self._cross = None
        self._jump_stage = None
        self._jump_screen = None
        self._jump_to = None
        self._jump_next = None
        self._effect = None

    def _begin(self, kind, target, now):
        """목표를 향한 leg 를 시작한다 (kind = "approach" | "wander")."""
        self.kind = kind
        self._target = target
        if _roam_dist(target, self.pos) <= self.cfg["arrive_px"]:
            self._watch(now)                          # 제자리 구경
            return
        self.phase = "out"
        self._anim = "running-right" if target[0] >= self.pos[0] else "running-left"

    def _watch(self, now):
        self.phase = "look"
        self._clear_play()
        if self.kind in ("approach", "follow"):
            self._anim = "review"
            self._look_until = now + self.cfg["look_s"]
        else:
            self._anim = None
            self._look_until = now + self.cfg["wander_pause_s"]

    def _stand(self):
        """follow 중 그 자리에서 커서를 바라본다 (이 step 은 움직이지 않는다)."""
        self._anim = "review"
        return self._out(False)

    def _start_jump(self, now, sid, landing, next_phase):
        """다른 화면으로 건너가기 시작: 출발 효과 동안 pos 불변, 대상 화면과 착지점은 고정."""
        self.phase = "jump"
        self._target = None
        self._cross = None
        self._jump_stage = "off"
        self._jump_screen = sid
        self._jump_to = (float(landing[0]), float(landing[1]))
        self._jump_next = next_phase
        self._jump_at = now + self.cfg["jump_prep_s"]
        self._jump_ok_at = now + self.cfg["jump_cooldown_s"]
        self._anim = "jumping"
        self._effect = "takeoff"

    def _plan_landing(self, scr, cursor):
        """다른 화면 scr 의 bounds 전체에서 균등 랜덤 착지 후보. 시도마다 uniform 을 x, y 로 정확히 두 번.

        커서와 approach_stop + radius 안이면 버린다. jump_tries 안에 없으면 None — 호출자가
        같은 화면 산책으로 넘어간다.
        """
        x0, y0, x1, y1 = scr.bounds
        stop = self.cfg["approach_stop"] + self.radius
        for _ in range(int(self.cfg["jump_tries"])):
            x = self.rng.uniform(x0, x1)
            y = self.rng.uniform(y0, y1)
            target = _roam_clamp((x, y), scr.bounds)
            if cursor is not None and _roam_dist(target, cursor) < stop:
                continue
            return target
        return None

    def _standoff(self, cursor, rect):
        """커서에서 approach_stop + radius 만큼 떨어진, 펫 쪽의 자리를 rect 로 클램프한 것."""
        stop = self.cfg["approach_stop"] + self.radius
        d = _roam_dist(cursor, self.pos)
        if d <= 0.0:
            ux, uy = -1.0, 0.0
        else:
            ux, uy = (self.pos[0] - cursor[0]) / d, (self.pos[1] - cursor[1]) / d
        return _roam_clamp((cursor[0] + ux * stop, cursor[1] + uy * stop), rect)

    def _note(self, now, cursor, activity):
        """활동 기록. 커서는 cursor_sample_s 마다 한 번만 직전 샘플과 비교한다."""
        if activity:
            self._last_active = now
        if cursor is not None and now - self._sample_at >= self.cfg["cursor_sample_s"]:
            here = (float(cursor[0]), float(cursor[1]))
            if (self._sample is not None
                    and _roam_dist(here, self._sample) >= self.cfg["cursor_move_px"]):
                self._last_active = now
            self._sample = here
            self._sample_at = now

    def _active(self, now):
        return now - self._last_active <= self.cfg["activity_window_s"]

    def _plan_approach(self, cursor, bounds):
        stop = self.cfg["approach_stop"] + self.radius
        d = _roam_dist(cursor, self.pos)
        if d <= stop:
            return self.pos                            # 이미 가까움 → 제자리 구경
        travel = min(d - stop, self.cfg["approach_max"])
        ux, uy = (cursor[0] - self.pos[0]) / d, (cursor[1] - self.pos[1]) / d
        target = _roam_clamp((self.pos[0] + ux * travel, self.pos[1] + uy * travel),
                             bounds)
        if _roam_dist(target, cursor) < stop / 2:
            return None                                # 클램프 때문에 너무 가까워짐
        if _roam_dist(target, self.pos) < self.cfg["min_trip_px"]:
            return self.pos
        return target

    def _wander_on(self):
        # wander_enabled 가 스위치다. 예전 키 wander_radius 를 0 으로 준 설정도 '끔' 으로 읽는다
        # (반경 자체는 더 이상 쓰지 않는다 — 목적지는 bounds 전체에서 고른다).
        return bool(self.cfg.get("wander_enabled", True)) and self.cfg.get("wander_radius", 1.0) != 0

    def _plan_wander(self, cursor, bounds):
        """bounds 전체에서 균등 랜덤 목적지. 시도마다 rng.uniform 을 x, y 로 정확히 두 번 쓴다.

        후보를 버리는 조건: 너무 가깝다(min_trip_px 미만) / 커서에 approach_stop + radius
        안으로 붙는다 / 걷는 선분이 커서와 radius + cursor_margin_px 안으로 스친다(출발
        직후 guard 로 취소될 경로). wander_tries 안에 통과 후보가 없으면 None — 호출자가
        휴식을 다시 추첨하고, 즉시 재시도는 없다.
        """
        x0, y0, x1, y1 = bounds
        stop = self.cfg["approach_stop"] + self.radius
        clearance = self.radius + self.cfg["cursor_margin_px"]
        for _ in range(int(self.cfg["wander_tries"])):
            x = self.rng.uniform(x0, x1)
            y = self.rng.uniform(y0, y1)
            target = _roam_clamp((x, y), bounds)
            if _roam_dist(target, self.pos) < self.cfg["min_trip_px"]:
                continue
            if cursor is not None:
                if _roam_dist(target, cursor) < stop:
                    continue                           # 사용자 작업 위로 걸어 들어가지 않는다
                if _roam_seg_dist(cursor, self.pos, target) < clearance:
                    continue                           # 가는 길에 커서를 스친다
            return target
        return None

    def _plan(self, now, cursor, bounds, screens):
        """휴식 끝. 우선순위: follow(가끔) > approach > wander(다른 화면이 있으면 가끔 jump) > 휴식 재추첨.

        새 행동 선택 난수는 여기서 뽑는다: follow 자격이면 uniform(0, 1) 1회(+ 고르면 길이 1회),
        점프 자격이면 uniform(0, 1) 1회(+ 고르면 화면 index 1회와 착지 후보 시도당 2회).
        follow_p=0 이면 follow 선택 난수를, jump_enabled=False(또는 다른 화면 없음)면 점프 선택
        난수를 생략한다 — 옛 fixture 의 호출 수가 그대로인 이유. jump_p=0 은 자격이 있으면 확률
        난수 1회를 소비하고 거절된다. 휴식 재추첨(_arm)의 난수는 기존대로다.
        """
        active = self._active(now) and cursor is not None
        if (active and self.cfg["follow_p"] > 0 and now >= self._follow_ok_at
                and self.rng.uniform(0, 1) < self.cfg["follow_p"]):
            self.kind = "follow"
            self.phase = "follow"
            self._target = None
            self._anim = None
            self._follow_until = now + self.rng.uniform(self.cfg["follow_min_s"],
                                                        self.cfg["follow_max_s"])
            self._follow_ok_at = now + self.cfg["follow_cooldown_s"]
            self._follow_jumps = 0
            self._cross = None
            return
        if active and now >= self._approach_ok_at:
            target = self._plan_approach(cursor, bounds)
            if target is not None:
                self._approach_ok_at = now + self.cfg["approach_cooldown_s"]
                self._begin("approach", target, now)
                return
        if self._wander_on() and now >= self._wander_ok_at:
            others = [s for s in screens if s.id != self.screen]
            if (others and self.cfg.get("jump_enabled", True) and now >= self._jump_ok_at
                    and self.rng.uniform(0, 1) < self.cfg["jump_p"]):
                i = min(int(self.rng.uniform(0, len(others))), len(others) - 1)
                landing = self._plan_landing(others[i], cursor)
                if landing is not None:
                    self._wander_ok_at = now + self.cfg["wander_cooldown_s"]
                    self.kind = "wander"
                    self._start_jump(now, others[i].id, landing, "look")
                    return
            target = self._plan_wander(cursor, bounds)
            if target is not None:
                self._wander_ok_at = now + self.cfg["wander_cooldown_s"]
                self._begin("wander", target, now)
                return
        self.kind = None                               # 할 일이 없다 — 그 자리에서 쉰다 (귀가 없음)
        self.settled = True
        self._arm(now)

    def _resolve_screen(self, screens, bounds):
        """현재 화면과 그 bounds. screens 가 비면 bounds 인자의 단일 화면이다."""
        if not screens:
            return bounds
        if _roam_find_screen(screens, self.screen) is None:
            sid = _roam_screen_at(screens, self.pos)
            if sid is None:
                sid = min(screens, key=lambda s: _roam_rect_dist(self.pos, s.bounds)).id
            self.screen = sid
        return _roam_find_screen(screens, self.screen).bounds

    def _clamp_home(self, bounds, screens):
        """화면 구성이 바뀌어 pos 를 들일 때 home 도 들인다 — 단, home 이 어느 화면 bounds 안에
        멀쩡히 있으면 그대로 둔다(점프로 다른 화면에 있는 동안 home 을 착지 화면으로 옮기지 않는다)."""
        if screens and any(_roam_inside(self.home, s.bounds) for s in screens):
            return
        self.home = _roam_clamp(self.home, bounds)

    def _step_jump(self, now, cursor, screens):
        if self._jump_next == "follow":
            if cursor is None:
                self._stop(now)                        # follow 의 점프: 커서가 없으면 취소
                return self._out(False)
            if now >= self._follow_until:
                self._watch(now)                       # 마감이 먼저다 — 전송 전이면 원래 화면에서 자연 완료
                return self._out(False)
        if self._jump_stage == "off":
            if now < self._jump_at:
                return self._out(False)
            scr = _roam_find_screen(screens, self._jump_screen)
            landing = self._jump_to
            clearance = self.radius + self.cfg["cursor_margin_px"]
            if (scr is None or not _roam_inside(landing, scr.bounds)
                    or (cursor is not None and _roam_dist(cursor, landing) < clearance)):
                self._stop(now)                        # 대상 화면이 사라졌거나 줄었거나 커서가 착지를 덮었다
                return self._out(False)
            self.pos = landing
            self.screen = scr.id
            self._jump_stage = "land"
            self._land_until = now + self.cfg["jump_land_s"]
            self._anim = None
            self._effect = "landing"
            return self._out(True)
        if now < self._land_until:
            return self._out(False)
        if self._jump_next == "follow":
            self._follow_jumps += 1
            self._clear_play()
            self.phase = "follow"                      # 마감 전이면 새 화면에서 이어 간다
            return self._out(False)
        self._watch(now)                               # 산책 점프: 잠깐 멈춘 뒤 그 자리에서 쉰다
        return self._out(False)

    def _step_follow(self, now, dt, cursor, bounds, screens):
        if cursor is None:
            self._stop(now)                            # 커서가 없다: 취소 (자연 완료 아님)
            return self._out(False)
        if now >= self._follow_until:
            self._watch(now)                           # 마감 — 구경 도착처럼 바라본 뒤 그 자리에서 쉰다
            return self._out(False)
        stop = self.cfg["approach_stop"] + self.radius
        clearance = self.radius + self.cfg["cursor_margin_px"]
        if screens:
            cs = _roam_screen_at(screens, cursor)
            if cs is None:
                self._cross = None                     # 화면 사이 빈틈: 안전 대기, 체류 시계 해제
                return self._stand()
            if cs != self.screen:
                if self._cross is None or self._cross[0] != cs:
                    self._cross = (cs, now)            # 대상 화면이 바뀌면 체류를 새로 잰다
                elif (now - self._cross[1] >= self.cfg["follow_cross_s"]
                      and self._follow_jumps < int(self.cfg["follow_max_jumps"])
                      and self._follow_until - now >= self.cfg["follow_min_left_s"]
                      and self.cfg.get("jump_enabled", True) and now >= self._jump_ok_at):
                    scr = _roam_find_screen(screens, cs)
                    landing = self._standoff(cursor, scr.bounds)
                    if _roam_dist(landing, cursor) >= clearance:
                        self._start_jump(now, cs, landing, "follow")
                        return self._out(False)
            else:
                self._cross = None
        d = _roam_dist(cursor, self.pos)
        if d <= stop + self.cfg["follow_slack_px"]:
            return self._stand()                       # 여백 안: 서서 바라본다 (커서가 들어와도 움직이지 않는다)
        target = self._standoff(cursor, bounds)
        if _roam_seg_dist(cursor, self.pos, target) < clearance:
            return self._stand()                       # 가는 길이 커서를 스친다: 이 step 은 서 있는다
        remaining = _roam_dist(self.pos, target)
        if remaining <= self.cfg["arrive_px"]:
            return self._stand()                       # 클램프된 가장자리에 닿았다
        dx = target[0] - self.pos[0]
        if abs(dx) > self.cfg["follow_turn_px"] or self._anim not in ("running-left", "running-right"):
            self._anim = "running-right" if dx >= 0 else "running-left"
        stride = self.cfg["follow_speed"] * dt
        if stride <= 0.0:
            return self._out(False)
        if remaining <= stride:
            self.pos = target
            return self._out(True)
        ux, uy = (target[0] - self.pos[0]) / remaining, (target[1] - self.pos[1]) / remaining
        self.pos = (self.pos[0] + ux * stride, self.pos[1] + uy * stride)
        return self._out(True)

    # ── 공개 API ──
    def step(self, now, cursor, bounds, *, enabled=True, dragging=False,
             blocked=False, busy=False, activity=False, screens=()):
        """한 tick. cursor=(x, y)|None, bounds=(x0, y0, x1, y1)=허용되는 창 중심 rect.

        blocked = "지금 출발하지 마"(hover, 남의 override 재생 중).
        busy    = "출발 금지"(설정 창·메뉴·spike). 이동 중이면 둘 다 그 자리 정지.
        screens = RoamScreen 목록(현재 화면 포함). 뒤집힌 bounds 의 화면은 여기서 걸러 낸다.
                  비어 있으면 bounds 의 단일 화면이고 점프는 없다. 비어 있지 않으면 현재 화면은
                  이 모델이 확정하고(screen) 그 bounds 를 쓴다 — bounds 인자는 호환용이다.
        """
        now = float(now)
        gap = now - self._last_now
        dt = min(max(gap, 0.0), self.cfg["max_dt_s"])
        self._last_now = now
        self._note(now, cursor, activity)
        # 창보다 작은 화면(bounds 뒤집힘)은 목적지도 착지도 아니다 — 어댑터가 빼지만 여기서도 다시 거른다.
        # 남는 화면이 없으면 bounds 인자의 단일 화면(뒤집혀 있으면 아래 valid 검사가 아무것도 하지 않게 한다).
        screens = tuple(s for s in (screens or ()) if _roam_valid_rect(s.bounds))
        bounds = self._resolve_screen(screens, bounds)
        x0, y0, x1, y1 = bounds
        valid = not (x0 > x1 or y0 > y1)               # 뒤집힌 경계 = 창이 화면보다 크다
        hold = (not enabled) or dragging or blocked or busy

        if self.phase == "rest":
            if hold:
                # 조작이 이어지는 동안 휴식 시각을 계속 뒤로 민다 — 조작이 '끝난' 시점부터
                # 온전한 휴식이 확보된다. 지나간 마감을 따라잡아 곧바로 출발하지 않는다.
                self._arm(now)
                return self._out(False)
            if gap > self.cfg["gap_s"]:
                self._arm(now)                         # 깨어나자마자 출발하지 않게
            if not valid:
                return self._out(False)
            if not _roam_inside(self.pos, bounds):
                self.pos = _roam_clamp(self.pos, bounds)   # 화면이 바뀌어 밖에 남은 창을 들인다
                self._clamp_home(bounds, screens)
                return self._out(True)
            if now < self._next_at:
                return self._out(False)
            self._plan(now, cursor, bounds, screens)
            return self._out(False)                    # 계획한 step 에는 움직이지 않는다

        if hold or gap > self.cfg["gap_s"] or not valid:
            # 사용자 우선: 그 자리 정지, 순간이동 없음. 경계가 뒤집혀도 같은 처리다 —
            # 목표를 남겨 두면 화면이 돌아왔을 때 오래된 경로를 이어 걷게 된다.
            # 점프 중이면 전송 전엔 원래 화면, 뒤엔 착지 화면에 그대로 남는다.
            self._stop(now)
            return self._out(False)

        if not _roam_inside(self.pos, bounds):
            # 화면 구성이 바뀌어 창이 허용 범위 밖에 남았다. 창 전체가 다시 보이도록 안으로
            # 들이고, 하던 이동은 접는다 (계획된 점프와 달리 '복구' 다).
            self.pos = _roam_clamp(self.pos, bounds)
            self._clamp_home(bounds, screens)
            self._stop(now)
            return self._out(True)

        if self.phase == "look":
            if now >= self._look_until:
                self._stop(now, settled=True)          # 구경/산책 멈춤이 끝났다 — 그 자리에서 쉰다
            return self._out(False)

        if self.phase == "jump":
            return self._step_jump(now, cursor, screens)

        if self.phase == "follow":
            return self._step_follow(now, dt, cursor, bounds, screens)

        # out — 목표를 향해 걷는 leg
        leg = _roam_clamp(self._target, bounds)
        if (cursor is not None and _roam_seg_dist(cursor, self.pos, leg)
                < self.radius + self.cfg["cursor_margin_px"]):
            self._stop(now)                            # 커서를 가로지르지 않는다
            return self._out(False)
        remaining = _roam_dist(self.pos, leg)
        stride = self.cfg["walk_speed"] * dt
        if remaining <= max(stride, self.cfg["arrive_px"]):
            moved = leg != self.pos
            self.pos = leg
            self._watch(now)
            return self._out(moved)
        if stride <= 0.0:
            return self._out(False)
        f = stride / remaining
        self.pos = (self.pos[0] + (leg[0] - self.pos[0]) * f,
                    self.pos[1] + (leg[1] - self.pos[1]) * f)
        return self._out(True)

    def set_home(self, pos, now):
        """수동 배치(드래그 끝·크기 변경): 여기가 집이고 지금 자리다. 휴식부터."""
        self.home = (float(pos[0]), float(pos[1]))
        self.pos = self.home
        self.screen = None                             # 수동 배치: 다음 step 에 새 pos 로 화면을 다시 고른다
        self._last_now = float(now)
        self._stop(float(now), settled=True)

    def release(self, now, pos, moved):
        """드래그/클릭 끝. moved 면 새 집(자연 완료), 아니면 집은 그대로 두고 그 자리에
        선다 — 단순 클릭은 자연 완료가 아니다(settled=False)."""
        if moved:
            self.set_home(pos, now)
            return
        self.pos = (float(pos[0]), float(pos[1]))
        self.screen = None
        self._last_now = float(now)
        self._stop(float(now))


# ─────────── 조용한 동행 — 표시(접기/요약/전체) 순수 상태와 요약 내용 ───────────
# 사용자 요구: "이동 중엔 게이지는 접어서 넣어 두고, 와서 펼쳐 주거나 요약으로 작게".
# 사용자의 접기 선택(state["show_panel"])은 자동 표시가 절대 덮어쓰지 않는다 — 화면에
# 그릴 모드는 매번 RoamDisplay.mode(phase, show_panel) 로 유도한다.
# 표시는 한 줄 요약 필 하나뿐이다. full 과 summary 는 **같은 필**(같은 글자, 같은 기하)이고, 무엇이
# 켰는가만 다르다: full = 사용자의 평소 선택(show_panel), summary = 구경·follow 도착 래치(평소 선택이
# 접기여도 잠시 보여 준다). folded = 펫만.
DISPLAY_FULL = "full"           # 평소 선택으로 켜진 요약 필
DISPLAY_FOLDED = "folded"       # 펫만 (걷는 동안, 산책 멈춤, 사용자의 접기 선택)
DISPLAY_SUMMARY = "summary"     # 도착 래치로 켜진 요약 필 — 그리기·기하는 full 과 같다


class RoamDisplay:
    """Roamer 의 phase 를 표시 모드로 옮기는 순수 상태. 상태는 둘이다.

    summary   = 구경(approach)·따라다니기(follow) 도착(look)으로 켜진 요약 래치. 걷기·점프·follow
                시작, 자연 완료(구경 만료), 명시적 중단이 끈다. hover 로 멈춘 것은 중단이 아니라 래치를
                유지한다 — 요약을 보려면 커서를 올려야 하기 때문이다. 도착 자리에서의 구경은 "hover 로 멈춤"
                과 "6초가 끝남" 이 둘 다 rest 라, Roamer.settled 로 구별한다: settled=False(정지)면 유지,
                True(자연 완료)면 평소 선택으로 복원.
    dismissed = 래치 중 사용자가 접기/펴기 조작으로 필을 접어 둔 상태(그 방문 동안만). 평소 선택(show_panel)은
                건드리지 않으므로 자연 완료·중단 뒤엔 그 자리에서 평소 선택이 그대로 돌아온다. 래치가 꺼지면
                같이 꺼진다. 표시가 요약 필 하나로 통일되면서(2026-09-12) 옛 expanded(요약 ↔ 큰 게이지)의
                자리를 이것이 대신한다 — 접힌 평소 선택이 방문 한 번의 클릭으로 펼침으로 뒤집히면 안 된다.

    note() 의 우선순위: 명시적 중단/비활성 > 이동(걷기·점프·follow) > 구경/follow 도착 > 자연 완료 휴식(그 자리).
    note() 는 매 tick 불리며 look 동안 summary 를 계속 켠다 — dismissed 는 그 안에서도 유지된다.
    """

    def __init__(self):
        self.summary = False
        self.dismissed = False

    def reset(self):
        """수동 배치(드래그 끝 moved, set_home, 펫 교체) 와 메뉴 시작: 래치와 접어 둠을 둘 다 끈다."""
        self.summary = False
        self.dismissed = False

    def note(self, phase, kind, away, *, interrupted=False, enabled=True, settled=True):
        """매 tick, Roamer.step 직후. interrupted = 설정 창·메뉴·spike·공백 (dragging 은 아님:
        클릭의 mouseDown 도 한 tick dragging 을 세우므로, 진짜 드래그는 release(moved) 가 reset 한다).
        settled = Roamer.settled — rest 인데 자연 완료가 아니면(hover·클릭 정지) 래치를 유지한다."""
        if interrupted or not enabled:
            self.reset()
            return
        if phase in ("out", "jump", "follow"):
            self.reset()                               # 이동 중엔 접는다
        elif phase == "look" and kind in ("approach", "follow"):
            self.summary = True
        elif phase == "rest" and settled:
            self.reset()                               # 자연 완료 → 그 자리에서 평소 선택 (집이든 아니든)

    def toggle(self, show_panel):
        """접기/펴기 조작(꺾쇠 버튼·메뉴 '접기/펴기') → 새 show_panel.

        래치 중이면 그 방문 동안의 접어 둠(dismissed)만 뒤집고 show_panel 은 그대로 돌려준다(평소 선택 불변).
        아니면 기존처럼 반전한다.
        """
        if self.summary:
            self.dismissed = not self.dismissed
            return show_panel
        return not show_panel

    def mode(self, phase, show_panel):
        if phase in ("out", "jump", "follow"):
            return DISPLAY_FOLDED                  # 걷기·점프·follow 동안엔 무조건 접는다
        if self.summary:
            return DISPLAY_FOLDED if self.dismissed else DISPLAY_SUMMARY
        if phase == "look":
            return DISPLAY_FOLDED                  # 산책 멈춤: 조용히
        return DISPLAY_FULL if show_panel else DISPLAY_FOLDED


def _roam_valid_pct(value):
    """요약에 쓸 수 있는 수치인가 — 실수형(bool 제외), 유한, 0 이상. 아니면 버린다(0 으로 꾸미지 않는다)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(value) and value >= 0


def roam_summary(mode, oauth, stats, onboard, cost_today, has_admin_key, cost_month=None,
                 reset_texts=None, spike_first=False, cost_budget=None, auth_error=False,
                 api_error=False, api_stale=False, credit_text=None):
    """요약 필 내용(Claude 구간) → (kind, payload). 데이터가 없으면 0% 를 지어내지 않고 상태 키를 준다.

    **숫자는 언제나 서버 값이다**(사용자 결정 2026-10-05: "추정 로그치 적는건 이제 없애자").
    서버 행이 없으면 stats 에 무엇이 들어 있든 상태 키만 준다 — 로그는 급증 감지에만 쓴다.

    ("status", key)      key 는 TR 의 기존 키: need_admin_key / loading / onb_install / onb_login /
                         scanning / token_expired / api_key_rejected / api_unreachable
    ("cost", (today, month, budget))   API 모드의 오늘·이달 비용과 월 예산. month/budget 은 없으면 None
    ("exact", rows)      정확 모드: 앞 3행(세션·주간·모델) 중 유효 행. 크레딧 행은 이 한도 밖이다.
    rows 의 원소는 (label, pct, spiking, reset_text) 이고, 크레딧 행만 다섯 번째로 표시 문자열을
    더 싣는다(credit_text). 렌더러는 다섯 번째가 있으면 %를 만들지 않고 그 문자열을 그대로 쓴다.
    credit_text 는 **어댑터가 만들어 넘긴다** — RUNTIME["credit_display"] 를 여기서 읽으면 이 함수가
    불순해지고, 순수성은 이 함수의 기존 계약이다(시각을 계산하지 않는 것과 같은 이유다).
      label      서버 라벨 원문(원문이 "session" 이어도 번역 키가 아니다).
      spiking    첫 행(세션)만 spike_first — 이 제공자의 로그 급증(provider_spiking).
      reset_text 리셋 시각 문구(호출자가 fmt_countdown 으로 만든 문자열) 또는 None. row[2] 를 그대로
                 쓴다 — 이 함수는 시각을 계산하지 않는다(순수). reset_texts 는 옛 호출부 호환용이고 읽지 않는다.
    정확 모드 행이 있는데 유효 행이 하나도 없으면 상태(scanning)를 준다.

    auth_error 는 '서버가 토큰을 거부했다'는 사실(OAUTH_STATUS["auth_error"])이고, 어댑터가 넘긴다.
    서버 행이 없고 토큰이 거부됐다면 로그가 있든 없든 token_expired 다 — 보여 줄 숫자는 서버에만
    있고, 사용자가 할 일(토큰 되살리기)은 로그 유무와 상관없다. 이 판정은 온보딩 안내보다 앞선다
    (로그인은 이미 했고 토큰만 되살리면 되는 상태라, 'Claude Code 로그인 필요'보다 구체적이다).

    api_error 는 '마지막 비용 조회에서 키가 거부됐다'는 사실이고, auth_error 와 같은 자리에서
    어댑터가 넘긴다. 없는 숫자를 'loading' 으로 부르는 것은 아직 조회 중일 때만 참이다 — 키가
    거부된 뒤에도 같은 문구를 띄우면 사용자는 자기가 할 일이 있다는 것을 영영 모른다.
    api_stale 은 '마지막 조회가 키 문제가 아닌 이유로 실패했다'는 사실이다(api_error_kind
    가 둘을 가른다). 두 문구를 섞지 않는 이유는 그 함수의 독스트링에 있다.

    순서가 계약이다: 키가 없으면 api_error 와 무관하게 need_admin_key(넣을 키가 없는데 키를
    고치라고 할 수 없다), 숫자가 있으면 지난 실패로 가리지 않고 cost, 그 다음이 이 판정이다.
    둘 다 켜져 있으면 키 쪽이 이긴다 — 더 구체적이고, 사용자가 할 일이 있는 쪽이다.
    """
    if mode == "api":
        if not has_admin_key:
            return ("status", "need_admin_key")
        if not _roam_valid_pct(cost_today):
            if api_error:
                return ("status", "api_key_rejected")
            return ("status", "api_unreachable" if api_stale else "loading")
        return _cost_segment(True, cost_today, cost_month, cost_budget, False, False,
                             ("need_admin_key", "api_key_rejected", "api_unreachable"))
    if oauth:
        rows = []
        for i, row in enumerate(list(oauth)):
            # 게이지(세션·주간·모델)의 자리는 **위치**로 고정이다: 앞 SUMMARY_GAUGE_ROWS
            # 행만 후보이고, 그중 하나가 못 쓸 값이라고 해서 네 번째 행이 그 자리를
            # 대신 채우지 않는다. 'kept 개수'로 세면 바로 그 대체가 일어난다.
            #
            # 크레딧 행은 이 한도 밖이라 위치와 무관하게 통과한다. 게이지가 아니라서
            # 예전에는 통째로 버렸지만, 크레딧 행은 **켠 사람에게만 존재한다** — 그 행이
            # 보이는 사용자는 정확히 그것을 보려고 켠 사람이다. 켜지 않았으면 행 자체가
            # 오지 않으므로 0% 크레딧을 지어낼 일도 없다. 한도 밖에 두어야 크레딧이
            # 모델 행을 밀어내지도 않는다.
            if i >= SUMMARY_GAUGE_ROWS and _label_order(row[0]) < 9:
                continue
            if not _roam_valid_pct(row[1]):
                continue
            reset_text = row[2] if len(row) > 2 and isinstance(row[2], str) and row[2] else None
            # ▲ 는 첫 행에만, 그리고 크레딧 행에는 절대 — 크레딧은 급증과 상관없는 잔액이다.
            out = (row[0], float(row[1]),
                   bool(spike_first) and i == 0 and _label_order(row[0]) < 9, reset_text)
            if credit_text and _label_order(row[0]) >= 9:
                out += (credit_text,)
            rows.append(out)
        return ("exact", rows) if rows else ("status", "scanning")
    if auth_error:
        return ("status", "token_expired")
    if onboard in ("install", "login"):
        return ("status", "onb_" + onboard)
    # 서버 응답을 기다리는 중 — 로그가 있어도 숫자는 만들지 않는다.
    return ("status", "scanning")


def _cost_segment(has_admin_key, cost_today, cost_month, cost_budget, api_error, api_stale,
                  keys):
    """API 비용 구간 — Codex(roam_summary_codex_cost)가 쓰고, Claude(roam_summary)는 숫자 쪽만 쓴다
    (Claude 의 상태 판정은 roam_summary 안에 그대로 적혀 있다 — v0.26 노트 계약이 그 소스를 읽는다).

    keys = (키 없음, 키 거부, 일시 실패) 상태 키. 순서 규칙은 roam_summary 의 독스트링 그대로.
    """
    need_key, rejected, unreachable = keys
    if not has_admin_key:
        return ("status", need_key)
    if not _roam_valid_pct(cost_today):
        if api_error:
            return ("status", rejected)
        return ("status", unreachable if api_stale else "loading")
    month = float(cost_month) if _roam_valid_pct(cost_month) else None
    budget = float(cost_budget) if _roam_valid_pct(cost_budget) and cost_budget > 0 else None
    return ("cost", (float(cost_today), month, budget))


def roam_summary_codex_cost(has_admin_key, cost_today, cost_month=None, cost_budget=None,
                            api_error=False, api_stale=False):
    """Codex API 모드 구간 — Claude 의 cost 구간과 같은 모양, 상태 키만 Codex 것(사양 §5).

    Claude 키(need_admin_key …)를 그대로 쓰면 Codex 사용자에게 Anthropic 키를 고치라고 말하게 된다.
    """
    return _cost_segment(has_admin_key, cost_today, cost_month, cost_budget, api_error,
                         api_stale, ("codex_need_admin_key", "codex_api_key_rejected",
                                     "codex_api_unreachable"))


# ─────────── 제공자별 표시·게이지·급증 (사양 §2·§3.3·§4·§5) ───────────

def config_bool(value, default=True):
    """설정 값 → bool. 손으로 고친 ~/.claude_pet.json 의 "false"/"0"/"no"/"off"/0/False 는 거짓.

    문자열 "false" 는 파이썬에서 참이라, bool() 을 그대로 쓰면 끈 제공자가 켜진다. None 은 기본값.
    """
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() not in ("false", "0", "no", "off", "")
    return bool(value)


def provider_gauges(runtime, provider):
    """이 제공자의 고른 게이지 목록. 목록이 아닌 값(손으로 고친 설정)은 기본값으로 — 숨기지 않는다.
    빈 목록은 유효하다(= 표시 꺼짐)."""
    rt = RUNTIME if runtime is None else runtime
    allowed = {"claude": CLAUDE_GAUGES, "gemini": GEMINI_GAUGES}.get(provider, CODEX_GAUGES)
    value = rt.get(provider + "_gauges", None)
    if not isinstance(value, (list, tuple)):
        return list(PROVIDER_GAUGE_DEFAULTS.get(provider, allowed))
    if provider == "gemini":
        return _gemini_gauge_list(value)
    return _gauge_list(value, allowed)


def provider_shown(runtime, provider):
    """이 제공자("claude"|"codex"|"gemini")를 필에 보이는가. 게이지를 하나도 고르지 않았으면 꺼짐과 같다."""
    rt = RUNTIME if runtime is None else runtime
    return config_bool(rt.get("show_" + provider, True)) and bool(provider_gauges(rt, provider))


def claude_gauge_class(label):
    """Claude 서버 행의 분류 → "session" | "weekly" | "model" | "credit".

    _label_order 로 가른다: 0 세션, 1 주간, 9 크레딧, 나머지(2 모델군 행, 5 이름 모를 서버 창)는
    모델별. 이름 모를 창을 버리지 않는 이유는 roam_summary 가 그 행을 살리는 것과 같다.
    """
    order = _label_order(label)
    return {0: "session", 1: "weekly", 9: "credit"}.get(order, "model")


def filter_claude_rows(rows, gauges):
    """고른 분류의 서버 행만, 순서 그대로. rows 가 None 이면 None(행 없음과 빈 선택을 섞지 않는다)."""
    if rows is None:
        return None
    chosen = set(gauges or ())
    return [r for r in rows if claude_gauge_class(r[0]) in chosen]


_CODEX_GAUGE_OF = {"codex_session": "session", "codex_weekly": "weekly"}


def filter_codex_rows(rows, gauges):
    """Codex 행(라벨 codex_session/codex_weekly)을 고른 게이지로 거른다. None 은 None."""
    if rows is None:
        return None
    chosen = set(gauges or ())
    return [r for r in rows if _CODEX_GAUGE_OF.get(r[0]) in chosen]


_PROVIDER_LANES = {"claude": ("session", "weekly", "opus"),
                   "codex": ("codex_session", "codex_weekly")}
_PROVIDER_MODE_KEY = {"claude": "mode", "codex": "codex_mode"}


def provider_spiking(stats, provider, runtime=None):
    """이 제공자의 로그 급증이 지금 있는가. 그 제공자의 API 모드에서는 판정하지 않는다.

    API 모드는 **제공자별**이다 — Claude 를 API 모드로 쓴다고 Codex 의 급증까지 끄지 않는다.
    """
    rt = RUNTIME if runtime is None else runtime
    if not isinstance(stats, dict) or rt.get(_PROVIDER_MODE_KEY[provider]) == "api":
        return False
    spikes = stats.get("spikes")
    if not isinstance(spikes, dict):
        return False
    return any(bool(spikes.get(lane)) for lane in _PROVIDER_LANES[provider])


def _session_row_pct(rows, is_session):
    for row in rows or ():
        try:
            label, pct = row[0], row[1]
        except (TypeError, IndexError):
            continue
        if is_session(label):
            return pct if _roam_valid_pct(pct) else None
    return None


def session_reset_jump(prev_claude, claude, prev_codex, codex):
    """세션 리셋 점프 — 직전 새로고침의 서버 세션 사용률이 5 초과이고 이번이 1 미만.

    Claude 는 _label_order 0 인 행, Codex 는 codex_session 행. 둘은 독립으로 판정하고 하나라도
    넘으면 True(점프는 한 번). 로그 %는 쓰지 않는다(사양 §4).
    """
    pairs = ((prev_claude, claude, lambda lb: _label_order(str(lb)) == 0),
             (prev_codex, codex, lambda lb: lb == "codex_session"))
    for before, after, is_session in pairs:
        a = _session_row_pct(before, is_session)
        b = _session_row_pct(after, is_session)
        if a is not None and b is not None and a > 5 and b < 1:
            return True
    return False


# ── 리셋 감지(TOK-92) — 주간·모델별 주간·Gemini 게이지, 리셋 시각 바뀜 ─────────────────────────
# 세션 점프(session_reset_jump)는 그대로 두고, 그 밖의 보이는 게이지에 같은 규칙(직전 > 5 %, 이번 < 1 %)을
# 넓힌다. 숫자는 서버 값만 쓴다 — 새 숫자를 화면에 내지 않고, 점프와 강조색으로만 알린다.
RESET_HIGH_PCT = 5.0          # 직전 사용률이 이것을 넘고
RESET_LOW_PCT = 1.0           # 이번 사용률이 이것보다 낮으면 리셋
RESET_SURPRISE_SEC = 600      # 직전에 받은 리셋 시각보다 이만큼 넘게 일찍이면 "깜짝 리셋"(초깃값)
RESET_MOVED_SEC = 3600        # 리셋 시각이 직전과 이만큼 넘게 다르면 "리셋 시각 바뀜"(초깃값)
RESET_MARK_SEC = 600          # 강조색이 남는 시간(초깃값)
_RESET_WATCH_LOCK = threading.Lock()


def _aware_dt(value):
    return value if isinstance(value, datetime) and value.tzinfo is not None else None


def reset_watch_readings(oauth, codex, gemini, runtime=None, buckets=None):
    """보이는 게이지의 서버 값 → {(제공자, 행 라벨): (pct, reset_dt 또는 None, 세션인가)}.

    '보이는'은 필과 같은 거르기다: 제공자 표시·API 모드가 아님·고른 게이지. 크레딧은 게이지가 아니라 뺀다.
    세션인가(세 번째 값)는 '사용률 리셋은 session_reset_jump 가 맡는다'는 뜻이다 — Claude 의 세션 행과
    codex_session. Gemini 는 세션 창도 이 감지가 맡는다(지금 세션 점프에 Gemini 는 없다).
    못 쓰는 사용률의 행은 빠진다. 리셋 시각은 tz 가 있는 datetime 만 쓴다(글자로 온 것은 None).
    """
    rt = RUNTIME if runtime is None else runtime
    out = {}

    def put(provider, rows, own_session):
        for row in rows or ():
            try:
                label, pct = row[0], row[1]
            except (TypeError, IndexError):
                continue
            if not _roam_valid_pct(pct):
                continue
            reset = _aware_dt(row[2]) if len(row) > 2 else None
            out[(provider, label)] = (float(pct), reset, bool(own_session(label)))

    if provider_shown(rt, "claude") and rt.get("mode") != "api" and isinstance(oauth, list):
        rows = filter_claude_rows(oauth, provider_gauges(rt, "claude")) or []
        put("claude", [r for r in rows if _label_order(str(r[0])) < 9],
            lambda lb: _label_order(str(lb)) == 0)
    if provider_shown(rt, "codex") and rt.get("codex_mode") != "api" and isinstance(codex, list):
        put("codex", filter_codex_rows(codex, provider_gauges(rt, "codex")),
            lambda lb: lb == "codex_session")
    if provider_shown(rt, "gemini") and isinstance(gemini, list):
        put("gemini", filter_gemini_rows(gemini, provider_gauges(rt, "gemini"), buckets),
            lambda lb: False)
    return out


def reset_watch(memory, readings, now, react=True):
    """직전 기억과 이번 값을 견준다 → (새 기억, 사건). 순수 함수 — memory 를 고치지 않는다.

    사건 = {"resets": {key: "surprise" | "scheduled"}, "moved": {key, ...}}
      리셋   세션이 아닌 게이지에서 직전 > RESET_HIGH_PCT, 이번 < RESET_LOW_PCT. 직전에 받은 리셋 시각이
             now 보다 RESET_SURPRISE_SEC 넘게 뒤였으면 깜짝, 아니면(시각을 몰랐어도) 예정.
      바뀜   직전 리셋 시각이 아직 지나지 않았는데 이번 시각이 그와 RESET_MOVED_SEC 넘게 다르다(세션 포함).
             지난 시각을 넘겨 다음 주기로 넘어간 것은 바뀜이 아니다 — 매 주기마다 울리게 된다.
    이번에 오지 않은 게이지(실패한 회차)는 기억을 그대로 둔다 — 다음에 온 값은 마지막으로 받은 값과 견준다.
    react 가 거짓이면 사건은 비지만 기억은 고친다: 켜는 순간 꺼져 있던 동안의 낡은 값과 견주지 않게.
    """
    mem = dict(memory or {})
    resets, moved = {}, set()
    for key, (pct, reset, own_session) in (readings or {}).items():
        prev = mem.get(key)
        mem[key] = (pct, reset)
        if not react or prev is None:
            continue
        prev_pct, prev_reset = prev
        if not own_session and prev_pct > RESET_HIGH_PCT and pct < RESET_LOW_PCT:
            early = prev_reset is not None and (prev_reset - now).total_seconds() > RESET_SURPRISE_SEC
            resets[key] = "surprise" if early else "scheduled"
        if (prev_reset is not None and reset is not None and prev_reset > now
                and abs((reset - prev_reset).total_seconds()) > RESET_MOVED_SEC):
            moved.add(key)
    return mem, {"resets": resets, "moved": moved}


def reset_jump_count(session_jump, events):
    """이번 회차의 점프 수 — 0, 1(예정 리셋·세션 리셋), 2(깜짝 리셋이 하나라도). 여러 게이지는 한 묶음."""
    resets = (events or {}).get("resets") or {}
    if any(v == "surprise" for v in resets.values()):
        return 2
    return 1 if (session_jump or resets) else 0


def reset_watch_tick(store, oauth, codex, gemini, session_jump, now=None, runtime=None, buckets=None):
    """두 플랫폼의 새로고침이 부르는 한 자리 → 점프 수(reset_jump_count).

    store(state)에 기억(reset_memory)과 강조(reset_marks: {key: {"label": 끝, "reset": 끝}}, epoch 초)를
    남기고, 강조가 바뀌면 reset_marks_rev 를 올린다(필 메모 키). 설정 reset_react 가 꺼져 있으면 세션
    점프만 남는다. Claude·Codex 새로고침과 Gemini 스레드가 따로 돌므로 잠금 안에서 고친다.
    """
    rt = RUNTIME if runtime is None else runtime
    now = now or datetime.now(timezone.utc)
    react = config_bool(rt.get("reset_react"), True)
    readings = reset_watch_readings(oauth, codex, gemini, rt,
                                    GEMINI_BUCKETS if buckets is None else buckets)
    with _RESET_WATCH_LOCK:
        mem, events = reset_watch(store.get("reset_memory"), readings, now, react=react)
        # TOK-98: 성공한 Codex 응답(행 목록)에 없는 창은 서버에 그 창이 없다는 뜻이다(Pro 계정은 세션 창이 없다).
        # 그 창의 기억을 지운다 — 다시 생긴 창은 새 창이라 사라진 창의 리셋 시각과 견주면 '바뀜'을 지어낸다.
        # 행이 아예 없는 회차(None, 실패)는 건드리지 않는다. 게이지를 숨긴 것도 창이 없어진 것이 아니므로
        # 거르기 전 행으로 본다.
        if isinstance(codex, list):
            present = {r[0] for r in codex if isinstance(r, (tuple, list)) and r}
            for key in [k for k in mem if k[0] == "codex" and k[1] not in present]:
                del mem[key]
        store["reset_memory"] = mem
        until = now.timestamp() + RESET_MARK_SEC
        marks = {k: dict(v) for k, v in (store.get("reset_marks") or {}).items()
                 if max(v.values() or [0]) > now.timestamp()}
        for key, kind in events["resets"].items():
            if kind == "surprise":
                marks.setdefault(key, {})["label"] = until
        for key in events["moved"]:
            marks.setdefault(key, {})["reset"] = until
        if marks != (store.get("reset_marks") or {}):
            store["reset_marks"] = marks
            store["reset_marks_rev"] = store.get("reset_marks_rev", 0) + 1
    return reset_jump_count(session_jump, events)


def reset_segment_marks(store, provider, now=None, buckets=None):
    """이 제공자 구간에서 강조할 화면 라벨 → {"label": {...}, "reset": {...}}, 없으면 None.

    키는 서버 행 라벨이고 화면 라벨은 구간을 만드는 함수와 같게 만든다: Claude 는 라벨 그대로,
    Codex 는 t(label)(roam_summary_codex), Gemini 는 gemini_row_label. 끝난 강조는 뺀다.
    """
    if isinstance(now, datetime):
        now = now.timestamp()
    now = time.time() if now is None else now
    shown = {"claude": lambda lb: lb, "codex": lambda lb: t(lb),
             "gemini": lambda lb: gemini_row_label(lb, buckets)}[provider]
    out = {"label": set(), "reset": set()}
    for (prov, label), v in (store.get("reset_marks") or {}).items():
        if prov != provider:
            continue
        for part in ("label", "reset"):
            if v.get(part, 0) > now:
                out[part].add(shown(label))
    return out if (out["label"] or out["reset"]) else None


def attach_reset_marks(segment, marks):
    """("exact", rows) 구간에 강조 표시를 세 번째 원소로 붙인다. 다른 구간이나 강조가 없으면 그대로.

    이미 붙은 강조가 있으면 합친다 — 리셋 강조(TOK-92)·남는 한도(TOK-93)·페이스(TOK-94)가 한 구간에 함께 붙는다.
    label·reset 은 합집합, pace 는 사전을 합친다(나중 것이 이긴다)."""
    if not marks or not segment or segment[0] != "exact":
        return segment
    prev = segment[2] if len(segment) > 2 and segment[2] else None
    if prev:
        merged = {"label": set(prev.get("label") or ()) | set(marks.get("label") or ()),
                  "reset": set(prev.get("reset") or ()) | set(marks.get("reset") or ())}
        pace = dict(prev.get("pace") or {})
        pace.update(marks.get("pace") or {})
        if pace:
            merged["pace"] = pace
        marks = merged
    return (segment[0], segment[1], marks)


def codex_summary_segment(runtime, rows, spiking=False, cost_today=None, cost_month=None,
                          api_error=False, api_stale=False, auth_error=False):
    """Codex 구간 하나(표시 설정·게이지 선택·API 모드 반영). 보일 게 없으면 None.

    어댑터의 codex_summary 훅이 부른다. 구독 모드는 서버 행을 고른 게이지로 거른 뒤
    roam_summary_codex 로, API 모드는 roam_summary_codex_cost 로 간다.
    구독 모드에서 행이 없고 auth_error(CODEX_STATUS, 401/403)면 ("status", "codex_token_expired") —
    Claude 의 token_expired 와 같은 자리다. 행이 있으면 행이 이긴다.
    """
    rt = RUNTIME if runtime is None else runtime
    if not provider_shown(rt, "codex"):
        return None
    if rt.get("codex_mode") == "api":
        return roam_summary_codex_cost(bool(rt.get("openai_admin_key")), cost_today,
                                       cost_month, rt.get("codex_budget"),
                                       api_error=api_error, api_stale=api_stale)
    rows = filter_codex_rows(rows if isinstance(rows, list) else None,
                             rt.get("codex_gauges", list(CODEX_GAUGES)))
    if rows:
        return roam_summary_codex(rows, spiking=spiking)
    return ("status", "codex_token_expired") if auth_error else None


def gemini_gauge_class(label, buckets=None):
    """Gemini 행 라벨 → 게이지 이름("session" | "weekly" | "group"), 모르는 라벨이면 None.

    "gemini_group:<bucket id>" 의 버킷이 Gemini 묶음이면 그 창의 종류(gemini_window_kind) — 세션도
    주간도 아닌 창은 "weekly" 쪽에 둔다(세션 칸만 고른 사용자에게 뜻 모를 줄이 서지 않게). Gemini 묶음이 아니면
    "group". 소속과 창은 버킷 표(buckets — 주지 않으면 GEMINI_BUCKETS)에서 읽고, id 의 모양에서 짐작하지
    않는다. 표에 없는 버킷은 "group" 이다."""
    if isinstance(label, str) and label.startswith("gemini_group:"):
        table = GEMINI_BUCKETS if buckets is None else buckets
        entry = table.get(label[len("gemini_group:"):])
        if entry and entry[1]:
            return gemini_window_kind(entry[0]) or "weekly"
        return "group"
    return None


def filter_gemini_rows(rows, gauges, buckets=None):
    """고른 게이지의 Gemini 행만, 행 순서 그대로. None 은 None, 모르는 라벨은 버린다."""
    if rows is None:
        return None
    chosen = set(gauges or ())
    return [r for r in rows if gemini_gauge_class(r[0], buckets) in chosen]


def gemini_row_label(label, buckets=None):
    """Gemini 행 라벨 → 필에 보일 글자. 창(window)은 버킷 표에서 읽는다 — bucket id 의 모양은 읽지 않는다.

    창의 이름은 Claude·Codex 와 **같은 글자**다: 세션 = t("session"), 주간 = t("weekly") (TOK-63).
      · Gemini 묶음의 "gemini_group:<bucket id>" → t("session") / t("weekly"), 모르는 창이면 t("gemini").
      · 나머지 묶음의 "gemini_group:<bucket id>" → t("gemini_group_session") / t("gemini_group_weekly"),
        모르는 창이면 t("gemini_group").
    """
    if isinstance(label, str) and label.startswith("gemini_group:"):
        table = GEMINI_BUCKETS if buckets is None else buckets
        window, is_gemini = table.get(label[len("gemini_group:"):]) or (None, False)
        kind = gemini_window_kind(window)
        if is_gemini:
            return t(kind or "gemini")
        return t("gemini_group_" + kind if kind else "gemini_group")
    return label


# ── 리셋 전 남는 한도(TOK-93) ───────────────────────────────────────────────────────────────
# 주간·모델별 주간 게이지의 리셋까지 남은 시간이 leftover_hours 이하이고 사용률이 leftover_pct 이하이면 한 주기에
# 한 번 손을 흔들고, 그 게이지의 남은시간(둘째 줄)을 리셋될 때까지 강조한다. 새 숫자는 만들지 않는다 — 화면의
# 숫자는 지금 보이는 서버 % 와 남은 시간 그대로다. 세션 창은 뺀다(너무 자주 울린다).
LEFTOVER_HOURS = 6.0          # 초깃값 — 근거 없는 값이라 써 보며 맞춘다(명세 02)
LEFTOVER_PCT = 50.0           # 초깃값
LEFTOVER_MAX_HOURS = 168.0    # 설정 상한: 주간 창보다 길면 언제나 참이 된다
LEFTOVER_SAME_CYCLE_SEC = 3600  # 리셋 시각이 이만큼 안쪽으로 흔들리면 같은 주기다
_LEFTOVER_LOCK = threading.Lock()


def _gemini_row_window(label, buckets):
    """Gemini 행 라벨 → 그 버킷 창의 종류("session" | "weekly" | None). 버킷 표에서 읽는다."""
    if isinstance(label, str) and label.startswith("gemini_group:"):
        entry = (buckets or {}).get(label[len("gemini_group:"):])
        if entry:
            return gemini_window_kind(entry[0])
    return None


def leftover_readings(oauth, codex, gemini, runtime=None, buckets=None):
    """남는 한도를 볼 게이지 → {(제공자, 행 라벨): (pct, reset_dt)}. 필과 같은 거르기(표시·API 모드 아님·고른
    게이지)를 하고, 주간 창만 남긴다: Claude 는 세션·크레딧이 아닌 행(주간·모델별 주간), Codex 는 codex_weekly,
    Gemini 는 버킷 창이 주간인 행. 리셋 시각이 없거나(tz 없는 것 포함) 사용률이 못 쓰는 값인 행은 빠진다."""
    rt = RUNTIME if runtime is None else runtime
    buckets = GEMINI_BUCKETS if buckets is None else buckets
    out = {}

    def put(provider, rows, weekly):
        for row in rows or ():
            try:
                label, pct, reset = row[0], row[1], row[2]
            except (TypeError, IndexError):
                continue
            if not weekly(label) or not _roam_valid_pct(pct):
                continue
            if not isinstance(reset, datetime) or reset.tzinfo is None:
                continue
            out[(provider, label)] = (float(pct), reset)

    if provider_shown(rt, "claude") and rt.get("mode") != "api" and isinstance(oauth, list):
        put("claude", filter_claude_rows(oauth, provider_gauges(rt, "claude")),
            lambda lb: 0 < _label_order(str(lb)) < 9)
    if provider_shown(rt, "codex") and rt.get("codex_mode") != "api" and isinstance(codex, list):
        put("codex", filter_codex_rows(codex, provider_gauges(rt, "codex")),
            lambda lb: lb == "codex_weekly")
    if provider_shown(rt, "gemini") and isinstance(gemini, list):
        put("gemini", filter_gemini_rows(gemini, provider_gauges(rt, "gemini"), buckets),
            lambda lb: _gemini_row_window(lb, buckets) == "weekly")
    return out


def leftover_watch(seen, readings, now, hours=LEFTOVER_HOURS, pct_max=LEFTOVER_PCT, enabled=True):
    """→ (새 seen, 흔들까, 강조할 키 집합). 순수 함수 — seen 을 고치지 않는다.

    seen = {key: 알린 주기의 리셋 시각}. 리셋까지 0 초 초과 hours 시간 이하이고 사용률이 pct_max 이하이면 조건이
    참이다. 그 주기에 아직 알리지 않았으면 흔들고 seen 에 적는다. 리셋 시각이 LEFTOVER_SAME_CYCLE_SEC 안쪽으로
    흔들리는 것은 같은 주기다. 강조는 '조건이 참이고 이 주기에 알린' 게이지 — 사용률이 넘거나 리셋이 지나면 거둔다.
    이번에 오지 않은 게이지(실패한 회차)는 seen 을 그대로 둔다."""
    seen = dict(seen or {})
    wave, marks = False, set()
    if not enabled:
        return seen, False, marks
    for key, (pct, reset) in (readings or {}).items():
        left = (reset - now).total_seconds()
        if not (0 < left <= hours * 3600 and pct <= pct_max):
            continue
        prev = seen.get(key)
        if prev is None or abs((reset - prev).total_seconds()) > LEFTOVER_SAME_CYCLE_SEC:
            seen[key] = reset
            wave = True
        marks.add(key)
    return seen, wave, marks


def leftover_tick(store, oauth, codex, gemini, now=None, runtime=None, buckets=None):
    """두 플랫폼의 새로고침이 부르는 한 자리 → 이번에 손을 흔들까.

    store(state)에 leftover_seen 과 leftover_marks(키 집합)를 남기고, 강조가 바뀌면 leftover_marks_rev 를
    올린다(필 메모 키). 설정: leftover_alert(켜고 끄기), leftover_hours, leftover_pct."""
    rt = RUNTIME if runtime is None else runtime
    now = now or datetime.now(timezone.utc)
    hours = _leftover_number(rt.get("leftover_hours"), LEFTOVER_HOURS)
    pct = _leftover_number(rt.get("leftover_pct"), LEFTOVER_PCT)
    readings = leftover_readings(oauth, codex, gemini, rt, buckets)
    with _LEFTOVER_LOCK:
        seen, wave, marks = leftover_watch(store.get("leftover_seen"), readings, now, hours, pct,
                                           enabled=config_bool(rt.get("leftover_alert"), True))
        store["leftover_seen"] = seen
        if marks != store.get("leftover_marks", set()):
            store["leftover_marks"] = marks
            store["leftover_marks_rev"] = store.get("leftover_marks_rev", 0) + 1
    return wave


def leftover_segment_marks(store, provider, now=None, buckets=None):
    """이 제공자 구간에서 남은시간을 강조할 화면 라벨 → {"label": set(), "reset": {...}}, 없으면 None.
    화면 라벨은 구간을 만드는 함수와 같게: Claude 그대로, Codex t(label), Gemini gemini_row_label."""
    shown = {"claude": lambda lb: lb, "codex": lambda lb: t(lb),
             "gemini": lambda lb: gemini_row_label(lb, buckets)}[provider]
    reset = {shown(lb) for prov, lb in (store.get("leftover_marks") or ()) if prov == provider}
    return {"label": set(), "reset": reset} if reset else None


def _leftover_number(value, default):
    """설정의 수 → float. 손으로 고친 파일의 못 쓰는 값은 초깃값으로."""
    if isinstance(value, bool):
        return default
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return v if math.isfinite(v) else default


def _leftover_form_value(raw, lo, hi, lo_open):
    """설정 창의 글자 → float, 범위 밖이거나 수가 아니면 None. lo_open 이면 lo 는 들지 않는다."""
    try:
        v = float(str(raw).strip())
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v) or v > hi or v < lo or (lo_open and v == lo):
        return None
    return v



def gemini_summary_segment(runtime, rows, auth_error=False, last_error=None, buckets=None):
    """Gemini 구간 하나(표시 설정·게이지 선택 반영). 보일 게 없으면 None — codex_summary_segment 의 짝.

    어댑터의 gemini_summary 훅이 부른다(RUNTIME, state["gemini"], GEMINI_STATUS, GEMINI_BUCKETS —
    buckets 를 주지 않으면 모듈 표). 고른 게이지의 행을 **행 순서대로**(파서가 정한 순서: 세션 → 주간,
    Gemini 묶음 먼저), 라벨은 gemini_row_label 로, 리셋은 지금 기준 카운트다운으로. Gemini 에는 급증 감지가
    없으므로 ▲ 칸은 언제나 False 다. **Gemini 에는 상태 구간이 없다**: 행이 없으면 — 로그인 안 됨
    (auth_error), agy 없음, 일시 실패, 아직 안 받음, 무엇이든 — None 이다. 로그인은 우클릭 메뉴가
    안내한다(대표님: "로그인 안 하면 표시 안 하면 되는 거야"). 0% 블록을 지어내지 않는다. auth_error 와
    last_error 는 부르는 쪽의 모양을 지키려고 받기만 한다.
    """
    rt = RUNTIME if runtime is None else runtime
    if not provider_shown(rt, "gemini"):
        return None
    picked = filter_gemini_rows(rows if isinstance(rows, list) else None,
                                provider_gauges(rt, "gemini"), buckets)
    if picked:
        now_utc = datetime.now(timezone.utc)
        out = []
        for row in picked:
            label, pct, reset_dt, reset_text = (list(row) + [None, None])[:4]
            shown = fmt_countdown(reset_dt, now_utc) if reset_dt is not None else (reset_text or None)
            out.append((gemini_row_label(label, buckets), float(pct), False, shown))
        return ("exact", out)
    return None


# ── 토큰 소비 말풍선(TOK-118) ─────────────────────────────────────────────────────────────
# 연규님 결정(2026-12-21): 필에 붙던 주간 페이스 단어("여유·빠름", TOK-94)를 없애고, **이 컴퓨터의 토큰 소비**가
# 평소보다 빨라지면 펫이 말풍선으로 한 번 말한다. 소비량은 급증 감지가 이미 읽는 로컬 로그(Claude Code, Codex)의
# 가중 합계(_weigh_usage / _weigh_codex_usage 그대로)를 제공자별 **시간당 합계**로 묶은 것이다. Gemini 는 로컬 기록에
# 읽을 수 있는 토큰 수가 없어서(Antigravity 의 대화 DB 안 문서화 안 된 바이너리뿐이다) 앱이 이미 읽는 agy /usage 값의
# **변화량**(같은 리셋 주기 안에서 오른 %p)을 시간당 소비로 쌓는다 — 단위는 다르지만 '평소의 몇 배'는 같은 판정이다.
# 저장하는 것은 시간당 합계와 마지막으로 말한 시각뿐이다(BURN_HISTORY_NAME). 본문·경로·세션 구분 값·모델 이름은 없다.
# 아래 숫자는 명세 초깃값이다 — 연규님 결정에 따라 바꾼다.
BURN_PROVIDERS = ("claude", "codex", "gemini")
BURN_PROVIDER_NAMES = {"claude": "Claude Code", "codex": "Codex", "gemini": "Gemini"}
BURN_HISTORY_NAME = "usage_hours.json"
BURN_HISTORY_DAYS = 28          # 보관 기간
BURN_RECENT_SEC = 3600          # '최근' = 지난 1시간
BURN_USUAL_SKIP_SEC = 86400     # '평소'는 지난 날들 — 지난 24시간은 넣지 않는다(지금의 빠른 소비가 평소를 끌어올리지 않게)
BURN_MIN_ACTIVE_HOURS = 24      # 활동한 시간이 이보다 적으면 판정하지 않는다
BURN_MULT = 2.0                 # 최근 1시간 ≥ 평소 × 이것 (설정 usage_bubble_mult)
BURN_MULT_MIN, BURN_MULT_MAX = 1.0, 10.0   # 설정 범위: 1 보다 크고 10 이하
BURN_FLOOR = {"claude": 100000.0, "codex": 100000.0, "gemini": 2.0}   # 바닥값(가중 합계 / Gemini 는 %p)
BURN_COOLDOWN_SEC = 3 * 3600    # 같은 제공자는 이만큼 안에 다시 말하지 않는다(재시작해도 — 시각을 파일에 둔다)
BURN_SAVE_SEC = 300             # 시간당 합계는 이만큼에 한 번만 쓴다(말한 시각은 곧바로)
BURN_GEMINI_SAME_RESET_SEC = 300   # 리셋 시각이 이만큼 안쪽으로 흔들리면 같은 주기
_BURN_LOCK = threading.Lock()
BURN_STATE = {}                 # 앱의 저장소(메모리) — 시험은 자기 dict 와 임시 path 를 넘긴다


def burn_history_path(home=None):
    """시간당 합계 파일 — ~/.claude_pet/usage_hours.json. 시험은 home 에 임시 폴더를 넘긴다."""
    return os.path.join(home or USER_PET_HOME, BURN_HISTORY_NAME)


def burn_hour(epoch):
    """시각(epoch 초) → 그 시간의 시작(정시, UTC)."""
    return int(float(epoch) // 3600) * 3600


def _burn_epoch(ts):
    try:
        return ts.timestamp()
    except AttributeError:
        return float(ts)


def _burn_amount(row):
    try:
        v = float(row[1])
    except (TypeError, ValueError, IndexError):
        return None
    return v if math.isfinite(v) and v > 0 else None


def _burn_prune(hours, now_epoch):
    cut = burn_hour(now_epoch) - BURN_HISTORY_DAYS * 86400
    return {h: v for h, v in hours.items() if h >= cut}


def burn_merge_logs(hours, entries, since, now):
    """로그 엔트리 (ts, 가중 합계, …) → 시간당 합계에 합친다. 로그가 덮는 시간(since 이후 첫 정시부터)은 로그가 정답이라
    다시 세어 바꾸고(두 번 더하지 않는다), 그보다 오래된 저장값은 그대로, 28일 넘은 시간은 버린다."""
    start = burn_hour(_burn_epoch(since) + 3599)          # since 가 든 시간은 반쪽이라 저장값을 둔다
    now_e = _burn_epoch(now)
    out = {int(h): float(v) for h, v in (hours or {}).items() if int(h) < start}
    for row in entries or ():
        amt = _burn_amount(row)
        if amt is None:
            continue
        try:
            t_ = _burn_epoch(row[0])
        except (TypeError, ValueError):
            continue
        if t_ < start or t_ > now_e:
            continue
        h = burn_hour(t_)
        out[h] = out.get(h, 0.0) + amt
    return _burn_prune(out, now_e)


def burn_recent(entries, now):
    """지난 1시간(now − 1h, now]의 소비 합계."""
    now_e = _burn_epoch(now)
    total = 0.0
    for row in entries or ():
        amt = _burn_amount(row)
        if amt is None:
            continue
        try:
            t_ = _burn_epoch(row[0])
        except (TypeError, ValueError):
            continue
        if now_e - BURN_RECENT_SEC < t_ <= now_e:
            total += amt
    return total


def burn_usual(hours, now_epoch):
    """평소 = 지난 날들(지난 24시간 제외)의 **활동한 시간**(합계 > 0)의 시간당 소비 **중위값**. 평균은 쓰지 않는다 —
    튀는 시간 하나가 기준을 끌고 가지 않게(연규님 확정 2026-12-21). 활동 시간이 BURN_MIN_ACTIVE_HOURS 미만이면 None."""
    edge = float(now_epoch) - BURN_USUAL_SKIP_SEC
    vals = sorted(float(v) for h, v in (hours or {}).items() if v and v > 0 and int(h) + 3600 <= edge)
    n = len(vals)
    if n < BURN_MIN_ACTIVE_HOURS:
        return None
    mid = n // 2
    return vals[mid] if n % 2 else (vals[mid - 1] + vals[mid]) / 2.0


def burn_decide(recent, usual, mult, floor, last_spoke, now_epoch):
    """최근 1시간이 평소 × 배수 이상이고 바닥값 이상이며, 같은 제공자가 3시간 안에 말하지 않았으면 True."""
    if usual is None or recent is None or usual <= 0:
        return False
    if last_spoke is not None and float(now_epoch) - float(last_spoke) < BURN_COOLDOWN_SEC:
        return False
    return recent >= usual * float(mult) and recent >= float(floor)


class GeminiBurnTracker:
    """agy /usage 행 → 소비 사건 [(epoch, 오른 %p)]. 버킷마다 직전 값과 견준다: 같은 리셋 주기 안에서 오른 만큼만 소비다.
    처음 보는 버킷은 기준만 잡고, 리셋(리셋 시각이 바뀜)과 줄어든 값은 0. 직전 값은 메모리에만 둔다."""

    def __init__(self):
        self._prev = {}

    @staticmethod
    def _same_reset(a, b):
        if a is None or b is None:
            return a is None and b is None
        try:
            return abs((a - b).total_seconds()) <= BURN_GEMINI_SAME_RESET_SEC
        except (TypeError, AttributeError):
            return False

    def feed(self, rows, now_epoch):
        total = 0.0
        for row in rows or ():
            try:
                label, pct = str(row[0]), float(row[1])
            except (TypeError, ValueError, IndexError):
                continue
            if not math.isfinite(pct):
                continue
            reset = row[2] if len(row) > 2 else None
            prev = self._prev.get(label)
            if prev is not None and self._same_reset(prev[1], reset) and pct > prev[0]:
                total += pct - prev[0]
            self._prev[label] = (pct, reset)
        return [(float(now_epoch), total)] if total > 0 else []


def burn_load(path):
    """파일 → {"hours": {p: {정시: 합계}}, "spoke": {p: epoch}}. 없거나 깨졌으면 빈 것."""
    out = {"hours": {}, "spoke": {}}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return out
    if not isinstance(data, dict):
        return out
    for p in BURN_PROVIDERS:
        hrs = (data.get("hours") or {}).get(p) if isinstance(data.get("hours"), dict) else None
        if isinstance(hrs, dict):
            clean = {}
            for k, v in hrs.items():
                try:
                    fv = float(v)
                    if math.isfinite(fv) and fv >= 0:
                        clean[int(k)] = fv
                except (TypeError, ValueError):
                    continue
            out["hours"][p] = clean
        sp = (data.get("spoke") or {}).get(p) if isinstance(data.get("spoke"), dict) else None
        if isinstance(sp, (int, float)) and not isinstance(sp, bool) and math.isfinite(sp):
            out["spoke"][p] = float(sp)
    return out


def burn_save(store, path):
    """시간당 합계와 말한 시각만 쓴다 — 같은 폴더 임시 파일 → os.replace. 실패해도 앱은 그대로(다음에 다시)."""
    data = {"v": 1,
            "hours": {p: {str(int(h)): round(float(v), 3) for h, v in sorted((store.get("hours") or {})
                                                                              .get(p, {}).items())}
                      for p in BURN_PROVIDERS if (store.get("hours") or {}).get(p)},
            "spoke": {p: float(v) for p, v in (store.get("spoke") or {}).items() if p in BURN_PROVIDERS}}
    folder = os.path.dirname(path) or "."
    try:
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".usage_hours.", dir=folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, separators=(",", ":"))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return True
    except OSError:
        return False


def _burn_mult(runtime):
    try:
        m = float(runtime.get("usage_bubble_mult", BURN_MULT))
    except (TypeError, ValueError):
        return BURN_MULT
    return m if math.isfinite(m) and BURN_MULT_MIN < m <= BURN_MULT_MAX else BURN_MULT


def burn_tick(store, logs, gemini_rows, now, runtime=None, path=None, can_speak=True):
    """새로고침 한 번 → 말풍선을 띄울 제공자 하나 또는 None. 기록(시간당 합계)은 설정과 상관없이 계속 쌓는다.

    logs: {제공자: (엔트리, since) 또는 None(이번에 읽지 않음)}. gemini_rows: agy /usage 행(없으면 None).
    한 번에 하나만 말한다(BURN_PROVIDERS 순서). 말풍선이 떠 있으면(can_speak False) 판정하지 않는다 — 다음 차례로 미룬다.
    """
    rt = RUNTIME if runtime is None else runtime
    path = path or burn_history_path()
    now_e = _burn_epoch(now)
    with _BURN_LOCK:
        if not store.get("loaded"):
            loaded = burn_load(path)
            store["hours"] = loaded["hours"]
            store["spoke"] = loaded["spoke"]
            store["loaded"] = True
            store.setdefault("recent", {})
            store.setdefault("gem_events", [])
            store.setdefault("saved_at", 0.0)
        hours = store.setdefault("hours", {})
        spoke = store.setdefault("spoke", {})
        recent = store.setdefault("recent", {})
        for p, val in (logs or {}).items():
            if p not in ("claude", "codex") or val is None:
                continue
            entries, since = val
            hours[p] = burn_merge_logs(hours.get(p), entries, since, now)
            recent[p] = burn_recent(entries, now)
        if isinstance(gemini_rows, list):
            tracker = store.get("gem_tracker")
            if tracker is None:
                tracker = store["gem_tracker"] = GeminiBurnTracker()
            events = store.setdefault("gem_events", [])
            g = dict(hours.get("gemini") or {})
            for t_, d in tracker.feed(gemini_rows, now_e):
                events.append((t_, d))
                h = burn_hour(t_)
                g[h] = g.get(h, 0.0) + d
            store["gem_events"] = [(t_, d) for t_, d in events if now_e - BURN_RECENT_SEC < t_ <= now_e]
            hours["gemini"] = _burn_prune(g, now_e)
            recent["gemini"] = sum(d for _t, d in store["gem_events"])
        chosen = None
        if can_speak and config_bool(rt.get("usage_bubble"), True):
            mult = _burn_mult(rt)
            for p in BURN_PROVIDERS:
                if p not in recent or not provider_shown(rt, p):
                    continue
                if burn_decide(recent.get(p), burn_usual(hours.get(p), now_e), mult,
                               BURN_FLOOR.get(p, 0.0), spoke.get(p), now_e):
                    spoke[p] = now_e
                    chosen = p
                    break
        if chosen or now_e - float(store.get("saved_at", 0.0)) >= BURN_SAVE_SEC:
            if burn_save(store, path):
                store["saved_at"] = now_e
        return chosen


def burn_backfill_due(store):
    """앱을 켠 뒤 처음 한 번, 시간당 합계가 비어 있으면 로그에 남은 과거분(28일)으로 채울 차례인가. 한 번만 True."""
    if store.get("backfilled"):
        return False
    store["backfilled"] = True
    return not any(burn_load(store.get("path") or burn_history_path())["hours"].values())


def burn_refresh_step(store, state, rows, codex_entries, now_utc, can_speak=True):
    """새로고침 워커가 부르는 한 단계(두 포트 공통) → 말할 제공자 또는 None. 앱의 state 훅(usage_burn)만 부른다.
    codex_entries 가 None 이면 이번 패스는 Codex 로그를 읽지 않았다. 처음 한 번은 로그의 과거분(28일)으로 채운다."""
    since = now_utc - timedelta(days=7)
    logs = {"claude": (rows, since)}
    if codex_entries is not None:
        logs["codex"] = (codex_entries, since)
    if burn_backfill_due(store):
        old = now_utc - timedelta(days=BURN_HISTORY_DAYS)
        logs["claude"] = (parse_usage_entries(old), old)
        if codex_entries is not None:
            logs["codex"] = (parse_codex_entries(old), old)
    return burn_tick(store, logs, state.get("gemini"), now_utc, can_speak=can_speak)


def burn_bubble_text(provider):
    """말풍선 문구 — 제공자 이름이 앞, 숫자 없이: "Claude Code 토큰 소비가 평소보다 빨라요"."""
    return t("bubble_fast").format(provider=BURN_PROVIDER_NAMES.get(provider, provider))


# ── 말풍선(일반 부품, TOK-118) — 펫이 몇 초 말하는 한 줄. 다른 알림(남는 한도·승인 대기)도 쓸 수 있게 문구만 받는다.
# 필 자리에 그 한 줄을 대신 그린다(그리기·폭·창 맞춤은 필과 같은 길). 누르면 바로 닫힌다. 시스템 알림·소리는 없다.
BUBBLE_SHOW_SEC = 8.0
BUBBLE_MAX_W = 440          # 말풍선 문구가 한 줄로 들어가야 하는 폭 — 네 언어를 실제 글꼴로 재서 시험이 지킨다.
                            # Windows 는 같은 11pt 가 약 1.4배 넓다(Qt 실측: es Claude 367px). 필 폭의 상한은 화면이라
                            # 이 값은 '한 줄 말풍선이 지나치게 길어지지 않게' 하는 선이다(최소 화면 1366 폭 안).
SESSION_BUBBLE_MAX_W = BUBBLE_MAX_W   # 승인 대기·작업 끝 말풍선도 같은 폭 안에(TOK-118)
BUBBLE_BG = "#F2F2F7"
BUBBLE_FG = "#1C1C1F"


def bubble_show(state, text, now, sec=None, kind=None):
    """state 에 말풍선 하나를 띄운다(앞의 것은 바뀐다). now 는 단조 시계. kind="sessions" 면 누를 때 그 세션으로,
    kind="event" 면 이벤트 페이지로 간다."""
    state["bubble"] = {"text": str(text), "until": float(now) + float(BUBBLE_SHOW_SEC if sec is None else sec),
                       "kind": kind}


def bubble_segment(state, now):
    """지금 떠 있는 말풍선 → ("bubble", 문구), 없거나 시간이 지났으면 None."""
    b = state.get("bubble")
    if not b or float(now) >= float(b.get("until", 0.0)):
        return None
    return ("bubble", b.get("text", ""))


def bubble_dismiss(state):
    state["bubble"] = None


# ── 이벤트 말풍선(TOK-176) — 크리스마스 이벤트 동안 펫이 "산타 펫 받으러 가기"를 말한다. 누르면 브라우저로 이벤트 페이지가
# 열리고, 거기서 버튼 한 번으로 펫을 받는다. 앱은 어디에도 접속하지 않는다: 기간은 이벤트 서비스와 같은 두 시각을 이
# 컴퓨터의 시계로만 본다(시계가 틀리면 페이지가 "아직"·"끝났다"를 말한다). 한 번 받으러 갔거나 산타 펫이 이미 들어와 있으면
# 더 말하지 않는다. 우클릭 메뉴의 같은 항목은 말풍선을 놓친 사람이 가는 길이고, 산타 펫 둘을 다 넣기 전까지 있다.
_EVENT_KST = timezone(timedelta(hours=9))
EVENT_SANTA_START = datetime(2026, 12, 25, tzinfo=_EVENT_KST).timestamp()   # 12월 25일 0시(한국 시간)부터
EVENT_SANTA_END = datetime(2027, 1, 2, tzinfo=_EVENT_KST).timestamp()       # 1월 1일까지 — 1월 2일 0시가 되기 전
EVENT_SANTA_PETS = ("santa-pet-1", "santa-pet-2")   # 선물 ZIP 둘(산타녀 펫·산타남 펫)의 폴더 이름이자 pet.json 의 id
EVENT_SANTA_PAGE = "https://token-pet.brillianttiger.io/christmas-event/"
EVENT_SANTA_SHOWN_KEY = "santa2026_shown"   # 설정 파일: 마지막으로 말한 시각 — 앱을 다시 켜도 간격을 지킨다
EVENT_SANTA_DONE_KEY = "santa2026_done"     # 설정 파일: 받으러 간(또는 펫이 이미 있던) 시각 — 있으면 더 말하지 않는다
EVENT_BUBBLE_FIRST_SEC = 20.0               # 앱이 뜨고 이만큼 지나서부터
EVENT_BUBBLE_EVERY_SEC = 4 * 3600.0         # 누르지 않으면 이 간격으로 다시
EVENT_BUBBLE_SHOW_SEC = 12.0                # 다른 말풍선(BUBBLE_SHOW_SEC)보다 길게 — 보고 누를 시간
EVENT_BUBBLE_HOVER_SEC = 3.0                # 마우스가 펫 위에 있는 동안은 이만큼씩 늘려 누르기 전에 사라지지 않게


def event_santa_url(medium="bubble"):
    """앱이 브라우저로 여는 이벤트 페이지 주소. from=app 이면 페이지가 Token Pet 받기 단계를 건너뛴다.
    나머지는 어디서 눌렀는지(말풍선·메뉴)뿐이다 — 사용자나 이 컴퓨터에 대한 값은 싣지 않는다."""
    return (EVENT_SANTA_PAGE + "?from=app&utm_source=token_pet_app&utm_medium=%s&utm_campaign=christmas_2026"
            % ("menu" if medium == "menu" else "bubble"))


def event_santa_open(now_epoch):
    """지금이 이벤트 기간인가 — 시작 시각은 들어가고 끝 시각은 빠진다(이벤트 서비스와 같다)."""
    try:
        return EVENT_SANTA_START <= float(now_epoch) < EVENT_SANTA_END
    except (TypeError, ValueError):
        return False


def event_santa_have(pets_dir=None):
    """pets/ 에 들어와 있는 산타 펫의 id 들(set) — 그 이름의 펫 폴더이거나, 이름을 바꾼 폴더라도 pet.json 의 id 가 그것이다.
    폴더를 보는 규칙은 discover_pets 와 같다(점 폴더·__MACOSX 제외, 한 단계 아래까지)."""
    root = USER_PETS_DIR if pets_dir is None else pets_dir
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return set()
    have = set()
    for name in names:
        if name.startswith(".") or name in _PET_JUNK_DIRS:
            continue
        d = os.path.join(root, name)
        if not _is_pet_dir(d):
            d = _nested_pet_dir(d)
            if d is None:
                continue
        for pid in (name, (_read_pet_json(d) or {}).get("id")):
            if pid in EVENT_SANTA_PETS:
                have.add(pid)
    return have


def event_santa_installed(pets_dir=None):
    """산타 펫을 하나라도 받아 넣었는가 — 그러면 말풍선은 더 묻지 않는다."""
    return bool(event_santa_have(pets_dir))


def event_santa_menu_on(now_epoch, pets_dir=None):
    """우클릭 메뉴에 "산타 펫 받으러 가기"를 둘 때인가 — 기간 안이고 아직 받지 않은 산타 펫이 있다. 받으러 간 적이 있어도 둔다:
    다 받지 못했거나, 남은 한 마리도 받거나, 넣는 법을 다시 보려는 사람이 돌아갈 길이다."""
    return event_santa_open(now_epoch) and len(event_santa_have(pets_dir)) < len(EVENT_SANTA_PETS)


def _event_santa_note(cfg, key, now_epoch, save):
    """설정에 시각 하나를 적는다 — 메모리의 cfg 와 파일(이 키만 얹는다). 파일을 못 써도 이번 실행에서는 지켜진다."""
    cfg[key] = int(now_epoch)
    try:
        (merge_config_updates if save is None else save)({key: cfg[key]})
    except Exception:
        pass


def event_bubble_step(state, cfg, now_epoch, now_mono, hover=False, pets_dir=None, save=None):
    """이벤트 말풍선의 한 박자(0.5초마다) → 방금 띄웠으면 True(포트가 손을 흔들고 다시 그린다).

    싼 것부터 본다: 기간 안 → 아직 받으러 가지 않음 → 앱이 뜬 지 EVENT_BUBBLE_FIRST_SEC → 마지막으로 말한 지
    EVENT_BUBBLE_EVERY_SEC(설정 파일에 적어 두어 다시 켜도 지킨다) → 다른 말풍선이 없음 → 산타 펫이 하나도 없음(폴더를 읽는다).
    펫이 이미 있으면 받은 것으로 적고 다시 보지 않는다. 떠 있는 동안 마우스가 펫 위에 있으면 사라지지 않게 늘린다.
    now_epoch 는 벽시계(기간·간격), now_mono 는 단조 시계(말풍선이 떠 있는 시간)다.
    """
    now_mono = float(now_mono)
    ready = state.setdefault("event_ready_at", now_mono + EVENT_BUBBLE_FIRST_SEC)   # 첫 박자 = 앱이 뜬 때
    b = state.get("bubble")
    if b and b.get("kind") == "event" and now_mono < float(b.get("until", 0.0)):
        if hover:
            b["until"] = max(float(b["until"]), now_mono + EVENT_BUBBLE_HOVER_SEC)
        return False
    if not event_santa_open(now_epoch) or cfg.get(EVENT_SANTA_DONE_KEY) or now_mono < ready:
        return False
    try:
        last = float(cfg.get(EVENT_SANTA_SHOWN_KEY) or 0.0)
    except (TypeError, ValueError):
        last = 0.0
    if 0.0 <= float(now_epoch) - last < EVENT_BUBBLE_EVERY_SEC:
        return False
    if bubble_segment(state, now_mono):
        return False                        # 한 번에 하나 — 지금 떠 있는 말풍선이 끝난 뒤의 박자에 다시 본다
    if event_santa_installed(pets_dir):
        _event_santa_note(cfg, EVENT_SANTA_DONE_KEY, now_epoch, save)
        return False
    bubble_show(state, t("bubble_santa"), now_mono, sec=EVENT_BUBBLE_SHOW_SEC, kind="event")
    _event_santa_note(cfg, EVENT_SANTA_SHOWN_KEY, now_epoch, save)
    return True


def event_bubble_go(cfg, now_epoch, opener, medium="bubble", save=None):
    """말풍선(또는 메뉴의 같은 항목)을 눌렀다 → opener 로 이벤트 페이지를 연다 → 열었으면 True.
    열었으면 받으러 간 것으로 적어 말풍선을 더 띄우지 않는다. 못 열었으면 적지 않는다(다음에 다시 말한다)."""
    try:
        opener(event_santa_url(medium))
    except Exception as e:
        _dbg("event page: %s" % type(e).__name__)
        return False
    _event_santa_note(cfg, EVENT_SANTA_DONE_KEY, now_epoch, save)
    return True


def settings_cache_resets(prev, new):
    """설정 저장 전후(prev, new: RUNTIME 키 + "lang")를 비교해 (reset_oauth, reset_codex).

    다시 조회해야 하는 바뀜만 캐시를 비운다:
      언어            → Claude(서버 행 라벨이 조회할 때 번역된다)
      mode, admin_key → Claude
      codex_mode, openai_admin_key → Codex
    그 밖(게이지·표시·예산·민감도·인사·펫)은 아무것도 비우지 않는다 — 받은 값으로 다시 그리면 된다.
    """
    prev = prev or {}
    new = new or {}

    def changed(k):
        return prev.get(k) != new.get(k)

    reset_oauth = any(changed(k) for k in ("lang", "mode", "admin_key"))
    reset_codex = any(changed(k) for k in ("codex_mode", "openai_admin_key"))
    return reset_oauth, reset_codex


def settings_snapshot(runtime=None):
    """settings_cache_resets 에 넘길 현재 설정 — RUNTIME 사본에 지금 언어를 더한다."""
    snap = dict(RUNTIME if runtime is None else runtime)
    snap["lang"] = L.get("lang")
    return snap


# 요약 필 글자색 — 사용자 결정 2026-09-12(같은 날 "텍스트랑 수치랑 색을 반대로" 로 확정). **수치**가 출처를
# 말한다: 서버 값 에메랄드, API 비용 코랄(로그 추정치의 앰버는 2026-10-05 에 추정과 함께 없어졌다).
# **라벨**(세션·주간·모델, 오늘·이달)은 흰색이 기본이고 잔여량에 따라 경고색(50% 이상)·위험색(85% 이상)으로,
# 급증이면 ▲와 함께 위험색으로 바뀐다. 둘째 줄(리셋 시각)은 보조 글자색. 상태 문구는 기본 글자색.
SUMMARY_COLORS = {
    "exact": "#50C878",       # emerald — 서버 값
    "cost": "#FF7F50",        # coral — API 비용 금액
    "value": TXT_MAIN,        # 라벨 기본(흰색)
    "warn": COL_WARN,         # 라벨: 50% 이상
    "bad": COL_BAD,           # 라벨: 85% 이상 또는 급증
    "sub": TXT_SUB,           # 둘째 줄(리셋 시각)
    "status": TXT_MAIN,
    "notice": "#64D2FF",      # 승인 대기·끝남(TOK-95) — 사용량 숫자와 섞이지 않는 강조색, 첫 줄 맨 앞
    # 리셋 강조(TOK-92) — 깜짝 리셋된 게이지의 라벨, 리셋 시각이 바뀐 게이지의 남은시간. 잔여량 색(경고·위험)과
    # 헷갈리지 않게 그 계열이 아닌 하늘색. sub_hi 는 리셋 줄 안의 run 이라 리셋 줄 글꼴을 따른다(summary_sub_line).
    "accent": "#64D2FF",
    "sub_hi": "#64D2FF",
    "bubble": "#1C1C1F",      # 말풍선(TOK-118) 글자 — 밝은 말풍선 바탕(BUBBLE_BG) 위의 어두운 글자
}
# 리셋 줄(작은 글꼴)을 이루는 run 종류. 줄이 전부 이 종류면 리셋 줄이다 — 그리기와 폭 재기가 같은 판정을 쓴다.
SUMMARY_SUB_KINDS = frozenset(("sub", "sub_hi"))


def summary_sub_line(line):
    """이 줄이 리셋 줄(9.5pt)인가 — run 이 전부 SUMMARY_SUB_KINDS. 그리기·폭 재기·접기가 모두 이것을 쓴다."""
    return all(k in SUMMARY_SUB_KINDS for _t, k in line)
SUMMARY_SEP = " · "
SUMMARY_SPIKE = "▲"           # 급증 행의 라벨 앞 표식 — 색이 이미 급증을 말하므로 글자(급증)는 붙이지 않는다


def summary_value_kind(pct, spiking=False):
    """잔여량 글자색 종류(라벨에 입힌다) — 옛 게이지 막대의 문턱(50/85)과 같다. 급증이면 위험색."""
    if spiking or pct >= 85:
        return "bad"
    return "warn" if pct >= 50 else "value"


def roam_summary_line(kind, payload, tr):
    """roam_summary 결과(구간 하나) → 요약 필 첫 줄의 평문(색 없음). tr 은 번역 콜러블(어댑터는 t).

    exact    라벨 원문 그대로, 표식 없음:      "Session 42% · Weekly 17% · Fable 12%"
    급증 행은 라벨 앞에 ▲(SUMMARY_SPIKE).
    cost     tr("today") 와 달러 두 자리, 이달이 있으면 이어서, 예산이 있으면 " / $예산":   "오늘 $1.23 · 이달 $27.50 / $50"
    status   tr(key)
    """
    return "".join(text for text, _kind in roam_summary_runs([(kind, payload)], tr)[0])


def roam_summary_reset_line(kind, payload, tr):
    """둘째 줄 평문: tr("reset_prefix") 한 번 뒤에 "라벨 남은시간" 을 " · " 로, 같은 문구가 이어지면 한 번만. 없으면 ""."""
    return "".join(text for text, _kind in roam_summary_runs([(kind, payload)], tr)[1])


def _summary_segment_runs(kind, payload, tr, reset_prefix=True, marks=None):
    """구간 하나 → (첫 줄 run 들, 둘째 줄 run 들).

    reset_prefix 는 '이 구간이 둘째 줄을 여는 구간인가'다. 리셋 안내어는 줄 전체에 한 번이고
    (CLAUDE.md: 리셋 단어를 한 번 쓰고, 그 다음 "<라벨> <카운트다운>"), 구간마다 붙이면 제공자가
    둘일 때 "리셋 … · 리셋 …" 이 된다. 조립하는 쪽(roam_summary_runs)만이 자기가 몇 번째인지 알므로
    거기서 정해 넘긴다 — 만들어 놓고 글자를 잘라 내지 않는다. 안내어는 로케일마다 다르고(en "reset ",
    ko "리셋 "), 사용자 데이터에 같은 글자가 들어 있을 수도 있어서 문자열 비교로 지우는 것은 틀린다.

    marks 는 리셋 강조(TOK-92, reset_segment_marks): {"label": 화면 라벨들, "reset": 화면 라벨들}. 라벨이
    "label" 에 있으면 라벨 run 이 "accent"(급증의 위험색이 이긴다), "reset" 에 있으면 그 남은시간 run 이 "sub_hi".
    """
    hi_label = set((marks or {}).get("label") or ())
    hi_reset = set((marks or {}).get("reset") or ())
    if kind == "bubble":
        # 말풍선(TOK-118) — 펫이 하는 말 한 줄. 사용량 숫자와 섞지 않는다.
        return [(str(payload), "bubble")], []
    if kind == "exact":
        main, sub, last_reset = [], [], None
        for row in payload:
            label, pct, spiking, reset_text = row[:4]
            # 다섯 번째 원소는 '이 행은 %가 아니라 이 문자열로 찍어라'는 뜻이다. 크레딧
            # 행이 금액($100.66)을 들고 오는 통로이고, 게이지 행은 4-튜플 그대로다 —
            # 기존 계약이 게이지 행의 튜플 모양을 정확히 핀으로 박고 있어서, 모든 행에
            # 자리를 하나 더 만드는 대신 **있으면 쓰는** 선택자로 뒀다. 없으면 예전과
            # 한 글자도 다르지 않게 찍힌다.
            value_text = row[4] if len(row) > 4 else None
            if main:
                main.append((SUMMARY_SEP, "status"))
            shown = label
            # 라벨 = 잔여량 색(급증이면 ▲ + 위험색), 수치 = 출처 색(서버 값)
            label_kind = ("accent" if shown in hi_label and not spiking
                          else summary_value_kind(pct, spiking))
            main.append(((SUMMARY_SPIKE if spiking else "") + shown, label_kind))
            main.append((f" {value_text}" if value_text else f" {pct:.0f}%", kind))
            if reset_text and reset_text != last_reset:
                if sub:
                    sub.append((SUMMARY_SEP, "sub"))
                elif reset_prefix:
                    sub.append((tr("reset_prefix"), "sub"))
                # reset_prefix 가 False 이고 sub 가 비어 있으면 아무것도 앞에 붙이지 않는다 —
                # 구간 사이 구분자는 조립하는 쪽이 이미 넣는다.
                sub.append((f"{shown} {reset_text}", "sub_hi" if shown in hi_reset else "sub"))
            last_reset = reset_text or last_reset
        return main, sub
    if kind == "cost":
        today, month, budget = (tuple(payload) + (None, None))[:3]
        # 라벨(오늘·이달) = 잔여량 색 — 이달은 예산 대비(흰 → 노 → 빨), 금액 = 코랄, 예산이 있으면 " / $예산"
        runs = [(f"{tr('today')} ", "value"), (f"${today:.2f}", "cost")]
        if month is not None:
            month_kind = summary_value_kind(min(100.0, month / budget * 100)) if budget else "value"
            runs += [(SUMMARY_SEP, "status"), (f"{tr('this_month')} ", month_kind), (f"${month:.2f}", "cost")]
            if budget:
                runs.append((f" / ${budget:.0f}", "cost"))
        return runs, []
    if kind == "notice":
        # 승인 대기·끝남 개수(wait_summary_segment). 둘째 줄은 없다 — 리셋 시각과 무관하다.
        runs = []
        for key, n in payload:
            if runs:
                runs.append((SUMMARY_SEP, "status"))
            runs.append((tr(key).format(n=n), "notice"))
        return runs, []
    return [(tr(payload), "status")], []


def roam_summary_runs(segments, tr):
    """구간 목록 → (첫 줄 run 들, 둘째 줄 run 들); run 은 (text, kind), kind 는 SUMMARY_COLORS 의 키.

    첫 줄은 라벨(흰색 → 경고 → 위험, 잔여량)과 수치(출처 색) 조각, 둘째 줄은 리셋 시각(보조색). 구간 사이는 기본색
    구분자. Claude 옆에 GPT·Gemini·Codex 등 다른 제공자의 사용량은 (kind, payload) 구간을 뒤에
    붙이면 같은 줄에 이어진다. 그리기(draw_summary_pill)와 폭 계산은 run 단위라 손댈 곳이 없다.

    둘째 줄은 구간별 조각의 **문자 그대로의 연결이 아니다**: 리셋 안내어는 줄 전체에 한 번이므로
    둘째 줄을 여는 구간에만 붙인다(reset_prefix). 그 구간이 첫 번째 구간이라는 보장은 없다 —
    앞 구간이 비용 구간처럼 둘째 줄을 내지 않을 수 있어서, 'sub 가 아직 비었는가'로 정한다.
    """
    main, sub = [], []
    for seg in segments:
        # 구간은 (kind, payload) 또는 리셋 강조를 붙인 (kind, payload, marks) — attach_reset_marks.
        kind, payload = seg[0], seg[1]
        m, s_ = _summary_segment_runs(kind, payload, tr, reset_prefix=not sub,
                                      marks=seg[2] if len(seg) > 2 else None)
        if not m:
            continue
        if main:
            main.append((SUMMARY_SEP, "status"))
        main.extend(m)
        if s_:
            if sub:
                sub.append((SUMMARY_SEP, "sub"))
            sub.extend(s_)
    return main, sub


def roam_summary_codex(payload, spiking=False):
    """Codex 사용량 → 요약 필 구간 하나 (kind, payload), 읽을 게 없으면 None.

    payload 는 wham/usage 응답 원문(dict)이거나 parse_codex_usage 가 이미 낸 행 목록이다.
    그리기 코드는 손대지 않는다 — 기존 ("exact", rows) 구간 모양 그대로 뒤에 붙고,
    roam_summary_runs 가 구분자를 넣어 Claude 구간 옆에 이어 준다. 값이 서버가 계산한
    퍼센트라 kind 도 exact(에메랄드)다: 우리 추정치가 아니라는 사실이 색으로 드러난다.
    spiking 은 Codex 자신의 로그 급증(provider_spiking(stats, "codex"))이다. Claude 와 같은
    규칙으로 첫 행(세션)의 라벨에만 ▲ 를 단다 — 다른 제공자의 급증을 옮겨 달지는 않는다.
    읽을 게 없으면 None 이다. 0% 행을 만들어 "거의 안 썼다"로 읽히게 하지 않는다.
    """
    rows = payload if isinstance(payload, list) else parse_codex_usage(payload)
    if not rows:
        return None
    now_utc = datetime.now(timezone.utc)
    out = []
    for i, row in enumerate(rows):
        label, pct, reset_dt, reset_text = (list(row) + [None, None])[:4]
        # 남은 시간은 여기서 다시 센다 — 캐시된 행의 문구는 최대 180초까지 묵은 값이다.
        shown = fmt_countdown(reset_dt, now_utc) if reset_dt is not None else (reset_text or None)
        out.append((t(label), float(pct), bool(spiking) and i == 0, shown))
    return ("exact", out)


def _summary_fold_runs(runs, budget, measure):
    """run 목록 → 예산 안에 들어가는 줄들. **run 경계에서만 접는다.**

    자르지 않는 것이 이 함수의 전부다. 글자를 말줄임하거나 run 을 쪼개면 내용이 바뀌고,
    그러면 "접었다"가 아니라 "잘랐다"가 된다 — Codex 행이 화면에 닿지 않던 원인이 정확히
    뒤에서부터 잘라 내는 roam_fit_runs 였다.

    줄 경계에 놓인 구분자는 지운다(접힘은 줄을 나누는 일이고, 나뉜 자리의 ' · ' 는
    의미가 없다). 라벨과 수치는 한 글자도 잃지 않는다.

    run 하나가 혼자서 예산보다 넓으면 그 run 만으로 한 줄을 만들고 넘치게 둔다. 쪼개면
    내용이 바뀌고, 버리면 잘라 내는 것이다 — 둘 다 이 함수가 하지 않기로 한 일이다.
    """
    # 구분자를 경계로 **덩어리**를 만든다. 한 게이지의 라벨 run 과 값 run 사이도 run
    # 경계지만 **거기서 끊으면 안 된다** — 화면에서 `Fable` 과 `0%` 가 다른 줄에 있는 것은
    # 사용자에게 그냥 깨진 것이다. 끊어도 되는 곳은 구분자 자리뿐이다.
    chunks, cur = [], []
    for run in runs:
        if run[0] == SUMMARY_SEP:
            if cur:
                chunks.append(cur)
            cur = []
        else:
            cur.append(run)
    if cur:
        chunks.append(cur)

    # 구분자는 그 줄의 종류를 물려받는다. 리셋 줄은 run 이 전부 "sub" 여야 하고,
    # 그 성질로 그리는 쪽이 작은 글꼴을 고른다(draw_summary_pill). 여기서 "status" 를
    # 끼워 넣으면 리셋 줄이 더 이상 '전부 sub' 가 아니게 되어 큰 글꼴로 그려진다.
    sep_kind = "sub" if runs and summary_sub_line(runs) else "status"
    lines, line, line_w = [], [], 0.0
    sep_w = measure(SUMMARY_SEP)
    for chunk in chunks:
        w = sum(measure(text) for text, _k in chunk)
        add = w + (sep_w if line else 0.0)
        if line and line_w + add > budget + 0.5:
            lines.append(line)
            line, line_w = [], 0.0
            add = w
        elif line:
            line.append((SUMMARY_SEP, sep_kind))
        line.extend(chunk)
        line_w += add
    if line:
        lines.append(line)
    return lines


def next_pill_width(current, needed, step, cap):
    """지금 폭 + 필요한 폭 → 새 폭. 순수 함수다(창도 상태도 안 본다).

    **커질 때는 즉시, 줄어들 때는 한 단계 아래로 확실히 내려간 뒤에만.** 커지는 쪽을
    미루면 그 프레임에 글자가 필 밖으로 나가고 — 이번 릴리즈가 정확히 그 사고였다 —
    줄어드는 쪽을 즉시 따라가면 경계 근처에서 폭이 오간다(사용자에겐 펫이 실룩거리는
    것으로 보인다). 단조롭게(한번 커지면 절대 안 줄어듦) 두지는 않는다: 내용이 짧아졌는데
    넓은 필이 남아 있는 것이 "유려하게"를 정면으로 어긴다.

    step 은 호출자가 준다. 실측으로 고른 양자화 단위는 쓰지 않는다 — 경계가 두 인접값
    사이에 떨어지느냐가 우연이라 그 실측에만 맞는 값을 고르게 된다. 폭이 흔들리는 원인은
    숫자 한 자리의 폭이므로, 호출자는 '가장 넓은 숫자 한 글자'를 단위로 준다.
    """
    step = max(1.0, float(step))
    want = min(float(cap), math.ceil(float(needed) / step) * step)
    current = float(current)
    if want > current or want <= current - step:
        return want
    return current


def _summary_gauge_count(segments):
    """이 구간 묶음이 내는 게이지 행 수. 상태 구간은 게이지가 아니라 0."""
    total = 0
    for seg in segments:
        kind, payload = seg[0], seg[1]
        if kind == "exact":
            try:
                total += len(payload)
            except TypeError:
                pass
    return total


def _summary_only_gauge_label(segments):
    """게이지 행이 하나뿐일 때 그 행이 화면에 쓰는 라벨. 아니면 None.

    _summary_segment_runs 가 라벨을 쓰는 방식(서버 라벨 원문)을 그대로 따라간다 — 여기서
    다르게 만들면 리셋에서 떼어 낼 접두사가 안 맞는다.
    """
    for seg in segments:
        kind, payload = seg[0], seg[1]
        if kind == "exact":
            try:
                if len(payload) == 1:
                    return payload[0][0]
            except (TypeError, IndexError):
                return None
    return None


def summary_lines(groups, measure, budget, measure_sub=None):
    """제공자별 구간 묶음 → 제공자별 줄 묶음.

        [(provider_id, [segment, ...]), ...]
            -> [(provider_id, [[(text, kind), ...], ...]), ...]

    **순수 함수다.** 창도 RUNTIME 도 datetime.now() 도 보지 않는다. measure(s) 는 s 의
    폭을 주는 콜러블이고 budget 은 필 안쪽의 전체 가로 예산이다.

    **접힘은 여기서 일어나고 호출자는 절대 trim 하지 않는다.** 호출자가 roam_fit_runs 를
    부르던 구조가 Codex 행이 화면에서 잘려 나가던 원인이었다. 잘라 내는 쪽은 언제나 맨
    뒤 구간이었고, 맨 뒤는 언제나 새로 붙인 제공자였다.

    measure 는 게이지 줄의 폭을, measure_sub 는 리셋 줄의 폭을 주는 콜러블이다. 두 줄이
    **다른 글꼴로 그려지므로 다른 자로 재야 한다** — measure_sub 를 생략하면 measure 로
    재고, 그건 리셋 줄이 게이지 줄과 같은 글꼴일 때만 맞다.

    **budget 은 필 안쪽의 전체 가로 폭이다. 호출자는 로고 폭을 빼지 않는다** — 그 뺄셈은
    이 함수가 소유한다. 로고는 제공자별 개념이고, 제공자가 몇인지·어느 줄에 마크가 붙는지
    아는 곳은 여기뿐이다. 한때 호출자도 같이 빼서 예산이 두 번 깎인 적이 있다: 두 쪽이
    budget 의 의미를 서로 다르게 믿고 있었고, 접힘이 실제로 도는 날에만 드러났을 결함이다.

    로고는 run 이 아니라 **들여쓰기**다. 그래서 각 제공자의 모든 줄이 쓰는 텍스트 예산은
    budget - SUMMARY_LOGO_W 다. 첫 줄에는 마크가 그려지고 접혀서 생긴 줄은 같은 들여쓰기로
    비워 두므로 세로로 정렬된다.

    구간이 없거나 전부 비어 있는 제공자는 결과에 **나타나지 않는다** — 빈 줄도, 로고만
    있는 줄도, 떠 있는 구분자도 남기지 않는다. 사용자 지시: "코덱스가 없으면 클로드만,
    클로드가 없고 코덱스만 있으면 코덱스만".
    """
    out = []
    for provider_id, segments in groups or ():
        usable = [s for s in (segments or ()) if s]
        if not usable:
            continue
        # provider_id 가 None 이면 **어느 제공자의 줄도 아니다** — 전역 상태 줄이다.
        # 마크를 안 그리므로 들여쓰기도 없고, 따라서 예산에서 로고 폭을 빼지 않는다.
        # 로고는 "이 줄은 이 제공자의 수치다"라는 표시인데, 전역 상태는 아무 제공자의
        # 수치도 아니다 — 거기에 Claude 마크가 붙어 있던 것이 사용자가 지적한 결함이다.
        text_budget = budget - (SUMMARY_LOGO_W if provider_id is not None else 0)
        main, sub = roam_summary_runs(usable, t)
        # 리셋 줄이 따로 있는 이유는 **어느 리셋이 어느 게이지의 것인지 짝지어야** 해서다.
        # 게이지가 하나뿐이면 짝지을 것이 없으므로 같은 줄에 붙인다 — 줄 하나가 통째로
        # 사라지고, 필은 펫 위에 있어 세로가 가로보다 비싸다. 조건부 레이아웃이 아니라
        # "모호할 때만 줄을 나눈다"는 한 규칙이고, 그래서 **제공자를 가리지 않는다**
        # (Claude 게이지가 하나뿐일 때도 똑같이 인라인된다 — Codex 특례가 아니다).
        # 인라인일 때는 '리셋' 안내어를 빼고 dim 색과 작은 글꼴로만 구분한다: 그 단어는
        # "이 줄은 리셋들이다"라고 말하는 것인데, 게이지 옆에 붙은 값에는 할 일이 없다.
        if sub and _summary_gauge_count(usable) == 1:
            # 리셋 run 은 "<라벨> <남은시간>" 이다 — 라벨은 여러 게이지를 짝짓기 위한
            # 것이라 게이지가 하나면 같은 줄에 두 번 나오게 된다("주간 73% · 주간 5d 18h").
            # 짝지을 것이 없으니 라벨을 떼고 남은시간만 붙인다.
            label = _summary_only_gauge_label(usable)
            prefix = t("reset_prefix")
            inline = []
            for text, kind in sub:
                if text == prefix:
                    continue
                if label and text.startswith(label + " "):
                    text = text[len(label) + 1:]
                inline.append((text, kind))
            if inline:
                main = list(main) + [(SUMMARY_SEP, "sub")] + inline
            sub = []
        # **접는 데 쓰는 measure 는 그 줄을 그리는 글꼴과 같아야 한다.** 리셋 줄은 9.5pt 로
        # 그려지는데 11pt 로 재면 잰 폭이 실제보다 커서 그만큼 일찍 접힌다(실측: 영어
        # 3게이지 리셋 줄 11pt 255.0 대 9.5pt 220.2 — 34.8pt 가 샌다). 이 규칙이 그리기
        # 쪽에만 있고 접기 쪽에 없던 것이 결함이었다.
        #
        # measure_sub 를 **줄 단위**로 고르는 것이 요점이다. run 종류별 지도로 만들면
        # 안 된다 — 인라인된 리셋은 "sub" run 인데 게이지와 같은 줄에 있어 11pt 로
        # 그려지므로, run 종류로 고르면 그 조각만 9.5pt 로 재어 또 어긋난다. 그리기 쪽의
        # 판정도 줄 단위(all(kind == "sub"))이고, 두 쪽이 같은 규칙을 써야 한다.
        lines = _summary_fold_runs(main, text_budget, measure)
        lines += _summary_fold_runs(sub, text_budget, measure_sub or measure)
        if lines:
            out.append((provider_id, lines))
    return out


def roam_fit_runs(runs, max_w, measure, ellipsis="…"):
    """폭 max_w 안에 들어가는 run 목록. measure(s) 는 s 의 폭 (그 줄의 폰트 하나로 잰다 — 축소 없음).

    다 들어가면 그대로. 아니면 뒤 run 부터 통째로 떼어 내고 마지막에 남은 run 을 roam_fit_text 로 말줄임한다.
    """
    def width(items):
        return sum(measure(text) for text, _kind in items)
    if width(runs) <= max_w:
        return list(runs)
    kept = list(runs)
    while kept:
        head, (text, kind) = kept[:-1], kept[-1]
        room = max_w - width(head)
        fitted = roam_fit_text(text, room, measure, ellipsis) if room > 0 else ""
        if fitted:
            return head + [(fitted, kind)]
        kept = head
        while kept and kept[-1][0] == SUMMARY_SEP:     # 구분자만 남기지 않는다
            kept = kept[:-1]
    return []


def roam_fit_text(text, max_w, measure, ellipsis="…"):
    """폭 max_w 안에 들어가는 문자열. measure(s) 는 s 의 폭.

    들어가면 원문 그대로. 아니면 실제로 측정해 가며 가장 긴 prefix + ellipsis 를 고른다
    (폰트 축소 없음 — 11pt 가독성 유지). ellipsis 하나도 안 들어가면 빈 문자열.
    """
    if measure(text) <= max_w:
        return text
    for n in range(len(text) - 1, -1, -1):
        candidate = text[:n] + ellipsis
        if measure(candidate) <= max_w:
            return candidate
    return ""


# ─────────── 조용한 동행 — 기하: 실제 창은 논리 full 창의 부분 사각형(crop) ───────────
# Roamer 는 '논리 full 창'(크기 W×H, 중심 roamer.pos, 배치 right/bottom)만 안다 — 중심·radius·
# bounds·집 전부 그대로다. 실제 NSWindow 는 그 창의 부분 사각형이고, 부분 사각형은 표시 모드
# 에서만 유도되므로 펫의 전역 좌표(논리 원점 + (px, py))는 모드와 무관하게 같다. 접기·요약·
# 펼침 전환에서 바뀌는 것은 창의 origin/size 뿐이다.
# 필 높이는 **줄 수의 함수**다. 예전에는 SUMMARY_H(한 줄)/SUMMARY_H2(두 줄) 두 경우가
# 전부였고, 그 구조에서는 세 줄이 두 줄 높이 안에 그려져 사용자에게 잘린 것으로 보인다.
# 제공자가 둘이 되고 넘치는 줄이 접히면서 3~5줄이 일상이 됐으므로 두 상수로는 못 버틴다.
SUMMARY_LINE_H = 16       # 줄 하나가 차지하는 높이
# 필 모서리 반지름. **높이에서 떼어냈다.** 예전에는 h/2 였고, 한 줄(h=30)에서는 알약
# 모양이 맞았지만 줄이 늘면 반지름도 같이 커져 네 줄(h=78)에서는 거의 **타원**이 됐다.
# 값은 한 줄 높이의 절반이다: 글자 한 줄의 모서리가 딱 반원이 되는 크기고, 이보다 크면
# 곡선이 둘째 줄을 먹기 시작한다. 그래서 한 줄에서도 네 줄에서도 같은 라운드 사각이다.
SUMMARY_RADIUS = SUMMARY_LINE_H / 2
SUMMARY_PAD_V = 7         # 필 위아래 여백(각각)
SUMMARY_H = SUMMARY_PAD_V * 2 + SUMMARY_LINE_H          # 30 — 한 줄(예전 값과 같다)
SUMMARY_H2 = SUMMARY_PAD_V * 2 + SUMMARY_LINE_H * 2     # 46 — 두 줄(예전 값과 같다)

# 로고가 차지하는 가로 자리(마크 폭 + 글자와의 간격). **run 이 아니다** — run 목록은
# (text, kind) 뿐이고 거기에 이미지를 끼우면 렌더러와 모든 measure 가 그것을 알아야 한다.
# 대신 제공자 블록 전체를 이만큼 들여쓰고, 그 제공자의 **모든 줄**이 budget - 이 값을
# 텍스트 예산으로 쓴다. 접혀서 생긴 이어지는 줄도 같은 들여쓰기라 세로로 정렬된다.
#
# 14 는 본문 11pt 의 대문자 높이보다 조금 큰 값이라 마크가 글자와 같은 무게로 읽힌다
# (24×24 뷰박스를 14pt 정사각으로 래스터화한다). 4 는 마크와 첫 글자 사이 간격이다.
# 로고는 장식이 아니라 폭을 **벌어 주는** 장치이기도 하다: "Codex " 라는 글자 접두사를
# 마크가 대신하므로 그 제공자의 행마다 접두사 글자 폭을 통째로 돌려받는다.
SUMMARY_LOGO_MARK = 14
SUMMARY_LOGO_GAP = 4
SUMMARY_LOGO_W = SUMMARY_LOGO_MARK + SUMMARY_LOGO_GAP

# 로고 에셋은 fonts/ 와 똑같은 세 자리를 지나야 한다 — setup.py 리소스, build_app.sh 의
# build_body() **와** update_installed() 양쪽 복사, verify_release_artifact.py 의 거부.
# 셋 중 하나라도 빠지면 소스 실행은 멀쩡한데 번들에서만 로고가 사라진다. fonts/ 가 정확히
# 그 실패를 한 적이 있다.
SUMMARY_LOGO_DIR = "logos"
SUMMARY_LOGO_FILES = {"claude": "claude.svg", "codex": "openai.svg", "gemini": "gemini.svg"}
# openai.svg 는 fill="currentColor" 라 색을 우리가 정해야 한다 — 안 정하면 검게 칠해져
# 어두운 필 배경에서 사라진다. Claude 마크는 자체 컬러를 갖고 있어 이 비대칭이 생긴다.
# 필 본문 글자색과 같은 값을 준다: 두 마크의 시각적 무게가 맞고, 어느 배경에서도 보인다.
SUMMARY_LOGO_TINT = {"codex": TXT_MAIN}
SUMMARY_MIN_W = 120       # 요약 필 최소 폭. 상한은 상수가 아니라 화면이다(roam_pill_rect)
SUMMARY_EDGE = 4          # 논리 창 가장자리와 필 사이 여백. 폭의 상한도 이 값으로 정해진다 —
                          # 배치와 상한이 같은 숫자를 쓰는 것이 요점이다(한쪽만 바뀌면 필이 잘린다).


# ─────────── 펫의 보이는 영역 — 투명 여백을 뺀, 애니메이션과 무관하게 고정된 사각형 ───────────
# 스프라이트 칸은 달리기·점프 프레임이 들어갈 만큼 넓어서, 가만히 있는 펫 양옆에는 투명 여백이
# 크다(동봉 펫의 idle 은 192 칸 중 좌우 30 안팎). 접기 버튼과 필을 **칸**에 맞추면 버튼은 펫에서
# 멀리 떨어지고 필은 펫 옆으로 치우친다. 그래서 둘은 칸이 아니라 '보이는 영역'에 맞춘다.
#
# 보이는 영역은 **쉬는 자세(idle) 프레임 전부의 합집합**이고 펫을 불러올 때 한 번만 잰다. 지금
# 그리는 프레임에서 재지 않는 이유: 프레임마다 재면 숨쉬기·인사·달리기에 따라 버튼과 필이 같이
# 움직인다. 모든 상태의 합집합을 쓰지 않는 이유: 달리기·점프가 칸을 거의 다 채워서 합집합이 칸
# 전체가 되고, 그러면 아무것도 고쳐지지 않는다. 값은 칸에 대한 비율이라 배율과 무관하다.
PET_ALPHA_MIN = 16          # 이 값 이하의 알파(0~255)는 보이지 않는 것으로 친다(가장자리 번짐)
PET_VISIBLE_SCAN_MAX = 192  # 알파를 잴 때 프레임 한 변의 최대 픽셀 수(더 크면 줄여서 잰다)
FOLD_GAP_MIN = 8            # 접기 버튼과 보이는 펫 사이 간격의 하한·상한(논리 포인트)
FOLD_GAP_MAX = 12
PET_REACH_PAD = 2           # 펫 ∪ 버튼 둘레에 남기는 여백(창 crop 이 넓히는 값과 같다)
_ALPHA_SEEN = {}            # threshold → bytes.translate 표 (보이면 1, 아니면 0)


def alpha_bounds(alpha, w, h, threshold=PET_ALPHA_MIN):
    """알파 바이트(행 우선, 위에서 아래, 픽셀당 1바이트) → 보이는 픽셀의 (x0, y0, x1, y1) (끝 제외).
    보이는 픽셀이 없거나 입력이 맞지 않으면 None."""
    try:
        w, h = int(w), int(h)
        if w <= 0 or h <= 0 or len(alpha) < w * h:
            return None
        table = _ALPHA_SEEN.get(threshold)
        if table is None:
            table = _ALPHA_SEEN[threshold] = bytes(0 if i <= threshold else 1 for i in range(256))
        seen = bytes(alpha[:w * h]).translate(table)
    except (TypeError, ValueError):
        return None
    blank = bytes(w)
    x0 = y0 = None
    x1 = y1 = 0
    for r in range(h):
        row = seen[r * w:(r + 1) * w]
        if row == blank:
            continue
        left = w - len(row.lstrip(b"\0"))
        right = len(row.rstrip(b"\0"))
        if y0 is None:
            y0 = r
        y1 = r + 1
        x0 = left if x0 is None else min(x0, left)
        x1 = max(x1, right)
    return None if y0 is None else (x0, y0, x1, y1)


def pet_visible_box(items):
    """[(bounds 또는 None, w, h), …] → 프레임들의 보이는 영역 합집합을 칸에 대한 비율
    (fx0, fy0, fx1, fy1) 로. 프레임 크기가 서로 달라도 각자 제 크기로 나눈 뒤 합친다(그릴 때 모두
    같은 사각형에 맞춰 그리므로). 보이는 것이 하나도 없으면 None."""
    box = None
    for bounds, w, h in items or ():
        if not bounds or w <= 0 or h <= 0:
            continue
        cur = (max(0.0, bounds[0] / float(w)), max(0.0, bounds[1] / float(h)),
               min(1.0, bounds[2] / float(w)), min(1.0, bounds[3] / float(h)))
        if cur[2] <= cur[0] or cur[3] <= cur[1]:
            continue
        box = cur if box is None else (min(box[0], cur[0]), min(box[1], cur[1]),
                                       max(box[2], cur[2]), max(box[3], cur[3]))
    return box


def pet_visible_rect(box, PW, PH):
    """비율 상자 → 스프라이트 사각형 안의 보이는 영역 (vx, vy, vw, vh), 정수 포인트, 바깥쪽으로 올림.
    box 가 없으면(못 쟀다·전부 투명) 스프라이트 전체다 — 그러면 예전 배치와 같은 기준이 된다."""
    PW, PH = max(1, int(PW)), max(1, int(PH))
    if not box:
        return (0, 0, PW, PH)
    try:
        x0 = min(PW - 1, max(0, int(math.floor(box[0] * PW))))
        y0 = min(PH - 1, max(0, int(math.floor(box[1] * PH))))
        x1 = max(x0 + 1, min(PW, int(math.ceil(box[2] * PW))))
        y1 = max(y0 + 1, min(PH, int(math.ceil(box[3] * PH))))
    except (TypeError, ValueError, OverflowError, IndexError):
        return (0, 0, PW, PH)
    return (x0, y0, x1 - x0, y1 - y0)


def fold_button_gap(scale):
    """접기 버튼과 보이는 펫 사이 간격. 배율을 따라가되 FOLD_GAP_MIN~FOLD_GAP_MAX 안에 머문다."""
    try:
        want = int(round(10.0 * float(scale)))
    except (TypeError, ValueError, OverflowError):
        want = FOLD_GAP_MIN
    return min(FOLD_GAP_MAX, max(FOLD_GAP_MIN, want))


def pet_reach(visible, scale):
    """보이는 영역의 가로 중심에서 '펫 ∪ 접기 버튼'의 끝까지 거리. 버튼은 어느 쪽에도 붙을 수 있어
    좌우가 같다. 화면 안에 남아야 하는 것은 논리 창 전체가 아니라 이 폭이다 — 필은 화면에 맞춰
    옆으로 밀리므로, 펫은 화면 가장자리까지 갈 수 있다."""
    return visible[2] / 2.0 + fold_button_gap(scale) + BTN_R * 2 + PET_REACH_PAD


def roam_sprite_origin(right, bottom, W, PW, pill_h, visible=None):
    """스프라이트 사각형의 원점 (px, py), 논리 창 flipped 좌표.

    visible 이 없으면 예전 그대로다: 펫이 논리 창의 화면 가장자리 쪽 끝에 붙는다.
    visible 이 있으면 **보이는 영역의 가로 중심이 논리 창의 가로 중심**이다 — right 와 무관하므로
    좌우 배치가 바뀌어도 펫은 제자리고, 움직이는 것은 버튼뿐이다."""
    py = pill_h + GAP if bottom else 2
    if visible is None:
        return (W - PW - 6 if right else 6, py)
    return (int(round(W / 2.0 - visible[0] - visible[2] / 2.0)), py)


def roam_pill_rect(mode, right, bottom, W, PW, PH, pill_h, text_w=0, text_h=SUMMARY_H,
                   visible=None, room=None):
    """표시 모드의 필 사각형 (논리 창 flipped 좌표: 좌상단 원점). "folded" 면 None.

    full 과 summary 는 같은 필이다: **글자 폭에 맞춰** 늘어나는 필을 펫 쪽에 정렬해 펫 위/아래에 붙인다.
    높이는 text_h(줄 수의 함수 — pill_h 참조, 띠 높이를 넘지 않음). 펫이 아래쪽이면 띠 안에서 아래
    맞춤(펫에 붙음), 위쪽이면 펫 바로 아래.

    **폭의 상한은 화면이다** — 여기 들어오는 논리 창 W 에서 양쪽 가장자리 여백만 뺀 값이고,
    아래 배치식이 쓰는 그 여백과 같은 값이다(SUMMARY_EDGE). 예전에는 상한이 PILL_W(300)라는
    근거 없는 상수였고, 그게 내용이 잘리던 유일한 원인이었다. 가변폭 필에 임의의 상한을
    씌워 두면 그 상한이 곧 잘림선이 된다. 최소 지원 화면(1366)에서 가장 긴 줄도 이 상한의
    3분의 1을 못 채우므로, 현실에서 이 상한에 닿는 일은 없다.

    하한은 그대로 SUMMARY_MIN_W 다. 짧은 내용에 넓은 필이 붙어 있는 것이 제일 안 유려하다.

    visible(스프라이트 안의 보이는 영역, pet_visible_rect)을 주면 배치가 달라진다: 필의 가로 중심이
    **보이는 영역의 가로 중심**이고, 세로는 스프라이트 칸이 아니라 보이는 영역의 위/아래에 붙는다.
    room=(lo, hi) 는 필이 들어가야 하는 가로 구간(논리 창 좌표; 화면의 좌우 끝에서 SUMMARY_EDGE 를
    뺀 것)이고, 필은 그 안으로 밀린다 — 펫이 화면 가장자리에 있을 때 필만 안쪽으로 온다. room 이
    없으면 논리 창 안이다. 구간이 필보다 좁으면 왼쪽 끝에 맞춘다.
    """
    if mode in (DISPLAY_FULL, DISPLAY_SUMMARY):
        limits = room   # 화면 가로 구간(인자)은 따로 둔다 — 아래에서 room 은 필 폭의 상한이다
        room = max(SUMMARY_MIN_W, W - 2 * SUMMARY_EDGE)
        w = min(room, max(SUMMARY_MIN_W, text_w + 2 * PILL_PAD))
        h = min(pill_h, text_h)
        if visible is None:
            return (W - w - SUMMARY_EDGE if right else SUMMARY_EDGE,
                    pill_h + SUMMARY_EDGE - h if bottom else PH + GAP, w, h)
        vx, vy, vw, vh = visible
        px, py = roam_sprite_origin(right, bottom, W, PW, pill_h, visible)
        lo, hi = limits if limits is not None else (SUMMARY_EDGE, W - SUMMARY_EDGE)
        x = max(lo, min(px + vx + vw / 2.0 - w / 2.0, hi - w))
        # 세로 간격은 예전과 같다(필이 위면 GAP - SUMMARY_EDGE, 아래면 GAP - 2) — 기준만 칸에서
        # 보이는 영역으로 바뀐다. 여백만큼 펫 쪽으로 다가오므로 논리 창의 위아래를 벗어나지 않는다.
        y = (py + vy - (GAP - SUMMARY_EDGE) - h) if bottom else (py + vy + vh + GAP - 2)
        return (x, y, w, h)
    return None


def _roam_union(rects):
    x0 = min(r[0] for r in rects)
    y0 = min(r[1] for r in rects)
    x1 = max(r[0] + r[2] for r in rects)
    y1 = max(r[1] + r[3] for r in rects)
    return (x0, y0, x1 - x0, y1 - y0)


def roam_frame(center, mode, right, bottom, W, H, PW, PH, pill_h, scale, text_w=0, text_h=SUMMARY_H,
               visible=None, room=None):
    """논리 full 창 → 표시 모드에 맞는 실제 창.

    center 는 논리 창 중심(스크린 좌표, y 위). 반환 dict:
      crop   (cx, cy, cw, ch)  논리 창 flipped 좌표의 부분 사각형. folded 는 펫 ∪ 꺾쇠 버튼,
                               full/summary 는 펫 ∪ 버튼 ∪ 요약 필 을 2pt 넓힌 것
      origin (x, y)            실제 창 원점(AppKit, y 위)
      size   (w, h)
      sprite / button / pill   실제 창 flipped 좌표의 사각형. folded 의 pill 은 None
      visible                  실제 창 좌표의 보이는 영역(visible 을 주었을 때만 스프라이트와 다르다)
    불변: origin + sprite 의 전역 위치는 mode 와 무관하게 같다. visible 이 없으면 crop ⊆ (0, 0, W, H).

    visible 을 주면(pet_visible_rect) 펫의 보이는 영역이 기준이다: 그 가로 중심이 논리 창 중심에 오고,
    버튼은 보이는 영역 옆 fold_button_gap(scale) 만큼 떨어진 자리(right 면 왼쪽, 아니면 오른쪽)에
    선다. 보이는 영역은 프레임마다 다시 재지 않는 고정값이라 버튼은 애니메이션 중에도 제자리다.
    필은 room 안으로 밀릴 수 있어(roam_pill_rect) 이때 crop 의 **가로**는 논리 창 밖으로 나갈 수 있다 —
    세로는 여전히 0..H 안이다.
    """
    px, py = roam_sprite_origin(right, bottom, W, PW, pill_h, visible)
    sprite = (px, py, PW, PH)
    if visible is None:
        vis = sprite
        bx = px - BTN_R * 2 - 2 if right else px + PW + 2
        by = py + int(26 * scale)
    else:
        vx, vy, vw, vh = visible
        vis = (px + vx, py + vy, vw, vh)
        gap = fold_button_gap(scale)
        bx = px + vx - gap - BTN_R * 2 if right else px + vx + vw + gap
        # 보이는 영역이 버튼보다 낮은(작고 아래로 붙은) 그림에서도 버튼이 온전히 보이게:
        # 먼저 보이는 영역의 위~(아래 - 지름) 사이로, 그다음 스프라이트 칸 안으로 묶는다.
        top = py + vy
        by = max(top, min(top + int(26 * scale), max(top, top + vh - BTN_R * 2)))
        by = max(py, min(by, py + PH - BTN_R * 2))
    button = (bx, by, BTN_R * 2, BTN_R * 2)
    pill = roam_pill_rect(mode, right, bottom, W, PW, PH, pill_h, text_w, text_h,
                          visible=visible, room=room)
    # 실제 창은 언제나 펫 ∪ 버튼 (∪ 필) 을 2pt 넓힌 부분 사각형이다 — 필이 하나뿐이라 full 도 예외가 아니다.
    parts = [sprite, button] + ([pill] if pill is not None else [])
    ux, uy, uw, uh = _roam_union(parts)
    if visible is None:
        x0 = max(0, ux - 2)
        x1 = min(W, ux + uw + 2)
    else:
        # 정수로 맞춘다: 필의 x 는 소수일 수 있고, 창 원점이 소수면 펫이 모드마다 반 픽셀씩 어긋난다.
        x0 = math.floor(ux - 2)
        x1 = math.ceil(ux + uw + 2)
    y0 = max(0, uy - 2)
    y1 = min(H, uy + uh + 2)
    crop = (x0, y0, x1 - x0, y1 - y0)
    cx, cy, cw, ch = crop
    return {
        "crop": crop,
        "origin": (center[0] - W / 2 + cx, center[1] + H / 2 - cy - ch),
        "size": (cw, ch),
        "sprite": (px - cx, py - cy, PW, PH),
        "button": (bx - cx, by - cy, BTN_R * 2, BTN_R * 2),
        "pill": None if pill is None else (pill[0] - cx, pill[1] - cy, pill[2], pill[3]),
        "visible": (vis[0] - cx, vis[1] - cy, vis[2], vis[3]),
    }


def roam_logical_center(origin, size, crop, env):
    """실제 창(origin, size) 과 crop, 논리 크기 env=(W, H) → 논리 창 중심. crop 이 None 이면 창 중심."""
    if crop is None:
        return (origin[0] + size[0] / 2, origin[1] + size[1] / 2)
    cx, cy, cw, ch = crop
    W, H = env
    return (origin[0] - cx + W / 2, origin[1] - (H - cy - ch) + H / 2)


# ─────────────────────── GUI (macOS 네이티브 AppKit) ───────────────────────
# 행동 원칙:
#   · 평소엔 첫 프레임으로 "정지". 25초에 한 번만 숨쉬기
#   · 마우스가 가까이 오면 인사 (쿨다운 30초)
#   · 잡고 끌면 끄는 방향으로 달리기, 더블클릭 점프
#   · 토큰 소비 급증: 경고색 펄스 + 패닉 표정 + 게이지 ▲급증
#   · 스크롤 = 크기 조절 / 우클릭 = 메뉴(설정·접기·종료)

def run_gui():
    import math
    import time as _time
    try:
        from AppKit import (
            NSApplication, NSWindow, NSPanel, NSView, NSColor, NSImage, NSFont,
            NSBezierPath, NSMakeRect, NSMakePoint, NSMakeSize,
            NSScreen, NSTimer, NSEvent, NSWorkspace,
            NSMenu, NSMenuItem, NSTextField, NSSecureTextField, NSPopUpButton, NSSegmentedControl,
            NSAlert,
            NSButton, NSWindowStyleMaskBorderless, NSWindowStyleMaskTitled,
            NSWindowStyleMaskClosable, NSBackingStoreBuffered,
            NSFontAttributeName, NSForegroundColorAttributeName,
            NSCompositingOperationSourceOver, NSCompositingOperationSourceAtop,
            NSZeroRect, NSRectFillUsingOperation,
        )
        from Foundation import NSObject, NSAttributedString
        from PyObjCTools import AppHelper
    except ImportError:
        print("macOS 네이티브 렌더링에 pyobjc가 필요합니다. 설치:", file=sys.stderr)
        print("  pip3 install pyobjc-framework-Cocoa", file=sys.stderr)
        sys.exit(1)

    # 옛 launchd job 정리는 시작할 때 한 번, 데몬 스레드에서 — launchctl 을 기다리는 일이
    # 화면이 뜨는 것을 막지 않게(clear_stale_launchd_jobs 참조).
    threading.Thread(target=clear_stale_launchd_jobs, daemon=True).start()

    def hexcolor(h, a=1.0):
        h = h.lstrip("#")
        r, g_, b = (int(h[i:i+2], 16) / 255 for i in (0, 2, 4))
        return NSColor.colorWithCalibratedRed_green_blue_alpha_(r, g_, b, a)

    C_PILL = hexcolor(PILL_BG, 0.96)
    C_MAIN = hexcolor(TXT_MAIN)
    C_SUB = hexcolor(TXT_SUB)
    C_BTNL = hexcolor("#2E2E33")

    def mono(size, bold=False):
        return NSFont.monospacedSystemFontOfSize_weight_(size, 0.4 if bold else 0.0)

    def register_bundled_font():
        """내장 Pretendard 를 이 프로세스에 등록한다(소스 실행용; 번들에선 plist 가 이미 했다 → 중복 등록
        오류는 무시). 등록 뒤 fontWithName 이 None 이면 내장 실패 — 호출자가 모노 글꼴로 내려간다."""
        path = bundled_font_path()
        if not path:
            return None
        try:
            from CoreText import CTFontManagerRegisterFontsForURL, kCTFontManagerScopeProcess
            from Foundation import NSURL
            CTFontManagerRegisterFontsForURL(NSURL.fileURLWithPath_(path),
                                             kCTFontManagerScopeProcess, None)
        except Exception:
            pass
        return NSFont.fontWithName_size_(SUMMARY_FONT_NAME, 11)

    def summary_font(size):
        f = NSFont.fontWithName_size_(SUMMARY_FONT_NAME, size) if _summary_font_ok["ok"] else None
        return f if f is not None else mono(size, True)

    _summary_font_ok = {"ok": register_bundled_font() is not None}
    _dbg("summary font:", SUMMARY_FONT_NAME if _summary_font_ok["ok"] else "fallback mono")

    F_SUMMARY = {NSFontAttributeName: summary_font(11),    # 요약 필 한 줄 — 유일한 필 글꼴 (Pretendard SemiBold)
                 NSForegroundColorAttributeName: C_MAIN}
    # 구간별 글자색(SUMMARY_COLORS)을 입힌 요약 글꼴. kind 가 표에 없으면 기본 글자색.
    F_SUMMARY_BY_KIND = {kind: {NSFontAttributeName: summary_font(11),
                                NSForegroundColorAttributeName: hexcolor(color)}
                         for kind, color in SUMMARY_COLORS.items()}
    # 인라인된 리셋은 **색만** dim 이고 글꼴은 그 줄과 같은 11pt 다. 한 줄 안에서 크기를
    # 섞으면 줄이 들쭉날쭉해 보이고, 인라인의 목적은 줄을 줄여 정돈하는 것이라 그게 목적을
    # 거스른다. 크기로 위계를 주는 것은 리셋이 **자기 줄**을 가질 때다(F_SUMMARY_SUB_BY_KIND).
    # (_draw_runs 는 run 마다 kind 로 글꼴을 고르므로 섞는 것도 가능했다 — 계약 문제가
    #  아니라 보기의 문제라서 안 섞는다.)
    F_SUMMARY_SUB = {NSFontAttributeName: summary_font(9.5),   # 둘째 줄(리셋 시각)
                     NSForegroundColorAttributeName: hexcolor(SUMMARY_COLORS["sub"])}
    F_SUMMARY_SUB_BY_KIND = {kind: {NSFontAttributeName: summary_font(9.5),
                                    NSForegroundColorAttributeName: hexcolor(color)}
                             for kind, color in SUMMARY_COLORS.items()}

    def astr(s, attrs):
        return NSAttributedString.alloc().initWithString_attributes_(s, attrs)

    # ── 펫 프레임 로더 ──
    # 두 가지 포맷 지원:
    #  (신형) 폴더에 pet.json + spritesheet.webp — 유저가 넣는 펫
    #  (구형) 폴더 아래 상태별 하위폴더(idle/, running/ …)에 PNG — 내장 고양이
    def _sheet_pixels(sheet):
        rep = sheet.representations()
        if rep:
            return int(rep[0].pixelsWide()), int(rep[0].pixelsHigh())
        s = sheet.size()
        return int(s.width), int(s.height)

    def _slice_sheet(sheet, fw, fh, cols, sheet_h, indices):
        out = []
        for i in indices:
            col, row = i % cols, i // cols
            x = col * fw
            y = sheet_h - (row + 1) * fh      # 좌상단 기준 → NSImage 좌하단 기준
            sub = NSImage.alloc().initWithSize_(NSMakeSize(fw, fh))
            sub.lockFocus()
            sheet.drawInRect_fromRect_operation_fraction_(
                NSMakeRect(0, 0, fw, fh), NSMakeRect(x, y, fw, fh),
                NSCompositingOperationSourceOver, 1.0)
            sub.unlockFocus()
            out.append(sub)
        return out

    def _load_sheet_pet(pet_dir, meta):
        """pet.json + spritesheet.webp (고정 v2 격자 규약) → 상태별 프레임."""
        sp = _pet_sheet_path(pet_dir, meta)
        if sp is None:
            return None
        sheet = NSImage.alloc().initWithContentsOfFile_(sp)
        if sheet is None:
            return None
        sheet_w, sheet_h = _sheet_pixels(sheet)
        sheet.setSize_(NSMakeSize(sheet_w, sheet_h))
        cols, rows = PET_SHEET_COLS, PET_SHEET_ROWS
        fw, fh = sheet_w // cols, sheet_h // rows
        if fw <= 0 or fh <= 0:
            return None
        out = {}
        for st, (row, count) in _pet_layout(meta).items():
            idxs = [row * cols + c for c in range(count)]
            imgs = _slice_sheet(sheet, fw, fh, cols, sheet_h, idxs)
            if imgs:
                out[st] = imgs
        return out or None

    def _load_folder_pet(pet_dir):
        out = {}
        for st in os.listdir(pet_dir):
            sd = os.path.join(pet_dir, st)
            if not os.path.isdir(sd):
                continue
            imgs = [NSImage.alloc().initWithContentsOfFile_(p)
                    for p in sorted(glob.glob(os.path.join(sd, "*.png")))]
            imgs = [i for i in imgs if i]
            if imgs:
                out[st] = imgs
        return out or None

    def load_pet_frames(pet_dir):
        """펫 폴더 → 상태별 프레임 dict. idle 없으면 None."""
        meta = _read_pet_json(pet_dir)
        frames_ = (_load_sheet_pet(pet_dir, meta) if meta is not None
                   else _load_folder_pet(pet_dir))
        if not frames_ or not frames_.get("idle"):
            return None
        for need in _PET_FALLBACK_STATES:
            frames_.setdefault(need, frames_["idle"])
        return frames_

    # ── 펫의 보이는 영역(투명 여백 제외) — 불러온 프레임의 알파에서 한 번 잰다 ──
    def _frame_alpha(img):
        """NSImage 한 장 → (알파 바이트, w, h). 위에서 아래로, 픽셀당 1바이트. 못 재면 None.
        우리가 만든 8비트 RGBA 비트맵에 그려서 읽는다 — 원본의 픽셀 형식에 기대지 않는다."""
        reps = img.representations()
        if reps:
            w, h = int(reps[0].pixelsWide()), int(reps[0].pixelsHigh())
        else:
            w = h = 0
        if w <= 0 or h <= 0:
            size = img.size()
            w, h = int(size.width), int(size.height)
        if w <= 0 or h <= 0:
            return None
        big = max(w, h)
        if big > PET_VISIBLE_SCAN_MAX:
            w = max(1, int(round(w * PET_VISIBLE_SCAN_MAX / float(big))))
            h = max(1, int(round(h * PET_VISIBLE_SCAN_MAX / float(big))))
        from AppKit import NSBitmapImageRep, NSGraphicsContext, NSCompositingOperationCopy
        bmp = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
            None, w, h, 8, 4, True, False, "NSDeviceRGBColorSpace", w * 4, 32)
        if bmp is None:
            return None
        ctx = NSGraphicsContext.graphicsContextWithBitmapImageRep_(bmp)
        if ctx is None:
            return None
        NSGraphicsContext.saveGraphicsState()
        try:
            NSGraphicsContext.setCurrentContext_(ctx)
            img.drawInRect_fromRect_operation_fraction_(
                NSMakeRect(0, 0, w, h), NSZeroRect, NSCompositingOperationCopy, 1.0)
        finally:
            NSGraphicsContext.restoreGraphicsState()
        raw = bytes(bmp.bitmapData()[:w * h * 4])
        if len(raw) < w * h * 4:
            return None
        return raw[3::4], w, h

    def pet_frames_visible_box(frames_):
        """상태별 프레임 dict → 보이는 영역의 비율 상자(pet_visible_box) 또는 None.

        쉬는 자세(idle)의 프레임 전부를 합친다. idle 이 전부 투명하면 나머지 상태 전부로 물러나고,
        그래도 없거나 재는 중에 무엇이든 실패하면 None — 그러면 스프라이트 칸 전체가 기준이 된다
        (pet_visible_rect). 펫 하나가 이상하다고 앱이 뜨지 못하면 안 된다."""
        try:
            def measure(images):
                items, done = [], set()
                for img in images:
                    if id(img) in done:        # 없는 상태는 idle 프레임을 같이 쓴다 — 한 번만 잰다
                        continue
                    done.add(id(img))
                    got = _frame_alpha(img)
                    if got is not None:
                        items.append((alpha_bounds(*got), got[1], got[2]))
                return pet_visible_box(items)
            box = measure(frames_.get("idle") or ())
            if box is None:
                box = measure([img for seq in frames_.values() for img in seq])
            return box
        except Exception as exc:
            _dbg("pet visible box: failed", type(exc).__name__)
            return None

    # ── 스프라이트 로드 (설정에 저장된 펫, 없으면 내장 고양이) ──
    cfg = load_config()
    # 첫 실행 화면(TOK-49)을 띄울지 — 무엇이든 설정 파일을 만들기 **전에** 한 번 판단한다.
    first_run_pending = first_run_due(cfg, config_file_exists())
    # 동봉 펫 자산을 홈(~/.claude_pet)에 없는 것만 채운다 — 반드시 첫 discover_pets()
    # 전에. (여기서 처음 채워진 펫이 이 실행부터 바로 메뉴에 보이도록)
    _log_seed_report(seed_bundled_pet_assets())
    pet_list = discover_pets()
    if not pet_list:
        print(f"스프라이트를 찾지 못했습니다: {PET_DIR}", file=sys.stderr)
        sys.exit(1)
    sel = next((p for p in pet_list if p["id"] == cfg.get("pet")), None)
    frames = load_pet_frames(sel["dir"]) if sel else None
    if frames is None:                       # 저장된 펫이 사라졌거나 깨졌으면 기본으로
        sel = pet_list[0]
        frames = load_pet_frames(sel["dir"])
    if frames is None:
        print(f"스프라이트를 찾지 못했습니다: {sel['dir']}", file=sys.stderr)
        sys.exit(1)

    sz = frames["idle"][0].size()
    PW0 = int(sz.width // PET_SCALE_DOWN)
    PH0 = int(sz.height // PET_SCALE_DOWN)

    apply_config(cfg)
    g = {"scale": max(0.3, min(2.0, float(cfg.get("scale", 0.5))))}  # 기본 0.5×
    # 펫의 보이는 영역(칸에 대한 비율). 펫을 불러올 때만 잰다 — set_pet 이 다시 잰다. None = 칸 전체.
    g["vis_box"] = pet_frames_visible_box(frames)

    def pill_band():
        """논리 창이 요약 필에 내어 주는 띠 높이 — **지금 그려질 줄 수** 기준.

        예전에는 geom()·pillRect()·petOrigin()·roam_apply_display() 가 전부 인자 없는
        높이 함수를 불렀고, 그건 언제나 두 줄 높이였다. 제공자가 둘이 되고 접힘이 생기면서
        3줄 이상이 일상이 됐고, 그 상태로는 세 줄이 두 줄 높이 안에 그려져 **폭을 고쳐
        놓고 높이로 똑같이 잘려 보이는** 상태가 된다. 줄 수는 어댑터가 state 에 남긴다.
        """
        # **`g` 에서 읽는다, `state` 가 아니다.** geom() 이 이 함수를 부르고, geom() 은
        # `state` 가 만들어지기 **전에** 첫 창 크기를 정하려고 불린다. 클로저가 이름은
        # 잡지만 그 시점에 바인딩이 없어서 NameError 로 앱이 첫 줄에서 죽었다.
        # `g` 는 geom() 보다 위에서 만들어지고 이미 scale·pill_w 를 담고 있는 기하 딕셔너리다.
        return pill_h(g.get("lines") or 2)

    def geom():
        """(펫 폭, 펫 높이, 논리 창 W, 논리 창 H).

        **W 는 필이 지금 필요로 하는 폭을 따라간다.** 예전에는 `PILL_W + 8` 로 고정이었고,
        그래서 상한을 "화면"으로 바꿔도 아무것도 안 넓어졌다 — roam_pill_rect 가 받는 W 가
        언제나 308 이었기 때문이다. 상한이 사라진 게 아니라 한 층 위로 올라가 있었다.

        g["pill_w"] 는 어댑터가 재서 넣는다(roam_summary_text). 아직 아무 글자도 안 잰
        첫 프레임에는 없으므로 PILL_W 가 그 자리를 메운다 — 이 상수가 남아 있는 유일한
        이유다. '최대 너비'가 아니라 '측정 전 출발점'이다.
        """
        pw = int(PW0 * g["scale"])
        ph = int(PH0 * g["scale"])
        want = int(g.get("pill_w") or PILL_W)
        # 세 번째 항은 roam_pill_rect 의 필 폭 하한(SUMMARY_MIN_W)이 들어갈 자리다. 이게 없으면
        # 펫이 작고(배율 0.3) 내용이 짧을 때 W 가 그보다 좁아지고, 120pt 로 그려지는 필이
        # 창 crop 밖으로 나가 테두리나 글자가 잘린다(`조회 중…` 은 W=99 에서 12pt 가 잘렸다).
        w = max(pw + BTN_R * 2 + 16, want + 2 * SUMMARY_EDGE,
                SUMMARY_MIN_W + 2 * SUMMARY_EDGE)
        h = ph + GAP + pill_band() + 4
        return pw, ph, w, h

    PW, PH, W, H = geom()

    state = {"stats": None, "cost": None, "cost_month": None, "oauth": None,
             # codex: Codex(OpenAI) 사용량 행 또는 None. None 이면 구간 자체를 안 붙인다 —
             # Codex 를 안 쓰는 사용자에게 0% 행을 보여 주지 않기 위해서다.
             "codex": None,
             # gemini: Gemini(agy) 사용량 행 또는 None — Codex 와 같은 규칙. 주 새로고침과 따로
             # start_gemini_refresh 가 자기 스레드에서 채운다.
             "gemini": None,
             # api_error / api_stale: 마지막 비용 조회가 어떻게 실패했는가(새로고침 워커가
             # api_error_kind 로 갈라 세운다). 비어 있는 숫자를 'loading' 이라 부를지,
             # '키가 거부됨' 이라 부를지, '일시적으로 못 가져옴' 이라 부를지를 가른다.
             "api_error": False, "api_stale": False,
             # credit_text: 크레딧 행에 %대신 찍을 금액 문자열(새로고침 워커가 만든다).
             # 어댑터가 모듈 전역을 새로 참조하지 않도록 state 로 받는다.
             "credit_text": None,
             "frame": 0, "mood": "idle", "override": None, "show_panel": True,
             "elapsed": 0.0, "resting": False, "rest_elapsed": 0.0,
             "last_mood": "idle", "dragging": False, "greet_cool": 0.0,
             "hover": False, "update": None,
             # 조용한 동행(Roamer) 어댑터의 키 — roam_tick() 참조.
             #   roam_layout: 자동 이동이 고정해 둔 (petOnRight, petOnBottom). 수동 드래그가 푼다.
             #   roam_anim:   우리가 켠 override 이름(남의 인사·점프와 구분).
             #   roam_hold:   메뉴 등 상호작용이 있었다는 한 번짜리 표시 → 다음 tick 정지.
             #   roam_release: mouseUp_ 이 부르는 훅(moved) — 창 없는 시험에선 없다.
             "roam_layout": None, "roam_anim": None, "roam_hold": False,
             "menu_open": False, "reduce_motion": False, "roam_release": None,
             # 표시(접기/요약/전체) 계층 — roam_apply_display() 참조. 없으면 실제 창 = 논리 창.
             #   roam_display: RoamDisplay. roam_env: 논리 full 창 (W, H). roam_crop: 실제 창이
             #   논리 창에서 잘려 나온 부분 사각형. roam_rects: roam_frame() 결과(실제 창 좌표).
             #   roam_mode: 마지막으로 적용한 표시 모드. roam_toggle/roam_interrupt: 훅.
             "roam_display": None, "roam_env": None, "roam_crop": None,
             "roam_rects": None, "roam_mode": None,
             "roam_toggle": None, "roam_interrupt": None,
             # 로그인 시 자동 실행: rightMouseDown_ 이 부르는 훅 → "on"|"off"|"approval"|
             # "unavailable". 메뉴를 열 때마다 OS 등록 상태를 다시 읽는다(설정 파일 아님).
             # 창 없는 시험(직접 만든 state)에선 없다 → 항목이 '사용 불가' 로 비활성.
             "autostart_read": lambda: autostart_read_state(*autostart_current()),
             # 구독 모드인데 Claude Code 데이터가 전혀 없을 때: None|'install'|'login'.
             # refresh 워커가 매 주기 갱신한다(아래 compute_onboard_state).
             "onboard": None,
             # Codex 를 필에 보이는데 토큰이 없을 때: None|'install'|'login'
             # (compute_codex_onboard_state). 우클릭 메뉴가 읽는다.
             "codex_onboard": None,
             # Gemini 를 필에 보이는데 agy 에 로그인이 안 돼 있을 때: None|'login'
             # (compute_gemini_onboard_state — start_gemini_refresh 가 맞춘다). 우클릭 메뉴가 읽는다.
             "gemini_onboard": None,
             # Codex API 모드의 오늘·이달 비용과 마지막 조회 실패 종류(키 거부/일시 실패).
             "codex_cost": None, "codex_cost_month": None,
             "codex_api_error": False, "codex_api_stale": False,
             # 토큰 자동 갱신·복구 상태(recovery_tick). 재시작하면 새로 만들어지므로
             # 포기한 사이클도 다음 실행에서 한 번 더 시도한다.
             "recovery": new_recovery_state(),
             # 지금 필에 떠 있는 상태 키(roam_summary 의 ("status", key)) 또는 None.
             # summary_click 훅이 summary_click_action 에 넘긴다.
             "summary_status": None,
             # 요약 필 폭 훅 — roam_summary_text 가 부른다(text_w) → 접힘 예산.
             # 없으면 접지 않는다(창 없는 시험). run_gui 가 _pill_budget_for 를 꽂는다.
             "pill_budget": None,
             # 요약 필 클릭 훅 — mouseUp_ 이 부른다(view, loc, click_count, moved).
             # roam_release 와 같은 이유로 훅이다: 창 없는 시험의 state 에는 없어야 한다.
             "summary_click": None,
             # 새로고침 워커(백그라운드 스레드)가 stats/oauth를 갱신한 뒤 세우는 플래그.
             # AppKit 뷰를 워커에서 직접 건드리면 안 되므로, 메인 스레드인 tick_이
             # 이 플래그를 보고 다시 그린다(TICK=0.05초 → 최대 50ms 지연).
             "repaint": False,
             # 새로고침 세대 번호(begin_refresh_generation/commit_refresh_result).
             "refresh_generation": 0}
    # 다른 제공자(Codex) 요약 구간 훅 — roam_summary_text 가 부른다. summary_click 과 같은
    # 이유로 훅이고, state 를 손으로 만드는 시험에는 이 키가 없다. 표시 설정·게이지 선택·
    # API 모드·Codex 자신의 급증은 여기서 반영한다(codex_summary_segment). 보일 게 없으면
    # None 을 돌려주고, 그러면 구간이 붙지 않는다.
    state["codex_summary"] = lambda: codex_summary_segment(
        RUNTIME, state.get("codex"), provider_spiking(state.get("stats"), "codex"),
        state.get("codex_cost"), state.get("codex_cost_month"),
        bool(state.get("codex_api_error")), bool(state.get("codex_api_stale")),
        auth_error=bool(CODEX_STATUS.get("auth_error")))
    # Gemini 구간 훅 — Codex 의 짝. 급증 감지가 없으므로 provider_spiking 을 넘기지 않는다.
    # GEMINI_BUCKETS(버킷의 창과 Gemini 묶음 소속)가 게이지와 라벨을 고른다. 행이 없으면 구간도 없다 —
    # 로그인 안 됨(GEMINI_STATUS)은 필이 아니라 우클릭 메뉴(state["gemini_onboard"])가 알린다.
    state["gemini_summary"] = lambda: gemini_summary_segment(
        RUNTIME, state.get("gemini"), auth_error=bool(GEMINI_STATUS.get("auth_error")),
        last_error=GEMINI_STATUS.get("last_error"), buckets=GEMINI_BUCKETS)
    # 펫의 보이는 영역 훅 — 접기 버튼·필·화면 경계가 스프라이트 칸이 아니라 이것을 기준으로 삼는다.
    # 훅인 이유는 위와 같다: state 를 손으로 만드는 시험에는 이 키들이 없고, 그때는 예전 배치 그대로다.
    #   pet_visible:   스프라이트 안의 보이는 영역 (vx, vy, vw, vh) — 지금 배율의 PW×PH 기준.
    #   pet_reach:     보이는 영역 중심에서 '펫 ∪ 버튼' 끝까지의 가로 거리(화면 안에 남길 폭).
    #   pill_room:     필이 들어가야 하는 가로 구간(논리 창 좌표) — 화면 끝에서 필이 안쪽으로 밀린다.
    #   roam_fallback: 표시 계층이 아직 안 돈 틱의 사각형들(논리 창 = 실제 창).
    #   roam_save_x:   저장할 x 를 '시작할 때의 논리 창 폭' 기준으로 바꾼다(_save_origin_x).
    state["pet_visible"] = lambda: pet_visible_rect(g.get("vis_box"), PW, PH)
    state["pet_reach"] = lambda: pet_reach(pet_visible_rect(g.get("vis_box"), PW, PH), g["scale"])
    state["pill_room"] = lambda: _pill_room()
    state["roam_fallback"] = lambda: roam_layout_fallback()
    state["roam_save_x"] = lambda lx: _save_origin_x(lx)
    sticky = {"on": False}
    ui = {}   # 설정 창 위젯 참조 (GC 방지)
    def _run_update_check():
        """새 버전 확인 1회. 쿨다운을 확인 '전에' 찍지 않게 되면서, 확인이 도는
        동안 다음 새로고침이 같은 확인을 또 시작할 수 있다 → 한 번에 하나만."""
        if _upd_cache.get("busy"):
            return None                          # 이미 확인 중 — 호출자가 '바쁨' 으로 읽는다
        _upd_cache["busy"] = True
        try:
            return poll_github_update(state)     # 'update' | 'current' | 'failed'
        finally:
            _upd_cache["busy"] = False

    TICK = 0.05
    NEAR_PX = 100
    GREET_COOLDOWN = 30.0

    def set_override(name, sticky_flag=False):
        if name != "jumping":
            state["jump_more"] = 0       # 다른 동작이 끼어들면 남은 리셋 점프는 버린다
        if state["override"] != name:
            state["frame"] = 0
            state["elapsed"] = 0.0
            state["resting"] = False
        state["override"] = name
        sticky["on"] = sticky_flag

    def clear_sticky():
        if sticky["on"]:
            sticky["on"] = False
            state["override"] = None
            state["frame"] = 0

    def spike_info(stats):
        """지금 보이는 제공자 중 하나라도 로그 급증이면 (색, 이름), 아니면 None.

        API 모드는 제공자별이다(provider_spiking). 필에 안 보이는 제공자의 급증은 펫을
        흔들지 않는다 — ▲ 가 붙을 줄이 화면에 없으니 이유를 알 수 없는 경보가 된다.
        """
        if not stats:
            return None
        sp = stats.get("spikes") or {}
        if provider_shown(RUNTIME, "claude") and provider_spiking(stats, "claude"):
            if sp.get("session"):
                return ("#FF453A", t("session"))
            if sp.get("opus"):
                return ("#BF5AF2", str(stats.get("model_kw") or "opus").capitalize())
            return ("#FF9F0A", t("weekly"))
        if provider_shown(RUNTIME, "codex") and provider_spiking(stats, "codex"):
            return ("#FF453A", "Codex")
        return None

    def current_mood():
        if state["override"]:
            return state["override"]
        stats = state["stats"]
        if stats and spike_info(stats):
            return "failed"
        # 서버 %가 기준이다(Claude·Codex 중 보이는 쪽). 서버 행이 없으면 idle —
        # 로그에서 기분을 만들지 않는다(사양 §1).
        # 제공자별로 따로 넘긴다 — 각자 자기 게이지 선택으로 걸러진다(mood_for).
        return mood_for(None, state["oauth"], codex_rows=state.get("codex"),
                        gemini_rows=state.get("gemini"))

    # ── 필 그리기 헬퍼 (클래스 밖: PyObjC 셀렉터 변환 회피) ──
    class PetView(NSView):
        def isFlipped(self):
            return True

        def acceptsFirstMouse_(self, event):
            return True

        def petOnRight(self):
            """펫이 화면 오른쪽 절반에 있으면 True → 필이 왼쪽으로 붙음.

            자동 이동 중에는 출발 때 고정한 값을 쓴다 — 창이 중앙선을 넘는 순간 펫이
            창 안에서 튀지 않게. 수동 드래그가 끝날 때만 다시 계산한다.
            """
            frozen = state.get("roam_layout")
            if frozen is not None:
                return frozen[0]
            w = self.window()
            scr = (w.screen() if w else None) or NSScreen.mainScreen()
            vf = scr.frame()
            # 실제 창은 접혀 있을 수 있으므로 실제 origin + 논리 W/2 를 섞지 않고 논리 중심으로 판정
            cx = window_center()[0] if w else vf.origin.x + W / 2
            return cx >= (vf.origin.x + vf.size.width / 2)

        def petOnBottom(self):
            """펫이 화면 아래쪽 절반에 있으면 True → 필이 위로 붙음. (고정 규칙은 petOnRight 와 같다)"""
            frozen = state.get("roam_layout")
            if frozen is not None:
                return frozen[1]
            w = self.window()
            scr = (w.screen() if w else None) or NSScreen.mainScreen()
            vf = scr.frame()
            cy = window_center()[1] if w else vf.origin.y + H / 2
            return cy < (vf.origin.y + vf.size.height / 2)

        # 아래 네 위치는 **실제 창** flipped 좌표다. 표시 계층이 crop 을 적용해 두었으면
        # (state["roam_rects"]) 그 값을 쓰고, 없으면 실제 창 = 논리 창이라 기존 계산과 같다.
        # drawRect_·mouseUp_ 버튼 판정·인사 pet_center 가 모두 여기를 거치므로 자동으로 맞는다.
        def pillRect(self):
            """요약 필 사각형(실제 창 flipped 좌표). 표시 계층이 아직 안 돌았으면 논리 창 = 실제 창이라
            같은 규칙(roam_pill_rect)으로 지금 글자 폭에 맞춰 계산한다. folded 면 None."""
            rects = state.get("roam_rects")
            if rects:
                return rects.get("pill")
            fallback = state.get("roam_fallback")
            if fallback is not None:
                return fallback()["pill"]
            _blocks, text_w, text_h = roam_summary_text()
            return roam_pill_rect(roam_mode_now(), self.petOnRight(), self.petOnBottom(),
                                  W, PW, PH, pill_band(), text_w, text_h)

        def petOrigin(self):
            rects = state.get("roam_rects")
            if rects:
                return (rects["sprite"][0], rects["sprite"][1])
            fallback = state.get("roam_fallback")
            if fallback is not None:
                return tuple(fallback()["sprite"][:2])
            py = pill_band() + GAP if self.petOnBottom() else 2
            # 버튼이 안쪽에 붙으므로 펫은 창 가장자리에 밀착
            if self.petOnRight():
                return (W - PW - 6, py)   # 펫 오른쪽 끝, 버튼은 왼쪽 안쪽
            return (6, py)                # 펫 왼쪽 끝, 버튼은 오른쪽 안쪽

        def btnOrigin(self):
            rects = state.get("roam_rects")
            if rects:
                return (rects["button"][0], rects["button"][1])
            fallback = state.get("roam_fallback")
            if fallback is not None:
                return tuple(fallback()["button"][:2])
            px, py = self.petOrigin()
            by = py + int(26 * g["scale"])
            if self.petOnRight():
                return (px - BTN_R * 2 - 2, by)      # 펫 오른쪽 → 버튼 왼쪽
            return (px + PW + 2, by)                 # 펫 왼쪽 → 버튼 오른쪽

        def petVisibleRect(self):
            """펫의 보이는 영역(투명 여백 제외), 실제 창 flipped 좌표. 프레임마다 재지 않는 고정값이라
            애니메이션 중에도 같다. 잰 것이 없으면 스프라이트 사각형 전체다.
            (이름이 visibleRect 가 아닌 이유: 그건 NSView 자신의 메서드다.)"""
            rects = state.get("roam_rects")
            if rects and rects.get("visible"):
                return tuple(rects["visible"])
            fallback = state.get("roam_fallback")
            if fallback is not None:
                return tuple(fallback()["visible"])
            px, py = self.petOrigin()
            return (px, py, PW, PH)

        def drawRect_(self, rect):
            stats = state["stats"]
            mood = state["mood"]
            seq = frames.get(mood, frames["idle"])
            fr = 0 if state["resting"] else state["frame"] % len(seq)
            img = seq[fr]

            # ── 요약 필 (펫 위치 기준 상하 플립 + 좌우 정렬) ──
            # 무엇을 그릴지는 사용자의 접기 선택이 아니라 표시 계층이 유도한 모드가 정한다:
            # 걷는 동안 접힘, 그 밖엔(평소 선택이 펼침이거나 도착 래치) 한 줄 요약 필.
            if roam_mode_now() in (DISPLAY_FULL, DISPLAY_SUMMARY):
                draw_summary_pill()

            # ── 펫 ──
            px, py = self.petOrigin()
            pet_rect = NSMakeRect(px, py, PW, PH)
            img.drawInRect_fromRect_operation_fraction_respectFlipped_hints_(
                pet_rect, NSZeroRect,
                NSCompositingOperationSourceOver, 1.0, True, None)

            spk = spike_info(stats)
            if spk:
                pulse = 0.22 + 0.18 * (0.5 + 0.5 * math.sin(_time.time() * 5))
                hexcolor(spk[0], pulse).set()
                NSRectFillUsingOperation(pet_rect,
                                         NSCompositingOperationSourceAtop)

            # ── 접기 버튼 (마우스 오버 시에만 표시) ──
            if state["hover"]:
                bx, by = self.btnOrigin()
                C_PILL.set()
                NSBezierPath.bezierPathWithOvalInRect_(
                    NSMakeRect(bx, by, BTN_R * 2, BTN_R * 2)).fill()
                C_BTNL.set()
                ring = NSBezierPath.bezierPathWithOvalInRect_(
                    NSMakeRect(bx, by, BTN_R * 2, BTN_R * 2))
                ring.setLineWidth_(1)
                ring.stroke()
                # 꺾쇠: 필이 열리는/닫히는 방향을 가리키도록 직접 그림
                pill_below = not self.petOnBottom()   # 필이 펫 아래에 붙는 배치
                # 열려 있으면(평소 선택이든 도착 래치든) '접는' 방향(필 반대쪽), 닫혀 있으면 '펼치는' 방향(필 쪽).
                is_open = roam_mode_now() in (DISPLAY_FULL, DISPLAY_SUMMARY)
                point_down = (pill_below and not is_open) or \
                             (not pill_below and is_open)
                cx, cy = bx + BTN_R, by + BTN_R
                wdt, hgt = 5.5, 3.0
                chev = NSBezierPath.bezierPath()
                chev.setLineWidth_(2.0)
                chev.setLineCapStyle_(1)   # round
                chev.setLineJoinStyle_(1)  # round
                if point_down:  # flipped 좌표: 아래 = y 증가
                    chev.moveToPoint_(NSMakePoint(cx - wdt, cy - hgt / 2))
                    chev.lineToPoint_(NSMakePoint(cx, cy + hgt))
                    chev.lineToPoint_(NSMakePoint(cx + wdt, cy - hgt / 2))
                else:
                    chev.moveToPoint_(NSMakePoint(cx - wdt, cy + hgt / 2))
                    chev.lineToPoint_(NSMakePoint(cx, cy - hgt))
                    chev.lineToPoint_(NSMakePoint(cx + wdt, cy + hgt / 2))
                C_SUB.set()
                chev.stroke()

        # ── 마우스 ──
        def mouseDown_(self, event):
            self._down = event.locationInWindow()
            state["dragging"] = True
            self._moved = False

        def mouseDragged_(self, event):
            loc = event.locationInWindow()
            dx = loc.x - self._down.x
            dy = loc.y - self._down.y
            if abs(dx) > 1 or abs(dy) > 1:
                self._moved = True
                if abs(dx) >= abs(dy):
                    set_override("running-right" if dx > 0 else "running-left",
                                 sticky_flag=True)
            w = self.window()
            o = w.frame().origin
            w.setFrameOrigin_(NSMakePoint(o.x + dx, o.y + dy))

        def mouseUp_(self, event):
            state["dragging"] = False
            clear_sticky()
            clamp_to_screen()   # 화면 밖으로 나갔으면 다시 안으로
            moved = bool(getattr(self, "_moved", False))
            if moved:
                # 진짜 드래그만 '수동 배치'다. 자동 이동이 고정해 둔 레이아웃을 풀고,
                # 새 자리를 저장한다. 자동으로 나가 있는 동안의 단순 클릭은 자동 위치를
                # 집으로 만들지도, x/y 로 저장하지도 않는다.
                state["roam_layout"] = None
                f = self.window().frame()
                lx, ly = f.origin.x, f.origin.y
                crop, env = state.get("roam_crop"), state.get("roam_env")
                if crop and env:
                    # 실제 창이 접힌 부분 사각형이면 저장하는 x/y 는 논리 full 창의 원점이다 —
                    # 다음 실행에서 full 창이 같은 자리에 뜬다.
                    lx = f.origin.x - crop[0]
                    ly = f.origin.y - (env[1] - crop[1] - crop[3])
                save_x = state.get("roam_save_x")   # 훅 — 창 없는 시험에선 없다(_save_origin_x)
                if save_x is not None:
                    lx = save_x(lx)
                cfg["x"], cfg["y"] = lx, ly
                merge_config_updates({"x": lx, "y": ly})   # 이 경로가 가진 키만
            # Roamer 에는 state 의 훅으로 알린다(창 없는 시험에선 훅이 없다).
            hook = state.get("roam_release")
            if hook is not None:
                hook(moved)
            self.setNeedsDisplay_(True)  # 좌우 플립 반영
            if moved:
                return
            if event.clickCount() == 2:
                set_override("jumping")
                allow_keychain_prompt()        # 사용자가 직접 새로 고쳤다 — 이때만 키체인 창이 뜰 수 있다
                _oauth_cache["t"] = 0.0        # 캐시 무효화 → 즉시 재조회
                tk = state.get("ticker")
                if tk is not None:
                    tk.refresh_(None)           # 사용량 즉시 갱신
                return
            loc = self.convertPoint_fromView_(event.locationInWindow(), None)
            # 말풍선(TOK-118)을 누르면 바로 닫힌다 — 그 클릭은 다른 뜻을 갖지 않는다.
            # 세션 말풍선이나 필의 대기·완료를 누르면 그 세션으로(TOK-118) — 하나면 바로, 여럿이면 목록.
            bub_on = bool((state.get("bubble_summary") or (lambda: None))())
            pr = self.pillRect() if (bub_on or any(state.get("wait_counts") or ())) else None
            on_pill = bool(pr) and pr[0] <= loc.x <= pr[0] + pr[2] and pr[1] <= loc.y <= pr[1] + pr[3]
            if on_pill and bub_on:
                kind = (state.get("bubble") or {}).get("kind")
                state["bubble"] = None          # bubble_dismiss 와 같다(창 없는 시험의 스코프에 모듈 이름을 늘리지 않는다)
                state["repaint"] = True
                self.setNeedsDisplay_(True)
                if kind == "sessions" and state.get("session_jump") is not None:
                    state["session_jump"]()
                elif kind == "event" and state.get("event_go") is not None:
                    state["event_go"]()             # 이벤트 말풍선(TOK-176) — 브라우저로 이벤트 페이지
                return
            if on_pill and any(state.get("wait_counts") or ()) and state.get("session_jump") is not None:
                state["session_jump"]()
                return
            bx, by = self.btnOrigin()
            if (loc.x - bx - BTN_R) ** 2 + (loc.y - by - BTN_R) ** 2 <= (BTN_R + 6) ** 2:
                # 요약(래치) 중엔 그 방문 동안 접기 ↔ 펴기만 오가고 평소 선택은 그대로(RoamDisplay.toggle).
                # 판정은 클릭 시점의 실제 창 좌표로 했고, 창 성장은 다음 틱이 한다.
                toggle = state.get("roam_toggle")
                state["show_panel"] = (toggle() if toggle is not None
                                       else not state["show_panel"])
                self.setNeedsDisplay_(True)
                return
            # 상태 문구가 떠 있는 필을 한 번 누르면 그 문구가 말한 일을 한다. 판정은
            # summary_click_action(순수)이 하고, 실행은 state 훅이 한다 — roam_release·
            # autostart_read 와 같은 모양이다. 창 없는 시험은 자기 손으로 만든 state 를
            # 넘기므로 훅이 아예 없고, 그래서 이 항목이 협력자를 얻어도 그 시험들의
            # scope 는 그대로다(state 주석 참조).
            click = state.get("summary_click")
            if click is not None:
                click(self, loc, event.clickCount(), moved)

        def rightMouseDown_(self, event):
            # 메뉴는 '시작 시 복원': 요약 래치를 먼저 끄고 메뉴를 띄운다. 그래서 메뉴의
            # '접기/펴기' 는 래치 없이 평소 선택을 바꾸는 일반 토글이고, 메뉴 뒤에 오는
            # roam_hold 중단은 멱등이라 의도한 펼치기가 되돌려지는 일이 없다.
            interrupt = state.get("roam_interrupt")
            if interrupt is not None:
                interrupt()
            menu = NSMenu.alloc().initWithTitle_("Token Pet")
            # NSMenu 는 기본(autoenablesItems=YES)으로 표시 직전에 항목을 다시 검증해, target 이
            # action 에 응답하면 enabled 를 YES 로 되돌린다 — 아래 setEnabled_(False) 가 덮인다.
            # 우리는 항목별로 직접 정하므로 자동 활성화를 끈다. 다른 항목은 기본값(YES) 그대로.
            menu.setAutoenablesItems_(False)
            for title, action in ((t("menu_settings"), "openSettings:"),
                                  (t("menu_toggle"), "togglePanel:"),
                                  # 체크 항목 셋은 붙여 둔다. menu_autostart 가
                                  # menu_roam 과 menu_reset_size 사이라는 것은 AST 로
                                  # 고정돼 있으니(tests/test_autostart.py) 새 항목은
                                  # 그 쌍 사이가 아니라 앞에 놓는다.
                                  (t("menu_credit_money"), "toggleCreditMoney:"),
                                  (t("menu_auto_recover"), "toggleAutoRecover:"),
                                  (t("menu_roam"), "toggleRoam:"),
                                  (t("menu_autostart"), "toggleAutostart:"),
                                  (t("menu_reset_size"), "resetScale:"),
                                  (None, None),
                                  (t("menu_uninstall"), "uninstallApp:"),
                                  (t("menu_quit"), "quitApp:")):
                if title is None:
                    menu.addItem_(NSMenuItem.separatorItem())
                    continue
                mi = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                    title, action, "")
                mi.setTarget_(handler)
                if action == "toggleCreditMoney:":
                    # 체크 = 금액 모드. 진실의 출처는 우리 설정 키다(RUNTIME).
                    # credit_display_mode() 를 부르지 않는 이유는 이 메서드가 창 없는
                    # 시험에서 손수 만든 스코프로 exec 되기 때문이다 — 새 모듈 전역을
                    # 이름으로 참조하면 거기서 NameError 가 난다. 기본값이 money 라
                    # "pct 가 아니면 금액" 은 그 함수와 같은 뜻이다.
                    mi.setState_(0 if RUNTIME.get("credit_display") == "pct" else 1)
                elif action == "toggleAutoRecover:":
                    # 체크 표시는 RUNTIME 에서 온다 — autostart 와 달리 OS 등록 상태가
                    # 아니라 우리 설정 키가 진실의 출처다(SETTINGS_OWNED_KEYS 에 있다).
                    mi.setState_(1 if RUNTIME.get("auto_recover") else 0)
                elif action == "toggleRoam:":
                    mi.setState_(1 if RUNTIME.get("roam") else 0)   # 체크 표시
                    # macOS '동작 줄이기' 가 켜져 있으면 어차피 움직이지 않는다 → 비활성
                    mi.setEnabled_(not state["reduce_motion"])
                elif action == "toggleAutostart:":
                    # 체크 표시는 설정 파일이 아니라 OS 등록 상태에서 온다 — 메뉴를 열
                    # 때마다 훅으로 다시 읽으므로 시스템 설정에서 바꾼 것도 그대로 보인다.
                    # 훅은 state 에 있다(roam_interrupt 와 같은 모양): 창 없는 시험에선
                    # 없고, 그때는 '사용 불가' 다.
                    read = state.get("autostart_read")
                    a_state = read() if read is not None else "unavailable"
                    if a_state == "unavailable":
                        # 소스 실행, macOS 12(SMAppService 없음), 또는 서비스가 없음
                        mi.setTitle_(t("autostart_unavailable"))
                        mi.setEnabled_(False)
                    else:
                        # -1 = NSControlStateValueMixed: 등록은 됐지만 승인 대기
                        mi.setState_({"on": 1, "off": 0}.get(a_state, -1))
                menu.addItem_(mi)
            # 펫 선택 서브메뉴 (우클릭 때마다 폴더를 새로 스캔 → 새로 넣은 펫 즉시 반영)
            pet_list = discover_pets()
            if pet_list:
                cur_pet = cfg.get("pet") or pet_list[0]["id"]
                sub = NSMenu.alloc().initWithTitle_("Pets")
                for p in pet_list:
                    it = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                        p["name"], "selectPet:", "")
                    it.setTarget_(handler)
                    it.setRepresentedObject_(p["id"])
                    if p["id"] == cur_pet:
                        it.setState_(1)                     # NSControlStateValueOn
                    sub.addItem_(it)
                sub.addItem_(NSMenuItem.separatorItem())
                add_it = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                    t("pet_add"), "addPet:", "")
                add_it.setTarget_(handler)
                sub.addItem_(add_it)
                pet_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                    t("menu_pets"), None, "")
                pet_item.setSubmenu_(sub)
                menu.insertItem_atIndex_(pet_item, 7)       # '크기 원래대로' 다음
            # 버전 표시 (비활성 항목)
            menu.addItem_(NSMenuItem.separatorItem())
            vitem = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                f"Token Pet v{APP_VERSION}", None, "")
            vitem.setEnabled_(False)
            menu.addItem_(vitem)
            # 업데이트 확인… — 지금 확인해서 새 버전이 있으면 바로 내려받아 설치·재실행(한 번에).
            # 주기 확인(1시간)을 기다리지 않아도 되게 한다. 사용자 요구 2026-09-11.
            chk = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                t("menu_check_update"), "checkUpdate:", "")
            chk.setTarget_(handler)
            menu.addItem_(chk)
            upd = state.get("update")
            if upd:   # 새 버전 있으면 최상단에 설치 항목
                top = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                    t("menu_update", v=upd[0]), "doUpdate:", "")
                top.setTarget_(handler)
                menu.insertItem_atIndex_(NSMenuItem.separatorItem(), 0)
                menu.insertItem_atIndex_(top, 0)
            # Codex 도 Claude 와 같은 모양(사양 §7). 먼저 넣어서 Claude 항목 **아래**에 놓인다 —
            # 둘 다 맨 위(0)에 끼워 넣으므로 나중에 넣은 쪽이 위로 간다. Pets 서브메뉴 인덱스는
            # 이미 위에서 끼워 넣었으니 영향이 없다.
            # Gemini 로그인 — 가장 먼저 넣어서 Codex·Claude 항목 아래에 놓인다.
            if state.get("gemini_onboard") == "login":
                top = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                    t("menu_gemini_login"), "loginGemini:", "")
                top.setTarget_(handler)
                menu.insertItem_atIndex_(NSMenuItem.separatorItem(), 0)
                menu.insertItem_atIndex_(top, 0)
            cob = state.get("codex_onboard")
            if cob:
                title, action = ((t("menu_install_codex"), "installCodex:")
                                 if cob == "install"
                                 else (t("menu_login_codex"), "loginCodex:"))
                top = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                    title, action, "")
                top.setTarget_(handler)
                menu.insertItem_atIndex_(NSMenuItem.separatorItem(), 0)
                menu.insertItem_atIndex_(top, 0)
            ob = state.get("onboard")
            if ob:   # Claude Code 없으면 최상단에 설치/로그인 항목
                title, action = ((t("menu_install_cc"), "installClaude:")
                                 if ob == "install"
                                 else (t("menu_login_cc"), "loginClaude:"))
                top = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                    title, action, "")
                top.setTarget_(handler)
                menu.insertItem_atIndex_(NSMenuItem.separatorItem(), 0)
                menu.insertItem_atIndex_(top, 0)
            # 이벤트(TOK-176) — 기간 동안, 아직 받지 않은 산타 펫이 있을 때만. 말풍선을 놓친 사람이 가는 길이다. 훅은 state 에
            # 있다(창 없는 시험에선 없고, 그때는 아무것도 없다).
            ev_menu = state.get("event_menu")
            if ev_menu is not None and ev_menu():
                ei = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(t("menu_santa"), "openEvent:", "")
                ei.setTarget_(handler)
                menu.insertItem_atIndex_(NSMenuItem.separatorItem(), 0)
                menu.insertItem_atIndex_(ei, 0)
            # 승인을 기다리는 세션의 폴더 이름(TOK-115) — 가장 나중에 0 번에 끼워 맨 위에 놓는다. 누를 수 없는
            # 안내다. 훅은 state 에 있다(autostart_read 와 같은 모양): 창 없는 시험에선 없고, 그때는 아무것도 없다.
            folders = state.get("wait_folders")
            titles = folders() if folders is not None else []
            if titles:
                menu.insertItem_atIndex_(NSMenuItem.separatorItem(), 0)
                for title in reversed(titles):
                    wi = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, None, "")
                    wi.setEnabled_(False)
                    menu.insertItem_atIndex_(wi, 0)
            # 메뉴는 동기 추적 루프라 그동안 틱이 멈춘다. 자동 이동은 명시적으로 막고,
            # 닫힌 뒤 첫 틱이 반드시 '그 자리 정지' 로 처리하도록 한 번짜리 표시를 남긴다.
            state["menu_open"] = True
            try:
                NSMenu.popUpContextMenu_withEvent_forView_(menu, event, self)
            finally:
                state["menu_open"] = False
                state["roam_hold"] = True

        def scrollWheel_(self, event):
            set_scale(g["scale"] + event.scrollingDeltaY() * 0.004)

    # ── 화면 경계 클램프: 창이 모든 모니터 밖으로 나가 증발하는 것 방지 ──
    def clamp_to_screen():
        """논리 full 창 전체가 가장 가까운 화면의 visibleFrame 안에 들어가게 한다.

        실제 창이 접혀 있어도(crop) 기준은 **논리 창**이다. 접힌 창만 화면 안에 두면 논리
        원점이 화면 밖에 저장되고 집도 그리로 잡혀, 다음에 펼쳐질 때 펫이 화면 밖에 놓인다.
        crop 이 없으면(시작 시) 실제 창 = 논리 창이라 기존 동작과 같다.
        """
        lx, ly = roam_logical_origin()
        w_, h_ = roam_env()
        cx = lx + w_ / 2
        cy = ly + h_ / 2
        best, best_d = None, None
        for scr in NSScreen.screens():
            vf = scr.visibleFrame()
            dx = max(vf.origin.x - cx, 0, cx - (vf.origin.x + vf.size.width))
            dy = max(vf.origin.y - cy, 0, cy - (vf.origin.y + vf.size.height))
            d = dx * dx + dy * dy
            if best_d is None or d < best_d:
                best, best_d = vf, d
        if best is None:
            return
        # 세로는 논리 창 전체가 화면 안에 있도록(필은 안쪽으로 플립된다). 가로는 보이는 영역 훅이
        # 있으면 '펫 ∪ 버튼'(pet_reach)만 화면 안에 두면 된다 — 필은 화면에 맞춰 옆으로 밀리므로
        # (roam_pill_rect 의 room) 펫이 화면 끝까지 갈 수 있다. 훅이 없으면 예전처럼 논리 창 전체다.
        reach = (state.get("pet_reach") or (lambda: None))()
        hx = min(reach, best.size.width / 2.0) if reach else w_ / 2
        nx = min(max(cx, best.origin.x + hx), best.origin.x + best.size.width - hx) - w_ / 2
        ny = min(max(ly, best.origin.y), best.origin.y + best.size.height - h_)
        if abs(nx - lx) > 0.5 or abs(ny - ly) > 0.5:
            ccx, ccy, ccw, cch = roam_crop_now()
            win.setFrameOrigin_(NSMakePoint(nx + ccx, ny + (h_ - ccy - cch)))

    # ── 조용한 동행: Roamer(순수 상태기계) ↔ 창 사이의 얇은 어댑터 ──
    # 상태기계는 '논리 full 창'(크기 roam_env, 중심 roamer.pos)만 안다 — 중심·radius·
    # bounds·집이 전부 그 창 기준이다. 실제 NSWindow 는 그 창의 부분 사각형(crop)이고,
    # crop 은 표시 모드(접힘/요약/전체)에서만 유도되므로 펫의 전역 좌표는 모드와 무관하다.
    # 여기서 논리 ↔ 실제를 바꾸고, 허용 rect 를 화면에서 읽고, 플래그를 state 에서 모아
    # 넘기고, 결과를 창/애니메이션/표시에 반영한다. roamer 자체는 창이 만들어진 뒤(아래
    # 앱/윈도우 절)에서. roam_env/roam_crop/roam_display 가 없으면(창 없는 시험) 실제
    # 창 = 논리 창으로 동작한다.
    def roam_env():
        """논리 full 창 크기 (W, H). 표시 계층이 없으면 실제 창 크기."""
        env = state.get("roam_env")
        if env:
            return env
        f = win.frame()
        return (f.size.width, f.size.height)

    def _screen_w():
        """이 펫이 놓인 화면의 가용 가로 폭. 필이 커질 수 있는 진짜 끝이다."""
        try:
            scr = (win.screen() if win else None) or NSScreen.mainScreen()
            return float(scr.visibleFrame().size.width)
        except Exception:
            return float(geom()[2])

    def _pill_text_budget():
        """한 줄이 쓸 수 있는 텍스트 폭 — **필이 실제로 내주는 그 폭**.

        예전에는 여기서 화면을 돌려줬다. 그게 이번 사고의 핵심이었다: 접힘은 1920 이
        있다고 믿어 접지 않고, 필은 300 밖에 안 줬다(논리 창 W 가 PILL_W 에서 나왔으므로).
        그 사이 7.4배의 간극으로 넘친 줄이 가운데 정렬 때문에 필 **왼쪽 밖**에서 시작해
        로고를 덮고 말줄임표 없이 잘렸다.

        이제 두 값이 같은 뿌리에서 나온다 — geom() 의 W 다. roam_pill_rect 도 같은 W 를
        받으므로 "접힘이 믿는 폭 == 필이 주는 폭"이 **구성상** 성립한다. 경계심으로 맞추는
        게 아니라 한 숫자를 두 곳이 읽는다.
        """
        # 바닥(SUMMARY_MIN_W)은 **필 폭**의 하한이지 글자 자리의 하한이 아니다. 예전에는 글자
        # 예산에도 같은 120 을 깔아, 필이 120~164pt 일 때 접힘이 실제 글자 자리(76~120pt)보다
        # 넓은 120pt 를 믿고 넘치는 줄을 접지 않았다 — 그 줄은 필 오른쪽 밖으로 나가 창에
        # 잘렸다(TOK-42). 이제 roam_pill_rect 가 이 W 에서 내줄 수 있는 최대 글자 자리 그대로다.
        room = max(SUMMARY_MIN_W, geom()[2] - 2 * SUMMARY_EDGE)
        return room - 2 * PILL_PAD - SUMMARY_LOGO_W

    def _widest_digit(_cache=[]):
        """필 글꼴에서 가장 넓은 숫자 글리프. 한 번만 재고 함수가 들고 있는다.

        바깥 이름으로 두면 창 없는 시험이 이 함수를 꺼내 구동할 때 NameError 가 난다 —
        하네스는 **함수만** 꺼내 오기 때문이다(로고 캐시가 같은 이유로 물렸다).
        """
        if not _cache:
            _cache.append(max("0123456789",
                              key=lambda d: astr(d, F_SUMMARY).size().width))
        return _cache[0]

    def _stable_w(text, font=None):
        """숫자의 **값**에 흔들리지 않는 폭. 자릿수는 그대로 반영한다.

        필 폭이 실룩거리는 원인은 글꼴이 proportional 이라 숫자마다 폭이 다른 것이다
        (`1` 이 `0` 보다 좁아 `10%` 가 `9%` 보다 넓고 `11%` 는 `10%` 보다 좁다). 실측에서
        자릿수가 그대로일 때도 최대 3.6pt 가 움직였다. 그래서 폭을 잴 때만 모든 숫자를
        가장 넓은 숫자로 바꿔 잰다 — 그러면 `42% → 43%` 같은 변화가 폭을 **한 톨도**
        못 움직인다. 양자화 단위를 실측에서 고르는 방식은 쓰지 않았다: 경계가 두 인접값
        사이에 떨어지느냐가 우연이라, 그 실측에만 맞는 값을 고르게 된다.
        """
        # 빌트인만 쓴다(re 없이). 이 함수는 창 없는 시험이 소스에서 꺼내 구동하는데,
        # 그 scope 에는 모듈 임포트가 없어서 re 를 쓰면 꺼내는 순간 NameError 가 난다.
        widest = _widest_digit()
        wide = "".join(widest if c.isdigit() else c for c in text)
        return astr(wide, font if font is not None else F_SUMMARY).size().width

    def _pill_width_step():
        """폭이 움직이는 최소 단위 = 가장 넓은 숫자 글리프 하나의 폭.

        임의의 상수가 아니다. 폭이 변하는 원인이 숫자 한 자리이므로, 그 한 자리가 한
        단계 안에 흡수되는 가장 작은 단위가 이것이다. 자릿수가 바뀌는 순간(9%→10%,
        99%→100%)에만 한 단계 움직이고, 줄어들 때는 아래 히스테리시스가 잡는다.
        """
        return max(1.0, astr(_widest_digit(), F_SUMMARY).size().width)

    def _apply_pill_width(needed):
        """필요한 폭을 기록한다. 바뀌었으면 True.

        판단은 next_pill_width 가 한다(순수). **여기서는 창을 건드리지 않는다** — 기록만
        하고, 실제 창 크기 반영은 틱의 _regeom() 이 한다. 이 함수는 요약 텍스트 경로에서
        불리는데, 그 경로는 창 없는 시험이 소스에서 꺼내 구동한다. 창을 재배치하는 코드가
        여기 있으면 `nonlocal` 때문에 꺼내는 순간 SyntaxError 가 나고, 그러면 실제 배포를
        결정하는 이 층이 통째로 시험 밖으로 나간다(로고 캐시에서 같은 일이 있었다).
        """
        cur = float(g.get("pill_w") or PILL_W)
        want = next_pill_width(
            cur, needed, _pill_width_step(),
            max(SUMMARY_MIN_W, _screen_w() - 2 * SUMMARY_EDGE))
        if want == cur:
            return False
        g["pill_w"] = want
        g["pill_w_dirty"] = True
        return True

    def roam_crop_now():
        """현재 crop (cx, cy, cw, ch), 논리 창 flipped 좌표. 없으면 논리 창 전체."""
        crop = state.get("roam_crop")
        if crop:
            return crop
        w_, h_ = roam_env()
        return (0.0, 0.0, w_, h_)

    def window_center():
        """논리 full 창의 중심 (스크린, y 위). crop 이 없으면 실제 창 중심과 같다."""
        f = win.frame()
        cx, cy, cw, ch = roam_crop_now()
        w_, h_ = roam_env()
        return (f.origin.x - cx + w_ / 2, f.origin.y - (h_ - cy - ch) + h_ / 2)

    def roam_logical_origin():
        """논리 full 창의 원점 (스크린, y 위)."""
        f = win.frame()
        cx, cy, cw, ch = roam_crop_now()
        w_, h_ = roam_env()
        return (f.origin.x - cx, f.origin.y - (h_ - cy - ch))

    def place_window_center(pos):
        """논리 중심 pos 에 맞춰 실제 창(현재 crop)을 놓는다. 크기가 다르면 크기까지."""
        cx, cy, cw, ch = roam_crop_now()
        w_, h_ = roam_env()
        ox = pos[0] - w_ / 2 + cx
        oy = pos[1] + h_ / 2 - cy - ch
        f = win.frame()
        if abs(f.size.width - cw) > 0.5 or abs(f.size.height - ch) > 0.5:
            win.setFrame_display_(NSMakeRect(ox, oy, cw, ch), True)
            view.setFrame_(NSMakeRect(0, 0, cw, ch))
        else:
            win.setFrameOrigin_(NSMakePoint(ox, oy))

    def roam_bounds():
        """논리 full 창 전체가 화면(visibleFrame) 안에 남는, 논리 중심의 허용 rect."""
        scr = win.screen() or NSScreen.mainScreen()
        return roam_screen_bounds(scr)

    def roam_screen_bounds(scr):
        vf = scr.visibleFrame()
        w_, h_ = roam_env()
        # 가로는 보이는 영역 훅이 있으면 '펫 ∪ 버튼' 만 화면 안에 남기면 된다(clamp_to_screen 과 같은 값).
        hx = (state.get("pet_reach") or (lambda: None))() or w_ / 2
        return (vf.origin.x + hx, vf.origin.y + h_ / 2,
                vf.origin.x + vf.size.width - hx,
                vf.origin.y + vf.size.height - h_ / 2)

    def roam_screen_id(scr):
        """안정 화면 식별자: NSScreenNumber. 없으면(가짜 화면) frame 튜플 — 화면마다 다르다."""
        desc = getattr(scr, "deviceDescription", None)
        num = desc().get("NSScreenNumber") if desc is not None else None
        if num is not None:
            return int(num)
        f = scr.frame()
        return (float(f.origin.x), float(f.origin.y), float(f.size.width), float(f.size.height))

    def roam_screens():
        """모든 화면의 RoamScreen(id, 실제 frame, 중심 허용 bounds). 창보다 작은 화면은 뺀다.

        frame 은 커서 소속 판정용(메뉴 막대 포함 실제 rect), bounds 는 착지·pos 제약용 —
        상태기계가 둘을 분리해서 쓴다. 현재 화면은 상태기계가 pos 로 확정한다.
        """
        out = []
        for scr in NSScreen.screens():
            b = roam_screen_bounds(scr)
            if b[0] > b[2] or b[1] > b[3]:
                continue
            f = scr.frame()
            out.append(RoamScreen(roam_screen_id(scr),
                                  (f.origin.x, f.origin.y,
                                   f.origin.x + f.size.width, f.origin.y + f.size.height), b))
        return tuple(out)

    def roam_current_bounds():
        """상태기계가 확정한 현재 화면의 bounds. 아직 없으면(첫 tick 전) 창이 있는 화면."""
        for scr in roam_screens():
            if scr.id == roamer.screen:
                return scr.bounds
        return roam_bounds()

    def roam_env_update():
        """geom() 이 바뀐 직후(크기 조절·필 행 수·펫 교체)에 호출한다. 호출자가 실제 창을
        새 full 크기로 되돌려 두었으므로 crop 은 없고, 논리 크기는 새 W×H 다. 표시는
        다음 틱에 다시 잘린다."""
        state["roam_env"] = (float(W), float(H))
        state["roam_crop"] = None
        state["roam_rects"] = None
        state["roam_mode"] = None

    def roam_mode_now():
        """지금 그릴 표시 모드. 표시 계층이 아직 안 돌았으면 사용자 선택 그대로."""
        mode = state.get("roam_mode")
        if mode is None:
            return DISPLAY_FULL if state["show_panel"] else DISPLAY_FOLDED
        return mode

    def _pill_room():
        """필이 들어가야 하는 가로 구간 (lo, hi), 논리 창 좌표 — 펫이 있는 화면의 좌우 끝에서
        SUMMARY_EDGE 를 뺀 것. roam_pill_rect 가 필을 이 안으로 민다. 화면이 없으면 None(논리 창 안)."""
        cx, cy = window_center()
        best, best_d = None, None
        for scr in NSScreen.screens():
            vf = scr.visibleFrame()
            dx = max(vf.origin.x - cx, 0, cx - (vf.origin.x + vf.size.width))
            dy = max(vf.origin.y - cy, 0, cy - (vf.origin.y + vf.size.height))
            d = dx * dx + dy * dy
            if best_d is None or d < best_d:
                best, best_d = vf, d
        if best is None:
            return None
        lx = cx - roam_env()[0] / 2.0
        return (math.ceil(best.origin.x - lx + SUMMARY_EDGE),
                math.floor(best.origin.x + best.size.width - lx - SUMMARY_EDGE))

    def roam_layout_fallback():
        """표시 계층이 아직 안 돈 틱(시작 직후, 크기·펫이 바뀐 직후)의 사각형들 — 실제 창이 논리 창
        전체일 때다. roam_frame 과 같은 규칙으로 계산해 **논리 창 좌표**로 돌려준다. 필은 논리 창
        안에 둔다(room 없음): 이때의 창은 논리 창 크기라 그 밖은 그려지지 않는다."""
        mode = roam_mode_now()
        text_w, text_h = (roam_summary_text()[1:] if mode != DISPLAY_FOLDED else (0.0, SUMMARY_H))
        lay = roam_frame((0.0, 0.0), mode, view.petOnRight(), view.petOnBottom(),
                         W, H, PW, PH, pill_band(), g["scale"], text_w, text_h,
                         visible=pet_visible_rect(g.get("vis_box"), PW, PH))
        cx, cy = lay["crop"][0], lay["crop"][1]
        return {key: (None if lay[key] is None
                      else (lay[key][0] + cx, lay[key][1] + cy, lay[key][2], lay[key][3]))
                for key in ("sprite", "button", "pill", "visible")}

    def _save_origin_x(lx):
        """저장할 논리 원점 x 를 **시작할 때의 논리 창 폭** 기준으로 바꾼다.

        펫은 논리 창의 가로 중심에 있고, 논리 창 폭은 필 내용에 따라 변한다. 지금 폭의 원점을
        그대로 저장하면 다음 실행은 아직 아무 글자도 재지 않은 폭(PILL_W 기준)으로 그 원점에 뜨므로
        펫이 두 폭 차이의 절반만큼 옆에 놓인다. 중심이 같아지도록 원점을 옮겨 저장한다."""
        keep = g.pop("pill_w", None)
        try:
            start_w = geom()[2]
        finally:
            if keep is not None:
                g["pill_w"] = keep
        return lx + (roam_env()[0] - start_w) / 2.0

    _summary_memo = {"key": None, "value": None}

    def roam_summary_text():
        """요약 필 내용 → (제공자별 줄 묶음, 폭, 높이). 숫자는 언제나 서버 값이다(라벨 원문).

        말줄임은 하지 않는다 — 실제 필 폭을 아는 draw_summary_pill 이 같은 폰트로 맞춘다. 여기서 잰 폭은
        roam_frame 의 text_w 가 되고, 높이는 줄 수를 따른다. 어느 행을 쓸지는 roam_summary 가 정한다
        (게이지는 앞 3행, 크레딧은 그 한도 밖). 여기서 하는 거르기는 **사용자가 고른 것**뿐이다:
        제공자 표시(show_claude/show_codex)와 게이지 선택(claude_gauges, filter_claude_rows). Codex 쪽의
        같은 거르기는 codex_summary 훅(codex_summary_segment)이 한다. 리셋 시각은 여기서 fmt_countdown 으로
        문자열로 만든다(roam_summary 는 시각을 계산하지 않는다). 서버 행이 없으면 로그가 무엇을 말하든 상태
        문구다 — 추정치와 그 ⚠ 표식은 2026-10-05 에 없어졌다.
        매 tick(20 Hz) 불리므로 같은 입력·같은 5초 창 안에서는 메모한 값을 돌려준다(글자 폭 측정 비용).
        """
        stats = state["stats"]
        oauth = state["oauth"]
        show_claude = provider_shown(RUNTIME, "claude")
        show_codex = provider_shown(RUNTIME, "codex")
        show_gemini = provider_shown(RUNTIME, "gemini")
        # 말풍선(TOK-118)이 떠 있으면 필 자리는 그 한 줄이다. state 훅으로 받는다(wait_summary 와 같은 이유).
        bubble_hook = state.get("bubble_summary")
        bubble_seg = bubble_hook() if bubble_hook else None
        key = (RUNTIME["mode"], L["lang"], state.get("onboard"), id(stats), id(oauth), state["cost"],
               state["cost_month"], RUNTIME.get("api_budget"), bool(OAUTH_STATUS.get("auth_error")),
               bool(state.get("api_error")), bool(state.get("api_stale")),
               state.get("credit_text"), id(state.get("codex")),
               show_claude, tuple(RUNTIME.get("claude_gauges") or ()), show_codex,
               RUNTIME.get("codex_mode"), tuple(RUNTIME.get("codex_gauges") or ()),
               bool(RUNTIME.get("openai_admin_key")), RUNTIME.get("codex_budget"),
               state.get("codex_cost"), state.get("codex_cost_month"),
               bool(state.get("codex_api_error")), bool(state.get("codex_api_stale")),
               bool(CODEX_STATUS.get("auth_error")),
               id(state.get("gemini")), show_gemini, tuple(RUNTIME.get("gemini_gauges") or ()),
               bool(GEMINI_STATUS.get("auth_error")), GEMINI_STATUS.get("last_error"),
               state.get("wait_counts"),
               state.get("reset_marks_rev", 0),
               bubble_seg,
               state.get("leftover_marks_rev", 0),
               int(_time.time() / 5))
        if _summary_memo["key"] == key:
            return _summary_memo["value"]
        # 사용자가 고른 게이지만. 거른 뒤 하나도 안 남으면 Claude 줄은 없다 — 빈 목록을
        # roam_summary 에 넘기면 '서버 행 없음'으로 읽혀 엉뚱한 상태 문구가 뜬다.
        claude_rows_gone = False
        if oauth:
            picked = filter_claude_rows(oauth, RUNTIME.get("claude_gauges") or [])
            claude_rows_gone = not picked
            now_utc = datetime.now(timezone.utc)
            rows = []
            for label, pct, rdt, rtxt in picked:
                reset_s = fmt_countdown(rdt, now_utc) if rdt is not None else (rtxt or None)
                rows.append((label, pct, reset_s))
            oauth = rows
        segment = roam_summary(RUNTIME["mode"], oauth, stats, state.get("onboard"), state["cost"],
                               bool(RUNTIME.get("admin_key")), state["cost_month"],
                               spike_first=provider_spiking(stats, "claude", RUNTIME),
                               cost_budget=float(RUNTIME.get("api_budget") or 0),
                               auth_error=bool(OAUTH_STATUS.get("auth_error")),
                               api_error=bool(state.get("api_error")),
                               api_stale=bool(state.get("api_stale")),
                               credit_text=state.get("credit_text"))
        if not show_claude or (claude_rows_gone and RUNTIME["mode"] != "api"):
            segment = None
        # 다른 제공자는 구간을 뒤에 덧붙이기만 한다 — 그리기·폭 계산은 run 단위라 손댈 곳이 없다.
        # 모듈 함수를 이름으로 부르지 않고 state 훅으로 받는다(roam_release 와 같은 이유):
        # 창 없는 시험은 손으로 만든 state 로 이 함수를 돌리고, 훅이 그냥 없으면 그 시험의
        # 범위가 그대로 유지된다. 훅이 없거나 읽을 게 없으면 구간 자체가 없다 — 0% 를 지어내지 않는다.
        codex_hook = state.get("codex_summary")
        codex_seg = codex_hook() if codex_hook else None
        gemini_hook = state.get("gemini_summary")
        gemini_seg = gemini_hook() if gemini_hook else None
        # 리셋 강조(TOK-92) — 깜짝 리셋된 게이지의 라벨, 리셋 시각이 바뀐 게이지의 남은시간.
        if state.get("reset_marks"):
            _now_m = _time.time()
            segment = attach_reset_marks(segment, reset_segment_marks(state, "claude", _now_m))
            codex_seg = attach_reset_marks(codex_seg, reset_segment_marks(state, "codex", _now_m))
            gemini_seg = attach_reset_marks(gemini_seg, reset_segment_marks(
                state, "gemini", _now_m, buckets=GEMINI_BUCKETS))
        # 리셋 전 남는 한도(TOK-93) — 그 게이지의 남은시간을 리셋될 때까지 강조한다.
        if state.get("leftover_marks"):
            segment = attach_reset_marks(segment, leftover_segment_marks(state, "claude"))
            codex_seg = attach_reset_marks(codex_seg, leftover_segment_marks(state, "codex"))
            gemini_seg = attach_reset_marks(gemini_seg, leftover_segment_marks(
                state, "gemini", buckets=GEMINI_BUCKETS))
        # Codex(또는 Gemini)만 쓰는 사용자에게 "Claude Code 미설치/로그인 필요"를 계속 들이밀지 않는다 —
        # Codex 행이 실제로 뜬다면(= 그 제공자를 켜서 쓰고 있다는 뜻) 온보딩 안내는 그 사람에게
        # 할 일이 없는 문구다(설치 버튼을 눌러도 되는 건 여전하지만, 강요할 이유가 없다).
        # 토큰 만료·조회 중 같은 다른 status 는 그대로 둔다 — 저건 "Claude Code 를 쓰다가
        # 지금 문제"라는 뜻이라 Codex 유무와 무관하게 알려야 한다.
        claude_onboarding_suppressed = (
            segment is not None
            and segment[0] == "status" and segment[1] in ("onb_install", "onb_login")
            and ((bool(codex_seg) and codex_seg[0] != "status")
                 or (bool(gemini_seg) and gemini_seg[0] != "status"))
        )
        # 지금 떠 있는 상태 키를 남긴다 — mouseUp_ 이 클릭의 뜻을 고를 때 쓴다.
        # 상태 문구가 아니면 None 이라, 숫자가 떠 있는 필의 클릭은 아무 뜻도 갖지 않는다.
        # 위에서 억눌러 화면에 보이지 않는 상태를 클릭 의미로 남겨 두면, 안 보이는 문구를
        # 누른 것으로 처리하는 유령 클릭이 생긴다.
        state["summary_status"] = (
            None if claude_onboarding_suppressed or segment is None
            else (segment[1] if segment[0] == "status" else None)
        )
        # 제공자별 줄 묶음. **여기서 접히고, 그린 뒤에 다시 자르는 곳은 없다.**
        # 예산은 화면이다 — 예전에는 PILL_W(300)이라는 근거 없는 상수였고 그게 Codex 행이
        # 화면에 닿지 못한 원인이었다. 이제 상한이 화면이라 접힘은 현실에서 거의 발화하지
        # 않는 안전장치지만, 제공자가 더 늘거나 값이 비정상적으로 길어지는 날을 위해 남는다.
        measure = lambda v: astr(v, F_SUMMARY).size().width
        # ── 제공자별 상태와 로딩 행렬 ────────────────────────────────────────────
        # 제공자마다 상태가 셋이다: **없음**(읽을 것이 없다) / **받는중**(첫 응답 전) /
        # **옴**(수치가 있다). 규칙 하나: **모든 제공자가 '받는중'이면 전역 한 줄에 마크
        # 없음**, 그 외에는 제공자마다 자기 블록과 자기 마크 — 아직 받는 중인 쪽도
        # 자기 마크와 함께 '조회 중'을 보인다. 그래야 "느린 거지 없는 게 아니다"가
        # 전달된다. 두 제공자는 **대칭**이고 어느 쪽도 먼저 보지 않는다(한쪽을 먼저 보는
        # 구조면 세 번째 제공자가 오는 날 또 고쳐야 한다).
        # '받는중'과 '없음'을 가르는 신호. 새 state 키를 만들지 않고 이미 있는 것을 읽는다:
        # stats 는 새로고침 워커가 한 번이라도 끝나야 dict 가 되고, 그 한 번의 패스가
        # oauth 와 codex 를 **같이** 가져온다. 그래서 오늘은 두 제공자의 '첫 응답 도착'이
        # 같은 순간이다. (두 조회가 나중에 서로 독립이 되면 여기서 제공자별 신호가
        # 필요해진다 — 그때는 이 한 줄이 갈라져야 한다.)
        fetched = isinstance(state.get("stats"), dict)
        kinds = {}
        for pid, seg in (("claude", segment), ("codex", codex_seg), ("gemini", gemini_seg)):
            if not seg:
                continue                    # 꺼졌거나 보일 게 없는 제공자 — 블록이 없다
            # Codex 의 API 모드 상태(codex_need_admin_key 등)는 그 제공자의 할 일이라 Codex
            # 블록으로 보인다. 그 밖의 Codex 상태(조회 중 등)는 블록을 만들지 않는다.
            # Gemini 는 지금 상태 구간을 내지 않지만(gemini_summary_segment) 낸다면 같은 규칙이다.
            own_status = (pid in ("codex", "gemini") and seg[0] == "status"
                         and str(seg[1]).startswith(pid + "_"))
            if seg[0] != "status" or own_status:
                kinds[pid] = ("ready", seg)
            elif not fetched:
                kinds[pid] = ("loading", ("status", "loading"))
            else:
                kinds[pid] = ("absent", seg)
        if not kinds:
            # 보일 제공자가 없다. 둘 다 꺼 두었으면 그렇다고 말하고(설정으로 가는 클릭),
            # 켜 둔 쪽이 아직 아무것도 못 냈으면 기다리는 중이다.
            key_ = "no_providers" if not (show_claude or show_codex or show_gemini) else (
                "scanning" if fetched else "loading")
            groups = [(None, [("status", key_)])]
            if key_ == "no_providers":
                state["summary_status"] = key_
        elif all(k == "loading" for k, _s in kinds.values()):
            # 공통 로딩 — 어느 제공자의 줄도 아니므로 마크가 붙으면 안 된다.
            groups = [(None, [("status", "loading")])]
        else:
            groups = []
            for pid in ("claude", "codex", "gemini"):
                kind, seg = kinds.get(pid, ("absent", None))
                if kind == "ready":
                    groups.append((pid, [seg]))
                elif kind == "loading":
                    groups.append((pid, [seg]))
                elif seg is not None and pid == "claude" and not claude_onboarding_suppressed:
                    # Claude 의 status(온보딩·토큰 만료·대기 중)는 버리지 않는다. 다만
                    # 제공자 블록이 아니라 전역 줄이다 — 마크 없이 필 전체 폭을 쓴다.
                    # (Codex 가 실제로 뜬 상태의 온보딩 안내는 위에서 이미 걸러졌다.)
                    groups.insert(0, (None, [seg]))
        # 승인 대기·끝남(TOK-95)은 첫 줄 맨 앞, 어느 제공자의 줄도 아니다 — 사용량 숫자와 섞지 않는다.
        # state 훅으로 받는다(codex_summary 와 같은 이유: 창 없는 시험은 훅이 없으면 범위가 그대로다).
        wait_hook = state.get("wait_summary")
        wait_seg = wait_hook() if wait_hook else None
        if wait_seg:
            groups.insert(0, (None, [wait_seg]))
        # 말풍선(TOK-118)은 몇 초 동안 필 자리를 통째로 쓴다 — 펫이 하는 말 한 줄, 마크 없음. 그 동안 상태 클릭은 없다.
        if bubble_seg:
            groups = [(None, [bubble_seg])]
            state["summary_status"] = None
        # 폭을 **접기 전** 내용에서 정한다. 접은 뒤의 폭으로 정하면 영원히 안 커진다:
        # 접힘은 지금 예산에 맞춰 줄을 나누므로 결과는 언제나 예산 안이고, 그러면
        # "더 필요하다"는 신호가 나올 자리가 없다. 그래서 펼친 상태의 폭으로 창을 먼저
        # 키우고(화면이 끝이다), 그 다음에 새 예산으로 접는다 — 화면보다 넓을 때만 접힌다.
        #
        # 줄 모양은 summary_lines 에게 **물어서** 얻는다(Windows 포트와 같은 방식). 예산을
        # 무한으로 주면 아무것도 접히지 않으므로 돌아오는 것이 접히기 전의 진짜 줄이고,
        # 게이지가 하나일 때의 인라인(리셋을 ' · 3d 10h' 로 같은 줄에)도 이미 반영돼 있다.
        # 예전에는 roam_summary_runs 의 첫 줄과 리셋 줄을 **인라인 전에** 따로 쟀다. 그러면
        # 게이지 하나짜리 줄은 실제보다 좁게 잡혀(ko '주간 34% · 3d 10h': 그려지는 줄 88.8pt,
        # 잡힌 폭 69.3pt) 필이 그만큼 덜 넓어지고, 줄 끝이 필 밖으로 나가 창에 잘렸다(TOK-42).
        #
        # 각 줄은 **그 줄을 그리는 글꼴**로 잰다 — 판정은 그리기와 같은 줄 단위 규칙(줄 전체가
        # sub 면 9.5pt). 인라인된 리셋 run 은 kind 가 "sub" 라도 11pt 줄 안에 산다.
        measure_sub = lambda v: astr(v, F_SUMMARY_SUB).size().width
        need = 0.0
        for _pid, lines in summary_lines(groups, measure, float("inf"), measure_sub):
            for line in lines:
                # 리셋 강조 run(sub_hi)은 리셋 줄의 글꼴을 따른다 — 먼저 "sub" 로 접고 같은 판정을 쓴다
                # (summary_sub_line 과 같은 뜻. 식의 모양은 v1.1.2 노트 계약이 고정한다).
                line = [(x, "sub" if k in SUMMARY_SUB_KINDS else k) for x, k in line]
                font = F_SUMMARY_SUB if all((k == "sub" for _t, k in line)) else F_SUMMARY
                need = max(need, sum(_stable_w(txt, font) for txt, _k in line))
        # 폭 결정은 state 훅을 거친다 — roam_release·autostart_read 와 같은 이유다.
        # 이 함수는 창 없는 시험이 손으로 만든 state 로 구동하고, 훅이 그냥 없으면 그
        # 시험의 scope 가 그대로 유지된다. 훅이 없으면 **예산이 무한**이라 접지 않는다 —
        # need 를 그대로 주면 summary_lines 가 거기서 로고 폭을 또 빼서 오히려 접힌다.
        hook = state.get("pill_budget")
        # 훅이 주는 것은 **글자 자리** 폭이고 summary_lines 가 받는 것은 **필 안쪽 전체**
        # 폭이다 — 로고 뺄셈은 summary_lines 의 것이라(그 docstring 참조) 여기서 로고 폭을
        # 되돌려 준다. 이 한 줄이 없으면 예산이 두 번 깎여, 가장 긴 줄이 딱 로고 폭만큼
        # 넘쳐 접힌다. 화면에서는 마지막 게이지의 라벨과 값이 갈라지는 것으로 보였다.
        budget = (hook(need) + SUMMARY_LOGO_W) if hook is not None else float("inf")
        # 리셋 줄은 9.5pt 로 그려지므로 **9.5pt 자(measure_sub, 위)로 잰다.** 11pt 로 재면 잰
        # 폭이 실제보다 커서 리셋 줄이 일찍 접힌다 — 접는 자와 그리는 글꼴이 어긋나던 결함이다.
        blocks = summary_lines(groups, measure, budget, measure_sub)
        # 폭도 **그 줄을 그리는 글꼴로** 잰다. 판정은 그리기 쪽과 같은 규칙(줄 전체가 sub).
        text_w = 0.0
        for _pid, lines in blocks:
            for line in lines:
                m = measure_sub if summary_sub_line(line) else measure
                text_w = max(text_w, sum(m(txt) for txt, _k in line))
        n_lines = sum(len(lines) for _pid, lines in blocks)
        state["summary_lines_n"] = n_lines      # 창 높이가 따라간다(pill_band)
        value = (blocks, text_w + SUMMARY_LOGO_W, pill_h(n_lines))
        _summary_memo["key"], _summary_memo["value"] = key, value
        return value

    def _tinted_logo(src, tint, size):
        """마크를 `tint` 색으로 미리 칠한 사본. 모양(알파)은 그대로, 색만 바뀐다.

        요점은 **sourceAtop(연산자 5)** 이다: 이미 그려진 픽셀의 알파 안쪽에만 색을
        얹으므로 마크의 실루엣이 유지된다. sourceOver 로 칠하면 사각형 전체가 덮인다.

        NSBezierPath 에는 fillWithOperation_ 이 없다 — NSRectFillUsingOperation 을 쓴다.
        """
        out = NSImage.alloc().initWithSize_(NSMakeSize(size, size))
        rect = NSMakeRect(0, 0, size, size)
        out.lockFocus()
        try:
            src.drawInRect_fromRect_operation_fraction_respectFlipped_hints_(
                rect, NSZeroRect, 2, 1.0, True, None)       # 2 = sourceOver
            hexcolor(tint).set()
            NSRectFillUsingOperation(rect, 5)               # 5 = sourceAtop
        finally:
            out.unlockFocus()
        return out

    def summary_logo_image(provider, _cache={}):
        """제공자 마크(NSImage) 또는 None. 번들/소스 양쪽에서 같은 파일을 읽는다.

        openai.svg 는 fill="currentColor" 라 색을 우리가 정해야 한다 — 안 정하면 기본값인
        검정으로 래스터화되고, 어두운 필 배경에서 그대로 사라진다. Claude 마크는 자체
        컬러를 갖고 있어 이 비대칭이 생긴다. **어떤 테스트도 이걸 못 잡는다** — 한쪽 마크만
        조용히 안 보이는 번들이 나갈 수 있고, 실제로 그 상태였다.

        **그리는 자리에서 칠하려고 하면 안 된다.** 한때 여기서 setTemplate_(True) 를 켜고
        draw 직전에 hexcolor(tint).set() 을 했는데 **둘이 합쳐서 아무 일도 하지 않았다**:
        template 플래그는 NSButton/NSImageView 같은 셀이 그릴 때 해석하는 것이라 직접
        그리기 경로에서는 무시되고, 컨텍스트의 fill color 는 도형에만 적용되지 비트맵
        합성에는 적용되지 않는다. 픽셀을 세어 확인했다 — 틴트를 건 경우와 아예 안 건
        경우의 색 분포가 바이트 단위로 같았고, 둘 다 (0,0,0) 검정이었다.
        그래서 **미리 칠한 사본**을 만들어 둔다(_tinted_logo).

        칠한 사본을 캐시하는 것도 요점이다 — 필은 20 Hz 로 다시 그려지고, 매 프레임
        lockFocus 를 반복할 이유가 없다. 틴트가 선언된 제공자만 사본을 만든다.

        캐시를 **기본 인자로** 들고 있는 이유: 이 함수는 run_gui 안의 중첩 함수라 창 없이
        구동하려면 하네스가 소스에서 꺼내 와야 하고, 하네스는 함수만 꺼내 온다. 캐시를
        바깥 이름으로 두면 꺼내 온 함수가 NameError 로 죽어서, 실제 배포된 화면을 결정한
        이 층이 영영 시험 밖에 남는다. 캐시는 이 함수의 것이므로 이 함수가 들고 있는다.
        """
        if provider in _cache:
            return _cache[provider]
        img = None
        name = SUMMARY_LOGO_FILES.get(provider)
        if name:
            try:
                path = bundled_logo_path(name)
                if path:
                    img = NSImage.alloc().initWithContentsOfFile_(path)
                if img is not None:
                    img.setSize_(NSMakeSize(SUMMARY_LOGO_MARK, SUMMARY_LOGO_MARK))
                    tint = SUMMARY_LOGO_TINT.get(provider)
                    if tint:
                        img = _tinted_logo(img, tint, SUMMARY_LOGO_MARK)
            except Exception as exc:
                _dbg("logo: load failed", provider, type(exc).__name__)
                img = None
        _cache[provider] = img
        return img

    def draw_summary_logo(provider, left, cy):
        """필 왼쪽에 마크 한 개. 색은 이미 사본에 들어 있으므로 여기서는 칠하지 않는다.

        파일이 없으면 조용히 건너뛴다 — 마크가 없다고 수치를 못 보여 줄 이유는 없고,
        들여쓰기는 그대로라 정렬도 깨지지 않는다.
        """
        img = summary_logo_image(provider)
        if img is None:
            return
        rect = NSMakeRect(left, cy - SUMMARY_LOGO_MARK / 2.0,
                          SUMMARY_LOGO_MARK, SUMMARY_LOGO_MARK)
        try:
            img.drawInRect_fromRect_operation_fraction_respectFlipped_hints_(
                rect, NSZeroRect, 2, 1.0, True, None)       # 2 = sourceOver
        except Exception as exc:
            _dbg("logo: draw failed", provider, type(exc).__name__)

    def _draw_runs(runs, fonts_by_kind, fallback, x, w, cy):
        """run 들을 **왼쪽 정렬**로, 세로는 cy 를 중심으로 그린다. x 는 글자 자리의 왼쪽 끝.

        예전에는 `cx = x + (w - total) / 2` 로 가운데 정렬했고, 그게 마크와 글자의 관계를
        깨뜨렸다: 마크는 줄 왼쪽에 고정인데 글자는 줄마다 폭이 달라 시작점이 제각각
        움직였고, **가장 긴 줄에서만 우연히 맞아 보였다.** 짧은 줄일수록 안쪽으로 떠서
        마크에서 멀어진다.

        정렬에는 기준점이 있어야 한다. 제공자 줄의 기준점은 마크고, 마크 없는 전역 상태
        줄의 기준점은 필의 왼쪽 안쪽 끝이다 — **둘 다 왼쪽이다.** 그래서 규칙을 둘로
        나누지 않았다("제공자 줄은 왼쪽, 전역 줄은 가운데"는 근거를 매번 다시 대야 한다).
        전역 줄이 혼자 있을 때는 필이 그 줄에 맞춰 잡히므로 가운데와 왼쪽이 픽셀까지 같고,
        전역 줄이 제공자 블록과 함께 있을 때는(예: Claude 는 토큰 만료 안내, Codex 는 수치)
        가운데 정렬이 그 줄만 블록에서 어긋나게 만든다. 왼쪽이 어느 경우에도 나쁘지 않다.

        w 는 글자 자리의 폭이다. 지금은 위치 계산에 쓰지 않지만 호출자가 주는 '이만큼
        쓸 수 있다'는 사실이라 남긴다 — 넘치는 줄을 다루게 되면 여기가 그 자리다.
        """
        parts = [astr(text, fonts_by_kind.get(kind, fallback)) for text, kind in runs]
        cx = x
        for p in parts:
            sz = p.size()
            p.drawAtPoint_(NSMakePoint(cx, cy - sz.height / 2))
            cx += sz.width

    def draw_summary_pill():
        """요약 필: 펫에 붙은 둥근 필. 첫 줄 = 라벨(잔여량 색)+수치(출처 색), 둘째 줄 = 리셋 시각(보조색).

        **여기서는 아무것도 자르지 않는다.** 줄을 나누는 일은 전부 summary_lines 가 이미
        끝냈고(roam_summary_text 경유), 그린 뒤에 다시 재는 곳이 있으면 그게 곧 잘림선이
        된다 — Codex 행이 화면에 닿지 못하던 원인이 정확히 이 자리의 roam_fit_runs 였다.

        제공자 블록마다 왼쪽에 마크를 그리고 그 제공자의 **모든 줄**을 마크 폭만큼
        들여쓴다. 접혀서 생긴 이어지는 줄도 같은 들여쓰기라 세로로 맞는다. 마크는 run 이
        아니라 들여쓰기이므로 폭 계산(summary_lines)과 그리기가 같은 약속을 쓴다.
        """
        pill = view.pillRect()
        if not pill:
            return
        x, y, w, h = pill
        blocks, _tw, _th = roam_summary_text()
        # 말풍선(TOK-118)인지는 그릴 줄이 말한다(run 종류 "bubble") — 이 함수는 창 없는 시험이 손으로 만든 스코프에서 돈다.
        is_bubble = any(k == "bubble" for _pid, lines in blocks for line in lines for _t, k in line)
        if is_bubble:
            # 말풍선(TOK-118): 밝은 바탕 + 펫 쪽으로 꼬리. 꼬리는 펫과 필 사이 틈(GAP) 안에 그린다.
            hexcolor(BUBBLE_BG).set()
            NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                NSMakeRect(x, y, w, h), SUMMARY_RADIUS, SUMMARY_RADIUS).fill()
            px, py = view.petOrigin()
            tx = (x + w - SUMMARY_RADIUS - 8) if px >= x + w / 2.0 else (x + SUMMARY_RADIUS + 8)
            above = y + h <= py + 1
            # 보이는 영역을 아는 뷰면 꼬리는 펫의 보이는 중심을 가리킨다(필 모서리 곡선 안쪽으로 제한).
            # 필이 스프라이트 칸의 투명 여백과 겹칠 수 있어 위/아래도 칸이 아니라 보이는 영역으로 가른다.
            vis_rect = getattr(view, "petVisibleRect", None)
            vis = vis_rect() if vis_rect is not None else None
            if vis:
                tx = min(max(vis[0] + vis[2] / 2.0, x + SUMMARY_RADIUS + 8), x + w - SUMMARY_RADIUS - 8)
                above = y + h / 2.0 <= vis[1] + vis[3] / 2.0
            tail = NSBezierPath.bezierPath()
            if above:                    # 필이 펫 위(flipped: 작은 y) → 아래로 꼬리
                tail.moveToPoint_(NSMakePoint(tx - 5, y + h - 0.5))
                tail.lineToPoint_(NSMakePoint(tx, y + h + GAP - 1))
                tail.lineToPoint_(NSMakePoint(tx + 5, y + h - 0.5))
            else:                        # 필이 펫 아래 → 위로 꼬리
                tail.moveToPoint_(NSMakePoint(tx - 5, y + 0.5))
                tail.lineToPoint_(NSMakePoint(tx, y - GAP + 1))
                tail.lineToPoint_(NSMakePoint(tx + 5, y + 0.5))
            tail.closePath()
            tail.fill()
        else:
            C_PILL.set()
            NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                NSMakeRect(x, y, w, h), SUMMARY_RADIUS, SUMMARY_RADIUS).fill()
        rows = [(pid, line) for pid, lines in blocks for line in lines]
        if not rows:
            return
        indented = x + PILL_PAD + SUMMARY_LOGO_W
        indented_w = w - 2 * PILL_PAD - SUMMARY_LOGO_W
        top = y + (h - len(rows) * SUMMARY_LINE_H) / 2.0
        seen = set()
        for i, (pid, line) in enumerate(rows):
            cy = top + i * SUMMARY_LINE_H + SUMMARY_LINE_H / 2.0
            # pid 가 None 이면 전역 줄이다 — 마크도 들여쓰기도 없고 필 전체 폭을 쓴다.
            text_x = indented if pid is not None else x + PILL_PAD
            text_w = indented_w if pid is not None else w - 2 * PILL_PAD
            if pid is not None and pid not in seen:   # 마크는 제공자의 첫 줄에만
                seen.add(pid)
                draw_summary_logo(pid, x + PILL_PAD, cy)
            # 리셋 줄은 **작은 글꼴 + dim 색** 둘 다다. 색만으로는 위계가 약해서 리셋
            # 줄이 게이지 줄만큼 눈을 끈다(실제 화면에서 그랬다). 줄 높이는 그대로 두어
            # pill_h(줄 수) 계약을 지킨다 — 16pt 줄상자 안의 9.5pt 글자는 보통 행간이다.
            # summary_sub_line 과 같은 판정. 이 함수는 창 없는 시험이 손으로 만든 스코프에서 돌므로 새 전역을
            # 부르지 않고 글자로 적는다(SUMMARY_SUB_KINDS 와 같은 두 종류).
            if all(kind in ("sub", "sub_hi") for _t, kind in line):
                _draw_runs(line, F_SUMMARY_SUB_BY_KIND, F_SUMMARY_SUB, text_x, text_w, cy)
            else:
                _draw_runs(line, F_SUMMARY_BY_KIND, F_SUMMARY, text_x, text_w, cy)

    def roam_apply_display(phase):
        """표시 모드 → crop/rect → 실제 창 크기·원점. 경로·집은 건드리지 않는다 → 다시 그릴지."""
        disp = state.get("roam_display")
        if disp is None:
            return False
        mode = disp.mode(phase, state["show_panel"])
        # 승인 대기·끝남이 새로 보이면 접어 둔 필도 잠시 펼친다(도착 요약과 같은 모양, WAIT_PEEK_SEC).
        if (mode == DISPLAY_FOLDED and phase not in ("out", "jump", "follow")
                and (state.get("wait_peek_until", 0.0) > _time.monotonic()
                     or (state.get("bubble_summary") or (lambda: None))())):   # 말풍선(TOK-118)도 접힌 필을 펼친다
            mode = DISPLAY_SUMMARY
        text_w, text_h = (roam_summary_text()[1:] if mode != DISPLAY_FOLDED else (0.0, SUMMARY_H))
        w_, h_ = roam_env()
        # 보이는 영역 훅이 있으면 버튼·필이 그것을 기준으로 놓이고, 필은 화면 안으로 밀린다(pill_room).
        # 훅이 없는 스코프(창 없는 시험)에서는 인자를 더하지 않는다 — 예전 호출 그대로다.
        vis_hook, room_hook = state.get("pet_visible"), state.get("pill_room")
        if (vis_hook is not None and state.get("dragging") and state.get("roam_rects")
                and mode == state.get("roam_mode")):
            # 끄는 동안에는 배치를 다시 잡지 않는다. 화면 중앙선을 넘어 버튼이 반대편으로 가거나 필이
            # 화면 끝에서 밀리면 crop 이 바뀌어 실제 창의 원점이 움직이는데, 끌기는 창 안의 누른
            # 자리를 기준으로 계산하므로 그 순간 펫이 튄다. 놓은 뒤 첫 틱이 새 자리로 다시 놓는다.
            return False
        extra = {}
        if vis_hook is not None:
            extra["visible"] = vis_hook()
            if room_hook is not None and mode != DISPLAY_FOLDED:
                extra["room"] = room_hook()
        lay = roam_frame(roamer.pos, mode, view.petOnRight(), view.petOnBottom(),
                         w_, h_, PW, PH, pill_band(), g["scale"], text_w, text_h, **extra)
        crop = tuple(lay["crop"])
        changed = crop != state.get("roam_crop") or mode != state.get("roam_mode")
        if changed:
            # 변경 '직전' 실제 창의 논리 중심(옛 crop 으로 역산)을 기준으로 새 crop 을 놓는다.
            # roamer.pos 가 아니다: 드래그·clamp·필 행 수 변경처럼 창이 밖에서 움직인 뒤에
            # roamer.pos 로 되돌리면 사용자의 이동이 지워진다. 트립 중엔 두 값이 같다.
            center = window_center()
        state["roam_mode"] = mode
        state["roam_crop"] = crop
        state["roam_rects"] = lay
        if changed:
            place_window_center(center)
        return changed

    def _reduce_motion():
        try:
            ws = NSWorkspace.sharedWorkspace()
            return bool(ws.accessibilityDisplayShouldReduceMotion())
        except Exception:
            return False

    def roam_resync():
        """창 크기가 바뀐 뒤(크기 조절·필 행 수·펫 교체): 크기 변경도 조작이다.

        외접원 반지름을 새 크기로 갱신하고, 하던 이동은 그 자리에서 접는다. 나가
        있으면 상태기계의 자리(pos)가 기준이고, 집이면 새 창 중심이 집이다. 어느
        쪽이든 창 전체가 화면 안에 남도록 중심을 허용 범위로 들인 뒤 창을 놓는다.
        """
        w_, h_ = roam_env()
        roamer.radius = math.hypot(w_ / 2, h_ / 2)
        now = _time.monotonic()
        cx, cy = roamer.pos if roamer.away else window_center()
        x0, y0, x1, y1 = roam_current_bounds()      # 점프로 다른 화면에 있으면 그 화면 기준
        if x0 <= x1 and y0 <= y1:
            cx, cy = min(max(cx, x0), x1), min(max(cy, y0), y1)
        if roamer.away:
            roamer.release(now, (cx, cy), False)     # 그 자리 정지 + pos 동기화, 집은 그대로
        else:
            roamer.set_home((cx, cy), now)
        place_window_center((cx, cy))

    def roam_apply_effect(now, effect):
        """점프의 출발/착지 효과를 창 alpha 로 그린다. takeoff: 1 → 0.15 (jump_prep_s 동안),
        landing: 0.15 → 1 (jump_land_s 동안), 그 외(정상 완료·모든 취소 tick)엔 1 로 복원.
        값이 바뀔 때만 창을 건드린다 — 효과가 없던 tick 에는 호출이 없다."""
        fx = roam_clock.setdefault("fx", {"effect": None, "since": now, "alpha": 1.0})
        if effect != fx["effect"]:
            fx["effect"], fx["since"] = effect, now
        if effect == "takeoff":
            f = min(1.0, (now - fx["since"]) / max(roamer.cfg["jump_prep_s"], 1e-6))
            alpha = 1.0 - 0.85 * f
        elif effect == "landing":
            f = min(1.0, (now - fx["since"]) / max(roamer.cfg["jump_land_s"], 1e-6))
            alpha = 0.15 + 0.85 * f
        else:
            alpha = 1.0
        if abs(alpha - fx["alpha"]) > 1e-3:
            fx["alpha"] = alpha
            win.setAlphaValue_(alpha)

    def roam_tick():
        """Roamer 한 step 을 돌리고 창/애니메이션에 반영한다 → 다시 그릴지."""
        now = _time.monotonic()
        if now - roam_clock["rm_at"] >= 1.0:        # Reduce Motion 은 1 Hz 만 읽는다
            roam_clock["rm_at"] = now
            state["reduce_motion"] = _reduce_motion()
        enabled = bool(RUNTIME.get("roam")) and not state["reduce_motion"]
        # 남의 override(인사·점프·드래그 달리기)가 재생 중이면 출발하지 않고, 이동 중이면 선다
        blocked = (bool(state["hover"]) or (state["override"] is not None
                                            and state["override"] != state["roam_anim"])
                   or bool((state.get("wait_counts") or (0, 0))[0])    # 승인 대기 중엔 돌아다니지 않는다
                   or bool((state.get("bubble_summary") or (lambda: None))()))   # 말하는 동안(TOK-118)도 서 있는다
        busy = (bool(ui.get("panel")) or bool(state["menu_open"])
                or bool(state["roam_hold"]) or bool(spike_info(state["stats"])))
        state["roam_hold"] = False
        gap = now - roam_clock.get("last", now)
        roam_clock["last"] = now
        mp = NSEvent.mouseLocation()
        out = roamer.step(now, (mp.x, mp.y), roam_bounds(), enabled=enabled,
                          dragging=bool(state["dragging"]), blocked=blocked, busy=busy,
                          screens=roam_screens())
        roam_apply_effect(now, out.effect)
        disp = state.get("roam_display")
        if disp is not None:
            # 표시 계층: 걷는 동안 접기, 구경 도착 요약, 자연 완료·명시적 중단 시 그 자리에서 평소 선택 복원.
            # hover(blocked)·dragging 은 중단이 아니다 — 요약을 펼치려면 커서를 올려야 한다.
            disp.note(out.phase, roamer.kind, out.away,
                      interrupted=(not enabled) or busy or gap > roamer.cfg["gap_s"],
                      enabled=enabled, settled=roamer.settled)
        dirty = False
        if out.moved:
            if state["roam_layout"] is None:
                # 창을 옮기기 '전'의 배치를 고정한다 — 이동 중 중앙선을 넘어도 펫이 튀지 않게.
                # 수동 드래그(mouseUp_)만 이 고정을 푼다.
                state["roam_layout"] = (view.petOnRight(), view.petOnBottom())
            place_window_center(out.pos)
            dirty = True
        if roam_apply_display(out.phase):
            dirty = True
        if out.anim != state["roam_anim"]:
            if out.anim is not None:
                set_override(out.anim, sticky_flag=True)
            elif state["override"] == state["roam_anim"]:
                clear_sticky()                       # 우리가 켠 것만 끈다
            state["roam_anim"] = out.anim
            dirty = True
        return dirty

    # ── Claude Code 세션 알림(TOK-95) — 훅이 보낸 신호를 메모리 판(WaitBoard)에 받고, 0.5초마다 읽는다 ──
    wait_board = WaitBoard()
    state["wait_counts"] = (0, 0)
    state["wait_summary"] = lambda: wait_summary_segment(*(state.get("wait_counts") or (0, 0)))
    # 말풍선(TOK-118) — 필 자리에 몇 초 대신 그리는 한 줄(roam_summary_text 가 이 훅으로 읽는다)
    state["bubble_summary"] = lambda: bubble_segment(state, _time.monotonic())
    # 토큰 소비 기록·판정(TOK-118) — 워커가 이 훅으로만 부른다(창 없는 시험의 state 에는 없다)
    state["usage_burn"] = lambda rows, codex_entries, now_utc: burn_refresh_step(
        BURN_STATE, state, rows, codex_entries, now_utc,
        can_speak=not bubble_segment(state, _time.monotonic()))
    # 우클릭 메뉴 맨 위의 폴더 이름(TOK-115) — 메뉴를 열 때만 판에 묻는다. 이름은 판(메모리)에만 있다.
    state["wait_folders"] = lambda: wait_folder_menu_titles(wait_board.waiting_folders(
        _time.monotonic(), wait_on=session_alerts_on(RUNTIME)[0]))

    # 이벤트 말풍선(TOK-176) — 기간 동안 "산타 펫 받으러 가기". 누르면 브라우저가 이벤트 페이지를 연다(앱은 접속하지 않는다).
    def event_go(medium="bubble"):
        event_bubble_go(cfg, time.time(), lambda url: subprocess.Popen(["/usr/bin/open", url]), medium)
    state["event_go"] = event_go
    state["event_menu"] = lambda: event_santa_menu_on(time.time())

    def event_tick():
        """이벤트 말풍선을 띄울 차례면 띄우고 손을 흔든다 → 다시 그릴지."""
        if not event_bubble_step(state, cfg, time.time(), _time.monotonic(), hover=bool(state.get("hover"))):
            return False
        if state["override"] is None or state["override"] == state.get("roam_anim"):
            set_override("waving")
        return True

    def _visible_sessions():
        on_wait, on_done = session_alerts_on(RUNTIME)
        return wait_board.sessions(_time.monotonic(), done_on=on_done, wait_on=on_wait)

    def session_unknown():
        """갈 곳을 못 찾았다 — 엉뚱한 세션으로 가는 대신 말풍선으로 알린다(TOK-127)."""
        AppHelper.callAfter(lambda: (bubble_show(state, t("sess_where_unknown"), _time.monotonic()),
                                     state.__setitem__("repaint", True)))

    def session_start(one):
        threading.Thread(target=lambda: session_go(one, locate=wait_session_place, unknown=session_unknown),
                         daemon=True, name="session-go").start()

    def session_alert(res, now):
        """새로 답을 기다리거나 끝난 세션 → 말풍선 한 번(TOK-118). 여럿이면 하나로 묶는다 → 띄웠는가."""
        if not (res.get("new_wait") or res.get("new_done")):
            return False
        folder = {r["sid"]: r["folder"] for r in _visible_sessions()}
        text = session_bubble_text([folder.get(sid) for sid in res.get("new_wait") or ()],
                                   [folder.get(sid) for sid in res.get("new_done") or ()])
        if not text:
            return False
        bubble_show(state, text, now, kind="sessions")
        return True
    state["session_alert"] = session_alert

    def session_jump():
        """필의 대기·완료나 세션 말풍선을 눌렀다 → 하나면 그 세션으로, 여럿이면 목록(TOK-118).
        데려가는 일(osascript·orca)은 권한 창이 뜰 수 있어 데몬 스레드에서, 안 되면 메인 스레드에서 목록."""
        plan = session_jump_plan(_visible_sessions())
        if plan is None:
            return
        if plan[0] == "list":
            AppHelper.callAfter(show_session_list, plan[1])
            return
        one = plan[1]

        # 하나면 목록 없이 바로 그 세션으로(TOK-120). 갈 곳이 없으면 session_go 가 이유를 로그에 남긴다.
        session_start(one)
    state["session_jump"] = session_jump
    session_pick = {"rows": []}

    def show_session_list(rows):
        """세션 목록 메뉴(폴더 · 상태 · 얼마 전) — 고르면 그 세션으로."""
        session_pick["rows"] = list(rows)
        m = build_session_menu(rows, handler, _time.monotonic())
        pr = view.pillRect()
        at = NSMakePoint(pr[0], pr[1]) if pr else NSMakePoint(0, 0)
        state["menu_open"] = True
        try:
            m.popUpMenuPositioningItem_atLocation_inView_(None, at, view)
        finally:
            state["menu_open"] = False
            state["roam_hold"] = True

    def session_pick_row(i):
        rows = session_pick["rows"]
        if 0 <= i < len(rows):
            session_start(rows[i])

    def wait_tick():
        """판 → 필 개수·손 흔들기·점프·잠시 펼치기. 켜져 있을 때만 받는다 → 다시 그릴지."""
        on_wait, on_done = session_alerts_on(RUNTIME)
        now = _time.monotonic()
        wait_hooks_recheck(state, RUNTIME, now)      # 새 Orca 프로필·옛 훅 줄(TOK-127) — 뒤에서
        if on_wait or on_done:
            if state.get("wait_sock") is None and now >= state.get("wait_retry_at", 0.0):
                state["wait_sock"] = start_wait_listener(wait_board)
                if state["wait_sock"] is None:
                    state["wait_retry_at"] = now + 60.0     # 포트가 바쁘다 — 1분 뒤 다시
        elif state.get("wait_sock") is not None:
            try:
                state["wait_sock"].close()
            except OSError:
                pass
            state["wait_sock"] = None
            wait_board.clear()                              # 끄면 센 것도 버린다(메모리뿐이다)
        st = wait_board.step(now, done_on=on_done, wait_on=on_wait)
        counts = (st["wait"], st["done"])
        dirty = counts != state.get("wait_counts")
        state["wait_counts"] = counts
        alert = state.get("session_alert")
        if alert is not None and alert(st, now):
            dirty = True
        if st["wave"] or st["jump"]:
            state["wait_peek_until"] = now + WAIT_PEEK_SEC
            if state["override"] is None or state["override"] == state.get("roam_anim"):
                set_override("jumping" if st["jump"] and not st["wave"] else "waving")
            dirty = True
        return dirty

    def _regeom():
        """필 폭이 바뀌었을 때 논리 창을 새 크기로 맞춘다. set_scale 의 크기 반영과 같은 춤이다."""
        nonlocal PW, PH, W, H
        # 줄 수도 여기서 g 로 옮긴다. 어댑터는 state 에만 쓰고(그쪽은 창 없이 시험된다)
        # 기하가 읽는 곳은 g 하나로 둔다 — 두 곳이 같은 수를 들고 있으면 갈라진다.
        lines = state.get("summary_lines_n") or 2
        if not g.pop("pill_w_dirty", False) and g.get("lines") == lines:
            return False
        g["lines"] = lines
        lx, ly = roam_logical_origin()
        old_w = roam_env()[0]
        PW, PH, W, H = geom()
        if state.get("pet_visible") is not None:
            lx += (old_w - W) / 2.0             # 펫은 논리 창 가로 중심에 있다 — 중심을 지킨다
        win.setFrame_display_(NSMakeRect(lx, ly, W, H), True)
        view.setFrame_(NSMakeRect(0, 0, W, H))
        roam_env_update()
        roam_resync()
        return True

    # ── 크기 조절 ──
    def set_scale(value):
        nonlocal PW, PH, W, H
        new = max(0.3, min(2.0, value))
        if abs(new - g["scale"]) < 1e-4:
            return
        g["scale"] = new
        lx, ly = roam_logical_origin()      # 실제 창이 접혀 있어도 논리 full 창 기준
        old_w = roam_env()[0]
        PW, PH, W, H = geom()
        if state.get("pet_visible") is not None:
            lx += (old_w - W) / 2.0             # 펫은 논리 창 가로 중심에 있다 — 중심을 지킨다
        win.setFrame_display_(NSMakeRect(lx, ly, W, H), True)
        view.setFrame_(NSMakeRect(0, 0, W, H))
        view.setNeedsDisplay_(True)
        cfg["scale"] = round(g["scale"], 3)
        merge_config_updates({"scale": cfg["scale"]})      # 이 경로가 가진 키만
        roam_env_update()
        roam_resync()

    # ── 펫 교체 (라이브) ──
    def set_pet(pet_id):
        nonlocal PW0, PH0, PW, PH, W, H
        p = next((x for x in discover_pets() if x["id"] == pet_id), None)
        if not p:
            return
        nf = load_pet_frames(p["dir"])
        if nf is None:                          # 깨진 펫이면 조용히 무시
            return
        frames.clear()
        frames.update(nf)                       # PetView/Ticker가 참조하는 dict를 제자리 갱신
        g["vis_box"] = pet_frames_visible_box(frames)   # 새 펫의 보이는 영역 — 여기서만 다시 잰다
        sz2 = frames["idle"][0].size()
        PW0 = int(sz2.width // PET_SCALE_DOWN)
        PH0 = int(sz2.height // PET_SCALE_DOWN)
        lx, ly = roam_logical_origin()          # 실제 창이 접혀 있어도 논리 full 창 기준
        top = ly + roam_env()[1]                # 상단 고정한 채 크기만 갱신
        old_w = roam_env()[0]
        PW, PH, W, H = geom()
        if state.get("pet_visible") is not None:
            lx += (old_w - W) / 2.0             # 펫은 논리 창 가로 중심에 있다 — 중심을 지킨다
        win.setFrame_display_(NSMakeRect(lx, top - H, W, H), True)
        view.setFrame_(NSMakeRect(0, 0, W, H))
        state["frame"] = 0                      # 애니메이션 처음부터
        state["elapsed"] = 0.0
        view.setNeedsDisplay_(True)
        ok, merged = merge_config_updates({"pet": pet_id})  # 이 경로가 가진 키만
        if ok:                                  # 메모리 cfg 도 디스크와 맞춘다
            cfg.clear()
            cfg.update(merged)
        else:
            cfg["pet"] = pet_id
        roam_env_update()
        roam_resync()

    def open_user_pets_dir():
        try:
            os.makedirs(USER_PETS_DIR, exist_ok=True)
            _write_pets_readme(USER_PETS_DIR)   # 포맷 안내 + 예시 pet.json (없을 때만)
        except Exception:
            pass
        subprocess.Popen(["/usr/bin/open", USER_PETS_DIR])

    # ── 설정 창 ──
    # ── AI 연결: 세 CLI 의 설치·로그인(계약 v7-I). 진행 상태는 제공자마다 job 하나, 취소는 Event 하나 ──
    ai_jobs = {p: new_ai_job() for p in CLI_PROVIDERS}
    ai_cancel = {p: threading.Event() for p in CLI_PROVIDERS}

    def ai_done(_result):
        """설치·로그인이 끝났다(워커 스레드) — 바로 사용량을 다시 받고 화면을 고친다."""
        state["repaint"] = True
        try:
            ticker.performSelectorOnMainThread_withObject_waitUntilDone_("refresh:", None, False)
        except Exception as e:
            _dbg("ai connect: refresh not requested", type(e).__name__)

    def ai_idle(provider):
        """그 제공자의 설치·로그인이 돌고 있지 않은가. 도는 중에는 취소 깃발을 지우지 않는다 — 방금 누른
        [취소]가 지워져 받기·로그인이 계속된다."""
        return ai_jobs[provider].get("phase") not in ("download", "verify", "login")

    def ai_connect_click(provider):
        """"AI 연결" 줄의 버튼 — 돌고 있으면 [취소], 아니면 [설치]/[로그인]/[다시 시도]."""
        if not ai_idle(provider):
            ai_cancel[provider].set()
            return
        ai_cancel[provider].clear()
        start_ai_connect(provider, ai_jobs[provider], cancel=ai_cancel[provider].is_set, done=ai_done)
        ai_rows_refresh()

    def ai_rows_refresh():
        """열려 있는 설정 창의 "AI 연결" 세 줄을 지금 상태로 고친다(메인 스레드)."""
        rows = ui.get("ai_rows")
        if not rows or not ui.get("panel"):
            return
        for p, w in rows.items():
            if p == "gemini":
                gemini_row_refresh()
            row = ai_connect_row(p, bool(find_cli(p)), cli_logged_in(p), ai_jobs[p],
                                 detail=ai_connect_detail(p))
            status, button, hint = ai_connect_text(row)
            w["status"].setStringValue_(status)
            w["hint"].setStringValue_(hint)
            # 단추는 "AI 연결" 탭이 보일 때만(TOK-116) — 알림 탭 위로 떠오르지 않게
            tabs = ui.get("tabs")
            w["button"].setHidden_(button is None or (tabs is not None and tabs.selectedSegment() != 0))
            if button is not None:
                w["button"].setTitle_(button)

    def open_settings():
        interrupt = state.get("roam_interrupt")   # 설정 창은 명시적 중단: 요약 래치 해제
        if interrupt is not None:
            interrupt()
        if ui.get("panel"):
            ui["panel"].makeKeyAndOrderFront_(None)
            NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
            return
        # 높이 예산: 1366x768 이 최소 지원 화면이고, 메뉴 바(25)와 Dock 을 빼면
        # 세로로 쓸 수 있는 것은 약 673 이다. 타이틀 바까지 더해도 안전하도록
        # 내용 높이는 **656 을 넘기지 않는다.** 제공자 세 구역(Claude Code·Codex·Gemini)이
        # 들어가고(Gemini 는 표시와 게이지만), 보정·한도·고급 창은 2026-10-05 에 없어졌다.
        # 폭: 왼쪽 420 은 예전 그대로(제공자 구역·공통), 오른쪽 400 이 "AI 연결" 구역이다 — 높이 예산을
        # 다 썼기 때문에 아래가 아니라 옆에 둔다.
        # 오른쪽 칸은 "AI 연결"·"알림" 두 탭이다(TOK-116 — 폭 820 유지). 알림 탭의 자리는 코어 표 ALERTS_TAB_LAYOUT.
        PWID, PHT = 820, 652   # 맨 아래 체크(인사)가 y=72 — 저장 버튼(12..42) 위
        panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, PWID, PHT),
            NSWindowStyleMaskTitled | NSWindowStyleMaskClosable,
            NSBackingStoreBuffered, False)
        panel.setTitle_(t("settings_title"))
        # NSPanel 기본값(hidesOnDeactivate=YES)이면 다른 앱으로 전환하는 순간 창이
        # 사라진다(키를 복사하러 브라우저로 가는 것만으로). 게다가 LSUIElement 라 Dock
        # 아이콘이 없어 사라지면 펫을 우클릭하는 것 말고는 되돌릴 길이 없다.
        panel.setHidesOnDeactivate_(False)
        # 창의 수명을 Cocoa 의 '닫으면 release' 에 맡기지 않고 우리가 명시적으로 관리한다 —
        # ui 가 창을 붙잡고 있으므로, 닫힌 뒤 해제된 객체를 가리키는 참조가 남으면 안 된다.
        panel.setReleasedWhenClosed_(False)
        panel.setDelegate_(handler)   # X → windowWillClose_ → close_main_panel
        panel.center()
        cv = panel.contentView()

        def label(text, x, y, w=150, h=20):
            l = NSTextField.alloc().initWithFrame_(NSMakeRect(x, y, w, h))
            l.setStringValue_(text)
            l.setBezeled_(False)
            l.setDrawsBackground_(False)
            l.setEditable_(False)
            l.setSelectable_(False)
            cv.addSubview_(l)
            return l

        def field(x, y, w, value, secure=False):
            cls = NSSecureTextField if secure else NSTextField
            f = cls.alloc().initWithFrame_(NSMakeRect(x, y, w, 22))
            f.setStringValue_(str(value))
            cv.addSubview_(f)
            return f

        def check(title, x, y, w, on):
            b = NSButton.alloc().initWithFrame_(NSMakeRect(x, y, w, 22))
            b.setButtonType_(3)  # 체크박스
            b.setTitle_(title)
            b.setState_(1 if on else 0)
            cv.addSubview_(b)
            return b

        def popup(x, y, w, titles, index):
            pop = NSPopUpButton.alloc().initWithFrame_pullsDown_(
                NSMakeRect(x, y - 3, w, 26), False)
            pop.addItemsWithTitles_(titles)
            pop.selectItemAtIndex_(index)
            cv.addSubview_(pop)
            return pop

        def section(title, show_key, y):
            """구역 제목(굵게)과 같은 줄 오른쪽의 '필에 표시' 체크."""
            head = label(title, 20, y, 150)
            head.setFont_(NSFont.boldSystemFontOfSize_(13))
            return check(t("s_show_in_pill"), 180, y, 220, RUNTIME.get(show_key, True))

        y = PHT - 40
        label(t("s_pet"), 20, y)
        pet_list_s = discover_pets()
        pet_ids = [p["id"] for p in pet_list_s]
        cur_pet = cfg.get("pet") or (pet_ids[0] if pet_ids else None)
        pet_pop = popup(180, y, 220, [p["name"] for p in pet_list_s],
                        pet_ids.index(cur_pet) if cur_pet in pet_ids else 0)

        y -= 34
        label(t("s_language"), 20, y)
        lang_pop = popup(180, y, 160, [LANG_NAMES[c] for c in SUPPORTED_LANGS],
                         SUPPORTED_LANGS.index(L["lang"]))

        gauge_title = {"session": t("s_gauge_session"), "weekly": t("s_gauge_weekly"),
                       "model": t("s_gauge_model"), "credit": t("s_gauge_credit")}

        # ── Claude Code 구역 ──
        y -= 42
        show_claude = section(t("s_sec_claude"), "show_claude", y)
        y -= 30
        label(t("s_data_source"), 20, y)
        mode = popup(180, y, 220, [t("s_mode_sub"), t("s_mode_api")],
                     1 if RUNTIME["mode"] == "api" else 0)
        y -= 30
        label(t("s_gauges"), 20, y)
        chosen = set(RUNTIME.get("claude_gauges") or [])
        claude_g = {}
        for n, g in enumerate(CLAUDE_GAUGES):
            # 2열 × 2행 — 네 이름이 어느 로케일에서도 120pt 안에 들어간다
            gx, gy = 180 + (n % 2) * 120, y - (n // 2) * 24
            claude_g[g] = check(gauge_title[g], gx, gy, 116, g in chosen)
        y -= 54
        label(t("s_admin_key"), 20, y)
        f_key = field(180, y - 2, 220, RUNTIME.get("admin_key", ""), secure=True)
        y -= 30
        label(t("s_budget"), 20, y)
        f_bud = field(180, y - 2, 90, RUNTIME.get("api_budget") or 0)

        # ── Codex 구역 (같은 모양) ──
        y -= 42
        show_codex = section(t("s_sec_codex"), "show_codex", y)
        y -= 30
        label(t("s_data_source"), 20, y)
        codex_mode = popup(180, y, 220, [t("s_codex_mode_sub"), t("s_codex_mode_api")],
                           1 if RUNTIME.get("codex_mode") == "api" else 0)
        y -= 30
        label(t("s_gauges"), 20, y)
        chosen = set(RUNTIME.get("codex_gauges") or [])
        codex_g = {}
        for n, g in enumerate(CODEX_GAUGES):
            codex_g[g] = check(gauge_title[g], 180 + n * 120, y, 116, g in chosen)
        y -= 30
        label(t("s_openai_key"), 20, y)
        f_okey = field(180, y - 2, 220, RUNTIME.get("openai_admin_key", ""), secure=True)
        y -= 30
        label(t("s_codex_budget"), 20, y)
        f_cbud = field(180, y - 2, 90, RUNTIME.get("codex_budget") or 0)

        # ── Gemini 구역 (표시 + 게이지 셋 — 데이터 출처·키는 없다: agy 에게 묻는다) ──
        y -= 42
        show_gemini = section(t("s_sec_gemini"), "show_gemini", y)
        y -= 30
        label(t("s_gauges"), 20, y)
        gemini_title = {"session": t("s_gauge_session"), "weekly": t("s_gauge_weekly"),
                        "group": t("s_gauge_group")}
        chosen = set(provider_gauges(RUNTIME, "gemini"))
        gemini_g = {}
        for n, g in enumerate(GEMINI_GAUGES):
            # Claude 게이지와 같은 2열 격자 — 셋째 칸은 둘째 줄 왼쪽
            gx, gy = 180 + (n % 2) * 120, y - (n // 2) * 24
            gemini_g[g] = check(gemini_title[g], gx, gy, 116, g in chosen)

        # ── 공통 ──
        y -= 54
        label(t("s_spike_sens"), 20, y)
        m = RUNTIME.get("spike_mult", 1.0)
        sens = popup(180, y, 220, [t("s_sens_high"), t("s_sens_normal"), t("s_sens_low")],
                     0 if m < 0.9 else (2 if m > 1.5 else 1))
        y -= 32
        greet = check(t("s_greet"), 20, y, 380, RUNTIME.get("greet"))

        # ── 오른쪽 칸의 탭 막대(TOK-116) — "AI 연결" | "알림". 누르면 settingsTab_ 이 한쪽 위젯만 보인다 ──
        tab_widgets = {name: [] for name, _key in SETTINGS_TABS}
        bx, by, bw, bh = settings_tab_bar_rect(PHT)
        tabs = NSSegmentedControl.alloc().initWithFrame_(NSMakeRect(bx, by, bw, bh))
        tabs.setSegmentCount_(len(SETTINGS_TABS))
        tab_titles = {"ai_sec": t("ai_sec"), "s_sec_alerts": t("s_sec_alerts")}
        for i, (_name, key) in enumerate(SETTINGS_TABS):
            tabs.setLabel_forSegment_(tab_titles[key], i)
        if tabs.respondsToSelector_("setSegmentDistribution:"):
            tabs.setSegmentDistribution_(2)          # NSSegmentDistributionFillEqually — 칸 폭을 반씩
        tabs.setSelectedSegment_(0)
        tabs.setTarget_(handler)
        tabs.setAction_("settingsTab:")
        cv.addSubview_(tabs)

        # ── AI 연결 탭 — 줄마다 이름·상태·버튼 하나·안내 한 줄. 글자와 버튼은 ai_connect_row 가
        #    정하고 ai_rows_refresh 가 1초마다 고친다. ──
        ax = 440
        ai_rows = {}
        for n, p in enumerate(CLI_PROVIDERS):
            top = PHT - 78 - n * AI_ROW_PITCH
            name = label(AI_PROVIDER_NAMES[p], ax, top, 230)
            name.setFont_(NSFont.boldSystemFontOfSize_(12))
            status_l = label("", ax, top - 24, 240)
            btn = NSButton.alloc().initWithFrame_(NSMakeRect(820 - 130, top - 16, 110, 30))   # AI 칸의 오른쪽 끝(셋째 칸 앞)
            btn.setBezelStyle_(1)
            btn.setTag_(n)
            btn.setTarget_(handler)
            btn.setAction_("aiConnect:")
            cv.addSubview_(btn)
            hint_l = label("", ax, top - 76, 360, 46)
            hint_l.setFont_(NSFont.systemFontOfSize_(11))
            hint_l.setTextColor_(NSColor.secondaryLabelColor())
            hint_l.cell().setWraps_(True)
            # 한글을 낱말 단위로 끊는다(기본은 글자 단위라 "받습니/다" 처럼 갈린다). macOS 11 이상.
            if hint_l.respondsToSelector_("setLineBreakStrategy:"):
                hint_l.setLineBreakStrategy_(0xFFFF)      # NSLineBreakStrategyStandard — 한글 낱말 우선 포함
            ai_rows[p] = {"status": status_l, "button": btn, "hint": hint_l}
            tab_widgets["ai"] += [name, status_l, btn, hint_l]

        # ── 알림 탭(TOK-116) — 리셋 반응·남는 한도·주간 페이스(TOK-92·93·94)와 Claude Code 세션 알림(TOK-95).
        #    자리는 코어 표(settings_tab_rect) 하나에서 읽는다 — Windows 판도 같은 표다. ──
        def at(name):
            return settings_tab_rect(name, PHT)

        def tab_check(title, name, on):
            x, y, w, _h = at(name)
            return check(title, x, y, w, on)

        def tab_label(text, name):
            x, y, w, h = at(name)
            return label(text, x, y, w, h)

        def tab_field(name, value):
            x, y, w, _h = at(name)
            return field(x, y, w, value)

        reset_react = tab_check(t("s_reset_react"), "reset_react",
                                config_bool(RUNTIME.get("reset_react"), True))
        # 리셋 전 남는 한도(TOK-93) — 켜고 끄기와 두 값(몇 시간 전·몇 % 이하)
        leftover = tab_check(t("s_leftover_alert"), "leftover_alert",
                             config_bool(RUNTIME.get("leftover_alert"), True))
        lo_hours_l = tab_label(t("s_leftover_hours"), "leftover_hours_label")
        f_lo_hours = tab_field("leftover_hours",
                               f"{_leftover_number(RUNTIME.get('leftover_hours'), LEFTOVER_HOURS):g}")
        lo_pct_l = tab_label(t("s_leftover_pct"), "leftover_pct_label")
        f_lo_pct = tab_field("leftover_pct",
                             f"{_leftover_number(RUNTIME.get('leftover_pct'), LEFTOVER_PCT):g}")
        # 토큰 소비 말풍선(TOK-118) — 켜고 끄기와 배수
        usage_bubble = tab_check(t("s_usage_bubble"), "usage_bubble",
                                 config_bool(RUNTIME.get("usage_bubble"), True))
        ub_mult_l = tab_label(t("s_usage_bubble_mult"), "usage_bubble_mult_label")
        f_ub_mult = tab_field("usage_bubble_mult", f"{_burn_mult(RUNTIME):g}")
        # Claude Code 세션 알림(TOK-95) — 켤 때만 훅을 넣는다. 넣을 내용을 그대로 보인다
        whead = tab_label(t("s_wait_sec"), "wait_head")
        whead.setFont_(NSFont.boldSystemFontOfSize_(13))
        beta_cb = tab_check(t("s_session_beta"), "session_beta", config_bool(RUNTIME.get("session_beta"), False))
        wait_cb = tab_check(t("s_wait_alert"), "wait_alert", config_bool(RUNTIME.get("wait_alert"), False))
        done_cb = tab_check(t("s_done_alert"), "done_alert", config_bool(RUNTIME.get("done_alert"), False))
        # 자동화(Apple 이벤트)가 거절된 적이 있으면 한 줄 안내(TOK-118) — 터미널 탭까지 가려면 허용이 필요하다
        wnote = tab_label(t("s_auto_hint") if SESSION_AUTOMATION["denied"] else t("s_wait_note", n=len(claude_settings_paths())),
                          "wait_note")
        wnote.setFont_(NSFont.systemFontOfSize_(10))
        wnote.setTextColor_(NSColor.secondaryLabelColor())
        wnote.cell().setWraps_(True)
        if wnote.respondsToSelector_("setLineBreakStrategy:"):
            wnote.setLineBreakStrategy_(0xFFFF)
        wprev = tab_label(wait_hook_preview(), "wait_preview")
        wprev.setFont_(NSFont.monospacedSystemFontOfSize_weight_(8.5, 0.0))
        wprev.setTextColor_(NSColor.secondaryLabelColor())
        wprev.cell().setWraps_(True)
        wprev.setSelectable_(True)
        tab_widgets["alerts"] += [reset_react, leftover, lo_hours_l, f_lo_hours, lo_pct_l, f_lo_pct,
                                  usage_bubble, ub_mult_l, f_ub_mult, whead, beta_cb, wait_cb, done_cb, wnote, wprev]
        for w_ in tab_widgets["alerts"]:
            w_.setHidden_(True)                          # 처음엔 "AI 연결" 탭

        vl = label(f"Token Pet v{APP_VERSION}", 20, 18, 200)
        vl.setTextColor_(NSColor.secondaryLabelColor())

        save_btn = NSButton.alloc().initWithFrame_(
            NSMakeRect(420 - 110, 12, 90, 30))   # 왼쪽 칸의 오른쪽 끝 — 예전 자리 그대로
        save_btn.setTitle_(t("s_save"))
        save_btn.setBezelStyle_(1)
        save_btn.setTarget_(handler)
        save_btn.setAction_("saveSettings:")
        cv.addSubview_(save_btn)

        ui.update({"panel": panel, "mode": mode, "sens": sens, "greet": greet,
                   "key": f_key, "bud": f_bud, "lang": lang_pop,
                   "show_claude": show_claude, "claude_g": claude_g,
                   "show_codex": show_codex, "codex_mode": codex_mode, "codex_g": codex_g,
                   "okey": f_okey, "cbud": f_cbud,
                   "show_gemini": show_gemini, "gemini_g": gemini_g,
                   "ai_rows": ai_rows, "session_beta": beta_cb, "wait_alert": wait_cb, "done_alert": done_cb,
                   "reset_react": reset_react,
                   "usage_bubble": usage_bubble, "usage_bubble_mult": f_ub_mult,
                   "leftover_alert": leftover,
                   "leftover_hours": f_lo_hours, "leftover_pct": f_lo_pct,
                   "tabs": tabs, "tab_widgets": tab_widgets,
                   "pet": pet_pop, "pet_ids": pet_ids})
        ai_rows_refresh()
        panel.makeKeyAndOrderFront_(None)
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)

    def show_settings_tab(index):
        """설정 창 오른쪽 칸의 탭 하나만 보인다(TOK-116). 값은 그대로 — 저장은 숨은 탭의 위젯도 읽는다."""
        groups = ui.get("tab_widgets") or {}
        names = [name for name, _key in SETTINGS_TABS]
        active = names[index] if 0 <= index < len(names) else names[0]
        for name, widgets in groups.items():
            for w_ in widgets:
                w_.setHidden_(name != active)
        if active == "ai":
            ai_rows_refresh()        # 숨어 있던 동안의 단추 표시를 지금 상태로

    # ── 첫 실행 화면 — 쓰는 AI 고르기(TOK-49). 자리는 코어 표 FIRST_RUN_LAYOUT, 판단·저장·차례는 코어 ──
    def open_first_run():
        if ui.get("first_panel"):
            ui["first_panel"].makeKeyAndOrderFront_(None)
            NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
            return
        installed, logged = {}, {}
        for p in CLI_PROVIDERS:
            try:
                installed[p] = bool(find_cli(p))
                logged[p] = bool(cli_logged_in(p))
            except Exception as e:
                _dbg("first run: state read failed", p, type(e).__name__)
                installed.setdefault(p, False)
                logged[p] = False
        picks = first_run_defaults(installed, logged)
        panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, FIRST_RUN_W, FIRST_RUN_H),
            NSWindowStyleMaskTitled | NSWindowStyleMaskClosable,
            NSBackingStoreBuffered, False)
        panel.setTitle_("Token Pet")
        panel.setHidesOnDeactivate_(False)        # LSUIElement — 사라지면 되돌릴 길이 없다(설정 창과 같은 이유)
        panel.setReleasedWhenClosed_(False)
        panel.setDelegate_(handler)               # X → windowWillClose_ → close_first_run(None)
        panel.center()
        cv = panel.contentView()
        checks = {}
        for name, kind, key, *_rest in FIRST_RUN_LAYOUT:
            x, y, w, h = first_run_rect(name)
            if kind == "check":
                b = NSButton.alloc().initWithFrame_(NSMakeRect(x, y, w, h))
                b.setButtonType_(3)               # 체크박스
                b.setTitle_(t(key))
                b.setState_(1 if picks.get(name) else 0)
                cv.addSubview_(b)
                checks[name] = b
            elif kind == "button":
                b = NSButton.alloc().initWithFrame_(NSMakeRect(x, y, w, h))
                b.setBezelStyle_(1)
                b.setTitle_(t(key))
                b.setTarget_(handler)
                b.setAction_("firstRunStart:" if name == "start" else "firstRunLater:")
                if name == "start":
                    b.setKeyEquivalent_("\r")
                cv.addSubview_(b)
            else:
                l = NSTextField.alloc().initWithFrame_(NSMakeRect(x, y, w, h))
                l.setStringValue_(t(key))
                l.setBezeled_(False)
                l.setDrawsBackground_(False)
                l.setEditable_(False)
                l.setSelectable_(False)
                if kind == "head":
                    l.setFont_(NSFont.boldSystemFontOfSize_(15))
                else:
                    l.setFont_(NSFont.systemFontOfSize_(12 if kind == "lead" else 11))
                    l.cell().setWraps_(True)
                    if l.respondsToSelector_("setLineBreakStrategy:"):
                        l.setLineBreakStrategy_(0xFFFF)     # 한글을 낱말 가운데서 끊지 않는다
                    if kind == "note":
                        l.setTextColor_(NSColor.secondaryLabelColor())
                cv.addSubview_(l)
        ui["first_panel"] = panel
        ui["first_checks"] = checks
        ui["first_logged"] = logged
        panel.makeKeyAndOrderFront_(None)
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)

    def close_first_run(chosen):
        """첫 실행 창을 닫는 유일한 경로. chosen=None 은 [나중에]·X — 표시 설정은 그대로, 다시 묻지 않게만 적는다."""
        p = ui.get("first_panel")
        if not p:
            return
        logged = ui.get("first_logged") or {}
        ui["first_panel"] = None
        ui["first_checks"] = None
        ui["first_logged"] = None
        p.setDelegate_(None)
        p.orderOut_(None)
        if not apply_first_run(chosen, cfg, apply_fn=apply_config):
            _dbg("first run: answer not saved")
        state["repaint"] = True
        if chosen is not None:
            queue = first_run_queue(chosen, logged)
            for q in queue:
                ai_cancel[q].clear()
            # 하나씩 차례로 설치·로그인한다. 진행 상황과 [취소]는 설정 창의 "AI 연결" 칸이 보여 준다.
            if start_first_run_connects(queue, ai_jobs, {q: ai_cancel[q].is_set for q in queue},
                                        done=ai_done):
                open_settings()
        ticker.refresh_(None)

    def close_main_panel():
        """설정 창을 닫는 유일한 경로(저장 성공, X 버튼). 창과 참조는 같이 죽는다."""
        p = ui.get("panel")
        if p:
            p.setDelegate_(None)
            p.orderOut_(None)
        ui["panel"] = None        # 다음에 열 때 새 언어로 재구성
        ui["ai_rows"] = None
        ui["tabs"] = None
        ui["tab_widgets"] = None

    def settings_error(msg):
        """저장 실패 안내. 패널은 열어 둔 채, 설정/RUNTIME/state 는 그대로 둔다."""
        a = NSAlert.alloc().init()
        a.setMessageText_(t("s_err_title"))
        a.setInformativeText_(msg)
        a.runModal()

    def save_settings():
        """설정 저장. 검증 → 파일 기록이 모두 성공한 뒤에야 실제로 반영한다.

        후보(candidate)를 따로 만들어 검증하고, 저장까지 성공해야 cfg/RUNTIME/state 를
        건드린다. 실패하면 창은 그대로 열려 있다. 로그는 읽지 않는다 — 역산할 한도가 없다.
        """
        # 위젯에서 '값'만 뽑아 낸다. 검증과 반영은 AppKit 을 모르는
        # plan_settings_save / apply_settings_plan 이 한다 — 그래야 전체
        # 원자성·상태 갱신·창 수명주기를 창 없이도 시험할 수 있다.
        pet_ids = ui.get("pet_ids") or []
        sel_pet = pet_ids[ui["pet"].indexOfSelectedItem()] if pet_ids else None
        prev_pet = cfg.get("pet") or (pet_ids[0] if pet_ids else None)
        form = {
            "pet": sel_pet,
            "lang": SUPPORTED_LANGS[ui["lang"].indexOfSelectedItem()],
            "mode": "api" if ui["mode"].indexOfSelectedItem() == 1 else "sub",
            "api_budget": ui["bud"].stringValue(),
            "spike_mult": [0.5, 1.0, 2.0][ui["sens"].indexOfSelectedItem()],
            "greet": bool(ui["greet"].state()),
            "admin_key": str(ui["key"].stringValue()).strip(),
            "show_claude": bool(ui["show_claude"].state()),
            "claude_gauges": [g for g, b in ui["claude_g"].items() if b.state()],
            "show_codex": bool(ui["show_codex"].state()),
            "codex_mode": "api" if ui["codex_mode"].indexOfSelectedItem() == 1 else "sub",
            "codex_gauges": [g for g, b in ui["codex_g"].items() if b.state()],
            "openai_admin_key": str(ui["okey"].stringValue()).strip(),
            "codex_budget": ui["cbud"].stringValue(),
        }
        # Gemini 위젯은 있을 때만 읽는다 — 없으면 키를 싣지 않고, plan_settings_save 가 저장된 값을
        # 그대로 둔다(창 없는 시험이 만든 가짜 ui 에는 Gemini 위젯이 없다).
        if ui.get("show_gemini") is not None:
            form["show_gemini"] = bool(ui["show_gemini"].state())
        if ui.get("gemini_g"):
            form["gemini_gauges"] = [g for g, b in ui["gemini_g"].items() if b.state()]
        for key in ("session_beta", "wait_alert", "done_alert"):
            if ui.get(key) is not None:
                form[key] = bool(ui[key].state())
        if ui.get("reset_react") is not None:
            form["reset_react"] = bool(ui["reset_react"].state())
        if ui.get("usage_bubble") is not None:
            form["usage_bubble"] = bool(ui["usage_bubble"].state())
            form["usage_bubble_mult"] = ui["usage_bubble_mult"].stringValue()
        if ui.get("leftover_alert") is not None:
            form["leftover_alert"] = bool(ui["leftover_alert"].state())
            form["leftover_hours"] = ui["leftover_hours"].stringValue()
            form["leftover_pct"] = ui["leftover_pct"].stringValue()
        plan, err = plan_settings_save(cfg, form)
        # Claude Code 훅(TOK-95): 설정 파일보다 먼저 고친다. 못 고치면 아무것도 저장하지 않는다 — 같은 거절 경로다.
        # 둘 다 꺼져 있었고 계속 꺼져 있으면 ~/.claude/settings.json 은 열지도 않는다.
        err = err or wait_hooks_save(RUNTIME, plan["updates"])
        if err:
            settings_error(err)     # 창은 열어 둔 채, 아무것도 바뀌지 않았다
            return
        prev_settings = settings_snapshot()
        ok, _merged = apply_settings_plan(plan, cfg, apply_fn=apply_config,
                                          set_pet_fn=set_pet, prev_pet=prev_pet)
        if not ok:
            if wait_hooks_wanted(RUNTIME) != wait_hooks_wanted((plan or {}).get("updates") or {}):
                sync_wait_hooks(wait_hooks_wanted(RUNTIME))  # 설정 저장이 실패했으면 훅도 저장된 설정대로 되돌린다
            settings_error(t("s_err_save"))
            return

        # ── 여기부터가 "성공" — 창을 정리하고 화면에 반영한다 ──
        # 세대를 올려, 저장 전에(옛 설정으로) 시작된 새로고침이 뒤늦게 덮어쓰지 못하게 한다.
        # 예: Codex 를 API 모드로 바꿨는데 옛 패스가 비용 없이 끝나 '조회 중'이 눌러앉는 일.
        gen = begin_refresh_generation(state)
        commit_refresh_result(state, gen, {"repaint": True})
        # 다시 조회해야 하는 바뀜일 때만 캐시를 비운다(settings_cache_resets). 게이지·표시·예산 같은
        # 것은 이미 받은 서버 값으로 다시 그리면 된다 — 저장할 때마다 다시 묻지 않는다.
        reset_oauth, reset_codex = settings_cache_resets(prev_settings, settings_snapshot())
        if reset_oauth:
            _oauth_cache["t"] = 0.0
        if reset_codex:
            _codex_cache["t"] = 0.0
        close_main_panel()
        ticker.refresh_(None)
        view.setNeedsDisplay_(True)

    # ── 메뉴/설정 핸들러 ──
    class Handler(NSObject):
        def openSettings_(self, sender):
            open_settings()

        def sessionPick_(self, sender):
            session_pick_row(int(sender.tag()))

        def settingsTab_(self, sender):
            show_settings_tab(int(sender.selectedSegment()))

        def togglePanel_(self, sender):
            toggle = state.get("roam_toggle")      # 요약 중엔 요약 ↔ 전체, 아니면 평소 선택 반전
            state["show_panel"] = (toggle() if toggle is not None
                                   else not state["show_panel"])
            view.setNeedsDisplay_(True)

        def toggleCreditMoney_(self, sender):
            """크레딧 행을 금액($100.66)으로 볼지 %로 볼지. toggleAutoRecover_ 과 같은 모양.

            선택은 ~/.claude_pet.json 에 남는다 — 바꿨는데 다음 실행에 돌아가 있으면
            바꾼 게 아니다.

            필 문자열을 여기서 바로 다시 만든다. 평소에는 새로고침 워커가 만들지만,
            그 주기는 30초라 누르고 나서 한참 그대로처럼 보인다. 이 핸들러는 어댑터와
            달리 모듈 전역을 그대로 쓸 수 있는 자리다(창 없는 시험이 exec 하는 것은
            roam_summary_text 쪽이다). credit_text 는 memo 키에 있으므로 다음 tick 에
            바로 다시 그려진다.
            """
            value = credit_display_next(RUNTIME.get("credit_display"))
            RUNTIME["credit_display"] = value
            if OAUTH_EXTRA["credit"]:
                state["credit_text"] = credit_row_text(OAUTH_EXTRA["credit"], value)
            ok, merged = merge_config_updates({"credit_display": value})
            if ok:
                cfg.clear()
                cfg.update(merged)
            else:
                cfg["credit_display"] = value

        def toggleAutoRecover_(self, sender):
            """토큰 자동 갱신·복구 켜기/끄기.

            선택은 ~/.claude_pet.json 에 남는다 — 껐는데 다음 실행에 다시 켜져 있으면
            끈 게 아니다. toggleRoam_ 과 같은 모양으로 이 경로가 가진 키만 얹는다.
            """
            value = not RUNTIME.get("auto_recover")
            RUNTIME["auto_recover"] = value
            ok, merged = merge_config_updates({"auto_recover": value})
            if ok:
                cfg.clear()
                cfg.update(merged)
            else:
                cfg["auto_recover"] = value

        def toggleRoam_(self, sender):
            # 우클릭 체크 항목. 끄면 다음 틱에 그 자리에서 선다(집으로 되돌리지 않는다).
            value = not RUNTIME.get("roam")
            RUNTIME["roam"] = value
            ok, merged = merge_config_updates({"roam": value})   # 이 경로가 가진 키만
            if ok:
                cfg.clear()
                cfg.update(merged)
            else:
                cfg["roam"] = value

        def toggleAutostart_(self, sender):
            # 우클릭 체크 항목. 결정은 autostart_toggle 이 하고, 여기서는 결과를 알릴
            # 뿐이다. 설정 파일에는 아무것도 쓰지 않는다 — 다음에 메뉴를 열면 OS 에서
            # 다시 읽는다.
            new_state, err = autostart_toggle(*autostart_current())
            if err:
                a = NSAlert.alloc().init()
                a.setMessageText_(t("autostart_title"))
                a.setInformativeText_(t("autostart_fail"))
                a.setAlertStyle_(2)                      # NSAlertStyleCritical
                NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
                a.runModal()
                return
            if new_state == "approval":
                # 등록은 됐지만 macOS 가 사용자의 승인을 기다린다. 첫 버튼이 기본값이라
                # 엔터가 곧 '로그인 항목 열기' 다.
                a = NSAlert.alloc().init()
                a.setMessageText_(t("autostart_title"))
                a.setInformativeText_(t("autostart_approval"))
                a.addButtonWithTitle_(t("autostart_open_settings"))
                a.addButtonWithTitle_(t("unin_cancel"))
                NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
                if a.runModal() == 1000:                 # 1000 = 첫 버튼
                    autostart_open_login_items()

        def resetScale_(self, sender):
            set_scale(0.5)

        def selectPet_(self, sender):
            set_pet(sender.representedObject())

        def addPet_(self, sender):
            open_user_pets_dir()

        def openEvent_(self, sender):
            event_go("menu")

        def quitApp_(self, sender):
            NSApplication.sharedApplication().terminate_(None)

        # 설치·로그인 다섯 항목은 Terminal 을 열지 않는다(계약 v7-I1) — 설정의 "AI 연결"과 같은 흐름을
        # 시작하고, 진행 상황과 [취소]가 보이게 설정 창을 연다.
        def installClaude_(self, sender):
            if ai_idle("claude"):
                ai_cancel["claude"].clear()
                start_ai_connect("claude", ai_jobs["claude"], cancel=ai_cancel["claude"].is_set, done=ai_done)
            open_settings()

        def loginClaude_(self, sender):
            if ai_idle("claude"):
                ai_cancel["claude"].clear()
                start_ai_connect("claude", ai_jobs["claude"], cancel=ai_cancel["claude"].is_set, done=ai_done)
            open_settings()

        def installCodex_(self, sender):
            if ai_idle("codex"):
                ai_cancel["codex"].clear()
                start_ai_connect("codex", ai_jobs["codex"], cancel=ai_cancel["codex"].is_set, done=ai_done)
            open_settings()

        def loginCodex_(self, sender):
            if ai_idle("codex"):
                ai_cancel["codex"].clear()
                start_ai_connect("codex", ai_jobs["codex"], cancel=ai_cancel["codex"].is_set, done=ai_done)
            open_settings()

        def loginGemini_(self, sender):
            # 보이는 창에서 agy 가 뜬다(run_cli_login → start_gemini_login). 설정 창의 Gemini 줄이 할 일을
            # 안내하고, 로그인이 끝나면 지문 변화로 알아챈다.
            if ai_idle("gemini"):
                ai_cancel["gemini"].clear()
                start_ai_connect("gemini", ai_jobs["gemini"], cancel=ai_cancel["gemini"].is_set, done=ai_done)
            open_settings()

        def aiConnect_(self, sender):
            # 설정 "AI 연결" 줄의 버튼. 태그가 제공자의 차례다.
            n = int(sender.tag())
            if 0 <= n < len(CLI_PROVIDERS):
                ai_connect_click(CLI_PROVIDERS[n])

        def uninstallApp_(self, sender):
            app = app_bundle_path()
            items = list(uninstall_targets())
            if app:
                items.insert(0, app)
            home = os.path.expanduser("~")
            shown = "\n".join(
                "  • " + (p.replace(home, "~", 1) if p.startswith(home) else p)
                for p in items) or "  • (없음 / none)"
            a = NSAlert.alloc().init()
            a.setMessageText_(t("unin_title"))
            a.setInformativeText_(t("unin_body", items=shown))
            # 첫 버튼이 기본값이 되므로 '취소'를 먼저 넣어, 엔터 연타로
            # 실수로 지워지는 일이 없게 한다.
            a.addButtonWithTitle_(t("unin_cancel"))
            a.addButtonWithTitle_(t("unin_ok"))
            a.setAlertStyle_(2)                      # NSAlertStyleCritical
            NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
            if a.runModal() != 1001:                 # 1001 = 두 번째 버튼(삭제)
                return
            quitting, err = do_uninstall()
            if quitting:
                NSApplication.sharedApplication().terminate_(None)
                return
            b = NSAlert.alloc().init()
            b.setMessageText_(t("unin_title"))
            if err == "autostart_fail":
                # 로그인 항목을 못 풀어 삭제를 거절했다 — 앱도 설정도 그대로다.
                msg = t("unin_fail") + "\n\n" + t("autostart_fail")
            else:
                msg = t("unin_fail") if err else t("unin_devmode")
            b.setInformativeText_(msg)
            b.runModal()

        def doUpdate_(self, sender):
            upd = state.get("update")
            if not upd:
                return
            def work():
                # 이름·아키텍처는 install_github_update 가 _upd_cache["choice"]
                # 에서 읽는다. 여기서 다시 만들어 내지 않는다.
                if install_github_update(upd[1], expect_version=upd[0]):
                    self.performSelectorOnMainThread_withObject_waitUntilDone_(
                        "quitApp:", None, False)
            threading.Thread(target=work, daemon=True).start()

        def checkUpdate_(self, sender):
            """우클릭 '업데이트 확인…': 지금 확인 → 새 버전이 있으면 바로 설치하고 재실행한다.

            확인은 GitHub 의 최신 릴리즈 하나만 보므로, 몇 버전을 건너뛰든 중간 버전을 거치지
            않고 곧장 최신으로 간다. 결과(최신임·확인 실패·설치 실패·이미 확인 중)는 알림 창 한
            번으로 알린다 — NSAlert 는 메인 스레드에서만 띄운다.
            """
            def work():
                status = _run_update_check()
                if status == "update":
                    upd = state.get("update")
                    if upd and install_github_update(upd[1], expect_version=upd[0]):
                        self.performSelectorOnMainThread_withObject_waitUntilDone_(
                            "quitApp:", None, False)
                        return
                    msg = t("upd_install_failed")
                elif status == "current":
                    msg = t("upd_current", v=APP_VERSION)
                elif status is None:
                    msg = t("upd_busy")
                else:
                    msg = t("upd_failed")
                self.performSelectorOnMainThread_withObject_waitUntilDone_(
                    "showUpdateMessage:", msg, False)
            threading.Thread(target=work, daemon=True).start()

        def showUpdateMessage_(self, msg):
            a = NSAlert.alloc().init()
            a.setMessageText_(t("upd_title"))
            a.setInformativeText_(str(msg))
            a.runModal()

        def saveSettings_(self, sender):
            save_settings()

        # 첫 실행 화면(TOK-49)
        def firstRunOpen_(self, sender):
            open_first_run()

        def firstRunStart_(self, sender):
            checks = ui.get("first_checks") or {}
            close_first_run({p: bool(b.state()) for p, b in checks.items()})

        def firstRunLater_(self, sender):
            close_first_run(None)

        def windowWillClose_(self, notification):
            """설정 창의 X 로 닫힐 때. 버튼을 거치지 않는 유일한 닫힘 경로라, 여기가 없으면
            닫힌 창을 가리키는 참조가 ui 에 남는다."""
            if notification.object() is ui.get("panel"):
                close_main_panel()
            elif ui.get("first_panel") is not None and notification.object() is ui.get("first_panel"):
                close_first_run(None)             # 첫 실행 창의 X 는 [나중에]와 같다

    # ── 토큰 자동 갱신·복구 ──
    def _recovery_step(force=False):
        """새로고침 워커가 매 주기 부르는 자리. 판단은 recovery_tick 이, 실행만 여기서.

        force 는 사용자가 만료 문구를 직접 눌렀을 때다 — 포기한 사이클을 다시 열고
        한 번 더 띄운다. 자동 경로가 포기하는 것과 사용자가 다시 시도하는 것은 다른 일이다.
        """
        try:
            have_oauth, expires_at, token_sig = oauth_token_facts()
            if force:
                state["recovery"] = dict(state["recovery"],
                                         attempts=0, gave_up=False, first_at=None,
                                         last_spawn=None, login_expired=False)
            rec, action = recovery_tick(
                state["recovery"], datetime.now(timezone.utc),
                auth_error=bool(OAUTH_STATUS.get("auth_error")),
                token_sig=token_sig,
                cli_present=bool(_find_claude_cli()),
                enabled=bool(RUNTIME.get("auto_recover")) or force,
                creds_have_oauth=have_oauth,
                expires_at=expires_at)
            state["recovery"] = rec
            _dbg("recovery: action", action, "attempts", rec["attempts"])
            if recovery_spawn_allowed(action, keychain_locked()):
                run_token_refresh(state)
            elif action == "spawn":
                _dbg("recovery: spawn held; keychain locked")
            return action
        except Exception as e:
            _dbg("recovery: step failed", type(e).__name__)
            return None

    def _summary_click(view, loc, click_count, moved):
        """mouseUp_ 의 요약 필 클릭 훅. 필 안인지만 여기서 재고, 뜻은 순수 함수가 정한다."""
        pill = view.pillRect()
        in_pill = bool(pill) and (pill[0] <= loc.x <= pill[0] + pill[2] and
                                  pill[1] <= loc.y <= pill[1] + pill[3])
        act = summary_click_action(status_key=state.get("summary_status"),
                                   in_pill=in_pill, click_count=click_count, moved=moved)
        if act is None:
            return
        set_override("waving")      # 눌렸다는 것만은 즉시 보여 준다
        if act == "settings":
            # 설정 창은 AppKit 창이라 메인 스레드를 떠나면 안 된다. 이 훅은 mouseUp_ 이
            # 부르므로 이미 메인 스레드이고, 아래 스레드로 넘기면 창이 엉뚱한 스레드에서
            # 만들어진다. 나머지 갈래와 달리 느린 일도 아니다.
            open_settings()
            return
        # 나머지 갈래는 키체인 읽기나 프로세스 제출이라 메인 스레드에서 하면 펫이 멈춘다.
        threading.Thread(target=_summary_click_work, args=(act,), daemon=True).start()

    def _summary_click_work(act):
        """필 클릭이 고른 일을 실제로 한다(백그라운드 스레드).

        login·install 은 설정의 "AI 연결"과 같은 흐름이다(계약 v7-I1) — Terminal 을 열지 않는다. 없으면
        공식 CLI 를 받아 확인하고, 이어서 브라우저 로그인까지 간다. 진행 상황이 보이게 설정 창을 연다.

        recover 도 같은 원칙이다. 복구가 'claude 를 못 찾겠다'로 끝나면 그대로 조용히 끝내지 않고
        같은 흐름을 시작한다 — 누른 사람에게는 그게 유일하게 남은 길이다.
        """
        allow_keychain_prompt()   # 사용자가 필을 눌렀다 — 이 직후에만 키체인 창이 뜰 수 있다
        try:
            if act == "recover" and _recovery_step(force=True) != "onboard_install":
                return
            if act in ("recover", "install", "login"):
                if ai_idle("claude"):
                    ai_cancel["claude"].clear()
                    start_ai_connect("claude", ai_jobs["claude"], cancel=ai_cancel["claude"].is_set,
                                     done=ai_done)
                handler.performSelectorOnMainThread_withObject_waitUntilDone_("openSettings:", None, False)
        except Exception as e:
            _dbg("summary click: failed", act, type(e).__name__)

    def _pill_budget_for(text_w):
        """요약 경로의 폭 훅: 필요한 폭을 기록하고, 그 폭이 내주는 텍스트 예산을 준다.

        기록과 예산이 **같은 W 에서** 나오는 것이 요점이다(_pill_text_budget 참조).
        창 크기 반영은 여기서 하지 않는다 — 틱의 _regeom() 이 한다.
        """
        _apply_pill_width(text_w + SUMMARY_LOGO_W + 2 * PILL_PAD)
        return _pill_text_budget()

    state["pill_budget"] = _pill_budget_for
    state["summary_click"] = _summary_click

    # ── 타이머 ──
    class Ticker(NSObject):
        def tick_(self, timer):
            mood = current_mood()
            if mood != state["last_mood"]:
                state["last_mood"] = mood
                state["frame"] = 0
                state["elapsed"] = 0.0
                state["resting"] = False
            state["mood"] = mood
            dur, loop, rest = STATE_CFG.get(mood, DEFAULT_CFG)
            dirty = False

            if state["resting"]:
                state["rest_elapsed"] += TICK * 1000
                if state["rest_elapsed"] >= rest:
                    state["resting"] = False
                    state["rest_elapsed"] = 0.0
                    state["frame"] = 0
                    state["elapsed"] = 0.0
            else:
                state["elapsed"] += TICK * 1000
                if state["elapsed"] >= dur:
                    state["elapsed"] = 0.0
                    seq_len = len(frames.get(mood, frames["idle"]))
                    nxt = state["frame"] + 1
                    if nxt >= seq_len:
                        state["frame"] = 0
                        if (not loop and not sticky["on"] and state["override"] == "jumping"
                                and state.get("jump_more", 0) > 0):
                            state["jump_more"] -= 1          # 깜짝 리셋의 두 번째 점프(TOK-92)
                        elif not loop and not sticky["on"]:
                            state["override"] = None
                        elif rest > 0 and not sticky["on"]:
                            state["resting"] = True
                    else:
                        state["frame"] = nxt
                    dirty = True

            # 마우스 호버 감지 (접기 버튼 표시용)
            mpos_h = NSEvent.mouseLocation()
            fh_ = win.frame()
            hover = (fh_.origin.x <= mpos_h.x <= fh_.origin.x + fh_.size.width
                     and fh_.origin.y <= mpos_h.y <= fh_.origin.y + fh_.size.height)
            if hover != state["hover"]:
                state["hover"] = hover
                dirty = True

            # 마우스 근접 인사 (평소엔 가만히)
            if (RUNTIME.get("greet") and not state["dragging"]
                    and state["override"] is None
                    and not spike_info(state["stats"])):
                now = _time.time()
                if now >= state["greet_cool"]:
                    mpos = NSEvent.mouseLocation()
                    f = win.frame()
                    px, py = view.petOrigin()          # 실제(접힐 수 있는) 창 좌표
                    # 거리는 스프라이트 칸이 아니라 보이는 펫까지다(투명 여백은 펫이 아니다).
                    vis_rect = getattr(view, "petVisibleRect", None)
                    vx_, vy_, vw_, vh_ = vis_rect() if vis_rect is not None else (px, py, PW, PH)
                    cx = f.origin.x + vx_ + vw_ / 2
                    cy = f.origin.y + (f.size.height - vy_ - vh_ / 2)
                    if math.hypot(mpos.x - cx, mpos.y - cy) < NEAR_PX + vw_ / 2:
                        set_override("waving")
                        state["greet_cool"] = now + GREET_COOLDOWN
                        dirty = True

            # Claude Code 세션 알림(TOK-95) — 0.5초에 한 번 판을 읽는다
            state["wait_tick_n"] = state.get("wait_tick_n", 0) + 1
            if state["wait_tick_n"] % 10 == 0 and wait_tick():
                dirty = True
            # 이벤트 말풍선(TOK-176) — 같은 0.5초 박자에 본다
            if state["wait_tick_n"] % 10 == 0 and event_tick():
                dirty = True
            # 말풍선(TOK-118)이 떴다 사라지는 순간 다시 그린다
            _bub = bool((state.get("bubble_summary") or (lambda: None))())
            if _bub != state.get("bubble_drawn", False):
                state["bubble_drawn"] = _bub
                dirty = True

            # 조용한 동행 — 스스로 돌아다니기 (인사 판정 뒤, 같은 틱 안에서)
            if roam_tick():
                dirty = True

            if spike_info(state["stats"]):
                dirty = True
            # 새로고침 워커가 값을 갱신했으면 반드시 다시 그린다. 이게 없으면
            # 쉬는 동안(resting) 위 분기들이 dirty를 세우지 않아, 새 사용량이
            # 들어와도 최대 rest 시간(idle 기준 25초)까지 화면이 멈춰 있었다.
            if state["repaint"]:
                state["repaint"] = False
                dirty = True
            # 설정 창이 열려 있으면 "AI 연결" 줄을 1초에 한 번 고친다(받는 중 n%·로그인 안내).
            if ui.get("ai_rows"):
                ui["ai_tick"] = ui.get("ai_tick", 0) + 1
                if ui["ai_tick"] % 20 == 0:
                    ai_rows_refresh()
            # 필 폭이 바뀌었으면 논리 창을 먼저 맞춘다 — 요약 경로는 기록만 하고
            # 창은 건드리지 않으므로(그쪽은 창 없이 시험된다) 반영은 여기가 한다.
            if _regeom():
                dirty = True
            if dirty:
                view.setNeedsDisplay_(True)

        def refresh_(self, timer):
            # Gemini 는 이 패스 밖에서, 자기 스레드로 받는다(보일 때만) — 멈춘 agy 가
            # Claude·Codex 값을 붙들지 않게(start_gemini_refresh).
            start_gemini_refresh(state)
            # 앱이 깐 CLI 의 하루 한 번 갱신 — 확인할 차례가 아니면 아무것도 하지 않는다.
            start_app_cli_updates()

            def work():
                # 이 패스의 세대 번호. 다 계산한 뒤 여전히 최신 세대일 때만 state 에
                # 넣는다 — 느린 옛 패스가 새 요청의 결과를 덮어쓰지 않도록.
                gen = begin_refresh_generation(state)
                try:
                    oauth = fetch_exact_usage()            # 정확 모드 (180s 캐시)
                    # Codex 자격증명이 없으면 파일 한 번 못 열고 끝난다 — 망을
                    # 타지 않으므로 Codex 를 안 쓰는 사용자에게 드는 비용은 없다.
                    codex = fetch_codex_usage()
                    # 로그는 급증 감지에만 쓴다. 모델별 레인의 대상은 서버의 모델별 행이 정한다.
                    s = compute_usage(model_keyword=model_keyword_from_rows(oauth))
                    now_utc = s["now"]
                    codex_entries = []
                    codex_read = False
                    codex_logs = (provider_shown(RUNTIME, "codex")
                                  and RUNTIME.get("codex_mode") != "api")
                    if codex_logs and (codex or LEARNED_LIMITS.get("codex_session")
                                       or LEARNED_LIMITS.get("codex_weekly")):
                        codex_entries = parse_codex_entries(now_utc - timedelta(days=7))
                        codex_read = True
                    # 급증 한도는 서버 %로부터 배운다(보정 UI 대체). 배운 뒤 같은 패스의
                    # 로그로 급증을 다시 판정한다 — 파일을 다시 읽지 않는 계산뿐이다.
                    rows = s.pop("rows", None) or []
                    # 같은 응답에 EMA 를 거듭 걸지 않게 마지막 '성공' 응답의 시각을 키로 넘긴다 —
                    # 캐시 적중(180초)도, 일시 실패로 유지한 직전 값도 같은 키라 다시 배우지 않는다.
                    # 캐시도 넘긴다: 로그를 읽는 동안 응답이 바뀌었으면 옛 행을 새 키로 배우지 않는다.
                    learn_server_limits(oauth, codex, rows, codex_entries,
                                        model_kw=s.get("model_kw"),
                                        claude_fetch=_oauth_cache["ok_t"],
                                        codex_fetch=_codex_cache["ok_t"],
                                        claude_cache=_oauth_cache, codex_cache=_codex_cache)
                    try:
                        mult = float(RUNTIME.get("spike_mult", 1.0)) or 1.0
                    except (TypeError, ValueError):
                        mult = 1.0
                    spikes = dict(claude_spikes(rows, now_utc, s.get("model_kw"), mult=mult))
                    spikes.update(codex_spikes(codex_entries, now_utc, mult=mult))
                    s["spikes"] = spikes
                    values = {"stats": s, "oauth": oauth, "codex": codex,
                              "cost": fetch_api_cost_today()}
                    if RUNTIME["mode"] == "api":
                        values["cost_month"] = fetch_api_cost_month()
                    # Codex API 모드: OpenAI 조직 비용. 실패 종류는 Claude 쪽과 같은 규칙으로
                    # 키 거부(사용자가 할 일 있음)와 일시 실패를 가른다(api_error_kind).
                    if RUNTIME.get("codex_mode") == "api" and provider_shown(RUNTIME, "codex"):
                        values["codex_cost"] = fetch_codex_cost_today()
                        values["codex_cost_month"] = fetch_codex_cost_month()
                        _ckind = api_error_kind(CODEX_API_STATUS.get("last_error"))
                        values["codex_api_error"] = _ckind == "key"
                        values["codex_api_stale"] = _ckind == "transient"
                    # Codex 를 보이는데 토큰이 없으면 우클릭 메뉴에 설치/로그인(사양 §7).
                    # Codex 를 쓰는 사람(CLI 또는 Codex 홈이 있음)에게만 낸다.
                    values["codex_onboard"] = compute_codex_onboard_state(
                        provider_shown(RUNTIME, "codex"), RUNTIME.get("codex_mode"),
                        bool(read_codex_token(codex_auth_path())), bool(_find_codex_cli()),
                        codex_home_exists())
                    # 키가 거부된 뒤에도 필이 "loading…" 을 띄우던 자리. 마지막 조회의
                    # **실패 종류**를 보고, 사용자가 실제로 할 수 있는 일이 있는 경우만
                    # 경고로 올린다 — 401/403 은 키를 고치면 되고, 망 장애나 5xx 는
                    # 고칠 키가 없으니 "키를 확인하세요" 라고 말하면 거짓 안내가 된다.
                    # 모듈 이름이 아니라 state 로 넘긴다: roam_summary_text 는 창 없는
                    # 시험이 손수 만든 스코프에서 exec 되므로 새 전역을 참조하면 깨진다.
                    # 크레딧 금액 문자열. 모드는 **지금** 읽는다(파싱 시점이 아니라) —
                    # 파싱은 180초 캐시 뒤에 있어서, 거기서 굳히면 토글을 바꿔도 최대
                    # 3분 동안 옛 모드가 남는다. 크레딧 행이 없으면 None 이고, 그러면
                    # roam_summary 가 다섯 번째 원소를 붙이지 않는다.
                    values["credit_text"] = (
                        credit_row_text(OAUTH_EXTRA["credit"],
                                        credit_display_mode(RUNTIME.get("credit_display")))
                        if OAUTH_EXTRA["credit"] else None)
                    _api_kind = api_error_kind(API_STATUS.get("last_error"))
                    values["api_error"] = _api_kind == "key"
                    values["api_stale"] = _api_kind == "transient"
                    # 온보딩(설치/로그인) 안내는 **토큰**으로 판단한다(2026-10-05 2차) — 로그가
                    # 있어도 토큰이 없으면 숫자를 볼 길이 없다. 토큰 확인은 프롬프트가 뜰 수
                    # 없는 경로만(캐시·파일) 탄다(claude_token_present).
                    values["onboard"] = compute_onboard_state(oauth, claude_token_present())
                    # 토큰을 살려 두는 자리. 판단은 순수 함수가 하고 여기서는 실행만 한다.
                    # 여기서 action 을 보고 values["onboard"] 를 덮어쓰지 **않는다**.
                    # 한때 "'onboard_install' 이면 안내를 설치 쪽으로 좁힌다" 는 두 줄이
                    # 있었는데 도달 불가능한 코드였다: action 이 'onboard_install' 이려면
                    # _find_claude_cli() 가 거짓이어야 하고, 바로 윗줄의
                    # compute_onboard_state 는 같은 함수를 같은 패스에서 불러 그때 이미
                    # 'install'(또는 None)을 내놓는다. 좁힐 'login' 이 존재할 수가 없다.
                    # 되살리지 말 것 — 그 조건을 느슨하게 풀면 이번엔 반대로, Claude Code 를
                    # 쓰고 있는 사용자의 필을 '미설치' 문구로 덮게 된다.
                    # claude 를 못 찾는 사용자에게 실제로 길을 열어 주는 자리는 자동
                    # 경로가 아니라 사용자가 직접 누른 경로다 — _summary_click_work 참조.
                    _recovery_step()
                    # 토큰 소비 말풍선(TOK-118) — 이번 패스의 로그를 시간당 합계로, Gemini 는 사용량 변화로 쌓고 판정한다.
                    # state 훅으로 부른다: 앱(run_gui)만 훅을 걸고, 창 없는 시험의 손으로 만든 state 에는 훅이 없어
                    # 진짜 ~/.claude 를 읽거나 ~/.claude_pet 에 쓰는 일이 없다.
                    burn_p = None
                    burn_hook = state.get("usage_burn")
                    if burn_hook is not None:
                        try:
                            burn_p = burn_hook(rows, codex_entries if codex_read else None, now_utc)
                        except Exception:
                            burn_p = None       # 기록·판정이 실패해도 새로고침은 그대로(다음 패스에 다시)
                    prev_oauth, prev_codex = state["oauth"], state.get("codex")
                    if not commit_refresh_result(state, gen, values):
                        return                             # 더 새 요청이 있다 → 버림
                    # 세션 리셋 점프 — 서버 세션 행이 >5% 에서 <1% 로(제공자별, 사양 §4).
                    # 주간·모델별 주간·Gemini 의 리셋(TOK-92)도 같은 자리에서 — 점프는 한 묶음, 깜짝 리셋이면 두 번.
                    jumps = reset_watch_tick(
                        state, oauth, codex, state.get("gemini"),
                        session_reset_jump(prev_oauth, oauth, prev_codex, codex))
                    if jumps:
                        set_override("jumping")
                        state["jump_more"] = jumps - 1
                    # 리셋 전 남는 한도(TOK-93) — 한 주기에 한 번 손을 흔든다. 점프가 이미 재생 중이면 그것을 끊지 않는다.
                    if leftover_tick(state, oauth, codex, state.get("gemini")) and state["override"] is None:
                        set_override("waving")
                    # 말풍선 — 펫이 말하며 손을 흔든다(새 그림 없음)
                    if burn_p:
                        bubble_show(state, burn_bubble_text(burn_p), _time.monotonic())
                        if state["override"] is None or state["override"] == state.get("roam_anim"):
                            set_override("waving")
                    # 주기적 새 버전 확인 — 마지막 확인(또는 앱 시작)에서 UPDATE_CHECK_SEC 가 지났을 때만.
                    # 30초 새로고침에 얹혀 있으므로 실제 확인은 주기가 찬 뒤 첫 새로고침에서 일어난다.
                    if not state.get("update") and time.time() - _upd_cache["t"] > UPDATE_CHECK_SEC:
                        _run_update_check()
                finally:
                    # 값이 바뀌었으니 메인 스레드에 다시 그리라고 알린다.
                    # 중간에 예외가 나도 이미 갱신된 부분은 반영되도록 finally.
                    state["repaint"] = True
            # 워커는 한 번에 하나(#44) — 돌고 있으면 띄우지 않고, 끝난 뒤 한 번 더 돈다.
            start_usage_refresh(state, work)

    # ── 앱/윈도우 ──
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(1)

    vf = NSScreen.mainScreen().visibleFrame()
    x = cfg.get("x", vf.origin.x + vf.size.width - W - 36)
    y = cfg.get("y", vf.origin.y + 70)
    win = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        NSMakeRect(x, y, W, H), NSWindowStyleMaskBorderless,
        NSBackingStoreBuffered, False)
    win.setOpaque_(False)
    win.setBackgroundColor_(NSColor.clearColor())
    win.setHasShadow_(False)
    win.setLevel_(25)
    # 모든 스페이스에 표시 + 전체화면 앱 위에도 보조로 표시
    win.setCollectionBehavior_(1 << 0 | 1 << 8)

    view = PetView.alloc().initWithFrame_(NSMakeRect(0, 0, W, H))
    win.setContentView_(view)
    win.orderFrontRegardless()
    clamp_to_screen()   # 저장된 좌표가 화면 밖이면 안으로 복구

    # 조용한 동행: 집 = 지금(클램프된) 창 중심. 자동 이동은 x/y 를 저장하지 않는다.
    state["roam_env"] = (float(W), float(H))     # 논리 full 창 크기 — 지금은 실제 창도 full
    roamer = Roamer(window_center(), _time.monotonic(),
                    radius=math.hypot(W / 2, H / 2))
    roam_clock = {"rm_at": 0.0}
    roam_display = RoamDisplay()
    state["roam_display"] = roam_display

    def _roam_release(moved):
        roamer.release(_time.monotonic(), window_center(), moved)
        if moved:
            roam_display.reset()                 # 수동 배치 → 평소 선택
    state["roam_release"] = _roam_release
    state["roam_toggle"] = lambda: roam_display.toggle(state["show_panel"])
    state["roam_interrupt"] = roam_display.reset

    # 펫 폴더 안내 README 는 시작 때도 채운다(없거나 비어 있을 때만). '펫 추가…' 를 누르기 전에도
    # 폴더를 직접 열어 본 사용자가 안내를 볼 수 있어야 하고, 예전 판이 남긴 0 바이트 파일도 여기서 고쳐진다.
    try:
        os.makedirs(USER_PETS_DIR, exist_ok=True)
        _write_pets_readme(USER_PETS_DIR)
    except Exception:
        pass

    handler = Handler.alloc().init()
    ticker = Ticker.alloc().init()
    state["ticker"] = ticker   # 더블클릭 즉시 갱신용
    NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
        TICK, ticker, "tick:", None, True)
    NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
        REFRESH_SEC, ticker, "refresh:", None, True)
    ticker.refresh_(None)
    set_override("waving")
    if first_run_pending:
        # 펫이 먼저 뜨고 나서 — 이벤트 루프가 돈 뒤 한 번(TOK-49).
        handler.performSelector_withObject_afterDelay_("firstRunOpen:", None, 1.0)

    # 새 릴리즈 확인은 시작 시 하지 않는다 — 사용자 요구(2026-09-11). 쿨다운의 기준점을 '지금'으로
    # 찍어 두면 새로고침 워커가 UPDATE_CHECK_SEC(1시간) 뒤부터 주기적으로 확인한다. 새 버전이면
    # 우클릭 메뉴에 노출되는 것은 그대로다.
    _upd_cache["t"] = time.time()

    AppHelper.runEventLoop()




# ─────────────────────── CLI 리포트 ───────────────────────

def print_report():
    """CLI 리포트 — 서버 값(Claude·Codex 행, API 모드면 비용)과 급증 상태만 찍는다.

    로그에서 낸 사용률은 없다(사양 §1). 급증은 이 한 번의 실행에서 서버 행으로 한도를 배운 뒤
    판정한다 — 학습할 서버 행이 없으면 급증도 없다.
    """
    now = datetime.now(timezone.utc)
    exact = fetch_exact_usage()
    codex = fetch_codex_usage()
    s = compute_usage(model_keyword=model_keyword_from_rows(exact))
    print("─" * 60)
    print(f" {t('r_title')}  ·  v{APP_VERSION}")
    print("─" * 60)
    def rows_out(title, rows, tr_label=False):
        print(" " + title)
        for label, pct, rdt, rtxt in rows:
            reset = fmt_countdown(rdt, now) if rdt else (rtxt or "-")
            shown = t(label) if tr_label else label
            print(f" {shown:<6} {pct:5.1f}%  · {t('r_reset')} {reset}")
    if exact:
        rows_out(t("r_exact"), exact)
    if codex:
        rows_out(t("r_codex"), codex, tr_label=True)
    if not exact and not codex:
        print(" " + t("r_no_server_rows"))
    codex_entries = []
    if codex and RUNTIME.get("codex_mode") != "api":
        codex_entries = parse_codex_entries(now - timedelta(days=7))
    entries = s.get("rows") or []
    learn_server_limits(exact, codex, entries, codex_entries, model_kw=s.get("model_kw"))
    try:
        mult = float(RUNTIME.get("spike_mult", 1.0)) or 1.0
    except (TypeError, ValueError):
        mult = 1.0
    spikes = dict(claude_spikes(entries, now, s.get("model_kw"), mult=mult))
    spikes.update(codex_spikes(codex_entries, now, mult=mult))
    snap = {"spikes": spikes}
    spiking = [name for name, pid in (("Claude", "claude"), ("Codex", "codex"))
               if provider_spiking(snap, pid)]
    print(f" {t('r_spike')}: {', '.join(spiking) or '-'}")
    if s.get("last_activity"):
        print(f" {t('r_last_activity')}: {s['last_activity'].astimezone():%Y-%m-%d %H:%M}")
    cost = fetch_api_cost_today() if RUNTIME.get("mode") == "api" else None
    if cost is not None:
        print(f" {t('r_today_cost')}: ${cost:.2f}")
    if RUNTIME.get("codex_mode") == "api":
        ccost = fetch_codex_cost_today()
        if ccost is not None:
            print(f" Codex · {t('r_today_cost')}: ${ccost:.2f}")
    print("─" * 60)


# ─────────────── CLI 환경 프로브 — CI 가 **배포하는 번들**에게 묻는다 (TOK-62) ───────────────
#
# 1.2.0 의 Gemini 인증서 오류는 소스 실행에는 없고 번들에만 있었다: py2app 의 부트 스크립트가
# SSL_CERT_FILE·SSL_CERT_DIR 을 없는 경로로 넣고, 그 환경이 앱이 띄우는 CLI 로 넘어갔다. 소스로만 도는
# 테스트는 그것을 볼 수 없다. 그래서 번들 자신이 "내가 CLI 에게 넘기는 환경"을 파일로 적어 주는 숨은
# 인자를 둔다. CI 가 빌드한 .app / exe 를 이 인자로 띄워 그 파일을 검사한다(ci/bundle_cli_env_check.py).
# 아무것도 띄우지 않고(agy·Terminal·콘솔·브라우저), 표준출력에 아무것도 쓰지 않는다.
CLI_ENV_PROBE_FLAG = "--cli-env-probe"


def cli_env_probe_main(argv):
    """`--cli-env-probe <out.json> [--agy <경로>]` → 종료 코드(0 썼다 | 2 인자·쓰기 실패).

    out.json 에 적는 것:
      environ       이 프로세스의 환경(번들 부트 스크립트가 손댄 뒤)
      cli_env       {제공자: cli_env(제공자, 그 CLI)} — 로그인 CLI 가 받는 환경
      agy_env       _agy_env() — 백그라운드 agy 가 받는 환경(만들 수 없으면 null)
      login_window  --agy 를 줬을 때, start_gemini_login() 이 창에 넘기려던 것:
                    macOS {"kind": "bash", "script": …, "env": null},
                    Windows {"kind": "powershell", "argv": […], "env": {…}}. 창은 열지 않는다.
      login_window_error  그것을 만들다 난 예외의 클래스 이름(없으면 null)
    환경에는 사용자의 값이 들어 있다 — 부른 쪽이 정한 파일에만 쓰고 어디에도 찍지 않는다."""
    try:
        out = argv[argv.index(CLI_ENV_PROBE_FLAG) + 1]
        agy = argv[argv.index("--agy") + 1] if "--agy" in argv else None
    except (ValueError, IndexError):
        return 2
    report = {"platform": sys.platform, "frozen": bool(getattr(sys, "frozen", False)),
              "environ": dict(os.environ), "cli_env": {}, "agy_env": None,
              "login_window": None, "login_window_error": None}
    for provider in CLI_PROVIDERS:
        report["cli_env"][provider] = cli_env(provider, find_cli(provider) or _CLI_EXE[provider])
    try:
        report["agy_env"] = _agy_env(_gemini_edge_rules())
    except Exception as e:
        _dbg("cli env probe: agy env failed", type(e).__name__)
    if agy:
        captured = {}
        g = globals()
        saved = (g["_find_agy_cli"], g["_run_in_terminal"], subprocess.Popen)

        def popen(args, *_a, **kw):
            captured.update(kind="powershell", argv=[str(x) for x in args], env=kw.get("env"))

        try:
            g["_find_agy_cli"] = lambda: agy
            g["_run_in_terminal"] = lambda cmd: captured.update(kind="bash", script=cmd, env=None)
            if sys.platform == "win32":
                subprocess.Popen = popen
            start_gemini_login()
        except Exception as e:
            report["login_window_error"] = type(e).__name__
        finally:
            g["_find_agy_cli"], g["_run_in_terminal"], subprocess.Popen = saved
        report["login_window"] = captured or None
    try:
        with open(out, "w", encoding="utf-8") as f:
            json.dump(report, f)
    except OSError:
        return 2
    return 0


# ─────────────── 서명 프로브 — CI 가 실제 공식 배포로 설치 경로를 묻는다 (TOK-122) ───────────────
CLI_SIGNATURE_PROBE_FLAG = "--cli-signature-probe"


# 프로브가 "CLI 가 없는 기기"를 만들 때 없는 것으로 치는 자리 — 홈을 바꿔도 그대로 보이는 시스템 공용 폴더.
_CLI_PROBE_SHARED = ("/opt/homebrew/bin/", "/usr/local/bin/")


def _cli_probe_run(provider, path, version):
    """깐 CLI 를 `--version` 으로 한 번 띄운다 → (제대로 답했는가, 적을 것). 로그인도 브라우저도 시작하지 않는다."""
    try:
        r = subprocess.run([path, "--version"], stdin=subprocess.DEVNULL, capture_output=True, **_tool_text(),
                           timeout=120, env=cli_env(provider, path), cwd=os.path.expanduser("~"),
                           creationflags=_spawn_no_window_flags())
    except Exception as e:
        return False, type(e).__name__
    said = version in (r.stdout or "") + (r.stderr or "")
    return r.returncode == 0 and said, "rc %s, version %s" % (r.returncode, "matches" if said else "differs")


def _cli_probe_row(provider):
    """설정 "AI 연결" 줄이 지금 보일 [상태, 버튼] — 화면이 부르는 것과 같은 인자로."""
    row = ai_connect_row(provider, bool(find_cli(provider)), cli_logged_in(provider), new_ai_job(),
                         detail=ai_connect_detail(provider))
    return [row["status"], row["button"]]


def cli_signature_probe_main(argv):
    """`--cli-signature-probe <out.json> --into <폴더>` → 종료 코드(0 썼다 | 2 인자·쓰기 실패).

    <폴더>/home 을 홈으로 삼아 **CLI 가 하나도 없는 기기**를 만들고, 제공자마다 앱의 install_cli 로 공식 최신
    배포를 깐 뒤 결과만 out.json 에 적는다(ci/cli_signature_e2e.py): 받기·서명 → `--version` 실행 → 앱이 그것을
    찾아 설정 줄에 무엇을 보이는가. macOS 는 다른 아키텍처의 파일도 받아 서명만 본다. 사용자의 홈·앱 전용 bin·
    사용자가 깐 CLI 는 건드리지 않고, 로그인도 하지 않으며, 깐 것은 지운다. 판정은 부른 쪽이 한다 — 종료 코드
    0 은 "통과"가 아니다."""
    try:
        out = os.path.abspath(argv[argv.index(CLI_SIGNATURE_PROBE_FLAG) + 1])
        into = os.path.abspath(argv[argv.index("--into") + 1])
    except (ValueError, IndexError):
        return 2
    import locale
    report = {"platform": sys.platform, "frozen": bool(getattr(sys, "frozen", False)),
              "encoding": locale.getpreferredencoding(False), "results": []}
    home = os.path.join(into, "home")
    saved_env, real_exists = dict(os.environ), os.path.exists
    native = platform.machine()
    try:
        os.makedirs(home, exist_ok=True)
        for key in ("CODEX_HOME", "CLAUDE_PET_DEBUG"):
            os.environ.pop(key, None)
        os.environ.update(HOME=home, USERPROFILE=home)
        if sys.platform == "win32":
            os.environ.update(LOCALAPPDATA=os.path.join(home, "AppData", "Local"),
                              APPDATA=os.path.join(home, "AppData", "Roaming"),
                              PATH=os.path.dirname(_windows_system32("cmd.exe")))
        else:
            os.environ["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
        os.path.exists = lambda p: not str(p).startswith(_CLI_PROBE_SHARED) and real_exists(p)
        for provider in CLI_PROVIDERS:
            for machine in [native] + [m for m in ("arm64", "x86_64") if sys.platform == "darwin" and m != native]:
                row = {"provider": provider, "machine": machine, "native": machine == native, "version": None,
                       "ok": False, "kind": None, "detail": None, "others_refused": None, "ran": None,
                       "run_detail": None, "found": None, "row_before": None, "row_after": None, "signin_data": None}
                report["results"].append(row)
                _cli_sign_note.pop(provider, None)
                final = app_cli_path(provider)
                try:
                    if row["native"]:
                        row["row_before"] = _cli_probe_row(provider)
                        ok, got = install_cli(provider, machine=machine)
                        if not ok:
                            raise CliInstallError(got)
                        row["version"] = (read_app_cli_meta(provider) or {}).get("version")
                    else:
                        info = cli_release_info(provider, _cli_http_get, machine=machine)
                        row["version"] = info["version"]
                        got = _install_app_cli(provider, info, _cli_open, None, None)
                    row["ok"] = True
                    # 확인이 아무 서명이나 통과시키지 않는지 — 같은 파일을 다른 제공사의 것이라고 물으면 거절해야 한다.
                    row["others_refused"] = not any(cli_signature_ok(p, got) for p in CLI_PROVIDERS if p != provider)
                    if row["native"]:
                        row["found"] = find_cli(provider) == final == got
                        row["ran"], row["run_detail"] = _cli_probe_run(provider, got, str(row["version"]))
                        if provider == "gemini":
                            # Windows 의 자격 증명 관리자는 홈을 바꿔도 이 사용자의 것이다 — 로그인 정보가 보이면
                            # agy 로 읽지 않는다(그 계정을 건드리지 않는다). 그때 앱이 보일 상태는 "확인 중"이다.
                            marker = _gemini_login_marker(_gemini_edge_rules())
                            row["signin_data"] = marker is None or _gemini_marker_logged_in(marker)
                            if not row["signin_data"]:
                                fetch_gemini_usage()
                        row["row_after"] = _cli_probe_row(provider)
                except CliInstallError as e:
                    row["kind"] = e.kind
                except Exception as e:
                    row["kind"] = type(e).__name__
                row["detail"] = _cli_sign_note.get(provider)
                _cli_unlink(final)
    finally:
        os.path.exists = real_exists
        os.environ.clear()
        os.environ.update(saved_env)
    try:
        with open(out, "w", encoding="utf-8") as f:
            json.dump(report, f)
    except OSError:
        return 2
    return 0


if __name__ == "__main__":
    apply_config(load_config())
    if CLI_ENV_PROBE_FLAG in sys.argv:
        sys.exit(cli_env_probe_main(sys.argv))
    elif CLI_SIGNATURE_PROBE_FLAG in sys.argv:
        sys.exit(cli_signature_probe_main(sys.argv))
    elif "--with-update-lock" in sys.argv:
        # 셸이 인앱 업데이트와 같은 객체로 직렬화하는 통로. 잠금은 파이썬이 들고
        # 셸은 그 안에서 자식으로 돈다 — 이유와 종료 상태는 함수의 docstring 에.
        sys.exit(_run_with_update_lock(sys.argv))
    elif "--update-lock-path" in sys.argv:
        # **진단용이다. 이 경로로 셸에서 잠금을 잡지 말 것.**
        # `exec 9> "$(… --update-lock-path …)"` 는 O_NOFOLLOW 도, 연 fd 에 대한
        # fstat 확인도 없이 이름을 다시 해석해 여는 열기이고,
        # _acquire_update_lock 이 하지 않기로 한 것이 정확히 그것이다. 게다가
        # macOS 에는 flock(1) 이 없어 셸은 그 객체를 잠글 수도 없다. 실제로
        # 잠그려면 --with-update-lock 을 쓴다.
        #
        # 그래도 경로를 '알려 주는' 곳은 여기 한 곳뿐이다. 셸 쪽에 경로를 다시
        # 적으면 한쪽만 바뀌는 날 서로 다른 파일을 잠그게 되고, 직렬화는 있는
        # 것처럼 보이면서 없어진다 — 이 파일이 UPDATE_LOCK_DIR 을 한 곳에만
        # 두는 것과 같은 이유다.
        #
        # 아무것도 만들지 않는다. _update_lock_path 는 순수하고, 자리를 만드는
        # 것은 실제로 잠글 때(_lock_root_fd)뿐이다.
        _i = sys.argv.index("--update-lock-path")
        _target = (sys.argv[_i + 1] if len(sys.argv) > _i + 1
                   and not sys.argv[_i + 1].startswith("-")
                   else INSTALLED_BUNDLE_NAME)
        print(_update_lock_path(_target))
    elif "--report" in sys.argv:
        print_report()
    else:
        run_gui()
