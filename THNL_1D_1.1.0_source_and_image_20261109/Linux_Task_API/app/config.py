from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path


def _env_path(name: str, default: str) -> Path:
    return Path(os.getenv(name, default)).expanduser().resolve()


def _env_int(name: str, default: int) -> int:
    value = int(os.getenv(name, str(default)))
    if value < 1:
        raise ValueError(f"{name} must be >= 1")
    return value


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be a boolean (true/false)")


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    value = float(raw)
    if value < 0:
        raise ValueError(f"{name} must be >= 0")
    return value


@dataclass(frozen=True)
class Settings:
    api_host: str
    api_port: int
    data_root: Path
    thnl_image: str
    thnl_env_file: Path
    thnl_config_file: Path
    evaluator_health_url: str
    evaluator_contract_format: str
    evaluator_contract_version: int
    evaluator_contract_sha256: str
    evaluator_exe_sha256: str
    evaluator_default_input: Path
    phase2_api_url: str
    phase2_timeout_seconds: int
    max_concurrent_tasks: int
    cors_origins: tuple[str, ...]
    docker_socket_timeout_seconds: int
    file_preview_max_bytes: int
    csv_preview_max_rows: int
    knowledge_api_url: str
    knowledge_api_key: str
    knowledge_timeout_seconds: int
    knowledge_data_root: Path
    knowledge_admin_token: str
    thnl_rsi_enabled: bool
    thnl_rsi_admin_token: str
    thnl_harness_root: Path
    thnl_harness_template_dir: Path
    thnl_harness_policy: Path
    thnl_harness_proposal_dir: Path
    thnl_harness_metric_tolerance: float
    thnl_replay_dir: Path

    @classmethod
    def from_env(cls) -> "Settings":
        cors_raw = os.getenv("THNL_CORS_ORIGINS", "*")
        cors_origins = tuple(item.strip() for item in cors_raw.split(",") if item.strip()) or ("*",)
        return cls(
            api_host=os.getenv("THNL_API_HOST", "0.0.0.0"),
            api_port=int(os.getenv("THNL_API_PORT", "8090")),
            data_root=_env_path("THNL_DATA_ROOT", "./data"),
            thnl_image=os.getenv("THNL_IMAGE", "thnl:1.5-p0"),
            thnl_env_file=_env_path("THNL_ENV_FILE", "../THNL/config/.env"),
            thnl_config_file=_env_path("THNL_CONFIG_FILE", "../THNL/config/config.yaml"),
            evaluator_health_url=os.getenv(
                "THNL_EVALUATOR_HEALTH_URL", "http://127.0.0.1:8080"
            ).rstrip("/"),
            evaluator_contract_format=os.getenv(
                "THNL_EVALUATOR_CONTRACT_FORMAT", "1d_design_input"
            ).strip(),
            evaluator_contract_version=_env_int("THNL_EVALUATOR_CONTRACT_VERSION", 1),
            evaluator_contract_sha256=os.getenv(
                "THNL_EVALUATOR_CONTRACT_SHA256",
                "560720d8034b3ea25bd2e4308e89d5e824bde6c8830cddfb3e796675644d4b79",
            ).strip().lower(),
            evaluator_exe_sha256=os.getenv("THNL_EVALUATOR_EXE_SHA256", "").strip().lower(),
            evaluator_default_input=_env_path(
                "THNL_EVALUATOR_DEFAULT_INPUT",
                "../Windows_Evaluator/service/default_input.json",
            ),
            phase2_api_url=os.getenv(
                "THNL_PHASE2_API_URL", "http://127.0.0.1:8081"
            ).rstrip("/"),
            phase2_timeout_seconds=_env_int("THNL_PHASE2_TIMEOUT_SECONDS", 15),
            max_concurrent_tasks=_env_int("THNL_MAX_CONCURRENT_TASKS", 1),
            docker_socket_timeout_seconds=_env_int("THNL_DOCKER_TIMEOUT_SECONDS", 10),
            file_preview_max_bytes=_env_int("THNL_FILE_PREVIEW_MAX_BYTES", 512 * 1024),
            csv_preview_max_rows=_env_int("THNL_CSV_PREVIEW_MAX_ROWS", 500),
            knowledge_api_url=os.getenv("THNL_KNOWLEDGE_API_URL", "").strip().rstrip("/"),
            knowledge_api_key=os.getenv("THNL_KNOWLEDGE_API_KEY", "").strip(),
            knowledge_timeout_seconds=_env_int("THNL_KNOWLEDGE_TIMEOUT_SECONDS", 10),
            knowledge_data_root=_env_path("THNL_KNOWLEDGE_DATA_ROOT", "./data/_knowledge"),
            knowledge_admin_token=os.getenv("THNL_KNOWLEDGE_ADMIN_TOKEN", "").strip(),
            thnl_rsi_enabled=_env_bool("THNL_RSI_ENABLED", False),
            thnl_rsi_admin_token=os.getenv("THNL_RSI_ADMIN_TOKEN", "").strip(),
            thnl_harness_root=_env_path("THNL_HARNESS_ROOT", "./data/_harness"),
            thnl_harness_template_dir=_env_path("THNL_HARNESS_TEMPLATE_DIR", "../THNL/harness"),
            thnl_harness_policy=_env_path(
                "THNL_HARNESS_POLICY", "../THNL/harness/thnl_harness_permissions.yaml"
            ),
            thnl_harness_proposal_dir=_env_path(
                "THNL_HARNESS_PROPOSAL_DIR", "../THNL/harness/proposals"
            ),
            thnl_harness_metric_tolerance=_env_float("THNL_HARNESS_METRIC_TOLERANCE", 0.0),
            thnl_replay_dir=_env_path("THNL_REPLAY_DIR", "./sealed/replay_stage2_20261224"),
            cors_origins=cors_origins,
        )
