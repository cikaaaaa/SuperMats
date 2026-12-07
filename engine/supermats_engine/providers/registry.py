"""Provider registry: picks an adapter by name from settings."""

from __future__ import annotations

from .base import Provider

_PROVIDERS: dict[str, type[Provider]] = {}


def register(cls: type[Provider]) -> type[Provider]:
    if not cls.name:
        raise ValueError("Provider needs a name")
    _PROVIDERS[cls.name] = cls
    return cls


def available() -> list[str]:
    return sorted(_PROVIDERS)


def get(name: str, **config) -> Provider:
    try:
        return _PROVIDERS[name](**config)
    except KeyError:
        raise KeyError(f"Unknown provider: {name}") from None
