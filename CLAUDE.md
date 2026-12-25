# CLAUDE.md — ClaudePet facts

This file holds facts about **this** repository: paths, symbols, commands, constants,
and the domain invariants of the log parsers behind spike detection.

The process rules that govern how agents work here — roles, Developer–Verifier
separation, red-before-green, evidence standards, the merge checklist, the release gate,
commit trailers — are in [AGENTS.md](AGENTS.md) and are not repeated here. Read both.

Rules below carry one of two tags, both defined in
[AGENTS.md §0](AGENTS.md#0-how-to-read-the-prohibitions):

- **[NEVER]** — no path exists; do not ask.
- **[ASK]** — permitted only with explicit authorization from the party named.

(A third tag, `[ASK-OP]`, marked hand-run signing until TOK-60. Signing, notarization and
publication now happen only in the release workflow and are `[NEVER]` by hand.)

Untagged text is guidance, or a correctness fact (see §0) — the tags govern permission,
never whether a number comes out right.

---

## What this is

ClaudePet is a macOS desktop pet that displays your Claude Code and Codex usage — always
the percentages the providers' own servers report, or the API cost in API mode. It is an
`LSUIElement` app (no Dock icon, no menu bar item — it draws a borderless always-on-top
window with an animated sprite and a compact one- or two-line usage summary pill), written in Python against PyObjC
(AppKit/Foundation), and shipped as a self-contained, Developer ID-signed and
Apple-notarized `.app` bundle built with py2app.

**The app is shown as "Token Pet"; its files are still named ClaudePet (since v1.2.1, TOK-59).**
Every name a person reads says Token Pet — the bundle's display name, the Windows version
resource and installer, menus, alerts and the settings title in four languages, the READMEs
and the site. What an installed copy's updater looks for did not move, because a 1.2.0 copy
cannot be taught new names: the release assets (`ClaudePet.zip`, `ClaudePet-universal.zip`,
`ClaudePet.dmg`, `ClaudePet-universal.dmg`, `claude-pet-win.zip`, `claude-pet-win-setup.exe`),
`ClaudePet.app` inside the zip and in `/Applications`, `ClaudePet\ClaudePet.exe`, the bundle
ID `me.yeongyu.claudepet`, the Inno `AppId` and install folder, the Run value, and the
settings, cache and keychain names. `setup.py` keeps `CFBundleName` = `ClaudePet` because
py2app names the `.app` and its executable from it; `release.sh`'s `sign()` writes
`CFBundleName` = `Token Pet` into the bundle and the embedded Python.framework just before
signing. `windows/installer.iss` deletes the old "Claude Pet" shortcuts on upgrade.
`tests/test_token_pet_rename.py` holds both halves, against rules copied from tag v1.2.0 — do
not rename a file, asset or identifier in that list without a path old updaters can follow.
This document still says "ClaudePet" where it means the code and the files.

**`claude_pet.py` is essentially the whole app** — a single module holding config,
i18n (en/ko/ja/es), log parsing for spike detection (Claude Code and Codex), the learned
spike limits, OAuth/keychain token reading, the Codex usage reader, the Admin API clients
(Anthropic and OpenAI), the AppKit UI, the settings panel, the updater, and the uninstaller.
The Windows port (`windows/claude_pet_win.py`, PySide6) imports this module and calls
the same core functions; it implements only the window, drawing, menu and settings dialog.
There is no package structure to navigate. Use `grep -n` on symbol names; line numbers
in any document (including this one) drift as the file changes, so treat every line
number as approximate and locate code by symbol. For the same reason this file quotes no
length for it: any figure written down here is stale by the next change, and a stale one
invites the reader to reason from it.

---

## Repo layout

| Path | What it is |
| --- | --- |
| `claude_pet.py` | The application. Everything below the UI layer lives here too. |
| `tests/test_log_estimate.py` | Unit tests for the Claude Code log parser that spike detection stands on (`parse_usage_entries`, `_weigh_usage`, `compute_usage`'s spike snapshot). The name is historical: nothing it covers produces a displayed number any more. |
| `tests/test_refresh_pile_up.py` | Issue #44: the usage worker runs one at a time on both platforms (the real `refresh_` and `PetWindow.refresh` are taken out of the source and run with a blocking fake), and the incremental `parse_usage_entries` returns what a full parse returns while not decoding old lines again — unreadable files and CR line endings included. Also: a usage cache emptied while a fetch runs is asked again, a late older fetch does not overwrite a newer one (also when both started at the same clock value), and rows are learned only with their own answer's key — real fetch and real learning in both platforms' workers. Synthetic logs in a temp directory only. |
| `tests/test_codex_usage.py` | Codex usage rows, the Codex session-log parser (`parse_codex_entries`), `codex_spikes`, and the OpenAI cost client (`fetch_codex_cost`). It is in the Windows CI job's list, so it runs on real Windows too. |
| `tests/test_server_only_usage.py` | Gates for the server-only change: no estimate anywhere, learned spike limits (`learn_limit`, `learn_lane`, `learn_server_limits`), per-provider spikes and API mode, the server-value reset jump, gauge filters, the two-section settings plan, the Codex menu items. |
| `tests/test_settings_and_install.py` | Counterexample tests for the settings transaction, the bundled-pet seed, and the updater. Most are written to fail against a specific wrong implementation — read the test before changing the code it pins. |
| `tests/test_updater.py` | Updater contract tests: asset selection, the update preflight, the zip-member scan, and the generated replacement shell script. Tests that need the real macOS tools skip **loudly** (stderr + `skipTest`) so a missing prerequisite cannot read as coverage. |
| `tests/test_updater_adversarial.py` | Adversarial gates for the updater transaction, deliberately sharing no fixtures with `test_updater.py`. Its header lists the plausible wrong implementations each fixture rules out. |
| `tests/test_mutation_instruments.py` | Tests the updater tests' *instruments*, not the app: whether the `str.replace` fault injections still find their needles in the generated script. `str.replace` cannot fail, so a reworded script would silently turn those tests into no-ops. |
| `tests/test_manual_update_transaction.py` | Behavioural gates for `build_app.sh`'s install/update transactions. It never sources or executes the script — it extracts the reviewed function as text, pins it by source hash, and runs the fragment under a temporary directory with shimmed tools. |
| `tests/test_upload_artifact_gate.py` | Behavioural gates for `release.sh`'s `verify_upload_artifact` — that a missing, corrupt, or unknown-extension artifact fails rather than passing vacuously, and that an upload must contain exactly one `.app` at the root. The script is never sourced or dispatched: only that one function's text is brace-matched out of a copy and sourced as a fragment, which has no `case` to fall through to. `ditto`, `hdiutil`, `mktemp`, `$PY` and the signing tools are replaced by shims ahead of `/usr/bin` on a sandbox `PATH`, with `HOME`/`TMPDIR` under a temp directory and `CDPATH` cleared, so nothing is extracted, mounted, signed or uploaded for real. It pins the reviewed SHA256 of `release.sh`, `verify_release_artifact.py` and `claude_pet.py`, and refuses to run when any of the three has changed. |
| `tests/test_release_gate.py` | Packaging-gate tests built from real trees on disk rather than substring greps over the build scripts, each written so that deleting the check it targets makes it fail. |
| `tests/test_release_artifact_preflight.py` | Gates for `verify_release_artifact`'s delegation and its local code-leaf check. Signing and notarization are represented by a fake `validate_update_app`; no signing tool or release shell is invoked. |
| `tests/test_signing_contract.py` | Live contract tests for the argv handed to the macOS signing tools — they run the real binary against a real bundle, because a mocked `subprocess.run` cannot validate an *argument*. |
| `tests/test_source_guard.py` | Behavioural tests for the zsh source guards in both scripts. Each script is copied to a temp directory and its bottom dispatch replaced by a marker, so no destructive arm is ever reached. |
| `tests/test_partial_copy_seeding.py` | Seeding tests for a copy that dies *midway through a file*, a different state from one that never starts. |
| `tests/test_seeding_identity.py` | Identity-bound cleanup gates for bundled-pet seeding. Both roots are passed explicitly and live under a realpath temp directory; `USER_PET_HOME` and the process `HOME` are never consulted. |
| `tests/test_v020_boundaries.py` | Upgrade-boundary verification for v0.20. Fail-closed: it refuses to run unless launched with the allow-list environment its header specifies. |
| `tests/test_autostart.py` | Gating tests for the "Start at sign-in" menu item: the status table, the toggle's truth table, the `do_uninstall()` ordering, the TR keys, and the menu wiring (by AST, no GUI). Every service is a fake; `sys.modules["ServiceManagement"]` is a tripwire for the duration of the module. |
| `tests/test_cli_install_login.py` | Gates for installing and signing in to the three CLIs from the app: release lookup, staged download and hash, single-entry extraction, signature check, the app-private bin, the daily update, each provider's sign-in, the "AI connections" rows, and the macOS wiring (by AST). Every server, archive and CLI is a stand-in under a temp directory; nothing is downloaded or run for real. |
| `tests/test_cli_signature_encoding.py`, `ci/cli_signature_e2e.py` | TOK-122: the signature check on an installed CLI. The unit file (no downloads) holds that every child's text output is read through `_tool_text()` — never bare `text=True`, which in the shipped macOS app decodes as strict US-ASCII — that "signed by someone else" (`signature`) and "could not check" (`signcheck`) are told apart, that the log names a team and never a path, and that the four jobs below run the script. The script installs the vendors' **current official releases** of all three CLIs with the app's own `install_cli()` into a temporary home where no CLI exists (`--cli-signature-probe`, `cli_signature_probe_main()`): download and signature, `--version` runs, the app finds it, and the settings row goes from "not installed" to "sign-in needed". The other Mac architecture is checked for its signature only. It never signs in, and does not run `agy -p /usage` when the machine's own Gemini sign-in is visible (Windows Credential Manager). It fails when any step fails, when the check also accepts a file as another vendor's, or when a download fails twice. It runs in `real-macos` / `real-windows` from the source (macOS under an ASCII locale) and in `macos-bundle` / `windows-bundle` against the built app. |
| `tests/test_gemini_login_check.py` | TOK-61: a signed-in Gemini is never offered [Sign in] (`gemini_link_state`, `ai_connect_detail`, the check before the sign-in window), a failed read is retried soon, and `child_env()` keeps the bundle's `SSL_CERT_FILE` / `SSL_CERT_DIR` away from every child. In the Windows CI job's list. |
| `tests/test_gemini_windows.py` | The Windows side of Gemini reading, run on macOS by switching `sys.platform` and on real Windows in CI: where `agy.exe` is looked for, the credential probe's answer format, the `rundll32.exe` stand-in, `taskkill`. |
| `tests/test_cli_state_matrix.py` | The provider × state × action scenario table (TOK-62): Claude Code / Codex / Gemini × not installed, installed only, signed in and readable, signed in with a certificate / network / server error, sign-in demanded — and for each, the settings row, what starting the flow launches, and whether values show. Fake CLIs run as real processes, and the Gemini sign-in window's script is actually executed (bash, PowerShell on Windows) per language and per `agy` ending. It is in the Windows CI job's list. The standard it pins: with sign-in data present the app never offers or opens a sign-in — it reads; a failed read is retried, not turned into [Sign in]. Since TOK-63 it also holds the shape of the line for all three providers and both adapters: session then weekly whatever order the server sends, no value shown twice, and no "5 hours" wording in anything a user reads. |
| `tests/test_waiting_session.py` | TOK-95: Claude Code 세션 알림. 훅 계획(이벤트·`async`·`timeout`, Windows 는 `shell: powershell`), `~/.claude/settings.json` 을 넣었다 빼면 바이트가 같다는 것(여러 원본, 잘못된 파일은 거절하고 그대로 둠, 모드·symlink 유지), 진짜 `/bin/sh`·PowerShell 로 훅 명령을 돌려 받는 쪽이 있든 없든 0 으로 곧 끝나는 것, 메모리 전용 `WaitBoard`, 필 `notice` 구간, 설정 키와 연결(AST). 임시 HOME 만 쓴다. Windows CI 잡 목록에 있다. |
| `tests/test_settings_tabs.py` | TOK-116: the settings window is 820 × 652 on both ports, its right column is the "AI connections" / "Alerts" tabs, every Alerts-tab widget sits where `settings_tab_rect()` says (inside the column, below the tab bar, no overlaps), and no Alerts-tab text is cut off in en/ko/ja/es — measured with AppKit's own widget sizes in the macOS job and Qt's on real Windows (the Windows CI job installs the pinned PySide6 for it). Each platform's measurement skips loudly elsewhere. |
| `tests/test_waiting_folder.py` | TOK-115: 승인 대기 세션의 폴더 이름 — 기록의 `cwd` 끝 한 칸, 세션 값이 기록 폴더 밖을 못 가리킴, 보이는 대기만·대기 하나에 한 번·풀리면 버림, 폴더 코드가 쓰기·기록·전송을 하지 않음(AST), 훅 명령에 여전히 `cwd` 없음, 두 포트의 메뉴 연결. 임시 폴더만 쓴다. Windows CI 잡 목록에 있다. |
| `tests/test_usage_bubble.py` | TOK-118: 토큰 소비 말풍선 — 시간당 합계, 28일 자르기, 기록 파일에 개인 값 없음, 평소 = 중위값(평균 아님, 이상값 시험), 근거가 적으면 판정 안 함, 대기 시간·다시 켠 뒤 반복 없음, Gemini 는 사용량 변화, 말풍선 문구가 잘리지 않음(AppKit·Qt 실측), 설정 키·연결. 임시 폴더만 쓴다. Windows CI 잡 목록에 있다. |
| `tests/test_event_bubble.py` | TOK-176: 이벤트 말풍선 — 기간은 이벤트 서비스와 같은 두 시각(한국 시간 12월 25일 0시부터 1월 2일 0시 전까지), 앱이 뜨고 20초 뒤·4시간 간격·다시 켜도 지킴, 다른 말풍선을 기다림, 마우스가 위에 있으면 유지, 한 번 받으러 갔거나 산타 펫 둘 중 하나라도 있으면 끝(페이지를 못 열면 끝이 아님), 메뉴 항목은 둘을 다 넣기 전까지, 펫 폴더는 말하려는 박자에만 읽음, 여는 주소의 값, 이벤트 코드가 접속·실행·파일 열기를 하지 않음(AST), 두 포트의 연결, 문구가 잘리지 않음(AppKit·Qt 실측). 임시 폴더만 쓴다. Windows CI 잡 목록에 있다. |
| `tests/test_session_pick_later.py` | TOK-127: 훅이 설정 파일 전부(Orca 프로필 포함)에 들어가고 빠짐, 새 프로필은 다음 확인 때, 데스크톱 앱·예약 실행 세션은 Claude.app 으로만, 갈 곳 모르는 행은 기록의 폴더로 찾고 못 찾으면 알림, 섞여 쌓인 세션이 각자 제 곳으로, 베타 기본 꺼짐·켜면 표시·끄면 사라짐. 진짜 셸로 훅을 돌린다. Windows CI 잡 목록에 있다. |
| `tests/test_session_jump.py` | TOK-118: 승인 대기·작업 끝 — 짧은 필 글자(⏳ 대기 / ✓ 완료), 새로 생기면 말풍선 한 번(여럿은 하나로), 누르면 그 세션으로(하나면 바로·여럿이면 목록), Orca `terminal switch`·Terminal/iTerm AppleScript(tty 이스케이프)·앱 앞으로·Windows 창 찾기(대역), 닫힌 터미널·orca 없음·자동화 거절의 물러남, 훅 새 형식(tokenpet2)과 옛 형식, 켠 사용자의 settings.json 은 우리 줄만 바뀜, 데려갈 곳은 메모리에만. Windows CI 잡 목록에 있다. |
| `tests/test_first_run.py` | TOK-49: the first-run window — shown only when there is no config file at launch (`first_run_due`, decided before anything can create the file), default ticks, what [Start] / [Later] save, the one-at-a-time install-and-sign-in queue (`start_first_run_connects`), the four-language hints, `FIRST_RUN_LAYOUT` inside the window with no overlap, and every text measured with AppKit (macOS job) and Qt (Windows job). In the Windows CI job's list. |
| `windows/tests/test_win_ai_connect.py`, `windows/tests/test_win_gemini.py` | The port's wiring for the two above, by AST (PySide6 is not needed to run them). |
| `verify_pet_payload.py` | Build gate: checks that the bundled `.claude_pet` payload actually landed in an artifact and matches the repo source byte for byte. It reads the expected file list out of `claude_pet.py`'s `BUNDLED_PET_README` / `BUNDLED_PET_IDS` / `BUNDLED_PET_FILES` via AST rather than importing it, so adding a pet cannot leave a hardcoded count checking the wrong number. Called by `release.sh` (`build`, and per-artifact before upload) and by `build_app.sh`. |
| `verify_release_artifact.py` | Release gate: inspects the zip/dmg **that will be uploaded**, not a build directory. `scan` checks archive safety before any byte is extracted, `app` checks that the bundle's `Contents/Resources/claude_pet.py` is byte-identical to this checkout's and then hands the bundle to the updater's own preflight, `assets` checks the upload list against the updater's asset-name table. The code-hash check is the one the updater cannot do — it has no original to compare against, and a signature says *who built it*, never *what is inside*: a stale bundle re-signed today passes every other check. It **calls** `claude_pet`'s `_zip_members_are_safe` and `validate_update_app` rather than reimplementing them — which is why its diagnostics carry an `[update]` prefix. |
| `ci/bundle_cli_env_check.py` | CI check run against the **built artifact**, not the source (`macos-bundle` / `windows-bundle` jobs): starts the unsigned `.app` / PyInstaller exe with the hidden `--cli-env-probe <out.json> --agy <fake>` argument (`cli_env_probe_main()`), then requires that `cli_env()` for all three providers, `_agy_env()` and the Gemini sign-in window's script hand the CLI no `SSL_CERT_FILE` / `SSL_CERT_DIR`, and that `curl https://www.google.com` succeeds in each. py2app's boot script sets both variables to a path that does not exist; a source run never has them, which is how 1.2.0 passed CI and failed on a real Mac. |
| `ci/real_machine_check.py`, `ci/SELF_HOSTED_RUNNERS.md` | The self-hosted jobs (`real-macos` / `real-windows`): the machine's real CLIs and real sign-in state — signed in means usage values are read, the row offers no [Sign in], and nothing opens. They are blocking gates: they run on same-repository pull requests, `main`/`dev` pushes and manual runs (never on a fork's pull request, and not again on a tag push), a release is published only when both are green on `main` for the tagged commit — `release.yml`'s `gate` job checks exactly that — and a machine with no provider signed in fails rather than passing with nothing verified. A provider's HTTP 429 (TOK-99) is read again once after the server's `Retry-After` (capped at `RATE_LIMIT_MAX_WAIT`, `RATE_LIMIT_DEFAULT_WAIT` without one); a second 429 marks that provider "not checked (rate limited)" rather than failed, while a rejected sign-in (401/403) fails, and so does a run that verified no provider at all. Since TOK-122 `macos` (the full suite) and `macos-bundle` run on `token-pet-mac-1` too, under the same condition, with `HOME` and `TMPDIR` in `RUNNER_TEMP`; a fork's pull request therefore has no macOS job. Each job has a per-branch `concurrency` group that never cancels a run in progress. The runners are the two existing organization runners in the `token-pet` runner group (`token-pet-mac-1`, `token-pet-win-1`); the macOS one must run without `SessionCreate` in its LaunchAgent, or the login keychain reads as locked and nothing can be verified. |
| `ci/runner-hooks/` | TOK-128: the originals of the organization runners' job-completed hook (`.sh` for macOS/Linux, `.ps1` for Windows). A job that leaves anything untracked in its workspace — ignored files included — fails, so every job that can run on our runners ends with an `if: always()` step running `git clean -ffdx`; `tests/test_release_workflow.py` holds that. The runners use installed copies, not these files (`ci/SELF_HOSTED_RUNNERS.md`). |
| `tests/test_real_machine_rate_limit.py` | TOK-99: `ci/real_machine_check.py`'s rate-limit handling with stand-in answers only — 429 then success is verified after one wait, 429 twice is not checked and not a failure, nothing verified fails, 401 fails, other errors are not read again, `Retry-After` forms and cap — and the real-machine jobs' `concurrency`. In the Windows CI job's list. |
| `tests/temp_sandbox.py`, `ci/temp_leftover_check.py`, `tests/test_temp_leftovers.py` | TOK-126: tests leave no temporary folders. The app never deletes its `claudepet-open-*` folder (a running `agy` may be using it), and tests that reset `_gemini_cache` made a new one each time — about a hundred per suite run. A test module that reaches `_gemini_fake_open_dir()` or `gemini_cli_cwd()` takes `setUpModule, tearDownModule = module_hooks()` from `temp_sandbox`, which keeps everything in one folder and removes it. After the suite, the `macos` and `windows` jobs run the check, which fails when a name of ours (`PREFIXES`) is left in the job's temp folder; it is never run on a machine's real temp folder, where a running app's own folders live. `ci/real_machine_check.py` removes only the folders it made itself. |
| `.github/workflows/auto-tag.yml` | The tag, created by CI (TOK-64): runs when `tests.yml` finishes (`workflow_run`), and only for this repository's own successful push run on `main`. `ci/release_ci.py auto-tag` asks the server again and, when every job of that run is `success`, the commit's `APP_VERSION` is greater than the latest published release and the `vX.Y.Z` tag does not exist, creates the tag on that commit and starts `release.yml` on it by `workflow_dispatch` (a tag made with `GITHUB_TOKEN` raises no push event). A merge that does not raise the version ends green with nothing done; a raised version without its release-notes section ends red, untagged. GitHub-hosted runner only; write permission for the tag and the dispatch, nothing else. |
| `.github/workflows/release.yml`, `ci/release_ci.py`, `ci/release_mac_gate.zsh` | The release, run by CI (TOK-60): a run on a `vX.Y.Z` tag — started by `auto-tag.yml` — → `gate` (tag == version, notes section, commit on `main`, that commit's `main` CI all green) → `mac` (`release.sh` step by step on `token-pet-mac-1`, then the upload gate) and `win` (`build_win.py` on `token-pet-win-1`) → `publish` (draft, six assets, size and SHA-256 compared, then public). `workflow_dispatch` on a branch is a dry run that publishes nothing. `release_mac_gate.zsh` *sources* `release.sh` — inert because of the source guard — to reuse `verify_upload_artifact` and `gen_release_notes` instead of copying them. See [Release procedure](#release-procedure). |
| `tests/test_release_workflow.py` | Static gates for the three workflow files and the pure decisions in `ci/release_ci.py`: `auto-tag.yml` runs only when `tests` finishes, its job requires this repository's own successful push run on `main`, and neither it nor `site-sync.yml` — the two `workflow_run` workflows — has a self-hosted job; an unbumped merge, a lower version, an existing tag and a red `main` run tag nothing (`auto_tag_decision`); `release.yml` runs on version tags and manual runs only, never on `pull_request`; signing waits for `gate`; `release.sh` is called one subcommand per step and never as `publish` / `all` / `ship`; no repository secret; write permission in `publish` only; no input can turn a manual run into a publication; every self-hosted job in a workflow that runs on pull requests carries the same-repository condition; and what counts as a green `main` run and as identical uploaded assets. No YAML parser — the suite is stdlib only. |
| `.github/workflows/indexnow.yml`, `ci/indexnow.py` | IndexNow notification (TOK-19): on `page_build` (GitHub Pages builds `main`'s `docs/` itself), the built commit is compared with its first parent and only the changed pages listed in `docs/sitemap.xml` are sent to `api.indexnow.org` (an asset change counts as the home page; nothing is sent when no page changed). The key is the one `docs/<32 hex>.txt`; 429 is a warning, any other refusal fails. Not a merge gate — it runs after the merge. `tests/test_indexnow.py` holds it with stand-in answers. |
| `.github/workflows/site-sync.yml`, `ci/site_sync.py` | The site follows GitHub Releases (TOK-133). `ci/site_sync.py` reads the published releases from the API and rewrites the parts of `docs/index.html` that name a release: the list between `<!-- releases:start … -->` and `<!-- releases:end -->` (the newest six, up to four notes each — the top-level bullets under the `**vX.Y.Z**` line of the release body), the version chips (`#ver`, `#ver2`, `.verx`), the two links (`#verChip`, `#relnotes`) and the JSON-LD `softwareVersion` / `releaseNotes` / `dateModified`; and the home page's `lastmod` in `docs/sitemap.xml`. So a release note is edited on GitHub, never in that block. Remote text is escaped, only `code`, bold and link text survive, and every address is built from the tag instead of taken from the API. The workflow runs when the `release` workflow finishes (`workflow_run` — a release published with `GITHUB_TOKEN` does not start `on: release`), when a release is edited by hand, once a day and on a manual run; on `ubuntu-latest` only. It runs the site tests on the rewritten page and then commits the two files straight to `main` as `github-actions[bot]` — that push starts no other workflow, and the release gate checks ancestry, not the tip. A push made with `GITHUB_TOKEN` does not start a GitHub Pages build either, so the job then asks Pages for one (`POST /pages/builds`, with the job's `pages: write`) and waits until a build that holds `main`'s `docs/` is reported as built, failing otherwise — on every run, so a build an earlier run missed is asked for again; and because that build's `page_build` event starts no workflow, a second job sends the changed page to IndexNow with `ci/indexnow.py`. Exit codes: 0 written or up to date, 1 `--check` found the page behind, 2 the page has lost one of those places (nothing is written), 3 the releases could not be read. `--from FILE` reads a saved API answer instead of the network. |
| `tests/test_site_sync.py` | TOK-133: `ci/site_sync.py` with stand-in releases — which releases count (no draft, prerelease or odd tag), how a body is read, what the list may hold, that nothing else in the page moves and a second run writes nothing, the command's exit codes, that the committed page agrees with itself (list, chips, links, JSON-LD), that the page's own script reads a release body exactly as the Python does (the JS between the two `release notes` comments runs under `node` on the same bodies), and the workflow's triggers, condition, permissions and order of steps, the Pages build it asks for and waits on after a push, and the IndexNow job. |
| `tests/test_site_machine_plates.py` | TOK-133: the machine's plates and the page's words agree. `docs/assets/tm/parts.js` is built under node with stand-ins for everything it is handed (three.js, the toy materials, the pet, the browser), which is how the plates it names are read: the page's sections are the cabinets in the same order with the base under them, and the ladder of chapters has a step for each; every `data-at` element of a chapter has its plate (`chapter.name`, or `…@wide` for a wide window) and every plate its element (the two button solids under the download links are the listed exception); each chapter has one headline, on the sign, and it is what `aria-labelledby` names; a chapter's longer text (`#more-<chapter>`) exists exactly where the machine raises a card, with a button for it in the same chapter; every card ends with one button of its own that puts it away (the longest cut of a card lies over the button that raised it), and each cut of a card is longer than the one before; nothing of a card stays hidden where the machine is not drawn (`html` without the class `tm`); the base has one button and it leads to the downloads; every chapter and the base have a backdrop colour and `theme-color` is the first chapter's. Says so on stderr and skips when node is missing. |
| `tests/test_site_icons.py` | TOK-133: the home page and the privacy page name the same icons by relative addresses and each is a file under `docs/`; `docs/favicon.ico` is an icon file with the 16 and 32 px sizes; the iPhone icon is 180 px square with no transparency. |
| `tests/test_site_not_found.py` | TOK-133: `docs/404.html`, the page GitHub Pages answers unknown addresses with, asks not to be indexed and is not in the sitemap; every address in it is a full `https://` one or starts at the site's root (the page is served at any depth) and leads to a file under `docs/` or a part the home page has; each language says every line the markup has a place for. |
| `tests/test_site_machine_modules.py` | TOK-133: every file the pages name by `href`, `src` or `url(...)` is a file under `docs/`; the home page starts the machine with one module (`import("./assets/tm/main.js")`) and preloads exactly the modules reached from it through relative imports — none missing, none left over; `docs/assets/tm/` holds no module that nothing imports, and what stood there before (`space.js`, `space/`, `world.js`, `world/`) is gone; the page and `parts.js` name the same pets, each has its pictures (`pets/<pet>-{color,relief}{,-s}.webp`, `faces/<pet>.webp`, `sprites/<pet>.webp`) and no picture is of a pet that is gone; the rows and frame counts `parts.js` plays before `sprites.json` arrives are true of every sheet; the height the relief pictures are written for (`HMAX` in `make_site_sprites.py`) is the depth `pet.js` pushes them out by. |
| `tests/test_site_words_and_hooks.py` | TOK-133: the page's four word tables (en, ko, ja, es) hold the same keys, every key the markup (`data-i18n`, `data-i18n-attr`), the page's script or the machine's modules ask for is in them, and none is carried that nothing asks for; and the names the page and the modules call one another by exist — what the page tells the machine (`stage.go(...)`) is in what `main.js` hands back, what the modules ask the page for (`host.*`) is in what the page hands over, what `main.js` reaches for in the machine (`M.*`) is what `parts.js` gives it, and what `parts.js` asks for (`env.*`) is what `main.js` hands it. |
| `tests/test_security_gitleaks_scope.py` | TOK-76: what `security.yml`'s gitleaks step scans. A pull request scans its own commits (`base..head`, merge commits left out); a push, the weekly run and a manual run scan the history of the checked-out `HEAD`; never `--all`, which is what gitleaks does without `--log-opts` and what let one branch's line fail an unrelated pull request. The step's `run:` body is taken out of the workflow and executed with bash in a temporary repository, with a `gitleaks` stand-in that records its arguments. |
| `.github/workflows/security.yml`, `.gitleaks.toml` | The security checks (TOK-2, TOK-83), a workflow of its own beside `tests.yml`: `secrets` (gitleaks — the commits this run is responsible for), `deps` (trivy — the dependency manifests; a HIGH or CRITICAL finding that has a fixed version fails), `sast` (semgrep — ERROR fails, WARNING is recorded; a workflow file it could not read to the end fails too) and `workflows` (zizmor — the workflow files themselves: actions not pinned to a commit, event text inside `run:`, broad permissions, dangerous triggers; medium or higher fails). Every tool is a pinned version, and each download is checked against a pinned SHA-256. **Each job first shows that it can fail**: it runs the same tool on a bad sample planted in the runner's temporary folder (a made-up key, a vulnerable pin, bad code, a bad workflow) and fails when the sample is not caught. A fork's pull request always runs on `ubuntu-latest`, whatever `CI_RUNNER_MACOS` holds. An exception is a confirmed false positive only, written with its reason: `.gitleaks.toml`, `.trivyignore`, a `nosemgrep` comment on the line, a `zizmor: ignore[...]` comment on the line. |
| `tests/test_security_workflow.py` | TOK-83: what `security.yml` must keep. Every job uses the one runner expression that sends a fork's pull request to `ubuntu-latest` before the repository variable is looked at, and no workflow uses `pull_request_target`; the token is read-only and is not left in the checkout; every download is compared with a pinned SHA-256 and every action is pinned to a commit. The self-test and verdict steps are taken out of the workflow and executed with bash against stand-in tools: a tool that catches the planted sample passes, a tool that finds nothing — or dies — fails the job, and a finding never ends green. |
| `build_app.sh` | Fast local build: assembles `ClaudePet.app` from `claude_pet.py` + `frames/` + `.claude_pet/`. **It does sign** — `sign_app` uses the Developer ID when one is present, ad-hoc otherwise. `build` / `install` / `update` subcommands; anything else prints usage and exits 1. |
| `release.sh` | Real release: py2app build → Developer ID sign → notarize → staple → zip/dmg. Beyond `build`, its subcommands are run by `release.yml` only. |
| `setup.py` | py2app configuration. |
| `launcher.c` | Tiny Mach-O launcher — the bundle executable must be Mach-O to be code-signable. |
| `entitlements.plist` | Hardened-runtime entitlements for the **released** app (`release.sh`). An allowlist: the two keys the bundled Python needs for its own code, plus `com.apple.security.automation.apple-events` (TOK-118 — a session alert's click brings its Terminal/iTerm tab forward through AppleScript, which macOS asks the user to allow once). No key that lets other code into the signed process (`tests/test_macos_entitlements.py` pins the list). |
| `entitlements-local.plist` | Entitlements for the fast local build only (`build_app.sh`), whose Python loads a framework and extension modules from outside the bundle. Never used for a release. |
| `frames/` | Sprite frames for the built-in pet, plus `frames-manifest.json`. |
| `fonts/` | `Pretendard-SemiBold.ttf` (OFL 1.1, licence beside it; the TrueType build, because the CFF build rendered roughly at small sizes on Windows) — the summary pill's typeface, bundled so every machine draws the same glyphs (the intent is that the Windows port, developed on the `windows` branch, loads the same file). `setup.py` ships it as a resource with `ATSApplicationFontsPath`, `build_app.sh` copies it in both `build()` and `update()`, and `verify_release_artifact.py` refuses an artifact without it. |
| `.claude_pet/` | The pets shipped **inside the app**: four `README*.md` plus `pets/{dog,elephant,fox,scorpion}/{pet.json,spritesheet.webp,preview.png}` — 16 tracked files. `setup.py` ships it as a resource and `build_app.sh` copies it in both `build()` and `update()`, so a code-only refresh does **not** leave the bundled tree stale. Distinct from `~/.claude_pet/`, the user's own directory this one seeds into. |
| `make_icon.py` | Generates the app icon. |
| `make_social_preview.mjs` | Rebuilds the site's sharing image `docs/assets/social-preview-machine.jpg` (TOK-133): the site's own first screen — the real toy machine with the pet in its showcase — drawn by headless Chrome at 1200 x 630, with the name, the page's first paragraph and one line beside it on the wall, set by the page's own style sheet and a few rules the script adds. Nothing is drawn by hand. Needs Node 22+, Google Chrome with WebGL and the network (three.js and the typeface come from jsDelivr); no packages. A changed picture gets a new file name — sharing caches keep an image per address — and `tests/test_site_social_preview.py` holds the places that name it together. |
| `make_site_icons.py` | Rebuilds the site's icons from the app's icon `release/icon.icns` (TOK-133): `docs/favicon.ico` (16, 32, 48 px), `docs/assets/icon-192.png` (the tile with its round corners, for tabs) and `docs/assets/apple-touch-icon.png` (180 px, no transparency). No new art is drawn. Needs Pillow. |
| `make_site_sprites.py` | Rebuilds the site's pet art (TOK-133): `docs/assets/sprites/<pet>.webp` — the six rows the page plays (idle, waving, jumping, failed, waiting, running) at 192 x 208 — with `sprites.json`, the rows and frame counts the page reads; `docs/assets/pets/<pet>-color.webp` and `-relief.webp` — the pet at rest (768 x 832) and its surface (normals and height), the two pictures `docs/assets/tm/pet.js` draws a lit relief from, plus a 192 x 208 pair (`-s`) for a pet only ever seen small; and `docs/assets/faces/<pet>.webp`, its head, for the button that picks it. All of it is cut from art already in the repository — `frames/` for the cat, `.claude_pet/pets/<pet>/spritesheet.webp` and `preview.png` for the bundled four (the cat has no large original, so its picture at rest is its first idle frame enlarged) — and the height is computed from the silhouette and the picture's dark lines, not drawn. No new art is drawn. Needs Pillow with WebP, NumPy and SciPy. |
| `RELEASE_NOTES.md` | User-facing changelog, in Korean, newest first. Consumed by `release.sh` as the GitHub release body. |
| `README.md`, `README.ko.md`, `README.ja.md`, `README.es.md` | User docs. |
| `docs/` | The GitHub Pages site (`CNAME`, `sitemap.xml`, `llms.txt`, `llms-full.txt`, `privacy.html`, `404.html` for addresses the site does not have, assets). `docs/index.html` is the whole home page — markup, styles, script and the four languages' words in one file, with no build step. `docs/assets/tm/` is what draws it (TOK-133): the page is one toy machine in one three.js scene (three.js 0.172.0 from jsDelivr, named by the page's import map with integrity hashes) — twelve cabinets stacked into a tower, one for each chapter (a sign with the headline, a bay with that chapter's mechanism, a console with its one line and its controls), on a base that is where the machine's capsules come out (the page's closing line, the pet that was chosen in a capsule, one button that leads back to the downloads) and stands on a shelf whose edge carries the page's last lines. Native scroll moves the camera down the tower (`main.js`), and every word stays a real element of the page, pinned to a plate of the machine with a `matrix3d` (`data-at` names the plate; `parts.js` builds the cabinets and their plates, `core.js` the stage and the materials, `pet.js` the pet as a lit relief). A window is either tall (a phone, a foldable folded or open: one cabinet fills it and a chapter's longer text is a paper card its button raises — cut to the shortest of three lengths that holds what the language has to say: over the bay, over the bay and the sign, or over the whole face of the cabinet, with its own button to put it away) or wide (780 px or more and clearly wider than tall: the machine at the left, the longer text on the wall beside it). On a screen too short to show a whole cabinet at a size its words can be read at (a phone held sideways) the machine keeps a readable size and the page rides down each cabinet before it goes on to the next. Safari on an iPhone colours its own bars from the page but looks again only when something fixed at that edge comes or goes (on a foldable's outer screen the bar stands at the side), so on those devices `main.js` lets a sliver at the right edge (`.edge`) come and go while the backdrop changes colour. The page works without it: with no WebGL, no script, a module that fails or does not start within 20 seconds, or `?flat=1`, it is a plain document with every chapter's text in place; with reduced motion the camera follows the scroll without its swing between cabinets and nothing moves by itself. `privacy.html` and `404.html` are plain pages in the machine's colours. The release list in the page is written by `ci/site_sync.py`. |
| `docs-design/` | Design notes for long-horizon work (e.g. `self-login-oauth.md`). |
| `build/`, `dist/`, `dist-universal/` | Build output, fully gitignored (`build/`, `dist/`, `dist-universal/` entries in `.gitignore`). |
| `release/` | **Mixed, and NOT gitignored as a directory.** See the warning below — this is the one path in the repo that punishes a directory-wide delete. |

### `release/` is mixed — never delete it as a directory

**[NEVER] run `rm -rf release` or any directory-wide delete of `release/`.** Unlike
`build/` and `dist/`, this directory is not gitignored and is not purely generated. It
holds four different kinds of file at once:

| Path | Status | If deleted |
| --- | --- | --- |
| `release/icon.icns` | **tracked** | Recoverable from git, but still an unintended change. |
| `release/ClaudePet.iconset/` | untracked, **not** ignored, **user-owned** | **Unrecoverable.** |
| `release/icon_1024.png` | untracked, **not** ignored, **user-owned** | **Unrecoverable.** |
| `release/*.zip`, `release/*.dmg` | ignored by the `*.zip` / `*.dmg` patterns in `.gitignore` | Regenerable by `release.sh`. |

So `rm -rf build dist release` — which looks like ordinary build hygiene, and is the
shape of command an agent reaches for when told to start from a clean state — destroys
two user-owned files that no git operation can restore. `release.sh` manages its own
outputs; there is no task that requires you to clear this directory by hand.

### User-owned files

**[ASK]** These untracked files are the user's. No agent may modify, add, or delete them
on its own authority, and **no assignment can license it** — under
[AGENTS.md §4](AGENTS.md#4-preserving-untracked-work) an assignment may only name paths
that do not yet exist or that the assigning party created, so naming one of these grants
nothing. Only the user can authorize touching them, directly, per file.

- **`diag.py`**
- **`release/ClaudePet.iconset/`**
- **`release/icon_1024.png`**

This list is not the definition and is not exhaustive: an untracked path missing from it
is still off-limits. Do not infer that anything absent here is fair game.

These files are expected to stay untracked forever, so this repository's working tree
permanently shows `??` entries. That is the normal state and does **not** mean the tree
is dirty — see [AGENTS.md §6](AGENTS.md#what-clean-tree-means-here) for why that matters
before a release, and why `git clean` is never the way to get a clean tree here.

---

## Run, test, build

### Run

```sh
python3 claude_pet.py            # runs the GUI (needs pyobjc)
python3 claude_pet.py --report   # CLI usage report, no GUI
CLAUDE_PET_DEBUG=1 python3 claude_pet.py   # logs token-read path to ~/claudepet_debug.log
```

### Test

```sh
python3 -m unittest discover -s tests -v
```

**Run it from the repository root.** `python3 -m unittest` puts the current working
directory on `sys.path`, which is the only reason `import claude_pet` inside the tests
resolves.

Known issue: **`tests/` has no `__init__.py`**, so it is not an importable package. The
command above works from the repo root, but three nearby invocations fail, and the
failures look like problems with the code when they are not:

- from any other directory (`python3 -m unittest discover -s /path/to/claude-pet/tests`)
  → `ModuleNotFoundError: No module named 'claude_pet'`
- with an explicit top-level dir (`python3 -m unittest discover -s tests -t .`)
  → `ImportError: Start directory is not importable: 'tests'`
- running the file directly (`python3 tests/test_log_estimate.py`)
  → `ModuleNotFoundError: No module named 'claude_pet'`

**[ASK]** Do not create `tests/__init__.py` to fix this. `tests/` is not yours to
restructure unless that change is explicitly assigned to you.

This list covers only failures caused by the missing `__init__.py`. It is not a general
troubleshooting guide: a `ModuleNotFoundError` naming a package other than `claude_pet`
is a missing dependency (`pyobjc`), and an import error raised from inside
`claude_pet.py` itself is a real code problem. Match the exact message before assuming
this is your cause.

### Build

```sh
./build_app.sh build      # build ClaudePet.app in the repo. Nothing else.
./build_app.sh install    # local build → /Applications → restart. For day-to-day testing.
./build_app.sh update     # refresh the installed bundle in one transaction, restart.
./release.sh build        # py2app build only, unsigned. Safe to run.
```

**Both build Pythons must import `ServiceManagement`.** `build_app.sh` takes the first
`python3` it finds (pyenv on the maintainer's Mac). `release.sh` builds with the python.org
universal2 Python, `UPY`, and `PY` now defaults to that same interpreter (still overridable);
the arm64 build runs it as arm64 and thins the bundle to arm64. The "Start at sign-in" toggle
imports the `ServiceManagement` framework at call time and `setup.py` lists it for py2app. A
bundle built from a Python that lacks `pyobjc-framework-ServiceManagement` shows the menu item
disabled on every machine — that happened on 2026-09-13 with pyenv's Python.
`check_build_python()` in `release.sh` refuses, before building, an interpreter that cannot
import `py2app`, `objc` and `ServiceManagement`.

**The release build Python's deployment target must be ≤ macOS 12.0.** py2app ships the
building interpreter's own `Python.framework` and extension modules, so their minimum macOS
becomes the app's. pyenv's Python is compiled on the maintainer's Mac and carries that Mac's
macOS as its target (26.3), and `release.sh` used to default `PY` to it: the arm64 artifacts
through v1.0.0 (from at least v0.24) opened only on macOS 26.3+, while the site promises 12+.
`check_build_python()` now refuses an interpreter whose `MACOSX_DEPLOYMENT_TARGET` is above
`MIN_MACOS` (12.0), and `verify_release_artifact.py minos` — run after each build and inside
the upload gate's `app` check — rejects a bundle in which any Mach-O slice has an
`LC_BUILD_VERSION` minos or `LC_VERSION_MIN_MACOSX` above 12.0. `build_app.sh` (local
installs only) has no such check.

**`update` is a whole-bundle transaction: either all of it lands, or the installed
bundle is exactly what it was.** It refreshes four things that have to move together —
`claude_pet.py`, the bundled `.claude_pet` tree, the `Info.plist` version, and the
signature — and a bundle carrying some of the four is a state no per-piece rollback
restores, because each piece is individually where it belongs. So the new bundle is
assembled and verified beside the installed one and swapped in at the end. **`install` is
the same kind of transaction**, over the whole bundle rather than those four pieces: the
existing installation is moved aside rather than deleted, and moved back if anything
fails.

Two consequences worth knowing. First, **every step that can reject runs before the pet is
stopped** — a rejection therefore costs the user nothing, and a failure after that point
restores the previous bundle and relaunches the pet. (Do not reorder a check to sit after
`stop_pet`: that is the shape this already had once, where the failure mode was "kill the
pet, refuse, and end with nothing improved".) Second, if a run is killed between the two
renames the previous bundle is left under a fixed name next to it, which the following run
moves back before it cleans anything up. State these as properties; the primitives that
implement them are an implementation detail and have already changed once.

**Both arms run under the same lock object the in-app updater takes**, and that is the
only reason a manual transaction and an in-app update cannot swap the same bundle at once.
They used to be able to: each locked correctly, they just locked different things — the
script's own destination and repo-tree locks are known only to the script, while the
updater's lock is a `flock` on `~/Library/Caches/me.yeongyu.claudepet/update-<bundle>.lock`
(`_acquire_update_lock()`). The shell cannot hold that one: macOS has no `flock(1)`, and
re-opening it by name is exactly the unchecked open `_acquire_update_lock()` declines to
do. So Python holds the lock and the shell runs inside it as a child —
`claude_pet.py --with-update-lock <APP> -- <command>` — which is what `build_app.sh` wraps
around its internal `__install_txn` / `__update_txn` arms. Two things follow that a change
here must preserve:

- **There is exactly one lock order, outermost first: update-lock → txn → build.** Code
  that takes them the other way round deadlocks.
- **The wrapper owns exit statuses 100 and 101** — another updater holds the lock, and the
  lock site cannot be trusted, respectively. The inner arms must not use those two values
  for their own purposes, because nothing downstream could tell the two meanings apart.

**Both scripts take a subcommand, and anything else — including no argument — prints
usage and exits 1.** `build_app.sh` used to build on an unrecognised or absent argument,
and `build()` ends in `sign_app`, so a typo reached `codesign`. Do not restore either
fall-through; see [the sourceability note](#these-scripts-are-entry-points-not-libraries--source-runs-them).

`build_app.sh` signs with whatever identity is available (Developer ID if present, else
ad-hoc), so "unsigned and local" describes its *artifact's destination*, not its
mechanism — it is local because it installs to your own machine, not because it skips
`codesign`.

**[NEVER] run bare `./release.sh`.** It prints usage now, but the rule does not lean on
that — same ground as `all` and `ship` below.

**The bare form no longer defaults to `all`** — with no argument the script now prints
usage and exits 1, the same as an unrecognized argument (`case "${1:-}"`, with `""|*)`
sharing the usage branch). It used to default to `all` and run build, sign, notarize,
universal and dmg from one wordless invocation. **The rule above stands anyway, and the
default must not be restored**: a future edit that reinstates `${1:-all}` would silently
re-arm a command that signs and notarizes from a typo. A default that only serves a forbidden path is not a
convenience.

The subcommands are **not** uniformly forbidden. Three tiers, with the full table under
[Release procedure](#release-procedure) step 5:

- **`build`** — unsigned local build. Ordinary work, run it freely. CI runs it too
  (`tests.yml`'s `macos-bundle` job, and the release workflow's first step).
- **`sign`, `notarize`, `universal`, `dmg`** — **run by `release.yml` only**, on the
  macOS runner, one step each. **[NEVER]** by hand from an agent session: each reaches a
  `codesign` or notarization step under the user's Developer ID, and the workflow is what
  guarantees the gate ran first.
- **`publish`, `all`, `ship`, bare `./release.sh`** — **[NEVER]**. `publish` creates a
  public release at once, before the Windows assets exist; the workflow publishes through
  a verified draft instead (`ci/release_ci.py`). `all` and `ship` collapse the steps, and
  **`ship` is the worst**: it pushes a commit and tag to GitHub *before it builds
  anything*.

### These scripts are entry points, not libraries — a guard is what keeps `source` inert

The prohibition above governs how the script is **invoked**. It does not cover the other
way in: loading the file by any mechanism runs the bottom of it, so **without a guard
`source ./release.sh` would execute the file** and reach the dispatch with no argument.
Both scripts now carry that guard, so **sourcing today returns before the dispatch and does
nothing** — that is the current behaviour, and the rest of this section is why it must stay.
Both scripts also answer a bare or unrecognized argument with usage and exit 1, but that is
**not** what makes sourcing safe — it is a second line of defence. `release.sh`
used to read `case "${1:-all}"`, so sourcing it meant `all` — build, sign, notarize,
universal, dmg — and `build_app.sh`'s `*)` used to run `build()`, which ends in `sign_app`.
Both of those actually happened. **The guard, not the default, is what makes sourcing
inert**: a default only helps while the dispatch has nothing dangerous to reach.

**Why it looks safe.** Sourcing reads as "import these functions" — which is exactly what
a test or a harness wants, and exactly what these files are not. Each **contains
reusable-looking functions but is not a library**: the functions are at the top, the
dispatch is at the bottom, and **without the guard, loading the file by any mechanism would
run that bottom.** `zsh -c 'source ./release.sh; f'` is the natural way to reach one helper
for a test, and before the guard existed that command would have started a release.

**Both scripts carry the guard** on the line immediately preceding the bottom `case`
dispatch in each file. **Locate it by that `case` block** — `grep -n ZSH_EVAL_CONTEXT`
finds it in one step. No line number is quoted here on purpose: line numbers in these
scripts drift as the files change, and a stale number sends the reader to the wrong
construct.

```sh
case "${ZSH_EVAL_CONTEXT}" in *:file*) return 0 ;; esac
```

**Do not replace this with the bash idiom.** These are `#!/bin/zsh` scripts, and
`(return 0 2>/dev/null)` — the usual bash sourced-detection — **inverts here**:

| | `ZSH_EVAL_CONTEXT` | `(return 0 2>/dev/null)` | the guard above |
| --- | --- | --- | --- |
| executed | `toplevel` | true → "sourced" ✗ | "executed" ✓ |
| sourced | `cmdarg:file` | true → "sourced" ✓ | "sourced" ✓ |

So the bash idiom reports *sourced* in both contexts, which does not fail loudly — it
**silently disables the dispatch**, and `./release.sh build` then does nothing while
looking correctly guarded. Verify any change to this line against real `zsh` in both
contexts; the obvious fix is the wrong one and it fails quietly.

**To confirm the dispatch is still reachable, pass an unrecognized argument** —
`./release.sh __guardcheck__` hits the `*)` usage branch and exits 1, exercising the same
`case` with no build and no signing. Never bare, and not `build` either: `build` is
ordinary work for development but it is not the cheap way to test a guard.

The general shape, which outlives this file: **anything that dispatches on load can be
entered without being invoked.** A rule that names forbidden commands protects the
commands it names. If a third script is added with a `case` at the bottom, it needs this
guard too.

---

## Testing policy: synthetic fixtures only

**Tests must never read the real `~/.claude` or `~/.codex` corpus.** `tests/test_log_estimate.py`
builds every fixture by hand, writes it into a `tempfile.TemporaryDirectory()`, and
points `claude_pet.LOG_DIRS` at that directory for the duration of the test (restoring
it via `addCleanup`). The Codex parser is tested the same way: `parse_codex_entries()`
takes `root=`, and `codex_sessions_root()` / `codex_auth_path()` take `env=` / `home=`, so
a test passes a temporary directory and never consults `$CODEX_HOME` or the real home.

The reason is not tidiness. A suite that reads live logs **passes or fails according to
how much agent traffic the developer happened to generate that day.** The same code
would go green on a quiet morning and red after a busy afternoon, and neither result
would be about the code. It is also the exact situation
[AGENTS.md §5](AGENTS.md#never-measure-a-corpus-your-own-session-is-writing) rules out —
an agent running this suite is itself writing to `~/.claude` while it runs (and a Codex
agent to `~/.codex/sessions`).

Any new test that needs a log shape adds a record to the `usage_record()` helper's
parameters. If a hypothesis genuinely requires the real corpus, that is an
investigation, not a test: do it in a scratch script, report it under the evidence
standard, and keep it out of `tests/`.

**[NEVER]** point `LOG_DIRS` at a real `~/.claude` path, or `parse_codex_entries()` at a real
`~/.codex/sessions`, from a test, and never copy real transcript content into a fixture
(see Privacy below).

---

## JSONL invariants

Claude Code writes newline-delimited JSON transcripts under the directories in
`LOG_DIRS` (`~/.claude/projects`, `~/.config/claude/projects`), discovered recursively
by `_iter_log_files()`. Nothing parsed from them is displayed any more — the pill's numbers
are server values — but **spike detection and the learned spike limits rest entirely on the
following properties of those files** (see [Spike detection](#spike-detection--logs-only-limits-learned-from-the-server)).
Each one has been the cause of a real miscount, and a miscount now shows up as a phantom or
missing spike alert rather than as a wrong percentage.

These are **correctness facts, not permission rules** — they carry no `[NEVER]`/`[ASK]`
tag (see [AGENTS.md §0](AGENTS.md#0-how-to-read-the-prohibitions)). "Wrong" here means
the number comes out incorrect, which no authorization can fix.

Invariants 1–6 are Claude Code's. Codex's session logs have a different shape and their
own four, numbered C1–C4 after them.

**1. Rows sharing `(message.id, requestId)` are streaming snapshots of ONE request.**
Claude Code writes a line per content block, so the same request appears several times,
each line carrying a *cumulative* usage object from a different point during streaming.

- **Keep the maximum.** `parse_usage_entries()` keeps the row with the largest weighted
  total. The comparison is `(total, ts) > (prev_total, prev_ts)`, so **among rows of
  equal weighted total the later timestamp wins** — see the tie-break note below.
- **Summing them is wrong** — that multiplies one request's cost by its block count.
- **Keeping the first is wrong** — the earliest line is the most partial snapshot, so
  first-wins systematically *undercounts*.
- **Keeping the last is wrong** — this is the one to watch for, because it is what you get
  from a plain `seen[key] = row` dict overwrite, which is the most natural way to write
  this loop and therefore the most likely accidental implementation. It is wrong because
  the final line for a request is not guaranteed to be the largest snapshot; nothing in
  the format promises the cumulative usage is monotonic across the lines as written.

**The tie-break is deliberate, and is not the same thing as last-wins.** Last-wins picks
the final row unconditionally; this code picks the largest row and only consults the
timestamp when two totals are exactly equal. Preferring the later row there is a
tiebreaker among equals, so it cannot undercount.

Because the tie-break branch only executes on exactly-equal totals, **no fixture built
from distinct values ever reaches it.** Covering it needs its own fixture: two rows with
identical weighted totals and different timestamps, asserting the later survives. See
[AGENTS.md §3](AGENTS.md#the-non-discriminating-test-hazard) before writing any fixture
for this invariant — the obvious ones test nothing, and that section works through this
exact case.

**2. Partial snapshots and `/subagents/` files.** Written in the three slots
[AGENTS.md §5](AGENTS.md#observations-and-invariants-are-different-claims--never-let-one-become-the-other)
requires, because the first is much weaker than the other two and an earlier version of
this entry stated it as a universal negative:

**Observed.** Every partial snapshot examined during the v0.19 investigation was in a
`*/subagents/*.jsonl` file; on the main transcripts the duplicate rows carried identical
usage, so first-wins and max-wins agreed there. **This is an observation, not a
measurement** — it was not quantified under §5, and no §5-conforming record of it exists
to cite. It says what that sample contained and nothing more.

**Therefore the code must** — and this does *not* follow from the observation, it follows
from the absence of any guarantee to the contrary — **handle partial snapshots regardless
of which file they came from. Path must never gate dedup behaviour.**
`parse_usage_entries()` applies the same max-wins rule to every record. Nothing in the
JSONL format promises partials cannot appear in a main transcript, and an observation is
not a source for an invariant.

Concretely, this is the change to refuse:

```python
if "/subagents/" in path:      # never do this
    dedup_carefully()
else:
    fast_path()
```

It would look documented, pass every existing test — the tests were built from the same
sample — and under-count silently the first time a partial appeared on a main transcript.
The observation above is not evidence for it.

**Therefore a validator must** — independently of whether the observation holds —
**include `*/subagents/*.jsonl` in any check of deduplication behaviour.** Validating
against main transcripts alone produces a **false all-clear**, because that is where the
bug is hardest to see. This instruction does not weaken if the observation turns out
false; it was never resting on it.

**3. Filter by record timestamp *before* consulting the dedup set.** `_usage_row()`
parses the timestamp and drops `ts < since` (and `parse_usage_entries()` prunes cached rows the
same way) *before* the `(message.id, requestId)` key is looked up in `seen`. If the order were reversed, an out-of-window
row would claim the key first, and the in-window row for the same message would then be
dropped as a duplicate — silently deleting real usage from the window.

**4. Do not write down any relationship between the nested `cache_creation` fields and the
flat field. `_weigh_usage()` assumes none.** State it as the contract the code implements,
which holds for every input without appealing to what the logs have been seen to contain:

- The nested `ephemeral_5m_input_tokens` and `ephemeral_1h_input_tokens` are each weighed
  **independently**, at their own rates. Neither is derived from the flat field.
- A **positive** difference `flat − 5m − 1h` is weighed as an unclassified remainder at the
  5m rate.
- If the nested fields **exceed** the flat field, all of the nested weight is still kept and
  the remainder contributes **nothing** — it is clamped at zero, never negative.

So no arrangement of the three numbers can lose nested tokens or subtract from the total.

State it as two separate obligations, because writing down any relationship between the
fields is what makes one of them look removable. **The positive remainder term is
load-bearing whenever the flat field exceeds the nested fields this code knows about** —
if a future category is included in the flat field but carries no nested key this code
recognizes, the remainder is the only thing that still counts it. **The nested fields
are weighed independently even when they exceed the flat field** — that case adds no
remainder, and it removes nothing. Neither obligation depends on the two ever agreeing,
which is why neither can be dropped even if a sample happens to show agreement.

Older logs have no `cache_creation` dict at all; those weigh the flat field as a whole.

**5. Sidechain usage is real billed usage and is always included.** Rows with
`isSidechain: true`, and the nested `<session-id>/subagents/*.jsonl` files, are counted
like any other. Subagent tokens are billed; excluding them would understate usage by
however much of the work was delegated.

**6. The file-mtime check is a prefilter only.** `parse_usage_entries()` skips files
whose mtime predates `since` purely to avoid opening them. It is an optimization, not a
correctness boundary — **the per-record timestamp check is the real gate.** A file
touched recently can hold ancient records, so never treat "the file is recent" as
evidence that its records are in the window.

**The parser reads incrementally (issue #44), and its output must equal a full parse.**
`_usage_log_cache` holds, per file, the in-window rows already decoded plus the read offset. The
rows are kept compact (`_UsageRows`: one list or array per field, one `bytes` key per request) and
the returned tuples are built on every call.
Every refresh stats every file. One whose identity, size and mtime are unchanged is still
opened, only to check that it can be read — nothing is decoded — and one that cannot be opened
is skipped, as a full parse skips it. A file that grew, has the same identity and still has the
same bytes just before the offset is decoded from the offset only. It is read whole when it was
replaced (another `st_dev`/`st_ino`), shrank, changed without growing, no longer has those
bytes (rewritten in place), or when `since` is earlier than the horizon its rows were pruned to.
A line ends at `\n` or at a lone `\r`, as in text mode; a `\r` that is the file's last byte
waits for a possible `\n`. A line that has not ended is counted the way a full parse counts
it, but the offset does not move past it. Deduplication
(invariant 1) and the stable sort are redone over all cached rows in file and line order on
every call — never per file ahead of time, because which row survives depends on `since`
(invariant 3). Rows and files that leave the window, and deleted files, are dropped. Not
detected: a rewrite that keeps both the size and the mtime, and one that grows the file while
keeping the bytes just before the offset.

### Codex session logs

The Codex CLI writes `$CODEX_HOME/sessions/**/*.jsonl`, or `~/.codex/sessions/**/*.jsonl`
when `CODEX_HOME` is unset — `codex_sessions_root()`, the same root rule as
`codex_auth_path()`, on Windows too (`%CODEX_HOME%` or the profile's `.codex`).
`parse_codex_entries(since, root=None)` reads only lines of the shape
`{"type": "event_msg", "timestamp": ISO, "payload": {"type": "token_count", "info": {"last_token_usage": {...}, "total_token_usage": {...}}}}`
and returns `(timestamp, total, "codex", noncache)` tuples — the same shape as Claude's
entries, so `_burn_windows()` / `is_spike()` / `window_total()` serve both.

**C1. `info: null` is skipped.** Codex writes `token_count` events before anything has been
counted; such a line carries no usage and is not a zero-usage row.

**C2. Deduplicate on `total_token_usage.total_tokens`, within one file.** Codex sometimes
writes the same `token_count` event twice. Two events in **the same file** with the same
cumulative `total_tokens` are one event; the same value in a **different file** is a
different session and counts. An event without a usable `total_tokens` cannot be judged a
duplicate and is counted. The dedup set is per file — a global set would delete a second
session's first event whenever two sessions happened to reach the same running total.

**C3. Filter by record timestamp before consulting the dedup set** — the same reason as
invariant 3: an out-of-window event that claimed the key would delete the in-window one.
A line that cannot be weighed is likewise dropped *before* it can claim a key. The file
mtime is a prefilter only, as in invariant 6.

**C4. `reasoning_output_tokens` is not added.** The weight is taken from `last_token_usage`
at Claude's rates — `max(0, input_tokens − cached_input_tokens)` ×1, `cached_input_tokens`
×0.1, `cache_write_input_tokens` ×1.25, `output_tokens` ×5 — and `noncache` is that total
minus the cached term. Reasoning tokens appear to be included in `output_tokens`; that is
an **observation, not a guarantee**, so leaving them out is the conservative choice: adding
them would double-count if the observation holds, and the cost of being wrong the other way
is only a slightly higher learned limit. Any value that is not a finite non-negative number
drops the whole line, as in `_weigh_usage()`.

---

## User pets

`discover_pets()` lists the built-in cat plus every folder under `~/.claude_pet/pets/` that
`_is_pet_dir()` accepts, and it is called on every right-click and settings open, so a new folder
appears without a restart. Two rules are worth knowing: a folder that is not a pet itself is
searched **one level down** (`_nested_pet_dir()`), so a zip extracted as `pets/<name>/<name>/`
still works — the entry keeps `id = <name>` (outer folder) with `dir` pointing at the inner one,
exactly one candidate wins (or the one named like its parent), dot-folders and `__MACOSX`
(`_PET_JUNK_DIRS`) are ignored, inner symlinks are not followed, and two levels down is not
searched; and every text file the app reads or writes (`pet.json`, the pets README, the config,
the debug log) is opened with an explicit `encoding="utf-8"`, because the Windows default
(cp949) left a 0-byte README and would garble non-ASCII pet names — `_write_pets_readme()`
therefore also rewrites an empty README, and `run_gui()` calls it at startup.

## Claude Code 세션 알림 (TOK-95) — 베타, 기본 꺼짐 (TOK-127)

**`session_beta` 가 꺼져 있으면(기본) 필의 대기·완료, 말풍선, 메뉴의 폴더 줄, 이동이 모두 없다** — 두 포트는 `session_alerts_on(runtime)` 하나만 본다. 예전에 두 알림을 켰던 사람도 베타를 켜기 전에는 꺼진 것이고, 남은 훅 줄은 다음 저장 때 빠진다. 베타를 처음 켤 때 두 알림이 모두 꺼져 있으면 둘 다 켠다.

**세션이 도는 곳은 셋이고 셋 다 달랐다(TOK-127).**

- **Orca 프로필 세션**: `CLAUDE_CONFIG_DIR` 이 `…/orca/claude-profiles/<id>/home` 이라 `~/.claude/settings.json` 의 훅을 읽지 않는다. 그래서 훅은 `claude_settings_paths()` 전부(`~/.claude`, `CLAUDE_CONFIG_DIR`, Orca 프로필들)에 넣고 뺀다. `~/.claude` 를 못 고치면 저장을 거절하고, 프로필 파일 하나가 틀리면 그 파일만 그대로 둔다. 새 프로필·옛 줄은 `wait_hooks_recheck()` 가 `WAIT_HOOK_RECHECK_SEC` 마다 맞춘다. `~/.claude` 에서 사용자가 줄을 뺐으면 다시 넣지 않는다.
- **Claude 데스크톱 앱(Code) 세션, 예약 실행 포함**: handle·`TERM_PROGRAM` 이 없다. v1.4.1 은 이 행을 "돌고 있는 첫 터미널 앱"(Orca)으로 보냈다. 훅은 `CLAUDE_CODE_ENTRYPOINT=claude-desktop` 이면 물려받은 handle 을 버리고 `claude-desktop`(예약 실행이면 뒤에 `CLAUDE_CODE_HOST_SCHEDULED_RUN` 값)을 보내고, 앱은 Claude.app 만 앞으로 한다. 목록에는 "예약"이 붙는다. 이미 있는 Code 세션을 여는 공식 링크는 없다(2026-12-22 지원 문서의 `claude://` 는 새 세션만).
- **그래도 갈 곳을 모르는 행**(또는 handle 의 터미널이 닫혔다): `wait_session_place()` 가 기록의 `cwd`·`entrypoint` 를 읽고, `orca_terminal_for_cwd()` 가 그 폴더의 Claude 터미널이 **하나일 때만** 고른다. 못 찾으면 앱까지만 앞으로 하고 말풍선으로 모른다고 알린다(`sess_where_unknown`).

설정 창 오른쪽 칸의 "승인 대기 알림"(`wait_alert`)·"작업 끝 알림"(`done_alert`), 둘 다 기본 꺼짐. **켤 때만** `~/.claude/settings.json` 의 `hooks` 에 Token Pet 처리기(`WAIT_HOOK_EVENTS`, 명령 끝에 표식 `# token-pet-hook`)를 넣고, 둘 다 끄거나 완전 삭제할 때 **그 글자만** 뺀다 — 다른 훅·설정·공백·줄바꿈은 바이트 단위로 그대로다(`_jparse` 가 위치를 기억하고, 쓰기는 같은 폴더 임시 파일 → `os.replace`). JSON 이 아니면(주석·끝 쉼표 포함) 손대지 않고 저장을 거절한다(`s_err_hooks`).

- **훅은 Claude Code 를 막지 않는다.** 처리기는 `async: true` 에 `timeout` 5초, 명령은 언제나 `exit 0`. stdin 에서 `session_id` 만 뽑아 `127.0.0.1:WAIT_HOOK_PORT`(47615) 로 UDP 한 줄(`tokenpet2 <kind> <sid> <handle> <term> <tty>`, 모르는 칸은 `-`; 옛 형식 `tokenpet1 <kind> <sid>` 도 받는다)을 보낸다 — macOS 는 `/usr/bin` 의 grep·sed·nc, Windows 는 PowerShell `UdpClient`. 앱 경로를 담지 않아 앱을 지운 뒤 줄이 남아도 해가 없다.
- **받는 값은 이벤트 종류, 세션 구분 값, 그 세션이 도는 곳(TOK-118)뿐**이다 — Orca 터미널이면 `ORCA_TERMINAL_HANDLE`, 터미널 앱(`TERM_PROGRAM`, Windows Terminal 이면 `WindowsTerminal`), 제어 터미널(macOS 는 `ps -o tty= -p $PPID`, Windows 는 `p<Claude Code 프로세스 번호>`). 모양이 틀린 값은 훅에서 `-` 가 된다. `WaitBoard` 가 메모리에서만 센다. 파일에 남기지 않는다(테스트가 AST 로 고정). 폴더 이름은 훅으로 받지 않는다. 훅 줄이 바뀌었으므로 앱 시작 때 `upgrade_wait_hooks()` 가 알림을 켠 사용자의 settings.json 에서 옛 형식 Token Pet 줄만 새 형식으로 바꾼다(다른 글자는 그대로).
- **우클릭 메뉴 맨 위의 폴더 이름(TOK-115)**: 보이는 대기마다 `wait_session_folder()` 가 그 세션의 로컬 기록 `<LOG_DIRS>/<프로젝트>/<세션 id>.jsonl` 의 끝(없으면 앞) `WAIT_FOLDER_SCAN_BYTES` 에서 가장 최근 `"cwd"` 를 찾아 끝 한 칸만(`wait_folder_label()`, `WAIT_FOLDER_MAX` 글자) 가져온다. 메뉴를 열 때만, 대기 하나에 한 번 찾고(`WaitBoard.waiting_folders()`), 이름은 판(메모리)에만 들며 대기가 풀리면 버린다. 항목은 누를 수 없는 안내(`menu_wait_folder`, 같은 이름은 `×N`, `WAIT_FOLDER_MENU_MAX` 줄까지). macOS 는 `state["wait_folders"]` 훅, Windows 는 `_context_menu` 맨 앞. 훅 명령·UDP 통로는 그대로다.
- 10초(`WAIT_GRACE_SEC`) 안에 풀린 대기는 보이지 않는다. 대기가 보이면 필 맨 앞에 `⏳ 대기 N`(`notice` 색), 접힌 필을 `WAIT_PEEK_SEC` 펼치고, 돌아다니기를 멈추고 손을 흔든다(`WAIT_REWAVE_SEC` 마다 다시). 작업 끝은 점프 한 번 + `✓ 완료 N` 을 `DONE_SHOW_SEC`.
- **새로 생기면 말풍선(TOK-118).** 새 대기·새 완료마다 한 번 `session_bubble_text()` — "Claude Code 가 답을 기다려요 · <폴더>" / "Claude Code 작업이 끝났어요 · <폴더>", 여럿이면 하나로 묶는다(`WaitBoard.step()` 의 `new_wait`/`new_done`). 토큰 소비 말풍선과 같은 부품(`bubble_show(..., kind="sessions")`).
- **누르면 그 세션으로(TOK-118, TOK-120).** 세션 말풍선이나 필의 대기·완료를 누르면 `session_jump_plan()`: **하나면 목록 없이 바로** `session_go()`(실패해도 하나짜리 목록을 띄우지 않는다), 여럿이면 목록(`session_list_titles()`: 폴더 · 상태 · 얼마 전; macOS `build_session_menu()`, Windows `session_qmenu()` — 고르면 그 줄의 `session_go()`). `session_go_plan()` 의 순서: Orca handle 과 `find_orca_cli()` → `orca terminal switch --terminal <handle>`, 이어서(실패해도) Orca 앱을 앞으로; Orca 를 못 찾았거나 `TERM_PROGRAM=Orca` 면 Orca 앱을 앞으로; Terminal·iTerm 과 tty → AppleScript(`tell application id …`)로 그 탭을 고르고 창을 맨 앞으로("none" = 탭이 닫혔다, 오류 = 자동화 거절 → `SESSION_AUTOMATION["denied"]` + `s_auto_hint` — 둘 다 앱 앞으로까지); 그 밖의 알려진 앱은 앱 앞으로(`SESSION_APP_IDS` 의 번들 ID); 어디서 도는지 모르면(옛 형식 이벤트) 돌고 있는 터미널 앱(`SESSION_GUESS_APPS`)을 앞으로; Windows 는 switch 뒤 `win_window_for_pid()` 가 부모 사슬에서 터미널 호스트(`SESSION_WIN_HOSTS`)의 창을, 없으면 그 프로세스의 콘솔 창을 찾아 `SetForegroundWindow`. 단계마다 역할·종료 코드만 `_dbg` 에 남긴다(handle·경로·tty 없음). **`orca` 는 PATH 만 보지 않는다**: 서명된 앱은 GUI 의 짧은 PATH 로 떠서 `Orca.app/Contents/Resources/bin/orca` 를 못 찾았고, 그래서 v1.4.0 은 Orca 안의 세션으로 가지 못했다(`ORCA_CLI_PLACES_MAC` / `_WIN`). 실제 Orca·Terminal·iTerm·콘솔 창으로 옮겨 가는 e2e 는 `ci/session_jump_e2e.py`(실기기 job). 데려가기는 데몬 스레드에서, 목록은 메인 스레드에서.
- **[NEVER]** 테스트에서 진짜 `~/.claude/settings.json` 을 열거나 쓰지 않는다 — 모든 함수가 `path=` 를 받는다.

## Seeding the bundled pets

`seed_bundled_pet_assets()` copies the app's own `.claude_pet/` tree into the user's
`~/.claude_pet/` on every launch, **missing-only**. It runs in `run_gui()` before the first
`discover_pets()`, so a pet it publishes appears in that same session's menu.

These are correctness-and-safety facts, not permission rules — "wrong" here means a user loses
data or ends up with a broken pet that no later launch can repair.

**1. Publishing is fail-closed. There is no degraded mode, and adding one is the trap.**
Files publish with `os.link`, directories with `renameatx_np(..., RENAME_EXCL)` — both refuse,
in the kernel, when the destination already exists. If a primitive is unavailable the seed
**reports an error and publishes nothing by that route**. It does not fall back.

**The property, stated so it survives a change of primitive: no *partial* artifact is ever
published — each README and each pet lands completely or not at all.** That is not the same
as "nothing is published", and the difference is user-visible: **"fail-closed" is not
all-or-nothing, because the two kinds fail independently.** Files need hardlinks; directories
need `RENAME_EXCL`, and those are separate filesystem capabilities. On a filesystem with the
first and not the second — an NFS-mounted home is the realistic case — **four `README*.md`
land and zero pets do.**

So anyone writing about this, in a comment or in a release note, must not say "the app
installs nothing": a user in exactly that state is looking at four new files sitting in
`~/.claude_pet/` and will conclude the warning is about somebody else. That sentence has
already shipped once and had to be corrected, and this is not hypothetical caution — it
reached a frozen release-notes draft, written by the people with the best model of the
system, because a log line read `4 copied` and nobody asked *which four*. Reproduce the
state with `mock.patch.object(claude_pet, "_RENAMEATX_NP", None)` before writing anything
about this case.

The change to refuse, in the shape it will actually arrive — someone reports "seeding doesn't
work on my NFS home", and this looks like a reasonable portability fix:

```python
if not os.path.lexists(dst):    # never do this
    os.rename(stage, dst)       # nor shutil.copytree, nor mkdir-then-populate
```

It is wrong for two independent reasons, and both have already been shipped and reverted here:

- **Check-then-act destroys the user's data in the window.** Between `lexists` and `rename`,
  a pet folder created by the user or another instance is silently replaced. A narrower window
  is not a fix — `renameatx_np` exists precisely because the check cannot be made safe.
- **Anything that creates the destination before the content is complete enshrines a partial
  pet.** `mkdir`-then-populate and `O_CREAT|O_EXCL`-then-write both fail here even though each
  claims the name atomically: a failure mid-write leaves a half-made pet, which invariant 2
  then protects forever.

The property that generalizes: **stage the complete artifact elsewhere, then publish it with a
primitive that cannot overwrite.** A pet that fails to appear is recoverable on the next launch;
one that is silently wrong or half-written is not.

**2. The whole-directory skip is load-bearing, and it is why the source is validated before
staging.** An existing `~/.claude_pet/pets/<id>` is skipped without being looked inside — that is
what protects a pet the user edited. The cost is that **anything published once is permanent**:
`_is_pet_dir()` accepts a directory on the strength of `pet.json` alone, so a pet missing its
sheet still lists in the menu and fails to load, and every later launch skips it as "already
there". Only a manual `rm -rf` clears it.

So `_seed_pets()` validates the **source** completely before staging: all three files present as
regular files (no symlinks), and `_bad_pet_metadata()` satisfied — parseable `pet.json`, `id`
matching the folder, and `spritesheetPath` exactly `BUNDLED_PET_SHEET`. Any failure means the pet
is **not staged at all** and the reason lands in `errors`. Read this as one rule rather than a
list, because the list will keep growing: **if anything about a bundled pet is not exactly as the
contract specifies, publish nothing and report it.**

**3. No path string survives the safe open.** The destination root is opened once with
`O_NOFOLLOW|O_DIRECTORY`, and everything after that — creating and opening `pets`, staging,
copying, publishing, cleanup — is `dir_fd`-relative. This is structural, not defensive:

- **A check is not a substitute for holding the fd — but one of the four `_same_dir()` calls
  is a gate, and it is not optional.** The call **immediately after the root is opened** is a
  **fail-closed write gate**: on mismatch it returns then and there and publishes nothing. A
  mismatch at that instant means the name was swapped as we opened it, so nothing that follows
  can be said to happen in the directory the user named. The other three — the one after `pets`
  is opened, and the two after seeding finishes — only append to `report["errors"]` and continue;
  by then the writes have already landed safely inside fds we hold, and the open question is not
  *safety* but *whether this is where the user expected it*. The source docstring states this
  split; do not flatten it back to "diagnostic only", because that phrasing invites the next
  reader to delete the first call as redundant, and it is carrying an irreversible early return.
- **What the fd buys you is that no *further* check is needed.** Re-validation added *after* the
  root gate is defeated by moving the swap one instruction later, which is exactly how this was
  found — that is why the three later calls report rather than gate.
- **An absolute path silently overrides `dir_fd`.** Passing a joined path alongside a `dir_fd`
  produces code that reads as fd-relative and is not. Pass bare component names.
- `tempfile.mkstemp`/`mkdtemp` and `shutil.copy2` take **no** `dir_fd`, which is why
  `_copy_into_fd()` stages through a private scratch and writes the destination through
  `os.open(..., dir_fd=...)`. That rewrite is the work; a conversion that leaves one of these
  call sites path-based reopens the whole hole while looking finished.

**Never write to `~/.claude_pet/` or `~/.claude_pet.json` from a test or a probe.** The user's
pets live there alongside the four stock ones. Seeding tests pass `source_root=` and `dest_root=`
and point both at `tempfile` directories.

---

## Start at sign-in

A checkable right-click item, `t("menu_autostart")`, between "Roam the screen" and "Reset size",
backed by `SMAppService.mainAppService()` (the `ServiceManagement` framework; the class exists on
macOS 13 and later). It lives in the menu and not in the settings panel because that panel is a
fixed-height view (see [Danger zone](#danger-zone)).

**There is no config key.** Nothing about this feature is read from or written to
`~/.claude_pet.json`, `RUNTIME`, `SETTINGS_OWNED_KEYS` or `apply_config`. The OS registration is
the only source of truth: the checkmark is re-read from `service.status()` every time the menu
opens, so a change the user makes in System Settings → General → Login Items shows as-is and is
never re-applied behind their back. Do not add a persisted preference and "reconcile" it at launch.

Four module-level functions carry the logic, so tests never reach the real registry:

- `autostart_state(status, is_bundle)` — `0 → "off"`, `1 → "on"`, `2 → "approval"`,
  `3 → "off"`; any other int → `"unavailable"`; `is_bundle` False → `"unavailable"` whatever
  the status. Pure. **`3` (`NotFound`) is `"off"`, not `"unavailable"`, and the first
  implementation got that wrong.** The SDK header describes `NotFound` as "an error occurred
  and no such service could be found", so the mapping merged at `794c66f` sent it to
  `"unavailable"` — and every fresh install then showed a disabled item that could not be
  turned on, observed on screen in the built bundle. The hardware finding (Coordinator,
  2026-09-13, macOS 26.5 / Darwin 25.5, a Developer-ID-signed bundle probed from its own
  interpreter — one machine, one probe): **a never-registered bundle reports `NotFound` and
  registers fine from it** (`register` returned `(True, None)` and the status then read `1`;
  `unregister` then returned `(True, None)` and it read `0`). Whether some other macOS
  reports `0` in that state is not settled by that sample, which is why `0` and `3` map to
  the same state rather than one being special. If a `3` ever is the header's error, the
  click now fails loudly through the `autostart_fail` alert instead of leaving an item that
  can never be turned on. `"unavailable"` remains the answer for a non-bundle, a `None`
  service (macOS 12 / framework missing), a `status()` that raises, and an int outside
  `0`–`3` — never offer register or unregister for a value nobody understands.
- `autostart_service()` — `SMAppService.mainAppService()`, or `None` when the framework cannot
  be imported or has no `SMAppService`. It imports the framework **at call time** (the same
  in-function import `app_bundle_path()` uses) and is the **only** call site of `mainAppService`.
  `autostart_current()` pairs it with `app_bundle_path()` into the `(service, is_bundle)` the
  two functions below take — `(None, False)` from source, so nothing there ever calls the
  service — and is the one place the menu and the handler both pick the service through.
- `autostart_toggle(service, is_bundle)` → `(new_state, "autostart_fail" | None)`. Off
  (status `0` or `3`) → `registerAndReturnError_(None)`, on → `unregisterAndReturnError_(None)`;
  the new state is
  **read back** from the service afterwards because a register can land on `2`. From `2` nothing
  is called and `("approval", None)` comes back — the handler shows the `autostart_approval`
  alert, whose default button calls `SMAppService.openSystemSettingsLoginItems()`. A
  `(False, err)` leaves the state unchanged. Not a bundle, or `service is None` →
  `("unavailable", None)` **without touching the service, `status()` included** — from source
  `mainAppService()` is Python.app's own service, not ours. (From `2`, and on a failure,
  `status()` has still been read; it is register/unregister that is not called.)
- `uninstall_autostart(service)` → `"autostart_fail" | None`. Unregisters only when the status
  is `1` or `2`; `None` makes no call at all, and `0` / `3` read `status()` and stop there.
  `do_uninstall()` calls it **after** the update lock is held and **before** the deletion shell
  is spawned, only for an installed bundle, and a failure refuses the whole uninstall with
  nothing deleted — the state this avoids is a login item pointing at a bundle that no longer
  exists.

In the menu, `"unavailable"` (from source, or no `SMAppService`) shows the item disabled with the
`autostart_unavailable` title; `"approval"` shows the mixed state (`-1`). `rightMouseDown_` does
not call these functions by name: it reads `state["autostart_read"]`, a hook installed in the
`state` dict as `lambda: autostart_read_state(*autostart_current())`, and treats a missing hook
as `"unavailable"`. That is the same shape as `roam_interrupt` / `roam_release` — the `state`
comment says why: the view's methods are executed in window-less tests with a hand-built
`state`, and a hook that is simply absent there keeps every such test's scope stable when an
item gains an OS-backed collaborator. Do not reach for the module-level functions from
`rightMouseDown_` directly; put new collaborators of a view method behind a `state` hook. The
handler, `Handler.toggleAutostart_`, calls `autostart_toggle(*autostart_current())` by name —
that one is pinned by the AST test. `setup.py` lists
`ServiceManagement` in the py2app `includes` — without it the bundle's item is permanently
unavailable while the from-source run works, which is the failure `tests/test_autostart.py`
pins. Six TR keys in en/ko/ja/es: `menu_autostart`, `autostart_title`, `autostart_approval`,
`autostart_open_settings`, `autostart_fail`, `autostart_unavailable`.

**[NEVER]** call `registerAndReturnError_` / `unregisterAndReturnError_` on the real service from
a test or a probe, and never call `mainAppService()` from a test. `tests/test_autostart.py` passes
fake service objects and installs a tripwire in `sys.modules["ServiceManagement"]` whose register
and unregister raise; a from-source run is never a bundle, so `autostart_current()` hands the
helpers `(None, False)` and nothing there consults the real service at all.

---

## Cost weighting

`_weigh_usage(usage)` converts a Claude Code usage object into a **cost-weighted** number,
using weights proportional to API list pricing. (`_weigh_codex_usage()` applies the same
rates to Codex's `last_token_usage` — invariant C4.) Nothing weighted here is displayed;
the weighted numbers feed spike detection and the learned spike limits only.

| Token kind | Weight |
| --- | --- |
| `input_tokens` | ×1 |
| `output_tokens` | ×5 |
| cache write, 5-minute TTL (`ephemeral_5m_input_tokens`) | ×1.25 |
| cache write, 1-hour TTL (`ephemeral_1h_input_tokens`) | ×2.0 |
| cache write, unclassified remainder (`flat − 5m − 1h`, when the nested dict is present but does not account for the whole flat field) | ×1.25 |
| cache write, flat field with no nested `cache_creation` dict at all (legacy logs) | ×1.25 |
| `cache_read_input_tokens` | ×0.1 |

The TTL split is only taken when `usage["cache_creation"]` is a dict. Otherwise the flat
`cache_creation_input_tokens` is weighted ×1.25 as a whole. The remainder term exists so
that a nested dict which does not sum to the flat field cannot silently drop tokens; it
is clamped at zero, so a nested sum larger than the flat field contributes no negative.

It returns `(total, noncache)` where `noncache` excludes the cache-read term — or **`None`
when the row's numbers are unusable**. Read the following as examples, **not** as a closed
list — the guard is "unusable", and enumerating cases here invites someone to implement the
enumeration instead: a value that is not a real number (a string, or a `bool`, since `True`
is an `int` in Python), one that is `nan`/`inf`, a negative count, an integer too large to
convert to a float, or a value that only overflows once it has been multiplied by its
weight. Claude Code writes these files
and we only read them, so a malformed row is a case to handle, not an impossibility — one such
row used to raise `TypeError` out of the multiply and kill the whole aggregation.
`parse_usage_entries()` skips a `None` row **before** it consults the dedup set, so the bad row
cannot claim a `(message.id, requestId)` key and delete the good row for the same message.
An absent field is still `0`, not a skip.
`noncache` is what spike detection uses — cache reads are large and constant enough that
including them produced false spike alerts.

**The weighted total is a cost-weighted quantity, not a raw token count.** Do not
display it as "tokens used", do not compare it against a raw token figure from another
tool, and do not "simplify" it back to a sum of token counts. Weighting is what keeps a
learned spike limit stable when the user's cache-hit ratio changes: the limit is
`weighted total ÷ server %`, and the server's percentage tracks cost, so an unweighted total
would make the learned limit — and therefore the spike floor — drift with usage pattern even
at constant real cost.

---

## Spike detection — logs only, limits learned from the server

**The app shows no log-derived number.** Since 2026-10-05 ("추정 로그치 적는건 이제 없애자!!
기능도 없애고") every percentage on the pill is a server value, and with no server value the
pill shows a status instead. `compute_usage()` no longer produces gauges: it returns a spike
snapshot — `burn_5m`, `burn_5m_opus`, `spikes`, `model_kw`, `last_activity`, `entries` (a
count), `rows` (the parsed entries, which the refresh worker pops after learning) and `now`.
Do not reintroduce session/weekly/per-model percentages, limits, resets or a "≈" line from
it. The 5-hour tiled session blocks, the configured-weekday weekly window
(`_weekly_window_start`) and the model-keyword setting went with the gauges.

What the logs still do is say "you are suddenly using much more than a moment ago", for
**both providers**:

- **Claude Code** — `parse_usage_entries(now − 7 days)` (the JSONL invariants above), lanes
  `session`, `weekly` and `opus` (`claude_spikes()`). `opus` is the historical key of the
  per-model lane: its entries are those whose lowercased model string contains `model_kw`,
  which comes from the server's per-model row label (`model_keyword_from_rows()`), and only
  when there is none from `_detect_model_keyword()` over `PREMIUM_FAMILIES = ["fable",
  "mythos", "opus"]`, newest first, falling back to `"opus"`.
- **Codex** — `parse_codex_entries(now − 7 days)` (invariants C1–C4), lanes `codex_session`
  and `codex_weekly` (`codex_spikes()`). The refresh worker reads these files only while
  Codex is shown and not in API mode, and only once there are Codex server rows or a learned
  Codex limit — a user who does not use Codex costs nothing.

### Spike windows

Every lane uses the same two windows over its entries (`_burn_windows()`): the **last 5
minutes** of `noncache` (cache reads excluded — they are large and constant enough to cause
false alerts) against a baseline built from the **preceding 25 minutes**, split into five
5-minute buckets. Only buckets with activity are averaged — including idle zeros would drag
the baseline below real activity and make the 2.5× gate fire during ordinary use.
`is_spike(burn, base, limit, base_pct, mult)` fires when `burn ≥ limit × base_pct × mult /
100` **and** `burn ≥ SPIKE_GATE (2.5) × max(base, floor / 5)`. `SPIKE_BASE` is 2.0 % for the
session lanes and the per-model lane, 0.5 % for the weekly lanes; `mult` is the
sensitivity setting (`spike_mult`: 0.5 / 1 / 2).

### Learned limits

The `limit` in that floor is **learned, never typed**. `learn_server_limits()` runs on every
refresh (and in `--report`) and, for each lane whose server row carries a reset time `R`,
computes `T = window_total(entries, R, W)` — the **total** weighted usage (not `noncache`:
the server's percentage looks cost-based) since `R − W` — and learns
`limit = T ÷ (p / 100)` through `learn_limit()`, smoothed against the previous value by an
exponential moving average (`LEARN_ALPHA = 0.3`). `W` is 5 h / 7 d / 7 d for Claude
session / weekly / per-model (`CLAUDE_LANE_WINDOWS`), and for Codex the server's
`limit_window_seconds` (`codex_window_seconds()`, falling back to `CODEX_LANE_WINDOWS`).

- **Nothing is learned below `LEARN_MIN_PCT = 5` %, or from `T = 0`** — a tiny denominator
  makes the quotient explode, and a zero limit would make every burn a spike.
- **A lane with no learned limit never spikes** (`is_spike` returns False for a missing
  limit). The old default limits (8M / 60M / 15M) were unsourced guesses and are gone; no
  alert beats a wrong alert. `learn_lane()` creates no key when there is nothing to learn,
  and that absence is what carries the rule.
- `LEARNED_LIMITS` lives **in memory only**, outside `RUNTIME`, and is never saved — putting
  it in `RUNTIME` would let a settings save write it to disk and resurrect the removed limit
  keys. A restart starts unlearned, so spikes are off until the first refresh with a server
  row at ≥ 5 %.
- **API mode switches a provider's spikes off, per provider** (`provider_spiking()` checks
  `mode` for Claude and `codex_mode` for Codex). Claude in API mode does not silence Codex.

## Where the numbers come from

Every number on the pill comes from a server, per provider and per data source:

- **Claude Code, subscription** (`mode = "sub"`) — `fetch_exact_usage()`, backed by the
  OAuth token. The server returns percentages it computed itself, and they are shown
  verbatim. `_read_oauth_token()` tries three sources in a deliberate order — credentials
  **file**, then the `security` **CLI**, then the **native** Keychain API — because only the
  last one can raise a Keychain prompt, and a background `LSUIElement` app that cannot show
  UI dies silently on it (`-25308`). Do not reorder these.
- **Claude Code, API cost** (`mode = "api"`) — `fetch_api_cost_today()` /
  `fetch_api_cost_month()` against the Anthropic Admin API with `admin_key`.
- **Codex, subscription** (`codex_mode = "sub"`) — `fetch_codex_usage()`, the
  `chatgpt.com/backend-api/wham/usage` endpoint with the token from Codex's own `auth.json`
  (`codex_auth_path()`), read only — refreshing it is the Codex CLI's job, and there is no
  Codex token auto-recovery. When Codex is shown, not in API mode, has no token **and is in
  use on this machine** — the CLI is found (→ sign in) or, without a CLI, the Codex home
  (`codex_home_exists()`: `$CODEX_HOME`, else `~/.codex`) exists (→ install) —
  `compute_codex_onboard_state()` puts **Install Codex…** / **Sign in to Codex…**
  (`menu_install_codex` / `menu_login_codex`) at the top of the right-click menu, under the
  Claude Code item. Both start the in-app flow (`start_ai_connect("codex", …)`) on both
  platforms — the official binary is downloaded and verified, then `codex login` runs
  without a terminal; see [Installing and signing in](#installing-and-signing-in-to-the-three-clis-from-the-app).
  Nothing runs `npm install` any more.
  With neither a CLI nor a Codex home nothing is offered, so a user who has never used
  Codex sees no Codex item at all.
- **Codex, API cost** (`codex_mode = "api"`) — `fetch_codex_cost_today()` /
  `fetch_codex_cost_month()`: `GET https://api.openai.com/v1/organization/costs` with
  `Authorization: Bearer <openai_admin_key>`, summing `data[].results[].amount.value` across
  `has_more` / `next_page` pages. Failures land in `CODEX_API_STATUS["last_error"]` with the
  same vocabulary as `API_STATUS` and are split by the same `api_error_kind()` (401/403 →
  key rejected, anything else — including running into `CODEX_COST_MAX_PAGES` with pages
  left, which returns None rather than a truncated sum — → unreachable). "Today" and "this
  month" start at **UTC** midnight and the **UTC** 1st, for both providers, because the
  Anthropic and OpenAI cost APIs bucket by UTC day; a local-midnight start would cut a
  bucket in half.

- **Gemini, Antigravity sign-in** (macOS and Windows) — `fetch_gemini_usage()`, which runs the
  Antigravity CLI as `agy -p /usage --output-format json` (`GEMINI_AGY_ARGS`) and shows the
  percentages it returns. There is no HTTP client, no API-key mode and no token of ours: the
  CLI holds the sign-in. See [Gemini usage](#gemini-usage-runs-agy--p-usage-and-never-a-signed-out-agy).

Both Admin keys (`admin_key`, `openai_admin_key`) are stored in plain text in
`~/.claude_pet.json`, and the debug log carries status codes and exception class names
only, never key bytes.

**There is no fallback to the logs.** With no server value the pill shows a status:
`token_expired` when the server rejected the OAuth token (401/403 — whatever the logs
hold), onboarding (`onb_install` / `onb_login`) when there is no Claude OAuth token,
`loading` / `scanning` while waiting for the first answer, `no_providers` when all
providers are hidden. Codex has the same expiry status: `fetch_codex_usage()` sets
`CODEX_STATUS["auth_error"]` on 401/403 (and clears it on a success, or when there is no Codex
token at all — no credentials is the "no row, no status" case, not expiry), and
`codex_summary_segment(..., auth_error=)` — fed from `CODEX_STATUS` by both adapters' hooks —
returns `codex_token_expired` for a shown, subscription-mode Codex with no rows. Rows win over
the flag on both sides. The JSONL logs feed spike detection only (above).

**A transient failure keeps the last good server values.** After a success, a fetch that fails
with 429, a 5xx, a network error or timeout, or an unparseable body
(`is_transient_fetch_error()`) returns the previous rows, from both `fetch_exact_usage()` and
`fetch_codex_usage()` — the numbers do not vanish because the server hiccuped once. They are
cleared when the token is rejected (401/403) or absent (signed out): keeping them would hide
`token_expired` / `codex_token_expired`, or show a signed-out user someone's old numbers. Claude's
"was this call transient" is recorded per call in `_oauth_last_call`, not read from
`OAUTH_STATUS["last_error"]`, which stays stale across a call that sent no request — so a call
that finds no token after a transient failure clears the values. **A kept row whose reset time
has passed is dropped** (`drop_reset_rows()`), that lane only; the other lanes stay, and with no
lane left the result is None — a stale 95% must not sit next to a window that has already reset.
**Kept values do not re-teach the spike limits**: see `ok_t` below.

**Saving settings refetches only when the change needs it.** Both `save_settings` zero
`_oauth_cache["t"]` / `_codex_cache["t"]` only through `settings_cache_resets(prev, new)`
(snapshots from `settings_snapshot()`, i.e. `RUNTIME` plus `"lang"`): a language change, a
Claude `mode` switch or a changed `admin_key` resets the OAuth cache (row labels are translated
at parse time); a `codex_mode` switch or a changed `openai_admin_key` resets the Codex cache;
gauges, show toggles, budgets, sensitivity, greeting and pet reset nothing — the pill redraws
from the values already fetched.

**An emptied cache stays emptied (issue #44).** The usage worker runs one at a time, so a reset
can arrive while a fetch is in flight, and a sign-in fetches beside the worker. A fetch writes the
cache's `t` (its start time, which decides freshness) and `fetch_id` (a process-wide number that
tells apart two fetches that started at the same `time.time()` value) only when it starts
(`_usage_cache_begin()`); a failed one never writes `t`, and may shorten `ttl` to 60 s — not
after `http:429`, and not for Codex without a token, which keep 180 s (a Claude fetch with no
token sends no request, so its `ttl` follows the earlier `OAUTH_STATUS["last_error"]`: 180 s when
that is unset or `http:429`, else 60 s). Its results are stored only while the cache still holds
both (`_usage_cache_store()`). That check and the write are one step under `_usage_cache_lock`,
and `_usage_cache_begin()` writes under the same lock, so no newer fetch can start and store in
between: after a reset, or once a newer fetch has started, the older results are returned to the
caller and not cached. A reset (`t = 0`) takes no lock; one that lands between the check and the
write leaves the same state as one just after the store, because a store never writes `t`. The
call after a reset asks the server again. Once a newer fetch has started, calls within the cache's
`ttl` (180 s, 60 s after most failures) get what the cache holds without a new request: the
previous values while that fetch is in flight, its answer after it.

**Onboarding is decided by the token, not by the logs.** `compute_onboard_state(oauth,
has_token)` returns None in API mode, when there are server rows, or when a Claude OAuth
token exists — a token without rows is an outage, and telling that user to sign in would be
false. Otherwise it returns `"login"` when the `claude` CLI is found and `"install"` when it
is not, **even if recent logs exist** (logs say nothing about whether the numbers can be
fetched). Both refresh paths pass `has_token=claude_token_present()`, which looks only at
the already-cached token and the credentials file — never the Keychain API, which could
prompt on a 30-second timer. The refresh fetches usage first, so a Keychain user's token is
already cached by then.

**`learn_server_limits()` learns once per server reading.** The refresh runs every 30 s but
the OAuth and Codex responses are cached for 180 s, so both workers (macOS and Windows) pass
`claude_fetch=_oauth_cache["ok_t"]` and `codex_fetch=_codex_cache["ok_t"]` — the time of the last
**successful** answer, which only a success moves (a transient failure, a 401/403 and a cache hit
leave it alone). A provider whose key equals the one recorded at its last learning is skipped, so
the EMA is not re-applied to a cached row nor to the last values kept through a transient failure.
Do not key this on `t`: every attempt rewrites `t`, so a kept answer would be learned again. `None` (as `--report` passes) always learns. With no server rows at all,
`--report` prints `r_no_server_rows`.

**A row is learned only with its own answer's key.** The worker reads the logs between its fetch and
`learn_server_limits()`, so it also passes the caches (`claude_cache=`, `codex_cache=`). A provider
is learned only when its rows are the very object the cache holds at that moment. If another fetch
(a sign-in's direct call) has replaced them, or this fetch's store was refused, the rows and `ok_t`
belong to different answers: nothing is learned or recorded, and a later pass learns the newer
answer once. The recorded key also carries `ok_id`, the successful fetch's number, so two answers
with the same start time are both learned.

**The token cache is source-aware and re-validates without prompting.** `_oauth_token_cache`
records where the token came from (`src`: `file`, `cli`, `native`), the credentials file's
`(st_mtime_ns, st_size, st_ino)` signature when it came from the file (`file_sig`;
`_credentials_path()` / `_credentials_sig()`), and a `suspect` flag. A file-sourced token is
re-checked against that signature on every read: a changed or vanished file drops the cached
token and reads afresh, which is how a rotated `~/.claude/.credentials.json` is picked up
without a restart — and the only rotation signal the Windows port has, since the file is its
only source there. A fetch that fails for any reason other than 401/403 — 5xx, 429, a network
error, an unparseable body — keeps the token but marks it `suspect`; the next read re-validates
through **prompt-free sources only** (the file, then the `security` CLI if the token came from
the CLI) and never enters the native Keychain reader, which is the one path that can prompt. A
replacement token replaces the cache; none keeps the cached one; `suspect` clears either way.
A 401/403 still runs the forced walk (which may reach the native reader once, unless the user
declined); if that walk finds nothing, the dead token is **cleared** rather than re-served
during the cooldown, and `OAUTH_STATUS["auth_error"]` is set. `OAUTH_STATUS["last_error"]`
records the class of the last failure (`http:<code>`, `net`, `parse`; `None` after a success)
and is not rendered — the pill's memo key is unchanged. `fetch_exact_usage()` caches a failed
fetch for `OAUTH_FAIL_RETRY_SEC` (60 s) instead of `OAUTH_CACHE_SEC` (180 s), **except** after
`http:429`, which keeps the full 180 s because avoiding over-calling is why the cache exists.
The `_dbg` lines on this path carry status codes, exception class names and booleans only —
never token bytes.

### The `claude -p /usage` CLI fallback is opt-in and OFF by default

`_fetch_cli_usage()` returns `None` immediately unless `CLAUDE_PET_USE_CLI=1` is set in
the environment. **It does not run for ordinary users**, so do not describe the Claude subscription data source as
"OAuth, falling back to the CLI" without that qualifier.

The reason is in its docstring: the `claude` CLI launches the whole Claude Code Node app
as a child process, which scans the home directory, project directories, and other
folders. macOS attributes that access to the **parent** — ClaudePet — which then triggers
protected-folder prompts (Downloads, Photos, network volumes). Since OAuth already
supplies session, weekly, per-model, and credit rows, the CLI buys nothing and costs a
wall of permission dialogs. Leave it off.

### Token auto-recovery runs the CLI detached, in a private folder, once per attempt

Token auto-recovery (`recovery_tick` → `run_token_refresh`) and the Claude sign-in of the
in-app flow (`run_cli_login("claude")`, reached from the settings row, the menu items and the
pill's login click) run the `claude` CLI by default, on both platforms, and **both go through
`_run_refresh_job`, which never makes the CLI our child**. The only other way the CLI runs is
the opt-in `_fetch_cli_usage()` above. The Terminal functions `start_claude_login` /
`start_claude_install` / `start_codex_login` / `start_codex_install` still exist in the core
but no menu item, pill click or settings button reaches them, and the Windows port's console
helper is gone.
`recovery_spawn_argv` / `login_spawn_argv` return only the program the job runs — on macOS its
`argv[0]` is the CLI itself, which is fine: detachment is a property of `_run_refresh_job`,
not of an argv's shape.

- **macOS** — a one-shot launchd job: `_launchd_job_spec()` written as a plist and
  bootstrapped into `gui/<uid>`, with `WorkingDirectory = recovery_cli_cwd()` and `KeepAlive`
  false. `_launchctl_bootout()` runs before (a stale job with the same label — v0.26's, after
  an update — makes `bootstrap` fail) and after. `clear_stale_launchd_jobs()`, started once by
  `run_gui()` on a daemon thread, also boots out both labels at launch — the recovery one only
  when no attempt holds `_recovery_busy` — so a v0.26 job orphaned by an update or a quit
  mid-attempt does not wait for the next attempt to be cleared.
- **Windows** (recovery only) — WMI `Win32_Process.Create` (`_win_wmi_create`) with
  `CurrentDirectory = recovery_cli_cwd()` and `ProcessStartupInformation =
  Win32_ProcessStartup{ShowWindow=0}`.

Three changes to refuse:

- **`launchctl submit`.** It has no working-directory option (launchctl(1)), so the CLI
  started in `/`, and launchd keeps re-running the job (observed below). v0.26 shipped it.
- **Starting the CLI in `/`, the home directory, or wherever the app happens to be** (the
  installed bundle's own working directory is its `Contents/Resources`). Always
  `recovery_cli_cwd()`.
- **`CreateFlags` = `CREATE_NO_WINDOW` (0x08000000) on the WMI call**, added "to be safe": WMI
  rejects it with ReturnValue 21 and nothing spawns. `_spawn_no_window_flags()` is for our
  own helper subprocesses only.

**Observed** — scoped samples, not invariants:

- 2026-09-30, one Mac, Claude Code CLI 2.1.284, launched by launchd with the token hours from
  expiry: started in `/`, it tried to read `~/Music`, `~/Pictures`, `/Volumes`, `/home` and a
  path under `~/Documents` within 5 s. Started in a private folder it requested no protected
  location — four runs with the TCC log checked: three in an empty folder (a scratch folder
  once, the app's own `cli` folder twice) and one in a non-empty scratch folder; the only TCC
  request in those windows was a non-prompting `DeveloperTool` preflight by `syspolicyd`, in
  one run. (That `/` run was sandboxed with every service already granted, so it could not
  prompt.) The prompts that did appear came from v0.26's own recovery jobs, which also ran the
  CLI in `/`: the tccd log for 05:28–06:52 holds 14 `AUTHREQ_PROMPTING` lines from 7 PIDs of
  the token-refresh job (CLI 2.1.284). TCC attributed them to the CLI itself and keyed them to
  its **versioned install path** — this Mac holds separate rows for four versions (2.1.271,
  2.1.278, 2.1.283, 2.1.284) — so an answer for one version did not carry to the next. Hence
  the fix is to not trigger the reads, not to get the user to answer once.
- Same day, same Mac: launchd re-ran `submit` jobs after a clean `exit(0)`, although
  launchctl(1) says only "in the event of failure" — one logged v0.26 attempt spawned the CLI
  three times, and a probe `submit` of `/usr/bin/true` ran three times in 24 s.
- One Windows 11 machine (10.0.26200), Windows Terminal as the default terminal: without
  `ShowWindow=0` a visible terminal window appeared for the CLI's run in 5/5 spawns; with it,
  0/2.
- Not observed: a private-folder run that actually refreshes the token (it cannot be forced),
  other CLI versions, other Windows versions or default terminals, and the login shape through
  `_run_refresh_job` on Windows (the port takes it since v1.2.0; nobody has run it there). The full record is in
  `_win_wmi_create` and the comment block above `REFRESH_MARGIN_SEC`.

**To see what a process touches without prompting anyone:** a `sandbox-exec` deny on a path
short-circuits TCC (a sandboxed `ls ~/Downloads` made no `tccd` request; the same `ls`
unsandboxed did), so deny the protected locations and read the kernel's `Sandbox: … deny` log
lines.

### Gemini usage runs `agy -p /usage`, and never a signed-out `agy`

Gemini (since v1.2.0, macOS and Windows — `fetch_gemini_usage()` returns at once on any other
platform) is read by running the Antigravity CLI:
`agy -p /usage --output-format json`, no shell, in the private folder `gemini_cli_cwd()`,
under `GEMINI_AGY_TIMEOUT`. `parse_agy_usage()` turns the answer into rows of the usual shape
`(label, pct_used, reset_dt, None)`: one `gemini_group:<bucket id>` per bucket and nothing
else; a bucket marked `"disabled": true` is left out. **The Gemini line has Claude's shape
(since v1.2.2, TOK-63)**: the Gemini bundle's session row, then its weekly row, and below
them the Claude·GPT bundle's session and weekly rows. The order is made by the parser from
the bucket's `window` (`gemini_window_seconds()`, shortest first, unknown windows last), never
from the server's order — `agy` sends weekly first — and never from the bucket id. There is no
`"gemini"` summary row any more: it showed one bucket's value a second time. The window names
are the shared ones — `t("session")` / `t("weekly")`, and `gemini_group_session` /
`gemini_group_weekly` (derived as `gemini_group` + that word) for the other bundle; no
user-visible string calls the short window "5 hours" in any language, and
`tests/test_cli_state_matrix.py` holds that for the app's strings, the READMEs, the release
notes and the site.
The gauges are `GEMINI_GAUGES = ("session", "weekly", "group")` (default session + weekly;
the pre-1.2.2 names `"gemini"` and `"limits"` are read as session + weekly through
`GEMINI_GAUGE_LEGACY`), filtered by
`filter_gemini_rows()` against `gemini_gauges`, and `gemini_summary_segment()` returns the
pill segment — **or nothing**. Gemini has no status segment: without rows its line is absent.

It runs apart from the main refresh, on its own daemon thread (`start_gemini_refresh()`), and
only while Gemini is shown. The rules, each of which exists because the opposite shipped or
was measured:

- **Cadence.** At most one automatic run per `GEMINI_AUTO_SEC` (5 minutes). A click on the
  pet or pill (`allow_keychain_prompt()`) asks for a run now, but never within
  `GEMINI_CLICK_MIN_SEC` of the last one. After a transient failure the previous rows are kept
  for `GEMINI_KEEP_SEC`.
- **A signed-out `agy` is not run.** The user's words: "로그인 안 하면 표시 안 하면 되는 거야!
  왜 로그인을 재시도해". Before running, `_gemini_login_marker()` asks whether a sign-in
  exists: `security find-generic-password -s gemini -a antigravity` **without `-w` or `-g`**
  (exit 0 = present, 44 = absent, anything else = unknown — that cycle is skipped and the last
  rows stay), plus whether the CLI's fallback file
  `~/.gemini/antigravity-cli/antigravity-oauth-token` exists. Nothing secret is read: the
  marker is `(item present, the item's "mdat" line, (file exists, mtime))`. No item and no file
  → zero runs, no line, and, when `agy` is installed, the right-click menu offers
  `menu_gemini_login`
  (`compute_gemini_onboard_state()`; the item starts the in-app flow, which opens a visible
  window running the same `agy -p /usage --output-format json`, never bare `agy` — see [Installing and signing in](#installing-and-signing-in-to-the-three-clis-from-the-app)). A locked keychain is not asked; with no earlier answer nothing is run at all.
  `agy` not installed → `not_installed`, decided before `security` is called.
- **The fingerprint stops it and restarts it.** A keychain item can exist and still be dead
  (signed out with the item left behind, an expired refresh token). When a run asks for a
  sign-in — judged from stderr only (`_agy_wants_login()`), and the process is ended at once —
  the marker of that moment is stored as `auth_failed_marker` and automatic runs stop. They
  resume when the marker changes (the user signed in: `mdat` moved, or the fallback file
  appeared, changed, or vanished) or when the user clicks. Choosing the menu's sign-in item is not itself
  a retry signal.
- **`SSH_*` is removed from the child's environment, and the browser is blocked by a fake
  `open`** (`_agy_env()`). A signed-out `agy` opens the default browser with `open <url>`. The
  first attempt to stop that was `SSH_TTY=1`, and it broke everything: **observed** 2026-11-18,
  one Mac, agy 1.5.11 — with any SSH variable set the CLI logs "Using file-based token storage
  because SSH session detected", ignores the keychain, and answers "Authentication required"
  for a signed-in user; the same minute without it, `SUCCESS`. So the environment is a copy of
  `os.environ` with `SSH_CLIENT` / `SSH_TTY` / `SSH_CONNECTION` deleted, `NO_COLOR=1`, and
  `PATH` prefixed with a private 0700 folder holding one `open` that is `#!/bin/sh` + `exit 0`
  (`_gemini_fake_open_dir()`). The folder and file are re-checked immediately before every
  run and made again if missing or altered — without them `PATH` falls through to
  `/usr/bin/open`. If they cannot be made, `agy` is not run. The app's own environment is never
  changed. `start_gemini_login()` removes `SSH_*` in its window too but never uses the fake
  `open` — there the browser must open. Do not put
  `SSH_TTY` back, and do not add the fake `open` to the menu path.
- **The process is its own group and is always reaped** (`_agy_exec()`:
  `start_new_session=True`, `os.killpg`, then `wait`). The limit is measured with
  `time.monotonic()`.

Not observed: a signed-out `agy` actually stopping at the fake `open` on this Mac (signing
out was off-limits; it rests on the Antigravity side's isolated run), other agy versions, and
the bundled app's shorter `PATH`. `ANTIGRAVITY_APP_DATA_DIR` is not consulted — the CLI does
not use it for the token file.

**On Windows the same rules hold with different primitives.** None of this has run on a real
Windows machine; it is gated by `tests/test_gemini_windows.py` only.

- **Where `agy.exe` is looked for** (`_find_agy_cli()`): `PATH`, then
  `%LOCALAPPDATA%\agy\bin\agy.exe`, then `%USERPROFILE%\.local\bin\agy.exe`, then the
  app-private bin.
- **The sign-in marker is a Credential Manager entry**, target `gemini:antigravity`
  (`GEMINI_CRED_TARGET`), read by a **child of ourselves**: the app re-runs its own
  executable with `--gemini-cred-probe` (`_gemini_cred_probe()` → `gemini_cred_probe_main()`,
  dispatched first thing in the port's `main()`). The child calls `CredReadW`, zeroes the
  blob, frees it, and prints only `1 <LastWritten>` or `0`; the parent treats any other
  answer as unknown (`parse_gemini_cred_probe()`). The secret never reaches the parent
  process. `CredEnumerateW` and `cmdkey` are not used.
- **The browser is blocked by a stand-in `rundll32.exe`** — the Windows `agy` opens a URL
  through `rundll32`. `_gemini_fake_rundll_dir()` keeps
  `%LOCALAPPDATA%\me.yeongyu.claudepet\fake-open\rundll32.exe` as a copy of this machine's
  own `System32\systray.exe` (a signed system binary that does nothing with those arguments),
  checks its size and SHA-256 against the original before every run, and puts that folder
  first on the child's `PATH`. `NoDefaultCurrentDirectoryInExePath=1` is set as well.
- **The tree is ended with `System32\taskkill.exe /PID <pid> /T /F`** (`_agy_kill_group()`),
  only while `agy` is still alive — a dead pid may already belong to another process — and
  the child is started with `CREATE_NO_WINDOW`.
- `AGY_CLI_DISABLE_AUTO_UPDATE=1` is set on both platforms, and `request_gemini_refresh()` is
  the click signal the port calls (the port must not name macOS keychain functions).

**[NEVER]** read the keychain item's secret (`-w`, `-g`) or the fallback file's contents, run
`/logout`, or run the real `agy`, `security` or `/usr/bin/open` from a test.
`tests/test_gemini_usage.py`, `tests/test_gemini_agy_cadence.py` and `tests/test_gemini_pill.py`
use an emulated child and a `security` stand-in.

### Installing and signing in to the three CLIs from the app

Since v1.2.0 the settings window has an **AI connections** column (`ai_sec`) with one row per
provider — Claude Code, Codex, Gemini — each a status and at most one button. The button
installs the provider's official CLI when it is missing and then carries on into that CLI's
own sign-in. The five right-click items (`installClaude_`, `loginClaude_`, `installCodex_`,
`loginCodex_`, `loginGemini_`; `_install_claude` … `_login_gemini` in the port) and the pill's
login/install click start the same flow and open the settings window, because that is where
progress and Cancel are shown. No path opens Terminal or a console to run an install script.

The pieces, all in the core: `ai_connect_row()` (pure — status key, button key, percent,
hint) → `start_ai_connect()` (daemon thread) → `run_ai_connect()` → `install_cli()` then
`run_cli_login()`. Each provider has one job dict (`new_ai_job()`) the UI reads once a second.

**It runs only because the user pressed something.** Nothing on the refresh, recovery or
Gemini-read paths reaches `run_ai_connect`, `install_cli`, `run_cli_login` or
`cli_stage_download` — a sign-in window that reopens by itself is the failure this rules
out. A failed attempt stops with a reason and a "Try again" button; it is never retried
automatically. The one thing that runs unasked is the daily update below.

**Installing** (`install_cli()` → `(True, path)` or `(False, kind)`, never an exception):

- **A CLI the user already has is used and nothing is downloaded.** `find_cli()` — and
  `_find_claude_cli()` / `_find_codex_cli()` / `_find_agy_cli()`, which give the same answer —
  look in the user's places first and in the app-private bin **last**, and there only when
  `app_cli_ok()` holds (a regular file, not a link, owned by the user).
- **Only the vendor's own server**, never a copy shipped in the app: Claude Code from
  `downloads.claude.ai/claude-code-releases` (`latest` → `{version}/manifest.json`, SHA-256),
  Codex from `releases.openai.com/codex/channels/latest` (GitHub's `releases/latest` only when
  that does not answer; SHA-256 from the asset's `digest`), `agy` from its auto-updater
  manifest (SHA-512). `cli_release_info()` refuses an unsupported platform before asking any
  server, and refuses a manifest whose version, URL or digest is not the expected shape.
- **Staged, hashed, one entry, signature, then swapped in.** `cli_stage_download()` streams
  into `bin/staging/` (0700, random name, `O_EXCL`) while hashing; `cli_extract_one()` takes
  exactly the one expected regular-file entry out of an archive (never `extractall`);
  `cli_signature_ok()` checks the code signature on the staged file — macOS
  `/usr/bin/codesign --verify --strict -R <requirement>`, where the requirement
  (`cli_signing_requirement()`) is an Apple-anchored Developer ID Application certificate
  whose `subject.OU` is the vendor's team (`CLI_TEAM_IDS`), and then the `TeamIdentifier`
  line as well; Windows Authenticode `Valid` plus the certificate's `O`
  (`CLI_AUTHENTICODE_ORGS`, `authenticode_ok()`); only then one `os.replace` into the bin.
  **Do not take the `-R` off.** Without a requirement `codesign --verify` passes an ad-hoc
  signature, and an ad-hoc signature can carry any `TeamIdentifier` — the first version
  checked only those two and would have installed such a copy. On Windows the PowerShell
  child that reads the signature is started without `PSModulePath` (any spelling): when the
  app was launched from PowerShell 7 that variable points at 7's modules and
  `powershell.exe` 5.1 cannot load `Get-AuthenticodeSignature` — every install failed that
  way on the first real Windows run. The hash comes from the same
  server as the file, so the signature is the check that survives a compromised server — do
  not drop it because the hash "already passed". `cli_signature_ok()` leaves its
  answer in `_cli_sign_last` (`ok` / `mismatch` / `unchecked`), so the row says `signature` or
  `signcheck`; neither installs. **Child output is never read with bare `text=True`**
  (`_tool_text()`): the py2app bundle's Python decodes as strict US-ASCII whatever `LANG` says, and
  `codesign -dv` prints a U+202F space in its `Timestamp` line — through v1.4.1 every CLI install
  from the shipped Mac app failed as "signature" for that reason alone (TOK-122). Any failure empties staging and leaves the
  previous file. TLS verification is the app's ordinary certifi opener and is never relaxed.
- **The app-private bin**: `~/Library/Application Support/me.yeongyu.claudepet/bin/` (0700,
  files 0755) on macOS, `%LOCALAPPDATA%\me.yeongyu.claudepet\bin\` on Windows
  (`app_cli_bin_dir()`, which does not create it when merely asked). On Windows a bin,
  staging, target or `fake-open` folder that is a reparse point (a junction) is refused, by
  the same test `app_cli_ok()` uses (`_is_reparse_point()`: `st_file_attributes & 0x400`) —
  `os.path.islink` does not see a junction.
- **The user's `PATH`, shell files and registry are never touched**, and the official install
  scripts (`install.sh`, `install.ps1`) and `claude install` are never run — those are what
  edit shell configuration and `~/.local/bin`. So a CLI the app installed is not on the user's
  `PATH`; that is intended.
- **Daily update, app-installed CLIs only, on both platforms.** `install_cli()` writes a
  small meta file (version, time checked). `start_app_cli_updates()`, called from the refresh
  on macOS (`refresh_`) and on Windows (`PetWindow.refresh()`), does nothing unless `app_cli_update_due()` — the app installed it, the user has no copy of their
  own, and `CLI_UPDATE_SEC` (a day) has passed. `update_app_cli()` downloads only when the
  version differs, by the same staged-and-verified route, and quietly skips a cycle when the
  file cannot be replaced (Windows, CLI running). An app-installed `claude` — and only that
  one, never the user's own — is started with `DISABLE_AUTOUPDATER=1` /
  `DISABLE_INSTALLATION_CHECKS=1` (`cli_env()`): through the launchd job's
  `EnvironmentVariables` on macOS, and on Windows, where a WMI-created process inherits
  nothing from us, by `set`-ting both inside the `cmd.exe` line that starts it
  (`_win_app_claude_cmdline()`; not yet run on a real Windows machine).
- **Uninstall removes it.** `UNINSTALL_PATHS` holds the macOS app folder; on Windows the
  port's uninstall already deletes `%LOCALAPPDATA%\me.yeongyu.claudepet`. The user's own CLIs
  and each CLI's sign-in data (`~/.claude`, `~/.codex`, `~/.gemini`) are left alone.

**Signing in** (`run_cli_login()` → `ok` / `already` / `denied` / `timeout` / `cancelled` /
`failed` / `not_installed`). The CLI does the sign-in; the app makes, reads and stores no
token.

- **Claude Code** — `claude auth login --claudeai` (`login_spawn_argv()`) through
  `_run_refresh_job`, up to `LOGIN_TIMEOUT_SEC` (300 s). Not started when a token is already
  present. Success is a token the app can see, or — for a keychain user, whose token cannot
  be read without a prompt — a changed keychain `mdat` or credentials-file signature.
  Cancel takes effect at once: for a sign-in `_run_refresh_job` is given `cancel=` and
  `outcome=`, and its wait (`_job_wait()`) then looks at the cancel flag every 0.1 s and takes
  the job down (`cancelled`); past the limit it is `timeout`, not `failed`. Recovery passes
  neither and keeps its 2-second polling.
- **Codex** — `codex login` as our child with no terminal, in the private folder, up to
  `CLI_LOGIN_TIMEOUT_SEC["codex"]`. **It is not started when a valid sign-in exists**: that
  command discards the existing sign-in as it starts, so "sign in again" on a signed-in user
  would sign them out if they then closed the browser. This guard is also why a connected
  row has no button. "Valid" is `cli_logged_in("codex")` — a token in `auth.json` **and** no
  `CODEX_STATUS["auth_error"]`; a token the server rejected is not protected, so its
  [Sign in] really runs `codex login`. Success is exit 0 **and** a token in `auth.json`. On cancel
  or timeout the app first asks the CLI's local callback server to stop
  (`CODEX_LOGIN_CANCEL_URL`, two seconds at most) and then ends the process tree.
- **Gemini** — a **visible window** (`start_gemini_login()`: Terminal on macOS, a new
  console on Windows) running `agy -p /usage --output-format json`, the same arguments as the
  background read. `agy` finishes its sign-in only when the code the browser shows is pasted
  into a real terminal; a piped child never receives it (measured on Windows, 2026-11-19).
  The window opens with three lines in the app's language (`term_gemini_step1`–`3`: sign in
  in the browser, copy the code, paste it here and press Enter), and the settings row shows
  `ai_login_paste` with the same guidance. **Do not run bare `agy` there**: its TUI switches
  to the alternate screen and hides those three lines. **Only stdout is discarded** (the JSON
  body); stderr — the sign-in notice and the paste prompt — must stay visible and must stay
  the terminal (do not pipe it through `tee` to read it: the sign-in leans on that terminal
  and a signed-out `agy` cannot be tried here). When `agy` ends, its exit code picks the
  closing: `term_gemini_done`, or `term_gemini_failed` plus `term_gemini_cert_hint`. **A
  non-zero exit never prints a time-out line** — 1.2.0 printed "time ran out" after an `agy`
  that had died at once on a certificate error, and there is no `term_gemini_timeout` key any
  more. **The window opens only when there is no sign-in, or `agy` has asked for one**
  (`_gemini_login_precheck()`): with a keychain item / Credential Manager entry present, the
  app first does one hidden read — it answers `already` when that works and `unreadable` when
  it fails for any reason other than a sign-in demand, and no window opens. While that check
  runs the job's phase is `verify`; it becomes `login` only when the window really opens.
  `SSH_*` is removed and `AGY_CLI_DISABLE_AUTO_UPDATE=1` set in the window too, but the fake
  `open` / `rundll32` is not used — the browser has to open. **The app does not close that
  window, kill that process, or handle the code**, and it cannot see that exit code: its own
  success test is the sign-in fingerprint *changing* (`_gemini_login_marker()`). After
  `GEMINI_LOGIN_HINT_SEC` the row merely turns into "Try again"; a sign-in finished later is
  still picked up by the ordinary read.

**The first-run window (TOK-49)** asks once, when the app starts with no `~/.claude_pet.json`
(`first_run_due(cfg, config_file_exists())`, read right after `load_config()`), which AIs the user
uses: Claude, ChatGPT (Codex), Gemini (Antigravity), each with one line saying what will be shown
(`first_hint_*`). Ticked by default: a provider whose CLI is found or that is signed in, else
Claude alone. [Start] writes `show_claude` / `show_codex` / `show_gemini` and `onboarded`
(`apply_first_run`), then runs `run_ai_connect` for the chosen providers that are not connected,
**one after another** (`start_first_run_connects` — never two browser windows at once; a provider
already running or cancelled is skipped, a failure moves on), and opens the settings window, whose
"AI connections" tab shows the progress. [Later] and the X write `onboarded` only. An existing user
has a config file and never sees it. The places come from one core table, `FIRST_RUN_LAYOUT`
(`first_run_rect()`), that both ports read: macOS `open_first_run` / `close_first_run` in
`run_gui`, Windows `FirstRunDialog` / `PetWindow.close_first_run`.

**"Connected" means the usage can be read now**, not that sign-in data exists
(`cli_logged_in()`): Claude — a token and no `OAUTH_STATUS["auth_error"]`; Codex — a token
and no `CODEX_STATUS["auth_error"]`. Otherwise the row offers [Install] or [Sign in] according to
whether the CLI is found.

**Gemini is the exception, since TOK-61: [Sign in] appears only when there is no sign-in or
`agy` asked for one.** The user's words: "이미 로그인되어있으면 … 로그인이 왜 필요해! 그냥
바로 로딩되서 가져와야지!". `gemini_link_state()` is `connected`, `unreadable` / `cert` (a
sign-in exists and the last read failed for a reason other than a sign-in demand —
`_GEMINI_TRANSIENT`), `login` (no sign-in, or `_agy_wants_login`), or `unknown`.
`cli_logged_in("gemini")` is true for the first three, so a network or certificate failure
never offers [Sign in]: the row reads `ai_unreadable` ("connected · can't read usage now")
with the tail of `agy`'s own error line in the hint (`ai_connect_detail()` → `detail=` of
`ai_connect_row()`; shown on screen only, never logged), and the read is retried after
`GEMINI_FAIL_RETRY_SEC` (60 s) instead of five minutes. `unknown` before the first answer
shows "checking" with no button. Both settings windows call `gemini_row_refresh()` once a
second so the row is read even when Gemini is hidden from the pill; how often `agy` actually
runs is still `fetch_gemini_usage()`'s decision.

**No child inherits the bundle's `SSL_CERT_FILE` / `SSL_CERT_DIR`** (`child_env()`). A py2app
bundle puts both in its own environment, pointing at
`…/Contents/Resources/openssl.ca/no-such-file`. `agy` (Go) started by the app, and the
Terminal the app opened, inherited them and failed every request with `x509: certificate
signed by unknown authority` — measured on the maintainer's Mac mini with 1.2.0, while `agy`
in an ordinary terminal worked. A from-source run has no such variables, which is why
development and CI never saw it. `cli_env()`, `_agy_env()`, the opt-in `claude -p /usage`
and the `open` that starts Terminal all go through `child_env()`, and every Terminal script
(`_run_in_terminal`) and the Windows console command begin by clearing the two
(`_SSL_UNSET_SH` / `_SSL_UNSET_PS`). The rule is the same everywhere: drop a value that
points inside an `.app` or at nothing; keep a real file the user set themselves (a company
CA bundle). The app's own `os.environ` and its own HTTPS are not touched. Right after a sign-in returns `ok`, `run_ai_connect()` clears what
the earlier failure left behind so the row turns to connected at once: for Gemini `t = 0`,
`ok_t = now`, `auth_error = False`; for Codex `auth_error = False`; for Claude
`_oauth_token_cache`'s `next_retry` and `declined` and `OAUTH_STATUS["auth_error"]`, followed
by one `fetch_exact_usage()` when any of those had been set (they are what would have kept
the new token from being read).

**A menu item or pill click never clears a running job's cancel flag** (`ai_idle()`): while
a download or sign-in is in progress they only open the settings window. Clearing the flag
there would undo a Cancel the user had just pressed.

`_dbg` lines on these paths carry kinds, states and exit codes only — never a URL (download
URLs can carry signed queries), a path or a token.

**Observed** — one Mac (arm64), 2026-11-19, once: `install_cli("codex")` downloaded 0.170.0
into the app-private bin, hash and signature passed (`TeamIdentifier=2DC432GLL2`), and
`codex --version` ran; `claude` and `agy`, already installed, were returned without asking a
server; the shell files, `PATH` and `~/.local/bin` were unchanged before and after. With the
`-R` requirement, the real `claude`, `codex` and `agy` binaries each passed for their own
vendor and failed for another's, and an ad-hoc-signed copy of a system binary failed for all
three. **Not
observed:** any of the three sign-ins through this flow, an actual Claude Code or `agy`
download, the GitHub fallback, an Intel Mac, the daily update replacing a file, and all of it
on Windows.

**[NEVER]** download from a real server, run a real CLI, or write to the real app-private bin
from a test. `tests/test_cli_install_login.py` passes `http_get=` / `opener=` stand-ins and
keeps everything under a temp directory.

### Timing: what recomputes when

Two `NSTimer`s are registered on the same `Ticker` object, and conflating them is the
usual source of wrong statements about this app:

| Timer | Interval | What it does |
| --- | --- | --- |
| `tick:` | `TICK = 0.05` (20 Hz) | **Renders only.** `tick_()` reads `state["stats"]`, picks a mood, advances the animation frame. It never calls `compute_usage()`. |
| `refresh:` | `REFRESH_SEC = 30` | Hands `work()` to `start_usage_refresh()`, which runs it on a daemon thread, **one at a time**. `work()` calls `fetch_exact_usage()` and `fetch_codex_usage()`, then `compute_usage()` (the Claude spike snapshot) and, when Codex is shown, `parse_codex_entries()`; then `learn_server_limits()`, `claude_spikes()` / `codex_spikes()`, the cost calls for whichever provider is in API mode, `compute_codex_onboard_state()`, and finally sets `state["repaint"]`. |

**One usage worker at a time, on both platforms (issue #44).** While a pass runs, a new
request — a tick, a double-click, a settings save — starts no second thread; it sets one
"again" mark, and exactly one more pass follows when the running one ends, also when it ended
in an exception. The generation number is taken by `work()` as it starts
(`begin_refresh_generation()` on macOS, `_refresh_gen` on Windows), so a skipped tick does not
supersede the running pass and a slow pass's result is still applied; a settings save bumps the
generation itself, which drops the running result. `start_gemini_refresh()` and
`start_app_cli_updates()` are still called on every request, outside this guard. Until a pass
returns there are no further usage refreshes, so a new blocking call in `work()` needs a
timeout. (The native Keychain read is not such a call: it runs on its own daemon thread and
`_keychain_token_native_bounded()` waits for it at most `NATIVE_WAIT_SEC`.)

So: **server values and the spike snapshot are refreshed every 30 seconds — or as soon as a
slower pass allows — on a background thread; the 20 Hz tick only renders the last result.** The refresh also runs on two one-off
paths — a priming `refresh_(None)` at startup and a manual refresh on double-click — and a
settings save starts one. Saving settings itself reads no logs (there is no limit to
back-solve any more). The Windows port's `PetWindow.refresh()` runs the same sequence on a
`QTimer` and hands the result to the GUI thread through `_apply_pending()`.

When this document or a changelog says "the previous tick" — for instance in the
session-reset jump below — it means **the previous 30-second refresh**, not the
previous animation frame. The distinction matters: across 16 ms nothing changes, while
across 30 s a session boundary can pass.

### The pill is one summary line per provider, and where the logs still reach it

Since v0.24 the pet carries **one** pill, drawn by `draw_summary_pill()` from
`roam_summary()` / `roam_summary_runs()`: a first line such as `세션 42% · 주간 17% ·
Fable 12%` and, when any gauge has a reset time, a smaller second line with the reset
times (`리셋 세션 3시간 43분 후 · 주간 2일 4시간 후` — the reset word once, then `<label> <countdown>`,
consecutive duplicate countdowns collapsed).
There are no gauge bars and no mode/version status line any more — the user unified the
display on the roaming summary ("그거로 통일하자", 2026-09-12). `full` and `summary` in
`RoamDisplay` are the **same pill**; they differ only in what switched it on (the user's
`show_panel` preference vs. the arrival latch), and `folded` is pet-only. The pill is
`SUMMARY_H` tall with one line and `SUMMARY_H2` with two; `pill_h()` is the two-line strip
the logical window reserves.

What a provider's line contains is decided by pure functions: `roam_summary()` for Claude
Code and `codex_summary_segment()` (→ `roam_summary_codex()` / `roam_summary_codex_cost()`)
for Codex. Each returns one `(kind, payload)` segment or nothing:

| kind | when | line |
| --- | --- | --- |
| `exact` | server rows exist for that provider | the chosen gauge rows, server labels verbatim, values in emerald |
| `cost` | that provider is in API mode with its Admin key and a cost | today's cost, then this month's when known (`/ $budget` when a budget is set) |
| `status` | otherwise | one translated status key — `token_expired`, `onb_install` / `onb_login`, `scanning` / `loading`, `need_admin_key` / `api_key_rejected` / `api_unreachable`, and for Codex `codex_token_expired`, `codex_need_admin_key` / `codex_api_key_rejected` / `codex_api_unreachable` |

**There is no `estimate` kind.** `SUMMARY_APPROX` (`≈`), `SUMMARY_COLORS["estimate"]`
(amber) and the trailing `⚠` the adapter used to append after a token rejection were all
removed on 2026-10-05. A rejected token now reads `token_expired` whatever the logs hold.

**The user's choices filter the rows, in the adapter.** `provider_shown(runtime, provider)`
is `show_claude` / `show_codex` **and** at least one chosen gauge — a provider with no gauge
ticked is the same as a hidden one. Hand-edited values are coerced (`config_bool()`,
`provider_gauges()`, and `apply_config()` stores the result): `"false"`, `"0"`, `"no"`, `0`
and `False` mean off, and a `*_gauges` value that is not a list falls back to the default
rather than hiding the provider. Claude rows are classified by `claude_gauge_class()`
(from `_label_order`: 0 session, 1 weekly, 9 credit, anything else — 2 for a family row,
5 for an unrecognised server window — is per-model) and filtered by `filter_claude_rows()`
against `claude_gauges`; Codex rows (`codex_session` / `codex_weekly`) by
`filter_codex_rows()` against `codex_gauges`. Rows not chosen are hidden, and so are their
resets. `roam_summary()` still takes only the first `SUMMARY_GAUGE_ROWS` gauge rows by
position, while a credit row passes outside that cap (with `credit_text` in money mode).
Both providers hidden gives the single status `no_providers`, whose click opens Settings.

**Colour carries two things, on two different runs.** The *value* run says where the
number came from: `SUMMARY_COLORS["exact"]` is emerald (server percentages) and API cost
amounts are coral. The *label* run (session/weekly/model, today/this month) is white
(`"value"`) and turns `"warn"` at 50 % and `"bad"` at 85 % — `summary_value_kind()` — or
`"bad"` outright when that provider is spiking, in which case the label is also prefixed
with `SUMMARY_SPIKE` (`▲`). (The user first asked for the opposite assignment and then
swapped it the same day: "텍스트랑 수치랑 색을 반대로 하자".) The second line is `"sub"` (the
dim text colour). In API mode the line is `오늘 $x · 이번 달 $y / $budget` with the words
"이번 달" coloured by this month's share of the budget. `roam_summary()` stays pure: the
adapter pre-formats reset times with `fmt_countdown()` and passes them in (`row[2]`), and
passes `spike_first` and `credit_text`. The adapter, `roam_summary_text()`, memoises its
result per input and 5-second window because it runs on every 20 Hz tick while the pill is
visible.

**Runs are the extension point.** `roam_summary_runs(segments, t)` turns a list of
segments into two run lists, `(main, sub)`, each `[(text, kind), ...]`; the renderer draws
each run in its kind's colour and `roam_fit_runs()` trims a line from the end when it
exceeds the pill. Adding another
provider (GPT, Gemini) means appending a segment — no drawing code changes.

**Font.** The line is set in the bundled Pretendard SemiBold (`fonts/`, OFL 1.1). Inside
the app bundle `ATSApplicationFontsPath` registers it; from source, `run_gui()` registers
it with CoreText. If neither works the summary falls back to the system monospaced font.
The Windows port on the `windows` branch is meant to load the same file through Qt so the two
platforms draw identical glyphs; nothing in this tree depends on that.

**Where the logs still reach the screen.** The numbers are server values, but three visible
paths are driven by the log-based spike signal (and, for path 3, by nothing from the logs
at all). Re-derive this list from the source before relying on it — it has been wrong
before, including once in v0.24's own draft.

1. **A provider's session label turns red with ▲ — inside the pill itself.** For Claude the
   adapter passes `spike_first=provider_spiking(stats, "claude")`, `roam_summary()` marks
   the first row (never a credit row), and `_summary_segment_runs()` prefixes that label with `SUMMARY_SPIKE` and
   colours it `"bad"`; Codex gets the same through `codex_summary_segment(..., spiking=
   provider_spiking(stats, "codex"))`. The value beside it is untouched and still emerald.
   Note the asymmetry: a weekly or per-model spike of a provider marks **that provider's
   first (session) label** — and never the other provider's.
2. **Spike → the pet, and it outranks the server.** `current_mood()` consults
   `spike_info(state["stats"])` — true when a *shown* provider is spiking — and returns
   `"failed"` *before* it reaches `mood_for(None, rows, codex_rows=...)`, which derives a
   mood from the highest server percentage among the **shown providers' selected gauges**
   only (each provider's rows filtered by its own gauge choice; credits excluded; no server
   rows → `"idle"`, never a mood from the logs). So a false spike overrides a perfectly good server
   reading. Four further effects hang off that same signal: `tick_()` forces a repaint for
   as long as a spike is live; the pet is tinted by a pulsing spike-coloured overlay that
   exists on no other path; the **mouse-proximity greeting is suppressed**, since its guard
   includes `not spike_info(state["stats"])`; and `roam_tick()` folds a live spike into
   `busy`, so the pet neither sets out on a walk nor keeps its arrival latch while a spike
   shows. A spike of a hidden provider moves none of this — there would be no ▲ on screen
   to explain it.
3. **The session-reset jump uses server values.** `session_reset_jump(prev_claude, claude,
   prev_codex, codex)` compares the previous refresh's server session row with this one —
   Claude's `_label_order` 0 row and Codex's `codex_session` row, each on its own — and the
   pet jumps once when either crosses from above 5 % to below 1 %. No log percentage is
   involved, and it has no mode guard: it fires in API mode too whenever server rows exist.
   **Since TOK-92 the other visible gauges are watched too** (`reset_watch_tick()`, called by
   both refresh paths right after `session_reset_jump`): Claude's weekly and per-model rows,
   `codex_weekly`, and every Gemini row, filtered like the pill (shown provider, not API mode,
   chosen gauge, no credit row). The same >5 % → <1 % rule; it is a **surprise** reset when the
   previous reading's reset time was more than `RESET_SURPRISE_SEC` (10 min) away, otherwise
   scheduled. Scheduled → one jump, surprise → two (`state["jump_more"]`) and that gauge's
   label in `"accent"` for `RESET_MARK_SEC`; several gauges at once are one batch. **Since TOK-98**
   a Codex lane missing from a *successful* answer (a list of rows) is forgotten — a Pro account
   has no session window, and a window that comes back is a new one, not a move of the old one;
   a round with no Codex rows at all (`None`) is a failed round and forgets nothing
   (`tests/test_codex_no_session_window.py`). A reset
   time that moves by more than `RESET_MOVED_SEC` (1 h) while the previous one has not yet
   passed puts that gauge's countdown in `"sub_hi"` for the same time (sessions included — a
   natural roll to the next window is not a move). A gauge missing from a round keeps its last
   reading, so a failed fetch is skipped rather than compared. The `reset_react` setting
   (default on, "Alerts" column — the settings window's right-column Alerts tab) turns all of this
   off; the session jump does not depend on it. A reset line holding a `"sub_hi"` run is still a
   reset line — every font decision goes through `summary_sub_line()` / `SUMMARY_SUB_KINDS`.

4. **The leftover wave (TOK-93) uses server values only.** `leftover_tick()`, called by both
   refresh paths after the session jump, looks at the visible weekly-window gauges (Claude's
   weekly and per-model rows, `codex_weekly`, Gemini rows whose bucket window is weekly — never
   a session window) and, when a reset is at most `leftover_hours` (default 6) away while the
   usage is at most `leftover_pct` (default 50), waves once per reset cycle (a reset time that
   moves by less than `LEFTOVER_SAME_CYCLE_SEC` is the same cycle) and keeps that gauge's
   countdown in `"sub_hi"` until the reset passes or the usage goes above the threshold. It
   writes no new number. The wave is the same `waving` animation as the mouse greeting; only
   the highlighted countdown tells them apart, and it only starts when no other animation is
   playing. Settings: `leftover_alert`, `leftover_hours` (0 < h ≤ 168), `leftover_pct`
   (0–100) in the "Alerts" column (the settings window's right-column Alerts tab); a bad value rejects the whole save with
   `s_err_leftover`.

**The token-burn speech bubble (TOK-118) replaced the weekly pace word (TOK-94).** Nothing about it is
written on the pill. Per provider, `burn_tick()` keeps hourly cost-weighted totals from the same parsers
(`parse_usage_entries`, `parse_codex_entries`) and, for Gemini, the rises of the agy `/usage` percentages it
already reads (`GeminiBurnTracker` — Antigravity's local records hold no readable token counts). The totals live in
`~/.claude_pet/usage_hours.json` (`burn_history_path()`), 28 days (`BURN_HISTORY_DAYS`), hour → number only —
no body, path, session ID or project name — written atomically; the first launch backfills from the logs. "Usual"
is the **median** of the active hours, never the mean (`burn_usual()`), excluding the last 24 h, and nothing is
decided with fewer than `BURN_MIN_ACTIVE_HOURS` (24). "Fast" is the last hour ≥ `usage_bubble_mult` (default
2.0) × usual and ≥ `BURN_FLOOR`; then the pet waves and the pill's place shows one bubble line
("Claude Code 토큰 소비가 평소보다 빨라요") for `BUBBLE_SHOW_SEC`, closed by a click; once per provider per
`BURN_COOLDOWN_SEC` (3 h), surviving a restart (`spoke` in the same file). The 5-minute spike alert is unchanged.
The worker reaches it only through the app's `state["usage_burn"]` hook (`burn_refresh_step()`), so a windowless
test's hand-made state reads and writes nothing. Settings: `usage_bubble` (default on — the old `weekly_pace`
key is neither read nor deleted) and `usage_bubble_mult` (1 < m ≤ 10, else `s_err_bubble`), Alerts tab.
`tests/test_usage_bubble.py` holds it.

**The event speech bubble (TOK-176) asks until it is taken, and the app still reaches nothing.** During the
Christmas event — `EVENT_SANTA_START` ≤ now < `EVENT_SANTA_END`, the same two instants as the event service
(2026-12-25 00:00 to before 2027-01-02 00:00, Korea time), read from this computer's clock only —
`event_bubble_step()` puts one bubble line on the pill ("산타 펫 받으러 가기", `bubble_show(..., kind="event")`)
`EVENT_BUBBLE_FIRST_SEC` (20 s) after launch and again every `EVENT_BUBBLE_EVERY_SEC` (4 h) until it is pressed. It
stays `EVENT_BUBBLE_SHOW_SEC` (12 s), longer while the mouse is over the pet, and waits for any other bubble. A click
calls `event_bubble_go()`, which hands `event_santa_url()` to the port's opener (`/usr/bin/open` on macOS,
`os.startfile` on Windows): the browser opens the event page with `?from=app`, where one button gives the pet
without the Token Pet download step. "Taken" is that click, or one of the two event pets already being in
`~/.claude_pet/pets/` (`event_santa_have()`: a pet folder named like an entry of `EVENT_SANTA_PETS` —
`santa-pet-1`, `santa-pet-2`, the folder names inside the two gift ZIPs — or any pet whose `pet.json` id is one)
— after either the bubble does not come back. Two timestamps in the config file keep this across restarts
(`santa2026_shown`, `santa2026_done`), each written through `merge_config_updates()` with only its own key;
neither is a settings-window key. The right-click menu carries the same item (`menu_santa`) during the event until
both pets are in, also after a click — the way back for someone who missed the bubble or the download, or who wants
the other pet. The event functions call no network, subprocess or file-opening API themselves (checked by AST), and the address
carries only where it was pressed (`utm_medium=bubble|menu`). `tests/test_event_bubble.py` holds it. Once the event
is over this is dead code: remove the section, the two `TR` keys, the hooks on both ports, the Windows CI step and
the test in one change (the two config keys may stay in people's files — nothing else reads them).

**API mode is per provider.** `provider_spiking()` returns False for Claude when `mode ==
"api"` and for Codex when `codex_mode == "api"`, so paths 1 and 2 go quiet for that
provider only. Path 3 is unaffected.

The practical consequence: a parsing, weighting or learning regression shows up as an
alarmed, tinted pet, or as an alert that never comes — never as wrong numbers on the pill,
whose values are server-derived and drawn emerald.

---

## Danger zone

Two things make changes to spike detection and to the settings panel higher-risk than they
look.

**1. The learned limits are only meaningful relative to the parser that produced them.**
There are no limit constants any more. The old `session_limit` / `weekly_limit` /
`opus_limit` defaults (8M / 60M / 15M) were never officially published, and they are gone
together with their `CLAUDE_PET_*_LIMIT` / `CLAUDE_PET_MODEL` environment variables; the code
reads none of them. Each lane's limit is `weighted log total ÷ server %` for the same window
(`learn_server_limits()`, see [Learned limits](#learned-limits)). That makes the limit, and
with it the spike floor, a function of everything the JSONL invariants and the cost weights
govern:

- Any change to parsing, deduplication, weighting or the window arithmetic moves `T`, so the
  learned limit moves with it and every alert threshold shifts. Because nothing is
  persisted, it re-learns within a refresh or two. A systematic bias, though — a parser
  that double-counts, say — is learned *into* the limit: the floor scales with it while the
  burn it is compared against may not, so a broken parser can produce alerts that look
  plausible and still be wrong. Test the parser, not the alerts.
- The learning is an inference, not a fact. It assumes the server's percentage tracks the
  same cost-weighted quantity, over the same window, that the local logs record. Where that
  is false, the learned limit is too small or too large and alerts come early or late:
  usage from another machine that these logs never saw, a server window that does not start
  at `R − W`, a Codex window length the server did not report. The `p ≥ 5` and `T > 0`
  gates and the EMA bound the damage; they do not remove it. Do not present a learned limit
  as "your limit" anywhere in the UI.
- A provider whose server rows never carry a reset time, or never reach 5 %, never gets a
  limit and so never spikes. That is the intended failure mode — no alert beats a wrong
  alert — and it must not be "fixed" by putting a default limit back.

**2. The settings panel is a fixed-size view with hand-placed coordinates.** It is 820 × 652
(`PWID, PHT`). The left 420 holds the provider sections; the right column (440–820) is **two tabs**
(TOK-116, 연규님 결정 2026-12-17: "폭 820 유지, 알림 설정은 탭으로") — `SETTINGS_TABS`: **AI connections**
(`ai_sec`, shown first) and **Alerts** (`s_sec_alerts`), switched by an `NSSegmentedControl` on macOS
(`Handler.settingsTab_` → `show_settings_tab`) and a `QTabBar` on Windows (`SettingsDialog.show_tab`), both at
`settings_tab_bar_rect()`. The Alerts tab holds TOK-92/93/94's switches and fields and the Claude Code session
alerts (TOK-95) with the hook preview; every place in it comes from one core table, `ALERTS_TAB_LAYOUT` via
`settings_tab_rect()`, that both ports read. Switching tabs only hides widgets — Save still reads the hidden tab —
and the AI row buttons stay hidden while the Alerts tab shows. `tests/test_settings_tabs.py` measures every
Alerts-tab text in four languages with the real widgets (AppKit in the macOS job, Qt on real Windows) against
its width; Spanish needed `SETTINGS_TAB_W` = 372. The AI column (see [Installing and signing in](#installing-and-signing-in-to-the-three-clis-from-the-app))
sits beside rather than below because the height budget is spent. The left column has two
provider sections of the same shape — `s_sec_claude` and `s_sec_codex`, each with
`s_show_in_pill` (`show_claude` / `show_codex`), a data-source popup (`mode` /
`codex_mode`), gauge checkboxes (`claude_gauges` over `CLAUDE_GAUGES` in a 2 × 2 grid,
`codex_gauges` over `CODEX_GAUGES`), the Admin key (`admin_key` / `openai_admin_key`) and
the monthly budget (`api_budget` / `codex_budget`) — then a Gemini section with the show
toggle and its gauges only (`show_gemini`, `gemini_gauges`). Spike sensitivity and the
greeting come next, then Save and the version label. The Windows `SettingsDialog` copies the
same coordinates (Qt flips y), the same keys and the same `PWID, PHT`.

**The content height is 652 and must stay ≤ 656.** The minimum supported screen is
1366×768, which leaves roughly 673 points once the menu bar and Dock are removed. An
earlier version reserved space for hidden fields and reached 732, pushing Save and the
title bar off a 768-tall screen. Every widget is placed by hand, so adding a row means
recomputing every widget below it. The width, 820, fits the same 1366-wide screen. The AI
connections rows sit `AI_ROW_PITCH` apart, and their hint text is wrapped by whole words —
a line-break strategy on macOS, `SettingsDialog._wrap_words()` on Windows — because both
toolkits otherwise break Korean in the middle of a word. The rows are not saved settings: they are redrawn once a second from
`ai_connect_row()` while the panel is open, and Save neither reads nor writes them.

The following are gone, with their TR keys: the calibration fields, the absolute-limit
fields, the advanced-limits window (`open_advanced_limits()` and Windows
`AdvancedLimitsDialog`), the weekly reset weekday and hour, and the model-keyword field.
**The old keys are neither read nor deleted.** `session_limit`, `weekly_limit`,
`opus_limit`, `model_keyword`, `weekly_reset_day` and `weekly_reset_hour` are not in
`SETTINGS_OWNED_KEYS` or `_RUNTIME_CONFIG_KEYS`. So `apply_config()` never loads them, and
`merge_config_updates()` leaves them on disk untouched — a user's file is not rewritten
behind their back.

**The save is still one transaction.** It runs `plan_settings_save(base_cfg, form)` →
`apply_settings_plan()` → `merge_config_updates()`, and it reads no logs (there is nothing
to back-solve). A budget that is not a non-negative number rejects the *whole* save, with
`s_err_budget` for Claude and `s_err_codex_budget` for Codex. Gauge lists are normalised to
the allowed names in canonical order. An empty list is valid and means that provider is
hidden (`provider_shown()`). Hiding both providers is allowed, and the pill then reads
`no_providers`.

Teardown has one path: `close_main_panel()`. Save and the X both route there, through
`Handler.windowWillClose_` on macOS and `SettingsDialog.closeEvent` on Windows. The panel
sets `setReleasedWhenClosed_(False)` so that `ui`'s explicit references never point at an
object Cocoa freed on close. It sets `setHidesOnDeactivate_(False)` because an
`LSUIElement` app has no Dock icon to bring a vanished panel back.

---

## Privacy

The app reads users' Claude Code transcripts and, for Codex users, the Codex CLI's session
logs (`codex_sessions_root()` — `$CODEX_HOME/sessions` or `~/.codex/sessions`), both
locally and only for spike detection. It must never expose their contents. The Codex
parser takes numbers only: timestamps and the token counts of `token_count` events. It
also reads Codex's `auth.json` for the usage token, read only and never written.

**[NEVER] print, log, or write out message bodies, project paths, or session IDs** — not
to stdout, not to the debug log (`~/claudepet_debug.log`, enabled by
`CLAUDE_PET_DEBUG=1`), not into an error message, not into a crash report, not into a
test fixture derived from real data. There is no authorization path for this and no
debugging need that justifies it; log counts and shapes instead.

The only things that may leave either parser are the aggregates it is built to produce:
timestamps, weighted totals, and the lowercased model string (the constant `"codex"` for
Codex). `parse_codex_entries()`'s debug line carries file, row and skip counts only. Note that log **file
paths encode project directory names**, so a path is identifying information — an
exception message that interpolates a path is a leak. When debugging, log counts and
shapes ("42 rows, 3 files"), never contents.

---

## Release procedure

> **A release is: the version bump merged to `main` → `main`'s CI green → CI tags it →
> `release.yml` to the end.**
>
> Since TOK-60 nothing after the tag is done by a person or an agent, and since TOK-64
> the tag is not either. The process rule is [AGENTS.md §6](AGENTS.md#6-release-gate);
> this section is what the steps are in this repository.
>
> - **Steps 1–3 are the release** — the bump, the notes, the release commit, the pull
>   request to `main` and its merge. Gated like any merge. **Merging a commit that raises
>   `APP_VERSION` is the release decision**; nothing after it asks anyone.
> - **Step 4 is `.github/workflows/auto-tag.yml`**: when `main`'s CI is green for that
>   commit it creates the tag and starts the release. **[NEVER] create or push a
>   `vX.Y.Z` tag by hand.**
> - **Step 5 is `.github/workflows/release.yml`**: gate → build → sign → notarize →
>   draft → verify → publish. **[NEVER] do any of step 5 by hand** — not `release.sh
>   sign` / `notarize` / `universal` / `dmg` / `publish`, not `gh release`, not an upload
>   of a Windows build. If the workflow is wrong, fix the workflow.
>
> No one re-runs the suite after CI, cross-checks artifacts by hand, writes a gate /
> operator / coordinator record, or collects a sign-off. If a check is missing, it is
> added to CI.
>
> **Raise `APP_VERSION` only when the work you were given is a release.** That is the
> whole authorization question, and it is settled before the bump, not after the merge.
> A staged changelog entry is not it: a written section for an unreleased version only
> means the notes were drafted during implementation.

**Version numbers are `major.minor.fix`, three parts, since v1.2.0** (user, 2026-11-18:
"버전 관리는 이제 major, minor, fix/build 이렇게 가자"):

- **major** — compatibility breaks: the app's name or bundle ID, the settings format, a
  dropped OS version, the update path.
- **minor** — a new feature the user can see.
- **fix/build** — fixes, security, rebuilds, wording.

Raising a part resets every part below it to 0. A release carrying both a feature and fixes
is a minor. macOS and Windows carry the same number (`windows/build_win.py` reads
`APP_VERSION`), and the tag is `vX.Y.Z`.

**Version and changelog can be out of step, and that is meaningful.** `RELEASE_NOTES.md`
may already contain a section for a version that `APP_VERSION` has not yet reached. That
is the expected state after an implementation phase and before an authorized release: the
notes are written as part of the work, the bump is not. **Do not "fix" the mismatch by
bumping `APP_VERSION`** — the bump *is* the release (CI tags and publishes it once it is
green on `main`), and the mismatch is the signal that no release has been asked for
yet. To see where things stand, read `APP_VERSION` in `claude_pet.py`, the newest heading
in `RELEASE_NOTES.md`, and `git tag --sort=-v:refname | head -1`.

1. **Bump `APP_VERSION`** in `claude_pet.py`. It must match `CFBundleShortVersionString`.
   The in-app updater compares this against the latest GitHub release tag of
   `GITHUB_REPO` (`BrilliantTiger/token-pet`), so a mismatch either suppresses a real update or
   offers a phantom one. This is the commit that makes a change a *release commit* under
   [AGENTS.md §6](AGENTS.md#the-version-bump-is-the-release).
   The repository moved from `uygnoey/claude-pet` to the `BrilliantTiger` organization on
   2026-10-11, and was renamed from `claude-pet` to `token-pet` on 2026-11-12. Both old addresses
   301-redirect, so copies built with an old constant still reach it — but the constant itself
   names the current repository and does not lean on that redirect.
2. **Add a section to the top of the changelog in `RELEASE_NOTES.md`**, in Korean.
   `release.sh` uses this file as the release body — which is why it is a maintained file
   rather than generated from git history.

   **v0.21부터는 아래 형식을 따른다 — 짧고, 사용자 관점이고, 확인 가능한 수치만 쓴다.**
   v0.20의 길고 중첩된 불릿은 핵심 변경과 사용자 조치를 한눈에 찾기 어렵게 만들었다.
   그래서 형식을 다음처럼 고정한다:

   - **최상위 불릿은 정확히 3개이고, 중첩 불릿은 쓰지 않는다.** 하위 불릿이 필요해 보이면
     그것은 사실 두 개의 불릿이거나, 릴리즈 노트가 아니라 문서에 들어갈 내용이다.
   - **본문 전체가 450 글자 이하**(공백을 하나로 정규화한 기준), 불릿마다 1~2 문장.
   - **사용자가 할 행동과 그 결과를 쓴다.** 사용자가 해야 할 일이 없으면 없다고 적고,
     내부에서 어떻게 구현했는지는 서술하지 않는다.
   - **수치는 릴리즈 커밋 시점의 트리에서 감사할 수 있거나, AGENTS.md §5 기록으로 근거가
     남아 있을 때만 쓴다.** 둘 다 아니면 그 수치는 빼고, 크기나 빈도를 뭉뚱그린 표현으로
     바꿔 적지 않는다 — AGENTS.md 는 릴리즈 노트에 그런 정량 표현을 금지한다.
   - **넣지 않는 것: 해시, 내부 식별자, 소스 경로와 줄 번호, 테스트 이름·개수·매트릭스.**
     사용자가 행동으로 옮길 수도, 스스로 확인할 수도 없는 것들이다.
   - 이 형식은 아직 게시되지 않은 맨 위 섹션에만 적용된다. 이미 published 된 섹션은
     한 글자도 건드리지 않는다.

   **[ASK] Do not rewrite or drop a *published* entry.** Once an entry has gone out, this
   file is the only record of what those users received, and editing it rewrites history
   people have already acted on. No agent may do this on its own initiative; the user can
   ask for a correction to a published entry (a typo, a wrong fact), and that is
   legitimate — which is why this is [ASK] and not [NEVER].

   **An entry is published when the tag exists and the GitHub release exists with that
   entry as its body** — not when `APP_VERSION` is bumped. The bump is a local edit that
   reaches no user, and it can be reverted or abandoned; publication is the irreversible
   step. Freezing at the bump would permanently lock an entry for a release that was
   started and then abandoned, with no un-ship path, and it would contradict this rule's
   own rationale, which is about what users received.

   **The operational test is the tag and the published releases, not the constant:**

   ```sh
   git tag --sort=-v:refname | head -1   # newest tag — NOT `git tag | tail -1`,
                                         # which sorts lexically and answers v0.9
   gh release list --limit 5          # what actually exists publicly
   ```

   These are authoritative because they describe the outside world. `APP_VERSION` only
   describes this checkout — it may be ahead of what shipped (a staged bump) or behind it.

   **While an entry is unpublished it is staged, and correcting it is ordinary work** —
   not rewriting history — **whatever `APP_VERSION` reads locally**. Fix errors in it
   freely, and prefer editing the wrong sentence over appending a correction beside it,
   since a reader meets the wrong sentence first.

   **[ASK] When you are genuinely unsure whether an entry has been published, treat it as
   published.** The looser trigger is not a loophole: the cost of wrongly treating a
   staged entry as frozen is that you ask before fixing a typo, while the cost of wrongly
   treating a published entry as staged is silently rewriting what users were told. Those
   are not comparable, so the tie goes to frozen.

   **Staging the release commit.** Steps 1 and 2 are edits; one commit carries them, plus
   whatever else the release changed. **Never stage by sweeping. Name every path, then
   read back what you staged:**

   ```sh
   git add <every path this release changed>
   git diff --cached --name-only   # must list exactly those paths, and nothing else
   ```

   Derive that path list from `git status --porcelain` for the release in hand, not from
   this document — **the set differs per release.** For v0.19 that set is five paths,
   which is the shape to expect from a change that reaches the estimator:

   ```sh
   git add claude_pet.py RELEASE_NOTES.md AGENTS.md CLAUDE.md tests/test_log_estimate.py
   ```

   — the bump, the new notes section, both process documents, and the estimator tests. A
   release that touches only code stages fewer, and staging an unchanged file because it
   appears on this line is its own error. The read-back is not ceremony: it is the only
   step that catches a path you did not intend, and it belongs before the commit, not
   after.

   **[NEVER] `git add -A`, or `git add .`, for this commit.** The three paths under
   [User-owned files](#user-owned-files) are untracked and **not** gitignored —
   `git check-ignore diag.py release/ClaudePet.iconset release/icon_1024.png` names none
   of them and exits 1 — so either command sweeps all three into the release commit.
   Committing them is precisely the act that section places behind **[ASK]**: reachable
   only with the user's own per-file authorization, which a sweep by construction does not
   have. The ban here is on the indiscriminate command, in the same shape as bare
   `./release.sh`: forbidden outright, while the individual actions it would bundle stay
   reachable through their own gates.

   The commit carries both `Developer:` / `Verifier:` trailers, filled in per
   [AGENTS.md §7](AGENTS.md#7-commit-trailers) — including for a documentation-only
   commit. Follow what is written there; do not invent a variant.

   **[NEVER] make this commit with `release.sh`.** `bump_version()` runs
   `git add claude_pet.py` and nothing else before its `git commit`, so the notes, both
   documents, and the tests would silently be left out of the release commit — and it
   continues into `git tag` and `git push && git push --tags` before you could look. Its
   only caller is `ship`, which is already **[NEVER]** above; there is no subcommand that
   reaches `bump_version` alone. Stage and commit by hand.
3. **Merge the release commit to `main` and let `main`'s CI finish green.** The release
   commit goes through the same path as every change — branch CI, the pull request's CI,
   then the push run on `main` (`tests.yml`: both suites, both built bundles, both
   real-machine jobs). The gate in step 5 reads **that push run on `main`, for the exact
   commit that is tagged** — a green pull-request run is not it.

4. **CI creates the tag.** Nobody pushes one. When the `tests.yml` push run on `main`
   finishes, `.github/workflows/auto-tag.yml` runs `ci/release_ci.py auto-tag` for that
   commit, and it creates `vX.Y.Z` there and starts `release.yml` on it only when all of
   these hold:

   - that commit's `tests.yml` push run on `main` is complete and successful, every job
     in it `success`, both real-machine jobs among them;
   - the commit's `APP_VERSION` is **greater than** the latest published release
     (compared as numbers; drafts and pre-releases do not count);
   - the tag `v` + `APP_VERSION` does not exist yet.

   | The merge | What `auto-tag.yml` does |
   | --- | --- |
   | does not raise `APP_VERSION` (almost every merge) | nothing — ends green |
   | lowers it | nothing — ends green |
   | raises it to a version whose tag already exists | nothing — a tag is never moved or republished |
   | `main`'s CI is not green | nothing — the job does not start, and the decision re-checks |
   | raises it, but `RELEASE_NOTES.md` has no section for it, or it is not `X.Y.Z` | **fails**, without tagging |
   | raises it, green, notes present | tags the commit and starts `release.yml` |

   **So the merge in step 3 is what makes the release real.** `release.yml` publishes,
   and `check_github_update()` polls the repo's latest release tag every hour (never at launch —
   the first check comes one interval after start), so **every installed copy of the
   app** then starts offering the update. That cannot be recalled from anyone who has
   already fetched it — deleting the tag afterwards does not un-ship it. Do not merge a
   version bump you were not asked to release.

   **[NEVER] create or push a version tag by hand** (`git tag` + `git push`, `git push
   --tags`, the API). A hand-pushed tag still has to pass `release.yml`'s `gate`, so it
   cannot publish an unverified commit — but it is a step beside CI, and a tag on the
   wrong commit blocks the right one, because an existing tag is never moved.

   The tag is created with the workflow's `GITHUB_TOKEN`, and a tag created that way
   raises no `push` event — which is why `auto-tag.yml` starts `release.yml` itself, by
   `workflow_dispatch` on the tag. If that start fails, it deletes the tag it just made,
   so re-running the job begins from a clean state. A fork's pull request cannot reach
   any of this: the workflow file always comes from `main`, and its job runs only for
   this repository's own successful `push` run on `main`.

5. **`release.yml` does the rest.** It runs on `workflow_dispatch` — which is how
   `auto-tag.yml` starts it, on the tag — and on a pushed `v*.*.*` tag, and never on
   `pull_request`. Four jobs:

   | Job | Runs on | What it does |
   | --- | --- | --- |
   | `gate` | GitHub-hosted | `ci/release_ci.py gate`. Decides the mode — **publish** only for a run on a tag ref of the exact form `vX.Y.Z` (started by `auto-tag.yml`, or a pushed tag), **dry run** for everything else, a manual run on a branch included. For a publish it requires: tag == `v` + `APP_VERSION`; that version's section in `RELEASE_NOTES.md`; the tagged commit on `origin/main`; and that commit's `tests.yml` push run on `main` complete, successful, every job `success`, both real-machine jobs among them. Otherwise the run ends here and nothing is signed. |
   | `mac` | `token-pet-mac-1` | `./release.sh build`, `sign`, `notarize`, `universal`, `dmg` — one step each, so a failure stops the job at that step and shows which. Then `ci/release_mac_gate.zsh`: the upload-name check and `verify_upload_artifact` on each of the four files, and the release body (`gen_release_notes`). Then `ci/release_mac_hardening_check.py` asks the two signed zips themselves: the signature carries `entitlements.plist` and nothing else, the hardened runtime is on, the app ignores `DYLD_*` variables, and it still starts that way. |
   | `win` | `token-pet-win-1` | `windows\build_win.py` in a fresh venv: PyInstaller build, version marker, layout check, zip, Inno Setup installer, `verify_win_artifact` gate. Unsigned, as before (`CLAUDE_PET_WIN_SIGN` is not set). |
   | `publish` | GitHub-hosted | `ci/release_ci.py publish`. Creates a **draft** release with the six assets, compares each uploaded asset's size and SHA-256 with what the runners built (the sums travel as job outputs, apart from the files), and only then makes it public and latest. A dry run stops before that and deletes the draft. Any failure deletes the draft. |

   **The credentials never leave the Mac.** Signing uses the
   `Developer ID Application: Yeongyu Yang (RXGNVSLYF5)` identity with `entitlements.plist`
   and notarization the stored `claudepet-notary` profile, both from that Mac's login
   keychain, read by `codesign` and `notarytool` themselves. The workflow uses no
   repository secret; its only token is `GITHUB_TOKEN`, with write permission in `publish`
   alone. **[NEVER] move the certificate, its key or the notarization credentials into
   repository or organization secrets, or print them.**

   **What the `mac` job's artifact check holds** (`verify_upload_artifact` and the
   `assets` check, both `release.sh`'s own, delegating to `verify_release_artifact.py`):

   - **The names match the updater's own `UPDATE_ASSET_NAMES` table**, and all four files
     exist. A release without the universal zip leaves Intel users with nothing to
     download, and a name that drifts from the updater's table makes every installed copy
     retry forever without signalling anyone.
   - **Each file is opened as a file**, not as the build directory it came from — the
     archive is scanned for unsafe members *before* extraction, must contain exactly one
     top-level `ClaudePet.app` and no other `.app` anywhere inside, and the bundle inside
     is then checked for pet payload, code identity, version, architecture, signature,
     notarization and staple.
   - **The architecture requirement comes from the artifact's filename, never from this
     machine.** `-universal` means `arm64,x86_64`, the plain name means `arm64`, and an
     artifact whose name settles neither is refused rather than measured against
     `uname -m`.

   **A published release is never overwritten.** `publish` refuses when a public release
   already exists for the tag; only a leftover *draft* from a failed attempt is replaced.
   A fix after publication is a new version, with its own tag.

   **When the workflow fails**, read the failed step, fix the cause, and run it again —
   re-run the failed jobs of that run when the cause was outside the code (a notarization
   outage, a runner that was offline), or merge the fix to `main` when it was not — with the next
   version number, because an existing tag is never moved and `auto-tag.yml` tags only a
   version that has no tag yet. Do not finish the remaining steps by hand, and do not
   delete or re-push a tag to get there.

   **Dry run — a CI test, not a release step.** `gh workflow run release.yml --ref
   <branch>` runs every job on that branch — the real signing and notarization included —
   uploads to a draft named `dry-run-<run id>`, verifies it, and deletes it. Nothing is
   published and no tag is created; there is no input that turns a manual run into a
   publication, and a run that is not on a `vX.Y.Z` tag cannot publish. Use it when the
   release workflow itself changed. It needs nobody's authorization.

   **`release.sh`'s subcommands, by who may run them:**

   ```sh
   ./release.sh build        # OK for an agent: py2app build only, unsigned, current arch
   ./release.sh sign         # release.yml only — [NEVER] by hand
   ./release.sh notarize     # release.yml only — [NEVER] by hand
   ./release.sh universal    # release.yml only — [NEVER] by hand
   ./release.sh dmg          # release.yml only — [NEVER] by hand
   ./release.sh publish      # [NEVER] — creates a public release at once, without the
                             #           Windows assets and without a draft. Not used.
   ./release.sh all          # [NEVER]
   ./release.sh ship [ver]   # [NEVER] — pushes a commit and tag BEFORE building anything
   ./release.sh              # [NEVER] — bare form. Prints usage and exits 1 now; it
                             #           used to default to `all`. Do not restore that.
   ```

   `ship` deserves singling out: `bump_version()` ends with `git push && git push --tags`
   and it is the **first** call in the chain, so `ship` puts the commit and tag on GitHub
   before a single line has been compiled — and since TOK-60 a pushed `vX.Y.Z` tag starts
   the release workflow. `release.sh`'s own comments still describe the earlier
   hand-run procedure and its `[ASK-OP]` tag; read them as history. The script is the
   authority on what each function does, so check its `case` statement before assuming
   anything about an undocumented subcommand.

   **Both release builds need the `universal2` Python** from python.org (pyenv's Python
   is single-architecture, and its deployment target is that Mac's macOS). `release.sh`
   checks the universal one with `lipo -archs`, and both builds' deployment target against
   12.0, and refuses otherwise. What else the two runners must have is listed in
   `ci/SELF_HOSTED_RUNNERS.md`.
