# 실기기 러너 (self-hosted)

`tests.yml` 의 `real-macos` / `real-windows` 잡은 대표님의 집 Mac mini 와 Windows PC 에서 돈다. 그 기기에 실제로
깔린 CLI 와 실제 로그인 상태로 앱의 판정을 확인한다(`ci/real_machine_check.py`): 로그인돼 있으면 사용량 값이
바로 읽히고, 설정 줄이 [로그인]을 내밀지 않고, 흐름을 시작해도 창·프로세스가 뜨지 않는다.

**두 잡은 막는 게이트다.** 실패하거나 러너가 내려가 있으면(잡은 대기하다 실패한다) 머지와 게시가 막힌다 —
실기기에서 확인하지 못한 것은 내보내지 않는다. 게시는 `main` 의 실기기 잡 두 개가 초록일 때만 한다.
세 제공자 중 하나도 확인하지 못한 기기에서는 잡이 실패한다(아무것도 검증하지 못한 것은 초록이 아니다).
제공자의 요청 제한(HTTP 429)은 결함으로 세지 않는다(TOK-99): `Retry-After`(상한 있음)만큼 한 번 기다렸다 다시
읽고, 그래도 429 면 그 제공자는 "확인하지 못함(요청 제한)"이다. 로그인 거절(401·403)은 실패다. 두 잡에는 같은
브랜치끼리 겹치지 않게 `concurrency` 가 걸려 있다(진행 중인 것은 취소하지 않는다).

## 러너 — 이미 있는 조직 러너를 쓴다

새로 등록하지 않는다. BrilliantTiger 조직의 러너 그룹 `token-pet`(token-pet 저장소만, 공개 저장소 허용)에
있는 두 대를 쓴다:

| 러너 | 기기 | 워크플로의 `runs-on` |
| --- | --- | --- |
| `token-pet-mac-1` | 집 Mac mini | `[self-hosted, macOS, token-pet]` |
| `token-pet-win-1` | Windows PC | `[self-hosted, Windows, token-pet]` |

상태 확인: `gh api orgs/BrilliantTiger/actions/runners --jq '.runners[] | "\(.name) \(.status)"'`

회사 Mac mini 에는 러너를 두지 않는다(대표님 결정, 2026-11-19).

## 러너는 로그인한 사용자의 세션에서 돌아야 한다

실기기 잡이 보는 것은 사용자의 키체인·자격 증명 관리자·CLI 로그인이다. 그것이 안 보이는 자리에서 도는 러너는
아무것도 검증하지 못한다.

- **macOS — LaunchAgent 의 `SessionCreate` 를 지운다.** `svc.sh install` 이 만드는 plist 에는
  `SessionCreate = true` 가 들어 있고, 그러면 러너가 **새 보안 세션**에서 떠 로그인 키체인이 잠긴 것으로 보인다.
  앱은 잠긴 키체인에 묻지 않으므로 Claude Code·Gemini 의 값이 하나도 읽히지 않는다(2026-11-19 첫 실행이
  그랬다 — 같은 기기의 사용자 셸에서는 값이 읽혔다). 잡 로그의 첫 줄 `login keychain locked: True` 가 그 표시다.

  ```sh
  cd /Volumes/extra2t/actions-runner/token-pet-mac-1 && ./svc.sh stop   # 러너 폴더. 2026-12-22 에 ~/actions-runner 에서 옮겼다
  /usr/libexec/PlistBuddy -c "Delete :SessionCreate" ~/Library/LaunchAgents/actions.runner.BrilliantTiger.token-pet-mac-1.plist
  ./svc.sh start
  ```

  `svc.sh install` 을 다시 하면 그 키가 되살아난다 — 다시 지운다. SSH 나 원격 셸에서 `./run.sh` 로 띄운 러너도
  같은 이유로 안 된다.
- **Windows — 서비스가 아니라 로그인한 사용자의 세션에서.** Windows 서비스는 세션 0 의 다른 계정으로 돌아
  사용자의 자격 증명 관리자와 CLI 로그인을 볼 수 없다.

## 공개 저장소라서 — 포크의 PR

