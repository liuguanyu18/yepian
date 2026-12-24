"""THNL Harness 治理面（阶段1：只读治理面）。

本包把 ScienceRSI 的控制面（补丁、版本、快照、审计、账本）接到 THNL 平台，
但**不改变**一维优化主链：harness 槽位（prompt 段、知识文档、工具策略）只是
治理面自有的可回滚资产，是否启用由 ``THNL_RSI_ENABLED`` 决定，关闭时平台
行为与接入前完全一致。

vendor 目录下的上游代码保持逐字节不变，因此这里把 ``vendor/`` 加入
``sys.path``，让上游的绝对导入（``sciencersi.*``）可以直接工作。
"""

from __future__ import annotations

from pathlib import Path
import sys


VENDOR_ROOT = Path(__file__).resolve().parents[2] / "vendor"


def ensure_vendor_path() -> Path:
    """把 vendor 根目录放到 sys.path 首位（幂等）。"""

    resolved = str(VENDOR_ROOT)
    if resolved not in sys.path:
        sys.path.insert(0, resolved)
    return VENDOR_ROOT


ensure_vendor_path()
