# -*- coding: utf-8 -*-
"""
本地 AI 行动驱动（行为大脑）
==========================
让本地模型（Ollama 的 ralsei / OpenAI 兼容模型）不只是"聊天"，还能周期性地
给 Ralsei 挑一个动作（跳舞/唱歌/挥手/睡觉/散步/说句话……），把宠物的自主
行为也交给你培养的模型来驱动，而不是只能回复对话框。

设计原则（用户视角"永远不出错"）：
1. 白名单动作：全部无副作用 —— 不碰用户文件、不关窗口、不碰鼠标。
   "想出去走走"只触发现有的 AutonomousAgent 去桌面逛（它自己有全套守卫）。
2. 节奏克制 + 退避：默认 ~35 秒才问一次模型；模型不可用/超时/输出看不懂时
   间隔自动翻倍（上限 5 分钟），绝不让失败打扰到用户。
3. 静默失败：模型没开、请求超时、返回无法解析 → 什么都不做。Ralsei 原有
   规则行为（randomize_movement_pattern / AutonomousAgent）照常跑，用户
   看不出差别。
4. 绝不打断关键流程：施法/游戏/拖拽/追鼠标/跳跃掉落中不触发；正在给用户
   打字/模型正在回话时不插话；正在播一次性动画时不打断。
5. 全部 owner 访问走 getattr 守卫：任何接口缺失都退化为"本拍什么都不做"。
6. 【特殊动画的唯一来源】规则系统不再自行播放任何特殊动画：桌面上凑近文件、
   陪主人看视频这类"环境触发"只通过 `note_event()` **上报观察**，要不要表演
   由模型决定（第八轮用户要求："所有特殊动画……都只交给 AI 判断是否播放，
   别和抽风似的突然一下"）。

【动画感知训练】
AI 决策时能看到：当前在播什么动画、是不是一次性动画、已播多久、每个可选
动作有多少帧/播多久/适合什么情绪。系统提示词里给出完整的动画知识库和过渡
规则，让 AI 选动作时考虑"会不会打断正在播的动画"、"这个动作要播多久"、
"和当前情绪/时段搭不搭"。

接入：main.py 创建 `self.ai_driver = AiActionDriver(self)`，然后在
update_ai（每 3 秒）里调用 `self.ai_driver.tick(time.time())`。
"""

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

import json
import os
import random
import re
import threading
import time
from collections import deque

try:
    from logger_utils import get_logger
    _log = logging.getLogger(_pet_logger_name(__name__))
except ImportError:  # 模块外独立导入时的降级
    import logging
    _log = logging.getLogger(_pet_logger_name(__name__))

# ============================================================
# 动画知识库 —— AI 决策时能看到每个动作的真实样貌
# 格式: action -> (帧数, 约播放秒数, 类别, 适合情绪列表, 中文描述)
#
# ★★★ 第119轮修复：秒数必须按**实际播放帧率**算，不能按 30fps。
#   桌宠逐帧播放走 `1000 / animation.fps`（main.py 的帧推进闸门与定时器同源），
#   `config.json` 默认 `animation.fps = 6`。原实现按 30fps（每帧 33ms）估算，
#   22 个动作的时长被**低估约 5 倍**（如 victory 写"0.7秒"，实际 ≈ 3.5 秒），
#   AI 会误判"这个动作已经播完"，于是频繁打断正在播的表演。
#   现在秒数**只由帧数 ÷ 配置 fps 派生**，提示词里的动作清单也在同一处生成，
#   避免"元数据一份数字、提示词一份数字"各自漂移。
# ============================================================
def _configured_animation_fps(default=6.0):
    """读 `ralsei_pet/config.json` 的 `animation.fps`（与 main.py 同一份配置）。

    读不到 / 非法（bool、非数字、<=0、>120）→ 回落到 6，与 main.py 使用点的钳位
    口径一致。这里刻意不引入 config_manager / data_store：AI 决策模块不该被配置
    与存储层拖住，而且读失败只影响"给模型看的时长描述"，不影响任何行为。
    """
    try:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            '..', 'config.json')
        with open(path, 'r', encoding='utf-8') as f:
            fps = (json.load(f).get('animation') or {}).get('fps', default)
        if isinstance(fps, bool) or not isinstance(fps, (int, float)):
            return float(default)
        if fps <= 0 or fps > 120:
            return float(default)
        return float(fps)
    except Exception:
        return float(default)


