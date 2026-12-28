# -*- coding: utf-8 -*-
r"""check227 —— 四类记忆（瞬时/短期/长期/终身）+ 回溯型问句兜底 + 关键记忆/反馈接线（第227轮）。

用户口径（2026-12-28）：
  「记忆针对人类来参考（也就是遗忘曲线，但也分侧重点，就像我们也能终身记住一些东西，
    可以用生物书里说的那种记忆种类，瞬时记忆，短期，长期，终身这样的）」
  「3（关键记忆 / 反馈学习）做一下吧」
  「2（记忆回溯能答上来）」

本套件钉四件事：
  A 常量：四档齐全、τ 递增、permanent 无 τ、遗忘门槛按档、升档门槛递增、先压摘要再忘；
  B 初始档位：低→瞬时 / 中→短期 / 高→长期；老数据（无 tier）按显著度派生、不写回；
  C 衰减：按档位取 τ（艾宾浩斯），显著度做"侧重点"加权；终身不衰减；
  D 升档：复述够多升一档，到终身不再衰减；
  E 遗忘：弱片段被忘、**忘之前那天的日摘要先压出来**、24h 保护、关键记忆免疫；
  F 回溯兜底：回溯型问句（你还记得…/之前聊过…）放行最近 1 条日摘要；无摘要放行最近片段；
    无关问句仍返回空（负控制）；
  G 接线：`remember_key` 在 add_fragment 里自动登记重要的话；`recall_feedback` 在 main 里
    被调用；`recall_text` 记下 token；
  H 自检：无 BOM / 判据名无重复 / 条数固定 / 零外部盘。

★ 零 Qt、零网络、零外部盘（库根用 `tempfile`）。
★ 判据之间不共享可变夹具：每条自己新建 MemorySystem。
"""
import ast
import io
import os
import shutil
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
MAIN_PY = os.path.join(PET, 'src', 'main.py')

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
_VAULT = tempfile.mkdtemp(prefix='chk227_')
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
    d = tempfile.mkdtemp(prefix='ms227_%s_' % tag, dir=_VAULT)
    return MS.MemorySystem(_P(), memory_dir=d)


# ============================================================ A 常量与档位
def t_const():
    print('\n[A] 常量与档位')
    check('A1 四档齐全（瞬时 / 短期 / 长期 / 终身）',
          tuple(MS.MemorySystem.MEMORY_TIERS) == ('instant', 'short', 'long', 'permanent'),
          MS.MemorySystem.MEMORY_TIERS)
    tau = MS.MemorySystem.TIER_TAU
    check('A2 τ 递增且终身无 τ（permanent is None）',
          tau.get('instant') and tau.get('short') and tau.get('long')
          and tau['instant'] < tau['short'] < tau['long']
          and tau.get('permanent') is None, tau)
    fl = MS.MemorySystem.TIER_FLOOR
    check('A3 遗忘门槛按档位（终身 = 0.0，永不删）',
          set(fl) == set(MS.MemorySystem.MEMORY_TIERS) and fl.get('permanent') == 0.0, fl)
    pr = MS.MemorySystem.TIER_PROMOTE_REHEARSALS
    check('A4 升档门槛递增（瞬时 < 短期 < 长期）',
          pr.get('instant') and pr.get('short') and pr.get('long')
          and pr['instant'] < pr['short'] < pr['long'], pr)
    check('A5 先压摘要再忘（DIGEST_AFTER_DAYS == KEEP_FULL_DAYS == 1.0）',
          float(MS.MemorySystem.DIGEST_AFTER_DAYS) == 1.0
          and float(MS.MemorySystem.KEEP_FULL_DAYS) == 1.0,
          (MS.MemorySystem.DIGEST_AFTER_DAYS, MS.MemorySystem.KEEP_FULL_DAYS))
    check('A6 回溯标记与关键记忆正则都在位',
          all(w in MS.MemorySystem.RECOLLECT_CUES for w in ('记得', '之前', '聊过'))
          and bool(MS.MemorySystem.KEY_MEMORY_RE.search('记住，我喜欢草莓')), None)


