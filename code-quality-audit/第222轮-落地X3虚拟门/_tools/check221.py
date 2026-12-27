# -*- coding: utf-8 -*-
u"""check221.py —— 第222轮回归锁：**X3-A OneShot 虚拟门**（门 = 原作事件格，trigger 0/1/2）。

起因（第221轮诊断 `report221.md`）
---------------------------------
OneShot 263 个场景 `build_props` 合计 **0 件可交互物 / 0 扇门**（不是只坏在 INIT）：
OneShot 的出口是 RPG Maker 事件格（420 条 `oneshot_transfer` 边；按 trigger 分
0 动作键 82 / 1 踩格 321 / 2 事件碰触 1 / 3 进房自动 16），`objects` 只收可见 sprite 格，
`when_door` 是事件名 slug 而非门字母、路由也无 `when_src` ⇒ 两条门路径全哑；
`trigger` 只在第105轮证据里，`_routes.json` 的 `_original` 没有。
INIT 是"全是 trigger=3 边"的启动路由房（5 条 `init` → Start / DEBUG / Last_room /
Memory / language_debug）。

用户 2026-12-27 批准的 X3-A 三口径
---------------------------------
1. OneShot 出口做成可推的**虚拟门**（Z 交互，按原作事件格定位；不可见踩格出口同样是
   "看不见的门"）；
2. `_routes.json` 420 条 oneshot `_original` 补 `"trigger"`（不改其他）；`check105` 加一条核对；
3. INIT 走"纯自动房到达即续走（取 priority 最小 = Start）"，**不改** desktop A→INIT
   （`check111` 原样）。

判据（六组）
------------
  A 数据：420 条 `_original.trigger` 逐条 == 证据；分布 {0:82,1:321,2:1,3:16}；
    其余字段与证据一致、非 oneshot 段条数/桌面 A 门原样
  B 构建（真 routes + 真 build_props）：INIT=0 / Start=2 / Livingroom=2 / Bathroom=1；
    全 263 场景门数合计 404（=420−16）、有门场景 189、无非门 prop、门 pos == event_xy×16；
    负控制：trigger 改 3 ⇒ 少 1 门；缺 trigger ⇒ 跳过；Deltarune `town_mid` 仍 11 件 / 4 门
  C 选门/锁：`_prop_room_pos` 两路（老对象下标 / 虚拟门自带 pos / 都没有 ⇒ None）；
    `_soul_pick_prop` 假宿主 + **空 objects** 也能按虚拟门 pos 选最近那扇；
    虚拟 DoorProp 真协议：interact 成功持锁 → 重建 release → 再交互成功（无僵尸锁）；
    on_enter 返 False ⇒ 如实 False 且立即解锁
  D 接线 AST：`build_props` 调 `build_oneshot_doors`；`DoorProp.__init__` 有 `pos=None`
    并落 `self.pos`；`_item_enter_scene` 调 `_oneshot_autorun_follow`；两个选门函数调
    `_prop_room_pos`；`_oneshot_autorun_follow` 有 `range(2)` 上限 + `seen` 防环 + 只认
    trigger 3 的纯自动房 + priority 最小；行为：互指环 a↔b 只跳 1 次即停
  E 自检：无恒真 `check(..., True)`、条数记账

跑法::

  C:\\Python311\\python.exe code-quality-audit\\第222轮-落地X3虚拟门\\_tools\\check221.py
"""
import ast
import glob
import io
import json
import os
import re
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.environ.get('RALSEI_ROUND222_ROOT')
                       or os.path.join(HERE, '..', '..', '..'))
PKG = os.path.join(ROOT, 'ralsei_pet')
SC = os.path.join(PKG, 'assets', 'scenes')
MAIN = os.path.join(PKG, 'src', 'main.py')
ITEMS = os.path.join(PKG, 'modules', 'item_interact.py')
COMP = os.path.join(PKG, 'modules', 'companion.py')
ROUTES = os.path.join(SC, '_routes.json')
EVID = os.path.join(ROOT, 'code-quality-audit', '第105轮-OneShot房间连接', '_evidence',
                    'oneshot_transfers.json')

ok = fail = 0
L = []


