---
name: miniseed_first_break
description: 对 miniSEED 台站波形做 P 波初至拾取并质检（pick_p→verify_pick→未过则共识重拾→复检→出图）。用户提"miniSEED/台站波形/波形里 P 波什么时候到、初至拾取、信噪比"时使用。
---

# miniseed_first_break —— miniSEED P 波拾取 + 自检—重拾闭环

脚本：`.agents/skills/miniseed_first_break/run.py`（调用项目 `tools.py` 的 `list_channels / load_trace / pick_p / verify_pick / repick_consensus / plot_waveform`；数值全部由 Python 计算）。

## 怎么跑（项目根目录 geo-agent）

```bash
python .agents/skills/miniseed_first_break/run.py --mseed data/tohoku_MAJO.mseed --channel IU.MAJO.00.BHZ --outdir "D:/Projects/毕业/geo-agent/out"
```

- `--mseed`：miniSEED 相对项目根或绝对路径；`--channel`：完整通道号，缺省 IU.MAJO.00.BHZ；`--outdir` 用绝对路径。
- 输出：stdout 最后一行 JSON（data / pick_initial / verify_initial / repick / verify_final / final_pick_utc / plot_png / verdict），并在 outdir 写 `miniseed_pick_result.json` 与 `p_waveform.png`。

## 拿到 JSON 后必须写"专业分析"（固定 5 节 + 结论行）

无论通过与否都写，**所有数字必须来自 JSON**：
1. **数据与任务**：文件、通道、采样率、点数、UTC 起止、可用通道数。
2. **拾取结果**：初拾时间（UTC）、SNR；若重拾了写共识时间、票数 votes/n_candidates、±1 s 内票数、离散度、各通道中位拾取。
3. **质检发现**：初检 ok、有效 SNR、агree_channels/n_z_channels、spread_s、warnings；复检同样逐项给。
4. **原因分析**：基于数字推断（如某通道比另两个晚 12 s 可能拾到不同震相；SNR 偏低），推断处标"推测"。
5. **给操作者的建议**：是否可用、需复核哪个通道/时间段、可试的频带或阈值；即使通过也写剩余风险（如单台、无真值、多通道一致性只是合理性检查）。
最后一行：`结论：通过` 或 `结论：未通过，建议人工复核`。

## 限制（如实说）
- 质检是合理性/一致性检查：时间窗、SNR、多 Z 通道投票（≥50% 通道在 ±5 s 内，一致通道取最大 SNR）；不是真值检验。
- STA/LTA 参数固定 sta=0.5 s、lta=10 s、thresh=3.5；重拾 = 全部 Z 通道 × 阈值(2.5/3.5/4.5) ×（STA/LTA + AIC）候选取中位数。
