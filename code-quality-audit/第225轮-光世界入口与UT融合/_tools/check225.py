# -*- coding: utf-8 -*-
u"""check225.py —— 第225轮回归锁：**光世界入口 + UT/UTY 融合 + Outertale 电梯**。

守什么
------
A. 路由表新段（priority 9111~9569，459 条）：
   · 6 条 `light_entry`（五章各一条光世界 → 暗世界的原作触发点；ch1 两条）；
   · 441 条 `uty_doorway`（第65轮 `uty_topology65.json` 的 444 条 resolved 边**去掉 3 条自环**后逐条对账）；
   · 3 条自环边（`from == to`）**不生成路由**：原作 `room_goto(同一间)` = 重开房间，
     本项目 `switch(同一间)` 玩家看不出变化 ⇒ 落成虚拟门就是"按了没反应"的假门；
   · 10 条 `uty_link`（UT↔UTY 5 对双向）；
   · 2 条 `elevator_link`（UT→Outertale 上行 + 回程）。
B. 场景物件：五章光世界各 1 扇 `obj_dark_door`（sprite 真实存在、不挡门口）；
   ch1 校门那扇是**既有** `obj_darkdoor`（不新加）。
C. 代码接线：`item_interact`（`ElevatorProp` / `build_virtual_doors` / `build_elevator_props` /
   `build_props(on_ride=)`）、`elevator_ride`（74800ms 四拍 / 4320px / 60px·s⁻¹）、
   `main`（`_elevator_ride_start` / `_advance_elevator_ride` / `_inject_extra_ops`）、
   `_extra_ops.json`（电梯外景 6 件 ×2 + 虚拟门贴图）、`_link.json` wiring=wired。
D. 可达性（图）：UT→Outertale 电梯、UT↔UTY 对接、五章光世界→暗世界 —— 全部真能走到；
   并做负控制（删掉新边就不可达 ⇒ 判据有鉴别力）。
E. 自检：无恒真判据（AST）/ 无 BOM / 无 U+FFFD / 判据名不带计数标记。

跑法::

  C:\\Python311\\python.exe code-quality-audit\\第225轮-光世界入口与UT融合\\_tools\\check225.py
"""
import ast
import collections
import inspect
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROUND = os.path.abspath(os.path.join(HERE, '..'))
ROOT = os.path.abspath(os.environ.get('RALSEI_ROUND225_ROOT')
                       or os.path.join(ROUND, '..', '..'))
PKG = os.path.join(ROOT, 'ralsei_pet')
SC = os.path.join(PKG, 'assets', 'scenes')
MODULES = os.path.join(PKG, 'modules')
MAIN = os.path.join(PKG, 'src', 'main.py')
ELEV = os.path.join(PKG, 'assets', 'elevator')
EV65 = os.path.join(ROOT, 'code-quality-audit', '第65轮-黄魂并入Undertale大地图',
                    '_evidence', 'uty_topology65.json')

sys.path.insert(0, MODULES)
import item_interact as II       # noqa: E402
import elevator_ride as ER       # noqa: E402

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


def jl(p):
    return json.loads(rd(p))


# ===========================================================================
#  载入
# ===========================================================================
ROUTES = jl(os.path.join(SC, '_routes.json'))
RL = ROUTES.get('routes') or []
IDX = jl(os.path.join(SC, '_index.json'))
SCENES = {}
for _ch, _cv in IDX['chapters'].items():
    for _aid, _av in (_cv.get('areas') or {}).items():
        for _sid in (_av.get('scenes') or {}):
            SCENES[_sid] = _ch
UTY_ZONE = jl(os.path.join(SC, '_zone.uty.rooms.json'))['scenes']
UT_ZONE = jl(os.path.join(SC, '_zone.ut.rooms.json'))['scenes']
TOPO = jl(EV65)
LINK = jl(os.path.join(ELEV, '_link.json'))
EXTRA = jl(os.path.join(SC, '_extra_ops.json'))

PRIO_LO, PRIO_HI = 9111, 9569
NEW = [r for r in RL if isinstance(r, dict) and isinstance(r.get('priority'), int)
       and PRIO_LO <= r['priority'] <= PRIO_HI]


def _kind(r):
    return (r.get('_original') or {}).get('kind')


