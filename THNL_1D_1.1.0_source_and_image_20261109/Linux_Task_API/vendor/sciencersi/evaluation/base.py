"""Evaluator protocol."""

from __future__ import annotations

from abc import ABC, abstractmethod

from sciencersi.domain.runs import EvaluationResult
from sciencersi.hosts.base import HostAdapter


class Evaluator(ABC):
    @abstractmethod
    def evaluate(self, host: HostAdapter) -> EvaluationResult:
        """Evaluate the active host without modifying evaluator state."""
