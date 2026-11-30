"""Templates and web assets shipped inside the package."""

from importlib.resources import files


def read_bytes(path: str) -> bytes:
    """Return a packaged binary file, e.g. an image."""
    return files("coopedup").joinpath(path).read_bytes()


def read_asset(path: str) -> str:
    """Return a packaged text file, e.g. ``read_asset("web/index.html")``."""
    return files("coopedup").joinpath(path).read_text(encoding="utf-8")