# ============================================================ B 初始档位
def t_initial_tier():
    print('\n[B] 初始档位')
    now = time.time()
    ms = new_ms('B')
    a = ms.add_fragment('嗯嗯', who='ralsei', now=now)
    b = ms.add_fragment('今天天气不错，我们去公园散步了', who='user', now=now)
    c = ms.add_fragment('很久以前但很显著的一段重要回忆内容', who='user',
                        importance=0.95, now=now)
    check('B1 低显著（自己随口一句）→ 瞬时', a.get('tier') == 'instant', a.get('tier'))
    check('B2 中等显著（主人普通一句）→ 短期', b.get('tier') == 'short', b.get('tier'))
    check('B3 高显著（importance 0.95）→ 长期', c.get('tier') == 'long', c.get('tier'))
    old = {'salience': 0.95, 'text': '老数据没有 tier 字段'}
    check('B4 老数据无 tier ⇒ 按显著度派生（不写回）',
          ms.tier_of(old) == 'long' and 'tier' not in old, ms.tier_of(old))


# ============================================================ C 衰减
def t_decay():
    print('\n[C] 衰减（艾宾浩斯 + 侧重点）')
    now = time.time()
    old = now - 6 * 86400.0
    ms = new_ms('C')
    a = ms.add_fragment('嗯嗯', who='ralsei', now=old)
    b = ms.add_fragment('今天天气不错，我们去公园散步了', who='user', now=old)
    c = ms.add_fragment('很久以前但很显著的一段重要回忆内容', who='user',
                        importance=0.95, now=old)
    for x in (a, b, c):
        x['strength'] = 0.8
    ms.forget_cycle(now=now)
    check('C1 瞬时档 6 天后衰减到 ~0', float(a.get('strength', 1)) < 0.05,
          a.get('strength'))
    check('C2 短期档 6 天后也低于门槛', float(b.get('strength', 1)) < 0.08,
          b.get('strength'))
    check('C3 长期档 6 天后仍留得住（衰减了但慢）',
          0.3 < float(c.get('strength', 0)) < 0.8, c.get('strength'))

    # 侧重点：同一档位（短期），显著度高的衰减慢
    ms2 = new_ms('C2')
    lo = ms2.add_fragment('普通的一句闲聊内容', who='user', now=old)
    hi = ms2.add_fragment('很显著的一句闲聊内容', who='user', now=old)
    lo['tier'] = hi['tier'] = 'short'
    lo['salience'], hi['salience'] = 0.5, 0.9
    lo['strength'] = hi['strength'] = 0.8
    ms2.forget_cycle(now=now)
    check('C4 同档位：显著度高的忘得慢（侧重点）',
          float(hi.get('strength', 0)) > float(lo.get('strength', 0)),
          (lo.get('strength'), hi.get('strength')))

    # 终身：不衰减
    ms3 = new_ms('C3')
    p = ms3.add_fragment('终身记忆测试句', who='user', now=old)
    p['tier'] = 'permanent'
    p['strength'] = 0.8
    ms3.forget_cycle(now=now)
    check('C5 终身档不衰减（strength 原样）', float(p.get('strength')) == 0.8,
          p.get('strength'))


# ============================================================ D 升档
def t_promote():
    print('\n[D] 升档（复述 → 升一档）')
    now = time.time()
    ms = new_ms('D')
    f = ms.add_fragment('复述测试：我喜欢听爵士乐', who='user', now=now)
    f['tier'] = 'instant'
    f['rehearsals'] = 1
    ms._reinforce(f, now, 1.0)
    check('D1 瞬时档复述到 2 次 → 短期', f.get('tier') == 'short', f.get('tier'))
    for _ in range(2):
        ms._reinforce(f, now, 1.0)
    check('D2 短期档复述到 4 次 → 长期', f.get('tier') == 'long', f.get('tier'))
    for _ in range(4):
        ms._reinforce(f, now, 1.0)
    check('D3 长期档复述到 8 次 → 终身', f.get('tier') == 'permanent', f.get('tier'))
    f['strength'] = 0.9
    ms.forget_cycle(now=now + 365 * 86400.0)
    check('D4 升到终身之后一年仍在、强度不变',
          any(x is f for x in ms.fragments) and float(f.get('strength')) == 0.9,
          f.get('strength'))