def check(name, cond, star=False, detail=None):
    global ok, fail
    line = ('[PASS] %s' % name) if cond else ('[FAIL] %s' % name)
    cond = bool(cond)
    if cond:
        ok += 1
    else:
        fail += 1
    L.append(line)
    try:
        print(line)
    except Exception:
        print(line.encode('ascii', 'replace').decode('ascii'))
    if not cond and detail:
        d = '       detail: %s' % (detail,)
        L.append(d)
        try:
            print(d)
        except Exception:
            print(d.encode('ascii', 'replace').decode('ascii'))


def rd(p):
    return io.open(p, 'r', encoding='utf-8', newline='').read()


def funcs_of(tree, cls=None):
    out = {}
    for n in ast.walk(tree):
        if cls is None:
            if isinstance(n, ast.FunctionDef):
                out.setdefault(n.name, n)
        elif isinstance(n, ast.ClassDef) and n.name == cls:
            for m in n.body:
                if isinstance(m, ast.FunctionDef):
                    out.setdefault(m.name, m)
    return out


def call_names(node):
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Attribute):
                out.append(f.attr)
            elif isinstance(f, ast.Name):
                out.append(f.id)
    return out


# ===========================================================================
#  载入数据（纯 json，不 import 产品）
# ===========================================================================
_R = json.loads(rd(ROUTES))
_ROUTES = _R.get('routes') or []
_OS = [r for r in _ROUTES if isinstance(r, dict)
       and str(r.get('when_scene') or '').startswith('oneshot')]
_EV = json.loads(rd(EVID))
_PAIR = {(e.get('src_scene'), e.get('dst_scene')): e for e in (_EV.get('edges') or [])}

# ===========================================================================
#  A · 数据（trigger 回填）
# ===========================================================================
_trig_bad = []
_tset_bad = []
_dist = {}
for r in _OS:
    o = r.get('_original') or {}
    e = _PAIR.get((r.get('when_scene'), r.get('to'))) or {}
    ts = {x.get('trigger') for x in (e.get('events') or [])}
    want = list(ts)[0] if len(ts) == 1 else None
    got = o.get('trigger')
    if isinstance(got, bool) or not isinstance(got, int) or got != want:
        _trig_bad.append('%s:%r≠%r' % (r.get('when_door'), got, want))
    if got not in (0, 1, 2, 3):
        _tset_bad.append('%s:%r' % (r.get('when_door'), got))
    _dist[got] = _dist.get(got, 0) + 1

check('A1 ★★★ 420 条 oneshot 边都有 int `_original.trigger`，且逐条 == 证据事件 trigger',
      len(_OS) == 420 and not _trig_bad, star=True,
      detail='n=%d bad=%d %r' % (len(_OS), len(_trig_bad), _trig_bad[:3]))
check('A2 ★★ trigger 分布 == {0:82, 1:321, 2:1, 3:16}（0/1/2 玩家可触发=404；3 autorun=16）',
      _dist == {0: 82, 1: 321, 2: 1, 3: 16} and not _tset_bad, star=True, detail=repr(_dist))

_other_bad = []
for r in _OS:
    o = r.get('_original') or {}
    e = _PAIR.get((r.get('when_scene'), r.get('to'))) or {}
    if not (o.get('kind') == 'oneshot_transfer' and o.get('chapter') == 'oneshot'
            and o.get('src_map') == e.get('src_map') and o.get('dst_map') == e.get('dst_map')
            and o.get('src_room_name') == e.get('src_room_name')
            and o.get('dst_room_name') == e.get('dst_room_name')
            and o.get('n_events') == len(e.get('events') or [])
            and o.get('event') == e.get('events')[0].get('event')
            and 'when_src' not in o):
        _other_bad.append('%s:%s' % (r.get('when_scene'), r.get('when_door')))
check('A3 ★★ 其余 `_original` 字段与证据逐项一致、未偷加 `when_src`（只多了 trigger 一个键）',
      not _other_bad, star=True, detail='bad=%d %r' % (len(_other_bad), _other_bad[:3]))
#: ★★★ 第225轮：非 oneshot 段 2423 → **2882**（+459：光世界入口 6 + UTY 内部边 441
#:   + UT↔UTY 对接 10 + Outertale 电梯 2）。oneshot 段本身一条没动（420 边逐条对证据）。
check('A4 ★ 边集合 == 证据 420 边（不多不少）且非 oneshot 段条数 2423 + 459（第225轮账）未变',
      set((r['when_scene'], r['to']) for r in _OS) == set(_PAIR.keys())
      and len(_ROUTES) - len(_OS) == 2423 + 459)
