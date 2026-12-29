# -*- coding: utf-8 -*-
r"""check237 —— 飞行途中按「要落上去的那一层」排 z 序（第237轮）。

用户口径（`跳跃要求` 2026-12-28 21:52）：
  「重点优化他在不同窗口间的移动衔接，**不同层级的遮挡关系**等等，都按照最严格的要求来」

原来只有**落地那一帧**才 `_apply_pet_z_order()`，而它读的是 `current_floor`（起跳层）：
  · 从桌面（1楼）跳上窗口：飞行途中他仍在"所有应用窗口之下" ⇒ 被目标窗口挡个正着，
    落地那一帧才突然冒出来；
  · 反过来（窗口 → 桌面）也一样：按起跳层算的锚点是那块窗口之上，落地前都"站在"窗口上。

本轮：
  ① `_apply_pet_z_order(floor=None)` 多一个可选 `floor`（不给时照旧读 `current_floor`）；
  ② `handle_jump` 的**飞行段**（`self.move(x, y)` 之后）按 `jump_target_floor` 换一次层
     （`_jump_z_applied` 按目标楼层对象去重 ⇒ 每跳只调一次）；
  ③ `start_jump` 把 `_jump_z_applied` 清成 None（新的一跳各算一次）。

★ 零网络、零外部盘、零 Qt 构造。
"""
import ast
import inspect
import io
import os
import sys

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

from PyQt5.QtCore import QPoint, QRect  # noqa: E402
from main import RalseiPet  # noqa: E402
import main as MAIN  # noqa: E402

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


SRC = _read(MAIN_PY)
HJ = _func_code(SRC, 'handle_jump')
SJ = _func_code(SRC, 'start_jump')


def t_source():
    print('\n[A] 源码级（剥注释）')
    sig = str(inspect.signature(RalseiPet._apply_pet_z_order))
    check('A1 `_apply_pet_z_order` 签名多了一个可选 floor（默认 None）',
          sig == '(self, floor=None)', sig)
    check('A2 handle_jump 里有 `_apply_pet_z_order(floor=self.jump_target_floor)`',
          '_apply_pet_z_order(floor=self.jump_target_floor)' in HJ.replace(' ', ''), None)
    i_move = HJ.find('self.move(x, y)')
    i_z = HJ.find('_apply_pet_z_order(floor=self.jump_target_floor)')
    check('A3 这一句排在飞行段 self.move(x, y) 之后', 0 <= i_move < i_z, (i_move, i_z))
    check('A4 换层有去重（_jump_z_applied 按目标楼层对象比）',
          '_jump_z_applied' in HJ and 'isnotself.jump_target_floor' in HJ.replace(' ', ''), None)
    check('A5 start_jump 把 _jump_z_applied 清成 None（新的一跳各算一次）',
          'self._jump_z_applied=None' in SJ.replace(' ', ''), None)
    check('A6 负控制：落地那一帧的 `_apply_pet_z_order()`（不带参数）仍在',
          'self._apply_pet_z_order()' in HJ, None)


