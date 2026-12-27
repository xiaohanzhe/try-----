# -*- coding: utf-8 -*-
u"""第225轮 · 光世界入口 + UT/UTY 融合 + Outertale 电梯（数据侧）。

## 这一轮落什么

  ① **Deltarune 光世界入口**（6 条 `light_entry`，priority 9111~9116）
     五章各一条「光世界 → 暗世界」的原作触发点（第42轮 `conn42b` 的 room_goto 证据；
     ch1 两条来自第186轮 `trans_codes186.json` 的 GML 全文）：
       ch1 `ch1.hometown.schooldoor`  · `obj_darkdoor`  → `ch1.hometown.insidecloset`
       ch1 `ch1.hometown.insidecloset`· `obj_dark_door` → `ch1.dark_world.dark1`
       ch2 `ch2.kris_room.kris_s_room`· `obj_dark_door` → `ch2.cyber_field.dw_cyber_intro_1`
       ch3 `ch3.home.torhouse`        · `obj_dark_door` → `ch3.tv_world.dw_tv_cutscene1g`
       ch4 `ch4.home.torhouse`        · `obj_dark_door` → `ch4.dark_sanctuary.dark_sanctuary_1_atrium`
       ch5 `ch5.kris_room.kris_s_room`· `obj_dark_door` → `ch5.dark_world.dark_world`
     ★ 用户口径：「光世界的相对应入口可以独立做出来一个暗门放在那，这样保留了光世界，
       也不至于进不去暗世界」＋「有些触发点是在光世界对应场景的入口，把他适当的挪个地方，
       以不至于挡着玩家」⇒ 5 个光世界场景各补一扇 `obj_dark_door`（`objs/spr_darkdoor_0.png`），
       落点避开门口/玩家站位（见 `DARK_DOOR_OBJS` 的 why）。
       ch1 校门那扇用**既有** `obj_darkdoor`（原作就是它），不新加物件。

  ② **UTY 并入 UT 世界**（441 条 `uty_doorway`，priority 9117~9557）
     第65轮 `uty_topology65.json` 的 444 条 resolved 边（443 条 `cc-nextroom` + 1 条 `uncond`）
     **去掉 3 条自环**（`from == to`：`rm_snowdin_07_yellow` / `rm_dunes_07` /
     `rm_flashback_01` —— 原作 `room_goto(同一间)` = 重开房间，本项目 `switch(同一间)`
     玩家看不出任何变化，落成虚拟门就是"按了没反应"的假门 ⇒ 不生成，见
     `build_uty_doorways` 的 docstring）。
     `when_src` = 边的 `via` 对象；`_original.door_x/door_y` = 第65轮实例表
     （`_evidence/uty_doorinst65.json`）里那扇门的**真实坐标** —— 同房多扇 `obj_doorway`
     靠它走第170/172轮的 `_pick_by_pos` 消歧（152 个 (房, via) 组合有多个目标）。
     47 条 unresolved 不做（第65轮口径：证据不足不猜）。

  ③ **UT ↔ UTY 对接**（10 条 `uty_link`，priority 9558~9567）
     5 对同名区域各两条（双向）：遗迹 / 雪镇 / 瀑布 / 热域 / 新家。
     载体 = 虚拟门 `obj_uty_door`（`_extra_ops.json` 里画一扇 `spr_darkdoor_0.png`）。

  ④ **Outertale 电梯**（2 条 `elevator_link`，priority 9568~9569）
     `ut.rooms.room_area1` 的 `obj_elevator` → `outertale.wastelands.w_start`（上行）；
     回程 `outertale.wastelands.w_start` 的 `obj_elevator` → `ut.rooms.room_area1`（下行）。
     动画规格见 `ralsei_pet/assets/elevator/_link.json`（74800ms 四拍）。

  ⑤ **`_extra_ops.json`**（新文件，视觉层）
     UT / UTY / Outertale 的场景 `objects` 被第121轮（`check_objs121` 全量复算）与
     第44轮（`verify_objects44` 守恒）两把锁钉死 ⇒ 这三作的**新增视觉**不进 `objects`，
     另开一份「只画不交互」的叠加层：电梯外景 6 件（两处）+ 虚拟门的门贴图。

  ⑥ **`_link.json`**：`wiring.status` `spec_only` → `wired`（第225轮真接上了）。

## 纪律

  · **幂等**：先整段清空本轮 priority 区间（9111~9572）再按表重写；物件按 (src, pos) 判重。
  · **格式逐字节保持**：每个文件先做「空转往返自证」（不改内容 dump 一遍必须与原文完全相同）。
  · 每条新边都带 `_original` 出处，供 `check225` 对账。

用法：
    python apply225.py --check     # 只核验与预演，不写盘
    python apply225.py --write     # 写盘
"""
from __future__ import print_function

