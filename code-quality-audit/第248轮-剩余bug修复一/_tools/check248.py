# -*- coding: utf-8 -*-
r"""check248 —— 第248轮：main.py 剩余 bug 修复（第一批 6 处）。

1. 附身/带路**征求同意流程落定**：`possession.request()` 进 `MODE_ASKING` 后原来只弹一句
   问话就停住（没有任何 `grant()` / `refuse()` 调用点 ⇒ 51 个需同意的角色永远附身不了）。
   补 `_npc_consent_verdict(npc_id)`（规则：他自己那份记忆 `npc_memory.history(npc_id)`
   里有 `who == 'player'` ⇒ 同意；没聊过 ⇒ 不同意），`_possession_ask_consent` /
   `_escort_ask_consent` 里按判定 `grant()`+成立收尾 或 `refuse()`。
2. `Ctrl+Z` = 请求附身入口：第88轮把未附身时的 Z 分给"场景交互/搭话"后，未附身状态没有
   发起附身的入口；Ctrl+Z 专门发起（已附身时同 Z = 解除）。Z 本体分支一字不动。
3. `snd_squeak` 走真实 API：`SoundManager` 只有 `play_file/...`，没有 `play_sfx/play_sound/
   play_effect` ⇒ 原来恒 False；改先调 `play_file('snd_squeak.wav')`（保留旧链兜底桩）。
4. 就寝窗口 = 「23:00 上下 10 分钟」= `[base-jitter, base+jitter]`：原来算成
   `target + jitter`（target 本身已带 ±jitter ⇒ 最晚拖到 23:20）。
5. `note_user_active()` 同时刷新 `last_interaction_time`（原来只有"他回完话"才刷新）。
6. `check_entertainment_needs`：删掉罐头"娱乐建议"else 分支（内置对话全删口径），
   并补 `has_active_conversation()` 守卫。

  A 同意判定 6 · B 附身征求落定 4（真 PossessionState）· C 带路征求落定 4 ·
  D Ctrl+Z 入口 3（AST）· E snd_squeak 5 · F 就寝窗口 5 · G note_user_active 1 ·
  H 娱乐需求 3（AST + 行为）· K 自检 4。
★ 零网络、零外部盘；只 import main（offscreen 环境变量），不构造 QApplication / RalseiPet。
"""
import ast
import datetime as _dt
import io
import os
import sys
import types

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

import main as MAIN  # noqa: E402
import possession as POSS  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((bool(ok), name, detail))
    print("[%s] %s%s" % ("PASS" if ok else "FAIL", name,
                         ("  <- " + str(detail)) if detail else ""))


def _read(p):
    with io.open(p, 'r', encoding='utf-8', newline='') as fh:
        return fh.read()


SRC = _read(MAIN_PY)
TREE = ast.parse(SRC)


def _func(tree, name):
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == name:
            return n
    return None


def _caller_names(fn):
    return {c.func.attr for c in ast.walk(fn)
            if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)}


class _Mem(object):
    def __init__(self, hist):
        self._h = hist

    def history(self, npc_id, limit=None):
        if isinstance(self._h, Exception):
            raise self._h
        return self._h


def _verdict_host(hist, has_mem=True):
    o = types.SimpleNamespace()
    o.npc_memory = _Mem(hist) if has_mem else None
    o._npc_consent_verdict = types.MethodType(MAIN.RalseiPet._npc_consent_verdict, o)
    return o


# ============================================================ A 同意判定
def t_verdict():
    print('\n[A] 同意判定 _npc_consent_verdict（聊过才同意）')
    check('A1 记忆里有 who=="player" ⇒ 同意',
          _verdict_host([{'who': 'player', 'text': '你好'}])._npc_consent_verdict('os_niko') is True)
    check('A2 只有他自己 / 别的 NPC 的话 ⇒ 不同意（负控制）',
          _verdict_host([{'who': 'os_niko', 'text': '嗯'},
                         {'who': 'susie', 'text': '喂'}])._npc_consent_verdict('os_niko') is False)
    check('A3 空历史 ⇒ 不同意',
          _verdict_host([])._npc_consent_verdict('os_niko') is False)
    check('A4 npc_memory 缺失 ⇒ 不同意（不炸）',
          _verdict_host([], has_mem=False)._npc_consent_verdict('os_niko') is False)
    check('A5 history 抛异常 ⇒ 按不同意（不炸）',
          _verdict_host(RuntimeError('boom'))._npc_consent_verdict('os_niko') is False)
    check('A6 条目不是 dict ⇒ 跳过不炸（负控制）',
          _verdict_host(['x', 3, {'who': 'player', 'text': '嗨'}])
          ._npc_consent_verdict('os_niko') is True)