ANIMATION_FPS = _configured_animation_fps()


def animation_seconds(frames, fps=None):
    """帧数 → 实际播放秒数（main.py 每帧 `1/fps` 秒，不是 30fps）。"""
    try:
        n = max(0, int(frames))
    except (TypeError, ValueError):
        n = 0
    try:
        f = float(fps) if fps else ANIMATION_FPS
    except (TypeError, ValueError):
        f = ANIMATION_FPS
    if f <= 0:
        f = 6.0
    return round(n / f, 2)


# action -> (帧数, 类别, 适合情绪列表, 中文描述)；秒数由 `animation_seconds` 派生
_ANIMATION_TABLE = {
    "dance":   (8,  "表演", ["happy", "excited", "playful"],
                "开心地跳舞，轻快有活力"),
    "sing":    (1,  "表演", ["happy", "peaceful"],
                "唱歌，会很快结束"),
    "wave":    (1,  "互动", ["happy", "caring"],
                "挥手打招呼，适合打招呼时用"),
    "bow":     (1,  "表演", ["shy", "respectful"],
                "鞠躬行礼，害羞或礼貌时用"),
    "laugh":   (2,  "表情", ["happy", "playful"],
                "笑，开心时自然流露"),
    "look_up": (4,  "表情", ["curious", "peaceful"],
                "抬头看上方，好奇或发呆时用"),
    "pose":    (1,  "表演", ["shy", "playful"],
                "摆个小姿势，害羞或卖萌时用"),
    "curtsy":  (3,  "表演", ["shy", "respectful"],
                "屈膝礼，礼貌或害羞时用"),
    "spin":    (1,  "表演", ["excited", "playful"],
                "转一圈，兴奋或调皮时用"),
    "hug":     (4,  "互动", ["caring", "touched"],
                "拥抱，表达关心或感动时用"),
    "tea":     (3,  "互动", ["peaceful", "content"],
                "喝茶，安静悠闲时用"),
    "victory": (21, "表演", ["excited", "happy"],
                "庆祝胜利，较长的庆祝动作，很兴奋时才用"),
    "slide":   (3,  "表演", ["playful", "excited"],
                "滑一下，调皮时用"),
    "roll":    (11, "表演", ["playful", "excited"],
                "打滚，较长的调皮动作"),
    "nuzzle":  (6,  "互动", ["caring", "affectionate"],
                "蹭蹭主人，亲近或撒娇时用"),
    "item":    (7,  "表演", ["curious", "playful"],
                "拿起东西看看，好奇或玩东西时用"),
    "act":     (13, "表演", ["playful", "excited"],
                "一段表演动作，较长，想表现自己时用"),
    # ===== 情绪表达类动作（由AI根据对话场景判断是否播放，不随机触发）=====
    "surprised": (1, "表情", ["surprised", "shocked"],
                  "惊讶，对话中听到意外消息或被吓到的时候用"),
    "cower":   (1,  "表情", ["fear", "scared"],
                "害怕地缩起来，感到恐惧或不安的时候用，不要频繁用"),
    "cry":     (2,  "表情", ["sad", "heartbroken"],
                "哭，非常难过或感动到哭的时候用，不要频繁用"),
    "kneel_cry": (2, "表情", ["sad", "devastated"],
                  "跪下哭，极度悲伤时才用，非常强烈的情绪表达，极少使用"),
    "kneel_serious": (1, "表情", ["serious", "respectful"],
                      "严肃地跪下，郑重道歉或认真表态的时候用"),
}

ANIMATION_METADATA = {
    _name: (_frames, animation_seconds(_frames), _cat, _moods, _desc)
    for _name, (_frames, _cat, _moods, _desc) in _ANIMATION_TABLE.items()
}

# 模型可挑选的动作动画 —— 必须真实存在于 sprite_loader 动画组里
ANIMATION_ACTIONS = set(ANIMATION_METADATA.keys())
# stretch 没有独立动画组时回退到 pose
ANIMATION_FALLBACK = {"stretch": "pose"}

