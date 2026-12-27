# -*- coding: utf-8 -*-
"""可交互物分类与接线 —— 把场景 `objects` 里的原件名**分类**并接上 `Interactable` 协议。

回答用户这条需求（第 48 轮）
----------------------------
    「对于里面可互动的道具也要做到可以互动，当然，道具效果不可带出当前章节的场景，……」

本模块负责其中两件事：
  · **分类**：`objects[].src`（原作对象名）→ 一份可交互物定义（哪一类、要不要上锁、给不给东西）
  · **接线**：转成 `companion.Interactable` 子类实例，挂到 `InteractBus` 上

零依赖纪律
----------
本模块**只 import 标准库 + `companion`**（`companion` 本身就是零依赖 L1，见其 docstring）。
**禁 import Qt、禁 import 其它项目内模块** —— 与 companion / item_system 同源理由
（`main.py` import 期建控制器，回头 import 会接上初始化环）。

★ 数据现状（**第68轮已补采；先看这段再动手**）
------------------------------------------------
第48轮这里登记过一个缺口：`obj_readable` / 宝箱 / 拾取 / 招牌 / 可调查家具
**一件实例都没有**。第68轮补上了，根因有**三个 —— 只修一个都不够**：

  1. **普查没采**：第42轮 `inst42.csx` 的关键词表里没有
     `readable / sign / chest / treasure / pickup / interactable / desk …`
     ⇒ 这些类的实例**从未被导出**（不是"采了没收"，是"根本没采"）。
     第68轮 `inst68.csx` 把关键词扩到 14+13 个，五章实例 5,523 → **6,889**。
  2. **对象表只有 ch1 的**：第44轮生成器拿 **ch1 的 353 个对象**去匹配**全五章**的实例，
     ch2~5 独有的对象名查不到 sprite 一律丢弃。实证：`obj_board_pickup` 只在
     `chapter3_objmap43.txt` 里 ⇒ 它虽被采到、素材也搬了，却**永远进不了 objects**。
     第68轮改为**按章取表**（ch1 仍用 `objmap43.txt`，故 ch1 不漂移）。
  3. **sprite 不在仓库**：`object()` 有一条"无素材跳过"⇒ sprite 没进
     `assets/scenes/objs/` 就等于不存在。第68轮一并搬了该类用到的 12 个 sprite。

★ 现在真正能互动的（分类 → 实现）
-----------------------------------
| 分类 | 实现类 | 行为出处 |
|---|---|---|
| `savepoint` | `SavePointProp` | `obj_savepoint_Other_10`：按 `room` 给台词 + **全队回满 HP** |
| `fountain` | `FountainProp` | 暗之泉（产品第一站 = `ch1.room_town_north`，见 §43.6） |
| `pickup` | `PickupProp` | 落点表驱动（`assets/items/pickups.json`）；**没有表就如实不建物** |
| `readable` / `sign` | `ReadableProp` | ★ 第117轮：**原作正文**（`_readable_text.json`）；查不到才回落产品口径兜底 |
| `chest` / `interactable` / `furniture` | `InspectProp` | 同上；第68轮新增（此前落进 `else` 被静默丢弃） |
| `door` | —— | 交回**路由层**（`classify` 标 `handled_by='scene_routing'`） |
"""
import collections
import inspect
import json
import logging


def _pet_logger_name(_name):
    """把模块 `__name__` 映射到 `ralsei_pet.` 命名空间下的名字。

    ★ 为什么需要它（第75轮实测）：一批模块历史上用**扁平导入**取日志器
      （`try: from logger_utils import get_logger / except ImportError: 降级`）。
      当 main.py 以**包形式**加载（`from modules.x import ...`）时，
      模块内 `from logger_utils import ...` 必然 ImportError ⇒ 静默走降级
      ⇒ 拿到**裸 logger**（`modules.xxx`）⇒ 两个后果：
        ① 不在 `ralsei_pet` 树下 ⇒ 挂在根上的**文件 handler 收不到**；
        ② 没有祖先 `setLevel(INFO)` ⇒ 有效级别退回 **30 (WARNING)** ⇒ INFO 全丢。
      表现就是"故障查不到"、"日志里零故障记录"。

    ★ 为什么用标准库字符串运算而不是 import `logger_utils`：
      `logging` 是**进程级全局注册表** —— 只要名字拼对，拿到的就是同一个对象。
      所以本函数**一行项目 import 都不需要**，从而不违反纯数据层的
      「零依赖 / 白名单」契约（`scene_render` 顶层 import ⊆ logging、
      `team_hp` 禁 `from modules`、`soul_overlay` 不拖业务模块 … 那几条闸）。
    """
    if not _name or _name == '__main__':
        return 'ralsei_pet.main'
    if _name.startswith('ralsei_pet.'):
        return _name
    if _name.startswith('modules.'):
        return 'ralsei_pet.' + _name
    return 'ralsei_pet.' + _name

import os

from companion import Interactable

_log = logging.getLogger(_pet_logger_name(__name__))

# ===========================================================================
#  分类表
# ===========================================================================

#: 分类 → 中文名（报告/日志用）。
KIND_LABEL = {
    'savepoint': '存档点',
    'fountain': '暗之泉',
    'door': '门',
    'readable': '可读物',
    'sign': '招牌',
    'interactable': '可交互物',
    'chest': '宝箱',
    'pickup': '拾取物',
    'furniture': '可调查家具',
    'cutscene': '演出触发器',
    'elevator': '电梯',
}

#: ★ 原件名 → 分类登记表。`in_data` = 我们的场景数据里**到底有没有**这个类。
#: 没数据的一律写 `gap`，说明缺在哪一步（别让读者以为是漏写）。
PROP_CLASSES = {
    # ---- 有数据：本轮可互动 -------------------------------------------------
    'obj_savepoint': {'kind': 'savepoint', 'in_data': True},
    'obj_ch2_room_city_savepoint': {'kind': 'savepoint', 'in_data': True},
    'obj_dw_church_savepoint': {'kind': 'savepoint', 'in_data': True},
    'obj_dw_churchb_savepoint': {'kind': 'savepoint', 'in_data': True},
    'obj_dw_churchc_savepoint': {'kind': 'savepoint', 'in_data': True},
    'obj_dw_churchc_savepoint_judgmentbell': {'kind': 'savepoint', 'in_data': True},

    'obj_darkfountain': {'kind': 'fountain', 'in_data': True},
    # ★★★ 第186轮：`obj_fountainkris` 从 `fountain` 改判成 `door`。
    #   为什么：全 147 间房里它**只出现在 `room_cc_fountain`**（本章末的暗泉房），
    #   而原作那里它**不是可以进去的泉**，是**闭泉演出的触发器** ——
    #   `obj_fountainkris_Step_0` 的 `con == 12` 会 `instance_create(..., obj_darkfountain_event)`，
    #   那个对象的 Draw 在 `t >= 650` 时 `scr_become_light()` 并
    #   `room_goto(room_school_unusedroom)`（回光世界）。落成"泉"会让宠物被送去
    #   `FOUNTAIN_TARGET`（城堡镇）—— 那是产品的通用玩法，不是这一间的原作行为。
    #   ★ 同房的 `obj_darkfountain` **保持 fountain**（通用"点泉"玩法不受影响）。
    'obj_fountainkris': {'kind': 'door', 'in_data': True},
    'obj_fountainkris_ch2_sideb': {'kind': 'fountain', 'in_data': True},
    'obj_ch4_DCA12_darkfountain': {'kind': 'fountain', 'in_data': True},
    'obj_ch5_DW45_fountain': {'kind': 'fountain', 'in_data': True},
    'obj_dw_churchb_fountain': {'kind': 'fountain', 'in_data': True},
    'obj_dw_post_fountain_close': {'kind': 'fountain', 'in_data': True},

    'obj_shortcut_door': {'kind': 'door', 'in_data': True},
    'obj_darkdoor': {'kind': 'door', 'in_data': True},
    'obj_darkdoorevent': {'kind': 'door', 'in_data': True},
    # ★★★ 第186轮：`obj_lancerslideevent`（`room_dark_chase2` 的滑行过场）。
    #   原作它是**过场触发器**：`if (slidetimer == 540) room_goto_next()`。
    #   落到我们这儿它就是一扇"站上去 → 换房"的门（本项目的门 = 换房入口，
    #   不区分原作叫 door 还是 event）。不登记的话它是 `cutscene` 类，
    #   `build_props` 会直接跳过 ⇒ 那间房永远出不去。
    'obj_lancerslideevent': {'kind': 'door', 'in_data': True},
    # ★★★ 第225轮：Outertale 电梯（`ut.rooms.room_area1` ↔ `outertale.wastelands.w_start`）。
    #   它不是"门"：按 E 之后要先播 74800ms 的乘坐动画（`elevator_ride.plan_ride`）
    #   再换房 ⇒ 单开一类 `elevator`（`ElevatorProp`，宿主注入 `on_ride`）。
    #   ★ 数据侧是**虚拟物件**（`_routes.json` 的 `elevator_link` 两条）——
    #     UT 的 `objects` 被 `check_objs121` 全量复算钉死，不能往里加东西。
    'obj_elevator': {'kind': 'elevator', 'in_data': True},

    # ---- 第68轮实例补采后**已有实例**的类（判据 = 产物里真有条数，见 verify_items68）----
    #   不再标 `gap`：缺口已经补上，留着旧说明就是"假话"（比没有注释更糟）。
    'obj_readable_room1': {'kind': 'readable', 'in_data': True},
    'obj_npc_sign': {'kind': 'sign', 'in_data': True},
    'obj_treasure_room': {'kind': 'chest', 'in_data': True},
    'obj_schooldesk': {'kind': 'furniture', 'in_data': True},
    'obj_alphysdesk': {'kind': 'furniture', 'in_data': True},
    'obj_board_pickup': {'kind': 'pickup', 'in_data': True},
    'obj_bug_treasure_chest': {'kind': 'chest', 'in_data': True},

    # ---- 仍是缺口：登记在册，但第68轮全量普查 + 产物里 **0 条实例** ----
    #   措辞写清"缺的是什么"：不是"没采"，而是"数据里这个名字就没有房间在用"。
    'obj_readable': {'kind': 'readable', 'in_data': False,
                     'gap': '第68轮普查已覆盖 readable 键，但 ch1~5 实例里 0 条'
                            '（spr_interactable 已进 objs/，有房间用它即可用）'},
    'obj_board_readable': {'kind': 'readable', 'in_data': False,
                           'gap': 'ch3 棋盘章专用，普查里 0 条实例'},
    'obj_interactable': {'kind': 'interactable', 'in_data': False,
                         'gap': 'objmap43 里该对象 `spr=` 为空（运行时才给图）⇒ 不可绘制、进不了 objects'},
    'obj_interactablesolid': {'kind': 'interactable', 'in_data': False,
                              'gap': '同上；且普查里 0 条实例'},
    'obj_board_interactable': {'kind': 'interactable', 'in_data': False,
                               'gap': 'ch3 棋盘章，0 条实例'},
    'obj_board_heal_pickup': {'kind': 'pickup', 'in_data': False,
                              'gap': 'ch3 棋盘章，0 条实例'},
    # ★ 下面两条是第68轮**对账判据抓出来的**：第48轮把它们标成 `in_data=True`
    #   （依据是"第42轮普查收录了该类"），但产物里 0 条 —— 因为"普查收录"≠"能进产物"。
    'obj_darkfountain_event': {'kind': 'fountain', 'in_data': False,
                               'gap': '第68轮全量普查里 0 条实例（对象存在，但没有房间在用）'},
    'obj_ch2_scene25_fountain': {'kind': 'fountain', 'in_data': False,
                                 'gap': '对象表里该对象的 `spr=` 为空（运行时才给图）'
                                        '⇒ 不可绘制、进不了 objects'},
}

