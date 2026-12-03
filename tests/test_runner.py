import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from coopedup.config import Config, PathRule
from coopedup.doctor import Facts, evaluate
from coopedup.generator import project_files
from coopedup.patterns import Mount, Plan, PlanError
from coopedup.runner import (
    Box,
    check_up_to_date,
    docker_run_args,
    host_dns_servers,
    image_tag,
    plan_tsv,
    project_id,
    remove_old_images,
    run,
    start_live_page,
)

PROJECT = Path("/home/u/proj")
PLAN = Plan(
    mounts=(
        Mount("docs", "read-only", True),
        Mount("results", "scratch", True),
        Mount("src", "read-write", True),
        Mount("src/secret", "hidden", True),
        Mount("src/.env", "hidden", False),
    ),
    notes=(),
)


def args_for(
    config: Config, plan: Plan = PLAN, extra: list[str] | None = None
) -> list[str]:
    return docker_run_args(
        project=PROJECT,
        config=config,
        plan=plan,
        image="coopedup-proj:abc",
        plan_file=Path("/state/mounts.tsv"),
        dns_file=Path("/state/upstream-dns.txt"),
        mode="agent",
        extra=extra or [],
        tty=False,
        git_identity={"GIT_AUTHOR_NAME": "Ada"},
    )


class DockerArgsTest(unittest.TestCase):
    def test_hardening_flags(self) -> None:
        args = args_for(Config())
        joined = " ".join(args)
        self.assertIn("--cap-drop ALL", joined)
        self.assertIn("--security-opt no-new-privileges", joined)
        self.assertIn("--read-only", args)
        for forbidden in (
            "--privileged",
            "docker.sock",
            "--network",
            "--net=",
            "--pid",
        ):
            self.assertNotIn(forbidden, joined)

    def test_root_can_forward_signals_to_the_agent(self) -> None:
        # tini (--init) runs as root and signals the uid 1000 agent: kill(2)
        # needs CAP_KILL for that, or tini stops the box on a terminal resize.
        joined = " ".join(args_for(Config()))
        self.assertIn("--init", joined)
        self.assertIn("--cap-add KILL", joined)

    def test_sealed_mounts(self) -> None:
        joined = " ".join(args_for(Config(mode="sealed")))
        self.assertNotIn("--tmpfs /workspace:", joined)
        self.assertIn(f"type=bind,source={PROJECT},target=/workspace ", joined)
        self.assertIn(
            f"type=bind,source={PROJECT}/docs,target=/workspace/docs,readonly", joined
        )
        self.assertIn(f"type=bind,source={PROJECT}/src,target=/workspace/src ", joined)
        self.assertIn("--tmpfs /workspace/results:uid=1000,gid=1000", joined)
        self.assertIn("--tmpfs /workspace/src/secret:mode=0555", joined)
        self.assertIn("source=/dev/null,target=/workspace/src/.env,readonly", joined)

    def test_open_mode_mounts_the_project(self) -> None:
        joined = " ".join(args_for(Config(mode="open")))
        self.assertIn(f"type=bind,source={PROJECT},target=/workspace ", joined)

    def test_secrets_by_name_only(self) -> None:
        args = args_for(Config(secret_env=("GH_TOKEN",)))
        self.assertIn("GH_TOKEN", args)  # docker takes the value from our env
        self.assertFalse(any(a.startswith("GH_TOKEN=") for a in args))

    def test_agent_args_come_last(self) -> None:
        args = args_for(Config(), extra=["-c"])
        self.assertEqual(args[-3:], ["coopedup-proj:abc", "agent", "-c"])

    def test_refuses_a_comma_in_a_path(self) -> None:
        plan = Plan((Mount("a,b", "read-only", True),), ())
        with self.assertRaisesRegex(PlanError, "comma"):
            args_for(Config(), plan)

    def test_plan_file(self) -> None:
        self.assertEqual(plan_tsv(PLAN).splitlines()[0], "read-only\tdocs")