import argparse
import collections
import io
import json
import os
import re
import sys

HERE = os.path.abspath(os.path.dirname(__file__))
ROUND = os.path.abspath(os.path.join(HERE, '..'))
REPO = os.path.abspath(os.path.join(ROUND, '..', '..'))
SCENES = os.path.join(REPO, 'ralsei_pet', 'assets', 'scenes')
ELEV = os.path.join(REPO, 'ralsei_pet', 'assets', 'elevator')
EV = os.path.join(ROUND, '_evidence')

P_ROUTES = os.path.join(SCENES, '_routes.json')
P_INDEX = os.path.join(SCENES, '_index.json')
P_EXTRA = os.path.join(SCENES, '_extra_ops.json')
P_LINK = os.path.join(ELEV, '_link.json')
P_TOPO = os.path.join(REPO, 'code-quality-audit', '第65轮-黄魂并入Undertale大地图',
                      '_evidence', 'uty_topology65.json')
P_DOORINST = os.path.join(EV, 'uty_doorinst65.json')

PRIO_BASE = 9111

# ===========================================================================
#  ① 光世界入口（6 条）
# ===========================================================================
#: 每条：when_scene / when_src / to / chapter / code / cond / orig_obj /
#:       src_room_name / dst_room_name / src_room_id / dst_room_id / reason
LIGHT_ENTRY = [
    dict(when_scene='ch1.hometown.schooldoor', when_src='obj_darkdoor',
         to='ch1.hometown.insidecloset', chapter='ch1',
         code='gml_Object_obj_darkdoor_Step_0', cond='con == 25',
         orig_obj='obj_darkdoor',
         src_room_name='room_schooldoor', dst_room_name='room_insidecloset',
         src_room_id=31, dst_room_id=32,
         reason=u'原作 GML：`obj_darkdoor_Step_0` 的 `con == 25` 分支 '
                u'`room_goto(room_insidecloset)`（rid 32）—— 光世界校门那扇暗门进储物间。'),
    dict(when_scene='ch1.hometown.insidecloset', when_src='obj_dark_door',
         to='ch1.dark_world.dark1', chapter='ch1',
         code='gml_Object_obj_insideclosetcutscene_Step_0', cond='con == 31',
         orig_obj='obj_insideclosetcutscene',
         src_room_name='room_insidecloset', dst_room_name='room_dark1',
         src_room_id=32, dst_room_id=34,
         reason=u'原作 GML：`obj_insideclosetcutscene_Step_0` 的 `con == 31` 分支 '
                u'`scr_become_dark(); room_goto(room_dark1)`（rid 34）—— 储物间坠入暗世界第一间。'),
    dict(when_scene='ch2.kris_room.kris_s_room', when_src='obj_dark_door',
         to='ch2.cyber_field.dw_cyber_intro_1', chapter='ch2',
         code='gml_Object_obj_krisroom_Step_0', cond=None,
         orig_obj='obj_krisroom',
         src_room_name='room_krisroom', dst_room_name='room_dw_cyber_intro_1',
         src_room_id=18, dst_room_id=74,
         reason=u'原作 GML：`obj_krisroom_Step_0` 调 `room_goto(room_dw_cyber_intro_1)`'
                u'（rid 74）—— 第2章 Kris 房间的暗世界入口（第42轮 conn42b 取证）。'),
    dict(when_scene='ch3.home.torhouse', when_src='obj_dark_door',
         to='ch3.tv_world.dw_tv_cutscene1g', chapter='ch3',
         code='gml_Object_obj_ch3_couch_video_Other_70', cond=None,
         orig_obj='obj_ch3_couch_video',
         src_room_name='room_torhouse', dst_room_name='room_dw_tv_cutscene1g',
         src_room_id=18, dst_room_id=95,
         reason=u'原作 GML：`obj_ch3_couch_video_Other_70` 调 `room_goto(room_dw_tv_cutscene1g)`'
                u'（rid 95）—— 第3章客厅电视的暗世界入口（第42轮 conn42b 取证）。'),
    dict(when_scene='ch4.home.torhouse', when_src='obj_dark_door',
         to='ch4.dark_sanctuary.dark_sanctuary_1_atrium', chapter='ch4',
         code='gml_Object_obj_ch4_PDC01B_Step_0', cond=None,
         orig_obj='obj_ch4_PDC01B',
         src_room_name='room_torhouse', dst_room_name='room_dw_church_intro1',
         src_room_id=18, dst_room_id=108,
         reason=u'原作 GML：`obj_ch4_PDC01B_Step_0` 调 `room_goto(room_dw_church_intro1)`'
                u'（rid 108）—— 第4章客厅的暗世界入口（第42轮 conn42b 取证）。'),
    dict(when_scene='ch5.kris_room.kris_s_room', when_src='obj_dark_door',
         to='ch5.dark_world.dark_world', chapter='ch5',
         code='gml_Object_obj_room_krisroom_Step_0', cond=None,
         orig_obj='obj_room_krisroom',
         src_room_name='room_krisroom', dst_room_name='room_dw_garden_intro',
         src_room_id=13, dst_room_id=120,
         reason=u'原作 GML：`obj_room_krisroom_Step_0` 调 `room_goto(room_dw_garden_intro)`'
                u'（rid 120）—— 第5章 Kris 房间的暗世界入口（第42轮 conn42b 取证）。'),
]

