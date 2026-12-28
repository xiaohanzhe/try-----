# -*- coding: utf-8 -*-
r"""check230 —— NPC 行为补全（第230轮）。

用户口径（2026-12-28 逐条裁定）：
  「5，你看着办」（I3 + I9 选这两条）
  「I3这个不是这意思，他们只是在说话的时候会看向对方而不是说一直看着主角，
    那样太诡异了一点吧」
  「13，你看着办」（无 marker 回退最近可见点）

本套件钉六件事：
  A 常量：stand 踱步三参数 + `NPC_FACE_HOLD`；
  B `Body` 的 stand 低频踱步（24s 才动一步 / 14px / 18px·s⁻¹ / 左右交替 / 贴墙换向）；
  C `Body` 的默认朝向回落（`home_facing` / `reset_facing`）；
  D 宿主接线（说话时看向对方 / 转向保持倒计时 / 到期回落 / 结对优先）；
  E 无 marker 回退最近可见点（真实障碍表）；
  F 自检。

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
PLACE_PY = os.path.join(MODS, 'npc_placement.py')
MAIN_PY = os.path.join(PET, 'src', 'main.py')

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
for _p in (PET, os.path.join(PET, 'src'), MODS):
    if _p not in sys.path:
        sys.path.append(_p)

import npc_placement as NP  # noqa: E402
import modules.scene_walk as SWM  # noqa: E402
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


def _stand(x=100.0, y=100.0, box=None, facing='down'):
    return NP.Body('t', scene='s', x=x, y=y, facing=facing,
                   mode=NP.MODE_STAND, box=box)


def _run_until_shuffle(b, cap=400):
    """推进到「真的开始挪步」那一帧（返回帧数；cap 内没动 ⇒ -1）。"""
    for i in range(cap):
        if b.step(0.1):
            return i + 1
        if b.shuffle_target is not None:
            return i + 1
    return -1


# ============================================================ A 常量
def t_const():
    print('\n[A] 常量')
    check('A1 STAND_SHUFFLE_PERIOD == 24.0（低频：24 秒才动一步）',
          NP.STAND_SHUFFLE_PERIOD == 24.0, NP.STAND_SHUFFLE_PERIOD)
    check('A2 STAND_SHUFFLE_PX == 14.0（一步最多 14px）',
          NP.STAND_SHUFFLE_PX == 14.0, NP.STAND_SHUFFLE_PX)
    check('A3 STAND_SHUFFLE_SPEED == 18.0（18px/s，比巡逻 60px/s 慢一档）',
          NP.STAND_SHUFFLE_SPEED == 18.0, NP.STAND_SHUFFLE_SPEED)
    check('A4 RalseiPet.NPC_FACE_HOLD == 6.0（转向保持 6 秒）',
          RalseiPet.NPC_FACE_HOLD == 6.0, RalseiPet.NPC_FACE_HOLD)
    check('A5 三参数都在「低频」量级（PERIOD>10 · PX<=24 · SPEED<60）',
          NP.STAND_SHUFFLE_PERIOD > 10.0 and NP.STAND_SHUFFLE_PX <= 24.0
          and NP.STAND_SHUFFLE_SPEED < 60.0,
          (NP.STAND_SHUFFLE_PERIOD, NP.STAND_SHUFFLE_PX, NP.STAND_SHUFFLE_SPEED))
    slots = NP.Body.__slots__
    check('A6 Body.__slots__ 含 home_facing/shuffle_t/shuffle_target/shuffle_dir',
          all(k in slots for k in ('home_facing', 'shuffle_t', 'shuffle_target', 'shuffle_dir')),
          slots)


# ============================================================ B stand 低频踱步
def t_shuffle():
    print('\n[B] stand 低频踱步')
    box = NP.WanderBox(320, 240)
    b = _stand(box=box)
    r = b.step(0.1)
    check('B1 单帧 step(0.1) 返回 False 且位置不变（老锁 check56 的语义仍在）',
          r is False and b.x == 100.0 and b.y == 100.0, (r, b.x))
    for _ in range(238):
        b.step(0.1)
    check('B2 23.9 秒内一动不动（shuffle_target 仍为 None）',
          b.x == 100.0 and b.shuffle_target is None, (b.x, b.shuffle_target))
    n = _run_until_shuffle(b, cap=5)
    check('B3 到 24 秒才触发（第 240 帧前后，误差 <= 2 帧）',
          n in (1, 2), n)
    check('B4 触发帧就真的动了（x 变了、shuffle_target 非 None）',
          b.x != 100.0 and b.shuffle_target is not None, (b.x, b.shuffle_target))
    check('B5 走动方向朝右（facing == right）', b.facing == 'right', b.facing)
    for _ in range(6):
        b.step(0.1)
    check('B6 7 帧（0.7s）还没到点（14px / 18px·s⁻¹ ≈ 0.78s）',
          b.x < 114.0 and b.shuffle_target is not None, (b.x, b.shuffle_target))
    b.step(0.1)
    check('B7 第 8 帧精确落到 xstart + 14（_movetowards 精确落点）',
          b.x == 114.0, b.x)
    check('B8 到点后 shuffle_target 归 None（继续站着）',
          b.shuffle_target is None, b.shuffle_target)
    r2 = b.step(0.1)
    check('B9 到点后再 step 不动（返回 False）', r2 is False and b.x == 114.0, (r2, b.x))

    # 左右交替
    b2 = _stand(box=box)
    _run_until_shuffle(b2)
    for _ in range(10):
        b2.step(0.1)
    x1 = b2.x
    _run_until_shuffle(b2)
    for _ in range(10):
        b2.step(0.1)
    check('B10 下一步方向相反（左右交替，回到 xstart）',
          x1 == 114.0 and b2.x == 100.0 and b2.facing == 'left', (x1, b2.x, b2.facing))

    # 贴墙换向
    b3 = _stand(x=box.x1, box=box)
    _run_until_shuffle(b3)
    for _ in range(10):
        b3.step(0.1)
    check('B11 贴右墙 ⇒ 只往左挪（x == x1 - 14，facing left）',
          b3.x == box.x1 - 14.0 and b3.facing == 'left', (b3.x, box.x1, b3.facing))
    b4 = _stand(x=box.x0, box=box)
    _run_until_shuffle(b4)
    for _ in range(10):
        b4.step(0.1)
    check('B12 贴左墙 ⇒ 只往右挪（x == x0 + 14，facing right）',
          b4.x == box.x0 + 14.0 and b4.facing == 'right', (b4.x, box.x0, b4.facing))

    # 无 box（未知房间）也能踱步，不抛
    b5 = _stand(box=None)
    n5 = _run_until_shuffle(b5)
    for _ in range(10):
        b5.step(0.1)
    check('B13 无 box（未知房间）也能踱步、不抛', n5 > 0 and b5.x == 114.0, (n5, b5.x))

    # 非法 dt 仍返回 False
    b6 = _stand(box=box)
    check('B14 非法 dt（0 / -1 / 字符串）仍返回 False',
          b6.step(0.0) is False and b6.step(-1.0) is False and b6.step('x') is False,
          (b6.shuffle_t, b6.x))
    src = _func_src(_read(PLACE_PY), '_step_stand')
    check('B15 _step_stand 按 dt 累加、不用墙钟（源码不含 time）',
          'shuffle_t += dt' in src and 'time' not in src, None)


# ============================================================ C 默认朝向回落
def t_home_facing():
    print('\n[C] 默认朝向回落')
    b = _stand(facing='left')
    check('C1 home_facing == 初始 facing', b.home_facing == 'left', b.home_facing)
    check('C2 facing == home_facing ⇒ reset_facing() 返回 False',
          b.reset_facing() is False, b.facing)
    b.facing = 'right'
    check('C3 改了 facing ⇒ reset_facing() 返回 True 且回到 home_facing',
          b.reset_facing() is True and b.facing == 'left', b.facing)
    b2 = _stand(box=NP.WanderBox(320, 240))
    _run_until_shuffle(b2)
    for _ in range(10):
        b2.step(0.1)
    check('C4 踱步改了 facing 但 home_facing 不变（仍是 down）',
          b2.facing == 'right' and b2.home_facing == 'down', (b2.facing, b2.home_facing))
    p = NP.Body('p', scene='s', x=100.0, y=100.0, facing='up',
                mode=NP.MODE_PATROL, speed=60.0, offset=40.0, box=NP.WanderBox(320, 240))
    check('C5 patrol / pace 的 home_facing 也是初始 facing',
          p.home_facing == 'up', p.home_facing)


# ============================================================ D 宿主接线
def _host(bodies, hold=None):
    h = types.SimpleNamespace()
    h.npc_bodies = bodies
    h.npc_placement = None
    h._npc_face_hold = {} if hold is None else hold
    h._npc_face_actor = lambda nid, face: RalseiPet._npc_face_actor(h, nid, face)
    return h


def t_host():
    print('\n[D] 宿主接线')
    h = _host({'a': _stand()})
    ok = RalseiPet._npc_face_actor(h, 'a', 'right')
    check('D1 _npc_face_actor 成功 ⇒ 写 _npc_face_hold[npc_id] == NPC_FACE_HOLD',
          ok is True and h._npc_face_hold.get('a') == 6.0, h._npc_face_hold)
    h2 = _host({})
    ok2 = RalseiPet._npc_face_actor(h2, 'nobody', 'right')
    check('D2 无 body ⇒ 返回 False 且不写 hold',
          ok2 is False and h2._npc_face_hold == {}, h2._npc_face_hold)

    h3 = _host({'a': _stand(x=0.0, y=0.0), 'b': _stand(x=100.0, y=0.0)})
    r3 = RalseiPet._npc_face_pair(h3, 'a', 'b')
    check('D3 说话时看向对方（水平）：a 看右、b 看左',
          r3 is True and h3.npc_bodies['a'].facing == 'right'
          and h3.npc_bodies['b'].facing == 'left',
          (h3.npc_bodies['a'].facing, h3.npc_bodies['b'].facing))
    h4 = _host({'a': _stand(x=0.0, y=0.0), 'b': _stand(x=0.0, y=100.0)})
    r4 = RalseiPet._npc_face_pair(h4, 'a', 'b')
    check('D4 说话时看向对方（竖直）：a 看下、b 看上',
          r4 is True and h4.npc_bodies['a'].facing == 'down'
          and h4.npc_bodies['b'].facing == 'up',
          (h4.npc_bodies['a'].facing, h4.npc_bodies['b'].facing))
    h5 = _host({'a': _stand(x=50.0, y=50.0), 'b': _stand(x=50.0, y=50.0)})
    r5 = RalseiPet._npc_face_pair(h5, 'a', 'b')
    check('D5 两人重合 ⇒ 返回 False 且朝向不变（不编朝向）',
          r5 is False and h5.npc_bodies['a'].facing == 'down'
          and h5.npc_bodies['b'].facing == 'down', r5)
    h6 = _host({'a': _stand()})
    check('D6 缺一人 ⇒ 返回 False', RalseiPet._npc_face_pair(h6, 'a', 'b') is False)
    check('D7 _npc_face_pair 给两人都写 hold',
          h3._npc_face_hold.get('a') == 6.0 and h3._npc_face_hold.get('b') == 6.0,
          h3._npc_face_hold)

    h7 = _host({'a': _stand()})
    RalseiPet._npc_face_actor(h7, 'a', 'right')
    RalseiPet.npc_placement_tick(h7, 0.1)
    check('D8 npc_placement_tick 按 dt 递减 hold（6.0 → 5.9）',
          abs(h7._npc_face_hold.get('a', 0.0) - 5.9) < 1e-9, h7._npc_face_hold)
    moved = set()
    for _ in range(70):
        moved |= set(RalseiPet.npc_placement_tick(h7, 0.1) or ())
    check('D9 到期 ⇒ facing 回落 home_facing 且 nid 进 moved',
          h7.npc_bodies['a'].facing == 'down' and 'a' in moved,
          (h7.npc_bodies['a'].facing, sorted(moved)))
    check('D10 到期后 hold 表里那条被删', 'a' not in h7._npc_face_hold, h7._npc_face_hold)

    tick_src = _func_src(_read(MAIN_PY), 'npc_placement_tick')
    i_bond = tick_src.find('bond.resolve')
    i_reset = tick_src.find('reset_facing')
    check('D11 回落排在结对之后（bond.resolve < reset_facing）',
          i_bond >= 0 and i_reset > i_bond, (i_bond, i_reset))

    src = _read(MAIN_PY)
    plain = _func_src(src, '_npc_life_speak_plain')
    mainf = _func_src(src, '_npc_life_speak_main')
    check('D12 AST：两条说话路径都调 _npc_face_pair',
          '_npc_face_pair' in plain and '_npc_face_pair' in mainf,
          ('_npc_face_pair' in plain, '_npc_face_pair' in mainf))
    fa = _func_src(src, '_npc_face_actor')
    check('D13 AST：_npc_face_actor 写 _npc_face_hold',
          '_npc_face_hold' in fa, None)
    check('D14 AST：npc_placement_tick 调 reset_facing', 'reset_facing' in tick_src, None)


# ============================================================ E 无 marker 回退
def t_nearest():
    print('\n[E] 无 marker 回退最近可见点')
    fn = getattr(MAIN, '_npc_nearest_visible_point', None)
    check('E1 模块级函数 _npc_nearest_visible_point 存在（轻宿主桩也能调）',
          callable(fn), fn)
    box = NP.WanderBox(640, 480)
    cx, cy = box.w / 2.0, box.h / 2.0
    p = fn('s', None, box)
    check('E2 entry 为 None ⇒ 回几何中心', p == (cx, cy), p)
    p2 = fn('s', {'chapter_id': 'desktop', 'original_room_id': -1}, box)
    check('E3 非 ch 场景（desktop）⇒ 回几何中心', p2 == (cx, cy), p2)
    p3 = fn('s', {'chapter_id': 'ch1', 'original_room_id': 99999}, box)
    check('E4 读不到障碍表（无该房间）⇒ 回几何中心', p3 == (cx, cy), p3)

    book = NP.load_placement()
    idx = None
    try:
        import scene_system as SS
        idx = SS.load_index()
    except Exception:
        idx = None
    scenes = (idx or {}).get('scenes') or {}
    blocked = []
    free = []
    for sid, ent in scenes.items():
        if not isinstance(ent, dict):
            continue
        ch = ent.get('chapter_id')
        rid = ent.get('original_room_id')
        if not (isinstance(ch, str) and ch.startswith('ch') and isinstance(rid, int) and rid >= 0):
            continue
        obs = SWM.room_obstacles(int(ch[2:]), rid)
        if not obs:
            continue
        bx = book.box_in_scene(sid, rid)
        if bx is None:
            continue
        if SWM.blocks_at(obs, bx.w / 2.0, bx.h / 2.0):
            blocked.append((sid, ent, bx, obs))
        else:
            free.append((sid, ent, bx, obs))
    check('E5 真实数据：有障碍的房间 >= 100 且其中中心被挡的 >= 10',
          len(blocked) + len(free) >= 100 and len(blocked) >= 10,
          (len(blocked), len(free)))
    if blocked:
        sid, ent, bx, obs = blocked[0]
        px, py = fn(sid, ent, bx)
        check('E6 中心被挡 ⇒ 返回点 != 几何中心',
              (px, py) != (bx.w / 2.0, bx.h / 2.0), (px, py))
        check('E7 返回点不被障碍挡住（blocks_at == False）',
              SWM.blocks_at(obs, px, py) is False, (px, py))
        check('E8 返回点在活动盒内', bx.contains(px, py) is True, (px, py, bx))
    else:
        check('E6 中心被挡 ⇒ 返回点 != 几何中心', False, 'no blocked room')
        check('E7 返回点不被障碍挡住（blocks_at == False）', False, 'no blocked room')
        check('E8 返回点在活动盒内', False, 'no blocked room')
    if free:
        sid, ent, bx, obs = free[0]
        px, py = fn(sid, ent, bx)
        check('E9 中心没被挡 ⇒ 原样返回几何中心',
              (px, py) == (bx.w / 2.0, bx.h / 2.0), (px, py))
    else:
        check('E9 中心没被挡 ⇒ 原样返回几何中心', False, 'no free room')

    # 全挡 ⇒ 回几何中心（能力降级，不编坐标）
    orig = SWM.room_obstacles
    try:
        SWM.room_obstacles = lambda ch, rid, *a, **k: [(0, 0, 4000, 4000, 'wall')]
        px, py = fn('s', {'chapter_id': 'ch1', 'original_room_id': 2}, box)
    finally:
        SWM.room_obstacles = orig
    check('E10 整间房都被挡 ⇒ 回几何中心（不编坐标）', (px, py) == (cx, cy), (px, py))

    # 全量：中心被挡的每一间都能找到可站点
    bad = 0
    for sid, ent, bx, obs in blocked:
        px, py = fn(sid, ent, bx)
        if SWM.blocks_at(obs, px, py) or not bx.contains(px, py):
            bad += 1
    check('E11 全量：中心被挡的房间全部找到可站点（0 失败）', bad == 0, (bad, len(blocked)))

    src = _read(MAIN_PY)
    pv = _func_src(src, '_npc_place_visitors')
    check('E12 AST：_npc_place_visitors 的 else 分支调 _npc_nearest_visible_point',
          '_npc_nearest_visible_point(' in pv and 'scene_id, entry, box' in pv, None)
    check('E13 AST：_npc_place_visitors 不再直接落 box.w / 2.0',
          'box.w / 2.0' not in pv, None)


# ============================================================ F 自检
def t_selfcheck():
    print('\n[F] 自检')
    raw = open(PLACE_PY, 'rb').read()
    check('F1 npc_placement.py 无 BOM', not raw.startswith(b'\xef\xbb\xbf'), None)
    names = [n for _ok, n, _d in RESULTS]
    check('F2 判据名无重复', len(names) == len(set(names)), len(names))
    check('F3 判据条数固定（不随环境变）', len(RESULTS) == 55, len(RESULTS))
    _src = _read(__file__)
    _bad = [x + y for x in ('E', 'D') for y in (':/', ':\\')]
    check('F4 零外部盘（不依赖 E/D 盘绝对路径）',
          not any(b in _src for b in _bad), None)


def main():
    t_const()
    t_shuffle()
    t_home_facing()
    t_host()
    t_nearest()
    t_selfcheck()
    total = len(RESULTS)
    passed = sum(1 for ok, _n, _d in RESULTS if ok)
    print('-' * 68)
    print('第230轮 NPC 行为补全：%d/%d PASS, %d FAIL' % (passed, total, total - passed))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
