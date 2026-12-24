from __future__ import annotations

from pathlib import Path
from typing import Any
import base64
import json
import os
import re
import secrets
import subprocess
import tempfile
import unicodedata
from urllib.parse import quote

import requests
import yaml
from dotenv import dotenv_values
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from . import governance
from .config import Settings
from .contract_health import check_evaluator_contract
from .docker_runner import DockerRunner
from .models import (
    AssistantRequest,
    AssistantResponse,
    HealthResponse,
    ModelSettingsResponse,
    ModelSettingsUpdate,
    KnowledgeQuery,
    KnowledgeSearchRequest,
    KnowledgeDocumentUpload,
    Phase2FromPointRequest,
    Phase2PdfExportRequest,
    StopResponse,
    TaskCreateRequest,
    TaskCreateResponse,
    TaskStatusResponse,
)
from .model_settings import (
    ensure_default_model_settings,
    read_model_settings,
    restore_default_model_settings,
    write_model_settings,
)
from .assistant import AssistantGateway
from .chat_store import ChatStore
from .harness.decision import HarnessBaselineNotDiscriminating
from .harness.service import (
    HarnessBusy,
    HarnessDisabled,
    HarnessMisconfigured,
    HarnessService,
)
from .knowledge import KnowledgeGateway
from .skills import SKILLS
from .task_store import TaskStore
from .tools import ToolExecutor, public_tool_catalog


settings = Settings.from_env()
store = TaskStore(
    settings.data_root,
    file_preview_max_bytes=settings.file_preview_max_bytes,
    csv_preview_max_rows=settings.csv_preview_max_rows,
)
runner = DockerRunner(settings, store)
knowledge_gateway = KnowledgeGateway(settings)
assistant_gateway = AssistantGateway(settings, knowledge_gateway)
chat_store = ChatStore(settings.data_root)

GOVERNANCE_DIR = settings.data_root / "_governance"
GOVERNANCE_LEDGER = governance.VersionLedger(GOVERNANCE_DIR / "versions.jsonl")


def _record_harness_transaction(event: dict[str, Any]) -> None:
    """把 harness 事务追加到 P0 版本账本（只追加，不改历史行）。"""

    GOVERNANCE_LEDGER.append("harness_transaction", event)


# harness 治理面：开关关闭时不会创建任何目录，也不会改变既有接口输出。
harness_service = HarnessService(
    settings,
    busy_probe=lambda: any(meta.get("status") == "running" for meta in store.list()),
    on_transaction=_record_harness_transaction,
)


def _optional_path(env_name: str) -> Path | None:
    value = os.getenv(env_name, "").strip()
    return Path(value) if value else None


GOVERNANCE_POLICY = governance.GovernancePolicy(
    governance.default_read_only_targets(
        evaluator_root=_optional_path("THNL_EVALUATOR_ROOT"),
        input_contract_path=_optional_path("THNL_INPUT_CONTRACT_PATH"),
        sealed_test_set=_optional_path("THNL_SEALED_TEST_SET"),
        release_rules=_optional_path("THNL_RELEASE_RULES"),
        resource_ledger=GOVERNANCE_DIR,
    )
)

app = FastAPI(
    title="THNL Task API",
    version="1.3.0",
    description="THNL task control and result API.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["*"],
)


def _status_response(meta: dict[str, Any]) -> TaskStatusResponse:
    return TaskStatusResponse(
        run_id=meta["task_id"],
        status=meta["status"],
        container_name=meta.get("container_name"),
        container_id=meta.get("container_id"),
        exit_code=meta.get("exit_code"),
        error=meta.get("error"),
        workspace=meta["workspace"],
        created_at=meta["created_at"],
        started_at=meta.get("started_at"),
        finished_at=meta.get("finished_at"),
        chat_id=meta.get("chat_id"),
    )


def _not_found(run_id: str) -> HTTPException:
    return HTTPException(status_code=404, detail=f"run not found: {run_id}")


def _require_knowledge_admin(x_knowledge_admin_token: str | None = Header(default=None)) -> None:
    expected = settings.knowledge_admin_token
    if expected and (not x_knowledge_admin_token or not secrets.compare_digest(x_knowledge_admin_token, expected)):
        raise HTTPException(status_code=403, detail="knowledge administration token is invalid")


def _require_rsi_admin(x_thnl_rsi_token: str | None = Header(default=None)) -> None:
    """harness 写接口鉴权：关闭时 404，未配置令牌时 503（fail-closed），令牌不符 403。"""

    if not settings.thnl_rsi_enabled:
        raise HTTPException(status_code=404, detail="harness governance is disabled")
    expected = settings.thnl_rsi_admin_token
    if not expected:
        raise HTTPException(status_code=503, detail="THNL_RSI_ADMIN_TOKEN is not configured")
    if not x_thnl_rsi_token or not secrets.compare_digest(x_thnl_rsi_token, expected):
        raise HTTPException(status_code=403, detail="harness administration token is invalid")


