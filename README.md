# geo-agent 地震波形小助手（v1）

> English README: [README.en.md](README.en.md) ｜ Pi package: `geo-seismic-skills` (see bottom section)

## 别人自己电脑跑（三步）
1. 装 Python 3.10+（Windows 勾选 Add python.exe to PATH）；
2. 双击 `start_web.bat`（首次自动 `pip install -r requirements.txt` 并打开浏览器 http://127.0.0.1:8770/）；
3. 右上角「设置」填自己的 API Key，点「测试连接」→ 直接用。支持换别家模型：服务商下拉有 DeepSeek / OpenAI / 通义千问 / Kimi / GLM / SiliconFlow / OpenRouter / 本地 Ollama / 任意 OpenAI 兼容接口（填 Base URL + 模型名即可）；Key 存于 `~/.geo-agent/config.json`（按 Base URL 分别保存）。需要所选模型支持 function calling（工具调用）。

不需要装 Pi / Node；`.agents/skills/` 仍保持 Pi 兼容的 SKILL.md + run.py 格式，两边都能用。示例数据：`python data/fetch.py`（miniSEED）或直接上传本地文件。


安装：Python 3.14，执行 `pip install obspy numpy matplotlib`；确保 Ollama 已运行 `qwen3:8b-128k` 模型。
运行：`python agent.py <中文问题>`，例如 `python agent.py "有哪些通道"`；加 `--gate` 开启「阶段闸门」（每完成一个阶段按 Enter 继续，输入 n 停止）。
示例输出：`[step 1] 调 pick_p(...)`；报告结论含 P 波 UTC 时间与 SNR，`out/` 下有 `report.md`、`log.json` 和 png。

## 流程（v1 新增，参考 GeoAgent 线上系统）
- **十二工具**：`read_sgy`（SEG-Y 头/几何与一致性检查）/ `list_channels` / `load_trace` / `bandpass_filter` / `pick_p` / `verify_pick` / `plot_waveform` / `repick_consensus` / `pick_sgy`（逐道 AIC 初至拾取）/ `verify_sgy`（时间窗+SNR+相邻道一致性）/ `repick_sgy_consensus`（AIC+多档 STA/LTA + 邻道中数修复）/ `plot_sgy`
- **SEG-Y 元数据**：`python agent.py "data/LG2D-db-shot.sgy 有多少炮、每炮多少道、采样间隔和记录长度是多少？"`（已带 `data/LG2D-db-shot.sgy`、`data/LG2D-871303-shot.sgy` 两个大同实测文件）
- **SEG-Y 初至拾取**：`python agent.py "data/LG2D-871303-shot.sgy 第 58 炮做初至拾取，质量怎么样？"` → read_sgy → pick_sgy → verify_sgy（失败）→ repick_sgy_consensus（修复 37/120 道）→ verify_sgy（通过，一致率 0.992）→ plot_sgy；产物 `out/sgy_picks.json`、`out/sgy_picks_consensus.json`、`out/sgy_gather.png`
- **SEG-Y 全局走时趋势检查**（`verify_sgy` 第二类判据）：按最小 |offset| 分左右翼，查 Spearman 相关（≥0.5）、Theil-Sen 视速度（500–8000 m/s）、中位残差（≤200 ms）。shot 58 重拾后邻道一致率 0.992 但两翼趋势不过（左翼中位残差 435 ms、右翼 rho 0.02）→ `ok=false`，模型结论改为「自动重拾未通过，建议人工复核」。
- **拾取—自检—重拾闭环**：`pick_p` → `verify_pick`（不通过时）→ `repick_consensus`（全 Z 通道 × 阈值 2.5/3.5/4.5 × STA/LTA+AIC 候选取中位数、投票）→ 再次 `verify_pick`；仍不通过则在结论中写「建议人工复核」。
- **结论必须带专业分析**：系统提示第 11 条要求 SEG-Y 拾取回答固定 5 节（数据与任务 / 拾取结果 / 质检发现 / 原因分析〔推断标“推测”〕/ 给操作者的建议 + 结论行），无论通过与否都给出可判断依据；`verify_sgy` 返回 `wings`（各翼 rho、视速度、中位残差、|offset| 范围）与 `worst_traces`（偏离最大的道号/偏移/偏差 ms）供模型引用。
- **阶段约束**：初至拾取 → 自检 →（未过时的）共识重拾 → 复检 → 出图；每个阶段有必调工具；模型提前给结论会被提示重试，最多 3 次，超限记入 `log.json` 的 `stage_failures`。
- **参数归属**：`pick_p` 的 `sta=0.5`、`lta=10.0` 固定，模型改了会被丢弃（`model_locked`，记入 `log.json` 的 `param_locks`）；`thresh` 允许在 2.5–6.0 内调整，越界截断；`verify_pick` 参数固定。
- **日志**：`out/log.json` 含 `stages`、`param_locks`、`stage_failures`、`gate_mode`、全部对话与工具事件。
- 已知限制：仅处理本地 miniSEED；STA/LTA 拾取受参数影响；多通道多数一致才判通过（≥50% 通道在 ±5 s 内，且一致通道最高 SNR≥2）。