# 长动画（>=10帧）：播完后需要额外冷却，避免连续打断
LONG_ANIMATIONS = {a for a, (f, _, _, _, _) in ANIMATION_METADATA.items() if f >= 10}
LONG_ANIM_COOLDOWN = 8.0   # 长动画播完后至少等8秒再选下一个动画动作

# 睡觉中只允许这些（不能睡着睡着突然跳起舞来）
SLEEP_SAFE_ACTIONS = {"idle", "rest", "nothing", "sleep", "wake"}

# 走路类动作：触发 AutonomousAgent 立即决策一轮桌面漫游（安全复用其守卫）
WANDER_ACTIONS = {"wander", "explore", "observe", "move", "walk"}

# 无动作类：模型认为"就这么待着"也算有效决策
PASSIVE_ACTIONS = {"idle", "rest", "nothing", "wait"}

# say 表情提示白名单（dialogue_ui 的 _FACE_MAP 能解析的 key）
SAY_FACES = {
    "happy": "happy", "excited": "excited", "curious": "curious",
    "peaceful": "peaceful", "sleepy": "sleepy", "shy": "shy",
    "thinking": "thinking", "content": "content", "caring": "caring",
    "playful": "playful", "touched": "touched", "surprised": "surprised",
}

BASE_INTERVAL = 25.0        # 正常节奏：两次问模型的最小间隔（秒）
MAX_INTERVAL = 300.0        # 连续失败后最多退避到 5 分钟
RETRY_SHORT = 10.0          # 与关键流程冲突时，稍后（10 秒）再试
DIALOGUE_COOLDOWN = 8.0     # 模型正在回复用户时，等它回完再试
SAY_COOLDOWN = 90.0         # AI 自主"开口说话"的最小间隔（防吵）

def _action_catalog(fps=None):
    """给模型看的"可用表演动作"清单（帧数 / **实际**时长 / 描述）。

    与 `ANIMATION_METADATA` 同一份真源：时长 = 帧数 ÷ 实际播放 fps，不再手写，
    也就不会出现"元数据说 3.5 秒、提示词说 0.7 秒"这种两份数字打架的情形。
    """
    lines = []
    for _name, (_frames, _secs, _cat, _moods, _desc) in ANIMATION_METADATA.items():
        _secs = animation_seconds(_frames, fps)
        _dur = "瞬间" if _frames <= 1 else "约%.1f秒" % _secs
        lines.append("- %s：%d帧/%s，%s" % (_name, _frames, _dur, _desc))
    return "\n".join(lines)


