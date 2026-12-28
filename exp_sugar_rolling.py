# -*- coding: utf-8 -*-
"""试验：把 SUGAR 风格的“局部窗形状特征”（峰度差/偏度差/std 比）滚动化后，能否补进模型。

对比基线 = 现有 8 个 ACTIVE_FEATURES（留一事件，|误差|<=1 s 记成功，76.4%）。
运行：D:/Projects/SUGAR/.venv/Scripts/python.exe exp_sugar_rolling.py
"""
from pathlib import Path
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

import confidence as C

ROOT = Path(__file__).resolve().parent


def rolling_shape(data, w):
    """返回与 data 等长的曲线：window 从 idx 起（after）的 std/skew/kurt，越界填 NaN。"""
    n = len(data)
    W = sliding_window_view(data, w)
    mu = W.mean(axis=1)
    d = W - mu[:, None]
    var = (d ** 2).mean(axis=1) + 1e-18
    m3 = (d ** 3).mean(axis=1)
    m4 = (d ** 4).mean(axis=1)
    skew = m3 / var ** 1.5
    kurt = m4 / var ** 2 - 3.0
    std = np.sqrt(var)
    out = np.full((n, 3), np.nan)
    out[:n - w + 1] = np.column_stack([std, skew, kurt])
    return out


def add_features(samples, w_sec=1.0):
    """给每个样本补 3 列：kurt_after-kurt_before, skew_after-skew_before, log_std_ratio。"""
    for s in samples:
        tr = s["tr"]
        work = tr.copy()
        work.detrend("linear"); work.taper(0.01)
        sr = float(work.stats.sampling_rate)
        work.filter("bandpass", freqmin=2.0, freqmax=min(15.0, 0.45 * sr), corners=4, zerophase=True)
        data = work.data.astype(float); data -= data.mean()
        w = max(4, int(round(w_sec * sr)))
        rs = rolling_shape(data, w)
        n = len(data)
        t_ref = C.UTCDateTime(s["ref_iso"])
        base = float(t_ref - tr.stats.starttime)
        idx = np.round((s["times_rel"] + base) * sr).astype(int)
        idx = np.clip(idx, w, n - w - 1)
        after = rs[idx]                # 窗 [idx, idx+w)
        before = rs[idx - w]           # 窗 [idx-w, idx)
        kd = np.clip(after[:, 2] - before[:, 2], -20, 20)
        sd = np.clip(after[:, 1] - before[:, 1], -5, 5)
        lr = np.log1p(np.clip(after[:, 0] / (before[:, 0] + 1e-12), 0, 500))
        s["XF"] = np.column_stack([kd, sd, lr])


ACT = C.ACTIVE_FEATURES


def loo_eval(samples, cols):
    """cols: list of (name, getter) → 留一准确率、中位绝对误差。"""
    events = sorted({s["event_id"] for s in samples})
    errs = []
    for ev in events:
        trn = [s for s in samples if s["event_id"] != ev]
        tst = [s for s in samples if s["event_id"] == ev]

        def mat2(ss):
            blocks = []
            for s in ss:
                blk = s["X"][:, [C.FEATURES.index(f) for f in ACT]]
                blk = np.column_stack([blk] + [getter(s) for _, getter in cols])
                blocks.append(blk)
            return np.vstack(blocks)
        Xtr = mat2(trn); ytr = np.concatenate([s["y"] for s in trn])
        params = C.fit_logreg(Xtr, ytr, class_weight=None)
        for s in tst:
            Xte = np.column_stack([s["X"][:, [C.FEATURES.index(f) for f in ACT]]] + [getter(s) for _, getter in cols])
            p = C.predict_logreg(params, Xte)
            pr, _ = C.pick_from_curve(s["times_rel"], p)
            errs.append(pr)
    e = np.abs(np.asarray(errs))
    return float((e <= 1.0).mean()), float(np.median(e)), len(e)


def main():
    samples = C.load_samples(ROOT / "data" / "events", pre=15.0, post=50.0)
    add_features(samples, 1.0)
    kd = lambda s: s["XF"][:, 0]
    sd = lambda s: s["XF"][:, 1]
    lr = lambda s: s["XF"][:, 2]
    tests = [("基线 8 特征", []),
             ("+kurt_diff", [("kd", kd)]),
             ("+skew_diff", [("sd", sd)]),
             ("+log_std_ratio", [("lr", lr)]),
             ("+kurt+skew", [("kd", kd), ("sd", sd)]),
             ("+全部三个", [("kd", kd), ("sd", sd), ("lr", lr)])]
    rows = []
    for name, cols in tests:
        r, m, n = loo_eval(samples, cols)
        rows.append((name, r, m, n))
        print("%-16s success=%.1f%% median_abs=%.3fs n=%d" % (name, r * 100, m, n))


if __name__ == "__main__":
    main()
