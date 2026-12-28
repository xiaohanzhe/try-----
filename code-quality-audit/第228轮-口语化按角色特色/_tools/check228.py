# -*- coding: utf-8 -*-
r"""check228 —— 口语化按角色特色（语体登记表 + 口语覆盖句 + 正式角色撤口语正例）（第228轮）。

用户口径（2026-12-28）：
  「1里面有些人本身特色就是不怎么口语」

本套件钉五件事：
  A 登记表：`_register.json` 可读、default=colloquial、formal 名单锁死 6 人、
    每人都有依据、依据关键词真的出现在该角色人设正文里（证据可复查）；
  B 查询：`register_of` 对 formal / 口语 / 未知 / None / 读不到文件 / 坏 JSON 的行为；
  C 注入：口语角色 prompt 带 `COLLOQUIAL_RULE`；formal 与 machine 档**不带**；
    位置在 `SPEAK_RULES` 之后；formal 的 prompt 结构逐字等于旧版（没有多余块）；
  D 规则自身：正例、无极端词、无括号、无英文、无禁令词、长度上限（113g 写法红线）；
  E 落盘：4 份 formal 人设里第199轮补的口语正例已撤、口语角色仍在、
    索引 `_personas.json` 与磁盘同源、节结构没变、经典台词没删；
  F 回归锁：`SPEAK_RULES` 未被本轮改动、`_kinds.json` machine 名单未变、
    两轴正交（hy_guardener 同时 formal + machine）；
  G 自检：无 BOM / 判据名无重复 / 条数固定 / 零外部盘。

★ 零 Qt、零网络、零外部盘（临时目录用 tempfile）。
"""
import ast
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

HERE = os.path.abspath(os.path.dirname(__file__))
ROUND = os.path.abspath(os.path.join(HERE, '..'))
REPO = os.path.abspath(os.path.join(ROUND, '..', '..'))
PET = os.path.join(REPO, 'ralsei_pet')
MODS = os.path.join(PET, 'modules')
NPC = os.path.join(PET, 'assets', 'npc')
PER = os.path.join(NPC, 'persona')
NP_PY = os.path.join(MODS, 'npc_persona.py')
REG_JSON = os.path.join(NPC, '_register.json')
KINDS_JSON = os.path.join(NPC, '_kinds.json')
IDX_JSON = os.path.join(NPC, '_personas.json')

if MODS not in sys.path:
    sys.path.append(MODS)

import npc_persona as NP  # noqa: E402

RESULTS = []
_VAULT = tempfile.mkdtemp(prefix='chk228_')


def check(name, ok, detail=""):
    RESULTS.append((bool(ok), name, detail))
    print("[%s] %s%s" % ("PASS" if ok else "FAIL", name,
                         ("  <- " + str(detail)) if detail else ""))


def _read(p):
    with io.open(p, 'r', encoding='utf-8', newline='') as fh:
        return fh.read()


def _json(p):
    with io.open(p, 'rb') as fh:
        return json.loads(fh.read().decode('utf-8'))


#: 期望的 formal 名单（锁死：改名单必须同时改这里 + 写依据）
WANT_FORMAL = ['berdly', 'hy_guardener', 'os_cedric', 'os_the_author',
               'os_the_world_machine', 'rouxls']

#: 每份 formal 人设里**必须能找到**的依据关键词（人设原文）
EVIDENCE = {
    'rouxls': '文白混用',
    'os_cedric': '口语',
    'os_the_author': '书面',
    'hy_guardener': '正式',
    'berdly': '学术化',
    'os_the_world_machine': '正式',
}

#: 第199轮补的 6 条中性口语正例（与 apply199.EX_POOL 同源）
EX_POOL = [
    u'· 平常接话的样子：“嗯，我想想啊。”“哦，对，就是那样。”',
    u'· 普通一句话就是一口气说完：“我也是刚知道，还没细看呢。”',
    u'· “等下，我好像记错了。”“你说得对，我搞混了。”',
    u'· “这个啊……我一时说不上来，反正不坏。”“行，那就这样吧。”',
    u'· “刚才有点乱，现在好多了。”“是有点怪，不过还能应付。”',
    u'· “你要是着急就先走，我随后跟上。”',
]

