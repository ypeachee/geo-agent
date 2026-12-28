# -*- coding: utf-8 -*-
"""方案 A 主程序：逐点初至概率的留一事件评估 + 报告 + 图。

用法：python run_confidence.py
输出：
- out/confidence_report.md
- out/confidence_loo.json
- out/confidence_model.json
- out/confidence_example.png
- out/confidence_roc_cal.png
"""
import json
from pathlib import Path

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from obspy import UTCDateTime
from sklearn.metrics import roc_auc_score, roc_curve

import confidence as C

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"


def _rate(vals, tol=1.0):
    vals = [v for v in vals if v is not None]
    if not vals:
        return {"n": 0, "success": None, "median_abs": None}
    a = np.abs(np.asarray(vals, dtype=float))
    return {"n": len(a), "success": float((a <= tol).mean()), "median_abs": float(np.median(a))}


def loo(samples, feat_names, class_weight=None):
    idx = [C.FEATURES.index(f) for f in feat_names]
    events = sorted({s["event_id"] for s in samples})
    rows = []
    ys, ps = [], []
    for ev in events:
        trn = [s for s in samples if s["event_id"] != ev]
        tst = [s for s in samples if s["event_id"] == ev]
        Xtr = np.vstack([s["X"][:, idx] for s in trn])
        ytr = np.concatenate([s["y"] for s in trn])
        params = C.fit_logreg(Xtr, ytr, class_weight=class_weight)
        for s in tst:
            p = C.predict_logreg(params, s["X"][:, idx])
            pick_rel, pmax = C.pick_from_curve(s["times_rel"], p)
            j = s["idx"]
            rows.append({"sample": j, "event_id": ev, "trace_id": s["trace_id"],
                         "distance_km": s["distance_km"], "pick_rel": pick_rel,
                         "p_max": float(pmax), "ok": bool(abs(pick_rel) <= 1.0)})
            ys.append(s["y"]); ps.append(p)
    return rows, np.concatenate(ys), np.concatenate(ps)


