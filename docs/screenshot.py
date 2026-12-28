# -*- coding: utf-8 -*-
"""用 Playwright 把 docs/framework.html 渲染成 PNG"""
import os
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
HTML = os.path.join(HERE, "framework.html")
PNG = os.path.join(HERE, "framework.png")

with sync_playwright() as p:
    last = None
    for kwargs in ({"channel": "msedge"}, {}):
        try:
            b = p.chromium.launch(**kwargs)
            break
        except Exception as exc:
            last = exc
            b = None
    if b is None:
        raise last
    pg = b.new_page(viewport={"width": 1280, "height": 880}, device_scale_factor=2)
    pg.goto("file:///" + HTML.replace("\\", "/"))
    pg.wait_for_timeout(500)
    pg.screenshot(path=PNG, full_page=False)
    b.close()
print("saved", PNG, os.path.getsize(PNG))