#: 5 扇新暗门（ch1 校门那扇用既有 `obj_darkdoor`，不在这里）。
#: (场景, pos, why) —— pos 是 sprite 左上角；`objs/spr_darkdoor_0.png` = 44×56。
DARK_DOOR_OBJS = [
    ('ch1.hometown.insidecloset', [300, 120],
     u'储物间 820×500：落点避开左侧纸堆（x68~216）与过场人偶（148,80），放在右侧空地'),
    ('ch2.kris_room.kris_s_room', [232, 144],
     u'Kris 房间 320×240：入口门在 (155,230)、床在 x232~280 ⇒ 贴右墙、床下方，不挡门口'),
    ('ch3.home.torhouse', [478, 92],
     u'客厅 700×240：原作触发点是电视（x≈475~523,y≈87~150）⇒ 暗门就立在电视上'),
    ('ch4.home.torhouse', [84, 70],
     u'客厅 700×240：原作触发点 obj_ch4_PDC01B 在 (-40,40) 屏外 ⇒ 挪进可见区左墙上方'),
    ('ch5.kris_room.kris_s_room', [232, 144],
     u'Kris 房间 320×240：入口门在 (126,230) ⇒ 贴右墙、床下方，不挡门口'),
]
DARK_DOOR_SPRITE = 'objs/spr_darkdoor_0.png'

# ===========================================================================
#  ③ UT ↔ UTY 对接（5 对 × 2）
# ===========================================================================
#: (pair, ut_scene, uty_scene, ut_door_xy, uty_door_xy)
UTY_LINKS = [
    ('ruins', 'ut.rooms.room_ruins1', 'uty.rooms.rm_ruins00',
     (238, 300), (320, 104)),
    ('snowdin', 'ut.rooms.room_tundra1', 'uty.rooms.rm_snowdin_01_yellow',
     (20, 100), (358, 142)),
    ('waterfall', 'ut.rooms.room_water1', 'uty.rooms.rm_waterfall_og',
     (300, 60), (806, 92)),
    ('hotland', 'ut.rooms.room_fire1', 'uty.rooms.rm_hotland_01',
     (300, 120), (138, 92)),
    ('newhome', 'ut.rooms.room_newhome_01', 'uty.rooms.rm_newhome_01',
     (230, 100), (231, 92)),
]
UTY_LINK_SRC = 'obj_uty_door'
UTY_LINK_SPRITE = 'objs/spr_darkdoor_0.png'

# ===========================================================================
#  ④ Outertale 电梯（2 条）
# ===========================================================================
ELEV_SRC = 'obj_elevator'
ELEV_UP = dict(when_scene='ut.rooms.room_area1', to='outertale.wastelands.w_start',
               direction='up', src_work='ut', dst_work='outertale',
               src_room_name='room_area1', dst_room_name='w_start',
               src_room_id=4, dst_room_id=18, door_x=390, door_y=205)
ELEV_DOWN = dict(when_scene='outertale.wastelands.w_start', to='ut.rooms.room_area1',
                 direction='down', src_work='outertale', dst_work='ut',
                 src_room_name='w_start', dst_room_name='room_area1',
                 src_room_id=18, dst_room_id=4, door_x=160, door_y=205)