def main():
    OUT.mkdir(exist_ok=True)
    samples = C.load_samples(ROOT / "data" / "events", pre=15.0, post=50.0)
    print("samples:", len(samples), "events:", len({s['event_id'] for s in samples}))

    rows_full, ys, ps = loo(samples, C.ACTIVE_FEATURES, class_weight=None)
    rows_base, ys_base, ps_base = loo(samples, C.BASE_FEATURES, class_weight=None)
    rows_bal, ys_b, ps_b = loo(samples, C.ACTIVE_FEATURES, class_weight="balanced")
    rows_wave, ys_w, ps_w = loo(samples, C.WAVE_FEATURES, class_weight=None)

    # 基线
    base = {
        "STA/LTA（现做法，阈值 3.5）": [s["base_stalta_rel"] for s in samples],
        "AIC（TauP 预测 ±10 s 窗，未滤波）": [s["base_aic_rel"] for s in samples],
        "AIC（2–15 Hz 滤波，TauP ±10 s 窗）": [s["base_aic_bp_rel"] for s in samples],
        "TauP 理论走时直接当拾取": [s["base_taup_rel"] for s in samples],
        "逐点概率（波形+先验，无跨通道）": [r["pick_rel"] for r in rows_base],
        "逐点概率（波形+先验+跨通道，自然先验）": [r["pick_rel"] for r in rows_full],
        "逐点概率（波形+先验+跨通道，类别平衡）": [r["pick_rel"] for r in rows_bal],
        "逐点概率（仅波形，自然先验）": [r["pick_rel"] for r in rows_wave],
    }
    print("\n== 成功定义：|t_pick - t_ref| <= 1 s ==")
    for k, v in base.items():
        print(f"{k:32s}", _rate(v))
    print("\n逐点 AUROC (full):", roc_auc_score(ys, ps), "Brier:", float(np.mean((ps - ys) ** 2)))
    print("逐点 AUROC (wave):", roc_auc_score(ys_w, ps_w))

    # 三态（按峰值概率，自然先验模型）
    pmax = np.array([r["p_max"] for r in rows_full])
    ok = np.array([r["ok"] for r in rows_full])
    bands = [("接受 p>=0.50", pmax >= 0.50),
             ("重拾 0.30<=p<0.50", (pmax >= 0.30) & (pmax < 0.50)),
             ("人工 p<0.30", pmax < 0.30)]
    print("\n三态分档 | n | 准确率")
    for name, m in bands:
        print(f"  {name}: n={int(m.sum()):3d} acc={ok[m].mean() if m.sum() else float('nan'):.3f}")
    print("细档:")
    for lo, hi in [(0.0, 0.3), (0.3, 0.5), (0.5, 0.8), (0.8, 1.01)]:
        m = (pmax >= lo) & (pmax < hi)
        print(f"  [{lo:.1f},{hi:.1f}): n={int(m.sum()):3d} acc={ok[m].mean() if m.sum() else float('nan'):.3f}")

    # 错例
    wrong = [r for r in rows_full if not r["ok"]]
    print("\n错例:", len(wrong))
    for r in wrong[:10]:
        print("  ", r["event_id"], r["trace_id"], "pick_rel=%.2f" % r["pick_rel"], "p=%.2f" % r["p_max"])

    # 保存 LOO 结果
    (OUT / "confidence_loo.json").write_text(json.dumps({
        "n_samples": len(samples), "n_events": len({s["event_id"] for s in samples}),
        "full": rows_full, "base": rows_base, "balanced": rows_bal, "wave_only": rows_wave,
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    # 全量拟合保存模型（自然先验，概率可用于阈值判定）
    Xall = np.vstack([s["X"][:, [C.FEATURES.index(f) for f in C.ACTIVE_FEATURES]] for s in samples])
    yall = np.concatenate([s["y"] for s in samples])
    model = C.fit_logreg(Xall, yall, class_weight=None)
    model.update({"features": C.ACTIVE_FEATURES, "positive_tol_s": 0.5, "window_pre_s": 15.0,
                  "window_post_s": 50.0, "score_type": "natural_prior_logreg",
                  "bandpass_hz": [2.0, 15.0], "accept_p": 0.50, "repick_p": 0.30})
    (OUT / "confidence_model.json").write_text(json.dumps(model, ensure_ascii=False, indent=1), encoding="utf-8")

    # 图 1：一条留出道的波形 + 概率曲线
    cand = [r for r in rows_full if r["ok"] and 0.3 <= r["p_max"] <= 0.95]
    if not cand:
        cand = [r for r in rows_full if r["ok"]]
    ex = sorted(cand, key=lambda r: abs(r["p_max"] - 0.7))[0]
    s = samples[ex["sample"]]
    tr = s["tr"]
    sr = float(tr.stats.sampling_rate)
    t_rel0 = float(UTCDateTime(s["ref_iso"]) - tr.stats.starttime)
    i0 = max(0, int((t_rel0 - 15) * sr))
    i1 = min(tr.stats.npts, int((t_rel0 + 50) * sr))
    tt = np.arange(i0, i1) / sr - t_rel0
    fig, ax = plt.subplots(figsize=(11, 3.6), dpi=140)
    ax.plot(tt, tr.data[i0:i1] / max(np.abs(tr.data[i0:i1]).max(), 1), color="#333", lw=0.7, label="waveform (normalized)")
    ax.axvline(0, color="#1b9e77", ls="--", lw=1.2, label="catalog P")
    ax.axvline(ex["pick_rel"], color="#d95f02", lw=1.2, label="model pick")
    ax.set_xlabel("seconds relative to catalog P (s)")
    ax.set_ylabel("normalized amplitude")
    ax2 = ax.twinx()
    ax2.plot(s["times_rel"] - ex["pick_rel"], np.ones_like(s["times_rel"]) * 0, alpha=0)  # 占位保持轴
    p_ex = None
    # 用全量模型重算概率曲线
    p_curve = C.predict_logreg(model, s["X"][:, [C.FEATURES.index(f) for f in C.ACTIVE_FEATURES]])
    ax2.plot(s["times_rel"], p_curve, color="#7570b3", lw=1.3, label="p(t)")
    ax2.set_ylabel("p(t)")
    ax2.set_ylim(0, 1.05)
    ax.set_title(f"{s['trace_id']}  |  {s['event_id']}  |  p_max={ex['p_max']:.2f}  |  pick err={ex['pick_rel']:.2f} s")
    h1, l1 = ax.get_legend_handles_labels(); h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="upper right", frameon=False, fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / "confidence_example.png")
    plt.close(fig)

    # 图 2：ROC + 校准
    fig, axes = plt.subplots(1, 2, figsize=(10, 4), dpi=140)
    fpr, tpr, _ = roc_curve(ys, ps)
    axes[0].plot(fpr, tpr, color="#205EA6")
    axes[0].plot([0, 1], [0, 1], color="#bbb", ls="--", lw=0.8)
    axes[0].set_xlabel("false positive rate"); axes[0].set_ylabel("true positive rate")
    axes[0].set_title(f"point-level ROC (LOO), AUC={roc_auc_score(ys, ps):.3f}")
    bins = np.linspace(0, 1, 11)
    mid, frac, cnt = [], [], []
    for a, b in zip(bins[:-1], bins[1:]):
        m = (ps >= a) & (ps < b)
        if m.sum() >= 10:
            mid.append((a + b) / 2); frac.append(ys[m].mean()); cnt.append(int(m.sum()))
    axes[1].plot([0, 1], [0, 1], color="#bbb", ls="--", lw=0.8)
    axes[1].plot(mid, frac, "o-", color="#1b9e77")
    axes[1].set_xlabel("mean predicted p(t)"); axes[1].set_ylabel("observed fraction of positives")
    axes[1].set_title("point-level reliability (balanced weights)")
    fig.tight_layout()
    fig.savefig(OUT / "confidence_roc_cal.png")
    plt.close(fig)

    # 写报告
    lines = []
    lines.append("# 方案 A：逐点初至概率（留一事件评估）\n")
    lines.append(f"- 数据：USGS ComCat 目录 P 到时 + EarthScope AK 台网 BHZ/HHZ 波形（辅助通道 BNZ/HNZ）；"
                 f"{len(samples)} 道 / {len({s['event_id'] for s in samples})} 个事件；"
                 f"震中距 {min(s['distance_km'] for s in samples):.0f}–{max(s['distance_km'] for s in samples):.0f} km")
    lines.append("- 正样本定义：栅格点与目录 P 到时相差 ≤ 0.5 s；评估拾取误差 ≤ 1 s 记成功")
    lines.append("- 预处理：2–15 Hz 带通（corners=4, zerophase）后再算特征；基线 AIC 同时给未滤波与滤波两版")
    lines.append("- 训练/验证：按事件留一（leave-one-event-out），25 折，测试事件全部留出\n")
    lines.append("## 特征\n")
    lines.append("| 特征 | 含义 |\n|---|---|")
    lines.append("| log_snr5 | 后 5 s 峰值 / 前 5 s RMS |")
    lines.append("| log_snr1 | 后 1 s RMS / 前 1 s RMS |")
    lines.append("| log_cft | 递归 STA/LTA（0.5/10 s）对数值 |")
    lines.append("| aic_z | 搜索窗内 AIC 相对中位数的显著度（IQR 归一） |")
    lines.append("| tau_prior | 目录原点 + iasp91 理论 P 到时的先验（σ=2.5 s 高斯） |")
    lines.append("| cc_snr1_min | 目标道与同台辅助 Z 通道（BHZ/HHZ/BNZ/HNZ）在 t 处 log_snr1 的最小值——“每条通道都看到跳变” |")
    lines.append("| cc_cft_min | 目标道与辅助通道在 t 处 log_cft 的最小值 |")
    lines.append("| has_cc | 是否有同台辅助 Z 通道（无则两列退回目标道自身值） |\n")
    n_cc = sum(1 for s in samples if s.get("has_cc"))
    lines.append(f"- 跨通道覆盖：{n_cc}/{len(samples)} 道有同台辅助 Z 通道（本数据集里全是 BNZ/HNZ 强震动通道）；无辅助通道时两列退回目标道自身值、has_cc=0")
    cc_ids = [i for i, s in enumerate(samples) if s.get("has_cc")]
    rb = {r["sample"]: r for r in rows_base}
    rf = {r["sample"]: r for r in rows_full}
    base_cc = sum(abs(rb[i]["pick_rel"]) <= 1 for i in cc_ids) / max(1, len(cc_ids))
    full_cc = sum(abs(rf[i]["pick_rel"]) <= 1 for i in cc_ids) / max(1, len(cc_ids))
    lines.append(f"- 消融（|误差| ≤ 1 s）：无跨通道 {np.mean([abs(x)<=1 for x in base['逐点概率（波形+先验，无跨通道）']])*100:.1f}% → 加跨通道 {np.mean([abs(x)<=1 for x in base['逐点概率（波形+先验+跨通道，自然先验）']])*100:.1f}%；"
                 f"在 {len(cc_ids)} 道有辅助通道的子集上 {base_cc*100:.1f}% → {full_cc*100:.1f}%；cc_agree/cc_spread 试过不加（消融结果：不加更好），最终模型用 8 个特征\n")
    lines.append("## 主结果（|误差| ≤ 1 s 记成功）\n")
    lines.append("| 方法 | n | 成功率 | 中位绝对误差 (s) |\n|---|---|---|---|")
    for k, v in base.items():
        r = _rate(v)
        lines.append(f"| {k} | {r['n']} | {r['success']*100:.1f}% | {r['median_abs']:.2f} |")
    lines.append("")
    lines.append(f"- 逐点 AUROC（波形+先验+跨通道）：{roc_auc_score(ys, ps):.3f}；Brier：{float(np.mean((ps-ys)**2)):.4f}")
    lines.append(f"- 逐点 AUROC（无跨通道）：{roc_auc_score(ys_base, ps_base):.3f}；逐点 AUROC（仅波形）：{roc_auc_score(ys_w, ps_w):.3f}")
    lines.append("\n## 三态（按峰值概率 p_max，自然先验模型）\n")
    lines.append("| 分档 | n | 该档拾取准确率（≤1 s） |\n|---|---|---|")
    for name, m in bands:
        lines.append(f"| {name} | {int(m.sum())} | {(ok[m].mean()*100 if m.sum() else float('nan')):.1f}% |")
    lines.append("| 细档 [0.0,0.3) | %d | %.1f%% |" % (int(((pmax>=0)&(pmax<0.3)).sum()), ok[(pmax>=0)&(pmax<0.3)].mean()*100 if ((pmax>=0)&(pmax<0.3)).sum() else float('nan')))
    lines.append("| 细档 [0.3,0.5) | %d | %.1f%% |" % (int(((pmax>=0.3)&(pmax<0.5)).sum()), ok[(pmax>=0.3)&(pmax<0.5)].mean()*100 if ((pmax>=0.3)&(pmax<0.5)).sum() else float('nan')))
    lines.append("| 细档 [0.5,0.8) | %d | %.1f%% |" % (int(((pmax>=0.5)&(pmax<0.8)).sum()), ok[(pmax>=0.5)&(pmax<0.8)].mean()*100 if ((pmax>=0.5)&(pmax<0.8)).sum() else float('nan')))
    lines.append("| 细档 [0.8,1.0] | %d | %.1f%% |" % (int((pmax>=0.8).sum()), ok[pmax>=0.8].mean()*100 if (pmax>=0.8).sum() else float('nan')))
    lines.append("\n## 错例（模型拾取误差 > 1 s）\n")
    for r in wrong[:15]:
        lines.append(f"- {r['event_id']} {r['trace_id']}，误差 {r['pick_rel']:.2f} s，峰高 {r['p_max']:.2f}，震中距 {r['distance_km']:.0f} km")
    lines.append("\n## 限制\n")
    lines.append("- 参考走时来自 USGS 目录 P 到时（人工/自动混合，本身有误差）；未做人工复核子集。")
    lines.append("- 单台单通道（AK BHZ），跨通道一致性特征尚未纳入（需同台多 Z 通道数据）。")
    lines.append("- 搜索窗用目录 P 到时居中（±[15,50] s），实际部署应改为 TauP 预测窗。")
    lines.append("- tau_prior 用了目录原点与 iasp91；去掉该特征后见“仅波形”一行。")
    (OUT / "confidence_report.md").write_text("\n".join(lines), encoding="utf-8")
    print("\nwritten:", OUT / "confidence_report.md")


if __name__ == "__main__":
    main()
