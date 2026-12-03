import contextlib
import io
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from coopedup import known
from coopedup.config import Config, PathRule
from coopedup.patterns import Mount, PlanError, build_plan
from coopedup.runner import (
    Box,
    new_since_last_run,
    remember_project,
    run,
    wait_for_start,
)
from tests.fixtures import make_reference_project


def rules(*pairs: tuple[str, str]) -> tuple[PathRule, ...]:
    return tuple(PathRule(p, a) for p, a in pairs)


class KnownTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_reference_project(Path(self.tmp.name))
        self.state = Path(self.tmp.name) / "state"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def new(self, config: Config | None = None) -> list[str]:
        config = config or Config(mode="open")
        with contextlib.redirect_stdout(io.StringIO()):
            return new_since_last_run(
                self.root, self.state, build_plan(self.root, config), config.mode
            )

    def save_list(self, config: Config | None = None) -> None:
        plan = build_plan(self.root, config or Config(mode="open"))
        known.save(self.state, known.listing(self.root, plan))

    def test_listing_skips_inside_hidden_folders_and_links(self) -> None:
        config = Config(mode="open", paths=rules(("results", "hidden")))
        found = known.listing(self.root, build_plan(self.root, config))
        self.assertIn("results", found)  # by name only
        self.assertNotIn("results/r1", found)
        self.assertIn("data", found)  # the link, never what's behind it
        self.assertNotIn("data/secret.csv", found)
        self.assertIn("src/sub/util.py", found)

    def test_without_a_list_nothing_starts(self) -> None:
        with self.assertRaisesRegex(known.Unreviewed, "no record"):
            self.new()
        self.assertFalse(self.state.exists())  # and none is made quietly

    def test_a_new_folder_is_one_item(self) -> None:
        self.save_list()
        (self.root / "exports/2026").mkdir(parents=True)
        (self.root / "exports/2026/a.csv").write_text("x\n")
        (self.root / "src/scrape.py").write_text("x\n")
        self.assertEqual(self.new(), ["exports", "src/scrape.py"])

    def test_new_items_are_hidden_unless_a_rule_names_them(self) -> None:
        (self.root / "notes.txt").write_text("x\n")
        (self.root / "trials/t3/third_party/msgs").mkdir(parents=True)
        (self.root / "docs/new").mkdir()
        config = Config(mode="open", paths=rules(("docs/*", "read-only")))
        new = ["docs/new", "notes.txt", "trials/t3"]
        plan = build_plan(self.root, config, new=new)
        self.assertIn(Mount("notes.txt", "hidden", False), plan.mounts)
        self.assertIn(Mount("trials/t3", "hidden", True), plan.mounts)
        # docs/* names docs/new itself: the rule decides, not "new"
        self.assertIn(Mount("docs/new", "read-only", True), plan.mounts)

    def test_a_new_link_stays_a_link(self) -> None:
        (self.root / "guide").symlink_to("docs/guide.md")
        plan = build_plan(self.root, Config(mode="open"), new=["guide"])
        self.assertFalse(any(m.path == "guide" for m in plan.mounts))

    def test_agent_files_become_known_but_undecided_stay_new(self) -> None:
        self.save_list()
        (self.root / "mine.txt").write_text("x\n")  # added by you
        config = Config(mode="open")
        new = self.new(config)
        self.assertEqual(new, ["mine.txt"])
        plan = build_plan(self.root, config, new=new)
        (self.root / "src/made_by_agent.py").write_text("x\n")  # during the run
        box = Box("docker", [], self.root, config, plan, "n", self.state, tuple(new))
        remember_project(box)
        self.assertEqual(self.new(config), ["mine.txt"])

    def test_opening_a_hidden_folder_opens_what_is_inside(self) -> None:
        hidden = Config(mode="open", paths=rules(("results", "hidden")))
        self.save_list(hidden)
        (self.root / "results/r2.csv").write_text("x\n")  # added while hidden
        self.assertEqual(self.new(Config(mode="open")), [])

    def test_sealed_top_level_is_never_new(self) -> None:
        self.save_list()
        (self.root / "notes.txt").write_text("x\n")  # hidden by sealed anyway
        (self.root / "src/scrape.py").write_text("x\n")
        sealed = Config(mode="sealed", paths=rules(("src", "read-write")))
        self.assertEqual(self.new(sealed), ["src/scrape.py"])

    def test_coopedups_own_files_are_never_new(self) -> None:
        self.save_list()
        for rel in (".coopedup/config.json", ".claude/settings.json", ".gitattributes"):
            (self.root / rel).parent.mkdir(exist_ok=True)
            (self.root / rel).write_text("x\n")
        (self.root / ".claude/agents").mkdir()  # yours, next to coopedup's
        self.assertEqual(self.new(), [".claude/agents"])

    def test_too_many_new_items_fail_closed(self) -> None:
        self.save_list()
        for i in range(known.LIMIT + 1):
            (self.root / f"f{i}.txt").write_text("x\n")
        with self.assertRaisesRegex(PlanError, "too many to hide"):
            self.new()

    def test_a_line_break_in_a_name_cant_fake_an_entry(self) -> None:
        (self.root / "x\nsecret").write_text("x\n")
        self.save_list()
        (self.root / "secret").mkdir()
        self.assertEqual(self.new(), ["secret"])

    def test_a_damaged_list_fails_closed(self) -> None:
        self.state.mkdir()
        for text in ("{not json", "{}", "[1]", ""):
            with self.subTest(text=text):
                (self.state / known.FILE).write_text(text)
                with self.assertRaises(known.Unreviewed):
                    self.new()
                # and it isn't replaced behind the user's back
                self.assertEqual((self.state / known.FILE).read_text(), text)

    def test_run_waits_for_the_page_or_refuses(self) -> None:
        server = mock.Mock()
        prepare = mock.Mock(side_effect=known.Unreviewed("no record"))
        for terminal, page in ((True, False), (False, True), (True, True)):
            with (
                self.subTest(terminal=terminal, page=page),
                mock.patch("coopedup.runner.prepare", prepare),
                mock.patch(
                    "coopedup.runner.start_setup_page", return_value=server
                ) as opened,
                mock.patch("coopedup.runner.wait_for_start") as wait,
                mock.patch("sys.stdin.isatty", return_value=terminal),
                contextlib.redirect_stdout(io.StringIO()),
                self.assertRaises(known.Unreviewed),  # nothing was saved
            ):
                run(self.root, "agent", [], live_page=page)
            self.assertEqual(opened.called, terminal and page)
        wait.assert_called_once_with(server, typed=False)
        server.shutdown.assert_called_once()

    def test_typing_start_is_not_a_review(self) -> None:
        lines = io.StringIO("start\n")  # then the end of input
        out = io.StringIO()
        with (
            mock.patch("sys.stdin", lines),
            mock.patch("select.select", return_value=([lines], [], [])),
            contextlib.redirect_stdout(out),
        ):
            wait_for_start(self.page(), typed=False)
        self.assertIn("use the page", out.getvalue())

    def page(self) -> mock.Mock:
        return mock.Mock(start_event=threading.Event(), closed=threading.Event())

    def test_closing_the_page_never_starts_the_box(self) -> None:
        page = self.page()
        page.closed.set()
        with (
            contextlib.redirect_stdout(io.StringIO()),
            self.assertRaisesRegex(PlanError, "closed the page"),
        ):
            wait_for_start(page)


if __name__ == "__main__":
    unittest.main()
