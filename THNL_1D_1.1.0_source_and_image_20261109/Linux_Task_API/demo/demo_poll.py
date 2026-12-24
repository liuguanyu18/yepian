from __future__ import annotations

import argparse
import json
import time

import requests


FIXED_VALUES = """设计对象：高压涡轮
涡轮级数：1级
涡轮膨胀比：1.8
进口总压：1080Kpa
总温：1913.64K
进口流量：1080.28kg/s"""

SECONDARY_PARAMETERS = """转速、膨胀比、效率（0.9）、SR_Loss（0.75）、Gcv1(%)、Pcv1、Tcv1、Gcv2、Pcv2、Tcv2、Gcr1(%)、Pcr1、Tcr1、Gcr2、Pcr2、Tcr2"""

INTELLIGENT_PARAMETERS = """反力度（0.3-0.55）、速度比（0.6-0.85）、ALF1（-60--80）、Rm1/Rm2（0.98-1.02）、载荷系数（0.5-2）、导叶弦长、动叶弦长"""

CONDITIONS = """① 导叶、动叶高度H不能低于10mm
② AN^2值不能超过37*10^6
③ 涡轮导叶出口气流角度Ma1不大约1.5
④ 涡轮导叶高度/涡轮导叶弦长范围在1-3
⑤ 涡轮动叶出口气流角Alf2范围（-10-10）"""

TERMINAL = {"completed", "failed", "stopped"}


def input_text() -> str:
    return "\n".join(
        [
            "指定的固定值：",
            FIXED_VALUES,
            "",
            "次优的待推荐参数：",
            SECONDARY_PARAMETERS,
            "",
            "待智能推荐的参数：",
            INTELLIGENT_PARAMETERS,
            "",
            "判定条件：",
            CONDITIONS,
        ]
    )


def get_json(url: str) -> dict:
    response = requests.get(url, timeout=30)
    response.raise_for_status()
    return response.json()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8090")
    parser.add_argument("--interval", type=float, default=2.0)
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    response = requests.post(
        f"{base}/api/v1/tasks",
        json={"input_text": input_text()},
        timeout=30,
    )
    response.raise_for_status()
    run_id = response.json()["run_id"]
    print("run_id:", run_id)

    versions: dict[str, str | None] = {}
    while True:
        progress = get_json(f"{base}/api/v1/tasks/{run_id}/progress")
        print(json.dumps(progress, ensure_ascii=False, indent=2))
        current = progress.get("resource_versions") or {}

        if current.get("proposals") != versions.get("proposals"):
            print(json.dumps(get_json(f"{base}/api/v1/tasks/{run_id}/proposals"), ensure_ascii=False, indent=2))
        if current.get("evaluations") != versions.get("evaluations"):
            print(json.dumps(get_json(f"{base}/api/v1/tasks/{run_id}/candidate-points"), ensure_ascii=False, indent=2))
            print(json.dumps(get_json(f"{base}/api/v1/tasks/{run_id}/evaluations"), ensure_ascii=False, indent=2))
        if current.get("belief") != versions.get("belief"):
            print(json.dumps(get_json(f"{base}/api/v1/tasks/{run_id}/belief"), ensure_ascii=False, indent=2))
        if current.get("result") != versions.get("result") and progress.get("result_ready"):
            print(json.dumps(get_json(f"{base}/api/v1/tasks/{run_id}/result"), ensure_ascii=False, indent=2))

        versions = dict(current)
        if progress.get("status") in TERMINAL:
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
