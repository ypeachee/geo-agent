'''地震波形处理工具：所有数值计算均由 Python 完成。'''  
from pathlib import Path  
import struct  
import json  
import numpy as np  
from obspy import UTCDateTime, read  
from obspy.signal.trigger import recursive_sta_lta, trigger_onset  
import matplotlib  
matplotlib.use('Agg')  
import matplotlib.pyplot as plt  
import os as _os
BASE_DIR = Path(_os.environ.get('GEO_AGENT_ROOT') or Path(__file__).resolve().parent)  
def _resolve_path(path):  
    '''将相对路径解析到项目根目录。'''  
    p = Path(path)  
    return p if p.is_absolute() else BASE_DIR / p  
def _utc_text(value):  
    '''统一输出 UTC 秒级 ISO 时间。'''  
    return value.datetime.isoformat(timespec='seconds') + 'Z'  
def _read_channel(mseed_path, channel_id):  
    '''读取指定通道并合并分段。'''  
    path = _resolve_path(mseed_path)  
    if not path.exists():  
        raise FileNotFoundError(f'找不到数据文件：{path}')  
    st = read(str(path))  
    sub = st.select(id=channel_id)  
    if len(sub) == 0:  
        sub = st.select(channel=channel_id)  
    if len(sub) == 0:  
        raise ValueError(f'未找到通道：{channel_id}')  
    if len(sub) > 1:  
        sub.merge(method=1, fill_value=0)  
    return sub[0] 
def list_channels(mseed_path):  
    '''列出 miniSEED 文件中的 HH? 与 BH? 通道。'''  
    path = _resolve_path(mseed_path)  
    if not path.exists():  
        raise FileNotFoundError(f'找不到数据文件：{path}')  
    st = read(str(path), headonly=True)  
    channels = sorted({tr.id for tr in st if tr.stats.channel[:2] in ('HH', 'BH')})  
    return {'channels': channels}  
def load_trace(mseed_path, channel_id):  
    '''读取通道元数据并返回 UTC 起止时间。'''  
    tr = _read_channel(mseed_path, channel_id)  
    return {  
        'channel': tr.id,  
        'sampling_rate': float(tr.stats.sampling_rate),  
        'npts': int(tr.stats.npts),  
        'starttime': _utc_text(tr.stats.starttime),  
        'endtime': _utc_text(tr.stats.endtime),  
    }  
def bandpass_filter(mseed_path, channel_id, fmin, fmax, out_path):  
    '''带通滤波并写出 miniSEED，返回实际参数与输出路径。'''  
    tr = _read_channel(mseed_path, channel_id)  
    fmin = float(fmin)  
    fmax = float(fmax)  
    nyquist = float(tr.stats.sampling_rate) / 2.0  
    fmax = min(fmax, nyquist * 0.95)  
    fmin = max(fmin, 0.01)  
    if not fmin < fmax:  
        raise ValueError('fmin 必须小于 fmax 且 fmax 低于奈奎斯特频率')  
    tr.detrend('linear')  
    tr.taper(0.02)  
    tr.filter('bandpass', freqmin=fmin, freqmax=fmax, corners=4, zerophase=True)  
    out = _resolve_path(out_path)  
    out.parent.mkdir(parents=True, exist_ok=True)  
    tr.write(str(out), format='MSEED')  
    return {'out_path': str(out_path), 'fmin': fmin, 'fmax': fmax} 
def _compute_snr(data, sampling_rate, sample):  
    '''用拾取前 5 秒噪声 RMS 与后 5 秒峰值估算 SNR。'''  
    half = max(1, int(5.0 * sampling_rate))  
    start = max(0, sample - half)  
    end = min(len(data), sample + half)  
    pre = data[start:sample]  
    sig = data[sample:end]  
    if len(pre) == 0 or len(sig) == 0:  
        return 0.0  
    noise = max(float(np.sqrt(np.mean(pre ** 2))), 1e-12)  
    peak = float(np.max(np.abs(sig)))  
    return float(peak / noise)  