def t_behavior():
    print('\n[B] 行为级')
    # ---- B1：_apply_pet_z_order(floor=...) 真的把 floor 交给 get_insert_after_hwnd ----
    seen = []

    class _FM(object):
        def get_insert_after_hwnd(self, floor=None, foot_y=None):
            seen.append(floor)
            return 0x77

    class _Host(object):
        pass

    h = _Host()
    h.winId = lambda: 0x1234
    h.pos = lambda: QPoint(100, 100)
    h.height = lambda: 71
    h._scene_topmost_on = False
    h._is_being_dragged = False
    h.current_floor = {'type': 'desktop'}
    h.floor_manager = _FM()
    target = {'type': 'window', 'window_hwnd': 4321}
    got = []
    real = MAIN.FloorManager.set_window_behind
    try:
        MAIN.FloorManager.set_window_behind = staticmethod(
            lambda hwnd, after: got.append((hwnd, after)) or True)
        RalseiPet._apply_pet_z_order(h, floor=target)
        RalseiPet._apply_pet_z_order(h)
    finally:
        MAIN.FloorManager.set_window_behind = real
    check('B1 floor= 给了就用它（飞行途中 = 目标楼层）',
          seen and seen[0] is target, seen[:1])
    check('B2 负控制：不给 floor ⇒ 照旧读 current_floor（站定口径不变）',
          len(seen) >= 2 and seen[1] is h.current_floor, seen[1:2])

    # ---- B3~B6：真 handle_jump 飞行段 ----
    class JumpPet(object):
        def __init__(self, tgt_floor, hop=False):
            self.jump_duration = 1.0
            self.gravity = 500.0
            self.jump_start_time = 0.0
            self.jump_start_pos = QPoint(500, 900)
            self.jump_target_pos = QPoint(500, 900)
            self._jump_vx0 = 0.0
            self._jump_vy0 = -250.0
            self._jump_dur0 = 1.0
            self.is_jumping = True
            self._jump_anim_override = None
            self._hop_mode = bool(hop)
            self.spatial_pos = {'x': 500, 'y': 900, 'z': 0}
            self.jump_start_spatial = dict(self.spatial_pos)
            self.jump_target_z = 5
            self.jump_z_diff = 5
            self.current_floor = {'type': 'desktop', 'platform_height': 0}
            self.jump_target_floor = tgt_floor
            self.current_platform_z = 0
            self.current_window = None
            self.window_level = 0
            self.last_window_rect = None
            self._x, self._y = 500, 900
            self.z_calls = []
            self.anim_calls = []

            class _FM2(object):
                def get_all_floors(self):
                    return []

                def floor_visible_contains(self, floor, pt):
                    return True

            self.floor_manager = _FM2()

        def pos(self):
            return QPoint(self._x, self._y)

        def width(self):
            return 136

        def height(self):
            return 71

        def move(self, x, y):
            self._x, self._y = int(x), int(y)

        def show(self):
            pass

        def change_animation(self, *a, **k):
            self.anim_calls.append(a[0] if a else None)

        def play_animation_once(self, *a, **k):
            pass

        def _apply_pet_z_order(self, floor=None):
            self.z_calls.append(floor)
            return True

        def _clamp_pos_to_desktop(self, x, y):
            return x, y

        _floor_identity_key = staticmethod(RalseiPet._floor_identity_key)

        def _sync_window_cache_from_floor(self, f):
            self.current_window = None

        def start_falling(self, *a, **k):
            pass

    W = {'type': 'window', 'window_hwnd': 900, 'platform_height': 5}
    p = JumpPet(W)
    RalseiPet.handle_jump(p, 0.3, 0.3)
    check('B3 飞行途中按目标楼层换一次层（_apply_pet_z_order(floor=W)）',
          p.z_calls == [W], p.z_calls)
    RalseiPet.handle_jump(p, 0.4, 0.4)
    check('B4 同一跳里只换一次（第二帧不再调）', p.z_calls == [W], p.z_calls)
    check('B5 飞行途中动画仍是 jump_ball（没被 z 序那步带歪）',
          p.anim_calls and p.anim_calls[-1] == 'jump_ball', p.anim_calls[-3:])

    p2 = JumpPet(None)
    RalseiPet.handle_jump(p2, 0.3, 0.3)
    check('B6 负控制：没有目标楼层（jump_target_floor=None）⇒ 不换层',
          p2.z_calls == [], p2.z_calls)

    p3 = JumpPet(W, hop=True)
    RalseiPet.handle_jump(p3, 0.3, 0.3)
    check('B7 惊讶原地小跳（_hop_mode）同样按目标楼层换层（不再被自己站的板挡住）',
          p3.z_calls == [W], p3.z_calls)


def t_selfcheck():
    print('\n[C] 自检')
    raw = open(MAIN_PY, 'rb').read()
    check('C1 main.py 无 BOM', not raw.startswith(b'\xef\xbb\xbf'), None)
    names = [n for _ok, n, _d in RESULTS]
    check('C2 判据名无重复', len(names) == len(set(names)), len(names))
    check('C3 判据条数固定（不随环境变）', len(RESULTS) == 15, len(RESULTS))
    _src = _read(__file__)
    _bad = [x + y for x in ('E', 'D') for y in (':/', ':\\')]
    check('C4 零外部盘（不依赖 E/D 盘绝对路径）',
          not any(b in _src for b in _bad), None)


def main():
    t_source()
    t_behavior()
    t_selfcheck()
    total = len(RESULTS)
    passed = sum(1 for ok, _n, _d in RESULTS if ok)
    print('-' * 68)
    print('第237轮 飞行中遮挡：%d/%d PASS, %d FAIL' % (passed, total, total - passed))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
