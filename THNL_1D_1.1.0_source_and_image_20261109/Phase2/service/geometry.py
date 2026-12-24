from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any

REFERENCE_CHORD_S_MM = 43.0
REFERENCE_ALF1_DEG = -75.0
REFERENCE_NOMINAL_BETA2E_DEG = 15.0
EXPECTED_BLADE_IDS = [0, 1, 2]


class GeometryInputError(ValueError):
    pass


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _number(design: dict[str, Any], key: str) -> float:
    value = design.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise GeometryInputError(f"stage 1 design.{key} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise GeometryInputError(f"stage 1 design.{key} must be finite")
    return number


def read_design_parameters(one_input_path: Path) -> dict[str, float]:
    try:
        payload = json.loads(one_input_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise GeometryInputError(f"invalid OneDesign JSON input: {exc}") from exc
    stages = payload.get("stages")
    if payload.get("stage_count") != 1 or not isinstance(stages, list) or len(stages) != 1:
        raise GeometryInputError("template geometry supports exactly one turbine stage")
    design = stages[0].get("design") if isinstance(stages[0], dict) else None
    if not isinstance(design, dict):
        raise GeometryInputError("stage 1 design object is missing")

    chord_s_mm = _number(design, "chord_s_mm")
    alf1_deg = _number(design, "alf1_stage_deg")
    if chord_s_mm <= 0:
        raise GeometryInputError("stage 1 design.chord_s_mm must be greater than zero")
    if not 0 < abs(alf1_deg) < 90:
        raise GeometryInputError("stage 1 design.alf1_stage_deg must satisfy 0 < abs(angle) < 90")
    return {"chord_s_mm": chord_s_mm, "alf1_stage_deg": alf1_deg}


def _blade_blocks(text: str) -> tuple[list[dict[str, Any]], list[str]]:
    matches = list(re.finditer(r"(?m)^bladeNo[ \t]+(\d+)[ \t]*\r?$", text))
    blade_ids = [int(match.group(1)) for match in matches]
    if blade_ids != EXPECTED_BLADE_IDS:
        raise GeometryInputError(f"template CCTX must contain ordered bladeNo 0, 1, 2; found {blade_ids}")
    blocks: list[dict[str, Any]] = []
    parts: list[str] = [text[: matches[0].start()]]
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        block = text[match.start() : end]
        blocks.append({"blade_no": blade_ids[index], "text": block})
        parts.append(block)
    return blocks, parts


def _scalar(block: str, key: str) -> float:
    pattern = rf"(?m)^[ \t]*{re.escape(key)}[ \t]*=[ \t]*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)[ \t]*\r?$"
    match = re.search(pattern, block)
    if not match:
        raise GeometryInputError(f"CCTX scalar {key} is missing")
    return float(match.group(1))


def _replace_scalar(block: str, key: str, value: float) -> str:
    if not math.isfinite(value):
        raise GeometryInputError(f"mapped CCTX scalar {key} is not finite")
    pattern = rf"(?m)^([ \t]*{re.escape(key)}[ \t]*=[ \t]*)([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)([ \t]*\r?)$"
    replaced, count = re.subn(pattern, lambda match: f"{match.group(1)}{value:.17g}{match.group(3)}", block, count=1)
    if count != 1:
        raise GeometryInputError(f"CCTX scalar {key} is missing")
    return replaced


def _manifest_base(mode: str, one_input_path: Path, source_cctx_path: Path) -> dict[str, Any]:
    return {
        "mapping_version": 1,
        "geometry_mode": mode,
        "input_sha256": {
            "one_input": file_sha256(one_input_path),
            "source_cctx": file_sha256(source_cctx_path),
        },
        "assumptions": [
            "This is a limited template parameterization, not a complete 1D-to-3D automatic design.",
            "Radius, blade height, blade count, thickness, Bezier control points, stacking offsets and MERCOO remain at template values.",
            "S2 and S1 reference operating conditions are not linked to OneDesign in this version.",
            "Rotational speed does not change geometry in this version.",
        ],
    }


def prepare_geometry(
    *,
    mode: str,
    one_input_path: Path,
    source_cctx_path: Path,
    output_cctx_path: Path,
    manifest_path: Path,
    source_point: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if mode not in {"reference", "template"}:
        raise GeometryInputError(f"unsupported geometry mode: {mode}")
    manifest = _manifest_base(mode, one_input_path, source_cctx_path)
    if source_point is not None:
        manifest["source_point"] = source_point
    output_cctx_path.parent.mkdir(parents=True, exist_ok=True)

    if mode == "reference":
        output_cctx_path.write_bytes(source_cctx_path.read_bytes())
        manifest["preserved_scalars"] = ["chordLength", "chordAxial", "beta2E"]
    else:
        design = read_design_parameters(one_input_path)
        chord_s_mm = design["chord_s_mm"]
        alf1_deg = design["alf1_stage_deg"]
        scale = chord_s_mm / REFERENCE_CHORD_S_MM
        nominal_beta2e = 90.0 - abs(alf1_deg)
        beta_shift = nominal_beta2e - REFERENCE_NOMINAL_BETA2E_DEG
        reference_identity = chord_s_mm == REFERENCE_CHORD_S_MM and alf1_deg == REFERENCE_ALF1_DEG
        source_bytes = source_cctx_path.read_bytes()
        try:
            source_text = source_bytes.decode("utf-8-sig")
        except UnicodeError as exc:
            raise GeometryInputError(f"template CCTX is not UTF-8 text: {exc}") from exc
        blocks, _ = _blade_blocks(source_text)
        middle_beta = _scalar(blocks[1]["text"], "beta2E")

        blade_mappings: list[dict[str, Any]] = []
        output_blocks: list[str] = []
        for blade in blocks:
            block = blade["text"]
            before = {key: _scalar(block, key) for key in ("chordLength", "chordAxial", "beta2E")}
            after = {
                "chordLength": before["chordLength"] * scale,
                "chordAxial": before["chordAxial"] * scale,
                "beta2E": before["beta2E"] + beta_shift,
            }
            if after["chordLength"] <= 0 or after["chordAxial"] <= 0:
                raise GeometryInputError(f"bladeNo {blade['blade_no']} mapped chord must be greater than zero")
            if not 0 < after["beta2E"] < 90:
                raise GeometryInputError(f"bladeNo {blade['blade_no']} mapped beta2E must satisfy 0 < angle < 90")
            blade_mappings.append({"blade_no": blade["blade_no"], "before": before, "after": after})
            if not reference_identity:
                for key in ("chordLength", "chordAxial", "beta2E"):
                    block = _replace_scalar(block, key, after[key])
            output_blocks.append(block)

        if reference_identity:
            output_cctx_path.write_bytes(source_bytes)
        else:
            first = re.search(r"(?m)^bladeNo[ \t]+0[ \t]*\r?$", source_text)
            if first is None:
                raise GeometryInputError("template CCTX has no bladeNo 0")
            output_text = source_text[: first.start()] + "".join(output_blocks)
            output_cctx_path.write_text(output_text, encoding="utf-8", newline="\n")

        manifest.update(
            {
                "source_design": design,
                "reference": {
                    "chord_s_mm": REFERENCE_CHORD_S_MM,
                    "alf1_stage_deg": REFERENCE_ALF1_DEG,
                    "nominal_beta2e_deg": REFERENCE_NOMINAL_BETA2E_DEG,
                    "middle_beta2e_deg": middle_beta,
                    "middle_calibration_deg": middle_beta - REFERENCE_NOMINAL_BETA2E_DEG,
                },
                "mapping": {
                    "chord_scale": scale,
                    "nominal_middle_beta2e_deg": nominal_beta2e,
                    "actual_middle_beta2e_deg": blade_mappings[1]["after"]["beta2E"],
                    "beta_shift_deg": beta_shift,
                    "spanwise_beta_offsets_preserved": True,
                },
                "reference_identity": reference_identity,
                "changed_scalars": [] if reference_identity else ["chordLength", "chordAxial", "beta2E"],
                "blades": blade_mappings,
            }
        )

    manifest["output_cctx_sha256"] = file_sha256(output_cctx_path)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest
