#!/bin/bash
# ACTIONS_RUNNER_HOOK_JOB_COMPLETED — 잡이 끝날 때마다 돈다.
# 잡이 작업 폴더에 남긴 파일이 있으면 그 잡을 실패시킨다(BrilliantTiger 조직 러너 공통 규칙, 2026-12-22).
#   남긴 파일 = git 이 추적하지 않는 것 전부(.gitignore 에 걸린 것 포함: __pycache__, node_modules, 빌드 결과물 …).
#              작업 폴더가 저장소가 아니면 그 안의 전부.
# 통과하려면 워크플로의 마지막 단계에서 스스로 지운다:
#       - name: Remove what this job left behind
#         if: always()
#         run: git clean -ffdx
# 남은 것이 있으면 목록을 찍고, 러너를 위해 지운 다음, 1 로 끝난다.
W="$GITHUB_WORKSPACE"
left=""
case "$W" in
  */_work/*)
    if [ -d "$W" ]; then
      if [ -e "$W/.git" ]; then
        if ! left="$(git -c safe.directory='*' -c core.quotepath=off -C "$W" ls-files --others --directory --no-empty-directory 2>/dev/null)"; then
          echo "leftover check: git could not read $W (checkout did not finish?) — not judged"
          left=""
        fi
      else
        left="$(ls -A "$W" 2>/dev/null)"
      fi
      find "$W" -mindepth 1 -delete 2>/dev/null
      stuck="$(ls -A "$W" 2>/dev/null)"
    fi
    ;;
esac
case "$RUNNER_TEMP" in */_work/_temp) [ -d "$RUNNER_TEMP" ] && find "$RUNNER_TEMP" -mindepth 1 -delete 2>/dev/null ;; esac
R="$(cd "$(dirname "$0")" && pwd)"
[ -d "$R/_diag" ] && find "$R/_diag" -type f -mtime +7 -delete 2>/dev/null
case "$RUNNER_NAME" in moshim-nas-*) docker volume prune -f >/dev/null 2>&1 || true ;; esac

if [ -n "$left" ]; then
  n="$(printf '%s\n' "$left" | wc -l | tr -d ' ')"
  echo "::error title=Job left files behind::$n path(s) were left in the workspace. Delete them in the job's last step (if: always() → git clean -ffdx)."
  echo "Left behind in $W:"
  printf '%s\n' "$left" | head -200 | sed 's/^/  /'
  [ "$n" -gt 200 ] && echo "  … and $((n-200)) more"
  exit 1
fi
if [ -n "$stuck" ]; then
  echo "::error title=Workspace could not be emptied::the runner could not delete: $(printf '%s ' $stuck | cut -c1-300)"
  exit 1
fi
exit 0
