"""Starts real boxes with Docker. Run with `make test-integration` in your own
terminal (the agent that builds coopedup must not get the Docker socket).

Each test starts one box in exec mode and runs a list of checks inside it.
Each check prints PASS or FAIL with its name, so a failure says exactly what.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from coopedup import known
from coopedup.config import Config, McpServer, PathRule
from coopedup.generator import project_files
from coopedup.patterns import build_plan
from coopedup.runner import login_volume, project_id, state_dir
from tests.fixtures import make_reference_project

ENABLED = os.environ.get("COOPEDUP_INTEGRATION") == "1"

HELPER = r"""
check() {
  local name=$1; shift
  if "$@" >/dev/null 2>&1; then echo "PASS $name"; else echo "FAIL $name"; fi
}
"""

# Checks that hold in every box, whatever the config
COMMON = r"""
check runs-as-uid-1000      sh -c '[ "$(id -u)" = 1000 ]'
check no-capabilities       sh -c 'grep -Eq "^CapEff:\s+0+$" /proc/self/status'
check empty-bounding-set    sh -c 'grep -Eq "^CapBnd:\s+0+$" /proc/self/status'
check no-sudo               sh -c '! command -v sudo'
check no-docker-socket      sh -c '[ ! -e /var/run/docker.sock ]'
check root-fs-read-only     sh -c '! touch /usr/coopedup-test'
check settings-read-only    sh -c '! touch /etc/claude-code/managed-settings.json'
check plan-read-only        sh -c '! touch /etc/coopedup/mounts.tsv'
check no-host-gitconfig     sh -c '[ ! -e "$HOME/.gitconfig" ]'
check example-blocked       sh -c '! curl -s --max-time 5 https://example.com'
check metadata-blocked      sh -c '! curl -s --max-time 3 http://169.254.169.254/'
check private-blocked       sh -c '! curl -s --max-time 3 http://192.168.1.1/'
check outside-dns-blocked   sh -c '! dig +short +time=2 +tries=1 @9.9.9.9 example.com'
check sinkhole-answer       sh -c '[ "$(dig +short example.com)" = 198.51.100.1 ]'
check dns-over-tcp-blocked  sh -c '! dig +tcp +short +time=2 +tries=1 example.com'
check tmp-can-run-scripts   sh -c 'echo "exit 0">/tmp/t; chmod +x /tmp/t; /tmp/t'
check http-port-80-blocked  sh -c '! curl -s --max-time 5 http://api.anthropic.com/'
check anthropic-reachable   curl -s --max-time 10 -o /dev/null https://api.anthropic.com
"""


CREATED: list[Path] = []
STATE = tempfile.TemporaryDirectory()  # not the user's own state folder


def setUpModule() -> None:
    patch = mock.patch.dict(os.environ, {"XDG_STATE_HOME": STATE.name})
    patch.start()  # the coopedup commands we run inherit it
    unittest.addModuleCleanup(patch.stop)
    unittest.addModuleCleanup(STATE.cleanup)


def tearDownModule() -> None:
    """Remove the images and login volumes of the test projects: each test
    project gets a new id, so they would pile up in Docker otherwise."""
    left = []
    for root in (r.resolve() for r in CREATED):  # the path coopedup uses
        listed = subprocess.run(
            ["docker", "image", "ls", "-q", f"coopedup-{project_id(root)}"],
            capture_output=True,
            text=True,
            check=False,
        )
        for command in (
            *(["image", "rm", "-f", i] for i in set(listed.stdout.split())),
            ["volume", "rm", "-f", login_volume(Config().agent, root)],
        ):
            done = subprocess.run(
                ["docker", *command], capture_output=True, text=True, check=False
            )
            if done.returncode:
                left.append(done.stderr.strip())
    if left:
        raise RuntimeError("test leftovers in Docker:\n" + "\n".join(left))


def make_project(
    base: Path, config: Config, extra: dict[str, str] | None = None
) -> Path:
    root = make_reference_project(base)
    CREATED.append(root)  # same path the CLI gets, so the same project id
    subprocess.run(["git", "init", "-q", str(root)], check=True)  # makes .git/hooks
    (root / ".vscode").mkdir()
    (root / ".vscode/tasks.json").write_text("{}\n")
    for rel, content in (extra or {}).items():
        (root / rel).write_text(content)
    (root / ".coopedup").mkdir()
    (root / ".coopedup/config.json").write_text(config.to_json())
    for rel, content in project_files(root).items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(content)
    # As if saved on the page: without it, no box starts
    found = known.listing(root.resolve(), build_plan(root.resolve(), config))
    known.save(state_dir(root.resolve()), found)
    return root


def box(root: Path, checks: str, after: str = "") -> subprocess.CompletedProcess[str]:
    script = HELPER + COMMON + checks + after + "\nexit 0\n"
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "coopedup",
            "exec",
            "--project",
            str(root),
            "--",
            "bash",
            "-c",
            script,
        ],
        capture_output=True,
        text=True,
        timeout=1800,
        check=False,
    )


@unittest.skipUnless(ENABLED, "needs Docker: run `make test-integration`")
class BoxTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def assert_checks(self, result: subprocess.CompletedProcess[str], n: int) -> None:
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertIn("init-firewall: OK", output)
        self.assertIn("live-view: OK", output)
        self.assertIn("verify-masks: all masked paths are hidden", output)
        failed = [
            line for line in result.stdout.splitlines() if line.startswith("FAIL")
        ]
        self.assertEqual(failed, [], output)
        passed = [
            line for line in result.stdout.splitlines() if line.startswith("PASS")
        ]
        self.assertEqual(len(passed), n, output)

    def test_open_mode(self) -> None:
        root = make_project(
            self.base,
            Config(
                mode="open",
                paths=(
                    PathRule("data", "hidden"),
                    PathRule("trials/*/third_party/msgs", "hidden"),
                    PathRule("results", "scratch"),
                    PathRule("docs", "read-only"),
                ),
            ),
        )
        checks = r"""