포크의 PR 은 **포크가 고친 워크플로 파일**로 돈다 — 잡의 `if:` 와 `runs-on:` 도 포크가 바꿀 수 있다. 그래서
워크플로 안의 조건(같은 저장소의 PR 만)만으로는 부족하고, 저장소 설정이 함께 막는다:

```sh
gh api repos/BrilliantTiger/token-pet/actions/permissions/fork-pr-contributor-approval --jq .approval_policy
# all_external_contributors 여야 한다 (2026-11-19 에 이 값으로 바꿨다)
```

외부 PR 의 워크플로 실행을 승인하기 전에는 `.github/` 와 `ci/` 의 변경을 본다.

## macOS 의 나머지 두 잡도 이 Mac 에서 돈다 (TOK-122)

`tests.yml` 의 `macos`(전체 스위트)와 `macos-bundle`(서명 없는 .app 빌드)도 `token-pet-mac-1` 에서 돈다 — GitHub 호스트
macOS 러너가 배정되지 않아 잡이 취소되곤 했다. 조건은 `real-macos` 와 같다. 그래서 포크의 PR 에는 macOS 잡의 결과가 없다.

- 러너가 한 대라 한 실행의 macOS 잡 셋과 `release.yml` 의 `mac` 잡은 차례로 돈다.
- 기기에 아무것도 깔지 않는다. 아래 릴리스 표의 python.org 파이썬과 그 위의 패키지를 그대로 쓴다.
- 작업 폴더는 잡의 마지막 단계(`git clean -ffdx`)가 비운다 — 파일을 남긴 잡은 러너의 훅이 실패시킨다.
- 번들 확인의 홈·임시 폴더는 시동 디스크의 `/private/tmp/token-pet-bundle-<실행>-<회차>` 다. 스위트와 같은 까닭이고,
  잡의 마지막 단계가 지운다. 실기기 잡에 넘기는 zip 만 `RUNNER_TEMP` 에 둔다(러너가 잡마다 비운다).
- 스위트의 홈·임시 폴더는 시동 디스크의 `/private/tmp/token-pet-suite-<실행>-<회차>` 다(TOK-144). 러너의 자리를
  따라가지 않는다: 러너가 외장 볼륨(`/Volumes/…`)에 있을 때 `RUNNER_TEMP` 아래에 두면 `test_token_recovery` 가
  실패하고(앱은 `/Volumes` 를 보호 폴더로 다룬다) `test_updater_adversarial` 이 시간 초과된다. 잡의 마지막 단계가 지운다.
- 시간 초과의 까닭은 Gatekeeper 다. `test_updater_adversarial` 의 가짜 번들은 `Contents/MacOS/python` 에 인터프리터의
  하드링크를 두는데, 임시 폴더가 인터프리터와 다른 볼륨이면 하드링크가 안 돼 복사본을 둔다. 러너(LaunchAgent)가 그
  복사본을 실행하면 `syspolicyd` 가 번들을 검사하고 — 주 실행 파일이 `/bin/sleep` 링크인 가짜라 통과하지 못한다 —
  화면에 확인 창을 띄운 채 답을 기다린다. 2026-12-24 의 실패한 실행 넷에서 실행마다 `Prompt shown … waiting for
  response` 가 열 번, 시간 초과된 시험 열 건과 같은 시각에 남았고, 시동 디스크로 옮긴 실행에는 한 번도 없다:

      /usr/bin/log show --start "<시각>" --style compact \
        --predicate 'process == "syspolicyd" AND subsystem == "com.apple.syspolicy.exec"'

  터미널(Orca 등)에서 같은 시험을 외장 볼륨에서 돌리면 통과한다 — 검사가 일어나지 않는다. 그래서 러너에서만 보인다.
  앱의 결함이 아니다: 업데이트 도우미가 실제로 실행하는 것은 서명·공증된 번들 안의 파이썬이다.

## 언제 도는가

같은 저장소의 PR, `main`·`dev` push, `workflow_dispatch`. 포크의 PR 에서는 돌지 않는다. 태그 push 로는 돌지
않는다 — 태그는 `main` 에서 이미 초록인 커밋에 붙고, 그 초록은 `release.yml` 의 gate 잡이 확인한다.
태그는 `auto-tag.yml` 이 단다(TOK-64). 그 워크플로는 GitHub 호스트 러너에서만 돌고 이 두 러너를 쓰지 않는다.

