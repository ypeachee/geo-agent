# -*- coding: utf-8 -*-
"""geo-agent web：产品化的本地智能体界面（侧栏技能列表 + 流式对话 + 工具调用卡片）。
后端不直接算任何数：把对话交给 Pi（deepseek）→ Pi 读 SKILL.md → 调 run.py → 回结果。
启动: python web/server.py   →  http://127.0.0.1:8770/
"""
import json, os, re, shutil, subprocess, sys, threading, queue, time
from pathlib import Path
from flask import Flask, request, Response, jsonify, send_file

HERE = Path(__file__).resolve()
ROOT = HERE.parents[1]          # geo-agent/
WEB = HERE.parent
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 512 * 1024 * 1024  # 512 MB 上传上限

MODELS = ["deepseek/deepseek-flash", "deepseek/deepseek-v4-pro"]
DEFAULT_MODEL = "deepseek/deepseek-flash"

BUILTIN_TOOLS = [
    {"name": "list_channels", "label": "列通道", "group": "数据"},
    {"name": "load_trace", "label": "读道", "group": "数据"},
    {"name": "read_sgy", "label": "读 SEG-Y 头", "group": "数据"},
    {"name": "bandpass_filter", "label": "带通滤波", "group": "处理"},
    {"name": "pick_p", "label": "STA/LTA 拾 P", "group": "处理"},
    {"name": "pick_sgy", "label": "逐道 AIC 拾初至", "group": "处理"},
    {"name": "verify_pick", "label": "miniSEED 自检", "group": "质检"},
    {"name": "verify_sgy", "label": "SEG-Y 自检", "group": "质检"},
    {"name": "repick_consensus", "label": "共识重拾", "group": "重拾"},
    {"name": "repick_sgy_consensus", "label": "SEG-Y 共识重拾", "group": "重拾"},
    {"name": "plot_waveform", "label": "画波形", "group": "出图"},
    {"name": "plot_sgy", "label": "画炮集", "group": "出图"},
]


def find_cli():
    cands = [
        os.path.join(os.environ.get("APPDATA", ""), "npm", "node_modules", "@earendil-works", "pi-coding-agent", "dist", "bundle", "cli.js"),
        r"D:\GPT\CData\AppData\Roaming\npm\node_modules\@earendil-works\pi-coding-agent\dist\bundle\cli.js",
    ]
    for c in cands:
        if os.path.exists(c):
            return c
    raise RuntimeError("pi-coding-agent cli.js not found")


def parse_skill(path):
    txt = path.read_text(encoding="utf-8", errors="replace")
    meta = {}
    m = re.match(r"^---\s*\n(.*?)\n---", txt, re.S)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line and not line.startswith((" ", "\t")):
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip().strip('"').strip("'")
    return {
        "name": meta.get("name") or path.parent.name,
        "description": meta.get("description", ""),
        "dir": str(path.parent.relative_to(ROOT)).replace("\\", "/"),
    }


def scan_skills():
    found = {}
    for base, source in ((ROOT / ".agents" / "skills", "pi"), (ROOT / "skills", "hub")):
        if not base.exists():
            continue
        for p in sorted(base.glob("*/SKILL.md")):
            try:
                s = parse_skill(p)
            except Exception:
                continue
            if s["name"] in found and found[s["name"]]["source"] == "pi":
                continue
            s["source"] = source
            found[s["name"]] = s
    return list(found.values())


@app.get("/")
def index():
    return send_file(str(WEB / "index.html"))


@app.get("/fonts/<path:fn>")
def fonts(fn):
    base = (WEB / "fonts").resolve()
    p = (base / fn).resolve()
    if not str(p).startswith(str(base)) or not p.is_file():
        return ("not found", 404)
    return send_file(str(p))


@app.get("/api/skills")
def api_skills():
    return jsonify({"skills": scan_skills(), "builtin_tools": BUILTIN_TOOLS, "models": MODELS, "default_model": DEFAULT_MODEL})


