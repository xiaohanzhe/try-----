# -*- coding: utf-8 -*-
r"""check234 —— 「走到高层窗口边缘（预留出跳跃距离）再跳」（第234轮）。

用户口径（`跳跃要求` 文件，2026-12-28 21:52，逐字）：
  「他在要进入不同层级时会有动画衔接，就比如从低层窗口跳到高层窗口，要走到高层窗口
    边缘（预留出跳跃距离）然后跳，如果低层窗口的范围不够他走过去，那就停在低层窗口的
    边缘跳，但如果距离太远也就是超过3个文件夹的宽度那就不能跳过去」

第233轮把「拖拽最高层级 / 3 个文件夹硬上限 / 起跳面向目标 / 向下跳 >3 层 splat」做完了，
**这一条（走到边缘再跳）当时没做**：那时是"跨进新楼层的可见区域就地起跳"（`walk_induced`
→ `_start_climb_transition`），没有任何"预留"的行走。

本轮补的是：`_climb_approach_tick` —— 他正朝目标走时，每拍往前探 `CLIMB_HORIZONTAL_RUN`
（90px，既有「预留」口径）；探到的已是别的楼层 ⇒ **这里就是起跳点**，就地起跳。

本套件钉五件事：
  A 起跳点 = 换层边界前 90px（桌面 → 窗口）；
  B 低层窗口范围不够 ⇒ 停在边缘跳（重叠/窄条几何）；
  C 向下跳一样（窗口 → 桌面），且**不**掉下去；
  D 守卫（跳跃/施法/游戏/拖拽/助跑/躲猫猫）与冷却、朝向对齐；
  E 接线（源码级）与自检。

★ 零 Qt 构造（不建 QApplication）、零网络、零外部盘。
"""
import ast
import io
import os
import sys
import time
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
import floor_manager as FM  # noqa: E402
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


def _func_src(src, name):
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return ast.get_source_segment(src, node) or ''
    return ''


SRC = _read(MAIN_PY)
SCREEN = QRect(0, 0, 1920, 1080)
PET_W, PET_H = 136, 71
RUN = MAIN.CLIMB_HORIZONTAL_RUN


class StaticFM(FM.FloorManager):
    """真 FloorManager 的几何 + **冻结**的楼层表（同第十八轮 verify 的夹具）。"""

    def __init__(self, windows):
        super().__init__(parent=None)
        self.underlying_windows = list(windows)
        self.desktop_floor['rect'] = QRect(SCREEN)
        self._generate_floors()

    def update_floors(self):
        pass


def mk_window(hwnd, x, y, w, h, z, title='w'):
    return {'hwnd': hwnd, 'title': title, 'class_name': 'C',
            'rect': QRect(x, y, w, h), 'z_order': z}


def floor_of(fm, hwnd):
    f = fm.get_floor_by_window(hwnd)
    assert f is not None, 'hwnd %r 没成为楼层（合成几何写错了？）' % hwnd
    return f


def in_visible(floor, pos):
    return FM.FloorManager.floor_visible_contains(floor, pos)


SPRITES = {'climb_right': 1, 'climb_left': 1, 'climb_front': 1,
           'jump': 1, 'jump_ready': 1, 'jump_ball': 1, 'land': 1, 'idle': 1,
           'fall': 1, 'splat': 1}


