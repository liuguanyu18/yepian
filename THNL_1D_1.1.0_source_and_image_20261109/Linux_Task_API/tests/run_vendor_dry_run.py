"""运行 vendor/ 下未修改的上游 dry-run 套件（DR-01 ~ DR-08）。

上游套件用 ``tests.dry_run`` 作为包名，而本仓库的 ``tests/`` 目录没有
``__init__.py``，因此这里显式把 ``vendor/`` 放到 ``sys.path`` 首位，并校验
解析到的 ``tests`` 包确实位于 ``vendor/`` 内，避免误跑到本仓库的测试文件。

用法（工作目录 = Linux_Task_API）：

    python tests/run_vendor_dry_run.py
"""

from __future__ import annotations

from pathlib import Path
import sys
import unittest


VENDOR_ROOT = Path(__file__).resolve().parents[1] / "vendor"


def main() -> int:
    if not VENDOR_ROOT.is_dir():
        print(f"vendor root not found: {VENDOR_ROOT}", file=sys.stderr)
        return 2

    sys.path.insert(0, str(VENDOR_ROOT))
    sys.modules.pop("tests", None)
    sys.modules.pop("sciencersi", None)

    import tests as vendor_tests  # noqa: F401  仅用于校验解析路径

    resolved = Path(vendor_tests.__file__).resolve()
    if VENDOR_ROOT not in resolved.parents:
        print(f"tests package resolved outside vendor: {resolved}", file=sys.stderr)
        return 2

    suite = unittest.defaultTestLoader.discover(
        start_dir=str(VENDOR_ROOT / "tests" / "dry_run"),
        top_level_dir=str(VENDOR_ROOT),
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
