import http.client
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from coopedup import known
from coopedup.config import Config, PathRule
from coopedup.gui import TOKEN_HEADER, GuiServer
from coopedup.live import end_session, new_session
from coopedup.patterns import Plan, build_plan
from tests.fixtures import make_reference_project


class PageCase(unittest.TestCase):
    """A page server on the reference project, and helpers to call it."""

    def setUp(self) -> None:
        for name in ("collect", "evaluate"):  # the real ones ask Docker
            patch = mock.patch(f"coopedup.gui.{name}", return_value=[])
            patch.start()
            self.addCleanup(patch.stop)
        self.tmp = tempfile.TemporaryDirectory()
        # Sessions live in the state folder: keep them in the temp folder too
        env = mock.patch.dict(os.environ, {"XDG_STATE_HOME": f"{self.tmp.name}/state"})
        env.start()
        self.addCleanup(env.stop)
        self.root = make_reference_project(Path(self.tmp.name))
        self.server = GuiServer(self.root)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.host = f"127.0.0.1:{self.server.port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def request(
        self,
        method: str,
        path: str,
        body: object = None,
        *,
        token: str | None = "good",
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=10)
        all_headers = {"Host": self.host}
        if token == "good":
            all_headers[TOKEN_HEADER] = self.server.token
        elif token is not None:
            all_headers[TOKEN_HEADER] = token
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            all_headers["Content-Type"] = "application/json"
        all_headers.update(headers or {})
        conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        for name, value in all_headers.items():
            conn.putheader(name, value)
        conn.putheader("Content-Length", str(len(data or b"")))
        conn.endheaders(data)
        response = conn.getresponse()
        result = response.status, dict(response.getheaders()), response.read()
        conn.close()
        return result

    def json(self, method: str, path: str, body: object = None) -> Any:
        status, _, data = self.request(method, path, body)
        self.assertEqual(status, 200, data)
        return json.loads(data)