## 方案 A：逐点初至概率（confidence.py，2026-12 新增）
- 数据：`python data/fetch_events.py --events 24 --per-event 6` → `data/events/`（USGS ComCat 目录 P 到时 + EarthScope AK 台网 BHZ/HHZ 波形；25 事件、148 道、震中距 100–900 km）；`python data/fetch_aux.py` 补抓同台辅助 Z 通道（本数据集为 BNZ/HNZ 强震动通道，75/148 道）
- 评估：`python run_confidence.py` → `out/confidence_report.md`、`confidence_loo.json`、`confidence_model.json`、`confidence_example.png`、`confidence_roc_cal.png`
- 方法：2–15 Hz 带通 → 8 个特征（SNR5、SNR1、STA/LTA 对数值、AIC 显著度、TauP 理论 P 先验、跨通道 `cc_snr1_min`/`cc_cft_min`、`has_cc`）→ 逻辑回归逐点概率 p(t) → 峰值拾取；验证按事件留一（25 折）
- 结果（|误差| ≤ 1 s 记成功）：逐点概率 76.4%（自然先验）/ 78.4%（类别平衡）vs 无跨通道 74.3%、滤波 AIC 66.2%、TauP 59.5%、现 STA/LTA 10.1%；逐点 AUROC 0.982
- 三态（自然先验峰值得分）：p≥0.5 接受（69 道，94.2% 准）｜0.3–0.5 重拾（38 道，68.4%）｜<0.3 人工（41 道，53.7%）
- 跨通道消融：整体 +2.1 个点，但在 75 道有辅助通道子集上 77.3%→77.3%（无增益）；辅助通道全是强震动 BNZ/HNZ，灵敏度不如 BHZ；`cc_agree`（与辅助 AIC 拾取吻合度）试过不进模型（会降到 73.0%），但作为置信度有区分力（吻合 86.4% vs 不吻合 64.5%）
- 依赖：`scikit-learn`、`scipy`；搜索窗目前用目录 P 居中（±[15,50] s），部署时应改成 TauP 预测窗

## 审阅页 + SUGAR 对照（2026-12-27 新增）
- `make_review_viewer.py` → `out/review_viewer.html`（单文件 2.8 MB，离线可开）：左台站地图（绿=拾取成功≤1 s、红=失败、★=当前、蓝叉=震中），右波形（2–15 Hz 带通，黑虚线=目录 P、蓝点线=TauP、橙实线=拾取）与逐点概率 p(t)（绿/红虚线=0.5/0.3 三态阈值）；顶部下拉切事件 + 滑块切台站，概率用留一模型与报告一致
  - 需 bokeh 2.4：`D:/Projects/SUGAR/.venv/Scripts/python.exe make_review_viewer.py`（沿用 SUGAR 的 py3.11 venv）
