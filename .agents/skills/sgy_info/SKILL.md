---
name: sgy_info
description: 读 SEG-Y 文件头与道头元数据：多少炮、每炮多少道、采样间隔、记录长度、炮检距/坐标范围，并检查文件头一致性（如道头 dt/ns 与二进制头对调）。用户问"这个 sgy 有多少炮/道/采样间隔/记录多长/文件头有没有问题"时使用。
---

# sgy_info —— SEG-Y 元数据与文件头检查

## 怎么跑（项目根目录 geo-agent）

```bash
python .agents/skills/sgy_info/run.py --sgy data/LG2D-db-shot.sgy
```

输出一行 JSON：`path, n_traces, n_samples, sample_interval_ms, sampling_rate_hz, record_length_s, data_format_code, n_shots, shots_preview, traces_per_shot, offset_range_m, source_x_range, receiver_x_range, warnings`。

## 拿到 JSON 后怎么回答

用中文简洁转述：总道数、炮数 × 每炮道数、采样间隔（ms/Hz）、记录长度、炮检距范围、坐标范围（若有）；**warnings 里每一条都要转述**（例如"道头 dt/ns 与二进制头对调，按二进制头读取"）。
所有数字只能来自 JSON，不要估算；如果 warnings 提示头段不一致，要明确告诉操作者"其他软件若按道头读取会读错采样"。
