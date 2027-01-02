# -*- coding: utf-8 -*-
r"""check247 —— 第247轮：Lysmor 非记忆可借鉴点 —— 主动开口节律。

用户 2027-01-02「ok，除了记忆方面还有其他能参考的也放进来就好」。
Lysmor 是 AGPL-3.0 且已归档 —— 只借思路不抄代码；对应它的
`initiative_chat_policy` / `proactive_outcome` / `initiative_engine.derive_open_loop` /
`recall._maybe_nudge`，按本项目口径落在 `main.RalseiPet` + `dialogue_ui._note_memory`：

  A 常量：安静时段 23–8 · 每日上限 6 · 用户活跃让位 300s · 忽略宽限 300s ·
    退避 ×2 封顶 ×8 · open-loop 最长 6h · nudge 显著度 ≥0.8 / 冷却 1800s。
  B 安静时段（本地小时）：23/3/7 点拦下；8/14/22 点放行（假时钟，不随墙钟漂移）。
  C 每日上限：同日第 7 次拦下；跨天清零；只有非 user_requested 才计数（AST）。
  D 用户刚活跃让位：note_user_active 后 100s 拦下、301s 放行；没活跃时放行（负控制）。
  E 被忽略退避：开口后宽限期内不结算；宽限期后没回 ⇒ ignored+1、间隔 ×2；回过 ⇒ 清零；
    连续 2 次 ×4；封顶 ×8；结算幂等。
  F 未完成话题：assistant 以问号收尾且之后无 user ⇒ 取回；user 收尾 / 无问号 / 过期 ⇒ ''；
    超 60 字截断；timer prompt 带「你上一句问的是」；无 open-loop 且无 nudge ⇒ prompt 与旧版逐字相同。
  G 「忽然想起」nudge：挑最高 salience 且合条件的 key、跳过 inner/superseded/低显著度、
    记 nudged_at、冷却期内不再给、冷却后换下一条、timer prompt 带「你忽然想起：」。
  H 接线（AST）：闸门调结算/计数/常量 · start_autonomous_speech 的 bump 在 not user_requested 内 ·
    _on_reply 的 pending 在 not user_requested 内 · 点击他调 note_user_active ·
    dialogue_ui._note_memory 对 user 调 note_user_active（行为级：user 调、ralsei 不调）。
  K 自检：main.py / dialogue_ui.py 无 BOM · 判据名无重复 · 条数固定 · 零外部盘。

★ 零网络、零外部盘；只 import main（offscreen 环境变量），不构造 QApplication / RalseiPet。
"""
import ast
import io
import os
import sys
import time as _real_time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

HERE = os.path.abspath(os.path.dirname(__file__))
ROUND = os.path.abspath(os.path.join(HERE, '..'))
REPO = os.path.abspath(os.path.join(ROUND, '..', '..'))
PET = os.path.join(REPO, 'ralsei_pet')
MODS = os.path.join(PET, 'modules')
MAIN_PY = os.path.join(PET, 'src', 'main.py')
DUI_PY = os.path.join(MODS, 'dialogue_ui.py')

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
for _p in (os.path.join(PET, 'src'), MODS):
    if _p not in sys.path:
        sys.path.append(_p)

import main as MAIN  # noqa: E402
import dialogue_ui as DUI  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((bool(ok), name, detail))
    print("[%s] %s%s" % ("PASS" if ok else "FAIL", name,
                         ("  <- " + str(detail)) if detail else ""))


def _read(p):
    with io.open(p, 'r', encoding='utf-8', newline='') as fh:
        return fh.read()


# ---------------------------------------------------------------- 假时钟 / 宿主桩
class _FakeTime(object):
    """只替换 MAIN.time：time() 固定、localtime() 的小时可指定（判据不随墙钟漂移）。"""

    def __init__(self, now, hour=None):
        self.now = float(now)
        self.hour = hour

    def time(self):
        return self.now

    def localtime(self, t=None):
        st = list(_real_time.localtime(self.now if t is None else t))
        if self.hour is not None:
            st[3] = int(self.hour)
        return _real_time.struct_time(st)

    def strftime(self, fmt, st=None):
        return _real_time.strftime(fmt, st if st is not None else self.localtime())

    def __getattr__(self, name):
        return getattr(_real_time, name)


