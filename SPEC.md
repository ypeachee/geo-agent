# SPEC：geo-agent v0 —— 地震波形小助手（工具调用型智能体）

## 目标
一个**最小可用**的地球物理数据处理智能体 demo：
用户用中文提一句任务 → 本地 LLM 规划并调用 Python 工具 → 出图 + 写报告。
**模型只负责“选工具、下判断”，不负责算数；所有数值由 Python 函数算。**

## 环境
- Python 3.14（`python` 命令），已装：obspy 1.5.2, numpy, matplotlib
- 本地 LLM：Ollama 在 `http://127.0.0.1:11434`，模型 `qwen3:8b-128k`（支持 tools）
- 数据：`data/tohoku_MAJO.mseed`（2011-03-11 日本东北 M9.1，台站 IU.MAJO，窗口 05:50:00–05:58:00 UTC，多通道）
- **不要联网下载任何东西**；**不要 git**；**不要用 PowerShell**（用 `python` 或 `cmd /c python` 跑命令）

## 要交付的文件（都在 D:\Projects\毕业\geo-agent 下）
1. `tools.py` —— 5 个工具函数，**每个都有 docstring 和明确返回 dict**：
   - `list_channels(mseed_path)` → `{"channels": ["IU.MAJO.10.HHZ", ...]}`（只列 HH? 和 BH? 通道即可）
   - `load_trace(mseed_path, channel_id)` → `{"channel":..., "sampling_rate":..., "npts":..., "starttime":..., "endtime":...}`
   - `bandpass_filter(mseed_path, channel_id, fmin, fmax, out_path)` → 过滤并存成 miniSEED，返回 `{"out_path":..., "fmin":..., "fmax":...}`
   - `pick_p(mseed_path, channel_id, sta=0.5, lta=10.0, thresh=3.5)` → 用 STA/LTA（`obspy.signal.trigger.recursive_sta_lta` + `trigger_onset`）找 P 初至，返回 `{"p_time_utc": "...", "snr": float, "sample": int}`
   - `plot_waveform(mseed_path, channel_id, out_png, p_time_utc=None)` → 画波形图（含 P 拾取竖线，若有），返回 `{"png": out_png}`
2. `agent.py` —— 工具调用循环：
   - 读 Ollama `/api/chat`（`stream: false`，tools 用 Ollama 格式；把 `think` 设成 `false` 免得模型只思考不调工具）
   - 最多 6 步；每步打印 `[step n] 调 tool(...)`；工具结果回填给模型
   - 模型最终给中文结论；把整段对话存 `out/log.json`
   - 最后生成 `out/report.md`（结论 + 关键数字 + 引用的图）
   - CLI：`python agent.py "<中文问题>"`，默认数据 `data/tohoku_MAJO.mseed`
3. `README.md` —— 怎么装、怎么跑、示例输出、已知限制（5 行以内）
4. `out/` —— 运行产物目录（跑一次留 1 张图 + report.md + log.json）

## 验收（必须自己跑通并打印结果）
```
python agent.py "帮我看看 data/tohoku_MAJO.mseed 里 P 波什么时候到，信噪比怎么样"
```
必须：不报错、生成 `out/report.md`、至少 1 张 png、log.json 里能看到 ≥2 次工具调用。
再跑一次只问"有哪些通道"也要能答。

## 风格约束
- tools.py 的数值处理全部用 obspy/numpy，别手写 FFT
- 输出里所有时间的写法统一 UTC（`2011-03-11T05:5x:xxZ`）
- 不要在代码里写死绝对路径：用 `Path(__file__).parent` 相对定位
- 代码注释中文，简洁
- 打印 DONE 表示完成
