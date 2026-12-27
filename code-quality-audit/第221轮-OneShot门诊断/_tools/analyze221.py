# -*- coding: utf-8 -*-
"""第221轮 · X3（OneShot 0 门）只读分析工具（不改任何文件，只打印统计）。

统计口径全部来自盘上既有数据：
  · `ralsei_pet/assets/scenes/_zone.oneshot.*.json`（263 个 OneShot 场景）
  · `ralsei_pet/assets/scenes/_routes.json`（420 条 oneshot_transfer 边）
  · `code-quality-audit/第105轮-OneShot房间连接/_evidence/oneshot_transfers.json`（原作事件 + trigger）
  · `ralsei_pet/modules/item_interact.py`（build_props / classify / door_letter_of / route_for_door）
"""
import collections
import glob
import json
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
SC = os.path.join(ROOT, 'ralsei_pet', 'assets', 'scenes')
EV = os.path.join(ROOT, 'code-quality-audit', '第105轮-OneShot房间连接', '_evidence',
                  'oneshot_transfers.json')
sys.path.insert(0, os.path.join(ROOT, 'ralsei_pet', 'modules'))
import item_interact as II  # noqa: E402

routes = json.load(open(os.path.join(SC, '_routes.json'), encoding='utf-8'))['routes']
ev = json.load(open(EV, encoding='utf-8'))
pair = {(e['src_scene'], e['dst_scene']): e for e in ev['edges']}
zones = {}
for f in glob.glob(os.path.join(SC, '_zone.oneshot.*.json')):
    z = json.load(open(f, encoding='utf-8'))
    for sid, sc in (z.get('scenes') or {}).items():
        sc = dict(sc)
        sc['scene_id'] = sid
        zones[sid] = sc

os_routes = [r for r in routes
             if isinstance(r, dict) and str(r.get('when_scene', '')).startswith('oneshot')]
print('== 1) 存量 ==')
print('oneshot 场景数: %d' % len(zones))
print('oneshot 路由边数: %d（全部 _original.kind=oneshot_transfer: %s）' % (
    len(os_routes), all((r.get('_original') or {}).get('kind') == 'oneshot_transfer' for r in os_routes)))
print('有出边的 oneshot 场景: %d' % len({r['when_scene'] for r in os_routes}))
print('_original 字段集合: %r' % sorted({k for r in os_routes for k in (r.get('_original') or {})}))

print('\n== 2) 门实体现状（build_props 真数据） ==')
present = lambda t, a=None: True
tot = 0
sc_props = 0
for sid, sc in sorted(zones.items()):
    ps = II.build_props(sc, 'oneshot', 'dark', present=present, routes={'routes': routes})
    tot += len(ps)
    sc_props += (1 if ps else 0)
print('263 场景 build_props 合计件数: %d；有物场景数: %d；门数: 0（全部场景）' % (tot, sc_props))
door_objs = collections.Counter()
door_scenes = collections.defaultdict(list)
for sid, sc in zones.items():
    for o in sc.get('objects') or []:
        rec = II.classify(o.get('src'))
        if rec and rec.get('kind') == 'door':
            door_objs[o.get('src')] += 1
            door_scenes[sid].append((o.get('src'), o.get('tile'), o.get('pos')))
print('objects 里被 classify 判成 door 的实例: %d（%d 个场景）' % (
    sum(door_objs.values()), len(door_scenes)))
print('  源名: %r' % dict(door_objs.most_common()))

print('\n== 3) 路由触发类型（trigger 只在证据里，routes 的 _original 没有） ==')
trig = collections.Counter()
trig_edges = collections.defaultdict(list)
for r in os_routes:
    e = pair[(r['when_scene'], r['to'])]
    ts = tuple(sorted({x['trigger'] for x in e['events']}))
    assert len(ts) == 1
    trig[ts[0]] += 1
    trig_edges[ts[0]].append(r)
print('边数按 trigger: %r（0=动作键，1=玩家踩格，2=事件碰触，3=进房自动）' % dict(sorted(trig.items())))
_cross = collections.Counter()
for r in os_routes:
    _t = pair[(r['when_scene'], r['to'])]['events'][0]['trigger']
    _cross[(_t, bool((r.get('_original') or {}).get('graphic')))] += 1
print('(trigger, graphic 非空) 列联: %r' % dict(sorted(_cross.items())))
print('⇒ graphic 不能当 trigger 的代理（trigger=0 里 7 条为空、trigger=1 里 4 条非空）')
edge_scene = collections.defaultdict(lambda: collections.Counter())
for r in os_routes:
    e = pair[(r['when_scene'], r['to'])]
    edge_scene[r['when_scene']][e['events'][0]['trigger']] += 1
only_auto = sorted(s for s, c in edge_scene.items() if c[3] > 0 and sum(v for k, v in c.items() if k != 3) == 0)
print('只有 trigger=3 边（纯自动房）的场景 %d: %r' % (len(only_auto), only_auto))

print('\n== 4) 门查表：现状 vs 把 when_door slug 当 key ==')
print('door_letter_of("north door") = %r（字母门前缀要求 obj_door<A~F>）' % (II.door_letter_of('north door'),))
print('route_for_door(Livingroom, None, src="north door", pos=[336,128]) = %r（对象级要 when_src）' % (
    II.route_for_door({'routes': routes}, 'oneshot.mainline.Livingroom', None,
                      src='north door', pos=[336, 128]),))
for sid, wd in (('oneshot.mainline.Start', 'south_door'),
                ('oneshot.mainline.Start', 'west_door'),
                ('oneshot.mainline.Livingroom', 'north_door'),
                ('oneshot.mainline.Livingroom', 'east_door'),
                ('oneshot.mainline.Bathroom', 'east_door'),
                ('oneshot.mainline.INIT', 'init')):
    print('route_for_door(%s, %r) -> %r' % (sid.split('.')[-1], wd,
                                         II.route_for_door({'routes': routes}, sid, wd)))

print('\n== 5) 主线住宅 5 条边（房子内的实际连接） ==')
for r in os_routes:
    if r['when_scene'] in ('oneshot.mainline.INIT', 'oneshot.mainline.Start',
                           'oneshot.mainline.Livingroom', 'oneshot.mainline.Bathroom'):
        e = pair[(r['when_scene'], r['to'])]
        print('  %-11s %-12s -> %-16s prio=%d trig=%r xy=%r graphic=%r' % (
            r['when_scene'].split('.')[-1], r['when_door'], r['to'].split('.')[-1],
            r['priority'], [x['trigger'] for x in e['events']],
            [x['xy'] for x in e['events']], (r.get('_original') or {}).get('graphic')))

print('\n== 6) slug 相同的"door 名对象"（可复用可见门） ==')
slug = lambda s: re.sub(r'[^0-9a-z]+', '_', (s or '').strip().lower()).strip('_') or 'unnamed'
m = []
for r in os_routes:
    base = re.sub(r'__\d+$', '', r['when_door'])
    for src, tile, pos in door_scenes.get(r['when_scene'], []):
        if slug(src) == base:
            m.append((r['when_scene'].split('.')[-1], src, r['when_door'], r['to'].split('.')[-1]))
print('路由 when_door 与同场景 door 名对象 slug 相同: %d 条' % len(m))
for x in m:
    print('  ', x)
print('\nDONE')
