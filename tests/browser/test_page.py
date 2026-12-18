"""The page in a real browser. Run with `make test-browser`: it starts your own
Chromium (no window, a temporary profile, sandbox on) on the page's local
server. No Docker, no internet, only temporary projects.
"""

from __future__ import annotations

import json
import os
import shutil
import unittest
from typing import TYPE_CHECKING, Any

from coopedup import known
from coopedup.config import Config
from coopedup.live import end_session, new_session
from coopedup.patterns import build_plan
from tests.test_gui import PageCase

if TYPE_CHECKING:
    from playwright.sync_api import Browser, Page

ENABLED = os.environ.get("COOPEDUP_BROWSER") == "1"
CHROMIUM = shutil.which("chromium") or shutil.which("chromium-browser")


@unittest.skipUnless(ENABLED, "starts a browser: run make test-browser")
@unittest.skipUnless(CHROMIUM, "chromium is not installed")
class BrowserTest(PageCase):
    page: Page
    browser: Browser
    expect: Any

    @classmethod
    def setUpClass(cls) -> None:
        from playwright.sync_api import expect, sync_playwright

        cls.expect = staticmethod(expect)
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        cls.browser = playwright.chromium.launch(
            executable_path=CHROMIUM, chromium_sandbox=True
        )
        cls.addClassCleanup(cls.browser.close)

    def setUp(self) -> None:
        super().setUp()
        self.page = self.browser.new_page()
        self.problems: list[str] = []
        self.page.on("pageerror", lambda e: self.problems.append(str(e)))

    def tearDown(self) -> None:
        self.page.close()
        super().tearDown()
        self.assertEqual(self.problems, [])

    def key(self, name: str) -> Any:
        return self.page.locator(f'[data-key="{name}"]')

    def state(self, name: str) -> Any:
        return self.page.locator(".state-buttons").get_by_role(
            "button", name=name, exact=True
        )

    def write_config(self, config: Config) -> None:
        (self.root / ".coopedup").mkdir()
        (self.root / ".coopedup/config.json").write_text(config.to_json())

    def save(self) -> Any:
        """Review, save, and what landed in config.json."""
        self.key("review").click()
        self.key("save").click()
        self.expect(self.page.get_by_role("heading", name="Wrote")).to_be_visible()
        return json.loads((self.root / ".coopedup/config.json").read_text())

    def test_open_a_hole_and_save(self) -> None:
        self.page.goto(self.server.url)
        self.key("mode:sealed").click()
        self.page.get_by_role("button", name="Continue").click()
        self.key("tile:src").click()
        self.state("Read & write").click()
        self.expect(self.key("tile:src")).to_have_attribute(
            "aria-label", "src: Read & write"
        )
        self.expect(self.key("tile:docs")).to_have_attribute(
            "aria-label", "docs: Hidden"
        )
        self.assertFalse((self.root / ".coopedup").exists())  # nothing until Save
        saved = self.save()
        self.assertEqual(saved["mode"], "sealed")
        self.assertEqual(saved["paths"], [{"pattern": "src", "access": "read-write"}])
        self.assertEqual(saved["network"], {"allow": [], "serverSideTools": False})

    def test_wildcard_rule(self) -> None:
        self.write_config(Config(mode="open"))
        self.page.goto(self.server.url)
        for folder in ("trials", "trials/t1", "trials/t1/third_party"):
            self.key(f"node:{folder}").locator(".twist").click()
        self.key("node:trials/t1/third_party/msgs").click()
        self.state("Hidden").click()
        row = self.page.locator(".pattern", has_text="trials/*/third_party/msgs")
        self.expect(row).to_contain_text("matches 2 now")
        row.get_by_role("button").click()
        self.expect(row.get_by_role("button")).to_have_text("In use")
        self.assertIn(
            {"pattern": "trials/*/third_party/msgs", "access": "hidden"},
            self.save()["paths"],
        )

    def test_new_item_is_hidden_until_made_visible(self) -> None:
        config = Config(mode="open")
        self.write_config(config)
        plan = build_plan(self.root, config)
        known.save(self.server.state, known.listing(self.root, plan))
        (self.root / "notes.txt").write_text("x\n")
        self.page.goto(self.server.url)
        tile = self.key("tile:notes.txt")
        self.expect(tile).to_have_attribute(
            "aria-label", "notes.txt: Hidden (new since the last run)"
        )
        self.key("new:show:notes.txt").click()
        self.expect(tile).to_have_attribute("aria-label", "notes.txt: Read & write")
        self.save()
        self.assertIn("notes.txt", known.load(self.server.state) or set())

    def test_what_the_agent_left_stays_after_the_stop(self) -> None:
        plan = build_plan(self.root, Config(mode="open"))
        session = new_session(
            self.server.state, mode="agent", project_mode="open", plan=plan, domains=()
        )
        self.server.live = session  # as `coopedup run` makes it
        self.page.goto(self.server.url)
        self.expect(self.page.get_by_text("● live")).to_be_visible()
        end_session(session)
        html = "+<img src=x onerror=alert(1)>"
        self.server.publish({"changes": ["new: .envrc"], "diff": f"{html}\n"})
        card = self.page.locator(".report")
        self.expect(card).to_contain_text("new: .envrc")
        self.expect(card.locator(".diff .add")).to_have_text(html)  # text, not HTML
        self.server.shutdown()
        self.server.server_close()
        self.expect(
            self.page.get_by_role("heading", name="coopedup has stopped")
        ).to_be_visible(timeout=15_000)
        self.expect(card).to_contain_text("new: .envrc")

    def add_server(self, package: str) -> None:
        self.key("mcp:open").click()
        self.key("mcp:name").fill("files")
        self.key("mcp:package").fill(package)
        self.key("mcp:command").fill("mcp-server-filesystem /workspace")
        self.key("mcp:secret:GH_TOKEN").check()
        self.key("mcp:sites").fill("api.files.dev")
        self.key("mcp:add").click()

    def test_add_an_mcp_server(self) -> None:
        self.write_config(Config(mode="open", secret_env=("GH_TOKEN",)))
        self.page.goto(self.server.url)
        self.add_server("@modelcontextprotocol/server-filesystem@2.4.3")
        self.expect(self.key("mcp-remove:files")).to_be_visible()
        picture = self.page.get_by_role(
            "img", name="The box, its files and the internet"
        )
        self.expect(picture).to_contain_text("MCP servers: files")
        self.expect(picture).to_contain_text("5 websites allowed")  # 4 needed + its own
        self.key("review").click()
        self.expect(self.page.locator(".plain").first).to_contain_text(
            "MCP servers in the box: files"
        )
        self.expect(self.page.locator(".plain").first).to_contain_text(
            "asks before each use"
        )
        self.key("save").click()
        self.expect(self.page.get_by_role("heading", name="Wrote")).to_be_visible()
        saved = json.loads((self.root / ".coopedup/config.json").read_text())
        self.assertEqual(
            saved["mcp"]["servers"],
            [
                {
                    "name": "files",
                    "install": {"npm": "@modelcontextprotocol/server-filesystem@2.4.3"},
                    "command": ["mcp-server-filesystem", "/workspace"],
                    "env": ["GH_TOKEN"],
                    "domains": ["api.files.dev"],
                    "ask": True,  # on unless switched off
                }
            ],
        )
        managed = self.root / ".coopedup/generated/managed-settings.json"
        rules = json.loads(managed.read_text())["permissions"]
        self.assertEqual(rules["ask"], ["mcp__files__*"])
        generated = self.root / ".coopedup/generated/managed-mcp.json"
        self.assertIn("files", json.loads(generated.read_text())["mcpServers"])

    def test_a_version_that_isnt_exact_is_refused(self) -> None:
        self.write_config(Config(mode="open", secret_env=("GH_TOKEN",)))
        self.page.goto(self.server.url)
        self.add_server("some-server@latest")
        self.expect(self.page.locator("#banner")).to_contain_text("exact version")
        self.expect(self.key("review")).to_be_disabled()
        self.key("mcp-remove:files").click()  # the way back
        self.expect(self.page.locator("#banner")).to_be_hidden()
        self.expect(self.key("review")).to_be_enabled()

    def test_a_server_can_stop_asking(self) -> None:
        self.write_config(Config(mode="open", secret_env=("GH_TOKEN",)))
        self.page.goto(self.server.url)
        self.add_server("@modelcontextprotocol/server-filesystem@2.4.3")
        self.key("mcp-ask:files").uncheck()
        saved = self.save()
        self.assertFalse(saved["mcp"]["servers"][0]["ask"])
        managed = self.root / ".coopedup/generated/managed-settings.json"
        self.assertNotIn("ask", json.loads(managed.read_text())["permissions"])


if __name__ == "__main__":
    unittest.main()