# ============================================================ B 附身征求落定
def _poss_host(hist, asking=True):
    o = types.SimpleNamespace()
    o.npc_memory = _Mem(hist)
    o.possession = POSS.PossessionState()
    tgt = POSS.PossessionTarget('os_niko', name='Niko',
                                kind=POSS.KIND_CONSENT, scene='scene_a')
    o.possession.request(tgt, scene='scene_a')
    o.msgs = []
    o.begun = []
    o._npc_consent_verdict = types.MethodType(MAIN.RalseiPet._npc_consent_verdict, o)
    o._possession_ask_consent = types.MethodType(MAIN.RalseiPet._possession_ask_consent, o)
    o._item_menu_message = lambda m: o.msgs.append(m)
    o._possession_play_squeak = lambda: True
    o._possession_on_begin = lambda t: o.begun.append(getattr(t, 'npc_id', None))
    return o, tgt


def t_possess():
    print('\n[B] 附身征求落定（真 PossessionState）')
    o, tgt = _poss_host([{'who': 'player', 'text': '你好呀'}])
    o._possession_ask_consent(tgt)
    check('B1 聊过 ⇒ grant：状态进 MODE_POSSESSED 且走成立收尾',
          o.possession.mode == POSS.MODE_POSSESSED and o.begun == ['os_niko'],
          (o.possession.mode, o.begun))
    o2, tgt2 = _poss_host([{'who': 'os_niko', 'text': '嗯'}])
    o2._possession_ask_consent(tgt2)
    check('B2 没聊过 ⇒ refuse：状态 MODE_REFUSED、不附身、弹两句（问 + 摇头）',
          o2.possession.mode == POSS.MODE_REFUSED and not o2.possession.is_possessing
          and o2.begun == [] and len(o2.msgs) == 2,
          (o2.possession.mode, len(o2.msgs)))
    o3, tgt3 = _poss_host([{'who': 'player', 'text': '你好呀'}])
    o3.possession.stop('测试：已不在征求')
    o3._possession_ask_consent(tgt3)
    check('B3 负控制：已不在 asking ⇒ 不调 grant / 不附身',
          o3.possession.mode == POSS.MODE_FREE and o3.begun == [],
          (o3.possession.mode, o3.begun))
    fn = _func(TREE, '_possession_ask_consent')
    calls = _caller_names(fn) if fn is not None else set()
    check('B4 AST：_possession_ask_consent 里有 grant / refuse / _npc_consent_verdict',
          {'grant', 'refuse', '_npc_consent_verdict'} <= calls, sorted(calls))


# ============================================================ C 带路征求落定
class _Esc(object):
    def __init__(self):
        self.is_asking = True
        self.calls = []

    def grant(self):
        self.calls.append('grant')
        self.is_asking = False
        return MAIN.escort_mod.ESCORT_LEADING

    def refuse(self):
        self.calls.append('refuse')
        self.is_asking = False
        return MAIN.escort_mod.ESCORT_REFUSED


def _esc_host(hist, asking=True):
    o = types.SimpleNamespace()
    o.npc_memory = _Mem(hist)
    o.escort = _Esc()
    o.escort.is_asking = asking
    o.msgs = []
    o.begun = []
    o._npc_consent_verdict = types.MethodType(MAIN.RalseiPet._npc_consent_verdict, o)
    o._escort_ask_consent = types.MethodType(MAIN.RalseiPet._escort_ask_consent, o)
    o._item_menu_message = lambda m: o.msgs.append(m)
    o._escort_play_squeak = lambda: True
    o._escort_on_begin = lambda t: o.begun.append(getattr(t, 'npc_id', None))
    return o, types.SimpleNamespace(npc_id='os_niko', name='Niko')


