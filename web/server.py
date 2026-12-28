# -*- coding: utf-8 -*-
"""geo-agent web：独立运行的本地智能体（不再依赖 Pi CLI）。
别人拿到后：装 Python → 双击 start_web.bat → 点「设置」填自己的 DeepSeek API Key → 直接用。
后端不直接算任何数：DeepSeek 只做选技能/读结果/写分析，数值全部由 .agents/skills/*/run.py 的 Python 工具算出。
启动: python web/server.py   →  http://127.0.0.1:8770/
"""
import io, json, os, re, shlex, shutil, subprocess, sys, threading, queue, time, tempfile, zipfile
import urllib.request, urllib.error
from datetime import datetime, timezone
from pathlib import Path
from flask import Flask, request, Response, jsonify, send_file

HERE = Path(__file__).resolve()
FROZEN = bool(getattr(sys, "frozen", False))
RES = Path(getattr(sys, "_MEIPASS", str(Path(sys.executable).parent))) if FROZEN else HERE.parents[1]
if FROZEN:
    WORK = Path(os.environ.get("USERPROFILE") or os.path.expanduser("~")) / "geo-agent"
    ROOT = WORK
    WEB = WORK / "web"
    os.environ["GEO_AGENT_ROOT"] = str(WORK)
    try:
        os.chdir(str(RES))  # frozen 时 obspy/matplotlib 用相对模块路径找数据；先切到 _MEIPASS
    except Exception:
        pass
else:
    WORK = HERE.parents[1]
    ROOT = HERE.parents[1]          # geo-agent/
    WEB = HERE.parent


def _bootstrap_frozen():
    """exe 模式：把打包进来的 web 资源与默认技能释放到可写工作目录（保留用户已装技能）。"""
    if not FROZEN:
        return
    for sub in ("web/fonts", ".agents/skills", "data/uploads", "out/web_runs"):
        (WORK / sub).mkdir(parents=True, exist_ok=True)
    src_web = RES / "web"
    if (src_web / "index.html").exists():
        shutil.copyfile(str(src_web / "index.html"), str(WEB / "index.html"))
    if (src_web / "fonts").exists():
        for f in (src_web / "fonts").iterdir():
            if f.is_file():
                shutil.copyfile(str(f), str(WEB / "fonts" / f.name))
    src_sk = RES / ".agents" / "skills"
    if src_sk.exists():
        for f in src_sk.rglob("*"):
            if f.is_dir():
                continue
            rel = f.relative_to(src_sk)
            dst = WORK / ".agents" / "skills" / rel
            if not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(str(f), str(dst))


_bootstrap_frozen()
RUNS_DIR = ROOT / "out" / "web_runs"
SESS_DIR = WEB / "data" / "sessions"
BACKUP_DIR = ROOT / ".skill_backups"
CONFIG_PATH = Path(os.environ.get("USERPROFILE") or os.path.expanduser("~")) / ".geo-agent" / "config.json"
try:  # 让 PyInstaller 把 tools 一起打进 exe（frozen 模式下技能进程内调用）
    import tools as _tools  # noqa: F401
except Exception:
    pass

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 512 * 1024 * 1024

