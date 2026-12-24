"""Internal host-adapter contract used by the transaction controller."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from sciencersi.domain.patches import HarnessPatch


class HostAdapter(ABC):
    @abstractmethod
    def capabilities(self) -> dict[str, Any]:
        """Return supported slots and external-state limitations."""

    @abstractmethod
    def snapshot(self) -> str:
        """Capture active files and external state, returning a snapshot ID."""

    @abstractmethod
    def stage(self, patch: HarnessPatch) -> str:
        """Build an isolated candidate and return its stage ID."""

    @abstractmethod
    def activate(self, stage_id: str, fault_point: str | None = None) -> None:
        """Activate a candidate, optionally injecting a test fault."""

    @abstractmethod
    def rollback(self, snapshot_id: str) -> None:
        """Restore files and external state from a snapshot."""

    @abstractmethod
    def render(self) -> dict[str, Any]:
        """Return active content and hashes."""

    @abstractmethod
    def healthcheck(self) -> bool:
        """Validate active configuration and required state."""

    @abstractmethod
    def run_task(self, task_id: str) -> dict[str, Any]:
        """Run one deterministic task and return an auditable result."""
