"""`coopedup run`, `run --shell` and `exec` (plan Phase 2 and section 3.4).

Everything that decides what the box can see happens here on the host, from
the config, at every start. Any problem stops the start (rule 1).
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from coopedup.config import CONFIG_PATH, Config, load_config
from coopedup.generator import GENERATED, project_files
from coopedup.patterns import Plan, PlanError, build_plan
from coopedup.tripwire import changes, report, snapshot

# Root needs these for the firewall (NET_ADMIN, NET_RAW as in the reference),
# to switch to uid 1000 (SETUID, SETGID) and to empty the bounding set on the
# way (SETPCAP: prctl(2) PR_CAPBSET_DROP). The agent keeps none of them.
CAPS = ("NET_ADMIN", "NET_RAW", "SETUID", "SETGID", "SETPCAP")
PLAN_IN_BOX = "/etc/coopedup/mounts.tsv"
# "exec" explicitly: Docker's --tmpfs may default to noexec
NODE = "uid=1000,gid=1000,mode=0755,exec"


def project_id(project: Path) -> str:
    name = re.sub(r"[^a-z0-9_.-]+", "-", project.name.lower()).strip("-._") or "project"
    digest = hashlib.sha256(str(project).encode()).hexdigest()[:8]
    return f"{name}-{digest}"


def state_dir(project: Path) -> Path:
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "coopedup" / project_id(project)


def image_tag(project: Path, files: dict[str, str]) -> str:
    """Cached by a hash of the generated files: same files, same image."""
    digest = hashlib.sha256()
    for rel in sorted(files):
        if rel.startswith(f"{GENERATED}/"):
            digest.update(rel.encode() + b"\0" + files[rel].encode() + b"\0")
    return f"coopedup-{project_id(project)}:{digest.hexdigest()[:12]}"


def check_up_to_date(project: Path) -> dict[str, str]:
    """Refuse to start when the files on disk don't match the config."""
    if not (project / CONFIG_PATH).exists():
        raise PlanError("no .coopedup/config.json yet. Run 'coopedup generate' first.")
    files = project_files(project)
    stale = [
        rel
        for rel, content in files.items()
        if not (project / rel).exists()
        or (project / rel).read_text(encoding="utf-8") != content
    ]
    if stale:
        raise PlanError(
            "these files don't match the config: "
            + ", ".join(stale)
            + ". Run 'coopedup generate' first."
        )
    return files


def plan_tsv(plan: Plan) -> str:
    return "".join(f"{m.access}\t{m.path}\n" for m in plan.mounts)


def docker_run_args(
    *,
    project: Path,
    config: Config,
    plan: Plan,
    image: str,
    plan_file: Path,
    mode: str,
    extra: list[str],
    tty: bool,
    git_identity: dict[str, str],
    pass_env: tuple[str, ...] = (),
) -> list[str]:
    """The `docker run` arguments, after `docker`. Never --privileged, never
    the Docker socket, never the host network (rule 5)."""
    args = ["run", "--rm", "-i", *(["-t"] if tty else [])]
    args += ["--cap-drop", "ALL"]
    for cap in CAPS:
        args += ["--cap-add", cap]
    args += [
        "--security-opt",
        "no-new-privileges",
        "--read-only",
        "--hostname",
        "coopedup",
    ]
    args += ["--tmpfs", "/tmp:mode=1777,exec", "--tmpfs", "/run:mode=0755"]  # noqa: S108 (in the box)
    args += ["--tmpfs", f"/home/node:{NODE}"]
    volume = f"coopedup-{config.agent}-{project_id(project)}"
    args += ["--mount", f"type=volume,source={volume},target=/home/node/.claude"]
    args += ["--mount", _bind(plan_file, PLAN_IN_BOX, readonly=True)]

    if config.mode == "open":
        args += ["--mount", _bind(project, "/workspace", readonly=False)]
    else:  # sealed: an empty workspace; new top-level files are lost on stop
        args += ["--tmpfs", f"/workspace:{NODE}"]
    for m in plan.mounts:
        source, target = project / m.path, f"/workspace/{m.path}"
        if m.access == "hidden":
            if m.is_dir:  # root-owned and read-only for uid 1000
                args += ["--tmpfs", _tmpfs(target, "mode=0555")]
            else:
                args += ["--mount", _bind(Path("/dev/null"), target, readonly=True)]
        elif m.access == "scratch":
            args += ["--tmpfs", _tmpfs(target, NODE)]
        else:
            args += ["--mount", _bind(source, target, readonly=m.access == "read-only")]

    for name in (*config.secret_env, *pass_env):  # docker reads the values from
        args += ["-e", name]  # our environment, so they never appear in argv
    for name, value in git_identity.items():
        args += ["-e", f"{name}={value}"]
    return [*args, image, mode, *extra]


