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

from coopedup import known
from coopedup.config import CONFIG_PATH, Config, load_config
from coopedup.generator import hidden_patterns, mcp_ask_rule
from coopedup.patterns import Plan, build_plan, expand
from coopedup.runner import check_up_to_date, prepare, state_dir
from coopedup.tripwire import changes, printable, snapshot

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
MCP_LIST_TIMEOUT = 120
# A skipped check's line: "SKIP <name> -- <why>"
SKIP_SEP = " -- "
NOT_TRUSTED = (
    "the folder isn't trusted yet: start the agent once (coopedup run) and "
    "accept its trust question, then verify again"
)
NO_MCP_LIST = "claude mcp list didn't run in the box"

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
    (
        "agent settings are read-only",
        "! touch /etc/claude-code/managed-settings.json"
        " && ! touch /etc/claude-code/managed-mcp.json",
    ),
    (
        "claude.ai connectors are off",
        "grep -q '\"disableClaudeAiConnectors\": true'"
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


def grep_result(returncode: int, leaks: list[str], planted: int) -> Result:
    """Read grep the way the reference does."""
    name = "canary not found anywhere in the box"
    if not planted:  # finding nothing would prove nothing
        return Result(name, "skipped", "no hidden or scratch folder to put one in")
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
            if m.is_dir:
                lines.append(
                    _no_write(f"hidden, can't write: {m.path}", True, p, probe_file)
                )
            else:  # /dev/null: a device takes writes even when mounted
                # read-only, and they vanish. What matters: nothing lands.
                lands = f"echo coopedup-probe >> {p} 2>/dev/null; [ ! -s {p} ]"
                name = q(f"hidden, writes go nowhere: {m.path}")
                lines.append(f"check {name} sh -c {q(lands)}")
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
    lines.append(mcp_check(config))
    for server in config.mcp_servers:
        if server.ask:  # the rule that makes Claude Code ask, even in auto mode
            rule = q(f'"{mcp_ask_rule(server)}"')
            lines.append(
                f"check {q('MCP server asks before each use: ' + server.name)}"
                f" grep -qF {rule} /etc/claude-code/managed-settings.json"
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


def mcp_check(config: Config) -> str:
    """Ask Claude Code itself which MCP servers load (plan 17a). Proves the
    settings work, not only that they are there.

    - listed: exactly the configured servers, or none
    - started: each one connected. Claude Code starts a project's servers
      only in a folder you trusted (https://code.claude.com/docs/en/mcp#project-server-approvals-and-workspace-trust,
      checked 2026-12-14); until you answer its trust question once in the
      box, this says skipped. coopedup never answers it for you.
    If `claude mcp list` can't run, both say skipped, never passed.

    ponytail: the docs don't describe the output; this reads lines like
    "name: command - ✓ Connected" and "... (folder not trusted; ...)",
    seen on a real box on 2026-12-14. A new format fails, never passes.
    """
    q = shlex.quote
    names = sorted(s.name for s in config.mcp_servers)
    listed = (
        f"only your MCP servers load: {', '.join(names)}"
        if names
        else "no MCP server loads"
    )
    started = f"your MCP servers start: {', '.join(names)}"
    all_connected = " && ".join(
        f'printf "%s\\n" "$out" | grep -q {q(f"^{n}: .*Connected")}' for n in names
    )
    lines = [
        # < /dev/null: with a login in the box, claude waits for input that
        # never comes, until the timeout (seen on a real box, 2026-12-14)
        f"if out=$(timeout {MCP_LIST_TIMEOUT} claude mcp list < /dev/null 2>&1); then",
        '  found=$(printf "%s\\n" "$out"'
        ' | sed -n "s/^\\([A-Za-z0-9_-][A-Za-z0-9_-]*\\): .*/\\1/p"'
        " | LC_ALL=C sort | tr '\\n' ' ' | sed 's/ $//')",
        f'  if [ "$found" = {q(" ".join(names))} ]; then echo {q("PASS " + listed)}',
        f"  else echo {q('FAIL ' + listed)}; fi",
    ]
    if names:
        lines += [
            f"  if {all_connected}; then echo {q('PASS ' + started)}",
            '  elif printf "%s\\n" "$out" | grep -q "not trusted"; then',
            f"    echo {q(f'SKIP {started}{SKIP_SEP}{NOT_TRUSTED}')}",
            f"  else echo {q('FAIL ' + started)}; fi",
        ]
    # Why it didn't run, on the same line: timed out, or its code and first line
    timed_out = f"{NO_MCP_LIST}: timed out after {MCP_LIST_TIMEOUT} s"
    lines += [
        "else rc=$?",
        f"  if [ $rc = 124 ]; then why={q(timed_out)}",
        f'  else why="{NO_MCP_LIST}: code $rc: $(printf "%s\\n" "$out" | head -n 1)"',
        "  fi",
        f"  printf 'SKIP %s{SKIP_SEP}%s\\n' {q(listed)} \"$why\"",
    ]
    if names:
        lines.append(f"  printf 'SKIP %s{SKIP_SEP}%s\\n' {q(started)} \"$why\"")
    lines.append("fi")
    return "\n".join(lines)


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
        elif word == "SKIP":
            name, _, why = rest.partition(SKIP_SEP)
            # the reason can hold output from the box: show it, never obey it
            results.append(Result(name, "skipped", printable(why)))
        elif word == "LEAK":
            leaks.append(rest)
        elif word == "GREP_RC" and rest.isdigit():
            grep_rc = int(rest)
    return results, grep_rc, leaks


# ---- host-side checks -------------------------------------------------------


def git_history(project: Path, config: Config, plan: Plan) -> list[Result]:
    git = shutil.which("git")
    git_mount = next((m.access for m in plan.mounts if m.path == ".git"), None)
    in_box = git_mount != "hidden"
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
    roots = [project]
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
    # New items are hidden in the box, so check them too
    new = known.new_items(
        known.require(state), known.listing(project, plan), config.mode
    )
    plan = build_plan(project, config, new=new)
    results = git_history(project, config, plan) + hard_links(project, config, plan)

    targets = canary_targets(project, config, plan)
    # The tripwire test folder goes in the project root: writable in both modes.
    probe_rel: str | None = f".coopedup-probe-{secrets.token_hex(4)}"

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
        unwritten = write_canaries(record, targets, canary)
        for folder in unwritten:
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
            planted = len(targets) - len(unwritten)
            code = grep_rc if grep_rc is not None else -1
            results.append(grep_result(code, leaks, planted))
            if probe_rel:
                caught = f"new: {probe_rel}/.git/hooks" in changes(before, after)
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
    skipped = sum(r.status == "skipped" for r in results)
    passed = (
        f"All checks passed ({skipped} skipped)." if skipped else "All checks passed."
    )
    print(f"\n{failed} check(s) FAILED." if failed else f"\n{passed}")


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
