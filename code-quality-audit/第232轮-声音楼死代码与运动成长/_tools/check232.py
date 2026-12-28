# -*- coding: utf-8 -*-
r"""check232 —— 声音 / 楼 / 死代码 / 运动成长（第232轮）。

用户口径（2026-12-28 逐条裁定）：「7，该删的就删」「声音就用原作那样的」「楼你就做吧」
「12,那就做」（运动成长）。

本套件钉五件事：
  A 楼（子代理诊断 高 1 / 高 2 / 中 弹跳地面下沉）；
  B 运动成长（`move_ok` 接线 —— `EXP_MOVE_OK` 原来是死常量）；
  C 死代码（`_apply_scale_to_scene` / `move_to_edge_and_shrink` / `_is_thrown` 分支）；
  D 声音 = 原作 SE（`jump.wav` / `footstep.wav` 在盘上 + 起跳音效接线）；
  E 自检。

★ 零 Qt 构造（只 import 模块与 main 取方法）、零网络、零外部盘。
"""
import ast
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
FM_PY = os.path.join(MODS, 'floor_manager.py')
SOUNDS = os.path.join(PET, 'assets', 'sounds')

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
for _p in (os.path.join(PET, 'src'), MODS):
    if _p not in sys.path:
        sys.path.append(_p)

import floor_manager as FM  # noqa: E402
import motion_profile as MP  # noqa: E402
from main import RalseiPet  # noqa: E402
import main as MAIN  # noqa: E402
from PyQt5.QtCore import QPoint  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((bool(ok), name, detail))
    print("[%s] %s%s" % ("PASS" if ok else "FAIL", name,
                         ("  <- " + str(detail)) if detail else ""))


def _read(p):
    with io.open(p, 'r', encoding='utf-8', newline='') as fh:
        return fh.read()


def _func_src(src, name):
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return ast.get_source_segment(src, node) or ''
    return ''


def _has_func(src, name):
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return True
    return False


# ============================================================ A 楼
class _W32(object):
    def __init__(self, valid=(), prev=None):
        self.valid = set(valid)
        self.prev = dict(prev or {})
        self.sp = []

    def IsWindow(self, h):
        return h in self.valid

    def GetWindow(self, h, cmd):
        return self.prev.get(h, 0)

    def SetWindowPos(self, hwnd, insert, x, y, cx, cy, flags):
        self.sp.append((hwnd, insert))
        return True


def t_floor():
    print('\n[A] 楼')
    fm_src = _read(FM_PY)
    check('A1 floor_manager 定义 GW_HWNDPREV == 3',
          'GW_HWNDPREV = 3' in fm_src, None)
    A, C = 0xAA, 0xCC
    real = FM.win32gui
    try:
        FM.win32gui = _W32(valid=(A, C), prev={A: C})
        fm = FM.FloorManager()
        fm.underlying_windows = [{'hwnd': A, 'rect': (0, 0, 100, 100), 'z_order': 1}]
        fm.floors = [{'type': 'window', 'window_hwnd': A, 'rect': (0, 0, 100, 100),
                      'visible_rects': [(0, 0, 100, 100)], 'z_order': 1,
                      'platform_height': 5}]
        got = fm.get_insert_after_hwnd({'type': 'window', 'window_hwnd': A}, foot_y=50)
        check('A2 站在窗口上 ⇒ 锚点 = GetWindow(A, GW_HWNDPREV)（不是 A 自己）',
              got == C, got)
        check('A3 负控制：锚点 != 所站窗口自己（否则宠物被自己站的板挡住）',
              got != A, got)
        FM.win32gui = _W32(valid=(A,), prev={})
        fm2 = FM.FloorManager()
        fm2.underlying_windows = [{'hwnd': A, 'rect': (0, 0, 100, 100), 'z_order': 1}]
        fm2.floors = [{'type': 'window', 'window_hwnd': A, 'rect': (0, 0, 100, 100),
                       'visible_rects': [(0, 0, 100, 100)], 'z_order': 1,
                       'platform_height': 5}]
        got2 = fm2.get_insert_after_hwnd({'type': 'window', 'window_hwnd': A}, foot_y=50)
        check('A4 所站窗口已是 z 序最前（GW_HWNDPREV == 0）⇒ HWND_TOP',
              got2 == FM.HWND_TOP, got2)
    finally:
        FM.win32gui = real

    src = _read(MAIN_PY)
    cwm = _func_src(src, 'check_window_movement')
    i_fall = cwm.find('self.start_falling(reason=\'floor_removed\')')
    i_ret = cwm.find('return', i_fall)
    i_elif = cwm.find('elif new_h > old_h:')
    check('A5 高 2：start_falling 之后立刻 return（不再写 current_floor = new_floor）',
          0 <= i_fall < i_ret < i_elif, (i_fall, i_ret, i_elif))

    ub = _func_src(src, 'update_bounce')
    check('A6 中：update_bounce 用 _bounce_params 缓存 ground_y（不再每帧拿 start_pos 现算）',
          "_bounce_params.get('ground_y')" in ub
          and "_bounce_params['ground_y'] = ground_y" in ub, None)

    class _FakeTime(object):
        def __init__(self):
            self.t = 1000.0

        def time(self):
            return self.t

    class _Host(object):
        def __init__(self):
            self._bounce_params = {
                'start_time': 1000.0, 'start_pos': QPoint(0, 100),
                'velocity_y': -300.0, 'gravity': 1800, 'damping': 0.55,
                'bounce_count': 0, 'max_bounces': 3}
            self.moved = []
            self._bounce_timer = types.SimpleNamespace(stop=lambda: None)

        def _fall_ground_y(self, y):
            return int(y) + 32

        def move(self, x, y):
            self.moved.append((x, y))

    real_time = MAIN.time
    try:
        ft = _FakeTime()
        MAIN.time = ft
        h = _Host()
        RalseiPet.update_bounce(h)
        ft.t = 1000.5
        RalseiPet.update_bounce(h)
        g1 = h._bounce_params.get('ground_y')
        ft.t = 1001.0
        RalseiPet.update_bounce(h)
        g2 = h._bounce_params.get('ground_y')
        last_y = h.moved[-1][1] if h.moved else None
        check('A7 行为：两次触地 ground_y 不变（132），落点 y 不往下沉',
              g1 == 132 and g2 == 132 and last_y == 132, (g1, g2, last_y))
    finally:
        MAIN.time = real_time


