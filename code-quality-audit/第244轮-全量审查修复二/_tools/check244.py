# -*- coding: utf-8 -*-
r"""check244 —— 全量审查后的第二批 bug 修复（第244轮，全部在 main.py）。

1. `_npc_scene_of` 无参调 `_npc_scene_roster()`（要 scene_id、返 list）⇒ 恒 None；改走 `_npc_roam_scene_of`
2. `npc_placement_tick` 里 `bond.resolve(ba.pos, bb.pos, ...)` 传的是绑定方法 ⇒ 结对永远不动
3. `_npc_anchor_pos` 房间分支返回 `b.pos`（绑定方法）而不是坐标
4. `_npc_body_center` 读 Body 上不存在的 `center` / `rect` ⇒ 恒 None（【你周围】永远空）
5. `_npc_life_gate` 读从不写入的宿主属性 `_ai_inflight` / `is_dragging` ⇒ 让路闸形同虚设
6. `_on_scene_switched_npc` 在 board 为 None 时整钩子 return ⇒ 连 `_npc_seed_bodies` 都跳过
7. 差事被门控作废（dropped）漏 `roam.drop` ⇒ 人被钉在去不了的场景里
8. `_npc_interact_actor_room_xy` 灵魂不可见时直接 return None（docstring 说用桌宠本身）
9. `_floor_entry_plan` 落点把"中心"当"左上角"填 ⇒ 整只偏半个身宽（桌面 + 四条边）
10. `DESKTOP_PARTY_OFFSETS` 3 元组 + `(i+1)%3` ⇒ 第 3 个跟随者落在 0.0（与桌宠重叠）

★ 零网络、零外部盘、零 Qt 构造（FloorManager 只建几何，不建窗口）。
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
import floor_manager as FM  # noqa: E402
import npc_placement as NP  # noqa: E402
import main as MAIN  # noqa: E402
from main import RalseiPet  # noqa: E402

RESULTS = []
PET_W, PET_H = 110, 110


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


def _mk_window(hwnd, x, y, w, h, z):
    return {'hwnd': hwnd, 'title': 'w', 'class_name': 'C',
            'rect': QRect(x, y, w, h), 'z_order': z}


def _fm_with(windows):
    fm = FM.FloorManager(parent=None)
    fm.underlying_windows = list(windows)
    fm.desktop_floor['rect'] = QRect(0, 0, 1920, 1080)
    fm._generate_floors()
    return fm


class _PlanStub(object):
    """只装 `_floor_entry_plan` → `_visible_landing` 用到的。"""

    def __init__(self, w=PET_W, h=PET_H):
        self._w, self._h = w, h

    def width(self):
        return self._w

    def height(self):
        return self._h

    def _visible_landing(self, fm, floor, pos):
        return RalseiPet._visible_landing(self, fm, floor, pos)

    def _floor_entry_plan(self, fm, floor, ralsei_rect, cur_floor=None):
        return RalseiPet._floor_entry_plan(self, fm, floor, ralsei_rect, cur_floor)


# ============================================================ A `_npc_scene_of`
def t_scene_of():
    print('\n[A] `_npc_scene_of` 委托 `_npc_roam_scene_of`')
    code = _func_code(SRC, '_npc_scene_of').replace(' ', '')
    check('A1 源码：走 `_npc_roam_scene_of`、不再无参调 `_npc_scene_roster`',
          '_npc_roam_scene_of' in code and 'self._npc_scene_roster' not in code, None)

    class _P(object):
        _npc_scene_of = RalseiPet._npc_scene_of

        def _npc_roam_scene_of(self, npc_id):
            return 'ch1.castle_town.cafe' if npc_id == 'susie' else None

    check('A2 行为：委托给 `_npc_roam_scene_of`（正/负成对）',
          RalseiPet._npc_scene_of(_P(), 'susie') == 'ch1.castle_town.cafe'
          and RalseiPet._npc_scene_of(_P(), 'nobody') is None, None)

    class _Roam(object):
        def resident_of(self, nid):
            return 'ch1.dark.castle' if nid == 'susie' else None

    class _Book(object):
        def scene_of(self, nid):
            return 'ch1.light.home' if nid == 'kris' else None

    class _P2(object):
        _npc_scene_of = RalseiPet._npc_scene_of
        _npc_roam_scene_of = RalseiPet._npc_roam_scene_of

        def __init__(self):
            self.npc_roam = _Roam()
            self.npc_placement = _Book()

    p2 = _P2()
    check('A3 真跑 `_npc_roam_scene_of`：驻留优先（susie）、回落 book（kris）',
          RalseiPet._npc_scene_of(p2, 'susie') == 'ch1.dark.castle'
          and RalseiPet._npc_scene_of(p2, 'kris') == 'ch1.light.home', None)

    class _P3(object):
        _npc_scene_of = RalseiPet._npc_scene_of

    try:
        got = RalseiPet._npc_scene_of(_P3(), 'susie')
        ok3 = got is None
    except Exception as e:                            # noqa: BLE001
        ok3, got = False, e
    check('A4 负控制：宿主没有 `_npc_roam_scene_of`（轻桩）⇒ 返 None 不炸', ok3, got)


# ============================================================ B 结对 resolve
def t_bond():
    print('\n[B] `npc_placement_tick`：`bond.resolve(ba.pos(), bb.pos(), ...)`')
    code = _func_code(SRC, 'npc_placement_tick').replace(' ', '')
    check('B1 源码：传给 resolve 的是 `ba.pos(),bb.pos()`（不是绑定方法）',
          'bond.resolve(ba.pos(),bb.pos(),dt' in code, None)

    ba = NP.Body('a', scene='ch1.x', x=0.0, y=0.0, facing=NP.FACE_DOWN,
                 mode=NP.MODE_STAND)
    bb = NP.Body('b', scene='ch1.x', x=200.0, y=0.0, facing=NP.FACE_DOWN,
                 mode=NP.MODE_STAND)
    bond = NP.Bond('a', 'b', meet=NP.MEET_APPROACH, gap=50.0)

    class _Book(object):
        bonds = [bond]

    class _Pet(object):
        def __init__(self):
            self.npc_bodies = {'a': ba, 'b': bb}
            self.npc_placement = _Book()

    pet = _Pet()
    RalseiPet.npc_placement_tick(pet, 0.1)
    check('B2 行为：approach 结对真的走近了（a.x 变大 / b.x 变小）',
          ba.x > 0.0 and bb.x < 200.0, (ba.x, bb.x))
    check('B3 行为：朝向也被结对接管（a 朝右 / b 朝左）',
          ba.facing == 'right' and bb.facing == 'left',
          (ba.facing, bb.facing))

    try:
        bond.resolve(ba.pos, bb.pos, 0.1, speed=NP.BOND_APPROACH_SPEED)
        ok4 = False
    except TypeError:
        ok4 = True
    except Exception:                                 # noqa: BLE001
        ok4 = False
    check('B4 负控制：直接传 `ba.pos`（绑定方法）给 resolve ⇒ TypeError（原 bug 实证）',
          ok4, None)


# ============================================================ C `_npc_anchor_pos`
def t_anchor():
    print('\n[C] `_npc_anchor_pos` 房间分支调 `b.pos()`')
    code = _func_code(SRC, '_npc_anchor_pos').replace(' ', '')
    check('C1 源码：不再返回 `b.pos`（绑定方法），改为调用 `pos()`',
          'b.posif' not in code and '_p()ifcallable(_p)' in code, None)

    class _P(object):
        _npc_anchor_pos = RalseiPet._npc_anchor_pos
        _npc_bodies_scene = 'ch1.castle_town.x'

        def __init__(self, bodies):
            self.npc_bodies = bodies

        def _npc_anchor_id(self):
            return 'kris'

    b = NP.Body('kris', scene='ch1.x', x=123.0, y=45.0)
    got = RalseiPet._npc_anchor_pos(_P({'kris': b}))
    check('C2 行为：真 Body ⇒ (123.0, 45.0)（不是绑定方法）',
          isinstance(got, tuple) and len(got) == 2
          and abs(got[0] - 123.0) < 1e-6 and abs(got[1] - 45.0) < 1e-6, got)

    class _Duck(object):
        x = 7.0
        y = 8.0

    got2 = RalseiPet._npc_anchor_pos(_P({'kris': _Duck()}))
    check('C3 行为：兜底（没有 pos 方法、只有 x/y 属性）⇒ (7.0, 8.0)',
          abs(got2[0] - 7.0) < 1e-6 and abs(got2[1] - 8.0) < 1e-6, got2)

    got3 = RalseiPet._npc_anchor_pos(_P({}))
    check('C4 行为：锚不在场 ⇒ (0.0, 0.0)', got3 == (0.0, 0.0), got3)

    class _PDesk(object):
        _npc_anchor_pos = RalseiPet._npc_anchor_pos
        _npc_bodies_scene = 'desktop'

        def x(self):
            return 400.0

        def y(self):
            return 300.0

        def width(self):
            return 100

        def height(self):
            return 50

    got4 = RalseiPet._npc_anchor_pos(_PDesk())
    check('C5 负控制（桌面分支没被改坏）：窗口中心 (450.0, 325.0)',
          got4 == (450.0, 325.0), got4)


# ============================================================ D `_npc_body_center`
def t_body_center():
    print('\n[D] `_npc_body_center` 读 `pos()`')
    code = _func_code(SRC, '_npc_body_center').replace(' ', '')
    check('D1 源码：不再 getattr `center` / `rect`，改读 `pos`',
          "getattr(b,'center'" not in code and "getattr(b,'rect'" not in code
          and "getattr(b,'pos'" in code, None)

    class _P(object):
        _npc_body_center = RalseiPet._npc_body_center
        _npc_relative_positions = RalseiPet._npc_relative_positions

        def __init__(self, bodies):
            self.npc_bodies = bodies

    b1 = NP.Body('a', scene='ch1.x', x=77.0, y=88.0)
    b2 = NP.Body('b', scene='ch1.x', x=177.0, y=68.0)
    p = _P({'a': b1, 'b': b2})
    got = RalseiPet._npc_body_center(p, 'a')
    check('D2 行为：真 Body ⇒ (77.0, 88.0)', got == (77.0, 88.0), got)

    check('D3 负控制：不在场 / 空表 ⇒ None',
          RalseiPet._npc_body_center(p, 'zzz') is None
          and RalseiPet._npc_body_center(_P({}), 'a') is None, None)

    rel = RalseiPet._npc_relative_positions(p, 'a', ['b'])
    check('D4 行为：`_npc_relative_positions` 现在真能算出偏移 (100.0, -20.0)',
          rel == {'b': (100.0, -20.0)}, rel)


# ============================================================ E `_npc_life_gate`
def t_gate():
    print('\n[E] `_npc_life_gate` 读真实状态位')
    code = _func_code(SRC, '_npc_life_gate').replace(' ', '')
    check('E1 源码：也看 `dialogue_ui._ai_inflight`',
          "getattr(self,'dialogue_ui',None)" in code
          and "'_ai_inflight'" in code, None)
    check('E2 源码：拖拽位读 `is_dragging_mouse` / `_is_being_dragged`',
          "'is_dragging_mouse'" in code and "'_is_being_dragged'" in code, None)

    class _Dui(object):
        def __init__(self):
            self._ai_inflight = False

    class _P(object):
        NPC_LIFE_ENABLED = True
        _npc_life_gate = RalseiPet._npc_life_gate

        def __init__(self):
            self._npc_talking = None
            self._event_speaking = False
            self._busy = False
            self.is_sleeping = False
            self.dialogue_ui = _Dui()

    p = _P()
    check('E3 行为：空闲 ⇒ True', RalseiPet._npc_life_gate(p) is True, None)

    p.dialogue_ui._ai_inflight = True
    g_ai = RalseiPet._npc_life_gate(p)
    p.dialogue_ui._ai_inflight = False
    check('E4 行为：模型忙（dialogue_ui._ai_inflight）⇒ False', g_ai is False, g_ai)

    p.is_dragging_mouse = True
    g_drag = RalseiPet._npc_life_gate(p)
    p.is_dragging_mouse = False
    p._is_being_dragged = True
    g_drag2 = RalseiPet._npc_life_gate(p)
    p._is_being_dragged = False
    check('E5 行为：正在拖拽（两种真位）⇒ False',
          g_drag is False and g_drag2 is False, (g_drag, g_drag2))

    p._npc_talking = 'susie'
    g_talk = RalseiPet._npc_life_gate(p)
    p._npc_talking = None
    check('E6 负控制（原有条件没被改坏）：正跟用户说话 ⇒ False',
          g_talk is False and RalseiPet._npc_life_gate(p) is True, g_talk)


# ============================================================ F `_on_scene_switched_npc`
def t_switch():
    print('\n[F] `_on_scene_switched_npc`：board 为 None 也要重建站位')
    code = _func_code(SRC, '_on_scene_switched_npc').replace(' ', '')
    check('F1 源码：不再 `board is None or registry is None` 一起 return',
          'ifboardisNoneorself.npc_registryisNone' not in code
          and 'ifself.npc_registryisNone:' in code, None)

    class _P(object):
        _on_scene_switched_npc = RalseiPet._on_scene_switched_npc

        def __init__(self, board, registry):
            self.npc_followers = board
            self.npc_registry = registry
            self._npc_invited = []
            self.seeded = []

        def _current_world(self):
            return 'dark'

        def _npc_carried_ids(self):
            return []

        def _npc_seed_bodies(self, sid):
            self.seeded.append(sid)

    p = _P(None, {})
    RalseiPet._on_scene_switched_npc(p, 'ch1.dark.castle', None)
    check('F2 行为：board=None + 有注册表 ⇒ 仍跑 `_npc_seed_bodies(scene_id)`',
          p.seeded == ['ch1.dark.castle'], p.seeded)

    p2 = _P(None, None)
    RalseiPet._on_scene_switched_npc(p2, 'ch1.dark.castle', None)
    check('F3 负控制：注册表也没有 ⇒ 不重建（早退仍在）', p2.seeded == [], p2.seeded)

    class _Board(object):
        def __init__(self):
            self.ticks = []

        def tick(self, world, scene_id=None, carried_ids=None):
            self.ticks.append((world, scene_id))
            return []

        def is_following(self, nid):
            return True

    class _P4(_P):
        def __init__(self, board, registry):
            _P.__init__(self, board, registry)
            self._npc_invited = ['susie']
            self.decided = []

        def npc_follow_decide(self, nid, dist=None):
            self.decided.append(nid)

    bd = _Board()
    p4 = _P4(bd, {})
    RalseiPet._on_scene_switched_npc(p4, 'ch1.dark.castle', None)
    check('F4 行为：board 在场 ⇒ tick 照跑、已跟随的人不再问（decided 空）',
          bd.ticks == [('dark', 'ch1.dark.castle')] and p4.decided == []
          and p4.seeded == ['ch1.dark.castle'], (bd.ticks, p4.decided, p4.seeded))


# ============================================================ G 差事 dropped
def t_errand():
    print('\n[G] `_npc_errand_tick`：dropped 也 `roam.drop`')
    ec = _func_code(SRC, '_npc_errand_tick').replace(' ', '')
    i0 = ec.find('fornid,dest,_whyindropped:')
    i1 = ec.find('fornid,errin', i0) if i0 >= 0 else -1
    blk = ec[i0:i1] if (i0 >= 0 and i1 > i0) else ''
    check('G1 源码：dropped 块里 `roam.drop(nid)` 在 `_npc_errand_note` 之前',
          bool(blk) and 'roam.drop(nid)' in blk
          and blk.find('roam.drop(nid)') < blk.find('_npc_errand_note('), blk[:120])

    class _Board(object):
        enabled = True

        def __init__(self, ok):
            self.ok = ok
            self.aborted = []

        def step(self, now):
            return {'arrived': [], 'finished': []}

        def working_positions(self):
            return [('susie', 'ch1.dark.castle')]

        def working_of(self, nid):
            return None

        def abort(self, nid):
            self.aborted.append(nid)

    class _Roam(object):
        def __init__(self):
            self.puts = []
            self.drops = []

        def put(self, *a, **k):
            self.puts.append(a)

        def get(self, nid):
            return None

        def drop(self, nid):
            self.drops.append(nid)

    class _Pet(object):
        NPC_ERRAND_ENABLED = True
        _npc_errand_tick = RalseiPet._npc_errand_tick

        def __init__(self, ok):
            self.npc_errand = _Board(ok)
            self.npc_roam = _Roam()
            self.notes = []
            self.seeded = []
            self._ok = ok

        def _npc_errand_gate(self, nid, dest):
            return (True, '') if self._ok else (False, '进不去')

        def _npc_errand_note(self, nid, text):
            self.notes.append((nid, text))

        def _npc_seed_bodies(self, sid):
            self.seeded.append(sid)

        def _npc_scene_id(self):
            return 'ch1.dark.castle'

        def _npc_plan_save(self, *a, **k):
            pass

        def _npc_errand_save(self, *a, **k):
            pass

    p = _Pet(False)
    p._npc_errand_tick(100.0)
    check('G2 行为：被门控作废 ⇒ roam.drop 调了、abort 调了、记了"去不了"',
          p.npc_roam.drops == ['susie'] and p.npc_errand.aborted == ['susie']
          and len(p.notes) == 1 and '去不了' in p.notes[0][1],
          (p.npc_roam.drops, p.npc_errand.aborted, p.notes))

    p2 = _Pet(True)
    p2._npc_errand_tick(100.0)
    check('G3 负控制：门控放行 ⇒ 照常 put、不 drop（没多撤）',
          len(p2.npc_roam.puts) >= 1 and p2.npc_roam.drops == []
          and p2.npc_errand.aborted == [],
          (p2.npc_roam.puts, p2.npc_roam.drops))


# ============================================================ H 交互发起者坐标
def t_actor_xy():
    print('\n[H] `_npc_interact_actor_room_xy`：灵魂不可见 ⇒ 退回桌宠本身')
    code = _func_code(SRC, '_npc_interact_actor_room_xy').replace(' ', '')
    check('H1 源码：两处 `screen_to_room`（灵魂 + 桌宠兜底）',
          code.count('soul_entity_mod.screen_to_room(') == 2
          and 'p.x()+w/2.0' in code, code.count('soul_entity_mod.screen_to_room('))

    class _Soul(object):
        class state(object):
            @staticmethod
            def center():
                return (100.0, 200.0)

    class _P(object):
        _npc_interact_actor_room_xy = RalseiPet._npc_interact_actor_room_xy

        def __init__(self, visible, room=(0.0, 0.0, 640.0, 480.0)):
            self.soul = _Soul() if visible else None
            self._visible = visible
            self._room = room

        def _soul_visible(self):
            return self._visible

        def _soul_room_rect(self):
            return self._room

        def _virtual_screen_size(self):
            return (1920.0, 1080.0)

        def width(self):
            return 100

        def height(self):
            return 100

        def pos(self):
            return QPoint(500, 300)

    p = _P(False)
    got = RalseiPet._npc_interact_actor_room_xy(p)
    exp = (640.0 * 550.0 / 1920.0, 480.0 * 350.0 / 1080.0)
    check('H2 行为：灵魂不可见 ⇒ 用桌宠窗口中心映射进房间',
          got is not None and abs(got[0] - exp[0]) < 1e-6
          and abs(got[1] - exp[1]) < 1e-6, (got, exp))

    p2 = _P(True)
    got2 = RalseiPet._npc_interact_actor_room_xy(p2)
    exp2 = (640.0 * 100.0 / 1920.0, 480.0 * 200.0 / 1080.0)
    check('H3 负控制：灵魂可见时仍优先用灵魂',
          got2 is not None and abs(got2[0] - exp2[0]) < 1e-6
          and abs(got2[1] - exp2[1]) < 1e-6, (got2, exp2))

    try:
        got3 = RalseiPet._npc_interact_actor_room_xy(_P(False, room=None))
        ok4 = got3 is None
    except Exception as e:                            # noqa: BLE001
        ok4, got3 = False, e
    check('H4 负控制：拿不到房间矩形 ⇒ None 不炸', ok4, got3)


# ============================================================ I 落点左上角
def t_landing():
    print('\n[I] `_floor_entry_plan`：落点 = 左上角（中心 − 半身）')
    stub = _PlanStub()

    # I1 桌面分支：站在 301 底边探出（gap = -10）⇒ 落回桌面
    fm5 = _fm_with([_mk_window(301, 100, 200, 800, 400, 0)])
    f301 = fm5.get_floor_by_window(301)
    pl = stub._floor_entry_plan(fm5, fm5.desktop_floor,
                                QRect(400, 480, PET_W, PET_H), f301)
    check('I1 桌面分支：land.x = left() = 400（不是中心 455），y = slab.bottom()+20',
          pl is not None and pl[0] == 'down' and pl[1] == QPoint(400, 619),
          None if pl is None else (pl[0], pl[1].x(), pl[1].y()))

    # I2 从下方进（edge="top"）：中心 x = 560 ⇒ 左上角 x = 505
    fm2 = _fm_with([_mk_window(103, 300, 100, 600, 400, 1)])
    f103 = fm2.get_floor_by_window(103)
    pl2 = stub._floor_entry_plan(fm2, f103, QRect(505, 505, PET_W, PET_H),
                                 fm2.desktop_floor)
    check('I2 top 边：land = (505, 379)（原 (560, 379) 偏右半个身宽）',
          pl2 is not None and pl2[0] == 'top' and pl2[1] == QPoint(505, 379),
          None if pl2 is None else (pl2[0], pl2[1].x(), pl2[1].y()))

    # I3 从左边进（edge="left"）：中心 y = 455 ⇒ 左上角 y = 400
    fm3 = _fm_with([_mk_window(901, 400, 300, 600, 400, 0)])
    f901 = fm3.get_floor_by_window(901)
    pl3 = stub._floor_entry_plan(fm3, f901, QRect(260, 400, PET_W, PET_H),
                                 fm3.desktop_floor)
    check('I3 left 边：land = (410, 400)（原 (410, 455) 偏下半个身宽）',
          pl3 is not None and pl3[0] == 'left' and pl3[1] == QPoint(410, 400),
          None if pl3 is None else (pl3[0], pl3[1].x(), pl3[1].y()))

    # I4 从右边进（edge="right"）
    pl4 = stub._floor_entry_plan(fm3, f901, QRect(1030, 400, PET_W, PET_H),
                                 fm3.desktop_floor)
    check('I4 right 边：land = (879, 400)（x 口径不变 = right()-w-10，y 改左上角）',
          pl4 is not None and pl4[0] == 'right' and pl4[1] == QPoint(879, 400),
          None if pl4 is None else (pl4[0], pl4[1].x(), pl4[1].y()))

    # I5 从上方进（edge="bottom"）：中心 x = 555 ⇒ 左上角 x = 500
    pl5 = stub._floor_entry_plan(fm3, f901, QRect(500, 150, PET_W, PET_H),
                                 fm3.desktop_floor)
    check('I5 bottom 边：land = (500, 310)（原 (555, 310) 偏右半个身宽）',
          pl5 is not None and pl5[0] == 'bottom' and pl5[1] == QPoint(500, 310),
          None if pl5 is None else (pl5[0], pl5[1].x(), pl5[1].y()))


# ============================================================ J 桌面站位
def t_offsets():
    print('\n[J] `DESKTOP_PARTY_OFFSETS`：三个跟随者不再有人站在 0')
    offs = RalseiPet.DESKTOP_PARTY_OFFSETS
    used = [offs[(i + 1) % len(offs)] for i in range(3)]
    check('J1 三个跟随者的偏移互不相同且都不是 0.0',
          len(set(used)) == 3 and 0.0 not in used, used)

    class _P(object):
        _npc_build_desktop_bodies = RalseiPet._npc_build_desktop_bodies
        DESKTOP_PARTY_OFFSETS = offs

        def _npc_anchor_pos(self):
            return (500.0, 400.0)

    bodies = RalseiPet._npc_build_desktop_bodies(_P(), ['a', 'b', 'c'])
    xs = [bodies[k].x for k in ('a', 'b', 'c')]
    check('J2 行为：锚 (500,400) ⇒ 三人 x = [456, 544, 412]（−44 / +44 / −88）',
          xs == [456.0, 544.0, 412.0] and all(bodies[k].y == 400.0 for k in bodies),
          xs)
    check('J3 行为：三人都在锚的同一高度且没有人和锚点重合',
          all(bodies[k].y == 400.0 for k in bodies) and 500.0 not in xs, xs)


def t_selfcheck():
    print('\n[K] 自检')
    raw = open(MAIN_PY, 'rb').read()
    check('K1 main.py 无 BOM', not raw.startswith(b'\xef\xbb\xbf'), None)
    names = [n for _ok, n, _d in RESULTS]
    check('K2 判据名无重复', len(names) == len(set(names)), len(names))
    check('K3 判据条数固定（不随环境变）', len(RESULTS) == 44, len(RESULTS))
    _src = _read(__file__)
    _bad = [x + y for x in ('E', 'D') for y in (':/', ':\\')]
    check('K4 零外部盘（不依赖 E/D 盘绝对路径）', not any(b in _src for b in _bad), None)


def main():
    t_scene_of()
    t_bond()
    t_anchor()
    t_body_center()
    t_gate()
    t_switch()
    t_errand()
    t_actor_xy()
    t_landing()
    t_offsets()
    t_selfcheck()
    total = len(RESULTS)
    passed = sum(1 for ok, _n, _d in RESULTS if ok)
    print('-' * 68)
    print('第244轮 全量审查修复②：%d/%d PASS, %d FAIL' % (passed, total, total - passed))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
