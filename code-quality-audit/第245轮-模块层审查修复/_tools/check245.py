# -*- coding: utf-8 -*-
r"""check245 —— 全量审查后的第三批 bug 修复（第245轮，modules 层 5 处 + main.py 1 处）。

1. `memory_system.forget_cycle`：衰减基准用 `seen`（只在写入/复习时更新）⇒ `update()` 每 10s
   调一次就把**已衰减过的** strength 再乘一遍衰减 ⇒ 叠乘成灾。改记 `decay_at`（逐段衰减，
   逐次相乘 == 一次衰减到同一时刻；首次无 `decay_at` 回落 `seen`/`t` ⇒ 单次结果逐值不变）。
2. `npc_intent` / `npc_roam`：时段小时按 UTC（`now % 86400 / 3600`）取 ⇒ Asia/Shanghai 偏 8 小时
   （本地 22:00 被判成 14:00 = day）。改 `_local_hour`（`time.localtime`，与全仓其余时段口径一致）。
3. `main.py`：层4 读回的 `roam` 照搬书里的 `enabled` ⇒ 本次把 `NPC_AUTONOMOUS_MOVE` 关掉后
   旧档 `stays` 仍生效。改为继承当前开关（关 ⇒ 清空驻留表）。
4. `dr_textbox.paint_dark_box_scaled`：把已乘倍率的边界传进 `darkbox_blits`（内部 BAND /
   CORNER_SIZE 是未缩放常量）又只把带厚/角块宽高补乘 ⇒ 偏移量没按倍率（"二次缩放"）。
   改为未缩放几何跑 `darkbox_blits`、每个矩形整体过 `_m`。
5. `scene_controller.context_snapshot`：`ctx['mood']` 只探 `current_mood` / `get_mood()`
   （全仓都不存在）⇒ 恒 None。补第三条探测 `EmotionSystem.get_current_emotion()`。

★ 零网络、零外部盘、零 Qt 构造（只 import dr_textbox / scene_controller 的纯函数面）。
"""
import ast
import io
import os
import shutil
import sys
import tempfile
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

HERE = os.path.abspath(os.path.dirname(__file__))
ROUND = os.path.abspath(os.path.join(HERE, '..'))
REPO = os.path.abspath(os.path.join(ROUND, '..', '..'))
PET = os.path.join(REPO, 'ralsei_pet')
MODS = os.path.join(PET, 'modules')
MAIN_PY = os.path.join(PET, 'src', 'main.py')

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
for _p in (os.path.join(PET, 'src'), MODS):
    if _p not in sys.path:
        sys.path.append(_p)

import memory_system as MS  # noqa: E402
import npc_intent as NI  # noqa: E402
import npc_roam as NR  # noqa: E402
import dr_textbox as DB  # noqa: E402
import scene_controller as SC  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((bool(ok), name, detail))
    print("[%s] %s%s" % ("PASS" if ok else "FAIL", name,
                         ("  <- " + str(detail)) if detail else ""))


def _read(p):
    with io.open(p, 'r', encoding='utf-8', newline='') as fh:
        return fh.read()


def _func_code(src, name):
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            try:
                return ast.unparse(node)
            except Exception:                         # noqa: BLE001
                return ''
    return ''


def _method_code(src, cls_name, meth_name):
    tree = ast.parse(src)
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == cls_name:
            for sub in node.body:
                if isinstance(sub, ast.FunctionDef) and sub.name == meth_name:
                    return ast.unparse(sub)
    return ''


SRC_MAIN = _read(MAIN_PY)


class _P(object):
    pass


def _new_ms(tag):
    d = tempfile.mkdtemp(prefix='ms245_%s_' % tag)
    return MS.MemorySystem(_P(), memory_dir=d), d


def _tau_of(ms, frag):
    return ms.TIER_TAU[ms.tier_of(frag)] * (0.5 + float(frag.get('salience', 0.4)))