#: 前缀兜底：按名字前缀归类（用于登记表没写、但语义显然的名字）。
_PREFIX_RULES = (
    ('obj_', ('door',), 'door'),
    ('obj_', ('savepoint',), 'savepoint'),
    ('obj_', ('fountain',), 'fountain'),
    ('obj_', ('readable',), 'readable'),
    ('obj_', ('sign',), 'sign'),
    ('obj_', ('chest', 'treasure'), 'chest'),
    ('obj_', ('pickup',), 'pickup'),
    ('obj_', ('cutscene', 'event'), 'cutscene'),
)

#: 不参与交互的分类 —— 建可交互物时要跳过（标记点是落点、不是可交互物）。
NON_INTERACTIVE_KINDS = frozenset({'marker'})


def classify(src):
    """原作对象名 → `{'kind':..., 'in_data':..., 'gap':...}`；认不出来返回 `None`。

    **不猜**：认不出来就是 `None`（同 companion 的"找不到就是不找到"）。
    """
    if not src or not isinstance(src, str):
        return None
    rec = PROP_CLASSES.get(src)
    if rec is not None:
        return dict(rec)
    low = src.lower()
    if 'marker' in low:
        return {'kind': 'marker', 'in_data': True}
    # ★ 门：**有数据**，但归**路由层**处理（`scene_routing` / `follow_route`）。
    #   不标成"数据缺口"——那会把"已实现"说成"没做"。
    if 'door' in low:
        return {'kind': 'door', 'in_data': True, 'handled_by': 'scene_routing'}
    for _, keys, kind in _PREFIX_RULES:
        if any(k in low for k in keys):
            # ★ `in_data=None` **不等于**"缺数据"：它的意思是"这类名我们**没逐个登记**，
            #   只是按名字前缀归了类"。产物里可能真有条数（如 `obj_cybercity_bg_sign`）。
            #   标 `False` 会让 `data_gaps()` 把**已经落地的物件**误报成缺口
            #   —— 那与"如实"这条原则一样有害（是反向的不如实）。
            return {'kind': kind, 'in_data': None, 'unregistered': True}
    return None


def is_interactive(src):
    """这个原件名是不是"该能互动"的东西（含数据缺口类）。"""
    rec = classify(src)
    return bool(rec) and rec['kind'] not in NON_INTERACTIVE_KINDS and rec['kind'] != 'cutscene'


def data_gaps():
    """列出"机制就位但数据缺席"的分类（报告用）。

    ★ 只统计 `PROP_CLASSES` 里**显式 `in_data=False`** 的登记项 ——
      那才是"我们点名要的类，普查里一条都没有"。
      按名字前缀兜底归类（`in_data=None`）**不算缺口**：那些类没逐个登记，
      但产物里很可能真有条数（如招牌类），把它们列成缺口＝另一种不如实。
    """
    seen = {}
    for name, rec in sorted(PROP_CLASSES.items()):
        if rec.get('in_data') is False:
            seen.setdefault(rec['kind'], []).append(name)
    return seen


# ===========================================================================
#  可交互物实现
# ===========================================================================

#: ★ 「产品口径」台词 —— 原作 `obj_savepoint_Other_10` 的**结构**是"按 room 给不同台词"，
#: 但**文本在外部语言包里**（`lang_zh_names.json`），本项目拿不到（见取证 §2.3）。
#: ⇒ 这里写一句产品自定文案，并保留"按房间覆盖"的钩子（`overrides`）。
SAVEPOINT_TEXT = '* 存档点。光芒笼罩下来——伤口全都愈合了。'

#: ★ 照抄 `obj_savepoint_Other_10` 的 `room == ` 分支结构，按 (章节, 原作房间 id) 覆盖台词。
#: 目前**只有结构、没有原文** ⇒ 留空字典；填的时候键 = (chapter, original_room_id)。
SAVEPOINT_TEXTS = {}

FOUNTAIN_TEXT = '* 暗之泉。深不见底的黑色在缓慢地流动。'

JUNKED_TEXT = '它已经变成垃圾团里的东西了。'


class PropInteractable(Interactable):
    """所有场景可交互物的基类：带 `src`（原作对象名）与 `kind`（分类）。"""

    def __init__(self, key, src, kind, bus=None):
        Interactable.__init__(self, key, bus=bus)
        self.src = src
        self.kind = kind

    def describe(self):
        return '%s(%s)' % (KIND_LABEL.get(self.kind, self.kind), self.src)


class SavePointProp(PropInteractable):
    """存档点 —— ★ 照抄 `obj_savepoint_Other_10` 的两件事：

    1. **按房间给不同台词**（原作 `if (room == room_xxx)`；我们用 `SAVEPOINT_TEXTS` 覆盖，
       没覆盖就用 `SAVEPOINT_TEXT`）；
    2. **全队回满 HP**（原作 `for (i=0;i<4;i++) if (hp[i] < maxhp[i]) hp[i] = maxhp[i];`）。

    `present(text, actor)` / `heal_all()` 由接线层注入（本层不碰 UI、不碰队伍数值）。
    """

    def __init__(self, key, src='obj_savepoint', chapter=None, original_room_id=None,
                 present=None, heal_all=None, bus=None):
        PropInteractable.__init__(self, key, src, 'savepoint', bus=bus)
        self.chapter = chapter
        self.original_room_id = original_room_id
        self.present = present
        self.heal_all = heal_all
        self.talked = 0          #: 对应原作 `talked += 1`

    def line(self):
        return SAVEPOINT_TEXTS.get((self.chapter, self.original_room_id), SAVEPOINT_TEXT)

    def on_interact(self, actor=None):
        self.talked += 1
        if self.heal_all is not None:
            try:
                self.heal_all()
            except Exception:
                _log.exception('存档点回血失败（key=%s）', self.key)
        if self.present is None:
            _log.warning('存档点 %s 没接 present ⇒ 如实返回"没发生"', self.key)
            return False
        self.dialog = self.present(self.line(), actor)
        return bool(self.dialog)


class FountainProp(PropInteractable):
    """暗之泉 —— 交互即"进入泉"（产品第一站 = `ch1.room_town_north`，见 §43.6）。

    `on_enter(scene_id)` 由接线层注入；返回 False 表示"没去成"（**不静默成功**）。
    """

    def __init__(self, key, src='obj_darkfountain', target_scene=None,
                 on_enter=None, present=None, bus=None):
        PropInteractable.__init__(self, key, src, 'fountain', bus=bus)
        self.target_scene = target_scene
        self.on_enter = on_enter
        self.present = present

    def on_interact(self, actor=None):
        if self.on_enter is not None:
            ok = bool(self.on_enter(self.target_scene))
            if not ok:
                _log.warning('暗之泉 %s 未能进入 %s ⇒ 如实返回"没发生"',
                             self.key, self.target_scene)
                return False
            return True
        # 没接"进入"回调时退化成一句描述 —— 至少是可交互的，而不是死的。
        if self.present is None:
            return False
        self.dialog = self.present(FOUNTAIN_TEXT, actor)
        return bool(self.dialog)


class PickupProp(PropInteractable):
    """拾取物 —— 捡起地上的道具放进背包。

    ⚠️ **落点是产品口径**：原作"哪间房地上有什么"要靠实例普查里的 chest/pickup 类，
    而那个类**不在**我们的普查里（见模块 docstring）。所以落点从
    `assets/items/pickups.json` 读，文件里逐条写明 `source`（"产品自定" 或 "原作房间 id"）。
    """

    def __init__(self, key, item_id, world, inventory=None, present=None,
                 src='obj_board_pickup', bus=None):
        PropInteractable.__init__(self, key, src, 'pickup', bus=bus)
        self.item_id = int(item_id)
        self.world = world
        self.inventory = inventory
        self.present = present
        self.taken = False

    def on_interact(self, actor=None):
        if self.taken:
            return False
        if self.inventory is None:
            _log.warning('拾取物 %s 没接 inventory ⇒ 如实返回"没发生"', self.key)
            return False
        ok, idx = self.inventory.pick_up(self.item_id, world=self.world)
        if not ok:
            if self.present is not None:
                self.dialog = self.present('* 背包已经满了。', actor)
                return bool(self.dialog)
            return False
        self.taken = True
        item = self.inventory.catalog.get(self.inventory.chapter, self.world, self.item_id)
        if self.present is not None:
            self.dialog = self.present('* 你捡到了「%s」。' % item.display_name, actor)
            return bool(self.dialog)
        return True


class ReadableProp(PropInteractable):
    """可读物 / 招牌 —— 第68轮补采后**已有实例**（`obj_readable_room1` 856 条 /
    `obj_npc_sign` 81 条等）。

    ★ 第117轮：台词**接上原作正文**（`assets/scenes/_readable_text.json`，
      按 `(场景, 对象)` 索引；键由房间决定，见 `load_readable_text` 的说明）。
      查不到时仍走 `READABLE_TEXT` 的兜底台词 —— 兜底那句说的是"字迹模糊"，
      **不假装读懂了原作**。
    """

    def __init__(self, key, text, src='obj_readable', kind='readable', present=None, bus=None):
        # ★ `kind` 默认 `'readable'` ⇒ **不传该参的既有调用行为完全不变**（纯增量）。
        #   第68轮起 `build_props` 把真实 kind（`readable` / `sign`）传进来 ——
        #   否则招牌类物件的 `describe()` 会自称"可读物"（张冠李戴）。
        PropInteractable.__init__(self, key, src, kind, bus=bus)
        self.text = text
        self.present = present

    def on_interact(self, actor=None):
        if self.present is None:
            return False
        self.dialog = self.present(self.text, actor)
        return bool(self.dialog)


