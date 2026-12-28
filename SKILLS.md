# geo-agent skill 框架说明（2026-12-28）

把原来「工具写死在 agent.py 里」的 demo，改成 **skill 可插拔**：skills/ 下每个目录 = 一个 skill，加一份 SKILL.md 就自动变成模型能调用的工具，不用改 agent.py。

## 目录

```
geo-agent/
├─ agent.py              模型循环（Ollama /api/chat + tool_calls），tools = 内置工具 + skills
├─ skillhub.py           扫描 skills/*/SKILL.md → 生成 function schema → 执行 run.py
├─ tools.py              内置工具（list_channels / pick_p / verify_pick / …）
├─ data/                 样例数据（含 30 天 LHZ：IU_MAJO / IU_INCN）
└─ skills/
   └─ noise_xcorr/       我们自己的第一个 skill（被动源：背景噪声互相关）
      ├─ SKILL.md        front matter：name / description / entry / triggers / params
      ├─ run.py          处理脚本：stdin 之外的参数走 --key value，stdout 最后一行 JSON
      ├─ fetch_data.py   下载 1 天 LHZ
      ├─ fetch_multi.py  下载 30 天 LHZ
      └─ out30/          结果（noise_xcorr.png）
```

## 怎么跑

```bash
cd D:\Projects\毕业\geo-agent
python agent.py "用噪声互相关处理 MAJO 和 INCN 两个台站的 30 天数据，给出互相关峰值"
```

实测（2026-12-28）：

```
[step 1] 调 noise_xcorr({..., "sta1": "data/IU_MAJO_LHZ_30d.mseed", "sta2": "data/IU_INCN_LHZ_30d.mseed", ...})
→ 噪声互相关处理完成，互相关峰值滞后时间为 31 秒，结果已保存在 out/noise_xcorr.png。
```

不经过模型、直接测 skill：

```bash
python -c "import skillhub; print(skillhub.run_skill('noise_xcorr', {'sta1':'data/IU_MAJO_LHZ_30d.mseed','sta2':'data/IU_INCN_LHZ_30d.mseed'}))"
```

## 加一个 skill（3 步）

1. 建目录 `skills/<名字>/`
2. 写 `SKILL.md`：front matter 必须有 `name / description / entry / params`，可加 `triggers`（问题里出现这些词就让 agent 必调它）
3. 写 `run.py`（或别的脚本）：参数 `--key value`，stdout 最后一行打印 JSON

示例 front matter：

```yaml
---
name: noise_xcorr
description: 一句话说明干什么、输出什么
entry: run.py
triggers: [互相关, 噪声, xcorr, 被动源]
params:
  - name: sta1
    type: string
    description: 台站1的波形文件
    required: true
  - name: fmin
    type: number
    description: 带通下限 Hz
---
```

## 老师的代码来了怎么接

**不改 agent.py**：新建 `skills/<老师代码名>/`，写一个 `SKILL.md`（说明输入输出），再写一个 `run.py` 把老师的代码 CLI 包装一下（参数进来 → 调老师的函数 → 把结果路径/JSON 打到 stdout）。

如果老师的代码是 Python 模块（不是命令行），`run.py` 里 `import` 它直接调就行。

## 没有 skill 时也能跑

- `skillhub.discover()` 没有 skill 时返回 `[]`，agent 自动退化为只有内置 12 个工具（list_channels / pick_p / verify_pick / pick_sgy / …），原有流程（P 波拾取、SEG-Y、自检）照常。
- 实测：把 `SKILLS_DIR` 指到不存在的目录 → `discover()` 返回 `[]`，不报错。

## 模型

- 现在 agent.py 里是本地 Ollama（`qwen3:8b-128k`，127.0.0.1:11434），**只用于验证链路**；
- 老师的意思是不必用本地大模型：换 Pi 自带模型 / 云端 API 时，只需把 `_call_ollama()` 换成 OpenAI 兼容的 `POST /v1/chat/completions`（`tools` 字段同 schema），其余代码不变。

## 已知限制（要写进论文的「失败边界」）

- noise_xcorr 用 30 天 LHZ（1 sps）长周期数据的互相关峰值不干净（长周期受倾斜/气压噪声影响），0.05–0.2 Hz 时 peak 31 s，0.05–0.1 Hz 时 225 s——**不是一个稳定的 Rayleigh 波到时**；要写清楚"这是方法演示，不是可靠速度测量"。
- 没有做频散分析、没有台站坐标距离校正、没有 snr/时移校正。
- skill 执行超时 1800 s；参数校验只靠 JSON schema，不做物理范围检查（例如 fmin<fmax）。


## Pi 可用的 skill（.agents/skills/，2026-12-28 新增）

Pi coding agent（deepseek）自动发现 `.agents/skills/<名>/SKILL.md`，可直接在 Pi / Pi Web 里用，不依赖 `skillhub.py`：

| skill | 做什么 | 跑法（项目根目录） |
|---|---|---|
| `noise_xcorr` | 被动源背景噪声互相关 | `python .agents/skills/noise_xcorr/run.py --sta1 ... --sta2 ... --outdir <绝对路径>` |
| `sgy_info` | SEG-Y 元数据/文件头一致性 | `python .agents/skills/sgy_info/run.py --sgy data/LG2D-db-shot.sgy` |
| `sgy_first_break` | SEG-Y 初至拾取 + 自检—重拾 + 5 节专业分析 | `python .agents/skills/sgy_first_break/run.py --sgy data/LG2D-871303-shot.sgy --shot_id 58` |
| `miniseed_first_break` | miniSEED P 波拾取 + 自检—重拾 + 5 节专业分析 | `python .agents/skills/miniseed_first_break/run.py --mseed data/tohoku_MAJO.mseed` |

从 Hermes 调 Pi：`python C:/Users/黄涛/bin/pi_run.py --cwd D:/Projects/毕业/geo-agent --session-id geoagent-main --prompt "..."`
