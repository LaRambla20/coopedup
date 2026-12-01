"""Pattern expansion and the mount plan (plan sections 3.2 and 4).

Precedence, written down once (also in the generated README):

1. A rule applies to the path it matches and to everything below it.
2. For a given path, the rule that matches at the deepest point wins:
   ``src/secret`` beats ``src``.
3. Same depth: the rule with more literal (non-wildcard) parts wins:
   ``trials/t1/msgs`` beats ``trials/*/msgs``.
4. Still a tie: the more restrictive access wins, in the order
   hidden > scratch > read-only > read-write. So ``hidden`` always wins a tie.

Patterns are expanded at every run against the real project. The walk never
follows symlinks, so a pattern can't reach outside the project through one.
"""

from __future__ import annotations

import functools
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase, translate
from pathlib import Path

from coopedup.config import ACCESS_LEVELS, Config, PathRule

RESTRICTIVENESS = {a: len(ACCESS_LEVELS) - i for i, a in enumerate(ACCESS_LEVELS)}

# Rule 12a: paths whose content can make something run on the HOST later.
# Never writable in the box, whatever the config says; the tripwire (rule
# 12b) also watches them, including ones the agent creates.
# Sources, checked 2026-11-25:
# - git: hooks run on commit; config can set core.hooksPath, core.fsmonitor,
#   core.sshCommand, filter drivers and aliases (git-config(1), githooks(5));
#   commondir/gitdir and a .git *file* redirect git to another directory.
# - Claude Code loads CLAUDE.md, CLAUDE.local.md, AGENTS.md (any folder),
#   .claude/, .mcp.json and .worktreeinclude:
#   https://code.claude.com/docs/en/claude-directory
# - VS Code runs tasks from .vscode/ and *.code-workspace; direnv runs .envrc.
PROTECTED: tuple[tuple[str, str], ...] = (
    ("**/.git/hooks", "git runs these on your computer"),
    ("**/.git/config", "can make git run commands on your computer"),
    ("**/.git/config.worktree", "can make git run commands on your computer"),
    ("**/.git/info", "git settings for this repository"),
    ("**/.git/commondir", "can point git at another repository"),
    ("**/.git/worktrees/*/config", "can make git run commands on your computer"),
    ("**/.git/worktrees/*/config.worktree", "can make git run commands"),
    ("**/.git/worktrees/*/commondir", "can point git at another repository"),
    ("**/.git/worktrees/*/gitdir", "can point git at another repository"),
    ("**/.git/modules/**/hooks", "git runs these on your computer"),
    ("**/.git/modules/**/config", "can make git run commands on your computer"),
    ("**/.claude", "Claude on your computer reads these settings"),
    ("**/CLAUDE.md", "Claude on your computer reads these instructions"),
    ("**/CLAUDE.local.md", "Claude on your computer reads these instructions"),
    ("**/AGENTS.md", "coding agents on your computer read these"),
    (".mcp.json", "Claude on your computer can start these servers"),
    (".worktreeinclude", "Claude on your computer copies files by it"),
    ("**/.vscode", "your editor can run tasks from here"),
    ("**/.idea", "your editor can run tasks from here"),
    ("**/*.code-workspace", "your editor can run tasks from here"),
    ("**/.devcontainer", "your editor can build and run containers from it"),
    ("**/.envrc", "direnv runs it when you enter the folder"),
    ("**/.env", "tools load it into your environment"),
    ("**/.env.*", "tools load it into your environment"),
    (".coopedup", "the box's own settings"),
)
# A .git FILE (worktree or submodule) points git at another directory. A
# .git folder is fine: only the parts listed above are protected.
PROTECTED_IF_FILE = ("**/.git",)


class PlanError(ValueError):
    """The config can't be applied to this project safely."""


@dataclass(frozen=True)
class Mount:
    path: str  # relative to the project, "/"-separated
    access: str
    is_dir: bool


@dataclass(frozen=True)
class Plan:
    mounts: tuple[Mount, ...]  # parents before children
    notes: tuple[str, ...]
    protected: tuple[str, ...] = ()  # protected paths visible (read-only) in the box
    # For each path passed as `explain`: (path, access or None, deciding rule)
    explained: tuple[tuple[str, str | None, str | None], ...] = ()


def literal_parts(pattern: str) -> int:
    return sum("*" not in s for s in pattern.split("/"))


