# -*- coding: utf-8 -*-
"""被动源：背景噪声互相关（ambient noise cross-correlation）
输入：两个台站的连续波形（miniSEED，同一时段、同一采样率）
处理：去趋势 → 带通 → 1 小时窗标准化 → 逐窗互相关 → 叠加 → 归一化
输出：out/noise_xcorr.png + JSON（峰值滞后等）
"""
import argparse, json, os
import numpy as np
from obspy import read
from scipy.signal import correlate
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))


def load(path, fmin, fmax):
    st = read(path)
    st.merge(fill_value=0)
    tr = st[0]
    tr.detrend("linear")
    tr.detrend("demean")
    tr.taper(0.01)
    tr.filter("bandpass", freqmin=fmin, freqmax=fmax, corners=4, zerophase=True)
    return tr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sta1", required=True)
    ap.add_argument("--sta2", required=True)
    ap.add_argument("--outdir", default="out")
    ap.add_argument("--fmin", type=float, default=0.05)
    ap.add_argument("--fmax", type=float, default=0.20)
    ap.add_argument("--window", type=float, default=3600.0)
    ap.add_argument("--maxlag", type=float, default=600.0)
    a = ap.parse_args()

    outdir = a.outdir if os.path.isabs(a.outdir) else os.path.join(HERE, a.outdir)
    os.makedirs(outdir, exist_ok=True)

    t1 = load(a.sta1, a.fmin, a.fmax)
    t2 = load(a.sta2, a.fmin, a.fmax)
    sr = float(t1.stats.sampling_rate)
    n = int(a.window * sr)
    nlag = int(a.maxlag * sr)
    m = min(len(t1.data), len(t2.data)) // n * n
    d1 = t1.data[:m].reshape(-1, n)
    d2 = t2.data[:m].reshape(-1, n)
    d1 = (d1 - d1.mean(1, keepdims=True))
    d2 = (d2 - d2.mean(1, keepdims=True))
    d1 /= (d1.std(1, keepdims=True) + 1e-12)
    d2 /= (d2.std(1, keepdims=True) + 1e-12)

    stack = np.zeros(2 * nlag + 1)
    mid = n - 1
    used = 0
    for a1, a2 in zip(d1, d2):
        c = correlate(a1, a2, mode="full")
        stack += c[mid - nlag: mid + nlag + 1]
        used += 1
    stack /= max(used, 1)
    lags = (np.arange(2 * nlag + 1) - nlag) / sr
    peak = float(lags[int(np.argmax(np.abs(stack)))])
    stack_n = stack / (np.max(np.abs(stack)) + 1e-12)

    png = os.path.join(outdir, "noise_xcorr.png")
    fig, ax = plt.subplots(figsize=(10, 4), dpi=140)
    ax.plot(lags, stack_n, color="#205EA6", lw=0.8)
    ax.axvline(0, color="#999999", lw=0.8)
    ax.axvline(peak, color="#C03E35", lw=1.2, ls="--", label="peak %.1f s" % peak)
    ax.set_xlabel("Lag (s)")
    ax.set_ylabel("Normalized amplitude")
    ax.set_title("Ambient-noise cross-correlation: %s - %s" % (t1.id, t2.id))
    ax.legend(loc="upper right", frameon=False)
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(png)
    plt.close(fig)

    result = {
        "sta1": t1.id, "sta2": t2.id,
        "fmin_hz": a.fmin, "fmax_hz": a.fmax,
        "window_s": a.window, "n_windows": used,
        "maxlag_s": a.maxlag, "peak_lag_s": round(peak, 1),
        "png": png,
    }
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
