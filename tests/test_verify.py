import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from coopedup import known
from coopedup.config import Config, McpServer, PathRule
from coopedup.patterns import build_plan
from coopedup.verify import (
    CANARY_PREFIX,
    Result,
    box_script,
    canary_targets,
    git_history,
    grep_result,
    hard_links,
    mcp_check,
    parse,
    remove_canaries,
    verify,
    write_canaries,
)
from tests.fixtures import make_reference_project

OPEN = Config(
    mode="open",
    paths=(
        PathRule("data", "hidden"),
        PathRule("trials/*/third_party/msgs", "hidden"),
        PathRule("results", "scratch"),
        PathRule("docs", "read-only"),
    ),
)


class GrepTest(unittest.TestCase):
    """Result codes read the way the reference does."""

    def test_table(self) -> None:
        cases = [
            (1, [], "pass"),  # nothing found
            (2, [], "pass"),  # only unreadable files hit
            (0, ["/x"], "fail"),  # found
            (2, ["/x"], "fail"),  # found, plus unreadable files
            (0, [], "fail"),  # found but no name printed: still a leak
            (124, [], "fail"),  # out of time: not a pass
            (-1, [], "fail"),  # no result line at all
        ]
        for code, leaks, status in cases:
            with self.subTest(code=code, leaks=leaks):
                self.assertEqual(grep_result(code, leaks, 1).status, status)

    def test_nothing_planted_proves_nothing(self) -> None:
        self.assertEqual(grep_result(1, [], 0).status, "skipped")


class CanaryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root = make_reference_project(self.base)
        self.record = self.base / "canaries.json"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def canaries(self) -> list[Path]:
        return [p for p in self.base.rglob(f"{CANARY_PREFIX}*")]

    def test_targets_are_hidden_folders_and_link_targets(self) -> None:
        plan = build_plan(self.root, OPEN)
        targets = canary_targets(self.root, OPEN, plan)
        self.assertIn(self.root / "trials/t1/third_party/msgs", targets)
        self.assertIn((self.base / "outside-data").resolve(), targets)
        self.assertIn(self.root / "results", targets)  # scratch hides it too
        self.assertNotIn(self.root / "docs", targets)  # visible: no canary
        self.assertNotIn(self.root, targets)  # the root is visible in open mode

    def test_sealed_mode_targets_hidden_top_level_items(self) -> None:
        config = Config(mode="sealed", paths=(PathRule("src", "read-write"),))
        targets = canary_targets(self.root, config, build_plan(self.root, config))
        self.assertNotIn(self.root, targets)  # the root is in the box now
        self.assertIn(self.root / "trials", targets)

    def test_written_then_removed(self) -> None:
        targets = [self.root / "results", self.root / "docs"]
        self.assertEqual(write_canaries(self.record, targets, "CANARY-X"), [])
        self.assertEqual(len(self.canaries()), 2)
        self.assertEqual(self.canaries()[0].read_text(), "CANARY-X\n")
        remove_canaries(self.record)
        self.assertEqual(self.canaries(), [])
        self.assertFalse(self.record.exists())

    def test_leftovers_after_a_crash_are_removed_next_time(self) -> None:
        write_canaries(self.record, [self.root / "results"], "CANARY-X")
        # ...the process dies here. The next verify starts with:
        removed = remove_canaries(self.record)
        self.assertEqual(len(removed), 1)
        self.assertEqual(self.canaries(), [])

    def test_removal_never_touches_other_files(self) -> None:
        self.record.write_text(json.dumps([str(self.root / "src/main.py")]))
        remove_canaries(self.record)
        self.assertTrue((self.root / "src/main.py").exists())


class ScriptTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_reference_project(Path(self.tmp.name))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_script_checks_every_hole_and_wall(self) -> None:
        plan = build_plan(self.root, OPEN)
        script = box_script(OPEN, plan, "/workspace/.probe")
        for name in (
            "hidden: trials/t1/third_party/msgs",
            "scratch, writable: results",
            "read-only: docs",
            "protected, read-only: .env",
            "agent has no capabilities",
        ):
            self.assertIn(name, script)
        self.assertIn("mkdir -p /workspace/.probe/.git/hooks", script)

    def test_script_never_contains_the_canary(self) -> None:
        # Rule 9: the canary reaches the box only through the environment.
        script = box_script(OPEN, build_plan(self.root, OPEN), None)
        self.assertNotIn("COOPEDUP-CANARY-", script)
        self.assertIn('"$COOPEDUP_CANARY"', script)

    def test_script_runs_in_bash(self) -> None:
        script = box_script(OPEN, build_plan(self.root, OPEN), None)
        result = subprocess.run(["bash", "-n", "-c", script], capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_parse(self) -> None:
        results, code, leaks = parse("PASS a b\nFAIL c\nLEAK /x\nGREP_RC 1\nnoise\n")
        self.assertEqual(
            [(r.name, r.status) for r in results], [("a b", "pass"), ("c", "fail")]
        )
        self.assertEqual((code, leaks), (1, ["/x"]))
        results, _, _ = parse("SKIP d e -- why\n")
        self.assertEqual(
            [(r.name, r.status, r.detail) for r in results], [("d e", "skipped", "why")]
        )


class AskRuleCheckTest(unittest.TestCase):
    def test_a_line_per_server_that_asks(self) -> None:
        config = Config(
            mcp_servers=(
                McpServer("files", "npm", "a@1.0.0", ("a",)),
                McpServer("quiet", "npm", "b@1.0.0", ("b",), ask=False),
            )
        )
        root = make_reference_project(
            Path(self.enterContext(tempfile.TemporaryDirectory()))
        )
        script = box_script(config, build_plan(root, config), None)
        self.assertIn("MCP server asks before each use: files", script)
        self.assertIn('"mcp__files__*"', script)
        self.assertNotIn("before each use: quiet", script)


class McpCheckTest(unittest.TestCase):
    """The in-box check reads `claude mcp list`; a fake claude prints it here."""

    FILES = Config(mcp_servers=(McpServer("files", "npm", "a@1.0.0", ("a",)),))
    LISTED = "Checking MCP server health…\n\nfiles: /usr/local/bin/a - ✓ Connected\n"

    def run_results(self, config: Config, output: str, code: int = 0) -> list[Result]:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "out.txt").write_text(output)
            fake = Path(tmp) / "claude"
            fake.write_text(f"#!/bin/sh\ncat {tmp}/out.txt\nexit {code}\n")
            fake.chmod(0o755)
            env = {**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}"}
            done = subprocess.run(
                ["bash", "-c", mcp_check(config)],
                capture_output=True,
                text=True,
                env=env,
                check=True,
            )
        results, _, _ = parse(done.stdout)
        return results

    def run_check(self, config: Config, output: str, code: int = 0) -> list[str]:
        return [r.status for r in self.run_results(config, output, code)]

    def test_exactly_the_configured_servers_connected(self) -> None:
        self.assertEqual(self.run_check(self.FILES, self.LISTED), ["pass", "pass"])

    def test_a_server_that_doesnt_start(self) -> None:
        failed = self.LISTED.replace("✓ Connected", "✘ Failed to connect")
        self.assertEqual(self.run_check(self.FILES, failed), ["pass", "fail"])

    def test_an_extra_server_fails(self) -> None:
        extra = self.LISTED + "other: /x - ✓ Connected\n"
        self.assertEqual(self.run_check(self.FILES, extra), ["fail", "pass"])

    def test_untrusted_folder_is_skipped_never_passed(self) -> None:
        # Seen on a real box, 2026-12-14
        untrusted = (
            "files: /usr/local/bin/a - - Not checked "
            "(folder not trusted; run `claude` here)\n"
        )
        self.assertEqual(self.run_check(self.FILES, untrusted), ["pass", "skipped"])

    def test_no_servers(self) -> None:
        self.assertEqual(
            self.run_check(Config(), "No MCP servers configured.\n"), ["pass"]
        )
        sneaked = "files: /x - ✓ Connected\n"
        self.assertEqual(self.run_check(Config(), sneaked), ["fail"])

    def test_claude_failing_is_skipped_never_passed(self) -> None:
        self.assertEqual(self.run_check(Config(), "", code=1), ["skipped"])
        self.assertEqual(self.run_check(self.FILES, "", code=1), ["skipped", "skipped"])

    def test_a_skip_says_why(self) -> None:
        results = self.run_results(Config(), "boom\nmore\n", code=3)
        self.assertEqual(
            results[0].detail, "claude mcp list didn't run in the box: code 3: boom"
        )
        timed_out = self.run_results(Config(), "", code=124)
        self.assertIn("timed out after 120 s", timed_out[0].detail)
        sneaky = self.run_results(Config(), "\x1b[2Jgone\n", code=1)
        self.assertIn("\\x1b[2Jgone", sneaky[0].detail)  # shown, not obeyed

    def test_claude_gets_no_input_to_wait_for(self) -> None:
        # With a login in the box, claude mcp list waited for input forever
        self.assertIn("claude mcp list < /dev/null", mcp_check(Config()))