#: 「调查类」kind —— 宝箱 / 通用可交互物 / 可调查家具。这三类在原件里的差别
#: **只在实例自带的事件脚本**里（开箱逻辑、家具的台词都存在实例变量），
#: 而实例级脚本**不进我们的数据**（第44轮 objects 只蒸馏了 pos/sprite/src）
#: ⇒ 统一为"调查后给一句描述"，台词按 kind 分流，**不假装**给出了原作文本。
INSPECT_KINDS = frozenset({'chest', 'interactable', 'furniture'})

#: ★ 产品口径台词（原文在外部语言包，拿不到；同 §49.2 的取证）。
INSPECT_TEXT = {
    'chest': '* 一个箱子。盖子扣得很紧——里面像是空的。',
    'interactable': '* 这里似乎有什么东西，但看不出门道。',
    'furniture': '* 一件家具。看起来没什么特别的。',
}


class InspectProp(PropInteractable):
    """「调查类」物件（宝箱 / 可交互物 / 家具）—— 说清"这里有什么"，而不是干瘪的"什么都没有"。

    `present(text, actor)` 由接线层注入；**没注入 ⇒ 如实返回 False**（同其它 Prop 的纪律：
    宁可"看上去不能点"，也不要"点了没反应"）。
    """

    def __init__(self, key, kind, src=None, text=None, present=None, bus=None):
        PropInteractable.__init__(self, key, src or ('obj_%s' % kind), kind, bus=bus)
        if text is not None:
            self.text = text
        else:
            self.text = INSPECT_TEXT.get(kind, INSPECT_TEXT['interactable'])
        self.present = present

    def on_interact(self, actor=None):
        if self.present is None:
            _log.warning('调查物 %s 没接 present ⇒ 如实返回"没发生"', self.key)
            return False
        self.dialog = self.present(self.text, actor)
        return bool(self.dialog)


# ===========================================================================
#  工厂：场景 → 可交互物列表
# ===========================================================================

def build_props(scene, chapter, world, present=None, heal_all=None,
                on_enter=None, inventory=None, bus=None, pickups=None,
                routes=None, on_egg=None, egg_gate=None, readables=None,
                door_overrides=None, prev=None, on_ride=None):
    """把一个场景的 `objects` 变成可交互物列表。

    参数
    ----
    scene : dict | object
        场景数据（`{'objects': [...]}` 或带 `.objects` 的对象）。
    chapter, world : str
    present(text, actor) -> handle
        UI 注入：弹一句话，返回"对话句柄"。**没注入 ⇒ 可交互物会如实拒绝交互**
        （这是刻意的：宁可"看上去不能点"，也不要"点了没反应"）。
    heal_all : callable
        存档点用：全队回满 HP。
    on_enter : callable(scene_id) -> bool
        暗之泉 / **门**用：切到目标场景。
    inventory : item_system.Inventory
        拾取物用。
    pickups : dict
        `{scene_id: [item_id, ...]}` —— 产品口径的落点表。
    routes : dict | list
        ★ 第76轮：路由表（`scene_routing.load_routes()` 的结果）。给了它
        才会构建**门**（`obj_doorA~F`）—— 因为门的目标只能从路由表查。
        不给 / 为空 ⇒ 门仍不进列表（保持既有行为，**零行为变化**）。
    on_egg : callable(prop) -> bool
        ★★★ 第111轮 #47：**Niko 的家彩蛋**（`desktop` 的 `B` 门）专用。
        它与路由表无关 —— 那扇门**没有**目标场景，交互走这里
        （三连确认 + 爆炸特效 + 永远进不去）。不给 ⇒ 该门不建（**不造假门**）。
    egg_gate : callable(actor) -> (bool, str)
        ★★★ 第112轮：Niko 的家**准入门槛**（注入式）。宿主 `main.py` 传
        `niko_home.can_enter` —— 本模块是零依赖 L1，`G1` 硬闸禁止 import
        项目内模块，所以**只能注入**。不给 ⇒ 该门放行（等价旧行为）。
    readables : dict
        ★ 第117轮：`load_readable_text()` 的结果（`{scene_id: {obj: 正文}}`）。
        给了 ⇒ 可读物用**原作正文**；没给 / 查不到 ⇒ 沿用 `READABLE_TEXT` 兜底
        （**不造假、也不崩**）。
    door_overrides : dict
        ★★★ 第184轮：**门控**算出的一层覆盖表 `{门字母: 目标场景}`。宿主
        （`main._rebuild_item_props`）先用 `scene_routing.gate_for/gate_target`
        求出"这一扇门此刻该走哪一支"，再把结果当纯数据传进来 —— 本模块零依赖，
        不许自己读 `plot_mark`（见 `route_for_door` docstring 末段）。
        **不给 ⇒ 与第183轮之前逐字相同**（门的目标仍然只由路由表 priority 决定）。
    prev : str
        ★★★ 第186轮：**来路**（上一个场景 id），交给 `route_for_door` 消歧。
        只有带 `when_prev` 的规则看它；不给 ⇒ 那些规则不参与，行为与之前逐字相同。
    on_ride : callable(target_scene, direction) -> bool
        ★★★ 第225轮：**电梯**用（`elevator_link` 边 → `ElevatorProp`）。
        宿主 `main._elevator_ride_start` 接它：启动 74800ms 乘坐动画，动画结束才换房。
        不给 ⇒ 电梯不建（**不造假电梯**）。

    ★ `key` 的构造规则：`<scene_id>#<objects下标>`。
      为什么不用 `src`：同一个房间里可能有 **多个** 同名对象（例如两个 `obj_savepoint`），
      用 `src` 会撞 key（`InteractBus` 是进程级单例，撞 key 会导致两个物件变成同一个）。
    """
    objs = scene.get('objects') if isinstance(scene, dict) else getattr(scene, 'objects', None)
    sid = scene.get('scene_id') if isinstance(scene, dict) else getattr(scene, 'scene_id', None)
    room_id = scene.get('original_room_id') if isinstance(scene, dict) \
        else getattr(scene, 'original_room_id', None)
    objs = objs or []

    out = []

    for i, o in enumerate(objs):
        if not isinstance(o, dict):
            continue
        src = o.get('src')
        rec = classify(src)
        if rec is None or rec['kind'] in NON_INTERACTIVE_KINDS:
            continue
        key = '%s#%d' % (sid or 'scene', i)
        kind = rec['kind']
        if kind == 'savepoint':
            out.append(SavePointProp(key, src=src, chapter=chapter,
                                     original_room_id=room_id,
                                     present=present, heal_all=heal_all, bus=bus))
        elif kind == 'fountain':
            out.append(FountainProp(key, src=src, target_scene=FOUNTAIN_TARGET,
                                    on_enter=on_enter, present=present, bus=bus))
        elif kind == 'pickup':
            for item_id in (pickups or {}).get(sid, ()):
                out.append(PickupProp('%s@%s' % (key, item_id), item_id, world,
                                      inventory=inventory, present=present, bus=bus))
        elif kind in ('readable', 'sign'):
            # ★ 第117轮：先查原作正文（`_readable_text.json`，按 (场景, 对象) 定位），
            #   查不到才用兜底台词。**兜底不等于造文本** —— 兜底那句明确说的是
            #   "字迹模糊"，不会假装读懂了原作。
            rtext = None
            if readables:
                rtext = (readables.get(str(sid)) or {}).get(src)
            out.append(ReadableProp(key, rtext or READABLE_TEXT.get(src, READABLE_TEXT['_default']),
                                    src=src, kind=kind, present=present, bus=bus))
        elif kind in INSPECT_KINDS:
            # ★ 第68轮：宝箱 / 通用可交互物 / 可调查家具 —— 普查与产物里**已有实例**，
            #   不能再落进 else 被静默丢弃（否则就是"补采了数据、却没实现交互"）。
            out.append(InspectProp(key, kind, src=src, present=present, bus=bus))
        elif kind == 'door':
            # ★★ 第76轮 R0-2：门**终于进列表了**。
            #   此前这里落进 else 被 `continue` 丢弃 —— 分类器明明标了
            #   `handled_by='scene_routing'`，但没有任何人把它交出去，
            #   于是"站在门前按 E 没反应"。这就是 A1 差的那一层。
            #   ★ 三个前置条件缺一不可，缺了就不建门（**不建假的**）：
            #     · 门名带字母（`obj_doorA~F`）—— 特殊门（`obj_darkdoor`）走事件脚本；
            #     · 路由表可用 —— 门的目标只能从表里查，没表就无从知道"通向哪"；
            #     · 查得到目标 —— 查不到 ⇒ 不建（而不是建一扇推不开的门）。
            letter = door_letter_of(src)
            # ★★ 第122轮：原来这里是 `if letter else None` —— ut 的门**不带字母**
            #   （`obj_door_ruins13` 这种），于是查表这一步根本不会被调用 ⇒ 1,299 个
            #   门实例一个都建不出来，而且**连日志都没有**（最后那个分支也要求
            #   `letter`）。现在两路都查：对象级（`when_src`）优先，其次字母级。
            #   ★★ 第170轮：把**这扇门实例的坐标**传下去 —— 同场景多扇同字母门
            #      （如 `town_mid` 的三扇 W 门）靠它各去各处；单门场景不传也无所谓，
            #      `_pick_by_pos` 要求候选 ≥2 才会生效。
            tgt = route_for_door(routes, sid, letter, src=src, pos=o.get('pos'),
                                 prev=prev)
            # ★★★ 第184轮：门控覆盖（由宿主算好传下来的一张 `{字母: 目标}`）。
            #   ★ 放在查表**之后**、彩蛋判断**之前** —— 彩蛋门（Niko 的家）必须
            #     仍然永远进不去，任何覆盖都不许把它顶掉。
            #   ★ 覆盖不看 `tgt` 是否为空：门控表本身就是"这扇门此刻该去哪"的
            #     权威（它给的 to_when_* 由判据钉住"必须是真实场景"）。
            if isinstance(letter, str) and letter and isinstance(door_overrides, dict):
                _ov = door_overrides.get(letter)
                if isinstance(_ov, str) and _ov:
                    tgt = _ov
            # ★★★ 第111轮 #47：Niko 的家 = 永远进不去的彩蛋（须在普通分支之前判）。
            #   ★ 与普通门同款契约：**前置条件缺一不可，缺了就不建**（不造假门）。
            #     彩蛋门的"前置条件"是 `on_egg` —— 没它就没法执行三连确认，
            #     建出来只会是一扇"点了没反应"的假门。
            #   ★★ **必须 `if/elif` 且把彩蛋判断放在最前**：这扇门在 `_routes.json`
            #     里**故意没有**条目（它没有目标场景），所以正常情况走不到下面；
            #     但万一将来有人给它补了路由，也必须**仍然**走彩蛋而不是去切场景
            #     （用户口径「永远进不去」）——否则就是埋雷。
            if letter and (sid, letter) == NIKO_HOME_EGG_DOOR:
                if on_egg is not None:
                    out.append(NikoHomeDoorProp(key, src=src,
                                                egg_texts=NIKO_HOME_EGG_TEXT,
                                                on_egg=on_egg, gate=egg_gate,
                                                present=present, bus=bus))
                else:
                    _log.info('Niko 的家门 %s 没接 on_egg ⇒ 不建（不造假门）', src)
            elif tgt:
                out.append(DoorProp(key, src=src, door_letter=letter,
                                    target_scene=tgt, on_enter=on_enter,
                                    present=present, bus=bus))
            elif letter or src:
                _log.info('门 %s（字母 %s）在场景 %s 查不到路由 ⇒ 不建（不造假门）',
                          src, letter, sid)
        else:
            # 仍不在这里实现的：
            #   `cutscene`—— 演出触发器，不是玩家点的物件
            #   `pickup`  —— 有自己的分支；**没有落点表就如实不建物**（见 PickupProp docstring）
            continue
    # ★★★ 第222轮（X3-A）：OneShot 传送边（事件格）→ **虚拟门**（trigger 0/1/2 建门；
    #   trigger=3 进房自动不建门，由宿主在"纯自动房"到达时续走）。
    #   只认 `_original.kind == 'oneshot_transfer'` 的边 ⇒ Deltarune 场景**零影响**。
    out.extend(build_oneshot_doors(scene, routes, on_enter=on_enter,
                                   present=present, bus=bus))
    # ★★★ 第225轮：UTY 内部边（`uty_doorway`）+ UT↔UTY 对接（`uty_link`）→ 虚拟门。
    #   只认这两种 `_original.kind` ⇒ Deltarune / OneShot 场景**零影响**。
    out.extend(build_virtual_doors(scene, routes, on_enter=on_enter,
                                   present=present, bus=bus))
    # ★★★ 第225轮：Outertale 电梯（`elevator_link`）→ `ElevatorProp`。
    out.extend(build_elevator_props(scene, routes, on_ride=on_ride,
                                    present=present, bus=bus))
    return out


