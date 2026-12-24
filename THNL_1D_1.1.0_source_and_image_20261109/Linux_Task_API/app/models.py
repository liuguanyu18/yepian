from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class KnowledgeQuery(BaseModel):
    source_id: str | None = Field(default=None, description="Optional knowledge collection identifier")
    query: str | None = Field(default=None, description="Retrieval query; defaults to input_text")
    top_k: int = Field(default=5, ge=1, le=50)
    filters: dict[str, Any] = Field(default_factory=dict)


class TaskCreateRequest(BaseModel):
    input_text: str = Field(min_length=1, description="UTF-8 THNL task text written to input/input.md")
    knowledge: KnowledgeQuery | None = Field(
        default=None,
        description="Optional knowledge retrieval request. Omit to run without an external knowledge base.",
    )
    attachments: list[AttachmentInput] = Field(default_factory=list, max_length=10)
    chat_id: str | None = Field(
        default=None,
        description="Optional unified conversation id to attach the created design task to.",
    )


class KnowledgeSearchRequest(BaseModel):
    query: str = Field(min_length=1)
    source_id: str | None = None
    top_k: int = Field(default=5, ge=1, le=50)
    filters: dict[str, Any] = Field(default_factory=dict)


class KnowledgeDocumentUpload(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    content_base64: str = Field(min_length=1, max_length=70_000_000)
    source: str | None = Field(default=None, max_length=500)
    collection: str = Field(default="aerospace", min_length=1, max_length=100)


class AttachmentInput(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    content: str | None = Field(default=None, max_length=20000)
    content_type: str = Field(default="text", max_length=64)


class AssistantMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=20000)


class AssistantRequest(BaseModel):
    message: str = Field(min_length=1, max_length=20000)
    history: list[AssistantMessage] = Field(default_factory=list, max_length=20)
    chat_id: str | None = None
    attachments: list[AttachmentInput] = Field(default_factory=list, max_length=10)
    retrieval_mode: Literal["auto", "knowledge", "off"] = "auto"


class AssistantResponse(BaseModel):
    mode: Literal["general", "knowledge_qa", "turbine_design", "unsupported_professional_tool"]
    answer: str
    chat_id: str | None = None
    title: str | None = None
    skill: str | None = None
    sources: list[dict[str, Any]] = Field(default_factory=list)
    phase2_job_id: str | None = None
    phase2_run_id: str | None = None


class TaskCreateResponse(BaseModel):
    run_id: str = Field(description="Run id in YYYYMMDD_HHMMSS_<project_name> format")
    status: str


class TaskStatusResponse(BaseModel):
    run_id: str
    status: str
    container_name: str | None = None
    container_id: str | None = None
    exit_code: int | None = None
    error: str | None = None
    workspace: str
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    chat_id: str | None = None


class StopResponse(BaseModel):
    run_id: str
    status: str


class Phase2FromPointRequest(BaseModel):
    round_index: int = Field(ge=0)
    candidate_id: str = Field(min_length=1, max_length=128)
    evaluation_id: str = Field(min_length=1, max_length=128)
    result_index: int = Field(ge=0)
    point_index: int = Field(ge=1, description="Feasible point_index from the run result")
    geometry_mode: Literal["reference", "template"] = "template"
    cctx_path: str | None = Field(default=None, description="Optional CCTX override or template; defaults to the packaged reference blade")
    s1_inlet_span: list[int] = Field(default_factory=lambda: [10, 50, 90])


class Phase2PdfExportRequest(BaseModel):
    html: str = Field(min_length=1, description="Self-contained grouped report HTML with inlined images")
    filename: str | None = Field(default=None, max_length=200, description="Suggested download filename")


class ModelSettingsResponse(BaseModel):
    model_type: str = "云端模型"
    vendor: str = "自定义"
    model: str
    base_url: str
    temperature: float = Field(default=0.7, ge=0, le=2)
    api_key_configured: bool = False
    api_key_hint: str | None = None


class ModelSettingsUpdate(BaseModel):
    model_type: str = Field(default="云端模型", min_length=1, max_length=50)
    vendor: str = Field(default="自定义", min_length=1, max_length=100)
    model: str = Field(min_length=1, max_length=200)
    base_url: str = Field(min_length=1, max_length=2000)
    api_key: str | None = Field(default=None, max_length=4000)
    temperature: float = Field(default=0.7, ge=0, le=2)


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    docker: dict[str, Any]
    image: dict[str, Any]
    config_files: dict[str, Any]
    evaluator: dict[str, Any]
    phase2: dict[str, Any] | None = None