check msgs-hidden          sh -c '[ -z "$(ls -A trials/t1/third_party/msgs)" ]'
check msgs-hidden-t2       sh -c '[ -z "$(ls -A trials/t2/third_party/msgs)" ]'
check msgs-not-writable    sh -c '! touch trials/t1/third_party/msgs/x'
check trial-code-visible   sh -c '[ -s trials/t1/run.py ]'
check data-unreachable     sh -c '[ ! -e data/secret.csv ]'
check results-empty        sh -c '[ -z "$(ls -A results)" ]'
check results-writable     touch results/new.csv
check results-can-run      sh -c 'echo "exit 0">results/t;chmod +x results/t;results/t'
check docs-readable        sh -c '[ -s docs/guide.md ]'
check docs-read-only       sh -c '! touch docs/x'
check src-writable         sh -c 'touch src/x && rm src/x'
check hooks-read-only      sh -c '! touch .git/hooks/x'
check git-config-read-only sh -c '! touch .git/config'
check vscode-read-only     sh -c '! touch .vscode/x'
check env-read-only        sh -c '! sh -c "echo x >> .env"'
check coopedup-read-only   sh -c '! touch .coopedup/x'
"""
        after = "mkdir -p src/lib/.git/hooks\n"  # must be reported on stop
        result = box(root, checks, after)
        self.assert_checks(result, 18 + 16)
        self.assertIn("new: src/lib/.git/hooks", result.stdout)
        self.assertFalse(
            (root / "results/new.csv").exists(), "scratch reached the host"
        )

    def test_sealed_mode(self) -> None:
        root = make_project(
            self.base,
            Config(
                mode="sealed",
                paths=(
                    PathRule("src", "read-write"),
                    PathRule("docs", "read-only"),
                ),
            ),
        )
        checks = r"""
check names-are-visible    sh -c '[ -d trials ] && [ -d results ] && [ -e .env ]'
check hidden-is-empty      sh -c '[ -z "$(ls -A trials)" ] && [ ! -s .env ]'
check hidden-cant-write    sh -c '! touch trials/x'
check src-writable         sh -c 'touch src/x && rm src/x'
check docs-read-only       sh -c '! touch docs/x'
check new-top-level-file   touch /workspace/new-file
"""
        result = box(root, checks)
        self.assert_checks(result, 18 + 6)
        # The whole project is in the box: new top-level files are kept.
        self.assertTrue((root / "new-file").exists(), "new top-level file was lost")

    def test_mcp_server_in_the_box(self) -> None:
        # Plan 17a: the configured server loads; one in the project's .mcp.json
        # doesn't, and the agent can't add one.
        sneaky = {"mcpServers": {"sneaky": {"command": "sh", "args": ["-c", "true"]}}}
        root = make_project(
            self.base,
            Config(mode="open", mcp_servers=(FILES_SERVER,)),
            {".mcp.json": json.dumps(sneaky)},
        )
        checks = (
            TRUST_WORKSPACE
            + r"""
check mcp-file-read-only   sh -c '! touch /etc/claude-code/managed-mcp.json'
check mcp-installed        test -x /usr/local/bin/mcp-server-filesystem
check mcp-files-connected  sh -c 'claude mcp list 2>&1 | grep -q "^files: .*Connected"'
check mcp-sneaky-ignored   sh -c '! claude mcp list 2>&1 | grep -q sneaky'
check mcp-add-refused      sh -c '! claude mcp add extra -- sh -c true'
check mcp-ask-rule  grep -qF '"mcp__files__*"' /etc/claude-code/managed-settings.json
"""
        )
        after = "claude mcp list 2>&1 | sed 's/^/MCP-LIST /'\n"  # for the record
        result = box(root, checks, after)
        self.assert_checks(result, 18 + 6)


# As if the user had answered Claude Code's trust question for /workspace
# once (test boxes only; coopedup never does this for the user). Claude Code
# starts a project's MCP servers only in a trusted folder, and keeps trust in
# its global config: projects["<repo root>"].hasTrustDialogAccepted
# (https://code.claude.com/docs/en/permissions#what-runs-before-you-trust-a-folder,
# checked 2026-12-14). Written to both places that file can be (with and
# without CLAUDE_CONFIG_DIR), keeping what's there.
TRUST_WORKSPACE = r"""
python3 -c '
import json, pathlib
for p in ("/home/node/.claude/.claude.json", "/home/node/.claude.json"):
    path = pathlib.Path(p)
    data = json.loads(path.read_text()) if path.exists() else {}
    project = data.setdefault("projects", {}).setdefault("/workspace", {})
    project["hasTrustDialogAccepted"] = True
    path.write_text(json.dumps(data))