def _project_name() -> str:
    if settings.thnl_config_file.is_file():
        try:
            config = yaml.safe_load(settings.thnl_config_file.read_text(encoding="utf-8")) or {}
            return str(config.get("project_name") or "thnl")
        except Exception:
            pass
    return "thnl"


def _release_fingerprint() -> dict[str, Any]:
    """当前发布版本的完整指纹；契约身份缺失时直接拒绝，而不是记为未知。"""

    model_config_sha = (
        governance.file_sha256(settings.thnl_config_file)
        if settings.thnl_config_file.is_file()
        else ""
    )
    return governance.build_release_fingerprint(
        image=settings.thnl_image,
        input_contract={
            "format": settings.evaluator_contract_format,
            "version": settings.evaluator_contract_version,
            "sha256": settings.evaluator_contract_sha256,
        },
        model_config_sha256=model_config_sha,
        evaluator_binary_sha256=settings.evaluator_exe_sha256,
        runtime_policy={"max_concurrent_tasks": 1},
        # 仅开关开启时加入 harness facet；关闭时指纹与接入前逐字节一致。
        harness=harness_service.fingerprint() if settings.thnl_rsi_enabled else None,
    )


def _safe_release_fingerprint() -> dict[str, Any]:
    """只读治理面用的指纹：harness 未就绪时返回错误而不是抛出。"""

    try:
        return _release_fingerprint()
    except Exception as error:
        return {"error": str(error)}


tool_executor = ToolExecutor(
    store,
    runner,
    chat_store,
    project_name=_project_name(),
    knowledge=knowledge_gateway,
)


def _model_config_health() -> dict[str, Any]:
    env_exists = settings.thnl_env_file.is_file()
    values = dotenv_values(settings.thnl_env_file) if env_exists else {}
    base_url = str(values.get("OPENAI_BASE_URL") or "").strip()
    api_key = str(values.get("OPENAI_API_KEY") or "").strip()
    placeholder_keys = {"sk-...", "your-api-key", "replace-me"}
    api_key_configured = bool(api_key and api_key.lower() not in placeholder_keys)
    base_url_configured = bool(base_url.startswith(("http://", "https://")))
    return {
        "env_exists": env_exists,
        "env_path": str(settings.thnl_env_file),
        "base_url_configured": base_url_configured,
        "api_key_configured": api_key_configured,
        "model_configured": base_url_configured and api_key_configured,
    }


def _phase2_health(base_url: str) -> dict[str, Any]:
    result: dict[str, Any] = {"reachable": False, "base_url": base_url}
    try:
        response = requests.get(f"{base_url.rstrip('/')}/health", timeout=2)
        response.raise_for_status()
        result["reachable"] = True
        result["response"] = response.json()
    except Exception as exc:
        result["error"] = str(exc)
    return result


def _phase2_call(method: str, path: str, payload: dict[str, Any] | None = None, params: dict[str, Any] | None = None) -> requests.Response:
    url = f"{settings.phase2_api_url}{path}"
    try:
        response = requests.request(
            method,
            url,
            json=payload,
            params=params,
            timeout=settings.phase2_timeout_seconds,
        )
    except requests.RequestException as exc:
        raise HTTPException(status_code=503, detail=f"phase2 service unavailable: {exc}") from exc
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = response.text
        raise HTTPException(status_code=response.status_code, detail=detail or "phase2 request failed")
    return response


@app.get("/api/v1/health", response_model=HealthResponse)
def health() -> HealthResponse:
    docker_state = runner.health()
    image_state = (
        runner.image_health()
        if docker_state.get("reachable")
        else {"exists": False, "error": "docker unavailable"}
    )
    config_files = {
        **_model_config_health(),
        "config_exists": settings.thnl_config_file.is_file(),
        "config_path": str(settings.thnl_config_file),
    }

    # This URL is resolved by the host-side Linux_Task_API process. It is
    # intentionally independent from config.yaml/windows_base_url, which is
    # resolved inside the THNL Docker container.
    evaluator = check_evaluator_contract(
        settings.evaluator_health_url,
        expected_format=settings.evaluator_contract_format,
        expected_version=settings.evaluator_contract_version,
        expected_sha256=settings.evaluator_contract_sha256,
        expected_exe_sha256=settings.evaluator_exe_sha256,
    )

    ok = bool(
        docker_state.get("reachable")
        and image_state.get("exists")
        and config_files["model_configured"]
        and config_files["config_exists"]
        and evaluator.get("reachable")
        and (evaluator.get("contract") or {}).get("compatible")
    )
    return HealthResponse(
        status="ok" if ok else "degraded",
        docker=docker_state,
        image=image_state,
        config_files=config_files,
        evaluator=evaluator,
        phase2=_phase2_health(settings.phase2_api_url),
    )


