"""`coopedup gui`: the local setup page (plan sections 5 and Phase 4).

Rule 6: listens on 127.0.0.1 only, on a random port; every data request
needs the random token from the printed URL; requests with a wrong Host or
Origin header are refused (DNS rebinding); no CORS headers are ever sent.
Rule 7: it reads names, sizes, types and link targets, never file contents.
All decisions come from the same code as the CLI; the page only displays.
"""

from __future__ import annotations

import difflib
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
import webbrowser
from collections.abc import Callable
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from coopedup import known
from coopedup.assets import read_asset, read_bytes
from coopedup.config import (
    CONFIG_PATH,
    REQUIRED_DOMAINS,
    Config,
    ConfigError,
    check_pattern,
    load_config,
    parse_config,
)
from coopedup.doctor import collect, evaluate
from coopedup.generator import (
    ACCESS_WORDS,
    GenerateError,
    check_writable,
    project_files,
)
from coopedup.live import follow, list_sessions, sessions_dir
from coopedup.patterns import (
    PROTECTED,
    PlanError,
    build_plan,
    could_be_protected,
    expand,
    match,
)
from coopedup.runner import state_dir
from coopedup.scanner import scan

SESSION_ID = re.compile(r"[0-9]{8}-[0-9]{6}")
TOKEN_HEADER = "X-Coopedup-Token"  # noqa: S105 (a header name)
MAX_BODY = 1 << 20
STATIC = {
    "/app.js": ("web/app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("web/style.css", "text/css; charset=utf-8"),
}
# Common extra domains, offered as switches in the cloud.
DOMAIN_GROUPS = {
    "Python packages": ["pypi.org", "files.pythonhosted.org"],
    "npm packages": ["registry.npmjs.org"],
    "GitHub": [
        "github.com",
        "api.github.com",
        "codeload.github.com",
        "objects.githubusercontent.com",
    ],
}
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; "
        "base-uri 'none'; form-action 'none'"
    ),
}


class GuiServer(ThreadingHTTPServer):
    def __init__(
        self,
        project: Path,
        live: Path | None = None,
        start: threading.Event | None = None,
        starts: str = "agent",
    ) -> None:
        super().__init__(("127.0.0.1", 0), Handler)
        self.project = project.resolve()
        self.token = secrets.token_urlsafe(32)
        self.paths: list[str] = []  # from the last scan, for previews
        self.live = live  # the session `coopedup run` is recording, if any
        self.state = state_dir(self.project)
        self.new: list[str] = []  # added since the last run, not decided yet
        self.unreviewed = False  # no list of seen files when the page loaded
        # Set by the page's "Save and start": `coopedup run` is waiting on it.
        self.start_event = start
        self.starts = starts  # what that starts: "agent" or "shell"
        self.closed = threading.Event()  # set by the page's Close button
        # What the run left to look at (rule 12b). In memory only, never saved.
        self.report: dict[str, Any] | None = None
        self.report_ready = threading.Event()
        self.listeners: list[threading.Event] = []  # each set once told

    def go_live(self, session: Path) -> None:
        """The agent started: the page switches to the live view."""
        self.live = session

    def publish(self, report: dict[str, Any]) -> None:
        """The run ended: tell every open page before `coopedup run` exits."""
        self.report = report
        self.report_ready.set()
        deadline = time.monotonic() + 2
        for told in list(self.listeners):
            told.wait(max(0, deadline - time.monotonic()))

    @property
    def port(self) -> int:
        return int(self.server_address[1])

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/?token={self.token}"


