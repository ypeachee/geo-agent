# -*- coding: utf-8 -*-
"""导出 SUGAR（ccp137/SUGAR, 01_apply_ann.py）302 维特征清单，并与 geo-agent/confidence.py 对照。

只读本地已克隆的 D:/Projects/SUGAR，不联网。
输出：out/sugar_features.csv（302 行）、out/sugar_features_vs_confidence.md
"""
from pathlib import Path
import csv

OUT = Path(__file__).resolve().parent / "out"
OUT.mkdir(exist_ok=True)

STATS = [
    ("abs_energy", "窗内振幅平方和 Σx²（绝对能量）"),
    ("abs_sum_of_changes", "Σ|Δx|（总变化量，高频粗糙度）"),
    ("kurtosis", "峰度（尖峰/重尾程度）"),
    ("length", "窗内采样点数（常数，无信息）"),
    ("maximum", "最大值"),
    ("mean", "均值"),
    ("mean_abs_change", "平均 |Δx|"),
    ("mean_change", "平均 Δx（≈0）"),
    ("median", "中位数"),
    ("minimum", "最小值"),
    ("skewness", "偏度"),
    ("std", "标准差"),
    ("sum_values", "求和（≈0）"),
    ("quantile_90", "分位差 q95−q5"),
    ("quantile_80", "分位差 q90−q10"),
    ("quantile_70", "分位差 q85−q15"),
    ("quantile_60", "分位差 q80−q20"),
    ("quantile_50", "分位差 q75−q25（≈IQR）"),
    ("quantile_40", "分位差 q70−q30"),
    ("quantile_30", "分位差 q65−q35"),
    ("quantile_20", "分位差 q60−q40"),
    ("quantile_10", "分位差 q55−q45"),
]
DIVIDE = ["abs_energy", "skewness", "kurtosis", "maximum", "mean", "median", "minimum", "std"] + \
         ["quantile_%d" % q for q in (10, 20, 30, 40, 50, 60, 70, 80, 90)]

# 每个统计量对我们 confidence.py（8 个 ACTIVE_FEATURES）的关系
MAP = {
    "abs_energy": ("log_snr5 / log_snr1", "同源：能量比。SUGAR 用整窗，我们逐点滚动", "可借（多统计量比）"),
    "abs_sum_of_changes": ("无", "高频粗糙度，我们没有", "候选（需滚动化）"),
    "kurtosis": ("无", "初至后信号变尖，AIC/STA-LTA 都不显式用它", "强候选（滚动窗）"),
    "length": ("无", "常数，无信息", "丢弃"),
    "maximum": ("log_snr5 分子", "同源", "可借"),
    "mean": ("无", "零均值后≈0", "冗余"),
    "mean_abs_change": ("无", "高频粗糙度", "候选"),
    "mean_change": ("无", "≈0", "冗余"),
    "median": ("无", "≈0", "冗余"),
    "minimum": ("无", "极小值", "可借（与 maximum 配对）"),
    "skewness": ("无", "波形形状偏斜", "强候选（滚动窗）"),
    "std": ("log_snr1 / log_snr5 的分母", "同源（RMS）", "可借"),
    "sum_values": ("无", "≈0", "冗余"),
    "quantile_90": ("无", "稳健幅度（抗脉冲）", "候选"),
    "quantile_80": ("无", "稳健幅度", "候选"),
    "quantile_70": ("无", "稳健幅度", "候选"),
    "quantile_60": ("无", "稳健幅度", "候选"),
    "quantile_50": ("无", "≈IQR", "候选"),
    "quantile_40": ("无", "稳健幅度", "候选"),
    "quantile_30": ("无", "稳健幅度", "候选"),
    "quantile_20": ("无", "稳健幅度", "候选"),
    "quantile_10": ("无", "稳健幅度", "候选"),
}

rows = []


def add(group, name, desc, maps, rel, rec):
    rows.append({"group": group, "name": name, "含义": desc, "我们对应": maps, "关系": rel, "建议": rec})


for st, desc in STATS:
    add("before_*（面波窗之前同长度的窗，≥0.5 窗长）", "before_" + st, desc,
        MAP[st][0], "窗前参照：" + MAP[st][1], MAP[st][2])