class GuiTest(PageCase):
    """Rule 6: local only, token, Host and Origin checks, no CORS."""

    # ---- rule 6 ----

    def test_listens_on_localhost_only(self) -> None:
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        self.assertNotEqual(self.server.port, 0)
        self.assertIn(self.server.token, self.server.url)

    def test_token_required(self) -> None:
        self.assertEqual(self.request("GET", "/api/state", token=None)[0], 403)
        self.assertEqual(self.request("GET", "/api/state", token="wrong")[0], 403)
        self.assertEqual(self.request("GET", "/", token=None)[0], 403)
        page = f"/?token={self.server.token}"
        self.assertEqual(self.request("GET", page, token=None)[0], 200)
        self.assertEqual(self.request("POST", "/api/save", {}, token=None)[0], 403)

    def test_wrong_host_is_refused(self) -> None:
        # DNS rebinding: an attacker's name pointing at 127.0.0.1
        headers = {"Host": f"evil.example:{self.server.port}"}
        self.assertEqual(self.request("GET", "/api/state", headers=headers)[0], 403)
        self.assertEqual(self.request("GET", "/app.js", headers=headers)[0], 403)

    def test_wrong_origin_is_refused(self) -> None:
        headers = {"Origin": "http://evil.example"}
        status = self.request(
            "POST", "/api/preview", Config().to_dict(), headers=headers
        )
        self.assertEqual(status[0], 403)
        good = {"Origin": f"http://{self.host}"}
        status = self.request("POST", "/api/preview", Config().to_dict(), headers=good)
        self.assertEqual(status[0], 200)

    def test_no_cors_headers(self) -> None:
        for path in ("/api/state", "/app.js"):
            _, headers, _ = self.request(
                "GET", path, headers={"Origin": f"http://{self.host}"}
            )
            self.assertFalse(
                any(h.lower().startswith("access-control") for h in headers)
            )
        status, headers, _ = self.request("OPTIONS", "/api/save")
        self.assertNotEqual(status, 200)
        self.assertFalse(any(h.lower().startswith("access-control") for h in headers))

    def test_post_needs_json(self) -> None:
        status, _, _ = self.request(
            "POST", "/api/save", None, headers={"Content-Type": "text/plain"}
        )
        self.assertEqual(status, 403)

    def test_static_files_and_security_headers(self) -> None:
        status, headers, body = self.request("GET", "/app.js", token=None)
        self.assertEqual(status, 200)
        self.assertIn(b"textContent", body)
        self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_every_allowed_site_is_listed(self) -> None:
        script = self.request("GET", "/app.js", token=None)[2].decode()
        found = re.search(r"^function singleSites.*?^}", script, re.M | re.S)
        assert found is not None
        calls = (
            "const g = {py: ['a', 'b']};"
            "console.log(JSON.stringify([singleSites(['a', 'x'], g),"
            " singleSites(['a', 'b', 'x'], g)]))"
        )
        out = subprocess.run(
            [str(shutil.which("node")), "-e", found[0] + calls],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        # half a group: listed by itself; a whole group: its switch shows it
        self.assertEqual(json.loads(out), [["a", "x"], ["x"]])

    def test_no_product_logos_ship(self) -> None:
        # A generic agent symbol is drawn in the page; no third-party logos.
        status, _, _ = self.request("GET", "/images/claude-code-logo.png", token=None)
        self.assertEqual(status, 404)
        web = Path(__file__).parent.parent / "src" / "coopedup" / "web"
        self.assertEqual(
            [p for p in web.rglob("*") if p.suffix in (".png", ".svg")], []
        )

    def test_ping_needs_the_token(self) -> None:
        self.assertEqual(self.json("GET", "/api/ping"), {"ok": True, "live": None})
        self.assertEqual(self.request("GET", "/api/ping", token=None)[0], 403)

    def test_close_stops_the_server(self) -> None:
        self.assertEqual(self.request("POST", "/api/close", {}, token=None)[0], 403)
        self.assertEqual(self.json("POST", "/api/close", {}), {"closed": True})
        self.thread.join(timeout=5)
        self.assertFalse(self.thread.is_alive(), "the server kept running")

    def test_sessions_and_event_stream(self) -> None:
        plan = Plan((), ())
        folder = new_session(
            self.server.state, mode="agent", project_mode="open", plan=plan, domains=()
        )
        (folder / "events.jsonl").write_text('{"kind":"dns"}\n{"kind":"file"}\n')
        end_session(folder)
        sessions = self.json("GET", "/api/sessions")["sessions"]
        self.assertEqual([x["id"] for x in sessions], [folder.name])
        path = f"/api/events?session={folder.name}&token={self.server.token}"
        status, headers, body = self.request("GET", path, token=None)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "text/event-stream")
        self.assertEqual(
            body.decode().split("\n\n")[:3],
            ['data: {"kind":"dns"}', 'data: {"kind":"file"}', "event: end\ndata: {}"],
        )

    def test_report_reaches_an_open_page_before_the_run_exits(self) -> None:
        self.assertEqual(self.request("GET", "/api/report", token=None)[0], 403)
        got: list[bytes] = []

        def listen() -> None:
            got.append(self.request("GET", "/api/report")[2])

        page = threading.Thread(target=listen)
        page.start()
        for _ in range(100):
            if self.server.listeners:
                break
            time.sleep(0.02)
        self.server.publish({"changes": ["new: .envrc"], "diff": "+x\n"})
        self.assertTrue(self.server.listeners[0].is_set())
        page.join(timeout=3)
        self.assertEqual(
            got, [b'data: {"changes": ["new: .envrc"], "diff": "+x\\n"}\n\n']
        )
        self.assertFalse(list(self.server.state.rglob("*")))  # never saved

    def test_event_stream_refuses_odd_session_names(self) -> None:
        for bad in ("../../etc", "20261130-1", ""):
            path = f"/api/events?session={bad}&token={self.server.token}"
            with self.subTest(bad):
                self.assertEqual(self.request("GET", path, token=None)[0], 404)
        status = self.request("GET", "/api/events?session=20261130-120000", token=None)
        self.assertEqual(status[0], 403)  # no token

    # ---- what the page gets ----

    def test_state_never_contains_file_contents(self) -> None:
        # Rule 7: names, sizes, types and link targets only
        state = self.json("GET", "/api/state")
        self.assertNotIn("content\n", json.dumps(state))
        paths = {e["path"] for e in state["entries"]}
        self.assertIn("trials/t1/third_party/msgs/m1.txt", paths)
        self.assertFalse(state["configExists"])
        self.assertEqual(state["config"]["mode"], "sealed")

    def test_broken_config_is_reported_not_dropped(self) -> None:
        (self.root / ".coopedup").mkdir()
        (self.root / ".coopedup/config.json").write_text('{"version": 1}')
        state = self.json("GET", "/api/state")
        self.assertIn("missing the key", state["configError"])
        self.assertEqual(state["config"]["mode"], "sealed")  # a fresh, safe start

    def test_preview_explains_with_the_cli_logic(self) -> None:
        self.json("GET", "/api/state")  # the page always loads the state first
        config = Config(
            mode="open",
            paths=(
                PathRule("trials/*/third_party/msgs", "hidden"),
                PathRule("docs", "read-only"),
            ),
        )
        preview = self.json("POST", "/api/preview", config.to_dict())
        access = preview["access"]
        self.assertEqual(
            access["trials/t2/third_party/msgs/m2.txt"],
            ["hidden", "trials/*/third_party/msgs"],
        )
        self.assertEqual(access["docs/guide.md"], ["read-only", "docs"])
        self.assertEqual(access["src/main.py"], ["read-write", None])
        self.assertEqual(access[".env"], ["read-only", None])  # protected
        self.assertEqual(access["data"], [None, None])  # leads outside: nowhere
        self.assertIn(".env", preview["protected"])
        self.assertIn(".coopedup/config.json", preview["changed"])
        self.assertFalse((self.root / ".coopedup").exists(), "preview wrote files")

    def test_preview_reports_errors_in_plain_words(self) -> None:
        bad = Config(paths=(PathRule("resutls", "hidden"),)).to_dict()
        self.assertIn(
            "not in the project", self.json("POST", "/api/preview", bad)["error"]
        )
        bad = {"version": 1}
        self.assertIn(
            "missing the key", self.json("POST", "/api/preview", bad)["error"]
        )

    def test_save_writes_only_allowed_files(self) -> None:
        config = Config(mode="sealed", paths=(PathRule("src", "read-write"),))
        written = self.json("POST", "/api/save", config.to_dict())["written"]
        self.assertIn(".coopedup/config.json", written)
        for rel in written:
            self.assertTrue(
                rel.startswith(".coopedup/")
                or rel in (".claude/settings.json", ".gitattributes"),
                rel,
            )
        saved = json.loads((self.root / ".coopedup/config.json").read_text())
        self.assertEqual(saved, config.to_dict())
        again = self.json("POST", "/api/save", config.to_dict())
        self.assertEqual(again["written"], [])

    def test_save_refuses_a_config_that_fails(self) -> None:
        bad = Config(paths=(PathRule("data", "read-only"),)).to_dict()  # outside link
        self.assertIn(
            "outside the project", self.json("POST", "/api/save", bad)["error"]
        )
        self.assertFalse((self.root / ".coopedup").exists())

    def test_expand_counts_matches(self) -> None:
        counts = self.json(
            "POST", "/api/expand", ["trials/*/third_party/msgs", "**/m1.txt"]
        )
        self.assertEqual(
            counts["counts"], {"trials/*/third_party/msgs": 2, "**/m1.txt": 1}
        )
        self.assertIn("error", self.json("POST", "/api/expand", ["/etc"]))