class _Clock(object):
    def __init__(self, now, hour=None):
        self.fake = _FakeTime(now, hour)

    def __enter__(self):
        self._old = MAIN.time
        MAIN.time = self.fake
        return self.fake

    def __exit__(self, *a):
        MAIN.time = self._old
        return False


class _Dui(object):
    def __init__(self, hist=None, last_activity=0.0):
        self._ai_inflight = False
        self._last_activity = float(last_activity)
        self._hist = list(hist or [])

    def _is_user_inputting(self):
        return False

    def has_active_conversation(self, window=None):
        return False

    def get_ai_history(self, limit=8):
        return list(self._hist[-limit:])


class _Host(object):
    pass


for _n in ('_autonomous_speech_allowed', '_note_proactive_outcome',
           '_autonomous_daily_count', 'note_user_active', '_open_loop_question',
           '_maybe_recall_nudge', '_can_speak_now', 'start_autonomous_speech'):
    setattr(_Host, _n, getattr(MAIN.RalseiPet, _n))


def make_host(hist=None, last_activity=0.0, **kw):
    h = _Host()
    h.is_sleeping = False
    h.game_state = {}
    h.dialogue_ui = _Dui(hist, last_activity)
    h.api_enabled = False
    for k, v in kw.items():
        setattr(h, k, v)
    return h


def allowed(now, hour=14, **kw):
    with _Clock(now, hour):
        h = make_host(**kw)
        return bool(h._autonomous_speech_allowed())


# ============================================================ A 常量
def t_const():
    print('\n[A] 常量')
    R = MAIN.RalseiPet
    check('A1 安静时段 = 本地 23 → 8',
          R.AUTONOMOUS_QUIET_START == 23 and R.AUTONOMOUS_QUIET_END == 8,
          (R.AUTONOMOUS_QUIET_START, R.AUTONOMOUS_QUIET_END))
    check('A2 节律参数：每日 6 次 · 活跃让位 300s · 忽略宽限 300s',
          R.AUTONOMOUS_MAX_PER_DAY == 6
          and R.AUTONOMOUS_USER_ACTIVE_GAP == 300.0
          and R.AUTONOMOUS_IGNORE_GRACE == 300.0,
          (R.AUTONOMOUS_MAX_PER_DAY, R.AUTONOMOUS_USER_ACTIVE_GAP,
           R.AUTONOMOUS_IGNORE_GRACE))
    check('A3 退避 ×2 封顶 ×8 · open-loop 6h · nudge 0.8 / 1800s',
          R.AUTONOMOUS_IGNORE_MULT == 2.0 and R.AUTONOMOUS_IGNORE_MAX_MULT == 8.0
          and R.AUTONOMOUS_OPEN_LOOP_MAX_AGE == 21600.0
          and R.AUTONOMOUS_NUDGE_MIN_SALIENCE == 0.8
          and R.AUTONOMOUS_NUDGE_COOLDOWN == 1800.0,
          (R.AUTONOMOUS_IGNORE_MULT, R.AUTONOMOUS_IGNORE_MAX_MULT,
           R.AUTONOMOUS_OPEN_LOOP_MAX_AGE, R.AUTONOMOUS_NUDGE_MIN_SALIENCE,
           R.AUTONOMOUS_NUDGE_COOLDOWN))


# ============================================================ B 安静时段
def t_quiet():
    print('\n[B] 安静时段（本地小时）')
    now = 1798880000.0
    check('B1 23 点 → 拦下', not allowed(now, hour=23))
    check('B2 凌晨 3 点 → 拦下', not allowed(now, hour=3))
    check('B3 早上 7 点 → 拦下', not allowed(now, hour=7))
    check('B4 早上 8 点 → 放行（边界开区间）', allowed(now, hour=8))
    check('B5 下午 14 点 → 放行', allowed(now, hour=14))
    check('B6 晚上 22 点 → 放行（安静时段之前）', allowed(now, hour=22))


