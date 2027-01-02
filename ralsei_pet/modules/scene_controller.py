# -*- coding: utf-8 -*-
"""场景系统控制器 —— 「把原作的世界搬到桌面上」的接线层。

本类在 P0 阶段是**空壳**：只提供宿主引用、双向转发、以及"加载/切换场景"的最小
骨架方法。它的存在本身就是交付物 —— 用户的要求是「**留好拓展接口**」，所以接口
必须真的在位（能被 import、能被 `self.scene.xxx` 调到、能过 G2 回归），而不是
只写在文档里。

P0 的硬指标：**不切场景时零行为变化**。因此本类**不注册任何定时器、不改任何
渲染路径、不碰物理**。`load()` 会读 `_index.json` 与默认场景，但读到的结果
只是存进宿主的状态字段，没有消费者 —— 所以画面上看不出任何区别。

为什么需要 `__getattr__`（与 `GamesController` / `VideoController` 等**逐字同构**）
----------------------------------------------------------------------------------
「只搬方法不搬状态」意味着方法体里写的是 `self.some_host_thing`。这些写法在宿主里
合法，在控制器里就是"找不到的属性"。两种做法：

  (a) 把方法体里的 `self.xxx` 全改写成 `self.p.xxx` —— 每处都是笔误机会，
      而且 verify 的"逐字等价"判据会因此失效。
  (b) 让控制器在自身查不到时**回落给宿主**（本实现）。

选 (b)。本类现在还没有从宿主搬来的方法（P0 空壳），但**结构必须先立起来** ——
P1 加渲染层时，那些方法一定需要读宿主的 `sprite_label` / `current_floor` /
`pos()`，届时照着既有口径写就行，不必回头改架构。

⚠️ 双向转发**必须有一侧是"显式白名单式"的**，否则会成环。两侧现在都是白名单：

  · 宿主那侧（`RalseiPet.__getattr__`，main.py:514）：只转发
    `_CONTROLLER_ATTRS` 名单里的控制器，且用 `getattr(type(ctrl), name)` 探测
    —— **不**去 `hasattr(ctrl, ...)`（那会触发本类回落，直接成环）。
  · 本类这侧：只在**宿主实例字典里存在**、或**在宿主类型的 MRO 上存在**时
    才返回；两者都不满足就抛 —— 于是"宿主也没有"的名字不会在两个
    `__getattr__` 之间来回弹。

真机踩过的递归（记在这里防回退）：`RalseiPet.__init__` 早期
`randomize_movement_pattern()` 会 `getattr(self, 'game_state', {})`，而
`game_state` 直到 `__init__` 末尾才赋值。那一刻若宿主的 `__getattr__` 用
`hasattr(ctrl, ...)` 探测，就会：宿主 → 控制器回落 → 宿主 → …… 无限递归，
`RecursionError` 崩在**构造期**（连窗口都起不来）。所以两侧都只用
`type(x).__dict__` / `__mro__` 这种**不触发实例属性查找**的探测方式。

为什么不 import 任何项目内模块（除 scene_system）
-------------------------------------------------
本模块位于「**初始化环**」的下游：`main.py` 在 import 期就要
`from modules.scene_controller import SceneController`。此刻若本模块回头
`import logger_utils` / `dialogue_ui` / `data_store`，会把环重新接上（本项目已
踩过 4 次，见 `lazy_log.py` 的 docstring）。所以：

* **只 import `scene_system`** —— 它是纯标准库模块，无反向依赖，接环风险为零；
* 日志用标准库 `logging`；
* 宿主的能力（sprite / floor / dialogue 等）一律经 `self.p` 动态取用，不 import。
"""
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

from scene_system import (  # noqa: F401  (同目录扁平导入，见 main.py 的 sys.path 处理)
    SCENE_SCHEMA_VERSION,
    SceneState,
    depth_of,
    load_anchors,
    load_index,
    load_scene,
    pick_variant,
    project_root,
    resolve_anchor,
    resolve_asset_path,
    scenes_dir,
    visible_objects,
)
import scene_routing  # 同为纯标准库模块，接环风险为零（见 scene_routing 的零依赖纪律）
import scene_camera   # 同上：纯标准库，无反向依赖（第44轮相机）
import scene_render   # 同上：纯标准库（第44轮渲染层 —— 只出"绘制指令"，不画）
import scene_pathfind  # 同上：纯标准库（第45轮自主寻路 —— 语境→目的地→路径）

_log = logging.getLogger(_pet_logger_name(__name__))


#: ★ 第89轮：各章的**代表场景**（菜单里的"跨作品入口"）。
#:   为什么不硬编码一张表：那会与 `_index.json` 脱钩 —— 哪天某个作品的
#:   首站被改名 / 被移走，表还在，菜单就会给出一个**打不开的入口**。
#:   ⇒ 一律**从索引现算**：取该章按 (`order`, 索引出现顺序) 排序后的
#:   第一个**真实可加载**的场景。查不到就**跳过该章**（不造假入口）。
#: ★★ 第99轮：补上第五个世界 `outertale`（用户口径「那几个世界（oneshot，ut，
#:    dr，uty，outertale）的入口……你记得添上」）。它的 `order` = 103，
#:    与其余章都不同 ⇒ 本元组只作**登记与并列时的次序**用（索引现算仍是主序）。
_ENTRY_CHAPTER_ORDER = ('desktop', 'ch1', 'ch2', 'ch3', 'ch4', 'ch5',
                        'ut', 'uty', 'oneshot', 'outertale')


def _entry_scenes(index):
    """`[(chapter_id, scene_id, label)]` —— 每章一个代表场景（第89轮）。

    :param index: `load_index()` 的结果（可为 None ⇒ 返回空表）。

    ★ 判据全部来自索引本身：
      · 章序取 `chapters[*].order`（desktop=0，作品按 1..5，跨作品 100+）；
      · 场景序取该章 areas → scenes 的**声明顺序**（`_index.json` 是 dict，
        Python 3.7+ 保序，与原作房间序一致）；
      · `label` = 章名 + 场景名（章名让用户一眼知道这是哪个作品）。
    ★ 不调用 `load_scene()` 做"能不能加载"的验证：这里只出**候选**，
      真正的可加载性由 `travel_to` → `switch()` 在用户点击时判定，
      失败会**如实报错**（`_travel_feedback_fail`）。在枚举阶段就 load
      9 个场景会拖慢右键菜单的弹出（实测 ~0.4s/个）。
    """
    out = []
    if not isinstance(index, dict):
        return out
    chapters = index.get('chapters')
    if not isinstance(chapters, dict):
        return out

    def _order_key(cid):
        cv = chapters.get(cid) or {}
        o = cv.get('order')
        try:
            o = int(o)
        except (TypeError, ValueError):
            o = 999
        # 未登记的章排在已知章之后，同一 order 按名字稳定排序
        return (o, _ENTRY_CHAPTER_ORDER.index(cid)
                if cid in _ENTRY_CHAPTER_ORDER else 99, cid)

    for cid in sorted((c for c in chapters if isinstance(c, str)), key=_order_key):
        cv = chapters.get(cid) or {}
        cname = cv.get('name') or cid
        areas = cv.get('areas')
        if not isinstance(areas, dict):
            continue
        picked = None
        for _ak, av in areas.items():
            if not isinstance(av, dict):
                continue
            scenes = av.get('scenes')
            if not isinstance(scenes, dict):
                continue
            for sid, sv in scenes.items():
                if not isinstance(sid, str) or not sid:
                    continue
                picked = (sid, (sv or {}).get('name') or sid)
                break
            if picked:
                break
        if not picked:
            continue
        sid, sname = picked
        out.append((cid, sid, '%s · %s' % (cname, sname)))
    return out


