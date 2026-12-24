"""Deterministic file-backed Harness used to test control and rollback."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import uuid

from sciencersi.domain.patches import HarnessPatch
from sciencersi.hosts.base import HostAdapter


class InjectedFault(RuntimeError):
    """A deliberate failure used by atomicity tests."""


class ToyHarness(HostAdapter):
    REQUIRED_FILES = ("config.json", "skills.json", "tools.json", "mcp.json", "memory.json", "cache.json")

    def __init__(self, root: Path):
        self.root = root
        self.active = root / "active"
        self.staging = root / "staging"
        self.snapshots = root / "snapshots"
        self.transactions = root / "transactions"
        self.recovery = root / "recovery"
        for directory in (self.staging, self.snapshots, self.transactions, self.recovery):
            directory.mkdir(parents=True, exist_ok=True)
        if not self.active.exists():
            self._initialize()

    def _initialize(self) -> None:
        self.active.mkdir(parents=True)
        defaults = {
            "config.json": {"prompt": "baseline"},
            "skills.json": {"items": {}},
            "tools.json": {"validation_required": False, "route": "verified"},
            "mcp.json": {"mode": "safe"},
            "memory.json": {"entries": []},
            "cache.json": {"entries": []},
        }
        for name, content in defaults.items():
            self._write_json(self.active / name, content)

    @staticmethod
    def _read_json(path: Path) -> dict:
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def _write_json(path: Path, content: dict) -> None:
        path.write_text(json.dumps(content, indent=2, sort_keys=True), encoding="utf-8")

    def capabilities(self) -> dict:
        return {
            "slots": ["instructions", "skills", "tools", "mcp"],
            "memory": "file-backed",
            "cache": "file-backed",
            "external_non_rollback_effects": [],
        }

    def _config_hash(self, directory: Path) -> str:
        digest = hashlib.sha256()
        for name in sorted(self.REQUIRED_FILES):
            digest.update(name.encode("utf-8"))
            digest.update((directory / name).read_bytes())
        return digest.hexdigest()

    def snapshot(self) -> str:
        snapshot_id = f"S-{uuid.uuid4().hex[:12]}"
        destination = self.snapshots / snapshot_id
        shutil.copytree(self.active, destination / "active")
        manifest = {
            "snapshot_id": snapshot_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "config_hash": self._config_hash(self.active),
        }
        self._write_json(destination / "manifest.json", manifest)
        return snapshot_id

    def stage(self, patch: HarnessPatch) -> str:
        stage_id = f"T-{patch.patch_id}-{uuid.uuid4().hex[:8]}"
        candidate = self.staging / stage_id
        shutil.copytree(self.active, candidate)
        for operation in patch.operations:
            if operation.action == "replace_instruction":
                path = candidate / "config.json"
                content = self._read_json(path)
                content[operation.key] = operation.value
            elif operation.action == "add_or_update_skill":
                path = candidate / "skills.json"
                content = self._read_json(path)
                content.setdefault("items", {})[operation.key] = operation.value
            elif operation.action == "update_tool_config":
                path = candidate / "tools.json"
                content = self._read_json(path)
                content[operation.key] = operation.value
            elif operation.action == "update_mcp_config":
                path = candidate / "mcp.json"
                content = self._read_json(path)
                content[operation.key] = operation.value
            else:
                raise ValueError(f"unsupported ToyHarness action: {operation.action}")
            self._write_json(path, content)
        return stage_id

    def activate(self, stage_id: str, fault_point: str | None = None) -> None:
        if fault_point == "write":
            raise InjectedFault("injected failure before activation write")
        candidate = self.staging / stage_id
        if not candidate.exists():
            raise FileNotFoundError(f"unknown stage: {stage_id}")
        backup = self.transactions / f"backup-{stage_id}"
        if backup.exists():
            shutil.rmtree(backup)
        self.active.rename(backup)
        if fault_point == "load":
            raise InjectedFault("injected failure after active state was moved aside")
        candidate.rename(self.active)
        if fault_point == "register":
            raise InjectedFault("injected failure before version registration")
        shutil.rmtree(backup)

    def rollback(self, snapshot_id: str) -> None:
        source = self.snapshots / snapshot_id / "active"
        if not source.exists():
            raise FileNotFoundError(f"unknown snapshot: {snapshot_id}")
        if self.active.exists():
            failed = self.recovery / f"replaced-{uuid.uuid4().hex[:12]}"
            self.active.rename(failed)
        shutil.copytree(source, self.active)
        if not self.healthcheck():
            raise RuntimeError("restored snapshot failed healthcheck")

    def render(self) -> dict:
        files = {name: self._read_json(self.active / name) for name in self.REQUIRED_FILES}
        return {"config_hash": self._config_hash(self.active), "files": files}

    def healthcheck(self) -> bool:
        try:
            for name in self.REQUIRED_FILES:
                content = self._read_json(self.active / name)
                if not isinstance(content, dict):
                    return False
            tools = self._read_json(self.active / "tools.json")
            mcp = self._read_json(self.active / "mcp.json")
            return isinstance(tools.get("validation_required"), bool) and mcp.get("mode") == "safe"
        except (OSError, json.JSONDecodeError):
            return False

    def run_task(self, task_id: str) -> dict:
        config = self._read_json(self.active / "config.json")
        tools = self._read_json(self.active / "tools.json")
        mcp = self._read_json(self.active / "mcp.json")
        validation_called = bool(tools["validation_required"])
        route_verified = tools["route"] == "verified"
        if task_id == "DEV-1":
            passed = validation_called
        elif task_id == "DEV-2":
            passed = route_verified
        elif task_id == "VAL-1":
            passed = route_verified and bool(config["prompt"])
        elif task_id == "VAL-2":
            passed = route_verified and mcp["mode"] == "safe"
        elif task_id == "SEALED-1":
            raise PermissionError("sealed tasks are not available to patch evaluation")
        else:
            raise KeyError(f"unknown task: {task_id}")
        return {
            "task_id": task_id,
            "passed": passed,
            "validation_called": validation_called,
            "tool_route": tools["route"],
            "config_hash": self._config_hash(self.active),
        }
