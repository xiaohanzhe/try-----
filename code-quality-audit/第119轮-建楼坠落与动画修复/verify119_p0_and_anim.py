# -*- coding: utf-8 -*-
"""第119轮验证：建楼坠落 P0（关窗跳过紧邻下一层）+ 三条动画明确 bug。

判据纪律（沿用第十八轮 / 第34轮 / 第95轮）：
  · 全部调用**产品真函数**（`check_window_movement` / `handle_gravity_fall` /
    `update_animation` / `floor_manager.get_drop_destination`），不重写被测逻辑；
  · 先建 `QApplication` 再读任何坐标；
  · 楼层几何用**真 FloorManager**（合成窗口表，不碰真机），桩只补"最小表面"；
  · 输出 `[PASS]` / `[FAIL]` 字面量（run_all 用正则计数）。

覆盖
----
  A 建楼 P0：A(ph=5) 在下、B(ph=10) 叠在上面，宠物站 B 上关掉 B
      ⇒ 从 B 的高度开始坠落，**落到 A**（不是桌面）。含真实落地结算。
  B 建楼回归：走出唯一楼板边缘 → 仍落桌面（常规坠落起因，不带 user 归因）。
  C 动画 1：`sleep` 两帧必须真的推进（帧号 0/1 交替）。
  D 动画 2：ai_driver 的动作时长按**配置 fps**（6）算，不按 30fps。
  E 动画 3：`update_animation` 的缺失素材回退与 `change_animation` **同口径**
      （最长前缀：walk_up_butler_unhappy → walk_up_butler）。
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
PET = os.path.join(ROOT, 'ralsei_pet')
MODS = os.path.join(PET, 'modules')
for _p in (os.path.join(PET, 'src'), MODS, PET):
    if _p not in sys.path:
        sys.path.append(_p)

from PyQt5.QtCore import QPoint, QRect                      # noqa: E402
from PyQt5.QtWidgets import QApplication                    # noqa: E402

_app = QApplication.instance() or QApplication([])

import floor_manager as FM                                   # noqa: E402
from main import RalseiPet                                   # noqa: E402

PASS, FAIL = [], []


def ok(name, cond, detail=''):
    (PASS if cond else FAIL).append(name)
    print(('[PASS] ' if cond else '[FAIL] ') + name +
          ('' if cond else '   <<< ' + str(detail)))


def section(title):
    print('')
    print('=== %s ===' % title)


SCREEN = QRect(0, 0, 1920, 1080)
PET_W = PET_H = 110


def mk_window(hwnd, x, y, w, h, z, title='w'):
    return {'hwnd': hwnd, 'title': title, 'class_name': 'C',
            'rect': QRect(x, y, w, h), 'z_order': z}


class StaticFM(FM.FloorManager):
    """update_floors 只重算楼层 —— 不碰 desktop_interaction（离屏可用）。"""

    def update_floors(self):
        self._generate_floors()


def fm_static(windows):
    fm = StaticFM(parent=None)
    fm.underlying_windows = list(windows)
    fm.desktop_floor['rect'] = QRect(SCREEN)
    fm._generate_floors()
    return fm


class _Falsy(object):
    """万用假值桩：`if sprite:` 判假 ⇒ 跳过 QPixmap 渲染段。"""

    def __bool__(self):
        return False

    def __call__(self, *a, **k):
        return _Falsy()

    def __getattr__(self, n):
        return _Falsy()

    def isNull(self):
        return False

    def width(self):
        return 1

    def height(self):
        return 1


class PetStub(object):
    """驱动真 `check_window_movement` + 真 `handle_gravity_fall` 的最小表面。

    位置/尺寸/楼层跟随/落地结算都吃真方法，桩只补数据。
    """

    def __init__(self, fm, x, y, current_floor=None, sprites=None):
        self.floor_manager = fm
        self._x, self._y = int(x), int(y)
        self._spell_stage = None
        self.game_state = {'is_playing': False}
        self.is_falling = False
        self.is_gravity_falling = False
        self.is_jumping = False
        self._is_being_dragged = False
        self.is_moving = False
        self.current_floor = current_floor if current_floor is not None \
            else fm.get_current_floor(QPoint(self._x, self._y))
        self.current_window = None
        self.current_platform_z = (self.current_floor or {}).get('platform_height', 0)
        self.spatial_pos = {'x': self._x, 'y': self._y,
                            'z': self.current_platform_z}
        # 坠落/落地用到的状态
        self.fall_speed = 0.0
        self.gravity = 500.0
        self.current_speed_x = 0.0
        self.current_speed_y = 0.0
        self._is_thrown = False
        self.calls = []
        self.anims = []
        _sp = sprites if sprites is not None else ('land', 'idle', 'fall',
                                                  'splat', 'splat_mad', 'sleep')
        self.sprite_loader = type('SL', (), {
            'sprites': {k: [_Falsy(), _Falsy()] for k in _sp},
            'get_frames': lambda s, n: s.sprites.get(n, []),
        })()

    # --- 几何 ---
    def pos(self):
        return QPoint(self._x, self._y)

    def move(self, x, y):
        self._x, self._y = int(x), int(y)

    def width(self):
        return PET_W

    def height(self):
        return PET_H

    def show(self):
        pass

    def _clamp_pos_to_desktop(self, x, y):
        return (max(SCREEN.left(), min(int(x), SCREEN.right() - PET_W)),
                max(SCREEN.top(), min(int(y), SCREEN.bottom() - PET_H)))

    def _desktop_floor_y(self):
        return SCREEN.bottom() - PET_H

    # --- 被动坠落入口（记录 + 复刻真入口里"本次被真源观察"的两件事）---
    def start_falling(self, fall_velocity=0, is_thrown=False, reason=None):
        self.calls.append(('start_falling', reason))
        self.is_gravity_falling = True
        self.is_falling = False
        self._fall_reason = reason
        self._is_thrown = is_thrown
        self.fall_speed = 0.0
        self._fall_from_height = int(
            (self.current_floor or {}).get('platform_height', 0) or 0)

    def start_fall(self, reason="window_move"):
        self.calls.append(('start_fall', reason))
        self.is_falling = True

    def change_animation(self, name, force=False):
        self.anims.append(name)

    def play_animation_once(self, name, restore_to=None):
        self.anims.append(name)

    def trigger_splat(self):
        self.calls.append(('trigger_splat', None))

    def _apply_pet_z_order(self):
        return False

    # --- 真方法绑定 ---
    _floor_identity_key = staticmethod(RalseiPet._floor_identity_key)
    _floor_rect_changed = staticmethod(RalseiPet._floor_rect_changed)
    _sync_window_cache_from_floor = RalseiPet._sync_window_cache_from_floor
    _follow_floor_move = RalseiPet._follow_floor_move
    check_window_movement = RalseiPet.check_window_movement
    handle_gravity_fall = RalseiPet.handle_gravity_fall

    def fell(self):
        return [c for c in self.calls if c[0] in ('start_falling', 'start_fall')]


def drive_fall(pet, dt=0.05, limit=400):
    """跑真 `handle_gravity_fall` 直到落地（is_gravity_falling 转假）。"""
    for _ in range(limit):
        RalseiPet.handle_gravity_fall(pet, dt, time.time())
        if not pet.is_gravity_falling:
            return True
    return False


# ============================================================ A 建楼 P0
section('A 建楼 P0：关掉上层窗口 → 落到紧邻的下一层（不是桌面）')

A_WIN = mk_window(2001, 100, 100, 1000, 800, z=1, title='A_浏览器')
B_WIN = mk_window(2002, 300, 300, 400, 300, z=0, title='B_记事本')
_fm = fm_static([A_WIN, B_WIN])
_fa = _fm.get_floor_by_window(2001)
_fb = _fm.get_floor_by_window(2002)
ok('A0 前置：A(浏览器) 与 B(记事本) 都是楼层，且 B 在前（B 更高）',
   _fa is not None and _fb is not None
   and _fb['platform_height'] == 10 and _fa['platform_height'] == 5,
   (_fa and _fa['platform_height'], _fb and _fb['platform_height']))

# 宠物站在 B 上（(500,500) 同时落在 A/B 矩形内 → 当前楼层 = B）
_pet = PetStub(_fm, 500, 500)
ok('A1 前置：宠物站在 B 上（old=10）', _pet.current_floor is _fb,
   (_pet.current_floor or {}).get('platform_height'))

# 用户关掉 B：只留 A；宠物屏幕坐标不变 ⇒ 新楼层 = A(ph=5)
_fm.underlying_windows = [A_WIN]
_fm._generate_floors()
_new_preview = _fm.get_current_floor(QPoint(500, 500))
ok('A2 前置：关掉 B 后，同一坐标命中 A（new=5）',
   FM.FloorManager._floor_identity(_new_preview) == 2001,
   FM.FloorManager._floor_identity(_new_preview))

_pet.calls = []
RalseiPet.check_window_movement(_pet)
ok('A3 关窗触发 start_falling(reason="floor_removed")',
   ('start_falling', 'floor_removed') in _pet.calls, _pet.calls)
ok('A4 坠落**起点**仍是 B（current_floor 不被落点 new_floor 覆盖）',
   _pet.current_floor is _fb
   and int(_pet.current_floor.get('platform_height')) == 10,
   (_pet.current_floor or {}).get('platform_height'))
ok('A5 起点高度记到 _fall_from_height = 10（漂移/摔扁判据同源）',
   int(getattr(_pet, '_fall_from_height', -1)) == 10,
   getattr(_pet, '_fall_from_height', None))

# 第一帧落点判定：必须以 B(10) 为锚 ⇒ 紧邻的 A(5)，不是桌面
_y0 = _pet.pos().y()
_lf, _ = _fm.get_drop_destination(QPoint(_pet.pos().x(), _y0), _pet.current_floor)
ok('A6 get_drop_destination(B) = A(ph=5)（不再跳过紧邻下一层）',
   _lf is not None and FM.FloorManager._floor_identity(_lf) == 2001
   and int(_lf.get('platform_height')) == 5,
   (_lf and FM.FloorManager._floor_identity(_lf), _lf and _lf.get('platform_height')))

_landed = drive_fall(_pet)
ok('A7 真 handle_gravity_fall 能落地结算（不卡在空中）', _landed, _pet.pos())
ok('A8 落地楼层 platform_height == 5（用户原例：B 叠在 A 上，关 B ⇒ 落到 A）',
   _pet.current_floor is not None
   and int(_pet.current_floor.get('platform_height')) == 5
   and FM.FloorManager._floor_identity(_pet.current_floor) == 2001,
   (_pet.current_floor or {}).get('platform_height'))
ok('A9 落地后 current_platform_z / spatial_pos.z 同步为 5',
   int(_pet.current_platform_z) == 5 and int(_pet.spatial_pos.get('z', -1)) == 5,
   (_pet.current_platform_z, _pet.spatial_pos.get('z')))
ok('A10 落地后 current_window 指向 A（派生缓存同步，不是 B 的旧值）',
   (getattr(_pet, 'current_window', None) or {}).get('hwnd') == 2001,
   getattr(_pet, 'current_window', None))

# 同一场景再走一遍"只掉一层"的路径：确认不会因为落点变化而误触发摔扁
ok('A11 一层落差（10→5）不触发摔扁（层数门槛 ≥2 层，用户第十八轮口径）',
   ('trigger_splat', None) not in _pet.calls, _pet.calls)

# ============================================================ B 常规坠落回归
section('B 回归：自己走出唯一楼板边缘 → 仍落到桌面，且不带"用户行为"起因')

_fm_b = fm_static([mk_window(2101, 300, 300, 800, 600, z=1)])
_pet_b = PetStub(_fm_b, 1200, 500)          # 站在窗口右侧之外
_pet_b.current_floor = _fm_b.get_floor_by_window(2101)
_pet_b._fall_from_height = 5
_pet_b.calls = []
RalseiPet.check_window_movement(_pet_b)
ok('B1 自己走出边缘 → start_falling()（不误用生气起因）',
   ('start_falling', None) in _pet_b.calls
   and not any(c == ('start_falling', 'floor_removed') for c in _pet_b.calls),
   _pet_b.calls)
ok('B2 坠落起点仍是那块楼板（ph=5）',
   int(_pet_b.current_floor.get('platform_height')) == 5,
   (_pet_b.current_floor or {}).get('platform_height'))
drive_fall(_pet_b)
ok('B3 下面只有桌面 ⇒ 落地楼层 = 桌面（ph=0）',
   int((_pet_b.current_floor or {}).get('platform_height', -1)) == 0,
   (_pet_b.current_floor or {}).get('platform_height'))

# ============================================================ C 动画：sleep 推进
section('C 动画 1：sleep 两帧必须推进（帧号在 0/1 间交替）')


class AnimStub(object):
    """驱动真 `update_animation` 的最小表面（缺的属性一律假值）。"""

    def __init__(self, sprite_map, **attrs):
        self.sprite_loader = type('SL', (), {
            'sprites': sprite_map,
            'note_animation_miss': self._miss,
            'get_frames': lambda s, n: s.sprites.get(n, []),
        })()
        self.misses = []
        self.anim_calls = []
        # 默认全静态
        self.current_animation = 'idle'
        self.current_frame = 0
        self.animation_fps = 6
        self._last_animation_time = 0.0
        self._play_once_active = False
        self._play_once_frame_counter = 0
        self._spell_stage = None
        self.is_moving = False
        self.is_jumping = False
        self.is_falling = False
        self.is_gravity_falling = False
        self.is_recovering = False
        self.is_sleeping = False
        self.is_using_item = False
        self.is_spellcasting = False
        self.is_surprised = False
        self.is_happy = False
        self.is_shy = False
        self.is_unhappy = False
        self._perf_anim_min_duration = 1.5
        self._last_perf_anim_time = 0.0
        self.current_direction = 'down'
        self.current_speed_x = 0.0
        self.current_speed_y = 0.0
        self.speed = 10
        self.is_wearing_suit = False
        self.is_holding_cotton_candy = False
        self.is_sleeping_walk = False
        self.idle_walk_timer = 0.0
        self.__dict__.update(attrs)

    def _miss(self, requested, resolved=None, where=''):
        self.misses.append((requested, resolved, where))
        return resolved

    def change_animation(self, name, force=False):
        self.anim_calls.append((name, force))
        self.current_animation = name
        self.current_frame = 0

    def play_animation_once(self, name, restore_to=None):
        self.anim_calls.append((name, True))

    def __getattr__(self, name):
        # 只兜底"不影响判据"的边角属性；观察量全部显式赋值
        return _Falsy()


SLEEP_SPRITES = {
    'sleep': [_Falsy(), _Falsy()],   # animations.json: sleep 登记 2 帧
    'walk_down': [_Falsy()],
    'idle': [_Falsy()],
}


def tick_anim(stub, advance=0.2):
    """时间前进 `advance` 秒后跑一次真 update_animation。"""
    stub._last_animation_time = time.time() - advance
    RalseiPet.update_animation(stub)


_sleep = AnimStub(SLEEP_SPRITES, current_animation='sleep',
                  is_sleeping=True, _last_animation_time=0.0)
_seq = []
for _i in range(4):
    tick_anim(_sleep)
    # 每拍结束后 `current_frame` 已 +1，取模即"下一帧要显示的下标"；
    # 它与"本拍显示的下标"合起来正好覆盖 0/1 两个值。
    _seq.append(int(_sleep.current_frame) % 2)
ok('C1 sleep 帧号在 0/1 间推进（改前永远停在 0）',
   set(_seq) == {0, 1}, _seq)
ok('C2 sleep 每拍只前进 1 帧（不是跳帧/倒退）',
   all((_seq[i + 1] - _seq[i]) % 2 == 1 for i in range(len(_seq) - 1)), _seq)
ok('C3 sleep 不产生素材未命中（2 帧都真实存在）', _sleep.misses == [],
   _sleep.misses)

# ============================================================ D 动画：AI 时长口径
section('D 动画 2：ai_driver 动作时长按配置 fps（6），不是 30fps')

import ai_driver as AID                                      # noqa: E402

_cfg_fps = json.load(open(os.path.join(PET, 'config.json'), encoding='utf-8')) \
    .get('animation', {}).get('fps', 6)
ok('D0 配置 animation.fps = 6（本次口径的真源）', float(_cfg_fps) == 6.0, _cfg_fps)
ok('D1 ANIMATION_FPS 读到配置值 6', abs(float(AID.ANIMATION_FPS) - 6.0) < 1e-9,
   AID.ANIMATION_FPS)
ok('D2 victory(21帧) 约 3.5 秒（21/6；改前按 30fps 写成 0.70）',
   abs(AID.ANIMATION_METADATA['victory'][1] - 3.5) < 1e-6,
   AID.ANIMATION_METADATA['victory'][1])
ok('D3 dance(8帧) 约 1.33 秒（改前 0.27）',
   abs(AID.ANIMATION_METADATA['dance'][1] - 1.33) < 0.01,
   AID.ANIMATION_METADATA['dance'][1])
_prompt6 = AID.build_action_system_prompt(6)
_vic6 = [ln for ln in _prompt6.splitlines() if ln.startswith('- victory：')]
ok('D4 提示词里的 victory 时长 = 约3.5秒（改前写死 0.7秒）',
   len(_vic6) == 1 and '约3.5秒' in _vic6[0] and '0.7秒' not in _vic6[0], _vic6)
_prompt12 = AID.build_action_system_prompt(12)
ok('D5 fps 变了（12）→ 时长跟着变（21/12 ≈ 1.8 秒），不是写死',
   '约1.8秒' in _prompt12 and '约3.5秒' not in _prompt12,
   [ln for ln in _prompt12.splitlines() if 'victory' in ln])
ok('D6 22 个动作全部登记，且秒数 = 帧数 / fps',
   len(AID.ANIMATION_METADATA) == 22
   and all(abs(secs - f / 6.0) < 0.01
           for (f, secs, _c, _m, _d) in AID.ANIMATION_METADATA.values()),
   len(AID.ANIMATION_METADATA))
ok('D7 "当前一次性动画剩余时长"也按 fps 折算（源码不再有 0.033/30fps 写死）',
   '0.033' not in open(os.path.join(MODS, 'ai_driver.py'),
                       encoding='utf-8').read(),
   None)

# ============================================================ E 动画：回退统一
section('E 动画 3：素材缺失时 update_animation 的回退与 change_animation 同口径')

FALLBACK_SPRITES = {
    'walk_up': [_Falsy()],
    'walk_up_butler': [_Falsy()],      # 3 段存在
    'idle': [_Falsy()],
}
# is_wearing_suit + is_unhappy ⇒ 请求 walk_up_butler_unhappy（4 段，素材不存在）
_anim = AnimStub(FALLBACK_SPRITES, current_animation='idle', is_moving=True,
                 current_direction='up', current_speed_x=0.1,
                 current_speed_y=0.0, is_wearing_suit=True, is_unhappy=True)
tick_anim(_anim)
_reqs = [c[0] for c in _anim.anim_calls]
_miss = [m for m in _anim.misses if m[2] == 'update_animation']
ok('E1 缺失素材被记账（请求名 = walk_up_butler_unhappy）',
   bool(_miss) and _miss[0][0] == 'walk_up_butler_unhappy', _miss)
ok('E2 回退取"最长前缀"= walk_up_butler（改前只取前两段 → walk_up）',
   bool(_miss) and _miss[0][1] == 'walk_up_butler', _miss)
ok('E3 实际切到的动画也是 walk_up_butler（两处回退策略一致）',
   'walk_up_butler' in _reqs and 'walk_up' not in _reqs, _reqs)

# 源码级对照：两处都用"从长到短取前缀"，不再有"只取前两段"
_MAIN = open(os.path.join(PET, 'src', 'main.py'), encoding='utf-8').read()
_cwm = _MAIN[_MAIN.index('def change_animation(self, new_animation, force=False):'):]
_cwm = _cwm[:_cwm.index('def _is_special_anim')] if 'def _is_special_anim' in _cwm else _cwm
ok('E4 change_animation 仍是"从长到短取前缀"（range(len(base_parts), 1, -1)）',
   'range(len(base_parts), 1, -1)' in _cwm, None)
_ua = _MAIN[_MAIN.index('def update_animation(self):'):]
_ua = _ua[:_ua.index('def on_animation_complete')]
ok('E5 update_animation 也改为"从长到短取前缀"（range(len(_parts), 1, -1)）',
   'range(len(_parts), 1, -1)' in _ua, None)
ok('E6 update_animation 不再有"只取前两段"的旧写法（split[0] + split[1]）',
   "split('_')[0] + '_' + new_animation.split('_')[1]" not in _ua, None)

# ============================================================ 汇总
print('')
print('=' * 64)
print('第119轮验证：PASS=%d  FAIL=%d' % (len(PASS), len(FAIL)))
if FAIL:
    print('失败项：')
    for f in FAIL:
        print('   ! ' + f)
print('=' * 64)
sys.exit(1 if FAIL else 0)