class NewItemsTest(unittest.TestCase):
    def test_new_items_get_their_own_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = make_reference_project(Path(tmp))
            state = Path(tmp) / "state"
            config = Config(mode="open")
            (root / ".coopedup").mkdir(exist_ok=True)
            (root / ".coopedup/config.json").write_text(config.to_json())
            known.save(state, known.listing(root, build_plan(root, config)))
            (root / "notes.txt").write_text("x\n")
            seen: list[str] = []

            def stop(*args: object, **_: object) -> None:
                command = args[2]
                assert isinstance(command, list)
                seen.append(command[2])
                raise RuntimeError("no Docker here")

            with (
                mock.patch("coopedup.verify.state_dir", return_value=state),
                mock.patch("coopedup.verify.check_up_to_date"),
                mock.patch("coopedup.verify.prepare", stop),
                contextlib.redirect_stdout(io.StringIO()),
                self.assertRaisesRegex(RuntimeError, "no Docker here"),
            ):
                verify(root, yes=True)
            self.assertIn("hidden: notes.txt", seen[0])


class HostChecksTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_reference_project(Path(self.tmp.name))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_hard_link_is_a_warning(self) -> None:
        plan = build_plan(self.root, OPEN)
        self.assertEqual(hard_links(self.root, OPEN, plan)[0].status, "pass")
        os.link(self.root / "src/main.py", self.root / "src/copy.py")
        self.assertEqual(hard_links(self.root, OPEN, plan)[0].status, "warn")

    def test_hard_links_inside_hidden_folders_are_fine(self) -> None:
        msgs = self.root / "trials/t1/third_party/msgs"
        os.link(msgs / "m1.txt", msgs / "m1-again.txt")
        plan = build_plan(self.root, OPEN)
        self.assertEqual(hard_links(self.root, OPEN, plan)[0].status, "pass")

    def test_git_history(self) -> None:
        git = ["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "add", "trials"], check=True)
        subprocess.run([*git, "commit", "-qm", "x"], check=True)
        plan = build_plan(self.root, OPEN)
        by_name = {r.name: r for r in git_history(self.root, OPEN, plan)}
        leak = by_name["not in git history: trials/*/third_party/msgs"]
        self.assertEqual(leak.status, "fail")
        self.assertIn("git log --all", leak.detail)
        self.assertEqual(by_name["not in git history: data"].status, "pass")

    def test_git_history_not_in_a_sealed_box(self) -> None:
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        config = Config(mode="sealed", paths=(PathRule("src", "read-write"),))
        results = git_history(self.root, config, build_plan(self.root, config))
        self.assertEqual([r.name for r in results], ["git history is not in the box"])


if __name__ == "__main__":
    unittest.main()
