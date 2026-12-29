# -*- coding: utf-8 -*-
r"""check233 —— `跳跃要求`（第233轮）。

用户口径（`跳跃要求` 文件，2026-12-28 21:52，逐字）：
  「只有在我拖拽他的时候才是默认最高层级，其他时候都按照建楼要求的来，当然，不拖拽的时候
    他也能在最高层级，只不过在拖拽的时候不管是在哪个层级他都会在最高层级就是了，记住，
    重点优化他在不同窗口间的移动衔接，不同层级的遮挡关系等等，都按照最严格的要求来，而且，
    他在要进入不同层级时会有动画衔接，就比如从低层窗口跳到高层窗口，要走到高层窗口边缘
    （预留出跳跃距离）然后跳，如果低层窗口的范围不够他走过去，那就停在低层窗口的边缘跳，
    但如果距离太远也就是超过3个文件夹的宽度那就不能跳过去，具体用什么动画我记得我在要求里
    说了，一定是面向要跳的目标窗口，走到边缘，以2D游戏跳跃的呈现轨迹运动过去。如果要跳下去，
    那就一样，但如果目标窗口距离他所在的窗口层数差异超过3层，那就会触发splat动画，过2s左右
    恢复，注意，这只是跳下去会触发的」

本套件钉五件事：
  A 拖拽时最高层级；
  B 3 个文件夹宽度硬上限；
  C 起跳面向目标窗口；
  D 向下跳 > 3 层 ⇒ splat（约 2s）；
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

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
for _p in (os.path.join(PET, 'src'), MODS):
    if _p not in sys.path:
        sys.path.append(_p)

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


SRC = _read(MAIN_PY)


# ============================================================ A 拖拽最高层级
def t_drag():
    print('\n[A] 拖拽时最高层级')
    src = _func_src(SRC, '_apply_pet_z_order')
    check('A1 _apply_pet_z_order 里有拖拽分支（_is_being_dragged ⇒ HWND_TOPMOST）',
          '_is_being_dragged' in src and 'HWND_TOPMOST' in src, None)
    i_drag = src.find('_is_being_dragged')
    i_top = src.find('floor_manager_mod.HWND_TOPMOST')
    check('A2 拖拽分支排在正常楼层逻辑之前（拖拽时直接置顶）',
          0 <= i_drag < i_top, (i_drag, i_top))

    class _FM(object):
        def __init__(self):
            self.calls = []

        def get_insert_after_hwnd(self, floor=None, foot_y=None):
            self.calls.append('insert')
            return 0x99

    class _Host(object):
        pass

    h = _Host()
    h.winId = lambda: 0x1234
    h.pos = lambda: QPoint(100, 100)
    h.height = lambda: 100
    h._scene_topmost_on = False
    h._is_being_dragged = True
    h.current_floor = {'type': 'desktop'}
    h.floor_manager = _FM()
    got = []
    real = MAIN.FloorManager.set_window_behind
    try:
        MAIN.FloorManager.set_window_behind = staticmethod(
            lambda hwnd, after: got.append((hwnd, after)) or True)
        RalseiPet._apply_pet_z_order(h)
    finally:
        MAIN.FloorManager.set_window_behind = real
    check('A3 行为：拖拽中 ⇒ 下发 HWND_TOPMOST（且没走楼层锚点）',
          got and got[0][1] == MAIN.floor_manager_mod.HWND_TOPMOST
          and not h.floor_manager.calls, got)

    h2 = _Host()
    h2.winId = lambda: 0x1234
    h2.pos = lambda: QPoint(100, 100)
    h2.height = lambda: 100
    h2._scene_topmost_on = False
    h2._is_being_dragged = False
    h2.current_floor = {'type': 'desktop'}
    h2.floor_manager = _FM()
    got2 = []
    try:
        MAIN.FloorManager.set_window_behind = staticmethod(
            lambda hwnd, after: got2.append((hwnd, after)) or True)
        RalseiPet._apply_pet_z_order(h2)
    finally:
        MAIN.FloorManager.set_window_behind = real
    check('A4 负控制：不拖拽 ⇒ 走楼层锚点（不是恒 topmost）',
          got2 and got2[0][1] != MAIN.floor_manager_mod.HWND_TOPMOST
          and h2.floor_manager.calls == ['insert'], (got2, h2.floor_manager.calls))

    mp = _func_src(SRC, 'mousePressEvent')
    i_set = mp.find('self._is_being_dragged = True')
    i_z = mp.find('_apply_pet_z_order')
    check('A5 mousePressEvent 置拖拽标记后立刻 _apply_pet_z_order（不等 1 秒节拍）',
          0 <= i_set < i_z, (i_set, i_z))


# ============================================================ B 3 个文件夹宽度
def t_cap():
    print('\n[B] 3 个文件夹宽度硬上限')
    check('B1 DESKTOP_FOLDER_WIDTH_PX == 75.0', MAIN.DESKTOP_FOLDER_WIDTH_PX == 75.0,
          MAIN.DESKTOP_FOLDER_WIDTH_PX)
    check('B2 JUMP_MAX_FOLDER_WIDTHS == 3', MAIN.JUMP_MAX_FOLDER_WIDTHS == 3,
          MAIN.JUMP_MAX_FOLDER_WIDTHS)
    check('B3 JUMP_MAX_DISTANCE_PX == 225.0（= 75 × 3）',
          MAIN.JUMP_MAX_DISTANCE_PX == 225.0, MAIN.JUMP_MAX_DISTANCE_PX)

    class _P(object):
        jump_duration = 1.0
        gravity = 500.0
        _runup_ready = False
        _last_move_speed_px_s = 0.0
        _runup_best_px_s = 0.0

        def _max_run_px_s(self):
            return 1000.0

        def _motion_eff(self):
            return {'jump': 1.0, 'run': 1.0, 'accel': 1.0}

    def _gate(dx):
        p = _P()
        p.jump_start_pos = QPoint(500, 500)
        p.jump_target_pos = QPoint(500 + int(dx), 500)
        ok = RalseiPet._jump_reach_ok(p)
        return ok, getattr(p, '_jump_reject', None)

    ok302, rej302 = _gate(302)
    check('B4 行为：dx=302 ⇒ 拒绝，reason == too_far_hard，上限 225',
          ok302 is False and rej302 is not None and rej302[0] == 'too_far_hard'
          and rej302[2] == 225.0, rej302)
    ok200, _ = _gate(200)
    check('B5 行为：dx=200（≤225）⇒ 放行（负控制：不是恒拒）', ok200 is True, ok200)
    ok226, rej226 = _gate(226)
    check('B6 行为：dx=226（刚过 225）⇒ 拒绝 too_far_hard',
          ok226 is False and rej226 is not None and rej226[0] == 'too_far_hard', rej226)
    rj = _func_src(SRC, '_on_jump_rejected')
    check('B7 硬上限也进求助（reason 元组含 too_far_hard）',
          "'too_far_hard'" in rj, None)


# ============================================================ C 面向目标窗口
def t_face():
    print('\n[C] 起跳面向目标窗口')
    sj = _func_src(SRC, 'start_jump')
    check('C1 start_jump 里按 dx 设 current_direction（right / left）',
          "self.current_direction = 'right'" in sj
          and "self.current_direction = 'left'" in sj, None)
    i_dir = sj.find("self.current_direction = 'right'")
    i_lock = sj.find('_lock_jump_velocity')
    check('C2 朝向写在起跳锁速之前（起跳那一刻就面向目标）',
          0 <= i_dir < i_lock, (i_dir, i_lock))


# ============================================================ D 向下跳 > 3 层
def t_splat():
    print('\n[D] 向下跳 > 3 层 ⇒ splat（约 2s）')
    check('D1 FALL_SPLAT_HOLD 有 jump_down_far == 2.0',
          MAIN.FALL_SPLAT_HOLD.get('jump_down_far') == 2.0,
          MAIN.FALL_SPLAT_HOLD.get('jump_down_far'))
    f = getattr(MAIN, '_jump_down_splat_drop', None)
    check('D2 纯函数 _jump_down_splat_drop 在模块级', callable(f), f)
    check('D3 向下 4 层（z 差 -20）⇒ 4.0 层 > 3 ⇒ 该摔',
          f(-20) == 4.0 and f(-20) > 3.0, f(-20) if callable(f) else None)
    check('D4 负控制：向下 3 层（z 差 -15）⇒ 3.0 层，不 > 3 ⇒ 不摔',
          f(-15) == 3.0 and not (f(-15) > 3.0), f(-15) if callable(f) else None)
    check('D5 负控制：向上跳（z 差 +20）⇒ 0（只向下跳触发）',
          f(20) == 0.0 and f(0) == 0.0, (f(20), f(0)) if callable(f) else None)
    hj = _func_src(SRC, 'handle_jump')
    check('D6 handle_jump 落地分支：_drop_layers > 3.0 ⇒ trigger_splat()',
          '_jump_down_splat_drop' in hj and '_drop_layers > 3.0' in hj
          and 'trigger_splat()' in hj and "'jump_down_far'" in hj, None)


# ============================================================ E 自检
def t_selfcheck():
    print('\n[E] 自检')
    raw = open(MAIN_PY, 'rb').read()
    check('E1 main.py 无 BOM', not raw.startswith(b'\xef\xbb\xbf'), None)
    names = [n for _ok, n, _d in RESULTS]
    check('E2 判据名无重复', len(names) == len(set(names)), len(names))
    check('E3 判据条数固定（不随环境变）', len(RESULTS) == 22, len(RESULTS))
    _src = _read(__file__)
    _bad = [x + y for x in ('E', 'D') for y in (':/', ':\\')]
    check('E4 零外部盘（不依赖 E/D 盘绝对路径）',
          not any(b in _src for b in _bad), None)


def main():
    t_drag()
    t_cap()
    t_face()
    t_splat()
    t_selfcheck()
    total = len(RESULTS)
    passed = sum(1 for ok, _n, _d in RESULTS if ok)
    print('-' * 68)
    print('第233轮 跳跃要求：%d/%d PASS, %d FAIL' % (passed, total, total - passed))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
