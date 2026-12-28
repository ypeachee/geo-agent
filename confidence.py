# -*- coding: utf-8 -*-
"""逐点初至概率（方案 A）：证据特征 -> 逻辑回归 -> 逐点概率曲线 -> 峰值拾取 + 三态判定。

设计要点（对应开题方向说明研究问题 2）：
- 硬门槛：候选必须落在搜索窗 [t_ref-15, t_ref+50] 内（实际部署用 TauP 预测窗），窗外不评分；
- 软证据：5 个波形/先验特征（SNR5、SNR1、STA/LTA、AIC 显著度、TauP 先验）走逻辑回归；
- 输出 p(t)：每个时间点“是 P 初至”的概率，峰值即拾取，峰高用于三态（接受/重拾/人工）。

训练/验证一律按事件留一（leave-one-event-out），避免同事件不同台站泄漏。
"""
from pathlib import Path
import json
import numpy as np
from scipy.ndimage import maximum_filter1d
from obspy import UTCDateTime
from obspy.signal.trigger import recursive_sta_lta, trigger_onset
from obspy.taup import TauPyModel
from obspy.geodetics import locations2degrees

FEATURES = ["log_snr5", "log_snr1", "log_cft", "aic_z", "tau_prior",
            "cc_snr1_min", "cc_cft_min", "cc_agree", "cc_spread", "has_cc"]
# 最终进入模型的 8 个特征（cc_agree/cc_spread 做了消融，见 out/confidence_report.md）
ACTIVE_FEATURES = ["log_snr5", "log_snr1", "log_cft", "aic_z", "tau_prior",
                   "cc_snr1_min", "cc_cft_min", "has_cc"]
BASE_FEATURES = ["log_snr5", "log_snr1", "log_cft", "aic_z", "tau_prior"]
WAVE_FEATURES = ["log_snr5", "log_snr1", "log_cft", "aic_z"]

_TAUP = None


def _taup():
    global _TAUP
    if _TAUP is None:
        _TAUP = TauPyModel(model="iasp91")
    return _TAUP


def taup_p_time(origin_time, depth_km, ev_lat, ev_lon, sta_lat, sta_lon):
    """目录原点 + iasp91 给出的 P 理论到时（UTCDateTime）；无到时返回 None。"""
    dist_deg = locations2degrees(ev_lat, ev_lon, sta_lat, sta_lon)
    depth = float(min(max(depth_km or 10.0, 1.0), 300.0))
    try:
        arrivals = _taup().get_travel_times(source_depth_in_km=depth, distance_in_degree=dist_deg,
                                            phase_list=["p", "P", "Pn", "Pg"])
    except Exception:
        return None
    if not arrivals:
        return None
    return UTCDateTime(origin_time) + min(float(a.time) for a in arrivals)


def _aic_curve(x):
    """Maeda(1985) AIC 曲线，返回 (aic, offset)，aic[j] 对应窗口内第 j+offset 个采样点。"""
    x = np.asarray(x, dtype=float)
    x = x - x.mean()
    n = len(x)
    c1 = np.cumsum(x)
    c2 = np.cumsum(x * x)
    k = np.arange(10, n - 10)
    left_mean = c1[k - 1] / k
    left_var = c2[k - 1] / k - left_mean ** 2
    nr = n - k
    right_sum = c1[-1] - c1[k - 1]
    right_var = (c2[-1] - c2[k - 1]) / nr - (right_sum / nr) ** 2
    eps = 1e-12
    aic = k * np.log(np.maximum(left_var, eps)) + (nr - 1) * np.log(np.maximum(right_var, eps))
    return aic, 10


def _window_rms(c2, a, b):
    a = max(0, int(a)); b = min(len(c2), int(b))
    if b - a < 2:
        return 1e-12
    return float(np.sqrt(max((c2[b - 1] - (c2[a - 1] if a > 0 else 0.0)) / (b - a), 1e-24)))


