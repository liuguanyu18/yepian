from __future__ import annotations

from contextlib import AbstractContextManager
from dataclasses import replace
import logging
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Sequence

from integrations.pi.session import PiModelConfig, PiProcessConfig, PiSession

logger = logging.getLogger(__name__)


WORKSPACE_BOUNDARY_TEMPLATE = """[Mandatory Workspace Boundary]
Your working directory is {workspace_dir}. The only authorized directory for this task is that working directory; any actions (read, write, edit, bash...) targeting paths outside it are not allowed. Input files referenced below already reside inside it.
"""


class PiConversation(AbstractContextManager["PiConversation"]):
    """One native Pi session that may receive several context-preserving prompts."""

    def __init__(
        self,
        agent: "PiAgent",
        run_index: int,
        sub_workspace_dir: str = None,
        no_tools: bool = False,
    ):
        self.agent = agent
        self.run_index = run_index
        process = replace(
            agent.process,
            session_name=f"{agent.process.session_name}-{run_index:03d}",
        )
        if no_tools:
            process = replace(process, no_tools=True)
        workspace_dir = agent.workspace_dir
        # All agents in this workspace share one `pi/` folder for their RPC
        # traces (sessions, rpc-events, audit.log), regardless of sub-workspace.
        pi_dir = agent.workspace_dir / "pi"
        if sub_workspace_dir:
            workspace_dir = (agent.workspace_dir / sub_workspace_dir).resolve()
            workspace_dir.mkdir(parents=True, exist_ok=True)
            # The sub-workspace is the agent's sandbox: allow it, and only it,
            # unless the caller overrides via set_allowed_paths afterwards.
            process = replace(
                process,
                allowed_paths=(str(workspace_dir) + "/",),
            )
        self.session = PiSession(workspace_dir, agent.model, process, pi_dir=pi_dir)
        self._closed = False

    def __enter__(self) -> "PiConversation":
        logger.info("Starting Pi conversation %d", self.run_index)
        self.session.start()
        initial_state = self.session.get_state()
        if not initial_state.get("sessionFile"):
            self.session.close()
            raise RuntimeError("Pi get_state returned no sessionFile at conversation startup.")
        logger.info("Pi native session allocated: %s", initial_state["sessionFile"])
        return self

    def prompt(self, message: str) -> str:
        if self._closed:
            raise RuntimeError("Cannot prompt a closed Pi conversation.")
        return self.session.prompt(
            self.agent.workspace_scoped_prompt(
                message, workspace_dir=self.session.workspace_dir
            )
        )

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        logger.info("Closing Pi conversation %d", self.run_index)
        self.session.close()

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.close()


class PiAgent:
    """Create isolated Pi conversations; prompts within one conversation share context."""

    def __init__(
        self,
        workspace_dir: Path,
        model: PiModelConfig,
        process: PiProcessConfig | None = None,
    ):
        self.workspace_dir = Path(workspace_dir).resolve()
        self.model = model
        self.process = process or PiProcessConfig()
        self._run_count = 0

    @classmethod
    def from_config(
        cls,
        workspace_dir: Path,
        model: Mapping[str, Any],
        pi: Optional[Mapping[str, Any]] = None,
    ) -> "PiAgent":
        return cls(
            workspace_dir=workspace_dir,
            model=PiModelConfig.from_mapping(model),
            process=PiProcessConfig.from_mapping(pi),
        )

    def set_allowed_paths(self, paths: Sequence[str | Path]) -> None:
        """
        Restrict the next Pi conversation to read/write/edit only within the
        given directories and/or files.

        Paths are resolved against the agent workspace. This only affects the
        next `prompt()` / `conversation()` call; existing conversations keep their
        original process configuration.
        """
        resolved = tuple(self._resolve_allowed_path(p) for p in paths)
        self.process = replace(self.process, allowed_paths=resolved)

    def clear_allowed_paths(self) -> None:
        """Clear any previously configured allowed paths (restore to cwd only)."""
        self.process = replace(self.process, allowed_paths=())

    def _resolve_allowed_path(self, path: str | Path) -> str:
        """Resolve a path relative to workspace, preserving trailing slash for directories."""
        path_str = str(path).strip()
        trailing_slash = path_str.endswith("/") or path_str.endswith("\\")
        p = Path(path_str).expanduser()
        if not p.is_absolute():
            p = (self.workspace_dir / p).expanduser()
        p = p.resolve(strict=False)
        result = str(p)
        if trailing_slash and not result.endswith("/"):
            result += "/"
        return result

    def conversation(
        self, sub_workspace_dir: str = None, no_tools: bool = False
    ) -> PiConversation:
        self._run_count += 1
        return PiConversation(self, self._run_count, sub_workspace_dir, no_tools)

    def workspace_scoped_prompt(
        self, message: str, workspace_dir: Path | None = None
    ) -> str:
        boundary_dir = Path(workspace_dir) if workspace_dir else self.workspace_dir
        boundary = WORKSPACE_BOUNDARY_TEMPLATE.format(workspace_dir=boundary_dir)
        return (
            f"{boundary}\n"
            "[Task Instructions]\n"
            f"{message}\n\n"
        )

    def prompt(self, message: str, sub_workspace_dir: str = None) -> str:
        with self.conversation(sub_workspace_dir) as conversation:
            return conversation.prompt(message)
