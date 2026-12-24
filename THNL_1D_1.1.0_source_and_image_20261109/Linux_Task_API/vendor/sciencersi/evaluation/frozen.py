"""Hash-checked read-only evaluator configuration."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from sciencersi.domain.runs import EvaluationResult
from sciencersi.evaluation.replay import ReplayEvaluator
from sciencersi.hosts.base import HostAdapter


class FrozenEvaluator:
    def __init__(self, config_path: Path):
        self.config_path = config_path
        self._expected_hash = self._file_hash()
        data = json.loads(config_path.read_text(encoding="utf-8"))
        self.version = data["version"]
        self._delegate = ReplayEvaluator(data["tasks"], data["guard_tasks"], self.version)

    def _file_hash(self) -> str:
        return hashlib.sha256(self.config_path.read_bytes()).hexdigest()

    def _verify_frozen(self) -> None:
        if self._file_hash() != self._expected_hash:
            raise RuntimeError("frozen evaluator configuration has changed")

    def evaluate(self, host: HostAdapter) -> EvaluationResult:
        self._verify_frozen()
        return self._delegate.evaluate(host)
