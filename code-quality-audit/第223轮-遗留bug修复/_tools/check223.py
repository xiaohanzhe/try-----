# -*- coding: utf-8 -*-
u"""check223.py —— 第223轮回归锁：**遗留 bug 修复**（X4 桌面别名 + 208 AI 探活降级）。

两件事
------
A. `_aliases.json` 缺「电脑桌面 / 桌面」两条别名 ⇒ `travel_to_scene('电脑桌面')`
   零命中（`_errand_parse_intent` 的 `ERRAND_PLACE_ALIASES` 早就有 `('电脑桌面','desktop')`，
   两处口径不一致）。补两条别名，且必须真命中（零命中词条 = 0）。
B. 第208轮「AI 探活与降级提示」：Ollama 没启动时 `_post_json` 按 max_retries 重试 4 次
   （实测每次间隔约 5 秒，合计约 20 秒）才放弃，用户只看到桌宠沉默。
   ⇒ `HTTPLocalAI.probe()` TCP 探活（缓存 5 秒）；探活失败时 `_post_json` / `chat_stream`
   快速失败（不重试、不睡 20 秒）；`_log_unreachable` 30 秒内只记一条；
   `main.chat_with_ai` 的 worker 在 `reply is None` 且探活失败时 emit `_ai_notice`，
   主线程 `_on_ai_notice` 走 `_item_menu_message` 弹一次气泡（60 秒内不重复）。

跑法::

  C:\\Python311\\python.exe code-quality-audit\\第223轮-遗留bug修复\\_tools\\check223.py
"""
import ast
import io
import json
import os
import socket
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.environ.get('RALSEI_ROUND223_ROOT')
                       or os.path.join(HERE, '..', '..', '..'))
PKG = os.path.join(ROOT, 'ralsei_pet')
SC = os.path.join(PKG, 'assets', 'scenes')
MAIN = os.path.join(PKG, 'src', 'main.py')
API = os.path.join(PKG, 'modules', 'api_client.py')
ALIASES = os.path.join(SC, '_aliases.json')

ok = fail = 0
L = []


def check(name, cond, star=False, detail=None):
    global ok, fail
    line = ('[PASS] %s' % name) if cond else ('[FAIL] %s' % name)
    cond = bool(cond)
    if cond:
        ok += 1
    else:
        fail += 1
    L.append(line)
    try:
        print(line)
    except Exception:
        print(line.encode('ascii', 'replace').decode('ascii'))
    if not cond and detail:
        d = '       detail: %s' % (detail,)
        L.append(d)
        try:
            print(d)
        except Exception:
            print(d.encode('ascii', 'replace').decode('ascii'))


def rd(p):
    return io.open(p, 'r', encoding='utf-8', newline='').read()


def funcs_of(tree, cls=None):
    out = {}
    for n in ast.walk(tree):
        if cls is None:
            if isinstance(n, ast.FunctionDef):
                out.setdefault(n.name, n)
        elif isinstance(n, ast.ClassDef) and n.name == cls:
            for m in n.body:
                if isinstance(m, ast.FunctionDef):
                    out.setdefault(m.name, m)
    return out


# ===========================================================================
#  A · 别名数据（X4 / R3-d）
# ===========================================================================
sys.path.insert(0, os.path.join(PKG, 'modules'))
import scene_system as _SS                              # noqa: E402
import scene_pathfind as _SP                            # noqa: E402

_al_raw = json.loads(rd(ALIASES))
_entries = (_al_raw.get('entries') or {})
check('A1 `_aliases.json` 有「电脑桌面」与「桌面」两条别名，均指向 desktop',
      _entries.get('电脑桌面') == ['desktop'] and _entries.get('桌面') == ['desktop'],
      detail='电脑桌面=%r 桌面=%r' % (_entries.get('电脑桌面'), _entries.get('桌面')))

_idx = _SS.load_index()
_al = _SP.load_aliases()
_ent = _al.get('entries') or {}
_r1 = _SP.resolve_target('电脑桌面', _idx, _ent)
_r2 = _SP.resolve_target('桌面', _idx, _ent)
check('A2 ★ 行为：resolve_target(\'电脑桌面\') ⇒ desktop（唯一、不歧义）',
      _r1.get('ok') and _r1.get('scene_id') == 'desktop' and not _r1.get('ambiguous'),
      star=True, detail=repr(_r1))
check('A3 ★ 行为：resolve_target(\'桌面\') ⇒ desktop（唯一、不歧义）',
      _r2.get('ok') and _r2.get('scene_id') == 'desktop' and not _r2.get('ambiguous'),
      star=True, detail=repr(_r2))

