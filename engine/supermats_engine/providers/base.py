"""Interface every AI provider adapter implements.

Feature code talks only to this interface, so providers (fal.ai, Replicate,
local Real-ESRGAN, a future SuperMats relay) can be swapped with a setting.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path


class ProviderError(Exception):
    """A provider failed; callers fall back to offline processing."""


@dataclass
class CostEstimate:
    usd: float
    note: str = ""


@dataclass
class PbrMaps:
    maps: dict[str, Path] = field(default_factory=dict)  # e.g. {"normal": Path(...)}


class Provider(ABC):
    #: Stable identifier stored in settings, e.g. "fal".
    name: str = ""
    #: Operations this provider supports: "upscale", "seamless", "pbr".
    operations: list[str] = []
    #: True if the provider sends images over the internet.
    cloud: bool = True

    @abstractmethod
    def check_credentials(self) -> bool: ...

    @abstractmethod
    def estimate_cost(self, operation: str, width: int, height: int, **options) -> CostEstimate: ...

    def upscale(self, src: Path, dst: Path, scale: float, **options) -> Path:
        raise ProviderError(f"{self.name} does not support upscale")

    def make_seamless(self, src: Path, dst: Path, **options) -> Path:
        raise ProviderError(f"{self.name} does not support seamless")

    def generate_pbr(self, src: Path, out_dir: Path, maps: list[str] | None = None,
                     **options) -> PbrMaps:
        raise ProviderError(f"{self.name} does not support pbr")