MODELS = ["deepseek-flash", "deepseek-v4-pro"]
DEFAULT_MODEL = "deepseek-flash"
DEFAULT_BASE = "https://api.deepseek.com"
PROVIDERS = [
    {"id": "deepseek", "label": "DeepSeek", "base_url": "https://api.deepseek.com", "models": ["deepseek-flash", "deepseek-v4-pro"]},
    {"id": "openai", "label": "OpenAI", "base_url": "https://api.openai.com/v1", "models": ["gpt-4.1", "gpt-4o", "gpt-4o-mini"]},
    {"id": "qwen", "label": "通义千问 Qwen（阿里云）", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "models": ["qwen-plus", "qwen-max", "qwen-turbo"]},
    {"id": "kimi", "label": "Moonshot Kimi", "base_url": "https://api.moonshot.cn/v1", "models": ["kimi-k2-turbo-preview", "moonshot-v1-8k"]},
    {"id": "zhipu", "label": "智谱 GLM", "base_url": "https://open.bigmodel.cn/api/paas/v4", "models": ["glm-4-plus", "glm-4-flash"]},
    {"id": "siliconflow", "label": "硅基流动 SiliconFlow", "base_url": "https://api.siliconflow.cn/v1", "models": ["deepseek-ai/DeepSeek-V3", "Qwen/Qwen2.5-72B-Instruct"]},
    {"id": "openrouter", "label": "OpenRouter", "base_url": "https://openrouter.ai/api/v1", "models": ["openai/gpt-4o-mini", "anthropic/claude-3.7-sonnet", "google/gemini-2.5-flash"]},
    {"id": "ollama", "label": "本地 Ollama（OpenAI 兼容）", "base_url": "http://127.0.0.1:11434/v1", "models": ["qwen3:8b"]},
    {"id": "custom", "label": "自定义（任意 OpenAI 兼容接口）", "base_url": "", "models": []},
]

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


# ---------------- 配置 / API key ----------------

def load_config():
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_config(cfg):
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def get_base_url():
    cfg = load_config()
    return (cfg.get("base_url") or os.environ.get("DEEPSEEK_BASE_URL") or DEFAULT_BASE).rstrip("/")


def get_model():
    cfg = load_config()
    return cfg.get("model") or DEFAULT_MODEL


def get_api_key(base_url=None):
    cfg = load_config()
    base = (base_url or get_base_url()).rstrip("/")
    keys = cfg.get("keys") or {}
    k = (keys.get(base) or cfg.get("api_key") or "").strip()
    if not k:
        k = (os.environ.get("DEEPSEEK_API_KEY") or "").strip() if "deepseek" in base else ""
    if not k and "deepseek" in base:
        p = Path.home() / ".pi" / "agent" / "auth.json"
        try:
            k = (json.loads(p.read_text(encoding="utf-8")).get("deepseek") or {}).get("key") or ""
        except Exception:
            k = ""
    return k


# ---------------- 技能扫描 ----------------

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
            s["path"] = str(p)
            s["has_run"] = (p.parent / "run.py").exists()
            if s["name"] in found and found[s["name"]]["source"] == "pi":
                continue
            s["source"] = source
            found[s["name"]] = s
    return list(found.values())


# ---------------- 会话存储 ----------------

def sess_path(sid):
    return SESS_DIR / (sid + ".json")


def load_session(sid):
    try:
        return json.loads(sess_path(sid).read_text(encoding="utf-8"))
    except Exception:
        return {"id": sid, "title": "", "model": get_model(), "updated": now_iso(), "messages": [], "display": []}