# ============================================================ E 遗忘与摘要
def t_forget():
    print('\n[E] 遗忘与"忘前压摘要"')
    now = time.time()
    old = now - 3 * 86400.0
    ms = new_ms('E')
    weak = ms.add_fragment('这是一句几乎没人会再提起的碎碎念内容', who='ralsei', now=old)
    weak['strength'] = 0.01
    ms.remember_key('achievement_unlocked', '关键记忆不该被遗忘', importance=1.0)
    ms.forget_cycle(now=now)
    check('E1 又弱又老的片段被忘掉',
          not any(x is weak for x in ms.fragments), len(ms.fragments))
    # ★ 第229轮：detail 原来回显 `digests.keys()`（= 相对 `time.time()` 算出来的日期）
    #   ⇒ 跨零点跑基线就 DIFF（第194轮那条"回显墙钟值"的老坑）。改成只回显布尔/计数。
    check('E2 忘之前那天的日摘要已经压出来（细节忘了、梗概留下）',
          bool(ms.digests) and any('碎碎念' in str(v) for v in ms.digests.values()),
          'digests=%d 含碎碎念=%s' % (
              len(ms.digests),
              any('碎碎念' in str(v) for v in ms.digests.values())))
    check('E3 关键记忆免疫遗忘', len(ms.keys) == 1, len(ms.keys))

    ms2 = new_ms('E2')
    fresh = ms2.add_fragment('刚刚才说过的很新鲜的一句话', who='user', now=now - 600)
    fresh['strength'] = 0.01
    ms2.forget_cycle(now=now)
    check('E4 最近 24 小时内的内容受保护（强度再低也不删）',
          any(x is fresh for x in ms2.fragments), len(ms2.fragments))


# ============================================================ F 回溯兜底
def t_recollect():
    print('\n[F] 回溯型问句兜底')
    ms = new_ms('F')
    ms.digests['2026-12-20'] = '那天聊过塞尔达的剧情，最难忘的是配乐'
    hits = ms.recall('你还记得我们之前聊过什么吗', limit=3, reinforce=False)
    check('F1 回溯型问句 → 放行最近 1 条日摘要',
          len(hits) == 1 and hits[0].get('is_digest') and '塞尔达' in str(hits[0].get('text')),
          [(h.get('kind'), str(h.get('text'))[:16]) for h in hits])

    ms2 = new_ms('F2')
    ms2.add_fragment('昨天我们一起看了星星', who='user', now=time.time() - 3600)
    hits2 = ms2.recall('你还记得我们之前聊过什么吗', limit=3, reinforce=False)
    check('F2 没有日摘要时 → 放行最近 1 条片段',
          len(hits2) == 1 and '星星' in str(hits2[0].get('text')),
          [str(h.get('text'))[:16] for h in hits2])

    ms3 = new_ms('F3')
    ms3.digests['2026-12-20'] = '那天聊过塞尔达的剧情'
    check('F3 负控制：无关问句仍返回空（不硬编）',
          ms3.recall('涡轮增压直喷发动机的压缩比', limit=3, reinforce=False) == [], None)

    ms4 = new_ms('F4')
    ms4.add_fragment('我最近在玩塞尔达这个游戏，剧情特别感人', who='user')
    ms4.digests['2026-12-20'] = '那天聊过塞尔达的剧情'
    hits4 = ms4.recall('你还记得塞尔达吗', limit=3, reinforce=False)
    check('F4 正常命中时不走兜底（首条仍是片段，不是摘要）',
          hits4 and not hits4[0].get('is_digest') and '塞尔达' in str(hits4[0].get('text')),
          [(h.get('kind'), h.get('is_digest')) for h in hits4])

    txt = ms.recall_text('你还记得我们之前聊过什么吗', limit=3)
    check('F5 recall_text 能把回溯兜底渲染成"印象"行',
          '零星的回忆' in txt and '的印象' in txt, txt[:60])