def pick_p(mseed_path, channel_id, sta=0.5, lta=10.0, thresh=3.5):  
    '''用 STA/LTA 检测 P 初至并返回 UTC 时间、SNR 与采样点。'''  
    tr = _read_channel(mseed_path, channel_id)  
    sr = float(tr.stats.sampling_rate)  
    work = tr.copy()  
    work.detrend('linear')  
    data = work.data.astype(float)  
    nsta = max(1, int(round(float(sta) * sr)))  
    nlta = max(nsta + 1, int(round(float(lta) * sr)))  
    cft = recursive_sta_lta(data, nsta, nlta)  
    on_sets = trigger_onset(cft, float(thresh), float(thresh) * 0.5)  
    if len(on_sets) == 0:  
        peak_cft = float(np.max(cft))  
        relaxed = max(1.05, peak_cft * 0.95)  
        on_sets = trigger_onset(cft, relaxed, relaxed * 0.5)  
    if len(on_sets) == 0:  
        sample = int(np.argmax(cft))  
    else:  
        sample = int(on_sets[0, 0])  
    p_time = tr.stats.starttime + sample / sr  
    return {  
        'p_time_utc': _utc_text(p_time),  
        'snr': round(_compute_snr(data, sr, sample), 3),  
        'sample': sample,  
    }  
def plot_waveform(mseed_path, channel_id, out_png, p_time_utc=None):  
    '''绘制波形图，并在给定时间处添加 P 拾取竖线。'''  
    tr = _read_channel(mseed_path, channel_id)  
    sr = float(tr.stats.sampling_rate)  
    data = tr.data.astype(float)  
    times = np.arange(len(data)) / sr  
    fig, ax = plt.subplots(figsize=(12, 4), dpi=140)  
    ax.plot(times, data, color='#205EA6', linewidth=0.7)  
    ax.set_xlabel(f'Seconds since {_utc_text(tr.stats.starttime)} (UTC)')  
    ax.set_ylabel('Amplitude (counts)')  
    ax.set_title(f'{tr.id} waveform')  
    ax.grid(True, color='#E6E4D9', linewidth=0.6)  
    ax.set_xlim(0, max(float(times[-1]), 1.0))  
    if p_time_utc:  
        p = UTCDateTime(p_time_utc)  
        offset = float(p - tr.stats.starttime)  
        if offset >= 0 and offset <= float(times[-1]):  
            ax.axvline(offset, color='#C03E35', linewidth=1.2, linestyle='--', label=f'P pick {_utc_text(p)}')  
            ax.legend(loc='upper right', frameon=False)  
    out = _resolve_path(out_png)  
    out.parent.mkdir(parents=True, exist_ok=True)  
    fig.tight_layout()  
    fig.savefig(str(out))  
    plt.close(fig)  
    return {'png': str(out_png)}


def verify_pick(mseed_path, channel_id, p_time_utc, sta=0.5, lta=10.0, thresh=3.5):
    """拾取自检：时间窗、SNR，与同台其它 Z 通道的一致性投票（多数一致才算通过）。"""
    tr = _read_channel(mseed_path, channel_id)
    sr = float(tr.stats.sampling_rate)
    p = UTCDateTime(p_time_utc)
    offset = float(p - tr.stats.starttime)
    dur = float(tr.stats.endtime - tr.stats.starttime)
    if offset < 0 or offset > dur:
        return {'ok': False, 'pick': _utc_text(p), 'channel': tr.id,
                'warnings': ['拾取时间不在数据时间窗内']}
    sample = int(offset * sr)
    work = tr.copy()
    work.detrend('linear')  # 与 pick_p 口径一致：先去趋势再算 SNR
    data = work.data.astype(float)
    snr = _compute_snr(data, sr, sample)
    warnings = []
    st = read(str(_resolve_path(mseed_path)))
    zchans = sorted({t.id for t in st if t.stats.channel.endswith('Z') and t.stats.channel[:2] in ('BH', 'HH')})
    picks = {}
    pick_snrs = {}
    for ch in zchans:
        try:
            r = pick_p(mseed_path, ch, sta=sta, lta=lta, thresh=thresh)
            picks[ch] = r['p_time_utc']
            pick_snrs[ch] = float(r['snr'])
        except Exception as exc:
            picks[ch] = 'error: %s' % exc
    agree = []
    diffs = []
    for ch, t in picks.items():
        if isinstance(t, str) and t.startswith('20'):
            try:
                d = float(UTCDateTime(t) - p)
                diffs.append(d)
                if abs(d) <= 5.0:
                    agree.append(ch)
            except Exception:
                pass
    spread = (max(diffs) - min(diffs)) if diffs else 0.0
    n_valid = len(diffs)
    agree_ratio = (len(agree) / n_valid) if n_valid else 1.0
    if n_valid >= 2 and agree_ratio < 0.5:
        warnings.append('只有 %d/%d 个 Z 通道与本次拾取相差 ≤5 秒（总离散 %.1f 秒），可能拾到了不同震相'
                        % (len(agree), n_valid, spread))
    eff_snr = snr
    if n_valid >= 2 and agree_ratio >= 0.5:
        agree_snrs = [pick_snrs[c] for c in agree if c in pick_snrs]
        if agree_snrs:
            eff_snr = max(agree_snrs)
    if eff_snr < 2.0:
        warnings.append('SNR 偏低（%.2f），初至可能不清晰' % eff_snr)
    return {'ok': len(warnings) == 0, 'pick': _utc_text(p), 'channel': tr.id,
            'snr': round(eff_snr, 3), 'snr_channel': round(snr, 3),
            'agree_channels': len(agree), 'n_z_channels': n_valid,
            'channel_picks': picks, 'spread_s': round(spread, 2), 'warnings': warnings}


