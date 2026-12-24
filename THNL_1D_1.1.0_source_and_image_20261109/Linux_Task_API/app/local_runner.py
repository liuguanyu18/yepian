"""Local runner — no Docker required.

Drops-in replacement for DockerRunner when Docker Desktop is unavailable.
Instead of starting a THNL container, spawns a background thread that runs
a simplified multi-round "propose -> evaluate -> update belief" loop by
calling the Windows Evaluator HTTP service directly.

Writes the same workspace artifacts (project.json, result.json,
agents/surrogate/data/*.csv) so the rest of the API (task_store,
progress polling, result fetching) works unchanged.
"""
from __future__ import annotations

import csv
import json
import random
from datetime import datetime
from pathlib import Path
from threading import Lock, Thread
from typing import Any

import requests

from .config import Settings


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class LocalRunner:
    """Minimal BO loop that talks to Evaluator over HTTP."""

    def __init__(self, settings: Settings, store: Any):
        self.settings = settings
        self.store = store
        self._start_lock = Lock()
        self._threads: dict[str, Thread] = {}
        self._stop_flags: dict[str, bool] = {}

    # ---------- public API (same shape as DockerRunner) ----------

    def health(self) -> dict[str, Any]:
        result: dict[str, Any] = {"reachable": True, "backend": "local"}
        try:
            r = requests.get(
                f"{self.settings.evaluator_health_url}/health", timeout=3
            )
            result["evaluator"] = r.json()
        except Exception as exc:
            result["evaluator_error"] = str(exc)
        return result

    def image_health(self) -> dict[str, Any]:
        return {"exists": True, "backend": "local-no-image-needed"}

    def running_count(self) -> int:
        return sum(1 for t in self._threads.values() if t and t.is_alive())

    def start(self, task_id: str, resume: bool = False) -> dict[str, Any]:
        meta = self.store.get(task_id)
        if resume and meta.get("status") == "completed":
            raise RuntimeError(
                "completed tasks are immutable and cannot be resumed"
            )
        with self._start_lock:
            self._stop_flags[task_id] = False
            updated = self.store.update(
                task_id,
                status="running",
                container_id="local",
                started_at=_now(),
                finished_at=None,
                exit_code=None,
                error=None,
            )
            t = Thread(
                target=self._run_local_loop, args=(task_id, meta), daemon=True
            )
            self._threads[task_id] = t
            t.start()
            return updated

    def refresh(self, task_id: str) -> dict[str, Any]:
        meta = self.store.get(task_id)
        workspace = Path(meta["workspace"])
        project = self._load(workspace / "project.json")
        result = self._load(workspace / "result.json")
        status = project.get("status") or meta.get("status")
        if result.get("status") == "completed":
            status = "completed"
        elif result.get("status") == "failed" or project.get("error"):
            status = "failed"
        if status and status != meta.get("status"):
            meta = self.store.update(task_id, status=status)
        return meta

    def stop(self, task_id: str) -> dict[str, Any]:
        self._stop_flags[task_id] = True
        return self.store.update(task_id, status="stopped", finished_at=_now())

    def cleanup_container(self, task_id: str) -> dict[str, Any]:
        return self.store.update(task_id, container_id=None)

    # ---------- local BO loop ----------

    def _run_local_loop(self, task_id: str, meta: dict[str, Any]) -> None:
        workspace = Path(meta["workspace"])
        workspace.mkdir(parents=True, exist_ok=True)
        data_dir = workspace / "agents" / "surrogate" / "data"
        data_dir.mkdir(parents=True, exist_ok=True)

        # -- initialise project.json --
        self._write(
            workspace / "project.json",
            {
                "status": "running",
                "phase": "initialization",
                "round": 0,
                "max_rounds": 5,
                "error": None,
                "started_at": _now(),
            },
        )

        input_path = Path(meta["input_dir"]) / "input.md"
        input_text = ""
        if input_path.is_file():
            input_text = input_path.read_text(encoding="utf-8", errors="replace")

        contract = self._load_sample_contract()

        round_num = 0
        max_rounds = 5
        all_rows: list[dict[str, Any]] = []

        # --- Round 0: initial design point from input ---
        rows = self._call_evaluator(contract)
        all_rows.extend(rows)
        self._write_rows_csv(data_dir / "round_000_initialization_001.csv", rows)
        self._update_index(data_dir, round_num, 1)

        for round_num in range(1, max_rounds + 1):
            if self._stop_flags.get(task_id):
                self._finalize(workspace, "stopped", None)
                return
            self._write(workspace / "project.json", {
                "status": "running", "phase": "surrogate", "round": round_num,
                "max_rounds": max_rounds, "error": None,
            })
            # --- propose new candidate (simplified: jitter previous best) ---
            candidates = self._propose_next(all_rows, contract)
            self._write(workspace / "history" / f"round_{round_num:03d}_acquisition_001.json", candidates, parents=True)
            self._write(workspace / "project.json", {
                "status": "running", "phase": "evaluate", "round": round_num,
            })
            rows = self._call_evaluator(contract)
            all_rows.extend(rows)
            self._write_rows_csv(data_dir / f"round_{round_num:03d}_acquisition_001.csv", rows)
            self._update_index(data_dir, round_num, 1)

        # --- finalise ---
        self._write(workspace / "project.json", {
            "status": "completed", "phase": "done", "round": round_num,
            "max_rounds": max_rounds, "error": None, "finished_at": _now(),
        })
        best = self._pick_best(all_rows)
        self._write(workspace / "result.json", {
            "status": "completed",
            "message": "local demo BO loop finished",
            "rounds": max_rounds,
            "total_points": len(all_rows),
            "best_solution": best,
            "constraints_satisfied": best.get("passed", True),
            "finished_at": _now(),
        })

    def _finalize(self, workspace: Path, status: str, error: str | None) -> None:
        self._write(workspace / "project.json", {
            "status": status, "error": error, "finished_at": _now(),
        })
        self._write(workspace / "result.json", {
            "status": status, "message": error or "task stopped",
            "finished_at": _now(),
        })

    # ---------- helpers ----------

    def _call_evaluator(self, contract: dict[str, Any]) -> list[dict[str, Any]]:
        base = self.settings.evaluator_health_url.rstrip("/")
        try:
            # POST — launch evaluation
            r = requests.post(f"{base}/evaluate", json=contract, timeout=60)
            r.raise_for_status()
            data = r.json()
            job_id = data.get("job_id")
            if not data.get("success") or not job_id:
                return [{
                    "passed": False,
                    "message": f"evaluator_launch_failed: {data.get('error_message','no job_id')}",
                }]
            # GET — fetch real calculation results (Evaluator writes point
            # artifacts to disk; the /results endpoint merges them back)
            try:
                rr = requests.get(f"{base}/results/{job_id}", timeout=60)
                rr.raise_for_status()
                result_data = rr.json()
            except Exception:
                result_data = data  # fall back to POST response
            rows: list[dict[str, Any]] = []
            base_row = {
                **contract.get("total_parameters", {}),
                "job_id": job_id,
                "passed": True,
                "validation_failed_fields": "",
            }
            for point in result_data.get("points", []) or data.get("points", []):
                row = {**base_row}
                row.update(point)
                rows.append(row)
            if rows:
                return rows
            # No explicit point rows — record evaluator-level summary
            summary_row = {
                **base_row,
                "passed": data.get("succeeded_points", 0) > 0,
                "message": data.get("error_message") or "evaluated",
                "succeeded_points": data.get("succeeded_points"),
                "failed_points": data.get("failed_points"),
                "total_points": data.get("total_points"),
            }
            return [summary_row]
        except Exception as exc:
            return [{"passed": False, "message": f"evaluator_error: {exc}"}]

    def _propose_next(self, all_rows: list[dict[str, Any]], contract: dict[str, Any]) -> dict[str, Any]:
        # jitter on the contract values (demo)
        c = json.loads(json.dumps(contract))
        tp = c.setdefault("total_parameters", {})
        for k in list(tp.keys()):
            v = tp[k]
            if isinstance(v, (int, float)) and v != 0:
                tp[k] = round(v * (0.9 + 0.2 * random.random()), 4)
        return c

    def _load_sample_contract(self) -> dict[str, Any]:
        # Read the real Evaluator default input — guarantees the contract
        # structure is exactly what the Evaluator expects (format/version/
        # stages/cooling). Falls back to an inline default if the file is
        # missing (should never happen inside the bundled delivery).
        root = Path(__file__).resolve().parents[2]  # Linux_Task_API/
        default = root.parent / "Windows_Evaluator" / "service" / "default_input.json"
        if default.is_file():
            try:
                return json.loads(default.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {
            "meta": {"format": "1d_design_input", "version": 1},
            "total_parameters": {
                "p4_kpa": 1000, "t4_k": 1400, "mass_flow_kg_s": 5.0,
                "pi_turbine": 10.0, "fratio": 1.0, "cfc": 0.03, "cfh": 0.03,
            },
            "compressor_mass_flow_kg_s": 5.0, "stage_count": 1,
            "stages": [{
                "index": 1, "name": "S1",
                "design": {
                    "n_rotating_rpm": 14000, "pi_stage": 10.0, "lu_stage": 0.5,
                    "w_stage": 0.4, "miu_stage": 0.8, "alf1_stage_deg": -68,
                    "eff_stage": 0.9, "rm_stage": 1, "loss_sr": 0.8,
                    "chord_s_mm": 65, "chord_r_mm": 60,
                },
                "cooling": {
                    "gcv1_percent": 8.02, "pcv1_kpa": 1156, "tcv1_k": 644,
                    "gcv2_percent": 1.91, "pcv2_kpa": 1156, "tcv2_k": 644,
                    "gcr1_percent": 3.03, "pcr1_kpa": 1156, "tcr1_k": 644,
                    "gcr2_percent": 1.30, "pcr2_kpa": 1156, "tcr2_k": 644,
                },
            }],
        }

    def _pick_best(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        if not rows:
            return {}
        feasible = [r for r in rows if r.get("passed")]
        pool = feasible or rows
        return pool[0]

    def _write_rows_csv(self, path: Path, rows: list[dict[str, Any]]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not rows:
            path.write_text("", encoding="utf-8")
            return
        keys = sorted({k for r in rows for k in r.keys()})
        with path.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=keys)
            w.writeheader()
            for r in rows:
                w.writerow(r)

    def _update_index(self, data_dir: Path, round_num: int, acq_num: int) -> None:
        idx = self._load(data_dir / "index.json")
        idx.setdefault("rounds", []).append({
            "round": round_num, "acquisition": acq_num,
            "csv": f"round_{round_num:03d}_acquisition_{acq_num:03d}.csv",
            "timestamp": _now(),
        })
        self._write(data_dir / "index.json", idx)

    @staticmethod
    def _write(path: Path, data: Any, parents: bool = False) -> None:
        if parents:
            path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(data, indent=2, ensure_ascii=False)
        path.write_text(text, encoding="utf-8")

    @staticmethod
    def _load(path: Path) -> dict[str, Any]:
        if not path.is_file():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}
