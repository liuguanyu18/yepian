from __future__ import annotations

import asyncio
import shutil
import sys
import unittest
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, patch


SERVICE_ROOT = Path(__file__).resolve().parents[1]
TEST_TMP_ROOT = SERVICE_ROOT / "runtime" / "test_tmp"
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from app.exe_runner import run_exe


class _HangingProcess:
    """只用于模拟一个永远不主动退出的子进程。"""

    pid = 12345
    returncode = None

    async def wait(self) -> None:
        await asyncio.Event().wait()


class ExeRunnerCancellationTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        TEST_TMP_ROOT.mkdir(parents=True, exist_ok=True)
        self.temp_dir = TEST_TMP_ROOT / uuid.uuid4().hex
        self.temp_dir.mkdir(parents=True, exist_ok=True)

    async def asyncTearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    async def test_cancellation_terminates_the_running_process_tree(self) -> None:
        process = _HangingProcess()
        create_process = AsyncMock(return_value=process)
        terminate_process = AsyncMock()

        with (
            patch("app.exe_runner._create_process", new=create_process),
            patch("app.exe_runner.terminate_process_tree", new=terminate_process),
        ):
            task = asyncio.create_task(
                run_exe(
                    exe_path=Path(sys.executable),
                    fixed_arguments=[],
                    input_path=self.temp_dir / "input.json",
                    output_path=self.temp_dir / "result.json",
                    work_dir=self.temp_dir,
                    stdout_path=self.temp_dir / "stdout.log",
                    stderr_path=self.temp_dir / "stderr.log",
                    timeout_seconds=30,
                    input_argument="--input",
                    output_argument="--output",
                    launch_via_cmd=False,
                )
            )
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

        terminate_process.assert_awaited_once_with(process)


if __name__ == "__main__":
    unittest.main()
