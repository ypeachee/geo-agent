'''geo-agent 本地工具调用智能体演示。'''  
from pathlib import Path  
import json  
import sys  
import urllib.request  
import tools  
BASE_DIR = Path(__file__).resolve().parent  
OUT_DIR = BASE_DIR / 'out'  
DEFAULT_DATA = 'data/tohoku_MAJO.mseed'
DEFAULT_SGY = 'data/LG2D-db-shot.sgy'  
OLLAMA_URL = 'http://127.0.0.1:11434/api/chat'  
OLLAMA_MODEL = 'qwen3:8b-128k'  
MAX_STEPS = 10  
MAX_ATTEMPTS = 3
SYSTEM_PROMPT = '''你是地震波形分析助手，只能依据工具返回的数据作答。
规则：
1. 所有时间、采样率和信噪比必须来自工具，不要编造。
2. mseed_path 默认使用 data/tohoku_MAJO.mseed。
3. 问 P 波或信噪比时：先调 pick_p（通道优先 IU.MAJO.00.BHZ，参数用默认值），得到 p_time_utc 后必须调 verify_pick(mseed_path, channel_id, p_time_utc) 自检，并调 plot_waveform（out_png 用 out/p_waveform.png）。
4. 若 verify_pick 返回 ok=false：必须调 repick_consensus(mseed_path, channel_id) 重拾，然后对 repick_consensus 返回的 p_time_utc 再调一次 verify_pick；仍不通过就在结论里写“自动重拾未通过，建议人工复核”。
5. 只问有哪些通道时，调 list_channels 后列出工具返回的通道。
6. 时间统一写成 UTC，例如 2011-03-11T05:52:44Z。
7. 首次回答前必须先调用工具；工具结果足够后下一轮直接用中文给结论，最多 10 步。
8. 参数规则：sta、lta、thresh 是固定值（0.5、10.0、3.5），不要修改；verify_pick 的 warnings 非空时要在结论中如实写出。
9. 问 SEG-Y（.sgy）文件时：先调 read_sgy 读文件头和道头，再依据返回的数字用中文回答，并转述 warnings 中的文件头不一致问题。
10. 问 SEG-Y 的初至拾取或质量时：依次调 read_sgy → pick_sgy → verify_sgy（picks_file 用 out/sgy_picks.json）→ plot_sgy；若 verify_sgy 返回 ok=false，必须调 repick_sgy_consensus，再调 verify_sgy(picks_file="out/sgy_picks_consensus.json") 与 plot_sgy(picks_file="out/sgy_picks_consensus.json")。若复检仍 ok=false，在结论写明“自动重拾未通过，建议人工复核”并转述 warnings，不要再次重拾。
11. SEG-Y 拾取问题的最终回答必须写成给操作者看的专业分析（无论是否通过），固定 5 节：① 数据与任务（文件/炮号/道数/采样/记录长/炮检距）；② 拾取结果（中位、范围、SNR 中位、弱道数 n_weak_traces）；③ 质检发现（邻道一致性：偏离道数、最大偏差；分翼走时：左右翼各自 rho、视速度、中位残差、是否通过，以及 worst_traces 里偏离最大的几道）；④ 原因分析（根据上述数字推断可能原因，如弱道、线性干扰、整段跟错同相轴；推断处注明“推测”）；⑤ 给操作者的建议（要复核的偏移段或道号、可试的频带或拾取窗调整；即使通过也写出剩余风险点）。所有数字必须来自工具，最后一行写结论“通过”或“未通过，建议人工复核”。'''
TOOLS = [  
    {  
        'type': 'function',  
        'function': {  
            'name': 'list_channels',  
            'description': '列出 miniSEED 文件中的 HH? 与 BH? 通道。',  
            'parameters': {  
                'type': 'object',  
                'properties': {  
                    'mseed_path': {'type': 'string', 'description': 'miniSEED 文件路径，默认 data/tohoku_MAJO.mseed'},  
                },  
                'required': ['mseed_path'],  
            },  
        },  
    },  
    {  
        'type': 'function',  
        'function': {  
            'name': 'load_trace',  
            'description': '读取指定通道的采样率、采样点数和 UTC 起止时间。',  
            'parameters': {  
                'type': 'object',  
                'properties': {  
                    'mseed_path': {'type': 'string', 'description': 'miniSEED 文件路径'},  
                    'channel_id': {'type': 'string', 'description': '完整通道名，例如 IU.MAJO.00.BHZ'},  
                },  
                'required': ['mseed_path', 'channel_id'],  
            },  
        },  
    }, 
    {  
        'type': 'function',  
        'function': {  
            'name': 'bandpass_filter',  
            'description': '对指定通道做带通滤波并写出 miniSEED，返回实际频带和输出路径。',  
            'parameters': {  
                'type': 'object',  
                'properties': {  
                    'mseed_path': {'type': 'string', 'description': 'miniSEED 文件路径'},  
                    'channel_id': {'type': 'string', 'description': '完整通道名'},  
                    'fmin': {'type': 'number', 'description': '低截止频率 Hz'},  
                    'fmax': {'type': 'number', 'description': '高截止频率 Hz，需低于奈奎斯特频率'},  
                    'out_path': {'type': 'string', 'description': '输出 miniSEED 路径'},  
                },  
                'required': ['mseed_path', 'channel_id', 'fmin', 'fmax', 'out_path'],  
            },  
        },  
    },  
    {  
        'type': 'function',  
        'function': {  
            'name': 'pick_p',  
            'description': '用 STA/LTA 检测 P 初至，返回 UTC 时间、信噪比和采样点。',  
            'parameters': {  
                'type': 'object',  
                'properties': {  
                    'mseed_path': {'type': 'string', 'description': 'miniSEED 文件路径'},  
                    'channel_id': {'type': 'string', 'description': '完整通道名，P 波优先 IU.MAJO.00.BHZ'},  
                    'sta': {'type': 'number', 'description': '短时窗长度秒，默认 0.5'},  
                    'lta': {'type': 'number', 'description': '长时窗长度秒，默认 10.0'},  
                    'thresh': {'type': 'number', 'description': 'STA/LTA 触发阈值，默认 3.5'},  
                },  
                'required': ['mseed_path', 'channel_id'],  
            },  
        },  
    }, 
    {  
        'type': 'function',  
        'function': {  
            'name': 'plot_waveform',  
            'description': '绘制波形图，若给出 p_time_utc 则添加 P 拾取竖线，返回 PNG 路径。',  
            'parameters': {  
                'type': 'object',  
                'properties': {  
                    'mseed_path': {'type': 'string', 'description': 'miniSEED 文件路径'},  
                    'channel_id': {'type': 'string', 'description': '完整通道名'},  
                    'out_png': {'type': 'string', 'description': '输出 PNG 路径，例如 out/p_waveform.png'},  
                    'p_time_utc': {'type': 'string', 'description': '可选，P 初至 UTC 时间'},  
                },  
                'required': ['mseed_path', 'channel_id', 'out_png'],  
            },  
        },  
    },  
    {  
        'type': 'function',  
        'function': {  
            'name': 'verify_pick',  
            'description': '对 P 拾取做自检：检查时间窗、信噪比，并与其它 Z 通道拾取做一致性对比，返回 ok 与 warnings。',  
            'parameters': {  
                'type': 'object',  
                'properties': {  
                    'mseed_path': {'type': 'string', 'description': 'miniSEED 文件路径'},  
                    'channel_id': {'type': 'string', 'description': '完整通道名'},  
                    'p_time_utc': {'type': 'string', 'description': '要检查的拾取时间（UTC）'},  
                },  
                'required': ['mseed_path', 'channel_id', 'p_time_utc'],  
            },  
        },  
    },  
    {
        'type': 'function',
        'function': {
            'name': 'repick_consensus',
            'description': '共识重拾：全部 Z 通道 × 多档阈值 × AIC 候选，取中位数，返回 p_time_utc、votes、spread_s。verify_pick 未通过时调用。',
            'parameters': {
                'type': 'object',
                'properties': {
                    'mseed_path': {'type': 'string', 'description': 'miniSEED 文件路径，默认 data/tohoku_MAJO.mseed'},
                    'channel_id': {'type': 'string', 'description': '参考通道，例如 IU.MAJO.00.BHZ'},
                },
                'required': ['mseed_path', 'channel_id'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'read_sgy',
            'description': '读取 SEG-Y 文件头与道头：返回道数、采样间隔、记录长度、炮数、每炮道数、炮检距与坐标范围，并检查文件头一致性。',
            'parameters': {
                'type': 'object',
                'properties': {
                    'sgy_path': {'type': 'string', 'description': 'SEG-Y 文件路径，默认 data/LG2D-db-shot.sgy'},
                },
                'required': ['sgy_path'],
            },
        },
    }
    ,
    {
        'type': 'function',
        'function': {
            'name': 'pick_sgy',
            'description': '对 SEG-Y 某一炮的每一道做 AIC 初至拾取（10–100 Hz 带通），返回拾取统计并写入 out/sgy_picks.json。',
            'parameters': {'type': 'object', 'properties': {
                'sgy_path': {'type': 'string', 'description': 'SEG-Y 文件路径'},
                'shot_id': {'type': 'integer', 'description': '炮号（可省略，默认第一炮）'},
            }, 'required': ['sgy_path']},
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'verify_sgy',
            'description': 'SEG-Y 拾取自检：时间窗、SNR、相邻道（±2 道）一致性；返回 ok、agree_ratio、warnings。picks_file 默认 out/sgy_picks.json。',
            'parameters': {'type': 'object', 'properties': {
                'sgy_path': {'type': 'string', 'description': 'SEG-Y 文件路径'},
                'shot_id': {'type': 'integer', 'description': '炮号（可省略）'},
                'picks_file': {'type': 'string', 'description': '拾取文件，默认 out/sgy_picks.json'},
            }, 'required': ['sgy_path']},
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'repick_sgy_consensus',
            'description': 'SEG-Y 共识重拾：每道 AIC + 多档 STA/LTA 阈值候选取中位数，再用相邻道中数修复离群道，写入 out/sgy_picks_consensus.json。',
            'parameters': {'type': 'object', 'properties': {
                'sgy_path': {'type': 'string', 'description': 'SEG-Y 文件路径'},
                'shot_id': {'type': 'integer', 'description': '炮号（可省略）'},
            }, 'required': ['sgy_path']},
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'plot_sgy',
            'description': '画 SEG-Y 炮集（带通灰度）并叠加拾取曲线，返回 PNG 路径。picks_file 可指定 out/sgy_picks_consensus.json。',
            'parameters': {'type': 'object', 'properties': {
                'sgy_path': {'type': 'string', 'description': 'SEG-Y 文件路径'},
                'shot_id': {'type': 'integer', 'description': '炮号（可省略）'},
                'picks_file': {'type': 'string', 'description': '拾取文件（可省略）'},
                'out_png': {'type': 'string', 'description': '输出 PNG，默认 out/sgy_gather.png'},
            }, 'required': ['sgy_path']},
        },
    }
]  
FUNCTION_MAP = {  
    'list_channels': tools.list_channels,  
    'load_trace': tools.load_trace,  
    'bandpass_filter': tools.bandpass_filter,  
    'pick_p': tools.pick_p,  
    'plot_waveform': tools.plot_waveform,  
    'verify_pick': tools.verify_pick,  
    'repick_consensus': tools.repick_consensus,  
    'read_sgy': tools.read_sgy,  
    'pick_sgy': tools.pick_sgy,  
    'verify_sgy': tools.verify_sgy,  
    'repick_sgy_consensus': tools.repick_sgy_consensus,  
    'plot_sgy': tools.plot_sgy,  
} 
# ---- 动态加载 skills/*/SKILL.md：每个 skill 自动变成模型可用的工具 ----
_SKILLS = []
try:
    import skillhub
    _SKILLS = skillhub.discover()
    for _sc in skillhub.tool_schemas():
        if not any(t.get('function', {}).get('name') == _sc['function']['name'] for t in TOOLS):
            TOOLS.append(_sc)
    FUNCTION_MAP.update(skillhub.runners())
    if _SKILLS:
        SYSTEM_PROMPT += '\n可用技能（skill，工具名即 skill 名）：' + '；'.join(
            '{}—{}'.format(x['name'], (x.get('description') or '')[:80]) for x in _SKILLS)
except Exception as _exc:
    print('[skillhub] 加载失败：{}'.format(_exc))
def _parse_arguments(raw):  
    '''解析模型返回的工具参数。'''  
    if isinstance(raw, dict):  
        return raw  
    if isinstance(raw, str):  
        try:  
            value = json.loads(raw)  
        except Exception:  
            return {}  
        return value if isinstance(value, dict) else {}  
    return {}  
def _normalize_args(name, raw_args):  
    '''补齐默认路径并规范通道和输出路径。'''  
    args = dict(_parse_arguments(raw_args))
    if name in ('list_channels', 'load_trace', 'bandpass_filter', 'pick_p', 'plot_waveform', 'verify_pick', 'repick_consensus') and not args.get('mseed_path'):
        args['mseed_path'] = DEFAULT_DATA  
    if name in ('load_trace', 'bandpass_filter', 'pick_p', 'plot_waveform', 'verify_pick'):  
        if not args.get('channel_id'):  
            args['channel_id'] = 'IU.MAJO.00.BHZ'  
        if args.get('channel_id') == 'BHZ':  
            args['channel_id'] = 'IU.MAJO.00.BHZ'  
        if args.get('channel_id') == 'HHZ':  
            args['channel_id'] = 'IU.MAJO.10.HHZ'  
    if name == 'bandpass_filter':  
        if not args.get('out_path'):  
            args['out_path'] = 'out/filtered.mseed'  
    if name == 'read_sgy':  
        if not args.get('sgy_path'):  
            args['sgy_path'] = DEFAULT_SGY  
    if name in ('pick_sgy', 'verify_sgy', 'repick_sgy_consensus', 'plot_sgy'):
        if not args.get('sgy_path'):
            args['sgy_path'] = DEFAULT_SGY
        if args.get('shot_id') not in (None, ''):
            try:
                args['shot_id'] = int(args['shot_id'])
            except Exception:
                args.pop('shot_id', None)
    if name == 'plot_waveform':  
        out_png = str(args.get('out_png') or 'out/p_waveform.png').replace(chr(92), '/')  
        if '/' not in out_png and ':' not in out_png:  
            out_png = 'out/' + out_png  
        args['out_png'] = out_png  
    return args  
def _call_ollama(messages):  
    '''调用 Ollama /api/chat，非流式并关闭 think。'''  
    payload = {  
        'model': OLLAMA_MODEL,  
        'messages': messages,  
        'tools': TOOLS,  
        'stream': False,  
        'think': False,  
        'options': {'temperature': 0.1},  
    }  
    body = json.dumps(payload, ensure_ascii=False).encode('utf-8')  
    req = urllib.request.Request(  
        OLLAMA_URL,  
        data=body,  
        headers={'Content-Type': 'application/json'},  
        method='POST',  
    )  
    with urllib.request.urlopen(req, timeout=300) as resp:  
        result = json.loads(resp.read().decode('utf-8'))  
    message = result.get('message')  
    if not message:  
        raise RuntimeError('Ollama 未返回 message')  
    return message 
def _is_p_question(question):  
    '''判断问题是否涉及 P 波或信噪比。'''  
    q = question.lower()  
    return ('p波' in q) or ('p 波' in q) or ('初至' in q) or ('信噪比' in q) or ('snr' in q)  
def _missing_tools(question, tool_events):  
    '''检查问题所需的关键工具是否已调用。'''  
    names = {event.get('name') for event in tool_events}  
    missing = []  
    if _is_p_question(question):  
        if 'pick_p' not in names:  
            missing.append('pick_p')  
        if 'plot_waveform' not in names:  
            missing.append('plot_waveform')  
        if 'verify_pick' not in names:  
            missing.append('verify_pick')  
    elif '通道' in question:  
        if 'list_channels' not in names:  
            missing.append('list_channels')  
    return missing  
def _fallback_answer(question, tool_events):
    '''模型未给结论时，依据工具结果生成简短中文结论。'''
    lines = []
    for event in tool_events:
        name = event.get('name')
        result = event.get('result')
        if not isinstance(result, dict):
            continue
        if name == 'pick_p' and result.get('p_time_utc'):
            lines.append('P 波初至约 {}（UTC），SNR 约 {}，采样点 {}。'.format(result.get('p_time_utc'), result.get('snr'), result.get('sample')))
        elif name == 'repick_consensus' and result.get('p_time_utc'):
            lines.append('共识重拾：{}（票数 {}/{}，±1 s 内 {}，离散 {} 秒）。'.format(result.get('p_time_utc'), result.get('votes'), result.get('n_candidates'), result.get('votes_1s'), result.get('spread_s')))
        elif name == 'list_channels' and result.get('channels'):
            lines.append('可用通道：' + '、'.join(result.get('channels') or []) + '。')
        elif name == 'verify_pick':
            if result.get('ok'):
                lines.append('拾取自检通过（SNR {}，跨通道差异 {} 秒）。'.format(result.get('snr'), result.get('spread_s')))
            else:
                lines.append('拾取自检警告：' + '；'.join(result.get('warnings') or []) + '。')
        elif name == 'plot_waveform' and result.get('png'):
            lines.append('波形图已生成：{}。'.format(result.get('png')))
    if not lines:
        return '已完成工具调用，但模型未返回结论。'
    return ' '.join(lines)


# 参数归属：fixed=人定（模型改了就丢弃，model_locked）；model=模型可在边界内调整
PARAM_POLICY = {
    'pick_p': {'sta': ('fixed', 0.5), 'lta': ('fixed', 10.0), 'thresh': ('model', (2.5, 6.0))},
    'verify_pick': {'sta': ('fixed', 0.5), 'lta': ('fixed', 10.0), 'thresh': ('fixed', 3.5)},
}


def _apply_param_policy(name, args):
    '''按参数归属约束模型给的参数；越权/越界改动记录在 locks 里。'''
    locks = []
    for key, (kind, spec) in (PARAM_POLICY.get(name) or {}).items():
        if key not in args or args[key] is None:
            continue
        if kind == 'fixed':
            try:
                same = abs(float(args[key]) - float(spec)) < 1e-9
            except Exception:
                same = False
            if not same:
                locks.append({'tool': name, 'param': key, 'model_value': args[key],
                              'locked_to': spec, 'reason': '模型越权已丢弃'})
            args[key] = spec
        elif kind == 'model' and isinstance(spec, tuple):
            try:
                v = float(args[key])
                lo, hi = spec
                if v < lo or v > hi:
                    clamped = min(max(v, lo), hi)
                    locks.append({'tool': name, 'param': key, 'model_value': args[key],
                                  'locked_to': clamped, 'reason': '越界已截断'})
                    args[key] = clamped
            except Exception:
                pass
    return args, locks


def _is_sgy_question(question):
    q = question.lower()
    return ('.sgy' in q) or ('segy' in q) or ('seg-y' in q)


def _is_sgy_pick_question(question):
    q = question.lower()
    return _is_sgy_question(question) and (('初至' in q) or ('拾取' in q) or ('pick' in q) or ('first break' in q) or ('first-arrival' in q) or ('first arrival' in q))


def _stage_plan(question):
    '''按问题类型给出阶段计划：每阶段要求出现指定工具。'''
    if _is_sgy_pick_question(question):
        return [
            {'name': '读SEG-Y', 'required': ['read_sgy']},
            {'name': '初至拾取', 'required': ['pick_sgy']},
            {'name': '自检', 'required': ['verify_sgy']},
            {'name': '出图', 'required': ['plot_sgy']},
        ]
    if _is_sgy_question(question):
        return [{'name': '读SEG-Y', 'required': ['read_sgy']}]
    if _is_p_question(question):
        return [
            {'name': '初至拾取', 'required': ['pick_p']},
            {'name': '自检', 'required': ['verify_pick']},
            {'name': '出图', 'required': ['plot_waveform']},
        ]
    for _sk in _SKILLS:
        if any(t and t in question for t in (_sk.get('triggers') or [])):
            return [{'name': '技能 ' + _sk['name'], 'required': [_sk['name']]}]
    if '通道' in question:
        return [{'name': '列通道', 'required': ['list_channels']}]
    return [{'name': '数据探查', 'required': ['list_channels']}]


def _stage_progress(question, tool_events):
    '''按阶段推进，返回 (status, current_stage, missing_tools)。
    verify_pick 未通过时插入「共识重拾」阶段，重拾后必须再 verify_pick 一次。'''
    plan = _stage_plan(question)
    repick_tool, verify_tool = None, None
    if _is_sgy_pick_question(question):
        repick_tool, verify_tool = 'repick_sgy_consensus', 'verify_sgy'
    elif _is_p_question(question):
        repick_tool, verify_tool = 'repick_consensus', 'verify_pick'
    if repick_tool:
        vs = [e for e in tool_events if e.get('name') == verify_tool and isinstance(e.get('result'), dict)]
        repicked = any(e.get('name') == repick_tool for e in tool_events)
        if (vs and not vs[-1]['result'].get('ok')) or repicked:
            vi = next(i for i, s in enumerate(plan) if s['required'] == [verify_tool])
            plan = plan[:vi + 1] + [{'name': '共识重拾', 'required': [repick_tool]},
                                    {'name': '复检', 'required': [verify_tool]}] + plan[vi + 1:]
    status = []
    idx = 0
    current = None
    missing = []
    for stage in plan:
        pos = idx
        st_missing = []
        for tool in stage['required']:
            j = next((k for k in range(pos, len(tool_events)) if tool_events[k].get('name') == tool), None)
            if j is None:
                st_missing.append(tool)
            else:
                pos = j + 1
        if not st_missing:
            idx = pos
            status.append({'stage': stage['name'], 'status': 'done'})
        else:
            status.append({'stage': stage['name'], 'status': 'pending'})
            if current is None:
                current = stage['name']
                missing = st_missing
    return status, current, missing


def _write_report(question, final_text, tool_events, param_locks=None, stages=None):
    '''写出包含结论、关键数字、阶段与参数约束的图引用报告。'''
    lines = ['# 地震波形分析报告', '', '## 问题', question, '', '## 结论', final_text, '', '## 关键数字']
    has_numbers = False
    for event in tool_events:
        name = event.get('name')
        args = event.get('arguments') or {}
        result = event.get('result') or {}
        if not isinstance(result, dict):
            continue
        if name == 'pick_p' and result.get('p_time_utc'):
            channel = args.get('channel_id', '未知通道')
            lines.append('- 通道 {}：P 波初至（UTC）{}，SNR {}，采样点 {}。'.format(channel, result.get('p_time_utc'), result.get('snr'), result.get('sample')))
            has_numbers = True
        elif name == 'repick_consensus' and result.get('p_time_utc'):
            lines.append('- 共识重拾：{}（票数 {}/{}，±1 s 内 {}，离散 {} 秒，有效 SNR {}）。'.format(result.get('p_time_utc'), result.get('votes'), result.get('n_candidates'), result.get('votes_1s'), result.get('spread_s'), result.get('snr')))
            has_numbers = True
        elif name == 'read_sgy' and result.get('n_traces'):
            orng = result.get('offset_range_m') or [None, None]
            lines.append('- SEG-Y {}：{} 道（{} 炮 × 每炮 {} 道），采样间隔 {} ms，记录长 {} s，炮检距 {} 至 {} m。'.format(result.get('path'), result.get('n_traces'), result.get('n_shots'), result.get('traces_per_shot'), result.get('sample_interval_ms'), result.get('record_length_s'), orng[0], orng[1]))
            for w in (result.get('warnings') or []):
                lines.append('  - 文件头检查：{}'.format(w))
            has_numbers = True
        elif name == 'pick_sgy' and result.get('n_traces'):
            ps = result.get('pick_summary_s') or {}
            lines.append('- SEG-Y 拾取（shot {}，{} 道）：初至中位 {} s（{}–{} s），SNR 中位 {}，弱道 {}；写入 {}。'.format(result.get('shot_id'), result.get('n_traces'), ps.get('median'), ps.get('min'), ps.get('max'), result.get('snr_median'), result.get('n_weak_traces'), result.get('picks_file')))
            has_numbers = True
        elif name == 'verify_sgy' and result.get('n_traces') is not None:
            lines.append('- SEG-Y 自检：{}（一致率 {}，偏离道 {}，低 SNR 道 {}，中位偏差 {} ms）。'.format('通过' if result.get('ok') else '未通过', result.get('agree_ratio'), result.get('n_deviation'), result.get('n_low_snr'), result.get('median_abs_dev_ms')))
            for w in (result.get('warnings') or []):
                lines.append('  - 提示：{}'.format(w))
            for w in (result.get('wings') or []):
                lines.append('  - {}（{} 道，|offset| {}–{} m）：rho {}，视速度 {} m/s，中位残差 {} ms，判定{}'.format(
                    w.get('wing'), w.get('n_traces'), (w.get('abs_offset_range_m') or ['?', '?'])[0],
                    (w.get('abs_offset_range_m') or ['?', '?'])[1], w.get('rho'), w.get('apparent_velocity_m_s'),
                    w.get('median_abs_dev_ms'), '通过' if w.get('ok') else '未通过'))
            wt = result.get('worst_traces') or []
            if wt:
                lines.append('  - 偏离最大的道：' + '；'.join('道{}（offset {:.0f} m，偏差 {} ms）'.format(t.get('trace'), t.get('offset'), t.get('dev_ms')) for t in wt[:5]))
            has_numbers = True
        elif name == 'repick_sgy_consensus' and result.get('n_traces'):
            ps = result.get('pick_summary_s') or {}
            lines.append('- SEG-Y 共识重拾：修复 {} 道，初至中位 {} s（{}–{} s），写入 {}。'.format(result.get('n_repaired'), ps.get('median'), ps.get('min'), ps.get('max'), result.get('picks_file')))
            has_numbers = True
        elif name == 'plot_sgy' and result.get('png'):
            lines.append('- SEG-Y 炮集图：{}（shot {}）。'.format(result.get('png'), result.get('shot_id')))
            has_numbers = True
        elif name == 'load_trace' and result.get('channel'):
            lines.append('- 通道 {}：采样率 {} Hz，采样点数 {}，时间范围 {} 至 {}。'.format(result.get('channel'), result.get('sampling_rate'), result.get('npts'), result.get('starttime'), result.get('endtime')))
            has_numbers = True
        elif name == 'list_channels' and result.get('channels'):
            channels = result.get('channels') or []
            lines.append('- 可用通道（{} 个）：{}。'.format(len(channels), '、'.join(channels)))
            has_numbers = True
        elif name == 'bandpass_filter' and result.get('out_path'):
            lines.append('- 滤波输出：{}，频带 {} 至 {} Hz。'.format(result.get('out_path'), result.get('fmin'), result.get('fmax')))
            has_numbers = True
    if not has_numbers:
        lines.append('- 无额外数值。')
    if stages:
        lines.extend(['', '## 阶段'])
        for s in stages:
            lines.append('- {}：{}'.format(s['stage'], '完成' if s['status'] == 'done' else '未完成'))
    if param_locks:
        lines.extend(['', '## 参数约束（模型越权/越界已处理）'])
        for lk in param_locks:
            lines.append('- {} 的 {}：模型给 {}，锁定为 {}（{}）'.format(lk['tool'], lk['param'], lk['model_value'], lk['locked_to'], lk['reason']))
    images = []
    for event in tool_events:
        if event.get('name') not in ('plot_waveform', 'plot_sgy'):
            continue
        result = event.get('result') or {}
        png = result.get('png') if isinstance(result, dict) else None
        if not png:
            continue
        path = Path(png)
        if not path.is_absolute():
            path = BASE_DIR / path
        try:
            rel = path.resolve().relative_to(OUT_DIR.resolve()).as_posix()
        except ValueError:
            rel = path.resolve().as_posix()
        channel = (event.get('arguments') or {}).get('channel_id') or ('SEG-Y shot %s' % result.get('shot_id') if event.get('name') == 'plot_sgy' else '波形')
        images.append((channel, rel))
    if images:
        lines.extend(['', '## 图'])
        for channel, rel in images:
            lines.append('![{} 波形图]({})'.format(channel, rel))
    (OUT_DIR / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def _save_log(question, messages, tool_events, final_text, steps_used, param_locks, stages, stage_failures, gate_mode):
    '''保存完整对话、工具调用、参数约束与阶段日志。'''
    data = {
        'model': OLLAMA_MODEL,
        'question': question,
        'gate_mode': gate_mode,
        'steps_used': steps_used,
        'stages': stages,
        'stage_failures': stage_failures,
        'param_locks': param_locks,
        'tool_calls': tool_events,
        'final_answer': final_text,
        'messages': messages,
    }
    (OUT_DIR / 'log.json').write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def _run_agent(question, gate_mode='auto'):
    '''执行带阶段约束的工具调用循环并生成报告与日志。'''
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    messages = [
        {'role': 'system', 'content': SYSTEM_PROMPT},
        {'role': 'user', 'content': question},
    ]
    tool_events = []
    param_locks = []
    stage_failures = []
    final_text = ''
    steps_used = 0
    stage_attempts = 0
    for step in range(1, MAX_STEPS + 1):
        steps_used = step
        message = _call_ollama(messages)
        assistant_message = {'role': 'assistant', 'content': message.get('content') or ''}
        if message.get('tool_calls'):
            assistant_message['tool_calls'] = message.get('tool_calls')
        messages.append(assistant_message)
        tool_calls = message.get('tool_calls') or []
        if not tool_calls:
            status, current, missing = _stage_progress(question, tool_events)
            if current:
                stage_attempts += 1
                if stage_attempts < MAX_ATTEMPTS and step < MAX_STEPS:
                    nudge = '阶段【{}】尚未完成，还缺工具：{}。请先调用这些工具，再根据结果用中文回答。'.format(current, '、'.join(missing))
                    messages.append({'role': 'user', 'content': nudge})
                    print('[stage] 缺工具 {}，重试 {}/{}'.format('、'.join(missing), stage_attempts, MAX_ATTEMPTS - 1))
                    continue
                stage_failures.append({'stage': current, 'missing': missing, 'attempts': stage_attempts})
            final_text = (message.get('content') or '').strip()
            break
        stage_attempts = 0
        done_before = sum(1 for s in _stage_progress(question, tool_events)[0] if s['status'] == 'done')
        for call in tool_calls:
            function = call.get('function') or {}
            name = function.get('name') or ''
            raw_args = function.get('arguments') or {}
            args = _normalize_args(name, raw_args)
            args, locks = _apply_param_policy(name, args)
            for lk in locks:
                lk['step'] = step
                param_locks.append(lk)
                print('[step {}] 参数约束：{} 的 {} 锁定为 {}（模型给 {}）'.format(step, name, lk['param'], lk['locked_to'], lk['model_value']))
            print('[step {}] 调 {}({})'.format(step, name, json.dumps(args, ensure_ascii=False, sort_keys=True)))
            fn = FUNCTION_MAP.get(name)
            if fn is None:
                result = {'error': '未知工具：{}'.format(name)}
            else:
                try:
                    result = fn(**args)
                except Exception as exc:
                    result = {'error': str(exc)}
            tool_events.append({'step': step, 'name': name, 'arguments': args, 'result': result})
            messages.append({'role': 'tool', 'tool_name': name, 'content': json.dumps(result, ensure_ascii=False)})
        status, current, missing = _stage_progress(question, tool_events)
        done_now = sum(1 for s in status if s['status'] == 'done')
        if gate_mode == 'confirm' and done_now > done_before and done_now < len(status):
            nxt = next((s['stage'] for s in status if s['status'] == 'pending'), '')
            print('[gate] 阶段 {} 完成。Enter 继续下一阶段【{}】，输入 n 停止：'.format(done_now, nxt), end='', flush=True)
            try:
                answer = input().strip().lower()
            except Exception:
                answer = ''
            if answer == 'n':
                stage_failures.append({'stage': nxt, 'missing': [], 'attempts': 0, 'reason': '人工闸门停止'})
                break
    if not final_text:
        final_text = _fallback_answer(question, tool_events)
    status, _, _ = _stage_progress(question, tool_events)
    if stage_failures:
        final_text = final_text + '\n\n（流程提示：阶段 {} 未完成，建议人工复核。）'.format('、'.join(sorted({f['stage'] for f in stage_failures})))
    _write_report(question, final_text, tool_events, param_locks=param_locks, stages=status)
    _save_log(question, messages, tool_events, final_text, steps_used, param_locks, status, stage_failures, gate_mode)
    return final_text, tool_events


def main():
    '''命令行入口：python agent.py [--gate] "问题"。'''
    args = list(sys.argv[1:])
    gate_mode = 'confirm' if '--gate' in args else 'auto'
    args = [a for a in args if a != '--gate']
    question = ' '.join(args).strip()
    if not question:
        question = '帮我看看 data/tohoku_MAJO.mseed 里 P 波什么时候到，信噪比怎么样'
    final_text, tool_events = _run_agent(question, gate_mode=gate_mode)
    print(final_text)


if __name__ == '__main__':
    main()
