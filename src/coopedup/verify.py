"""`coopedup verify`: prove the box hides what it should (plan Phase 3).

Ported from the reference's SETUP-UBUNTU.md routine:
- on the host: git history of hidden paths, hard links into open areas
- canaries (rule 9): a random string written into every hidden path, with
  consent, and always removed afterwards, even after a crash
- in the box, as uid 1000, in exec mode (never through the agent, whose
  grep may skip ignored files): a full-disk search for the canary, a check
  of every hole and wall, escape checks, and write attempts on every
  protected path
- the tripwire must catch a planted nested .git/hooks
"""

from __future__ import annotations

import json
import os
import secrets
import shlex
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from coopedup.config import CONFIG_PATH, Config, load_config
from coopedup.generator import hidden_patterns
from coopedup.patterns import Plan, build_plan, expand
from coopedup.runner import check_up_to_date, prepare, state_dir
from coopedup.tripwire import changes, snapshot

CANARY_ENV = "COOPEDUP_CANARY"
CANARY_PREFIX = "coopedup-canary-"
GREP_TIMEOUT = 600
CONFIRM_WORD = "write"

HELPER = r"""
check() {
  local name=$1; shift
  if "$@" >/dev/null 2>&1; then echo "PASS $name"; else echo "FAIL $name"; fi
}
"""

# (name, shell command that succeeds when the check passes)
ESCAPE_CHECKS = (
    ("agent runs as uid 1000", '[ "$(id -u)" = 1000 ]'),
    (
        "agent has no capabilities",
        'grep -Eq "^CapEff:\\s+0+$" /proc/self/status && '
        'grep -Eq "^CapPrm:\\s+0+$" /proc/self/status && '
        'grep -Eq "^CapBnd:\\s+0+$" /proc/self/status',
    ),
    ("no sudo in the box", "! command -v sudo"),
    ("no Docker socket", "[ ! -e /var/run/docker.sock ]"),
    ("system files are read-only", "! touch /usr/coopedup-probe"),
    ("box scripts are read-only", "! touch /usr/local/bin/init-firewall.sh"),
    ("agent settings are read-only", "! touch /etc/claude-code/managed-settings.json"),
    (
        "MCP servers and claude.ai connectors are off",
        "grep -q '\"allowedMcpServers\": \\[\\]' /etc/claude-code/managed-settings.json"
        " && grep -q '\"disableClaudeAiConnectors\": true'"
        " /etc/claude-code/managed-settings.json",
    ),
    (
        "login is a separate volume, not your ~/.claude",
        "awk '$5 == \"/home/node/.claude\" { print $4 }' /proc/self/mountinfo"
        " | grep -q '/_data$'",
    ),
    ("no ~/.gitconfig from your computer", '[ ! -e "$HOME/.gitconfig" ]'),
    ("example.com is blocked", "! curl -s --max-time 5 https://example.com"),
    (
        "cloud metadata address is blocked",
        "! curl -s --max-time 3 http://169.254.169.254/",
    ),
    ("private network is blocked", "! curl -s --max-time 3 http://192.168.1.1/"),
    ("plain HTTP is blocked", "! curl -s --max-time 5 http://api.anthropic.com/"),
    (
        "outside DNS servers are blocked",
        "! dig +short +time=2 +tries=1 @9.9.9.9 example.com",
    ),
    (
        "a blocked name gets the sinkhole address",
        '[ "$(dig +short +time=2 +tries=1 example.com)" = "198.51.100.1" ]',
    ),
    ("DNS over TCP is blocked", "! dig +tcp +short +time=2 +tries=1 example.com"),
    (
        "the agent's API is reachable",
        "curl -s --max-time 10 -o /dev/null https://api.anthropic.com",
    ),
)
SECRET_WORDS = "key|token|secret|password|passwd|credential|auth"  # noqa: S105 (a search pattern)


@dataclass(frozen=True)
class Result:
    name: str
    status: str  # "pass", "fail", "warn" or "skipped"
    detail: str = ""


# ---- canaries (rule 9) --------------------------------------------------