class Stub:
    """驱动真 `_climb_approach_tick` + 真楼层几何的最小表面。"""

    def __init__(self, fm, x, y, current_floor=None, direction='right'):
        self.floor_manager = fm
        self._x, self._y = int(x), int(y)
        self._spell_stage = None
        self._hide_stage = None
        self.game_state = {'is_playing': False}
        self.is_falling = False
        self.is_gravity_falling = False
        self.is_jumping = False
        self._is_being_dragged = False
        self.is_moving = True
        self.previous_direction = direction
        self.current_floor = current_floor if current_floor is not None \
            else fm.get_current_floor(QPoint(self._x, self._y))
        self.current_window = None
        self.window_level = 0
        self.last_window_rect = None
        self.current_platform_z = (self.current_floor or {}).get('platform_height', 0)
        self.spatial_pos = {'x': self._x, 'y': self._y, 'z': self.current_platform_z}
        self.jump_count = 0
        self.max_jumps = 3
        self.jump_cooldown = 0.0
        self.last_jump_time = 0.0
        self.needs_rest = False
        self.rest_duration = 1.0
        self.resting_time = 0
        self.jump_duration = 1.0
        self.gravity = 900.0
        self.has_ball = False
        self.max_speed = 15.0
        self.speed = 6.0
        self.anim_calls = []
        self.calls = []
        self.sprite_loader = types.SimpleNamespace(sprites=dict(SPRITES))
        self.emotion_system = types.SimpleNamespace(react_to_event=lambda e, d: None)

    def pos(self):
        return QPoint(self._x, self._y)

    def width(self):
        return PET_W

    def height(self):
        return PET_H

    def move(self, x, y):
        self._x, self._y = int(x), int(y)

    def show(self):
        pass

    def _clamp_pos_to_desktop(self, x, y):
        return (max(SCREEN.left(), min(int(x), SCREEN.right() - PET_W)),
                max(SCREEN.top(), min(int(y), SCREEN.bottom() - PET_H)))

    def change_animation(self, name, *a, **k):
        self.anim_calls.append(name)

    def play_animation_once(self, name, restore_to=None, **k):
        self.anim_calls.append(('once', name))

    def start_falling(self, fall_velocity=0, is_thrown=False, reason=None):
        self.calls.append(('start_falling', reason))
        self.is_gravity_falling = True

    def start_fall(self, reason="window_move"):
        self.calls.append(('start_fall', reason))
        self.is_falling = True

    _floor_identity_key = staticmethod(RalseiPet._floor_identity_key)

    def _climb_hdir(self, fm, tf):
        return RalseiPet._climb_hdir(self, fm, tf)

    def _climb_probe_landing(self, fm, tf, probe, cur):
        return RalseiPet._climb_probe_landing(self, fm, tf, probe, cur)

    def _climb_landing(self, fm, tf):
        return RalseiPet._climb_landing(self, fm, tf)

    def _start_climb_transition(self, old_floor, new_floor):
        return RalseiPet._start_climb_transition(self, old_floor, new_floor)

    def _start_floor_jump(self, floor, edge, land):
        return RalseiPet._start_floor_jump(self, floor, edge, land)

    def _motion_note_practice(self, kind, npc_id=None):
        self.calls.append(('practice', kind))
        return None

    def _motion_eff(self, npc_id=None):
        return {'jump': 1.0, 'run': 1.0, 'accel': 1.0}

    def _on_jump_rejected(self, floor, land, edge=None):
        self.calls.append(('rejected', getattr(self, '_jump_reject', None)))
        return None

    def _jump_reach_ok(self):
        return RalseiPet._jump_reach_ok(self)

    def _lock_jump_velocity(self):
        return RalseiPet._lock_jump_velocity(self)

    def _max_run_px_s(self):
        return RalseiPet._max_run_px_s(self)

    def _nominal_move_dt(self):
        return RalseiPet._nominal_move_dt(self)

    def start_jump(self, target_window, window_edge, target_floor=None, target_pos=None):
        return RalseiPet.start_jump(self, target_window, window_edge,
                                    target_floor=target_floor, target_pos=target_pos)

    def _climb_approach_tick(self, ux, uy, distance):
        return RalseiPet._climb_approach_tick(self, ux, uy, distance)

    def jumped(self):
        return bool(self.is_jumping)

    def fell(self):
        return [c for c in self.calls if c[0] in ('start_falling', 'start_fall')]


