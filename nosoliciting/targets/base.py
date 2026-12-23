from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from ..common import Log


@dataclass
class Inspection:
    version: str
    patched: bool


class Target(ABC):
    key: str
    name: str
    process_names: tuple[str, ...]

    @abstractmethod
    def find(self) -> Path | None:
        """Install root, or None if the app is not installed."""

    @abstractmethod
    def inspect(self, root: Path) -> Inspection: ...

    @abstractmethod
    def patch(self, root: Path, log: Log) -> list[str]:
        """Remove the ads. Raises AlreadyPatched / Unsupported / PatchError; writes nothing on failure."""

    @abstractmethod
    def restore(self, root: Path, log: Log) -> None: ...

    @abstractmethod
    def launch_path(self, root: Path) -> Path: ...

    @abstractmethod
    def watch_paths(self, root: Path) -> list[Path]:
        """Files the patch touches; used to wait out an update the app installs as it closes."""