def save_session(sess):
    SESS_DIR.mkdir(parents=True, exist_ok=True)
    sess["updated"] = now_iso()
    if len(sess.get("messages", [])) > 80:
        sess["messages"] = sess["messages"][:1] + sess["messages"][-79:]
    sess_path(sess["id"]).write_text(json.dumps(sess, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------- DeepSeek 直连 ----------------

def skill_tools(skills):
    names = [s["name"] for s in skills if s.get("has_run")]
    base_read = {"type": "function", "function": {
        "name": "read_skill",
        "description": "读取某个技能（SKILL.md）的完整说明：怎么调用 run.py、参数含义、结果必须写成的格式。动手前先读它。",
        "parameters": {"type": "object", "properties": {"name": {"type": "string", "description": "技能名"}}, "required": ["name"]}}}
    run_params = {"type": "object", "properties": {
        "skill": {"type": "string", "description": "技能名"},
        "args": {"type": "string", "description": "传给 run.py 的命令行参数，如 --sgy data/uploads/x.sgy --shot_id 58（路径用项目内相对路径或绝对路径）"}},
        "required": ["skill", "args"]}
    if names:
        base_read["function"]["parameters"]["properties"]["name"]["enum"] = [s["name"] for s in skills]
        run_params["properties"]["skill"]["enum"] = names
    return [base_read, {"type": "function", "function": {
        "name": "run_skill",
        "description": "运行技能 .agents/skills/<skill>/run.py，返回它的 stdout/stderr（通常是 JSON 结果）。所有数值必须来自这里。",
        "parameters": run_params}}]


def build_system_prompt(skills):
    lines = ["你是 geo-agent（地震数据处理智能体），用中文回答。"]
    lines.append("项目目录：" + str(ROOT))
    lines.append("可用技能（放在 .agents/skills/）：")
    for s in skills:
        lines.append("- %s：%s" % (s["name"], s["description"]))
    lines += [
        "规则：",
        "1. 先用 read_skill 读技能说明，再按说明用 run_skill 调用（参数用项目内相对路径或绝对路径）。",
        "2. 所有数值必须来自工具输出，不得编造；工具失败或结果为空要如实说明。",
        "3. 最终回答按该技能说明里要求的格式输出（通常是 5 节专业分析 + 一行“结论：通过 / 未通过，建议人工复核”）。",
        "4. 结果里如果有 out/xxx.png 图片路径要写出来；不要虚构文件或图。",
        "5. 简短的中途说明可以写，但最终以专业分析为主。",
    ]
    return "\n".join(lines)


def deepseek_stream(messages, tools, model, api_key, base_url):
    """yield 事件 dict: {type:'content'|'reasoning'|'tool_delta'|'finish'|'error'}"""
    payload = {"model": model, "messages": messages, "tools": tools, "tool_choice": "auto",
               "stream": True, "max_tokens": 6000}
    req = urllib.request.Request(base_url + "/chat/completions", data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + api_key})
    try:
        r = urllib.request.urlopen(req, timeout=300)
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "replace")[:400]
        except Exception:
            body = ""
        yield {"type": "error", "error": "API HTTP %s：%s" % (e.code, body)}
        return
    except Exception as e:
        yield {"type": "error", "error": "API 连接失败：" + str(e)}
        return
    try:
        with r:
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data: "):
                    continue
                data = line[6:].strip()
                if data == "[DONE]":
                    break
                try:
                    j = json.loads(data)
                except Exception:
                    continue
                ch = (j.get("choices") or [{}])[0]
                d = ch.get("delta") or {}
                if d.get("content"):
                    yield {"type": "content", "delta": d["content"]}
                if d.get("reasoning_content"):
                    yield {"type": "reasoning", "delta": d["reasoning_content"]}
                for tc in (d.get("tool_calls") or []):
                    yield {"type": "tool_delta", "delta": tc}
                if ch.get("finish_reason"):
                    yield {"type": "finish", "finish": ch["finish_reason"]}
    except Exception as e:
        yield {"type": "error", "error": "API 流读取失败：" + str(e)}


