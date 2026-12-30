# -*- coding: utf-8 -*-
r"""check238 —— 用户抽走楼板（floor_removed / window_move）造成的坠落不受「落差 ≥ 2 层」门槛约束（第238轮）。

楼诊断 · 中「关唯一窗口（落差一层）不 splat → fall_mad 被 idle 顶掉」。

建楼要求第36/37行：「摔到桌面上的动画用的还是咱之前那个，但如果是我的行为导致他摔到
桌面上的那就用生气的那个，这两个动画持续至少 5s」/「挪动楼板 ≥3s」。

改前：`handle_gravity_fall` 落地分支只认 `_should_splat_on_landing(self, _settle)`
（落差 ≥ `FALL_SPLAT_MIN_DROP` = 两层 且 fall_speed > 150）。关掉**唯一**那扇窗口时
落差只有一层（5 → 0）⇒ 判 False ⇒ 落到桌面走 `else: change_animation("idle")`
⇒ 坠落途中 `start_falling(reason='floor_removed')` 刚播上的 `fall_mad`
被 `idle` 当场顶掉，5s 生气动画一秒都没留下。

改后：落地分支条件多一条 `_fall_reason in FALL_MAD_REASONS` —— 层数门槛只管「自己摔的」
（低层摔不扁仍成立），用户造成的照走 `trigger_splat()`（素材 `splat_mad` = 生气的那组，
停留 `_fall_splat_hold`：floor_removed 5s / window_move 3s）。

★ 零网络、零外部盘、零 Qt 构造。
"""
import ast
import io
import os
import sys
import time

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

from PyQt5.QtCore import QPoint  # noqa: E402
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
HGF = _func_code(SRC, 'handle_gravity_fall').replace(' ', '')


def t_source():
    print('\n[A] 源码级（剥注释）')
    check('A1 落地条件里有 `_fall_reason in FALL_MAD_REASONS`',
          'getattr(self,\'_fall_reason\',None)inFALL_MAD_REASONS' in HGF, None)
    check('A2 层数门槛 `_should_splat_on_landing(self, _settle)` 仍在条件里（只管自己摔的）',
          '_should_splat_on_landing(self,_settle)' in HGF, None)
    check('A3 FALL_MAD_REASONS == (floor_removed, window_move)',
          tuple(MAIN.FALL_MAD_REASONS) == ('floor_removed', 'window_move'),
          MAIN.FALL_MAD_REASONS)
    check('A4 FALL_SPLAT_HOLD：floor_removed 5.0 / window_move 3.0 / 默认 1.0',
          MAIN.FALL_SPLAT_HOLD.get('floor_removed') == 5.0
          and MAIN.FALL_SPLAT_HOLD.get('window_move') == 3.0
          and MAIN.FALL_SPLAT_HOLD_DEFAULT == 1.0, MAIN.FALL_SPLAT_HOLD)

    class _SP(object):
        def __init__(self, fh, sp):
            self._fall_from_height = fh
            self.fall_speed = sp

    _desk = {'type': 'desktop', 'platform_height': 0}
    check('A5 负控制：`_should_splat_on_landing` 纯函数口径未改（一层不扁 / 两层扁）',
          MAIN._should_splat_on_landing(_SP(5, 300), _desk) is False
          and MAIN._should_splat_on_landing(_SP(10, 300), _desk) is True, None)
    check('A6 低速自己摔落的 `else: change_animation("idle", force=True)` 仍在',
          "self.change_animation('idle',force=True)" in HGF, None)


class _FM(object):
    def __init__(self, drop_to):
        self.desktop_floor = {'type': 'desktop', 'platform_height': 0,
                              'rect': (0, 0, 1920, 1080)}
        self._drop_to = drop_to

    def get_drop_destination(self, pos, current_floor):
        return self._drop_to, pos