LE = [r for r in NEW if _kind(r) == 'light_entry']
UD = [r for r in NEW if _kind(r) == 'uty_doorway']
UL = [r for r in NEW if _kind(r) == 'uty_link']
EL = [r for r in NEW if _kind(r) == 'elevator_link']

# ===========================================================================
#  A · 路由表新段
# ===========================================================================
print(u'== A. 路由表新段（priority %d~%d）==' % (PRIO_LO, PRIO_HI))
check(u'A1 新段 %d 条 == 459（light_entry %d / uty_doorway %d / uty_link %d / elevator_link %d），'
      u'priority 连续无洞、无重复'
      % (len(NEW), len(LE), len(UD), len(UL), len(EL)),
      len(NEW) == 459 and len(LE) == 6 and len(UD) == 441 and len(UL) == 10
      and len(EL) == 2
      and sorted(r['priority'] for r in NEW) == list(range(PRIO_LO, PRIO_HI + 1)),
      detail='NEW=%d LE=%d UD=%d UL=%d EL=%d' % (len(NEW), len(LE), len(UD), len(UL), len(EL)))

_bad_shape = [r for r in NEW
              if not (isinstance(r.get('when_scene'), str) and r['when_scene']
                      and isinstance(r.get('to'), str) and r['to']
                      and isinstance(r.get('when_src'), str) and r['when_src']
                      and r.get('when_door') is None
                      and isinstance(r.get('_original'), dict)
                      and isinstance(r.get('reason'), str) and r['reason'])]
check(u'A2 每条新边：when_scene/to/when_src 非空、when_door 为 None、带 _original 与 reason',
      not _bad_shape, detail=repr(_bad_shape[:2]))

_bad_scene = [r for r in NEW if r['when_scene'] not in SCENES or r['to'] not in SCENES]
check(u'A3 每条新边的两端都是已登记场景（越界 %d）' % len(_bad_scene),
      not _bad_scene, detail=repr(_bad_scene[:2]))

# ---- light_entry ----
_le_ch = collections.Counter((r.get('_original') or {}).get('chapter') for r in LE)
check(u'A4 光世界入口 6 条：五章各 >=1（ch1 两条：校门 → 储物间 → 暗世界），'
      u'code 全是 gml_*、orig_obj 非空、房间号 int 且不自环',
      len(LE) == 6 and set(_le_ch) == {'ch1', 'ch2', 'ch3', 'ch4', 'ch5'}
      and _le_ch['ch1'] == 2
      and all(str((r['_original'] or {}).get('code') or '').startswith('gml_')
              and (r['_original'] or {}).get('orig_obj')
              and isinstance((r['_original'] or {}).get('src_room_id'), int)
              and isinstance((r['_original'] or {}).get('dst_room_id'), int)
              and (r['_original'] or {}).get('src_room_id')
              != (r['_original'] or {}).get('dst_room_id')
              for r in LE),
      detail=repr(dict(_le_ch)))

_le_pairs = {(r['when_scene'], r['to']) for r in LE}
_le_want = {
    ('ch1.hometown.schooldoor', 'ch1.hometown.insidecloset'),
    ('ch1.hometown.insidecloset', 'ch1.dark_world.dark1'),
    ('ch2.kris_room.kris_s_room', 'ch2.cyber_field.dw_cyber_intro_1'),
    ('ch3.home.torhouse', 'ch3.tv_world.dw_tv_cutscene1g'),
    ('ch4.home.torhouse', 'ch4.dark_sanctuary.dark_sanctuary_1_atrium'),
    ('ch5.kris_room.kris_s_room', 'ch5.dark_world.dark_world'),
}
check(u'A5 光世界入口的 6 对 (场景, 目标) 逐条等于定稿表（ch1 校门/储物间两条来自 GML 全文）',
      _le_pairs == _le_want, detail=repr(sorted(_le_pairs - _le_want)))

# ---- uty_doorway：与第65轮 resolved 边逐条对账（自环那 3 条不生成路由）----
_topo_edges = [e for e in TOPO['edges'] if e.get('to') is not None]
_topo_self = {(e['from'], e['to'], e['via']) for e in _topo_edges if e['from'] == e['to']}
_topo_set = {(e['from'], e['to'], e['via']) for e in _topo_edges} - _topo_self
_ud_set = {((r['_original'] or {}).get('src_room_id'), (r['_original'] or {}).get('dst_room_id'),
            (r['_original'] or {}).get('via')) for r in UD}
