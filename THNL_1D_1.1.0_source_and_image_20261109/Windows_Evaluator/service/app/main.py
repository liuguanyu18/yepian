from __future__ import annotations

import logging
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, Response, StreamingResponse

from .config import load_config
from .csv_selection import iter_selected_csv, validate_selected_columns
from .errors import OutputNotFoundError
from .evaluation_service import EvaluationService
from .input_contract import binary_fingerprint, input_contract_metadata
from .schemas import HealthResponse


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)

config = load_config()

# 发布规则要求整包替换 EXE，因此进程启动时固化二进制指纹即可；
# 运行期不得热替换被评估的可执行文件。
EXE_FINGERPRINT = binary_fingerprint(config.exe_path)

service = EvaluationService(
    exe_path=config.exe_path,
    fixed_arguments=config.fixed_arguments,
    work_root=config.work_root,
    input_argument=config.input_argument,
    output_argument=config.output_argument,
    default_input_path=config.default_input_path,
    default_timeout_seconds=config.timeout_seconds,
    max_grid_points=config.max_grid_points,
    max_concurrent_executions=config.max_concurrent_executions,
    launch_via_cmd=config.launch_via_cmd,
    keep_failed_point_artifacts=config.keep_failed_point_artifacts,
)

app = FastAPI(
    title="Windows Evaluator Server",
    version="0.4.0",
    description="接收输入参数网格，调用 1D_Design.exe，并按 job_id 下载结果 CSV。",
)


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """健康检查。

    exe_exists=false 时，服务仍能启动，便于先检查配置路径是否正确。
    真正调用 /evaluate 时会返回 EXE_NOT_FOUND。
    """

    contract: dict[str, Any] = {}
    contract_error: str | None = None
    try:
        contract = input_contract_metadata(config.default_input_path)
    except Exception as exc:
        contract_error = str(exc)

    return HealthResponse(
        status="ok",
        exe_exists=config.exe_path.is_file(),
        exe_path=str(config.exe_path),
        default_input_exists=config.default_input_path.is_file(),
        default_input_path=str(config.default_input_path),
        input_contract_format=contract.get("format"),
        input_contract_version=contract.get("version"),
        input_contract_sha256=contract.get("sha256"),
        input_contract_error=contract_error,
        exe_sha256=EXE_FINGERPRINT.get("sha256"),
        exe_size_bytes=EXE_FINGERPRINT.get("size_bytes"),
        work_root=str(config.work_root),
        max_grid_points=config.max_grid_points,
        max_concurrent_executions=config.max_concurrent_executions,
        keep_failed_point_artifacts=config.keep_failed_point_artifacts,
    )


@app.post("/evaluate")
async def evaluate(input_payload: dict[str, Any] = Body(...)) -> dict:
    """同步执行一个参数网格。

    请求体可以是完整输入，也可以只包含要覆盖的字段。
    数值字段可以是标量、候选列表或 lower/upper/step 范围。
    超时时间从本地 config.json 读取。
    """

    return await service.evaluate(parameters=input_payload)


@app.get("/results/{job_id}")
async def get_result(
    job_id: str,
    columns: list[str] | None = Query(default=None),
) -> Response:
    """按 job_id 下载完整 CSV，或按重复的 columns 参数选择需要的列。"""

    try:
        result_path = service.get_result_path(job_id)
        if columns is not None:
            selected_columns = validate_selected_columns(result_path, columns)
            return StreamingResponse(
                iter_selected_csv(result_path, selected_columns),
                media_type="text/csv; charset=utf-8",
                headers={
                    "Content-Disposition": (
                        f'attachment; filename="result_{job_id}_selected.csv"'
                    )
                },
            )
        return FileResponse(
            path=result_path,
            media_type="text/csv; charset=utf-8",
            filename=f"result_{job_id}.csv",
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except OutputNotFoundError as error:
        raise HTTPException(status_code=404, detail=error.message) from error