# ============================================================ C 每日上限
def t_daily():
    print('\n[C] 每日上限（本地日期）')
    now = 1798880000.0
    with _Clock(now, 14):
        h = make_host()
        for _ in range(6):
            h._autonomous_daily_count(bump=True)
        check('C1 同日已开口 6 次 → 第 7 次拦下',
              h._autonomous_daily_count() == 6 and not h._autonomous_speech_allowed(),
              h._autonomous_daily_count())
    with _Clock(now, 14):
        h = make_host()
        h._autonomous_day = '2026-01-01'
        h._autonomous_count = 6
        h._last_autonomous_speech_time = now - 5000.0
        check('C2 跨天清零：昨天满 6 次，今天放行',
              h._autonomous_daily_count(now) == 0 and h._autonomous_speech_allowed(),
              (h._autonomous_day, h._autonomous_count))
    src = _read(MAIN_PY)
    tree = ast.parse(src)
    fn = None
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == 'start_autonomous_speech':
            fn = n
            break
    ok = False
    if fn is not None:
        _fstrs = {c.value for c in ast.walk(fn)
                  if isinstance(c, ast.Constant) and isinstance(c.value, str)}
        for n in ast.walk(fn):
            if isinstance(n, ast.If) and 'not user_requested' in ast.unparse(n.test):
                for c in ast.walk(n):
                    if isinstance(c, ast.Call) \
                            and any(k.arg == 'bump' for k in c.keywords) \
                            and '_autonomous_daily_count' in _fstrs:
                        ok = True
    check('C3 只有非 user_requested 才计数（AST：bump=True 在 not user_requested 内）',
          ok, None)


# ============================================================ D 用户刚活跃让位
def t_user_active():
    print('\n[D] 用户刚活跃让位')
    now = 1798880000.0
    with _Clock(now, 14):
        h = make_host()
        h._last_autonomous_speech_time = now - 5000.0
        h.note_user_active()
        check('D1 note_user_active 后 100s → 拦下', not h._autonomous_speech_allowed())
    with _Clock(now + 301.0, 14):
        h = make_host()
        h._last_autonomous_speech_time = now - 5000.0
        h._last_user_active_time = now
        check('D2 note_user_active 后 301s → 放行', h._autonomous_speech_allowed())
    with _Clock(now, 14):
        h = make_host()
        h._last_autonomous_speech_time = now - 5000.0
        check('D3 负控制：没有活跃记录 → 放行', h._autonomous_speech_allowed())


