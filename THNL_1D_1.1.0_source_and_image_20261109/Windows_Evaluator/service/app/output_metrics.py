from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class OutputMetricSpec:
    """描述 EXE 原始结果字段如何转换为服务的标准字段。"""

    target_name: str
    scale: float = 1.0


# 左侧是 result.json 中“各级结果”的原始键名，右侧是 CSV 使用的标准键名。
# 没有列在这里的纯英文字段会保持原名。
OUTPUT_METRIC_SPECS: dict[str, OutputMetricSpec] = {
    "压比": OutputMetricSpec("Pi_Stage"),
    "功率(kW)": OutputMetricSpec("Power"),
    "AN2(X1e6)": OutputMetricSpec("AN2"),
    "流量系数": OutputMetricSpec("Coef_Mass"),
    "导叶总损失": OutputMetricSpec("Coef_Eloss_S"),
    "动叶总损失": OutputMetricSpec("Coef_Eloss_R"),
    "导叶中径(mm)": OutputMetricSpec("Stator_R"),
    "动叶中径(mm)": OutputMetricSpec("Rotor_R"),
    "导叶高度(mm)": OutputMetricSpec("Height_1"),
    "动叶高度(mm)": OutputMetricSpec("Height_2"),
    "AreaS(mm^2)": OutputMetricSpec("AreaS"),
    "AreaR(mm^2)": OutputMetricSpec("AreaR"),
    "G1(kg/s)": OutputMetricSpec("G1"),
    "Pt1(kPa)": OutputMetricSpec("Pt1"),
    "Tt1(K)": OutputMetricSpec("Tt1"),
    "Ma1": OutputMetricSpec("Ma1"),
    "MaW1": OutputMetricSpec("MaW1"),
    "G2(kg/s)": OutputMetricSpec("G2"),
    "Pt2(kPa)": OutputMetricSpec("Pt2"),
    "Tt2(K)": OutputMetricSpec("Tt2"),
    "Ma2": OutputMetricSpec("Ma2"),
    "MaW2": OutputMetricSpec("MaW2"),
    "P_2(kPa)": OutputMetricSpec("P_2"),
    "Alf2(轴向°)": OutputMetricSpec("Alf2_deg"),
    "Alf1(轴向°)": OutputMetricSpec("Alf1_deg"),
    "Bet1(轴向°)": OutputMetricSpec("Bet1_deg"),
    "Bet2(轴向°)": OutputMetricSpec("Bet2_deg"),
    "Rrh(mm)": OutputMetricSpec("Rrh"),
    "Rrs(mm)": OutputMetricSpec("Rrs"),
    "Rsh(mm)": OutputMetricSpec("Rsh"),
    "Rss(mm)": OutputMetricSpec("Rss"),
    "Tt_Throat(K)": OutputMetricSpec("Tt_Throat"),
    "Tw1(K)": OutputMetricSpec("Tw1"),
    "Tw2(K)": OutputMetricSpec("Tw2"),
    "转速(r/min)": OutputMetricSpec("N_Rotating"),
}


def map_output_metric(source_name: str, value: Any) -> tuple[str, Any]:
    """返回标准字段名和值；未配置的字段保持不变。

    映射项将来如需缩放数值，可以设置 scale。bool 在 Python 中属于 int 的
    子类，但它不是合法计算结果，因此用精确类型判断避免缩放 True/False。
    """

    spec = OUTPUT_METRIC_SPECS.get(source_name)
    if spec is None:
        return source_name, value

    if spec.scale != 1.0 and type(value) in (int, float):
        value = value * spec.scale
    return spec.target_name, value