for st, desc in STATS:
    add("surface_*（面波窗：t=dist/vg，vg 2.5–5.0 km/s，1/60–1/30 Hz 带通）", "surface_" + st, desc,
        MAP[st][0], MAP[st][1], MAP[st][2])
for iw in range(10):
    for st, desc in STATS:
        add("sub000..sub009_*（面波窗十等分子窗，÷ 整窗同名统计量）", "sub%03d_%s" % (iw, st),
            desc + " / 整窗同量", "log_snr1 / log_cft（局部能量随时间变化）", "归一化形状：子窗÷整窗", "可借（作能量占比曲线）")
for k in DIVIDE:
    add("max_over_min_*（最响子窗 ÷ 最静子窗，按 abs_energy 选窗）", "max_over_min_" + k,
        "最响子窗的 %s / 最静子窗的 %s" % (k, k), "无", "窗内对比度（陡度代理）", "候选")
for k in DIVIDE:
    add("surface_over_before_*（面波窗 ÷ 窗前）", "surface_over_before_" + k,
        "面波窗 %s / 窗前 %s" % (k, k), "log_snr5 / log_snr1（整窗版）", "多统计量版信噪比", "可借（多统计量比）")
for nm, d, r, rec in [
    ("mag", "震级", "经 tau_prior 间接影响？否，只进 TauP 时间", "可借（震级定 SNR 与频带）"),
    ("evt_depth", "震源深度 km", "只进 TauP 走时", "可借"),
    ("az", "台站相对震中方位角°", "无", "候选（方位依赖的辐射花样）"),
    ("distance", "震中距 km", "只进 TauP 走时", "可借"),
]:
    add("元数据（4）", nm, d, "无（未单独入模）", r, rec)

assert len(rows) == 302, len(rows)

