---
name: noise_xcorr
description: 被动源背景噪声互相关（ambient noise cross-correlation）：输入两台站同时段的连续波形 miniSEED，带通、按小时分窗、逐窗互相关并叠加，输出互相关 PNG 与峰值滞后 JSON。用户提到"背景噪声互相关/噪声互相关/被动源/经验格林函数/两 station 互相关"时使用本 skill。
---

# noise_xcorr —— 背景噪声互相关

本 skill 目录（相对项目根目录）：`.agents/skills/noise_xcorr/`，内含 `run.py`。

## 怎么跑

在项目根目录（geo-agent）执行：

```bash
python .agents/skills/noise_xcorr/run.py --sta1 data/IU_MAJO_LHZ_30d.mseed --sta2 data/IU_INCN_LHZ_30d.mseed --outdir "D:/Projects/毕业/geo-agent/out/pi_xcorr" --fmin 0.05 --fmax 0.2 --window 3600 --maxlag 600
```

注意：`--outdir` 若给相对路径会落到本 skill 目录下（run.py 以脚本所在目录为基准），所以**始终传绝对路径**（如 `D:/Projects/毕业/geo-agent/out/<子目录>`）。

参数（全部有默认值，可只传 `--sta1` `--sta2` `--outdir`）：
- `--sta1` / `--sta2`：两台站的 miniSEED 文件路径（同一时段、同一采样率）
- `--outdir`：输出目录（默认 out）
- `--fmin` / `--fmax`：带通频带 Hz（默认 0.05 / 0.2）
- `--window`：分窗秒数（默认 3600）
- `--maxlag`：最大滞后秒数（默认 600）

运行结束 stdout 最后一行是 JSON：`sta1, sta2, fmin_hz, fmax_hz, window_s, n_windows, maxlag_s, peak_lag_s, png`。把 JSON 里的数字如实转述给用户，并指出生成的 PNG 路径。

## 结果解读与限制（必须如实告诉用户）

- 数据至少要几周，1 天的互相关基本是噪声；
- 长周期 LHZ（1 sps）受气压/倾斜噪声影响，峰值可能不干净；短周期 HHZ/BHZ 更好；
- `peak_lag_s` 只是最大绝对振幅的滞后，不等于经过相位识别/频散分析的速度测量，只能说"峰值滞后"；
- 本 skill 不查台站坐标，不能自动给出台间距或群速度。

## 数据

- 仓库自带 30 天样例：`data/IU_MAJO_LHZ_30d.mseed`、`data/IU_INCN_LHZ_30d.mseed`（IRIS/EarthScope，2025-06-01 起，LHZ 1 sps）；
- 下载脚本：`fetch_multi.py`（同目录）。
