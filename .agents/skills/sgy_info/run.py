# -*- coding: utf-8 -*-
"""读 SEG-Y 文件头/道头概要（炮数、每炮道数、采样、记录长、炮检距/坐标范围、文件头一致性警告）。
用法: python run.py --sgy data/LG2D-db-shot.sgy
"""
import argparse, json, os, sys
from pathlib import Path
HERE = Path(__file__).resolve()
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT))
import tools  # noqa: E402

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sgy", required=True)
    a = ap.parse_args()
    os.chdir(ROOT)
    r = tools.read_sgy(a.sgy)
    print(json.dumps(r, ensure_ascii=False))

if __name__ == "__main__":
    main()
