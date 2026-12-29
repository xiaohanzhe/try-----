# -*- coding: utf-8 -*-
r"""check236 —— `handle_jump` 穿透检查只认「中间层 + 可见区域」（第236轮）。

楼诊断 · 中「`handle_jump` 穿透检查用整块 rect 且不限层间」：

  `handle_jump` 的飞行段原来对**所有**别的窗口做
      `floor['rect'].intersects(current_rect)` → 判"穿透" → `start_falling()`
  —— 既**不限层间**（比目标还高 / 比起跳还低的楼层也查），又用**整块 rect**
  （不是可见区域）。宠物窗口是 136x71，飞行途中只要蹭到任何一扇别的窗口
  （哪怕那扇在身后 / 在更下一层），就被判"穿透"当场摔下去 ⇒ 用户视角 = "跳一半自己掉下来"。

本轮改成：
  ① 只认**夹在起跳层与目标层之间**的楼层（`_h_lo < _fh < _h_hi`，2.5D 的层高模型）；
  ② 只认它的**可见区域**（`visible_rects`；被别的窗口盖住的那部分不是能站的楼板）。

★ 零网络、零外部盘、零 Qt 构造。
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

from PyQt5.QtCore import QPoint, QRect  # noqa: E402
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
HJ = _func_code(SRC, 'handle_jump')


def mk_floor(hwnd, x, y, w, h, ph, vis=None):
    return {'type': 'window', 'window_hwnd': hwnd, 'platform_height': ph,
            'rect': QRect(x, y, w, h),
            'visible_rects': [QRect(*v) for v in (vis if vis is not None else [(x, y, w, h)])]}


class JumpPet(object):
    """够 `handle_jump` 跑完一段飞行的最小状态机（`get_all_floors` 给合成楼层）。"""

    def __init__(self, cur_floor, tgt_floor, floors, start=(500, 900), target=(500, 900),
                 vx0=0.0, T=1.0):
        self.jump_duration = T
        self.gravity = 500.0
        self.jump_start_time = 0.0
        self.jump_start_pos = QPoint(int(start[0]), int(start[1]))
        self.jump_target_pos = QPoint(int(target[0]), int(target[1]))
        self._jump_vx0 = vx0
        self._jump_vy0 = ((target[1] - start[1]) - 0.5 * 500.0 * T * T) / T
        self._jump_dur0 = T
        self.is_jumping = True
        self._jump_anim_override = None
        self._hop_mode = False
        self.spatial_pos = {'x': start[0], 'y': start[1], 'z': 0}
        self.jump_start_spatial = dict(self.spatial_pos)
        self.jump_target_z = 0
        self.jump_z_diff = 0
        self.current_floor = cur_floor
        self.jump_target_floor = tgt_floor
        self.current_platform_z = 0
        self.current_window = None
        self.window_level = 0
        self.last_window_rect = None
        self._x, self._y = int(start[0]), int(start[1])
        self.fell = 0
        self._floors = list(floors)

        outer = self

        class _FM(object):
            def get_all_floors(self):
                return list(outer._floors)

            def floor_visible_contains(self, floor, pt):
                return True

        self.floor_manager = _FM()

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
        pass

    def play_animation_once(self, *a, **k):
        pass

    def _apply_pet_z_order(self):
        pass

    def _clamp_pos_to_desktop(self, x, y):
        return x, y

    _floor_identity_key = staticmethod(RalseiPet._floor_identity_key)

    def _sync_window_cache_from_floor(self, f):
        self.current_window = None

    def start_falling(self, *a, **k):
        self.fell += 1


def _fly(pet, t=0.3):
    """飞一段（progress = 0.3 < 1 ⇒ 只走穿透判定那一段，不落到地）。"""
    RalseiPet.handle_jump(pet, t, t)


DESKTOP = {'type': 'desktop', 'platform_height': 0, 'rect': QRect(0, 0, 1920, 1080),
           'visible_rects': [QRect(0, 0, 1920, 1080)]}
W5 = mk_floor(900, 400, 300, 600, 400, 5)          # 目标：5 层
W10 = mk_floor(901, 400, 300, 600, 400, 10)        # 目标：10 层
# 飞行中宠物矩形会落在 (500, 847) 附近（x=500+0.3*vx0，y≈847）→ 取 450..650 x 800..950
HIT_RECT = (450, 800, 200, 160)


def t_source():
    print('\n[A] 源码级（剥注释）')
    check('A0 handle_jump 能取到（剥注释源码非空）', bool(HJ), len(HJ))
    check('A1 层间判定 `_h_lo < _fh < _h_hi` 在 handle_jump 里',
          '_h_lo<_fh<_h_hi' in HJ.replace(' ', ''), None)
    check('A2 层高区间取自 current_floor / jump_target_floor 的 platform_height',
          'platform_height' in HJ and '_h_lo' in HJ and '_h_hi' in HJ, None)
    check('A3 相交判定改用可见区域（visible_rects）',
          'visible_rects' in HJ, None)
    check('A4 负控制：不再对整块 rect 直接 `floor[\'rect\'].intersects(current_rect)` 判穿透',
          "floor['rect'].intersects(current_rect)" not in HJ, None)
    check('A5 桌面层排除仍在（第97轮 A2 的不变量）',
          "floor.get('type')=='desktop'" in HJ.replace(' ', ''), None)
    check('A6 穿透仍走 start_falling() 并 return（不静默）',
          'self.start_falling()' in HJ and 'return' in HJ, None)


def t_behavior():
    print('\n[B] 行为级（真 handle_jump 飞 0.3s）')
    # B1：起跳层桌面(0) → 目标 5 层；飞行中蹭到另一扇 **5 层** 窗口的整块 rect
    v5 = mk_floor(950, *HIT_RECT, 5)
    p = JumpPet(DESKTOP, W5, [W5, v5])
    _fly(p)
    check('B1 同层窗口（5 层）蹭到不算穿透（5 不在 (0, 5) 之间）',
          p.fell == 0 and p.is_jumping is True, (p.fell, p.is_jumping))
    # B1b 鉴别力：这扇窗口的**整块 rect 确实**与飞行中的宠物矩形相交
    #     （旧写法 `floor['rect'].intersects(current_rect)` 在这里必然判穿透）
    _p0 = JumpPet(DESKTOP, W5, [W5, v5])
    _x = int(500 + 0.0 * 0.3)
    _y = int(900 + _p0._jump_vy0 * 0.3 + 0.5 * 500.0 * 0.09)
    _probe = QRect(_x, _y, 136, 71)
    check('B1b 鉴别力：v5 的整块 rect 与飞行中的宠物矩形**确实相交**（旧写法必判穿透）',
          v5['rect'].intersects(_probe) is True, (_probe, v5['rect']))

    # B2：桌面(0) → 10 层；中间层 5 层窗口的可见区域与飞行矩形相交 ⇒ 判穿透
    v5b = mk_floor(951, *HIT_RECT, 5)
    p2 = JumpPet(DESKTOP, W10, [W10, v5b])
    _fly(p2)
    check('B2 中间层（5 层）可见区域相交 ⇒ 判穿透（start_falling 被调、is_jumping=False）',
          p2.fell == 1 and p2.is_jumping is False, (p2.fell, p2.is_jumping))

    # B3：中间层但**不可见**（可见区域在别处）⇒ 不算穿透
    v5c = mk_floor(952, *HIT_RECT, 5, vis=[(1500, 100, 200, 200)])
    p3 = JumpPet(DESKTOP, W10, [W10, v5c])
    _fly(p3)
    check('B3 负控制：中间层 5 层窗口的**可见区域**不相交（整块 rect 相交）⇒ 不判穿透',
          p3.fell == 0 and p3.is_jumping is True, (p3.fell, p3.is_jumping))

    # B4：中间层但在路径之外（整块 rect 也不相交）⇒ 不判穿透
    v5d = mk_floor(953, 1500, 100, 200, 200, 5)
    p4 = JumpPet(DESKTOP, W10, [W10, v5d])
    _fly(p4)
    check('B4 负控制：中间层窗口离路径很远 ⇒ 不判穿透',
          p4.fell == 0 and p4.is_jumping is True, (p4.fell, p4.is_jumping))

    # B5：向下跳（10 层 → 桌面）时中间层 5 层仍算（区间反向后同样成立）
    p5 = JumpPet(W10, DESKTOP, [W10, v5b])
    _fly(p5)
    check('B5 向下跳（10 → 0）：中间层 5 层仍判穿透（区间反向后同一判据）',
          p5.fell == 1 and p5.is_jumping is False, (p5.fell, p5.is_jumping))

    # B6：_hop_mode（原地小跳）仍旧整段跳过
    p6 = JumpPet(DESKTOP, W10, [W10, v5b])
    p6._hop_mode = True
    _fly(p6)
    check('B6 _hop_mode 原地小跳仍跳过穿透判定（第164轮不变量）',
          p6.fell == 0 and p6.is_jumping is True, (p6.fell, p6.is_jumping))


def t_selfcheck():
    print('\n[C] 自检')
    raw = open(MAIN_PY, 'rb').read()
    check('C1 main.py 无 BOM', not raw.startswith(b'\xef\xbb\xbf'), None)
    names = [n for _ok, n, _d in RESULTS]
    check('C2 判据名无重复', len(names) == len(set(names)), len(names))
    check('C3 判据条数固定（不随环境变）', len(RESULTS) == 16, len(RESULTS))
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
    print('第236轮 穿透判定收窄：%d/%d PASS, %d FAIL' % (passed, total, total - passed))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
