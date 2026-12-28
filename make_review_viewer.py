# -*- coding: utf-8 -*-
"""交互式拾取审阅页：左台站地图 + 右波形 + p(t) 概率曲线（单文件 HTML，离线可开）。

数据：data/events/（与 run_confidence.py 相同）；概率用留一事件模型（LOO）算，与报告一致。
运行：D:/Projects/SUGAR/.venv/Scripts/python.exe make_review_viewer.py   （需要 bokeh 2.4）
输出：out/review_viewer.html
"""
import json
from pathlib import Path

import numpy as np
from bokeh.layouts import column, row
from bokeh.models import ColumnDataSource, CustomJS, Div, Range1d, Select, Slider, Span
from bokeh.plotting import figure, output_file, save

import confidence as C

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
PRE, POST = 15.0, 50.0


def loo_curves(samples, feat_names):
    """按事件留一训练逻辑回归，给每条道预测 p(t) 与峰值拾取。"""
    idx = [C.FEATURES.index(f) for f in feat_names]
    events = sorted({s["event_id"] for s in samples})
    out = {}
    for ev in events:
        trn = [s for s in samples if s["event_id"] != ev]
        tst = [s for s in samples if s["event_id"] == ev]
        Xtr = np.vstack([s["X"][:, idx] for s in trn])
        ytr = np.concatenate([s["y"] for s in trn])
        params = C.fit_logreg(Xtr, ytr, class_weight=None)
        for s in tst:
            p = C.predict_logreg(params, s["X"][:, idx])
            pick_rel, pmax = C.pick_from_curve(s["times_rel"], p)
            out[s["idx"]] = {"p": p, "pick_rel": float(pick_rel), "p_max": float(pmax)}
    return out


def state_of(pmax):
    if pmax >= 0.5:
        return "接受"
    if pmax >= 0.3:
        return "重拾"
    return "人工"


def display_waveform(tr, t_ref, band=(2.0, 15.0), dt_disp=0.05):
    """带通后取 [t_ref-15, t_ref+50] 的波形，按 dt_disp 抽稀（保留峰值用等间隔抽取）。"""
    work = tr.copy()
    work.detrend("linear")
    work.taper(0.01)
    sr = float(work.stats.sampling_rate)
    work.filter("bandpass", freqmin=band[0], freqmax=min(band[1], 0.45 * sr), corners=4, zerophase=True)
    data = work.data.astype(float)
    t = float(t_ref - work.stats.starttime)
    i0 = max(0, int(round((t - PRE) * sr)))
    i1 = min(len(data), int(round((t + POST) * sr)))
    seg = data[i0:i1]
    stride = max(1, int(round(dt_disp * sr)))
    seg = seg[::stride]
    tt = (i0 + np.arange(len(seg)) * stride) / sr - t
    m = float(np.max(np.abs(seg))) or 1.0
    return [round(float(x), 3) for x in tt], [round(float(x), 3) for x in (seg / m)]