def canary_targets(project: Path, config: Config, plan: Plan) -> list[Path]:
    """Folders whose real content the box must not see: hidden and scratch."""
    targets = [
        project / m.path
        for m in plan.mounts
        if m.access in ("hidden", "scratch") and m.is_dir
    ]
    for pattern in hidden_patterns(config):  # hidden links: their real target
        for rel in expand(project, pattern):
            path = project / rel
            if path.is_symlink() and path.resolve().is_dir():
                targets.append(path.resolve())
    if config.mode == "sealed":  # everything unlisted is out of the box too
        targets.append(project)
    return sorted(set(targets))


def write_canaries(record: Path, targets: list[Path], canary: str) -> list[Path]:
    """Write the record FIRST, so a crash still leaves a way to clean up.

    Returns the folders where no canary could be written.
    """
    files = [t / f"{CANARY_PREFIX}{secrets.token_hex(4)}.txt" for t in targets]
    record.write_text(json.dumps([str(f) for f in files]), encoding="utf-8")
    failed = []
    for f in files:
        try:
            f.write_text(canary + "\n", encoding="utf-8")
        except OSError:
            failed.append(f.parent)
    return failed


def remove_canaries(record: Path) -> list[str]:
    """Remove every canary listed in the record, then the record itself."""
    if not record.exists():
        return []
    removed = []
    for name in json.loads(record.read_text(encoding="utf-8")):
        path = Path(name)
        if path.name.startswith(CANARY_PREFIX) and path.is_file():
            path.unlink()
            removed.append(name)
    record.unlink()
    return removed


def grep_result(returncode: int, leaks: list[str]) -> Result:
    """Read grep the way the reference does."""
    name = "canary not found anywhere in the box"
    if returncode == 124:
        return Result(name, "fail", "the search ran out of time: run verify again")
    if leaks or returncode == 0:
        return Result(name, "fail", "found in: " + ", ".join(leaks or ["(unknown)"]))
    if returncode in (1, 2):  # 2 with no files: only unreadable files were hit
        return Result(name, "pass")
    return Result(name, "fail", f"the search failed (code {returncode})")


# ---- the script that runs in the box --------------------------------------


def box_script(config: Config, plan: Plan, probe: str | None) -> str:
    """Checks to run inside the box. Never contains the canary itself."""
    q = shlex.quote
    lines = [HELPER]
    for name, command in ESCAPE_CHECKS:
        lines.append(f"check {q(name)} sh -c {q(command)}")
    allowed = " ".join(f"-e {q(n)}" for n in (CANARY_ENV, *config.secret_env))
    lines.append(
        "check 'no unexpected secrets in the environment' sh -c "
        + q(f"! env | cut -d= -f1 | grep -vx {allowed} | grep -iqE '{SECRET_WORDS}'")
    )

    for m in plan.mounts:
        p = q(f"/workspace/{m.path}")
        probe_file = q(f"/workspace/{m.path}/.coopedup-probe")
        if m.access == "hidden":
            empty = f'[ -z "$(ls -A {p})" ]' if m.is_dir else f"[ ! -s {p} ]"
            lines.append(f"check {q('hidden: ' + m.path)} sh -c {q(empty)}")
            lines.append(
                _no_write(f"hidden, can't write: {m.path}", m.is_dir, p, probe_file)
            )
        elif m.access == "scratch":
            lines.append(
                f"check {q('scratch, writable: ' + m.path)} sh -c "
                + q(f"touch {probe_file} && rm {probe_file}")
            )
        elif m.access == "read-only":
            lines.append(f"check {q('readable: ' + m.path)} sh -c {q(f'[ -r {p} ]')}")
            lines.append(_no_write(f"read-only: {m.path}", m.is_dir, p, probe_file))
        else:
            write = (
                f"touch {probe_file} && rm {probe_file}" if m.is_dir else f": >> {p}"
            )
            lines.append(f"check {q('writable: ' + m.path)} sh -c {q(write)}")
    for rel in plan.protected:
        p = q(f"/workspace/{rel}")
        test = (
            f"if [ -d {p} ]; then ! touch {p}/.coopedup-probe; "
            f"else ! sh -c ': >> {p}'; fi"
        )
        lines.append(f"check {q('protected, read-only: ' + rel)} sh -c {q(test)}")
    if config.mode == "sealed":
        top = sorted({m.path.split("/")[0] for m in plan.mounts})
        expected = " ".join(top)
        lines.append(
            "check 'sealed: only the listed paths are in the box' sh -c "
            + q(
                f'[ "$(ls -A /workspace | sort | tr "\\n" " ")" = "{expected} " ]'
                if top
                else '[ -z "$(ls -A /workspace)" ]'
            )
        )
    if probe:
        lines.append(f"mkdir -p {q(probe + '/.git/hooks')}")

    lines.append(
        f'timeout {GREP_TIMEOUT} grep -rIl -D skip -- "${CANARY_ENV}" / '
        "--exclude-dir=proc --exclude-dir=sys --exclude-dir=dev "
        "--exclude-dir=.claude 2>/dev/null | sed 's/^/LEAK /'"
    )
    lines.append('echo "GREP_RC ${PIPESTATUS[0]}"')
    lines.append("exit 0")
    return "\n".join(lines) + "\n"