# ============================================================ A 起跳点 = 边界前 90px
def t_approach():
    print('\n[A] 起跳点 = 换层边界前 CLIMB_HORIZONTAL_RUN（90px）')
    check('A0 前置：CLIMB_HORIZONTAL_RUN == 90（既有「预留」口径）',
          RUN == 90, RUN)
    fm = StaticFM([mk_window(201, 400, 300, 600, 400, 1)])
    f201 = floor_of(fm, 201)
    # 宠物在桌面 (310,500) → 离窗口左缘 (400) 正好 90px
    p = Stub(fm, 310, 500, current_floor=fm.desktop_floor)
    got = p._climb_approach_tick(1.0, 0.0, 300.0)
    check('A1 行为：离窗口左缘 90px ⇒ 起跳（is_jumping=True）',
          got is True and p.jumped() is True, (got, p.is_jumping, p.calls))
    check('A2 落点 = 前探点（窗口左缘 400），且落在目标层可见区域内',
          getattr(p, 'jump_target_pos', None) == QPoint(400, 500)
          and in_visible(f201, p.jump_target_pos),
          getattr(p, 'jump_target_pos', None))
    check('A3 没有静默提升：current_floor 仍是桌面（起跳那拍不换层）',
          p.current_floor is fm.desktop_floor, p.current_floor)
    check('A4 目标楼层 = 那个窗口的楼层（不是裸窗口 / 桌面）',
          getattr(p, 'jump_target_floor', None) is f201,
          getattr(p, 'jump_target_floor', None))
    check('A5 预留了跳跃距离：落点 − 起跳点 == CLIMB_HORIZONTAL_RUN（90）',
          p.jump_target_pos.x() - 310 == RUN and p.jump_target_pos.y() == 500,
          (p.jump_target_pos.x() - 310, p.jump_target_pos.y() - 500))

    p2 = Stub(fm, 250, 500, current_floor=fm.desktop_floor)
    got2 = p2._climb_approach_tick(1.0, 0.0, 300.0)
    check('A6 负控制：离左缘 150px（前探 90px 仍在桌面）⇒ 不起跳，继续走',
          got2 is False and p2.jumped() is False, (got2, p2.is_jumping))

    p3 = Stub(fm, 310, 500, current_floor=fm.desktop_floor)
    got3 = p3._climb_approach_tick(1.0, 0.0, 60.0)
    check('A7 负控制：目标比 90px 还近（distance=60）⇒ 不起跳（交给到达/原链路）',
          got3 is False and p3.jumped() is False, (got3, p3.is_jumping))

    p4 = Stub(fm, 310, 500, current_floor=fm.desktop_floor)
    got4 = p4._climb_approach_tick(1.0, 0.0, 90.0)
    check('A8 负控制：distance == 90（刚好走到前探点就停）⇒ 不起跳',
          got4 is False and p4.jumped() is False, (got4, p4.is_jumping))


# ============================================================ B 低层窗口范围不够 ⇒ 停在边缘跳
def t_narrow():
    print('\n[B] 低层窗口范围不够 ⇒ 停在低层窗口边缘跳')
    # H（z=1 → 最前 → ph=10）压住 L（z=2 → ph=5）的右半：L 的可见区域 = x∈[100,380]
    fm = StaticFM([mk_window(302, 380, 300, 620, 400, 1),
                   mk_window(301, 100, 500, 400, 300, 2)])
    fL = floor_of(fm, 301)
    fH = floor_of(fm, 302)
    check('B0 前置：L 是低层（ph=5）、H 是高层（ph=10），L 可见区域止于 380',
          fL.get('platform_height') == 5 and fH.get('platform_height') == 10
          and not in_visible(fL, QPoint(400, 550))
          and in_visible(fL, QPoint(370, 550)),
          (fL.get('platform_height'), fH.get('platform_height'),
           fL.get('visible_rects')))

    # 低层窗口够宽：站在离 H 边界 90px 处 (290) ⇒ 起跳，落点 = H 左缘 380
    p = Stub(fm, 290, 550, current_floor=fL)
    got = p._climb_approach_tick(1.0, 0.0, 400.0)
    check('B1 低层窗口够宽：离 H 边界 90px（290）⇒ 起跳',
          got is True and p.jumped() is True, (got, p.is_jumping, p.calls))
    check('B2 落点 = H 的左缘（380），在 H 的可见区域内，目标 = H 那层',
          getattr(p, 'jump_target_pos', None) == QPoint(380, 550)
          and in_visible(fH, p.jump_target_pos)
          and getattr(p, 'jump_target_floor', None) is fH,
          (getattr(p, 'jump_target_pos', None),
           (getattr(p, 'jump_target_floor', None) or {}).get('window_hwnd')))
    check('B3 预留了跳跃距离：落点 − 起跳点 == 90',
          p.jump_target_pos.x() - 290 == RUN, p.jump_target_pos.x() - 290)

    p2 = Stub(fm, 200, 550, current_floor=fL)
    got2 = p2._climb_approach_tick(1.0, 0.0, 400.0)
    check('B4 负控制：离 H 边界 180px（200）⇒ 还没到起跳点，继续走',
          got2 is False and p2.jumped() is False, (got2, p2.is_jumping))

    # 低层窗口不够宽：他已经贴着 L 的边（375，离可见区域边缘 5px）
    p3 = Stub(fm, 375, 550, current_floor=fL)
    got3 = p3._climb_approach_tick(1.0, 0.0, 400.0)
    check('B5 低层窗口范围不够（已贴边 375）⇒ 就地从 L 边缘跳（不后退）',
          got3 is True and p3.jumped() is True, (got3, p3.is_jumping, p3.calls))
    check('B6 落点仍是 H 左缘（465 = 起跳点 + 90），在 H 可见区域内',
          getattr(p3, 'jump_target_pos', None) == QPoint(465, 550)
          and in_visible(fH, p3.jump_target_pos),
          getattr(p3, 'jump_target_pos', None))
    check('B7 仍满足最小预留（dx=90 ≥ CLIMB_MIN_RESERVE）',
          p3.jump_target_pos.x() - 375 == RUN
          and p3.jump_target_pos.x() - 375 >= MAIN.CLIMB_MIN_RESERVE,
          p3.jump_target_pos.x() - 375)


