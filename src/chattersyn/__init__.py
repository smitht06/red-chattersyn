"""ChatterSyn — Chatterino-style dual chat client for Twitch + YouTube live chat."""

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _installed_version

__version__ = "0.10.22"


def version() -> str:
    """The running version: package metadata, else ``__version__`` (frozen builds have
    no dist-info; scripts/release.sh keeps it in step with pyproject.toml)."""
    try:
        return _installed_version("chattersyn")
    except PackageNotFoundError:
        return __version__
