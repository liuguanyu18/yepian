from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
from tempfile import TemporaryDirectory
from threading import Lock, Thread
import time
from typing import Any, Deque, Dict, Mapping, Optional, Sequence
from uuid import uuid4

logger = logging.getLogger(__name__)


class PiRPCError(RuntimeError):
    pass


# Lowercase substrings that mark a PiRPCError as a transient server-side
# failure worth retrying (LLM API overloaded / rate limited / 5xx / network).
_RETRYABLE_ERROR_PATTERNS = (
    "overloaded",
    "rate limit",
    "429",
    "500",
    "502",
    "503",
    "504",
    "timeout",
    "timed out",
    "temporarily",
    "unavailable",
    "connection",
    "econnreset",
    "internal error",
)


def _is_retryable_error(exc: BaseException) -> bool:
    """Whether a prompt failure looks like a transient server-side error."""
    if isinstance(exc, TimeoutError):
        # The LLM server hung and the RPC idle timeout fired.
        return True
    if isinstance(exc, PiRPCError):
        message = str(exc).lower()
        return any(pattern in message for pattern in _RETRYABLE_ERROR_PATTERNS)
    return False


@dataclass(frozen=True)
class PiModelConfig:
    provider: str
    model: str
    api_key_env: str
    base_url_env: str | None = None
    api: str = "openai-completions"
    thinking: str | None = None
    context_window: int = 128000
    max_tokens: int = 16384
    max_tokens_field: str | None = None
    thinking_level: str = None

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "PiModelConfig":
        return cls(
            provider=str(data["provider"]),
            model=str(data["model"]),
            api_key_env=str(data["api_key_env"]),
            base_url_env=_optional_text(data.get("base_url_env")),
            api=str(data.get("api") or "openai-completions"),
            thinking=_optional_text(data.get("thinking")),
            context_window=int(data.get("context_window", 128000)),
            max_tokens=int(data.get("max_tokens", 16384)),
            max_tokens_field=_optional_text(data.get("max_tokens_field")),
            thinking_level=str(data["thinking_level"])
        )


@dataclass(frozen=True)
class PiProcessConfig:
    executable: str = "pi"
    session_name: str = "agentic-bo"
    idle_timeout_seconds: float = 1800.0
    tools: Sequence[str] = ()
    no_tools: bool = False
    record_rpc_events: bool = False
    max_retries: int = 3
    retry_base_delay_seconds: float = 2.0
    allowed_paths: Sequence[str] = ()
    extensions: Sequence[str] = ()

    @classmethod
    def from_mapping(cls, data: Optional[Mapping[str, Any]]) -> "PiProcessConfig":
        data = data or {}
        return cls(
            executable=str(data.get("executable") or "pi"),
            session_name=str(data.get("session_name") or "agentic-bo"),
            idle_timeout_seconds=float(data.get("idle_timeout_seconds", 1800.0)),
            tools=tuple(str(item) for item in (data.get("tools") or ())),
            no_tools=bool(data.get("no_tools", False)),
            record_rpc_events=bool(data.get("record_rpc_events", False)),
            max_retries=int(data.get("max_retries", 3)),
            retry_base_delay_seconds=float(data.get("retry_base_delay_seconds", 2.0)),
            allowed_paths=tuple(str(item) for item in (data.get("allowed_paths") or ())),
            extensions=tuple(str(item) for item in (data.get("extensions") or ())),
        )