#: 113g 的极端词表（规则里不许出现）
EXTREME = ('暴躁', '柔弱', '过分', '过度', '动不动就', '太凶', '太软',
           '撒娇', '歇斯底里', '尖叫', '哭诉', '卑微', '发火', '撒野')

#: 禁令词（113g 实测：描述"违规长什么样"会把违规率从 1/10 推到 10/10）
BAN_WORDS = ('不要', '别', '禁止', '不许', '不能', '不准', '切忌', '避免')


def _persona_ids():
    return sorted(f[:-4] for f in os.listdir(PER) if f.endswith('.txt'))


# ============================================================ A 登记表
def t_registry():
    print('\n[A] 语体登记表 _register.json')
    check('A1 _register.json 在盘上且 JSON 可读（dict）',
          os.path.isfile(REG_JSON) and isinstance(_json(REG_JSON), dict), REG_JSON)
    data = _json(REG_JSON)
    check('A2 schema_version 是 int 且 default == colloquial',
          type(data.get('schema_version')) is int and data.get('default') == 'colloquial',
          (data.get('schema_version'), data.get('default')))
    regs = data.get('registers') or {}
    check('A3 registers 里每个值都在 REGISTERS 里（colloquial / formal）',
          bool(regs) and all(v in NP.REGISTERS for v in regs.values()),
          sorted(set(regs.values())))
    formal = sorted(k for k, v in regs.items() if v == 'formal')
    check('A4 formal 名单锁死 6 人（文言 / 书面 / 正式 / 学术腔 / 系统弹窗）',
          formal == WANT_FORMAL, formal)
    why = data.get('why') or {}
    check('A5 每个 formal 都有非空依据（why）',
          all(isinstance(why.get(k), str) and why.get(k).strip() for k in formal),
          [k for k in formal if not (why.get(k) or '').strip()])
    ids = _persona_ids()
    check('A6 formal 名单 ⊆ 76 份人设 id（都在盘上）',
          set(formal) <= set(ids) and len(ids) == 76,
          (len(ids), sorted(set(formal) - set(ids))))
    bad = []
    for k in formal:
        t = _read(os.path.join(PER, k + '.txt'))
        if EVIDENCE[k] not in t:
            bad.append(k)
    check('A7 依据关键词真的出现在该角色人设正文里（证据可复查）',
          not bad, bad)
    check('A8 负控制：口语角色（ut_sans / susie / queen）不在 formal 名单里',
          not [k for k in ('ut_sans', 'susie', 'queen') if k in formal], formal)


# ============================================================ B 查询
def t_lookup():
    print('\n[B] register_of / load_registers')
    check('B1 register_of(rouxls) == formal', NP.register_of('rouxls') == 'formal',
          NP.register_of('rouxls'))
    check('B2 register_of(ut_sans) == colloquial',
          NP.register_of('ut_sans') == 'colloquial', NP.register_of('ut_sans'))
    check('B3 register_of(未知 id) == colloquial（保守默认）',
          NP.register_of('__no_such_npc__') == 'colloquial',
          NP.register_of('__no_such_npc__'))
    check('B4 register_of(None) / register_of("") == colloquial',
          NP.register_of(None) == 'colloquial' and NP.register_of('') == 'colloquial',
          (NP.register_of(None), NP.register_of('')))
    miss = os.path.join(_VAULT, 'nope_assets')
    check('B5 读不到 _register.json ⇒ 全 colloquial（不抛）',
          NP.register_of('rouxls', assets_dir=miss) == 'colloquial',
          NP.register_of('rouxls', assets_dir=miss))
    bad_dir = os.path.join(_VAULT, 'bad_assets', 'npc')
    os.makedirs(bad_dir, exist_ok=True)
    with io.open(os.path.join(bad_dir, '_register.json'), 'wb') as fh:
        fh.write(b'{not json')
    got = NP.register_of('rouxls', assets_dir=os.path.join(_VAULT, 'bad_assets'))
    check('B6 坏 JSON ⇒ 不抛、按 colloquial 处理（静默降级）',
          got == 'colloquial', got)


