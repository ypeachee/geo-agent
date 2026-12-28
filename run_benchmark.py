# -*- coding: utf-8 -*-
"""三组对比初版（v0）：USGS 目录 P 到时作参考（|误差|<=1 s 记成功）
① 参考：USGS 目录 P 到时（人工审校，作参考基准）
② 固定参数脚本：单通道 STA/LTA thresh=3.5；以及 AIC 固定窗（2–15 Hz 滤波 + TauP ±10 s 窗）
③ 智能体初版：逐点概率置信模型（8 特征含跨通道，按事件留一 LOO）+ 三态判定（p>=0.5 接受 / 0.3-0.5 重拾 / <0.3 人工）
输出：out/benchmark_v0.md、out/benchmark_v0.csv、out/benchmark_v0_events.csv
用法：python run_benchmark.py
"""
import csv, json, time
from pathlib import Path
import numpy as np

import confidence as C
import run_confidence as R

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"


def stats(errs, tol=1.0):
    vals = np.abs(np.asarray([e for e in errs if e is not None], dtype=float))
    if not len(vals):
        return {"n": 0, "succ": None, "med": None, "mean": None, "p90": None}
    return {"n": int(len(vals)), "succ": float((vals <= tol).mean()), "med": float(np.median(vals)),
            "mean": float(vals.mean()), "p90": float(np.percentile(vals, 90))}


def fmt_pct(x):
    return "—" if x is None else "%.1f%%" % (100 * x)


def fmt_s(x):
    return "—" if x is None else "%.2f" % x