# ============================================================ G 接线
def t_wiring():
    print('\n[G] 接线（remember_key / recall_feedback / token）')
    src = _read(MS_PY)
    tree = ast.parse(src)
    add_fn = None
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == 'add_fragment':
            add_fn = n
            break
    called = set()
    if add_fn is not None:
        for n in ast.walk(add_fn):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
                called.add(n.func.attr)
    check('G1 add_fragment 里真的调 remember_key（AST）', 'remember_key' in called, sorted(called))

    now = time.time()
    ms = new_ms('G')
    ms.add_fragment('记住，我最喜欢草莓蛋糕', who='user', now=now)
    check('G2 重要的话自动升成关键记忆（user_told）',
          any(k.get('kind') == 'user_told' and '草莓' in str(k.get('text')) for k in ms.keys),
          [(k.get('kind'), str(k.get('text'))[:12]) for k in ms.keys])
    ms.add_fragment('今天天气不错，我们去公园散步了', who='user', now=now)
    ms.add_fragment('记住，我最喜欢草莓蛋糕', who='ralsei', now=now + 5)
    check('G3 负控制：普通句不产生关键记忆；自己说的"记住…"也不算',
          len([k for k in ms.keys if k.get('kind') == 'user_told']) == 1,
          [(k.get('kind'), str(k.get('text'))[:12]) for k in ms.keys])

    main_src = _read(MAIN_PY)
    mt = ast.parse(main_src)
    fb_calls = 0
    tok_reads = 0
    for n in ast.walk(mt):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) \
                and n.func.attr == 'recall_feedback':
            fb_calls += 1
        if isinstance(n, ast.Attribute) and n.attr == '_last_recall_token':
            tok_reads += 1
        if isinstance(n, ast.Constant) and n.value == '_last_recall_token':
            tok_reads += 1
    check('G4 main.py 里真的调 recall_feedback（AST）', fb_calls >= 1, fb_calls)
    check('G5 main.py 里读 recall_text 记下的 token（AST）', tok_reads >= 1, tok_reads)

    ms2 = new_ms('G2')
    ms2.add_fragment('我最近在玩塞尔达这个游戏，剧情特别感人', who='user', now=now)
    txt = ms2.recall_text('塞尔达', limit=3)
    tok = getattr(ms2, '_last_recall_token', None)
    r = ms2.recall_feedback(tok, success=True, used=1) if tok is not None else {}
    check('G6 recall_text 记下 token，recall_feedback 能回填成功',
          bool(txt) and tok is not None and r.get('ok') is True
          and int(ms2.recall_stats.get('used') or 0) >= 1,
          (tok, r.get('ok'), ms2.recall_stats.get('used')))


# ============================================================ H 自检
def t_selfcheck():
    print('\n[H] 自检')
    raw = open(MS_PY, 'rb').read()
    check('H1 memory_system.py 无 BOM', not raw.startswith(b'\xef\xbb\xbf'), None)
    names = [n for _ok, n, _d in RESULTS]
    check('H2 判据名无重复', len(names) == len(set(names)), len(names))
    check('H3 判据条数固定（不随环境变）', len(RESULTS) == 36, len(RESULTS))
    _src = _read(__file__)
    _bad = [x + y for x in ('E', 'D') for y in (':/', ':\\')]
    check('H4 零外部盘（不依赖 E/D 盘绝对路径）',
          not any(b in _src for b in _bad), None)


def main():
    t_const()
    t_initial_tier()
    t_decay()
    t_promote()
    t_forget()
    t_recollect()
    t_wiring()
    t_selfcheck()
    total = len(RESULTS)
    passed = sum(1 for ok, _n, _d in RESULTS if ok)
    print('-' * 68)
    print('第227轮四类记忆与回溯兜底：%d/%d PASS, %d FAIL' % (passed, total, total - passed))
    return 0 if passed == total else 1


if __name__ == '__main__':
    try:
        sys.exit(main())
    finally:
        shutil.rmtree(_VAULT, ignore_errors=True)