_deskA = [r for r in _ROUTES if isinstance(r, dict)
          and r.get('when_scene') == 'desktop' and r.get('when_door') == 'A']
check('A5 ★ desktop A 门仍指向 oneshot.mainline.INIT（check111 C2b 的口径未动）',
      len(_deskA) == 1 and _deskA[0].get('to') == 'oneshot.mainline.INIT'
      and (_deskA[0].get('_original') or {}).get('kind') == 'desktop_portal')

# ===========================================================================
#  载入产品模块（真模块，不构造 RalseiPet）
# ===========================================================================
_M = None
_IT = None
_COMP = None
_imp_err = None
try:
    sys.path.insert(0, PKG)
    sys.path.insert(0, os.path.join(PKG, 'src'))
    import main as _M                                   # noqa: E402
    from modules import item_interact as _IT            # noqa: E402
    from modules import companion as _COMP              # noqa: E402
except Exception as e:                                  # noqa: BLE001
    _imp_err = repr(e)

_ok_imp = (_M is not None and _IT is not None and _COMP is not None
           and hasattr(_IT, 'build_oneshot_doors'))
check('F1 被测产品模块可导入（main / item_interact / companion）', _ok_imp,
      star=True, detail=_imp_err)

if not _ok_imp:
    print('')
    print(u'结论：%d PASS / %d FAIL' % (ok, fail))
    sys.exit(1)


# ===========================================================================
#  B · 构建（真数据 + 真 build_props）
# ===========================================================================
_ZONES = {}
for _f in glob.glob(os.path.join(SC, '_zone.oneshot.*.json')):
    _z = json.loads(rd(_f))
    for _sid, _sc in (_z.get('scenes') or {}).items():
        _d = dict(_sc)
        _d['scene_id'] = _sid
        _ZONES[_sid] = _d

_present = lambda t, a=None: True        # noqa: E731


def _doors_of(sid, routes=None):
    ps = _IT.build_props(_ZONES[sid], 'oneshot', 'dark', present=_present,
                         routes=(routes if routes is not None else _R))
    return ps, [p for p in ps if getattr(p, 'kind', None) == 'door']


_ps_init, _d_init = _doors_of('oneshot.mainline.INIT')
check('B1 INIT 场景 0 门（5 条 init 全 trigger=3 autorun ⇒ 不造门）',
      len(_d_init) == 0 and len(_ps_init) == 0, star=True,
      detail='props=%d doors=%d' % (len(_ps_init), len(_d_init)))

_ps_s, _d_s = _doors_of('oneshot.mainline.Start')
_got_s = {(getattr(p, 'src', None) or '', getattr(p, 'target_scene', None)) for p in _d_s}
_want_s = {('south door', 'oneshot.mainline.Livingroom'),
           ('west door', 'oneshot.mainline.Bathroom')}
check('B2 ★★★ Start 恰好 2 门：south_door→Livingroom / west_door→Bathroom',
      len(_ps_s) == 2 and len(_d_s) == 2 and _got_s == _want_s, star=True,
      detail='doors=%r' % (_got_s,))
_key_s = {getattr(p, 'key', None) for p in _d_s}
_pos_s = {getattr(p, 'key', None): getattr(p, 'pos', None) for p in _d_s}
check('B3 Start 虚拟门 key=`<sid>#route:<when_door>`、pos=事件格×16（304,352）/(176,288)、'
      'door_letter=None',
      _key_s == {'oneshot.mainline.Start#route:south_door',
                 'oneshot.mainline.Start#route:west_door'}
      and _pos_s.get('oneshot.mainline.Start#route:south_door') == (304, 352)
      and _pos_s.get('oneshot.mainline.Start#route:west_door') == (176, 288)
      and all(getattr(p, 'door_letter', 'x') is None for p in _d_s), star=True,
      detail='keys=%r pos=%r' % (sorted(_key_s), _pos_s))

