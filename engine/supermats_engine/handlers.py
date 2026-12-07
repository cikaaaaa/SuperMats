"""RPC methods exposed to the SketchUp extension."""

from __future__ import annotations

import platform
import sys

from . import __version__
from .providers import registry


def ping(_params: dict) -> dict:
    return {
        "pong": True,
        "engine_version": __version__,
        "python": platform.python_version(),
        "platform": sys.platform,
    }


def capabilities(_params: dict) -> dict:
    """What this engine build can do. Grows with each milestone."""
    return {
        "engine_version": __version__,
        "operations": [],  # filled in from M3
        "providers": registry.available(),
    }


METHODS = {
    "ping": ping,
    "capabilities": capabilities,
}
