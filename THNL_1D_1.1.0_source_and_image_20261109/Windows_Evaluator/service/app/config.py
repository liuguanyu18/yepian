from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any


SERVICE_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_PATH = SERVICE_ROOT / "config.json"


@dataclass(frozen=True)
class AppConfig:
    """服务启动所需的配置。

    这些字段刻意放在 JSON 配置文件里，而不是写死在代码中。
    后续如果 EXE 路径、命令行参数名或任务目录变化，只改 config.json 即可。
    """

    exe_path: Path
    fixed_arguments: list[str]
    input_argument: str
    output_argument: str
    default_input_path: Path
    work_root: Path
    timeout_seconds: float
    max_grid_points: int
    max_concurrent_executions: int
    launch_via_cmd: bool
    config_path: Path
    keep_failed_point_artifacts: bool


def load_config(config_path: str | Path | None = None) -> AppConfig:
    """读取 config.json，并把相对路径解析成绝对路径。

    路径解析规则：
    - config.json 中的相对路径，都相对于 config.json 所在目录；
    - 环境变量可以覆盖关键配置，便于临时联调；
    - 核心代码只接收解析后的绝对路径，避免工作目录变化导致找错文件。
    """

    selected_config_path = Path(
        config_path
        or os.getenv("WINDOWS_EVALUATOR_CONFIG")
        or DEFAULT_CONFIG_PATH
    ).resolve()

    with selected_config_path.open("r", encoding="utf-8") as file:
        raw_config = json.load(file)

    if not isinstance(raw_config, dict):
        raise ValueError("config.json root must be a JSON object.")

    config_dir = selected_config_path.parent

    exe_path = _resolve_path(
        os.getenv("WINDOWS_EVALUATOR_EXE_PATH", raw_config["exe_path"]),
        base_dir=config_dir,
    )
    work_root = _resolve_path(
        os.getenv("WINDOWS_EVALUATOR_WORK_ROOT", raw_config["work_root"]),
        base_dir=config_dir,
    )
    default_input_path = _resolve_path(
        os.getenv(
            "WINDOWS_EVALUATOR_DEFAULT_INPUT_PATH",
            raw_config.get("default_input_path", "default_input.json"),
        ),
        base_dir=config_dir,
    )

    timeout_seconds = float(
        os.getenv(
            "WINDOWS_EVALUATOR_TIMEOUT_SECONDS",
            raw_config.get("timeout_seconds", 600),
        )
    )
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be greater than 0.")

    max_grid_points = int(
        os.getenv(
            "WINDOWS_EVALUATOR_MAX_GRID_POINTS",
            raw_config.get("max_grid_points", 1500),
        )
    )
    if max_grid_points <= 0:
        raise ValueError("max_grid_points must be greater than 0.")

    max_concurrent_executions = int(
        os.getenv(
            "WINDOWS_EVALUATOR_MAX_CONCURRENT_EXECUTIONS",
            raw_config.get("max_concurrent_executions", 8),
        )
    )
    if max_concurrent_executions <= 0:
        raise ValueError("max_concurrent_executions must be greater than 0.")

    fixed_arguments = raw_config.get("fixed_arguments", [])
    if not isinstance(fixed_arguments, list):
        raise ValueError("fixed_arguments must be a list of strings.")

    return AppConfig(
        exe_path=exe_path,
        fixed_arguments=[str(item) for item in fixed_arguments],
        input_argument=str(raw_config.get("input_argument", "--input_file")),
        output_argument=str(raw_config.get("output_argument", "--out_file")),
        default_input_path=default_input_path,
        work_root=work_root,
        timeout_seconds=timeout_seconds,
        max_grid_points=max_grid_points,
        max_concurrent_executions=max_concurrent_executions,
        launch_via_cmd=bool(raw_config.get("launch_via_cmd", False)),
        keep_failed_point_artifacts=bool(
            raw_config.get("keep_failed_point_artifacts", True)
        ),
        config_path=selected_config_path,
    )


def _resolve_path(value: Any, base_dir: Path) -> Path:
    """把配置中的路径转成绝对 Path。

    Windows 下既可能出现 `D:/...`，也可能出现 `../release/...`。
    Path.is_absolute() 可以统一判断，不需要自己解析盘符。
    """

    path = Path(str(value))
    if path.is_absolute():
        return path
    return (base_dir / path).resolve()