def t_escort():
    print('\n[C] 带路征求落定')
    o, tgt = _esc_host([{'who': 'player', 'text': '一起走吧'}])
    o._escort_ask_consent(tgt)
    check('C1 聊过 ⇒ grant + _escort_on_begin',
          o.escort.calls == ['grant'] and o.begun == ['os_niko'],
          (o.escort.calls, o.begun))
    o2, tgt2 = _esc_host([])
    o2._escort_ask_consent(tgt2)
    check('C2 没聊过 ⇒ refuse、不带路、弹两句',
          o2.escort.calls == ['refuse'] and o2.begun == [] and len(o2.msgs) == 2,
          (o2.escort.calls, len(o2.msgs)))
    o3, tgt3 = _esc_host([{'who': 'player', 'text': 'x'}], asking=False)
    o3._escort_ask_consent(tgt3)
    check('C3 负控制：已不在 asking ⇒ 不调 grant / refuse',
          o3.escort.calls == [] and o3.begun == [], (o3.escort.calls, o3.begun))
    fn = _func(TREE, '_escort_ask_consent')
    calls = _caller_names(fn) if fn is not None else set()
    check('C4 AST：_escort_ask_consent 里有 grant / refuse / _npc_consent_verdict',
          {'grant', 'refuse', '_npc_consent_verdict'} <= calls, sorted(calls))


# ============================================================ D Ctrl+Z 入口
def t_ctrlz():
    print('\n[D] Ctrl+Z = 请求附身（AST）')
    kp = _func(TREE, 'keyPressEvent')
    cz_ok = False
    plain_ok = False
    for n in ast.walk(kp) if kp is not None else []:
        if not (isinstance(n, ast.If) and isinstance(n.test, ast.Compare)
                and 'Key_Z' in ast.dump(n.test)
                and 'ControlModifier' not in ast.dump(n.test)):
            continue
        # D1：同一个 Z 分支里有 ControlModifier 子分支，且子分支调 toggle_possession
        for inner in ast.walk(n):
            if isinstance(inner, ast.If) and 'ControlModifier' in ast.dump(inner.test) \
                    and 'toggle_possession' in _caller_names(inner):
                cz_ok = True
        # D2：原 Z 分支结构仍在（嵌套 if/else：if=toggle_possession / else=interact_scene_prop）
        for inner in ast.walk(n):
            if isinstance(inner, ast.If) and inner.orelse:
                if ('toggle_possession' in _caller_names(inner)
                        and 'interact_scene_prop' in _caller_names(inner)):
                    plain_ok = True
    check('D1 同一个 Z 分支里有 `ControlModifier` 子分支且调 toggle_possession',
          cz_ok, None)
    check('D2 原 Z 分支结构仍在（if=toggle_possession / else=interact_scene_prop）',
          plain_ok, None)
    i_cz = SRC.find('_Qt.ControlModifier')
    i_plain = SRC.find('if poss_z is not None and poss_z.is_possessing:')
    check('D3 Ctrl+Z 子分支排在"已附身 ⇒ 交回灵魂"判定之前',
          i_cz != -1 and i_plain != -1 and i_cz < i_plain, (i_cz, i_plain))


# ============================================================ E snd_squeak 真实 API
class _SM(object):
    def __init__(self, with_file=True, with_sfx=True):
        self.calls = []
        if with_file:
            self.play_file = lambda f: self.calls.append(('play_file', f))
        if with_sfx:
            self.play_sfx = lambda n: self.calls.append(('play_sfx', n))


def _squeak_host(sm):
    o = types.SimpleNamespace()
    o.sound_manager = sm
    o._possession_play_squeak = types.MethodType(MAIN.RalseiPet._possession_play_squeak, o)
    o._escort_play_squeak = types.MethodType(MAIN.RalseiPet._escort_play_squeak, o)
    return o