class GFStub(object):
    """只装 handle_gravity_fall 落地分支真正读到的属性。"""

    def __init__(self, reason, from_h, drop_to):
        self.floor_manager = _FM(drop_to)
        self.current_floor = {'type': 'window', 'window_hwnd': 4321,
                              'platform_height': 5}
        self._fall_reason = reason
        self._fall_from_height = from_h
        self.gravity = 500.0
        self.fall_speed = 0.0
        self.fall_velocity_x = 0.0
        self.current_speed_x = 0.0
        self.is_gravity_falling = True
        self.is_falling = False
        self.is_splat = False
        self.current_window = None
        self.current_platform_z = 5
        self.spatial_pos = {'x': 500, 'y': 300, 'z': 5}
        self._x, self._y = 500, 300
        self._w, self._h = 136, 71
        self.sprite_loader = type('SL', (), {
            'sprites': {'idle': 1, 'land': 1, 'fall': 1, 'splat': 1, 'splat_mad': 1}})()
        self.splat_calls = []
        self.anim_calls = []
        self.once_calls = []
        self.sync_calls = []
        self._floor_identity_key = RalseiPet._floor_identity_key

    def pos(self):
        return QPoint(self._x, self._y)

    def width(self):
        return self._w

    def height(self):
        return self._h

    def move(self, x, y):
        self._x, self._y = int(x), int(y)

    def _clamp_pos_to_desktop(self, x, y):
        return int(x), int(y)

    def trigger_splat(self):
        self.splat_calls.append(1)

    def change_animation(self, name, force=False):
        self.anim_calls.append(name)
        return True

    def play_animation_once(self, name, callback=None, restore_to=None):
        self.once_calls.append((name, restore_to))
        return True

    def _sync_window_cache_from_floor(self, f):
        self.sync_calls.append(f)

    def show(self):
        pass

    def _apply_pet_z_order(self, floor=None):
        return True


def _drive(pet, max_frames=600):
    for _ in range(max_frames):
        RalseiPet.handle_gravity_fall(pet, 0.033, time.time())
        if not pet.is_gravity_falling:
            break
    return pet


def t_behavior():
    print('\n[B] 行为级（真 handle_gravity_fall 落到桌面）')
    desk = {'type': 'desktop', 'platform_height': 0, 'rect': (0, 0, 1920, 1080)}

    # B1/B2：关掉唯一那扇窗口（floor_removed，落差一层 5→0）
    p1 = _drive(GFStub('floor_removed', 5, desk))
    check('B1 关唯一窗口（落差一层）→ 落地走 trigger_splat（生气动画留住）',
          len(p1.splat_calls) == 1, p1.splat_calls)
    check('B2 同场景 → 没有 `idle` 被硬切（fall_mad 不被顶掉）',
          'idle' not in p1.anim_calls, p1.anim_calls)

    # B3：负控制 —— 自己走出边缘（无起因）落差一层 → 不扁，照旧 idle
    p3 = _drive(GFStub(None, 5, desk))
    check('B3 负控制：自己摔（无起因）落差一层 → 不 trigger_splat，切 idle',
          p3.splat_calls == [] and 'idle' in p3.anim_calls,
          (p3.splat_calls, p3.anim_calls))

    # B4：挪楼板（window_move，落差一层）
    p4 = _drive(GFStub('window_move', 5, desk))
    check('B4 挪楼板（window_move，落差一层）→ 落地走 trigger_splat（生气 ≥3s）',
          len(p4.splat_calls) == 1, p4.splat_calls)

    # B5：正控制 —— 自己摔 + 落差两层（10→0）→ 门槛照旧生效
    p5 = _drive(GFStub(None, 10, desk))
    check('B5 正控制：自己摔 + 落差两层 → 仍 trigger_splat（层数门槛没被弄坏）',
          len(p5.splat_calls) == 1, p5.splat_calls)

    # B6：低速落到窗口楼层 → 仍播一次 land（第14轮 G4b 不变量）
    win = {'type': 'window', 'window_hwnd': 9999, 'platform_height': 5,
           'rect': (300, 200, 800, 600)}
    p6 = _drive(GFStub(None, 5, win))
    check('B6 落到窗口楼层（低速、无起因）→ 仍 play_animation_once("land")',
          p6.once_calls == [('land', 'idle')] and p6.splat_calls == [],
          (p6.once_calls, p6.splat_calls))


def t_selfcheck():
    print('\n[C] 自检')
    raw = open(MAIN_PY, 'rb').read()
    check('C1 main.py 无 BOM', not raw.startswith(b'\xef\xbb\xbf'), None)
    names = [n for _ok, n, _d in RESULTS]
    check('C2 判据名无重复', len(names) == len(set(names)), len(names))
    check('C3 判据条数固定（不随环境变）', len(RESULTS) == 14, len(RESULTS))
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
    print('第238轮 关窗生气动画：%d/%d PASS, %d FAIL' % (passed, total, total - passed))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
