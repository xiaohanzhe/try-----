# -*- coding: utf-8 -*-
r"""check241 —— 向上跳只认**相邻的上一层**，且上一层从四条边都能进（第241轮）。

用户口径（2026-12-31）：「能跳上上一层，但不能说穿墙的那种跳法」。

楼诊断 · 中「`get_jump_destinations` 向上候选过滤使 left/right 分支成死代码」：
  `get_jump_destinations` 的向上候选只给「宠物在它正下方（x 在跨度内、y 在下沿之下）」
  那一种 ⇒ `_floor_entry_plan` 的左/右/上边三条分支对向上跳永远走不到（死代码），
  宠物站在上一层窗口旁边时跳不上去。

本轮：
  ① `FloorManager.adjacent_upper_floor(current_floor)` —— 与 `adjacent_lower_floor` 对称，
     只返回**相邻的那一层**（已是最顶层 → None）；
  ② `_nearest_floor_jump`：
       · 更高的候选里**只留相邻的上一层**（越过中间层直接跳上去 = 穿墙，滤掉）；
       · 把相邻上一层**显式**加进候选 ⇒ `_floor_entry_plan` 四条边（左/右/上/下）都能进；
       · 老 FakeFloorManager 桩没有 `adjacent_upper_floor` ⇒ 按"没有上一层"处理，不炸。

★ 零网络、零外部盘、零 Qt 构造。
"""
import ast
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
FM_PY = os.path.join(MODS, 'floor_manager.py')

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
for _p in (os.path.join(PET, 'src'), MODS):
    if _p not in sys.path:
        sys.path.append(_p)

from PyQt5.QtCore import QPoint, QRect  # noqa: E402
import floor_manager as FM  # noqa: E402
import main as MAIN  # noqa: E402
from main import RalseiPet  # noqa: E402

RESULTS = []
PET_W, PET_H = 136, 71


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
FM_SRC = _read(FM_PY)
NFJ = _func_code(SRC, '_nearest_floor_jump').replace(' ', '')


def mk_window(hwnd, x, y, w, h, z):
    return {'hwnd': hwnd, 'title': 'w', 'class_name': 'C',
            'rect': QRect(x, y, w, h), 'z_order': z}


def fm_with(windows):
    fm = FM.FloorManager(parent=None)
    fm.underlying_windows = list(windows)
    fm.desktop_floor['rect'] = QRect(0, 0, 1920, 1080)
    fm._generate_floors()
    return fm


class JumpStub(object):
    """只装 `_nearest_floor_jump` → `_floor_entry_plan` → `_visible_landing` 用到的。"""

    def __init__(self, x, y, w=PET_W, h=PET_H):
        self._x, self._y, self._w, self._h = int(x), int(y), int(w), int(h)
        self._floor_identity_key = RalseiPet._floor_identity_key

    def width(self):
        return self._w

    def height(self):
        return self._h

    def _visible_landing(self, fm, floor, pos):
        return RalseiPet._visible_landing(self, fm, floor, pos)

    def _floor_entry_plan(self, fm, floor, ralsei_rect, cur_floor=None):
        return RalseiPet._floor_entry_plan(self, fm, floor, ralsei_rect, cur_floor)

    def _nearest_floor_jump(self, fm, cur_floor, ralsei_rect):
        return RalseiPet._nearest_floor_jump(self, fm, cur_floor, ralsei_rect)


def _plan_at(fm, cur_floor, x, y):
    p = JumpStub(x, y)
    return p._nearest_floor_jump(fm, cur_floor, QRect(x, y, PET_W, PET_H))


