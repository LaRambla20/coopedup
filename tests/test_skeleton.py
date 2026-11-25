import contextlib
import io
import unittest

from coopedup import __version__
from coopedup.assets import read_asset
from coopedup.cli import main


class SkeletonTest(unittest.TestCase):
    def test_version_flag(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as exit_:
            main(["--version"])
        self.assertEqual(exit_.exception.code, 0)
        self.assertEqual(out.getvalue().strip(), f"coopedup {__version__}")

    def test_packaged_asset_is_readable(self) -> None:
        self.assertIn("<title>coopedup</title>", read_asset("web/index.html"))


if __name__ == "__main__":
    unittest.main()