def split_args(args_str):
    if not args_str:
        return []
    try:
        toks = shlex.split(args_str, posix=False)
    except Exception:
        toks = args_str.split()
    return [t[1:-1] if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'" else t for t in toks]


def do_tool_call(name, arguments_raw, skills_by_name):
    """返回 (ok, result_text)"""
    try:
        args = json.loads(arguments_raw or "{}")
    except Exception:
        return False, "参数不是合法 JSON：" + (arguments_raw or "")[:200]
    if name == "read_skill":
        nm = args.get("name") or ""
        s = skills_by_name.get(nm)
        if not s:
            return False, "没有这个技能：%s；可用：%s" % (nm, ", ".join(skills_by_name))
        try:
            txt = Path(s["path"]).read_text(encoding="utf-8", errors="replace")
        except Exception as e:
            return False, "读取 SKILL.md 失败：" + str(e)
        return True, txt[:9000]
    if name == "run_skill":
        nm = args.get("skill") or ""
        s = skills_by_name.get(nm)
        if not s:
            return False, "没有这个技能：%s；可用：%s" % (nm, ", ".join(skills_by_name))
        run_py = Path(s["path"]).parent / "run.py"
        if not run_py.exists():
            return False, "技能 %s 没有 run.py，只能读说明" % nm
        argv = split_args(args.get("args") or "")
        if FROZEN:
            import runpy, contextlib
            buf, ebuf = io.StringIO(), io.StringIO()
            old_argv, old_cwd = sys.argv[:], os.getcwd()
            sys.argv = [str(run_py)] + argv
            code = 0
            try:
                os.chdir(str(ROOT))
                with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(ebuf):
                    try:
                        runpy.run_path(str(run_py), run_name="__main__")
                    except SystemExit as e:
                        code = int(e.code) if isinstance(e.code, int) else (0 if e.code is None else 1)
            except Exception as e:
                return False, "运行失败：" + str(e) + "\n" + ebuf.getvalue()[-800:]
            finally:
                sys.argv = old_argv
                os.chdir(old_cwd)
            out, err = buf.getvalue().strip(), ebuf.getvalue().strip()
            res = out[-5000:]
            if code != 0:
                res = (res + "\n[exit=%d]\n" % code + err[-1500:]).strip()
            if not res:
                res = ("（无输出，exit=%d）" % code) + (("\n" + err[-800:]) if err else "")
            return code == 0, res
        try:
            p = subprocess.run([sys.executable, str(run_py)] + argv, cwd=str(ROOT), capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=300)
        except subprocess.TimeoutExpired:
            return False, "运行超时（300s）"
        except Exception as e:
            return False, "运行失败：" + str(e)
        out = (p.stdout or "").strip()
        err = (p.stderr or "").strip()
        res = out[-5000:]
        if p.returncode != 0:
            res = (res + "\n[exit=%d]\n" % p.returncode + err[-1500:]).strip()
        if not res:
            res = ("（无输出，exit=%d）" % p.returncode) + (("\n" + err[-800:]) if err else "")
        return p.returncode == 0, res
    return False, "未知工具：" + name


# ---------------- 路由 ----------------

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


@app.get("/api/settings")
def api_settings_get():
    base = get_base_url(); key = get_api_key(base); model = get_model()
    return jsonify({"has_key": bool(key), "masked": ("…" + key[-4:]) if key else "", "base_url": base, "model": model,
                    "providers": PROVIDERS, "models": MODELS})


@app.post("/api/settings")
def api_settings_post():
    data = request.get_json(silent=True) or {}
    cfg = load_config()
    base = (data.get("base_url") or cfg.get("base_url") or DEFAULT_BASE).strip().rstrip("/")
    if not (base.startswith("http://") or base.startswith("https://")):
        return jsonify({"error": "Base URL 必须以 http:// 或 https:// 开头"}), 400
    model = (data.get("model") or cfg.get("model") or DEFAULT_MODEL).strip()[:80]
    cfg["base_url"] = base
    cfg["model"] = model
    if data.get("provider"):
        cfg["provider"] = str(data.get("provider"))[:40]
    api_key = (data.get("api_key") or "").strip()
    if api_key:
        keys = cfg.get("keys") or {}
        keys[base] = api_key
        cfg["keys"] = keys
        if "deepseek" in base:
            cfg["api_key"] = api_key
    save_config(cfg)
    return api_settings_get()


@app.post("/api/settings/test")
def api_settings_test():
    key = get_api_key()
    if not key:
        return jsonify({"ok": False, "error": "还没有填写 API Key"}), 400
    payload = {"model": get_model(), "messages": [{"role": "user", "content": "只回答 OK"}], "max_tokens": 20, "stream": False}
    req = urllib.request.Request(get_base_url() + "/chat/completions", data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            j = json.loads(r.read().decode("utf-8", "replace"))
        return jsonify({"ok": True, "model": j.get("model", ""), "reply": ((j.get("choices") or [{}])[0].get("message") or {}).get("content", "")[:40]})
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        return jsonify({"ok": False, "error": "HTTP %s：%s" % (e.code, body)})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)})