with open(OUT / "sugar_features.csv", "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=["group", "name", "含义", "我们对应", "关系", "建议"])
    w.writeheader()
    w.writerows(rows)
print("csv:", len(rows), "rows")

groups = {}
for r in rows:
    groups.setdefault(r["group"], []).append(r)
gd = {
    "before_*（面波窗之前同长度的窗，≥0.5 窗长）": "22",
    "surface_*（面波窗：t=dist/vg，vg 2.5–5.0 km/s，1/60–1/30 Hz 带通）": "22",
    "sub000..sub009_*（面波窗十等分子窗，÷ 整窗同名统计量）": "220",
    "max_over_min_*（最响子窗 ÷ 最静子窗，按 abs_energy 选窗）": "17",
    "surface_over_before_*（面波窗 ÷ 窗前）": "17",
    "元数据（4）": "4",
}

md = []
md.append("""# SUGAR 特征清单（302 维）与 geo-agent / confidence.py 对照

- 来源：`D:/Projects/SUGAR/01_apply_ann.py`（ccp137/SUGAR，GPL-3.0，2022-01）
- 核对：`trained_model/ann_202110131500.hdf5` 的 StandardScaler/mean_ 形状是 `(302,)`，输入层 kernel `(302, 256)` —— 模型输入确实是 **302 维**（源码里的常量 `nfeature = 301` 是过时的占位，不影响运行）
- 结构：302 = 22 个统计量 × (before 22 + surface 22 + 10 sub × 22) + max_over_min 17 + surface_over_before 17 + 元数据 4
- 逐行清单：`out/sugar_features.csv`（302 行）
- 网络：302 → 256 → 256 → 256 → 256 → 1（4 个隐层 256，输出 0–1 概率）

## 六组结构（与我们的 8 个特征对照）

| SUGAR 组 | 维数 | 做什么 | 我们的对应 | 能不能借 |
|---|---:|---|---|---|
| before_* | 22 | 面波窗前的统计量（噪声参照） | log_snr5 / log_snr1 的分母（隐式） | 间接，多统计量可借 |
| surface_* | 22 | 面波窗统计量（1/60–1/30 Hz，vg 2.5–5.0 km/s 定窗） | 我们 2–15 Hz 带通后逐点算 | 同构 |
| sub000–sub009_* | 220 | 面波窗十等分子窗统计量 **÷ 整窗**（形状/相对幅度） | log_snr1 / log_cft（局部能量随时间） | 可借（能量占比曲线） |
| max_over_min_* | 17 | 最响子窗 ÷ 最静子窗（窗内对比度） | 无直接对应 | 候选 |
| surface_over_before_* | 17 | 面波窗 ÷ 窗前（多统计量信噪比） | log_snr5 / log_snr1（只用了 RMS 一个统计量） | 可借 |
| mag/evt_depth/az/distance | 4 | 事件/台站元数据 | 只通过 tau_prior（TauP 时间）间接用 | 可借 |

## 与我们 8 个特征逐一对上

| geo-agent ACTIVE_FEATURES | 定义（confidence.py） | SUGAR 里最接近的 | 差异 |
|---|---|---|---|
| log_snr5 | 后 5 s 峰值 / 前 5 s RMS | surface_over_before_maximum、surface_over_before_std | 我们逐点滚动，它整窗一个数 |
| log_snr1 | 后 1 s RMS / 前 1 s RMS | sub 子窗 abs_energy ÷ 整窗 | 我们用比值，它用占比 |
| log_cft | 递归 STA/LTA（0.5/10 s） | 无 | SUGAR 不用时序触发类特征 |
| aic_z | 搜索窗 AIC 显著度 | 无 | SUGAR 不用 AIC |
| tau_prior | TauP P 先验（σ=2.5 s 高斯） | 群速度 2.5–5.0 km/s 的硬窗（不是特征） | 我们都是软先验、它是硬窗 |
| cc_snr1_min / cc_cft_min / has_cc | 同台辅助 Z 通道一致性 | 完全单道，无对应 | 跨通道是我们独有的 |

## 值得补进模型的（按优先级）

1. **滚动窗峰度/偏度**（SUGAR 的 `kurtosis`、`skewness`）：初至前多为高斯噪声（峰度≈3、偏度≈0），初至后波形变尖、偏斜。我们现在的 8 个特征都是幅度类，没有形状类。建议在 t 处取前后各 1 s 窗算 `kurt_after - kurt_before`、`skew_after - skew_before` 作为第 9、10 个特征。
2. **多统计量信噪比**（`surface_over_before_*`）：现在 SNR 只用 RMS/峰值；可补 `quantile_80` 比、`std` 比，抗脉冲干扰。
3. **子窗归一化形状**（`subXXX_abs_energy`）：在 TauP 预测窗内切 10 个子窗算能量占比曲线，低 SNR 道能看出“能量在哪里抬起来”，也能直接画在审阅页上。
4. **窗内对比度**（`max_over_min_abs_energy`）：最响子窗÷最静子窗，是陡度的便宜代理。
5. **事件元数据入模**（mag、distance 等）：现在只经 TauP 时间进模型；震级/距离会影响 SNR 与主频，可作为附加先验特征。

## 不能直接照搬的原因（重要）

SUGAR 的 302 维是**整道/整窗常数**（一条记录一个特征向量），我们的模型是**逐点评分**（一个点一个特征向量）。
把整窗常数原样加进逐点逻辑回归，只会把所有时间点的 log-odds 平移同一个常数——
**峰的位置（拾取结果）不会变**，只有峰的绝对高度（三态分档）会变。
要借就必须**滚动化**：在每个栅格点上取局部窗（如前后各 1 s）重算这些统计量，否则没有意义。

## 我们比 SUGAR 多的

- 逐点概率曲线 p(t) + 峰值拾取（SUGAR 整道一个概率，不能定位初至）
- AIC 显著度、递归 STA/LTA
- 跨通道一致性（cc_snr1_min / cc_cft_min / has_cc）

## 我们比 SUGAR 少的

- 记录级 QC 的成熟做法（它本来就不是拿来拾取的：301 维整道特征 + 人工标注 0/1，直接给 SAC 写 `iqual` 三态）
""")
(OUT / "sugar_features_vs_confidence.md").write_text("\n".join(md), encoding="utf-8")
print("md written")