check(u'A6 UTY 内部边 441 条 == 第65轮 resolved 边 − 自环 %d 条（逐条 (from,to,via) 对账：缺 %d / 多 %d）'
      % (len(_topo_self), len(_topo_set - _ud_set), len(_ud_set - _topo_set)),
      len(_topo_self) == 3 and len(_ud_set) == 441 and _ud_set == _topo_set
      and not any(r['when_scene'] == r['to'] for r in UD),
      detail=repr(sorted(_topo_set - _ud_set)[:3]))

_ud_bad = [r for r in UD
           if r.get('work') != 'uty'
           or (r['_original'] or {}).get('rule') not in ('cc-nextroom', 'uncond')
           or not isinstance((r['_original'] or {}).get('door_x'), int)
           or not isinstance((r['_original'] or {}).get('door_y'), int)
           or r['when_scene'] not in UTY_ZONE or r['to'] not in UTY_ZONE
           or r['when_src'] != (r['_original'] or {}).get('via')]
check(u'A7 UTY 内部边：work=uty / rule 合法 / 门坐标 int / 两端都在 uty zone / when_src==via',
      not _ud_bad, detail=repr(_ud_bad[:2]))

# 门坐标必须与第65轮实例表一致（同房多扇 obj_doorway 靠它消歧）
_DOORINST = jl(os.path.join(ROUND, '_evidence', 'uty_doorinst65.json'))
_inst_by_room = {}
for _rm in _DOORINST['rooms']:
    _seen = {}
    for _dd in (_rm.get('doors') or []):
        _seen.setdefault(_dd.get('id'), _dd)
    _inst_by_room[_rm['index']] = list(_seen.values())
_xy_bad = []
for r in UD:
    o = r['_original']
    hit = [d for d in _inst_by_room.get(o['src_room_id'], [])
           if d.get('obj') == o['via'] and d.get('x') == o['door_x']
           and d.get('y') == o['door_y']]
    if not hit:
        _xy_bad.append((o['src_room_id'], o['via'], o['door_x'], o['door_y']))
check(u'A8 每条 uty_doorway 的门坐标都能在第65轮实例表里找到同 (房, 对象, x, y) 的实例（坏 %d）'
      % len(_xy_bad), not _xy_bad, detail=repr(_xy_bad[:3]))

# 同房多扇门：坐标必须两两不同（否则 _pick_by_pos 挑不出唯一）
_by_room = collections.defaultdict(list)
for r in UD:
    _by_room[r['when_scene']].append(((r['_original'] or {}).get('door_x'),
                                      (r['_original'] or {}).get('door_y')))
_dup_xy = [(s, v) for s, v in _by_room.items() if len(set(v)) != len(v)]
check(u'A9 同场景内 uty_doorway 的门坐标两两不同（重复 %d 个场景）—— 否则 _pick_by_pos 挑不出唯一'
      % len(_dup_xy), not _dup_xy, detail=repr(_dup_xy[:2]))

# ---- uty_link ----
_ul_pairs = collections.Counter((r['_original'] or {}).get('pair') for r in UL)
check(u'A10 UT↔UTY 对接 10 条 = 5 对 × 双向（遗迹/雪镇/瀑布/热域/新家），'
      u'每条 src_work/dst_work 相反、门坐标 int、两端场景前缀对得上',
      len(UL) == 10 and set(_ul_pairs) == {'ruins', 'snowdin', 'waterfall', 'hotland', 'newhome'}
      and all(v == 2 for v in _ul_pairs.values())
      and all((r['_original'] or {}).get('src_work') != (r['_original'] or {}).get('dst_work')
              and isinstance((r['_original'] or {}).get('door_x'), int)
              and isinstance((r['_original'] or {}).get('door_y'), int)
              and r['when_scene'].startswith((r['_original'] or {}).get('src_work') + '.')
              and r['to'].startswith((r['_original'] or {}).get('dst_work') + '.')
              for r in UL),
      detail=repr(dict(_ul_pairs)))