#: ★★★ 第222轮（X3-A）：OneShot 事件格 → 房间像素的换算。
#   实证：第81轮 `_room_geometry` 的 oneshot 尺寸是"格数×16"（`oneshot:2` Start
#   800×480 = 50×30 格）；Livingroom 事件格 [21,9]×16=(336,144) 与场景对象
#   `north door` 的 pos=[336,128] 同列（对象 pos 是 sprite 顶、事件格在下方）。
ONESHOT_TILE_PX = 16


def _oneshot_transfer_edges(routes, scene_id):
    """取 `routes` 里属 `scene_id` 的 OneShot 传送边（`_original.kind == 'oneshot_transfer'`）。

    按 `priority` 升序（同 `route_for_door` 的"priority 最小"口径；非 int 排最后）。
    """
    items = routes.get('routes') if isinstance(routes, dict) else routes
    if not isinstance(items, (list, tuple)):
        return []
    out = []
    for r in items:
        if not isinstance(r, dict) or r.get('when_scene') != scene_id:
            continue
        o = r.get('_original')
        if isinstance(o, dict) and o.get('kind') == 'oneshot_transfer':
            out.append(r)
    out.sort(key=lambda r: (r.get('priority') if isinstance(r.get('priority'), int)
                            and not isinstance(r.get('priority'), bool) else 10 ** 6,
                            str(r.get('when_door') or '')))
    return out


def build_oneshot_doors(scene, routes, on_enter=None, present=None, bus=None):
    """★★★ 第222轮（X3-A）：OneShot 的**虚拟门** —— 门 = 原作事件格（trigger 0/1/2）。

    原作侧（第105轮证据 / 第221轮诊断）：OneShot 的出口是 RPG Maker 事件格，420 条
    `oneshot_transfer` 边按 trigger 分：0 动作键 82 / 1 踩格 321 / 2 事件碰触 1 /
    3 进房自动 16。`build_props` 的对象循环只认 `scene['objects']`（全是可见 sprite 格）
    与 `obj_door<A~F>` 字母门 ⇒ 263 个 OneShot 场景 0 件可交互物（第221轮实测）。

    口径（与 Deltarune 门同款：**查得到目标才建，不造假门**）：
      · 每条 `when_scene == sid` 的 `oneshot_transfer` 边 **trigger ∈ {0,1,2}** ⇒ 建一扇
        `DoorProp`：`target = to`（目标只从路由表来），`pos = event_xy × 16`（原作事件格
        的房间坐标；宿主选门时用它，因为 key 不是 `<sid>#<下标>`）；
      · `trigger == 3`（autorun）⇒ **不建门**（原作不是玩家推的；由宿主在到达"纯自动房"
        时续走，见 `main._oneshot_autorun_follow`）；
      · `trigger` 缺失 / 非 int / `event_xy` 缺失或非法 / `to` 空 ⇒ 跳过并记日志（不猜）。
    """
    if isinstance(scene, dict):
        sid = scene.get('scene_id')
    else:
        sid = getattr(scene, 'scene_id', None)
    if not isinstance(sid, str) or not sid:
        return []
    out = []
    for r in _oneshot_transfer_edges(routes, sid):
        o = r.get('_original') or {}
        when_door = r.get('when_door')
        to = r.get('to')
        trig = o.get('trigger')
        if isinstance(trig, bool) or not isinstance(trig, int):
            _log.info('OneShot 传送边 %s（%s）缺 trigger ⇒ 不建门（不猜）', sid, when_door)
            continue
        if trig == 3:
            continue                       # 进房自动：不造门
        if trig not in (0, 1, 2):
            _log.info('OneShot 传送边 %s（%s）trigger=%r 不认识 ⇒ 不建门', sid, when_door, trig)
            continue
        if not isinstance(when_door, str) or not when_door or not isinstance(to, str) or not to:
            _log.info('OneShot 传送边 %s 缺 when_door/to ⇒ 不建门（不造假门）', sid)
            continue
        xy = o.get('event_xy')
        if not (isinstance(xy, (list, tuple)) and len(xy) == 2
                and all(isinstance(v, int) and not isinstance(v, bool) for v in xy)):
            _log.info('OneShot 传送边 %s（%s）缺事件格坐标 ⇒ 不建门（不猜）', sid, when_door)
            continue
        out.append(DoorProp('%s#route:%s' % (sid, when_door),
                            src=(o.get('event') or 'oneshot_transfer'),
                            door_letter=None, target_scene=to,
                            on_enter=on_enter, present=present, bus=bus,
                            pos=(xy[0] * ONESHOT_TILE_PX, xy[1] * ONESHOT_TILE_PX)))
    return out


#: ★★★ 第225轮：虚拟门的两种边（`_original.kind`）。
VIRTUAL_DOOR_KINDS = ('uty_doorway', 'uty_link')
#: ★★★ 第225轮：电梯边（`_original.kind`）。
ELEVATOR_KINDS = ('elevator_link',)


def _route_edges_of_kind(routes, scene_id, kinds):
    """取 `routes` 里 `when_scene == scene_id` 且 `_original.kind ∈ kinds` 的边。

    排序 = `priority` 升序（同 `route_for_door` 的"priority 最小"口径），
    再按 `when_src` / `to` 兜底（同 priority 时结果稳定，不随文件顺序漂）。
    """
    items = routes.get('routes') if isinstance(routes, dict) else routes
    if not isinstance(items, (list, tuple)):
        return []
    out = []
    for r in items:
        if not isinstance(r, dict) or r.get('when_scene') != scene_id:
            continue
        o = r.get('_original')
        if isinstance(o, dict) and o.get('kind') in kinds:
            out.append(r)
    out.sort(key=lambda r: (r.get('priority') if isinstance(r.get('priority'), int)
                            and not isinstance(r.get('priority'), bool) else 10 ** 6,
                            str(r.get('when_src') or ''), str(r.get('to') or '')))
    return out


def _door_xy_of(o):
    """`_original` 里的门坐标 → `(x, y)`；不合法 ⇒ `None`（不猜）。"""
    if not isinstance(o, dict):
        return None
    x, y = o.get('door_x'), o.get('door_y')
    if isinstance(x, bool) or isinstance(y, bool):
        return None
    if not (isinstance(x, int) and isinstance(y, int)):
        return None
    return (x, y)


def build_virtual_doors(scene, routes, on_enter=None, present=None, bus=None):
    """★★★ 第225轮：UTY 内部边（`uty_doorway`）+ UT↔UTY 对接（`uty_link`）→ 虚拟门。

    为什么是**虚拟门**而不是场景 `objects`
    ------------------------------------
      · UTY 的 287 个场景 `objects` 全是空表（第77轮迁入时只带了大图尺寸）；
      · UT 的 `objects` 被 `check_objs121` **全量复算**钉死（实例表 + 原点表逐条相等），
        往里加任何一条都会报红；
      · 与第222轮 OneShot 虚拟门同一套口径：**目标只从路由表来**，门坐标取
        `_original.door_x/door_y`（UTY 来自第65轮实例表；`uty_link` 是本项目设计）。
    口径（与 Deltarune 门同款：**查得到目标才建，不造假门**）：
      · `when_src` / `to` 缺一 ⇒ 跳过并记日志；
      · 门坐标缺失 / 非 int ⇒ 跳过并记日志（不拿 (0,0) 顶替）；
      · key = `<sid>#route:<when_src>@<x>,<y>` —— 同房多扇 `obj_doorway` 各是各的
        （`_soul_prop_index` 认不出这种 key ⇒ 宿主回退用 `prop.pos`，见
        `main._prop_room_pos` 第②路）。
    """
    if isinstance(scene, dict):
        sid = scene.get('scene_id')
    else:
        sid = getattr(scene, 'scene_id', None)
    if not isinstance(sid, str) or not sid:
        return []
    out = []
    for r in _route_edges_of_kind(routes, sid, VIRTUAL_DOOR_KINDS):
        o = r.get('_original') or {}
        src = r.get('when_src')
        to = r.get('to')
        if not (isinstance(src, str) and src and isinstance(to, str) and to):
            _log.info('虚拟门 %s 缺 when_src/to ⇒ 不建（不造假门）', sid)
            continue
        xy = _door_xy_of(o)
        if xy is None:
            _log.info('虚拟门 %s（%s）缺门坐标 ⇒ 不建（不猜）', sid, src)
            continue
        out.append(DoorProp('%s#route:%s@%d,%d' % (sid, src, xy[0], xy[1]),
                            src=src, door_letter=None, target_scene=to,
                            on_enter=on_enter, present=present, bus=bus,
                            pos=xy))
    return out