class SceneController(object):
    """场景系统的宿主侧接线层。宿主（`RalseiPet`）持有，方法经转发壳暴露。

    状态全在宿主
    ------------
    本类**不持有任何场景状态**。宿主在 `init_systems()` 里预声明了 **9** 个字段
    （**6 个场景 + 3 个路由 + 4 个寻路**，见 main.py「场景系统 状态字段」段），本类只通过
    `self.p` 读写它们：

        self.p._scene_index         索引（load_index 的结果）
        self.p._scene_state         当前 SceneState（或 None）
        self.p.current_scene        当前场景 id（str 或 None）
        self.p.scene_objects        当前可见物件缓存（list；由 resolve_objects 填）
        self.p._scene_anchors       全局锚点表（dict）
        self.p._scene_loaded        是否已加载过索引（bool，防重复 IO）
        self.p._scene_routes        路由表（load_routes 的结果）
        self.p._routes_loaded       路由表是否已加载过（bool，幂等守卫）
        self.p._scene_route_reason  最近一次路由命中的理由（str）
        self.p._scene_aliases       ★第45轮 目的地别名表（load_aliases 的结果）
        self.p._scene_room_graph    ★第45轮 原作房间图（load_room_graph 的结果）
        self.p._pathfind_loaded     ★第45轮 寻路数据是否已加载（bool，幂等守卫）
        self.p._scene_chapter_id    ★第45轮 当前章 id（消歧用；从 SceneState 投影）

    ⚠️ 之所以强调"宿主预声明"：本类的 `__setattr__` 转发判据是「宿主**已经拥有**
    这个名字」。若某个字段没在宿主预声明，那么首次赋值 `self.<新名> = x` 会落到
    **控制器自己的 `__dict__`** → 状态劈成两份（本项目真踩过两次：W1-1 的
    `_spell_seen_frame`、W1-2 的 4 个 `_hide_*`，后者导致躲猫猫卡在走路态）。
    """

    def __init__(self, ralsei_pet):
        # 宿主引用：状态都在宿主身上，本类只借用，不复制、不缓存。
        # 用普通赋值即可 —— 赋的是 `self.__dict__` 里的键 `p`，
        # 但 __setattr__ 里对 'p' 有白名单跳过，所以会落进本类实例字典。
        self.p = ralsei_pet

    # ------------------------------------------------------------------
    #  双向转发（与其余五个控制器逐字同构）
    # ------------------------------------------------------------------
    def __getattr__(self, name):
        # 只在常规查找失败时进入。`self.p` 本身已在 __dict__ 里，下面不会递归。
        pet = self.__dict__.get('p')
        if pet is None:
            raise AttributeError(name)
        # 名字必须能由**宿主自己**解析，且解析过程不能重入宿主的 __getattr__：
        #   · 在宿主实例字典里（current_scene / scene_objects / dialogue_ui …）→ 直接给；
        #   · 在宿主**类型**的 MRO 上（play_animation_once / pos() 等方法、
        #     C++ 侧注册的属性）→ 走一次 getattr，此时常规查找必命中，不会重入。
        if name in pet.__dict__:
            return pet.__dict__[name]
        if any(name in klass.__dict__ for klass in type(pet).__mro__):
            return getattr(pet, name)
        # 第 3 条白名单：**兄弟控制器**。控制器 A 调 `self.<B 的方法>` 时，B 的
        # 方法是 B 的**类属性** —— 既不在宿主实例字典、也不在宿主类型 MRO。
        # 修法：复刻宿主的 `_CONTROLLER_ATTRS` 扫描，**跳过自己**；
        # 只看对方**类**上的名字（不触发对方实例的 __getattr__）→ 不成环。
        for _attr in getattr(type(pet), '_CONTROLLER_ATTRS', ()):
            _ctrl = pet.__dict__.get(_attr)
            if _ctrl is None or _ctrl is self:
                continue
            if getattr(type(_ctrl), name, None) is not None:
                return getattr(_ctrl, name)
        raise AttributeError(name)

    def __setattr__(self, name, value):
        # 与其余五个控制器（GamesController / VideoController / SpellFlowController
        # / HideAndSeekController / FileSheetController）逐字同构的写转发护栏。
        #
        # 判据 = 宿主**已经拥有**的名字（实例字典 or MRO 上有）：
        #   · 自动覆盖将来新增的状态名，不必回来改名单；
        #   · 控制器**故意不允许**给自己新增业务属性 —— 想加状态就加到宿主上。
        # ⚠️ 必跳过 'p'：`p` 是控制器自己的宿主引用，转发出去就永远拿不到宿主了。
        if name != 'p':
            pet = self.__dict__.get('p')
            if pet is not None:
                if name in pet.__dict__ or any(
                        name in klass.__dict__ for klass in type(pet).__mro__):
                    setattr(pet, name, value)
                    return
        object.__setattr__(self, name, value)

    # ------------------------------------------------------------------
    #  只读探测（给回归锁用；P0 无消费者）
    # ------------------------------------------------------------------
    @property
    def ready(self):
        """场景系统是否已就绪（索引加载成功 + 有当前场景）。

        用属性而不是方法：调用方写 `if self.scene.ready:` 更像读状态而不是做动作。
        ⚠️ `ready` 这个名字**不能**和宿主上的任何属性重名 —— 否则
        `__getattr__` 里 `name in pet.__dict__` / MRO 的探测会先命中宿主那份，
        属性就被"遮住"了。已确认宿主无同名成员（`_scene_*` 都是下划线前缀）。
        """
        pet = self.__dict__.get('p')
        if pet is None:
            return False
        return bool(pet.__dict__.get('_scene_loaded')) and \
            pet.__dict__.get('current_scene') is not None

    def available_scenes(self):
        """索引里登记的全部场景 id（排序后）。未加载 → 空列表。"""
        index = self.p.__dict__.get('_scene_index') or {}
        return sorted((index.get('scenes') or {}).keys())

    def scene_info(self, scene_id):
        """索引里某场景的登记信息（dict）或 None。"""
        index = self.p.__dict__.get('_scene_index') or {}
        return (index.get('scenes') or {}).get(scene_id)

    # ------------------------------------------------------------------
    #  加载 / 切换（P0 骨架：加载可用，切换只更新状态）
    # ------------------------------------------------------------------
    def load(self, scene_dir_path=None):
        """读场景索引 + 加载默认场景（或保持当前场景）。

        **幂等**：重复调用只做一次 IO（由 `_scene_loaded` 守）。
        返回 True 表示"索引可用且已有一个当前场景"。

        为什么把"读索引"和"切场景"拆成两步：索引是**静态**的（跟着程序走），
        场景是**动态**的（会随用户操作切换）。合成一步会让"只想知道有哪些场景"
        的调用方也被迫切一次场景。

        永不抛：任何异常都只记日志并返回 False（P0 阶段场景系统**不是**关键路径，
        它失败绝不能让桌宠起不来 —— 与 search_summarizer / relationship 同一条纪律）。
        """
        pet = self.p
        try:
            if not pet.__dict__.get('_scene_loaded'):
                pet._scene_anchors = load_anchors(scene_dir_path)
                index = load_index(scene_dir_path)
                pet._scene_index = index
                pet._scene_loaded = True
                if not index.get('ok'):
                    _log.warning("场景索引不可用（场景系统降级为空态）: %s",
                                 index.get('error'))
                    return False

            index = pet.__dict__.get('_scene_index') or {}
            scenes = index.get('scenes') or {}

            # 已经站在某个场景里 → 不动（幂等）。切场景走 switch()。
            if pet.__dict__.get('current_scene') in scenes:
                return True

            target = index.get('default_scene')
            if target not in scenes:
                # 索引没有默认场景、或默认场景没登记 → 退而求其次取任意一个。
                # 用 sorted 而不是 dict 顺序：同一份索引在不同 Python 版本上
                # 迭代顺序一致（dict 自 3.7 起保序，但排序能杜绝"改一行 meta
                # 就换了个启动场景"这类难查的漂移）。
                target = sorted(scenes.keys())[0] if scenes else None
            if target is None:
                _log.warning("场景索引里没有任何场景，场景系统降级为空态")
                return False

            return self.switch(target, scene_dir_path=scene_dir_path,
                               _from_load=True)
        except Exception as e:
            _log.warning("场景系统加载失败（降级为空态）: %s", e)
            return False

    # ------------------------------------------------------------------
    #  相机（第44轮）
    # ------------------------------------------------------------------
    def init_camera(self, camera_size=None, border=None, scale=None):
        """建相机实例 + 从宿主读放大系数。**幂等**、**永不抛**。

        用户对操控的裁定：「人物走到中间后一直居中然后背景相对运动」
        ⇒ 用 `scene_camera.Camera`（居中式跟随，非视差）。

        为什么单独一个方法而不是塞进 `load()`：`load()` 是 P0 契约
        （「不切场景时零行为变化」），相机虽然也不注册定时器，
        但它是**渲染层的前置件**，放在独立方法里更容易在回归里单独断言
        "它到底有没有被调用"（防"模块写了没人用"复演 —— 本项目最贵的坑）。

        **不注册定时器、不改渲染路径、不调任何 Qt API** —— 与 P0 同一条纪律。
        """
        pet = self.p
        try:
            cam = pet.__dict__.get('_scene_camera')
            if cam is None:
                if camera_size is None:
                    camera_size = scene_camera.DEFAULT_CAMERA_SIZE
                if border is None:
                    border = scene_camera.DEFAULT_BORDER
                if scale is None:
                    scale = pet.__dict__.get('scene_scale', 1.0)
                cam = scene_camera.Camera(camera_size, border, scale)
                pet._scene_camera = cam
            else:
                # 已存在 → 只同步一次可能被外部改过的 scale（幂等）
                if scale is not None:
                    cam.set_scale(scale)
            pet.camera_rect = cam.rect
            return cam
        except Exception as e:
            _log.warning("相机初始化失败（渲染层降级为无相机）: %s", e)
            return None

    # -----------------------------------------------------------------
    #  第106/107轮 · 场景**全屏化**（「像原作全屏后的效果」，成对抬 size+scale）
    # -----------------------------------------------------------------
    #  用户原话（第106轮）：
    #    「我要的是类似游戏全屏的那种场景效果」
    #    「场景放大比例不需要我多说了吧，对了，如果场景占屏幕比例太不美观
    #      那就适当放大，当然，那意味着人物也要等比例放大」
    #  ★★ 用户原话（第107轮，**对第106轮的澄清**）：
    #    「场景是全屏，**不是跟随移动的窗口**，是像原作全屏后的效果似的」
    #    「按场景比例铺满、留黑边」
    #    「只有在桌面场景时才会有这些显示，其他任何场景都只是长今后，
    #      不透过桌面壁纸，图标任务栏等一切东西」
    #
    #  ⇒ 第106轮把它做成了「跟着桌宠跑的小窗口」（680×510 居中 + 四向钳制），
    #    第107轮改为**真全屏**：画布 = 整块屏幕、固定不动；画面 = 4:3 最大内接
    #    矩形、居中、四周填黑（见 `scene_camera.fit_fullscreen`）。
    #
    #  ★ 为什么只改 `camera.size` 就同时实现了"场景铺大"与"人物等比放大"：
    #    · `viewport_size()` 的上限 = `camera.size`（`min(base_w, w_px)`）
    #      ⇒ 抬高它，画布就能铺得更开；
    #    · `to_output()` 乘 `camera.scale` ⇒ 房间逻辑 `geo` 映射到**更多**输出像素
    #      （每逻辑单位占更多屏幕像素）；
    #    · **人物/灵魂的绘制指令走的是同一条 `to_output`**（与背景/物件同坐标系）
    #      ⇒ 它们自动**等比放大**，不需要单独调谁。这正是用户在 §44 定的
    #        「场景图与 ralsei 体积按同一比例等比放大」在数学上的表达。
    #    · `scoped_size() = size / scale` ⇒ 逻辑窗口维持 `320×240`
    #      （= 现实世界房间原尺寸）⇒ **相机看到的房间范围不变**，只是画得更大。
    #      ⚠️ 这两条要**成对**调：只抬 size 不调 scale，每逻辑单位的像素数不变，
    #         "房间没变大、只是能看更多房间"；只抬 scale 不抬 size，画布不铺开。
    # -----------------------------------------------------------------

    def fit_camera_to_screen(self, screen_size, pet_scale=None, desktop=False):
        """把相机输出设为屏幕内**4:3 内接矩形 × `SCENE_FIT_FRACTION`**（场景全屏化核心）。

        ★★★ 第110轮：**不再是"最大"内接矩形**了。用户看过第107轮的成品后说
        「**别这么大啊**」+「**到刚才的一半才好一些**」⇒ 画面 = 最大内接矩形
        **再乘 `scene_camera.SCENE_FIT_FRACTION`（= 0.5）**，四周留更多黑边。
        这个比例是唯一自由度，写在 `scene_camera` 里（纯数据层，可单测）；
        本方法只负责把它喂给 `fit_fraction` 并落 `set_size` / `set_scale`。

        :param screen_size: 屏幕 `(w, h)` 像素（物理屏或可用区，见调用方）。
        :param pet_scale: ★ 第107轮 —— 宠物放大倍率。给了它，逻辑窗口（可见范围）
            会**随宠物同比例收窄** ⇒ 用户口径「适当放大宠物，**然后场景也随之放大**」
            落地为"宠物与场景在屏幕上**同倍率**放大"。
            `None` ⇒ 保持第106/107轮基础口径（`scoped = 320×240`，可见范围不变）。
        :return: `(out_w, out_h, ox, oy)` —— 相机输出尺寸 + 该画面相对屏幕的
                 居中偏移（供画布 `set_output_offset` 用）；没相机 / 参数非法
                 → `None`（**不猜、不伪装**）。

        ★★ `pet_scale` 的数学（第107轮唯一新增的自由度，务必理解）
        -------------------------------------------------------
        ⚠️ **第107轮修正**：`pet_scale` **不再**改变逻辑窗口（`scoped_size`）。
        初版让 `scoped_w = 320/k`，结果是"相机被推近 k 倍" —— 逻辑窗口从
        320×240 缩到 107×80（k=3），画面只剩房间一小块，**不是**用户要的
        「场景也随之放大」（那叫"镜头拉近"，不叫"场景放大"）。

        正确模型（本版）：
          · `scoped_w/h` **恒锁 320×240** ⇒ 相机看到的房间范围**不变**；
          · `scale = out_w / 320` = 屏幕能给的放大（4:3 内接矩形 × 比例决定）；
          · `pet_scale` 只回写宿主 `pet.scene_scale`（供自省），**不参与**
            这里的几何 —— 宠物的屏幕大小由**渲染端** `_cached_scale_factor` 管，
            场景的屏幕大小由 `scale` 管；两者"看起来一起变大"是因为
            `main.py` 把 `_cached_scale_factor` 设为与 `scale` 同量级
            （见 `set_pet_scale` 的说明：宠物倍率是**相对场景**的倍率）。

        ⇒ 所以本方法的 `pet_scale` 参数**仅用于日志/自省**，不接受它改变几何。
          保留参数是为了让调用方接口稳定（将来若要做"镜头拉近"再启用）。
        """
        pet = self.p
        try:
            cam = pet.__dict__.get('_scene_camera')
            if cam is None:
                return None
            try:
                sw = float(screen_size[0])
                sh = float(screen_size[1])
            except (TypeError, ValueError, IndexError):
                return None
            if sw <= 0 or sh <= 0:
                return None
            # 逻辑窗口 = size/scale。基线锁定在"原作现实世界 320×240"⇒ 4:3。
            base_w, base_h = scene_camera.DEFAULT_CAMERA_SIZE
            scoped_w = base_w / 2.0          # 320
            scoped_h = base_h / 2.0          # 240
            room_ratio = scoped_w / scoped_h  # 4:3
            # ★★★ 第110轮：画面 = 最大 4:3 内接矩形 **再乘 `SCENE_FIT_FRACTION`**。
            #   用户口径「别这么大啊」+「到刚才的一半才好一些」⇒ 0.5 砍半。
            #   ⚠️ 必须走 `fit_fraction`（内部按**整块屏幕**重算居中偏移），
            #      **不能**写成 `fit_fullscreen(sw*fr, sh*fr, ratio)` —— 那会把
            #      居中偏移算成"相对半块屏"，画面会偏到左上角（见其 docstring）。
            fit = scene_camera.fit_fraction(sw, sh, room_ratio,
                                            scene_camera.SCENE_FIT_FRACTION)
            if not fit:
                return None
            out_w, out_h, ox, oy = fit
            # ★★★ 第200轮实测结论（真机复现，别再试第二遍）：
            #   这里**不能**把视口直接放大到整屏。相机链的契约是
            #   「逻辑窗口恒锁 320x240」（第107轮）：plan_viewport 会把视口
            #   收缩到房间像素，scoped_size() 也恒等于 320x240。
            #   只放大 size 的后果：房间被算成 1152x720、门被钉到屏幕边，
            #   但取景框仍是 320x240 ⇒ 四扇门全被 visible_in_view 剔除
            #   ⇒ behind 为空 ⇒ 画布被判为"空的"而隐藏
            #   ⇒ **门和本体一起消失**（比不贴边更糟）。
            #   ⇒ 门要贴屏幕边，必须先解除这条恒锁（= 改契约，影响所有场景），
            #     单独一轮做。desktop 形参保留备查。
            new_scale = out_w / scoped_w
            cam.set_size((out_w, out_h))
            # ★ 必须同帧写 scale：它决定"每逻辑单位占多少输出像素"（= 放大）。
            cam.set_scale(new_scale)
            pet.scene_scale = cam.scale       # 回写宿主（自省/日志用；单一真源仍是相机）
            # ★ 偏移也回写宿主：画布每帧要读它（`_update_scene_layer`）。
            pet._scene_output_offset = (ox, oy)
            _log.info('场景全屏化：画面 %dx%d（占屏 %.0f%%×%.0f%%，比例 %.2f，偏移 %d,%d），scale=%.3f',
                      out_w, out_h, 100.0 * out_w / sw, 100.0 * out_h / sh,
                      scene_camera.SCENE_FIT_FRACTION, ox, oy, cam.scale)
            return (out_w, out_h, ox, oy)
        except Exception as e:
            _log.warning('场景全屏化失败（保持原相机尺寸）: %s', e)
            return None

    def camera_follow(self, room_rect, target_rect):
        """让相机跟随目标并写回 `pet.camera_rect`。没相机 → `None`（不伪装）。

        P1 渲染层每帧调它；P0 期零消费者。
        """
        pet = self.p
        cam = pet.__dict__.get('_scene_camera')
        if cam is None:
            return None
        try:
            rect = cam.follow(room_rect, target_rect)
            pet.camera_rect = rect
            return rect
        except Exception as e:
            _log.warning("相机跟随失败: %s", e)
            return None

    # ------------------------------------------------------------------
    #  渲染层（第44轮 P1）—— 只出"绘制指令"，一笔都不画
    # ------------------------------------------------------------------
    def load_geometry(self, scene_dir_path=None):
        """读 `_room_geometry.json` → 房间世界几何表。**幂等**、**永不抛**。

        为什么独立于 `load()`：房间几何是**渲染层专属数据**（相机钳制/背景铺排/
        物件裁剪）。索引（`load()`）失败 = 没有场景可去；几何失败 = 场景都在、
        只是"房间多大不知道"，渲染退化为"一屏一房间"。两者的失败面不重叠，
        合在一起会让后者拖垮前者。

        返回 `{rooms: {...}, error: str|None}` 形状（与 `load_index` 同一约定：
        **永远返回同一种 dict**，调用方不必防 None）。
        """
        pet = self.p
        result = {'rooms': {}, 'error': None}
        try:
            if not pet.__dict__.get('_geometry_loaded'):
                path = os.path.join(scene_dir_path or scenes_dir(), '_room_geometry.json')
                raw = None
                try:
                    with open(path, 'r', encoding='utf-8') as fh:
                        raw = json.load(fh)
                except Exception:
                    raw = None
                if isinstance(raw, dict) and isinstance(raw.get('rooms'), dict):
                    rooms = {}
                    for k, v in raw['rooms'].items():
                        if isinstance(v, dict) and isinstance(v.get('w'), int) \
                                and isinstance(v.get('h'), int):
                            rooms[k] = v
                    result['rooms'] = rooms
                else:
                    result['error'] = '_room_geometry.json 不存在或格式不符'
                    _log.warning("房间几何表不可用（渲染退化为'一屏一房间'）: %s",
                                 result['error'])
                pet._scene_geometry = result['rooms']
                pet._geometry_loaded = True
            else:
                result['rooms'] = pet.__dict__.get('_scene_geometry') or {}
            return result
        except Exception as e:
            _log.warning("房间几何表加载失败（渲染退化）: %s", e)
            result['error'] = str(e)
            return result

    def plan_frame(self, tick=0, sprite_size=None, bubbles=None):
        """产出这一帧的绘制指令清单（**纯数据**，由 Qt 壳去画）。

        返回 `[]` 的四种情况（都**不是错误**，是"这一刻没东西可画"）：
        场景未加载 / 相机未 follow / 几何表读不到（此时相机退化为视口大小，
        仍会画占位）/ `scene_render.plan_frame` 内部判定无交集。

        ★ 第50轮：`bubbles`（「谁被装在光世界的扭蛋球里」）原样转发给
        `scene_render.plan_frame` —— 本层**不解释**它（保持"控制器只转发、
        渲染层只算几何"的分工）。缺省 ⇒ 不产球指令，老调用方零行为变化。

        ⚠️ **不在这里调 Qt**：本方法只算几何。真正的 `QPainter` 调用在
        `main.py` 的绘制壳里 —— 这样本方法能被回归锁逐条断言（第 44 轮
        实测离屏渲染在沙箱里不稳定，所以"能断言计划"比"能截屏"更可靠）。
        """
        pet = self.p
        scene = pet.__dict__.get('_scene_state')
        cam = pet.__dict__.get('_scene_camera')
        geo = pet.__dict__.get('_scene_geometry') or {}
        try:
            return scene_render.plan_frame(scene, cam, geo, tick=tick,
                                          sprite_size=sprite_size,
                                          bubbles=bubbles)
        except Exception as e:
            _log.warning("渲染计划生成失败（本帧不画）: %s", e)
            return []

    def plan_viewport(self):
        """这一帧的**画布像素尺寸** `(w, h)` —— Qt 壳按它 `resize()` 自身。

        与 `plan_frame()` 分开（不是它的一部分）：画布尺寸是**容器属性**，
        指令是**内容**。分开的两个好处：
          · `render_summary()` 的计数不会把画布算成一条指令（否则回归锁要写特例）；
          · "尺寸算错"和"内容算错"在回归里可分别断言。

        收缩语义见 `scene_render.viewport_size()`：小房间收缩到房间像素、
        大房间用相机像素（两轴独立）。
        """
        pet = self.p
        scene = pet.__dict__.get('_scene_state')
        cam = pet.__dict__.get('_scene_camera')
        geo = pet.__dict__.get('_scene_geometry') or {}
        try:
            return scene_render.plan_viewport(scene, cam, geo)
        except Exception as e:
            _log.warning("画布尺寸计算失败（退化为相机尺寸）: %s", e)
            if cam is not None:
                return (int(cam.size[0]), int(cam.size[1]))
            return (0, 0)

    def render_summary(self, tick=0):
        """当前帧绘制计划的一行中文摘要（自省/日志用）。"""
        return scene_render.plan_summary(self.plan_frame(tick=tick))

    def switch(self, scene_id, scene_dir_path=None, _from_load=False):
        """切到 `scene_id`。成功返回 True。

        P0 行为 = **只更新宿主状态**（`current_scene` / `_scene_state` /
        `scene_objects`），**不动画面**。这不是偷懒，而是"零行为变化"验收标准
        的直接要求：P0 的判据是 G2 1169 PASS 逐字节不动，任何真的改画面/改窗口
        的动作都会让这个判据失效，从而**掩盖**后续 P1 的真实回归。

        P1 会在这里接上：背景窗口 → 物件绘制 → 深度排序 → 转场 → BGM。
        转场要借原作 `obj_dw_transition` 的"剪影走门 + 音高 0.1→1.0"，
        但**不抄**它的 640×480 锁画布 / 一屏一房间。

        失败语义（重要）：**切失败时保持当前场景不变**，而不是切到空场景 ——
        "切场景失败"若表现成"世界突然变白"，用户会以为存档坏了。
        """
        pet = self.p
        try:
            if not pet.__dict__.get('_scene_loaded') and not _from_load:
                # 允许直接 switch 而不先 load（调用方图省事时也能work）。
                self.load(scene_dir_path)

            index = pet.__dict__.get('_scene_index') or {}
            scenes = index.get('scenes') or {}
            if scene_id not in scenes:
                _log.warning("要切换的场景 %r 未登记在索引里，保持当前场景", scene_id)
                return False

            # ★ 把**登记行**一起交给数据层：场景数据有两个来源（独立文件 / 区域分片），
            #   数据层要靠 entry 里的 chapter_id/area_id 才知道去读哪一片。
            #   不给它的话，926 个"住在分片里"的场景会全部加载失败。
            scene = load_scene(scene_id, scene_dir_path, entry=scenes.get(scene_id))
            if scene is None:
                _log.warning("场景 %r 定义加载失败，保持当前场景", scene_id)
                return False

            scene.dir_path = scene.dir_path or scenes_dir(scene_dir_path)

            # 状态一次性写完（不留"改了一半"的中间态）。
            # ★★★ 第186轮：**先记来路再覆盖**。`_scene_prev` 是"上一个场景 id"，
            #   给门路由的 `when_prev` 用（电梯按"你从哪层来"分四支）。
            #   ★ 只在真的切成功时记（下面两行 load 失败时已经 return 了）；
            #   ★ 同场景重入时不改（保持更早那个来路）—— 那才是"我从哪儿来的"。
            _prev = pet.__dict__.get('current_scene')
            if isinstance(_prev, str) and _prev and _prev != scene_id:
                pet._scene_prev = _prev
            pet._scene_state = scene
            pet.current_scene = scene_id
            # ★第45轮：把当前**章**也投影成宿主状态 —— 寻路的②（目的地定位）
            #   要拿它消歧（"去医院"时人在 ch1，绝不该被送到 ch5 的花园医院）。
            #   从 SceneState 取（它有 chapter_id），取不到给 None（不伪造）。
            _ch = getattr(scene, 'chapter_id', None)
            pet._scene_chapter_id = _ch if isinstance(_ch, str) and _ch else None
            # `scene_objects` = "当前可见物件缓存"。**这里不能现算** —— 算它必须有
            # screen_rect（入口是 `resolve_objects(screen_rect)`），而切场景时拿不到。
            # ⇒ 显式清空，避免把上一个场景的物件残影留给渲染层。
            # ⚠️ 旧写法是 `self.refresh_objects() if hasattr(self, 'refresh_objects') else []`：
            #    `refresh_objects` **全仓没有任何定义** ⇒ `hasattr` 恒假 ⇒ 永远走 `[]`
            #    —— 形如"在刷新"，实则空转（第 38 轮复检删除）。
            #    P1 的渲染层请直接调 `resolve_objects(screen_rect)` 来填这个字段。
            pet.scene_objects = []
            # ★ 第48轮：切场景后**通知宿主的钩子**（道具域切换 / 可交互物重建）。
            #   为什么不在这里直接调道具系统：本文件的 import 面被
            #   `verify_scene_p0` 的 A6 白名单锁着（只准标准库 + 零依赖数据层），
            #   加一个业务 import 会把那条闸打红。所以走**鸭子类型的回调**：
            #   宿主往 `_scene_switch_hooks` 里塞函数，本方法只负责叫它们。
            #   ⚠️ 宿主没挂钩子时（列表为空）这里是**零行为** —— 这是刻意的：
            #      P0 的"不切场景时零行为变化"判据不能被这行破坏。
            self._fire_switch_hooks(scene_id, scene)
            return True
        except Exception as e:
            _log.warning("切换到场景 %r 失败（保持当前场景）: %s", scene_id, e)
            return False

    def _fire_switch_hooks(self, scene_id, scene):
        """把"切完了"这件事通知宿主。**任何钩子抛异常都不许影响切换结果**。

        钩子签名：`hook(scene_id, scene)`；返回值忽略（只看副作用）。
        逐个 try 是为了"一个钩子坏掉不影响其它钩子"——本项目多次踩过
        "一个可选组件把主路径拖垮"。
        """
        hooks = self.p.__dict__.get('_scene_switch_hooks') or ()
        for hook in list(hooks):
            try:
                hook(scene_id, scene)
            except Exception:
                _log.exception('场景切换钩子 %r 抛异常（已吞掉，切换本身已成功）', hook)

    def resolve_objects(self, screen_rect):
        """算出当前场景在 `screen_rect` 下该画的物件（已排序、已带屏幕坐标）。

        P0 里**没有调用方** —— 它是给 P1 的渲染层准备的入口，现在就先摆好，
        免得 P1 又去 `main.py` 里另写一遍几何计算（本项目最贵的坑是
        「函数写对了但产品用不上」，所以接口先立、消费者后到，且靠回归锁
        保证函数本身是对的）。
        """
        scene = self.p.__dict__.get('_scene_state')
        if scene is None:
            return []
        anchors = self.p.__dict__.get('_scene_anchors') or {}
        # 场景自带的锚点**优先于**全局锚点表（更具体的赢）。
        merged = dict(anchors)
        merged.update(getattr(scene, 'anchors', None) or {})
        return visible_objects(scene, screen_rect, merged)

    def description(self):
        """当前场景的一句话中文描述（`''` = 无话可说，调用方应整段不注入）。"""
        scene = self.p.__dict__.get('_scene_state')
        if scene is None:
            return ''
        return scene.describe()

    # ------------------------------------------------------------------
    #  路由（"什么语境下去哪"）—— 数据在 assets/scenes/_routes.json
    # ------------------------------------------------------------------
    def load_routes(self, scene_dir_path=None):
        """读路由表（**幂等**，由 `_routes_loaded` 守）。返回 True 表示可用。

        与 `load()` 分开是因为两者的失败**互不影响**：索引没读上 = 没有任何
        场景可去（整个场景系统降级）；路由表没读上 = 场景都在、只是"没有
        自动走的理由"（用户手动切场景照常可用）。合成一个会让后者拖垮前者。
        """
        pet = self.p
        try:
            if not pet.__dict__.get('_routes_loaded'):
                routes = scene_routing.load_routes(scene_dir_path)
                pet._scene_routes = routes
                pet._routes_loaded = True
                if not routes.get('ok'):
                    _log.warning("路由表不可用（自动换场景降级为不换）: %s",
                                 routes.get('error'))
                    return False
            return bool((pet.__dict__.get('_scene_routes') or {}).get('ok'))
        except Exception as e:
            _log.warning("路由表加载失败（自动换场景降级为不换）: %s", e)
            return False

    def context_snapshot(self, extra=None):
        """打包**当前语境**，交给 `scene_routing.match()` 判定该不该换场景。

        这是"路由层"与"宿主"之间**唯一**的数据接口 —— 路由模块不认识桌宠，
        它只吃这个 dict（见 `scene_routing._match_one` 认的键）。

        已填的键：

          · `scene_id` / `area_id` / `chapter_id` —— 从当前 SceneState 取
            （没有当前场景时一律 `None`，规则里写 `when_scene` 就不会命中）。
          · `mood` —— 宠物心情。**从 `emotion_system` 投影**，取不到就是
            `None`（**不伪造一个 'neutral'** —— 那会让"我不知道心情"静默地
            匹配上 `when_mood: neutral` 的规则，是设计律 1 的变体）。
          · `keywords` —— 语境关键词集合。**取不到就是空集合**，同理。

        `extra` 里的键**覆盖**上面推导出来的值（调用方明确知道语境时以它为准）。

        ⚠️ 全部字段都做了"取不到给 None"处理，**本方法永不抛**：路由是锦上添花，
        它失败绝不能让对话/移动这些主路径崩掉。
        """
        ctx = {
            'scene_id': None,
            'area_id': None,
            'chapter_id': None,
            'mood': None,
            'event': None,
            'keywords': set(),
        }
        try:
            scene = self.p.__dict__.get('_scene_state')
            if scene is not None:
                ctx['scene_id'] = getattr(scene, 'scene_id', None)
                ctx['area_id'] = getattr(scene, 'area_id', None)
                ctx['chapter_id'] = getattr(scene, 'chapter_id', None)

            # 心情：emotion_system 的 API 面在不同轮次有变动，这里用**鸭子类型**
            # 探测（有 current_mood 属性或 get_mood() 方法都接受），探测不到就
            # 保持 None —— 不去猜、不去造。
            # ★★ 第245轮（全量审查 · 中）：真源是 `EmotionSystem.get_current_emotion()`
            #   → `(主导情绪, 强度)`；`current_mood` / `get_mood()` 全仓都不存在 ⇒
            #   原来这两条探测恒落空、`ctx['mood']` 恒 None（`when_mood` 规则永不命中）。
            #   新增第三条探测（排在最后，前两条兼容面保持原样）。
            emo = self.p.__dict__.get('emotion_system')
            if emo is not None:
                mood = getattr(emo, 'current_mood', None)
                if mood is None:
                    getter = getattr(emo, 'get_mood', None)
                    if callable(getter):
                        try:
                            mood = getter()
                        except Exception:
                            mood = None
                if not (isinstance(mood, str) and mood):
                    getter = getattr(emo, 'get_current_emotion', None)
                    if callable(getter):
                        try:
                            got = getter()
                            if isinstance(got, (tuple, list)) and got:
                                mood = got[0]
                        except Exception:
                            mood = None
                if isinstance(mood, str) and mood:
                    ctx['mood'] = mood
        except Exception as e:
            _log.debug("语境打包（读取场景/心情）失败，用默认空语境: %s", e)

        if isinstance(extra, dict):
            for key, value in extra.items():
                if value is not None:
                    ctx[key] = value
        return ctx

    def pick_route(self, extra=None, scene_dir_path=None):
        """判定**当前语境该走哪条路**。返回命中的 route（dict）或 `None`。

        返回 `None` = 「没有任何理由换场景」—— 调用方应原地不动，
        **不要**拿它去 switch（`switch(None)` 会失败并把日志刷满 warning）。

        P0 阶段本方法**没有自动调用方**（不注册定时器、不在事件里挂钩），
        这是"零行为变化"验收的要求。P1 才由 ai_driver / 事件链路调用它。
        """
        try:
            if not self.load_routes(scene_dir_path):
                return None
            routes = self.p.__dict__.get('_scene_routes') or {}
            return scene_routing.match(routes, self.context_snapshot(extra))
        except Exception as e:
            _log.warning("路由判定失败（不换场景）: %s", e)
            return None

    def follow_route(self, extra=None, scene_dir_path=None):
        """判定 + 执行：有路走就切过去。返回切过去的 `scene_id` 或 `None`。

        语义（重要）：**已经站在目标场景里时返回 None**。否则每次调用都会
        "切到自己"，日志被刷满、且 P1 接上转场动画后会**原地重播转场**。
        这个判断放在这里而不是 `switch()` 里 —— `switch()` 显式切到当前场景
        应该仍然算一次调用（用户点 UI 里"回到桌面"时转场该播）。

        目标场景**未登记**时（比如路由表写了 but _index 里没有）→ 保持原地，
        返回 None 并把原因记进日志。切到一个不存在的场景会走 `switch()` 的
        失败分支，那里会 warning，但调用方拿到的是 False、看不出"是路由表写错
        了还是场景文件坏了"——所以这里先自己筛一道。
        """
        route = self.pick_route(extra, scene_dir_path)
        target = scene_routing.route_target(route)
        if not target:
            return None
        if target == self.p.__dict__.get('current_scene'):
            return None
        index = self.p.__dict__.get('_scene_index') or {}
        if target not in (index.get('scenes') or {}):
            _log.warning("路由指向的场景 %r 未登记在索引里（保持当前场景）", target)
            return None
        # 理由暂存进宿主：P1 的 AI 注入与转场文案都要用它（见 scene_routing
        # 的 route_reason 文档）。P0 没有消费者，但**先落状态**，免得 P1 又
        # 回头改这里（"函数写对了但产品用不上"的反面：先把数据备好）。
        self.p._scene_route_reason = scene_routing.route_reason(route)
        return target if self.switch(target, scene_dir_path) else None

    def destinations(self):
        """当前**可达**的场景清单（已过滤掉未登记的）。给 AI 的"我能去哪"。"""
        try:
            if not self.load_routes():
                return []
            routes = self.p.__dict__.get('_scene_routes') or {}
            return scene_routing.destinations(
                routes, self.p.__dict__.get('_scene_index'))
        except Exception as e:
            _log.warning("可达场景枚举失败: %s", e)
            return []

    def destinations_text(self):
        """可达场景的中文清单（`''` = 没有 → 调用方应**整段不注入**）。"""
        try:
            if not self.load_routes():
                return ''
            routes = self.p.__dict__.get('_scene_routes') or {}
            return scene_routing.describe_destinations(
                routes, self.p.__dict__.get('_scene_index'))
        except Exception as e:
            _log.warning("可达场景描述生成失败: %s", e)
            return ''

    # -----------------------------------------------------------------
    #  第45轮 · 自主寻路（"语境说去教堂 → 自己走过去"）
    #
    #  ★ 这三个方法**全部只读**：加载数据 + 算计划，**不 switch、不起定时器**。
    #    与第 38 轮路由层"零行为变化"是同一条纪律 —— 计划算出来了，
    #    但"要不要真的走"由 P1 的 AI 决策链决定（用户口径见第45轮报告 §6）。
    # -----------------------------------------------------------------

    def load_pathfind_data(self, scene_dir_path=None):
        """加载寻路所需的三份数据（别名表 / 房间图）。**幂等**，返回是否可用。

        ⚠️ 为什么单独一个方法而不是塞进 `load_routes()`：三份数据用途不同、
        失败后果也不同 —— 别名表缺失只让 ② 退化（纯场景名匹配），
        房间图缺失只让 ③ 退化（只能走一步）。**分开加载 = 分开降级**。
        """
        pet = self.p
        try:
            if not pet.__dict__.get('_pathfind_loaded'):
                pet._scene_aliases = scene_pathfind.load_aliases(scene_dir_path)
                pet._scene_room_graph = scene_pathfind.load_room_graph()
                pet._pathfind_loaded = True
                if not pet._scene_aliases.get('ok'):
                    _log.info("别名表不可用（目的地匹配退化为纯场景名）: %s",
                              pet._scene_aliases.get('error'))
                if not pet._scene_room_graph.get('ok'):
                    _log.info("房间图不可用（多跳寻路退化为直连）: %s",
                              pet._scene_room_graph.get('error'))
        except Exception as e:
            _log.warning("寻路数据加载失败（寻路不可用）: %s", e)
            return False
        return bool(pet.__dict__.get('_scene_room_graph', {}).get('ok'))

    def resolve_destination(self, target):
        """② 语义定位：把『教堂』这类词翻成一个/一组场景（**只读**）。

        返回 `scene_pathfind.resolve_target()` 的结果。多解时 `ambiguous=True`
        且 `scene_id=None` —— 调用方（或 AI）需要自己选（**不替用户决定**）。
        """
        try:
            if not self.load_pathfind_data():
                # 房间图不可用不影响②，这里**不 return** —— 别名表可能仍可用。
                pass
            aliases = (self.p.__dict__.get('_scene_aliases') or {}).get('entries') or {}
            chapter = self.p.__dict__.get('_scene_chapter_id')
            return scene_pathfind.resolve_target(
                target, self.p.__dict__.get('_scene_index'), aliases,
                current_chapter=chapter)
        except Exception as e:
            _log.warning("目的地定位失败: %s", e)
            return {'ok': False, 'scene_id': None, 'candidates': [],
                    'ambiguous': False, 'error': str(e)}

    def plan_route_to(self, target):
        """①②③ 串起来：从**当前场景**出发，规划去 `target` 的路线（**只读**）。

        返回 `scene_pathfind.plan_from_text()` 的结果形状（见其 docstring）。
        走不到 → `ok=False` + `error`（**如实报告，不就近凑**）。
        """
        try:
            self.load_pathfind_data()
            pet = self.p
            aliases = (pet.__dict__.get('_scene_aliases') or {}).get('entries') or {}
            graph = pet.__dict__.get('_scene_room_graph') or {}
            return scene_pathfind.plan_from_text(
                target, pet.__dict__.get('_scene_index'), graph, aliases,
                current_scene_id=pet.__dict__.get('current_scene'))
        except Exception as e:
            _log.warning("路线规划失败: %s", e)
            return {'ok': False, 'goal': None, 'scene_id': None, 'ambiguous': False,
                    'candidates': [], 'path': [], 'steps': [], 'hops': 0,
                    'error': str(e)}

    def plan_route_text(self, target):
        """把路线计划拼成给 AI 看的自然语言（`''` = 不可用 → 整段不注入）。"""
        try:
            return scene_pathfind.describe_plan(self.plan_route_to(target))
        except Exception as e:
            _log.warning("路线描述生成失败: %s", e)
            return ''

    def route_reason(self):
        """最近一次路由命中给出的理由（`''` = 没有）。"""
        return self.p.__dict__.get('_scene_route_reason') or ''

    # -----------------------------------------------------------------
    #  第76轮 · R0-1「一句话入口」：真的走起来
    #
    #  ★ 与上一段的区别（这是本项目最贵坑的收口）：
    #    第45轮把 ①②③ 写好了但**一个调用方都没有**（`follow_route` 0 次调用），
    #    于是"能看懂世界、不能走动"。本段给它接上**用户可见的入口**。
    #
    #  ★ 三条纪律（照抄既有口径，不新造）
    #    1. **不绕门禁**：一切换场景都走 `switch()`（它会校验场景登记在案）；
    #    2. **不伪造成功**：走不到就 `ok=False` + `error`（绝不"就近凑一个"）；
    #    3. **不猜目标**：`resolve_target` 多解时**不替用户选**，返回候选让调用方定。
    # -----------------------------------------------------------------

    def travel_to(self, target):
        """★ R0-1 主入口：把用户说的目的地**真的走过去**。

        :param target: 目的地词（中文如『城堡镇』『教堂』，或 scene_id）。
        :return: `{'ok','scene_id','hops','path','steps','error','ambiguous','candidates'}`

        行为分三层，**逐层降级但每层都如实报告**：
          ① 先 `plan_route_to(target)` 算多跳路径（章内、走原作门）；
          ② 路径不可用（跨章 / 房间未登记 / 无房间图）→ 退化为**直达**
             （`resolve_destination` 定位 + `switch`）—— 可达但不含逐门行走；
          ③ 连目标都定位不到 → `ok=False` + `error`（**不 switch**）。

        ★ 为什么允许"②直达"这个降级：多跳路径依赖 `_room_geometry` 与房间图，
          二者任一缺失时**整条寻路会算不出来**；而用户此刻的真实意图是
          "我要到那儿去" —— 直达能满足它。但**必须把 `route='direct'` 标出来**，
          免得调用方以为"走了门"（那会让后续的转场动画/理由文案说谎）。
        """
        result = {'ok': False, 'scene_id': None, 'hops': 0, 'path': [],
                  'steps': [], 'error': None, 'ambiguous': False,
                  'candidates': [], 'route': None}
        pet = self.p

        # ---- ① 多跳路径 ----
        try:
            plan = self.plan_route_to(target)
        except Exception as e:
            _log.warning('travel_to 规划失败（改试直达）: %s', e)
            plan = {'ok': False, 'error': str(e), 'candidates': []}
        result['ambiguous'] = bool(plan.get('ambiguous'))
        result['candidates'] = plan.get('candidates') or []
        if plan.get('ok'):
            sid = plan.get('scene_id')
            result.update({'ok': True, 'scene_id': sid,
                           'hops': plan.get('hops') or 0,
                           'path': plan.get('path') or [],
                           'steps': plan.get('steps') or [],
                           'route': 'path'})
            if sid == pet.__dict__.get('current_scene'):
                # 已经站在那儿了 —— **不重复 switch**（否则转场原地重播）。
                result['error'] = None
                _log.info('travel_to：已经在 %s 了，不动', sid)
                return result
            # ★★★ 第106轮：**逐跳走完**（用户口径「完整的走过去……也不是瞬移」）。
            #   改前这里只 `self.switch(sid)` 一次 ⇒ 18 跳的路线**只走最后一步**，
            #   中间 16 间房一帧都不出现（第105轮录屏实证：6 格对照图里每个
            #   场景只有一格）。`plan['steps']` 抄进返回值后无消费方 ——
            #   与第45轮 `follow_route` 零调用是**同一类坑的第二形态**
            #   （那次是"没调用方"，这次是"调用方只走了一步"）。
            walked = self.walk_steps(plan.get('steps') or [])
            result['walked'] = walked.get('visited') or []
            result['walk_aborted'] = walked.get('aborted_at')
            if not walked.get('ok'):
                result['ok'] = False
                result['error'] = ('路径算出来了但第 %s 跳走不过去'
                                   % (walked.get('aborted_at') or '?'))
            return result

        # ---- ② 直达降级 ----
        rv = self.resolve_destination(target)
        result['ambiguous'] = bool(rv.get('ambiguous'))
        result['candidates'] = rv.get('candidates') or []
        if not rv.get('ok'):
            result['error'] = rv.get('error') or plan.get('error') or '定位不到目的地'
            return result
        if rv.get('ambiguous'):
            result['error'] = '目标有 %d 个候选，需要指定' % len(result['candidates'])
            return result
        sid = rv.get('scene_id')
        if sid == pet.__dict__.get('current_scene'):
            result.update({'ok': True, 'scene_id': sid, 'route': 'direct'})
            return result
        if self.switch(sid):
            result.update({'ok': True, 'scene_id': sid, 'hops': 1,
                           'path': [pet.__dict__.get('current_scene'), sid],
                           'route': 'direct'})
            # 如实说明"这是直达，不是走门"（差异对用户可见，不藏）。
            result['error'] = None
            _log.info('travel_to：多跳寻路不可用（%s）⇒ 直达 %s',
                      plan.get('error'), sid)
        else:
            result['error'] = '直达切换失败: %r' % (sid,)
        return result

    # -----------------------------------------------------------------
    #  第106轮 · 逐跳行走（「不能瞬移」的落地）
    # -----------------------------------------------------------------
    #  用户原话（第106轮）：
    #    「不能瞬移到达一个地方 ok？」
    #    「完整的走过去，记住，如果我对里面任何一个人说，马上会桌面，
    #      那他们顶多是带着我一起非常快的按原路线返回也不是瞬移
    #      （相当于加快速度跑回来，也要全程）」
    #
    #  ★ 缺口（第105轮录屏实证）：`travel_to` 拿到 `plan['steps']` 后
    #    **只 `switch` 了终点一次** ⇒ 18 跳的路线只走最后一步，
    #    中间 16 间房一帧都不出现。对照图里每个场景只有一格。
    #
    #  ★ 本节只做一件事：**把 steps 一步一步走完**。它不改路线算法
    #    （`plan_route_to` 一个字没动），也不发明新拓扑 —— 只消费既有数据。
    # -----------------------------------------------------------------

    def walk_steps(self, steps, per_step_hook=None):
        """把 `plan['steps']` **逐跳真的走完**。**永不抛**。

        :param steps: `[{'from','to','door','reason'}, ...]`（`plan_from_text` 产）。
        :param per_step_hook: `callable(i, step) -> None`；每跳 `switch` **之后**调，
            给宿主一个"这一跳到了"的时机（转场音效 / 灵魂重建位 / 落点标记）。
            抛异常会被吞掉（同 `_fire_switch_hooks` 纪律：钩子坏掉不许拖垮走路）。
        :return::
            {'ok': bool,
             'visited': [scene_id, ...],   # **真的**切过去的场景（含起点，不含失败那跳）
             'aborted_at': int|None,       # 第几跳失败（0-based）；没失败 → None
             'error': str|None}

        ★ 三条纪律（与 `travel_to` 同源，逐条守住）：
          1. **不绕门禁**：每一跳都走 `self.switch()`（它会校验场景登记在案）
             —— 绝不直接写 `pet.current_scene`；
          2. **不伪造**：某一跳失败就**停在那儿**如实报告 `aborted_at`，
             既不跳过、也不"就近凑一个"（半个旅程会让人停在莫名其妙的地方，
             那比"哪也没去"更难查）；
          3. **链式校验**：`step['from']` 必须 == 当前场景。不等于说明路径与
             现实脱节（比如中途有人手动换了场景）⇒ 立即中止（不接着乱走）。

        ⚠️ 为什么逐跳而不是"整体一次 switch"：本方法存在的**唯一理由**就是让
           中间每一间房真的出现在渲染层（相机/背景/物件每跳都会重算一次）。
           若有人图快把它改回一次 `switch(sid)`，第105轮那种"6 格对照图、
           中间 16 间一帧没有"的缺口会**原样复现**。
        """
        out = {'ok': False, 'visited': [], 'aborted_at': None, 'error': None}
        pet = self.p
        try:
            if not steps:
                # 空 steps = 起点就是终点（0 跳）。这不是错误 —— 如实说"没走"。
                out['ok'] = True
                out['visited'] = [pet.__dict__.get('current_scene')]
                return out

            out['visited'].append(pet.__dict__.get('current_scene'))
            for i, step in enumerate(steps):
                if not isinstance(step, dict):
                    out['aborted_at'] = i
                    out['error'] = '第 %d 跳不是合法步骤' % i
                    return out
                want_from = step.get('from')
                nxt = step.get('to')
                cur = pet.__dict__.get('current_scene')
                if want_from and cur and want_from != cur:
                    # 路径与现实脱节 —— 停在当前场景，如实报告（不接着乱走）。
                    out['aborted_at'] = i
                    out['error'] = ('第 %d 跳的起点对不上（期望 %s，实际 %s）'
                                    % (i, want_from, cur))
                    _log.warning('walk_steps 中止：%s', out['error'])
                    return out
                if not nxt:
                    out['aborted_at'] = i
                    out['error'] = '第 %d 跳没有目标场景' % i
                    return out
                if not self.switch(nxt):
                    # 如实报告断点：**已经走过的那些房是真的走过**（visited 留着）。
                    out['aborted_at'] = i
                    out['error'] = '第 %d 跳切换失败: %r' % (i, nxt)
                    _log.warning('walk_steps 中止：%s', out['error'])
                    return out
                out['visited'].append(nxt)
                _log.info('逐跳行走 %d/%d：%s → %s（%s）',
                          i + 1, len(steps), want_from or '?', nxt,
                          step.get('door') or '')
                if per_step_hook is not None:
                    try:
                        per_step_hook(i, step)
                    except Exception:
                        _log.exception('逐跳钩子在第 %d 跳抛异常（已吞掉，行走继续）', i)
            out['ok'] = True
            return out
        except Exception as e:
            out['error'] = '逐跳行走内部错误: %s' % e
            _log.warning('walk_steps 异常: %s', e)
            return out

    def walk_route_home(self, home_scene='desktop', per_step_hook=None):
        """★ 第106轮：「马上回桌面」= **按原路线非常快地跑回来，也要全程**。

        用户原话：「如果我对里面任何一个人说，马上会桌面，那他们顶多是带着我
        一起**非常快的按原路线返回**也不是瞬移（相当于加快速度跑回来，也要全程）」。

        ★ 为什么不是"算一条新路"：用户说得很清楚 —— **原路线返回**。
          算新路会让人走一条从没走过的门（观感上"他怎么知道这条路"），
          而且新路可能更短 ⇒ 变成变相瞬移。所以本方法**只用既有的
          `plan_route_to` 反向**：先算出"从当前场景回 home"的逐跳路线，
          再交给 `walk_steps` 走完。

        :param home_scene: 家（默认 `'desktop'`）。目标是"回到这个场景"。
        :param per_step_hook: 同 `walk_steps`。
        :return: 同 `walk_steps` 的形状（外加 `'route_ok'` = 路线算出来没有）。
        """
        out = {'ok': False, 'visited': [], 'aborted_at': None, 'error': None,
               'route_ok': False}
        try:
            plan = self.plan_route_to(home_scene)
            if not plan.get('ok'):
                # 算不出路 → 如实说（**不**退化成瞬移：那正是用户禁止的）。
                out['error'] = plan.get('error') or '回家的路算不出来'
                _log.info('walk_route_home：回家路线不可用（%s）', out['error'])
                return out
            out['route_ok'] = True
            walked = self.walk_steps(plan.get('steps') or [],
                                     per_step_hook=per_step_hook)
            out.update(walked)
            out['path'] = plan.get('path') or []
            out['hops'] = plan.get('hops') or 0
            return out
        except Exception as e:
            out['error'] = '回家行走内部错误: %s' % e
            _log.warning('walk_route_home 异常: %s', e)
            return out

    def reachable_destinations(self, limit=24):
        """★ R0-1 菜单用：当前**可达的目的地清单**（`[{label, scene_id}]`）。

        为什么限定**章内**：原作门位移本就在章内（跨章要走暗之泉，是另一套）；
        把别的章的 166 个 `church_*` 全列出来对用户毫无意义（第45轮实测的教训）。

        ★ 第89轮修正（用户口径「我到现在都没看到能切换场景的门」）：
          只列**同章**会有一个致命盲区 —— **桌面（`desktop`）章只有它自己一间**
          （`_index.json` 实测 1 间），于是停在桌面时这里**恒返回 0**，
          「去…」菜单因为 `if dests:` 判空而**根本不出现** ⇒ 用户永远看不到入口。
          ⇒ 改为**两段式**：
            ① 同章内的其它场景（既有行为，原样保留）；
            ② **跨作品/跨章入口**（第89轮新增）：每个**其它章**只取**一个代表
               场景**（由 `_entry_scenes()` **从 `_index.json` 现算**，
               不硬编码一张会与索引脱钩的表）。它们**排在清单最前面**
               —— 否则 `limit` 一截，人在大章里就看不到"回桌面"了
               （第89轮实测过这个坑）。
          ② 的条数上限是**章数**（9），不会把 166 个 `church_*` 灌进菜单；
          代价是菜单多几项，换来"任何场景下都有路可走"。

        ★ 不返回"命令"而是返回**数据**：菜单层只负责显示与回调，
          目的地解析永远只走 `resolve_destination`（单一真源）。
        """
        out = []
        try:
            pool = scene_pathfind._scene_pool(self.p.__dict__.get('_scene_index'))
            cur_ch = self.p.__dict__.get('_scene_chapter_id')
            cur_sid = self.p.__dict__.get('current_scene')
            seen = set()
            for rec in pool:
                if cur_ch and rec.get('chapter_id') != cur_ch:
                    continue
                if rec.get('scene_id') == cur_sid:
                    continue
                sid = rec.get('scene_id')
                if sid in seen:
                    continue
                seen.add(sid)
                nm = rec.get('name') or sid
                out.append({'label': nm, 'scene_id': sid,
                            'chapter_id': rec.get('chapter_id')})
        except Exception as e:
            _log.warning('可达目的地枚举失败: %s', e)
            return []
        out.sort(key=lambda r: (r['chapter_id'] or '', r['label'] or ''))

        # ② 跨章 / 跨作品入口（第89轮）：每章一个代表场景。
        #
        # ★ 为什么跨章入口要**插在头部**而不是追加在末尾：
        #   `limit` 默认 24 —— 进到作品内时同章场景动辄 100+ 个，
        #   追加的话跨章入口会被 `out[:limit]` 整个截掉（第89轮实测：
        #   人在 ch1 时 `cross-chapter entries: []`，**回桌面的路消失**）。
        #   用户最需要的恰恰是"离开这一章"，所以它们排前面。
        #   条数上限 = 章数（9），不会淹没有意义的同章清单。
        cross = []
        try:
            cur_ch = self.p.__dict__.get('_scene_chapter_id')
            cur_sid = self.p.__dict__.get('current_scene')
            idx = self.p.__dict__.get('_scene_index')
            have = {r['scene_id'] for r in out}
            for ch, sid, label in _entry_scenes(idx):
                if sid == cur_sid or sid in have:
                    continue
                cross.append({'label': label, 'scene_id': sid, 'chapter_id': ch})
        except Exception as e:
            _log.warning('跨章入口枚举失败: %s', e)

        return (cross + out)[:limit]