@app.get("/api/history")
def api_history():
    if not SESS_DIR.exists():
        return jsonify({"sessions": []})
    out = []
    for f in sorted(SESS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:40]:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        disp = d.get("display") or []
        if not disp:
            continue
        turns = sum(1 for m in disp if m.get("role") == "user")
        out.append({"id": d.get("id", f.stem), "title": d.get("title") or "（无标题）", "turns": turns,
                    "model": d.get("model", ""), "updated": str(d.get("updated", ""))[:16].replace("T", " ")})
    return jsonify({"sessions": out})


@app.get("/api/history/<sid>")
def api_history_one(sid):
    sid = re.sub(r"[^A-Za-z0-9_-]", "", sid)
    if not sess_path(sid).exists():
        return jsonify({"error": "session not found"}), 404
    d = load_session(sid)
    return jsonify({"id": sid, "model": d.get("model", ""), "messages": d.get("display") or []})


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
                with z.open(n) as src, open(dest, "wb") as out_f:
                    shutil.copyfileobj(src, out_f)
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
        name = re.sub(r"[^A-Za-z0-9_-]", "", raw_name)[:48] or ("skill_" + datetime.now().strftime("%H%M%S"))
        checks, warnings = [], []
        checks.append({"item": "frontmatter.name", "ok": bool(meta.get("name")), "detail": meta.get("name", "（缺）")})
        checks.append({"item": "frontmatter.description", "ok": bool(meta.get("description")),
                       "detail": (meta.get("description") or "（缺）")[:80]})
        run_py = extract_dir / "run.py"
        if run_py.exists():
            comp = subprocess.run([sys.executable, "-m", "py_compile", str(run_py)], capture_output=True, text=True, timeout=60)
            shutil.rmtree(str(extract_dir / "__pycache__"), ignore_errors=True)
            checks.append({"item": "run.py 语法", "ok": comp.returncode == 0,
                           "detail": "py_compile 通过" if comp.returncode == 0 else (comp.stderr or comp.stdout)[-200:]})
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
        files = sorted(str(p.relative_to(target)).replace("\\", "/") + ("/" if p.is_dir() else "") for p in target.rglob("*"))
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


# ---------------- 对话（SSE，自己的 agent loop） ----------------

