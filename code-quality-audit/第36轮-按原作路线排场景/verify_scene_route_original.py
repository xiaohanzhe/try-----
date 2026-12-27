# -*- coding: utf-8 -*-
"""第三十六轮回归锁：场景系统「按原作路线排序」不许回退。

用户原话（本轮主导指令）：
    「开始按照原版的路线和 …DELTARUNE 文件内的素材开始排序，场景系统
      完全遵循原作的逻辑，把桌面当成一开始的默认场景就好」

本套件守四件事（每件都配正/负控制成对，避免"恒真判据"）：

  A. **原作依据在位**：`_original_rooms.json` 存在、可解析、五个章节齐全，
     且**每个作品内场景都能回溯到一个原作 room_id**（"按原版路线"的硬证据）。
     ★ 第38轮加锁 A4b/A4c：逐章条数必须 == `scr_roomname` 的分支数
     （20/20/9/20/26 —— 一手事实，不是会漂的计数），且每章 id 唯一。
  B. **桌面仍是一等场景**：`default_scene == 'desktop'`、desktop 走同一套三级结构、
     控制器源码里**不出现**任何 desktop 特判分支（P0 契约不许回退）。
  C. **路由按原作连接推进**：第36~38轮断言的是"区域级剧情链"（26 条手工规则）；
     ★第44轮用户裁定「所有 room 排序/连接都按照原作」+「路由重建你自己判断」，
     路由表换成**由原作门机制生成**的 443 条规则（obj_doorA +1 / obj_doorB -1 /
     obj_doorC +2，且目标房必须有同字母落点作独立验证）⇒ C 段改锁**机制自洽** +
     **三个已知真值锚点**（krisroom↔krishallway 双向 + torhouse 出边）+ 覆盖面。
     守的东西没变（"路由真的按原作走"），换的是"从哪拿期望值"。
     ★第125轮再补两种门（同一套判据、同一把尺）：**D 门 −2**（71/74 命中同字母落点）
     与 **X 门表驱动**（94/94），共 +139 条；**W 门仍拒收**（60.2%/84.3%，到不了 100%）。
  D. **★ 真实缺陷的回归锁**：priority 是第一排序键、压过 score ⇒「任意场景」的
     兜底路线**不许**用小于剧情段的 priority（否则压死全部剧情路线）。
     第36轮用产品函数复现过这个真 bug。第44轮路由表已无通配兜底，
     故 D1/D3 换成对当前表的结构/行为断言；D4/D5（合成坏写法 + 正控制）
     与数据版本无关，**原样保留** —— 它们是这条坑的永恒证明。

零依赖 / 不联网 / 不实例化 App / 不需要显示器（纯数据 + 纯函数）。
"""
import io
import json
import os
import re
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                     '..', '..'))
_MODULES = os.path.join(_ROOT, 'ralsei_pet', 'modules')
_SCENES = os.path.join(_ROOT, 'ralsei_pet', 'assets', 'scenes')
sys.path.insert(0, _MODULES)

import scene_system as ss          # noqa: E402
import scene_routing as sr         # noqa: E402

PASS = 0
FAIL = 0
FAILED = []


