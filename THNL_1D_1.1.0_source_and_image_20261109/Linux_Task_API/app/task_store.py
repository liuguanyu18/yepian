from __future__ import annotations

import csv
from datetime import datetime
from io import StringIO
import json
from pathlib import Path
import re
import shutil
from typing import Any

from .governance import VersionLedger, record_task_release


TERMINAL_STATUSES = {"completed", "failed", "stopped"}
_HISTORY_RE = re.compile(r"^round_(\d{3})_(initialization|acquisition)_\d+\.json$")
_SAFE_TASK_ID_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_INPUT_SECTION_KEYS = {
    "指定的固定值": "fixed_values",
    "次优的待推荐参数": "secondary_parameters",
    "待智能推荐的参数": "intelligent_parameters",
    "判定条件": "conditions",
    "判定": "conditions",
}


def _expected_constraint_metrics(input_text: str) -> list[str]:
    expected: list[str] = []
    if "叶片高度" in input_text:
        expected.extend(["Height_1", "Height_2"])
    if re.search(r"AN\s*[²2]", input_text, re.IGNORECASE):
        expected.append("AN2")
    if re.search(r"Ma\s*1|导叶出口马赫数", input_text, re.IGNORECASE):
        expected.append("Ma1")
    if re.search(r"Ma\s*2|动叶出口马赫数", input_text, re.IGNORECASE):
        expected.append("Ma2")
    return expected


def _constraint_label_mismatches(rules: list[dict[str, Any]]) -> list[str]:
    mismatches: list[str] = []
    for rule in rules:
        metric = str(rule.get("metric") or "")
        label = str(rule.get("metric_raw_name") or "")
        if metric == "Ma1" and "动叶" in label:
            mismatches.append("Ma1 被标记为动叶出口马赫数")
        elif metric == "Ma2" and "导叶" in label:
            mismatches.append("Ma2 被标记为导叶出口马赫数")
    return mismatches


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _sanitize_name(value: str) -> str:
    text = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value or "").strip())
    text = re.sub(r"_+", "_", text).strip("_")
    return text or "thnl"


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _safe_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _mtime_iso(path: Path) -> str | None:
    if not path.exists():
        return None
    return datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="microseconds")


def _file_display_name(relative_path: str) -> str:
    name = relative_path.rsplit("/", 1)[-1]
    if relative_path == "result.json":
        return "最终设计结果"
    if relative_path == "task.json":
        return "最终设计参数"
    if relative_path == "project.json":
        return "工程配置"
    if relative_path == "run.log":
        return "运行日志"
    if relative_path == "agents/surrogate/belief.md":
        return "工程判断与代理模型记录"
    if relative_path == "agents/surrogate/data/index.json":
        return "迭代数据索引"
    history = re.fullmatch(
        r"agents/acquisition/history/round_(\d{3})_(initialization|acquisition)_\d+\.json",
        relative_path,
    )
    if history:
        round_label = f"第 {int(history.group(1))} 轮"
        kind_label = "初始化候选记录" if history.group(2) == "initialization" else "候选批次记录"
        return f"{round_label} {kind_label}"
    data = re.fullmatch(
        r"agents/surrogate/data/round_(\d{3})_(initialization|acquisition)_\d+\.csv",
        relative_path,
    )
    if data:
        round_label = f"第 {int(data.group(1))} 轮"
        kind_label = "初始化评估数据" if data.group(2) == "initialization" else "评估数据"
        return f"{round_label} {kind_label}"
    if relative_path.startswith("pi/sessions/"):
        return f"Pi 会话日志 {name}"
    return name


def _file_kind(relative_path: str) -> str:
    suffix = Path(relative_path).suffix.lower()
    return {
        ".json": "JSON",
        ".jsonl": "JSONL",
        ".csv": "CSV",
        ".md": "Markdown",
        ".txt": "Text",
        ".log": "Text",
    }.get(suffix, "Binary")


def _file_version(path: Path) -> str | None:
    if not path.exists():
        return None
    stat = path.stat()
    return f"{stat.st_mtime_ns}:{stat.st_size}"


def _read_text_preview(path: Path, max_bytes: int, *, tail: bool = False) -> tuple[str | None, bool]:
    if not path.is_file():
        return None, False
    data = path.read_bytes()
    truncated = len(data) > max_bytes
    if truncated:
        data = data[-max_bytes:] if tail else data[:max_bytes]
    return data.decode("utf-8", errors="replace"), truncated