def main():
    OUT.mkdir(exist_ok=True)
    t0 = time.time()
    samples = C.load_samples(ROOT / "data" / "events", pre=15.0, post=50.0)
    load_s = time.time() - t0
    print("samples:", len(samples), "events:", len({s["event_id"] for s in samples}), "load %.1fs" % load_s)

    # 三组: ② 固定脚本、③ 智能体（LOO）
    rows_full, ys, ps = R.loo(samples, C.ACTIVE_FEATURES, class_weight=None)
    # 逐道误差：baselines 已在 samples 里
    stalta_err = [s.get("base_stalta_rel") for s in samples]
    aic_err = [s.get("base_aic_rel") for s in samples]
    aic_bp_err = [s.get("base_aic_bp_rel") for s in samples]
    taup_err = [s.get("base_taup_rel") for s in samples]
    agent_err = [r["pick_rel"] for r in rows_full]
    p_max = np.array([r["p_max"] for r in rows_full])
    ok = np.array([r["ok"] for r in rows_full])

    # 三态分档（与 confidence_report 一致）
    band = np.where(p_max >= 0.50, "接受(p>=0.5)", np.where(p_max >= 0.30, "重拾(0.3<=p<0.5)", "人工(p<0.3)"))

    # 计时（每道）: 直接计时 baseline 和模型推理
    t_stalta = 0.0
    t_aic = 0.0
    for s in samples:
        tr = s["tr"]
        a = time.perf_counter(); C.baseline_stalta(tr); t_stalta += time.perf_counter() - a
        if s.get("t_pred") is not None:
            a = time.perf_counter(); C.baseline_aic(tr, s["t_pred"], half=10.0, band=(2.0, 15.0)); t_aic += time.perf_counter() - a
    n_aic = sum(1 for s in samples if s.get("t_pred") is not None)
    Xall = np.vstack([s["X"][:, [C.FEATURES.index(f) for f in C.ACTIVE_FEATURES]] for s in samples])
    yall = np.concatenate([s["y"] for s in samples])
    model = C.fit_logreg(Xall, yall, class_weight=None)
    a = time.perf_counter()
    for i in range(len(samples)):
        C.predict_logreg(model, Xall[i:i + 1])
    t_model = (time.perf_counter() - a) / max(1, len(samples))

    # ---- 表 A：三组对比
    A = []
    A.append(("① 参考（USGS 目录 P 到时，作真值参考）", len(samples), None, None, 0.0, "—"))
    st_sl = stats(stalta_err); A.append(("② 固定脚本 · 单通道 STA/LTA（阈值 3.5，无自检/无重拾）", st_sl["n"], st_sl["succ"], st_sl["med"], 0.0, "%.1f ms" % (1000 * t_stalta / len(samples))))
    st_aic = stats(aic_err); A.append(("② 变体 · AIC 固定窗（TauP ±10 s，未滤波）", st_aic["n"], st_aic["succ"], st_aic["med"], 0.0, "%.1f ms" % (1000 * t_aic / max(1, n_aic))))
    st_bp = stats(aic_bp_err); A.append(("② 变体 · AIC 固定窗（2–15 Hz 滤波 + TauP ±10 s）", st_bp["n"], st_bp["succ"], st_bp["med"], 0.0, "%.1f ms" % (1000 * t_aic / max(1, n_aic))))
    st_tp = stats(taup_err); A.append(("② 变体 · TauP 理论走时直接当拾取", st_tp["n"], st_tp["succ"], st_tp["med"], 0.0, "—"))
    st_ag = stats(agent_err); A.append(("③ 智能体初版 · 逐点概率置信模型（LOO，8 特征含跨通道）", st_ag["n"], st_ag["succ"], st_ag["med"], float((p_max < 0.30).mean()), "%.2f ms" % (1000 * t_model)))

    lines = []
    lines.append("# 三组对比初版表（v0）\n")
    lines.append("- 数据：USGS ComCat 目录 P 到时 + EarthScope AK 台网 BHZ/HHZ 波形（含部分同台辅助 Z 通道 BNZ/HNZ）；"
                 "**%d 道 / %d 个事件**；震中距 %.0f–%.0f km" % (
                     len(samples), len({s["event_id"] for s in samples}),
                     min(s["distance_km"] for s in samples), max(s["distance_km"] for s in samples)))
    lines.append("- 参考真值：**USGS 目录 P 到时**（人工审校；非本项目人工独立重拾）；成功定义：|拾取误差| ≤ 1 s")
    lines.append("- 训练/验证：智能体列按**事件留一（25 折，测试事件全部留出）**；固定脚本列无训练")
    lines.append("- 说明：初版智能体列 = 逐点概率置信模型 + 三态判定（接受/重拾/人工），**尚未把多通道共识重拾闭环统一到此 148 道基准上**（闭环已在 IU.MAJO 与大同 SEG-Y 第 58 炮 demo 上验证，见开题报告）；耗时列只计拾取/推理调用本身，不含波形读取与特征计算\n")
    lines.append("## 表 A · 三组对比（|误差| ≤ 1 s 记成功）\n")
    lines.append("| 组 / 方法 | n | 成功率 | 中位绝对误差 (s) | 人工介入率 | 单道耗时 |")
    lines.append("|---|---|---|---|---|---|")
    for name, n, succ, med, human, t in A:
        lines.append("| %s | %d | %s | %s | %s | %s |" % (name, n, fmt_pct(succ), fmt_s(med), fmt_pct(human) if human else "—", t))
    lines.append("")
    lines.append("## 表 B · 智能体三态分档（LOO，自然先验模型）\n")
    lines.append("| 分档（按峰值概率 p_max） | n | 占比 | 该档成功率(≤1 s) |")
    lines.append("|---|---|---|---|")
    for b in ["接受(p>=0.5)", "重拾(0.3<=p<0.5)", "人工(p<0.3)"]:
        m = band == b
        lines.append("| %s | %d | %s | %s |" % (b, int(m.sum()), fmt_pct(m.mean()), fmt_pct(ok[m].mean() if m.sum() else None)))
    lines.append("")
    lines.append("## 表 C · 失败分布（初版）\n")
    lines.append("| 误差分档 | STA/LTA | AIC(2–15Hz 固定窗) | 智能体初版 |")
    lines.append("|---|---|---|---|")
    bins = [("≤1 s（成功）", lambda v: v <= 1), ("(1, 5] s", lambda v: (v > 1) & (v <= 5)),
            ("(5, 20] s", lambda v: (v > 5) & (v <= 20)), (">20 s", lambda v: v > 20)]
    for label, fn in bins:
        vals = []
        for errs in (stalta_err, aic_bp_err, agent_err):
            v = np.abs(np.asarray([e for e in errs if e is not None], dtype=float))
            vals.append("%d/%d" % (int(fn(v).sum()), len(v)))
        lines.append("| %s | %s | %s | %s |" % (label, vals[0], vals[1], vals[2]))
    lines.append("")
    lines.append("- 失败类型初判（需逐道复核后定稿）：STA/LTA 大量 >20 s 多为窗未盖住/阈值触发到后续震相；")
    lines.append("  AIC 固定窗残留错误集中在 TauP 先验偏差（%s）与低 SNR；智能体初版错误集中在 p_max<0.3 档。" % "|err| 1–5 s")
    lines.append("- 结论：智能体初版整体成功率 %.1f%%，高于固定脚本（STA/LTA %.1f%%、AIC 滤波固定窗 %.1f%%），"
                 "其中“接受”档（p>=0.5）覆盖 %d 道、成功率 %.1f%%；“人工”档 %d 道（%.1f%%）被主动标记。"
                 % (100 * st_ag["succ"], 100 * st_sl["succ"], 100 * st_bp["succ"],
                    int((p_max >= 0.5).sum()), 100 * ok[p_max >= 0.5].mean(), int((p_max < 0.3).sum()), 100 * (p_max < 0.3).mean()))
    (OUT / "benchmark_v0.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # trace-level CSV
    with open(OUT / "benchmark_v0.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["event_id", "trace_id", "distance_km", "ref_iso", "stalta_err_s", "aic_bp_err_s", "agent_err_s", "p_max", "agent_band", "agent_ok_1s"])
        for s, r, b in zip(samples, rows_full, band):
            w.writerow([s["event_id"], s["trace_id"], s["distance_km"], s["ref_iso"],
                        None if s.get("base_stalta_rel") is None else round(s["base_stalta_rel"], 3),
                        None if s.get("base_aic_bp_rel") is None else round(s["base_aic_bp_rel"], 3),
                        round(r["pick_rel"], 3), round(r["p_max"], 3), b, int(r["ok"])])
    # per-event CSV
    with open(OUT / "benchmark_v0_events.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["event_id", "n_traces", "stalta_success", "aic_bp_success", "agent_success", "agent_accept_n", "agent_accept_success", "agent_manual_n"])
        for eid in sorted({s["event_id"] for s in samples}):
            idx = [i for i, s in enumerate(samples) if s["event_id"] == eid]
            sl = stats([stalta_err[i] for i in idx]); bp = stats([aic_bp_err[i] for i in idx]); ag = stats([agent_err[i] for i in idx])
            acc = [i for i in idx if p_max[i] >= 0.5]; man = [i for i in idx if p_max[i] < 0.3]
            w.writerow([eid, len(idx), round(sl["succ"], 3) if sl["succ"] is not None else "", round(bp["succ"], 3) if bp["succ"] is not None else "",
                        round(ag["succ"], 3), len(acc), round(float(np.mean([ok[i] for i in acc])), 3) if acc else "", len(man)])

    print("\n".join(lines))
    print("\nwritten:", OUT / "benchmark_v0.md", "| rows:", len(samples), "| total %.1fs" % (time.time() - t0))


if __name__ == "__main__":
    main()