@app.get("/api/file")
def api_file():
    rel = request.args.get("path", "")
    try:
        p = (ROOT / rel).resolve()
    except Exception:
        return ("bad path", 400)
    root = ROOT.resolve()
    allowed = [root / "out", root / "docs", root / "data"]
    if not any(str(p).startswith(str(a)) for a in allowed) or not p.exists() or not p.is_file():
        return ("not found", 404)
    return send_file(str(p))


@app.errorhandler(413)
def too_large(e):
    return jsonify({"error": "文件超过 512 MB 上限"}), 413


@app.post("/api/upload")
def api_upload():
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"error": "no file"}), 400
    name = os.path.basename(f.filename.replace("\\", "/"))
    name = re.sub(r'[^\w\u4e00-\u9fa5.\-()+]', "_", name)[:120] or "upload.bin"
    up = ROOT / "data" / "uploads"
    up.mkdir(parents=True, exist_ok=True)
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    dest = up / name
    i = 1
    while dest.exists():
        dest = up / (f"{stem}_{i}{('.' + ext) if ext else ''}")
        i += 1
    try:
        f.save(str(dest))
    except Exception as e:
        return jsonify({"error": "保存失败：" + str(e)}), 500
    rel = str(dest.relative_to(ROOT)).replace("\\", "/")
    return jsonify({"path": rel, "name": dest.name, "size": dest.stat().st_size})


@app.post("/api/chat")
def api_chat():
    data = request.get_json(silent=True) or {}
    message = (data.get("message") or "").strip()
    sid = re.sub(r"[^A-Za-z0-9_-]", "", data.get("session") or "default")[:40] or "default"
    model = data.get("model") if data.get("model") in MODELS else DEFAULT_MODEL
    if not message:
        return jsonify({"error": "empty message"}), 400

    def gen():
        cli = find_cli()
        node = shutil.which("node") or "node"
        cmd = [node, cli, "--mode", "rpc", "--session-id", "web_" + sid, "--model", model]
        proc = subprocess.Popen(cmd, cwd=str(ROOT), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, bufsize=0)
        q = queue.Queue()

        def reader():
            try:
                for raw in iter(proc.stdout.readline, b""):
                    q.put(raw)
            finally:
                q.put(None)

        threading.Thread(target=reader, daemon=True).start()

        def send(obj):
            try:
                proc.stdin.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
                proc.stdin.flush()
            except Exception:
                pass

        def emit(obj):
            return "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"

        try:
            send({"id": "p1", "type": "prompt", "message": message})
            deadline = time.time() + 900
            while time.time() < deadline:
                try:
                    raw = q.get(timeout=0.5)
                except queue.Empty:
                    if proc.poll() is not None:
                        break
                    continue
                if raw is None:
                    break
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                t = ev.get("type")
                if t == "response" and ev.get("success") is False:
                    yield emit({"type": "error", "error": ev.get("error") or "pi command failed"})
                    break
                elif t == "message_update":
                    ae = ev.get("assistantMessageEvent") or {}
                    if ae.get("type") == "text_delta" and ae.get("delta"):
                        yield emit({"type": "text", "delta": ae["delta"]})
                elif t == "tool_execution_start":
                    args = ev.get("args") or {}
                    yield emit({"type": "tool_start", "id": ev.get("toolCallId"), "tool": ev.get("toolName"),
                                "args": json.dumps(args, ensure_ascii=False)[:400]})
                elif t == "tool_execution_end":
                    yield emit({"type": "tool_end", "id": ev.get("toolCallId"), "tool": ev.get("toolName"),
                                "isError": bool(ev.get("isError")), "durationMs": ev.get("durationMs")})
                elif t == "agent_settled":
                    break
            yield emit({"type": "done"})
        finally:
            try:
                proc.stdin.close()
            except Exception:
                pass
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()

    return Response(gen(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


if __name__ == "__main__":
    port = int(os.environ.get("GEO_AGENT_PORT", "8770"))
    print("geo-agent web on http://127.0.0.1:%d" % port)
    app.run(host="127.0.0.1", port=port, threaded=True, use_reloader=False)
