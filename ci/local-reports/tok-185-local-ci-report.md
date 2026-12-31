# 로컬 CI 결과서

`ci/local_ci` 가 쓰는 파일이에요. 손으로 고치지 않아요 — 코드를 바꿨으면 다시 돌려서 덮어쓰고 같이 커밋해요.

```local-ci-report
format: 1
repo: BrilliantTiger/token-pet
branch: tok-185-local-ci-report
commit: a0b907d6acb9781dc76af7f4bf6229fd2a514409
fingerprint: sha256:67f146cded4f79b77f5f44b3b2814e80d7398fa2343e2d7984033ca1829477c2
runner: uygnoey
machine: macOS 27.2 (arm64)
started: 2026-12-31T23:52:14+09:00
finished: 2027-01-01T00:02:54+09:00
result: 통과
```

전체 결과: **통과** · 단계 61개 중 통과 22 · 실패 0 · 건너뜀 39

- 워크플로의 run 단계를 그대로 돌렸어요. uses 단계(checkout · setup-* · upload-artifact)는 돌지 않고, 이 기기에 깔린 도구를 써요.
- 코드 지문은 git ls-tree -r HEAD 에서 ci/local-reports/ 아래 줄을 뺀 것의 sha256 이에요. 결과서를 커밋해도 바뀌지 않아요.
- 결과서는 브랜치마다 파일이 달라요. 이 폴더의 다른 결과서(앞서 머지된 PR 들의 것)는 건드리지 않아요.

## 단계

| 워크플로 | 잡 | 단계 | 필수 | 결과 | 걸린 시간 | 테스트 수 | 건너뜀 사유 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| - | 로컬 | 단계 목록이 워크플로와 맞는지 | 필수 | 통과 | - | - | - |
| tests.yml | macos | Show environment | 필수 | 통과 | 0.3초 | - | - |
| tests.yml | macos | Run full suite | 필수 | 통과 | 8분 55초 | 2116 | - |
| tests.yml | macos | Tests left no temp folders | 필수 | 통과 | 0.0초 | - | - |
| tests.yml | macos | (로컬 정리) 시험용 홈 · 임시 폴더 지우기 — rm -rf "$SUITE_BOX" | - | 통과 | 0.0초 | - | - |
| tests.yml | windows | Show environment | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run gating contract — token recovery | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run gating contract — codex usage | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run gating contract — server-only usage | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run gating contract — Codex without a session window | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run gating contract — credentials stay on their origin | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run gating contract — Gemini on Windows | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run gating contract — Gemini sign-in check | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run gating contract — Token Pet name and the 1.2.0 update path | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run gating contract — CLI state matrix | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Install Pillow (pinned in windows/requirements.txt) | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Check Pillow imports (a skip is not a pass) | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run gating contract — windows pet image formats | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run gating contract — small pet pill stays in the window | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run the port's own suite (known-failing on real Windows) | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run gating contract — pet metadata | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run gating contract — waiting-session hooks | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Install PySide6 for the settings-window measurement | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run gating contract — settings window tabs fit at 820 | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run gating contract — token-burn speech bubble | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run gating contract — event speech bubble | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run gating contract — session alerts, bubble and jump | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Sessions in Orca profiles and the Claude desktop app (TOK-127) | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run gating contract — waiting-session folder names | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run gating contract — real-machine rate limit | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run gating contract — first-run window | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run gating contract — temp folders are cleaned up | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Run gating contract — CLI signature check | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows | Tests left no temp folders | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | macos-bundle | Build the app bundle (unsigned) | 필수 | 통과 | 10.3초 | - | - |
| tests.yml | macos-bundle | Bundle hands a clean environment to the CLIs | 필수 | 통과 | 3.1초 | - | - |
| tests.yml | macos-bundle | Bundle installs the vendors' real CLIs (signature check) | 필수 | 통과 | 40.9초 | - | - |
| tests.yml | macos-bundle | (로컬 정리) 빌드 산출물과 번들용 홈 지우기 — rm -rf build dist "$BUNDLE_BOX" | - | 통과 | 0.1초 | - | - |
| tests.yml | windows-bundle | Install build dependencies | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows-bundle | Build the app folder (unsigned) | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows-bundle | Bundle hands a clean environment to the CLIs | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | windows-bundle | Bundle installs the vendors' real CLIs (signature check) | - | 건너뜀 | - | - | Windows 에서만 도는 단계 |
| tests.yml | real-macos | Installed CLIs and sign-in state | - | 건너뜀 | - | - | 실기기 러너에서만 보는 검사(그 기기에 깔린 CLI 와 로그인 상태) |
| tests.yml | real-macos | Vendors' current CLI releases pass the signature check | - | 건너뜀 | - | - | 실기기 러너에서만 보는 검사(그 기기에 깔린 CLI 와 로그인 상태) |
| tests.yml | real-macos | Session jump on real terminals | - | 건너뜀 | - | - | 실기기 러너에서만 보는 검사(그 기기에 깔린 CLI 와 로그인 상태) |
| tests.yml | real-windows | Installed CLIs and sign-in state | - | 건너뜀 | - | - | 실기기 러너에서만 보는 검사(그 기기에 깔린 CLI 와 로그인 상태) |
| tests.yml | real-windows | Vendors' current CLI releases pass the signature check | - | 건너뜀 | - | - | 실기기 러너에서만 보는 검사(그 기기에 깔린 CLI 와 로그인 상태) |
| tests.yml | real-windows | Session jump on real console windows | - | 건너뜀 | - | - | 실기기 러너에서만 보는 검사(그 기기에 깔린 CLI 와 로그인 상태) |
| security.yml | secrets | gitleaks 설치(판 고정 · sha256 확인) | 필수 | 통과 | 0.7초 | - | - |
| security.yml | secrets | gitleaks 자가 시험(심어 둔 가짜 키를 잡아야 한다) | 필수 | 통과 | 0.5초 | - | - |
| security.yml | secrets | gitleaks (PR 은 그 PR 의 커밋 · 그 밖은 이 브랜치의 이력) | 필수 | 통과 | 0.4초 | - | - |
| security.yml | deps | trivy 설치(판 고정 · sha256 확인) | 필수 | 통과 | 1.5초 | - | - |
| security.yml | deps | trivy (의존성 목록 · 읽은 라이브러리 수) | 필수 | 통과 | 1.3초 | - | - |
| security.yml | deps | trivy 자가 시험(취약한 견본에서 실패해야 한다) | 필수 | 통과 | 0.1초 | - | - |
| security.yml | deps | trivy (HIGH · CRITICAL 중 고친 판이 있는 것이면 실패) | 필수 | 통과 | 0.0초 | - | - |
| security.yml | sast | semgrep 설치(판 고정 · 이 job 의 venv) | 필수 | 통과 | 7.4초 | - | - |
| security.yml | sast | semgrep (ERROR 면 실패 · WARNING 은 기록) | 필수 | 통과 | 35.9초 | - | - |
| security.yml | workflows | zizmor 설치(판 고정 · sha256 확인) | 필수 | 통과 | 0.6초 | - | - |
| security.yml | workflows | zizmor 자가 시험(심어 둔 나쁜 워크플로를 잡아야 한다) | 필수 | 통과 | 0.5초 | - | - |
| security.yml | workflows | zizmor (medium 이상이면 실패 · 그 아래는 기록) | 필수 | 통과 | 0.1초 | - | - |
| - | 로컬 | 단계들이 작업 폴더를 바꾸지 않았는지 | 필수 | 통과 | - | - | - |
