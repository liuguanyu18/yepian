from __future__ import annotations

from pathlib import Path
import json
import re
from typing import Any, Dict, Optional

from integrations.pi import PiAgent
from modules.base import AgenticBOModule
from utils import PHASE_ACQUIRE, PHASE_STOP, read_json, read_text_if_exists, save_checkpoint, to_json, write_text


class SurrogateConstructionModule(AgenticBOModule):
    task_key: str = "task"

    def __init__(self, pi_agent: PiAgent):
        super().__init__()
        self.pi_agent = pi_agent
        self.render_prompt = None

    def update(self, context: Dict[str, Any], **kwargs: Any) -> Optional[str]:
        round_index = int(context.get("round_index") or 0)
        artifacts = context.get("artifacts") or {}
        workspace_dir = Path(context.get("workspace_dir") or ".")
        belief_path = Path(artifacts.get("belief") or workspace_dir / "belief.md")
        artifacts["belief"] = belief_path
        if not belief_path.exists():
            write_text(belief_path, "# 优化认知\n\n暂无有效评估数据。\n")

        task_address = Path(artifacts.get("task") or context.get("task_address"))
        task_payload = read_json(task_address) or {}
        task_text = task_payload.get(self.task_key) or {}
        data_address = artifacts.get("data_dir") or context.get("data_address")
        data_index_address = context.get("data_index_address")

        content = self.pi_agent.prompt(
            self.render_prompt(
                "surrogate",
                **self._prompt_kwargs(
                    round_index=round_index,
                    belief_path=belief_path,
                    task_text=task_text,
                    task_payload=task_payload,
                    data_address=data_address,
                    data_index_address=data_index_address,
                ),
            ),
            sub_workspace_dir="agents/surrogate",
        )

        updated_belief = content.strip()
        if updated_belief and "<|tool_calls_section_begin|>" not in updated_belief:
            latest_entry = self._latest_round_entry(data_index_address)
            write_text(
                belief_path,
                self._format_belief(updated_belief, latest_entry),
            )

        project_path = artifacts.get("project")
        if project_path:
            next_phase = PHASE_STOP if context.get("final_surrogate_update") else PHASE_ACQUIRE
            save_checkpoint(Path(project_path), round_index=round_index, next_phase=next_phase)
        return str(belief_path)

    @staticmethod
    def _read_data_bundle(data_address: Any, data_index_address: Any) -> str:
        parts = []
        index_path = Path(str(data_index_address)) if data_index_address else None
        index_payload: Dict[str, Any] = {}
        if index_path and index_path.is_file():
            index_payload = read_json(index_path) or {}
            parts.append("### data/index.json\n" + read_text_if_exists(index_path, max_chars=20000))
        data_dir = Path(str(data_address)) if data_address else None
        if data_dir and data_dir.is_dir():
            referenced_files = [
                str(entry.get("data_file"))
                for entry in index_payload.get("rounds") or []
                if entry.get("data_file")
            ]
            for filename in referenced_files[-10:]:
                path = data_dir / filename
                if path.is_file():
                    parts.append(f"### data/{path.name}\n" + read_text_if_exists(path, max_chars=12000))
        return "\n\n".join(parts)[:80000] or "(no evaluated data yet)"

    @staticmethod
    def _latest_round_entry(data_index_address: Any) -> Dict[str, Any]:
        index_path = Path(str(data_index_address)) if data_index_address else None
        payload = read_json(index_path) if index_path and index_path.is_file() else {}
        entries = list((payload or {}).get("rounds") or [])
        return max(entries, key=lambda item: int(item.get("round_index") or 0), default={})

    @staticmethod
    def _format_belief(content: str, entry: Dict[str, Any]) -> str:
        """Attach authoritative, machine-readable identity to a belief document."""
        cleaned = re.sub(r"^\s*#\s+优化认知\s*", "", content, count=1).lstrip()
        metadata = {
            "round_index": int(entry.get("round_index") or 0),
            "phase": entry.get("phase"),
            "candidate_id": entry.get("candidate_id"),
            "evaluation_id": entry.get("evaluation_id"),
            "data_file": entry.get("data_file"),
            "result_count": int(entry.get("result_count") or 0),
            "successful_result_count": int(entry.get("successful_result_count") or 0),
            "failed_result_count": int(entry.get("failed_result_count") or 0),
            "feasible_result_count": int(entry.get("feasible_result_count") or 0),
        }
        meta_json = json.dumps(metadata, ensure_ascii=False, separators=(",", ":"))
        identity = (
            f"<!-- thnl-belief-meta:{meta_json} -->\n"
            "# 优化认知\n\n"
            "## 系统数据版本\n\n"
            f"- 分析轮次：第 {metadata['round_index']} 轮（{metadata['phase'] or 'unknown'}）\n"
            f"- 候选方案 ID：`{metadata['candidate_id'] or 'unknown'}`\n"
            f"- Evaluation ID：`{metadata['evaluation_id'] or 'unknown'}`\n"
            f"- 数据文件：`{metadata['data_file'] or 'unknown'}`\n"
            f"- 总尝试/成功/失败/可行：{metadata['result_count']} / "
            f"{metadata['successful_result_count']} / {metadata['failed_result_count']} / "
            f"{metadata['feasible_result_count']}\n\n"
            "> 以上元数据由程序根据 data/index.json 写入，是本认知文件唯一可信的轮次标识。"
        )
        return identity + ("\n\n## 模型分析\n\n" + cleaned if cleaned else "") + "\n"

    def _prompt_kwargs(
        self,
        *,
        round_index: int,
        belief_path: Path,
        task_text: Any,
        task_payload: Dict[str, Any],
        data_address: Any,
        data_index_address: Any,
    ) -> Dict[str, Any]:
        return {
            "task_json": to_json({self.task_key: task_text}),
            "belief_address": read_text_if_exists(belief_path, max_chars=30000),
            "data_address": self._read_data_bundle(data_address, data_index_address),
            "data_index_address": "Included inline with the evaluated data below.",
            "round_index": round_index,
        }