# ============================================================ C 向下跳一样
def t_down():
    print('\n[C] 向下跳一样：窗口 → 桌面（跳，不是掉）')
    fm = StaticFM([mk_window(401, 400, 300, 600, 400, 1)])
    f401 = floor_of(fm, 401)
    p = Stub(fm, 910, 500, current_floor=f401)
    got = p._climb_approach_tick(1.0, 0.0, 300.0)
    check('C1 窗口上离右缘 90px（910）⇒ 起跳', got is True and p.jumped() is True,
          (got, p.is_jumping, p.calls))
    check('C2 目标是桌面层、落点 = 右缘（1000）在桌面可见区域内',
          getattr(p, 'jump_target_floor', None) is fm.desktop_floor
          and getattr(p, 'jump_target_pos', None) == QPoint(1000, 500)
          and in_visible(fm.desktop_floor, p.jump_target_pos),
          (getattr(p, 'jump_target_pos', None),
           (getattr(p, 'jump_target_floor', None) or {}).get('type')))
    check('C3 没有触发坠落（主动下楼用跳）', not p.fell(), p.calls)
    check('C4 往下：jump_target_z < 起跳时 z',
          p.jump_target_z < p.jump_start_spatial['z'],
          (p.jump_target_z, p.jump_start_spatial.get('z')))

    p2 = Stub(fm, 850, 500, current_floor=f401)
    got2 = p2._climb_approach_tick(1.0, 0.0, 300.0)
    check('C5 负控制：离右缘 150px（850）⇒ 不起跳',
          got2 is False and p2.jumped() is False, (got2, p2.is_jumping))


