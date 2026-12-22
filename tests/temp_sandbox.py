"""테스트가 만든 임시 폴더를 모듈이 끝날 때 한꺼번에 지운다(TOK-126).

앱은 ``claudepet-open-*``(아무것도 하지 않는 ``open`` 을 둔 폴더)와 ``claudepet-agy`` 를 임시 폴더에 만들고 지우지
않는다 — 떠 있는 agy 가 쓰는 중일 수 있어서이고, 앱에서는 한 번 만든 것을 계속 쓴다. 테스트는 시험마다 앱의 캐시를
비우므로 시험마다 새 폴더가 생겼고, 스위트를 한 번 돌릴 때마다 약 백 개가 남았다.

쓰는 법 — 앱의 임시 폴더를 만드는 테스트 모듈의 맨 위 수준에:

    from temp_sandbox import module_hooks
    setUpModule, tearDownModule = module_hooks()

``tests/`` 는 패키지가 아니므로(CLAUDE.md) 이 파일은 ``tests/`` 가 sys.path 에 있어 임포트된다. 이름이 ``test_`` 로
시작하지 않아 스위트에 모이지 않는다.
"""
import shutil
import sys
import tempfile

# 지우지 못하고 남으면 ci/temp_leftover_check.py 가 잡는 이름이다.
PREFIX = "claudepet-tests-"
_CACHED_FOLDERS = ("open_dir", "cwd")


def module_hooks():
    """(setUpModule, tearDownModule) — 그 사이의 tempfile 은 전용 폴더 하나 안에서만 만든다."""
    saved = {}

    def set_up():
        saved["tempdir"] = tempfile.tempdir
        saved["box"] = tempfile.mkdtemp(prefix=PREFIX)
        app = sys.modules.get("claude_pet")
        cache = getattr(app, "_gemini_cache", None)
        saved["cache"] = cache
        if cache is not None:
            saved["folders"] = {k: cache.get(k) for k in _CACHED_FOLDERS}
        tempfile.tempdir = saved["box"]

    def tear_down():
        tempfile.tempdir = saved["tempdir"]
        if saved["cache"] is not None:
            saved["cache"].update(saved["folders"])      # 지운 폴더를 가리킨 채 두지 않는다
        shutil.rmtree(saved["box"], ignore_errors=True)

    return set_up, tear_down
