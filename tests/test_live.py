import importlib.util
import json
import os
import socket
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest import mock

from coopedup.live import (
    access_at,
    clean,
    end_session,
    follow,
    list_sessions,
    new_session,
)
from coopedup.patterns import Mount, Plan


def load_monitor() -> ModuleType:
    """The monitor ships as a template file; load it as a module to test it."""
    path = Path(__file__).parent.parent / "src/coopedup/templates/monitor.py"
    spec = importlib.util.spec_from_file_location("coopedup_monitor", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


monitor = load_monitor()


def query(name: str, qtype: int = 1) -> bytes:
    labels = b"".join(bytes([len(p)]) + p.encode() for p in name.split("."))
    return (
        struct.pack("!HHHHHH", 0x1234, 0x0100, 1, 0, 0, 0)
        + labels
        + b"\0"
        + (struct.pack("!HH", qtype, 1))
    )


class MonitorTest(unittest.TestCase):
    def test_grouping_counts_per_path_and_kind(self) -> None:
        grouper = monitor.Grouper()
        for _ in range(500):
            grouper.add("read", "src/big.csv")
        grouper.add("open", "src/big.csv")
        events = grouper.drain()
        self.assertEqual(
            {(e["op"], e["n"]) for e in events}, {("read", 500), ("open", 1)}
        )
        self.assertEqual(grouper.drain(), [])  # a flood becomes two lines

    def test_inotify_events_are_decoded(self) -> None:
        name = b"main.py\0\0\0"
        raw = struct.pack("iIII", 3, monitor.IN_OPEN, 0, len(name)) + name
        raw += struct.pack("iIII", 4, monitor.IN_OPEN | monitor.IN_ISDIR, 0, 0)
        self.assertEqual(
            monitor.parse_inotify(raw),
            [
                (3, monitor.IN_OPEN, "main.py"),
                (4, monitor.IN_OPEN | monitor.IN_ISDIR, ""),
            ],
        )
        self.assertEqual(
            monitor.decode_ops(monitor.IN_MODIFY | monitor.IN_OPEN), ["open", "write"]
        )

    def test_watcher_reports_the_first_look_but_not_its_own_setup(self) -> None:
        # Real inotify: the folder walk at setup is dropped, and the agent
        # opening a folder right after setup is still reported.
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(f"{tmp}/ws/trials/t1/msgs")
            patch = mock.patch.object(monitor, "WORKSPACE", f"{tmp}/ws")
            patch.start()
            self.addCleanup(patch.stop)
            grouper = monitor.Grouper()
            watcher = monitor.FileWatcher(monitor.Log(f"{tmp}/events.jsonl"), grouper)
            watcher.watch_tree(f"{tmp}/ws", quiet=False)
            watcher.discard_pending()
            threading.Thread(target=watcher.run, daemon=True).start()
            os.listdir(f"{tmp}/ws/trials/t1/msgs")
            time.sleep(0.3)
            seen = {(e["op"], e["path"]) for e in grouper.drain()}
        self.assertIn(("open", "trials/t1/msgs"), seen)
        self.assertNotIn(("open", "trials"), seen)  # that was our own walk

    def test_dns_question(self) -> None:
        name, qtype, end = monitor.parse_question(query("API.Anthropic.com", 28))
        self.assertEqual((name, qtype), ("api.anthropic.com", 28))
        self.assertEqual(end, len(query("API.Anthropic.com", 28)))
        self.assertIsNone(monitor.parse_question(b"\0" * 5))

    def test_sinkhole_answer(self) -> None:
        q = query("example.com")
        _, qtype, end = monitor.parse_question(q)
        reply = monitor.sinkhole_answer(q, qtype, end)
        self.assertEqual(reply[:2], q[:2])  # same id
        self.assertEqual(struct.unpack_from("!H", reply, 6)[0], 1)  # one answer
        self.assertTrue(reply.endswith(bytes([198, 51, 100, 1])))
        aaaa = query("example.com", 28)
        _, qtype, end = monitor.parse_question(aaaa)
        self.assertEqual(
            struct.unpack_from("!H", monitor.sinkhole_answer(aaaa, qtype, end), 6)[0], 0
        )

    def test_allowlist_is_exact(self) -> None:
        allowed = {"api.anthropic.com"}
        self.assertTrue(monitor.is_allowed("api.anthropic.com.", allowed))
        self.assertFalse(monitor.is_allowed("evil.api.anthropic.com", allowed))
        self.assertFalse(monitor.is_allowed("api.anthropic.com.evil.org", allowed))

    def test_dns_forwarder_sinkholes_and_logs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = monitor.Log(f"{tmp}/events.jsonl")
            server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            server.bind(("127.0.0.1", 0))
            never_leave: Any = mock.patch.object(monitor, "upstream_servers", list)
            never_leave.start()  # no real DNS server is asked
            self.addCleanup(never_leave.stop)
            threading.Thread(
                target=monitor.serve_dns, args=(log, set(), server), daemon=True
            ).start()
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
                client.settimeout(3)
                client.sendto(
                    query("exfiltrate-my-secret.example.com"), server.getsockname()
                )
                reply = client.recv(512)
            self.assertTrue(reply.endswith(bytes([198, 51, 100, 1])))
            time.sleep(0.1)
            line = json.loads(Path(f"{tmp}/events.jsonl").read_text().splitlines()[0])
            self.assertEqual((line["kind"], line["allowed"]), ("dns", False))


MOUNTS = [["results", "hidden"], ["docs", "read-only"]]
META: dict[str, Any] = {"mounts": MOUNTS, "projectMode": "open"}


class HostTest(unittest.TestCase):
    def test_access_at(self) -> None:
        self.assertEqual(access_at("results/x.csv", MOUNTS, "open"), "hidden")
        self.assertEqual(access_at("docs", MOUNTS, "open"), "read-only")
        self.assertEqual(access_at("src/a.py", MOUNTS, "open"), "read-write")
        # sealed: only a top-level item new since the start has no mount
        self.assertEqual(access_at("new.txt", MOUNTS, "sealed"), "read-write")
        self.assertEqual(access_at("resultsX", MOUNTS, "open"), "read-write")

    def test_clean_labels_walls(self) -> None:
        hidden = clean(
            '{"v":1,"t":1,"src":"observed","kind":"file","op":"open",'
            '"path":"results","n":1}',
            META,
        )
        assert hidden is not None
        self.assertEqual((hidden["access"], hidden["wall"]), ("hidden", True))
        dns = clean(
            '{"t":1,"src":"observed","kind":"dns","name":"x.org","allowed":false}', META
        )
        assert dns is not None
        self.assertTrue(dns["wall"])

    def test_clean_drops_anything_else(self) -> None:
        for line in (
            "not json",
            "[1]",
            '{"t":1,"src":"observed","kind":"rm -rf"}',
            '{"t":"x","src":"observed","kind":"dns"}',
            '{"t":1,"src":"made-up","kind":"file","path":"a"}',
            '{"t":1,"src":"observed","kind":"file","path":3}',
        ):
            with self.subTest(line):
                self.assertIsNone(clean(line, META))

    def test_sessions_and_follow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            plan = Plan((Mount("results", "hidden", True),), ())
            folder = new_session(
                state,
                mode="agent",
                project_mode="open",
                plan=plan,
                domains=("api.anthropic.com",),
            )
            (folder / "events.jsonl").write_text('{"a":1}\n')
            listed = list_sessions(state)
            self.assertEqual((listed[0]["id"], listed[0]["events"]), (folder.name, 1))
            self.assertIsNone(listed[0]["ended"])
            lines: list[str] = []

            def read() -> None:
                lines.extend(follow(folder, poll=0.05))

            reader = threading.Thread(target=read)
            reader.start()
            time.sleep(0.2)
            with (folder / "events.jsonl").open("a") as f:
                f.write('{"b":2}\n')
            time.sleep(0.2)
            end_session(folder)
            reader.join(timeout=3)
            self.assertEqual(lines, ['{"a":1}', '{"b":2}'])
            self.assertIsNotNone(list_sessions(state)[0]["ended"])


if __name__ == "__main__":
    unittest.main()