_ps_l, _d_l = _doors_of('oneshot.mainline.Livingroom')
_got_l = {(getattr(p, 'src', None) or '', getattr(p, 'target_scene', None)) for p in _d_l}
check('B4 ★★ Livingroom 2 门：east_door→Basement_Stairs / north_door→Start（可见门对象不重复造）',
      len(_ps_l) == 2 and _got_l == {('east door', 'oneshot.mainline.Basement_Stairs'),
                                     ('north door', 'oneshot.mainline.Start')},
      star=True, detail='doors=%r' % (_got_l,))
_ps_b, _d_b = _doors_of('oneshot.mainline.Bathroom')
check('B5 ★★ Bathroom 1 门：east_door→Start',
      len(_d_b) == 1 and len(_ps_b) == 1
      and getattr(_d_b[0], 'src', None) == 'east door'
      and getattr(_d_b[0], 'target_scene', None) == 'oneshot.mainline.Start'
      and getattr(_d_b[0], 'pos', None) == (384, 256), star=True,
      detail='doors=%d' % len(_d_b))

# 全量：263 场景门数 404 / 有门场景 189 / 无非门 prop / pos == event_xy*16 / 无 trigger3
_tot = 0
_sc_with = 0
_bad_pos = []
_non_door = []
_auto_door = []
_key_re = re.compile(r'^oneshot\.[^#]+#route:[a-z0-9_]+$')
_bad_key = []
for _sid, _sc in sorted(_ZONES.items()):
    ps = _IT.build_props(_sc, 'oneshot', 'dark', present=_present, routes=_R)
    ds = [p for p in ps if getattr(p, 'kind', None) == 'door']
    if len(ds) != len(ps):
        _non_door.append(_sid)
    if ds:
        _sc_with += 1
    _tot += len(ds)
    for p in ds:
        k = getattr(p, 'key', None) or ''
        if not _key_re.match(k):
            _bad_key.append(k)
        # key 里的 when_door → 路由 _original.event_xy × 16
        wd = k.rsplit('#route:', 1)[-1]
        rr = [r for r in _OS if r.get('when_scene') == _sid and r.get('when_door') == wd]
        o = (rr[0].get('_original') or {}) if rr else {}
        if o.get('trigger') == 3:
            _auto_door.append(k)
        xy = o.get('event_xy') or [None, None]
        want_p = (xy[0] * 16, xy[1] * 16)
        if getattr(p, 'pos', None) != want_p:
            _bad_pos.append('%s pos=%r want=%r' % (k, getattr(p, 'pos', None), want_p))

check('B6 ★★★ 全 263 场景：虚拟门合计 404（=420−16）、有门场景 189、无其它 prop',
      _tot == 404 and _sc_with == 189 and not _non_door, star=True,
      detail='doors=%d scenes=%d non_door=%r' % (_tot, _sc_with, _non_door[:3]))
check('B7 ★★ 每扇虚拟门 key 合规、pos == 事件格×16、且没有一扇来自 trigger=3 的边',
      not _bad_key and not _bad_pos and not _auto_door, star=True,
      detail='bad_key=%r bad_pos=%r auto=%r' % (_bad_key[:3], _bad_pos[:3], _auto_door[:3]))

# —— 负控制 1：把 Start 的 south_door trigger 改成 3 ⇒ 该门消失、总数 403
import copy as _copy
_R_mut = _copy.deepcopy(_R)
for r in _R_mut.get('routes') or []:
    if isinstance(r, dict) and r.get('when_scene') == 'oneshot.mainline.Start' \
            and r.get('when_door') == 'south_door':
        r['_original']['trigger'] = 3
_, _d_mut = _doors_of('oneshot.mainline.Start', routes=_R_mut)
_tot_mut = 0
for _sid, _sc in _ZONES.items():
    _tot_mut += len([p for p in _IT.build_props(_sc, 'oneshot', 'dark', present=_present,
                                                routes=_R_mut)
                     if getattr(p, 'kind', None) == 'door'])
check('B8 ★★ 负控制：south_door 的 trigger 改 3 ⇒ Start 门 2→1、全量 404→403',
      len(_d_mut) == 1 and _tot_mut == 403
      and getattr(_d_mut[0], 'target_scene', None) == 'oneshot.mainline.Bathroom',
      star=True, detail='start=%d tot=%d' % (len(_d_mut), _tot_mut))