class UnreviewedTest(PageCase):
    """No list of seen files: saving on the page is the user's look at it."""

    def test_saving_records_only_what_the_page_showed(self) -> None:
        config = Config(mode="open", paths=(PathRule("results", "hidden"),))
        self.assertTrue(self.json("GET", "/api/state")["unreviewed"])
        (self.root / "late.txt").write_text("x\n")  # after the page loaded
        self.assertIsNone(known.load(self.server.state))  # looking isn't saving
        self.json("POST", "/api/save", {"config": config.to_dict(), "visible": []})
        seen = known.load(self.server.state)
        assert seen is not None
        self.assertIn("src/sub/util.py", seen)
        self.assertIn("results/", seen)
        self.assertNotIn("late.txt", seen)
        state = self.json("GET", "/api/state")
        self.assertFalse(state["unreviewed"])
        self.assertEqual(state["new"], ["late.txt"])

    def test_a_damaged_list_is_replaced_on_save(self) -> None:
        self.server.state.mkdir(parents=True)
        (self.server.state / known.FILE).write_text("{not json")
        self.assertTrue(self.json("GET", "/api/state")["unreviewed"])
        body = {"config": Config(mode="open").to_dict(), "visible": []}
        self.json("POST", "/api/save", body)
        self.assertIsNotNone(known.load(self.server.state))


