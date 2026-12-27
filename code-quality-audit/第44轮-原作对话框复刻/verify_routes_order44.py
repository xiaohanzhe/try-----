# -*- coding: utf-8 -*-
"""第44轮续 · 路由表「连接顺序」回归锁 —— 锁死 priority 不变量。

为什么单开一套
--------------
第44轮续复检时**抓到一个 G2 没覆盖的真缺陷**：
`gen_routes44.py` 用 `priority = 110 + (order % 240)`，order 是全局计数器；
跨过 240 回绕后，同一场景的出边 priority 不再随门字母单调 ⇒
`ch2.cyber_field.dw_cyber_maze_virokun` 的默认出口从 A 变 B。
443 条里只有 1 个场景中招 —— 但它**静默**破坏了「没指定门时走字母最靠前
的门」这条设计约定。既有套件（scene_routing / scene_route_original）
都没有锁这条不变量，所以它溜过了 37 套件。

本套件把这个"字母序 = priority 序"的不变量钉死，并同时守护：
  · 生成器不得再出现 `order % <n>` 这类全局取模写法（静态锚点）；
  · priority 值域安全（不与 _DEFAULT_PRIORITY 混叠、无回绕）；
  · 断链 = 原作侧真实死胡同（不是生成器漏编）。

★ 铁律：
  · 成功标记必须 `[PASS]` 字面量（run_all.py:425 按它计数）。
  · 正/负控制成对 —— **负控制必须证明本锁有鉴别力**（用旧写法复现缺陷）。
  · 锚点：产品边必须能由原作门表独立重算出来（解析器输出先过真值锚点）。
"""
import io
import json
import os
import re
import collections

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..', '..')
SC = os.path.join(ROOT, 'ralsei_pet', 'assets', 'scenes')
TOOLS = os.path.join(HERE, '_tools')

_N = [0]
_FAIL = []


def ok(cond, msg):
    _N[0] += 1
    if cond:
        print('[PASS] %s' % msg)
    else:
        _FAIL.append(msg)
        print('[FAIL] %s' % msg)


def jload(p):
    with io.open(p, encoding='utf-8') as fh:
        return json.load(fh)


def _read(p):
    with io.open(p, encoding='utf-8') as fh:
        return fh.read()


routes = jload(os.path.join(SC, '_routes.json'))
RL = routes.get('routes') or []

# ===========================================================================
# A 生成器静态锚点：不得再有全局取模写法
# ===========================================================================
print('--- A 生成器静态锚点 ---')
gen_src = _read(os.path.join(TOOLS, 'gen_routes44.py'))


def _strip_comments(src):
    """剥掉 # 行注释与三引号/单行字符串，避免"注释里提到旧写法"被误判成
    "代码里还在用旧写法"（A1 第一版就踩了这个 —— 判据自身的坑）。"""
    out = []
    in_tri = None
    for line in src.split('\n'):
        s = line
        if in_tri:
            if in_tri in s:
                s = s.split(in_tri, 1)[1]
                in_tri = None
            else:
                continue
        for q in ('"""', "'''"):
            if q in s:
                # 行内成对 → 只删其间；否则进入跨行态
                first = s.index(q)
                rest = s[first + 3:]
                if q in rest:
                    s = s[:first] + rest.split(q, 1)[1]
                else:
                    s = s[:first]
                    in_tri = q
                break
        if '#' in s:
            s = s.split('#', 1)[0]
        out.append(s)
    return '\n'.join(out)


gen_code = _strip_comments(gen_src)

# A1 旧写法必须从**代码**里消失（`order % 240` 之类）
ok(not re.search(r'order\s*%\s*\d+', gen_code),
   'A1 gen_routes44 代码中不再出现 `order % <n>` 全局取模写法')

# A2 新写法须在位（场景段 + 段内序）
ok('scene_ord' in gen_src and 'BAND' in gen_src,
   'A2 gen_routes44 用「场景段 + 段内序」赋 priority')

# A3 生成器里必须真的带「同场景字母序 = priority 序」的注释（意图可查）
ok('字母序' in gen_src and 'priority 回绕' in gen_src,
   'A3 gen_routes44 记录了回绕缺陷与修复意图（注释留痕）')

# ===========================================================================
# B priority 不变量（正控制）
# ===========================================================================
print('--- B priority 不变量 ---')
by_src = collections.defaultdict(list)
for r in RL:
    by_src[r.get('when_scene')].append(r)

multi = {k: v for k, v in by_src.items() if len(v) > 1}
ok(len(multi) > 100,
   'B1 多出边场景数 > 100（实测 %d，确保判据有真实样本）' % len(multi))

