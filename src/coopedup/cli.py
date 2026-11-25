"""Command-line entry point."""

import argparse
from collections.abc import Sequence

from coopedup import __version__


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="coopedup", description="Keep your agent in a cage."
    )
    parser.add_argument(
        "--version", action="version", version=f"coopedup {__version__}"
    )
    parser.parse_args(argv)
    parser.print_help()
    return 0