# ============================================================ A 遗忘曲线
def t_decay():
    print('\n[A] `forget_cycle`：衰减基准 = 上次衰减到的时刻（`decay_at`）')
    now = time.time()
    old = now - 6 * 86400.0
    ms, d = _new_ms('A')
    try:
        f = ms.add_fragment('很久以前但很显著的一段重要回忆内容', who='user',
                            importance=0.95, now=old)
        f['strength'] = 0.8
        tau = _tau_of(ms, f)
        exp1 = round(0.8 * (2.718281828459045 ** (-(now - old) / tau)), 4)
        ms.forget_cycle(now=now)
        check('A1 单次衰减与旧公式逐值一致（首次无 decay_at ⇒ 回落 seen）',
              abs(float(f.get('strength', -1)) - exp1) < 1e-3,
              (f.get('strength'), exp1))

        s1 = float(f.get('strength'))
        ms.forget_cycle(now=now)
        check('A2 同刻重复调用幂等（dt=0 ⇒ 强度不动；旧实现会再乘一遍衰减）',
              abs(float(f.get('strength')) - s1) < 1e-9
              and float(f.get('decay_at', -1)) == now,
              (s1, f.get('strength'), float(f.get('decay_at', -1)) == now))

        # 两段 == 一段
        ms2, d2 = _new_ms('A2')
        try:
            g = ms2.add_fragment('很久以前但很显著的一段重要回忆内容', who='user',
                                 importance=0.95, now=old)
            g['strength'] = 0.8
            ms2.forget_cycle(now=now - 3 * 86400.0)
            ms2.forget_cycle(now=now)
            h = ms.add_fragment('很久以前但很显著的一段重要回忆内容', who='user',
                                importance=0.95, now=old)
            h['strength'] = 0.8
            ms.forget_cycle(now=now)
            check('A3 两段逐次衰减 ≈ 一次衰减到同一时刻（逐次相乘数学等价）',
                  abs(float(g.get('strength')) - float(h.get('strength'))) < 2e-3,
                  (g.get('strength'), h.get('strength')))
        finally:
            shutil.rmtree(d2, ignore_errors=True)

        t0 = now + 100.0
        ms._reinforce(f, t0, 1.0)
        check('A4 `_reinforce` 把 `decay_at` 归零到强化时刻',
              float(f.get('decay_at', -1)) == t0,
              float(f.get('decay_at', -1)) == t0)
        s_after = float(f.get('strength'))
        ms.forget_cycle(now=t0 + 10.0)
        check('A5 强化后下一拍只按 10 秒衰减（不会拿旧基准把刚强化的强度打回去）',
              abs(float(f.get('strength')) - s_after) < 0.01
              and float(f.get('decay_at')) == t0 + 10.0,
              (s_after, f.get('strength'),
               float(f.get('decay_at', -1)) == t0 + 10.0))

        code = _func_code(_read(os.path.join(MODS, 'memory_system.py')),
                          'forget_cycle').replace(' ', '')
        check('A6 源码：基准读 `decay_at` 且每拍写回',
              "f.get('decay_at')or" in code and "f['decay_at']=now" in code, None)
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ============================================================ B 本地时段
def t_local_hour():
    print('\n[B] 时段小时 = 本地时钟（`_local_hour`）')
    ts = time.mktime((2026, 6, 15, 22, 30, 0, 0, 0, -1))
    lt = time.localtime(ts)
    exp = lt.tm_hour + (lt.tm_min * 60.0 + lt.tm_sec) / 3600.0
    check('B1 `npc_intent._local_hour` == localtime 的小时（含小数）',
          abs(NI._local_hour(ts) - exp) < 1e-9, (NI._local_hour(ts), exp))

    diffs = []
    for h in range(24):
        t = time.mktime((2026, 1, 1, h, 0, 0, 0, 0, -1))
        if NR._phase_name(t) != NI.phase_of(h):
            diffs.append((h, NR._phase_name(t), NI.phase_of(h)))
    check('B2 24 个本地整点：`npc_roam._phase_name` 与 `npc_intent.phase_of` 逐时同值',
          not diffs, diffs[:3])

    t22 = time.mktime((2026, 1, 1, 22, 0, 0, 0, 0, -1))
    t12 = time.mktime((2026, 1, 1, 12, 0, 0, 0, 0, -1))
    check('B3 行为：本地 22:00 ⇒ night；本地 12:00 ⇒ day（旧实现会反过来）',
          NR._phase_name(t22) == 'night' and NR._phase_name(t12) == 'day',
          (NR._phase_name(t22), NR._phase_name(t12)))

    check('B4 坏输入 ⇒ 两个 `_local_hour` 都回落 12.0（不抛）',
          NI._local_hour('abc') == 12.0 and NR._local_hour(None) == 12.0,
          (NI._local_hour('abc'), NR._local_hour(None)))

    calls = []
    orig = NI.phase_of

    def _spy(h):
        calls.append(h)
        return orig(h)

    NI.phase_of = _spy
    try:
        NI.decide('npc', ts, reachable=['s.a'], home='s.a')
    finally:
        NI.phase_of = orig
    check('B5 行为：`decide()` 传给 `phase_of` 的是**本地**小时（22:30）',
          bool(calls) and abs(calls[0] - 22.5) < 1e-6, calls[:1])


