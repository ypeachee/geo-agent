# -*- coding: utf-8 -*-
"""skillhub —— 把 skills/<name>/SKILL.md 声明的技能，变成模型可调用的工具。

约定（SKILL.md）：
---
name: noise_xcorr
description: 一句话说明这个 skill 干什么、输出什么
entry: run.py
params:
  - name: sta1
    type: string
    description: ...
    required: true
  - name: fmin
    type: number
    description: ...
---
（正文：用法、限制、示例）

作用：
  discover()      —— 扫描 skills/*/SKILL.md，返回已安装的 skill 列表
  tool_schemas()  —— 转成 OpenAI / Ollama 的 function-calling schema
  run_skill()     —— 执行：python <entry> --参数 值 ...，取 stdout 最后一行 JSON

新增一个 skill = 新建一个目录 + 一份 SKILL.md + 一个脚本，不用改 agent.py。
"""
import json
import os
import subprocess
import sys

import yaml

BASE = os.path.dirname(os.path.abspath(__file__))
SKILLS_DIR = os.path.join(BASE, "skills")


def _frontmatter(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            try:
                return yaml.safe_load(parts[1]) or {}
            except Exception:
                return {}
    return {}


def discover():
    skills = []
    if not os.path.isdir(SKILLS_DIR):
        return skills
    for name in sorted(os.listdir(SKILLS_DIR)):
        d = os.path.join(SKILLS_DIR, name)
        md = os.path.join(d, "SKILL.md")
        if not os.path.isfile(md):
            continue
        meta = _frontmatter(md)
        entry = meta.get("entry") or "run.py"
        if not os.path.isfile(os.path.join(d, entry)):
            continue
        skills.append({
            "name": meta.get("name") or name,
            "description": (meta.get("description") or "").strip(),
            "entry": entry,
            "params": meta.get("params") or [],
            "triggers": meta.get("triggers") or [],
            "dir": d,
        })
    return skills


def _schema(s):
    props, required = {}, []
    for p in s["params"]:
        props[p["name"]] = {
            "type": p.get("type", "string"),
            "description": p.get("description", ""),
        }
        if p.get("required"):
            required.append(p["name"])
    return {
        "type": "function",
        "function": {
            "name": s["name"],
            "description": s["description"][:600],
            "parameters": {"type": "object", "properties": props, "required": required},
        },
    }


def tool_schemas():
    return [_schema(s) for s in discover()]


def _resolve(value, skill_dir):
    """相对路径：先看技能目录，再看仓库根目录；找不到就原样返回。"""
    if not isinstance(value, str) or not value or os.path.isabs(value):
        return value
    for base in (skill_dir, BASE):
        cand = os.path.join(base, value)
        if os.path.exists(cand):
            return os.path.abspath(cand)
    return value


def run_skill(name, args=None):
    s = next((x for x in discover() if x["name"] == name), None)
    if s is None:
        return {"error": "未找到 skill：%s" % name}
    args = dict(args or {})
    cmd = [sys.executable, s["entry"]]
    for k, v in args.items():
        if v is None or v == "":
            continue
        if isinstance(v, bool):
            if v:
                cmd.append("--%s" % k)
            continue
        cmd += ["--%s" % k, _resolve(str(v), s["dir"])]
    try:
        p = subprocess.run(cmd, cwd=s["dir"], capture_output=True, text=True,
                           timeout=1800)
    except Exception as exc:
        return {"error": "执行失败：%s" % exc}
    out = (p.stdout or "").strip()
    if p.returncode != 0:
        return {"error": "exit %s" % p.returncode, "stderr": (p.stderr or "")[-800:]}
    try:
        return json.loads(out.splitlines()[-1])
    except Exception:
        return {"raw": out[-800:]}


def _runner(name):
    def call(**kwargs):
        return run_skill(name, kwargs)
    return call


# 给 agent.py 用：name -> 可调用对象
def runners():
    return {s["name"]: _runner(s["name"]) for s in discover()}


if __name__ == "__main__":
    if len(sys.argv) == 1:
        print(json.dumps([{k: v[k] for k in ("name", "description", "dir")} for v in discover()],
                         ensure_ascii=False, indent=2))
    else:
        print(json.dumps(run_skill(sys.argv[1], dict(
            a.lstrip("-").split("=", 1) for a in sys.argv[2:] if "=" in a)),
            ensure_ascii=False))
