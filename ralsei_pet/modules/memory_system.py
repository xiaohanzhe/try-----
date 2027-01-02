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

import time
import json
import os
import re
import hashlib
import threading

try:
    from logger_utils import get_logger
    _log = logging.getLogger(_pet_logger_name(__name__))
except ImportError:  # 模块外独立导入时的降级
    import logging
    _log = logging.getLogger(_pet_logger_name(__name__))

try:
    from memory_graph import MemoryGraph, RecallBudget
except ImportError:  # 允许被包外单独导入
    import os as _os
    import sys as _sys
    _sys.path.append(_os.path.dirname(_os.path.abspath(__file__)))
    try:
        from memory_graph import MemoryGraph, RecallBudget
    except ImportError:      # 极端降级：图模块缺失时退化为"只有直接命中"
        MemoryGraph = RecallBudget = None

class MemorySystem:
    # ---------------------------------------------------------------- 参数
    # 拟人记忆的所有可调阈值集中在这里（改行为只改这里，不必翻方法体）。
    SCHEMA = 2
    MAX_FRAGMENTS = 240            # 日常小片段上限：超了先忘最弱的
    MAX_KEYS = 300                 # 关键记忆上限（关键记忆几乎不会被忘，这里是兜底）
    # ★★★ 第193轮：内在活动（`（盘算了一下）`）单独限额。
    #   为什么不与 MAX_KEYS 共用：内在活动每天能攒十几条，而"升级/成就/重要日子"
    #   是低频高价值 —— 混在一个池子里，先被挤掉的永远是后者（排序按 salience+last_at）。
    INNER_KEYS_MAX = 80            # 内在活动条数上限，超了丢最久没想起的
    MAX_DIGEST_DAYS = 60           # 保留最近 60 天的"日摘要"
    MAX_ASSOC_KEYS = 400           # 联想图词条上限
    ASSOC_PER_KEY = 12             # 每个词最多保留多少个联想邻居
    FRAGMENT_TEXT_MAX = 160        # 单条片段正文上限（控制文件体积）
    FORGET_STRENGTH_FLOOR = 0.08   # 强度低于此值的片段才允许被忘掉
    # ★ 第227轮：2 → 1.0 —— 四类记忆里"瞬时/短期"的片段会在 24 小时后开始淡出，
    #   必须**先压成日摘要再忘**（否则细节没了、梗概也没留下）。保护期 24h 与
    #   压缩阈值同为 1 天，且压缩（②）排在遗忘（③）之前 ⇒ 顺序有保证。
    DIGEST_AFTER_DAYS = 1.0        # 超过 1 天的日子压缩成"日摘要"
    KEEP_FULL_DAYS = 1.0           # 最近 1 天内不压缩、不遗忘
    RECALL_REINFORCE = 0.25        # 被想起一次，可回忆度提升的比例

    # ---- 第227轮：四类记忆（用户口径：生物书的瞬时 / 短期 / 长期 / 终身 + 遗忘曲线 + 侧重点）----
    #   · 瞬时（instant）：刚听到的、还没经过复述 —— τ 最短，不复述就淡掉；
    #   · 短期（short）：复述过 / 中等显著 —— 撑过当天；
    #   · 长期（long）：反复复述 / 很显著 —— 撑过几周；
    #   · 终身（permanent）：复述够多（或关键记忆）—— **不衰减、不遗忘**。
    #   遗忘曲线：strength(t) = strength0 · exp(-t / (τ · (0.5 + salience)))；
    #   括号里那个因子就是"侧重点"—— 越显著的事忘得越慢。
    MEMORY_TIERS = ('instant', 'short', 'long', 'permanent')
    TIER_TAU = {'instant': 2 * 3600.0, 'short': 24 * 3600.0,
                'long': 14 * 86400.0, 'permanent': None}
    TIER_FLOOR = {'instant': 0.05, 'short': 0.08, 'long': 0.08, 'permanent': 0.0}
    TIER_PROMOTE_REHEARSALS = {'instant': 2, 'short': 4, 'long': 8}
    TIER_LONG_SALIENCE = 0.85      # 初始显著度 ≥ 此值 ⇒ 直接进"长期"
    TIER_SHORT_SALIENCE = 0.50     # 初始显著度 ≥ 此值 ⇒ 直接进"短期"
    # ---- 第227轮：回溯型问句（217 F1）—— "你还记得我们之前聊过什么吗" 这类问句
    #   抽不出任何具体话题词，`_probe` 与摘要零重叠 ⇒ 放行最近 1 条日摘要。
    RECOLLECT_CUES = ('记得', '之前', '上次', '聊过', '说过', '以前', '回忆')
    # ---- 第227轮：关键记忆自动登记（重要的话要"终身"记住）----
    KEY_MEMORY_RE = re.compile(
        u'(记住|别忘了|别忘记|不要忘记|我叫|我的名字|我喜欢|我最喜欢|我讨厌|我的生日|我住在|我养了)')
    DEDUP_WINDOW = 2 * 3600.0      # 2 小时内重复出现的话 → 记"又说了一次"而不是新片段
    SAVE_THROTTLE = 2.0            # 自动落盘节流（秒），避免高频磁盘写

    # ---- 第198轮：记错机制（用户口径「真的会记偏，但重要的事不会」）----
    #   ★★★ 用**稳定哈希**而不是 random：同一件事每次都错成同一个样子（人也这样），
    #     而且回归**可重放**——随机数会让判据没法复现，这是硬伤。
    #   ★ 只作用于「非关键」的普通片段；`is_key` / `is_digest` / `PROTECTED_KINDS`
    #     / `inner` 一律零扰动（"重要的事不会记偏"）。
    MISFIRE_RATE = 0.30            # 约三成回忆会走样
    MISFIRE_SALT = 'ralsei-misfire-1'
    # 细节降级：只**删/改数量词**，绝不新增数字（否则就成了编造）
    MISFIRE_NUM_RULES = (
        (r'(\d{1,2})\s*[:：]\s*(\d{2})', ''),          # 15:30 → 去掉
        (r'(\d{1,3}|[一二两三四五六七八九十]{1,3})\s*次', '好几次'),
        (r'(\d{1,3}|[一二两三四五六七八九十]{1,3})\s*个', '几个'),
        (r'(\d{1,3}|[一二两三四五六七八九十]{1,3})\s*天', '好几天'),
    )
    # 时间漂移：往后推一档，只是"记不准"，不是编事实
    #   第三位 = 换完之后还保不保留"的<早上/晚上>"——
    #   "前几天晚上"通顺，"早些时候的晚上"不通顺（实测抓到的）。
    MISFIRE_TIME_RULES = (
        (u'今天', u'昨天', True),
        (u'昨天', u'前几天', True),
        (u'前天', u'前几天', True),
        (u'刚才', u'早些时候', False),
        (u'刚刚', u'早些时候', False),
        (u'今晚', u'前几天晚上', False),
        (u'今早', u'前几天早上', False),
    )

    # ---- 第十轮：关联图 / 检索管线 / 反馈与指标的参数 ----
    RECALL_BUDGET = dict(max_hops=3, max_nodes=64, max_edges_per_node=8,
                         max_paths=160, max_candidates=12, max_ms=120.0,
                         max_llm_calls=0, min_path_score=0.02)
    PPR_ITERS = 6                  # PPR 迭代次数（有界子图上很便宜）
    PPR_ALPHA = 0.15               # 重启概率：人也会"拉回最初的话题"
    PPR_MIX = 0.35                 # PPR 分与路径分的融合权重
    FEEDBACK_LR = 0.35             # 反馈学习率（边权）
    CONSOLIDATE_INTERVAL = 1800.0  # 离线巩固最小间隔（秒）
    MIN_PAGE_W = 0.30              # 节点权下限（把 hub 挡在路径外）
    RECALL_LOG_MAX = 8             # 保留最近几次召回的上下文（供反馈回填）
    MAX_VIA = 3                    # 一条回忆最多展示几个"联想到的中间词"
    PATH_GAIN = 1.0                # 路径分→关键词分的放大系数（1.0 表示直接命中仍占优）
    DIRECT_GAIN = 1.0              # 直接命中（cue 词本身）的基准分
    USED_SCORE_BONUS = 1.15        # 被用过一次的关键词，下次略微提权（反馈的即时体现）
    RERANK_OVERLAP = 0.6           # 重排去重：关键词 Jaccard 重叠 ≥ 此值视为"说的是同一件事"
    RERANK_MAX_PER_DAY = 3         # 重排去重：同一天最多留几条（防一次性刷屏；默认不卡死 limit=3）

    # ---- 第246轮（借鉴 Lysmor 的 memory_claim / persona_guard）：元记忆 + 冲突护栏 + 归档 ----
    #   ① 元记忆：同一句话，「事实 / 偏好 / 推断」的可信度不一样 —— 推断是"猜的"，
    #      召回渲染时必须带"是猜的"口径，不能把猜的当成对方说过的原话复述。
    CLAIM_TYPES = ('fact', 'preference', 'inference')
    CLAIM_INFERENCE_CUES = ('大概', '可能', '应该', '似乎', '好像', '估计', '想必', '看来',
                            '感觉', '恐怕', '说不定', '也许', '或许', '猜', '推测', '多半',
                            '八成', '像是', '有点像')
    CLAIM_PREFERENCE_CUES = ('喜欢', '爱喝', '爱吃', '讨厌', '偏爱', '习惯了', '最怕',
                             '受不了', '合胃口', '爱听', '爱玩', '最爱')
    CLAIM_UNCERTAIN_CUES = ('说不清', '没明说', '不确定', '好像没', '记不清')
    #   ② 冲突护栏：主张（总是/从来/再也不… 或 偏好）才可能互相取代；事件永不改写主张，
    #      否定事件只记「张力」，同一主张攒够 2 条才标 challenged（置信度 ×0.6）。
    CLAIM_MARKERS = ('总是', '从来', '永远', '再也不', '老是', '不会', '一直', '每次',
                     '都是', '从没', '从不')
    CLAIM_NEG_RE = re.compile(u'(不|没|别|讨厌|受不了|从不|从没|再也不)')
    CLAIM_STOP_WORDS = ('喜欢', '讨厌', '最爱', '爱喝', '爱吃', '爱听', '爱玩', '不爱',
                        '总是', '从来', '永远', '再也不', '再也', '老是', '不会', '一直',
                        '每次', '都是', '从没', '从不', '觉得', '感觉', '有点', '其实',
                        '真的', '很', '太', '最', '不', '没', '别')
    CLAIM_CHALLENGE_AT = 2         # ≥2 条否定事件才挑战一条主张
    CLAIM_TENSION_MAX = 6          # 一条主张最多记几条张力证据
    #   ③ 归档不删：忘掉的片段移进 archive（不参与召回/索引，可追溯），超上限才丢最旧的
    MAX_ARCHIVE = 200

    def __init__(self, parent, memory_dir=None):
        self.parent = parent

        # ---- 记忆存储位置（第九轮）----
        # 用户要求："记忆就储存在肖翰哲（E)里面就好（如果没检测到该设备那就临时存储
        # 在桌面上的 memory 文件夹里，等下次检测到这个设备接入后再把东西放进去，
        # 同时把桌面上的多余的记忆清除）"。位置决策与搬运都在 modules/memory_store.py。
        try:
            import memory_store
        except ImportError:  # 允许被包外单独导入
            import os as _os
            import sys as _sys
            _sys.path.append(_os.path.dirname(_os.path.abspath(__file__)))
            import memory_store
        self._store = memory_store
        if memory_dir:
            # ★★★ 第195轮：**允许指定独立目录**（每个 NPC 一人一库，见 people_memory）。
            #   默认 `None` ⇒ 走原来的设备探测，行为一字不变（老调用方零影响）。
            #   指定目录时**不做**"从桌面兜底搬运"：那是 Ralsei 本体的迁移逻辑，
            #   NPC 的库是新建的，把本体记忆搬进某个 NPC 的库就是串味。
            self.memory_dir = str(memory_dir)
            self._on_device = False
            self._device_dir = None
        else:
            self.memory_dir, self._on_device, self._device_dir = \
                memory_store.default_memory_dir()
            # 刚插上设备：先把桌面兜底目录里的记忆搬进来（搬完才加载）
            if self._on_device:
                try:
                    _mv = memory_store.migrate_from_fallback(self.memory_dir)
                    if _mv.get('moved'):
                        _log.info("记忆已从桌面搬入设备目录: %s", _mv)
                except Exception as e:
                    _log.warning("记忆搬运失败（继续使用当前目录）: %s", e)
        self.memory_file = memory_store.memory_file_in(self.memory_dir)
        # 旧版位置（本项目目录下的 memory.json）：新位置没有记忆时从这里继承，
        # 保证升级后"不失忆"。旧文件不删（它不在桌面，不会被"清理桌面记忆"波及）。
        # `RALSEI_LEGACY_MEMORY` 可指向别处（自检/迁移他机记忆时用）。
        # ★★★ 第195轮：**指定了独立目录（NPC 一人一库）就绝不许继承** ——
        #   否则每个 NPC 的空库第一次加载都会把 Ralsei 的旧记忆搬进来（串味）。
        if memory_dir:
            self._legacy_file = None
        else:
            self._legacy_file = os.environ.get('RALSEI_LEGACY_MEMORY') or os.path.join(
                os.path.dirname(os.path.abspath(__file__)), '..', 'memory.json')

        # 短期记忆
        self.short_term_memory = []
        self.max_short_term_memory = 100  # 增加短期记忆数量
        self.MAX_LONG_TERM_INTERACTIONS = 500  # 长期记忆交互历史上限
        
        # 扩展长期记忆
        self.long_term_memory = {
            'user_preferences': {},         # 用户偏好
            'important_dates': {},          # 重要日期
            'interaction_history': [],      # 交互历史
            'favorite_topics': {},          # 最喜欢的主题
            'disliked_topics': {},          # 不喜欢的主题
            'skill_levels': {},             # 技能等级
            'behavior_patterns': {},        # 行为模式
            'emotional_responses': {},      # 情绪反应模式
            'environmental_preferences': {}, # 环境偏好
            'relationship_history': []       # 关系历史
        }
        
        # 经验系统
        self.experience = 0
        self.level = 1
        self.experience_threshold = 100  # 升级所需经验值
        
        # 学习系统
        self.learning_rate = 0.3  # 学习率
        self.memory_strength = {}  # 记忆强度

        # ---- 拟人记忆层（第九轮）----
        # 人不是把所有对话逐字存着，而是：① 少量"关键记忆"长期清晰；② 大量"日常
        # 小片段"模糊易忘；③ 忘记时留下"那天大概聊了什么"的印象（日摘要）；
        # ④ 被重新提起时又会清晰起来（复习强化）；⑤ 靠零星片段能重构当时的场景。
        self.fragments = []        # 日常小片段（episodic）
        self.keys = []             # 关键记忆（永不主动遗忘）
        self.digests = {}          # 'YYYY-MM-DD' -> 那天的印象摘要
        self.archive = []          # 第246轮：被忘掉的片段归档（不参与召回，可追溯）
        # 关联图（第十轮）：分层边 + hub 惩罚 + PPR + 路径打分。
        # `self.assoc` 是**属性**，始终指向图里的边字典，落盘格式即 `{词: {邻词: 边记录}}`。
        self._graph = MemoryGraph() if MemoryGraph is not None else None
        # 召回评估（噪声率/有用率/成功率）与反馈闭环
        self.recall_stats = {'queries': 0, 'items': 0, 'used': 0,
                             'success_queries': 0, 'llm_calls': 0,
                             'by_tier_total': {}, 'by_tier_used': {},
                             'by_hop_total': {}}
        self.recall_metrics = {}
        self._recall_log = {}      # token -> 该次召回的路径/关键词（供反馈回填）
        self._recall_seq = 1
        self._last_consolidate = 0.0
        self._verifier = None      # 可选的 LLM 验证器（默认不接）
        self._lock = threading.RLock()   # 召回反馈可能来自后台线程
        self._next_id = 1
        self._index = {}           # 词 -> [片段下标]（内存索引，避免每次全表扫描）
        self._last_save_ts = 0.0

        # 初始化时加载记忆
        self.load_memory()

    # ------------------------------------------------------- assoc 属性代理
    # 图是唯一真相源；`assoc` 只是它的边字典视图。做成属性可避免"图内部
    # 换了字典对象、外部还指着旧引用"这类同步 bug（第十轮踩过）。
    @property
    def assoc(self):
        return self._graph.edges if self._graph is not None else {}

    @assoc.setter
    def assoc(self, value):
        self._graph = MemoryGraph(value) if MemoryGraph is not None else None

    def add_memory(self, memory_type, content, is_short_term=True):
        """添加记忆，根据隐私设置控制是否存储"""
        # 检查是否启用活动跟踪
        # 修复（B8）：原来只 hasattr 判存在，config_manager 被置 None 时 →
        # None.is_activity_tracking_enabled() → AttributeError（本方法外层无 try）。
        _cm = getattr(self.parent, 'config_manager', None)
        if _cm is not None:
            try:
                if not _cm.is_activity_tracking_enabled():
                    return
            except Exception as e:
                _log.debug("memory_system 隐私开关读取失败（按允许处理）: %s", e)

        memory = {
            'timestamp': time.time(),
            'type': memory_type,
            'content': content
        }
        
        if is_short_term:
            # 添加到短期记忆
            self.short_term_memory.append(memory)
            # 限制短期记忆数量
            if len(self.short_term_memory) > self.max_short_term_memory:
                self.short_term_memory.pop(0)
            # 第九轮：同一条短期记忆也落一份"日常小片段"，喂给拟人记忆层
            # （这样历史调用点不必改，片段层照样能积累）
            try:
                _text = content if isinstance(content, str) else \
                    ' '.join(str(v) for v in content.values()) \
                    if isinstance(content, dict) else str(content)
                self.add_fragment(_text, who='system', kind=memory_type)
            except Exception as e:
                _log.debug("memory_system 片段登记失败（已忽略）: %s", e)
        else:
            # 添加到长期记忆的交互历史
            self.long_term_memory['interaction_history'].append(memory)
            # 限制长期记忆交互历史长度
            if len(self.long_term_memory['interaction_history']) > self.MAX_LONG_TERM_INTERACTIONS:
                self.long_term_memory['interaction_history'] = self.long_term_memory['interaction_history'][-self.MAX_LONG_TERM_INTERACTIONS:]
            # 保存长期记忆
            self.save_memory()
    
    def get_recent_memory(self, memory_type=None, limit=10):
        """获取最近的记忆"""
        if memory_type:
            # 过滤特定类型的记忆
            filtered_memory = [m for m in self.short_term_memory
                               if isinstance(m, dict) and m.get('type') == memory_type]
        else:
            filtered_memory = self.short_term_memory
        
        # 返回最近的limit条记忆
        return filtered_memory[-limit:]
    
    def query_memory(self, query_params, memory_type='short_term'):
        """高级记忆查询功能，支持按多种条件检索记忆"""
        """
        支持的查询参数:
        - memory_type: 'short_term' 或 'long_term'
        - memory_types: 记忆类型列表，如 ['user_interaction', 'dialogue']
        - keywords: 关键词列表，如 ['游戏', '音乐']
        - time_range: 时间范围，如 (start_time, end_time)
        - emotion: 相关情感，如 'happy', 'sad'
        - limit: 返回结果数量限制
        """
        memories = self.short_term_memory if memory_type == 'short_term' else self.long_term_memory['interaction_history']
        
        filtered_memories = []
        
        # 应用过滤条件
        for memory in memories:
            match = True
            if not isinstance(memory, dict):
                continue
            
            # 按记忆类型过滤
            if 'memory_types' in query_params:
                if memory.get('type') not in query_params['memory_types']:
                    match = False
            
            # 按关键词过滤
            if match and 'keywords' in query_params:
                # 修复：content 可能是 dict（非字符串），直接 .lower() 会 AttributeError
                raw_content = memory.get('content', '')
                content = raw_content.lower() if isinstance(raw_content, str) else str(raw_content)
                keyword_match = False
                for keyword in query_params['keywords']:
                    if keyword.lower() in content:
                        keyword_match = True
                        break
                if not keyword_match:
                    match = False
            
            # 按时间范围过滤
            if match and 'time_range' in query_params:
                time_range = query_params.get('time_range')
                if not isinstance(time_range, (list, tuple)) or len(time_range) != 2:
                    _log.debug("query_memory: 非法的 time_range 格式，跳过时间过滤")
                else:
                    start_time, end_time = time_range
                    if not (start_time <= memory['timestamp'] <= end_time):
                        match = False
            
            if match:
                filtered_memories.append(memory)
        
        # 按时间排序，最新的在前
        filtered_memories.sort(key=lambda x: x['timestamp'], reverse=True)
        
        # 应用限制
        if 'limit' in query_params:
            filtered_memories = filtered_memories[:query_params['limit']]
        
        return filtered_memories
    
    def get_associated_memories(self, memory_id, memory_type='short_term'):
        """获取与特定记忆相关的联想记忆"""
        memories = self.short_term_memory if memory_type == 'short_term' else self.long_term_memory['interaction_history']
        
        # 修复：add_memory 从不写入 'id' 字段，原实现按 id 匹配恒失败 → 恒返回 []。
        # 改为：先按 id 精确匹配；找不到时退化为按 content 文本匹配（调用方可传
        # 记忆内容片段），保证联想检索在现有数据结构下真正可用。
        target_memory = None
        for memory in memories:
            if not isinstance(memory, dict):
                continue
            if memory.get('id') == memory_id:
                target_memory = memory
                break
        if target_memory is None:
            for memory in memories:
                if not isinstance(memory, dict):
                    continue
                raw = memory.get('content', '')
                text = raw.lower() if isinstance(raw, str) else str(raw)
                if memory_id.lower() in text:
                    target_memory = memory
                    break
        if not target_memory:
            return []
        
        # 提取关键词
        raw_content = target_memory.get('content', '')
        content = raw_content.lower() if isinstance(raw_content, str) else str(raw_content)
        keywords = ['游戏', '音乐', '电影', '书籍', '食物', '天气', '工作', '学习', '蛋糕', '甜点', 'deltarune', 'undertale']
        extracted_keywords = []
        for keyword in keywords:
            if keyword in content:
                extracted_keywords.append(keyword)
        
        if not extracted_keywords:
            return []
        
        # 查找相关记忆
        associated_memories = []
        for memory in memories:
            if memory == target_memory:
                continue
            
            _raw_c = memory.get('content', '')
            mem_content = _raw_c.lower() if isinstance(_raw_c, str) else str(_raw_c)
            for keyword in extracted_keywords:
                if keyword in mem_content:
                    associated_memories.append(memory)
                    break
        
        return associated_memories[:5]  # 限制返回5个相关记忆
    
    def learn_user_preference(self, preference_name, preference_value):
        """学习用户偏好"""
        self.long_term_memory['user_preferences'][preference_name] = preference_value
        self.save_memory()
    
    def get_user_preference(self, preference_name, default=None):
        """获取用户偏好"""
        return self.long_term_memory['user_preferences'].get(preference_name, default)
    
    def add_important_date(self, date_name, date_value):
        """添加重要日期"""
        self.long_term_memory['important_dates'][date_name] = date_value
        self.save_memory()
    
    def get_important_date(self, date_name):
        """获取重要日期"""
        return self.long_term_memory['important_dates'].get(date_name, None)
    
    def add_experience(self, amount):
        """增加经验值"""
        self.experience += amount
        # 检查是否升级
        self.check_level_up()
    
    def check_level_up(self):
        """检查是否升级"""
        # 动态升级逻辑：每级所需经验递增
        # 注意：等级上限为 20（与 SocialGrowthSystem.MAX_LEVEL 保持一致，
        # 此处直接使用常量避免循环依赖）。
        MAX_LEVEL = 20
        new_level = 1
        required_experience = 100
        
        while self.experience >= required_experience and new_level < MAX_LEVEL:
            new_level += 1
            # 每级所需经验增加20%
            required_experience += int(required_experience * 0.2)
        
        if new_level > self.level:
            old_level = self.level
            self.level = new_level
            self.experience_threshold = required_experience
            
            # 升级时学习新技能
            self.learn_new_skill()
            
            # 触发升级事件
            self.parent.pet_ai.trigger_event('level_up', {'new_level': self.level, 'old_level': old_level})
            
            # 保存记忆
            self.save_memory()
    
    # 长期记忆的默认结构（成功/失败两条路径共用，避免按键不一致）
    _LT_DEFAULTS = {
        'user_preferences': {},
        'important_dates': {},
        'interaction_history': [],
        'favorite_topics': {},
        'disliked_topics': {},
        'skill_levels': {},
        'behavior_patterns': {},
        'emotional_responses': {},
        'environmental_preferences': {},
        'relationship_history': []
    }

    @staticmethod
    def _read_json_file(path):
        try:
            if not os.path.exists(path):
                return None
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return data if isinstance(data, dict) else None
        except Exception as e:
            _log.warning("读取记忆文件失败 %s: %s", path, e)
            return None

    def load_memory(self):
        """加载记忆。

        位置优先级：当前工作文件 → 项目内旧版 `ralsei_pet/memory.json`（升级不失忆）。
        任一来源解析失败都退化为"空记忆"，绝不阻塞启动。
        """
        data = self._read_json_file(getattr(self, 'memory_file', ''))
        _src = getattr(self, 'memory_file', '')
        if data is None:
            _legacy = getattr(self, '_legacy_file', None)
            data = self._read_json_file(_legacy) if _legacy else None
            if data is not None:
                _src = _legacy
                _log.info("新位置无记忆，已从旧版 memory.json 继承: %s", _legacy)

        if data is None:
            # 首次运行/新设备上还没有记忆文件 —— 这是正常情况，不是错误。
            _log.debug("尚无记忆文件，按空记忆启动：%s", _src)
            self._apply_defaults()
            self._build_index()
            return

        try:
            self._apply_loaded(data)
            _log.debug("成功加载记忆: %s", _src)
        except Exception as e:
            _log.warning("加载记忆失败: %s", e)
            self._apply_defaults()
        self._build_index()

    def _apply_defaults(self):
        """空记忆/加载失败时的兜底结构。

        修复：损坏/加载失败时兜底结构必须与成功路径一致（全键补全），
        否则后续 update()/learn 系列直接索引 skill_levels 等键会 KeyError。
        """
        self.long_term_memory = dict(self._LT_DEFAULTS)
        self.experience = 0
        self.level = 1
        self.fragments = list(getattr(self, 'fragments', []) or [])
        self.keys = list(getattr(self, 'keys', []) or [])
        self.digests = dict(getattr(self, 'digests', {}) or {})
        self.archive = list(getattr(self, 'archive', []) or [])
        self.assoc = dict(getattr(self, 'assoc', {}) or {})
        self._next_id = int(getattr(self, '_next_id', 1) or 1)

    def _apply_loaded(self, data):
        """把磁盘数据灌进内存（逐字段校验，坏的字段当没有）。"""
        self.long_term_memory = data.get('long_term_memory', {})
        exp = data.get('experience', 0)
        lv = data.get('level', 1)
        # 修复：手改/损坏的记忆文件可能把数值写成字符串，后续
        # add_experience/check_level_up 做算术会 TypeError。
        self.experience = exp if isinstance(exp, (int, float)) else 0
        self.level = lv if isinstance(lv, (int, float)) and lv >= 1 else 1
        _lr = data.get('learning_rate', self.learning_rate)
        self.learning_rate = _lr if isinstance(_lr, (int, float)) else 0.3
        _ms = data.get('memory_strength', {})
        self.memory_strength = _ms if isinstance(_ms, dict) else {}

        # 修复：旧版本记忆文件可能缺 skill_levels/behavior_patterns 等键，
        # 后续 get_knowledge_summary / integrate_knowledge 直接索引会 KeyError。
        if not isinstance(self.long_term_memory, dict):
            self.long_term_memory = {}
        _merged = dict(self._LT_DEFAULTS)
        _merged.update(self.long_term_memory)
        self.long_term_memory = _merged

        # ---- 拟人记忆层 ----
        self.fragments = [f for f in (data.get('fragments') or [])
                          if isinstance(f, dict) and 'text' in f]
        self.keys = [k for k in (data.get('keys') or [])
                     if isinstance(k, dict) and 'text' in k]
        _dg = data.get('digests') or {}
        self.digests = {str(k): str(v) for k, v in _dg.items()} if isinstance(_dg, dict) else {}
        # 第246轮：归档（老文件没有这个键 ⇒ 空列表）
        self.archive = [f for f in (data.get('archive') or [])
                        if isinstance(f, dict) and 'text' in f]
        _as = data.get('assoc') or {}
        self.assoc = {str(k): dict(v) for k, v in _as.items()
                      if isinstance(v, dict)} if isinstance(_as, dict) else {}
        # 第十轮：恢复图的检索参数与召回指标（属性 setter 已重建了一个新图，
        # 所以这里必须在 setter 之后再写 weak_penalty，否则会被新图清零）
        _g = data.get('graph') or {}
        if self._graph is not None and isinstance(_g, dict):
            _wp = _g.get('weak_penalty')
            if isinstance(_wp, (int, float)):
                self._graph.weak_penalty = max(0.0, min(0.8, float(_wp)))
        _rs = data.get('recall_stats')
        if isinstance(_rs, dict):
            for _k in ('queries', 'items', 'used', 'success_queries', 'llm_calls'):
                _v = _rs.get(_k)
                if isinstance(_v, (int, float)):
                    self.recall_stats[_k] = int(_v)
            for _k in ('by_tier_total', 'by_tier_used', 'by_hop_total'):
                _v = _rs.get(_k)
                if isinstance(_v, dict):
                    self.recall_stats[_k] = {str(k): int(n) for k, n in _v.items()
                                             if isinstance(n, (int, float))}
        _nid = data.get('next_id', 1)
        self._next_id = int(_nid) if isinstance(_nid, (int, float)) and _nid >= 1 else 1
        # next_id 兜底：旧文件可能没记，取现有最大 id + 1
        try:
            _mx = max([int(f.get('id') or 0) for f in self.fragments] +
                      [int(k.get('id') or 0) for k in self.keys] + [0])
            if _mx >= self._next_id:
                self._next_id = _mx + 1
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("memory_system 防御性异常（已忽略）: %s", e)
    
    # ------------------------------------------------------------ 落盘（第162轮重构）
    #: 设备侧写不进去时的回落目录名（与 `data_store.STAGING_DIRNAME` 同一口径；
    #: 这里不 import data_store —— `data_store → memory_store → logger_utils` 那条
    #: 链上再挂一个反向 import 会重演第12轮的初始化环）。
    FALLBACK_DIRNAME = 'RalseiPet'

    def _fallback_memory_file(self):
        """设备侧写失败时的落点：`%LOCALAPPDATA%\\RalseiPet\\memory.json`。

        `RALSEI_DATA_DIR` 有值时以它为准（与 `data_store.staging_root` 同一条规则，
        自检/离屏演练靠这个把数据钉在沙箱里）。算不出来返回 `''`。
        """
        try:
            base = os.environ.get('RALSEI_DATA_DIR')
            if not base:
                _la = os.environ.get('LOCALAPPDATA')
                if not _la:
                    _la = os.path.join(os.path.expanduser('~'), 'AppData', 'Local')
                base = os.path.join(_la, self.FALLBACK_DIRNAME)
            return os.path.join(base, 'memory.json')
        except Exception as e:  # 绝不因为"算不出退路"把保存整条打断
            _log.debug("memory_system 防御性异常（已忽略）: %s", e)
            return ''

    def _memory_payload(self):
        """要落盘的那份 dict（纯数据，不碰 IO —— 让"写失败再换根重试"能复用同一份）。"""
        return {
            'schema': self.SCHEMA,
            'saved_at': time.time(),
            'long_term_memory': self.long_term_memory,
            'experience': self.experience,
            'level': self.level,
            # 修复（B4）：learning_rate / memory_strength 原先不落盘，重启即丢
            'learning_rate': self.learning_rate,
            'memory_strength': self.memory_strength,
            # 拟人记忆层（第九轮）
            'fragments': self.fragments,
            'keys': self.keys,
            'digests': self.digests,
            'archive': self.archive,
            'assoc': self.assoc,
            'next_id': self._next_id,
            # 第十轮：图的检索参数（弱边压制量是"学"出来的，重启不能丢）
            # 与召回质量指标（有用率/成功率——不落盘就没法跨会话评估）
            'graph': {'weak_penalty': round(float(
                getattr(self._graph, 'weak_penalty', 0.0) or 0.0), 4)},
            'recall_stats': self.recall_stats,
            # 只记"存在设备上还是桌面兜底"，不落绝对路径（隐私/可移植）
            'storage_kind': 'device' if self._on_device else 'desktop',
        }

    def _write_memory_atomic(self, path, data):
        """原子写：临时文件 + `os.replace`（写一半断电不会毁掉整个记忆文件）。"""
        os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
        _tmp = path + ".tmp"
        with open(_tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(_tmp, path)

    def save_memory(self):
        """保存记忆。

        ★ 第162轮：**写失败不再静默丢弃**。
          改前异常分支只有一条 `_log.warning` —— E 盘抽风（实测
          `os.listdir('E:\\RalseiMemory')` 抛 `OSError(22,'函数不正确')`）时，
          记忆每 30 秒丢一次，产品侧没有任何补救，用户看到的就是"他记不住"。
          现在：主落点失败 ⇒ 换本地中转站再写一次，**并把 `memory_file` 切过去**，
          后续读写都跟着走（否则下一次又从坏盘读、又忘一遍）。
          只在**真的写不进去**时才切，不预判、不因为"探测失败"就搬库。
        """
        data = None
        try:
            # 写盘段必须串行：recall_feedback 等后台线程会与主线程并发调
            # save_memory，Windows 下同时 open 同一个 .tmp 可能互相踩踏，
            # 故用同一把 RLock 串行化（第89轮加的防御；当年观察到的
            # "每 30 秒一次 Errno 13" 实为沙箱环境限制，与并发无关）。
            with self._lock:
                data = self._memory_payload()
                self._write_memory_atomic(self.memory_file, data)
            self._last_save_ts = time.time()
            return True
        except Exception as e:
            _log.warning("保存记忆失败: %s", e)
            try:
                if os.path.exists(self.memory_file + ".tmp"):
                    os.remove(self.memory_file + ".tmp")
            except Exception as e:
                _log.debug("memory_system 防御性异常（已忽略）: %s", e)

        # ---- 回落：换本地中转站再写一次（第162轮）----
        try:
            alt = self._fallback_memory_file()
            if not alt:
                _log.warning("记忆无可用回落位置，本次未落盘")
                return False
            if os.path.abspath(alt) == os.path.abspath(self.memory_file):
                return False          # 本来就在中转站 ⇒ 没有第二条路可退
            if data is None:
                data = self._memory_payload()
            _old = self.memory_file
            self._write_memory_atomic(alt, data)
            self.memory_dir = os.path.dirname(alt)
            self.memory_file = alt
            self._on_device = False
            self._last_save_ts = time.time()
            _log.warning("记忆已改存本地中转站（原位置写不进去）: %s → %s", _old, alt)
            return True
        except Exception as e2:
            _log.warning("回落本地中转站仍失败: %s", e2)
            return False

    def autosave(self, force=False):
        """节流落盘：高频的片段登记不必每次都写盘（性能），但要保证不丢。

        距上次落盘不足 `SAVE_THROTTLE` 秒时跳过；`force=True` 强制写。
        """
        try:
            if force or (time.time() - float(self._last_save_ts or 0.0)) >= self.SAVE_THROTTLE:
                self.save_memory()
                return True
        except Exception as e:
            _log.debug("memory_system 自动保存失败（已忽略）: %s", e)
        return False

    def reset_all(self):
        """清空全部记忆（隐私设置"退出时清理数据"用），含新记忆层与留档副本。"""
        self.short_term_memory = []
        self.fragments = []
        self.keys = []
        self.digests = {}
        self.archive = []
        self.assoc = {}
        self._index = {}
        self._next_id = 1
        # 第十轮：召回记账与日志也一并清空（隐私清理要彻底，不留"读过什么"的痕迹）
        self.recall_stats = {'queries': 0, 'items': 0, 'used': 0,
                             'success_queries': 0, 'llm_calls': 0,
                             'by_tier_total': {}, 'by_tier_used': {},
                             'by_hop_total': {}}
        self.recall_metrics = {}
        self._recall_log = {}
        self._last_consolidate = 0.0
        if self._graph is not None:
            self._graph.weak_penalty = 0.0
        self.experience = 0
        self.level = 1
        self.memory_strength = {}
        for f in (self.memory_file,
                  self.memory_file + '.tmp',
                  os.path.join(self.memory_dir, getattr(self._store, 'ROLLBACK_FILENAME',
                                                        'memory.old.json'))):
            try:
                if os.path.exists(f):
                    os.remove(f)
            except Exception as e:
                _log.warning("清理记忆文件失败 %s: %s", f, e)
        # 第三十四轮：留档名现在可能是 `memory.old.json.<ts>`（防撞车），
        # 上面那条精确路径删不到它们。隐私口径是"清空**全部**记忆，**含留档副本**"，
        # 所以这里把同前缀的带时间戳留档一并清掉，否则 reset 之后磁盘上还留着旧记忆。
        try:
            _rollback_base = getattr(self._store, 'ROLLBACK_FILENAME', 'memory.old.json')
            for _n in os.listdir(self.memory_dir):
                if _n.startswith(_rollback_base + '.'):
                    try:
                        os.remove(os.path.join(self.memory_dir, _n))
                    except Exception as e:
                        _log.warning("清理记忆留档失败 %s: %s", _n, e)
        except FileNotFoundError:
            pass
        except Exception as e:
            _log.warning("枚举记忆留档失败（已忽略）: %s", e)
    
    def get_experience(self):
        """获取当前经验值"""
        return self.experience
    
    def get_level(self):
        """获取当前等级"""
        return self.level
    
    def update(self):
        """定期更新记忆"""
        # 修复：原实现先 _organize_memories 后 _extract_important_memories，
        # 而 _organize_memories 会删除"出现次数 <2"的记忆类型——level_up /
        # achievement_unlocked / evolution 这类只发生一次的重要记忆每次都被
        # 先删掉，导致长期记忆恒空。顺序调整为：先提取重要记忆，再整理。
        self._extract_important_memories()
        self._organize_memories()
        # 学习用户偏好
        self._learn_user_preferences()
        # 遗忘与压缩（第九轮）：像人一样，不重要的细节会淡忘、留下来的变成"印象"。
        # 关键记忆与最近 24 小时的内容受保护，不会被忘掉（"确保不失忆"）。
        try:
            self.forget_cycle()
        except Exception as e:
            _log.debug("memory_system 遗忘周期异常（已忽略）: %s", e)
        # 设备插拔：上次只能存桌面兜底，这次设备回来了 → 把记忆搬进设备并清掉桌面副本
        try:
            self.maybe_relocate_storage()
        except Exception as e:
            _log.debug("memory_system 存储迁移检查异常（已忽略）: %s", e)
        # 离线巩固（第十轮）：图会随对话越连越乱，需要定期"睡觉时整理"——
        # 边老化、按反馈升降级、剪枝、从日摘要跨天补边、并按有用率微调弱边权重。
        # 按 CONSOLIDATE_INTERVAL 节流（默认半小时），不在每次 update 都跑。
        try:
            if (time.time() - float(getattr(self, '_last_consolidate', 0.0) or 0.0)
                    ) >= self.CONSOLIDATE_INTERVAL:
                self.consolidate()
        except Exception as e:
            _log.debug("memory_system 离线巩固异常（已忽略）: %s", e)
    
    def _organize_memories(self):
        """整理记忆，去除冗余和不重要的记忆，优化记忆组织"""
        # 统计记忆类型分布
        memory_types = {}
        for memory in self.short_term_memory:
            if not isinstance(memory, dict) or 'type' not in memory:
                continue
            mem_type = memory['type']
            memory_types[mem_type] = memory_types.get(mem_type, 0) + 1

        # 移除频率过低的记忆类型（原地修改，避免引用切换）
        # 修复：与 update() 顺序修复配套的兜底——重要类型即使只出现 1 次也保留，
        # 防止"先提取"遗漏时仍被整理逻辑误删。
        _protected_types = {'user_preferences', 'important_dates', 'completed_task',
                            'level_up', 'evolution', 'achievement_unlocked'}
        for mem_type, count in list(memory_types.items()):
            if count < 2 and mem_type not in _protected_types:
                # 如果某类记忆出现次数少于2次，视为不重要
                self.short_term_memory[:] = [m for m in self.short_term_memory
                                             if not (isinstance(m, dict) and m.get('type') == mem_type)]
        
        # 按时间排序，保留最新的记忆
        self.short_term_memory.sort(key=lambda x: x.get('timestamp', 0) if isinstance(x, dict) else 0, reverse=True)
        
        # 限制短期记忆数量，确保性能
        if len(self.short_term_memory) > self.max_short_term_memory:
            self.short_term_memory = self.short_term_memory[:self.max_short_term_memory]
    
    def _extract_important_memories(self):
        """将重要的短期记忆提取到长期记忆"""
        important_types = ['user_preferences', 'important_dates', 'completed_task', 'level_up', 'evolution', 'achievement_unlocked']
        
        for memory in self.short_term_memory:
            if not isinstance(memory, dict) or 'type' not in memory:
                continue
            if memory['type'] in important_types and memory not in self.long_term_memory['interaction_history']:
                self.long_term_memory['interaction_history'].append(memory)
                # 限制长期记忆交互历史长度
                if len(self.long_term_memory['interaction_history']) > self.MAX_LONG_TERM_INTERACTIONS:
                    self.long_term_memory['interaction_history'] = self.long_term_memory['interaction_history'][-self.MAX_LONG_TERM_INTERACTIONS:]
                # 保存长期记忆
                self.save_memory()
    
    def _learn_user_preferences(self):
        """从交互历史中学习用户偏好，增强学习能力"""
        # 统计用户提到的主题频率
        topic_counts = {}
        
        # 扩展关键词列表
        keywords = ['游戏', '音乐', '电影', '书籍', '食物', '天气', '工作', '学习', '蛋糕', '甜点', 'deltarune', 'undertale', 
                   '动漫', '编程', '旅行', '运动', '宠物', '咖啡', '茶', '阅读', '绘画', '摄影', '编程', '科学', '历史', 
                   '数学', '英语', '日语', '韩语', '烹饪', '健身', '音乐', '舞蹈', '书法', '手工', '游戏开发', '设计', 
                   '动画制作', '视频编辑', '音频制作', '3D建模', '写作', '诗歌', '小说', '散文', '漫画', '插画', '游戏设计']
        
        # 从多种记忆类型中学习
        for memory in self.short_term_memory:
            if not isinstance(memory, dict):
                continue
            if memory.get('type') in ['user_interaction', 'dialogue', 'search_query', 'file_created', 'file_opened']:
                raw_content = memory.get('content', '')
                content = raw_content.lower() if isinstance(raw_content, str) else str(raw_content)
                for keyword in keywords:
                    if keyword in content:
                        topic_counts[keyword] = topic_counts.get(keyword, 0) + 1
        
        # 将高频主题保存为用户偏好
        for topic, count in topic_counts.items():
            if count >= 2:  # 降低阈值，更容易学习新偏好
                # 考虑记忆强度，更频繁提到的主题权重更高
                current_value = self.long_term_memory['user_preferences'].get(f'interest_{topic}', 0)
                new_value = current_value + (count * self.learning_rate)
                self.learn_user_preference(f'interest_{topic}', new_value)
    
    def get_user_preferences_summary(self):
        """获取用户偏好摘要"""
        preferences = []
        for pref_name, pref_value in self.long_term_memory['user_preferences'].items():
            if pref_name.startswith('interest_'):
                topic = pref_name.replace('interest_', '')
                preferences.append((topic, pref_value))
        
        # 按偏好程度排序
        preferences.sort(key=lambda x: x[1], reverse=True)
        return preferences
    
    def remember_user_behavior(self, behavior_type, duration=0):
        """记录用户行为模式"""
        # 修复：原实现构造好含 content 的记忆后，又整体作为 content 传给
        # add_memory()（add_memory 会再包一层 {timestamp,type,content}），
        # 导致 get_user_behavior_patterns 里 memory['content']['behavior_type']
        # 必然 KeyError。这里直接传 content 本体，由 add_memory 统一包装。
        self.add_memory('user_behavior', {
            'behavior_type': behavior_type,
            'duration': duration
        }, is_short_term=True)
    
    def get_user_behavior_patterns(self):
        """获取用户行为模式"""
        behavior_patterns = {}
        for memory in self.short_term_memory + self.long_term_memory['interaction_history']:
            if not isinstance(memory, dict) or memory.get('type') != 'user_behavior':
                continue
            content = memory.get('content')
            if not isinstance(content, dict):
                continue
            behavior_type = content.get('behavior_type', 'unknown')
            duration = content.get('duration', 0)
            try:
                duration = float(duration)
            except (TypeError, ValueError):
                duration = 0
            entry = behavior_patterns.setdefault(behavior_type, {'count': 0, 'total_duration': 0.0})
            entry['count'] += 1
            entry['total_duration'] += duration
        return behavior_patterns
    
    def learn_new_skill(self):
        """学习新技能"""
        # 可用技能列表，根据等级解锁
        available_skills = {
            2: ['small_talk', 'weather_talk', 'simple_games'],
            3: ['story_telling', 'music_recommendation', 'movie_recommendation'],
            4: ['work_assistance', 'creative_writing', 'problem_solving'],
            5: ['emotional_support', 'advanced_games', 'technical_assistance'],
            6: ['leadership', 'teamwork', 'mentoring'],
            7: ['innovation', 'strategic_thinking', 'resource_management'],
            8: ['telepathy', 'time_management', 'multitasking'],
            9: ['wisdom', 'inspiration', 'enlightenment'],
            10: ['omnipotence', 'omniscience', 'omnipresence']
        }
        
        # 获取当前等级可学习的技能
        level_skills = available_skills.get(self.level, [])
        
        # 过滤掉已学习的技能
        learned_skills = list(self.long_term_memory['skill_levels'].keys())
        new_skills = [skill for skill in level_skills if skill not in learned_skills]
        
        if new_skills:
            # 随机选择一个新技能学习
            import random
            new_skill = random.choice(new_skills)
            self.long_term_memory['skill_levels'][new_skill] = 1
            
            # 保存记忆
            self.save_memory()
            
            _log.debug("Ralsei学习了新技能: %s！", new_skill)
    
    def improve_skill(self, skill_name, amount=1):
        """提升技能等级"""
        if skill_name in self.long_term_memory['skill_levels']:
            self.long_term_memory['skill_levels'][skill_name] += amount
        else:
            self.long_term_memory['skill_levels'][skill_name] = 1
        
        # 保存记忆
        self.save_memory()
    
    def get_skill_level(self, skill_name):
        """获取技能等级"""
        return self.long_term_memory['skill_levels'].get(skill_name, 0)
    
    def has_skill(self, skill_name):
        """检查是否拥有某个技能"""
        return skill_name in self.long_term_memory['skill_levels']
    
    def update_memory_strength(self, memory_type, strength_change):
        """更新记忆强度"""
        current_strength = self.memory_strength.get(memory_type, 50)
        new_strength = max(0, min(100, current_strength + strength_change))
        self.memory_strength[memory_type] = new_strength
    
    def get_memory_strength(self, memory_type):
        """获取记忆强度"""
        return self.memory_strength.get(memory_type, 50)
    
    def learn_from_experience(self, experience_type, outcome):
        """从经验中学习，增强学习能力"""
        # 根据经验结果调整学习
        if outcome == 'success':
            # 成功经验，增强相关技能和记忆强度
            self.update_memory_strength(experience_type, 10)
            if experience_type in self.long_term_memory['skill_levels']:
                self.improve_skill(experience_type, 2)
            # 成功时适当降低学习率
            self.learning_rate = max(0.1, self.learning_rate - 0.02)
            # 记录成功经验
            self.add_memory('success_experience', f'{experience_type}: {outcome}', is_short_term=True)
        elif outcome == 'failure':
            # 失败经验，增强学习率和记忆强度
            self.update_memory_strength(experience_type, -5)
            self.learning_rate = min(1.0, self.learning_rate + 0.05)
            # 记录失败经验，便于后续分析
            self.add_memory('failure_experience', f'{experience_type}: {outcome}', is_short_term=True)
        elif outcome == 'neutral':
            # 中性经验，轻微增强记忆强度
            self.update_memory_strength(experience_type, 2)
        
        # 保存记忆
        self.save_memory()
    
    def integrate_knowledge(self):
        """整合知识，从记忆中提取规律和模式"""
        """
        知识整合功能，从记忆中提取有用的规律和模式:
        - 分析用户行为模式
        - 识别情感触发因素
        - 提取有用的知识和经验
        """
        # 分析用户行为模式
        behavior_patterns = {}
        for memory in self.long_term_memory.get('interaction_history', []):
            if not isinstance(memory, dict):
                continue
            if memory.get('type') == 'user_interaction':
                # 修复：content 可能是 dict，直接 .lower() 会 AttributeError
                raw_content = memory.get('content', '')
                content = raw_content.lower() if isinstance(raw_content, str) else str(raw_content)
                # 统计行为模式
                if '早上好' in content or '早安' in content:
                    behavior_patterns['morning_greeting'] = behavior_patterns.get('morning_greeting', 0) + 1
                if '晚上好' in content or '晚安' in content:
                    behavior_patterns['evening_greeting'] = behavior_patterns.get('evening_greeting', 0) + 1
                if '谢谢' in content or '感谢' in content:
                    behavior_patterns['gratitude'] = behavior_patterns.get('gratitude', 0) + 1
        
        # 更新行为模式
        self.long_term_memory['behavior_patterns'] = behavior_patterns
        
        # 分析情感触发因素
        emotional_triggers = {}
        for memory in self.long_term_memory.get('interaction_history', []):
            if isinstance(memory, dict) and 'emotion' in memory:
                emotion = memory['emotion']
                if emotion not in emotional_triggers:
                    emotional_triggers[emotion] = []
                emotional_triggers[emotion].append(memory.get('content', ''))
        
        # 更新情感反应模式
        self.long_term_memory['emotional_responses'] = emotional_triggers
        
        # 保存整合后的知识
        self.save_memory()
    
    def get_knowledge_summary(self):
        """获取知识摘要，整合记忆中的关键信息"""
        summary = {
            'user_preferences': self.get_user_preferences_summary(),
            'behavior_patterns': self.long_term_memory.get('behavior_patterns', {}),
            'skill_levels': self.long_term_memory.get('skill_levels', {}),
            'experience': self.experience,
            'level': self.level
        }
        return summary

    # ==================================================================
    # 拟人记忆层（第九轮）
    # ==================================================================
    # 用户要求："让他的记忆系统就像是人一样，有选择性的记住关键，和日常的小片段，
    # 就像是人一样，在需要的时候脑子里会根据一些零星的记忆片段自动重构当时的场景，
    # 还有，遗忘机制也很重要，要不然内存爆满了就……确保不失忆的前提下将性能拉高。"
    #
    # 对应人的四种能力：
    #   ① 选择性记忆 —— add_fragment（大量日常小片段） + remember_key（少量关键记忆）
    #   ② 重构场景   —— recall / recall_text / reconstruct_scene（由零星片段拼出画面）
    #   ③ 遗忘       —— forget_cycle（强度衰减 → 日摘要压缩 → 上限裁剪；关键记忆免疫）
    #   ④ 复习强化   —— recall 命中即增强（人想起来的事会更牢固，这是"不失忆"的关键）
    #
    # 性能：召回走内存倒排索引（词 → 片段下标），不扫全表；落盘走节流 + 原子替换。
    # ------------------------------------------------------------------

    PROTECTED_KINDS = ('level_up', 'evolution', 'achievement_unlocked',
                       'completed_task', 'important_dates', 'user_preferences')

    @staticmethod
    def _day_of(ts):
        try:
            return time.strftime('%Y-%m-%d', time.localtime(float(ts)))
        except Exception:
            return ''

    @staticmethod
    def _tod_of(ts):
        """一天中的时段——回忆里人是说"那天傍晚…"而不是"17:42"。"""
        try:
            h = time.localtime(float(ts)).tm_hour
        except Exception:
            return ''
        if 5 <= h < 8:
            return '清晨'
        if 8 <= h < 11:
            return '上午'
        if 11 <= h < 13:
            return '中午'
        if 13 <= h < 17:
            return '下午'
        if 17 <= h < 19:
            return '傍晚'
        if 19 <= h < 23:
            return '晚上'
        return '深夜'

    @staticmethod
    def _freshness(ts, now=None):
        """把时间差说成人话：刚刚 / 今天 / 昨天 / 3 天前 / 上个月。"""
        try:
            dt = max(0.0, float(now if now is not None else time.time()) - float(ts))
        except Exception:
            return ''
        if dt < 300:
            return '刚刚'
        if dt < 86400:
            return '今天'
        days = int(dt // 86400)
        if days == 1:
            return '昨天'
        if days < 30:
            return '%d 天前' % days
        months = days // 30
        if months < 12:
            return '%d 个月前' % months
        return '很久以前'

    @staticmethod
    def _kw_of(text, limit=6):
        """抽话题关键词。复用第九轮的话题锚词法（同一套词法 -> 话题与记忆能对上）。"""
        _cf = None
        try:
            import conversation_focus as _cf
        except ImportError:
            try:
                import os as _os
                import sys as _sys
                _sys.path.append(_os.path.dirname(_os.path.abspath(__file__)))
                import conversation_focus as _cf
            except ImportError:
                _cf = None
        if _cf is not None:
            try:
                return list(_cf.extract_keywords(text))[:limit]
            except Exception as e:  # 修复：原先静默吞噬
                _log.debug("memory_system 防御性异常（已忽略）: %s", e)
        # 退化实现：按非文字符切开，取长度 ≥2 的片段
        try:
            import re as _re
            parts = _re.split(r'[^\w\u4e00-\u9fff]+', str(text))
            out = []
            for p in parts:
                if len(p) >= 2 and p not in out:
                    out.append(p)
            return out[:limit]
        except Exception:
            return []

    @staticmethod
    def _salience(kind, who, text, kw, emotion=None):
        """显著性 0~1：决定"这条值得记多久"。

        人的规律：主人说的话比自己随口一句记得牢；带情绪的经历最难忘；
        信息量大的（关键词多、说得长）比"嗯嗯"值得记。
        """
        base = {'dialogue': 0.45, 'observation': 0.35, 'user_behavior': 0.5,
                'success_experience': 0.7, 'failure_experience': 0.65}.get(str(kind), 0.4)
        if who == 'user':
            base += 0.15
        elif who == 'ralsei':
            base -= 0.10
        if emotion in ('happy', 'love', 'excited', 'surprised'):
            base += 0.12
        elif emotion in ('sad', 'angry', 'fear', 'anxious', 'tired'):
            base += 0.18
        base += min(0.15, 0.03 * len(kw or []))
        n = len(str(text or ''))
        if n <= 4:
            base -= 0.12
        elif n >= 60:
            base += 0.05
        return round(max(0.05, min(1.0, base)), 4)

    # ------------------------------------------------------ 第227轮：四类记忆
    @classmethod
    def _initial_tier(cls, salience):
        """新片段的初始档位：越显著，起点越高（侧重点）。"""
        try:
            s = float(salience)
        except Exception:
            s = 0.4
        if s >= cls.TIER_LONG_SALIENCE:
            return 'long'
        if s >= cls.TIER_SHORT_SALIENCE:
            return 'short'
        return 'instant'

    @classmethod
    def tier_of(cls, frag):
        """片段的记忆档位（瞬时 / 短期 / 长期 / 终身）。

        老数据（第227轮之前落盘的片段）没有 `tier` 字段 ⇒ 按显著度**派生**
        （与 `_initial_tier` 同一把尺），不写回、不改历史数据。
        """
        try:
            t = str(frag.get('tier') or '')
            if t in cls.MEMORY_TIERS:
                return t
            return cls._initial_tier(frag.get('salience', 0.4))
        except Exception:
            return 'instant'

    @classmethod
    def looks_important(cls, text):
        """这句话像不像"要记住的事"（用户口径：重要的事要终身记住）。"""
        try:
            return bool(cls.KEY_MEMORY_RE.search(str(text or '')))
        except Exception:
            return False

    @classmethod
    def is_recollect_cue(cls, cue):
        """这句问话是不是"回溯型"（你还记得… / 之前聊过什么 / 上次说过…）。"""
        try:
            s = str(cue or '')
            return any(w in s for w in cls.RECOLLECT_CUES)
        except Exception:
            return False

    # ------------------------------------------------ 第246轮：元记忆与冲突护栏
    @classmethod
    def classify_claim(cls, text):
        """元记忆：这句话是「事实 / 偏好 / 推断」？返回 (claim_type, confidence)。

        借鉴 Lysmor 的 memory_claim —— 三种话在记忆里不该同权：
          · fact（"你说下午三点去拿快递"）0.90；
          · preference（"你喜欢…/讨厌…"）0.80 —— 口味会变，不是铁律；
          · inference（"大概/好像/可能…"）0.55（带"记不清/不确定"再降到 0.45）——
            是猜的，召回时**必须带"是猜的"**，不能当成对方说过的原话复述。
        纯规则、不调模型；老记忆没有这两个字段 ⇒ 一律按 fact / 1.0 处理（不惩罚）。
        """
        t = str(text or '')
        if any(w in t for w in cls.CLAIM_INFERENCE_CUES):
            if any(w in t for w in cls.CLAIM_UNCERTAIN_CUES):
                return 'inference', 0.45
            return 'inference', 0.55
        if any(w in t for w in cls.CLAIM_PREFERENCE_CUES):
            return 'preference', 0.80
        return 'fact', 0.90

    @classmethod
    def claim_kind(cls, text):
        """主张（对模式的断言）还是事件（发生过的一件事）？"""
        s = str(text or '')
        if any(w in s for w in cls.CLAIM_MARKERS):
            return 'claim'
        if cls.classify_claim(s)[0] == 'preference':
            return 'claim'
        return 'event'

    @classmethod
    def _claim_polarity(cls, text):
        """正/负极性（粗规则：去掉"不错/特别"这类假否定后，带否定词 ⇒ neg）。"""
        t = str(text or '').replace('不错', '').replace('特别', '')
        return 'neg' if cls.CLAIM_NEG_RE.search(t) else 'pos'

    @classmethod
    def _claim_subject(cls, text):
        """主题词集合：去掉极性/主张/程度词后剩下的双字切片（"我喜欢喝奶茶"→{喝奶,奶茶}）。"""
        t = str(text or '')
        for w in cls.CLAIM_STOP_WORDS:
            t = t.replace(w, '')
        t = re.sub(u'[^\u4e00-\u9fffA-Za-z0-9]+', '', t)
        stop_chars = u'我你他她它的了啦啊呢吧吗呀哦嗯'
        out = set()
        for i in range(len(t) - 1):
            bg = t[i:i + 2]
            if bg[0] in stop_chars or bg[1] in stop_chars:
                continue
            out.add(bg)
        return out

    @classmethod
    def claim_conflict(cls, old_text, new_text):
        """旧记忆 vs 新记忆的冲突判定（借鉴 Lysmor persona_guard）。返回 '' / 'supersede' / 'tension'。

          · 'supersede'：两边都是主张、同主题、反极性 ⇒ 新的保留，旧的标 superseded；
          · 'tension'：新的是否定事件、旧的是肯定主张、同主题 ⇒ **不改写**主张，只记一次张力；
          · ''：其余（事件之间永不矛盾；同极性不冲突）。
        """
        old_s, new_s = str(old_text or ''), str(new_text or '')
        if not old_s or not new_s:
            return ''
        if not (cls._claim_subject(old_s) & cls._claim_subject(new_s)):
            return ''
        po, pn = cls._claim_polarity(old_s), cls._claim_polarity(new_s)
        if po == pn:
            return ''
        old_claim = cls.claim_kind(old_s) == 'claim'
        new_claim = cls.claim_kind(new_s) == 'claim'
        if old_claim and new_claim:
            return 'supersede'
        if old_claim and not new_claim and pn == 'neg':
            return 'tension'
        return ''

    # ------------------------------------------------------------ 索引
    def _build_index(self):
        self._index = {}
        for i, f in enumerate(self.fragments):
            self._index_add(f, i)
        # hub 惩罚的依据：文档频率表由倒排索引直接得到（词出现在多少条片段里）
        if self._graph is not None:
            self._graph.refresh_df(self._index, len(self.fragments))

    def _index_add(self, frag, idx):
        for k in (frag.get('kw') or []):
            self._index.setdefault(k, []).append(idx)

    # ------------------------------------------------------------ 写入
    def add_fragment(self, text, who='user', kind='dialogue',
                     emotion=None, importance=None, now=None):
        """记一条"日常小片段"（人记得最多的就是这种东西）。返回片段或 None。

        · 太短（<2 字）不算片段；过长会截断（控制文件体积）。
        · 2 小时内重复出现同样的话 → 只当作"又听了一遍"（rehearsals+1 并强化），
          不新增片段 —— 否则他说的口头禅会把记忆撑爆。
        """
        try:
            s = str(text or '').strip()
            if len(s) < 2:
                return None
            if len(s) > self.FRAGMENT_TEXT_MAX:
                s = s[:self.FRAGMENT_TEXT_MAX - 1] + '…'
            now = float(now if now is not None else time.time())
            kw = self._kw_of(s)
            sal = (float(importance) if isinstance(importance, (int, float))
                   else self._salience(kind, who, s, kw, emotion))
            sal = max(0.05, min(1.0, sal))
            norm = ''.join(ch for ch in s if not ch.isspace())

            for f in reversed(self.fragments[-40:]):
                try:
                    if now - float(f.get('t', 0)) > self.DEDUP_WINDOW:
                        break
                except Exception:
                    continue
                if f.get('norm') == norm:
                    self._reinforce(f, now, 1.0)
                    self.add_assoc(kw)
                    self.autosave()
                    return f

            _claim_type, _claim_conf = self.classify_claim(s)
            frag = {
                'id': self._next_id, 't': now, 'day': self._day_of(now),
                'who': who, 'kind': kind, 'text': s, 'kw': kw, 'emotion': emotion,
                'salience': sal,
                # 初始可回忆度：越显著越清晰
                'strength': round(0.35 + 0.55 * sal, 4),
                # ★ 第227轮：四类记忆的档位（瞬时 / 短期 / 长期 / 终身）
                'tier': self._initial_tier(sal),
                'rehearsals': 1, 'hits': 0, 'seen': now, 'norm': norm,
                # ★ 第246轮：元记忆（事实 / 偏好 / 推断 + 置信度）
                'claim_type': _claim_type, 'confidence': round(float(_claim_conf), 2),
            }
            self._next_id += 1
            self.fragments.append(frag)
            self._index_add(frag, len(self.fragments) - 1)
            self.add_assoc(kw)
            if who == 'user':
                self._reconcile_claims(frag, now, is_key=False)
            # ★ 第227轮：重要的话自动升成"关键记忆"（终身不遗忘）——
            #   `remember_key` 原来全仓零调用 ⇒ 关键记忆恒 0 条。
            if who == 'user' and self.looks_important(s):
                self.remember_key('user_told', s, importance=0.95)
            if len(self.fragments) > self.MAX_FRAGMENTS:
                self.forget_cycle(now=now)
            self.autosave()
            return frag
        except Exception as e:
            _log.debug("memory_system 片段写入失败（已忽略）: %s", e)
            return None

    def remember_key(self, kind, text, importance=0.85, **meta):
        """记一条"关键记忆"（升级/成就/重要日子/主人说的重要事）。

        关键记忆**不参与遗忘**——这是"确保不失忆"的底线。
        """
        try:
            s = str(text or '').strip()
            if not s:
                return None
            now = time.time()
            sig = (str(kind), s[:48])
            for k in self.keys:
                if (str(k.get('kind')), str(k.get('text'))[:48]) == sig:
                    k['count'] = int(k.get('count', 1)) + 1
                    k['last_at'] = now
                    self.autosave()
                    return k
            rec = {
                'id': self._next_id, 't': now, 'kind': str(kind),
                'text': s[:self.FRAGMENT_TEXT_MAX], 'count': 1, 'last_at': now,
                'salience': round(max(0.5, min(1.0, float(importance or 0.85))), 4),
                'meta': dict(meta) if meta else {},
            }
            # ★ 第246轮：元记忆（内在活动有自己的渲染口径，不加）
            if str(kind) != 'inner':
                _ct, _conf = self.classify_claim(s)
                rec['claim_type'] = _ct
                rec['confidence'] = round(float(_conf), 2)
            self._next_id += 1
            self.keys.append(rec)
            if str(kind) != 'inner':
                self._reconcile_claims(rec, now, is_key=True)
            if len(self.keys) > self.MAX_KEYS:
                self.keys.sort(key=lambda k: (float(k.get('salience', 0.5)),
                                              float(k.get('last_at', 0))), reverse=True)
                self.keys = self.keys[:self.MAX_KEYS]
            self.autosave()
            return rec
        except Exception as e:
            _log.debug("memory_system 关键记忆写入失败（已忽略）: %s", e)
            return None

    def _reconcile_claims(self, rec, now, is_key=False):
        """第246轮：新入账的用户记忆 vs 已有记忆的冲突护栏（借鉴 Lysmor persona_guard）。

        · 主张 vs 主张（同主题、反极性）⇒ 旧的标 superseded（`superseded_by` 指向新条目）；
        · 否定事件 vs 肯定主张 ⇒ **不改写**主张，只记一条张力证据（`challenges`）；
          同一主张攒够 `CLAIM_CHALLENGE_AT` 条才标 `challenged`、置信度 ×0.6；
        · 事件之间永不互相取代（"那天"和"昨天"可以同时为真）。
        只对用户的话生效（who == 'user' 的片段 / 非 inner 的关键记忆）。
        """
        try:
            text = str(rec.get('text') or '')
            if not text:
                return
            if self.claim_kind(text) != 'claim' and self._claim_polarity(text) != 'neg':
                return          # 普通的肯定事件：既不取代谁、也不构成张力
            now = float(now if now is not None else time.time())
            if is_key:
                kind = str(rec.get('kind') or '')
                cands = [k for k in self.keys
                         if k is not rec and str(k.get('kind')) == kind
                         and not k.get('superseded')][-80:]
            else:
                cands = [k for k in self.keys
                         if str(k.get('kind')) == 'user_told'
                         and not k.get('superseded')][-80:]
                cands += [f for f in self.fragments[-60:]
                          if f is not rec and str(f.get('who')) == 'user'
                          and not f.get('superseded')]
            for c in cands:
                rel = self.claim_conflict(c.get('text'), text)
                if rel == 'supersede':
                    c['superseded'] = True
                    c['superseded_by'] = rec.get('id')
                    c['superseded_at'] = now
                    c['superseded_reason'] = '同主题主张冲突'
                elif rel == 'tension':
                    ch = list(c.get('challenges') or [])
                    if rec.get('id') is not None and rec.get('id') not in ch:
                        ch.append(rec.get('id'))
                    c['challenges'] = ch[-self.CLAIM_TENSION_MAX:]
                    if (len(c['challenges']) >= self.CLAIM_CHALLENGE_AT
                            and not c.get('challenged')):
                        c['challenged'] = True
                        c['challenged_at'] = now
                        try:
                            c['confidence'] = round(float(c.get('confidence', 0.9)) * 0.6, 2)
                        except Exception:
                            c['confidence'] = 0.5
        except Exception as e:
            _log.debug("memory_system 冲突护栏异常（已忽略）: %s", e)

    # ------------------------------------------------------ 内在活动（第193轮）
    def note_inner(self, verb, who='ralsei', where='', now=None):
        """记一次**内在活动**：只留「时间 / 地点 / 人物 / 干啥」四要素，原句不落盘。

        用户口径（§201.4 + 第193轮）：
          「心里想的东西存在记忆力，后期问起来能说出来就足够了」
          「只需要关键词」「时间，地点，人物，干啥」
          「这些记忆可以有一定偏差，但不能太离谱，就像真人一样」

        ★★★ 为什么 `where` 必须一起存：`recall()` 里 keys 只按 `text` 做包含匹配
          （`_probe` 是**对话里出现过的词**），而没有人会在聊天时说出"盘算"两个字
          ⇒ 只存动词的条目**永远想不起来**。地点才是真正的召回锚点。
        ★ 原句**一个字都不落盘**：`text` 只放内在动词本身。
        """
        try:
            v = str(verb or '').strip()
            if not v:
                return None
            now = float(now if now is not None else time.time())
            place = str(where or '').strip()
            # 同（动词, 地点）在 DEDUP_WINDOW 内重复 ⇒ 只加次数，不新增条目
            for k in reversed(self.keys):
                if str(k.get('kind')) != 'inner':
                    continue
                m = k.get('meta') or {}
                if (str(k.get('text') or ''), str(m.get('where') or '')) != (v, place):
                    continue
                try:
                    if now - float(k.get('t', 0)) > self.DEDUP_WINDOW:
                        continue
                except Exception:
                    pass
                k['count'] = int(k.get('count', 1)) + 1
                k['last_at'] = now
                self.autosave()
                return k
            rec = {
                'id': self._next_id, 't': now, 'kind': 'inner',
                'text': v, 'count': 1, 'last_at': now,
                'salience': 0.6,
                'day': self._day_of(now), 'tod': self._tod_of(now),
                'meta': {'where': place, 'who': str(who or '')},
            }
            self._next_id += 1
            self.keys.append(rec)
            self._trim_inner()
            self.add_assoc([v])
            self.autosave()
            return rec
        except Exception as e:
            _log.debug("memory_system 内在活动写入失败（已忽略）: %s", e)
            return None

    def _trim_inner(self):
        """内在活动超 `INNER_KEYS_MAX` ⇒ 只丢**内在活动**里最久没想起的那几条。

        ★ 只动 `kind == 'inner'`：关键记忆（升级/成就/重要日子）一条都不许被它挤掉。
          这也是 `INNER_KEYS_MAX` 不并入 `MAX_KEYS` 的原因。
        """
        try:
            inner = [k for k in self.keys if str(k.get('kind')) == 'inner']
            if len(inner) <= self.INNER_KEYS_MAX:
                return
            inner.sort(key=lambda k: (float(k.get('last_at', 0)),
                                      float(k.get('count', 1))))
            drop = set(k.get('id') for k in inner[:len(inner) - self.INNER_KEYS_MAX])
            self.keys = [k for k in self.keys if k.get('id') not in drop]
        except Exception as e:
            _log.debug("memory_system 内在活动裁剪失败（已忽略）: %s", e)

    def add_assoc(self, kw, now=None):
        """更新关联图：同一句话里出现过的词互为邻居（人脑靠共现建立联想）。

        第十轮起交给 `memory_graph.MemoryGraph`：边带**分层/反馈/时间**，
        并受"每点邻居上限 + 节点数上限"约束。
        """
        try:
            if self._graph is None:
                return
            self._graph.add_cooccurrence(kw, now=now)
        except Exception as e:
            _log.debug("memory_system 联想图更新失败（已忽略）: %s", e)

    def _reinforce(self, frag, now, factor=1.0):
        """复习强化：可回忆度向 1 靠拢（想起来一次就更牢固）。"""
        try:
            f0 = max(0.0, min(1.0, float(frag.get('strength', 0.4))))
            f1 = f0 + self.RECALL_REINFORCE * factor * (1.0 - f0) + 0.05 * factor
            frag['strength'] = round(max(0.0, min(1.0, f1)), 4)
            frag['rehearsals'] = int(frag.get('rehearsals', 0)) + 1
            frag['seen'] = float(now)
            # ★ 第245轮：衰减时钟跟着一起归零 —— 强化后的强度从**现在**重新起算
            #   （否则下一拍会拿旧的 `decay_at` 把刚强化的强度按更长的区间衰减）。
            frag['decay_at'] = float(now)
            # ★ 第227轮：复述够多 ⇒ 升一档（瞬时→短期→长期→终身）。
            #   终身记忆不再衰减、不再被忘（`TIER_TAU['permanent'] is None`）。
            _t = self.tier_of(frag)
            if _t != 'permanent':
                _need = self.TIER_PROMOTE_REHEARSALS.get(_t)
                if _need and int(frag.get('rehearsals', 0)) >= _need:
                    frag['tier'] = self.MEMORY_TIERS[self.MEMORY_TIERS.index(_t) + 1]
        except Exception as e:
            _log.debug("memory_system 强化失败（已忽略）: %s", e)

    # ------------------------------------------------------------ 召回
    def recall(self, cue, limit=3, reinforce=True, now=None):
        """由一句话（cue）想起若干零星的记忆片段。返回按相关度排序的列表。

        第十轮把它升级成**受控多跳检索管线**（用户提的设计），每一环都可独立降级：
          ② 受控扩散：`memory_graph` 里做分层边 + hub 惩罚 + 每跳 tier 下限
             → **路径打分**（不是只看相似度）+ PPR；
          ③ 融合：直接命中 / 多跳联想 / 关键记忆 / 日摘要；
          ④ 过滤：路径早剪（图内）+ 关键词分下限 + **重排去重**（MMR 式）；
          ⑤ 预算：`RecallBudget` 卡死跳数/节点/路径/耗时，任何一环都不会失控。
        被想起来的片段会强化（复习效应），并把"这次是怎么想到的"记进 `_recall_log`
        —— 那是 `recall_feedback()`（反馈学习边权）的另一半。
        """
        out = []
        token = None
        try:
            now = float(now if now is not None else time.time())
            cue_kw = self._kw_of(cue, limit=8)
            if not cue_kw:
                # 没有线索：像人发呆一样，给出最近的印象（被新主张取代的旧主张不算）
                _live = [x for x in self.fragments if not x.get('superseded')]
                for f in reversed(_live[-limit:]):
                    out.append(self._digest_item(f, 0.1, now))
                return out

            budget = RecallBudget(**self.RECALL_BUDGET) if RecallBudget else None
            graph = self._graph
            _floor = float(getattr(budget, 'min_path_score', 0.02) or 0.02)
            # 图的入口要 `{词: 权重}`；这里显式建字典（曾经传 list 被静默吞成"多跳全废"）
            seed_map = {k: float(self.DIRECT_GAIN) for k in cue_kw}

            # ---- ② 受控多跳：路径分 + PPR（都只在有界子图上跑）----
            kw_direct = dict(seed_map)
            kw_assoc, kw_meta = {}, {}
            all_paths = []
            if graph is not None and budget is not None and self.assoc:
                try:
                    budget.start()
                    all_paths = graph.paths(seed_map, budget,
                                            min_node_w=self.MIN_PAGE_W)
                except Exception as e:
                    _log.debug("memory_system 路径枚举降级: %s", e)
                # hub 惩罚落点：到处都出现的词（"游戏/那个"）不配当联想的落点
                for p in all_paths:
                    nodes = p.get('nodes') or []
                    if len(nodes) < 2:
                        continue
                    tgt = nodes[-1]
                    try:
                        if graph.node_weight(tgt) < self.MIN_PAGE_W:
                            continue
                    except Exception as e:  # 修复：原先静默吞噬
                        _log.debug("memory_system 防御性异常（已忽略）: %s", e)
                    s = float(p.get('score') or 0.0) * self.PATH_GAIN
                    if s > kw_assoc.get(tgt, 0.0):
                        kw_assoc[tgt] = s
                        kw_meta[tgt] = {'hop': int(p.get('hops') or 1),
                                        'tier': p.get('tier'),
                                        'via': nodes[1:-1][-self.MAX_VIA:]}
                try:
                    ppr = graph.ppr(seed_map, budget, iters=self.PPR_ITERS,
                                    alpha=self.PPR_ALPHA)
                except Exception as e:
                    ppr = {}
                    _log.debug("memory_system PPR 降级: %s", e)
                if ppr:
                    pmax = max(ppr.values()) or 1.0
                    # PPR 只做**加权**，不做**放行**：一个词能不能进候选，永远取决于
                    # 它有没有一条过得了路径分门槛的路径（"路径过滤保可信"）。
                    # 曾经这里用加法把 PPR 分直接加进关键词分 —— 结果被路径过滤剪掉的
                    # 词，又被 hub 通过 PPR 硬塞了回来（自检 R2c 抓到：中间是 hub 时，
                    # 两跳路径分只有 0.0125 < 0.02 本该被剪，却因 PPR 约 0.05 复活）。
                    for _d in (kw_direct, kw_assoc):
                        for _k in list(_d.keys()):
                            _d[_k] = _d[_k] * (1.0 + self.PPR_MIX *
                                               (float(ppr.get(_k) or 0.0) / pmax))
            # ④ 关键词级过滤：联想强度低于路径阈值的直接不要（防"顺带一提"混进来）
            for k in [k for k, v in kw_assoc.items() if v < _floor]:
                kw_assoc.pop(k, None)
                kw_meta.pop(k, None)

            # ---- ③ 融合成片段分 ----
            frag_src = {}   # idx -> 最强来源（直接命中优先于联想）
            for k, w in kw_direct.items():
                for idx in self._index.get(k, ()):
                    if 0 <= idx < len(self.fragments):
                        cur = frag_src.get(idx)
                        if cur is None or (1, w) > (cur['direct'], cur['w']):
                            frag_src[idx] = {'w': w, 'kw': k, 'direct': 1,
                                             'meta': kw_meta.get(k, {})}
            for k, w in kw_assoc.items():
                for idx in self._index.get(k, ()):
                    if 0 <= idx < len(self.fragments):
                        cur = frag_src.get(idx)
                        if cur is None or (0, w) > (cur['direct'], cur['w']):
                            frag_src[idx] = {'w': w, 'kw': k, 'direct': 0,
                                             'meta': kw_meta.get(k, {})}

            ranked = []
            for idx, src in frag_src.items():
                f = self.fragments[idx]
                if f.get('superseded'):
                    continue      # 第246轮：被新主张取代的旧主张不再被想起
                st = float(f.get('strength', 0.4))
                sal = float(f.get('salience', 0.4))
                try:
                    age = max(0.0, now - float(f.get('t', now)))
                except Exception:
                    age = 0.0
                rec = 1.0 / (1.0 + age / 86400.0)
                score = (src['w'] * (0.35 + 0.65 * st) * (0.60 + 0.60 * sal)
                         * (0.70 + 0.50 * rec))
                ranked.append((score, idx, src))
            ranked.sort(key=lambda x: -x[0])

            # 关键记忆优先（人对重要的事印象更深）
            key_hits = []
            _probe = list(cue_kw) + list(kw_assoc)
            for k in self.keys:
                if k.get('superseded'):
                    continue      # 第246轮：被取代的旧主张不再被想起
                t = str(k.get('text') or '')
                # ★★★ 第193轮：内在活动只有「动词 + 地点」两个词，而没有人会在聊天时
                #   说出"盘算"这两个字 ⇒ 只拿 `text` 匹配，它**永远召不回来**。
                #   所以只对 `kind == 'inner'` 把地点并进匹配面；其余关键记忆逐字不变
                #   （`记忆别放 E 盘` 那条不许因为这次改动多匹配或少匹配）。
                hay = t
                if str(k.get('kind')) == 'inner':
                    hay = t + ' ' + str((k.get('meta') or {}).get('where') or '')
                for kw in _probe:
                    if kw and kw in hay:
                        key_hits.append(k)
                        break
            for k in sorted(key_hits, key=lambda k: -float(k.get('last_at', 0)))[:2]:
                _km = k.get('meta') or {}
                out.append({
                    'kind': k.get('kind'), 'who': 'key', 'text': k.get('text'),
                    'when': self._freshness(k.get('t'), now),
                    'day': self._day_of(k.get('t')), 'tod': self._tod_of(k.get('t')),
                    # 第193轮：内在活动渲染要用（地点 / 是谁在想）；老记录取到空串。
                    'where': str(_km.get('where') or ''),
                    'who_meta': str(_km.get('who') or ''),
                    'score': 1.0, 'is_key': True,
                    # ★ 第246轮：元记忆（推断要带"是猜的"；被挑战过的主张要留余地）
                    'claim_type': k.get('claim_type') or 'fact',
                    'confidence': k.get('confidence'),
                    'challenged': bool(k.get('challenged')),
                })

            for score, idx, src in ranked:
                f = self.fragments[idx]
                meta = src['meta'] or {}
                out.append(self._digest_item(
                    f, score, now, via=meta.get('via'), tier=meta.get('tier'),
                    hop=meta.get('hop'), direct=bool(src['direct']),
                    match_kw=src['kw']))
                if reinforce:
                    self._reinforce(f, now, 0.6)

            # 片段不够时补日摘要（"我记得那天大概聊过…"）
            if len(out) < limit:
                for day in sorted(self.digests.keys(), reverse=True):
                    if len(out) >= limit:
                        break
                    d = str(self.digests.get(day) or '')
                    if any(kw in d for kw in _probe):
                        out.append({'kind': 'digest', 'who': 'self', 'text': d,
                                    'when': day, 'day': day, 'tod': '', 'score': 0.3,
                                    'is_digest': True})

            # ★ 第227轮（217 F1）：**回溯型问句兜底** —— "你还记得我们之前聊过什么吗"
            #   这类问句抽不出任何具体话题词（`_probe` 只有"记得/之前/聊过"），
            #   与日摘要零重叠 ⇒ 上面那段永远 0 命中。用户口径：这类问句要能答上来。
            #   ⇒ 一条都没想起来、而问句带回溯标记时，放行**最近 1 条**日摘要；
            #     连摘要都没有（新库）就放行最近 1 条片段。
            if not out and self.is_recollect_cue(cue):
                _days = sorted(self.digests.keys(), reverse=True)
                if _days:
                    _day = _days[0]
                    out.append({'kind': 'digest', 'who': 'self',
                                'text': str(self.digests.get(_day) or ''),
                                'when': _day, 'day': _day, 'tod': '', 'score': 0.2,
                                'is_digest': True})
                else:
                    _live = [x for x in self.fragments if not x.get('superseded')]
                    if _live:
                        _f = max(_live, key=lambda x: float(x.get('t', 0) or 0))
                        out.append(self._digest_item(_f, 0.2, now, direct=True))

            # ④ 重排去重降冗余（MMR 式：说的是同一件事的只留一条；同日限 N 条）
            from memory_graph import MemoryGraph as _MG
            out = (_MG.rerank(out, limit=limit, overlap_threshold=self.RERANK_OVERLAP,
                              max_per_day=self.RERANK_MAX_PER_DAY)
                   if _MG is not None else out[:limit])

            # ⑤ LLM 验证挡无关（**可选、默认关闭**，且必须由预算给出额度）
            # 默认 max_llm_calls=0 → 这一整块永不执行：离线优先、零额外开销。
            # 只有调用方显式 `set_verifier()` 且把预算调成正数，才会真的去问模型。
            if (self._verifier is not None and budget is not None
                    and int(getattr(budget, 'max_llm_calls', 0) or 0) > 0
                    and int(self.recall_stats.get('llm_calls') or 0)
                        < int(budget.max_llm_calls)):
                try:
                    _kept = self._verifier(list(out), cue, budget)
                    if isinstance(_kept, (list, tuple)):
                        out = list(_kept)
                    self.recall_stats['llm_calls'] = \
                        int(self.recall_stats.get('llm_calls') or 0) + 1
                except Exception as e:
                    _log.debug("memory_system LLM 验证降级（保留原结果）: %s", e)

            # ---- ⑤ 记账：这次召回用了哪些边/多少跳/什么层（供反馈与指标）----
            token = self._recall_seq
            self._recall_seq += 1
            for it in out:
                it['recall_token'] = token
            self._note_recall(token, cue_kw, all_paths, out, kw_assoc, now)
            if reinforce and out:
                self.autosave()
        except Exception as e:
            _log.debug("memory_system 召回失败（已忽略）: %s", e)
        return out[:limit]

    # ------------------------------------------------------- 召回记账与反馈
    def _note_recall(self, token, cue_kw, paths, items, kw_assoc, now):
        """记录一次召回（指标 + 供反馈回填的路径），并截断日志长度。"""
        try:
            with self._lock:
                by_tier, by_hop = {}, {}
                for it in items:
                    t = it.get('tier') or 'direct'
                    by_tier[t] = by_tier.get(t, 0) + 1
                    self.recall_stats['by_tier_total'][t] = \
                        self.recall_stats['by_tier_total'].get(t, 0) + 1
                    h = it.get('hop')
                    if h is not None:
                        by_hop[h] = by_hop.get(h, 0) + 1
                        self.recall_stats['by_hop_total'][h] = \
                            self.recall_stats['by_hop_total'].get(h, 0) + 1
                self.recall_stats['queries'] += 1
                self.recall_stats['items'] += len(items)
                self._recall_log[token] = {
                    'ts': now, 'cue_kw': list(cue_kw), 'paths': paths[:40],
                    'assoc_kw': list(kw_assoc), 'items': [
                        {'match_kw': it.get('match_kw'),
                         'tier': it.get('tier') or 'direct',
                         'hop': it.get('hop'),
                         'text': str(it.get('text') or '')[:40]} for it in items],
                }
                if len(self._recall_log) > self.RECALL_LOG_MAX:
                    for old in sorted(self._recall_log.keys())[:-self.RECALL_LOG_MAX]:
                        self._recall_log.pop(old, None)
        except Exception as e:
            _log.debug("memory_system 召回记账失败（已忽略）: %s", e)

    def recall_feedback(self, token, success=True, used=1, lr=None):
        """回填一次召回的反馈（**反馈学习边权**）。

        调用时机：那次回忆在对话里真的被用上/被主人接住了 → 成功；被无视/答偏 → 失败。
        正反馈沿"被用过的路径"加边权（tanh 压缩，防单次抖动），负反馈减半；
        同时累计有用率/成功率，供 `consolidate`/`tune` 反哺检索参数。
        """
        stat = None
        try:
            with self._lock:
                stat = self._recall_log.pop(token, None)
                if stat is None:
                    return {'ok': False, 'reason': 'unknown_token'}
                used = max(0, int(used))
                if used:
                    self.recall_stats['used'] += used
                    for it in stat.get('items') or []:
                        t = it.get('tier') or 'direct'
                        self.recall_stats['by_tier_used'][t] = \
                            self.recall_stats['by_tier_used'].get(t, 0) + 1
                if success:
                    self.recall_stats['success_queries'] += 1
            touched = 0
            if self._graph is not None and stat.get('paths'):
                touched = self._graph.feedback(
                    stat['paths'], bool(success),
                    lr=self.FEEDBACK_LR if lr is None else float(lr))
            self.recall_metrics = self.recall_report()
            self.autosave()
            return {'ok': True, 'touched': touched}
        except Exception as e:
            _log.debug("memory_system 召回反馈失败（已忽略）: %s", e)
            return {'ok': False, 'reason': str(e)}

    def set_verifier(self, fn):
        """注入可选的"LLM 验证器"（挡无关的回忆）。

        `fn(items, cue, budget) -> 过滤后的 items`。**默认不注入**：记忆检索要
        离线可用、零额外开销；而一旦注入，是否真的调用还受 `RecallBudget.max_llm_calls`
        限制（预算为 0 时永不调用，见 `recall` 的 ⑤ 段）。传 None 可摘掉。
        """
        self._verifier = fn if callable(fn) else None
        return self._verifier is not None

    def recall_report(self):
        """召回质量评估：噪声率 / 有用率 / 成功率（按层、按跳分桶）。"""
        s = self.recall_stats
        q = max(1, int(s.get('queries') or 0))
        items = int(s.get('items') or 0)
        used = int(s.get('used') or 0)
        tiers = {}
        for t in set(list((s.get('by_tier_total') or {}).keys()) +
                     list((s.get('by_tier_used') or {}).keys())):
            tot = int((s.get('by_tier_total') or {}).get(t) or 0)
            u = int((s.get('by_tier_used') or {}).get(t) or 0)
            tiers[t] = {'total': tot, 'used': u,
                        'useful_rate': round(u / float(tot), 4) if tot else None}
        return {
            'queries': int(s.get('queries') or 0),
            'items': items, 'used': used,
            'noise_rate': round(1.0 - used / float(items), 4) if items else 0.0,
            'useful_rate': round(used / float(items), 4) if items else 0.0,
            'success_rate': round(int(s.get('success_queries') or 0) / float(q), 4),
            'by_tier': tiers,
            'by_hop_total': dict(s.get('by_hop_total') or {}),
            'weak_penalty': round(float(getattr(self._graph, 'weak_penalty', 0.0) or 0.0), 4),
        }

    def consolidate(self, now=None, budget=None):
        """离线巩固（**离线巩固**）：把日摘要/关键记忆里的词团喂回图，再让图自己
        老化/升降级/剪枝，最后按指标微调检索参数。由 `update()` 按间隔触发。
        """
        stats = {}
        try:
            now = float(now if now is not None else time.time())
            extra = []
            # 从日摘要里提炼词团（让"很久以前聊过的东西"也长出新联想）
            for day in sorted(self.digests.keys(), reverse=True)[:30]:
                kws = self._kw_of(str(self.digests.get(day) or ''), limit=5)
                if len(kws) >= 2:
                    extra.append((kws, 1))
            # 关键记忆里的词团（权重 2：重要的事，允许长到中/强边）
            for k in self.keys[-40:]:
                kws = self._kw_of(str(k.get('text') or ''), limit=4)
                if len(kws) >= 2:
                    extra.append((kws, 2))
            if self._graph is not None:
                stats = self._graph.consolidate(now=now,
                                                extra_cooccurrence=extra,
                                                budget=budget)
                stats['tune'] = self._graph.tune(self.recall_metrics or {})
            self._last_consolidate = now
            self._build_index()
        except Exception as e:
            _log.debug("memory_system 离线巩固异常（已忽略）: %s", e)
        return stats

    def _digest_item(self, frag, score, now, via=None, tier=None, hop=None,
                     direct=None, match_kw=None):
        it = {
            'kind': frag.get('kind'), 'who': frag.get('who'),
            'text': frag.get('text'),
            'when': self._freshness(frag.get('t'), now),
            'day': frag.get('day'), 'tod': self._tod_of(frag.get('t')),
            'kw': list(frag.get('kw') or []),
            'score': round(float(score), 4),
        }
        if via:
            it['via'] = list(via)[:self.MAX_VIA]
        if tier:
            it['tier'] = tier
        if hop is not None:
            it['hop'] = int(hop)
        if direct is not None:
            it['direct'] = bool(direct)
        if match_kw:
            it['match_kw'] = match_kw
        # ★ 第246轮：元记忆随召回条目带出（推断在渲染时要带"是猜的"）
        if frag.get('claim_type'):
            it['claim_type'] = frag.get('claim_type')
        if frag.get('confidence') is not None:
            it['confidence'] = frag.get('confidence')
        return it

    # ------------------------------------------------------------ 记错（第198轮）
    def misfire_mode(self, it):
        """这条回忆要不要走样、怎么走样。返回 ``''`` / ``'soften'`` / ``'timeshift'``。

        ★★★ 四类**永不**走样（用户口径「重要的事不会」）：
          `is_key`（关键记忆）、`is_digest`（日摘要）、`PROTECTED_KINDS`、`inner`（内在活动，
          它已经有自己的"好像"口径，再叠一层就假了）。
        ★ 确定性来自 `sha1(salt|id|day|text)`：同一条记忆每次都得到同一个结果 ——
          人也是这样（同一件事稳定地记错成同一个样子），且判据可重放。
        """
        try:
            if not it:
                return ''
            if it.get('is_key') or it.get('is_digest'):
                return ''
            kind = str(it.get('kind') or '')
            if kind == 'inner' or kind in self.PROTECTED_KINDS:
                return ''
            rate = float(getattr(self, 'MISFIRE_RATE', 0.0) or 0.0)
            if rate <= 0.0:
                return ''
            seed = '%s|%s|%s|%s' % (getattr(self, 'MISFIRE_SALT', ''),
                                    it.get('id'), it.get('day'), it.get('text'))
            h = hashlib.sha1(seed.encode('utf-8', 'ignore')).hexdigest()
            if (int(h[:8], 16) / 4294967296.0) >= rate:
                return ''
            return ('soften', 'timeshift')[int(h[8:12], 16) % 2]
        except Exception:
            return ''

    def _misfire_soften(self, body):
        """细节降级：抹掉时刻、数量词变模糊。**只减不增**（新增数字就是编造）。"""
        out = str(body or '')
        for pat, rep in self.MISFIRE_NUM_RULES:
            try:
                out = re.sub(pat, rep, out)
            except Exception:
                continue
        return out.strip()

    def _misfire_shift(self, when, tod):
        """时间漂移：把"今天/昨天/刚才"往后推一档。只动时间词，不动内容。

        ★ 是否保留"的<早上/晚上>"由规则表第三位决定 —— 否则会拼出
          "早些时候的晚上"这种不通顺的话（实测抓到）。
        """
        w = str(when or '')
        t = str(tod or '')
        for a, b, keep_tod in self.MISFIRE_TIME_RULES:
            if a in w:
                w2 = w.replace(a, b)
                return (w2 + (u'的' + t if (keep_tod and t) else '')).strip()
        return (w + (u'的' + t if t else '')).strip()

    def recall_text(self, cue, limit=3):
        """给模型看的"想起片段"中文块（本模块影响对话的出口之一）。

        只在真的想起东西时返回内容，否则返回空串 —— 不能为了显得记性好就硬编。
        """
        try:
            items = self.recall(cue, limit=limit)
        except Exception as e:
            _log.debug("memory_system 召回失败（已忽略）: %s", e)
            return ""
        if not items:
            self._last_recall_token = None
            return ""
        # ★ 第227轮：把这次召回的 token 记在实例上 —— `recall_feedback()` 原来
        #   全仓零调用（反馈学习恒 0）；调用方（main.chat_with_ai）拿它回填。
        try:
            self._last_recall_token = items[0].get('recall_token')
        except Exception:
            self._last_recall_token = None
        lines = ["【零星的回忆（可以自然提一句，别生硬复述）】"]
        for it in items:
            # 第二十轮：`who` 从「主人」改为「你」—— 用户与 Ralsei 是**平级**关系，
            # 不许再让他管对方叫"主人"。这里直接落进发给模型的提示词，
            # 所以是**会真正生效**的一处（不像注释），必须和 persona 口径一致。
            # 兼容：存储里 who 仍是 'user'（历史数据不改写，只改展示标签）。
            who = '你' if it.get('who') == 'user' else (
                '（重要的事）' if it.get('is_key') else '我')
            when = str(it.get('when') or '')
            tod = str(it.get('tod') or '')
            stamp = (when + ('的' + tod if tod else '')).strip()
            body = str(it.get('text') or '')
            # 第十轮：把"怎么想到的"也带上（多跳联想的中间词）——这个信息对模型有
            # 实际价值：它知道这不是顺口胡说，而是"从 A 想到 B 想到 C"，可以说得更自然。
            via = [str(v) for v in (it.get('via') or []) if v]
            hint = ('（由%s联想到的）' % '、'.join(via[:self.MAX_VIA])) if via else ''
            if it.get('kind') == 'inner':
                # ★★★ 第193轮：内在活动**不是"说出口的话"**，绝不能渲染成「说过」。
                #   用户口径「这些记忆可以有一定偏差」⇒ 用"好像 / 那阵子"这类模糊
                #   说法，不假装复述原话、不精确到分钟。
                #   ★ 这里**不拼 `tod`**：`when` 已经是"刚刚/昨天"这种尺度，
                #     再拼就成"刚刚的晚上"（实测读着别扭）。`day`/`tod` 仍在记录里，
                #     需要精确时随时可取。
                _where = str(it.get('where') or '')
                _place = (u'在' + _where) if _where else u''
                _actor = u'你' if str(it.get('who_meta')) == 'user' else u'我'
                _when = str(it.get('when') or '') or str(it.get('day') or '') or u'那阵子'
                lines.append(u"· %s，%s%s好像%s过一阵" % (_when, _actor, _place, body))
            elif it.get('is_digest'):
                lines.append("· %s 的印象：%s" % (stamp or '那天', body))
            else:
                # ★★★ 第198轮：普通片段允许"记偏"（用户口径「真的会记偏」）。
                #   走样时加"好像"，并且**只用两类变换**：细节降级 / 时间漂移。
                #   ★ 不做"把两件事混成一件"——那会改归属，容易变成编造。
                mode = self.misfire_mode(it)
                # ★ 第246轮（元记忆）：推断（confidence < 0.7）不能当"原话"复述；被否定事件
                #   挑战过的主张要留余地。只在命中时才加尾注，普通片段输出逐字不变。
                _hedge = ''
                try:
                    _conf = it.get('confidence')
                    if it.get('challenged'):
                        # 被 ≥2 条否定事件挑战过的主张：先提示"后来好像不是这样了"
                        # （挑战会把 confidence 压到 0.6 倍，不能让它掉进"是猜的"那一档）
                        _hedge = u'（不过后来好像不是这样了）'
                    elif (str(it.get('claim_type') or '') == 'inference'
                            or (isinstance(_conf, (int, float)) and float(_conf) < 0.7)):
                        _hedge = u'（这句是猜的，不一定准）'
                except Exception:
                    _hedge = ''
                if mode:
                    _stamp = self._misfire_shift(when, tod) if mode == 'timeshift' else stamp
                    _body = self._misfire_soften(body) if mode == 'soften' else body
                    lines.append(u"· %s，%s好像说过「%s」%s%s"
                                 % (_stamp or '以前', who, _body, hint, _hedge))
                else:
                    lines.append("· %s，%s说过「%s」%s%s" % (stamp or '以前', who, body, hint, _hedge))
        return "\n".join(lines)

    def reconstruct_scene(self, cue, limit=6):
        """根据零星片段"重构当时的场景"：聚到同一天，拼成一小段叙述。"""
        try:
            items = self.recall(cue, limit=limit, reinforce=False)
        except Exception:
            return ""
        items = [i for i in items if not i.get('is_digest')]
        if not items:
            return ""
        by_day = {}
        for it in items:
            by_day.setdefault(str(it.get('day') or ''), []).append(it)
        day, group = max(by_day.items(),
                         key=lambda kv: sum(float(i.get('score') or 0) for i in kv[1]))
        if not day:
            return ""
        topics, said = [], []
        for it in group[:4]:
            t = str(it.get('text') or '')
            if it.get('who') == 'user' and t and t not in said:
                said.append(t)
        for it in group:
            for k in self._kw_of(str(it.get('text') or ''), limit=3):
                if k not in topics:
                    topics.append(k)
        tod = str(group[0].get('tod') or '')
        head = "那大概是 %s%s，我们正聊着%s。" % (
            day, ('的' + tod if tod else ''), '、'.join(topics[:3]) or '些家常')
        if said:
            head += "我记得你说过「%s」。" % said[0]
        return head

    # ------------------------------------------------------------ 遗忘
    def forget_cycle(self, now=None):
        """遗忘与压缩：衰减 → 日摘要 → 裁剪。返回统计（便于自检/留痕）。

        三条保护（对应"确保不失忆"）：
          · 关键记忆（self.keys / PROTECTED_KINDS）永不删；
          · 最近 `KEEP_FULL_DAYS` 天的片段不压不删；
          · 删除前先把那天的"印象"写进日摘要（细节忘了，梗概留下）。
        """
        stats = {'fragments_before': len(self.fragments), 'forgotten': 0,
                 'digests_new': 0, 'fragments_after': 0, 'keys': len(self.keys)}
        try:
            import math
            now = float(now if now is not None else time.time())
            today = self._day_of(now)

            # ① 强度衰减（艾宾浩斯式）：按**记忆档位**取时间常数，显著度做"侧重点"加权
            # ★★ 第245轮（全量审查 · 高）：衰减基准必须是**上次衰减到的时刻**
            #   （`decay_at`），不是 `seen`。`update()` 每 10 秒调一次本函数，
            #   而 `seen` 只在写入 / 复习时更新 ⇒ 原来每拍都拿 `now - seen` 去乘
            #   **已经衰减过的** `strength` ⇒ 衰减被反复叠乘（10 秒一拍 = 一天被乘
            #   几千次，几分钟就把几天的记忆抹成 0）。改成逐段衰减：本次只乘
            #   `exp(-(now - decay_at)/tau)`，逐次相乘 == 一次衰减到同一时刻（数学等价）。
            #   首次（无 `decay_at`）回落 `seen`/`t` ⇒ **单次结果与原来逐值相同**。
            for f in self.fragments:
                try:
                    _tier = self.tier_of(f)
                    _tau = self.TIER_TAU.get(_tier)
                    if not _tau:
                        continue          # 终身记忆：不衰减
                    st = float(f.get('strength', 0.4))
                    sal = float(f.get('salience', 0.4))
                    last = float(f.get('decay_at') or f.get('seen') or f.get('t') or now)
                    dt = max(0.0, now - last)
                    tau = _tau * (0.5 + sal)
                    f['strength'] = round(max(0.0, st * math.exp(-dt / tau)), 4)
                    f['decay_at'] = now
                except Exception:
                    continue

            # ② 把"已经变老、又还没记摘要"的日子压成日摘要
            by_day = {}
            for f in self.fragments:
                by_day.setdefault(str(f.get('day') or ''), []).append(f)
            for day, frags in by_day.items():
                if not day or day == today or day in self.digests:
                    continue
                newest = max(float(f.get('t', 0)) for f in frags)
                if (now - newest) < self.DIGEST_AFTER_DAYS * 86400.0:
                    continue
                self.digests[day] = self._make_digest(frags)
                stats['digests_new'] += 1

            # ③ 遗忘：只忘"又弱又老又不关键"的（门槛按档位：终身记忆永不删）
            kept = []
            dropped = []
            for f in self.fragments:
                try:
                    age = now - float(f.get('t', now))
                except Exception:
                    age = 0.0
                protected = (age < self.KEEP_FULL_DAYS * 86400.0
                             or str(f.get('kind')) in self.PROTECTED_KINDS)
                _floor = self.TIER_FLOOR.get(self.tier_of(f), self.FORGET_STRENGTH_FLOOR)
                if not protected and float(f.get('strength', 0.0)) < _floor:
                    stats['forgotten'] += 1
                    dropped.append(f)
                    self._archive_fragment(f, now, 'forgotten')
                    continue
                kept.append(f)
            # ★ 第227轮：细节忘了，梗概留下 —— 被忘掉的片段如果那天还没有日摘要，
            #   先把那天的印象压出来（否则"瞬时/短期"的片段一淡出就什么都不剩）。
            if dropped:
                _by_day = {}
                for f in dropped:
                    _by_day.setdefault(str(f.get('day') or ''), []).append(f)
                for _day, _df in _by_day.items():
                    if not _day or _day == today or _day in self.digests:
                        continue
                    _same = [f for f in kept if str(f.get('day') or '') == _day] + _df
                    self.digests[_day] = self._make_digest(_same)
                    stats['digests_new'] += 1

            # ④ 硬上限兜底：还不够就按"强度×显著度"留最强的
            if len(kept) > self.MAX_FRAGMENTS:
                kept.sort(key=lambda f: (float(f.get('strength', 0)) *
                                         (0.5 + float(f.get('salience', 0))),
                                         float(f.get('t', 0))), reverse=True)
                stats['forgotten'] += len(kept) - self.MAX_FRAGMENTS
                for _f in kept[self.MAX_FRAGMENTS:]:
                    self._archive_fragment(_f, now, 'overflow')
                kept = kept[:self.MAX_FRAGMENTS]

            self.fragments = kept
            stats['fragments_after'] = len(self.fragments)

            # ⑤ 日摘要/联想图/关键记忆的体量控制
            if len(self.digests) > self.MAX_DIGEST_DAYS:
                for day in sorted(self.digests.keys())[:-self.MAX_DIGEST_DAYS]:
                    self.digests.pop(day, None)
            # 联想图体量：第十轮起边记录是 dict（带 tier/fb/last），不能再按
            # `int(v)` 排序（那会对 dict 取 int → TypeError，把后面的重建索引也一起带崩）。
            # 交给图自己按"边权之和"裁剪。
            if self._graph is not None:
                self._graph.cap_keys(self.MAX_ASSOC_KEYS)
            if len(self.keys) > self.MAX_KEYS:
                self.keys.sort(key=lambda k: (float(k.get('salience', 0.5)),
                                              float(k.get('last_at', 0))), reverse=True)
                self.keys = self.keys[:self.MAX_KEYS]

            self._build_index()
            stats['keys'] = len(self.keys)
            if stats['forgotten'] or stats['digests_new']:
                self.autosave()
        except Exception as e:
            _log.warning("遗忘周期异常（跳过本轮）: %s", e)
        return stats

    def _archive_fragment(self, frag, now, reason='forgotten'):
        """第246轮：忘掉 ≠ 物理删除 —— 移进归档（不参与召回/索引，可追溯）。

        借鉴 Lysmor「归档不删」：被遗忘的片段从 `fragments` 移出（召回、索引、摘要
        都不再碰它），但留一份带 `archived_at` / `archive_reason` 的副本在 `archive`；
        超过 `MAX_ARCHIVE` 才丢最旧的。隐私清理（`reset_all`）会连归档一起清。
        """
        try:
            rec = dict(frag)
            rec['archived_at'] = float(now)
            rec['archive_reason'] = str(reason)
            self.archive.append(rec)
            if len(self.archive) > self.MAX_ARCHIVE:
                self.archive = self.archive[-self.MAX_ARCHIVE:]
        except Exception as e:
            _log.debug("memory_system 归档失败（已忽略）: %s", e)

    def _make_digest(self, frags):
        """把一天的片段压成一句"印象"：那天聊了什么 + 最难忘的一句。"""
        try:
            from collections import Counter
            cnt = Counter()
            for f in frags:
                for k in (f.get('kw') or []):
                    cnt[k] += 1
            topics = [k for k, _c in cnt.most_common(6)]
            best = max(frags, key=lambda f: float(f.get('salience', 0) or 0))
            snippet = str(best.get('text') or '')[:40]
            tod = self._tod_of(best.get('t'))
            parts = []
            if topics:
                parts.append('聊过' + '、'.join(topics))
            if snippet:
                parts.append('印象最深的是「%s」' % snippet)
            body = '；'.join(parts) or '有过一段没什么内容的闲聊'
            return (tod + '：' + body) if tod else body
        except Exception as e:
            _log.debug("memory_system 日摘要生成失败（已忽略）: %s", e)
            return ''

    # ------------------------------------------------------------ 存储迁移
    def maybe_relocate_storage(self):
        """设备插拔检查：当前存在桌面兜底、而设备已接入 → 搬进设备并清桌面副本。

        对应要求："等下次检测到这个设备接入后再把东西放进去，同时把桌面上的多余的
        记忆清除"。搬运动作本身由 memory_store 负责（先写成功再删源）。
        """
        if getattr(self, '_on_device', False):
            return {'moved': False, 'reason': '已在设备上'}
        try:
            dev = self._store.find_device_dir(create=True)
        except Exception as e:
            return {'moved': False, 'reason': '设备探测失败: %s' % e}
        if not dev:
            return {'moved': False, 'reason': '设备未接入'}
        # 先确保桌面上这份是最新的，再搬
        self.save_memory()
        mv = self._store.migrate_from_fallback(dev)
        self.memory_dir = dev
        self._on_device = True
        self._device_dir = dev
        self.memory_file = self._store.memory_file_in(dev)
        if not os.path.exists(self.memory_file):
            # 设备侧没有文件（搬运没成功）→ 把内存里的现状写过去，至少不丢
            self.save_memory()
        _log.info("记忆存储已迁移到设备目录: %s", mv)
        return mv

    def get_memory_stats(self):
        """记忆体量/位置自检（给日志与验证脚本用）。"""
        try:
            size = os.path.getsize(self.memory_file) if os.path.exists(self.memory_file) else 0
        except Exception:
            size = 0
        strengths = [float(f.get('strength') or 0) for f in self.fragments]
        return {
            'dir': self.memory_dir,
            'on_device': bool(getattr(self, '_on_device', False)),
            'file': self.memory_file,
            'file_bytes': size,
            'fragments': len(self.fragments),
            'keys': len(self.keys),
            'digests': len(self.digests),
            'archive': len(self.archive),
            'assoc_keys': len(self.assoc),
            'short_term': len(self.short_term_memory),
            'interaction_history': len(self.long_term_memory.get('interaction_history') or []),
            'avg_strength': round(sum(strengths) / len(strengths), 4) if strengths else 0.0,
            'index_keys': len(self._index),
            # 第十轮：图与召回质量（噪声率/有用率/成功率）
            'graph': (self._graph.stats() if self._graph is not None else {}),
            'recall': self.recall_report(),
            'recall_log': len(self._recall_log),
        }