# -*- coding: utf-8 -*-
"""geo-agent web：产品化的本地智能体界面（侧栏技能管理 + 历史会话 + 运行归档 + 报告导出 + 流式对话）。
后端不直接算任何数：把对话交给 Pi（deepseek）→ Pi 读 SKILL.md → 调 run.py → 回结果。
启动: python web/server.py   →  http://127.0.0.1:8770/
"""
import io, json, os, re, shutil, subprocess, sys, threading, queue, time, tempfile, zipfile
from datetime import datetime, timezone
from pathlib import Path
from flask import Flask, request, Response, jsonify, send_file

HERE = Path(__file__).resolve()
ROOT = HERE.parents[1]          # geo-agent/
WEB = HERE.parent
PI_HOME = Path(os.environ.get("USERPROFILE") or os.path.expanduser("~")) / ".pi"
RUNS_DIR = ROOT / "out" / "web_runs"
BACKUP_DIR = ROOT / ".skill_backups"

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 512 * 1024 * 1024  # 512 MB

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


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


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


# ---------------- Pi 会话（历史对话） ----------------

def pi_sessions_dir():
    base = PI_HOME / "agent" / "sessions"
    if not base.exists():
        return None
    guess = "--" + str(ROOT).replace(":", "-").replace("\\", "-").replace("/", "-") + "--"
    d = base / guess
    if d.exists():
        return d
    for c in base.iterdir():
        if c.is_dir() and c.name.endswith("geo-agent--"):
            return c
    return None


def read_session_file(path):
    """返回 [{role:'user'|'assistant', text, tools:[{name,args,result,isError,durationMs}]}], model, updated"""
    msgs = []
    model = ""
    pending_tools = []
    tool_results = {}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return msgs, model, 0
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        t = o.get("type")
        if t == "model_change":
            model = "%s/%s" % (o.get("provider", ""), o.get("modelId", ""))
        elif t == "message":
            m = o.get("message") or {}
            role = m.get("role")
            content = m.get("content")
            if role == "user":
                text = content if isinstance(content, str) else "".join(
                    b.get("text", "") for b in (content or []) if isinstance(b, dict) and b.get("type") == "text")
                if text.strip():
                    msgs.append({"role": "user", "text": text.strip()})
            elif role == "assistant":
                blocks = content if isinstance(content, list) else []
                txt = "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text").strip()
                for b in blocks:
                    if isinstance(b, dict) and b.get("type") == "toolCall":
                        args = b.get("arguments")
                        if not isinstance(args, str):
                            args = json.dumps(args, ensure_ascii=False)
                        pending_tools.append({"id": b.get("id"), "name": b.get("name") or "?", "args": args[:1500],
                                              "result": "", "isError": False, "durationMs": None})
                if txt:
                    msgs.append({"role": "assistant", "text": txt, "tools": pending_tools[:]})
                    pending_tools = []
            elif role == "toolResult":
                cid = m.get("toolCallId")
                content2 = m.get("content")
                res = content2 if isinstance(content2, str) else "".join(
                    b.get("text", "") for b in (content2 or []) if isinstance(b, dict) and b.get("type") == "text")
                tool_results[cid] = {"result": res[:1500], "isError": bool(m.get("isError")), "durationMs": m.get("durationMs")}
    for mt in msgs:
        for tr in mt.get("tools") or []:
            r = tool_results.get(tr.get("id")) or {}
            tr["result"] = r.get("result", "")
            tr["isError"] = r.get("isError", False)
            tr["durationMs"] = r.get("durationMs")
    return msgs, model, path.stat().st_mtime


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