class PiSession:
    """A Pi RPC process whose native session history belongs to one workspace."""

    def __init__(
        self,
        workspace_dir: Path,
        model: PiModelConfig,
        process: PiProcessConfig | None = None,
        session_path: Path | None = None,
        pi_dir: Path | None = None,
    ):
        # workspace_dir is the Pi process cwd AND the tool sandbox (audit-tools
        # resolves allowed paths and relative tool paths against it). pi internal
        # artifacts (sessions, rpc-events, audit.log) live under pi_dir instead,
        # so a sub-workspace conversation can still keep its pi traces in the
        # shared main-workspace `pi/` folder.
        self.workspace_dir = Path(workspace_dir).resolve()
        self.model = model
        self.config = process or PiProcessConfig()
        self.pi_dir = Path(pi_dir).resolve() if pi_dir else self.workspace_dir / "pi"
        self.session_dir = self.pi_dir / "sessions"
        self.session_path = Path(session_path).resolve() if session_path else None
        self.rpc_event_path = self.pi_dir / "rpc-events.jsonl"

        self._process: subprocess.Popen[bytes] | None = None
        self._model_config_dir: TemporaryDirectory[str] | None = None
        self._incoming: Queue[Any] = Queue()
        self._buffered: Deque[Dict[str, Any]] = deque()
        self._command_lock = Lock()
        self._rpc_event_records: list[Dict[str, Any]] = []
        self._rpc_message_record_indexes: Dict[str, int] = {}

    @property
    def is_running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def start(self) -> None:
        if self.is_running:
            return
        if self.session_path is not None and not self.session_path.is_file():
            raise FileNotFoundError(f"Pi session file does not exist: {self.session_path}")

        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.pi_dir.mkdir(parents=True, exist_ok=True)
        self.session_dir.mkdir(parents=True, exist_ok=True)
        if self.config.record_rpc_events:
            self._rpc_event_records = []
            self._rpc_message_record_indexes = {}
            self.rpc_event_path.write_bytes(b"")
        environment = self._build_environment()
        if self.config.allowed_paths:
            environment["PI_AUDIT_ALLOW"] = ";".join(self.config.allowed_paths)
        # Tell audit-tools.ts where to write audit.log so all agents in this
        # workspace share one `<workspace>/pi/audit.log` instead of one per
        # sub-workspace.
        environment.setdefault("PI_AUDIT_LOG", str(self.pi_dir / "audit.log"))
        try:
            self._process = subprocess.Popen(
                self.command(),
                cwd=str(self.workspace_dir),
                env=environment,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
            )
        except Exception:
            self._cleanup_model_config()
            raise
        Thread(target=self._read_stdout, name="pi-rpc-reader", daemon=True).start()
        Thread(target=self._read_stderr, name="pi-stderr-reader", daemon=True).start()

    def command(self) -> list[str]:
        command = [
            self.config.executable,
            "--mode",
            "rpc",
            "--session-dir",
            str(self.session_dir),
            "--name",
            self.config.session_name,
            "--provider",
            self.model.provider,
            "--model",
            self.model.model,
        ]
        if self.session_path is not None:
            command.extend(["--session", str(self.session_path)])
        if self.model.thinking:
            command.extend(["--thinking", self.model.thinking])
        if self.config.tools:
            command.extend(["--tools", ",".join(self.config.tools)])
        if self.config.no_tools:
            command.extend(["--no-tools"])
        for ext in self.config.extensions:
            command.extend(["-e", ext])
        return command

    def prompt(self, message: str) -> str:
        """Send a prompt, retrying transient server-side failures in the same session."""
        print("##########################")
        print(self.model.thinking_level)
        print("##########################")
        self.set_thinking_level(self.model.thinking_level)
        for attempt in range(self.config.max_retries + 1):
            try:
                return self._prompt_once(message)
            except (PiRPCError, TimeoutError) as exc:
                if attempt >= self.config.max_retries or not _is_retryable_error(exc):
                    raise
                delay = self.config.retry_base_delay_seconds * (2 ** attempt)
                logger.warning(
                    "Pi prompt failed with a transient error (attempt %d/%d), retrying in %.1fs: %s",
                    attempt + 1,
                    self.config.max_retries + 1,
                    delay,
                    exc,
                )
                time.sleep(delay)
        raise RuntimeError("Pi prompt retry loop exited unexpectedly.")

    def _prompt_once(self, message: str) -> str:
        self.send_command({"type": "prompt", "message": str(message)})
        self._wait_until_settled()
        state = self.get_state()
        messages = self.get_messages()
        self._verify_session_persistence(state, messages)
        response = self.send_command({"type": "get_last_assistant_text"})
        text = (response.get("data") or {}).get("text")
        if text is None:
            status = _last_assistant_status(messages)
            self._remove_rpc_event_trace()
            error_message = status.get("errorMessage")
            if error_message:
                raise PiRPCError(str(error_message))
            raise PiRPCError(json.dumps(status, ensure_ascii=False, separators=(",", ":")))
        self._remove_rpc_event_trace()
        return str(text)

    def send_command(self, command: Mapping[str, Any]) -> Dict[str, Any]:
        self.start()
        request = dict(command)
        request_id = str(request.get("id") or f"req-{uuid4().hex}")
        request["id"] = request_id

        with self._command_lock:
            self._write_rpc(request)
            while True:
                item = self._next_item()
                if item.get("type") == "response" and item.get("id") == request_id:
                    if not item.get("success"):
                        raise PiRPCError(str(item.get("error") or f"Pi rejected {request.get('type')}"))
                    return item
                self._buffered.append(item)

    def get_state(self) -> Dict[str, Any]:
        return dict(self.send_command({"type": "get_state"}).get("data") or {})

    def set_thinking_level(self, level: str) -> None:
        if level:
            print("set thinking level to ", level)
            self.send_command({"type": "set_thinking_level", "level": level})

    def get_messages(self) -> list[Dict[str, Any]]:
        data = self.send_command({"type": "get_messages"}).get("data") or {}
        return list(data.get("messages") or [])

    def get_entries(self, since: str | None = None) -> Dict[str, Any]:
        command: Dict[str, Any] = {"type": "get_entries"}
        if since:
            command["since"] = since
        return dict(self.send_command(command).get("data") or {})

    def bash(self, command: str) -> Dict[str, Any]:
        return self.send_command({"type": "bash", "command": str(command)})

    def new_session(self) -> Dict[str, Any]:
        return self.send_command({"type": "new_session"})

    def switch_session(self, session_path: Path) -> Dict[str, Any]:
        path = Path(session_path).resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Pi session file does not exist: {path}")
        return self.send_command({"type": "switch_session", "sessionPath": str(path)})

    def close(self) -> None:
        process = self._process
        self._process = None
        try:
            if process is not None:
                if process.stdin is not None:
                    process.stdin.close()
                if process.poll() is None:
                    try:
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.terminate()
                        try:
                            process.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait(timeout=5)
                if process.stdout is not None:
                    process.stdout.close()
                if process.stderr is not None:
                    process.stderr.close()
        finally:
            self._cleanup_model_config()
            self._remove_rpc_event_trace()

    def _build_environment(self) -> Dict[str, str]:
        environment = dict(os.environ)
        if not environment.get(self.model.api_key_env):
            raise RuntimeError(f"Missing Pi API key environment variable: {self.model.api_key_env}")
        environment.setdefault("PI_SKIP_VERSION_CHECK", "1")

        if self.model.base_url_env:
            base_url = environment.get(self.model.base_url_env)
            if not base_url:
                raise RuntimeError(f"Missing Pi base URL environment variable: {self.model.base_url_env}")
            self._model_config_dir = TemporaryDirectory(prefix="agentic-bo-pi-")
            config_dir = Path(self._model_config_dir.name)
            provider = {
                "baseUrl": base_url,
                "api": self.model.api,
                "apiKey": f"${self.model.api_key_env}",
                "models": [
                    {
                        "id": self.model.model,
                        "contextWindow": self.model.context_window,
                        "maxTokens": self.model.max_tokens,
                    }
                ],
            }
            if self.model.max_tokens_field:
                provider["compat"] = {"maxTokensField": self.model.max_tokens_field}
            (config_dir / "models.json").write_text(
                json.dumps({"providers": {self.model.provider: provider}}, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            environment["PI_CODING_AGENT_DIR"] = str(config_dir)
        return environment

    def _write_rpc(self, payload: Dict[str, Any]) -> None:
        process = self._require_process()
        if process.stdin is None:
            raise RuntimeError("Pi RPC stdin is unavailable.")
        process.stdin.write(json.dumps(payload, ensure_ascii=False).encode("utf-8") + b"\n")
        process.stdin.flush()

    def _read_stdout(self) -> None:
        process = self._require_process()
        if process.stdout is None:
            self._incoming.put(PiRPCError("Pi RPC stdout is unavailable."))
            return
        for raw_line in iter(process.stdout.readline, b""):
            line = raw_line[:-1] if raw_line.endswith(b"\n") else raw_line
            if line.endswith(b"\r"):
                line = line[:-1]
            if not line:
                continue
            try:
                item = json.loads(line.decode("utf-8"))
                if self.config.record_rpc_events:
                    self._record_rpc_event(item)
                self._incoming.put(item)
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._incoming.put(PiRPCError(f"Invalid JSONL from Pi: {exc}"))
                return
        if self._process is process:
            self._incoming.put(PiRPCError(f"Pi RPC stdout closed with process code {process.poll()}."))

    def _read_stderr(self) -> None:
        process = self._require_process()
        if process.stderr is None:
            logger.warning("Pi stderr pipe is unavailable")
            return
        for raw_line in iter(process.stderr.readline, b""):
            line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
            if line:
                logger.warning("Pi stderr: %s", line)

    def _wait_until_settled(self) -> None:
        error_message = ""
        while True:
            event = self._next_buffered_or_incoming()
            if event.get("type") in {"message_end", "turn_end"}:
                message = event.get("message") or {}
                if message.get("role") == "assistant" and message.get("stopReason") == "error":
                    error_message = str(message.get("errorMessage") or json.dumps(_assistant_status(message), ensure_ascii=False,separators=(",", ":"),))
            if event.get("type") == "agent_settled":
                if error_message:
                    raise PiRPCError(error_message)
                return

    def _next_buffered_or_incoming(self) -> Dict[str, Any]:
        if self._buffered:
            return self._buffered.popleft()
        return self._next_item()

    def _next_item(self) -> Dict[str, Any]:
        try:
            item = self._incoming.get(timeout=self.config.idle_timeout_seconds)
        except Empty as exc:
            raise TimeoutError(
                f"Pi RPC produced no message for {self.config.idle_timeout_seconds:g} seconds."
            ) from exc
        if isinstance(item, BaseException):
            raise item
        return item

    def _require_process(self) -> subprocess.Popen[bytes]:
        if self._process is None:
            raise RuntimeError("Pi RPC process has not been started.")
        return self._process

    def _cleanup_model_config(self) -> None:
        if self._model_config_dir is not None:
            self._model_config_dir.cleanup()
            self._model_config_dir = None

    def _remove_rpc_event_trace(self) -> None:
        if not self.config.record_rpc_events:
            return
        try:
            self.rpc_event_path.unlink(missing_ok=True)
            self._rpc_event_records = []
            self._rpc_message_record_indexes = {}
        except OSError as exc:
            logger.warning("Unable to remove Pi RPC event trace %s: %s", self.rpc_event_path, exc)

    def _record_rpc_event(self, event: Mapping[str, Any]) -> None:
        try:
            payload = dict(event)
            event_type = payload.get("type")
            if event_type == "message_update" and isinstance(payload.get("message"), Mapping):
                payload.pop("partial", None)

            role = _rpc_event_role(payload)
            if event_type in {"message_start", "message_update", "message_end", "turn_end"} and role:
                record_index = self._rpc_message_record_indexes.get(role)
                if event_type == "message_start" or record_index is None:
                    self._rpc_event_records.append(payload)
                    self._rpc_message_record_indexes[role] = len(self._rpc_event_records) - 1
                else:
                    self._rpc_event_records[record_index] = payload
            elif event_type == "message_update":
                if self._rpc_event_records and self._rpc_event_records[-1].get("type") == "message_update":
                    self._rpc_event_records[-1] = payload
                else:
                    self._rpc_event_records.append(payload)
            else:
                if (
                    event_type in {"message_end", "turn_end"}
                    and self._rpc_event_records
                    and self._rpc_event_records[-1].get("type") == "message_update"
                ):
                    self._rpc_event_records[-1] = payload
                else:
                    self._rpc_event_records.append(payload)

            self.rpc_event_path.write_text(
                "\n".join(
                    json.dumps(item, ensure_ascii=False, separators=(",", ":"))
                    for item in self._rpc_event_records
                )
                + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            logger.warning("Unable to write Pi RPC event trace %s: %s", self.rpc_event_path, exc)

    def _verify_session_persistence(
        self,
        state: Mapping[str, Any],
        messages: Sequence[Mapping[str, Any]],
    ) -> None:
        session_file = state.get("sessionFile")
        if not session_file:
            raise PiRPCError(
                "Pi get_state returned no sessionFile after agent_settled. "
                "Session persistence may be disabled or unsupported by this Pi version."
            )
        path = Path(str(session_file))
        if not path.is_file():
            raise PiRPCError(f"Pi reported sessionFile but it does not exist: {path}")
        if not messages:
            raise PiRPCError("Pi get_messages returned no messages after a completed prompt.")
        self.session_path = path.resolve()
        logger.info(
            "Pi native session persisted: %s (%d message(s))",
            self.session_path,
            len(messages),
        )


def _last_assistant_status(messages: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    for message in reversed(messages):
        if message.get("role") == "assistant":
            return _assistant_status(message)
    return {}


def _rpc_event_role(event: Mapping[str, Any]) -> str | None:
    for key in ("message", "partial"):
        message = event.get(key)
        if isinstance(message, Mapping) and message.get("role"):
            return str(message["role"])
    return None


def _assistant_status(message: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        key: message.get(key)
        for key in ("stopReason", "errorMessage", "usage", "provider", "model", "responseId")
        if message.get(key) is not None
    }


def _optional_text(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None