def _aux_series(tr, grid_abs, band=(2.0, 15.0), sta=0.5, lta=10.0):
    """辅助通道在给定绝对时刻上的 (log_snr1, log_cft) 序列，定义与目标道一致。"""
    sr = float(tr.stats.sampling_rate)
    work = tr.copy()
    if band is not None:
        work.detrend("linear")
        work.taper(0.01)
        work.filter("bandpass", freqmin=band[0], freqmax=min(band[1], 0.45 * sr), corners=4, zerophase=True)
    data = work.data.astype(float)
    data = data - data.mean()
    n = len(data)
    c2 = np.cumsum(data * data)
    n1 = max(1, int(round(1.0 * sr)))
    cft = recursive_sta_lta(data, max(1, int(round(sta * sr))),
                            max(int(round(lta * sr)), int(round(sta * sr)) + 1))
    s_snr, s_cft = [], []
    for t in grid_abs:
        idx = int(round(float(t - work.stats.starttime) * sr))
        idx = min(max(idx, 0), n - 1)
        snr1 = _window_rms(c2, idx, idx + n1) / _window_rms(c2, idx - n1, idx)
        s_snr.append(float(np.log1p(min(snr1, 500.0))))
        s_cft.append(float(np.log10(max(float(cft[idx]), 1e-3))))
    return np.asarray(s_snr), np.asarray(s_cft)