# ============================================================ C 注入
def t_inject():
    print('\n[C] build_system_prompt 注入')
    p_sans = NP.build_system_prompt('Sans', '人设正文', npc_id='ut_sans')
    check('C1 口语角色（ut_sans）prompt 含 COLLOQUIAL_RULE',
          NP.COLLOQUIAL_RULE in p_sans, len(p_sans))
    leak = [k for k in WANT_FORMAL
            if NP.COLLOQUIAL_RULE in NP.build_system_prompt('X', '人设正文', npc_id=k)]
    check('C2 formal 角色 prompt 不含 COLLOQUIAL_RULE', not leak, leak)
    machines = [k for k, v in (NP.load_kinds() or {}).items() if v == 'machine']
    mleak = [k for k in machines
             if NP.COLLOQUIAL_RULE in NP.build_system_prompt('X', '人设正文', npc_id=k)]
    check('C3 machine 档 prompt 不含 COLLOQUIAL_RULE（即使语体是 colloquial）',
          len(machines) == 6 and not mleak, (len(machines), mleak))
    i_rule = p_sans.find(NP.COLLOQUIAL_RULE)
    i_speak = p_sans.find(NP.SPEAK_RULES)
    check('C4 位置：COLLOQUIAL_RULE 在 SPEAK_RULES 之后',
          0 <= i_speak < i_rule, (i_speak, i_rule))
    p_roux = NP.build_system_prompt('X', '人设正文', npc_id='rouxls')
    want = '\n\n'.join(['人设正文', NP.WHO_IS_TALKING, NP.SPEAK_RULES])
    check('C5 formal 的 prompt 逐字等于旧版结构（人设 + WHO_IS_TALKING + SPEAK_RULES）',
          p_roux == want, (len(p_roux), len(want)))
    p_susie = NP.build_system_prompt('X', '人设正文', npc_id='susie')
    check('C6 口语角色 = 旧版结构 + COLLOQUIAL_RULE（只多这一段）',
          p_susie == want + '\n\n' + NP.COLLOQUIAL_RULE,
          len(p_susie) - len(want))
    check('C7 负控制：空人设仍返回空串（不因规则凭空造 prompt）',
          NP.build_system_prompt('X', '', npc_id='ut_sans') == '', None)


# ============================================================ D 规则自身
def t_rule():
    print('\n[D] COLLOQUIAL_RULE 自身（113g 写法红线）')
    r = NP.COLLOQUIAL_RULE
    check('D1 非空且带中性正例（「」引号里一句日常话）',
          bool(r.strip()) and '「' in r and '」' in r, len(r))
    hit = [w for w in EXTREME if w in r]
    check('D2 不含极端词（不把极端演法描述出来）', not hit, hit)
    check('D3 不含括号（别把括号风格又带回来）',
          '（' not in r and '(' not in r, None)
    import re as _re
    eng = _re.findall(r'[A-Za-z]{2,}', r)
    check('D4 不含英文单词（中文产品里说英文＝把角色带跑）', not eng, eng)
    ban = [w for w in BAN_WORDS if w in r]
    check('D5 不含禁令词（只描述正常是什么样）', not ban, ban)
    check('D6 长度 ≤ 120 字（覆盖句不能变成新的长段）', len(r) <= 120, len(r))


# ============================================================ E 落盘
def t_disk():
    print('\n[E] 落盘：formal 撤口语正例 / 口语角色仍在 / 索引同源')
    left = {}
    for k in WANT_FORMAL:
        t = _read(os.path.join(PER, k + '.txt'))
        n = sum(1 for x in EX_POOL if x in t)
        if n:
            left[k] = n
    check('E1 4 份 formal 人设里第199轮补的口语正例已撤（0 条）',
          not left, left)
    t_sans = _read(os.path.join(PER, 'ut_sans.txt'))
    n_sans = sum(1 for x in EX_POOL if x in t_sans)
    check('E2 负控制：口语角色（ut_sans）人设里仍有 2 条正例（没被误删）',
          n_sans == 2, n_sans)
    idx = _json(IDX_JSON)
    recs = {r['id']: r for r in idx.get('personas') or []}
    bad = []
    for k in ('rouxls', 'os_cedric', 'os_the_author', 'berdly'):
        rec = recs.get(k)
        if not rec:
            bad.append(k + '(缺索引)')
            continue
        raw = io.open(os.path.join(NPC, rec['file']), 'rb').read()
        t = raw.decode('utf-8')
        want = {
            'chars': len(t),
            'bytes': len(raw),
            'sha256': hashlib.sha256(raw).hexdigest(),
            'sha256_lf': hashlib.sha256(t.replace('\r\n', '\n').encode('utf-8')).hexdigest(),
        }
        if any(rec.get(f) != v for f, v in want.items()):
            bad.append(k)
    check('E3 索引 _personas.json 与磁盘同源（chars/bytes/sha256/sha256_lf）',
          not bad, bad)
    bad_sec = []
    for k in ('rouxls', 'os_cedric', 'os_the_author', 'berdly'):
        t = _read(os.path.join(PER, k + '.txt'))
        body = t.split('【本项目补充')[0]
        secs = [m.group(1).strip() for m in
                __import__('re').finditer(r'^【(.+?)】\s*$', body, __import__('re').M)]
        if secs != (recs.get(k) or {}).get('sections'):
            bad_sec.append(k)
    check('E4 4 份 formal 人设的【】节结构与索引一致（没删节）', not bad_sec, bad_sec)
    lost = []
    for k in WANT_FORMAL:
        t = _read(os.path.join(PER, k + '.txt'))
        if ('经典台词' not in t) and ('经典文字' not in t):
            lost.append(k)
    check('E5 4 份 formal 人设的经典台词段仍在（英文依据一条不删）', not lost, lost)


