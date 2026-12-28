# -*- coding: utf-8 -*-
"""下载 30 天 LHZ 连续波形（分块），用于背景噪声互相关"""
import os
from obspy import UTCDateTime
from obspy.clients.fdsn import Client

OUT = os.path.dirname(os.path.abspath(__file__))
c = Client("IRIS", timeout=180)
t0 = UTCDateTime("2025-06-01T00:00:00")
for sta in ["MAJO", "INCN"]:
    st_all = None
    for i in range(3):
        a = t0 + i * 10 * 86400
        b = a + 10 * 86400
        st = c.get_waveforms("IU", sta, "00", "LHZ", a, b)
        st_all = st if st_all is None else st_all + st
    st_all.merge(fill_value=0)
    st_all.write(os.path.join(OUT, f"IU_{sta}_LHZ_30d.mseed"), format="MSEED")
    print(sta, len(st_all), sum(tr.stats.npts for tr in st_all))
