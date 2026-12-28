# -*- coding: utf-8 -*-
r"""check231 —— 数据线（第231轮）。

用户口径（2026-12-28 逐条裁定）：「8，9,10,11，12,那就做」—— 数据线四项。

本轮**只做有证据的那一件**，其余三件**只登记、不猜**：
  · 50 个跨作品 NPC（`scene=None`、只有 `home`）原来**永不生成** ⇒ 在自己家那一间生成；
    同场景多人（OneShot 21 人同住 `FINALE`）按螺旋序散开，不叠在一个点上；
  · `_worlds.json` 1156 间 unknown / bg=None 1330 间 / `_routes.json` 437 间无出边
    ⇒ 写进 `_gaps.json`（数字必须与现网一致）。

本套件钉五件事：
  A 名册回落（`home_declared`）；
  B 身体落点（散开 / 单人逐值不变）；
  C 全量 50 人；
  D 缺口登记（数字与现网一致 + 负控制）；
  E 自检。

★ 零 Qt 构造（只 import 模块与 main 取方法）、零网络、零外部盘。
"""
import ast
import io
import json
import os
import sys
import types

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

HERE = os.path.abspath(os.path.dirname(__file__))
ROUND = os.path.abspath(os.path.join(HERE, '..'))
REPO = os.path.abspath(os.path.join(ROUND, '..', '..'))
PET = os.path.join(REPO, 'ralsei_pet')
MODS = os.path.join(PET, 'modules')
SCN = os.path.join(PET, 'assets', 'scenes')
MAIN_PY = os.path.join(PET, 'src', 'main.py')

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
for _p in (os.path.join(PET, 'src'), MODS):
    if _p not in sys.path:
        sys.path.append(_p)

import npc_placement as NP  # noqa: E402
import npc_system as NS  # noqa: E402
import scene_system as SS  # noqa: E402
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


REG = NS.load_registry(PET)
BOOK = NP.load_placement()
IDX = SS.load_index()
SCENES = IDX.get('scenes') or {}


def _host(scene):
    h = types.SimpleNamespace()
    h.npc_placement = BOOK
    h.npc_registry = REG
    h.npc_roam = None
    h.npc_trail = None
    h.npc_bodies = {}
    h._npc_bodies_moved = []
    h._npc_bodies_scene = None
    h._scene_index = IDX
    h._scene_state = scene
    h._npc_carried_ids = lambda: []
    h._current_world = lambda: 'dark'
    h._npc_scene_id = lambda: scene
    h._npc_anchor_pos = lambda: (0.0, 0.0)
    h._npc_desktop_roster = lambda: []
    h._npc_build_desktop_bodies = lambda ids: {}
    h._npc_scene_roster = lambda sid: RalseiPet._npc_scene_roster(h, sid)
    h._npc_place_visitors = lambda sid, ids: RalseiPet._npc_place_visitors(h, sid, ids)
    h._npc_scene_markers = lambda sid, entry=None: RalseiPet._npc_scene_markers(h, sid, entry)
    return h


def _roster(scene):
    return RalseiPet._npc_scene_roster(_host(scene), scene)


def _seed(scene):
    h = _host(scene)
    RalseiPet._npc_seed_bodies(h, scene)
    return h.npc_bodies


# ============================================================ A 名册回落
def t_roster():
    print('\n[A] 名册回落（home_declared）')
    src = _read(MAIN_PY)
    fn = _func_src(src, '_npc_scene_roster')
    check('A1 AST：_npc_scene_roster 真调 home_declared', 'home_declared' in fn, None)
    i_scene = fn.find('book.scene_of(nid)')
    i_home = fn.find('book.home_declared(nid)')
    check('A2 回落排在 scene_of 之后（有 scene 的人不受影响）',
          0 <= i_scene < i_home, (i_scene, i_home))
    homes = BOOK.homes()
    no_scene = [nid for nid in homes if not BOOK.scene_of(nid)]
    check('A3 显式登记 home 的正好 50 人，且他们的 scene 全为 None',
          len(homes) == 50 and len(no_scene) == 50, (len(homes), len(no_scene)))
    dr = [nid for nid in BOOK.ids() if BOOK.scene_of(nid)]
    check('A4 34 条 Deltarune 站位 home_declared 全为 None（零变化）',
          len(dr) == 34 and all(BOOK.home_declared(n) is None for n in dr), len(dr))
    check('A5 ut.rooms.room_torhouse1 的名册 == [ut_toriel]',
          _roster('ut.rooms.room_torhouse1') == ['ut_toriel'],
          _roster('ut.rooms.room_torhouse1'))
    r_fin = _roster('oneshot.mainline.FINALE')
    check('A6 oneshot.mainline.FINALE 的名册有 21 人', len(r_fin) == 21, len(r_fin))
    r_dunes = _roster('uty.rooms.rm_dunes_01')
    check('A7 uty.rooms.rm_dunes_01 的名册有 2 人', len(r_dunes) == 2, r_dunes)
    check('A8 负控制：Deltarune 房间 ch1.kris_room.kris_s_room 名册仍为 0',
          _roster('ch1.kris_room.kris_s_room') == [],
          _roster('ch1.kris_room.kris_s_room'))


# ============================================================ B 身体落点
def t_bodies():
    print('\n[B] 身体落点')
    b1 = _seed('ut.rooms.room_torhouse1')
    body = b1.get('ut_toriel')
    check('B1 ut_toriel 在 ut.rooms.room_torhouse1 播下 1 个 body（有 box）',
          len(b1) == 1 and body is not None and body.box is not None
          and (body.x, body.y) == (160.0, 120.0),
          (len(b1), body and (body.x, body.y), body and body.box))
    b2 = _seed('oneshot.mainline.FINALE')
    pts = set((round(b.x, 3), round(b.y, 3)) for b in b2.values())
    check('B2 FINALE 播下 21 个 body，坐标 21 个互不相同',
          len(b2) == 21 and len(pts) == 21, (len(b2), len(pts)))
    check('B3 FINALE 的 21 个 body 全部在 box 内',
          all(b.box is not None and b.box.contains(b.x, b.y) for b in b2.values()), None)
    b4 = _seed('uty.rooms.rm_dunes_01')
    pts4 = set((round(b.x, 3), round(b.y, 3)) for b in b4.values())
    check('B4 uty.rooms.rm_dunes_01 播下 2 个 body，坐标互不相同',
          len(b4) == 2 and len(pts4) == 2, (len(b4), len(pts4)))

    box = NP.WanderBox(320, 240)
    ent = {'chapter_id': 'ch1', 'original_room_id': 2}
    p0 = MAIN._npc_nearest_visible_point('s', ent, box)
    p0b = MAIN._npc_nearest_visible_point('s', ent, box, k=0)
    check('B5 k=0 与不传 k 逐值相同（第230轮口径不变）', p0 == p0b == (160.0, 120.0), (p0, p0b))
    p1 = MAIN._npc_nearest_visible_point('s', ent, box, k=1)
    check('B6 k=1 取螺旋序第 2 个点（!= k=0）', p1 != p0, (p0, p1))
    ent_ut = {'chapter_id': 'ut', 'original_room_id': 32}
    q0 = MAIN._npc_nearest_visible_point('s', ent_ut, box, k=0)
    q1 = MAIN._npc_nearest_visible_point('s', ent_ut, box, k=1)
    check('B7 跨作品场景（无障碍表）也按螺旋散开（q1 != q0）', q1 != q0, (q0, q1))
    q2 = MAIN._npc_nearest_visible_point('s', ent_ut, box, k=1, step=32.0)
    check('B8 step=32 时第 2 个点与 step=16 不同（格距真生效）', q2 != q1, (q1, q2))


# ============================================================ C 全量 50 人
def t_all():
    print('\n[C] 全量 50 人')
    homes = BOOK.homes()
    miss = []
    for nid, home in homes.items():
        if nid not in _roster(home):
            miss.append((nid, home))
    check('C1 50 人各自的 home 场景名册都含他（50/50）', not miss, miss[:5])
    outbox = []
    for nid, home in homes.items():
        bodies = _seed(home)
        b = bodies.get(nid)
        if b is None or b.box is None or not b.box.contains(b.x, b.y):
            outbox.append((nid, home))
    check('C2 50 人各自的 home 场景播下的 body 都在 box 内（50/50）', not outbox, outbox[:5])
    bad = []
    for home in sorted(set(homes.values())):
        bodies = _seed(home)
        if len(bodies) != len(_roster(home)):
            bad.append((home, len(bodies), len(_roster(home))))
    check('C3 每个 home 场景的 body 数 == 名册数', not bad, bad[:5])
    dup = []
    for home in sorted(set(homes.values())):
        bodies = _seed(home)
        pts = [(round(b.x, 3), round(b.y, 3)) for b in bodies.values()]
        if len(pts) != len(set(pts)):
            dup.append((home, len(pts), len(set(pts))))
    check('C4 同一 home 场景里没有两个人叠在同一个点上', not dup, dup[:5])