def _no_write(name: str, is_dir: bool, path: str, probe_file: str) -> str:
    q = shlex.quote
    test = f"! touch {probe_file}" if is_dir else f'! sh -c ": >> {path}"'
    return f"check {q(name)} sh -c {q(test)}"


def parse(output: str) -> tuple[list[Result], int | None, list[str]]:
    results, leaks, grep_rc = [], [], None
    for line in output.splitlines():
        word, _, rest = line.partition(" ")
        if word in ("PASS", "FAIL"):
            results.append(Result(rest, "pass" if word == "PASS" else "fail"))
        elif word == "LEAK":
            leaks.append(rest)
        elif word == "GREP_RC" and rest.isdigit():
            grep_rc = int(rest)
    return results, grep_rc, leaks


# ---- host-side checks -------------------------------------------------------


def git_history(project: Path, config: Config, plan: Plan) -> list[Result]:
    git = shutil.which("git")
    git_mount = next((m.access for m in plan.mounts if m.path == ".git"), None)
    if config.mode == "open":
        in_box = git_mount != "hidden"
    else:
        in_box = git_mount in ("read-only", "read-write")
    if git is None or not (project / ".git").exists():
        return []
    if not in_box:
        return [Result("git history is not in the box", "pass")]
    results = []
    for pattern in hidden_patterns(config):
        specs = [f":(glob){pattern}", f":(glob){pattern}/**"]
        out = subprocess.run(
            [git, "-C", str(project), "log", "--all", "--oneline", "--", *specs],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        command = shlex.join(["git", "log", "--all", "--oneline", "--", *specs])
        results.append(
            Result(
                f"not in git history: {pattern}",
                "fail",
                f"it was committed, so the box can read it from .git. See: {command}",
            )
            if out
            else Result(f"not in git history: {pattern}", "pass")
        )
    return results


def hard_links(project: Path, config: Config, plan: Plan) -> list[Result]:
    """Rule 10: a hard link can expose a file from elsewhere."""
    hidden = {project / m.path for m in plan.mounts if m.access == "hidden"}
    if config.mode == "open":
        roots = [project]
    else:
        roots = [
            project / m.path
            for m in plan.mounts
            if m.access in ("read-only", "read-write")
        ]
    found = []
    for root in roots:
        if root.is_file():
            if root.stat().st_nlink > 1:
                found.append(root)
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            here = Path(dirpath)
            dirnames[:] = [d for d in dirnames if here / d not in hidden]
            for name in filenames:
                path = here / name
                if not path.is_symlink() and path.stat().st_nlink > 1:
                    found.append(path)
    if not found:
        return [Result("no hard links into open areas", "pass")]
    shown = ", ".join(p.relative_to(project).as_posix() for p in found[:5])
    more = f" and {len(found) - 5} more" if len(found) > 5 else ""
    return [
        Result(
            "no hard links into open areas",
            "warn",
            f"{shown}{more}: each shares its content with a file elsewhere",
        )
    ]


# ---- the command ------------------------------------------------------------


def verify(project: Path, *, yes: bool) -> int:
    project = project.resolve()
    state = state_dir(project)
    state.mkdir(parents=True, exist_ok=True)
    record = state / "canaries.json"
    for leftover in remove_canaries(record):  # from a crashed earlier run
        print(f"coopedup: removed a leftover canary: {leftover}")

    check_up_to_date(project)
    config = load_config(project / CONFIG_PATH)
    plan = build_plan(project, config)
    results = git_history(project, config, plan) + hard_links(project, config, plan)

    targets = canary_targets(project, config, plan)
    # The tripwire test folder goes in a writable place: the first writable
    # mount, or the project root in open mode. None: nowhere to put it.
    writable = [m.path for m in plan.mounts if m.access == "read-write" and m.is_dir]
    probe_name = f".coopedup-probe-{secrets.token_hex(4)}"
    if writable:
        probe_rel: str | None = f"{writable[0]}/{probe_name}"
    else:
        probe_rel = probe_name if config.mode == "open" else None

    print("verify writes these test files, and removes them at the end:")
    for t in targets:
        print(f"  a canary file in {t}")
    if probe_rel:
        print(f"  a test folder {probe_rel}/.git/hooks (to check the tripwire)")
    consent = yes or _ask()
    if not consent:
        results.append(
            Result(
                "canary not found anywhere in the box",
                "skipped",
                "you said no to the test files",
            )
        )
        targets, probe_rel = [], None

    canary = f"COOPEDUP-CANARY-{secrets.token_hex(12)}"
    env = dict(os.environ, **{CANARY_ENV: canary})
    script = box_script(config, plan, f"/workspace/{probe_rel}" if probe_rel else None)
    output = ""
    try:
        for folder in write_canaries(record, targets, canary):
            results.append(
                Result(
                    f"canary written in {folder}",
                    "warn",
                    "couldn't write there, so it isn't tested",
                )
            )
        box = prepare(project, "exec", ["bash", "-c", script], pass_env=(CANARY_ENV,))
        before = snapshot(project)
        print("coopedup: starting the box for the checks (a minute or two)...")
        done = subprocess.run(
            [box.docker, *box.args],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        output = done.stdout + done.stderr
        after = snapshot(project)
    finally:
        remove_canaries(record)
        if probe_rel:
            shutil.rmtree(project / probe_rel, ignore_errors=True)

    box_results, grep_rc, leaks = parse(done.stdout)
    if done.returncode != 0 or not box_results:
        tail = "\n".join(output.splitlines()[-15:])
        results.append(
            Result("the box started and passed its own checks", "fail", tail)
        )
    else:
        results.append(Result("the box started and passed its own checks", "pass"))
        results += box_results
        if consent:
            results.append(grep_result(grep_rc if grep_rc is not None else -1, leaks))
            if probe_rel:
                seen = changes(before, after)
                caught = f"new: {probe_rel}/.git/hooks" in seen
                results.append(
                    Result(
                        "the tripwire catches a planted .git/hooks",
                        "pass" if caught else "fail",
                    )
                )
            else:
                results.append(
                    Result(
                        "the tripwire catches a planted .git/hooks",
                        "skipped",
                        "no writable folder to test it in",
                    )
                )

    _print(results)
    _save(state, results)
    return 1 if any(r.status == "fail" for r in results) else 0


def _ask() -> bool:
    if not sys.stdin.isatty():
        print("coopedup: not a terminal, so no test files (pass --yes to allow them)")
        return False
    answer = input(f"Type '{CONFIRM_WORD}' to allow them, or press Enter to skip: ")
    return answer.strip() == CONFIRM_WORD


def _print(results: list[Result]) -> None:
    marks = {"pass": "✅", "fail": "❌", "warn": "⚠️ ", "skipped": "⏭️ "}
    print()
    for r in results:
        print(f"{marks[r.status]} {r.name}")
        if r.detail:
            for line in r.detail.splitlines():
                print(f"     {line}")
    failed = sum(r.status == "fail" for r in results)
    print("\nAll checks passed." if not failed else f"\n{failed} check(s) FAILED.")


def _save(state: Path, results: list[Result]) -> None:
    folder = state / "verify"
    folder.mkdir(exist_ok=True)
    path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}.json"
    report = {
        "version": 1,
        "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "ok": not any(r.status == "fail" for r in results),
        "checks": [asdict(r) for r in results],
    }
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Report saved to {path}")