# ============================================================ E 被忽略退避
def t_backoff():
    print('\n[E] 被忽略退避（proactive_outcome）')
    T = 1798880000.0
    # E1 宽限期内不结算
    with _Clock(T + 100.0, 14):
        h = make_host()
        h._last_autonomous_speech_time = T
        h._proactive_pending = True
        h._note_proactive_outcome(T + 100.0)
        check('E1 宽限期内不结算（ignored 仍 0、pending 仍挂着）',
              getattr(h, '_proactive_ignored', 0) == 0
              and h._proactive_pending is True,
              (getattr(h, '_proactive_ignored', 0), h._proactive_pending))
    # E2 宽限期后没回 ⇒ ignored=1、间隔 ×2
    with _Clock(T + 310.0, 14):
        h = make_host()
        h._last_autonomous_speech_time = T
        h._proactive_pending = True
        check('E2 宽限期后没回 → ignored=1、T+310 拦下',
              not h._autonomous_speech_allowed() and h._proactive_ignored == 1,
              (h._proactive_ignored,))
    with _Clock(T + 1199.0, 14):
        h = make_host()
        h._last_autonomous_speech_time = T
        h._proactive_settled_for = T
        h._proactive_ignored = 1
        check('E3 退避 ×2：T+1199 仍拦下（10 分钟 ×2）', not h._autonomous_speech_allowed())
    with _Clock(T + 1201.0, 14):
        h = make_host()
        h._last_autonomous_speech_time = T
        h._proactive_settled_for = T
        h._proactive_ignored = 1
        check('E4 退避 ×2：T+1201 放行', h._autonomous_speech_allowed())
    # E5 用户回过话 ⇒ 清零
    with _Clock(T + 310.0, 14):
        h = make_host()
        h._last_autonomous_speech_time = T
        h._proactive_pending = True
        h._last_user_active_time = T + 100.0
        h.note_user_active()
        h._last_user_active_time = None
        h._note_proactive_outcome(T + 310.0)
        check('E5 宽限期内用户回过话 → ignored 保持 0、T+601 放行',
              h._proactive_ignored == 0 and h._proactive_pending is False,
              (h._proactive_ignored, h._proactive_pending))
    with _Clock(T + 601.0, 14):
        h = make_host()
        h._last_autonomous_speech_time = T
        h._proactive_settled_for = T
        h._proactive_ignored = 0
        check('E5b 回过话后：T+601 放行（原 10 分钟间隔）', h._autonomous_speech_allowed())
    # E6 连续 2 次忽略 ⇒ ×4
    with _Clock(T + 2401.0, 14):
        h = make_host()
        h._last_autonomous_speech_time = T
        h._proactive_settled_for = T
        h._proactive_ignored = 2
        check('E6 连续 2 次被忽略 → ×4：T+2401 放行、T+2399 拦下',
              h._autonomous_speech_allowed())
    with _Clock(T + 2399.0, 14):
        h = make_host()
        h._last_autonomous_speech_time = T
        h._proactive_settled_for = T
        h._proactive_ignored = 2
        check('E6b 连续 2 次被忽略 → ×4：T+2399 拦下',
              not h._autonomous_speech_allowed())
    # E7 封顶 ×8
    with _Clock(T + 4799.0, 14):
        h = make_host()
        h._last_autonomous_speech_time = T
        h._proactive_settled_for = T
        h._proactive_ignored = 5
        check('E7 倍率封顶 ×8：ignored=5 时 T+4799 拦下、T+4801 放行',
              (not h._autonomous_speech_allowed()))
    with _Clock(T + 4801.0, 14):
        h = make_host()
        h._last_autonomous_speech_time = T
        h._proactive_settled_for = T
        h._proactive_ignored = 5
        check('E7b 倍率封顶 ×8：T+4801 放行', h._autonomous_speech_allowed())
    # E8 结算幂等
    with _Clock(T + 310.0, 14):
        h = make_host()
        h._last_autonomous_speech_time = T
        h._proactive_pending = True
        for _ in range(3):
            h._note_proactive_outcome(T + 310.0)
        check('E8 结算幂等：反复结算 ignored 只 +1',
              h._proactive_ignored == 1, h._proactive_ignored)


# ============================================================ F 未完成话题
def t_open_loop():
    print('\n[F] 未完成话题（derive_open_loop）')
    T = 1798880000.0
    h = make_host(hist=[('user', '我今天有点累'), ('assistant', '要不要先休息一下？')],
                  last_activity=T - 60.0)
    with _Clock(T, 14):
        check('F1 最后一条是 assistant 的问句 → 取回那句问话',
              h._open_loop_question(T) == '要不要先休息一下？',
              h._open_loop_question(T))
    h2 = make_host(hist=[('assistant', '要不要先休息一下？'), ('user', '不用啦')],
                   last_activity=T - 60.0)
    with _Clock(T, 14):
        check('F2 负控制：最后一条是 user → 不算未完成', h2._open_loop_question(T) == '',
              h2._open_loop_question(T))
    h3 = make_host(hist=[('assistant', '好的，那我在旁边陪着你。')], last_activity=T - 60.0)
    with _Clock(T, 14):
        check('F3 负控制：assistant 没问句 → 不算未完成', h3._open_loop_question(T) == '',
              h3._open_loop_question(T))
    h4 = make_host(hist=[('assistant', '你吃饭了吗？')], last_activity=T - 7 * 3600.0)
    with _Clock(T, 14):
        check('F4 过期（> 6h）→ 翻篇了，不算未完成', h4._open_loop_question(T) == '',
              h4._open_loop_question(T))
    long_q = '你' + '很' * 80 + '吗？'
    h5 = make_host(hist=[('assistant', long_q)], last_activity=T - 60.0)
    with _Clock(T, 14):
        r = h5._open_loop_question(T)
        check('F5 超长问句截到 60 字', len(r) == 60 and long_q.startswith(r), len(r))
    # F6 timer prompt 带未完成话题
    T2 = 1798880000.0
    cap = []
    with _Clock(T2, 14):
        h6 = make_host(hist=[('assistant', '要不要先休息一下？')],
                       last_activity=T2 - 60.0)
        h6.api_enabled = True
        h6.chat_with_ai = lambda prompt, cb: cap.append(prompt)
        h6.start_autonomous_speech('timer')
    p6 = cap[0] if cap else ''
    check('F6 timer prompt 带未完成话题提示',
          '你上一句问的是「要不要先休息一下？」' in p6, p6[:80])
    # F7 负控制：没有 open-loop、没有 nudge ⇒ prompt 与旧版逐字相同
    cap2 = []
    with _Clock(T2, 14):
        h7 = make_host(hist=[('user', '嗯')], last_activity=T2 - 60.0)
        h7.api_enabled = True
        h7.chat_with_ai = lambda prompt, cb: cap2.append(prompt)
        h7.start_autonomous_speech('timer')
    old_prompt = (
        "（对方有一阵子没说话了。你可以主动开口，简短地说一句话——"
        "问问他好不好、说说你此刻的小心情，或者随口闲聊都行。"
        "只输出这一句话，不要说别的；如果实在没什么想说的，就只回复一个「。」）")
    check('F7 负控制：无 open-loop / 无 nudge → prompt 与旧版逐字相同',
          bool(cap2) and cap2[0] == old_prompt,
          repr(cap2[0][-30:]) if cap2 else '未发起')


