from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from geometry import GeometryInputError, prepare_geometry, read_design_parameters

SERVICE_DIR = Path(__file__).resolve().parent
PHASE2_DIR = SERVICE_DIR.parent
PACKAGE_ROOT = PHASE2_DIR.parent
TOOLS_ROOT = Path(os.getenv("PHASE2_TOOLS_ROOT", str(PHASE2_DIR / "tools"))).resolve()
RUNS_ROOT = Path(os.getenv("PHASE2_RUNS_ROOT", str(PHASE2_DIR / "runs"))).resolve()
JOBS_DIR = RUNS_ROOT / "_jobs"
JOBS_DIR.mkdir(parents=True, exist_ok=True)

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
THERMAL_TIMEOUT = int(os.getenv("PHASE2_THERMAL_TIMEOUT", "7200"))
MAP_TIMEOUT = int(os.getenv("PHASE2_MAP_TIMEOUT", "14400"))
MAP_MESH_TIMEOUT = int(os.getenv("PHASE2_MAP_MESH_TIMEOUT", "900"))

TOOLS = {
    "OneDesign": TOOLS_ROOT / "OneDesign",
    "BladeShape": TOOLS_ROOT / "BladeShape",
    "ChainIO": TOOLS_ROOT / "ChainIO",
    "S2": TOOLS_ROOT / "S2",
    "S1": TOOLS_ROOT / "S1",
    "STAN5": TOOLS_ROOT / "STAN5",
    "CoolingThermal": TOOLS_ROOT / "CoolingThermal",
    "PlotResults": TOOLS_ROOT / "PlotResults",
    "MAP": TOOLS_ROOT / "MAP",
}

# 每个工具的关键资产探针：仅校验入口 EXE 会把"文件在但跑不起来"显示为健康
TOOL_ASSETS = {
    "OneDesign": ["assets/onedesign/1D_Design.exe", "examples/stator.dat"],
    "BladeShape": ["examples/blade.cctx"],
    "ChainIO": ["runtime"],
    "S2": ["assets/s2/mn68.exe"],
    "S1": ["assets/s1/MAPmains1-sa.exe"],
    "STAN5": ["assets/thermal/inputs/external/reference/model.npz"],
    "CoolingThermal": ["assets/thermal/reference/native_geometry.mat"],
    "PlotResults": ["assets/plot/viewer.js"],
    "MAP": [
        "map_runtime/CR15Toolkit.exe",
        "map_runtime/templates/map3d/solver/ILoveMAP.exe",
        "map_runtime/templates/map3d/hub.dat",
        "map_runtime/templates/map3d/shroud.dat",
        "map_runtime/programs/MAP3D/stage67/pregrid-V1.exe",
        "map_runtime/programs/MAP3D/stage67/McTbmsh.exe",
        "map_runtime/runtime/MPICH2/bin/mpiexec.exe",
    ],
}

DEFAULT_CCTX = TOOLS["BladeShape"] / "examples" / "blade.cctx"
DEFAULT_ONE_INPUT = TOOLS["OneDesign"] / "examples" / "stator.dat"
DEFAULT_SECTIONS = [
    {"radius_mm": 316.0, "section": "01"},
    {"radius_mm": 358.0, "section": "04"},
    {"radius_mm": 400.0, "section": "07"},
]