def main():
    OUT.mkdir(exist_ok=True)
    samples = C.load_samples(ROOT / "data" / "events", pre=PRE, post=POST)
    print("samples:", len(samples), "events:", len({s["event_id"] for s in samples}))
    curves = loo_curves(samples, C.ACTIVE_FEATURES)

    # 台站经纬度：load_samples 不保存，从事件元数据里按 (event_id, trace_id) 反查
    sta_ll = {}
    for jf in sorted((ROOT / "data" / "events").glob("ev_*.json")):
        meta = json.loads(jf.read_text(encoding="utf-8"))
        for tm in meta["traces"]:
            sta_ll[(meta["event"]["id"], tm["trace_id"])] = (tm["station_lat"], tm["station_lon"])

    events = {}
    for s in samples:
        ev = s["event_id"]
        t_ref = C.UTCDateTime(s["ref_iso"])
        t, a = display_waveform(s["tr"], t_ref)
        c = curves[s["idx"]]
        pred_rel = None
        if s.get("t_pred") is not None:
            pred_rel = float(s["t_pred"] - t_ref)
        st = state_of(c["p_max"])
        lat, lon = sta_ll.get((ev, s["trace_id"]), (None, None))
        if lat is None:
            continue
        rec = {
            "st": s["station"], "ch": s["channel"],
            "lon": float(lon), "lat": float(lat),
            "dist": float(s["distance_km"]),
            "t": t, "a": a,
            "pt": [round(float(x), 1) for x in s["times_rel"]], "p": [round(float(x), 3) for x in c["p"]],
            "pick": round(c["pick_rel"], 3), "pmax": round(c["p_max"], 4),
            "pred": None if pred_rel is None else round(pred_rel, 3),
            "ok": bool(abs(c["pick_rel"]) <= 1.0), "state": st,
            "has_cc": bool(s["has_cc"]),
        }
        d = events.setdefault(ev, {"id": ev, "traces": []})
        d["traces"].append(rec)

    # 从事件元数据补事件信息
    for jf in sorted((ROOT / "data" / "events").glob("ev_*.json")):
        meta = json.loads(jf.read_text(encoding="utf-8"))
        ev = meta["event"]
        if ev["id"] in events:
            d = events[ev["id"]]
            d["time"] = ev["time"][:16].replace("T", " ")
            d["mag"] = ev.get("mag"); d["depth"] = ev.get("depth_km")
            d["epi_lon"] = ev["lon"]; d["epi_lat"] = ev["lat"]
            d["place"] = ev.get("place", "")
    for d in events.values():
        d["traces"].sort(key=lambda r: r["dist"])
        d["lon"] = [r["lon"] for r in d["traces"]]
        d["lat"] = [r["lat"] for r in d["traces"]]
        d["st"] = [r["st"] for r in d["traces"]]

    keys = list(events)
    # 所有道的显示时间轴相同：抽出来做全局数组，道里只留幅值/概率（省 80% 体积）
    all_wf = [len(r["t"]) for d in events.values() for r in d["traces"]]
    all_pr = [len(r["pt"]) for d in events.values() for r in d["traces"]]
    nwf, npr = min(all_wf), min(all_pr)
    WF_T = events[keys[0]]["traces"][0]["t"][:nwf]
    PROB_T = events[keys[0]]["traces"][0]["pt"][:npr]
    for d in events.values():
        for r in d["traces"]:
            r["a"] = r["a"][:nwf]; r["p"] = r["p"][:npr]
            r.pop("t", None); r.pop("pt", None)
    labels = {k: "%s M%s %s" % (k, events[k].get("mag"), events[k].get("time")) for k in keys}
    first = events[keys[0]]
    tr0 = first["traces"][0]

    # ---------- sources ----------
    def empty():
        return ColumnDataSource(dict(lon=[], lat=[]))

    map_ok_src = empty(); map_bad_src = empty()
    sel_src = ColumnDataSource(dict(lon=[tr0["lon"]], lat=[tr0["lat"]]))
    epi_src = ColumnDataSource(dict(lon=[first["epi_lon"]], lat=[first["epi_lat"]]))
    wf_src = ColumnDataSource(dict(t=WF_T, a=tr0["a"]))
    prob_src = ColumnDataSource(dict(t=PROB_T, p=tr0["p"]))
    pick_src = ColumnDataSource(dict(t=[tr0["pick"]], p=[tr0["pmax"]]))


    def split(src_data, traces):
        ok = [r for r in traces if r["ok"]]
        bad = [r for r in traces if not r["ok"]]
        return ok, bad


    ok, bad = split(None, first["traces"])
    map_ok_src.data = dict(lon=[r["lon"] for r in ok], lat=[r["lat"] for r in ok])
    map_bad_src.data = dict(lon=[r["lon"] for r in bad], lat=[r["lat"] for r in bad])

    # ---------- figures ----------
    xs0 = first["lon"] + [first["epi_lon"]]; ys0 = first["lat"] + [first["epi_lat"]]
    xr = Range1d(min(xs0) - 0.8, max(xs0) + 0.8)
    yr = Range1d(min(ys0) - 0.8, max(ys0) + 0.8)
    p_map = figure(width=360, height=380, tools="pan,wheel_zoom,reset,save",
                   title="台站分布（绿=拾取成功，红=失败，★=当前）",
                   x_axis_label="经度", y_axis_label="纬度", x_range=xr, y_range=yr)
    p_map.triangle("lon", "lat", size=12, color="#2f7d4f", source=map_ok_src, legend_label="成功(≤1s)")
    p_map.triangle("lon", "lat", size=12, color="#c0392b", source=map_bad_src, legend_label="失败")
    p_map.star("lon", "lat", size=24, fill_color="#f39c12", line_color="#7a4a00", line_width=2, source=sel_src, legend_label="当前台站")
    p_map.x("lon", "lat", size=14, color="#1b3a8a", line_width=2, source=epi_src, legend_label="震中")
    p_map.legend.location = "top_left"; p_map.legend.label_text_font_size = "10px"

    p_wf = figure(width=660, height=250, tools="pan,wheel_zoom,reset,save",
                  x_range=(WF_T[0], WF_T[-1]),
                  title="波形（2–15 Hz 带通，归一化）", x_axis_label="相对目录 P 时刻 (s)", y_axis_label="振幅")
    p_wf.line("t", "a", source=wf_src, line_width=1, color="#2455a4")
    p_prob = figure(width=660, height=200, tools="pan,wheel_zoom,reset,save",
                    x_range=p_wf.x_range,
                    title="逐点概率 p(t)", x_axis_label="相对目录 P 时刻 (s)", y_axis_label="p",
                    y_range=(-0.02, 1.02))
    p_prob.line("t", "p", source=prob_src, line_width=1.2, color="#7b2cbf")
    p_prob.circle("t", "p", size=8, color="#f39c12", source=pick_src)

    # 竖线（参考/预测/拾取）与横线（阈值）；Bokeh 的 Span 不能 copy，两个图各建一套
    def vspan(loc, color, dash="solid", width=1):
        return Span(location=loc, dimension="height", line_color=color, line_dash=dash, line_width=width)

    wf_spans = [vspan(0.0, "#111111", "dashed"), vspan(tr0["pred"] or 0.0, "#1f77b4", "dotted", 1.5),
                vspan(tr0["pick"], "#e67e22", "solid", 2)]
    pr_spans = [vspan(0.0, "#111111", "dashed"), vspan(tr0["pred"] or 0.0, "#1f77b4", "dotted", 1.5),
                vspan(tr0["pick"], "#e67e22", "solid", 2)]
    for sp in wf_spans:
        p_wf.add_layout(sp)
    for sp in pr_spans:
        p_prob.add_layout(sp)
    v_pred, v_pick = wf_spans[1], wf_spans[2]
    v_pred_p, v_pick_p = pr_spans[1], pr_spans[2]
    h_hi = Span(location=0.5, dimension="width", line_color="#2f7d4f", line_dash="dashed", line_width=1)
    h_lo = Span(location=0.3, dimension="width", line_color="#c0392b", line_dash="dashed", line_width=1)
    p_prob.add_layout(h_hi); p_prob.add_layout(h_lo)

    # ---------- widgets ----------
    sel = Select(title="事件", value=keys[0], options=[(k, labels[k]) for k in keys], width=320)
    slider = Slider(title="台站 0", start=0, end=max(0, len(first["traces"]) - 1), step=1, value=0, width=480)
    info = Div(text="", width=1040)
    head = Div(text="", width=1040)

    title0 = "事件 %s｜M%s｜深 %.1f km｜%s" % (first["id"], first.get("mag"), first.get("depth", 0) or 0,
                                             first.get("place", ""))

    def info_html(ev, tr, i):
        pred = "无" if tr["pred"] is None else "%.2f s" % tr["pred"]
        return ("<div style='font-family:system-ui,Segoe UI,sans-serif;font-size:12px;line-height:1.6'>"
                "<b>%s</b>｜台站 <b>%s %s</b>（%d/%d）距 %.0f km｜拾取 <b>%.2f s</b>"
                "（与目录 P 差 %.2f s，%s）｜TauP=%s｜peak p=<b>%.3f</b>｜状态 <b>%s</b>%s</div>") % (
            ev["id"], tr["st"], tr["ch"], i + 1, len(ev["traces"]), tr["dist"],
            tr["pick"], tr["pick"], "成功" if tr["ok"] else "失败", pred, tr["pmax"], tr["state"],
            "｜有辅助通道" if tr["has_cc"] else "")
    head.text = title0
    info.text = info_html(first, tr0, 0)

    DATA = json.dumps(events, ensure_ascii=False, separators=(",", ":"))
    js = """
const DB = (typeof DATA === 'string') ? JSON.parse(DATA) : DATA;
const render = () => {
  const ev = DB[sel.value];
  const n = ev.traces.length;
  let i = Math.round(slider.value);
  if (i > n - 1) { i = n - 1; slider.value = i; }
  if (i < 0) { i = 0; slider.value = 0; }
  const tr = ev.traces[i];
  const ok = [], bad = [];
  for (const r of ev.traces) { (r.ok ? ok : bad).push(r); }
  map_ok_src.data = {lon: ok.map(r => r.lon), lat: ok.map(r => r.lat)};
  map_bad_src.data = {lon: bad.map(r => r.lon), lat: bad.map(r => r.lat)};
  const xs = ev.lon.concat([ev.epi_lon]); const ys = ev.lat.concat([ev.epi_lat]);
  const dx = (Math.max(...xs) - Math.min(...xs)) * 0.12 + 0.4;
  const dy = (Math.max(...ys) - Math.min(...ys)) * 0.12 + 0.4;
  xr.start = Math.min(...xs) - dx; xr.end = Math.max(...xs) + dx;
  yr.start = Math.min(...ys) - dy; yr.end = Math.max(...ys) + dy;
  sel_src.data = {lon: [tr.lon], lat: [tr.lat]};
  epi_src.data = {lon: [ev.epi_lon], lat: [ev.epi_lat]};
  wf_src.data = {t: WF_T, a: tr.a};
  prob_src.data = {t: PROB_T, p: tr.p};
  pick_src.data = {t: [tr.pick], p: [tr.pmax]};
  const predLoc = (tr.pred === null ? 0 : tr.pred);
  for (const sp of vp_wf) { sp.location = predLoc; }
  for (const sp of vp_pr) { sp.location = predLoc; }
  for (const sp of vk_wf) { sp.location = tr.pick; }
  for (const sp of vk_pr) { sp.location = tr.pick; }
  if (slider.end !== n - 1) { slider.end = n - 1; }
  slider.title = "台站索引（拖动切换）× " + tr.st + " " + tr.ch;
  head.text = "事件 " + ev.id + "｜M" + ev.mag + "｜深 " + ev.depth + " km｜" + ev.place;
  const predTxt = (tr.pred === null ? "无" : tr.pred.toFixed(2) + " s");
  info.text = "<div style='font-family:system-ui,Segoe UI,sans-serif;font-size:12px;line-height:1.6'>" +
    "<b>" + ev.id + "</b>｜台站 <b>" + tr.st + " " + tr.ch + "</b>（" + (i + 1) + "/" + n + "）距 " +
    tr.dist.toFixed(0) + " km｜拾取 <b>" + tr.pick.toFixed(2) +
    " s</b>（与目录 P 差 " + tr.pick.toFixed(2) + " s，" + (tr.ok ? "成功" : "失败") + "）｜TauP=" + predTxt +
    (tr.pred === null ? "" : "（拾取−TauP " + (tr.pick - tr.pred).toFixed(2) + " s）") +
    "｜peak p=<b>" + tr.pmax.toFixed(3) + "</b>｜状态 <b>" + tr.state + "</b>" +
    (tr.has_cc ? "｜有辅助通道" : "") + "</div>";
};
render();
"""
    # 把每条 span 放进 args（Bokeh 2.4 的 Span 是独立模型，更新 location 即可）
    vp_wf = [v_pred]; vk_wf = [v_pick]
    vp_pr = [v_pred_p]; vk_pr = [v_pick_p]
    args = dict(DATA=DATA, WF_T=WF_T, PROB_T=PROB_T, sel=sel, slider=slider, map_ok_src=map_ok_src, map_bad_src=map_bad_src,
                sel_src=sel_src, epi_src=epi_src, wf_src=wf_src, prob_src=prob_src, pick_src=pick_src,
                vp_wf=vp_wf, vk_wf=vk_wf, vp_pr=vp_pr, vk_pr=vk_pr, info=info, head=head, xr=xr, yr=yr)
    cb = CustomJS(args=args, code=js)   # 两个控件共用一个回调：DATA 只序列化一份
    sel.js_on_change('value', cb)
    slider.js_on_change('value', cb)

    layout = column(head, row(sel, slider), row(p_map, column(p_wf, p_prob)), info)
    out_html = OUT / "review_viewer.html"
    output_file(str(out_html), title="初至拾取审阅页 — geo-agent", mode="inline")
    save(layout)
    ntr = sum(len(d["traces"]) for d in events.values())
    print("written:", out_html, "%.2f MB" % (out_html.stat().st_size / 1e6), "events:", len(events), "traces:", ntr)


if __name__ == "__main__":
    main()