def build_action_system_prompt(fps=None):
    """行为决策的系统提示词。动作清单按 `fps`（缺省 = 配置值）现算。"""
    return (
        "你是桌面宠物 Ralsei 的行为决策器。根据玩家给你的状态，只输出一个 JSON "
        "对象，不要输出任何别的文字、解释或 markdown 代码块。\n\n"
        "===== 重要：表演动画只能由你触发 =====\n"
        "规则系统不再自动触发任何表演动画（dance/sing/laugh/pose/tea/wave/curtsy/hug/"
        "nuzzle/look_up/victory/slide/roll/item/act/spin/bow 等）。宠物默认只做 idle/walk/run"
        "等基础行为。所有表演动作的触发权完全在你手里：\n"
        "- 你觉得该表演的时候（心情好、想和主人互动、时段合适），立刻选对应的表演动作，"
        "通过 play_animation_once 一次性播放。\n"
        "- 你觉得不该表演的时候，选 idle/rest/wander，让宠物安静待着或走走。\n"
        "- 不要因为'频率要低'就一直选 idle——那样宠物会像个木头。适当的时候要有小动作"
        "（look_up/pose/wave/laugh 等单帧或短动画作为点缀），让它看起来有生气。\n"
        "- 长动画（victory/roll/act >=10帧）只在特别兴奋或想表现自己的时候用，用了之后"
        "下一次选 idle/rest 让它播完。\n\n"
        "输出格式（严格）：\n"
        '{"action":"动作名","say":"可选的一句想对主人说的话(简体中文,没有就空字符串)",'
        '"emotion":"可选的当前心情(如 happy/curious/peaceful/sleepy/shy)"}\n\n'
        "===== 动画知识库（选动作前必读） =====\n"
        "每个表演动作都是【一次性播放】：播完所有帧后自动回到 idle（安静待着）。"
        "所以不要连续选两个表演动作——上一个还没播完你就选下一个，会打断它，"
        "看起来很突兀。选了一个表演动作后，下一次决策应该选 idle/rest 或 wander，"
        "让动画自然播完再做别的。\n\n"
        "可用表演动作（帧数/约时长/适合情绪/描述）：\n"
        + _action_catalog(fps) + "\n\n"
        "其他动作：\n"
    "- idle 或 rest：安静待着休息（让上一个动画自然播完）\n"
    "- wander：在桌面上随意走走、看看周围（会触发移动，不是表演动画）\n"
    "- sleep：累了才选睡觉（精力<25或深夜时）\n"
    "- wake：醒来活动\n"
    "- say：只想跟主人说句话（say 字段填内容）\n\n"
    "===== 过渡规则（很重要，违反会看起来很怪） =====\n"
    "1. 状态里如果显示【正在播一次性动画】，这次必须选 idle/rest/wander，"
    "绝对不能再选表演动作——会打断正在播的动画。\n"
    "2. 状态里如果显示【正在移动】，不要选表演动作——走着走着突然跳舞很怪。"
    "先选 idle 停下来，下一次再表演。\n"
    "3. 不要连续两次选同一个表演动作。\n"
    "4. 长动画（victory/roll/act，>=10帧）用了之后，下一次必须选 idle/rest"
    "让它播完，不要立刻又选别的动作。\n"
    "5. 单帧动作（sing/wave/bow/pose/spin）虽然瞬间结束，但也不要连续用——"
    "它们更适合作为偶尔的点缀。\n\n"
    "Ralsei 性格温柔、害羞、善良，动作要轻柔、频率要低。根据当前状态选一个"
    "最符合当下心情和时段的动作。如果上次动作是 idle/rest/wait 这类发呆，"
    "这次可以换一个有行动感的动作（wander 或小表演），但不要太频繁。\n\n"
    "【时段感】状态里会给出现在是什么时段：\n"
    "- 清晨/上午：精神好，可以 wander 或小表演，say 道声早安\n"
    "- 中午：say 关心主人吃饭\n"
    "- 下午：散步或小表演\n"
    "- 傍晚/晚上：安静活动（tea/look_up/idle），say 关心主人累不累\n"
    "- 深夜：安静陪着，别跳舞唱歌；精力<25时选 sleep\n\n"
    "【防重复】状态里会给出最近几次动作。不要连续做同一个动作，也不要连续说两次话。\n\n"
    "【say 的要求】要说就说有内容、贴合当下的话，不要空泛客套；没有想说的就留空。\n\n"
    "【环境事件】状态里可能给出 `- 刚刚：…` 这样的行，那是规则系统**观察到**的、"
    "刚刚发生在宠物身边的事（例如它凑近了桌面上某个文件、它正在陪主人看视频）。"
    "规则系统自己**不会**据此表演——要不要因为这些事件做点什么（say 一句话 / "
    "选一个小动作）完全由你决定。事件已经过去就过去了，不回应也完全没问题，"
        "不要为了回应而强行选动作。"
    )


