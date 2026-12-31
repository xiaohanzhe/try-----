# -*- coding: utf-8 -*-
r"""check240 —— 楼层归属改用**脚底**（底边中点），不再用左上角 `self.pos()`（第240轮）。

用户口径（2026-12-31）：「然后用脚底是对的，先做这两个」。

楼诊断 · 中「楼层归属用左上角 `self.pos()` 而非脚底」：
  `check_window_movement` 里 `get_current_floor(self.pos())` 问的是**左上角（头顶）**：
    · 站在窗口上沿附近：头顶探出窗口上沿 ⇒ 判成"不在窗口上" ⇒ 凭空掉下去；
    · 站在窗口下沿内侧：头顶还在窗口里、脚已经出了窗口 ⇒ 明明悬空还算站着。
  脚底（底边中点、最后一行像素 = `(x + w//2, y + h - 1)`）才是"站在哪块楼板上"的代表点
  （与 `_apply_pet_z_order` 的 `foot_y = pos().y() + height()` 同一口径；`-1` 是为了
  对齐 `QRect.contains` 的闭区间语义）。

本轮：
  ① 新增模块级 `_foot_point(pet, pos=None)`；
  ② `check_window_movement` 的两处 `get_current_floor(current_pos)` 改走脚底。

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

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
for _p in (os.path.join(PET, 'src'), MODS):
    if _p not in sys.path:
        sys.path.append(_p)

from PyQt5.QtCore import QPoint, QRect  # noqa: E402
import main as MAIN  # noqa: E402
from main import RalseiPet  # noqa: E402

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
CWM = _func_code(SRC, 'check_window_movement').replace(' ', '')
PET_W, PET_H = 136, 71


def _win_floor(hwnd, x, y, w, h, ph=5):
    return {'type': 'window', 'window_hwnd': hwnd,
            'rect': QRect(x, y, w, h), 'platform_height': ph,
            'z_order': 1, 'visible_rects': [(x, y, x + w, y + h)],
            'window': {'hwnd': hwnd}}


class FakeFM(object):
    def __init__(self, floors):
        self.floors = list(floors)
        self.desktop_floor = {'type': 'desktop', 'platform_height': 0,
                              'rect': QRect(-5000, -5000, 20000, 20000)}
        self.asked = []

    def update_floors(self):
        pass

    def _all(self):
        return sorted(self.floors + [self.desktop_floor],
                      key=lambda f: f['platform_height'], reverse=True)

    def get_current_floor(self, pos):
        self.asked.append((pos.x(), pos.y()))
        for f in self._all():
            if f['rect'].contains(pos):
                return f
        return self.desktop_floor

    def get_floor_by_window(self, hwnd):
        for f in self.floors:
            if f.get('window_hwnd') == hwnd:
                return f
        return None

    def is_floor_valid(self, floor):
        if (floor or {}).get('type') == 'desktop':
            return True
        hwnd = (floor or {}).get('window_hwnd')
        return any(f.get('window_hwnd') == hwnd for f in self.floors)


class PetStub(object):
    def __init__(self, fm, x, y):
        self.floor_manager = fm
        self._x, self._y = int(x), int(y)
        self._w, self._h = PET_W, PET_H
        self._spell_stage = None
        self.game_state = {'is_playing': False}
        self.is_falling = False
        self.is_gravity_falling = False
        self.is_jumping = False
        self._is_being_dragged = False
        self.is_moving = False
        self.current_floor = fm.get_current_floor(QPoint(x, y))
        self.current_window = None
        self.current_platform_z = 0
        self.spatial_pos = {'x': x, 'y': y, 'z': 0}
        self.calls = []
        self._floor_identity_key = RalseiPet._floor_identity_key
        self._floor_rect_changed = RalseiPet._floor_rect_changed
        self._follow_floor_move = lambda old, moved: RalseiPet._follow_floor_move(self, old, moved)

    def pos(self):
        return QPoint(self._x, self._y)

    def width(self):
        return self._w

    def height(self):
        return self._h

    def move(self, x, y):
        self._x, self._y = int(x), int(y)

    def _start_climb_transition(self, old_floor, new_floor):
        self.calls.append(('climb', (new_floor or {}).get('window_hwnd')))
        return False

    def start_falling(self, *a, **k):
        self.calls.append(('start_falling', k.get('reason')))
        self.is_gravity_falling = True

    def start_fall(self, reason='window_move'):
        self.calls.append(('start_fall', reason))
        self.is_falling = True

    def _sync_window_cache_from_floor(self, floor):
        self.current_window = None


def _cwm(pet):
    RalseiPet.check_window_movement(pet)
    return pet.calls


def t_helper():
    print('\n[A] `_foot_point`（模块级纯函数）')
    fp = getattr(MAIN, '_foot_point', None)
    check('A1 `_foot_point` 在模块级（轻宿主桩不需要转发方法）', callable(fp), fp)

    class _P(object):
        def pos(self):
            return QPoint(500, 500)

        def width(self):
            return PET_W

        def height(self):
            return PET_H

    got = fp(_P())
    check('A2 脚底 = (x + w//2, y + h - 1)：pos(500,500) 136x71 → (568, 570)',
          got == QPoint(568, 570), (got.x(), got.y()))

    class _NoWH(object):
        def pos(self):
            return QPoint(10, 20)

    got2 = fp(_NoWH())
    check('A3 负控制：桩缺 width/height ⇒ 回退成 pos 本身（不抛）',
          got2 == QPoint(10, 20), (got2.x(), got2.y()))


def t_behavior():
    print('\n[B] 行为级（真 check_window_movement）')
    # 窗口 rect 覆盖 y ∈ [200, 599]（h=400）
    fm = FakeFM([_win_floor(701, 300, 200, 600, 400)])
    f701 = fm.floors[0]

    # B1 头顶探出窗口上沿（左上角 y=150 在窗口外），脚底 y=220 在窗口内 ⇒ 仍站在这块窗口上
    p = PetStub(fm, 400, 150)
    p.current_floor = f701
    calls = _cwm(p)
    check('B1 头顶探出窗口上沿（脚底在窗口内）⇒ 归属仍是这块窗口、不掉',
          calls == [] and p.current_floor is f701, (calls, p.current_floor.get('window_hwnd')))
    check('B2 问 get_current_floor 的点是脚底 (468, 220)（不是左上角 (400,150)）',
          fm.asked and fm.asked[-1] == (400 + PET_W // 2, 150 + PET_H - 1), fm.asked)

    # B3 负控制：脚底已经出了窗口下沿（脚底 y=600 > 599），左上角 y=530 还在窗口里
    #    ⇒ 改前会被判成"还站在窗口上"（悬空不摔）；现在归属 = 桌面 ⇒ 自己走出边缘 → 坠落
    fm2 = FakeFM([_win_floor(702, 300, 200, 600, 400)])
    f702 = fm2.floors[0]
    p2 = PetStub(fm2, 400, 530)
    p2.current_floor = f702
    calls2 = _cwm(p2)
    check('B3 脚底出了窗口下沿（头顶还在窗口里）⇒ 判成走出楼板、开始坠落',
          any(c[0] == 'start_falling' for c in calls2), calls2)
    check('B4 同场景下 get_current_floor 被问的点是脚底 (468, 600)',
          fm2.asked and fm2.asked[-1] == (400 + PET_W // 2, 530 + PET_H - 1), fm2.asked)

    # B5 脚底正好落在窗口最后一行像素（y + h - 1 == rect.bottom() == 599）⇒ 仍在窗口上
    fm3 = FakeFM([_win_floor(703, 300, 200, 600, 400)])
    f703 = fm3.floors[0]
    p3 = PetStub(fm3, 400, 529)        # 脚底 y = 529 + 70 = 599
    p3.current_floor = f703
    calls3 = _cwm(p3)
    check('B5 脚底 == 窗口最后一行像素（闭区间）⇒ 仍在窗口上、不掉',
          calls3 == [] and p3.current_floor is f703, calls3)

    # B6 站在桌面、脚底走进窗口左缘内（左上角还在窗口外）⇒ 归属变窗口（不再是"头顶进门才算"）
    fm4 = FakeFM([_win_floor(704, 300, 200, 600, 400)])
    f704 = fm4.floors[0]
    p4 = PetStub(fm4, 180, 300)        # 脚底 (248, 370) 在窗口外（x < 300）
    p4.current_floor = fm4.desktop_floor
    _cwm(p4)
    still_desk = p4.current_floor is fm4.desktop_floor
    p4._x = 260                        # 脚底 x = 328 → 进窗口；左上角 x=260 仍在窗口外
    p4.current_floor = fm4.desktop_floor
    p4.calls = []
    _cwm(p4)
    check('B6 脚底迈进窗口左缘（头顶还在窗外）⇒ 归属变成那块窗口（会走衔接/跳，不是静默不动）',
          still_desk and p4.current_floor is f704, p4.current_floor.get('window_hwnd'))


def t_source():
    print('\n[C] 源码级（剥注释）')
    check('C1 check_window_movement 两处 get_current_floor 都包了 `_foot_point(self, current_pos)`',
          CWM.count('get_current_floor(_foot_point(self,current_pos))') == 2,
          CWM.count('get_current_floor(_foot_point(self,current_pos))'))
    check('C2 负控制：不再有裸的 `get_current_floor(current_pos)`',
          'get_current_floor(current_pos)' not in CWM, None)


def t_selfcheck():
    print('\n[D] 自检')
    raw = open(MAIN_PY, 'rb').read()
    check('D1 main.py 无 BOM', not raw.startswith(b'\xef\xbb\xbf'), None)
    names = [n for _ok, n, _d in RESULTS]
    check('D2 判据名无重复', len(names) == len(set(names)), len(names))
    check('D3 判据条数固定（不随环境变）', len(RESULTS) == 13, len(RESULTS))
    _src = _read(__file__)
    _bad = [x + y for x in ('E', 'D') for y in (':/', ':\\')]
    check('D4 零外部盘（不依赖 E/D 盘绝对路径）',
          not any(b in _src for b in _bad), None)


def main():
    t_helper()
    t_behavior()
    t_source()
    t_selfcheck()
    total = len(RESULTS)
    passed = sum(1 for ok, _n, _d in RESULTS if ok)
    print('-' * 68)
    print('第240轮 脚底归属：%d/%d PASS, %d FAIL' % (passed, total, total - passed))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
