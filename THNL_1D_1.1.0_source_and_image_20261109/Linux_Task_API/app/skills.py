from __future__ import annotations

from typing import Any


TURBINE_BLADE_DESIGN_SKILL = {
    "name": "turbine_blade_design",
    "display_name": "涡轮叶片设计",
    "status": "active",
    "description": (
        "识别涡轮叶片一维设计需求，补充缺失信息，启动 THNL 优化任务，"
        "监控任务状态并解释评估结果。候选生成、代理模型和停止判断仍由 THNL 内部完成。"
    ),
    "tools": [
        "start_turbine_optimization",
        "get_turbine_task_status",
        "get_turbine_task_result",
        "stop_turbine_task",
        "resume_turbine_task",
        "list_design_artifacts",
        "read_design_artifact",
    ],
}

KNOWLEDGE_QA_SKILL = {
    "name": "knowledge_qa",
    "display_name": "知识库问答",
    "status": "active",
    "description": "按需检索航天资料，基于证据组织回答并保留可追溯引用。",
    "tools": ["search_knowledge", "get_document_content"],
}

SKILLS: list[dict[str, Any]] = [TURBINE_BLADE_DESIGN_SKILL, KNOWLEDGE_QA_SKILL]


def skill_by_name(name: str) -> dict[str, Any] | None:
    for skill in SKILLS:
        if skill["name"] == name:
            return skill
    return None
