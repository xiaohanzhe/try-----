# -*- coding: utf-8 -*-
r"""check246 —— 第246轮：借鉴 Lysmor 的记忆层升级（元记忆 + 事件vs主张冲突护栏 + 归档不删）。

用户 2027-01-02 让参考 https://github.com/Lingximo/Lysmor 的记忆架构并批准落地。
Lysmor 是 AGPL-3.0 且已归档 —— **只借思路、不抄代码**，这里按本项目口径重写：

  A `classify_claim`：元记忆 —— 事实 fact 0.90 / 偏好 preference 0.80 /
    推断 inference 0.55（带"说不清/记不清"再降到 0.45）。纯规则、不调模型；
    老记忆没有这两个字段 ⇒ 按 fact / 1.0 处理（不惩罚）。
  B 写入：`add_fragment` 落 `claim_type`/`confidence`；`remember_key`（非 inner）同样落。
  C 冲突护栏（纯函数 `claim_kind` / `_claim_polarity` / `_claim_subject` / `claim_conflict`）：
    主张 vs 主张（同主题、反极性）⇒ supersede；否定事件 vs 肯定主张 ⇒ tension（不改写）；
    事件之间永不矛盾；"不错/特别" 不算否定。
  D 行为级：新主张取代旧片段 + 旧关键记忆；被取代的不再被想起；1 条否定事件只记张力、
    第 2 条才标 `challenged`（置信度 ×0.6）；渲染：推断带"是猜的"、被挑战的主张带
    "后来好像不是这样了"；普通片段不带尾注（负控制）。
  E 归档不删：`forget_cycle` 忘掉的片段进 `archive`（`archived_at`/`archive_reason`），
    不再被召回、落盘读回保留、`reset_all` 连归档一起清、超 `MAX_ARCHIVE` 丢最旧、
    硬上限溢出也归档（`overflow`）。
  K 自检：无 BOM / 判据名无重复 / 条数固定 / 零外部盘。

★ 零网络、零 Qt、零外部盘（库根用 `tempfile`）。
★ 判据之间不共享可变夹具：每条自己新建 MemorySystem。
"""
import io
import os
import sys
import tempfile
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

HERE = os.path.abspath(os.path.dirname(__file__))
ROUND = os.path.abspath(os.path.join(HERE, '..'))
REPO = os.path.abspath(os.path.join(ROUND, '..', '..'))
PET = os.path.join(REPO, 'ralsei_pet')
MODS = os.path.join(PET, 'modules')
MS_PY = os.path.join(MODS, 'memory_system.py')

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
_VAULT = tempfile.mkdtemp(prefix='chk246_')
os.environ['RALSEI_MEMORY_DIR'] = _VAULT
for _p in (os.path.join(PET, 'src'), MODS):
    if _p not in sys.path:
        sys.path.append(_p)

import memory_system as MS  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((bool(ok), name, detail))
    print("[%s] %s%s" % ("PASS" if ok else "FAIL", name,
                         ("  <- " + str(detail)) if detail else ""))


def _read(p):
    with io.open(p, 'r', encoding='utf-8', newline='') as fh:
        return fh.read()


class _P(object):
    pass


def new_ms(tag):
    d = tempfile.mkdtemp(prefix='ms246_%s_' % tag, dir=_VAULT)
    return MS.MemorySystem(_P(), memory_dir=d)