# —— 负控制 2：删掉 trigger 字段 ⇒ 该边跳过（宁缺不猜）、总数 403
_R_mut2 = _copy.deepcopy(_R)
for r in _R_mut2.get('routes') or []:
    if isinstance(r, dict) and r.get('when_scene') == 'oneshot.mainline.Start' \
            and r.get('when_door') == 'west_door':
        r['_original'].pop('trigger', None)
_, _d_mut2 = _doors_of('oneshot.mainline.Start', routes=_R_mut2)
_tot_mut2 = 0
for _sid, _sc in _ZONES.items():
    _tot_mut2 += len([p for p in _IT.build_props(_sc, 'oneshot', 'dark', present=_present,
                                                 routes=_R_mut2)
                      if getattr(p, 'kind', None) == 'door'])
check('B9 ★★ 负控制：west_door 缺 trigger ⇒ 跳过不建（Start 门 2→1、全量 403）',
      len(_d_mut2) == 1 and _tot_mut2 == 403, star=True,
      detail='start=%d tot=%d' % (len(_d_mut2), _tot_mut2))

# —— 负控制 3：routes 为空/None ⇒ 不留任何虚拟门（不造假）
_ps_none = _IT.build_props(_ZONES['oneshot.mainline.Start'], 'oneshot', 'dark',
                           present=_present, routes=None)
check('B10 ★ 负控制：不给 routes ⇒ 虚拟门 0（不造假门）', len(_ps_none) == 0,
      detail='props=%d' % len(_ps_none))


def _zone_scene(sid):
    for f in glob.glob(os.path.join(SC, '_zone.*.json')):
        if os.path.basename(f).startswith('_zone.oneshot.'):
            continue
        z = json.loads(rd(f))
        for k, sc in (z.get('scenes') or {}).items():
            if k == sid:
                d = dict(sc)
                d['scene_id'] = sid
                return d
    return None


_town = _zone_scene('ch1.hometown.town_mid')
_town_ps = _IT.build_props(_town, 'ch1', 'light', present=_present, routes=_R) if _town else []
_town_doors = [p for p in _town_ps if getattr(p, 'kind', None) == 'door']
_R_no_os = dict(_R)
_R_no_os['routes'] = [r for r in _ROUTES
                      if not (isinstance(r, dict)
                              and str(r.get('when_scene') or '').startswith('oneshot'))]
_town_ps2 = _IT.build_props(_town, 'ch1', 'light', present=_present, routes=_R_no_os) if _town else []
check('B11 ★★ Deltarune 零回归：town_mid 仍 11 件 / 4 门、且删掉 oneshot 路由后结果逐件相同',
      _town is not None and len(_town_ps) == 11 and len(_town_doors) == 4
      and [getattr(p, 'key', None) for p in _town_ps]
      == [getattr(p, 'key', None) for p in _town_ps2]
      and all('#' in (getattr(p, 'key', '') or '') and '#route:' not in (getattr(p, 'key', '') or '')
              for p in _town_ps), star=True,
      detail='props=%d doors=%d' % (len(_town_ps), len(_town_doors)))
check('B12 ★ `build_oneshot_doors` 对非 oneshot 场景返回空（只认 oneshot_transfer 边）',
      _IT.build_oneshot_doors({'scene_id': 'desktop'}, _R) == []
      and _IT.build_oneshot_doors(_town, _R) == [] if _town else False)

# ===========================================================================
#  C · 选门 / 锁
# ===========================================================================
_DP = _IT.DoorProp
check('C1 `_prop_room_pos` 老路：key=`x#3` → objects[3].pos',
      _M.RalseiPet._prop_room_pos(types.SimpleNamespace(key='x#3'),
                                  [{'pos': [0, 0]}, {}, {}, {'pos': [11, 22]}]) == (11, 22))
_vp = types.SimpleNamespace(key='oneshot.mainline.Start#route:south_door', pos=(304, 352))
check('C2 `_prop_room_pos` 虚拟门路：key 非数字后缀 → 回退 prop.pos（objects 空/满都行）',
      _M.RalseiPet._prop_room_pos(_vp, []) == (304, 352)
      and _M.RalseiPet._prop_room_pos(_vp, [{'pos': [1, 1]}]) == (304, 352))