def build_elevator_props(scene, routes, on_ride=None, present=None, bus=None):
    """★★★ 第225轮：`elevator_link` 边 → `ElevatorProp`（按 E 乘电梯）。

    与虚拟门同款：目标只从路由表来、坐标取 `_original.door_x/door_y`、
    缺 `on_ride` ⇒ **不建**（建出来只会是"按了没反应"的假电梯）。
    """
    if isinstance(scene, dict):
        sid = scene.get('scene_id')
    else:
        sid = getattr(scene, 'scene_id', None)
    if not isinstance(sid, str) or not sid:
        return []
    out = []
    for r in _route_edges_of_kind(routes, sid, ELEVATOR_KINDS):
        o = r.get('_original') or {}
        src = r.get('when_src')
        to = r.get('to')
        if not (isinstance(src, str) and src and isinstance(to, str) and to):
            _log.info('电梯边 %s 缺 when_src/to ⇒ 不建（不造假电梯）', sid)
            continue
        xy = _door_xy_of(o)
        if xy is None:
            _log.info('电梯边 %s（%s）缺坐标 ⇒ 不建（不猜）', sid, src)
            continue
        if on_ride is None:
            _log.info('电梯 %s 没接 on_ride ⇒ 不建（不造假电梯）', sid)
            continue
        direction = o.get('direction') if o.get('direction') in ('up', 'down') else 'up'
        out.append(ElevatorProp('%s#route:%s@%d,%d' % (sid, src, xy[0], xy[1]),
                                src=src, target_scene=to, direction=direction,
                                on_ride=on_ride, present=present, bus=bus,
                                pos=xy))
    return out


class ElevatorProp(PropInteractable):
    """★★★ 第225轮：Outertale 电梯 —— 按 E 乘梯（74800ms 动画后换房）。

    与 `DoorProp` 的差别只有一处：**不立刻换房** —— 交给宿主 `on_ride(target, direction)`，
    宿主播完 `elevator_ride` 的四拍（门合 800 / 上升 72000 / 到顶 1200 / 门开 800）
    再 `request_scene_transition`。所以 `on_interact` 返回 True = "乘坐已启动"。
    """

    def __init__(self, key, src, target_scene=None, direction='up',
                 on_ride=None, present=None, bus=None, pos=None):
        PropInteractable.__init__(self, key, src, 'elevator', bus=bus)
        self.target_scene = target_scene
        self.direction = direction
        self.on_ride = on_ride
        self.present = present
        self.pos = pos

    def on_interact(self, actor=None):
        target = self.target_scene
        if not target:
            _log.info('电梯 %s 没有通向任何已登记场景（原地不动，如实返回 False）',
                      self.src)
            return False
        if self.on_ride is None:
            _log.warning('电梯 %s 没接 on_ride ⇒ 如实返回"没发生"', self.key)
            return False
        ok = bool(self.on_ride(target, self.direction))
        if not ok:
            _log.info('电梯 %s 通向 %s 但乘坐未启动（保持当前场景）', self.src, target)
            return False
        return True


class DoorProp(PropInteractable):
    """★ 第76轮 R0-2：**门 —— 按 `E` 推门就走**。

    原作机制（第44轮反编译实证，见 `_evidence/gml*`）：
      · 对象名 `obj_doorA~F` 里的**字母**就是出口标识；
      · 控制器按「当前房间 + 门字母」去 `Data.Rooms` 里算**下标位移**
        （A+1 / B−1 / C+2 …，见 §43 房间拓扑）；
      · 落到目标房间的**同字母 `obj_marker`** 上。

    我们的实现**不重算位移**：`_routes.json` 已经把 443 条原作连接预先解算成
    `{when_scene, when_door, to}`（由 `gen_routes44.py` 从原作数据生成）。
    本类只做一件事：**（当前场景, 本门字母）→ `to`**，然后交给宿主 `switch()`。

    ★ 为什么查表而不是现算位移：位移机制有 A+1/B−1/C+2 三套，且要求
      "同字母 obj_marker 校验"（§43 铁律）。现算等于把 §43 的结论再实现一遍，
      两处一旦分叉就是"走错房间"。查表 = **单一真源**。

    ★ 不伪造：查不到路由 ⇒ `on_interact` 返回 False 并记日志
      （**不**在门前默默无反应，也**不**随便挑一个目标）。
    """

    def __init__(self, key, src, door_letter=None, target_scene=None,
                 routes=None, on_enter=None, present=None, bus=None, pos=None):
        PropInteractable.__init__(self, key, src, 'door', bus=bus)
        self.door_letter = door_letter
        self.target_scene = target_scene      #: 由 build_props 查表填好
        self.routes = routes                  #: 备用（未查到时现查）
        self.on_enter = on_enter              #: 与暗之泉共用 `_item_enter_scene`
        self.present = present
        #: ★★★ 第222轮（X3-A）：房间坐标 `(x, y)`（仅 OneShot **虚拟门**带；Deltarune 门
        #:   为 None）。虚拟门的 key 是 `<sid>#route:<when_door>`（不是 `<sid>#<objects
        #:   下标>`）⇒ 宿主选门时取不到 `objects[i].pos`，回退用这个字段
        #:   （`main.RalseiPet._prop_room_pos`）。
        self.pos = pos

    def on_interact(self, actor=None):
        target = self.target_scene
        if not target:
            _log.info('门 %s 没有通向任何已登记场景（原地不动，如实返回 False）',
                      self.src)
            return False
        if self.on_enter is None:
            _log.warning('门 %s 没接 on_enter ⇒ 如实返回"没发生"', self.key)
            return False
        ok = bool(_call_enter(self.on_enter, target, self.door_letter))
        if not ok:
            _log.info('门 %s 通向 %s 但切换失败（保持当前场景）', self.src, target)
            return False
        return True


#: ★★★ 第111轮 #47：**Niko 的家门 = 永远进不去的彩蛋**（用户口径，详版 §109.2/§111.1）。
#:
#: 原作里 Niko 的家**没有可用素材**，所以当初就设计成"进不去的彩蛋"：
#: 连问三次确认，最后一次选「我确定！！！」之后**不是进门**，而是
#: **伴随三角符文的高级爆炸特效**，然后选项又变回「我再考虑考虑」——
#: 无论怎么点，**永远进不去**。
#:
#: 三连台词（原作 OneShot 的对话风格，用户逐字给定）：
#:   ① 「你确定吗？」
#:   ② 「你这样的行为可能导致世界崩坏，你真的确定吗？」
#:   ③ 「你真的不再考虑考虑了吗？」
#: 选项：`我再考虑考虑` / `我确定！！！`。
#:
#: ★ 素材出处（用户口径「任何素材都从这里找」）：
#:   · 爆炸 = Deltarune ch1 `spr_realisticexplosion`（17 帧，71×100）
#:     ⇒ `assets/scenes/objs/spr_realisticexplosion_*.png`
#:   · 光门 = OneShot `npc/door_portal.xnb` ⇒ `assets/scenes/objs/niko_door_portal.png`
#:   · 光线 = OneShot `npc/portal_rays.xnb` ⇒ `assets/scenes/objs/niko_portal_rays.png`
#:   · 闪光 = OneShot `npc/sparkle_blue1.xnb` ⇒ `assets/scenes/objs/niko_sparkle_blue1.png`
#:   （由 `第111轮…/_tools/extract111.py` 提取，详见该轮 `_evidence/EVIDENCE.md`）
#: ★★★ 第112轮：三连台词**在这里保留字面量**，同时 `modules/niko_home.py`
#: 也持有一份同值常量 —— **不互相 import**。理由：
#:   ① `item_interact` 是**零依赖 L1**（`G1` 硬闸：顶层/函数内都不许 import
#:      项目内模块，否则接上初始化环 ⇒ import 期崩、零输出）。
#:   ② 于是"单一真源"改为**机器断言锁**（本项目既有做法，同 `door_reveal`
#:      的 `DOOR_LETTERS` ↔ `item_interact` 那份的 H4/H5 一致性判据）。
#: 由 `check112` 的 **L2b** 断言两份**逐字完全相等**（改任一份即报红）。
NIKO_HOME_EGG_TEXT = ('你确定吗？',
                      '你这样的行为可能导致世界崩坏，你真的确定吗？',
                      '你真的不再考虑考虑了吗？')

#: 彩蛋门的**唯一身份**：(场景, 门字母)。桌面 B = Niko 的家（正下）。
NIKO_HOME_EGG_DOOR = ('desktop', 'B')