# ============================================================ C roam 开关继承
def t_roam_switch():
    print('\n[C] `main.py`：读回的驻留表继承**当前**开关')
    code = _method_code(SRC_MAIN, 'RalseiPet', 'init_npc_systems').replace(' ', '')
    check('C1 源码：`_roam_from_book.enabled = bool(RalseiPet.NPC_AUTONOMOUS_MOVE)`',
          '_roam_from_book.enabled=bool(RalseiPet.NPC_AUTONOMOUS_MOVE)' in code, None)
    check('C2 源码：关掉时清空驻留表（`clear()`）',
          'ifnot_roam_from_book.enabled:' in code and '_roam_from_book.clear()' in code,
          None)

    st = NR.RoamState(enabled=True)
    st.put('susie', 'ch1.town.town_church', now=100.0, dwell=600.0, reason='w')
    st.enabled = False
    st.clear()
    check('C3 行为：`RoamState.clear()` 真的清空驻留（resident_of ⇒ None）',
          st.resident_of('susie') is None and len(st) == 0, st.snapshot())


# ============================================================ D 框体缩放
class _FakePainter(object):
    def __init__(self):
        self.ops = []

    def fillRect(self, rect, color):
        self.ops.append(('fill', (rect.x(), rect.y(), rect.width(), rect.height())))

    def drawPixmap(self, rect, pm):
        self.ops.append(('pm', (rect.x(), rect.y(), rect.width(), rect.height()), pm))


class _FakeSprites(object):
    def top(self, vflip=False):
        return ('TOP', vflip)

    def left(self, hflip=False):
        return ('LEFT', hflip)

    def corner(self, frame, hflip=False, vflip=False):
        return ('CORNER', frame, hflip, vflip)


def t_darkbox():
    print('\n[D] `paint_dark_box_scaled`：几何在未缩放空间算完再整体乘倍率')
    pa = _FakePainter()
    DB.paint_dark_box(pa, 0, 0, 620, 220, 3, _FakeSprites())
    pb = _FakePainter()
    DB.paint_dark_box_scaled(pb, 0, 0, 620, 220, 3, 1.0, _FakeSprites())
    check('D1 scale=1.0 与 `paint_dark_box` 绘制指令逐值相等',
          pa.ops == pb.ops and len(pa.ops) == 9, len(pb.ops))

    pc = _FakePainter()
    DB.paint_dark_box_scaled(pc, 0, 0, 620, 220, 3, 2.0, _FakeSprites())
    ops = pc.ops
    top = ops[1][1]
    check('D2 s=2 顶带：x = (x1+BAND)*2 = 64（旧实现是 x1*2+BAND = 32）',
          top[0] == 64 and top[2] == (620 - DB.STRETCH_GAP) * 2
          and top[3] == DB.BAND * 2, top)

    last = ops[-1][1]
    check('D3 s=2 右下角：x/y = (x2+1-CORNER_SIZE)*2（旧实现只缩了边长没缩偏移）',
          last[0] == (620 + 1 - DB.CORNER_SIZE) * 2
          and last[1] == (220 + 1 - DB.CORNER_SIZE) * 2
          and last[2] == DB.CORNER_SIZE * 2, last)

    inside = all(o[1][0] >= 0 and o[1][1] >= 0
                 and o[1][0] + o[1][2] <= 621 * 2
                 and o[1][1] + o[1][3] <= 221 * 2 for o in ops)
    check('D4 s=2 全部绘制矩形都落在放大后的外框内（不越界/不重叠错位）',
          inside, [o[1] for o in ops if not (o[1][0] >= 0 and o[1][0] + o[1][2] <= 621 * 2)])