def t_fm():
    print('\n[A] `FloorManager.adjacent_upper_floor`')
    check('A1 FloorManager 上有 adjacent_upper_floor',
          callable(getattr(FM.FloorManager, 'adjacent_upper_floor', None)), None)
    fm = fm_with([mk_window(11, 0, 0, 1000, 200, 0),      # 最前 → 最高（ph 10）
                  mk_window(12, 0, 300, 1000, 200, 1),    # 中（ph 5）
                  mk_window(13, 0, 600, 1000, 200, 2)])   # 最后 → 最低窗口（ph 3?）
    f11 = fm.get_floor_by_window(11)
    f12 = fm.get_floor_by_window(12)
    f13 = fm.get_floor_by_window(13)
    desk = fm.desktop_floor
    check('A2 前置：三层 + 桌面按 platform_height 降序',
          f11['platform_height'] > f12['platform_height'] > f13['platform_height'] > 0,
          (f11['platform_height'], f12['platform_height'], f13['platform_height']))
    check('A3 桌面的上一层 = 最低的那块窗口（相邻），不是最高的那块',
          fm.adjacent_upper_floor(desk) is f13, (fm.adjacent_upper_floor(desk) or {}).get('window_hwnd'))
    check('A4 逐层向上：f13 → f12 → f11',
          fm.adjacent_upper_floor(f13) is f12 and fm.adjacent_upper_floor(f12) is f11, None)
    check('A5 负控制：已是最顶层（f11）⇒ None', fm.adjacent_upper_floor(f11) is None,
          fm.adjacent_upper_floor(f11))
    _stale = {'type': 'window', 'window_hwnd': 99999, 'platform_height': 99,
              'rect': QRect(0, 0, 10, 10)}
    try:
        got = fm.adjacent_upper_floor(_stale)
        ok_stale = got is None
    except Exception as e:                            # noqa: BLE001
        ok_stale = False
        got = e
    check('A6 负控制：stale（已关窗口的旧楼层 dict，比所有活楼层都高）⇒ None，不炸',
          ok_stale, got)


def t_jump():
    print('\n[B] `_nearest_floor_jump`：上一层从四条边都能进、且只认相邻那一层')
    # 单窗口：桌面(0) 之上只有 901（相邻上一层）
    fm = fm_with([mk_window(901, 400, 300, 600, 400, 0)])
    f901 = fm.get_floor_by_window(901)
    desk = fm.desktop_floor

    # B1 站在窗口**左侧** 30px（纵向在窗口内）
    x_left = 400 - PET_W - 30
    plan = _plan_at(fm, desk, x_left, 400)
    check('B1 站在上一层窗口左侧 30px ⇒ 能跳上去（改前：没有候选、跳不了）',
          plan is not None and plan[0] is f901, plan)
    check('B2 从左边进：edge == "left"，落点在窗口可见区域内且靠左缘',
          plan is not None and plan[1] == 'left'
          and fm.floor_visible_contains(f901, plan[2])
          and abs(plan[2].x() - (400 + 10)) <= 1,
          None if plan is None else (plan[1], plan[2].x(), plan[2].y()))

    # B3 站在窗口**右侧** 30px
    x_right = 1000 + 30
    plan_r = _plan_at(fm, desk, x_right, 400)
    check('B3 站在上一层窗口右侧 30px ⇒ 能跳上去（edge == "right"）',
          plan_r is not None and plan_r[0] is f901 and plan_r[1] == 'right', plan_r)

    # B4 负控制：离窗口左缘 200px（> NEAR 60）⇒ 不跳
    plan_far = _plan_at(fm, desk, 400 - PET_W - 200, 400)
    check('B4 负控制：离左缘 200px（超出贴边 60px）⇒ 不跳', plan_far is None, plan_far)

    # B5 正下方（原行为）仍能跳：不破坏 round14 / check234 的口径
    plan_below = _plan_at(fm, desk, 500, 700 + 10)
    check('B5 从正下方（原行为）仍能跳上去（edge == "top"）',
          plan_below is not None and plan_below[0] is f901 and plan_below[1] == 'top',
          plan_below)

    # B6 负控制（穿墙）：中间隔着一层的更高窗口，贴在它旁边也不许跳
    fm2 = fm_with([mk_window(911, 400, 300, 600, 400, 0),     # 最前 → 最高（ph 10）
                   mk_window(912, 100, 100, 150, 150, 1)])    # 低一层（ph 5），在远处
    f911 = fm2.get_floor_by_window(911)
    f912 = fm2.get_floor_by_window(912)
    desk2 = fm2.desktop_floor
    plan_wall = _plan_at(fm2, desk2, 400 - PET_W - 30, 400)
    check('B6 负控制：上一层是 912，贴在更高层 911 左边 ⇒ 侧边入口只认相邻那一层（不跳 911）',
          plan_wall is None or plan_wall[0] is not f911,
          None if plan_wall is None else plan_wall[0].get('window_hwnd'))
    check('B7 同一场景：相邻的上一层 912 本身仍可跳（不是一刀切禁掉向上跳）',
          fm2.adjacent_upper_floor(desk2) is f912, None)

    # B8 负控制：老 FakeFloorManager 桩没有 adjacent_upper_floor ⇒ 不炸，原路仍能跳
    class _OldFM(object):
        def __init__(self, real):
            self._r = real

        def __getattr__(self, name):
            if name == 'adjacent_upper_floor':
                raise AttributeError(name)
            return getattr(self._r, name)

    old_fm = _OldFM(fm)
    plan_old = _plan_at(old_fm, desk, 500, 700 + 10)
    check('B8 负控制：桩没有 adjacent_upper_floor ⇒ 不炸、从正下方仍能跳',
          plan_old is not None and plan_old[0] is f901, plan_old)

    # B9 正控制（round14 B2b 口径不变）：从正下方跳「最高的那块可见楼板」
    fm3 = fm_with([mk_window(102, 500, 300, 400, 200, 0),
                   mk_window(103, 300, 100, 600, 400, 1)])
    f102 = fm3.get_floor_by_window(102)
    plan_hi = _plan_at(fm3, fm3.desktop_floor, 505, 505)
    check('B9 从正下方（505,505）⇒ 跳最高的可见楼板 102（不是被它压着的 103）',
          plan_hi is not None and plan_hi[0] is f102,
          None if plan_hi is None else plan_hi[0].get('window_hwnd'))


