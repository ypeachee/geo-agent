---
name: noise_xcorr
description: 被动源背景噪声互相关：输入两个台站的连续波形，带通、分窗、逐窗互相关并叠加，输出互相关图 PNG 和峰值滞后 JSON。用于求两台站间的经验格林函数（Rayleigh 波群速度等）。
entry: run.py
triggers: [互相关, 噪声, xcorr, 被动源]
params:
  - name: sta1
    type: string
    description: 台站1的连续波形文件（miniSEED，绝对路径或相对 geo-agent 根目录），默认 data/IU_MAJO_LHZ_30d.mseed
    required: true
  - name: sta2
    type: string
    description: 台站2的连续波形文件（miniSEED，与 sta1 同时段、同采样率），默认 data/IU_INCN_LHZ_30d.mseed
    required: true
  - name: outdir
    type: string
    description: 输出目录（默认 out），结果为 noise_xcorr.png 与峰值信息
  - name: fmin
    type: number
    description: 带通下限（Hz），默认 0.05
  - name: fmax
    type: number
    description: 带通上限（Hz），默认 0.2
  - name: window
    type: number
    description: 分窗长度（秒），默认 3600
  - name: maxlag
    type: number
    description: 最大滞后（秒），默认 600
---

# noise_xcorr —— 背景噪声互相关（被动源）

## 干什么

对两个台站的连续波形做背景噪声互相关（ambient noise cross-correlation）：

1. 读 miniSEED，合并、去趋势；
2. 带通滤波（默认 0.05–0.2 Hz）；
3. 按 1 小时分窗，逐窗去均值、归一化；
4. 逐窗互相关并叠加（720 个窗约 2 秒）；
5. 输出归一化互相关曲线图与峰值滞后。

## 怎么用

```bash
python run.py --sta1 data/IU_MAJO_LHZ_30d.mseed --sta2 data/IU_INCN_LHZ_30d.mseed --outdir out30
```

输出（stdout 最后一行 JSON）：

```json
{"sta1": "IU.MAJO.00.LHZ", "sta2": "IU.INCN.00.LHZ", "fmin_hz": 0.05, "fmax_hz": 0.2,
 "window_s": 3600.0, "n_windows": 720, "maxlag_s": 600.0, "peak_lag_s": 225.0, "png": "…/out30/noise_xcorr.png"}
```

## 限制（要如实告诉用户）

- 数据至少 **几周**，1 天数据的互相关基本是噪声；
- 长周期（LHZ，1 sps）受气压/倾斜噪声影响大，峰值可能不干净；短周期台站（HHZ/ BHZ）效果更好；
- 峰值只是"最大绝对振幅的滞后"，**不是**经过相位识别与频散分析的速度测量；
- 台站间距、方位需要用台站坐标另算（本 skill 不查元数据）。

## 数据

- 仓库已带 30 天样例：`data/IU_MAJO_LHZ_30d.mseed`、`data/IU_INCN_LHZ_30d.mseed`（IRIS/EarthScope，IU 台网，2025-06-01 起 30 天，LHZ 1 sps）；
- 可用 `fetch_multi.py` 重新下载。