# ============================================================ B 运动成长
def t_motion():
    print('\n[B] 运动成长')
    src = _read(MAIN_PY)
    tick = _func_src(src, '_npc_roam_tick')
    check('B1 _npc_roam_tick 的 moved 循环里调 _motion_note_practice(\'move_ok\')',
          "'move_ok'" in tick and '_motion_note_practice' in tick, None)
    check('B2 EXP_MOVE_OK == 4.0 且 _motion_note_practice 认 move_ok',
          MP.EXP_MOVE_OK == 4.0 and "'move_ok': motion_profile_mod.EXP_MOVE_OK" in src,
          MP.EXP_MOVE_OK)

    class _H(object):
        _motion_exp_map = {}
        _motion_dirty = False
        _motion_saved_at = 0.0

        def _motion_progress_ensure(self):
            pass

        def _motion_progress_save(self):
            pass

    h = _H()
    RalseiPet._motion_note_practice(h, 'move_ok', npc_id='ralsei')
    check('B3 行为：move_ok 给该 NPC 加 4.0 经验',
          h._motion_exp_map.get('ralsei') == 4.0, h._motion_exp_map)
    check('B4 负控制：move_ok 现在有调用点（原来 EXP_MOVE_OK 是死常量）',
          src.count("_motion_note_practice('move_ok'") >= 1,
          src.count("_motion_note_practice('move_ok'"))


# ============================================================ C 死代码
def t_dead():
    print('\n[C] 死代码')
    src = _read(MAIN_PY)
    check('C1 _apply_scale_to_scene 已删（零调用）',
          not _has_func(src, '_apply_scale_to_scene'), None)
    check('C2 move_to_edge_and_shrink 已删（零调用）',
          not _has_func(src, 'move_to_edge_and_shrink'), None)
    _tree = ast.parse(src)
    _thrown = [n for n in ast.walk(_tree)
               if (isinstance(n, ast.Attribute) and n.attr == '_is_thrown')
               or (isinstance(n, ast.Constant) and n.value == '_is_thrown')]
    check('C3 _is_thrown 分支与属性已删（全仓无 True 调用方）',
          not _thrown, len(_thrown))


# ============================================================ D 声音
def t_sound():
    print('\n[D] 声音 = 原作 SE')

    def _wav_ok(name):
        p = os.path.join(SOUNDS, name)
        if not os.path.isfile(p):
            return False
        with open(p, 'rb') as fh:
            head = fh.read(12)
        return head[:4] == b'RIFF' and head[8:12] == b'WAVE'

    check('D1 jump.wav 在盘上且是合法 WAV（= 原作 snd_jump_bc.wav）', _wav_ok('jump.wav'), None)
    check('D2 footstep.wav 在盘上且是合法 WAV（= 原作 snd_step1_L.wav）',
          _wav_ok('footstep.wav'), None)
    check('D3 snd_spellcast.wav / snd_splat.wav 仍在盘上（原作文件）',
          _wav_ok('snd_spellcast.wav') and _wav_ok('snd_splat.wav'), None)
    src = _read(MAIN_PY)
    sj = _func_src(src, 'start_jump')
    check('D4 start_jump 调 play_jump（起跳音效接线）', 'play_jump' in sj, None)
    check('D5 原地小跳（_hop_mode）也调 play_jump',
          src.count('play_jump()') >= 2, src.count('play_jump()'))


# ============================================================ E 自检
def t_selfcheck():
    print('\n[E] 自检')
    raw = open(FM_PY, 'rb').read()
    check('E1 floor_manager.py 无 BOM', not raw.startswith(b'\xef\xbb\xbf'), None)
    names = [n for _ok, n, _d in RESULTS]
    check('E2 判据名无重复', len(names) == len(set(names)), len(names))
    check('E3 判据条数固定（不随环境变）', len(RESULTS) == 21, len(RESULTS))
    _src = _read(__file__)
    _bad = [x + y for x in ('E', 'D') for y in (':/', ':\\')]
    check('E4 零外部盘（不依赖 E/D 盘绝对路径）',
          not any(b in _src for b in _bad), None)


def main():
    t_floor()
    t_motion()
    t_dead()
    t_sound()
    t_selfcheck()
    total = len(RESULTS)
    passed = sum(1 for ok, _n, _d in RESULTS if ok)
    print('-' * 68)
    print('第232轮 声音/楼/死代码/运动成长：%d/%d PASS, %d FAIL' % (passed, total, total - passed))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