#: 电梯外景（`_link.json#exterior`：vertical_stack / align center_bottom）。
#: 6 件总高 103+43+27+39+100 = 312 > 房间 260 ⇒ 按本项目设计压到 260（leg 与 bottom 叠 13px）。
#: 顺序 = 绘制顺序（objects 列表顺序即绘制顺序）：bottom → leg → unit → armL → armR → top。
ELEV_PARTS = [
    ('bg_elevbottom', -42, 157),
    ('bg_elevleg', -15, 127),
    ('bg_elevunit', -41, 100),
    ('bg_elevarmL', -100, 100),
    ('bg_elevarmR', 38, 100),
    ('bg_elevtop', -59, 0),
]
ELEV_CX_UT = 390
ELEV_CX_OT = 160

# ===========================================================================
#  IO + 格式
# ===========================================================================
def load(path):
    raw = io.open(path, 'rb').read()
    return json.loads(raw.decode('utf-8')), raw


def _dumps(obj, indent, level=0, inline_scalars=True):
    pad = ' ' * (indent * (level + 1))
    end = ' ' * (indent * level)
    if isinstance(obj, dict):
        if not obj:
            return '{}'
        parts = ['%s%s: %s' % (pad, json.dumps(k, ensure_ascii=False),
                               _dumps(v, indent, level + 1, inline_scalars))
                 for k, v in obj.items()]
        return '{\n' + ',\n'.join(parts) + '\n' + end + '}'
    if isinstance(obj, (list, tuple)):
        if not obj:
            return '[]'
        if inline_scalars and all(not isinstance(x, (dict, list, tuple)) for x in obj):
            return '[%s]' % ', '.join(json.dumps(x, ensure_ascii=False) for x in obj)
        parts = [pad + _dumps(x, indent, level + 1, inline_scalars) for x in obj]
        return '[\n' + ',\n'.join(parts) + '\n' + end + ']'
    return json.dumps(obj, ensure_ascii=False)


def detect_format(raw):
    """从原文里读出这份 JSON 的排版：eol / 尾换行 / 缩进 / 标量数组是否内联。"""
    eol = '\r\n' if b'\r\n' in raw else '\n'
    trailing = raw.endswith(b'\n')
    text = raw.decode('utf-8')
    lines = text.split(eol)
    indent = 2
    for ln in lines[1:8]:
        if ln.startswith(' '):
            indent = len(ln) - len(ln.lstrip(' '))
            break
    inline = True
    for ln in lines:
        s = ln.strip()
        if '": [' in s and ', ' in s and s.endswith(('],', ']')):
            inline = True
            break
    return eol, trailing, indent, inline


def dump(obj, eol, trailing_newline, indent, inline_scalars):
    text = _dumps(obj, indent, 0, inline_scalars)
    if trailing_newline:
        text += '\n'
    return text.replace('\n', eol).encode('utf-8')


def selfcheck_format(obj, raw, name):
    """空转往返自证：不改内容 dump 一遍必须与原文逐字节相同。"""
    eol, trailing, indent, inline = detect_format(raw)
    for il in ((inline, True, False) if inline else (False, True)):
        got = dump(obj, eol, trailing, indent, il)
        if got == raw:
            return eol, trailing, indent, il
    raise SystemExit(u'%s 格式往返不一致（原文 %d 字节）' % (name, len(raw)))


def write_bytes(path, data):
    with io.open(path, 'wb') as fh:
        fh.write(data)


# ===========================================================================
#  路由
# ===========================================================================
def _route(to, prio, reason, when_scene, when_src, original, work=None):
    e = collections.OrderedDict()
    e['to'] = to
    e['priority'] = prio
    e['reason'] = reason
    e['when_scene'] = when_scene
    e['when_door'] = None
    e['when_src'] = when_src
    e['_original'] = original
    if work:
        e['work'] = work
    return e


def _scene_index():
    idx, _raw = load(P_INDEX)
    out = {}
    for ch, cv in idx['chapters'].items():
        for aid, av in (cv.get('areas') or {}).items():
            for sid, sv in (av.get('scenes') or {}).items():
                out[sid] = dict(sv, chapter=ch, area=aid)
    return out


def _uty_rid_map():
    z, _raw = load(os.path.join(SCENES, '_zone.uty.rooms.json'))
    by_rid = {}
    for sid, sv in z['scenes'].items():
        by_rid[sv.get('original_room_id')] = sid
    return by_rid


def _uty_door_insts():
    d, _raw = load(P_DOORINST)
    by_room = {}
    for rm in d['rooms']:
        seen = {}
        for dd in (rm.get('doors') or []):
            seen.setdefault(dd.get('id'), dd)
        by_room[rm['index']] = list(seen.values())
    return by_room


