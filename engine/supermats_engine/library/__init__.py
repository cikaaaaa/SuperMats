"""Material library stored on the user's computer (SQLite + image files)."""

from .store import Library, LibraryError

__all__ = ["Library", "LibraryError"]
