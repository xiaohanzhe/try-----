# -*- coding: utf-8 -*-
r"""check242 —— `walk_induced` 不再把「新窗口盖在正在走路的宠物头上」当成「自己走上去」（第242轮）。

楼诊断 · 中「`walk_induced` 用 `is_floor_valid` 误判」。

`walk_induced = new_h != old_h and is_moving and is_floor_valid(old_floor)`：
`is_floor_valid(old_floor)` 只回答「旧楼板的窗口还在不在」，区分不了：
  · 宠物自己走进新楼层的可见区域（主动 → 走跳/攀爬衔接）；
  · 用户新开 / 拖来一扇更高的窗口盖在正在走路的宠物头上（被动 → 建楼要求 ⑪「直接站新板」）。
两种情形旧窗口都还活着 ⇒ 都被判成"自己走上去的"：被闸门劫持去起跳；够不着时甚至
`return` 保持旧楼层（宠物一直挂在已经被盖住的旧楼板上）。

本轮：判据补一条 —— **上一拍宠物的脚底是否已经在"新楼层"的可见区域里**（在 ⇒ 盖上来
的、被动）；没有上一拍位置（刚启动 / 轻宿主桩）⇒ 退回旧判据，行为与改前一致。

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
CWM = _func_code(SRC, 'check_window_movement').replace(' ', '')


def _floor(hwnd, x, y, w, h, ph):
    return {'type': 'window', 'window_hwnd': hwnd, 'rect': QRect(x, y, w, h),
            'platform_height': ph, 'z_order': 1,
            'visible_rects': [(x, y, x + w, y + h)], 'window': {'hwnd': hwnd}}


class FakeFM(object):
    def __init__(self, floors):
        self.floors = list(floors)
        self.desktop_floor = {'type': 'desktop', 'platform_height': 0,
                              'rect': QRect(-5000, -5000, 20000, 20000)}

    def update_floors(self):
        pass

    def _all(self):
        return sorted(self.floors + [self.desktop_floor],
                      key=lambda f: f['platform_height'], reverse=True)

    def get_current_floor(self, pos):
        for f in self._all():
            if f['rect'].contains(pos):
                return f
        return self.desktop_floor

    def floor_visible_contains(self, floor, pos):
        if floor is None:
            return False
        for (l, t, r, b) in (floor.get('visible_rects') or []):
            if l <= pos.x() < r and t <= pos.y() < b:
                return True
        return False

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
    def __init__(self, fm, x, y, cur_floor, moving=True):
        self.floor_manager = fm
        self._x, self._y = int(x), int(y)
        self._w, self._h = PET_W, PET_H
        self._spell_stage = None
        self.game_state = {'is_playing': False}
        self.is_falling = False
        self.is_gravity_falling = False
        self.is_jumping = False
        self._is_being_dragged = False
        self.is_moving = moving
        self.current_floor = cur_floor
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


def _cwm(p):
    RalseiPet.check_window_movement(p)
    return p.calls


def t_behavior():
    print('\n[A] 行为级（真 check_window_movement）')

    # A1 被动：宠物在 W 上走路，更高的 H 盖上来（上一拍位置也在 H 里）⇒ 直接站新板，不起跳
    W = _floor(601, 300, 200, 600, 400, 5)
    H = _floor(602, 300, 200, 600, 400, 10)
    fm = FakeFM([H, W])
    p = PetStub(fm, 500, 300, cur_floor=W, moving=True)
    p._cwm_prev_pos = QPoint(500, 300)
    calls = _cwm(p)
    check('A1 新窗口盖在正在走路的宠物头上（被动）⇒ 直接站新板 H，不起跳',
          p.current_floor is H and calls == [], (p.current_floor.get('window_hwnd'), calls))

    # A2 主动（负控制）：宠物从 W 上 H 之外的位置走进 H 的可见区域 ⇒ 走攀爬衔接
    H2 = _floor(612, 300, 200, 300, 400, 10)
    W2 = _floor(611, 300, 200, 600, 400, 5)
    fm2 = FakeFM([H2, W2])
    p2 = PetStub(fm2, 400, 300, cur_floor=W2, moving=True)
    p2._cwm_prev_pos = QPoint(650, 300)          # 上一拍在 H2 之外
    calls2 = _cwm(p2)
    check('A2 负控制（主动）：上一拍在 H 外、这一拍走进 H ⇒ 仍走 _start_climb_transition',
          ('climb', 612) in calls2, calls2)

    # A3 没有上一拍位置（首次 / 轻宿主桩）⇒ 退回旧判据：走攀爬衔接（行为与改前一致）
    p3 = PetStub(fm2, 400, 300, cur_floor=W2, moving=True)
    calls3 = _cwm(p3)
    check('A3 负控制：没有上一拍位置 ⇒ 退回旧判据（仍走 _start_climb_transition）',
          ('climb', 612) in calls3, calls3)

    # A4 走路时用户关掉脚下的窗口 ⇒ 仍是 floor_removed（本轮不动这一条）
    fm4 = FakeFM([_floor(621, 300, 200, 600, 400, 5)])
    W4 = fm4.floors[0]
    p4 = PetStub(fm4, 500, 300, cur_floor=W4, moving=True)
    p4._cwm_prev_pos = QPoint(500, 300)
    fm4.floors = []
    calls4 = _cwm(p4)
    check('A4 负控制：走路时脚下窗口被关掉 ⇒ start_falling(reason=floor_removed)',
          ('start_falling', 'floor_removed') in calls4, calls4)

    # A5 被动（盖上来）时不会坠落
    p5 = PetStub(FakeFM([H, W]), 500, 300, cur_floor=W, moving=True)
    p5._cwm_prev_pos = QPoint(500, 300)
    calls5 = _cwm(p5)
    check('A5 被动盖上来时既不摔也不跳（calls 为空）', calls5 == [], calls5)

    # A6 每拍把当前位置记进 _cwm_prev_pos（供下一拍判断）
    p6 = PetStub(FakeFM([H, W]), 520, 330, cur_floor=W, moving=True)
    p6._cwm_prev_pos = QPoint(500, 300)
    _cwm(p6)
    check('A6 check 之后 `_cwm_prev_pos` 记成这一拍的 pos(520,330)',
          getattr(p6, '_cwm_prev_pos', None) == QPoint(520, 330),
          getattr(p6, '_cwm_prev_pos', None))

    # A7 站在桌面走路时，新窗口 H 盖上来 ⇒ 直接站新板（不起跳）
    fm7 = FakeFM([_floor(631, 300, 200, 600, 400, 5)])
    p7 = PetStub(fm7, 500, 300, cur_floor=fm7.desktop_floor, moving=True)
    p7._cwm_prev_pos = QPoint(500, 300)
    calls7 = _cwm(p7)
    check('A7 站在桌面走路时新窗口盖上来 ⇒ 直接站新板 631，不起跳',
          p7.current_floor.get('window_hwnd') == 631 and calls7 == [],
          (p7.current_floor.get('window_hwnd'), calls7))


def t_source():
    print('\n[B] 源码级（剥注释）')
    check('B1 check_window_movement 里有 `_appeared_over`', '_appeared_over' in CWM, None)
    check('B2 判据用 floor_visible_contains(new_floor, _foot_point(self, _prev_pos))',
          'floor_visible_contains(new_floor,_foot_point(self,_prev_pos))' in CWM, None)
    check('B3 walk_induced 里带 `and not _appeared_over`',
          'and(not_appeared_over)' in CWM, None)
    check('B4 每拍记录 `self._cwm_prev_pos = QPoint(current_pos)`',
          'self._cwm_prev_pos=QPoint(current_pos)' in CWM, None)


def t_selfcheck():
    print('\n[C] 自检')
    raw = open(MAIN_PY, 'rb').read()
    check('C1 main.py 无 BOM', not raw.startswith(b'\xef\xbb\xbf'), None)
    names = [n for _ok, n, _d in RESULTS]
    check('C2 判据名无重复', len(names) == len(set(names)), len(names))
    check('C3 判据条数固定（不随环境变）', len(RESULTS) == 13, len(RESULTS))
    _src = _read(__file__)
    _bad = [x + y for x in ('E', 'D') for y in (':/', ':\\')]
    check('C4 零外部盘（不依赖 E/D 盘绝对路径）',
          not any(b in _src for b in _bad), None)


def main():
    t_behavior()
    t_source()
    t_selfcheck()
    total = len(RESULTS)
    passed = sum(1 for ok, _n, _d in RESULTS if ok)
    print('-' * 68)
    print('第242轮 盖上来不算走路：%d/%d PASS, %d FAIL' % (passed, total, total - passed))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