- `make_sugar_feature_table.py` → `out/sugar_features.csv`（302 行）、`out/sugar_features_vs_confidence.md`：SUGAR（ccp137/SUGAR）302 维特征清单与 confidence.py 8 个特征逐一对上，结论=整窗常量必须滚动化才能进逐点模型
- `exp_sugar_rolling.py`：把峰度/偏度滚动窗特征加进 LOO 的实测——基线 76.4%，+skew_diff 78.4%（+3 道，噪声量级，待扩数据复验），详见 out/sugar_features_vs_confidence.md

## 作为 Pi package 安装（2026-12-28）
- 根目录已放 `package.json`（name `geo-seismic-skills`，keywords 含 `pi-package`，`pi.skills` → `.agents/skills`），四个 skill 即包内容。
- 本机已 `pi install .`，`pi list` 显示 `D:\Projects\毕业\geo-agent`；改 skill 后 `/reload` 热加载。
- 给别人/给老师演示：拷目录后 `pi install <路径>`；以后推到 GitHub 可 `pi install git:github.com/<user>/geo-agent` 或发 npm `pi install npm:geo-seismic-skills`。

## Web 界面（GeoAgent 风格，2026-12-28）
- 启动：`python web/server.py` → http://127.0.0.1:8770/
- 左侧：模式切换（标准/技能/工具）、技能与内置工具列表（自动扫描 `.agents/skills` 与 `skills/`）、搜索、上传文件、重置对话、模型选择；右侧：欢迎示例、流式对话、工具调用卡片、5 节专业分析、结果出图。
- 新增技能：在 `.agents/skills/<名字>/` 放 `SKILL.md` + `run.py`，刷新页面左侧自动多一项，Pi 也会自动路由；不需要改 web 代码。

- 2026-12-28 新增：技能管理（网页上传 skill zip → 校验 → 装到 .agents/skills/，可删除，旧版备份到 .skill_backups/）；历史对话抽屉（读 ~/.pi/agent/sessions 的 web_* 会话，点开可续聊）；每轮运行自动归档到 out/web_runs/*.json|md；顶栏「导出报告」下载单页 HTML（内嵌图片、可打印）；工具调用行点击展开参数与结果。

## 打包成 exe（给别人用、不给源码）——2026-12-28
- 构建（本机，Python 3.10+）：`python build_exe.py` → 产物 `dist/geo-agent/`（整文件夹约 840 MB，含 Python 运行时与 obspy/matplotlib，不需要对方装 Python/Pi）。
- 分发：把整个 `dist/geo-agent/` 文件夹拷给对方，双击 `geo-agent.exe`（自动打开 http://127.0.0.1:8770/）。
- 首次运行：资源释放到 `%USERPROFILE%\geo-agent\`（`web/`、`.agents/skills/`、`data/uploads/`、`out/web_runs/`）；API Key 仍在 `%USERPROFILE%\.geo-agent\config.json`（点「设置」填自己的 Key）。
- exe 里 `server.py` / `tools.py` 已编译进 PYZ 字节码包（不是明文 .py）；`.agents/skills/*` 的 SKILL.md 与 run.py 是运行时释放的数据文件（明文，便于技能管理）；`--collect-all obspy/matplotlib` 会把这两个库的 .py 源文件放进 `_internal/`。**这是防随手看源码，不是防逆向**——要真正保密就走云端服务（只给浏览器入口）。
- 已知坑（已处理）：frozen 下启动先 `chdir(_MEIPASS)` 否则 obspy.imaging.cm 找不到 `viridis` 色表；`tools.py` 的 BASE_DIR 用环境变量 `GEO_AGENT_ROOT` 指到工作目录，相对路径才能解析到 `%USERPROFILE%\geo-agent\data\...`。
