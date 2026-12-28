# -*- coding: utf-8 -*-
"""下载两个台站的 LHZ 连续波形（1 天），用于背景噪声互相关 demo"""
import os
from obspy import UTCDateTime
from obspy.clients.fdsn import Client

OUT = os.path.dirname(os.path.abspath(__file__))
c = Client("IRIS", timeout=120)
t0 = UTCDateTime("2025-06-01T00:00:00")
t1 = t0 + 86400
for sta in ["MAJO", "INCN"]:
    st = c.get_waveforms("IU", sta, "00", "LHZ", t0, t1)
    st.merge(fill_value=0)
    st.write(os.path.join(OUT, f"IU_{sta}_LHZ.mseed"), format="MSEED")
    tr = st[0]
    print(sta, tr.stats.starttime, tr.stats.endtime, tr.stats.npts, tr.stats.sampling_rate)