check('C3 `_prop_room_pos` 两路都没有 ⇒ None（不拿 (0,0) 顶替）',
      _M.RalseiPet._prop_room_pos(types.SimpleNamespace(key='x#99'), [{'pos': [1, 1]}]) is None
      and _M.RalseiPet._prop_room_pos(types.SimpleNamespace(key='x#route:a'), []) is None)

# —— `_soul_pick_prop` 假宿主（objects=[]！）：灵魂屏幕位点 → 房间坐标 = (x/800*800, y/600*480)
class _Host(object):
    pass


def _pick_with_soul(screen_xy, props):
    hs = _Host()
    hs.soul = types.SimpleNamespace(state=types.SimpleNamespace(center=lambda: screen_xy))
    hs._soul_visible = lambda: True
    hs.__dict__['_scene_state'] = types.SimpleNamespace(objects=[])
    hs._soul_room_rect = lambda: (0.0, 0.0, 800.0, 480.0)
    hs._virtual_screen_size = lambda: (800.0, 600.0)
    hs._prop_room_pos = _M.RalseiPet._prop_room_pos
    return _M.RalseiPet._soul_pick_prop(hs, props)


def _brief(p):
    return '%s|%s' % (getattr(p, 'key', None), getattr(p, 'target_scene', None))


_pk, _why = _pick_with_soul((304.0, 440.0), _d_s)       # 世界 (304, 352) = south_door
check('C4 ★★ 假宿主 + **空 objects**：灵魂世界位 (304,352) ⇒ 选中 south_door（↑虚拟门能被选）',
      _pk is not None and getattr(_pk, 'key', None) == 'oneshot.mainline.Start#route:south_door'
      and '按灵魂位置选最近' in str(_why), star=True, detail='%r %r' % (_brief(_pk) if _pk else None, _why))
_pk2, _why2 = _pick_with_soul((176.0, 360.0), _d_s)     # 世界 (176, 288) = west_door
check('C5 ★★ 换到西门位 ⇒ 选中 west_door（按位置选、不是恒选第一件）',
      _pk2 is not None and getattr(_pk2, 'key', None) == 'oneshot.mainline.Start#route:west_door',
      star=True, detail='%r' % (_brief(_pk2) if _pk2 else None,))
_pk3, _why3 = _pick_with_soul((400.0, 300.0), _ps_s)
check('C6 ★ 对照：同一假宿主下老式无 pos 的假 prop 不被选中（不返回错误候选）',
      _pick_with_soul((400.0, 300.0), [types.SimpleNamespace(key='x#route:fake', kind='door')])[0] is None)

# —— 虚拟门真协议（真 DoorProp + 真 Interactable + 真 InteractBus）
_bus = _COMP.InteractBus()
_entered = []


def _on_enter(sid, door=None):
    _entered.append((sid, door))
    return True


_dp1 = _DP('oneshot.mainline.Start#route:south_door', src='south door', door_letter=None,
           target_scene='oneshot.mainline.Livingroom', on_enter=_on_enter,
           present=None, bus=_bus, pos=(304, 352))
_r1 = _dp1.interact('soul')
_held = _bus.locked and _bus.holder is _dp1
_rel = _bus.release(_dp1)       # 模拟 `_rebuild_item_props` 换房后的释放
_dp2 = _DP('oneshot.mainline.Livingroom#route:north_door', src='north door', door_letter=None,
           target_scene='oneshot.mainline.Start', on_enter=_on_enter,
           present=None, bus=_bus, pos=(336, 144))
_r2 = _dp2.interact('soul')
check('C7 ★★ 虚拟 DoorProp 真协议：interact 成 ⇒ 持锁 + 目标正确；重建 release 后下一次交互仍成（'
      '无僵尸锁）',
      _r1 is True and _held and _rel is True and _entered
      == [('oneshot.mainline.Livingroom', None), ('oneshot.mainline.Start', None)]
      and _r2 is True and _bus.holder is _dp2, star=True,
      detail='r1=%r held=%r rel=%r entered=%r r2=%r' % (_r1, _held, _rel, _entered, _r2))
_bus.release(_dp2)

# —— on_enter 返 False（切房失败）⇒ 如实 False 且立即解锁
_bus3 = _COMP.InteractBus()
_dp3 = _DP('oneshot.mainline.Start#route:west_door', src='west door', door_letter=None,
           target_scene='oneshot.mainline.Bathroom', on_enter=lambda sid, door=None: False,
           present=None, bus=_bus3, pos=(176, 288))