def build_uty_doorways():
    """第65轮 resolved 边 → (routes, stats)。

    ★★★ 第225轮修订：**自环边不生成路由**（`from == to`，共 3 条：
      `rm_snowdin_07_yellow` / `rm_dunes_07` / `rm_flashback_01` 的 `obj_doorway`）。
      原作那扇门 `nextroom` 指回自己 ⇒ `room_goto(同一间)` = 重开房间；
      本项目 `switch(同一间)` 只是把同一份场景数据再读一遍（玩家看不出任何变化），
      落成虚拟门就是一扇"按了没反应"的假门 —— 与「不造假门」冲突。
      ⇒ 不生成路由、也不画门贴图（`_extra_ops` 由路由反推）。
    """
    topo, _raw = load(P_TOPO)
    edges = [e for e in topo['edges'] if e.get('to') is not None]
    by_rid = _uty_rid_map()
    insts = _uty_door_insts()
    out = []
    stats = collections.Counter()
    for e in sorted(edges, key=lambda x: (x['from'], x['to'])):
        if e['from'] == e['to']:
            stats['self_loop'] += 1
            continue
        sid = by_rid.get(e['from'])
        tid = by_rid.get(e['to'])
        if not sid or not tid:
            stats['no_scene'] += 1
            continue
        cands = []
        for dd in insts.get(e['from'], []):
            cc = dd.get('cc') or ''
            m = re.search(r'nextroom\s*=\s*(\d+)', cc)
            if dd.get('obj') == e['via'] and m and int(m.group(1)) == e['to']:
                cands.append(dd)
        if not cands:
            cands = [dd for dd in insts.get(e['from'], []) if dd.get('obj') == e['via']]
        if not cands:
            stats['no_inst'] += 1
            continue
        dd = sorted(cands, key=lambda x: x.get('id') or 0)[0]
        if len(cands) > 1:
            stats['multi_inst'] += 1
        landing = e.get('landing')
        if not (isinstance(landing, list) and len(landing) == 2):
            landing = None
        o = collections.OrderedDict()
        o['work'] = 'uty'
        o['kind'] = 'uty_doorway'
        o['via'] = e['via']
        o['rule'] = e.get('rule')
        o['evidence_kind'] = e.get('evidence_kind')
        o['src_room_name'] = e['from_name']
        o['dst_room_name'] = e['to_name']
        o['src_room_id'] = e['from']
        o['dst_room_id'] = e['to']
        o['door_x'] = dd['x']
        o['door_y'] = dd['y']
        if landing is not None:
            o['landing'] = landing
        reason = (u'原作 UTY 门（第65轮 `uty_topology65.json`）：`%s`（rid %d）的 `%s`'
                  u'（%s）⇒ `%s`（rid %d）。'
                  % (e['from_name'], e['from'], e['via'], e.get('rule'),
                     e['to_name'], e['to']))
        out.append(_route(tid, 0, reason, sid, e['via'], o, work='uty'))
        stats['edge'] += 1
    return out, stats


def build_uty_links():
    out = []
    for pair, ut_sid, uty_sid, ut_xy, uty_xy in UTY_LINKS:
        for a_sid, b_sid, a_xy, a_work, b_work in (
                (ut_sid, uty_sid, ut_xy, 'ut', 'uty'),
                (uty_sid, ut_sid, uty_xy, 'uty', 'ut')):
            o = collections.OrderedDict()
            o['kind'] = 'uty_link'
            o['via'] = UTY_LINK_SRC
            o['pair'] = pair
            o['src_work'] = a_work
            o['dst_work'] = b_work
            o['src_room_name'] = a_sid.rsplit('.', 1)[-1]
            o['dst_room_name'] = b_sid.rsplit('.', 1)[-1]
            o['door_x'] = a_xy[0]
            o['door_y'] = a_xy[1]
            reason = (u'第225轮 UT↔UTY 对接（%s）：`%s` 的虚拟门 `%s` ⇒ `%s`'
                      u'（本项目设计，用户口径「ut和uty就和ut原作融合即可」）。'
                      % (pair, a_sid, UTY_LINK_SRC, b_sid))
            out.append(_route(b_sid, 0, reason, a_sid, UTY_LINK_SRC, o))
    return out


