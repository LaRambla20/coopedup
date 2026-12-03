"""Rule 12b: after every run, report anything that could run on the host.

Before the box starts and after it stops, record every protected path (the
table in patterns.py) with a hash of each file inside it, and every symlink
that points outside the project. Only protected files are read, only to hash
them; their contents are never logged. The exception: instruction files the
user unlocked (CLAUDE.md...) are kept in memory during the run, so the user
sees exactly what the agent wrote in them.
"""

from __future__ import annotations

import difflib
import hashlib
import io
import os
from pathlib import Path

from coopedup.patterns import is_protected

Snapshot = dict[str, str]  # path -> "file:<sha256>", "dir", or "link:<target>"


def snapshot(root: Path) -> Snapshot:
    # ponytail: walks the whole project twice per run; restrict to the
    # writable mounts if that gets slow on huge projects.
    root = root.resolve()
    seen: Snapshot = {}
    for dirpath, dirnames, filenames in os.walk(root):
        protected_dir = _protected_dir(root, Path(dirpath))
        for name in dirnames + filenames:
            path = Path(dirpath) / name
            rel = path.relative_to(root).as_posix()
            if path.is_symlink():
                target = os.readlink(path)
                if (
                    protected_dir
                    or is_protected(rel, is_file=False)
                    or not (path.resolve().is_relative_to(root))
                ):
                    seen[rel] = f"link:{target}"
            elif protected_dir or is_protected(rel, is_file=path.is_file()):
                seen[rel] = f"file:{_hash(path)}" if path.is_file() else "dir"
    return seen


def printable(text: str) -> str:
    """The agent chooses file names and text: show control codes, and invisible
    or direction-changing characters, as \\x1b, \\u202e... so they can't hide
    or disguise anything. A line break too: callers keep their own."""
    return "".join(
        c if c == "\t" or c.isprintable() else c.encode("unicode_escape").decode()
        for c in text
    )


def changes(before: Snapshot, after: Snapshot) -> list[str]:
    """Plain-language lines, one per added, changed or removed item."""
    lines = []
    for rel in sorted(before.keys() | after.keys()):
        old, new = before.get(rel), after.get(rel)
        if old == new:
            continue
        if new is not None and new.startswith("link:"):
            lines.append(
                f"{'new' if old is None else 'changed'} link: {rel} -> {new[5:]}"
            )
        elif old is None:
            lines.append(f"new: {rel}")
        elif new is None:
            lines.append(f"removed: {rel}")
        else:
            lines.append(f"changed: {rel}")
    return [printable(line) for line in lines]


def report(lines: list[str]) -> str:
    if not lines:
        return ""
    red, reset = "\033[31m", "\033[0m"
    body = "\n".join(f"  {line}" for line in lines)
    return (
        f"{red}coopedup: these could run on your computer later. "
        f"Look before you open or commit them:{reset}\n{body}\n"
    )


def read_texts(root: Path, rels: tuple[str, ...]) -> dict[str, str | None]:
    """The current text of each file; None when it's missing or unreadable.

    Never through a link: the agent could swap the file, or a folder above
    it, for a link to one of the user's private files.
    """
    root = root.resolve()
    texts: dict[str, str | None] = {}
    for rel in rels:
        path = root / rel
        try:
            if path.resolve() != path or not path.is_file():
                texts[rel] = None
                continue
            texts[rel] = path.read_text(encoding="utf-8", errors="replace")
        except (OSError, RuntimeError):  # RuntimeError: a loop of links
            texts[rel] = None
    return texts


def text_diff(before: dict[str, str | None], after: dict[str, str | None]) -> str:
    """What the agent changed in the unlocked instruction files, as a diff."""
    parts: list[str] = []
    for rel in sorted(before):
        old, new = before[rel], after.get(rel)
        if old == new:
            continue
        lines = difflib.unified_diff(
            list(io.StringIO(old or "", newline="\n")),  # splitlines() would
            list(io.StringIO(new or "", newline="\n")),  # drop odd line breaks
            fromfile=f"{printable(rel)} (before)" if old is not None else "/dev/null",
            tofile=f"{printable(rel)} (after)" if new is not None else "/dev/null",
        )
        # A last line without a newline must not run into the next one.
        parts.extend(
            printable(line.removesuffix("\n"))
            + ("\n" if line.endswith("\n") else "\n\\ No newline at end of file\n")
            for line in lines
        )
    return "".join(parts)


def diff_report(diff: str) -> str:
    if not diff:
        return ""
    return (
        "coopedup: the agent changed files you unlocked. Any agent you run "
        f"here outside the box will follow them:\n{diff}"
    )


def _protected_dir(root: Path, directory: Path) -> bool:
    """Whether ``directory`` is a protected path or inside one."""
    if directory == root:
        return False
    parts = directory.relative_to(root).parts
    return any(
        is_protected("/".join(parts[:d]), is_file=False)
        for d in range(1, len(parts) + 1)
    )


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as f:
            for block in iter(lambda: f.read(1 << 16), b""):
                digest.update(block)
    except OSError:
        return "unreadable"
    return digest.hexdigest()
