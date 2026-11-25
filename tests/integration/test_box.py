"""Starts real boxes with Docker. Run with `make test-integration` in your own
terminal (the agent that builds coopedup must not get the Docker socket).

Each test starts one box in exec mode and runs a list of checks inside it.
Each check prints PASS or FAIL with its name, so a failure says exactly what.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from coopedup.config import Config, PathRule
from coopedup.generator import project_files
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
check tmp-can-run-scripts   sh -c 'echo "exit 0">/tmp/t; chmod +x /tmp/t; /tmp/t'
check http-port-80-blocked  sh -c '! curl -s --max-time 5 http://api.anthropic.com/'
check anthropic-reachable   curl -s --max-time 10 -o /dev/null https://api.anthropic.com
"""


def make_project(base: Path, config: Config) -> Path:
    root = make_reference_project(base)
    subprocess.run(["git", "init", "-q", str(root)], check=True)  # makes .git/hooks
    (root / ".vscode").mkdir()
    (root / ".vscode/tasks.json").write_text("{}\n")
    (root / ".coopedup").mkdir()
    (root / ".coopedup/config.json").write_text(config.to_json())
    for rel, content in project_files(root).items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(content)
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
        self.assert_checks(result, 16 + 16)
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
check only-listed-paths    sh -c '[ "$(ls -A /workspace | tr "\n" " ")" = "docs src " ]'
check src-writable         sh -c 'touch src/x && rm src/x'
check docs-read-only       sh -c '! touch docs/x'
check new-top-level-file   touch /workspace/new-file
"""
        result = box(root, checks)
        self.assert_checks(result, 16 + 4)
        self.assertFalse((root / "new-file").exists(), "a sealed file reached the host")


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

    def verify(self, config: Config) -> None:
        root = make_project(self.base, config)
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
        self.assertIn("All checks passed.", output)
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