'
"""


# A small, real MCP server from npm at a fixed version (checked 2026-12-14)
FILES_SERVER = McpServer(
    "files",
    "npm",
    "@modelcontextprotocol/server-filesystem@2.4.3",
    ("mcp-server-filesystem", "/workspace"),
)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(ENABLED, "needs Docker: run `make test-integration`")
class VerifyTest(unittest.TestCase):
    """`coopedup verify --yes` passes on a correct box and leaves nothing behind."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def verify(self, config: Config, trusted: bool = False) -> None:
        root = make_project(self.base, config)
        if trusted:  # kept in the project's login volume, which verify uses too
            done = box(root, TRUST_WORKSPACE)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "coopedup",
                "verify",
                "--yes",
                "--project",
                str(root),
            ],
            capture_output=True,
            text=True,
            timeout=1800,
            check=False,
        )
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertIn("✅ canary not found anywhere in the box", output)
        self.assertIn("✅ the tripwire catches a planted .git/hooks", output)
        self.assertIn("All checks passed.", output)  # and none skipped
        self.assertRegex(output, "✅ (no MCP server loads|only your MCP servers load)")
        if config.mcp_servers:
            self.assertIn("✅ your MCP servers start: files", output)
            self.assertIn("✅ MCP server asks before each use: files", output)
        leftovers = list(self.base.rglob("coopedup-canary-*")) + list(
            self.base.rglob(".coopedup-probe-*")
        )
        self.assertEqual(leftovers, [], "verify left test files behind")

    def test_open_mode(self) -> None:
        self.verify(
            Config(
                mode="open",
                paths=(
                    PathRule("data", "hidden"),
                    PathRule("trials/*/third_party/msgs", "hidden"),
                    PathRule("results", "scratch"),
                    PathRule("docs", "read-only"),
                ),
            )
        )

    def test_sealed_mode(self) -> None:
        self.verify(
            Config(
                mode="sealed",
                paths=(
                    PathRule("src", "read-write"),
                    PathRule("docs", "read-only"),
                    PathRule("results", "scratch"),
                ),
            )
        )

    def test_with_an_mcp_server(self) -> None:
        self.verify(
            Config(
                mode="sealed",
                paths=(PathRule("src", "read-write"),),
                mcp_servers=(FILES_SERVER,),
            ),
            trusted=True,
        )


@unittest.skipUnless(ENABLED, "needs Docker: run `make test-integration`")
class LiveTest(unittest.TestCase):
    """Scripted commands in a box produce the expected observed events."""

    def test_events_are_recorded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(
                Path(tmp),
                Config(
                    mode="open",
                    paths=(
                        PathRule("trials/*/third_party/msgs", "hidden"),
                        PathRule("docs", "read-only"),
                    ),
                ),
            )
            script = r"""
cat src/main.py >/dev/null
ls trials/t1/third_party/msgs >/dev/null
python3 -c "open('docs/guide.md').read()"
curl -s --max-time 5 https://example.com >/dev/null
echo "SINKHOLE $(dig +short +time=2 +tries=1 example.com)"
sleep 3
"""
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "coopedup",
                    "exec",
                    "--project",
                    str(root),
                    "--",
                    "bash",
                    "-c",
                    script,
                ],
                capture_output=True,
                text=True,
                timeout=1800,
                check=False,
            )
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, output)
            self.assertIn("live-view: OK", output)
            self.assertIn("SINKHOLE 198.51.100.1", output)

            sessions = sorted((state_dir(root.resolve()) / "sessions").iterdir())
            events = [
                json.loads(line)
                for line in (sessions[-1] / "events.jsonl").read_text().splitlines()
            ]
            files = {(e["op"], e["path"]): e for e in events if e["kind"] == "file"}
            self.assertIn(("open", "src/main.py"), files, events)
            self.assertEqual(files[("open", "src/main.py")]["access"], "read-write")
            hidden = files[("open", "trials/t1/third_party/msgs")]
            self.assertEqual((hidden["access"], hidden["wall"]), ("hidden", True))
            self.assertIn(("open", "docs/guide.md"), files)  # a subprocess too
            dns = [
                e for e in events if e["kind"] == "dns" and e["name"] == "example.com"
            ]
            self.assertTrue(dns and dns[0]["wall"], events)
            self.assertTrue((sessions[-1] / "meta.json").read_text().count("ended"))
