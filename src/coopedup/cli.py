"""Command-line entry point."""

from __future__ import annotations

import argparse
import difflib
import sys
from collections.abc import Sequence
from pathlib import Path

from coopedup import __version__
from coopedup.config import CONFIG_PATH, ConfigError, load_config
from coopedup.doctor import doctor
from coopedup.generator import GenerateError, check_writable, project_files
from coopedup.gui import gui
from coopedup.patterns import PlanError, build_plan
from coopedup.runner import run
from coopedup.scanner import scan
from coopedup.verify import verify

CONFIRM_WORD = "write"  # no Y or Z, which some keyboards swap


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="coopedup",
        description="Keep your agent in a cage.",
        epilog="New here? In your project's folder: 'coopedup setup' to choose "
        "what the agent can see, then 'coopedup run' to start it.",
    )
    parser.add_argument(
        "--version", action="version", version=f"coopedup {__version__}"
    )
    commands = parser.add_subparsers(dest="command")

    commands.add_parser("doctor", help="check Docker and the rest of your setup")

    sc = commands.add_parser("scan", help="list the project and its warnings")
    sc.add_argument("--project", type=Path, default=Path.cwd())

    gu = commands.add_parser(
        "setup", help="choose what the agent can see, on a page in your browser"
    )
    gu.add_argument("--project", type=Path, default=Path.cwd())
    gu.add_argument("--no-browser", action="store_true", help="only print the link")

    vf = commands.add_parser(
        "verify",
        help="prove the box hides what it should",
        description="Prove the box hides what it should. Asks before writing "
        "test files (canaries) into the hidden paths; always removes them.",
    )
    vf.add_argument("--project", type=Path, default=Path.cwd())
    vf.add_argument("--yes", action="store_true", help="allow the test files")

    rn = commands.add_parser(
        "run",
        help="start the agent in the box",
        description="Start the agent in the box. Arguments after -- go to the "
        "agent, e.g. 'coopedup run -- -c' to continue the last session.",
    )
    rn.add_argument("--project", type=Path, default=Path.cwd())
    rn.add_argument(
        "--shell", action="store_true", help="a plain shell in the box, no agent"
    )
    rn.add_argument("--no-gui", action="store_true", help="don't start the live page")
    rn.add_argument("agent_args", nargs="*", help=argparse.SUPPRESS)

    ex = commands.add_parser(
        "exec",
        help="run one command in the box, no agent",
        description="Run one command in the box, e.g. 'coopedup exec -- npm test'.",
    )
    ex.add_argument("--project", type=Path, default=Path.cwd())
    ex.add_argument("cmd", nargs="+", help=argparse.SUPPRESS)

    gen = commands.add_parser(
        "generate", help="write the sandbox files from .coopedup/config.json"
    )
    gen.add_argument("--project", type=Path, default=Path.cwd())
    gen.add_argument("--dry-run", action="store_true", help="only show the diff")
    gen.add_argument("--yes", action="store_true", help="write without asking")

    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["gui"]:  # the old name, kept working but not listed
        argv[0] = "setup"
    args = parser.parse_args(argv)
    try:
        if args.command == "generate":
            return _generate(args.project, dry_run=args.dry_run, yes=args.yes)
        if args.command == "scan":
            return _scan(args.project)
        if args.command == "run":
            if args.shell and args.agent_args:
                parser.error("--shell takes no agent arguments")
            mode = "shell" if args.shell else "agent"
            return run(
                args.project, mode, list(args.agent_args), live_page=not args.no_gui
            )
        if args.command == "exec":
            return run(args.project, "exec", list(args.cmd), live_page=False)
        if args.command == "doctor":
            return doctor()
        if args.command == "setup":
            return gui(args.project, open_browser=not args.no_browser)
        if args.command == "verify":
            return verify(args.project, yes=args.yes)
    except (ConfigError, PlanError, GenerateError) as e:
        print(f"coopedup: error: {e}", file=sys.stderr)
        return 2
    parser.print_help()
    return 0


def _generate(project: Path, *, dry_run: bool, yes: bool) -> int:
    files = project_files(project)
    config_file = project / CONFIG_PATH
    config = load_config(config_file) if config_file.exists() else None
    if config is not None:  # check the config against the real project now
        for note in build_plan(project, config).notes:
            print(f"note: {note}")

    changed = {}
    for rel, new in files.items():
        check_writable(rel)
        path = project / rel
        old = path.read_text(encoding="utf-8") if path.exists() else None
        if old != new:
            changed[rel] = new
            sys.stdout.writelines(
                difflib.unified_diff(
                    (old or "").splitlines(keepends=True),
                    new.splitlines(keepends=True),
                    fromfile=f"a/{rel}" if old is not None else "/dev/null",
                    tofile=f"b/{rel}",
                )
            )
    if not changed:
        print("Everything is up to date.")
        return 0
    if dry_run:
        print(f"\nDry run: {len(changed)} file(s) would change. Nothing written.")
        return 0
    if not yes:
        if not sys.stdin.isatty():
            print(
                "coopedup: error: not a terminal; pass --yes to write", file=sys.stderr
            )
            return 2
        answer = input(
            f"\nType '{CONFIRM_WORD}' to save these {len(changed)} file(s): "
        )
        if answer.strip() != CONFIRM_WORD:
            print("Nothing written.")
            return 1
    for rel, new in changed.items():
        path = project / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(new, encoding="utf-8")
        print(f"wrote {rel}")
    return 0


def _scan(project: Path) -> int:
    for entry in scan(project):
        top_level = "/" not in entry.path
        if not (top_level or entry.warnings):
            continue
        target = f" -> {entry.link_target}" if entry.link_target else ""
        print(f"{entry.path}{target}  [{entry.kind}, {_size(entry.size)}]")
        for warning in entry.warnings:
            print(f"    ! {warning}")
    return 0


def _size(n: int) -> str:
    size = float(n)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if size < 1024 or unit == "GiB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    raise AssertionError("unreachable")