## 릴리스도 이 두 러너에서 돈다

`release.yml`(TOK-60)의 `mac` 잡은 `token-pet-mac-1` 에서 서명·공증하고, `win` 잡은 `token-pet-win-1` 에서
zip 과 설치 파일을 만든다. 그 워크플로는 `vX.Y.Z` 태그(`auto-tag.yml` 이 달고 `workflow_dispatch` 로 깨운다 —
게시)와 브랜치에서의 `workflow_dispatch`(시험 — 게시하지 않는다)로만 돌고 `pull_request` 로는 돌지 않는다.
러너에 있어야 하는 것:

| 러너 | 있어야 하는 것 |
| --- | --- |
| `token-pet-mac-1` | 로그인 키체인의 `Developer ID Application: Yeongyu Yang (RXGNVSLYF5)` 인증서와 키, `xcrun notarytool store-credentials claudepet-notary` 로 저장한 공증 프로필, python.org universal2 Python(`/Library/Frameworks/Python.framework/Versions/Current/bin/python3`)과 그 위의 `py2app`·`pyobjc`·`certifi` |
| `token-pet-win-1` | `PATH` 의 Python 3.13, Inno Setup 6(`ISCC.exe`) |

인증서·공증 프로필은 그 Mac 의 키체인에만 있다. 저장소 시크릿으로 옮기지 않고, 워크플로는 그것을 읽거나
찍지 않는다 — `codesign` 과 `notarytool` 이 키체인에서 직접 쓴다. 그래서 러너가 로그인한 사용자의 세션에서
돌아야 한다는 위 조건은 릴리스에도 그대로 필요하다.

## 잡은 남긴 파일을 스스로 지운다 (TOK-128)

BrilliantTiger 조직 러너의 공통 규칙이다(연규님, 2026-12-22). 잡이 끝났을 때 작업 폴더에 git 이 추적하지 않는 것이
남아 있으면 — `.gitignore` 에 걸린 `__pycache__`·`dist`·`build` 도 포함해서 — 러너의 job-completed 훅이 목록을 찍고,
지우고, **그 잡을 실패시킨다.**

통과하는 법: 이 러너에서 도는 모든 잡의 **마지막 단계**에 둔다. `security.yml` 처럼 저장소 변수로 이 러너에 올 수 있는
잡도 같다. 빠지면 `tests/test_release_workflow.py` 가 실패한다.

```yaml
      - name: Remove what this job left behind
        if: always()
        run: git clean -ffdx
```

작업 폴더 밖에 만든 것은 훅이 보지 않는다(`RUNNER_TEMP` 는 훅이 비운다). 그런 파일을 만드는 잡은 같은 단계에서 이름을
적어 지운다 — `release.yml` 의 `mac` 잡이 `/tmp/py2app*.log` 를, `tests.yml` 의 `macos` 잡이 스위트의 폴더를 그렇게 한다. `git clean` 은 러너가 새로 받은 체크아웃
안에서만 쓴다. 사람·에이전트의 작업 폴더에서는 여전히 금지다(AGENTS.md §4).

훅의 원본은 `ci/runner-hooks/` 에 있다. 러너는 저장소의 파일을 읽지 않으므로, 원본을 고치면 설치된 자리에도 복사한다:

| 원본 | 러너 | 설치된 자리 |
| --- | --- | --- |
| `ci/runner-hooks/job-completed.sh` | `token-pet-mac-1` | `/Volumes/extra2t/actions-runner/token-pet-mac-1/cleanup-after-job.sh` |
| `ci/runner-hooks/job-completed.ps1` | `token-pet-win-1` | 러너 폴더에 복사(아직 켜지 않았다 — 2026-12-22) |

러너 폴더의 `.env` 에 `ACTIONS_RUNNER_HOOK_JOB_COMPLETED=<설치된 파일의 전체 경로>` 를 적고 러너를 다시 시작하면 켜진다.

## 잡이 하지 않는 것

브라우저·터미널·로그인 창을 열지 않는다(그 자리는 전부 기록만 하는 대역이다). 로그에는 제공자 이름·
참/거짓·행 개수·오류 종류만 남는다 — 토큰·경로·계정·사용량 값은 남지 않는다.