# ============================================================ A 元记忆（纯函数）
def t_claim():
    print('\n[A] 元记忆 classify_claim（事实 / 偏好 / 推断 + 置信度）')
    M = MS.MemorySystem
    check('A1 常量齐全：三种 claim_type',
          tuple(M.CLAIM_TYPES) == ('fact', 'preference', 'inference'),
          M.CLAIM_TYPES)
    check('A2 事实句 → fact / 0.90',
          M.classify_claim('我下午三点去拿快递') == ('fact', 0.90),
          M.classify_claim('我下午三点去拿快递'))
    check('A3 偏好句 → preference / 0.80',
          M.classify_claim('我喜欢喝奶茶') == ('preference', 0.80),
          M.classify_claim('我喜欢喝奶茶'))
    check('A4 推断句 → inference / 0.55',
          M.classify_claim('他大概是想找人说说话') == ('inference', 0.55),
          M.classify_claim('他大概是想找人说说话'))
    check('A5 推断 + 不确定措辞 → 0.45',
          M.classify_claim('我也说不清，可能他忘了') == ('inference', 0.45),
          M.classify_claim('我也说不清，可能他忘了'))
    check('A6 空串 / None 不炸 → fact',
          M.classify_claim('') == ('fact', 0.90)
          and M.classify_claim(None) == ('fact', 0.90),
          M.classify_claim(None))


# ============================================================ B 写入落字段
def t_write():
    print('\n[B] 写入落字段')
    now = time.time()
    ms = new_ms('B')
    f1 = ms.add_fragment('我喜欢喝奶茶', who='user', now=now - 30)
    check('B1 偏好片段带 claim_type=preference / 0.8',
          f1.get('claim_type') == 'preference' and f1.get('confidence') == 0.8,
          (f1.get('claim_type'), f1.get('confidence')))
    f2 = ms.add_fragment('他大概是想找人说说话', who='ralsei', now=now - 20)
    check('B2 推断片段带 claim_type=inference / 0.55',
          f2.get('claim_type') == 'inference' and f2.get('confidence') == 0.55,
          (f2.get('claim_type'), f2.get('confidence')))
    k = ms.remember_key('user_told', '我讨厌喝奶茶', importance=0.9)
    check('B3 关键记忆也带元记忆字段',
          k.get('claim_type') == 'preference' and k.get('confidence') == 0.8,
          (k.get('claim_type'), k.get('confidence')))
    ki = ms.remember_key('inner', '盘算', where='教室')
    check('B4 内在活动不加元记忆字段（保持原记录形状）',
          'claim_type' not in ki, sorted(ki.keys()))


# ============================================================ C 冲突护栏（纯函数）
def t_guard():
    print('\n[C] 冲突护栏（纯函数）')
    M = MS.MemorySystem
    check('C1 主张识别：总是 → claim；偏好句 → claim；一次事件 → event',
          M.claim_kind('我总是早起') == 'claim'
          and M.claim_kind('我喜欢喝奶茶') == 'claim'
          and M.claim_kind('我昨天吃了一次火锅') == 'event',
          (M.claim_kind('我总是早起'), M.claim_kind('我喜欢喝奶茶'),
           M.claim_kind('我昨天吃了一次火锅')))
    check('C2 主张 vs 主张（同主题反极性）→ supersede',
          M.claim_conflict('我喜欢喝奶茶', '我讨厌喝奶茶') == 'supersede',
          M.claim_conflict('我喜欢喝奶茶', '我讨厌喝奶茶'))
    check('C3 主张 vs 主张（总是 / 再也不）→ supersede',
          M.claim_conflict('我总是早起', '我再也不早起了') == 'supersede',
          M.claim_conflict('我总是早起', '我再也不早起了'))
    check('C4 否定事件 vs 肯定主张 → tension（不是 supersede）',
          M.claim_conflict('我总是早起', '昨天我没早起') == 'tension',
          M.claim_conflict('我总是早起', '昨天我没早起'))
    check('C5 事件 vs 事件永不冲突（负控制）',
          M.claim_conflict('我昨天吃了火锅', '我今天没吃火锅') == '',
          M.claim_conflict('我昨天吃了火锅', '我今天没吃火锅'))
    check('C6 不同主题不冲突（负控制）',
          M.claim_conflict('我喜欢喝奶茶', '我讨厌吃火锅') == '',
          M.claim_conflict('我喜欢喝奶茶', '我讨厌吃火锅'))
    check('C7 同极性不冲突（负控制）',
          M.claim_conflict('我喜欢喝奶茶', '我最喜欢喝奶茶') == '',
          M.claim_conflict('我喜欢喝奶茶', '我最喜欢喝奶茶'))
    check('C8 "不错 / 特别" 不算否定词',
          M._claim_polarity('今天天气不错') == 'pos'
          and M._claim_polarity('我特别喜欢吃火锅') == 'pos',
          (M._claim_polarity('今天天气不错'), M._claim_polarity('我特别喜欢吃火锅')))