@app.get("/api/history")
def api_history():
    d = pi_sessions_dir()
    if not d:
        return jsonify({"sessions": []})
    out = []
    files = sorted(d.glob("*_web_*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    for f in files[:40]:
        try:
            msgs, model, mtime = read_session_file(f)
        except Exception:
            continue
        if not msgs:
            continue
        sid = f.stem.split("_", 1)[1] if "_" in f.stem else f.stem
        first = next((m["text"] for m in msgs if m["role"] == "user"), sid)
        title = re.sub(r"\s+", " ", first)[:56]
        turns = sum(1 for m in msgs if m["role"] == "user")
        out.append({"id": sid, "title": title, "turns": turns, "model": model,
                    "updated": datetime.fromtimestamp(mtime).strftime("%m-%d %H:%M")})
    return jsonify({"sessions": out})


@app.get("/api/history/<sid>")
def api_history_one(sid):
    sid = re.sub(r"[^A-Za-z0-9_-]", "", sid)
    d = pi_sessions_dir()
    if not d:
        return jsonify({"error": "no sessions"}), 404
    matches = sorted(d.glob("*_%s.jsonl" % sid), key=lambda p: p.stat().st_mtime, reverse=True)
    if not matches:
        return jsonify({"error": "session not found"}), 404
    msgs, model, _ = read_session_file(matches[0])
    return jsonify({"id": sid, "model": model, "messages": msgs})


# ---------------- 技能管理 ----------------

@app.post("/api/skill/upload")
def api_skill_upload():
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"ok": False, "error": "没有文件"}), 400
    if not f.filename.lower().endswith(".zip"):
        return jsonify({"ok": False, "error": "需要 .zip：里面放 SKILL.md 和 run.py（可以多一层文件夹）"}), 400
    tmp = Path(tempfile.mkdtemp(prefix="geoskill_"))
    try:
        zpath = tmp / "upload.zip"
        f.save(str(zpath))
        with zipfile.ZipFile(zpath) as z:
            names = [n for n in z.namelist() if not n.endswith("/")]
            # 安全：拒绝绝对路径与 ..
            for n in names:
                pure = Path(n.replace("\\", "/"))
                if pure.is_absolute() or ".." in pure.parts:
                    return jsonify({"ok": False, "error": "zip 里有非法路径：" + n}), 400
            skill_mds = [n for n in names if n.replace("\\", "/").split("/")[-1] == "SKILL.md"]
            if not skill_mds:
                return jsonify({"ok": False, "error": "zip 里没找到 SKILL.md"}), 400
            skill_md = min(skill_mds, key=lambda n: n.count("/"))
            prefix = skill_md.replace("\\", "/")[:-len("SKILL.md")].rstrip("/")
            if prefix:
                prefix += "/"
            extract_dir = tmp / "x"
            for n in names:
                nn = n.replace("\\", "/")
                if prefix and not nn.startswith(prefix):
                    continue
                rel = nn[len(prefix):] if prefix else nn
                if not rel:
                    continue
                dest = (extract_dir / rel).resolve()
                if not str(dest).startswith(str(extract_dir.resolve())):
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                with z.open(n) as src, open(dest, "wb") as out:
                    shutil.copyfileobj(src, out)
        smd = extract_dir / "SKILL.md"
        meta = {}
        txt = smd.read_text(encoding="utf-8", errors="replace")
        m = re.match(r"^---\s*\n(.*?)\n---", txt, re.S)
        if m:
            for line in m.group(1).splitlines():
                if ":" in line and not line.startswith((" ", "\t")):
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.strip().strip('"').strip("'")
        raw_name = meta.get("name") or (prefix.rstrip("/").split("/")[-1] if prefix else "")
        name = re.sub(r"[^A-Za-z0-9_-]", "", raw_name)[:48]
        if not name:
            name = "skill_" + datetime.now().strftime("%H%M%S")
        checks, warnings = [], []
        checks.append({"item": "frontmatter.name", "ok": bool(meta.get("name")), "detail": meta.get("name", "（缺）")})
        checks.append({"item": "frontmatter.description", "ok": bool(meta.get("description")),
                       "detail": (meta.get("description") or "（缺）")[:80]})
        run_py = extract_dir / "run.py"
        if run_py.exists():
            comp = subprocess.run([sys.executable, "-m", "py_compile", str(run_py)], capture_output=True, text=True, timeout=60)
            shutil.rmtree(str(extract_dir / "__pycache__"), ignore_errors=True)
            if comp.returncode == 0:
                checks.append({"item": "run.py 语法", "ok": True, "detail": "py_compile 通过"})
            else:
                checks.append({"item": "run.py 语法", "ok": False, "detail": (comp.stderr or comp.stdout)[-200:]})
        else:
            warnings.append("没有 run.py：只能给模型当说明用，不能直接跑数据处理")
        if len(skill_mds) > 1:
            warnings.append("zip 里有多个 SKILL.md，只取了最外层的那个")
        target_base = ROOT / ".agents" / "skills"
        target_base.mkdir(parents=True, exist_ok=True)
        target = target_base / name
        if target.exists():
            BACKUP_DIR.mkdir(exist_ok=True)
            b = BACKUP_DIR / (name + "_" + datetime.now().strftime("%Y%m%d_%H%M%S"))
            shutil.move(str(target), str(b))
            warnings.append("已覆盖旧技能（旧版备份到 .skill_backups/%s）" % b.name)
        shutil.move(str(extract_dir), str(target))
        files = sorted(str(p.relative_to(target)).replace("\\", "/") + "/" if p.is_dir() else str(p.relative_to(target)).replace("\\", "/")
                       for p in target.rglob("*"))
        return jsonify({"ok": True, "name": name, "dir": ".agents/skills/" + name, "files": files,
                        "checks": checks, "warnings": warnings})
    except Exception as e:
        return jsonify({"ok": False, "error": "解压/安装失败：" + str(e)}), 500
    finally:
        shutil.rmtree(str(tmp), ignore_errors=True)