# ============================================================ F 回归锁
def t_lock():
    print('\n[F] 回归锁：SPEAK_RULES / _kinds / 两轴正交')
    check('F1 SPEAK_RULES 未被本轮改动（仍以 PERSONA_TONE_HUMAN 结尾、不含 COLLOQUIAL_RULE）',
          NP.SPEAK_RULES.endswith(NP.PERSONA_TONE_HUMAN)
          and NP.COLLOQUIAL_RULE not in NP.SPEAK_RULES
          and NP.COLLOQUIAL_RULE not in NP.PERSONA_TONE_HUMAN,
          len(NP.SPEAK_RULES))
    kinds = NP.load_kinds()
    check('F2 _kinds.json machine 名单仍是 6 个',
          sorted(k for k, v in kinds.items() if v == 'machine')
          == ['hy_axis', 'hy_guardener', 'os_kelvin', 'os_prophetbot',
              'os_prototype', 'os_rowbot'], len(kinds))
    ids = _persona_ids()
    regs = NP.load_registers()
    formal = [k for k, v in regs.items() if v == 'formal']
    check('F3 76 份人设全覆盖：formal 6 + 其余 70 走 default colloquial',
          len(ids) == 76 and len(formal) == 6 and set(formal) <= set(ids),
          (len(ids), len(formal)))
    check('F4 两轴正交：hy_guardener 同时是 formal 与 machine；os_kelvin 只占 machine',
          NP.register_of('hy_guardener') == 'formal'
          and NP.kind_of('hy_guardener') == 'machine'
          and NP.register_of('os_kelvin') == 'colloquial'
          and NP.kind_of('os_kelvin') == 'machine',
          (NP.register_of('os_kelvin'), NP.kind_of('os_kelvin')))


# ============================================================ G 自检
def t_selfcheck():
    print('\n[G] 自检')
    raw = open(NP_PY, 'rb').read()
    check('G1 npc_persona.py 无 BOM', not raw.startswith(b'\xef\xbb\xbf'), None)
    names = [n for _ok, n, _d in RESULTS]
    check('G2 判据名无重复', len(names) == len(set(names)), len(names))
    check('G3 判据条数固定（不随环境变）', len(RESULTS) == 38, len(RESULTS))
    _src = _read(__file__)
    _bad = [x + y for x in ('E', 'D') for y in (':/', ':\\')]
    check('G4 零外部盘（不依赖 E/D 盘绝对路径）',
          not any(b in _src for b in _bad), None)


def main():
    t_registry()
    t_lookup()
    t_inject()
    t_rule()
    t_disk()
    t_lock()
    t_selfcheck()
    total = len(RESULTS)
    passed = sum(1 for ok, _n, _d in RESULTS if ok)
    print('-' * 68)
    print('第228轮口语化按角色特色：%d/%d PASS, %d FAIL' % (passed, total, total - passed))
    return 0 if passed == total else 1


if __name__ == '__main__':
    try:
        sys.exit(main())
    finally:
        shutil.rmtree(_VAULT, ignore_errors=True)