class NikoHomeDoorProp(DoorProp):
    """★★★ 第111轮 #47：Niko 的家 —— **永远进不去的彩蛋门**。

    与普通 `DoorProp` 的唯一差别：它**没有** `target_scene`（不存在能进的目标），
    交互走 `on_egg()`（宿主实现的三连确认 + 爆炸特效）。

    ★ 为什么不共用 `on_enter`：`on_enter(scene_id)` 的语义是"真的切到某场景"，
      而彩蛋**永远不切**（用户口径：「永远进不去」）。硬塞一个假 scene_id
      进去，将来真有人补了 Niko 家的素材，就会"意外能进"——那才是埋雷。
    """

    def __init__(self, key, src, egg_texts=None, on_egg=None,
                 present=None, bus=None, gate=None):
        DoorProp.__init__(self, key, src, door_letter=NIKO_HOME_EGG_DOOR[1],
                          target_scene=None, routes=None, on_enter=None,
                          present=present, bus=bus)
        self.egg_texts = tuple(egg_texts or NIKO_HOME_EGG_TEXT)
        self.on_egg = on_egg
        # ★★★ 第112轮：准入门槛 —— **注入式回调**（`(actor) -> (allowed, why)`）。
        #   为什么不在这里写判据：本模块是零依赖 L1，`G1` 硬闸禁止 import
        #   项目内模块（顶层/函数内皆禁）。宿主 `main.py` 已 import 两边，
        #   由它注入 `niko_home.can_enter`；本模块只消费。
        self.gate = gate

    def on_interact(self, actor=None):
        if self.on_egg is None:
            _log.warning('Niko 的家门 %s 没接 on_egg ⇒ 如实返回"没发生"', self.key)
            return False
        # ★★★ 第112轮：**准入门槛** —— 只有用户（灵魂）进不去，其他人能进。
        #   用户口径「niko 的家确保只是除了用户（灵魂）不可以进去其他人都能进去哦」。
        #   ★★★ **判据不在这里**（`item_interact` 是零依赖 L1，`G1` 硬闸禁止
        #     import 项目内模块 —— 连函数内都不许，否则接上初始化环）。
        #     ⇒ 本类只做**分派**：宿主（`main.py`）通过 `gate=` 回调注入判定函数。
        #     ★ 未注入（`gate is None`）⇒ **放行**（`can_enter(None)` 的既有语义：
        #       `None` = NPC/系统自主触发 ⇒ 按用户口径"其他人都能进"）。
        allowed, _why = True, 'no-gate'
        if self.gate is not None:
            try:
                allowed, _why = self.gate(actor)
            except Exception:
                allowed = True      # 判不出 ⇒ 放行（保守侧 = 不挡人）
        if not allowed:
            if self.present is not None:
                try:
                    self.dialog = self.present('（……你进不去。）', actor)
                except Exception:
                    _log.exception('Niko 的家门：拒绝语弹出失败（key=%s）', self.key)
            _log.info('Niko 的家门：发起者是用户（灵魂）⇒ 拒绝进入（彩蛋永不破）')
            return False
        try:
            return bool(self.on_egg(self))
        except Exception:
            _log.exception('Niko 的家门彩蛋执行失败（key=%s）', self.key)
            return False


#: ★ 门字母表（照抄原作 `obj_doorA~F` 的命名集合）。
#: ⚠️ 只认**单字母**：`obj_darkdoor` / `obj_shortcut_door` / `obj_darkdoorevent`
#:    这些**不带字母**，是"特殊门"，其目标由各自的事件脚本决定，
#:    不在 `_routes.json` 的位移体系里 ⇒ 本表不收录它们（**不猜**）。
#:
#: ★ 第89轮扩展：`W` / `X`（`obj_doorW` / `obj_doorX`）。
#:   依据是**资产与数据的双向实证**，不是猜：
#:     · 贴图在盘 —— `assets/scenes/objs/spr_doorW_0.png` / `spr_doorX_0.png`
#:       与 A~F 同目录同规格（20×20），说明原作真有这两扇门；
#:     · 原作边只用 A~F —— 443 条原作路由里 `when_door` 的分布是
#:       A196 / B195 / C55 / D1 / E1 / F1，**零条 W/X**，
#:       所以扩表**不会**与任何既有规则撞车（扩表的风险就是"原本不认的
#:       名字突然开始认，去抢了别人的目标"）；
#:     · 用途明确 —— 只有桌面的 8 扇传送门用 W/X（五章用 A~E、
#:       UT 用 F、黄魂用 W、OneShot 用 X），`check_r0_76` 的
#:       「`Any`·`W`·`X` 不误判」那条负控制断言的是**旧口径**，
#:       第89轮已同步更新（见 check89 的对应项）。
#:
#: ★ 第99轮扩展：`Y`（`obj_doorY`）—— Outertale 入口。
#:   沿用第89轮的同款实证链，逐条都在盘上可查：
#:     · **贴图在盘** —— `assets/scenes/objs/spr_doorY_0.png`，20×20，
#:       与 A~F/W/X 同目录同规格（由 Outertale 原作素材
#:       `arrowportal` 生成，见 `第99轮…/_tools/make_doorY99.py`）；
#:     · **不撞车** —— 全仓库 `grep -rniE 'obj_doorY|doorY_'` **零命中**；
#:       原作 443 条路由里 `when_door` 分布同上（A196/B195/C55/D1/E1/F1，
#:       零 W/X/Y），`_routes.json` 里 `when_door='Y'` 只有本轮新增的那 1 条
#:       （`when_scene='desktop'` 收窄）⇒ 扩表不会去抢谁的既有目标；
#:     · **用途明确** —— 桌面第 9 扇传送门（A~E 五章 / F UT / W 黄魂 /
#:       X OneShot / **Y Outertale**）。
DOOR_LETTERS = ('A', 'B', 'C', 'D', 'E', 'F', 'W', 'X', 'Y')


def _accepts_door_kw(fn):
    u"""注入的 `on_enter` 接不接受 `door=` 这个关键字参数。

    ★ 为什么要问一句而不是直接传：`on_enter` 由**接线层注入**（宿主给的是
      `RalseiPet._item_enter_scene`），两边版本可以不同步；项目里还有一批
      桩把它写成 `lambda sid: ...`。直接传 `door=` 会让那些桩抛 `TypeError`，
      而"捕获 TypeError 就退回旧签名"会把**真实的 TypeError**（宿主自己炸了）
      一起吞掉 —— 所以这里**主动**看签名，不靠异常分流。
    """
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False
    if 'door' in sig.parameters:
        return True
    return any(p.kind is p.VAR_KEYWORD for p in sig.parameters.values())


def _call_enter(fn, scene_id, door=None):
    u"""调 `on_enter`：宿主认 `door=` 就把门字母带过去，否则按旧签名调。

    ★ 第185轮：门字母只用来决定"这扇门要不要掷隐藏房骰"（原作条件是挂在
      **门对象**的 `Alarm_2` 上的）。**不知道是哪扇门 ⇒ 什么都不变**，与
      第184轮 `gate_for` 的 fail-closed 同口径。
    """
    if door and _accepts_door_kw(fn):
        return fn(scene_id, door=door)
    return fn(scene_id)


def door_letter_of(src):
    """`obj_doorA` → `'A'`；认不出 → `None`（**不猜**）。

    ★ 必须**精确**匹配 `obj_door` + 单字母（可带 `_0` 这类实例后缀），
      不能用"名字里含 A"这种模糊匹配 —— `obj_doorAA`（不存在）或
      `obj_doorevent`（含 e）都会被误判成字母门。
    """
    if not isinstance(src, str):
        return None
    s = src.strip()
    if not s.lower().startswith('obj_door'):
        return None
    rest = s[len('obj_door'):]
    # 允许 `A` / `A_0` / `A_1` 形态
    head = rest.split('_', 1)[0]
    if len(head) == 1 and head.upper() in DOOR_LETTERS:
        return head.upper()
    return None


def _rule_door_axis(r):
    """这条规则声明的门坐标是哪一轴、值多少 → `('x', 301)`；声明不了 → `None`。

    ★ 轴优先看 `_original.axis`（第170轮起显式记）。第168/169轮的规则没有这个字段，
      但它们的 `door_x` 记的就是**那扇门实例的真实 x**（第170轮已逐条与
      `ch2_inst42.json` 的原作实例坐标对过账，11/11 一致）—— 所以缺 `axis` 时按 x 处理。
    ★ 必须 `isinstance(v, int)`：JSON 里可能是 `null`，而 `0` 也是合法坐标，
      用 `if v:` 会把 x=0 那扇门（`darkbulb_*` / `city_big_1` 都有一扇在 x=0）当成"没记"。
    """
    o = r.get('_original') if isinstance(r, dict) else None
    if not isinstance(o, dict):
        return None
    if o.get('axis') == 'y':
        v = o.get('door_y')
        return ('y', v) if isinstance(v, int) else None
    v = o.get('door_x')
    return ('x', v) if isinstance(v, int) else None


def _pick_by_pos(items, scene_id, letter_ok, pos):
    """按**门实例坐标**在候选规则里挑唯一一条；挑不出唯一 → `None`（交回旧口径）。

    ★★★ 三个前提，缺一不生效
    ------------------------
      ① 该 (场景, 谓词) 有 **≥2** 条候选 —— 只有一条时本来就不存在"走哪扇"的问题；
      ② 给了这扇门的坐标（`pos`）；
      ③ 按坐标**恰好命中 1 条**。

    ★ `letter_ok` 是个**谓词**，字母级传 `_letter_ok`、对象级（第172轮）传
      `lambda r: r.get('when_src') == src` —— 同一套消歧，两路共用，不各写一份。

    命中 0 条（这扇门原作没给它单独规则，如 `dw_city_traffic_4` 第三扇 x=3151）
    或 ≥2 条（两条规则记了同一坐标 ⇒ 原作那层条件我还没解出来，如
    `dw_mansion_darkbulb_1` 的 7132/7133 都在 x=620）**一律返回 `None`**，
    退回"priority 最小"的老口径 —— **宁可不改，也不靠猜换一条路走**。

    ★★★ 第172轮第二拍：单轴挑不出唯一时，退一步用 **(x, y) 两个坐标都要对上**
    ---------------------------------------------------------------------
    有些房间的门是**网格**摆的 —— 最典型 `ch5.flower_castle.dw_fcastle_foyer`：
    x ∈ {-34, 954} × y ∈ {960, 1240}，四扇门四条不同的路。
    **任何单轴都分不开**（x=-34 有两扇、y=1240 也有两扇）⇒ 第一拍必然拿到 2 条命中
    ⇒ 退回 priority 最小 ⇒ 四扇门里三扇走错房间。
    所以第一拍挑不出唯一时再走第二拍：**两个坐标都记了的规则**里，
    `(door_x, door_y)` 与门实例**完全相等**的那条才算命中，恰好 1 条才认。
    ★ 只在第一拍失败时启用 ⇒ 原来能唯一解开的**一个都没变**（实测只多认 6 条 / 3 个房）。
    """
    if not pos:
        return None
    try:
        x, y = pos[0], pos[1]
    except (TypeError, IndexError, KeyError):
        return None
    cands = [r for r in items if isinstance(r, dict)
             and r.get('when_scene') == scene_id and letter_ok(r)]
    if len(cands) < 2:
        return None
    hits = []
    for r in cands:
        k = _rule_door_axis(r)
        if not k:
            continue
        if k[0] == 'x' and x is not None and k[1] == x:
            hits.append(r)
        elif k[0] == 'y' and y is not None and k[1] == y:
            hits.append(r)
    if len(hits) == 1:
        return hits[0].get('to')
    # ★★★ 第172轮第二拍：单轴挑不出唯一 ⇒ 用 (x, y) 两个坐标一起对（见文档）。
    #   两个坐标都得是整数才参与；恰好 1 条才认，否则照旧返回 None。
    if x is not None and y is not None:
        both = []
        for r in cands:
            o = r.get('_original')
            if not isinstance(o, dict):
                continue
            if o.get('door_x') == x and o.get('door_y') == y \
                    and isinstance(o.get('door_x'), int) \
                    and isinstance(o.get('door_y'), int):
                both.append(r)
        if len(both) == 1:
            return both[0].get('to')
    return None


