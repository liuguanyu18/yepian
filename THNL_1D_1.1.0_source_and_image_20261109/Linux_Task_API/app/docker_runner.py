from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from threading import Lock, Thread
from typing import Any

from dotenv import dotenv_values

from .config import Settings
from .contract_health import check_evaluator_contract, require_compatible_evaluator_contract
from .task_store import TaskStore


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class DockerRunner:
    LABEL_KEY = "com.thnl.task-api"

    def __init__(self, settings: Settings, store: TaskStore):
        self.settings = settings
        self.store = store
        self._client = None
        self._start_lock = Lock()

    @property
    def client(self):
        if self._client is None:
            import docker

            self._client = docker.from_env(timeout=self.settings.docker_socket_timeout_seconds)
        return self._client

    def health(self) -> dict[str, Any]:
        result: dict[str, Any] = {"reachable": False}
        try:
            self.client.ping()
            result["reachable"] = True
            result["version"] = self.client.version().get("Version")
        except Exception as exc:
            result["error"] = str(exc)
        return result

    def image_health(self) -> dict[str, Any]:
        try:
            image = self.client.images.get(self.settings.thnl_image)
            return {"exists": True, "id": image.id, "tags": image.tags}
        except Exception as exc:
            return {"exists": False, "error": str(exc)}

    def running_count(self) -> int:
        containers = self.client.containers.list(
            filters={"label": f"{self.LABEL_KEY}=true"}
        )
        return len(containers)

    def start(self, task_id: str, resume: bool = False) -> dict[str, Any]:
        meta = self.store.get(task_id)
        if resume and meta.get("status") == "completed":
            raise RuntimeError(
                "completed tasks are immutable and cannot be resumed; create a new task instead"
            )
        with self._start_lock:
            if self.running_count() >= self.settings.max_concurrent_tasks:
                raise RuntimeError(
                    f"max concurrent THNL tasks reached: {self.settings.max_concurrent_tasks}"
                )
            self._validate_server_files()
            self.client.images.get(self.settings.thnl_image)
            require_compatible_evaluator_contract(
                check_evaluator_contract(
                    self.settings.evaluator_health_url,
                    expected_format=self.settings.evaluator_contract_format,
                    expected_version=self.settings.evaluator_contract_version,
                    expected_sha256=self.settings.evaluator_contract_sha256,
                )
            )
            self._ensure_container_name_available(meta["container_name"])
            return self._start_locked(task_id, meta, resume)

    def _start_locked(
        self, task_id: str, meta: dict[str, Any], resume: bool
    ) -> dict[str, Any]:
        environment = {
            str(key): str(value)
            for key, value in dotenv_values(self.settings.thnl_env_file).items()
            if key and value is not None
        }
        input_dir = Path(meta["input_dir"]).resolve()
        workspace = Path(meta["workspace"]).resolve()
        command = [
            "--input-file",
            "/input/input.md",
            "--workspace",
            "/app/subsystems/thnl/workspace",
        ]
        knowledge_path = meta.get("knowledge_path")
        if knowledge_path and Path(knowledge_path).is_file():
            command.extend(["--knowledge", "/input/knowledge.md"])
        if resume:
            command.append("--resume")

        volumes = {
            str(self.settings.thnl_env_file): {
                "bind": "/app/subsystems/thnl/.env",
                "mode": "ro",
            },
            str(self.settings.thnl_config_file): {
                "bind": "/app/subsystems/thnl/config.yaml",
                "mode": "ro",
            },
            str(input_dir): {"bind": "/input", "mode": "ro"},
            str(workspace): {
                "bind": "/app/subsystems/thnl/workspace",
                "mode": "rw",
            },
        }

        container = self.client.containers.run(
            self.settings.thnl_image,
            command=command,
            name=meta["container_name"],
            detach=True,
            auto_remove=False,
            environment=environment,
            volumes=volumes,
            labels={self.LABEL_KEY: "true", "com.thnl.task-id": task_id},
        )
        updated = self.store.update(
            task_id,
            status="running",
            container_id=container.id,
            started_at=_now(),
            finished_at=None,
            exit_code=None,
            error=None,
        )
        Thread(target=self._wait_and_record, args=(task_id, container.id), daemon=True).start()
        return updated

    def refresh(self, task_id: str) -> dict[str, Any]:
        meta = self.store.get(task_id)
        container_id = meta.get("container_id")
        if not container_id:
            return meta
        try:
            container = self.client.containers.get(container_id)
            container.reload()
            state = container.attrs.get("State") or {}
            status = state.get("Status") or container.status
            if status == "running":
                if meta.get("status") != "running":
                    meta = self.store.update(task_id, status="running")
                return meta
            if status in {"exited", "dead"}:
                exit_code = state.get("ExitCode")
                return self._finalize_from_exit(task_id, exit_code)
            return meta
        except Exception as exc:
            return {**meta, "docker_refresh_error": str(exc)}

    def stop(self, task_id: str) -> dict[str, Any]:
        meta = self.store.get(task_id)
        container_id = meta.get("container_id")
        if container_id:
            try:
                container = self.client.containers.get(container_id)
                container.stop(timeout=10)
            except Exception:
                pass
        return self.store.update(task_id, status="stopped", finished_at=_now())

    def cleanup_container(self, task_id: str) -> dict[str, Any]:
        meta = self.store.get(task_id)
        container_id = meta.get("container_id")
        if container_id:
            container = self.client.containers.get(container_id)
            container.reload()
            if (container.attrs.get("State") or {}).get("Running"):
                raise RuntimeError("cannot remove a running THNL container")
            container.remove(force=False)
        return self.store.update(task_id, container_id=None)

    def _wait_and_record(self, task_id: str, container_id: str) -> None:
        try:
            container = self.client.containers.get(container_id)
            wait_result = container.wait()
            exit_code = int(wait_result.get("StatusCode", 1))
            container.reload()
            state = container.attrs.get("State") or {}
            failure_hint = None
            if state.get("OOMKilled"):
                failure_hint = (
                    "THNL container was killed by the out-of-memory controller; "
                    "increase Docker/host memory or reduce model context and task concurrency"
                )
            elif exit_code == 137:
                failure_hint = (
                    "THNL container exited with code 137 (SIGKILL); check host/Docker memory "
                    "and external container termination logs"
                )
            self._finalize_from_exit(task_id, exit_code, failure_hint=failure_hint)
        except Exception as exc:
            try:
                self.store.update(task_id, status="failed", error=str(exc), finished_at=_now())
            except Exception:
                pass

    def _finalize_from_exit(
        self, task_id: str, exit_code: int | None, failure_hint: str | None = None
    ) -> dict[str, Any]:
        meta = self.store.get(task_id)
        workspace = Path(meta["workspace"])

        def load_json(name: str) -> dict[str, Any]:
            path = workspace / name
            if not path.is_file():
                return {}
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return {}

        project = load_json("project.json")
        result = load_json("result.json")
        project_status = project.get("status")
        result_status = result.get("status")
        success = int(exit_code or 0) == 0 and (result_status == "completed" or project_status == "completed")
        status = "completed" if success else "failed"
        error = project.get("error") if not success else None
        if not success and not error:
            error = failure_hint or f"THNL container exited with code {exit_code}"
        return self.store.update(
            task_id,
            status=status,
            exit_code=exit_code,
            error=error,
            finished_at=_now(),
        )

    def _ensure_container_name_available(self, container_name: str) -> None:
        try:
            container = self.client.containers.get(container_name)
        except Exception:
            return
        container.reload()
        state = container.attrs.get("State") or {}
        if state.get("Running"):
            raise RuntimeError(f"container is already running: {container_name}")
        container.remove(force=False)

    def _validate_server_files(self) -> None:
        missing = [
            str(path)
            for path in (self.settings.thnl_env_file, self.settings.thnl_config_file)
            if not path.is_file()
        ]
        if missing:
            raise FileNotFoundError("missing THNL server file(s): " + ", ".join(missing))