@dataclass(frozen=True)
class Box:
    """A box ready to start: `[docker, *args]` starts it."""

    docker: str
    args: list[str]
    project: Path
    config: Config
    plan: Plan


def prepare(
    project: Path, mode: str, extra: list[str], *, pass_env: tuple[str, ...] = ()
) -> Box:
    """All fail-closed checks, then the image and the arguments (rule 1).

    ``pass_env`` names more variables to pass in from our environment.
    """
    project = project.resolve()
    files = check_up_to_date(project)
    config = load_config(project / CONFIG_PATH)
    plan = build_plan(project, config)
    for note in plan.notes:
        print(f"coopedup: note: {note}")
    missing = [n for n in config.secret_env if n not in os.environ]
    if missing:
        raise PlanError(
            f"secret {missing[0]} is not set in your environment "
            f"(export it before starting, or remove it from the config)"
        )
    docker = shutil.which("docker")
    if docker is None:
        raise PlanError("Docker is not installed. Run 'coopedup doctor' for help.")

    image = image_tag(project, files)
    if subprocess.run(
        [docker, "image", "inspect", image], capture_output=True, check=False
    ).returncode:
        print(f"coopedup: building {image} (only the first time after a change)...")
        context = project / GENERATED  # rule 4: never the project root
        if subprocess.run([docker, "build", "-t", image, str(context)]).returncode:
            raise PlanError("the image build failed (see above); the box did not start")

    state = state_dir(project)
    state.mkdir(parents=True, exist_ok=True)
    plan_file = state / "mounts.tsv"
    plan_file.write_text(plan_tsv(plan), encoding="utf-8")

    args = docker_run_args(
        project=project,
        config=config,
        plan=plan,
        image=image,
        plan_file=plan_file,
        mode=mode,
        extra=extra,
        tty=sys.stdin.isatty() and sys.stdout.isatty(),
        git_identity=git_identity(project),
        pass_env=pass_env,
    )
    return Box(docker, args, project, config, plan)


def run(project: Path, mode: str, extra: list[str]) -> int:
    box = prepare(project, mode, extra)
    before = snapshot(box.project)
    try:
        return subprocess.run([box.docker, *box.args]).returncode
    finally:
        sys.stdout.write(report(changes(before, snapshot(box.project))))


def git_identity(project: Path) -> dict[str, str]:
    """Only name and email from git; never ~/.gitconfig itself (plan 3.4)."""
    git = shutil.which("git")
    found: dict[str, str] = {}
    if git is None:
        return found
    for key, names in (
        ("user.name", ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME")),
        ("user.email", ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL")),
    ):
        result = subprocess.run(
            [git, "-C", str(project), "config", "--get", key],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            found.update(dict.fromkeys(names, result.stdout.strip()))
    return found


def _check_path(path: str, *, colon_ok: bool) -> None:
    bad = ",\t\n" + ("" if colon_ok else ":")
    if any(c in path for c in bad):
        what = "comma, tab or newline" if colon_ok else "comma, colon, tab or newline"
        raise PlanError(
            f"{path!r} contains a {what}, which Docker can't take in a mount. "
            "Rename it, or hide its parent folder."
        )


def _bind(source: Path, target: str, *, readonly: bool) -> str:
    _check_path(str(source), colon_ok=True)
    _check_path(target, colon_ok=True)
    return f"type=bind,source={source},target={target}" + (
        ",readonly" if readonly else ""
    )


def _tmpfs(target: str, options: str) -> str:
    _check_path(target, colon_ok=False)
    return f"{target}:{options}"