def winning_rule(
    rel: str, matches: Mapping[str, Sequence[PathRule]]
) -> PathRule | None:
    """The rule that decides ``rel``, by the precedence in the module docstring.

    ``matches`` maps each matched path to the rules that matched it exactly.
    """
    parts = rel.split("/")
    best: PathRule | None = None
    best_key = (-1, -1, -1)
    for depth in range(1, len(parts) + 1):
        for rule in matches.get("/".join(parts[:depth]), ()):
            key = (depth, literal_parts(rule.pattern), RESTRICTIVENESS[rule.access])
            if key > best_key:
                best, best_key = rule, key
    return best


def match(pattern: str, rel: str) -> bool:
    """Whether ``pattern`` matches ``rel`` itself (same rules as expand)."""

    def go(ps: list[str], rs: list[str]) -> bool:
        if not ps:
            return not rs
        if ps[0] == "**":
            return any(go(ps[1:], rs[i:]) for i in range(len(rs) + 1))
        return bool(rs) and fnmatchcase(rs[0], ps[0]) and go(ps[1:], rs[1:])

    return go(pattern.split("/"), rel.split("/"))


def is_protected(rel: str, *, is_file: bool) -> bool:
    return any(match(p, rel) for p, _ in PROTECTED) or (
        is_file and any(match(p, rel) for p in PROTECTED_IF_FILE)
    )


# A path can only match a pattern if its own name matches the pattern's last
# part, so one regex on the name skips almost every file before the full
# match. Exact, not a heuristic, as long as no pattern ends in "**".
_LAST_PARTS = {p.rsplit("/", 1)[-1] for p, _ in PROTECTED} | {
    p.rsplit("/", 1)[-1] for p in PROTECTED_IF_FILE
}
if "**" in _LAST_PARTS:  # fail loudly at import, not silently in the box
    raise RuntimeError("a PROTECTED pattern ending in ** breaks the name filter")
_MAYBE_PROTECTED = re.compile("|".join(translate(s) for s in _LAST_PARTS))


def could_be_protected(rel: str) -> bool:
    """Cheap first check: False means ``rel`` is certainly not protected."""
    return bool(_MAYBE_PROTECTED.match(rel.rpartition("/")[2]))


def protected_paths(root: Path) -> set[str]:
    """Protected paths that exist in the project: one walk, no symlinks followed."""
    # ponytail: walks the whole project at every run (about 1 s per 100,000
    # files). Cache it, or limit it to visible mounts, if that's too slow.
    found = set()
    for dirpath, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            if not could_be_protected(name):
                continue
            path = Path(dirpath) / name
            rel = path.relative_to(root).as_posix()
            if is_protected(rel, is_file=path.is_file() and not path.is_symlink()):
                found.add(rel)
    return found


def expand(root: Path, pattern: str) -> list[str]:
    """Project-relative paths that ``pattern`` matches, sorted.

    ``*`` matches within one part, ``**`` matches any number of parts.
    """
    segments = pattern.split("/")
    found: set[str] = set()  # ** can reach the same path twice

    def walk(parts: tuple[str, ...], i: int) -> None:
        if i == len(segments):
            found.add("/".join(parts))
            return
        here = root.joinpath(*parts)
        if not (here.is_dir() and not here.is_symlink()):
            return  # never walk into a file or through a symlink
        segment = segments[i]
        if segment == "**":
            walk(parts, i + 1)
            for entry in _entries(here):
                if entry.is_dir(follow_symlinks=False):
                    walk((*parts, entry.name), i)
        elif "*" in segment:
            for entry in _entries(here):
                if fnmatchcase(entry.name, segment):
                    walk((*parts, entry.name), i + 1)
        elif os.path.lexists(here / segment):
            walk((*parts, segment), i + 1)

    walk((), 0)
    return sorted(found)


