from __future__ import annotations

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str
    exe_exists: bool
    exe_path: str
    default_input_exists: bool
    default_input_path: str
    input_contract_format: str | None = None
    input_contract_version: int | None = None
    input_contract_sha256: str | None = None
    input_contract_error: str | None = None
    exe_sha256: str | None = None
    exe_size_bytes: int | None = None
    work_root: str
    max_grid_points: int
    max_concurrent_executions: int
    keep_failed_point_artifacts: bool