_r3 = _dp3.interact('soul')
check('C8 ★ on_enter 返 False ⇒ 交互 False 且锁已放（不占着锁装成功）',
      _r3 is False and _bus3.locked is False and _dp3.myinteract == 0,
      detail='r3=%r locked=%r mi=%r' % (_r3, _bus3.locked, _dp3.myinteract))

# ===========================================================================
#  D · 接线（AST，不构造 RalseiPet）+ `_oneshot_autorun_follow` 行为
# ===========================================================================
try:
    _msrc = rd(MAIN)
    _mtree = ast.parse(_msrc)
    _mcls = _M.RalseiPet
    _itsrc = rd(ITEMS)
    _ittree = ast.parse(_itsrc)
    _f_it = funcs_of(_ittree)
    _f_bp = _f_it.get('build_props')
    _f_od = _f_it.get('build_oneshot_doors')
    _dp_cls = None
    for n in ast.walk(_ittree):
        if isinstance(n, ast.ClassDef) and n.name == 'DoorProp':
            _dp_cls = n
    _dp_init = None
    if _dp_cls is not None:
        for m in _dp_cls.body:
            if isinstance(m, ast.FunctionDef) and m.name == '__init__':
                _dp_init = m
    check('D1 ★★ `build_props` 调了 `build_oneshot_doors`（接线真在）',
          _f_bp is not None and 'build_oneshot_doors' in call_names(_f_bp), star=True)
    _d2_args = [a.arg for a in _dp_init.args.args] if _dp_init is not None else []
    _d2_kw = [a.arg for a in (_dp_init.args.kwonlyargs or [])] if _dp_init is not None else []
    _d2_init_src = ast.get_source_segment(_itsrc, _dp_init) if _dp_init is not None else ''
    check('D2 ★★ `DoorProp.__init__` 收 `pos=None` 并落 `self.pos`；`build_oneshot_doors` 里 '
          '`DoorProp(... pos=...)` 传的是 `xy*ONESHOT_TILE_PX`',
          _dp_init is not None and ('pos' in _d2_args or 'pos' in _d2_kw)
          and 'self.pos' in _d2_init_src
          and 'xy[0] * ONESHOT_TILE_PX' in _itsrc and 'xy[1] * ONESHOT_TILE_PX' in _itsrc,
          star=True)
    check('D3 ★ `build_oneshot_doors` 跳过 trigger==3（源码里有该分支且无对应 append）',
          _f_od is not None and 'if trig == 3:' in _itsrc
          and 'if trig not in (0, 1, 2):' in _itsrc)
    _f_cls = funcs_of(_mtree, 'RalseiPet')
    _f_enter = _f_cls.get('_item_enter_scene')
    check('D4 ★★ `_item_enter_scene` 在 switch 成功后调 `_oneshot_autorun_follow`',
          _f_enter is not None and '_oneshot_autorun_follow' in call_names(_f_enter))
    _f_soul = _f_cls.get('_soul_pick_prop')
    _f_npc = _f_cls.get('_npc_interact_pick_prop')
    check('D5 ★★ 两个选门函数都改走 `_prop_room_pos`（不再直接 key→objects）',
          _f_soul is not None and _f_npc is not None
          and '_prop_room_pos' in call_names(_f_soul)
          and '_prop_room_pos' in call_names(_f_npc)
          and hasattr(_M.RalseiPet, '_prop_room_pos'))
    _f_fol = _M.RalseiPet._oneshot_autorun_follow
    _f_fol_src = rd(MAIN)
    _node = funcs_of(_mtree, 'RalseiPet').get('_oneshot_autorun_follow')
    _fold_src = ast.get_source_segment(_msrc, _node) if _node is not None else ''
    check('D6 ★★ `_oneshot_autorun_follow` 有上限 `range(2)` + `seen` 防环 + 只认 trigger 3 纯自动房 '
          '+ priority 最小',
          _node is not None and 'range(2)' in _fold_src and 'seen' in _fold_src
          and "any(t != 3" in _fold_src and 'priority' in _fold_src, star=True)
except Exception as _e_d:
    check('D 段 AST 接线解析未抛异常', False, detail=repr(_e_d))