class NewItemsTest(PageCase):
    """Items added since the last run: hidden until decided on the page."""

    def setUp(self) -> None:
        super().setUp()
        self.config = Config(mode="open")
        (self.root / ".coopedup").mkdir()
        (self.root / ".coopedup/config.json").write_text(self.config.to_json())
        plan = build_plan(self.root, self.config)
        known.save(self.server.state, known.listing(self.root, plan))
        (self.root / "exports").mkdir()
        (self.root / "exports/a.csv").write_text("x\n")
        (self.root / "notes.txt").write_text("x\n")
        self.assertEqual(
            self.json("GET", "/api/state")["new"], ["exports", "notes.txt"]
        )

    def body(self, visible: list[str], config: Config | None = None) -> object:
        return {"config": (config or self.config).to_dict(), "visible": visible}

    def test_new_items_are_hidden_until_made_visible(self) -> None:
        access = self.json("POST", "/api/preview", self.body([]))["access"]
        self.assertEqual(access["exports"][0], "hidden")
        self.assertEqual(access["exports/a.csv"][0], "hidden")
        access = self.json("POST", "/api/preview", self.body(["exports"]))["access"]
        self.assertEqual(access["exports/a.csv"][0], "read-write")
        self.assertEqual(access["notes.txt"][0], "hidden")

    def test_saving_makes_decided_items_known_with_their_contents(self) -> None:
        config = Config(mode="open", paths=(PathRule("notes.txt", "read-only"),))
        left = self.json("POST", "/api/save", self.body(["exports"], config))["new"]
        self.assertEqual(left, [])
        seen = known.load(self.server.state)
        assert seen is not None
        self.assertTrue({"exports", "exports/a.csv", "notes.txt"} <= seen)
        self.assertEqual(self.json("GET", "/api/state")["new"], [])

    def test_undecided_items_stay_new(self) -> None:
        left = self.json("POST", "/api/save", self.body(["notes.txt"]))["new"]
        self.assertEqual(left, ["exports"])
        self.assertEqual(self.json("GET", "/api/state")["new"], ["exports"])

    def test_only_new_items_can_be_made_visible(self) -> None:
        error = self.json("POST", "/api/preview", self.body(["src"]))["error"]
        self.assertIn("only items listed as new", error)

    def test_start_needs_a_waiting_run(self) -> None:
        state = self.json("GET", "/api/state")
        self.assertFalse(state["canStart"])
        self.assertIn(
            "coopedup run", self.json("POST", "/api/start", self.body([]))["error"]
        )

    def test_start_saves_then_releases_the_run(self) -> None:
        event = threading.Event()
        self.server.start_event = event
        self.assertTrue(self.json("GET", "/api/state")["canStart"])
        self.json("POST", "/api/start", self.body(["notes.txt"]))
        self.assertTrue(event.is_set())
        self.assertTrue((self.root / ".coopedup/config.json").exists())
        self.server.go_live(self.root / "session")
        self.assertEqual(self.json("GET", "/api/ping")["live"], "session")


if __name__ == "__main__":
    unittest.main()
