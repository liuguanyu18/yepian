"""Harness 外置加载器（thnl:1.5-p1）。

优先级：``THNL_HARNESS_DIR`` 下的文件 > 代码内置默认值。

- ``prompts/instructions/<phase>.md``：各阶段模型段；
- ``prompts/workflows/<phase>.md``：各阶段工作流文本；
- ``tool_policy.json`` 的 ``context_policy``：上下文截断常数
  （``history_items`` / ``item_chars`` / ``total_chars``）。

读取失败、文件缺失或内容为空时回退内置默认值，保证镜像在没有 Harness 目录时
渲染结果与 p0 逐字节一致；文件内容按 UTF-8 读取并 ``strip()``，与源码里的
``dedent(...).strip()`` 对齐。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

HARNESS_DIR_ENV = "THNL_HARNESS_DIR"
DEFAULT_HARNESS_DIR = "/app/harness"
DEFAULT_CONTEXT_POLICY: dict[str, int] = {
    "history_items": 8,
    "item_chars": 8000,
    "total_chars": 40000,
}
_LIMIT_MIN = 1
_LIMIT_MAX = 1_000_000


def harness_dir() -> Path:
    raw = os.environ.get(HARNESS_DIR_ENV) or DEFAULT_HARNESS_DIR
    return Path(raw)


def prompt_text(relative: str, default: str) -> str:
    """读取 ``<harness>/prompts/<relative>.md``；不可用时返回默认值。"""

    name = relative if relative.endswith(".md") else f"{relative}.md"
    path = harness_dir() / "prompts" / name
    try:
        if path.is_file():
            content = path.read_text(encoding="utf-8").strip()
            if content:
                return content
    except OSError:
        pass
    return default


def _tool_policy() -> dict[str, Any]:
    path = harness_dir() / "tool_policy.json"
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except (OSError, ValueError):
        pass
    return {}


def context_policy() -> dict[str, int]:
    """上下文截断常数；非法值（非整数、越界）逐项回退默认值。"""

    policy = dict(DEFAULT_CONTEXT_POLICY)
    raw = _tool_policy().get("context_policy")
    if not isinstance(raw, dict):
        return policy
    for key, default in DEFAULT_CONTEXT_POLICY.items():
        value = raw.get(key, default)
        if isinstance(value, bool) or not isinstance(value, int):
            continue
        if _LIMIT_MIN <= value <= _LIMIT_MAX:
            policy[key] = value
    return policy
