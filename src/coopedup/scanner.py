"""Walk the project and describe it, without ever reading file contents.

Gives each entry's kind, size, symlink target (inside or outside the
project), git-ignored status, and warnings about likely secrets (rule 7).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

SECRET_NAMES = (
    ".env",
    ".env.*",
    "*.pem",
    "id_*",
    "*.key",
    "credentials*",
    ".aws",
    ".ssh",
)
LARGE_BYTES = 1 << 30  # 1 GiB


@dataclass(frozen=True)
class Entry:
    path: str  # relative to the project, "/"-separated
    kind: str  # "dir", "file", "symlink" or "other"
    size: int  # bytes; for a folder, everything inside it
    link_target: str | None = None
    outside: bool = False  # the link points outside the project
    gitignored: bool = False
    warnings: tuple[str, ...] = ()


def scan(root: Path) -> list[Entry]:
    """Every entry under ``root``, parents before children."""
    # ponytail: one entry per file, held in memory. Fine for code projects;
    # for folders with millions of files, the GUI should load lazily.
    root = root.resolve()
    ignored = _gitignored(root)
    sizes: dict[str, int] = {}
    kinds: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        base = Path(dirpath)
        total = 0
        for name in filenames + dirnames:
            path = base / name
            rel = path.relative_to(root).as_posix()
            if rel in sizes:  # a real folder, already summed
                total += sizes[rel]
                continue
            st = path.lstat()
            kinds[rel] = (
                "symlink"
                if path.is_symlink()
                else "file"
                if path.is_file()
                else "dir"
                if path.is_dir()  # a folder os.walk couldn't open
                else "other"
            )
            sizes[rel] = st.st_size
            total += st.st_size
        if base != root:
            rel = base.relative_to(root).as_posix()
            sizes[rel] = total
            kinds[rel] = "dir"

    entries = []
    for rel in sorted(sizes, key=lambda r: (r.count("/"), r)):
        kind = kinds[rel]
        target = outside = None
        if kind == "symlink":
            resolved = (root / rel).resolve()
            target = os.readlink(root / rel)
            outside = not resolved.is_relative_to(root)
        is_ignored = _under(rel, ignored)
        entries.append(
            Entry(
                path=rel,
                kind=kind,
                size=sizes[rel],
                link_target=target,
                outside=bool(outside),
                gitignored=is_ignored,
                warnings=_warnings(
                    rel,
                    kind,
                    sizes[rel],
                    target,
                    bool(outside),
                    is_ignored and not _under(_parent(rel), ignored),
                ),
            )
        )
    return entries


def _warnings(
    rel: str, kind: str, size: int, target: str | None, outside: bool, top_ignored: bool
) -> tuple[str, ...]:
    name = rel.rpartition("/")[2]
    found = []
    if any(fnmatchcase(name.lower(), p) for p in SECRET_NAMES):
        found.append("looks like a secret: consider 'hidden'")
    if top_ignored:
        found.append("ignored by git: often holds data or secrets")
    if kind == "dir" and size >= LARGE_BYTES:
        found.append(f"very large ({size / LARGE_BYTES:.1f} GiB)")
    if outside:
        found.append(f"link to outside the project: {target}")
    return tuple(found)


def _gitignored(root: Path) -> set[str]:
    """Ignored paths as git reports them (folders end with '/')."""
    git = shutil.which("git")
    if git is None:
        return set()
    result = subprocess.run(
        [
            git,
            "-C",
            str(root),
            "ls-files",
            "-z",
            "--others",
            "--ignored",
            "--exclude-standard",
            "--directory",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:  # not a git repository
        return set()
    return {p.rstrip("/") for p in result.stdout.split("\0") if p}


def _parent(rel: str) -> str:
    return rel.rpartition("/")[0]


def _under(rel: str, paths: set[str]) -> bool:
    parts = rel.split("/")
    return any("/".join(parts[:d]) in paths for d in range(1, len(parts) + 1))
