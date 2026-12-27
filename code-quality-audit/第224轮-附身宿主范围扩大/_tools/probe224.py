# -*- coding: utf-8 -*-
"""第224轮探针：附身宿主范围扩大（51 个）—— 真模块 + 真登记表，零 GUI。

用法：C:\\Python311\\python.exe code-quality-audit\\第224轮-附身宿主范围扩大\\_tools\\probe224.py
"""
import io
import json
import os
import sys

HERE = os.path.abspath(os.path.dirname(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
PET = os.path.join(ROOT, 'ralsei_pet')
sys.path.insert(0, os.path.join(PET, 'modules'))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

import possession as P  # noqa: E402

REG = os.path.join(PET, 'assets', 'npc', '_registry.json')
reg = json.load(io.open(REG, 'r', encoding='utf-8'))
ids = {n.get('id') for n in (reg.get('npcs') or [])}

passed = failed = 0


def check(desc, cond):
    global passed, failed
    if cond:
        passed += 1
        print('[PASS] %s' % desc)
    else:
        failed += 1
        print('[FAIL] %s' % desc)


print('== 1. POSSESSION_KINDS ==')
print('len =', len(P.POSSESSION_KINDS))
print('values =', sorted(set(P.POSSESSION_KINDS.values())))
check('类别表恰 51 个', len(P.POSSESSION_KINDS) == 51)
check('全部 KIND_CONSENT', all(v == P.KIND_CONSENT for v in P.POSSESSION_KINDS.values()))
check('表内 id 全在登记表', not (set(P.POSSESSION_KINDS) - ids))

print('== 2. build_targets ==')
ts = P.build_targets(reg)
print('targets =', len(ts))
check('build_targets 恰 51 个', len(ts) == 51)
check('build_targets 与表一致', sorted(t.npc_id for t in ts) == sorted(P.POSSESSION_KINDS))

print('== 3. 新成员（抽样）==')
for nid in ('susie', 'ralsei', 'king', 'queen', 'spamton', 'tenna', 'mike', 'flowery',
            'knight', 'ut_sans', 'ut_toriel', 'hy_clover', 'ot_sans', 'os_niko'):
    check('%s ⇒ KIND_CONSENT / needs_consent' % nid,
          P.kind_of(nid) == P.KIND_CONSENT and P.needs_consent(nid))

print('== 4. 名单外（负控制）==')
for nid in ('lancer', 'berdly', 'rouxls', 'toriel', 'asgore', 'noelle', 'gerson',
            'os_the_world_machine', 'os_the_author', 'os_rue', 'hammerguy', '__nope__'):
    check('%s ⇒ KIND_FORBIDDEN' % nid, P.kind_of(nid) == P.KIND_FORBIDDEN)

print('== 5. 行为：真目标请求 ⇒ MODE_ASKING ==')
for nid in ('kris', 'susie', 'king', 'ut_sans', 'hy_clover', 'ot_sans', 'os_niko'):
    st = P.PossessionState()
    t = P.target_from_registry(nid, {'id': nid, 'name_cn': 'X'}, scene='s')
    check('%s 请求 ⇒ MODE_ASKING' % nid, st.request(t, scene='s') == P.MODE_ASKING)

print('=== 第224轮探针：PASS=%d FAIL=%d ===' % (passed, failed))
sys.exit(1 if failed else 0)
