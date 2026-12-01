"""`coopedup doctor`: check the host and print the exact fix for each problem."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

INOTIFY = Path("/proc/sys/fs/inotify/max_user_watches")
MIN_WATCHES = 65536


@dataclass(frozen=True)
class Facts:
    docker: bool
    docker_error: str | None  # None: the daemon answered
    git: bool
    uid: int | None  # None on systems without uids
    watches: int | None  # None when unknown


@dataclass(frozen=True)
class Check:
    ok: bool
    required: bool
    what: str
    fix: str = ""


def collect() -> Facts:
    docker = shutil.which("docker")
    error: str | None = "not installed"
    if docker:
        try:  # a stuck Docker must not hang `doctor` or the setup page's load
            result = subprocess.run(
                [docker, "info", "--format", "{{.ServerVersion}}"],
                capture_output=True,
                text=True,
                check=False,
                timeout=15,
            )
            error = None if result.returncode == 0 else (result.stderr or result.stdout)
        except subprocess.TimeoutExpired:
            error = "Docker did not answer within 15 seconds"
    try:
        watches: int | None = int(INOTIFY.read_text())
    except (OSError, ValueError):
        watches = None
    return Facts(
        docker=docker is not None,
        docker_error=error,
        git=shutil.which("git") is not None,
        uid=os.getuid() if hasattr(os, "getuid") else None,
        watches=watches,
    )


def evaluate(f: Facts) -> list[Check]:
    checks = [
        Check(f.docker, True, "Docker is installed", "sudo apt install -y docker.io"),
    ]
    if f.docker:
        denied = (
            f.docker_error is not None and "permission denied" in f.docker_error.lower()
        )
        checks.append(
            Check(
                f.docker_error is None,
                True,
                "Docker is running and you may use it",
                "sudo usermod -aG docker $USER   (then log out and back in)"
                if denied
                else "sudo systemctl enable --now docker",
            )
        )
    checks.append(Check(f.git, True, "git is installed", "sudo apt install -y git"))
    if f.uid is not None:
        checks.append(
            Check(
                f.uid == 1000,
                False,
                "your user id is 1000, like the agent's",
                f"yours is {f.uid}: files the agent creates will get a different owner",
            )
        )
    if f.watches is not None:
        checks.append(
            Check(
                f.watches >= MIN_WATCHES,
                False,
                f"the file-watch limit is at least {MIN_WATCHES} (for the live view)",
                "sudo sysctl fs.inotify.max_user_watches=524288",
            )
        )
    return checks


def doctor() -> int:
    failed = False
    for c in evaluate(collect()):
        mark = "✅" if c.ok else ("❌" if c.required else "⚠️ ")
        print(f"{mark} {c.what}")
        if not c.ok:
            print(f"     fix: {c.fix}")
            failed |= c.required
    return 1 if failed else 0