# ============================================================ D 缺口登记
def t_gaps():
    print('\n[D] 缺口登记')
    gp = os.path.join(SCN, '_gaps.json')
    doc = None
    try:
        with io.open(gp, 'r', encoding='utf-8') as fh:
            doc = json.load(fh)
    except Exception as e:
        doc = None
        print('  _gaps.json 读取失败:', e)
    check('D1 _gaps.json 存在、可解析、schema_version == 1',
          isinstance(doc, dict) and doc.get('schema_version') == 1, None)
    doc = doc if isinstance(doc, dict) else {}
    wu = doc.get('worlds_unknown') or {}
    w = json.load(io.open(os.path.join(SCN, '_worlds.json'), encoding='utf-8'))
    live_by = {}
    live_dr = []
    for ch, m in (w.get('rooms') or {}).items():
        n = sum(1 for v in m.values() if v == 'unknown')
        if n:
            live_by[ch] = n
        if ch in ('ch1', 'ch2', 'ch3', 'ch4', 'ch5'):
            for rid, v in m.items():
                if v == 'unknown':
                    live_dr.append('%s:%s' % (ch, rid))
    live_dr.sort()
    check('D2 worlds_unknown 的 total / by_chapter 与现网逐项相等',
          wu.get('total') == sum(live_by.values()) == 1156
          and wu.get('by_chapter') == live_by,
          (wu.get('total'), sum(live_by.values())))
    check('D3 worlds_unknown.deltarune == 现网 4 间',
          wu.get('deltarune') == live_dr == ['ch1:136', 'ch3:110', 'ch4:159', 'ch4:166'],
          wu.get('deltarune'))
    bm = doc.get('bg_missing') or {}
    nobg = 0
    withbg = 0
    used = set()
    for sid, ent in SCENES.items():
        sc = SS.load_scene(sid, entry=ent)
        bg = getattr(sc, 'bg', None) if sc is not None else None
        if bg:
            withbg += 1
            used.add(os.path.basename(bg))
        else:
            nobg += 1
    bgdir = os.path.join(SCN, 'bg')
    files = set(f for f in os.listdir(bgdir) if f.lower().endswith('.png'))
    check('D4 bg_missing 的 total / bg_with_image / bg_files_unused 与现网相等',
          bm.get('total') == nobg == 1330 and bm.get('bg_with_image') == withbg == 838
          and bm.get('bg_files_unused') == len(files - used) == 0,
          (bm.get('total'), nobg, bm.get('bg_files_unused'), len(files - used)))
    rn = doc.get('routes_no_out') or {}
    routes = json.load(io.open(os.path.join(SCN, '_routes.json'), encoding='utf-8'))['routes']
    outdeg = {}
    for r in routes:
        s = r.get('when_scene')
        if s:
            outdeg[s] = outdeg.get(s, 0) + 1
    no_out = [sid for sid in SCENES if outdeg.get(sid, 0) == 0]
    wd = 0
    for sid in no_out:
        sc = SS.load_scene(sid, entry=SCENES[sid])
        objs = getattr(sc, 'objects', None) or () if sc is not None else ()
        if any(isinstance(o, dict) and 'door' in str(o.get('src', '')).lower() for o in objs):
            wd += 1
    check('D5 routes_no_out 的 total / with_door_object 与现网相等',
          rn.get('total') == len(no_out) == 437 and rn.get('with_door_object') == wd == 21,
          (rn.get('total'), len(no_out), rn.get('with_door_object'), wd))
    guessed = [(ch, rid) for ch, m in (w.get('rooms') or {}).items()
               if ch in ('ut', 'uty', 'oneshot', 'outertale')
               for rid, v in m.items() if v in ('light', 'dark')]
    check('D6 负控制：跨作品 1152 间仍全 unknown（本轮没猜 light/dark）',
          not guessed, guessed[:5])


# ============================================================ E 自检
def t_selfcheck():
    print('\n[E] 自检')
    raw = open(os.path.join(SCN, '_gaps.json'), 'rb').read()
    check('E1 _gaps.json 无 BOM', not raw.startswith(b'\xef\xbb\xbf'), None)
    names = [n for _ok, n, _d in RESULTS]
    check('E2 判据名无重复', len(names) == len(set(names)), len(names))
    check('E3 判据条数固定（不随环境变）', len(RESULTS) == 28, len(RESULTS))
    _src = _read(__file__)
    _bad = [x + y for x in ('E', 'D') for y in (':/', ':\\')]
    check('E4 零外部盘（不依赖 E/D 盘绝对路径）',
          not any(b in _src for b in _bad), None)


def main():
    t_roster()
    t_bodies()
    t_all()
    t_gaps()
    t_selfcheck()
    total = len(RESULTS)
    passed = sum(1 for ok, _n, _d in RESULTS if ok)
    print('-' * 68)
    print('第231轮 数据线：%d/%d PASS, %d FAIL' % (passed, total, total - passed))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
