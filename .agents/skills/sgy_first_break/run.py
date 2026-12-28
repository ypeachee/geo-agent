# -*- coding: utf-8 -*-
"""SEG-Y 初至拾取闭环（read_sgy → pick_sgy → verify_sgy → [repick_sgy_consensus → verify_sgy] → plot_sgy）。
输出一行 JSON（结果汇总），并把 out/sgy_picks*.json、out/sgy_gather.png 写入项目 out/。
用法: python run.py --sgy data/LG2D-871303-shot.sgy [--shot_id 58]
"""
import argparse, json, os, sys
from pathlib import Path

HERE = Path(__file__).resolve()
ROOT = HERE.parents[3]  # .agents/skills/sgy_first_break/run.py -> geo-agent
sys.path.insert(0, str(ROOT))
import tools  # noqa: E402

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sgy", required=True, help="SEG-Y 文件路径（相对项目根或绝对）")
    ap.add_argument("--shot_id", type=int, default=None, help="炮号，默认第一炮")
    a = ap.parse_args()
    os.chdir(ROOT)
    meta = tools.read_sgy(a.sgy)
    shot = a.shot_id
    pick = tools.pick_sgy(a.sgy, shot_id=shot, out_file="out/sgy_picks.json")
    shot = pick["shot_id"]
    v1 = tools.verify_sgy(a.sgy, shot_id=shot, picks_file="out/sgy_picks.json")
    repick = None
    v2 = None
    if not v1.get("ok"):
        repick = tools.repick_sgy_consensus(a.sgy, shot_id=shot, out_file="out/sgy_picks_consensus.json")
        v2 = tools.verify_sgy(a.sgy, shot_id=shot, picks_file="out/sgy_picks_consensus.json")
    final_verify = v2 if v2 is not None else v1
    final_picks = "out/sgy_picks_consensus.json" if repick else "out/sgy_picks.json"
    plot = tools.plot_sgy(a.sgy, shot_id=shot, picks_file=final_picks, out_png="out/sgy_gather.png")
    out = {
        "sgy": meta.get("path"), "shot_id": shot,
        "data": {"n_traces_total": meta.get("n_traces"), "n_shots": meta.get("n_shots"),
                 "traces_per_shot": (meta.get("traces_per_shot") or [None])[0],
                 "sample_interval_ms": meta.get("sample_interval_ms"),
                 "record_length_s": meta.get("record_length_s"),
                 "offset_range_m": meta.get("offset_range_m"),
                 "header_warnings": meta.get("warnings")},
        "pick": {"n_traces": pick.get("n_traces"), "pick_summary_s": pick.get("pick_summary_s"),
                 "snr_median": pick.get("snr_median"), "n_weak_traces": pick.get("n_weak_traces")},
        "verify_initial": {k: v1.get(k) for k in ("ok", "agree_ratio", "n_deviation", "n_low_snr", "median_abs_dev_ms",
                                                   "max_abs_dev_ms", "median_snr", "moveout_ok", "wings", "worst_traces", "warnings")},
        "repick": ({"n_repaired": repick.get("n_repaired"), "pick_summary_s": repick.get("pick_summary_s")} if repick else None),
        "verify_final": {k: final_verify.get(k) for k in ("ok", "agree_ratio", "n_deviation", "n_low_snr", "median_abs_dev_ms",
                                                           "max_abs_dev_ms", "median_snr", "moveout_ok", "wings", "worst_traces", "warnings")},
        "final_picks_file": final_picks, "plot_png": plot.get("png"),
        "verdict": "通过" if final_verify.get("ok") else "未通过，建议人工复核",
    }
    print(json.dumps(out, ensure_ascii=False))

if __name__ == "__main__":
    main()
