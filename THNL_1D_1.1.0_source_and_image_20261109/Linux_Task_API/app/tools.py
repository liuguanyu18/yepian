from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from .chat_store import ChatStore
from .task_store import TaskStore

if TYPE_CHECKING:
    from .docker_runner import DockerRunner


ALLOWED_READ_PREFIXES = ("result.json", "task.json", "agents/")
ALLOWED_READ_SUFFIXES = {".json", ".jsonl", ".csv", ".md", ".txt", ".log"}


TOOL_DEFINITIONS: dict[str, dict[str, Any]] = {
    "start_turbine_optimization": {
        "name": "start_turbine_optimization",
        "description": "启动涡轮叶片一维设计优化任务，返回 run_id。",
        "enabled": True,
        "parameters": {
            "type": "object",
            "properties": {
                "input_text": {"type": "string", "description": "完整设计需求描述"},
                "chat_id": {"type": "string", "description": "可选：关联的统一会话 ID"},
            },
            "required": ["input_text"],
        },
    },
    "get_turbine_task_status": {
        "name": "get_turbine_task_status",
        "description": "查询涡轮设计任务的阶段、进度和累计统计。",
        "enabled": True,
        "parameters": {
            "type": "object",
            "properties": {"run_id": {"type": "string"}},
            "required": ["run_id"],
        },
    },
    "get_turbine_task_result": {
        "name": "get_turbine_task_result",
        "description": "获取最终推荐方案、约束校验结果和可行方案列表。",
        "enabled": True,
        "parameters": {
            "type": "object",
            "properties": {"run_id": {"type": "string"}},
            "required": ["run_id"],
        },
    },
    "stop_turbine_task": {
        "name": "stop_turbine_task",
        "description": "停止正在运行的涡轮设计任务。",
        "enabled": True,
        "parameters": {
            "type": "object",
            "properties": {"run_id": {"type": "string"}},
            "required": ["run_id"],
        },
    },
    "resume_turbine_task": {
        "name": "resume_turbine_task",
        "description": "恢复已停止或失败的涡轮设计任务。",
        "enabled": True,
        "parameters": {
            "type": "object",
            "properties": {"run_id": {"type": "string"}},
            "required": ["run_id"],
        },
    },
    "list_design_artifacts": {
        "name": "list_design_artifacts",
        "description": "列出设计任务的工作区成果文件元数据，不含文件内容。",
        "enabled": True,
        "parameters": {
            "type": "object",
            "properties": {"run_id": {"type": "string"}},
            "required": ["run_id"],
        },
    },
    "read_design_artifact": {
        "name": "read_design_artifact",
        "description": "读取受限的设计成果文件内容。Pi 日志、密钥和可执行文件不可读取。",
        "enabled": True,
        "parameters": {
            "type": "object",
            "properties": {
                "run_id": {"type": "string"},
                "path": {"type": "string", "description": "相对工作区路径"},
            },
            "required": ["run_id", "path"],
        },
    },
    "search_knowledge": {
        "name": "search_knowledge",
        "description": "在已接入的知识库中检索资料。知识库未接入时不可用。",
        "enabled": True,
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "top_k": {"type": "integer", "minimum": 1, "maximum": 50},
            },
            "required": ["query"],
        },
    },
    "get_document_content": {
        "name": "get_document_content",
        "description": "按文档 ID 和可选片段 ID 读取受限的知识库内容，不接受文件路径。",
        "enabled": True,
        "parameters": {"type": "object", "properties": {"document_id": {"type": "string"}, "chunk_id": {"type": "string"}}, "required": ["document_id"]},
    },
}


