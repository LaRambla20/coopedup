import json
import os
import tempfile
import unittest
from pathlib import Path

from coopedup.config import Config, McpServer, PathRule
from coopedup.generator import (
    GenerateError,
    check_writable,
    generate,
    merge_settings,
    project_files,
)
from tests.fixtures import make_reference_project

GOLDEN = Path(__file__).parent / "golden"

# The reference case (plan Phase 1), in sealed mode.
REFERENCE = Config(
    mode="sealed",
    paths=(
        PathRule("src", "read-write"),
        PathRule("docs", "read-only"),
        PathRule("results", "scratch"),
        PathRule("trials/*/third_party/msgs", "hidden"),
        PathRule("data", "hidden", "link to outside the project"),
    ),
    allow=("pypi.org", "files.pythonhosted.org"),
    secret_env=("GH_TOKEN",),
)


# One server from each source (plan Phase 17a)
WITH_MCP = Config(
    secret_env=("FILES_TOKEN",),
    mcp_servers=(
        McpServer(
            "files",
            "npm",
            "@modelcontextprotocol/server-filesystem@2.4.3",
            ("mcp-server-filesystem", "/workspace"),
            ("FILES_TOKEN",),
            ("api.files.dev",),
        ),
        McpServer(
            "py_tool", "pip", "some-mcp==1.0.2", ("some-mcp", "--quiet"), ask=False
        ),
    ),
)


class GoldenTest(unittest.TestCase):
    """Every generated file, compared with tests/golden/ (`make golden`)."""

    def test_reference_case(self) -> None:
        files = generate(REFERENCE, existing_settings=None, existing_gitattributes=None)
        if os.environ.get("UPDATE_GOLDEN"):
            for rel, content in files.items():
                path = GOLDEN / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
        golden = {
            p.relative_to(GOLDEN).as_posix(): p.read_text()
            for p in GOLDEN.rglob("*")
            if p.is_file()
        }
        self.assertEqual(sorted(files), sorted(golden))
        for rel, content in files.items():
            with self.subTest(rel):
                self.assertEqual(content, golden[rel])