@app.get("/api/v1/settings/model", response_model=ModelSettingsResponse)
def get_model_settings() -> ModelSettingsResponse:
    ensure_default_model_settings(settings.thnl_config_file, settings.thnl_env_file)
    return ModelSettingsResponse.model_validate(
        read_model_settings(settings.thnl_config_file, settings.thnl_env_file)
    )


@app.put("/api/v1/settings/model", response_model=ModelSettingsResponse)
def update_model_settings(payload: ModelSettingsUpdate) -> ModelSettingsResponse:
    try:
        result = write_model_settings(
            settings.thnl_config_file,
            settings.thnl_env_file,
            payload.model_dump(),
        )
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ModelSettingsResponse.model_validate(result)


@app.post("/api/v1/settings/model/restore-default", response_model=ModelSettingsResponse)
def restore_default_model() -> ModelSettingsResponse:
    try:
        result = restore_default_model_settings(
            settings.thnl_config_file,
            settings.thnl_env_file,
        )
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ModelSettingsResponse.model_validate(result)


@app.post("/api/v1/tasks", response_model=TaskCreateResponse, status_code=202)
def create_task(payload: TaskCreateRequest) -> TaskCreateResponse:
    knowledge_text = None
    knowledge_meta = None
    if payload.knowledge is not None:
        query = payload.knowledge.model_copy(
            update={"query": payload.knowledge.query or payload.input_text}
        )
        try:
            knowledge_meta = knowledge_gateway.search(query)
            knowledge_text = knowledge_gateway.to_markdown(knowledge_meta)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"knowledge retrieval failed: {exc}") from exc
    try:
        started = tool_executor.start_turbine_optimization(
            payload.input_text,
            payload.chat_id,
            knowledge_text=knowledge_text,
            knowledge_meta=knowledge_meta,
            attachments=[item.model_dump() for item in payload.attachments],
            release=_release_fingerprint(),
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return TaskCreateResponse(run_id=started["run_id"], status=started["status"])


@app.get("/api/v1/governance")
def governance_status() -> dict[str, Any]:
    """只读治理面：发布指纹、受保护对象清单与版本账本完整性。"""

    evaluator = check_evaluator_contract(
        settings.evaluator_health_url,
        expected_format=settings.evaluator_contract_format,
        expected_version=settings.evaluator_contract_version,
        expected_sha256=settings.evaluator_contract_sha256,
        expected_exe_sha256=settings.evaluator_exe_sha256,
    )
    payload: dict[str, Any] = {
        # 开关开启但 harness 未就绪时仍要能读取诊断，避免 /governance 整体 500。
        "release": _safe_release_fingerprint(),
        "read_only_targets": GOVERNANCE_POLICY.describe(),
        "ledger": GOVERNANCE_LEDGER.verify(),
        "evaluator": evaluator,
    }
    # 关闭时不追加任何字段，保证与接入前的响应逐字节一致。
    if settings.thnl_rsi_enabled:
        payload["harness"] = harness_service.status()
    return payload


@app.post("/api/v1/governance/harness/patches")
def harness_submit_patch(
    payload: dict[str, Any],
    _: None = Depends(_require_rsi_admin),
) -> dict[str, Any]:
    """提交 harness 候选补丁：快照 → 暂存 → 激活 → 重放评估 → 接受或回滚。"""

    try:
        return harness_service.submit_patch(payload)
    except HarnessBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except HarnessMisconfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except HarnessDisabled as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except HarnessBaselineNotDiscriminating as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/v1/governance/harness/rollback")
def harness_rollback(
    payload: dict[str, Any],
    _: None = Depends(_require_rsi_admin),
) -> dict[str, Any]:
    """回滚到历史版本；版本号或快照缺失时返回 400。"""

    try:
        return harness_service.rollback(str(payload.get("version_id") or ""))
    except HarnessBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except HarnessMisconfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except HarnessDisabled as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/v1/governance/harness/proposals")
def harness_propose(
    payload: dict[str, Any],
    _: None = Depends(_require_rsi_admin),
) -> dict[str, Any]:
    """规则模板生成提案；``submit=true`` 时立即走同一事务通道。"""

    try:
        return harness_service.propose(payload)
    except HarnessBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except HarnessMisconfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except HarnessDisabled as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except HarnessBaselineNotDiscriminating as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/v1/governance/harness/reports")
def harness_reports(limit: int = Query(default=20, ge=1, le=200)) -> dict[str, Any]:
    """候选报告索引（只读，与 /governance 同源）。"""

    try:
        return harness_service.reports(limit=limit)
    except HarnessDisabled as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/v1/governance/harness/reports/{transaction_id}")
def harness_report(transaction_id: str) -> dict[str, Any]:
    """单个候选的完整可复现报告。"""

    try:
        return harness_service.report(transaction_id)
    except HarnessDisabled as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/v1/knowledge/status")
def knowledge_status() -> dict[str, Any]:
    return knowledge_gateway.status()


@app.post("/api/v1/knowledge/search")
def knowledge_search(payload: KnowledgeSearchRequest) -> dict[str, Any]:
    try:
        return knowledge_gateway.search(KnowledgeQuery.model_validate(payload.model_dump()))
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/v1/knowledge/documents")
def knowledge_documents(_: None = Depends(_require_knowledge_admin)) -> list[dict[str, Any]]:
    try:
        return knowledge_gateway.list_documents()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/v1/knowledge/documents", status_code=201)
def knowledge_upload(payload: KnowledgeDocumentUpload, background_tasks: BackgroundTasks, _: None = Depends(_require_knowledge_admin)) -> dict[str, Any]:
    try:
        content = base64.b64decode(payload.content_base64, validate=True)
        document = knowledge_gateway.add_document(payload.filename, content, payload.source, payload.collection, defer_index=True)
        background_tasks.add_task(knowledge_gateway.reindex_document, document["document_id"])
        return document
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/v1/knowledge/documents/{document_id}/preview")
def knowledge_preview(document_id: str, _: None = Depends(_require_knowledge_admin)) -> dict[str, Any]:
    try:
        return knowledge_gateway.preview_document(document_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/v1/knowledge/documents/{document_id}/content")
def knowledge_content(document_id: str, chunk_id: str | None = None, _: None = Depends(_require_knowledge_admin)) -> dict[str, Any]:
    try:
        return knowledge_gateway.document_content(document_id, chunk_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/v1/knowledge/documents/{document_id}/reindex")
def knowledge_reindex(document_id: str, _: None = Depends(_require_knowledge_admin)) -> dict[str, Any]:
    try:
        return knowledge_gateway.reindex_document(document_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.delete("/api/v1/knowledge/documents/{document_id}", status_code=204)
def knowledge_delete(document_id: str, _: None = Depends(_require_knowledge_admin)) -> None:
    try:
        knowledge_gateway.delete_document(document_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/v1/skills")
def list_skills() -> list[dict[str, Any]]:
    return SKILLS


@app.get("/api/v1/tools")
def list_tools() -> list[dict[str, Any]]:
    return public_tool_catalog()


@app.post("/api/v1/tools/{tool_name}")
def run_tool(tool_name: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return tool_executor.call(tool_name, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


PHASE2_COMMAND_PATTERN = re.compile(
    r"(?:开启|启动|开始|执行|运行|进入|转到|切换到|做|跑|进行)(?:第)?(?:二|2|两)阶段"
    r"|(?:第)?(?:二|2|两)阶段(?:分析|计算|流程|自动化|仿真)?"
    r"|阶段(?:二|2|两)"
    r"|(?:phase|stage)[-_]?(?:2|ii|two)"
    r"|(?:second|2nd)[-_]?(?:phase|stage)",
    re.IGNORECASE,
)
PHASE2_CONSOLE_URL = "http://127.0.0.1:8081/"


def _latest_completed_run() -> dict[str, Any] | None:
    completed = [meta for meta in store.list() if meta.get("status") == "completed"]
    completed.sort(key=lambda meta: str(meta.get("created_at") or ""), reverse=True)
    return completed[0] if completed else None


def _pick_phase2_row(run_id: str) -> dict[str, Any] | None:
    result = store.final_result(run_id)
    candidates = [result.get("recommended_solution")]
    candidates.extend(result.get("feasible_rows") or [])
    for row in candidates:
        if not row:
            continue
        values = row.get("values") or {}
        if str(values.get("passed") or "").lower() != "true":
            continue
        if row.get("round_index") is None or values.get("point_index") is None:
            continue
        return row
    return None


def _phase2_command_response(message: str) -> AssistantResponse | None:
    """对话中的“开启二阶段”确定性指令，不经过路由模型。"""
    normalized = re.sub(r"\s+", "", unicodedata.normalize("NFKC", message))
    if not PHASE2_COMMAND_PATTERN.search(normalized):
        return None
    meta = _latest_completed_run()
    if meta is None:
        return AssistantResponse(
            mode="general",
            answer="没有已完成的一维优化任务，暂时无法启动二阶段分析。请先完成一次一维方案优化。",
        )
    run_id = str(meta["task_id"])
    row = _pick_phase2_row(run_id)
    if row is None:
        return AssistantResponse(
            mode="general",
            answer=f"一维任务 `{run_id}` 没有可用于二阶段的可行方案，未启动二阶段分析。",
        )
    values = row.get("values") or {}
    try:
        point_index = int(float(values.get("point_index")))
        created = task_phase2_analysis(
            run_id,
            Phase2FromPointRequest(
                round_index=int(row["round_index"]),
                candidate_id=str(row["candidate_id"]),
                evaluation_id=str(row["evaluation_id"]),
                result_index=int(row["result_index"]),
                point_index=point_index,
                geometry_mode="reference",
            ),
        )
    except HTTPException as exc:
        return AssistantResponse(mode="general", answer=f"二阶段启动失败：{exc.detail}")
    except Exception as exc:  # noqa: BLE001 - 以对话消息反馈启动失败原因
        return AssistantResponse(mode="general", answer=f"二阶段启动失败：{exc}")
    job_id = str(created.get("job_id") or "")
    answer = "\n".join(
        [
            "已启动二阶段分析，20 步流程在后台自动执行。",
            "",
            f"- 一维作业：`{run_id}`",
            f"- 采用方案：`{row.get('candidate_id')}` / 评估点 `{point_index}`（轮次 {row.get('round_index')}）",
            f"- 几何模式：`reference`（参考模板）",
            f"- 二阶段作业：`{job_id}`",
            "",
            "进度、每一步工具执行结果和热分析摘要会直接显示在下方卡片中，无需跳转页面。",
        ]
    )
    return AssistantResponse(
        mode="general",
        answer=answer,
        skill="phase2_analysis",
        phase2_job_id=job_id,
        phase2_run_id=run_id,
    )


@app.post("/api/v1/assistant/respond", response_model=AssistantResponse)
def assistant_respond(payload: AssistantRequest) -> AssistantResponse:
    try:
        history = payload.history
        if payload.chat_id:
            existing = chat_store.get(payload.chat_id)
            history = existing.get("messages") or []
        routed_request = AssistantRequest.model_validate({
            **payload.model_dump(),
            "history": history,
        })
        response = _phase2_command_response(payload.message) or assistant_gateway.respond(routed_request)
        chat = chat_store.get(payload.chat_id) if payload.chat_id else chat_store.create(payload.message)
        chat = chat_store.append_exchange(chat["chat_id"], payload.message, response.answer, response.mode, response.sources, response.skill)
        if response.phase2_job_id:
            chat = chat_store.append_phase2(
                chat["chat_id"],
                response.phase2_job_id,
                response.phase2_run_id,
            )
        return response.model_copy(update={"chat_id": chat["chat_id"], "title": chat["title"]})
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"chat not found: {exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"assistant model request failed: {exc}") from exc


@app.get("/api/v1/chats")
def list_chats() -> list[dict[str, Any]]:
    return chat_store.list()


@app.get("/api/v1/chats/{chat_id}")
def get_chat(chat_id: str) -> dict[str, Any]:
    try:
        return chat_store.get(chat_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"chat not found: {chat_id}") from exc


@app.patch("/api/v1/chats/{chat_id}")
def rename_chat(chat_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    title = str(payload.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="title is required")
    try:
        return chat_store.rename(chat_id, title)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"chat not found: {chat_id}") from exc


@app.delete("/api/v1/chats/{chat_id}")
def delete_chat(chat_id: str) -> dict[str, Any]:
    try:
        chat_store.delete(chat_id)
        return {"chat_id": chat_id, "deleted": True}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"chat not found: {chat_id}") from exc


@app.delete("/api/v1/chats/{chat_id}/messages/{message_id}")
def delete_chat_exchange(chat_id: str, message_id: str) -> dict[str, Any]:
    try:
        return chat_store.delete_exchange(chat_id, message_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="chat or message not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/v1/tasks", response_model=list[TaskStatusResponse])
def list_tasks() -> list[TaskStatusResponse]:
    results: list[TaskStatusResponse] = []
    for meta in store.list():
        try:
            meta = runner.refresh(meta["task_id"])
        except Exception:
            pass
        results.append(_status_response(meta))
    return results


@app.get("/api/v1/tasks/{run_id}", response_model=TaskStatusResponse)
def get_task(run_id: str) -> TaskStatusResponse:
    try:
        return _status_response(runner.refresh(run_id))
    except FileNotFoundError as exc:
        raise _not_found(run_id) from exc


@app.post("/api/v1/tasks/{run_id}/chat")
def ensure_task_chat(run_id: str) -> dict[str, Any]:
    """Create or reuse the unified conversation attached to a design task."""
    try:
        meta = store.get(run_id)
    except FileNotFoundError as exc:
        raise _not_found(run_id) from exc

    existing_chat_id = meta.get("chat_id")
    if existing_chat_id:
        try:
            return chat_store.get(str(existing_chat_id))
        except FileNotFoundError:
            pass

    input_path = Path(meta["input_dir"]) / "input.md"
    try:
        input_text = input_path.read_text(encoding="utf-8").strip()
    except OSError:
        input_text = ""
    title_source = input_text or f"涡轮叶片设计任务 {run_id}"
    chat = chat_store.create(title_source)
    chat_store.append_task(
        chat["chat_id"],
        run_id,
        input_text,
        status=str(meta.get("status") or "created"),
    )
    store.update(run_id, chat_id=chat["chat_id"])
    return chat


@app.get("/api/v1/tasks/{run_id}/progress")
def task_progress(run_id: str) -> dict[str, Any]:
    try:
        runner.refresh(run_id)
        return store.progress(run_id)
    except FileNotFoundError as exc:
        raise _not_found(run_id) from exc


@app.get("/api/v1/tasks/{run_id}/task-spec")
def task_spec(run_id: str) -> dict[str, Any]:
    try:
        return store.task_spec(run_id)
    except FileNotFoundError as exc:
        raise _not_found(run_id) from exc


@app.get("/api/v1/tasks/{run_id}/proposals")
def task_proposals(run_id: str) -> dict[str, Any]:
    try:
        return store.proposals(run_id)
    except FileNotFoundError as exc:
        raise _not_found(run_id) from exc


@app.get("/api/v1/tasks/{run_id}/candidate-points")
def task_candidate_points(
    run_id: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=500, ge=1, le=2000),
) -> dict[str, Any]:
    try:
        return store.candidate_points(run_id, offset=offset, limit=limit)
    except FileNotFoundError as exc:
        raise _not_found(run_id) from exc


@app.get("/api/v1/tasks/{run_id}/evaluations")
def task_evaluations(
    run_id: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=500, ge=1, le=2000),
) -> dict[str, Any]:
    try:
        return store.evaluations(run_id, offset=offset, limit=limit)
    except FileNotFoundError as exc:
        raise _not_found(run_id) from exc


@app.get("/api/v1/tasks/{run_id}/belief")
def task_belief(run_id: str) -> dict[str, Any]:
    try:
        return store.belief(run_id)
    except FileNotFoundError as exc:
        raise _not_found(run_id) from exc


@app.get("/api/v1/tasks/{run_id}/result")
def task_result(run_id: str) -> dict[str, Any]:
    try:
        return store.final_result(run_id)
    except FileNotFoundError as exc:
        raise _not_found(run_id) from exc


@app.post("/api/v1/tasks/{run_id}/resume", response_model=TaskStatusResponse, status_code=202)
def resume_task(run_id: str) -> TaskStatusResponse:
    try:
        meta = runner.refresh(run_id)
        if meta.get("status") == "running":
            raise HTTPException(status_code=409, detail="task is already running")
        return _status_response(runner.start(run_id, resume=True))
    except FileNotFoundError as exc:
        raise _not_found(run_id) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/v1/tasks/{run_id}/stop", response_model=StopResponse)
def stop_task(run_id: str) -> StopResponse:
    try:
        meta = runner.stop(run_id)
        return StopResponse(run_id=run_id, status=meta["status"])
    except FileNotFoundError as exc:
        raise _not_found(run_id) from exc


@app.delete("/api/v1/tasks/{run_id}/container", response_model=TaskStatusResponse)
def cleanup_container(run_id: str) -> TaskStatusResponse:
    try:
        return _status_response(runner.cleanup_container(run_id))
    except FileNotFoundError as exc:
        raise _not_found(run_id) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.delete("/api/v1/tasks/{run_id}")
def delete_task(run_id: str) -> dict[str, Any]:
    try:
        meta = runner.refresh(run_id)
        if meta.get("status") == "running":
            runner.stop(run_id)
        try:
            runner.cleanup_container(run_id)
        except (FileNotFoundError, RuntimeError):
            pass
        store.delete(run_id)
        return {"run_id": run_id, "deleted": True}
    except FileNotFoundError as exc:
        raise _not_found(run_id) from exc


@app.get("/api/v1/tasks/{run_id}/files")
def task_files(run_id: str) -> list[dict[str, Any]]:
    try:
        return store.list_workspace_files(run_id)
    except FileNotFoundError as exc:
        raise _not_found(run_id) from exc


@app.get("/api/v1/tasks/{run_id}/content")
def task_content(
    run_id: str,
    path: str = Query(min_length=1),
    csv_limit: int = Query(default=500, ge=1, le=2000),
) -> dict[str, Any]:
    try:
        return store.content(run_id, path, csv_limit=csv_limit)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"file not found: {path}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/v1/tasks/{run_id}/file")
def task_file(run_id: str, path: str = Query(min_length=1)) -> FileResponse:
    try:
        target = store.resolve_workspace_file(run_id, path)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"file not found: {path}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return FileResponse(Path(target), filename=Path(target).name)


@app.get("/api/v1/phase2/health")
def phase2_health() -> dict[str, Any]:
    return _phase2_health(settings.phase2_api_url)


def _deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    for key, value in patch.items():
        current = base.get(key)
        if isinstance(value, dict) and isinstance(current, dict):
            _deep_merge(current, value)
        elif isinstance(value, list) and isinstance(current, list):
            for index, item in enumerate(value):
                if index < len(current) and isinstance(item, dict) and isinstance(current[index], dict):
                    _deep_merge(current[index], item)
                elif index < len(current):
                    current[index] = item
                else:
                    current.append(item)
        else:
            base[key] = value
    return base


def _coerce_number(value: Any) -> Any:
    if isinstance(value, (int, float)):
        return value
    text = str(value).strip()
    try:
        number = float(text)
    except ValueError:
        return value
    if number.is_integer() and "." not in text and "e" not in text.lower():
        return int(number)
    return number


def _build_phase2_one_input(run_id: str, payload: Phase2FromPointRequest) -> tuple[dict[str, Any], Path]:
    workspace = store.workspace(run_id)
    task_path = workspace / "task.json"
    if not task_path.is_file():
        raise HTTPException(status_code=409, detail=f"task spec not found for run: {run_id}")
    task_json = json.loads(task_path.read_text(encoding="utf-8"))
    fixed = ((task_json.get("thnl_task") or {}).get("fixed_input")) or {}
    if not settings.evaluator_default_input.is_file():
        raise HTTPException(status_code=503, detail=f"evaluator default input not found: {settings.evaluator_default_input}")
    base = json.loads(settings.evaluator_default_input.read_text(encoding="utf-8"))
    _deep_merge(base, fixed)
    stage_count = int(base.get("stage_count") or 1)
    base["stages"] = (base.get("stages") or [])[:stage_count]

    row: dict[str, Any] | None = None
    result = store.final_result(run_id)
    for item in result.get("feasible_rows") or []:
        values = item.get("values") or {}
        if (
            item.get("round_index") == payload.round_index
            and item.get("candidate_id") == payload.candidate_id
            and item.get("evaluation_id") == payload.evaluation_id
            and item.get("result_index") == payload.result_index
            and str(values.get("point_index")) == str(payload.point_index)
        ):
            row = item
            break
    if row is None:
        identity = (
            f"round={payload.round_index}, candidate={payload.candidate_id}, "
            f"evaluation={payload.evaluation_id}, result={payload.result_index}, "
            f"point={payload.point_index}"
        )
        raise HTTPException(status_code=404, detail=f"feasible point not found in run {run_id}: {identity}")

    for key, value in (row.get("values") or {}).items():
        match = re.match(r"input\.stages\[(\d+)\]\.design\.(\w+)$", str(key))
        if not match:
            continue
        index = int(match.group(1)) - 1
        field = match.group(2)
        if 0 <= index < len(base["stages"]):
            base["stages"][index].setdefault("design", {})[field] = _coerce_number(value)

    target_dir = workspace / "phase2"
    target_dir.mkdir(parents=True, exist_ok=True)
    identity_token = re.sub(
        r"[^A-Za-z0-9_.-]+",
        "_",
        f"r{payload.round_index}_{payload.candidate_id}_{payload.evaluation_id}_"
        f"result{payload.result_index}_point{payload.point_index}",
    )
    target = target_dir / f"one_input_{identity_token}_{secrets.token_hex(6)}.json"
    with target.open("x", encoding="utf-8") as stream:
        json.dump(base, stream, ensure_ascii=False, indent=2)
    return row, target


@app.post("/api/v1/tasks/{run_id}/phase2-analysis", status_code=202)
def task_phase2_analysis(run_id: str, payload: Phase2FromPointRequest) -> dict[str, Any]:
    try:
        _, target = _build_phase2_one_input(run_id, payload)
    except FileNotFoundError as exc:
        raise _not_found(run_id) from exc

    point_identity = {
        "round_index": payload.round_index,
        "candidate_id": payload.candidate_id,
        "evaluation_id": payload.evaluation_id,
        "result_index": payload.result_index,
        "point_index": payload.point_index,
    }
    body: dict[str, Any] = {
        "name": f"{run_id} / round {payload.round_index} / point {payload.point_index}",
        "one_input_path": str(target),
        "geometry_mode": payload.geometry_mode,
        "source_point": point_identity,
        "s1_inlet_span": payload.s1_inlet_span,
    }
    if payload.cctx_path:
        body["cctx_path"] = payload.cctx_path
    created = _phase2_call("POST", "/api/v1/analyses", payload=body).json()
    return {
        **created,
        "run_id": run_id,
        **point_identity,
        "geometry_mode": payload.geometry_mode,
        "one_input_path": str(target),
    }


@app.post("/api/v1/phase2/analyses", status_code=202)
def phase2_create_analysis(payload: dict[str, Any]) -> dict[str, Any]:
    return _phase2_call("POST", "/api/v1/analyses", payload=payload).json()


@app.get("/api/v1/phase2/analyses")
def phase2_list_analyses() -> list[dict[str, Any]]:
    return _phase2_call("GET", "/api/v1/analyses").json()


@app.get("/api/v1/phase2/analyses/{job_id}")
def phase2_get_analysis(job_id: str) -> dict[str, Any]:
    return _phase2_call("GET", f"/api/v1/analyses/{job_id}").json()


@app.get("/api/v1/phase2/analyses/{job_id}/files")
def phase2_list_files(job_id: str) -> list[dict[str, Any]]:
    return _phase2_call("GET", f"/api/v1/analyses/{job_id}/files").json()


def _phase2_file_response(path: str, params: dict[str, Any] | None = None) -> Response:
    response = _phase2_call("GET", path, params=params)
    headers: dict[str, str] = {}
    disposition = response.headers.get("content-disposition")
    if disposition:
        headers["Content-Disposition"] = disposition
    return Response(
        content=response.content,
        media_type=response.headers.get("content-type", "application/octet-stream"),
        headers=headers,
    )


@app.get("/api/v1/phase2/analyses/{job_id}/file")
def phase2_file(job_id: str, path: str = Query(min_length=1)) -> Response:
    return _phase2_file_response(f"/api/v1/analyses/{job_id}/file", {"path": path})


@app.get("/api/v1/phase2/analyses/{job_id}/report/{file_path:path}")
def phase2_report_file(job_id: str, file_path: str) -> Response:
    return _phase2_file_response(f"/api/v1/analyses/{job_id}/report/{file_path}")


def _pdf_browser_candidates() -> list[str]:
    candidates = [os.getenv("THNL_PDF_BROWSER", "").strip()]
    candidates += [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    return [item for item in candidates if item]


def _find_pdf_browser() -> str | None:
    for candidate in _pdf_browser_candidates():
        if Path(candidate).is_file():
            return candidate
    return None


@app.post("/api/v1/phase2/pdf-export")
def phase2_pdf_export(payload: Phase2PdfExportRequest) -> Response:
    """Render self-contained report HTML to PDF with a headless Chromium browser."""
    browser = _find_pdf_browser()
    if browser is None:
        raise HTTPException(status_code=501, detail="no Chromium-based browser (Edge/Chrome) found for PDF generation")
    if len(payload.html.encode("utf-8")) > 96 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="report html exceeds 96 MB limit")
    filename = (payload.filename or "thnl-phase2-report.pdf").strip()
    if not filename.lower().endswith(".pdf"):
        filename += ".pdf"
    with tempfile.TemporaryDirectory(prefix="thnl_pdf_") as tmp:
        tmp_dir = Path(tmp)
        source = tmp_dir / "report.html"
        target = tmp_dir / "report.pdf"
        source.write_text(payload.html, encoding="utf-8")
        command = [
            browser,
            "--headless",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            f"--user-data-dir={tmp_dir / 'profile'}",
            "--virtual-time-budget=30000",
            "--run-all-compositor-stages-before-draw",
            f"--print-to-pdf={target}",
            "--no-pdf-header-footer",
            source.as_uri(),
        ]
        try:
            completed = subprocess.run(command, capture_output=True, timeout=300, check=False)
        except subprocess.TimeoutExpired as exc:
            raise HTTPException(status_code=504, detail="PDF generation timed out after 300 s") from exc
        if not target.is_file() or target.stat().st_size == 0:
            stderr = (completed.stderr or completed.stdout or b"").decode("utf-8", "replace")[-400:]
            raise HTTPException(status_code=502, detail=f"PDF generation failed (exit {completed.returncode}): {stderr}")
        pdf_bytes = target.read_bytes()
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"attachment; filename=\"report.pdf\"; filename*=UTF-8''{quote(filename)}",
            "Content-Length": str(len(pdf_bytes)),
        },
    )
