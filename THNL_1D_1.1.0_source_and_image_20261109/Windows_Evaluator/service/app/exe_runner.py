from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from .errors import ExeNotFoundError, ProcessStartError


LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class ExeRunResult:
    """一次 EXE 调用的过程信息。

    result.json 的业务内容不放在这里；这里仅记录进程层面的状态。
    """

    exit_code: int | None
    duration_ms: int
    timed_out: bool
    pid: int | None
    command: list[str]


async def run_exe(
    *,
    exe_path: Path,
    fixed_arguments: list[str],
    input_path: Path,
    output_path: Path,
    work_dir: Path,
    stdout_path: Path,
    stderr_path: Path,
    timeout_seconds: float,
    input_argument: str,
    output_argument: str,
    launch_via_cmd: bool,
) -> ExeRunResult:
    """启动外部 EXE，等待它完成，并保存 stdout/stderr。

    这里不用 shell=True，也不拼接一整条命令字符串。
    所有参数都以列表形式传给 subprocess，这样路径中有空格时也能正确处理。
    """

    if not exe_path.is_file():
        raise ExeNotFoundError(f"EXE not found: {exe_path}")

    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be greater than 0.")

    work_dir.mkdir(parents=True, exist_ok=True)
    stdout_path.parent.mkdir(parents=True, exist_ok=True)
    stderr_path.parent.mkdir(parents=True, exist_ok=True)

    command = build_command(
        exe_path=exe_path,
        fixed_arguments=fixed_arguments,
        input_path=input_path,
        output_path=output_path,
        input_argument=input_argument,
        output_argument=output_argument,
        launch_via_cmd=launch_via_cmd,
    )

    LOGGER.info("Starting evaluator process: %s", _format_command_for_log(command))
    started_at = time.perf_counter()
    process: asyncio.subprocess.Process | None = None

    with stdout_path.open("wb") as stdout_file, stderr_path.open("wb") as stderr_file:
        try:
            process = await _create_process(
                command=command,
                work_dir=work_dir,
                stdout_file=stdout_file,
                stderr_file=stderr_file,
            )
        except OSError as error:
            raise ProcessStartError(f"Failed to start EXE: {error}") from error

        LOGGER.info("Evaluator process started, pid=%s", process.pid)

        try:
            await asyncio.wait_for(process.wait(), timeout=timeout_seconds)
            timed_out = False
        except asyncio.TimeoutError:
            timed_out = True
            LOGGER.warning("Evaluator process timed out, pid=%s", process.pid)
            await terminate_process_tree(process)
        except asyncio.CancelledError:
            # HTTP 请求被取消时，Python task 会收到 CancelledError。此时必须先
            # 结束对应 EXE，避免服务已经停止等待但后台计算进程仍然存活。
            LOGGER.warning("Evaluator task cancelled, terminating pid=%s", process.pid)
            await terminate_process_tree(process)
            raise

    duration_ms = int((time.perf_counter() - started_at) * 1000)
    exit_code = process.returncode if process is not None else None
    LOGGER.info(
        "Evaluator process finished, pid=%s, exit_code=%s, timed_out=%s, duration_ms=%s",
        process.pid if process is not None else None,
        exit_code,
        timed_out,
        duration_ms,
    )

    return ExeRunResult(
        exit_code=exit_code,
        duration_ms=duration_ms,
        timed_out=timed_out,
        pid=process.pid if process is not None else None,
        command=command,
    )


def build_command(
    *,
    exe_path: Path,
    fixed_arguments: list[str],
    input_path: Path,
    output_path: Path,
    input_argument: str,
    output_argument: str,
    launch_via_cmd: bool,
) -> list[str]:
    """根据配置生成最终进程参数列表。

    当前真实 1D_Design.exe 经过实测，在 Windows 下用 cmd /c 包装时
    stdout 和 out_file 行为最稳定，所以 config.json 默认 launch_via_cmd=true。
    
    """

    inner_command = [
        str(exe_path),
        *fixed_arguments,
        input_argument,
        str(input_path),
        output_argument,
        str(output_path),
    ]

    if launch_via_cmd and os.name == "nt":
        return ["cmd.exe", "/c", *inner_command]

    return inner_command


async def _create_process(
    *,
    command: list[str],
    work_dir: Path,
    stdout_file,
    stderr_file,
) -> asyncio.subprocess.Process:
    """创建子进程。

    Windows GUI 程序直接启动时可能弹出窗口；CREATE_NO_WINDOW 可避免这种情况。
    在非 Windows 平台不传 creationflags，方便用 fake_evaluator 做测试。
    """

    kwargs = {
        "cwd": str(work_dir),
        "stdout": stdout_file,
        "stderr": stderr_file,
    }

    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    return await asyncio.create_subprocess_exec(*command, **kwargs)


async def terminate_process_tree(process: asyncio.subprocess.Process) -> None:
    """尽量终止进程树。

    Windows 上用 taskkill /T /F 可以连同子进程一起杀掉。
    其他平台主要用于测试，直接 kill 当前进程即可。
    """

    if process.returncode is not None:
        return

    if os.name == "nt":
        try:
            killer = await asyncio.create_subprocess_exec(
                "taskkill",
                "/PID",
                str(process.pid),
                "/T",
                "/F",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(killer.wait(), timeout=5)
        except Exception:
            LOGGER.exception("taskkill failed or timed out, pid=%s", process.pid)

    if process.returncode is None:
        try:
            process.kill()
        except ProcessLookupError:
            pass

    try:
        await asyncio.wait_for(process.wait(), timeout=5)
    except asyncio.TimeoutError:
        LOGGER.error("Process did not exit after kill, pid=%s", process.pid)


def _format_command_for_log(command: list[str]) -> str:
    """生成便于阅读的日志命令。

    这里只打印命令和文件路径，不打印输入 JSON 内容，避免日志过大或泄露数据。
    """

    return " ".join(command)