def build_elevator_links():
    out = []
    for spec in (ELEV_UP, ELEV_DOWN):
        o = collections.OrderedDict()
        o['kind'] = 'elevator_link'
        o['via'] = ELEV_SRC
        o['link'] = 'ut-ot-elevator'
        o['direction'] = spec['direction']
        o['src_work'] = spec['src_work']
        o['dst_work'] = spec['dst_work']
        o['src_room_name'] = spec['src_room_name']
        o['dst_room_name'] = spec['dst_room_name']
        o['src_room_id'] = spec['src_room_id']
        o['dst_room_id'] = spec['dst_room_id']
        o['door_x'] = spec['door_x']
        o['door_y'] = spec['door_y']
        if spec['direction'] == 'up':
            reason = (u'第225轮 Outertale 电梯（上行）：`ut.rooms.room_area1` 的 `obj_elevator` '
                      u'⇒ `outertale.wastelands.w_start`（74800ms 上升动画，规格见 '
                      u'`assets/elevator/_link.json`）。')
        else:
            reason = (u'第225轮 Outertale 电梯（下行）：`outertale.wastelands.w_start` 的 '
                      u'`obj_elevator` ⇒ `ut.rooms.room_area1`（回程）。')
        out.append(_route(spec['to'], 0, reason, spec['when_scene'], ELEV_SRC, o))
    return out


def build_light_entry():
    out = []
    for spec in LIGHT_ENTRY:
        o = collections.OrderedDict()
        o['chapter'] = spec['chapter']
        o['kind'] = 'light_entry'
        o['via'] = spec['when_src']
        o['code'] = spec['code']
        if spec.get('cond'):
            o['cond'] = spec['cond']
        o['orig_obj'] = spec['orig_obj']
        o['src_room_name'] = spec['src_room_name']
        o['dst_room_name'] = spec['dst_room_name']
        o['src_room_id'] = spec['src_room_id']
        o['dst_room_id'] = spec['dst_room_id']
        out.append(_route(spec['to'], 0, spec['reason'], spec['when_scene'],
                          spec['when_src'], o))
    return out


def upsert_routes(raw, stats):
    routes = raw['routes']
    # 先整段清空本轮 priority 区间（幂等）
    lo, hi = PRIO_BASE, PRIO_BASE + 500
    kept = [r for r in routes
            if not (isinstance(r, dict) and isinstance(r.get('priority'), int)
                    and lo <= r['priority'] < hi)]
    stats['route_purge'] += len(routes) - len(kept)
    del routes[:]
    routes.extend(kept)

    new = []
    new.extend(build_light_entry())
    uty, ustats = build_uty_doorways()
    stats.update(ustats)
    new.extend(uty)
    new.extend(build_uty_links())
    new.extend(build_elevator_links())
    for i, r in enumerate(new):
        r['priority'] = PRIO_BASE + i
    routes.extend(new)
    stats['route_add'] = len(new)
    stats['route_total'] = len(routes)

    note = raw['meta'].get('note') or ''
    tag = u'★ 第225轮：'
    cut = note.find(u'\n' + tag)
    if cut >= 0:
        note = note[:cut]
    _by_kind = collections.defaultdict(list)
    for r in new:
        _by_kind[(r.get('_original') or {}).get('kind')].append(r['priority'])

    def _rng(k):
        ps = _by_kind.get(k) or []
        return (u'%d~%d' % (min(ps), max(ps))) if ps else u'—'

    raw['meta']['note'] = note + (
        u'\n' + tag + u'光世界入口 %d 条（`light_entry`，priority %s：五章各一条'
        u'「光世界 → 暗世界」的原作触发点，ch1 校门/储物间两条来自第186轮 GML 全文，'
        u'ch2~5 来自第42轮 conn42b 的 room_goto 证据）；UTY 并入 UT 世界 %d 条'
        u'（`uty_doorway`，%s，第65轮 `uty_topology65.json` 的 resolved 边去掉 %d 条自环，'
        u'门坐标取第65轮实例表）；UT↔UTY 对接 %d 条（`uty_link`，%s，'
        u'遗迹/雪镇/瀑布/热域/新家 5 对双向）；Outertale 电梯 %d 条（`elevator_link`，'
        u'%s，`ut.rooms.room_area1` ↔ `outertale.wastelands.w_start`）。'
        u'生成器 `code-quality-audit/第225轮-光世界入口与UT融合/_tools/apply225.py`。'
        % (len(_by_kind['light_entry']), _rng('light_entry'),
           len(_by_kind['uty_doorway']), _rng('uty_doorway'), stats.get('self_loop', 0),
           len(_by_kind['uty_link']), _rng('uty_link'),
           len(_by_kind['elevator_link']), _rng('elevator_link')))
    stats['el_prios'] = u'/'.join(str(p) for p in sorted(_by_kind['elevator_link']))
    return stats