def t_squeak():
    print('\n[E] snd_squeak 走真实 API（SoundManager.play_file）')
    sm = _SM()
    r = _squeak_host(sm)._possession_play_squeak()
    check('E1 附身：调 play_file("snd_squeak.wav") 且返回 True',
          r is True and sm.calls == [('play_file', 'snd_squeak.wav')], sm.calls)
    sm2 = _SM()
    r2 = _squeak_host(sm2)._escort_play_squeak()
    check('E2 带路：调 play_file("snd_squeak.wav") 且返回 True',
          r2 is True and sm2.calls == [('play_file', 'snd_squeak.wav')], sm2.calls)
    sm3 = _SM(with_file=False, with_sfx=True)
    r3 = _squeak_host(sm3)._possession_play_squeak()
    check('E3 负控制：没有 play_file 的老桩 ⇒ 回落 play_sfx("snd_squeak")',
          r3 is True and sm3.calls == [('play_sfx', 'snd_squeak')], sm3.calls)
    o4 = types.SimpleNamespace(sound_manager=None)
    o4._possession_play_squeak = types.MethodType(MAIN.RalseiPet._possession_play_squeak, o4)
    check('E4 sound_manager 为 None ⇒ False（不炸）',
          o4._possession_play_squeak() is False)
    f1, f2 = _func(TREE, '_possession_play_squeak'), _func(TREE, '_escort_play_squeak')
    ok5 = True
    for fn in (f1, f2):
        strs = {c.value for c in ast.walk(fn) if isinstance(c, ast.Constant)}
        if 'snd_squeak.wav' not in strs or 'play_file' not in strs:
            ok5 = False
    check('E5 AST：两个方法都出现 play_file 与 "snd_squeak.wav"', ok5, None)


# ============================================================ F 就寝窗口
_DAY = _dt.date(2026, 10, 12)
_TARGET = _dt.datetime(2026, 10, 12, 23, 3)   # random.Random(20261012) jitter=+3


def _bed_stub():
    o = types.SimpleNamespace()
    o.BEDTIME_ENABLED = True
    o.BEDTIME_HOUR = 23
    o.BEDTIME_JITTER_MINUTES = 10
    o.BEDTIME_WAKE_HOUR = 7
    o.BEDTIME_CHECK_INTERVAL = 5.0
    o.BEDTIME_HOME_SCENE = 'desktop'
    o._last_bedtime_check = 0.0
    o._bedtime_sleep = False
    o.is_sleeping = False
    o.current_scene = 'desktop'
    o.calls = []
    o.go_to_bed = lambda: (o.calls.append('bed') or True)
    o._bedtime_busy = lambda: False
    o._bedtime_target_time = types.MethodType(MAIN.RalseiPet._bedtime_target_time, o)
    return o


def _bed_fire(o, hh, mm):
    o._last_bedtime_check = 0.0
    ts = _dt.datetime(2026, 10, 12, hh, mm).timestamp()
    return MAIN.RalseiPet._bedtime_tick(o, ts)


def t_bedtime():
    print('\n[F] 就寝窗口 [base-jitter, base+jitter]')
    o = _bed_stub()
    check('F0 夹具自检：2026-10-12 的落点 = 23:03',
          MAIN.RalseiPet._bedtime_target_time(o, _DAY) == _TARGET,
          MAIN.RalseiPet._bedtime_target_time(o, _DAY).strftime('%H:%M'))
    o1 = _bed_stub()
    r1 = _bed_fire(o1, 23, 11)
    check('F1 23:11（> 23:10 窗口上界）⇒ 窗口已过：不就寝、记 fired',
          r1 is False and 'bed' not in o1.calls
          and getattr(o1, '_bedtime_fired_date', None) == '2026-10-12',
          (r1, o1.calls, getattr(o1, '_bedtime_fired_date', None)))
    o2 = _bed_stub()
    r2 = _bed_fire(o2, 23, 4)
    check('F2 23:04（落点后、窗口内）⇒ 照常就寝',
          r2 is True and 'bed' in o2.calls,
          (r2, o2.calls))
    o3 = _bed_stub()
    r3 = _bed_fire(o3, 22, 55)
    check('F3 22:55（窗口开始 22:50 后、但早于落点 23:03）⇒ 等落点：不就寝、不记 fired',
          r3 is False and 'bed' not in o3.calls
          and getattr(o3, '_bedtime_fired_date', None) is None,
          (r3, o3.calls))
    fn = _func(TREE, '_bedtime_tick')
    code = ast.unparse(fn) if fn is not None else ''
    check('F4 AST：window_end 由 base（BEDTIME_HOUR）+ jitter 算，不再基于 target',
          '_base' in code and 'window_end = _base + _dt.timedelta' in code,
          None)
    o5 = _bed_stub()
    r5 = _bed_fire(o5, 23, 10)
    check('F5 23:10（窗口上界这一分钟仍算窗口内）⇒ 照常就寝',
          r5 is True and 'bed' in o5.calls, (r5, o5.calls))