def _aic_pick_array(data, sr, t0, t1):
    """AIC 拾取（Maeda 1985）：在 [t0, t1] 秒窗内取 AIC 最小点，返回采样点。"""
    x = np.asarray(data, dtype=float)
    x = x - np.mean(x)
    i0 = max(0, int(round(t0 * sr)))
    i1 = min(len(x), int(round(t1 * sr)))
    seg = x[i0:i1]
    n = len(seg)
    if n < 60:
        return i0
    c1 = np.cumsum(seg)
    c2 = np.cumsum(seg * seg)
    k = np.arange(10, n - 10)
    left_mean = c1[k - 1] / k
    left_var = c2[k - 1] / k - left_mean ** 2
    nr = n - k
    right_sum = c1[-1] - c1[k - 1]
    right_var = (c2[-1] - c2[k - 1]) / nr - (right_sum / nr) ** 2
    eps = 1e-12
    aic = k * np.log(np.maximum(left_var, eps)) + (nr - 1) * np.log(np.maximum(right_var, eps))
    return i0 + int(k[int(np.argmin(aic))])


def repick_consensus(mseed_path, channel_id='IU.MAJO.00.BHZ', thresholds=None):
    """共识重拾：全 Z 通道 × 多档 STA/LTA 阈值 × AIC，取中位数并统计票数与离散度。"""
    if thresholds is None:
        thresholds = [2.5, 3.5, 4.5]
    st = read(str(_resolve_path(mseed_path)))
    zchans = sorted({t.id for t in st if t.stats.channel.endswith('Z') and t.stats.channel[:2] in ('BH', 'HH')})
    if not zchans:
        raise ValueError('未找到 Z 通道（BH/HH）')
    candidates = []
    for ch in zchans:
        for th in thresholds:
            try:
                r = pick_p(mseed_path, ch, thresh=float(th))
                candidates.append({'channel': ch, 'method': 'sta_lta', 'thresh': float(th),
                                   'time': r['p_time_utc'], 'snr': r['snr']})
            except Exception as exc:
                candidates.append({'channel': ch, 'method': 'sta_lta', 'thresh': float(th), 'error': str(exc)})
    sta_times = [UTCDateTime(c['time']) for c in candidates if c.get('time')]
    if not sta_times:
        return {'ok': False, 'error': 'STA/LTA 没有给出任何候选'}
    sta_sorted = sorted(sta_times)
    sta_med = sta_sorted[len(sta_sorted) // 2]
    for ch in zchans:
        try:
            tr = _read_channel(mseed_path, ch)
            sr = float(tr.stats.sampling_rate)
            w = tr.copy()
            w.detrend('linear')
            t0 = max(0.0, float(sta_med - tr.stats.starttime) - 30.0)
            t1 = min(float(tr.stats.endtime - tr.stats.starttime), float(sta_med - tr.stats.starttime) + 30.0)
            s = _aic_pick_array(w.data, sr, t0, t1)
            pt = tr.stats.starttime + s / sr
            candidates.append({'channel': ch, 'method': 'aic', 'thresh': None,
                               'time': _utc_text(pt),
                               'snr': round(_compute_snr(w.data.astype(float), sr, s), 3)})
        except Exception as exc:
            candidates.append({'channel': ch, 'method': 'aic', 'thresh': None, 'error': str(exc)})
    all_t = sorted(UTCDateTime(c['time']) for c in candidates if c.get('time'))
    med = all_t[len(all_t) // 2]
    votes = sum(1 for t in all_t if abs(float(t - med)) <= 5.0)
    votes_1s = sum(1 for t in all_t if abs(float(t - med)) <= 1.0)
    spread = float(all_t[-1] - all_t[0])
    chan_med = {}
    for ch in zchans:
        ts = sorted(UTCDateTime(c['time']) for c in candidates if c.get('channel') == ch and c.get('time'))
        if ts:
            chan_med[ch] = _utc_text(ts[len(ts) // 2])
    tr = _read_channel(mseed_path, channel_id)
    w = tr.copy()
    w.detrend('linear')
    s = int((med - tr.stats.starttime) * float(tr.stats.sampling_rate))
    s = max(0, min(s, len(w.data) - 1))
    snr = _compute_snr(w.data.astype(float), float(tr.stats.sampling_rate), s)
    # 有效 SNR：共识时间 ±5 s 内各候选的 SNR 最大值（多通道取一致候选里最好的）
    agree_snrs = []
    for c in candidates:
        if c.get('time') and c.get('snr') is not None:
            try:
                if abs(float(UTCDateTime(c['time']) - med)) <= 5.0:
                    agree_snrs.append(float(c['snr']))
            except Exception:
                pass
    eff_snr = max(agree_snrs) if agree_snrs else snr
    return {'ok': True, 'p_time_utc': _utc_text(med), 'votes': votes, 'votes_1s': votes_1s,
            'n_candidates': len(all_t), 'spread_s': round(spread, 2),
            'snr': round(eff_snr, 3), 'snr_channel': round(snr, 3), 'channel_id': channel_id,
            'channel_medians': chan_med, 'candidates': candidates}


def read_sgy(sgy_path, max_shot_preview=12):
    """读 SEG-Y（单炮或多炮拼接）：返回道数、采样、格式、炮号与每炮道数、炮检距/坐标范围、文件头一致性检查。"""
    path = _resolve_path(sgy_path)
    if not path.exists():
        raise FileNotFoundError(f'找不到 SEG-Y 文件：{path}')
    b = path.read_bytes()
    if len(b) < 3600:
        raise ValueError('文件小于 3600 字节，不是有效 SEG-Y')
    bh = b[3200:3600]
    dt_us = struct.unpack_from('>h', bh, 16)[0]
    ns = struct.unpack_from('>h', bh, 20)[0]
    fmt = struct.unpack_from('>h', bh, 24)[0]
    bps = {1: 4, 2: 4, 3: 2, 5: 4, 8: 1}.get(fmt)
    if not bps or ns <= 0:
        raise ValueError('不支持的 SEG-Y 采样格式代码 %s（ns=%s）' % (fmt, ns))
    tlen = 240 + ns * bps
    ntr = (len(b) - 3600) // tlen
    rem = (len(b) - 3600) % tlen
    warnings = []
    if rem:
        warnings.append('文件长度不能按 3600+道数×(240+ns×%d) 整除，剩余 %d 字节' % (bps, rem))
    shots = {}
    offs, sxs, gxs = [], [], []
    dts, nss = set(), set()
    delay_vals = set()
    for i in range(ntr):
        o = 3600 + i * tlen
        h = b[o:o + 240]
        ffid = struct.unpack_from('>i', h, 8)[0]
        off = struct.unpack_from('>i', h, 36)[0]
        sx = struct.unpack_from('>i', h, 72)[0]
        gx = struct.unpack_from('>i', h, 80)[0]
        dts.add(struct.unpack_from('>h', h, 114)[0])
        nss.add(struct.unpack_from('>h', h, 116)[0])
        delay_vals.add(struct.unpack_from('>h', h, 108)[0])
        shots.setdefault(ffid, []).append(off)
        offs.append(off); sxs.append(sx); gxs.append(gx)
    shot_preview = [{'shot_id': ff, 'n_traces': len(v),
                     'offset_min': min(v), 'offset_max': max(v)}
                    for ff, v in list(shots.items())[:max_shot_preview]]
    if dts == {ns} and nss == {dt_us}:
        warnings.append('道头 dt/ns 与二进制头对调（道头 dt=%s µs 实为二进制 ns，道头 ns=%s 实为二进制 dt），按二进制头读取' % (sorted(dts)[0], sorted(nss)[0]))
    else:
        if len(dts) > 1 or dts - {0, dt_us}:
            warnings.append('道头 dt=%s µs 与二进制头 dt=%s µs 不一致（按二进制头读取）' % (sorted(dts)[:3], dt_us))
        if len(nss) > 1 or nss - {0, ns}:
            warnings.append('道头 ns=%s 与二进制头 ns=%s 不一致（按二进制头读取）' % (sorted(nss)[:3], ns))
    if len(delay_vals) == 1 and next(iter(delay_vals)) in (0,):
        pass
    return {
        'path': str(path.name), 'n_traces': ntr, 'n_samples': ns,
        'sample_interval_ms': round(dt_us / 1000.0, 3),
        'sampling_rate_hz': round(1e6 / dt_us, 2) if dt_us else None,
        'record_length_s': round(ns * dt_us / 1e6, 2) if dt_us else None,
        'data_format_code': fmt, 'file_size_mb': round(len(b) / 1e6, 2),
        'n_shots': len(shots), 'shots_preview': shot_preview,
        'traces_per_shot': sorted({len(v) for v in shots.values()}),
        'offset_range_m': [min(offs), max(offs)] if offs else None,
        'source_x_range': [min(sxs), max(sxs)] if sxs else None,
        'receiver_x_range': [min(gxs), max(gxs)] if gxs else None,
        'warnings': warnings,
    }


# ===== SEG-Y 初至拾取（大同实测野外数据用）=====

def _sgy_load_shot(sgy_path, shot_id=None):
    """读 SEG-Y 指定炮集（按炮检距排序），返回 (shot_id, offsets, data, sr, ns)。"""
    path = _resolve_path(sgy_path)
    if not path.exists():
        raise FileNotFoundError(f'找不到 SEG-Y 文件：{path}')
    b = path.read_bytes()
    if len(b) < 3600:
        raise ValueError('文件小于 3600 字节，不是有效 SEG-Y')
    bh = b[3200:3600]
    dt_us = struct.unpack_from('>h', bh, 16)[0]
    ns = struct.unpack_from('>h', bh, 20)[0]
    fmt = struct.unpack_from('>h', bh, 24)[0]
    bps = {1: 4, 2: 4, 3: 2, 5: 4, 8: 1}.get(fmt)
    if bps != 4 or fmt not in (1, 5) or ns <= 0 or dt_us <= 0:
        raise ValueError('SEG-Y 采样格式代码 %s 暂不支持（仅支持 IBM/IEEE float 4 字节）' % fmt)
    tlen = 240 + ns * bps
    ntr = (len(b) - 3600) // tlen
    heads = []
    for i in range(ntr):
        o = 3600 + i * tlen
        heads.append((struct.unpack_from('>i', b, o + 8)[0], struct.unpack_from('>i', b, o + 36)[0], i))
    ffids = sorted({h[0] for h in heads})
    if not ffids:
        raise ValueError('SEG-Y 中没有道')
    if shot_id is None:
        shot_id = ffids[0]
    if shot_id not in ffids:
        raise ValueError('未找到炮号 %s（可用炮号：%s）' % (shot_id, ffids[:12]))
    sel = sorted([(o, i) for f, o, i in heads if f == shot_id])
    data = np.empty((len(sel), ns), dtype=float)
    for k, (off, i) in enumerate(sel):
        o = 3600 + i * tlen + 240
        if fmt == 1:  # IBM float
            u = np.frombuffer(b[o:o + ns * 4], dtype='>u4').astype(np.uint64)
            sg = (u >> 31) & 1
            ex = ((u >> 24) & 0x7f).astype(np.int64)
            mn = (u & 0xffffff).astype(np.float64)
            d = mn / float(1 << 24) * np.power(16.0, ex - 64.0) * np.where(sg == 1, -1.0, 1.0)
        else:  # IEEE float
            d = np.frombuffer(b[o:o + ns * 4], dtype='>f4').astype(float)
        data[k] = d - np.mean(d)
    offsets = np.array([off for off, _ in sel], dtype=float)
    return shot_id, offsets, data, 1e6 / dt_us, ns


def _sgy_bandpass(data, sr, fmin=10.0, fmax=100.0):
    """零相位带通（4 阶 Butterworth），fmax 自动压到 0.45×Nyquist。"""
    import scipy.signal as ss
    fmax = min(float(fmax), 0.45 * sr / 2.0)
    fmin = max(0.1, float(fmin))
    if fmin >= fmax:
        return data.copy()
    b, a = ss.butter(4, [fmin / (sr / 2.0), fmax / (sr / 2.0)], btype='band')
    return ss.filtfilt(b, a, data, axis=1)


def _sgy_snr(x, sr, s):
    """拾取点 SNR：前 1 s RMS 噪声 vs 后 1 s 峰值。"""
    n = max(1, int(round(sr)))
    pre = x[max(0, s - n):s]
    post = x[s:min(len(x), s + n)]
    if len(pre) < 5 or len(post) < 5:
        return 0.0
    noise = max(float(np.sqrt(np.mean(pre ** 2))), 1e-12)
    return float(np.max(np.abs(post)) / noise)


def _sgy_aic_pick(x, sr, t_start=0.05, t_end=3.0):
    """单道 AIC 拾取（带通后），返回采样点。"""
    n = len(x)
    i0 = max(2, int(round(t_start * sr)))
    i1 = min(n, int(round(t_end * sr)))
    if i1 - i0 < 80:
        return i0
    seg = x[i0:i1] - np.mean(x[i0:i1])
    m = len(seg)
    k = np.arange(10, m - 10)
    c1 = np.cumsum(seg)
    c2 = np.cumsum(seg * seg)
    lv = c2[k - 1] / k - (c1[k - 1] / k) ** 2
    nr = m - k
    rs = c1[-1] - c1[k - 1]
    rv = (c2[-1] - c2[k - 1]) / nr - (rs / nr) ** 2
    aic = k * np.log(np.maximum(lv, 1e-12)) + (nr - 1) * np.log(np.maximum(rv, 1e-12))
    return i0 + int(k[int(np.argmin(aic))])


def pick_sgy(sgy_path, shot_id=None, out_file='out/sgy_picks.json'):
    """对 SEG-Y 某炮的每一道做 AIC 初至拾取（10–100 Hz 带通），结果存 JSON。"""
    shot_id, offsets, data, sr, ns = _sgy_load_shot(sgy_path, shot_id)
    bp = _sgy_bandpass(data, sr)
    dur = ns / sr
    t_end = min(dur, 3.0)
    picks = []
    for i in range(bp.shape[0]):
        s = _sgy_aic_pick(bp[i], sr, 0.05, t_end)
        picks.append({'trace': i, 'offset': float(offsets[i]), 'pick_s': round(s / sr, 3),
                      'snr': round(_sgy_snr(bp[i], sr, s), 2)})
    out = _resolve_path(out_file)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({'sgy_path': str(Path(sgy_path).name), 'shot_id': shot_id,
                               'method': 'aic', 'sr': sr, 'picks': picks}, ensure_ascii=False), encoding='utf-8')
    ps = np.array([p['pick_s'] for p in picks])
    sn = np.array([p['snr'] for p in picks])
    return {'shot_id': shot_id, 'n_traces': len(picks), 'picks_file': out_file,
            'pick_summary_s': {'min': round(float(ps.min()), 3), 'median': round(float(np.median(ps)), 3),
                               'max': round(float(ps.max()), 3)},
            'snr_median': round(float(np.median(sn)), 2),
            'n_weak_traces': int((sn < 1.5).sum()),
            'offset_range_m': [float(offsets.min()), float(offsets.max())]}


def _sgy_neighbor_dev(picks_s):
    """相邻道（±2 道）中位数偏差，返回数组（秒）。"""
    p = np.asarray(picks_s, dtype=float)
    dev = np.zeros_like(p)
    for i in range(len(p)):
        nb = np.concatenate([p[max(0, i - 2):i], p[i + 1:i + 3]])
        if len(nb):
            dev[i] = abs(p[i] - np.median(nb))
    return dev



def _sgy_moveout_check(offsets, picks_s, min_rho=0.5, max_mad=0.20, v_min=500.0, v_max=8000.0, min_traces=6):
    """全局走时趋势检查：按最小 |offset| 分成两翼，每翼检验 pick 与 |offset| 的 Spearman 相关、
    Theil-Sen 稳健斜率（视速度）与中位残差。返回 {'ok', 'wings': [...], 'warnings': [...]}。"""
    from scipy.stats import spearmanr, theilslopes
    off = np.asarray(offsets, dtype=float)
    ps = np.asarray(picks_s, dtype=float)
    ao = np.abs(off)
    iv = int(np.argmin(ao))
    wings = []
    warnings = []
    all_ok = True
    segments = [('左翼', np.arange(0, iv + 1)), ('右翼', np.arange(iv, len(ps)))]
    for name, idx in segments:
        if len(idx) < min_traces:
            continue
        x = ao[idx]
        t = ps[idx]
        try:
            rho = float(spearmanr(x, t).statistic)
        except Exception:
            rho = 0.0
        try:
            sl, ic, lo, hi = theilslopes(t, x)
        except Exception:
            sl, ic = 0.0, float(np.median(t))
        res = t - (sl * x + ic)
        mad = float(np.median(np.abs(res)))
        frac_bad = float(np.mean(np.abs(res) > 0.30))
        v = float(1.0 / sl) if sl > 0 else -1.0
        w_warn = []
        if rho < min_rho:
            w_warn.append('走时与 |offset| 相关性弱（rho=%.2f）' % rho)
        if sl <= 0:
            w_warn.append('走时未随 |offset| 增大（斜率为 %.5f s/m）' % sl)
        elif v < v_min or v > v_max:
            w_warn.append('视速度 %.0f m/s 超出合理范围 [%.0f, %.0f]' % (v, v_min, v_max))
        if mad > max_mad:
            w_warn.append('走时偏离稳健拟合线（中位残差 %.0f ms，%.0f%% 道 >300 ms）' % (mad * 1000, frac_bad * 100))
        w_ok = not w_warn
        if not w_ok:
            all_ok = False
            warnings.append('%s（%d 道）全局走时趋势不对：%s' % (name, len(idx), '；'.join(w_warn)))
        wings.append({'wing': name, 'n_traces': int(len(idx)), 'rho': round(rho, 2),
                      'apparent_velocity_m_s': round(v, 0), 'median_abs_dev_ms': round(mad * 1000, 1),
                      'frac_dev_gt_300ms': round(frac_bad, 2),
                      'abs_offset_range_m': [round(float(x.min()), 0), round(float(x.max()), 0)],
                      'pick_range_s': [round(float(t.min()), 2), round(float(t.max()), 2)], 'ok': w_ok})
    if not wings:
        warnings.append('道数不足以做全局走时趋势检查')
    return {'ok': all_ok and bool(wings), 'wings': wings, 'warnings': warnings}


def verify_sgy(sgy_path, shot_id=None, picks_file=None, tol_s=0.15, min_snr=1.5):
    """SEG-Y 拾取自检：时间窗、SNR、相邻道（±2 道）一致性。picks_file 缺省用 out/sgy_picks.json。"""
    if picks_file is None:
        picks_file = 'out/sgy_picks.json'
    pf = _resolve_path(picks_file)
    if not pf.exists():
        info = pick_sgy(sgy_path, shot_id, out_file=picks_file)
        shot_id = info['shot_id']
        pf = _resolve_path(picks_file)
    obj = json.loads(pf.read_text(encoding='utf-8'))
    picks = obj.get('picks') or []
    shot_id = obj.get('shot_id', shot_id)
    sr = float(obj.get('sr') or 0)
    ns = 0
    # 记录长度从文件头取
    path = _resolve_path(sgy_path)
    bb = path.read_bytes()
    bh = bb[3200:3600]
    dt_us = struct.unpack_from('>h', bh, 16)[0]
    ns = struct.unpack_from('>h', bh, 20)[0]
    dur = ns * dt_us / 1e6
    ps = np.array([p['pick_s'] for p in picks], dtype=float)
    sn = np.array([p.get('snr', 0.0) for p in picks], dtype=float)
    out_win = (ps <= 0.05) | (ps >= dur - 0.05)
    low_snr = sn < float(min_snr)
    dev = _sgy_neighbor_dev(ps)
    dev_flag = dev > float(tol_s)
    offsets_arr = np.array([p.get('offset', 0.0) for p in picks], dtype=float)
    trend = _sgy_moveout_check(offsets_arr, ps)
    n = len(picks)
    n_win = int(out_win.sum()); n_snr = int(low_snr.sum()); n_dev = int(dev_flag.sum())
    warnings = []
    if n_win:
        warnings.append('%d/%d 道拾取贴边或越界（>%.1f s 或 <0.05 s）' % (n_win, n, dur))
    if n_snr:
        warnings.append('%d/%d 道 SNR < %.2f（中位 SNR %.2f），弱道存在' % (n_snr, n, min_snr, float(np.median(sn))))
    if n_dev:
        warnings.append('%d/%d 道与相邻道（±2 道）中位数偏差 > %.0f ms（最大 %.0f ms），同相轴不连续'
                        % (n_dev, n, tol_s * 1000, float(dev.max() * 1000)))
    warnings.extend(trend['warnings'])
    agree_ratio = 1.0 - n_dev / max(1, n)
    ok = (n_win == 0) and (agree_ratio >= 0.8) and (float(np.median(sn)) >= float(min_snr)) and trend['ok']
    worst = sorted([{'trace': int(i), 'offset': float(offsets_arr[i]),
                    'pick_s': round(float(ps[i]), 3), 'dev_ms': round(float(dev[i] * 1000), 1)}
                   for i in range(n)], key=lambda x: -x['dev_ms'])[:8]
    return {'ok': bool(ok), 'shot_id': shot_id, 'n_traces': n, 'picks_file': str(picks_file),
            'agree_ratio': round(agree_ratio, 3), 'n_deviation': n_dev, 'n_low_snr': n_snr,
            'n_out_of_window': n_win, 'median_abs_dev_ms': round(float(np.median(dev) * 1000), 1),
            'max_abs_dev_ms': round(float(dev.max() * 1000), 1), 'median_snr': round(float(np.median(sn)), 2),
            'moveout_ok': bool(trend['ok']), 'wings': trend['wings'], 'worst_traces': worst,
            'warnings': warnings}


def repick_sgy_consensus(sgy_path, shot_id=None, out_file='out/sgy_picks_consensus.json'):
    """SEG-Y 共识重拾：每道 AIC + 多档 STA/LTA 阈值候选取中位数，再用相邻道中数修复离群道。"""
    from obspy.signal.trigger import recursive_sta_lta, trigger_onset
    shot_id, offsets, data, sr, ns = _sgy_load_shot(sgy_path, shot_id)
    bp = _sgy_bandpass(data, sr)
    dur = ns / sr
    t_end = min(dur, 3.0)
    n = bp.shape[0]
    picks = np.zeros(n)
    cand_counts = []
    for i in range(n):
        cands = []
        s = _sgy_aic_pick(bp[i], sr, 0.05, t_end)
        cands.append(s / sr)
        for th in (2.5, 3.5, 4.5):
            cft = recursive_sta_lta(bp[i], max(1, int(0.2 * sr)), max(2, int(2.0 * sr)))
            on = trigger_onset(cft, th, th * 0.5)
            if len(on):
                t0 = on[0, 0] / sr
                if 0.05 < t0 < dur - 0.05:
                    cands.append(float(t0))
        picks[i] = float(np.median(cands))
        cand_counts.append(len(cands))
    # 相邻道约束修复（2 遍）
    repaired = np.zeros(n, dtype=bool)
    for _ in range(2):
        for i in range(n):
            nb = np.concatenate([picks[max(0, i - 2):i], picks[i + 1:i + 3]])
            if len(nb) and abs(picks[i] - np.median(nb)) > 0.15:
                picks[i] = float(np.median(nb))
                repaired[i] = True
    out_picks = []
    for i in range(n):
        s = int(round(picks[i] * sr))
        out_picks.append({'trace': i, 'offset': float(offsets[i]), 'pick_s': round(float(picks[i]), 3),
                          'snr': round(_sgy_snr(bp[i], sr, s), 2),
                          'n_candidates': int(cand_counts[i]), 'repaired': bool(repaired[i])})
    out = _resolve_path(out_file)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({'sgy_path': str(Path(sgy_path).name), 'shot_id': shot_id,
                               'method': 'consensus(aic+stalts+neighbor)', 'sr': sr, 'picks': out_picks},
                              ensure_ascii=False), encoding='utf-8')
    return {'ok': True, 'shot_id': shot_id, 'n_traces': n, 'picks_file': out_file,
            'n_repaired': int(repaired.sum()),
            'pick_summary_s': {'min': round(float(picks.min()), 3),
                               'median': round(float(np.median(picks)), 3),
                               'max': round(float(picks.max()), 3)}}


def plot_sgy(sgy_path, shot_id=None, picks_file=None, out_png='out/sgy_gather.png'):
    """画带通后的 SEG-Y 炮集（灰度），叠加拾取曲线（红点）。"""
    shot_id, offsets, data, sr, ns = _sgy_load_shot(sgy_path, shot_id)
    bp = _sgy_bandpass(data, sr)
    pk = None
    if not picks_file:
        for cand in ('out/sgy_picks_consensus.json', 'out/sgy_picks.json'):
            if _resolve_path(cand).exists():
                picks_file = cand
                break
    if picks_file:
        pf = _resolve_path(picks_file)
        if pf.exists():
            obj = json.loads(pf.read_text(encoding='utf-8'))
            if obj.get('picks'):
                pk = np.array([p['pick_s'] for p in obj['picks']])
    fig, ax = plt.subplots(figsize=(10, 6), dpi=120)
    dur = ns / sr
    v = np.percentile(np.abs(bp), 99)
    ax.imshow(bp.T, aspect='auto', cmap='gray', vmin=-v, vmax=v,
              extent=[0, len(offsets), dur, 0])
    if pk is not None and len(pk) == len(offsets):
        ax.plot(np.arange(len(offsets)) + 0.5, pk, 'o', ms=2.5, color='#C03E35', label='pick')
        ax.legend(loc='lower right', frameon=False)
    ax.set_xlabel('Trace (sorted by offset)')
    ax.set_ylabel('Time (s)')
    ax.set_title('SEG-Y shot %s (bandpass)  n=%d' % (shot_id, len(offsets)))
    out = _resolve_path(out_png)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(str(out))
    plt.close(fig)
    return {'png': out_png, 'shot_id': shot_id, 'n_traces': len(offsets)}