_zero = []
for _w, _kws in _ent.items():
    _rr = _SP.resolve_target(_w, _idx, _ent)
    if not _rr.get('ok'):
        _zero.append(_w)
check('A4 别名表零命中词条 = 0（新增两条也必须真命中，不是凑数）',
      not _zero, detail='零命中=%r' % (_zero[:8],))

_rbad = _SP.resolve_target('不存在的地方xyz', _idx, _ent)
check('A5 负控制：不存在的词仍 ok=False（别名表没被改成万能匹配）',
      not _rbad.get('ok'), detail=repr(_rbad))

# ===========================================================================
#  B · api_client 探活（第208轮）
# ===========================================================================
sys.path.insert(0, PKG)
from modules import api_client as _A                    # noqa: E402

_srv = socket.socket()
_srv.bind(('127.0.0.1', 0))
_srv.listen(8)
_open_port = _srv.getsockname()[1]
_closed = socket.socket()
_closed.bind(('127.0.0.1', 0))
_closed_port = _closed.getsockname()[1]
_closed.close()

check('B1 `_tcp_probe` 对关闭端口返回 False',
      _A._tcp_probe('http://127.0.0.1:%d' % _closed_port, timeout=0.5) is False)
check('B2 `_tcp_probe` 对监听端口返回 True',
      _A._tcp_probe('http://127.0.0.1:%d' % _open_port, timeout=0.5) is True)

_cli = _A.HTTPLocalAI({'enabled': True, 'base_url': 'http://127.0.0.1:%d' % _closed_port,
                        'model': 'm', 'timeout': 2, 'max_retries': 3, 'retry_delay': 5.0})
_calls = {'n': 0}
_orig_probe = _A._tcp_probe


def _count_probe(url, timeout=1.0):
    _calls['n'] += 1
    return _orig_probe(url, timeout=timeout)


_A._tcp_probe = _count_probe
try:
    _p1 = _cli.probe()
    _p2 = _cli.probe()
    _cached = (_calls['n'] == 1)
    _p3 = _cli.probe(cache_seconds=0.0)
    _refreshed = (_calls['n'] == 2)
finally:
    _A._tcp_probe = _orig_probe
check('B3 `probe()` 结果缓存（5 秒内不重复探；cache_seconds=0 会重探）',
      _p1 is False and _p2 is False and _cached and _p3 is False and _refreshed,
      detail='calls=%r' % (_calls['n'],))

_cli2 = _A.HTTPLocalAI({'enabled': True, 'base_url': 'http://127.0.0.1:%d' % _closed_port,
                         'model': 'm', 'timeout': 2, 'max_retries': 3, 'retry_delay': 5.0})
_t0 = time.time()
_r_chat = _cli2.chat('hi')
_t1 = time.time()
check('B4 ★★ 行为：探活失败时 `chat()` 快速失败（不睡 3×5 秒重试；< 3 秒返回 None）',
      _r_chat is None and (_t1 - _t0) < 3.0, star=True,
      detail='ret=%r elapsed=%.2fs' % (_r_chat, _t1 - _t0))

_cli3 = _A.HTTPLocalAI({'enabled': True, 'base_url': 'http://127.0.0.1:%d' % _closed_port,
                         'model': 'm', 'timeout': 2, 'max_retries': 3, 'retry_delay': 5.0})
_t0 = time.time()
_r_cs = _cli3.chat_stream('hi', on_delta=lambda p: None)
_t1 = time.time()
check('B5 ★★ 行为：探活失败时 `chat_stream()` 快速失败（< 3 秒返回 None，不睡 20 秒）',
      _r_cs is None and (_t1 - _t0) < 3.0, star=True,
      detail='ret=%r elapsed=%.2fs' % (_r_cs, _t1 - _t0))

_logs = []
_orig_logger = _A._logger


class _FakeLogger(object):
    def warning(self, *a, **k):
        _logs.append(a)

    def info(self, *a, **k):
        pass

    def debug(self, *a, **k):
        pass


_A._logger = _FakeLogger()
try:
    _cli4 = _A.HTTPLocalAI({'enabled': True, 'base_url': 'http://127.0.0.1:%d' % _closed_port,
                             'model': 'm', 'timeout': 2, 'max_retries': 0})
    _cli4._log_unreachable()
    _cli4._log_unreachable()
    _cli4._log_unreachable()
finally:
    _A._logger = _orig_logger