@app.delete("/api/skill/<name>")
def api_skill_delete(name):
    name = re.sub(r"[^A-Za-z0-9_-]", "", name)
    base = (ROOT / ".agents" / "skills").resolve()
    target = (base / name).resolve()
    if not str(target).startswith(str(base)) or not target.exists() or not (target / "SKILL.md").exists():
        return jsonify({"ok": False, "error": "技能不存在"}), 404
    BACKUP_DIR.mkdir(exist_ok=True)
    b = BACKUP_DIR / (name + "_deleted_" + datetime.now().strftime("%Y%m%d_%H%M%S"))
    shutil.move(str(target), str(b))
    return jsonify({"ok": True, "backup": ".skill_backups/" + b.name})


# ---------------- 文件 / 上传 ----------------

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


# ---------------- 对话（SSE） + 运行归档 ----------------

def tool_text(result):
    try:
        if isinstance(result, dict):
            c = result.get("content")
            if isinstance(c, str):
                return c
            if isinstance(c, list):
                return "".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    except Exception:
        pass
    return ""


@app.post("/api/chat")
def api_chat():
    data = request.get_json(silent=True) or {}
    message = (data.get("message") or "").strip()
    raw_sid = (data.get("session") or "default").strip()
    sid = re.sub(r"[^A-Za-z0-9_-]", "", raw_sid)[:48] or "default"
    pi_sid = sid if sid.startswith("web_") else ("web_" + sid)
    model = data.get("model") if data.get("model") in MODELS else DEFAULT_MODEL
    if not message:
        return jsonify({"error": "empty message"}), 400

    def gen():
        cli = find_cli()
        node = shutil.which("node") or "node"
        cmd = [node, cli, "--mode", "rpc", "--session-id", pi_sid, "--model", model]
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

        run = {"session": pi_sid, "model": model, "prompt": message, "started_at": now_iso(),
               "text": "", "tools": [], "error": None, "ended_at": None}
        tool_by_id = {}
        errors = []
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
                    err = ev.get("error") or "pi command failed"
                    errors.append(err)
                    yield emit({"type": "error", "error": err})
                    break
                elif t == "message_update":
                    ae = ev.get("assistantMessageEvent") or {}
                    if ae.get("type") == "text_delta" and ae.get("delta"):
                        run["text"] += ae["delta"]
                        yield emit({"type": "text", "delta": ae["delta"]})
                elif t == "tool_execution_start":
                    args = json.dumps(ev.get("args") or {}, ensure_ascii=False)
                    rec = {"id": ev.get("toolCallId"), "tool": ev.get("toolName"), "args": args[:2000],
                           "result": "", "isError": False, "durationMs": None}
                    tool_by_id[rec["id"]] = rec
                    run["tools"].append(rec)
                    yield emit({"type": "tool_start", "id": rec["id"], "tool": rec["tool"], "args": rec["args"][:1500]})
                elif t == "tool_execution_end":
                    cid = ev.get("toolCallId")
                    rec = tool_by_id.get(cid)
                    rtxt = tool_text(ev.get("result"))[:1500]
                    if rec is not None:
                        rec["result"] = rtxt
                        rec["isError"] = bool(ev.get("isError"))
                        rec["durationMs"] = ev.get("durationMs")
                    yield emit({"type": "tool_end", "id": cid, "tool": ev.get("toolName"),
                                "isError": bool(ev.get("isError")), "durationMs": ev.get("durationMs"), "result": rtxt[:1200]})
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
            run["ended_at"] = now_iso()
            if errors:
                run["error"] = "; ".join(errors)
            try:
                RUNS_DIR.mkdir(parents=True, exist_ok=True)
                ts = datetime.now().strftime("%Y%m%d-%H%M%S")
                stem = ts + "_" + pi_sid.replace("web_", "")
                (RUNS_DIR / (stem + ".json")).write_text(json.dumps(run, ensure_ascii=False, indent=2), encoding="utf-8")
                md = ["# geo-agent 运行记录", "",
                      "- 会话：`%s`" % run["session"], "- 模型：`%s`" % run["model"],
                      "- 开始：%s" % run["started_at"], "- 结束：%s" % (run["ended_at"] or ""), "",
                      "## 提问", "", run["prompt"], "", "## 工具调用", ""]
                for i, tr in enumerate(run["tools"], 1):
                    md.append("%d. `%s`%s — %s" % (i, tr["tool"], "（失败）" if tr["isError"] else "",
                                                    ("%.1fs" % (tr["durationMs"] / 1000.0)) if tr.get("durationMs") else ""))
                    md.append("   - args: `%s`" % tr["args"].replace("\n", " ")[:300].replace("`", "'"))
                md += ["", "## 回答", "", run["text"] or "（无文本）", ""]
                (RUNS_DIR / (stem + ".md")).write_text("\n".join(md), encoding="utf-8")
            except Exception:
                pass

    return Response(gen(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


if __name__ == "__main__":
    port = int(os.environ.get("GEO_AGENT_PORT", "8770"))
    print("geo-agent web on http://127.0.0.1:%d" % port)
    app.run(host="127.0.0.1", port=port, threaded=True, use_reloader=False)