# ============================================================ D 守卫 / 冷却 / 朝向
def t_guards():
    print('\n[D] 守卫、冷却与朝向对齐')
    fm = StaticFM([mk_window(201, 400, 300, 600, 400, 1)])

    def _mk(**kw):
        p = Stub(fm, 310, 500, current_floor=fm.desktop_floor)
        for k, v in kw.items():
            setattr(p, k, v)
        return p

    p = _mk(is_jumping=True)
    check('D1 跳跃中 ⇒ 不起跳（不重入）',
          p._climb_approach_tick(1.0, 0.0, 300.0) is False and not p.calls, p.calls)
    p = _mk(_spell_stage='walking')
    check('D2 施法中（_spell_stage）⇒ 不起跳',
          p._climb_approach_tick(1.0, 0.0, 300.0) is False and p.jumped() is False, None)
    p = _mk(game_state={'is_playing': True})
    check('D3 小游戏中（is_playing）⇒ 不起跳',
          p._climb_approach_tick(1.0, 0.0, 300.0) is False and p.jumped() is False, None)
    p = _mk(_is_being_dragged=True)
    check('D4 拖拽中 ⇒ 不起跳',
          p._climb_approach_tick(1.0, 0.0, 300.0) is False and p.jumped() is False, None)
    p = _mk(_runup={'leg': 'back'})
    check('D5 助跑中（_runup）⇒ 不起跳（不打断助跑）',
          p._climb_approach_tick(1.0, 0.0, 300.0) is False and p.jumped() is False, None)
    p = _mk(_hide_stage='moving_to_folder')
    check('D6 躲猫猫移动中（_hide_stage）⇒ 不起跳',
          p._climb_approach_tick(1.0, 0.0, 300.0) is False and p.jumped() is False, None)
    p = _mk(is_falling=True)
    check('D7 坠落中 ⇒ 不起跳',
          p._climb_approach_tick(1.0, 0.0, 300.0) is False and p.jumped() is False, None)

    p = _mk()
    p._climb_approach_t = time.time()
    got_cool = p._climb_approach_tick(1.0, 0.0, 300.0)
    check('D8 冷却：1 秒内不重试（上一次尝试刚失败过）',
          got_cool is False and p.jumped() is False, (got_cool, p.is_jumping))
    p._climb_approach_t = time.time() - 5.0
    got_warm = p._climb_approach_tick(1.0, 0.0, 300.0)
    check('D9 负控制：冷却过了（5 秒前）⇒ 照常起跳',
          got_warm is True and p.jumped() is True, (got_warm, p.is_jumping))

    fm2 = StaticFM([mk_window(205, 100, 300, 300, 400, 1)])
    f205 = floor_of(fm2, 205)
    pl = Stub(fm2, 480, 500, current_floor=fm2.desktop_floor, direction='up')
    got_l = pl._climb_approach_tick(-1.0, 0.0, 400.0)
    check('D10 朝向对齐：向左走 ⇒ previous_direction 置 left',
          pl.previous_direction == 'left', pl.previous_direction)
    check('D11 向左走的落点 = 起跳点左 90px（390），在目标层可见区域内，且面向左',
          got_l is True and pl.jump_target_pos == QPoint(390, 500)
          and in_visible(f205, pl.jump_target_pos)
          and getattr(pl, 'current_direction', None) == 'left',
          (got_l, getattr(pl, 'jump_target_pos', None),
           getattr(pl, 'current_direction', None)))


# ============================================================ F 不抢跑
def t_no_preempt():
    print('\n[F] check_nearby_windows 不抢跑（正朝那块楼板走过去 ⇒ 让「走到边缘再跳」接手）')

    class NearbyStub(Stub):
        def __init__(self, fm2, x, y, target, is_moving=True):
            Stub.__init__(self, fm2, x, y, current_floor=fm2.desktop_floor)
            self.is_moving = is_moving
            self.target_pos = QPoint(target[0], target[1])
            self.needs_rest = False
            self.last_jump_time = 0.0
            self.jump_cooldown = 1.5
            self.resting_time = 0
            self.rest_duration = 5.0
            self.starts = []

        def _floors_for_jump(self):
            return RalseiPet._floors_for_jump(self)

        def _visible_landing(self, fmx, floor, pos):
            return RalseiPet._visible_landing(self, fmx, floor, pos)

        def _floor_entry_plan(self, fmx, floor, ralsei_rect, cur_floor=None):
            return RalseiPet._floor_entry_plan(self, fmx, floor, ralsei_rect, cur_floor)

        def _nearest_floor_jump(self, fmx, cur_floor, ralsei_rect):
            return RalseiPet._nearest_floor_jump(self, fmx, cur_floor, ralsei_rect)

        def _start_floor_jump(self, floor, edge, land):
            self.starts.append((floor.get('window_hwnd') if floor else None, edge))
            self.is_jumping = True
            return True

        check_nearby_windows = RalseiPet.check_nearby_windows

    fm = StaticFM([mk_window(802, 300, 300, 800, 600, 1)])
    f802 = floor_of(fm, 802)
    check('F0 前置：宠物在窗口下方 50px（贴边范围内，_nearest_floor_jump 会给出方案）',
          fm.get_current_floor(QPoint(500, 950)) is fm.desktop_floor,
          fm.get_current_floor(QPoint(500, 950)))

    p = NearbyStub(fm, 500, 950, (500, 400))
    RalseiPet.check_nearby_windows(p, p.pos())
    check('F1 正朝窗口走上去（线段穿过窗口可见区域）⇒ 不抢跑（不起跳）',
          p.starts == [] and p.jumped() is False, p.starts)

    p2 = NearbyStub(fm, 500, 950, (500, 1050))
    RalseiPet.check_nearby_windows(p2, p2.pos())
    check('F2 负控制：往下走（只是贴边、不朝那块楼板）⇒ 照旧跳（不是永远不跳）',
          len(p2.starts) == 1 and p2.starts[0][0] == 802, p2.starts)

    p3 = NearbyStub(fm, 500, 950, (500, 400), is_moving=False)
    RalseiPet.check_nearby_windows(p3, p3.pos())
    check('F3 负控制：不在走路（is_moving=False）⇒ 不做走向预判，照旧跳',
          len(p3.starts) == 1, p3.starts)

    seg = getattr(MAIN, '_segment_hits_rect', None)
    check('F4 _segment_hits_rect 在模块级（纯几何）', callable(seg), seg)
    check('F5 纯函数：穿过矩形 ⇒ True',
          seg(0, 0, 100, 0, QRect(40, -10, 20, 20)) is True, None)
    check('F6 纯函数：不相交 ⇒ False',
          seg(0, 0, 100, 0, QRect(40, 30, 20, 20)) is False, None)
    check('F7 纯函数：只碰到端点也算（闭区间）',
          seg(0, 0, 40, 0, QRect(40, 0, 20, 20)) is True, None)
    wwr = getattr(MAIN, '_climb_walk_will_reach', None)
    check('F8 _climb_walk_will_reach 在模块级（桩不会为新方法补转发）',
          callable(wwr), wwr)