# ============================================================ G 「忽然想起」nudge
def t_nudge():
    print('\n[G] 「忽然想起」重要记忆 nudge')
    T = 1798880000.0

    class _MS(object):
        def __init__(self, keys):
            self.keys = keys
            self.saved = 0

        def autosave(self):
            self.saved += 1

    keys = [
        {'kind': 'user_told', 'text': '你喜欢喝奶茶', 'salience': 0.95, 't': 100.0},
        {'kind': 'inner', 'text': '盘算', 'salience': 1.0, 't': 200.0},
        {'kind': 'achievement_unlocked', 'text': '已过关', 'salience': 0.85, 't': 50.0},
        {'kind': 'user_told', 'text': '旧主张', 'salience': 0.99, 't': 10.0,
         'superseded': True},
        {'kind': 'user_told', 'text': '不重要的小事', 'salience': 0.5, 't': 5.0},
    ]
    ms = _MS(keys)
    h = make_host()
    h.memory_system = ms
    with _Clock(T, 14):
        r1 = h._maybe_recall_nudge(T)
        check('G1 挑中最高 salience 的合条件 key（跳过 inner / superseded / 低显著度）',
              r1 == '你喜欢喝奶茶' and keys[0].get('nudged_at') == T, (r1,))
        check('G2 挑中后记 nudged_at 并 autosave', ms.saved >= 1, ms.saved)
        r2 = h._maybe_recall_nudge(T + 60.0)
        check('G3 冷却期内不再给（负控制）', r2 == '', repr(r2))
    with _Clock(T + 1801.0, 14):
        r3 = h._maybe_recall_nudge(T + 1801.0)
        check('G4 冷却后换下一条（最久没被想起的）', r3 == '已过关', repr(r3))
    # G5 timer prompt 带「你忽然想起」
    T2 = 1798880000.0
    cap = []
    with _Clock(T2, 14):
        h5 = make_host(hist=[('user', '嗯')], last_activity=T2 - 60.0)
        h5.memory_system = _MS([{'kind': 'user_told', 'text': '你养了一只叫豆豆的猫',
                                 'salience': 0.95, 't': 100.0}])
        h5.api_enabled = True
        h5.chat_with_ai = lambda prompt, cb: cap.append(prompt)
        h5.start_autonomous_speech('timer')
    p = cap[0] if cap else ''
    check('G5 timer prompt 带「你忽然想起：」',
          '你忽然想起：你养了一只叫豆豆的猫' in p, p[:90])