def build_plan(root: Path, config: Config, explain: Sequence[str] = ()) -> Plan:
    """Turn the config into the list of mounts for this run. Fails closed.

    ``explain``: paths to report on (for the GUI), with the same logic as the
    mounts, so the page never has to re-implement it.
    """
    root = root.resolve()
    notes: list[str] = []
    matches: dict[str, list[PathRule]] = {}
    for rule in config.paths:
        found = expand(root, rule.pattern)
        if not found:
            if "*" in rule.pattern:
                notes.append(f"nothing matches {rule.pattern} yet")
                continue
            raise PlanError(_missing(root, rule.pattern))
        for rel in found:
            matches.setdefault(rel, []).append(rule)

    base = "read-write" if config.mode == "open" else None  # None: not in the box

    @functools.cache  # the GUI asks about every path, some of them twice
    def winner(rel: str) -> PathRule | None:
        return winning_rule(rel, matches)

    def rule_access(rel: str) -> str | None:
        rule = winner(rel)
        return rule.access if rule else base

    # A hidden link that points inside the project still leads to its target
    # in the box, so the real target is hidden too (as in the reference).
    forced_hidden = {
        target
        for rel in matches
        if (root / rel).is_symlink() and rule_access(rel) == "hidden"
        if (target := _target_inside(root, root / rel))
    }

    # Rule 12a. A protected link inside the project protects its target too.
    protected = protected_paths(root)
    protected |= {
        target
        for rel in list(protected)
        if (root / rel).is_symlink()
        if (target := _target_inside(root, root / rel))
    }

    def under(rel: str, paths: set[str]) -> bool:
        parts = rel.split("/")
        return any("/".join(parts[:d]) in paths for d in range(1, len(parts) + 1))

    @functools.cache  # asked for parents again and again
    def access(rel: str) -> str | None:
        if not rel:
            return base
        if under(rel, forced_hidden):
            return "hidden"
        result = rule_access(rel)
        if result == "read-write" and under(rel, protected):
            return "read-only"  # never writable, whatever the config says
        return result

    for rel in sorted(protected & matches.keys()):
        if rule_access(rel) == "read-write":
            notes.append(f"{rel} is protected: read-only in the box (rule 12)")

    mounts: list[Mount] = []
    nodes = matches.keys() | forced_hidden | protected
    for rel in sorted(nodes, key=lambda r: (r.count("/"), r)):
        path = root / rel
        here = access(rel)
        if path.is_symlink():
            if rel in matches:  # protected links: their target is handled above
                notes.extend(_link(root, rel, path, here, explicit=True))
            continue
        parent = access(rel.rpartition("/")[0])
        if here == parent or (here == "hidden" and parent is None):
            continue  # nothing changes here, or already not in the box
        if here is None:  # only the base can be None, and it never differs
            raise PlanError(f"internal error: no access for {rel}")
        is_dir = path.is_dir()
        if here == "scratch" and not is_dir:
            raise PlanError(f"{rel} is a file: 'scratch' works only on folders")
        mounts.append(Mount(rel, here, is_dir))
    visible_protected = tuple(
        sorted(
            rel
            for rel in protected
            if access(rel) == "read-only" and not (root / rel).is_symlink()
        )
    )

    @functools.cache  # a hidden path asks about its parents: answer each once
    def shown(rel: str) -> str | None:
        """What the box shows. A link that leads outside leads nowhere, and
        something hidden inside a place that is out of the box is out too."""
        # os.path: one stat, no Path object (it runs for every explained path)
        if os.path.islink(os.path.join(root, rel)) and not (
            (root / rel).resolve().is_relative_to(root)
        ):
            return None
        here = access(rel)
        if here == "hidden" and rel and shown(rel.rpartition("/")[0]) is None:
            return None
        return here

    explained = tuple(
        (
            rel,
            shown(rel),
            w.pattern if (w := winner(rel)) else None,
        )
        for rel in explain
    )
    return Plan(tuple(mounts), tuple(notes), visible_protected, explained)


def _entries(directory: Path) -> list[os.DirEntry[str]]:
    with os.scandir(directory) as it:
        return sorted(it, key=lambda e: e.name)


def _target_inside(root: Path, link: Path) -> str | None:
    target = link.resolve()
    if target != root and target.is_relative_to(root) and target.exists():
        return target.relative_to(root).as_posix()
    return None


def _link(
    root: Path, rel: str, link: Path, access: str | None, *, explicit: bool
) -> list[str]:
    target = link.resolve()
    if not target.exists():
        return [f"{rel} is a broken link: nothing behind it to hide"]
    inside = target.is_relative_to(root)
    if access in (None, "hidden"):
        if inside:
            return [f"{rel} is a link: hiding its real target {_rel(root, target)}"]
        return [f"{rel} -> {target} is outside the project: never in the box"]
    if not explicit:
        return []  # inherited access: the link works as a normal link in the box
    if inside:
        raise PlanError(
            f"{rel} is a link to {_rel(root, target)}. Put the rule on the real "
            "path instead, so it can't expose something hidden."
        )
    raise PlanError(
        f"{rel} is a link to {target}, outside the project. Opening outside "
        "paths isn't supported yet; it needs the GUI's confirmation (rule 3)."
    )


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _missing(root: Path, pattern: str) -> str:
    parts = pattern.split("/")
    for depth in range(1, len(parts)):
        if (root.joinpath(*parts[:depth])).is_symlink():
            return (
                f"{pattern} goes through the link {'/'.join(parts[:depth])}. "
                "Put the rule on the link itself or on its real target."
            )
    return (
        f"{pattern} is not in the project. Fix the config: a typo here could "
        "leave the real path visible."
    )