def t_source():
    print('\n[C] 源码级（剥注释）')
    check('C1 `_nearest_floor_jump` 里出现 `adjacent_upper_floor`',
          'adjacent_upper_floor' in NFJ, None)
    check('C2 负控制：**不**过滤 get_jump_destinations 原有的向上候选（round14 B2b：从正下方跳最高的可见楼板）',
          'fh>cur_h' not in NFJ and 'candidates=[f,f' not in NFJ
          and 'forf,_posincands' in NFJ, None)
    check('C3 用 getattr 取 adjacent_upper_floor（老桩没有也不炸）',
          "getattr(fm,'adjacent_upper_floor',None)" in NFJ, None)
    check('C4 floor_manager 里定义了 adjacent_upper_floor',
          'def adjacent_upper_floor(' in FM_SRC, None)

    # C5 负控制：`get_jump_destinations` 的横向过滤没动（round13 C7b 仍锁）
    fm = fm_with([mk_window(2001, 600, 100, 300, 300, 0),
                  mk_window(2002, 0, 0, 1000, 800, 1)])
    a_floor = fm.get_floor_by_window(2002)
    _off = fm.get_jump_destinations(a_floor, QPoint(300, 500))
    check('C5 负控制：get_jump_destinations 横向过滤未动（x=300 不产生 2001 候选）',
          not any(f.get('window_hwnd') == 2001 for f, _p in _off),
          [f.get('window_hwnd') for f, _p in _off])


def t_selfcheck():
    print('\n[D] 自检')
    raw = open(MAIN_PY, 'rb').read()
    check('D1 main.py 无 BOM', not raw.startswith(b'\xef\xbb\xbf'), None)
    names = [n for _ok, n, _d in RESULTS]
    check('D2 判据名无重复', len(names) == len(set(names)), len(names))
    check('D3 判据条数固定（不随环境变）', len(RESULTS) == 22, len(RESULTS))
    _src = _read(__file__)
    _bad = [x + y for x in ('E', 'D') for y in (':/', ':\\')]
    check('D4 零外部盘（不依赖 E/D 盘绝对路径）',
          not any(b in _src for b in _bad), None)


def main():
    t_fm()
    t_jump()
    t_source()
    t_selfcheck()
    total = len(RESULTS)
    passed = sum(1 for ok, _n, _d in RESULTS if ok)
    print('-' * 68)
    print('第241轮 向上跳上一层：%d/%d PASS, %d FAIL' % (passed, total, total - passed))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
