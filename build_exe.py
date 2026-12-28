# -*- coding: utf-8 -*-
"""build_exe.py —— 把 geo-agent Web 智能体打包成 Windows exe（PyInstaller onedir）。
用法：python build_exe.py
产物：dist/geo-agent/geo-agent.exe（整个 dist/geo-agent 文件夹一起拷给别人）
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("安装 PyInstaller ...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller"])

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean",
        "--onedir", "--console",
        "--name", "geo-agent",
        "--distpath", str(ROOT / "dist"),
        "--workpath", str(ROOT / "build"),
        "--specpath", str(ROOT / "build"),
        "--add-data", str(ROOT / "web" / "index.html") + ";web",
        "--add-data", str(ROOT / "web" / "fonts" / "geo-serif.woff2") + ";web/fonts",
        "--add-data", str(ROOT / ".agents" / "skills") + ";.agents/skills",
        "--collect-all", "obspy",
        "--collect-all", "matplotlib",
        "--hidden-import", "tools",
        str(ROOT / "web" / "server.py"),
    ]
    print("PyInstaller:", " ".join(cmd))
    r = subprocess.run(cmd, cwd=str(ROOT))
    if r.returncode != 0:
        raise SystemExit("build failed: %d" % r.returncode)
    out = ROOT / "dist" / "geo-agent"
    exe = out / "geo-agent.exe"
    size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file()) / 1024 / 1024 if out.exists() else 0
    print("OK:", exe, "(folder %.0f MB)" % size)


if __name__ == "__main__":
    main()