# ============================================================ G note_user_active
def t_user_active():
    print('\n[G] note_user_active 刷新 last_interaction_time')
    o = types.SimpleNamespace()
    o.last_interaction_time = 0.0
    o._last_autonomous_speech_time = None
    o.note_user_active = types.MethodType(MAIN.RalseiPet.note_user_active, o)
    o.note_user_active()
    check('G1 note_user_active 同时刷新 last_interaction_time 与退避状态',
          o.last_interaction_time > 0 and o._last_user_active_time == o.last_interaction_time
          and o._proactive_ignored == 0 and o._proactive_pending is False,
          (o.last_interaction_time > 0, o._proactive_ignored))


# ============================================================ H 娱乐需求
def t_entertain():
    print('\n[H] check_entertainment_needs（删罐头 + 聊天中守卫）')
    fn = _func(TREE, 'check_entertainment_needs')
    code = ast.unparse(fn) if fn is not None else ''
    check('H1 AST：罐头娱乐建议已删（无 entertainment_suggestions / add_dialogue）',
          'entertainment_suggestions' not in code and 'add_dialogue' not in code,
          None)
    check('H2 AST：仍在视频分支调 check_video_apps，且有 has_active_conversation 守卫',
          'check_video_apps' in code and 'has_active_conversation' in code,
          None)
    o = types.SimpleNamespace()
    o.is_sleeping = False
    o.game_state = {}
    o._is_being_dragged = False
    o.is_watching_video = False
    o.calls = []
    o.dialogue_ui = types.SimpleNamespace(
        is_typing=False,
        isVisible=lambda: True,
        has_active_conversation=lambda: True,
        add_dialogue=lambda *a, **k: o.calls.append('say'),
        show_dialogue=lambda *a, **k: o.calls.append('show'))
    o.check_video_apps = lambda: o.calls.append('video')
    o.check_entertainment_needs = types.MethodType(
        MAIN.RalseiPet.check_entertainment_needs, o)
    o.check_entertainment_needs()
    check('H3 行为级：正在聊天中 ⇒ 不插话（不调 check_video_apps / add_dialogue）',
          o.calls == [], o.calls)


# ============================================================ K 自检
def t_selfcheck():
    print('\n[K] 自检')
    raw = open(MAIN_PY, 'rb').read()
    check('K1 main.py 无 BOM', not raw.startswith(b'\xef\xbb\xbf'), None)
    names = [n for _ok, n, _d in RESULTS]
    check('K2 判据名无重复', len(names) == len(set(names)), len(names))
    check('K3 判据条数固定（不随环境变）', len(RESULTS) == 34, len(RESULTS))
    _src = _read(__file__)
    _bad = [x + y for x in ('E', 'D') for y in (':/', ':\\')]
    check('K4 零外部盘（不依赖 E/D 盘绝对路径）',
          not any(b in _src for b in _bad), None)


def main():
    t_verdict()
    t_possess()
    t_escort()
    t_ctrlz()
    t_squeak()
    t_bedtime()
    t_user_active()
    t_entertain()
    t_selfcheck()
    total = len(RESULTS)
    passed = sum(1 for ok, _n, _d in RESULTS if ok)
    print('-' * 68)
    print('第248轮 剩余bug修复（一）：%d/%d PASS, %d FAIL'
          % (passed, total, total - passed))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