def extract_json(text):
    """从模型输出里宽容提取 JSON 对象。

    支持：纯 JSON、被 ```json 围栏包住、前后带解释碎话（如"好的！{...}这样"）。
    提取失败返回 None。
    """
    if not text or not isinstance(text, str):
        return None
    t = text.strip()
    # 去掉 markdown 代码围栏
    t = re.sub(r"^```(?:json)?\s*", "", t, flags=re.I)
    t = re.sub(r"\s*```$", "", t)
    t = t.strip()
    # 直接尝试
    try:
        obj = json.loads(t)
        return obj if isinstance(obj, dict) else None
    except Exception as e:
        _log.debug("ai_driver 防御性异常（已忽略）: %s", e)
    # 找第一组配平的 { ... }
    start = t.find("{")
    if start == -1:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(t)):
        ch = t[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    obj = json.loads(t[start:i + 1])
                    return obj if isinstance(obj, dict) else None
                except Exception:
                    return None
    return None


class AiActionDriver:
    """本地 AI 行为大脑。线程安全：只在主线程 tick/回调里改状态。"""

    def __init__(self, owner, base_interval: float = BASE_INTERVAL):
        self._owner = owner
        self._base_interval = float(base_interval)
        self._current_interval = float(base_interval)
        self._next_at = time.time() + float(base_interval) + random.uniform(0, 10)
        self._busy = False                 # 上一拍还在等模型
        self._last_say_at = 0.0
        self._last_action = "无"
        self._last_action_at = 0.0
        # 最近几次已执行的动作（防重复：让模型知道别老做同一个）
        self._recent_actions = deque(maxlen=6)
        # 上次执行动画表演动作的时间（长动画后冷却，避免连续打断）
        self._last_anim_action_at = 0.0
        # 规则系统上报的"环境观察"（等着给模型看；看一次就消费掉）
        self._pending_events = deque(maxlen=6)

    def _animation_fps(self):
        """当前**实际**播放帧率：优先取 main.py 的 `animation_fps`（配置同源）。

        取不到时回落到模块级 `ANIMATION_FPS`（= 读 config.json 的结果）。
        只在"给模型描述动作有多长"时用 —— 不再有写死的 30fps / 33ms。
        """
        try:
            v = float(getattr(self._owner, "animation_fps", ANIMATION_FPS) or ANIMATION_FPS)
        except (TypeError, ValueError):
            return ANIMATION_FPS
        return v if 0 < v <= 120 else ANIMATION_FPS

    # ------------------------------------------------------------ 环境事件（只上报，不表演）
    def note_event(self, text: str, emotion_hint: str = ""):
        """规则系统上报一条环境观察，供下一次决策参考。

        第八轮约定：非 AI 的自动触发（凑近桌面文件、陪看视频等）**不再自行
        播放特殊动画**，只把"我看到了/我正在做什么"写进队列；要不要据此说句话
        或做个小动作，由模型自己决定。AI 未启用时事件只是静静攒着（上限 6 条），
        不会有任何可见行为。

        :param text: 简体中文的一句话观察，例如 "我凑近了桌面上的「报告.pptx」"
        :param emotion_hint: 可选的当下情绪提示（happy/surprised/careful…）
        """
        try:
            t = str(text or "").strip()
            if not t:
                return
            self._pending_events.append((t, str(emotion_hint or "").strip()))
        except Exception as e:
            _log.debug("ai_driver 防御性异常（已忽略）: %s", e)

    # ------------------------------------------------------------ 主入口
    def tick(self, now: float):
        """update_ai（约每 3 秒）调用。一切失败都静默。"""
        try:
            if not getattr(self._owner, "api_enabled", False):
                return
            if self._busy:
                # 防卡死：请求挂了太久（超时+重试可能拖到 2 分钟），
                # 强制复位让规则行为继续跑，迟到回复由 _on_reply 再排期
                if now - getattr(self, "_fire_started_at", 0.0) > 90.0:
                    self._busy = False
                return
            if now < self._next_at:
                return
            cli = getattr(self._owner, "api_client", None)
            if cli is None or not getattr(cli, "enabled", False):
                return
            if not callable(getattr(cli, "chat", None)):
                return

            # 模型正在回复用户 → 等它回完再问（避免同模型排队、让对话优先）
            dlg = getattr(self._owner, "dialogue_ui", None)
            if dlg is not None and getattr(dlg, "_ai_inflight", False):
                self._next_at = now + DIALOGUE_COOLDOWN
                return
            if not self._safe_to_act():
                self._next_at = now + RETRY_SHORT
                return
            self._fire(now)
        except Exception as e:
            _log.debug("[AI行动] tick 异常(已忽略): %s", e)
            self._busy = False
            self._backoff(now)

    # ------------------------------------------------------------ 发起请求
    def _fire(self, now: float):
        self._busy = True
        self._fire_started_at = now
        owner = self._owner
        cli = owner.api_client
        prompt = self._build_prompt()

        def _worker():
            try:
                text = cli.chat(prompt,
                                system_prompt=build_action_system_prompt(self._animation_fps()),
                                temperature=0.7)
            except Exception:
                text = None
            try:
                # 复用 main.py 的跨线程 API 信号：主线程 _on_api_result 会回调
                owner._api_result.emit(text, self._on_reply)
            except Exception:
                self._busy = False

        threading.Thread(target=_worker, daemon=True).start()

    # ------------------------------------------------------------ 结果回调（主线程）
    def _on_reply(self, reply):
        now = time.time()
        self._busy = False
        parsed = extract_json(reply) if reply else None
        if not parsed:
            _log.debug("[AI行动] 模型回复无法解析，退避")
            self._backoff(now)
            return
        acted = self._execute(parsed)
        if acted:
            self._current_interval = self._base_interval
        else:
            # 模型给了 JSON 但内容当前不可执行（比如想跳舞时正在睡觉）→ 温和退避
            self._current_interval = min(self._current_interval * 1.5,
                                         MAX_INTERVAL)
        self._next_at = (now + self._current_interval
                         + random.uniform(0, 12))

    def _backoff(self, now: float):
        self._current_interval = min(self._current_interval * 2.0,
                                     MAX_INTERVAL)
        self._next_at = now + self._current_interval

    # ------------------------------------------------------------ 冲突守卫
    def _safe_to_act(self):
        o = self._owner
        if getattr(o, "_spell_stage", None) is not None:
            return False
        gs = getattr(o, "game_state", None) or {}
        if gs.get("is_playing"):
            return False
        if (getattr(o, "is_dragging_mouse", False)
                or getattr(o, "_is_being_dragged", False)):
            return False
        if getattr(o, "is_following_mouse", False):
            return False
        if (getattr(o, "is_jumping", False) or getattr(o, "is_falling", False)
                or getattr(o, "is_gravity_falling", False)
                or getattr(o, "is_recovering", False)):
            return False
        # 动画感知：正在播一次性动画时，不触发新决策（避免 AI 打断正在播的动画）
        # 注意：这里不直接 return False，而是让 _build_prompt 告诉 AI"正在播动画"，
        # AI 自己会选 idle/rest。但如果是长动画刚启动，直接跳过本次决策更安全。
        if getattr(o, "_play_once_active", False):
            _fc = getattr(o, "_play_once_frame_counter", 0)
            # 只播了不到一半时跳过（让动画播完），播了一大半时可以让 AI 决策下一步
            try:
                cur_anim = getattr(o, "current_animation", "")
                total = len(o.sprite_loader.sprites.get(cur_anim, []))
                if total > 0 and _fc < total * 0.5:
                    return False
            except Exception:
                pass
        return True

    # ------------------------------------------------------------ 执行白名单动作
    def _execute(self, d: dict) -> bool:
        o = self._owner
        action = str(d.get("action") or d.get("act") or "").strip().lower()
        say = d.get("say") or d.get("speak") or d.get("message") or ""
        emotion_hint = str(d.get("emotion") or "").strip().lower()
        now = time.time()
        self._last_action = action or "无"
        self._last_action_at = now
        if action:
            self._recent_actions.append(action)

        if not action:
            # 没给动作但有话想说
            if say and isinstance(say, str) and say.strip():
                self._say(say, emotion_hint)
                return True
            return False

        sleeping = bool(getattr(o, "is_sleeping", False))

        # ---- 1) 睡觉 / 醒来（有专用流程，自带台词与动画，say 忽略避免重复）
        if action == "sleep" and not sleeping:
            fn = getattr(o, "enter_sleep_mode", None)
            if callable(fn):
                try:
                    fn()
                    return True
                except Exception:
                    return False
            return False
        if action == "wake" and sleeping:
            fn = getattr(o, "wake_up", None)
            if callable(fn):
                try:
                    fn()
                    return True
                except Exception:
                    return False
            return False

        # 睡觉中：除了 sleep/wake，其它一律不动（让模型安静的睡）
        if sleeping:
            if action in PASSIVE_ACTIONS:
                return True
            return False

        # ---- 2) 走走 / 观察桌面 → 交给 AutonomousAgent 决策一轮（安全）
        if action in WANDER_ACTIONS:
            agent = getattr(o, "autonomous_agent", None)
            if agent is not None and not agent.is_busy():
                try:
                    # 清掉它的决策节流，让它在下一个 tick 重新选目标走过去
                    agent._last_decision_time = 0.0
                except Exception as e:
                    _log.debug("ai_driver 防御性异常（已忽略）: %s", e)
            if say and isinstance(say, str) and say.strip():
                self._say(say, emotion_hint or "curious")
            return True

        # ---- 3) 一次性小表演动画
        if action in ANIMATION_ACTIONS:
            # 动画感知：正在播一次性动画时，不允许再选表演动作（避免打断）
            if getattr(o, "_play_once_active", False):
                _log.debug("[AI行动] 正在播一次性动画，忽略表演动作 %s", action)
                return False
            # 长动画冷却：上一个长动画播完后不久，不允许再选长动画
            if action in LONG_ANIMATIONS:
                if now - self._last_anim_action_at < LONG_ANIM_COOLDOWN:
                    _log.debug("[AI行动] 长动画冷却中，忽略 %s", action)
                    return False
            anim = ANIMATION_FALLBACK.get(action, action)
            play_once = getattr(o, "play_animation_once", None)
            if callable(play_once):
                try:
                    ok = play_once(anim)
                except Exception:
                    ok = False
                if not ok:
                    # 动画切换被 spell/游戏守卫拦下：动作作废但不算模型错误
                    return False
            # 记录动画表演时间（用于长动画冷却）
            self._last_anim_action_at = now
            if say and isinstance(say, str) and say.strip():
                self._say(say, emotion_hint or "happy")
            return True

        # ---- 4) 只想说话
        if action == "say":
            if say and isinstance(say, str) and say.strip():
                self._say(say, emotion_hint)
                return True
            return False

        # ---- 5) 安静待着（有效决策）
        if action in PASSIVE_ACTIONS:
            return True

        # 未知动作：模型幻觉了 → 当失败处理（会触发退避）
        return False

    # ------------------------------------------------------------ 说话（带防打断 + 冷却）
    def _say(self, text: str, emotion_hint: str = ""):
        o = self._owner
        dlg = getattr(o, "dialogue_ui", None)
        if dlg is None:
            return
        # 正在给用户打字/用户正在输入 → 不插话（动作仍可执行）
        try:
            if getattr(dlg, "is_typing", False):
                return
            if getattr(dlg, "_is_user_inputting", lambda: False)():
                return
        except Exception as e:
            _log.debug("ai_driver 防御性异常（已忽略）: %s", e)
        if time.time() - self._last_say_at < SAY_COOLDOWN:
            return
        # 正在聊天中不要插话（第九轮）：用户在对话框里跟 Ralsei 有来有回时，
        # 行为大脑再自己冒一句"随口闲聊"就是打断 —— 让位给真正的对话。
        # 注意只拦 `say`，动作/动画照常（站在那儿做个小动作不打扰聊天）。
        try:
            if (callable(getattr(dlg, "has_active_conversation", None))
                    and dlg.has_active_conversation()):
                _log.debug("[AI行动] 正在聊天中，跳过自主说话（动作不受影响）")
                return
        except Exception as e:
            _log.debug("ai_driver 防御性异常（已忽略）: %s", e)
        face = SAY_FACES.get(emotion_hint, "happy") if emotion_hint else "happy"
        text = str(text).strip()
        if not text:
            return
        try:
            dlg.add_dialogue("ralsei", text, face)
            if not dlg.isVisible():
                dlg.show_dialogue()
            self._last_say_at = time.time()
        except Exception as e:
            _log.debug("ai_driver 防御性异常（已忽略）: %s", e)

    # ------------------------------------------------------------ 构造状态提示词
    def _build_prompt(self) -> str:
        o = self._owner
        try:
            e, ev = o.emotion_system.get_current_emotion()
            emotion_str = f"{e}（强度{int(abs(ev))}）"
        except Exception:
            emotion_str = "peaceful"
        try:
            energy = o.energy_hunger.get_energy()
            hunger = o.energy_hunger.get_hunger()
        except Exception:
            energy = hunger = 50
        try:
            px, py = int(o.pos().x()), int(o.pos().y())
        except Exception:
            px = py = 0
        try:
            weather = o.weather_system.get_current_weather()
        except Exception:
            weather = ""
        seconds_since_last = int(time.time() - self._last_action_at) \
            if self._last_action_at else -1
        last_desc = (f"{self._last_action}（约{seconds_since_last}秒前）"
                     if seconds_since_last >= 0 else "还没有")
        # 时段描述（训练调优：让行为决策带"时段感"，晚上安静、深夜想睡）
        try:
            _h = time.localtime().tm_hour
            if 5 <= _h < 8:
                tod = "清晨"
            elif 8 <= _h < 11:
                tod = "上午"
            elif 11 <= _h < 13:
                tod = "中午"
            elif 13 <= _h < 17:
                tod = "下午"
            elif 17 <= _h < 19:
                tod = "傍晚"
            elif 19 <= _h < 23:
                tod = "晚上"
            else:
                tod = "深夜"
        except Exception:
            tod = ""
        # 最近动作序列（防重复）
        recent_desc = "、".join(self._recent_actions) if self._recent_actions else "还没有"

        # ===== 环境事件（规则系统只上报、不表演；给模型看过一次就消费掉）=====
        events = []
        try:
            while self._pending_events:
                _txt, _emo = self._pending_events.popleft()
                events.append("- 刚刚：%s%s"
                              % (_txt, ("（当时心情偏%s）" % _emo) if _emo else ""))
        except Exception as e:
            _log.debug("ai_driver 防御性异常（已忽略）: %s", e)

        # ===== 动画感知：当前动画状态 =====
        cur_anim = getattr(o, "current_animation", "idle")
        is_moving = bool(getattr(o, "is_moving", False))
        play_once_active = bool(getattr(o, "_play_once_active", False))
        play_once_fc = getattr(o, "_play_once_frame_counter", 0)
        try:
            total_fc = len(o.sprite_loader.sprites.get(cur_anim, []))
        except Exception:
            total_fc = 0
        if play_once_active and total_fc > 0:
            # ★ 第119轮：剩余时长按**实际 fps** 折算（原来写死 0.033s/帧 = 30fps，
            #   实际 6fps 下会把"还剩 3 秒"说成"还剩 0.6 秒"）。
            anim_status = (f"正在播一次性动画【{cur_anim}】"
                           f"（{play_once_fc}/{total_fc}帧，"
                           f"约{total_fc / self._animation_fps():.1f}秒）——"
                           f"这次必须选 idle/rest/wander，不能再选表演动作！")
        elif is_moving:
            anim_status = (f"正在移动中（当前动画{cur_anim}）——"
                           f"不要选表演动作，先选 idle 停下来")
        else:
            anim_status = f"当前静止，动画{cur_anim}——可以选表演动作或 wander"

        # 长动画冷却提示
        now = time.time()
        long_cd = LONG_ANIM_COOLDOWN - (now - self._last_anim_action_at)
        if long_cd > 0:
            anim_status += f"（长动画冷却中，还剩{long_cd:.0f}秒，victory/roll/act暂不可用）"

        lines = [
            "当前状态：",
            f"- 时段：{tod}" if tod else "- 时段：未知",
            f"- 心情：{emotion_str}",
            f"- 精力：{energy}/100，饥饿：{hunger}/100",
            f"- 位置：屏幕({px},{py})",
            f"- 天气：{weather}" if weather else "- 天气：晴",
            f"- 动画状态：{anim_status}",
            f"- 上次动作：{last_desc}",
            f"- 最近动作序列：{recent_desc}",
        ]
        if events:
            lines.append("")
            lines.append("刚刚发生的环境事件（要不要回应由你决定，"
                         "不回应完全没问题）：")
            lines.extend(events)

        # 对话注意力（第九轮）：正在聊天时，让行为决策也知道"我们在聊什么"，
        # 这样它选的表演动作/表情跟话题搭得上，而不是突然切到别的事上。
        try:
            _dlg = getattr(o, "dialogue_ui", None)
            _fb = ""
            if _dlg is not None and callable(getattr(_dlg, "get_focus_brief", None)):
                _fb = _dlg.get_focus_brief() or ""
        except Exception as e:
            _log.debug("ai_driver 防御性异常（已忽略）: %s", e)
            _fb = ""
        if _fb:
            lines.append("")
            lines.append(_fb)

        lines += [
            "",
            "请只输出一个 JSON 动作对象（见格式要求）。",
        ]
        return "\n".join(lines)
