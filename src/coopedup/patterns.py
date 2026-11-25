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

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from coopedup.config import ACCESS_LEVELS, Config, PathRule

RESTRICTIVENESS = {a: len(ACCESS_LEVELS) - i for i, a in enumerate(ACCESS_LEVELS)}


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


def build_plan(root: Path, config: Config) -> Plan:
    """Turn the config into the list of mounts for this run. Fails closed."""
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

    def rule_access(rel: str) -> str | None:
        rule = winning_rule(rel, matches)
        return rule.access if rule else base

    # A hidden link that points inside the project still leads to its target
    # in the box, so the real target is hidden too (as in the reference).
    forced_hidden = {
        target
        for rel in matches
        if (root / rel).is_symlink() and rule_access(rel) == "hidden"
        if (target := _target_inside(root, root / rel))
    }

    def access(rel: str) -> str | None:
        if not rel:
            return base
        parts = rel.split("/")
        for depth in range(1, len(parts) + 1):
            if "/".join(parts[:depth]) in forced_hidden:
                return "hidden"
        return rule_access(rel)

    mounts: list[Mount] = []
    for rel in sorted(matches.keys() | forced_hidden, key=lambda r: (r.count("/"), r)):
        path = root / rel
        here = access(rel)
        if path.is_symlink():
            notes.extend(_link(root, rel, path, here, explicit=rel in matches))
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
    return Plan(tuple(mounts), tuple(notes))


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
