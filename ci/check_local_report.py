#!/usr/bin/env python3
"""로컬 CI 결과서 검사(TOK-185). 워크플로의 첫 잡 local-report 가 PR 머리 커밋에서 돌린다.

CI 순서: 로컬에서 ci/local_ci 를 돌려 통과한 결과서(ci/LOCAL_CI_REPORT.md)를 PR 에 같이 올린다 → GitHub CI 가 이 검사부터 돈다.

실패하는 경우
- 결과서가 없다 · 머리(형식 판 · 필수 키)가 없거나 틀리다.
- 코드 지문이 PR 머리와 다르다(결과서를 만든 뒤 코드가 바뀌었다).
- 전체 결과가 통과가 아니다.
- 필수 단계가 결과서에 없거나, 통과가 아니다(건너뜀 포함).
- 워크플로의 단계가 단계 목록(ci/local_ci_steps.json)에 없다 — 로컬에서 돌지 않는 검사가 생긴 것이다.

코드 지문 = "git ls-tree -r HEAD" 에서 ci/LOCAL_CI_REPORT.md 줄을 뺀 것의 sha256. 결과서를 커밋해도 바뀌지 않는다.

    python3 ci/check_local_report.py              # 이 저장소의 HEAD 를 본다
    python3 ci/check_local_report.py --self-test  # 일부러 틀린 결과서를 만들어 경우마다 실패하는지 본다

ci/local_ci 가 이 파일의 함수(단계 목록 · 워크플로 읽기 · 지문 · 결과서 쓰기)를 그대로 쓴다. 표준 라이브러리만 쓴다.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

FORMAT = "1"
REPORT = "ci/LOCAL_CI_REPORT.md"
STEPS = "ci/local_ci_steps.json"
WORKFLOWS = ".github/workflows"
HEADER_KEYS = ("format", "repo", "branch", "commit", "fingerprint", "runner", "machine", "started", "finished", "result")
PASS, FAIL, SKIP, ALLOWED = "통과", "실패", "건너뜀", "실패(허용)"
REPORT_JOB = "local-report"
FIX = "ci/local_ci 를 다시 돌리고 " + REPORT + " 를 커밋해 주세요"
COLUMNS = ("워크플로", "잡", "단계", "필수", "결과", "걸린 시간", "테스트 수", "건너뜀 사유")
TICK = chr(96)
FENCE = TICK * 3
HEADER_OPEN = FENCE + "local-ci-report"


def git(root, *args):
    return subprocess.run(["git", "-C", root, *args], check=True, capture_output=True).stdout


def fingerprint(root, rev="HEAD"):
    out = git(root, "-c", "core.quotePath=true", "ls-tree", "-r", rev)
    lines = [line for line in out.split(b"\n") if line and not line.endswith(b"\t" + REPORT.encode())]
    return "sha256:" + hashlib.sha256(b"\n".join(lines) + b"\n").hexdigest()


# ── 워크플로 읽기 ────────────────────────────────────────────────────────────────────────────────
# 이 저장소의 워크플로가 쓰는 만큼의 YAML 만 읽는다: 들여쓴 키 · 한 줄 값 · "|" 와 ">" 블록 · steps 목록.
def _indent(line):
    return len(line) - len(line.lstrip(" "))


def _entries(lines, indent):
    """그 들여쓰기의 키들: (키, 같은 줄의 값, 아래 줄들)."""
    out, i = [], 0
    while i < len(lines):
        line = lines[i]
        found = None
        if line.strip() and not line.lstrip().startswith("#") and _indent(line) == indent:
            found = re.match(r'^("[^"]*"|\'[^\']*\'|[^\s:#][^:#]*?)\s*:(\s.*)?$', line[indent:])
        if not found:
            i += 1
            continue
        j = i + 1
        while j < len(lines) and (not lines[j].strip() or _indent(lines[j]) > indent):
            j += 1
        out.append((found.group(1).strip("\"'"), (found.group(2) or "").strip(), lines[i + 1:j]))
        i = j
    return out


def _scalar(text):
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] == "'":
        return text[1:-1].replace("''", "'")
    if len(text) >= 2 and text[0] == text[-1] == '"':
        return text[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return re.sub(r"\s+#.*$", "", text)


def _value(inline, body):
    block = re.match(r"^([|>])([+-]?)\s*(#.*)?$", inline)
    if block:
        rows = list(body)
        while rows and not rows[-1].strip():
            rows.pop()
        cut = min((_indent(row) for row in rows if row.strip()), default=0)
        rows = [row[cut:] if row.strip() else "" for row in rows]
        if block.group(1) == "|":
            return "\n".join(rows) + ("" if block.group(2) == "-" else "\n")
        folded, previous_blank = "", True
        for row in rows:
            if not row:
                folded += "\n"
                previous_blank = True
                continue
            folded += ("" if previous_blank else " ") + row
            previous_blank = False
        return folded + ("" if block.group(2) == "-" else "\n")
    if inline and not inline.startswith("#"):
        more = [row.strip() for row in body if row.strip() and not row.strip().startswith("#")]
        if more and not inline.startswith(("[", "{", "'", '"')):
            return _scalar(inline) + " " + " ".join(more)
        return _scalar(inline)
    return None


def _map(body):
    rows = [row for row in body if row.strip() and not row.lstrip().startswith("#")]
    if not rows:
        return {}
    out = {}
    for key, inline, below in _entries(body, _indent(rows[0])):
        value = _value(inline, below)
        out[key] = "" if value is None else value
    return out


def read_workflow(text):
    """{"pull_request": bool, "env": {}, "shell": str|None, "jobs": {잡: {"runs_on", "env", "shell", "steps": [...]}}}."""
    lines = text.splitlines()
    top = {key: (inline, body) for key, inline, body in _entries(lines, 0)}
    on_inline, on_body = top.get("on", top.get("true", ("", [])))
    triggers = set(re.findall(r"[a-z_]+", on_inline.split("#")[0])) | {key for key, _, _ in _entries(on_body, 2)}
    flow = {"pull_request": "pull_request" in triggers, "env": _map(top.get("env", ("", []))[1]), "shell": None, "jobs": {}}

    def shell_of(body, indent):
        for key, _, below in _entries(body, indent):
            if key == "defaults":
                for key2, _, below2 in _entries(below, indent + 2):
                    if key2 == "run":
                        return _map(below2).get("shell")
        return None

    flow["shell"] = shell_of(lines, 0)
    for job, _, body in _entries(top.get("jobs", ("", []))[1], 2):
        keys = {key: (inline, below) for key, inline, below in _entries(body, 4)}
        steps = []
        step_lines = keys.get("steps", ("", []))[1]
        starts = [i for i, row in enumerate(step_lines) if re.match(r"^\s*- ", row)]
        level = min((_indent(step_lines[i]) for i in starts), default=0)
        starts = [i for i in starts if _indent(step_lines[i]) == level]
        for at, start in enumerate(starts):
            item = step_lines[start:starts[at + 1] if at + 1 < len(starts) else len(step_lines)]
            item = [item[0][:level] + "  " + item[0][level + 2:]] + item[1:]
            step = {}
            for key, inline, below in _entries(item, level + 2):
                step[key] = _map(below) if key in ("env", "with") else _value(inline, below)
            if step.get("run") is None:
                continue
            step["name"] = step.get("name") or step["run"].strip().splitlines()[0]
            steps.append(step)
        runs_on = keys.get("runs-on", ("", []))
        flow["jobs"][job] = {"runs_on": _value(*runs_on) or "", "env": _map(keys.get("env", ("", []))[1]),
                             "shell": shell_of(body, 4), "steps": steps}
    return flow


def read_workflows(root):
    """PR 에서 도는 워크플로들: {파일 이름: read_workflow 의 결과}."""
    folder = os.path.join(root, WORKFLOWS)
    out = {}
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if name.endswith((".yml", ".yaml")):
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                flow = read_workflow(f.read())
            if flow["pull_request"]:
                out[name] = flow
    return out


# ── 단계 목록 ────────────────────────────────────────────────────────────────────────────────────
def load_steps(root):
    with open(os.path.join(root, STEPS), encoding="utf-8") as f:
        return json.load(f)


SYSTEMS = {"Darwin": "macOS", "Windows": "Windows", "Linux": "Linux"}


def required_on(job, step, system):
    """그 OS(Darwin · Windows · Linux)의 기기에서 이 단계가 필수인가. os 가 적힌 단계는 그 OS 에서 만든 결과서에서만 필수다 —
    다른 OS 의 개발자는 그 단계를 돌릴 수 없고, 그쪽은 GitHub CI 가 본다."""
    systems = step.get("os") or job.get("os")
    return bool(step.get("required")) and (not systems or system in systems)


def listed_steps(listing, system):
    """목록의 단계들: (워크플로, 잡, 단계, 그 OS 에서 필수인가) — 로컬 준비 · 정리 단계(before · after)도 든다."""
    out = []
    for job in listing.get("jobs", []):
        for step in list(job.get("before", [])) + list(job.get("steps", [])) + list(job.get("after", [])):
            out.append((job["workflow"], job["job"], step["step"], required_on(job, step, system)))
    return out


def coverage_problems(root, listing):
    """워크플로의 run 단계와 단계 목록이 어긋난 곳."""
    flows = read_workflows(root)
    problems = []
    in_flow = {(name, job, step["name"]) for name, flow in flows.items() for job, body in flow["jobs"].items()
               if job != REPORT_JOB for step in body["steps"]}
    in_list = set()
    for job in listing.get("jobs", []):
        in_list |= {(job["workflow"], job["job"], step["step"]) for step in job.get("steps", [])}
    not_checks = {(item["workflow"], item["job"], item["step"]) for item in listing.get("not_checks", [])}
    for name, job, step in sorted(in_flow - in_list - not_checks):
        problems.append(f"{WORKFLOWS}/{name} 의 {job} › {step} 단계가 {STEPS} 에 없어요 — 목록에 넣어 로컬에서도 돌게 해 주세요")
    for name, job, step in sorted((in_list | not_checks) - in_flow):
        problems.append(f"{STEPS} 의 {name} › {job} › {step} 단계가 워크플로에 없어요 — 이름이 바뀌었으면 목록도 고쳐 주세요")
    for name, job, step in sorted(in_list & not_checks):
        problems.append(f"{STEPS} 의 {name} › {job} › {step} 단계가 steps 와 not_checks 양쪽에 있어요 — 목록에서 한쪽만 남겨 주세요")
    for item in listing.get("not_checks", []):
        if not item.get("why"):
            problems.append(f"{STEPS} 의 not_checks 항목({item.get('step')})에 이유(why)가 없어요 — 목록에 이유를 적어 주세요")
    return problems


# ── 결과서 ───────────────────────────────────────────────────────────────────────────────────────
def _cell(text):
    return str(text).replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")


def _cells(row):
    parts, current, i = [], "", 0
    row = row.strip()
    while i < len(row):
        if row[i] == "\\" and i + 1 < len(row):
            current += row[i + 1]
            i += 2
            continue
        if row[i] == "|":
            parts.append(current.strip())
            current = ""
        else:
            current += row[i]
        i += 1
    return parts[1:]


def render_report(header, rows, logs=(), notes=()):
    """header: HEADER_KEYS 의 값들. rows: COLUMNS 순서의 값들. logs: (단계 이름, 가린 로그 끝 줄들)."""
    count = {result: sum(1 for row in rows if row[4] == result) for result in (PASS, FAIL, SKIP)}
    out = ["# 로컬 CI 결과서", "",
           f"{TICK}ci/local_ci{TICK} 가 쓰는 파일이에요. 손으로 고치지 않아요 — 코드를 바꿨으면 다시 돌려서 덮어쓰고 같이 커밋해요.", "",
           HEADER_OPEN]
    out += [f"{key}: {header[key]}" for key in HEADER_KEYS]
    out += [FENCE, "",
            f"전체 결과: **{header['result']}** · 단계 {len(rows)}개 중 통과 {count[PASS]} · 실패 {count[FAIL]} · 건너뜀 {count[SKIP]}", ""]
    out += [f"- {note}" for note in notes] + ([""] if notes else [])
    out += ["## 단계", "", "| " + " | ".join(COLUMNS) + " |", "|" + " --- |" * len(COLUMNS)]
    out += ["| " + " | ".join(_cell(value) for value in row) + " |" for row in rows]
    for name, tail in logs:
        out += ["", f"## 실패한 단계의 로그 끝: {name}", "", FENCE + "text"] + [line.replace(FENCE, "'''") for line in tail] + [FENCE]
    return "\n".join(out) + "\n"


def parse_report(text):
    """(머리 dict 또는 None, 단계 줄들 [{열 이름: 값}])."""
    lines = text.splitlines()
    header = None
    try:
        start = lines.index(HEADER_OPEN)
        end = lines.index(FENCE, start)
        header = {}
        for line in lines[start + 1:end]:
            key, sep, value = line.partition(":")
            if sep:
                header[key.strip()] = value.strip()
    except ValueError:
        pass
    rows = []
    try:
        at = lines.index("| " + " | ".join(COLUMNS) + " |") + 2
    except ValueError:
        at = len(lines)
    while at < len(lines) and lines[at].startswith("|"):
        cells = _cells(lines[at])
        if len(cells) == len(COLUMNS):
            rows.append(dict(zip(COLUMNS, cells)))
        at += 1
    return header, rows


def check(root, env=None):
    """(문제들, 알림들). 문제가 없으면 통과."""
    env = os.environ if env is None else env
    try:
        listing = load_steps(root)
    except (OSError, ValueError) as error:
        return [f"단계 목록({STEPS})을 읽지 못했어요({type(error).__name__}) — 목록 파일을 되살려 주세요"], []
    head_ref = env.get("LOCAL_REPORT_HEAD_REF", "")
    same_repo = env.get("LOCAL_REPORT_HEAD_REPO", "") == env.get("LOCAL_REPORT_REPO", "") != ""
    if same_repo and head_ref in listing.get("exempt_heads", []):
        return [], [f"{head_ref} 에서 올리는 승격 PR 이라 결과서를 보지 않아요 — 이 브랜치의 코드는 들어올 때 이미 검사를 거쳤어요"]
    problems = coverage_problems(root, listing)
    path = os.path.join(root, REPORT)
    if not os.path.isfile(path):
        return problems + [f"결과서({REPORT})가 없어요 — 로컬에서 ci/local_ci 를 돌려 통과시키고, 만들어진 결과서를 커밋해 주세요"], []
    with open(path, encoding="utf-8", errors="replace") as f:
        header, rows = parse_report(f.read())
    if header is None:
        return problems + [f"결과서에 머리(local-ci-report 블록)가 없어요 — {FIX}"], []
    missing = [key for key in HEADER_KEYS if not header.get(key)]
    if missing:
        problems.append(f"결과서 머리에 필수 키가 없어요({', '.join(missing)}) — {FIX}")
    if header.get("format") != FORMAT:
        problems.append(f"결과서의 형식 판이 '{header.get('format') or '없음'}' 이에요(지금은 {FORMAT}) — {FIX}")
        return problems, []
    if header.get("fingerprint") != fingerprint(root):
        problems.append(f"결과서의 코드 지문이 이 PR 의 머리 커밋과 달라요(결과서를 만든 뒤 코드가 바뀌었어요) — {FIX}")
    if header.get("result") != PASS:
        problems.append(f"결과서에 전체 결과가 '{header.get('result') or '없음'}'(으)로 적혀 있어요 — 로컬에서 실패한 것을 고친 뒤 {FIX}")
    seen = {(row["워크플로"], row["잡"], row["단계"]): row for row in rows}
    made_on = {label: system for system, label in SYSTEMS.items()}.get(header.get("machine", "").split(" ")[0])
    if made_on is None:
        problems.append(f"결과서의 기기({header.get('machine') or '없음'})가 macOS · Windows · Linux 중 무엇인지 알 수 없어요 — {FIX}")
    for name, job, step, required in listed_steps(listing, made_on):
        if not required:
            continue
        row = seen.get((name, job, step))
        if row is None:
            problems.append(f"필수 단계 {name} › {job} › {step} 이(가) 결과서에 없어요 — {FIX}")
        elif row["결과"] != PASS:
            reason = f"({row['건너뜀 사유']})" if row.get("건너뜀 사유") not in ("", "-", None) else ""
            problems.append(f"필수 단계 {name} › {job} › {step} 의 결과가 '{row['결과']}'{reason} 이에요 — 그 단계가 이 기기에서 통과하게 한 뒤 {FIX}")
    return problems, []


def run(root):
    problems, notices = check(root)
    for notice in notices:
        print(f"::notice::{notice}")
    for problem in problems:
        print(f"::error::{problem}")
    if problems:
        print(f"로컬 CI 결과서 검사: 실패 {len(problems)}건. 순서는 로컬 CI(ci/local_ci) 통과 → 결과서 커밋 → PR 이에요.")
        return 1
    if not notices:
        print("로컬 CI 결과서 검사: 통과 — 결과서가 이 커밋의 코드와 맞고, 필수 단계가 모두 통과했어요")
    return 0


# ── 자가 시험 ────────────────────────────────────────────────────────────────────────────────────
# 실패할 수 없는 검사는 검사가 아니다. 임시 저장소에 작은 워크플로 · 단계 목록 · 결과서를 만들고 경우마다 본다.
def _write(root, rel, text):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _commit(root, message):
    git(root, "add", "-A")
    git(root, "-c", "user.name=planted", "-c", "user.email=planted@example.invalid", "-c", "commit.gpgsign=false",
        "commit", "-q", "--allow-empty", "-m", message)


SAMPLE_FLOW = """name: tests
on:
  push:
    branches: [dev]
  pull_request:
jobs:
  local-report:
    if: github.event_name == 'pull_request'
    runs-on: ubuntu-latest
    steps:
      - name: local CI report
        run: python3 ci/check_local_report.py
  unit:
    needs: local-report
    runs-on: ubuntu-latest
    env:
      GREETING: hello
    steps:
      - uses: actions/checkout@v4
      - name: unit tests
        run: |
          echo "$GREETING from $PWD"
          echo "Ran 3 tests in 0.001s"
      - name: windows only
        shell: cmd
        run: ver
      - name: clean up
        if: always()
        run: git clean -ffdx
"""
SAMPLE_LIST = {
    "format": 1, "repo": "example/sample", "base": "dev", "exempt_heads": ["dev", "qa"],
    "jobs": [{"workflow": "tests.yml", "job": "unit", "steps": [
        {"step": "unit tests", "required": True},
        {"step": "windows only", "required": True, "os": ["Windows"]}]}],
    "not_checks": [{"workflow": "tests.yml", "job": "unit", "step": "clean up", "why": "정리 단계"}],
}


def _sample(root, flow=SAMPLE_FLOW):
    git(root, "init", "-q")
    _write(root, ".github/workflows/tests.yml", flow)
    _write(root, STEPS, json.dumps(SAMPLE_LIST, ensure_ascii=False, indent=2) + "\n")
    _write(root, "app.txt", "one\n")
    _commit(root, "sample")


def _sample_report(root, result=PASS, unit=PASS, reason="-", drop=None, windows=SKIP, **changes):
    header = dict(zip(HEADER_KEYS, (FORMAT, "example/sample", "tok-0-sample", git(root, "rev-parse", "HEAD").decode().strip(),
                                    fingerprint(root), "planted", "macOS 27.2 (arm64)", "2026-12-28T10:00:00+09:00",
                                    "2026-12-28T10:01:00+09:00", result)))
    header.update(changes)
    rows = [("tests.yml", "unit", "unit tests", "필수", unit, "1.0초", "3", reason),
            ("tests.yml", "unit", "windows only", "-", windows, "-", "-", "-" if windows == PASS else "Windows 에서만 도는 단계")]
    text = render_report(header, [row for row in rows if row[2] != drop])
    if header["format"] is None:
        text = text.replace("format: None\n", "")
    _write(root, REPORT, text)


def self_test():
    pr = {"LOCAL_REPORT_HEAD_REF": "tok-0-sample", "LOCAL_REPORT_HEAD_REPO": "example/sample", "LOCAL_REPORT_REPO": "example/sample"}
    results = []

    def case(label, want_fail, build, env=pr):
        with tempfile.TemporaryDirectory(prefix="local-report-") as root:
            _sample(root)
            build(root)
            problems, _ = check(root, env)
        # 실패 메시지는 무엇을 하면 되는지까지 적어야 한다.
        ok = bool(problems) == want_fail and all("주세요" in problem for problem in problems)
        print(f"{'ok  ' if ok else 'MISS'} {label}: {problems[0] if problems else '통과'}")
        results.append((label, ok))

    def passing(root):
        _sample_report(root)
        _commit(root, "report")

    def edited_after(root):
        passing(root)
        _write(root, "app.txt", "two\n")
        _commit(root, "change after the report")

    def unlisted_step(root):
        with open(os.path.join(root, ".github/workflows/tests.yml"), "a", encoding="utf-8") as f:
            f.write("      - name: new check\n        run: echo new\n")
        _commit(root, "a workflow step the list does not know")
        passing(root)

    def no_list(root):
        os.remove(os.path.join(root, STEPS))
        _commit(root, "no list")

    case("통과한 결과서(커밋해도 지문이 같다)", False, passing)
    case("결과서 없음", True, lambda root: None)
    case("결과서를 만든 뒤 코드가 바뀜(지문 다름)", True, edited_after)
    case("실패가 적힌 결과서", True, lambda root: _sample_report(root, result=FAIL, unit=FAIL))
    case("필수 단계가 건너뜀", True, lambda root: _sample_report(root, unit=SKIP, reason="docker 가 없음"))
    case("필수 단계가 결과서에 없음", True, lambda root: _sample_report(root, drop="unit tests"))
    case("Windows 에서 만든 결과서: Windows 단계가 필수라 건너뜀이면 실패", True,
         lambda root: _sample_report(root, machine="Windows 11 10.0.26100 (AMD64)"))
    case("Windows 에서 만든 결과서: Windows 단계가 통과", False,
         lambda root: _sample_report(root, machine="Windows 11 10.0.26100 (AMD64)", windows=PASS))
    case("기기를 알 수 없는 결과서", True, lambda root: _sample_report(root, machine="Plan9 4"))
    case("형식 판이 다름", True, lambda root: _sample_report(root, format="2"))
    case("형식 판이 없음", True, lambda root: _sample_report(root, format=None))
    case("필수 키(끝 시각)가 빔", True, lambda root: _sample_report(root, finished=""))
    case("머리 블록이 없음", True, lambda root: _write(root, REPORT, "# 로컬 CI 결과서\n\n전체 결과: 통과\n"))
    case("워크플로 단계가 목록에 없음", True, unlisted_step)
    case("단계 목록이 없음", True, no_list)
    case("승격 PR(dev 에서 올림)은 보지 않음", False, lambda root: None,
         {"LOCAL_REPORT_HEAD_REF": "dev", "LOCAL_REPORT_HEAD_REPO": "example/sample", "LOCAL_REPORT_REPO": "example/sample"})
    case("남의 포크의 dev 는 승격이 아님", True, lambda root: None,
         {"LOCAL_REPORT_HEAD_REF": "dev", "LOCAL_REPORT_HEAD_REPO": "someone/sample", "LOCAL_REPORT_REPO": "example/sample"})

    # ci/local_ci 를 실제로 돌린다: 통과한 결과서가 이 검사를 지나는지, 커밋 안 된 변경이 있으면 멈추는지, 실패하면 실패를 적는지.
    runner = os.path.join(os.path.dirname(os.path.abspath(__file__)), "local_ci")

    def real(label, want_code, want_fail, build, after=lambda root: None):
        with tempfile.TemporaryDirectory(prefix="local-report-") as root:
            root = os.path.realpath(root)
            _sample(root)
            build(root)
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", LOCAL_CI_CACHE=os.path.join(root, ".git", "local-ci-cache"))
            done = subprocess.run([sys.executable, runner, "--root", root], capture_output=True, text=True, env=env)
            after(root)
            problems, _ = check(root, pr)
            with open(os.path.join(root, REPORT), encoding="utf-8") as f:
                leaked = root in f.read()
        ok = done.returncode == want_code and bool(problems) == want_fail and not leaked
        print(f"{'ok  ' if ok else 'MISS'} {label}: ci/local_ci 종료 코드 {done.returncode} · {problems[0] if problems else '검사 통과'}")
        if not ok:
            print(done.stdout[-2000:] + done.stderr[-2000:])
        results.append((label, ok))

    def failing_flow(root):
        _write(root, ".github/workflows/tests.yml", SAMPLE_FLOW.replace('echo "Ran 3 tests in 0.001s"', 'echo "at $PWD"; exit 3'))
        _commit(root, "a failing step")

    def dirty(root):
        _sample_report(root)
        _commit(root, "an older passing report")
        _write(root, "app.txt", "not committed\n")

    real("ci/local_ci 통과 → 결과서 커밋 → 검사 통과", 0, False, lambda root: None, lambda root: _commit(root, "report"))
    real("ci/local_ci 실패 → 실패가 적힌 결과서(경로는 가림)", 1, True, failing_flow)
    real("커밋 안 된 변경이 있으면 ci/local_ci 가 돌지 않음(옛 결과서는 지문이 달라 실패)", 2, True, dirty,
         lambda root: _commit(root, "the change"))

    failed = [label for label, ok in results if not ok]
    if failed:
        print(f"::error::the local report check missed planted cases ({len(failed)}) - this check cannot fail: {', '.join(failed)}")
        return 1
    print(f"the local report check failed on every planted bad report and passed the good ones ({len(results)} cases), as it must")
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        sys.exit(self_test())
    if sys.argv[1:]:
        sys.exit("usage: check_local_report.py [--self-test]")
    sys.exit(run(subprocess.run(["git", "rev-parse", "--show-toplevel"], check=True, capture_output=True, text=True).stdout.strip()))