# ===========================================================================
#  场景物件（5 扇暗门）
# ===========================================================================
def _zone_file_of(sid, zone_cache):
    for f, z in zone_cache.items():
        if sid in (z.get('scenes') or {}):
            return f
    return None


def add_dark_doors(zone_cache, standalone, stats):
    for sid, pos, why in DARK_DOOR_OBJS:
        f = _zone_file_of(sid, zone_cache)
        if f is None:
            if sid not in standalone:
                stats['door_missing_scene'] += 1
                continue
            sc = standalone[sid][1]
        else:
            sc = zone_cache[f]['scenes'][sid]
        objs = sc.setdefault('objects', [])
        have = [(o.get('src'), tuple(o.get('pos') or ())) for o in objs
                if isinstance(o, dict)]
        if ('obj_dark_door', tuple(pos)) in have:
            stats['door_dup'] += 1
            continue
        # 同场景已有 obj_dark_door（不同坐标）⇒ 先清掉旧的（幂等：只留表里这一扇）
        objs[:] = [o for o in objs
                   if not (isinstance(o, dict) and o.get('src') == 'obj_dark_door')]
        objs.append(collections.OrderedDict([
            ('pos', list(pos)), ('sprite', DARK_DOOR_SPRITE),
            ('src', 'obj_dark_door'), ('depth', 0)]))
        stats['door_add'] += 1
    return stats


# ===========================================================================
#  _extra_ops.json（视觉叠加层）
# ===========================================================================
def build_extra_ops():
    """只画不交互的叠加层：电梯外景 6 件（两处）+ 虚拟门的门贴图。"""
    scenes = collections.OrderedDict()
    # 1) 电梯外景
    for sid, cx in (('ut.rooms.room_area1', ELEV_CX_UT),
                    ('outertale.wastelands.w_start', ELEV_CX_OT)):
        ops = []
        for name, dx, y in ELEV_PARTS:
            ops.append(collections.OrderedDict([
                ('pos', [cx + dx, y]),
                ('sprite', '../elevator/%s_0.png' % name),
                ('depth', 10),
                ('why', u'电梯外景·%s' % name)]))
        scenes[sid] = ops
    # 2) UT↔UTY 虚拟门的门贴图（两侧各一扇）
    for pair, ut_sid, uty_sid, ut_xy, uty_xy in UTY_LINKS:
        for sid, xy in ((ut_sid, ut_xy), (uty_sid, uty_xy)):
            scenes.setdefault(sid, []).append(collections.OrderedDict([
                ('pos', [xy[0], xy[1]]),
                ('sprite', UTY_LINK_SPRITE),
                ('depth', 10),
                ('why', u'UT↔UTY 对接门（%s）' % pair)]))
    # 3) UTY 内部边（uty_doorway）的门贴图
    uty_routes, _st = build_uty_doorways()
    for r in uty_routes:
        o = r['_original']
        sid = r['when_scene']
        scenes.setdefault(sid, []).append(collections.OrderedDict([
            ('pos', [o['door_x'], o['door_y']]),
            ('sprite', UTY_LINK_SPRITE),
            ('depth', 10),
            ('why', u'UTY 门（%s）' % o['via'])]))
    return collections.OrderedDict([
        ('schema_version', 1),
        ('round', 225),
        ('note', u'第225轮：UT / UTY / Outertale 的**视觉叠加层**（只画不交互）。'
                 u'这三作的场景 `objects` 被 check_objs121（全量复算）与 verify_objects44'
                 u'（守恒）两把锁钉死 ⇒ 新增视觉不进 objects，改由 main._update_scene_layer '
                 u'在 plan_frame 之后注入。坐标 = 房间逻辑坐标（与 objects[].pos 同一套）。'),
        ('scenes', scenes),
    ])


# ===========================================================================
#  _link.json wiring
# ===========================================================================
def update_link(raw, stats):
    w = raw.get('wiring') or {}
    was = w.get('status')
    w['status'] = 'wired'
    w['wired_round'] = 225
    w['wired_by'] = ('code-quality-audit/第225轮-光世界入口与UT融合/_tools/apply225.py + '
                     'ralsei_pet/modules/elevator_ride.py + main._elevator_ride_start')
    w['wired_how'] = (u'`ut.rooms.room_area1` 的 `obj_elevator`（虚拟可交互物，'
                      u'`item_interact.ElevatorProp`）→ 74800ms 四拍动画'
                      u'（`elevator_ride.plan_ride`）→ `request_scene_transition` → '
                      u'`outertale.wastelands.w_start`；回程同一条 link 反向。'
                      u'路由：`_routes.json` 的 `elevator_link` 两条（priority %s）。'
                      % (stats.get('el_prios') or u'—'))
    w['not_yet'] = []
    raw['wiring'] = w
    stats['link_already' if was == 'wired' else 'link_wired'] += 1
    return stats


