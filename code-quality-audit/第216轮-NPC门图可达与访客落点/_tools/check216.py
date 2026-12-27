# -*- coding: utf-8 -*-
"""第216轮 · NPC 门图可达 / 越界驻留清洗 / 访客落点 回归锁（`check216`）。

用户口径（逐字，本套件唯一真源，来自 `.workbuddy/memory`）
----------------------------------------------------------
* §109.2：「不是桌面只有一扇门，是只有连接各个游戏也就是三角符文，oneshot，ut 的门
  …… 记住这 4 个门挨着屏幕边框」「**当作原作门一样逐门寻路**」
* §117：「**无门 = 不可达**」
* §109.5：「我的视角只和灵魂一起，他们自己移动不会导致场景显示切换，但这不意味着
  他们离开桌面就不存在，他们还会正常生活 …… 甚至我中途进去的时候也能看到过程」
* §52：「只有主角团最多加个 lancer 能来电脑桌面，其余的不能」

三件被锁的产品行为
------------------
  P1 `main._npc_roam_reachable_for(npc_id)` —— 每个 NPC 沿**门图**从自己家逐门
     可达的场景集（同章、过 `world_gate`、无 desktop、不含跨作品）。
     第215轮诊断：`_npc_roam_tick` 原来把**玩家菜单**视角的
     `scene_controller.reachable_destinations()` 喂给全体 34 人 ⇒
     驻留表 34 条全是 `ut.*` / `oneshot.*` / 错章。
  P2 `main._npc_roam_clean_stays()` —— 启动后第一拍清掉越界驻留（回落静态归属）。
  V1 `main._npc_place_visitors()` —— 访客（不在自己站位场景的人）按**目标场景**
     几何 + `obj_marker*` 落位，不沿用他家的盒/坐标；空名册不再"全体上阵"。

判据按四段：A 可达集（真数据 + 负控制）· B 接线（AST）· C 清洗行为 · D 访客行为 ·
E 自检。本套件**不构造 `RalseiPet()`**、不碰 `data_store`（`main` 只 import 取方法，
宿主用 `SimpleNamespace` 桩），所以不进 `HERMETIC_IDS`、零网络、零外部盘。
"""
import ast
import io
import os
import sys
import tempfile
import types

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
HERE = os.path.abspath(os.path.dirname(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
PET = os.path.join(ROOT, 'ralsei_pet')
MODULES = os.path.join(PET, 'modules')
MAIN_PY = os.path.join(PET, 'src', 'main.py')
sys.path.insert(0, os.path.join(PET, 'src'))
sys.path.insert(0, MODULES)

_tmp = os.path.join(tempfile.gettempdir(), 'ralsei_check216')
os.makedirs(_tmp, exist_ok=True)
os.environ.setdefault('RALSEI_MEMORY_DIR', _tmp)

import main as M                                   # noqa: E402
from modules import npc_placement as P             # noqa: E402
from modules import npc_roam as NR                 # noqa: E402
from modules import npc_system as S                # noqa: E402
from modules import npc_plan_store as NPS          # noqa: E402
from modules import scene_system as SS             # noqa: E402

try:
    import logging
    M._log.setLevel(logging.CRITICAL)              # 清洗日志不污染判据输出
except Exception:
    pass

FAILS = []
N = [0]
NAMES = []


def check(name, cond, extra=''):
    N[0] += 1
    NAMES.append(name)
    if cond:
        print('[PASS] %s %s' % (name, extra))
    else:
        print('[FAIL] %s %s' % (name, extra))
        FAILS.append(name)


def read_text(p):
    with io.open(p, 'r', encoding='utf-8') as fh:
        return fh.read()


def func_node(tree, cls_name, fn_name):
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == cls_name:
            for sub in node.body:
                if isinstance(sub, ast.FunctionDef) and sub.name == fn_name:
                    return sub
    return None


def attr_calls(node, attr_name):
    return [c for c in ast.walk(node)
            if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
            and c.func.attr == attr_name]


def kw_value(node, func_attr, kw_name):
    """`....<func_attr>(..., <kw_name>=<value>)` 的 value 节点（找不到 ⇒ None）。"""
    for c in ast.walk(node):
        if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) \
                and c.func.attr == func_attr:
            for kw in c.keywords:
                if kw.arg == kw_name:
                    return kw.value
    return None


MAIN_SRC = read_text(MAIN_PY)
TREE = ast.parse(MAIN_SRC)

BOOK = P.load_placement(PET)
REG = S.load_registry(PET)
INDEX = SS.load_index()
SCENES = INDEX.get('scenes') or {}
STATIONS = BOOK.station_ids()


def make_host(with_scene_state=None):
    """只用 `main.RalseiPet` 的方法 + 数据桩（不构造真机、不落盘）。"""
    h = types.SimpleNamespace()
    h.npc_placement = BOOK
    h.npc_registry = REG
    h._scene_index = INDEX
    h.scene = None
    h._scene_routes = None
    h.npc_plan_book = NPS.Book()
    h._npc_plan_path = None
    h.npc_trail = None
    h.npc_bodies = {}
    h._npc_bodies_moved = []
    h.npc_roam = NR.RoamState(enabled=True)
    h.npc_bonds = None
    h._npc_invited = []
    h._npc_talking = None
    h.npc_life = None
    h.npc_errand = None
    h.npc_rig = None
    h._scene_loaded = False
    h._routes_loaded = False
    h._npc_roam_cleaned = False
    h._npc_roam_last_tick = 0.0
    h._scene_state = with_scene_state
    h._ensure_bubble_field = lambda: None
    for name in ('_npc_roam_route_graph', '_npc_roam_reachable_for',
                 '_npc_roam_clean_stays', '_npc_scene_markers',
                 '_npc_place_visitors', '_npc_seed_bodies', '_npc_scene_roster',
                 '_npc_desktop_roster', '_npc_build_desktop_bodies',
                 '_npc_roam_roster', '_npc_roam_reachable', '_npc_roam_traits',
                 '_npc_roam_familiar', '_npc_roam_friends', '_npc_roam_decide',
                 '_npc_roam_sleep', '_npc_roam_scene_of', '_npc_seek_table',
                 '_npc_seek_weights', '_npc_friend_scenes', '_npc_plan_save',
                 '_npc_scene_id', '_npc_carried_ids', '_npc_anchor_pos',
                 '_current_world'):
        setattr(h, name, types.MethodType(getattr(M.RalseiPet, name), h))
    h._npc_anchor_pos = lambda: (0.0, 0.0)
    return h


def scene_state_of(sid):
    e = SCENES.get(sid) or {}
    return types.SimpleNamespace(scene_id=sid, chapter_id=e.get('chapter_id'),
                                 original_room_id=e.get('original_room_id'))


H = make_host()

# ===========================================================================
# A 门图可达集（真数据，34 个站位者）
# ===========================================================================
print('=== A 门图可达集（P1）===')
check('A1 站位者 34 人（门图可达的输入面）', len(STATIONS) == 34,
      'n=%d' % len(STATIONS))
adj = H._npc_roam_route_graph()
check('A2 门图邻接表非空（读到了 _routes.json 的同章门边）',
      isinstance(adj, dict) and len(adj) > 1000,
      'nodes=%d edges=%d' % (len(adj), sum(len(v) for v in adj.values())))
check('A3 门图边全为同章、无 desktop 节点',
      all(k.split('.')[0] == d.split('.')[0] and k != 'desktop' and d != 'desktop'
          for k, vs in adj.items() for d in vs),
      'nodes=%d' % len(adj))

REACH = {}
home_missing = []
cross = []
desk = []
empty = []
gate_bad = []
for nid in STATIONS:
    r = H._npc_roam_reachable_for(nid)
    REACH[nid] = r
    h = BOOK.home_of(nid)
    if h not in r:
        home_missing.append((nid, h))
    for sid in r:
        if sid == 'desktop':
            desk.append(nid)
        if sid.split('.')[0] != h.split('.')[0]:
            cross.append((nid, sid))
        npc = REG.get(nid)
        e = SCENES.get(sid) or {}
        w = SS.world_of_scene(e) if e else None
        g = S.world_gate(npc, w or 'dark', scene_id=sid)
        if not g.ok:
            gate_bad.append((nid, sid, g.reason))
    if not r:
        empty.append(nid)
check('A4 每人的可达集都含自己的家（`go_home` 不再 home_unreachable）',
      not home_missing, '缺家=%s' % home_missing[:4])
check('A5 可达集全在自家同章（不跨章/不跨作品）',
      not cross, '越章=%s' % cross[:4])
check('A6 可达集不含 desktop（桌面不靠自主移动进）', not desk, str(desk[:4]))
check('A7 可达集逐场景过 world_gate（无球/无权限的不进）',
      not gate_bad, '被拒=%s' % gate_bad[:3])
check('A8 34 人可达集全非空（连 dumpster 也至少有自己家）',
      not empty, '空=%s' % empty)

UNION = set()
for r in REACH.values():
    UNION |= set(r)
#: ★★★ 第225轮：光世界入口 6 条（ch1 校门/储物间 + ch2~5 各一条）把光世界与暗世界
#:   接通 ⇒ 门图可达并集 328 → **365**、单人最大 60 → **66**（asgore：从 ch1 光世界
#:   经校门入口进暗世界）。这是新边带来的**预期后果**，不是回归（A4~A8 仍逐条过）。
check('A9 34 人门图可达并集 == 365（第225轮 +37：光世界入口把两界接通）',
      len(UNION) == 365, 'union=%d' % len(UNION))
check('A10 单人规模锚点：dumpster=1 / ralsei=8 / spamton=60',
      len(REACH.get('dumpster') or []) == 1
      and len(REACH.get('ralsei') or []) == 8
      and len(REACH.get('spamton') or []) == 60,
      'dumpster=%d ralsei=%d spamton=%d' % (
          len(REACH.get('dumpster') or []), len(REACH.get('ralsei') or []),
          len(REACH.get('spamton') or [])))
check('A11 规模区间 == [1, 66]（第225轮上限 60 → 66：asgore 经光世界入口进暗世界）',
      min(len(r) for r in REACH.values()) == 1
      and max(len(r) for r in REACH.values()) == 66,
      'min=%d max=%d' % (min(len(r) for r in REACH.values()),
                         max(len(r) for r in REACH.values())))
# 可达并集 328 间全部有原作几何（访客落点不会因无几何而放错）
no_geom = []
for sid in sorted(UNION):
    e = SCENES.get(sid) or {}
    rid = e.get('original_room_id')
    if BOOK.box_in_scene(sid, rid) is None:
        no_geom.append(sid)
check('A12 并集 328 间全部有房间几何（V1 落位的前提）',
      not no_geom, '缺几何=%s' % no_geom[:4])
# `_call` 两参约定（`npc_roam._call` 调 `fn(npc_id, 默认值)`）
r_call = NR._call(H._npc_roam_reachable_for, 'ralsei', None)
check('A13 `_call` 两参调用返回 list（不吃 TypeError 被吞成 None）',
      isinstance(r_call, list) and 'ch2.ralsei_room.dw_ralsei_castle_front' in r_call,
      'n=%d' % (len(r_call) if isinstance(r_call, list) else -1))
check('A14 缓存：同一 NPC 两次调用返回同一对象（静态图只算一次）',
      H._npc_roam_reachable_for('ralsei') is H._npc_roam_reachable_for('ralsei'))
check('A15 旧方法 `_npc_roam_reachable` 仍保留（check79 W4 依赖其存在）',
      callable(getattr(M.RalseiPet, '_npc_roam_reachable', None)))
# 负控制：旧"玩家菜单视角"与新"单人门图"不是同一份
H_old = make_host()
H_old.scene = types.SimpleNamespace(
    reachable_destinations=lambda limit=64: [
        {'scene_id': 'ut.rooms.room_area1'}, {'scene_id': 'desktop'}])
old_r = H_old._npc_roam_reachable()
check('A16 负控制：玩家菜单可达里有 ut/desktop，而 ralsei 门图可达里没有',
      old_r == ['ut.rooms.room_area1', 'desktop']
      and 'ut.rooms.room_area1' not in (REACH.get('ralsei') or [])
      and 'desktop' not in (REACH.get('ralsei') or []),
      'old=%s' % old_r)

# ===========================================================================
# B 接线（AST）
# ===========================================================================
print('=== B 接线（AST）===')
tick_fn = func_node(TREE, 'RalseiPet', '_npc_roam_tick')
seed_fn = func_node(TREE, 'RalseiPet', '_npc_seed_bodies')
place_fn = func_node(TREE, 'RalseiPet', '_npc_place_visitors')
clean_fn = func_node(TREE, 'RalseiPet', '_npc_roam_clean_stays')
reach_fn = func_node(TREE, 'RalseiPet', '_npc_roam_reachable_for')
graph_fn = func_node(TREE, 'RalseiPet', '_npc_roam_route_graph')
check('B0 六个新/改方法都在（AST 找得到）',
      all(x is not None for x in (tick_fn, seed_fn, place_fn, clean_fn,
                                  reach_fn, graph_fn)))
rv = kw_value(tick_fn, 'step', 'reachable_of')
check('B1 `_npc_roam_tick` 的 `reachable_of=` 是 `self._npc_roam_reachable_for`',
      isinstance(rv, ast.Attribute) and rv.attr == '_npc_roam_reachable_for'
      and isinstance(rv.value, ast.Name) and rv.value.id == 'self',
      ast.dump(rv)[:80] if rv is not None else 'None')
check('B2 `_npc_roam_tick` 不再调用旧的 `_npc_roam_reachable()`（P1 真接线）',
      len(attr_calls(tick_fn, '_npc_roam_reachable')) == 0,
      'calls=%d' % len(attr_calls(tick_fn, '_npc_roam_reachable')))
check('B3 `_npc_roam_tick` 调用 `_npc_roam_clean_stays`（P2 真接线）',
      len(attr_calls(tick_fn, '_npc_roam_clean_stays')) >= 1)
check('B4 `_npc_roam_tick` 的 `step(...)` 调用里仍有 `roster=`/`home_of=`/`decide_fn=`',
      all(kw_value(tick_fn, 'step', k) is not None
          for k in ('roster', 'home_of', 'decide_fn', 'friends_of', 'sleep_fn')))
check('B5 `_npc_seed_bodies` 调用 `_npc_place_visitors`（V1 真接线）',
      len(attr_calls(seed_fn, '_npc_place_visitors')) >= 1)
check('B6 `_npc_seed_bodies` 的 `initial_bodies` 走 `_ids` 空守卫（不把空名单当全体）',
      any(isinstance(n, ast.IfExp) and isinstance(n.test, ast.Name)
          and n.test.id == '_ids' for n in ast.walk(seed_fn)))
check('B7 `_npc_place_visitors` 调 `box_in_scene` + `_npc_scene_markers` + `Body`',
      len(attr_calls(place_fn, 'box_in_scene')) >= 1
      and len(attr_calls(place_fn, '_npc_scene_markers')) >= 1
      and len(attr_calls(place_fn, 'Body')) >= 1)
check('B8 `_npc_roam_clean_stays` 调 `_npc_roam_reachable_for` 且 `roam.drop`',
      len(attr_calls(clean_fn, '_npc_roam_reachable_for')) >= 1
      and len(attr_calls(clean_fn, 'drop')) >= 1)
check('B9 `_npc_roam_reachable_for` 调 `_npc_roam_route_graph` + `world_gate`',
      len(attr_calls(reach_fn, '_npc_roam_route_graph')) >= 1
      and len(attr_calls(reach_fn, 'world_gate')) >= 1)
check('B10 `_npc_roam_route_graph` 调 `scene_routing.load_routes`（读门边）',
      len(attr_calls(graph_fn, 'load_routes')) >= 1)
check('B11 `_npc_roam_clean_stays` 的 `_npc_roam_reachable_for` 真按 nid 传参'
      '（不是无参调用）',
      all(len(c.args) >= 1 for c in attr_calls(clean_fn, '_npc_roam_reachable_for')))

# ===========================================================================
# C 越界驻留清洗（P2 行为）
# ===========================================================================
print('=== C 越界驻留清洗（P2）===')
HC = make_host()
plan = HC.npc_plan_book.plan_of('kris')
plan_keys_before = sorted(HC.npc_plan_book.plans.keys()) if hasattr(
    HC.npc_plan_book, 'plans') else []
NOW = 12 * 3600.0
HOME_KRIS = BOOK.home_of('kris')
REACH_KRIS = REACH.get('kris') or []
OTHER_OK = next((s for s in REACH_KRIS if s != HOME_KRIS), None)
TOR_HOME = BOOK.home_of('toriel')
TOR_OTHER = next((s for s in (REACH.get('toriel') or []) if s != TOR_HOME), None)
HC.npc_roam.put('kris', 'ut.rooms.room_area1', NOW, reason='wander')
HC.npc_roam.put('susie', 'oneshot.barrens.Blue', NOW, reason='visit_friend_away')
HC.npc_roam.put('ralsei', BOOK.home_of('ralsei'), NOW, reason='home')
if TOR_OTHER:
    HC.npc_roam.put('toriel', TOR_OTHER, NOW, reason='wander_ok')
dropped = HC._npc_roam_clean_stays()
dropped_set = set(dropped)
check('C1 越界驻留被清除：kris→ut / susie→oneshot 都在 dropped 里',
      ('kris', 'ut.rooms.room_area1') in dropped_set
      and ('susie', 'oneshot.barrens.Blue') in dropped_set,
      'dropped=%s' % sorted(dropped_set))
check('C2 合法驻留保留：ralsei 在自己家、toriel 在自己可达的别处',
      HC.npc_roam.resident_of('ralsei') == BOOK.home_of('ralsei')
      and TOR_OTHER is not None
      and HC.npc_roam.resident_of('toriel') == TOR_OTHER,
      'toriel_other=%s ids=%s' % (TOR_OTHER, HC.npc_roam.ids()))
check('C3 被清除的人回落静态归属（resident_of 返 None）',
      HC.npc_roam.resident_of('kris') is None
      and HC.npc_roam.resident_of('susie') is None)
check('C4 规划（plans）一条不动：清洗只动驻留表',
      (sorted(HC.npc_plan_book.plans.keys()) if hasattr(
          HC.npc_plan_book, 'plans') else []) == plan_keys_before
      and HC.npc_plan_book.plan_of('kris') is plan)
check('C5 只做一次：第二次调用返 [] 且不再改表',
      HC._npc_roam_clean_stays() == [])
HC.npc_roam.put('kris', 'ut.rooms.room_area1', NOW, reason='again')
check('C6 清洗只跑一次：之后新塞的越界 stay 不再被清（只做启动清洗）',
      HC._npc_roam_clean_stays() == [] and HC.npc_roam.resident_of('kris') == 'ut.rooms.room_area1')
# 关闸负控制
HD = make_host()
HD.npc_roam = NR.RoamState(enabled=False)
HD.npc_roam.put('kris', 'ut.rooms.room_area1', NOW, reason='wander')
d_off = HD._npc_roam_clean_stays()
check('C7 负控制：roam 关了 ⇒ 不清洗、不置已清标记',
      d_off == [] and not getattr(HD, '_npc_roam_cleaned', False)
      and HD.npc_roam.resident_of('kris') == 'ut.rooms.room_area1',
      'dropped=%s flag=%s' % (d_off, getattr(HD, '_npc_roam_cleaned', None)))

# ===========================================================================
# D 访客落点（V1 行为）
# ===========================================================================
print('=== D 访客落点（V1）===')
TARGET = 'ch2.my_castle_town.my_castle_town'
HT = make_host(scene_state_of(TARGET))
TARGET_MARKERS = HT._npc_scene_markers(TARGET, SCENES.get(TARGET))
HT.npc_roam.put('ralsei', TARGET, NOW, reason='wander')
n_seed = HT._npc_seed_bodies(TARGET)
body_r = HT.npc_bodies.get('ralsei')
check('D1 切到目标场景时访客被播下（ralsei 不在自己站位场景）',
      n_seed >= 1 and body_r is not None
      and BOOK.scene_of('ralsei') != TARGET,
      'n=%d bodies=%s' % (n_seed, sorted(HT.npc_bodies)))
check('D2 访客 body.scene == 目标场景（不是他家）',
      body_r is not None and body_r.scene == TARGET,
      getattr(body_r, 'scene', None))
t_entry = SCENES.get(TARGET) or {}
t_box = BOOK.box_in_scene(TARGET, t_entry.get('original_room_id'))
check('D3 访客的盒 == 目标场景几何（同 w/h），不是他家 1000×1000 的盒',
      body_r is not None and body_r.box is not None and t_box is not None
      and body_r.box.w == t_box.w and body_r.box.h == t_box.h,
      '%s vs %s' % (body_r.box if body_r else None, t_box))
check('D4 访客坐标落在目标场景 marker 上（稳定、可复现）',
      body_r is not None and TARGET_MARKERS
      and (body_r.x, body_r.y) in TARGET_MARKERS,
      'pos=%s markers=%s' % ((body_r.x, body_r.y) if body_r else None,
                             TARGET_MARKERS[:4]))
check('D5 访客 mode == stand（不复制原房间的巡逻/pace）',
      body_r is not None and body_r.mode == P.MODE_STAND,
      getattr(body_r, 'mode', None))
# 居民不受影响（同场景同时有居民 + 访客）
T_RES = 'ch2.my_castle_town.dw_castle_rooms_kris'
HR = make_host(scene_state_of(T_RES))
HR.npc_roam.put('ralsei', T_RES, NOW, reason='wander')
HR._npc_seed_bodies(T_RES)
res_ids = [nid for nid in HR.npc_bodies if BOOK.scene_of(nid) == T_RES]
vis_ids = [nid for nid in HR.npc_bodies if BOOK.scene_of(nid) != T_RES]
kris_b = HR.npc_bodies.get('kris')
kris_ref = BOOK.body_of('kris')
check('D6 同场景居民（kris）仍走原位表盒/坐标（不被访客逻辑覆盖）',
      bool(res_ids) and kris_b is not None and kris_ref is not None
      and kris_b.box is not None and kris_ref.box is not None
      and kris_b.box.w == kris_ref.box.w and kris_b.box.h == kris_ref.box.h
      and (kris_b.x, kris_b.y) == (kris_ref.x, kris_ref.y),
      'res=%s vis=%s' % (res_ids[:3], vis_ids[:3]))
check('D7 同场景访客（ralsei）被按目标场景重定位（与 kris 并存）',
      'ralsei' in HR.npc_bodies and 'ralsei' in vis_ids
      and HR.npc_bodies['ralsei'].scene == T_RES,
      'ralsei=%s' % (HR.npc_bodies.get('ralsei'),))
# 无 marker ⇒ 房间几何中心
T_NM = 'ch1.card_castle.cc_fountain'
HNM = make_host(scene_state_of(T_NM))
nm_markers = HNM._npc_scene_markers(T_NM, SCENES.get(T_NM))
nm_entry = SCENES.get(T_NM) or {}
nm_box = BOOK.box_in_scene(T_NM, nm_entry.get('original_room_id'))
HNM.npc_bodies = {'ralsei': BOOK.body_of('ralsei')}
n_nm = HNM._npc_place_visitors(T_NM, ['ralsei'])
b_nm = HNM.npc_bodies.get('ralsei')
check('D8 目标场景无 marker ⇒ 落几何中心（并夹进活动盒）',
      not nm_markers and n_nm == 1 and b_nm is not None and nm_box is not None
      and (b_nm.x, b_nm.y) == (nm_box.w / 2.0, nm_box.h / 2.0)
      and b_nm.box is not None and b_nm.box.contains(b_nm.x, b_nm.y),
      'markers=%s pos=%s box=%s' % (nm_markers, (b_nm.x, b_nm.y) if b_nm else None,
                                    nm_box))
# 无几何无 marker（未知场景）⇒ 不重定位、不编坐标
HNF = make_host()
orig_b = BOOK.body_of('ralsei')
HNF.npc_bodies = {'ralsei': orig_b}
n_nf = HNF._npc_place_visitors('ch2.no_such_scene', ['ralsei'])
check('D9 负控制：场景判不出（未知 id）⇒ 不重定位、保留原 body 不编坐标',
      n_nf == 0 and HNF.npc_bodies['ralsei'] is orig_b,
      'n=%d' % n_nf)
# 空名册不再"全体上阵"
HE = make_host(scene_state_of('ch2.kris_room.kris_s_room'))
roster_e = HE._npc_scene_roster('ch2.kris_room.kris_s_room')
n_e = HE._npc_seed_bodies('ch2.kris_room.kris_s_room')
check('D10 空名册场景播下 0 个 body（修掉 initial_bodies([]) == 全体 84 人的坑）',
      roster_e == [] and n_e == 0 and HE.npc_bodies == {},
      'roster=%s n=%d bodies=%d' % (roster_e, n_e, len(HE.npc_bodies)))
# 几何辅助函数
check('D11 `scene_room_wh`/`box_in_scene`：已知场景给出正确几何；未知 ⇒ None',
      BOOK.scene_room_wh('ch2.kris_room.kris_s_room', 18) == (320.0, 240.0, 'room_krisroom')
      and BOOK.box_in_scene('ch2.kris_room.kris_s_room', 18) is not None
      and BOOK.box_in_scene('ch2.kris_room.kris_s_room', 18).w == 320.0
      and BOOK.scene_room_wh('zz.nope', 18) is None
      and BOOK.box_in_scene('zz.nope', 18) is None)
# `room_wh` 仍委托同一真源（老行为不变）
r_entry = BOOK.get('ralsei')
check('D12 `room_wh(npc)` 与 `scene_room_wh(p.scene, p.room_id)` 逐值相等',
      BOOK.room_wh('ralsei') == BOOK.scene_room_wh(r_entry.scene, r_entry.room_id))

# ===========================================================================
# E 自检
# ===========================================================================
print('=== E 自检 ===')
check('E1 被测文件与数据在盘（main.py / _placement.json / _routes.json）',
      os.path.isfile(MAIN_PY)
      and os.path.isfile(os.path.join(PET, 'assets', 'npc', '_placement.json'))
      and os.path.isfile(os.path.join(PET, 'assets', 'scenes', '_routes.json')))
check('E2 新方法所在类 == RalseiPet（不是挂在模块级函数上）',
      all(func_node(TREE, 'RalseiPet', nm) is not None
          for nm in ('_npc_roam_route_graph', '_npc_roam_reachable_for',
                     '_npc_roam_clean_stays', '_npc_scene_markers',
                     '_npc_place_visitors')))
check('E3 判据名互不重复且 N 记账相等（无同名覆盖/漏记）',
      len(NAMES) == N[0] and len(set(NAMES)) == N[0] and N[0] >= 30,
      'N=%d unique=%d' % (N[0], len(set(NAMES))))

print('\n== 结果 ==')
print('  断言 %d 项，FAIL %d 项' % (N[0], len(FAILS)))
if FAILS:
    print('  失败项：%s' % FAILS)
sys.exit(0 if not FAILS else 1)
