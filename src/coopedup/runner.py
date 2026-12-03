"""`coopedup run`, `run --shell` and `exec` (plan Phase 2 and section 3.4).

Everything that decides what the box can see happens here on the host, from
the config, at every start. Any problem stops the start (rule 1).
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import select
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from coopedup import known
from coopedup.config import CONFIG_PATH, Config, load_config
from coopedup.generator import GENERATED, project_files
from coopedup.live import Recorder, end_session, new_session
from coopedup.patterns import Plan, PlanError, build_plan
from coopedup.tripwire import (
    changes,
    diff_report,
    read_texts,
    report,
    snapshot,
    text_diff,
)

# Root needs these for the firewall (NET_ADMIN, NET_RAW as in the reference),
# to run the box's DNS server on port 53 (NET_BIND_SERVICE), to switch to
# uid 1000 (SETUID, SETGID) and to empty the bounding set on the way
# (SETPCAP: prctl(2) PR_CAPBSET_DROP). The agent keeps none of them.
# Root's only, before the drop: the agent gets none (entrypoint.sh empties
# its bounding set, and verify checks it). KILL: root may signal a process of
# another user only with it (kill(2)), and tini (--init) forwards signals such
# as a terminal resize to the agent, which runs as uid 1000. Without it tini
# stops with "Operation not permitted" and takes the box down.
CAPS = (
    "NET_ADMIN",
    "NET_RAW",
    "NET_BIND_SERVICE",
    "SETUID",
    "SETGID",
    "SETPCAP",
    "KILL",
)
UPSTREAM_IN_BOX = "/etc/coopedup/upstream-dns.txt"
# Docker's own fallback when the computer has no usable DNS server listed.
DOCKER_FALLBACK_DNS = ("8.8.8.8", "8.8.4.4")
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


def login_volume(agent: str, project: Path) -> str:
    return f"coopedup-{agent}-{project_id(project)}"


def image_tag(project: Path, files: dict[str, str]) -> str:
    """Cached by a hash of the generated files: same files, same image."""
    digest = hashlib.sha256()
    for rel in sorted(files):
        if rel.startswith(f"{GENERATED}/"):
            digest.update(rel.encode() + b"\0" + files[rel].encode() + b"\0")
    return f"coopedup-{project_id(project)}:{digest.hexdigest()[:12]}"


def remove_old_images(docker: str, image: str) -> None:
    """Remove this project's images from earlier builds, so they don't pile up.
    Docker refuses to remove one a container still uses; that one stays."""
    repo = image.split(":")[0]
    listed = subprocess.run(
        [docker, "image", "ls", repo, "--format", "{{.Repository}}:{{.Tag}}"],
        capture_output=True,
        text=True,
        check=False,
    )
    old = [tag for tag in listed.stdout.split() if tag != image]
    if old:
        subprocess.run([docker, "image", "rm", *old], capture_output=True, check=False)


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
    dns_file: Path,
    mode: str,
    extra: list[str],
    tty: bool,
    git_identity: dict[str, str],
    pass_env: tuple[str, ...] = (),
    name: str | None = None,
) -> list[str]:
    """The `docker run` arguments, after `docker`. Never --privileged, never
    the Docker socket, never the host network (rule 5)."""
    args = ["run", "--rm", "-i", *(["-t"] if tty else [])]
    args += ["--init"]  # a tiny init reaps the monitor and other children
    if name:
        args += ["--name", name]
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
    volume = login_volume(config.agent, project)
    args += ["--mount", f"type=volume,source={volume},target=/home/node/.claude"]
    args += ["--mount", _bind(plan_file, PLAN_IN_BOX, readonly=True)]
    # The box's only DNS server is the monitor; it asks your real servers.
    args += ["--dns", "127.0.0.1"]
    args += ["--mount", _bind(dns_file, UPSTREAM_IN_BOX, readonly=True)]

    # Both modes: the whole project, then the plan's mounts on top of it.
    args += ["--mount", _bind(project, "/workspace", readonly=False)]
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
    name: str
    state: Path
    new: tuple[str, ...] = ()  # added since the last run: hidden this time


def prepare(
    project: Path, mode: str, extra: list[str], *, pass_env: tuple[str, ...] = ()
) -> Box:
    """All fail-closed checks, then the image and the arguments (rule 1).

    ``pass_env`` names more variables to pass in from our environment.
    """
    project = project.resolve()
    files = check_up_to_date(project)
    config = load_config(project / CONFIG_PATH)
    state = state_dir(project)
    plan = build_plan(project, config)
    new = new_since_last_run(project, state, plan, config.mode)
    if new:
        plan = build_plan(project, config, new=new)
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
        remove_old_images(docker, image)

    state.mkdir(parents=True, exist_ok=True)
    name = f"coopedup-{project_id(project)}-{secrets.token_hex(3)}"
    plan_file = state / "mounts.tsv"
    plan_file.write_text(plan_tsv(plan), encoding="utf-8")
    dns_file = state / "upstream-dns.txt"
    dns_file.write_text("".join(f"{s}\n" for s in host_dns_servers()), encoding="utf-8")

    args = docker_run_args(
        project=project,
        config=config,
        plan=plan,
        image=image,
        plan_file=plan_file,
        dns_file=dns_file,
        mode=mode,
        extra=extra,
        tty=sys.stdin.isatty() and sys.stdout.isatty(),
        git_identity=git_identity(project),
        pass_env=pass_env,
        name=name,
    )
    return Box(docker, args, project, config, plan, name, state, tuple(new))


def new_since_last_run(
    project: Path, state: Path, plan: Plan, mode: str = "open"
) -> list[str]:
    """Items added outside a box run, which the box hides until the user
    decides. Refuses if the user never saw the project (known.py)."""
    seen = known.require(state)
    new = known.new_items(seen, known.listing(project, plan), mode)
    if len(new) > known.LIMIT:
        raise PlanError(
            f"{len(new)} new items since the last run: too many to hide one by "
            "one. Look at them in 'coopedup gui' first."
        )
    if new:
        shown = "".join(f"\n  {rel}" for rel in new[:20])
        more = f"\n  ...and {len(new) - 20} more" if len(new) > 20 else ""
        print(
            f"coopedup: {len(new)} new item(s) since the last run, hidden in the "
            f"box for now:{shown}{more}\n"
            "  To give the agent access, open 'coopedup gui'."
        )
    return new


def remember_project(box: Box) -> None:
    """After a run: what's there now is known, except what's still undecided.
    Files the agent made are known from now on, so never hidden next time."""
    known.save(box.state, known.listing(box.project, box.plan) - set(box.new))


@dataclass
class Running:
    """A started box, the session it records, and the copier of its events."""

    process: subprocess.Popen[Any]
    session: Path
    recorder: Recorder

    def finish(self) -> None:
        self.recorder.join(timeout=3)  # the copy ends by itself when the box stops
        self.recorder.stop()
        end_session(self.session)


def start(box: Box, mode: str, **popen: Any) -> Running:
    """Start the box and record its events in a new session (plan 3.5)."""
    session = new_session(
        box.state,
        mode=mode,
        project_mode=box.config.mode,
        plan=box.plan,
        domains=box.config.domains,
    )
    process = subprocess.Popen([box.docker, *box.args], **popen)
    recorder = Recorder(box.docker, box.name, session)
    recorder.start()
    return Running(process, session, recorder)


def run(project: Path, mode: str, extra: list[str], *, live_page: bool = True) -> int:
    server = None
    try:
        try:
            box = prepare(project, mode, extra)
        except known.Unreviewed as e:
            if not (live_page and sys.stdin.isatty()):
                raise
            print(f"coopedup: {e}.", flush=True)
            server = start_setup_page(project.resolve(), mode)
            wait_for_start(server, typed=False)
            box = prepare(project, mode, extra)  # refuses if nothing was saved
        if server is None and box.new and live_page and sys.stdin.isatty():
            server = start_setup_page(box.project, mode)
            wait_for_start(server)
            if server.start_event.is_set():  # decided on the page: apply it
                box = prepare(project, mode, extra)
        before = snapshot(box.project)
        texts = read_texts(box.project, box.plan.unlocked)
        running = start(box, mode)
        try:
            if server is not None:
                server.go_live(running.session)
            elif live_page:
                server = start_live_page(box.project, running.session)
            return running.process.wait()
        finally:
            running.finish()
            remember_project(box)
            found = changes(before, snapshot(box.project))
            diff = text_diff(texts, read_texts(box.project, box.plan.unlocked))
            sys.stdout.write(report(found) + diff_report(diff))
            sys.stdout.flush()
            if server is not None and (found or diff):
                server.publish({"changes": found, "diff": diff})
    finally:
        if server is not None:
            server.shutdown()


def start_live_page(project: Path, session: Path) -> Any:
    """The setup page in live mode, in the background. Prints its link and opens
    it: the agent's full-screen display covers the link at once."""
    from coopedup.gui import GuiServer, _open_quietly  # the CLI works without

    server = GuiServer(project, live=session)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"coopedup: watch the agent live at {server.url}", flush=True)
    # Without a desktop, webbrowser may pick a text browser, which would take
    # the terminal away from the agent.
    desktop = os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    if desktop and sys.stdin.isatty():
        _open_quietly(server.url)
    return server


