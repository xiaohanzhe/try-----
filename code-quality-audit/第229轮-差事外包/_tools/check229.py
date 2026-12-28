# -*- coding: utf-8 -*-
r"""check229 —— 差事外包（概率 + 冷却 + 同时上限）（第229轮）。

用户口径（2026-12-28）：
  「我希望做到能和你一样会外包（也就是你在互联网上的大肥鱼那样的会主动找外包的，
    但，别太主动了，要么过于懒了就）」「简单任务你也可以外包」

本套件钉五件事：
  A 常量：概率 / 冷却 / 同时上限 / 只外包简单任务；
  B 机制层 `ErrandBoard.outsource` 的九道闸（逐条正控制 + 负控制）；
  C 持久化：`delegated_by` 与冷却表随档往返、老档向后兼容；
  D 宿主接线：挑人（同世界优先 / 排除自己 / 排除在办 / 门控）、派完试外包、
    原被派者那条撤掉 + 留一条记忆、办完给外包者回音、轻宿主不外包（老锁零回归）；
  E 自检：无 BOM / 判据名无重复 / 条数固定 / 零外部盘。

★ 零 Qt 构造（只 import 模块与 main 取方法）、零网络、零外部盘。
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
ER_PY = os.path.join(MODS, 'npc_errand.py')
MAIN_PY = os.path.join(PET, 'src', 'main.py')

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
for _p in (os.path.join(PET, 'src'), MODS):
    if _p not in sys.path:
        sys.path.append(_p)

import npc_errand as ER  # noqa: E402
import npc_system as NS  # noqa: E402
from main import RalseiPet  # noqa: E402
from main import _errand_outsource_pick  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((bool(ok), name, detail))
    print("[%s] %s%s" % ("PASS" if ok else "FAIL", name,
                         ("  <- " + str(detail)) if detail else ""))


def _read(p):
    with io.open(p, 'r', encoding='utf-8', newline='') as fh:
        return fh.read()


# ============================================================ A 常量
def t_const():
    print('\n[A] 常量')
    check('A1 OUTSOURCE_CHANCE 在 (0,1) 且 == 0.35（"别太主动了"）',
          0.0 < ER.OUTSOURCE_CHANCE < 1.0 and ER.OUTSOURCE_CHANCE == 0.35,
          ER.OUTSOURCE_CHANCE)
    check('A2 OUTSOURCE_COOLDOWN == 900.0（同一人两次外包至少隔 15 分钟）',
          ER.OUTSOURCE_COOLDOWN == 900.0, ER.OUTSOURCE_COOLDOWN)
    check('A3 MAX_OUTSOURCED == 3（同时最多 3 条外包在办）',
          ER.MAX_OUTSOURCED == 3, ER.MAX_OUTSOURCED)
    check('A4 OUTSOURCE_MAX_WORK == DEFAULT_WORK_SECONDS（只外包"简单任务"）',
          ER.OUTSOURCE_MAX_WORK == ER.DEFAULT_WORK_SECONDS == 300.0,
          (ER.OUTSOURCE_MAX_WORK, ER.DEFAULT_WORK_SECONDS))


# ============================================================ B 机制层
def t_board():
    print('\n[B] ErrandBoard.outsource 的闸')
    b = ER.ErrandBoard()
    e = b.outsource(1000.0, 'ralsei', 'susie', 'ut.rooms.x', '送信',
                    travel=60, work=120, chance=1.0)
    check('B1 chance=1 ⇒ 成功，delegated_by == from_npc',
          e is not None and e.npc_id == 'susie' and e.delegated_by == 'ralsei',
          (e and e.npc_id, e and e.delegated_by))
    check('B2 外包后 to 在办、from 不在办',
          b.active_of('susie') is e and b.active_of('ralsei') is None)
    check('B3 outsourced_count == 1', b.outsourced_count() == 1, b.outsourced_count())
    check('B4 冷却内不能再外包（can_outsource False + cooldown_left > 0）',
          b.can_outsource(1010.0, 'ralsei') is False
          and b.outsource_cooldown_left(1010.0, 'ralsei') > 0,
          b.outsource_cooldown_left(1010.0, 'ralsei'))
    check('B5 冷却过了可以（can_outsource True）',
          b.can_outsource(1000.0 + ER.OUTSOURCE_COOLDOWN + 1, 'ralsei') is True)
    check('B6 外包给自己 ⇒ None',
          b.outsource(5000.0, 'a', 'a', 's', 'w', chance=1.0) is None)
    check('B7 接手人手上已有在办 ⇒ None（不能把活压给忙人）',
          b.outsource(5000.0, 'kris', 'susie', 's', 'w', chance=1.0) is None)
    check('B8 work 超过 OUTSOURCE_MAX_WORK ⇒ None（只外包简单任务）',
          b.outsource(5000.0, 'kris', 'noelle', 's', 'w',
                      work=ER.OUTSOURCE_MAX_WORK + 1, chance=1.0) is None)
    check('B9 chance=0 ⇒ None',
          b.outsource(5000.0, 'kris', 'noelle', 's', 'w', chance=0.0) is None)
    check('B10 名字带空白 ⇒ None（两个方向都拦）',
          b.outsource(5000.0, ' kris ', 'noelle', 's', 'w', chance=1.0) is None
          and b.outsource(5000.0, 'kris', ' ', 's', 'w', chance=1.0) is None)
    bb = ER.ErrandBoard()
    outs = [bb.outsource(1.0, 'a', 'b', 's', 'w', chance=1.0),
            bb.outsource(1.0, 'c', 'd', 's', 'w', chance=1.0),
            bb.outsource(1.0, 'e', 'f', 's', 'w', chance=1.0),
            bb.outsource(1.0, 'g', 'h', 's', 'w', chance=1.0)]
    check('B11 同时上限 MAX_OUTSOURCED：第 4 条被拒',
          outs[0] is not None and outs[1] is not None and outs[2] is not None
          and outs[3] is None and bb.outsourced_count() == ER.MAX_OUTSOURCED,
          bb.outsourced_count())
    check('B12 看板关 ⇒ None',
          ER.ErrandBoard(enabled=False).outsource(1.0, 'a', 'b', 's', 'w',
                                                  chance=1.0) is None)
    hits = sum(1 for i in range(200) if ER._roll('k%d' % i, ER.OUTSOURCE_CHANCE))
    check('B13 稳定哈希：同 key 同结果，且 0.35 下 200 个 key 命中数在 (30, 110)',
          ER._roll('a|b|c|d', 0.35) == ER._roll('a|b|c|d', 0.35) and 30 < hits < 110,
          hits)
    bf = ER.ErrandBoard()
    for i in range(ER.MAX_ERRANDS):
        bf.assign(1.0, 'n%d' % i, 's', 'w')
    check('B14 名额满（MAX_ERRANDS）⇒ None',
          bf.outsource(1.0, 'x', 'y', 's', 'w', chance=1.0) is None)


# ============================================================ C 持久化
def t_persist():
    print('\n[C] 持久化')
    b = ER.ErrandBoard()
    b.outsource(1000.0, 'ralsei', 'susie', 'ut.rooms.x', '送信', chance=1.0)
    d = b.to_dict()
    check('C1 to_dict 含 outsource 键', 'outsource' in d, list(d))
    b2 = ER.ErrandBoard.from_dict(d)
    check('C2 delegated_by 随档往返',
          b2.active_of('susie') is not None
          and b2.active_of('susie').delegated_by == 'ralsei')
    check('C3 冷却表随档往返（读回后仍不能立刻再外包）',
          b2.can_outsource(1010.0, 'ralsei') is False)
    old = {'enabled': True, 'active': [
        {'npc_id': 'x', 'dest_scene': 's', 'what': 'w', 'start': 0,
         'arrive_at': 1, 'finish_at': 2, 'status': 'traveling',
         'result': '', 'custom_result': ''}], 'done': []}
    b3 = ER.ErrandBoard.from_dict(old)
    check('C4 老档（无 outsource / 无 delegated_by）向后兼容',
          b3.active_of('x') is not None and b3.active_of('x').delegated_by == ''
          and b3.can_outsource(0.0, 'x') is True)


# ============================================================ D 宿主接线
class _Roam(object):
    def __init__(self):
        self.tbl = {}
        self.puts = []
        self.drops = []

    def get(self, nid):
        return self.tbl.get(nid)

    def put(self, nid, scene, now, reason=''):
        self.tbl[nid] = type('R', (), {'scene': scene})()
        self.puts.append((nid, scene, reason))

    def drop(self, nid):
        self.tbl.pop(nid, None)
        self.drops.append(nid)


class _Mem(object):
    def __init__(self):
        self.log = []

    def remember(self, nid, text, who=''):
        self.log.append((nid, text))

    def save(self, nid):
        pass


class _Host(object):
    _npc_errand_tick = RalseiPet._npc_errand_tick
    _npc_errand_commit = RalseiPet._npc_errand_commit
    _npc_errand_note = RalseiPet._npc_errand_note
    assign_errand = RalseiPet.assign_errand
    NPC_ERRAND_OUTSOURCE = True

    def __init__(self, outsource=True):
        self.npc_registry = NS.load_registry()
        self.npc_errand = ER.ErrandBoard()
        self.npc_memory = _Mem()
        self.npc_roam = _Roam()
        self.NPC_ERRAND_OUTSOURCE = outsource
        self.gate_ok = True
        self.saved = 0

    def _motion_eff(self, nid):
        return {'run': 1.0}

    def _motion_note_practice(self, kind, npc_id=None):
        return None

    def _npc_errand_gate(self, nid, dest):
        return (self.gate_ok, '' if self.gate_ok else '进不去')

    def _npc_seed_bodies(self, scene_id=None):
        pass

    def _npc_plan_save(self, force=False):
        return True

    def _npc_errand_save(self, force=False):
        self.saved += 1
        return True

    def _npc_scene_id(self):
        return 'desktop'

    def npc_label(self, nid):
        return {'ralsei': 'Ralsei', 'susie': 'Susie'}.get(nid, nid)

    def _errand_report_ack(self, *a, **k):
        return None


def t_host():
    print('\n[D] 宿主接线')
    h = _Host(True)
    h.npc_roam.put('susie', 'ut.rooms.x', 0.0)
    pick = _errand_outsource_pick(h, 'ralsei', 'ut.rooms.x')
    check('D1 挑人：同世界优先（susie 在 ut.rooms.x ⇒ 选她）',
          pick == 'susie', pick)
    h2 = _Host(True)
    pick2 = _errand_outsource_pick(h2, 'ralsei', 'ut.rooms.x')
    check('D2 挑人：排除自己', pick2 != 'ralsei' and pick2 is not None, pick2)
    h3 = _Host(True)
    h3.npc_errand.assign(0.0, 'susie', 'ut.rooms.x', '忙')
    pick3 = _errand_outsource_pick(h3, 'ralsei', 'ut.rooms.x')
    check('D3 挑人：排除手上已有在办的人', pick3 != 'susie' and pick3 is not None, pick3)
    h4 = _Host(True)
    h4.gate_ok = False
    check('D4 挑人：门控不过的人被排除（全拒 ⇒ None）',
          _errand_outsource_pick(h4, 'ralsei', 'ut.rooms.x') is None)
    old_chance = ER.OUTSOURCE_CHANCE
    ER.OUTSOURCE_CHANCE = 1.0
    try:
        h5 = _Host(True)
        h5.npc_roam.put('susie', 'ut.rooms.x', 0.0)
        r = h5.assign_errand('ralsei', 'ut.rooms.x', '送信', now=2000.0,
                             travel=60, work=120)
    finally:
        ER.OUTSOURCE_CHANCE = old_chance
    check('D5 chance=1 ⇒ assign_errand 把活外包出去（接手人 != ralsei，delegated_by=ralsei）',
          r is not None and r.npc_id != 'ralsei' and r.delegated_by == 'ralsei',
          (r and r.npc_id, r and r.delegated_by))
    check('D6 原被派者那条被撤（ralsei 不在办）',
          h5.npc_errand.active_of('ralsei') is None)
    check('D7 原被派者记忆里有一条"交给 X 去办了"',
          any('交给' in t for _n, t in h5.npc_memory.log), h5.npc_memory.log[:2])
    out = h5._npc_errand_tick(2000.0 + 60 + 120 + 1)
    check('D8 tick 走完 ⇒ finished 1 条', len(out.get('finished') or []) == 1, out)
    check('D9 外包者收到"帮我把…办完了"的回音',
          any('办完了' in t and n == 'ralsei' for n, t in h5.npc_memory.log),
          h5.npc_memory.log)
    h6 = _Host(False)
    r6 = h6.assign_errand('ralsei', 'ut.rooms.x', '送信', now=3000.0,
                          travel=60, work=120)
    check('D10 负控制：没有 NPC_ERRAND_OUTSOURCE 的宿主不外包（老锁零回归）',
          r6 is not None and r6.npc_id == 'ralsei' and r6.delegated_by == '')
    src = _read(MAIN_PY)
    tree = ast.parse(src)
    cls = None
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == 'RalseiPet':
            cls = node
            break
    has_attr = False
    if cls is not None:
        for st in cls.body:
            if isinstance(st, ast.Assign):
                for t in st.targets:
                    if isinstance(t, ast.Name) and t.id == 'NPC_ERRAND_OUTSOURCE':
                        has_attr = True
    fn = None
    if cls is not None:
        for st in cls.body:
            if isinstance(st, ast.FunctionDef) and st.name == 'assign_errand':
                fn = st
    calls = []
    if fn is not None:
        for sub in ast.walk(fn):
            if isinstance(sub, ast.Call):
                f = sub.func
                nm = f.attr if isinstance(f, ast.Attribute) else (
                    f.id if isinstance(f, ast.Name) else None)
                if nm:
                    calls.append(nm)
    check('D11 AST：RalseiPet 有 NPC_ERRAND_OUTSOURCE 类属性，且 assign_errand 真调 _errand_try_outsource',
          has_attr and '_errand_try_outsource' in calls, (has_attr, '_errand_try_outsource' in calls))
    tick = None
    if cls is not None:
        for st in cls.body:
            if isinstance(st, ast.FunctionDef) and st.name == '_npc_errand_tick':
                tick = st
    reads = False
    if tick is not None:
        for sub in ast.walk(tick):
            if isinstance(sub, ast.Constant) and sub.value == 'delegated_by':
                reads = True
    check('D12 AST：_npc_errand_tick 真读 delegated_by（外包闭环）', reads)


# ============================================================ E 自检
def t_selfcheck():
    print('\n[E] 自检')
    raw = open(ER_PY, 'rb').read()
    check('E1 npc_errand.py 无 BOM', not raw.startswith(b'\xef\xbb\xbf'), None)
    names = [n for _ok, n, _d in RESULTS]
    check('E2 判据名无重复', len(names) == len(set(names)), len(names))
    check('E3 判据条数固定（不随环境变）', len(RESULTS) == 36, len(RESULTS))
    _src = _read(__file__)
    _bad = [x + y for x in ('E', 'D') for y in (':/', ':\\')]
    check('E4 零外部盘（不依赖 E/D 盘绝对路径）',
          not any(b in _src for b in _bad), None)


def main():
    t_const()
    t_board()
    t_persist()
    t_host()
    t_selfcheck()
    total = len(RESULTS)
    passed = sum(1 for ok, _n, _d in RESULTS if ok)
    print('-' * 68)
    print('第229轮差事外包：%d/%d PASS, %d FAIL' % (passed, total, total - passed))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