# ===========================================================================
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--write', action='store_true')
    args = ap.parse_args()
    if not (args.check or args.write):
        ap.error('need --check or --write')

    stats = collections.Counter()

    # ---- 1) _routes.json
    routes_obj, routes_raw = load(P_ROUTES)
    eol, trailing, indent, inline = selfcheck_format(routes_obj, routes_raw, '_routes.json')
    print(u'_routes.json 格式自证 OK：eol=%r trailing=%s indent=%d inline=%s'
          % (eol, trailing, indent, inline))
    upsert_routes(routes_obj, stats)
    routes_out = dump(routes_obj, eol, trailing, indent, inline)

    # ---- 2) 场景物件（暗门）
    # 只碰「装着目标场景」的那几个分片（其余分片排版各异，不读不写）
    zone_files = sorted(f for f in os.listdir(SCENES)
                        if f.startswith('_zone.') and f.endswith('.json'))
    zone_cache = {}
    zone_raw = {}
    zone_fmt = {}
    want_sids = set(s for s, _p, _w in DARK_DOOR_OBJS)
    for f in zone_files:
        p = os.path.join(SCENES, f)
        obj, raw = load(p)
        if not (want_sids & set((obj.get('scenes') or {}).keys())):
            continue
        fmt = selfcheck_format(obj, raw, f)
        zone_cache[f] = obj
        zone_raw[f] = raw
        zone_fmt[f] = fmt
    print(u'%d 个分片格式自证 OK：%s' % (len(zone_cache), sorted(zone_cache)))

    # 独立场景文件（ch2/ch5 kris_s_room）
    standalone = {}
    for sid, _pos, _why in DARK_DOOR_OBJS:
        if _zone_file_of(sid, zone_cache) is None:
            p = os.path.join(SCENES, sid + '.json')
            obj, raw = load(p)
            fmt = selfcheck_format(obj, raw, sid + '.json')
            standalone[sid] = (p, obj, raw, fmt)
    add_dark_doors(zone_cache, standalone, stats)

    # ---- 3) _extra_ops.json
    extra = build_extra_ops()

    # ---- 4) _link.json
    link_obj, link_raw = load(P_LINK)
    lfmt = selfcheck_format(link_obj, link_raw, '_link.json')
    update_link(link_obj, stats)

    print(u'统计：%r' % dict(stats))
    print(u'新路由 %d 条（priority %d ~ %d），总路由 %d 条'
          % (stats['route_add'], PRIO_BASE, PRIO_BASE + stats['route_add'] - 1,
             stats['route_total']))
    print(u'_extra_ops 场景 %d 个 / 条目 %d'
          % (len(extra['scenes']), sum(len(v) for v in extra['scenes'].values())))

    if not args.write:
        print(u'--check：未写盘')
        return 0

    write_bytes(P_ROUTES, routes_out)
    print(u'写入 _routes.json (%d 字节)' % len(routes_out))
    for f, z in zone_cache.items():
        eol2, trailing2, indent2, inline2 = zone_fmt[f]
        out = dump(z, eol2, trailing2, indent2, inline2)
        if out != zone_raw[f]:
            write_bytes(os.path.join(SCENES, f), out)
            print(u'写入 %s (%d 字节)' % (f, len(out)))
    for sid, (p, obj, raw, fmt) in standalone.items():
        eol2, trailing2, indent2, inline2 = fmt
        out = dump(obj, eol2, trailing2, indent2, inline2)
        if out != raw:
            write_bytes(p, out)
            print(u'写入 %s (%d 字节)' % (os.path.basename(p), len(out)))
    extra_bytes = dump(extra, '\r\n', True, 1, True)
    write_bytes(P_EXTRA, extra_bytes)
    print(u'写入 _extra_ops.json (%d 字节)' % len(extra_bytes))
    eol2, trailing2, indent2, inline2 = lfmt
    write_bytes(P_LINK, dump(link_obj, eol2, trailing2, indent2, inline2))
    print(u'写入 _link.json')
    return 0


if __name__ == '__main__':
    sys.exit(main())
