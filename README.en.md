# geo-seismic-skills (geo-agent)

Pi skill package + reference implementation for **agentic first-arrival picking with a verify / repick closed loop** on seismic data (miniSEED & SEG-Y).

- Author: Huang Tao (ypeachee) · China University of Geosciences (Beijing), Geophysics & Information Technology
- Advisor: Prof. Liu Guofeng
- License: MIT

## What is in this package

Four [Pi](https://pi.dev) skills (Agent Skills format, `SKILL.md` + `run.py`) under `.agents/skills/`:

| Skill | What it does |
|---|---|
| `miniseed_first_break` | P-wave first-arrival picking on miniSEED waveforms: STA/LTA → verify (window / SNR / multi-channel voting) → consensus repick (all Z channels × thresholds × STA/LTA+AIC, median vote) → re-verify → plot → structured JSON + 5-section operator analysis |
| `sgy_first_break` | The same closed loop on SEG-Y shot gathers: per-trace AIC pick → verify (window / SNR / ±2-trace consistency / two-wing moveout trend: Spearman ρ, Theil-Sen apparent velocity, median residual) → consensus repick (AIC + STA/LTA thresholds + neighbour-median repair) → re-verify → plot |
| `sgy_info` | SEG-Y file/trace header summary (shots, traces per shot, sampling, record length, offsets, coordinates) and header-consistency check (detects trace-header `dt/ns` swapped with binary header — common in field data) |
| `noise_xcorr` | Ambient-noise cross-correlation (passive source): band-pass → 1 h windows → per-window cross-correlation → stack → PNG + peak lag JSON |

Design rules: the LLM only selects tools and reads results; **every number is computed by deterministic Python functions**; every step (parameters, returns, param locks, stage checks) is logged; if verification fails, the agent repicks, and if it still fails it says so ("未通过，建议人工复核") with a 5-part analysis for the operator.

## Install into Pi

Requirements: [Pi](https://pi.dev) (`pi` CLI on PATH), Python 3.10+, `obspy numpy scipy matplotlib` (and `scikit-learn` for `confidence.py`).

```bash
pi install git:github.com/ypeachee/geo-agent
# or over npm-style local checkout:
git clone https://github.com/ypeachee/geo-agent && cd geo-agent && pi install .
```

On Windows, Pi's default `bash` tool may fail; add `powershell` to `defaultTools` in `~/.pi/agent/settings.json` (or tick "Use PowerShell instead of Bash" in Pi Web), e.g.:

```json
{"defaultTools": ["read", "powershell", "edit", "write", "grep", "find", "ls"]}
```

Then in Pi Web (or `pi`):

```
data/tohoku_MAJO.mseed 里 P 波什么时候到，信噪比怎么样？
```

Pi picks `miniseed_first_break`, runs the closed loop (05:47:36Z → verify fails 1/3 channels → consensus 05:47:25Z, 9/12 votes → verify passes, SNR 61.9) and writes the 5-section analysis.

```bash
# SEG-Y
python .agents/skills/sgy_first_break/run.py --sgy data/LG2D-871303-shot.sgy --shot_id 58
python .agents/skills/sgy_info/run.py --sgy data/LG2D-db-shot.sgy
# miniSEED
python .agents/skills/miniseed_first_break/run.py --mseed data/tohoku_MAJO.mseed --channel IU.MAJO.00.BHZ --outdir out
```

## Data (not shipped in the repo)

Waveforms and field SEG-Y files are not committed (size / course policy). Scripts to fetch public data are in `data/` (`fetch.py`, `fetch_events.py`, `fetch_aux.py`, `skills/noise_xcorr/fetch_multi.py`). The SEG-Y files are field records from a teaching internship (Datong, 2D line LG2D / 3D BLZ3D); they are not redistributed here.

## Other files in the project

- `tools.py` — 12 deterministic seismic tools (`read_sgy`, `pick_sgy`, `verify_sgy`, `repick_sgy_consensus`, `plot_sgy`, `pick_p`, `verify_pick`, `repick_consensus`, `plot_waveform`, `list_channels`, `load_trace`, `bandpass_filter`)
- `agent.py` — standalone reference loop (tool calling, stage constraints, parameter ownership `fixed/model`, log) for local check; `skillhub.py` + `skills/` — alternative skill loader used by the standalone loop
- `confidence.py` / `run_confidence.py` — point-wise first-arrival probability model (8 features, logistic regression, leave-one-event-out on 25 USGS/EarthScope events; AUROC 0.982, accuracy 76.4% with ±1 s tolerance); see `out/confidence_report.md` (generate with `python run_confidence.py`)
- `docs/framework.png` — architecture diagram
- `SKILLS.md` — skill framework notes (Chinese)

## Caveats

- Verification is consistency/plausibility checking (window, SNR, channel/trace agreement, moveout trend), **not ground-truth validation**; field SEG-Y has no independent truth.
- On SEG-Y shot 58 of `LG2D-871303-shot.sgy` the consensus still fails the moveout trend (left wing residual 435 ms, right wing ρ=0.02) → the agent reports "未通过，建议人工复核" — a true failure case.
- 30-day LHZ ambient-noise cross-correlation peak (225 s) is a method demo, not a reliable group-velocity measurement.
- No fine-tuning, no local LLM required; tested with DeepSeek via Pi.

## Web UI (GeoAgent-style)
- Run `python web/server.py` → http://127.0.0.1:8770/
- Sidebar lists skills (auto-scanned from `.agents/skills/` and `skills/`) + 12 builtin tools, search, file upload, reset, model selector; chat streams tool-call cards, the 5-section operator analysis, and result images.
- To add a skill: drop `SKILL.md` + `run.py` into `.agents/skills/<name>/` — it appears in the sidebar and Pi routes to it, no web code change needed.

- Web UI extras (2026-12-28): skill manager (upload skill zip -> validated install into `.agents/skills/`, delete with backup in `.skill_backups/`); history drawer from Pi sessions; per-run archive in `out/web_runs/*.json|md`; "导出报告" downloads a single-file printable HTML report with embedded images; tool-call rows expand to show args/result.

## Quick start for others (no Pi / Node needed)
1. Install Python 3.10+.
2. Double-click `start_web.bat` (first run installs `requirements.txt`, opens http://127.0.0.1:8770/).
3. Top-right "设置" → pick a provider (DeepSeek / OpenAI / Qwen / Kimi / GLM / SiliconFlow / OpenRouter / local Ollama / any OpenAI-compatible endpoint, with custom base URL + model name) → paste your own API key → "测试连接" → done. Keys are stored per base URL in `~/.geo-agent/config.json`. The chosen model must support function calling.

The web agent calls DeepSeek directly with a built-in tool loop (`read_skill` / `run_skill`); skills stay in the Pi-compatible `.agents/skills/<name>/SKILL.md + run.py` format, so the same skills work in Pi and in this web app.

## Build a Windows exe (give the app without giving source)
- `python build_exe.py` -> `dist/geo-agent/` (~840 MB folder with embedded Python + obspy/matplotlib; the other user needs no Python/Pi).
- Copy `dist/geo-agent/` and double-click `geo-agent.exe`; browser opens http://127.0.0.1:8770/, set API key under "设置".
- Runtime files unpack to `%USERPROFILE%\geo-agent\` (web assets, `.agents/skills`, uploads, runs); key in `%USERPROFILE%\.geo-agent\config.json`.
- `web/server.py` and `tools.py` are compiled into the PyInstaller bytecode archive; skill files under `.agents/skills` are plain text data unpacked at runtime, and `--collect-all obspy/matplotlib` leaves library sources in `_internal/`. This hides your app source from casual inspection, not from reverse engineering; for real secrecy deploy it as a remote service.
