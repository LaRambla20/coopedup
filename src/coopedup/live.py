"""Live view, host side: sessions and their event logs (plan section 3.5).

Each run gets a folder ~/.local/state/coopedup/<project-id>/sessions/<time>/
with meta.json (what the box looked like) and events.jsonl. The monitor in
the box writes events to a folder only root can open there; `Recorder`
copies them out with `docker exec` (root in the box), checks each line, and
labels file events with the access the box gives that path, so a session
can be replayed later exactly as it was.
"""

from __future__ import annotations

import json
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from coopedup.patterns import Plan

EVENTS_IN_BOX = "/run/coopedup/events.jsonl"
KINDS = {"file", "dns", "tool", "warning", "start"}
SOURCES = {"observed", "reported", "system"}


def sessions_dir(state: Path) -> Path:
    return state / "sessions"


def new_session(
    state: Path, *, mode: str, project_mode: str, plan: Plan, domains: tuple[str, ...]
) -> Path:
    folder = sessions_dir(state) / time.strftime("%Y%m%d-%H%M%S")
    folder.mkdir(parents=True, exist_ok=True)
    meta = {
        "version": 1,
        "started": time.time(),
        "mode": mode,
        "projectMode": project_mode,
        "mounts": [[m.path, m.access] for m in plan.mounts],
        "domains": list(domains),
    }
    (folder / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    (folder / "events.jsonl").touch()
    return folder


def end_session(folder: Path) -> None:
    meta = read_meta(folder)
    meta["ended"] = time.time()
    (folder / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")


def read_meta(folder: Path) -> dict[str, Any]:
    data = json.loads((folder / "meta.json").read_text())
    if not isinstance(data, dict):
        raise ValueError("meta.json is not an object")
    return data


def list_sessions(state: Path) -> list[dict[str, Any]]:
    """Newest first: id, start, end (or None while running), event count."""
    found: list[dict[str, Any]] = []
    folder = sessions_dir(state)
    if not folder.is_dir():
        return found
    for session in sorted(folder.iterdir(), reverse=True):
        try:
            meta = read_meta(session)
        except (OSError, ValueError):
            continue
        with (session / "events.jsonl").open() as f:
            count = sum(1 for _ in f)
        found.append(
            {
                "id": session.name,
                "started": meta.get("started"),
                "ended": meta.get("ended"),
                "mode": meta.get("mode"),
                "events": count,
            }
        )
    return found


def access_at(path: str, mounts: list[list[str]], project_mode: str) -> str | None:
    """What the box gives `path`: the nearest planned mount at or above it,
    else read & write (the project's own mount, in both modes). In sealed
    mode that's only a top-level item that appeared after the start."""
    best, best_len = None, -1
    for mount, access in mounts:
        if (path == mount or path.startswith(mount + "/")) and len(mount) > best_len:
            best, best_len = access, len(mount)
    if best is not None:
        return best
    return "read-write"


def clean(line: str, meta: dict[str, Any]) -> dict[str, Any] | None:
    """Check one line from the box and label it; None if it's not an event."""
    try:
        event = json.loads(line)
    except ValueError:
        return None
    if (
        not isinstance(event, dict)
        or event.get("kind") not in KINDS
        or event.get("src") not in SOURCES
        or not isinstance(event.get("t"), int | float)
    ):
        return None
    if event["kind"] == "file":
        path = event.get("path")
        if not isinstance(path, str):
            return None
        access = access_at(path, meta["mounts"], meta["projectMode"])
        event["access"] = access
        event["wall"] = access == "hidden"
    elif event["kind"] == "dns":
        event["wall"] = event.get("allowed") is False
    elif event["kind"] == "tool":
        event["wall"] = event.get("phase") == "failed"
    return event


class Recorder(threading.Thread):
    """Copies the box's events into the session, until the box stops."""

    def __init__(self, docker: str, container: str, folder: Path) -> None:
        super().__init__(daemon=True)
        self.docker, self.container, self.folder = docker, container, folder
        self.meta = read_meta(folder)
        self.process: subprocess.Popen[str] | None = None
        self.stopped = threading.Event()

    def run(self) -> None:
        # The box needs a moment to start; then follow the log until it stops.
        while not self.stopped.is_set():
            self.process = subprocess.Popen(
                [
                    self.docker,
                    "exec",
                    self.container,
                    "tail",
                    "-n",
                    "+1",
                    "-F",
                    EVENTS_IN_BOX,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            got_any = False
            with (self.folder / "events.jsonl").open("a") as out:
                for line in self.process.stdout or ():
                    got_any = True
                    event = clean(line, self.meta)
                    if event is not None:
                        out.write(json.dumps(event, separators=(",", ":")) + "\n")
                        out.flush()
            self.process.wait()
            if got_any:
                return  # the box stopped
            time.sleep(0.5)

    def stop(self) -> None:
        self.stopped.set()
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()


def follow(folder: Path, *, poll: float = 0.3) -> Iterator[str]:
    """Every line of a session's log, then new ones until the session ends."""
    with (folder / "events.jsonl").open() as f:
        while True:
            line = f.readline()
            if line:
                yield line.rstrip("\n")
                continue
            if "ended" in read_meta(folder):
                for rest in f:  # anything written just before the end
                    yield rest.rstrip("\n")
                return
            time.sleep(poll)