@app.post("/api/chat")
def api_chat():
    data = request.get_json(silent=True) or {}
    message = (data.get("message") or "").strip()
    sid = re.sub(r"[^A-Za-z0-9_-]", "", (data.get("session") or "default"))[:48] or "default"
    model = (data.get("model") or get_model() or DEFAULT_MODEL).strip()[:80] or DEFAULT_MODEL
    if not message:
        return jsonify({"error": "empty message"}), 400

    def gen():
        def emit(obj):
            return "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"

        run = {"session": sid, "model": model, "prompt": message, "started_at": now_iso(),
               "text": "", "tools": [], "error": None, "ended_at": None}
        base_url = get_base_url()
        api_key = get_api_key(base_url)
        if not api_key:
            err = "还没有配置 API Key：点右上角「设置」，填入你的 DeepSeek API Key 后就能用。"
            run["error"] = err
            yield emit({"type": "error", "error": err})
            yield emit({"type": "done"})
            return
        skills = scan_skills()
        skills_by_name = {s["name"]: s for s in skills}
        tools = skill_tools(skills)
        sess = load_session(sid)
        sess["model"] = model
        if not sess.get("title"):
            sess["title"] = re.sub(r"\s+", " ", message)[:56]
        messages = sess.get("messages") or [{"role": "system", "content": build_system_prompt(skills)}]
        messages[0] = {"role": "system", "content": build_system_prompt(skills)}
        messages.append({"role": "user", "content": message})
        turn_text = ""
        turn_tools = []
        tool_rec_by_id = {}
        errors = []
        try:
            yield emit({"type": "meta", "session": sid, "model": model})
            for step in range(8):
                content = ""
                reasoning = ""
                tool_calls = []
                finish = None
                for ev in deepseek_stream(messages, tools, model, api_key, base_url):
                    if ev["type"] == "content":
                        content += ev["delta"]
                        turn_text += ev["delta"]
                        yield emit({"type": "text", "delta": ev["delta"]})
                    elif ev["type"] == "reasoning":
                        reasoning += ev["delta"]
                    elif ev["type"] == "tool_delta":
                        tc = ev["delta"]
                        i = tc.get("index", 0)
                        while len(tool_calls) <= i:
                            tool_calls.append({"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                        t = tool_calls[i]
                        if tc.get("id"):
                            t["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            t["function"]["name"] += fn["name"]
                        if fn.get("arguments"):
                            t["function"]["arguments"] += fn["arguments"]
                    elif ev["type"] == "finish":
                        finish = ev["finish"]
                    elif ev["type"] == "error":
                        errors.append(ev["error"])
                        yield emit({"type": "error", "error": ev["error"]})
                if errors and not tool_calls:
                    break
                if tool_calls:
                    msg = {"role": "assistant", "content": content or "", "tool_calls": tool_calls}
                    if reasoning and "deepseek" in base_url:
                        msg["reasoning_content"] = reasoning
                    messages.append(msg)
                    for tc in tool_calls:
                        name = tc["function"]["name"]
                        raw_args = tc["function"]["arguments"]
                        t0 = time.time()
                        yield emit({"type": "tool_start", "id": tc["id"], "tool": name, "args": raw_args[:1500]})
                        ok, result = do_tool_call(name, raw_args, skills_by_name)
                        dur = int((time.time() - t0) * 1000)
                        rec = {"id": tc["id"], "tool": name, "args": raw_args[:2000], "result": result[:1500],
                               "isError": not ok, "durationMs": dur}
                        turn_tools.append(rec)
                        tool_rec_by_id[tc["id"]] = rec
                        messages.append({"role": "tool", "tool_call_id": tc["id"], "content": result[:9000]})
                        yield emit({"type": "tool_end", "id": tc["id"], "tool": name, "isError": not ok,
                                    "durationMs": dur, "result": result[:1200]})
                    continue
                else:
                    messages.append({"role": "assistant", "content": content or ""})
                    break
            yield emit({"type": "done"})
        finally:
            run["text"] = turn_text
            run["tools"] = turn_tools
            run["ended_at"] = now_iso()
            if errors:
                run["error"] = "; ".join(errors)
            sess["messages"] = messages
            disp = sess.get("display") or []
            disp.append({"role": "user", "text": message})
            disp.append({"role": "assistant", "text": turn_text, "tools": turn_tools})
            sess["display"] = disp
            try:
                save_session(sess)
            except Exception:
                pass
            try:
                RUNS_DIR.mkdir(parents=True, exist_ok=True)
                ts = datetime.now().strftime("%Y%m%d-%H%M%S")
                stem = ts + "_" + sid
                (RUNS_DIR / (stem + ".json")).write_text(json.dumps(run, ensure_ascii=False, indent=2), encoding="utf-8")
                md_lines = ["# geo-agent 运行记录", "", "- 会话：`%s`" % run["session"], "- 模型：`%s`" % run["model"],
                            "- 开始：%s" % run["started_at"], "- 结束：%s" % (run["ended_at"] or ""), "",
                            "## 提问", "", run["prompt"], "", "## 工具调用", ""]
                for i, tr in enumerate(run["tools"], 1):
                    md_lines.append("%d. `%s`%s — %s" % (i, tr["tool"], "（失败）" if tr["isError"] else "",
                                                          ("%.1fs" % (tr["durationMs"] / 1000.0)) if tr.get("durationMs") else ""))
                    md_lines.append("   - args: `%s`" % tr["args"].replace("\n", " ")[:300].replace("`", "'"))
                md_lines += ["", "## 回答", "", run["text"] or "（无文本）", ""]
                (RUNS_DIR / (stem + ".md")).write_text("\n".join(md_lines), encoding="utf-8")
            except Exception:
                pass

    return Response(gen(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


if __name__ == "__main__":
    port = int(os.environ.get("GEO_AGENT_PORT", "8770"))
    print("geo-agent web on http://127.0.0.1:%d" % port)
    app.run(host="127.0.0.1", port=port, threaded=True, use_reloader=False)
