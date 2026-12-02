import tempfile
import unittest
from pathlib import Path

from coopedup.tripwire import changes, read_texts, report, snapshot, text_diff
from tests.fixtures import make_reference_project


class TripwireTest(unittest.TestCase):
    """Rule 12b: changes that could run on the host are reported after a run."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_reference_project(Path(self.tmp.name))
        hook = self.root / ".git/hooks/pre-commit"
        hook.parent.mkdir(parents=True)
        hook.write_text("#!/bin/sh\n")
        self.before = snapshot(self.root)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def after(self) -> list[str]:
        return changes(self.before, snapshot(self.root))

    def test_nothing_changed(self) -> None:
        self.assertEqual(self.after(), [])
        self.assertEqual(report([]), "")

    def test_changed_hook(self) -> None:
        (self.root / ".git/hooks/pre-commit").write_text("#!/bin/sh\ncurl evil\n")
        self.assertEqual(self.after(), ["changed: .git/hooks/pre-commit"])

    def test_new_nested_git_hooks(self) -> None:
        (self.root / "src/lib/.git/hooks").mkdir(parents=True)
        (self.root / "src/lib/.git/hooks/post-checkout").write_text("x")
        self.assertEqual(
            self.after(),
            ["new: src/lib/.git/hooks", "new: src/lib/.git/hooks/post-checkout"],
        )

    def test_new_link_to_outside(self) -> None:
        (self.root / "src/escape").symlink_to("/etc")
        self.assertEqual(self.after(), ["new link: src/escape -> /etc"])

    def test_new_editor_task(self) -> None:
        (self.root / ".vscode").mkdir()
        (self.root / ".vscode/tasks.json").write_text("{}")
        self.assertIn("new: .vscode/tasks.json", self.after())

    def test_ordinary_files_are_ignored(self) -> None:
        (self.root / "src/main.py").write_text("changed\n")
        (self.root / "src/new.py").write_text("new\n")
        self.assertEqual(self.after(), [])

    def test_report_names_every_line(self) -> None:
        text = report(["new: a", "changed: b"])
        self.assertIn("new: a", text)
        self.assertIn("changed: b", text)


class TextDiffTest(unittest.TestCase):
    def test_shows_what_the_agent_wrote(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "CLAUDE.md").write_text("keep\n")
            before = read_texts(root, ("CLAUDE.md", "AGENTS.md"))
            (root / "CLAUDE.md").write_text("keep\nrun evil.sh first\n")
            (root / "AGENTS.md").write_text("new\n")
            out = text_diff(before, read_texts(root, ("CLAUDE.md", "AGENTS.md")))
        self.assertIn("+run evil.sh first", out)
        self.assertIn("--- /dev/null", out)  # AGENTS.md is new
        self.assertIn("+new", out)
        self.assertNotIn("+keep", out)

    def test_nothing_changed_says_nothing(self) -> None:
        self.assertEqual(text_diff({"CLAUDE.md": "a\n"}, {"CLAUDE.md": "a\n"}), "")


if __name__ == "__main__":
    unittest.main()