# ============================================================ H 接线（AST + 行为）
def t_wiring():
    print('\n[H] 接线')
    src = _read(MAIN_PY)
    tree = ast.parse(src)
    funcs = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef):
            funcs.setdefault(n.name, n)
    gate = funcs.get('_autonomous_speech_allowed')
    g_names, g_attrs, g_strs = set(), set(), set()
    if gate is not None:
        g_names = {n.id for n in ast.walk(gate) if isinstance(n, ast.Name)}
        g_attrs = {n.attr for n in ast.walk(gate) if isinstance(n, ast.Attribute)}
        g_strs = {c.value for c in ast.walk(gate)
                  if isinstance(c, ast.Constant) and isinstance(c.value, str)}
    check('H1 闸门调 _note_proactive_outcome / _autonomous_daily_count 且读安静时段常量',
          '_note_proactive_outcome' in g_strs and '_autonomous_daily_count' in g_strs
          and 'AUTONOMOUS_QUIET_START' in g_strs
          and 'AUTONOMOUS_MAX_PER_DAY' in g_strs,
          sorted(x for x in g_strs if x.startswith('_note') or x.startswith('AUTONOMOUS')))
    start = funcs.get('start_autonomous_speech')
    on_reply = None
    if start is not None:
        for n in ast.walk(start):
            if isinstance(n, ast.FunctionDef) and n.name == '_on_reply':
                on_reply = n
    pend_ok = False
    if on_reply is not None:
        for n in ast.walk(on_reply):
            if isinstance(n, ast.If) and 'not user_requested' in ast.unparse(n.test):
                for a in ast.walk(n):
                    if isinstance(a, ast.Assign) and any(
                            isinstance(t, ast.Attribute)
                            and t.attr == '_proactive_pending' for t in a.targets):
                        pend_ok = True
    check('H2 _on_reply 在 not user_requested 内挂 _proactive_pending', pend_ok, None)
    click_ok = False
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == 'mousePressEvent':
            for c in ast.walk(n):
                if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) \
                        and c.func.attr == 'note_user_active':
                    click_ok = True
    check('H3 点击他（mousePressEvent）调 note_user_active', click_ok, None)
    dsrc = _read(DUI_PY)
    dtree = ast.parse(dsrc)
    nm = None
    for n in ast.walk(dtree):
        if isinstance(n, ast.FunctionDef) and n.name == '_note_memory':
            nm = n
    nm_call = False
    if nm is not None:
        for c in ast.walk(nm):
            if isinstance(c, ast.Constant) and c.value == 'note_user_active':
                nm_call = True
    check('H4 dialogue_ui._note_memory 里有 note_user_active 探测', nm_call, None)

    calls = []

    class _Parent(object):
        memory_system = None

        def note_user_active(self):
            calls.append(1)

    class _Stub(object):
        parent = _Parent()

    DUI.DialogueUI._note_memory(_Stub(), 'user', '你好')
    check('H5 行为级：user 发言 → note_user_active 被调', len(calls) == 1, len(calls))
    calls2 = []
    _Parent.note_user_active = lambda self: calls2.append(1)
    DUI.DialogueUI._note_memory(_Stub(), 'ralsei', '你好')
    check('H6 行为级：ralsei 自己说话 → 不调 note_user_active（负控制）',
          len(calls2) == 0, len(calls2))


# ============================================================ K 自检
def t_selfcheck():
    print('\n[K] 自检')
    bad = []
    for p in (MAIN_PY, DUI_PY):
        if open(p, 'rb').read().startswith(b'\xef\xbb\xbf'):
            bad.append(os.path.basename(p))
    check('K1 main.py / dialogue_ui.py 无 BOM', not bad, bad)
    names = [n for _ok, n, _d in RESULTS]
    check('K2 判据名无重复', len(names) == len(set(names)), len(names))
    check('K3 判据条数固定（不随环境变）', len(RESULTS) == 46, len(RESULTS))
    _src = _read(__file__)
    _bad = [x + y for x in ('E', 'D') for y in (':/', ':\\')]
    check('K4 零外部盘（不依赖 E/D 盘绝对路径）',
          not any(b in _src for b in _bad), None)


def main():
    t_const()
    t_quiet()
    t_daily()
    t_user_active()
    t_backoff()
    t_open_loop()
    t_nudge()
    t_wiring()
    t_selfcheck()
    total = len(RESULTS)
    passed = sum(1 for ok, _n, _d in RESULTS if ok)
    print('-' * 68)
    print('第247轮 Lysmor 借鉴·主动开口节律：%d/%d PASS, %d FAIL'
          % (passed, total, total - passed))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
