"""Ralsei 对话框 UI — Deltarune 风格。

外部 API（main.py 调用的）保持不变：
    add_dialogue(speaker, message, face_type="normal")
    show_dialogue(message=None)
    hide_dialogue()
    send_message()
    stop_typing()
    handle_chat_commands(user_input) -> str|None
    handle_file_commands(user_input) -> str|None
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

import os

from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                             QTextEdit, QPushButton, QFrame, QSizePolicy,
                             QApplication, QGraphicsDropShadowEffect)
from PyQt5.QtGui import QFont, QColor, QFontDatabase
from PyQt5.QtCore import Qt, QPoint, QTimer, QPropertyAnimation, QEasingCurve, QRect

try:
    from logger_utils import get_logger
except ImportError:  # 允许被包外单独导入
    import logging

    def get_logger(name):
        return logging.getLogger(_pet_logger_name(name))

try:
    from conversation_focus import ConversationFocus
except ImportError:  # 允许被包外单独导入（如单测直接跑本文件）
    import os as _os
    import sys as _sys
    _sys.path.append(_os.path.dirname(_os.path.abspath(__file__)))
    try:
        from conversation_focus import ConversationFocus
    except ImportError:
        ConversationFocus = None

try:
    import dr_textbox as _drbox
except ImportError:  # 允许被包外单独导入（如单测直接跑本文件）
    import os as _os2
    import sys as _sys2
    _sys2.path.append(_os2.path.dirname(_os2.path.abspath(__file__)))
    import dr_textbox as _drbox

# ★★ 第190轮续：需要"这个动作**有没有**匹配到具体情绪"这个**可观测**结论。
#   `event_speech` 是纯逻辑模块（只 import random/re，不碰 Qt）⇒ 不会形成环。
#   取不到就退化成"永远没匹配"（全部走旁白）—— **宁可多说一句旁白，
#   也不要静默地什么都不显示**（后者用户根本看不出发生了什么）。
try:
    from event_speech import act_to_emotion_ex as _act_ex
    from event_speech import ACT_EMOTION_FALLBACK as _ACT_FALLBACK
    from event_speech import is_scene_act as _is_scene_act
    from event_speech import is_inner_act as _is_inner_act
    # ★ 第193轮：内在活动 → 记忆四要素。动词表只在 `event_speech` 拆一次，
    #   这里只拿"摘括号"和"取动词"两个出口，不重复词表（防两处漂移）。
    from event_speech import iter_inner_acts as _iter_inner_acts
    from event_speech import inner_verb as _inner_verb
except ImportError:  # 允许被包外单独导入
    try:
        from modules.event_speech import act_to_emotion_ex as _act_ex
        from modules.event_speech import ACT_EMOTION_FALLBACK as _ACT_FALLBACK
        from modules.event_speech import is_scene_act as _is_scene_act
        from modules.event_speech import is_inner_act as _is_inner_act
        from modules.event_speech import iter_inner_acts as _iter_inner_acts
        from modules.event_speech import inner_verb as _inner_verb
    except ImportError:
        _act_ex = None
        _ACT_FALLBACK = 'neutral'

        def _is_scene_act(act):
            return False

        def _is_inner_act(act):
            return False

        def _iter_inner_acts(text):
            return ()

        def _inner_verb(act):
            return ''

_log = logging.getLogger(_pet_logger_name(__name__))


def _drop_paren_span(text, inner):
    """从 `text` 里删掉**恰好这一个** `（inner）` / `(inner)`（只删第一次命中）。

    ★ 第193轮：不用正则替换。`inner` 是刚从原文里摘出来的**字面量**，直接按字面
      删最不容易误伤（正则还得转义一堆括号与标点）。两种括号各试一次，是因为
      模型并不总用全角 —— 只认全角会把半角那批漏在片段里。
    ★ 删不到就原样返回：宁可多留一句，也不能因为"没匹配上"把整句吞掉。
    """
    if not isinstance(text, str) or not inner:
        return text
    for l, r in ((u'（', u'）'), (u'(', u')')):
        span = l + inner + r
        if span in text:
            return text.replace(span, u'', 1)
    return text


# ---------------------------------------------------------------------------
# 角色档位（第113轮h）—— 机器档角色的「全大写」由**渲染层**表现，不由模型
# ---------------------------------------------------------------------------
try:
    import npc_persona as _npcp
except ImportError:  # 允许被包外单独导入（如单测直接跑本文件）
    try:
        import os as _os3
        import sys as _sys3
        _sys3.path.append(_os3.path.dirname(_os3.path.abspath(__file__)))
        import npc_persona as _npcp
    except ImportError:
        _npcp = None

#: 只把 ASCII 小写转大写：中文原样、标点原样。
#: ★ 用 `translate` 而不是 `str.upper()`：`upper()` 会把 `ß` 变成 `SS`（长度都变），
#:   还会动到某些全角字符；而我们要的只是"拉丁字母看起来像机器人喊出来的"。
_ASCII_UPPER = str.maketrans('abcdefghijklmnopqrstuvwxyz',
                             'ABCDEFGHIJKLMNOPQRSTUVWXYZ')


def _caps_on(npc_id):
    """该 NPC 的台词是否**显示层全大写**（读 `assets/npc/_kinds.json` 的 `caps`）。

    ★ 判据是 `caps_of()` 而**不是** `kind_of() == 'machine'`：
      两者正交 —— `ot_papyrus` / `ut_papyrus` 是骷髅、`queen` 是暗之民，
      都不该按机器口吻说话，但原作里都是全大写；反过来 `os_kelvin` 是机器却不大写。
      用 kind 当大写判据会同时漏掉前者、多算后者。
    ★ 任何异常都返回 False：观感只是增强，**不能**因为一个 json 读不到
      就让整条对话渲染失败（那样用户看到的是"桌宠坏了"，不是"档位没配"）。
    """
    if _npcp is None:
        return False
    try:
        return bool(_npcp.caps_of(npc_id))
    except Exception as e:  # 修复：原先静默吞噬
        _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
        return False


# ---------------------------------------------------------------------------
# 加载项目根目录下的"普通字体.ttf"，作为 Ralsei 说话字体（全局注册一次）
# ---------------------------------------------------------------------------
_FONT_FAMILY = None
def _load_ralsei_font():
    global _FONT_FAMILY
    if _FONT_FAMILY is not None:
        return _FONT_FAMILY
    try:
        _root = os.path.abspath(
            os.path.join(os.path.dirname(__file__), '..', '..'))
        path = os.path.join(_root, '普通字体.ttf')
        if os.path.exists(path):
            fid = QFontDatabase.addApplicationFont(path)
            if fid != -1:
                families = QFontDatabase.applicationFontFamilies(fid)
                if families:
                    _FONT_FAMILY = families[0]
    except Exception as e:  # 修复：原先静默吞噬
        _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
    return _FONT_FAMILY


# 像素字体是否关闭抗锯齿：原作 fnt_main 是位图字体（8bitoperator JVE），
# 关掉 AA 才有同等锐利感。置 False 可回退到平滑渲染（对照用）。
_PIXEL_NOAA = True


def _ralsei_font(point_size, bold=False):
    """对话框用字体：优先项目根的像素字体（`普通字体.ttf` = FZXS12）。"""
    fam = _load_ralsei_font()
    f = QFont(fam if fam else "微软雅黑", point_size)
    f.setBold(bool(bold))
    if fam and _PIXEL_NOAA:
        f.setStyleStrategy(QFont.NoAntialias)
    else:
        f.setStyleStrategy(QFont.PreferAntialias)
    return f


# 原作 scr_textsound() 的规则：这些字符**不**播打字音（空格与标点）。
# 原文逐个 if 列出 12 个：`&` `" "` `^` `!` `.` `?` `,` `:` `/` `\` `|` `*`
# （`\` 在源码里写作 `"\\"`）。中文正文用的是全角标点，故一并补上。
_TEXT_SOUND_SKIP = frozenset(
    " &^!?.,:/\|*"                     # 原作 ASCII 表（12 个，含 ?）
    "　，。！？：；、…—～·「」『』（）《》〈〉“”‘’"  # 全角/中文标点
)


def _should_play_text_sound(ch):
    """等价 scr_textsound 的 play 判定：空格与标点静音。"""
    if not ch:
        return False
    return ch not in _TEXT_SOUND_SKIP


# ---------------------------------------------------------------------------
# 表情类型 → 素材文件名（不含 .png）。全部走 sprite_loader.get_face() 加载。
# ---------------------------------------------------------------------------
_FACE_MAP = {
    # 兜底
    "normal": "face_normal",
    "neutral": "face_normal",
    # 开心
    "happy": "face_happy_very",
    "happy_extremely": "face_happy_extremely",
    "happy_very": "face_happy_very",
    "laughing": "face_happy_very",
    "playful": "face_happy and playful",
    # 感动 / 关心 / 感激
    "caring": "face_shy with touched and happy",
    "grateful": "face_shy with touched and happy",
    "touched": "face_shy with touched and happy",
    # 满足 / 平静
    "content": "face_normal_smile_little",
    "peaceful": "face_normal_smile_little",
    "calm": "face_normal_smile_little",
    "sleepy": "face_normal_smile_little",
    # 乐于助人（友好微笑）
    "helpful": "face_happy_very",
    # 微笑
    "normal_smile_little": "face_normal_smile_little",
    "normal_smile": "face_normal_smile_little",
    # 鼓励（游戏失败等场景的安抚微笑）。
    # 修复：此前无此键，_resolve_face_name 兜底拼成不存在的 face_encouraging，
    # 头像渲染成灰色"?"占位图（entertainment_system 游戏失败分支触发）。
    "encouraging": "face_normal_smile_little",
    # 惊讶
    "surprised": "face_a little surprised",
    "surprised_strong": "face_unexpected and surprise",
    # 害羞
    "shy": "face_shy with a little surprised and happy",
    "shy_happy": "face_shy with a lot of happy",
    "blushing": "face_shy with a little surprised and happy",
    # 思考
    "curious": "face_a little confusion and cute",
    "thinking": "face_contemplation",
    "confused": "face_a little confusion and cute",
    # 担忧
    "concerned": "face_worry",
    "concerned_fear": "face_worry with a fear",
    "worry": "face_worry",
    "worried": "face_worry",
    # 兴奋
    "excited": "face_excited and cute",
    # 悲伤
    "sad": "face_a little sad",
    "a little sad": "face_a little sad",
    "unhappy": "face_a little sad",
    "sad_hopeless": "face_sad with a little hopeless",
    "sad_force_smile": "face_sad but force a smile",
    "depressed": "face_depression with a little hopeless",
    # 恐惧
    "fear": "face_fear",
    "scared": "face_fear",
    "afraid": "face_fear",
    "fear_firm": "face_fear but firm",
    # 生气
    "angry": "face_frightened with a little angry",
    # 严肃
    "serious": "face_serious",
    "firm": "face_firm and serious",
    # 疲惫
    "tired": "face_depression with a little hopeless",
    # ── 第190轮补：`event_speech.ACT_EMOTION_RULES` 产出的**通用情绪键** ──
    #   ★ 为什么必须补：那套规则吐的是 `smile` / `laugh` / `cry` 这些短键，而本表
    #     原来是 `happy` / `sad_force_smile` 这类长键。缺映射时 `_resolve_face_name`
    #     会兜底拼成 `face_smile` / `face_cry` 这种**不存在的名字**
    #     ⇒ set_face 查出缺失、回退 `face_normal` ⇒ **括号里的笑等于被吃掉**
    #     （NPC 那条链接得再好，Ralsei 自己这条也是白接）。
    #   ★ 每条都指向**已存在的**素材名，不新建文件。
    #   ★ 其余 11 个通用键（neutral/happy/sad/angry/surprised/shy/worried/
    #     thinking/confused/serious/tired）本表早有，不重复登记。
    "smile": "face_normal_smile_little",
    "laugh": "face_happy_very",
    "cry": "face_sad with a little hopeless",
    "love": "face_shy with touched and happy",
    "smug": "face_happy and playful",
    "hurt": "face_a little sad",
}


def _resolve_face_name(face_type):
    """把各种输入（带 .png、完整路径、表情关键字）统一解析成素材名。"""
    if not face_type:
        return "face_normal"
    # 如果是文件名（含 .png），去掉后缀直接用
    if isinstance(face_type, str) and face_type.endswith(".png"):
        return os.path.splitext(os.path.basename(face_type))[0]
    # 已经带 face_ 前缀，直接用
    if isinstance(face_type, str) and face_type.startswith("face_"):
        return face_type
    # 查表
    if face_type in _FACE_MAP:
        return _FACE_MAP[face_type]
    # 兜底：emotion_system 返回的不带 face_ 前缀的素材名，补上前缀
    return "face_" + face_type


# ---------------------------------------------------------------------------
# 「情绪键 → 该角色实际拥有的表情名」（第190轮新增）
#
# 为什么需要这一层：上面 `_FACE_MAP` 是 **Ralsei 专用**的（键是 `happy_very`、
# `a little sad` 这种长名字，值是 `face_xxx` 文件）。而第190轮落的 NPC 素材
# 用的是**原作的情绪名**（`normal` / `smile` / `angry` / `blush` / `pensive` …，
# 68 个，各家还不完全一样：ceroba 28 个、ed 只有 4 个）。
#
# ⇒ 这里定义"一个通用情绪键可以尝试哪些原作名"，**按优先级逐个试**，
#   最后一定以 `normal` 收尾。
#
# ★★★ 用户 2026-11-15：`难匹配也得匹配，后期微调就好`
#   ⇒ 这个列表**绝不允许出现"全部试完还是没图"就放弃的情况** —— 末尾的 `normal`
#     就是那条保底。哪怕情绪完全没对上，也至少换成这个角色的正常脸，
#     而不是继续挂着上一个人的头像。
# ---------------------------------------------------------------------------
_EMO_ALIASES = {
    'neutral':   ['normal', 'neutral', 'default', 'plain', 'nohat_normal'],
    'smile':     ['smile', 'happy', 'grin', 'nohat_smile', 'content', 'normal'],
    'happy':     ['happy', 'smile', 'grin', 'nohat_happy', 'content', 'normal'],
    'laugh':     ['happy', 'grin', 'smile', 'smug', 'normal'],
    'sad':       ['sad', 'big_sad', 'downer', 'sorrowful', 'disappointed',
                  'mourning', 'normal'],
    'cry':       ['crying', 'wailing', 'big_sad', 'sad', 'normal'],
    'angry':     ['angry', 'mad', 'furious', 'irked', 'angry_alt', 'stern', 'normal'],
    'surprised': ['surprised', 'oh', 'wat', 'wut', 'disbelief', 'normal'],
    'shy':       ['blush', 'embarassed', 'embarassed_smile', 'flustered',
                  'nervous', 'normal'],
    'worried':   ['nervous', 'sweat', 'pensive', 'concerned', 'worry', 'normal'],
    'thinking':  ['pensive', 'mutter', 'muttering', 'confounded',
                  'closed_eyes', 'normal'],
    'confused':  ['confused', 'confounded', 'wat', 'wut', 'normal'],
    'serious':   ['serious', 'stern', 'down_talk', 'plain', 'normal'],
    'tired':     ['downer', 'sad', 'plain', 'normal'],
    'excited':   ['happy', 'grin', 'smile', 'normal'],
    'love':      ['love', 'happy', 'smile', 'normal'],
    'smug':      ['smug', 'smirk', 'eye_smirk', 'snarky', 'normal'],
    'hurt':      ['hurt', 'damaged', 'sad', 'normal'],
}

#: 角色"那张正常脸"可能叫什么。★ 不能只写 `normal` —— 实测原作各家不一样：
#:   `hy_chujin_ketsukane` 只有 `neutral`（8 个情绪里没有 normal/default）；
#:   `hy_ceroba_ketsukane` 有 `neutral` 和 `default`；
#:   `hy_ace` / `hy_ed` 是 `normal`。
#: ⇒ 按这个顺序试，全不中再走 `sprite_loader.any_face_for()`（拿该角色任意一张）。
_CHAR_FACE_BASE_NAMES = ('normal', 'neutral', 'default', 'plain')


def _char_face_candidates(face_type):
    """情绪键 → 该角色可能有的表情名列表（按优先级，**末尾一定有底图名**）。"""
    key = (face_type or '').strip()
    cands = []
    if key:
        # ★ 原键先试：黄魂的情绪名本身就是英文原样（`smirk` / `unamused`），
        #   只要传进来的是这类名字，直接命中，不必过别名表。
        cands.append(key)
    for nm in _EMO_ALIASES.get(key, []):
        if nm not in cands:
            cands.append(nm)
    for nm in _CHAR_FACE_BASE_NAMES:
        if nm not in cands:
            cands.append(nm)
    return cands


# ★★ 第75轮·思考占位总开关（模块级，**刻意不放在类上**）。
#
# 用户裁定：「别回复的时候用那个思考的表情，就加载出来了再回复就好，
#           我不缺那一点耐心」。`False` = 等待期不写"……"、不切 thinking 脸。
#
# ⚠️ 为什么是**模块级常量**而不是类属性：
#   本模块有一批离屏夹具用 `types.SimpleNamespace` 假对象**直接调**
#   `stream_delta` / `_stream_reset`（典型 = `s8_stream` 套件的 D14）。
#   那种假对象既没有类属性、也没有实例方法 —— 只要代码里出现
#   `self.<任何东西>` 就是 AttributeError（实测两轮：先撞类属性、再撞实例方法）。
#   模块级常量对"真对象 / 假对象"一视同仁 ⇒ 夹具永远不必跟进这个开关。
AI_THINKING_PLACEHOLDER_ENABLED = False


class DialogueUI(QWidget):
    # 本地 AI 思考占位文本（Ralsei 式的省略号 + 思考表情，不暴露"在调模型"，
    # 让等待回复显得像普通的停顿组织语言；识别它以避免被当作正式回复写进历史）
    AI_THINKING_PLACEHOLDER = "……"

    # ★★ 第75轮·用户裁定：「别回复的时候用那个思考的表情，就加载出来了再回复就好，
    #    我不缺那一点耐心」。
    #    关掉后：等待期**不写占位文字、不切 thinking 表情** —— 对话框保持用户
    #    上一条消息的样子，直到真正出字才变。
    #    ⚠️「正在等回复」这件事**不能**只靠占位串来判断（关掉后它就是空串）——
    #      改由显式状态位 `_ai_pending` 承担，见 `_ai_thinking_on/off`。
    #    ⚠️ 真源是**模块级** `AI_THINKING_PLACEHOLDER_ENABLED`（见上，含原因）；
    #      下面这份只是同值镜像，**不许**被代码读（回归锁 check75c B1d 会守）。
    AI_THINKING_PLACEHOLDER_ENABLED = False

    # 自动隐藏：每次对话活动后等这么久没有任何新动静，就把对话框淡出收起。
    # 用户要求（第九轮）："对话框在 20s 内不输入会自动消失哦，但一旦鼠标点
    # 在输入栏上那就不能消失"。所以 20 秒是"无输入"的窗口，而"输入栏被点住/
    # 光标停在输入栏上/模型正在思考"都属于**有动静**，一律不隐藏。
    AUTO_HIDE_MS = 20000
    # 输入栏被鼠标压住时的复查间隔（压着就一直延后，松开后重新计时）
    AUTO_HIDE_RECHECK_MS = 1000

    # 什么算"正在聊天"：最近一次对话活动（用户输入/模型回复）在这个窗口内。
    # 10 分钟自主开口闸门用它来避免"聊到一半突然插一句自己的话题"。
    ACTIVE_CONVERSATION_SECONDS = 150.0

    # ------------------------------------------------------------------
    # 原作对话框几何（第 44 轮，反编译实证，细则见 modules/dr_textbox.py）
    #   BOX_INSET = 34px —— 原作里文字相对框左上角的内缩（32 边框 + 2）
    #   BASE_WIDTH/MIN_BOX_HEIGHT —— 为容纳 32px 边框带而放大的基准尺寸
    # ------------------------------------------------------------------
    BOX_INSET = _drbox.CONTENT_INSET
    BASE_WIDTH = 620
    MIN_BOX_HEIGHT = 220

    # ------------------------------------------------------------------
    # ★★ 第52轮 · 单轮显示 + 常驻输入栏
    #
    # 用户口径逐字：
    #   「别整这种对话框，就一轮一轮的而不是一次性全放出来，，你现在对话框就像是
    #     原作把一章节的全部对话都放了进来，而事实上原作一次只放一轮对话，
    #     所以你要贴合原作哦，还有，预留出来输入框」
    #
    # 原作 `scr_darkbox()` 的行为是**一次只显示当前这一轮** —— 你说的那句 + 他回
    # 的那句；你再次开口时框体先清空再打新的，不会把整段历史堆在框里往下滚。
    #
    # ⚠️ 只改**显示层**：`_ai_history`（喂给 7B 的上下文缓冲）依旧保留最近 N 轮，
    #    所以"屏幕上只看得见一轮"**不等于**"它忘了前面聊过什么"。
    # ------------------------------------------------------------------
    SINGLE_TURN_MODE = True
    # 「同一拍」的间隔阈值：小于它算"同一轮里的下一句"（**不丢**），
    # 大于它算"新一轮"（旧的整块让位）。
    # 取 1.5s 的依据：同拍的连续几句是同一个同步代码块里发出的（间隔 ~0ms），
    # 而两次独立开口之间至少隔着一次模型往返（实测首字 0.55~1.9s）
    # 或 `EVENT_SPEAK_MIN_INTERVAL = 2.0s` 的频率闸 —— 两边量级差得很开，不会误判。
    TURN_GAP_SECONDS = 1.5
    # ------------------------------------------------------------------
    # ★★★ 第192轮：翻页队列（一框一条 / 旁白单独一页）
    #
    # 用户口径（第190轮续二定的）：`原作不就是一句话一个框吗，按原作`
    #   + 括号换不出表情的 `有些没有表情的那就用旁白`（⇒ 旁白**单独一页**）。
    #
    # 模型（刻意做成"只改画哪一页，不改存了什么"）：
    #   `_history_html` 依旧是**全部页拼接**（老锁 check52a / e2e_narr190 读的就是它，
    #   一个字节的语义都不变），另外维护 `_pages` 列表 + `_page_idx` 游标，
    #   渲染时**只画 `_pages[_page_idx]` 这一页**。
    #
    # ★★ 绝不跳页：新页到达时 `_page_idx` **不动**，只重新起停留计时。
    #   否则"同一拍三连"（一句旁白 + 两句台词）会直接跳到第三句、中间那句没人看见。
    # ★ 停留阈值 2.0s：与 `EVENT_SPEAK_MIN_INTERVAL` 同量级（一次呼吸），
    #   再短来不及读一个中文短句，再长像卡住。
    # ★ 不用 `Z` 键：那是原作推进键，但本项目里它与 R5 附身抢同一个键。
    PAGE_DWELL_MS = 2000
    # 输入栏常驻（不再"单击才展开"，用户根本不知道能打字）+ 一句占位提示
    ALWAYS_SHOW_INPUT_BAR = True
    # ★ 第90轮修复：单行 367px > 输入框可用 322px（FZXS12@11 实测），原文案被
    # 右侧硬截断（"…（Enter 发送 /"）且尾部挤到第二行后被 48px 高裁剪。
    # 改为两行：行1=75px、行2=292px，均 ≤ 322px；垂直余量 4px/4px 不裁剪。
    INPUT_PLACEHOLDER = "说点什么…\n（Enter 发送 / Shift+Enter 换行）"

    # ------------------------------------------------------------------
    # 第十八轮 · 关键词指令的命中规则分两类
    #
    # 旧实现一律 `kw in raw` 纯子串匹配，于是：
    #   "我快哭了"          → 被「哭」截胡 → "呜... 为什么要让我哭嘛..."
    #   "我做的游戏上线了"  → 被「游戏」截胡 → "我最喜欢玩游戏了！想玩什么呢？"
    #   "我状态不太好"      → 被「状态」截胡 → 播报情绪/精力/饥饿
    # 用户感受就是"很死板"。诊断见 Ralsei对话人味诊断与训练方案_2026-09-18.md §E6。
    #
    # 拆法：
    #   · **_HARD_CMDS**（下表所列）：真正驱动状态机/动作的指令，保持子串命中 ——
    #     用户说"你去睡觉吧"也得能退出去睡觉。这些**不能**交给 AI，否则动作不会发生。
    #   · 其余（天气/状态/精力/游戏/跳舞/唱歌/哭/喝茶…）：只是"说一句罐头话"，
    #     收紧为**指令式命中**（见 _is_command_phrase），否则放行给 AI 自由回答。
    #     放行后 AI 依然答得上 —— `_build_ai_context()` 已经把时段/天气/心情/
    #     精力/饥饿都注进 system 了。
    _HARD_CMDS = frozenset({
        "你去睡觉吧", "睡觉", "休眠", "暂停", "醒醒", "醒来",
        "喂食", "喂我", "吃东西",
        "石头剪刀布", "猜数字", "猜一个数", "躲猫猫", "捉迷藏",
    })

    # 软指令允许"多出来的字"数量：去掉关键词后剩下的字（忽略空白与标点）
    # 不超过这个数，才算"这是一句指令"而不是"聊天里顺带提到了这个词"。
    #   天气 → "" ✓            查看天气 → "查看" ✓
    #   今天天气真好 → "今天真好" ✗（放行给 AI）
    #   我快哭了（vs「哭」）→ "我快了" ✗（放行给 AI）
    CMD_EXTRA_ALLOWANCE = 2

    @classmethod
    def _is_command_phrase(cls, raw, kw, max_extra=None):
        """软闲聊关键词的收紧命中：只有"指令式"提及才算命中。"""
        if kw not in raw:
            return False
        try:
            import re
            if max_extra is None:
                max_extra = cls.CMD_EXTRA_ALLOWANCE
            rest = raw.replace(kw, "", 1)
            rest = re.sub(r'[\s，。！？!?,\.~、；;：:\-—…（）()]+', '', rest)
            return len(rest) <= max_extra
        except Exception as e:  # 防御性：判不出来就按"不命中"处理，放行给 AI
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
            return False

    # ------------------------------------------------------------------ init
    def __init__(self, parent):
        super().__init__(parent)
        self.parent = parent
        self._build_ui()
        self._init_state()
        self.set_face("normal")

    def _build_ui(self):
        # 无边框 + 置顶 + 工具窗口（不占任务栏）
        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowOpacity(0.0)  # 初始完全透明，显示时淡入
        self.resize(self.BASE_WIDTH, self.MIN_BOX_HEIGHT)

        # —— 主容器：原作 Deltarune 对话框（自绘，见 modules/dr_textbox.py）——
        # 不再用样式表画框：纯黑内芯 / 32px 白边框 / 8 帧动画角 全部由
        # DrTextboxFrame.paintEvent 绘制，逐行对应反编译的 scr_darkbox()。
        self._frame = _drbox.DrTextboxFrame(self)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._frame)

        # 拖动支持：主容器 frame 占满整个窗口，鼠标基本都落在它上面。
        # 安装事件过滤器，把 frame 上的鼠标事件转发给对话框的拖动逻辑，
        # 否则点击 frame 区域时事件只落在子控件上，对话框"移不动"。
        self._frame.installEventFilter(self)

        # —— 闪烁光标 ▼：独立覆盖层，不参与正文文档布局 ——
        # 原先 "▼" 是拼进正文 HTML 的一个内联字符：它占的宽度会参与换行计算，
        # 于是每 530ms 一次闪烁都可能让最后一行多/少占一行，文档高度来回跳，
        # 再由 _recalc_size_to_content 同步 setFixedHeight + resize → 整框高度抖动，
        # 正文看起来"一上一下地抖"。改成独立 QLabel 后，闪烁只切换它的可见性，
        # 完全不触碰正文文档，抖动从根上消失（也顺带让滚动条不再被闪烁重置）。
        self._cursor_label = QLabel("▼", self._frame)
        self._cursor_label.setFont(_ralsei_font(11))
        self._cursor_label.setStyleSheet(
            "QLabel { color: #ffffff; background: transparent; }")
        self._cursor_label.setAlignment(Qt.AlignCenter)
        self._cursor_label.setFixedSize(14, 14)
        self._cursor_label.hide()

        inner = QHBoxLayout(self._frame)
        # 内容整体内缩 BOX_INSET(34px)：避开原作那圈 32px 边框带
        inner.setContentsMargins(self.BOX_INSET, self.BOX_INSET,
                                 self.BOX_INSET, self.BOX_INSET)
        inner.setSpacing(14)

        # —— 左侧：头像（原作的"表情框"：方角 2px 白边，**黑底**）——
        #
        # ★★★ 第190轮：底色 `transparent` → **纯黑 `#000000`**。
        #   用户裁定 `一句话，尽量按贴近原作即可` ⇒ 取最贴近原作的一种：
        #   UT/DR 的对话框表情框就是**黑底 + 白边 + 方角**，肖像画在黑底上。
        #
        #   这不是审美偏好，是**功能必需**：第190轮实测 `assets/faces/` 的黄魂
        #   肖像**原作本身就有三套底色**（164 帧里）——
        #     · 黑底 + 白线 79 帧（axis/ceroba/chujin）—— 在白气泡里是一块黑牌
        #     · 透明底 + 黑剪影 21 帧（ace/mooch）
        #     · **纯白线 + 透明底 64 帧（ed/moray/starlo，前景 100% 白、零暗像素）**
        #   最后那 64 帧贴在浅色底上**完全看不见**（`bubble_ctx.png` 实拍确证）。
        #   ⇒ 统一黑底：79 帧的黑矩形"融进"底板看不出边界，64 帧的白线清晰可读，
        #     21 帧的剪影也正常。素材一个像素没动，全部靠这一行 CSS 解决。
        self.face_label = QLabel(self)
        self.face_label.setFixedSize(84, 84)
        self.face_label.setAlignment(Qt.AlignCenter)
        self.face_label.setStyleSheet("""
            QLabel {
                background-color: #000000;
                border: 2px solid #ffffff;
            }
        """)
        inner.addWidget(self.face_label, 0, Qt.AlignTop)

        # —— 右侧：名称 + 对话正文 + 输入框 ——
        right_col = QVBoxLayout()
        right_col.setSpacing(4)

        self.name_label = QLabel("RALSEI", self)
        self.name_label.setFont(_ralsei_font(12, bold=True))
        self.name_label.setStyleSheet("color: #ffffff; letter-spacing: 2px; "
                                      "background: transparent;")
        right_col.addWidget(self.name_label)

        self.dialogue_content = QTextEdit(self)
        self.dialogue_content.setReadOnly(True)
        self.dialogue_content.setFrameShape(QFrame.NoFrame)
        self.dialogue_content.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # 内容过高才开滚动条；大多数情况完全展开（随消息增长而变大）
        self.dialogue_content.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.dialogue_content.setSizePolicy(
            QSizePolicy.Expanding, QSizePolicy.Minimum)
        # Ralsei 说话字体：项目根像素字体 `普通字体.ttf`（FZXS12，含中文）
        self.dialogue_content.setFont(_ralsei_font(13))
        self.dialogue_content.setStyleSheet("""
            QTextEdit {
                background-color: transparent;
                border: none;
                color: #ffffff;
                padding: 2px 0 6px 0;
            }
        """)
        # 等价原作的 draw_text_shadow()：白字 + 右下 1px 纯黑投影
        try:
            _shadow = QGraphicsDropShadowEffect(self.dialogue_content)
            _shadow.setBlurRadius(0)
            _shadow.setOffset(1, 1)
            _shadow.setColor(QColor(0, 0, 0))
            self.dialogue_content.setGraphicsEffect(_shadow)
        except Exception as e:  # 防御性：投影失败不影响正文
            _log.debug("dialogue_ui 文字投影未启用: %s", e)
        # 初始最小高度（约 3 行），之后随内容动态变化
        self.dialogue_content.setMinimumHeight(72)
        # 保存初始固定宽度，供 recalc 使用
        self._base_width = self.BASE_WIDTH
        self._min_dialogue_h = 72
        self._max_dialogue_h = 380  # 上限防止占满全屏
        # ★★★ 第108轮：UI 缩放 —— 记住**基准值**，缩放后由 `apply_ui_scale` 重算。
        #   基准必须在此处（构建完）快照一次：否则第二次缩放会把"已放大的值"
        #   当成基准再乘一遍（幂等性就此丢掉，改档位会越改越大）。
        self._ui_scale = 1.0
        self._ui_base = {
            'inset': int(self.BOX_INSET),
            'base_width': int(self.BASE_WIDTH),
            'min_box_height': int(self.MIN_BOX_HEIGHT),
            'font_cursor': 11, 'font_name': 12, 'font_body': 13,
            'font_input': 11, 'font_send': 9,
            'cursor_size': 14, 'face_size': 84, 'face_pix': 78,
            'input_h': 48, 'send_w': 72, 'send_h': 48,
            'min_dialogue_h': 72, 'max_dialogue_h': 380,
            'name_label_h': 18, 'right_spacing': 4,
            'html_user_pt': 10, 'html_npc_pt': 10,
        }
        right_col.addWidget(self.dialogue_content, 1)

        # —— 输入区域（默认折叠，用户交互时展开）——
        self._input_bar = QFrame(self)
        self._input_bar.setStyleSheet("""
            QFrame {
                background-color: transparent;
                border: 2px solid #ffffff;
            }
        """)
        input_layout = QHBoxLayout(self._input_bar)
        input_layout.setContentsMargins(8, 6, 8, 6)
        input_layout.setSpacing(8)

        self.input_field = QTextEdit(self)
        self.input_field.setFixedHeight(48)
        self.input_field.setFrameShape(QFrame.NoFrame)
        self.input_field.setFont(_ralsei_font(11))
        self.input_field.setStyleSheet("""
            QTextEdit {
                background-color: transparent;
                color: #ffffff;
                border: none;
                padding: 6px 8px;
            }
        """)
        input_layout.addWidget(self.input_field, 1)

        self.send_button = QPushButton("SEND", self)
        self.send_button.setFixedSize(72, 48)
        self.send_button.setFont(_ralsei_font(9, bold=True))
        self.send_button.setStyleSheet("""
            QPushButton {
                background-color: #ffffff;
                color: #000000;
                border: none;
            }
            QPushButton:hover { background-color: #cccccc; }
            QPushButton:pressed { background-color: #aaaaaa; }
        """)
        self.send_button.clicked.connect(self.send_message)
        input_layout.addWidget(self.send_button, 0)

        right_col.addWidget(self._input_bar)
        if self.ALWAYS_SHOW_INPUT_BAR:
            # ★ 第52轮（用户口径「预留出来输入框」）：输入栏常驻。
            # 旧行为是默认折叠、必须**单击对话框**才展开 —— 用户根本不知道能打字。
            try:
                self.input_field.setPlaceholderText(self.INPUT_PLACEHOLDER)
            except Exception as e:  # 占位提示失败不影响可用性
                _log.debug("dialogue_ui 输入框占位提示未启用: %s", e)
            self._input_bar.show()
        else:
            self._input_bar.hide()
        self._recalc_size_to_content()  # 默认折叠（常驻模式下即含输入栏的完整高度）

        inner.addLayout(right_col, 1)

    def _init_state(self):
        # 历史消息HTML缓冲：所有已经显示完的消息（用户输入+已打完的Ralsei回复）
        # 格式：每条是一段HTML（<span style=...>），拼接后用 setHtml 整体渲染
        self._history_html = ""
        # ★★★ 第192轮：翻页队列（详见 `PAGE_DWELL_MS` 上方）
        # `_pages` 与 `_history_html` **永远同步**：前者是逐页列表（决定"画哪一页"），
        # 后者是它们的拼接（老锁读的就是它，语义不变）。
        self._pages = []
        self._page_idx = 0
        #: 前台那一句在 `_pages` 里的下标（`-1` = 前台没占页，走叠加老路径）
        self._typing_page = -1
        #: `_pages` 里**已经同步进 `_history_html`** 的页数。
        #  ★ 为什么需要它：打字中的那一句虽然占了一页（要能被单独翻到），但
        #    **不能提前进历史** —— "历史 = 已完成的消息"是第52轮的不变式
        #    （`dialog_turn52` H4b 明确断言跨轮让位后 hist == ''）。
        self._hist_synced = 0
        self._page_timer = QTimer(self)
        self._page_timer.setSingleShot(True)
        self._page_timer.timeout.connect(self._page_dwell_fire)
        # 打字机
        self.typing_timer = QTimer(self)
        self.typing_timer.timeout.connect(self._type_next_char)
        self.typing_text = ""
        self.typing_index = 0
        self.is_typing = False
        # 流式输出（S8）：为 True 表示"这条消息还在路上，当前打完的只是已收到的部分"。
        # 打字机打到队列末尾时，靠它区分"整句打完了"与"打完的只是暂时收到的一段"。
        self._streaming = False
        self._stream_raw = ""        # 流式收到的原始文本（未清洗），供前缀比对

        # 本地 AI 对话状态：显式初始化（此前仅靠 getattr 默认值兜底，字段语义不清晰）
        self._ai_inflight = False   # 上一个本地 AI 请求是否仍在等待回复
        # ★★ 第75轮：「正在等 AI 回复」的**显式**状态位。
        #    为什么需要它：关掉思考占位后 `typing_text` 不会再变「……」，
        #    于是"前台有没有东西"不再能区分"占位 vs 真回复"。
        #    凡是要判「现在是不是空等」的地方（最典型 = main.py 的
        #    `_event_ai_ready`：等回复时别插事件台词），一律用这个位。
        self._ai_pending = False
        self._ai_seq = 0            # 请求序号：新消息递增，作废迟到的旧回复
        # 最近几轮对话历史（供本地 AI 做上下文），只保留真正的对话轮次
        self._ai_history = []
        self._ai_history_max = 8

        # 对话注意力 / 话题锚（第九轮）：让模型知道"我们现在在聊什么"，
        # 避免聊着一个话题突然切换。见 conversation_focus.py。
        self.focus = ConversationFocus() if ConversationFocus is not None else None
        # 最近一次对话活动时间（用户输入 / Ralsei 回复）——"是否正在聊天"的判据，
        # 同时给自主开口闸门用（别打断进行中的聊天）。
        self._last_activity = 0.0

        # Deltarune 闪烁光标
        self._cursor_visible = True
        self._cursor_timer = QTimer(self)
        self._cursor_timer.timeout.connect(self._blink_cursor)
        self._cursor_timer.start(530)

        # 滚动条：用户正在拖动时，自动跟随（滚到底）不与用户抢位置
        self._scrollbar_dragging = False
        self._last_scroll_max = -1
        try:
            _sb = self.dialogue_content.verticalScrollBar()
            _sb.sliderPressed.connect(
                lambda: setattr(self, '_scrollbar_dragging', True))
            _sb.sliderReleased.connect(
                lambda: setattr(self, '_scrollbar_dragging', False))
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("dialogue_ui 滚动条信号连接失败: %s", e)

        # 自动隐藏：20 秒无输入后淡出；输入/聚焦/鼠标压住输入栏时由 _try_auto_hide 暂缓
        self._auto_hide_timer = QTimer(self)
        self._auto_hide_timer.setSingleShot(True)
        self._auto_hide_timer.timeout.connect(self._try_auto_hide)
        # 输入框每敲一个字都重新开始 20 秒倒计时（避免"打着字突然消失"）
        try:
            self.input_field.textChanged.connect(self._schedule_auto_hide)
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("dialogue_ui 输入框信号连接失败: %s", e)

        # 淡入淡出动画引用（防止被 GC）
        self._fade_anim = None

        # 拖动 & 最小化：用户拖过后对话框保持用户放置位置，不再被 follow_timer 拉回
        self.drag_position = QPoint()
        self._is_dragging = False
        self._user_moved = False

        # 位置跟随定时器：对话框可见时持续贴在 ralsei 上方
        self._follow_timer = QTimer(self)
        self._follow_timer.timeout.connect(self._position_above_ralsei)
        self._follow_timer.start(100)  # 10 帧/秒更新位置

        # 回车发送：统一拦截入口（单一判定函数）
        self.input_field.installEventFilter(self)
        # 全局 X 键跳过对话：装在 QApplication 上，eventFilter 统一判定
        try:
            app = QApplication.instance()
            if app is not None and not getattr(self, '_app_filter_installed', False):
                app.installEventFilter(self)
                self._app_filter_installed = True
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)

    # ------------------------------------------------------------------ face
    # ---------------------------------------------------------------- UI 缩放
    def apply_ui_scale(self, scale):
        """★★★ 第108轮：按宿主给的倍率**整体**缩放对话框（含框体/字号/头像）。

        用户口径逐字：「**UI，也就是我所说的游戏中的对话框之类的也要放大**」。
        倍率真源在宿主 —— `RalseiPet.ui_scale()`（由 `pet_scale` 派生的平方根）。
        本方法**只消费**，不自己再算一遍（"两处各写一份真源"是本项目最贵的坑）。

        ★ 为什么每处都从 `self._ui_base` 基准重算，而不是在现值上乘
        ----------------------------------------------------------
        后者**不幂等**：1.0 → 1.5 → 1.0 会留下 1.5 的残留（现值已改过），
        改档位就会越改越大。基准快照 + 每次重算 ⇒ `f(f(x)) == f(x)`。

        ★ 关于"原作到底缩不缩放"（**不许假装**）
        ------------------------------------
        第44轮反编译取证（`_evidence/gml/`）：原作的对话框尺寸全是**固定像素常量**
        写在 view 坐标里（`scr_dbox` 的 `xxx+38 / +602 / +154`、`scr_texttype` 的
        `charline=33 / hspace=8 / vspace=18`、字体 `fnt_main` em=12）——
        **原作自己的 UI 并不缩放**。
        ⇒ "UI 随场景放大"是**我们的产品口径**（因为我们的场景是等比放大的，
           UI 不跟着放大会显得像贴在屏幕上的一张纸），**不是**原作行为。
           本条如实记录，供将来对账。

        :param scale: 目标倍率。非法（`None` / 非数 / `NaN` / `<= 0`）⇒ **原样不动**
                      （不猜、不退化成别的数）。可调区间由宿主钳位，这里只防脏值。
        :return: 实际生效的倍率（被忽略时返回上一次的值）。
        """
        try:
            s = float(scale)
        except (TypeError, ValueError):
            return self._ui_scale
        # NaN 自己 != 自己；负值与 0 会让尺寸退化成 0（看不见）
        if s != s or s <= 0.0:
            return self._ui_scale
        base = getattr(self, '_ui_base', None)
        if not isinstance(base, dict):
            return self._ui_scale       # 未完成构建（或老对象）⇒ 不动

        def _i(key, lo=1):
            """基准值 × 倍率，取整并保底 `lo`（防 0 尺寸）。"""
            try:
                v = int(round(float(base[key]) * s))
            except Exception:
                return lo
            return v if v >= lo else lo

        try:
            # —— 框体几何（内缩 = 原作 32px 边框带，必须跟着放大）——
            self.BOX_INSET = _i('inset')
            self._base_width = _i('base_width', 64)
            self._min_dialogue_h = _i('min_dialogue_h', 8)
            self._max_dialogue_h = _i('max_dialogue_h', 16)

            # —— 字号（像素字体的 point_size 直接乘）——
            self._cursor_label.setFont(_ralsei_font(_i('font_cursor'), bold=False))
            self.name_label.setFont(_ralsei_font(_i('font_name'), bold=True))
            self.dialogue_content.setFont(_ralsei_font(_i('font_body'), bold=False))
            self.input_field.setFont(_ralsei_font(_i('font_input'), bold=False))
            self.send_button.setFont(_ralsei_font(_i('font_send'), bold=True))

            # —— 固定尺寸控件 ——
            cs = _i('cursor_size', 4)
            self._cursor_label.setFixedSize(cs, cs)
            fs = _i('face_size', 8)
            self.face_label.setFixedSize(fs, fs)
            self.input_field.setFixedHeight(_i('input_h', 8))
            self.send_button.setFixedSize(_i('send_w', 8), _i('send_h', 8))

            # —— 框体素材的缩放（黑底/边框/角块都按倍率绘制）——
            try:
                self._frame.set_content_scale(s)
            except Exception as e:      # 防御性：框体缩放失败不该拖垮字号
                _log.debug("dialogue_ui 框体缩放未生效: %s", e)

            # —— 布局内缩也要同步（否则放大后文字会压到边框带上）——
            try:
                _inner = self._frame.layout()
                if _inner is not None:
                    m = self.BOX_INSET
                    _inner.setContentsMargins(m, m, m, m)
            except Exception as e:
                _log.debug("dialogue_ui 内缩同步失败: %s", e)

            # —— 头像位图同步（否则 84 的框里贴 1.5 倍的小头像）——
            try:
                # ★ 190 轮：连"这是谁的脸"一起带回去，否则缩放一下 NPC 的头像
                #   就变回 Ralsei 了（`_last_face_cid` 由 set_face 记住）。
                self.set_face(getattr(self, '_last_face', 'normal'),
                              getattr(self, '_last_face_cid', None))
            except Exception as e:
                _log.debug("dialogue_ui 头像重贴失败: %s", e)

            self._ui_scale = s
            # 尺寸变了 ⇒ 立刻按新几何重排（并把 ▼ 贴回右下角）
            try:
                self._recalc_size_to_content()
                self._position_cursor_overlay()
            except Exception as e:
                _log.debug("dialogue_ui 缩放后重排失败: %s", e)
        except Exception as e:          # 修复：原先静默吞噬
            _log.debug("dialogue_ui UI 缩放异常（已忽略）: %s", e)
        return self._ui_scale

    #: 表情键 → 外部动画组名（第190轮续二）。
    #: ★ 用户原话：`角色做出表情的时候原作有些时候也会配合一些外部动画来加强表示`
    #: ★ 只列**确定存在**的组（`assets/animations.json` 里逐个核过），
    #:   缺了的话 `play_animation_once` 会静默 `note_animation_miss` —— 不能靠猜。
    #: ★ 只给 4 个"强情绪"配：`有些时候` 是被要求的，每个表情都抖反而吵。
    #: ★★★ 第196轮补两条（都是为了"Ralsei 与 NPC 同级"）：
    #:   ① `laugh` —— **这条以前是死键**：`EXPRESSION_ANIM` 里写的是 `happy`，
    #:      但 `event_speech.ACT_EMOTION_RULES` **从不产出 `happy`**（大笑/狂笑/
    #:      笑出声/哈哈哈 全部产出 `laugh`）⇒ Ralsei 的笑动画几乎从未触发过。
    #:      `happy` 继续留着，兼容 `emotion_system` 与老调用方。
    #:   ② `angry` → `fall_mad` —— 用户第196轮裁定 A 案（五类对齐）。
    #:      原话：`表情动画也不能关啊，给每个npc都复制一套模版过去然后针对性的替换内容`。
    #:      ⚠️ Ralsei 盘上**没有"站着生气"的循环**，只有 `spr_cutscene_24e_ralsei_splat_mad`
    #:      单帧（原作就是这么画的），所以这里给的是那一帧，不自己编。
    EXPRESSION_ANIM = {
        'laugh': 'laugh',
        'happy': 'laugh',
        'surprised': 'surprised',
        'cry': 'cry',
        'sad': 'sad',
        'angry': 'fall_mad',
    }
    #: 同一个表情的动画冷却（秒）：连聊三句不该抖三次。
    EXPRESSION_ANIM_COOLDOWN = 2.5

    def set_face(self, face_type, char_id=None):
        """贴头像（外层壳）：真正贴图在 `_set_face_apply`，这里补"表情配动画"。

        ★★★ 第190轮续二（用户：`角色做出表情的时候原作有些时候也会配合一些
          外部动画来加强表示`）：表情不能只换脸，还要偶尔配一个身体动画。
          ★ 必须是**外层壳**而不是塞进 `_set_face_apply` 里 —— 那个函数有两条
            `return`（角色素材 / Ralsei 老路径），逐个加调用迟早漏一条。
        ★ 失败绝不影响贴图：动画是锦上添花，`_maybe_expression_anim` 自己吞异常。
        """
        self._set_face_apply(face_type, char_id)
        self._maybe_expression_anim(face_type, char_id)

    def _maybe_expression_anim(self, face_type, char_id=None):
        """把"这个表情"交给宿主去演一段动画。拿不到能力就安静跳过。"""
        fn = getattr(self.parent, 'play_expression_anim', None)
        if not callable(fn):
            return False
        try:
            return bool(fn(face_type, char_id))
        except Exception as e:  # noqa: BLE001
            _log.debug("dialogue_ui 表情动画失败（不影响贴图）: %s", e)
            return False

    def _set_face_apply(self, face_type, char_id=None):
        """贴头像。给了 `char_id` 就用**那个角色自己的**素材。

        ★★★ 第190轮（用户：`一视同仁，不再是主体为 ralsei 的项目了`）：
        以前这个位只贴 Ralsei 的 `face_*.png`，NPC 说话时**故意不换**
        （`add_dialogue` 里那条旧注释的原话是"表情位是 Ralsei 的显示位"）。
        现在改成"谁说话贴谁的脸"，旧口径作废。

        ★ 三级兜底（用户：`难匹配也得匹配`）：
          ① 该角色在别名表里命中某个具体表情
          ② 该角色自己的 `normal`
          ③ 都拿不到（该角色根本没有素材目录）→ 回落到 Ralsei 的老路径，
             行为与改动前**逐字相同**（所以没素材的角色不会比现在更差）。
        """
        # ★★ 第108轮：记住"最后一次要贴的表情"—— UI 缩放后要按新尺寸**重贴**
        #   （否则框放大了、头像还是旧的小图）。不记的话只能贴成 normal，
        #   那会让"缩放一下表情就变了"，是可见的行为破坏。
        #   ★ 190 轮补 `_last_face_cid`：重贴时也要记得"这是谁的脸"，
        #     否则缩放一下 NPC 的头像就变回 Ralsei 了。
        try:
            self._last_face = face_type
            self._last_face_cid = char_id
        except Exception:
            pass

        # ① 该角色自己的素材优先
        if char_id:
            pm = self._char_face_pixmap(char_id, face_type)
            if pm is not None:
                self._apply_face_pixmap(pm)
                return

        # ② 回落 Ralsei 的老路径（本段逐字未改）
        name = _resolve_face_name(face_type)
        loader = self.parent.sprite_loader
        # 兜底：解析出的素材名若不存在（新增/拼错的表情键、emotion_system 返回
        # 未覆盖的键），退回 face_normal，避免渲染出灰色"?"占位头像。
        try:
            if hasattr(loader, 'has_face') and not loader.has_face(name):
                _log.debug("表情素材缺失，回退 normal: %r -> %r", face_type, name)
                name = "face_normal"
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
        pixmap = loader.get_face(name)
        if pixmap and not pixmap.isNull():
            self._apply_face_pixmap(pixmap)

    def _char_face_pixmap(self, char_id, face_type):
        """按候选链取该角色的表情图。拿不到返回 `None`（交给上层回落）。

        ★ 全部用 `getattr` 取 loader 的方法：测试桩上的 sprite_loader 可能没有
          这两个新方法，缺了就当作"这个角色没素材"，绝不能抛异常把整条 UI 打断。
        """
        try:
            loader = getattr(self.parent, 'sprite_loader', None)
            get_f = getattr(loader, 'get_face_for', None)
            if not callable(get_f):
                return None
            has_f = getattr(loader, 'has_face_for', None)
            for nm in _char_face_candidates(face_type):
                try:
                    if callable(has_f) and not has_f(char_id, nm):
                        continue
                    pm = get_f(char_id, nm)
                except Exception as e:  # noqa: BLE001
                    _log.debug("dialogue_ui 取角色表情失败: %s", e)
                    continue
                if pm is not None and not pm.isNull():
                    return pm
            # ★★★ 最后一道保险（用户：`难匹配也得匹配`）：候选链一路没命中
            #   ⇒ 拿该角色**任意一张**。宁可这张表情不太准，也不能让头像停在
            #   上一个角色脸上 —— 后者是明显的错，前者用户已明确说会后期微调。
            any_f = getattr(loader, 'any_face_for', None)
            if callable(any_f):
                try:
                    pm = any_f(char_id)
                    if pm is not None and not pm.isNull():
                        return pm
                except Exception as e:  # noqa: BLE001
                    _log.debug("dialogue_ui 取角色兜底表情失败: %s", e)
        except Exception as e:  # noqa: BLE001
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
        return None

    def _apply_face_pixmap(self, pixmap):
        """把头像位图按当前 UI 倍率贴上去（Ralsei / NPC 两路共用）。"""
        try:
            # ★★ 第108轮：贴图尺寸 = 基准 78 × UI 倍率（与 face_label 的 84×倍率配套，
            #   两者都从 `_ui_base` 派生 ⇒ 框与图始终同比例）。
            _sc = float(getattr(self, '_ui_scale', 1.0))
            _base = getattr(self, '_ui_base', None)
            _pix_base = 78
            if isinstance(_base, dict):
                try:
                    _pix_base = int(_base.get('face_pix', 78))
                except Exception:
                    _pix_base = 78
            _side = int(round(_pix_base * _sc))
            if _side < 8:
                _side = 8
            # ★ 原作肖像素材**不是正方形**（黄魂 88×112 ~ 110×106），
            #   `KeepAspectRatio` 会让它只占满一边。用 Smooth 缩放保持可读，
            #   不做裁切（裁了就改动原作构图了）。
            self.face_label.setPixmap(
                pixmap.scaled(_side, _side, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        except Exception as e:  # noqa: BLE001
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)

    # ============================================== 表情 / 旁白 的分流（第190轮续）
    #
    # 用户 2026-11-15 原话：
    #   `括号里的东西有些没有表情的那就用旁白，你还记得旁白是啥，对吧，
    #    到时候就单独把那些括号交给旁白说就好`
    #   （我追问口径，回答）`就是没表情素材可以用来当做那个括号里的东西用的时候`
    #
    # ⇒ 只有**真有一张对应这个动作的图**才占头像位；
    #   凡是"只能退到正常脸"或"连正常脸都没有"的，一律把那段括号交给旁白说出来。
    #   ★ "正常脸"算不算？**不算** —— 它不对应那个动作，用户说的是"能用来当作
    #     那个括号里的东西用"。唯一例外是**规则显式命中 neutral** 的动作
    #     （`（点头）`/`（温柔）`）：正常脸就是它的正解，不该为它单出一行旁白。

    def _char_face_has_real(self, char_id, face_type):
        """NPC：这个情绪在该角色素材里**有没有真对应它的图**（底图不算）。

        ★ 只判存在性、不加载 pixmap —— 一句台词可能要好几次这种判断，
          每次都 `get_face` 会把 UI 线程拖慢。
        """
        try:
            loader = getattr(self.parent, 'sprite_loader', None)
            has_f = getattr(loader, 'has_face_for', None)
            if not callable(has_f):
                return False
            for nm in _char_face_candidates(face_type):
                # ★★ 走到"底图档"就**停**：后面的名字全是 normal/neutral/default/plain，
                #    命中它们只证明"这个角色有张正常脸"，不证明"有这张情绪图"。
                #    （这也是"判据不许把底图算成命中"的落点。）
                if nm in _CHAR_FACE_BASE_NAMES:
                    break
                try:
                    if has_f(char_id, nm):
                        return True
                except Exception as e:  # noqa: BLE001
                    _log.debug("dialogue_ui 判角色表情存在失败: %s", e)
        except Exception as e:  # noqa: BLE001
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
        return False

    def _ralsei_face_has_real(self, face_type):
        """Ralsei：走 `_FACE_MAP` + `ralsei_face/` 那条**老路径**。

        ★ 不能拿 `char_id='ralsei'` 走上面那个方法：Ralsei 的素材是
          `ralsei_face/face_*.png`（按长键命名），不是 `assets/faces/<id>/`
          那套按情绪短键命名的目录 —— 走错了会把他的括号全判成"没表情"。
        """
        try:
            name = _resolve_face_name(face_type)
            if not name or name == 'face_normal':
                return False
            loader = getattr(self.parent, 'sprite_loader', None)
            has = getattr(loader, 'has_face', None)
            return bool(callable(has) and has(name))
        except Exception as e:  # noqa: BLE001
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
            return False

    def face_has_real(self, char_id, face_type):
        """对外统一判「有没有**真对应**这个情绪的图」。`char_id=None` ⇒ Ralsei 老路径。"""
        if char_id:
            return self._char_face_has_real(char_id, face_type)
        return self._ralsei_face_has_real(face_type)

    def split_acts(self, char_id, acts):
        """把这一句的括号动作分两路：**能换表情的** / **该说成旁白的**。

        返回 `(face_key, narr)`：
          · `face_key` —— 第一个**真能换出对应图**的情绪键；一个都换不出 ⇒ `None`
          · `narr`     —— 换不出图的**原始括号片段**（保持出现顺序，交给旁白）

        ★ 头像位只有一个，所以"能换表情"的只取**第一个**（与
          `acts_to_emotion` 取第一个的口径一致：先出现的通常是这句的基调）；
          但**旁白段可以有多条**，一个都不许丢。
        """
        face_key = None
        face_soft = None
        narr = []
        for a in (acts or []):
            if not a or not str(a).strip():
                continue
            # ★★★ 第190轮续（用户：`像是和场景互动比如推开门这类的也不用，
            #   那些是场景能表达出来的`）⇒ 场景交互类**两样都不要**：
            #   既不让它占头像位，也不说成旁白 —— 场景里本来就有门、有动画。
            #   ★ 判定与末闸**共用同一个函数**，免得"这边删了、那边又冒出旁白"。
            if _is_scene_act(a):
                continue
            # ★★★ 第190轮续二（用户：`想一想这类的不留，旁白也只是负责，动作类，
            #   像是每一个想一想都播那就太麻烦了`）⇒ 内在活动**同样两样都不要**。
            #   它们能被走到这里，是因为 `_BARE_MOOD`/`_NARRATION_INNER` 在前几道闸
            #   就已经删掉并 `_note` 了（`（犹豫）`/`（沉默片刻）`/`（停顿了一下）`）。
            #   末闸那份内在判定管"新出现的"，这份管"早期被删的" —— 两道都要，缺一就漏。
            if _is_inner_act(a):
                continue
            try:
                emo, hit = (_act_ex(a) if callable(_act_ex)
                            else (_ACT_FALLBACK, False))
            except Exception as e:  # noqa: BLE001
                _log.debug("dialogue_ui 情绪映射失败: %s", e)
                emo, hit = _ACT_FALLBACK, False
            if not hit:
                # 语义上就没匹配到任何情绪 ⇒ 没有"能代表它的表情" ⇒ 旁白
                narr.append(a)
                continue
            if emo == _ACT_FALLBACK:
                # 规则**显式**命中中性（`点头`/`摇头`/`温柔`/`安心`/`平静`/`放松`/`咳`）：
                # 正常脸就是它的正解 ⇒ 只保底贴个正常脸，不出旁白
                if face_soft is None:
                    face_soft = emo
                continue
            if self.face_has_real(char_id, emo):
                if face_key is None:
                    face_key = emo
            else:
                # 语义对上了，但这个角色**没有那张图**（只能退正常脸）⇒ 旁白
                narr.append(a)
        return (face_key or face_soft), narr

    # ------------------------------------------------------------ 翻页队列
    #: ★★★ 第192轮：一框一条。`_pages` 与 `_history_html` **永远同步**。
    #:
    #: 为什么不让 `_history_html` 变成"当前页"：
    #:   `check52a` 的 A2a/A2b 是**静态**判据（`add_dialogue` / `_maybe_break_turn`
    #:   里必须看得见 `self._history_html = ...`），`e2e_narr190` 是**运行期**按
    #:   `_history_html` 切片对账的 —— 只要"存了什么"不变，它们全部继续绿。
    #:   变的只有一件事：**画哪一页**。
    def _push_page(self, blob):
        """追加一页（历史区与页列表同步）。空串直接忽略（旁白可能就是空）。"""
        if not blob:
            return
        self._pages.append(blob)
        self._history_html += blob
        self._hist_synced = len(self._pages)
        self._arm_page_timer()

    def _sync_typing_page_into_history(self):
        """把"打字那一页"补进 `_history_html`（**只在 commit 时调**）。

        ★ 这是"页先进列表、后进历史"的唯一补口：打字期间 `_pages` 有这一页
          （能被翻到、能显示进度），但 `_history_html` 里还没有 —— 一旦提前写进去，
          `dialog_turn52` H4b（跨轮让位后 hist 必须为空）立刻破。
        """
        try:
            i = int(getattr(self, '_typing_page', -1))
            if i < 0 or i >= len(self._pages):
                return False
            if i < int(getattr(self, '_hist_synced', 0)):
                return False          # 已经同步过（正常 commit 只来一次）
            self._history_html += self._pages[i]
            self._hist_synced = i + 1
            return True
        except (TypeError, ValueError) as e:
            _log.debug("dialogue_ui 同步打字页失败: %s", e)
            return False

    def _reset_pages(self):
        """清空页游标（**不动 `_history_html`** —— 那句留在调用点，A2a/A2b 盯着它）。"""
        self._pages = []
        self._page_idx = 0
        self._hist_synced = 0
        # ★ 前台不再是任何一页 ⇒ 退回"前台直接画"的老路径（见 `_refresh_display`）
        self._typing_page = -1
        try:
            self._page_timer.stop()
        except Exception as e:  # noqa: BLE001
            _log.debug("dialogue_ui 停翻页计时失败: %s", e)

    def _arm_page_timer(self):
        """有积压才起计时。

        ★ 打字期间不起：让这一句先打完再谈下一页。
        ★ 已在最后一页也**可能**还要起计时：那是"这一页就是打字页、但还没轮到它"
          （`typing_page` 在更后面）的情形 —— 见 `_begin_typing_at_page`。
        """
        try:
            if not self._pages:
                self._page_timer.stop()
                return
            if self._page_idx < len(self._pages) - 1:
                if self.is_typing:
                    self._page_timer.stop()
                    return
                self._page_timer.start(self.PAGE_DWELL_MS)
                return
            self._page_timer.stop()
        except Exception as e:  # noqa: BLE001
            _log.debug("dialogue_ui 起翻页计时失败: %s", e)

    def _page_dwell_fire(self):
        """静置到点 ⇒ 翻一页（**只走一格**，绝不跳）。"""
        self.advance_page()

    def _begin_typing_at_page(self):
        """当游标走到"打字页"时，才真正开动打字机。

        ★ 为什么要延后：旁白排在台词前面时，那 2 秒停留会在打字机还在跑的时候
          白白消耗掉 —— 等用户真看到那一页，字早就"打完了"，打字动画等于没有。
        """
        if not self.typing_text or self.is_typing:
            return False
        speed = 35 if len(self.typing_text) <= 60 else 22
        self.is_typing = True
        self.typing_index = 0
        # 记下这一句真正的起始时刻，避免"从 0 重新打"被看成第二遍
        self.typing_timer.start(speed)
        self._refresh_display()
        return True

    def advance_page(self):
        """前进一页。返回是否真的翻了。

        ★★★ 绝不跳页：一次只 `+1`。新页到达时调用方**不许**把 `_page_idx`
          直接设成末页 —— 否则"同一拍三连"会跳过中间那句（`_arm_page_timer`
          只负责起计时，不改游标）。
        """
        try:
            if not self._pages:
                self._page_timer.stop()
                return False
            if self._page_idx >= len(self._pages) - 1:
                self._page_timer.stop()
                return False
            self._page_idx += 1
            # 翻到的正是"排着队还没开始打"的那一句 ⇒ 现在开打
            if self._page_idx == self._typing_page:
                self._begin_typing_at_page()
            else:
                self._refresh_display()
            self._arm_page_timer()
            return True
        except Exception as e:  # noqa: BLE001
            _log.debug("dialogue_ui 翻页失败（本帧跳过）: %s", e)
            return False

    def current_page_html(self):
        """当前该画的 HTML（给 `_refresh_display` 与判据用，单一出口）。"""
        try:
            if self._pages:
                i = max(0, min(int(self._page_idx), len(self._pages) - 1))
                return self._pages[i]
        except (TypeError, ValueError):
            pass
        return self._history_html

    def _typing_own_page(self):
        """前台这一句是不是"自己占一页且还没轮到"。

        `True` ⇒ 当前画的是**别的一页**（旁白），前台先不画。
        `False` ⇒ 前台就是当前页（或前台根本没占页），照老规矩独占/叠加。
        """
        try:
            if self._typing_page < 0:
                return False
            return int(self._page_idx) < int(self._typing_page)
        except (TypeError, ValueError):
            return False

    def _narration_html(self, text):
        """旁白一行的 HTML 片段（**纯拼接，不刷新** —— 让调用方只刷一次）。

        ★ 与 `▸ 名字: 台词` 在视觉上必须**一眼分得开**，否则读起来像"有个人
          名字叫旁白"：无 `▸`、无名字、斜体、颜色比正文暗一档。
        """
        import html as _html
        s = str(text or '').strip()
        if not s:
            return ''
        return (f'<div style="color:#a9a29a;font-size:{self._html_pt(10)}pt;'
                f'line-height:1.45;font-style:italic;margin:2px 0 2px 6px;">'
                f'{_html.escape(s)}</div>')

    def add_narration(self, text):
        """**旁白**：没有说话人的第三人称叙述（原作 `scr_noface`）。

        用户 2026-11-15：`到时候就单独把那些括号交给旁白说就好`

        ★ 走历史区而不是前台打字机 —— 前台是 Ralsei 的显示位，旁白不该抢它。
        """
        blob = self._narration_html(text)
        if not blob:
            return False
        # ★ 第192轮：旁白**单独一页**（用户：括号换不出表情的就交给旁白）
        self._push_page(blob)
        self._refresh_display()
        return True

    def _acts_of_this_line(self):
        """取这一句的括号原始片段（**取出即清**）。取不到 ⇒ 空列表。

        ★ 优先用 `main.pop_pending_paren_acts()`（信息更全：能逐条判）；
          老宿主没有这个方法就退回标量情绪（`pop_pending_face_emotion`），
          那条路径下"没表情的括号"**没法还原成原文**，只能维持旧行为。
        """
        p = getattr(self.parent, 'pop_pending_paren_acts', None)
        if callable(p):
            try:
                return list(p() or [])
            except Exception as e:  # noqa: BLE001
                _log.debug("dialogue_ui 取括号片段失败: %s", e)
                return []
        return []

    # ---------------------------------------------------------------- typing
    def add_dialogue(self, speaker, message, face_type="normal", _streamed=False):
        # 修复：消息类型防护 + HTML 转义。
        # (1) 延迟回复(lambda)求值失败时会返回函数对象/None，直接 len()/拼接会
        #     TypeError 把 send_message 链路打断（用户消息已回显却无回复）；
        # (2) 用户输入原样拼进 setHtml 会成为 HTML 注入，破坏排版。
        import html as _html
        if message is None:
            message = ""
        elif not isinstance(message, str):
            try:
                message = str(message)
            except Exception:
                message = ""
        # 修复：不要把整条消息先 escape 再交给打字机。
        # 打字机是按字符切片渲染的（_refresh_display 里 typing_text[:idx]），
        # 对"已转义的整串"切片会在逐字显示过程中闪出 &am / &lt / &quot 之类的实体残片。
        # 现在保留原文用于逐字显示，只在真正拼进 HTML 的那一刻转义。
        safe_message = _html.escape(message)
        # ★ 第52轮：轮次间隔必须在 `_note_focus()` 之前算（它会把 _last_activity 刷新）
        _turn_gap = self._current_turn_gap()
        # 前台若是 AI 思考占位文本，先丢弃它（无论新消息还是真实回复到达），
        # 占位只是"等待"提示，绝不能并入历史或当成正式消息。
        if self.typing_text == self.AI_THINKING_PLACEHOLDER:
            self.typing_text = ""
            self.typing_index = 0
            self.is_typing = False
        # ★★ 第75轮：结束了"空等"就清掉等待位。
        #    ⚠️ **必须排除 `user`**：用户回显（`add_dialogue("user", …)`）发生在
        #      `chat_with_ai()` 之前 —— 无差别地清，就等于在请求发出的那一刻
        #      把等待态自己抹掉（那条让路闸会立刻失效）。判据 check75c B2b 守这一条。
        if speaker != 'user':
            self._ai_pending = False
        # ★ 第55轮：NPC 的话**不进** Ralsei 的对话历史 / 话题锚 / 拟人记忆 ——
        #   那三样都是 Ralsei 自己的。混进去，下一秒 Ralsei 就会把别人说的话
        #   当成自己或主人说过的（用户说的"葫芦娃千里眼顺风耳"就是这个）。
        _npc_line = self._is_npc_speaker(speaker)
        # 记录对话轮次（供本地 AI 上下文用）：占位/空消息不入历史
        if message.strip() and not _npc_line:
            self._push_ai_history(speaker, message)
            # 对话注意力：把这一轮交给话题锚，并刷新"刚有过对话活动"时间戳
            self._note_focus(speaker, message)
            # 记忆（第九轮）：把这一轮作为"日常小片段"喂给拟人记忆系统
            self._note_memory(speaker, message)
        if _npc_line:
            # NPC 的话**直接落历史区**：不走打字机。
            #
            # ★★★ 第190轮改了"不换表情"这一半。原注释是：
            #   「打字机与表情位都是 **Ralsei 的显示位**，借来显示别人会看起来像他在说」
            #   那条口径的前提是"**只有 Ralsei 有表情素材**"。现在 8 个黄魂角色
            #   + 21 个 OneShot 角色都有自己的脸（`assets/faces/`），前提不成立。
            #   用户同轮的口径是 `一视同仁，不再是主体为 ralsei 的项目了`
            #   ⇒ 谁说话就贴谁的脸，反而是"看起来像他在说"的正解。
            # ★ 打字机**仍然不借**：那是 Ralsei 的逐字打字节奏，与贴图无关。
            # 名字取宿主给的标签（中文名优先），拿不到就退回 id。
            _label = speaker
            try:
                _fn = getattr(self.parent, 'npc_label', None)
                if callable(_fn):
                    _label = _fn(speaker) or speaker
            except Exception as e:  # 修复：原先静默吞噬
                _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
                _label = speaker
            self._reset_front_stage()
            self._npc_line_begin()      # ★ 一个框只装当前这一条（原作口径）
            # ★ 贴 NPC 自己的脸。放在 `_reset_front_stage()` 之后（它现在不碰头像，
            #   但顺序摆对，以后改了也不会被冲掉）。拿不到素材会自动回落 Ralsei 的
            #   `face_normal`，所以对没有素材的 28 个角色行为与改动前一致。
            # ★★ 情绪取法：**这一句的括号优先**（NPC 的话也走 `_clean_ai_reply`，
            #   括号同样被 sink 收集过），没有括号才用传进来的 face_type。
            #   第190轮续：括号还要**逐条**分两路 —— 换不出图的交给旁白。
            _nface = face_type
            _acts = self._acts_of_this_line()
            _narr = []
            if _acts:
                _k, _narr = self.split_acts(speaker, _acts)
                if _k:
                    _nface = _k
            else:
                _pop = getattr(self.parent, 'pop_pending_face_emotion', None)
                if callable(_pop):
                    try:
                        _nface = _pop() or _nface
                    except Exception as e:  # noqa: BLE001
                        _log.debug("dialogue_ui 取 NPC 括号表情失败: %s", e)
                        _nface = face_type
            self.set_face(_nface, char_id=speaker)
            # 旁白在本句台词**之前**：括号是动作，动作先于说话
            # ★ 第192轮：每条旁白**各占一页**（不再 join 成一块塞进同一页）
            for _n in _narr:
                self._push_page(self._narration_html(_n))
            # ★★ 第113轮h：`caps` 登记角色的「全大写」放在**渲染层**做，不逼模型输出英文。
            #   缘起：`hy_guardener` 人设原文要求「所有对话都以大写字母输出」，可中文
            #   没有大小写 —— 模型收到这条只能改去说英文（实测中文占比 0.00，36/36 轮）。
            #   ⇒ 语言归模型（说简体中文），观感归渲染。
            #   ★ 不用 `QFont.setCapitalization()`：那是**控件级**属性，会给整个
            #     `dialogue_content` 设上，把历史区里别人说过的话一起改掉；这里只影响这条。
            #     （`check113h` B3 用 AST 守着"不许调这个方法"，不扫文本 —— 注释里提到它
            #       本来是说明理由的，纯文本扫会自指误报。）
            #   ★ 必须在 `_html.escape` **之前**做：先转义再大写会把 `&amp;` 变成
            #     `&AMP;`，HTML 实体坏掉，屏幕上直接显形。
            _disp_msg = safe_message
            if _caps_on(speaker):
                _disp_msg = _html.escape(message.translate(_ASCII_UPPER))
            self._push_page(
                f'<div style="color:#c9a86a;font-size:{self._html_pt(10)}pt;line-height:1.45;'
                f'margin:2px 0 2px 0;">▸ {_html.escape(str(_label))}: {_disp_msg}</div>')
            self.typing_text = ""
            self.typing_index = 0
            self.is_typing = False
            self._refresh_display()
        elif speaker == "ralsei":
            # ★★ 第190轮续：括号**逐条**分两路 —— 能换表情的占头像位，
            #   换不出图的交给旁白（用户：`有些没有表情的那就用旁白`）。
            #   ★ 这里才是 Ralsei 带括号回复的**真入口**：事件台词与 AI 回复都走
            #     `add_dialogue("ralsei", ...)`，而不是 `show_dialogue(message)`。
            _acts = self._acts_of_this_line()
            _narr = []
            _rface = face_type
            if _acts:
                _k, _narr = self.split_acts(None, _acts)
                if _k:
                    _rface = _k
            self.set_face(_rface)
            if _streamed:
                # 流式（S8）：这段回复在流式期间**已经逐字显示在前台**了，所以
                #   ① 不能走 `_start_typing`（会从第 0 字重打一遍，视觉上闪一下再重来）；
                #   ② 不能走 `_commit_previous_ralsei_into_history`
                #      （它会把前台 typing_text 当成"上一条"提交，可它其实就是本条）。
                self._finalize_stream(message)
            else:
                # 先打断前一条打字机（补完剩余内容，非打字时noop安全）
                self.stop_typing()
                # 把上一条 Ralsei 完整并入历史，然后再开新的打字机，防止消息覆盖
                self._commit_previous_ralsei_into_history()
                # ★ 第52轮：隔了一会儿的独立开口 = 新一轮 → 把上一轮整块清掉。
                #   必须放在上面那句 commit **之后**（否则刚清完又被追加回来）。
                self._maybe_break_turn(_turn_gap)
                # ★★★ 第192轮：旁白必须在 `_start_typing` **之前**落页。
                #   反过来的话，台词那一页的下标比旁白更小 ⇒ 视觉顺序变成
                #   "先说话、后做动作"，与"动作先于说话"相反。
                for _n in _narr:
                    self.add_narration(_n)
                self._start_typing(message)   # 传原文，渲染时才转义（见 _refresh_display）
            if _streamed:
                # ★★ 第190轮续：流式这一支前台**没占页**（`_typing_page = -1`），
                #   所以旁白照旧追加在后面，显示时叠加在台词上方（与改动前一致）。
                for _n in _narr:
                    self.add_narration(_n)
        else:
            # 用户说的话：先打断打字机，再把上一条Ralsei并入历史，然后追加用户消息
            self.stop_typing()
            self._commit_previous_ralsei_into_history()
            if self.SINGLE_TURN_MODE:
                # ★ 第52轮：主人一开口 = **无条件**新一轮 → 上一轮整块让位。
                # 原作是"翻页"而不是"往下堆"：框体先清空，只留当前这一轮
                # （你这句 + 他下面回的那句）。这里不按间隔判断 ——
                # 主人开口本身就是最强的"新一轮"信号。
                self._history_html = ""
                self._reset_pages()   # ★ 第192轮：页游标跟着清（游标不清会指到旧页）
            self._push_page(
                f'<div style="color:#9aa0aa;font-size:{self._html_pt(10)}pt;line-height:1.45;'
                f'margin:2px 0 4px 0;">▸ YOU: {safe_message}</div>')
            self.typing_text = ""   # 前台清空：最新的一条是用户消息
            self._refresh_display()

    # ---------------------------------------------- NPC 说话人（★ 第55轮）

    #: 说话人只有三种：`'ralsei'`（本体）/ `'user'`（用户）/ 其余 = **NPC id**。
    #: 为什么用"白名单之外一律当 NPC"而不是拿 NPC 注册表来查：
    #:   显示层不该依赖注册表（那是 main 的活儿）；而且走到这里的第三种本来只有 NPC。
    @staticmethod
    def _is_npc_speaker(speaker):
        return isinstance(speaker, str) and speaker not in ("ralsei", "user")

    def _html_pt(self, base_pt):
        """★ 第108轮：HTML 内联字号也要跟随 UI 倍率（`font-size:10pt` 是硬编码的）。

        为什么必须有这个帮助方法：正文里"你说的话 / NPC 说的话"是拼进 `setHtml`
        的 `<div style="font-size:10pt">` —— 那是**字符串里的字号**，
        `setFont()` 管不到它。不缩它 = 框放大了但历史区那几行还是小字。
        """
        try:
            s = float(getattr(self, '_ui_scale', 1.0))
        except (TypeError, ValueError):
            s = 1.0
        if s != s or s <= 0.0:
            s = 1.0
        try:
            v = int(round(float(base_pt) * s))
        except (TypeError, ValueError):
            v = int(base_pt) if base_pt else 10
        return v if v >= 4 else 4

    def _reset_front_stage(self):
        """把前台收拾干净，准备写一条新内容（占位 / 打字机 / 上一条 Ralsei 都收掉）。

        为什么把这三步收成一个方法：`add_dialogue` 的 ralsei 分支里这三步是散着写的，
        顺序错了会出两种真问题 —— 占位被并进历史（"……"当成他说的话）、
        或上一条没 commit 就被覆盖（丢一句话）。NPC 分支直接复用同一段。
        """
        if self.typing_text == self.AI_THINKING_PLACEHOLDER:
            self.typing_text = ""
            self.typing_index = 0
            self.is_typing = False
        self.stop_typing()
        self._commit_previous_ralsei_into_history()

    def add_npc_addressed(self, label, text):
        """「你对某人说：…」的回显（★ 第55轮）—— **刻意不复用 `add_dialogue('user')`**。

        为什么必须分开：`add_dialogue('user', …)` 会把这句话写进 **Ralsei 的**
        对话历史与话题锚。而这句是**对别人说的**，进了 Ralsei 的历史就等于让他偷听，
        下次聊天他会以为你刚跟他说过这句 —— 这就是用户最担心的串味。

        `SINGLE_TURN_MODE` 下先清空历史区：这一轮 =「你对他说的这句 + 他的回答」。
        """
        import html as _html
        import time as _time
        if text is None:
            text = ""
        elif not isinstance(text, str):
            try:
                text = str(text)
            except Exception:
                text = ""
        safe_label = _html.escape(str(label or '?'))
        safe_msg = _html.escape(text)
        self._reset_front_stage()
        if self.SINGLE_TURN_MODE:
            self._history_html = ""
            self._reset_pages()   # ★ 第192轮：页游标跟着清
        self._push_page(
            f'<div style="color:#9aa0aa;font-size:{self._html_pt(10)}pt;line-height:1.45;'
            f'margin:2px 0 2px 0;">▸ 你对 {safe_label} 说: {safe_msg}</div>')
        self.typing_text = ""
        self.typing_index = 0
        self.is_typing = False
        # 刷新活动时间戳（**只是时间戳**，不动话题锚）：不刷新的话，
        # 随后 `_ai_thinking_on()` 里的 `_maybe_break_turn(旧间隔)` 会把刚写的
        # 这一行当成"上一轮"清掉 —— 用户就看不到自己说了什么。
        try:
            self._last_activity = _time.time()
        except Exception as e:
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
        self._refresh_display()
        return True

    def _npc_line_begin(self):
        """NPC 台词开场：**清空历史区**，一个框只装当前这一条。

        ★★★ 用户 2026-11-15：`对话框也是要原作的那种哦，别一个对话框装n多条信息`
          原作是一个文本框显示**当前这一页**，按 Z 才往下走 —— 不是把历史往下堆。

        ★ 为什么 NPC 用"直接清"而不是 Ralsei 那条 `_maybe_break_turn(间隔)`：
          NPC 台词**不经过** `_note_focus`，没有可靠的时间戳可算间隔；
          而且 NPC 一次事件本来就说一句，"堆起来"只可能是几个事件挤进一个框，
          那正是用户不要的。Ralsei 侧仍走第52轮那套（同拍保留 / 跨拍让位），
          一个字没动（`dialog_turn52` 守着）。
        """
        self._history_html = ""
        self._reset_pages()   # ★ 第192轮：一个框只装当前这一条 ⇒ 页游标也必须归零

    def add_npc_line(self, label, text, char_id=None):
        """「某人说：…」的显示出口（★ 第55轮）。**不进 Ralsei 的历史/话题锚/拟人记忆。**

        ★★★ 第190轮加 `char_id`：这是 NPC 台词的**主路径**（`npc_speak` 的回调走这里），
        所以"一视同仁、谁说话贴谁的脸"必须在这里落地 —— 光改 `add_dialogue` 的 NPC 分支
        是不够的（那条分支只有 `_is_npc_speaker(speaker)` 为真才走，实测调用点极少）。
        """
        import html as _html
        if text is None:
            text = ""
        elif not isinstance(text, str):
            try:
                text = str(text)
            except Exception:
                text = ""
        safe_label = _html.escape(str(label or '?'))
        safe_msg = _html.escape(text)
        self._reset_front_stage()
        self._npc_line_begin()          # ★ 一个框只装当前这一条（原作口径）
        # ★ 贴这个 NPC 自己的脸。情绪取值：**这一句的括号优先**
        #   （NPC 回复也过 `_clean_ai_reply`，括号同样被 sink 收集过），
        #   没有括号就退回 normal。
        # ★★ 第190轮续：括号要**逐条**分两路 —— 能换表情的占头像位，
        #   换不出图的交给旁白（用户：`有些没有表情的那就用旁白`）。
        _nface = 'normal'
        _acts = self._acts_of_this_line()
        _narr = []
        if _acts:
            _k, _narr = self.split_acts(char_id, _acts)
            if _k:
                _nface = _k
        else:
            _pop = getattr(self.parent, 'pop_pending_face_emotion', None)
            if callable(_pop):
                try:
                    _nface = _pop() or _nface
                except Exception as e:  # noqa: BLE001
                    _log.debug("dialogue_ui 取 NPC 括号表情失败: %s", e)
                    _nface = 'normal'
        if char_id:
            self.set_face(_nface, char_id=char_id)
        # 旁白在本句台词**之前**：括号是动作，动作先于说话
        # ★ 第192轮：每条旁白**各占一页**（不再 join 成一块）
        for _n in _narr:
            self._push_page(self._narration_html(_n))
        self._push_page(
            f'<div style="color:#c9a86a;font-size:{self._html_pt(10)}pt;line-height:1.45;'
            f'margin:2px 0 2px 0;">▸ {safe_label}: {safe_msg}</div>')
        self.typing_text = ""
        self.typing_index = 0
        self.is_typing = False
        self._refresh_display()
        # ★★★ 第195轮：NPC 也要记长期记忆（用户：「ralsei 和其他人一样，是同级的那种，
        #   现有 ralsei 的功能需要在所有人身上都能看到」）。
        #   ★ **只记有 `char_id` 的**：没有 id 就不知道是谁说的，宁可记不住也不记错人。
        if char_id:
            self._note_person_memory(char_id, text, _acts)
        return True

    # ---------------------------------------------------- 每人一份的记忆（第195轮）

    def _note_person_memory(self, npc_id, text, acts):
        """给这个 NPC 记一笔：长期片段 + 内在活动关键词。

        与 `_note_memory`（Ralsei 走的那条）是**同一套 memory_system**，
        差别只有三处，每处都有理由：

          ① 库来自 `parent.people_memory.of(npc_id)`，**不是**本体那一份 ——
             `recall` 的关键记忆匹配面是 `text + 地点`、不含 `who`，
             混库必然串味（Lancer 在教室盘算的事会被 Ralsei 想起来）。
          ② `who` 传 npc_id，这样回忆时能说出"是 Lancer 在那儿盘算过"。
          ③ 内在活动要从**两个地方**摘：正文里残留的括号，以及 `acts`
             （`_clean_ai_reply` 阶段护栏已把括号删出正文、只留在 sink 里）。
             只摘一处，NPC 的内在活动就会大量漏掉 —— 它的主路径恰恰是 sink 那条。
        """
        try:
            bank = getattr(self.parent, 'people_memory', None)
            of = getattr(bank, 'of', None)
            if not callable(of):
                return
            ms = of(npc_id)
            if ms is None or not callable(getattr(ms, 'add_fragment', None)):
                return
            who = str(npc_id)
            place = self._current_place_label()
            note_inner = getattr(ms, 'note_inner', None)
            seen = set()      # 同一句里同一个动词只记一次（正文与 sink 会重复）

            def _keep(verb):
                v = _inner_verb(verb)
                if not v or v in seen:
                    return
                seen.add(v)
                if callable(note_inner):
                    note_inner(v, who=who, where=place)

            rest = text or ''
            for act in _iter_inner_acts(rest):     # ① 正文里还留着的
                rest = _drop_paren_span(rest, act)
                _keep(act)
            for a in (acts or []):                  # ② sink 收集到的
                _keep(a)
            rest = (rest or '').strip()
            if not rest:
                # 整句只有"想了想" ⇒ 不进片段，只活在四要素里（与 Ralsei 同口径）
                return
            ms.add_fragment(rest, who=who, kind='dialogue')
        except Exception as e:
            _log.debug("dialogue_ui NPC 记忆登记异常（已忽略）: %s", e)

    # -------------------------------------------------------- display helper

    def _push_ai_history(self, speaker, message):
        """把一轮对话写进本地 AI 的上下文缓冲（只保留最近 N 轮）。"""
        try:
            _role = "assistant" if speaker == "ralsei" else "user"
            _msg = str(message).strip()
            if not _msg:
                return
            self._ai_history.append((_role, _msg))
            if len(self._ai_history) > self._ai_history_max:
                del self._ai_history[:len(self._ai_history) - self._ai_history_max]
        except Exception as e:
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)

    # -------------------------------------------------------- conversation focus
    def _note_focus(self, speaker, message):
        """把这一轮喂给话题锚，并刷新活动时间戳（失败绝不影响对话）。"""
        import time as _time
        self._last_activity = _time.time()
        if self.focus is None:
            return
        try:
            if speaker == "ralsei":
                self.focus.note_assistant(message)
            else:
                # 用户在说话 → 说明上一个"悬置问题"已被回应
                self.focus.clear_pending()
                self.focus.note_user(message)
        except Exception as e:
            _log.debug("dialogue_ui 话题锚异常（已忽略）: %s", e)

    def get_focus_brief(self):
        """给本地 AI 的"注意力焦点"提示词（没有话题时返回空串）。"""
        try:
            if self.focus is None:
                return ""
            return self.focus.brief()
        except Exception:
            return ""

    def _note_memory(self, speaker, message):
        """把这一轮记成"日常小片段"（第九轮：拟人记忆）。

        只管登记，不管存储位置与遗忘 —— 那是 memory_system 的事。
        失败绝不影响对话。

        ★★★ 第193轮（§201.4 用户口径）：
          「心里想的东西存在记忆力，后期问起来能说出来就足够了」/「只需要关键词」
          「时间，地点，人物，干啥」/「可以有一定偏差，但不能太离谱，就像真人一样」
          ⇒ **内在活动**（`（盘算了一下）`）原句不落盘，只记四要素，
             其余文本（含 `（手忙脚乱地翻口袋）` 这类**外在表现**）照旧整句入库。
          ★ 刻意**不调** `strip_action_parentheticals()`：那是显示层护栏，会删掉
            **所有**括号旁白；拿它拆记忆，会把外在表现一起吞掉（§201.4 明写
            「动作/动画＝外在表现（→旁白）」，旁白是应该说出口的）。
        """
        if speaker == 'user':
            # ★ 第247轮（借鉴 Lysmor proactive_outcome）：用户真的发话了 ⇒ 告诉 main
            #   （主动开口的"被忽略退避"清零；`note_user_active` 由 main.RalseiPet 提供）
            try:
                _note_active = getattr(self.parent, 'note_user_active', None)
                if callable(_note_active):
                    _note_active()
            except Exception as e:
                _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
        try:
            ms = getattr(self.parent, 'memory_system', None)
            if ms is None or not callable(getattr(ms, 'add_fragment', None)):
                return
            who = 'ralsei' if speaker == 'ralsei' else 'user'
            rest = message
            note_inner = getattr(ms, 'note_inner', None)
            for act in _iter_inner_acts(message):
                # 先摘后判：不管这条记不记得成，它都不该留在片段正文里
                rest = _drop_paren_span(rest, act)
                verb = _inner_verb(act)
                if verb and callable(note_inner):
                    note_inner(verb, who=who, where=self._current_place_label())
            rest = (rest or '').strip()
            if not rest:
                # 整句只有"想了想" ⇒ 不进片段，只活在四要素里（"不当场说"）
                return
            ms.add_fragment(rest, who=who, kind='dialogue')
        except Exception as e:
            _log.debug("dialogue_ui 记忆登记异常（已忽略）: %s", e)

    def _current_place_label(self):
        """当前场景的可读地名（`教室` / `城堡镇 · 商店`）；取不到 ⇒ `''`（**不猜**）。

        ★ 第193轮：四要素里的「地点」，是内在活动**唯一**能召回的锚点
          （`memory_system.recall` 的 keys 匹配对 inner 会并上这个值）。
          取不到就返回空串 —— 宁可少一个维度，我也不写"你在某个地方"这种废话。
        """
        try:
            sid = getattr(self.parent, 'current_scene', None)
            if not sid:
                return ''
            fn = getattr(self.parent, '_scene_place_label', None)
            if callable(fn):
                return str(fn(sid, with_chapter=False) or '').strip()
        except Exception:
            pass
        return ''

    def has_active_conversation(self, window=None):
        """此刻是否"正在聊天"：最近有对话活动，或模型正在思考，或正在打字。

        自主开口闸门（10 分钟一次）用它来避免**打断进行中的聊天**：
        用户刚才还在说话、Ralsei 还在等回复，这时插一句自己的话非常突兀。
        """
        try:
            import time as _time
            if self._ai_inflight:
                return True
            if self.is_typing:
                return True
            if getattr(self, '_is_user_inputting', lambda: False)():
                return True
            w = self.ACTIVE_CONVERSATION_SECONDS if window is None else float(window)
            return (_time.time() - float(self._last_activity or 0.0)) < w
        except Exception:
            return False

    def get_ai_history(self, limit: int = 8):
        """返回最近几轮对话历史 [(role, content), ...]，供本地 AI 参考。"""
        try:
            return list(self._ai_history[-limit:])
        except Exception:
            return []

    def _current_turn_gap(self):
        """距上次对话活动过了多久（秒）。取不到就返回 0.0。

        返回 0.0 的语义是"**判为同一轮**"——宁可多留一句，也不能误删主人的信息。
        """
        try:
            import time as _time
            return _time.time() - float(getattr(self, '_last_activity', 0.0) or 0.0)
        except Exception:
            return 0.0

    def _maybe_break_turn(self, gap):
        """★ 第52轮 · 单轮显示：这一句是不是"新一轮的开头"？是就把上一轮整块清掉。

        判据 = 距上次对话活动超过 `TURN_GAP_SECONDS`。这样正好分开两种相邻情况：

          · **同一拍的连续几句**（石头剪刀布的「结算」+「统计」+「谢谢你陪我玩」）
            间隔 ~0ms ⇒ 同轮 ⇒ **一句都不丢**（宁可多留一句，也不能静默丢信息）；
          · **隔了一会儿的独立开口**（先被戳、过几秒又被摸）⇒ 新一轮 ⇒
            旧的一整块让位，屏幕上永远只有"当前这一轮"。

        ⚠️ 两条使用约束（踩了就会静默失效，函数头写死在这里）：
          ① `gap` 必须由调用方**在 `_note_focus()` 之前**算好传进来 ——
             `_note_focus` 会把 `_last_activity` 刷成"现在"，之后再算恒为 0；
          ② 必须在 `_commit_previous_ralsei_into_history()` **之后**调用 ——
             否则清空后那一句又会被 commit 追加回来，等于没清。
        """
        if not self.SINGLE_TURN_MODE:
            return False
        if float(gap or 0.0) > self.TURN_GAP_SECONDS:
            self._history_html = ""
            self._reset_pages()   # ★ 第192轮：跨轮让位 ⇒ 页游标一并归零
            return True
        return False

    def _commit_previous_ralsei_into_history(self):
        """如果前台还有一条 Ralsei 消息（typing_text 非空），把它完整并入历史。"""
        import html as _html
        if self.typing_text:
            # 立刻补完当前打字机进度，用完整文本写入历史
            # 修复：typing_text 现在是「原文」，入历史前必须转义，否则 "<" 等会被当成标签
            full_text = _html.escape(self.typing_text)
            if self.is_typing:
                self.is_typing = False
                self.typing_timer.stop()
            # ★★ 第192轮：前台这一句**已经占了一页**（`_typing_page >= 0`）⇒
            #    这里把它同步进历史即可，**不许**再 push 一遍
            #    （否则同一句话在历史里出现两次，`e2e_narr190` 的
            #      "连说两句只剩最后一句"会看到两行）。
            if int(getattr(self, '_typing_page', -1)) >= 0:
                self._sync_typing_page_into_history()
            else:
                self._push_page(
                    f'<div style="color:#ffffff;line-height:1.45;">{full_text}</div>')
            self.typing_text = ""
            self.typing_index = 0
            self._typing_page = -1

    def _refresh_display(self):
        """统一渲染：**当前这一页**（§192 一框一条）+ 前台当前消息（若存在）。
        闪烁光标是独立覆盖层（见 _cursor_label），这里只负责正文本身。"""
        import html as _html
        # ★★★ 第192轮：从"全部历史拼起来"改成"**只画当前这一页**"。
        #   `current_page_html()` 在 `_pages` 为空时回落到 `_history_html`
        #   （判据或老调用点直接塞 `_history_html` 的场景仍然画得出来）。
        html = self.current_page_html()
        if self.typing_text:
            # 有前台 Ralsei 消息：当前显示到 index
            show_idx = (self.typing_index
                        if self.is_typing else len(self.typing_text))
            # 先按字符切片、再转义：保证逐字显示过程中不会出现 &amp; 这类实体残片
            current_shown = _html.escape(self.typing_text[:show_idx])
            _typing_div = (f'<div style="color:#ffffff;line-height:1.45;">'
                           f'{current_shown}</div>')
            if self._typing_own_page():
                # ★ 前台这一句排在后面（前面还有旁白没翻完）⇒ 这一帧**只画那一页**，
                #   前台先不出现。等游标走到它（`advance_page`）才开打字机。
                pass
            elif self._typing_page >= 0:
                # ★ 前台自己就是一页（且已经轮到它）⇒ **独占**。
                #   不独占就会画出"上一句 + 正在打的这一句"两行 ——
                #   那正是用户 `别一个对话框装n多条信息` 要消灭的东西。
                html = _typing_div
            else:
                # 老路径（流式 / 前台没占页）：叠加在页下面，与第192轮之前**完全一致**
                html = html + _typing_div

        # —— 滚动位置保护 ——
        # setHtml 会重建文档并把滚动条重置回顶部。先记住用户当前视图位置与"是否贴在
        # 底部"，重建后再恢复：用户向上翻看历史时不会被弹回底部，新消息到来时又能
        # 自动跟随到底（修"对话框没办法下拉/翻不上去"）。
        sb = None
        prev_val = 0
        was_at_bottom = True
        try:
            sb = self.dialogue_content.verticalScrollBar()
            prev_val = sb.value()
            was_at_bottom = prev_val >= sb.maximum() - 4
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("dialogue_ui 读取滚动位置失败: %s", e)
            sb = None

        self.dialogue_content.setHtml(html)

        if sb is not None:
            try:
                if getattr(self, '_scrollbar_dragging', False) or not was_at_bottom:
                    # 用户正在翻/已翻上去：原样保留他的视图位置
                    sb.setValue(min(prev_val, sb.maximum()))
                else:
                    # 本来就贴在底部：跟随新内容滚到底
                    sb.setValue(sb.maximum())
                self._last_scroll_max = sb.maximum()
            except Exception as e:  # 修复：原先静默吞噬
                _log.debug("dialogue_ui 恢复滚动位置失败: %s", e)

        # 光标覆盖层显隐（只切可见性，不重建文档）——抖动修复的关键
        self._update_cursor_overlay()

        # ============================================================
        # 动态高度：只在内容高度真正变化时才 resize（避免每帧 resize 导致文字抖动）
        # 拖拽中完全不 resize（避免拖不动）
        # ============================================================
        if not getattr(self, '_is_dragging', False):
            self._recalc_size_to_content_lazy()

    def _update_cursor_overlay(self):
        """依据"是否有前台消息"决定 ▼ 覆盖层显隐；闪烁相位由 _cursor_visible 自持。"""
        try:
            lbl = getattr(self, '_cursor_label', None)
            if lbl is None:
                return
            has_fg = bool(getattr(self, 'typing_text', ""))
            lbl.setVisible(has_fg and self._cursor_visible)
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)

    def _position_cursor_overlay(self):
        """把 ▼ 覆盖层贴到对话框右下角内侧（原作的位置），完全避开正文区域。"""
        try:
            lbl = getattr(self, '_cursor_label', None)
            if lbl is None:
                return
            # 原作里 ▼ 贴在框内右下；这里留出 32px 边框带 + 2px 余量
            margin_r = self.BOX_INSET - 18
            margin_b = self.BOX_INSET - 18
            # 用 self 的尺寸（窗口==frame，outer 布局 0 边距）：resizeEvent 触发时
            # self 的几何已更新，而子控件 frame 可能还没同步，故取 self 更稳。
            lbl.move(max(0, self.width() - margin_r - lbl.width()),
                     max(0, self.height() - margin_b - lbl.height()))
            lbl.raise_()
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)

    def resizeEvent(self, event):
        # 窗口尺寸变化时把 ▼ 覆盖层重新贴到右下角
        try:
            self._position_cursor_overlay()
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
        super().resizeEvent(event)

    def _recalc_size_to_content_lazy(self):
        """惰性重算：只在文档高度真正变化时才执行 resize/move。
        避免每帧 resize 导致文字抖动 + 对话框不可拖动。"""
        try:
            doc = self.dialogue_content.document()
            doc.setTextWidth(self.dialogue_content.viewport().width())
            content_h = int(doc.size().height())
            # 和上次记录的高度比较，没变就不 resize
            last_h = getattr(self, '_last_content_h', -1)
            if content_h == last_h:
                return
            self._last_content_h = content_h
            # 高度变了，才真正执行 resize
            self._recalc_size_to_content()
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)

    def _get_screen_rect(self):
        """统一取屏幕可用区域 (left, top, right, bottom)，优先Win32虚拟屏再Qt。"""
        try:
            import win32api
            vx = win32api.GetSystemMetrics(76)
            vy = win32api.GetSystemMetrics(77)
            vw = win32api.GetSystemMetrics(78)
            vh = win32api.GetSystemMetrics(79)
            return (vx, vy, vx + vw, vy + vh)
        except Exception:
            from PyQt5.QtWidgets import QApplication
            screen = QApplication.desktop().availableGeometry()
            return (screen.left(), screen.top(), screen.right(), screen.bottom())

    def _clamp_to_screen(self, geom):
        """把 QRect 夹到屏幕可见区域内，保证至少 80x60 可见。"""
        sl, st, sr, sb = self._get_screen_rect()
        x, y, w, h = geom.x(), geom.y(), geom.width(), geom.height()
        # 先夹右边界
        if x + w > sr:
            x = sr - w
        # 再夹左边界
        if x < sl:
            x = sl
        # 夹下边界
        if y + h > sb:
            y = sb - h
        # 夹上边界
        if y < st:
            y = st
        # 最后兜底：宽/高超过屏幕时至少露一个角
        if w > sr - sl:
            x = sl
        if h > sb - st:
            y = st
        from PyQt5.QtCore import QRect
        return QRect(x, y, w, h)

    def _input_bar_reserved(self):
        """输入栏是否要**占位**（高度计算用）。

        ★ 第52轮：不能直接问 `isVisible()` —— 对话框自身不可见时，
        Qt 对子控件的 `isVisible()` 恒为 False（父链未 show），于是常驻模式下
        窗口高度会漏算输入栏，输入框被挤没或框体忽高忽低。这里按**策略**回答。
        """
        if self.ALWAYS_SHOW_INPUT_BAR:
            return True
        try:
            return bool(self._input_bar.isVisible())
        except Exception:
            return False

    def _recalc_size_to_content(self):
        """根据 dialogue_content 文档实际高度，
        重新设置 dialogue_content 高度 + 整个对话框尺寸。
        带屏幕边界 clamp，任何情况下都不允许掉出屏幕外。
        """
        try:
            # QTextEdit 的 document 有真实像素高度（setHtml 之后就有值）
            doc = self.dialogue_content.document()
            doc.setTextWidth(self.dialogue_content.viewport().width())
            content_h = int(doc.size().height())
            # 夹在最小/最大之间，超出时 QTextEdit 会显示滚动条（VerticalScrollBarAsNeeded）
            clamped_h = max(self._min_dialogue_h, min(content_h + 8, self._max_dialogue_h))
            self.dialogue_content.setFixedHeight(clamped_h)

            # —— 根据输入框是否可见 + 内容高度，计算整个窗口的目标高度 ——
            frame_v_pad = 2 * self.BOX_INSET   # 原作框四周各 34px 内缩
            # ★ 第108轮：这三个以前是硬编码（18 / 4 / 84）—— UI 放大后它们必须
            #   一起放大，否则"框变大了但行高没变"，正文会被挤到边框带上。
            #   仍然从 `_ui_base` 基准派生，保证幂等。
            _b = self._ui_base if isinstance(getattr(self, '_ui_base', None), dict) else {}
            _s = float(getattr(self, '_ui_scale', 1.0)) or 1.0
            name_label_h = int(round(float(_b.get('name_label_h', 18)) * _s))
            right_spacing = int(round(float(_b.get('right_spacing', 4)) * _s))
            face_h = int(round(float(_b.get('face_size', 84)) * _s))
            body_h = name_label_h + right_spacing + clamped_h
            if self._input_bar_reserved():
                body_h += right_spacing + self._input_bar.sizeHint().height()
            right_col_h = max(face_h, body_h)
            target_h = frame_v_pad + right_col_h
            target_h = max(target_h, self.MIN_BOX_HEIGHT)
            target_w = self._base_width

            old_geom = self.geometry()
            # —— 计算目标几何：先按原策略算 (x,y)，再统一 screen-clamp ——
            from PyQt5.QtCore import QRect
            if getattr(self, '_user_moved', False):
                # 用户拖过：底边对齐，向上扩展
                new_x = old_geom.x()
                new_y = old_geom.y() + old_geom.height() - target_h
                target = QRect(new_x, new_y, target_w, target_h)
            else:
                # 未拖过：目标宽高先set，之后 _position_above_ralsei 会重新定位
                target = QRect(old_geom.x(), old_geom.y(), target_w, target_h)

            # 关键：如果算出来的 rect 掉出屏幕 → 强制 clamp
            safe = self._clamp_to_screen(target)
            # 如果 clamp 结果和原计算不一样（=真的出屏了），说明用户拖到屏幕边缘或屏幕
            # 已经 resize 了，此时清掉 _user_moved 并贴回默认底部位置（防止永久"卡出界"）
            if safe != target:
                if safe.x() != target.x() or safe.y() != target.y():
                    self._user_moved = False
            self.resize(safe.width(), safe.height())
            if getattr(self, '_user_moved', False):
                self.move(safe.x(), safe.y())
            elif self.isVisible():
                # 没拖过 + 当前可见 → 重新贴回屏幕底部居中
                self._position_above_ralsei()
                # 贴完再 clamp 一次兜底，防止 _position_above_ralsei 算错
                after = self.frameGeometry()
                safe_after = self._clamp_to_screen(after)
                if safe_after != after:
                    self.move(safe_after.x(), safe_after.y())
                    self.resize(safe_after.width(), safe_after.height())
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)

    def _start_typing(self, text):
        import html as _html
        # 新消息：取消之前的自动隐藏
        self._auto_hide_timer.stop()
        self.typing_timer.stop()
        self._streaming = False      # 非流式路径：整句已经在手上了
        self._stream_raw = ""
        self.typing_text = text
        self.typing_index = 0
        self.is_typing = True
        # ★★★ 第192轮：这一句**本身也是一页** —— 先落页，再决定什么时候开打。
        #   落页而不是"只放前台"的原因：旁白排在它前面时，那一页要能被单独翻到；
        #   不落页的话前台会把整段旁白顶掉（用户看不见"（叹了口气）"）。
        try:
            self._pages.append(
                f'<div style="color:#ffffff;line-height:1.45;">'
                f'{_html.escape(text)}</div>')
            self._typing_page = len(self._pages) - 1
            # ★ **不**写 `_history_html`：这一句还没"完成"，等 commit 再同步
            #   （`_sync_typing_page_into_history`）。
        except Exception as e:  # noqa: BLE001
            _log.debug("dialogue_ui 前台落页失败（退回叠加显示）: %s", e)
            self._typing_page = -1
        if self._typing_page > int(self._page_idx):
            # 前面还有没翻完的页（旁白）⇒ **先不打**，等游标走到它再开
            self.is_typing = False
            self.typing_timer.stop()
            self._refresh_display()
            self._arm_page_timer()
            return
        # 速度：默认 35ms/字，长文本 22ms/字
        speed = 35 if len(text) <= 60 else 22
        self.typing_timer.start(speed)
        # 立刻显示第0帧（只显示光标，历史+空当前）
        self._refresh_display()

    def _type_next_char(self):
        if self.typing_index < len(self.typing_text):
            ch = self.typing_text[self.typing_index]
            self.typing_index += 1
            self._refresh_display()
            # 打字声：每打一个字一声，但**空格与标点静音** —— 等价原作
            # scr_textsound() 里 getchar == " "/"!"/"."/","/... 时 play = 0 的判定。
            try:
                if _should_play_text_sound(ch):
                    sm = getattr(self.parent, 'sound_manager', None)
                    if sm is not None:
                        sm.play_typewriter()
            except Exception as e:  # 修复：原先静默吞噬
                _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
        else:
            # 流式（S8）还连着：这一批字打完了，但整条消息**还没收完** ——
            # 不能停表、也不能安排自动隐藏，否则"边收边打"会在第一个分片后就收摊。
            if getattr(self, '_streaming', False):
                self._refresh_display()
                return
            # 打字完成：停止计时，但不把消息并入历史（直到下一条消息到来）
            # 这样最后一条消息后能继续闪烁光标
            self.is_typing = False
            self.typing_timer.stop()
            self.typing_index = len(self.typing_text)
            self._refresh_display()
            # 打字完成 → 安排自动隐藏（输入中时延后）
            self._schedule_auto_hide()

    def stop_typing(self):
        """立即打完当前Ralsei消息（外部X键/点击打断用）。未在打字时noop。"""
        # 流式标记**无条件**清掉：用户已经要求"立刻显示全文"，就不能再让后续分片
        # 追加到这个已定格的文本后面（否则新分片会接在句尾继续往外冒字）。
        self._streaming = False
        self._stream_raw = ""
        if not self.is_typing:
            return
        # 把打字进度跳到末尾（补完剩余文字）
        self.is_typing = False
        self.typing_timer.stop()
        self.typing_index = len(self.typing_text)
        self._refresh_display()
        # 手动打断打字 → 安排自动隐藏（输入中时延后）
        self._schedule_auto_hide()

    # --------------------------------------------- 流式输出（S8）：边收边打

    def stream_delta(self, chunk):
        """接收本地 AI 的一段增量文本（**主线程**调用，来源见 main.py `_api_delta`）。

        - **首块到达**：把「……」思考占位换成真正的回复，打字机随即开动
          —— 首字延迟从"整句生成完"（实测热 0.9s / 冷 6.0s）降到 ~0.23s；
        - **后续块**：追加到待打队列尾部。打字机本来就是按
          `typing_text[:typing_index]` 逐字推进的，追加后它会自然往下继续打，
          **不需要重启** —— 所以视觉上是"字连续冒出来"，而不是"一段一段跳"；
        - `chunk is None`：**作废已显示的半句**（护栏判退 → 要重采样，
          旧句不能留在屏幕上，否则新句会接在旧句后面，像两句黏一起）。

        这里只做**前缀安全**的轻清洗（剥 markdown、截自问自答），保证屏幕不闪
        `**` / `主人：` 这类残渣；判退与截断的定论仍在收尾的 `_clean_ai_reply`。
        """
        if chunk is None:
            self._stream_reset()
            return
        if not isinstance(chunk, str) or not chunk:
            return
        try:
            if not getattr(self, '_streaming', False):
                self._stream_begin()
            self._stream_raw = (getattr(self, '_stream_raw', '') or '') + chunk
            clean = self._sanitize_stream(self._stream_raw)
            shown = self.typing_text or ''
            if clean.startswith(shown):
                # 正常情况：清洗结果 = "已显示内容 + 新增的字"，原地追加即可
                self.typing_text = shown + clean[len(shown):]
            else:
                # 极端情况（如 `主人：` 跨分片到达，前半段「主人」已经显示了）：
                # 前缀假设被打破 → 整段替换。宁可闪一下，也不能让屏幕留下错位内容。
                self.typing_text = clean
                self.typing_index = min(self.typing_index, len(clean))
            if not self.typing_timer.isActive():
                self.typing_timer.start(35 if len(self.typing_text) <= 60 else 22)
            self._refresh_display()
        except Exception as e:
            _log.debug("dialogue_ui 流式追加异常（已忽略）: %s", e)

    def _sanitize_stream(self, raw):
        """调 RalseiPet 上的共用清洗；取不到就原样返回（绝不因取不到而丢字）。"""
        try:
            fn = getattr(self.parent, '_sanitize_partial_reply', None)
            if callable(fn):
                return fn(raw)
        except Exception as e:
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
        return raw

    def _stream_begin(self):
        """首块到达：从"等待出字"切进"正在流式打字"。"""
        try:
            self._auto_hide_timer.stop()
        except Exception as e:
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
        # ★ 第75轮：首字到了 ⇒ 不再是"空等"（事件台词可以插了，见 main 的 `_event_ai_ready`）
        self._ai_pending = False
        # 思考占位只是"等待"提示，绝不能并进历史（与 add_dialogue 同款处理）
        if self.typing_text == self.AI_THINKING_PLACEHOLDER:
            self.typing_text = ""
            self.typing_index = 0
            self.is_typing = False
        self.stop_typing()
        self._commit_previous_ralsei_into_history()
        self._streaming = True
        self._stream_raw = ""
        self.typing_text = ""
        self.typing_index = 0
        self.is_typing = True
        self.typing_timer.start(35)
        self._refresh_display()

    def _stream_reset(self):
        """把流式期间已经显示出去的内容擦掉，回到"等待出字"态。

        护栏判退（车轱辘话）时要重采样一次，判退的那半句必须先消失 ——
        否则新句会接在旧句后面，看起来像两句话黏在一起。
        """
        self._streaming = False
        self._stream_raw = ""
        try:
            self.typing_timer.stop()
        except Exception as e:
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
        self.is_typing = False
        # 重采样还要再花 1~2 秒。恢复"等待"观感比留一片空白自然 ——
        # 但用户已裁定不要思考占位（第75轮）⇒ 关掉时就干净地留白。
        # ★ 无论显示什么，`_ai_pending` 都要保持 True（仍在等这次重采样）。
        self._ai_pending = True
        # ★★ 第75轮修：两档都必须**真的把半句擦掉**。
        #    初版把"擦掉"写进了 `if AI_THINKING_PLACEHOLDER_ENABLED:` 里面：
        #        if AI_THINKING_PLACEHOLDER_ENABLED:
        #            self.typing_text = self.AI_THINKING_PLACEHOLDER
        #    ⇒ 开关关掉时整段跳过，`typing_text` **原样保留那半句** ——
        #    判退重采样时屏幕上会变成"旧半句 + 新句"黏在一起，
        #    正是本函数 docstring 第一句要防的那件事（"看起来像两句话黏在一起"）。
        #    实测由 `s8_stream` 的 D14（`s3.stream_delta('我先陪着你')` →
        #    `stream_delta(None)`）抓到：`text='我先陪着你'` 未清 ——
        #    **这条不变量与"显示什么"无关，必须放在分支外面。**
        self.typing_text = (self.AI_THINKING_PLACEHOLDER
                            if AI_THINKING_PLACEHOLDER_ENABLED else "")
        self.typing_index = len(self.typing_text)
        try:
            if AI_THINKING_PLACEHOLDER_ENABLED:
                self.set_face("thinking")
        except Exception as e:
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
        self._refresh_display()

    def _finalize_stream(self, final_text):
        """收尾：把最终文本定格到前台（由 `add_dialogue(..., _streamed=True)` 调用）。

        流式期间显示的是"清洗过的增量"，收尾时 `_clean_ai_reply` 可能还做了更狠的
        处理（超长截断、去包裹引号）。于是两种情况：
          - **一致** → 不打断打字机，让它自然把最后几个字打完（视觉最连续）
          - **不一致** → 直接定格成最终文本，避免"打完了又突然改字"
        """
        self._streaming = False
        self._stream_raw = ""
        shown = self.typing_text or ''
        if shown == final_text:
            if not self.is_typing:
                # 打字机已经停了（例如用户点击打断了）→ 手动补一次收尾
                self._schedule_auto_hide()
            return
        try:
            self.typing_timer.stop()
        except Exception as e:
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
        self.is_typing = False
        self.typing_text = final_text
        self.typing_index = len(final_text)
        self._refresh_display()
        self._schedule_auto_hide()

    # ----------------------------------------------------- auto-hide helpers

    @staticmethod
    def _should_send_on_enter(event):
        """单一判定：仅当按下 Enter/Return 且未按住 Shift/Ctrl 时，才发送消息。"""
        from PyQt5.QtCore import Qt
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if event.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier):
                return False
            return True
        return False

    def _is_user_inputting(self):
        """用户是否正在输入：输入框有焦点 或 输入框有内容。"""
        try:
            if self.input_field.hasFocus():
                return True
            if self.input_field.toPlainText().strip():
                return True
        except Exception:
            return False
        return False

    def _mouse_on_input(self, global_pos=None):
        """鼠标是不是正压在输入栏上（按用户的说法：这种时候**不允许**消失）。

        用光标全局坐标判断而不是 `underMouse()`：后者在鼠标悬停于输入栏的
        **子控件**（发送按钮、输入框边缘）时为 False，会漏判。
        `global_pos` 只是给测试留的注入点，正常调用不传。
        """
        try:
            bar = getattr(self, '_input_bar', None)
            if bar is None or not bar.isVisible():
                return False
            if global_pos is None:
                from PyQt5.QtGui import QCursor
                global_pos = QCursor.pos()
            return bar.rect().contains(bar.mapFromGlobal(global_pos))
        except Exception:
            return False

    def _auto_hide_blocked(self):
        """当前是否不允许自动隐藏（"有动静"的三种情形）。"""
        if self._is_user_inputting():
            return True          # 光标在输入框 / 已经打了字
        if self._mouse_on_input():
            return True          # 鼠标压在输入栏上
        if getattr(self, '_ai_inflight', False):
            return True          # 模型正在思考，等它回完再谈隐藏
        return False

    def _schedule_auto_hide(self, *_args):
        """触发一次倒计时检查（AUTO_HIDE_MS = 20 秒无输入才隐藏）。

        注意带 `*_args`：它同时被 `input_field.textChanged` 连过来，
        那时会带一个字符串参数，不接住会 TypeError。
        """
        try:
            self._auto_hide_timer.start(int(self.AUTO_HIDE_MS))
        except Exception as e:
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)

    def _try_auto_hide(self):
        """_auto_hide_timer 到点：有动静就 1 秒后再查，否则淡出隐藏。"""
        if self._auto_hide_blocked():
            self._auto_hide_timer.start(int(self.AUTO_HIDE_RECHECK_MS))
            return
        self.hide_dialogue()

    def eventFilter(self, obj, event):
        """统一拦截：输入框回车发送 / Shift+Enter 换行；全局 X 键跳过打字。
        X 键跳过仅在"正在打字 且 输入框未聚焦"时触发，避免影响用户在输入框里打字。
        另外转发主容器 frame 上的鼠标事件给对话框自身，实现"点哪都能拖动"。"""
        # 主容器 frame 的鼠标事件 → 转发给对话框拖动逻辑（避免事件被子控件吞掉）
        if obj is self._frame:
            if event.type() == event.MouseButtonPress:
                self.mousePressEvent(event)
                return True
            elif event.type() == event.MouseMove:
                self.mouseMoveEvent(event)
                return True
            elif event.type() == event.MouseButtonRelease:
                self.mouseReleaseEvent(event)
                return True
        if event.type() == event.KeyPress:
            # 全局 X 键跳过对话（不打字音效，直接显示完整文本）
            if event.key() == Qt.Key_X and self.is_typing and not self._is_user_inputting():
                self.stop_typing()
                return True
            # 输入框：回车发送 / Shift+Enter 换行
            if obj is self.input_field and self._should_send_on_enter(event):
                # ★★★ 第192轮：输入框**为空**时回车 = 翻页（原作按 Z 推进的同义）。
                #   原来空回车什么都不做（`send_message` 开头 `if not user_input: return`），
                #   现在把它接到推进上：不产生任何副作用，只是"下一页"。
                #   ★ 正在打字时先跳过打字（与单击同一口径），不直接翻页。
                if not self.input_field.toPlainText().strip():
                    if self.is_typing:
                        self.stop_typing()
                    else:
                        self.advance_page()
                    return True
                self.send_message()
                return True
        return super().eventFilter(obj, event)

    def _blink_cursor(self):
        self._cursor_visible = not self._cursor_visible
        # 只切换独立覆盖层的显隐：不再 setHtml → 不再引起正文重排/高度抖动/滚动重置
        self._update_cursor_overlay()

    # ------------------------------------------------------------------ show
    def show_dialogue(self, message=None, face_type=None):
        # 不再每次重置位置：用户拖过后保持用户放置位置
        # 仅在未被拖过时定位到屏幕正下方居中
        if message:
            # ★★★ 第190轮：**台词里的括号动作优先**（用户：「括号里的内容也就是表情
            #   和动作，用人物动画和表情头像表示」）。
            #   ★★ 第190轮续：括号的**取用与分流**统一挪进 `add_dialogue` ——
            #     因为 Ralsei 的带括号回复（事件台词 / AI 回复）实际走的是
            #     `add_dialogue(...)` + `show_dialogue()`（无参），**不经过这里**；
            #     而"哪条括号能换表情、哪条要当旁白"只有到那一层才判得准。
            #     这里只做**看**（peek），不抢状态：没有括号才退回"按当前心情"。
            if face_type is None:
                _peek = getattr(self.parent, 'peek_pending_paren_acts', None)
                _has_acts = False
                if callable(_peek):
                    try:
                        _has_acts = bool(_peek() or [])
                    except Exception as e:  # noqa: BLE001
                        _log.debug("dialogue_ui peek 括号失败: %s", e)
                        _has_acts = False
                if not _has_acts:
                    # 如果未指定表情，尝试使用当前情绪对应的表情
                    try:
                        current_emotion, emotion_value = \
                            self.parent.emotion_system.get_current_emotion()
                        intensity = abs(emotion_value)
                        face_type = self.parent.emotion_system.get_face_for_emotion(
                            current_emotion, intensity)
                    except Exception:
                        face_type = "normal"
            self.add_dialogue("ralsei", message, face_type)
        self.show()
        # show 之后再定位：_position_above_ralsei 在不可见时会提前 return，
        # 必须在 show() 之后调用，否则对话框会在旧位置闪一下再被 follow_timer 拉回
        self._position_above_ralsei()
        # 取消之前的自动隐藏（重新 show 时不立即消失），并重新起一次 20 秒倒计时
        # （第九轮：无输入 20s 就收起；打字过程中 _start_typing 还会再重置一次，
        #  所以真正开始计时的时刻是"这句话打完/显示完"之后）
        self._auto_hide_timer.stop()
        self._schedule_auto_hide()
        # 修复：淡入前停掉并断开旧动画——hide 时创建的 fade-out 把 finished→self.hide
        # 挂在旧动画对象上，若淡出未结束就 show，旧回调会在淡入完成后把刚显示的窗口
        # 再次隐藏（对话框"弹出后立即消失"）。
        #
        # 修复（打字机）：这里原来还无条件调用 stop_typing()，而 stop_typing 的语义是
        # "立刻把当前这句话补完"。main.py 里 150+ 处写法都是
        #     add_dialogue(...)  # 启动打字机
        #     show_dialogue()    # ← 立刻把它补完
        # 于是逐字打字效果 100% 失效：台词瞬间整段出现、打字音效 play_typewriter 从不播放。
        # show_dialogue 只负责"把窗口显示出来"，不应该打断正在进行的打字；
        # 真正需要打断的场景（隐藏对话框、新消息到来）已分别在 hide_dialogue / add_dialogue 处理。
        _old = getattr(self, '_fade_anim', None)
        if _old is not None:
            try:
                _old.stop()
                _old.finished.disconnect()
            except Exception as e:  # 修复：原先静默吞噬
                _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
        # 淡入（存到 self._fade_anim 防止被 GC）
        self._fade_anim = QPropertyAnimation(self, b"windowOpacity")
        self._fade_anim.setDuration(320)
        self._fade_anim.setStartValue(0.0)
        self._fade_anim.setEndValue(0.98)
        self._fade_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._fade_anim.start()

    def hide_dialogue(self):
        self._auto_hide_timer.stop()
        # ★ 第192轮：收起时停掉翻页计时（对话框都看不见了，不该再自己翻页）
        try:
            self._page_timer.stop()
        except Exception as e:  # noqa: BLE001
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
        # 修复：隐藏时停打字机 + 断开旧动画（见 show_dialogue 注释）
        try:
            self.stop_typing()
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
        _old = getattr(self, '_fade_anim', None)
        if _old is not None:
            try:
                _old.stop()
                _old.finished.disconnect()
            except Exception as e:  # 修复：原先静默吞噬
                _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
        # 淡出（存到 self._fade_anim 防止被 GC）
        self._fade_anim = QPropertyAnimation(self, b"windowOpacity")
        self._fade_anim.setDuration(260)
        self._fade_anim.setStartValue(self.windowOpacity())
        self._fade_anim.setEndValue(0.0)
        self._fade_anim.setEasingCurve(QEasingCurve.InQuad)
        self._fade_anim.finished.connect(self.hide)
        self._fade_anim.start()

    def _position_above_ralsei(self):
        """对话框定位：用户拖过后保持用户位置，否则定位到屏幕正下方居中。"""
        # 用户拖过一次后永远不再自动定位，保持用户放的位置（不管可见与否）
        if getattr(self, '_user_moved', False):
            return
        # 不可见时不做 move，防止隐藏期间把几何改回屏幕底部导致下次显示"被重置"
        if not self.isVisible():
            return
        try:
            dw = self.width()
            dh = self.height()

            # 获取屏幕可用区域
            try:
                import win32api
                vx = win32api.GetSystemMetrics(76)
                vy = win32api.GetSystemMetrics(77)
                vw = win32api.GetSystemMetrics(78)
                vh = win32api.GetSystemMetrics(79)
                left, top, right, bottom = vx, vy, vx + vw, vy + vh
            except Exception:
                from PyQt5.QtWidgets import QApplication
                screen = QApplication.desktop().availableGeometry()
                left, top, right, bottom = screen.left(), screen.top(), screen.right(), screen.bottom()

            # ★ 203轮：优先贴宠物头顶（拿得到宠物矩形时），否则退回屏幕底部居中。
            #   宠物本体是 42×82 量级的小窗，长文本对话框贴屏幕底部会与它重叠，
            #   改贴它头顶上方即可让出空间。
            pet_geom = None
            try:
                _pet = getattr(self, 'parent', None)
                if _pet is not None:
                    _pg = _pet.frameGeometry()
                    if _pet.isVisible() and _pg.width() > 0 and _pg.height() > 0:
                        pet_geom = _pg
            except Exception:
                pet_geom = None

            if pet_geom is not None:
                center_x = pet_geom.center().x() - dw // 2
                bottom_y = pet_geom.top() - 4 - dh
            else:
                # 拿不到宠物矩形：保持原「水平居中，垂直贴底」
                center_x = (left + right) // 2 - dw // 2
                bottom_y = bottom - dh - 4
            # 水平 clamp：不出屏幕（对话框可能比宠物上方可容纳空间更宽）
            center_x = max(left, min(center_x, right - dw))
            # 修复：_follow_timer 每 100ms 调用本函数，位置没变时不要重复 move
            # （重复 move 会持续触发窗口移动事件，浪费 CPU 且可能引起轻微抖动）
            if (center_x, bottom_y) != getattr(self, '_last_anchor_pos', None):
                self._last_anchor_pos = (center_x, bottom_y)
                self.move(center_x, bottom_y)
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)

    # ---------------------------------------------------------------- NPC 定向对话
    def _send_npc_message(self, npc_id, rest):
        """★ 第55轮：把一句「@某人 内容」交给那个 NPC（走**他自己的** system 与记忆）。

        与 Ralsei 那条链路的每一处差别，都是为了让"别人的话"不留进 Ralsei 身上：
          · 回显走 `add_npc_addressed`（**不写** Ralsei 的对话历史 / 话题锚）；
          · 请求走 `parent.npc_speak(...)`（system = 那个人的人设 + 他自己的记忆）；
          · **不开流式** —— 流式分片会打到 Ralsei 的显示位（那样看起来像他在说）；
          · 模型不可用 / 那个人没装设定 ⇒ **明确沉默**，
            **绝不**退回 Ralsei 的规则对话（那才是把身份搞混）。
        """
        label = npc_id
        try:
            _fn = getattr(self.parent, 'npc_label', None)
            if callable(_fn):
                label = _fn(npc_id) or npc_id
        except Exception as e:
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
            label = npc_id
        text = (rest or '').strip() if isinstance(rest, str) else ''
        self.add_npc_addressed(label, text or '（叫了一声）')
        try:
            if not self.isVisible():
                self.show()
            self._position_above_ralsei()
        except Exception as e:
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
        if not text:
            # 只叫了一声、没说话 ⇒ **不发请求**（把空话喂给模型只会得到一段空转）
            _log.info('只点了名没说话（%s）⇒ 不发起请求', npc_id)
            return False
        speak = getattr(self.parent, 'npc_speak', None)
        if not callable(speak):
            return False
        # 世代号：与 Ralsei 那条链路共用同一个 `_ai_seq` —— 同一时刻只允许一个
        # 请求往这个框里写字（用户已经问了别的，旧回复就不该再显示）。
        self._ai_seq = getattr(self, '_ai_seq', 0) + 1
        req_seq = self._ai_seq
        self._ai_inflight = True
        try:
            self._ai_thinking_on()
        except Exception as e:
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)

        def _on_reply(reply_text):
            if req_seq != getattr(self, '_ai_seq', 0):
                return
            self._ai_inflight = False
            try:
                self._ai_thinking_off()
            except Exception as e:
                _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
            if reply_text:
                # ★ 190 轮：把 npc_id 一起传下去 —— 这是"贴谁的脸"的依据
                self.add_npc_line(label, reply_text, char_id=npc_id)
                if not self.isVisible():
                    try:
                        self.show()
                        self._position_above_ralsei()
                    except Exception as e:
                        _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
            else:
                _log.info('%s 这一句没有回应（模型不可用 / 没装设定）', npc_id)

        try:
            return bool(speak(npc_id, text, _on_reply, None))
        except Exception as e:
            _log.debug('[NPC对话] 发起失败: %s', e)
            self._ai_inflight = False
            try:
                self._ai_thinking_off()
            except Exception as e2:
                _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e2)
            return False

    # ---------------------------------------------------------------- input
    def send_message(self):
        user_input = self.input_field.toPlainText().strip()
        if not user_input:
            return
        self.input_field.clear()

        # ★ 203轮：清空后重置输入法预编辑缓冲。中文输入法（拼音）的组合串
        #   不随 QTextEdit.clear() 清掉，会在下一拍被 IME 重新 commit 回来，
        #   表象就是「发完字还在/又冒出来」。
        try:
            from PyQt5.QtGui import QGuiApplication
            QGuiApplication.inputMethod().reset()
        except Exception:
            pass

        # —— "训练"钩子：从对话里记住主人的名字/喜好（显式自述，非被动追踪）——
        self._learn_from_user_input(user_input)

        # —— 若上一个本地 AI 对话仍在思考：作废它（seq 递增 + inflight 复位）。
        #    用户已输入新消息，旧模型的迟到回复不应再显示，避免乱序/串话。
        #    （思考占位文本随后会被 add_dialogue("user") 的占位拦截丢弃，不入历史）
        if getattr(self, '_ai_inflight', False):
            self._ai_seq = getattr(self, '_ai_seq', 0) + 1
            self._ai_inflight = False

        # ★ 第55轮：`@某人 内容` = **定向对话**（这是"对别人说"，不是"对 Ralsei 说"）。
        #   位置有两处讲究：
        #     ① 必须在下面 `add_dialogue("user", …)` **之前** —— 那句会写进 Ralsei 的
        #        对话历史与话题锚，而"你对苏西说的话"不该被 Ralsei 记住（串味）；
        #     ② 必须在 `handle_chat_commands` **之前** —— 否则点名后面的字可能被
        #        关键词指令误命中（本项目踩过"退出游戏被闲聊指令截获"）。
        _addr = None
        try:
            _addr_fn = getattr(self.parent, 'npc_address', None)
            if callable(_addr_fn):
                _addr = _addr_fn(user_input)
        except Exception as e:
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
            _addr = None
        if _addr is not None:
            self._send_npc_message(_addr[0], _addr[1])
            return

        # —— 用户消息回显：把自己说的话显示在对话框里（灰色 YOU 前缀），不经过打字机
        self.add_dialogue("user", user_input, "normal")

        # ★ 第52轮：输入栏常驻后**不再收起**（用户要"预留出来"，发完一句还要接着打）
        if not self.ALWAYS_SHOW_INPUT_BAR:
            self._input_bar.hide()
        self._recalc_size_to_content()

        # ★ 第114轮：**派发意图**（「让 X 去 Y 办事」）—— 位置有三处讲究：
        #   ① 在**点名之后** —— 点名是"对某人说话"，与"派人办事"是两回事，
        #      而且 `parse_address` 只认 `@名字` / `名字：`，两不相干；
        #   ② 在 `add_dialogue("user", …)` **之后** —— 用户说的这句要照常回显；
        #   ③ 在 `handle_chat_commands` **之前** —— 否则「请苏西去…」可能被
        #      某个闲聊关键词指令先截获（本项目踩过"退出游戏被闲聊指令截获"）。
        #   返回 `False` ⇒ 压根没这回事，一切照旧（**零行为变化**）。
        try:
            _errand_fn = getattr(self.parent, 'handle_errand_command', None)
            if callable(_errand_fn) and _errand_fn(user_input):
                return
        except Exception as e:
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)

        # 先检查聊天指令
        cmd = self.handle_chat_commands(user_input)
        if cmd:
            reply, face = cmd
            self.add_dialogue("ralsei", reply, face)
            return

        # 游戏输入
        if self.parent.handle_game_input(user_input):
            return

        # 文件操作
        if self.handle_file_commands(user_input):
            return

        # 正常对话
        # 修复/扩展：API 启用（本地 Ollama Ralsei / OpenAI 兼容）时优先把这句话交给
        # 本地模型回答（更贴角色）；请求失败/未启用则回退内置规则 dialogue_system。
        def _rule_reply():
            response = self.parent.dialogue_system.generate_response(
                user_input, self.parent.emotion_system)
            try:
                current_emotion, emotion_value = \
                    self.parent.emotion_system.get_current_emotion()
                intensity = abs(emotion_value)
                face_type = self.parent.emotion_system.get_face_for_emotion(
                    current_emotion, intensity)
            except Exception:
                face_type = "normal"
            self.add_dialogue("ralsei", response, face_type)

        use_ai = (getattr(self.parent, 'api_enabled', False)
                  and hasattr(self.parent, 'chat_with_ai'))
        if use_ai:
            # 本地模型推理通常要几秒：先显示"…"占位，回复到了再打字机显示。
            # 并发保护：每次发起请求 seq+1，回调里校验 seq，过期请求直接丢弃。
            self._ai_seq = getattr(self, '_ai_seq', 0) + 1
            req_seq = self._ai_seq
            self._ai_inflight = True
            try:
                self._ai_thinking_on()
            except Exception as e:  # 修复：原先静默吞噬
                _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)

            def _on_ai_reply(reply_text):
                if req_seq != getattr(self, '_ai_seq', 0):
                    return  # 已被更新的请求作废，忽略迟到回复
                self._ai_inflight = False
                # 流式（S8）期间前台**已经显示着**这条回复了 —— 这时不能调
                # `_ai_thinking_off`（它会把 typing_text 清空，于是已显示的内容
                # 一闪而逝、再从第 0 字重打一遍）。非流式路径照旧，先把"……"收掉。
                streamed = bool(getattr(self, '_streaming', False))
                if not streamed:
                    try:
                        self._ai_thinking_off()
                    except Exception as e:  # 修复：原先静默吞噬
                        _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
                if reply_text:
                    try:
                        current_emotion, emotion_value = \
                            self.parent.emotion_system.get_current_emotion()
                        face_type = self.parent.emotion_system.get_face_for_emotion(
                            current_emotion, abs(emotion_value))
                    except Exception:
                        face_type = "normal"
                    # _streamed=streamed：流式走"定格"，非流式走"从头打字机"
                    self.add_dialogue("ralsei", reply_text, face_type,
                                      _streamed=streamed)
                    # 模型推理可能耗时较长，等待期间对话框也许已被自动隐藏：
                    # 回复到达时若不可见则重新显示并贴回宠物上方。
                    if not self.isVisible():
                        try:
                            self.show()
                            self._position_above_ralsei()
                        except Exception as e:  # 修复：原先静默吞噬
                            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
                else:
                    # 模型不可用（或流式被判退、重采样也没救回来）→ 回退规则对话。
                    # 流式路径下屏幕上还留着被判退的半句，必须先擦干净再接规则台词。
                    if streamed:
                        try:
                            self._stream_reset()
                        except Exception as e:  # 修复：原先静默吞噬
                            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
                    # ★★ 第75轮：这条回退**必须在 INFO 级留痕**。
                    #   用户反馈「他还是有一堆内置对话」—— 逐环取证后的真相是：
                    #   内置池只在"模型这一句没答出来"时才跑，而**每一次回落都无声无息**，
                    #   于是"模型老在失败"这件事在日志里完全看不见（09-27/09-28 日志实测
                    #   零条相关记录），用户只能看到罐头话、查不出为什么。
                    #   这条日志是诊断这种故障的**唯一入口**，不许降级成 debug。
                    _log.warning('本地模型这一句没有可用回复 ⇒ 回落内置规则池'
                                 '（用户会看到罐头台词；连续出现请查模型/Ollama）')
                    _rule_reply()

            # 流式（S8）：把分片交给打字机。这个回调在**主线程**被调用
            # （工作线程发出 → main.py 用 _api_delta 信号排到主线程再转发），
            # 所以这里直接碰 UI 是安全的。世代号校验沿用 req_seq：
            # 用户已经问了新问题时，旧请求的分片不该再往对话框里写字。
            def _on_ai_delta(chunk):
                if req_seq != getattr(self, '_ai_seq', 0):
                    return  # 已被更新的请求作废，忽略迟到分片
                self.stream_delta(chunk)

            try:
                self.parent.chat_with_ai(user_input, _on_ai_reply, _on_ai_delta)
                return
            except Exception as e:
                # ★★ 第75轮：同上 —— 这条是"为什么退回内置池"的第二个入口，
                #   必须 INFO 以上留痕（原来只有 debug，等于把故障埋在噪音底下）。
                _log.warning('本地AI 调用失败 ⇒ 回落内置规则池: %s', e)
                self._ai_inflight = False
                try:
                    self._ai_thinking_off()
                except Exception as e:  # 修复：原先静默吞噬
                    _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
            return
        # ★★ 第75轮：第三个回退入口（走到这里 ⇒ `use_ai` 为假：api_enabled 关着
        #   或主对象根本没有 `chat_with_ai`）—— 整条 AI 链路没跑。
        #   同前，留痕到 INFO 以上，否则"开关没开 / 客户端没建起来"这种
        #   全链路失效的情形在日志里完全不可见。
        _log.warning('未走本地 AI 链路（api_enabled 关 / 无 chat_with_ai）⇒ 回落内置规则池')
        _rule_reply()

    def _learn_from_user_input(self, user_input):
        """从对话中学习主人的信息（显式自述才记，不做被动追踪）。

        - “我叫/我是 XX” → 记住名字（user_name）
        - “我喜欢/我很喜欢 XX” → 记住兴趣（interest_XX，累计权重）
        - “我讨厌/我不喜欢 XX” → 记住反感（dislike_XX）
        记忆写入 memory.json，之后本地 AI 的上下文会带上这些偏好，
        让 Ralsei 越聊越了解主人（这是"训练"最朴素的形式）。
        """
        try:
            parent = self.parent
            ms = getattr(parent, 'memory_system', None)
            if ms is None or not callable(getattr(ms, 'learn_user_preference', None)):
                return
            import re as _re
            s = str(user_input).strip()
            if not s:
                return
            # 名字：我(叫|是)XX（1~8 个中文字符或字母数字）
            m = _re.search(r'我(?:叫|是)([\u4e00-\u9fa5A-Za-z0-9]{1,8})', s)
            if m:
                _name = m.group(1).strip()
                if _name and _name not in ('Ralsei', 'ralsei'):
                    ms.learn_user_preference('user_name', _name)
            # 喜欢：我(很/特别/超)?喜欢XX
            m = _re.search(r'我(?:很|特别|超|最)?喜欢([\u4e00-\u9fa5A-Za-z0-9]{1,12})', s)
            if m:
                _topic = m.group(1).strip()
                if _topic and not _topic.endswith(('吗', '呢', '呀', '吧')):
                    _cur = 0.0
                    try:
                        _cur = float(ms.get_user_preference(f'interest_{_topic}', 0.0))
                    except (TypeError, ValueError):
                        _cur = 0.0
                    ms.learn_user_preference(f'interest_{_topic}', _cur + 1.0)
            # 讨厌：我(不|很)?(喜欢|讨厌|反感)XX
            m = _re.search(r'我(?:不|很)?(?:喜欢|讨厌|反感)([\u4e00-\u9fa5A-Za-z0-9]{1,12})', s)
            if m:
                _topic = m.group(1).strip()
                if _topic and not _topic.endswith(('吗', '呢', '呀', '吧')):
                    _cur = 0.0
                    try:
                        _cur = float(ms.get_user_preference(f'dislike_{_topic}', 0.0))
                    except (TypeError, ValueError):
                        _cur = 0.0
                    ms.learn_user_preference(f'dislike_{_topic}', _cur + 1.0)
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)

    # ---------------- 本地 AI 思考占位（等待回复时像在停顿组织语言） ----------------
    def _ai_thinking_on(self):
        # 思考期间取消自动隐藏：本地模型推理常需数秒~十几秒，
        # 不能让对话框在等待回复时自己淡出。
        try:
            self._auto_hide_timer.stop()
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
        try:
            self.stop_typing()
            self._commit_previous_ralsei_into_history()
            # ★ 第52轮：事件链路（speak_event）也会走这里 —— 隔了一会儿的
            #   独立开口要判成新一轮，把上一轮让出去（放在 commit 之后）。
            self._maybe_break_turn(self._current_turn_gap())
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
        # 显示 Ralsei 式省略号 + 思考表情（不写"正在想怎么回答你"这类暴露文字）
        self._streaming = False      # 新一轮请求开始：清掉上一轮的流式状态
        self._stream_raw = ""
        # ★ 第75轮：显式标记"正在等回复"（与占位串解耦，见 __init__ 里的说明）
        self._ai_pending = True
        _ph_on = AI_THINKING_PLACEHOLDER_ENABLED
        if _ph_on:
            self.typing_text = self.AI_THINKING_PLACEHOLDER
            self.typing_index = len(self.typing_text)
        else:
            # 用户裁定：不要思考占位、不要 thinking 脸 —— 保持现状等出字就好。
            # 清空前台（而不是留着上一条），这样"新一轮开始"在显示上是干净的；
            # 自动隐藏仍然被停住（上面 `_auto_hide_timer.stop()`），框子不会自己消失。
            self.typing_text = ""
            self.typing_index = 0
        self.is_typing = False
        if _ph_on:
            try:
                self.set_face("thinking")
            except Exception as e:  # 修复：原先静默吞噬
                _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
        self._refresh_display()

    def _ai_thinking_off(self):
        self._streaming = False
        self._stream_raw = ""
        self._ai_pending = False     # ★ 第75轮：等待结束
        self.typing_text = ""
        self.typing_index = 0
        self.is_typing = False
        # 表情留给下一条 add_dialogue 按情绪设置（这里不抢）
        self._refresh_display()

    def mousePressEvent(self, event):
        # 记录拖动起点（点击展开输入框延迟到 mouseReleaseEvent 的单击判定——
        # 修复：原来一按鼠标就展开输入框并重算窗口大小，拖动时窗口尺寸变化、
        # 位置被重算，导致对话框"拖不动"）
        if event.button() == Qt.LeftButton:
            # 点一下对话框 = 有动静：20 秒自动隐藏倒计时重新开始
            # （只重置"隐藏倒计时"，不动 _last_activity —— 后者表示"真的在聊天"，
            #   供 10 分钟自主开口闸门判断有没有打断进行中的对话）
            self._schedule_auto_hide()
            self.drag_position = event.globalPos() - self.frameGeometry().topLeft()
            self._is_dragging = False
            # 记录按下时的全局坐标，用于在 mouseMoveEvent 中判断是否真正移动了足够距离
            self._drag_press_global = event.globalPos()
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() == Qt.LeftButton and not self.drag_position.isNull():
            # 只有真正移动超过 3 像素才标记为拖拽（区分单击 vs 拖动）
            # 否则点击时的轻微抖动会被误判为拖拽，导致 click-to-skip-typing 失效
            press = getattr(self, '_drag_press_global', None)
            if press is not None:
                moved = (event.globalPos() - press).manhattanLength()
                if moved < 3:
                    return  # 移动量不足，仍视为点击，不进入拖拽
            self._is_dragging = True
            # 【修复】clamp 到屏幕边界，防止拖出屏幕
            new_pos = event.globalPos() - self.drag_position
            clamped = self._clamp_to_screen(
                QRect(new_pos.x(), new_pos.y(), self.width(), self.height()))
            self.move(clamped.x(), clamped.y())
            event.accept()

    def mouseReleaseEvent(self, event):
        was_dragging = self._is_dragging
        self._is_dragging = False
        self.drag_position = QPoint()
        # 清掉按下起点，避免残留坐标影响下一次交互判定
        self._drag_press_global = None
        # 用户拖过一次就记住：之后 _follow_timer 不再强制定位到正下方
        if was_dragging:
            self._user_moved = True
        # 单击（没拖动）→ 让用户能立刻说话；若正在打字则跳过打字显示完整文本
        if not was_dragging:
            if self.is_typing:
                # 打字中单击 = "跳过"（原作按键推进的同义），优先于聚焦输入框
                self.stop_typing()
            elif self.advance_page():
                # ★★★ 第192轮：还有下一页 ⇒ 单击 = **翻页**（原作按 Z 推进的同义）。
                #   放在"聚焦输入框"之前：翻页比把光标扔进输入框更符合那一刻的意图，
                #   而且翻完之后再点一下仍然能落到输入框。
                #   ★ 只有真的翻成功了才 return —— 没积压时行为与改动前**完全一致**。
                pass
            elif self.ALWAYS_SHOW_INPUT_BAR:
                # ★ 第52轮：输入栏常驻 → 不再需要"单击展开"，直接把光标送进去
                self.input_field.setFocus()
            elif not self._input_bar.isVisible():
                self._input_bar.show()
                self._recalc_size_to_content()
                self.input_field.setFocus()
        event.accept() if was_dragging else super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        # 双击 → 切换输入框显示
        # ★ 第52轮：常驻模式下**不允许收起**（用户要"预留出来输入框"），
        #   双击只把光标送进输入框；只有旧折叠模式才保留开关语义。
        if self.ALWAYS_SHOW_INPUT_BAR:
            self.input_field.setFocus()
            return
        if self._input_bar.isVisible():
            self._input_bar.hide()
            self._recalc_size_to_content()
        else:
            self._input_bar.show()
            self._recalc_size_to_content()
            self.input_field.setFocus()

    # ------------------------------------------------------------- commands
    def handle_chat_commands(self, user_input):
        """返回 (reply, face_type)，让调用方统一 add_dialogue。没命中返回 None。"""
        low = user_input.lower().strip()
        raw = user_input.strip()

        # ===== 修复：游戏进行中，退出指令不能被闲聊指令截获 =====
        # 本方法在 send_message 里先于 handle_game_input 执行，而下面有一组
        # ("游戏", ...) 关键词指令。于是正在玩石头剪刀布/猜数字时输入"退出游戏"，
        # 会命中"游戏"关键词并直接 return，返回一句与游戏状态矛盾的闲聊
        # （"我最喜欢玩游戏了！想玩什么呢？"），游戏永远退不出去。
        # 这里把退出类指令放行给游戏状态机处理。
        try:
            _playing = bool(getattr(self.parent, 'game_state', {}).get('is_playing'))
        except Exception:
            _playing = False
        if _playing and any(w in raw for w in ("退出游戏", "结束游戏", "退出", "不玩了", "不玩", "算了")):
            return None

        # —— 工具函数：获取当前状态信息 ——
        def _get_status_text():
            try:
                e_sys = self.parent.emotion_system
                # 修复：主对象属性名是 energy_hunger，不是 energy_hunger_system——
                # 原代码永远取到 None，状态查询从不显示精力/饥饿。
                eh_sys = getattr(self.parent, 'energy_hunger', None)
                cur_emo, emo_val = e_sys.get_current_emotion()
                parts = [f"当前情绪：{cur_emo}（强度 {int(abs(emo_val))}）"]
                if eh_sys is not None:
                    parts.append(f"精力：{int(eh_sys.energy)}/100")
                    parts.append(f"饥饿：{int(eh_sys.hunger)}/100")
                w_sys = getattr(self.parent, 'weather_system', None)
                if w_sys is not None:
                    w = w_sys.get_current_weather()
                    parts.append(f"天气：{w}")
                return "  ".join(parts)
            except Exception:
                return "暂时读不到状态..."

        # —— 按优先级排序的指令表：更精确的关键词放前面 ——
        cmds = [
            # ———————— 系统控制 ————————
            ("你去睡觉吧", (lambda: [
                self.parent.enter_sleep_mode(),
                self.parent.emotion_system.add_emotion("sleepy", 40)],
                "嗯... 好困，我去睡一会儿，zZZ...", "sleepy")),
            ("睡觉", (lambda: [
                self.parent.enter_sleep_mode(),
                self.parent.emotion_system.add_emotion("sleepy", 40)],
                "嗯... 好困，我去睡一会儿，zZZ...", "sleepy")),
            ("休眠", (lambda: [
                self.parent.enter_sleep_mode(),
                self.parent.emotion_system.add_emotion("sleepy", 40)],
                "好的~ 我休息一下，有事叫我！", "sleepy")),
            ("暂停", (lambda: [
                self.parent.enter_sleep_mode(),
                self.parent.emotion_system.add_emotion("calm", 30)],
                "好的，我先暂停活动~", "peaceful")),
            ("醒醒", (lambda: [
                self.parent.wake_up() if hasattr(self.parent, 'wake_up') else None,
                self.parent.emotion_system.add_emotion("happy", 30)],
                "啊~ 睡醒了！精神满满！", "happy")),
            ("醒来", (lambda: [
                self.parent.wake_up() if hasattr(self.parent, 'wake_up') else None,
                self.parent.emotion_system.add_emotion("happy", 30)],
                "啊~ 睡醒了！精神满满！", "happy")),

            # ———————— 状态与天气（reply是延迟求值lambda，第三个face参数作备用会被覆盖）————————
            ("查看天气", (
                lambda: self.parent.emotion_system.add_emotion("curious", 20),
                (lambda: (
                    "今天是" + getattr(self.parent.weather_system, 'get_current_weather',
                                        lambda: "sunny")() + "呀！"
                    + getattr(self.parent.weather_system, 'get_weather_response',
                              lambda: {'dialogue': ''})()['dialogue'],
                    "curious")),
                "curious")),
            ("天气怎么样", (
                lambda: self.parent.emotion_system.add_emotion("curious", 20),
                (lambda: (
                    "今天是" + getattr(self.parent.weather_system, 'get_current_weather',
                                        lambda: "sunny")() + "！"
                    + getattr(self.parent.weather_system, 'get_weather_response',
                              lambda: {'dialogue': ''})()['dialogue'],
                    "curious")),
                "curious")),
            ("天气", (
                lambda: self.parent.emotion_system.add_emotion("curious", 20),
                (lambda: (
                    "今天是" + getattr(self.parent.weather_system, 'get_current_weather',
                                        lambda: "sunny")() + "！"
                    + getattr(self.parent.weather_system, 'get_weather_response',
                              lambda: {'dialogue': ''})()['dialogue'],
                    "curious")),
                "curious")),
            ("状态", (
                lambda: self.parent.emotion_system.add_emotion("curious", 10),
                (lambda: (_get_status_text(), "curious")),
                "curious")),
            ("你现在怎么样", (
                lambda: self.parent.emotion_system.add_emotion("curious", 10),
                (lambda: (_get_status_text(), "peaceful")),
                "peaceful")),
            ("精力", (
                lambda: self.parent.emotion_system.add_emotion("curious", 10),
                (lambda: (_get_status_text(), "curious")),
                "curious")),
            ("饿了吗", (
                lambda: self.parent.emotion_system.add_emotion("curious", 10),
                (lambda: (_get_status_text(), "curious")),
                "curious")),

            # ———————— 互动动作（原版保留，放在后面避免上面的被误匹配）————————
            ("喂食", (lambda: self.parent.emotion_system.add_emotion("happy", 35),
                    "啊呜~ 真好吃！谢谢你~", "happy")),
            ("喂我", (lambda: self.parent.emotion_system.add_emotion("happy", 35),
                    "啊呜~ 真好吃！谢谢你~", "happy")),
            ("吃东西", (lambda: self.parent.emotion_system.add_emotion("happy", 35),
                    "啊呜~ 真好吃！", "happy")),
            # ★★★ 第226轮（用户口径）：「把那个对各部位的互动删掉，就比如什么摸头这类的
            #   删掉就好，只有点击他这样的能察觉到就是了」⇒ 抚摸 / 摸摸头 / 摸我 三条
            #   罐头动作整条移除（连同 `_HARD_CMDS` 里的三个关键词）。
            ("游戏", (lambda: self.parent.emotion_system.add_emotion("excited", 35),
                      "我最喜欢玩游戏了！想玩什么呢？", "happy")),
            ("跳舞", (lambda: [
                self.parent.emotion_system.add_emotion("excited", 40),
                self.parent.emotion_system.add_emotion("happy", 30)],
                "你看！我跳得怎么样？✨", "happy")),
            ("唱歌", (lambda: [
                self.parent.emotion_system.add_emotion("happy", 35),
                self.parent.emotion_system.add_emotion("expectant", 25)],
                "啦啦啦~ 唱首歌给你听！", "happy")),
            ("挥手", (lambda: [
                self.parent.emotion_system.add_emotion("happy", 25),
                self.parent.emotion_system.add_emotion("surprised", 20)],
                "你好呀！好久不见~", "happy")),
            ("拥抱", (lambda: [
                self.parent.emotion_system.add_emotion("happy", 40),
                self.parent.emotion_system.add_emotion("grateful", 30)],
                "谢谢你的拥抱！好温暖~", "happy")),
            ("抱抱", (lambda: [
                self.parent.emotion_system.add_emotion("happy", 40),
                self.parent.emotion_system.add_emotion("grateful", 30)],
                "来抱抱！", "happy")),
            ("笑一个", (lambda: self.parent.emotion_system.add_emotion("happy", 40),
                    "哈哈哈哈！今天真的好开心！", "happy")),
            ("哭", (lambda: self.parent.emotion_system.add_emotion("sad", 35),
                    "呜... 为什么要让我哭嘛...", "sad")),
            ("喝茶", (lambda: self.parent.emotion_system.add_emotion("happy", 25),
                      "这茶真好喝！暖暖的~", "happy")),
            ("pose", (lambda: [
                self.parent.emotion_system.add_emotion("proud", 30),
                self.parent.emotion_system.add_emotion("happy", 25)],
                "你看我摆的姿势怎么样？很帅气吧！", "serious")),

            # —— 石头剪刀布 / 猜数字触发（修复：原指令表没有入口，聊天说
            #    "玩石头剪刀布/猜数字"只会得到一句随机闲聊，游戏从不开始）——
            ("石头剪刀布", (lambda: [
                self.parent.emotion_system.add_emotion("excited", 35),
                self.parent.start_rock_paper_scissors()],
                "好呀~ 来玩石头剪刀布！你要出什么？石头、剪刀还是布？", "happy")),
            ("猜数字", (lambda: [
                self.parent.emotion_system.add_emotion("excited", 35),
                self.parent.start_guess_number()],
                "好呀~ 来玩猜数字！我 1-100 想好了一个数字，你来猜~", "happy")),
            ("猜一个数", (lambda: [
                self.parent.emotion_system.add_emotion("excited", 35),
                self.parent.start_guess_number()],
                "好呀~ 来玩猜数字！我 1-100 想好了一个数字，你来猜~", "happy")),

            # —— 躲猫猫游戏触发（修复：已在其他游戏中时不误说"开始藏"）——
            ("躲猫猫", (lambda: [
                self.parent.emotion_system.add_emotion("excited", 40),
                self.parent.emotion_system.add_emotion("happy", 30),
                self.parent.start_hide_and_seek_game()],
                (lambda: (
                    "我们已经开始躲猫猫啦，快来找我~", "happy")
                    if getattr(self.parent, '_hide_stage', None) is not None
                    else ("现在还在玩别的呢，等这局结束再躲猫猫吧~", "curious")),
                "happy")),
            ("捉迷藏", (lambda: [
                self.parent.emotion_system.add_emotion("excited", 40),
                self.parent.emotion_system.add_emotion("happy", 30),
                self.parent.start_hide_and_seek_game()],
                (lambda: (
                    "我们已经开始捉迷藏啦，快来找我~", "happy")
                    if getattr(self.parent, '_hide_stage', None) is not None
                    else ("现在还在玩别的呢，等这局结束再捉迷藏吧~", "curious")),
                "happy")),
        ]

        for kw, (action, reply, face) in cmds:
            # 第十八轮：按关键词归属选命中规则（硬指令=子串；软闲聊=指令式），
            # 避免"我快哭了""我做的游戏上线了"这类正经话被罐头台词截胡。
            hit = (kw in raw) if kw in self._HARD_CMDS \
                else self._is_command_phrase(raw, kw)
            if hit:
                try:
                    result = action()
                except Exception as _e:
                    import traceback
                    _log.debug(f"[dialogue_cmd] 关键词 '{kw}' 触发 action 失败: {_e}")
                    traceback.print_exc()
                    result = None
                # reply/face 支持延迟求值（lambda返回 (reply, face)），方便读实时状态
                if callable(reply):
                    try:
                        reply, face = reply()
                    except Exception as _e2:
                        # 修复：求值失败时 reply 仍是可调用对象，会显示成
                        # "<function ...>" 文本。回退为一句兜底话。
                        _log.debug(f"[dialogue_cmd] reply 求值失败: {_e2}")
                        reply = "诶... 我刚才没反应过来，再说一次好吗？"
                        face = "curious"
                return (reply, face)
        return None

    def handle_file_commands(self, user_input):
        raw = user_input.strip()
        low = raw.lower()

        # —— 打开文件/文件夹：交给 main.py 的统一流程（施法→打开）——
        if "打开" in raw:
            # 尝试匹配"打开 XX"（不管是文件还是文件夹，都走施法流程）
            # 具体解析交给 main.py.handle_file_operation 做正则匹配
            result = self.parent.handle_file_operation(raw)
            if result:
                return True

        # —— 新建文件夹 ——
        if any(k in raw for k in ["新建文件夹", "创建文件夹", "新建目录"]):
            try:
                import os
                import datetime
                # 修复：用真实桌面路径（OneDrive 重定向兼容）
                desktop = self.parent.desktop_interaction.desktop_path
                name = f"新建文件夹_{datetime.datetime.now().strftime('%H%M%S')}"
                new_dir = os.path.join(desktop, name)
                os.makedirs(new_dir, exist_ok=True)
                self.parent.emotion_system.add_emotion("happy", 25)
                self.add_dialogue("ralsei", f"好啦！已经在桌面新建了「{name}」文件夹~", "happy")
                return True
            except Exception as e:
                self.add_dialogue("ralsei", f"呜... 新建文件夹失败了：{e}", "sad")
                return True

        # —— 删除文件/文件夹（需要用户明确说"删除XX"，并弹确认框）——
        if any(k in raw for k in ["删除", "删掉", "移除"]) and "回收站" not in low:
            # 修复：原来把整句用户文本直接传给 main.delete_file（它按文件路径处理），
            # 永远解析不到目标 → 只得到"不太确定"的模糊提示，删除功能实际不可用。
            # 现在先解析"删除 XX"里的目标名，按名匹配桌面文件再交给 delete_file（带确认框）。
            import re as _re
            target = _re.sub(r'^(请|帮我)?(删除|删掉|移除)\s*', '', raw)
            target = _re.sub(r'[呢？。！!~～\s]+$', '', target).strip()
            matched_path = None
            if target:
                try:
                    self.parent.desktop_interaction.update_desktop_elements()
                    tl = target.lower()
                    for el in self.parent.desktop_interaction.desktop_elements:
                        if el.get('type') != 'file':
                            continue
                        name = el.get('name', '') or ''
                        base = os.path.splitext(name)[0].lower()
                        if name.lower() == tl or base == tl or (len(tl) >= 2 and tl in name.lower()):
                            matched_path = el['path']
                            break
                except Exception as e:  # 修复：原先静默吞噬
                    _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
            if matched_path and hasattr(self.parent, 'delete_file') and callable(self.parent.delete_file):
                try:
                    self.parent.delete_file(matched_path)
                    return True
                except Exception as e:  # 修复：原先静默吞噬
                    _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
            # 没解析到明确目标：友好提示（不误删）
            self.add_dialogue("ralsei",
                "这个... 我不太确定具体要删哪个文件。能说得更具体一点吗？",
                "curious")
            return True

        # —— 列出桌面文件/看看有什么 ——
        if any(k in raw for k in ["桌面有什么", "看桌面", "有什么文件", "桌面上的东西"]):
            try:
                import os
                # 修复：用真实桌面路径（OneDrive 重定向兼容）
                desktop = self.parent.desktop_interaction.desktop_path
                names = [n for n in os.listdir(desktop) if not n.startswith(".")][:20]
                if not names:
                    self.add_dialogue("ralsei", "桌面上好像干干净净的呢~", "peaceful")
                else:
                    preview = "、".join(names[:10])
                    extra = f" 等{len(names)}项" if len(names) > 10 else ""
                    self.parent.emotion_system.add_emotion("curious", 15)
                    self.add_dialogue("ralsei", f"我看到：{preview}{extra}。要我帮你打开哪个吗？", "curious")
                return True
            except Exception:
                return False

        # —— 窗口管理 ——
        if any(k in raw for k in ["关闭窗口", "关掉窗口", "最小化", "最大化"]):
            if hasattr(self.parent, 'handle_window_operation'):
                try:
                    res = self.parent.handle_window_operation(raw)
                    if res is not None:
                        return True
                except Exception as e:  # 修复：原先静默吞噬
                    _log.debug("dialogue_ui 防御性异常（已忽略）: %s", e)
            self.add_dialogue("ralsei", "好的！不过我只能用后台方式操作当前可见的窗口哦。", "serious")
            return True

        return None