class ToolExecutor:
    """Unified, restricted tool surface for skills and external models."""

    def __init__(
        self,
        store: TaskStore,
        runner: Any,
        chat_store: ChatStore,
        *,
        project_name: str = "thnl",
        knowledge: Any = None,
    ) -> None:
        self.store = store
        self.runner = runner
        self.chat_store = chat_store
        self.project_name = project_name
        self.knowledge = knowledge

    def call(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        tool = TOOL_DEFINITIONS.get(tool_name)
        if tool is None:
            raise ValueError(f"unknown tool: {tool_name}")
        if not tool["enabled"]:
            raise RuntimeError(f"tool is not enabled: {tool_name}")
        method = getattr(self, tool_name, None)
        if method is None:
            raise ValueError(f"tool has no implementation: {tool_name}")
        return method(**arguments)

    def start_turbine_optimization(
        self,
        input_text: str,
        chat_id: str | None = None,
        *,
        knowledge_text: str | None = None,
        knowledge_meta: dict[str, Any] | None = None,
        attachments: list[dict[str, Any]] | None = None,
        release: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        meta = self.store.create(
            input_text,
            project_name=self.project_name,
            knowledge_text=knowledge_text,
            knowledge_meta=knowledge_meta,
            attachments=attachments,
            release=release,
        )
        run_id = meta["task_id"]
        try:
            meta = self.runner.start(run_id, resume=False)
        except Exception as exc:
            self.store.update(run_id, status="failed", error=str(exc))
            if chat_id:
                try:
                    self.chat_store.append_task(chat_id, run_id, input_text, status="failed")
                    self.store.update(run_id, chat_id=chat_id)
                except FileNotFoundError:
                    pass
            raise
        if chat_id:
            try:
                self.chat_store.append_task(chat_id, run_id, input_text, status=meta["status"])
                self.store.update(run_id, chat_id=chat_id)
            except FileNotFoundError:
                pass
        return {"run_id": meta["task_id"], "status": meta["status"]}

    def get_turbine_task_status(self, run_id: str) -> dict[str, Any]:
        self.runner.refresh(run_id)
        return self.store.progress(run_id)

    def get_turbine_task_result(self, run_id: str) -> dict[str, Any]:
        return self.store.final_result(run_id)

    def stop_turbine_task(self, run_id: str) -> dict[str, Any]:
        meta = self.runner.stop(run_id)
        return {"run_id": run_id, "status": meta["status"]}

    def resume_turbine_task(self, run_id: str) -> dict[str, Any]:
        meta = self.runner.refresh(run_id)
        if meta.get("status") == "running":
            raise RuntimeError("task is already running")
        meta = self.runner.start(run_id, resume=True)
        return {"run_id": run_id, "status": meta["status"]}

    def list_design_artifacts(self, run_id: str) -> list[dict[str, Any]]:
        return self.store.list_workspace_files(run_id)

    def read_design_artifact(self, run_id: str, path: str) -> dict[str, Any]:
        normalized = str(path or "").replace("\\", "/").lstrip("/")
        if not normalized or normalized in {".", ".."}:
            raise ValueError("invalid artifact path")
        if normalized.startswith("../") or "/../" in normalized:
            raise ValueError("path escapes workspace")
        if not normalized.startswith(ALLOWED_READ_PREFIXES):
            raise PermissionError("this artifact is not readable through the tool")
        suffix = Path(normalized).suffix.lower()
        if suffix not in ALLOWED_READ_SUFFIXES:
            raise PermissionError("this file type is not readable through the tool")
        return self.store.content(run_id, normalized, csv_limit=100)

    def search_knowledge(self, query: str, top_k: int = 5) -> dict[str, Any]:
        if self.knowledge is None:
            raise RuntimeError("knowledge service is not configured")
        from .models import KnowledgeQuery
        return self.knowledge.search(KnowledgeQuery(query=query, top_k=top_k))

    def get_document_content(self, document_id: str, chunk_id: str | None = None) -> dict[str, Any]:
        if self.knowledge is None:
            raise RuntimeError("knowledge service is not configured")
        return self.knowledge.document_content(document_id, chunk_id)


def public_tool_catalog() -> list[dict[str, Any]]:
    return [
        {
            "name": tool["name"],
            "description": tool["description"],
            "enabled": tool["enabled"],
            "parameters": tool["parameters"],
        }
        for tool in TOOL_DEFINITIONS.values()
    ]
