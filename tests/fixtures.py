"""A fixture project that recreates the reference case (plan Phase 1).

project/
  data -> ../outside-data     a link to a folder outside the project
  trials/t1/third_party/msgs/  several trials with third-party messages
  trials/t2/third_party/msgs/
  trials/t1/run.py
  results/r1/out.csv
  src/main.py, src/sub/util.py
  docs/guide.md
  .env
"""

from __future__ import annotations

from pathlib import Path


def make_reference_project(base: Path) -> Path:
    outside = base / "outside-data"
    outside.mkdir()
    (outside / "secret.csv").write_text("x\n")
    root = base / "project"
    for rel in (
        "trials/t1/third_party/msgs/m1.txt",
        "trials/t2/third_party/msgs/m2.txt",
        "trials/t1/run.py",
        "results/r1/out.csv",
        "src/main.py",
        "src/sub/util.py",
        "docs/guide.md",
        ".env",
    ):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("content\n")
    (root / "data").symlink_to("../outside-data")
    return root