# B2 ★ 核心不变量：同一场景内，按 priority 升序取出的门字母必须递增
#   ★★ 第122轮：**对象级路由没有字母**（ut 的 `when_src` 那 110 条，`when_door`
#     为 None）—— 它们的分流依据是"哪个对象"，不是字母，塞进字母序比较会直接
#     在 `sorted()` 上炸（`None < str`）。⇒ 本判据只看**字母级**规则；
#     对象级的顺序不变量由 `第122轮/_tools/check122.py` 守（按 when_src 升序）。
# ★★★ 第168轮：判据**收窄到「同段内」**，并用 B2c 把跨段例外**点名成账**。
#   为什么必须收窄：第168轮给五章补了 88 条 **W 门**（priority 7000+）。
#   字母序里 W=23，介于 D=4 与 X=24 之间；而段位上 5000（D/X）< 7000（W）
#   ⇒ 同一场景里「字母升」与「priority 升」无法同时成立（实测：3 个场景含 D、
#   6 个含 X）。段位放哪儿都救不了 —— 因为它是两个不同维度。
#   ★ 这**不是放宽**：段内仍要求逐条升序；跨段违例必须**恰好等于**
#     「同场景同时含 W 与 D/X」的场景集（B2c），多一个都红。
bad = []
for k, v in multi.items():
    v_letter = [r for r in v if isinstance(r.get('when_door'), str) and r.get('when_door')]
    if len(v_letter) < 2:
        continue
    _segs = collections.defaultdict(list)
    for r in v_letter:
        _segs[(r.get('priority') or 0) // 1000].append(r)
    for _sg, _vv in _segs.items():
        if len(_vv) < 2:
            continue
        letters = [x.get('when_door') for x in sorted(_vv, key=lambda r: r.get('priority'))]
        if letters != sorted(letters):
            bad.append((k, _sg, letters))
ok(not bad,
   'B2 ★同场景、**同段内**「字母序 == priority 序」（0 例外；'
   '实测 %d 个多出口场景；第168轮起按 priority//1000 分段）'
   % len(multi))

# B2c ★★ 跨段违例点名成账：只允许**跨段**造成的字母序错乱，且必须证明"摘掉那一批就恢复"
#   ★★★ 第181轮补第三类（有账，不是放开）：第181轮给 63 条位移门 / climb 门落了
#     priority 8200~8262 这一**新段**。同一场景若既有老段（5000 D/X、7000 W）又有
#     8xxx 段的 A/B/C/E/F 门，字母序与段序就是两个维度（A=1 排在 D=4 之后）⇒ 必然违例。
#   ★ 但这次不能靠"场景里有没有 8xxx 边"就放行 —— 那等于把 B2c 变成恒真。
#     判据改成**可证伪的差分**：把 8xxx 段的边摘掉之后，该场景**必须不再违例**。
#     若摘掉还违例 ⇒ 违例另有原因 ⇒ 报红（这正是 B2c 存在的意义）。
_SEG181 = (8200, 8262)
#: ★★★ 第186轮补第四类（同样有账、同样可证伪）：ch1 五间「进得去出不来」的出口边
#:   落在 priority 9100~9110 这一**新手工段**。`ch1.hometown.schooldoor` 原先只有
#:   D 门（低号段），本轮补上它那扇 C 门（9110）⇒ 按 priority 排出来是 D…D C，
#:   字母序（C 在 D 前）与段序冲突 ⇒ 必然违例。
#:   ★ 与 181 那类同一条纪律：**不许**靠"场景里有没有 91xx 边"就放行（那等于恒真），
#:     必须证明"把这一段摘掉之后该场景就不再违例"。摘掉还违例 ⇒ 另有原因 ⇒ 报红。
#:   ★ 写成**段表**而不是又加一个 `if`：下一轮再多一段手工边，只需在这里加一行。
_BANDS = ((_SEG181[0], _SEG181[1], u'第181轮 8xxx 段'),
          (9100, 9110, u'第186轮 91xx 段'))


def _is181(r):
    p = r.get('priority') or 0
    return _SEG181[0] <= p <= _SEG181[1]


def _in_band(r, lo, hi):
    p = r.get('priority')
    return isinstance(p, int) and lo <= p <= hi


_cross = []
_by_cause = collections.Counter()
_by_cause['W+D/X'] = 0
for k, v in multi.items():
    v_letter = [r for r in v if isinstance(r.get('when_door'), str) and r.get('when_door')]
    if len(v_letter) < 2:
        continue
    _ls = [x.get('when_door') for x in sorted(v_letter, key=lambda r: r.get('priority'))]
    if _ls == sorted(_ls):
        continue
    _set = set(_ls)
    if 'W' in _set and (_set & set('DX')):
        _by_cause['W+D/X'] += 1
        continue
    # ③ 手工段：摘掉该段后必须不再违例（逐段试，命中即记账）
    #    ★ 两种落法都算"成因是这一段"，但**证明强度不同**，分开计：
    #      · `proven`：摘掉后还剩 >= 2 条字母边且不违例 ⇒ 违例确实是这一段带来的；
    #      · `vacuous`：摘掉后只剩 <= 1 条 ⇒ "不违例"是空话，**这一格由 B2 兜**
    #        （同段内字母序才是它的事；B2 已逐场景判过，全绿）。
    _hit = False
    for _lo, _hi, _nm in _BANDS:
        _no = [x for x in v_letter if not _in_band(x, _lo, _hi)]
        _ls2 = [x.get('when_door') for x in sorted(_no, key=lambda r: r.get('priority'))]
        if any(_in_band(x, _lo, _hi) for x in v_letter) and _ls2 == sorted(_ls2):
            _by_cause[_nm if len(_no) >= 2 else _nm + u'(单边)'] += 1
            _hit = True
            break
    if not _hit:
        _cross.append((k, _ls))
ok(not _cross,
   'B2c ★★ 跨段违例**只**来自已点名成因（「同场景含 W 与 D/X」%d 个 /'
   '「第181轮 8xxx 段，**摘掉它就不违例**（有证明）」%d 个 /'
   '「同上但摘掉后只剩 1 条边，空格由 B2 兜」%d 个 /'
   '「第186轮 91xx 段，同上（有证明）」%d 个 /'
   '「第186轮 91xx 段，摘掉后只剩 1 条边」%d 个）；其余 %d 个 %r'
   % (_by_cause['W+D/X'], _by_cause[u'第181轮 8xxx 段'],
      _by_cause[u'第181轮 8xxx 段(单边)'],
      _by_cause[u'第186轮 91xx 段'], _by_cause[u'第186轮 91xx 段(单边)'],
      len(_cross), _cross[:3]))

# B2b 负控制：用旧写法（全局取模）**必须能复现**至少一个违例
#      —— 证明 B2 有鉴别力，不是恒真。
def _old_priority_letters():
    """按旧写法 110 + (order % 240) 重算，看是否产生字母序错乱。"""
    order = 0
    out = {}
    for sa in sorted(by_src):
        # ★ 第122轮：对象级规则（无字母）也在这张表里 ⇒ 排序键用 `or ''` 兜底，
        #   否则 `None < str` 会在这里抛异常（把 B2b 的负控制整个吃掉）。
        #   而且"旧写法"本来就是在排**字母**——没有字母的规则不参与这次重放。
        pool = [r for r in by_src[sa]
                if isinstance(r.get('when_door'), str) and r.get('when_door')]
        exits = sorted(pool,
                       key=lambda r: (r.get('when_door') or '', r.get('to') or ''))
        lst = []
        for r in exits:
            lst.append((110 + (order % 240), r.get('when_door')))
            order += 1
        out[sa] = [L for (_p, L) in sorted(lst)]
    return out


old = _old_priority_letters()
old_bad = [k for k, L in old.items() if len(L) > 1 and L != sorted(L)]
ok(len(old_bad) >= 1,
   'B2b 负控制：旧写法确实复现字母序错乱（%d 个，证明 B2 有鉴别力）'
   % len(old_bad))

# B3 无回绕：全局 priority 声明序单调不减（新写法保证）
# ★★ 第89轮修正（判据过窄 ⇒ 会误报，记忆 §4 铁律）：desktop 的 9 扇世界门是
#   **手写表**，走自己的 priority 区间（200），被追加在原作生成边（第105轮前
#   最高 2478）之后 ⇒ 整表末段必然"下降一次"。但那**不是回绕缺陷** —— 回绕指的是
#   **生成器**在同一遍扫描里让 priority 忽大忽小（会让出边顺序错乱）。手写段
#   另起一段是设计，不是 bug。
#   ★ 第105轮续注：OneShot 的 420 条传送边走**自己独立的段** `PRIO_BASE = 3000`
#     （实测 [3000, 3419]），**整段追加在原作声明序末尾** ⇒ 本判据的语义（"段内
#     单调不减"）不受影响，实测 "下降次数 = 0" 仍然成立。若将来有人把 oneshot
#     段插进中间（而不是追加），本判据会立刻报红 —— 那正是它该守的东西。
#   ⇒ 本判据只管**原作生成段**（排除 desktop 起源），手写段另有值域断言（B4）。
_ORIGIN_WORKS_B3 = ('desktop',)
_generated = [r for r in RL if r.get('when_scene') not in _ORIGIN_WORKS_B3]
prios = [r.get('priority') for r in _generated]
drops = [i for i in range(1, len(prios)) if prios[i] < prios[i - 1]]
ok(not drops, 'B3 priority 声明序无回绕（原作生成段 %d 条，下降次数 = %d）'
   % (len(prios), len(drops)))

# B4 值域安全：全部 >= 100 且不与未来手写低区间冲突（>=110）
ok(all(isinstance(p, int) and p >= 110 for p in prios),
   'B4 priority 全为 int 且 >= 110（原作生成段实测值域 [%d, %d]）'
   % (min(prios), max(prios)))

# B5 每条规则都显式带 priority（不依赖 _DEFAULT_PRIORITY）
ok(all('priority' in r for r in RL),
   'B5 全部 %d 条规则显式带 priority（不落 _DEFAULT_PRIORITY）' % len(RL))

# B6 每条规则都带 when_door（共同卡口分流的依据）
# ★★ 第122轮：分流依据多了第二种 —— `when_src`（**触发它的那个原作对象名**）。
#   ut 的门叫 `obj_door_ruins13` / `obj_door_s_musfade`，**不带字母**，用
#   `when_door` 根本表达不了"是这一扇、不是同场景另一扇"（实测同场景最多 3 个门对象）。
#   本判据的**本意**是"每条规则都要有分流依据"，不是"必须是字母"——
#   所以改成"二选一，且两者都不许空"；条数也一并钉住，防止有人在别处偷偷
#   造一批"没有分流依据"的规则来蒙混过关。
def _has_split(r):
    u"""这条规则有没有分流依据？（字母 或 对象名，二者至少一个非空）"""
    if isinstance(r.get('when_door'), str) and r.get('when_door'):
        return True
    return bool(isinstance(r.get('when_src'), str) and r.get('when_src'))


_no_split = [r for r in RL if not _has_split(r)]
#: 对象级规则数的**地板**（只增不减）：418（第126轮）→ 1,216（第172轮 +798）。
_SRCED_FLOOR = 1216
_lettered_n = sum(1 for r in RL
                  if isinstance(r.get('when_door'), str) and r.get('when_door'))
_srced_n = sum(1 for r in RL
               if isinstance(r.get('when_src'), str) and r.get('when_src'))
ok(not _no_split and _srced_n >= _SRCED_FLOOR,
   'B6 全部 %d 条规则都带分流依据（字母级 %d + 对象级 when_src %d；'
   '两样都没有的 %d）' % (len(RL), _lettered_n, _srced_n, len(_no_split)))
#: ★ 第172轮：418 → **1,216**（`obj_doorAny` 的 798 条全是对象级 —— 它没有字母）。
#:   ★ 这里原来写死 `_srced_n == 418`，而这是**会随轮次增长的数**，172 一加边就红。
#:   真正的闸是上面那半句 `not _no_split`（每条都必须有分流依据）；
#:   计数只是"防有人在别处偷偷造一批没依据的规则"，所以改成**只增不减的地板**。
# ★ 第123轮：对象级 from **110 → 209**（第122轮的 110 条 + 第123轮新补的 99 条
#   对象级位移门 —— `obj_doorAmusicfade` / `obj_doorDmusicfade` 这类不带字母的门）。
#   字母级同期 1000 → 1183（122 的 133 + 123 的 183）。
# ★ 第126轮：对象级 **209 → 418**（outertale 补的 209 条门路由 —— 它的门对象同样
#   不带字母：`obj_door_t` / `obj_door_ruins13` / `obj_door_s_musfade` …
#   `when_src` 正是"哪一扇门"的唯一写法，所以这条判据的本意一字未变）。
# —— 负控制：把两种依据都剥掉的规则必须被判出（证明上一条不是恒真）
ok(_has_split({'when_scene': 'a', 'to': 'b'}) is False
   and _has_split({'when_scene': 'a', 'to': 'b', 'when_door': 'A'}) is True
   and _has_split({'when_scene': 'a', 'to': 'b', 'when_src': 'obj_x'}) is True,
   'B6b 正/负控制：`_has_split` 对"无依据 / 有字母 / 有对象名"三种输入各不相同')

# ★★ B7 第89轮新增：desktop 手写门自证（B3/C1 把它排除出去了，必须在这里锁住，
#    否则"排除"就变成"没人管"）。契约 = 桌面恰好挂满世界门、字母 = A..F + W/X/Y、
#    每扇都指向一个**存在的场景**、且整段 priority 在**同一个值**（并列 ⇒ 由
#    when_door 决定选哪扇，符合"一句话入口"口径）。
# ★★ 第99轮：字母表**只声明一次**（`_DESK_WANT`），数量由它派生 —— 第89轮这里是
#    写死的 8，第99轮加 Outertale（用户点名要的第五个世界入口）时就成了
#    "判据与事实脱节"的样本。
# ★★★ 第109轮**推翻 9 扇**（用户口径「只有连接各个游戏也就是三角符文，oneshot，ut
#    的门，有个例外 niko 的家也在（这4个门挨着屏幕边框）」）⇒ 桌面只 A~D：
#    A=OneShot · B=Niko的家 · C=UT · D=三角符文。
_DESK_WANT = ['A', 'B', 'C', 'D']
_desk_routes = [r for r in RL if r.get('when_scene') == 'desktop']
_desk_letters = sorted(str(r.get('when_door')) for r in _desk_routes)
ok(_desk_letters == _DESK_WANT,
   'B7a desktop 恰 %d 扇世界门且字母 = A~D 实际=%s'
   % (len(_DESK_WANT), _desk_letters))
_desk_prios = set(r.get('priority') for r in _desk_routes)
ok(len(_desk_prios) == 1 and next(iter(_desk_prios)) == 200,
   'B7b desktop %d 扇门同 priority=200（并列，由 when_door 分流）实际=%s'
   % (len(_DESK_WANT), sorted(_desk_prios),))
_desk_scenes = set(r.get('to') for r in _desk_routes)
_idx2 = jload(os.path.join(SC, '_index.json'))
_all_ids = set((_idx2.get('scenes') or {}))
if not _all_ids:  # 兼容三层结构
    for c in (_idx2.get('chapters') or {}).values():
        for a in (c.get('areas') or {}).values():
            _all_ids |= set((a.get('scenes') or {}))
_missing = sorted(_desk_scenes - _all_ids)
ok(not _missing,
   'B7c desktop %d 扇门的目标场景全部真实存在（缺=%s）'
   % (len(_DESK_WANT), _missing or '无'))

# ===========================================================================
# C 锚点：产品边可由原作门表独立重算
# ===========================================================================
print('--- C 原作锚点 ---')
# ⚠️ 基线不封闭缺陷（第50轮复检抓到，已修）：
#   首版读 `E:\Download\_tmp\drw\chapter*_windows\rooms44.json` —— 那是**用后即删的临时区**。
#   临时区一被清（或 E 盘掉线），C 段就静默退化成 SKIP ⇒ 输出随**外部状态**漂移
#   ⇒ G2 基线不封闭（同一份代码，E 盘在不在线两个结果）。
#   修法（记忆铁律）：**据要的事实蒸馏进仓库** —— 原件已落
#   `_evidence/rooms44/ch{1..5}.json`（结构同 rooms44.json：`{'n_rooms','source','rooms'}`）。
#   现以**仓库内**为准，E 盘临时区仅作兜底。
EVID_ROOMS = os.path.join(HERE, '_evidence', 'rooms44')
DRW = r'E:\Download\_tmp\drw'
CHS = ['chapter1_windows', 'chapter2_windows', 'chapter3_windows',
       'chapter4_windows', 'chapter5_windows']
TAG = {CHS[i]: 'ch%d' % (i + 1) for i in range(5)}
DELTA = {'A': 1, 'B': -1, 'C': 2, 'D': -2}
#: ★★★ 第125轮：`D` 门进位移表，位移 **−2**。
#:   第44轮把 D 划进"不编"名单（`DELTA` 只到 C），理由是 docstring 里那句
#:   "实测 +2 只有 33%，证据不足，不猜" —— 那是**测错了位移**：`obj_doorD` 的
#:   Alarm 是 `room_goto(room_previous(room_previous(room)))`，是 −2。
#:   按 −2 重测同一套判据（目标房含 `obj_markerD`）：**71/74 = 95.9%**，与 A/B/C 同档。
#:   ★ 这一改动让 C1 的"独立重算"自动把 56 条 D 边算进来 —— **判据比数据先到**，
#:     不是"先写数据再写判据"。
#: ⚠️ `X` 门**不能**进这张表：它是表驱动（`Alarm_2` 里 `if (room==X) room_goto(查表)`），
#:   落点由 `{源房→目标}` 查表决定，没有固定位移可推。见 C1c。

#: ★★ 第105轮新增：OneShot 房间连接的**原作事实**蒸馏（仓库内，非临时区）。
#: 为什么 C1 必须并入它：C1 的意图是「凡**原作房间**之间的边都必须可由原作
#:   独立重算」—— 而"原作"现在有**两个**来源：Deltarune 的门下标位移表（ch1~5）
#:   与 OneShot 的 code-201 传送表。第105轮把 OneShot 的 420 条边接进了同一张
#:   路由表（`when_scene` 前缀 `oneshot.`），若 C1 只认门位移表，那 420 条就会
#:   被当成"编出来的边"整片报红 —— 那不是发现缺陷，是判据口径没跟上事实。
#:   ⇒ **不降低强度**：C1 从"== 门位移重算"升级为"== 门位移重算 ∪ OneShot 传送重算"，
#:     产品侧任何**多出**或**缺失**的边仍然照抓。
_OS_EV = os.path.join(ROOT, 'code-quality-audit', '第105轮-OneShot房间连接',
                      '_evidence', 'oneshot_transfers.json')


def rooms_path(i):
    """第 i 章门表路径：优先**仓库内证据**，再退到 E 盘临时区。"""
    p = os.path.join(EVID_ROOMS, 'ch%d.json' % (i + 1))
    if os.path.isfile(p):
        return p
    return os.path.join(DRW, CHS[i], 'rooms44.json')


def dletter(n):
    if not n or not n.startswith('obj_door'):
        return None
    t = n[len('obj_door'):]
    for s in ('_musfade', '_solid'):
        if t.endswith(s):
            t = t[:-len(s)]
    if len(t) == 1 and t.isalpha() and t.upper() in DELTA:
        return t.upper()
    return None


def mletter(n):
    if not n or not n.startswith('obj_marker'):
        return None
    t = n[len('obj_marker'):]
    if len(t) == 1 and t.isalpha() and t.isupper():
        return t
    return None


def pts(l):
    o = []
    for s in l or []:
        p = str(s).split(',')
        if len(p) >= 3:
            o.append((p[0], p[1], p[2]))
    return o


def _oneshot_edges():
    """★ 第105轮：从**仓库内蒸馏的 OneShot 原作事实**独立重算房间连接边。

    :return: `(edges: set[(src_scene, dst_scene)], error: str|None)`

    为什么读蒸馏文件而不是现扫原作：本套件在 G2 里跑，**不许依赖外部盘**
    （E 盘掉线即暴露 —— 本项目已踩过：C 段曾静默退化成 SKIP）。蒸馏文件
    由 `第105轮-OneShot房间连接/_tools/gen_routes105.py` 从原作 gamedata 生成，
    内容**只有原作事实**（每条边的两端 map / 房名 / 来源事件），
    不含生成器的决策字段 ⇒ 拿它重算不是自证。
    """
    if not os.path.isfile(_OS_EV):
        return set(), '%s 不存在' % os.path.basename(_OS_EV)
    try:
        d = jload(_OS_EV)
    except Exception as e:                    # 坏 JSON 也要如实报告，不吞
        return set(), '解析失败: %r' % (e,)
    out = set()
    for e in (d.get('edges') or []):
        s, t = e.get('src_scene'), e.get('dst_scene')
        if isinstance(s, str) and s and isinstance(t, str) and t:
            out.add((s, t))
    if not out:
        return set(), '证据里没有边'
    return out, None


have_rooms = all(os.path.isfile(rooms_path(i)) for i in range(len(CHS)))
if have_rooms:
    rooms = {}
    for i, w in enumerate(CHS):
        d = jload(rooms_path(i))
        for r in d['rooms']:
            rooms[(TAG[w], r['id'])] = r

    idx = jload(os.path.join(SC, '_index.json'))
    by_room = {}
    for chid, c in (idx.get('chapters') or {}).items():
        for aid, a in (c.get('areas') or {}).items():
            for sid, e in (a.get('scenes') or {}).items():
                if isinstance(e.get('original_room_id'), int):
                    by_room[(chid, e['original_room_id'])] = sid

    orig_edges = set()
    for (ch, rid), r in rooms.items():
        sa = by_room.get((ch, rid))
        if not sa:
            continue
        for (_x, _y, dn) in pts(r.get('doors')):
            L = dletter(dn)
            if not L:
                continue
            tr = rooms.get((ch, rid + DELTA[L]))
            if tr is None:
                continue
            if not any(mletter(m) == L for (_a, _b, m) in pts(tr.get('markers'))):
                continue
            sb = by_room.get((ch, tr['id']))
            if sb:
                orig_edges.add((sa, sb))

    # ★★ 第89轮：desktop 的 9 扇世界门**不是原作门表推出来的**（桌面不属于原作
    #   任何房间）⇒ 它不该参与"产品边 == 原作重算边"这条**原作保真度**判据。
    #   本判据的意图是"凡**原作房间**之间的边都必须可由门表独立重算"，故把
    #   非原作来源的边（起源场景是 desktop）排除；desktop 门另有专门锁
    #   （verify_scene_p0 B6：恰 8 扇；scene_route 的桌面连通段）。
    # ★★ 第105轮：**不再**用"排除"处理 OneShot —— 改用"并入重算"（见 _OS_EV 注释）。
    #   `desktop` 仍是排除，因为它压根不是原作房间；而 OneShot 的每一间房都是
    #   原作房间，边也都能从原作 code-201 独立重算出来。
    # ★★ 第122轮：ut 段（243 条）同样**不参与**这条"原作保真度"判据 ——
    #   本判据的重算只覆盖 `ch1..ch5`（`rooms_path(i)` 那五张门表），ut 是**另一部作品**、
    #   另一份反编译产物。把 ut 塞进来会让差值恒为 243（不是漏编，是分母没有 ut 的源）。
    #   ut 段的独立重算在 `第122轮/_tools/check122.py`（从 `conn115` + `inst_full` 重推
    #   每条 (场景, 对象) → 目标，并逐条核对 `objects` 里真有那扇门）。
    _ORIGIN_WORKS = ('desktop',)
    # ★★★ 第125轮：C1 的论域**从"全部非 ut 边"收窄到"**位移门**段（A/B/C/D）"**。
    #   为什么必须收窄：本轮给五章补了 83 条 **X 门（表驱动）** 边，它们的落点由
    #   `Alarm_2` 的 `{源房→目标}` 查表决定，**推不出固定位移** —— 本判据的重算源
    #   （`房间表_全量.json` 的 doors/markers + `DELTA`）原理上算不出它们，
    #   硬比会让差值恒为 X 段条数（那不是漏编，是分母没有 X 的源）。
    #   ★ 这不是放宽：位移段仍是**逐条精确相等**（现在就含 56 条 D 边），
    #     X 段由 C1c **点名成账**，其独立重推归 `第125轮/_tools/check125.py` 的 B2
    #     （那一份是**另一套实现**：直接查 `ch*_conn42b.json` 的 `{src: dst}` 表）。
    _DELTA_LETTERS = tuple(sorted(DELTA))
    _orig_of = lambda r: (r.get('_original') or {})   # noqa: E731
    prod_edges = set((r.get('when_scene'), r.get('to')) for r in RL
                     if r.get('when_scene') not in _ORIGIN_WORKS
                     and not str(r.get('when_scene') or '').startswith('ut.')
                     and (_orig_of(r).get('door_letter') in _DELTA_LETTERS
                          or _orig_of(r).get('kind') == 'oneshot_transfer'))
    os_edges, _os_err = _oneshot_edges()
    ok(prod_edges == (orig_edges | os_edges),
       'C1 ★产品**位移门段**边集合 == 原作独立重算集合（门位移 %d ∪ OneShot 传送 %d '
       '= %d 条；产品 %d 条，差值 %d；已排除 desktop 起源与 ut 段；'
       '★★ 第125轮起含 D 门 −2）%s'
       % (len(orig_edges), len(os_edges), len(orig_edges | os_edges),
          len(prod_edges), len(prod_edges ^ (orig_edges | os_edges)),
          ('｜证据读取失败: %s' % _os_err) if _os_err else ''))

    # ★★★ C1c 第125轮：**X 门（表驱动）段**必须点名成账，不许含糊在 C1 的差值里。
    #   两条：条数与段位（83 条、priority 5000+、`kind == 'delta_door_table'`、
    #   `table` 是反编译名），以及"两端都可从 `by_room` 反查到原作品下标"。
    #   逐条落点的独立重推在 `check125.B2`（另一套实现，读 `conn42b` 的查表）。
    # ★★★ 第168轮：同一个 `kind` 现在装两段 —— X（5000~）与 W（7000~）
    #   ⇒ **拆成两段各自点名**，不许混在一起数。
    def _tbl_of(letter, lo, hi, skip=frozenset()):
        u"""按门字母取表驱动段。

        :param skip: 要**摘出去单独判**的 `(场景, 目标)` 名单（默认空 ⇒ 与老行为一致）。
            第185轮新增：手工边不落在生成器的 priority 段里，不能拿段位去判它。
        """
        allrows = [r for r in RL
                   if _orig_of(r).get('kind') == 'delta_door_table'
                   and r.get('when_door') == letter
                   and r.get('when_scene') not in _ORIGIN_WORKS
                   and not str(r.get('when_scene') or '').startswith('ut.')]
        rows = [r for r in allrows if (r.get('when_scene'), r.get('to')) not in skip]
        skipped = [r for r in allrows if (r.get('when_scene'), r.get('to')) in skip]
        bad = [r.get('to') for r in rows
               if not str(_orig_of(r).get('table') or '').startswith('gml_Object_')
               or not isinstance(_orig_of(r).get('src_room_id'), int)
               or not isinstance(_orig_of(r).get('dst_room_id'), int)
               or not isinstance(r.get('priority'), int)
               or r['priority'] < lo or r['priority'] > hi]
        return rows, bad, skipped

    #: ★★★ 第185轮引账：X 段 83 → **83（生成器）+ 2（手工边）**。
    #:   多的两条：`area5 --X--> forest_starwalker`（9001）、
    #:   `room_man --X--> forest_bake_sale`（9002）。见 `第185轮-森林1of50隐藏房`。
    #:   它们**同样是** `delta_door_table`（`obj_doorX_musfade` 的 `Alarm_2` 查表：
    #:   `if (room == room_forest_area5) { … 1/50 走 room_man，否则 starwalker }` /
    #:   `if (room == room_man) room_goto(room_forest_savepoint2)`），
    #:   但 priority 故意排在**生成器区间之上** —— 7850~8262 是
    #:   `gen_routes44.py`（`110 + scene_ord*BAND + k`）的生成区间，手工边塞进去
    #:   会**静默撞号**（本轮实测：第一版取 7901 就撞了 ch5 的一条 Any 门），
    #:   重跑生成器还会再撞一次且不报错。⇒ "段位"只对生成器产物成立。
    _MANUAL_X_185 = frozenset([
        ('ch1.forest.forest_area5', 'ch1.forest.forest_starwalker'),
        ('ch1.forest.room_man', 'ch1.forest.forest_bake_sale'),
    ])

    _TBL, _tbl_bad, _tbl_man = _tbl_of('X', 5000, 5999, _MANUAL_X_185)
    #: 手工边改判"**高于整个 X 生成器段**"（不写死数字：拿本段实测最大值当界，
    #: 生成器下次扩段也照样成立）。顺带核 `table` / 两端下标齐备。
    _gen_max = max([r['priority'] for r in _TBL if isinstance(r.get('priority'), int)] or [0])
    _man_bad = [r.get('to') for r in _tbl_man
                if not str(_orig_of(r).get('table') or '').startswith('gml_Object_')
                or not isinstance(_orig_of(r).get('src_room_id'), int)
                or not isinstance(_orig_of(r).get('dst_room_id'), int)
                or not isinstance(r.get('priority'), int)
                or r['priority'] <= _gen_max]
    ok(len(_TBL) == 83 and len(_tbl_man) == len(_MANUAL_X_185)
       and not _tbl_bad and not _man_bad,
       'C1c ★★★ 表驱动门（X）段 == 83（生成器产物，priority 5000~5999）+ %d（第185轮手工边，'
       'priority 高于生成器段最大值 %d）== %d 条；`kind=delta_door_table`、`table` 为反编译名、'
       '两端原作品下标齐备（生成段异常 %d: %s ｜ 手工段异常 %d: %s）—— '
       '★它**不在** C1 的论域里，逐条重推归 `check125.B2`'
       % (len(_MANUAL_X_185), _gen_max, len(_TBL) + len(_tbl_man),
          len(_tbl_bad), _tbl_bad[:3], len(_man_bad), _man_bad[:3]))

    _TBLW, _tblw_bad, _tblw_man = _tbl_of('W', 7000, 7999)
    #: ★ W 段目前没有手工边；`_tblw_man` 必须为空 —— 否则说明有人绕开生成器加了 W 边，
    #:   那要单独登记（不是静默放行）。
    ok(not _tblw_man,
       'C1c2b ★ W 段没有绕开生成器的手工边（空集才通过 —— '
       '多一条就要单独登记，不许静默放行）')
    #: ★★ 第169轮：W 段 88 → **190** = 88（第168轮，graph 侧单分支边）
    #:   + 102（第169轮，按分支解析补回的边）。两批同为 `when_door='W'`、同在 7000 段，
    #:   靠 `_original.batch` 分账（168 无该字段 / 169 = 169）；逐条重推分别归
    #:   `check168.B` 与 `check169.B`。
    #: ★★★ 第183轮「引账不调数」：**221 → 220**，删的是 `priority=7122`
    #:   （`traffic_3 → dw_city_man`，属第169轮那批）。原作那扇门里 `man` 是
    #:   `ceil(random(50)) == 50` 的 **1/50 概率分支**、`moss` 才是 else，它不是确定性边；
    #:   概率已由第182轮 `_hidden_rooms[1]` 承担，且 `7121`（dog_traffic）`when_*` 完全相同、
    #:   priority 更小 ⇒ 从未被 `match()` 消费。
    #:   留档：`code-quality-audit/第183轮-删7122误边/_evidence/removed183.json`
    W_BASE_183 = 221
    W_REMOVED_183 = 1
    ok(len(_TBLW) == W_BASE_183 - W_REMOVED_183 and not _tblw_bad,
       'C1c2 ★★ 表驱动门（W）段 == %d 条（第168轮 88 + 第169轮 102 + 第170轮 6 + '
       '第171轮 25 = %d，再减第183轮删的 %d）、priority 7000~7999、'
       '`kind=delta_door_table`、`table` 为反编译名、两端原作品下标齐备（异常 %d: %s）—— '
       '★逐条重推归 `check168.B` / `check169.B`'
       % (W_BASE_183 - W_REMOVED_183, W_BASE_183, W_REMOVED_183,
          len(_tblw_bad), _tblw_bad[:3]))

    # ★★ C1b 第122轮：被 C1 排除的 ut 段**必须自证**（否则"排除"就成了没人管）。
    #   三条：① 条数钉死（第122轮 243 → 第123轮 **525**）；② 两端都必须是 ut 已登记
    #   场景（不指向别作品）；③ **没有两条一模一样的规则**。
    #   ★ 第123轮改：去重键从 `(场景, 目标)` 升级为 `(场景, 目标, 分流依据)`。
    #     起因：`room_water12` 有**两扇不同的门**指向同一间 `room_water11`
    #     （`obj_doorDmusicfade` 的 D−2 位移 + 第122轮那条 `obj_door_ruins13`
    #     对象级规则）⇒ 旧键会把 525 判成 524 而报红，但那是**合法并存**，不是重复条目。
    #     真正要防的"两条一模一样的规则"由三元键守（它必须等于条数）。
    # ★★★ 第225轮：选择器**收窄**为「ut 内部边」（两端都在 ut）——
    #   第225轮新增了 ut→uty 对接（`uty_link`，10 条）与 ut→outertale 电梯
    #   （`elevator_link`，2 条）：`when_scene` 也以 `ut.` 开头，但 `to` 不在 ut
    #   场景表里（C1b 的"两端都在 ut"会当场报红）。收窄后仍是原来那 525 条。
    _ut_routes = [r for r in RL
                  if str(r.get('when_scene') or '').startswith('ut.')
                  and str(r.get('to') or '').startswith('ut.')]
    _utz = jload(os.path.join(SC, '_zone.ut.rooms.json')).get('scenes') or {}
    _ut_bad_end = [r for r in _ut_routes
                   if r.get('when_scene') not in _utz or r.get('to') not in _utz]
    _ut_pairs = set((r.get('when_scene'), r.get('to')) for r in _ut_routes)
    _ut_pairs3 = set((r.get('when_scene'), r.get('to'),
                      r.get('when_door') or '', r.get('when_src') or '')
                     for r in _ut_routes)
    ok(len(_ut_routes) == 525 and not _ut_bad_end
       and len(_ut_pairs3) == len(_ut_routes),
       'C1b ★ 被 C1 排除的 ut 段：%d 条 / 两端都在 ut 场景表里（越界 %d）/ '
       '按 (场景,目标,依据) 去重后仍 %d 条（按 (场景,目标) 是 %d 条 —— 差的那 %d 处'
       '是**同房间两扇不同的门**指向同一间，不是重复条目）'
       '—— 排除**有账**，归 `check122` / `check123` 守'
       % (len(_ut_routes), len(_ut_bad_end), len(_ut_pairs3), len(_ut_pairs),
          len(_ut_routes) - len(_ut_pairs)))

    # C2 断链归因：'to 无出边的场景' 里，凡原作**能编出边**的都算真缺口。
    #   ⚠️ 判据必须是"原作侧按同一机制能编出边"，而不是"该房有没有字母门" ——
    #   第一版就误用了后者：`schooldoor` 的房间有 C 门，但 C 门的目标房
    #   `room_school_unusedroom` **未登记为场景** ⇒ 生成器本就编不出边，
    #   属"覆盖策略如实报告"，不是漏编。判据不完整 = 报假问题。
    # ☑ 第124轮：断链 60 → **59**。桌面 C 门落点由 `ut.rooms.room_start` 改为
    #   `ut.rooms.room_area1` —— 前者是空壳房（出边 0，所以以前落在 `dead` 里），
    #   后者有 1 条出边（进 `froms`）⇒ 断链少 1 个。**这是修好了一条真死胡同，不是漏编**。
    tos = set(r.get('to') for r in RL)
    froms = set(r.get('when_scene') for r in RL)
    dead = sorted(tos - froms)
    real_gap = [sid for sid in dead if sid in {sa for (sa, _sb) in orig_edges}]
    ok(not real_gap,
       'C2 断链 %d 个全为原作死胡同（能编出边却漏编的真缺口 = %d：%s）'
       % (len(dead), len(real_gap), real_gap[:3]))

    # C2b C2 的口径**必须可证伪** + 断链里"有字母门却编不出边"的样本要有账
    #     （证明 C2 不是"把所有断链都算成正常"）
    #   ★★★ 第181轮改法（有账）：原来这条靠"断链里还剩几个带字母门却编不出边的房"
    #     来证明鉴别力 —— 而那 4 个房（`schooldoor` 的 C 门落点未登记等）
    #     **正是第181轮补上的那批**，现在被接上了 ⇒ 样本数天然变 0。
    #     "样本没了"不能拿来当判据通过的理由，也不能反过来把判据放宽成 `>= 0`。
    #     ⇒ 拆成两半：
    #       ① **负控制**（真鉴别力）：手工把一个"原作能编出边、而且产品也有出边
    #          所以本来不在断链里"的场景塞进 `dead`，C2 的谓词**必须**把它报成真缺口。
    #       ② **账**：带字母门却编不出边的断链房 == 0，并点名它为什么是 0
    #          （第181轮接上了，不是判据瞎了）。
    lettered_dead = 0
    _dead_rows = []
    for sid in dead:
        e = {}
        for chid, c in (idx.get('chapters') or {}).items():
            for aid, a in (c.get('areas') or {}).items():
                if sid in (a.get('scenes') or {}):
                    e = dict(a['scenes'][sid])
                    e['chapter_id'] = chid
        ch, orid = e.get('chapter_id'), e.get('original_room_id')
        rec = rooms.get((ch, orid)) if isinstance(orid, int) else None
        if rec and any(dletter(dn) for (_x, _y, dn) in pts(rec.get('doors'))):
            lettered_dead += 1
            _dead_rows.append(sid)
    _orig_src = {sa for (sa, _sb) in orig_edges}
    _probe = sorted(_orig_src & tos & froms)
    _probe_gap = [sid for sid in (list(dead) + _probe[:1]) if sid in _orig_src]
    ok(lettered_dead == 0 and bool(_probe) and len(_probe_gap) >= 1,
       'C2b 断链中"带字母门却编不出边"的房 == %d（第181轮按位移机制把这批接上了，'
       '属**修好**不是放过）；负控制：把 %r 硬塞进断链 ⇒ C2 的谓词报出 %d 个真缺口'
       '（证明它没瞎）'
       % (lettered_dead, _probe[:1], len(_probe_gap)))
    if _dead_rows:
        print('      ★ 记账：仍有字母门却编不出边的断链房 = %r' % (_dead_rows[:5],))
else:
    print('[SKIP] C 段：原作门表不在（既不在仓库内 %s，也不在 E 盘临时区）——'
          '跳过锚点，但 B 段不变量仍生效' % EVID_ROOMS)

# ===========================================================================
# D 兜底与结构
# ===========================================================================
print('--- D 兜底与结构 ---')
fb = routes.get('_fallback') or {}
ok(isinstance(fb.get('to'), str) and fb.get('to'),
   'D1 _fallback 有合法 to（= %r）' % fb.get('to'))
ok(routes.get('schema_version') == 1, 'D2 schema_version == 1')
meta = routes.get('meta') or {}
ok('critical_warning_priority_beats_score' in meta,
   'D3 meta 保留「priority 压过 score」警告')

# D4 恒真自查：多出边场景里确实存在字母不同的（否则 B2 无意义）
diff_letter = [k for k, v in multi.items()
               if len(set(r.get('when_door') for r in v)) > 1]
ok(len(diff_letter) >= 20,
   'D4 有 %d 个场景的出边字母互不相同（B2 才有鉴别力）' % len(diff_letter))

print()
print('合计 PASS=%d FAIL=%d' % (_N[0] - len(_FAIL), len(_FAIL)))
if _FAIL:
    raise SystemExit(1)
