#!/usr/bin/env python3
"""테스트 뒤 임시 폴더에 우리 폴더가 남아 있으면 실패한다(TOK-126).

    python3 ci/temp_leftover_check.py [폴더]      # 폴더를 안 주면 이 프로세스의 임시 폴더

2026-12-22 에 개발 기기 한 대의 임시 폴더에 claudepet-open-* 만 4,279 개가 쌓여 있었다. 이 검사는 스위트를 돌린
잡의 바로 다음 단계다. **그 잡만 쓰는 임시 폴더**에서 돈다 — GitHub 호스트 러너이거나 TMPDIR 을 RUNNER_TEMP 아래로
돌린 잡. 자체 러너의 실제 임시 폴더에서는 쓰지 않는다: 거기 있는 claudepet-* 는 켜져 있는 앱의 것일 수 있다.
지우지 않고 이름만 찍는다 — 고칠 곳은 남긴 테스트다(tests/temp_sandbox.py).
"""
import os
import sys
import tempfile

# 앱과 테스트가 임시 폴더에 쓰는 이름의 앞부분.
PREFIXES = ("claudepet-", "cp-matrix-", "cpw-", "tokenpet-", "token-pet-")
SHOW = 40


def leftovers(folder):
    return sorted(n for n in os.listdir(folder) if n.startswith(PREFIXES))


def main(argv):
    folder = argv[0] if argv else tempfile.gettempdir()
    try:
        left = leftovers(folder)
    except OSError as e:
        print("::error::temp folder could not be read (%s) - nothing was checked" % type(e).__name__)
        return 2
    if not left:
        print("temp leftovers: none")
        return 0
    print("::error::%d temporary item(s) left behind by the tests" % len(left))
    for name in left[:SHOW]:
        print("  " + name)
    if len(left) > SHOW:
        print("  ... and %d more" % (len(left) - SHOW))
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