# ---- elevator_link ----
_el_dir = {r['_original'].get('direction'): r for r in EL}
check(u'A11 Outertale 电梯 2 条：up = ut.rooms.room_area1 → outertale.wastelands.w_start，'
      u'down = 反向；link 都是 ut-ot-elevator、via 都是 obj_elevator',
      len(EL) == 2 and set(_el_dir) == {'up', 'down'}
      and _el_dir['up']['when_scene'] == 'ut.rooms.room_area1'
      and _el_dir['up']['to'] == 'outertale.wastelands.w_start'
      and _el_dir['down']['when_scene'] == 'outertale.wastelands.w_start'
      and _el_dir['down']['to'] == 'ut.rooms.room_area1'
      and all(r['_original'].get('link') == 'ut-ot-elevator'
              and r.get('when_src') == 'obj_elevator' for r in EL),
      detail=repr(sorted(_el_dir)))

# ===========================================================================
#  B · 场景物件（五章光世界暗门）
# ===========================================================================
print(u'')
print(u'== B. 场景物件（光世界暗门）==')


def _scene_obj(sid):
    ch = SCENES.get(sid)
    if not ch:
        return None
    if ch in ('ut', 'uty', 'outertale', 'oneshot'):
        zf = os.path.join(SC, '_zone.%s.%s.json' % (ch, sid.split('.')[1]))
        if os.path.exists(zf):
            return jl(zf)['scenes'].get(sid)
    p = os.path.join(SC, sid + '.json')
    if os.path.exists(p):
        return jl(p)
    for f in os.listdir(SC):
        if f.startswith('_zone.%s.' % ch) and f.endswith('.json'):
            z = jl(os.path.join(SC, f))
            if sid in (z.get('scenes') or {}):
                return z['scenes'][sid]
    return None


_DARK = ['ch1.hometown.insidecloset', 'ch2.kris_room.kris_s_room', 'ch3.home.torhouse',
         'ch4.home.torhouse', 'ch5.kris_room.kris_s_room']
_have_dark = []
for sid in _DARK:
    sc = _scene_obj(sid) or {}
    hits = [o for o in (sc.get('objects') or [])
            if isinstance(o, dict) and o.get('src') == 'obj_dark_door']
    if len(hits) == 1 and hits[0].get('sprite') == 'objs/spr_darkdoor_0.png':
        _have_dark.append(sid)
check(u'B1 五章光世界各 1 扇 obj_dark_door（sprite = objs/spr_darkdoor_0.png，恰好 1 扇）',
      _have_dark == _DARK, detail=repr(_have_dark))

_spr_ok = os.path.isfile(os.path.join(SC, 'objs', 'spr_darkdoor_0.png'))
check(u'B2 暗门贴图 objs/spr_darkdoor_0.png 真在盘上', _spr_ok)

_sd = _scene_obj('ch1.hometown.schooldoor') or {}
_sd_hits = [o for o in (_sd.get('objects') or [])
            if isinstance(o, dict) and o.get('src') == 'obj_darkdoor']
check(u'B3 ch1 校门那扇用**既有** obj_darkdoor（不新加 obj_dark_door；恰好 1 个）',
      len(_sd_hits) == 1 and not [o for o in (_sd.get('objects') or [])
                                  if isinstance(o, dict) and o.get('src') == 'obj_dark_door'],
      detail=repr(_sd_hits[:1]))

# 不挡门口：暗门与同场景既有门/入口对象的距离 >= 40px
_NEAR = 40
_block = []
for sid in _DARK:
    sc = _scene_obj(sid) or {}
    dark = [o for o in (sc.get('objects') or [])
            if isinstance(o, dict) and o.get('src') == 'obj_dark_door']
    doors = [o for o in (sc.get('objects') or [])
             if isinstance(o, dict) and str(o.get('src') or '').startswith('obj_door')
             and o.get('src') != 'obj_dark_door']
    for d in dark:
        for o in doors:
            dx = abs(d['pos'][0] - o['pos'][0])
            dy = abs(d['pos'][1] - o['pos'][1])
            if dx < _NEAR and dy < _NEAR:
                _block.append((sid, d['pos'], o['src'], o['pos']))
check(u'B4 暗门不挡门口：与同场景既有门/入口对象至少隔 %dpx（命中 %d）' % (_NEAR, len(_block)),
      not _block, detail=repr(_block[:3]))