def compute_features(tr, ref_iso, origin_iso=None, depth_km=None, ev_lat=None, ev_lon=None,
                     sta_lat=None, sta_lon=None, pre=15.0, post=50.0, grid_dt=0.1,
                     sta=0.5, lta=10.0, positive_tol=0.5, band=(2.0, 15.0),
                     t_pred=None, aux_traces=None):
    """对一条道计算栅格特征矩阵 X、标签 y、栅格时刻 times（相对整道的秒）与 t_pred。

    默认先带通 2–15 Hz（区域 P 波常用频段），再做特征；band=None 则用原始数据。
    aux_traces：同台其它 Z 通道（BHZ/HHZ/BNZ/HNZ）的 Trace 列表，用于跨通道一致性：
      cc_snr1_min = 所有通道（目标道+辅助道）在 t 处 log_snr1 的最小值——“每条通道都看到跳变”
      cc_cft_min  = 所有通道在 t 处 log_cft 的最小值
      has_cc      = 是否有辅助通道；无辅助通道时两列退回目标道自身值
    返回 dict：X (n,8), y (n,), times (n,) 相对参考时刻的秒，ref_time, t_pred
    """
    sr = float(tr.stats.sampling_rate)
    work = tr.copy()
    if band is not None:
        work.detrend("linear")
        work.taper(0.01)
        work.filter("bandpass", freqmin=band[0], freqmax=min(band[1], 0.45 * sr), corners=4, zerophase=True)
    data = work.data.astype(float)
    data = data - data.mean()
    n = len(data)
    t_ref = UTCDateTime(ref_iso)
    start = tr.stats.starttime
    if t_pred is None and all(v is not None for v in (origin_iso, depth_km, ev_lat, ev_lon, sta_lat, sta_lon)):
        t_pred = taup_p_time(origin_iso, depth_km, ev_lat, ev_lon, sta_lat, sta_lon)

    t_start = float(t_ref - start) - pre
    t_end = float(t_ref - start) + post
    t_start = max(t_start, 1.0)
    t_end = min(t_end, n / sr - 1.0)
    grid_idx = np.arange(int(round(t_start * sr)), int(round(t_end * sr)), max(1, int(round(grid_dt * sr))))
    grid_idx = grid_idx[(grid_idx > 0) & (grid_idx < n)]
    times_rel = grid_idx / sr - float(t_ref - start)  # 相对参考拾取时刻的秒

    # 跨通道：在每个栅格时刻上取“所有通道里最弱的那个 onset 强度”
    has_cc = bool(aux_traces)
    aux_snr_min = aux_cft_min = None
    t_cc = None
    cc_spread = 0.0
    if has_cc:
        grid_abs = [start + idx / sr for idx in grid_idx]
        snrs, cfts = [], []
        for atr in aux_traces:
            s_, c_ = _aux_series(atr, grid_abs, band=band, sta=sta, lta=lta)
            snrs.append(s_); cfts.append(c_)
        aux_snr_min = np.min(np.vstack(snrs), axis=0)
        aux_cft_min = np.min(np.vstack(cfts), axis=0)
        # 独立 AIC 拾取一致性：各辅助通道在 TauP 预测 ±10 s 窗内各拾一次，取中位数
        if t_pred is not None:
            picks = []
            for atr in aux_traces:
                j = baseline_aic(atr, t_pred, half=10.0, band=band)
                picks.append(float(atr.stats.starttime + j / float(atr.stats.sampling_rate)))
            t_cc = float(np.median(picks))
            cc_spread = 1.0 / (1.0 + float(np.median(np.abs(np.asarray(picks) - t_cc))))

    # 5 秒信噪比：后 5 秒峰值 / 前 5 秒 RMS
    c2 = np.cumsum(data * data)
    n5 = max(1, int(round(5.0 * sr)))
    n1 = max(1, int(round(1.0 * sr)))
    absmax5 = maximum_filter1d(np.abs(data), size=n5, origin=-(n5 // 2), mode="nearest")

    # 递归 STA/LTA 曲线
    cft = recursive_sta_lta(data, max(1, int(round(sta * sr))), max(int(round(lta * sr)), int(round(sta * sr)) + 1))
    cft = np.asarray(cft, dtype=float)

    # AIC 曲线在搜索窗内计算
    i0 = max(0, int(round(t_start * sr)))
    i1 = min(n, int(round(t_end * sr)))
    aic, off = _aic_curve(data[i0:i1])
    aic_med = float(np.median(aic))
    aic_iqr = float(np.percentile(aic, 75) - np.percentile(aic, 25)) + 1e-9

    rows = []
    for gi, idx in enumerate(grid_idx):
        snr5 = float(absmax5[idx]) / _window_rms(c2, idx - n5, idx)
        snr1 = _window_rms(c2, idx, idx + n1) / _window_rms(c2, idx - n1, idx)
        c = max(float(cft[idx]), 1e-3)
        pos = idx - i0 - off
        if 0 <= pos < len(aic):
            aic_z = (aic_med - float(aic[pos])) / aic_iqr
        else:
            aic_z = 0.0
        tau_prior = 0.0
        abs_t = start + idx / sr
        if t_pred is not None:
            resid = float(abs_t - t_pred)
            tau_prior = float(np.exp(-0.5 * (resid / 2.5) ** 2))
        log_snr1 = float(np.log1p(min(snr1, 500.0)))
        log_cft = float(np.log10(c))
        if has_cc:
            cc_snr1 = min(log_snr1, float(aux_snr_min[gi]))
            cc_cft = min(log_cft, float(aux_cft_min[gi]))
        else:
            cc_snr1, cc_cft = log_snr1, log_cft
        if t_cc is not None:
            cc_agree = float(np.exp(-0.5 * ((float(abs_t) - t_cc) / 1.5) ** 2))
        else:
            cc_agree = tau_prior  # 无辅助拾取时退回时间先验
        rows.append([
            float(np.log1p(min(snr5, 500.0))),
            log_snr1,
            log_cft,
            float(np.clip(aic_z, -5.0, 60.0)),
            tau_prior,
            cc_snr1,
            cc_cft,
            cc_agree,
            float(cc_spread),
            1.0 if has_cc else 0.0,
        ])
    X = np.asarray(rows, dtype=float)
    y = (np.abs(times_rel) <= positive_tol).astype(int)
    return {"X": X, "y": y, "times_rel": times_rel, "ref_time": t_ref, "t_pred": t_pred,
            "sr": sr, "n_positive": int(y.sum()), "has_cc": bool(has_cc),
            "n_cc": len(aux_traces or [])}


def fit_logreg(X, y, C=1.0, class_weight="balanced"):
    """标准化 + 逻辑回归，返回可序列化的参数字典。class_weight=None 时用自然先验。"""
    from sklearn.linear_model import LogisticRegression
    mean = X.mean(axis=0)
    std = X.std(axis=0)
    std[std == 0] = 1.0
    clf = LogisticRegression(max_iter=3000, class_weight=class_weight, C=C)
    clf.fit((X - mean) / std, y)
    return {"mean": mean.tolist(), "std": std.tolist(),
            "coef": clf.coef_[0].tolist(), "intercept": float(clf.intercept_[0])}


def predict_logreg(params, X):
    mean = np.asarray(params["mean"]); std = np.asarray(params["std"])
    coef = np.asarray(params["coef"]); b = float(params["intercept"])
    z = ((X - mean) / std) @ coef + b
    return 1.0 / (1.0 + np.exp(-z))


def baseline_stalta(tr, thresh=3.5, sta=0.5, lta=10.0):
    """现有做法：STA/LTA 触发首点，无触发则取 CFT 最大点。返回采样点。"""
    sr = float(tr.stats.sampling_rate)
    data = tr.data.astype(float)
    data = data - data.mean()
    cft = recursive_sta_lta(data, max(1, int(round(sta * sr))), max(int(round(lta * sr)), 2))
    ons = trigger_onset(cft, float(thresh), float(thresh) * 0.5)
    if len(ons) == 0:
        return int(np.argmax(cft))
    return int(ons[0, 0])


def baseline_aic(tr, center, half=10.0, band=None):
    """AIC 在给定中心 ±half 秒窗内取最小。返回采样点。"""
    sr = float(tr.stats.sampling_rate)
    work = tr.copy()
    if band is not None:
        work.detrend("linear")
        work.taper(0.01)
        work.filter("bandpass", freqmin=band[0], freqmax=min(band[1], 0.45 * sr), corners=4, zerophase=True)
    data = work.data.astype(float)
    data = data - data.mean()
    c = float(center - tr.stats.starttime)
    i0 = max(0, int(round((c - half) * sr)))
    i1 = min(len(data), int(round((c + half) * sr)))
    seg = data[i0:i1]
    if len(seg) < 60:
        return i0
    aic, off = _aic_curve(seg)
    return i0 + off + int(np.argmin(aic))


def pick_from_curve(times_rel, prob):
    """概率曲线峰值 -> 相对参考时刻的拾取秒数、峰高。"""
    j = int(np.argmax(prob))
    return float(times_rel[j]), float(prob[j])


def load_samples(events_dir, pre=15.0, post=50.0):
    """读 data/events/ev_*.json + mseed，返回样本列表（每条道一个样本）。"""
    from obspy import read
    events_dir = Path(events_dir)
    samples = []
    for jf in sorted(events_dir.glob("ev_*.json")):
        meta = json.loads(jf.read_text(encoding="utf-8"))
        ev = meta["event"]
        st = read(str(jf.with_suffix(".mseed")))
        for tm in meta["traces"]:
            tr = None
            for cand in st:
                if cand.stats.station == tm["station"] and cand.stats.channel == tm["channel"]:
                    tr = cand
                    break
            if tr is None:
                continue
            t_pred = taup_p_time(ev["time"], ev["depth_km"], ev["lat"], ev["lon"],
                                 tm["station_lat"], tm["station_lon"])
            aux_traces = []
            if tm.get("aux"):
                for aux in tm["aux"]:
                    for cand in st:
                        if cand.stats.station == tm["station"] and cand.stats.channel == aux["channel"]:
                            aux_traces.append(cand)
                            break
            feats = compute_features(
                tr, tm["ref_p"], origin_iso=ev["time"], depth_km=ev["depth_km"],
                ev_lat=ev["lat"], ev_lon=ev["lon"],
                sta_lat=tm["station_lat"], sta_lon=tm["station_lon"],
                pre=pre, post=post, t_pred=t_pred, aux_traces=aux_traces)
            t_ref = UTCDateTime(tm["ref_p"])
            s_stalta = baseline_stalta(tr)
            feats["base_stalta_rel"] = float((tr.stats.starttime + s_stalta / float(tr.stats.sampling_rate)) - t_ref)
            if feats["t_pred"] is not None:
                s_aic = baseline_aic(tr, feats["t_pred"], half=10.0)
                feats["base_aic_rel"] = float((tr.stats.starttime + s_aic / float(tr.stats.sampling_rate)) - t_ref)
                s_aic_bp = baseline_aic(tr, feats["t_pred"], half=10.0, band=(2.0, 15.0))
                feats["base_aic_bp_rel"] = float((tr.stats.starttime + s_aic_bp / float(tr.stats.sampling_rate)) - t_ref)
                feats["base_taup_rel"] = float(feats["t_pred"] - t_ref)
            else:
                feats["base_aic_rel"] = None
                feats["base_aic_bp_rel"] = None
                feats["base_taup_rel"] = None
            feats.update({
                "event_id": ev["id"], "trace_id": tm["trace_id"],
                "station": tm["station"], "channel": tm["channel"],
                "distance_km": tm["distance_km"], "ref_iso": tm["ref_p"], "tr": tr,
                "idx": len(samples),
            })
            samples.append(feats)
    return samples