# ============================================================ D 行为级
def t_behavior():
    print('\n[D] 行为级：主张被取代 / 事件只记张力 / 渲染留余地')
    now = time.time()
    ms = new_ms('D')
    f1 = ms.add_fragment('我喜欢喝奶茶', who='user', now=now - 100)
    f2 = ms.add_fragment('我讨厌喝奶茶', who='user', now=now - 50)
    check('D1 新主张取代旧片段：旧片段 superseded 且指向新 id',
          f1.get('superseded') is True and f1.get('superseded_by') == f2.get('id'),
          (f1.get('superseded'), f1.get('superseded_by'), f2.get('id')))
    old_key = [k for k in ms.keys if k.get('text') == '我喜欢喝奶茶']
    check('D2 旧的关键记忆同样被取代（superseded + superseded_by）',
          bool(old_key) and old_key[0].get('superseded') is True
          and old_key[0].get('superseded_by') == f2.get('id'),
          [(k.get('text'), k.get('superseded'), k.get('superseded_by'))
           for k in ms.keys])
    hits = ms.recall('奶茶', limit=5, reinforce=False)
    texts = [str(h.get('text') or '') for h in hits]
    check('D3 被取代的旧主张不再被想起，新主张能想起',
          not any(t == '我喜欢喝奶茶' for t in texts)
          and any(t == '我讨厌喝奶茶' for t in texts),
          texts)

    ms2 = new_ms('D2')
    k = ms2.remember_key('user_told', '我总是早起', importance=0.9)
    ms2.add_fragment('昨天我没早起', who='user', now=now - 10)
    check('D4 1 条否定事件：不改写主张、不挑战（只记张力）',
          not k.get('superseded') and not k.get('challenged')
          and len(k.get('challenges') or []) == 1,
          (k.get('superseded'), k.get('challenged'), k.get('challenges')))
    ms2.add_fragment('前天我也没早起', who='user', now=now - 5)
    check('D5 第 2 条否定事件：主张标 challenged、置信度 ×0.6',
          k.get('challenged') is True and k.get('confidence') == 0.54
          and not k.get('superseded') and len(k.get('challenges') or []) == 2,
          (k.get('challenged'), k.get('confidence'), len(k.get('challenges') or [])))

    ms3 = new_ms('D3')
    ms3.add_fragment('他大概是想找人说说话', who='ralsei', now=now - 20)
    txt = ms3.recall_text('找人说话', limit=3)
    check('D6 推断片段渲染带"是猜的"尾注',
          '（这句是猜的，不一定准）' in txt,
          txt.splitlines()[-1] if txt else '')
    ms4 = new_ms('D4')
    ms4.remember_key('user_told', '我总是早起', importance=0.9)
    ms4.add_fragment('昨天我没早起', who='user', now=now - 10)
    ms4.add_fragment('前天我也没早起', who='user', now=now - 5)
    txt2 = ms4.recall_text('早起', limit=3)
    check('D7 被挑战过的主张渲染带"后来好像不是这样了"',
          '（不过后来好像不是这样了）' in txt2,
          [ln for ln in txt2.splitlines() if '早起' in ln][:1])
    ms5 = new_ms('D5')
    ms5.add_fragment('我们去公园散步了', who='user', now=now - 30)
    txt3 = ms5.recall_text('公园', limit=3)
    check('D8 负控制：普通片段渲染不带任何尾注',
          '说过「' in txt3 and '（这句是猜的' not in txt3
          and '后来好像不是' not in txt3,
          txt3.splitlines()[-1] if txt3 else '')