# —— 行为：互指环 a↔b（两条都 trigger=3）⇒ 只跳 1 次、停 b（不无限循环）
class _FakeScene(object):
    def __init__(self):
        self.calls = []

    def switch(self, sid):
        self.calls.append(sid)
        return True


def _follow(host, sid):
    return _M.RalseiPet._oneshot_autorun_follow(host, sid)


_hs = _Host()
_hs.scene = _FakeScene()
_hs.__dict__['_scene_routes'] = {'routes': [
    {'when_scene': 'a', 'when_door': 'x', 'to': 'b', 'priority': 1,
     '_original': {'kind': 'oneshot_transfer', 'trigger': 3}},
    {'when_scene': 'b', 'when_door': 'y', 'to': 'a', 'priority': 2,
     '_original': {'kind': 'oneshot_transfer', 'trigger': 3}},
]}
_res_f = _follow(_hs, 'a')
check('D7 ★★ 行为：互指 autorun 环 a↔b ⇒ 只 switch 一次（到 b），不死循环',
      _res_f == 'b' and _hs.scene.calls == ['b'], star=True,
      detail='res=%r calls=%r' % (_res_f, _hs.scene.calls))

# —— 行为：纯自动房有多个候选 ⇒ 取 priority 最小；有玩家边（trigger≠3）⇒ 不续走
_hs2 = _Host()
_hs2.scene = _FakeScene()
_hs2.__dict__['_scene_routes'] = {'routes': [
    {'when_scene': 'p', 'when_door': 'z', 'to': 'late', 'priority': 2,
     '_original': {'kind': 'oneshot_transfer', 'trigger': 3}},
    {'when_scene': 'p', 'when_door': 'a', 'to': 'early', 'priority': 1,
     '_original': {'kind': 'oneshot_transfer', 'trigger': 3}},
    {'when_scene': 'early', 'when_door': 'd', 'to': 'next', 'priority': 5,
     '_original': {'kind': 'oneshot_transfer', 'trigger': 1}},
]}
_res2 = _follow(_hs2, 'p')
check('D8 ★★ 行为：多候选取 priority 最小（early），且下一间有 trigger=1 边 ⇒ 不自动续走',
      _res2 == 'early' and _hs2.scene.calls == ['early'], star=True,
      detail='res=%r calls=%r' % (_res2, _hs2.scene.calls))
_hs3 = _Host()
_hs3.scene = _FakeScene()
_hs3.__dict__['_scene_routes'] = {'routes': [
    {'when_scene': 'm', 'when_door': 'd', 'to': 'n', 'priority': 1,
     '_original': {'kind': 'oneshot_transfer', 'trigger': 1}},
    {'when_scene': 'm', 'when_door': 'a', 'to': 'x', 'priority': 2,
     '_original': {'kind': 'oneshot_transfer', 'trigger': 3}},
]}
_res3 = _follow(_hs3, 'm')
check('D9 ★ 行为：混合房（有玩家可触发的 trigger=1 边）⇒ 一次也不自动跳（不把能逛的房跳走）',
      _res3 == 'm' and _hs3.scene.calls == [], detail='res=%r calls=%r' % (_res3, _hs3.scene.calls))
_hs4 = _Host()
_hs4.scene = _FakeScene()
_res4 = _follow(_hs4, 'oneshot.mainline.Start')
check('D10 ★ 行为：非 oneshot（无 _scene_routes / 没边）⇒ 原样返回、不 switch',
      _res4 == 'oneshot.mainline.Start' and _hs4.scene.calls == [])

# ===========================================================================
#  E · 自检
# ===========================================================================
_taut = []
_self = ast.parse(rd(os.path.abspath(__file__)))
for n in ast.walk(_self):
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'check':
        if len(n.args) >= 2 and isinstance(n.args[1], ast.Constant) \
                and n.args[1].value in (True, 1):
            _taut.append(getattr(n, 'lineno', '?'))
check('E1 ★★★ 本文件**无恒真判据**（AST 查 `check(..., True)`）', not _taut,
      star=True, detail='命中行=%r' % (_taut,))
check('E2 ★ 断言条数记账一致', ok + fail >= 35, detail='ok=%d fail=%d' % (ok, fail))

print('')
print(u'结论：%d PASS / %d FAIL' % (ok, fail))
sys.exit(1 if fail else 0)