# ===========================================================================
#  C · 代码接线
# ===========================================================================
print(u'')
print(u'== C. 代码接线 ==')
check(u'C1 item_interact：KIND_LABEL 有 elevator、PROP_CLASSES[obj_elevator] 判成 elevator',
      II.KIND_LABEL.get('elevator') == u'电梯'
      and (II.PROP_CLASSES.get('obj_elevator') or {}).get('kind') == 'elevator'
      and (II.classify('obj_elevator') or {}).get('kind') == 'elevator')

_sig = inspect.signature(II.build_props)
check(u'C2 build_props 接受 on_ride 参数（默认 None）',
      'on_ride' in _sig.parameters and _sig.parameters['on_ride'].default is None)

check(u'C3 item_interact 有 ElevatorProp / build_virtual_doors / build_elevator_props',
      all(hasattr(II, n) for n in ('ElevatorProp', 'build_virtual_doors',
                                   'build_elevator_props')))


def _scene_stub(sid):
    sc = dict(_scene_obj(sid) or {})
    sc['scene_id'] = sid
    return sc


_calls = []


def _on_enter(sid, door=None):
    _calls.append(('enter', sid))
    return True


def _on_ride(target, direction):
    _calls.append(('ride', target, direction))
    return True


_p_ruins1 = II.build_props(_scene_stub('uty.rooms.rm_ruins01'), 'uty', 'unknown',
                           on_enter=_on_enter, routes=ROUTES, on_ride=_on_ride)
_tg = sorted(getattr(p, 'target_scene', None) for p in _p_ruins1
             if type(p).__name__ == 'DoorProp')
check(u'C4 uty.rooms.rm_ruins01 建出 2 扇虚拟门（同房两扇 obj_doorway 按坐标消歧：'
      u'→ rm_ruins00 / rm_ruins02）',
      _tg == ['uty.rooms.rm_ruins00', 'uty.rooms.rm_ruins02'], detail=repr(_tg))

_p_area1 = II.build_props(_scene_stub('ut.rooms.room_area1'), 'ut', 'unknown',
                          on_enter=_on_enter, routes=ROUTES, on_ride=_on_ride)
_el1 = [p for p in _p_area1 if type(p).__name__ == 'ElevatorProp']
check(u'C5 ut.rooms.room_area1 建出 1 部电梯（target=outertale.wastelands.w_start / direction=up）',
      len(_el1) == 1 and _el1[0].target_scene == 'outertale.wastelands.w_start'
      and _el1[0].direction == 'up',
      detail=repr([(p.target_scene, p.direction) for p in _el1]))

_p_ot = II.build_props(_scene_stub('outertale.wastelands.w_start'), 'outertale', 'unknown',
                       on_enter=_on_enter, routes=ROUTES, on_ride=_on_ride)
_el2 = [p for p in _p_ot if type(p).__name__ == 'ElevatorProp']
check(u'C6 outertale.wastelands.w_start 建出回程电梯（target=ut.rooms.room_area1 / direction=down）',
      len(_el2) == 1 and _el2[0].target_scene == 'ut.rooms.room_area1'
      and _el2[0].direction == 'down',
      detail=repr([(p.target_scene, p.direction) for p in _el2]))

# 没接 on_ride ⇒ 不建电梯（不造假电梯）
_p_noride = II.build_props(_scene_stub('ut.rooms.room_area1'), 'ut', 'unknown',
                           on_enter=_on_enter, routes=ROUTES, on_ride=None)
check(u'C7 负控制：没接 on_ride ⇒ 电梯不建（不造假电梯）',
      not [p for p in _p_noride if type(p).__name__ == 'ElevatorProp'])

# ElevatorProp.on_interact 真调 on_ride
_calls[:] = []
_ep = II.ElevatorProp('k', 'obj_elevator', target_scene='outertale.wastelands.w_start',
                      direction='up', on_ride=_on_ride)
_r = _ep.on_interact()
check(u'C8 ElevatorProp.on_interact 调 on_ride(target, direction) 并返回 True',
      _r is True and _calls == [('ride', 'outertale.wastelands.w_start', 'up')],
      detail=repr(_calls))
_ep2 = II.ElevatorProp('k2', 'obj_elevator', target_scene='x', direction='up', on_ride=None)
check(u'C9 负控制：ElevatorProp 没接 on_ride ⇒ on_interact 返回 False（不谎报"坐上了"）',
      _ep2.on_interact() is False)

