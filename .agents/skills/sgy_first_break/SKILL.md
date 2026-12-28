---
name: sgy_first_break
description: 对 SEG-Y 炮集做初至拾取并质检（拾取→自检→未通过则共识重拾→复检→出图）。用户要求"SEG-Y/单炮/炮集 拾初至、初至拾取、检查拾取质量"时使用。
---

# sgy_first_break —— SEG-Y 炮集初至拾取 + 自检—重拾闭环

脚本：`.agents/skills/sgy_first_break/run.py`（内部调用项目 `tools.py` 的 `read_sgy / pick_sgy / verify_sgy / repick_sgy_consensus / plot_sgy`；所有数值由 Python 计算）。

## 怎么跑

在项目根目录（geo-agent）执行：

```bash
python .agents/skills/sgy_first_break/run.py --sgy data/LG2D-871303-shot.sgy --shot_id 58
```

- `--sgy`：SEG-Y 相对项目根或绝对路径
- `--shot_id`：炮号；省略 = 文件第一炮
- 输出：stdout 最后一行 JSON（data / pick / verify_initial / repick / verify_final / verdict / plot_png），并写 `out/sgy_picks.json`、可能写 `out/sgy_picks_consensus.json`，出图 `out/sgy_gather.png`。

## 拿到 JSON 后必须给用户写"专业分析"（固定 5 节 + 结论行）

无论通过与否都要写，给操作者判断的依靠；**所有数字必须来自 JSON，不得编造**：
1. **数据与任务**：文件、炮号、道数（每炮道数）、采样间隔、记录长、炮检距范围；若 `header_warnings` 非空要转述（如道头 dt/ns 与二进制头对调）。
2. **拾取结果**：初至中位/范围（s）、SNR 中位、弱道数。
3. **质检发现**：初始自检 ok、agree_ratio、偏离道数、最大偏差；分翼走时（左/右翼各自 n、|offset| 范围、rho、视速度、中位残差、是否通过）；`worst_traces` 中偏离最大的几道（道号、offset、偏差 ms）；如果重拾了，写修复道数、复检结果。
4. **原因分析**：基于上述数字推断可能原因（如弱道多、某翼整段跟错同相轴、视速度不合理、线性干扰），推断处标注"推测"；不要写没有依据的判断。
5. **给操作者的建议**：要复核的偏移段/道号、可尝试的参数调整（频带、搜索窗）、剩余风险；即使通过也写剩余风险。
最后一行写结论：`结论：通过` 或 `结论：未通过，建议人工复核`。

## 限制（如实说）
- 拾取是 AIC（10–100 Hz 带通）+ 共识重拾（AIC + STA/LTA 多阈值 + 邻道中数修复）；野外记录没有真值，质检是一致性/合理性检查（邻道 ±2 道偏差 >150 ms、分翼走时趋势），不是真值检验。
- 判断阈值：一致道比例 ≥0.8、中位 SNR ≥1.5、走时趋势（rho≥0.5、视速度 500–8000 m/s、中位残差 ≤200 ms）。
