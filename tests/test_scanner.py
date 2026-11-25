import subprocess
import tempfile
import unittest
from pathlib import Path

from coopedup.scanner import scan
from tests.fixtures import make_reference_project


class ScannerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_reference_project(Path(self.tmp.name))
        (self.root / ".gitignore").write_text("results/\n")
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        self.entries = {e.path: e for e in scan(self.root)}

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_outside_link(self) -> None:
        data = self.entries["data"]
        self.assertEqual(data.kind, "symlink")
        self.assertTrue(data.outside)
        self.assertEqual(data.link_target, "../outside-data")
        self.assertIn("link to outside the project: ../outside-data", data.warnings)

    def test_never_enters_the_outside_folder(self) -> None:
        self.assertFalse(any(p.startswith("data/") for p in self.entries))

    def test_secret_name_warning(self) -> None:
        self.assertTrue(any("secret" in w for w in self.entries[".env"].warnings))

    def test_gitignored_warns_only_at_the_top(self) -> None:
        self.assertTrue(self.entries["results"].gitignored)
        self.assertTrue(self.entries["results/r1"].gitignored)
        self.assertTrue(
            any("ignored by git" in w for w in self.entries["results"].warnings)
        )
        self.assertEqual(self.entries["results/r1"].warnings, ())

    def test_folder_size_adds_up(self) -> None:
        self.assertEqual(self.entries["src/sub/util.py"].size, len("content\n"))
        self.assertGreaterEqual(self.entries["src"].size, 2 * len("content\n"))

    def test_parents_come_first(self) -> None:
        paths = [e.path for e in scan(self.root)]
        self.assertLess(paths.index("src"), paths.index("src/sub"))


if __name__ == "__main__":
    unittest.main()