# ============================================================ E 归档不删
def t_archive():
    print('\n[E] 归档不删')
    now = time.time()
    old = now - 3 * 86400.0
    ms = new_ms('E')
    w = ms.add_fragment('这是一句几乎没人会再提起的碎碎念内容', who='ralsei', now=old)
    w['strength'] = 0.01
    ms.forget_cycle(now=now)
    check('E1 被忘掉的片段进 archive（带 archived_at / archive_reason）',
          len(ms.archive) == 1 and ms.archive[0].get('archive_reason') == 'forgotten'
          and isinstance(ms.archive[0].get('archived_at'), float)
          and not any(x is w for x in ms.fragments),
          [(a.get('archive_reason'), a.get('archived_at') is not None)
           for a in ms.archive])
    hits = ms.recall('碎碎念', limit=3, reinforce=False)
    # 日摘要按设计保留梗概（"细节忘了，梗概留下"）—— 这里只钉**归档片段本身**不再被想起
    check('E2 归档片段不再被召回（日摘要梗概不算，负控制）',
          not any((not h.get('is_digest'))
                  and '碎碎念' in str(h.get('text') or '') for h in hits),
          [(h.get('is_digest'), str(h.get('text'))[:14]) for h in hits])
    ms.save_memory()
    ms2 = MS.MemorySystem(_P(), memory_dir=ms.memory_dir)
    check('E3 落盘再读回：archive 保留、stats 计数一致',
          len(ms2.archive) == 1 and ms2.get_memory_stats().get('archive') == 1,
          (len(ms2.archive), ms2.get_memory_stats().get('archive')))
    ms2.reset_all()
    check('E4 隐私清理 reset_all 连归档一起清', len(ms2.archive) == 0,
          len(ms2.archive))

    ms3 = new_ms('E2')
    for i in range(MS.MemorySystem.MAX_ARCHIVE + 5):
        ms3._archive_fragment({'id': i, 'text': '归档测试%d' % i}, now, 'forgotten')
    check('E5 归档有上限：超 MAX_ARCHIVE 丢最旧的（留最新的）',
          len(ms3.archive) == MS.MemorySystem.MAX_ARCHIVE
          and ms3.archive[-1].get('id') == MS.MemorySystem.MAX_ARCHIVE + 4
          and ms3.archive[0].get('id') == 5,
          (len(ms3.archive), ms3.archive[0].get('id'),
           ms3.archive[-1].get('id')))

    ms4 = new_ms('E3')
    ms4.MAX_FRAGMENTS = 3
    for i in range(5):
        f = ms4.add_fragment('溢出归档测试第%d句内容' % i, who='user',
                             now=now - 100 + i)
        f['strength'] = 0.9
        f['tier'] = 'permanent'
    ms4.forget_cycle(now=now)
    check('E6 硬上限溢出也归档（archive_reason=overflow）',
          len(ms4.fragments) == 3 and len(ms4.archive) == 2
          and all(a.get('archive_reason') == 'overflow' for a in ms4.archive),
          [a.get('archive_reason') for a in ms4.archive])


# ============================================================ K 自检
def t_selfcheck():
    print('\n[K] 自检')
    raw = open(MS_PY, 'rb').read()
    check('K1 memory_system.py 无 BOM', not raw.startswith(b'\xef\xbb\xbf'), None)
    names = [n for _ok, n, _d in RESULTS]
    check('K2 判据名无重复', len(names) == len(set(names)), len(names))
    check('K3 判据条数固定（不随环境变）', len(RESULTS) == 34, len(RESULTS))
    _src = _read(__file__)
    _bad = [x + y for x in ('E', 'D') for y in (':/', ':\\')]
    check('K4 零外部盘（不依赖 E/D 盘绝对路径）',
          not any(b in _src for b in _bad), None)


def main():
    t_claim()
    t_write()
    t_guard()
    t_behavior()
    t_archive()
    t_selfcheck()
    total = len(RESULTS)
    passed = sum(1 for ok, _n, _d in RESULTS if ok)
    print('-' * 68)
    print('第246轮 Lysmor 借鉴·记忆层：%d/%d PASS, %d FAIL'
          % (passed, total, total - passed))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