class Handler(BaseHTTPRequestHandler):
    server: GuiServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        pass  # no request log in the terminal

    # ---- rule 6 ----

    def _guard(self, *, token: bool) -> bool:
        hosts = {f"127.0.0.1:{self.server.port}", f"localhost:{self.server.port}"}
        if self.headers.get("Host") not in hosts:
            return self._refuse("wrong Host header")
        origin = self.headers.get("Origin")
        if origin is not None and origin not in {f"http://{h}" for h in hosts}:
            return self._refuse("wrong Origin header")
        if token:
            given = self.headers.get(TOKEN_HEADER) or "".join(
                parse_qs(urlparse(self.path).query).get("token", [])
            )
            if not hmac.compare_digest(given.encode(), self.server.token.encode()):
                return self._refuse(
                    "missing or wrong token: open the link "
                    "coopedup printed in your terminal"
                )
        return True

    def _refuse(self, why: str) -> bool:
        self._send(HTTPStatus.FORBIDDEN, why.encode(), "text/plain; charset=utf-8")
        return False

    def _send(self, status: HTTPStatus, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _stream(self, session_id: str) -> None:
        """A session's events as Server-Sent Events: all so far, then new ones
        until the session ends."""
        folder = sessions_dir(self.server.state) / session_id
        if not SESSION_ID.fullmatch(session_id) or not folder.is_dir():
            self._send(HTTPStatus.NOT_FOUND, b"no such session", "text/plain")
            return
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream")
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        self.end_headers()
        try:
            for line in follow(folder):
                self.wfile.write(f"data: {line}\n\n".encode())
                self.wfile.flush()
            self.wfile.write(b"event: end\ndata: {}\n\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass  # the page was closed

    def _report(self) -> None:
        """One event, when the run ends with something to look at."""
        told = threading.Event()
        self.server.listeners.append(told)
        try:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream")
            for name, value in SECURITY_HEADERS.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.flush()
            self.server.report_ready.wait()
            self.wfile.write(f"data: {json.dumps(self.server.report)}\n\n".encode())
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass  # the page was closed
        finally:
            told.set()

    def _json(self, data: object, status: HTTPStatus = HTTPStatus.OK) -> None:
        self._send(status, json.dumps(data).encode(), "application/json")

    # ---- requests ----

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path in STATIC:  # program files, no project data: no token needed
            if self._guard(token=False):
                name, kind = STATIC[path]
                self._send(HTTPStatus.OK, read_bytes(name), kind)
        elif path == "/":
            if self._guard(token=True):
                page = read_asset("web/index.html")
                self._send(HTTPStatus.OK, page.encode(), "text/html; charset=utf-8")
        elif path == "/api/state":
            if self._guard(token=True):
                self._answer(state, None)
        elif path == "/api/ping":  # the page checks we're still running
            if self._guard(token=True):
                live = self.server.live
                self._json({"ok": True, "live": live.name if live else None})
        elif path == "/api/sessions":
            if self._guard(token=True):
                self._json({"sessions": list_sessions(self.server.state)})
        elif path == "/api/report":  # like /api/events, the token is in the URL
            if self._guard(token=True):
                self._report()
        elif path == "/api/events":  # the token comes in the URL: EventSource
            if self._guard(token=True):  # can't send headers
                self._stream(
                    parse_qs(urlparse(self.path).query).get("session", [""])[0]
                )
        elif self._guard(token=False):
            self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")

    def do_POST(self) -> None:  # noqa: N802
        if not self._guard(token=True):
            return
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            self._refuse("expected application/json")
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            self._refuse("request too large")
            return
        try:
            body = json.loads(self.rfile.read(length) or b"null")
        except json.JSONDecodeError:
            self._json({"error": "not valid JSON"}, HTTPStatus.BAD_REQUEST)
            return
        actions: dict[str, Callable[[GuiServer, object], Any]] = {
            "/api/preview": preview,
            "/api/save": save,
            "/api/start": start,
            "/api/expand": count,
            "/api/close": close,
        }
        action = actions.get(urlparse(self.path).path)
        if action is None:
            self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")
            return
        self._answer(action, body)

    def _answer(self, action: Callable[[GuiServer, object], Any], body: object) -> None:
        """Run an action; every failure becomes a readable error, never a
        dropped connection."""
        try:
            result = action(self.server, body)
        except (ConfigError, PlanError, GenerateError) as e:
            self._json({"error": str(e)})
        except Exception as e:  # noqa: BLE001 (show the page something useful)
            self._json(
                {"error": f"unexpected problem: {e}"}, HTTPStatus.INTERNAL_SERVER_ERROR
            )
        else:
            self._json(result)


# ---- what the page asks for ----


def state(server: GuiServer, _body: object = None) -> dict[str, Any]:
    project = server.project
    config_file = project / CONFIG_PATH
    config, config_error = Config(), None
    if config_file.exists():
        try:
            config = load_config(config_file)
        except ConfigError as e:  # show it and start fresh; saving shows a diff
            config_error = str(e)
    entries = scan(project)
    server.paths = [e.path for e in entries]
    server.new = _new_items(server, config)
    server.unreviewed = known.load(server.state) is None
    return {
        "project": str(project),
        "configExists": config_file.exists(),
        "configError": config_error,
        "config": config.to_dict(),
        "entries": [asdict(e) for e in entries],
        "doctor": [asdict(c) for c in evaluate(collect())],
        "requiredDomains": list(REQUIRED_DOMAINS[config.agent]),
        "groups": DOMAIN_GROUPS,
        "accessWords": ACCESS_WORDS,
        "live": server.live.name if server.live else None,
        "new": server.new,
        "unreviewed": server.unreviewed,
        "starts": server.starts,
        "canStart": server.start_event is not None and server.live is None,
        "sessions": list_sessions(server.state),
    }


def preview(server: GuiServer, body: object) -> dict[str, Any]:
    """What a config would do, without writing anything."""
    config_body, visible = _unpack(server, body)
    config = parse_config(config_body)
    plan = build_plan(
        server.project,
        config,
        explain=server.paths,
        new=[n for n in server.new if n not in visible],
    )
    files = project_files(server.project, config)
    diffs, changed = [], []
    for rel, new in files.items():
        check_writable(rel)
        path = server.project / rel
        old = path.read_text(encoding="utf-8") if path.exists() else None
        if old != new:
            changed.append(rel)
            diffs.append(
                "".join(
                    difflib.unified_diff(
                        (old or "").splitlines(keepends=True),
                        new.splitlines(keepends=True),
                        fromfile=f"a/{rel}" if old is not None else "/dev/null",
                        tofile=f"b/{rel}",
                    )
                )
            )
    return {
        "access": {rel: [acc, rule] for rel, acc, rule in plan.explained},
        "protected": {
            rel: why for rel in server.paths if (why := _reason(rel)) is not None
        },
        "notes": list(plan.notes),
        "changed": changed,
        "diff": "".join(diffs),
        "domains": list(config.domains),
    }


def save(server: GuiServer, body: object) -> dict[str, Any]:
    """Write the config and the generated files (the page showed the diff).
    New items the user decided on become known."""
    config_body, visible = _unpack(server, body)
    config = parse_config(config_body)
    build_plan(server.project, config)  # fail closed before writing anything
    written = []
    for rel, new in project_files(server.project, config).items():
        check_writable(rel)
        path = server.project / rel
        if not path.exists() or path.read_text(encoding="utf-8") != new:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(new, encoding="utf-8")
            written.append(rel)
    _remember(server, config, visible)
    return {"written": written, "new": server.new}


def start(server: GuiServer, body: object) -> dict[str, Any]:
    """The page's "Save and start the agent": save, then `coopedup run` goes on."""
    if server.start_event is None or server.live is not None:
        raise ConfigError("this page wasn't opened by 'coopedup run'")
    result = save(server, body)
    server.start_event.set()
    return result


def _unpack(server: GuiServer, body: object) -> tuple[object, list[str]]:
    """The page sends {config, visible}: the config, and the new items the
    user made visible. A bare config means none (the CLI tests send that)."""
    if not (isinstance(body, dict) and "config" in body):
        return body, []
    visible = body.get("visible", [])
    if not isinstance(visible, list) or not all(v in server.new for v in visible):
        raise ConfigError("visible: only items listed as new can be made visible")
    return body["config"], visible


def _new_items(server: GuiServer, config: Config) -> list[str]:
    """Items added since the last run (known.py), for the "New" tags."""
    seen = known.load(server.state)
    if seen is None:
        return []  # nothing to compare with: saving takes what's shown as seen
    try:
        plan = build_plan(server.project, config)
    except PlanError:
        return []  # the page shows that error; nothing to hide without a plan
    return known.new_items(seen, known.listing(server.project, plan), config.mode)


def _remember(server: GuiServer, config: Config, visible: list[str]) -> None:
    """Made visible, or named by a rule: decided, so known from now on, with
    everything inside. The rest stays new (and hidden). Without a list, what
    the page showed is the list; anything added meanwhile is new."""
    if server.unreviewed:
        shown = set(server.paths)
        found = known.listing(server.project, build_plan(server.project, config))
        known.save(server.state, (p for p in found if p.rstrip("/") in shown))
        server.unreviewed = False
        return
    seen = known.load(server.state)
    if seen is None or not server.new:
        return
    undecided = [
        n
        for n in server.new
        if n not in visible and not any(match(r.pattern, n) for r in config.paths)
    ]
    decided = set(server.new) - set(undecided)
    plan = build_plan(server.project, config, new=undecided)
    for rel in known.listing(server.project, plan):
        top = rel
        while top not in decided and "/" in top:
            top = top.rpartition("/")[0]
        if top in decided:
            seen.add(rel)
    known.save(server.state, seen)
    server.new = undecided


def count(server: GuiServer, body: object) -> dict[str, Any]:
    """How many paths each wildcard pattern matches right now."""
    if not isinstance(body, list) or len(body) > 50:
        raise ConfigError("expected a list of up to 50 patterns")
    return {
        "counts": {
            check_pattern(p, "pattern"): len(expand(server.project, str(p)))
            for p in body
        }
    }


def close(server: GuiServer, _body: object = None) -> dict[str, Any]:
    """The page's Close button: answer first, then stop the server."""
    server.closed.set()
    threading.Thread(target=server.shutdown, daemon=True).start()
    return {"closed": True}


def _reason(rel: str) -> str | None:
    if not could_be_protected(rel):  # skips nearly every path, fast
        return None
    for pattern, reason in PROTECTED:
        if match(pattern, rel):
            return reason
    return None


def _open_quietly(url: str) -> None:
    """Open the browser without letting its own log lines into our terminal
    (Chrome prints alarming but harmless messages when handed a link)."""
    sys.stdout.flush()
    sys.stderr.flush()
    saved = os.dup(1), os.dup(2)
    null = os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(null, 1)
        os.dup2(null, 2)
        webbrowser.open(url)
    finally:
        os.dup2(saved[0], 1)
        os.dup2(saved[1], 2)
        for fd in (*saved, null):
            os.close(fd)


def gui(project: Path, *, open_browser: bool) -> int:
    server = GuiServer(project)
    print(f"coopedup: the setup page is at\n  {server.url}")
    print("Only this computer can open it. Press Ctrl+C here to stop.", flush=True)
    if open_browser:
        _open_quietly(server.url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        server.server_close()
    print("coopedup: the setup page is closed.")
    return 0