def _flatten(value: Any, prefix: str = "") -> dict[str, Any]:
    result: dict[str, Any] = {}
    if isinstance(value, dict):
        for key, child in value.items():
            child_prefix = f"{prefix}.{key}" if prefix else str(key)
            result.update(_flatten(child, child_prefix))
    elif isinstance(value, list):
        if all(not isinstance(item, (dict, list)) for item in value):
            result[prefix] = value
        else:
            for index, child in enumerate(value, start=1):
                result.update(_flatten(child, f"{prefix}[{index}]"))
    else:
        result[prefix] = value
    return result


def _split_input_sections(text: str | None) -> dict[str, str]:
    sections = {
        "fixed_values": "",
        "secondary_parameters": "",
        "intelligent_parameters": "",
        "conditions": "",
    }
    if not text:
        return sections

    active: str | None = None
    buffers: dict[str, list[str]] = {key: [] for key in sections}
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw_line.strip()
        heading = line.rstrip("：:").strip()
        if heading in _INPUT_SECTION_KEYS:
            active = _INPUT_SECTION_KEYS[heading]
            continue
        if active is not None:
            buffers[active].append(raw_line.rstrip())

    for key, lines in buffers.items():
        sections[key] = "\n".join(lines).strip()
    return sections


class TaskStore:
    def __init__(self, data_root: Path, file_preview_max_bytes: int, csv_preview_max_rows: int):
        self.data_root = Path(data_root).resolve()
        self.data_root.mkdir(parents=True, exist_ok=True)
        self.file_preview_max_bytes = file_preview_max_bytes
        self.csv_preview_max_rows = csv_preview_max_rows
        self.version_ledger = VersionLedger(self.data_root / "_governance" / "versions.jsonl")

    def create(
        self,
        input_text: str,
        project_name: str = "thnl",
        knowledge_text: str | None = None,
        knowledge_meta: dict[str, Any] | None = None,
        attachments: list[dict[str, Any]] | None = None,
        release: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        base_task_id = f"{timestamp}_{_sanitize_name(project_name)}"
        task_id = base_task_id
        suffix = 2
        while (self.data_root / task_id).exists():
            task_id = f"{base_task_id}_{suffix:02d}"
            suffix += 1

        root = self.data_root / task_id
        input_dir = root / "input"
        workspace = root / "workspace"
        input_dir.mkdir(parents=True, exist_ok=False)
        workspace.mkdir(parents=True, exist_ok=True)
        input_content = input_text
        if attachments:
            attachments_dir = input_dir / "attachments"
            attachments_dir.mkdir(parents=True, exist_ok=True)
            attachment_sections: list[str] = []
            for index, attachment in enumerate(attachments, start=1):
                raw_name = str(attachment.get("name") or f"attachment_{index}")
                content = attachment.get("content")
                if content:
                    safe_name = _sanitize_name(raw_name) or f"attachment_{index}"
                    path = attachments_dir / f"{index:02d}_{safe_name}"
                    path.write_text(str(content), encoding="utf-8")
                    attachment_sections.append(
                        f"## 附件 {index}：{raw_name}\n{str(content).strip()}"
                    )
            if attachment_sections:
                input_content = f"{input_text}\n\n" + "\n\n".join(attachment_sections)
        (input_dir / "input.md").write_text(input_content, encoding="utf-8")
        knowledge_path = None
        if knowledge_text:
            knowledge_path = input_dir / "knowledge.md"
            knowledge_path.write_text(knowledge_text, encoding="utf-8")
        meta = {
            # Keep task_id internally for DockerRunner/backward-compatible api_meta files.
            # External API responses use run_id to distinguish it from THNL task.json.task_id.
            "task_id": task_id,
            "run_id": task_id,
            "project_name": _sanitize_name(project_name),
            "status": "created",
            "container_name": f"thnl-{task_id}",
            "container_id": None,
            "exit_code": None,
            "error": None,
            "root": str(root),
            "input_dir": str(input_dir),
            "workspace": str(workspace),
            "created_at": _now(),
            "started_at": None,
            "finished_at": None,
            "knowledge_path": str(knowledge_path) if knowledge_path else None,
            "knowledge": knowledge_meta,
        }
        if release is not None:
            # 任务结果必须绑定完整版本指纹，缺任一版本面即视为未知而非一致。
            payload = record_task_release(root, release, self.version_ledger)
            meta["release_fingerprint"] = payload["fingerprint"]
        _atomic_write_json(root / "api_meta.json", meta)
        return meta

    def get(self, task_id: str) -> dict[str, Any]:
        payload = _safe_json(self._task_root(task_id) / "api_meta.json")
        if payload is None:
            raise FileNotFoundError(task_id)
        return payload

    def update(self, task_id: str, **updates: Any) -> dict[str, Any]:
        root = self._task_root(task_id)
        meta = self.get(task_id)
        meta.update(updates)
        _atomic_write_json(root / "api_meta.json", meta)
        return meta

    def delete(self, task_id: str) -> None:
        root = self._task_root(task_id)
        shutil.rmtree(root)

    def list(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for child in sorted(self.data_root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if not child.is_dir():
                continue
            payload = _safe_json(child / "api_meta.json")
            if payload:
                items.append(payload)
        return items

    def workspace(self, task_id: str) -> Path:
        return Path(self.get(task_id)["workspace"]).resolve()

    def input_dir(self, task_id: str) -> Path:
        return Path(self.get(task_id)["input_dir"]).resolve()

    def task_spec(self, task_id: str) -> dict[str, Any]:
        meta = self.get(task_id)
        workspace = Path(meta["workspace"])
        input_path = Path(meta["input_dir"]) / "input.md"
        original_input, input_truncated = _read_text_preview(
            input_path, self.file_preview_max_bytes, tail=False
        )
        raw = _safe_json(workspace / "task.json")
        thnl_task = (raw or {}).get("thnl_task") or {}
        candidate_parameters = thnl_task.get("candidate_parameters") or []
        expected_match = re.search(r"(?:选择|推荐|优化)?\s*(\d+)\s*个(?:设计)?参数", original_input or "")
        expected_count = int(expected_match.group(1)) if expected_match else None
        actual_count = len(candidate_parameters)
        candidate_names = {
            str(item.get("raw_name") or item.get("name") or "").strip()
            for item in candidate_parameters
            if isinstance(item, dict)
        }
        mentioned_expected = [
            token
            for token in ("反力度", "速度比", "ALF1", "Rm1/Rm2", "载荷系数", "导叶弦长", "动叶弦长")
            if token.lower() in (original_input or "").lower()
        ]
        missing_expected = [
            token
            for token in mentioned_expected
            if not any(token.lower() in name.lower() for name in candidate_names)
        ]
        count_ok = expected_count is None or actual_count == expected_count
        passed = count_ok and not missing_expected
        if expected_count is not None and not count_ok:
            message = f"用户要求 {expected_count} 个参数，但 THNL 实际纳入 {actual_count} 个，请检查未解析项。"
        elif missing_expected:
            message = f"用户点名的参数中缺失或被排除：{'、'.join(missing_expected)}。"
        elif expected_count is not None:
            message = f"用户要求的 {expected_count} 个参数已全部进入 THNL。"
        else:
            message = f"THNL 已纳入 {actual_count} 个优化参数。"
        parameter_validation = {
            "expected_count": expected_count,
            "actual_count": actual_count,
            "missing_expected": missing_expected,
            "passed": passed,
            "message": message,
        }
        objective = thnl_task.get("objective") or {}
        objective_rules = objective.get("rules") or []
        objective_metrics = {
            str(rule.get("metric") or "")
            for rule in objective_rules
            if isinstance(rule, dict)
        }
        expected_constraints = _expected_constraint_metrics(original_input or "")
        missing_constraints = [metric for metric in expected_constraints if metric not in objective_metrics]
        label_mismatches = _constraint_label_mismatches(
            [rule for rule in objective_rules if isinstance(rule, dict)]
        )
        constraints_valid = not missing_constraints and not label_mismatches
        constraint_validation = {
            "expected_metrics": expected_constraints,
            "actual_metrics": sorted(objective_metrics),
            "missing_expected": missing_constraints,
            "label_mismatches": label_mismatches,
            "passed": constraints_valid,
            "message": (
                "用户要求的约束已全部进入 Evaluator。"
                if constraints_valid
                else "；".join(filter(None, [
                    f"用户要求的约束中缺失或未进入 Evaluator：{'、'.join(missing_constraints)}"
                    if missing_constraints else "",
                    f"指标名称与物理位置不一致：{'、'.join(label_mismatches)}"
                    if label_mismatches else "",
                ])) + "。该任务结果不能视为完整验收。"
            ),
        }
        return {
            "run_id": task_id,
            "algorithm_task_id": (raw or {}).get("task_id"),
            "ready": raw is not None,
            "original_input": original_input,
            "original_input_truncated": input_truncated,
            "submitted_sections": _split_input_sections(original_input),
            "input_summary": thnl_task.get("input_summary"),
            "fixed_input": thnl_task.get("fixed_input") or {},
            "candidate_parameters": candidate_parameters,
            "parameter_validation": parameter_validation,
            "constraint_validation": constraint_validation,
            "objective": objective,
            "unresolved_items": thnl_task.get("unresolved_items") or [],
            "notes": thnl_task.get("notes") or [],
        }

    def proposals(self, task_id: str) -> dict[str, Any]:
        workspace = self.workspace(task_id)
        history_dir = workspace / "agents" / "acquisition" / "history"
        data_index = _safe_json(workspace / "agents" / "surrogate" / "data" / "index.json") or {}
        history_paths = self._indexed_history_paths(workspace, list(data_index.get("rounds") or []))
        items: list[dict[str, Any]] = []
        columns: list[str] = []
        if history_dir.is_dir():
            for path in history_paths:
                match = _HISTORY_RE.match(path.name)
                payload = _safe_json(path)
                if not match or payload is None:
                    continue
                proposal = payload.get("data") or {}
                flat = _flatten(proposal)
                for key in flat:
                    if key and key not in columns:
                        columns.append(key)
                items.append(
                    {
                        "sequence": len(items) + 1,
                        "round_index": int(match.group(1)),
                        "phase": match.group(2),
                        "candidate_id": payload.get("candidate_id"),
                        "reason": payload.get("reason"),
                        "created_at": _mtime_iso(path),
                        "proposal": proposal,
                        "flat_parameters": flat,
                    }
                )
        task_json = _safe_json(workspace / "task.json") or {}
        return {
            "run_id": task_id,
            "algorithm_task_id": task_json.get("task_id"),
            "total": len(items),
            "parameter_columns": columns,
            "items": items,
            "updated_at": self._latest_mtime(history_paths),
        }

    def evaluations(self, task_id: str, *, offset: int = 0, limit: int = 500) -> dict[str, Any]:
        workspace = self.workspace(task_id)
        data_dir = workspace / "agents" / "surrogate" / "data"
        data_index = _safe_json(data_dir / "index.json") or {}
        rounds = list(data_index.get("rounds") or [])
        rounds.sort(key=lambda item: int(item.get("round_index") or 0))

        all_columns: list[str] = []
        all_rows: list[dict[str, Any]] = []
        for entry in rounds:
            data_file = entry.get("data_file")
            if not data_file:
                continue
            rows, columns = self._read_csv(data_dir / str(data_file))
            for column in columns:
                if column not in all_columns:
                    all_columns.append(column)
            for result_index, row in enumerate(rows):
                all_rows.append(
                    {
                        "round_index": int(entry.get("round_index") or 0),
                        "phase": entry.get("phase"),
                        "candidate_id": entry.get("candidate_id"),
                        "evaluation_id": entry.get("evaluation_id"),
                        "result_index": result_index,
                        "values": row,
                    }
                )

        task_json = _safe_json(workspace / "task.json") or {}
        return {
            "run_id": task_id,
            "algorithm_task_id": task_json.get("task_id"),
            "total_rows": len(all_rows),
            "offset": offset,
            "limit": limit,
            "columns": all_columns,
            "rows": all_rows[offset : offset + limit],
            "rounds": rounds,
            "latest_round": rounds[-1] if rounds else None,
            "updated_at": _mtime_iso(data_dir / "index.json"),
        }

    def candidate_points(self, task_id: str, *, offset: int = 0, limit: int = 500) -> dict[str, Any]:
        """Return the actual evaluator-expanded design points from per-round CSV input columns."""
        workspace = self.workspace(task_id)
        data_dir = workspace / "agents" / "surrogate" / "data"
        data_index = _safe_json(data_dir / "index.json") or {}
        rounds = list(data_index.get("rounds") or [])
        rounds.sort(key=lambda item: int(item.get("round_index") or 0))

        input_columns: list[str] = []
        all_rows: list[dict[str, Any]] = []
        for entry in rounds:
            data_file = entry.get("data_file")
            if not data_file:
                continue
            rows, columns = self._read_csv(data_dir / str(data_file))
            point_columns = [
                column
                for column in columns
                if column == "point_index" or column.startswith("input.")
            ]
            for column in point_columns:
                if column not in input_columns:
                    input_columns.append(column)
            for result_index, row in enumerate(rows):
                values = {column: row.get(column) for column in point_columns}
                all_rows.append(
                    {
                        "round_index": int(entry.get("round_index") or 0),
                        "phase": entry.get("phase"),
                        "candidate_id": entry.get("candidate_id"),
                        "evaluation_id": entry.get("evaluation_id"),
                        "result_index": result_index,
                        "values": values,
                    }
                )

        task_json = _safe_json(workspace / "task.json") or {}
        return {
            "run_id": task_id,
            "algorithm_task_id": task_json.get("task_id"),
            "total_rows": len(all_rows),
            "offset": offset,
            "limit": limit,
            "columns": input_columns,
            "rows": all_rows[offset : offset + limit],
            "updated_at": _mtime_iso(data_dir / "index.json"),
        }

    def belief(self, task_id: str) -> dict[str, Any]:
        workspace = self.workspace(task_id)
        path = workspace / "agents" / "surrogate" / "belief.md"
        content, truncated = _read_text_preview(path, self.file_preview_max_bytes, tail=False)
        task_json = _safe_json(workspace / "task.json") or {}
        data_index = _safe_json(workspace / "agents" / "surrogate" / "data" / "index.json") or {}
        return {
            "run_id": task_id,
            "algorithm_task_id": task_json.get("task_id"),
            "ready": path.is_file(),
            "updated_at": _mtime_iso(path),
            "truncated": truncated,
            "content": content,
            "validation": self._belief_validation(content, list(data_index.get("rounds") or [])),
        }

    def final_result(self, task_id: str) -> dict[str, Any]:
        workspace = self.workspace(task_id)
        result_path = workspace / "result.json"
        result = _safe_json(result_path)
        if result is None:
            task_json = _safe_json(workspace / "task.json") or {}
            return {
                "run_id": task_id,
                "algorithm_task_id": task_json.get("task_id"),
                "ready": False,
                "updated_at": None,
                "result": None,
                "columns": [],
                "feasible_rows": [],
            }

        data_dir = workspace / "agents" / "surrogate" / "data"
        data_index = _safe_json(data_dir / "index.json") or {}
        rounds = list(data_index.get("rounds") or [])
        cache: dict[str, list[dict[str, str]]] = {}
        columns: list[str] = []
        hydrated: list[dict[str, Any]] = []
        for ref in result.get("feasible_results") or []:
            candidate_id = ref.get("candidate_id")
            evaluation_id = ref.get("evaluation_id")
            result_index = int(ref.get("result_index") or 0)
            entry = next(
                (
                    item
                    for item in rounds
                    if item.get("candidate_id") == candidate_id
                    and item.get("evaluation_id") == evaluation_id
                ),
                None,
            )
            row: dict[str, Any] | None = None
            if entry and entry.get("data_file"):
                data_file = str(entry["data_file"])
                if data_file not in cache:
                    cache[data_file], csv_columns = self._read_csv(data_dir / data_file)
                    for column in csv_columns:
                        if column not in columns:
                            columns.append(column)
                rows = cache[data_file]
                if 0 <= result_index < len(rows):
                    row = rows[result_index]
            hydrated.append(
                {
                    **ref,
                    "round_index": entry.get("round_index") if entry else None,
                    "values": row,
                }
            )
        task_json = _safe_json(workspace / "task.json") or {}
        rules = ((task_json.get("thnl_task") or {}).get("objective") or {}).get("rules") or []
        constraint_validation = self.task_spec(task_id)["constraint_validation"]
        ranked = []
        for item in hydrated:
            constraints = self._constraint_results(item.get("values"), rules)
            evaluated_margins = [
                constraint["normalized_margin"]
                for constraint in constraints
                if constraint.get("normalized_margin") is not None
            ]
            rank_score = min(evaluated_margins) if evaluated_margins else None
            ranked.append({**item, "constraints": constraints, "rank_score": rank_score})
        ranked.sort(
            key=lambda item: (
                item["rank_score"] is None,
                -float(item["rank_score"] or 0),
                str(item.get("candidate_id") or ""),
                int(item.get("result_index") or 0),
            )
        )
        eligible = [
            item for item in ranked
            if str((item.get("values") or {}).get("passed") or "").lower() == "true"
            and item.get("constraints")
            and all(constraint.get("status") == "passed" for constraint in item["constraints"])
        ]
        recommended = eligible[0] if constraint_validation["passed"] and eligible else None
        if recommended is not None:
            recommended = {
                **recommended,
                "recommendation_id": f"{recommended.get('candidate_id')} / 评估点 {(recommended.get('values') or {}).get('point_index') or int(recommended.get('result_index') or 0) + 1}",
                "evaluator_passed": str((recommended.get("values") or {}).get("passed") or "").lower() == "true",
            }
        return {
            "run_id": task_id,
            "algorithm_task_id": result.get("task_id"),
            "ready": True,
            "updated_at": _mtime_iso(result_path),
            "result": result,
            "columns": columns,
            "feasible_rows": hydrated,
            "recommended_solution": recommended,
            "constraint_validation": constraint_validation,
            "result_accepted": bool(constraint_validation["passed"] and recommended is not None),
            "ranking_rule": (
                "在 Evaluator 判定可行且全部必选约束均已评估通过的方案中，优先选择最差归一化约束裕度最大的方案；并以候选方案 ID、评估点序号确定并列次序。"
                if constraint_validation["passed"]
                else "任务约束未完整映射到 Evaluator，本次结果仅保留为过程数据，不生成最终推荐方案。"
            ),
        }

    def progress(self, task_id: str) -> dict[str, Any]:
        meta = self.get(task_id)
        workspace = Path(meta["workspace"])
        project = _safe_json(workspace / "project.json") or {}
        task = _safe_json(workspace / "task.json")
        result = _safe_json(workspace / "result.json")
        data_index_path = workspace / "agents" / "surrogate" / "data" / "index.json"
        data_index = _safe_json(data_index_path) or {}
        rounds = list(data_index.get("rounds") or [])
        history_dir = workspace / "agents" / "acquisition" / "history"
        history_paths = self._indexed_history_paths(workspace, rounds)

        phase = self._derive_phase(meta, project, task, data_index, result)
        checkpoint = project.get("checkpoint") or {}
        latest_round = rounds[-1] if rounds else None
        latest_proposal: dict[str, Any] | None = None
        latest_proposal_round: int | None = None
        if history_paths:
            path = history_paths[-1]
            payload = _safe_json(path) or {}
            match = _HISTORY_RE.match(path.name)
            if match:
                latest_proposal_round = int(match.group(1))
                latest_proposal = {
                    "round_index": latest_proposal_round,
                    "candidate_id": payload.get("candidate_id"),
                    "reason": payload.get("reason"),
                }

        result_count = sum(int(item.get("result_count") or 0) for item in rounds)
        successful_count = sum(int(item.get("successful_result_count") or 0) for item in rounds)
        failed_count = sum(int(item.get("failed_result_count") or 0) for item in rounds)
        feasible_count = sum(int(item.get("feasible_result_count") or 0) for item in rounds)
        latest_counts = {
            "round_index": int((latest_round or {}).get("round_index") or 0),
            "phase": (latest_round or {}).get("phase"),
            "batch_kind": "初始化批次" if (latest_round or {}).get("phase") == "initialization" else "候选批次",
            "evaluation_point_count": int((latest_round or {}).get("result_count") or 0),
            "successful_count": int((latest_round or {}).get("successful_result_count") or 0),
            "failed_count": int((latest_round or {}).get("failed_result_count") or 0),
            "feasible_count": int((latest_round or {}).get("feasible_result_count") or 0),
        }

        current_evaluation: dict[str, Any] = {"state": "not_started"}
        if latest_proposal is not None and latest_proposal_round is not None:
            matching = next(
                (
                    item
                    for item in reversed(rounds)
                    if int(item.get("round_index") or 0) == latest_proposal_round
                    and item.get("candidate_id") == latest_proposal.get("candidate_id")
                ),
                None,
            )
            if matching is None and meta.get("status") == "running":
                current_evaluation = {
                    "state": "running" if phase == "evaluate" else "pending",
                    "candidate_id": latest_proposal.get("candidate_id"),
                }
            elif matching is not None:
                current_evaluation = {
                    "state": "failed" if matching.get("error") else "completed",
                    "candidate_id": matching.get("candidate_id"),
                    "result_count": int(matching.get("result_count") or 0),
                    "successful_result_count": int(matching.get("successful_result_count") or 0),
                    "failed_result_count": int(matching.get("failed_result_count") or 0),
                    "feasible_result_count": int(matching.get("feasible_result_count") or 0),
                    "error": matching.get("error"),
                }

        return {
            "run_id": task_id,
            "algorithm_task_id": (task or {}).get("task_id"),
            "status": meta.get("status"),
            "phase": phase,
            "round_index": checkpoint.get("round_index"),
            "progress_percent": 100 if meta.get("status") == "completed" else None,
            "counts": {
                "proposal_count": len(history_paths),
                "evaluated_round_count": len(rounds),
                "result_row_count": result_count,
                "successful_result_count": successful_count,
                "failed_result_count": failed_count,
                "feasible_result_count": feasible_count,
                "evaluation_point_count": result_count,
                "candidate_batch_count": len(history_paths),
            },
            "cumulative": {
                "evaluation_point_count": result_count,
                "successful_count": successful_count,
                "failed_count": failed_count,
                "feasible_count": feasible_count,
            },
            "current_batch": latest_counts,
            "latest_proposal": latest_proposal,
            "latest_evaluation": latest_round,
            "current_evaluation": current_evaluation,
            "result_ready": result is not None,
            "resource_versions": {
                "task": _file_version(workspace / "task.json"),
                "proposals": self._latest_version(history_paths),
                "evaluations": _file_version(data_index_path),
                "belief": _file_version(workspace / "agents" / "surrogate" / "belief.md"),
                "result": _file_version(workspace / "result.json"),
            },
            "created_at": meta.get("created_at"),
            "started_at": meta.get("started_at"),
            "finished_at": meta.get("finished_at"),
            "error": meta.get("error"),
        }

    def list_workspace_files(self, task_id: str) -> list[dict[str, Any]]:
        workspace = self.workspace(task_id)
        data_index = _safe_json(workspace / "agents" / "surrogate" / "data" / "index.json") or {}
        feasible_files = {
            f"agents/surrogate/data/{item['data_file']}"
            for item in data_index.get("rounds") or []
            if item.get("data_file") and int(item.get("feasible_result_count") or 0) > 0
        }
        items: list[dict[str, Any]] = []
        for path in sorted(workspace.rglob("*")):
            if path.is_file():
                stat = path.stat()
                relative = path.relative_to(workspace).as_posix()
                pinned = relative in {"result.json", "task.json"} or relative in feasible_files
                if relative in {"result.json", "task.json"} or relative in feasible_files:
                    category = "最终设计成果"
                elif relative.startswith("agents/acquisition/") or relative.startswith("agents/surrogate/"):
                    category = "迭代数据"
                elif relative.startswith("pi/") or relative == "project.json" or relative == "run.log" or relative.endswith(".log"):
                    category = "配置与运行日志"
                else:
                    category = "配置与运行日志"
                items.append(
                    {
                        "path": relative,
                        "name": path.name,
                        "display_name": _file_display_name(relative),
                        "category": category,
                        "type": _file_kind(relative),
                        "size": stat.st_size,
                        "modified_at": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
                        "mtime": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
                        "is_dir": False,
                        "pinned": pinned,
                        "collapsed": relative.startswith("pi/sessions/"),
                    }
                )
        return items

    def resolve_workspace_file(self, task_id: str, relative_path: str) -> Path:
        workspace = self.workspace(task_id)
        candidate = (workspace / relative_path).resolve()
        try:
            candidate.relative_to(workspace)
        except ValueError as exc:
            raise ValueError("path escapes task workspace") from exc
        if not candidate.is_file():
            raise FileNotFoundError(relative_path)
        return candidate

    def content(self, task_id: str, relative_path: str, *, csv_limit: int | None = None) -> dict[str, Any]:
        path = self.resolve_workspace_file(task_id, relative_path)
        suffix = path.suffix.lower()
        common = {
            "run_id": task_id,
            "path": relative_path,
            "size": path.stat().st_size,
            "updated_at": _mtime_iso(path),
        }
        if suffix == ".json":
            if path.stat().st_size > self.file_preview_max_bytes:
                return {**common, "type": "json", "too_large": True, "content": None}
            return {**common, "type": "json", "too_large": False, "content": _safe_json(path)}
        if suffix == ".csv":
            rows, columns = self._read_csv(path)
            limit = csv_limit or self.csv_preview_max_rows
            return {
                **common,
                "type": "csv",
                "columns": columns,
                "total_rows": len(rows),
                "rows": rows[:limit],
                "truncated": len(rows) > limit,
            }
        if suffix in {".md", ".txt", ".log"}:
            content, truncated = _read_text_preview(
                path, self.file_preview_max_bytes, tail=suffix == ".log"
            )
            return {
                **common,
                "type": "markdown" if suffix == ".md" else "text",
                "content": content,
                "truncated": truncated,
            }
        return {**common, "type": "binary", "content": None}

    @staticmethod
    def _derive_phase(
        meta: dict[str, Any],
        project: dict[str, Any],
        task: dict[str, Any] | None,
        data_index: dict[str, Any],
        result: dict[str, Any] | None,
    ) -> str:
        if result and result.get("status") == "completed":
            return "completed"
        if meta.get("status") in TERMINAL_STATUSES:
            return str(meta["status"])
        if not project:
            return "starting"
        if task is None:
            return "task_parse"
        checkpoint = project.get("checkpoint") or {}
        next_phase = checkpoint.get("next_phase")
        if next_phase:
            return str(next_phase)
        if not (data_index.get("rounds") or []):
            return "initialize"
        return "surrogate"

    def _read_csv(self, path: Path) -> tuple[list[dict[str, str]], list[str]]:
        if not path.is_file():
            return [], []
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        reader = csv.DictReader(StringIO(text))
        columns = list(reader.fieldnames or [])
        return [dict(row) for row in reader], columns

    @staticmethod
    def _indexed_history_paths(workspace: Path, rounds: list[dict[str, Any]]) -> list[Path]:
        history_dir = workspace / "agents" / "acquisition" / "history"
        if not history_dir.is_dir():
            return []
        paths: list[Path] = []
        for entry in sorted(rounds, key=lambda item: int(item.get("round_index") or 0)):
            round_index = int(entry.get("round_index") or 0)
            phase = str(entry.get("phase") or "")
            candidate_id = str(entry.get("candidate_id") or "")
            for path in sorted(history_dir.glob(f"round_{round_index:03d}_{phase}_*.json")):
                payload = _safe_json(path) or {}
                if str(payload.get("candidate_id") or "") == candidate_id:
                    paths.append(path)
                    break
        return paths

    @staticmethod
    def _belief_validation(content: str | None, rounds: list[dict[str, Any]]) -> dict[str, Any]:
        content = content or ""
        latest = max(rounds, key=lambda item: int(item.get("round_index") or 0), default=None)
        if latest is None:
            return {"passed": not content.strip(), "message": "尚无已评估轮次。"}
        expected = {
            "round_index": int(latest.get("round_index") or 0),
            "candidate_id": latest.get("candidate_id"),
            "evaluation_id": latest.get("evaluation_id"),
            "data_file": latest.get("data_file"),
        }
        match = re.search(r"<!--\s*thnl-belief-meta:(\{.*?\})\s*-->", content[:5000])
        if not match:
            return {
                "passed": False,
                "expected": expected,
                "actual": None,
                "message": "认知文件缺少系统轮次元数据，不能确认其与最新评估数据一致。",
            }
        try:
            actual = json.loads(match.group(1))
        except json.JSONDecodeError:
            return {
                "passed": False,
                "expected": expected,
                "actual": None,
                "message": "认知文件的系统轮次元数据格式无效。",
            }
        mismatched = [key for key, value in expected.items() if actual.get(key) != value]
        return {
            "passed": not mismatched,
            "expected": expected,
            "actual": {key: actual.get(key) for key in expected},
            "mismatched_fields": mismatched,
            "message": (
                "认知文件与最新评估轮次一致。"
                if not mismatched
                else f"认知文件与最新评估轮次不一致：{', '.join(mismatched)}。"
            ),
        }

    @staticmethod
    def _constraint_results(values: dict[str, Any] | None, rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
        row = values or {}
        results: list[dict[str, Any]] = []
        for rule in rules:
            metric = rule.get("metric")
            actual_raw = None
            if isinstance(metric, str):
                matching_key = next(
                    (key for key in row if key == metric or key.endswith(f".{metric}")),
                    None,
                )
                actual_raw = row.get(matching_key) if matching_key else None
            try:
                actual = float(actual_raw) if actual_raw not in (None, "") else None
            except (TypeError, ValueError):
                actual = None
            lower = rule.get("lower")
            upper = rule.get("upper")
            if actual is None:
                status = "not_evaluated"
                normalized_margin = None
            else:
                passed = (lower is None or actual >= float(lower)) and (upper is None or actual <= float(upper))
                status = "passed" if passed else "failed"
                margins = []
                if lower is not None:
                    margins.append((actual - float(lower)) / max(abs(float(lower)), 1.0))
                if upper is not None:
                    margins.append((float(upper) - actual) / max(abs(float(upper)), 1.0))
                normalized_margin = min(margins) if margins else None
            results.append({
                "name": rule.get("metric_raw_name") or metric,
                "metric": metric,
                "lower": lower,
                "upper": upper,
                "threshold": (
                    f"≥ {lower}" if lower is not None and upper is None
                    else f"≤ {upper}" if upper is not None and lower is None
                    else f"{lower} ～ {upper}"
                ),
                "actual": actual,
                "unit": rule.get("unit"),
                "status": status,
                "normalized_margin": normalized_margin,
            })
        return results

    @staticmethod
    def _latest_mtime(paths: list[Path]) -> str | None:
        existing = [path for path in paths if path.exists()]
        if not existing:
            return None
        latest = max(existing, key=lambda path: path.stat().st_mtime_ns)
        return _mtime_iso(latest)

    @staticmethod
    def _latest_version(paths: list[Path]) -> str | None:
        existing = [path for path in paths if path.exists()]
        if not existing:
            return None
        latest = max(existing, key=lambda path: path.stat().st_mtime_ns)
        return _file_version(latest)

    def _task_root(self, task_id: str) -> Path:
        if (
            not task_id
            or len(task_id) > 180
            or task_id in {".", ".."}
            or not _SAFE_TASK_ID_RE.fullmatch(task_id)
        ):
            raise FileNotFoundError(task_id)
        root = (self.data_root / task_id).resolve()
        try:
            root.relative_to(self.data_root)
        except ValueError as exc:
            raise FileNotFoundError(task_id) from exc
        if not root.is_dir():
            raise FileNotFoundError(task_id)
        return root