class GeneratorTest(unittest.TestCase):
    def test_the_agent_is_told_what_the_guide_says(self) -> None:
        files = generate(Config(), None, None)
        managed = json.loads(files[".coopedup/generated/managed-settings.json"])
        self.assertIn("made-up data", managed["claudeMd"])
        guide = Path(__file__).parents[1] / "docs" / "guide.md"
        self.assertIn(managed["claudeMd"], guide.read_text(encoding="utf-8"))

    def test_managed_settings_use_absolute_paths_and_block_mcp(self) -> None:
        files = generate(REFERENCE, None, None)
        managed = json.loads(files[".coopedup/generated/managed-settings.json"])
        deny = managed["permissions"]["deny"]
        self.assertIn("Read(//workspace/data/**)", deny)
        self.assertIn("mcp__*", deny)
        self.assertIn("WebSearch", deny)
        self.assertEqual(managed["allowedMcpServers"], [])
        self.assertTrue(managed["disableClaudeAiConnectors"])

    def test_no_mcp_server_loads_by_default(self) -> None:
        files = generate(Config(), None, None)
        managed = json.loads(files[".coopedup/generated/managed-settings.json"])
        self.assertNotIn("ask", managed["permissions"])
        mcp = json.loads(files[".coopedup/generated/managed-mcp.json"])
        self.assertEqual(mcp, {"mcpServers": {}})  # exclusive control, nothing in it
        self.assertIn("# MCP servers: none\n", files[".coopedup/generated/Dockerfile"])

    def test_mcp_servers_installed_and_only_they_load(self) -> None:
        files = generate(WITH_MCP, None, None)
        mcp = json.loads(files[".coopedup/generated/managed-mcp.json"])
        self.assertEqual(
            mcp["mcpServers"]["files"],
            {
                "type": "stdio",
                "command": "/usr/local/bin/mcp-server-filesystem",
                "args": ["/workspace"],
                "env": {"FILES_TOKEN": "${FILES_TOKEN}"},  # rule 13: never the value
            },
        )
        self.assertEqual(
            mcp["mcpServers"]["py_tool"]["command"],
            "/opt/coopedup-mcp/py_tool/bin/some-mcp",
        )
        managed = json.loads(files[".coopedup/generated/managed-settings.json"])
        self.assertEqual(
            managed["allowedMcpServers"],
            [
                {
                    "serverCommand": [
                        "/usr/local/bin/mcp-server-filesystem",
                        "/workspace",
                    ]
                },
                {
                    "serverCommand": [
                        "/opt/coopedup-mcp/py_tool/bin/some-mcp",
                        "--quiet",
                    ]
                },
            ],
        )
        self.assertNotIn("mcp__*", managed["permissions"]["deny"])  # would block them
        # files asks before each use, even in auto mode; py_tool was switched off
        self.assertEqual(managed["permissions"]["ask"], ["mcp__files__*"])
        self.assertTrue(managed["allowManagedMcpServersOnly"])
        self.assertTrue(managed["disableClaudeAiConnectors"])
        docker = files[".coopedup/generated/Dockerfile"]
        self.assertIn(
            "RUN npm install -g --engine-strict"
            ' "@modelcontextprotocol/server-filesystem@2.4.3" \\\n'
            " && npm cache clean --force \\\n"
            ' && test -x "/usr/local/bin/mcp-server-filesystem"\n',
            docker,
        )
        self.assertIn(
            'RUN python3 -m venv "/opt/coopedup-mcp/py_tool" \\\n'
            ' && "/opt/coopedup-mcp/py_tool/bin/pip" install --no-cache-dir'
            ' "some-mcp==1.0.2" \\\n'
            ' && test -x "/opt/coopedup-mcp/py_tool/bin/some-mcp"\n',
            docker,
        )
        self.assertNotIn("# MCP servers: none", docker)
        # installed before the settings are copied in, so a settings change
        # doesn't reinstall them
        self.assertLess(docker.index("@modelcontextprotocol"), docker.index("COPY"))
        domains = files[".coopedup/generated/allowed-domains.txt"]
        self.assertIn("api.files.dev\n", domains)
        readme = files[".coopedup/README.md"]
        self.assertIn("api.files.dev (for the MCP server files)", readme)
        self.assertIn("**py_tool**: `some-mcp==1.0.2` from PyPI", readme)
        self.assertIn("Claude Code asks you before each use", readme)

    def test_server_side_tools_switch(self) -> None:
        config = Config(server_side_tools=True)
        managed = json.loads(
            generate(config, None, None)[".coopedup/generated/managed-settings.json"]
        )
        self.assertNotIn("WebFetch", managed["permissions"]["deny"])

    def test_merge_keeps_the_users_settings(self) -> None:
        existing = json.dumps(
            {
                "model": "opus",
                "permissions": {"deny": ["Bash(rm *)"], "allow": ["Bash(ls)"]},
            }
        )
        merged = json.loads(merge_settings(existing, ["WebSearch", "Bash(rm *)"]))
        self.assertEqual(merged["model"], "opus")
        self.assertEqual(merged["permissions"]["allow"], ["Bash(ls)"])
        self.assertEqual(merged["permissions"]["deny"], ["Bash(rm *)", "WebSearch"])

    def test_merge_is_idempotent(self) -> None:
        once = merge_settings(None, ["WebSearch"])
        self.assertEqual(merge_settings(once, ["WebSearch"]), once)

    def test_merge_refuses_broken_settings(self) -> None:
        with self.assertRaisesRegex(GenerateError, "not valid JSON"):
            merge_settings("{oops", ["WebSearch"])

    def test_gitattributes_line_added_once(self) -> None:
        first = generate(Config(), None, "*.png binary")[".gitattributes"]
        self.assertEqual(first, "*.png binary\n.coopedup/** text eol=lf\n")
        again = generate(Config(), None, first)[".gitattributes"]
        self.assertEqual(again, first)

    def test_missing_config_is_created_with_safe_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = make_reference_project(Path(tmp))
            files = project_files(root)
        self.assertEqual(json.loads(files[".coopedup/config.json"]), Config().to_dict())

    def test_writes_only_where_allowed(self) -> None:
        # Rule 8
        for rel in generate(REFERENCE, None, None):
            check_writable(rel)
        for rel in ("src/x", ".claude/settings.local.json", ".coopedupX/a", "../x"):
            with self.subTest(rel), self.assertRaises(GenerateError):
                check_writable(rel)


if __name__ == "__main__":
    unittest.main()