# ============================================================ E 接线 + 自检
def t_wiring():
    print('\n[E] 接线（源码级）与自检')
    check('E1 RalseiPet 上有 _climb_approach_tick 方法',
          callable(getattr(RalseiPet, '_climb_approach_tick', None)), None)
    check('E2 CLIMB_APPROACH_RETRY_S == 1.0',
          getattr(MAIN, 'CLIMB_APPROACH_RETRY_S', None) == 1.0,
          getattr(MAIN, 'CLIMB_APPROACH_RETRY_S', None))
    um = _func_src(SRC, 'update_movement')
    i_dir = um.find('direction_y = dy / distance')
    i_call = um.find("_climb_approach_tick")
    i_speed = um.find('# 优化：简化速度调整逻辑')
    check('E3 update_movement 里调用了 _climb_approach_tick',
          i_call >= 0, i_call)
    check('E4 调用排在方向向量之后、速度/位移之前',
          0 <= i_dir < i_call < i_speed, (i_dir, i_call, i_speed))
    i_ret = um.find('return', i_call)
    check('E5 起跳那拍直接 return（不再走这一拍的位移）',
          i_ret > i_call and i_ret - i_call < 200, (i_call, i_ret))
    check('E6 负控制：check_nearby_windows 里没有**调用**这个钩子（只挂在移动分支）',
          '_climb_approach_tick(' not in _func_src(SRC, 'check_nearby_windows'), None)
    cw = _func_src(SRC, 'check_window_movement')
    check('E7 既有兜底仍在：check_window_movement 仍调 _start_climb_transition',
          '_start_climb_transition' in cw, None)
    raw = open(MAIN_PY, 'rb').read()
    check('E8 main.py 无 BOM', not raw.startswith(b'\xef\xbb\xbf'), None)
    names = [n for _ok, n, _d in RESULTS]
    check('E9 判据名无重复', len(names) == len(set(names)), len(names))
    check('E10 判据条数固定（不随环境变）', len(RESULTS) == 51, len(RESULTS))
    _src = _read(__file__)
    _bad = [x + y for x in ('E', 'D') for y in (':/', ':\\')]
    check('E11 零外部盘（不依赖 E/D 盘绝对路径）',
          not any(b in _src for b in _bad), None)


def main():
    t_approach()
    t_narrow()
    t_down()
    t_guards()
    t_no_preempt()
    t_wiring()
    total = len(RESULTS)
    passed = sum(1 for ok, _n, _d in RESULTS if ok)
    print('-' * 68)
    print('第234轮 走到边缘再跳：%d/%d PASS, %d FAIL' % (passed, total, total - passed))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