# ---- elevator_ride 模块 ----
check(u'C10 elevator_ride：TOTAL_MS == 74800、四拍之和 == TOTAL_MS、'
      u'SHAFT_H == 60px/s × 72s == 4320、屏数 == 18',
      ER.TOTAL_MS == 74800 and sum(ms for _p, ms in ER.PHASES) == ER.TOTAL_MS
      and abs(ER.SHAFT_H - 60.0 * 72.0) < 1e-9
      and abs(ER.SHAFT_H / ER.SCREEN_PX - 18.0) < 1e-9
      and [p for p, _m in ER.PHASES] == ['door_close', 'ascend', 'arrive', 'door_open'],
      detail='TOTAL=%r SHAFT=%r' % (ER.TOTAL_MS, ER.SHAFT_H))

_ph = [ER.phase_at(t)['phase'] for t in (0, 799, 800, 72799, 72800, 73999, 74000, 74799, 74800)]
check(u'C11 四拍边界：0/799→door_close、800→ascend、72800→arrive、74000→door_open、74800→done',
      _ph == ['door_close', 'door_close', 'ascend', 'ascend', 'arrive', 'arrive',
              'door_open', 'door_open', 'done'],
      detail=repr(_ph))

_p0 = ER.door_closed_p(0)
_p400 = ER.door_closed_p(400)
_p800 = ER.door_closed_p(800)
_p74000 = ER.door_closed_p(74000)
_p74400 = ER.door_closed_p(74400)
_p74800 = ER.door_closed_p(74800)
check(u'C12 门合进度：0→0.5→1（关门拍）、上升/到顶恒 1、开门拍 1→0.5→0',
      abs(_p0) < 1e-9 and abs(_p400 - 0.5) < 1e-9 and abs(_p800 - 1.0) < 1e-9
      and abs(_p74000 - 1.0) < 1e-9 and abs(_p74400 - 0.5) < 1e-9 and abs(_p74800) < 1e-9,
      detail='%r %r %r %r %r %r' % (_p0, _p400, _p800, _p74000, _p74400, _p74800))

_o1 = ER.shaft_offset(800 + 1000)
_o2 = ER.shaft_offset(800 + 3000)
check(u'C13 井道滚动：上升拍 60px/s（上升 1s→60px、3s→180px），到顶后停在 4320px',
      abs(_o1 - 60.0) < 1e-9 and abs(_o2 - 180.0) < 1e-9
      and abs(ER.shaft_offset(72800) - 4320.0) < 1e-9,
      detail='%r %r %r' % (_o1, _o2, ER.shaft_offset(72800)))

_ops = ER.plan_ride(30000, 320, 240)
_kinds = sorted(set(o.get('kind') for o in _ops))
_names = set(o.get('name') for o in _ops)
check(u'C14 plan_ride 产出非空指令（kind 合法、素材名都在 ../elevator/ 下且文件真在）',
      len(_ops) >= 40 and set(_kinds) <= {'obj', 'room_fill'}
      and all(isinstance(o.get('rect'), tuple) and len(o['rect']) == 4 for o in _ops)
      and all(os.path.isfile(os.path.normpath(os.path.join(SC, n.replace('/', os.sep))))
              for n in _names if isinstance(n, str)),
      detail='ops=%d kinds=%r' % (len(_ops), _kinds))

_ops640 = ER.plan_ride(30000, 640, 480)
check(u'C15 plan_ride 的 rect 随 view 等比缩放（320→640 时同一条指令 rect 翻倍）',
      _ops640[0]['rect'] == tuple(v * 2 for v in _ops[0]['rect']),
      detail='%r vs %r' % (_ops[0]['rect'], _ops640[0]['rect']))

_ops_arr = ER.plan_ride(73400, 320, 240)
check(u'C16 到顶拍（arrive）多出「压黑 + 电梯顶淡入」两条（room_fill + bg_elevtop）',
      any(o.get('kind') == 'room_fill' for o in _ops_arr)
      and any(o.get('name') == '../elevator/bg_elevtop_0.png' for o in _ops_arr)
      and not any(o.get('kind') == 'room_fill' for o in _ops),
      detail='arrive=%d ascend=%d' % (len(_ops_arr), len(_ops)))

check(u'C17 plan_ride 非法 view ⇒ []（不抛）',
      ER.plan_ride(0, 0, 0) == [] and ER.plan_ride(0, None, None) == [])