check('B6 `_log_unreachable` 30 秒内只记一条（不刷屏）', len(_logs) == 1,
      detail='logs=%d' % len(_logs))

# 探活通过时请求照常发出（负控制：别把探活做成"永远跳过"）
_ok_cli = _A.HTTPLocalAI({'enabled': True, 'base_url': 'http://127.0.0.1:%d' % _open_port,
                           'model': 'm', 'timeout': 2, 'max_retries': 0})
check('B7 负控制：监听端口探活为 True（请求不会被误跳过）', _ok_cli.probe() is True)
_srv.close()

# ===========================================================================
#  C · main.py 接线（AST + 行为）
# ===========================================================================
_src = rd(MAIN)
_tree = ast.parse(_src)
_cls = None
for _n in _tree.body:
    if isinstance(_n, ast.ClassDef) and _n.name == 'RalseiPet':
        _cls = _n
        break
_cls_src = ast.get_source_segment(_src, _cls) if _cls is not None else ''
check('C1 `RalseiPet` 有 `_ai_notice = pyqtSignal(str)` 信号',
      _cls is not None and '_ai_notice = pyqtSignal(str)' in _cls_src)

_init_fn = funcs_of(_tree, 'RalseiPet').get('__init__')
_init_src = ast.get_source_segment(_src, _init_fn) if _init_fn is not None else ''
check('C2 `__init__` 里连接 `_ai_notice` → `_on_ai_notice` 并初始化 `_ai_notice_last`',
      '_ai_notice.connect(self._on_ai_notice)' in _init_src
      and '_ai_notice_last' in _init_src)

_notice_fn = funcs_of(_tree, 'RalseiPet').get('_on_ai_notice')
_notice_src = ast.get_source_segment(_src, _notice_fn) if _notice_fn is not None else ''
check('C3 `_on_ai_notice` 存在：60 秒节流 + 走 `_item_menu_message`',
      _notice_fn is not None and '_item_menu_message' in _notice_src
      and '60.0' in _notice_src and '_ai_notice_last' in _notice_src)

_chat_fn = funcs_of(_tree, 'RalseiPet').get('chat_with_ai')
_chat_src = ast.get_source_segment(_src, _chat_fn) if _chat_fn is not None else ''
check('C4 `chat_with_ai` 的 worker 在 reply is None 且探活失败时 emit `_ai_notice`',
      '_ai_notice.emit' in _chat_src and 'probe()' in _chat_src
      and 'reply is None' in _chat_src)

# 行为：_on_ai_notice 的 60 秒节流（不构造 RalseiPet，直接拿类方法喂假宿主）
_M = None
try:
    sys.path.insert(0, os.path.join(PKG, 'src'))
    import main as _M                                   # noqa: E402
except Exception as _e:                                 # noqa: BLE001
    _M = None
    _imp_err = repr(_e)
check('C5 被测产品模块 main 可导入', _M is not None, detail=locals().get('_imp_err'))

if _M is not None:
    class _Host(object):
        def __init__(self):
            self.msgs = []

        def _item_menu_message(self, text):
            self.msgs.append(text)

    _h = _Host()
    _M.RalseiPet._on_ai_notice(_h, '（本地 AI 没连上）')
    _M.RalseiPet._on_ai_notice(_h, '（本地 AI 没连上）')
    _first = len(_h.msgs)
    _h._ai_notice_last = 0.0
    _M.RalseiPet._on_ai_notice(_h, '（本地 AI 没连上）')
    _second = len(_h.msgs)
    check('C6 ★ 行为：`_on_ai_notice` 60 秒内只弹一次，过期后可再弹',
          _first == 1 and _second == 2, star=True,
          detail='first=%d second=%d' % (_first, _second))

# ===========================================================================
#  D · 自检
# ===========================================================================
_taut = []
_self = ast.parse(rd(os.path.abspath(__file__)))
for _n in ast.walk(_self):
    if isinstance(_n, ast.Call) and isinstance(_n.func, ast.Name) and _n.func.id == 'check':
        if len(_n.args) >= 2 and isinstance(_n.args[1], ast.Constant) \
                and _n.args[1].value in (True, 1):
            _taut.append(getattr(_n, 'lineno', '?'))
check('D1 ★★★ 本文件无恒真判据（AST 查 `check(..., True)`）', not _taut,
      star=True, detail='命中行=%r' % (_taut,))
check('D2 断言条数记账一致', ok + fail >= 15, detail='ok=%d fail=%d' % (ok, fail))

print('')
print(u'结论：%d PASS / %d FAIL' % (ok, fail))
sys.exit(1 if fail else 0)
