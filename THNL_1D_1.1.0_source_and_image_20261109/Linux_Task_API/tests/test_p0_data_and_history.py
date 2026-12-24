from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from app.chat_store import ChatStore
from app.task_store import TaskStore
from app.tools import ToolExecutor, public_tool_catalog


class P0DataAndHistoryTests(unittest.TestCase):
    def _make_store(self, tmp_path: Path) -> tuple[TaskStore, str]:
        run_id = "20260101_000000_thnl"
        root = tmp_path / run_id
        workspace = root / "workspace"
        data_dir = workspace / "agents" / "surrogate" / "data"
        input_dir = root / "input"
        data_dir.mkdir(parents=True)
        input_dir.mkdir(parents=True)
        input_dir.joinpath("input.md").write_text("优化 1 个参数", encoding="utf-8")
        root.joinpath("api_meta.json").write_text(json.dumps({
            "task_id": run_id,
            "status": "completed",
            "workspace": str(workspace),
            "input_dir": str(input_dir),
            "created_at": "2026-01-01T00:00:00",
        }), encoding="utf-8")
        return TaskStore(tmp_path, 100_000, 100), run_id

    def test_chat_title_and_legacy_task_keep_original_request(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            chats = ChatStore(Path(directory))
            chat = chats.create("。")
            self.assertEqual(chat["title"], "未命名会话")

            knowledge_chat = chats.create("知识测试")
            chats.append_exchange(
                knowledge_chat["chat_id"],
                "知识问题",
                "带来源的回答",
                "knowledge_qa",
                [{"citation_id": "cite_1", "book_title": "测试书籍", "page": 12}],
                "knowledge_qa",
            )
            persisted = chats.get(knowledge_chat["chat_id"])["messages"][-1]
            self.assertEqual(persisted["sources"][0]["citation_id"], "cite_1")
            self.assertEqual(persisted["skill"], "knowledge_qa")

            request = "请优化 10 个涡轮设计参数"
            chats.append_task(chat["chat_id"], "run_1", request, status="completed")
            record = chats.get(chat["chat_id"])
            self.assertEqual(record["messages"][0]["role"], "user")
            self.assertEqual(record["messages"][0]["content"], request)
            self.assertIn("timestamp", record["messages"][0])
            self.assertEqual(record["messages"][1]["run_id"], "run_1")
            summary = next(item for item in chats.list() if item["chat_id"] == chat["chat_id"])
            self.assertEqual(summary["run_ids"], ["run_1"])

    def test_delete_exchange_removes_user_turn_and_matching_assistant_messages(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            chats = ChatStore(Path(directory))
            chat = chats.create("第一问")
            first = chats.append_exchange(chat["chat_id"], "第一问", "第一答", "general")
            chats.append_exchange(chat["chat_id"], "第二问", "第二答", "general")

            first_user_id = first["messages"][0]["message_id"]
            result = chats.delete_exchange(chat["chat_id"], first_user_id)

            self.assertEqual([message["content"] for message in result["messages"]], ["第二问", "第二答"])
            with self.assertRaises(ValueError):
                chats.delete_exchange(chat["chat_id"], result["messages"][1]["message_id"])

    def test_constraint_status_comes_from_evaluator_values(self) -> None:
        rules = [
            {"metric": "Height_1", "metric_raw_name": "叶片高度", "lower": 10, "upper": None, "unit": "mm"},
            {"metric": "AN2", "metric_raw_name": "AN²", "lower": None, "upper": 37, "unit": "标准值"},
            {"metric": "Ma1", "metric_raw_name": "Ma1", "lower": None, "upper": 1.5, "unit": "无量纲"},
        ]
        values = {"output.stages[1].Height_1": "12.5", "output.stages[1].AN2": "38"}
        results = TaskStore._constraint_results(values, rules)
        self.assertEqual([item["status"] for item in results], ["passed", "failed", "not_evaluated"])
        self.assertEqual(results[0]["actual"], 12.5)
        self.assertEqual(results[1]["actual"], 38.0)

    def test_belief_validation_rejects_stale_or_unversioned_content(self) -> None:
        rounds = [{
            "round_index": 1,
            "candidate_id": "cand_new",
            "evaluation_id": "eval_new",
            "data_file": "round_001_acquisition_001.csv",
        }]
        missing = TaskStore._belief_validation("# 优化认知\n旧内容", rounds)
        self.assertFalse(missing["passed"])

        metadata = json.dumps({
            "round_index": 0,
            "candidate_id": "cand_old",
            "evaluation_id": "eval_old",
            "data_file": "round_000_initialization_001.csv",
        }, ensure_ascii=False, separators=(",", ":"))
        stale = TaskStore._belief_validation(f"<!-- thnl-belief-meta:{metadata} -->", rounds)
        self.assertFalse(stale["passed"])
        self.assertEqual(
            stale["mismatched_fields"],
            ["round_index", "candidate_id", "evaluation_id", "data_file"],
        )

    def test_task_spec_flags_incomplete_user_constraints(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            tmp_path = Path(directory)
            store, run_id = self._make_store(tmp_path)
            Path(store.get(run_id)["input_dir"]).joinpath("input.md").write_text(
                "叶片高度不低于10mm，AN²不超过37，导叶出口马赫数Ma1不大于1.5。",
                encoding="utf-8",
            )
            store.workspace(run_id).joinpath("task.json").write_text(json.dumps({
                "thnl_task": {
                    "candidate_parameters": [{"name": "x"}],
                    "objective": {"rules": [
                        {"metric": "Height_2", "lower": 10},
                        {"metric": "AN2", "upper": 37},
                        {"metric": "Ma1", "upper": 1.5},
                    ]},
                },
            }), encoding="utf-8")
            validation = store.task_spec(run_id)["constraint_validation"]
            self.assertFalse(validation["passed"])
            self.assertEqual(validation["missing_expected"], ["Height_1"])
            self.assertEqual(validation["label_mismatches"], [])

    def test_progress_and_recommendation_use_index_and_csv(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            tmp_path = Path(directory)
            run_id = "20260101_000000_thnl"
            root = tmp_path / run_id
            workspace = root / "workspace"
            data_dir = workspace / "agents" / "surrogate" / "data"
            input_dir = root / "input"
            data_dir.mkdir(parents=True)
            input_dir.mkdir(parents=True)
            input_dir.joinpath("input.md").write_text("优化 1 个参数", encoding="utf-8")
            root.joinpath("api_meta.json").write_text(json.dumps({
                "task_id": run_id,
                "status": "completed",
                "workspace": str(workspace),
                "input_dir": str(input_dir),
                "created_at": "2026-01-01T00:00:00",
            }), encoding="utf-8")
            workspace.joinpath("task.json").write_text(json.dumps({
                "task_id": "algorithm_1",
                "thnl_task": {
                    "candidate_parameters": [{"name": "x"}],
                    "objective": {"rules": [{"metric": "Ma1", "metric_raw_name": "Ma1", "upper": 1.5, "lower": None}]},
                },
            }), encoding="utf-8")
            workspace.joinpath("result.json").write_text(json.dumps({
                "task_id": "algorithm_1",
                "status": "completed",
                "feasible_results": [{"candidate_id": "cand_1", "evaluation_id": "eval_1", "result_index": 0}],
            }), encoding="utf-8")
            data_dir.joinpath("round_001_acquisition_001.csv").write_text(
                "point_index,input.x,output.stages[1].Ma1,passed\n1,0.4,1.1,True\n",
                encoding="utf-8",
            )
            data_dir.joinpath("index.json").write_text(json.dumps({"rounds": [{
                "round_index": 1,
                "phase": "acquisition",
                "candidate_id": "cand_1",
                "evaluation_id": "eval_1",
                "data_file": "round_001_acquisition_001.csv",
                "result_count": 1,
                "successful_result_count": 1,
                "failed_result_count": 0,
                "feasible_result_count": 1,
            }]}), encoding="utf-8")
            history_dir = workspace / "agents" / "acquisition" / "history"
            history_dir.mkdir(parents=True)
            history_dir.joinpath("round_001_acquisition_001.json").write_text(json.dumps({
                "candidate_id": "cand_1",
                "reason": "current",
                "data": {"x": 1},
            }), encoding="utf-8")
            history_dir.joinpath("round_002_acquisition_001.json").write_text(json.dumps({
                "candidate_id": "cand_stale",
                "reason": "stale",
                "data": {"x": 2},
            }), encoding="utf-8")

            store = TaskStore(tmp_path, 100_000, 100)
            progress = store.progress(run_id)
            result = store.final_result(run_id)
            proposals = store.proposals(run_id)
            self.assertEqual(progress["progress_percent"], 100)
            self.assertEqual(progress["cumulative"], {
                "evaluation_point_count": 1,
                "successful_count": 1,
                "failed_count": 0,
                "feasible_count": 1,
            })
            self.assertEqual(result["recommended_solution"]["candidate_id"], "cand_1")
            self.assertEqual(result["recommended_solution"]["constraints"][0]["status"], "passed")
            self.assertTrue(result["result_accepted"])
            self.assertEqual(proposals["total"], 1)
            self.assertEqual(proposals["items"][0]["candidate_id"], "cand_1")
            self.assertEqual(progress["counts"]["proposal_count"], 1)

            input_dir.joinpath("input.md").write_text("导叶出口马赫数不超过1.5", encoding="utf-8")
            workspace.joinpath("task.json").write_text(json.dumps({
                "task_id": "algorithm_1",
                "thnl_task": {
                    "candidate_parameters": [{"name": "x"}],
                    "objective": {"rules": [{
                        "metric": "Ma2",
                        "metric_raw_name": "导叶出口马赫数",
                        "upper": 1.5,
                        "lower": None,
                    }]},
                },
            }), encoding="utf-8")
            invalid_result = store.final_result(run_id)
            self.assertFalse(invalid_result["constraint_validation"]["passed"])
            self.assertEqual(invalid_result["constraint_validation"]["missing_expected"], ["Ma1"])
            self.assertEqual(
                invalid_result["constraint_validation"]["label_mismatches"],
                ["Ma2 被标记为导叶出口马赫数"],
            )
            self.assertIsNone(invalid_result["recommended_solution"])
            self.assertFalse(invalid_result["result_accepted"])

    def test_file_listing_categorizes_and_pins(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            tmp_path = Path(directory)
            store, run_id = self._make_store(tmp_path)
            workspace = store.workspace(run_id)
            (workspace / "result.json").write_text("{}", encoding="utf-8")
            (workspace / "task.json").write_text("{}", encoding="utf-8")
            (workspace / "project.json").write_text("{}", encoding="utf-8")
            (workspace / "run.log").write_text("log", encoding="utf-8")
            (workspace / "agents" / "surrogate" / "belief.md").write_text("belief", encoding="utf-8")
            data_dir = workspace / "agents" / "surrogate" / "data"
            data_dir.joinpath("round_001_acquisition_001.csv").write_text(
                "point_index,passed\n1,True\n",
                encoding="utf-8",
            )
            data_dir.joinpath("index.json").write_text(json.dumps({"rounds": [{
                "round_index": 1,
                "phase": "acquisition",
                "candidate_id": "cand_1",
                "evaluation_id": "eval_1",
                "data_file": "round_001_acquisition_001.csv",
                "result_count": 1,
                "successful_result_count": 1,
                "failed_result_count": 0,
                "feasible_result_count": 1,
            }]}), encoding="utf-8")
            pi_dir = workspace / "pi" / "sessions"
            pi_dir.mkdir(parents=True)
            pi_dir.joinpath("uuid-session.jsonl").write_text("{}\n", encoding="utf-8")

            files = store.list_workspace_files(run_id)
            by_path = {item["path"]: item for item in files}
            self.assertEqual(by_path["result.json"]["category"], "最终设计成果")
            self.assertTrue(by_path["result.json"]["pinned"])
            self.assertTrue(by_path["task.json"]["pinned"])
            self.assertEqual(
                by_path["agents/surrogate/data/round_001_acquisition_001.csv"]["category"],
                "最终设计成果",
            )
            self.assertTrue(by_path["agents/surrogate/data/round_001_acquisition_001.csv"]["pinned"])
            self.assertEqual(by_path["agents/surrogate/belief.md"]["category"], "迭代数据")
            self.assertTrue(by_path["pi/sessions/uuid-session.jsonl"]["collapsed"])

    def test_tool_catalog_and_read_restrictions(self) -> None:
        catalog = public_tool_catalog()
        self.assertIn("start_turbine_optimization", {tool["name"] for tool in catalog})
        self.assertTrue(next(tool for tool in catalog if tool["name"] == "search_knowledge")["enabled"])
        self.assertIn("get_document_content", {tool["name"] for tool in catalog})

        with tempfile.TemporaryDirectory() as directory:
            tmp_path = Path(directory)
            store, run_id = self._make_store(tmp_path)
            workspace = store.workspace(run_id)
            (workspace / "result.json").write_text("{}", encoding="utf-8")
            agents_dir = workspace / "agents" / "surrogate"
            agents_dir.mkdir(parents=True, exist_ok=True)
            agents_dir.joinpath("belief.md").write_text("belief", encoding="utf-8")
            pi_dir = workspace / "pi" / "sessions"
            pi_dir.mkdir(parents=True)
            pi_dir.joinpath("session.jsonl").write_text("{}\n", encoding="utf-8")
            (workspace / "project.json").write_text("{}", encoding="utf-8")

            executor = ToolExecutor(store, None, None)
            self.assertEqual(executor.read_design_artifact(run_id, "result.json")["type"], "json")
            with self.assertRaises(PermissionError):
                executor.read_design_artifact(run_id, "pi/sessions/session.jsonl")
            with self.assertRaises(PermissionError):
                executor.read_design_artifact(run_id, "project.json")


if __name__ == "__main__":
    unittest.main()