# ---- main.py 静态接线 ----
_src = rd(MAIN)
check(u'C18 main.py 有 _elevator_ride_start / _advance_elevator_ride / _inject_extra_ops / '
      u'_load_extra_ops 四个方法',
      all(('def %s(' % n) in _src for n in ('_elevator_ride_start', '_advance_elevator_ride',
                                            '_inject_extra_ops', '_load_extra_ops')))
check(u'C19 main.py：_rebuild_item_props 传 on_ride=self._elevator_ride_start；'
      u'update_movement 调 _advance_elevator_ride；_update_scene_layer 调 plan_ride 与 _inject_extra_ops',
      'on_ride=self._elevator_ride_start' in _src
      and 'self._advance_elevator_ride(current_time * 1000.0)' in _src
      and 'elevator_ride_mod.plan_ride(' in _src
      and 'self._inject_extra_ops(plan, state, canvas)' in _src)

# ---- _extra_ops.json ----
_ex_sc = EXTRA.get('scenes') or {}
_ex_bad = []
for _sid, _ops in _ex_sc.items():
    if _sid not in SCENES:
        _ex_bad.append((_sid, 'scene'))
        continue
    for o in _ops:
        sp = o.get('sprite')
        if not (isinstance(sp, str) and sp):
            _ex_bad.append((_sid, 'sprite'))
            continue
        p = os.path.normpath(os.path.join(SC, sp.replace('/', os.sep)))
        if not os.path.isfile(p):
            _ex_bad.append((_sid, sp))
#: ★ 第225轮修订：3 条自环边不生成路由 ⇒ 门贴图跟着少 3 条、少 1 个场景（240→239 / 466→463）。
check(u'C20 _extra_ops.json：%d 个场景 / %d 条，场景都已登记、sprite 文件全在盘上（坏 %d）'
      % (len(_ex_sc), sum(len(v) for v in _ex_sc.values()), len(_ex_bad)),
      len(_ex_sc) >= 239 and sum(len(v) for v in _ex_sc.values()) >= 463
      and not _ex_bad, detail=repr(_ex_bad[:3]))

_el_ops = [o for o in (_ex_sc.get('ut.rooms.room_area1') or [])
           if str(o.get('sprite') or '').startswith('../elevator/')]
_ot_ops = [o for o in (_ex_sc.get('outertale.wastelands.w_start') or [])
           if str(o.get('sprite') or '').startswith('../elevator/')]
check(u'C21 电梯外景：ut.rooms.room_area1 与 outertale.wastelands.w_start 各 6 件（bottom/leg/unit/armL/armR/top）',
      len(_el_ops) == 6 and len(_ot_ops) == 6
      and {os.path.basename(o['sprite']) for o in _el_ops}
      == {'bg_elevbottom_0.png', 'bg_elevleg_0.png', 'bg_elevunit_0.png',
          'bg_elevarmL_0.png', 'bg_elevarmR_0.png', 'bg_elevtop_0.png'},
      detail='%d / %d' % (len(_el_ops), len(_ot_ops)))

_wr = LINK.get('wiring') or {}
check(u'C22 _link.json wiring 已翻面：status=wired、not_yet 空、wired_round=225',
      _wr.get('status') == 'wired' and not (_wr.get('not_yet') or [])
      and _wr.get('wired_round') == 225)

# ===========================================================================
#  D · 可达性（图）
# ===========================================================================
print(u'')
print(u'== D. 可达性（图）==')


def _reach(edges, start, limit=20000):
    g = collections.defaultdict(set)
    for a, b in edges:
        g[a].add(b)
    seen = {start}
    dq = collections.deque([start])
    while dq and len(seen) < limit:
        cur = dq.popleft()
        for nxt in g.get(cur, ()):
            if nxt not in seen:
                seen.add(nxt)
                dq.append(nxt)
    return seen


_ALL_E = [(r['when_scene'], r['to']) for r in RL
          if isinstance(r, dict) and r.get('when_scene') and r.get('to')]
_OLD_E = [(r['when_scene'], r['to']) for r in RL
          if isinstance(r, dict) and r.get('when_scene') and r.get('to')
          and not (isinstance(r.get('priority'), int) and PRIO_LO <= r['priority'] <= PRIO_HI)]