def route_for_door(routes, scene_id, letter, src=None, pos=None, prev=None):
    """在路由表里找「从 `scene_id` 的这扇门出去」→ 目标 scene_id；没有 → `None`。

    :param routes: `scene_routing.load_routes()` 的结果（`{'routes': [...]}`）或路线列表。
    :param src: ★★ 第122轮：**门对象名**（`obj_door_ruins13` 这种）。给了就**先**按
        对象级规则（`when_src`）找，找不到再退回字母规则。
    :param prev: ★★★ 第186轮：**来路**（上一个场景 id）。
        原作 `room_cc_prisonelevator` 的 X 门按 `flag[239]` 分四支，而那个 flag 的
        语义就是"你从哪层上来" ⇒ 同一扇门要按来路分流。带了 `when_prev` 的规则
        **只有 prev 相等才参与**；不带 `when_prev` 的老规则**完全不受影响**
        （没有 prev / prev 不认识 ⇒ 它们照旧是候选，所以默认支照样能赢）。
    ★ 同一场景同一门字母**理论上唯一**；若真出现多条，取 `priority` 最小的
      （与 `scene_routing.match` 的裁决口径一致，**不新造**一套优先级）。

    ★★★ 第122轮为什么要多一路 `when_src`
    ------------------------------------
    ut 的门**不带字母**（`obj_door_ruins13` / `obj_door_s_musfade` / `obj_door_t` …），
    `door_letter_of()` 对它们一律返 `None` ⇒ 改之前这里根本不会被调用 ⇒ 门全哑。
    而那些门的**目标房间写在 GML 里**（`if (room == room_ruins12) room_goto(room_ruins13);`），
    同一间房里最多能出现 3 个不同的门对象 ⇒ 只能按 (场景, 对象名) 定位。

    ★ 两路的**互斥**很关键：字母那一路必须**跳过带 `when_src` 的条目**。
      否则一条对象级规则（`when_door` 为空）会匹配任意字母 —— 那等于让
      "到下一间"的规则去顶替"走 B 门"的规则，静默走错房间。

    ★★★ 第170轮为什么要多一路 `pos`（"一房多出口"）
    ------------------------------------------------
    原作里同一间房可以有**好几扇 W 门**，去向各不相同，靠 `if (x > 1730 && x < 1840)`
    这类**位置条件**分流。而 `door_letter_of('obj_doorW')` 对它们一律返回 `'W'`
    ⇒ 只按 (场景, 字母) 查，同一间房的几扇门会**全去同一条规则**指向的房间。
    实测受影响 **11 个场景**，最典型的是 `ch2.hometown.town_mid`：三扇 W 门在
    x=301/1082/1740，本来是三个不同去处。

    修法是**只加一层消歧**，不是换一套查找逻辑：规则里记了门的坐标
    （`door_x` / `door_y`），门实例也有坐标，两边对上就认这条；
    **对不上就退回老口径** ⇒ 单门场景、无坐标规则的行为逐字不变。

    ★ `pos` 是这扇门**实例**的 `[x, y]`（来自场景 `objects[i].pos`）。
      不给就是老行为，所以老的调用方不改也不会出问题。

    ★★★ 第172轮：`pos` 这层消歧**从字母级扩到对象级**
    ------------------------------------------------
    原作里**同一个门对象的多个实例**可以各去各处 —— 最典型是 `obj_doorAny`
    （无字母，目标写在每个实例的创建代码 `gml_RoomCC_<房>_<实例>_PreCreate`）。
    五章共 881 扇，一间房里两扇的门目标是不同的 ⇒ 只按 `when_src` 查会全去同一间。
    所以对象级这一路也先过一次 `_pick_by_pos`，挑不出唯一才落回"priority 最小"。
    ★ 影响面实测为零：843 个 `(场景, when_src)` 组合中候选 ≥2 条的只有 242 个、
      且**全部**是 `obj_doorAny` ⇒ 既有 1,961 条逐字不变。

    ★★★ 第184轮：门控层不在这里求值（`door_overrides` 由宿主算好传进来）
    -------------------------------------------------------------------
    "同一扇门随剧情状态改去向"要读 `plot_mark` 的账，而本模块**不许** import
    项目内模块（`G1` 硬闸）⇒ 求值放在 `scene_routing.gate_for/gate_target`
    （纯函数），由 `main._rebuild_item_props` 调完把结果当**纯数据**传下来。
    这样本模块仍然只认"字母 → 目标场景"这一张表，行为与依赖都不变。
    """
    if isinstance(routes, dict):
        items = routes.get('routes') or []
    else:
        items = routes or []

    def _prev_ok(r):
        """★第186轮：这条规则的 `when_prev` 是否满足。

        · 规则**没有** `when_prev` ⇒ 放行（老规则 / 默认支，逐字不变）；
        · 规则有 `when_prev`，但调用方没给 `prev` ⇒ **不匹配**（不凭猜分到某一条）；
        · 都有 ⇒ 相等才算（`'*'` = 任意来路）。
        """
        want = r.get('when_prev')
        if not (isinstance(want, str) and want):
            return True
        if not (isinstance(prev, str) and prev):
            return False
        return want == '*' or want == prev

    def _pick(pred):
        best = None
        for r in items:
            if not isinstance(r, dict) or r.get('when_scene') != scene_id:
                continue
            if not _prev_ok(r):
                continue
            if not pred(r):
                continue
            p = r.get('priority')
            p = p if isinstance(p, int) else 10 ** 6
            if best is None or p < best[0]:
                best = (p, r.get('to'))
        return None if best is None else best[1]

    # ① 对象级（精确）：只认 `when_src == src` 的条目，与 `when_door` 无关
    if isinstance(src, str) and src:
        # ★★★ 第172轮：对象级也要按门实例坐标消歧。
        #   原作里**同一个门对象的多个实例**可以各去各处 —— 最典型的是 `obj_doorAny`
        #   （它没有字母，目标写在自己那份**实例创建代码** `gml_RoomCC_<房>_<实例>_PreCreate`
        #   的 `doorRoom = room_xxx` 里，五章共 881 扇）⇒ 一间房里两扇 Any 门
        #   走到这里会拿到同一个 `src`，只按 `when_src` 查就必然全去同一条规则。
        #   ★ 影响面已实测为零：全表 843 个 `(场景, when_src)` 组合里，候选 ≥2 条的
        #     **只有 242 个、且全部是 `obj_doorAny`** ⇒ 本行对既有 1,961 条逐字不变；
        #     候选只有 1 条 / 没给 `pos` / 坐标挑不出唯一 ⇒ `_pick_by_pos` 返 `None`
        #     ⇒ 原样落到下面那行老口径。**宁可不改，也不靠猜换一条路走。**
        got = _pick_by_pos(items, scene_id, lambda r: r.get('when_src') == src, pos)
        if got:
            return got
        got = _pick(lambda r: r.get('when_src') == src)
        if got:
            return got
    # ② 字母级（原有语义）：**跳过带 when_src 的条目**（它们是对象级，不许被字母复用）
    if not letter:
        return None

    def _letter_ok(r):
        return (not r.get('when_src')
                and _prev_ok(r)
                and (not r.get('when_door') or r.get('when_door') == letter))

    # ③ 实例级消歧（第170轮）：只在"同场景同字母多候选 + 给了门坐标"时插一层
    got = _pick_by_pos(items, scene_id, _letter_ok, pos)
    if got:
        return got
    return _pick(_letter_ok)


#: ★ 门 / 暗之泉通向哪（保留旧名，避免破坏既有引用）。
FOUNTAIN_TARGET = 'ch1.castle_town.castle_town'

#: ★ 兜底台词（**仅当**场景里查不到原作正文时才用；第117轮起绝大多数可读物
#: 已经有原作正文，见 `load_readable_text`）。
READABLE_TEXT = {'_default': '* 上面写着些什么，但字迹已经模糊了。'}

#: 原作正文资产的文件名（相对 `ralsei_pet/assets/scenes/`）。宿主据此拼路径，
#: 名字只在这里出现一次 —— 免得两边各写一份、改一处漏一处。
READABLE_FILENAME = '_readable_text.json'

# ---------------------------------------------------------------- 可读物正文
#: 正文里的转义字母 —— 取自 `obj_base_writer_Draw_0` 反编译，**不多不少**就是这些：
#:   `R G W Y X B O L P p` = 改颜色；`C` = event_user(1)（画按键/表情）；
#:   `M` = 写 flag[20]；`E` = 表情；`F` = 脸；`T` = 换字体；`S` = 音效；`z` = 额外延时。
#: 证据目录：`code-quality-audit/第115轮-跨作品物件普查/_evidence/raw/ut/gml/`
_ESCAPE_LETTERS = 'RGWYXBOLPpCMEFSTz'

#: 这几种转义**后面还跟着一个字符**（数字或字母），要一起吞掉，否则那个字符会漏到界面上。
_ESCAPE_TWO = 'MEFTSz'

#: 按键字形占位。`scr_replace_buttons_pc` 把 `\*Z/\*X/\*C` 换成了 `[Z]/[X]/[C]`；
#: `[A]/[D]` 是左右方向键（换成 `key_left/key_right` 的文案，这里一并当占位处理）。
_BUTTON_TOKENS = ('[Z]', '[X]', '[C]', '[A]', '[D]')


