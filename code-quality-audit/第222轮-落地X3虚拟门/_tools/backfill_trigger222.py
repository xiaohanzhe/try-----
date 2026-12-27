# -*- coding: utf-8 -*-
"""第222轮 · X3-A 数据步：把原作事件的 `trigger` 回填进 `_routes.json` 的 OneShot 路由。

为什么要这一步（第221轮诊断 §4 R3-a4）
--------------------------------------
OneShot 的出口在原作是 RPG Maker 事件格，分"玩家可触发"（trigger 0 动作键 / 1 踩格 /
2 事件碰触）与"进房自动"（trigger 3 Autorun）。产品侧要按这个分流（前者建虚拟门、
后者到达纯自动房时续走），而运行时路由 `_original` **只有**
`event / event_xy / graphic / n_events`，**没有 trigger**。第105轮的原作事实
`code-quality-audit/第105轮-OneShot房间连接/_evidence/oneshot_transfers.json`
里每条边都有 `events[].trigger` —— 本脚本只做**回填一个字段**，不动条数/priority/
when_door/to/任何既有字段。

口径
----
· 只处理 `when_scene` 以 `oneshot` 开头且 `_original.kind == 'oneshot_transfer'` 的规则（420 条）；
· 每条 `(when_scene, to)` 在证据里找唯一一条边；该边全部事件的 `trigger` 必须**唯一且为 int**
  （实测 420/420 唯一：0×82 / 1×321 / 2×1 / 3×16）；不唯一/缺失 ⇒ 报错退出（不猜）；
· 写回格式保持原样：`json.dumps(..., ensure_ascii=False, indent=2)` + `\r\n`、无尾换行；
  本脚本先断言"原文件 = 反序列化再序列化的逐字节结果"，写后断言"把 trigger 键删掉后
  **逐字节**等于原文件"（证明只加了这一个字段）；
· `--check` 只核对盘上现状与证据一致（不写盘），供 check221 复用。

用法::

    python backfill_trigger222.py          # 回填 + 写盘 + 自证
    python backfill_trigger222.py --check  # 只核对（写盘前后都可用）
"""
import hashlib
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
ROUTES = os.path.join(ROOT, 'ralsei_pet', 'assets', 'scenes', '_routes.json')
EVID = os.path.join(ROOT, 'code-quality-audit', '第105轮-OneShot房间连接', '_evidence',
                    'oneshot_transfers.json')
KIND = 'oneshot_transfer'


def jdump(d):
    return json.dumps(d, ensure_ascii=False, indent=2).replace('\n', '\r\n')


def load():
    raw = io.open(ROUTES, encoding='utf-8', newline='').read()
    d = json.loads(raw)
    ev = json.load(io.open(EVID, encoding='utf-8', newline=''))
    pair = {}
    for e in ev.get('edges') or []:
        pair[(e.get('src_scene'), e.get('dst_scene'))] = e
    return raw, d, pair


def evidence_trigger(pair, sid, to):
    """证据里这条边的唯一 trigger（int）；不唯一 / 缺 ⇒ None。"""
    e = pair.get((sid, to))
    if not isinstance(e, dict):
        return None
    ts = set()
    for x in e.get('events') or []:
        t = x.get('trigger')
        if not isinstance(t, int) or isinstance(t, bool):
            return None
        ts.add(t)
    return ts.pop() if len(ts) == 1 else None


def oneshot_routes(d):
    return [r for r in (d.get('routes') or [])
            if isinstance(r, dict)
            and str(r.get('when_scene') or '').startswith('oneshot')
            and isinstance(r.get('_original'), dict)
            and r['_original'].get('kind') == KIND]


def strip_trigger(d):
    """深拷贝并删掉所有 oneshot 规则的 `_original.trigger`（用于逐字节自证）。"""
    out = json.loads(json.dumps(d, ensure_ascii=False))
    for r in oneshot_routes(out):
        r['_original'].pop('trigger', None)
    return out


def check(d, pair):
    """返回 (ok, 说明, 分布)。核对：420 条都有 trigger 且 == 证据。"""
    rs = oneshot_routes(d)
    bad = []
    dist = {}
    for r in rs:
        o = r['_original']
        want = evidence_trigger(pair, r.get('when_scene'), r.get('to'))
        got = o.get('trigger')
        if want is None or got != want or isinstance(got, bool):
            bad.append('%s:%s got=%r want=%r' % (r.get('when_scene'), r.get('when_door'), got, want))
        dist[got] = dist.get(got, 0) + 1
    ok = (len(rs) == 420 and not bad)
    return ok, {'n': len(rs), 'bad': bad[:5], 'n_bad': len(bad), 'dist': dist}


def main():
    raw, d, pair = load()
    ok, info = check(d, pair)
    if '--check' in sys.argv:
        print('check: ok=%s %r' % (ok, info))
        print('sha256(_routes.json)=%s' % hashlib.sha256(raw.encode('utf-8')).hexdigest())
        sys.exit(0 if ok else 1)

    if jdump(json.loads(raw)) != raw:
        raise SystemExit('原文件不是 json.dumps(indent=2, CRLF) 的逐字节结果 —— 拒绝写（格式会变）')

    before_wo = jdump(strip_trigger(d))
    if before_wo != raw:
        raise SystemExit('原文件里已有非预期字段/顺序差异 —— 拒绝写（不是干净的原始态）')

    rs = oneshot_routes(d)
    for r in rs:
        o = r['_original']
        want = evidence_trigger(pair, r.get('when_scene'), r.get('to'))
        if want is None:
            raise SystemExit('证据里 trigger 不唯一/缺失：%s -> %s' % (r.get('when_scene'), r.get('to')))
        o['trigger'] = want

    text = jdump(d)
    # 自证：删掉 trigger 后必须逐字节还原原文件
    d2 = json.loads(text)
    if jdump(strip_trigger(d2)) != raw:
        raise SystemExit('自证失败：加 trigger 后删掉它不能逐字节还原原文件')

    io.open(ROUTES, 'w', encoding='utf-8', newline='').write(text)
    raw2 = io.open(ROUTES, encoding='utf-8', newline='').read()
    ok2, info2 = check(json.loads(raw2), pair)
    print('written: len %d -> %d (+%d bytes) ok=%s %r' % (
        len(raw), len(raw2), len(raw2) - len(raw), ok2, info2))
    print('sha256: before=%s after=%s' % (
        hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16],
        hashlib.sha256(raw2.encode('utf-8')).hexdigest()[:16]))


if __name__ == '__main__':
    main()