_r_all = _reach(_ALL_E, 'ut.rooms.room_area1')
check(u'D1 从 ut.rooms.room_area1 出发能走到 outertale.wastelands.w_start（电梯边真接上）',
      'outertale.wastelands.w_start' in _r_all)
_r_old = _reach(_OLD_E, 'ut.rooms.room_area1')
check(u'D2 负控制：删掉第225轮新段后走不到 outertale.wastelands.w_start（判据有鉴别力）',
      'outertale.wastelands.w_start' not in _r_old)

_r_uty = _reach(_ALL_E, 'ut.rooms.room_ruins1')
_uty_nodes = set(UTY_ZONE)
_uty_hit = _r_uty & _uty_nodes
check(u'D3 从 ut.rooms.room_ruins1 出发能走到 UTY 遗迹链（rm_ruins00~04，%d 间）'
      u'—— 第65轮 444 条边（去掉 3 条自环后 441 条）只连成 11 个连通块（最大 128 间），遗迹链到 rm_ruins04 为止'
      % len(_uty_hit),
      {'uty.rooms.rm_ruins00', 'uty.rooms.rm_ruins01', 'uty.rooms.rm_ruins02',
       'uty.rooms.rm_ruins03', 'uty.rooms.rm_ruins04'} <= _uty_hit,
      detail=repr(sorted(_uty_hit)))

_r_uty_old = _reach(_OLD_E, 'ut.rooms.room_ruins1')
check(u'D4 负控制：删掉第225轮新段后一个 UTY 场景都走不到',
      len(_r_uty_old & _uty_nodes) == 0)

# UT↔UTY 的 5 对对接边：两个方向都真在（不是单向）
_ul_missing = [(r['when_scene'], r['to']) for r in UL
               if (r['when_scene'], r['to']) not in set(_ALL_E)]
check(u'D5 UT↔UTY 对接 10 条边都在图里（5 对双向，缺 %d）' % len(_ul_missing),
      not _ul_missing, detail=repr(_ul_missing[:3]))

_dark_ok = []
for ch, start, goal in (
        ('ch1', 'ch1.hometown.schooldoor', 'ch1.dark_world.dark1'),
        ('ch2', 'ch2.kris_room.kris_s_room', 'ch2.cyber_field.dw_cyber_intro_1'),
        ('ch3', 'ch3.home.torhouse', 'ch3.tv_world.dw_tv_cutscene1g'),
        ('ch4', 'ch4.home.torhouse', 'ch4.dark_sanctuary.dark_sanctuary_1_atrium'),
        ('ch5', 'ch5.kris_room.kris_s_room', 'ch5.dark_world.dark_world')):
    if goal in _reach(_ALL_E, start):
        _dark_ok.append(ch)
check(u'D6 五章光世界入口都能走到各自的暗世界第一间（%r）' % (_dark_ok,),
      _dark_ok == ['ch1', 'ch2', 'ch3', 'ch4', 'ch5'])

# ===========================================================================
#  E · 自检
# ===========================================================================
print(u'')
print(u'== E. 自检 ==')
_taut = []
_self = ast.parse(rd(os.path.abspath(__file__)))
for _n in ast.walk(_self):
    if isinstance(_n, ast.Call) and isinstance(_n.func, ast.Name) and _n.func.id == 'check':
        if len(_n.args) >= 2 and isinstance(_n.args[1], ast.Constant) \
                and _n.args[1].value in (True, 1):
            _taut.append(getattr(_n, 'lineno', '?'))
check(u'E1 本文件无恒真判据（AST 查 check(..., True)）', not _taut, detail='命中行=%r' % (_taut,))
check(u'E2 判据名里没有自带的计数标记字样（防污染 run_all 的 PASS 计数）',
      not [x for x in L if any(t in x for t in ('[PASS] [', '[FAIL] ['))])
_raw = io.open(os.path.join(SC, '_routes.json'), 'rb').read()
check(u'E3 _routes.json 无 BOM、无 U+FFFD',
      not _raw.startswith(b'\xef\xbb\xbf') and u'\ufffd' not in _raw.decode('utf-8'))
check(u'E4 断言条数记账一致（>= 40）', ok + fail >= 40, detail='ok=%d fail=%d' % (ok, fail))

print('')
print(u'结论：%d PASS / %d FAIL' % (ok, fail))
sys.exit(1 if fail else 0)
