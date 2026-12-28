# -*- coding: utf-8 -*-
"""miniSEED P 波初至拾取闭环（pick_p → verify_pick → [repick_consensus → verify_pick] → plot_waveform）。
用法: python run.py --mseed data/tohoku_MAJO.mseed [--channel IU.MAJO.00.BHZ] [--outdir out]
输出一行 JSON（结果汇总）。"""
import argparse, json, os, sys
from pathlib import Path
HERE = Path(__file__).resolve()
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT))
import tools  # noqa: E402

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mseed", required=True)
    ap.add_argument("--channel", default="IU.MAJO.00.BHZ")
    ap.add_argument("--outdir", default="out")
    a = ap.parse_args()
    os.chdir(ROOT)
    outdir = a.outdir if os.path.isabs(a.outdir) else os.path.join(str(ROOT), a.outdir)
    os.makedirs(outdir, exist_ok=True)
    channels = tools.list_channels(a.mseed)
    tr = tools.load_trace(a.mseed, a.channel)
    pick = tools.pick_p(a.mseed, a.channel)
    v1 = tools.verify_pick(a.mseed, a.channel, pick["p_time_utc"])
    repick = None; v2 = None
    if not v1.get("ok"):
        repick = tools.repick_consensus(a.mseed, a.channel)
        final_pick = repick["p_time_utc"]
        v2 = tools.verify_pick(a.mseed, a.channel, final_pick)
    else:
        final_pick = pick["p_time_utc"]
    vf = v2 if v2 is not None else v1
    png = os.path.join(outdir, "p_waveform.png")
    plot = tools.plot_waveform(a.mseed, a.channel, png, p_time_utc=final_pick)
    def slim(v):
        keep = ("ok", "pick", "channel", "snr", "snr_channel", "agree_channels", "n_z_channels", "spread_s", "channel_picks", "warnings")
        return {k: v.get(k) for k in keep if k in v}
    out = {
        "mseed": a.mseed, "channel": a.channel,
        "data": {"n_channels": len(channels.get("channels", [])), "channels": channels.get("channels", [])[:12],
                 "trace": {k: tr.get(k) for k in ("sampling_rate", "npts", "starttime", "endtime")}},
        "pick_initial": {"p_time_utc": pick.get("p_time_utc"), "snr": pick.get("snr"), "sample": pick.get("sample")},
        "verify_initial": slim(v1),
        "repick": ({"p_time_utc": repick.get("p_time_utc"), "votes": repick.get("votes"), "votes_1s": repick.get("votes_1s"),
                    "n_candidates": repick.get("n_candidates"), "spread_s": repick.get("spread_s"),
                    "channel_medians": repick.get("channel_medians")} if repick else None),
        "verify_final": slim(vf),
        "final_pick_utc": final_pick,
        "plot_png": png,
        "verdict": "通过" if vf.get("ok") else "未通过，建议人工复核",
    }
    resfile = os.path.join(outdir, "miniseed_pick_result.json")
    Path(resfile).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False))

if __name__ == "__main__":
    main()