# ============================================================ E ctx mood
class _Host(object):
    def __init__(self, emo=None):
        self._scene_index = None
        self._scene_state = None
        self.current_scene = None
        self.scene_objects = []
        self._scene_anchors = {}
        self._scene_loaded = False
        self._scene_routes = None
        self._routes_loaded = False
        self._scene_route_reason = ''
        if emo is not None:
            self.emotion_system = emo


def t_mood():
    print('\n[E] `context_snapshot` 的 `ctx["mood"]` 从真实 `get_current_emotion()` 投影')

    class _Emo(object):
        def __init__(self, pair):
            self._pair = pair

        def get_current_emotion(self):
            return self._pair

    ctl = SC.SceneController(_Host(_Emo(('happy', 0.7))))
    ctx = ctl.context_snapshot()
    check('E1 行为：`get_current_emotion() → ("happy", .7)` ⇒ ctx["mood"] == "happy"',
          ctx.get('mood') == 'happy', ctx.get('mood'))

    ctx2 = SC.SceneController(_Host()).context_snapshot()
    check('E2 负控制：没有 emotion_system ⇒ mood 仍是 None（不伪造）',
          ctx2.get('mood') is None, ctx2.get('mood'))

    class _Old(object):
        current_mood = 'sad'

    ctx3 = SC.SceneController(_Host(_Old())).context_snapshot()
    check('E3 兼容面：`current_mood` 属性仍优先（老桩不被改坏）',
          ctx3.get('mood') == 'sad', ctx3.get('mood'))

    es = SC.__dict__.get('EmotionSystem')
    if es is None:
        try:
            from emotion_system import EmotionSystem as es
        except Exception:                             # noqa: BLE001
            es = None
    if es is not None:
        real = es(None)
        real.add_emotion('happy', 80.0)
        ctx4 = SC.SceneController(_Host(real)).context_snapshot()
        check('E4 真跑 `EmotionSystem`：加 happy ⇒ ctx["mood"] 非空且不是 None',
              isinstance(ctx4.get('mood'), str) and bool(ctx4.get('mood')),
              ctx4.get('mood'))
    else:
        check('E4 真跑 `EmotionSystem`：加 happy ⇒ ctx["mood"] 非空且不是 None',
              False, 'emotion_system 不可 import')


def t_selfcheck():
    print('\n[K] 自检')
    files = [
        os.path.join(PET, 'modules', 'memory_system.py'),
        os.path.join(PET, 'modules', 'npc_intent.py'),
        os.path.join(PET, 'modules', 'npc_roam.py'),
        os.path.join(PET, 'modules', 'dr_textbox.py'),
        os.path.join(PET, 'modules', 'scene_controller.py'),
        MAIN_PY,
    ]
    bad = [os.path.basename(p) for p in files
           if open(p, 'rb').read().startswith(b'\xef\xbb\xbf')]
    check('K1 改过的 6 个文件无 BOM', not bad, bad)
    names = [n for _ok, n, _d in RESULTS]
    check('K2 判据名无重复', len(names) == len(set(names)), len(names))
    check('K3 判据条数固定（不随环境变）', len(RESULTS) == 24, len(RESULTS))
    _src = _read(__file__)
    _bad = [x + y for x in ('E', 'D') for y in (':/', ':\\')]
    check('K4 零外部盘（不依赖 E/D 盘绝对路径）', not any(b in _src for b in _bad), None)


def main():
    t_decay()
    t_local_hour()
    t_roam_switch()
    t_darkbox()
    t_mood()
    t_selfcheck()
    total = len(RESULTS)
    passed = sum(1 for ok, _n, _d in RESULTS if ok)
    print('-' * 68)
    print('第245轮 模块层审查修复：%d/%d PASS, %d FAIL' % (passed, total, total - passed))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
