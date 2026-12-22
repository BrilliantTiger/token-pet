#!/bin/bash
# 빌드된 ClaudePet.app 안의 파이썬과 claude_pet.py 로 스크립트 하나를 돌린다(TOK-127) — 소스가 아니라 산출물을 확인할 때.
# 쓰는 법: ci/run_in_app.sh <ClaudePet.app> <스크립트.py>
set -euo pipefail
res="$(cd "$1/Contents/Resources" && pwd -P)"
ver="$(basename "$(ls -d "$res"/lib/python3.*)")"
export TP_E2E_BUNDLE="$res" PYTHONHOME="$res" PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="$res:$res/lib/${ver/./}.zip:$res/lib/$ver:$res/lib/$ver/lib-dynload:$res/lib/$ver/site-packages"
exec "$res/../MacOS/python" "$2"