def check(name, cond, detail=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print('[ OK ] %s' % name)
    else:
        FAIL += 1
        FAILED.append(name)
        print('[FAIL] %s %s' % (name, ('| ' + detail) if detail else ''))


def load_json(path):
    with io.open(path, 'r', encoding='utf-8') as fh:
        return json.load(fh)


def mk_ctx(**kw):
    c = {'scene_id': None, 'area_id': None, 'chapter_id': None,
         'mood': None, 'event': None, 'keywords': set(), 'door': None}
    c.update(kw)
    return c


# ===========================================================================
#  A. 原作依据在位
# ===========================================================================
print('=== A. 原作依据在位 ===')

rooms_path = os.path.join(_SCENES, '_original_rooms.json')
check('A1 原作房间表文件存在', os.path.isfile(rooms_path), rooms_path)

rooms = load_json(rooms_path) if os.path.isfile(rooms_path) else {}
check('A2 原作房间表可解析且有 chapters', isinstance(rooms.get('chapters'), dict)
      and len(rooms.get('chapters', {})) == 5,
      'chapters=%d' % len(rooms.get('chapters', {})))

_check_chs = ['ch1', 'ch2', 'ch3', 'ch4', 'ch5']
check('A3 五章齐全（ch1~ch5）',
      all(c in (rooms.get('chapters') or {}) for c in _check_chs))

# 原作房间总数（去掉 '---' 空位）
_room_total = 0
for _cid, _c in (rooms.get('chapters') or {}).items():
    for _r in _c.get('rooms', []):
        if _r.get('name') != '---':
            _room_total += 1
check('A4 原作房间数 > 0（去掉 --- 空位后）', _room_total > 0,
      'rooms=%d' % _room_total)

# A4b —— ★ 第38轮新增：逐章条数必须 == scr_roomname 的**分支数**。
# 这几个数字**不是"会漂的计数"**，而是原作脚本 `gml_GlobalScript_scr_roomname`
# 里 if/else 分支的个数 —— 是不变的一手事实。第38轮正是靠它们抓出了
# "ch2 多录 2 条（199/200）/ ch5 漏录 5 条（205/222/224/225/230）"。
# 依据：code-quality-audit/第38轮-场景系统审查/_evidence/scr_roomname_覆盖核对.txt
_SCR_BRANCHES = {'ch1': 20, 'ch2': 20, 'ch3': 9, 'ch4': 20, 'ch5': 26}
_bad_cnt = []
for _cid, _exp in _SCR_BRANCHES.items():
    _got = len((((rooms.get('chapters') or {}).get(_cid)) or {}).get('rooms') or [])
    if _got != _exp:
        _bad_cnt.append('%s=%d(期望%d)' % (_cid, _got, _exp))
check('A4b 逐章条数 == scr_roomname 分支数（ch1 20 / ch2 20 / ch3 9 / ch4 20 / ch5 26）',
      not _bad_cnt, '不一致: %s' % _bad_cnt)

# A4c 每章 id 必须唯一 —— 重录最典型的症状就是同名重复条目
#     （ch2 的 199/200 两条同名 "Queen's Mansion - Rooftop" 就是这么来的）。
_dup_ids = []
for _cid, _c in (rooms.get('chapters') or {}).items():
    _ids = [r.get('id') for r in _c.get('rooms', [])]
    if len(_ids) != len(set(_ids)):
        _dup_ids.append(_cid)
check('A4c 每章房间 id 唯一（防重复录入）', not _dup_ids, '重复: %s' % _dup_ids)

# 索引里每个作品内场景都要能回溯 room_id
idx = ss.load_index(_SCENES)
check('A5 _index.json 加载成功', idx.get('ok') is True, str(idx.get('error')))

_registered = idx.get('scenes') or {}
_story_scenes = {k: v for k, v in _registered.items() if k != 'desktop'}
check('A6 作品内场景已登记（>0）', len(_story_scenes) > 0,
      'n=%d' % len(_story_scenes))

_missing_room = []
for sid, entry in _story_scenes.items():
    # ★ 第38轮更新：场景数据有两个来源（独立文件 / 区域分片），一律用产品函数
    #   并**把登记行传下去**（分片场景靠它才知道该读哪一片）。
    scene = ss.load_scene(sid, _SCENES, entry=entry)
    if scene is None:
        _missing_room.append(sid + '(加载失败)')
        continue
    raw = scene.raw or {}
    orig = (raw.get('_comment') or {}).get('original_room')
    if isinstance(orig, dict) and 'room_id' in orig:
        continue
    # 分片场景的可回溯载体在**登记行**上（第38轮生成器写进去的 original_room_id）
    if entry.get('original_room_id') is not None:
        continue
    _missing_room.append(sid)
check('A7 每个作品内场景都可回溯原作 room_id',
      not _missing_room,
      '缺失 %d 个: %s' % (len(_missing_room), _missing_room[:5]))

# A8 —— ★ 第38轮换判据。旧判据是「场景数与官方命名地点数量级一致（差 ≤5）」，
# 它把 `_original_rooms.json` 里的 87 个**官方命名地点**当成了「房间全集」。
# 第38轮实测：原作五章共 1,251 个 room，其中 1,013 个可当场景 —— user 口径
# 「把所有都拿出来啊，别就拿87个」。旧判据随新数据失效，换成**更强的逐条覆盖**判据。
_rooms_tbl_path = os.path.join(_ROOT, 'code-quality-audit',
                               '第38轮-场景系统审查', '_evidence',
                               '房间表_全量.json')
_reg_keys = set()
for _sid, _e in _story_scenes.items():
    _rid = _e.get('original_room_id')
    if _rid is not None:
        _reg_keys.add((_e.get('chapter_id'), int(_rid)))

_tbl = load_json(_rooms_tbl_path) if os.path.isfile(_rooms_tbl_path) else None
_uncovered = []
if isinstance(_tbl, dict):
    for _ch in _tbl:
        for _r in _tbl[_ch]:
            if _r.get('cls') != 'scene':
                continue
            if (_ch, int(_r['room_index'])) not in _reg_keys:
                _uncovered.append('%s:%s' % (_ch, _r['resource']))
check('A8 原作房间表里每个 scene 类房间都已登记为场景（「把所有都拿出来」）',
      isinstance(_tbl, dict) and not _uncovered,
      ('房间表读不到: %s' % _rooms_tbl_path) if not isinstance(_tbl, dict)
      else '未登记 %d 个: %s' % (len(_uncovered), _uncovered[:4]))

# A8b 负控制：从登记键里挖掉一个，判据必须报红（证明 A8 不是恒真）
if isinstance(_tbl, dict):
    _neg_keys = set(_reg_keys)
    for _ch in _tbl:
        for _r in _tbl[_ch]:
            if _r.get('cls') == 'scene' and (_ch, int(_r['room_index'])) in _neg_keys:
                _neg_keys.discard((_ch, int(_r['room_index'])))
                break
        else:
            continue
        break
    _neg_uncov = 0
    for _ch in _tbl:
        for _r in _tbl[_ch]:
            if _r.get('cls') != 'scene':
                continue
            if (_ch, int(_r['room_index'])) not in _neg_keys:
                _neg_uncov += 1
    check('A8b 负控制：挖掉一个登记键后 A8 确实报红（有鉴别力）',
          _neg_uncov == 1, 'got=%d' % _neg_uncov)

# --- 负控制：把 room_id 抹掉必须被抓 ---
_neg = dict(_story_scenes)
_sample_sid = sorted(_story_scenes.keys())[0]
_sample = ss.load_scene(_sample_sid, _SCENES, entry=_story_scenes.get(_sample_sid))
_raw_neg = dict(_sample.raw)
_raw_neg['_comment'] = {}
_neg_view = ss.SceneState.from_dict(_raw_neg)
_neg_orig = (_neg_view.raw.get('_comment') or {}).get('original_room')
check('A9 负控制：抹掉 original_room 后判据确实会失败',
      not (isinstance(_neg_orig, dict) and 'room_id' in _neg_orig),
      '（证明 A7 有鉴别力，不是恒真）')

# ===========================================================================
#  B. 桌面仍是一等场景
# ===========================================================================
print()
print('=== B. 桌面是一等场景（P0 契约不许回退）===')

check('B1 default_scene == desktop', idx.get('default_scene') == 'desktop',
      repr(idx.get('default_scene')))

_dt = _registered.get('desktop')
check('B2 desktop 登记在索引里', isinstance(_dt, dict))
check('B3 desktop 走同一套三级结构（chapter/area/scene 都是 desktop）',
      isinstance(_dt, dict) and _dt.get('chapter_id') == 'desktop'
      and _dt.get('area_id') == 'desktop' and _dt.get('scene_id') == 'desktop')

_desktop_scene = ss.load_scene('desktop', _SCENES)
check('B4 desktop.json 可加载且 schema 版本与作品内场景一致',
      _desktop_scene is not None
      and (_desktop_scene.raw or {}).get('schema_version')
      == ss.SCENE_SCHEMA_VERSION)

# 控制器源码级：不许有 desktop **特判分支**
_ctrl_src = io.open(os.path.join(_MODULES, 'scene_controller.py'),
                    'r', encoding='utf-8').read()
# ★★ 第89轮修正（判据过窄 ⇒ 误报，记忆 §4 铁律）：原判据是**子串**判断
#   `'desktop' not in src` —— 但第89轮起 `scene_controller` 需要把 desktop 作为
#   **章节枚举的一项**（`_ENTRY_CHAPTER_ORDER` / `_entry_scenes`）来生成"跨作品
#   入口"菜单。那是**数据**，不是**特判后门**：它不改变任何路由判定逻辑。
#   子串判据把"提到 desktop"和"对 desktop 开后门"混为一谈 ⇒ 会误报。
#   ⇒ 改成 **AST**：只有当 `desktop` 出现在 **if/while/三元** 的**判定条件**里、
#     或用于 `==`/`!=` 比较时才报红（那才是后门）。纯数据枚举不算。
import ast as _ast
_ctrl_tree = _ast.parse(_ctrl_src)


def _desktop_in_condition(tree):
    """返回 `desktop` 被用作**判定条件**的位置列表（空 = 无后门）。"""
    hits = []
    for node in _ast.walk(tree):
        if isinstance(node, _ast.If):
            cond = node.test
        elif isinstance(node, _ast.While):
            cond = node.test
        elif isinstance(node, _ast.IfExp):
            cond = node.test
        else:
            continue
        for sub in _ast.walk(cond):
            # 形态一：'desktop' == x / x == 'desktop'
            if isinstance(sub, _ast.Compare):
                for c in [sub.left] + list(sub.comparators):
                    if (isinstance(c, _ast.Constant)
                            and c.value == 'desktop'):
                        hits.append(getattr(node, 'lineno', '?'))
            # 形态二：'desktop' in x（字母集判断）
            if (isinstance(sub, _ast.Constant) and sub.value == 'desktop'):
                hits.append(getattr(node, 'lineno', '?'))
    return hits


_desk_branch = _desktop_in_condition(_ctrl_tree)
check("B5 控制器源码里 desktop **不参与任何 if/while/三元 判定**（无特判后门）",
      not _desk_branch,
      '命中行号=%s（若此处失败，说明给桌面开了后门）' % (_desk_branch or '无'))

# --- 负控制：合成一段含 desktop 特判的源码，同样的判据必须判出 ---
_synth = "if scene_id == 'desktop':\n    pass\n"
check('B6 负控制：含 desktop 特判的合成源码会被 AST 判据判出',
      bool(_desktop_in_condition(_ast.parse(_synth))))
# ★ B6b 负控制（第89轮）：纯**数据枚举**里的 desktop（章节序元组）**不许**被判出
#    —— 否则上面把 B5 换成 AST 就是"换了个更松的判据"（鉴别力没保住）。
_synth2 = "_ORDER = ('desktop', 'ch1')\nfor c in _ORDER:\n    x = c\n"
check('B6b 负控制：纯数据枚举（元组里的 desktop）不判为后门',
      not _desktop_in_condition(_ast.parse(_synth2)))

# ===========================================================================
#  C. 路由按原作连接推进
#
#  ★ 第44轮换判据（路由表 v1 → v2）
#  ------------------------------------------------------------------------
#  v1 是**手工按区域写死的 26 条剧情链**（"在 castle_town 区域 → 去 field 大门"），
#  断言的是"区域级推进"。第44轮用户裁定「路由重建我也不懂，你自己判断」+
#  「所有 room 排序/连接都按照原作」，于是改成**由原作门机制生成**的 443 条规则
#  （when_scene 级精确连接）。旧断言的**前提对象消失**（没有 when_area 规则了），
#  但**要守的东西没变**：路由必须真的按原作连接走、且真有鉴别力。
#  ⇒ 换的是"从哪拿期望值"，不是降低强度：新期望值来自**原作门的下标位移机制**
#     （obj_doorA +1 / obj_doorB -1 / obj_doorC +2，五章命中率 80~100%），
#     这比 v1 的手工链更硬（v1 的链是人写的，v2 的边是数据生成的 + 锚点校验过）。
# ===========================================================================
print()
print('=== C. 路由按原作连接推进 ===')

routes = sr.load_routes(_SCENES)
check('C1 路由表加载成功', routes.get('ok') is True, str(routes.get('error')))
check('C2 路由条数 > 100（由原作连接生成，不再是 26 条手工链）',
      len(routes.get('routes') or []) > 100,
      'n=%d' % len(routes.get('routes') or []))

# --- C3：机制级断言 —— 每条规则的 _original 必须自洽于门的下标位移表 ---
#     （这是 v2 的核心不变量：规则不是"编"的，是"推"出来的。）
# ★★ 第89轮：desktop 的 **9 扇世界门**（A..F/W/X/Y → ch1..ch5/ut/uty/oneshot/outertale）
#   是**跨作品**入口，不是"原作房间下标位移"—— 桌面不属于任何原作房间，
#   自然没有 `room_delta`。本判据的意图是"凡由**原作门表**推出的边，其
#   _original 必须与下标位移表自洽"，故按 `when_scene != 'desktop'` 圈定范围。
#   desktop 门另有专门锁（verify_routes_order44 B7：恰 9 扇 / 同 priority /
#   目标场景存在），不是"排除即不管"。
# ★★★ 第125轮：`D` 门进表，位移 **−2**。第44轮拒收它的理由是"实测 +2 只有 33%，
#   证据不足" —— 那个理由**测错了位移**：`obj_doorD` 的 Alarm 是
#   `room_goto(room_previous(room_previous(room)))`，是 **−2** 不是 +2。
#   本轮用第44轮对 A/B/C 用过的**同一条独立判据**复核（目标房必须含
#   `obj_marker<同字母>`）：D 命中 **71/74 = 95.9%**，3 个例外全落在
#   backup/test 房（`room_dw_city_traffic_3_backup` / `room_test_climb_new` /
#   `room_hospital_room2`）⇒ 与 A/B/C 同一置信水平，收。
_DOOR_DELTA = {'A': 1, 'B': -1, 'C': 2, 'D': -2}
_ORIGIN = ('desktop',)
# ★★ 第105轮：路由表不再只有"门的下标位移"**一种**原作机制。
#   OneShot（另一部作品）的房间连接是 **code-201 Transfer Player** 事件，
#   没有门字母、也没有下标位移 —— 它自带 `_original.kind == 'oneshot_transfer'`。
#   本判据原本只认 A+1/B-1/C+2，遇到 420 条 OneShot 边会整片报红（那是口径
#   没跟上事实，不是缺陷）。⇒ 改为**按 `kind` 分派**：
#     · kind == 'oneshot_transfer' → 自洽于"两端是两个不同的原作 map"；
#     · 其余（第44轮门位移）→ 仍是 A+1 / B-1 / C+2 那套。
#   注意这是**加严**不是放松：OneShot 分支仍要求 `_original` 是 dict 且带
#   合法的 src_map/dst_map（且非自环），只是换了一套"自洽"的定义。
_KIND_ONESHOT = 'oneshot_transfer'
# ★★★ 第122轮：路由表里出现**第三种**原作机制 —— ut 的门。
#   ut 的门对象叫 `obj_door_ruins13` / `obj_door_s_musfade` 这种，**不带字母**，
#   目标写在 GML 的 `if (room == X) room_goto(Y);` 里；另一种是 `obj_doorA` 的
#   `room_goto_next()`（= 房间序 +1）。它们既没有门字母位移，也不是 OneShot 传送
#   ⇒ 本判据若只认那两套，这 243 条会整片报红（口径没跟上事实，不是缺陷）。
#   ★ 这是**加严**：两种 kind 各有自己的自洽条件，不是"放行"。
#     · `ut_door_src`  → `_original` 必须带反编译函数名 `code`（`gml_Object_*`）
#                        且两端房间名不同（同房间不算一次出门）；
#     · `ut_door_next` → `off == 1` 且 `dst_room_id == src_room_id + 1`
#                        且 `via == 'obj_doorA'`（就是 room_goto_next 的语义）。
_KIND_UT_SRC = 'ut_door_src'
_KIND_UT_NEXT = 'ut_door_next'
_UT_NEXT_VIA = 'obj_doorA'
# ★★★ 第123轮：第四种机制 —— `ut_door_shift`。ut 的门把目标写成**函数调用**
#   （`room_goto(room_next(room))` / `room_goto(room_previous(room))` / 双层 ±2），
#   第122轮的扫描只认常量目标 ⇒ 这 282 条一直没进表；本轮反编译事件代码补齐。
#   自洽条件（四条，比 `ut_door_next` 更严，因为位移值不是从字母推的）：
#     ① `how` 与 `off` **成对**（`room_next(room)`↔+1 / `room_previous(room)`↔−1 /
#        双层 ↔ ±2）—— 位移说法与位移值不许各说各的；
#     ② `dst_room_id == src_room_id + off`（下标真按位移算）；
#     ③ `alarm` 是反编译名 `gml_Object_*`（有取证来源，不是编的）；
#     ④ `via` 是门对象名 `obj_*`（说得清是哪扇门）。
_KIND_UT_SHIFT = 'ut_door_shift'
# ★★★ 第125轮：第五种机制 —— **表驱动门** `obj_doorX`。
#   它不按下标位移，而是在 `Alarm_2` 里 `if (room == X) room_goto(<查表的 Y>)`，
#   表长这样 `{源房间 → 目标房间}`。第44轮以"需读对象代码"为由拒收；本轮读了，
#   并用 marker 判据独立验证：X 命中 **94/94 = 100%**。
#   ★ **第168轮补 W**：第125轮写在这里的「W 门只有 60.2%/84.3%，故 W 仍不收」
#     已被推翻 —— 那是**量错了对象**（拿大写 `obj_markerW` 去比小写的
#     `obj_markerw`；又拿 `obj_markerX` 当通用兜底，而 X 有专属 `spr_markerX`）。
#     用同一把尺重算，W = 74 同字母 + 16 通用 = **90/97 = 92.8%**，落在已收
#     五类（91.2%~96.7%）区间内。`obj_doorW_Alarm_2` 的**骨架**与 X 逐句同形
#     （`entrance` 赋值 → `instance_create` → 一串 `if (room == N) room_goto(M)`）。
#     ⚠️ 但 `entrance` **不是每类门的常量**：ch1 的 W 门只有 1 个分支（=23），
#     ch2 的 W 门有 **145 次**赋值、值域 19~24（= S/T/U/V/W/X 的字母序）
#     ⇒ 它是"每个分支各自指定落点字母"，**判据不许建在它的具体数值上**。
#     ⇒ W 门 88 条已入表（第168轮，`kind` 仍是本类）。
#   自洽条件（五条，全部可独立复核）：
#     ① `table` 是反编译函数名（`gml_Object_*_Alarm_*`）—— 说得出读的是哪段代码；
#     ② `marker` 配得上 `door_letter` —— 同字母（**大小写不敏感**，W 的出生点
#        真名是小写 `obj_markerw`）或通用出生点 `obj_markerAny`（见 `_marker_ok`）；
#     ③ 两端房名非空且不同（同房间不算一次出门）；
#     ④ `src/dst_room_id` 是 int 且不同（表驱动**不保证** dst == src + 常数，
#        所以这里**不**断言差值是固定值 —— 那正是它与位移门的区别）；
#     ⑤ `via` 是门对象名 `obj_door*`、且规则的 `when_door` 与 `door_letter` 一致。
_KIND_TABLE = 'delta_door_table'
# ★★★ 第126轮：第六、七种机制 —— **outertale 的门**（两小类）。
#   outertale 的门对象**不带字母**（`obj_door_t` / `obj_door_ruins13` /
#   `obj_door_s_musfade` …），目标写在 GML 里的两种写法，所以分两种 kind：
#     `ot_door_guard`  `if (room == N) room_goto(M)` ⇒ (N→M)，src 由守卫给定
#     `ot_door_shift`  `room_goto_next()` ⇒ 每个实例房 r → r+1
#   自洽条件（五条）：
#     ① `chapter` == 'outertale'（不许拿别的作品的房间下标冒充）；
#     ② `via` 是门对象名（`obj_door*` / `obj_demodoor*`）；
#     ③ `code` 是反编译名 `gml_Object_*`（有取证来源，不是编的）；
#     ④ 两端房名非空且不同、`src/dst_room_id` 是 int 且不同；
#     ⑤ **只有 shift 断言位移**：`room_delta == 1` 且 `dst == src + 1`。
#        guard 的落点由守卫常量决定，**不保证**任何差值（拿差值去套会误报）。
_KIND_OT_GUARD = 'ot_door_guard'
_KIND_OT_SHIFT = 'ot_door_shift'
_OT_KINDS = (_KIND_OT_GUARD, _KIND_OT_SHIFT)

# ★★★ 第172轮：第八种机制 —— **`obj_doorAny`（每实例一个目标）**。
#   它既不是位移门（A+1/B-1…），也不是 W/X 那种"对象级房间表"：
#   目标写在**每个实例自己的创建代码** `gml_RoomCC_<房>_<实例号>_PreCreate` 里
#   （`doorRoom = room_xxx;`），对象代码只有一份共用的 `Alarm_2`
#   （`global.entrance = 1; event_user(7); instance_create(0,0,obj_persistentfadein);
#     room_goto(doorRoom);`）。
#   ⇒ 自洽条件见 `_any_self_ok()`。**这条机制第42轮曾被误记成"无任何代码"**。
_KIND_DOOR_ANY = 'delta_door_any'
_ANY_VIA = 'obj_doorAny'
_ANY_TABLE = 'gml_Object_obj_doorAny_Alarm_2'
#: ★★ 第174轮：doorany 家族还有两个**有实例**的变体（`obj_doorAnyHorz` 42 /
#:   `obj_doorAnyVert` 9，仅 ch5）。机制**同族**：目标照样写在每实例的
#:   `PreCreate` 的 `doorRoom` 里；差别只有两点 ——
#:     ① 它们**自身没有 `Alarm_2`**，`room_goto(doorRoom)` 来自父对象
#:        `gml_Object_obj_doorAny_Alarm_2`（所以 `table` 仍写这张父表，属实）；
#:     ② 各自多一个 `Step_1`：玩家在平台上时把 x/y 相对 `xstart/ystart` 挪 ±40。
#:   ⇒ 自洽条件与 `obj_doorAny` 完全同构，只是 `via` / `when_src` 换成自己的名字。
_KIND_DOOR_ANY_VAR = 'delta_door_any_variant'
_ANY_VAR_SRC = ('obj_doorAnyHorz', 'obj_doorAnyVert')
_UT_SHIFT_HOW = {
    'room_next(room)': 1,
    'room_previous(room)': -1,
    'room_next(room_next(room))': 2,
    'room_previous(room_previous(room))': -2,
}


def _ut_self_ok(r):
    u"""ut 门规则的 `_original` 自洽判定（**纯函数**，供正/负控制复用）。"""
    o = r.get('_original')
    if not isinstance(o, dict):
        return False
    k = o.get('kind')
    s, d = o.get('src_room_name'), o.get('dst_room_name')
    if not (isinstance(s, str) and s and isinstance(d, str) and d and s != d):
        return False
    if k == _KIND_UT_SRC:
        c = o.get('code')
        return isinstance(c, str) and c.startswith('gml_Object_')
    if k == _KIND_UT_NEXT:
        return (o.get('off') == 1 and o.get('via') == _UT_NEXT_VIA
                and isinstance(o.get('src_room_id'), int)
                and o.get('dst_room_id') == o.get('src_room_id') + 1)
    if k == _KIND_UT_SHIFT:
        off = o.get('off')
        return (isinstance(off, int) and _UT_SHIFT_HOW.get(o.get('how')) == off
                and isinstance(o.get('src_room_id'), int)
                and o.get('dst_room_id') == o.get('src_room_id') + off
                and str(o.get('alarm') or '').startswith('gml_Object_')
                and str(o.get('via') or '').startswith('obj_'))
    return False


_ANY_RE = re.compile(r'^gml_RoomCC_(.+)_(\d+)_PreCreate$')


def _any_self_ok(r):
    u"""`obj_doorAny` 门规则的 `_original` 自洽判定（**纯函数**，第172轮）。

    六条：
      ① `chapter` 在 ch1~ch5，`via` == `obj_doorAny`，`table` 是该对象**唯一**的
         那份 `Alarm_2`（所有实例共用 ⇒ 写别的就是编的）；
      ② ★★ `precreate` 形如 `gml_RoomCC_<房名>_<实例号>_PreCreate`，且**嵌在里面的
         房名必须等于 `src_room_name`** —— 这是两个字段**互相自证**：代码名是 UTMT
         按「房间_实例号」机械生成的，编不出来（798/798 实测成立）；
      ③ 两端房名非空、`src/dst_room_id` 都是 int；
      ④ ★ **允许自环**（`src == dst`）：原作 `room_dw_churchb_prophecymaze` 两扇 Any
         门都 `room_goto` 回自己（迷宫回路，1 条）。所以不套「s != d」，
         但要求两种表示法**口径一致**：`(s == d) == (si == di)`；
      ⑤ 门实例坐标 `door_x` / `door_y` 必须是 int —— `_pick_by_pos` 靠它消歧，
         缺了这条边就是白落的（宁可不落，也不落一条挑不出来的）；
     ⑥ 对象级口径：`when_src == o['via']` 且 `when_door is None`
        （Any 门没有字母，也不许被字母级规则复用）。
    ★★ 第174轮：`kind == 'delta_door_any_variant'`（`obj_doorAnyHorz/Vert`）走
    **同一套**六条 —— 机制同族（目标在每实例 `PreCreate` 的 `doorRoom` 里），
    只是 `via` 换成自己的名字、`table` 仍指向父对象那张 `Alarm_2`（它们自己没有）。
    """
    o = r.get('_original')
    if not isinstance(o, dict):
        return False
    if o.get('kind') not in (_KIND_DOOR_ANY, _KIND_DOOR_ANY_VAR):
        return False
    if o.get('chapter') not in ('ch1', 'ch2', 'ch3', 'ch4', 'ch5'):
        return False
    via_o = o.get('via')
    if via_o not in (_ANY_VIA,) + _ANY_VAR_SRC or o.get('table') != _ANY_TABLE:
        return False
    p = o.get('precreate')
    if not isinstance(p, str):
        return False
    m = _ANY_RE.match(p)
    if not m or m.group(1) != o.get('src_room_name'):
        return False
    s, d = o.get('src_room_name'), o.get('dst_room_name')
    if not (isinstance(s, str) and s and isinstance(d, str) and d):
        return False
    si, di = o.get('src_room_id'), o.get('dst_room_id')
    if not (isinstance(si, int) and isinstance(di, int)):
        return False
    if (s == d) != (si == di):
        return False
    if not (isinstance(o.get('door_x'), int) and isinstance(o.get('door_y'), int)):
        return False
    return r.get('when_src') == via_o and r.get('when_door') is None


_struct_bad = []
_n_oneshot = 0
_n_ut = 0
_n_table = 0
_n_ot = 0
_n_any = 0
_n_any_var = 0
_n_shift181 = 0
_n_inst181 = 0
#: ★ 第186轮五族的逐族样本计数（dict 而不是单个 int：每族都必须真有样本）
_n186 = {}
#: ★★★ 第225轮四族的逐族样本计数（光世界入口 / UTY 内部门 / UT↔UTY 对接 / 电梯）
_n225 = {}


#: ★ 通用出生点（`sprite` 自证：`spr_markerAny`，与任何字母的 sprite 都不同）。
#: 第168轮 UTMT 实测：`obj_markerX` 的 sprite 是 `spr_markerX`，那是**字母 X 的**
#: 出生点，**不是**通用兜底 —— 别把它塞进来。
_MARKER_ANY = ('obj_markerAny', 'obj_markerAny40px')


def _marker_ok(mk, L):
    u"""`_original.marker` 是否配得上字母 `L`（`_table_self_ok` 的第 ② 条）。

    ★★★ 第168轮为什么不再做严格字符串相等
    -------------------------------------
    原来是 `mk == 'obj_marker' + L`。这对 A/B/C/D/E/F/X 都对，唯独对 W 错：
    原作里 W 门的出生点对象叫 **小写** `obj_markerw`（sprite 是专属的
    `spr_markerW`，与 A~F 同族），而门对象本身叫大写 `obj_doorW` ——
    Toby 手写时大小写不一致。第125轮正是拿 `'obj_marker' + 'W'` 去比，
    于是 W 门的落点自证恒为 0%，门型被整类拒收。

    ⇒ 现在两条都认：
      ① 同字母（**大小写不敏感**）—— 专属出生点；
      ② 通用出生点 `obj_markerAny` / `obj_markerAny40px` —— 有些房间没画专属
         字母，只摆了通用点（A/B/D 各 1~8 条、W 16 条，实测同现象，不是 W 独有）。
    ⚠️ 本函数**不读证据**，只做"数据自己说不说得通"的自洽；证据侧的独立重推
       在 `check168.py`（`B` 段），两边分工不许混。
    """
    if not isinstance(mk, str):
        return False
    if mk in _MARKER_ANY:
        return True
    return mk.lower() == ('obj_marker' + L).lower()


def _table_self_ok(r):
    u"""表驱动门规则的 `_original` 自洽判定（**纯函数**，供正/负控制复用）。

    见 `_KIND_TABLE` 的五条。**故意不校验位移**：表驱动本来就不是固定位移。
    """
    o = r.get('_original')
    if not isinstance(o, dict):
        return False
    t = o.get('table')
    if not (isinstance(t, str) and t.startswith('gml_Object_') and '_Alarm_' in t):
        return False
    L = o.get('door_letter')
    #: ★★★ 第169轮：`batch=169` 的规则是**分支级**的 —— 落点由**该分支的 `entrance`
    #:   字母**决定，不是门字母。同一扇 `obj_doorW` 的不同分支可以分别落到
    #:   S/T/U/V/W/X（ch2 的 `obj_doorW_Alarm_2` 145 次赋值全落 19~24）。
    #:   ⇒ 校验必须换成 `branch_letter`，否则 71 条正确规则会被判"不自洽"。
    #:   `marker is None`＝「目标房没有这个字母的落点（原作如此）」，
    #:   存在性自证交给 `第169轮/_tools/check169.py` 的 C1/C2，这里只认标记。
    #: ★★★ 第170轮：原来这里写死 `o.get('batch') == 169`，于是**同一机制**的第170轮
    #:   那批（`batch=170`，同样是分支级、同样按 `entrance` 落点）掉进了"字母级"那一支，
    #:   7 条被误判"不自洽"（目标房含 `obj_markerX`/`obj_markeru`，而门字母是 `W`）。
    #:   **判据不许绑轮次号** —— 改成按**字段存在性**判定：有 `branch_letter` 就是分支级，
    #:   与哪一轮无关（老规则本来就没有这个字段，所以不会误放行）。
    _BL = o.get('branch_letter')
    if _BL:
        if o.get('marker') is not None and not _marker_ok(o.get('marker'), _BL):
            return False
    elif not (isinstance(L, str) and L and _marker_ok(o.get('marker'), L)):
        return False
    if r.get('when_door') != L:
        return False
    s, d = o.get('src_room_name'), o.get('dst_room_name')
    if not (isinstance(s, str) and s and isinstance(d, str) and d and s != d):
        return False
    si, di = o.get('src_room_id'), o.get('dst_room_id')
    if not (isinstance(si, int) and isinstance(di, int) and si != di):
        return False
    v = o.get('via')
    return isinstance(v, str) and v.startswith('obj_door')

def _ot_self_ok(r):
    u"""outertale 门规则的 `_original` 自洽判定（**纯函数**，供正/负控制复用）。

    五条见 `_KIND_OT_GUARD` 上方的注释。★ 只有 `shift` 断言位移 ——
    `guard` 的落点是守卫常量，拿差值去套必然误报。
    """
    o = r.get('_original')
    if not isinstance(o, dict):
        return False
    if o.get('kind') not in _OT_KINDS:
        return False
    if o.get('chapter') != 'outertale':
        return False
    v = o.get('via')
    if not (isinstance(v, str) and (v.startswith('obj_door') or v.startswith('obj_demodoor'))):
        return False
    c = o.get('code')
    if not (isinstance(c, str) and c.startswith('gml_Object_')):
        return False
    s, d = o.get('src_room_name'), o.get('dst_room_name')
    if not (isinstance(s, str) and s and isinstance(d, str) and d and s != d):
        return False
    si, di = o.get('src_room_id'), o.get('dst_room_id')
    if not (isinstance(si, int) and isinstance(di, int) and si != di):
        return False
    if o.get('kind') == _KIND_OT_SHIFT:
        return o.get('room_delta') == 1 and di == si + 1
    return True


def _delta_bad(r):
    u"""位移门规则的不自洽原因（None = 自洽）。**正/负控制与 C3 共用同一份实现** ——
    同一判据不许两份实现（否则控制绿了、主判据红了也没人知道）。"""
    o = r.get('_original')
    if not isinstance(o, dict):
        return u'无_original'
    L = o.get('door_letter')
    if L not in _DOOR_DELTA:
        return u'字母=%r' % (L,)
    if o.get('room_delta') != _DOOR_DELTA[L]:
        return u'位移=%r≠%d' % (o.get('room_delta'), _DOOR_DELTA[L])
    return None


# ★★★ 第181轮：第九、第十种机制 —— 这两族**必须单开纯函数**，不许把
#   `_delta_bad` / `_DOOR_DELTA` 改宽：
#   ① 老口径读 `_original.door_letter` + `room_delta`（第44轮那批 139 条的字段形状），
#      第181轮这批读 **`when_door`（门名字字母）** + `shift` —— 字段名都不同；
#   ② 老口径只知道 A~D 四族，第181轮新证出 **E(+3) / F(−3)** 两族（五章 `Alarm_2`
#      逐指令一致：`room_next` / `room_previous` 各叠三次）；
#   ③ 把老函数改宽 ⇒ 第44轮那批的鉴别力（"D 当成 +2 必须报红"那条负控制）会被一起
#      削弱。所以这里**只增不改**，老函数一个字没动。
_KIND_SHIFT181 = 'delta_door_shift'
_KIND_INST181 = 'delta_door_instance'
#: 门对象名 → (名字字母, 位移)。取证：五章 `gml_Object_<obj>_Alarm_2` 的逐条指令。
_SHIFT181 = {
    'obj_doorA': ('A', 1), 'obj_doorA_musfade': ('A', 1),
    'obj_doorB': ('B', -1), 'obj_doorB_musfade': ('B', -1),
    'obj_doorC': ('C', 2), 'obj_doorC_musfade': ('C', 2),
    'obj_doorD': ('D', -2), 'obj_doorD_musfade': ('D', -2),
    'obj_doorE': ('E', 3), 'obj_doorF': ('F', -3),
}
#: ★ ch3 的唯一单点覆盖：`if (global.chapter == 3 && room == 110) room_goto(28)`
#:   —— 全五章 A~F 六族里**只此一处**不是纯位移（112 才是 +2 的自然结果）。
_OVERRIDE181 = ('ch3', 110, 28)
_CH181 = ('ch1', 'ch2', 'ch3', 'ch4', 'ch5')


def _shift181_bad(r):
    u"""第181轮位移门（A~F 六族）的 `_original` 自洽判定 → 原因 / None（纯函数）。"""
    o = r.get('_original')
    if not isinstance(o, dict):
        return u'无_original'
    via = o.get('via')
    if via not in _SHIFT181:
        return u'via=%r' % (via,)
    letter, delta = _SHIFT181[via]
    if o.get('chapter') not in _CH181:
        return u'chapter=%r' % (o.get('chapter'),)
    if r.get('when_door') != letter:
        return u'when_door=%r≠%r' % (r.get('when_door'), letter)
    if o.get('shift') != delta:
        return u'shift=%r≠%d' % (o.get('shift'), delta)
    si, di = o.get('src_room_id'), o.get('dst_room_id')
    if not (isinstance(si, int) and isinstance(di, int)):
        return u'房间下标=%r/%r' % (si, di)
    if o.get('override'):
        if (o.get('chapter'), si, di) != _OVERRIDE181:
            return u'覆盖点=%r≠%r' % ((o.get('chapter'), si, di), _OVERRIDE181)
    elif di != si + delta:
        return u'下标算术 %d%+d≠%d' % (si, delta, di)
    if not (o.get('src_room_name') and o.get('dst_room_name')):
        return u'房名空'
    return None


#: ★★★ 第186轮：路由表里出现**第五族**原作机制 —— "房里压根没有静态门"的那些出口。
#:   它们不是 A~F 位移、不是 X 表驱动、不是 Any 每实例 `doorRoom`、也不是 181 的实例门，
#:   目标由**别的对象**给：
#:     · `delta_door_pos`     —— `obj_doorX_Alarm_2` 里 `if (y >= room_height/2)` 按
#:                                 **门自身坐标**分流（同字母两扇门去不同的房）；
#:     · `delta_door_flag`    —— `obj_doorX_musfade_Alarm_2` 里 `flag[239]` 分支，
#:                                 flag 的语义就是「你从哪层来」⇒ 出口 = 回原层；
#:     · `gml_room_goto_next` —— `obj_lancerslideevent_Step_0` 到点 `room_goto_next()`；
#:     · `runtime_door`       —— `obj_classscene_Create_0` 里**运行时创建**的门
#:                                 （`instance_create(242,48,obj_doorB)` ⇒ `room_goto_previous()`）；
#:     · `gml_cutscene_goto`  —— 闭泉演出末尾 `scr_become_light(); room_goto(...)`。
#:   ★ 这是**加严**，不是放行：每族各有自己的自洽条件（见 `_r186_bad`），
#:     而且 C3a19 要求**每一族都真有样本** —— 否则分支形同虚设（空集恒真的老病）。
_KIND_186 = {
    'delta_door_pos': u'坐标分流',
    'delta_door_flag': u'来路分流',
    'gml_room_goto_next': u'房间序 +1',
    'runtime_door': u'运行时建门（回上一间）',
    'gml_cutscene_goto': u'过场结束 goto',
}


def _r186_bad(r):
    u"""第186轮五族的 `_original` 自洽判定 → 原因字符串 / None（纯函数，不读盘）。

    五族共同的底线（不对就退回"编的"）：两端场景非空且**不自环**、房间号是 int
    且不自环、`via` 非空。再按族各自加条件 —— 每一条都能从 GML 语义直接否证：

      · 坐标分流：必须声明 `axis`（x/y）、两个坐标都是 int、`table` 非空，
        且 `marker` 的末字母 == `when_door`（"目标房真摆着同字母 marker"这条
        与 A~D 位移族同一把尺）。
      · 来路分流：`flag` / `flag_value` 是 int；**来路账与规则必须对得上** ——
        有 `when_prev_room` 就必须有 `when_prev` 且**落点房 == 来路房**
        （原作四支都是"回你来的那一层"），`when_prev_room` 为空则**不许**带
        `when_prev`（那就是默认支，凭什么挑一条来路）。
      · 房间序 +1：`room_goto_next()` 的语义 ⇒ `dst_room_id == src_room_id + 1`。
      · 运行时建门：`room_goto_previous()` ⇒ `dst == src − 1`；且必须记下坐标与
        `code`（"哪段代码建的"），否则没法复核。
      · 过场 goto：`code` 与 `cond` 都必须写清楚（"哪个对象、什么条件下"）。
    """
    o = r.get('_original') or {}
    k = o.get('kind')
    if k not in _KIND_186:
        return u'kind=%r 不属本族' % (k,)
    sc, to = r.get('when_scene'), r.get('to')
    if not (isinstance(sc, str) and sc and isinstance(to, str) and to):
        return u'两端场景空'
    if sc == to:
        return u'场景自环'
    sri, dri = o.get('src_room_id'), o.get('dst_room_id')
    if not (isinstance(sri, int) and isinstance(dri, int)):
        return u'房间号=%r/%r' % (sri, dri)
    if sri == dri:
        return u'房间号自环'
    if not (isinstance(o.get('via'), str) and o.get('via')):
        return u'via 空'
    if k == 'delta_door_pos':
        if o.get('axis') not in ('x', 'y'):
            return u'axis=%r' % (o.get('axis'),)
        if not (isinstance(o.get('door_x'), int) and isinstance(o.get('door_y'), int)):
            return u'门坐标不全 %r/%r' % (o.get('door_x'), o.get('door_y'))
        if not (isinstance(o.get('table'), str) and o.get('table')):
            return u'table 空'
        mk = o.get('marker')
        if not (isinstance(mk, str) and mk and mk[-1:] == r.get('when_door')):
            return u'marker=%r 与 when_door=%r 不符' % (mk, r.get('when_door'))
        return None
    if k == 'delta_door_flag':
        if not isinstance(o.get('flag'), int) or not isinstance(o.get('flag_value'), int):
            return u'flag/flag_value=%r/%r' % (o.get('flag'), o.get('flag_value'))
        if not (isinstance(o.get('table'), str) and o.get('table')):
            return u'table 空'
        wpr = o.get('when_prev_room')
        wprev = r.get('when_prev')
        if wpr is None:
            if wprev:
                return u'默认支不该带 when_prev'
            return None
        if not isinstance(wpr, int):
            return u'when_prev_room=%r' % (wpr,)
        if not (isinstance(wprev, str) and wprev):
            return u'有来路账却缺 when_prev'
        if dri != wpr:
            return u'来路房 %d ≠ 落点房 %d' % (wpr, dri)
        return None
    if k == 'gml_room_goto_next':
        if dri != sri + 1:
            return u'room_goto_next 却 %d→%d（应 +1）' % (sri, dri)
        if not (isinstance(o.get('code'), str) and o.get('code')):
            return u'code 空'
        return None
    if k == 'runtime_door':
        if dri != sri - 1:
            return u'room_goto_previous 却 %d→%d（应 −1）' % (sri, dri)
        if not (isinstance(o.get('code'), str) and o.get('code')):
            return u'code 空'
        if not (isinstance(o.get('door_x'), int) and isinstance(o.get('door_y'), int)):
            return u'门坐标不全'
        mk = o.get('marker')
        if not (isinstance(mk, str) and mk and mk[-1:] == r.get('when_door')):
            return u'marker=%r 与 when_door=%r 不符' % (mk, r.get('when_door'))
        return None
    # gml_cutscene_goto
    if not (isinstance(o.get('code'), str) and o.get('code')):
        return u'code 空'
    if not (isinstance(o.get('cond'), str) and o.get('cond')):
        return u'cond 空'
    return None


#: ★★★ 第225轮四族（`_original.kind`）：
#:   · `light_entry`   —— 光世界入口：原作 GML 的 `room_goto(...)`（五章各一条，
#:                        ch1 两条来自第186轮 GML 全文，ch2~5 来自第42轮 conn42b）；
#:   · `uty_doorway`   —— UTY 内部门：第65轮 `uty_topology65.json` 的 resolved 边
#:                        （`via` 对象 + 实例创建代码 `nextroom`），门坐标取第65轮实例表；
#:   · `uty_link`      —— UT↔UTY 对接（本项目设计，用户口径「ut和uty就和ut原作融合即可」）；
#:   · `elevator_link` —— Outertale 电梯（本项目设计，规格见 `assets/elevator/_link.json`）。
_KIND_225 = {
    'light_entry': u'光世界入口（原作 room_goto）',
    'uty_doorway': u'UTY 内部门（实例创建代码 nextroom）',
    'uty_link': u'UT↔UTY 对接（本项目设计）',
    'elevator_link': u'Outertale 电梯（本项目设计）',
}

#: 四族各自允许的 `src_work` / `dst_work`（`uty_link` 与 `elevator_link` 用）。
_WORK_225 = ('ut', 'uty', 'outertale')


def _r225_bad(r):
    u"""第225轮四族的 `_original` 自洽判定 → 原因字符串 / None（纯函数，不读盘）。

    四族共同的底线：两端场景非空且不自环、`via` 非空且 == `when_src`、
    `when_door` 必须是 None（这四族都是对象级/虚拟门，不是字母门）。
    再按族各自加条件 —— 每一条都能从证据/设计直接否证：

      · 光世界入口：`chapter` ∈ ch1~ch5、`code` 是 `gml_*`、`orig_obj` 非空、
        两个房间名非空、两个房间号是 int 且不相等；`cond` 若写了必须非空。
      · UTY 内部门：`work == 'uty'`、`rule` ∈ {cc-nextroom, uncond}、
        两个房间名非空、两个房间号 int 且不相等、门坐标 (door_x, door_y) 是 int、
        两端场景都在 `uty.rooms.` 命名空间里。
      · UT↔UTY 对接：`pair` 非空、`src_work/dst_work` ∈ {ut, uty} 且不相等、
        门坐标是 int、两端场景分别以 `src_work.` / `dst_work.` 开头。
      · 电梯：`link == 'ut-ot-elevator'`、`direction` ∈ {up, down}、
        `src_work/dst_work` ∈ {ut, outertale} 且不相等、两个房间号 int 且不相等、
        门坐标是 int、两端场景分别以 `src_work.` / `dst_work.` 开头。
    """
    o = r.get('_original') or {}
    k = o.get('kind')
    if k not in _KIND_225:
        return u'kind=%r 不属本族' % (k,)
    sc, to = r.get('when_scene'), r.get('to')
    if not (isinstance(sc, str) and sc and isinstance(to, str) and to):
        return u'两端场景空'
    if sc == to:
        return u'场景自环'
    via = o.get('via')
    if not (isinstance(via, str) and via):
        return u'via 空'
    if r.get('when_src') != via:
        return u'when_src=%r ≠ via=%r' % (r.get('when_src'), via)
    if r.get('when_door') is not None:
        return u'when_door=%r（本族不是字母门）' % (r.get('when_door'),)
    if k == 'light_entry':
        if o.get('chapter') not in ('ch1', 'ch2', 'ch3', 'ch4', 'ch5'):
            return u'chapter=%r' % (o.get('chapter'),)
        code = o.get('code')
        if not (isinstance(code, str) and code.startswith('gml_')):
            return u'code=%r' % (code,)
        if not (isinstance(o.get('orig_obj'), str) and o.get('orig_obj')):
            return u'orig_obj 空'
        if not (isinstance(o.get('src_room_name'), str) and o.get('src_room_name')
                and isinstance(o.get('dst_room_name'), str) and o.get('dst_room_name')):
            return u'房间名空'
        sri, dri = o.get('src_room_id'), o.get('dst_room_id')
        if not (isinstance(sri, int) and isinstance(dri, int)):
            return u'房间号=%r/%r' % (sri, dri)
        if sri == dri:
            return u'房间号自环'
        if 'cond' in o and not (isinstance(o.get('cond'), str) and o.get('cond')):
            return u'cond=%r' % (o.get('cond'),)
        return None
    if k == 'uty_doorway':
        if o.get('work') != 'uty':
            return u'work=%r' % (o.get('work'),)
        if o.get('rule') not in ('cc-nextroom', 'uncond'):
            return u'rule=%r' % (o.get('rule'),)
        if not (isinstance(o.get('src_room_name'), str) and o.get('src_room_name')
                and isinstance(o.get('dst_room_name'), str) and o.get('dst_room_name')):
            return u'房间名空'
        sri, dri = o.get('src_room_id'), o.get('dst_room_id')
        if not (isinstance(sri, int) and isinstance(dri, int)):
            return u'房间号=%r/%r' % (sri, dri)
        if sri == dri:
            return u'房间号自环'
        if not (isinstance(o.get('door_x'), int) and isinstance(o.get('door_y'), int)):
            return u'门坐标不全 %r/%r' % (o.get('door_x'), o.get('door_y'))
        if not (sc.startswith('uty.rooms.') and to.startswith('uty.rooms.')):
            return u'两端不在 uty.rooms 命名空间'
        return None
    if k == 'uty_link':
        if not (isinstance(o.get('pair'), str) and o.get('pair')):
            return u'pair 空'
        sw, dw = o.get('src_work'), o.get('dst_work')
        if sw not in ('ut', 'uty') or dw not in ('ut', 'uty') or sw == dw:
            return u'src_work/dst_work=%r/%r' % (sw, dw)
        if not (isinstance(o.get('door_x'), int) and isinstance(o.get('door_y'), int)):
            return u'门坐标不全 %r/%r' % (o.get('door_x'), o.get('door_y'))
        if not (sc.startswith(sw + '.') and to.startswith(dw + '.')):
            return u'场景前缀与 work 不符（%s / %s）' % (sc, to)
        return None
    # elevator_link
    if o.get('link') != 'ut-ot-elevator':
        return u'link=%r' % (o.get('link'),)
    if o.get('direction') not in ('up', 'down'):
        return u'direction=%r' % (o.get('direction'),)
    sw, dw = o.get('src_work'), o.get('dst_work')
    if sw not in ('ut', 'outertale') or dw not in ('ut', 'outertale') or sw == dw:
        return u'src_work/dst_work=%r/%r' % (sw, dw)
    sri, dri = o.get('src_room_id'), o.get('dst_room_id')
    if not (isinstance(sri, int) and isinstance(dri, int)):
        return u'房间号=%r/%r' % (sri, dri)
    if sri == dri:
        return u'房间号自环'
    if not (isinstance(o.get('door_x'), int) and isinstance(o.get('door_y'), int)):
        return u'门坐标不全 %r/%r' % (o.get('door_x'), o.get('door_y'))
    if not (sc.startswith(sw + '.') and to.startswith(dw + '.')):
        return u'场景前缀与 work 不符（%s / %s）' % (sc, to)
    return None


def _inst181_bad(r):
    u"""第181轮实例门（`obj_climb_door`）的 `_original` 自洽判定 → 原因 / None。

    ★ 与 `_any_self_ok` 共用同一个 `gml_RoomCC_<房>_<实例号>_PreCreate` 形状校验：
      代码名里嵌的房名必须等于 `src_room_name`，两个字段互相自证、编不出来。
    ★ 但它**不要求门坐标**，也不要求 `table` —— climb 门的 `Alarm_2` 只有
      `room_goto(doorRoom)`，没有"房间表"可指。这三点差异就是它必须单开函数的原因。
    """
    o = r.get('_original')
    if not isinstance(o, dict):
        return u'无_original'
    if o.get('chapter') not in _CH181:
        return u'chapter=%r' % (o.get('chapter'),)
    via = o.get('via')
    if r.get('when_src') != via or r.get('when_door') is not None:
        return u'对象级口径不对(when_src=%r when_door=%r)' % (
            r.get('when_src'), r.get('when_door'))
    p = o.get('precreate')
    if not isinstance(p, str):
        return u'precreate=%r' % (p,)
    m = _ANY_RE.match(p)
    if not m or m.group(1) != o.get('src_room_name'):
        return u'precreate 嵌的房名≠src_room_name(%r)' % (p,)
    if not (o.get('src_room_name') and o.get('dst_room_name')):
        return u'房名空'
    if not isinstance(o.get('src_room_id'), int):
        return u'src_room_id=%r' % (o.get('src_room_id'),)
    return None


for _r in (routes.get('routes') or []):
    if _r.get('when_scene') in _ORIGIN:
        continue
    _o = _r.get('_original')
    if not isinstance(_o, dict):
        _struct_bad.append('%s(无_original)' % _r.get('to'))
        continue
    if _o.get('kind') in (_KIND_UT_SRC, _KIND_UT_NEXT, _KIND_UT_SHIFT):
        _n_ut += 1
        if not _ut_self_ok(_r):
            _struct_bad.append('%s(ut %s 不自洽)' % (_r.get('to'), _o.get('kind')))
        continue
    if _o.get('kind') == _KIND_ONESHOT:
        _n_oneshot += 1
        _s, _d = _o.get('src_map'), _o.get('dst_map')
        if not (isinstance(_s, int) and isinstance(_d, int) and _s != _d):
            _struct_bad.append('%s(oneshot src/dst=%r/%r)' % (_r.get('to'), _s, _d))
        elif _o.get('chapter') != 'oneshot':
            _struct_bad.append('%s(oneshot chapter=%r)' % (_r.get('to'), _o.get('chapter')))
        continue
    if _o.get('kind') == _KIND_TABLE:
        _n_table += 1
        if not _table_self_ok(_r):
            _struct_bad.append('%s(X 门表驱动不自洽)' % _r.get('to'))
        continue
    if _o.get('kind') in _OT_KINDS:
        _n_ot += 1
        if not _ot_self_ok(_r):
            _struct_bad.append('%s(outertale %s 不自洽)' % (_r.get('to'), _o.get('kind')))
        continue
    if _o.get('kind') in (_KIND_DOOR_ANY, _KIND_DOOR_ANY_VAR):
        if _o.get('kind') == _KIND_DOOR_ANY:
            _n_any += 1
        else:
            _n_any_var += 1
        if not _any_self_ok(_r):
            _struct_bad.append('%s(doorany 家族每实例目标不自洽)' % _r.get('to'))
        continue
    if _o.get('kind') == _KIND_SHIFT181:
        _n_shift181 += 1
        _w181 = _shift181_bad(_r)
        if _w181:
            _struct_bad.append('%s(位移门 %s)' % (_r.get('to'), _w181))
        continue
    if _o.get('kind') == _KIND_INST181:
        _n_inst181 += 1
        _w181 = _inst181_bad(_r)
        if _w181:
            _struct_bad.append('%s(实例门 %s)' % (_r.get('to'), _w181))
        continue
    #: ★★★ 第186轮五族（坐标分流 / 来路分流 / 房间序+1 / 运行时建门 / 过场 goto）
    if _o.get('kind') in _KIND_186:
        _n186[_o['kind']] = _n186.get(_o['kind'], 0) + 1
        _w186 = _r186_bad(_r)
        if _w186:
            _struct_bad.append('%s(%s %s)'
                               % (_r.get('to'), _KIND_186[_o['kind']], _w186))
        continue
    #: ★★★ 第225轮四族（光世界入口 / UTY 内部门 / UT↔UTY 对接 / Outertale 电梯）
    if _o.get('kind') in _KIND_225:
        _n225[_o['kind']] = _n225.get(_o['kind'], 0) + 1
        _w225 = _r225_bad(_r)
        if _w225:
            _struct_bad.append('%s(%s %s)'
                               % (_r.get('to'), _KIND_225[_o['kind']], _w225))
        continue
    _why = _delta_bad(_r)
    if _why:
        _struct_bad.append('%s(%s)' % (_r.get('to'), _why))
check('C3 每条规则的 _original 自洽于**它声明的原作机制**'
      '（门位移 A+1/B-1/C+2/**D-2** ｜ OneShot 传送为两端不同的原作 map ｜ '
      'ut 门为 room_goto 取证 / room_goto_next ±1 / room_next·previous(room) 位移 ±1·±2 ｜ '
      'X 门为 `Alarm_2` 表驱动 ｜ outertale 门为 guard 常量对 / `room_goto_next` +1 ｜ '
      '`obj_doorAny` 为每实例 `PreCreate` 的 `doorRoom`（代码名嵌的房名必须等于源房，'
      '允许 `room_goto` 回自身的迷宫回路；排除 desktop 世界门）｜ '
      '**第181轮两族**：A~F 六族位移门（`when_door` 必须是名字字母且 `shift` 与之相符、'
      '下标算术闭合，唯一例外是 ch3 `110→28` 的单点覆盖）/ '
      '`obj_climb_door` 为每实例 `PreCreate` 的 `doorRoom`（同款代码名自证，但不需要门坐标）｜ '
      '**第186轮五族**：坐标分流（`axis`+两轴坐标+marker 同字母）/ 来路分流'
      '（`flag` 四支、来路房==落点房、默认支不许带来路）/ `room_goto_next`（+1）/ '
      '运行时建门（`room_goto_previous` ⇒ −1）/ 过场 goto（`code`+`cond` 必填）',
      not _struct_bad,
      '不自洽 %d 条: %s' % (len(_struct_bad), _struct_bad[:4]))

# ★★★ 第181轮：新加的两族**必须真有样本**，否则 C3 那两个分支形同虚设
#   （把它们整段删掉 C3 照样绿 —— 这正是"空集恒真"的老病）。
check('C3a16 ★ 第181轮位移门分支确有样本（%d 条，只增不减；门槛 47）'
      % (_n_shift181,), _n_shift181 >= 47, '实测 %d' % (_n_shift181,))
check('C3a17 ★ 第181轮实例门分支确有样本（%d 条，只增不减；门槛 16）'
      % (_n_inst181,), _n_inst181 >= 16, '实测 %d' % (_n_inst181,))

#: ★★★ 第186轮：**逐族**要求有样本 —— 不是"总数 ≥ 9"就完事。
#:   只数总数的话，五族里有一族永远抓不到样本也照样绿（那就是空分支）。
#:   分母写死在这张表里：`_KIND_186` 每加一族，这里就必须跟着加，否则缺样本即红。
check('C3a21 ★ 第186轮五族分支**每一族**都真有样本（%r）'
      % (_n186,), all(_n186.get(k, 0) >= 1 for k in _KIND_186),
      '缺样本族=%r' % ([k for k in _KIND_186 if _n186.get(k, 0) < 1],))

#: ★★★ 第225轮：四族**逐族**要求有样本（同 C3a21 的口径：空分支 = 没守）。
check('C3a23 ★ 第225轮四族分支**每一族**都真有样本（%r）'
      % (_n225,), all(_n225.get(k, 0) >= 1 for k in _KIND_225),
      '缺样本族=%r' % ([k for k in _KIND_225 if _n225.get(k, 0) < 1],))

_R225_OK = {'to': 'uty.rooms.rm_ruins01', 'when_scene': 'uty.rooms.rm_ruins00',
            'when_door': None, 'when_src': 'obj_doorway',
            '_original': {'work': 'uty', 'kind': 'uty_doorway', 'via': 'obj_doorway',
                          'rule': 'cc-nextroom', 'src_room_name': 'rm_ruins00',
                          'dst_room_name': 'rm_ruins01', 'src_room_id': 6,
                          'dst_room_id': 7, 'door_x': 600, 'door_y': 140}}
check('C3a24 正/负控制：`_r225_bad` 对合法返回 None；改 when_src / 门坐标 / 房间号自环 / when_door 四种错法各自报红',
      _r225_bad(_R225_OK) is None
      and _r225_bad(dict(_R225_OK, when_src='obj_door')) is not None
      and _r225_bad(dict(_R225_OK, _original=dict(_R225_OK['_original'], door_x='600'))) is not None
      and _r225_bad(dict(_R225_OK, _original=dict(_R225_OK['_original'], dst_room_id=6))) is not None
      and _r225_bad(dict(_R225_OK, when_door='A')) is not None,
      '')

#: ★★★ 正/负控制成对：合法输入必须 None（否则是"恒红"），四种错法必须**各不相同**
#:   地报红（否则是"随便报一个"，鉴别力无法区分是哪一维错了）。
_R186_OK = {'to': 'ch1.b.b', 'when_scene': 'ch1.a.a', 'when_door': 'X',
            'when_prev': 'ch1.b.b',
            '_original': {'kind': 'delta_door_flag', 'chapter': 'ch1',
                          'via': 'obj_doorX_musfade',
                          'table': 'gml_Object_obj_doorX_musfade_Alarm_2',
                          'flag': 239, 'flag_value': 1, 'when_prev_room': 114,
                          'src_room_id': 109, 'dst_room_id': 114}}


def _r186_var(**ovr):
    r = {'_original': dict(_R186_OK['_original'])}
    r.update({k: v for k, v in _R186_OK.items() if k != '_original'})
    r['_original'].update(ovr.pop('_o', {}))
    r.update(ovr)
    return r


_R186_CASES = [
    (u'缺 when_prev（有来路账）', _r186_var(when_prev=None)),
    (u'来路房≠落点房', _r186_var(_o={'when_prev_room': 111})),
    (u'默认支却带 when_prev', _r186_var(_o={'when_prev_room': None})),
    (u'room_goto_next 差 2 间', {'to': 'ch1.b.b', 'when_scene': 'ch1.a.a',
                                'when_door': None,
                                '_original': {'kind': 'gml_room_goto_next', 'chapter': 'ch1',
                                              'via': 'obj_lslidescene',
                                              'code': 'gml_Object_x_Step_0',
                                              'src_room_id': 43, 'dst_room_id': 45}}),
]
_r186_reasons = [_r186_bad(r) for _n, r in _R186_CASES]
check('C3a22 正/负控制：`_r186_bad` 对「合法」返回 None、对四种错法**各不相同**地报红',
      _r186_bad(_R186_OK) is None
      and all(isinstance(x, str) and x for x in _r186_reasons)
      and len(set(_r186_reasons)) == len(_r186_reasons),
      '合法=%r / 四种=%r' % (_r186_bad(_R186_OK), _r186_reasons))

#: ★★★ 正/负控制成对：三条负控制各错一个维度，`_shift181_bad` 必须**分别**报红；
#:   把正确的喂进去必须 None。只测"能报红"会漏掉"永远报红"，只测"能绿"会漏掉恒真。
_D181 = {'to': 'ch3.x.y', 'when_scene': 'ch3.x.x', 'when_door': 'C',
         'when_src': 'obj_doorC',
         '_original': {'kind': _KIND_SHIFT181, 'chapter': 'ch3', 'via': 'obj_doorC',
                       'shift': 2, 'src_room_name': 'room_a', 'dst_room_name': 'room_c',
                       'src_room_id': 10, 'dst_room_id': 12, 'batch': 181}}
_D181_OVR = {'to': 'ch3.system.dw_ch3_man', 'when_scene': 'ch3.x.x', 'when_door': 'C',
             'when_src': 'obj_doorC',
             '_original': {'kind': _KIND_SHIFT181, 'chapter': 'ch3', 'via': 'obj_doorC',
                           'shift': 2, 'src_room_name': 'room_a', 'dst_room_name': 'room_man',
                           'src_room_id': 110, 'dst_room_id': 28, 'batch': 181,
                           'override': True}}
check('C3a18 正/负控制：`_shift181_bad` 对"合法 / 单点覆盖合法 / 字母填成 entrance 数值 / '
      'shift 改了 / 下标算术不闭合 / 覆盖点改到别处"六种输入各不相同',
      _shift181_bad(_D181) is None
      and _shift181_bad(_D181_OVR) is None
      and _shift181_bad(dict(_D181, when_door='3')) is not None
      and _shift181_bad(dict(_D181, _original=dict(_D181['_original'], shift=1))) is not None
      and _shift181_bad(dict(_D181, _original=dict(_D181['_original'],
                                                   dst_room_id=13))) is not None
      and _shift181_bad(dict(_D181_OVR, _original=dict(
          _D181_OVR['_original'], src_room_id=111))) is not None,
      repr((_shift181_bad(_D181), _shift181_bad(_D181_OVR),
            _shift181_bad(dict(_D181, when_door='3')))))

_I181 = {'to': 'ch5.x.b', 'when_scene': 'ch5.x.a', 'when_door': None,
         'when_src': 'obj_climb_door',
         '_original': {'kind': _KIND_INST181, 'chapter': 'ch5', 'via': 'obj_climb_door',
                       'precreate': 'gml_RoomCC_room_a_4_PreCreate',
                       'src_room_name': 'room_a', 'dst_room_name': 'room_b',
                       'src_room_id': 10, 'batch': 181}}
check('C3a19 正/负控制：`_inst181_bad` 对"合法 / 代码名嵌的房名改了 / 给了门字母 / '
      'when_src 与 via 不符 / precreate 不是那形状"五种输入各不相同',
      _inst181_bad(_I181) is None
      and _inst181_bad(dict(_I181, _original=dict(
          _I181['_original'], precreate='gml_RoomCC_room_z_4_PreCreate'))) is not None
      and _inst181_bad(dict(_I181, when_door='A')) is not None
      and _inst181_bad(dict(_I181, when_src='obj_doorAny')) is not None
      and _inst181_bad(dict(_I181, _original=dict(
          _I181['_original'], precreate='gml_RoomCC_room_a_PreCreate'))) is not None,
      repr((_inst181_bad(_I181),
            _inst181_bad(dict(_I181, when_door='A')))))

# C3a13 —— ★★★ 第172轮：`obj_doorAny` 分支**确实存在且被管到**（防空集恒真），
#   并且它有鉴别力（正/负控制）。★ 少了这条，把所有 Any 规则删掉也能"绿"。
#   ★★★ 第176轮：那 42 条"标称 obj_doorAny、真身是变体"的误标边已删 ⇒ 798 → 756。
#   门槛**从第176轮留档推**，不写死：`798 - len(removed176.json['items'])`。
_RM176 = load_json(os.path.join(
    _ROOT, 'code-quality-audit', u'第176轮-订正172误标边', '_evidence',
    'removed176.json')) if os.path.isfile(os.path.join(
        _ROOT, 'code-quality-audit', u'第176轮-订正172误标边', '_evidence',
        'removed176.json')) else None
_N_ANY_FLOOR = 798 - (len((_RM176 or {}).get('items') or []))
check('C3a13 ★ C3 的 `obj_doorAny` 分支确有样本（%d 条，只增不减；门槛 %d = 798 - 第176轮删掉的 %d）'
      % (_n_any, _N_ANY_FLOOR, len((_RM176 or {}).get('items') or [])),
      _n_any >= _N_ANY_FLOOR,
      '实测 %d' % (_n_any,))


def _any(**kw):
    o = {'kind': _KIND_DOOR_ANY, 'chapter': 'ch4', 'via': _ANY_VIA,
         'table': _ANY_TABLE,
         'precreate': 'gml_RoomCC_room_a_1_PreCreate',
         'src_room_name': 'room_a', 'dst_room_name': 'room_b',
         'src_room_id': 10, 'dst_room_id': 11, 'door_x': 280, 'door_y': 676}
    o.update(kw)
    return {'to': 'ch4.x.b', 'when_scene': 'ch4.x.a', 'when_door': None,
            'when_src': _ANY_VIA, '_original': o}


check('C3a14 正/负控制：`_any_self_ok` 对"合法 / 自环合法 / 代码名嵌的房名改成别的房 / '
      '门坐标缺失 / 两端表示法打架 / 冒充字母级"六种输入各不相同',
      _any_self_ok(_any()) is True
      and _any_self_ok(_any(dst_room_name='room_a', dst_room_id=10)) is True
      and _any_self_ok(_any(precreate='gml_RoomCC_room_z_1_PreCreate')) is False
      and _any_self_ok(_any(door_x=None)) is False
      and _any_self_ok(_any(src_room_name='room_a', dst_room_name='room_a',
                            dst_room_id=11)) is False
      and _any_self_ok(dict(_any(), when_door='W')) is False,
      repr((_any_self_ok(_any()),
            _any_self_ok(_any(dst_room_name='room_a', dst_room_id=10)),
            _any_self_ok(_any(precreate='gml_RoomCC_room_z_1_PreCreate')),
            _any_self_ok(_any(door_x=None)),
            _any_self_ok(_any(src_room_name='room_a', dst_room_name='room_a',
                              dst_room_id=11)),
            _any_self_ok(dict(_any(), when_door='W')))))

# C3a11 —— ★★★ 第126轮：outertale 分支**确实存在且被管到**（正控制）
_n_ot_g = sum(1 for r in (routes.get('routes') or [])
              if (r.get('_original') or {}).get('kind') == _KIND_OT_GUARD)
_n_ot_s = sum(1 for r in (routes.get('routes') or [])
              if (r.get('_original') or {}).get('kind') == _KIND_OT_SHIFT)
check('C3a11 ★ C3 的 outertale 分支确有样本（%d 条 = guard %d / shift %d）'
      % (_n_ot, _n_ot_g, _n_ot_s),
      _n_ot == 209 and _n_ot_g == 93 and _n_ot_s == 116,
      '实测 %d / %d / %d' % (_n_ot, _n_ot_g, _n_ot_s))


def _ot(**kw):
    o = {'kind': _KIND_OT_SHIFT, 'chapter': 'outertale', 'via': 'obj_doorA',
         'code': 'gml_Object_obj_doorA_Alarm_2', 'room_delta': 1,
         'src_room_name': 'room_ruins1', 'dst_room_name': 'room_ruins2',
         'src_room_id': 6, 'dst_room_id': 7}
    o.update(kw)
    return {'to': 'outertale.wastelands.w_lobby', 'when_scene': 'outertale.wastelands.w_twinkly',
            '_original': o}


check('C3a12 正/负控制：`_ot_self_ok` 对"合法 shift / 位移写成 +2 / 章节冒充 ut"'
      '三种输入各不相同',
      _ot_self_ok(_ot()) is True
      and _ot_self_ok(_ot(room_delta=2, dst_room_id=8)) is False
      and _ot_self_ok(_ot(chapter='ut')) is False,
      repr((_ot_self_ok(_ot()), _ot_self_ok(_ot(room_delta=2, dst_room_id=8)),
            _ot_self_ok(_ot(chapter='ut')))))

# C3a4 —— ★★ 第122轮：ut 分支**确实存在且被管到**（正控制），以及它有鉴别力（负控制）
#   ★ 第123轮：243 → **525**（多了 282 条 `ut_door_shift`）。
check('C3a4 ★ C3 的 ut 门分支确有样本（%d 条）' % _n_ut, _n_ut == 525,
      '实测 %d' % _n_ut)
_neg_a = {'to': 'x', 'when_scene': 'ut.rooms.a',
          '_original': {'kind': _KIND_UT_NEXT, 'via': _UT_NEXT_VIA,
                        'src_room_name': 'room_a', 'dst_room_name': 'room_b',
                        'src_room_id': 7, 'dst_room_id': 9, 'off': 2}}
_neg_b = {'to': 'x', 'when_scene': 'ut.rooms.a',
          '_original': {'kind': _KIND_UT_SRC, 'code': 'obj_door_x',
                        'src_room_name': 'room_a', 'dst_room_name': 'room_b'}}
_pos = {'to': 'x', 'when_scene': 'ut.rooms.a',
        '_original': {'kind': _KIND_UT_NEXT, 'via': _UT_NEXT_VIA,
                      'src_room_name': 'room_a', 'dst_room_name': 'room_b',
                      'src_room_id': 7, 'dst_room_id': 8, 'off': 1}}
check('C3a5 正/负控制：`_ut_self_ok` 对"合法 next / off=2 的 next / 无 gml 前缀的 src"'
      '三种输入各不相同',
      _ut_self_ok(_pos) is True and _ut_self_ok(_neg_a) is False
      and _ut_self_ok(_neg_b) is False,
      repr((_ut_self_ok(_pos), _ut_self_ok(_neg_a), _ut_self_ok(_neg_b))))

# C3a6 —— ★★★ 第123轮：`ut_door_shift` 分支的正/负控制（三条负控制各拆一处）：
#   ① `how` 与 `off` 各说各的（`room_previous(room)` 却写 off=+1）⇒ 必红
#   ② 下标没按位移算（src 9 / off −1 但 dst 5）⇒ 必红
#   ③ `alarm` 不是反编译名（少了 `gml_Object_` 前缀）⇒ 必红
def _sh(**kw):
    o = {'kind': _KIND_UT_SHIFT, 'via': 'obj_doorB', 'how': 'room_previous(room)',
         'off': -1, 'src_room_name': 'room_b', 'dst_room_name': 'room_a',
         'src_room_id': 9, 'dst_room_id': 8,
         'alarm': 'gml_Object_obj_doorB_Alarm_2'}
    o.update(kw)
    return {'to': 'ut.rooms.room_a', 'when_scene': 'ut.rooms.room_b', '_original': o}


check('C3a6 正/负控制：`ut_door_shift` 的 how↔off 不符 / 下标不算对 / '
      'alarm 非反编译名 三种都必须判红',
      _ut_self_ok(_sh()) is True
      and _ut_self_ok(_sh(off=1)) is False
      and _ut_self_ok(_sh(dst_room_id=5)) is False
      and _ut_self_ok(_sh(alarm='obj_doorB')) is False,
      repr((_ut_self_ok(_sh()), _ut_self_ok(_sh(off=1)),
            _ut_self_ok(_sh(dst_room_id=5)), _ut_self_ok(_sh(alarm='obj_doorB')))))

# C3a2 —— ★ 第105轮正控制：OneShot 段**确实存在且被 C3 的新分支管到**
#   （否则"换个更松的判据"可能变成"整段没人管"）。
check('C3a2 ★ C3 的 OneShot 分支确有样本（%d 条 kind=%s）' % (_n_oneshot, _KIND_ONESHOT),
      _n_oneshot > 0, 'oneshot 边 %d 条' % _n_oneshot)

# C3a3 —— ★ 第105轮负控制：`kind=oneshot_transfer` 但 `src_map == dst_map`
#   （自环）必须被判红 —— 证明 C3 的新分支**有鉴别力**，不是恒真。
_neg_os = {'when_scene': 'oneshot.barrens.Blue',
           'to': 'oneshot.barrens.Blue',
           '_original': {'chapter': 'oneshot', 'kind': _KIND_ONESHOT,
                         'src_map': 7, 'dst_map': 7}}
_neg_bad = []
_o = _neg_os['_original']
_s, _d = _o.get('src_map'), _o.get('dst_map')
if not (isinstance(_s, int) and isinstance(_d, int) and _s != _d):
    _neg_bad.append('caught')
elif _o.get('chapter') != 'oneshot':
    _neg_bad.append('caught')
check('C3a3 负控制：自环的 oneshot_transfer 会被 C3 的新分支判红（有鉴别力）',
      _neg_bad == ['caught'], 'got=%r' % (_neg_bad,))

# ===== 第125轮：D 门（−2）与 X 门（表驱动）的正控制 / 负控制 =====
# C3a7 —— ★ 表驱动分支**确有样本**（83 条）且**有鉴别力**（拆五处各判一次）。
#   负控制的拆法（记忆铁律：负控制必须"拆干净"，一次只拆一处、且拆的那处
#   必须真的落进被测分支）：
#     ① `table` 不是反编译函数名 ⇒ 红
#     ② `marker` 与字母不一致（X 门却写 `obj_markerW`）⇒ 红
#     ③ 规则的 `when_door` 与 `_original.door_letter` 不一致 ⇒ 红
#     ④ 两端同名（自环）⇒ 红
#     ⑤ `via` 不是门对象名 ⇒ 红
#   ★ 第168轮：`kind=delta_door_table` 现在装**两类门** —— X（83）+ W（88）= 171。
#     本判据只问"这个分支有没有样本"，所以改成把两类**分开报数**（否则描述里写
#     "X 门 171 条"就是错的）；具体条数由第44轮 C1c / C1c2 与 `check125.D1` /
#     `第168轮/_tools/check168.py` 各自点名。
_TBL_XN = sum(1 for r in (routes.get('routes') or [])
              if (r.get('_original') or {}).get('kind') == _KIND_TABLE
              and r.get('when_scene') not in _ORIGIN
              and (r.get('_original') or {}).get('door_letter') == 'X')
_TBL_WN = _n_table - _TBL_XN
check('C3a7 ★ C3 的**表驱动门**分支确有样本（%d 条 kind=%s：X %d / W %d）'
      % (_n_table, _KIND_TABLE, _TBL_XN, _TBL_WN),
      _n_table > 0 and _TBL_XN > 0, '样本 %d 条' % _n_table)


def _tb(**kw):
    o = {'kind': _KIND_TABLE, 'door_letter': 'X', 'table': 'gml_Object_obj_doorX_Alarm_2',
         'marker': 'obj_markerX', 'via': 'obj_doorX',
         'src_room_name': 'room_a', 'dst_room_name': 'room_b',
         'src_room_id': 5, 'dst_room_id': 7}
    o.update(kw)
    return {'to': 'ch1.x.room_b', 'when_scene': 'ch1.x.room_a',
            'when_door': o['door_letter'], '_original': o}


check('C3a8 正/负控制：`_table_self_ok` 对"合法 X 门 / table 非反编译名 / '
      'marker 与字母不符 / when_door 不符 / 自环 / via 非门对象"六种输入各不相同',
      _table_self_ok(_tb()) is True
      and _table_self_ok(_tb(table='obj_doorX')) is False
      and _table_self_ok(_tb(marker='obj_markerW')) is False
      and _table_self_ok({'to': 'x', 'when_scene': 'y', 'when_door': 'W',
                          '_original': _tb()['_original']}) is False
      and _table_self_ok(_tb(dst_room_name='room_a')) is False
      and _table_self_ok(_tb(via='doorX')) is False,
      repr((_table_self_ok(_tb()), _table_self_ok(_tb(table='obj_doorX')),
            _table_self_ok(_tb(marker='obj_markerW')),
            _table_self_ok({'to': 'x', 'when_scene': 'y', 'when_door': 'W',
                            '_original': _tb()['_original']}),
            _table_self_ok(_tb(dst_room_name='room_a')),
            _table_self_ok(_tb(via='doorX')))))

# C3a9 —— ★★ D 门：位移真值就是 −2，且**必须与"第44轮那个错判"区分开**。
#   第44轮的错在于"以为 D 也是 +2"。这里把 +2 当负控制喂进去 ⇒ `_delta_bad` 必须报红，
#   否则等于这条判据根本没校验位移（只是"字母在表里"就放行）。
_D_POS = {'to': 'ch1.x.room_a', 'when_scene': 'ch1.x.room_b', 'when_door': 'D',
          '_original': {'door_letter': 'D', 'room_delta': -2}}
_D_WRONG = {'to': 'ch1.x.room_a', 'when_scene': 'ch1.x.room_b', 'when_door': 'D',
            '_original': {'door_letter': 'D', 'room_delta': 2}}
_D_NOFIT = {'to': 'ch1.x.room_a', 'when_scene': 'ch1.x.room_b', 'when_door': 'W',
            '_original': {'door_letter': 'W', 'room_delta': 2}}
#   ★ 第168轮改口径（只改措辞，断言一字未动）：W 门**不再是"证据不足"** —— 本轮已按
#     表驱动机制补收 88 条（`check125.D1` / `check168.B` 守）。它在这里被判红的原因是
#     **机制不同**：W 的落点由 `Alarm_2` 查表决定，**没有 `room_delta` 可言**，
#     把它写成位移边就是把"查表"当成"固定位移"（与 X 门同一条理由）。
check('C3a9 正/负控制：D 门 −2 通过、+2（第44轮的错误先验）判红、'
      'W 门写成位移边判红（W 是表驱动，没有位移可言）',
      _delta_bad(_D_POS) is None and _delta_bad(_D_WRONG) and _delta_bad(_D_NOFIT),
      repr((_delta_bad(_D_POS), _delta_bad(_D_WRONG), _delta_bad(_D_NOFIT))))
_D_N = sum(1 for r in (routes.get('routes') or [])
           if ((r.get('_original') or {}).get('door_letter') == 'D')
           and r.get('when_scene') not in _ORIGIN)
check('C3a10 ★ D 门确有样本（%d 条，第125轮新增）' % _D_N, _D_N >= 40,
      '实测 %d' % _D_N)

# C3b 规则只用了「已实证」的四种字母门 —— 不许悄悄混进 E/F/W/X/Y
#   ★ 第89轮：同理排除 desktop（它的 D/E/F/W/X 是**世界门**，属第89轮新契约，
#     不是"混进原作边的杂字母"）；第99轮 desktop 又添了 Y 门（Outertale）。
#   ★ 第105轮：OneShot 段**没有门字母**（`.get('door_letter')` 会是 None），
#     必须先按 kind 排除再 `sorted()` —— 否则混合 None/str 排序直接
#     `TypeError` 把整套件打死（本轮实测踩到）。判据意图不变：
#     凡"门位移机制"的边只能用 A/B/C。
#   ★★ 第122轮：再踩同一个坑的**第二形态** —— ut 的门有 110 条是**对象级**
#     （`when_src`，门对象不带字母 ⇒ `door_letter` 同样 None）。第105轮的修法
#     是"按 kind 排除"，这次排除不完（ut 有两种 kind，`ut_door_next` 带字母、
#     `ut_door_src` 不带）⇒ 改成**按有没有字母筛**：C3b 问的是"带了字母的
#     那些边用的是哪些字母"，不带字母的边压根不在它的论域里。
#     ⚠️ 光筛掉会留下**空集恒真**的洞 ⇒ 配 C3b1 非空闸（门字母边必须真有样本）。
#   ★★★ 第125轮：两处更新。
#     ① **允许集加 D**（−2 已实证，见 `_DOOR_DELTA` 注释）；E/F/W/Y 依旧不许 ——
#        ★ 第168轮补一句：W 的"不许"只指**位移段**（它没有位移可言）；W 门本身
#        本轮已按 `kind=delta_door_table` 正规收编 88 条，靠下面第 ② 条自然排除。
#     ② **`delta_door_table` 也要排除** —— X 门的字母不是"位移字母"，它没有
#        `room_delta` 可言（落点由 `Alarm_2` 的查表决定），不属于 C3b 的论域。
#        不排除就会把 'X' 算进来而误报（**判据要跟着机制分类走，不是跟着字母走**）。
#        X 门自有 C3a7/C3a8 守（五条自洽 + 五处负控制）。
#      ★ 第126轮：outertale 的两种 kind 也**不带字母**（`door_letter` 为 None）⇒ 一并排除。
_NON_LETTER_KINDS = (_KIND_ONESHOT, _KIND_TABLE, _KIND_OT_GUARD, _KIND_OT_SHIFT)
_LETTERS = sorted(set(
    v for v in ((r.get('_original') or {}).get('door_letter')
                for r in (routes.get('routes') or [])
                if r.get('when_scene') not in _ORIGIN
                and (r.get('_original') or {}).get('kind') not in _NON_LETTER_KINDS)
    if isinstance(v, str) and v))
check('C3b 原作**位移门**只用 A/B/C/D 四种已实证字母门（E/F/W/X/Y 一律不编位移边）',
      set(_LETTERS) <= set(_DOOR_DELTA), '实际字母=%s' % _LETTERS)
_LETTER_N = sum(1 for r in (routes.get('routes') or [])
                if r.get('when_scene') not in _ORIGIN
                and (r.get('_original') or {}).get('kind') not in _NON_LETTER_KINDS
                and isinstance((r.get('_original') or {}).get('door_letter'), str)
                and (r.get('_original') or {}).get('door_letter'))
check('C3b1 ★ C3b 的非空闸：带门字母的原作边确有样本（不是空集恒真）',
      _LETTER_N >= 100 and len(_LETTERS) >= 2, '样本=%d 字母=%s' % (_LETTER_N, _LETTERS))
#   ★ C3b2 负控制：往同一段里塞一条 `door_letter='Z'` 的假边，C3b 必须判红
#     —— 证明上面的"筛字母"没有把判据筛成恒真。
_Z_FAKE = {'when_scene': 'ch1.kris_room.kris_s_room',
           '_original': {'kind': 'door_shift', 'door_letter': 'Z'}}
_Z_LETTERS = sorted(set(
    v for v in ((r.get('_original') or {}).get('door_letter')
                for r in ([(routes.get('routes') or [])[0], _Z_FAKE]))
    if isinstance(v, str) and v)) if (routes.get('routes') or []) else []
check('C3b2 负控制：混入 door_letter="Z" 的边会被 C3b 判红（筛字母没筛掉鉴别力）',
      bool(_Z_LETTERS) and not (set(_Z_LETTERS) <= set(_DOOR_DELTA)),
      '实际字母=%s' % _Z_LETTERS)
# ★ C3c 第89轮新增：desktop 世界门的字母集**恰好**是 A~D（正控制），
#    证明 C3/C3b 的"排除"没有把 desktop 整段漏掉。
#    ★★★ 第109轮**推翻 9 扇**（用户口径「只有连接各个游戏也就是三角符文，oneshot，
#      ut的门，有个例外 niko 的家也在（这4个门挨着屏幕边框）」）⇒ 桌面只 A~D。
_desk_letters = sorted(set(
    (r.get('_original') or {}).get('door_letter')
    for r in (routes.get('routes') or []) if r.get('when_scene') == 'desktop'))
check('C3c ★ desktop 世界门字母 == A~D（4 扇：OneShot/Niko家/UT/Deltarune）',
      _desk_letters == ['A', 'B', 'C', 'D'],
      '实际=%s' % _desk_letters)

# --- C4：锚点 —— krisroom 的 doorA 必须落到 krishallway（第44轮实证的真值）---
#     这是「解析器输出必须先过已知真值锚点」在产品侧的固化。
_anchor_ctx = mk_ctx(chapter_id='ch1', scene_id='ch1.kris_room.kris_s_room')
_hit = sr.match(routes, _anchor_ctx)
check('C4 锚点：克里斯的房间（doorA）→ 克里斯的走廊',
      sr.route_target(_hit) == 'ch1.home.krishallway',
      'got=%r' % sr.route_target(_hit))

# C4b 反向锚点：krishallway 的 doorB(-1) 必须回到 krisroom
#     ★ 注意：krishallway 有**两个出口**（doorB 回卧房 / doorC 去浴室），
#     这是用户点名的「共同卡口」。不指定 door 时走 priority 最小者（字母序 B<C）； 
#     要精确走 B 就必须在 context 里给 door —— 这正是 when_door 的用途。
_hit_b = sr.match(routes, mk_ctx(chapter_id='ch1',
                                 scene_id='ch1.home.krishallway', door='B'))
check('C4b 反向锚点：克里斯的走廊（指定 door=B）→ 克里斯的房间（位移 -1 回退）',
      sr.route_target(_hit_b) == 'ch1.kris_room.kris_s_room',
      'got=%r' % sr.route_target(_hit_b))

# C4b2 —— ★第44轮新机制：共同卡口的两个出口都必须可达且互不串味
_hit_c = sr.match(routes, mk_ctx(chapter_id='ch1',
                                 scene_id='ch1.home.krishallway', door='C'))
check('C4b2 指定 door=C 时同一场景分流去另一个出口（torhouse）',
      sr.route_target(_hit_c) == 'ch1.home.torhouse',
      'got=%r' % sr.route_target(_hit_c))

# C4b3 —— 负控制：给了**不存在的门**时不许乱走（必须判不匹配 → 落兜底）
_hit_bad_door = sr.match(routes, mk_ctx(chapter_id='ch1',
                                       scene_id='ch1.home.krishallway',
                                       door='Z'))
check('C4b3 负控制：指定不存在的门 Z 时不命中任何出口规则',
      sr.route_target(_hit_bad_door) in (None, 'desktop'),
      'got=%r' % sr.route_target(_hit_bad_door))

# C4c 第三锚点：torhouse 现在有 A / D / X 三条出边
#   ★ 第125轮前这里只有 doorA（D 门被拒收、X 门没读代码）⇒ 注释写的是"1 条出边"。
#     现在三条都有：不指定 door 时仍走 priority 最小者（A=110 < D/X=5000+），
#     所以本条的期望值不变；变的是"它不再是唯一出口"这个事实。
_hit_c = sr.match(routes, mk_ctx(chapter_id='ch1', scene_id='ch1.home.torhouse'))
check('C4c 锚点：托丽尔家（doorA）有出边且不是兜底',
      sr.route_target(_hit_c) not in (None, 'desktop'),
      'got=%r' % sr.route_target(_hit_c))

# C5 覆盖度：不再是 2%（26 条手工链），而是覆盖绝大部分原作连接
_reached = set(r.get('to') for r in (routes.get('routes') or []))
check('C5 可达场景数 > 250（原作连接生成后应大幅超过旧的 20 个）',
      len(_reached) > 250, '可达=%d' % len(_reached))

# ===========================================================================
#  D. ★ 真实缺陷的回归锁（兜底不许压死剧情）
#
#  第44轮更新：v2 已**没有**「when_scene == '*'」的通配兜底路线（那是 v1 的写法）。
#  但**这条坑本身不过时** —— 它守的是「priority 是第一排序键、压过 score」这个
#  匹配语义，任何一版路由表都可能再犯。所以：
#    · D1/D2/D3 换成对**当前表**的真实结构性断言（不再找通配规则）；
#    · D4/D5 原样保留（合成坏写法 + 正控制）—— 这两条与数据版本无关，永远有效；
#    · D6/D7 保留留痕与语义断言。
# ===========================================================================
print()
print('=== D. 兜底不许压死剧情（真实缺陷回归锁）===')

# D1 —— ★ 换判据：当前表里**不许有** priority 小于 100 的规则。
#     第44轮生成器把规则排在 110~309；若有人手写一条 priority<100 的
#     "任意场景"规则，它会把后面 443 条全部挡死。这条把该风险钉住。
_low_prio = [r.get('to') for r in (routes.get('routes') or [])
             if isinstance(r.get('priority'), int) and r['priority'] < 100]
check('D1 不存在 priority < 100 的规则（防"压死式"兜底混入）',
      not _low_prio, '越界 %d 条: %s' % (len(_low_prio), _low_prio[:4]))

# D2 兜底本身走独立分支（_fallback），且目标已登记
_fb = routes.get('fallback')
check('D2 兜底走 _fallback 独立分支（不参与 priority 排序）',
      isinstance(_fb, dict) and isinstance(_fb.get('to'), str),
      'fallback=%r' % (_fb,))

# D3 —— ★ 换判据：行为级证明"剧情规则真的赢过兜底"。
#     站在 5 个原作连接起点上，match 必须返回**具体规则**而不是 desktop。
_wired = {}
for _r in (routes.get('routes') or []):
    _wired.setdefault(_r.get('when_scene'), _r['to'])
_d3_bad = []
for _sid in list(_wired.keys())[:5]:
    _e = _registered.get(_sid) or {}
    _h = sr.match(routes, mk_ctx(chapter_id=_e.get('chapter_id'), scene_id=_sid))
    if sr.route_target(_h) in (None, 'desktop'):
        _d3_bad.append(_sid)
check('D3 站在原作连接起点时命中的是具体剧情规则（不是兜底回桌面）',
      not _d3_bad, '落回兜底: %s' % _d3_bad)

# D4: 复现第一版的坏写法 —— 必须是"会被抓"的
_bad_v1 = [
    {'to': 'desktop', 'priority': 10, 'when_scene': '*'},
    {'to': 'ch1.field.field_great_door', 'priority': 110,
     'when_area': 'castle_town', 'when_chapter': 'ch1'},
]
_bad_v1_table = {'ok': True, 'routes': _bad_v1, 'fallback': None}
_hit_v1 = sr.match(_bad_v1_table,
                   mk_ctx(chapter_id='ch1', area_id='castle_town',
                          scene_id='ch1.castle_town.castle_town'))
check('D4 负控制：第一版坏写法（兜底 priority=10）确实会把剧情路线挡死',
      sr.route_target(_hit_v1) == 'desktop',
      'got=%r（应为 desktop，即"剧情路线被压死"）' % sr.route_target(_hit_v1))

# D5: 正向对照 —— 修好后（兜底 priority 大）同样的语境能走到剧情路线
_fixed_table = {'ok': True,
                'routes': [
                    {'to': 'desktop', 'priority': 900, 'when_scene': '*'},
                    {'to': 'ch1.field.field_great_door', 'priority': 110,
                     'when_area': 'castle_town', 'when_chapter': 'ch1'},
                ], 'fallback': None}
_hit_fixed = sr.match(_fixed_table,
                      mk_ctx(chapter_id='ch1', area_id='castle_town',
                             scene_id='ch1.castle_town.castle_town'))
check('D5 正控制：修好后同一语境走到剧情路线',
      sr.route_target(_hit_fixed) == 'ch1.field.field_great_door',
      'got=%r' % sr.route_target(_hit_fixed))

# D6: meta 里必须写明这条坑（留痕，防后人再踩）
_meta = io.open(os.path.join(_SCENES, '_routes.json'), 'r', encoding='utf-8').read()
check('D6 _routes.json 的 meta 写明「priority 压过 score」这条坑',
      'priority_beats_score' in _meta)

# D7 —— ★ 第44轮新增：机制必须写进 meta（否则后人不知道边是怎么来的）
check('D7 _routes.json 的 meta 写明门的下标位移机制与"不编边"口径',
      'mechanism' in _meta and 'coverage_policy' in _meta
      and 'obj_doorA' in _meta)

# ===========================================================================
#  E. 背景素材口径 —— 第37轮已由反编译补齐，故升级为真判据
#     （原 E3 是 check(..., True) 的恒真占位：当时素材确实还没到位。
#       恒真判据比不写还危险 —— 它看着像在守，其实什么都没守。）
# ===========================================================================
print()
print('=== E. 背景素材口径 ===')

# E1 —— ★ 第38轮换判据。旧判据「每个作品内场景都声明了 bg 路径」建立在
#     「场景只有 88 个、且第37轮已给每个都反编译出背景」之上。第38轮之后场景变
#     1,013 个，其中 926 个**原作本来就没有背景精灵**（实测 147 个房间里只有 40 层带
#     bg_sprite）⇒ 旧判据无法满足。**不编造"区域代表素材"来让它继续绿**：那是把
#     "我没有这张图"伪装成"就是这张图"，违反本项目「算不出 → None，绝不伪装」铁律。
#     新判据保留原强度（锚点必须有真 bg），并把"没有 bg"这件事变成**必须显式声明**。
_bg_missing_key, _bg_null_undeclared, _anchor_no_bg = [], [], []
_anchor_total = 0
for sid in sorted(_story_scenes.keys()):
    entry = _story_scenes[sid]
    scene = ss.load_scene(sid, _SCENES, entry=entry)
    if scene is None:
        _bg_missing_key.append(sid + '(加载失败)')
        continue
    raw = scene.raw or {}
    if 'bg' not in raw:
        _bg_missing_key.append(sid)
        continue
    if not scene.bg:
        if raw.get('bg_source') != 'none':
            _bg_null_undeclared.append(sid)
    if entry.get('file'):
        _anchor_total += 1
        if not scene.bg:
            _anchor_no_bg.append(sid)
check('E1a 每个场景条目都显式声明了 bg 键（null 也算「声明」）',
      not _bg_missing_key,
      '缺 %d: %s' % (len(_bg_missing_key), _bg_missing_key[:5]))
check('E1b 没有 bg 的场景必须显式声明 bg_source="none"',
      not _bg_null_undeclared,
      '未声明 %d: %s' % (len(_bg_null_undeclared), _bg_null_undeclared[:5]))
check('E1c 有独立文件的锚点场景全部有非空 bg（原 E1 的强度保留在锚点上）',
      _anchor_total > 0 and not _anchor_no_bg,
      '锚点 %d 个，其中没 bg 的 %d: %s'
      % (_anchor_total, len(_anchor_no_bg), _anchor_no_bg[:5]))

_bg_dir_ok = True
for sid in sorted(_story_scenes.keys()):
    scene = ss.load_scene(sid, _SCENES, entry=_story_scenes[sid])
    if scene and scene.bg and not scene.bg.startswith('bg/'):
        _bg_dir_ok = False
check('E2 bg 路径统一走 bg/ 子目录（约定文件名）', _bg_dir_ok)

# bg 文件在第37轮已由反编译补齐 —— 此处升级为真判据
_bg_base = os.path.join(_SCENES)


def _bg_health_pairs(pairs):
    """pairs=[(sid, abs_path)] -> (missing, not_png)。判据内核，正负控制共用。"""
    miss, bad = [], []
    for sid, fp in pairs:
        if not os.path.isfile(fp):
            miss.append(sid)
            continue
        with open(fp, 'rb') as fh:
            if fh.read(8) != b'\x89PNG\r\n\x1a\n':
                bad.append(sid)
    return miss, bad


_scan = []
for sid in sorted(_story_scenes.keys()):
    scene = ss.load_scene(sid, _SCENES, entry=_story_scenes[sid])
    if scene and scene.bg:
        _scan.append((sid, os.path.join(_bg_base, scene.bg)))
_miss, _notpng = _bg_health_pairs(_scan)
check('E3 每个场景声明的 bg 都指向真实存在的 PNG（第37轮素材已反编译就位）',
      (not _miss) and (not _notpng) and len(_scan) > 0,
      '扫描 %d 个；缺失 %d %s；非PNG %d %s'
      % (len(_scan), len(_miss), _miss[:4], len(_notpng), _notpng[:4]))

_neg1, _ = _bg_health_pairs([('bogus', os.path.join(_bg_base, 'bg', '__no_such__.png'))])
check('E3b 负控制：判据抓得住"bg 文件不存在"（有鉴别力）',
      _neg1 == ['bogus'], 'got=%r' % _neg1)

_, _neg2 = _bg_health_pairs([('json', os.path.join(_SCENES, '_index.json'))])
check('E3c 负控制：判据抓得住"文件存在但不是 PNG"',
      _neg2 == ['json'], 'got=%r' % _neg2)

# resolve_asset_path 对 bg 走 scene_dir 口径
_p = ss.resolve_asset_path('bg/x.png', 'bg', _SCENES)
check('E4 bg 走 scene_dir 路径口径（不是仓库根）',
      _p is not None and _p.replace('/', '\\').endswith('scenes\\bg\\x.png'),
      repr(_p))

# ===========================================================================
#  汇总
# ===========================================================================
print()
print('=' * 72)
print('第三十六轮场景路线回归锁：PASS=%d FAIL=%d' % (PASS, FAIL))
if FAILED:
    print('失败项：')
    for f in FAILED:
        print('  - %s' % f)
print('=' * 72)

sys.exit(1 if FAIL else 0)