def start_setup_page(project: Path, mode: str) -> Any:
    """The page, to decide on new items; its start button sets the event.
    Once the agent runs, the same page becomes the live view."""
    from coopedup.gui import GuiServer, _open_quietly

    server = GuiServer(project, start=threading.Event(), starts=mode)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"coopedup: decide on the page:\n  {server.url}", flush=True)
    _open_quietly(server.url)
    return server


def wait_for_start(server: Any, *, typed: bool = True) -> None:
    """Until the page's start button (its Close button gives up), or `start`
    typed here (which keeps the new items hidden; not if `typed` is False).
    Nothing reads the keyboard after this returns, so the agent gets the
    terminal to itself."""
    if typed:
        print("  Click Review, then the start button; or type start and press")
        print("  Enter to start now with the new items hidden.", flush=True)
    else:
        print("  Click Review there, then the start button.", flush=True)
    while not server.start_event.is_set():
        if server.closed.is_set():
            raise PlanError("you closed the page, so the box did not start")
        ready, _, _ = select.select([sys.stdin], [], [], 0.3)
        if not ready:
            continue
        line = sys.stdin.readline()
        if not line or (typed and line.strip() == "start"):  # end of input: go
            return
        print(
            "coopedup: type start (or use the page)"
            if typed
            else "coopedup: use the page",
            flush=True,
        )


def host_dns_servers(
    files: tuple[Path, ...] = (
        Path("/etc/resolv.conf"),
        Path("/run/systemd/resolve/resolv.conf"),
    ),
) -> list[str]:
    """Your computer's DNS servers, chosen the way Docker chooses them for a
    box: the first file that lists a non-loopback IPv4 server (systemd-resolved
    puts 127.0.0.53 in the first one and the real servers in the second), else
    Docker's own fallback."""
    for path in files:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        servers = [
            parts[1]
            for line in lines
            if len(parts := line.split()) >= 2 and parts[0] == "nameserver"
            if re.fullmatch(r"[0-9]+(\.[0-9]+){3}", parts[1])
            and not parts[1].startswith("127.")
        ]
        if servers:
            return servers
    return list(DOCKER_FALLBACK_DNS)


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