app = FastAPI(title="THNL Phase2 Analysis", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

_JOBS: dict[str, dict[str, Any]] = {}
_JOBS_LOCK = threading.Lock()
_RUN_LOCK = threading.Lock()
# MAP 是独立长任务支路，与 20 步主链分开限流，避免阻塞二阶段作业
_MAP_LOCK = threading.Lock()


class SectionSpec(BaseModel):
    radius_mm: float = Field(gt=0)
    section: str = Field(min_length=2, max_length=2)


class PointIdentity(BaseModel):
    round_index: int = Field(ge=0)
    candidate_id: str = Field(min_length=1, max_length=128)
    evaluation_id: str = Field(min_length=1, max_length=128)
    result_index: int = Field(ge=0)
    point_index: int = Field(ge=1)


class AnalysisRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    cctx_path: str | None = None
    one_input_path: str | None = None
    geometry_mode: Literal["reference", "template"] = "reference"
    source_point: PointIdentity | None = None
    sections: list[SectionSpec] | None = None
    s1_inlet_span: list[int] = Field(default_factory=lambda: [10, 50, 90])


class MapAnalysisRequest(BaseModel):
    """MAP 三维气动支路参数；叶型库位于包外，由 PHASE2_MAP_DATA_ROOTS 白名单约束。"""

    name: str | None = Field(default=None, max_length=120)
    data_dir: str = Field(min_length=1)
    sample_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    condition_path: str | None = None
    mesh_only: bool = False
    steps: str = Field(default="1000,2000", pattern=r"^\d+(,\d+)*$")
    pressures: str | None = Field(default=None, pattern=r"^\d+(\.\d+)?(,\d+(\.\d+)?)*$")
    historical: bool = False


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _save(job: dict[str, Any]) -> None:
    try:
        (JOBS_DIR / f"{job['job_id']}.json").write_text(
            json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception as exc:  # noqa: BLE001 - persistence must not stop the run
        job["persist_error"] = f"{type(exc).__name__}: {exc}"


def _resolve_input(value: str | None, default: Path, label: str) -> Path:
    path = Path(value).expanduser().resolve() if value else default.resolve()
    if not path.is_file():
        raise HTTPException(status_code=400, detail=f"{label} not found: {path}")
    if path != PACKAGE_ROOT and PACKAGE_ROOT not in path.parents:
        raise HTTPException(status_code=400, detail=f"{label} must be inside {PACKAGE_ROOT}")
    return path


def _tool_exe(tool: str) -> Path:
    return TOOLS[tool] / f"{tool}.exe"


def _run_step(job: dict[str, Any], name: str, tool: str, args: list[Any], timeout: int) -> None:
    exe = _tool_exe(tool)
    step = {
        "step_index": len(job["steps"]) + 1,
        "name": name,
        "status": "running",
        "started_at": _now(),
        "finished_at": None,
        "duration_s": None,
        "exit_code": None,
        "detail": "",
    }
    job["steps"].append(step)
    job["current_step"] = name
    _save(job)
    started = time.time()
    code = -1
    output = ""
    try:
        proc = subprocess.run(
            [str(exe), *[str(a) for a in args]],
            cwd=str(TOOLS[tool]),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
        code = proc.returncode
        output = (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired:
        output = f"timeout after {timeout}s"
    step["status"] = "succeeded" if code == 0 else "failed"
    step["exit_code"] = code
    step["duration_s"] = round(time.time() - started, 2)
    step["finished_at"] = _now()
    step["detail"] = output.strip()[-1200:]
    _save(job)
    if code != 0:
        raise RuntimeError(f"{name} failed (exit {code})")


def _record_skipped_step(job: dict[str, Any], name: str, detail: str) -> None:
    job["steps"].append(
        {
            "step_index": len(job["steps"]) + 1,
            "name": name,
            "status": "skipped",
            "started_at": _now(),
            "finished_at": _now(),
            "duration_s": 0.0,
            "exit_code": None,
            "detail": detail,
        }
    )
    _save(job)


def _run_geometry_step(job: dict[str, Any], run: Path) -> None:
    step = {
        "step_index": len(job["steps"]) + 1,
        "name": "cctx",
        "status": "running",
        "started_at": _now(),
        "finished_at": None,
        "duration_s": None,
        "exit_code": None,
        "detail": "",
    }
    job["steps"].append(step)
    job["current_step"] = "cctx"
    _save(job)
    started = time.time()
    request = job["request"]
    try:
        manifest = prepare_geometry(
            mode=request["geometry_mode"],
            one_input_path=Path(request["one_input_path"]),
            source_cctx_path=Path(request["source_cctx_path"]),
            output_cctx_path=Path(request["cctx_path"]),
            manifest_path=run / "geometry_mapping.json",
            source_point=job.get("source_point"),
        )
        step["status"] = "succeeded"
        step["exit_code"] = 0
        step["detail"] = (
            f"geometry_mode={request['geometry_mode']}; "
            f"output_cctx_sha256={manifest['output_cctx_sha256']}"
        )
        job["geometry_manifest"] = "geometry_mapping.json"
    except Exception as exc:  # noqa: BLE001 - recorded as a job step failure
        step["status"] = "failed"
        step["exit_code"] = 1
        step["detail"] = str(exc)
        step["duration_s"] = round(time.time() - started, 2)
        step["finished_at"] = _now()
        _save(job)
        raise RuntimeError(f"cctx failed: {exc}") from exc
    step["duration_s"] = round(time.time() - started, 2)
    step["finished_at"] = _now()
    _save(job)


def _execute(job: dict[str, Any]) -> None:
    with _RUN_LOCK:
        run = Path(job["run_dir"])
        run.mkdir(parents=True, exist_ok=True)
        request = job["request"]
        sections = request["sections"]
        job["status"] = "running"
        job["started_at"] = _now()
        job["current_step"] = None
        _save(job)
        try:
            _run_step(job, "one", "OneDesign", ["calculate", "--input", request["one_input_path"], "--out", run / "one"], 300)
            _run_geometry_step(job, run)
            _run_step(job, "shape", "BladeShape", ["export", "--input", request["cctx_path"], "--out", run / "shape"], 600)
            _run_step(job, "sections", "ChainIO", ["sections", "--input", run / "shape" / "blade.geomTurbo", "--out", run / "sections"], 600)
            _run_step(job, "s2", "S2", ["run", "--cood", run / "shape" / "blade.cood", "--geometry", run / "shape" / "blade.geomTurbo", "--out", run / "s2"], 900)

            h15_records: list[Path] = []
            stan_records: list[Path] = []
            for spec in sections:
                radius = int(spec["radius_mm"])
                section = spec["section"]
                s1_out = run / f"s1_{radius}"
                h15_out = run / f"h15_{radius}"
                _run_step(
                    job,
                    f"s1_{radius}",
                    "S1",
                    ["run", "--input", run / "sections" / f"section_{section}" / "iblade2D.dat", "--radius", str(radius), "--s2", run / "s2" / "result.json", "--out", s1_out],
                    900,
                )
                _run_step(job, f"h15_{radius}", "ChainIO", ["h15", "--input", s1_out / "result.json", "--out", h15_out], 300)
                h15_records.append(h15_out / "result.json")
                for side in ("p", "s"):
                    face_out = run / f"stan5_{radius}{side}"
                    _run_step(
                        job,
                        f"stan5_{radius}{side}",
                        "STAN5",
                        ["face", "--input", h15_out / "output" / f"H15_HPV_{radius}_1{side}.dat", "--out", face_out],
                        300,
                    )
                    stan_records.append(face_out / "result.json")

            _run_step(job, "boundary", "STAN5", ["boundary", "--out", run / "boundary", "--h15", *h15_records, "--stan-records", *stan_records], 600)

            thermal_ok = False
            if request["geometry_mode"] == "reference":
                _run_step(
                    job,
                    "thermal",
                    "CoolingThermal",
                    [
                        "run",
                        "--geometry",
                        run / "shape" / "blade.geomTurbo",
                        "--boundary",
                        run / "boundary" / "result.json",
                        "--out",
                        run / "thermal",
                    ],
                    THERMAL_TIMEOUT,
                )
                thermal_ok = True
                job["thermal_report"] = "thermal/outputs/official/report/thermal_analysis_report.html"
                _save(job)
            else:
                _record_skipped_step(
                    job,
                    "thermal",
                    "仅参考外形支持热求解；当前 geometry_mode=template，已跳过 CoolingThermal。",
                )

            plot_args: list[Any] = ["render", "--run", run, "--s1-inlet-span", *[str(x) for x in request["s1_inlet_span"]], "--out", run / "plots"]
            if thermal_ok:
                plot_args += ["--thermal", run / "thermal"]
            _run_step(job, "plots", "PlotResults", plot_args, 600)
            job["status"] = "succeeded"
            job["report"] = "plots/index.html"
        except Exception as exc:  # noqa: BLE001 - job boundary
            job["status"] = "failed"
            job["error"] = str(exc)
        finally:
            job["finished_at"] = _now()
            job["current_step"] = None
            _save(job)


def _map_library_roots() -> list[Path]:
    raw = os.getenv("PHASE2_MAP_DATA_ROOTS", "")
    return [Path(item.strip()).expanduser().resolve() for item in raw.split(os.pathsep) if item.strip()]


def _resolve_map_library(value: str) -> Path:
    """叶型库在包外，不能复用 _resolve_input 的包内限制，改用白名单根目录校验。"""
    path = Path(value).expanduser().resolve()
    roots = _map_library_roots()
    if not roots:
        raise HTTPException(
            status_code=400,
            detail="MAP 叶型库未配置：请设置 PHASE2_MAP_DATA_ROOTS 指向叶型库上级目录",
        )
    if not any(path == root or root in path.parents for root in roots):
        raise HTTPException(status_code=400, detail=f"data_dir 不在 PHASE2_MAP_DATA_ROOTS 允许范围内: {path}")
    if not path.is_dir():
        raise HTTPException(status_code=400, detail=f"data_dir 不存在: {path}")
    required = ["library_manifest.json", "samples", "baseline"]
    missing = [name for name in required if not (path / name).exists()]
    if missing:
        raise HTTPException(status_code=400, detail=f"叶型库缺少必要条目: {', '.join(missing)}")
    return path


def _execute_map(job: dict[str, Any]) -> None:
    with _MAP_LOCK:
        run = Path(job["run_dir"])
        run.mkdir(parents=True, exist_ok=True)
        request = job["request"]
        job["status"] = "running"
        job["started_at"] = _now()
        job["current_step"] = None
        _save(job)
        try:
            args: list[Any] = [
                "run",
                "--data-dir",
                request["data_dir"],
                "--sample-id",
                request["sample_id"],
                "--condition",
                request["condition_path"],
                "--out",
                run / "map",
            ]
            if request["mesh_only"]:
                args.append("--mesh")
            else:
                args += ["--steps", request["steps"]]
            if request["pressures"]:
                args += ["--pressures", request["pressures"]]
            if request["historical"]:
                args.append("--historical")
            timeout = MAP_MESH_TIMEOUT if request["mesh_only"] else MAP_TIMEOUT
            _run_step(job, "map", "MAP", args, timeout)
            summaries = sorted((run / "map").rglob("summary.json"))
            if summaries:
                job["summary"] = summaries[0].relative_to(run).as_posix()
            job["status"] = "succeeded"
        except Exception as exc:  # noqa: BLE001 - job boundary
            job["status"] = "failed"
            job["error"] = str(exc)
        finally:
            job["finished_at"] = _now()
            job["current_step"] = None
            _save(job)


def _load_jobs() -> None:
    for path in sorted(JOBS_DIR.glob("*.json")):
        try:
            job = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if job.get("status") in {"queued", "running"}:
            job["status"] = "failed"
            job["error"] = "phase2 service restarted while job was running"
            job["finished_at"] = _now()
            job["current_step"] = None
            _save(job)
        _JOBS[job["job_id"]] = job


_load_jobs()


def _get_job(job_id: str) -> dict[str, Any]:
    job = _JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"analysis not found: {job_id}")
    return job


def _safe_child(root: Path, relative: str) -> Path:
    target = (root / relative).resolve()
    if target != root and root not in target.parents:
        raise HTTPException(status_code=400, detail="path escapes analysis directory")
    return target


@app.get("/health")
def health() -> dict[str, Any]:
    running = [job_id for job_id, job in _JOBS.items() if job.get("status") == "running"]
    tools = {name: _tool_exe(name).is_file() for name in TOOLS}
    assets = {
        name: [rel for rel in TOOL_ASSETS.get(name, []) if not (TOOLS[name] / rel).exists()]
        for name in TOOLS
    }
    healthy = all(tools.values()) and not any(assets.values())
    return {
        "status": "ok" if healthy else "degraded",
        "tools": tools,
        "assets": assets,
        "map_library_configured": bool(_map_library_roots()),
        "running": running,
        "runs_root": str(RUNS_ROOT),
    }


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    page = SERVICE_DIR / "console.html"
    return page.read_text(encoding="utf-8") if page.is_file() else "<h1>Phase2 service</h1>"


@app.post("/api/v1/analyses", status_code=202)
def create_analysis(payload: AnalysisRequest) -> dict[str, Any]:
    cctx = _resolve_input(payload.cctx_path, DEFAULT_CCTX, "cctx_path")
    one_input = _resolve_input(payload.one_input_path, DEFAULT_ONE_INPUT, "one_input_path")
    if payload.geometry_mode == "template":
        try:
            read_design_parameters(one_input)
        except GeometryInputError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    sections = [item.model_dump() for item in payload.sections] if payload.sections else [dict(item) for item in DEFAULT_SECTIONS]
    job_id = time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6]
    run_dir = RUNS_ROOT / job_id
    inputs_dir = run_dir / "inputs"
    inputs_dir.mkdir(parents=True, exist_ok=False)
    one_snapshot = inputs_dir / "one_input.json"
    source_cctx_snapshot = inputs_dir / "source.cctx"
    active_cctx = inputs_dir / "blade.cctx"
    shutil.copyfile(one_input, one_snapshot)
    shutil.copyfile(cctx, source_cctx_snapshot)
    source_point = payload.source_point.model_dump() if payload.source_point else None
    job = {
        "job_id": job_id,
        "name": payload.name or job_id,
        "status": "queued",
        "created_at": _now(),
        "started_at": None,
        "finished_at": None,
        "current_step": None,
        "error": None,
        "report": None,
        "geometry_mode": payload.geometry_mode,
        "geometry_manifest": None,
        "source_point": source_point,
        "run_dir": str(run_dir),
        "source_inputs": {
            "cctx_path": str(cctx),
            "one_input_path": str(one_input),
        },
        "request": {
            "cctx_path": str(active_cctx),
            "source_cctx_path": str(source_cctx_snapshot),
            "one_input_path": str(one_snapshot),
            "geometry_mode": payload.geometry_mode,
            "sections": sections,
            "s1_inlet_span": payload.s1_inlet_span,
        },
        "steps": [],
    }
    with _JOBS_LOCK:
        _JOBS[job_id] = job
        _save(job)
    threading.Thread(target=_execute, args=(job,), daemon=True).start()
    return {"job_id": job_id, "status": job["status"], "geometry_mode": payload.geometry_mode}


@app.post("/api/v1/map-analyses", status_code=202)
def create_map_analysis(payload: MapAnalysisRequest) -> dict[str, Any]:
    library = _resolve_map_library(payload.data_dir)
    exe = _tool_exe("MAP")
    if not exe.is_file():
        raise HTTPException(status_code=503, detail=f"MAP 工具未嵌入: {exe}")
    condition = _resolve_input(
        payload.condition_path, TOOLS["MAP"] / "examples" / "map_condition.json", "condition_path"
    )
    job_id = time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6]
    run_dir = RUNS_ROOT / job_id
    inputs_dir = run_dir / "inputs"
    inputs_dir.mkdir(parents=True, exist_ok=False)
    condition_snapshot = inputs_dir / "map_condition.json"
    shutil.copyfile(condition, condition_snapshot)
    job = {
        "job_id": job_id,
        "name": payload.name or f"MAP {payload.sample_id}",
        "kind": "map",
        "status": "queued",
        "created_at": _now(),
        "started_at": None,
        "finished_at": None,
        "current_step": None,
        "error": None,
        "summary": None,
        "run_dir": str(run_dir),
        "source_inputs": {
            "data_dir": str(library),
            "condition_path": str(condition),
        },
        "request": {
            "data_dir": str(library),
            "sample_id": payload.sample_id,
            "condition_path": str(condition_snapshot),
            "mesh_only": payload.mesh_only,
            "steps": payload.steps,
            "pressures": payload.pressures,
            "historical": payload.historical,
        },
        "steps": [],
    }
    with _JOBS_LOCK:
        _JOBS[job_id] = job
        _save(job)
    threading.Thread(target=_execute_map, args=(job,), daemon=True).start()
    return {
        "job_id": job_id,
        "status": job["status"],
        "sample_id": payload.sample_id,
        "mesh_only": payload.mesh_only,
    }


@app.get("/api/v1/map-analyses")
def list_map_analyses() -> list[dict[str, Any]]:
    jobs = sorted(
        (item for item in _JOBS.values() if item.get("kind") == "map"),
        key=lambda item: item.get("created_at") or "",
        reverse=True,
    )
    return [
        {
            "job_id": job["job_id"],
            "name": job["name"],
            "status": job["status"],
            "created_at": job["created_at"],
            "finished_at": job.get("finished_at"),
            "summary": job.get("summary"),
            "error": job.get("error"),
            "sample_id": (job.get("request") or {}).get("sample_id"),
            "mesh_only": (job.get("request") or {}).get("mesh_only"),
        }
        for job in jobs
    ]


@app.get("/api/v1/map-analyses/{job_id}")
def get_map_analysis(job_id: str) -> dict[str, Any]:
    job = _get_job(job_id)
    if job.get("kind") != "map":
        raise HTTPException(status_code=404, detail=f"map analysis not found: {job_id}")
    return job


@app.get("/api/v1/analyses")
def list_analyses() -> list[dict[str, Any]]:
    jobs = sorted(
        (item for item in _JOBS.values() if item.get("kind") != "map"),
        key=lambda item: item.get("created_at") or "",
        reverse=True,
    )
    return [
        {
            "job_id": job["job_id"],
            "name": job["name"],
            "status": job["status"],
            "created_at": job["created_at"],
            "finished_at": job.get("finished_at"),
            "report": job.get("report"),
            "error": job.get("error"),
            "geometry_mode": job.get("geometry_mode", job.get("request", {}).get("geometry_mode", "reference")),
            "source_point": job.get("source_point"),
        }
        for job in jobs
    ]


@app.get("/api/v1/analyses/{job_id}")
def get_analysis(job_id: str) -> dict[str, Any]:
    return _get_job(job_id)


@app.get("/api/v1/analyses/{job_id}/files")
def list_files(job_id: str) -> list[dict[str, Any]]:
    job = _get_job(job_id)
    run = Path(job["run_dir"])
    if not run.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for path in sorted(run.rglob("*")):
        if path.is_file():
            items.append({"path": path.relative_to(run).as_posix(), "size": path.stat().st_size})
    return items


@app.get("/api/v1/analyses/{job_id}/file")
def get_file(job_id: str, path: str = Query(min_length=1)) -> FileResponse:
    job = _get_job(job_id)
    target = _safe_child(Path(job["run_dir"]), path)
    if not target.is_file():
        raise HTTPException(status_code=404, detail=f"file not found: {path}")
    return FileResponse(target, filename=target.name)


@app.get("/api/v1/analyses/{job_id}/report/{file_path:path}")
def get_report_file(job_id: str, file_path: str) -> FileResponse:
    job = _get_job(job_id)
    target = _safe_child(Path(job["run_dir"]), file_path)
    if not target.is_file():
        raise HTTPException(status_code=404, detail=f"file not found: {file_path}")
    return FileResponse(target)
