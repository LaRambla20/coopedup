"""The items the user has already seen, to spot the ones added since.

coopedup keeps a list of the project's paths in its state folder (names
only, never contents: rule 7; outside the project: rule 8). An item that is
not on the list was added outside a box run: by the user, a download or a
`git pull`. Until the user decides, such an item is hidden in the box.

The list is written the first time, and at the end of every run (so files
the agent made are not "new" next time). Folders the box hides or replaces
are listed by name only, plus a "name/" mark: what's inside them is
unreachable anyway, and when the user opens one later, opening it is the
decision about its contents (so they are not "new").
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable
from pathlib import Path

from coopedup.generator import WRITABLE
from coopedup.patterns import Plan, PlanError

# JSON, not one name per line: a file name can hold a line break, and the
# agent could use one to slip a fake entry into the list.
FILE = "known.json"
LIMIT = 300  # more new items than this: review them on the page first


def listing(root: Path, plan: Plan) -> set[str]:
    """Every path in the project, without walking into hidden or scratch
    folders or through links."""
    skip = {m.path for m in plan.mounts if m.access in ("hidden", "scratch")}
    top = str(root.resolve())
    cut = len(top) + 1
    found: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(top):
        base = dirpath[cut:]
        keep = []
        for name in dirnames:
            rel = f"{base}/{name}" if base else name
            found.add(rel)
            if rel in skip:
                found.add(f"{rel}/")  # not looked inside
            else:
                keep.append(name)
        dirnames[:] = keep  # os.walk never follows links to folders
        found.update(f"{base}/{n}" if base else n for n in filenames)
    return found


def coopedups_own(rel: str) -> bool:
    """A file coopedup itself writes (rule 8), or a folder holding one: never
    "new". Anything else the user puts next to them still is."""
    return any(
        rel == w.rstrip("/")
        or (w.endswith("/") and rel.startswith(w))
        or w.startswith(rel + "/")
        for w in WRITABLE
    )


def new_items(known: set[str], current: Iterable[str], mode: str = "open") -> list[str]:
    """Paths not on the list whose parent is: a new folder is one item. In
    sealed mode the top level is hidden anyway: nothing to decide there."""

    def seen(rel: str) -> bool:
        return rel in known or coopedups_own(rel)

    return sorted(
        rel
        for rel in current
        if not rel.endswith("/")
        and not seen(rel)
        and ("/" not in rel or seen(parent := rel.rpartition("/")[0]))
        and not ("/" in rel and f"{parent}/" in known)  # opened since
        and not (mode == "sealed" and "/" not in rel)
    )


def load(state: Path) -> set[str] | None:
    """The list, or None if there is none yet. A damaged list fails closed:
    starting again would make every undecided item visible."""
    try:
        data = json.loads((state / FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except ValueError:
        data = None
    if not isinstance(data, list) or not all(isinstance(p, str) for p in data):
        raise PlanError(
            f"the list of files you've seen is damaged: {state / FILE}\n"
            "  In 'coopedup gui', give every confidential path a Hidden rule. Then\n"
            "  delete that file: the next run takes everything else as seen."
        )
    return set(data)


def save(state: Path, paths: Iterable[str]) -> None:
    state.mkdir(parents=True, exist_ok=True)
    tmp = state / f"{FILE}.tmp"
    tmp.write_text(json.dumps(sorted(paths), indent=0), encoding="utf-8")
    tmp.replace(state / FILE)  # never half a list
