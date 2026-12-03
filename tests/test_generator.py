import json
import os
import tempfile
import unittest
from pathlib import Path

from coopedup.config import Config, PathRule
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
