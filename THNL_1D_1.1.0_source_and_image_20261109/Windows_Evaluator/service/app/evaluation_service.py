from __future__ import annotations

import asyncio
import logging
import shutil
import time
import uuid
from pathlib import Path
from typing import Any

from .csv_result import PointRecord, write_result_csv
from .errors import EvaluationError, OutputNotFoundError
from .exe_runner import ExeRunResult, run_exe
from .input_builder import build_input_grid
from .input_writer import write_input_json
from .output_reader import read_output_json


LOGGER = logging.getLogger(__name__)


class EvaluationService:
    """组织一次包含一个或多个实际执行点的评估任务。

    HTTP 请求先展开为完整输入网格，再以受控并发调用 EXE。每一点互相隔离，
    因此某一点失败时可以记录失败并继续其他点。
    """

    def __init__(
        self,
        *,
        exe_path: Path,
        fixed_arguments: list[str],
        work_root: Path,
        input_argument: str,
        output_argument: str,
        default_input_path: Path,
        default_timeout_seconds: float,
        max_grid_points: int,
        max_concurrent_executions: int,
        launch_via_cmd: bool,
        keep_failed_point_artifacts: bool,
    ) -> None:
        self.exe_path = exe_path
        self.fixed_arguments = fixed_arguments
        self.work_root = work_root
        self.input_argument = input_argument
        self.output_argument = output_argument
        self.default_input_path = default_input_path
        self.default_timeout_seconds = default_timeout_seconds
        self.max_grid_points = max_grid_points
        if max_concurrent_executions <= 0:
            raise ValueError("max_concurrent_executions must be greater than 0.")
        self.max_concurrent_executions = max_concurrent_executions
        # 这个信号量属于整个服务实例。多个 POST 同时到达时，它们共享这 8 个
        # 执行名额，因此不会出现“每个请求各启动 8 个 EXE”的资源失控情况。
        self._execution_slots = asyncio.Semaphore(max_concurrent_executions)
        self.launch_via_cmd = launch_via_cmd
        self.keep_failed_point_artifacts = keep_failed_point_artifacts

    async def evaluate(
        self,
        *,
        parameters: dict[str, Any],
        timeout_seconds: float | None = None,
    ) -> dict[str, Any]:
        """等待整个参数网格执行完成，并返回批次级汇总信息。"""

        started_at = time.perf_counter()
        job_id = uuid.uuid4().hex
        job_dir = self.work_root / job_id
        points_root = job_dir / "points"
        csv_path = job_dir / "result.csv"
        effective_timeout = timeout_seconds or self.default_timeout_seconds

        LOGGER.info("Evaluation job started, job_id=%s", job_id)
        try:
            input_points = build_input_grid(
                default_input_path=self.default_input_path,
                overrides=parameters,
                max_grid_points=self.max_grid_points,
            )
        except EvaluationError as error:
            LOGGER.warning(
                "Job rejected, job_id=%s, error_code=%s, message=%s",
                job_id,
                error.error_code,
                error.message,
            )
            return self._job_failure(
                job_id=job_id,
                started_at=started_at,
                error_code=error.error_code,
                error_message=error.message,
                total_points=0,
                succeeded_points=0,
                failed_points=0,
            )
        except Exception as error:
            LOGGER.exception("Unexpected input preparation error, job_id=%s", job_id)
            return self._job_failure(
                job_id=job_id,
                started_at=started_at,
                error_code="INTERNAL_ERROR",
                error_message=str(error),
                total_points=0,
                succeeded_points=0,
                failed_points=0,
            )

        records = await self._evaluate_points(
            job_id=job_id,
            input_points=input_points,
            points_root=points_root,
            timeout_seconds=effective_timeout,
        )

        succeeded_points = sum(record.status == "succeeded" for record in records)
        failed_points = len(records) - succeeded_points

        try:
            write_result_csv(csv_path, records)
        except Exception as error:
            LOGGER.exception("Failed to write result CSV, job_id=%s", job_id)
            return self._job_failure(
                job_id=job_id,
                started_at=started_at,
                error_code="INTERNAL_ERROR",
                error_message=f"Failed to write result CSV: {error}",
                total_points=len(records),
                succeeded_points=succeeded_points,
                failed_points=failed_points,
            )

        # 所有点都已删除时顺手移除空的 points 目录，job 根目录只留下 CSV。
        if points_root.is_dir():
            try:
                points_root.rmdir()
            except OSError:
                pass

        response = {
            "success": succeeded_points > 0,
            "job_id": job_id,
            "duration_ms": _elapsed_ms(started_at),
            "total_points": len(records),
            "succeeded_points": succeeded_points,
            "failed_points": failed_points,
        }
        if succeeded_points == 0:
            response.update(
                {
                    "error_code": "ALL_POINTS_FAILED",
                    "error_message": (
                        "All execution points failed. Download result.csv "
                        "with this job_id for per-point errors."
                    ),
                }
            )

        LOGGER.info(
            "Evaluation job finished, job_id=%s, total=%s, succeeded=%s, failed=%s",
            job_id,
            len(records),
            succeeded_points,
            failed_points,
        )
        return response

    async def _evaluate_points(
        self,
        *,
        job_id: str,
        input_points: list[dict[str, Any]],
        points_root: Path,
        timeout_seconds: float,
    ) -> list[PointRecord]:
        """并行执行一个 job 的所有点，同时保持返回记录的原始编号顺序。

        queue 保存尚未计算的点；最多创建配置数量的 worker。worker 完成顺序
        可能不同，所以结果按 point_index 写入预先分配的位置，而不是按完成顺序
        append。这样并行不会改变 CSV 行顺序。
        """

        queue: asyncio.Queue[tuple[int, dict[str, Any]]] = asyncio.Queue()
        for point_index, complete_input in enumerate(input_points, start=1):
            queue.put_nowait((point_index, complete_input))

        ordered_records: list[PointRecord | None] = [None] * len(input_points)

        async def worker() -> None:
            while True:
                try:
                    point_index, complete_input = queue.get_nowait()
                except asyncio.QueueEmpty:
                    return

                try:
                    # 不同 job 的 worker 也必须先取得同一个全局执行名额。
                    async with self._execution_slots:
                        ordered_records[point_index - 1] = await self._evaluate_point(
                            job_id=job_id,
                            point_index=point_index,
                            complete_input=complete_input,
                            points_root=points_root,
                            timeout_seconds=timeout_seconds,
                        )
                finally:
                    queue.task_done()

        worker_count = min(len(input_points), self.max_concurrent_executions)
        workers = [asyncio.create_task(worker()) for _ in range(worker_count)]
        try:
            await asyncio.gather(*workers)
        except BaseException:
            # 客户端取消请求或出现未捕获异常时，停止本 job 的其他 worker。
            # 正在 run_exe 中的任务会进入其取消清理逻辑并终止进程树。
            for task in workers:
                task.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
            raise

        if any(record is None for record in ordered_records):
            raise RuntimeError("Some execution points finished without a result record.")

        # 上面的完整性检查保证这里没有 None；重新构造列表让返回类型保持清晰。
        return [record for record in ordered_records if record is not None]

    async def _evaluate_point(
        self,
        *,
        job_id: str,
        point_index: int,
        complete_input: dict[str, Any],
        points_root: Path,
        timeout_seconds: float,
    ) -> PointRecord:
        """执行一个具体参数组合，并把所有错误收敛成一行记录。"""

        point_dir = points_root / f"{point_index:06d}"
        input_path = point_dir / "input.json"
        output_path = point_dir / "result.json"
        stdout_path = point_dir / "stdout.log"
        stderr_path = point_dir / "stderr.log"
        run_result: ExeRunResult | None = None
        output_data: dict[str, Any] | None = None
        error_text = ""

        LOGGER.info("Point started, job_id=%s, point=%s", job_id, point_index)
        try:
            write_input_json(input_path=input_path, parameters=complete_input)
            run_result = await run_exe(
                exe_path=self.exe_path,
                fixed_arguments=self.fixed_arguments,
                input_path=input_path,
                output_path=output_path,
                work_dir=point_dir,
                stdout_path=stdout_path,
                stderr_path=stderr_path,
                timeout_seconds=timeout_seconds,
                input_argument=self.input_argument,
                output_argument=self.output_argument,
                launch_via_cmd=self.launch_via_cmd,
            )

            if run_result.timed_out:
                error_text = (
                    f"EXECUTION_TIMEOUT: EXE execution timed out after "
                    f"{timeout_seconds} seconds."
                )
            elif run_result.exit_code != 0:
                error_text = (
                    f"PROCESS_EXIT_NONZERO: EXE exited with code "
                    f"{run_result.exit_code}."
                )
            else:
                output_data = read_output_json(output_path)
                # 退出码为 0 不等于评估成功：缺少各级结果时无法支撑任何工程判断。
                stage_violation = _stage_result_violation(output_data)
                if stage_violation:
                    error_text = f"OUTPUT_CONTRACT_VIOLATION: {stage_violation}"
        except EvaluationError as error:
            error_text = f"{error.error_code}: {error.message}"
        except Exception as error:
            LOGGER.exception(
                "Unexpected point failure, job_id=%s, point=%s",
                job_id,
                point_index,
            )
            error_text = f"INTERNAL_ERROR: {error}"

        succeeded = not error_text
        if succeeded:
            message = "calculated"
        elif run_result is not None and run_result.timed_out:
            message = "time out"
        else:
            # 真实 EXE 会把详细计算诊断写到 stdout。必须在可能删除
            # point_dir 之前读取，才能确保关闭失败文件保留时 CSV 仍有诊断。
            # 错误码必须保留在消息前部，不能被 stdout 覆盖。
            diagnostic = _read_log_text(stdout_path)
            message = f"{error_text} | stdout: {diagnostic}" if diagnostic else error_text

        record = PointRecord(
            point_index=point_index,
            input_data=complete_input,
            output_data=output_data,
            status="succeeded" if succeeded else "failed",
            message=message,
        )

        if succeeded or not self.keep_failed_point_artifacts:
            shutil.rmtree(point_dir, ignore_errors=True)

        LOGGER.info(
            "Point finished, job_id=%s, point=%s, status=%s",
            job_id,
            point_index,
            record.status,
        )
        return record

    def get_result_path(self, job_id: str) -> Path:
        """返回可供 FileResponse 下载的 result.csv 路径。"""

        result_path = self._result_path_for_job(job_id)
        if not result_path.is_file():
            raise OutputNotFoundError(f"Result CSV not found for job_id={job_id}.")
        return result_path

    def _result_path_for_job(self, job_id: str) -> Path:
        """把 job_id 转换成 result.csv 路径，并阻止路径穿越。"""

        if len(job_id) != 32 or not all(char in "0123456789abcdef" for char in job_id):
            raise ValueError("job_id must be a 32-character lowercase hex string.")
        return self.work_root / job_id / "result.csv"

    @staticmethod
    def _job_failure(
        *,
        job_id: str,
        started_at: float,
        error_code: str,
        error_message: str,
        total_points: int,
        succeeded_points: int,
        failed_points: int,
    ) -> dict[str, Any]:
        return {
            "success": False,
            "job_id": job_id,
            "duration_ms": _elapsed_ms(started_at),
            "total_points": total_points,
            "succeeded_points": succeeded_points,
            "failed_points": failed_points,
            "error_code": error_code,
            "error_message": error_message,
        }


def _elapsed_ms(started_at: float) -> int:
    return int((time.perf_counter() - started_at) * 1000)


def _stage_result_violation(output_data: dict[str, Any] | None) -> str:
    """检查 result.json 是否包含可支撑工程判断的各级结果。"""

    if not isinstance(output_data, dict):
        return "result.json must contain a JSON object."
    stages = output_data.get("各级结果")
    if not isinstance(stages, list) or not stages:
        return "result.json lacks a non-empty 各级结果 list."
    return ""


def _read_log_text(log_path: Path) -> str:
    """读取 EXE 日志供 CSV 使用；无法读取时返回空字符串。"""

    try:
        return log_path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