class DnsTest(unittest.TestCase):
    def test_box_uses_the_monitor_for_dns(self) -> None:
        joined = " ".join(args_for(Config()))
        self.assertIn("--dns 127.0.0.1", joined)
        self.assertIn("target=/etc/coopedup/upstream-dns.txt,readonly", joined)

    def test_host_dns_servers_like_docker(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            first, second = Path(tmp, "resolv.conf"), Path(tmp, "systemd.conf")
            first.write_text("nameserver 127.0.0.53\noptions edns0\n")
            second.write_text(
                "nameserver 10.156.33.53\nnameserver 129.187.5.1\nnameserver fe80::1\n"
            )
            self.assertEqual(
                host_dns_servers((first, second)), ["10.156.33.53", "129.187.5.1"]
            )
            first.write_text("nameserver 192.168.1.1\n")
            self.assertEqual(host_dns_servers((first, second)), ["192.168.1.1"])
            self.assertEqual(
                host_dns_servers((Path(tmp, "missing"),)), ["8.8.8.8", "8.8.4.4"]
            )


class ReportTest(unittest.TestCase):
    def test_the_page_gets_what_the_agent_left(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "CLAUDE.md").write_text("a\n")
            plan = Plan((), (), unlocked=("CLAUDE.md",))
            box = Box("docker", [], root, Config(), plan, "box", root / "state")
            running, server = mock.Mock(), mock.Mock()

            def agent() -> int:
                (root / "CLAUDE.md").write_text("a\nb\n")
                (root / ".envrc").write_text("x\n")
                return 0

            running.process.wait.side_effect = agent
            with (
                mock.patch("coopedup.runner.prepare", return_value=box),
                mock.patch("coopedup.runner.start", return_value=running),
                mock.patch("coopedup.runner.start_live_page", return_value=server),
                mock.patch("coopedup.runner.remember_project"),
                mock.patch("sys.stdout"),
            ):
                self.assertEqual(run(root, "agent", []), 0)
        report = server.publish.call_args.args[0]
        self.assertEqual(report["changes"], ["new: .envrc", "changed: CLAUDE.md"])
        self.assertIn("+b\n", report["diff"])
        names = [c[0] for c in server.method_calls]
        self.assertLess(names.index("publish"), names.index("shutdown"))


class LivePageTest(unittest.TestCase):
    def test_opens_only_on_a_desktop_terminal(self) -> None:
        for desktop, tty, opened in (
            ({"DISPLAY": ":0"}, True, True),
            ({"WAYLAND_DISPLAY": "wayland-0"}, True, True),
            ({}, True, False),
            ({"DISPLAY": ":0"}, False, False),
        ):
            with (
                self.subTest(desktop=desktop, tty=tty),
                mock.patch("coopedup.gui.GuiServer"),
                mock.patch("coopedup.gui._open_quietly") as browser,
                mock.patch.dict(os.environ, desktop, clear=True),
                mock.patch("sys.stdin") as stdin,
                mock.patch("sys.stdout"),
            ):
                stdin.isatty.return_value = tty
                start_live_page(PROJECT, Path("/session"))
                self.assertEqual(browser.called, opened)


class ProjectTest(unittest.TestCase):
    def test_project_id_is_safe_for_docker(self) -> None:
        pid = project_id(Path("/x/My Project!"))
        self.assertRegex(pid, r"^my-project-[0-9a-f]{8}$")
        self.assertNotEqual(pid, project_id(Path("/y/My Project!")))

    def test_image_tag_follows_the_generated_files(self) -> None:
        files = {".coopedup/generated/Dockerfile": "A", ".coopedup/README.md": "x"}
        same = dict(files, **{".coopedup/README.md": "changed"})
        other = dict(files, **{".coopedup/generated/Dockerfile": "B"})
        self.assertEqual(image_tag(PROJECT, files), image_tag(PROJECT, same))
        self.assertNotEqual(image_tag(PROJECT, files), image_tag(PROJECT, other))

    def test_old_images_are_removed_but_not_the_new_one(self) -> None:
        listed = mock.Mock(stdout="coopedup-p:new\ncoopedup-p:old1\ncoopedup-p:old2\n")
        with mock.patch("subprocess.run", return_value=listed) as run:
            remove_old_images("docker", "coopedup-p:new")
        self.assertEqual(
            run.call_args_list[-1].args[0],
            ["docker", "image", "rm", "coopedup-p:old1", "coopedup-p:old2"],
        )

    def test_refuses_to_start_with_stale_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(PlanError, "Run 'coopedup generate' first"):
                check_up_to_date(root)
            config = Config(paths=(PathRule("x", "read-write"),))
            (root / "x").mkdir()
            (root / ".coopedup").mkdir()
            (root / ".coopedup/config.json").write_text(config.to_json())
            with self.assertRaisesRegex(PlanError, "don't match the config"):
                check_up_to_date(root)
            for rel, content in project_files(root).items():
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text(content)
            check_up_to_date(root)  # now fine


class DoctorTest(unittest.TestCase):
    GOOD = Facts(docker=True, docker_error=None, git=True, uid=1000, watches=524288)

    def failing(self, facts: Facts) -> list[str]:
        return [c.fix for c in evaluate(facts) if not c.ok]

    def test_all_good(self) -> None:
        self.assertEqual(self.failing(self.GOOD), [])

    def test_table(self) -> None:
        cases = [
            (
                Facts(False, "not installed", True, 1000, None),
                "apt install -y docker.io",
            ),
            (
                Facts(True, "permission denied while trying", True, 1000, None),
                "usermod -aG docker",
            ),
            (
                Facts(True, "Cannot connect to the Docker daemon", True, 1000, None),
                "systemctl enable --now docker",
            ),
            (Facts(True, None, True, 1001, None), "different owner"),
            (Facts(True, None, True, 1000, 8192), "max_user_watches"),
        ]
        for facts, fix in cases:
            with self.subTest(fix):
                self.assertTrue(any(fix in f for f in self.failing(facts)))


if __name__ == "__main__":
    unittest.main()