def decode_readable(raw, newline=u'\n'):
    u"""把原作正文里的控制符解成能直接显示的纯文本。

    规则**全部有代码出处**（`obj_base_writer_Draw_0` / `SCR_NEWLINE` /
    `obj_base_writer_Alarm_0` 反编译，存于第115轮 `_evidence/raw/ut/gml/`）：

    | 标记 | 原作行为 | 这里 |
    |---|---|---|
    | `&` | `SCR_NEWLINE`：书写点 `myy += vspacing` —— **真换行** | → `newline` |
    | `%`（后不接 `%`）| `stringno++`，换下一段文本（**新文本框**） | → `newline`（我们单框） |
    | `%%` | `instance_destroy()` —— **消息到此结束** | 截断 |
    | `/` | `halt=1` 后 `break`，**不移动书写点**（等按键） | 删（无视觉） |
    | `/%` `/^N` `/*` | `halt=2/4/6`（等按键再换页/停顿/特殊） | 删 `/`，其余按各自规则 |
    | `^N` | `delay = N*10` 停顿一瞬；`^0` 不产生停顿 | 删 |
    | `\\X` | 转义（颜色/表情/字体/音效…），见 `_ESCAPE_LETTERS` | 删 |
    | `[C]` 等 | 按键字形占位（画不出按键图标） | 删 |

    ★ 不做的事：**不猜**。「一屏几行」「每行几个字」这类排版参数是绘制时才决定的，
      本函数只去掉控制符、保留原字形与标点，换行位置按原作给的 `&` / `%`。

    ★ 已知简化：原作 `%` 是**换新文本框**，本产品可读物只有一个气泡 ⇒ 退化成换行。
      要还原分页，得先有分页的文本框（未做）。
    """
    if not isinstance(raw, str) or not raw:
        return u''
    out = []
    i = 0
    n = len(raw)
    while i < n:
        c = raw[i]
        if c == u'\\':
            nxt = raw[i + 1] if i + 1 < n else u''
            if nxt == u'*':
                # `\*C` 这种"按键字形"的原始形态，吞掉 `\*` 与后面那个字母
                i += 3 if (i + 2 < n and raw[i + 2] in u'ZXCAD') else 2
                continue
            if nxt == u'[':
                # `\[C]`：只多出这一层 `\`，后面的 `[C]` 交给字形占位规则去吞。
                # 实测 4 条正文里有这种形态（`* It's me^1, \[C].`）；
                # 若在这里连 `[` 一起吞掉，会残留一个裸 `C]`（residue 脚本抓到过）。
                i += 1
                continue
            if nxt in _ESCAPE_LETTERS:
                i += 2 + (1 if nxt in _ESCAPE_TWO else 0)
                continue
            i += 2          # 不认识的转义：丢 `\` 和它后面那个字符（不留在界面上）
            continue
        if c == u'&':
            out.append(newline)
            i += 1
            continue
        if c == u'/':
            i += 1          # 等按键，不移动书写点
            continue
        if c == u'%':
            if i + 1 < n and raw[i + 1] == u'%':
                break       # `%%` = 消息结束，后面的内容原作根本不显示
            out.append(newline)
            i += 1
            continue
        if c == u'^':
            i += 2 if (i + 1 < n and raw[i + 1].isdigit()) else 1
            continue
        tok = None
        for t in _BUTTON_TOKENS:
            if raw.startswith(t, i):
                tok = t
                break
        if tok is not None:
            i += len(tok)
            continue
        out.append(c)
        i += 1

    text = u''.join(out)
    lines = [ln.rstrip() for ln in text.split(newline)]
    # ★ 删掉 `[C]` / `\*C` 这类字形占位后，前后两个空格会并排留下（"按  键"）。
    #   这里把**连续半角空格**压成一个；全角空格（U+3000，日文里是正常间距）不动。
    #   ★ 不用 `re`：`item_interact` 的顶层 import 被 `items_round48` 的 G1 闸
    #     逐个点名核对（白名单只有 collections/json/logging/os + companion），
    #     为了两个空格引入一个新模块不值得 —— 循环压更省事、也零新增依赖。
    _sq = []
    for ln in lines:
        while u'  ' in ln:
            ln = ln.replace(u'  ', u' ')
        _sq.append(ln)
    lines = _sq
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return newline.join(lines)


def pick_readable_entry(entries):
    u"""在一组同 `(场景, 对象)` 的候选里选出**该显示的那一条**（纯函数，便于单测）。

    ★★★ 第119轮：语义是「**最后一条成立的赋值获胜**」，不是"找唯一分支"。
      原作 `obj_readable_*_Alarm_0` 是一串**平行的 `if`**，每个块直接覆盖
      `global.msg[0]`（`_evidence/raw/ut/gml_readable/` 有原文）。
      所以守卫最松的那批（`guard == 'base'`，除房间外无条件）里**最后一条**
      就是"剧情还没推进时玩家看到的那句"；后面的 `pos`/`state` 分支只在
      条件成立时才覆盖它。

    ★ 取不到 `base` 时退回**列表第一条**（`pos` 需要实例坐标、`state` 需要
      运行时状态，产品侧都还没有 ⇒ 如实按原文顺序取，不猜）。
    ★ v1 老资产**没有** `guard` 字段 ⇒ 走"第一条"分支，行为与第117轮完全一致。
    """
    if not entries:
        return None
    base = [e for e in entries if isinstance(e, dict) and e.get('guard') == 'base']
    if base:
        return base[-1]
    return entries[0]


def readable_text_of(entries):
    u"""在一组候选里选出**最终显示的那句正文**（`pick_readable_entry` + 空文本回退）。

    ★ 第119轮补的这道回退有实测依据：`pick_readable_entry` 选中的 `base` 那条，
      原文可能**只有终止符**（`"%%"`）⇒ 解完是空串。若直接采用，就等于
      "这间房读不出字"（退回兜底台词），而同一 `(场景,对象)` 的其它候选明明是好的。
      实测 v2 资产里这种 `base` 有 2 条 ⇒ 不做回退会让加载器**少 2 条**正文
      （162 场景 / 333 条 vs 164 / 335）。
    ★ 回退顺序：先 `pick_readable_entry` 的结果，再按文件顺序试其余候选，
      **第一个解出非空文本的就用**；全空 ⇒ 返回 `u''`（调用方回落兜底，不造假）。
    """
    if not entries:
        return u''
    first = pick_readable_entry(entries)
    order = [first] + [e for e in entries if e is not first]
    for e in order:
        if not isinstance(e, dict):
            continue
        raw = (e.get('cn_tight') or e.get('cn') or e.get('en') or e.get('ja'))
        txt = decode_readable(raw)
        if txt:
            return txt
    return u''


def load_readable_text(path):
    u"""读 `assets/scenes/_readable_text.json` → `{scene_id: {obj: 显示文本}}`。

    文件不在 / 读不动 ⇒ 返回空表（**不抛**）：调用方回落到 `READABLE_TEXT` 的兜底台词，
    不能因为一份数据资产缺失就把可交互物构建整个搞崩。

    ★ 数据形状：`by_scene[scene_id]` 是条目列表，每条 =
      `{obj, key, guard, guard_text, order, cn, cn_tight, en, ja, instances}`。
      取正文的优先级 **`cn_tight` → `cn` → `en` → `ja`**：
      `cn_tight` 是把字间空格压掉的版本（outertale 的 `en` 槽里装的是**中文**且字间带空格，
      逐字带空格直接显示会散架）；`en` 兜底是因为原作正文表在 `textdata_en` 里最全。
    ★ 同一 `(scene, obj)` 现在**必然**有多条（v2 把 189 个组合的分支全收了）——
      选哪条由 `pick_readable_entry()` 决定，规则见它的 docstring。
    """
    if not path or not os.path.isfile(path):
        _log.info('可读物正文表不存在（可读物回落到兜底台词）：%s', path)
        return {}
    try:
        with open(path, 'r', encoding='utf-8') as fh:
            d = json.load(fh)
    except Exception:
        _log.exception('可读物正文表读取失败 %s', path)
        return {}

    out = {}
    n_entries = 0
    n_alt = 0
    n_no_base = 0
    for sid, entries in (d.get('by_scene') or {}).items():
        grouped = {}
        order = []
        for e in entries or ():
            if not isinstance(e, dict):
                continue
            obj = e.get('obj')
            if not obj:
                continue
            if obj not in grouped:
                grouped[obj] = []
                order.append(obj)
            grouped[obj].append(e)
        per = {}
        for obj in order:
            cand = grouped[obj]
            if len(cand) > 1:
                n_alt += len(cand) - 1
            if not any(e.get('guard') == 'base' for e in cand):
                n_no_base += 1
            txt = readable_text_of(cand)
            if not txt:
                continue
            per[obj] = txt
            n_entries += 1
        if per:
            out[str(sid)] = per
    _log.info('可读物正文已载入：%d 个场景 / %d 条（同组合候选另有 %d 条未采用；'
              '无 base 守卫的组合 %d 个）',
              len(out), n_entries, n_alt, n_no_base)
    return out


def load_pickups(path):
    """读产品口径的拾取落点表。文件不在 ⇒ 返回空表（**不抛**，也不假装有）。"""

    if not path or not os.path.isfile(path):
        return {}
    try:
        with open(path, 'r', encoding='utf-8') as fh:
            d = json.load(fh)
    except Exception:
        _log.exception('拾取落点表读取失败 %s', path)
        return {}
    out = {}
    for sid, rec in (d.get('scenes') or {}).items():
        out[sid] = [e['item_id'] for e in (rec.get('items') or []) if 'item_id' in e]
    return out


def survey(scenes_dir, chapter, world):
    """统计一个章节里**实际出现**的可交互原件（报告用；只读，不写盘）。

    ⚠️ `collections` 必须留在**模块顶部** —— 本文件顶部 import 里原来混进过一次
    函数内 `import collections`，与 companion / scene_pathfind 的"零函数内 import"
    纪律（初始化环）不一致。已提到顶部；回归套件 A 段会锁住这一点。
    """
    hit = collections.Counter()
    idx_path = os.path.join(scenes_dir, '_index.json')
    if not os.path.isfile(idx_path):
        return hit
    with open(idx_path, 'r', encoding='utf-8') as fh:
        idx = json.load(fh)
    crec = (idx.get('chapters') or {}).get(chapter) or {}
    for ak, av in (crec.get('areas') or {}).items():
        zpath = os.path.join(scenes_dir, '_zone.%s.%s.json' % (chapter, ak))
        zz = None
        if os.path.isfile(zpath):
            with open(zpath, 'r', encoding='utf-8') as fh:
                zz = (json.load(fh) or {}).get('scenes') or {}
        for sid, sr in (av.get('scenes') or {}).items():
            objs = None
            f = sr.get('file')
            if f and os.path.isfile(os.path.join(scenes_dir, f)):
                with open(os.path.join(scenes_dir, f), 'r', encoding='utf-8') as fh:
                    objs = (json.load(fh) or {}).get('objects')
            elif zz and sid in zz:
                objs = (zz[sid] or {}).get('objects')
            for o in (objs or []):
                if is_interactive(o.get('src')):
                    hit[o.get('src')] += 1
    return hit
