# -*- coding: utf-8 -*-
r"""check235 —— 脚步 SE 接线 / 「设置」过滤精确化 / 起跳闸门拒绝不产生副作用（第235轮）。

三件事都来自「楼」只读诊断的遗留清单 + 第232轮登记的声音缺口：

  A **走路脚步 SE**（用户 2026-12-28「声音就用原作那样的」）：
    `footstep.wav`（= 原作 `snd_step1_L.wav`）第232轮就放上盘了，`play_footstep()`
    全仓**零调用** ⇒ 一直是静默的。本轮按节拍接线（`_footstep_tick`）。
  B **`"设置" in title` 过滤过宽**（楼诊断 · 中）：
    任何标题里带「设置」二字的用户窗口（浏览器标签页「设置 - Chrome」、记事本
    「设置说明.txt」…）都被当成系统窗口滤掉 ⇒ 那些窗口不建楼、宠物站不上去。
    改成只滤 Windows 设置应用本身（UWP：`ApplicationFrameWindow` + 标题恰为
    「设置」/「Settings」）。
  C **起跳闸门拒绝前已切动画 / 吃冷却 / 计数**（楼诊断 · 低）：
    `start_jump` 原来把 `play_jump()` / `change_animation(jump_ball)` /
    `last_jump_time` / `jump_count` 全排在 `_jump_reach_ok` **之前** ⇒ 被拒的那一跳
    白响一声、白摆个起跳姿势、白吃冷却、白记一次数。现在全部挪到闸门之后。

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
DI_PY = os.path.join(MODS, 'desktop_interaction.py')

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
for _p in (os.path.join(PET, 'src'), MODS):
    if _p not in sys.path:
        sys.path.append(_p)

from PyQt5.QtCore import QPoint, QRect  # noqa: E402
from main import RalseiPet  # noqa: E402
import main as MAIN  # noqa: E402
import desktop_interaction as DI  # noqa: E402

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


def _func_code(src, name):
    """剥注释后的函数源码（`ast.unparse`）——"不许再有某写法"这类判据必须用它。"""
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            try:
                return ast.unparse(node)
            except Exception:                         # noqa: BLE001
                return ''
    return ''


SRC = _read(MAIN_PY)
DI_SRC = _read(DI_PY)


# ============================================================ A 脚步 SE
def t_footstep():
    print('\n[A] 走路脚步 SE（`footstep.wav` = 原作 `snd_step1_L.wav`）')
    iv = getattr(MAIN, 'FOOTSTEP_INTERVAL_S', None)
    check('A1 FOOTSTEP_INTERVAL_S 存在且为正（0.36s 一步）',
          isinstance(iv, (int, float)) and abs(iv - 0.36) < 1e-9, iv)
    check('A2 RalseiPet 上有 _footstep_tick 方法',
          callable(getattr(RalseiPet, '_footstep_tick', None)), None)

    class _SM(object):
        def __init__(self):
            self.calls = 0

        def play_footstep(self):
            self.calls += 1

    class _P(object):
        def __init__(self, moving=True, anim='walk_right'):
            self.is_moving = moving
            self.is_jumping = False
            self.is_falling = False
            self.is_gravity_falling = False
            self._is_being_dragged = False
            self._spell_stage = None
            self.current_animation = anim
            self.sound_manager = _SM()

    def _tick(p, now):
        return RalseiPet._footstep_tick(p, now=now)

    p = _P()
    r1 = _tick(p, 100.0)
    check('A3 走路第一拍就播一声（起步立刻响）', r1 is True and p.sound_manager.calls == 1,
          (r1, p.sound_manager.calls))
    r2 = _tick(p, 100.1)
    check('A4 间隔内（+0.1s）不重复播', r2 is False and p.sound_manager.calls == 1,
          (r2, p.sound_manager.calls))
    r3 = _tick(p, 100.5)
    check('A5 过了间隔（+0.5s）再播一声', r3 is True and p.sound_manager.calls == 2,
          (r3, p.sound_manager.calls))

    pr = _P(anim='run_right')
    _tick(pr, 200.0)
    r4 = _tick(pr, 200.3)      # 走的话 0.3 < 0.36 不播；跑（×0.7 = 0.252）要播
    check('A6 负控制：跑起来（run_*）步子更密（+0.3s 就播）',
          r4 is True and pr.sound_manager.calls == 2, (r4, pr.sound_manager.calls))
    pw = _P(anim='walk_right')
    _tick(pw, 200.0)
    r5 = _tick(pw, 200.3)
    check('A7 负控制：同样 +0.3s，走路（walk_*）不播（间隔 0.36）',
          r5 is False and pw.sound_manager.calls == 1, (r5, pw.sound_manager.calls))

    pn = _P(moving=False)
    check('A8 负控制：没在走（is_moving=False）⇒ 不播',
          _tick(pn, 300.0) is False and pn.sound_manager.calls == 0, pn.sound_manager.calls)
    pj = _P()
    pj.is_jumping = True
    check('A9 负控制：跳跃中 ⇒ 不播',
          _tick(pj, 300.0) is False and pj.sound_manager.calls == 0, pj.sound_manager.calls)
    pi = _P(anim='idle')
    check('A10 负控制：站着（idle 动画）⇒ 不播',
          _tick(pi, 300.0) is False and pi.sound_manager.calls == 0, pi.sound_manager.calls)
    ps = _P()
    ps._spell_stage = 'walking'
    check('A11 负控制：施法中（_spell_stage）⇒ 不播',
          _tick(ps, 300.0) is False and ps.sound_manager.calls == 0, ps.sound_manager.calls)
    pd = _P()
    pd._is_being_dragged = True
    check('A12 负控制：拖拽中 ⇒ 不播',
          _tick(pd, 300.0) is False and pd.sound_manager.calls == 0, pd.sound_manager.calls)

    um = _func_src(SRC, 'update_movement')
    check('A13 update_movement 的移动分支里调用了 _footstep_tick',
          '_footstep_tick' in um, None)
    wav = os.path.join(PET, 'assets', 'sounds', 'footstep.wav')
    check('A14 footstep.wav 在盘上且是合法 WAV（RIFF/WAVE）',
          os.path.isfile(wav) and open(wav, 'rb').read(4) == b'RIFF'
          and open(wav, 'rb').read(12)[8:12] == b'WAVE', wav)


# ============================================================ B 「设置」过滤
def t_settings_filter():
    print('\n[B] 「设置」过滤精确化（原来 `"设置" in title` 过宽）')
    fn = getattr(DI, 'is_windows_settings_window', None)
    check('B1 desktop_interaction 有模块级 is_windows_settings_window', callable(fn), fn)
    check('B2 行为：Windows 设置应用（ApplicationFrameWindow + 「设置」）⇒ True',
          fn('设置', 'ApplicationFrameWindow') is True, None)
    check('B3 行为：英文系统（ApplicationFrameWindow + 「Settings」）⇒ True',
          fn('Settings', 'ApplicationFrameWindow') is True, None)
    check('B4 负控制：浏览器标签页「设置 - Google Chrome」⇒ False',
          fn('设置 - Google Chrome', 'Chrome_WidgetWin_1') is False, None)
    check('B5 负控制：记事本「设置说明.txt」⇒ False',
          fn('设置说明.txt - 记事本', 'Notepad') is False, None)
    check('B6 负控制：别的 UWP 应用（计算器）⇒ False',
          fn('计算器', 'ApplicationFrameWindow') is False, None)
    check('B7 负控制：标题里带「设置」但不是恰为「设置」⇒ False',
          fn('系统设置讨论', 'ApplicationFrameWindow') is False, None)
    fn_body = _func_code(DI_SRC, 'get_all_visible_windows')
    check('B8 源码（剥注释）：get_all_visible_windows 不再用 `"设置" in title` 整串过滤',
          '"设置" in title' not in fn_body and "'设置' in title" not in fn_body, None)
    check('B9 源码：改走 is_windows_settings_window(title, class_name)',
          'is_windows_settings_window(title, class_name)' in fn_body, None)


# ============================================================ C 闸门拒绝无副作用
def t_gate_side_effects():
    print('\n[C] 起跳闸门拒绝不产生副作用（不响 / 不切动画 / 不吃冷却 / 不计数）')
    sj = _func_src(SRC, 'start_jump')
    i_gate = sj.find('_jump_reach_ok')
    i_snd = sj.find('play_jump()')
    i_anim = sj.find('self.change_animation(self._jump_anim_override or "jump_ball"')
    i_time = sj.find('self.last_jump_time = time.time()')
    check('C1 源码：play_jump 排在闸门之后', 0 <= i_gate < i_snd, (i_gate, i_snd))
    check('C2 源码：change_animation(jump_ball) 排在闸门之后',
          0 <= i_gate < i_anim, (i_gate, i_anim))
    check('C3 源码：last_jump_time 赋值排在闸门之后',
          0 <= i_gate < i_time, (i_gate, i_time))

    class _SM(object):
        def __init__(self):
            self.jumps = 0

        def play_jump(self):
            self.jumps += 1

    class _P(object):
        def __init__(self, tx, ty):
            self.floor_manager = None
            self._x, self._y = 500, 500
            self.current_floor = {'type': 'desktop', 'platform_height': 0}
            self.jump_target_floor = None
            self.current_window = None
            self.spatial_pos = {'x': 500, 'y': 500, 'z': 0}
            self.jump_count = 1
            self.max_jumps = 3
            self.needs_rest = False
            self.last_jump_time = 111.0
            self.jump_duration = 1.0
            self.gravity = 900.0
            self.max_speed = 15.0
            self.anims = []
            self.sound_manager = _SM()
            self._tx, self._ty = tx, ty

        def pos(self):
            return QPoint(self._x, self._y)

        def width(self):
            return 136

        def height(self):
            return 71

        def _clamp_pos_to_desktop(self, x, y):
            return (int(x), int(y))

        def change_animation(self, name, *a, **k):
            self.anims.append(name)

        def _motion_eff(self, npc_id=None):
            return {'jump': 1.0, 'run': 1.0, 'accel': 1.0}

        _jump_reach_ok = RalseiPet._jump_reach_ok
        _lock_jump_velocity = RalseiPet._lock_jump_velocity
        _max_run_px_s = RalseiPet._max_run_px_s
        _nominal_move_dt = RalseiPet._nominal_move_dt

    tgt = {'type': 'window', 'platform_height': 5, 'rect': QRect(400, 300, 600, 400),
           'window': {'hwnd': 900, 'title': 'w', 'rect': QRect(400, 300, 600, 400), 'z_order': 1}}

    # 太高（dy=-300 ⇒ vy0=-750 > 700）
    p = _P(500, 200)
    ok1 = RalseiPet.start_jump(p, None, 'bottom', target_floor=tgt, target_pos=QPoint(500, 200))
    check('C4 行为：太高被拒 ⇒ 返回 False 且 is_jumping=False',
          ok1 is False and getattr(p, 'is_jumping', None) is False, (ok1, getattr(p, 'is_jumping', None)))
    check('C5 被拒 ⇒ 没响 jump 音、没切 jump_ball 动画',
          p.sound_manager.jumps == 0 and p.anims == [], (p.sound_manager.jumps, p.anims))
    check('C6 被拒 ⇒ 冷却没被吃（last_jump_time 仍是 111.0）、计数没变（1）、needs_rest 没变',
          p.last_jump_time == 111.0 and p.jump_count == 1 and p.needs_rest is False,
          (p.last_jump_time, p.jump_count, p.needs_rest))

    # 太远（dx=300 > 225 硬上限）
    p2 = _P(800, 500)
    ok2 = RalseiPet.start_jump(p2, None, 'bottom', target_floor=tgt, target_pos=QPoint(800, 500))
    check('C7 行为：太远（dx=300 > 225）被拒 ⇒ 同样无副作用',
          ok2 is False and p2.sound_manager.jumps == 0 and p2.anims == []
          and p2.last_jump_time == 111.0 and p2.jump_count == 1,
          (ok2, p2.sound_manager.jumps, p2.anims, p2.last_jump_time, p2.jump_count))

    # 正控制：合法的一跳 ⇒ 副作用都在
    p3 = _P(590, 500)
    ok3 = RalseiPet.start_jump(p3, None, 'bottom', target_floor=tgt, target_pos=QPoint(590, 500))
    check('C8 正控制：合法跳跃 ⇒ 返回 True、响了 jump 音、切了 jump_ball',
          ok3 is True and p3.sound_manager.jumps == 1 and p3.anims == ['jump_ball'],
          (ok3, p3.sound_manager.jumps, p3.anims))
    check('C9 正控制：合法跳跃 ⇒ 冷却已更新（≠111.0）、计数 +1（1 → 2）',
          p3.last_jump_time != 111.0 and p3.jump_count == 2,
          (p3.last_jump_time != 111.0, p3.jump_count))


# ============================================================ D 自检
def t_selfcheck():
    print('\n[D] 自检')
    for tag, path in (('D1 main.py', MAIN_PY), ('D2 desktop_interaction.py', DI_PY)):
        raw = open(path, 'rb').read()
        check('%s 无 BOM' % tag, not raw.startswith(b'\xef\xbb\xbf'), None)
    names = [n for _ok, n, _d in RESULTS]
    check('D3 判据名无重复', len(names) == len(set(names)), len(names))
    check('D4 判据条数固定（不随环境变）', len(RESULTS) == 35, len(RESULTS))
    _src = _read(__file__)
    _bad = [x + y for x in ('E', 'D') for y in (':/', ':\\')]
    check('D5 零外部盘（不依赖 E/D 盘绝对路径）',
          not any(b in _src for b in _bad), None)


def main():
    t_footstep()
    t_settings_filter()
    t_gate_side_effects()
    t_selfcheck()
    total = len(RESULTS)
    passed = sum(1 for ok, _n, _d in RESULTS if ok)
    print('-' * 68)
    print('第235轮 脚步与楼收尾：%d/%d PASS, %d FAIL' % (passed, total, total - passed))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
