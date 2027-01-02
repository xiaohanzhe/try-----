
import sys
import os
import time
import functools

# ★ 第67轮修复（既有缺陷，真机取证暴露）：`modules/` 必须**赶在
#   `from logger_utils import get_logger`（下方第 20 行附近）之前**进 sys.path。
#   原顺序把这一步放在第 308 行附近（PyQt 导入之后），对 `logger_utils` 来说**太晚**：
#   import 期必然 ImportError ⇒ 落到兜底的 `logging.getLogger(name)`，而
#   `__name__ == '__main__'` 得到的 logger 名叫 **`__main__`** —— 它**不在 `ralsei_pet`
#   树下、没有任何 handler** ⇒ main.py 自己的日志（灵魂就绪 / NPC 就绪 / 幽灵就绪…）
#   在真实运行里**全部被静默丢弃**，只有 `modules/*` 的日志能落到文件里。
#   取证方式（第67轮）：用 PYTHONPATH 注入 sitecustomize 在 **logging 调用点**打钩，
#   看到 `[DIAG:INFO] __main__ | 幽灵就绪：…` —— 即"日志文件里查无此行"的根因是
#   **日志器接错了地方**，不是幽灵没跑。教训：产物侧（日志文件）看不见，不等于
#   调用侧没发生；判据必须两边都站。
#   这里只提前**路径**，不改任何导入语句、不改日志内容。
_project_root_early = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
_modules_dir_early = os.path.join(_project_root_early, 'modules')
for _p_early in (_project_root_early, _modules_dir_early):
    if _p_early not in sys.path:
        sys.path.append(_p_early)

# 注意：单实例检查已封装为 check_single_instance() 函数
# 在 if __name__ == '__main__': 中调用，避免 import 时就触发退出
# 也便于单元测试和 mock

# 继续导入其他模块
import random
import math
import statistics
# ★★★ 第243轮（全量审查 · 高）：模块级补 `import json`。`_scene_label_map()` 里
#   `json.load(fh)` 用了模块级从未导入的 json ⇒ NameError 被 except 吞掉、缓存成 `{}`
#   且再也不重试 ⇒ 场景标签 / `_scene_rooms()` / `_activity_places()` 恒空。
import json
from PyQt5.QtWidgets import QApplication, QMainWindow, QLabel, QMessageBox
from PyQt5.QtGui import (QPainter, QBrush, QColor, QCursor, QTransform,
                         QPixmap, QBitmap, QRegion, QImage)
from PyQt5.QtCore import Qt, QTimer, QPoint, QRect, pyqtSignal

try:
    from logger_utils import get_logger
except ImportError:  # 允许被包外单独导入
    # ★★ 第75轮：**降级路径也必须挂到 ralsei_pet 树下**。
    #   原来这里直接 `logging.getLogger(name)` ⇒ 拿到裸名（`modules.xxx`），
    #   而包内导入（main.py 走 `from modules.x import ...`）恰好会让上面的
    #   `from logger_utils import ...` 失败、必然走本分支 ⇒
    #   这些模块的日志既没有文件 handler（不在 ralsei_pet 树下），
    #   有效级别也退回 WARNING ⇒ **INFO 级日志全部丢失**（实测 25 个模块）。
    #   这正是"程序坏了但日志里查不到"的根因。
    try:
        from modules.logger_utils import adopt_module_logger as _adopt
    except ImportError:
        try:
            from logger_utils import adopt_module_logger as _adopt
        except ImportError:
            import logging as _logging

            def _adopt(_g):
                return _logging.getLogger('ralsei_pet.' + str(_g.get('__name__', '')))

    def get_logger(name=None):
        return _adopt(globals())

_log = get_logger(__name__)

# 抛物线（甩飞）飞行期的状态属性名。接住宠物 / 恢复完成时统一清掉，避免残留让
# update_movement 继续走坠落分支。放在模块级而非类级：便于离屏测试用轻量 stub
# 直接调用 _catch_falling_in_air（详见 verify_round8_fling.py）。
#
# 拆成两个常量是为了满足两种**不同**的清理时机：
#   · _FALL_VELOCITY_ATTRS —— 落地那一刻清（速度/落点标记），**但必须留着
#     _fall_phase**，否则下一帧的 phase 机被重置回 "flying"，又会重新入场；
#   · _FALL_STATE_ATTRS —— 空中被接住 / 恢复完成时清（连阶段字段一起清）。
# 教训（勿回退）：不要在各处内联写属性名元组 —— 新增 `_fall_vy0` 时就漏改了
# 三处内联列表，导致**第二次甩飞沿用上一次的起跳竖直速度**，落点判定用错初速
# → 下甩时误判"要回到起跳高度"→ 一路飞到 2.5s 兜底超时才落地，表现就是
# 用户报的"被甩飞的时候卡在一个动画里不继续"。
_FALL_VELOCITY_ATTRS = (
    'fall_slide_speed_x', 'fall_slide_speed_y',
    '_fall_vx', '_fall_vy', '_fall_launch_y', '_fall_landed',
    '_fall_flight_time', '_fall_vy0',
    # ★ 第98轮：偏俯视的"本次坠落落点"（y 与"落在哪块平面"同为此处缓存，
    #   第一帧算一次）。必须在**落地那一刻**清掉，否则下一次坠落会沿用上一次的落点
    #   —— 正是本文件开头那段教训的同一类坑。
    '_fall_land_y', '_fall_land_floor',
)
_FALL_STATE_ATTRS = ('_fall_phase', '_fall_phase_start') + _FALL_VELOCITY_ATTRS

# ---------------------------------------------------------------------------
# 「建楼」要求 第36/37行：摔倒的**生气动画必须真的持续**一段时间
#   · 第36行：用户行为导致摔到桌面 → 用生气的那组，**至少 5s**
#   · 第37行：移动他所在的楼板 → 重心不稳摔倒，**至少 3s**
#
# 修复（第十六轮复检发现，第十七轮改）：这两个时长原来只写成
# `self.max_fall_duration = 5.0 / 3.0`，而 `max_fall_duration` 在**全项目只有
# `handle_fall` 会读**；`start_falling()` 偏偏又把 `is_falling` 置 False
# （坠落期间走的是 `handle_gravity_fall`）→ 那句 5.0 是**死参数**，生气动画只在
# 下降途中播了一下，落地就被 `trigger_splat()` 换回普通 `splat`。
# 加上 `handle_fall` 的 splat 阶段时长是**硬编码 1.0s** —— 三处叠加，"至少 5s"
# 从未成立。
#
# 现在把"生气素材 + 最短停留"做成**由起因纯派生**的两个模块级函数：起因在哪里
# 知道（`_fall_reason`），时长就在哪里算（`_fall_splat_hold`），落地结算
# （`trigger_splat` / `handle_fall`）只负责读。默认值 1.0 与改前行为逐字节一致
# （`_fall_reason` 为 None 时即旧行为）。
#
# 为什么放在**模块级**而不是类方法：这两个判定会被多个历史回归套件用轻量桩
# （SimpleNamespace / 手写 stub）驱动 `RalseiPet.handle_fall(stub, ...)` 跑，
# 类方法会让每个桩都得补一个转发方法（第十七轮实测：round6_verify / round8_fling
# 当场 AttributeError 崩在半路）。模块级函数由 main 的全局命名空间解析，
# 桩不需要知道任何事 —— 与 `_fall_splat_hold` 同一条理由。
FALL_MAD_REASONS = ('floor_removed', 'window_move')
FALL_SPLAT_HOLD = {
    'floor_removed': 5.0,     # 要求第36行：用户关窗抽走楼板 → 生气 ≥5s
    'window_move': 3.0,       # 要求第37行：挪动楼板把人掀倒 → 生气 ≥3s
    # ★ 第233轮（`跳跃要求`）：「向下跳层数差超过3层 ⇒ splat 动画，过2s左右恢复」
    'jump_down_far': 2.0,
}
FALL_SPLAT_HOLD_DEFAULT = 1.0
# 生气素材（`spr_cutscene_24e_ralsei_splat_mad.png`）。它早就配在 animations.json /
# sprite_loader 里、也进了"特殊动画"白名单，但**全项目零调用** —— 这次接活。
FALL_MAD_ANIMATION = 'splat_mad'


def _fall_splat_hold(pet):
    """这次摔倒的"生气动画最短停留秒数"（无起因 → 1.0，与改前一致）。

    **唯一真源是 `pet._fall_reason`**（在知道起因的地方写一次），此处纯派生 ——
    不再另存一个 `_splat_hold` 实例属性，避免"双真源"（本项目的头号坑）。
    """
    return FALL_SPLAT_HOLD.get(getattr(pet, '_fall_reason', None),
                               FALL_SPLAT_HOLD_DEFAULT)


def _splat_animation_name(pet):
    """落地进入 splat 阶段该播哪个素材（**唯一入口**，两个调用点共用）。

    建楼要求 第36/37行：用户行为造成的摔落（关窗抽走楼板 / 挪楼板）要用
    "生气的那组" —— 即 `splat_mad`（`alias_of=fall_mad`，
    `spr_cutscene_24e_ralsei_splat_mad.png`）。它早就配在 animations.json /
    sprite_loader 里、也进了"特殊动画"白名单，但第十六轮复检前**全项目零调用**：
    `trigger_splat` 恒切普通 `splat`，把坠落途中刚播上的 `fall_mad` 在落地那一瞬
    顶掉 → "生气动画至少 5s"根本不可能成立（复检 G1c）。
    自己走到边缘掉下去 / 被甩飞 → 常规 `splat`（改前行为）。
    """
    if getattr(pet, '_fall_reason', None) in FALL_MAD_REASONS \
            and FALL_MAD_ANIMATION in pet.sprite_loader.sprites:
        return FALL_MAD_ANIMATION
    return "splat"


# ---------------------------------------------------------------------------
# 「建楼」批次 B（第十八轮）：**层高闸门 + 攀爬衔接**
#
# 复检缺口 G3：`check_window_movement` 每拍把 `new_floor = get_current_floor(pos)`
# **直接赋值**，没有任何"层高差必须靠跳"的闸门 —— 宠物站在桌面（1楼）水平走进
# 某个窗口的可见区域，会被**直接提升**到那一层，不跳、不落，只是一个瞬时的层级跳变。
#
# 用户口径（第十八轮原话）：
#   · "走进更低的楼层也是一样，反正只要是楼层高低变换就要通过跳来衔接"；
#   · "下楼的时候别用掉落，也用跳"；
#   · "要预留一定距离哦，别看着和垂直起跳一样"；
#   · "在楼层跨度较低的时候跳，跨度高的时候爬"；
#   · "他也不能一次性跳上跨度很高的楼层，需要用各个方向的攀爬动画去切换高低楼层"；
#   · "那个摔扁的机制需要在层数比较高且掉下来而非主动下来的时候才会触发"。
#
# 于是本轮的规则是：
#   ① 宠物**自己走出来**的楼层高低变换 → 一律走"跳/攀爬"（上楼不再静默提升、
#      下楼不再重力掉落）。被动成因（用户关窗抽走楼板 / 挪楼板 >400px / 甩飞）
#      仍走原来的坠落链路，见 `check_window_movement` 的 要求⑩/⑪ 分支。
#   ② 衔接动作按**跨度**选：`|Δplatform_height| <= CLIMB_SPAN_JUMP_MAX`（一层）
#      用既有 `jump` 家族；跨度更大才用 `climb_*`（"跨度高的时候爬"）。
#   ③ 落点必须**预留水平距离**（`CLIMB_HORIZONTAL_RUN`），避免"垂直起跳"的观感。
#
# 素材（用户指定）：`spr_ralsei_climb_1_*` 朝右 → `climb_right`；
# 朝左由它**水平镜像**得到（`spr_ralsei_climb_left_*`，用户："相反方向的你就给他翻转一下"）；
# `spr_ralsei_climb_0_degrees_*` 朝前 → `climb_front`；没有朝后的（"那样也用不上"）。
# 三组都已登记进 `sprite_loader` 内置表与 `assets/animations.json`（H5 S2 等价契约）。
CLIMB_SPAN_JUMP_MAX = 5          # 跨度 ≤ 5（相邻一层，platform_height 每层 +5）→ 用跳
CLIMB_HORIZONTAL_RUN = 90        # 衔接要预留的水平距离（px，位置坐标口径）
CLIMB_MIN_RESERVE = 24           # 吸附后仍要保留的最小水平位移（否则换方向再试）
CLIMB_LANDING_MAX_TRAVEL = 320   # 落点离宠物超过这个距离就不成立（"只到够得着的那块楼板"）
# ★★★ 第234轮（用户 2026-12-28 `跳跃要求`）：「要走到高层窗口边缘（预留出跳跃距离）然后跳，
#   如果低层窗口的范围不够他走过去，那就停在低层窗口的边缘跳」。
#   起跳点 = **换层边界前 `CLIMB_HORIZONTAL_RUN`（90px）**：他正朝目标走时每拍往前探 90px，
#   探到的已是别的楼层 ⇒ 这里就是起跳点（见 `_climb_approach_tick`）。
#   这一条与 `_climb_landing` 的 90px 是**同一个量**（都是「预留」），不是第二个数。
CLIMB_APPROACH_RETRY_S = 1.0     # 一次衔接没接上（闸门拒绝/够不着）后多久才再探一次
# ★★★ 第235轮（用户 2026-12-28「声音就用原作那样的」）：走路**脚步 SE** 的节拍。
#   `footstep.wav` = 原作 `snd_step1_L.wav`（第232轮已上盘），`play_footstep()` 一直零调用。
FOOTSTEP_INTERVAL_S = 0.36      # 一步的间隔（秒）；跑起来（run_*）按 0.7 折

# ----------------------------------------------------------------------
# ★★★ 第164轮：**助跑**（"要有助跑距离哦"—— 用户 2026-11-05）
# ----------------------------------------------------------------------
# 用户口径：
#   「跳跃不能原地起跳后出现横向位移 —— 你需要给他一个水平初速度他才能跳远」
#   「要有助跑距离哦」＋「这个预留点可别和助跑距离搞混了」
# 两个量**必须分开**，别互相顶替：
#   · **预留点**（`CLIMB_HORIZONTAL_RUN` = 90px）= **站哪儿起跳**，是**空间**约束，
#     由目标的几何决定（要在目标边缘外留出腾空余量，否则就成了"穿过地板"）。
#   · **助跑距离**（下面 `RUNUP_*`）= **从哪儿开始加速**，是**动力学**约束
#     （`v²/(2a)`：速度差决定要跑多远），与目标几何无关。
# 助跑只解决一件事：**水平初速不够**（闸门 reason == 'too_far'）。
# 高度不够（'too_high'）助跑毫无用处（跑得再快也跳不高），直接求助。
RUNUP_ACCEL = 600.0          # px/s^2 助跑加速度（与 modules/motion2d.RUN_ACCEL 同源）
RUNUP_SPEED_MAX = 320.0      # px/s 冲刺速度上限（助跑能提供的最大水平初速）
RUNUP_MIN_PX = 40            # 最短助跑距离（再短不算助跑，直接跳）
RUNUP_MAX_PX = 320           # 最长助跑距离（再长就绕得离谱，且容易从楼板另一端掉下去）
RUNUP_MAX_TRIES = 1          # 助跑只试一次；再不行就求助（= motion2d.RUNUP_MAX_TRIES）
RUNUP_TIMEOUT_S = 8.0        # 整段助跑（退 + 冲）的超时，防止状态机卡死
# 冲刺腿"真的到了"的判定半径（px）。**不能**沿用通用的到达阈值
# `max(speed*3, 30)`：差 30px 就起跳，等于把这一跳凭空拉长 30px
# ⇒ 刚助跑换来的那点速度又被吃掉（正好抵掉助跑的收益）。
RUNUP_FIRE_PX = 18.0
# ★★★ 第166轮（D1 修复）：落地"阈值内吸附"半径（px）。
# 起跳瞬间的横向速度被**锁存**成他真跑出来的那个数（`_jump_vx0`），
# 于是落点 = `起跳点 + vx0 × T` 是由物理算出来的，**不再**强写回 `jump_target_pos`。
# 实测速度与规划速度必然有末帧/浮点级的差（`sqrt(2aL)` 的连续性、`_runup_best_px_s`
# 记的是峰值），差在半个身位内就吸附回目标 —— 用户第166轮口径「阈值内吸附，超出如实掉」。
# 超出这个半径 ⇒ 落点就是落点：还在目标层可见区域内就**就地落**（不往回拉），
# 出去了就 `start_falling()`（2.5D：走出平台边缘＝掉下去）。
JUMP_SNAP_PX = 12.0
# ★★★ 第233轮（用户 2026-12-28 `跳跃要求`）：
#   「如果距离太远也就是超过3个文件夹的宽度那就不能跳过去」
# 桌面文件夹的宽度 = Windows 桌面图标网格的格子宽（100% 缩放 ≈ 75px：
# 48px 图标 + 文字标签的留白）。这是**观感口径**（用户拿「文件夹宽度」当尺子），
# 不是系统 API 读数。
DESKTOP_FOLDER_WIDTH_PX = 75.0
JUMP_MAX_FOLDER_WIDTHS = 3
JUMP_MAX_DISTANCE_PX = DESKTOP_FOLDER_WIDTH_PX * JUMP_MAX_FOLDER_WIDTHS
# ★★★ 第165轮：运动能力档案 —— 桌宠本人是谁的档案
# 用户口径（2026-11-06）：「给AI加装一个学习模块，让他能够像是练习一样练出来，
# 当然，针对不同NPC的特点，运动能力肯定也不同，所以初始和进步速度都不同哦」
# 实现：能力存**倍率**（`assets/npc/_motion_profile.json`，每人一份），
# 倍率 1.0 = 下面这些全局常量本身 ⇒ 没档案 ⇒ 乘法恒等 ⇒ 现有行为逐值不变。
# 练（真跳成功/失败）攒经验，`motion_progress.json` 落盘；**不练不退步、练满封顶**。
MOTION_PROFILE_ID = 'ralsei'      # 桌宠本人用哪一份档案
MOTION_PROGRESS_FILE = 'motion_progress.json'   # 经验落盘文件名（走 data_store）
# 摔扁门槛（要求 第36/37行 + 用户第十八轮口径"层数比较高且掉下来"）：
# 落差 ≥ 两层（platform_height 差 ≥10）才算"层数比较高"。一层（5）掉下去不摔扁。
FALL_SPLAT_MIN_DROP = 10
CLIMB_ANIMATION_NAMES = {
    'right': 'climb_right',
    'left': 'climb_left',
    'front': 'climb_front',
}


def _jump_down_splat_drop(jump_z_diff):
    """★ 第233轮（用户 2026-12-28 `跳跃要求`）：**向下跳**的层数差。

    「如果目标窗口距离他所在的窗口层数差异超过3层，那就会触发splat动画，
      过2s左右恢复，注意，这只是跳下去会触发的」
    `platform_height` 每层 +5 ⇒ 层数差 = (-jump_z_diff) / 5。
    向上跳 / 平跳（`jump_z_diff >= 0`）⇒ 0（**不**触发）。
    """
    try:
        _jz = float(jump_z_diff or 0)
    except (TypeError, ValueError):
        return 0.0
    if _jz >= 0:
        return 0.0
    return (-_jz) / 5.0


def _segment_hits_rect(x0, y0, x1, y1, rect):
    """线段 (x0,y0)-(x1,y1) 是否与 `rect` 相交（Liang–Barsky 裁剪，闭区间）。

    第234轮：预判"这一趟会不会走到那块楼板的可见区域里"。**纯几何**，零 Win32。
    """
    try:
        left = float(rect.left())
        right = float(rect.right())
        top = float(rect.top())
        bottom = float(rect.bottom())
    except Exception:                                 # noqa: BLE001
        return False
    dx = float(x1) - float(x0)
    dy = float(y1) - float(y0)
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, float(x0) - left), (dx, right - float(x0)),
                 (-dy, float(y0) - top), (dy, bottom - float(y0))):
        if p == 0.0:
            if q < 0.0:
                return False
            continue
        r = q / p
        if p < 0.0:
            if r > t1:
                return False
            if r > t0:
                t0 = r
        else:
            if r < t0:
                return False
            if r < t1:
                t1 = r
    return t0 <= t1


def _climb_walk_will_reach(pet, target_floor):
    """他这一趟**正朝** `target_floor` 走过去吗？（第234轮）

    判据：当前位置 → `target_pos` 的线段与目标楼层的**可见区域**相交。
    用几何（`visible_rects`）而不是逐点问 `get_current_floor`：这是 2 秒一次的预判，
    别把 Win32 的 `WindowFromPoint` 拉进循环。

    放在**模块级**：`check_nearby_windows` 会被历史回归套件的轻量桩直接调用，
    桩不会为新方法补转发（第156/229轮栽过同款）。
    """
    try:
        if not getattr(pet, 'is_moving', False):
            return False
        tp = getattr(pet, 'target_pos', None)
        if tp is None:
            return False
        pos = pet.pos()
        x0, y0 = float(pos.x()), float(pos.y())
        x1, y1 = float(tp.x()), float(tp.y())
        if abs(x1 - x0) < 0.5 and abs(y1 - y0) < 0.5:
            return False
        rects = (target_floor or {}).get('visible_rects') or []
        if not rects:
            _r = (target_floor or {}).get('rect')
            rects = [_r] if _r is not None else []
        for r in rects:
            if _segment_hits_rect(x0, y0, x1, y1, r):
                return True
    except Exception as e:                            # noqa: BLE001
        _log.debug("[起跳点] 走向预判异常（按不抢跑处理）: %s", e)
        return False
    return False


def _climb_animation_name(pet, direction):
    """该方向可用的攀爬素材名；素材不在库里则返回 None（调用方回落 `jump` 家族）。

    与 `_splat_animation_name` 同一条理由放在**模块级**：历史回归套件用轻量桩驱动
    产品方法，桩不该为它补一个转发方法。
    """
    name = CLIMB_ANIMATION_NAMES.get(direction) or CLIMB_ANIMATION_NAMES['front']
    sprites = getattr(getattr(pet, 'sprite_loader', None), 'sprites', None) or {}
    return name if name in sprites else None


def _jump_kind_for_span(span):
    """跨度 → 衔接方式。用户口径："在楼层跨度较低的时候跳，跨度高的时候爬"。"""
    try:
        return 'jump' if abs(int(span or 0)) <= CLIMB_SPAN_JUMP_MAX else 'climb'
    except Exception:
        return 'jump'


def _jump_hdir_for(start_pos, target_pos):
    """衔接的横向方向（选攀爬素材用）：横向位移为主 → left/right，否则 front。

    没有朝后的攀爬素材 —— 用户："没有朝后面的因为那样也用不上"。
    """
    if start_pos is None or target_pos is None:
        return 'front'
    try:
        dx = int(target_pos.x()) - int(start_pos.x())
    except Exception:
        return 'front'
    if dx > 4:
        return 'right'
    if dx < -4:
        return 'left'
    return 'front'


def _foot_point(pet, pos=None):
    """宠物**脚底**（底边中点、最后一行像素）的屏幕坐标 —— 「站在哪块楼板上」的代表点。

    ★★★ 第240轮（用户口径 2026-12-31：「然后用脚底是对的」）：
      楼层归属原来问的是 `get_current_floor(self.pos())` —— 那是**左上角**（头顶）。
      头顶探出窗口上沿一点点，整只宠物就被判成"不在这块楼板上" → 站在窗口上沿
      附近时凭空掉下去；反过来站在窗口下沿内侧时头顶还在窗口里 → 明明脚已经出了
      窗口还被当成站着。脚底才是"站在哪块楼板上"的代表点，与 `_apply_pet_z_order`
      的 `foot_y = pos().y() + height()` 同一口径（半开区间：脚底那一行 = y + h - 1，
      所以这里取 `y + height() - 1`，与 `QRect.contains` 的闭区间语义对齐）。
      放**模块级**：轻宿主桩（SimpleNamespace / 老 PetStub）不需要为它补转发方法。
    """
    p = pet.pos() if pos is None else pos
    try:
        w = int(pet.width())
        h = int(pet.height())
    except Exception:                                 # noqa: BLE001
        return QPoint(p.x(), p.y())
    return QPoint(int(p.x()) + max(0, w) // 2, int(p.y()) + max(1, h) - 1)


def _landing_drop_height(pet, landed_floor):
    """这次坠落是从多高掉下来的（起点楼层 − 落点楼层的 platform_height 差）。

    **夹到 ≥0**：这是"落差"这个物理量，不是有符号坐标差。缺 `_fall_from_height`
    时按 0 起算，若落点楼层比 0 高就会算出负数 —— 负落差本身不会误触发摔扁
    （`>= 门槛` 恒假），但把"落差"交出一个负数是个陷阱：任何按距离用的调用方
    （阈值比较、惯性缩放、音效强度）都会静默算错。这里一次夹干净。
    """
    try:
        from_h = int(getattr(pet, '_fall_from_height', 0) or 0)
        to_h = int((landed_floor or {}).get('platform_height', 0) or 0)
    except Exception:
        return 0
    return max(0, from_h - to_h)


def _should_splat_on_landing(pet, landed_floor):
    """落地是否触发"摔扁"（唯一入口，`handle_gravity_fall` 的两个落点共用）。

    用户口径（第十八轮）："那个摔扁的机制需要在层数比较高且掉下来而非主动下来的
    时候才会触发哦"。

    两个条件缺一不可：
      · **是被动摔下来的**：主动下楼/上楼走的是跳跃-攀爬链路，根本不进坠落状态机，
        所以走到这里的已经不可能是"主动下来"；
      · **层数比较高**：落差 ≥ `FALL_SPLAT_MIN_DROP`（两层）。从一层窗口（ph=5）
        摔到桌面落差只有 5 → 不摔扁，与用户口径一致。
    速度门槛（>150）沿用改前的口径，不引入新的手感变量。
    """
    try:
        if getattr(pet, 'fall_speed', 0.0) <= 150:
            return False
    except Exception:
        return False
    return _landing_drop_height(pet, landed_floor) >= FALL_SPLAT_MIN_DROP


# ---------------------------------------------------------------------------
# 第98轮（用户口径）：**偏俯视**的坠落落点 —— "摔到脚下的平面"，不是"屏幕最底边"
#
# 用户原话：
#   「他下坠也不是直接下坠到屏幕底下啊，而且不是关掉窗口一瞬间就摔扁，
#     你总得摔到桌面上才能扁吧，是那种**偏俯视**2D游戏似的效果，不是侧视2D」
#   （补充澄清：「是偏俯视不是俯视」）
#
# 三种口径的差别（这是本次改动唯一要回答的问题）：
#   · **侧视**（改前）：高度 z 1:1 映射到屏幕 y ⇒ 一路掉到 `_desktop_floor_y()`，
#     宠物贴在屏幕最底边、还沉到任务栏下面。真机实测 `wy+wh == 1600 == 屏高`
#     （`_tools/analyze98_closewin_drop.py`）。
#   · **纯俯视**：z 完全不投影到屏幕 y ⇒ 原地不动。**用户明确否掉了这一种**
#     （"是偏俯视不是俯视"）。
#   · **偏俯视**（本次）：z **部分**投影 —— 有可见的下坠位移，但幅度由**落差**决定、
#     且落点是"脚下那块平面"，不是屏幕边缘。
#
# ⇒ 落点 y = 起点 y + `_fall_projection_px(...)`。
#   `platform_height` 的量纲是"每层 +5"，所以层数 = 落差 / 5。
FALL_PROJ_PX_PER_LEVEL = 32   # 每层楼在屏幕上往下投影的像素（俯视压缩比 ≈ 0.3）
FALL_PROJ_MIN_PX = 32         # 落差为 0（在桌面上被甩出去）时的兜底：仍要有可见下坠
FALL_PROJ_MAX_PX = 320        # 封顶：再高也不许"又从屏幕顶掉到屏幕底"


def _fall_projection_px(pet, landed_floor):
    u'''这次坠落该在屏幕上**往下走多少像素**（偏俯视投影，不是"一路到屏幕底"）。

    落差 = 起点楼层 platform_height − 落点楼层 platform_height（`_landing_drop_height`，
    落点给了桌面时它自然用 0）。落差为 0 时给 `FALL_PROJ_MIN_PX` 兜底 ——
    用户要的是"看得见下坠"，不是"原地变扁"。

    放**模块级**的理由与 `_splat_animation_name` / `_fall_splat_hold` 同一条：
    历史回归套件用轻量桩驱动产品方法，桩不该为它补一个转发方法。
    '''
    try:
        levels = _landing_drop_height(pet, landed_floor) / 5.0   # 每层 5 个单位
        px = levels * FALL_PROJ_PX_PER_LEVEL
    except Exception:
        px = FALL_PROJ_MIN_PX
    return int(max(FALL_PROJ_MIN_PX, min(FALL_PROJ_MAX_PX, px)))


def anchored_resize_xy(pos_x, pos_y, old_w, old_h, new_w, new_h):
    """窗口尺寸变化后的新左上角：**水平保中心、垂直保底边**（第162轮）。

    为什么垂直不再"保中心"（第94轮那版）：
      角色是**站在地上**的，脚底才是不变量。按中心缩放时，每换一次动画角色就
      整体沉浮 Δh/2 —— 真机实测 `100x100 → 229x156` 脚底 **+28px**、
      `63x133 ↔ 229x156` 每次 **±11~13px**（30 秒 33 次），观感是"起步/停下
      顿一下"，站在任务栏边时脚还会被压进去十几像素。
      水平保中心不动：角色左右对称，屏幕上的"立轴"就是窗口中心。

    纯函数（零 Qt），所以 `check162` 能直接喂数字断言，不用起窗口。
    """
    cx = int(pos_x) + int(old_w) // 2
    return cx - int(new_w) // 2, int(pos_y) + int(old_h) - int(new_h)


def pick_corner_screen_work_area(virtual_rect, screens):
    """从「虚拟桌面矩形 + 各显示器(几何, 工作区)」里挑出**右下角那块屏的工作区**。

    第93轮 P1-4。为什么单独抽成一个**纯函数**：

      ① `init_ui` 只该拿结果，不该把"多屏判据"塞进窗口初始化里；
      ② 它吃 `(x, y, w, h)` 元组、吐 `(x, y, w, h)` 元组 ⇒ **零 Qt 依赖** ⇒
         "副屏在主屏左侧/上方（负坐标）""阶梯式多屏"这些**单屏机器上根本复现不了**
         的布局，可以直接喂进回归锁里验；否则这条修复永远只能靠肉眼在双屏机上碰运气。
      ③ 它同时是"不许用**无参** `availableGeometry()`"这条契约（记忆 §3 契约①）的
         落点：无参形态只知道**主屏**，而这里显式地在**每一块屏**上取工作区。

    参数
    ----
    virtual_rect : (x, y, w, h)
        win32 虚拟桌面矩形（`SM_*VIRTUALSCREEN`；副屏在主屏左侧时 x 为**负**）。
    screens : [(screen_geometry, work_area), ...]
        每块屏的**几何**（物理区域）与**工作区**（几何 − 任务栏/快捷栏），
        都是 `(x, y, w, h)`。几何用来判"角点落在哪块屏"，工作区用来定位
        —— ⚠️ 必须用工作区：整屏含任务栏，窗口"贴屏幕底边"会沉到快捷栏下面
        （第52轮实测症状）。

    返回
    ----
    选中的**工作区** `(x, y, w, h)`；`screens` 为空/全不可用时回退 `virtual_rect`。

    选择规则
    --------
    ① 虚拟桌面的**右下角那一点**落在哪块屏上，就用那块屏 —— 常规（等高横向多屏）
       必然命中，且取的是**第一块**命中的（确定性）；
    ② 都没命中（阶梯式布局时"外接矩形"的右下角可能落在**空白**上）⇒ 取**离角点
       最近**的那块屏。这样"第二块屏更矮"时也不会莫名其妙退回主屏。
    """
    try:
        vx, vy, vw, vh = (int(v) for v in virtual_rect)
    except Exception:
        return tuple(virtual_rect)
    cx, cy = vx + vw - 1, vy + vh - 1
    best = None
    best_d = None
    for item in (screens or []):
        try:
            gx, gy, gw, gh = (int(v) for v in item[0])
            wx, wy, ww, wh = (int(v) for v in item[1])
        except Exception:
            continue
        if ww <= 0 or wh <= 0:
            continue
        # 点到屏几何的切比雪夫距离（在屏内 = 0）
        dx = max(gx - cx, 0, cx - (gx + gw - 1))
        dy = max(gy - cy, 0, cy - (gy + gh - 1))
        d = dx * dx + dy * dy
        if best_d is None or d < best_d:
            best_d, best = d, (wx, wy, ww, wh)
            if d == 0:
                break
    if best is None:
        return (vx, vy, vw, vh)
    return best


# "特殊动画"的定义（第八轮）。用户要求：
#   "除了走路，跑步，待机这几个动画，其余的都只交给 AI 判断是否播放，别和抽风似的突然一下"；
#   "如果要是播放，那就播完，不要打断，也不要出现边播放边移动这种情况（只针对特殊动画）"。
# 这里列出**非特殊**的动作分组 —— 它们由移动/物理/施法/道具状态机驱动，必须允许被状态随时
# 覆盖（否则摔下去、开始走路时切不动动画，就会"卡在动作里"）：
#   idle / walk_* / run_*        常规移动与待机
#   jump_* / fall* / splat* / land / hatless_throw / slide / roll   物理与摔倒流程
#   spell* / item                施法与道具
#   sit / sit_rest               待机（窝着）坐姿 —— 见下方第54轮说明
# 其余（laugh / dance / sing / wave / curtsy / hug / pose / tea / nuzzle / victory /
# spin / bow / look_up / surprised / cry / sad / happy / act / book_look …）= 特殊动画。
#
# ★ 第54轮：`sit` 为什么算"姿态"而不是"表演"
#   `sit`（站→下沉→坐定的 4 帧过渡）与 `sit_rest`（坐定静帧）由**确定性状态机**
#   `_idle_lounge_tick` 驱动：静止满 IDLE_LOUNGE_AFTER_SECONDS 才发生，一天里至多几次。
#   这与 `splat` / `land`（摔倒流程）同类 —— 都是"状态真的变了"的姿态/流程动画，
#   而不是"走着走着突然跳舞"那类表演动画。第8轮契约（特殊动画只由用户/AI 触发、
#   播完为止、播放期不移动）针对的正是后者；把 `sit` 留在特殊类里会与"它由状态机触发"
#   这一事实自相矛盾（同一份表既说它特殊、又允许状态机自动触发它）。
#   注意：`_is_special_anim` 按 `name.split('_')[0]` 取组，所以登记 `'sit'` 即同时覆盖
#   `sit_rest`。过渡期间"播完为止"由 `_play_once_active` 保证，不依赖本表。
_NON_SPECIAL_ANIM_GROUPS = frozenset({
    'idle', 'walk', 'run',
    'jump', 'fall', 'splat', 'land', 'hatless_throw', 'slide', 'roll',
    'spell', 'item', 'sit',
})


# 添加性能监控功能
class PerformanceMonitor:
    def __init__(self):
        self.function_times = {}
        self.start_time = time.time()
        
    def record_time(self, function_name, execution_time):
        """记录函数执行时间"""
        if function_name not in self.function_times:
            self.function_times[function_name] = []
        self.function_times[function_name].append(execution_time)
        
    def get_stats(self):
        """获取性能统计信息"""
        stats = {}
        for function_name, times in self.function_times.items():
            if times:
                stats[function_name] = {
                    'count': len(times),
                    'avg': statistics.mean(times) * 1000,  # 转换为毫秒
                    'min': min(times) * 1000,
                    'max': max(times) * 1000
                }
        return stats
    
    def print_stats(self):
        """打印性能统计信息"""
        stats = self.get_stats()
        if not stats:
            _log.info("暂无性能统计数据")
            return
        _log.info("========== 性能统计 ==========")
        for func_name, stat in stats.items():
            _log.info(
                f"函数: {func_name} | 调用次数: {stat['count']} | "
                f"平均耗时: {stat['avg']:.4f} ms | "
                f"最小耗时: {stat['min']:.4f} ms | "
                f"最大耗时: {stat['max']:.4f} ms"
            )
        _log.info("==============================")

# 创建全局性能监控实例
perf_monitor = PerformanceMonitor()

# 性能监控装饰器
def monitor_performance(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        start_time = time.time()
        result = func(*args, **kwargs)
        end_time = time.time()
        execution_time = end_time - start_time
        perf_monitor.record_time(func.__name__, execution_time)
        return result
    return wrapper

# 添加项目根目录到sys.path
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, project_root)
_log.debug(f"添加项目根目录: {project_root}")

# 修复：把 modules/ 也放进 sys.path。modules/*.py 内部用的是"扁平导入"
# （如 `from logger_utils import get_logger`），只有 modules/ 本身在 sys.path 上
# 才能命中真实模块。此前按 README 记载的 `cd src && python main.py` 启动，会在
# import 期直接 ModuleNotFoundError 崩掉；而回归脚本恰好预置了 modules/，
# 于是掩盖了这一类问题（已纳入第七轮）。
# 用 append 而非 insert：让标准库始终优先，仅当名字无法解析时才落到 modules/。
_modules_dir = os.path.join(project_root, 'modules')
if _modules_dir not in sys.path:
    sys.path.append(_modules_dir)

# 直接导入模块
from modules.sprite_loader import SpriteLoader
from modules.dialogue_system import DialogueSystem
from modules.dialogue_ui import DialogueUI
from modules.weather_system import WeatherSystem
from modules.pet_ai import PetAI
from modules.desktop_interaction import DesktopInteraction
from modules.energy_hunger import EnergyHungerSystem
from modules.emotion_system import EmotionSystem
# ★ 第164轮：2.5D 跳跃的纯数学（零依赖）。只借它的"跳力/高度上限/助跑距离"
# 三个量，不在这里重建一套积分 —— 单一真源。
from modules import motion2d
# ★ 第165轮：运动能力档案（零依赖）。**倍率制** —— 1.0 就是上面那些全局常量本身，
# 所以"没档案的人物"乘法恒等，现有行为逐值不变。详见 modules/motion_profile.py 抬头。
from modules import motion_profile as motion_profile_mod
from modules.memory_system import MemorySystem
# ★ 第195轮：NPC 一人一库（用户：「ralsei 和其他人一样，是同级的那种」）。
#   懒加载 + LRU 上限，不随总人数增长而膨胀。
from modules.people_memory import PeopleMemoryBank, default_root as people_memory_root
from modules.customization_system import CustomizationSystem
from modules.social_growth_system import SocialGrowthSystem
from modules.entertainment_system import EntertainmentSystem
from modules.config_manager import ConfigManager

from modules.floor_manager import FloorManager
# ★ 第167轮：置顶走 SetWindowPos 的 HWND_TOPMOST/HWND_NOTOPMOST，
#   两个常量住在 floor_manager 模块里（不经 `FloorManager.` 取，它们是模块级）。
from modules import floor_manager as floor_manager_mod
from modules.api_client import create_client, WarmKeeper
from modules.ai_driver import AiActionDriver
from modules.command_manager import CommandManager
from modules.autonomous_agent import AutonomousAgent
from modules.sound_manager import SoundManager
# 小游戏控制器（H4/H5 Wave 1 · W1-3）：石头剪刀布 + 猜数字 7 个方法搬出上帝类。
# 只搬方法不搬状态 —— game_state 等仍在 __init__，控制器通过宿主引用读写。
from modules.games_controller import GamesController
from modules.video_controller import VideoController
from modules.spell_controller import SpellFlowController
from modules.hide_controller import HideAndSeekController
from modules.file_sheet_controller import FileSheetController
# 场景系统控制器：把「原作的世界搬到桌面上」这条需求的地基接上宿主。
# P0 阶段是空壳（只加载索引 + 存状态，不动任何画面）—— 用户要求「留好拓展接口」，
# 所以接口必须先真的在位、能被调、能过 G2，而不是只写在文档里。
from modules.scene_controller import SceneController
# 场景画布（第44轮 P1）：把 SceneController.plan_frame() 的绘制指令**真正画出来**。
# 这是"渲染层"的最后一跳 —— 前面 scene_system/scene_camera/scene_render 都只出数据，
# 没有消费者就是"函数写对了但产品用不上"（本项目最贵的坑，见记忆铁律 §4）。
from modules.scene_canvas import SceneCanvas, BubbleOverlay
# ---- NPC 本体渲染（第191轮）--------------------------------------------------
# 用户口径（逐字）：「动画又不是只有ralsei有，其他也做」「我说的所有都适用于任意角色，
#   不只是ralsei」⇒ 在场的人必须**真的看得见**，而不是只有坐标没有画面。
# 分工：`npc_body_render.NpcFrameBook` 读清单取帧；`BodyWindow` 一个小窗画一个人；
#   `NpcBodyLayer` 做窗口池与每帧同步。**层不认识相机与场景** —— 屏幕坐标由本文件算。
# ⚠️ 本模块**不 import** 本文件任何东西（防环），z 序走注入的 `floor_manager` 那条路。
from modules import npc_body_render as npc_body_render_mod
# ---- 灵魂（SOUL，第55轮）----------------------------------------------------
# 用户口径：「别换鼠标的样子了，改成可移动的那个灵魂图标…鼠标可拖拽灵魂，键盘可操控移动…
#   原先和你说的鼠标附身换成就是这个灵魂的功能…灵魂也可自由出入各个场景，
#   相当于这也是一个有互动的实体」
# 分工：
#   soul_entity  纯逻辑：位置/速度/按键/拖拽/钳制/场景位置簿/门控（零依赖，可离线回归）
#   soul_overlay 绘制：把 state 画成桌面上的那只 24×24 SOUL（独立顶层窗口）
#   src/main.py  组装：热键 / 每帧推进 / 键盘桥 / 与场景和可交互物的接线
# ⚠️ `SoulOverlay` 走**模块引用**（`soul_overlay_mod.SoulOverlay`）而不是直接名字导入：
#    第55轮要同时用到 `load_soul_sprites` 与 `direction_of_qt_key`，
#    三个名字混着导会让"这个函数到底在哪一层"变得说不清。
from modules import soul_entity as soul_entity_mod
from modules import soul_overlay as soul_overlay_mod
from modules.soul_overlay import load_soul_sprites
# ---- 幽灵（GHOST，第67轮）---------------------------------------------------
# 用户口径（第64轮原话）：「我把 chara 改了一下，就用红与黄.apk 里面的幽灵就好，
#   只有决心强的人能看到幽灵（ralsei 是个特例）」；
# 第66轮补裁定：N1 =「用和 kris 等人接触的时间算」、N2 =「定点距离」、
#   N3 =「接线时机你来看就好」（⇒ 本轮接线）。
# 分工（与灵魂同构，三层各管一段）：
#   ghost_system  纯逻辑：距离式 alpha / 上下浮动 / 决心门槛 / 接触时钟（零依赖，可离线回归）
#   ghost_overlay 绘制：把 state 画成桌面上那只定点幽灵（独立顶层窗口，**纯视觉不吃事件**）
#   src/main.py   组装：接触计时（谁在场）/ 每帧推进 / 显示与藏起 / 落盘
# ⚠️ `ghost_overlay` 从 `soul_overlay` **import** `virtual_screen_rect`（唯一实现，
#    契约①：禁用 `availableGeometry()`）；这里只做组装，不重复那 20 行。
from modules import ghost_system as ghost_system_mod
from modules import ghost_overlay as ghost_overlay_mod
# ---- 附身（POSSESSION，第82轮 R5）------------------------------------------
# 用户口径（第76轮需求锁定原话，逐字）：「交互键用Z（对 kris 和 firsk，niko 用
#   可以在征求他们同意的情况下附身（特效用原作的），也就是达到原作操控的功能）」。
# 分工（与灵魂同构，**判定与显示分开**）：
#   possession  纯逻辑：附身状态机（谁能直接附 / 谁要先问 / 方向键归谁 / 3px 步进）
#               —— 零依赖，可离线回归（`check82` 锁它）
#   src/main.py 组装：Z 键入口 / 每帧把方向键转给"当前操控对象" / 征求同意的对话
# ★★ 原作依据（第82轮 UTMT 反取证，物证 `第82轮-灵魂附身R5/_evidence/`）：
#   Z ⇄ `control_check_pressed(0)` → `event_user(0)`（`obj_mainchara_Step_0`）；
#   主角移动 = `obj_time.left/up/right/down` × 3 px/帧；灵魂移动 = 同一组布尔 × `global.sp`。
#   ⇒ 原作里的"操控谁"就是**同一套输入指向不同实体**，"附身"= 换消费方，不是新物理。
# ⚠️ 走**模块引用**（`possession_mod.PossessionState`），与 soul/ghost 同一纪律。
from modules import possession as possession_mod
# ---- 带路（ESCORT，第83轮 R6）---------------------------------------------
# 用户口径（第76轮需求锁定原话，逐字）：「R6 可请求角色带灵魂走」。
# ★ 本轮两条用户裁定（2026-10-03，逐字）：
#   「**新增 G 键**」＋「**完全照原作（直接置位）**」。
# 分工（与 R5 附身**并列但正交**）：
#   escort      纯逻辑：带路状态机（谁能带 / 谁要先问 / 轨迹延迟采样 / 直接置位）
#               —— 零依赖，可离线回归（`check83` 锁它）
#   src/main.py 组装：G 键入口 / 每帧把带路者位置压进轨迹并把灵魂置位 / 征求同意的对话
# ★★ 原作依据 / 以及"原作没有这条"的诚实标注：
#   机制照抄毛毛虫 —— `obj_caterpillarchara` 的 `remx[25]/remy[25]` +
#   `scr_makecaterpillar` 的 `target = 12 + (slot * 12)`（物证 `第46轮/_evidence/`）。
#   ⚠️ 但**方向与原作相反**：原作 `parent = obj_mainchara` 是**主角带路、队友跟随**；
#      R6 是**角色带路、灵魂跟随**；且原作**没有"灵魂"这个可被带领的实体**
#      （`obj_heart` 只在战斗界面）⇒ "灵魂"是本项目实体，R6 整体是**本项目扩展**。
#      ⇒ 注释与报告里**不许**写"原作就是这样"。
# ⚠️ 与 R5 **互斥**：两个状态机若同时"自认为在管主体位置"，会同帧两处写坐标
#    （"同一份规则两处算"是本项目最贵的坑）。裁决见 `init_escort` / `toggle_escort`。
from modules import escort as escort_mod
# ---- 剧情进度标记（PLOT MARK，第85轮 I10）----------------------------------
# 用户口径（第85轮，逐字）：「**别毁，就是已经过完剧情了就好**」。
# ★★ 原作真身（第85轮 UTMT 反编译 Deltarune ch1 逐字）：
#   `obj_npc_susiedark_Create_0`：`if (global.plot >= 30) { instance_destroy(); }`
#   —— 那是**出场门控**（剧情过了某点 ⇒ 该 NPC 不再生成），**不是删存档**。
# ⇒ 本项目**照用户口径收窄**：只记一个"已过完剧情"的标记，
#   **不做** `instance_destroy` 等价物、不删 NPC / 道具 / 存档、**不门控**。
# ★★★ 第86轮用户裁定（逐字）：「**那就别判定死亡，就全部放行就好**」
#   ⇒ 本项目**没有任何出场门控**（既不按进度、也不按生死）—— NPC 一律可出现；
#     第85轮设想的"生死门控"**作废**。此标记与出场**毫无关系**。
# 分工：
#   plot_mark   纯逻辑：标记表（key 归一 / 幂等写入 / 快照）—— 零依赖，可离线回归
#   src/main.py 组装：初始化 / 落盘（走 data_store 唯一入口）
from modules import plot_mark as plot_mark_mod
# 球容器（第50轮）：Ralsei 在光世界**必须被"扭蛋球"罩住**才能存身。
# 分工（三层各管一段，与场景系统同源）：
#   bubble_system  → 规则（谁能进 / 何时脱 / 4 向旋转 / 塑料滤镜参数），零依赖
#   scene_render   → 几何（球画在哪、多大、四层的绘制序）—— 纯数据
#   src/main.py    → 组装（谁在球里 → 交给渲染计划）+ 触发入口（toggle_bubble）
from modules import bubble_system as bubble_system_mod
from modules import scene_render as scene_render_mod
# ★★★ 第225轮：Outertale 电梯的乘坐动画（纯数据层：零 Qt、零项目内 import）。
#   规格真源 = `assets/elevator/_link.json`（74800ms 四拍 / 60px/s × 72s = 4320px）。
#   `main._update_scene_layer` 在乘坐期间用 `plan_ride()` **整段替换** plan。
from modules import elevator_ride as elevator_ride_mod
# ---- 道具 / 背包 / S 键菜单（第48轮）----------------------------------------
# 用户口径：「可互动的道具也要做到可以互动；道具效果不可带出当前章节的场景；
#   在其他场景使用非当前场景的道具就显示"一股神秘的力量阻止了你"；
#   游戏里的背包这类的通过 S 键实现的菜单也要应用哦，但，设置不应用」。
# 分工（**判定与显示严格分开**，见各模块 docstring）：
#   item_system   两个袋子 + 垃圾团 + 全部"能不能用"的判定（零依赖纯逻辑）
#   item_menu     状态机：按键 → MenuFrame（零 Qt，可离线回归）
#   item_menu_ui  绘制：MenuFrame → 屏幕面板（复用第44轮原作对话框框体）
#   item_interact 场景 objects → 可交互物（存档点/暗之泉/拾取，含数据缺口登记）
#   global_hotkey 全局热键（★ 只注册带修饰键的组合，绝不劫持裸字母）
from modules import item_system as item_system_mod
from modules import item_menu as item_menu_mod
from modules import item_menu_ui as item_menu_ui_mod
from modules import item_interact as item_interact_mod
from modules import global_hotkey as global_hotkey_mod
from modules import scene_system as scene_system_mod
# ★★★ 第112轮 #47：**门随实体靠近渐显**（只桌面 UT / 三角符文两扇）。
# 零依赖纯函数模块（`reveal_alpha` / `apply_to_objects`）—— 与 `possession` 同规格：
# 不 import Qt、不读文件、不持状态，回归套件可直接 import 单测。
from modules import door_reveal as door_reveal_mod
# 伙伴交互协议（第46轮）：`InteractBus`（= 原作 `global.interact` 全局锁）+
# `Interactable`（= 原作 `myinteract` 三态）。道具/场景可交互物都挂在这套协议上，
# 不另起一套 —— 那会让"对话时能不能点东西"出现两套互相不知道的锁。
from modules import companion as companion_mod
# NPC 交互链（第88轮）：原作「Z → 射线检测 → 触发交互」的等价物
# （`npc_interact`，零依赖纯几何）。★ 补的是第84轮清单里的 I3（被交互者转向主角）/
# I6（射线四段矩形）/ I9 的一半（朝向回落）—— 旧实现是"点对点最近距离"，
# 背对着人按交互键也会选中他，与原作手感不同。
from modules import npc_interact as npc_interact_mod
# NPC 分层 / 跟随策略 / 世界门控（第49~50轮，P0~P2 零接线骨架；★ 第55轮**接线**）
# 与 NPC 人设 / 独立记忆 / 跟随决策（★ 第55轮新增，零依赖纯逻辑）。
#
# ⚠️ 为什么用 `import ... as ..._mod` 而不是 `from ... import load_registry`：
#   两个模块都是"多处取用同一个名字"的形状，直接导入具体名字会让
#   **测试桩替换 / 后续改名**都要动多处调用点；模块引用只有一处（本行）。
from modules import npc_system as npc_system_mod
from modules import npc_persona as npc_persona_mod
# NPC 站位 / 游荡 / 编队 / 结对（★ 第56轮新增，零依赖纯逻辑）。
# ★ 与 `npc_system` **刻意分成两个模块**：后者管"能不能进这个世界"（政策），
#   前者管"他在这个世界里怎么走"（运动学）。混在一起会让
#   `verify_npc49` 的零依赖 AST 闸（A 段）面对一个体积翻倍的模块。
from modules import npc_placement as npc_placement_mod
# NPC 「自由生活」策略层（★ 第73轮新增，零依赖纯策略：场景特质 / 熟络度 / 传话 / 自主节拍）。
# ★ 与 `npc_system` 的分工：后者答"**能不能进这个世界**"（许可，第72轮），
#   本模块答"**进去了之后怎么过日子**"（行为）——"对场景有反应 / 循序渐进地熟起来 /
#   把自己知道的说给别人"。再糊回 `npc_system` 会让 49 轮那道零依赖 AST 闸面对一个
#   体积翻倍的模块（与 `npc_placement` 分出去的同一个理由）。
from modules import npc_life as npc_life_mod
# 场景寻路（第45轮）。★ 第113轮n 起【你还记得这些地方】从**原作门连接图**取
# 1 跳邻居 —— 这里只**读图**，不做路径搜索、不做决策（决策层是 `npc_roam`）。
# ★ 为什么要 import：`place_hint(near=)` 从第113轮j 起就是**预留未接线**的一块，
#   缺的正是"去哪儿问邻居"这一个出口。问 `scene_pathfind` 而不是另读一遍
#   `_room_graph.json`：那个文件的位置由 `room_graph_path()` 一处决定
#   （第105轮 `gen_routes105` 也按这个路径回写），另开一处就是两个真源。
from modules import scene_pathfind as scene_pathfind_mod
# ★★★ 第78轮：NPC 自主生活 · **层1 意图层**（零依赖纯函数：去哪 / 找谁 / 干什么 /
#   生活规划 / 睡哪）。用户口径（逐字）：「他们生活是生活，我和他们只是朋友，而不是
#   主导人…不会因为缺少一个人哪怕是我他们就不生活了」「去哪？找谁？干什么？生活规划
#   这类的事也是由各自的 AI 决定」「不是一到晚上就必须回自己家，也可以选择在朋友那
#   睡觉」「人味，人味，还 tm 是人味」。
#   ★ `decide()` 的签名里**没有** pet/user/player —— 这是 L2 的**结构保证**（见 `check78`）。
from modules import npc_intent as npc_intent_mod
# ★★★ 第113轮p：「他想去找谁」—— NPC 之间互相寻找的**偏好层**（用户 2026-10-27
#   「npc 之间寻找偏好也要有哦」）。零依赖、只读 `assets/npc/_seek.json`。
#   ★ 它同时补掉一个静默缺陷：`npc_intent._pick_friend` 原来把目的地设成
#     **随机可达点**（`_pick_reachable`），"说去看朋友"其实走到了别处。
#     这里把"那人在哪（`_npc_roam_friends` 的第三元素）"和"想找谁（本登记表）"
#     一起喂给 `decide()`。
from modules import npc_seek as npc_seek_mod
# ★★★ 第79轮：NPC 自主生活 · **层2 驻留层**（零依赖：把「静态归属」升级成
#   「静态归属 + 动态驻留覆盖」）。要解决的头号障碍：`_npc_seed_bodies()` 只在启动与
#   切场景时被调 ⇒「NPC = 当前场景的装饰」⇒ **用户不动，世界就冻住**（与 L2 正相反）。
#   ★ `enabled=False` 时 `step()` 零副作用 ⇒ 产品默认关时行为与第78轮逐字相同。
from modules import npc_roam as npc_roam_mod
# ★★★ 第113轮（§109.5「灵魂视角」）：NPC 自主生活 · **层5 差事**（零依赖）。
#   要解决的问题：`npc_roam` 只能表达"他自己想去哪"（**自发**）—— 不能表达
#   "**我派他去**哪办一件事、办完有结果"（用户口径：「我让 ralsei 去 oneshot 里
#   干什么事情，**他能去，干，然后产生结果**，甚至**我中途进去的时候也能看到过程**」
#   「那个可派 ralsei 做任务那个**只是个例子，任何人都可以**」）。
#   ★ 本模块**不 import 任何项目模块** —— 位置写入由宿主用 `roam.put()` 完成。
from modules import npc_errand as npc_errand_mod
# ★★★ 第81轮：NPC 自主生活 · **层4 存档**（零依赖：只 import 标准库，路径由调用方注入）。
#   要解决的问题：层1/2/3 的状态**只在内存** —— 桌宠一重启，`RoamState` 清空、
#   `Plan` 丢失 ⇒ NPC「昨天睡在朋友家」这件事第二天就不记得了，
#   `choose_sleep_scene(last_sleep=...)` 的降权永远拿不到值（形同虚设）。
#   ★ 本模块**不 import `data_store`**（初始化环，本项目栽过 4 次）——
#     路径由 `_npc_plan_file()` 这个调用方注入（与 `_ghost_state_path()` 同规）。
from modules import npc_plan_store as npc_plan_store_mod
# 事件台词（S7）：档位登记 / 提示词构造 / 首句截断 / 罐头去重，都是纯逻辑（无 Qt）
from modules.event_speech import (TIER_AI, EVENT_MAX_CHARS, RecentLinePicker,
                                  build_prompt, guard_reaction, pet_kind, tier_of,
                                  first_sentence, strip_action_parentheticals,
                                  # ★ 第136轮：自主开口的长度上限与截断都收到模块里
                                  #   （原来 main 里有一段自己写的 8 行截断 + 魔法数 40）
                                  fit_sentences, AUTO_SPEAK_MAX_CHARS,
                                  strip_head_hesitation,
                                  head_hesitation_hit,
                                  head_hesitation_pause_hit,
                                  set_head_hesitation_allowance,
                                  looks_out_of_character, looks_like_assistant_speak,
                                  # ★ 第132轮：元话语泄漏（念规则/引模板/括注自评）
                                  looks_like_meta_leak,
                                  # ★ 第190轮：括号动作 → 情绪键（用户：括号内容
                                  #   要用表情/动画表示；`难匹配也得匹配` ⇒ 永远有值）
                                  acts_to_emotion)
# ★★ 宠物手势判定（第75轮 B3）：**唯一真源**。
# 改造前 `mousePressEvent` / `mouseMoveEvent` / `mouseReleaseEvent` /
# `mouseDoubleClickEvent` 各写了一份"部位识别 + 手势识别"（含 `get_ralsei_body_part`
# 与 `_pet_detection_state` 状态机，约 666 行），与 `modules/pet_interaction.py`
# 功能重叠。第75轮统一到模块：主窗口只负责
#   ① 把 `event.pos()` 转成"相对精灵的像素" 交给 tracker；
#   ② 拿回 `PetEvent` 后按 `(body_part, gesture)` 查表执行（情绪/动画/台词）。
# 那一份手写判定**已删除** —— 不要再写第三份。
# ★★★ 第226轮（用户口径）：「把那个对各部位的互动删掉，就比如什么摸头这类的删掉就好，
#   只有点击他这样的能察觉到就是了（当然，只是察觉到，不是对部位的特殊互动）」
#   ⇒ 主窗口只认 `Gesture.PUSH`（单击）→ 通用 `poke_default`；
#     `kind_for` / `STROKE_EMOTIONS` / `STROKE_POOL` / `STROKE_POOL_OTHER` 不再导入
#     （部位手势表仍在 `pet_interaction` 里，但产品不再消费）。
from modules.pet_interaction import (PetInteractionTracker, PetEvent, BodyPart,
                                     Gesture, RESPONSE_SPEC)
# 联网搜索摘要：依赖 beautifulsoup4。改为"可选导入"而不是整段注释掉——
# 原写法让整个模块变成永远不可达的死代码（需求"能上网"缺一环），
# 且一旦有人取消注释而环境没有 bs4，程序会在 import 期直接崩溃。
try:
    from modules.search_summarizer import SearchSummarizer
except Exception as _e:  # ImportError / 依赖缺失 / 模块内异常
    SearchSummarizer = None
    _log.warning("联网搜索摘要模块不可用（缺少 beautifulsoup4？已降级）: %s", _e)


# 关系演进（第二十轮）：可选导入 —— 与上面 search_summarizer 同一条纪律。
# 关系模块挂了不该让整个程序起不来，退化成 None（链路里所有取用处都有 None 判断）。
try:
    from modules.relationship import Relationship as _Relationship
except Exception as _e:
    _Relationship = None
    _log.warning("关系演进模块不可用（已降级为无关系态）: %s", _e)


def _make_relationship():
    """造一个关系实例：存盘路径走 data_store（唯一存储入口），取不到就退内存态。

    为什么不在模块里直接 import data_store：data_store 会反向依赖 memory 层，
    而关系模块要在启动早期可用 —— 这是**初始化环**，本项目已踩过 4 次。
    所以路径由**调用方注入**（与 event_speech.py「禁止 import 项目内模块」同源）。
    """
    if _Relationship is None:
        return None
    path = None
    try:
        import data_store
        path = data_store.app_file(RalseiPet.RELATIONSHIP_FILE)
    except Exception as e:
        _log.debug("关系存储路径不可用，改用内存态: %s", e)
    try:
        return _Relationship(path=path)
    except Exception as e:
        _log.warning("关系模块初始化失败（已降级为无关系态）: %s", e)
        return None


# ---------------------------------------------------------------- 预热（B8）
def prewarm_order(ids, team=(), here=()):
    """★ 第74轮（B8）：NPC 预热顺序 —— **主角团 → 当前场景在场的 → 其余全部**。

    用户口径原话：「开场先检测周围有哪些 NPC，优先给他们预热，或是在启动程序的
    时候就预热，没有什么常聊这类的，尽量全预热」＋「**先预热主角团**」。
    ⇒ 刻意**不挑**"常聊的 2~3 人"（那是我的旧建议，用户否了）：就按这三档排队，
      用户一开口就让路（见 `RalseiPet._prewarm_should_yield`）。

    纯函数（只排序、不碰 App、不碰网络）⇒ 可单独断言，不受真机/模型影响。

    :param ids:  候选 id（进来什么顺序都不影响结果）
    :param team: 主角团 id。真源 = `_placement.json` 的 `groups[id=party].members`；
                 团内按**给定顺序**（= 队伍顺序 kris → susie → ralsei）
    :param here: 当前场景在场的 id。真源 = `npc_bodies`（见 `_npc_life_ids`）
    """
    team_index = {}
    for i, n in enumerate(team or ()):
        if isinstance(n, str) and n and n not in team_index:
            team_index[n] = i
    here_set = set(h for h in (here or ()) if isinstance(h, str) and h)

    def _key(n):
        i = team_index.get(n)
        if i is not None:
            return (0, i, n)        # ① 主角团（最先）
        if n in here_set:
            return (1, 0, n)        # ② 当前场景在场的
        return (2, 0, n)            # ③ 其余全部（"尽量全预热"）

    return sorted((n for n in (ids or ()) if isinstance(n, str) and n), key=_key)


#: Ralsei 自己那条训练纠正块的标题。
#: ★ 用**第一人称**（"我"），不是 NPC 那边的「这个角色容易犯的毛病」：
#:   Ralsei 的人设通篇第一人称，混一句第三人称的标题会让模型把"这个角色"
#:   当成别人来演 —— 第75轮的教训就是"多写一句措辞就能改掉说话方式"。
PATCH_HEADER_RALSEI = '【我容易犯的毛病（照着改）】'


def _with_ralsei_patch(system):
    """把 `patches["ralsei"]` 追加到 system 尾部；没有纠正就**原样返回**。

    为什么 Ralsei 也要这条：训练卡是为**全部 96 位**角色产出的，NPC 那边
    `build_system_prompt()` 早就把它拼进 system 了，只有主宠因为走
    `speaker == 'ralsei'` 的老路径而**从来没读过**（第134轮登记的缺口）。
    这条 patch 是三句实测纠正：① 一次最多两三句；② 只认原作里真有的名字；
    ③ 不要自己造人名（「凯斯恩」这种把两个名字拼起来的说法）。人设正文里 ② ③ 一个字都没有。

    ★★ 为什么是**模块级函数**而不是 `RalseiPet` 的方法：`chat_with_ai` 会被回归套件
      在 `SimpleNamespace` 桩上直接调用，桩只手工绑了少数方法（`_build_persona_prompt`
      等）。第一版写成方法后，`s7_event_speech F1` 当场 `AttributeError` 崩掉 ——
      这跟 `_build_persona_prompt` 的 docstring 里那条"只依赖类属性与局部量"是同一条约束。
    ★★ 为什么单独一个函数、而不是在调用点写 `system + ...`：两处调用点
      （对话 / 预热）**必须逐字同源**，否则预热喂的 system 比真实请求短，
      那 160 字每轮都要重新 prefill，预热白做一半。判据也能直接调它，不必搭 Qt 桩。
    ★ 为什么在**调用点**追加、而不是并进 `_build_persona_prompt()`：
      那个方法的契约是"读到的就是 persona 文件**全文**"（`persona_chat B8` 守着），
      而本块是**训练产出的增量**，来源不同（`_training/_index.json`）。
      混在一起以后就说不清"这句到底是有证据的纠正，还是原始设定"——
      这正是 `npc_persona.training_patch` 与 `relation_patch` 分家的同一条理由。
    ★ 读不到时返回原文，绝不塞默认文案：没有实测依据的一句话**会改变**角色的
      说话方式（`npc_persona.training_patch` 的 docstring 里已写死这条）。
    """
    base = system if isinstance(system, str) else ''
    try:
        patch = npc_persona_mod.training_patch('ralsei')
    except Exception as e:
        _log.debug('训练纠正读取失败（按无纠正处理）: %s', e)
        patch = ''
    patch = (patch or '').strip()
    if not patch:
        return base
    return base + '\n\n' + PATCH_HEADER_RALSEI + '\n' + patch


def _errand_same_job(prev, dest_scene, what):
    u"""旧差事与新派的**是不是同一件事**（同一件事重说一遍 ≠ 改派）。

    ★ 为什么要判（第154轮实测）：用户把同一句话再说一遍（"让 ralsei 去
      oneshot 擦柜台" ×2）⇒ `ErrandBoard.assign` 会**重新计时**，但地点与
      事由一个字段都没变 ⇒ 这时写「我本来要去 A 办甲，又被派去 A 办甲了」
      是**自相矛盾**的记忆，比不记更糟：他以后会把"用户说了两遍"记成
      "自己被改派过"。
    ★ 只比**地点 + 事由**：同一地点换一件事（擦柜台 → 收杯子）是**真的改派**，
      不能一起吃掉（`check154 A8b` 就是防判据写成"同一个地方就都算同一件"）。
    ★ 为什么是**模块级函数**、不是方法：`assign_errand` 与 `_errand_ack`
      两处都要用，而它是**纯判断**、不该问 `self` 要；写成方法会让第150~153轮
      那些只挂产品函数的轻宿主当场 `AttributeError`（§152.7 同款）。
    """
    if prev is None:
        return False
    _p_what = getattr(prev, 'what', u'') or u''
    _n_what = what if isinstance(what, str) else u''
    return (getattr(prev, 'dest_scene', None) == dest_scene
            and _p_what == _n_what)


# ---------------------------------------------------------------- 欠账（第156轮）

#: 欠账只提 **一天内** 的 —— 陈年旧账挂在嘴边就成了噪声。
ERRAND_GIVEN_UP_TTL = 86400.0

#: 欠账最多记 8 件（再多就没法在一句话里说清，也不是人话）。
ERRAND_GIVEN_UP_MAX = 8


def _errand_item_txt(dest, what):
    u"""一件欠账的人话说法：「去 X 办「甲」」/「去 X 走一趟」（事由为空时）。"""
    _w = what if isinstance(what, str) else u''
    return (u'去 %s 办「%s」' % (dest, _w)) if _w else (u'去 %s 走一趟' % (dest,))


def _errand_given_up_add(owner, npc_id, dest, what, now=None):
    u"""把「这件还没办完就被改派挤掉了」记进 `owner._errand_given_up`。

    ★★ 为什么是**模块级**、不是方法：`assign_errand` 是**产品函数**，第150~155轮
      那些轻宿主都直接挂它（`assign_errand = RalseiPet.assign_errand`）。方法一加，
      宿主没有它 ⇒ 调到这里当场 `AttributeError`；而这类异常常被 `except` 吞掉，
      症状是"什么都没发生"（第152轮踩过一模一样的）。模块级只按鸭子类型读 `owner`，
      宿主**一行都不用改**。
    ★ 表不在就**就地建**：`getattr` 拿不到时新建一个挂回去 —— 这样"忘了在
      `__init__` 预声明"也不会炸（预声明仍要写，别依赖这条兜底）。
    ★ **去重**：同一（地点 + 事由）只留最近一次（他被派回同一件事不该记两笔）。
    """
    # ★★ 第159轮：空白 id 不记欠账（否则欠账表里多一个看不见的槽）。
    if not isinstance(npc_id, str) or not npc_id \
            or npc_id != npc_id.strip():
        return
    tbl = getattr(owner, '_errand_given_up', None)
    if not isinstance(tbl, dict):
        tbl = {}
        try:
            setattr(owner, '_errand_given_up', tbl)
        except Exception:
            return
    try:
        now = float(now) if now is not None else time.time()
    except (TypeError, ValueError):
        now = time.time()
    items = tbl.get(npc_id)
    if not isinstance(items, list):
        items = []
    items = [it for it in items
             if not (isinstance(it, tuple) and len(it) >= 3
                     and it[1] == dest and it[2] == what)]
    items.append((now, dest, what if isinstance(what, str) else u''))
    if len(items) > ERRAND_GIVEN_UP_MAX:
        items = items[-ERRAND_GIVEN_UP_MAX:]
    tbl[npc_id] = items


def _errand_given_up_of(owner, npc_id, now=None):
    u"""他手上**还没办完就被叫走**的那几件 `[(dest, what), ...]`（老 → 新）。

    ★ TTL：只返**一天内**的。超过就当它已经淡出（记忆里仍有那几句原话）。
    """
    tbl = getattr(owner, '_errand_given_up', None)
    if not isinstance(tbl, dict):
        return []
    items = tbl.get(npc_id)
    if not isinstance(items, list):
        return []
    try:
        now = float(now) if now is not None else time.time()
    except (TypeError, ValueError):
        now = time.time()
    out = []
    for it in items:
        if not (isinstance(it, tuple) and len(it) >= 3):
            continue
        ts, dest, what = it[0], it[1], it[2]
        try:
            if now - float(ts) > ERRAND_GIVEN_UP_TTL:
                continue
        except (TypeError, ValueError):
            pass
        out.append((dest, what))
    return out


def _npc_nearest_visible_point(scene_id, entry, box, k=0, step=16.0):
    """★ 第230轮：无 marker 时的落点 —— 从房间中心向外找**最近的可站点**。

    用户口径（审计第 13 条）：「无 marker 回退最近可见点」。
    ★ 判据 = `scene_walk.blocks_at`（与主角走路**同一套**障碍表
      `assets/scenes/_obstacles.ch*.json`）：中心点被家具 / 墙挡住 ⇒
      螺旋向外（步长 `step`，半径 0..12 圈）找第一个不被挡的点；
      找不到 / 读不到障碍表 / 非房间场景 ⇒ 原样回几何中心（能力降级，
      不编坐标）。
    ★★ 第231轮：加 `k` —— 同场景**第 k 个**访客取螺旋序里的第 k 个可站点。
      起因：`oneshot.mainline.FINALE` 一间房住了 21 个 OneShot 角色（`home`
      相同）、没有 marker ⇒ 21 个人会全叠在几何中心那一个点上（只看得见
      最后一个）。跨作品场景没有障碍表 ⇒ `obs = []` 也照样按螺旋散开。
    """
    if box is None:
        return (0.0, 0.0)
    cx, cy = box.w / 2.0, box.h / 2.0
    try:
        k = max(0, int(k))
    except (TypeError, ValueError):
        k = 0
    try:
        step = float(step)
    except (TypeError, ValueError):
        step = 16.0
    if step <= 0.0:
        step = 16.0
    obs = []
    _sw = None
    try:
        from modules import scene_walk as _sw
    except Exception:
        _sw = None
    try:
        ch = entry.get('chapter_id') if isinstance(entry, dict) else None
        rid = entry.get('original_room_id') if isinstance(entry, dict) else None
        if not isinstance(ch, str) or not ch or rid is None:
            return cx, cy
        if _sw is not None and ch.startswith('ch'):
            obs = _sw.room_obstacles(int(ch[2:]), rid) or []
    except Exception as e:
        _log.debug('无 marker 落点：障碍表读取失败（按无障碍处理）: %s', e)
        obs = []
    found = 0
    for r in range(0, 13):
        if r == 0:
            ring = [(0, 0)]
        else:
            ring = [(dx, dy) for dx in range(-r, r + 1) for dy in (-r, r)]
            ring += [(dx, dy) for dy in range(-r + 1, r) for dx in (-r, r)]
        for dx, dy in ring:
            px = cx + dx * step
            py = cy + dy * step
            if not (box.x0 <= px <= box.x1 and box.y0 <= py <= box.y1):
                continue
            if obs and _sw is not None and _sw.blocks_at(obs, px, py):
                continue
            if found == k:
                return px, py
            found += 1
    return cx, cy


def _errand_outsource_pick(owner, npc_id, dest_scene):
    u"""挑一个能接外包的人（第229轮）。没有 ⇒ `None`。

    ★ 条件：不是自己 / 手上没有在办 / 过得了世界门控（`owner._npc_errand_gate`）。
    ★ 排序：**同世界优先**（`dest_scene` 与他的当前场景同前缀），再按 id ——
      确定性，不掷骰（掷骰只决定"要不要外包"，不决定"找谁"）。
    ★★ 为什么是**模块级函数**、不是方法（与 `_errand_given_up_add` 同一条理由）：
      第150~158轮那些轻宿主直接挂 `assign_errand = RalseiPet.assign_errand`，
      桩上没有这个属性 ⇒ 写成 `self._errand_outsource_pick(...)` 会 `AttributeError`
      （被 `_npc_errand_demo` 的 `except` 吞掉 ⇒ 症状是"示范差事派不出去"）。
    """
    reg = getattr(owner, 'npc_registry', None)
    board = getattr(owner, 'npc_errand', None)
    if reg is None or board is None:
        return None
    try:
        items = list(reg.all())
    except Exception as e:
        _log.debug('外包候选：名册读不出来（按无候选处理）: %s', e)
        return None
    world = (dest_scene or '').split('.', 1)[0]
    cands = []
    for npc in items:
        nid = getattr(npc, 'id', None)
        if not isinstance(nid, str) or not nid or nid == npc_id:
            continue
        if board.active_of(nid) is not None:
            continue
        try:
            ok, _why = owner._npc_errand_gate(nid, dest_scene)
        except Exception:
            ok = False
        if not ok:
            continue
        here = ''
        try:
            roam = getattr(owner, 'npc_roam', None)
            cur = roam.get(nid) if roam is not None else None
            here = getattr(cur, 'scene', '') or ''
        except Exception:
            here = ''
        same = 0 if (world and here.split('.', 1)[0] == world) else 1
        cands.append((same, nid))
    if not cands:
        return None
    cands.sort()
    return cands[0][1]


def _errand_try_outsource(owner, npc_id, dest_scene, what, now, errand):
    u"""派完之后试一次**外包**（第229轮）。成功 ⇒ 返回接手人那条 `Errand`；否则 `None`。

    ★ 只认**实例上真有** `NPC_ERRAND_OUTSOURCE` 的宿主（轻宿主桩没有 ⇒ 不外包）。
    ★ 原被派者那条**撤掉**（`board.abort`）—— 活已经转手，不撤的话他会被
      每拍压向目的地（`working_positions()` 里还有他）。
    """
    board = getattr(owner, 'npc_errand', None)
    if board is None or not getattr(board, 'enabled', False):
        return None
    if not getattr(owner, 'NPC_ERRAND_OUTSOURCE', False):
        return None
    if errand is None:
        return None
    to_npc = _errand_outsource_pick(owner, npc_id, dest_scene)
    if not to_npc:
        return None
    try:
        travel = max(0.0, float(errand.arrive_at) - float(errand.start))
        work = max(0.0, float(errand.finish_at) - float(errand.arrive_at))
    except Exception:
        travel = npc_errand_mod.DEFAULT_TRAVEL_SECONDS
        work = npc_errand_mod.DEFAULT_WORK_SECONDS
    try:
        new = board.outsource(now, npc_id, to_npc, dest_scene, what,
                              travel=travel, work=work,
                              result=(getattr(errand, 'custom_result', '') or None))
    except Exception as e:
        _log.debug('外包失败（按不外包处理）: %s', e)
        return None
    if new is None:
        return None
    board.abort(npc_id)
    _to = owner.npc_label(to_npc) or to_npc
    _txt = (u'「%s」' % what) if what else u'走一趟'
    owner._npc_errand_note(npc_id, u'我把%s交给 %s 去办了' % (_txt, _to))
    _log.info('外包：%s 把「%s」交给 %s（%s）', npc_id, what, to_npc, dest_scene)
    return new


def _errand_backlog_brief(owner, npc_id, now=None):
    u"""欠账折成**一句**系统提示（没有 ⇒ `''`）。

    ★★ 返回 `''` 时调用方**一个字都不加** ⇒ 没被派过差事的人 prompt 逐字不变
      （零回归：`check156 B3` 与全量回归一起守）。
    ★ 台词一个字不写死 —— 只说事实（欠着哪几件），提不提由模型定（第114轮口径）。
    """
    items = _errand_given_up_of(owner, npc_id, now=now)
    if not items:
        return u''
    _txt = u'、'.join(_errand_item_txt(d, w) for d, w in items)
    return (u'（你手上还有 %d 件没办完就被叫走的事：%s。'
            u'要不要提、怎么提由你自己决定；别提这条提示。）'
            % (len(items), _txt))


# ---------------------------------------------------------------- 欠账落盘（第157轮）
#
# ★★★ 为什么要落盘：第156轮把欠账挂进了 prompt 尾部（解决了"窗口裁掉"），但它**只存内存**
#   —— 重启就没了。改前实测（`probe157 --before`）：派三次 → 落盘 → 新宿主读回，
#   **在办差事 1 条（活了）、欠账 0 件（死了）**；而"靠记忆兜底"也不成立：
#   重启后再聊 12 句，两件欠账**都出窗**（`history_block` 只取最后 12 条）。
#   ⇒ 用户口径「按照人类的逻辑来就好」：人会记得"我手上还欠着两件事"，
#     不会因为睡了一觉就忘干净。

def _errand_given_up_dump(owner, now=None):
    u"""把欠账表折成**能写进 JSON 的形状**：`{npc_id: [[ts, dest, what], ...]}`。

    ★★ 为什么不直接在 `ErrandBoard.to_dict()` 里加这个键：`npc_errand.py` 是**机制层**，
      它不该认识"欠账"这种人类叙事（`check156 C7` 守着"机制层里不出现 given_up"，
      `ErrandBoard` 的 docstring 也写着"本模块不认识主角"）。落盘由**宿主**组织：
      `_ErrandDoc` 把 board 的形状原样拿过来、再补一个键 ⇒ 机制层一个字节不用改。
    ★ **只写一天内的**（与 `_errand_given_up_of` 同一个 TTL）：过期账不落盘
      ⇒ 文件不随时间膨胀（否则一天改派几十次，档里会攒一堆永远不再提的名字）。
    """
    tbl = getattr(owner, '_errand_given_up', None)
    if not isinstance(tbl, dict):
        return {}
    try:
        now = float(now) if now is not None else time.time()
    except (TypeError, ValueError):
        now = time.time()
    out = {}
    for nid in list(tbl.keys()):
        if not (isinstance(nid, str) and nid):
            continue
        items = tbl.get(nid)
        if not isinstance(items, list):
            continue
        keep = []
        for it in items:
            if not (isinstance(it, tuple) and len(it) >= 3):
                continue
            dest, what = it[1], it[2]
            try:
                ts = float(it[0])
            except (TypeError, ValueError):
                continue
            if now - ts > ERRAND_GIVEN_UP_TTL:
                continue
            if not (isinstance(dest, str) and dest):
                continue
            keep.append([ts, dest, what if isinstance(what, str) else u''])
        if keep:
            out[nid] = keep[-ERRAND_GIVEN_UP_MAX:]
    return out


def _errand_given_up_restore(owner, raw, now=None):
    u"""从存档里把欠账读回 `owner._errand_given_up` → 恢复了几件（**绝不抛**）。

    ★★★ **JSON 里没有 tuple**：写下去是 `[[ts, dest, what], ...]`，读回来是 **list**。
      而 `_errand_given_up_of` 只认 `tuple`（`isinstance(it, tuple)`）⇒ 不转就
      **静默全丢**：盘上明明有、界面上永远不提（"写盘能过、读回静默为空"的经典坑）。
      `check157 A2` 专门钉它。
    ★ 容错口径与 `Errand.from_dict` 一致：**坏一条丢一条**，不半成品还原
      （宁可少提一件旧账，也不要整个欠账表变成垃圾）。
    """
    tbl = getattr(owner, '_errand_given_up', None)
    if not isinstance(tbl, dict):
        tbl = {}
        try:
            setattr(owner, '_errand_given_up', tbl)
        except Exception:
            return 0
    if not isinstance(raw, dict):
        return 0
    try:
        now = float(now) if now is not None else time.time()
    except (TypeError, ValueError):
        now = time.time()
    n = 0
    for nid in list(raw.keys()):
        if not (isinstance(nid, str) and nid):
            continue
        items = raw.get(nid)
        if not isinstance(items, list):
            continue
        rows = []
        for it in items:
            # ★ 这里收 `list` **和** `tuple`：盘上是 list，但单测/内存里可能是 tuple。
            if not (isinstance(it, (list, tuple)) and len(it) >= 3):
                continue
            try:
                ts = float(it[0])
            except (TypeError, ValueError):
                continue
            if now - ts > ERRAND_GIVEN_UP_TTL:
                continue
            dest = it[1]
            if not (isinstance(dest, str) and dest):
                continue
            what = it[2] if isinstance(it[2], str) else u''
            rows.append((ts, dest, what))      # ★★ 转回 **tuple**（关键）
        if rows:
            tbl[nid] = rows[-ERRAND_GIVEN_UP_MAX:]
            n += len(tbl[nid])
    return n


class _ErrandDoc(object):
    u"""落盘用的**一次性文档**：`ErrandBoard` 的原有形状 + 一个 `given_up` 键。

    ★ 为什么用一个包装对象、而不是直接改 `ErrandBoard.to_dict()`：
      ① 机制层零改动（`check156 C7` / `check150 G` 都不用改判据）；
      ② `ErrandBoard.from_dict` 本来就会**忽略**它不认识的键
         ⇒ 新旧档案**双向兼容**：
           · 老档（无 `given_up`）→ 读回空账（= 第156轮的行为，不炸）；
           · 新档被老版本产品读 → board 照常，`given_up` 被忽略（不炸）。
    ★ `npc_plan_store.save()` 只要求对方有 `to_dict()`，这个类正好满足
      ⇒ 原子写（`.tmp` + `os.replace`）照旧复用，不另写一套写盘。
    """

    __slots__ = ('_board', '_given_up')

    def __init__(self, board, given_up):
        self._board = board
        self._given_up = given_up if isinstance(given_up, dict) else {}

    def to_dict(self):
        d = self._board.to_dict() if self._board is not None else {}
        if not isinstance(d, dict):
            d = {}
        d['given_up'] = self._given_up
        return d


class _ItemBubbleHandle(object):
    u"""`_item_prop_present` 返回的**对话句柄**（原作 `mydialoguer` 的等价物）。

    ★★★ 第220轮（X2 / 修第218轮诊断 R2）：此前 `_item_prop_present` 返回的是台词原文
    （非空 str），而 `Interactable.dialog_done()` 判的是 `not self.dialog` ——
    str 恒真 ⇒ `dialog_done()` 恒 False ⇒ `update(dt)` 永远走不到"解锁"那一步
    （`item_interact` 的存档点 / 可读物 / 调查物 / 拾取提示全中招：
    读一次可读物，全局交互锁就再也不放）。

    本类把"对话句柄"语义补齐：**只有这句话还在展示时才为真**，任一发生即为假：
      ① 被新的一条提示顶掉（宿主 `_item_bubble_seq` 这个世代盒的号变了）；
      ② 展示完了（打字机停了、流式结束了、轮到它的那一页也翻到了，
         且前台 `typing_text` 已经不是这句 —— 被别人说话/用户回显挤掉同样算完）；
      ③ 气泡被收起（`hide_dialogue()` 会 `stop_typing()` + 停翻页计时）。
    ⇒ `dialog_done()` 在展示完后变真，`_tick_item_props()` 的 `update(0.03)`
      随即释放全局锁（并进入 5 帧冷却）。

    ★ 刻意**不**拿 `dialogue_ui.isVisible()` 当唯一判据：离屏/未显示的宿主里
      `isVisible()` 恒 False，那会让"交互发生了"都判成 False（如实说成没发生）。
    ★ 只持有世代盒（宿主的一个单元素 list），**不持有宿主本身** —— 免得
      pet → item_props → prop → dialog → pet 绕出一个循环引用。
    """

    __slots__ = ('_ui', '_seq', '_text', '_box')

    def __init__(self, ui, seq, text, seq_box=None):
        self._ui = ui
        self._seq = seq
        self._text = text if isinstance(text, str) else str(text or '')
        self._box = seq_box

    def __bool__(self):
        try:
            if self._box is not None and int(self._box[0]) != self._seq:
                return False
            ui = self._ui
            if ui is None:
                return False
            if getattr(ui, 'typing_text', None) != self._text:
                return False
            if bool(getattr(ui, 'is_typing', False)):
                return True
            if bool(getattr(ui, '_streaming', False)):
                return True
            try:
                _tp = int(getattr(ui, '_typing_page', -1))
                _pi = int(getattr(ui, '_page_idx', 0))
            except (TypeError, ValueError):
                return False
            if _tp > _pi:
                # 这句话排在旁白页后面、还没轮到它开打 —— 翻页计时在走才算"还在展示"
                _t = getattr(ui, '_page_timer', None)
                try:
                    return bool(_t is not None and _t.isActive())
                except Exception:
                    return False
            return False
        except Exception:
            return False

    def __str__(self):
        return self._text

    def __repr__(self):
        try:
            return '<_ItemBubbleHandle seq=%s alive=%s text=%r>' % (
                self._seq, bool(self), self._text[:24])
        except Exception:
            return '<_ItemBubbleHandle>'


class RalseiPet(QMainWindow):
    # 跨线程 API 结果信号：(response, callback) —— 工作线程 emit，主线程槽处理，
    # 避免线程内 QTimer.singleShot 因无 Qt 事件循环导致回调永不触发
    _api_result = pyqtSignal(object, object)

    # 跨线程流式分片信号：(generation, chunk) —— S8 流式输出用。
    # 第一个参数是"世代号"：用户已经问了新问题时，旧请求的尾巴不该再往对话框写字。
    # chunk 为 None 表示"作废已显示的内容"（护栏判退 → 要重采样了）。
    _api_delta = pyqtSignal(object, object)

    # 跨线程 AI 降级提示信号（第208轮）：本地 AI 探活失败时在主线程弹一次气泡提示
    _ai_notice = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        
        # 加载配置文件
        self.config_manager = ConfigManager()
        
        # 本地 AI 接入准备（api_client 工厂，见 modules/api_client.py）
        api_config = self.config_manager.get_api_config()
        self.api_enabled = api_config['enabled']
        self.api_client = None
        self.api_config = api_config
        # 保温看门狗（第58轮）：把 keep_alive 立到"模型载入实例"上，见 _sync_warm_keeper。
        # 先置 None —— 下面 init_systems() 里拿到真 client 之后再按配置启起来。
        self._warm_keeper = None
        #: 启动预热只做一次（QTimer 迟到触发/重复调用都不该重复发包）
        self._prewarm_started = False
        
        self.init_ui()
        self.load_resources()
        self.init_systems()
        self.init_animation()
        self.init_movement()
        self.init_timers()
        
        # 连接跨线程 API 结果信号（必须在 handle_api_response 依赖的对象初始化后）
        self._api_result.connect(self._on_api_result)
        # 流式分片信号（S8）：工作线程 → 主线程 → 对话框打字机
        self._api_delta.connect(self._on_api_delta)
        # AI 降级提示信号（第208轮）：本地 AI 探活失败 → 主线程气泡提示一次
        self._ai_notice.connect(self._on_ai_notice)
        self._ai_notice_last = 0.0
        self._ai_delta_sink = None    # 当前请求的流式接收方（只在主线程读写）
        self._ai_delta_gen = 0        # 请求世代号：每次发起新请求 +1（分片身份）
        # ★ 第74轮（B9）：**槽世代** —— 只有"带流式接收方"的请求才会推进它。
        #   后台请求（事件台词 / 跟随决策 / 自主发言）不带 on_delta，以前会把自己
        #   （None）覆盖进 sink 槽、并顺带把世代号 +1，导致前台正在流式的那条请求
        #   后续分片全被判过期丢弃（第58轮实测 42 次里 17 次"零分片"）。
        self._ai_delta_sink_gen = 0
        # 事件台词（S7）：罐头去重器 / 事件世代号 / 上次走 AI 的时刻（频率闸）/
        # "上一个事件还在等 AI" 标记（防叠加请求）
        self._event_line_picker = RecentLinePicker()
        self._event_speak_gen = 0
        self._event_speak_last = None
        self._event_speaking = False
        
        # 注册退出处理函数
        import atexit
        atexit.register(self.cleanup_on_exit)
        
        # 游戏相关状态
        self.game_state = {
            "is_playing": False,
            "game_type": None,
            "game_round": 0,
            "player_score": 0,
            "ralsei_score": 0,
            "game_history": [],
            "total_games": 0,
            "total_wins": 0,
            "total_losses": 0,
            "total_ties": 0,
            "best_streak": 0,
            "current_streak": 0
        }
        
        # 石头剪刀布游戏的选项
        self.rock_paper_scissors_options = ["石头", "剪刀", "布"]
        
        # 猜数字游戏相关
        self.guess_number_game = {
            "target_number": 0,
            "min_number": 1,
            "max_number": 100,
            "attempts": 0,
            "max_attempts": 7
        }
        
        # 系统托盘恢复入口（"隐藏"菜单后唯一的找回途径，见 _hide_ralsei）
        self._tray = None
        self._setup_tray()
    
    # ------------------------------------------------------------------
    # 「转发壳 + 宿主 API」口径的转发机制（H4/H5 Wave 1）
    #
    # 被搬进控制器的宿主方法（如 RalseiPet.start_rock_paper_scissors）在这里
    # **不再定义**；`__getattr__` 把找不到的属性转给控制器实例。于是
    # `play_game` / `update_stats` / `dialogue_ui.parent.*` 三处调用点
    # **一个字符都不用改**，拿到的仍是绑定到控制器的同一个方法对象。
    #
    # 为什么需要它（而不是在类里写 7 个 def 转发）：
    #   ① 少写 7 个只有一行的 def，也少 7 处随方法改名而漂移的风险点；
    #   ② **自愈能力**：控制器后续加方法，宿主自动可见 —— 这个项目最贵的坑是
    #      「函数写对了但产品用不上」，集中转发把这类漏接线压到零。
    #
    # 安全边界（三条，缺一不可）：
    #   1. 只转发 `__dict__` 里**真的存在**的控制器实例 —— 用
    #      `self.__dict__.get('games')` 而不是 `self.games`：后者会递归回
    #      `__getattr__`，在 `self.games` 尚未赋值时（`__init__` 早期、或 unpickle
    #      / 拷贝构造）造成无限递归 → RecursionError。
    #   2. `hasattr(ctrl, name)` 而非 `name in dir(ctrl)`：前者才走描述符协议，
    #      `@property` / 动态 `__getattr__` 都能被正确识别。
    #   3. 取不到就抛**原始的** `AttributeError(name)`，保住 `hasattr()`、
    #      `getattr(x, n, default)`、`copy`/`pickle` 探针语句的正常语义
    #      （它们依赖 `__getattr__` 在缺失时抛 AttributeError）。
    #
    # 性能：只有「常规查找全 miss」的属性才会走到这里，热路径（每帧属性访问）
    # 完全不受影响。转发名单按控制器逐个列出，**不用**遍历所有控制器 ——
    # 避免"遍历到某个属性含副作用的控制器"这类隐式耦合。
    #
    # ⚠️ 绝不能用 `hasattr(ctrl, name)` 探测控制器是否"有"这个名字：
    #   控制器自己的 `__getattr__` 会**回落给宿主**（它靠这个读到 game_state）。
    #   于是 `hasattr(ctrl, name)` 会反过来 `getattr(pet, name)`，又回到本函数
    #   → **无限递归**。真机踩过：`randomize_movement_pattern` 里的
    #   `getattr(self, 'game_state', {})` 在 `__init__` 早期（game_state 还没赋值）
    #   按下这条链 → RecursionError 崩在构造期。
    #   所以这里改成**显式方向**：只有"控制器自己类上定义的方法"才转发，
    #   属性/状态名一律不转（那些本就该在宿主上找）。
    # ------------------------------------------------------------------
    #   · 'games'  → GamesController（W1-3）
    #   · 'video'  → VideoController（W1-4）
    #   · 'spell'  → SpellFlowController（W1-1）
    #   · 'hide_seek' → HideAndSeekController（W1-2）
    #   · 'file_sheet' → FileSheetController（W1-6）
    #   · 'scene'  → SceneController（场景系统 P0，非 H4/H5 拆分产物）
    #
    # W1-7（第二十六轮）把 `handle_game_input` 从宿主搬进了 'games'。
    # 它当初被 W1-3 **刻意留下**，理由是它经 `_abort_hide_and_seek` 依赖
    # W1-2（躲猫猫）。W1-2 落地后该依赖由**兄弟控制器白名单**（
    # GamesController.__getattr__ 第 3 条扫描宿主 `_CONTROLLER_ATTRS`）承接，
    # 前提成立，故一并搬入，Wave 1 至此**业务方法全部归位**。
    #
    # ⚠️ 'scene' 与上面五个有一个本质区别：前五个是**搬出来的**（方法原本在宿主，
    # 拆分后仍靠转发壳让老调用点零改动），'scene' 是**新写的**（P1 渲染层的方法
    # 一出生就定义在控制器里，宿主从来没有过）。两者共用同一套转发机制，但
    # "搬"与"新写"决定了校验方式不同 —— 搬出来的要证明**逐字等价**，
    # 新写的要证明**零行为变化**（不切场景时 G2 输出逐字节不动）。
    _CONTROLLER_ATTRS = ('games', 'video', 'spell', 'hide_seek', 'file_sheet', 'scene')

    def __getattr__(self, name):
        # 注意：`__getattr__` 只在常规查找失败时被调用，所以 `self.games` 已存在时
        # `self.games.start_rock_paper_scissors` 走的是正常路径，不进这里。
        for attr in RalseiPet._CONTROLLER_ATTRS:
            ctrl = self.__dict__.get(attr)
            if ctrl is None:
                continue
            # 只看控制器**类**上定义的名字（含 __dict__ 里的方法/静态方法），
            # 不触发控制器实例的 __getattr__ 回落链 —— 这是不递归的关键。
            impl = getattr(type(ctrl), name, None)
            if impl is not None:
                return getattr(ctrl, name)
        raise AttributeError(name)
        
    def _make_tray_icon(self):
        """托盘图标：优先用真素材 `spr_ralsei_idle_0.png`，拿不到再退回程序内画的圆头。

        ★ 为什么不再只用"程序内画的圆头"（第51轮用户口径）：
          用户原话「让他后台运行的时候有个图标，我可以方便关掉他」——
          托盘存在的意义是**一眼认出这是 Ralsei**，所以优先用原作素材。
          但素材可能缺失（`deltarune_ralsei/` 是可选目录）⇒ 必须保留纯绘制兜底，
          否则托盘会整体初始化失败，退化到"任务管理器才能杀"的更差状态。
        """
        from PyQt5.QtGui import QPixmap, QPainter, QBrush, QColor, QIcon
        from PyQt5.QtCore import Qt
        try:
            loader = getattr(self, 'sprite_loader', None)
            base = getattr(loader, 'sprite_dir', None)
            if base:
                cand = os.path.join(base, 'spr_ralsei_idle_0.png')
                if os.path.isfile(cand):
                    pm = QPixmap(cand)
                    if not pm.isNull():
                        return QIcon(pm.scaled(64, 64, Qt.KeepAspectRatio,
                                               Qt.SmoothTransformation))
        except Exception as e:
            _log.debug("托盘图标读素材失败，退回绘制图标: %s", e)
        pix = QPixmap(64, 64)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QBrush(QColor(96, 200, 210)))
        p.setPen(Qt.NoPen)
        p.drawEllipse(6, 4, 52, 44)   # 头
        p.drawEllipse(18, 34, 28, 26)  # 身体
        p.end()
        return QIcon(pix)

    def _setup_tray(self):
        # 历史修复：右键"隐藏"后原实现无任何 GUI 恢复入口（无托盘/热键），而顶层单实例
        # 互斥又拒绝重启新实例 → 宠物"永久丢失"，只能任务管理器杀进程。
        #
        # ★★ 第51轮修复（用户口径：「加一个托盘图标，后台运行的时候有个图标，
        #    我可以方便关掉他」）：**图标建好却从没 `show()` 过** ——
        #    `tray.show()` 原先只在 `_hide_ralsei()` 里调用，于是"没隐藏过"的用户
        #    在整个会话里**根本看不到托盘图标**，菜单里的"退出"也就无从点起。
        #    现在：建好即常驻显示；显隐由菜单项控制，**不再**随"显示 Ralsei"一起消失
        #    （图标消失=用户又失去唯一的退出入口，那是同一个坑的另一种形态）。
        try:
            from PyQt5.QtWidgets import QSystemTrayIcon, QMenu, QAction
            if not QSystemTrayIcon.isSystemTrayAvailable():
                self._tray = None
                return
            tray = QSystemTrayIcon(self._make_tray_icon(), self)
            menu = QMenu(self)
            show_action = QAction("显示 Ralsei", self)
            show_action.triggered.connect(self._show_from_tray)
            hide_action = QAction("隐藏 Ralsei", self)
            hide_action.triggered.connect(self._hide_ralsei)
            quit_action = QAction("退出 Ralsei", self)
            quit_action.triggered.connect(self._quit_from_tray)
            menu.addAction(show_action)
            menu.addAction(hide_action)
            menu.addSeparator()
            menu.addAction(quit_action)
            tray.setContextMenu(menu)
            tray.setToolTip("Ralsei 桌宠（右键可退出）")
            tray.activated.connect(self._on_tray_activated)
            tray.show()                      # ★ 常驻显示（第51轮修复点）
            self._tray = tray
            # ★ 首次启动弹一次气泡：Windows 11 默认把**新注册**的托盘图标收进
            #   "隐藏的图标"溢出区（系统行为，程序无法直接改）—— 不提示的话
            #   用户还是会以为"没有图标、关不掉"。气泡同时会让系统把图标
            #   临时显示在可见区，是这条提示之外的实际收益。
            #   只弹一次（config 落盘），避免每次开机都打扰。
            try:
                if not self.config_manager.get('ui.tray_hint_shown', False):
                    tray.showMessage(
                        "Ralsei",
                        "我到托盘里待着啦～ 右键这个图标可以退出我",
                        QSystemTrayIcon.Information, 6000)
                    self.config_manager.set('ui.tray_hint_shown', True)
            except Exception as e:
                _log.debug("托盘首次提示失败（不影响使用）: %s", e)
        except Exception as e:
            _log.warning(f"系统托盘初始化失败（不影响使用）: {e}")
            self._tray = None

    def _quit_from_tray(self):
        """托盘"退出"：走与菜单退出同一条清理路径，再退 Qt 事件循环。

        ★ 为什么不能只 `QApplication.quit()`（原实现）：那样会跳过
          `cleanup_on_exit()`，托盘图标/全局热键/常驻线程都留着残留，
          用户下次启动可能被单实例互斥挡住（"明明关了却起不来"）。
        """
        try:
            self.cleanup_on_exit()
        except Exception as e:
            _log.warning("托盘退出时清理异常（仍继续退出）: %s", e)
        tray = getattr(self, '_tray', None)
        if tray is not None:
            try:
                tray.hide()
            except Exception as e:
                _log.debug("main 防御性异常（已忽略）: %s", e)
        QApplication.quit()

    def _hide_ralsei(self):
        # "隐藏"菜单动作：缩到托盘（可找回）；托盘不可用时最小化到任务栏
        tray = getattr(self, '_tray', None)
        try:
            from PyQt5.QtWidgets import QSystemTrayIcon
            tray_ok = tray is not None and QSystemTrayIcon.isSystemTrayAvailable()
        except Exception:
            tray_ok = False
        if tray_ok:
            self.hide()
            tray.show()
            try:
                tray.showMessage("Ralsei", "我藏起来啦~ 点托盘图标就能找到我！",
                                 QSystemTrayIcon.Information, 2500)
            except Exception as e:  # 修复：原先静默吞噬
                _log.debug("main 防御性异常（已忽略）: %s", e)
        else:
            self.showMinimized()

    def _show_from_tray(self):
        """把宠物从托盘/最小化状态恢复出来。

        ⚠️ 第51轮：**不再**顺手 `self._tray.hide()`。原写法把托盘图标当成
        "隐藏态指示器"，恢复后就把唯一的退出入口一起抹掉 —— 与"常驻图标"的口径冲突。
        """
        self.show()
        try:
            self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("main 防御性异常（已忽略）: %s", e)
        self.raise_()
        self.activateWindow()

    def _on_tray_activated(self, reason):
        try:
            from PyQt5.QtWidgets import QSystemTrayIcon
            # 单击=显示（Windows 上 Trigger 即单击）；中键/双击=在显隐之间切换
            if reason == QSystemTrayIcon.Trigger:
                self._show_from_tray()
            elif reason == QSystemTrayIcon.DoubleClick:
                if self.isVisible():
                    self._hide_ralsei()
                else:
                    self._show_from_tray()
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("main 防御性异常（已忽略）: %s", e)

    def init_ui(self):
        # 创建透明窗口，移除固定置顶，改为动态调整
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        
        # 获取屏幕大小，将Ralsei初始位置设置在右下角，而不是中央
        # ★ 第93轮修复（P1-4）：原来用**无参** `availableGeometry()` —— 它只返**主屏**。
        #   两个后果：① 副屏在主屏右侧/下方时，宠物被摆到"**主屏**右下角"而不是
        #   "**桌面**右下角"（多屏下肉眼可见地跑偏）；② 副屏在主屏左侧/上方时，
        #   虚拟桌面原点为**负**，沿用"宽 − 150"会差出整整一块屏。
        #   改法（契约①）：先用 `_virtual_screen_rect()`（win32 虚拟桌面矩形）拿到
        #   **整个桌面**的范围，再用 `pick_corner_screen_work_area()` 判"桌面右下角
        #   落在**哪一块屏**上"，并取**那块屏的工作区**。
        #   ⚠️ 必须是**工作区**而不是整屏：整屏含任务栏，窗口"贴屏幕底边"会让宠物
        #      首帧就"沉到快捷栏下面"（第52轮实测症状）。
        #   ⚠️ 每块屏都走**带下标**的 `availableGeometry(i)`，不再出现无参形态。
        #   ★ 单屏恒等：单屏时角点必落在唯一那块屏上 ⇒ 仍是"主屏工作区" ⇒ 与旧行为
        #     **逐像素一致**（满足「不切场景时零行为变化」这条 P0 判据）；
        #     Qt 不可用时回退同一矩形，绝不抛异常。
        screen_geometry = self._virtual_screen_rect()
        work_rect = None
        try:
            _desk = QApplication.desktop()
            _screens = []
            # ⚠️ 计数方法名是 **`screenCount()`**：Qt C++ 里那个 `numScreens()` 在
            #    PyQt5 的 `QDesktopWidget` 上**不存在**（第93轮实测：写成 `numScreens()`
            #    会抛 AttributeError，被这里的 `except` 吞掉 ⇒ 静默退化成"整屏"，
            #    单屏下表现为首帧位置比预期低 72px 且压在任务栏上）。
            for _i in range(_desk.screenCount()):
                _g = _desk.screenGeometry(_i)
                _w = _desk.availableGeometry(_i)
                _screens.append(((_g.x(), _g.y(), _g.width(), _g.height()),
                                 (_w.x(), _w.y(), _w.width(), _w.height())))
            _pick = pick_corner_screen_work_area(
                (screen_geometry.x(), screen_geometry.y(),
                 screen_geometry.width(), screen_geometry.height()), _screens)
            work_rect = QRect(_pick[0], _pick[1], _pick[2], _pick[3])
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
        if work_rect is None or work_rect.width() <= 0 or work_rect.height() <= 0:
            work_rect = screen_geometry
        
        # 初始位置：右下角，距离边缘50像素
        # ★ 第93轮：必须**加上工作区原点**（副屏为负坐标），否则多屏下仍会跑偏。
        init_x = work_rect.x() + work_rect.width() - 150    # 距离右边缘50像素
        init_y = work_rect.y() + work_rect.height() - 150   # 距离下边缘50像素
        
        self.setGeometry(init_x, init_y, 100, 100)  # 初始大小
        self.setWindowTitle("Ralsei Pet")
        
        # ---- 场景画布（第44轮 P1；第89/93轮改为**独立顶层窗口**）----
        # ★★★ 必须 `as_window=True`（**独立顶层窗口**，不是子控件）。
        #   为什么（第89轮真机 + 2026-10-05 日志「必须重做窗口层级」）：
        #   `SceneCanvas(self)` 是**子控件**，会被桌宠主窗口（38×80 / 42×82）
        #   直接裁掉，640×480 的房间根本画不出来 ⇒ 这正是用户
        #   「**我还是没看到门**」的直接成因。
        #   ★ 独立性由 **`as_window=True` 显式表达**（89 轮已验证的契约，
        #     `check89` I1/I3/I4 就是守它的）；摆位见 `_place_scene_layer`。
        #   ⚠️ 独立窗口**绝不能无条件调 `lower()`**：那会把整窗沉到桌面之下 ⇒
        #      完全不上屏，而 `grab()`（离屏渲染）却看得见 8 扇门 —— 判据与事实
        #      脱节的经典陷阱。守卫见 `_show_scene_layer`。
        # ⚠️ `SceneCanvas.__init__` 末尾 **显式 hide()**：默认不显示。
        #    宿主确认要显示场景（见 `_update_scene_layer`）后才 show —— 这样
        #    桌面场景（无 bg / 无物件）跑起来时画面上**零变化**。
        self.scene_canvas = SceneCanvas(None, as_window=True)
        self.scene_canvas.move(0, 0)
        self._scene_layer_visible = False
        #: ★★★ 第167轮：场景层是否处于「成组置顶」态（用户口径「只有桌面显示
        #:   正常的，其余都置顶」）。**唯一写者是 `_set_scene_topmost`**，
        #:   别处只读 —— 它的作用是：① 幂等（每帧调也只在翻转时真动 z 序）；
        #:   ② 给 `_apply_pet_z_order` 当闸门（置顶中不许把宠物插回普通层）。
        #: ★★★ **初值必须是 `None`（未定），不能是 `False`**：真机实测（第167轮）
        #:   宠物启动后**本身就可能带着 topmost**（窗口刚建出来那一下的既有状态），
        #:   而桌面场景的 `want` 恰好也是 `False` ⇒ 写 `False` 会让第一次调用
        #:   "判定没翻转 ⇒ 直接返回" ⇒ **一次 `SetWindowPos` 都不发** ⇒ 那点
        #:   topmost 被原样保留到下一次楼层刷新，遮挡关系在这段时间里是坏的。
        #:   `None` 与任何布尔都不相等 ⇒ 第一次调用**必定真打一次**。
        self._scene_topmost_on = None

        # ---- ★★★ 第109轮「原作式场景过渡」状态机 ----
        # 原作实现（UTMT 反编译 ch1，逐字，证据见
        #   `code-quality-audit/第109轮-场景过渡动画/_evidence/EVIDENCE.md`）：
        #   踩门 → `instance_create(obj_fadeout)` [α=0，每帧 +0.08] 且 `alarm[2]=8`
        #        → 8 帧后 `room_goto` + `instance_create(obj_persistentfadein)`
        #          [α=1，每帧 -0.08，<=0 自毁]。
        #   ⇒ 我们的映射：**淡出（黑变浓）→ 换房 → 淡入（黑变淡）**，遮罩恒为纯黑。
        # ★ 为什么要有这套状态机而不是在 `switch()` 里直接 sleep：
        #   桌宠是**单线程 Qt 主循环**，sleep 会冻结整个 UI（窗口/动画/灵魂全卡）。
        #   必须**分帧推进**：每帧只推 α，到点才真正调 `switch()`。
        # ★ 阶段语义（`_scene_trans_state['phase']`）：
        #   `None`（不在过渡）/ `'out'`（淡出中）/ `'hold'`（换房那一拍，全黑）/
        #   `'in'`（淡入中）。
        # ★ 时长对齐原作（30fps）：淡出 = `8/30s`（对齐 `alarm[2]=8`）、
        #   淡入 = `12.5/30s`（`1/0.08` 帧）。见 `SCENE_FADE_*_MS` 常量。
        self._scene_trans_state = None
        #: 过渡中要切到的目标场景（淡出完成后执行）。
        self._scene_trans_target = None
        #: 过渡开始时的墙钟（毫秒），用于按**真实时间**推进 α（不依赖帧率）。
        self._scene_trans_t0 = 0.0
        #: 有过渡在跑时置位 —— 供 `_update_scene_layer` 之外的调用方查询
        #:   （例：走路勾子在过渡期间不该重复发起）。
        self._scene_trans_active = False

        # ---- 球容器前层（第50轮）：★ 必须**盖在 sprite_label 之上** ----
        # 球的绘制序是 `back → 角色 → front → top`；角色是 `sprite_label` 画的，
        # 若把 front/top 也画进 `scene_canvas`（在角色**之下**），球壳会被角色盖住
        # ⇒ 看着像"角色站在球前面"，与用户要的「ralsei是在球里面」相反。
        # 所以前层要有**自己的控件**（见 `BubbleOverlay`），并在每帧 `raise_()`。
        self.bubble_overlay = BubbleOverlay(self)
        self.bubble_overlay.move(0, 0)

        # 创建主标签用于显示精灵
        self.sprite_label = QLabel(self)
        self.sprite_label.setGeometry(0, 0, 100, 100)
        self.sprite_label.setAlignment(Qt.AlignCenter)
        
        # 启用鼠标追踪，以便Ralsei能够响应鼠标事件
        self.setMouseTracking(True)
        self.sprite_label.setMouseTracking(True)

        # ★★ 宠物手势判定器（第75轮 B3）：模块 = 唯一真源。
        # tracker 接收"相对精灵左上角的像素坐标"，返回 PetEvent。
        # 精灵图像每次换帧都会变（大小可能不同），故在 `_sync_pet_tracker_sprite`
        # 里跟着 `sprite_label` 的当前 pixmap 更新。
        self._pet_tracker = PetInteractionTracker()

        # 拖动鼠标相关变量
        self.is_dragging_mouse = False
        self.drag_start_pos = None
        self.drag_target_pos = None
        self.drag_duration = 2.0  # 拖动持续时间
        self.drag_start_time = None
        
        # 主动拖动鼠标的定时器
        self.mouse_drag_timer = QTimer(self)
        self.mouse_drag_timer.timeout.connect(self.update_mouse_drag)
        # 修复：原来是 setSingleShot(True) + start(drag_duration*1000)，
        # 即整段拖动只回调一次，且回调时 elapsed >= drag_duration 立刻走"结束"分支，
        # 结果光标从头到尾一步都没移动。改为周期定时器，由 start_mouse_drag 按帧间隔启动。
        self.mouse_drag_timer.setSingleShot(False)
        
    def load_resources(self):
        # 加载精灵资源
        _log.debug("开始加载精灵资源...")
        self.sprite_loader = SpriteLoader()
        try:
            self.sprite_loader.load_sprites()
            _log.debug("精灵资源加载完成！")
            # 打印加载的动画
            _log.debug(f"加载的动画列表: {list(self.sprite_loader.animation_mapping.keys())}")
        except Exception as e:
            _log.warning(f"加载精灵资源失败: {e}")
            import traceback
            traceback.print_exc()
        
    def init_systems(self):
        # 初始化各个系统
        self.desktop_interaction = DesktopInteraction(self)
        self.dialogue_system = DialogueSystem(self.desktop_interaction)
        self.dialogue_ui = DialogueUI(self)
        self.weather_system = WeatherSystem()
        self.pet_ai = PetAI(self)
        # 联网搜索摘要（可用时初始化；不可用时置 None，调用方需判空）
        # 注意：summarize_search_results / get_brief_summary 内部是同步网络请求，
        # 若要在交互里使用，必须放到后台线程（参考 chat_with_ai 的线程+信号模式）。
        if SearchSummarizer is not None:
            try:
                self.search_summarizer = SearchSummarizer()
            except Exception as e:
                _log.warning(f"联网搜索摘要初始化失败: {e}")
                self.search_summarizer = None
        else:
            self.search_summarizer = None
        self.energy_hunger = EnergyHungerSystem(self)
        self.emotion_system = EmotionSystem(self)
        self.memory_system = MemorySystem(self)
        # ★★★ 第195轮（用户：「现有 ralsei 的功能需要在所有人身上都能看到」）：
        #   NPC 也有长期记忆，但**一人一库**（物理分开）—— 混在一个库里必然串味：
        #   `recall` 的关键记忆匹配面是 `text + 地点`，不含 `who`。
        #   失败不能拖垮启动：拿不到就当没有（NPC 只是记不住，不崩）。
        try:
            self.people_memory = PeopleMemoryBank(root=people_memory_root())
        except Exception as e:
            self.people_memory = None
            _log.warning("NPC 记忆库初始化失败（已跳过，NPC 不记长期记忆）: %s", e)
        # 关系演进（第二十轮）：信任度 = **内部**评估量，绝不对用户显示。
        # 存盘走 data_store（唯一存储入口）→ E 盘优先，取不到退内存态，绝不抛。
        # 为什么由 App 持有而不是放进 persona：persona 是**静态**的（每次读出来一样），
        # 而关系必须随相处**变化** —— 静态提示词写不出"从戒备到朋友"。
        self.relationship = _make_relationship()
        self.customization_system = CustomizationSystem(self)
        self.social_growth = SocialGrowthSystem(self)
        self.entertainment_system = EntertainmentSystem(self)
        
        # 初始化声音管理器
        try:
            self.sound_manager = SoundManager(parent=self)
        except Exception as e:
            _log.warning(f"声音管理器初始化失败: {e}")
            self.sound_manager = None
        
        # 初始化楼层管理器，用于实现"建楼"要求
        self.floor_manager = FloorManager(self)
        
        # 初始化自主代理（Ralsei作为"第二个独立用户"与桌面交互）
        try:
            self.autonomous_agent = AutonomousAgent(
                get_pos=lambda: self.pos(),
                # ★★★ 第98轮修复（"原地踏步"根因之二，真机实测）：
                #   `autonomous_agent._walk_to()` 的目标是"**桌面元素中心 ± 60~80px**"
                #   （`autonomous_agent.py:534-537`），**从不夹紧**；元素贴边时就越界：
                #   图标在右上角 ⇒ `tx+80` 越过 `right()`；左上角（回收站）⇒
                #   `tx-80` 变成**负坐标**。真机证据 `_evidence/run_natural_postfix`
                #   f165 实测 `target=(-23,243)`，正是回收站中心 (57,183) + 偏移 (-80,60)。
                #   越界量一旦 > 到达阈值 30px ⇒ 走过去被屏幕夹住 ⇒ **永远到不了**
                #   ⇒ 一直播 `walk_*` 原地踏步（agent 自己的 WALKING 超时要 **18s**
                #   才兜底 ⇒ 用户看到的就是"贴着屏幕边踏步十几秒"）。
                #   ⇒ 回调里补夹紧（`_clamp_pos_to_desktop` 按**当前窗口尺寸**夹，
                #     与 `update_movement` 同口径）⇒ 目标必定可达。
                set_target_pos=lambda x, y: (setattr(self, 'target_pos', QPoint(
                    *self._clamp_pos_to_desktop(int(x), int(y)))),
                    setattr(self, 'is_moving', True)),
                change_animation=self.change_animation,
                play_once=self.play_animation_once,
                show_dialogue=lambda speaker, msg, face: (self.dialogue_ui.add_dialogue(speaker, msg, face),
                                                          self.dialogue_ui.show_dialogue()),
                add_emotion=lambda e, v: self.emotion_system.add_emotion(e, v),
                desktop=self.desktop_interaction,
                get_busy_flags=self._agent_busy_flags,
            )
            self.autonomous_agent.start()
        except Exception as e:
            _log.warning(f"自主代理初始化失败: {e}")
            self.autonomous_agent = None
        
        # 初始化虚拟鼠标

        
        # 初始化API客户端和命令管理器
        # 修复：原来用 APIClient(=LocalAIStub) 一次性构造——即使配置 enabled=True 也
        # 永远是 stub（本地 AI 永不生效）；且运行中改配置不重建 = 无法热启用。
        # 现在统一走 create_client 工厂，保存配置时重建即可热启用（本地 AI 端口）。
        api_config = self.config_manager.get_api_config()
        self.api_client = create_client(api_config)
        self.command_manager = CommandManager(self)

        # 保温（第58轮）：client 一到位就按配置把看门狗启起来。
        # 为什么放在 create_client **紧后面**：配置保存/连接测试那两处也会重建 client
        # （main.py 的 create_client 一共三个调用点），三处都必须同步 —— 否则会出现
        # "看门狗还握着旧 base_url 在发请求"这种最难看的问题。
        self._sync_warm_keeper()
        # 启动预热（startup.prewarm，默认 false）：用 singleShot 推到事件循环起来之后，
        # 不阻塞 __init__。见 _prewarm_ai_cache。
        try:
            if bool(self.config_manager.get('startup.prewarm', False)):
                QTimer.singleShot(1500, self._prewarm_ai_cache)
        except Exception as e:  # 预热是可选优化，绝不能拖垮启动
            _log.debug("main 防御性异常（已忽略）: %s", e)
        
        # 本地 AI 行动驱动（行为大脑）：模型周期性挑选白名单动作让 Ralsei 表演。
        # 独立于对话（chat_with_ai）；模型不可用时完全静默，规则行为照常。
        try:
            self.ai_driver = AiActionDriver(self)
        except Exception as e:
            _log.warning(f"AI 行动驱动初始化失败: {e}")
            self.ai_driver = None
        
        # 小游戏控制器（W1-3）：持有石头剪刀布 / 猜数字 的游戏逻辑。
        # 注意创建时机 —— 必须在 `init_systems` 里、且**晚于**
        # `dialogue_ui` / `emotion_system` / `sprite_loader` 的初始化，
        # 因为它只借用这些宿主成员（方法体里 `self.dialogue_ui...` 经本类的
        # `__getattr__` 转发到宿主）。
        self.games = GamesController(self)
        # 视频控制器（W1-4）：持有「陪看视频」这条业务线的 8 个方法。
        # 时机同 games —— 在 init_systems 内、晚于 dialogue_ui / desktop_interaction。
        self.video = VideoController(self)
        # 施法流程控制器（W1-1）：持有「施法 (spell)」这条业务线的 4 个方法。
        # 时机同 games/video —— 在 init_systems 内、晚于 dialogue_ui / sprite_loader。
        # ⚠️ 它依赖紧随其后的 `_spell_*` 状态声明区；但控制器任何时候取到的都是
        # 宿主同一份状态（转发壳），故声明先后无实质影响，仅按紧邻放置便于阅读。
        self.spell = SpellFlowController(self)
        # 躲猫猫控制器（W1-2）：持有「躲猫猫 (hide & seek)」这条业务线的 12 个方法。
        # 时机同 games/video/spell —— 在 init_systems 内、晚于 dialogue_ui / desktop_interaction。
        # ⚠️ 依赖紧随其后的 `_hide_*` 状态声明区（含本项新补的 4 个预声明）。
        self.hide_seek = HideAndSeekController(self)
        # 文件 / 表格操作控制器（W1-6）：持有「文件/表格操作」这条业务线的 4 个方法。
        # 时机同前序 —— 在 init_systems 内、晚于 dialogue_ui / desktop_interaction。
        # ⚠️ 本项**不搬任何状态属性**（无 `_fs_*` 之类），故无需任何预声明：
        #    4 个方法全是"读宿主 + 调宿主 API + 用局部变量"，状态劈裂风险为零。
        #    `open_file` / `open_folder` 留在宿主，经宿主 __getattr__ 的 MRO 白名单命中。
        self.file_sheet = FileSheetController(self)
        # 场景系统控制器（场景系统 P0）：把「原作的世界搬到桌面上」接上宿主。
        # ⚠️ 时机同前序 —— 在 init_systems 内、晚于 floor_manager / customization_system。
        #    P0 只读 `assets/scenes/_index.json` + 默认场景，结果存宿主状态字段；
        #    **不注册定时器、不改渲染路径、不碰物理** → 不切场景时零行为变化。
        #    P1 的渲染层需要 floor_manager（地面 y）/ sprite_loader（物件帧），
        #    两者在本行之前都已就绪。
        self.scene = SceneController(self)
        
        # 初始化透明占位符系统
        self.init_placeholder_system()
        
        # 拖拽文件跟踪
        self.dragged_file = None
        self.is_following_dragged_file = False

        # ========== Spell / 施法流程 状态字段 ==========
        self._spell_stage = None                    # None | 'walking' | 'casting'
        self._spell_target_direction = None         # 'left' | 'right' | 'up' | 'down'
        self._spell_target_path = None              # 要打开/创建的路径
        self._spell_target_kind = None              # 'file' | 'folder' | '__cast_only__'
        self._spell_target_screen_pos = None        # walking 阶段靠近的屏幕坐标 (x,y)
        self._spell_finish_cb = None                # 完整 11 帧后的回调 (path, kind) -> None
        self._spell_frames_seen = 0                 # 已确认看到的 spell 帧数
        self._spell_cast_start_frame = None         # spell 起始帧索引
        self._spell_touched_flag = False            # 施法期间是否有触摸/拖拽等打断
        self._spell_auto_suspended = False          # 施法期间是否暂停了自主代理
        # ⚠️ 以下 2 个此前**从未在状态声明区出现**（只在方法体里首次赋值）。
        # 它们原本一直是「方法内首赋值 → 自然进宿主 __dict__」，功能正常；
        # 但 W1-1 把施法方法搬进控制器后，控制器的 __setattr__ 转发判据是
        # 「宿主**已拥有**这个名字」—— 未预声明 → 不满足判据 → 首赋值会落到
        # **控制器自己的 __dict__**，状态被劈成两份（详见 W1-4 报告第五节铁律 3）。
        self._spell_seen_frame = -1                 # casting 帧去重标记（同帧重复见不计数）
        self._spell_cast_start_time = None          # casting 起始时刻（5s 时间兜底用）

        # ========== 躲猫猫 (hide & seek) 状态字段 ==========
        self._hide_stage = None                     # None | moving_to_center | creating | hiding_spell | moving_to_folder | searching
        self._hide_folder_path = None               # 选中的藏身文件夹绝对路径
        self._hide_obstacles = []                   # 5 个障碍物文件夹路径列表（上3下2）
        self._hide_center_x = None
        self._hide_center_y = None
        self._hide_search_timer = None              # searching 阶段定时器
        # ⚠️ 以下 4 个此前**从未在状态声明区出现**（只在方法体里首次赋值）。
        # 它们原本一直是「方法内首赋值 → 自然进宿主 __dict__」，功能正常；
        # 但 W1-2 把躲猫猫方法搬进 HideAndSeekController 后，控制器的 __setattr__
        # 转发判据是「宿主**已拥有**这个名字」—— 未预声明 → 不满足判据 → 首赋值会落到
        # **控制器自己的 __dict__** → 状态劈成两份（详见 W1-4 报告第五节铁律 3）。
        # 后果：宿主 `_notify_arrived_if_needed` 读到 `_hide_moving_cb=None`
        # → 到达回调永不触发 → 躲猫猫卡在走路态。
        self._hide_search_started_at = 0            # searching 起始时刻（20s 上限判定用）
        self._hide_search_checked = set()           # 已"表演找过"的文件夹路径集合
        self._hide_moving_cb = None                 # 到达回调（由 _hide_move_to_point 注册）
        self._hide_moving_cb_stage = None           # 该回调对应的 stage 名
        # game_state 在 __init__ 中已完整初始化（含 is_playing/game_type/player_score/best_streak 等 12 个字段）

        # ========== 场景系统 状态字段（P0）==========
        # ⚠️ 这 9 个（**6 个场景 + 3 个路由**）**必须在这里预声明**，
        #    理由与上面 `_spell_*` / `_hide_*` 完全一样：
        #    SceneController 的 `__setattr__` 转发判据是「宿主**已拥有**这个名字」。
        #    未预声明 → 首次赋值会落进**控制器自己的 __dict__** → 状态劈成两份，
        #    而且这种劈裂 G2 **完全看不见**（本项目真踩过两次，见 W1-4 报告铁律 3）。
        # 字段分工（唯一真源都在宿主，控制器不持有任何场景状态）：
        self._scene_index = None                    # load_index() 的结果（含 chapters/scenes/default_scene）
        self._scene_state = None                    # 当前场景的 SceneState（只读视图，换场景 = 换引用）
        self.current_scene = None                   # 当前场景 id（str），如 'desktop'
        # ★★★ 第186轮：**来路**（上一个场景 id）。为什么要它：
        #   `room_cc_prisonelevator` 的 X 门原作按 `flag[239]` 分四支，而那个 flag 的
        #   语义就是"你从哪一层上来"（107→0 / 114→1 / 123→2 / 111→3）⇒ 出口 = **回程**。
        #   同一扇门四个去向，靠 priority / 坐标 / 对象名都分不开，唯一能分开的是来路。
        # ⚠️ 必须在这里预声明：SceneController 的 `__setattr__` 转发判据是「宿主**已拥有**
        #   这个名字」，未预声明时首次赋值会落进控制器自己的 `__dict__` ⇒ 状态劈成两份，
        #   而 G2 完全看不见（本项目真踩过两次，见 W1-4 报告铁律 3）。
        self._scene_prev = None                     # 上一个场景 id（换场景时由 switch 记）
        # ---- 台词 -> 表情/旁白 的传递状态（第190轮）----
        # ★ 预声明理由同上：`__getattr__` 回落链会去遍历控制器，未声明的名字每次
        #   `getattr` 都要走一遍兜底；而且这两个名字是**一句一清**的，声明在
        #   `__init__` 才能保证"第一句就有值可取"（否则第一句永远是 None）。
        self._pending_face_emotion = None           # 这一句该配哪个表情（标量情绪键）
        self._pending_paren_acts = []               # 这一句被删掉的括号**原始片段**
        # ★★★ 第190轮续二：内在活动（`想了想`/`犹豫`）—— 字删了，但**要留时间**。
        #   用户原话：`但一定要留时间如果有，那就用动画表示哦`
        #   ★ 与 `_pending_paren_acts` **不是**一回事：那份会被说成旁白，这份不会，
        #     只用来让显示层知道"开口之前先停一下（有动画就演一下）"。
        self._pending_inner_acts = []
        self.scene_objects = []                     # 当前场景的可见物件缓存（P1 渲染层消费）
        self._scene_anchors = {}                     # 全局命名锚点表（_anchors.json）
        self._scene_loaded = False                  # 索引是否已尝试加载过（幂等守卫，防重复 IO）
        # ---- 路由层（"什么语境下去哪"）状态 ----
        # 与上面同一条铁律：控制器会用到的名字必须在**宿主**预声明。
        self._scene_routes = None                   # load_routes() 的结果（含 routes/fallback）
        self._routes_loaded = False                 # 路由表是否已尝试加载过（幂等守卫）
        self._scene_route_reason = ''               # 最近一次路由命中给的"为什么走这条路"
        # ---- 自主寻路（第45轮："语境说去教堂 → 自己走过去"）状态 ----
        # 同一条铁律：控制器会用到的名字必须在**宿主**预声明。
        self._scene_aliases = None                  # load_aliases() 的结果（中文目的地→英文关键词）
        self._scene_room_graph = None               # load_room_graph() 的结果（原作 782 条边）
        self._pathfind_loaded = False               # 寻路数据是否已尝试加载过（幂等守卫）
        self._scene_chapter_id = None               # 当前章 id（寻路②消歧用，从 SceneState 投影）
        # ---- 相机（第44轮：居中式跟随 + 背景相对运动）状态 ----
        # 同一条铁律：控制器会用到的名字必须在**宿主**预声明。
        self._scene_camera = None                   # Camera 实例（scene_camera.Camera）
        # ★ 房间放大系数（用户 44 轮口径："Ralsei 是人物，房间是场景，要看到所有
        #   属于 Ralsei 的东西，缩放至少要与当前 Ralsei 的大小一致"）。
        #   实测推导（第44轮，两个独立来源交叉验证）：
        #     · 原作 Ralsei 行走精灵 = 21×41 px（`deltarune_ralsei/spr_ralsei_walk_*.png`）
        #     · 原作现实世界 = 320×240 逻辑像素，**×2 输出** = 640×480 屏幕像素
        #     · 产品当前把 Ralsei 画成 21×41 × 2.0 = **42×82 屏幕像素**
        #       （`main.py` 的 `scale_factor = getattr(self,'_cached_scale_factor', 2.0)`
        #        —— 注意 `_cached_scale_factor` **全仓从未被赋值**，实际恒走默认 2.0）
        #   ⇒ 产品人物视觉大小 ≡ 原作人物视觉大小 ⇒ 场景取 **2.0** 才同比例。
        #   ✅ 这条同时满足"至少与 Ralsei 一致"（取等号 = 一致）与
        #      "不必全屏"（640×480 的房间在 1080p 上只占约 1/3 宽）。
        self.scene_scale = 2.0                      # ★ 房间放大系数（= 原作输出倍率）
        # ★★★ 第107轮：**全局宠物缩放**（用户口径）
        #   「适当放大宠物，然后场景也随之放大」+「全局都放大，也即半自动或者是手动
        #     可以调整宠物大小」+「UI，也就是我所说的游戏中的对话框之类的也要放大」。
        #
        #   真源 = `self._cached_scale_factor`（全仓**原先从未被赋值**，恒走默认 2.0
        #   ⇒ 宠物一直是 42×82 屏幕像素）。现在改为：
        #     · `PET_SCALE_DEFAULT` 是默认倍率（第107轮从 2.0 抬高到 3.0 ——
        #       "适当放大宠物"的直接落地）；
        #     · `_cached_scale_factor` 由 `set_pet_scale()` 真实写入（半自动/手动调）；
        #     · 宠物放大后，`scene_scale` **同步抬高**（场景随宠物等比放大）——
        #       这正是用户 §44「场景图与 ralsei 体积按同一比例等比放大」的算术表达。
        #   ⚠️ 三者必须**同源**：宠物 scale → 场景 scale → UI scale，都从
        #      `_cached_scale_factor` 派生，不许各自另写一份常量（本项目最贵的坑）。
        self._cached_scale_factor = self.PET_SCALE_DEFAULT
        self.pet_scale = self.PET_SCALE_DEFAULT
        self.camera_rect = None                     # 相机矩形缓存（P1 渲染层消费）
        # ---- 渲染层（第44轮 P1：房间几何 + 绘制计划）状态 ----
        self._scene_geometry = {}                   # 房间世界几何表（_room_geometry.json 的 rooms）
        self._geometry_loaded = False               # 几何表是否已尝试加载过（幂等守卫）
        self.scene_plan = []                        # 最近一帧的绘制指令清单（Qt 绘制壳消费）

        # ---- P0 接线：让场景系统真的跑起来（第 38 轮）----
        # 为什么放在这里：状态字段刚声明完、`self.scene` 已构造（上方 L779），
        # 且**早于窗口显示** —— 索引就位后，P1 的渲染层不必再等一次 IO。
        # 为什么**安全**（P0 判据 =「不切场景时零行为变化」）：
        #   `load()` / `load_routes()` 只做「读 JSON + 写宿主状态字段」两件事，
        #   不注册定时器、不改渲染路径、不碰物理、不调任何 Qt API；
        #   写进去的 `current_scene` / `scene_objects` 目前**零消费者**
        #   ⇒ 画面上看不出任何区别。
        # 为什么**拖不垮启动**：两者都是「永不抛」契约（内部 try/except 全兜），
        #   且**幂等**（`_scene_loaded` / `_routes_loaded` 守卫）—— 失败只记日志、
        #   场景系统降级为空态，桌宠照常起来（与 search_summarizer / relationship
        #   同一条纪律：非关键路径的失败不许让桌宠起不来）。
        # ⚠️ 顺序有意义：先 `load()`（索引 + 默认场景 'desktop'）再 `load_routes()`
        #   （路由表）。路由的 `destinations()` 要用索引过滤未登记场景，
        #   反过来的话第一次自省会拿到空清单。
        self.scene.load()          # 索引（1,014 场景）+ 默认场景 desktop
        self.scene.load_routes()   # 路由表（443 条原作连接 + 兜底）；P1 才有人自动调 pick_route
        # ---- 相机接线（第44轮）----
        # 用户对"操控效果"的裁定：「人物走到中间后一直居中然后背景相对运动」
        # —— 这正是原作口径（GMS2 原生相机 camera_set_view_target，见 scene_camera）。
        # `init_camera()` 只做「建 Camera 实例 + 从宿主读放大系数」，
        # **不注册定时器、不改渲染路径**（与 P0「不切场景时零行为变化」同一条纪律）。
        # ★★ 第107轮：先把**用户存过的宠物倍率**读回来（默认 3.0），再建相机 ——
        #   顺序有意义：`init_camera()` 会从宿主读 `scene_scale`，而 `scene_scale`
        #   随后会被 `fit_camera_to_screen` 按屏幕重算，所以这里只需把**宠物倍率**
        #   落到 `_cached_scale_factor`（渲染层读它）。读不到就用默认值（不改动）。
        self._load_persisted_pet_scale()
        self.scene.init_camera()
        # ---- 全屏化（第106轮 → 第107轮改真全屏）----
        # 用户口径（第106轮）：「我要的是类似游戏全屏的那种场景效果」「如果场景占
        # 屏幕比例太不美观那就适当放大，当然，那意味着人物也要等比例放大」。
        # 用户口径（第107轮澄清）：「场景是全屏，**不是跟随移动的窗口**，是像原作
        # 全屏后的效果似的」+「按场景比例铺满、留黑边」+「只有在桌面场景时才会
        # 有这些显示，其他任何场景都只是长今后，不透过桌面壁纸，图标任务栏等
        # 一切东西」。
        # ⇒ 画布 = **主屏物理尺寸**、固定不动；画面 = 4:3 最大内接矩形、居中。
        # `fit_camera_to_screen` **成对**抬高 `camera.size`（画布铺开）与
        # `camera.scale`（每逻辑单位占更多像素 ⇒ 背景/物件/人物**同一条
        # `to_output`** 自动等比放大）；`scoped_size()` 维持 320×240 不变
        # ⇒ 相机可见范围不变，只是画得更大。
        # ⚠️ 幂等 + 永不抛：失败就保持 640×480（第44轮口径），桌宠照常跑。
        try:
            self.scene.fit_camera_to_screen(self._primary_screen_size(),
                                            pet_scale=self.pet_scale,
                                            desktop=self._scene_is_desktop_scene())
        except Exception as _e:
            _log.warning('全屏化接线失败（保持 640×480）: %s', _e)
        # ★★ 第107轮：相机就位后**才**能算宠物渲染倍率（= 场景 scale × 相对倍率）
        #   —— 顺序不可倒（见 `_refresh_pet_render_scale`）。
        self._refresh_pet_render_scale()
        # ---- 渲染层接线（第44轮 P1）----
        # 房间几何表：渲染层要画房间（相机钳制 / 背景铺排 / 物件裁剪）必须知道
        # **房间的世界尺寸**（原作里 6,220×1,920 的大房间也有）—— 产品场景 JSON
        # 里没有 w/h（第 36~40 轮只登记了 bg / original_room_id），所以第 44 轮
        # 从五章普查结果蒸馏出 `_room_geometry.json`（1,251 间，锚点校验 100% 命中）。
        # `load_geometry()` 只做「读 JSON + 写宿主字段」，不注册定时器、不碰 Qt。
        self.scene.load_geometry()

        # ---- 道具 / 背包 / S 键菜单 接线（第48轮）----
        # 为什么放在**最后**：道具域（明/暗世界）要从"当前场景"推出来，而
        # `current_scene` / `_scene_state` 刚刚在上面几行才被写进去；放在前面会拿到 None。
        self.init_item_systems()

        # ---- 灵魂（SOUL）接线（第55轮）----
        # 为什么排在**最末**：灵魂要往 `_scene_switch_hooks` 里**追加**一个钩子，
        # 而那个列表是 `init_item_systems()` 里以 `self._scene_switch_hooks = [...]`
        # **整体赋值**出来的 —— 提前追加会被覆盖掉。
        # （"一个列表被整体赋值"是本项目状态劈裂的老坑，见 W1-4 报告铁律 3。）
        self.init_soul()

        # ---- NPC 人设 / 独立记忆 / 跟随决策 接线（第55轮）----
        # 为什么排在**灵魂之后**（即整条链的最末）：
        #   NPC 层也要往 `_scene_switch_hooks` 里追加一个钩子，而那个列表是
        #   `init_item_systems()` 里**整体赋值**出来的 ⇒ 任何"提前追加"都会被覆盖。
        #   灵魂已经是"追加型"的先例，这里跟着它排（顺序只看这一条依赖）。
        self.init_npc_systems()

        # ---- 幽灵（第67轮）----
        # 为什么排在**最末**：幽灵要从 `self.npc_bodies` 读"谁在场"（接触计时的数据源），
        # 而那份身体表是 `init_npc_systems()` 里播下的 ⇒ 提前建会拿到空表。
        # ⚠️ 幽灵**不**往 `_scene_switch_hooks` 里追加东西（它是**定点**的，
        #    "换场景就换位置"恰好是它不该有的行为）⇒ 没有那条例外的顺序依赖。
        self.init_ghost()

        # ---- 附身（POSSESSION，第82轮 R5）----
        # 为什么排在**最后**：附身要从 `npc_system` 的登记表收集"谁可附身"，
        # 而那份表是 `init_npc_systems()` 里建起来的 ⇒ 提前建会拿到空表
        # （若拿到空表，Z 键会永远报"登记表里没有可附身目标"—— 本项目最贵的坑形态）。
        # ⚠️ 附身**不**往 `_scene_switch_hooks` 里追加东西（附身是**会话内**状态，
        #    换场景时该解除而不是"跟着搬"）。
        self.init_possession()

        # ---- 带路（ESCORT，第83轮 R6）----
        # 为什么排在附身**之后**：R6 要复用 R5 的 `ConsentState`（同一份同意表，
        # 用户裁定「Niko 需先征求同意」对两者都成立），且两者**互斥**
        # ⇒ 必须等 `self.possession` 就绪后再建，才能把互斥裁决写在一处。
        # ⚠️ 带路同样**不**往 `_scene_switch_hooks` 追加东西（会话内状态；
        #    换场景时角色不在同一场景了，该解除）。
        self.init_escort()

        # ---- 剧情进度标记（PLOT MARK，第85轮 I10）----
        # 为什么排在**最后**：它要读 `data_store`（持久化入口，在更早就绪），
        # 且与附身/带路无依赖 —— 放最后只是"越晚建越不会拖累前面的初始化"。
        # ★★★ 它**只记一个 True，不做任何销毁**（用户口径「别毁」）。
        self.init_plot_mark()

        # ---- UI 缩放下发（第108轮，缺口②）----
        # 为什么排在**全链最末**：`_apply_ui_scale()` 要给**已经建出来**的 UI 控件
        #   （对话框 `dialogue_ui` / S 键菜单 `item_menu_ui`）下发倍率 —— 建一个发一次
        #   是 N 次重复，建完发一次才是"一次算清"。放在这里保证两者都在。
        # ★ 幂等：内部逐个 `getattr` + 判可调用，缺控件不影响其余（见其 docstring）。
        # ★ 与 `set_pet_scale()` 的关系：那里也发一次（改档位要立刻生效）；
        #   这里补的是"**启动时**用读回的持久化倍率发一次"—— `set_pet_scale`
        #   只在用户改档时被调，光靠它则"上次设的 2.0"重启后 UI 不生效。
        self._apply_ui_scale()

    # ==================================================================
    #  灵魂（SOUL，第55轮）—— 可拖拽 / 可键盘操控 / 可自由出入各场景
    # ==================================================================
    #: 灵魂总开关。与 `SCENE_LAYER_ENABLED` 同一形状：渲染/交互出问题时可一刀关掉定位。
    #: ⚠️ 保留它本身（不是死代码）：`False` 时 `init_soul()` 直接返回、
    #:    `self.soul = None`，所有入口都退化成"什么都没发生"。
    SOUL_ENABLED = True

    def init_soul(self):
        """建灵魂：素材 → 状态 → 独立顶层窗口 → 场景位置簿 → 场景切换钩子。

        用户口径（第55轮原话）：「鼠标可拖拽灵魂，键盘可操控移动…灵魂也可自由出入
        各个场景，相当于这也是一个有互动的实体」。

        失败语义：**只降级、不抛出**（与道具/关系/搜索同一条纪律；灵魂坏了桌宠照常跑），
        且 `self.soul is None` 时所有入口（热键 / 键盘 / 交互选目标）都**直接返回**，
        不会半死不活地"点得动但没反应"。
        """
        # 先全部预声明成 None/空 —— 中途任何一步失败，宿主也不缺属性
        # （本项目踩过"状态只在成功路径上创建"的坑：失败后别处 getattr 就炸）。
        self.soul = None
        self.soul_bookmarks = None
        self._soul_scene_id = None

        if not getattr(self, 'SOUL_ENABLED', True):
            _log.info('灵魂总开关 SOUL_ENABLED=False ⇒ 不建灵魂（用它定位问题）')
            return

        try:
            state = soul_entity_mod.SoulState()
            self.soul_bookmarks = soul_entity_mod.SoulBookmarks()
            # ★ parent=None：灵魂是**独立顶层窗口**，不隶属宠物窗口 ——
            #   宠物换房间 / 开菜单 / 缩进托盘时灵魂都留在原地，
            #   这才是用户要的「自由出入各个场景」。
            self.soul = soul_overlay_mod.SoulOverlay(
                None,
                sprites=load_soul_sprites(),
                state=state,
                on_clicked=self._soul_on_clicked,
                on_drag_end=self._soul_on_drag_end,
                on_hide=self.hide_soul,
            )
            self._soul_respawn()      # 出生点 = 宠物窗口中心 + 原作 scr_moveheart 的 (10,40)
            self._soul_scene_id = getattr(self, 'current_scene', None)
            if self.soul.show_soul():
                _log.info('灵魂就绪：%s；%s',
                          self.soul.state.describe(), self.soul_bookmarks.describe())
        except Exception:
            _log.exception('灵魂初始化失败（灵魂功能不可用，宠物照常运行）')
            self.soul = None
            return

        # 场景切换钩子：**追加**而不是整体赋值 —— `_scene_switch_hooks` 是
        # `init_item_systems()` 赋值出来的列表，整体赋值会把道具的钩子挤掉。
        try:
            hooks = self.__dict__.get('_scene_switch_hooks')
            if isinstance(hooks, list):
                if self._on_scene_switched_soul not in hooks:
                    hooks.append(self._on_scene_switched_soul)
            else:
                self._scene_switch_hooks = [self._on_scene_switched_soul]
        except Exception:
            _log.exception('灵魂场景切换钩子注册失败（换场景时灵魂不记位置）')

    def _soul_respawn(self):
        """把灵魂放到"宠物 + 原作偏移"。宠物位置不可用 ⇒ 屏幕中心（**不静默**）。"""
        soul = getattr(self, 'soul', None)
        if soul is None:
            return False
        try:
            cx = self.x() + self.width() / 2.0
            cy = self.y() + self.height() / 2.0
        except Exception:
            b = soul.screen_bounds() or (0.0, 0.0, 1920.0, 1080.0)
            cx = (b[0] + b[2]) / 2.0
            cy = (b[1] + b[3]) / 2.0
            _log.info('灵魂出生点退回屏幕中心（宠物窗口位置不可用）')
        try:
            x, y = soul_entity_mod.spawn_point(cx, cy, soul.state.scale)
            soul.state.x = x
            soul.state.y = y
            b = soul.screen_bounds()
            if b:
                soul.state.clamp_to(b)
                if self.soul_bookmarks is not None:
                    self.soul_bookmarks.set_screen(b[2] - b[0], b[3] - b[1])
            soul.apply_state_pos()
            return True
        except Exception:
            _log.exception('灵魂出生点设置失败（忽略）')
            return False

    # ---------------------------------------------------------------- 显示 / 收起
    def toggle_soul(self):
        """显示/收起灵魂。**全局热键与右键都走这里**（单一入口，与 `toggle_item_menu`
        同一条纪律：同一个动作两处实现迟早分叉）。"""
        soul = getattr(self, 'soul', None)
        if soul is None:
            _log.info('灵魂请求被忽略：灵魂未就绪（SOUL_ENABLED=%s）',
                      getattr(self, 'SOUL_ENABLED', None))
            return False
        try:
            if soul.isVisible():
                return self.hide_soul()
            return self.show_soul()
        except Exception:
            _log.exception('切换灵魂显示失败')
            return False

    def show_soul(self):
        """显示灵魂（叫回来的入口；右键收起后靠这个或热键再叫出来）。"""
        soul = getattr(self, 'soul', None)
        if soul is None:
            return False
        try:
            ok = bool(soul.show_soul(activate=True))
            if ok:
                self._soul_scene_id = getattr(self, 'current_scene', None)
            return ok
        except Exception:
            _log.exception('显示灵魂失败')
            return False

    def hide_soul(self):
        """收起灵魂。★ 收起前**记一次位置** —— 否则"收起再叫出来"会回到出生点，
        对用户来说是"它忘了我把它放哪了"。"""
        soul = getattr(self, 'soul', None)
        if soul is None:
            return False
        try:
            self._soul_bookmark_save()
            return bool(soul.hide_soul())
        except Exception:
            _log.exception('收起灵魂失败')
            return False

    # ---------------------------------------------------------------- 每帧推进
    def _soul_tick(self, dt):
        """每帧推进灵魂（挂在 30ms 的 `update_movement` 上）。

        ★ 为什么挂在 `update_movement` 而**不自己开一个 QTimer**：
          本项目已有一个 30ms 定时器（正好等于原作 `GMS2FPS = 30`，与
          `soul_overlay.SOUL_TICK_MS = 33` 对齐），再开一个只会多一条
          "两个节拍器互不同步"的隐患 —— 而灵魂的 `clamp_to` / 拖拽判定
          都要求"位置变化与窗口移动在同一拍里"。
        ★ 调用点必须在 `update_movement` 的**所有早退分支之前**（睡眠 / 施法 /
          躲猫猫 / 拖拽保护 / 特殊动画都会 return）：灵魂是独立实体，
          宠物睡着时它照样该能动。
        """
        soul = getattr(self, 'soul', None)
        if soul is None:
            return False
        try:
            if not soul.isVisible():
                return False
            return bool(soul.tick(dt))
        except Exception as e:
            _log.debug('灵魂推进异常（本帧跳过）: %s', e)
            return False

    def _soul_visible(self):
        soul = getattr(self, 'soul', None)
        try:
            return bool(soul is not None and soul.isVisible())
        except Exception:
            return False

    # ---------------------------------------------------------------- 灵魂的回调
    def _soul_on_clicked(self):
        """灵魂被**单击**（按住没怎么动）⇒ 原作的"被碰到"表现 = 受击闪烁。

        ★ 刻意**不**说话：宠物说话要走事件台词通道（S7），把它挂到"点了灵魂"上
          会让用户随手一点就触发一次 AI 请求 —— 那是本项目最忌讳的"平时乱开口"。
          受击闪烁同时也是灵魂**唯一**有帧动画的时刻（照抄原作：常态定格第 0 帧）。
        """
        soul = getattr(self, 'soul', None)
        if soul is None:
            return
        try:
            soul.state.hit()
            soul.update()
            _log.info('灵魂被点击（原地）⇒ 受击闪烁：%s', soul.state.describe())
        except Exception as e:
            _log.debug('灵魂点击回应失败（忽略）: %s', e)

    def _soul_on_drag_end(self):
        """灵魂被拖动结束 ⇒ 记一次位置。"""
        soul = getattr(self, 'soul', None)
        if soul is None:
            return
        try:
            _log.info('灵魂被拖到 %s', soul.state.describe())
            self._soul_bookmark_save()
        except Exception as e:
            _log.debug('灵魂拖拽收尾失败（忽略）: %s', e)

    # ---------------------------------------------------------------- 场景位置簿
    def _soul_bookmark_save(self):
        """把灵魂当前位置记到**当前场景**名下（归一化比例，抗分辨率/插拔屏变化）。"""
        soul = getattr(self, 'soul', None)
        bm = getattr(self, 'soul_bookmarks', None)
        if soul is None or bm is None:
            return False
        sid = self.__dict__.get('_soul_scene_id')
        if not isinstance(sid, str) or not sid:
            return False
        try:
            b = soul.screen_bounds()
            if not b:
                return False
            # 存**相对虚拟屏左上角**的比例：多屏并存时虚拟屏原点可能不是 (0,0)
            # （副屏在主屏左侧时为负值），只除宽高会把位置算歪。
            bm.set_screen(b[2] - b[0], b[3] - b[1])
            return bool(bm.save(sid, soul.state.x - b[0], soul.state.y - b[1]))
        except Exception as e:
            _log.debug('灵魂位置记录失败（忽略）: %s', e)
            return False

    def _soul_bookmark_restore(self, scene_id):
        """把灵魂放到 `scene_id` 上次的位置；没记过 ⇒ 按"宠物 + 原作偏移"重新出生。"""
        soul = getattr(self, 'soul', None)
        if soul is None:
            return False
        self._soul_scene_id = scene_id
        bm = getattr(self, 'soul_bookmarks', None)
        pos = bm.resolve(scene_id) if bm is not None else None
        if pos is None:
            _log.info('灵魂第一次到场景 %s ⇒ 按"宠物 + 原作偏移"出生', scene_id)
            return self._soul_respawn()
        try:
            b = soul.screen_bounds() or (0.0, 0.0, 0.0, 0.0)
            soul.state.x = float(pos[0]) + b[0]
            soul.state.y = float(pos[1]) + b[1]
            if b:
                soul.state.clamp_to(b)
            soul.apply_state_pos()
            soul.update()
            _log.info('灵魂回到场景 %s 的原位置 (%.0f, %.0f)',
                      scene_id, soul.state.x, soul.state.y)
            return True
        except Exception:
            _log.exception('灵魂位置还原失败（改按出生点重放）')
            return self._soul_respawn()

    def _on_scene_switched_soul(self, scene_id, scene):
        """★ 场景切换钩子：「灵魂自由出入各场景」的落地 —— 先记旧场景的位置，
        再恢复新场景的位置。

        由 `SceneController._fire_switch_hooks()` 调（钩子抛异常会被它吞掉并记日志，
        不影响切换本身，所以这里不必再包一层 try —— 与 `_on_scene_switched_items` 同）。
        """
        if getattr(self, 'soul', None) is None:
            return
        try:
            self._soul_bookmark_save()          # 旧场景（`_soul_scene_id` 此刻还没更新）
            self._soul_bookmark_restore(scene_id)
        except Exception:
            _log.exception('灵魂场景位置簿更新失败（忽略）')

    # ---------------------------------------------------------------- 键盘桥
    def _soul_press(self, direction):
        """把方向键转给灵魂。返回"这次是不是一次新的按下"（自动重复为 False）。"""
        soul = getattr(self, 'soul', None)
        if soul is None:
            return False
        try:
            return bool(soul.press_dir(direction))
        except Exception:
            return False

    def _soul_release(self, direction):
        soul = getattr(self, 'soul', None)
        if soul is None:
            return False
        try:
            return bool(soul.release_dir(direction))
        except Exception:
            return False

    # ---------------------------------------------------------------- 交互选目标
    @staticmethod
    def _soul_prop_index(key):
        """可交互物的 key → `objects` 下标。

        key 规则由 `item_interact.build_props` 定义：
          `<scene_id>#<下标>`（拾取物再加 `@<item_id>` 后缀）。
        认不出返回 `None`（**不猜**）。这条规则是**跨模块契约** ——
        那边改了这里必须跟着改，回归锁 `check55` 用真实 key 做正/负控制。
        """
        if not isinstance(key, str):
            return None
        parts = key.rsplit('#', 1)
        if len(parts) != 2:
            return None
        num = parts[1].split('@', 1)[0]
        if not num.isdigit():
            return None
        return int(num)

    @staticmethod
    def _prop_room_pos(prop, objs):
        """★ 第222轮（X3-A）：一件可交互物在**房间坐标**里的位置 `(x, y)`；认不出 ⇒ `None`。

        ★ 两路、**老路优先**（保证 Deltarune 全部既有 prop 逐字同源）：
          ① `key` 是 `<scene>#<objects下标>`（`_soul_prop_index` 认得出）⇒ 取
             `objects[i]['pos']`（第55轮起一直用的那份坐标）；
          ② 认不出（第222轮 OneShot **虚拟门**的 key 是 `<sid>#route:<when_door>`，
             不是对象下标）⇒ 回退 `getattr(prop, 'pos', None)`（虚拟门自带，
             来自原作事件格 `event_xy × 16`）；
        ★ 两路都没有 / 坐标非法 ⇒ `None`（不拿 (0,0) 顶替 —— 第55轮同款"不伪造"）。
        """
        try:
            i = RalseiPet._soul_prop_index(getattr(prop, 'key', None))
        except Exception:
            i = None
        if i is not None and isinstance(objs, (list, tuple)) and i < len(objs):
            o = objs[i]
            pos = o.get('pos') if isinstance(o, dict) else None
            if isinstance(pos, (list, tuple)) and len(pos) == 2:
                return (pos[0], pos[1])
        pos = getattr(prop, 'pos', None)
        if isinstance(pos, (list, tuple)) and len(pos) == 2:
            return (pos[0], pos[1])
        return None

    def _soul_room_rect(self):
        """当前房间的世界矩形 `(0, 0, w, h)`（**逻辑坐标**）；不知道 ⇒ `None`。

        与 `_update_scene_layer` 里那段**同源同判据**（`_scene_geometry['章节:房间id']`），
        刻意抄同一套 key 规则而不是新写一套：两处对"当前是哪个房间"的理解一旦分叉，
        灵魂的交互目标就会和画面上的房间不是同一个。
        """
        try:
            rooms = self.__dict__.get('_scene_geometry') or {}
            state = self.__dict__.get('_scene_state')
            rid = getattr(state, 'original_room_id', None)
            ch = getattr(state, 'chapter_id', None)
            if isinstance(rid, int) and ch:
                rec = rooms.get('%s:%d' % (ch, rid))
                if isinstance(rec, dict) and isinstance(rec.get('w'), int):
                    return (0.0, 0.0, float(rec['w']), float(rec['h']))
        except Exception as e:
            _log.debug('main 防御性异常（已忽略）: %s', e)
        return None

    def _soul_pick_prop(self, props):
        """按**灵魂到各可交互物的距离**选一件。返回 `(prop, 说明)`；选不出 `(None, 说明)`。

        ★ 坐标从哪来（第55轮实证，不是估的）
        ------------------------------------
        两套坐标都落在**同一套逻辑房间坐标**里，可直接比距离：
          · 灵魂 → 房间：`soul_entity.screen_to_room(灵魂中心, room_rect, 虚拟屏尺寸)`
            （= `_pet_target_rect` 的逆映射；`room_rect` 来自 `_scene_geometry`）；
          · 物件 → 房间：`objects[i]['pos']`（`build_props` 的 key 让下标可逆）。
        实证：`ch1.castle_town.castle_outskirts` 房间 `w=640, h=480`，
        而 `obj_doorA` 的 `pos=[630, 280]` —— 量级吻合，是同一空间。

        ★★ 为什么取 `_scene_state.objects` 而**不是** `scene_objects`
        ------------------------------------------------------------
        `scene_objects`（"当前可见物件缓存"）**全仓没有任何人填过它** ——
        `SceneController.switch()` 里显式 `pet.scene_objects = []`，
        而唯一会填它的 `resolve_objects(screen_rect)` **零调用**（第38轮留下的
        "接口先立、消费者后到"，到第55轮仍无人消费）。
        若用 `scene_objects`，本方法会**永远**走"没有一件带坐标"的退路 ——
        这就是本项目最贵的坑：「函数写对了但产品用不上」。
        `_scene_state.objects` 则正是 `build_props` 消费的那一份、**同一顺序**，
        所以"key 里的下标 → objects 下标"是**恒成立**的（不是碰巧）。
        ⚠️ 不混用两者：`resolve_objects` 返回的是**变换后且可能被裁剪**的列表，
        下标与本列表不对应，混用会选错物件。

        ★ 三条「不伪造」
        -----------------
        1. 算不出灵魂的房间坐标（无房间几何 / 无屏幕尺寸）⇒ 返回 `(None, 原因)`，
           由调用方退回"登记顺序第一个"并**把原因写进日志**；
        2. 某件可交互物没有坐标（key 对不上 objects）⇒ 它**不参与比较**，
           绝不拿 (0,0) 顶替 —— 那会让"房间左上角"凭空多出一个候选
           （本项目最难看的那种假结果）；
        3. 一件候选都没有 ⇒ 同上退回，并如实说明。

        ★ 为什么**不**传"够不着就别选"（`max_dist`）：离得远时的正确表现是
          "走过去交互"，而不是"按 E 没反应"。所以永远取最近的那件。
        """
        soul = getattr(self, 'soul', None)
        if soul is None or not self._soul_visible():
            return (None, '灵魂未显示 ⇒ 无从比较位置')
        state = self.__dict__.get('_scene_state')
        objs = getattr(state, 'objects', None)
        # ★ 第222轮（X3-A）：不再一律因 objects 为空提前退出 —— OneShot 不少房间没有
        #   可见物件、但虚拟门自带 `pos`（`_prop_room_pos` 第②路）⇒ 照常参与比较。
        #   只有"既没有 objects、也没有任何自带 pos 的 prop"才保持原提示（老行为）。
        _has_obj = isinstance(objs, (list, tuple)) and len(objs) > 0
        _virtual_ok = any(getattr(p, 'pos', None) is not None for p in (props or ()))
        if not _has_obj and not _virtual_ok:
            return (None, '拿不到当前场景的 objects（无场景 / 空场景）')
        pt = soul_entity_mod.screen_to_room(
            soul.state.center()[0], soul.state.center()[1],
            self._soul_room_rect(), self._virtual_screen_size())
        if pt is None:
            return (None, '算不出灵魂的房间坐标（无房间几何 / 屏幕尺寸）')
        targets = []
        for p in props:
            pos = self._prop_room_pos(p, objs)
            if pos is None:
                continue
            targets.append((getattr(p, 'key', None), pos[0], pos[1]))
        if not targets:
            return (None, '本场景没有一件可交互物带坐标')
        key, dist = soul_entity_mod.pick_nearest(pt, targets)
        if key is None:
            return (None, '最近判定失败（候选为空 / 坐标非法）')
        for p in props:
            if getattr(p, 'key', None) == key:
                return (p, '按灵魂位置选最近那件（距离 %.0f 逻辑单位）' % dist)
        return (None, '最近的那件对不上可交互物（key 失配）')

    # ==================================================================
    #  附身（POSSESSION，第82轮 R5）—— Z 键把操控权从灵魂切到某个角色
    # ==================================================================
    # 用户口径（第76轮需求锁定原话，逐字）
    #   「交互键用Z（对 kris 和 firsk，niko 用可以在征求他们同意的情况下附身
    #     （特效用原作的），也就是达到原作操控的功能）」
    #
    # ★★★ 原作依据（第82轮 UTMT 反编译取证，物证 `第82轮-灵魂附身R5/_evidence/`）
    # ------------------------------------------------------------------
    # | 事实 | 出处（逐字） |
    # |---|---|
    # | 确认键 Z ⇄ `control_check_pressed(0)` | `obj_mainchara_Step_0` |
    # | 交互出口 = `event_user(0)` | 同上（= `obj_mainchara_Other_12`） |
    # | 交互做的事 | `obj_mainchara_Other_12`：`if (global.interact==0 && global.flag[17]==0)
    #   { snd_play(snd_squeak); global.interact=5; global.menuno=0; control_clear(2); }` |
    # | 主角移动 = `obj_time.*` 布尔 × **3 px/帧** | `obj_mainchara_Step_0` |
    # | 灵魂移动 = **同一组** `obj_time.*` 布尔 × `global.sp` | `obj_heart_Step_0` |
    # ⇒ **原作里"操控谁"是同一套输入（`obj_time` 四个布尔）指向不同实体**，
    #   区别只在速度。所以"附身"在本项目里的正确形状 = **换方向键的消费方**，
    #   **不是新造一套附身物理**（没有加速度、没有跟随、没有光效）。
    #
    # ★ 与原作**不同的两处**（必须记住，不许冒充原作）
    # ------------------------------------------------
    # 1. **"征求同意"是本项目扩展**：原作只有 Kris 一人可操控，不存在"问对方能不能附身"。
    #    用户口径把它加进来 ⇒ `possession.ConsentState` 显式建模（三态：未决/同意/拒绝）。
    # 2. **特效只用原作已有的**：用户说"特效用原作的" ⇒ 只有 `snd_squeak` 音效
    #    + 灵魂收起/角色接管这两个**原作里真实发生过的**表现，
    #    **不新造**原作没有的粒子/闪光/拖影。
    # ==================================================================

    #: 附身总开关（与 `SOUL_ENABLED` / `GHOST_ENABLED` 同形）。
    #: `False` ⇒ `init_possession()` 建完空壳就返回，Z 键退化成"什么都没发生"。
    #: ⚠️ 保留它本身**不是死代码**：这是"附身出问题"时的一刀定位开关。
    POSSESSION_ENABLED = True

    def init_possession(self):
        """建附身状态机 + 收集可附身目标。

        失败语义与灵魂 / 幽灵同规：**只降级、不抛出**（附身坏了桌宠照常跑），
        且 `self.possession is None` 时 Z 键入口直接返回，不会半死不活。
        """
        # 先全部预声明成 None/空 —— 中途任何一步失败，宿主也不缺属性
        # （本项目踩过"状态只在成功路径上创建"的坑：失败后别处 getattr 就炸）。
        self.possession = None
        self._possession_targets = {}

        if not getattr(self, 'POSSESSION_ENABLED', True):
            _log.info('附身总开关 POSSESSION_ENABLED=False ⇒ 不建附身（用它定位问题）')
            return

        try:
            self.possession = possession_mod.PossessionState()
            # ★ 第85轮 I2：把**当前场景的明暗世界**喂给附身状态机（决定基准速度 3 / 4）。
            #   判不出来 ⇒ None ⇒ `drive` 回落到 `HERO_SPEED_PX`（第82轮行为，不猜）。
            self._possession_sync_world()
            # 从 NPC 登记表收集可附身目标（谁能附身只有 `POSSESSION_KINDS` 一处定义）。
            # ★ 登记表在真机里是 `npc_system.NpcRegistry` **对象**（不是 dict/list）——
            #   `build_targets` 已按 duck typing 吃 `.all()`，这里只负责拿到它。
            #   取不到 ⇒ 传 None ⇒ 空表（Z 键会如实报"没有可附身目标"，不会假成功）。
            reg = getattr(self, 'npc_registry', None)
            targets = possession_mod.build_targets(reg, scene_of=self._npc_scene_of)
            self._possession_targets = {t.npc_id: t for t in targets}
            _log.info('附身就绪：可附身目标 %d 个（%s）；%s',
                      len(self._possession_targets),
                      '、'.join(sorted(self._possession_targets)) or '无',
                      self.possession.describe())
        except Exception:
            _log.exception('附身初始化失败（附身功能不可用，宠物照常运行）')
            self.possession = None
            return

    def _possession_sync_world(self):
        """★ 第85轮 I2：把当前场景的明/暗世界同步给附身状态机。

        速度表要的那个"世界"从**唯一一处**取：`scene_system.world_of_scene()`
        （与道具系统 `main.py` 4154 行、场景渲染同一来源）。**不在这里另算一份**
        —— "同一份规则两处算"是本项目最贵的坑。

        取不到（场景系统未就绪 / 该场景世界未判定）⇒ 传 `None` ⇒ 状态机把速度
        回落到 `HERO_SPEED_PX`（第82轮既有行为）。**不猜成光世界**。
        """
        poss = getattr(self, 'possession', None)
        if poss is None:
            return None
        try:
            # ★ 第243轮（全量审查 · 高）：`world_of_scene` 只认 `SceneState` 或 dict ——
            #   `current_scene` 是**字符串**（场景 id），传进去恒返回 None（速度表退回
            #   HERO_SPEED_PX：暗世界 4 / 奔跑 4~9 全失效）。改传 `_scene_state`。
            scene = self.__dict__.get('_scene_state')
            world = scene_system_mod.world_of_scene(scene) if scene else None
            return poss.set_world(world)
        except Exception as e:
            _log.debug('附身世界同步失败（速度回落常量）: %s', e)
            return None

    def _npc_scene_of(self, npc_id):
        """某个 NPC 当前在哪（供"附身要求同场景"校验）。

        ★ 第244轮（全量审查 · 中）：改走 `_npc_roam_scene_of(npc_id)`（层2 驻留覆盖
          优先、回落 `book.scene_of` —— 全仓"他现在在哪"的唯一口径）。原来无参调
          `_npc_scene_roster()`（它**必须传 scene_id** 且返回 **list**）⇒ TypeError
          被 except 吞掉 ⇒ **恒 None** ⇒ "附身要求同场景"的校验形同虚设。
        取不到 ⇒ 返回 `None`（= 不校验，**不拿未知当"不同"**）。
        """
        try:
            fn = getattr(self, '_npc_roam_scene_of', None)
            return fn(npc_id) if callable(fn) else None
        except Exception:
            return None

    def _possession_target_at(self):
        """选一个"当前可附身的目标"（本场景的、离灵魂最近的）。

        判定序（**顺序即优先级**）：
          1. 没有附身系统 / 没有目标 ⇒ `(None, 原因)`；
          2. **只取与当前场景一致**的目标（scene 为 None 的也纳入，见 `request` 注释）；
          3. 多个 ⇒ 按灵魂位置取最近（复用 `soul_entity.pick_nearest`，与 E 键同一套）。
        """
        poss = getattr(self, 'possession', None)
        if poss is None:
            return (None, '附身系统未就绪')
        targets = list((self.__dict__.get('_possession_targets') or {}).values())
        if not targets:
            return (None, '登记表里没有可附身目标')
        cur = self.__dict__.get('current_scene')
        cands = [t for t in targets
                 if t.scene is None or cur is None or t.scene == cur]
        if not cands:
            return (None, '当前场景没有可附身角色（他们在别处）')
        # 按灵魂位置取最近（灵魂不可见 / 无坐标 ⇒ 退回第一个，并如实说明）。
        soul = getattr(self, 'soul', None)
        if soul is not None and self._soul_visible():
            try:
                pt = soul_entity_mod.screen_to_room(
                    soul.state.center()[0], soul.state.center()[1],
                    self._soul_room_rect(), self._virtual_screen_size())
            except Exception:
                pt = None
            if pt is not None:
                # 用目标所在场景的 marker 位置不好拿 ⇒ 退回"按 npc_id 顺序"，
                # ★ 因为本地图没有"NPC 在房间里的坐标"这个量（真有的话该走
                #   `npc_placement`），这里**如实退回**并说明，不伪造距离。
                key, dist = soul_entity_mod.pick_nearest(
                    pt, [(t.npc_id, 0.0, 0.0) for t in cands])
                if key is not None:
                    for t in cands:
                        if t.npc_id == key:
                            return (t, '按登记顺序选第一件（NPC 房间坐标未纳入比较）')
        return (cands[0], '按登记顺序选第一件')

    def toggle_possession(self):
        """★ R5 的主入口（Z 键）：附身 / 解除。

        返回 True 表示"这次按 Z 确实做了件事"（附身成功 / 发起征求 / 解除），
        False 表示"什么都没发生"（没有目标 / 被拒 / 系统未就绪）。

        ★ 为什么"再按一次 Z 解除"而不是"另一个键解除"：用户口径是"交互键用 Z"，
          而解除附身就是同一个交互的逆操作 —— 原作用 `control_check_pressed(0)`
          既做交互也做取消（`global.interact` 那一套），所以一个键两态是**原作形状**。
        """
        poss = getattr(self, 'possession', None)
        if poss is None:
            _log.info('附身请求被忽略：附身系统未就绪（POSSESSION_ENABLED=%s）',
                      getattr(self, 'POSSESSION_ENABLED', None))
            return False
        try:
            # ★★ 第85轮 I5：确认键输入的**缓冲窗口**（原作 `onebuffer = 5`）。
            #   对话刚结束的 5 帧内，确认键**不生效**（防"阅读没完就误触下一段"）。
            #   ⚠️ 只在**发起**时判；**解除附身不吃缓冲**（解除是"安全方向"的动作，
            #     原作的缓冲是防误触**新交互**，不是防脱离）。
            if not poss.is_possessing and not poss.is_asking:
                if not poss.accept_confirm():
                    _log.info('交互键被输入缓冲吞掉（剩余 %d 帧）', poss.confirm_buffer())
                    return False
            # 已在附身 / 正在征求 ⇒ 这一下 Z = 解除 / 取消。
            if poss.is_possessing or poss.is_asking:
                was = poss.describe()
                poss.stop('再按 Z 解除')
                self._possession_sync_soul_visibility()
                _log.info('附身解除（%s）', was)
                return True
            target, why = self._possession_target_at()
            if target is None:
                _log.info('附身：没有可附身目标（%s）', why)
                return False
            scene = self.__dict__.get('current_scene')
            mode = poss.request(target, scene=scene)
            if mode == possession_mod.MODE_ASKING:
                self._possession_ask_consent(target)
                return True
            if mode == possession_mod.MODE_POSSESSED:
                self._possession_on_begin(target)
                return True
            _log.info('附身未成立：%s（%s）', poss.describe(), why)
            return False
        except Exception:
            _log.exception('附身切换异常（已忽略，宠物照常运行）')
            return False

    def _possession_on_begin(self, target):
        """附身成立 ⇒ 收起灵魂（**操控权已转移**）+ 原作 `snd_squeak` 音效 + `control_clear(2)`。"""
        try:
            # ★ 第83轮 R6 互斥（对偶裁决）：附身接管 ⇒ 先解除带路。
            #   两处裁决必须成对（`toggle_escort` 里是"带路接管先解除附身"），
            #   否则会出现"角色既被附身又在带路" = 同一帧两处写坐标。
            esc = getattr(self, 'escort', None)
            if esc is not None and esc.active:
                was = esc.describe()
                esc.stop('被附身接管')
                _log.info('附身接管：先解除带路（%s）', was)
            # ★★ 原作 `control_clear(2)`（第84轮取证补齐）：
            #   `obj_mainchara_Other_12`：`snd_play(snd_squeak); global.interact=5;
            #                              global.menuno=0; control_clear(2);`
            #   —— 附身那一下要**清掉所有已按下的旧键**，否则"按住方向键时按 Z"
            #      会把灵魂残留的按键直接喂给刚接管的角色 ⇒ 角色自己跑起来。
            #   ★ 与 `PossessionState._begin()` 里的 `self._pressed.clear()` **不是同一件事**：
            #     那边清的是"归属新主人的那份账"，这边清的是**旧主人（灵魂）**的账。
            #     两处都必要（少一处就漏一边），但**不许把两处合并**（合并后一侧恒空）。
            # ⚠️ API 事实（第84轮实测钉死，别再凭印象写）：
            #   `self.soul` 的类型是 **`SoulOverlay`**，它的方法表里
            #   **没有 `clear_keys`**，只有 **`release_all()`**（内部转调 `self.state.clear_keys()`）。
            #   ⇒ 这里**必须**用 `soul.release_all()`；写成 `soul.clear_keys()` 会
            #     AttributeError 被下面的 except 吞掉 ⇒ 「补了 control_clear(2)」**其实没补**。
            #   （初版正是这么写错的，已由 check84 D 段 AST 判据钉住。）
            soul = getattr(self, 'soul', None)
            if soul is not None:
                try:
                    soul.release_all()
                except Exception:
                    _log.debug('附身时清灵魂按键失败（忽略）')
            # ★ 灵魂收起而不是隐藏控件：附身期间方向键归角色，灵魂留着会"两边都在动"。
            #   解除时 `_possession_sync_soul_visibility()` 会把它叫回来。
            self.hide_soul()
            # ★ 特效只用原作已有的：`obj_mainchara_Other_12` 里交互成功播 `snd_squeak`。
            self._possession_play_squeak()
            _log.info('附身成立：%s', target)
        except Exception:
            _log.exception('附身成立后的收尾失败（忽略）')

    def _npc_consent_verdict(self, npc_id):
        """第248轮：NPC 同不同意（附身 / 带路征求）—— 规则判定，不调模型。

        口径：**跟他说过话才同意** —— 读他自己那份记忆 `npc_memory.history(npc_id)`，
        有 `who == 'player'`（用户对他说过话）⇒ True；没聊过 / 记忆未就绪 ⇒ False。
        为什么用"聊过"当同意：本项目没有"熟络度"这种 NPC↔用户数值（`npc_bonds` 只记
        NPC↔NPC），不编数；"他记得你"是现成的、可解释的事实。
        """
        try:
            mem = getattr(self, 'npc_memory', None)
            if mem is None or not callable(getattr(mem, 'history', None)):
                return False
            for e in (mem.history(npc_id) or []):
                if isinstance(e, dict) and str(e.get('who') or '') == 'player':
                    return True
            return False
        except Exception as e:
            _log.debug('同意判定异常（按不同意处理）: %s', e)
            return False

    def _possession_ask_consent(self, target):
        """对需要同意的角色发起"征求同意"——走**既有的对话通道**。

        ★ 第84轮口径「所有人附身都要经过同意」⇒ **本方法现在是附身的常规路径**
          （不再是 Niko 专用分支）；台词取 `target.name`，不写死名字。

        ★ 为什么走对话气泡而不自造一个弹窗：本项目"说话"只有一条出口
          （`dialogue_ui.add_dialogue`），另开一条迟早分叉（同 `_item_menu_message`）。
        ★ 为什么这也算"特效照原作"：原作里交互的**唯一可见反馈**就是
          `snd_squeak` + 文字/对话，这里照此办理。
        """
        try:
            name = target.name
            self._item_menu_message(
                '* 我（雷尔赛）看向 %s：「……可以让我来一下吗？」' % name)
            self._possession_play_squeak()
            # ★ 第248轮：征求必须有下文 —— 规则判定他同不同意（聊过才同意）：
            #   同意 ⇒ `grant()` 进附身并走成立收尾；不同意 ⇒ `refuse()`（记下拒绝态）。
            #   原来只弹一句问话就停住（`MODE_ASKING` 永远没人应答 ⇒ 51 个角色都附身不了）。
            poss = getattr(self, 'possession', None)
            if poss is not None and poss.is_asking:
                if self._npc_consent_verdict(getattr(target, 'npc_id', None)):
                    if poss.grant() == possession_mod.MODE_POSSESSED:
                        self._possession_on_begin(target)
                else:
                    poss.refuse()
                    self._item_menu_message('* %s 摇了摇头。' % name)
        except Exception:
            _log.exception('征求同意提示失败（忽略）')

    def _possession_play_squeak(self):
        """播原作的 `snd_squeak`（交互成功音）。找不到素材 ⇒ 静默跳过（**不假报**）。

        ★ 为什么单独抽一个方法：音效系统（`sound_manager`）的播放接口在本项目里
          有多条路径，抽出来便于回归锁只断言"它被调了"，不绑死某一条播放实现。
        """
        try:
            sm = getattr(self, 'sound_manager', None)
            if sm is None:
                return False
            # ★ 第248轮：走真实 API `SoundManager.play_file`（原来试的 play_sfx /
            #   play_sound / play_effect 在 SoundManager 上**都不存在** ⇒ 恒 False，
            #   等于"补了音效"其实从没响过；素材缺失时 play_file 自己静默）。
            _pf = getattr(sm, 'play_file', None)
            if callable(_pf):
                try:
                    _pf('snd_squeak.wav')
                    return True
                except Exception:
                    pass
            for meth in ('play_sfx', 'play_sound', 'play_effect'):
                fn = getattr(sm, meth, None)
                if callable(fn):
                    try:
                        fn('snd_squeak')
                        return True
                    except Exception:
                        continue
            return False
        except Exception as e:
            _log.debug('snd_squeak 播放失败（忽略）: %s', e)
            return False

    def _possession_sync_soul_visibility(self):
        """按附身状态同步灵魂可见性（解除附身 ⇒ 把灵魂叫回来）。"""
        try:
            poss = getattr(self, 'possession', None)
            if poss is None:
                return
            if not poss.is_possessing and not poss.is_asking:
                # 解除后把灵魂放回当前场景位置（若之前是显示的）。
                soul = getattr(self, 'soul', None)
                if soul is not None and not soul.isVisible():
                    self.show_soul()
        except Exception:
            _log.exception('灵魂可见性同步失败（忽略）')

    def _possession_tick(self, dt):
        """每帧推进附身（挂在 `update_movement` 的 30ms 节拍上，与灵魂同源）。"""
        poss = getattr(self, 'possession', None)
        if poss is None:
            return False
        try:
            if not poss.is_possessing:
                return False
            # ★★ 第85轮 I4：**派发全局闸**（原作 `global.interact`）。
            #   整段移动代码在原作里裹在 `if (global.interact == 0)` 里 ⇒ 闸非 0 时
            #   被附身角色**整帧不动**。这里每帧刷新一次（闸是"当前状态"不是"事件"）。
            #   ⚠️ 取值只映射本项目**真实存在**的两种"锁输入"情形，不编档位：
            #      · 菜单打开 ⇒ `INTERACT_MENU`（原作菜单键分支就是 `global.interact = 5`）；
            #      · 否则     ⇒ `INTERACT_FREE`（对话中走 `onebuffer` 那条 I5 路径，
            #                    本项目没有"对话锁定主角"这一步 —— 它只在 Z 交互那一刻）。
            poss.set_interact(self._interact_level())
            moved = poss.drive(dt)
            # 钳进当前房间（没有房间几何 ⇒ 不钳，**不猜边界**）。
            rect = self._soul_room_rect()
            if rect is not None:
                poss.clamp_to(rect)
            return moved != (0.0, 0.0)
        except Exception as e:
            _log.debug('附身推进异常（本帧跳过）: %s', e)
            return False

    def _interact_level(self):
        """★ 第85轮 I4：当前 `global.interact` 等价档位（**唯一一处算**）。

        只映射本项目**真实存在**的两种"锁输入"情形：

        | 情形 | 返回值 | 原作出处 |
        |---|---|---|
        | `S` 菜单打开 | `INTERACT_MENU`(5) | `obj_mainchara_Step_0` 菜单键分支 `global.interact = 5;` |
        | 常态 | `INTERACT_FREE`(0) | 同上，`if (global.interact == 0)` 的"开"档 |

        ⚠️ **诚实标注**：原作还有一个 `1`（对话中，`obj_interactablesolid_Other_10`），
          但本项目**没有"对话期间锁住主角整段移动"这一步**（对话是气泡，不接管方向键），
          所以**不编这一档** —— 编了就是"看着做了，其实没对应物"。
          "对话刚结束的 5 帧不吃确认键"那条另有实现（I5，`onebuffer`）。
        """
        try:
            ui = getattr(self, 'item_menu_ui', None)
            if ui is not None and ui.is_open():
                return possession_mod.INTERACT_MENU
        except Exception:
            pass
        return possession_mod.INTERACT_FREE

    # ==================================================================
    #  剧情进度标记（PLOT MARK，第85轮 I10）—— **只记录，不销毁**
    # ==================================================================
    # ★★★ 用户口径（第85轮，逐字）：「**别毁，就是已经过完剧情了就好**」
    #
    # 原作依据（第85轮 UTMT 反编译 Deltarune ch1，逐字）：
    #   `obj_npc_susiedark_Create_0`：`if (global.plot >= 30) { instance_destroy(); }`
    #   —— 那是**出场门控**（剧情过了某点 ⇒ 该 NPC 不再生成），**不是删存档**。
    # ⇒ 本项目**照用户口径收窄**：只落一个"已过完剧情"的标记，
    #   **不做**任何 `instance_destroy` 等价物、不删 NPC / 道具 / 存档、**不门控**。
    # ★★★ 第86轮用户裁定：「**那就别判定死亡，就全部放行就好**」⇒ **没有**出场门控。
    #   标记先只落盘，能不能读、要不要用，等用户看过再裁（见报告"待裁定"）。

    #: 剧情标记总开关（与 `POSSESSION_ENABLED` / `ESCORT_ENABLED` 同形）。
    PLOT_MARK_ENABLED = True

    def init_plot_mark(self):
        """建剧情标记表（**只读 + 只写一个 True**，永不销毁任何东西）。

        失败语义与其它子系统同规：**只降级、不抛出**（标记坏了桌宠照常跑）。
        """
        self._plot_marks = {}
        if not getattr(self, 'PLOT_MARK_ENABLED', True):
            _log.info('剧情标记总开关 PLOT_MARK_ENABLED=False ⇒ 不记标记')
            return
        try:
            # ★ 复用 `data_store`（第35轮起"数据只走一个入口"的硬规矩）读持久化的标记。
            store = getattr(self, 'data_store', None)
            if store is not None and hasattr(store, 'get'):
                self._plot_marks = plot_mark_mod.load_dict(
                    store.get('plot_marks'))[0]
            _log.info('剧情标记就绪：已记录 %d 条（%s）',
                      len(self._plot_marks),
                      '、'.join(plot_mark_mod.done_keys(self._plot_marks)) or '无')
        except Exception:
            _log.exception('剧情标记初始化失败（标记功能不可用，宠物照常运行）')
            self._plot_marks = {}

    def mark_plot_done(self, what, note=None):
        """★ **只记录**"`what` 已过完"（用户口径「别毁，就是已经过完剧情了就好」）。

        本方法**只做两件事**：① 在内存表里写一个 `True`；② 尝试落盘。
        **没有任何"销毁"分支** —— 这是刻意的（原作那句 `instance_destroy()` 在本项目
        **被用户口径明确否决**，见模块头）。

        :return: 是否**新增**了一条（重复标记返回 False，但表状态不变）。
        """
        try:
            before = len(self._plot_marks or {})
            self._plot_marks = plot_mark_mod.mark_done(
                self._plot_marks or {}, what, note=note)
            added = len(self._plot_marks) > before
            if added:
                self._plot_marks_save()
                _log.info('剧情标记：已过完「%s」%s', what,
                          '（%s）' % note if note else '')
            return added
        except Exception:
            _log.exception('剧情标记写入失败（忽略，不影响其它功能）')
            return False

    def is_plot_done(self, what):
        """`what` 是否已过完（**只读**）。"""
        try:
            return plot_mark_mod.is_done(self._plot_marks or {}, what)
        except Exception:
            return False

    def _plot_marks_save(self):
        """把标记表落盘（走 `data_store` 唯一入口；失败**只记日志**，不抛出）。"""
        try:
            store = getattr(self, 'data_store', None)
            if store is not None and hasattr(store, 'set'):
                store.set('plot_marks', plot_mark_mod.as_dict(self._plot_marks))
            else:
                _log.debug('剧情标记：无 data_store ⇒ 仅存内存')
        except Exception:
            _log.exception('剧情标记落盘失败（保留内存态）')

    # ==================================================================
    #  带路（ESCORT，第83轮 R6）—— G 键请求某个角色带着灵魂走
    # ==================================================================
    # 用户口径（第76轮需求锁定原话，逐字）：「R6 可请求角色带灵魂走」。
    # ★ 本轮两条用户裁定（2026-10-03，逐字）：
    #   「**新增 G 键**」（与 Z=R5 附身完全分开）＋「**完全照原作（直接置位）**」。
    # ★★ 原作依据 / 诚实标注（见 `modules/escort.py` 模块头）：
    #   机制照抄毛毛虫（`obj_caterpillarchara` 的 25 帧历史 + `target = 12+slot*12`），
    #   ⚠️ 但**方向与原作相反**（原作主角带路队友跟随；R6 角色带路灵魂跟随），
    #   且原作**没有"灵魂"这个可被带领的实体** ⇒ R6 整体是**本项目扩展**。
    # ⚠️ 与 R5 **互斥**：见 `toggle_escort` 与 `_possession_on_begin` 的对偶裁决。

    #: 带路总开关（与 `POSSESSION_ENABLED` / `SOUL_ENABLED` 同形）。
    #: `False` ⇒ `init_escort()` 建完空壳就返回，G 键退化成"什么都没发生"。
    #: ⚠️ 保留它本身**不是死代码**：这是"带路出问题"时的一刀定位开关。
    ESCORT_ENABLED = True

    def init_escort(self):
        """建带路状态机 + 复用 R5 的同意表。

        失败语义与灵魂 / 幽灵 / 附身同规：**只降级、不抛出**（带路坏了桌宠照常跑），
        且 `self.escort is None` 时 G 键入口直接返回，不会半死不活。
        """
        self.escort = None
        self._escort_targets = {}
        if not getattr(self, 'ESCORT_ENABLED', True):
            _log.info('带路总开关 ESCORT_ENABLED=False ⇒ 不带路（用它定位问题）')
            return
        try:
            # ★★ 复用 R5 的同意表（**同一份**，不另建 —— "同一份规则两处算"是最贵的坑）。
            #   `possession` 已在 `init_possession()` 里建好；顺序保证见 init_npc_systems。
            poss = getattr(self, 'possession', None)
            consent = getattr(poss, 'consent', None) if poss is not None else None
            self.escort = escort_mod.EscortState(leader_id=None, consent=consent)
            self._escort_targets = dict(getattr(self, '_possession_targets', None) or {})
            _log.info('带路就绪：可请求带路目标 %d 个（%s）；同意表%s',
                      len(self._escort_targets),
                      '、'.join(sorted(self._escort_targets)) or '无',
                      '复用 R5' if consent is not None else '独立兜底')
        except Exception:
            _log.exception('带路初始化失败（带路功能不可用，宠物照常运行）')
            self.escort = None

    def _escort_target_at(self):
        """选一个"当前可请求带路的目标"（本场景的）。

        ★ 复用 R5 的同一套选择逻辑（`_possession_target_at` 的候选集）——
          不另写一份"谁在场"，否则两处对"他在不在这个场景"的理解会分叉。
          与 R5 的唯一区别：R5 会为"取最近"做灵魂位置比较，这里**如实退回登记顺序**
          （NPC 房间坐标未纳入比较，同 R5 的说明）。
        """
        esc = getattr(self, 'escort', None)
        if esc is None:
            return (None, '带路系统未就绪')
        targets = list((self.__dict__.get('_escort_targets') or {}).values())
        if not targets:
            return (None, '登记表里没有可带路目标')
        cur = self.__dict__.get('current_scene')
        cands = [t for t in targets
                 if getattr(t, 'scene', None) is None or cur is None
                 or t.scene == cur]
        if not cands:
            return (None, '当前场景没有可带路角色（他们在别处）')
        return (cands[0], '按登记顺序选第一件（NPC 房间坐标未纳入比较）')

    def toggle_escort(self):
        """★ R6 的主入口（G 键）：请求带路 / 结束带路。

        返回 True 表示"这次按 G 确实做了件事"（发起请求 / 开始带路 / 结束），
        False 表示"什么都没发生"（没有目标 / 被拒 / 系统未就绪）。

        ★★ 与 R5 的**互斥裁决**（写在入口，一处即可）：
          · 若正在**附身**中 ⇒ 先 `stop` 附身（附身时角色归用户操控，
            "同一个角色既被操控又带路"是同帧两处写坐标的经典事故）；
          · 再按 G ⇒ 结束带路。
        """
        esc = getattr(self, 'escort', None)
        if esc is None:
            _log.info('带路请求被忽略：带路系统未就绪（ESCORT_ENABLED=%s）',
                      getattr(self, 'ESCORT_ENABLED', None))
            return False
        try:
            # ---- 互斥：附身优先被解除（G 是"要用带路"，所以让位的是附身）----
            poss = getattr(self, 'possession', None)
            if poss is not None and (poss.is_possessing or poss.is_asking):
                was = poss.describe()
                poss.stop('被带路请求接管')
                self._possession_sync_soul_visibility()
                _log.info('带路接管：先解除附身（%s）', was)

            # ---- 已在带路/征求 ⇒ 这一下 G = 结束 / 取消 ----
            if esc.active:
                was = esc.describe()
                esc.stop('再按 G 结束')
                _log.info('带路结束（%s）', was)
                return True

            target, why = self._escort_target_at()
            if target is None:
                _log.info('带路：没有可请求目标（%s）', why)
                return False
            # 带路者必须与灵魂同场景（复用 R5 的场景来源，不另算）。
            scene = self.__dict__.get('current_scene')
            leader_scene = self._npc_scene_of(target.npc_id)
            # ★ 分类从 R5 的**唯一真源**取（`POSSESSION_KINDS`），不另建表。
            kind = possession_mod.kind_of(target.npc_id)
            if kind == possession_mod.KIND_FORBIDDEN:
                _log.info('带路：%s 不可带路', target.npc_id)
                return False
            mode = esc.request(target.npc_id, kind=kind, scene=scene,
                               leader_scene=leader_scene)
            if mode == escort_mod.ESCORT_ASKING:
                self._escort_ask_consent(target)
                return True
            if mode == escort_mod.ESCORT_LEADING:
                self._escort_on_begin(target)
                return True
            _log.info('带路未成立：%s（%s）', esc.describe(), why)
            return False
        except Exception:
            _log.exception('带路切换异常（已忽略，宠物照常运行）')
            return False

    def _escort_on_begin(self, target):
        """带路成立 ⇒ 把轨迹初值设成"带路者当前位置"，并让灵魂可见。"""
        try:
            soul = getattr(self, 'soul', None)
            if soul is not None and not self._soul_visible():
                self.show_soul()
            # ★ 轨迹初值 = 带路者当前位置（照抄原作 `remx[i]` 的初值）
            #   ⇒ 必须**填满**而不是清空，否则前 12 帧灵魂会被从 (0,0) 拽过来。
            #   带路者房间坐标本项目没有 ⇒ 用**灵魂当前房间坐标**做初值
            #   （等价于"带路者就站在灵魂这里"），并如实说明：轨迹会随
            #   带路者真实位置逐帧覆盖，初值只影响最前面的 lag 帧。
            x, y = self._escort_leader_seed_xy()
            esc = self.escort
            esc.reset_trace(x, y)
            self._escort_play_squeak()
            _log.info('带路成立：%s（轨迹初值 %.1f,%.1f）', target, x, y)
        except Exception:
            _log.exception('带路成立后的收尾失败（忽略）')

    def _escort_leader_seed_xy(self):
        """带路者轨迹的初值坐标（逻辑房间坐标）。

        ★ 优先用**灵魂当前所在**的房间坐标：本项目没有"NPC 在房间里的坐标"
          这个量（同 R5 的如实说明）⇒ 用灵魂位置当"带路者此刻就在你旁边"，
          是最不撒谎的初值。取不到 ⇒ `(0.0, 0.0)`，并让调用方照常填满
          （填满保证不会穿屏；(0,0) 顶多让头 12 帧的灵魂位置不准，随后被真值覆盖）。
        """
        try:
            soul = getattr(self, 'soul', None)
            if soul is not None:
                pt = soul_entity_mod.screen_to_room(
                    soul.state.center()[0], soul.state.center()[1],
                    self._soul_room_rect(), self._virtual_screen_size())
                if pt is not None:
                    return (float(pt[0]), float(pt[1]))
        except Exception:
            pass
        return (0.0, 0.0)

    def _escort_ask_consent(self, target):
        """对需要同意的角色发起"征求同意"——走**既有的对话通道**。

        ★ 与 R5 的自造弹窗纪律一致：本项目"说话"只有一条出口
          （`dialogue_ui.add_dialogue` 的薄封装 `_item_menu_message`），
          另开一条迟早分叉。
        """
        try:
            self._item_menu_message(
                '* 我（雷尔赛）看向 %s：「……可以带我一起去吗？」' % target.name)
            self._escort_play_squeak()
            # ★ 第248轮：征求必须有下文（与附身同一口径：聊过才同意）
            esc = getattr(self, 'escort', None)
            if esc is not None and esc.is_asking:
                if self._npc_consent_verdict(getattr(target, 'npc_id', None)):
                    if esc.grant() == escort_mod.ESCORT_LEADING:
                        self._escort_on_begin(target)
                else:
                    esc.refuse()
                    self._item_menu_message('* %s 摇了摇头。' % target.name)
        except Exception:
            _log.exception('带路征求同意提示失败（忽略）')

    def _escort_play_squeak(self):
        """播原作的 `snd_squeak`（交互成功音）。找不到素材 ⇒ 静默跳过（**不假报**）。

        ★ 与 R5 同款：抽成独立方法，回归锁只断言"它被调了"，
          不绑死某一条播放实现。
        """
        try:
            sm = getattr(self, 'sound_manager', None)
            if sm is None:
                return False
            # ★ 第248轮：走真实 API `SoundManager.play_file`（同 `_possession_play_squeak`）
            _pf = getattr(sm, 'play_file', None)
            if callable(_pf):
                try:
                    _pf('snd_squeak.wav')
                    return True
                except Exception:
                    pass
            for meth in ('play_sfx', 'play_sound', 'play_effect'):
                fn = getattr(sm, meth, None)
                if callable(fn):
                    try:
                        fn('snd_squeak')
                        return True
                    except Exception:
                        continue
            return False
        except Exception as e:
            _log.debug('snd_squeak 播放失败（忽略）: %s', e)
            return False

    def _escort_tick(self, dt):
        """每帧推进带路（挂在 `update_movement` 的 30ms 节拍上，与灵魂同源）。

        返回 True 表示本帧**灵魂位置被带路改变**。

        ★ 用户裁定「完全照原作（直接置位）」⇒ 这里就是直接置位：
          灵魂位置 = 带路者轨迹里「滞后 12 帧」那一点（`escort.step`）。
        ⚠️ 带路者位置的**真值来源**：本项目没有"NPC 的房间坐标"这个量
          （同 R5 如实说明）⇒ 本帧的带路者位置取**灵魂当前位置**再做一步
          位移（即：灵魂跟着"自己上一帧的位置"走，等于**原地不动**）。
          这显然不是"带路"。
          ⇒ 因此本 tick **只做"如果调用方喂了带路者位置，就推进"**，
            带路者位置的注入留给 P3（`npc_roam` 有 NPC 位置时）。
            **本轮如实登记：带路位置源未接线**，见 `WIRING` 与报告。
        """
        esc = getattr(self, 'escort', None)
        if esc is None:
            return False
        try:
            if not esc.needs_step():
                return False
            # ★ 带路者位置：优先问 NPC 生活层要（若它在位），否则如实返回 None
            #   （即本轮不推进）—— **不拿灵魂位置冒充带路者**（那会变成原地打转）。
            lx, ly = self._escort_leader_xy(esc.leader_id)
            if lx is None:
                return False
            pt = esc.step(lx, ly)
            if pt is None:
                return False
            self._escort_apply_soul_xy(pt[0], pt[1])
            return True
        except Exception as e:
            _log.debug('带路推进异常（本帧跳过）: %s', e)
            return False

    #: ★★ 诚实登记：带路者位置的来源在**本轮未接线**（见报告 §遗留）。
    #:    结构：`{'wired': bool, 'source': str, 'not_yet': [说明...]}`
    #: 为什么要有这个字典：本项目纪律 —— "函数写对了 ≠ 产品用上了"，
    #: 而"未接线"必须能被一眼看到，不能靠读代码猜。
    ESCORT_WIRING = {
        'wired': False,
        'source': 'npc_roam/npc_placement（NPC 房间坐标）',
        'not_yet': [
            '带路者房间坐标：本项目当前没有"N PC 在房间里的坐标"这个量',
            'npc_roam 有场景级位置但未暴露逐帧房间坐标',
            '⇒ G 键可发起/结束带路、状态机与轨迹采样已就绪，但位置源待 P3 接入',
        ],
    }

    def _escort_leader_xy(self, leader_id):
        """问 NPC 生活层要带路者的**房间坐标**。拿不到 ⇒ `(None, None)`（不猜）。

        ★ 与 `_npc_scene_of` 同一条纪律：**取不到就是取不到**，
          绝不用灵魂位置/屏幕坐标冒充（那会产生"灵魂原地打转"这种假带路）。
        """
        if not leader_id:
            return (None, None)
        try:
            provider = getattr(self, '_npc_room_xy_of', None)
            if callable(provider):
                xy = provider(leader_id)
                if isinstance(xy, (list, tuple)) and len(xy) == 2:
                    return (float(xy[0]), float(xy[1]))
        except Exception as e:
            _log.debug('取带路者坐标失败（%s）: %s', leader_id, e)
        return (None, None)

    def _escort_apply_soul_xy(self, x, y):
        """把灵魂搬到**逻辑房间坐标** `(x, y)`（**本轮唯一写灵魂位置的地方**）。

        ★ 灵魂的位置真值在 `soul.state.x/y`，且那对坐标是**屏幕坐标**
          （`SoulOverlay.apply_state_pos` 直接 `self.move(x, y)`）——
          所以这里必须先把房间坐标**逆映射**回屏幕坐标。
        ★ 逆映射与 `_screen_point_to_room_rect` **同口径**（同一套归一化，
          见 `_room_point_to_screen`）：两处各写一遍迟早分叉。
        """
        try:
            soul = getattr(self, 'soul', None)
            if soul is None:
                return False
            sp = self._room_point_to_screen(x, y)
            if sp is None:
                return False
            state = getattr(soul, 'state', None)
            if state is None:
                return False
            state.x, state.y = float(sp[0]), float(sp[1])
            # ★ 走既有的位置同步（灵魂位置的**唯一写窗口路径**）——
            #   不新造一条"直接 move"，否则就绕过了它的"位置没变就不动"优化。
            soul.apply_state_pos()
            return True
        except Exception as e:
            _log.debug('带路置位灵魂失败: %s', e)
            return False

    def _room_point_to_screen(self, rx, ry):
        """逻辑房间坐标 `(rx, ry)` → **屏幕坐标**（`_screen_point_to_room_rect` 的逆）。

        ★★ 为什么必须有它（而且必须放这儿）：第76轮把"屏幕→房间"的公式抽成了
        `_screen_point_to_room_rect` 作为单一真源，但**它没有逆映射**。
        R6 需要"把房间坐标写回屏幕"，若在外面另写一套换算 ⇒ 两套公式迟早分叉
        （本项目最贵的坑）。所以逆映射**紧贴正映射**，用同一组变量名与同一套
        夹取规则，可被 A/B 判据锚住（正→逆→正 应当回到原值）。

        口径与原公式对齐：
          正：`fx = clamp(cx / sw)`，`tcx = rl + rw * fx`，返回中心 = `tcx`
          逆：`fx = (rx - rl) / rw`，`cx = fx * sw`
        `room_rect` 为 `None` ⇒ 退回"屏幕坐标即房间坐标"（与正映射的退回分支对称）。
        """
        try:
            rx = float(rx)
            ry = float(ry)
        except (TypeError, ValueError):
            return None
        if not (math.isfinite(rx) and math.isfinite(ry)):
            return None
        room_rect = self._soul_room_rect()
        sw, sh = self._virtual_screen_size()
        if not room_rect or len(room_rect) != 4:
            return (rx, ry)
        rl, rt, rr, rb = (float(room_rect[0]), float(room_rect[1]),
                          float(room_rect[2]), float(room_rect[3]))
        rw = max(1.0, rr - rl)
        rh = max(1.0, rb - rt)
        fx = min(1.0, max(0.0, (rx - rl) / rw))
        fy = min(1.0, max(0.0, (ry - rt) / rh))
        return (fx * float(sw) if sw > 0 else 0.0,
                fy * float(sh) if sh > 0 else 0.0)

    # ==================================================================
    #  幽灵（GHOST，第67轮）—— 定点幽灵：走近才清晰，决心强才看得清
    # ==================================================================
    # 用户口径（第64轮原话，逐字）
    #   *「我把 chara 改了一下，就用红与黄.apk 里面的幽灵就好，
    #     只有决心强的人能看到幽灵（ralsei 是个特例）」
    # 第66轮补裁定
    #   N1「从上轮 N1 开始，用和 kris 等人接触的时间算吧」⇒ **决心 = 接触时长**
    #      （★ 用户改了口径：此前我建议的是"Ralsei↔用户信任度"，`relationship.py`
    #       里**没有"与 NPC 接触时长"这个量**，所以这条只能新建。）
    #   N2「N2 定点距离」                                ⇒ 照抄原作**定点距离式** alpha
    #   N3「`sprites/ghost/` 接线时机你来看就好」          ⇒ 我定：**本轮就接线**
    #
    # 为什么是"逐字照抄"而不是"看着差不多"
    # ----------------------------------
    # 距离式 alpha（`10/(dist+1)` 封顶 0.9）/ 上下浮动那四行 / 亮暗档 0.9·0.6
    # **全部有原文出处**（第64轮反编译物证 `_evidence/gml64/`）。`ghost_system` 的
    # docstring 里挂着"值 → 原文出处"对照表，回归锁 `check67` 的 D 段逐条回原文验。
    #
    # ★★ 与原作**方向相反**的一处，必须记住
    # --------------------------------
    # **两只**定点幽灵都带**"杀戮 / LV"方向**的销毁门槛：
    #   · Chara（`obj_ghostint2.Create_0`）：`obj_mainchara.kill == 1` ⇒ `instance_destroy()`
    #   · Clover（`obj_ghostint.Create_0`）：再加 `global.flag[7] == 1 || scr_murderlv() >= 12`
    # ⇒ 原作轴是「**杀过人 / LV 高 ⇒ 幽灵消失**」，而用户要的是「**决心强 ⇒ 看得见**」。
    # 两者方向相反 ⇒ 处置：**机制形状照抄、轴换成用户口径**，并在报告里如实
    # 标注为**本项目扩展**（记忆 §9：用户口径优先于我的技术判断）。
    # ⚠️ 首版这里曾写「Chara 的幽灵在 Create 里**没有任何门槛**」—— **那是假事实**
    #    （凭印象写的）。第67轮逐条回 `_evidence/gml64/` 原文时被自己的判据逮到并改正。
    # ==================================================================

    #: 幽灵总开关（与 `SOUL_ENABLED` / `NPC_ENABLED` / `SCENE_LAYER_ENABLED` 同形）。
    #: `False` ⇒ `init_ghost()` 建完空壳就返回，所有入口退化成"什么都没发生"。
    #: ⚠️ 保留它本身**不是死代码**：这是"幽灵出问题"时的一刀定位开关。
    GHOST_ENABLED = True

    #: 接触时长落盘文件（走 `data_store` 唯一存储入口，与 `RELATIONSHIP_FILE` 同规）。
    GHOST_FILE = 'ghost_state.json'

    #: 幽灵相对桌宠中心的**出生偏移**（屏幕像素）。
    #: ★ 为什么是 96 而不是 0：`dist < 100` 才会显形（照抄 `Step_1`），取 96 正好落在
    #:   "刚好看得见的边缘" —— 用户第一眼看到的就是那只**几乎透明的**幽灵，把宠物
    #:   拖近它会变亮、拖远会淡出，机制**一眼可见**（贴脸出生反而看不出"距离式"）。
    #: ⚠️ 只决定**出生**位置：定点模式下之后它**定点不动**（"定点"的定义见
    #:   `ghost_system`）；跟飘模式下只决定**第一帧之前**它待在哪。
    GHOST_SPAWN_OFFSET = (96.0, -6.0)

    #: ★★ 第74轮 B5：产品用**哪只幽灵**（取自原作的两只，机制不同）。
    #:   用户裁定原话（逐字）：「**B5 幽灵停走式 alpha | 接，按原作 | 照抄：
    #:   站住显形 / 走动淡出**」。
    #:   * `MODE_FIXED`  —— `obj_ghostint2`：**定点**，alpha 只认"到固定点的距离"；
    #:   * `MODE_FOLLOW` —— `obj_ghostbuds`：**跟飘**，贴着主角走，alpha 认"走没走"
    #:     （站住升到封顶、走动每帧 -0.05）。
    #:   ★ 为什么倾向 `MODE_FOLLOW`：桌宠是**会满地跑**的实体，而"定点幽灵"要用户
    #:     把宠物**拖到那个固定点旁边**才看得见 —— 机制在，但**看不见**。跟飘那只
    #:     贴在宠物身上，"站住显形 / 走动淡出"是**一眼可见**的行为，也更像原作的
    #:     城堡镇（Ralsei 走到哪，他们跟到哪）。
    #:   ⚠️ **定点通路一行未删**：`MODE_FIXED` 仍在 `ghost_system` 里被回归锁 B/C 段
    #:     整段守着（C41 还额外钉住"模块默认仍是 FIXED"）—— 想换回去只改这一行。
    GHOST_MODE = ghost_system_mod.MODE_FOLLOW

    #: 接触时长多久落一次盘（秒）。★ 别每帧写：那是 30 次/秒的小文件 IO。
    #: 另有退出兜底（`cleanup_on_exit`），所以 30s 丢不了多少。
    GHOST_SAVE_EVERY = 30.0

    def init_ghost(self):
        """建幽灵：素材 → 状态（含接触时钟）→ 独立顶层窗口 → 出生点。

        失败语义与灵魂 / 道具 / NPC 同规：**只降级、不抛出**（幽灵坏了桌宠照常跑），
        且 `self.ghost is None` 时 `_ghost_tick()` 直接返回、所有入口退化成
        "什么都没发生"，不会半死不活地"看得见窗口但不动"。
        """
        # 先全部预声明成 None/空 —— 中途任何一步失败，宿主也不缺属性
        # （本项目踩过"状态只在成功路径上创建"的坑：失败后别处 getattr 就炸）。
        self.ghost = None
        self.ghost_state = None
        self.ghost_contact = None
        self._ghost_path = None
        self._ghost_last_save = 0.0

        if not getattr(self, 'GHOST_ENABLED', True):
            _log.info('幽灵总开关 GHOST_ENABLED=False ⇒ 不建幽灵（用它定位问题）')
            return

        try:
            state = ghost_system_mod.GhostState(
                home_x=0.0, home_y=0.0, contact_seconds=0.0,
                # ★ 「Ralsei 是个特例」：**看的人就是 Ralsei 本人**（桌宠就是他）
                #   ⇒ 走"不靠决心也至少看得见暗档"那条通路。
                #   ⚠️ `ralsei_special=False` 那条路不是摆设：回归锁用它做**对照控制**
                #      （同输入、只翻这一个开关 ⇒ 输出必须不同），否则"特例"无法被测到。
                ralsei_special=ghost_system_mod.RALSEI_SPECIAL,
                # ★ B5：产品用哪只幽灵（定点距离式 / 跟飘停走式）由 `GHOST_MODE` 定。
                #   ⚠️ 这里**必须显式传**，不能靠模块默认 —— `ghost_system` 的默认是
                #      `MODE_FIXED`（为了不改动回归锁守着的定点通路），靠默认就等于
                #      "`GHOST_MODE` 这个常量是死的"（本项目最贵的坑）。
                mode=RalseiPet.GHOST_MODE)
            # ★ parent=None：与灵魂同一个决策 —— 幽灵站在**桌面**上，而宠物窗口只有
            #   ~42×82 屏幕像素，子控件会被裁剪，"定点站在桌面某处"根本无从表达。
            self.ghost = ghost_overlay_mod.GhostOverlay(
                None,
                sprites=ghost_overlay_mod.load_ghost_sprites(),
                state=state,
            )
            self.ghost_state = state
            self.ghost_contact = state.contact
            # ---- 接触时长：读回上次的累计（读不到就是 0，**不编造**）----
            self._ghost_path = self._ghost_state_path()
            self._ghost_load()
            # ★ 出生点：宠物中心 + `GHOST_SPAWN_OFFSET`，就在 96px 上
            #   （`alpha = 10/(96+1) ≈ 0.103`，刚好看得见的边缘）。
            #  ⚠️ 第67轮真机取证的一段弯路，记在这里免得后人再走一遍：
            #     外部用 Win32 `GetWindowRect` 量这个窗口时，若探针**不是 DPI-aware**，
            #     坐标会被**按缩放宽高比缩小**（本机 150% ⇒ ÷1.5）。曾因此把
            #     "窗口在 (2515,1393) 44×58"误读成"幽灵跑到了 (1677,927) 29×39"，
            #     进而误判"出生点差了 1000px ⇒ 幽灵永不显形"，白改了一版延迟定点。
            #     真相：**这笔账本来就算得对**（`幽灵帧` 诊断实测
            #     `距离=96.19 want=True vis=True`）。⇒ 量桌宠要先声明 DPI 感知。
            self._ghost_respawn()
            # ★ 开局**不** `show()`：`wants_show()` 由**距离**决定，出生点就在 96px 上
            #   （刚好看得见的边缘），第一帧 tick 之后自然会亮起来；
            #   在这里提前 show 只会在宠物还没定位时先闪一个空窗口。
            _log.info('幽灵就绪：%s', self.ghost_state.describe())
        except Exception:
            _log.exception('幽灵初始化失败（幽灵功能不可用，宠物照常运行）')
            self.ghost = None
            self.ghost_state = None
            self.ghost_contact = None

    # ---------------------------------------------------------------- 落盘
    def _ghost_state_path(self):
        """接触时长的落盘路径（`data_store` 唯一入口；取不到 ⇒ `None` = 退内存态）。

        ⚠️ 与 `_make_relationship()` 同一条纪律：**不在底层模块里 import data_store**
           （它会反向依赖 memory 层，构成初始化环 —— 本项目栽过 4 次），
           路径一律由**调用方注入**，这里只当那个调用方。
        """
        try:
            import data_store
            return data_store.app_file(RalseiPet.GHOST_FILE)
        except Exception as e:
            _log.debug('幽灵接触时长落盘路径不可用（退内存态）: %s', e)
            return None

    def _ghost_load(self):
        """把上次的接触时长读回来。读不到 / 文件损坏 ⇒ **保持现值**（不抛、不清零）。"""
        clock = getattr(self, 'ghost_contact', None)
        path = getattr(self, '_ghost_path', None)
        if clock is None or not path:
            return False
        try:
            import io
            import json
            import os
            if not os.path.isfile(path):
                return False
            with io.open(path, encoding='utf-8') as fh:
                d = json.load(fh)
            clock.load(d)
            _log.info('幽灵：接触时长已读回 %s', clock.describe())
            return True
        except Exception as e:
            _log.warning('幽灵接触时长读取失败（按 0 起算）: %s', e)
            return False

    def _ghost_save(self, force=False):
        """把接触时长写回盘。★ 由 `_ghost_tick()` 按 `GHOST_SAVE_EVERY` 节流调。

        **绝不因为"记不上时间"影响宠物运行** ⇒ 失败只记日志。
        """
        clock = getattr(self, 'ghost_contact', None)
        path = getattr(self, '_ghost_path', None)
        if clock is None or not path:
            return False
        now = time.time()
        last = getattr(self, '_ghost_last_save', 0.0)
        if not force and (now - last) < getattr(self, 'GHOST_SAVE_EVERY', 30.0):
            return False
        self._ghost_last_save = now
        try:
            return bool(clock.save_to(path))
        except Exception as e:
            _log.debug('幽灵接触时长落盘失败（已忽略）: %s', e)
            return False

    # ---------------------------------------------------------------- 出生点
    def _ghost_respawn(self):
        """把幽灵放到"宠物中心 + `GHOST_SPAWN_OFFSET`"；宠物位置不可用 ⇒ 屏幕中心。"""
        gh = getattr(self, 'ghost', None)
        st = getattr(self, 'ghost_state', None)
        if gh is None or st is None:
            return False
        try:
            cx = float(self.x()) + self.width() / 2.0
            cy = float(self.y()) + self.height() / 2.0
        except Exception:
            b = gh.screen_bounds() or (0.0, 0.0, 1920.0, 1080.0)
            cx = (b[0] + b[2]) / 2.0
            cy = (b[1] + b[3]) / 2.0
            _log.info('幽灵出生点退回屏幕中心（宠物窗口位置不可用）')
        try:
            dx, dy = RalseiPet.GHOST_SPAWN_OFFSET
            st.respawn(cx + dx, cy + dy)
            # ★ 钳制交给 `apply_state_pos()`：它按**虚拟屏并集**钳锚点（契约①），
            #   否则"出生点落在屏幕外 ⇒ 距离式永久为 0 ⇒ 用户以为功能坏了"。
            gh.apply_state_pos()
            _log.info('幽灵定点在 %s', st.describe())
            return True
        except Exception:
            _log.exception('幽灵出生点设置失败（忽略）')
            return False

    def ghost_respawn(self, x, y):
        """**外部**改定点位置（留给将来的"把幽灵搬到别处"/多只幽灵用）。

        ⚠️ 本轮**没有**任何热键 / 菜单调它 —— 它是"接口真的在位"的那部分
           （用户要求「留好拓展接口」），不是"写了就算接线"（本项目最贵的坑）。
        """
        st = getattr(self, 'ghost_state', None)
        if st is None:
            return False
        try:
            st.respawn(x, y)
            gh = getattr(self, 'ghost', None)
            if gh is not None:
                gh.apply_state_pos()
            return True
        except Exception:
            _log.exception('幽灵重新定点失败')
            return False

    # ---------------------------------------------------------------- 显示 / 藏起
    def ghost_visible(self):
        """幽灵窗口现在是不是**可见**（不是"该不该可见" —— 那个是 `wants_show`）。"""
        gh = getattr(self, 'ghost', None)
        try:
            return bool(gh is not None and gh.isVisible())
        except Exception:
            return False

    def show_ghost(self):
        """显示幽灵（外部入口）。**绝不置顶**（建楼契约建立在正常 z 序上）。"""
        gh = getattr(self, 'ghost', None)
        if gh is None:
            return False
        try:
            return bool(gh.show_ghost())
        except Exception:
            _log.exception('显示幽灵失败')
            return False

    def hide_ghost(self):
        gh = getattr(self, 'ghost', None)
        if gh is None:
            return False
        try:
            return bool(gh.hide_ghost())
        except Exception:
            _log.exception('藏起幽灵失败')
            return False

    # ---------------------------------------------------------------- 每帧推进
    def _ghost_contact_now(self):
        """当前**是否处于接触状态** —— 判据 = 「在场的人里有 Kris 等人」。

        ★ 数据源用 `self.npc_bodies`（`{npc_id: Body}`，**只在当前场景**）：
          它已经同时覆盖两种场景（房间 = 站位表居民、桌面 = 已跟随的人），
          而且它**已经过世界门控** —— 这里再自己算一遍"谁该在场"就会造出
          第二份真相（本项目最贵的坑）。
        ★ 拿不到 ⇒ `False`（**不接触**）。宁可少涨决心，也不凭空涨：
          "决心"是这条线唯一的输入，它按错的方向涨就是功能整条走歪。
        """
        try:
            bodies = getattr(self, 'npc_bodies', None)
            if not bodies:
                return False
            return bool(ghost_system_mod.contact_from_npcs(list(bodies.keys())))
        except Exception:
            return False

    def _ghost_moving_now(self):
        """★ B5：宠物这一帧**走没走** —— 跟飘幽灵（`obj_ghostbuds`）的唯一输入。

        ★ 为什么用 `getattr` 而不是 `self.is_moving`：这个属性**不在 `__init__`
          里预声明**（首次赋值散落在若干分支上，见 `randomize_movement_pattern`
          等）。极早期调用时直接取会 `AttributeError`，而它又在 `_ghost_tick`
          的 `try` 里 —— 一旦抛出，整帧幽灵推进都会被跳过、还只留一条 DEBUG。
          ⇒ 拿不到就按 `False`（**站住**）算：保守方向是"宁可让它显形"，
            因为"该亮的时候不亮"用户会以为功能坏了，"该淡的时候亮着"只是多看一眼。
        ★ 为什么不用"实际位移 > 阈值"来判：那会引入第二份真相 —— 项目里
          `is_moving` 已经是"宠物走没走"的既有答案（走 / 停 / 休息都由它表达），
          这里再自己算一次位移，两处早晚会不一致（本项目最贵的坑）。
        """
        try:
            return bool(getattr(self, 'is_moving', False))
        except Exception:
            return False

    def _ghost_tick(self, dt):
        """每帧推进幽灵（挂在 30ms 的 `update_movement` 上）。

        ★ 为什么挂在 `update_movement` 而**不自己开 QTimer**：与灵魂同一条理由 ——
          本项目已有一个 30ms 定时器（正好等于原作 `GMS2FPS = 30`，与
          `ghost_overlay.GHOST_TICK_MS = 33` 对齐）。再开一个只会多一条
          "两个节拍器互不同步"的隐患。
        ★ 调用点必须在 `update_movement` 的**所有早退分支之前**（睡眠 / 施法 /
          躲猫猫 / 拖拽保护 / 特殊动画都会 return）：幽灵是独立实体，
          宠物睡着 / 被拖走时它照样该按距离（定点）或按停走（跟飘）显淡。
        """
        gh = getattr(self, 'ghost', None)
        st = getattr(self, 'ghost_state', None)
        if gh is None or st is None:
            return False
        try:
            contact = self._ghost_contact_now()
            # ★ B5：「宠物走没走」= 跟飘模式（`obj_ghostbuds`）的**唯一输入**。
            #   ⚠️ 必须走 `getattr` 兜底：`is_moving` **不在 `__init__` 里预声明**
            #      （首次赋值出现在别处的分支上），直接 `self.is_moving` 在极早期
            #      调用时会 `AttributeError`。拿不到就按"站住"算（保守：宁可让它显形）。
            moving = self._ghost_moving_now()
            # 宠物**中心**坐标 —— 定点模式下距离式 alpha 是"中心到中心"、与锚点同一个点；
            # 跟飘模式下这就是"要贴到谁身上"。两处用的是**同一个点**（少一层心智负担）。
            try:
                px = float(self.x()) + self.width() / 2.0
                py = float(self.y()) + self.height() / 2.0
            except Exception:
                px = py = None
            gh.tick(dt, pet_x=px, pet_y=py, contact=contact, moving=moving)
            # ★ 窗口开 / 停由 `wants_show`（alpha 非零）决定：alpha 掉到 0 就该收掉，
            #   否则会在屏幕上留一个"看不见但吃焦点"的空窗口（幽灵不吃鼠标事件，
            #   所以危害小于灵魂，但白白多一个顶层窗口仍然是错的）。
            #   ⚠️ 两种模式下"alpha 掉到 0"的**原因不同**：定点 = 走远了，
            #   跟飘 = 一直在走。判据本身**不依赖原因**（这正是 `wants_show` 的价值）。
            want = bool(gh.wants_show())
            if want and not gh.isVisible():
                gh.show_ghost()
            elif not want and gh.isVisible():
                gh.hide_ghost()
            # 诊断（DEBUG 级，平时不输出）：把"这一帧凭什么显示/不显示"打出来。
            # ★ B5：带上 `模式=` 与 `走=` —— 跟飘那只是"站住显形 / 走动淡出"，
            #   光看 alpha 分不清"没显形"是因为走远了还是因为在走，有这两个字段才判得出。
            try:
                _log.debug('幽灵帧：模式=%s alpha=%.4f 距离=%.2f 走=%s want=%s vis=%s '
                           'geo=%s 锚=(%.1f,%.1f)',
                           st.mode, float(st.alpha),
                           st.distance_to(px, py) if px is not None else -1.0,
                           'Y' if moving else 'N', want, gh.isVisible(),
                           gh.geometry().getRect(), st.x, st.y)
            except Exception:
                pass
            self._ghost_save()
            return True
        except Exception as e:
            _log.debug('幽灵推进异常（本帧跳过）: %s', e)
            return False

    # ==================================================================
    #  NPC 人设 / 独立记忆 / 跟随决策（第55轮）
    # ==================================================================
    # 用户口径（第55轮原话，逐字要点）
    #   *「我会给你每个人的设定（deepseek生成的），**你给装上就好**」
    #   *「具体会不会主动跟随我觉得**可以给 AI 决策**」
    #   *「4B 貌似没办法支撑起来这些角色的灵魂，所以，给他们也升级成 7B 吧」
    #   *「★★ 每个人都需要分每个人的记忆，不要搞混了，整的和有葫芦娃那个
    #      千里眼顺风耳似的那就离谱了」
    #
    # ★★ 本轮交付的**边界**（先说清楚，免得把"接口就位"说成"已经能用了"）
    #   NPC 的**实例坐标**目前拿不到 —— `obj_herokris` / `obj_herosusie` 这类实例在
    #   `assets/scenes/*` 里**零命中**（第55轮实测，只有第49轮取证里的 id 常量）。
    #   所以"把 NPC 画进场景、让他在地图上走动"这一步**做不了**，要等重跑 UTMT 补采实例。
    #   本轮做的是**它下面那一层**，而且每一件事都有唯一出口：
    #     · 谁能说话、说什么   → `npc_system_prompt()` / `npc_speak()`
    #     · 他记得什么         → `npc_memory`（一角色一份，物理分开）
    #     · 他会不会跟         → `npc_follow_decide()`（**AI 决策**）
    #   上层的"把人画出来"接上之后，直接调这三个出口即可，不必再改这里。
    # ==================================================================

    #: NPC 系统总开关（与 `SOUL_ENABLED` / `SCENE_LAYER_ENABLED` 同形）。
    #: `False` ⇒ `init_npc_systems()` 建完空壳就返回，所有入口退化成"什么都没发生"。
    #: ⚠️ 保留它本身不是死代码：这是"NPC 说话出问题"时的一刀定位开关。
    NPC_ENABLED = True

    #: NPC **自由生活**（第73轮）总开关 —— 与 `NPC_ENABLED` **分成两个**：
    #: 前者管"NPC 系统在不在"，这个管"他们会不会**自己过日子**"。
    #: 为什么要分：用户可能想留着 NPC 说话/跟随，但不想让他们**未经发起就开口**
    #: （自主开口会占 CPU-only 单并发的模型；见 `_npc_life_gate`）。
    NPC_LIFE_ENABLED = True

    #: 自主闲聊的节拍（秒）。★ 比"用户对话"松得多 —— 自发闲聊是背景音，不该抢注意力。
    NPC_LIFE_MIN_GAP = 45.0

    #: 一轮（一个场景）里最多让 NPC 自己说起几句。
    NPC_LIFE_MAX_TURNS = 2

    #: ★ 第86轮：**主线 NPC** 自主开口的最小间隔（秒）—— 与 `NPC_LIFE_MIN_GAP` **分开**。
    #:   为什么另立一个：纯 NPC 说的是内置池（零成本，45s 一次很自然）；主线 NPC 每句都要
    #:   走 7B（纯 CPU，秒级~十几秒），且**只有一个模型实例** ⇒ 必须比纯 NPC 松得多，
    #:   否则一个场景里的两个主线 NPC 会互相刷屏、把用户对话的口粮挤光。
    #:   ⚠️ 这是**本项目取值**（原作用的是固定脚本对话，没有"自主开口"这回事）。
    NPC_MAIN_TALK_GAP = 180.0

    #: 一次场景切换里最多问**几个** NPC"跟不跟"。
    #: 为什么是 1：每问一次就是一次**真实推理**（7B 纯 CPU）⇒ 问的人越多，换场景越卡。
    #: 取 1 = "换一次场景问最近说过话的那一个"，观感上够用且不会成倍放大延迟。
    NPC_FOLLOW_ASK_PER_SWITCH = 1

    #: ⭐⭐ 第79轮：NPC **自主移动**（层2）—— 与 `NPC_LIFE_ENABLED` **再分一个**。
    #:   前者管「他们会不会自己开口」，这个管「他们会不会**自己挪窝**」（离开当前场景，
    #:   去朋友家 / 去喜欢的地方 / 去没去过的地方）。
    #:
    #:   ★★★ **默认 True（第79轮收尾按用户裁决打开）**。
    #:     用户原话（逐字）：「废除，**默认打开**」——即：旧口径（NPC 只是当前场景的装饰、
    #:     用户不动世界就冻住）**废除**，改为「他们有自己的位置、自己过日子」。
    #:
    #:   ⚠️ 打开后会发生的事（如实告知，免得"怎么突然变了"）：
    #:     · NPC 会**自己离开当前场景**（去朋友家/喜欢的地方/没去过的地方）；
    #:     · 他们的位置**独立于你的位置、独立于切场景**（30 秒一拍）；
    #:     · 你不动，他们照样在过日子（这正是用户口径要的）。
    #:
    #:   用户口径（逐字，第77轮）：
    #:     「**不会因为缺少一个人哪怕是我他们就不生活了**」
    #:     「去哪？找谁？干什么？生活规划这类的事也是由**各自的 AI 决定**」
    #:
    #:   ★ 关掉它（改成 False）⇒ `npc_roam.step()` 零副作用 ⇒ 行为回到第78轮（零回归开关）。
    #:   ★★★ 第80轮**按用户裁决改成默认 True**（用户原话逐字：「**废除，默认打开**」）。
    NPC_AUTONOMOUS_MOVE = True

    #: 自主移动的**推进节拍**（秒）—— 生活决策不需要每帧算。
    #: ★ 30s 一次：既不会「一帧换一次房」，也不会「半天不动」（驻留期本身是分钟级）。
    NPC_AUTONOMOUS_TICK = 30.0

    #: ★★★ 第113轮（§109.5「灵魂视角」）：**差事**（"派任意角色去别世界办事"）总开关。
    #: ★ 关掉它 ⇒ `_npc_errand_tick()` 立刻返回、`assign_errand()` 恒 `None`
    #:   ⇒ 行为与"没有层5"逐字相同。
    #: ★★ 注意：**产品默认开着也不改变任何行为** —— 因为差事只能由 `assign_errand()`
    #:   **显式派出**；没人派 ⇒ 看板恒空。所以它是"一键封口"，**不是**零回归开关
    #:   （零回归由"恒空看板"结构保证，见 `npc_errand` 抬头）。
    NPC_ERRAND_ENABLED = True

    #: ★★ 第229轮：**差事外包**开关（用户口径：「我希望做到能和你一样会外包（也就是你在
    #:   互联网上的大肥鱼那样的会主动找外包的，但，别太主动了，要么过于懒了就）」）。
    #: ★ 只认**实例上真有这个属性**的宿主（`getattr(self, 'NPC_ERRAND_OUTSOURCE', False)`）：
    #:   第150~158轮那些轻宿主（`SimpleNamespace` 桩）没有它 ⇒ 不外包 ⇒ 老锁零回归。
    #: ★ 节流三条（概率 / 冷却 / 同时上限）在 `npc_errand.ErrandBoard.outsource` 里，
    #:   这里只管"找谁"与"撤掉原被派者那条"。
    NPC_ERRAND_OUTSOURCE = True

    #: ★★★ 第151轮（§109.5 口径③）：**开机示范差事** —— 一条“留给他去做”的真差事。
    #:
    #: 值 = `(npc_id, dest_scene, what)` 或 `None`（默认）。
    #:   ✔ 能直接用的例子：`('ralsei', 'oneshot.barrens.Blue', '去看看')`
    #:     （`ralsei` 是纯暗世界居民 ⇒ 走 `free_dark_roam` 那条，
    #:      `oneshot` 归暗世界 ⇒ 门控放行）。
    #:     ★ 这个例子被 `check151` 真跑验过——文档里写的例子
    #:       不允许是“写着好看、跑不通”的。
    #:
    #: ★ 为什么默认 `None`（= 不派）：差事的零回归**靠“恒空看板”这个结构**保证。
    #:   一旦出厂就自动派人出门，96 个人里会有一个**每次开机都跑出去** ——
    #:   位置、日志、存档全变 ⇒ 所有“逐字比对”的真机套件都得跟着改。
    #:   所以做成**一处可开的口子**：填上这一行，开机就能看到“他们真能做出来”。
    #:
    #: ★★ 为什么必须走 `assign_errand()`（而不是直接 `board.assign()`）：
    #:   示范差事**不是特权** —— 用户口径「被派不可进入原本不可进入的世界」。
    #:   派不出去就如实留一条“去不了”的记忆，**不硬塞**。
    #:
    #: ★★ 为什么只在**看板为空**时派：它是**种子**，不是“每次开机重派一遍”。
    #:   看板里有活（上次没办完那条被读回来了）⇒ 先让人把上一件办完。
    NPC_ERRAND_DEMO = None

    #: ★★★ 第81轮（层4 存档）：生活档案的**落盘节流**（秒）。
    #: ★ 120s：驻留期本身是分钟级（`MIN_DWELL_SECONDS` 也是分钟级），120s 足够
    #:   把"世界变了"及时写下去；同时避免每拍都写盘（E 盘 exFAT，无谓写会磨损）。
    #: ★ 只在 `_npc_roam_tick` **真发生变化**（有人挪窝 / 驻留到期）时才考虑写盘。
    #: ★ 退出时另有一次 `force=True` 的兜底落盘（见 `_npc_plan_save(force=True)`）。
    NPC_PLAN_SAVE_EVERY = 120.0

    def init_npc_systems(self):
        """建 NPC 服务层：注册表 + 人设 + 一角色一份记忆 + 跟随板 + 别名表。

        失败语义与道具 / 搜索 / 关系同规：**任何一步失败都只降级、不抛出**
        （非关键路径不许让桌宠起不来）。降级后果写进日志，且所有字段先预声明成
        空值 —— 中途失败宿主也不缺属性（本项目踩过"状态只在成功路径上创建"的坑）。
        """
        # 先预声明 —— 中途任何一步失败也不能让别处的 getattr 炸
        self.npc_registry = None
        self.npc_personas = {}
        self.npc_memory = None
        self.npc_followers = None
        # ★★★ 第113轮（§109.5「灵魂视角」）：**差事看板** —— 谁被派去别处办事。
        #   默认 `None`（建失败 ⇒ `assign_errand` 恒返回 None，只降级不抛出）。
        #   ★ 没被派过 ⇒ 看板恒空 ⇒ **零行为变化**（无需开关即零回归）。
        self.npc_errand = None
        # ★★★ 第156轮：**欠账** —— 被改派挤掉、还没办完的那几件事。
        #   为什么不能只靠记忆里那句"又被派去…"：`history_block` 只取**最后 12 条**
        #   记忆（`npc_persona.history_block(max_lines=12)`）⇒ 跟这个 NPC 聊六轮，
        #   改派痕迹就**整段**出窗（本轮探针实测：2 条痕迹 + 12 句闲聊 ⇒ 一件不剩）。
        #   而"我现在欠着什么"是**当前状态**，不是历史 —— 状态该跟"现在几点"放一层。
        #   结构：`npc_id -> [(ts, dest, what), ...]`（只存内存、不落盘；
        #   重启后由记忆里那几句"又被派去"兜底）。
        self._errand_given_up = {}
        self._npc_aliases = {}
        self._npc_invited = []          # 说上过话的 NPC（换场景时才有资格被问"跟不跟"）
        self._npc_follow_pending = []   # 纯 NPC 的"想跟但等你点头"
        self._npc_talking = None        # 最近一次在跟谁说话
        #: ★ 第230轮（I9）：转向**保持**倒计时（npc_id → 剩余秒数）。
        #:   `_npc_face_actor` 成功时写 `NPC_FACE_HOLD`；`npc_placement_tick`
        #:   递减，到期把 `Body.facing` 回落 `home_facing`。
        self._npc_face_hold = {}
        # ★★★ 第112轮：Niko 的家问答护栏的**计数器**（用户口径「继续追问」）。
        #   第 1 次问 ⇒ 人设线（按原作正常回答）；第 2 次及以后 ⇒ 「内容以屏蔽」。
        #   只在"这一轮确实在问 Niko 的家"时推进（见 `_niko_home_guard`）。
        self._niko_home_asked_n = 0
        self._npc_last_decision = None  # 最近一次跟随决策 (npc_id, choice, source)
        # ---- 第56轮：站位 / 游荡 / 编队（与说话、跟随**正交**的三件事）----
        #: `npc_placement.PlacementBook`（34 条站位 + 1 条编队 + 9 条结对 + 桌面白名单）。
        self.npc_placement = None
        #: `{npc_id: npc_placement.Body}` —— **只在"当前场景"里**，切场景就重建。
        self.npc_bodies = {}
        #: `npc_placement.PartyRig`（主角团三人，leader=kris，lag=[0,12,24]）。
        self.npc_rig = None
        #: 编队采样主角轨迹用的环形缓冲（`Trail`，25 帧）。
        self.npc_trail = None
        #: 已按哪个场景播下过身体（避免每帧重复重建）。
        self._npc_bodies_scene = None
        #: 上一帧各 body 的位置快照，用于"是否真的动了"（给将来渲染层省重绘）。
        self._npc_bodies_moved = []
        #: ★ 第88轮：发起交互者的**最近一次朝向**（原作 `global.facing` 的持久语义）。
        #:   由 `keyPressEvent` 在方向键按下时更新；`_npc_interact_facing` 读它。
        #:   灵魂本身没有持久朝向（`SoulState` 只有按键集合，松开即清）⇒ 存在宿主侧。
        self._interact_facing = npc_interact_mod.FACE_DOWN
        # ---- 第73轮：自由生活（场景反应 / 熟络度 / 传话 / 自主节拍）----
        #: `npc_life.Bonds` —— NPC 两两之间的熟络度（per-pair、对称、渐增）。
        #: 用 `seed_lookup` 从**注册表 + 同名组**推初值（同 AU 0.55 / 同作品 0.30 / 陌生 0）。
        self.npc_bonds = None
        #: 跨世界契约（`assets/npc/_crossworld.json`）；读不到 ⇒ `{}`（降级，不抛）。
        self.npc_crossworld = {}
        #: 「他想去找谁」登记表缓存（`assets/npc/_seek.json`，第113轮p）。
        #: `None` = 还没读过（懒加载）；空表 = 读过但没有素材 —— **两者语义不同**。
        self._npc_seek_cache = None
        #: 「同一角色的不同 AU 版本」配对集合（`set[frozenset]`，只含 `au_family_members`）。
        self._npc_au_pairs = set()
        # ---- 第79轮：自主移动（层1 意图 + 层2 驻留）----
        #: `npc_roam.RoamState` —— **驻留覆盖表**（只存"偏离了静态归属"的人）。
        #: ★ 关掉开关时恒为空表 ⇒ `_npc_scene_roster` 全走 `_placement.json`
        #:   ⇒ 行为与第78轮**逐字相同**（零回归的结构保证）。
        self.npc_roam = None
        #: 上一次自主移动推进的时刻（秒）—— 节拍用 `NPC_AUTONOMOUS_TICK`，不必每帧算。
        self._npc_roam_last_tick = 0.0
        # ---- ★★★ 第81轮：层4 存档（生活档案落盘）----
        #: `npc_plan_store.Book` —— **驻留表 + 每人的规划**（层1/2/3 的状态收进一本书）。
        #: ★ 先预声明成**空书**（而不是 `None`）：`plan_of()` 会"没有就建一个"，
        #:   所以即便下面落盘路径取不到、即便 `npc_roam` 建失败，本字段仍可用
        #:   ⇒ 调用方（`_npc_roam_decide` / `_npc_roam_sleep`）不必到处写 `if None`。
        #:   ★★ 这是"状态只在成功路径上创建"那个坑的**正面写法**（见本函数抬头）。
        self.npc_plan_book = npc_plan_store_mod.Book()
        #: 生活档案的绝对落盘路径（`data_store` 算出来的；取不到 ⇒ `None` = 退内存态）。
        self._npc_plan_path = None
        #: 上次落盘时刻（秒）—— 落盘按 `NPC_PLAN_SAVE_EVERY` 节流，不是每拍都写盘。
        self._npc_plan_last_save = 0.0
        #: `npc_life.LifeLoop` —— 自主开口的节拍（不并发 / 不自我对话 / 失败必解锁 / 反活锁）。
        self.npc_life = None
        #: `{npc_id: set[int]}` —— 该 NPC 的内置对话池已经说过哪几句（纯 NPC 用）。
        self._npc_line_used = {}
        #: 上一次"自由生活"节拍累计到的时间（`LifeLoop` 之外再兜一层限流）。
        self._npc_life_last = 0.0
        #: 自主开口是否因模型忙/用户在说话而被跳过（诊断用，一次性日志去重）。
        self._npc_life_skipped = 0
        #: ★ 第86轮：上一次**主线 NPC** 自主开口的时间（与纯 NPC 分开限流，见 `NPC_MAIN_TALK_GAP`）。
        self._npc_main_last = 0.0

        if not RalseiPet.NPC_ENABLED:
            _log.info('NPC 系统已关闭（NPC_ENABLED=False）⇒ NPC 不说话、不跟随')
            return

        root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
        try:
            self.npc_registry = npc_system_mod.load_registry(root)
        except Exception:
            _log.exception('NPC 注册表加载失败（NPC 相关功能整体降级为不可用）')
            return
        try:
            self.npc_personas = npc_persona_mod.load_personas(root) or {}
        except Exception:
            _log.exception('NPC 人设装载失败（NPC 一律不开口；注册表与跟随规则仍在）')
            self.npc_personas = {}

        # ---- 记忆落盘目录：交给 `data_store`（唯一存储入口）算，取不到就退内存态 ----
        # ⚠️ 这里**不把 data_store 提到模块顶部**：它会反向依赖 memory 层，
        #    顶部 import 会做出一条初始化环（本项目栽过 4 次，见第12轮回归锁）。
        # ⚠️ `data_root()` 返回的是 **`(路径, 'vault'|'staging')` 元组**，不是字符串 ——
        #    直接拿去拼路径会得到一个叫 "(E:\\..., 'vault')" 的怪目录。
        mem_dir = None
        try:
            import data_store
            _dr = data_store.data_root(create=True)
            _path = _dr[0] if isinstance(_dr, tuple) else _dr
            mem_dir = npc_persona_mod.memory_root(_path)
        except Exception as e:
            _log.warning('NPC 记忆落盘目录取不到 ⇒ 退内存态（不写盘）: %s', e)
        try:
            self.npc_memory = npc_persona_mod.MiniMemory(root=mem_dir)
        except Exception:
            _log.exception('NPC 独立记忆建立失败（NPC 一律不开口）')
            self.npc_memory = None
        if self.npc_memory is not None and mem_dir:
            for _nid in self.npc_registry.ids():
                try:
                    _n = self.npc_memory.load(_nid)   # 一角色一文件；读不到就是空
                    if _n:
                        _log.debug('NPC %s 读回记忆 %d 条', _nid, _n)
                except Exception as e:
                    _log.debug('NPC %s 记忆读回异常（已忽略）: %s', _nid, e)

        try:
            self.npc_followers = npc_system_mod.FollowerBoard(self.npc_registry)
        except Exception:
            _log.exception('跟随板建立失败（跟随决策降级为不可用）')
            self.npc_followers = None

        # ---- 第56轮：站位表（原作站位 + 游荡 + 编队 + 结对 + 桌面白名单）----
        # 读不到 ⇒ 空簿（`EMPTY_BOOK` 形状恒定）⇒ `npc_bodies` 恒空 ⇒ 本功能整体静默降级，
        # 别的入口（说话 / 跟随 / 道具）**一点不受影响**。
        try:
            self.npc_placement = npc_placement_mod.load_placement(root)
        except Exception:
            _log.exception('NPC 站位表加载失败（站位与游荡降级为不可用）')
            self.npc_placement = None
        # ★ 数据镜像自查：`_placement.json` 的 `desktop.allowed` 必须与
        #   `npc_system.DESKTOP_ALLOWED_IDS` 逐字一致。不一致 = 有人只改了一处，
        #   结果是"能站在桌面"和"能跟你上桌面"给出两个答案 —— 这种矛盾必须吵出来，
        #   不能静默取其中一个（第45轮"多解闸"教训）。
        if self.npc_placement is not None:
            _mirror = tuple(self.npc_placement.desktop_allowed_ids)
            if _mirror and _mirror != tuple(npc_system_mod.DESKTOP_ALLOWED_IDS):
                _log.warning('桌面白名单两处不一致：_placement.json=%s / 代码=%s'
                             '（以代码为准）', _mirror,
                             tuple(npc_system_mod.DESKTOP_ALLOWED_IDS))
        # 建编队（不依赖当前场景；anchor 是**当前主控角色**，见 `_npc_anchor_id()`）。
        try:
            if self.npc_placement is not None:
                self.npc_trail = npc_placement_mod.Trail()
                self.npc_rig = self.npc_placement.rig('party')
        except Exception as e:
            _log.warning('NPC 编队建立失败（主角团不结伴走）: %s', e)
            self.npc_rig = None

        # ---- 第73轮：自由生活（读跨世界契约 → 熟络度初值 → 自主节拍）----
        # 全链降级：契约读不到 ⇒ `au_pairs` 空、`Bonds` 仍可用（初值一律"陌生"）。
        # ★ `Bonds` / `LifeLoop` 的构造**不读文件**（零依赖纯策略），所以这里不会失败；
        #   真正可能失败的是契约读取，失败也只是"少了 AU 加速"，不是"整块没了"。
        try:
            self.npc_crossworld = npc_system_mod.load_crossworld(root) or {}
            self._npc_au_pairs = npc_system_mod.au_twin_pairs(self.npc_crossworld)
            self.npc_bonds = npc_life_mod.Bonds(seed_lookup=self._npc_seed_lookup)
        except Exception:
            _log.exception('自由生活：契约/熟络度建立失败（退化为"一律陌生"）')
            self.npc_crossworld = {}
            self._npc_au_pairs = set()
            self.npc_bonds = None
        try:
            # ★ `gate` = 让路闸：用户正在说话 / 模型在忙 / 总开关关 ⇒ 不自主开口。
            #   `LifeLoop` 把它当成纯函数问，**不推进轮转**（不是 NPC 的错）。
            self.npc_life = npc_life_mod.LifeLoop(
                min_gap=RalseiPet.NPC_LIFE_MIN_GAP,
                max_turns=RalseiPet.NPC_LIFE_MAX_TURNS,
                gate=self._npc_life_gate)
        except Exception:
            _log.exception('自由生活：节拍器建立失败（NPC 不自主开口）')
            self.npc_life = None
        self._npc_line_used = {}

        # ---- ★★★ 第79轮：自主移动 · 层2 驻留表 ----
        # ★ 关掉开关时 `RoamState(enabled=False)` 恒为空表，`step()` 零副作用
        #   ⇒ 后续 `_npc_scene_roster` 读它只会拿到 `None` ⇒ 全走站位表
        #   ⇒ 行为与第78轮**逐字相同**（零回归，见 `check79` B 段）。
        try:
            self.npc_roam = npc_roam_mod.RoamState(
                enabled=bool(RalseiPet.NPC_AUTONOMOUS_MOVE))
            if self.npc_roam.enabled:
                _log.info('NPC 自主移动：**开**（驻留层已启用；他们会有自己的位置）')
            else:
                _log.info('NPC 自主移动：关（默认；NPC 仍只在站位表里"原地生活"）')
        except Exception:
            _log.exception('自主移动：驻留表建立失败（退化为"全体回站位表"）')
            self.npc_roam = None

        # ---- ★★★ 第113轮（§109.5「灵魂视角」）：层5 **差事看板** ----
        # ★ 与 `npc_roam` **同开关**：自主移动关了 ⇒ 差事也不推进。两者都要改
        #   "他在哪"，只开一个会得到"人被派出去、但世界冻结"的半吊子态。
        # ★ 没被 `assign_errand()` 派过 ⇒ 看板恒空 ⇒ **零行为变化**
        #   （所以零回归**不需要**额外开关；`NPC_ERRAND_ENABLED` 只是"一键封口"）。
        try:
            self.npc_errand = npc_errand_mod.ErrandBoard(
                enabled=bool(RalseiPet.NPC_AUTONOMOUS_MOVE))
            _log.info('NPC 差事看板：%s（可派任意角色去别世界办事；没派过就恒空）',
                      '开' if self.npc_errand.enabled else '关')
        except Exception:
            _log.exception('差事看板建立失败（"派角色办事"不可用，其余照常）')
            self.npc_errand = None

        # ★★ 第114轮：把**上次没办完**的差事读回来（`npc_errands.json`）。
        #   ⚠️ 必须排在"建空看板"**之后**（替换它）—— 反过来会被空板覆盖（静默丢档），
        #      这与上一段 `npc_roam` 的灌档顺序是同一条教训。
        #   ★ **只在建板成功时**才读：建板失败已明确降级为"派角色办事不可用"，
        #     此时把档读回来会让那个降级失效（读回来的板是 enabled 的）。
        if self.npc_errand is not None:
            _er = self._npc_errand_load()
            if _er is not None:
                # ★ 开关一律**继承当前**，不复活档里那个（上次可能是开着的，这次可能关了）。
                _er.enabled = (bool(RalseiPet.NPC_ERRAND_ENABLED)
                               and bool(RalseiPet.NPC_AUTONOMOUS_MOVE))
                self.npc_errand = _er
                _log.info('NPC 差事：读回 %d 条在办 / %d 条已办',
                          len(_er), len(_er.done))

        # ---- ★★★ 第81轮：层4 存档 —— 把层1/2/3 的状态读回内存 ----
        # ★ 顺序很重要：**先有 `self.npc_roam`（上一段建的）**，再把书里那份驻留表
        #   灌回去 —— 反过来会让"读回来的驻留表"被随后新建的空表覆盖（静默丢档）。
        # ★ 全部失败都只降级：文件不存在 / 读坏了 ⇒ 空书（`load()` 绝不抛）；
        #   路径取不到（`data_store` 不可用）⇒ 退内存态（本拍照常过日子，只是不落盘）。
        self._npc_plan_path = self._npc_plan_file()
        try:
            self.npc_plan_book = npc_plan_store_mod.load(self._npc_plan_path)
        except Exception as e:
            _log.debug('生活档案读取异常（退空书）: %s', e)
            self.npc_plan_book = npc_plan_store_mod.Book()
        # ★★ 驻留表灌回：书里那份才是"重启前的世界"。**只在两边都在时必须做**；
        #   `RoamState.from_dict` 的 `enabled` 由 `Book` 保留 ⇒ 不会把"开关关了"
        #   的人偷偷打开（书里那份的 `enabled` 忠实于写盘时）。
        _roam_from_book = getattr(self.npc_plan_book, 'roam', None)
        if _roam_from_book is not None:
            # ★ 第245轮（全量审查 · 中）：开关一律**继承当前**（与下面差事看板同一口径）——
            #   原来照搬书里的 `enabled` ⇒ 上次开着时存下的 `stays` 在本次把
            #   `NPC_AUTONOMOUS_MOVE` 关掉后照样生效（"关了还自己挪窝"）。
            #   关掉 ⇒ 驻留表清空（= 全体回站位表，与新建空表逐字相同）。
            _roam_from_book.enabled = bool(RalseiPet.NPC_AUTONOMOUS_MOVE)
            if not _roam_from_book.enabled:
                _roam_from_book.clear()
            self.npc_roam = _roam_from_book
        elif self.npc_roam is not None:
            # 书里没有驻留表（首次运行 / 版本不符）⇒ 把**新建的**空表放进书，
            # 这样本拍结束时落盘会把它一起写下去（口径一致：书里永远有当前 roam）。
            self.npc_plan_book.roam = self.npc_roam
        _n_plans = len(getattr(self.npc_plan_book, 'plans', {}) or {})
        # ★ 驻留人数走 `len(RoamState)`（`__len__` = 覆盖表条数）—— **不另查一次**；
        #   `RoamState` 是唯一真源（它的 `snapshot()` 也要遍历 `_by_id`，这里只要个数）。
        _n_res = len(self.npc_roam) if self.npc_roam is not None else 0
        _log.info('NPC 生活档案：%s（规划 %d 人 / 驻留 %d 人）',
                  self._npc_plan_path or '内存态-不落盘', _n_plans, _n_res)

        # ---- 别名表：id / 英文名 / 中文名 三个都收（点名两层都认）----
        try:
            self._npc_aliases = npc_persona_mod.address_aliases(
                [(n.id, n.name, n.name_cn) for n in self.npc_registry.all()])
        except Exception as e:
            _log.warning('NPC 别名表建立失败（@点名不可用）: %s', e)
            self._npc_aliases = {}

        # ---- 场景切换钩子：按新场景清掉"进不来"的跟随者 ----
        try:
            hooks = getattr(self, '_scene_switch_hooks', None)
            if isinstance(hooks, list):
                hooks.append(self._on_scene_switched_npc)
            else:
                _log.warning('场景切换钩子列表不存在 ⇒ NPC 跟随不随场景变化')
        except Exception as e:
            _log.warning('NPC 场景钩子挂载失败: %s', e)

        _log.info('NPC 系统就绪：登记 %d 个（主线 %d / 纯 NPC %d）；人设 %d 份；'
                  '点名别名 %d 条；记忆落盘=%s',
                  len(self.npc_registry), len(self.npc_registry.main_npcs()),
                  len(self.npc_registry.plain_npcs()), len(self.npc_personas),
                  len(self._npc_aliases), mem_dir or '内存态')
        if self.npc_placement is not None:
            _log.info('NPC 站位：%s', self.npc_placement.describe())
        # ★ 开局就播一次身体 —— 启动场景是 `desktop`（`SceneController.load()` 定的），
        #   而 `_scene_switch_hooks` 只在**发生切换**时触发 ⇒ 不主动播一次就永远没人站位。
        try:
            self._npc_seed_bodies(self._npc_scene_id())
        except Exception as e:
            _log.warning('NPC 站位初始化失败（开局无站位）: %s', e)

        # ---- ★★★ 第151轮（§109.5 口径③）：**开机示范差事**（默认不派） ----
        # ★ 三条纪律见 `NPC_ERRAND_DEMO` 的注释与 `_npc_errand_demo()` 的实现说明。
        # ★ 放在**最后**：它要用到 `npc_registry` / `npc_memory` / `npc_errand` 三样，
        #   而这三样都在本函数前半段建好 ⇒ 挑到前面会拿到 None（静默不派）。
        self._npc_errand_demo()

    # ---------------------------------------------------------------- 点名
    def _npc_scene_id(self):
        """当前场景 id（取不到 ⇒ `None`，不编一个）。"""
        sid = getattr(self.__dict__.get('_scene_state'), 'scene_id', None)
        return sid if isinstance(sid, str) and sid else None

    def npc_address(self, text):
        """`'@苏西 你好'` → `('susie', '你好')`；不是点名 / 认不出 → `None`。

        纯转发（解析逻辑全在 `npc_persona.parse_address`，这边只补异常兜底）——
        规则只留一份真源，判据才好写。
        """
        if not isinstance(text, str):
            return None
        try:
            return npc_persona_mod.parse_address(text, self._npc_aliases)
        except Exception as e:
            _log.debug('点名解析异常（已忽略）: %s', e)
            return None

    def npc_label(self, npc_id):
        """对话里显示的名字（优先中文名）。没登记 ⇒ 原样回传 id。"""
        npc = self.npc_registry.get(npc_id) if self.npc_registry else None
        if npc is None:
            return '' if npc_id is None else str(npc_id)
        return npc_persona_mod.speaker_label(npc.name, npc.name_cn) or npc.name

    def npc_persona_of(self, npc_id):
        """该 NPC 的人设全文；没有 ⇒ `None`（**不返回空串**，空串会被当成"有但空"）。"""
        t = (self.npc_personas or {}).get(npc_id)
        return t if isinstance(t, str) and t.strip() else None

    # ---------------------------------------------------------------- 系统提示词
    def _build_npc_context(self, npc_id=None):
        """NPC 的「此刻」块 —— ★ **只放共有的世界状态**（时段 / 天气 / 在哪）。

        为什么不复用 `_build_ai_context()`（Ralsei 那一份）：
          那一份里有"你累得快撑不住了""你站在一个打开的窗口上""你有很久没跟对方
          说话了"—— 这些描述的是**桌宠本体**。混进 NPC 的提示词，下一句就会听到
          苏西说"我站在一个打开的窗口上"。
          用户最怕的"葫芦娃千里眼顺风耳"，串的正是这种**别人的私人体感**，
          所以这里宁可少给，也不给不属于他的状态。
        """
        parts = []
        try:
            _h = time.localtime().tm_hour
            if 5 <= _h < 8:
                _tod = '清晨'
            elif 8 <= _h < 11:
                _tod = '上午'
            elif 11 <= _h < 13:
                _tod = '中午'
            elif 13 <= _h < 17:
                _tod = '下午'
            elif 17 <= _h < 19:
                _tod = '傍晚'
            elif 19 <= _h < 23:
                _tod = '晚上'
            else:
                _tod = '深夜'
            parts.append('现在是%s' % _tod)
        except Exception as e:
            _log.debug('NPC 上下文：时段分片失败（已忽略）: %s', e)
        try:
            _w = self.weather_system.get_current_weather()
            if _w:
                parts.append('天气%s' % _w)
        except Exception as e:
            _log.debug('NPC 上下文：天气分片失败（已忽略）: %s', e)
        # ★ 第156轮：欠账（被改派挤掉、还没办完的那几件）也挂在这里。
        #   放这一层而不是只写记忆：记忆只有**最后 12 条**进 prompt，欠账会出窗。
        #   ★ 空串 ⇒ 什么都不加（没被派过差事的人 prompt 逐字不变）。
        _backlog = _errand_backlog_brief(self, npc_id)
        if not parts and not _backlog:
            return ''
        _txt = (('【此刻】' + '，'.join(parts)
                 + '。（这是当下的环境，可以自然地带一点出来，但别逐条念。）')
                if parts else '')
        if _backlog:
            _txt = (_txt + '\n' + _backlog) if _txt else _backlog
        return _txt

    def npc_system_prompt(self, npc_id, heard=None):
        """某个 NPC 的 system prompt —— **唯一出口**。

        `heard` = **对方刚说的那句话**（第113轮k）。用来认「他要去干什么」
        （「咱吃饭去吧」 ⇒ 吃饭），好让这个 NPC 能接一句「那要不去 XXX」。
        ★ 默认 `None` ⇒ 行为与第113轮j **逐字相同**（不产活动块）。

        装不了（没登记 / 没装人设）⇒ 返回 `''`，调用方据此**拒绝这次对话**。
        为什么是"拒绝"而不是"退回 Ralsei 的人设"：那正是用户最怕的那种串味
        （拿别人的身份说话，还看不出来）。宁可这一句没有回应。
        """
        npc = self.npc_registry.get(npc_id) if self.npc_registry else None
        if npc is None:
            return ''
        persona = self.npc_persona_of(npc_id)
        if not persona:
            return ''
        entries = []
        try:
            if self.npc_memory is not None:
                entries = self.npc_memory.history(npc_id)   # ★ 只取他自己的
        except Exception as e:
            _log.debug('NPC %s 记忆读取异常（按无记忆处理）: %s', npc_id, e)
        return npc_persona_mod.build_system_prompt(
            npc.name, persona, entries, npc_id, self._build_npc_context(npc_id),
            life=self._npc_life_blocks(npc_id, heard=heard),
            # ★ 第113轮：训练纠正块（判红的那句）、对他人的关系卡、关系演化卡。
            #   三者都走各自的"读不到就返回空串"出口 ⇒ 没训练过的角色 prompt 逐字不变。
            patch=npc_persona_mod.training_patch(npc_id),
            relation=npc_persona_mod.relation_patch(npc_id),
            evolution=npc_persona_mod.evolution_patch(npc_id))

    def _npc_model(self, npc_id):
        """这个 NPC 该用哪个 Ollama 句柄 —— `None` = **跟随 App 配置**。

        ★ 为什么要有这个函数（而不是让调用方直接读 `npc.model`）：
          注册表里的 `model` 字段曾经**只登记、没人读** —— 于是"主线 NPC 用 4B"
          这句话在代码里根本不成立（实际跑的是 `config.json` 的 `api.model`）。
          把"读它"收成一个出口，以后换名字/加回落只需改这一处。
        ★ 为什么现在注册表里全是 `None`：`config.json` 里那个模型就是
          `ralsei:v4` = `qwen2.5:7b-instruct-q4_K_M` ⇒ **NPC 拿到的本来就是 7B**。
          再建一个 `ralsei-npc:7b` 只会让 Ollama 在 Ralsei 与 NPC 之间**各常驻一份
          4.7GB 权重**（同名不同句柄不会共享实例），纯亏 —— 用户那句
          「如果这非常吃性能那就慎重」正是这个意思。
          真需要单独给 NPC 换模型：把它填成 Ollama 里**真实存在**的句柄即可，
          接线已就绪（`api_client._chat_payload` 收 `model=` 覆盖）。
        """
        try:
            npc = self.npc_registry.get(npc_id) if self.npc_registry else None
            val = getattr(npc, 'model', None) if npc is not None else None
        except Exception as e:
            _log.debug('NPC %s 模型句柄解析异常（按不覆盖处理）: %s', npc_id, e)
            return None
        return val if isinstance(val, str) and val.strip() else None

    # ---------------------------------------------------------------- 说话
    def npc_speak(self, npc_id, text, on_reply, on_delta=None):
        """★ NPC 说话的唯一出口 —— 「@某人 内容」最终走到这里。

        返回 `True` = 请求已发出；`False` = **明确拒绝**（并已回调 `on_reply(None)`）。
        拒绝的四种情形：NPC 系统没建起来 / id 没登记 / 这个人还没装人设
        （用户没给设定的人**不许**开口 —— 更不许借别人的设定开口）/ 模型不可用。

        ★ 顺序讲究：**"对方说的这句"先记进他的记忆，再去拦"模型不可用"**。
          理由是本项目那条"宁可多留一句，也不静默丢信息"—— 模型可能只是临时没起来，
          而"你对他说过这句话"是个事实，不该因为回复拿不到就一起丢掉
          （下一轮模型起来时，他是能看见你说过的这句的）。
        """
        if self.npc_registry is None or self.npc_memory is None:
            on_reply(None)
            return False
        npc = self.npc_registry.get(npc_id)
        if npc is None:
            _log.info('点名了未登记的 NPC %r ⇒ 不当成任何一个角色回话', npc_id)
            on_reply(None)
            return False
        if not self.npc_persona_of(npc_id):
            _log.info('NPC %s 还没装设定 ⇒ 不开口（不许借别人的人设）', npc_id)
            on_reply(None)
            return False
        # 对方说的这句进**他自己**的记忆（不是 Ralsei 的，也不是别的 NPC 的）
        try:
            self.npc_memory.remember(npc_id, text, who='player',
                                     scene=self._npc_scene_id())
        except Exception as e:
            _log.debug('NPC %s 记忆写入异常（已忽略）: %s', npc_id, e)
        # ---- 第73轮：他**转告**同场的另一位（★ 显式、带署名，不共享容器）----
        # ★ 语义：B 记下的是"**A 说过这句话**"（`who=A`），不是"我知道了这件事"。
        #   这正是用户那句「怪物之间**没有身份标识**，所以**那需要自己判断**」的落地：
        #   信息**带着来源走**，但不带"他是哪个世界的"。
        # ★ 只在**真的有人在场**时才传（`_npc_life_ids` 的判据只有一处 = `npc_bodies`）。
        try:
            _others = [n for n in self._npc_life_ids() if n != npc_id]
            if _others:
                npc_life_mod.transmit(self.npc_memory, npc_id, _others[0])
                if self.npc_bonds is not None:
                    self.npc_bonds.meet(npc_id, _others[0])
        except Exception as e:
            _log.debug('NPC 传话异常（已忽略）: %s', e)
        # ★ 第243轮（全量审查 · 高）：「正在跟谁说话」只在**用户真的对他说了话**
        #   （text 非空 = `@某人 内容`）时才记。原来连自主开口（`_npc_life_speak_main`）
        #   和 Z 交互搭话（text=''）都写它 ⇒ 第一次 NPC 开口后 `_npc_talking` 永远挂着
        #   （全仓没有清零点）：`_npc_life_gate` 恒 False ⇒ NPC 自主开口整场停摆；
        #   差事解析还会把用户当成仍在跟那个 NPC 说话（派活 / 回执串味）。
        if text:
            self._npc_talking = npc_id
        if npc_id not in self._npc_invited:
            self._npc_invited.append(npc_id)
        # 模型不可用 ⇒ **明确拒绝**（返回 False），而不是"发了一个不会回来的请求"。
        # 为什么非要在这一步拦：`chat_with_ai` 在 API 关闭时也会回调 None，
        # 那样调用方拿到的 `True` 会让人以为"请求已经发出去了"（本项目最烦的假信号）。
        if not self._npc_ai_available():
            _log.info('本地模型不可用 ⇒ NPC %s 这一句不说话（但你说的这句已经记下了）', npc_id)
            on_reply(None)
            return False
        try:
            self.chat_with_ai(text, self._niko_home_guard(text, on_reply),
                              on_delta, speaker=npc_id,
                              model=self._npc_model(npc_id))
        except Exception:
            _log.exception('NPC %s 对话发起异常', npc_id)
            on_reply(None)
            return False
        return True

    # ---------------------------------------------------------------- Niko 的家问答护栏（第112轮）
    def _niko_home_guard(self, user_text, on_reply):
        """★★★ 第112轮：**Niko 的家问答护栏 —— 两条线都接**（用户逐字）。

        用户口径：
          「如果用户问**其他人** niko 家长啥样那就让他们**先正常回答** niko
            在原作里描述的那样，**如果继续追问**那就回答「**内容以屏蔽**」」
        ⇒ 两条线：
          ① **人设线**（第 1 次问）⇒ 放行，让模型按原作正常回答（**不改一个字**）；
          ② **护栏线**（第 2 次及以后问同一件事）⇒ 直接回 `niko_home.BLOCKED_REPLY`。

        ★★★ 为什么包 `on_reply` 而不是拦在"发请求"之前：
          人设线的整段回答必须**由模型给出**（用户要"正常回答"）——
          我们不能预先知道模型会不会提 Niko 家。所以：请求照发，
          只在**回调返回后**按"这一轮是第几次问 Niko 家"决定**是否覆盖**成屏蔽语。
        ★ 计数只认"这一轮用户的话**确实在问 Niko 的家**"（关键词命中），
          不是"每说一句都 +1" —— 否则正常闲聊也会把计数器推过阈值。
        ★ 计数在**同一个会话内**累计、切人**不重置**（用户说的是"继续追问"，
          没限定同一个人）；但**换了话题**（这一轮不命中关键词）不推进。
        """
        try:
            import modules.niko_home as _nh
        except Exception:
            try:
                from modules import niko_home as _nh
            except Exception:
                return on_reply           # 拿不到护栏模块 ⇒ **如实放行**（不假装有护栏）

        # ① 这一轮用户是不是在问 Niko 的家？
        asking = _nh.looks_like_niko_home_question(user_text)
        if not asking:
            return on_reply               # 与 Niko 的家无关 ⇒ 完全不动（零行为变化）

        # ② 推进计数，并按第几次给出**是否屏蔽**
        n = _nh.normalize_ask_count(self.__dict__.get('_niko_home_asked_n', 0))
        self._niko_home_asked_n = n
        blocked_text, is_blocked = _nh.niko_home_reply(n)
        if not is_blocked:
            _log.info('Niko 的家问答：第 %d 次询问 ⇒ 人设线（按原作正常回答）', n)
            return on_reply               # ★ 第一次 ⇒ 放行，模型正常答

        _log.info('Niko 的家问答：第 %d 次追问 ⇒ 护栏线「%s」', n, blocked_text)

        def _blocked(_answer):
            try:
                on_reply(blocked_text)
            except Exception:
                _log.exception('Niko 的家问答：屏蔽语回调失败')

        return _blocked

    # ---------------------------------------------------------------- 跟随（AI 决策）
    def _npc_follow_policy(self, npc):
        """分层策略字面量（主线 = autonomous / 纯 NPC = consent）。取不到 ⇒ `''`。"""
        try:
            return npc_system_mod.follow_policy(npc)
        except Exception:
            return ''

    def _npc_apply_follow(self, npc_id, choice):
        """把决策落到 `FollowerBoard`（+ 日志）。返回落定后的状态字符串。"""
        board = self.npc_followers
        if board is None:
            return ''
        try:
            if choice in (npc_persona_mod.FOLLOW_FOLLOW, npc_persona_mod.FOLLOW_RALLY):
                st = board.request(npc_id)
                if st == npc_system_mod.FOLLOW_PENDING:
                    # 纯 NPC 想跟：按第49轮口径要**主角点头** ⇒ 挂起等许可
                    if npc_id not in self._npc_follow_pending:
                        self._npc_follow_pending.append(npc_id)
                    _log.info('NPC %s 想跟上来，但纯 NPC 需要你同意（暂挂起）', npc_id)
                else:
                    if npc_id in self._npc_follow_pending:
                        self._npc_follow_pending.remove(npc_id)
                return st
            board.stop(npc_id)
            if npc_id in self._npc_follow_pending:
                self._npc_follow_pending.remove(npc_id)
            return npc_system_mod.FOLLOW_IDLE
        except Exception as e:
            _log.debug('NPC %s 跟随状态落定异常（已忽略）: %s', npc_id, e)
            return ''

    def npc_follow_approve(self, npc_id, approved=True):
        """主角对「纯 NPC 的跟随请求」表态（跟随规则的出口，供菜单/对话调用）。"""
        board = self.npc_followers
        if board is None:
            return False
        try:
            ok = bool(board.respond(npc_id, bool(approved)))
        except Exception as e:
            _log.debug('NPC %s 跟随许可异常（已忽略）: %s', npc_id, e)
            return False
        if npc_id in self._npc_follow_pending:
            self._npc_follow_pending.remove(npc_id)
        _log.info('NPC %s 跟随请求：%s', npc_id, '同意' if approved else '拒绝')
        return ok

    def npc_follow_decide(self, npc_id, dist=None, on_result=None):
        """让 **NPC 自己**决定跟不跟 —— ★ 用户口径「可以给 AI 决策」。

        判定链（**完全复用 `npc_persona.decide_follow`，这里不重写一遍规则**）：
          · AI 说了合法的一个词（`follow`/`stay`/`rally`/`leave`）⇒ 用它（`source='ai'`）；
          · AI 没表态 / 乱说 / 模型不可用 ⇒ 落回 `npc_system` 的分层策略：
            主线（`autonomous`）按距离自主判，纯 NPC（`consent`）不主动跟。

        ★ 为什么"模型不可用"也算"没表态"而不是"报错"：
          跟随决策是**可降级**的 —— 模型没起来时按分层策略走，桌面照样能用；
          反之若在这儿抛错，会顺着场景切换把整条切换链带崩。

        返回 `True` = 已发起（结果走 `on_result(choice, source)` 或日志）。
        """
        if self.npc_registry is None or self.npc_followers is None:
            return False
        npc = self.npc_registry.get(npc_id)
        if npc is None:
            return False
        policy = self._npc_follow_policy(npc)
        world = self._current_world()
        far = getattr(companion_mod, 'FOLLOW_FAR_THRESHOLD', 160.0)
        persona = self.npc_persona_of(npc_id)

        def _finish(ai_reply=None):
            ai_choice = npc_persona_mod.parse_follow_choice(ai_reply) \
                if isinstance(ai_reply, str) else None
            choice, source = npc_persona_mod.decide_follow(
                ai_choice, policy=policy, dist=dist, far_threshold=far, world=world)
            st = self._npc_apply_follow(npc_id, choice)
            self._npc_last_decision = (npc_id, choice, source)
            _log.info('跟随决策 %s：%s（模型回 %r ⇒ 跟随板状态 %s）',
                      npc_id, npc_persona_mod.decision_reason(choice, source),
                      ai_reply, st or 'n/a')
            if callable(on_result):
                try:
                    on_result(choice, source)
                except Exception as e:
                    _log.debug('跟随决策回调异常（已忽略）: %s', e)
            return (choice, source)

        # 模型不可用 ⇒ 直接按策略落定（不发明一次假请求）
        if not self._npc_ai_available() or not persona:
            _finish(None)
            return True
        system = npc_persona_mod.build_follow_system(
            npc.name, persona, dist=dist, world=world)
        try:
            self.chat_with_ai('现在决定：跟，还是不跟？', _finish, None,
                              lean=True, speaker=npc_id, system_override=system,
                              remember=False, model=self._npc_model(npc_id))
        except Exception:
            _log.exception('跟随决策请求发起失败（按策略落定）')
            _finish(None)
        return True

    def _npc_ai_available(self):
        """本地模型能不能用（与对话链路同一条判据，不另立一个）。"""
        try:
            cli = getattr(self, 'api_client', None)
            return bool(getattr(self, 'api_enabled', False)
                        and cli is not None and getattr(cli, 'enabled', False))
        except Exception:
            return False

    def _on_scene_switched_npc(self, scene_id, scene):
        """★ 场景切换钩子：① 清掉"进不来"的跟随者；② 问一个 NPC"跟不跟"；
        ③ **按新场景重建站位与游荡**（★ 第56轮新增）。

        由 `SceneController._fire_switch_hooks()` 调（钩子抛异常会被它吞掉并记日志）。
        顺序有意义：**先清理再决策、最后布局** —— 反过来的话，
        ①刚被"清掉又决定要跟"的人会在下一个不合法场景里再被清一次（日志里两次矛盾记录）；
        ②布局若排在清理前，会把"刚被判定进不来的人"也画进新场景。
        """
        board = self.npc_followers
        # ★ 第244轮（全量审查 · 中）：`board` 降级成 None 时原来**整钩子直接 return**
        #   ⇒ 连 `_npc_seed_bodies(scene_id)` 都被跳过（新场景没有居民、旧场景的 NPC
        #   残留）。现在只在注册表也没有时才 return；board 为 None 只跳过跟随板两步。
        if self.npc_registry is None:
            return
        world = self._current_world()
        # `carried` = 谁被装进球里。**只用现成状态查询**（`BubbleField.__contains__`），
        # 不去调 `toggle_bubble` —— 那是"改状态"的入口，在这里调会把球开开关关。
        carried = self._npc_carried_ids()
        kicked = []
        if board is not None:
            try:
                kicked = board.tick(world, scene_id=scene_id, carried_ids=carried)
            except Exception as e:
                _log.debug('跟随板清理异常（已忽略）: %s', e)
                kicked = []
        if kicked:
            # ★ 如实说"他没跟来"，而不是让用户以为人还在
            _log.info('这些 NPC 跟不进 %s（%s 世界）⇒ 停在原地：%s',
                      scene_id, world, '、'.join(kicked))
            self._npc_menu_message('* %s 没法跟你进这里，先在原地等着了。'
                                   % '、'.join(self.npc_label(k) for k in kicked))
            # ★ 第56轮：被踢出的人**不可能**出现在新场景里"站着不动"——
            #   他会落在旧场景继续游荡（身体是**按场景重建**的，见 `_npc_seed_bodies`）。
        # ①·5 重建站位与游荡，并**同时**用世界门控筛一遍（桌面白名单在这里生效）
        try:
            self._npc_seed_bodies(scene_id)
        except Exception as e:
            _log.debug('切换后重建站位异常（已忽略）: %s', e)
        # ② 只问"最近说过话的那一个"（每次问都是一次真实推理，见常量注释）
        if board is None:
            return
        n = 0
        for nid in reversed(self._npc_invited):
            if n >= RalseiPet.NPC_FOLLOW_ASK_PER_SWITCH:
                break
            if board.is_following(nid):
                continue
            self.npc_follow_decide(nid, dist=None)
            n += 1

    # ==================================================================
    #  站位 / 游荡 / 结伴（★ 第56轮）
    # ==================================================================
    #  用户口径（逐字）
    #    「对于那些npc参考原作给他们设定的初始在城堡镇里的位置再加一些自己游荡的
    #      特性，就像是，主角团会总凑在一起，其他npc一部分也会有相互经常互动的
    #      情节，参考原作，其次，只有主角团最多加个lancer能来电脑桌面，其余的不能」
    #
    #  四件事落在四个地方（**别把它们混成一个函数**）：
    #    · 初始位置 + 游荡 + 结对的数据   → `assets/npc/_placement.json`（可审计）
    #    · 运动学（三个模式 / 编队 / 结对）→ `modules/npc_placement.py`（零依赖）
    #    · 桌面白名单（"能不能上桌面"）    → `npc_system.world_gate`（政策）
    #    · **每帧把谁摆在哪**（本节三个方法）→ 宿主接线
    #
    #  ⚠️ 现在**只算位置**，还没有把 NPC 画出来：
    #     渲染要 34 个 NPC × 四向的精灵帧，而 `assets/sprites/` 里**一个 NPC 帧都没有**
    #     （第49轮只导出了扭蛋球 + 四个可进球角色，见 `spr49_log.txt`）。
    #     ⇒ 本节的产物是 `self.npc_bodies`（`{id: Body}`，含 x/y/facing），
    #       下一轮导精灵后，渲染层直接读它即可，**不必再改这里**。

    #: 桌面上的主角团站位（相对桌宠中心，单位 = 屏幕像素）。
    #: ★ 为什么**不复用** `_placement.json` 的城堡镇坐标：桌面不是房间，
    #:   没有 1000×1000 的房间盒，硬套会把人摆到屏幕外（这一点在关卡里有对照：
    #:   `ralsei` 的城堡卧室是 1000×1000，而桌面只有 ~1920×1080 的图标区）。
    # ★ 第244轮（全量审查 · 中）：原来 3 元组 + `(i + 1) % len` ⇒ 第 3 个跟随者
    #   （i=2）落到下标 0 = 0.0 —— 正好**叠在桌宠锚点上**。补一个第 4 位，三个
    #   跟随者分别是 -44 / 44 / -88（不再有人站在 0）。
    DESKTOP_PARTY_OFFSETS = (0.0, -44.0, 44.0, -88.0)

    #: ★ 第230轮（I9）：**转向保持**多久（秒）—— 说完话 / 交互完，过这么久
    #:   回到默认朝向（`Body.home_facing`）。
    #: ★ 原作是 `if (myinteract == 0) facing = dfacing;`（对话结束立刻回落）；
    #:   本项目的对话是**异步气泡**（没有明确的「结束」回调）⇒ 用「保持 N 秒」
    #:   近似「说完再站一会儿才回头」。6 秒 = 一句话说完 + 余韵。
    NPC_FACE_HOLD = 6.0

    def _npc_carried_ids(self):
        """谁正被装进球里（**只查状态**，不改状态 —— 见 `_on_scene_switched_npc`）。"""
        try:
            fld = self._ensure_bubble_field()
            return ['ralsei'] if (fld is not None and 'ralsei' in fld) else []
        except Exception:
            return []

    def _npc_anchor_id(self):
        """编队的**锚**是谁 —— 桌面 = 桌宠本身（Ralsei）；房间 = 编队 leader。

        ★ 刻意**不写死** `'kris'`：原作里主控恒为 Kris（`scr_makecaterpillar`
          把主角 `char_id` 放进 `char_id`、队友按 slot 落后 12/24 帧），
          所以房间里 leader 就是他；但**桌面上主控是 Ralsei 本人**。
          把"谁在带队"收成一个函数，将来换主控不必改三处。
        """
        if self._npc_scene_id() == npc_system_mod.DESKTOP_SCENE:
            return 'ralsei'
        rig = getattr(self, 'npc_rig', None)
        leader = getattr(rig, 'leader', None) if rig is not None else None
        return leader or 'kris'

    def _npc_anchor_pos(self):
        """锚的当前位置。桌面 = 桌宠窗口中心（屏幕坐标）；房间 = leader 身体的位置。"""
        if self._npc_bodies_scene == npc_system_mod.DESKTOP_SCENE:
            try:
                return (float(self.x()) + self.width() / 2.0,
                        float(self.y()) + self.height() / 2.0)
            except Exception:
                return (0.0, 0.0)
        b = (self.npc_bodies or {}).get(self._npc_anchor_id())
        if b is None:
            return (0.0, 0.0)
        # ★ 第244轮（全量审查 · 中）：`Body.pos` 是**方法** —— 原来把绑定方法当
        #   `(x, y)` 返回 ⇒ 调用方解包 / 下标全 TypeError（被上层 except 吞掉 ⇒
        #   房间里的锚点静默退回 (0,0)）。
        try:
            _p = getattr(b, 'pos', None)
            return _p() if callable(_p) else (float(b.x), float(b.y))
        except Exception:
            return (0.0, 0.0)

    def _npc_scene_roster(self, scene_id):
        """**房间场景**里该有谁：站位表的居民 ∩ 注册表 ∩ 世界门控。

        ★ 两道筛子都不能省：
          · **注册表** —— 站位表里有、注册表里没有的人**不凭空造**
            （否则会出现一个说话走 `npc_system_prompt` 却查不到人设的幽灵）。
          · **世界门控** —— 让"他站在这一间"和"他能不能进这一间"给出**同一个答案**
            （同一条判据两处算两份，正是本项目最贵的坑）。

        ★★★ 第79轮（层2）：**驻留表优先**。
          "他在哪"由两处共同决定，**优先级明确**：
            ① `npc_roam.resident_of(nid)` —— 有值 ⇒ 他自主挪到了这儿（覆盖）；
            ② 没有 ⇒ 回落到 `book.scene_of(nid)`（**静态归属**，真源仍是 `_placement.json`）。
          ★ 为什么是"覆盖"而不是"复制一份默认值"：见 `npc_roam` 抬头 ——
            默认值的真源只有一个，本层只回答"有谁**不在**他该在的地方"。
          ★ 关掉开关（默认）⇒ `resident_of()` 恒 `None` ⇒ 与第78轮**逐字相同**。
        """
        book = getattr(self, 'npc_placement', None)
        if book is None or self.npc_registry is None:
            return []
        world = self._current_world()
        carried = self._npc_carried_ids()
        roam = getattr(self, 'npc_roam', None)
        out = []
        for nid in book.ids():
            # ---- ① 驻留覆盖（层2）：有值就用它，否则回落静态归属 ----
            here = None
            if roam is not None:
                here = roam.resident_of(nid)
            if here is None:
                here = book.scene_of(nid)
            if here is None:
                # ★ 第231轮：**跨作品 50 人**（`scene=None`、只有 `home`）——
                #   他们不在 Deltarune 的任何房间、也不上桌面，但**在自己家
                #   那一间**该看得见（用户裁定「6，做」）。
                #   `home_declared` 只认**显式登记**的 `home`（34 条 Deltarune
                #   站位没有这一列 ⇒ 零变化）。
                here = book.home_declared(nid)
            if here != scene_id:
                continue
            npc = self.npc_registry.get(nid)
            if npc is None:
                _log.debug('站位表有 %s 但注册表没有 ⇒ 不造人', nid)
                continue
            g = npc_system_mod.world_gate(npc, world, scene_id=scene_id,
                                          carried=nid in carried)
            if not g.ok:
                _log.debug('站位跳过 %s：%s（%s）', nid, g.reason, g.detail)
                continue
            out.append(nid)
        return out

    def _npc_desktop_roster(self):
        """**桌面上**该在的人：白名单 ∩ 正在跟随（桌宠本人除外）。

        ★ 判据**只有一处** = `world_gate`（它读 `npc_system.DESKTOP_ALLOWED_IDS`）。
          ⚠️ 这里**刻意不**再查一遍 `_placement.json` 的 `desktop.allowed`：
            同一份规则两处算，就会出现"改了代码那边不生效 / 改了 JSON 那边不生效"
            的两个真相（本项目最贵的坑）。数据那边只作**人类可读的留痕**，
            由 `check56` 断言两边逐字相等、并在 `init_npc_systems` 里记 warning 兜底。

        ★ 为什么必须叠加"正在跟随"：用户说「只有主角团最多加个 lancer **能来**电脑
          桌面」—— "能来"是**许可**，不是"默认就站在你桌上"。桌宠本人（Ralsei）
          本来就住在桌面（`BEDTIME_HOME_SCENE = 'desktop'`），所以他不进这份名单
          （**他就是锚**）。
        """
        if self.npc_placement is None or self.npc_registry is None:
            return []
        board = getattr(self, 'npc_followers', None)
        world = self._current_world()
        out = []
        for nid in npc_system_mod.DESKTOP_ALLOWED_IDS:
            if nid == 'ralsei':
                continue
            npc = self.npc_registry.get(nid)
            if npc is None:
                continue
            g = npc_system_mod.world_gate(
                npc, world, scene_id=npc_system_mod.DESKTOP_SCENE)
            if not g.ok:
                _log.debug('桌面站位跳过 %s：%s', nid, g.reason)
                continue
            if board is None or not board.is_following(nid):
                continue                    # 「能来」≠「已经来了」
            out.append(nid)
        return out

    def _npc_build_desktop_bodies(self, ids):
        """把桌面上该在的人摆到桌宠身边（**屏幕坐标**，站立）。"""
        ax, ay = self._npc_anchor_pos()
        out = {}
        for i, nid in enumerate(ids):
            off = self.DESKTOP_PARTY_OFFSETS[(i + 1) % len(self.DESKTOP_PARTY_OFFSETS)]
            out[nid] = npc_placement_mod.Body(
                nid, scene=npc_system_mod.DESKTOP_SCENE, x=ax + off, y=ay,
                facing=npc_placement_mod.FACE_DOWN,
                mode=npc_placement_mod.MODE_STAND)
        return out

    def _npc_scene_markers(self, scene_id, entry=None):
        """目标场景的 `obj_marker*` 落点列表 `[(x, y), ...]`（按坐标排序；读不到 ⇒ `[]`）。

        ★ 第216轮 V1：访客站在**目标场景**里 —— 原作里"人站在哪"由房间的
          `obj_marker*` 物件给出（`_placement.json` 的站位也有 marker 证据）。
          读场景走 `scene_system.load_scene`（带 `entry` 才能定位区域分片）；
          失败 **不抛**、返回空表（调用方按几何中心兜底）。
        """
        try:
            sc = scene_system_mod.load_scene(scene_id, entry=entry)
        except Exception as e:
            _log.debug('访客落点：读场景 %s 失败（%s）', scene_id, e)
            return []
        if sc is None:
            return []
        out = []
        for obj in (getattr(sc, 'objects', None) or ()):
            if not isinstance(obj, dict):
                continue
            src = obj.get('src') or ''
            if not (isinstance(src, str) and src.startswith('obj_marker')):
                continue
            pos = obj.get('pos')
            if not (isinstance(pos, (list, tuple)) and len(pos) >= 2):
                continue
            try:
                out.append((float(pos[0]), float(pos[1])))
            except (TypeError, ValueError):
                continue
        out.sort()
        return out

    def _npc_place_visitors(self, scene_id, ids):
        """★ 第216轮 V1：把**访客**（驻留覆盖到这儿、不是这房间居民的人）按
        **目标场景**的几何与 `obj_marker` 重新落位（就地改 `self.npc_bodies`）。

        为什么必须重定位（第215轮量出的缺陷）：
          `book.initial_bodies(ids)` 的盒与坐标都来自**该 NPC 自己的站位条目**
          （= 他家的房间几何 / 家的坐标）。他出现在别人房间时，那个坐标是照
          他家尺寸写的（例：ralsei `pos [500,620]` 放进 320×240 的
          `ch2.kris_room.kris_s_room`）⇒ 站到房间外/被钳到角落。
        落点规则（按原作）：目标场景的 `obj_marker*` 排序后按 npc_id 稳定取一个；
          没有 marker ⇒ ★ 第230轮：**离中心最近的可站点**
          （`_npc_nearest_visible_point`，读不到障碍表才回几何中心）；
          两样都没有 ⇒ 不重定位（保留原身体，不编坐标）。
        身体模式固定 `stand`（访客是"来这儿站一会儿"，不复制原房间的巡逻/pace 参数）。
        """
        book = getattr(self, 'npc_placement', None)
        bodies = getattr(self, 'npc_bodies', None)
        if book is None or not isinstance(bodies, dict) or not bodies:
            return 0
        try:
            visitors = [nid for nid in (ids or ())
                        if nid in bodies and book.scene_of(nid) != scene_id]
        except Exception:
            return 0
        if not visitors:
            return 0
        entry = ((self.__dict__.get('_scene_index') or {}).get('scenes') or {}).get(scene_id)
        rid = entry.get('original_room_id') if isinstance(entry, dict) else None
        box = book.box_in_scene(scene_id, rid) if rid is not None else None
        markers = self._npc_scene_markers(scene_id, entry)
        if not markers and box is None:
            return 0
        placed = 0
        _n_vis = len(visitors)
        for i, nid in enumerate(visitors):
            if markers:
                # 稳定分发（不用 hash()：它每个进程随机化 ⇒ 每次启动站位都变）
                idx = sum((i + 1) * ord(ch) for i, ch in enumerate(nid)) % len(markers)
                x, y = markers[idx]
            else:
                # ★ 第230轮：没有 marker ⇒ 不再一律落在几何中心（可能正好在墙里 /
                #   家具上），改成**离中心最近的可站点**。
                # ★ 第231轮：同场景多人 ⇒ 按螺旋序取第 i 个可站点（不叠在一个点上）；
                #   格距 32px（一个人时仍 16px，与第230轮逐值相同）。
                x, y = _npc_nearest_visible_point(
                    scene_id, entry, box, k=i,
                    step=(16.0 if _n_vis <= 1 else 32.0))
            bodies[nid] = npc_placement_mod.Body(
                nid, scene=scene_id, x=x, y=y,
                facing=npc_placement_mod.FACE_DOWN,
                mode=npc_placement_mod.MODE_STAND, box=box)
            placed += 1
        return placed

    def _npc_seed_bodies(self, scene_id=None):
        """按场景重建身体，返回建立了几个。

        两种场景、两套空间（**别混**）：
          · **房间** —— 位置来自 `_placement.json`（房间世界坐标），锚 = 编队 leader；
          · **桌面** —— 位置由**桌宠本体**推（屏幕坐标），锚 = Ralsei。
        ★ 两条路径都过 `world_gate` ⇒ 桌面白名单在两条路径上都生效
          （这就是"同一份判据只算一次"的落地）。
        """
        scene_id = scene_id or self._npc_scene_id()
        self._npc_bodies_scene = scene_id
        self.npc_bodies = {}
        self._npc_bodies_moved = []
        book = getattr(self, 'npc_placement', None)
        if book is None:
            return 0
        try:
            if scene_id == npc_system_mod.DESKTOP_SCENE:
                self.npc_bodies = self._npc_build_desktop_bodies(
                    self._npc_desktop_roster())
            else:
                _ids = self._npc_scene_roster(scene_id)
                # ★ 空名册必须建**空**字典：`initial_bodies([])` 的旧语义是
                #   "没给名单 ⇒ 全体"（`if ids else self.ids()`）⇒ 进到一间
                #   没有居民的房（如 `kris_s_room`）会把全部 84 人摆进来。
                self.npc_bodies = book.initial_bodies(_ids) if _ids else {}
                # ★ 第216轮 V1：访客（驻留覆盖到这儿的人）按**目标场景**落点，
                #   不能沿用他家的几何/坐标（那是另一个房间的尺寸）。
                try:
                    self._npc_place_visitors(scene_id, _ids)
                except Exception as e:
                    _log.debug('访客落点重定位异常（沿用站位表）: %s', e)
        except Exception as e:
            _log.warning('站位初始化失败（%s ⇒ 本场景无 NPC 身体）: %s', scene_id, e)
            self.npc_bodies = {}
        # 轨迹清零：编队采样的是"主角走过的路"，换场景后旧轨迹会把队友
        # 拉到上一个房间的位置上（第46轮 caterpillar 的同类坑）。
        if self.npc_trail is not None:
            try:
                self.npc_trail.reset(*self._npc_anchor_pos())
            except Exception:
                pass
        return len(self.npc_bodies)

    def npc_placement_tick(self, dt):
        """每帧推进：**游荡**（stand/patrol/pace）+ **结对**（approach/face）。

        挂在 `update_movement`（30ms，= 原作 `GMS2FPS = 30`）上，
        dt 复用已钳到 0.1s 的 `elapsed_time`（与 `npc_placement.MAX_DT` 同口径）。
        ★ 为什么**不**在这里做编队的 `place()`：编队的锚是**主角本人的实时位置**，
          它由渲染层（或主控更新）提供；本函数只保证"身体各自在游荡"。
        """
        bodies = getattr(self, 'npc_bodies', None)
        if not bodies:
            return []
        moved = []
        try:
            moved = npc_placement_mod.step_bodies(bodies, dt)
        except Exception as e:
            _log.debug('NPC 游荡推进异常（本帧跳过）: %s', e)
            return []
        # ---- 结对：同一场景内才生效（`BOND_SAME_SCENE_ONLY`）----
        book = getattr(self, 'npc_placement', None)
        if book is not None and len(bodies) > 1:
            try:
                for bond in book.bonds:
                    ba, bb = bodies.get(bond.a), bodies.get(bond.b)
                    if ba is None or bb is None:
                        continue          # 两人不同场景 / 有人不在场 ⇒ 本帧不凑
                    # ★ 第244轮（全量审查 · 中）：`Body.pos` 是**方法** —— 传 `ba.pos`
                    #   （绑定方法）给 `resolve` 做坐标运算 ⇒ TypeError 被外层 except
                    #   吞掉 ⇒ 结对（`bonds`）永远不动。调用它。
                    r = bond.resolve(ba.pos(), bb.pos(), dt,
                                     speed=npc_placement_mod.BOND_APPROACH_SPEED,
                                     box=ba.box or bb.box)
                    if r['moved']:
                        ba.x, ba.y = r['a']
                        bb.x, bb.y = r['b']
                        moved.extend([bond.a, bond.b])
                    ba.facing, bb.facing = r['facing_a'], r['facing_b']
            except Exception as e:
                _log.debug('NPC 结对推进异常（本帧跳过）: %s', e)
        # ---- ★ 第230轮（I9）：转向保持到期 ⇒ 回落默认朝向（`home_facing`）----
        #   ★ 排在结对**之后**：结对每帧都会把朝向设成「看着对方」
        #     （`bond.resolve`），先回落再结对 = 白回落；排在后面 ⇒ 只有
        #     **没被结对接管**的人才会回头。
        try:
            hold = getattr(self, '_npc_face_hold', None)
            if isinstance(hold, dict) and hold:
                try:
                    dt_h = float(dt)
                except Exception:
                    dt_h = 0.0
                if dt_h != dt_h or dt_h < 0.0:
                    dt_h = 0.0
                dt_h = min(dt_h, npc_placement_mod.MAX_DT)
                for nid in list(hold.keys()):
                    left = float(hold.get(nid) or 0.0) - dt_h
                    if left > 0.0:
                        hold[nid] = left
                        continue
                    hold.pop(nid, None)
                    b = bodies.get(nid)
                    if b is not None and b.reset_facing():
                        moved.append(nid)
        except Exception as e:
            _log.debug('NPC 转向回落异常（本帧跳过）: %s', e)
        self._npc_bodies_moved = sorted(set(moved))
        return self._npc_bodies_moved

    # ==================================================================
    #  NPC 本体渲染（第191轮）—— 让在场的人真的看得见
    #  ------------------------------------------------------------------
    #  用户口径（逐字）：「动画又不是只有ralsei有，其他也做」
    #                  「我说的所有都适用于任意角色，不只是ralsei」
    #
    #  三条硬约束（都是用户裁定，不许在这里"优化"掉）：
    #    ① **对话框一个字节不动**（用户：「不必要把动画赛到对话框里，也就是对话框不变」）
    #       ⇒ 本节的产物只有"屏幕上的小人"，不碰 `DialogueUI`。
    #    ② **一视同仁**：桌宠怎么被遮挡，NPC 就怎么被遮挡 —— z 序走
    #       `floor_manager` 里**同一条** `pick_insert_after_by_foot_y` / `set_window_behind`，
    #       不另写一套"NPC 专用遮挡"。
    #    ③ **参考原作**：找不到立绘的人**不画**（不编假人）；`mode=stand` 的人
    #       不播走路帧（原作里他就是不动的）。
    #
    #  ★ 数据源只有一个：`self.npc_bodies`（已过世界门控 + 站位表的在场者）。
    #    不在这里重算"谁该在场" —— 那是本项目最贵的坑（同一份规则两处算）。
    # ==================================================================

    def _npc_body_layer_obj(self):
        """惰性建渲染层。★ 没人可画时**不建**（零窗口、零开销、零回归）。"""
        layer = self.__dict__.get('_npc_body_layer')
        if layer is None:
            try:
                layer = npc_body_render_mod.NpcBodyLayer()
            except Exception as e:
                _log.warning('NPC 本体渲染层创建失败（本轮 NPC 不显示）: %s', e)
                return None
            self._npc_body_layer = layer
        return layer

    def _npc_body_scale(self):
        """本体像素倍率 —— **与场景物件同一把尺**（`camera.scale`）。

        ★ 为什么不是 `_cached_scale_factor`（= camera.scale × pet_scale）：
          那个是"**桌宠**要多大"，`pet_scale` 是用户专门调**他一个**的旋钮。
          拿它放大 NPC，会让"我把 Ralsei 调大"变成"整条街的人都变大了"。
          `pet_scale = 1.0`（默认）时两者**数值相同**，所以默认观感一致；
          用户真去调宠物大小时，NPC 保持与房间/门/物件同比例 —— 那才是原作。
        拿不到相机 ⇒ 退回 `_cached_scale_factor`，再不行 2.0（与桌宠默认同值）。
        """
        cam = self.__dict__.get('_scene_camera')
        try:
            sc = float(getattr(cam, 'scale', 0.0)) if cam is not None else 0.0
        except (TypeError, ValueError):
            sc = 0.0
        if sc > 0:
            return sc
        try:
            v = float(self.__dict__.get('_cached_scale_factor', 0.0))
        except (TypeError, ValueError):
            v = 0.0
        return v if v > 0 else 2.0

    def _npc_body_items(self):
        """在场的人 → **屏幕坐标的身体中心** `[{id,x,y,facing,moving}]`。

        返回的是**中心**不是脚底：脚底 = 中心 y + 半个屏幕高度，而半高要等取到
        帧（`png 高 × scale`）才知道 ⇒ 换算放在渲染层里做一次
        （`sync(anchor='center')`），本方法不重复减一遍。

        两套空间（**别混**，混了就是"人站在屏幕外/比房间大五倍"）：
          · **桌面** —— `Body.x/y` 本来就是屏幕坐标（`_npc_build_desktop_bodies`
            按桌宠窗口中心摆的）⇒ 直接用。
          · **房间** —— `Body.x/y` 是房间**逻辑**坐标 ⇒ 走相机：
            `屏幕 = 画布原点 + 画面居中偏移 + 逻辑视口坐标 × camera.scale`。
            这条链路与 `scene_render.plan_frame` 出物件指令时**完全一致**
            （它也是 `to_view_rect` → × scale），所以人和门/摆件不会错位。

        `Body.x/y` 的语义按全项目既有口径 = **中心**（`_npc_interact_candidates`
        用 `b.x/b.y ± ACTOR_HALF_W/H` 当命中框）；这里沿用，不另立一套。
        """
        bodies = getattr(self, 'npc_bodies', None)
        if not bodies:
            return []
        moved = set(getattr(self, '_npc_bodies_moved', None) or ())
        scene_id = (self.__dict__.get('_npc_bodies_scene')
                    or self._npc_scene_id())
        items = []
        if scene_id == npc_system_mod.DESKTOP_SCENE:
            for nid, b in bodies.items():
                try:
                    items.append({'id': nid, 'x': float(b.x), 'y': float(b.y),
                                  'facing': getattr(b, 'facing', None) or 'down',
                                  'moving': nid in moved})
                except (TypeError, ValueError):
                    continue
            return items
        # ---- 房间：逻辑 → 视口 → 屏幕像素 ----
        cam = self.__dict__.get('_scene_camera')
        canvas = getattr(self, 'scene_canvas', None)
        if cam is None or canvas is None:
            return []
        try:
            sc = float(getattr(cam, 'scale', 0.0)) or 1.0
            off = self.__dict__.get('_scene_output_offset') or (0, 0)
            ox = float(canvas.x()) + float(off[0])
            oy = float(canvas.y()) + float(off[1])
        except (TypeError, ValueError):
            return []
        for nid, b in bodies.items():
            try:
                v = cam.to_view((float(b.x), float(b.y)))
            except Exception:
                v = None
            if not v:
                continue                      # 相机还没跟随 ⇒ 本帧不摆他
            items.append({'id': nid,
                          'x': ox + float(v[0]) * sc,
                          'y': oy + float(v[1]) * sc,
                          'facing': getattr(b, 'facing', None) or 'down',
                          'moving': nid in moved})
        return items

    def _npc_body_zorder(self, hwnd, foot_y):
        """注入给渲染层的 z 序回调 —— **与桌宠同一条路径**（一视同仁）。

        ★ 置顶态（全屏房间）下**直接返回**：置顶带内的前后关系没法用
          "插到某人之后"表达（`SetWindowPos(HWND_TOPMOST)` 只是把窗口提到
          最上面，相对顺序由**调用顺序**决定），所以那一态统一交给
          `_scene_topmost_targets()` 成组按脚底 Y 依次提升。
          这条与 `_apply_pet_z_order` 在置顶时早退是**同一个理由**。
        """
        if getattr(self, '_scene_topmost_on', False):
            return False
        fm = getattr(self, 'floor_manager', None)
        if fm is None:
            return False
        try:
            insert = fm.get_insert_after_hwnd(
                getattr(self, 'current_floor', None), foot_y=foot_y)
        except Exception as e:
            _log.debug('NPC 取插入位置失败（本帧跳过）: %s', e)
            return False
        return FloorManager.set_window_behind(hwnd, insert)

    def _resync_topmost_group(self):
        """置顶态下**重排一次**整组（画布 → 人按脚底 Y → 灵魂/幽灵）。

        ★ 为什么需要它：`_set_scene_topmost` 是**幂等**的（只在翻转时真动），
          所以"置顶态里新出现了一个 NPC"不会触发它 ⇒ 那个小人会被画布盖住。
          这里按同一张目标表重打一遍，成本 ~20 次 `SetWindowPos`，只在
          **可见集合变化**时发生（`_npc_body_tick` 里判）。
        """
        if not getattr(self, '_scene_topmost_on', False):
            return 0
        done = 0
        for _name, _hwnd in self._scene_topmost_targets_ordered():
            if FloorManager.set_window_behind(
                    _hwnd, floor_manager_mod.HWND_TOPMOST):
                done += 1
        return done

    def _npc_body_tick(self):
        """每帧推进 NPC 本体显示。**失败一律静默**（渲染不是关键路径）。"""
        layer = self.__dict__.get('_npc_body_layer')
        if not getattr(self, 'NPC_BODY_RENDER', True):
            if layer is not None:
                layer.hide_all()
            return 0
        try:
            items = self._npc_body_items()
            if not items:
                if layer is not None:
                    layer.hide_all()
                self._npc_body_visible_sig = ()
                return 0
            layer = layer or self._npc_body_layer_obj()
            if layer is None:
                return 0
            scale = self._npc_body_scale()
            # ★ 脚底换算交给渲染层之前先算好"中心 → 脚底"需要的半高：
            #   半高依赖帧尺寸，只有渲染层查得到 ⇒ 把**中心**和 `anchor` 一起交给它，
            #   由 `sync(anchor='center')` 统一减 h/2（单一真源，不在两处各减一次）。
            n = layer.sync(items, scale=scale, zorder=self._npc_body_zorder,
                           anchor='center')
            sig = tuple(layer.visible_ids())
            if getattr(self, '_scene_topmost_on', False) \
                    and sig != self.__dict__.get('_npc_body_visible_sig'):
                self._resync_topmost_group()
            self._npc_body_visible_sig = sig
            return n
        except Exception as e:
            _log.debug('NPC 本体渲染推进异常（本帧跳过）: %s', e)
            return 0

    # ==================================================================
    #  NPC 自由生活（第73轮）
    #  ------------------------------------------------------------------
    #  用户口径（逐字）：
    #    「我希望他们是**生活在这**而不是我走到哪他们加载到哪……
    #      我希望他们是**能对场景有反应**的，比如 sans 来到 oneshot 会吐槽，
    #      这地方真黑之类的话……之后不同世界的人一开始也不认识，所以他们也是
    #      **循序渐进的熟悉起来**，当然，**面对不同版本的自己熟悉的会更快**」
    #
    #  交付边界（★ 先说清楚，免得把"接口就位"说成"已经能用了"）：
    #    ✅ 已接线：场景反应（进 prompt）/ 熟络度（同场共处上涨 + 进 prompt）/
    #               传话（说完一句就告诉同场的另一位）/ 纯 NPC 自主开口（零模型）
    #    ⏳ 未接线（如实登记 `not_yet`）：**主线 NPC 自主开口** —— 那需要把"无用户发起的
    #       生成"接进现有异步回调链，且必须与用户请求排队（CPU-only 单并发），留给下一轮。
    # ==================================================================

    def _npc_production_of(self, npc_id):
        """作品前缀（`ut`/`hy`/`ot`/`os`/`dr`）。★ 判据只有一处 = `npc_system.production_of`。"""
        try:
            return npc_system_mod.production_of(npc_id)
        except Exception:
            return ''

    def _npc_seed_lookup(self, a, b):
        """两人**初见**时的熟络度初值 —— 落用户那句「面对不同版本的自己熟悉的会更快」。

        · 同一角色的不同 AU 版本（`ut_sans` ↔ `ot_sans`）→ `SEED_SAME_AU_TWIN` 0.55
        · 同一作品内的人                                  → `SEED_SAME_PRODUCTION` 0.30
        · 跨作品陌生人                                    → `SEED_STRANGER` 0.0

        ★★ 为什么 AU 判定读的是**契约**（`_crossworld.json#twin_groups`）而不是在这里
          再配一次对：契约里已经写死了"谁是另一个版本的我 / 谁只是同名" ——
          Toriel 组 3 人里**只有** `ut_toriel`/`ot_toriel` 是 AU，`toriel`（Deltarune）
          只是同名。在这里重配一次就会有两个真相，而且很容易把"同名"错当成"另一个我"，
          白送 0.55 的起手熟络度（正是用户那句话被读歪的地方）。
        """
        try:
            if frozenset((a, b)) in self._npc_au_pairs:
                return npc_life_mod.SEED_SAME_AU_TWIN
            pa, pb = self._npc_production_of(a), self._npc_production_of(b)
            if pa and pa == pb:
                return npc_life_mod.SEED_SAME_PRODUCTION
        except Exception:
            pass
        return npc_life_mod.SEED_STRANGER

    def _npc_life_gate(self):
        """「现在允不允许 NPC 自己开口」—— 一句话：**先让路给用户**。

        ★ 为什么必须有这道闸：模型是 **CPU-only、单实例、`NUM_PARALLEL=1`**
          （第57轮实测「并发 = 排队」）。NPC 自发闲聊若跟用户对话抢队，
          用户就得等几十秒。⇒ 只要"正在跟用户说话 / 模型忙 / 宠物在施法·躲猫猫·拖拽"
          一律不自主开口。
        ★ 返回 `False` **不推进轮转**（`LifeLoop` 的语义）：被让路的是这一次机会，
          不是这个人 —— 下一拍还是他。
        """
        if not RalseiPet.NPC_LIFE_ENABLED:
            return False
        if getattr(self, '_npc_talking', None):
            return False
        # ★ 第244轮（全量审查 · 中）：原来只读宿主上**从不写入**的 `_ai_inflight` /
        #   `is_dragging`（真位分别是 `dialogue_ui._ai_inflight` 与
        #   `is_dragging_mouse` / `_is_being_dragged`）⇒ "模型忙 / 正在拖拽" 两条
        #   让路条件形同虚设。两处真位都读。
        if getattr(self, '_ai_inflight', 0) or getattr(
                getattr(self, 'dialogue_ui', None), '_ai_inflight', 0):
            return False
        if getattr(self, '_event_speaking', False):
            return False
        if getattr(self, '_busy', False):
            return False
        if (getattr(self, 'is_sleeping', False)
                or getattr(self, 'is_dragging', False)
                or getattr(self, 'is_dragging_mouse', False)
                or getattr(self, '_is_being_dragged', False)):
            return False
        return True

    def _npc_life_ids(self):
        """此刻在场的人。★ 判据**只有一处** = `self.npc_bodies`（已过世界门控 + 站位表）。

        ⚠️ 这里**刻意不**再查一遍 `_npc_scene_roster()`：那会变成"同一份规则两处算"
          （本项目最贵的坑）—— `npc_bodies` 就是 `_npc_scene_roster` 播下来的结果。
        """
        bodies = getattr(self, 'npc_bodies', None)
        if not bodies:
            return []
        return sorted(nid for nid in bodies.keys() if isinstance(nid, str) and nid)

    def _npc_plain_ids(self, ids):
        """把在场的人筛成**纯 NPC**（走内置对话池、零模型成本）。

        ★ 第86轮起：主线 NPC **也能**自发开口（走 7B，见 `_npc_main_ids`），
          所以这里不再是"唯一能开口的一类"，而是"**零成本那一类**"。
          但节拍器仍**先**给纯 NPC 机会（免费），轮空时才轮到主线（要花模型）。
        """
        reg = self.npc_registry
        if reg is None:
            return []
        out = []
        for nid in ids:
            try:
                npc = reg.get(nid)
                if npc is not None and npc.tier == npc_system_mod.NpcTier.PLAIN \
                        and reg.lines_of(nid):
                    out.append(nid)
            except Exception:
                continue
        return out

    def _npc_main_ids(self, ids):
        """把在场的人筛成**主线 NPC**（走 7B 生成，第86轮接入自主开口）。

        ★ 三条准入（**缺一不选**，宁可留白也不选一个发不出声的人）：
          ① 不是 `PLAIN` 档（纯 NPC 走内置池，见 `_npc_plain_ids`）；
          ② **装了人设**（`npc_persona_of`）—— 没设定的人不许开口，更不许借别人的；
          ③ 模型可用（`_npc_ai_available`）—— 没模型时选了也会一路 `abort` 拖死生活线。
        """
        reg = self.npc_registry
        if reg is None:
            return []
        try:
            if not self._npc_ai_available():
                return []
        except Exception:
            return []
        out = []
        for nid in ids:
            try:
                npc = reg.get(nid)
                if npc is None or npc.tier == npc_system_mod.NpcTier.PLAIN:
                    continue
                if not self.npc_persona_of(nid):
                    continue
                out.append(nid)
            except Exception:
                continue
        return out

    def _npc_say_line(self, npc_id, text):
        """让某个 NPC 用**自己的身份**说一句（走全项目唯一的气泡出口）。

        ⚠️ 走 `dialogue_ui.add_dialogue(<npc_id>, ...)` 而不是 `_item_menu_message()`：
          后者的说话人**写死是 ralsei**，NPC 的闲聊挂上去会变成"雷尔赛在替苏西说话"
          ——正是用户最怕的串味。这里第一条参数就是说话人 id。
        """
        if not text:
            return False
        try:
            self.dialogue_ui.add_dialogue(npc_id, text, 'normal')
            self.dialogue_ui.show_dialogue()
            return True
        except Exception as e:
            _log.debug('NPC %s 自主台词显示异常（已忽略）: %s', npc_id, e)
            return False

    def _npc_scene_text(self):
        """推断场景特质用的文本 = **当前场景 id**（+ 站位表里的场景内部名）。

        ★ 为什么是"id + 内部名"这两处：`npc_life` 不读文件（零依赖），它要的只是
          **一段文本**；"这段文本从哪来"是宿主的事。id 里带着 `dark_world` / `castle_town`
          / `cyber_city` 这些真信息，够用了。
        """
        parts = []
        try:
            sid = self._npc_scene_id()
            if isinstance(sid, str) and sid:
                parts.append(sid)
        except Exception:
            pass
        try:
            book = getattr(self, 'npc_placement', None)
            if book is not None:
                raw = getattr(book, 'room_raw', None)
                if isinstance(raw, str) and raw:
                    parts.append(raw)
        except Exception:
            pass
        return ' '.join(parts)

    def _scene_label_map(self):
        """懒加载 `assets/scenes/_index.json` → `{scene_id: (章名, 区名, 场景名)}`。

        ★ 读不到 ⇒ 空表（`{}`），**不是异常**：位置块会退回 `room_word()`，
          整条链路仍然可用 —— 这是本项目"读不到就返回空、不抛"的一贯做法。
        ★ 为什么缓存：索引里有 2166 个场景；NPC 一分钟可能开口好几次，
          每次都重读 400KB JSON 纯属浪费（`_scene_labels` 为 `None` 才算没读过）。
        """
        cached = getattr(self, '_scene_labels', None)
        if cached is not None:
            return cached
        m = {}
        # ★ 第113轮n：顺手把**原作房间下标**也存下来（寻路用）。
        #   同一次 JSON 解析里存，不另读一遍 400KB；也**不并进 5 元组** ——
        #   那个元组被 `check113j` 的桩逐位读取，多一位就要同步改桩。
        room_of, room_by = {}, {}
        try:
            path = os.path.join(project_root, 'assets', 'scenes', '_index.json')
            with open(path, 'r', encoding='utf-8') as fh:
                idx = json.load(fh)
            for _cid, ch in ((idx or {}).get('chapters') or {}).items():
                ch_name = str((ch or {}).get('name') or '')
                for _aid, ar in ((ch or {}).get('areas') or {}).items():
                    area_name = str((ar or {}).get('name') or '')
                    for scid, sc in ((ar or {}).get('scenes') or {}).items():
                        sc = sc or {}
                        # ★ 存 5 元组：多带 `name_derived` 与 `name_raw`。
                        #   `name_derived=True` 的名字是我们**推导出来的**
                        #   （区名 + 房间 id 末段），拿它当原作名会既重复又带 id。
                        m[str(scid)] = (ch_name, area_name,
                                        str(sc.get('name') or ''),
                                        bool(sc.get('name_derived')),
                                        str(sc.get('name_raw') or ''))
                        _rid = sc.get('original_room_id')
                        if isinstance(_rid, int):
                            room_of[str(scid)] = _rid
                            # 同一章里房间里号唯一 ⇒ 反查表用 (章, 下标) 做键。
                            room_by.setdefault((str(_cid), _rid), str(scid))
        except Exception as e:
            _log.debug('场景索引读取失败（位置块退回 room_word）: %s', e)
            m = {}
            room_of, room_by = {}, {}
        self._scene_rooms_cache = room_of
        self._scene_by_room_cache = room_by
        self._scene_labels = m
        return m

    def _scene_rooms(self):
        """`{scene_id: original_room_id}` —— 原作房间下标（寻路用）。

        ★ 与 `_scene_label_map()` **共用一次解析**（缓存写在那边）；这里只保证
          "没读过就先读一次"。读不到 ⇒ `{}`（邻居块随之不产出，不抛）。
        """
        if getattr(self, '_scene_labels', None) is None:
            self._scene_label_map()
        return getattr(self, '_scene_rooms_cache', None) or {}

    def _scene_by_room(self):
        """`{(章 id, 房间下标): scene_id}` —— `_scene_rooms()` 的反查表。"""
        if getattr(self, '_scene_labels', None) is None:
            self._scene_label_map()
        return getattr(self, '_scene_by_room_cache', None) or {}

    def _scene_place_label(self, sid, with_chapter=True):
        """场景 id → 可读标签 `区 · 场景名（章名）`；取不到 ⇒ `''`（**不猜**）。

        ★ 三级回落，每级**只从已有数据里取**：
          ① `_index.json` 的 `name`（Deltarune 有中文名、OneShot 是英文原题）；
          ② 没有名字 ⇒ `npc_life.room_word(sid)`（`rm_steamworks_29` → `steamworks 29`）；
          ③ 连 id 都没有 ⇒ `''`，调用方据此**不产块**（不写"你在某个地方"这种废话）。
        ★ 区名 == 场景名时只留一个：`城堡镇 · 城堡镇（第一章 · 黑暗世界）` 读起来像结巴。
        ★ `with_chapter=False` ⇒ **不拼章名括注**。给活动候选用的：候选可能跨章
          （第113轮l 起），四项各带一遍「（第一章 · 黑暗世界）」纯属噪音，还把
          「那要不去 XXX 家餐厅」里的 XXX 挤没了 —— 跨区域靠**区名前缀**说明在哪儿。
          默认 True ⇒ 位置块（第113轮j）的输出**逐字不变**。
        """
        sid = str(sid or '').strip()
        if not sid:
            return ''
        tail = sid.rsplit('.', 1)[-1]
        info = self._scene_label_map().get(sid) or ('', '', '', False, '')
        ch_name, area_name, name, derived, raw = info
        # ① `name_derived=True` ⇒ 这个名字是我们**推的**（区名 + id 末段），当无名
        if derived:
            name = ''
        # ② 名字其实就是内部 id ⇒ 当无名，交给 ⑤ 用 `room_word` 转成能读的词。
        #    ★ 两条判据缺一不可：
        #      a) 全小写且等于末段（`bullettest` / `room_start`）——
        #         `islower()` 是关键：OneShot 的 `Blue`/`FINALE` 是大写真名字。
        #      b) **`room_word()` 会改动它**（`rm_dalvExit` → `dalvExit`）——
        #         黄魂那 4 个混合大小写的 id 靠 a 判不出来，全量普查才抓到。
        #    ★ 为什么不写 `startswith('rm_')`：那是把字面判断换个字面，
        #      再多一种前缀就又要改。`room_word` 是 id→可读词的唯一出口，
        #      用它的**行为差异**判，它演进时这里自动跟着走。
        elif (name and name == tail
              and (name.islower() or name != npc_life_mod.room_word(name))):
            name = ''
        # ③ 容器名（「全部房间」「未分区（废弃/调试/演示）」）不是地方名
        #    ★ 必须走 `place_container()`：索引里带括注的写法精确匹配不上，
        #      第113轮j 全量普查因此漏判 26 条。
        if npc_life_mod.place_container(area_name):
            area_name = ''
        # ③b 场景名**自己已经带着区名**（`纸牌城堡` + `纸牌城堡·一层`）⇒ 剥掉重复前缀。
        #    ★ 只认**完整前缀**（`startswith`）且剥完必须非空：
        #      模糊包含会把 `原野上` 用区名 `原野` 剥成 `上` —— 地名被截断比重复更糟。
        # ★ 大小写不敏感：英文名常是 `cyber_field_arcade`（小写 id）配区名
        #   `Cyber Field`，`startswith` 区分大小写就剥不掉，于是输出
        #   `Cyber Field · Cyber Field Arcade`。第113轮l 实测（人眼读出来的）。
        if (area_name and name and name.casefold() != area_name.casefold()
                and name.casefold().startswith(area_name.casefold())):
            _rest = name[len(area_name):].lstrip(' ·-—_')
            if _rest:
                name = _rest
        # ④ 区名**自己带**分隔符（`主线 · 家/塔/终局`）⇒ 换一个分隔符接末级名。
        #    ★ 早先这里是「直接不拼名字」，结果 `oneshot.mainline.FINALE` 输出成
        #      「主线 · 家/塔/终局」：重复没了，但真正的末级地名 `FINALE` 也没了 ——
        #      修一条丢一条，模型反而更不知道自己在哪个场景。
        if area_name and name and area_name != name:
            sep = (npc_life_mod.PLACE_JOIN_ALT
                   if npc_life_mod.PLACE_SEP in area_name
                   else npc_life_mod.PLACE_SEP)
            label = area_name + sep + name
        else:
            label = name or area_name
        # ⑤ 兜底：原作房间名（`rm_steamworks_29` → `steamworks 29`）
        if not label:
            label = npc_life_mod.room_word(raw) or npc_life_mod.room_word(sid)
        # ⑥ 英文整形：`town square` ⇒ `Town Square`。
        #    ★ 为什么必须做：活动块早就走 `speakable_en`（`Town Square`），位置块却是
        #      原始小写 `town square` —— 同一份 prompt 两种写法，模型会挑一个照抄。
        #      ★ 放在**拼章名之前**：章名括注是中文（`（第一章 · 黑暗世界）`），
        #      分开做能保证"地名部分"逐字可测。
        #    ★ 幂等：活动候选那一支（`with_chapter=False`）还会再过一次
        #      `place_label` → `speakable_en`；Title Case 幂等、`'s` 有守卫，两遍一样。
        #    ★ 对中文无副作用：`纸牌城堡 · 一层` 逐字不变（`·` 不是词）。
        if label:
            label = npc_life_mod.speakable_en(label, proper=self._place_proper())
        # ④ 章名与位置同名时不加括注（`桌面（桌面）` 像结巴）
        if with_chapter and ch_name and label and ch_name != label:
            return '%s（%s）' % (label, ch_name)
        return label or ch_name

    # ---------------------------------------------------------------- 附近有什么（第113轮n）

    def _room_graph_edges(self):
        """`{章: [edge, ...]}` —— 原作门连接图（懒加载 + 缓存）。读不到 ⇒ `{}`。

        ★ 数据文件的位置**不在这里决定**，交给 `scene_pathfind.room_graph_path()`：
          第105轮 `gen_routes105.patch_room_graph()` 也按那个路径回写，
          这里另开一处就是两个真源（改一处、另一处不跟着动，且不报错）。
        ★ 读不到只 `debug`：邻居块是**增益**，没图就整块不产（退化到第113轮j 的样子），
          绝不因此拖垮对话。
        """
        cached = getattr(self, '_room_edges_cache', None)
        if cached is not None:
            return cached
        edges = {}
        try:
            g = scene_pathfind_mod.load_room_graph()
            if isinstance(g, dict) and g.get('ok'):
                got = g.get('edges_by_chapter')
                if isinstance(got, dict):
                    edges = got
            else:
                _log.debug('房间图不可用（邻居块将不产出）: %s',
                           (g or {}).get('error') if isinstance(g, dict) else g)
        except Exception as e:
            _log.debug('房间图读取异常（邻居块将不产出）: %s', e)
            edges = {}
        self._room_edges_cache = edges
        return edges

    def _npc_place_near(self, sid, limit=3):
        """从他**当前场景**出发、**走一扇门就到**的地方 ⇒ 能说出口的地名。

        ★ 真源 = 原作门连接图。**不是**我们编的"附近"，也**不按坐标算近** ——
          房间坐标是各自的局部系，跨房比距离在原理上不成立（第44轮已证伪）。
        ★★ 名字为什么取**原作房间 id 整形后的英文**（`room_diner` ⇒ `Diner`），
          而不是 `_scene_place_label()`：后者遇到 `name_derived=True` 只吐区名，
          于是 5 个邻居**全叫「家乡」** —— 等于什么都没说。第113轮n 探针实测。
          位置块已经说过区名了，这里要的是"哪一间"。
        ★ 过滤三条：调试/演出区（`PLACE_SKIP_AREA_IDS`）、容器区（`PLACE_FILLER`
          里那些 `unknown` 之类）、空标签；再按名字去重（跨章同名房间只报一次）。
        ★ 任何一步失败 ⇒ `[]`（同 113j：位置块只加不拖）。
        """
        sid = str(sid or '').strip()
        if not sid:
            return []
        try:
            limit = int(limit)
        except (TypeError, ValueError):
            limit = 3
        if limit <= 0:
            return []
        chapter = sid.split('.')[0]
        room = self._scene_rooms().get(sid)
        if not isinstance(room, int):
            return []
        edges = self._room_graph_edges()
        if not edges:
            return []
        by_room = self._scene_by_room()
        labels = self._scene_label_map()
        # 多取几个再筛：调试区 / 容器区 / 空标签都要在下面被剔掉。
        cand = scene_pathfind_mod.neighbor_rooms(
            edges, chapter, room, limit=max(6, limit * 3))
        out, seen = [], set()
        for rid in cand:
            nsid = by_room.get((chapter, rid))
            if not nsid or nsid == sid:
                continue
            parts = nsid.split('.')
            aid = parts[1] if len(parts) >= 3 else ''
            if aid in npc_life_mod.PLACE_SKIP_AREA_IDS:
                continue
            if aid in npc_life_mod.PLACE_FILLER:
                continue
            info = labels.get(nsid) or ('', '', '', False, '')
            area_name, _name, _derived, raw = info[1], info[2], info[3], info[4]
            if npc_life_mod.place_container(area_name):
                continue
            word = npc_life_mod.speakable_en(
                npc_life_mod.room_word(raw or parts[-1]),
                proper=self._place_proper())
            if not word:
                continue
            key = word.casefold()
            if key in seen:
                continue
            seen.add(key)
            out.append(word)
            if len(out) >= limit:
                break
        return out

    # ---------------------------------------------------------------- 活动与去处（第113轮k）

    def _activity_chapter(self, npc_id):
        """他**现在属于哪一章** —— `ch1.castle_town.x` ⇒ `ch1`；判不出 ⇒ `''`。

        ★ 先看当前场景，再看归属地：跨作品角色（`_placement.json` 里 `scene=null`）
          不在任何场景里，但它登记的 `home` 有章。
        ★ 都判不出 ⇒ `''`。★ 第113轮l 起它**不再是阻塞条件**（用户口径
          「可以跨区域哦」）：`''` 只表示"没有同章优先的偏好"，候选照样从全库取，
          但块里会换成"有的不在你这一带"的说法（见 `activity_hint(cross=)`）。
        """
        sid = None
        try:
            sid = self._npc_scene_id()
        except Exception as e:
            _log.debug('当前场景解析失败（继续看归属地）: %s', e)
        if not sid:
            try:
                if self.npc_placement is not None:
                    sid = self.npc_placement.home_of(npc_id)
            except Exception as e:
                _log.debug('归属地解析失败（按无章处理）: %s', e)
        if not isinstance(sid, str) or not sid:
            return ''
        return sid.split('.')[0]

    def _activity_places(self, kind, chapter=''):
        """全库「能 kind 这件事」的地点 ⇒ `[(scene_id, 英文地名), ...]`。

        ★★ 第113轮l 起**跨区域**（用户口径「可以跨区域哦」）：
          原先只在本章找，`ch1` 的 rest / play 一个候选都没有（原作里家乡没有
          公园 / 旅店这类房），模型就永远张不开这个口。现在扫全库，**同章排前面**。
        ★ 四条硬约束（每条都是第113轮k 实测踩出来的）：
          1. **必须剥掉区段名**再匹配：`ch5` 整个区叫 `garden`、房间 id 全是
             `dw_garden_*`，不剥的话 106 间房会全部判成"公园"。
          2. **只认强信号**（房间名 / 剥过前缀的原作名），**不用区名** ——
             否则「这个区叫希望之园」会被读成「每间房都是公园」。
          3. **系统 / 演出 / 调试区一律不算去处**（`PLACE_SKIP_AREA_IDS`）——
             `ch5.system` 是三个调试房，推荐它等于把人送进测试关。
          4. **去重键必须带章**：`(章, 区 id, 中文类型名)`。跨区域后 `ch1` 的
             diner 和 `ch3` 的 diner 是**两家店**，键里不带章会被合成一条，
             跨区域的收益直接归零。
        ★ 缓存只存**章无关**的那一份（按 sid 排好），同章优先在返回时再做 ——
          ⚠️ 不能把"按章排好的列表"塞进 `(kind,)` 键的缓存：第二个章会拿到
          第一个章的排序，跨章调用时表现为"同章优先失效"，而且**不报错**。
        """
        if kind not in npc_life_mod.ACTIVITY_SAY:
            return []
        key = (kind,)
        cache = getattr(self, '_act_places_cache', None)
        if cache is None:
            cache = {}
            self._act_places_cache = cache
        out = cache.get(key)
        if out is None:
            rows = []       # (sid, 标签, 去重键)
            try:
                for sid, info in self._scene_label_map().items():
                    sid_s = str(sid)
                    _ch, _area, _name, _derived, _raw = info
                    parts = sid_s.split('.')
                    area_id = parts[1] if len(parts) >= 3 else ''
                    # ★ 系统 / 演出 / 调试区不是"去处"（位置标签里照旧显示）
                    if area_id in npc_life_mod.PLACE_SKIP_AREA_IDS:
                        continue
                    core = npc_life_mod.room_word(_raw)
                    if not core or core == area_id:
                        # ★ `name_raw` 只存了**区名**（或空）时不能就这么用：
                        #   实测 `ch5.garden.garden_ideal_diner` 的 name_raw = `garden`
                        #   ⇒ 整条候选变成 `Garden`，"哪一家"没了。用 sid 末段兜底。
                        core = npc_life_mod.room_word(sid_s)
                    # ★★ 区名前缀要比**两种写法**：`area_id` 是下划线形态
                    #   （`cyber_field`），而 `core` 来自 `room_word(sid 末段)` ——
                    #   `room_word` 已经把 `_` 转成空格（`cyber field arcade`）。
                    #   只比一种就剥不掉 ⇒ 输出 `Cyber Field · Cyber Field Arcade`。
                    _cut = -1
                    for _ak in (area_id, area_id.replace('_', ' ')):
                        for _sep in (' ', '_'):
                            if _ak and core.startswith(_ak + _sep):
                                _cut = len(_ak) + 1
                                break
                        if _cut > 0:
                            break
                    if _cut > 0:
                        core = core[_cut:]
                    # 强信号文本：剥过前缀 / 区段名的原作名 +（非推导时）场景名
                    text = '%s %s' % (core, '' if _derived else _name)
                    hits = npc_life_mod.place_matches(text, kind)
                    if not hits:
                        continue
                    lbl = self._activity_label(sid_s, core, hits)
                    if not lbl:
                        continue
                    rows.append((sid_s, lbl,
                                 (parts[0], area_id,
                                  npc_life_mod.place_type_name(hits[0]))))
            except Exception as e:
                _log.debug('活动候选筛选失败（按无候选处理）: %s', e)
                rows = []

            rows.sort(key=lambda t: t[0])    # 确定性顺序 ⇒ 同一句话每次同样结果
            out = []
            seen = set()
            for sid_s, lbl, dkey in rows:
                if dkey in seen:
                    continue
                seen.add(dkey)
                out.append((sid_s, lbl))
            # ★ 再按**标签**去一次：`ch1`/`ch2`/`ch3` 的 `hometown.diner` 是同一家店
            #   的不同章节版本，标签一模一样（实测 `ch1 eat` 27 条里 Diner 出现 3 次）。
            #   留着会占满 `limit=4` 的名额，模型看到两个同名项只会犹豫。
            #   去重键 `(章, 区, 类型)` 那一层管的是"不同章的不同店"，这一层管的是
            #   "**给模型看的时候，同名就是同一个地方**"。
            _seen_lbl = set()
            _dedup = []
            for sid_s, lbl in out:
                if lbl in _seen_lbl:
                    continue
                _seen_lbl.add(lbl)
                _dedup.append((sid_s, lbl))
            out = _dedup
            cache[key] = out
        if chapter:
            # 同章优先；`sorted` 稳定 ⇒ 同章内部仍是 sid 序
            return sorted(out, key=lambda p: 0 if p[0].startswith(chapter + '.') else 1)
        return list(out)

    def _activity_label(self, sid, core, hits):
        """活动候选的**能说出口的英文地名**：`Hometown · Diner`（**不带章括注**）。

        ★ 与 `_scene_place_label` 的分工：
          · 它给的是「**你在哪**」—— 只有区名也算够用（模型知道自己在 Hometown）；
          · 这里要的是「**能去哪一家**」—— 必须说出是哪一家（Diner / Cafe /
            Library），否则模型只能答「那要不去 Hometown」，答不出用户要的
            「那要不去 XXX 家餐厅」里那个 XXX。
        ★ 全是英文（第113轮l 用户口径「名字用英文」）：区名取**区 id** 整形
          （`hometown` ⇒ `Hometown`），不取中文区名 —— 中文区名 + 英文店名
          拼在一行，模型念出来是"去家乡 Diner"。
        ★ 细节词优先用**不含中文**的真名（OneShot `Research Station`）；
          Deltarune 的真名是中文（`理想餐厅`），退回原作 id 末段（`diner`）。
          两级都只从已有数据里取，**不编店名**。
        """
        sid = str(sid or '').strip()
        if not sid:
            return ''
        parts = sid.split('.')
        area_id = parts[1] if len(parts) >= 3 else ''
        if area_id in npc_life_mod.PLACE_SKIP_AREA_IDS:
            area_id = ''
        elif area_id in npc_life_mod.PLACE_CONTAINER_IDS:
            # `ut.rooms.*` / `uty.rooms.*`：`rooms` 是我们的**房间容器**，不是地名。
            # 用作品缩写顶替 —— `UT · Water Shop` 说得出"哪部作品的店"，
            # 直接置空只剩 `Water Shop`，跨区域时模型不知道在哪个世界。
            _work = parts[0]
            area_id = (_work.upper()
                       if (len(_work) <= 4 and _work.isalpha()) else _work)
        # 真名那一支借 `_scene_place_label`（它已经处理剥区名前缀 / 剥容器名 /
        # `name_derived`），只是不带章括注；含中文的一律不用（见 docstring）。
        try:
            base = self._scene_place_label(sid, with_chapter=False)
        except Exception as e:
            _log.debug('活动真名解析失败（退回 id 末段）: %s', e)
            base = ''
        detail = base if (base and not npc_life_mod.has_cjk(base)) else ''
        try:
            return npc_life_mod.place_label(
                area_id, detail, core, hits, proper=self._place_proper(),
                names_en=self._place_names_en())
        except Exception as e:
            _log.debug('活动地名拼接失败（退回 id 末段）: %s', e)
            return npc_life_mod.speakable_en(core)

    def _place_proper(self):
        """人名集合（小写）—— `place_label` 判所有格用：`Asgore's Kitchen`。

        ★ 从 `npc_registry` **现取**，不手抄：手抄一份人名表迟早和 96 张卡漂开，
          而这里的用途只是"这个词是不是人名"，判错只影响一个 `'s`。
        ★ 缓存一次（`_place_proper_cache`）：96 个 id × 每次说话都重建不值当。
        """
        names = getattr(self, '_place_proper_cache', None)
        if names is not None:
            return names
        names = set()
        try:
            reg = self.npc_registry
            if reg is not None:
                for nid in reg.ids():
                    seg = str(nid).rsplit('.', 1)[-1].strip().lower()
                    if seg:
                        names.add(seg)
        except Exception as e:
            _log.debug('人名集合构建失败（按空处理）: %s', e)
        self._place_proper_cache = names
        return names

    def _place_names_en(self):
        """中文人名 → 英文名。`托丽尔` ⇒ `Toriel`（用户口径「人名也要改成英文」）。

        ★ 从 `npc_registry` **现取**（`name_cn` / `name` / id 末段），不手抄 ——
          手抄一份 96 人对照表迟早和角色卡漂开，而这里判错只影响地名里的人名。
        ★ 英文名自己也含中文（少数卡 `name` 就是中文）⇒ 退回 id 末段，
          **绝不把中文原样当英文名**塞回 prompt。
        """
        m = getattr(self, '_place_names_en_cache', None)
        if m is not None:
            return m
        m = {}
        try:
            reg = self.npc_registry
            if reg is not None:
                for npc in reg.all():
                    cn = str(getattr(npc, 'name_cn', '') or '').strip()
                    en = str(getattr(npc, 'name', '') or '').strip()
                    if not en or npc_life_mod.has_cjk(en):
                        en = str(getattr(npc, 'id', '') or '').rsplit('.', 1)[-1]
                    if cn and en and not npc_life_mod.has_cjk(en):
                        m[cn] = npc_life_mod.speakable_en(en)
        except Exception as e:
            _log.debug('人名英文化失败（按空处理）: %s', e)
        self._place_names_en_cache = m
        return m

    def _npc_life_blocks(self, npc_id, heard=None):
        """NPC 的「自由生活」三块提示 —— ★ **只加"他此刻能看见的"，不加"他是谁"**。

        ① 【你周围】= 场景特质（用户那句"能对场景有反应"的落地）。
        ② 【此刻这里还有谁】= 在场其他人 + **粗方位**（第86轮 B6 的在场者感知）。
        ③ 【你认识谁】= 熟络到一定程度的**显示名**，带一句"多熟"。

        ★★ **绝不注入**的东西（用户口径「怪物们之间**没有身份标识**说你是哪个世界观的，
          所以那需要自己判断」）：对方的**作品归属 / 版本 / npc id / 人设**——
          `_crossworld.json#identity_blind.not_injected` 已把这条列死。这里只给
          "他叫什么、大概在哪个方位、你跟他熟到什么程度"，**怎么判断来人是谁，是 NPC 自己的事**。
        """
        out = []
        # ---- ⓪ 空间认知（★ 第113轮j）：他得先知道"自己在哪儿" ----
        #   ★ 为什么排在【你周围】之前：位置是**坐标事实**，"这地方什么样"是在它之上
        #     的描述。顺序反了，模型先读到"这里很安静"再读到"你在城堡镇"，
        #     就容易把地点当成形容气氛的词去发挥。
        #   ★ home 走 `npc_placement.home_of()`（登记 home > 回落 scene > None），
        #     与"回家 / 就寝"用的是**同一个出口** ⇒ 不会出现"它以为家在 A、
        #     roam 却把它送回 B"这种同一事实两处算的分叉。
        #   ★ 任何一步失败都只 `debug` 掉：位置块是增益，不该把整句 prompt 拖垮。
        try:
            sid = self._npc_scene_id()
            home_id = None
            try:
                if self.npc_placement is not None:
                    home_id = self.npc_placement.home_of(npc_id)
            except Exception as e:
                _log.debug('归属地解析失败（按无 home 处理）: %s', e)
            here_txt = self._scene_place_label(sid)
            home_txt = self._scene_place_label(home_id)
            # ★ 第113轮n：【你还记得这些地方】接上了 —— 从**原作门连接图**取
            #   1 跳邻居。用户口径「训练一下他们**寻路**的能力」：只给坐标
            #   （在哪 / 归属地）他仍说不出"往那边走能到哪"，这一块补的正是这个。
            #   ★ 失败 ⇒ `[]`，`place_hint` 自己会跳过空 near（不产空块）。
            near_txt = self._npc_place_near(sid)
            if here_txt or home_txt or near_txt:
                ph = npc_life_mod.place_hint(
                    here=here_txt, home=home_txt, near=near_txt,
                    at_home=bool(sid and home_id and sid == home_id))
                if ph:
                    out.append(ph)
        except Exception as e:
            _log.debug('空间认知分片失败（已忽略）: %s', e)
        try:
            traits = npc_life_mod.scene_traits(self._npc_scene_text())
            hint = npc_life_mod.trait_hint(traits)
            if hint:
                out.append(hint)
        except Exception as e:
            _log.debug('场景特质分片失败（已忽略）: %s', e)
        # ---- ② 在场者感知（★ 第86轮；位置真源 = npc_bodies 的屏幕中心）----
        try:
            others = [n for n in self._npc_life_ids() if n != npc_id]
            if others:
                pos = self._npc_relative_positions(npc_id, others)
                ph = npc_life_mod.presence_hint(
                    npc_id, others, positions=pos,
                    label_of=self._npc_display_label)
                if ph:
                    out.append(ph)
        except Exception as e:
            _log.debug('在场者感知分片失败（已忽略）: %s', e)
        try:
            if self.npc_bonds is not None:
                known = self.npc_bonds.known(npc_id)
                if known:
                    names = [self._npc_display_label(nid) for nid in known[:6]]
                    names = [n for n in names if n]
                    if names:
                        out.append('【你认识谁】你已经比较熟的有：' + '、'.join(names)
                                   + '。（熟不熟看相处，不看别的 —— 对方是哪里来的、'
                                     '是哪个版本，你并不知道，也别去猜。）')
        except Exception as e:
            _log.debug('熟络度分片失败（已忽略）: %s', e)
        # ---- ④ 活动与去处（★ 第113轮k）----
        #   ★ 只在**对方刚说了要去干什么**时才产块（`heard`）。这条 prompt 是
        #     每个 NPC 每次都用 —— 无条件加几行等于给所有人改人设。
        #   ★ 没有候选就**不产块**（`activity_hint` 返回空串），绝不写
        #     "附近没什么地方"这种废话。
        if heard:
            try:
                _act, _hit = npc_life_mod.detect_activity(heard)
                if _act:
                    _chap = self._activity_chapter(npc_id)
                    _places = self._activity_places(_act, _chap)
                    # ★ 前 4 条里有不在本章的 ⇒ 要给"有的在别处"的提示语：
                    #   跨区域后还说"你们这儿真有的地方"就是撒谎，模型会当真。
                    _cross = (any(not _s.startswith(_chap + '.')
                                  for _s, _lb in _places[:4]) if _chap
                              else bool(_places))
                    _hint = npc_life_mod.activity_hint(
                        _act, _places, cross=_cross)
                    if _hint:
                        out.append(_hint)
            except Exception as e:
                _log.debug('活动分片失败（已忽略）: %s', e)
        return '\n\n'.join(out)

    def _npc_display_label(self, npc_id):
        """NPC 的**显示名**（中文名优先）。取不到 ⇒ `''`（**不猜、不退回 id**）。

        ★ 为什么**不**退回 id：id 里带着 `ut_` / `ch1.` / 作品前缀，等于把
          "他是哪部作品的"直接泄给模型 —— 正是 `identity_blind.not_injected` 要挡的。
        """
        reg = self.npc_registry
        if reg is None:
            return ''
        try:
            npc = reg.get(npc_id)
        except Exception:
            return ''
        if npc is None:
            return ''
        try:
            return npc_persona_mod.speaker_label(
                getattr(npc, 'name', None), getattr(npc, 'name_cn', None)) or ''
        except Exception:
            return ''

    def _npc_relative_positions(self, npc_id, others):
        """`{other_id: (dx, dy)}` —— 各人**相对 `npc_id`** 的偏移（屏幕坐标）。

        ★ 真源 = `self.npc_bodies[<id>]` 的屏幕中心；拿不到就**跳过那个人**
          （`presence_hint` 在无位置时**不编方位**，而不是猜）。
        ★ 单位是像素、**仅供分档**（`where_of` 会粗化）—— 不给模型精确坐标。
        """
        out = {}
        base = self._npc_body_center(npc_id)
        if base is None:
            return out
        for oid in others:
            c = self._npc_body_center(oid)
            if c is None:
                continue
            out[oid] = (c[0] - base[0], c[1] - base[1])
        return out

    def _npc_body_center(self, npc_id):
        """某个 NPC 身体的**屏幕中心** `(x, y)`；拿不到 ⇒ `None`（不猜）。"""
        bodies = getattr(self, 'npc_bodies', None)
        if not bodies:
            return None
        try:
            b = bodies.get(npc_id)
        except Exception:
            return None
        if b is None:
            return None
        # ★ 第244轮（全量审查 · 中）：`Body` 既没有 `center` 也没有 `rect`（`__slots__`
        #   里没有这两个名字）⇒ 原来两次 getattr 都拿 None、**恒返回 None** ⇒
        #   `_npc_relative_positions` / 生活块【你周围】永远空。改读 `pos()`。
        try:
            fn = getattr(b, 'pos', None)
            v = fn() if callable(fn) else None
            if isinstance(v, (tuple, list)) and len(v) >= 2:
                return (float(v[0]), float(v[1]))
            return (float(b.x), float(b.y))
        except Exception:
            return None

    def _npc_life_tick(self, dt):
        """第73/86轮：NPC「自由生活」每帧推进。→ 本帧真正开了口的 NPC id 列表。

        挂在与 `npc_placement_tick` **同一处**（`update_movement` 的早退分支之前）：
        他们是独立实体，宠物睡着 / 施法 / 躲猫猫时照样该过日子。

        本函数做三件事，**前两件不花一分钱**：

          1. **熟络度**：在场两两之间缓慢上涨（纯算）。★ 涨幅按 dt 折算成"满速 30fps 的
             等价帧数"，所以挂 10fps 还是 30fps 定时器，涨得一样快（不然换定时器就会
             悄悄改变数值 —— 那是"同一份规则被两处算"的另一种模样）。
          2. **纯 NPC 自主开口**：从**内置对话池**取一句（**零模型成本**，用户第49轮口径
             「纯 npc……就用 4~10 句内置对话就好」），记进他自己的记忆，再**传话**给同场
             另一位（带署名）。说过的句子不重复，一圈说完自动开新圈。
          3. **主线 NPC 自主开口（★ 第86轮接入）**：纯 NPC 轮空时才轮到主线；
             走 `npc_speak` 的**同一条 7B 路径**（不是另起一条），完全靠 system 里的
             【你周围】/【此刻这里还有谁】/【你认识谁】做判断 —— **没有硬编码优先级、
             没有固定台词**（用户口径："继续当前话题 / 转向新来的人 / 主动搭话"由模型定）。

        ★★ 让路闸（`_npc_life_gate`）两支**共用**：用户一开口 / 模型忙 / 宠物在施法，
          两支都停手 —— 保证"NPC 闲聊绝不跟用户抢那唯一的模型实例"。
        """
        if not RalseiPet.NPC_LIFE_ENABLED:
            return []
        ids = self._npc_life_ids()
        if len(ids) < npc_life_mod.MIN_TALKERS:
            return []
        # ---- 1) 熟络度：同处一室，缓慢上涨 ----
        if self.npc_bonds is not None:
            try:
                frames = max(0.0, min(float(dt), 0.1)) * 30.0     # 等价 30fps 帧数
            except Exception:
                frames = 0.0
            if frames > 0:
                for k in range(len(ids)):
                    for m in range(k + 1, len(ids)):
                        try:
                            self.npc_bonds.tick(ids[k], ids[m],
                                                amount=npc_life_mod.GAIN_PER_TICK * frames)
                        except Exception:
                            pass
        # ---- 2) 自主开口节拍 ----
        loop = self.npc_life
        if loop is None:
            return []
        # 换场景 ⇒ 重新开一轮（不然 `max_turns` 用完就再也不开口了）。
        try:
            sid = self._npc_scene_id()
        except Exception:
            sid = None
        if getattr(self, '_npc_life_scene', None) != sid:
            self._npc_life_scene = sid
            loop.reset(keep_turns=False)
        try:
            now = time.monotonic()
        except Exception:
            return []
        # ---- 2a) 先给**纯 NPC**机会（零成本）----
        plain = self._npc_plain_ids(ids)
        if len(plain) >= npc_life_mod.MIN_TALKERS:
            speaker = loop.tick(now, plain)
            if speaker is not None:
                return self._npc_life_speak_plain(loop, speaker, ids, now)
        # ---- 2b) 轮到**主线 NPC**（要花模型）★ 第86轮新增 ----
        return self._npc_life_speak_main(loop, ids, now)

    def _npc_life_speak_plain(self, loop, speaker, ids, now):
        """纯 NPC 开口：内置池取一句 + 落记忆 + 传话 + 显示。**零模型成本**。"""
        try:
            lines = self.npc_registry.lines_of(speaker)
        except Exception:
            lines = []
        used = self._npc_line_used.get(speaker)
        text, used_new = npc_life_mod.pick_line(lines, used)
        if not text:
            # 池子空 —— 不该发生（`_npc_plain_ids` 已保证非空），如实解锁并记账
            loop.abort(now)
            return []
        self._npc_line_used[speaker] = used_new
        # ---- 落他自己的记忆（★ `who` 是他自己：这是"他自己说的"，不是用户说的）----
        try:
            if self.npc_memory is not None:
                self.npc_memory.remember(speaker, text, who=speaker)
        except Exception as e:
            _log.debug('NPC %s 自主台词落记忆异常（已忽略）: %s', speaker, e)
        # ---- 传话给同场的另一位（★ 显式、带署名；不违反"一角色一份物理分开"）----
        others = [n for n in ids if n != speaker]
        if others:
            # ★ 第230轮（I3）：**说话时看向对方**（不是一直看着主角）。
            try:
                self._npc_face_pair(speaker, others[0])
            except Exception as e:
                _log.debug('NPC 说话转向异常（已忽略）: %s', e)
        if others and self.npc_memory is not None:
            try:
                npc_life_mod.transmit(self.npc_memory, speaker, others[0])
            except Exception as e:
                _log.debug('传话 %s → %s 异常（已忽略）: %s', speaker, others[0], e)
            if self.npc_bonds is not None:
                try:
                    self.npc_bonds.meet(speaker, others[0])
                except Exception:
                    pass
        # ---- 显示 + 收束 ----
        self._npc_say_line(speaker, text)
        loop.finish(now, speaker)
        return [speaker]

    def _npc_life_speak_main(self, loop, ids, now):
        """主线 NPC 自主开口（第86轮）：走 `npc_speak` 的**同一条 7B 路径**。

        ★★★ 三条纪律（每一条都有对应的回归判据，`check86`）：

          ① **不另起一条生成路径**：句子的产生完全复用 `npc_speak()`（= `@某人` 那条），
             所以"人设护栏 / 历史 / 让路 / 模型闸"全部**同一处生效** ——
             否则就是"同一份规则两处算"。
          ② **失败必解锁 + 反活锁**：任何拒绝（模型不可用 / 人设缺失 / 发起异常）
             都必须 `loop.abort(now)`，否则节拍器会永久卡在 busy（第73轮那条不变量）。
          ③ **发出去了才 `finish`**：`npc_speak` 返回 `False` = **明确拒绝**（它已回调
             `on_reply(None)`）⇒ 不能当成"说过话了"，要 `abort`。

        ★ 节流：主线开口的**间隔**比纯 NPC 长得多（7B 一次 ≈ 秒级到十几秒），
          用 `_npc_main_last` 单独限流，避免"两个主线 NPC 互相刷屏把模型占满"。
        """
        mains = self._npc_main_ids(ids)
        if len(mains) < npc_life_mod.MIN_TALKERS:
            return []
        # ★ 主线专属限流（与纯 NPC 的 min_gap 分开，见 docstring）
        last = getattr(self, '_npc_main_last', 0.0)
        gap = getattr(RalseiPet, 'NPC_MAIN_TALK_GAP', 45.0)
        if last and (now - last) < gap:
            return []
        speaker = loop.tick(now, mains)
        if speaker is None:
            return []
        sent = False
        _text = ''

        def _on_reply(r):
            # ★ 只落"他真的说了什么"这件事 —— 生成失败（None）时**不记空话**。
            nonlocal _text
            if isinstance(r, str) and r.strip():
                _text = r.strip()
                # ★ 第243轮（全量审查 · 高）：模型回复原来只写进局部 `_text` 就再也没
                #   读过 —— 用户屏幕上永远看不到这句（只进了他的记忆）。走 NPC 台词
                #   唯一出口 `_npc_say_line` 显示（与 `_npc_life_speak_plain` 同一条）。
                try:
                    self._npc_say_line(speaker, _text)
                except Exception as e:
                    _log.debug('主线开口显示异常（已忽略）: %s', e)

        try:
            sent = self.npc_speak(speaker, '', _on_reply)
        except Exception as e:
            _log.debug('NPC %s 自主开口发起异常（已忽略）: %s', speaker, e)
            sent = False
        if not sent:
            # 明确拒绝（模型不可用 / 人设缺失…）⇒ **必须解锁**，否则节拍器卡死。
            loop.abort(now)
            return []
        self._npc_main_last = now
        others = [n for n in ids if n != speaker]
        if others:
            # ★ 第230轮（I3）：**说话时看向对方**（不是一直看着主角）。
            try:
                self._npc_face_pair(speaker, others[0])
            except Exception as e:
                _log.debug('NPC 说话转向异常（已忽略）: %s', e)
        # ★ 第243轮：转告（transmit）与结对记账（meet）**已经在 `npc_speak` 里做过一次**
        #   —— 这里原来又调一遍 ⇒ 同一段记忆被复制两次、meet 也 +两次。只留那一处。
        loop.finish(now, speaker)
        return [speaker]

    # ==================================================================
    #  NPC 自主移动（★ 第79轮 · 层2 驻留层接线）
    #  ------------------------------------------------------------------
    #  用户口径（逐字，第77轮）：
    #    「他们生活是生活，我和他们只是朋友，而不是主导人，也就是**不会因为缺少
    #      一个人哪怕是我他们就不生活了**」「**去哪？找谁？干什么？生活规划**这类
    #      的事也是由**各自的 AI 决定**」
    #
    #  ★★★ 为什么必须独立于"场景切换"：
    #    此前 `_npc_seed_bodies()` **只在启动（`:2182`）与切场景（`:2513`）时**被调
    #    ⇒ NPC 是"当前场景的装饰"，**用户不动，世界就冻住** —— 与用户口径正相反。
    #    本函数挂在 30s 节拍上（`NPC_AUTONOMOUS_TICK`），**与宠物位置、场景切换都无关**。
    #
    #  ★ 两个开关各管一半（别混）：
    #    · `NPC_LIFE_ENABLED`   —— 管"他们会不会自己**开口**"（第73轮）；
    #    · `NPC_AUTONOMOUS_MOVE` —— 管"他们会不会自己**挪窝**"（第79轮建；
    #      第80轮**按用户裁决默认 True**）。
    # ==================================================================

    def _npc_roam_tick(self, now=None):
        """推进"自主移动"一节拍（默认 30s）。→ `{'decided', 'expired', 'moved'}`。

        ★★ 三件必须同时成立，缺一不可：
          ① `NPC_AUTONOMOUS_MOVE` 开（第80轮起**默认开**；关 ⇒ 本函数立刻返回，零副作用）；
          ② `npc_roam` 就位（建失败 ⇒ 退化为"全体回站位表"，只记 debug）；
          ③ 距上次推进 ≥ `NPC_AUTONOMOUS_TICK`（生活决策不需要每帧算）。

        ★ 决策**由各自的 AI 定**（L3）：`decide_fn` 把 `npc_intent.decide()` 包一层 ——
          本模块（`npc_roam`）**不 import** `npc_intent`（零依赖纪律），决策是**注入**的。
        ★ 就寝（层3）同理注入 `sleep_fn=self._npc_roam_sleep`（真源
          `npc_intent.choose_sleep_scene`，**取代**旧常量 `BEDTIME_HOME_SCENE`）。
        """
        if not RalseiPet.NPC_AUTONOMOUS_MOVE:
            return {'decided': [], 'expired': [], 'moved': []}
        roam = getattr(self, 'npc_roam', None)
        if roam is None or not roam.enabled:
            return {'decided': [], 'expired': [], 'moved': []}
        if now is None:
            now = time.time()
        try:
            now = float(now)
        except (TypeError, ValueError):
            return {'decided': [], 'expired': [], 'moved': []}
        # ---- 节拍：不到点不推（30s 一次）----
        last = getattr(self, '_npc_roam_last_tick', 0.0) or 0.0
        try:
            if now - float(last) < RalseiPet.NPC_AUTONOMOUS_TICK:
                return {'decided': [], 'expired': [], 'moved': []}
        except (TypeError, ValueError):
            pass
        self._npc_roam_last_tick = now

        book = getattr(self, 'npc_placement', None)
        if book is None:
            return {'decided': [], 'expired': [], 'moved': []}
        # ---- ★ 第216轮 P2：第一拍先清掉"越界驻留"（旧数据里 34 条全是错位场景）----
        try:
            self._npc_roam_clean_stays()
        except Exception as e:
            _log.debug('NPC 越界驻留清洗异常（已忽略）: %s', e)
        try:
            out = npc_roam_mod.step(
                roam, now,
                roster=self._npc_roam_roster(),
                decide_fn=self._npc_roam_decide,
                traits_of=self._npc_roam_traits,
                familiar_of=self._npc_roam_familiar,
                # ★★ 第87轮：这两个 lambda **必须吃两个位置参数** ——
                #    `npc_roam._call()` 的约定是 `fn(npc_id, 默认值)`；
                #    单参 lambda 会 `TypeError` 被静默吞掉 ⇒ 取值恒为 `None`。
                home_of=lambda nid, _d=None: book.home_of(nid),
                # ★ 第216轮 P1：按**该 NPC 自己的门图**逐人算可达（不再共用一个
                #   玩家菜单视角的 reach —— 那会让 34 人全被派去错章）
                reachable_of=self._npc_roam_reachable_for,
                friends_of=self._npc_roam_friends,
                sleep_fn=self._npc_roam_sleep,
            )
        except Exception as e:
            _log.debug('NPC 自主移动推进异常（本节拍跳过）: %s', e)
            return {'decided': [], 'expired': [], 'moved': []}
        # ---- 有人换了地方 ⇒ **必须重建身体**（否则"人到了、画还在旧场景"）----
        moved = out.get('moved') or []
        expired = out.get('expired') or []
        if moved or expired:
            try:
                # ★ 重建的是**当前场景**的身体：驻留变化会改变"当前场景该有谁"。
                self._npc_seed_bodies(self._npc_scene_id())
            except Exception as e:
                _log.debug('自主移动后重建站位异常（已忽略）: %s', e)
            for nid, dest in moved:
                _log.info('NPC %s 自己挪到了 %s', nid, dest)
                # ★ 第232轮（运动成长）：**一次跨场景移动走完** ⇒ 练一笔。
                #   `EXP_MOVE_OK` 常量第165轮就定义了，但全仓零调用（死常量）。
                try:
                    self._motion_note_practice('move_ok', npc_id=nid)
                except Exception as e:
                    _log.debug('运动成长记账异常（已忽略）: %s', e)
        # ---- ★★★ 第81轮（层4 存档）：本拍若真发生变化 ⇒ 把生活档案落盘 ----
        # ★ 只在 `moved`/`expired` **非空**时写：世界没动就没必要写盘
        #   （E 盘是 exFAT，无谓写会磨损；写盘本身还有节流）。
        # ★ 落盘失败**只记 debug**，绝不影响桌宠运行（与 `_ghost_save` 同规）。
        if moved or expired:
            self._npc_plan_save()
        return out

    # ------------------------------------------------------ 层5 差事（§109.5）

    def _npc_errand_world(self, dest_scene):
        """差事目的地属于哪个世界 → `'light'` / `'dark'`（★ 判不出 ⇒ `'dark'`）。

        ★★ 为什么要自己算一份，而不是直接用 `scene_system.world_of_scene()`
        --------------------------------------------------------------
        两者服务**不同的保守侧**，合并会出错：

        · `world_of_scene()` 服务**道具系统**，要回答"是不是回到光世界了" ——
          而"回到光世界"会**把暗世界道具变成垃圾** ⇒ 判不出时必须返回 `None`
          （保守地**不触发**那次销毁）。它的 `'unknown'` 因此是个**显式状态**
          （docstring 原话："未判定是一个显式状态，不是暗世界"）。
        · 本函数服务**门控**，要回答"这个 NPC 能不能去那儿" ——
          判不出时的保守侧是"**不许去**"，不是"当光世界放行"。

        ★ 真正逼出第三条路的只有**迁入章**：`_worlds.json` 把
          `oneshot` / `outertale` / `ut` / `uty` 的**全部**房间标成 `unknown`，
          `meta.unknown_rooms` 的原文理由是「迁入章，明暗判定表未建
          （如实标 unknown，见第77/80轮）」—— 那是**"我们还没判"**，
          **不是**"它们是光世界"。

        口径（本函数即真源）：
          ① `overrides` 命中 ⇒ 用它（`desktop` → `light`）；
          ② `rooms[chapter][room_id]` ∈ {light, dark} ⇒ 用它；
          ③ 其余（`unknown` / 无登记 / 读不到）⇒ **归 `dark`**。

        ★★★ 为什么 ③ 归 `dark` 而不是 `light`（这一条决定用户主用例能不能跑）
        --------------------------------------------------------------------
        · 用户主用例（§109.5 逐字）：「我让 ralsei 去 **oneshot** 里干什么事情，
          **他能去**，干，然后产生结果」⇒ 派 Ralsei 去迁入章**必须能去**。
        · 归 `light` ⇒ `world_gate` 的光世界分支对 Ralsei（纯暗世界居民）
          要求球（`light_needs_bubble`）⇒ **当场封死那个主用例**。
        · 归 `dark` ⇒ 走的正是"**别的**暗世界"那一段，而
          「只有 ralsei 能自由在其他暗世界走」恰是既有口径（`free_dark_roam`）
          ⇒ 与用户口径严丝合缝。
        · 反向也自洽：`ut_*` / `hy_*` / `os_*` 归 `dark` 后，仍然只能
          "回自己作品那侧"（`RoamScope.NON_DARK`），进 Deltarune 暗世界照样被拒。
        """
        cache = self.__dict__.get('_npc_errand_world_cache')
        if cache is None:
            cache = {}
            self._npc_errand_world_cache = cache
        if dest_scene in cache:
            return cache[dest_scene]
        w = self._npc_errand_world_uncached(dest_scene)
        cache[dest_scene] = w
        return w

    @staticmethod
    def _npc_errand_world_uncached(dest_scene):
        """`_npc_errand_world` 的**无缓存**实现。

        ★ 拆出来的理由：缓存包在调用侧，这里**每次真读盘** ⇒ 判据可以直接拿它
          验"到底读到了什么"，不必先污染缓存、也不必猜缓存命中与否。
        """
        if not isinstance(dest_scene, str) or not dest_scene:
            return npc_system_mod.WORLD_DARK
        try:
            worlds = scene_system_mod.load_worlds() or {}
            ov = worlds.get('overrides') or {}
            if dest_scene in ov and ov[dest_scene] in ('light', 'dark'):
                return ov[dest_scene]
            idx = scene_system_mod.load_index() or {}
            entry = (idx.get('scenes') or {}).get(dest_scene)
            if isinstance(entry, dict):
                ch = entry.get('chapter_id')
                rid = entry.get('original_room_id')
                if ch and rid is not None:
                    rec = (worlds.get('rooms') or {}).get(ch)
                    if isinstance(rec, dict):
                        w = rec.get(str(rid))
                        if w in ('light', 'dark'):
                            return w
        except Exception as e:
            _log.debug('差事目的地世界判定失败（按暗世界处理）: %s', e)
        return npc_system_mod.WORLD_DARK

    def _npc_errand_gate(self, npc_id, dest_scene):
        """**差事门控** → `(ok, 说明)`。★ 唯一调用点两处：`assign_errand`（派发时）
        与 `_npc_errand_tick`（每拍压位置之前）。

        用户口径（第114轮，逐字）：
          「**被派不可进入原本不可进入的世界**，比如暗之民不能在没有球的情况下
             进光世界」

        ★★ 判据**只有一份** = `npc_system.world_gate` —— 本函数只负责喂它三样：
          ① 这个 NPC（注册表里没有 ⇒ 直接拒，并说人话）；
          ② 目的地的**世界**（`_npc_errand_world`，口径见那里的 docstring）；
          ③ `carried` = 他此刻**在不在球里**（`_npc_carried_ids`，**只读状态**）。

        ★ 为什么拒绝文案直接用 `g.detail` 而不另写一张"理由码 → 人话"映射表：
          `world_gate` 的每个拒绝分支**已经**产出中文人话
          （如"X 是暗世界居民，脱离暗世界必须被装进球"）⇒ 再映射一次就是
          "同一份规则两处算"，正是本项目最贵的坑（改一处忘一处 ⇒ 两个真相）。
        """
        reg = getattr(self, 'npc_registry', None)
        npc = reg.get(npc_id) if reg is not None else None
        if npc is None:
            return False, '注册表里查不到这个人'
        world = self._npc_errand_world(dest_scene)
        try:
            carried = npc_id in (self._npc_carried_ids() or [])
        except Exception:
            carried = False
        try:
            g = npc_system_mod.world_gate(npc, world, scene_id=dest_scene,
                                          carried=carried)
        except Exception as e:
            _log.debug('差事门控判定异常（按拒处理）: %s', e)
            return False, '门控判定失败'
        if g.ok:
            return True, g.detail or ''
        return False, (g.detail or '他去不了那里')

    def _npc_errand_note(self, npc_id, text):
        """把一句**差事相关的话**落进该 NPC 的记忆（派发被拒 / 中途被拦）。

        ★ 为什么不复用 `_npc_errand_commit`：后者的入参是 `Errand`
          （`done` 那一刻**定格的结果**），而这里要写的是**没有 `Errand`** 的
          那两种情况（派发当场被拒 / 半路作废）。两者都做 `remember + save`，
          但**触发点与数据形状不同** —— 且 `check113 E6` 锁的正是
          `_npc_errand_commit` 体内的 `remember`/`save` 调用，合并会让那条锁失效。
        ★ 与 `_npc_errand_commit` 同规：`MiniMemory` 非线程安全 ⇒ 只在主线程调
          （两个调用点都在主循环里）；失败只记 debug，绝不影响桌宠运行。
        """
        mem = getattr(self, 'npc_memory', None)
        if mem is None or not text:
            return
        try:
            mem.remember(npc_id, '（%s）' % text, who=npc_id)
            mem.save(npc_id)
        except Exception as e:
            _log.debug('差事写记忆失败（已忽略）: %s', e)

    def assign_errand(self, npc_id, dest_scene, what, **kw):
        """派**任意角色**去某场景办一件事（§109.5 要点 3 的**唯一入口**）。

        用户口径（逐字）：
          「我让 ralsei 去 oneshot 里干什么事情，**他能去，干，然后产生结果**，
             甚至**我中途进去的时候也能看到过程**」
          「那个可派 ralsei 做任务那个**只是个例子，任何人都可以**」

        ⇒ ★★ 本函数对 `npc_id` **不做任何白名单**：主角团、OneShot 的路人、
           Undertale 的怪物 —— 谁都能被派。**别**在这里加"只有 Ralsei 能接"。

        参数（`kw` 透传给 `ErrandBoard.assign`）：
          `travel`  在路上多久（秒，默认 90）
          `work`    到了之后办多久（秒，默认 300）
          `result`  自定义结果文本（不给 ⇒ `npc_errand.default_result` 模板）
          `now`     绝对秒（不给 ⇒ `time.time()`）

        ★★ 第155轮：**同一件事再说一遍**（地点与事由都不变）⇒ **原样返回手上那条**
          —— 不覆盖、不重新计时、进度与到达时间**全保留**（"催"不是"重新派"）。
          ⚠️ 这时传进来的 `travel` / `work` / `result` **被忽略**：真要改这些参数，
          先 `cancel_errand()` 叫停再派（"改要求"与"催一句"是两件事）。

        返回 `Errand`；看板没就位 / 参数非法 / 名额满 ⇒ `None`（**只降级不抛**）。
        """
        board = getattr(self, 'npc_errand', None)
        if board is None:
            return None
        # ★★★ 第159轮：**空白名字不算一个人**（第150轮结转的那条）。
        # 为什么在**门控之前**：门控对未知 id 可能给出“去不了” ⇒ 会写一条
        # 「我本来要去 X，但去不了」的**假记忆**（他根本不存在）。
        # 参数就不是人，连问路都不该问；同理不写欠账、不产生档。
        if not isinstance(npc_id, str) or not npc_id \
                or npc_id != npc_id.strip():
            _log.info('派活被拒：npc_id 为空、全是空白、或首尾带空白（%r）', npc_id)
            return None
        if not isinstance(dest_scene, str) or not dest_scene \
                or dest_scene != dest_scene.strip():
            _log.info('派活被拒：目的地为空、全是空白、或首尾带空白（%r）', dest_scene)
            return None
        # ★★★ 第155轮：**「催」不是「重新派」**（用户口径「按照人类的逻辑来就好」）。
        #
        # 改前实测（`probe155` 改前，同一句话再说一遍）：
        #   · `status`：`working` → `traveling` —— **进度清零**，他被打回起点；
        #   · `arrive_at` 90 → 190、`finish_at` 390 → 490 —— **各推迟 100 秒**；
        #   · `working_positions()` 里那条**消失** ⇒ 下一拍 `roam` 就把他从目的地
        #     撤走（用户看到的是"我催了一句，他反倒掉头往回走"）。
        #
        # 人类逻辑：已经在办的人被催一句**不该重新出发** ⇒ 原样返回手上那条
        # （同一个对象、原进度、原到达时间），不覆盖、不重计时。
        #
        # ★ 为什么在**门控之前**：这件事**没有**被重新派出去 ⇒ 不需要新的通行许可。
        #   反例（真会发生的）：他已在目的地干活，这时球被拿走了 ⇒ 门控判他"去不了"，
        #   于是这次"催"会写下「我本来要去 X，但去不了」—— 而他**人就在 X**。
        #   ⇒ 催不问路，只有**新派**才问路。
        # ★ 为什么看板关了就不返旧条：`NPC_ERRAND_ENABLED=False` 的契约是
        #   「`assign_errand()` 恒 `None`」（见类属性那里的注释）。这里若返旧条，
        #   就是"看板不推进"却回报"已派出"，用户会一直等一件永不发生的事。
        _prev = board.active_of(npc_id)
        if getattr(board, 'enabled', False) and _prev is not None \
                and _errand_same_job(_prev, dest_scene, what):
            _log.info('催（不重启）：%s 已经在办「%s」（%s，状态=%s）',
                      npc_id, what, dest_scene, getattr(_prev, 'status', u'?'))
            return _prev
        # ★★★ 第114轮：**派发的当场**就过世界门控。
        #
        # 用户口径（逐字）：「**被派不可进入原本不可进入的世界**，比如暗之民
        # 不能在没有球的情况下进光世界」⇒ 差事**继承**门控，被派不是特权。
        #
        # ★ 为什么放在这里（而不是只放在 `_npc_errand_tick`）：
        #   放这儿 ⇒ 用户在**点头那一刻**就知道"他去不了"，`assign_errand`
        #   当场返回 `None`；只放 tick ⇒ 他会先"上路"，90 秒后才被悄悄拦下，
        #   用户看到的是"他明明答应了我，然后什么都没发生"。
        #   ⚠️ tick 里**仍然要判**（见那里的注释：`carried` 与场景归属会变），
        #   两处调的是**同一个** `_npc_errand_gate` ⇒ 规则只有一份。
        ok, why = self._npc_errand_gate(npc_id, dest_scene)
        if not ok:
            _log.info('差事被门控拒绝：%s → %s（%s）', npc_id, dest_scene, why)
            self._npc_errand_note(npc_id,
                                  '我本来要去 %s，但去不了 —— %s' % (dest_scene, why))
            return None
        now = kw.pop('now', None)
        if now is None:
            now = time.time()
        # ★★★ 第154轮：**改派要留痕** —— 覆盖不是“没发生过”。
        #
        # 用户口径「按照人类的逻辑来就好」：你刚答应去擦柜台，
        # 转头又被叫去别处 ⇒ 人会记得“那件先搁下了”。
        # 而 `ErrandBoard.assign` 对同一人是**覆盖** ⇒ 旧差事从 `_active` 里**消失**，
        # 不进 `done`、不留 `result`、也不会走 `_npc_errand_commit` ⇒ 他**彻底忘了**，
        # 用户过两天问“柜台擦了吗”，他只会汗然。
        #
        # ★ 为什么在**门控之后**：门控拒了 ⇒ 新差事**没派成**，旧的**还在**，
        #   这时写“被派去别处了”就是**假话**（门控那一支已经留了“去不了”）。
        # ★ 为什么**取旧**必须在 `assign` **之前**：覆盖之后旧对象就从 `_active`
        #   消失了，`assign` 只返回**新**的一条 ⇒ 事后再取只能取到 `None`。
        # ★ 第155轮：`_prev` 已在**上面**取过（"催"的判据要用它）⇒ 这里不再取第二次。
        #   两次取会让"哪一份是快照"变成两说（`check154 C2b` 就守"只有一处"）。
        # ★★ 第154轮：**写痕在派成之后**。
        #
        # `assign` 有可能返 `None`（看板被关 / 参数不合法 / 名额满）⇒ 他**根本
        # 没被改派**。先写"又被派去 B 了"就是**假记忆** —— 本轮探针实测：
        # 看板关掉后 `assign` 返 `None`，他的记忆里写着"被派去 ut 了"，
        # 而他实际还在去 oneshot 的路上（用户过两天问起，他会答错地方）。
        # ⇒ 取旧引用**只在之前**（覆盖后 `_active` 里就没了），写痕**挪到之后**。
        #
        # ★ 第155轮：这里**不再**判 `_errand_same_job` —— 同一件事在上面已经
        #   `return _prev` 走掉了。留着就是**第二份判断**（同一条规则两处算），
        #   而且它永远为假：能走到这一行 ⇒ 地点或事由至少变了一样。
        try:
            # ★★★ 第165轮：**跑得快的人早到**。
            # 旅行时长按「run」倍率**反比**缩放（倍率 1.0 ⇒ 正好 90 秒 = 原值），
            # 于是"练过腿的人"办同一件差事会早到 —— 这是 NPC 侧看到的运动能力。
            # ★ 只在调用方**没显式给 travel** 时才注入（不覆盖调用方的意图）。
            if 'travel' not in kw:
                try:
                    _run_eff = float(self._motion_eff(npc_id)['run'])
                    if _run_eff > 0:
                        kw['travel'] = npc_errand_mod.DEFAULT_TRAVEL_SECONDS / _run_eff
                except Exception as _e:           # noqa: BLE001
                    _log.debug('取运动倍率失败（旅行时长按原值）: %s', _e)
            _new = board.assign(now, npc_id, dest_scene, what, **kw)
        except Exception as e:
            _log.debug('派差事失败（已忽略）: %s', e)
            return None
        if _new is not None and _prev is not None:
            _p_dest = getattr(_prev, 'dest_scene', u'') or u'?'
            _p_what = getattr(_prev, 'what', u'') or u''
            _p_txt = (u'办「%s」' % _p_what) if _p_what else u'走一趟'
            _n_txt = (u'办「%s」' % what) if what else u'走一趟'
            _log.info('改派：%s 从 %s（%s）改去 %s（%s）',
                      npc_id, _p_dest, _p_txt, dest_scene, _n_txt)
            # ★★★ 第156轮：**这条痕迹带上全部欠账**，不是只提"上一件"。
            #
            # 人类逻辑：连着被改派三次，人会记得"我本来要擦柜台、收杯子，都没办完，
            # 又被叫去扫地" —— 而不是只记得"刚才手上那件"。
            # ★ 为什么必须写全：痕迹会随记忆窗口（最后 12 条）一起出窗，能留一条是
            #   一条；一条带三件的痕迹 > 三条各带一件（出窗概率小 3 倍）。
            _errand_given_up_add(self, npc_id, _p_dest, _p_what, now=now)
            _items = _errand_given_up_of(self, npc_id, now=now)
            _all_txt = u'、'.join(_errand_item_txt(d, w) for d, w in _items)
            self._npc_errand_note(
                npc_id, u'我本来要%s，还没办完，又被派去 %s %s了'
                        % (_all_txt, dest_scene, _n_txt))
        # ★★★ 第158轮：**派成的那一刻就落盘**。
        #
        # 改前实测（`probe158 --before`，派 A→B→C 之后什么都不做就重启）：
        #   · 在办 **0 条**、欠账 **0 件** —— 三次改派一件都没剩下；
        #   · `assign_errand` 体内**一个落盘调用都没有**，全靠 `_npc_errand_tick`
        #     那处 120 秒节流兜着 ⇒ **"点完就关窗口"/崩溃，人还没出门就当没派过**。
        #
        # 人类逻辑（用户口径「按照人类的逻辑来就好」）：我说"让他去擦柜台"，
        # 这件事**当场就定下了** —— 不该取决于我什么时候关电脑。
        #
        # ★★ 为什么必须 `force=True`：`_npc_errand_save()` 走的是
        #   `NPC_PLAN_SAVE_EVERY`（120s）节流。刚派完的那一拍，上一次落盘
        #   往往就在几十秒内（甚至就是上一次派活）⇒ **节流会把它整条吃掉**，
        #   盘上还是派之前的样子。节流是给"每拍都变"的东西（位置推进）用的，
        #   派活是**低频、且语义上必须落地**的事件。
        # ★ 为什么放在**所有痕迹写完之后**：`_errand_given_up_add` / 改派留痕
        #   都改的是随差事一起存的那份文档 ⇒ 先写痕再落盘，一次写全；
        #   反过来（先落盘再写痕）盘上就少一件，重启后欠账凭空少一条。
        # ★ 催不会走到这里：同一件事再说一遍在上面 `return _prev` 就走了
        #   （第155轮），**没变化就不写盘**。门控拒也不会（那一支 `return None`）。
        if _new is not None:
            # ★★ 第229轮：派完之后试一次**外包**（节流在 `ErrandBoard.outsource` 里）。
            #   成功 ⇒ 活转给接手人，原被派者那条撤掉（`_errand_try_outsource` 里 abort）。
            _out = _errand_try_outsource(self, npc_id, dest_scene, what, now, _new)
            if _out is not None:
                _new = _out
            self._npc_errand_save(force=True)
        return _new

    # ------------------------------------------------ 层5 派发入口（第114轮）

    #: ★ 第114轮：用户嘴里"那个地方" → **场景前缀**。
    #:   ★ 键只有**原作作品名 / 电脑桌面** —— 这是"一切根据原作"的合法演绎，
    #:     **不是台词**。⚠️ 别在这儿塞"苏西家的客厅"这类具体房间名：具体房间
    #:     由 `_index.json`（场景表）决定，两处都写就是"同一件事两个真相"。
    #:   ★ 用**元组**而不是字典：要按长度降序匹配，否则 `oneshot` 会被 `one` 吃掉。
    #:   ⚠️ 短名（`ut` / `niko`）**必须**配词边界匹配（见 `_errand_parse_intent`），
    #:     否则 `but` / `put` / `niko123` 都会被当成地名。
    ERRAND_PLACE_ALIASES = (
        ('one shot', 'oneshot'), ('oneshot', 'oneshot'),
        ('尼科的家', 'oneshot'), ('niko的家', 'oneshot'),
        ('尼科', 'oneshot'), ('niko', 'oneshot'),
        ('undertale', 'ut'), ('传说之下', 'ut'), ('ut', 'ut'),
        ('outertale', 'outertale'), ('域外', 'outertale'),
        ('deltarune', 'ch1'), ('三角符文', 'ch1'),
        ('电脑桌面', 'desktop'), ('desktop', 'desktop'), ('桌面', 'desktop'),
    )

    #: "这句话在不在派活"的**意图信号词** —— 这是判据，不是台词。
    #: ⚠️ 刻意**不含**"要"（"我要吃"会被误判成派活），也**不含**"去"
    #:   （"你去哪了"会被误判成派活）。
    ERRAND_INTENT_VERBS = ('让', '派', '叫', '请', '麻烦')

    #: ★★★ 第152轮：**取消（叫停）信号词** —— 这是判据，不是台词。
    #:
    #: ★★ 为什么非得有这一层（用户口径「**按照人类的逻辑来就好**」）：
    #:   把话说全的人会说「别让苏西去了」—— 这句话里**同时**有角色名（苏西）、
    #:   意图词（让）、甚至地点（“去 oneshot”）⇒ 派活解析会**原样命中**。
    #:   用户想叫停，代码却**又派了一次**（`ErrandBoard.assign` 对同一人是“覆盖”
    #:   ⇒ 表面上无声无息，实际把人**重新上路**了）。
    #:   ⇒ 取消**必须先于**派活判定（见 `handle_errand_command` 里的顺序注释）。
    #:
    #: ★ 两组**不能混**：
    #:   · `_ERRAND_CANCEL_NEEDS_NAME`：这些词单用**太容易撞**日常话
    #:     （「别让人等」「别叫外卖」）⇒ 要求句子里**点名**（或用“他/她”指代）。
    #:   · `_ERRAND_CANCEL_ANY`：这些词本身就带“叫他回来”的指向（「别去了」「回来吧」）。
    #:     ⚠️ `回来了` / `算了` / `取消` 这三个**刻意不收**：「我回来了」是人在说自己，
    #:     「算了不吃了」是常见口语 —— 收了就会**把人凭空叫回来**。
    _ERRAND_CANCEL_NEEDS_NAME = ('别让', '别叫', '别派', '别麻烦',
                                 '叫他回来', '让她回来',
                                 '让他回来', '叫回来')
    _ERRAND_CANCEL_ANY = ('别去了', '别去', '不要去', '不用去了',
                          '不用去', '别办了', '不用办了',
                          '回来吧')

    #: 否定词 —— 同一句里出现就当“这句话在叫停”，**不派活**。
    #: ★ 为什么不做“离意图词多近”的精细判：那要分词，而 `isalnum()` 对 CJK 也 True
    #:   （第147轮的坑）⇒ 宁可整句从严（**漏判无害，误派有害**）。
    #:   代价已登记：「别客气，让苏西去 oneshot吧」也会被当普通聊天。
    ERRAND_NEGATIONS = ('别', '不要', '不用', '不必', '甭')

    def _errand_index(self):
        """`_index.json`（场景表）—— **进程内只读一次**。

        ★ 为什么缓存：`load_index()` 每次都会读盘并展平 2166 行场景登记，
          而派活判据**每说一句话**都会用到 ⇒ 不缓存就是"每句闲聊读一次 JSON"。
        """
        cache = self.__dict__.get('_errand_index_cache')
        if cache is None:
            try:
                cache = scene_system_mod.load_index() or {}
            except Exception as e:
                _log.debug('场景索引读取失败（派活地点解析将退化）: %s', e)
                cache = {}
            self._errand_index_cache = cache
        return cache

    def _errand_reachable(self):
        """当前场景可达的目的地（**复用** `_npc_roam_reachable`，不另算一份）。"""
        try:
            return [s for s in (self._npc_roam_reachable() or ()) if s]
        except Exception:
            return []

    def _errand_scene_in(self, prefix):
        """**某个场景前缀（章 / 作品）具体去哪一间** → `scene_id`（认不出 ⇒ `None`）。

        两条来源，**顺序有意义**：
          ① 当前场景**可达**的目的地 —— 优先用它，因为可达列表就是"门"，
             而**人也是从门走的**（与第109轮「当原作门逐门寻路（禁瞬移）」同源）；
          ② 兜底 = 场景索引里该前缀的**第一间**（`sorted` ⇒ 可复现，
             不依赖 dict 的遍历顺序）。
        """
        for sid in self._errand_reachable():
            if npc_system_mod.scene_chapter(sid) == prefix:
                return sid
        try:
            cands = sorted(s for s in (self._errand_index().get('scenes') or {})
                           if npc_system_mod.scene_chapter(s) == prefix)
        except Exception:
            cands = []
        return cands[0] if cands else None

    def _errand_place_label(self, scene_id):
        """给**人（模型）看**的地点名（`章·区域`）；查不到 ⇒ 原样回 `scene_id`。

        ★ 为什么不直接把 `scene_id` 塞进提示词：`ch1.hometown.town_mid` 对模型
          是个"无关符号"，而「三角符文·家乡」才是它认识的东西 —— 提示词说的
          得是**人话**，否则模型只会照抄那串 id。
        """
        try:
            entry = (self._errand_index().get('scenes') or {}).get(scene_id)
            if isinstance(entry, dict):
                c = entry.get('chapter_name') or entry.get('chapter_id')
                a = entry.get('area_name') or entry.get('area_id')
                if c and a:
                    return '%s·%s' % (c, a)
                if c:
                    return str(c)
        except Exception:
            pass
        return scene_id

    @staticmethod
    def _errand_strip_leads(s):
        """剥掉"帮我 / 帮忙 / 帮 / 去 / 到 / 往"这类**引导词**（最多剥 3 层）。"""
        s = (s or '').strip()
        for _ in range(3):
            before = s
            for lead in ('帮我', '帮忙', '帮', '去', '到', '往'):
                if s.startswith(lead):
                    s = s[len(lead):]
                    break
            s = s.strip().lstrip('，,。.、:：!！?？ ').strip()
            if s == before:
                break
        return s

    @staticmethod
    def _errand_is_negative(low):
        u"""这句话里有没有否定词（已小写）。★ 抽成函数是为了让 `check152` 能直接真跑它。"""
        return any(w in (low or u'') for w in RalseiPet.ERRAND_NEGATIONS)

    def _errand_find_name(self, low, avoid=None):
        u"""在 `low`（已小写）里找**登记过的角色名** → `(别名长, 起点, npc_id)`；没有 ⇒ `None`。

        ★ 三条规则（**派活与取消共用这一份** —— 抽出来就是为了不让两边分叉）：
          ① 最长优先（`rouxls kaard` 不许被 `rouxls` 截断）；
          ② 要求**词边界**（前后不是 ASCII 字母数字 —— `susiex` 不算 `susie`，
             中文天然通过）；
          ③ `avoid=(a, b)` 时**跳过与该区间重叠**的命中（「派 niko 去 niko 家」
             里那个“地点 niko”不算人名）。
        """
        best = None
        for alias, nid in (self._npc_aliases or {}).items():
            if not alias:
                continue
            start = low.find(alias)
            while start >= 0:
                end = start + len(alias)
                if avoid is not None and not (end <= avoid[0] or start >= avoid[1]):
                    start = low.find(alias, start + 1)
                    continue
                b = low[start - 1] if start > 0 else u''
                a = low[end] if end < len(low) else u''
                bad_edge = ((b.isascii() and b.isalnum())
                            or (a.isascii() and a.isalnum()))
                if not bad_edge:
                    cand = (len(alias), start, nid)
                    if (best is None or cand[0] > best[0]
                            or (cand[0] == best[0] and cand[1] < best[1])):
                        best = cand
                start = low.find(alias, start + 1)
        return best

    def _errand_parse_cancel(self, text):
        u"""「别让 X 去了 / 让他回来 / 回来吧」 → `(npc_id, Errand)`；**不该拦 ⇒ `None`**。

        ★ 五步（与派活同一条“**宁可漏判，不可误判**”的纪律）：
          ① 有取消信号词（两组：需点名 / 不需点名）；
          ② 目标**真的有一条在办差事**（`traveling`/`working` 都算；`done` 不算 ——
             已经办完的撤不回来，硬撤只会让“结果”凭空消失）；
          ③ 点名的按点名（`_errand_find_name`，**与派活同一份规则**）；
          ④ 没点名 ⇒ **只在恰好一条在办时**才认（两条以上**不猜**）；
          ⑤ 指名的人没在办 ⇒ 不拦（交给普通对话，别替用户“取消”不存在的事）。
        """
        if not isinstance(text, str) or not text.strip():
            return None
        board = getattr(self, 'npc_errand', None)
        if board is None or not board.enabled:
            return None
        low = text.lower()
        needs_name = False
        hit = None
        for w in RalseiPet._ERRAND_CANCEL_NEEDS_NAME:
            if w in low:
                hit = w
                needs_name = True
                break
        if hit is None:
            for w in RalseiPet._ERRAND_CANCEL_ANY:
                if w in low:
                    hit = w
                    break
        if hit is None:
            return None
        found = self._errand_find_name(low)
        target = found[2] if found is not None else None
        if target is None:
            pronoun = (u'他' in low) or (u'她' in low)
            if needs_name and not pronoun:
                return None
            act = board.by_npc()          # ★ 快照（别边遍历边改）
            if len(act) != 1:
                return None               # 0 条 = 没在办；≥2 条 = 不猜是谁
            target = next(iter(act))
        e = board.active_of(target)
        if e is None:
            return None
        return target, e

    def cancel_errand(self, npc_id, reason=u''):
        u"""★★★ 第152轮：**用户叫停** —— 作废差事并把人还回去（**唯一入口**）。

        用户口径（逐字）：「**按照人类的逻辑来就好**」
        ⇒ 人味逻辑 = 叫停 ⇒ 他**回来** ⇒ 他也记得“我本来要去，被叫回来了”。

        ★★★ 与“办完”的三处不同（**不能混**）：
          ① 不产出 `result`、不进 `board.done`（`abort()` 只弹 `_active`）——
             作废不是结果，别让 `result_of()` 之后返回一句“办完了”；
          ② **必须撤位置覆盖**（`roam.drop`）：`working` 时他的位置被压在目的地，
             不撤 ⇒ 他会一直站在那儿（“叫回来了”却还在外面）；
          ③ 记忆写**未完成**（`_npc_errand_note`），不是 `_npc_errand_commit`。
        """
        board = getattr(self, 'npc_errand', None)
        if board is None or not board.enabled:
            return None
        e = board.active_of(npc_id)
        if e is None:
            return None
        dest = getattr(e, 'dest_scene', u'')
        what = getattr(e, 'what', u'')
        board.abort(npc_id)
        roam = getattr(self, 'npc_roam', None)
        if roam is not None:
            try:
                roam.drop(npc_id)      # ★ 回落静态归属 = 回家
            except Exception as exc:
                _log.debug('撤位置覆盖失败（已忽略）: %s', exc)
        self._npc_errand_note(
            npc_id, u'我本来要去 %s 办「%s」，还没办完就被叫回来了%s'
                    % (dest, what, (u'（%s）' % reason) if reason else u''))
        _log.info('差事被叫停：%s 回来（原本去 %s 办「%s」，作废前=%s）',
                  npc_id, dest, what, getattr(e, 'status', u'?'))
        try:
            self._npc_seed_bodies(self._npc_scene_id())
            self._npc_plan_save()
            # ★★ 第158轮：`force=True` —— 叫停**必须立刻落地**。
            # 改前实测（`probe158 --before` P2）：派活 → 落过一次盘 → 30 秒内叫停
            # → 崩溃重启 ⇒ 在办 **1 条**，**差事复活、人又出门了**。
            # 病根就是这里的 `_npc_errand_save()` 被 120s 节流挡掉：用户明明已经
            # 亲口说"回来吧"，盘上还写着他在外面 —— 重启就是"我说话不算数"。
            # ★ 叫停是低频、用户主动、语义上必须落地的事件 ⇒ 不吃节流。
            self._npc_errand_save(force=True)
        except Exception as exc:
            _log.debug('叫停后落盘/重建失败（已忽略）: %s', exc)
        return e

    def _errand_cancel_ack(self, asker_id, target_id, dest_scene, what):
        u"""把“他回来了”交给模型说。★ 与 `_errand_ack` 同规：**一句台词都不写死**。"""
        if not self._npc_ai_available():
            _log.info('叫停：模型不可用 ⇒ 不发确认语（人已经回来了）')
            return
        who = self.npc_label(target_id) or target_id
        where = self._errand_place_label(dest_scene)
        brief = (u'（系统提示，用户看不到）用户刚把派出去的人**叫回来了**：'
                 u'「%s」本来在「%s」办「%s」，现在中途作废、人已经回来。'
                 u'请用你自己的语气简短地回应用户（一到两句；'
                 u'**不要**提到这条提示，也不要复述本句）。' % (who, where, what))
        speaker = asker_id
        if speaker == 'ralsei' or not self.npc_persona_of(speaker):
            speaker = None
        try:
            self.chat_with_ai(brief,
                              lambda r: self._errand_show_reply(asker_id, r),
                              None, speaker=speaker, remember=False,
                              model=(self._npc_model(asker_id) if speaker else None))
        except Exception as e:
            _log.debug('叫停确认语发起失败（已忽略）: %s', e)

    def _errand_parse_intent(self, text):
        """「让 X 去 Y 办事」→ `(npc_id, scene_id, 事)`；**不是派活 ⇒ `None`**。

        ★ 五步**缺一不可** —— 宁可漏判，不可误判：
          漏判只是"这句话被当普通聊天"（无害）；误判会让一句闲聊变成
          "某人**真的**跑出去了"（有害，而且用户看不出是自己哪句话触发的）。
          ① 句子里有意图词（`ERRAND_INTENT_VERBS`）；
          ② 句子里有一个**登记过的角色名**（`self._npc_aliases`：长的优先，
             且要求**词边界** —— `susiex` 不算 `susie`）；
          ③ 句子里有一个**地点**（`ERRAND_PLACE_ALIASES`，长的优先）；
          ④ 那个角色**不是"正在跟你说话的人"** —— 人类不会派自己出去；
          ⑤ 角色名与地点名**区间不重叠**（否则「派 niko 去 niko 家」会被读成
             「派 niko 去 niko」）。
        """
        if not isinstance(text, str) or not text.strip():
            return None
        low = text.lower()
        if not any(v in low for v in RalseiPet.ERRAND_INTENT_VERBS):
            return None
        # ★★ 第152轮：**否定句一律不派**（「别让苏西去 oneshot」不是派活）。
        #   宁可漏判（这句话被当普通聊天），也不能把“叫停”读成“再派一次”。
        #   ⚠️ 本闸只管“不派”；“真发生取消”走 `handle_errand_command` 里靠前的那一支。
        if RalseiPet._errand_is_negative(low):
            return None
        # ---- ③ 地点（最长优先；并列取靠前）----
        # ★ **必须配词边界**：短名 `ut` / `niko` 不设边界就会命中 `but` / `put`
        #   / `niko123`。判法与角色名同一条（前后不能是 ASCII 字母数字；
        #   中文别名天然通过）。
        ph = []
        for alias, prefix in RalseiPet.ERRAND_PLACE_ALIASES:
            i = low.find(alias)
            while i >= 0:
                j = i + len(alias)
                b = low[i - 1] if i > 0 else ''
                a = low[j] if j < len(low) else ''
                if not ((b.isascii() and b.isalnum())
                        or (a.isascii() and a.isalnum())):
                    ph.append((len(alias), i, prefix))
                    break
                i = low.find(alias, i + 1)
        if not ph:
            return None
        ph.sort(key=lambda t: (-t[0], t[1]))
        alen, pi, prefix = ph[0]
        pspan = (pi, pi + alen)
        # ---- ② 角色名（★ 第152轮抽成 `_errand_find_name`：取消要走**同一份**规则）----
        best = self._errand_find_name(low, avoid=pspan)
        if best is None:
            return None
        target_id = best[2]
        # ---- ④ 不能派自己 ----
        if target_id == (self._npc_talking or 'ralsei'):
            return None
        # ---- 目的地 ----
        dest = self._errand_scene_in(prefix)
        if not dest:
            return None
        # ---- 事（地点之后剩下的那截）----
        what = RalseiPet._errand_strip_leads(text[pspan[1]:])
        if not what:
            what = '去看看'
        return target_id, dest, what

    def handle_errand_command(self, text):
        """★★★ 第114轮：**派发入口** —— 用户说「让 X 去 Y 办事」时走这里。

        返回 `True` = 已识别为派活（并且**已经回应了用户**）；
        `False` = 不是派活 ⇒ 让调用方继续走正常对话（**零行为变化**）。

        ★★ 两条用户口径（逐字）在这里怎么落地
        -------------------------------------
        · 「派发入口这类的我也不懂，**按照人类的逻辑来就好**」
          ⇒ **人类逻辑** = 听到请求 → 答应 → 对方出发 → 回来告诉你结果。
            所以这里只做四件事，各司其职：
              ① **识别** = `_errand_parse_intent`（确定性，不猜）；
              ② **问路** = `_npc_errand_gate`（★ 与 `assign_errand` **同一条门控**）；
              ③ **派**   = `assign_errand()`（层5 的**唯一**入口）；
              ④ **回应** = `_errand_ack`（**交给模型**）。
        · 「**没有硬性对话，用AI自己生成即可**」
          ⇒ ★★ 本方法里**一句给用户看的台词都不写**：代码只保证"识别得对、
            路走得通、派得出去"，**说什么**由模型按发起者的人设生成。
            ⚠️ 唯一的固定文本是**送给模型的系统提示**（不是台词），且
               `remember=False` ⇒ **不进任何人的记忆**。

        ★ 为什么这个入口挂在 `dialogue_ui.send_message` 的**点名之前**：
          「让苏西去…」里可能同时出现别的角色名；先判派活就不会被误当成点名。
        """
        if not RalseiPet.NPC_ERRAND_ENABLED:
            return False
        if getattr(self, 'npc_errand', None) is None:
            return False
        # ★★★ 第152轮：**取消先于派活**（顺序即语义）。
        #   反例（真会发生的）：「别让苏西去 oneshot 了」—— 这句话里有角色名、
        #   有意图词“让”、有地点 ⇒ 派活解析会**原样命中**，用户想叫停却**又派了一次**。
        #   ⇒ 先问“这是不是叫停”；认为是 ⇒ 撤、回应、`return True`（**不往下走**）。
        _cancel = self._errand_parse_cancel(text)
        if _cancel is not None:
            _nid, _err = _cancel
            _asker = self._npc_talking or 'ralsei'
            # ★ 竞态：从"解析到"到"真撤"之间，他可能刚好办完（或被别的路径撤了）。
            #   这时 `cancel_errand` 返 `None` ⇒ **不许冒认**（否则会回一句"他回来了"，
            #   而人其实还在目的地办完事）。交回普通对话，让模型按实际情况说。
            if self.cancel_errand(_nid, reason=u'用户叫停') is None:
                return False
            _log.info('叫停：%s 把 %s 从「%s」叫回来',
                      _asker, _nid, getattr(_err, 'dest_scene', u'?'))
            self._errand_cancel_ack(_asker, _nid,
                                    getattr(_err, 'dest_scene', u''),
                                    getattr(_err, 'what', u''))
            return True
        intent = self._errand_parse_intent(text)
        if intent is None:
            return False
        target_id, dest_scene, what = intent
        asker = self._npc_talking or 'ralsei'
        # ★★ 第154轮：改派的“前一件事”必须在 `assign_errand` **之前**取 ——
        #    覆盖之后旧对象就从 `_active` 消失了（`assign` 只返回新的那条）。
        #    ★ 这份只用来**说话**（告诉模型“原来那件被搁下了”）；
        #      留痕在 `assign_errand` 里做（底层入口不发声，不能依赖调用方）。
        _prev = None
        _bd = getattr(self, 'npc_errand', None)
        if _bd is not None:
            _prev = _bd.active_of(target_id)
        # ② 问路（**与派发同一条门控**：能被派 ≠ 能去）
        ok, why = self._npc_errand_gate(target_id, dest_scene)
        if not ok:
            # ★★★ 第114轮补（**真缺口**，`rec114 B7` 实跑抓到）：**本入口被拒也要留痕**。
            #
            # 为什么必须在这里补一次：本入口走的是"**先问路、后派人**" —— 门控不合格
            # 就**根本不会**调到 `assign_errand`，而"去不了"那句记忆原本只写在
            # `assign_errand` 内部那一支 ⇒ 从**对话层**被拒的人**一个字都不留**：
            # 用户过两天问他"上次让你去的地方怎么样了"，他只会茫然
            # （他压根不记得有过这回事）—— 而"办不成也要留下结果"正是本轮口径。
            #
            # ⚠️ 会不会重复落一条：不会。走到这个分支 ⇒ `assign_errand` **没被调用过**
            #    ⇒ 它内部那支不可能已经落过（两处**互斥**，同一件事只留一条记忆）。
            self._npc_errand_note(target_id,
                                  '我本来要去 %s，但去不了 —— %s' % (dest_scene, why))
        elif self.assign_errand(target_id, dest_scene, what) is None:
            ok = False
            why = '他没能接上这趟差事'
        _log.info('派活：%s 让 %s 去 %s 办「%s」 ⇒ %s',
                  asker, target_id, dest_scene, what,
                  '已派出' if ok else ('去不了（%s）' % why))
        # ④ 回应 —— **完全交给模型**（用发起者的人设）
        self._errand_ack(asker, target_id, dest_scene, what, ok, why,
                         prev=(_prev if ok else None))
        return True

    def _errand_ack(self, asker_id, target_id, dest_scene, what, ok, why,
                    prev=None):
        """让人（模型）自己回应这次派活。★ **台词一个字都不写死**。

        ★ 两条线（Ralsei 与 NPC 走的是**两套 system prompt**）：
          · 发起者是 NPC（登记过 + 装了人设）⇒ `speaker=asker_id`；
          · 否则 ⇒ `speaker=None`（Ralsei 主链路，用 `assets/ralsei_persona.md`）。
            ⚠️ **不能**硬传 `speaker='ralsei'`：`npc_persona_of('ralsei')` 拿不到人设
              （它只在 `assets/npc/persona/` 里找，而 Ralsei 的真源是
              `assets/ralsei_persona.md`）⇒ 那条链路会**拒绝开口**。
              ★ 这是本轮勘察时抓到的一个真陷阱（76 个 persona 文件里没有 ralsei）。
        ★ `remember=False`：这条提示是**协议**，不是"谁说过的话" ⇒ 不进记忆
          （用户的原话早已由各自的链路记下，重复记一次反而会污染上下文）。
        """
        if not self._npc_ai_available():
            _log.info('派活：模型不可用 ⇒ 不发确认语（差事本身照常进行）')
            return
        who = self.npc_label(target_id) or target_id
        where = self._errand_place_label(dest_scene)
        if ok:
            # ★★★ 第155轮：**催**（同一件事再说一遍）与**首次派**说的话不一样。
            #
            # 改前实测（`probe155` 改前）：他已到点、正在办时把同一句话再说一遍
            # ⇒ brief 与第一次**一字不差**（都是 118 字、都写「他已经在路上了」）。
            # 模型照着说就是"好，我让他去了"，用户听到的是"刚出发" ——
            # 而他其实已经在那儿干了一会儿。
            #
            # ★ 为什么读 `prev.status`，而不是让调用方另传一个状态进来：
            #   催**不覆盖** ⇒ `prev` 就是看板里那条**活对象**，它的 `status` 是
            #   当前真值。另传一份 = 同一件事两个真相（第136轮"单一真源"）。
            _same = (prev is not None
                     and _errand_same_job(prev, dest_scene, what))
            if _same:
                _st = getattr(prev, 'status', None)
                if _st == npc_errand_mod.WORKING:
                    _doing = u'他已经到了那里、正在办'
                elif _st == npc_errand_mod.DONE:
                    _doing = u'他其实已经办完了'
                else:
                    _doing = u'他还在去的路上'
                brief = ('（系统提示，用户看不到）用户又把同一件事说了一遍：'
                         '让「%s」去「%s」办「%s」。这件事**他已经在办**（%s），'
                         '这次**没有**重新出发、也没有重新计时。'
                         '请用你自己的语气简短地回应用户（一到两句；'
                         '让他知道这件事没被弄丢、还在办，'
                         '**不要**说得像刚派出去一样；'
                         '**不要**提到这条提示，也不要复述本句）。'
                         % (who, where, what, _doing))
            else:
                brief = ('（系统提示，用户看不到）用户刚才让你派人办事：你已经答应，'
                         '让「%s」去「%s」办「%s」，他已经在路上了。'
                         '请用你自己的语气简短地回应用户（一到两句；'
                         '**不要**提到这条提示，也不要复述本句）。'
                         % (who, where, what))
            # ★ 第154轮：**改派**要告诉他“原来那件被作废了”。
            #   台词一字不写死 —— 只给**事实**，提不提、怎么提由模型定。
            #   ★ 只在 `ok` 分支（真派成了才有“被改派”这回事）。
            # ★ 第155轮：判据从"同一件事就不算改派"换成 `not _same` ——
            #   同一件事已在**上面**那一支说完（催），这一支只负责真改派。
            if prev is not None and not _same:
                _p_dest = getattr(prev, 'dest_scene', u'') or u'?'
                _p_what = getattr(prev, 'what', u'') or u''
                brief += ('（★ 补充事实：他手上原本还有一件事 —— 去「%s」办「%s」，'
                          '已经被这次改派**作废**了。要不要跟用户提、怎么提，'
                          '你自己决定；别提这条提示。）'
                          % (self._errand_place_label(_p_dest),
                             _p_what or u'那一趟'))
        else:
            brief = ('（系统提示，用户看不到）用户刚才让你派人办事：你想让'
                     '「%s」去「%s」办「%s」，但**他去不了**（原因：%s）。'
                     '请用你自己的语气简短地告诉用户这件事（一到两句；'
                     '**不要**提到这条提示，不要复述本句，不要自称系统）。'
                     % (who, where, what, why))
        speaker = asker_id
        if speaker == 'ralsei' or not self.npc_persona_of(speaker):
            speaker = None
        try:
            self.chat_with_ai(brief,
                              lambda r: self._errand_show_reply(asker_id, r),
                              None, speaker=speaker, remember=False,
                              model=(self._npc_model(asker_id) if speaker else None))
        except Exception as e:
            _log.debug('派活确认语发起失败（已忽略）: %s', e)

    def _errand_show_reply(self, asker_id, reply):
        """把模型的回应显示出来 —— **谁答的就显示成谁说的**（不串味）。"""
        if not reply:
            return
        try:
            ui = getattr(self, 'dialogue_ui', None)
            if ui is None:
                return
            ui.add_dialogue(asker_id, reply, 'normal')
            ui.show_dialogue()
        except Exception as e:
            _log.debug('派活回应显示失败（已忽略）: %s', e)

    def _errand_report_ack(self, npc_id, dest_scene, what, result):
        """办完差事 ⇒ 他**回来交差**（把结果说到用户眼前）。★ 台词一个字都不写死。

        ★★★ 为什么必须补这一步（第153轮的真缺口）：
          `_npc_errand_commit` 只把结果写进**他自己**的记忆
          （`npc_memory`），而 `board.result_of()` / `board.take_results()`
          在整个仓库里**零调用** ⇒ 结果对用户**完全不可见**：
          他“办完了”，用户永远等不到一句交代。
          用户口径「他能去，干，然后**产生结果**」——
          **结果要回到人的眼前才算结果**。

        ★ 与 `_errand_ack` / `_errand_cancel_ack` **同规**（同一条显示通道
          `_errand_show_reply`）。★ 为什么**不用** `npc_speak()`：
          它的入参是“**对方说的那句话**”（会以 `who='player'` 记进他的记忆），
          **没有“系统提示”通道** ⇒ 把 brief 塞进去会被当成玩家发言污染记忆。
          而交差的核心恰恰是“**带着结果说**” ⇒ 只能走 `chat_with_ai(brief, ...)`。

        ★ `remember=False`：结果已由 `_npc_errand_commit` 记进他的记忆了，
          这句只是“说给用户听”的措辞 ⇒ 再记一次就是同一件事两条。

        ★★ 说话人**只能是办事的那个人**：
          · `ralsei` ⇒ `speaker=None`（主链路，用 `assets/ralsei_persona.md`）；
          · 别的 NPC ⇒ 必须有人设，**没有就不开口** —— 这里**不许**像
            `_errand_ack` 那样回落成 Ralsei：那等于让 Ralsei 用第一人称替别人汇报
            （「我办完了」出现在 Ralsei 嘴里 = 串味，比沉默坏得多）。
        """
        txt = (result or u'').strip()
        if not txt:
            return                      # 没结果 ⇒ 没得交差（不给“办完了”这种空话）
        if not self._npc_ai_available():
            _log.info('交差：模型不可用 ⇒ 这句不说了（结果已进他记忆）')
            return
        speaker = None if npc_id == 'ralsei' else npc_id
        if speaker is not None and not self.npc_persona_of(speaker):
            _log.info('交差：%s 没装人设 ⇒ 不开口（不许借 Ralsei 的口气替他汇报）',
                      npc_id)
            return
        who = self.npc_label(npc_id) or npc_id
        where = self._errand_place_label(dest_scene)
        here = self._errand_place_label(self._npc_scene_id()) or u'桌面'
        # ★ `_npc_scene_id()` 取不到就是 `None`（它明确"不编一个"）⇒ 直接塞进
        #   `%s` 会让提示词出现「用户此刻在「None」」，模型只能瞎猜。
        #   这里补一个**人话兜底**：桌面本来就是"没有具体场景"时的那个地方。
        brief = ('（系统提示，用户看不到）你刚刚被派去「%s」办「%s」，'
                 '**已经办完了**，结果是：%s\n'
                 '你现在已经回来了；用户此刻在「%s」。\n'
                 '请用你自己的语气，简短地跟用户交代一句'
                 '（一到两句，把结果说清楚；'
                 '如果用户并不在你刚才去过的地方，'
                 '就不用说“回来了”这种话）。'
                 '**不要**提到这条提示，也不要复述本句。'
                 % (where, what, txt, here))
        try:
            self.chat_with_ai(brief,
                              lambda r: self._errand_show_reply(npc_id, r),
                              None, speaker=speaker, remember=False,
                              model=(self._npc_model(npc_id) if speaker else None))
        except Exception as e:
            _log.debug('交差语发起失败（已忽略）: %s', e)

    def _npc_errand_tick(self, now=None):
        """推进差事一节拍。→ `{'arrived': [...], 'finished': [...]}`。

        ★★ **必须排在 `_npc_roam_tick()` 之后**（同一拍内）—— **顺序即优先级**：
          被派出的人**压过**自发挪窝（本函数用 `roam.put()` 覆盖 roam 本拍的决定）。

        ★ 三件必须同时成立：① `NPC_ERRAND_ENABLED` 开；② 看板就位且 `enabled`；
          ③ `npc_roam` 就位（差事"落地"的方式就是写驻留表）。

        ★★ 与显示**彻底解耦**（§109.5 要点 1/2）：本函数**只改 NPC 自己的位置**，
          绝不切场景显示 —— 显示切换的唯一驱动仍是灵魂/用户操作。
          所以"我（灵魂）不动 ⇒ 桌面显示不变"，但我**切进**他所在场景就能看到他
          （`_npc_seed_bodies` 按驻留表把他画在那里）。
        """
        if not RalseiPet.NPC_ERRAND_ENABLED:
            return {'arrived': [], 'finished': []}
        board = getattr(self, 'npc_errand', None)
        roam = getattr(self, 'npc_roam', None)
        if board is None or roam is None or not board.enabled:
            return {'arrived': [], 'finished': []}
        if now is None:
            now = time.time()
        try:
            now = float(now)
        except (TypeError, ValueError):
            return {'arrived': [], 'finished': []}
        try:
            out = board.step(now)
            touched = False
            # ① 在办的人 ⇒ **压在目的地上**。★ 每拍都压（而不是只在 `arrived` 那拍）：
            #    因为 `_npc_roam_tick` 可能刚把他摇去别处 —— 被派出的人**优先**。
            #
            # ★★★ 第114轮：压位置**之前**先过**世界门控**（用户口径「被派不可
            #   进入原本不可进入的世界」）。★ 为什么**每拍**都重判、而不是
            #   派发时判一次就够 —— 出发时合法的两件事都会中途变：
            #     · `carried`（在不在球里）：用户把球摘了 ⇒ 原来能去的现在不能；
            #     · 他自己的场景归属：重建身体 / 别的差事都可能把他重新安置。
            #   两处（派发 + 这里）调的是**同一个** `_npc_errand_gate` ⇒ 规则只有一份。
            dropped = []
            for nid, dest in board.working_positions():
                _ok, _why = self._npc_errand_gate(nid, dest)
                if not _ok:
                    # ★ **作废**这条差事，而不是"这一拍先跳过"：留在表里的话，
                    #   `working_positions()` 会**每拍**把他压向一个进不去的场景
                    #   ⇒ 他永远回不了家，也不再参与自主生活。
                    board.abort(nid)
                    dropped.append((nid, dest, _why))
                    continue
                cur = roam.get(nid)
                if cur is not None and getattr(cur, 'scene', None) == dest:
                    continue          # 已经压在目的地 ⇒ 不重复写（省盘、省无谓事件）
                _e = board.working_of(nid)
                roam.put(nid, dest, now,
                         reason=(_e.reason() if _e is not None else 'errand'))
                touched = True
            # ①·5 被门控拦下的 ⇒ 落一句「去不了」。
            #   ★ 「办不成」也是一种结果 —— 用户口径要的是"产生结果"，
            #     而"他去不了"正是这件事的结果；静默丢弃会让他"好像没这回事"。
            for nid, dest, _why in dropped:
                _log.info('差事中途被门控拦下：%s → %s（%s）', nid, dest, _why)
                # ★ 第244轮（全量审查 · 中）：作废也要**撤位置覆盖**（同 finished /
                #   cancel 两条路）—— 原来漏了 `roam.drop` ⇒ 他被钉在去不了的场景里
                #   直到驻留到期（默认 180s），"人在错场景"持续可见。
                try:
                    roam.drop(nid)
                except Exception as e:                   # noqa: BLE001
                    _log.debug('差事作废撤位置覆盖异常（已忽略）: %s', e)
                self._npc_errand_note(
                    nid, '我本来要去 %s，但去不了 —— %s' % (dest, _why))
                touched = True
            # ② 办完的 ⇒ **撤覆盖**（回落静态归属 = 回家）+ 结果落进他的记忆
            #    + **交差**（★★ 第153轮：结果只写进他**自己**的记忆
            #    ⇒ 用户永远听不到一句交代）。
            #    ★ 顺序定死：先回家（`drop`）→ 再记住（`commit`）→ 最后开口（`report`）。
            #      反了就是“话先到了、人还在外头、他自己还没记住”。
            for nid, err in (out.get('finished') or ()):
                roam.drop(nid)
                touched = True
                self._npc_errand_commit(nid, err)
                self._errand_report_ack(nid, getattr(err, 'dest_scene', u''),
                                        getattr(err, 'what', u''),
                                        getattr(err, 'result', u''))
                # ★ 第229轮：外包闭环 —— 接手人办完了，给**外包者**记一条
                #   （他托出去的事有回音了；不然他只知道"我交出去了"）。
                _by = getattr(err, 'delegated_by', u'') or u''
                if _by:
                    _who = self.npc_label(nid) or nid
                    _w = getattr(err, 'what', u'') or u''
                    self._npc_errand_note(
                        _by, (u'%s 帮我把「%s」办完了' % (_who, _w)) if _w
                        else (u'%s 帮我把那件事办完了' % _who))
            if touched:
                # ★ 位置变了 ⇒ 重建**当前场景**的身体（否则"人到了、画还在旧场景"）。
                self._npc_seed_bodies(self._npc_scene_id())
                self._npc_plan_save()
                # ★★ 第114轮：差事也落盘（自己的档 = `npc_errands.json`）。
                #    与生活档案分开两本的理由见 `npc_errand.FILENAME` 的注释。
                #
                # ★★★ 第158轮：**分两种变化**，别一律吃节流。
                #   · 结构性（`dropped` 被门控作废 / `finished` 办完）⇒ 状态**真变了**
                #     ⇒ `force=True` 立刻写。改前实测：办完那一拍落盘被节流挡住，
                #     一崩溃盘上写着他"还在外面办" ⇒ 重启后**他又出门一次**，
                #     同一件事办两遍、结果再报一遍。
                #   · 只是把他**压在目的地**（`roam.put`）⇒ 每拍都可能发生、量还大
                #     ⇒ **保持节流**（有 `_npc_plan_save` 与下一拍兜着，丢了也只是
                #     位置回退一格，不会凭空多出一件事或一句话）。
                # ★ 判据 `_structural` 只认这两件事，**不认 `touched`**
                #   —— 后者含"压位置"，写成 `force=touched` 就等于每拍写盘。
                _structural = bool(dropped) or bool(out.get('finished'))
                self._npc_errand_save(force=_structural)
        except Exception as e:
            _log.debug('差事推进异常（本节拍跳过）: %s', e)
            return {'arrived': [], 'finished': []}
        return out

    def _npc_errand_commit(self, npc_id, err):
        """办完一件事 ⇒ 把**结果**落进他的记忆（§109.5「我下次进场能观察到」）。

        ★ `MiniMemory` **非线程安全** ⇒ 只在主线程调（本函数只被 `_npc_errand_tick`
          调用，而它跑在主循环里）。
        ★ 落失败**只记 debug**，绝不影响桌宠运行（与 `_ghost_save` / `_npc_plan_save` 同规）。
        """
        mem = getattr(self, 'npc_memory', None)
        if mem is None:
            # ★ 第165轮：记忆不可用也要给经验 —— 腿是真跑过的，
            #   "记得结果"和"练到腿"是两件事。这条早退原本直接 `return`，
            #   记账若只写在下面的 finally 里就会被它吃掉。
            self._motion_note_practice('errand', npc_id=npc_id)
            return
        try:
            txt = getattr(err, 'result', '') or ''
            if not txt:
                return
            mem.remember(npc_id, '（%s）' % txt, who=npc_id)
            mem.save(npc_id)
        except Exception as e:
            _log.debug('差事结果写记忆失败（已忽略）: %s', e)
        finally:
            # ★★ 第165轮：办完一件差事 = 跑了一趟腿 = 练了一次（NPC 侧的运动能力来源）。
            #   放在 `finally`：记忆写失败也要给 —— 腿是真跑过的。
            #   ★ 这条**不改变**任何既有行为（`_motion_note_practice` 只写经验与落盘），
            #     而且经验 0 时倍率仍是 1.0 ⇒ 对差事链的时序零影响。
            self._motion_note_practice('errand', npc_id=npc_id)

    # ---------------------------------------------------------------- 层4 存档
    def _npc_plan_file(self):
        """生活档案的落盘路径（`data_store` 唯一入口；取不到 ⇒ `None` = 退内存态）。

        ⚠️ 与 `_make_relationship()` / `_ghost_state_path()` 同一条纪律：
          **不在底层模块里 import data_store**（初始化环，本项目栽过 4 次），
          路径一律由**调用方注入**，这里只当那个调用方。
        """
        try:
            import data_store
            return data_store.app_file(npc_plan_store_mod.FILENAME)
        except Exception as e:
            _log.debug('生活档案落盘路径不可用（退内存态）: %s', e)
            return None

    def _npc_plan_save(self, force=False):
        """把生活档案（驻留表 + 每人规划）写回盘。→ `bool`。**绝不抛**。

        ★ 节流：默认 `NPC_PLAN_SAVE_EVERY` 秒内最多写一次（`force=True` 绕过）
          —— 与 `_ghost_save` 同一形状，避免"每拍都写盘"。
        ★ `Book.to_dict()` 已对 `history` 做二次兜底（`MAX_HISTORY`），
          不会因为外部塞进来一本超大的书把 E 盘写爆。
        """
        book = getattr(self, 'npc_plan_book', None)
        path = getattr(self, '_npc_plan_path', None)
        if book is None or not path:
            return False
        now = time.time()
        last = getattr(self, '_npc_plan_last_save', 0.0) or 0.0
        if not force and (now - last) < RalseiPet.NPC_PLAN_SAVE_EVERY:
            return False
        # ★ 落盘前**把当前 `roam` 同步进书**：`_npc_roam_tick` 推的是 `self.npc_roam`，
        #   书里那份可能还是启动时灌进去的 ⇒ 不同步就会"改了世界却存了旧的"。
        roam = getattr(self, 'npc_roam', None)
        if roam is not None:
            book.roam = roam
        try:
            ok = bool(npc_plan_store_mod.save(path, book))
        except Exception as e:
            _log.debug('生活档案落盘失败（已忽略）: %s', e)
            ok = False
        if ok:
            self._npc_plan_last_save = now
        return ok

    # ------------------------------------------------ 层5 差事落盘（第114轮）

    def _npc_errand_file(self):
        """差事落盘路径（`data_store` 唯一入口；取不到 ⇒ `None` = 退内存态）。

        ⚠️ 与 `_npc_plan_file()` / `_ghost_state_path()` 同一条纪律：
          **不在底层模块里 import data_store**（初始化环，本项目栽过 4 次），
          路径一律由**调用方注入**，这里只当那个调用方。

        ★ 文件名真源 = `npc_errand.FILENAME`（`'npc_errands.json'`）。
        ★★ 为什么**不与生活档案（`npc_life.json`）合用一本**：见那个常量的注释 ——
          `npc_plan_store.Book` 的顶层形状被 `check81 D4~D7` 四条断言锁死，且
          `Book.from_dict` 只认 `schema_version == 1` ⇒ 往里加键会让**老档案整本
          被判版本不符**（丢的是驻留表与"昨晚睡哪"，代价远大于差事本身）。
        """
        try:
            import data_store
            return data_store.app_file(npc_errand_mod.FILENAME)
        except Exception as e:
            _log.debug('差事落盘路径不可用（退内存态）: %s', e)
            return None

    def _npc_errand_load(self):
        """启动时把差事读回来 → `ErrandBoard`（读不到 / 读坏 ⇒ `None` = 退空看板）。

        ★ 读法照 `_ghost_load()`：标准库 `io` / `json` 在**函数内** import
          （`main` 顶层没有 `json`，这是本文件既有惯例）。
        ★ `ErrandBoard.from_dict` 自己保证"坏数据**不半成品还原**"
          （缺 `start` / `arrive_at` / `finish_at` 任一 ⇒ 丢那一条）——
          宁可少一条"出门"，也不要"某人被永远压在某个场景上回不了家"。
        ★★ 第157轮：**欠账也在这本档里**（`given_up` 键，由 `_ErrandDoc` 写下去）。
          这里先把它读回 `self._errand_given_up`，再照旧建看板 ——
          `ErrandBoard.from_dict` 会**忽略**这个键（它只取 enabled/active/done）
          ⇒ 机制层不用认识"欠账"，老档没有这个键也只是空账。
        """
        path = self._npc_errand_file()
        self._npc_errand_path = path
        if not path:
            return None
        try:
            import io
            import json
            import os
            if not os.path.isfile(path):
                return None
            with io.open(path, encoding='utf-8') as fh:
                raw = json.load(fh)
        except Exception as e:
            _log.debug('差事读盘失败（退空看板）: %s', e)
            return None
        # ★★ 第157轮：欠账先读回（读坏 ⇒ 只丢欠账，看板照建 —— 两件事的容错**分开**）。
        if isinstance(raw, dict):
            try:
                _n_back = _errand_given_up_restore(self, raw.get('given_up'))
                if _n_back:
                    _log.info('欠账读回：%d 件', _n_back)
            except Exception as e:
                _log.debug('欠账读回失败（已忽略）: %s', e)
        try:
            return npc_errand_mod.ErrandBoard.from_dict(raw)
        except Exception as e:
            _log.debug('差事档结构不符（退空看板）: %s', e)
            return None

    def _npc_errand_save(self, force=False):
        """把差事看板写回盘 → `bool`。**绝不抛**（与 `_ghost_save` / `_npc_plan_save` 同规）。

        ★ 节流共用 `NPC_PLAN_SAVE_EVERY`（120s）：两者都是"世界**真**变了才值得
          写一次"的同类事件，不为它另立常量（少一处可调的重复真源）。
        ★ 写**复用** `npc_plan_store.save()` —— 它只要求对方有 `to_dict()`，而
          `ErrandBoard.to_dict()` 正好满足（`{enabled, active, done}`），
          且它自带原子写（`.tmp` + `os.replace`）。
        ★★ 第157轮：写下去的是 `_ErrandDoc(board, 欠账dump)` —— 形状仍然是
          `{enabled, active, done}`，**多一个 `given_up` 键**。为什么加在宿主侧、
          不加进 `ErrandBoard.to_dict()`：机制层不该认识"欠账"（第156轮定的边界）。
        ⚠️ 读**不能**复用 `npc_plan_store.load()`：那条路走 `Book.from_dict`，
           它只认 `schema_version == 1` ⇒ 会把差事档判成"版本不符"、返回空书。
        """
        board = getattr(self, 'npc_errand', None)
        path = getattr(self, '_npc_errand_path', None)
        if board is None or not path:
            return False
        now = time.time()
        last = getattr(self, '_npc_errand_last_save', 0.0) or 0.0
        if not force and (now - last) < RalseiPet.NPC_PLAN_SAVE_EVERY:
            return False
        try:
            ok = bool(npc_plan_store_mod.save(
                path, _ErrandDoc(board, _errand_given_up_dump(self, now=now))))
        except Exception as e:
            _log.debug('差事落盘失败（已忽略）: %s', e)
            ok = False
        if ok:
            self._npc_errand_last_save = now
        return ok

    def _npc_errand_demo(self):
        """按 `NPC_ERRAND_DEMO` 派一条**示范差事**（默认不派；只当种子用）。

        返回派出的 `Errand`；没派（没配置 / 看板没就位 / 看板非空 / 被门控拒）⇒ `None`。

        ★ 三条纪律（与类属性那里的注释同源，这里是实现侧的写法）：
          ① **走 `assign_errand()`** —— 示范差事也要过门控，不给自己开后门；
          ② **只在看板为空时派** —— 种子语义，不覆盖上次没办完的那条；
          ③ **异常只记 debug** —— 示范差事失败绝不许影响桌宠启动。
        """
        spec = getattr(RalseiPet, 'NPC_ERRAND_DEMO', None)
        if not spec:
            return None
        board = getattr(self, 'npc_errand', None)
        if board is None or not board.enabled or len(board):
            return None
        try:
            npc_id, dest_scene, what = spec
        except (TypeError, ValueError):
            _log.warning('示范差事配置不合法（要 (npc_id, dest_scene, what) 三元组）：%r', spec)
            return None
        try:
            e = self.assign_errand(npc_id, dest_scene, what)
        except Exception as exc:
            _log.debug('示范差事派出失败（已忽略）: %s', exc)
            return None
        if e is None:
            _log.info('示范差事没派出去：%s → %s（多半是门控不许，见他记忆里那条）',
                      npc_id, dest_scene)
        else:
            _log.info('示范差事已派出：%s → %s 办「%s」（%d 秒到 / %d 秒办完）',
                      npc_id, dest_scene, what,
                      int(e.arrive_at - e.start), int(e.finish_at - e.arrive_at))
        return e

    def _npc_roam_roster(self):
        """**自主移动**的候选池 —— 只有"在某个场景里有站位"的人。

        ★★★ 第87轮：为什么需要这一层过滤（否则会出真 bug）
        ---------------------------------------------------
        第87轮给 50 个跨作品 NPC（`ut_*` / `hy_*` / `os_*`）在 `_placement.json`
        里补了 `home`。他们的 `scene` 是 `None` —— **他们不在 Deltarune 的任何房间里、
        也不在桌面露面**，登记条目只为携带"家"这一列。

        但 `npc_roam.step(roster=...)` 的语义是"**这些人都参与逐人决策**"：
        它会挨个问 `decide()`「现在出不出门、去哪」。而 `_npc_roam_reachable()`
        返回的是**当前场景**的可达目的地（与具体是谁无关）—— 只要 `reach` 非空
        （桌面有门、房间里也有门），这 50 人就会被派去 `wander` 到某个
        Deltarune 场景 ⇒ **一群"根本不在这个世界"的人开始在世界里游荡**。

        ⚠️ 而且这个 bug **不会报错**：`state.put()` 只是往驻留表里写一行，
        唯一可见的后果是"某天你打开某个房间，那里站着一个原作出处不明的 NPC"。

        ★ 判据为什么取"`scene` 非空"而不是"`home` 空"：
          `scene` 正是 `_npc_scene_roster()`（房间站位）用的那**同一个字段**
          （`book.scene_of(nid)`）⇒ 两处**同一条规则**（"没人站的地方就没有这个人"），
          不引入第二套判据。用 `home` 判就成了"同一份规则两处算"。
        ★ 用 `home_of()` 而不是 `scene_of()` 会让 `go_home` 的目标**和候选池**脱钩：
          `home_of` 对旧 34 条是回落到 `scene`（等价），对跨作品串则给出非空值
          ⇒ 会把不该进池的人放进池（就是上面那个 bug）。
        """
        book = getattr(self, 'npc_placement', None)
        if book is None:
            return []
        out = []
        for nid in book.ids():
            if book.scene_of(nid):
                out.append(nid)
        return out

    def _npc_roam_reachable(self):
        """他"能去哪"—— **单一真源** = `scene_controller.reachable_destinations()`。

        ★ 为什么不当场重算一份：可达性本来就由门/寻路决定，那边已有唯一实现
          （第76轮 R0 建的）；这里再算一份就是"同一份规则两处算"。
        """
        sc = getattr(self, 'scene', None)
        if sc is None or not hasattr(sc, 'reachable_destinations'):
            return []
        try:
            return [d.get('scene_id') for d in sc.reachable_destinations(limit=64)
                    if isinstance(d, dict) and d.get('scene_id')]
        except Exception:
            return []

    def _npc_roam_route_graph(self):
        """NPC **门图**邻接表 `{when_scene: set(to)}`（同章有向边；桌面/跨章边剔除）。

        ★ 第216轮：用户口径（记忆 §109.2 逐字）「当作原作门一样**逐门寻路**」
          + §117「**无门 = 不可达**」⇒ 可达性只能走 `_routes.json` 里真实登记的
          门边（`when_scene → to`），不是"同一章里的都算到得了"。
        ★ 数据只读一次并缓存在宿主（路由表是静态资源）；`ok=False` ⇒ 空图（不猜）。
        ★ 同章判据 = 场景 id 的章前缀相等（`ch2.xxx` → `ch2`）；跨章边只有
          desktop 的 4 条，已在下面剔除 ⇒ 其余 `src/dst` 必为同章。
        """
        cache = self.__dict__.get('_npc_roam_adj_cache')
        if cache is not None:
            return cache
        adj = {}
        try:
            routes = None
            sc = getattr(self, 'scene', None)
            if sc is not None and hasattr(sc, 'load_routes'):
                try:
                    sc.load_routes()
                except Exception:
                    pass
                routes = self.__dict__.get('_scene_routes')
            if not (isinstance(routes, dict) and routes.get('ok')):
                import scene_routing
                routes = scene_routing.load_routes()
            for r in (routes or {}).get('routes') or ():
                if not isinstance(r, dict):
                    continue
                src = r.get('when_scene')
                dst = r.get('to')
                if not (isinstance(src, str) and src and isinstance(dst, str) and dst):
                    continue
                if src == npc_system_mod.DESKTOP_SCENE or dst == npc_system_mod.DESKTOP_SCENE:
                    continue
                if src.split('.')[0] != dst.split('.')[0]:
                    continue
                adj.setdefault(src, set()).add(dst)
        except Exception as e:
            _log.debug('NPC 门图构建异常（按不可达处理）: %s', e)
            adj = {}
        self._npc_roam_adj_cache = adj
        return adj

    def _npc_roam_reachable_for(self, npc_id, _default=None):
        """某个 NPC 沿**门图**从自己家逐门可达的场景列表（排序稳定；判不出 ⇒ `[]`）。

        ★★ 第216轮 P1：替换 `_npc_roam_tick` 原来共用的 `_npc_roam_reachable()`
          （那是 `scene_controller.reachable_destinations()` = **玩家菜单**视角：
            同章最多 64 条 + 每章 1 个入口，且与"这个人住哪、能进哪个世界"无关
            ⇒ 34 人被派去 `ut.*` / `oneshot.*` / 别的章，家反而不在列表里）。
        ★ 规则来源（记忆）：§109.2「逐门寻路」、§117「无门 = 不可达」、
          §52「只有主角团（最多加 Lancer）能来电脑桌面」、§109.5 跨作品归属。
        ★ 过滤：每个可达场景再过 `world_gate(npc, 该场景的世界)`（与
          `_npc_scene_roster` 同一条门控，不另写规则）；桌面场景恒排除
          （`npc_roam.step` 也有一道桌面闸，这里先不放进候选）。
        ★ 缓存：路由表 / 站位表 / 注册表在进程内静态 ⇒ 每人只算一次。
        ★★ 第二参 `_default` 必须留：`npc_roam._call()` 按 `fn(npc_id, 默认值)`
          **两参**调（第87轮教训：单参会被 `TypeError` 静默吞成默认值）。
        """
        cache = self.__dict__.get('_npc_roam_reach_cache')
        if cache is None:
            cache = {}
            self._npc_roam_reach_cache = cache
        if npc_id in cache:
            return cache[npc_id]
        out = []
        try:
            book = getattr(self, 'npc_placement', None)
            reg = getattr(self, 'npc_registry', None)
            if book is None or reg is None:
                cache[npc_id] = out
                return out
            npc = reg.get(npc_id)
            start = book.home_of(npc_id) or book.scene_of(npc_id)
            if npc is None or not start:
                cache[npc_id] = out
                return out
            idx = self.__dict__.get('_scene_index')
            if not isinstance(idx, dict) or not idx.get('scenes'):
                idx = scene_system_mod.load_index()
            scenes = (idx or {}).get('scenes') or {}
            adj = self._npc_roam_route_graph()
            seen = set([start])
            queue = [start]
            qi = 0
            while qi < len(queue):
                cur = queue[qi]
                qi += 1
                for nxt in adj.get(cur) or ():
                    if nxt in seen:
                        continue
                    seen.add(nxt)
                    queue.append(nxt)
            for sid in sorted(seen):
                if sid == npc_system_mod.DESKTOP_SCENE:
                    continue
                rec = scenes.get(sid)
                world = 'dark'
                if isinstance(rec, dict):
                    try:
                        world = scene_system_mod.world_of_scene(rec) or 'dark'
                    except Exception:
                        world = 'dark'
                try:
                    g = npc_system_mod.world_gate(npc, world, scene_id=sid)
                except Exception:
                    continue
                if getattr(g, 'ok', False):
                    out.append(sid)
        except Exception as e:
            _log.debug('NPC %s 门图可达集计算异常（按不可达处理）: %s', npc_id, e)
            out = []
        cache[npc_id] = out
        return out

    def _npc_roam_clean_stays(self):
        """★ 第216轮 P2：启动后第一拍把**越界驻留**清掉。→ `[(npc_id, scene), ...]`。

        背景（第215轮实测）：`npc_life.json` 里 34 条 stay 全是旧 `reachable`
        误算的产物（`ut.*` / `oneshot.*` / 别的章）⇒ 重启后 `_npc_scene_roster`
        仍按覆盖表把他们放到错场景（家反而没人）。
        判据：`stay.scene` ∉ 该 NPC 的门图可达集 ⇒ `roam.drop(nid)`（回落静态归属），
        不动 `plans`（规划是"上次想了什么"，是历史不是位置）。只做一次。
        """
        if self.__dict__.get('_npc_roam_cleaned'):
            return []
        roam = getattr(self, 'npc_roam', None)
        if roam is None or not getattr(roam, 'enabled', False):
            return []
        self._npc_roam_cleaned = True
        dropped = []
        try:
            for nid in list(roam.ids()):
                stay = roam.get(nid)
                scene = getattr(stay, 'scene', None)
                if not scene:
                    continue
                if scene in self._npc_roam_reachable_for(nid):
                    continue
                reason = getattr(stay, 'reason', '') or '-'
                if roam.drop(nid) is not None:
                    dropped.append((nid, scene))
                    _log.info('NPC %s 的驻留 %s 不在其门图可达集（原原因 %s）⇒ 清除，回落静态归属',
                              nid, scene, reason)
        except Exception as e:
            _log.debug('NPC 越界驻留清洗异常（已忽略）: %s', e)
        if dropped:
            try:
                sid = self._npc_scene_id()
                if sid:
                    self._npc_seed_bodies(sid)
            except Exception as e:
                _log.debug('清洗驻留后重建身体异常（已忽略）: %s', e)
            try:
                # ★ 不写 `force=True`：首拍 `_npc_plan_last_save == 0.0` ⇒ 节流式保存
                #   照样立刻写盘；而 `force=True` 的强写点全程只留**退出兜底**一处
                #   （`check158 B7` 钉"强写之后紧跟差事档强写"，不许再多一个强写点）。
                self._npc_plan_save()
            except Exception as e:
                _log.debug('清洗驻留后落盘异常（已忽略）: %s', e)
        return dropped

    def _npc_roam_traits(self, npc_id, _default=None):
        """该 NPC 所在场景的**特质**（喂 `npc_intent.decide` 的 `traits`）。

        ★ 单一真源 = `npc_life.scene_traits`（第73轮建的）；取不到 ⇒ `None`（**不猜**）。

        ★★ 第87轮：第二个参数 `_default` 是**必须**的 —— `npc_roam._call()` 的调用
          约定是 `fn(npc_id, 默认值)`（**两个位置参数**）。此前本方法只收一个参数
          ⇒ `_call` 里 `fn(*a)` 抛 `TypeError` ⇒ 被它自己的 `except` **静默吞掉**
          ⇒ 返回 `None` ⇒ **这条取值器从第79轮起就没生效过**（`home_of` 同病：
          "回家"一直退化成"随便走走"）。第87轮实测抓到，全部补齐。
          防回归判据见 `check87`（断言宿主注入的取值器**都吃两个位置参数**）。
        """
        try:
            sid = self._npc_roam_scene_of(npc_id)
            if not sid:
                return None
            f = getattr(npc_life_mod, 'scene_traits', None)
            if f is None:
                return None
            return list(f(sid) or ())
        except Exception:
            return None

    def _npc_roam_familiar(self, npc_id, _default=0.0):
        """他与"我"（当前主控角色）的熟络度？—— 这里给 **0.0**（不编）。

        ★ 为什么不用 `npc_bonds`：`Bonds` 是 **NPC↔NPC 两两**的熟络度，
          没有"NPC↔用户/主角"这一维（第73轮口径：那是"他自己的记忆"，不是数值）。
          ⇒ 如实给 0.0（让 `decide` 的"熟人加成"不生效），**不编造**一个数。
        ★★ 第二参 `_default` 的理由同 `_npc_roam_traits`（`_call` 的两参约定）。
        """
        return 0.0

    def _npc_roam_friends(self, npc_id, _default=None):
        """他"认识谁、那些人住哪" → `[(id, familiar, scene_id), ...]`。

        ★★ 第二参 `_default` 的理由同 `_npc_roam_traits`（`_call` 的两参约定）。

        ★ 与 `decide()` 的 `friends`（`[(id, familiar)]`）**多一个元素**：睡觉需要**地点**
          （`npc_intent.choose_sleep_scene` 的口径）。
        ★ 熟人越熟越可能被找上门；"他住哪"取**静态归属**（`_placement.json`）——
          不取驻留表（不然会追着一个"刚好出门了"的人满地图跑）。
        """
        out = []
        try:
            bonds = getattr(self, 'npc_bonds', None)
            book = getattr(self, 'npc_placement', None)
            reg = self.npc_registry
            if reg is None:
                return []
            for other in reg.all():
                oid = getattr(other, 'id', None)
                if not oid or oid == npc_id:
                    continue
                fam = 0.0
                if bonds is not None:
                    try:
                        # ★★★ 第113轮p：这里原本写的是 `bonds.familiarity(...)` ——
                        #   而 `npc_life.Bonds` **根本没有这个方法**（只有
                        #   `get/known/meet/pair(s)/seed/tick/to_dict/from_dict`）。
                        #   因为整块包在 `except Exception` 里，`AttributeError` 被
                        #   静默吞成 `fam = 0.0` ⇒ 下面 `if fam <= 0.0: continue` ⇒
                        #   **`friends` 对每个 NPC 都恒为 `[]`**。
                        #   后果（全部无声）：`visit_friend` 永不发生、睡朋友家永不
                        #   发生、`npc_seek` 的「他想找谁」权重**永远没有候选可乘**。
                        #   ★ 这是"形状有了、也接线了、值恒为空"——任何报告都读不出来
                        #     （`check78` 的 E/F 段喂的是合成 friends，绕过了这里）。
                        fam = float(bonds.get(npc_id, oid) or 0.0)
                    except Exception:
                        fam = 0.0
                if fam <= 0.0:
                    continue
                scene = book.scene_of(oid) if book is not None else None
                if not scene:
                    continue
                out.append((oid, fam, scene))
        except Exception:
            return []
        return out

    def _npc_roam_scene_of(self, npc_id):
        """他现在在哪（**驻留优先，回落静态归属** —— 与 `_npc_scene_roster` 同一口径）。"""
        roam = getattr(self, 'npc_roam', None)
        here = roam.resident_of(npc_id) if roam is not None else None
        if here:
            return here
        book = getattr(self, 'npc_placement', None)
        return book.scene_of(npc_id) if book is not None else None

    def _npc_seek_table(self):
        """懒加载 `assets/npc/_seek.json`（「他想找谁」，第113轮p）。读不到 ⇒ 空表。

        ★★ "读不到"必须退化成**空表**而不是"人人 1.0"：
          空表 ⇒ `weights_of()` 返 `{}` ⇒ `decide()` 走**旧代码路径**（逐值相同）；
          若退化成"每人 ×1.0"，虽然数值上也等价，但会在别处（比如 `_pick_friend`
          的加权分支）多走一条不必要的路 —— 让"没数据"和"没偏好"混为一谈。
        """
        cached = getattr(self, '_npc_seek_cache', None)
        if cached is not None:
            return cached
        table = npc_seek_mod.empty_table()
        try:
            path = os.path.join(project_root, 'assets', 'npc', npc_seek_mod.FILENAME)
            if os.path.isfile(path):
                table = npc_seek_mod.load(path)
        except Exception as e:
            _log.debug('读取 _seek.json 失败（按无偏好处理）: %s', e)
            table = npc_seek_mod.empty_table()
        self._npc_seek_cache = table
        return table

    def _npc_seek_weights(self, npc_id):
        """`{朋友id: 倍数}` —— 他**想找谁**（真源 `_seek.json`）。没登记 ⇒ `{}`。"""
        try:
            return npc_seek_mod.weights_of(self._npc_seek_table(), npc_id)
        except Exception as e:
            _log.debug('取「想找谁」权重异常（按无偏好处理）: %s', e)
            return {}

    def _npc_friend_scenes(self, friends):
        """`[(id, familiar, scene), ...]` → `{id: scene}`（第113轮p）。

        ★★ 为什么要单独提出这个函数：`_npc_roam_decide` 原来是
          `friends=[(i, f) for i, f, _s in (friends or ())]` —— 第三元素**被丢掉**，
          于是 `_pick_friend` 只能把目的地设成随机可达点。
          这里把"那人在哪"原样传下去；查不到就**不放进字典**（由决策层回落并如实
          标 `visit_friend_away`，不把回落伪装成成功）。
        """
        out = {}
        for item in (friends or ()):
            try:
                if len(item) >= 3 and item[0] and item[2]:
                    out[item[0]] = item[2]
            except TypeError:
                continue
        return out

    def _npc_roam_decide(self, npc_id, now, *, traits=None, familiar=0.0,
                         home=None, reachable=None, friends=None):
        """**询问他自己的 AI**：这一拍去哪（← 用户口径 L3）。

        ★ 决策真源 = `npc_intent.decide()`（层1）；这里只负责**把宿主的事实喂进去**：
          - `home`      = 他的静态归属（`_placement.json`）；
          - `reachable` = `scene_controller.reachable_destinations()`；
          - `friends`   = `npc_bonds` 里熟络度 > 0 的人 + 他们住哪。
          - `seek`      = 「他想找谁」（`_seek.json`，第113轮p）；
          - `friend_scenes` = 那些朋友**在哪**（第113轮p：原来这一列被丢掉了，
            导致"去找朋友"的目的地只能是随机点）。

        ★★ 第81轮（层4）：`last` 不再硬编码 `None` —— 改从**生活档案**里取他上一次的
          意图（`Plan.intent`），并把本次结果 `note()` 回书里。这是 L5「人味」的核心
          一环：**"上次去了哪"会影响这次去哪**（`decide` 的 `last` 入参）。
          在层4 之前这个值永远是 `None` ⇒ 决策是**无记忆**的。

        ★★ 注意签名里**没有** pet/user/player —— 与 `npc_roam.step` 的纪律一致（L2）。
        """
        book = getattr(self, 'npc_plan_book', None)
        plan = None
        last_intent = None
        if book is not None:
            try:
                plan = book.plan_of(npc_id)
                last_intent = getattr(plan, 'intent', None)
            except Exception as e:
                _log.debug('生活档案取规划异常（本拍按无记忆决策）: %s', e)
                plan = None
                last_intent = None
        it = npc_intent_mod.decide(
            npc_id, now,
            traits=traits, familiar=familiar, home=home,
            reachable=reachable,
            friends=[(i, f) for i, f, _s in (friends or ())],
            favorites=None,
            last=last_intent,
            seek=self._npc_seek_weights(npc_id),
            friend_scenes=self._npc_friend_scenes(friends),
        )
        # ★ 记回档案：`note()` 自带 history 有界（keep=12），不会无限长。
        if plan is not None:
            try:
                plan.note(it)
            except Exception as e:
                _log.debug('生活档案记规划异常（已忽略）: %s', e)
        return it

    def _npc_roam_sleep(self, npc_id, now, *, home=None, friends=None,
                        reachable=None, last_sleep=None):
        """**今晚睡哪**（层3 就寝决策器，注入给 `npc_roam.step(sleep_fn=...)`）。

        ★★ 与旧口径的分工（**用户裁决 ③「废除」**）：
          - `BEDTIME_HOME_SCENE = 'desktop'`（常量） —— 服务的是**桌宠本人**
            （`go_to_bed()` 读它；他住在桌面）。**NPC 完全不适用**，旧口径已废弃。
          - **本函数** —— 逐 NPC 算「今晚睡哪」，真源 = `npc_intent.choose_sleep_scene`
            （L4：**不硬性回家**，熟人够熟就可能**睡朋友家**）。

        ★ `friends` 这里已经在 `_npc_roam_friends` 里带了**第三个元素（他住哪）**，
          正是 `choose_sleep_scene` 需要的形状 —— 不再转换（避免两处算同一份规则）。

        ★★ 第81轮（层4）：`last_sleep` 若调用方没给（**现状：`npc_roam.step` 不给**），
          就从**生活档案**里取他昨晚睡哪 —— 这才让"连睡同一处 ×0.6 降权"真正拿到值。
          决策出了结果 ⇒ 立刻 `note_sleep()` 记回档案（本拍落盘时一并写下去）。
        """
        book = getattr(self, 'npc_plan_book', None)
        if last_sleep is None and book is not None:
            try:
                last_sleep = book.last_sleep_of(npc_id)
            except Exception as e:
                _log.debug('生活档案取 last_sleep 异常（本拍按无记忆）: %s', e)
                last_sleep = None
        try:
            scene, why = npc_intent_mod.choose_sleep_scene(
                npc_id, now, home=home, friends=friends,
                reachable=reachable, last_sleep=last_sleep)
        except Exception as e:
            _log.debug('NPC 就寝决策异常（本拍不作决策）: %s', e)
            return None, 'error'
        # ★ 记住"今晚睡哪"（供**下一次**决策降权）。只在真出了地点时记 —— `None` 是
        #   "哪儿也去不了"，不是"睡在空处"，记进去会污染降权（那是另一个事实）。
        if scene and book is not None and why not in ('nowhere', 'error'):
            try:
                book.note_sleep(npc_id, scene)
            except Exception as e:
                _log.debug('生活档案记就寝异常（已忽略）: %s', e)
        return scene, why

    def _npc_menu_message(self, text):
        """往用户能看见的地方说一句（复用道具菜单那条通道；没有就只记日志）。

        ⚠️ 为什么复用这条通道而不是自己造一个：本项目已经有"宠物能对用户说一句
           轻量提示"的成例（`_item_menu_message`），再造一个就会出现两套提示
           互相盖住（第48轮踩过）。没有它时**降级为纯日志**，不抛。
        """
        if not text:
            return False
        try:
            fn = getattr(self, '_item_menu_message', None)
            if callable(fn):
                return bool(fn(text))
        except Exception as e:
            _log.debug('NPC 提示显示异常（已忽略）: %s', e)
        _log.info('NPC：%s', text)
        return False

    # ==================================================================
    #  道具 / 背包 / S 键菜单（第48轮）
    # ==================================================================
    def init_item_systems(self):
        """建道具目录 + 两个袋子 + S 键菜单，并把"场景切换"接上道具域。

        失败语义：**任何一步失败都只降级、不抛出**（与 search_summarizer /
        relationship 同一条纪律：非关键路径不许让桌宠起不来）。
        降级后果写进日志，且 `self.inventory is None` 时所有入口方法都**直接返回**，
        不会半死不活地"点得动但没反应"。

        接线清单（少一项就等于没做，本项目最贵的坑）：
          1. 道具表（`assets/items/`）         → `self.item_catalog`
          2. 两个袋子 + 垃圾团 + 当前域         → `self.inventory`
          3. S 键菜单状态机 + 浮层 UI           → `self.item_menu` / `self.item_menu_ui`
          4. **场景切换钩子**（切场景 ⇒ 道具域跟着换 ⇒ 回光世界时暗道具变垃圾）
          5. **全局热键**（Ctrl+Alt+S；裸 S 走窗口焦点，见 keyPressEvent）
          6. 当前场景的**可交互物**（存档点 / 暗之泉 / …）
        """
        # 先全部预声明成 None/空 —— 中途任何一步失败，宿主也不缺属性
        # （本项目踩过"状态只在成功路径上创建"的坑：失败后别处 getattr 就炸）。
        self.item_catalog = None
        self.inventory = None
        self.item_menu = None
        self.item_menu_ui = None
        self.item_props = []            # 当前场景的可交互物
        self.interact_bus = None
        self._scene_switch_hooks = []
        self._item_hotkey_done = ()
        self._item_hotkey_bad = ()
        self._item_last_frame = None
        self._item_menu_toggle_at = 0.0     #: 开关去抖用（见 toggle_item_menu）

        try:
            self.item_catalog = item_system_mod.load_catalog(item_system_mod.assets_dir())
            scene = self.__dict__.get('_scene_state')
            chapter = getattr(scene, 'chapter_id', None) or 'ch1'
            # ⚠️ 启动兜底：**这一步不是判据**。判据永远来自 `_worlds.json`
            #    （`scene_system.world_of_scene`）；只有在"连当前场景都还没有"时
            #    才需要一个初值，取暗世界并**记一条日志**，不静默。
            world = scene_system_mod.world_of_scene(scene) or item_system_mod.WORLD_DARK
            if scene_system_mod.world_of_scene(scene) is None:
                _log.info('启动时判不出明/暗世界（无当前场景）⇒ 道具域初值取暗世界（仅初值）')
            room_id = getattr(scene, 'original_room_id', None)
            sid = getattr(scene, 'scene_id', None)

            self.interact_bus = companion_mod.default_bus()
            self.inventory = item_system_mod.Inventory(
                self.item_catalog, chapter, world, sid, room_id)
            self.item_menu = item_menu_mod.build(self.inventory)
            self.item_menu_ui = item_menu_ui_mod.ItemMenuUI(
                self,
                menu=self.item_menu,
                on_message=self._item_menu_message,
                anchor=self._item_menu_anchor,
                # ★ 屏幕矩形必须用宿主的 `_virtual_screen_rect()`（契约①：
                #   `availableGeometry()` 只返主屏，多屏会算错）。
                screen_rect=self._virtual_screen_rect,
            )
            # 4) 场景切换钩子 —— `SceneController.switch()` 里会调它。
            self._scene_switch_hooks = [self._on_scene_switched_items]
            # 6) 当前场景的可交互物（首次）
            self._rebuild_item_props()
        except Exception:
            _log.exception('道具系统初始化失败（S 键菜单与道具将不可用，宠物照常运行）')
            return

        # 5) 全局热键。**务必带修饰键** —— 注册裸 's' 会系统级劫持 S 键，
        #    让用户在任何程序里都打不出那个字母（见 global_hotkey 的说明）。
        try:
            done, bad = global_hotkey_mod.install(self, {
                global_hotkey_mod.HOTKEY_DEFAULT_MENU: self.toggle_item_menu,
                global_hotkey_mod.HOTKEY_DEFAULT_INTERACT: self.interact_scene_prop,
                # ★ 第55轮：灵魂（SOUL）显示 / 收起。
                # ❗**必须挤在同一次 install() 里**，不能另起一次调用：
                #   `install()` 把新建的 `HotkeyFilter` 存进**单一引用槽**
                #   `widget._ralsei_hotkey_filter`，第二次调用会用新过滤器覆盖它，
                #   而旧过滤器**仍安装在 QApplication 上** ⇒ 被 GC 掉之后
                #   事件还会往它身上派发（悬空指针）。这是"不许调两次"的 API，
                #   不是代码风格问题。
                global_hotkey_mod.HOTKEY_DEFAULT_SOUL: self.toggle_soul,
            })
            self._item_hotkey_done, self._item_hotkey_bad = tuple(done), tuple(bad)
            if bad:
                _log.warning('全局热键未装上：%s ⇒ 仍可用"宠物窗口有焦点时按 S / E"', bad)
        except Exception:
            _log.exception('全局热键安装异常（已降级为窗口级 S / E 键）')

        _log.info('道具系统就绪：%s；可交互物 %d 个；热键=%s',
                  self.inventory.describe(), len(self.item_props),
                  self._item_hotkey_done)

    # ---------------------------------------------------------------- 域
    def _on_scene_switched_items(self, scene_id, scene):
        """★ 场景切换钩子：换域 ⇒ 回光世界时把暗世界道具变成垃圾团里的东西。

        由 `SceneController._fire_switch_hooks()` 调（钩子抛异常会被它吞掉并记日志，
        不影响切换本身，所以这里不必再包一层 try）。
        """
        if self.inventory is None:
            return
        chapter = getattr(scene, 'chapter_id', None) or self.inventory.chapter
        world = scene_system_mod.world_of_scene(scene)
        room_id = getattr(scene, 'original_room_id', None)
        if world is None:
            # ★ 判不出世界 ⇒ **保持不变**，而不是猜一个。
            #   猜错的代价是把玩家的道具冤枉地变成垃圾（不可逆，见 JUNK_IS_PERMANENT）。
            _log.warning('场景 %s 判不出明/暗世界 ⇒ 道具域保持不变（当前=%s）',
                         scene_id, self.inventory.world)
            world = self.inventory.world
        moved = self.inventory.enter(chapter, world, scene_id, room_id)
        if moved:
            # 用户口径的可观察点：回光世界时明确告诉他"东西变成垃圾团里的了"。
            self._item_menu_message('* 暗世界的东西在光下一件件散开了……变成垃圾团里的东西：%s'
                                    % '、'.join(moved))
        self._rebuild_item_props()
        self._refresh_item_menu()

    def _rebuild_item_props(self):
        """按当前场景重建可交互物（存档点 / 暗之泉 / 拾取）。

        ⚠️ 数据现状（第48轮实测，如实登记）：场景 objects 来自第44轮生成器，
        它只收录**有 sprite 的实例**，且第42轮普查只覆盖 146 个对象类 ⇒
        `obj_readable` / 宝箱 / 拾取 这些类**一件都没进数据**。
        `item_interact.PROP_CLASSES` 把这些类标注成 `in_data=False + gap`，
        `build_props()` 遇到它们会**跳过而不是造假可交互物**。数据补齐后不用改代码。
        """
        # ★★★ 第118轮（第219轮移植）：**丢弃旧道具之前，先把它们占着的全局交互锁放掉**。
        #   真因（真机探针实证）：`Interactable.interact()` 在 `on_interact`
        #   返回 True 时会把状态置成"对话中"并**保持** `interact_bus` 的锁；
        #   而推门（`DoorProp`）正是返回 True。换场景时旧道具被整个丢掉，
        #   锁的持有者成了**没人再 update 的僵尸对象** ⇒ 之后所有可交互物
        #   `try_acquire` 全部失败（表现："推过一次门之后，回到桌面按 E 全没反应"）。
        #   ⇒ 重建时按"持有者身份"释放（`release(obj)` 只在 obj 就是持有者时生效，
        #     不会误放别人的锁）。
        try:
            _bus = getattr(self, 'interact_bus', None)
            if _bus is not None:
                for _old in (getattr(self, 'item_props', None) or []):
                    try:
                        _bus.release(_old)
                    except Exception:                            # noqa: BLE001
                        pass
        except Exception as e:                                   # noqa: BLE001
            _log.debug('释放旧可交互物锁失败（忽略）: %s', e)
        self.item_props = []
        if self.inventory is None:
            return
        scene = self.__dict__.get('_scene_state')
        if scene is None:
            return
        try:
            # ★ 第76轮 R0-2：把路由表交给 build_props —— 门（`obj_doorA~F`）
            #   靠它查出"通向哪"才会被建成可交互物。表不可用 ⇒ 门不建
            #   （其余可交互物**零行为变化**）。
            routes = None
            try:
                if self.scene is not None:
                    self.scene.load_routes()
                    routes = self.__dict__.get('_scene_routes')
            except Exception:
                _log.exception('路由表加载失败（门不可推，其余照常）')
            # ★ 第117轮：可读物正文（`assets/scenes/_readable_text.json`）。
            #   进程内只读一次（14 万字符的 JSON，不必每次换场景都解析）。
            #   读不到 ⇒ 空表 ⇒ 可读物回落兜底台词，不影响其它可交互物。
            readables = self.__dict__.get('_readable_table')
            if readables is None:
                try:
                    readables = item_interact_mod.load_readable_text(
                        os.path.join(project_root, 'assets', 'scenes',
                                     item_interact_mod.READABLE_FILENAME))
                except Exception:
                    _log.exception('可读物正文表载入失败（回落到兜底台词）')
                    readables = {}
                self._readable_table = readables
            # ★★★ 第184轮：**门控覆盖表**（`{门字母: 目标场景}`）。
            #   为什么在这里算、而不是在 `item_interact` 里算：那个模块是零依赖 L1
            #   （`G1` 硬闸禁止 import 项目内模块），读不了 `plot_mark` 的账。
            #   ⇒ 门控求值放 `scene_routing`（纯函数 + 注入 `is_done`），
            #     `build_props` 只把结果当**纯数据**用。
            #   ★ 求值失败 ⇒ `None`（等价"没有门控"）⇒ 门退回 priority 口径。
            #     这是 fail-open：算不出来时行为与第183轮之前**逐字相同**。
            door_overrides = None
            try:
                if isinstance(routes, dict) and routes.get('ok'):
                    sid_now = scene.get('scene_id') if isinstance(scene, dict) \
                        else getattr(scene, 'scene_id', None)
                    import scene_routing
                    door_overrides = scene_routing.gate_overrides(
                        routes.get('gates') or [], sid_now, self.is_plot_done) or None
                    if door_overrides:
                        _log.info('门控生效 ⇒ %s 的门 %s 改走 %s',
                                  sid_now, sorted(door_overrides),
                                  sorted(set(door_overrides.values())))
            except Exception:
                _log.exception('门控求值失败（按无门控处理，门仍走 priority）')
                door_overrides = None
            self.item_props = item_interact_mod.build_props(
                scene,
                self.inventory.chapter,
                self.inventory.world,
                present=self._item_prop_present,
                heal_all=self._item_heal_all,
                on_enter=self._item_enter_scene,
                inventory=self.inventory,
                bus=self.interact_bus,
                routes=routes,
                on_egg=self._niko_home_egg,
                egg_gate=self._niko_home_gate,
                readables=readables,
                door_overrides=door_overrides,
                # ★★★ 第186轮：**来路** —— 电梯那类"同一扇门按你从哪来分四支"的门
                #   靠它分流（`route_for_door(..., prev=)` → 规则里的 `when_prev`）。
                #   取不到就是 None ⇒ 带 `when_prev` 的规则一律不参与，行为与之前逐字相同。
                prev=self.__dict__.get('_scene_prev'),
                # ★★★ 第225轮：Outertale 电梯 —— `elevator_link` 边 → `ElevatorProp`。
                #   按 E 不立刻换房：先播 74800ms 乘坐动画（`_elevator_ride_start`）。
                on_ride=self._elevator_ride_start,
            )
        except Exception:
            _log.exception('可交互物构建失败（本场景没有可交互物，不影响其它功能）')

    def _refresh_item_menu(self):
        """让已开着的菜单立刻反映新状态（换场景后道具列表可能变了/菜单该关掉）。"""
        if self.item_menu is None or self.item_menu_ui is None:
            return
        try:
            if self.item_menu_ui.is_open():
                self.item_menu_ui.show_frame(self.item_menu.frame())
        except Exception:
            _log.exception('菜单刷新失败（忽略）')

    # ---------------------------------------------------------------- 入口
    def toggle_item_menu(self):
        """开/关 S 键菜单。**全局热键与窗口按键都走这里**（单一入口）。

        为什么单一入口：热键回调和 Qt 事件是两条线程/两条路径，各写一份"开菜单"
        迟早会分叉（本项目踩过"同一个动作两处实现"的坑）。

        ★ 去抖（`item_menu.TOGGLE_DEBOUNCE_SEC`）：热键回调实测可能被投递两次，
        而"开关"是取反 —— 重复一次等于**没开**，界面上表现为"按了没反应"。
        """
        if self.item_menu_ui is None:
            _log.info('菜单请求被忽略：道具系统未就绪')
            return False
        try:
            now = time.monotonic()
            last = self.__dict__.get('_item_menu_toggle_at', 0.0)
            if now - last < item_menu_mod.TOGGLE_DEBOUNCE_SEC:
                _log.info('菜单开关去抖：距上次 %.3fs（< %.2fs），忽略本次',
                          now - last, item_menu_mod.TOGGLE_DEBOUNCE_SEC)
                return False
            self._item_menu_toggle_at = now
            self.item_menu_ui.handle_key('menu')
            # ★ 204轮：菜单打开后聚焦宠物窗口。菜单与宠物都是 Qt.Tool，show() 不夺焦点，
            #   全局热键开菜单时若不抢焦点，Esc/Enter/方向键会漏到用户正在用的别的程序。
            try:
                if self.item_menu_ui.is_open():
                    self.raise_()
                    self.activateWindow()
            except Exception:
                pass
            return True
        except Exception:
            _log.exception('开关菜单失败')
            return False

    def item_menu_key(self, name):
        """把一次按键交给菜单（窗口有焦点时由 `keyPressEvent` 转发）。"""
        if self.item_menu_ui is None or not self.item_menu_ui.is_open():
            return False
        try:
            self.item_menu_ui.handle_key(name)
            return True
        except Exception:
            _log.exception('菜单按键处理失败（已忽略）')
            return False

    def _item_menu_message(self, text):
        """菜单要弹一句话 —— 借对话气泡（与全项目其它"说话"同一出口）。

        ★ 第220轮：每次弹提示先把「气泡世代盒」+1 —— `_item_prop_present` 返回的
          旧句柄据此立刻失效（被新提示顶掉的老对话算"已结束"），不会继续占锁。
        """
        try:
            _box = getattr(self, '_item_bubble_seq', None)
            if not isinstance(_box, list):
                _box = [0]
                self._item_bubble_seq = _box
            _box[0] = int(_box[0]) + 1
        except Exception as e:                                   # noqa: BLE001
            _log.debug('气泡世代盒推进失败（忽略）: %s', e)
        try:
            self.dialogue_ui.add_dialogue('ralsei', text, 'normal')
            self.dialogue_ui.show_dialogue()
        except Exception:
            _log.exception('菜单文案弹出失败：%s', text)

    def _item_menu_anchor(self):
        """宠物窗口的屏幕矩形（全局坐标）—— 菜单据此摆位。"""
        return (self.x(), self.y(), self.width(), self.height())

    # ---------------------------------------------------------------- 可交互物回调
    def _item_prop_present(self, text, actor=None):
        u"""可交互物要说话（存档点/告示/拾取提示）——同样走对话气泡。

        ★★★ 第220轮（X2 / 修第218轮诊断 R2）：返回**对话句柄**，不是台词原文。
        `item_interact` 各 Prop 把这里的返回值存进 `self.dialog`，而
        `Interactable.dialog_done()` 判的是 `not self.dialog`：
          · 以前返回 str（恒真）⇒ 气泡早收起 `dialog_done()` 仍恒 False
            ⇒ `update(dt)` 永不释放全局锁（读一次可读物，之后所有交互全灭）；
          · 现在返回 `_ItemBubbleHandle`：这句话展示完/被顶掉/被收起即判假
            ⇒ `_tick_item_props()` 里的 `update(0.03)` 随即解锁。
        """
        self._item_menu_message(text)
        _box = getattr(self, '_item_bubble_seq', None)
        _seq = int(_box[0]) if isinstance(_box, list) and _box else 0
        return _ItemBubbleHandle(getattr(self, 'dialogue_ui', None), _seq, text,
                                 seq_box=_box if isinstance(_box, list) else None)

    def _item_heal_all(self):
        """★ 存档点"全队回满 HP"。

        ⚠️ 本产品**没有**队伍 HP 模型（第48轮实测：全仓无 maxhp/party HP）。
        所以这里**如实返回 False**，而不是假装回血成功 ——
        `item_interact.SavePointProp.on_interact` 只把"回血失败"记日志，
        台词照出（台词才是用户能看见的东西）。等有了队伍数值再在这里接上。
        """
        _log.info('存档点回血：本产品当前无队伍 HP 模型 ⇒ 未执行（如实返回 False）')
        return False

    def _item_enter_scene(self, scene_id, door=None):
        """暗之泉"进泉" / 门"推门" —— 切到目标场景。返回是否真的切成功（**不假装成功**）。

        ★★★ 第185轮：门那条路**原来完全绕过隐藏房与门控**。
          修之前调用链是 `DoorProp.on_interact → _item_enter_scene → scene.switch`
          —— 直达，既不经 `travel_to_scene`（第182轮把掷骰挂在那儿），
          也不经 `_travel_feedback_done`（第184轮把门控记账挂在收尾里）。
          后果：**真推门时隐藏房一次都不会触发、门控标记一次都不会写**
          （那条机制只有"右键菜单去某场景 / 寻路走过去"才生效）。
          现在这里补三件事，顺序固定：
            ① 掷隐藏房骰（带门字母，只有该掷的那扇门才掷）；
            ② `switch` 到（可能已被改过的）目标；
            ③ 成功才走 `_travel_feedback_done()` —— 那是"真的换房了"的统一收尾，
               隐藏房记账 / 门控记账都在里面（判据是"当前场景"，不是"意图"）。
        """
        if not scene_id:
            return False
        try:
            target = scene_id
            try:
                before = self.__dict__.get('current_scene')
                target = self._maybe_divert_to_hidden(before, scene_id, door=door)
            except Exception:
                _log.exception('门/暗之泉：隐藏房判定异常（已忽略，照常走原目标）')
                target = scene_id
            ok = bool(self.scene.switch(target))
            if ok:
                # ★★★ 第222轮（X3-A）：落到 OneShot「纯自动房」（如 INIT）⇒ 按原作 autorun 续走。
                try:
                    self._oneshot_autorun_follow(target)
                except Exception:
                    _log.exception('门/暗之泉：OneShot autorun 续走异常（已忽略）')
                try:
                    self._travel_feedback_done()
                except Exception:
                    _log.exception('门/暗之泉：到达收尾异常（已忽略）')
            return ok
        except Exception:
            _log.exception('暗之泉切场景失败：%s', scene_id)
            return False

    def _oneshot_autorun_follow(self, scene_id):
        """★★★ 第222轮（X3-A）：到达 OneShot「纯自动房」时按原作 autorun 续走。

        原作侧：OneShot 的 `code 201` 事件里 trigger=3（Autorun）是"进房即执行"的传送
        （不是玩家推的门）。第105轮只收 page0 且无条件的 ⇒ 这些边没有开关条件可读：
          · 每条 trigger=3 的边都是进房必发（未接条件）⇒ 进房就续走；
          · 但如果该房间还有**玩家可触发的边（trigger 0/1/2）**，那它已是"有门的正常房"，
            不续走（保守：别把能逛的房自动跳走）⇒ 只处理"纯自动房"；
          · 纯自动房里有多个候选（INIT 有 5 条 `init`：Start / DEBUG / Last_room /
            Memory / language_debug）⇒ 取 `priority` 最小（与 `route_for_door` 同口径）= Start；
            日志明说"取 priority 最小"，不假装解出了原作条件。
        边界：最多 2 跳；visited 防环；`scene.switch` 失败 ⇒ 停（不再跳）。

        :return: 最终停下的 scene_id（没续走 ⇒ 原样返回 scene_id）。
        """
        cur = scene_id
        try:
            scene = getattr(self, 'scene', None)
            if scene is None or not isinstance(cur, str) or not cur:
                return cur
            seen = {cur}
            for _hop in range(2):
                routes = self.__dict__.get('_scene_routes')
                items = routes.get('routes') if isinstance(routes, dict) else None
                if not isinstance(items, (list, tuple)) or not items:
                    return cur
                edges = []
                for r in items:
                    if not isinstance(r, dict) or r.get('when_scene') != cur:
                        continue
                    o = r.get('_original')
                    if not isinstance(o, dict) or o.get('kind') != 'oneshot_transfer':
                        continue
                    trig = o.get('trigger')
                    if isinstance(trig, int) and not isinstance(trig, bool):
                        edges.append((r, trig))
                if not edges:
                    return cur
                if any(t != 3 for _r, t in edges):
                    return cur          # 有玩家可触发的边（虚拟门会建出来）⇒ 不是纯自动房
                edges.sort(key=lambda it: (
                    it[0].get('priority') if isinstance(it[0].get('priority'), int)
                    and not isinstance(it[0].get('priority'), bool) else 10 ** 6,
                    str(it[0].get('when_door') or '')))
                best = edges[0][0]
                to = best.get('to')
                if not isinstance(to, str) or not to or to in seen:
                    _log.info('OneShot 纯自动房 %s：autorun 目标非法/成环（to=%r）⇒ 停在原地',
                              cur, to)
                    return cur
                ok = bool(scene.switch(to))
                _log.info('OneShot 纯自动房 %s：autorun ⇒ %s（候选 %d 条，取 priority 最小；%s）',
                          cur, to, len(edges), '成功' if ok else '失败，停在原地')
                if not ok:
                    return cur
                seen.add(to)
                cur = to
            return cur
        except Exception:
            _log.exception('OneShot autorun 续走异常（已忽略，停在 %s）', cur)
            return cur

    # ---------------------------------------------------------------- #47 Niko 的家彩蛋（第111轮）
    def _niko_home_gate(self, actor):
        """★★★ 第112轮：Niko 的家**准入门槛**的可注入形态。

        用户口径（逐字）：「**niko 的家确保只是除了用户（灵魂）不可以进去
        其他人都能进去哦**」。

        ★★★ 为什么做成"宿主注入"而不是让 `item_interact` 自己 import：
          `item_interact` 是**零依赖 L1**（`第48轮 verify_items48` 的 `G1`
          硬闸：顶层与函数内**都不许** import 项目内模块 —— 项目里
          `main.py` 在 import 期就建控制器，函数内 import 项目模块会把
          初始化环接上，症状是 import 期直接崩、零输出）。
          ⇒ 判据真源仍只有一处（`niko_home.can_enter`），但**消费侧**改为
            注入。改判据只需改 `niko_home`，两个消费点（协议层 / 直接调用）
            都跟着变。

        :returns: `(allowed: bool, reason: str)` —— 与 `niko_home.can_enter`
                  同签名，`item_interact` 只转发不解释。
        """
        try:
            import modules.niko_home as _nh
            return _nh.can_enter(actor)
        except Exception:
            return True, 'unknown'      # 判不出 ⇒ 放行（保守侧 = 不挡人）

    def _niko_home_egg(self, prop):
        """★★★ 第111轮 #47：**Niko 的家 —— 永远进不去的彩蛋**。

        用户口径（逐字，详版 §109.2）：
          · 连问三次确认；第三次的选项是「我再考虑考虑」/「我确定！！！」；
          · 选「我确定！！！」**不是进门**，而是**伴随三角符文的高级爆炸特效**；
          · 爆炸之后**选项又变回「我再考虑考虑」**——无论怎么点，**永远进不去**。

        ★ 为什么"选确定"之后还要把选项变回去：用户口径就是要「永远进不去」。
          若这里真去 `switch()`，将来素材补齐就会"意外能进"（见
          `NikoHomeDoorProp` 的 docstring）。所以本函数**从不**调用任何切场景 API。

        :returns: 是否"发生了点什么"（三连确认说出来就算 True，与是否进门无关）。
        """
        # ★★★ 第112轮：**准入门槛（第二道，与 `NikoHomeDoorProp.on_interact` 同判据）**。
        #   用户口径「niko 的家确保只是除了用户（灵魂）不可以进去其他人都能进去哦」。
        #   ★ 为什么两处都判：`on_interact` 是第一道（在协议层，actor 由 `interact()`
        #     显式传入）；这里是第二道 —— 万一将来有别处**直接调** `_niko_home_egg`
        #     （绕过 `Interactable` 协议），门槛仍然生效。**同一判据、同一模块**
        #     （`niko_home.can_enter`），所以不存在"两处各写一套、改一处忘另一处"。
        #   ★ `prop.actor` = `companion.Interactable.interact()` 记下的发起者；
        #     拿不到（直接手搓 prop / 老调用点）⇒ `None` ⇒ `can_enter` 放行
        #     （保守侧 = 不挡人）。
        try:
            import modules.niko_home as _nh
            _allowed, _why = _nh.can_enter(getattr(prop, 'actor', None))
        except Exception:
            _allowed, _why = True, 'unknown'      # 判不出 ⇒ 放行（不挡人）
        if not _allowed:
            _log.info('Niko 的家彩蛋：发起者是用户（灵魂）⇒ 拒绝进入（彩蛋永不破）')
            try:
                if self._item_prop_present is not None:
                    self._item_prop_present('（……你进不去。）', None)
            except Exception:
                _log.exception('Niko 的家彩蛋：拒绝语弹出失败')
            return False

        texts = getattr(prop, 'egg_texts', None) or item_interact_mod.NIKO_HOME_EGG_TEXT
        if not texts:
            return False
        # ① 先说三轮台词（每轮都跟着一次确认；台词走既有 `present` 唯一入口）。
        confirmed = 0
        for i, line in enumerate(texts):
            if self._item_prop_present is not None:
                try:
                    self._item_prop_present(line, None)
                except Exception:
                    _log.exception('Niko 的家彩蛋：第 %d 句台词失败', i + 1)
            # ② 问"确定吗"（最后一次的选项文案结构 = 原作 OneShot 的两选项）。
            yes = self._niko_home_ask(i)
            if not yes:
                _log.info('Niko 的家彩蛋：第 %d 轮选了「我再考虑考虑」⇒ 到此为止（没进门）'
                          % (i + 1))
                return True
            confirmed = i + 1
        # ③ 三次都选「我确定！！！」⇒ 爆炸特效，然后**什么都不发生**。
        _log.info('Niko 的家彩蛋：三轮都选了「我确定！！！」⇒ 爆炸特效（**仍然不进**）')
        self._niko_home_explode(prop)
        return True

    def _niko_home_ask(self, round_index):
        """弹一块**三角符文风格**的选择框（不是系统弹窗）。

        ★★★ 第118轮改（第219轮移植；用户逐字）：「你要按照**三角符文的那选择**来啊，
          **不是干巴巴的弹窗**」⇒ 原来这里用 `QMessageBox`（标题栏 + 问号 +
          系统按钮），与"把原作搬到桌面上"的整体调性冲突。
          现改为 `modules/dr_choice.choose()`：**同一份原作框体**
          （`dr_textbox.paint_dark_box_scaled`，角上宝石 30fps 逐帧）
          + **红色灵魂**停在选中行左边 + 方向键上下 / Enter 落定。

        ★ 最后一次（`round_index == 2`）的"确定"选项文案是「我确定！！！」，
          前两次是「我确定」。这是用户口径里的逐字差别。
        ★ 默认停在「我再考虑考虑」（`default_index=1`）—— 与原来的
          `setDefaultButton(b_no)` 同义：手滑按回车不会误触"确定"。
        :returns: True = 选了"确定"；False = 选了"再考虑"（或选择框不可用）。
        """
        try:
            from modules import dr_choice
            yes_label = '我确定！！！' if round_index >= 2 else '我确定'
            try:
                _sc = float(self.ui_scale())
            except Exception:
                _sc = 1.0
            idx = dr_choice.choose(self, [yes_label, '我再考虑考虑'],
                                   scale=_sc, default_index=1, cancel_index=1,
                                   prompt='（门纹丝不动。）')
            return idx == 0
        except Exception:
            _log.exception('Niko 的家彩蛋：选择框不可用 ⇒ 如实按"再考虑"处理')
            return False

    def _niko_home_explode(self, prop):
        """★★★ 「伴随三角符文的高级爆炸特效」——`spr_realisticexplosion` 17 帧。

        用户口径：爆炸要**伴随三角符文**（Deltarune 招牌特效）。素材见
        `assets/scenes/objs/spr_realisticexplosion_0..16.png`（原作 ch1 导出）。

        ★ 实现：在桌面场景的彩蛋门位置起一个**临时逐帧 overlay**，播完 17 帧后
          自毁。**不复用场景 objects**——那是声明式数据，往里塞临时帧会污染存档。
        """
        try:
            from PyQt5 import QtCore, QtWidgets, QtGui
            parent = self if isinstance(self, QtWidgets.QWidget) else None
            if parent is None:
                return
            base = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                '..', 'assets', 'scenes', 'objs',
                                'spr_realisticexplosion_%d.png')
            frames = []
            for i in range(17):
                p = base % i
                if os.path.isfile(p):
                    frames.append(QtGui.QPixmap(p))
            if not frames:
                _log.info('Niko 的家彩蛋：爆炸帧素材不在盘 ⇒ 无特效（如实跳过）')
                return
            # ★★★ 透明是**必须的**：爆炸贴图 71×100 里绝大部分像素 alpha=0
            #   （见 `spr_realisticexplosion_*.png` 的 alpha 极值 0~255）。
            #   ❗ 带 parent 的 QLabel **不会**让 `WA_TranslucentBackground` 生效
            #   （Qt 只在顶层窗口上应用该属性）⇒ 实机首版画面是**一整块不透明黑方块**
            #   （第111轮真机抓帧 `k001_boom.png` 实证）。所以这里建**无 parent 的顶层窗口**。
            #   ★★ **禁用 `Qt.WindowStaysOnTopHint`** —— 这是本项目的**硬契约**
            #   （记忆铁律「建楼：…禁 `WindowStaysOnTopHint`」；`round13_build` 的
            #   `E1` 就是专门守它的）。爆炸是**纯视觉覆盖层**，抢不抢 z 序无所谓：
            #   它只存在 ~578ms，且 `raise_()` 已经能让它盖在同进程窗口之上。
            lbl = QtWidgets.QLabel(None)
            lbl.setWindowFlags(QtCore.Qt.FramelessWindowHint
                               | QtCore.Qt.Tool
                               | QtCore.Qt.WindowTransparentForInput)
            lbl.setAttribute(QtCore.Qt.WA_TranslucentBackground, True)
            lbl.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
            lbl.setAttribute(QtCore.Qt.WA_ShowWithoutActivating, True)
            lbl.setStyleSheet('background: transparent; border: none;')
            # 落点 = 屏幕正中（用户口径没说位置；桌面正中的"爆炸"最符合直觉）。
            scr = self._virtual_screen_rect()
            cx = int(scr.center().x())
            cy = int(scr.center().y())
            idx = {'i': 0}

            def _step():
                if idx['i'] >= len(frames):
                    try:
                        timer.stop()
                    except Exception:
                        pass
                    try:
                        lbl.hide()
                        lbl.deleteLater()
                    except Exception:
                        pass
                    return
                pm = frames[idx['i']]
                lbl.setPixmap(pm)
                lbl.resize(pm.size())
                lbl.move(cx - pm.width() // 2, cy - pm.height() // 2)
                lbl.show()
                lbl.raise_()
                idx['i'] += 1

            timer = QtCore.QTimer(parent)
            timer.timeout.connect(_step)
            timer.start(34)          # 原作 30fps ≈ 33.3ms
            # 保引用防 GC（`_step` 闭包也引用了 timer/lbl，这里是第二道保险）；
            # **顺带暴露帧索引**，好让录屏自检断言"动画真在跑"
            # （否则只能看到"挂了个 QLabel"，证明不了在播）。
            self._niko_egg_fx = (lbl, timer, idx)
            _step()
        except Exception:
            _log.exception('Niko 的家彩蛋：爆炸特效启动失败（忽略，不影响进门判定）')

    def interact_scene_prop(self):
        """交互请求的唯一入口（对应原作的 `scr_interact()`）。

        ★ 第55轮改动：**按灵魂的位置选目标**（用户口径「灵魂…相当于这也是一个
        有互动的实体」）。

        在此之前这里是"老实按场景登记顺序取第一个"，理由是本产品**没有**"宠物站在
        房间哪个位置"这个信息。★ 那个理由现在**不成立**了 —— 灵魂有屏幕坐标，
        而"屏幕 → 房间世界坐标"的映射早就存在（`_pet_target_rect` 的逆 =
        `soul_entity.screen_to_room`），物件坐标也一直在数据里（`objects[].pos`，
        与 `room_rect` 同一套逻辑坐标，已实证）。

        ★★★ 第88轮：**换成原作的"射线检测"**（`npc_interact` 模块 + 缺口 I6/I3）。
        --------------------------------------------------------------
        原作 `obj_mainchara_Step_0` 的交互**不是**"谁近就交互谁"，而是：
        **看主角当前朝向 → 在那一边开一条矩形 → 命中矩形里的可交互物**。
        旧实现（第55轮）是"点对点最近距离" ⇒ **背对着人按 E 也会交互到他**，
        与原作手感不符。

        本轮的顺序（**先近后远、先人后物**）：
          ① **NPC**（`npc_bodies` 在场者）—— 用射线矩形选；命中 ⇒ 让他转向主角
             + 走既有 `npc_speak('')` 通道说话（I3）；
          ② 没有 NPC 命中 ⇒ 退回**场景物件**（`item_props`）——
             ★ 也改用**射线**（与 NPC 同一套几何），不再用"点对点最近"；
          ③ 连物件也没命中 / 拿不到坐标 ⇒ 退回旧的"按灵魂位置选最近"，
             再不行才是"登记顺序第一个"（逐级降级但**每一级都记日志**）。

        为什么 NPC 优先于物件：原作里 NPC 是 `obj_interactablesolid`
        （**实心**可交互物，`thisinteract = 2` 优先级更高），场景摆件是
        `obj_interactable`（普通，`= 1`）。所以"两者都在射线里"时该先交互 NPC。
        """
        # ---- ① NPC 优先（第88轮 I3/I6）----
        try:
            hit = self._npc_interact_pick()
        except Exception as e:
            _log.debug('NPC 射线交互探测异常（退回物件）: %s', e)
            hit = None
        if hit is not None:
            npc_id, face, why = hit
            self._npc_face_actor(npc_id, face)
            ok = self._npc_interact_speak(npc_id)
            _log.info('交互 ⇒ NPC %s（%s；转向=%s）：%s',
                      npc_id, why, face,
                      '搭话了' if ok else '什么也没发生')
            return ok

        # ---- ② 场景物件（射线；命中不了才降级）----
        props = getattr(self, 'item_props', None) or []
        if not props:
            _log.info('交互请求：当前场景 %s 没有可交互物',
                      getattr(self, 'current_scene', None))
            return False
        prop = None
        why = ''
        # ★★★ 第118轮（第219轮移植）：**桌面场景先按"看得见的那扇门"选**（屏幕距离），
        #   不再走房间坐标。真因（第118轮真机探针）：桌面上的灵魂恒停 (2487,1500)
        #   （右下角）⇒ 射线永远从右下角出发、永远打不到门 ⇒ 降级成"离灵魂最近" = 门 D。
        #   桌面上用户能看到的实体是 Ralsei 本人，门也画在屏幕坐标里 ⇒ 就在屏幕坐标里
        #   量距离：**宠物窗口矩形 ↔ 门矩形**（`door_reveal.rect_gap`，与渐显同一把尺）。
        try:
            dpick = self._desktop_door_pick(props)
        except Exception as e:
            _log.debug('桌面门选取异常（退回房间坐标路径）: %s', e)
            dpick = None
        if dpick is not None:
            prop, why = dpick
        if prop is None:
            try:
                pick = self._npc_interact_pick_prop(props)
            except Exception as e:
                _log.debug('物件射线探测异常（退回最近距离）: %s', e)
                pick = None
            if pick is not None:
                prop, why = pick
        if prop is None:
            # ---- ③ 逐级降级：旧的"按灵魂位置选最近"→"登记顺序第一个" ----
            prop, why = self._soul_pick_prop(props)
            if prop is None:
                prop = props[0]
                why = '%s ⇒ 退回登记顺序第一个' % why
        # ★★★ 第112轮：**把"谁在交互"传给可交互物**（此前这里不传，恒为 None）。
        #   用户口径「niko 的家确保只是除了用户（灵魂）不可以进去其他人都能进去哦」
        #   —— 要让门能分辨发起者，`actor` 必须真的传下去。
        #   ★ 主体名 = `'soul'`（灵魂可见时）/ `'pet'`（灵魂不可见 ⇒ 是桌宠本人在点）。
        #     `'soul'` 正是 `niko_home._USER_SUBJECTS` 里的成员 ⇒ 会被判成"用户"。
        #   ★ `'pet'` **不在**该集合里 ⇒ 桌宠本人点 Niko 家门 = **放行**
        #     （严格按用户逐字："除了用户（灵魂）"，桌宠 Ralsei 属于"其他人"）。
        #   ★ 绝不让 actor 传错导致异常：整段在 try 里，判不出就退回 None
        #     （None 在 `can_enter` 里 = 放行 ⇒ 保守侧仍是"不挡人"）。
        _actor = None
        try:
            # ★★★ 第118轮改（第219轮移植）：**桌面上发起交互的是"桌宠本人"，不是灵魂**。
            #   桌面场景里 `_soul_visible()` 为真（灵魂覆盖层窗口是显示的），但那个灵魂
            #   屏幕上根本看不见（其屏幕坐标恒停右下角）⇒ 于是「Niko 的家」永远被判成
            #   "用户（灵魂）发起" ⇒ 永久拒绝，三连确认彩蛋一次都触发不了。
            #   用户口径是「除了用户（灵魂）不可以进去，其他人都能进去」；桌面上
            #   用户看到/操作的是 Ralsei 本人 ⇒ 主体 = `'pet'` 才是实话。
            #   非桌面场景不动（那里灵魂真的是可操作实体）。
            if self._scene_is_desktop_scene():
                _actor = 'pet'
            else:
                _actor = 'soul' if self._soul_visible() else 'pet'
        except Exception as e:
            _log.debug('交互主体名判定失败（按 None 处理）: %s', e)
            _actor = None
        ok = bool(prop.interact(_actor))
        _log.info('交互 ⇒ %s（本场景共 %d 件可交互物；%s）：%s',
                  prop.describe(), len(props), why,
                  '发生了' if ok else '什么也没发生')
        return ok

    # ---------------------------------------------------------------- 射线交互（第88轮）
    def _pet_screen_rect(self):
        """★ 第219轮（自第118轮移植并适配）：宠物窗口在**屏幕像素**里的矩形 `(l, t, r, b)`。

        ★ 为什么是"窗口矩形"而不是 `_camera_target_rect()`：那个是**视角锚点**
          （优先灵魂，桌面上的灵魂恒停右下角 ⇒ 拿它当"实体"就是个冻结值）。
          用户在桌面上看到/操作的是 Ralsei 本人 ⇒ 近不近由**宠物本人**量。
          窗口中心 = 绘制中心，窗口矩形 = 此刻真正占的像素。
        ★ 拿不到 / 尺寸为 0 ⇒ `None`（不伪装成 0 矩形）。
        """
        try:
            x = float(self.x())
            y = float(self.y())
            w = float(self.width())
            h = float(self.height())
            if w <= 0.0 or h <= 0.0:
                return None
            return (x, y, x + w, y + h)
        except Exception as e:
            _log.debug('取宠物屏幕矩形失败（桌面门选取退回房间坐标路径）: %s', e)
            return None

    def _desktop_screen_doors(self):
        """★ 第219轮（自第118轮移植并适配）：**屏幕上**四扇门的矩形表 `{oid: (x, y, w, h)}`。

        数据源 = `_rewrite_desktop_door_rects()` 本帧刚写进 plan 的 rect
        （第201轮起门贴屏幕四边，`rect` 就是实际画出来的屏幕坐标 —— 单一真源）。
        还没画过 / 不在桌面 ⇒ 空表（调用方退回原路径）。
        """
        try:
            rects = self.__dict__.get('_desktop_door_rects') or {}
            return dict(rects) if isinstance(rects, dict) else {}
        except Exception as e:
            _log.debug('取桌面门屏幕矩形表失败（已忽略）: %s', e)
            return {}

    def _desktop_door_pick(self, props):
        """★ 第118轮（第219轮移植）：桌面场景里，按**画在屏幕上的那道门**离宠物多近来选一件。

        返回 `(prop, 说明)`；不适用（非桌面 / 没有门 prop / 取不到几何）⇒ `None`
        （调用方按原路径继续，**行为零变化**）。

        ★ 为什么桌面必须另起一条（第118轮真机探针实证，不是猜）
        --------------------------------------------------------
        ① 交互的"实体"取灵魂，而桌面上的灵魂**恒停 (2487,1500)**（右下角）；
        ② 射线永远从右下角出发 ⇒ 打不到房间四角的门 ⇒ 降级"离灵魂最近" = 门 D
           （`desktop.json` 的 `pos`(140,42) 恰是离右下角最近的那个）⇒ 站到
           **任何一扇门**上按 E 都进三角符文；
        ③ 而门自第112轮续四起就**画在屏幕坐标**里（第201轮起贴屏幕四边）——
           与 `desktop.json` 里的 `pos` 早已不是一回事。
        ⇒ 只能按**屏幕几何**量：宠物窗口矩形 ↔ 门矩形（`door_reveal.rect_gap`，
          与门渐显同一把尺）。门矩形取 `_desktop_screen_doors()` 里**本帧刚改写**
          的那份（= 实际画出来的位置，单一真源）。
        ★ 只对**桌面**生效：别的场景里灵魂是真正在动的实体，原路径是对的。
        """
        try:
            if not self._scene_is_desktop_scene():
                return None
            state = self.__dict__.get('_scene_state')
            objs = getattr(state, 'objects', None)
            if not isinstance(objs, (list, tuple)) or not objs:
                return None
            if not props:
                return None
            doors = self._desktop_screen_doors()
            if not doors:
                return None
            pet = self._pet_screen_rect()
            if pet is None:
                return None
            best = None
            for p in props:
                i = self._soul_prop_index(getattr(p, 'key', None))
                if i is None or i >= len(objs):
                    continue
                o = objs[i]
                if not isinstance(o, dict):
                    continue
                r = doors.get(o.get('id'))
                if not isinstance(r, (list, tuple)) or len(r) != 4:
                    continue
                try:
                    x, y, w, h = (float(r[0]), float(r[1]), float(r[2]), float(r[3]))
                except (TypeError, ValueError, IndexError):
                    continue
                letter = door_reveal_mod.door_letter_of_local(o.get('src')) or '?'
                gap = door_reveal_mod.rect_gap(pet, (x, y, x + w, y + h))
                if best is None or gap < best[0]:
                    best = (gap, letter, p)
            if best is None:
                return None
            return (best[2],
                    '桌面门 %s（宠物↔门 屏幕间距 %.0f px）' % (best[1], best[0]))
        except Exception as e:                                   # noqa: BLE001
            _log.debug('桌面门选取异常: %s', e)
            return None

    def _npc_interact_actor_room_xy(self):
        """**发起交互的那个实体**的房间坐标 `(x, y)`；拿不到 ⇒ `None`（不猜）。

        ★ 优先灵魂（用户口径「灵魂…相当于这也是一个有互动的实体」），
          灵魂不可见时用桌宠本身。
        ★ 坐标口径与 `_soul_pick_prop` **完全一致**（同一套 `screen_to_room` +
          同一个 `room_rect`）—— 两处各写一遍迟早分叉（本项目最贵的坑）。
        """
        try:
            soul = getattr(self, 'soul', None)
            if soul is not None and self._soul_visible():
                c = soul.state.center()
                pt = soul_entity_mod.screen_to_room(
                    c[0], c[1], self._soul_room_rect(), self._virtual_screen_size())
                if pt is not None:
                    return (float(pt[0]), float(pt[1]))
        except Exception as e:
            _log.debug('取交互发起者房间坐标失败: %s', e)
        # ★ 第244轮（全量审查 · 中）：灵魂不可见时按本方法 docstring **用桌宠本身**
        #   （与 `_pet_target_rect` 同一条屏幕→房间映射：窗口中心 → 房间坐标）。
        #   原来这里直接 `return None` ⇒ 房间内收起灵魂后 Z/E 交互全哑。
        try:
            w = max(1, self.width())
            h = max(1, self.height())
            p = self.pos()
            pt = soul_entity_mod.screen_to_room(
                p.x() + w / 2.0, p.y() + h / 2.0,
                self._soul_room_rect(), self._virtual_screen_size())
            if pt is not None:
                return (float(pt[0]), float(pt[1]))
        except Exception as e:
            _log.debug('取桌宠交互发起者房间坐标失败: %s', e)
        return None

    def _npc_interact_facing(self):
        """发起交互者的当前朝向（原作 `global.facing`）。

        ★★ 第88轮口径（**如实标注：这是本项目的临时实现，不是原作的精确等价**）：
        ----------------------------------------------------------------------
        原作 `global.facing` 是**独立的持久状态**（`0/1/2/3`），由 `press_*`
          在 `obj_mainchara_Step_0` 里单独维护 —— **按一下方向键就记住**，
          松开后仍保持。
        本项目**没有**这个状态（灵魂 `SoulState` 只有按键集合 `_pressed`，
          松开即清）。所以这里用两级来源：
            ① **正在按着方向键** ⇒ 用那个方向（`SoulState.direction()`）；
            ② 否则 ⇒ `self._interact_facing`（宿主在按键时记下的**最近一次**方向）。
        ② 那个字段由 `keyPressEvent` 维护（见那里）；它**等价于**原作的持久
          `global.facing`（"按过一次就记住"）。
        ★ 初始无值 ⇒ `down`（原作 `obj_mainchara` 的初始朝向也是 down）。
        """
        try:
            soul = getattr(self, 'soul', None)
            st = getattr(soul, 'state', None) if soul is not None else None
            if st is not None:
                dx, dy = st.direction()
                if dx or dy:
                    f = npc_interact_mod.facing_toward(0.0, 0.0, dx, dy)
                    if f in npc_interact_mod.FACINGS:
                        return f
        except Exception:
            pass
        f = getattr(self, '_interact_facing', None)
        if f in npc_interact_mod.FACINGS:
            return f
        return npc_interact_mod.FACE_DOWN

    def _npc_interact_darkzone(self):
        """当前是明世界还是暗世界（原作 `global.darkzone`）。

        ★ 真源 = `scene_system.world_of_scene`（与第85轮 I2 速度表**同一处**）——
          不另判一遍，否则"暗世界里射线没加长、速度却按暗世界算"。
        """
        try:
            # ★ 第243轮：同上 —— 传 `_scene_state`（SceneState），不是 `current_scene` 字符串。
            w = scene_system_mod.world_of_scene(self.__dict__.get('_scene_state'))
            if w == 'dark':
                return npc_interact_mod.DARKZONE_DARK
        except Exception as e:
            _log.debug('判明暗世界失败（按光世界处理）: %s', e)
        return npc_interact_mod.DARKZONE_LIGHT

    def _npc_interact_candidates(self):
        """射线可命中的**在场 NPC** `{id: {'x','y','hw','hh'}}`。

        ★ 只取 `npc_bodies`（= 当前场景、已过世界门控的在场者）——
          与 `_npc_life_ids` 同一真源，不另立一份"谁能被交互"的名单。
        ★ 坐标 = 房间逻辑坐标（`Body.x/y`），与发起者同一空间。
        ★ 半宽半高用 `npc_interact` 的统一口径（本项目尚无逐角色精灵尺寸表）。
        """
        out = {}
        bodies = getattr(self, 'npc_bodies', None) or {}
        for nid, b in bodies.items():
            try:
                out[nid] = {'x': float(b.x), 'y': float(b.y),
                            'hw': npc_interact_mod.ACTOR_HALF_W,
                            'hh': npc_interact_mod.ACTOR_HALF_H}
            except (TypeError, ValueError, AttributeError):
                continue
        return out

    def _npc_interact_pick(self):
        """射线选一个 NPC。返回 `(npc_id, 他该转的朝向, 说明)`；没命中 ⇒ `None`。

        ★ 桌宠失焦 / 不在房间场景（如桌面）⇒ 直接 `None`（桌面没有射线交互）。
        """
        if getattr(self, 'current_scene', None) in (None, npc_system_mod.DESKTOP_SCENE):
            return None
        actor = self._npc_interact_actor_room_xy()
        if actor is None:
            return None
        cands = self._npc_interact_candidates()
        if not cands:
            return None
        res = npc_interact_mod.resolve(
            actor, self._npc_interact_facing(), cands,
            darkzone=self._npc_interact_darkzone())
        if res.get('target') is None:
            return None
        why = '射线命中（%s）' % npc_interact_mod.describe(res.get('rect'))
        return (res['target'], res.get('face'), why)

    def _npc_interact_pick_prop(self, props):
        """射线选一件场景物件。返回 `(prop, 说明)`；没命中 ⇒ `None`。

        ★ 复用 `_soul_pick_prop` 的**坐标取法**（`_prop_room_pos`：objects 下标 + `pos`，
          第222轮起 OneShot 虚拟门回退用它自带的 `pos`），
          只是把"选最近的"换成"命中的"。**绝不**另建一套坐标来源。
        """
        actor = self._npc_interact_actor_room_xy()
        if actor is None:
            return None
        state = self.__dict__.get('_scene_state')
        objs = getattr(state, 'objects', None)
        # ★ 第222轮（X3-A）：不再因 objects 为空提前返回 —— 虚拟门自带 `pos`
        #   （`_prop_room_pos` 第②路），照常进射线候选。
        cands = {}
        by_key = {}
        for p in props:
            key = getattr(p, 'key', None)
            pos = self._prop_room_pos(p, objs)
            if pos is None:
                continue
            cands[key] = (float(pos[0]), float(pos[1]))
            by_key[key] = p
        if not cands:
            return None
        rect = npc_interact_mod.ray_rect(
            actor[0], actor[1], self._npc_interact_facing(),
            darkzone=self._npc_interact_darkzone())
        key, _box = npc_interact_mod.pick_nearest(cands, rect, actor[0], actor[1])
        if key is None:
            return None
        return (by_key.get(key), '射线命中（%s）' % npc_interact_mod.describe(rect))

    def _npc_face_actor(self, npc_id, face):
        """让被交互的 NPC **转向主角**（第88轮 I3；原作 `with (obj) { facing = 3; }`）。

        ★ 只改运行时 `Body.facing`，**不写回** `_placement.json`（朝向是**瞬时**的，
          下次换场景本来就重置 —— 原作也是每帧按 `dfacing`/交互态重设）。
        ★ 拿不到 `face`（两人重合）⇒ 保持原朝向（不编一个）。
        """
        if not face:
            return False
        body = (getattr(self, 'npc_bodies', None) or {}).get(npc_id)
        if body is None:
            return False
        try:
            body.facing = face
            # ★ 第230轮（I9）：记下「保持到什么时候」—— 过 `NPC_FACE_HOLD` 秒回落。
            try:
                hold = getattr(self, '_npc_face_hold', None)
                if not isinstance(hold, dict):
                    hold = {}
                    self._npc_face_hold = hold
                hold[npc_id] = float(getattr(RalseiPet, 'NPC_FACE_HOLD', 6.0))
            except Exception:
                pass
            return True
        except Exception as e:
            _log.debug('NPC %s 转向失败: %s', npc_id, e)
            return False

    def _npc_face_pair(self, a, b):
        """★ 第230轮（I3 用户纠正）：**说话时看向对方** —— 两个在场的人互相转头。

        用户口径（逐字）：「他们只是在说话的时候会看向对方而不是说一直看着
        主角，那样太诡异了一点吧」。
        ★ 只改运行时 `Body.facing`（不写回 `_placement.json`）；两人不在场 /
          重合 ⇒ 不动（不编朝向）。
        """
        if a == b:
            return False
        bodies = getattr(self, 'npc_bodies', None) or {}
        ba, bb = bodies.get(a), bodies.get(b)
        if ba is None or bb is None:
            return False
        try:
            dx = float(bb.x) - float(ba.x)
            dy = float(bb.y) - float(ba.y)
        except Exception:
            return False
        if dx == 0.0 and dy == 0.0:
            return False
        fa = npc_interact_mod.facing_toward(0.0, 0.0, dx, dy)
        fb = npc_interact_mod.facing_toward(0.0, 0.0, -dx, -dy)
        ok = False
        for nid, face in ((a, fa), (b, fb)):
            if face:
                ok = self._npc_face_actor(nid, face) or ok
        return ok

    def _npc_interact_speak(self, npc_id):
        """被交互的 NPC 搭话（第88轮；**复用** `npc_speak` 这条唯一生成路径）。

        ★ 传空串 = "被搭话"，与原作 User Event 0 里 `global.msg[0] = ...` 的
          语义等价（原作的台词是**写死的固定句**，本项目让 7B 现场生成 ——
          用户口径「用 7B 目的就是让他贴合人物」）。
        ★ **不另起一条生成路径**（第86轮 B6 的同一条纪律）：走 `npc_speak`。
        """
        def _on_reply(reply):
            try:
                # 走既有的 NPC 气泡/对话通道（`_npc_say_line` 是全项目唯一出口，
                # 说话人 = npc_id，不会串成"雷尔赛替他说"）。
                cb = getattr(self, '_npc_say_line', None)
                if callable(cb):
                    cb(npc_id, reply)
                elif reply:
                    _log.info('NPC %s 被交互后回话：%s', npc_id, reply)
            except Exception as e:
                _log.debug('NPC 被交互回话展示失败: %s', e)
        try:
            return bool(self.npc_speak(npc_id, '', _on_reply))
        except Exception:
            _log.exception('NPC %s 交互搭话发起异常', npc_id)
            return False


    # ---------------------------------------------------------------- 场景走动（R0-1）
    def travel_to_scene(self, target):
        """★ 第76轮 R0-1：「走到某个场景去」的**用户可见入口**（右键菜单 / 聊天）。

        这是本项目的"最贵坑"收口 —— 第45轮把 ①②③（意图→定位→寻路）写好了，
        但 `follow_route` **零调用**，于是"能看懂世界、不能走动"。本方法就是
        那个缺失的调用方。

        ★ 三条纪律（与 `scene_controller.travel_to` 同源，此处只做**宿主侧**的事）：
          1. 一切换都走 `scene.switch()`（内部校验场景登记在案）—— **不绕门禁**；
          2. 失败**如实说**，用 AI 回复通道告诉用户"去不了、为什么"，
             绝不静默、也绝不伪造"到了"；
          3. 成功只报事实（到了哪个场景、走了几跳），不编造沿途细节。

        :return: 是否真的换了场景。
        """
        try:
            if getattr(self, 'scene', None) is None:
                _log.info('走动请求被忽略：场景系统未就绪')
                return False
            before = self.__dict__.get('current_scene')
            # ★ 第182轮：**出门那一拍**掷一次隐藏房骰（原作 `Alarm_2` 的 1/50）。
            #   放在算路之前：命中就把目标换成隐藏房，后面的过渡/寻路/收尾
            #   全都自然作用在"真要去的地方"上，不用在三条路径里各改一遍。
            target = self._maybe_divert_to_hidden(before, target)
            # ★★★ 第109轮「原作式场景过渡」：先**算好**目的地，再用过渡包住换房。
            #   为什么不直接 `travel_to` 再补过渡：换房是同步的，等它跑完画面早已
            #   跳变，再补一层"淡入"就会**先瞬变后淡入**（顺序反了，用户看得见）。
            #   ⇒ 必须"先淡出 → 再在 α=1 那一拍换房 → 再淡入"（原作 `Alarm_2` 的序）。
            target_sid = self._resolve_travel_target(target)
            if target_sid and target_sid != before \
                    and self.request_scene_transition(
                        target_sid, on_done=self._travel_after_transition):
                # 已进入过渡：真正的换房在 `_advance_scene_transition` 的
                # 'out'→'in' 那一拍执行（见 `_do_scene_transition_swap`）。
                _log.info('走动请求已转为**带过渡**执行 ⇒ %s', target_sid)
                return True
            return self._travel_commit(target, before)
        except Exception:
            _log.exception('走动处理异常（已忽略，宠物照常运行）')
            return False

    def _resolve_travel_target(self, target):
        """**只算**目的地 scene_id（不换房），供过渡入口先拿目标。

        ★ 为什么要单独一步：过渡必须在**换房之前**开始（先淡出），所以目标
          必须在"还没换"的时候就能算出来。`scene.travel_to` 是"算 + 换"一体的，
          不能直接用它（用它就已经换完了）。
        ★ 复用与 `travel_to` **同一条**定位/寻路逻辑（不另写一份规则）：
          先 `plan_route_to`，不可用退 `resolve_destination`。
        ★ 算不出 / 有歧义 ⇒ 返回 None（调用方走老路径，由 `travel_to` 如实报错）。
        """
        try:
            scene = getattr(self, 'scene', None)
            if scene is None:
                return None
            plan = {}
            try:
                plan = scene.plan_route_to(target) or {}
            except Exception:
                plan = {}
            if plan.get('ok') and plan.get('scene_id'):
                return plan.get('scene_id')
            rv = scene.resolve_destination(target) or {}
            if rv.get('ok') and rv.get('scene_id') and not rv.get('ambiguous'):
                return rv.get('scene_id')
            return None
        except Exception:
            _log.debug('过渡前置定位失败（回落老路径）', exc_info=True)
            return None

    def _travel_after_transition(self, ok):
        """过渡换房那一拍的回调：把"走完了"这件事按老路径收尾（报告 + 钩子）。

        ★ 只在成功时收尾：失败由 `_do_scene_transition_swap` 记日志，这里不重复报
          （否则用户会收到两条矛盾的提示）。
        """
        if not ok:
            return
        try:
            self._travel_feedback_done()
        except Exception:
            _log.exception('过渡后走动收尾异常（已忽略）')

    def _travel_feedback_done(self):
        """走动成功后的**统一收尾**（过渡路径与直连路径共用）。

        含：重算明/暗世界（第85轮 I2）+ 一句"到了哪儿"的如实反馈。
        """
        try:
            self._possession_sync_world()
        except Exception:
            _log.exception('走动收尾：同步世界失败（已忽略）')
        try:
            sid = self.__dict__.get('current_scene')
            scene = getattr(self, 'scene', None)
            name = ''
            try:
                name = scene.description() if scene is not None else ''
            except Exception:
                name = ''
            _log.info('走动完成 ⇒ %s（%s）', sid, name)
        except Exception:
            pass
        # ★ 第182轮：落地后**才**给隐藏房记账（"真到了"才算发现）。
        #   放在这里而不是切换点，是因为两条路径都汇到这一个收尾。
        try:
            self._commit_hidden_seen()
        except Exception:
            _log.exception('隐藏房记账入口异常（已忽略）')
        # ★★★ 第184轮：同上理由 —— 落地后才给**门控**记账（"真站进去了"
        #   才算过了那一拍）。放同一个收尾点，两条换房路径都覆盖到。
        try:
            self._commit_gate_marks()
        except Exception:
            _log.exception('门控记账入口异常（已忽略）')

    # ------------------------------------------------- 隐藏房（第182轮）
    #: 已发现隐藏房的落盘文件（相对 `data_store` 的数据根）。
    #: 不进 vault（`E:\RalseiMemory\`）：那是**角色记忆**；这个是"这局世界探索到哪"
    #: 的边角状态，丢了顶多再撞一次那间房，不值得占角色记忆的位置。
    HIDDEN_SEEN_FILE = 'hidden_rooms_seen.json'

    def _hidden_seen_path(self):
        """已发现账本的绝对路径。**每次现取**（`data_store` 的根可能在运行期迁移）。"""
        import data_store
        return data_store.app_file(RalseiPet.HIDDEN_SEEN_FILE)

    def _hidden_seen(self):
        """读已发现账本 `{scene_id: {'at': iso}}`。**永不抛**：坏文件当空账。

        ★ 为什么坏文件要当空账而不是报错停下：这只是一层"别重复撞同一间房"的
          体验优化，读不出来最多多撞一次；而抛出去会让**整个走动**失败，
          那是拿小好处换大坏处。
        """
        try:
            import json
            path = self._hidden_seen_path()
            if not os.path.isfile(path):
                return {}
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except Exception as e:
            _log.debug('隐藏房账本读取失败（按空账处理）: %s', e)
            return {}

    def _maybe_divert_to_hidden(self, from_scene, target, door=None):
        """站在 `from_scene`、正要出门 ⇒ 掷骰决定要不要改去隐藏房。返回（可能改过的）目标。

        ★ 第182轮。原作形状：门对象的 `Alarm_2` 里
          `if (room == room_xxx) { if (ceil(random(50)) == 50 && !flag) room_goto(man) }`
          —— 概率**从数据来**（`_hidden_rooms[].probability`，ch1/ch2 都 = 0.02 = 1/50），
          不在代码里写死，也不在这里改数据。

        ★ 第185轮：多一个 `door`。原作的 1/50 条件挂在**某一扇门**的对象上
          （ch1 是 `obj_doorX_musfade`＝字母 X，ch2 是 `obj_doorw_musfade`＝字母 W），
          所以"从这间房的**任意**门出去都掷"是错的 —— 那会让走另一扇门的人
          也被扔进隐藏房。`door=None`（不知道是哪扇门，例如从菜单直接去某场景）
          ⇒ 带 `when_door` 的登记一律不掷（fail-closed，见 `pick_hidden`）。

        ★ 命中后**不立即记账**：真站进去了才算"发现过"（见 `_commit_hidden_seen`）。
          否则 `switch` 失败时会把没去成的房记成已发现 ⇒ 那扇门**永远消失**，
          而且没有任何报错 —— 是典型的静默降级（设计律 1）。
        """
        try:
            routes = self.__dict__.get('_scene_routes') or {}
            hidden = routes.get('hidden') or []
            if not hidden or not from_scene:
                return target
            import scene_routing
            hit = scene_routing.pick_hidden(hidden, from_scene, self._hidden_seen(),
                                            door=door)
            if not hit:
                return target
            sid = scene_routing.hidden_key(hit)
            if not sid:
                return target
            self.__dict__['_hidden_pending'] = sid
            _log.info('隐藏房掷骰命中 ⇒ 改去 %s（原本要去 %s，p=%s）',
                      sid, target, hit.get('_probability'))
            return sid
        except Exception:
            _log.exception('隐藏房判定异常（已忽略，照常走原目标）')
            return target

    def _commit_hidden_seen(self):
        """**真的站进隐藏房了**才记账。返回是否记了。

        ★ 判据是"当前场景 == 待记账的隐藏房"，而不是"掷骰命中过" ——
          前者是事实，后者只是意图（中间隔着 `switch`、过渡、甚至用户取消）。
        """
        try:
            sid = self.__dict__.pop('_hidden_pending', None)
            if not sid:
                return False
            cur = self.__dict__.get('current_scene')
            if cur != sid:
                _log.info('隐藏房未到位（当前 %s ≠ %s）⇒ 不记账', cur, sid)
                return False
            seen = self._hidden_seen()
            if sid in seen:
                return False
            import json
            import time
            seen[sid] = {'at': time.strftime('%Y-%m-%dT%H:%M:%S')}
            path = self._hidden_seen_path()
            parent = os.path.dirname(path)
            if parent and not os.path.isdir(parent):
                os.makedirs(parent, exist_ok=True)
            tmp = path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(seen, f, ensure_ascii=False, indent=2, sort_keys=True)
            os.replace(tmp, path)          # 原子替换：写一半断电也不会留半个 JSON
            _log.info('隐藏房已发现并锁定 ⇒ %s（此后再不会掷中它）', sid)
            return True
        except Exception:
            _log.exception('隐藏房记账失败（已忽略，最多下次再撞一次）')
            return False

    # ------------------------------------------------- 门控（第184轮）
    def _commit_gate_marks(self):
        u"""**真的站进了某个场景**之后，按 `_gates` 的登记写账。返回写了几个。

        ★ 判据是"当前场景"而不是"刚走过哪扇门" —— 与第182轮隐藏房同口径：
          门指向哪儿只是**意图**，`switch` 失败 / 过渡被取消都可能没到位；
          按意图记账会让这条门控**提前**换支，而且没有任何报错。

        ★ 写的是 `plot_mark` 的账（`plot:` 前缀由 `mark_key` 自动补）。
          `plot_mark` 此前**零调用方**（等于死设施），本轮把第一处真实消费接上。

        ★ 失败只记日志：这只是一笔"下一扇门走哪一支"的账，丢了最多下次还走旧支；
          抛出去会把整次走动拖挂，得不偿失。
        """
        try:
            sid = self.__dict__.get('current_scene')
            if not sid:
                return 0
            routes = self.__dict__.get('_scene_routes')
            if not isinstance(routes, dict):
                return 0
            import scene_routing
            marks = scene_routing.gate_marks_on_arrival(routes.get('gates') or [], sid)
            n = 0
            for m in marks:
                if self.is_plot_done(m):
                    continue
                if self.mark_plot_done(m, note=u'第184轮门控：到过 %s' % sid):
                    n += 1
                    _log.info('门控记账 ⇒ %s（此后该门改走另一支）', m)
            return n
        except Exception:
            _log.exception('门控记账失败（已忽略）')
            return 0

    def _travel_commit(self, target, before):
        """**老路径**：同步走完（不带过渡 / 过渡被拒时的回落）。语义与第76轮一致。"""
        try:
            rv = self.scene.travel_to(target)
            sid = (rv or {}).get('scene_id')
            if (rv or {}).get('ok') and sid and sid != before:
                # ★ 第106轮：把**真的走过的**逐跳路径也报出来（用户口径
                #   「完整的走过去……不是瞬移」）。`walked` 是 `walk_steps()`
                #   每跳 `switch` 成功后记下的场景序列 ⇒ 它非空就说明**真的走了**，
                #   而不是"算完一步到位"。日志里带上它，事后查录像时有据可依。
                walked = (rv or {}).get('walked') or []
                _log.info('走动 ⇒ %s（route=%s，%d 跳，实走 %d 间：%s）',
                          sid, rv.get('route'), rv.get('hops') or 0,
                          len(walked) or 1,
                          ' → '.join(str(x) for x in walked) if walked else '(单跳)')
                # ★ 第85轮 I2 + 第109轮：收尾统一走 `_travel_feedback_done`
                #   （重算明/暗世界 + 记一条"到了哪儿"）—— 与过渡路径共用同一份逻辑，
                #   避免"两条路径各收一次尾、迟早分叉"。
                self._travel_feedback_done()
                return True
            if (rv or {}).get('ok'):
                # 已经在目标场景 / 目标就是当前场景 ⇒ 不算失败，但不是"换了"。
                _log.info('走动：目标 %s 已是当前场景（未搬动）', sid)
                return False
            why = (rv or {}).get('error') or '原因不明'
            _log.info('走动失败：%s ⇒ %s', target, why)
            self._travel_feedback_fail(target, rv or {})
            return False
        except Exception:
            _log.exception('走动处理异常（已忽略，宠物照常运行）')
            return False

    def _travel_feedback_fail(self, target, rv):
        """走动失败时**明确告诉用户**（不静默）。

        ★ 为什么走对话气泡而不是状态栏：本项目的"说话"只有一条出口
          （`dialogue_ui.add_dialogue`），另开一条迟早分叉（同 `_item_menu_message`）。
        ★ 为什么带上候选：多解时用户需要知道"你说的是哪一个" ——
          这正是 `resolve_target` 不肯替人决定的理由。
        """
        try:
            if rv.get('ambiguous'):
                cands = rv.get('candidates') or []
                names = '、'.join((c.get('name') or c.get('scene_id') or '?')
                                  for c in cands[:5])
                text = '* 有好几个地方都叫「%s」：%s……你想去哪一个？' % (target, names)
            else:
                text = '* 我不知道怎么去「%s」。（%s）' % (target, rv.get('error') or '')
            self._item_menu_message(text)
        except Exception:
            _log.exception('走动失败提示弹出失败（已忽略）')

    # ---------------------------------------------------------------- 键盘
    def keyPressEvent(self, event):                       # noqa: N802 (Qt 命名)
        """窗口级键盘入口 —— ★ **裸 `S` 开菜单、方向键操控灵魂，都从这里进来**。

        为什么不是全局热键注册裸 `S`：`RegisterHotKey` 不带修饰键时是**系统级抢占**，
        注册了裸 `S`，用户在任何程序里都打不出那个字母。所以裸 `S` 只在
        宠物窗口有焦点时生效（正好等同"游戏里按 S"的手感），
        而无焦点的场景由 `Ctrl+Alt+S`（见 `global_hotkey.HOTKEY_DEFAULT_MENU`）覆盖。

        ★ 第55轮追加：**方向键 = 操控灵魂**（用户口径「键盘可操控移动」）。
          为什么是方向键而不是 WASD：`S` 已经是菜单键，`W/A/D` 将来也可能被占
          —— "一个键两个意思"是本项目反复踩过的坑；而方向键在本项目里
          **零占用**（`global_hotkey.vk_for_letter` 只认字母/数字，方向键压根
          注册不了全局热键，所以不存在冲突）。
          ⚠️ 方向键仍然**只在本窗口（或灵魂窗口）有焦点时**生效 ——
          `RegisterHotKey` 不带修饰键 = 系统级抢占，全局"按住方向键移动"
          需要 low-level keyboard hook，本轮**不做**，如实写进报告。

        ⚠️ 改动面仍守最小：`S` / `E` / `Z` / 方向键 / 菜单开着，才 accept，
        其余一律 `event.ignore()` 交回默认处理（等于原行为）。

        ★★ 第82轮 R5 追加：**`Z` = 交互 / 附身**（用户口径「交互键用Z」），
          以及**方向键的归属改为"看当前操控对象"**：
            · 未附身 ⇒ 方向键归**灵魂**（第55轮既有行为，零回归）；
            · 已附身 ⇒ 方向键归**被附身角色**（`possession.press`）。
          这正是原作形状：原作主角与灵魂读的是**同一组** `obj_time.*` 布尔
          （`obj_mainchara_Step_0` / `obj_heart_Step_0`），"操控谁"只切换消费方。
        """
        try:
            from PyQt5.QtCore import Qt as _Qt
            key = event.key()
            ui = getattr(self, 'item_menu_ui', None)
            menu_open = bool(ui is not None and ui.is_open())
            # ★ 方向键的归属：**附身优先**（已附身 ⇒ 归角色），否则归灵魂。
            #   两者互斥（附身时灵魂已收起），所以不会"两边都在动"。
            #   菜单开着时归菜单（菜单是"模态浮层"，此刻用户意图明确在菜单里）。
            if not menu_open:
                # ★★ 第85轮 I1：**Shift = 跑**（原作 `button2_h()` = `run`）。
                #   只发给附身状态机 —— 原作跑键是**主角**的属性（`runtimer`/`wspeed`
                #   都长在 `obj_mainchara` 上），灵魂没有跑动这回事
                #   （`obj_heart` 只有 `global.sp`）。所以未附身时 Shift **不接管**
                #   （`event.ignore()` 交回默认处理，等于原行为，零回归）。
                # ★ 键值：`Key_Shift`(0x01000020) 是**左** Shift，右 Shift 是
                #   0x01000021（Qt 无具名常量）。两个都认，否则"按右 Shift 不跑"。
                _SHIFT_KEYS = (_Qt.Key_Shift, 0x01000021)
                if key in _SHIFT_KEYS:
                    poss_r = getattr(self, 'possession', None)
                    if poss_r is not None and poss_r.is_possessing:
                        poss_r.set_running(True)
                        event.accept()
                        return
                d = soul_overlay_mod.direction_of_qt_key(key)
                if d is not None:
                    # ★ 第88轮：记下**最近一次朝向**（原作 `global.facing` 的持久语义）。
                    #   射线交互 (`_npc_interact_facing`) 读它 ⇒ "先朝哪边、再按交互键"。
                    #   放在归属分流**之前**：无论方向键最后归谁（灵魂/角色），
                    #   "我朝哪边"都是同一个事实。
                    if d in npc_interact_mod.FACINGS:
                        self._interact_facing = d
                    poss = getattr(self, 'possession', None)
                    if poss is not None and poss.is_possessing:
                        poss.press(d)
                        event.accept()
                        return
                    if self._soul_visible():
                        self._soul_press(d)
                    # ⚠️ accept **不看** `_soul_press` 的返回值：自动重复的按下
                    #    返回 False（`state.press` 对同一键幂等），但事件照样要吃掉，
                    #    否则方向键会漏回主窗口的默认处理。
                    event.accept()
                    return
            if menu_open:
                name = item_menu_ui_mod.key_name_for_qt(key)
                if name is not None:
                    self.item_menu_key(name)
                    event.accept()
                    return
                if key == _Qt.Key_S:
                    self.toggle_item_menu()
                    event.accept()
                    return
                event.ignore()
                return
            if key == _Qt.Key_S:
                self.toggle_item_menu()
                event.accept()
                return
            if key == _Qt.Key_E:
                # 与场景可交互物交互（原作的 `scr_interact()`，见 `interact_scene_prop`）。
                self.interact_scene_prop()
                event.accept()
                return
            if key == _Qt.Key_Z:
                # ★ 第82轮 R5：Z = 交互 / 附身（用户口径「交互键用Z」）。
                #   原作出处：`obj_mainchara_Step_0` 的 `control_check_pressed(0)`
                #   → `event_user(0)`（= `obj_mainchara_Other_12` 那段交互出口）。
                #
                # ★★ 第88轮拆分（**同一个 Z，按"当前操控谁"分流**）：
                #   · **已附身**（方向键归某个角色）⇒ `toggle_possession()` 交回灵魂，
                #     保持 R5 契约不变（再按一次 Z = 解除附身）。
                #   · **未附身**（方向键归灵魂）⇒ 走**场景交互**（第88轮 I6 射线）。
                #   原作也是这个形状：`button1_p()` 先看 `global.interact == 0`
                #   才去开射线 —— "能不能交互"和"操控谁"是同一个按键状态机。
                # ★ 第248轮：Ctrl+Z = **请求附身** —— 第88轮把未附身时的 Z 分给了
                #   "场景交互/搭话"之后，未附身状态就没有发起附身的入口了；Ctrl+Z
                #   专门发起（已附身时与 Z 同义 = 交回灵魂）。放在同一个 Z 分支里：
                #   "一个键一个分支"不变（第83轮 F2b 按全文数 Z 键令牌 == 1），
                #   下面第88轮 E5 钉的嵌套 if/else 也一字不动。
                if event.modifiers() & _Qt.ControlModifier:
                    self.toggle_possession()
                    event.accept()
                    return
                poss_z = getattr(self, 'possession', None)
                if poss_z is not None and poss_z.is_possessing:
                    self.toggle_possession()
                else:
                    self.interact_scene_prop()
                event.accept()
                return
            if key == _Qt.Key_G:
                # ★ 第83轮 R6：G = 请求角色带灵魂走（用户裁定「新增 G 键」）。
                #   与 Z **完全分开**：Z 是附身（方向键归角色），
                #   G 是带路（方向键仍归灵魂，角色带着灵魂走）—— 两条独立分支。
                self.toggle_escort()
                event.accept()
                return
        except Exception:
            _log.exception('keyPressEvent 处理异常（已忽略，不拖垮主窗口）')
        event.ignore()

    def keyReleaseEvent(self, event):                     # noqa: N802 (Qt 命名)
        """方向键松开 ⇒ 放开**当前操控对象**的那个方向（灵魂 or 被附身角色）。

        ⚠️ 为什么必须实现它（第55轮）：灵魂是"按键即满速、松键即停"
        —— 照抄原作 `obj_heart` Step 里 `px/py` 每帧从 0 重新赋值，
        没有任何残速。一旦收不到 release，那个方向就**永不停止**。
        （第二道防线在 `SoulOverlay.focusOutEvent`：灵魂窗口失焦时放开所有键。）

        ★ 第82轮 R5：同样要放开**被附身角色**的键 —— 与 `keyPressEvent` 对称，
          否则附身时松手角色会一直朝那个方向走（同一类 bug，换了个实体）。
        """
        try:
            # ★ 第85轮 I1：**松开 Shift ⇒ 停止跑动**（原作的 `else { run = 0; }`）。
            #   与 `keyPressEvent` 对称 —— 漏了这条，"按住 Shift 跑"就会永不减速
            #   （同一类"永不停止"bug，`keyReleaseEvent` 的 docstring 里已写过两次）。
            from PyQt5.QtCore import Qt as _QtR
            _SHIFT_KEYS_R = (_QtR.Key_Shift, 0x01000021)   # 左 / 右 Shift
            if event.key() in _SHIFT_KEYS_R:
                poss_r = getattr(self, 'possession', None)
                if poss_r is not None and poss_r.is_possessing:
                    poss_r.set_running(False)
                    event.accept()
                    return
            d = soul_overlay_mod.direction_of_qt_key(event.key())
            if d is not None:
                poss = getattr(self, 'possession', None)
                if poss is not None and poss.is_possessing:
                    poss.release_key(d)
                    event.accept()
                    return
                if self._soul_visible():
                    self._soul_release(d)
                    event.accept()
                    return
        except Exception:
            _log.exception('keyReleaseEvent 处理异常（已忽略）')
        event.ignore()

    def focusOutEvent(self, event):                       # noqa: N802 (Qt 命名)
        """宠物窗口失焦 ⇒ 放开灵魂按住的键。

        `SoulOverlay` 自己有 `focusOutEvent`，但"按住方向键的同时 Alt-Tab 切走"时
        按键事件是送给**宠物窗口**的 ⇒ 那道防线盖不到这里。
        不做这件事的后果很具体：灵魂会一直朝那个方向飞，直到用户回来再点它一次。
        （与 `SoulOverlay.focusOutEvent` 同一条道理，两处都要有。）
        """
        try:
            soul = getattr(self, 'soul', None)
            if soul is not None and soul.state.pressed():
                _log.info('宠物窗口失焦 ⇒ 放开灵魂按住的键 %s',
                          ','.join(soul.state.pressed()))
                # ★ API 事实（第84轮实测钉死，勿凭印象改）：
                #   `self.soul` 是 **`SoulOverlay`**，它**确实有** `release_all()`
                #   （内部转调 `self.state.clear_keys()`，但**外面套了 `except: return 0`**
                #     —— 静默吞异常）。所以原写法 `soul.release_all()` **能跑、不是 bug**。
                #   这里改走 `soul.state.clear_keys()` 的理由只有两条：
                #     ① 语义直指"清 `SoulState` 里按住的键"，少一层转调；
                #     ② 不经过那个静默 `except`，真出问题会冒到下面的 `_log.exception`。
                #   ⇒ 这是**等价改写**，不是修 bug（初版误判为 AttributeError，已纠正）。
                soul.state.clear_keys()
        except Exception:
            _log.exception('focusOutEvent 处理异常（已忽略）')
        # ★ 第82轮 R5：失焦时同样要放开**被附身角色**按住的键（同一类"永不停止"bug）。
        try:
            poss = getattr(self, 'possession', None)
            if poss is not None and poss.is_possessing and poss.pressed():
                _log.info('宠物窗口失焦 ⇒ 放开被附身角色按住的键 %s',
                          ','.join(poss.pressed()))
                poss.release_all()
        except Exception:
            _log.exception('focusOutEvent（附身）处理异常（已忽略）')
        try:
            super(RalseiPet, self).focusOutEvent(event)
        except Exception as e:
            _log.debug('main 防御性异常（已忽略）: %s', e)

    # 帧动画播放相关代码 - 初始化动画系统
    def init_animation(self):
        # 初始化动画定时器
        self.animation_timer = QTimer(self)
        self.animation_timer.timeout.connect(self.update_animation)
        self.animation_timer.start(167)  # 初始占位，下方随即按配置重启（30FPS 对齐游戏）
        
        self.current_animation = "idle"
        self.next_animation = None  # 下一个要播放的动画
        self.current_frame = 0
        self._play_once_active = False  # 一次性动画播放标志
        self._play_once_frame_counter = 0  # 一次性动画已播放帧数
        self._play_once_callback = None  # 一次性动画完成回调

        # 空中接住（用户反馈"坠落中没法用鼠标二次抓住，且要有针对当时线速度的减速"）
        # 按下鼠标时把坠落线速度交给这个缓冲窗口，线速度在 _CATCH_BRAKE_SECONDS 内
        # 线性衰减到 0，而不是像撞墙一样瞬间归零。
        self._CATCH_BRAKE_SECONDS = 0.28
        self._catch_brake = None

        # 待机动画开关：只有原地静止满 IDLE_LOOP_MIN_SECONDS 才置真（update_animation
        # 静止分支里按 idle_timer 计算），未满则只显示站立静帧。
        self._idle_loop_active = False

        # "正在发起一次性动画"的短暂标记：用于让 play_animation_once 自己那次
        # change_animation 通过"特殊动画播完为止"这道锁（见 change_animation 关键 1.6）。
        self._play_once_arming = False
        
        # 动画播放控制
        self.animation_change_cooldown = 0.8  # 0.8秒冷却时间，防止频繁切换导致的抽搐
        # 表演动画最小持续时间：laugh/tea/wave/dance 等被触发后至少播这么久才允许切回 idle，
        # 避免"闪一下就没了"（修复：is_happy 等状态只持续一帧导致表演动画只播0.15秒）。
        self._last_perf_anim_time = 0.0
        self._perf_anim_min_duration = 1.5
        self.last_animation_change = time.time() - self.animation_change_cooldown  # 初始化为冷却时间之前，确保第一次切换也受到冷却时间限制
        
        # 从配置中获取动画设置（默认 6FPS：桌宠逐帧播放按 30fps 会显得"快进抽搐"）
        # ★★ 第54轮 P0 修复（第53轮彻查发现）：
        #   `config_manager.get()` **只做 dict 遍历、不做任何校验**（同文件里的
        #   `validate_config()` 有 fps 校验但是**零调用**），所以手改
        #   `E:\RalseiMemory\config.json` 把 fps 写成 0 / 负数 / 字符串时，
        #   下一行的默认参数 `int(1000 / self.animation_fps)` 会**先于一切**
        #   抛 ZeroDivisionError（或 TypeError），程序**直接起不来**。
        #   处置：在**使用点**先钳位（非正数/非法 → 6；>120 → 120，与
        #   `validate_config` 的口径一致）。合法值**原样保留**（含 6.5 这类小数），
        #   不改变既有行为。
        _fps_raw = self.config_manager.get("animation.fps", 6)
        if isinstance(_fps_raw, bool) or not isinstance(_fps_raw, (int, float)) or _fps_raw <= 0:
            _log.warning("animation.fps = %r 非法（须为正数），回退为 6", _fps_raw)
            _fps_raw = 6
        elif _fps_raw > 120:
            _log.warning("animation.fps = %r 过大（>120），钳到 120", _fps_raw)
            _fps_raw = 120
        self.animation_fps = _fps_raw
        self.animation_frame_delay = self.config_manager.get("animation.frame_delay", int(1000 / self.animation_fps))  # 毫秒，转换为整数

        # 修复：动画定时器原来固定 167ms（≈6FPS），导致配置 fps>6 完全无效
        # （update_animation 内帧推进按 1000/fps 判定，但定时器每 167ms 才触发一次）。
        # 现在周期跟随配置的 frame_delay。
        try:
            self.animation_frame_delay = int(self.animation_frame_delay)
        except (TypeError, ValueError):
            self.animation_frame_delay = int(1000 / max(1, self.animation_fps))
        # 定时器周期取帧间隔的一半：让"帧推进闸门"（update_animation 里的
        # 1000/fps 判定）成为唯一节拍源。若定时器与闸门同周期，Qt 定时器按整数
        # 毫秒触发（如 fps=6 → 166ms < 166.67ms）会让每一帧都被闸门挡掉一次，
        # 实际降到一半帧率且忽快忽慢。
        self._anim_tick_ms = max(16, int(self.animation_frame_delay * 0.5))
        self.animation_timer.start(self._anim_tick_ms)
        
        # 位置偏移量，用于调整动画位置
        self.current_offset = (0, 0)
        
        # 初始化动画时间记录变量
        self._last_animation_time = time.time()
        
        # 动画优先级系统
        self.animation_priorities = {
            "idle": 1,
            "walk_down": 2,
            "walk_left": 2,
            "walk_right": 2,
            "walk_up": 2,
            "run_down": 3,
            "run_left": 3,
            "run_right": 3,
            "run_up": 3,
            # spell / spell_left 优先级最高（只有 force=True 或更高优先级才能覆盖）
            "spell": 5,
            "spell_left": 5,
            "jump": 4,
            "jump_ready": 4,
            "jump_ball": 4,
            "fall": 4,
            "fall_back": 4,
            "splat": 4,
            "land": 4,
            "laugh": 3,
            "tea": 3,
            "victory": 3,
            "wave": 3,
            "wave_start": 3,
            "wave_down": 3,
            "dance": 3,
            "cry": 3,
            "hug": 3,
            "roll": 3,
            "slide": 3,
            "act": 3,
            "attack": 3,
            "battleintro": 3,
            "cotton_talk": 3,
            "cower": 3,
            "curtsy": 3,
            "defend": 3,
            "hug_stop": 3,
            "kneel_cry": 3,
            "kneel_serious": 3,
            "look_up": 3,
            "nuzzle": 3,
            "pose": 3,
            "sing": 3,
            "surprised": 3
        }
        
        # 当前动画的优先级
        self.current_priority = self.animation_priorities.get(self.current_animation, 1)
        
    def init_timers(self):
        # 初始化其他定时器
        # AI状态更新定时器
        self.ai_timer = QTimer(self)
        self.ai_timer.timeout.connect(self.update_ai)
        self.ai_timer.start(3000)  # 3秒更新一次AI状态，减少AI计算
        
        # 精力和饥饿度更新定时器
        self.stats_timer = QTimer(self)
        self.stats_timer.timeout.connect(self.update_stats)
        self.stats_timer.start(10000)  # 10秒更新一次状态，减少状态更新频率
        
        # 对话发起定时器（只做"要不要开口"的轮询；真正的频率闸门在
        # start_autonomous_speech 里，10 分钟最多自主开口 1 次）
        self.dialogue_init_timer = QTimer(self)
        self.dialogue_init_timer.timeout.connect(self.check_initiate_dialogue)
        self.dialogue_init_timer.start(15000)

        # 天气播报定时器已移除（第六轮）：定时播报属于"系统自带台词"，
        # 天气信息仍在 _build_ai_context() 里提供给 AI，由 AI 自行决定要不要提。
        self.weather_timer = None
        
        # 移除自动停止功能，以便程序可以持续运行
        # self.auto_stop_timer = QTimer(self)
        # self.auto_stop_timer.timeout.connect(self.auto_stop)
        # self.auto_stop_timer.start(300000)  # 5分钟后自动停止
        # print("程序将在5分钟后自动停止...")
        
        # 主动拖动鼠标的定时器
        self.auto_mouse_drag_timer = QTimer(self)
        self.auto_mouse_drag_timer.timeout.connect(self.initiate_auto_mouse_drag)
        self.auto_mouse_drag_timer.start(60000)  # 每60秒尝试一次主动拖动鼠标
        
        # 虚拟鼠标互动定时器

        
        # API控制定时器
        self.api_control_timer = QTimer(self)
        self.api_control_timer.timeout.connect(self.check_api_commands)
        self.api_control_timer.start(2000)  # 每2秒检查一次API命令
        
    def init_placeholder_system(self):
        # 初始化透明占位符系统，用于Ralsei与桌面文件夹/文件的互动
        self.placeholder_labels = []
        self.placeholder_elements = []
        self._last_desktop_elements_sig = None  # 上次桌面元素签名，用于增量更新判断
        
        # 创建定时器用于更新占位符位置
        self.placeholder_timer = QTimer(self)
        self.placeholder_timer.timeout.connect(self.update_placeholders)
        self.placeholder_timer.start(3000)  # 每3秒更新一次占位符位置（C10修复：降低频率避免全量重建）
        
        # 初始化占位符
        self.create_placeholders()
        
    def create_placeholders(self):
        # 创建桌面元素的透明占位符
        # 首先清空现有的占位符
        for label in self.placeholder_labels:
            label.deleteLater()
        self.placeholder_labels.clear()
        self.placeholder_elements.clear()
        
        # 获取桌面元素
        desktop_elements = self.desktop_interaction.desktop_elements
        
        # 为每个桌面元素创建透明占位符
        for element in desktop_elements:
            # 创建透明标签作为占位符
            placeholder = QLabel(self)
            placeholder.setGeometry(element['x'], element['y'], element['width'], element['height'])
            placeholder.setAttribute(Qt.WA_TransparentForMouseEvents)
            placeholder.setAttribute(Qt.WA_TranslucentBackground)
            placeholder.setStyleSheet("border: 1px solid transparent;")
            placeholder.show()
            
            # 保存占位符和对应的元素信息
            self.placeholder_labels.append(placeholder)
            self.placeholder_elements.append(element)
            
    def update_placeholders(self):
        # 更新占位符位置和大小，实时反映桌面元素的变化
        # 首先更新桌面元素列表
        self.desktop_interaction.update_desktop_elements()
        
        # C10修复：计算当前桌面元素签名，仅在元素真正变化时才重建占位符
        # 签名格式：元素数量 + 每个元素的x/y/width/height/name拼接
        desktop_elements = self.desktop_interaction.desktop_elements
        sig_parts = [str(len(desktop_elements))]
        for el in desktop_elements:
            sig_parts.append(f"{el.get('x', 0)},{el.get('y', 0)},{el.get('width', 0)},{el.get('height', 0)},{el.get('name', '')}")
        current_sig = "|".join(sig_parts)
        
        if current_sig == self._last_desktop_elements_sig:
            # 桌面元素未变化，跳过重建，避免不必要的销毁/创建 QLabel
            return
        
        # 元素有变化，才重建占位符
        self._last_desktop_elements_sig = current_sig
        self.create_placeholders()
        
    def get_element_at_pos(self, pos):
        # 获取指定位置的桌面元素
        for element in self.placeholder_elements:
            element_rect = QRect(element['x'], element['y'], element['width'], element['height'])
            if element_rect.contains(pos):
                return element
        return None
        
    # 移动相关代码 - 初始化移动系统
    def init_movement(self):
        # 初始化移动定时器
        self.movement_timer = QTimer(self)
        self.movement_timer.timeout.connect(self.update_movement)
        self.movement_timer.start(30)  # 30ms更新一次，提高平滑度

        self.target_pos = QPoint(100, 100)
        
        # 从配置中获取移动设置，增加移动速度，使Ralsei动作更快
        self.speed = self.config_manager.get("movement.speed", 10.0)
        self.min_speed = self.config_manager.get("movement.min_speed", 8.0)
        self.max_speed = self.config_manager.get("movement.max_speed", 15.0)
        
        # 真实物理系统相关变量（客观因素），优化参数使运动更自然
        self.mass = 30.0  # Ralsei的质量（kg）
        self.gravity = 500.0  # 降低重力加速度，使跳跃更自然
        self.friction = 0.95  # 调整摩擦力，使移动更真实
        self.air_resistance = 0.985  # 调整空气阻力，使移动更符合物理规律
        self.bounce_coefficient = 0.2  # 降低弹跳系数，减少不自然的弹跳
        
        # 添加平滑移动相关变量
        self.smoothness_factor = 0.1  # 降低平滑因子，使移动更自然
        self.current_speed_x = 0
        self.current_speed_y = 0
        self.acceleration_x = 0
        self.acceleration_y = 0

        # ★★ 第92轮：**位移小数余量**（subpixel carry）—— 声明在这里而不是靠 getattr
        #    兜底，与"_lounge_* 字段集中声明"同一纪律：属性缺失要一眼可见。
        #    语义 = 上一帧被 `int(round())` 丢掉的那点位移，结转给下一帧。
        #    为什么必须有它（真机取证）：`speed` 的语义是 **px/帧**，而移动定时器是
        #    30ms/帧、每帧位移常低于 1px；取整直接丢弃**且不结转** ⇒ 位移恒为 0，
        #    但 `is_moving` 仍为 True、walk_* 动画照播。实测 178s / 5047 次 `move()`
        #    里 **91.9% 是零位移**、平均位移 **3.9px/s** —— 就是用户报的"站桩"。
        self._subpixel_x = 0.0
        self._subpixel_y = 0.0
        
        # 添加运动相关的状态变量
        self.is_moving = True
        self.idle_timer = 0
        self.moving_duration = 0

        # ★★ 第52轮：待机（窝着）状态 —— 字段集中声明（scene_p0 的"9 字段预声明"同一纪律：
        #    属性必须在这里出现，别靠 getattr 兜底，否则"没接线"会伪装成"运行时正常"）。
        #    进入条件 = 距上次**用户互动**满 IDLE_LOUNGE_AFTER_SECONDS（默认 10 分钟）；
        #    进入后：关掉随机漫游 → 走到"任务栏（快捷栏）上沿"待着 → 切待机动画。
        self._lounge_since = None            # 进入待机状态的时刻；None = 未在待机
        self._lounge_perch = None            # 窝点 QPoint（屏幕坐标，窗口左上角落点）
        self._lounge_walking = False         # 正在走向窝点（这一趟不算"用户造成的移动"）
        self._lounge_interaction_ref = None  # 进入待机时的 last_interaction_time 基线

        # ★★ 第52轮：就寝状态
        self._bedtime_fired_date = None      # 已就寝的日期（'YYYY-MM-DD'）；每晚只触发一次
        # ★ 第149轮：就寝闸的**日志去重**位（上次因「显示不在家」被推迟的场景 id）。
        #   只为避免每 tick 刷一行日志；**不是**判定依据（判定看 `current_scene`）。
        self._bedtime_defer_logged = None
        self._bedtime_sleep = False          # 当前这次睡眠是不是"就寝睡"（决定早上自动醒）
        self._last_bedtime_check = 0.0       # 判定节拍时间戳（避免每 30ms 都算日期）
        
        # 摔倒和恢复相关变量
        # 第三十四轮去重：`fall_start_time` 整体删除（6 处写、AST 证实 0 处读的纯死字段）；
        # `is_falling` / `is_recovering` 改由下方"摔倒和恢复状态"区块统一声明（此处不再重复）。
        self.recovery_start_time = None
        self.max_idle_duration = 0
        self.max_moving_duration = 0
        self.last_update_time = time.time()  # 记录上次更新时间
        self.current_direction = "down"  # 保存当前移动方向，默认为向下
        self.previous_direction = "down"  # 保存上一次移动方向，用于保持一致性
        self.randomize_movement_pattern()
        
        # 添加缺失的变量定义
        self.swing_speed = 0.01  # 摆动速度，用于步幅变化
        self.direction_change_smoothness = 0.5  # 提高方向变化平滑度，使方向变化更自然
        self.speed_fluctuation = 0.0  # 速度波动
        self.fluctuation_speed = 0.01  # 波动速度
        self.stride_fluctuation = 0.0  # 步幅波动
        self.stride_variation = 1.0  # 步幅变化率
        self.speed_variation = 1.0  # 速度变化率
        
        # 添加随机性变量，使移动更自然，控制在2-3像素范围内
        self.movement_noise = 0.0
        self.noise_change_rate = 0.005  # 初始噪声变化率，控制在2-3像素范围内
        
        # 添加跳跃相关变量
        self.is_jumping = False
        self.jump_height = 50  # 跳跃高度
        self.jump_duration = 1.0  # 跳跃持续时间（秒）
        self.jump_start_time = 0
        self.jump_start_pos = QPoint(0, 0)
        self.jump_target_pos = QPoint(0, 0)
        self.jump_target_window = None
        # ★★★ 第166轮（D1）：起跳瞬间锁存的弹道初速。
        #   `_jump_vx0` —— 横向初速度（px/s，**带符号**）。`None` = 这一跳没走
        #                 `start_jump`（老回归桩 / 惊讶小跳）或锁存失败 ⇒ `handle_jump`
        #                 退回旧的"按目标反推"口径，行为与改动前逐值相同。
        #   `_jump_vy0` —— 竖直初速度（px/s，负=朝上）。
        #   `_jump_dur0`—— 与它们同一时刻的飞行时长（秒），落地算 `x = x0 + vx0·T` 用它。
        self._jump_vx0 = None
        self._jump_vy0 = None
        self._jump_dur0 = None

        # ★★★ 第164轮：助跑状态（见文件头 `RUNUP_*` 那一段）
        #   `_runup`        —— 进行中的助跑，None = 没有。字段：
        #                      {'from':QPoint 起跑点, 'to':QPoint 起跳点,
        #                       'args':(floor, edge, land), 'leg':'back'|'dash',
        #                       't0':起始时刻}
        #   `_runup_dashing`—— 正在冲刺（移动循环据此提高目标速度上限）
        #   `_runup_ready`  —— **这一次起跳是从助跑来的**，闸门据此允许冲刺速度
        #   `_runup_tried`  —— 已经助跑过几次（`RUNUP_MAX_TRIES` 次后改求助）
        #   `_last_move_speed_px_s` —— 上一移动帧的实测平面速度（px/s）。
        #      ⚠️ 必须在**移动帧**里记：到达分支会把 `current_speed_*` 清零，
        #      到那时再读就永远是 0（闸门会永远判"没助跑"）。
        self._runup = None
        self._runup_dashing = False
        self._runup_ready = False
        self._runup_tried = 0
        # ★ 第234轮：上一次「走到换层边界前 90px」尝试的时刻（没接上要冷却）
        self._climb_approach_t = 0.0
        self._last_move_speed_px_s = 0.0
        self._runup_best_px_s = 0.0
        # 分段（够不着时拆成两跳）的递归闸：`_try_segment → _start_floor_jump →
        # `_on_jump_rejected` → `_try_segment` 会自己咬自己，没有这道闸就是无限递归。
        self._segment_busy = False
        
        # ★ 第165轮：运动能力档案（倍率制）。四个都是"没有就用默认"的安全初值：
        #   `_motion_exp` 0.0      —— 没练过 ⇒ 倍率 1.0 ⇒ 与加这个模块之前行为一致
        #   `_motion_eff_cache`    —— 倍率缓存；升级/换档案时置 None 重算
        #   `_motion_profile_cache`—— 96 人档案表；None = 还没读
        #   `_motion_dirty`        —— 有未落盘的经验（`_motion_progress_save` 用）
        self._motion_exp = 0.0
        self._motion_eff_cache = None
        self._motion_profile_cache = None
        self._motion_dirty = False
        #: 每个 NPC 各自的累计经验 `{npc_id: exp}`（桌宠本人用 `_motion_exp`）。
        #: ★ 分开存而不是共用一张表：桌宠本人在 `_motion_eff()` 里走缓存，
        #:   写进表里会多一条要失效的路径（N 个 NPC × 每帧 = 自己给自己找 bug）。
        self._motion_exp_map = {}
        self._motion_progress_path = None
        self._motion_progress_loaded = False
        self._motion_saved_at = 0.0

        # 跳跃疲劳系统（人体功能模拟）
        self.jump_count = 0  # 当前跳跃次数
        self.max_jumps = 3  # 最大连续跳跃次数
        self.jump_cooldown = 2.0  # 每次跳跃后的冷却时间（秒）
        self.last_jump_time = 0  # 上次跳跃的时间
        self.resting_time = 0  # 休息时间（秒）
        self.needs_rest = False  # 是否需要休息
        self.stamina = 100.0  # 体力值（0-100）
        self.stamina_regen_rate = 5.0  # 每秒恢复体力
        self.jump_stamina_cost = 20.0  # 每次跳跃消耗的体力
        
        # 鼠标跟随相关变量
        self.is_following_mouse = False  # 控制是否开启鼠标跟随
        self.mouse_follow_speed = 5  # 鼠标跟随速度
        self.mouse_follow_distance = 50  # 鼠标跟随触发距离
        self._last_mouse_pos = None  # 记录上次鼠标位置
        self.rest_duration = 5.0  # 休息持续时间（秒）
        
        # 睡眠模式相关变量（人体功能模拟）
        self.is_sleeping = False
        self.sleep_timer = 0
        self.max_sleep_idle_duration = 300  # 300秒（5分钟）无互动后进入睡眠模式
        self.last_interaction_time = time.time()  # 上次互动时间
        
        # 摔倒和恢复状态
        # ===== 唯一真源（第三十四轮合并去重）=====
        # 此前 `is_falling` 在本函数被赋值 3 次（原 L1100/L1158/L1198）、`is_recovering`/`fall_duration`
        # 各 2 次、`max_fall_duration` 2 次（5.0 被更靠后的 2.0 覆盖）。
        # ⚠️ 去重必须**保持运行时等价**：原代码里最后生效的 max_fall_duration 是 2.0
        #    （后赋值胜），所以这里取 2.0 而不是先出现的 5.0 —— 写 5.0 会静默改变行为。
        self.is_falling = False
        self.is_recovering = False
        self.fall_duration = 0.0
        self.max_fall_duration = 2.0
        self.recovery_duration = 0.0
        self.recovery_max_duration = 5.0
        
        # 物品持有状态
        # ⚠️ `has_ball` 是**历史遗留的死字段**：全项目再无一处读取（原读取点
        #    `if self.has_ball: jump_ball / else: jump` 已在改动中删除，只留了注释）。
        #    ★ 第93轮裁定：**保留不删** —— 删除它是"对外可见状态面"的变化
        #      （原本读它得到 False，删掉后变成 AttributeError），收益为零、
        #      风险非零；且它对本轮要修的功能（首帧位置 / 落地帧 / 跳跃物理）
        #      **零影响**。改动最小优先。
        self.has_ball = False
        self.is_holding_cotton_candy = False
        self.is_wearing_suit = False
        
        # 动作状态
        self.is_using_item = False
        self.is_spellcasting = False
        self.is_laughing = False
        self.is_rolling = False
        self.is_sliding = False
        self.is_teasplashed = False
        self.is_victorious = False
        self.is_surprised = False
        self.is_happy = False
        self.is_shy = False
        self.is_unhappy = False
        self.is_sleeping_walk = False
        
        # 状态计时器
        self.surprised_timer = 0
        self.happy_timer = 0
        self.shy_timer = 0
        self.unhappy_timer = 0
        self.idle_walk_timer = 0
        
        # 添加窗口相关变量
        self.current_window = None  # 当前所在窗口
        self.window_level = 0  # 当前所在窗口层级
        self.last_window_check_time = 0  # 上次窗口检查时间
        self.window_check_interval = 2.0  # 增加窗口检查间隔，优化性能
        self.last_window_rect = None  # 上次窗口位置和大小
        self.ralsei_window_relative_pos = QPoint(0, 0)  # Ralsei在窗口内的相对位置
        # 重力掉落专属字段（第三十四轮去重）。
        # 原处还重复声明了 is_falling / fall_duration / fall_start_time / max_fall_duration ——
        # 前三个已在上面"摔倒和恢复状态"区块声明（fall_start_time 已整体删除），
        # 此处 max_fall_duration 的 2.0 会覆盖上面的 5.0，语义混乱；现只保留重力掉落独有的三项。
        self.is_gravity_falling = False  # 是否正在重力掉落
        self.fall_speed = 0.0  # 重力掉落速度
        self.fall_start_pos = QPoint(0, 0)  # 重力掉落开始位置
        
        # 空间坐标系统（简化版，只保留基本功能）
        self.spatial_pos = {"x": 0, "y": 0, "z": 0}  # Ralsei的三维空间坐标
        self.current_platform_z = 0  # 当前所在平台的z坐标
        
        # 楼层系统相关变量
        self.current_floor = None  # 当前所在楼层
        self.last_floor_check_time = 0  # 上次楼层检查时间
        self.floor_check_interval = 2.0  # 楼层检查间隔（秒）
        # 性能：楼层检查会全量枚举窗口（win32 跨进程调用，单次可达几十毫秒），
        # 1s 间隔 + nearby 检查让主线程周期性阻塞、鼠标渲染掉帧；2s 间隔配合
        # get_all_visible_windows 的 2s TTL 缓存，主线程枚举频率降一半以上。
        
        # 环境变量（客观因素）
        self.current_time = time.strftime("%H:%M:%S")  # 当前时间
        self.time_of_day = "morning"  # 一天中的时间：morning, afternoon, evening, night
        self.weather = "sunny"  # 天气：sunny, cloudy, rainy, snowy
        self.temperature = 22.0  # 当前环境温度
        self.humidity = 50.0  # 湿度百分比
        
        # 添加情绪和状态系统（基于客观因素）
        self.emotions = {
            "happiness": 50.0,
            "sadness": 0.0,
            "anger": 0.0,
            "fear": 0.0,
            "surprise": 0.0,
            "boredom": 0.0,
            "tiredness": 0.0,
            "excitement": 0.0
        }
        self.mood = "normal"  # 整体心情：happy, sad, angry, scared, bored, tired, excited, normal
        self.last_mood_change = time.time()  # 上次心情变化时间
        
        # 添加视频观看相关变量
        self.is_watching_video = False  # 是否正在观看视频
        self.video_start_time = 0  # 视频开始观看时间
        self.video_duration = 0  # 视频持续时间
        self.current_video_url = ""  # 当前观看的视频URL
        self.video_platform = ""  # 当前视频平台
        self.video_title = ""  # 当前视频标题
        self.video_watch_history = []  # 视频观看历史
        # 观看循环定时器（W1-4）：由 VideoController._start_video_watching_loop 创建。
        # 在这里**预声明为 None** 是必须的 —— 控制器的 __setattr__ 只把赋值转发给
        # 宿主「已经拥有」的名字；不预声明的话这个属性会落在控制器上，状态被劈成两份。
        self.video_watching_timer = None
        self.video_preferences = ["游戏", "动画", "音乐", "科普", "搞笑", "Deltarune", "Undertale"]  # 视频偏好
        
        # 添加活动状态系统（客观行为记录）
        self.current_activity = "idle"  # 当前活动：idle, walking, running, jumping, sleeping
        self.activity_history = []  # 活动历史
        
        # 初始化环境和心情（客观因素）
        self.update_environment()
        self.update_mood()
        
    def update_environment(self):
        # 更新环境变量，使用真实的Windows API获取环境信息
        
        # 更新当前时间
        current_time = time.strftime("%H:%M:%S")
        self.current_time = current_time
        
        # 根据时间判断一天中的时段
        hour = int(time.strftime("%H"))
        if 6 <= hour < 12:
            self.time_of_day = "morning"
        elif 12 <= hour < 18:
            self.time_of_day = "afternoon"
        elif 18 <= hour < 22:
            self.time_of_day = "evening"
        else:
            self.time_of_day = "night"
        
        # 使用现有的WeatherSystem获取天气信息
        self.weather_system.update_weather()
        self.weather = self.weather_system.get_current_weather()
        
        # 根据天气和时间更新温度
        base_temperature = 22.0
        if self.weather == "sunny":
            base_temperature += random.uniform(2.0, 5.0)
        elif self.weather == "cloudy":
            base_temperature += random.uniform(0.0, 2.0)
        elif self.weather == "rainy":
            base_temperature -= random.uniform(2.0, 4.0)
        elif self.weather == "snowy":
            base_temperature -= random.uniform(4.0, 8.0)
        
        # 根据时间调整温度
        if self.time_of_day == "night":
            base_temperature -= random.uniform(3.0, 6.0)
        
        # 平滑过渡温度变化
        temp_diff = base_temperature - self.temperature
        self.temperature += temp_diff * 0.1
        
        # 更新湿度（客观因素）
        if self.weather == "rainy":
            self.humidity = min(90.0, self.humidity + random.uniform(1.0, 3.0))
        elif self.weather == "sunny":
            self.humidity = max(30.0, self.humidity - random.uniform(0.5, 2.0))
        else:
            self.humidity += random.uniform(-1.0, 1.0)
    
    def update_mood(self):
        # 更新Ralsei的心情，基于客观因素
        # 注意：emotion_system.update() 已在主循环中调用，包含自己的衰减逻辑，这里不再重复衰减

        # 根据环境客观因素调整情绪（统一走新版 emotion_system）
        if self.weather == "sunny":
            self.emotion_system.add_emotion("happy", 0.5)
            self.emotion_system.add_emotion("sad", -0.5)
        elif self.weather == "rainy":
            self.emotion_system.add_emotion("sad", 0.3)
            self.emotion_system.add_emotion("happy", -0.3)

        if self.time_of_day == "night":
            self.emotion_system.add_emotion("tired", 0.5)

        # 根据活动状态调整情绪
        if self.current_activity == "idle":
            self.emotion_system.add_emotion("bored", 0.3)
        elif self.current_activity == "jumping":
            self.emotion_system.add_emotion("excited", 0.5)
        elif self.current_activity == "sleeping":
            self.emotion_system.add_emotion("tired", -0.8)

        # 计算整体心情（从新版情绪系统获取主导情绪）
        dominant, intensity = self.emotion_system.get_current_emotion()
        if dominant == 'happy' and intensity > 20:
            self.mood = "happy"
        elif dominant == 'sad' and intensity > 15:
            self.mood = "sad"
        elif dominant in ('tired', 'exhausted') and intensity > 25:
            self.mood = "tired"
        elif dominant == 'excited' and intensity > 20:
            self.mood = "excited"
        elif dominant == 'bored' and intensity > 20:
            self.mood = "bored"
        else:
            self.mood = "normal"

        # 将新版 emotion_system 同步到旧版 self.emotions 字典（只读兼容）
        self._sync_system_to_emotions()

    def _sync_system_to_emotions(self):
        """将新版 emotion_system 的值同步到旧版 self.emotions 字典（只读兼容）。
        新版范围 -100~100 → 旧版范围 0-100，happy 特殊处理（加 50 并 clamp）。"""
        try:
            es = self.emotion_system
            self.emotions["happiness"] = max(0.0, min(100.0, es.get_emotion_level("happy") + 50.0))
            self.emotions["sadness"] = max(0.0, min(100.0, es.get_emotion_level("sad")))
            self.emotions["anger"] = max(0.0, min(100.0, es.get_emotion_level("angry")))
            self.emotions["fear"] = max(0.0, min(100.0, es.get_emotion_level("fear")))
            self.emotions["surprise"] = max(0.0, min(100.0, es.get_emotion_level("surprised")))
            self.emotions["boredom"] = max(0.0, min(100.0, es.get_emotion_level("bored")))
            self.emotions["tiredness"] = max(0.0, min(100.0, es.get_emotion_level("tired")))
            self.emotions["excitement"] = max(0.0, min(100.0, es.get_emotion_level("excited")))
        except Exception as e:
            _log.debug("情绪同步失败（已忽略）: %s", e)

    def _agent_busy_flags(self) -> dict:
        """返回各种会与自主代理冲突的状态标志。
        施法中 / 游戏中 / 拖拽中 / 跳跃中 / 掉落中 都会让自主代理立即暂停。"""
        return {
            "dragging": getattr(self, "is_dragging_mouse", False) or getattr(self, "_is_being_dragged", False),
            "following": getattr(self, "is_following_mouse", False),
            "falling": getattr(self, "is_falling", False),
            "gravity_falling": getattr(self, "is_gravity_falling", False),
            "recovering": getattr(self, "is_recovering", False),
            "jumping": getattr(self, "is_jumping", False),
            # 施法 / 游戏中：冻结整个自主代理
            "casting": getattr(self, "_spell_stage", None) is not None,
            "in_game": bool(getattr(self, "game_state", {}).get("is_playing")),
        }

    def _notify_arrived_if_needed(self):
        """到达 target_pos 后调用：通知自主代理；同时如果有躲猫猫移动阶段回调也触发。"""
        # 躲猫猫回调
        if getattr(self, '_hide_moving_cb', None) is not None and getattr(self, '_hide_stage', None) == getattr(self, '_hide_moving_cb_stage', None):
            cb = self._hide_moving_cb
            cb_stage = getattr(self, '_hide_moving_cb_stage', None)
            self._hide_moving_cb = None
            self._hide_moving_cb_stage = None
            try:
                _log.debug(f"[ARRIVE] 触发到达回调 stage={cb_stage} pos=({self.x()},{self.y()}) target=({self.target_pos.x()},{self.target_pos.y()})")
                cb()
                _log.debug(f"[ARRIVE] 回调执行完成 stage={cb_stage} 后 hide_stage={getattr(self, '_hide_stage', None)} spell_stage={getattr(self, '_spell_stage', None)}")
            except Exception as e:
                _log.warning(f"[ARRIVE] 回调异常 stage={cb_stage}: {type(e).__name__}: {e}")
                import traceback
                traceback.print_exc()
        # 自主代理通知
        try:
            if getattr(self, 'autonomous_agent', None) is not None:
                self.autonomous_agent.notify_arrived()
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("main 防御性异常（已忽略）: %s", e)
        # "走过去看看某个图标"到达后的收尾：歪头看一眼（一次性，不循环重播）
        if getattr(self, '_pending_look_at_element', False):
            self._pending_look_at_element = False
            for _anim in ("look_up", "curious", "act"):
                if _anim in self.sprite_loader.sprites:
                    self.play_animation_once(_anim, restore_to="idle")
                    break

    def randomize_movement_pattern(self):
        # 随机化运动模式，使Ralsei能够合理地在屏幕上漫游
        # 不要一直动也别一直停，并且不要过于频繁的来回停或动，尽量符合Ralsei的性格
        # ===== 关键过程保护：施法 / 游戏 / 拖拽 中不改动当前移动规划 =====
        if getattr(self, '_spell_stage', None) is not None:
            return
        if getattr(self, 'game_state', {}).get('is_playing'):
            return
        if getattr(self, '_is_being_dragged', False):
            return
        if getattr(self, 'is_jumping', False) or getattr(self, 'is_falling', False) or getattr(self, 'is_gravity_falling', False):
            return
        
        # 保存当前位置作为移动的起始位置
        self.last_start_pos = self.pos()
        
        # Ralsei性格：温柔、害羞，动作轻柔，喜欢探索但不会过于激进
        current_time = time.time()
        
        # 获取当前主导情绪，根据情绪调整移动模式
        dominant_emotion, emotion_intensity = self.emotion_system.get_current_emotion()
        
        if getattr(self, 'last_movement_end_time', None) is not None:
            # 检查上次移动结束时间
            time_since_last_move = current_time - self.last_movement_end_time
            
            # 根据情绪调整移动概率
            # ★ 第51轮：整体上调（+0.15~0.2），理由同 `generate_new_move_target` 的距离注释
            #   —— 实测"完全静止"占了 70% 时长，动静比例失衡到观感上像没在动。
            #   保留各情绪的相对排序（兴奋最活跃 / 疲惫最安静）。
            if dominant_emotion == 'excited' or dominant_emotion == 'energetic':
                # 兴奋或精力充沛时更倾向于移动
                move_probability = 0.85
            elif dominant_emotion == 'shy' or dominant_emotion == 'peaceful':
                # 害羞或平静时更倾向于休息（第51轮：0.3 -> 0.5）
                move_probability = 0.5
            elif dominant_emotion == 'curious':
                # 好奇时更倾向于探索移动
                move_probability = 0.7
            elif dominant_emotion == 'sad' or dominant_emotion == 'tired':
                # 悲伤或疲惫时更倾向于休息（第51轮：0.2 -> 0.35）
                move_probability = 0.35
            else:
                # 其他情绪时的默认移动概率
                move_probability = 0.55
            
            # 根据概率决定是否继续移动
            if random.random() < move_probability or time_since_last_move < 1.0:
                # 修复：直接置 is_moving=True 而不生成新 target_pos，会导致宠物朝旧目标
                # （常为已到达位置）原地启停。generate_new_move_target() 内部会设新目标、
                # is_moving=True 并重置移动时长。
                self.generate_new_move_target()
            else:
                # 根据情绪调整休息时间
                # ★ 第51轮整体缩短（最长档 25s -> 12s）：实测**最长静息 33.5s**
                #   （= 连续两次长休息叠加），而"待机动画"要静止满 180s 才播 ⇒
                #   这几十秒里画面上**一格都不动**，是"像卡住了"的主要来源。
                if dominant_emotion == 'excited' or dominant_emotion == 'energetic':
                    # 兴奋时休息时间较短
                    self.max_idle_duration = random.uniform(2.0, 5.0)
                elif dominant_emotion == 'shy' or dominant_emotion == 'peaceful':
                    # 害羞或平静时休息时间较长（第51轮：8~20 -> 4~10）
                    self.max_idle_duration = random.uniform(4.0, 10.0)
                elif dominant_emotion == 'curious':
                    # 好奇时休息时间适中
                    self.max_idle_duration = random.uniform(3.0, 7.0)
                elif dominant_emotion == 'sad' or dominant_emotion == 'tired':
                    # 悲伤或疲惫时休息时间较长（第51轮：10~25 -> 5~12，仍为最长档）
                    self.max_idle_duration = random.uniform(5.0, 12.0)
                else:
                    # 其他情绪时的默认休息时间
                    self.max_idle_duration = random.uniform(4.0, 9.0)
                # 确保在休息状态
                self.is_moving = False
        else:
            # 第一次移动，根据情绪调整起始行为（★ 第51轮：概率与休息时长与上面同步收紧）
            if dominant_emotion == 'excited' or dominant_emotion == 'energetic':
                # 兴奋时更可能直接开始移动
                if random.random() < 0.75:
                    # 修复：见上方注释——必须生成新目标，否则原地踏步
                    self.generate_new_move_target()
                else:
                    self.is_moving = False
                    self.max_idle_duration = random.uniform(2.0, 5.0)
            elif dominant_emotion == 'shy' or dominant_emotion == 'peaceful':
                # 害羞或平静时更可能先休息（第51轮：0.2 -> 0.45）
                if random.random() < 0.45:
                    # 修复：见上方注释
                    self.generate_new_move_target()
                else:
                    self.is_moving = False
                    self.max_idle_duration = random.uniform(4.0, 10.0)
            else:
                # 其他情绪时的默认起始行为
                if random.random() < 0.5:
                    # 修复：见上方注释
                    self.generate_new_move_target()
                else:
                    self.is_moving = False
                    self.max_idle_duration = random.uniform(4.0, 9.0)
        
    def generate_new_move_target(self):
        # 生成新的移动目标
        dominant_emotion, emotion_intensity = self.emotion_system.get_current_emotion()
        
        # 根据情绪调整移动时间
        if dominant_emotion == 'excited' or dominant_emotion == 'energetic':
            # 兴奋时移动时间更长
            self.max_moving_duration = random.uniform(5.0, 15.0)
        elif dominant_emotion == 'shy' or dominant_emotion == 'peaceful':
            # 害羞或平静时移动时间较短
            self.max_moving_duration = random.uniform(2.0, 8.0)
        elif dominant_emotion == 'curious':
            # 好奇时移动时间适中
            self.max_moving_duration = random.uniform(4.0, 12.0)
        elif dominant_emotion == 'sad' or dominant_emotion == 'tired':
            # 悲伤或疲惫时移动时间很短
            self.max_moving_duration = random.uniform(1.0, 5.0)
        else:
            # 其他情绪时的默认移动时间
            self.max_moving_duration = random.uniform(3.0, 10.0)
        
        # 调整移动速度，使动作更轻柔，符合Ralsei的性格
        # 根据情绪调整速度范围
        # ★★ 第92轮修复（"走不动"的第二层）：速度**改为在配置区间 [min_speed, max_speed]
        #    内按情绪取位**，而不是拿 (min, max) 去乘 0.2~0.9 的系数。
        #    原系数下沿低到 0.2 ⇒ 配置 min_speed=3.0 时实际抽到 **0.91px/帧（=30px/s）**，
        #    叠加取整丢失后真机平均位移只有 **3.9px/s** —— 用户："他在这里站桩呢？？？"
        #    为什么是"取位"而不是"整体上调系数"：`speed` 的单位是 **px/帧**（GMS2FPS=30），
        #    配置区间（3~8）换算即 **100~264px/s**，正好是原作"有明确目的地走过去"的量级；
        #    乘系数会把速度压到区间**之外**，等于配置声明的量纲根本没生效。
        #    `p` 的含义：0 = 贴 min_speed，1 = 贴 max_speed（保留"兴奋最快 / 疲惫最慢"排序）。
        _speed_pos = {
            'excited':   (0.50, 0.90),
            'energetic': (0.50, 0.90),
            'curious':   (0.35, 0.75),
            'happy':     (0.30, 0.70),
            'peaceful':  (0.22, 0.60),
            'shy':       (0.18, 0.55),
            'sad':       (0.08, 0.40),
            'tired':     (0.05, 0.35),
        }
        _pos_lo, _pos_hi = _speed_pos.get(dominant_emotion, (0.25, 0.65))
        _speed_span = float(self.max_speed) - float(self.min_speed)
        self.speed = random.uniform(
            float(self.min_speed) + _speed_span * _pos_lo,
            float(self.min_speed) + _speed_span * _pos_hi,
        )
        
        # 获取屏幕几何信息（瞬移防治：用多显示器虚拟桌面矩形，而不是只认主屏的
        # availableGeometry()——副屏上会被夹到主屏坐标系里，表现为"突然被拽走一大段"）
        screen_geometry = self._virtual_screen_rect()
        _bound_left = screen_geometry.x() + 50
        _bound_top = screen_geometry.y() + 50
        # ★★★ 第98轮修复（"原地踏步"根因之一）：这份"安全区"必须与
        #   `update_movement` 的夹紧口径**一致** —— 那边夹的是
        #   `right() - self.width()` / `bottom() - self.height()`
        #   （**当前窗口真实尺寸**），而这里原先是硬编码 `int(50 * 2.0) = 100`。
        #   idle 容器是 138x94 ⇒ 右边界允许 `right() - 100`，比真实可行界
        #   `right() - 138` **外扩 38px**；而"到达"阈值只有 `max(speed*3, 30) = 30px`
        #   ⇒ **越界量恰好大于阈值 ⇒ 永远不满足到达 ⇒ 无限原地踏步**。
        #   真机证据：`_evidence/run_natural_postfix` 实测目标 x=2460（正是 right-100）。
        #   ⇒ 取"至少 100、且不小于当前窗口尺寸"，任何窗口尺寸下都够得着。
        sprite_size = int(max(100, self.width(), self.height()))
        current_pos = self.pos()
        
        # 计算当前方向，保持方向一致性，减少突然转向
        if getattr(self, 'previous_direction', None) is not None:
            # 根据情绪调整方向保持概率
            if dominant_emotion == 'excited' or dominant_emotion == 'energetic':
                # 兴奋时更可能改变方向，探索更多区域
                direction_keep_probability = 0.9
            elif dominant_emotion == 'shy' or dominant_emotion == 'peaceful':
                # 害羞或平静时更可能保持当前方向，移动更平稳
                direction_keep_probability = 0.995
            elif dominant_emotion == 'curious':
                # 好奇时偶尔改变方向，探索新事物
                direction_keep_probability = 0.95
            else:
                # 其他情绪时的默认方向保持概率
                direction_keep_probability = 0.99
            
            # 根据概率决定是否保持当前方向
            if random.random() < direction_keep_probability and self.previous_direction:
                direction = self.previous_direction
            else:
                direction = random.choice(['up', 'down', 'left', 'right'])
        else:
            direction = random.choice(['up', 'down', 'left', 'right'])
        
        # 根据情绪调整移动距离
        # ★★ 第51轮按真机实测上调（用户口径：「他现在光有那个移动的动画，没有实际移动」）：
        #   实测 240s 内 35 段行走、**单段位移中位数仅 49.5px** —— Ralsei 自身才 38px 宽，
        #   即"走一次只挪 1.3 个身位"；在 2560px 宽的屏上肉眼几乎分辨不出位置变化，
        #   观感就是"动画在播、人没动"。原值（30~150）量级过小，这里统一放大到
        #   **最小 120px（≈3 个身位，肉眼可辨）**，并保留各情绪的相对远近关系。
        #   ⚠️ 不动 `IDLE_LOOP_MIN_SECONDS`（180s）——那是用户明确要求，不得回退。
        if dominant_emotion == 'excited' or dominant_emotion == 'energetic':
            # 兴奋时移动距离更远
            move_distance = random.randint(180, 420)
        elif dominant_emotion == 'shy' or dominant_emotion == 'peaceful':
            # 害羞或平静时移动距离较近（第51轮：50~150 -> 150~340）
            move_distance = random.randint(150, 340)
        elif dominant_emotion == 'curious':
            # 好奇时移动距离适中
            move_distance = random.randint(160, 380)
        elif dominant_emotion == 'sad' or dominant_emotion == 'tired':
            # 悲伤或疲惫时移动距离很短（第51轮：30~100 -> 120~280，仍为最短档）
            move_distance = random.randint(120, 280)
        else:
            # 其他情绪时的默认移动距离
            move_distance = random.randint(150, 360)
        
        # 添加更多的横向移动，减少纵向移动，使Ralsei更多地在屏幕上水平探索
        if random.random() < 0.6:  # 60%的概率横向移动
            if direction in ['up', 'down']:
                direction = random.choice(['left', 'right'])
        
        # 生成目标位置，添加更多随机性和自然性
        if direction == 'up':
            # 添加横向偏移，使移动路径更自然
            target_x = current_pos.x() + random.randint(-40, 40)
            target_y = max(_bound_top, current_pos.y() - move_distance)
        elif direction == 'down':
            # 添加横向偏移，使移动路径更自然
            target_x = current_pos.x() + random.randint(-40, 40)
            target_y = min(screen_geometry.y() + screen_geometry.height() - sprite_size,
                           current_pos.y() + move_distance)
        elif direction == 'left':
            # 添加纵向偏移，使移动路径更自然
            target_x = max(_bound_left, current_pos.x() - move_distance)
            target_y = current_pos.y() + random.randint(-40, 40)
        else:  # right
            # 添加纵向偏移，使移动路径更自然
            target_x = min(screen_geometry.x() + screen_geometry.width() - sprite_size,
                           current_pos.x() + move_distance)
            target_y = current_pos.y() + random.randint(-40, 40)
        
        # 保存当前方向，用于下一次移动
        self.previous_direction = direction
        
        # 添加轻微的随机偏移，使移动更自然，但减少范围以避免不稳定
        final_offset_x = random.randint(-10, 10)
        final_offset_y = random.randint(-10, 10)
        
        target_x += final_offset_x
        target_y += final_offset_y
        
        # 确保在屏幕范围内（虚拟桌面坐标系）
        target_x = max(_bound_left, min(target_x, screen_geometry.x() + screen_geometry.width() - sprite_size))
        target_y = max(_bound_top, min(target_y, screen_geometry.y() + screen_geometry.height() - sprite_size))

        self.target_pos = QPoint(target_x, target_y)
        
        # 简化移动参数，减少不必要的复杂性
        self.speed_fluctuation = 0.0
        self.fluctuation_speed = 0.005  # 降低波动速度，使移动更平稳
        self.stride_fluctuation = 0.0
        self.swing_speed = 0.005  # 降低摆动速度，使移动更优雅
        
        # 添加方向变化的平滑过渡参数，更平滑的方向变化
        self.direction_change_smoothness = random.uniform(0.1, 0.2)  # 更平滑的方向变化
        
        # 开始移动
        self.is_moving = True
        self.moving_duration = 0
        # ★ 第92轮：换目标时清掉位移余量 —— 上一段剩下的零点几像素不该带到新方向上
        #   （量级虽小，但"状态机换段"必须显式归零，否则行为不可复现）。
        self._subpixel_x = 0.0
        self._subpixel_y = 0.0
        
    # ------------------------------------------------------------------
    #  场景渲染层（第44轮 P1）—— 相机跟随 + 绘制指令消费
    # ------------------------------------------------------------------
    #: 渲染层总开关。★ 第50轮按用户裁定改为 **True**（18 项原话：「怎么和原作
    #  效果贴近怎么来」）—— 原作里房间就是**画出来**的，关着反而不像原作。
    #  P0「不切场景时零行为变化」的判据仍成立：桌面场景（无 bg / 无物件）时
    #  `_update_scene_layer` 走收尾的 `_hide_scene_layer()` 分支，画面零变化。
    #  ⚠️ 保留这个开关本身：渲染出问题时可一刀关掉定位（不是死代码）。
    SCENE_LAYER_ENABLED = True

    #: ------------------------------------------------------------------
    #: ★★★ 第191轮：**NPC 本体渲染**总开关（与 `SCENE_LAYER_ENABLED` 同形）。
    #: 关掉 ⇒ `_npc_body_tick` 立刻返回且**把已有窗口全部隐藏** ⇒ 与第190轮
    #: 逐像素相同（"第191轮之前，NPC 在桌面上是不可见的"）。
    #: ⚠️ 保留开关本身：渲染出问题时可一刀关掉定位，不是死代码。
    #: ------------------------------------------------------------------
    NPC_BODY_RENDER = True

    #: 本体窗口的**同屏上限**（真源在 `npc_body_render.MAX_BODIES`，这里只是镜像
    #: 给宿主做预排序；两处不一致时以模块为准，宿主只做"离相机最近"的截断）。
    NPC_BODY_MAX = 24

    # ------------------------------------------------------------------
    #  ★★★ 第109轮：**原作式场景过渡**（淡出 → 换房 → 淡入）
    # ------------------------------------------------------------------
    #  用户原话：「**进入场景的时候按原作有过度动画**」。
    #  ★★ 原作出处（UTMT 反编译 Deltarune ch1，逐字，禁自创）：
    #     · `obj_fadeout_Create_0`: `image_blend = c_black; fadespeed = 0.08; image_alpha = 0;`
    #     · `obj_fadeout_Draw_0` : `image_alpha += fadespeed;`（α 0→1 = 变黑）
    #     · `obj_persistentfadein_Create_0`: `fadespeed = -0.08; image_alpha = 1;`
    #     · `obj_doorA_Other_19` : `instance_create(0,0,obj_fadeout); alarm[2] = 8;`
    #     · `obj_doorA_Alarm_2`  : `instance_create(0,0,obj_persistentfadein); room_goto_next();`
    #     证据：`code-quality-audit/第109轮-场景过渡动画/_evidence/EVIDENCE.md`。
    #  ★ 时长换算（原作 `GMS2FPS = 30`，第43轮实证）：
    #     · 淡出：`alarm[2]=8` 帧 ÷ 30fps = **267ms**（原作淡出只走到 α≈0.64 就换房，
    #       换房那一拍由新房的 `persistentfadein` 以 α=1 全黑掩护 —— 见 EVIDENCE §3）。
    #     · 淡入：`1/0.08 = 12.5` 帧 ÷ 30fps = **417ms**。
    #  ★ 为什么做成"固定毫秒 + 分帧推进"而不是"每帧 +0.08"：
    #     我们的桌宠不保证 30fps（主线程会阻塞），按帧推进会让慢机器上的过渡变长。
    #     按**真实时间**推进 ⇒ 任何机器上都是 267ms/417ms，观感与原作一致。
    #  ★★ 可关：把 `SCENE_TRANSITION_ENABLED` 置 False ⇒ 切场景**瞬时**（老行为），
    #     所有既有回归判据在默认值下也不受影响（默认 True 才走过渡）。
    SCENE_TRANSITION_ENABLED = True
    #: 淡出时长（毫秒）= 原作 `alarm[2]=8` 帧 @30fps。
    SCENE_FADE_OUT_MS = 267.0
    #: 淡入时长（毫秒）= 原作 `1/0.08 = 12.5` 帧 @30fps。
    SCENE_FADE_IN_MS = 417.0

    # ------------------------------------------------------------------
    #  ★★★ 第107轮：**全局缩放**（宠物 / 场景 / UI 三者同源）
    # ------------------------------------------------------------------
    #  用户原话：
    #    「适当放大宠物，然后场景也随之放大」
    #    「全局都放大，也即半自动或者是手动可以调整宠物大小」
    #    「UI，也就是我所说的游戏中的对话框之类的也要放大」
    #    （此前）「场景占屏幕比例太不美观那就适当放大，当然，那意味着人物
    #      也要等比例放大」
    #
    #  ★★ 正确的耦合方向（第107轮实测修正，务必理解，曾写反一次）
    #  ------------------------------------------------------------
    #  · **场景**的屏幕大小由**屏幕**决定（4:3 最大内接矩形）：
    #      `camera.scale = 画面宽 / 320`（2560×1600 屏 ⇒ 2133/320 ≈ 6.67）。
    #    这是"每逻辑单位占多少屏幕像素"，也是**场景的放大倍率**。
    #  · **宠物**的屏幕大小由 `_cached_scale_factor` 决定
    #      （窗口 = 精灵容器 × 这个系数）。
    #  · ⇒ 两者要"看起来一起变大"，宠物倍率必须与**场景倍率同量级**。
    #    原作里 Ralsei 行走精灵 41px 高、房间逻辑高 240 ⇒ 人物占房间高
    #    41/240 ≈ 0.171。屏幕上房间高 1600px ⇒ 人物该约 273px 高
    #    ⇒ `scale_factor ≈ 273/41 ≈ 6.67` = **正是场景 scale**。
    #
    #  ⚠️ 曾写反的方向：让 `camera.scale` 随宠物倍率涨（`scoped_w = 320/k`）。
    #    那等于"镜头拉近"—— 逻辑窗口从 320×240 缩到 107×80（k=3），
    #    画面只剩房间一小块，**不是**"场景放大"。
    #    正确做法：`scoped` 恒 320×240（可见范围不变），宠物倍率**只**管
    #    宠物自己在屏幕上的大小；"配得上场景"由**默认值**对齐。
    #
    #  ⇒ `PET_SCALE_DEFAULT` 的实际含义 = "宠物相对场景的倍率"，
    #     `1.0` = 与场景 scale 完全同比例（最贴原作的比例）。
    #     `>1` = 宠物比原作比例更大（用户要的"适当放大宠物"）。
    # ------------------------------------------------------------------
    #: 宠物相对**场景**的倍率（1.0 = 与场景 scale 同比例 = 最贴原作）。
    PET_SCALE_DEFAULT = 1.0
    #: 可调区间（设置里的加减不会越界）。
    PET_SCALE_MIN = 0.4
    PET_SCALE_MAX = 2.5
    #: 手动调整的步长（"手动/半自动调整宠物大小"）。
    PET_SCALE_STEP = 0.1

    def _pet_target_rect(self, room_rect=None):
        """宠物在**房间世界坐标**里的包围盒 —— 相机的跟随目标（`camera_set_view_target`）。

        ★★★ 为什么必须做「屏幕 → 房间」的归一化映射（第44轮实测教训）
        --------------------------------------------------------------
        最初版本把**窗口屏幕坐标直接当房间世界坐标**。真机一跑就露馅：
        宠物初始位置在 1920×1080 屏的右下角（≈ `(1770, 930)`），而现实世界房间
        只有 320×240 逻辑（×2 = 640×480 像素）—— 目标坐标比房间**大 5 倍**，
        相机第一次 follow 就被钳到房间右下角，之后无论宠物怎么动都**钉死在那**
        （冒烟测试 E2 报红：两次采样完全相同）。这是"输入量级不真实"的典型
        （记忆铁律：「行为判据必须用真实量级输入」）。

        正确映射 = **把屏幕可用区域按比例压进房间世界矩形**：

            屏幕 x ∈ [0, sw]  →  世界 x ∈ [0, room_w]

        这样：
          · 宠物在屏幕正中 → 世界坐标落在房间正中（相机居中，符合原作观感）；
          · 宠物走到屏幕左/右边缘 → 走到房间左/右边缘（相机贴边钳制，
            正是原作"走到地图边缘人物就偏离中心"的表现）；
          · **量级天然正确**（映射值的值域就是房间尺寸，不会溢出）。

        ⚠️ 这仍是一个**产品口径**（原作里人物在世界里走，这里人物在桌面上走），
           不是原作物理。但它满足用户要的观感：「人物走到中间后一直居中，
           然后背景相对运动」——且量级正确、可验证、无自由度。
           将来要更严格（比如"桌面上走 1 像素 = 房间里走 1 逻辑单位"），
           只需改本方法。

        :param room_rect: 房间世界矩形 `(l, t, r, b)`（逻辑坐标）。`None` → 退回旧口径。
        :return: `(l, t, r, b)`；拿不到位置 → `None`（不伪装成 0）。
        """
        try:
            win = self.pos()               # 窗口左上（屏幕坐标）
            w = max(1, self.width())
            h = max(1, self.height())
            cx = win.x() + w / 2.0         # 窗口中心（屏幕坐标）
            cy = win.y() + h / 2.0
            # ★ 第76轮：公式抽到 `_screen_point_to_room_rect`，与灵魂锚点
            #   （`_camera_target_rect`）**共用同一真源** —— 两处各写一遍迟早分叉。
            return self._screen_point_to_room_rect(cx, cy, room_rect, (w, h))
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
            return None

    def _virtual_screen_size(self):
        """虚拟屏尺寸 `(w, h)`（多屏合并）。取不到 → 主屏；再取不到 → (1920,1080)。

        ★ 必用虚拟屏（`availableGeometry` 只返主屏）—— 与场景系统的
          `_virtual_screen_rect()` 同一条铁律（记忆 §3 契约①）：宠物能跑到副屏，
          只用主屏尺寸会让副屏上的归一化比例算错（>1 → 又被钳死）。
        """
        try:
            rect = self._virtual_screen_rect()
            if rect and len(rect) == 4 and rect[2] > 0 and rect[3] > 0:
                return (rect[2], rect[3])
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
        try:
            g = QApplication.desktop().availableGeometry()
            return (max(1, g.width()), max(1, g.height()))
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
        return (1920, 1080)

    def _primary_screen_size(self):
        """★ 第107轮：**主屏物理尺寸** `(w, h)` —— 场景全屏化用。

        为什么不能用 `_virtual_screen_size()`：那是**多屏合并**的虚拟桌面矩形
        （本机 2560×1600 也许是 5120×1600），拿它算"4:3 内接矩形"会把画面按
        **两块屏**去铺 ⇒ 用户只在一块屏前，看到的画面被撑到屏外。
        用户口径「场景是全屏，不是跟随移动的窗口」指的是**他面前那块屏**。

        取用 `QApplication.primaryScreen().geometry()`（物理像素，含任务栏区域
        —— 用户要的是"像原作全屏"，不是"避开任务栏"，见第107轮否认 `frac` 的理由）。
        取不到 → 退回 `availableGeometry()`；再取不到 → `_virtual_screen_size()`。
        """
        try:
            scr = QApplication.primaryScreen()
            if scr is not None:
                g = scr.geometry()
                if g.width() > 0 and g.height() > 0:
                    return (int(g.width()), int(g.height()))
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
        try:
            g = QApplication.desktop().availableGeometry()
            return (max(1, g.width()), max(1, g.height()))
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
        return self._virtual_screen_size()

    # ------------------------------------------------------------------
    #  ★★ 第76轮 R4 · 视角跟随的锚点 = 灵魂（用户口径）
    # ------------------------------------------------------------------
    #  用户原话（逐字）：
    #    「视角永远跟着灵魂所在地走，也就是灵魂在桌面，就显示桌面场景，在哪就显示哪」
    #    「那个跟随视角指的是**灵魂所在场景就是我屏幕显示的**哦」
    #
    #  ⇒ 锚点从「宠物」改成「灵魂」。此前 `camera_follow` 吃的是
    #    `_pet_target_rect()`（宠物窗口中心）—— 那是第44轮的默认（当时还没有
    #    可操控的灵魂实体，第55轮才建出来），与用户口径**不符**。
    #
    #  ★★ 这里要同时管两件事，缺一不可：
    #    (a) **坐标**：相机跟谁走（本方法提供矩形）；
    #    (b) **场景**：屏幕显示哪个场景 —— 灵魂所在的场景就是屏幕显示的场景。
    #        (b) 由 `_soul_scene_id` 承载：灵魂换场景时 `switch()` 会被调
    #        （第55轮的场景钩子 + 本轮 R0 的 travel_to / 推门都会走到那儿）。
    #
    #  ★ 为什么不直接把 `_pet_target_rect` 改掉：它还被 `_active_bubbles`
    #    （球容器位置）用着 —— 球的语义是「罩住**角色**」，与"视角跟谁"是两件事。
    #    两处分头演化正是本项目反复踩的坑 ⇒ 新加一个方法，让**调用方各取所需**。

    def _camera_target_rect(self, room_rect=None):
        """相机的跟随目标矩形（房间世界坐标）。

        ★ 优先**灵魂**（用户口径「视角永远跟着灵魂所在地走」）；
          灵魂不可用（未显示 / 未建 / 算不出）⇒ 退回 `_pet_target_rect()`（宠物）。

        ★ 退回是**静默降级但不静默失败**：日志记 debug（低频、可查），
          因为"灵魂没开"是合法状态（`SOUL_ENABLED=False` 或用户点了收起），
          不是错误 —— 报 warning 会把正常状态刷成噪声。

        坐标口径与 `_pet_target_rect` **完全一致**（屏幕 → 房间的归一化映射），
        所以两者可直接互换，不会出现"换个锚点量级就错"的问题。
        """
        try:
            if self._soul_visible():
                soul = getattr(self, 'soul', None)
                cx, cy = soul.state.center()
                # ★★ 注意 `state.size` 是 **property**（元组），不是方法 ——
                #   写成 `size()` 会抛 TypeError，而本方法整体在 try 里 ⇒
                #   会被静默吞掉、退回宠物锚点 ⇒ R4 **看起来绿但根本没生效**。
                #   这是第76轮真机验证亲手抓到的一处（离线套件当时是假绿，
                #   因为 check_r4_76 的 B 段桩把 size 造成了方法）。
                return self._screen_point_to_room_rect(cx, cy, room_rect,
                                                       soul.state.size)
        except Exception as e:
            _log.debug('视角锚点取灵魂失败（退回宠物）: %s', e)
        return self._pet_target_rect(room_rect)

    def _screen_point_to_room_rect(self, cx, cy, room_rect, size_px):
        """屏幕点 `(cx, cy)` + 像素尺寸 → 房间世界矩形。与 `_pet_target_rect` 同口径。

        ★ 抽出来是为了**单一真源**：`_pet_target_rect` 与灵魂锚点必须用同一套
          归一化（屏幕可用区域按比例压进房间世界矩形）。两处各写一遍 =
          迟早分叉（本项目最贵的坑），所以这里把公式抽成一个函数，两处都调它。
        """
        w = max(1.0, float(size_px[0]))
        h = max(1.0, float(size_px[1]))
        if not room_rect or len(room_rect) != 4:
            return (cx - w / 2.0, cy - h / 2.0, cx + w / 2.0, cy + h / 2.0)
        rl, rt, rr, rb = (float(room_rect[0]), float(room_rect[1]),
                          float(room_rect[2]), float(room_rect[3]))
        rw = max(1.0, rr - rl)
        rh = max(1.0, rb - rt)
        sw, sh = self._virtual_screen_size()
        fx = min(1.0, max(0.0, cx / float(sw))) if sw > 0 else 0.5
        fy = min(1.0, max(0.0, cy / float(sh))) if sh > 0 else 0.5
        kx = rw / float(sw) if sw > 0 else 1.0
        ky = rh / float(sh) if sh > 0 else 1.0
        # ★ 目标矩形的**外观尺寸**沿用宠物尺寸口径再按比例换算 ——
        #   相机只关心"目标在哪、多大"，灵魂比宠物小不影响跟随观感。
        try:
            base_w = max(1.0, float(self.width()))
            base_h = max(1.0, float(self.height()))
        except Exception:
            base_w, base_h = w, h
        tw = max(1.0, base_w * kx)
        th = max(1.0, base_h * ky)
        tcx = rl + rw * fx
        tcy = rt + rh * fy
        return (tcx - tw / 2.0, tcy - th / 2.0, tcx + tw / 2.0, tcy + th / 2.0)

    def _update_scene_layer(self):
        """每帧推进渲染层：相机跟随 → 出绘制指令 → 交给画布。

        **失败一律静默**（渲染层不是关键路径，绝不能拖垮移动/对话主循环 ——
        与 search_summarizer / relationship 同一条纪律）。

        为什么每帧都做而不是只在换场景时做：相机是**跟随**相机，
        宠物每移动一像素画面就该相对移动一像素（原作 30fps 硬跟随，
        见 scene_camera 的零缓动说明）。只在换场景时算 = 画面永远静止。
        """
        # ★★★ 第200轮：**首帧自省**（诊断"场景层到底卡在哪个闸门"）。
        #   只观测、不改行为；打一次就置位，不进每帧热路径。
        #   用户实测「门和本体都不显示、只有对话框」⇒ 先分清是"没进渲染"
        #   还是"画了但看不见"，否则改门的位置等于盲改。
        self._scene_layer_frames = int(self.__dict__.get('_scene_layer_frames', 0)) + 1
        if self._scene_layer_frames in (1,):
            try:
                _c = getattr(self, 'scene_canvas', None)
                _s = getattr(self, 'scene', None)
                _cam = self.__dict__.get('_scene_camera')
                _st = self.__dict__.get('_scene_state')
                _probe = {
                    'enabled': getattr(self, 'SCENE_LAYER_ENABLED', False),
                    'canvas_cls': type(_c).__name__ if _c is not None else None,
                    'scene_ctrl': type(_s).__name__ if _s is not None else None,
                    'cam_scale': (round(float(getattr(_cam, 'scale', 0.0)), 3)
                                  if _cam is not None else None),
                    'state_cls': type(_st).__name__ if _st is not None else None,
                    'scene_id': getattr(_st, 'scene_id', None) if _st is not None else None,
                    'objects': (len(getattr(_st, 'objects', None) or [])
                                if _st is not None else -1),
                    'canvas_visible': (bool(_c.isVisible())
                                       if _c is not None and hasattr(_c, 'isVisible') else None),
                    'canvas_geom': (list(_c.geometry().getRect())
                                    if _c is not None and hasattr(_c, 'geometry') else None),
                    'cur_scene_state': bool(getattr(self, 'current_scene_state', None)),
                }
                _log.info('场景层自省（第%d帧）：%s', self._scene_layer_frames, _probe)
            except Exception as _e:
                _log.info('场景层自省失败（已忽略）：%s', _e)

        if not getattr(self, 'SCENE_LAYER_ENABLED', False):
            return
        try:
            canvas = getattr(self, 'scene_canvas', None)
            scene = getattr(self, 'scene', None)
            if canvas is None or scene is None:
                return
            cam = self.__dict__.get('_scene_camera')
            state = self.__dict__.get('_scene_state')
            # ★★★ 第106轮复检：这里**曾经**有一行惰性补建
            #   `cam = scene.camera_follow_or_create()` —— 那是第89轮的误判：
            #   真凶不是"相机没建"，而是当时相机确实已由 `__init__` 的
            #   `self.scene.init_camera()`（本文件 L1411）建好了，**死的是这行**。
            #   实证：`SceneController` 里**没有** `camera_follow_or_create`
            #   （`grep` 全仓零命中）⇒ 真走到这一行会抛 `AttributeError`，
            #   然后被本函数末尾的 `except` 吞掉 ⇒ 每帧静默隐藏画布。
            #   而 `cam` 由 L1411 建好后**永不回 None** ⇒ 这一行从未执行过。
            #   ⇒ 第106轮删掉它（连同过时注释），只留 `cam is None` 的守卫。
            #   ⚠️ 保住"相机没建时隐藏画布"这条行为：那仍是合法降级
            #      （比如 `SCENE_LAYER_ENABLED` 开着但相机初始化失败）。
            if cam is None or state is None:
                self._hide_scene_layer()
                return

            # 1) 相机跟随：房间矩形 + 目标矩形（全逻辑坐标，见 scene_camera.scoped_size）
            rooms = self.__dict__.get('_scene_geometry') or {}
            rid = getattr(state, 'original_room_id', None)
            ch = getattr(state, 'chapter_id', None)
            geo = None
            if isinstance(rid, int) and ch:
                rec = rooms.get('%s:%d' % (ch, rid))
                if isinstance(rec, dict) and isinstance(rec.get('w'), int):
                    geo = rec
            if geo:
                room_rect = (0.0, 0.0, float(geo['w']), float(geo['h']))
            else:
                # 房间未知 → 退化为"一屏一房间"（相机不动，画面照常出）
                sz = cam.scoped_size()
                room_rect = (0.0, 0.0, float(sz[0]), float(sz[1]))
            # ★★★ 第200轮 B′：桌面场景的四扇门钉在**屏幕四边**。
            #   放在 `camera_follow` 之前：门的矩形与相机是同一套坐标，
            #   先钉位再跟随，这一帧就是对的（下一帧重复算，结果相同 ⇒ 幂等）。
            if self._scene_is_desktop_scene():
                # ★★★ 第200轮 B′ 修正（自省日志抓到的真问题）：
                #   `cam.scoped_size()` 是**固定锁死 320×240** 的（见 scene_camera
                #   的「scoped_w/h 恒锁 320×240」），**不是** `size/scale`。
                #   照它算，桌面房间只有屏幕左上角 711×533 那一小块，
                #   门再怎么钉也到不了屏幕边。
                #   ⇒ 桌面场景的房间直接按 **视口像素 / scale** 算：
                #     2560/2.222=1152、1600/2.222=720 ⇒「整张桌面＝地面」，
                #     房间四边 == 屏幕四边。
                self._pin_desktop_doors(state, room_rect, canvas)
            scene.camera_follow(room_rect, self._camera_target_rect(room_rect))

            # 2) 出指令（sprite_size 让剔除用真实素材尺寸 —— 见 SceneAssetCache）
            #    ★ 动效（第44轮续）：tick 传**毫秒时间戳**，渲染层据此按原作速度
            #      （30fps × GMS2PlaybackSpeed）取 sprite 当前帧。传墙钟时间而
            #      不是帧计数器 —— 理由见 scene_render._anim_frame_index 的长注释
            #      （负载抖动不该改变动画速度）。
            # 2.5) 球容器（第50轮）：世界一变就先用**规则**收一次
            #      （回暗世界 ⇒ 自动脱下球，符合"效果不带出章节"的同类口径）。
            world_now = self._current_world()
            if self.__dict__.get('_bubble_world') != world_now:
                fld = self._ensure_bubble_field()
                if fld is not None:
                    dropped = fld.transfer_world(world_now)
                    if dropped:
                        _log.info('回到暗世界，自动脱下扭蛋球：%s', dropped)
                self._bubble_world = world_now

            # 2.7) ★★★ 第112轮 #47：**门随实体靠近渐显**（只桌面 UT / 三角符文两扇）。
            #   用户口径「在检测到实体靠近后才从透明到实象，中间要有个从虚到实的
            #   过度动画，**只针对桌面上的 ut 和三角符文的门**，oneshot 和 niko
            #   的家不变」。
            #   ★ 实现 = 在 `plan_frame` **之前**就地给那两个物件写 `alpha`
            #     （`scene_render` 已经支持逐物件 alpha，不需要改渲染层）。
            #   ★ 幂等：alpha 只由 (实体矩形, 门矩形) 决定，与上一帧无关
            #     ⇒ 掉帧不会让动画变慢/停在半途。
            #   ★ 永不抛：整套逻辑在 `door_reveal` 里做了防御，这里再包一层
            #     —— 一个显示上的小效果**绝不允许**让整帧渲染失败。
            #   ★ `sizer` 传**同一个尺寸源**（`canvas.assets.sprite_size`）：
            #     门矩形必须与实际绘制的 PNG 尺寸一致，否则"靠近"的判定会偏。
            #     名字口径与 `plan_frame` 对齐（单帧用 `sprite`，多帧用 `base_0`）。
            try:
                if self._scene_is_desktop_scene():
                    _drv = door_reveal_mod
                    _ent = self._camera_target_rect(room_rect)
                    _sit = getattr(state, 'scene_id', None) or 'desktop'
                    _objs = getattr(state, 'objects', None) or []

                    def _door_sizer(_o):
                        _nm = _o.get('sprite') or _o.get('image')
                        _an = _o.get('anim')
                        if isinstance(_an, dict) and _an.get('base'):
                            # 帧0 = 稳态外观（与 `plan_frame` tick=0 口径一致）
                            _nm = '%s_0.png' % _an['base']
                        if isinstance(_nm, str):
                            return canvas.assets.sprite_size(_nm)
                        return None

                    _drv.apply_to_objects(_objs, _sit, _ent, sizer=_door_sizer)
            except Exception as e:
                _log.debug("门渐显（第112轮）防御性异常（已忽略）: %s", e)

            plan = scene.plan_frame(sprite_size=canvas.assets.sprite_size,
                                    tick=int(time.time() * 1000),
                                    bubbles=self._active_bubbles(room_rect))
            sw, sh = self._primary_screen_size()
            if self._scene_is_desktop_scene():
                self._rewrite_desktop_door_rects(plan, sw, sh, state)
            # 3) 交给画布（画布自己 resize + update）。
            #    ★★ 第107轮：画布 = **整屏固定**（用户口径「不是跟随移动的窗口，
            #       是像原作全屏后的效果」）。画面（4:3 内接矩形）由
            #       `fit_camera_to_screen` 算好，`view` 仍是**画面**尺寸
            #       （绘制指令的坐标空间），画布则铺满整屏、把画面**居中偏移**。
            view = scene.plan_viewport()
            if self._scene_is_desktop_scene():
                # ★ 第201轮：桌面场景画布坐标空间 = 整块主屏（不是相机画面尺寸），
                #   偏移 (0,0) —— 这样改写成屏幕坐标的门才能落在屏幕四边。
                view = (int(sw), int(sh))
            # ★★★ 第225轮：电梯乘坐期间 —— **整段替换** plan（320×240 固定演出，
            #   见 `elevator_ride.plan_ride`）；不在乘坐中时走视觉叠加层
            #   （`_extra_ops.json`：电梯外景 6 件 + 虚拟门的门贴图）。
            _ride = self.__dict__.get('_elevator_ride')
            if _ride:
                _el = time.time() * 1000.0 - (_ride.get('t0') or 0.0)
                plan = elevator_ride_mod.plan_ride(_el, view[0], view[1],
                                                   _ride.get('direction') or 'up')
            else:
                plan = self._inject_extra_ops(plan, state, canvas)
            # ★ 画布尺寸 = 主屏物理尺寸（不随相机走）。
            #   ⚠️ 第110轮：这一次 resize 会被后面的 `set_plan` 覆盖（它按 `view`
            #     重设尺寸）⇒ **真正的整屏尺寸在 `set_plan` 之后**再铺一次
            #     （见下方"顺序修正"）。这里保留是为了"本帧若中途异常、
            #     至少画布尺寸是对的"，不是最终赋值点。
            canvas.resize(int(sw), int(sh))
            # ★ 画面在画布内的居中偏移（`fit_camera_to_screen` 写进宿主）。
            if self._scene_is_desktop_scene():
                _off = (0, 0)
            else:
                _off = self.__dict__.get('_scene_output_offset') or (0, 0)
            canvas.set_output_offset(_off[0], _off[1])
            # ★★ 桌面场景**不**铺黑（它的背景就是壁纸）；其余场景一律不透明
            #   ⇒ 完全盖住桌面壁纸 / 图标 / 任务栏（用户第107轮口径）。
            canvas.set_opaque_bg(not self._scene_is_transparent())
            # ★ 第50轮：球的前层（含"塑料滤镜"）必须叠在**角色之上** ⇒ 分流给
            #   overlay 控件；后层留在画布（在角色之下）。合起来即原作 Draw_0 的序。
            behind, front = scene_render_mod.split_bubble_layers(plan)
            # ★★ 第107轮：画布**固定铺满整屏**，不再跟着桌宠跑。
            #   （第89轮那套"居中 + 四向钳制"跟随摆位是"小窗口"时代的产物，
            #    已于本版废弃 —— 用户明确说「不是跟随移动的窗口」。）
            # ★★★ 第110轮**真机抓帧抓出的活 bug**：`set_plan(behind, view)`
            #   内部会 `resize(view_size)` —— 而 `view = plan_viewport()` 是
            #   **相机尺寸**（= 画面尺寸，不是屏幕尺寸）。它紧跟在上面
            #   `canvas.resize(sw, sh)`（= 整屏）之后 ⇒ **后写覆盖前写** ⇒
            #   画布实际变成"画面那么大"而不是"整屏那么大"。
            #   后果：`paintEvent` 的 `fillRect(self.rect(), 黑)` 只填画面那块 ⇒
            #   **四周黑边不出现**，房间被贴在屏幕左上角（而不是居中 + 满屏黑框）。
            #   ⚠️ 为什么第107/108/109 三轮都没抓到：
            #     · 第107轮离屏录屏是 **800×600 屏 ⇒ 画面恰好也是 800×600**
            #       （4:3 零黑边）⇒ `view == 整屏` ⇒ 覆盖后**看不出差别**（假绿）；
            #     · 第109轮真机虽已现形（记录里 `canvas=(2133,1600)` ≠ 屏 2560×1600），
            #       但那一轮**没断言** canvas == 屏（判据缺口）。
            #   ⇒ 第110轮画面砍半后（1066×800 vs 屏 2560×1600）差异立刻显形。
            # ★ 顺序修正：`set_plan` 会 resize ⇒ 必须**在它之后**把画布铺回整屏，
            #   否则整屏尺寸被画面尺寸覆盖（见上）。`resize` 幂等（尺寸没变时不重排）。
            # ★★★ 第167轮：**上面这条顺序修正只是补后果，现在把原因也拆了**。
            #   `apply_geometry=False` ⇒ `set_plan` 只更新 `_view_size`（绘制坐标
            #   空间），**不动 widget 几何** ⇒ 画布不再每帧在"整屏 ↔ 画面"之间
            #   来回变尺寸。真机实测（`TrayNotifyWnd` 矩形跃迁率当判据，见
            #   `scene_canvas.set_plan` 的 docstring）：那句 resize 让 explorer
            #   把画布当成"反复进出全屏"，通知区宽度在 519↔561 之间跳
            #   （±42px = 一个图标位 @150%）⇒ **用户的托盘在抽搐**。
            #   下面的 `canvas.resize(sw, sh)` 留着当守卫：同值 resize 实测无害
            #   （`view_size` 强制成当前尺寸时仍 0.0/s）。
            canvas.set_plan(behind, view, apply_geometry=False)
            canvas.resize(int(sw), int(sh))
            # ★★★ 第167轮**已结案**，别再当 bug 查第二遍：
            #   只要 App 在跑，通知区就**恒定**比"没开 App"时多占一个图标位
            #   （`TrayNotifyWnd` 519 → 561，+42px），**且稳定不抖**。
            #   这不是本产品的缺陷，是 Windows 的几何规则 —— 最小 Qt 探针实测：
            #     · 200×200 普通窗口 / 200×200+30ms 定时器     ⇒ 519（不占）
            #     · 2560×1600 @(0,0) 铺满屏（不透明 / 半透明同）⇒ 561（占）
            #     · 2561×1601（比屏大）                        ⇒ 561（占）
            #     · 2559×1599 或 2560×1600 @(0,1)（差 1px）    ⇒ 519（不占）
            #   ⇒ 规则是"**有顶层窗口完全盖住显示器** ⇒ 通知区多预留一位"，
            #     与 Qt、与定时器、与运行频率都无关。
            #   ★ 唯一能让托盘恢复的做法是让画布**留 1px 缝**，但那样非桌面场景
            #     （整屏纯黑）边缘会出现一条 1px 壁纸亮线，且"canvas == 屏"被
            #     `canvas_round44` / `check89 I7` 锁着。
            #   ★★ 用户第167轮裁定（原话「不改，保持整屏口径」）⇒ **保持铺满整屏**，
            #      接受那 42px 空位（图标整体左移一点，信息一条没丢）。
            self._place_scene_layer()
            self._update_bubble_overlay(front, view)

            # 4) 有 bg / 物件 才显示画布；纯占位/空 → 隐藏（保持桌面原样）
            if self._scene_layer_frames in (1,):
                try:
                    _kinds = sorted({str(it.get('kind')) for it in (behind or [])})
                    _objs = [it for it in (behind or []) if it.get('kind') == 'obj']
                    _log.info('场景层指令（第%d帧）：view=%s behind=%d kinds=%s '
                              'obj数=%d 前3个rect=%s',
                              self._scene_layer_frames, tuple(view), len(behind or []),
                              _kinds, len(_objs),
                              [tuple(it.get('rect')) for it in _objs[:3]])
                except Exception as _e:
                    _log.info('指令自省失败：%s', _e)
            if behind and any(it.get('kind') in ('bg', 'obj') for it in behind):
                self._show_scene_layer()
            else:
                self._hide_scene_layer()
        except Exception as e:
            _log.debug("场景渲染层更新失败（本帧跳过）: %s", e)

    # ------------------------------------------------------------------
    #  ★★★ 第109轮：原作式场景过渡（淡出 → 换房 → 淡入）
    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    #  ★★★ 第225轮：Outertale 电梯（74800ms 乘坐动画）
    # ------------------------------------------------------------------
    def _elevator_ride_start(self, target_scene, direction='up'):
        """启动一次电梯乘坐（`item_interact.ElevatorProp.on_interact` 调它）。

        行为（规格 = `assets/elevator/_link.json#interior.animation`）：
          ① 记下 `t0` / 目标场景 / 方向（`up` = UT→Outertale，`down` = 回程）；
          ② 之后每帧 `_advance_elevator_ride` 推进；`_update_scene_layer` 在乘坐期间
             用 `elevator_ride.plan_ride(elapsed, view_w, view_h, direction)` 整段替换 plan；
          ③ 满 74800ms ⇒ `request_scene_transition(target)`（淡出 → 换房 → 淡入）。

        :return: 是否**接受**了这次乘坐（`True` = 动画已开始）。
            · `False` = 已在乘坐中 / 场景过渡进行中 / 目标即当前场景 / 参数非法。
        """
        try:
            if not isinstance(target_scene, str) or not target_scene:
                return False
            if self.__dict__.get('_elevator_ride'):
                _log.info('电梯乘坐被忽略：已经在乘坐中')
                return False
            if self.__dict__.get('_scene_trans_active'):
                _log.info('电梯乘坐被忽略：场景过渡进行中')
                return False
            if target_scene == self.__dict__.get('current_scene'):
                return False
            self._elevator_ride = {
                't0': time.time() * 1000.0,
                'target': target_scene,
                'direction': 'down' if direction == 'down' else 'up',
            }
            _log.info('电梯乘坐开始 ⇒ %s（方向 %s，总时长 %d ms）',
                      target_scene, self._elevator_ride['direction'],
                      elevator_ride_mod.TOTAL_MS)
            return True
        except Exception:
            _log.exception('电梯乘坐启动失败（已忽略）')
            self._elevator_ride = None
            return False

    def _advance_elevator_ride(self, now_ms):
        """每帧推进电梯乘坐（挂在 `update_movement` 的 30ms 节拍上）。

        · 不在乘坐中 ⇒ 立刻返回（**零副作用**，不碰画布）；
        · 到点（`elapsed >= TOTAL_MS`）⇒ 清状态 + `request_scene_transition(target)`；
          过渡被拒（开关关 / 无画布 / 已在过渡中）⇒ 退回直接 `switch`（老行为）；
        · 任何异常 ⇒ 安全收尾（清状态），绝不允许"卡在电梯里出不来"。
        """
        ride = self.__dict__.get('_elevator_ride')
        if not ride:
            return
        try:
            t0 = ride.get('t0') or now_ms
            elapsed = now_ms - t0
            if elapsed < elevator_ride_mod.TOTAL_MS:
                return
            target = ride.get('target')
            self._elevator_ride = None
            _log.info('电梯乘坐结束（%.0f ms）⇒ 换房 %s', elapsed, target)
            ok = self.request_scene_transition(target)
            if not ok:
                try:
                    scene = getattr(self, 'scene', None)
                    if scene is not None and target:
                        if scene.switch(target):
                            self._possession_sync_world()
                except Exception:
                    _log.exception('电梯到点后直接换房失败（已忽略）')
        except Exception:
            _log.exception('电梯乘坐推进异常 ⇒ 立即收尾')
            self._elevator_ride = None

    def _load_extra_ops(self):
        """★★★ 第225轮：读 `assets/scenes/_extra_ops.json`（UT/UTY/Outertale 的视觉叠加层）。

        为什么另开一份文件而不是写进场景 `objects`：
          · UT 的 `objects` 被 `check_objs121` **全量复算**钉死（实例表 + 原点表逐条相等）；
          · UTY / Outertale 的 `objects` 被 `verify_objects44` 的守恒账钉死；
          ⇒ 这三作的新增视觉（电梯外景 6 件 + 虚拟门的门贴图）走「只画不交互」的叠加层。
        幂等（读一次缓存）；读不到 ⇒ 空表（叠加层不生效，**不抛**）。
        """
        if self.__dict__.get('_extra_ops_loaded'):
            return self.__dict__.get('_extra_ops') or {}
        self._extra_ops_loaded = True
        out = {}
        try:
            import json
            path = os.path.join(project_root, 'assets', 'scenes', '_extra_ops.json')
            with open(path, 'r', encoding='utf-8') as fh:
                raw = json.load(fh)
            sc = raw.get('scenes') if isinstance(raw, dict) else None
            if isinstance(sc, dict):
                for sid, ops in sc.items():
                    if isinstance(ops, list):
                        out[str(sid)] = [o for o in ops if isinstance(o, dict)]
        except Exception as e:
            _log.warning('_extra_ops.json 读取失败（叠加层不生效）: %s', e)
        self._extra_ops = out
        return out

    def _inject_extra_ops(self, plan, state, canvas):
        """把 `_extra_ops.json` 里当前场景的叠加层指令插进 plan（背景之后、物件之前）。

        坐标口径与 `scene_render.plan_frame` 完全一致：`camera.to_view(pos)` × `scale`。
        任何异常 ⇒ 原样返回 plan（叠加层坏了不许拖垮整帧）。
        """
        try:
            sid = getattr(state, 'scene_id', None)
            ops = (self._load_extra_ops() or {}).get(sid)
            if not ops:
                return plan
            cam = self.__dict__.get('_scene_camera')
            if cam is None:
                return plan
            scale = cam.scale if cam.scale > 0 else 1.0
            extra = []
            for o in ops:
                pos = o.get('pos')
                if not (isinstance(pos, (list, tuple)) and len(pos) == 2):
                    continue
                v = cam.to_view((float(pos[0]), float(pos[1])))
                if v is None:
                    continue
                name = o.get('sprite')
                size = (1, 1)
                if isinstance(name, str) and name:
                    try:
                        got = canvas.assets.sprite_size(name)
                        if isinstance(got, (list, tuple)) and len(got) == 2:
                            size = (max(1, int(round(got[0] * scale))),
                                    max(1, int(round(got[1] * scale))))
                    except Exception:
                        size = (1, 1)
                extra.append({
                    'kind': 'obj',
                    'name': name if isinstance(name, str) else None,
                    'rect': (int(round(v[0] * scale)), int(round(v[1] * scale)),
                             size[0], size[1]),
                    'depth': o.get('depth'),
                    'alpha': 1.0,
                    'room_known': True,
                })
            if not extra:
                return plan
            # 插在「背景/底色/占位」之后、「物件」之前（叠加层 = 房间里的东西）
            idx = 0
            for i, it in enumerate(plan or []):
                if it.get('kind') in ('room_fill', 'bg', 'placeholder'):
                    idx = i + 1
            return list(plan[:idx]) + extra + list(plan[idx:])
        except Exception as e:
            _log.debug('叠加层注入失败（已忽略）: %s', e)
            return plan

    def request_scene_transition(self, scene_id, on_done=None):
        """发起一次**带过渡**的场景切换请求（用户可见入口应走这里）。

        行为（对齐原作，见 `SCENE_TRANSITION_ENABLED` 注释）：
          ① 遮罩 α 从现值线性涨到 1（`SCENE_FADE_OUT_MS`）——"变黑"；
          ② α=1 那一拍执行真正的 `scene.switch(scene_id)`——"换房"；
          ③ α 从 1 线性降到 0（`SCENE_FADE_IN_MS`）——"变亮"。

        :param scene_id: 目标场景 id（必须登记在案，否则 `switch` 会拒）。
        :param on_done: 可选回调 `on_done(ok)`；换房那一拍调一次（`ok` = switch 结果）。
        :return: 是否**接受**了这次过渡请求。
            · `True` = 已进入过渡（画面立刻开始变黑，别处不该再重复发起）；
            · `False` = 未接受（过渡被关 / 无画布 / 已在过渡中 / 目标即当前场景），
              调用方应改走直接 `switch`（老行为）。

        ★ 为什么返回"是否接受"而不是"是否成功换房"：
          本方法是**异步**的（跨多帧），返回值必须在**发起的那一帧**就有意义；
          换房结果走 `on_done`。把两者混在一个返回值里，调用方必然写错
          （"发起成功"被当成"已经到了"）。
        ★ 已经在过渡中 ⇒ 拒绝新请求（不做队列）：原作的 `touched` 守卫
          （`obj_doorA_Other_19`）就是"同一次过渡不重复触发"；多跳走路时
          **每一跳各自发起一次**，依次串行完成。
        """
        if not getattr(self, 'SCENE_TRANSITION_ENABLED', False):
            return False
        if self.__dict__.get('_scene_trans_active'):
            return False
        canvas = getattr(self, 'scene_canvas', None)
        if canvas is None:
            return False
        try:
            if scene_id is None or scene_id == self.__dict__.get('current_scene'):
                return False
        except Exception:
            pass
        self._scene_trans_state = {'phase': 'out', 'on_done': on_done}
        self._scene_trans_target = scene_id
        self._scene_trans_t0 = time.time() * 1000.0
        self._scene_trans_active = True
        _log.info('场景过渡开始 ⇒ %s（淡出 %.0fms / 淡入 %.0fms）',
                  scene_id, self.SCENE_FADE_OUT_MS, self.SCENE_FADE_IN_MS)
        return True

    def _tick_item_props(self):
        """★ 第118轮（第219轮移植）：每帧驱动 `Interactable.update(dt)` —— 真正会**释放全局交互锁**。

        ★★★ 为什么必须有（第118轮真机探针抓到）
        ------------------------------------------
        `companion.Interactable.interact()` 的语义：`on_interact()` 返回 True
        ⇒ 状态置 `MYINTERACT_DIALOG` 并**保持全局锁**（`interact_bus`），
        只有 `update()` 里那条"`dialog_done()` ⇒ 解锁 + 冷却"才会放开。
        而**全仓从来没有人调过 `update()`** ——⇒ 第一次推门进世界
        （`DoorProp` 返回 True）之后，那扇门**永久占着锁**，回到桌面再按 E
        全返回 False（探针实测）。这是"一次交互 = 交互系统永久瘫痪"级的事故。

        ★ 为什么挂在这个 30ms 定时器：`Interactable.update(dt)` 的 `dt` 是**秒**，
          而这里正是全项目统一的 30fps 帧钩子（`update_movement`）；
          挂在 100ms 的动画定时器上会让冷却/解锁慢 3 倍。
        ★ 一次异常**不许**打断整轮：`try/except` 在循环体内（某一件坏掉，
          其余的照样解锁）—— 与 `interact()` 里"一次异常 = 全部失灵"的教训同源。
        """
        props = getattr(self, 'item_props', None)
        if not props:
            return
        dt = 0.03                      # = 本定时器的周期（30fps）
        for p in props:
            try:
                p.update(dt)
            except Exception as e:                               # noqa: BLE001
                _log.debug('道具 update 异常（key=%r，已忽略）: %s',
                           getattr(p, 'key', None), e)

    def _advance_scene_transition(self, now_ms):
        """每帧推进过渡状态机（挂在 `update_movement` 的 30ms 节拍上）。

        ★ 幂等且自洽：不在过渡中 ⇒ 立刻返回（**零副作用**，不碰画布）。
        ★ 任何异常都吞掉并把过渡**安全收尾**（回到 α=0 的不遮挡态）——
          绝不允许"过渡卡住 ⇒ 屏幕永久全黑"这种灾难性失败模式。
        """
        st = self.__dict__.get('_scene_trans_state')
        if not st:
            return
        canvas = getattr(self, 'scene_canvas', None)
        if canvas is None:
            self._scene_trans_state = None
            self._scene_trans_active = False
            return
        try:
            phase = st.get('phase')
            t0 = self.__dict__.get('_scene_trans_t0') or now_ms
            if phase == 'out':
                # 淡出：α 0 → 1（`obj_fadeout`：`image_alpha += 0.08`）
                span = float(self.SCENE_FADE_OUT_MS) or 1.0
                a = (now_ms - t0) / span
                if a >= 1.0:
                    # 到点 ⇒ **换房那一拍**（原作 `Alarm_2`：room_goto + fadein）
                    canvas.set_transition_alpha(1.0)
                    self._do_scene_transition_swap(st)
                    st['phase'] = 'in'
                    self._scene_trans_t0 = now_ms
                else:
                    canvas.set_transition_alpha(a)
            elif phase == 'in':
                # 淡入：α 1 → 0（`obj_persistentfadein`：`image_alpha += -0.08`）
                span = float(self.SCENE_FADE_IN_MS) or 1.0
                a = 1.0 - (now_ms - t0) / span
                if a <= 0.0:
                    canvas.set_transition_alpha(0.0)
                    self._scene_trans_state = None
                    self._scene_trans_target = None
                    self._scene_trans_active = False
                    _log.info('场景过渡结束（画面已恢复）')
                else:
                    canvas.set_transition_alpha(a)
            else:
                # 未知阶段（不该发生）⇒ 安全收尾
                canvas.set_transition_alpha(0.0)
                self._scene_trans_state = None
                self._scene_trans_active = False
        except Exception:
            _log.exception('场景过渡推进异常 ⇒ 立即收尾（绝不卡在全黑）')
            try:
                canvas.set_transition_alpha(0.0)
            except Exception:
                pass
            self._scene_trans_state = None
            self._scene_trans_active = False

    def _do_scene_transition_swap(self, st):
        """过渡的**换房那一拍**：执行真正的 `switch` 并通知回调。

        与 `travel_to_scene` 的宿主侧纪律同源：换房成功要 `_possession_sync_world()`
        （重算明/暗世界）；失败**如实记录**，不伪造"到了"。
        ★ 回调异常不影响换房结果（`on_done` 是可选观察者）。
        """
        target = self.__dict__.get('_scene_trans_target')
        ok = False
        try:
            scene = getattr(self, 'scene', None)
            if scene is not None and target is not None:
                ok = bool(scene.switch(target))
                if ok:
                    self._possession_sync_world()
                    _log.info('场景过渡换房 ⇒ %s（成功）', target)
                else:
                    _log.info('场景过渡换房 ⇒ %s（switch 拒绝，保持原场景）', target)
        except Exception:
            _log.exception('场景过渡换房异常（已忽略，画面照常淡入）')
        cb = st.get('on_done') if isinstance(st, dict) else None
        if callable(cb):
            try:
                cb(ok)
            except Exception:
                _log.exception('场景过渡回调抛异常（已忽略）')

    #: ★★★ 第200轮 B′：桌面四扇门**钉在屏幕哪条边**（表驱动，改这里即可）。
    #: 值为 `(边, 边距比例)`；边距按**房间**尺寸取比例，避免不同分辨率下贴太死。
    #: 四扇门本来就是手工加的入口（`authored: true`），不是原作门数据。
    _DESKTOP_DOOR_EDGE = {
        'desk_door_oneshot': 'top',
        'desk_door_niko_home': 'bottom',
        'desk_door_ut': 'left',
        'desk_door_deltarune': 'right',
    }

    def _pin_desktop_doors(self, state, room_rect, canvas):
        """登记桌面四扇门属于屏幕哪条边（★ 第201轮：不再参与房间坐标换算）。

        ★ 为什么不再换算 `pos`：第200轮旧实现把门 `pos` 重算到房间四边，但桌面房间
          是 320×240 逻辑、取景框 711×533，门只能到「框边」到不了「屏幕边」。
          第201轮改法：`pos` 保持 JSON 原始值不动，真正贴屏幕边的动作放在
          `_update_scene_layer` 里 —— 拿到 `plan` 后把 4 扇门的 `rect` 就地改写成
          屏幕坐标（见 `_rewrite_desktop_door_rects`）。

        ★ 本函数现在只登记「哪扇门属于哪条边」（表驱动，改 `_DESKTOP_DOOR_EDGE`
          即可），结果存 `self._desktop_door_edges` 供同帧改写用。
        ★ `room_rect` / `canvas` 参数现在不再使用（保留签名，调用点 L9826 不动）。
        ★ 幂等：结果只由 `_DESKTOP_DOOR_EDGE` 决定，与上一帧无关。★ 永不抛。
        """
        try:
            edges = {}
            objs = getattr(state, 'objects', None) or []
            for o in objs:
                if not isinstance(o, dict):
                    continue
                oid = o.get('id')
                if oid in self._DESKTOP_DOOR_EDGE:
                    edges[oid] = self._DESKTOP_DOOR_EDGE[oid]
            self._desktop_door_edges = edges
            if edges and not self.__dict__.get('_door_pin_logged'):
                self._door_pin_logged = True
                _log.info('桌面门登记边：%s', edges)
        except Exception as e:
            _log.debug("桌面门登记边失败（已忽略）: %s", e)

    def _rewrite_desktop_door_rects(self, plan, sw, sh, state):
        """★ 第201轮：桌面四扇门 `rect` 就地改成屏幕坐标（贴屏幕四边）。

        为什么必须在 `plan_frame` **之后**改：`plan_frame` 内部用 `viewport_size`
        （房间像素 711×533）做 `visible_in_view` 剔除，门只有先按房间坐标进 `plan`
        才不会被删。所以「贴屏幕边」只能在拿到 `plan` 之后对 4 条门指令就地改写
        `rect`（w/h 不变）。

        ★ 匹配：桌面场景只有 4 个物件（= 4 扇门），`plan_frame` 按 `state.objects`
          顺序产出 `kind=='obj'` 条目 ⇒ 两者同序 zip。
        ★ 位置（任务书 §三.3）：上/下门水平居中、左/右门垂直居中，四边零边距。
          w/h 保持 `sprite_size × scale` 不变（不缩放门）。
        ★ 永不抛。
        """
        self._desktop_door_rects = {}          # 第219轮：每帧先清空（未画成 ⇒ 空表）
        try:
            edges = self.__dict__.get('_desktop_door_edges') or self._DESKTOP_DOOR_EDGE
            objs = getattr(state, 'objects', None) or []
            doors = [(o, edges.get(o.get('id'))) for o in objs
                     if isinstance(o, dict) and o.get('id') in edges]
            plan_objs = [it for it in (plan or [])
                         if isinstance(it, dict) and it.get('kind') == 'obj']
            if not doors or len(plan_objs) != len(doors):
                _log.debug('桌面门改写跳过：doors=%d plan_obj=%d',
                           len(doors), len(plan_objs))
                return
            rects = {}
            for (_o, edge), it in zip(doors, plan_objs):
                rect = it.get('rect')
                if not (isinstance(rect, (list, tuple)) and len(rect) == 4):
                    continue
                w = float(rect[2])
                h = float(rect[3])
                if edge == 'top':
                    x, y = (sw - w) / 2.0, 0.0
                elif edge == 'bottom':
                    x, y = (sw - w) / 2.0, sh - h
                elif edge == 'left':
                    x, y = 0.0, (sh - h) / 2.0
                else:  # right
                    x, y = sw - w, (sh - h) / 2.0
                it['rect'] = (int(round(x)), int(round(y)),
                              int(round(w)), int(round(h)))
                oid = _o.get('id')
                if isinstance(oid, str) and oid:
                    rects[oid] = it['rect']
            # ★ 第219轮（自118移植）：本帧门屏幕矩形表 —— 供 `_desktop_door_pick`
            #   量「宠物 ↔ 门」的屏幕间距（取本帧刚改写过的 rect，单一真源）。
            self._desktop_door_rects = rects
        except Exception as e:
            _log.debug("桌面门改写失败（已忽略）: %s", e)

    def _scene_is_desktop_scene(self):
        """★ 第112轮 #47：当前场景是不是**桌面**（门渐显只在桌面适用）。

        ★ 为什么不用 `_scene_is_transparent()` 代替：那个判的是"背景声明透明"，
          虽然今天恰好只有桌面透明，但**语义不同**（将来若有个别的透明场景，
          用它会误开渐显）。这里按 `scene_id` 判，口径与用户逐字的
          「只针对**桌面上的** ut 和三角符文的门」一致。

        取不到 / 任何异常 ⇒ `False`（保守：宁可不做效果，也不要在大世界里
        把门刷成半透明 —— 那会是个真 bug）。
        """
        try:
            state = self.__dict__.get('_scene_state')
            if state is None:
                state = getattr(self, 'current_scene_state', None)
            if state is None:
                return False
            sid = getattr(state, 'scene_id', None)
            if sid is None and isinstance(state, dict):
                sid = state.get('scene_id')
            return sid == 'desktop'
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
            return False

    def _scene_is_transparent(self):
        """★ 第107轮：当前场景是否**声明式透明**（= 桌面场景，背景就是用户壁纸）。

        判据来自场景数据本身（`scene_render.TRANSPARENT_BG`），**不靠场景名硬编码**
        —— 这样将来别的场景若声明透明也能正确处理（"任何场景都全屏盖住"是默认，
        "透明"是数据显式声明的例外）。

        非桌面场景 ⇒ 返回 False ⇒ 画布铺不透明黑底、完全盖住桌面（用户口径
        「不透过桌面壁纸，图标任务栏等一切东西」）。
        取不到场景 / 任何异常 ⇒ 返回 **False**（保守：宁可多盖一层黑，
        也不要漏出来透出桌面 —— 与"判不出世界取暗世界"同一条保守口径）。
        """
        try:
            state = self.__dict__.get('_scene_state')
            if state is None:
                state = getattr(self, 'current_scene_state', None)
            if state is None:
                return False
            bg = getattr(state, 'bg', None)
            if bg is None and isinstance(state, dict):
                bg = state.get('bg')
            return bg == scene_render_mod.TRANSPARENT_BG
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
            return False

    def _place_scene_layer(self):
        """把场景画布摆到**整屏固定位置**（第107轮；不再跟随桌宠）。

        ★★★ 为什么废弃第89轮那套"居中 + 四向钳制"（用户第107轮澄清）
        ------------------------------------------------------------
        第89轮的画布是个 **680×510 的小窗口**，"跟着桌宠走"才看得出"我的桌宠在
        这个场景里"。但用户第107轮明确：「场景是全屏，**不是跟随移动的窗口**，
        是像原作全屏后的效果似的」+「按场景比例铺满、留黑边」。
        ⇒ 画布改为**铺满整块屏幕**、位置固定不变（画面居中由
        `set_output_offset` 负责，四周黑边由 `set_opaque_bg` 的黑底负责）。
        跟随摆位在这里**只剩"摆到屏幕原点"**这一件事。

        ★ 用主屏几何（不是虚拟桌面）：多屏合并时 `x()` 可能是负的
          （`_virtual_screen_rect()` 的原点），而画布是**一块屏**的东西。
        """
        try:
            canvas = self.scene_canvas
            if not getattr(canvas, 'as_window', False):
                return                      # 子控件模式：坐标相对父窗口，不摆
            scr = QApplication.primaryScreen()
            if scr is None:
                return
            g = scr.geometry()
            canvas.move(int(g.x()), int(g.y()))
            # ★★ 第89轮真机关键：独立透明窗口 **move/resize 之后必须显式重绘**。
            #   实测（`cv.grab()` 画得出 8 扇门、屏幕截图上却一个都没有）：
            #   Windows 对 `WA_TranslucentBackground` 顶层窗口的合成依赖 backing
            #   store，`move()` 不会自动触发一次全窗重绘 ⇒ 上屏的还是"上一帧/空"
            #   的内容。`grab()` 会强制离屏渲染，所以**只有 grab 能看见、屏幕看不见**
            #   —— 判据与事实脱节的又一例。⇒ 摆位后显式 `repaint()`（同步）。
            canvas.repaint()
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)

    def set_pet_scale(self, scale=None, step=None, persist=True):
        """★★★ 第107轮：**手动 / 半自动调整宠物大小**，并让场景与 UI 随之同源。

        :param scale: 相对**场景**的目标倍率。`None` ⇒ 按 `step` 在当前值上加减。
        :param step: 相对步长（如 `+0.1` / `-0.1`）。`scale` 给了就忽略它。
        :param persist: 是否写回 `customization_config.json`。
        :return: 实际生效的倍率（已钳进 `PET_SCALE_MIN..PET_SCALE_MAX`）。

        ★★★ 三者同源（本项目最贵的坑 = "两处各写一份真源、改一处忘另一处"）
        ----------------------------------------------------------------
        ① **宠物渲染**：`_cached_scale_factor = camera.scale × pet_scale`
           —— 宠物窗口 = 精灵容器 × 这个值。乘 `camera.scale` 是"与场景同比例"，
           再乘 `pet_scale` 是用户可调的"相对场景倍数"。
        ② **场景**：`camera.scale` 由屏幕决定（`fit_camera_to_screen`），
           本方法**不**改它 —— 场景的屏幕大小是屏幕的固有上限。
        ③ **UI**：`ui_scale()` 由 `pet_scale` 派生（对 1.0 取平方根）。
        """
        try:
            cur = float(self.pet_scale)
        except (TypeError, ValueError):
            cur = self.PET_SCALE_DEFAULT
        try:
            if scale is None:
                s = float(step) if step is not None else 0.0
                target = cur + s
            else:
                target = float(scale)
        except (TypeError, ValueError):
            return cur
        # 钳位（不是报错 —— 与全项目"越界一律钳"口径一致）
        if target < self.PET_SCALE_MIN:
            target = self.PET_SCALE_MIN
        elif target > self.PET_SCALE_MAX:
            target = self.PET_SCALE_MAX
        # 归整到步长（避免 1.0000000001 这类浮点噪声进配置文件）
        target = round(target / self.PET_SCALE_STEP) * self.PET_SCALE_STEP
        target = round(target, 2)
        if target < self.PET_SCALE_MIN:
            target = self.PET_SCALE_MIN
        elif target > self.PET_SCALE_MAX:
            target = self.PET_SCALE_MAX

        self.pet_scale = target
        # ★ 重算宠物渲染倍率（= 场景 scale × 相对倍率）
        self._refresh_pet_render_scale()
        # ★★★ 第108轮：把 UI 倍率**真正下发**给对话框 / 菜单等控件。
        #   `ui_scale()` 原先只有定义、零消费（缺口②：「UI 也要放大」只做了一半）。
        self._apply_ui_scale()
        if persist:
            self._persist_pet_scale(target)
        _log.info('宠物缩放 = %.2f（相对场景；渲染倍率 %.3f）',
                  target, self.__dict__.get('_cached_scale_factor', 0.0))
        return target

    def _apply_ui_scale(self):
        """★★★ 第108轮：把 `ui_scale()` 下发给各个 UI 控件（缺口②的落地）。

        ★ 为什么是"下发"而不是"各控件自己去问倍率"
        ----------------------------------------
        倍率真源只有一处（本类的 `ui_scale()`，由 `pet_scale` 派生）。若让每个
        控件自己去宿主身上取，就产生了 N 个"谁知道倍率"的入口 —— 这正是本项目
        反复踩的"两份真源"裂缝。⇒ 宿主统一算一次、统一发。

        ★ 为什么用 `getattr` 逐个试而不是写死控件名
        ----------------------------------------
        控件可能**没建出来**（道具系统初始化失败 ⇒ `item_menu_ui is None`；
        对话框在极早期也可能还没建）。逐个 `getattr` + 判 `apply_ui_scale` 可调用，
        ⇒ 少一个控件不影响其余控件（"缺一个不该全废"）。

        ★ 幂等：`apply_ui_scale` 自身从基准重算（见其 docstring），重复调用无副作用。
        """
        try:
            s = float(self.ui_scale())
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
            return None
        done = []
        for name in ('dialogue_ui', 'item_menu_ui'):
            try:
                w = getattr(self, name, None)
                fn = getattr(w, 'apply_ui_scale', None)
                if callable(fn):
                    fn(s)
                    done.append(name)
            except Exception as e:
                # 单个控件缩放失败不许拖垮其余（更不许拖垮设档动作本身）
                _log.debug('UI 缩放下发失败（%s）: %s', name, e)
        return done

    def _refresh_pet_render_scale(self):
        """按 **场景 scale × 相对倍率** 重算宠物渲染倍率（幂等、永不抛）。

        ★ 为什么宠物倍率必须**乘** `camera.scale` 而不是直接用：
          `_cached_scale_factor` 是"每逻辑像素多少屏幕像素"，必须与场景同一把尺
          —— 否则宠物在 2560 屏与 800 屏上占房间的比例会不一致（实测：
          直接用 2.0 时，2560 屏上 Ralsei 只有 82px 高，而一块瓦片就 107px，
          人比砖还小）。
        ★ 拿不到相机（相机没建）⇒ 退回纯相对倍率（不静默改成别的数）。
        """
        try:
            rel = float(self.pet_scale)
        except (TypeError, ValueError):
            rel = 1.0
        sc = 2.0
        try:
            cam = self.__dict__.get('_scene_camera')
            if cam is not None:
                sc = float(getattr(cam, 'scale', 2.0)) or 2.0
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
        v = sc * rel
        # 保底：太小会让窗口退化成 1px（渲染层会 max(1,..)，但那等于看不见）
        if v < 0.1:
            v = 0.1
        self._cached_scale_factor = v

    def _load_persisted_pet_scale(self):
        """★★★ 第107轮：启动时把用户存过的宠物倍率读回来（失败一律容忍）。

        读取优先级：`appearance.pet_scale`（新键，数字）→ `appearance.size`
        （旧键，档位名 `small/normal/large/giant`）→ 默认 `PET_SCALE_DEFAULT`。

        ⚠️ 只写内存字段（`pet_scale` / `_cached_scale_factor`），**不触发**任何
          重算 —— 因为本方法在 `init_camera()` **之前**调用，那之后紧跟着的
          `fit_camera_to_screen()` 会把比例关系一次性建对。
        ⚠️ 任何异常（配置损坏 / 字段类型不对）⇒ 保持默认值，绝不让桌宠起不来。
        """
        try:
            cs = getattr(self, 'customization', None) or getattr(self, 'customization_system', None)
            data = getattr(cs, 'customization_data', None) if cs is not None else None
            if not isinstance(data, dict):
                return
            app = data.get('appearance')
            if not isinstance(app, dict):
                return
            v = app.get('pet_scale')
            if v is None:
                # 旧键：档位名 → **相对场景倍率**（第107轮语义；见类常量说明）
                name = app.get('size')
                if isinstance(name, str):
                    _map = {'small': 0.6, 'normal': 1.0, 'large': 1.6, 'giant': 2.4}
                    v = _map.get(name)
            if v is None:
                return
            v = float(v)
            if v < self.PET_SCALE_MIN:
                v = self.PET_SCALE_MIN
            elif v > self.PET_SCALE_MAX:
                v = self.PET_SCALE_MAX
            self.pet_scale = round(v, 2)
            self._cached_scale_factor = self.pet_scale
            _log.info('读回宠物缩放设定：%.2f', self.pet_scale)
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)

    def _persist_pet_scale(self, value):
        """把宠物倍率写回 `customization_config.json` 的 `appearance`。

        ★ 落到**既有**的 `size` 字段（`small/normal/large/giant` 那套是第 1 轮
          留下的**零消费者**占位；第107轮把它**真正接上**：数字倍率写 `pet_scale`
          子键，档位名 `size` 同时维护以便旧读取方仍能工作）。
        ⚠️ 写失败只记日志 —— 存不下配置不该让调整当场失效（内存里已生效）。
        """
        try:
            cs = getattr(self, 'customization', None) or getattr(self, 'customization_system', None)
            if cs is None:
                return
            data = getattr(cs, 'customization_data', None)
            if not isinstance(data, dict):
                return
            app = data.setdefault('appearance', {})
            app['pet_scale'] = float(value)
            # 档位名（向后兼容，按第107轮的"相对场景倍率"语义分档）
            if value <= 0.8:
                app['size'] = 'small'
            elif value <= 1.3:
                app['size'] = 'normal'
            elif value <= 1.9:
                app['size'] = 'large'
            else:
                app['size'] = 'giant'
            save = getattr(cs, 'save_config', None)
            if callable(save):
                save()
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)

    def ui_scale(self):
        """★★★ 第107轮：**UI 缩放倍率**（对话框等「游戏中的对话框之类」）。

        与宠物/场景**同源**：直接由 `pet_scale` 派生，但**不**用满 —— UI 若与
        像素精灵同倍率会大得离谱（2.5× 的对话框会占掉半屏）。取
        `sqrt(pet_scale / PET_SCALE_DEFAULT)` 是折中：默认档（1.0）时 UI **不**放大，
        宠物 2.5 时 UI 放大 1.58×，宠物 0.4 时 UI 缩到 0.63×。
        ⇒ 保证"默认档不动、只有用户主动放大宠物时 UI 才跟着温和放大"。

        返回 `[0.5, 3.0]` 内的浮点（下限保护避免对话框缩到不可读，
        上限保护避免极端倍率把 UI 撑爆屏）。
        """
        try:
            base = float(self.PET_SCALE_DEFAULT) or 1.0
            cur = float(self.pet_scale)
            r = (cur / base) ** 0.5
        except Exception:
            r = 1.0
        if r < 0.5:
            r = 0.5
        elif r > 3.0:
            r = 3.0
        return r

    def _show_scene_layer(self):
        """显示场景画布（独立窗口模式下摆到桌宠中心）。

        ★★★ 第89轮真机血泪：**独立窗口绝不能调 `lower()`**（第93轮转为铁律）
        ----------------------------------------------------------------
        `lower()` 在**子控件模式**下是把画布压到 `sprite_label` 之下，语义正确。
        但画布改成**独立顶层窗口**后，`lower()` 的语义变成"沉到**所有窗口**之下"
        —— 在 Windows 上会连同桌面壳一起被压下去，结果整块画布**不上屏**。
        症状极具迷惑性：
          · `cv.grab()`（离屏渲染）**8 扇门清清楚楚**；
          · 屏幕截图 **blue=3 / green=0，一个门都没有**；
          · 而 `pixel diff` 有微小差异 ⇒ 看起来"上屏了但内容不对"。
        真相是**窗口压根被沉到桌面下面**。
        ⇒ 独立窗口模式**跳过 lower()**，改为 `raise_()` 保持在桌宠之上。
        """
        try:
            canvas = self.scene_canvas
            # ★ 先摆位再 show：否则会先在 (0,0) 闪一帧
            self._place_scene_layer()
            if not canvas.isVisible():
                canvas.show()
                self._scene_layer_visible = True
                self._place_scene_layer()   # show 后尺寸才定，二次校正
            # ★★ `lower()` **必须**挂 `as_window` 守卫（check89 I4 守这条）：
            #   独立顶层窗口下 `lower()` 的语义是"沉到**所有窗口**之下"，
            #   会连同桌面壳一起被压下去 ⇒ 整块画布不上屏。
            if getattr(canvas, 'as_window', False):
                # 独立顶层窗口：**不 lower**，反要 raise_（见 docstring 的血泪）
                # ★★★ 第167轮：**置顶态下不许再 raise_** —— 画布与宠物同在置顶
                #   带里，`raise_()` 会把画布顶到宠物之上 ⇒ 非桌面场景是不透明
                #   整屏黑底，一 raise 就把角色整只盖没。置顶态的层序由
                #   `_set_scene_topmost` 一次排定，这里不参与。
                if not getattr(self, '_scene_topmost_on', False):
                    canvas.raise_()
            else:
                canvas.lower()   # 子控件模式：压到 sprite_label 之下
            # ★ 第167轮：画布**显示出来之后**再成组置顶（桌面场景自动落回不置顶）
            self._set_scene_topmost(True)
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)

    def _hide_scene_layer(self):
        """隐藏场景画布（桌面场景 / 场景系统不可用时）。"""
        try:
            canvas = self.scene_canvas
            if canvas.isVisible():
                canvas.hide()
            self._scene_layer_visible = False
            # ★ 第167轮：画布都不显示了 ⇒ 没有"盖住一切"的理由，成组还原
            self._set_scene_topmost(False)
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)

    # ------------------------------------------------------------------
    #  ★★★ 第167轮：场景层「成组置顶」
    #  用户口径（逐字）：「**就是只有桌面显示正常的，其余都置顶**」
    #  ⇒ 桌面场景 = 不置顶（现状即"正常"）；除桌面外的所有场景 = 置顶。
    #  这一节同时结掉第99轮遗留的「置顶 vs 禁置顶」口径冲突：
    #  禁的是**窗口标志**（`round13_build E1` / `check89 I2` 守着，改标志会重建
    #  原生窗口、且让遮挡关系永久失效），这里只走 `SetWindowPos` 的 z 序开关，
    #  两件事互不冲突。
    # ------------------------------------------------------------------
    def _scene_topmost_targets(self):
        """收集要参与置顶的**顶层窗口**，返回 `[(名字, hwnd), ...]`。

        顺序 = **提升顺序**，不是随手排的：
        `SetWindowPos(hwnd, HWND_TOPMOST)` 会把窗口放到"置顶带"的**最上面**
        ⇒ 后设置的压在前者之上。所以要的画面序
        「画布（背景）＜ 宠物 ＜ 灵魂／幽灵」就得**按这个顺序**依次设置。

        ⚠️ 一件都拿不到时返回空表（调用方照样翻转状态位，免得每帧重试同一件
           不可能的事）；单件失败只跳过它，绝不连累其余
           （灵魂/幽灵都有总开关，关掉时是 None）。
        """
        out = []
        for _name in ('scene_canvas', 'self', 'soul', 'ghost'):
            try:
                w = self if _name == 'self' else getattr(self, _name, None)
                if w is None:
                    continue
                # ⚠️ 已析构的 QWidget 调 winId() 会抛 RuntimeError ⇒ 必须逐件包
                hwnd = int(w.winId())
                if hwnd:
                    out.append((_name, hwnd))
            except Exception as e:
                _log.debug("取场景层窗口句柄失败（跳过 %s）: %s", _name, e)
        return out

    def _scene_topmost_targets_ordered(self):
        """★★★ 第191轮：置顶提升用的**带人物排序**版本（返回 `[(名字, hwnd)]`）。

        与 `_scene_topmost_targets` 的差别只有一件事：**桌宠和在场 NPC 一起按
        脚底 Y 升序排**，而不是"桌宠永远在 NPC 上面"。

        ★ 为什么必须排：置顶带内的前后关系由 `SetWindowPos(HWND_TOPMOST)` 的
          **调用顺序**决定（后设的在上），没法用"插到某人之后"表达。若把 NPC
          一股脑排在桌宠之后，站在 Ralsei 前面的人也会被他盖住 —— 与桌面模式
          （按脚底 Y 插 z 序）给出**两个相反的答案**，那正是"同一份规则两处算"。
        ★ 底层仍是同一个 `_scene_topmost_targets`：画布永远第一（最底），
          灵魂/幽灵永远最后（最上），只有中间的"人"重新排序。
        """
        base = self._scene_topmost_targets()
        canvas = [t for t in base if t[0] == 'scene_canvas']
        top = [t for t in base if t[0] in ('soul', 'ghost')]
        pet = [t for t in base if t[0] == 'self']
        people = []
        for name, hwnd in pet:
            try:
                fy = float(self.pos().y() + self.height())
            except Exception:
                fy = 0.0
            people.append((fy, name, hwnd))
        layer = self.__dict__.get('_npc_body_layer')
        if layer is not None:
            try:
                for nid, hwnd, fy in layer.visible_windows():
                    people.append((fy, 'npc:%s' % nid, hwnd))
            except Exception as e:
                _log.debug('取 NPC 本体窗口失败（置顶只排桌宠）: %s', e)
        # 脚底更靠下的人在前（与 `pick_insert_after_by_foot_y` 同一条口径）
        people.sort(key=lambda t: (t[0], t[1]))
        return canvas + [(n, h) for _fy, n, h in people] + top

    def _set_scene_topmost(self, on):
        """把「画布 ＋ 宠物 ＋ 灵魂 ＋ 幽灵」**成组**置顶 / 还原。

        ★★★ 为什么必须成组，而不能只把画布置顶
        ----------------------------------------
        画布是**背景层**（角色由 `sprite_label` 画，压在它之上）。
        只把画布提到置顶带 ⇒ 置顶带里就它一个 ⇒ 宠物反被**整屏不透明场景盖没**
        （非桌面场景铺黑底盖住桌面，用户会看到"Ralsei 不见了"）。
        ⇒ 要么一起置顶，要么一起不置顶，没有中间态。

        ★ 归一：**桌面场景永不置顶**。调用点因此可以无脑传 `True`，
          桌面场景自己在函数里落回"不置顶"，不必让每个调用点重复判一次。

        ★ 幂等：只在 `_scene_topmost_on` **翻转**时真动 z 序。本函数每帧都会被
          `_show_scene_layer` 调到 —— 不幂等就是每秒几十次 `SetWindowPos`
          （闪烁 + 白烧 CPU）。
        ★ 但**第一次**调用一定要真打（状态位初值 `None` = 未定），原因见
          `__init__` 里那段：初值写 `False` 会让桌面场景的第一次调用被
          "没翻转"挡掉，启动时那点 topmost 就留下来了。

        ★ 为什么不改窗口标志：那是建楼硬契约禁止的（见本节顶上的说明）。
          这里走 `floor_manager.HWND_TOPMOST / HWND_NOTOPMOST`，只动 z 序、
          不动位置/大小/焦点（`SWP_NOMOVE|SWP_NOSIZE|SWP_NOACTIVATE`）。

        返回是否处于置顶态（异常一律返回 False，保持原 z 序）。
        """
        try:
            # ★ 保守归一：**场景还没认出来 ⇒ 不置顶**。
            #   `_scene_is_desktop_scene()` 取不到场景时返回 False（语义是
            #   "不是桌面"），若直接拿它取反，就会在"场景系统还没起来"时
            #   把宠物+灵魂+幽灵一股脑提到所有窗口之上 —— 那是个很显眼的
            #   骚扰性 bug。⇒ 先确认 scene_id 认得出来，再谈置顶。
            #   （场景未知的常规路径已经在 `_update_scene_layer` 里走 hide 分支，
            #     这里只是把"万一"兜住。）
            _state = self.__dict__.get('_scene_state')
            if _state is None:
                _state = getattr(self, 'current_scene_state', None)
            _sid = getattr(_state, 'scene_id', None) if _state is not None else None
            if _sid is None and isinstance(_state, dict):
                _sid = _state.get('scene_id')
            _unknown = not (isinstance(_sid, str) and _sid)
            want = (not _unknown) and bool(on) and not self._scene_is_desktop_scene()
            # ★ 注意：这里比的是**原值**（可能是 `None`），不是 `bool(...)`。
            #   转成 bool 的话 `None` 会变 `False`，桌面场景又恰好 `want=False`
            #   ⇒ 第一次调用照样被"没翻转"挡掉，等于白设了 None 初值。
            _cur = getattr(self, '_scene_topmost_on', None)
            if want == _cur:
                return bool(_cur)
            # ★★ 第191轮：置顶带里的"人"要**按脚底 Y** 排（桌宠与 NPC 混排），
            #   否则站在 Ralsei 前面的人会被他盖住 —— 与桌面模式的 z 序给出相反答案。
            #   排序与"画布最底 / 灵魂幽灵最上"的极性由那个方法自己保证。
            targets = self._scene_topmost_targets_ordered()
            if not want:
                # 还原时**反着摘**：从最上面那件开始，最后落到画布
                targets = list(reversed(targets))
            after = (floor_manager_mod.HWND_TOPMOST if want
                     else floor_manager_mod.HWND_NOTOPMOST)
            done = 0
            for _name, hwnd in targets:
                if FloorManager.set_window_behind(hwnd, after):
                    done += 1
            # ★ 状态位照翻（哪怕一个句柄都没拿到）：否则每帧都会重试同一件不可能的事
            self._scene_topmost_on = want
            # ★★ 第167轮：这行**只能是 debug**，不能是 info。
            #   它是"每次状态翻转"的诊断，一次换场景就打一行；写成 info 会把
            #   它塞进**所有构造 `RalseiPet()` 的 G2 套件的 stdout**（实测：
            #   round8_anim / soul_round55 / check99 / check89 / npc_persona55 /
            #   npc_place56 / check67 / check73 八个套件同时 DIFF，判定一个字没变）
            #   ⇒ 那正是第138/146轮那条「判据/输出里不许含时相量」的同类坑。
            _log.debug('场景层置顶%s：%d/%d 个窗口（画布/宠物/灵魂/幽灵）',
                       '开' if want else '关', done, len(targets))
            return want
        except Exception as e:
            _log.debug("场景层置顶失败（保持原 z 序）: %s", e)
            return bool(getattr(self, '_scene_topmost_on', False))

    # ------------------------------------------------------------------
    #  球容器（第50轮）—— 「Ralsei 在光世界必须被扭蛋球罩住」
    # ------------------------------------------------------------------
    def _ensure_bubble_field(self):
        """惰性建 `BubbleField`（避免在 `__init__` 里新增构造期依赖）。"""
        fld = self.__dict__.get('_bubble_field')
        if fld is None:
            try:
                fld = bubble_system_mod.BubbleField()
            except Exception as e:
                _log.warning('扭蛋球字段初始化失败（球不可用，其余功能照常）: %s', e)
                fld = None
            self._bubble_field = fld
        return fld

    def _current_world(self):
        """当前场景的明 / 暗世界（判据来自 `_worlds.json`；判不出 → `'dark'`）。

        ⚠️ `'dark'` 只是**兜底初值**（与第48轮道具域同口径，且记日志不静默）：
           判不出时取暗世界 —— 而球只在光世界被需要 ⇒ 判不出时**不显示球**
           是更保守的一侧。
        """
        try:
            scene = self.__dict__.get('_scene_state')
            if scene is not None:
                w = scene_system_mod.world_of_scene(scene)
                if w in ('light', 'dark'):
                    return w
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
        return 'dark'

    def _active_bubbles(self, room_rect):
        """组装「谁被装在扭蛋球里」（★ 第50轮）—— `plan_frame(bubbles=)` 的入参。

        没有球在场 → `[]`（老调用方**零行为变化**）。

        ★ 坐标口径（与 `_pet_target_rect` 同一套"屏幕 → 房间世界"归一化）：
          球心 = 角色在房间世界里的位置 ⇒ 角色恒在球心 ⇒ **不穿模**。
        ★ 球的**缩放**由角色显示像素反推（`scene_render.fit_scale`），
          而不是硬用原作的 1.55 —— 后者在小角色上会让角色顶出球外。
        """
        fld = self._ensure_bubble_field()
        if fld is None or len(fld) == 0:
            return []
        rect = self._pet_target_rect(room_rect)
        if not rect or len(rect) != 4:
            return []
        cx = (float(rect[0]) + float(rect[2])) / 2.0
        cy = (float(rect[1]) + float(rect[3])) / 2.0
        try:
            lw = max(1, int(self.sprite_label.width()))
            lh = max(1, int(self.sprite_label.height()))
        except Exception:
            lw = lh = 1
        out = []
        for cid in fld.holders():
            b = fld.get(cid)
            if b is None:
                continue
            try:
                b.tick(1)          # 推进"出现/消失"的 alpha 与旋转缓动
            except Exception as e:
                _log.debug("球 %s 推进失败（已忽略）: %s", cid, e)
            try:
                scale = scene_render_mod.fit_scale(lw, lh)
            except Exception:
                scale = 1.0
            try:
                flt = b.filters()
            except Exception:
                flt = None
            out.append({
                'char': cid,
                'ball_xy': (cx, cy),
                'char_xy': (cx, cy),
                'scale': scale,
                'angle': getattr(b, 'angle', 0.0),
                'alpha': getattr(b, 'alpha', 1.0),
                'char_size': (lw, lh),
                'char_sprite': None,   # 角色像素由 `sprite_label` 画，本层只带滤镜
                'char_frame': 0,
                'filter': flt,
            })
        return out

    def _update_bubble_overlay(self, front_plan, view):
        """把球的前层（含"塑料滤镜"）画到**角色之上**（★ 第50轮）。"""
        ov = self.__dict__.get('bubble_overlay')
        if ov is None:
            return
        try:
            if front_plan:
                ov.set_plan(front_plan, view)
                if not ov.isVisible():
                    ov.show()
                ov.raise_()   # 保证在 `sprite_label` 之上（否则球壳被角色盖住）
            elif ov.isVisible():
                ov.hide()
        except Exception as e:
            _log.debug("球前层更新失败（本帧跳过）: %s", e)

    def toggle_bubble(self, char_id=None, on=None):
        """套上 / 脱下扭蛋球（★ 第50轮的**交互入口**，供菜单 / 对话 / 热键调用）。

        * `char_id` 缺省 = `'ralsei'`（用户口径里唯一"必须靠球"的角色）。
        * `on=None` ⇒ 反转当前状态；`on=True/False` ⇒ 显式指定。
        * 「可以随时脱下来（除了 lancer）」与"Ralsei 在光世界不能脱"这两条由
          `bubble_system` 判定，本方法**只转发**（不重复实现规则 —— 否则规则
          会长出第二份真源）。
        * 拿不到球字段 / 操作被规则拒绝 ⇒ 返回 False（**不抛**）。
        """
        fld = self._ensure_bubble_field()
        if fld is None:
            return False
        cid = char_id or 'ralsei'
        try:
            cur = cid in fld
            want = (not cur) if on is None else bool(on)
            world = self._current_world()
            if want:
                return fld.equip(cid, by='kris', world=world) is not None
            return fld.unequip(cid, world=world)
        except Exception as e:
            _log.warning('切换扭蛋球失败（%s）: %s', cid, e)
            return False

    # 移动相关代码 - 更新移动逻辑
    @monitor_performance
    def update_movement(self):
        # 更新位置，改进运动逻辑，结合真实物理系统
        import math
        # 计算实际经过的时间
        current_time = time.time()
        elapsed_time = current_time - self.last_update_time
        raw_elapsed = elapsed_time          # ★ 截断前的真实间隔（计时器用，见下）
        self.last_update_time = current_time
        # dt 截断（瞬移防治）：本函数内部会做窗口枚举（check_window_movement →
        # floor_manager.update_floors）、COM 调用等**可能阻塞主线程**的动作，阻塞耗时会被
        # 计入下一个 tick 的 elapsed_time。而位移普遍写成 `速度 × dt`（重力掉落更是
        # `速度 += g*dt` 后再 `× dt`，对 dt 呈二次放大），一旦 dt 变成 1~2 秒，
        # 宠物就会"啪"地跳出去一大段——这就是用户看到的偶发瞬移。
        # 上限 0.1s（约 10FPS 的容差）：正常 tick 30ms 不受影响，异常长 tick 只按 100ms 结算。
        # ⚠️ 本截断**只作用于位移**（下面所有 `速度 × elapsed_time` 的算式）。
        if not isinstance(elapsed_time, (int, float)) or elapsed_time < 0:
            elapsed_time = 0.0
        elif elapsed_time > 0.1:
            elapsed_time = 0.1

        # ★★ 第51轮新增：**状态机计时器用未截断的真实经过时间**（上限 2s 防呆）。
        #
        # 为什么必须和上面的 `elapsed_time` 分开（真机实测催生）：
        #   0.1s 截断是给**位移**用的（防瞬移，理由见上），但 `idle_timer` /
        #   `moving_duration` 是**状态机节拍**，不是位移量 —— 它们只需要"过了多久"。
        #   一旦主线程被阻塞（真机实测见过 **6.68s** 的一次：窗口枚举 / 首次
        #   `psutil.getloadavg()` 在 Windows 上要初始化计数器，单次就 1.1s），
        #   紧接着的每一 tick 都只结算 0.1s ⇒ **内部时钟最慢被拉长 10 倍**：
        #   `max_idle_duration = 15s` 的现实等待变成约 150s。
        #   用户看到的现象就是：「光有那个移动的动画，没有实际移动」——
        #   他其实在按自己的节拍走，只是那个节拍被 dt 截断偷走了 90% 的时间。
        #   （实测：被阻塞的会话 55s 只走 2 段；干净会话 55s 走 **12** 段、均速 56px/s。）
        # 上限取 2.0s 而不是不设限：真挂起 30s 时不该一口气把 30s 全算成"休息已结束"
        # （那会退化成"一醒来就立刻暴走"）。2s 足以盖住实测到的最坏阻塞。
        try:
            timer_dt = min(max(float(raw_elapsed), 0.0), 2.0)
        except Exception:
            timer_dt = float(elapsed_time)

        # ---- 助跑（RUNUP，第164轮）：看门狗，每帧一次 ----
        # ★ 放在真正的位置推进之前：助跑是**两段移动**的状态机，
        #   任何一腿没走完却没了后续信号都会把它永远挂住（见 `_runup_tick`）。
        self._runup_tick()

        # ---- 灵魂（SOUL，第55轮）：每帧推进 ----
        # ★ 位置必须在**所有早退分支之前**（睡眠 / 施法 / 躲猫猫 / 拖拽保护 /
        #   特殊动画都会 return）：灵魂是独立实体，宠物睡着时它照样该能动。
        # dt 复用上面的 `elapsed_time`（已钳 0.1s，与 `soul_entity.MAX_DT` 同口径，
        # 双重保险 —— 那边的钳制是给"别处调用本模块"用的）。
        self._soul_tick(elapsed_time)

        # ---- 附身（POSSESSION，第82轮 R5）：每帧推进 ----
        # ★ 紧挨灵魂：附身是"方向键消费方的切换"，与灵魂**互斥**（附身时灵魂已收起），
        #   放在一起读起来就是"这两个在争同一组按键"。
        # ★ 同样在所有早退分支之前：被附身的角色不该看宠物睡没睡。
        self._possession_tick(elapsed_time)

        # ---- 带路（ESCORT，第83轮 R6）：每帧推进 ----
        # ★ 紧挨附身：两者都在"重新分配主体位置/操控权"，且**互斥**
        #   （附身时角色归用户操控；带路时角色带灵魂走）。
        # ★ 同样在所有早退分支之前：带路是独立实体的位置，宠物睡没睡不影响。
        # ⚠️ 带路者位置源本轮**未接线** ⇒ 无坐标时它安静返回 False
        #   （见 `ESCORT_WIRING`，不假报"带路中")。
        self._escort_tick(elapsed_time)

        # ---- NPC 站位 / 游荡 / 结伴（第56轮）：每帧推进 ----
        # ★ 与灵魂同一位置（`update_movement` 的**所有早退分支之前**）：NPC 是独立实体，
        #   宠物睡着 / 施法 / 躲猫猫时他们照样该在城堡镇里晃。
        # ★ 为什么挂在 30ms 定时器上而不是动画定时器（100ms）：原作的游荡速度是
        #   **px/帧**（`GMS2FPS = 30`），挂在 10fps 上会让 NPC 走成"一跳一跳"。
        # dt 复用已钳到 0.1s 的 `elapsed_time`（`npc_placement.MAX_DT` 同口径，双保险）。
        self.npc_placement_tick(elapsed_time)

        # ---- 幽灵（第67轮）：每帧推进 ----
        # ★ 与灵魂 / NPC 同一位置（`update_movement` 的**所有早退分支之前**）：
        #   幽灵是独立实体，宠物睡着 / 施法 / 被拖着时它照样该按距离显淡。
        # ★ 同时喂**接触计时**：它读 `self.npc_bodies`（当前场景在场的人，已过世界门控），
        #   判据只有一处，不在这里重算"谁该在场"。
        self._ghost_tick(elapsed_time)

        # ---- NPC「自由生活」（第73轮）：每帧推进 ----
        # ★ 与灵魂 / 站位 / 幽灵同一位置（`update_movement` 的**所有早退分支之前**）：
        #   他们过日子不该看宠物睡没睡。dt 同口径（已钳 0.1s）。
        # ★ 本函数内部**自己**再判一次 `NPC_LIFE_ENABLED` 与"在场 ≥2 人"，
        #   所以这里不重复判（同一份规则不许两处算）。
        self._npc_life_tick(elapsed_time)

        # ---- ★★★ NPC「自主移动」（第79轮 · 层2）：**按自己的节拍**推进 ----
        # ★ 为什么**不**复用上面的 `elapsed_time`：那不是"过了多久"，是"这一帧的位移量"
        #   （已钳 0.1s）。生活决策的节拍是**墙钟**（`NPC_AUTONOMOUS_TICK = 30s`），
        #   与帧率/阻塞无关 —— 用 dt 累加会让"被阻塞时世界反而走得更慢"（第51轮踩过）。
        # ★ 为什么挂在这里而不是动画定时器：与灵魂/站位/幽灵/自由生活同一处
        #   （`update_movement` 的**所有早退分支之前**）—— 他们过日子不该看宠物睡没睡。
        # ★ 关掉开关（默认）时本函数**立刻返回**，零副作用（零回归）。
        self._npc_roam_tick(current_time)

        # ---- ★★★ NPC「差事」（第113轮 · 层5，§109.5「灵魂视角」）：紧随其后 ----
        # ★★ **顺序即优先级**：`npc_roam` 先跑完（本拍可能有人"自发挪窝"），本函数
        #    再把"被派出的人"压回目的地 ⇒ **差事压过自发**。反过来会让"派他出门
        #    办事"在下一次 roam 决策时被摇走（30s 拍上偶发，最难查）。
        # ★ 本函数内部自己判 `NPC_ERRAND_ENABLED` / 看板是否就位；没人被派过 ⇒
        #   看板恒空 ⇒ 一次 put 都不发生（零行为变化）。
        self._npc_errand_tick(current_time)

        # 优化：减少环境和心情更新频率（每5秒更新一次）
        if getattr(self, '_last_env_update', None) is not None:
            if current_time - self._last_env_update > 5.0:
                self.update_environment()
                self.update_mood()
                self._last_env_update = current_time
        else:
            self.update_environment()
            self.update_mood()
            self._last_env_update = current_time

        # ---- ★★★ 场景过渡（第109轮）：每帧推进 α ----
        # ★ 必须排在 `_update_scene_layer()` **之前**：过渡遮罩的 α 要在
        #   本帧绘制（`paintEvent`）之前更新好，下一拍的画面才是新 α。
        # ★ 为什么挂在这个 30ms 定时器：原作过渡就是 30fps 的逐帧 α 累加
        #   （`image_alpha += fadespeed`），同拍最忠实。
        # ★ 不在过渡中时本调用**立即返回**（`_scene_trans_state is None`）⇒
        #   零行为变化，既有判据不受影响。
        self._advance_scene_transition(current_time * 1000.0)
        # ★★★ 第225轮：电梯乘坐（74800ms 四拍）—— 与场景过渡同拍推进；
        #   不在乘坐中时本调用**立即返回**（零行为变化）。
        self._advance_elevator_ride(current_time * 1000.0)
        # ★★★ 第118轮（第219轮移植）：**每帧驱动可交互物的 `update()`**（释放全局交互锁）。
        self._tick_item_props()

        # ---- 场景渲染层（第44轮 P1）：相机跟随 + 绘制指令消费 ----
        # 挂在这里而不是 update_animation(100ms)：原作相机是 **30fps 硬跟随**
        # （`GMS2FPS = 30`，见 scene_camera 的零缓动说明），本定时器正好 30ms。
        # 挂在动画定时器上会让相机以 10fps 跟随 —— 画面"一跳一跳"，与原作不符。
        # ⚠️ 由 `SCENE_LAYER_ENABLED`（默认 False）总控；关闭时本调用**立即返回**，
        #    P0「不切场景时零行为变化」的判据不受任何影响。
        self._update_scene_layer()

        # ---- NPC 本体渲染（第191轮）：让在场的人**真的看得见** ----
        # ★ 必须排在 `_update_scene_layer()` **之后**：房间里的本体位置要读这一帧
        #   刚算好的相机与画布偏移（`to_view` + `_scene_output_offset`），
        #   排在前面就会拿上一帧的相机，人比背景慢一拍（走起来看着"打滑"）。
        # ★ 与场景层同一个 30ms 节拍：原作相机是 30fps 硬跟随，本体也该同频。
        # ⚠️ 由 `NPC_BODY_RENDER`（默认 True）总控；关掉时立刻把窗口全隐藏。
        self._npc_body_tick()
        
        # 低频检查附近的桌面元素（每5秒一次；修复：此前 check_nearby_desktop_elements
        # 从未被调用，Ralsei 对桌面文件夹/文件的"靠近反应"从未触发）
        # 修复：时间戳更新放在 try 外——原来在 try 内，若 check_* 抛错则时间戳不更新，
        # 每 30ms 全量重试（性能热循环）。
        # 性能：get_nearby_elements 内部会全量枚举窗口（现已有缓存），5s 节拍足够，
        # 避免主线程频繁被窗口枚举拖慢。
        # 第三十四轮续修复（F34-1）：时间戳必须**只在真正执行检查后**才推进。
        # 原写法把 `self._last_desktop_elem_check = current_time` 放在 try 之外无条件执行，
        # 于是时间戳每 tick（30ms）都被刷新 ⇒ `current_time - _last_... > 5.0` 除首次外
        # 永远为假 ⇒ check_nearby_desktop_elements 一生只跑一次（"靠近桌面元素做出反应"
        # 实际从不发生，连带 _note_desktop_observation 从不入 AI 事件队列）。
        # 现改为与 `_last_env_update` / `last_floor_check_time` 同一口径：赋值落在 if 块内。
        # 抛错时不推进时间戳（保留原"防热循环"诉求的替代实现：下一次 tick 重试一次即可，
        # 因为节拍判据本身要求距上次成功检查满 5 秒）。
        try:
            if not hasattr(self, '_last_desktop_elem_check') or current_time - self._last_desktop_elem_check > 5.0:
                self.check_nearby_desktop_elements()
                self._last_desktop_elem_check = current_time
        except Exception as e:
            _log.warning(f"check_nearby_desktop_elements 异常: {e}")
        
        # ★★ 第52轮：就寝判定。**必须排在"睡眠状态处理"之前** ——
        #   白天的 5 分钟小憩（`max_sleep_idle_duration`）几乎必然覆盖 23:00；
        #   就寝要做的是把那场小憩**升级**成"就寝睡"（并回房间），不是被它挡掉。
        #   节流在 `_bedtime_tick` 内部（BEDTIME_CHECK_INTERVAL=5s），这里每 tick 调是安全的。
        self._bedtime_tick(current_time)

        # 睡眠状态处理
        if self.is_sleeping:
            self.current_activity = "sleeping"
            # 修复：人被叫醒时不会立刻清醒，应该迷迷糊糊的。
            # 第一次互动：翻身哼哼（groggy），不立刻醒；
            # 5秒内第二次互动：才完全醒来。超过5秒没再互动就继续睡。
            if current_time - self.last_interaction_time < 1.0:
                if not hasattr(self, '_sleep_stir_time'):
                    # 第一次被吵醒：哼哼唧唧翻个身，但还没醒
                    self._sleep_stir_time = current_time
                    self._sleep_stir_count = 1
                    try:
                        self.play_animation_once("look_up")
                    except Exception:
                        pass
                    # ★★ 第52轮：`唔...别吵...` 三句内置台词**已迁到事件通道**
                    #   （用户口径「把他内置的对话去掉」「聊天系统全权由7B接管」）。
                    try:
                        self.speak_event("sleep_stir", None, "sleepy")
                    except Exception as e:
                        _log.debug("main 防御性异常（已忽略）: %s", e)
                elif (current_time - self._sleep_stir_time < 5.0
                      and getattr(self, '_sleep_stir_count', 0) == 1
                      and self.last_interaction_time > self._sleep_stir_time):
                    # ★★★ 第99轮真机录像抓到的**真缺陷**（第52轮的"两拍"设计**从未生效**）：
                    #   本条 elif 原来**只**判"5 秒内"与"已经迷糊过一次"，
                    #   **没有判"又发生了一次互动"**；而它整个嵌在
                    #   `if current_time - self.last_interaction_time < 1.0:` 里
                    #   ⇒ **同一次**互动之后的整整 1 秒里，每个 tick 都满足外层条件
                    #   ⇒ 第一拍（tick#1 置 `_sleep_stir_count = 1`）之后，
                    #   **下一个 tick（≈50~100ms 后）立刻满足本 elif** ⇒ "两拍"塌成
                    #   "一拍"：碰一下就直接惊醒，"第一次只翻身哼哼"这条设计没生效过。
                    #   取证：真机录像 f35(t=11.02s, 仍 `sleep`) → f36(t=11.27s,
                    #   已 `sleeping=False` 且 `spr=True`)，中间只隔 0.25s；
                    #   决定性仿真 `probe99i.py`：tick#1 第一拍 / tick#2 第二拍。
                    #   ⇒ 补上"**必须是一次新的互动**"：第一拍时 `last_interaction_time`
                    #     必然 <= `_sleep_stir_time`（人是**先被点、后到 tick**），
                    #     所以没有新互动时本支不成立 ⇒ 宠物继续睡（与下方
                    #     "超过 5 秒没再互动就翻身继续睡"那条配对）。
                    self._sleep_stir_count = 2
                    # ★★★ 第99轮：**惊醒**（用户口径「先从睡觉后惊醒做」）。
                    #   原实现只 `wake_up()` —— 它播 `pose`（平静起身）并派 `wake_up`
                    #   事件，观感是"被温柔叫醒"，没有"惊"。
                    #   现在追加 `trigger_surprise()`：睁眼 + 惊吓脸（`surprised_down`，
                    #   素材 `spr_ralsei_down_surprised2.png`）+ 向上跳一下
                    #   （`jump_height=20`，由 `update_animation` 的 `is_surprised`
                    #   分支落地，带还原点）；台词仍走 `wake_up` 事件（AI 接管，不写死）。
                    #   ★ 顺序不能倒：`wake_up()` 先把 `is_sleeping` 置 False，
                    #     `update_animation` 的 `is_surprised` 分支才有机会被执行
                    #     （`is_sleeping` 分支在它**之前**就 `return` 了）。
                    self.wake_up()
                    self.trigger_surprise()
            elif hasattr(self, '_sleep_stir_time') and current_time - self._sleep_stir_time > 5.0:
                # 超过5秒没再被吵，翻个身继续睡
                if hasattr(self, '_sleep_stir_time'):
                    delattr(self, '_sleep_stir_time')
                if hasattr(self, '_sleep_stir_count'):
                    delattr(self, '_sleep_stir_count')
            return
        
        # 检查是否需要进入睡眠模式
        if current_time - self.last_interaction_time > self.max_sleep_idle_duration:
            self.enter_sleep_mode()
            return
        
        # 自主代理状态机推进（在正常移动状态下工作，特殊状态会自动暂停）
        try:
            if getattr(self, 'autonomous_agent', None) is not None:
                self.autonomous_agent.tick(current_time)
        except Exception as e:
            _log.warning(f"自主代理tick异常: {e}")
        
        # 更新楼层信息 + 窗口移动跟随 / 关窗掉落（定期 1 秒；不依赖 is_moving）
        # 修复：原来 check_window_movement（含窗口移动→楼板跟随、窗口消失→坠落）只在
        # is_moving 分支内被调，Ralsei 静止时脚下窗口被移走/关闭会"悬空"数十秒才处理，
        # 违反建楼要求。这里统一节拍执行。
        if current_time - self.last_floor_check_time > self.floor_check_interval:
            try:
                self.check_window_movement()
                # 渲染层序（"一层压一层"）：宠物插在"所站楼板之上、其余窗口之下"。
                # 与楼层检查同节拍刷新；放在这里而不是 check_window_movement 里面，
                # 是因为 z 序属渲染关注点，且回归套件会直接调 check_window_movement
                # （把副作用塞进去会让那些 stub 突然多出一个不存在的依赖）。
                if not self.is_jumping and not self.is_falling \
                        and not getattr(self, 'is_gravity_falling', False):
                    self._apply_pet_z_order()
            except Exception as e:
                _log.warning(f"check_window_movement 异常: {e}")
            self.last_floor_check_time = current_time
        
        # ===== 关键过程总开关：施法 / 躲猫猫 中 强制关闭鼠标跟随 / 拖拽跟随 / 拖拽玩耍 =====
        # 这些分支会直接 self.move(...) 然后 return，绕过 is_moving 正常移动和到达回调
        _in_critical = (getattr(self, '_spell_stage', None) is not None) or \
                       (getattr(self, 'game_state', {}).get('is_playing'))
        if _in_critical:
            if getattr(self, 'is_following_mouse', False):
                self.is_following_mouse = False
            if getattr(self, 'is_following_dragged_file', False):
                self.is_following_dragged_file = False
                self.dragged_file = None
            if getattr(self, 'is_dragging', False):
                self.is_dragging = False
            # （第六轮已移除"拖拽桌面元素玩耍"的内部状态清理：该行为已改为
            #   "走过去看看某个图标"，不再维护 dragging_element / dragging_type）

        # 特殊状态处理（跳跃、重力掉落、摔倒、恢复期）
        if self.is_jumping:
            self.current_activity = "jumping"
            self.handle_jump(elapsed_time, current_time)
            return
        elif self.is_gravity_falling:
            self.handle_gravity_fall(elapsed_time, current_time)
            return
        elif self.is_falling:
            self.handle_fall(elapsed_time, current_time)
            return
        elif hasattr(self, 'is_recovering') and self.is_recovering:
            # 恢复期状态，保持静止，继续处理摔倒恢复逻辑
            self.handle_fall(elapsed_time, current_time)
            return
        # ===== 空中接住的缓冲减速（必须在拖拽保护之前推进）=====
        # 用户要求"要有一个针对他当时线速度的减速效果，而不是撞上一堵墙毫无缓冲"。
        if getattr(self, '_catch_brake', None) is not None:
            try:
                self._tick_catch_brake(elapsed_time)
            except Exception as e:
                _log.warning(f"缓冲减速推进异常: {e}")
                self._catch_brake = None

        # ===== 特殊动画播放期：不移动 =====
        # 用户要求（第八轮）："……不要出现边播放边移动这种情况（注意，只针对特殊动画）"。
        # 放在"拖拽保护/鼠标拖动/跟随"之前：这些分支都会直接 self.move(...) 然后 return，
        # 不拦住就会出现"一边摆手一边平移"。只暂停本 tick 的移动，**不清掉跟随意图**，
        # 动画播完后照常继续跟。（物理/施法/躲猫猫在上面已提前 return，不受影响。）
        if self._special_anim_locked():
            self.current_speed_x = 0
            self.current_speed_y = 0
            self.current_activity = "performing"
            return

        # ===== 拖拽保护：用户正按住/拖拽 Ralsei 时，完全停止自主移动驱动 =====
        # 修复：此前拖拽中 update_movement 仍向旧 target_pos 平移（抓不住/自己跑）。
        if getattr(self, '_is_being_dragged', False):
            self.current_speed_x = 0
            self.current_speed_y = 0
            return

        # 鼠标拖动处理
        if self.is_dragging_mouse:
            self.update_mouse_drag()
            return
        
        # 鼠标跟随处理
        if self.is_following_mouse:
            # 修复：追鼠标超过 20 秒自动停止（防止菜单/指令触发后永久追逐）
            _fs = getattr(self, '_follow_mouse_start', None)
            if _fs is not None and current_time - _fs > 20.0:
                self.stop_following_mouse(announce=True)
                # 停后这一帧不再继续追
            else:
                self._handle_mouse_follow(elapsed_time)
            return
        
        # 拖拽文件跟随处理
        if self.is_following_dragged_file and self.dragged_file:
            self.current_activity = "running"
            
            # 获取鼠标当前位置，假设拖拽文件时鼠标位置就是文件位置
            mouse_pos = QCursor.pos()
            current_pos = self.pos()
            
            # 计算到鼠标位置的距离
            dx = mouse_pos.x() - current_pos.x() - self.width() // 2
            dy = mouse_pos.y() - current_pos.y() - self.height() // 2
            
            distance_sq = dx * dx + dy * dy
            distance = math.sqrt(distance_sq) if distance_sq > 0 else 0
            
            if distance > 0:
                # 计算方向向量
                direction_x = dx / distance
                direction_y = dy / distance
                
                # 跟随拖拽文件时跑得更快
                follow_speed = self.speed * 1.5

                # 计算移动距离：speed 语义是"像素/帧"，直接用 follow_speed，不乘 elapsed_time
                # 否则在 60FPS 下会变成 follow_speed*16（约快16倍、且帧率相关），导致瞬移
                move_distance = min(distance, follow_speed)
                
                # 计算新位置
                new_x = int(current_pos.x() + direction_x * move_distance)
                new_y = int(current_pos.y() + direction_y * move_distance)
                
                # 确保在屏幕范围内
                # 瞬移防治：改走多显示器虚拟桌面夹紧（原写法把原点钉在 (0,0)、只认主屏）
                new_x, new_y = self._clamp_pos_to_desktop(new_x, new_y)
                
                # 移动Ralsei
                self.move(new_x, new_y)
                
                # 更新动画方向
                speed_magnitude = follow_speed
                angle = math.atan2(dy, dx) * 180 / math.pi
                
                # 根据角度范围确定方向
                if -45 <= angle < 45:
                    new_dir = "right"
                elif 45 <= angle < 135:
                    new_dir = "down"
                elif -135 <= angle < -45:
                    new_dir = "up"
                else:
                    new_dir = "left"
                
                if self.current_direction != new_dir and getattr(self, '_spell_stage', None) != 'casting':
                    self.current_direction = new_dir
                    self.change_animation(f"run_{new_dir}")
            
            # 检查是否离鼠标太远，如果太远就停止跟随
            if distance > 200:
                self.is_following_dragged_file = False
                self.dragged_file = None
                self.dialogue_ui.show_dialogue("跑得太快了，我跟不上了...")
            
            return
        
        # 主动"去看看某个桌面图标"（第六轮改：不再假装搬动用户的文件）
        # 原条件 `random()<0.005` 在 30ms 定时器每帧判定（≈每 6 秒一次），且不检查
        # 是否空闲/是否正被用户拖拽——走路中被它打断、用户拖动时鼠标被 SetCursorPos 抢走。
        # 现在：仅空闲时 + 距上次 >90 秒 + 无 spell/游戏/被拖拽。
        if (not self.is_moving
                and getattr(self, '_spell_stage', None) is None
                and not getattr(self, 'game_state', {}).get('is_playing')
                and not getattr(self, '_is_being_dragged', False)
                and time.time() - getattr(self, '_last_dragging_play_time', 0.0) > 90.0
                and random.random() < 0.002):
            self._last_dragging_play_time = time.time()
            self.start_dragging_play()
        
        # 移动状态处理
        if self.is_moving:
            self.current_activity = "walking"
            self.moving_duration += timer_dt   # ★ 计时器口径，见 update_movement 顶部说明
            
            current_pos = self.pos()
            dx = self.target_pos.x() - current_pos.x()
            dy = self.target_pos.y() - current_pos.y()
            
            # 优化：使用更高效的距离计算（避免math.hypot的开销）
            # 对于比较操作，使用平方距离避免开方运算
            distance_sq = dx * dx + dy * dy
            distance = math.sqrt(distance_sq) if distance_sq > 0 else 0
            
            # 优化：降低窗口检查频率
            if current_time - self.last_window_check_time > self.window_check_interval:
                # 注意：check_window_movement 已提升到 update_movement 顶部的 1 秒
                # 节拍执行（不依赖 is_moving），这里只做移动中的跳跃检测。
                self.check_nearby_windows(current_pos)
                self.last_window_check_time = current_time
            
            if distance > 0:
                # 计算方向向量
                direction_x = dx / distance
                direction_y = dy / distance
                
                # ★★★ 第234轮（用户 2026-12-28 `跳跃要求`）：**走到高层窗口边缘
                #   （预留出跳跃距离）再跳** —— 再往前 90px 已是别的楼层 ⇒ 这里起跳。
                #   必须排在位移之前：起跳这一拍不再走位移（交给 `handle_jump`）。
                #   用 getattr 兜底：老回归桩绑的 `update_movement` 里没有这个新方法。
                _approach = getattr(self, '_climb_approach_tick', None)
                if _approach is not None and _approach(direction_x, direction_y, distance):
                    return
                
                # 优化：简化速度调整逻辑
                # 根据距离动态调整速度，使用更高效的分段函数
                if distance_sq > 10000:  # 100^2
                    target_move_speed = self.speed * 1.0
                elif distance_sq < 2500:  # 50^2 —— 近距离减速（"轻轻走到"）
                    # ★★ 第92轮修复（"走不动"的第三层）：**减速必须设下限**。
                    #   原式 `speed * (distance/50)` 在 distance < 25px 时把目标速度压到
                    #   0.5px/帧**以下** ⇒ `int(round())` 每帧取整为 0 ⇒ 位移恒 0；
                    #   而"到达"阈值只有 max(speed*3, 30)=30px ⇒ **永远差最后几步**：
                    #   真机实测有一段 **165s 只挪了 179px**，全程 `is_moving=True` 播走路动画
                    #   （91轮屏幕监控看到的"2.8 秒换一次 walk 动画、位置只动 4px"就是这个
                    #   停滞态）。下限 1px/帧（≈33px/s）保证最后 50px 一定走完并触发到达。
                    #   注：`move_distance` 之后仍被 `self.speed` 夹住，所以下限**不会**
                    #   让"本来就慢"的疲惫态反而变快（speed<1 时下限不生效，靠小数结转发力）。
                    target_move_speed = max(self.speed * (distance / 50.0), 1.0)
                else:
                    target_move_speed = self.speed * 0.8
                
                # 情绪影响（优化：缓存情绪因子）
                if not hasattr(self, '_cached_mood_factor') or current_time - getattr(self, '_last_mood_check', 0) > 2.0:
                    # 获取当前主导情绪
                    dominant_emotion, emotion_intensity = self.emotion_system.get_current_emotion()
                    
                    # 根据情绪系统中的主导情绪调整移动速度
                    if dominant_emotion == 'excited':
                        self._cached_mood_factor = 1.3
                    elif dominant_emotion == 'tired':
                        self._cached_mood_factor = 0.4
                    elif dominant_emotion == 'sad':
                        self._cached_mood_factor = 0.6
                    elif dominant_emotion == 'happy':
                        self._cached_mood_factor = 1.2
                    elif dominant_emotion == 'shy':
                        # 害羞时移动更慢，符合Ralsei的性格
                        self._cached_mood_factor = 0.5
                    elif dominant_emotion == 'curious':
                        # 好奇时移动稍快，探索欲更强
                        self._cached_mood_factor = 1.1
                    elif dominant_emotion == 'peaceful':
                        # 平静时移动较慢，更悠闲
                        self._cached_mood_factor = 0.7
                    elif dominant_emotion == 'energetic':
                        # 精力充沛时移动更快
                        self._cached_mood_factor = 1.4
                    elif dominant_emotion == 'anxious':
                        # 焦虑时移动更快，但更不稳定
                        self._cached_mood_factor = 1.2
                    else:
                        self._cached_mood_factor = 1.0
                    self._last_mood_check = current_time
                
                # ★★ 第92轮修复（"走不动"的第三层，补第二道下限）：
                #   情绪因子最小 0.4（tired）—— 它是在**上面那道下限之后**再乘的，
                #   于是 `max(比例, 1.0) * 0.4 = 0.4px/帧` 又会掉到 0.5 以下，
                #   配上 `int(round())` 依旧每帧位移 0（真机实测就是这一步把宠物钉住）。
                #   口径统一为："**只要在走，每帧至少 1px（≈33px/s）**"，与"温柔/疲惫"
                #   不冲突 —— 疲惫只体现在"取位靠 min_speed"（见 `_speed_pos`），
                #   不是慢到肉眼看不见。配合 A 段的"小数结转"，位移单调、必定到达。
                target_final_speed = max(target_move_speed * self._cached_mood_factor, 1.0)
                
                # 移除速度波动，避免抽搐
                if not hasattr(self, '_speed_variation'):
                    self._speed_variation = 1.0
                target_final_speed *= self._speed_variation

                # ★★★ 第164轮：助跑**冲刺**腿 —— 把目标速度顶到冲刺速度。
                #   位置很讲究（放在情绪/波动之后、平滑与夹紧之前）：
                #   ① 放在**最后**用 `max` 顶上去 ⇒ 助跑承诺的速度一定兑现。
                #      若让疲惫因子（0.4）先把它压下来，闸门就会按实测速度判
                #      "还差一点" ⇒ 用户看到的是"有时跳得过去、有时跳不过去"，
                #      那是**看起来像 bug 的随机性**，比干脆拒绝更糟。
                #   ② 必须**盖过距离减速**：`distance < 50` 那档会把目标速度压到
                #      `speed*(distance/50)`，而到达阈值为 30px ⇒ 起跳前的最后几步
                #      正好落进这一档 ⇒ 实测速度掉到 1px/帧 ⇒ 闸门必拒
                #      （这是"助跑永远不成功"的头号陷阱，探针 `R5` 专门守它）。
                _dash_px_frame = 0.0
                if getattr(self, '_runup_dashing', False):
                    _dash_px_frame = max(
                        float(self.speed),
                        float(RUNUP_SPEED_MAX) * float(timer_dt or 0.033))
                    target_final_speed = max(target_final_speed, _dash_px_frame)

                # 平滑过渡到目标速度
                current_speed = math.hypot(self.current_speed_x, self.current_speed_y)
                new_speed = current_speed + (target_final_speed - current_speed) * 0.5
                
                # 优化：简化移动距离计算
                # speed 的语义是"像素/帧"，base_move_distance 直接用 new_speed（不乘 elapsed_time）
                # 60FPS 下 speed=6 → 每秒 360 像素的自然走路速度；乘 elapsed_time 会导致 0.1 像素 → 四舍五入为 0（太空滑步）
                # 第164轮：冲刺腿同样要抬这个夹子，否则上面顶上去的速度会被夹回 `speed`
                max_move_distance = max(self.speed * 1.0, _dash_px_frame)

                base_move_distance = new_speed
                move_distance = min(distance, base_move_distance, max_move_distance)
                
                # 计算新位置，使用浮点数计算以提高精度
                # ★★ 第92轮修复（"走不动/站桩"的**直接元凶**）：位移必须**结转小数余量**。
                #   原实现 `int(round(pos + 位移))` 把每帧不足 0.5px 的位移整个丢掉，
                #   且丢掉的量**不结转**（下一帧仍从 `current_pos` 重算同一个值）
                #   ⇒ 当速度落到 0.5px/帧以下时**每帧位移恒为 0**，而 `is_moving` 仍为 True、
                #   walk_* 照播 —— 这就是"他在这里站桩呢？？？"。
                #   修法 = 标准 subpixel 累积：把取整丢掉的分数部分留给下一帧，于是
                #   `speed` 的 px/帧 语义真实生效（0.9px/帧 就是 0.9px/帧，不再被抹成 0）。
                _raw_x = current_pos.x() + direction_x * move_distance + self._subpixel_x
                _raw_y = current_pos.y() + direction_y * move_distance + self._subpixel_y
                new_x = int(round(_raw_x))
                new_y = int(round(_raw_y))
                # 结转（`round` 的误差恒在 ±0.5 内；一旦越界说明窗口被屏幕夹紧/坐标异常，
                # 直接清零，免得余量越攒越大反向把宠物拽回去）
                _carry_x = _raw_x - new_x
                _carry_y = _raw_y - new_y
                self._subpixel_x = _carry_x if -1.0 < _carry_x < 1.0 else 0.0
                self._subpixel_y = _carry_y if -1.0 < _carry_y < 1.0 else 0.0
                
                # 优化：缓存屏幕几何信息
                # 修复（参考小鲸鱼 widget 的"始终夹在可视区"）：用多屏虚拟矩形而非主屏，
                # 否则副屏（右侧/左侧负坐标）目标永远走不到、且会被每帧 clamp 拉回主屏抖动。
                if not hasattr(self, '_cached_screen_geom') or current_time - getattr(self, '_last_screen_check', 0) > 3.0:
                    self._cached_screen_geom = self._virtual_screen_rect()
                    self._last_screen_check = current_time
                
                screen_geom = self._cached_screen_geom
                new_x = max(screen_geom.left(), min(new_x, screen_geom.right() - self.width()))
                new_y = max(screen_geom.top(), min(new_y, screen_geom.bottom() - self.height()))
                
                # 计算实际移动向量
                actual_dx = new_x - current_pos.x()
                actual_dy = new_y - current_pos.y()
                actual_distance = math.hypot(actual_dx, actual_dy) if actual_dx != 0 or actual_dy != 0 else 1.0
                # ★★★ 第98轮新增（"原地踏步"兜底 · 第一步）：**本帧到底动了没有**。
                #   ⚠️ 上面那个 `actual_distance` 带 `else 1.0` 的除零兜底
                #   （位移为 0 时它等于 1.0）⇒ **不能用它判"没动"**，这里按真实位移判。
                #   计数**绑在目标点**上：`target_pos` 一变就自动从 1 重新数，
                #   于是不需要在五处 `target_pos = ...` 里各加一行清零。
                if math.hypot(actual_dx, actual_dy) < 0.5:
                    _tpk = (self.target_pos.x(), self.target_pos.y())
                    if getattr(self, '_no_progress_target', None) != _tpk:
                        self._no_progress_target = _tpk
                        self._no_progress_frames = 1
                    else:
                        self._no_progress_frames = getattr(
                            self, '_no_progress_frames', 0) + 1
                else:
                    self._no_progress_frames = 0
                
                # 更新速度向量，使其与实际移动方向一致
                if actual_distance > 0:
                    self.current_speed_x = (actual_dx / actual_distance) * new_speed
                    self.current_speed_y = (actual_dy / actual_distance) * new_speed
                
                # 移动Ralsei
                self.move(new_x, new_y)

                # ★★★ 第164轮：记下**本帧实测平面速度**（px/s），供起跳闸门判断
                #   "这一跳到底有没有助跑动量"。为什么必须在**这里**记：
                #   下面的到达分支会把 `current_speed_x/y` 清零，等起跳时再读永远是 0
                #   （那样闸门就永远不会为助跑放行 —— 静默的假阴性）。
                #   换算用**名义帧长**（不是当帧 dt），理由见 `_nominal_move_dt`。
                self._last_move_speed_px_s = (
                    float(new_speed) / self._nominal_move_dt())
                # 冲刺腿：记下这一趟**跑出过的最高速度**（闸门取它，别取最后一帧）
                if getattr(self, '_runup_dashing', False):
                    self._runup_best_px_s = max(
                        float(getattr(self, '_runup_best_px_s', 0.0) or 0.0),
                        self._last_move_speed_px_s)

                # ★★★ 第235轮：走路脚步 SE（`footstep.wav` = 原作 `snd_step1_L.wav`）。
                #   按节拍，只在真的在走（`walk_*` / `run_*`）时出声；老桩没有这个方法 ⇒ getattr 兜底。
                _footstep = getattr(self, '_footstep_tick', None)
                if _footstep is not None:
                    _footstep()

                # 优化：使用速度向量来确定动画方向，确保方向一致
                # 基于当前速度向量决定动画方向，确保动画方向与实际移动方向一致
                speed_magnitude = math.hypot(self.current_speed_x, self.current_speed_y)
                
                # 如果有移动速度，根据速度方向决定动画方向
                if speed_magnitude > 1.0:  # 增加速度阈值，避免微小速度变化导致方向频繁切换
                    # 使用速度向量的角度来确定方向，确保方向精确
                    import math
                    angle = math.atan2(self.current_speed_y, self.current_speed_x) * 180 / math.pi
                    
                    # 根据角度范围确定方向，增加角度范围以减少方向频繁变化
                    # ★★★ 第95轮修复：角度分档原来有**缝隙**，`[30,60)` 落进 `else`
                    #   ⇒ 判成 "left"。而屏幕坐标（+y 向下）里 `[30,60)` 正是"右下"
                    #   ⇒ **朝右下走却播朝左的精灵**。
                    #   真机 recon 实锤（`_recon/move_log.txt`）：目标 (1877,1196)、
                    #   起点 x=594 一路 +x 走出 907px、`atan2(1113,1283)=40.9°` ⇒
                    #   dir='left'，**连续 10.48s / 297 个采样**方向反着；另有 6 例单帧
                    #   边界采样。
                    #   改回与本文件其余四处**同款**的对称分档（-45/45/135，与
                    #   `abs(dx) > abs(dy)` 判定**完全等价**）：L7057 拖文件跟随 /
                    #   L7383 / L9373 面向桌面图标 / L10832 拖拽 —— 本次是"消除同文件内
                    #   的口径不一致"，不是新规则。
                    if -45 <= angle < 45:
                        new_dir = "right"
                    elif 45 <= angle < 135:
                        new_dir = "down"
                    elif -135 <= angle < -45:
                        new_dir = "up"
                    else:  # 135 <= angle < 180 或 -180 <= angle < -135
                        new_dir = "left"
                    
                    # 只有当方向确实改变时才切换动画，增加方向变化的稳定性
                    # 修复：spell 阶段（walking/casting）不在此切换动画——方向动画统一由
                    # _tick_spell_flow 按"位移方向"控制。否则 update_movement(30ms) 用"速度角度"
                    # 强制切换、_tick_spell_flow(167ms) 用"位移方向"强制切换，两个方向算法不同
                    # （30°/60° 角度阈值 vs 纵横距离比较），斜向移动时交替强制切换 walk 方向 → 抽搐。
                    if self.current_direction != new_dir and getattr(self, '_spell_stage', None) is None:
                        # 添加方向变化的平滑过渡，避免突然转向
                        self.current_direction = new_dir
                        # 根据速度大小决定是走还是跑
                        anim_type = "run" if speed_magnitude > self.speed * 1.5 else "walk"
                        # 强制切换动画，确保方向变化正确反映
                        self.change_animation(f"{anim_type}_{new_dir}", force=True)
            
            # ★★★ 第98轮新增：**目标不可达兜底**（用户口径「他还有原地踏步的问题」）
            #   为什么需要：本函数的屏幕夹紧用的是"**当前窗口尺寸**"，而"选目标"
            #   用的是一套**别**的边界（`_pick_wander_target` 的 `sprite_size`，
            #   原本硬编码 100）⇒ 目标可以落在"够不着"的区间里。一旦越界量大于
            #   到达阈值（30px），`distance_sq` 永远 > 阈值 ⇒ **永远不满足"到达"**
            #   ⇒ `is_moving` 一直 True、`walk_*` 一直播、位置一动不动。
            #   真机实证（`_evidence/run_inj_bow` f45-66）：目标 (2635,1430) 越界
            #   113px ⇒ 22 个采样帧全是 `walk_right` / `moving=True` / 位移 2px，
            #   抽帧 `shot98_bow_45_66.png` 画面上就是"腿在迈、位置不动"。
            #   为什么不会误伤：特殊动画锁 / 拖拽 / 追鼠标 / 物理三态都在**更上面
            #   就 return** 了（进不到下面的计数分支）；而正常走路速度 ≥ 1px/帧，
            #   连 60 帧（≈1.8s）位移都 <0.5px 只可能是被夹住了。
            if getattr(self, '_no_progress_frames', 0) >= 60:
                self._no_progress_frames = 0
                self._no_progress_target = None
                _log.debug("[移动] 目标不可达（连续 60 帧位移<0.5px）"
                           "⇒ 放弃该目标 target=(%d,%d) pos=(%d,%d)",
                           self.target_pos.x(), self.target_pos.y(),
                           current_pos.x(), current_pos.y())
                self.is_moving = False
                self.idle_timer = 0
                self.max_idle_duration = random.uniform(2.0, 5.0)
                self.last_movement_end_time = time.time()
                self.current_speed_x = 0
                self.current_speed_y = 0
                self._subpixel_x = 0.0
                self._subpixel_y = 0.0
                if getattr(self, '_spell_stage', None) != 'walking':
                    self.change_animation('idle', force=True)
            # 优化：使用平方距离进行比较，避免开方运算
            # 到达阈值放大：speed*3 或至少30px（游戏/施法的移动容忍更大）
            _threshold_sq = max((self.speed * 3.0) ** 2, 30.0 ** 2)
            if distance_sq <= _threshold_sq:
                # ★★★ 第164轮：**助跑接手检查必须排在"到达收尾"之前**。
                #   助跑是"退到起跑点 → 冲到起跳点 → 重跳"两腿，
                #   每一腿走完都**不是**真的到达（不能歇、不能切 idle、不能通知代理）；
                #   若放到 `_notify_arrived_if_needed()` 之后，自主代理会先收到
                #   "到了"，接着才起跳 —— 它会把这两段当成一次普通的闲逛结束。
                if self._runup_on_arrive():
                    return
                # 到达目标位置，直接停止移动，避免速度波动
                self.is_moving = False
                self.idle_timer = 0
                self.max_idle_duration = random.uniform(2.0, 5.0)  # 休息2-5秒
                # 记录上次移动结束时间
                self.last_movement_end_time = time.time()
                # 重置速度
                self.current_speed_x = 0
                self.current_speed_y = 0
                # ★ 第92轮：到达即清位移余量（下一段从干净状态起步）
                self._subpixel_x = 0.0
                self._subpixel_y = 0.0
                # ===== 只有【非躲猫猫/施法关键移动】时才切 idle =====
                _critical_move = False
                if getattr(self, '_spell_stage', None) in ('walking',):
                    _critical_move = True
                _hs = getattr(self, '_hide_stage', None)
                if _hs in ('moving_to_center', 'moving_to_folder'):
                    _critical_move = True
                if not _critical_move:
                    # 切换回空闲动画
                    # 修复：必须 force=True——walk/run 优先级(2)高于 idle(1)，
                    # 不带 force 会被 change_animation 的优先级拦截拒绝，
                    # 导致宠物停在走路姿势但实际不动（"走着走着突然定住"）。
                    if self.current_animation.startswith("walk_") or self.current_animation.startswith("run_"):
                        self.change_animation("idle", force=True)
                # —— 到达回调：通知躲猫猫 / 自主代理 ——
                self._notify_arrived_if_needed()
        else:
            # 空闲状态，随机化移动模式
            self.idle_timer += timer_dt        # ★ 计时器口径，见 update_movement 顶部说明
            # ★★ 第52轮：待机（窝着）状态**优先于**随机漫游 ——
            #    进入待机后必须关掉 `randomize_movement_pattern`，否则刚走到
            #    任务栏上沿就又被随机漫游赶走（"待不住"）。
            #    注意：待机期间不再靠 `idle_timer` 记门限（它会被随机漫游清零，
            #    见 IDLE_LOUNGE_AFTER_SECONDS 的说明），门限走"距上次用户互动"。
            _lounging = self._idle_lounge_tick(current_time)
            if _lounging:
                if not self.is_moving:
                    self.idle_timer = 0
            elif self.idle_timer >= self.max_idle_duration:
                # ===== Spell / 躲猫猫 / 拖拽等关键过程：禁止随机启动移动 =====
                if getattr(self, '_spell_stage', None) is not None:
                    self.idle_timer = 0
                    self.max_idle_duration = random.uniform(1.0, 2.0)
                elif getattr(self, '_is_being_dragged', False) or getattr(self, 'is_jumping', False) or getattr(self, 'is_falling', False):
                    self.idle_timer = 0
                    self.max_idle_duration = random.uniform(1.0, 2.0)
                elif getattr(self, 'game_state', {}).get('is_playing'):
                    self.idle_timer = 0
                    self.max_idle_duration = random.uniform(1.0, 2.0)
                else:
                    # 修复：休息到期后让 randomize_movement_pattern 按情绪决定走或再休息。
                    # randomize 内部"走"分支会调用 generate_new_move_target() 生成新目标
                    # （不再朝旧目标原地踏步）；"休息"分支会设置新的 max_idle_duration。
                    # 不再在外层强制 is_moving=True（否则会覆盖休息决策、走向旧目标）。
                    self.randomize_movement_pattern()
                    self.idle_timer = 0
                
    def _handle_mouse_follow(self, elapsed_time):
        # 优化：提取鼠标跟随逻辑到单独方法
        import math
        
        mouse_pos = QCursor.pos()
        ralsei_center = self.pos() + QPoint(self.width() // 2, self.height() // 2)
        
        dx = mouse_pos.x() - ralsei_center.x()
        dy = mouse_pos.y() - ralsei_center.y()
        distance_sq = dx * dx + dy * dy
        
        # 使用平方距离比较，避免开方运算
        if distance_sq > self.mouse_follow_distance ** 2:
            distance = math.sqrt(distance_sq)
            direction_x = dx / distance
            direction_y = dy / distance
            
            # 应用物理：加速度，减少加速度以避免突然的速度变化
            self.acceleration_x = direction_x * 300.0  # 减少加速度
            self.acceleration_y = direction_y * 300.0  # 减少加速度
            
            # 更新速度
            self.current_speed_x += self.acceleration_x * elapsed_time
            self.current_speed_y += self.acceleration_y * elapsed_time
            
            # 应用阻力，增加阻力以实现更平滑的减速
            self.current_speed_x *= self.air_resistance * 0.98  # 增加阻力
            self.current_speed_y *= self.air_resistance * 0.98  # 增加阻力
            self.current_speed_x *= self.friction
            self.current_speed_y *= self.friction
            
            # 限制最大速度，降低最大速度以避免过快移动
            max_speed = 15.0  # 降低最大速度
            speed_magnitude = math.hypot(self.current_speed_x, self.current_speed_y)
            if speed_magnitude > max_speed:
                scale = max_speed / speed_magnitude
                self.current_speed_x *= scale
                self.current_speed_y *= scale
            
            # 计算新位置，使用平滑移动
            new_x = int(self.pos().x() + self.current_speed_x * 0.8)  # 平滑移动
            new_y = int(self.pos().y() + self.current_speed_y * 0.8)  # 平滑移动
            
            # 使用缓存的屏幕几何信息（多屏虚拟矩形 clamp）
            if getattr(self, '_cached_screen_geom', None) is not None:
                screen_geom = self._cached_screen_geom
                new_x = max(screen_geom.left(), min(new_x, screen_geom.right() - self.width()))
                new_y = max(screen_geom.top(), min(new_y, screen_geom.bottom() - self.height()))
                self.move(new_x, new_y)
            
            # 调整方向和动画，增加方向变化的稳定性
            if abs(dx) > abs(dy):
                new_dir = "right" if dx > 0 else "left"
            else:
                new_dir = "down" if dy > 0 else "up"
            
            # 只有当方向确实改变时才切换动画，增加方向变化的稳定性
            if self.current_direction != new_dir and getattr(self, '_spell_stage', None) != 'casting':
                self.current_direction = new_dir
                # 游戏中用 walk 代替 run（run 会被 change_animation 拦截，但这里直接用 walk 更清晰）
                if getattr(self, 'game_state', {}).get('is_playing'):
                    self.change_animation(f"walk_{new_dir}", force=True)
                else:
                    self.change_animation(f"run_{new_dir}", force=True)
        else:
            # 停止跟随，逐渐减速，增加减速效果以实现更平滑的停止
            self.current_speed_x *= self.friction * 0.95  # 增加减速效果
            self.current_speed_y *= self.friction * 0.95  # 增加减速效果
    
    def check_nearby_desktop_elements(self):
        # 检查附近的桌面元素并做出反应
        current_pos = self.pos()
        nearby_elements = self.desktop_interaction.get_nearby_elements(current_pos, 80)
        
        if nearby_elements:
            # 对最近的元素做出反应
            nearest_element = nearby_elements[0]
            self.react_to_desktop_element(nearest_element)
    
    def check_desktop_element_at_target(self):
        # 检查目标位置是否有桌面元素
        current_pos = self.target_pos
        nearby_elements = self.desktop_interaction.get_nearby_elements(current_pos, 50)
        
        if nearby_elements:
            # 对找到的元素做出反应
            for element in nearby_elements:
                self.react_to_desktop_element(element)
    
    def initiate_auto_mouse_drag(self):
        # 主动发起鼠标拖动
        # 修复：禁用——Ralsei 不会主动去抢用户的鼠标控制权。
        # 原代码15%概率调用 SetCursorPos 移动用户光标，会打断用户正在做的事，
        # 这是非常冒犯的行为。人不会去抢别人的鼠标，宠物也不该。
        # 保留方法签名避免调用方报错，但内部什么都不做。
        return
    
    def start_mouse_drag(self, target_pos):
        """「我来帮你移动」—— ★ 第55轮：**被移动的对象从系统光标换成了灵魂**。

        用户口径（逐字）：「别换鼠标的样子了，改成可移动的那个灵魂图标…
        原先和你说的**鼠标附身换成就是这个灵魂的功能**」。

        状态机（`is_dragging_mouse` / `drag_start_pos` / `drag_target_pos` /
        缓动 / `drag_duration`）**原样保留**，只把输出端从
        `win32api.SetCursorPos`（真搬动用户的鼠标指针）改成**推动那团红色 SOUL**。
        理由不只是"用户要求"：搬动别人的鼠标指针会打断用户正在做的事，
        而推动一个宠物自己的小窗口完全无害 —— 同一个"我来帮你"的表达，
        换个无害的落点就成立了。
        """
        if getattr(self, 'soul', None) is None:
            _log.info('"帮你移动"请求被忽略：灵魂未就绪（SOUL_ENABLED=%s）',
                      getattr(self, 'SOUL_ENABLED', None))
            return False
        self.is_dragging_mouse = True
        # 起点 = 灵魂**当前**位置（原来是 `QCursor.pos()`）。
        self.drag_start_pos = QPoint(int(self.soul.state.x), int(self.soul.state.y))
        self.drag_target_pos = target_pos
        self.drag_start_time = time.time()

        # ★ 第213轮：纯情绪台词 → 事件唯一出口（pool=None）
        self.speak_event("soul_push_start", None, "playful")

        # 播放动画
        self.play_animation_once("act")

        # 启动拖动定时器：按 ~60FPS 推进，直到 update_mouse_drag 判定时间到后自行停止
        self.mouse_drag_timer.start(16)
        return True

    def update_mouse_drag(self):
        """把灵魂缓动推往 `drag_target_pos`（**不再**移动用户的系统光标）。

        ★ 第55轮的改动（用户口径见 `start_mouse_drag`）：
          原实现 `win32api.SetCursorPos(...)` / `QCursor.setPos(...)` ——
          真的搬动用户光标。现在这两行**已下线**，同一个缓动只作用于灵魂。
          区别是可观察的：用户的鼠标指针**一动不动**。
        """
        # 更新灵魂的拖动位置
        if not self.is_dragging_mouse:
            return

        soul = getattr(self, 'soul', None)
        if soul is None:
            self.is_dragging_mouse = False
            return

        # 防御：stop_mouse_drag 可能在另一处将 pos 清空为 None
        if self.drag_start_pos is None or self.drag_target_pos is None or self.drag_start_time is None:
            self.is_dragging_mouse = False
            return

        current_time = time.time()
        elapsed = current_time - self.drag_start_time

        if elapsed >= self.drag_duration:
            # 拖动结束
            self.stop_mouse_drag()
            return

        # 计算拖动进度
        progress = elapsed / self.drag_duration

        # 使用缓动函数使拖动更自然
        import math
        eased_progress = 1 - math.pow(1 - progress, 3)  # 缓出效果

        # 计算当前位置
        dx = self.drag_target_pos.x() - self.drag_start_pos.x()
        dy = self.drag_target_pos.y() - self.drag_start_pos.y()

        current_x = int(self.drag_start_pos.x() + dx * eased_progress)
        current_y = int(self.drag_start_pos.y() + dy * eased_progress)

        # 推动**灵魂**（钳制交给灵魂自己：`clamp_to` 用的是虚拟屏并集，
        # 与宠物窗口不同 —— 灵魂能横跨到副屏去）。
        try:
            soul.state.x = float(current_x)
            soul.state.y = float(current_y)
            b = soul.screen_bounds()
            if b:
                soul.state.clamp_to(b)
            soul.apply_state_pos()
            soul.update()
        except Exception as e:
            _log.debug('推动灵魂失败（本帧跳过）: %s', e)

    def stop_mouse_drag(self):
        # 停止推动灵魂
        # 修复：改为周期定时器后必须显式停止，否则会以 16ms 空转
        try:
            self.mouse_drag_timer.stop()
        except Exception as e:
            _log.debug("停止鼠标拖动定时器失败: %s", e)
        self.is_dragging_mouse = False
        self.drag_start_pos = None
        self.drag_target_pos = None
        self.drag_start_time = None

        # ★ 推完把位置记进场景位置簿（否则换一圈场景回来它会忘了自己在哪）
        self._soul_bookmark_save()

        # ★ 第213轮：纯情绪台词 → 事件唯一出口（pool=None）
        self.speak_event("soul_push_done", None, "happy")

        # 播放动画
        self.play_animation_once("wave")
    
    def check_api_commands(self):
        """检查并执行来自API的命令"""
        try:
            # 获取当前状态
            current_status = self.command_manager.get_status()
            
            # 向API请求命令
            api_response = self.api_client.get_commands(current_status)
            if not api_response:
                return
            
            # 解析API响应
            commands = api_response.get('commands', [])
            if not isinstance(commands, list):
                commands = [commands]  # 处理单个命令的情况
            
            # 执行所有命令
            # 修复：原来 send_status 里又对同一批 commands 全部执行一次（列表推导），
            # 有副作用的命令（打开文件/移动鼠标等）被重复触发。这里保存第一次执行结果并复用。
            results = []
            for command in commands:
                result = self.command_manager.execute_command(command)
                results.append(result)
                # 可以根据需要处理执行结果
                _log.debug(f"API命令执行结果: {result}")
            
            # 发送执行结果回API
            self.api_client.send_status({
                'current_status': current_status,
                'last_command_results': results
            })
        except Exception as e:
            _log.warning(f"API命令处理错误: {e}")
    
    # 鼠标事件处理
    
    
    

    # ------------------------------------------------------------------
    # 建楼：以 floor_manager 为唯一真源的跳跃规划（第十四轮接线）
    # ------------------------------------------------------------------
    # 为什么要有这一段
    # ----------------
    # 第十三轮把 floor_manager 里的判据全换成了"可见区域"，
    # `get_jump_destinations` / `floor_visible_contains` 都改对了 ——
    # 但**产品一个都没调用**：真正决定跳不跳、跳去哪的还是下面 `check_nearby_windows`
    # 里那套"裸窗口矩形 + 10~30px 贴边"的老启发式。于是两条要求实际没生效：
    #   ① "向上跳只能跳到该窗口**没被挡住**的那部分边缘上" —— 老逻辑不看可见区域；
    #   ② "向下跳必须先到相邻下一层，不能穿透" —— 老逻辑站在窗口上时直接把目标
    #      声明成**桌面**，等于从 3 楼朝 1 楼跳（`handle_jump` 的穿透检查会把它
    #      打断成"取消跳跃 + 自由落体"，观感是硬着陆，不是要求里的"先跳到2楼"）。
    # 这一段的职责就是把这套判定接进产品路径。
    # 第十五轮：`check_nearby_windows` 里那套老启发式**已整体删除**，
    # 楼层系统成为跳跃的唯一入口（详见该函数内的注释）。

    def _floors_for_jump(self):
        """可用的楼层系统；不可用（无可见窗口 / 单测桩）时返回 None。

        第十五轮起调用方不再"回落旧逻辑"—— `check_nearby_windows` 拿到 None
        就什么都不做（floors 空 ⟺ 一个可跳的楼板都没有）。
        """
        fm = getattr(self, 'floor_manager', None)
        if fm is None or not getattr(fm, 'floors', None):
            return None
        return fm

    def _visible_landing(self, fm, floor, pos):
        """把落点收进该楼层的可见区域（薄封装，统一走 floor_manager 的几何）。"""
        try:
            return fm.nearest_visible_point(floor, pos)
        except Exception:
            return None

    def _floor_entry_plan(self, fm, floor, ralsei_rect, cur_floor=None):
        """从宠物当前所在的一侧"进入"某块楼板：返回 (edge, 落点) 或 None。

        把老启发式的四条边（上/下/左/右）保留下来 —— 那是"贴着边才跳"的触感来源，
        宠物只有真的贴到某块楼板边上才会起跳；但**几何全部换成楼层的权威矩形**，
        并且落点必须落在该楼层的**可见区域**里（看不见的部分跳不上去）。
        """
        rect = floor.get('rect')
        if rect is None or rect.width() <= 0 or rect.height() <= 0:
            return None

        # 目标层是桌面（1楼）：桌面是一片无边的大地，"从哪条边进入"没有意义。
        # 规则与旧逻辑同源（"从窗口底边跳回桌面"），但落点改成"当前楼板下沿之下一小段"，
        # 而不是旧代码里会落到屏幕最底的那条分支。
        if floor.get('type') == 'desktop':
            slab = (cur_floor or {}).get('rect')
            if slab is None:
                return None
            gap = ralsei_rect.bottom() - slab.bottom()   # >=0 = 宠物已探出下沿
            if not (-20 <= gap <= 60):
                return None
            # ★ 第244轮（全量审查 · 中）：`land` 是**宠物左上角**（`_visible_landing`
            #   按点吸附、后面 `_land_cx = land.x() + w//2` 也按左上角算）——
            #   原来把中心 x 当左上角 ⇒ 整只宠物右移半个身宽。改用 `left()`
            #   （不用 `center() - w//2`：`QRect.center()` 是整数除、会少 1px）。
            land = QPoint(ralsei_rect.left(), slab.bottom() + 20)
            land = self._visible_landing(fm, floor, land)
            if land is None:
                return None
            return "down", land

        # 目标楼板横向/纵向的"内容区间"（留 20px 内缩，别贴死角上）
        span_ok_x = (ralsei_rect.center().x() > rect.left() + 20
                     and ralsei_rect.center().x() < rect.right() - 20)
        span_ok_y = (ralsei_rect.center().y() > rect.top() + 20
                     and ralsei_rect.center().y() < rect.bottom() - 20)

        # 宠物在目标楼板的哪一侧（相隔距离用"最近边"衡量，<=60px 才算贴边）
        NEAR = 60
        gap_top = rect.top() - ralsei_rect.bottom()          # >0 = 宠物在楼板上方
        gap_bottom = ralsei_rect.top() - rect.bottom()       # >0 = 宠物在楼板下方
        gap_left = rect.left() - ralsei_rect.right()         # >0 = 宠物在楼板左侧
        gap_right = ralsei_rect.left() - rect.right()        # >0 = 宠物在楼板右侧

        # ★ 第244轮（全量审查 · 中）：四条边的落点原来把**中心**当左上角填进
        #   另一半坐标（`x = center.x` / `y = center.y`）⇒ 落点整只偏半个身宽。
        #   改成"另一轴保持现在的左上角"（`left()` / `top()` —— 不是
        #   `center() - w//2`：`QRect.center()` 是整数除、会少 1px）。
        _land_x = ralsei_rect.left()
        _land_y = ralsei_rect.top()
        edge, land = None, None
        if -20 <= gap_top <= NEAR and span_ok_x:
            # 从上方进入：站在楼板**上边缘之内**（与 get_drop_destination 落地口径一致）
            edge, land = "bottom", QPoint(_land_x, rect.top() + 10)
        elif -20 <= gap_left <= NEAR and span_ok_y:
            edge, land = "left", QPoint(rect.left() + 10, _land_y)
        elif -20 <= gap_right <= NEAR and span_ok_y:
            edge, land = "right", QPoint(rect.right() - self.width() - 10, _land_y)
        elif -20 <= gap_bottom <= NEAR and span_ok_x:
            edge, land = "top", QPoint(_land_x,
                                       rect.bottom() - self.height() - 10)
        if edge is None:
            return None

        land = self._visible_landing(fm, floor, land)
        if land is None:
            return None
        # 吸附后如果被推得太远（可见部分离宠物十万八千里），这次跳跃不成立 ——
        # 要求里"只能跳到没被挡住的那部分边缘上"，而不是"跳到同一层的另一个角落"。
        # ★ 第241轮：比的是**落点处宠物的中心** vs 当前宠物中心。原来拿 `land.x()`
        #   （落点处宠物的**左上角**）去比当前中心 ⇒ 从窗口**右边**进时落点左上角天然
        #   比中心偏一个身宽（`rect.right() - width - 10`），176px 的合法位移会被算成
        #   244px 而被误拒 —— 左右两条边不对称，右边那条永远进不去。
        _land_cx = land.x() + ralsei_rect.width() // 2
        _land_cy = land.y() + ralsei_rect.height() // 2
        if abs(_land_cx - ralsei_rect.center().x()) > 200 \
                or abs(_land_cy - ralsei_rect.center().y()) > 200:
            return None
        return edge, land

    def _nearest_floor_jump(self, fm, cur_floor, ralsei_rect):
        """这一拍可执行的楼层跳跃：返回 (目标楼层, edge, 落点) 或 None。

        候选来自 `floor_manager.get_jump_destinations`（唯一真源）：
          · 比当前楼板**更高**的楼层 —— 落点已由楼层侧按可见区域给到；
          · **相邻的下层** —— 逐层，不穿透（要求："必须先跳到2楼"）。
        再按"进入边 + 贴边距离"筛选，取最近的一个。
        """
        cur_pos = ralsei_rect.topLeft()
        try:
            cands = fm.get_jump_destinations(cur_floor, cur_pos)
        except Exception:
            return None
        cur_id = self._floor_identity_key(cur_floor)
        cur_h = (cur_floor or {}).get('platform_height', 0) or 0

        # ★★★ 第241轮（用户口径 2026-12-31：「能跳上上一层，但不能是穿墙的那种跳法」）：
        #   上一层要**从哪条边都能进**：`get_jump_destinations` 的向上候选只给
        #   「宠物在它正下方」那一种（`_floor_entry_plan` 的左/右/上边分支因此成了
        #   死代码），这里把**相邻的上一层**（`adjacent_upper_floor`）**显式**加进候选，
        #   让 `_floor_entry_plan` 按四条边去判断（走到高层窗口边缘再跳，落点仍吸附进
        #   可见区域）。
        #   ⚠️ **不**滤掉 `get_jump_destinations` 原有的向上候选：从正下方跳时选
        #   「最高的那块可见楼板」（round14 B2b 锁死）—— 把它压着的下层 103 才是
        #   **穿墙**（宠物会从 102 的身体里飞过去落到 103 上）。
        #   `adjacent_upper_floor` 用 getattr 取：老 FakeFloorManager 桩没这个方法时
        #   按"没有上一层"处理，不炸。
        cur_h = (cur_floor or {}).get('platform_height', 0) or 0
        _au = getattr(fm, 'adjacent_upper_floor', None)
        up = None
        if callable(_au):
            try:
                up = _au(cur_floor)
            except Exception:                         # noqa: BLE001
                up = None
        up_id = self._floor_identity_key(up) if up is not None else None

        candidates = [f for f, _pos in cands
                      if self._floor_identity_key(f) != cur_id]
        if up is not None and up_id != cur_id:
            known = {self._floor_identity_key(f) for f in candidates}
            if up_id not in known:
                candidates.append(up)

        # 向下：**显式**取相邻下一层，而不是从 get_jump_destinations 的结果里"顺便拿"。
        # 原因：那里会按"宠物 x 是否落在该层横向范围内"过滤，而"走到楼板边缘、
        # 半个身子探出去"恰恰就是 x 已经出了范围的那种情形 —— 会被漏掉。
        # 建楼要求明写"向下必须先跳到相邻的下一层"，这条不能靠副作用满足。
        down = fm.adjacent_lower_floor(cur_floor)
        if down is not None and self._floor_identity_key(down) != cur_id:
            known = {self._floor_identity_key(f) for f in candidates}
            if self._floor_identity_key(down) not in known:
                candidates.append(down)

        best = None
        for floor in candidates:
            plan = self._floor_entry_plan(fm, floor, ralsei_rect, cur_floor)
            if plan is None:
                continue
            edge, land = plan
            d = (abs(land.x() - ralsei_rect.center().x())
                 + abs(land.y() - ralsei_rect.center().y()))
            if best is None or d < best[0]:
                best = (d, floor, edge, land)
        if best is None:
            return None
        return best[1], best[2], best[3]

    # ------------------------------------------------------------------
    # 第164轮：起跳闸门（"没有水平初速度就只能跳高"）
    # ------------------------------------------------------------------
    # 用户口径（2026-11-05）：
    #   「跳跃不能原地起跳后出现横向位移 —— 你需要给他一个**水平初速度**
    #     他才能跳远，否则就是跳高，而且，要有助跑距离哦」
    #   「窗口也是有层高的，所以**也不可能跳无限高**，和之前同理」
    # 落成两条**硬判定**，都放在起跳前（跳出去再发现够不着，就只能硬摔）：
    #   · 高度：`|vy0| <= JUMP_SPEED_MAX` ⇒ 跳力不够就不许跳（层高的数学形式）
    #   · 距离：`|vx| <= 最大冲刺速度`    ⇒ 速度不够就不许跳远（**该助跑**）
    # ★ 这里**不重算弹道** —— `handle_jump` 那条 `vy0 = (Δy − 0.5gT²)/T` 已经是对的
    #   （第90轮修过坐标系），闸门只是拿**同一个** vy0 去比上限（同源，不另算一遍）。
    # ------------------------------------------------------------------
    # 第165轮：运动能力档案（倍率）—— 「练出来的能力」
    # ------------------------------------------------------------------
    # 用户口径（2026-11-06）：「给AI加装一个学习模块，让他能够像是练习一样练出来，
    #   当然，针对不同NPC的特点，运动能力肯定也不同，所以初始和进步速度都不同哦」
    # 设计要点（三条，缺一条就会把零回归弄坏）：
    #   ① 存**倍率**不存绝对值 ⇒ 万人 1.0 时乘法恒等，旧行为逐值不变；
    #   ② 档案读不到 ⇒ **空表**（不是"每人 1.0 一份"）⇒ 与"没有这个模块"同构；
    #   ③ 经验只加不减（`motion_profile.apply_exp`）⇒ 不练也不退步是结构性的。
    def _motion_profile_table(self):
        """懒加载 `assets/npc/_motion_profile.json`（96 人运动档案）。读不到 ⇒ 空表。

        ★ 为什么退化成**空表**而不是"给每人造一份 1.0"：空表 ⇒ `_motion_profile_of`
          回落默认档 ⇒ 乘法恒等 ⇒ 与没有这个模块**逐值相同**。
          "没数据"和"数据说 1.0"在数值上等价，但在**行为追溯**上必须能分开
          （同一取舍见 `_npc_seek_table`：退化成空表，不退化成"人人 1.0"）。
        """
        cached = getattr(self, '_motion_profile_cache', None)
        if cached is not None:
            return cached
        table = {}
        try:
            import json
            path = os.path.join(project_root, 'assets', 'npc', '_motion_profile.json')
            if os.path.isfile(path):
                with open(path, 'r', encoding='utf-8') as fh:
                    raw = json.load(fh)
                if isinstance(raw, dict):
                    table = raw
        except Exception as e:                        # noqa: BLE001
            _log.debug('读取 _motion_profile.json 失败（按默认档处理）: %s', e)
            table = {}
        self._motion_profile_cache = table
        return table

    def _motion_profile_of(self, npc_id):
        """某人物的档案（缺 ⇒ 默认档）。★ `_meta` 是说明块，**不是**人物。"""
        table = self._motion_profile_table()
        ent = table.get(npc_id) if (npc_id and npc_id != '_meta') else None
        try:
            return motion_profile_mod.from_dict(ent)
        except Exception as e:                        # noqa: BLE001
            _log.debug('档案规范化异常（按默认档处理）: %s', e)
            return motion_profile_mod.default_profile()

    def _motion_eff(self, npc_id=None):
        """某人**实际生效**的三项倍率 `{'jump','run','accel'}`（含成长）。

        · 桌宠本人（`npc_id=None`）走缓存：闸门每帧都问，重复 `from_dict` 太浪费；
        · 别人（NPC）现算：调用频率低，缓存反而要额外处理失效。
        ★ `_motion_exp` 还没读盘时是 0.0 ⇒ 返回**基础倍率** ⇒ 与"没有这个模块"等价。
        """
        nid = MOTION_PROFILE_ID if npc_id is None else npc_id
        cached = getattr(self, '_motion_eff_cache', None)
        if npc_id is None and cached is not None:
            return cached
        try:
            self._motion_progress_ensure()
            if npc_id is None:
                exp = float(getattr(self, '_motion_exp', 0.0) or 0.0)
            else:
                exp = float((getattr(self, '_motion_exp_map', None) or {}).get(nid, 0.0) or 0.0)
            eff = motion_profile_mod.effective(self._motion_profile_of(nid), exp)
        except Exception as e:                        # noqa: BLE001
            _log.debug('运动倍率计算异常（按 1.0 处理）: %s', e)
            eff = {'jump': 1.0, 'run': 1.0, 'accel': 1.0}
        if npc_id is None:
            self._motion_eff_cache = eff
        return eff

    def _motion_note_practice(self, kind, npc_id=None):
        """练一笔：`kind` ∈ {'jump_ok','jump_fail','move_ok','errand'}。**只加不减**。

        ★ 失败也给经验（`EXP_JUMP_FAIL`）：用户要的是「像练习一样练出来」，
          练失败也是练。但成功给得多（12 : 3），否则"撞墙"比"跳成功"更划算。
        · `npc_id=None` ⇒ 桌宠本人在练；否则记那个 NPC 的账。
        · 落盘按 30 秒**节流**（`_motion_saved_at`）—— 每次跳都写盘会抖，
          最多丢 30 秒的练习进度，这个代价远小于每帧 IO。
        """
        try:
            amt = {
                'jump_ok': motion_profile_mod.EXP_JUMP_OK,
                'jump_fail': motion_profile_mod.EXP_JUMP_FAIL,
                'move_ok': motion_profile_mod.EXP_MOVE_OK,
                'errand': motion_profile_mod.EXP_ERRAND,
            }.get(kind, 0.0)
            self._motion_progress_ensure()
            if npc_id is None:
                old = float(getattr(self, '_motion_exp', 0.0) or 0.0)
                new = motion_profile_mod.apply_exp(old, amt)
                if new != old:
                    self._motion_exp = new
                    self._motion_eff_cache = None      # ★ 练了就重算，否则涨了不生效
                    self._motion_dirty = True
            else:
                m = getattr(self, '_motion_exp_map', None)
                if m is None:
                    m = self._motion_exp_map = {}
                old = float(m.get(npc_id, 0.0) or 0.0)
                new = motion_profile_mod.apply_exp(old, amt)
                if new != old:
                    m[npc_id] = new
                    self._motion_dirty = True
            if getattr(self, '_motion_dirty', False):
                _now = time.time()
                if _now - float(getattr(self, '_motion_saved_at', 0.0) or 0.0) > 30.0:
                    self._motion_progress_save()
                    self._motion_saved_at = _now
        except Exception as e:                        # noqa: BLE001
            _log.debug('练习记账异常（忽略这一笔）: %s', e)

    # ------------------------------------------------------------------
    # 第165轮：运动经验的落盘（走 `data_store` 唯一入口，不自己拼绝对路径）
    # ------------------------------------------------------------------
    def _motion_progress_file(self):
        """`motion_progress.json` 的路径。取不到 ⇒ None（退内存态，不影响游戏）。"""
        try:
            import data_store
            return data_store.app_file(MOTION_PROGRESS_FILE)
        except Exception as e:                        # noqa: BLE001
            _log.debug('运动经验落盘路径不可用（退内存态）: %s', e)
            return None

    def _motion_progress_ensure(self):
        """首次用到时把经验读回来（只读一次）。"""
        if getattr(self, '_motion_progress_loaded', False):
            return
        self._motion_progress_loaded = True
        self._motion_progress_load()

    def _motion_progress_load(self):
        """读回经验。读不到 / 读坏 ⇒ 当 0（**不抛、不重置别人的档**）。

        ★ 老存档没有这个文件是**正常态**（第165轮之前根本没有），
          所以"文件不存在"绝不能报错，更不能把 `_motion_exp` 写成 NaN。
        """
        path = self._motion_progress_file()
        self._motion_progress_path = path
        try:
            import io as _io
            import json as _json
            if not path or not os.path.isfile(path):
                return
            with _io.open(path, 'r', encoding='utf-8') as fh:
                raw = _json.load(fh)
            if not isinstance(raw, dict):
                return
            # ★ `self` 这一条**单独兜**，不连坐整张表：早先写成
            #   `max(0.0, float(raw.get('self', 0.0) or 0.0))`，一旦 `self` 被写坏
            #   （手工改档 / 断电写半截），`float()` 抛 ValueError ⇒ 走到外层
            #   `except` ⇒ 同一次读里 `npcs` 那 96 人的经验**一起丢**。
            #   一条坏值毁全表，比"按 0"糟得多（`check165 C8` 守这条）。
            _self_raw = raw.get('self', 0.0)
            try:
                _self_f = float(_self_raw)
            except (TypeError, ValueError):
                _self_f = 0.0
            if _self_f != _self_f or _self_f < 0.0:   # NaN / 负数 ⇒ 按 0
                _self_f = 0.0
            self._motion_exp = _self_f
            table = raw.get('npcs')
            if isinstance(table, dict):
                m = {}
                for k, v in table.items():
                    try:
                        fv = float(v)
                    except (TypeError, ValueError):
                        continue
                    if fv == fv:                      # 排除 NaN
                        m[str(k)] = max(0.0, fv)
                self._motion_exp_map = m
            self._motion_eff_cache = None
        except Exception as e:                        # noqa: BLE001
            _log.debug('读运动经验失败（按 0 处理）: %s', e)

    def _motion_progress_save(self, force=False):
        """落盘。`force=False` 时只在 `_motion_dirty` 才写。

        ★ 写法：先写 `.tmp` 再 `os.replace`（原子替换）—— 写到一半断电不会
          留下半个 json（`_write_memory_atomic` 同款做法）。
        ★ 失败只记日志：练出来的能力丢一点可以接受，**不能因为它让游戏报错**。
        """
        if not force and not getattr(self, '_motion_dirty', False):
            return False
        path = getattr(self, '_motion_progress_path', None) or self._motion_progress_file()
        if not path:
            return False
        try:
            import io as _io
            import json as _json
            payload = {
                'schema_version': 1,
                'self': round(float(getattr(self, '_motion_exp', 0.0) or 0.0), 3),
                'npcs': {k: round(float(v), 3)
                         for k, v in (getattr(self, '_motion_exp_map', None) or {}).items()
                         if float(v or 0.0) > 0.0},
            }
            tmp = path + '.tmp'
            with _io.open(tmp, 'w', encoding='utf-8') as fh:
                _json.dump(payload, fh, ensure_ascii=False, indent=1)
            os.replace(tmp, path)
            self._motion_progress_path = path
            self._motion_dirty = False
            return True
        except Exception as e:                        # noqa: BLE001
            _log.debug('写运动经验失败（忽略，下次再试）: %s', e)
            return False

    def _nominal_move_dt(self):
        """换算"像素/帧 ⇄ px/s"**统一用**的帧长。

        ⚠️ 不能直接拿当帧实测 dt 去换算：`speed` 的语义是**像素/帧**
        （本文件的位移全是 `速度 × 1`，不乘 dt），所以当帧 dt 只影响
        "这一帧画得快不快"，不影响"这一帧走了多少像素"。
        拿实测 dt 去除会得到**帧率越高速度越离谱**的假数字 ——
        实测踩过：Qt 定时器与探针的 sleep 交错时某帧 dt≈2ms，
        `5px/帧 ÷ 0.002s = 2500px/s`，闸门当场按 2500 放行 = **假放行**。
        统一用名义帧长（取 `_last_move_dt`，无则 1/30）后，
        "走路 5px/帧 ⇒ 151px/s、冲刺 10.2px/帧 ⇒ 310px/s" 才是可比的口径。

        ★ 再夹一道范围：`_last_move_dt` **不是**当帧 dt，它是"移动 tick 的名义周期"。
          产品里它目前根本没被赋值（全仓零处写入，是死属性），所以实际恒走 1/30。
          但万一以后有人把它写成当帧 dt，1ms 的帧会把 `max_speed/0.002` 推出
          **4000px/s** ⇒ 闸门当场假放行。夹到 `[1/60, 1/20]` 之后，
          最坏也只有 1.65 倍，不再会出现数量级失真（`check164 B10` 守这条）。
        """
        dt = float(getattr(self, '_last_move_dt', 0) or 0)
        if not (1.0 / 60.0 <= dt <= 1.0 / 20.0):
            return 0.033
        return dt

    def _max_run_px_s(self):
        """起跳瞬间**真正**能拿到的水平速度上限（px/s）。

        ⚠️ `max_speed` 是**每帧像素**（配置项 movement.max_speed，默认 15），
        **不是** px/s —— 必须换算，别把 15 直接当速度。

        ★★★ 第164轮：**助跑**才解锁冲刺速度。
        平时上限就是走路速度（`max_speed/名义帧长`）；只有这一跳确实是从助跑来的
        （`_runup_ready`）才允许提到 `RUNUP_SPEED_MAX`，而且取
        **助跑过程中达到过的最高速度**与它的较小值 —— 也就是说：
        **真跑那么快才放行**。绝不能因为"标记成助跑了"就直接给 320：
          · 疲惫（`_cached_mood_factor` = 0.4）或情绪压制时实际冲不到，
            给了就是**假放行** ⇒ 跳出去半路掉下来，比拒绝更糟；
          · 到达前最后 30px 会减速（`distance < 50` 那一档），实测速度会掉，
            那时候放行同样是假的。
        取"最高"而不是"最后一帧"：冲刺腿末尾正好卡在减速档/短帧上时，
        最后一帧的速度不代表这一趟真跑出来的动量（探针 `C` 段守这条）。
        """
        dt = self._nominal_move_dt()
        _base = float(getattr(self, 'max_speed', 15.0) or 15.0) / dt
        if not getattr(self, '_runup_ready', False):
            return _base
        _meas = max(float(getattr(self, '_last_move_speed_px_s', 0.0) or 0.0),
                    float(getattr(self, '_runup_best_px_s', 0.0) or 0.0))
        # ★ 第165轮：冲刺上限乘本人「run」倍率。
        #   `_base`（= 走路速度 `max_speed/帧长`）**故意不乘** ——
        #   ① 走路手感不随练习变（用户没要"走更快"）；
        #   ② `max_speed` 被 19 个套件引用，改它的语义等于全盘重钉基线。
        #   要"走路也变快"是另一条改动，别混进来。
        _cap = RUNUP_SPEED_MAX * self._motion_eff()['run']
        return max(_base, min(_cap, _meas))

    def _jump_reach_ok(self):
        """起跳闸门。True = 这一跳在能力范围内；False = 够不着（并记下原因）。

        判定量全部取自**这次跳跃自己的参数**（`jump_duration` / `jump_start_pos` /
        `jump_target_pos`），不依赖其它状态，便于单独验证。
        `self._jump_reject` 记录 `(原因, 实得值, 上限)`，给日志和"说一句求助"用。
        """
        try:
            T = float(getattr(self, 'jump_duration', 0) or 0)
            g = float(getattr(self, 'gravity', 500.0) or 500.0)
            if T <= 0:
                self._jump_reject = ('no_duration', None, None)
                return False
            start = getattr(self, 'jump_start_pos', None)
            tgt = getattr(self, 'jump_target_pos', None)
            if start is None or tgt is None:
                self._jump_reject = ('no_target', None, None)
                return False
            dx = tgt.x() - start.x()
            dy = tgt.y() - start.y()
            # ★★★ 第233轮（`跳跃要求`）：**硬上限** —— 水平距离超过 3 个文件夹
            #   宽度 ⇒ 这一跳**不许跳**（不是「速度不够」那种能靠助跑补上的，直接判死）。
            if abs(dx) > JUMP_MAX_DISTANCE_PX + 1e-6:
                self._jump_reject = ('too_far_hard', abs(dx), JUMP_MAX_DISTANCE_PX)
                return False
            vy0 = (dy - 0.5 * g * T * T) / T      # 与 handle_jump 同一条公式

            _limit = float(getattr(self, 'JUMP_SPEED_MAX', 700.0))
            # ★ 第165轮：跳力上限乘本人「jump」倍率（1.0 = 就是全局常量本身）。
            #   能力是练出来的 ⇒ 这条线会随经验抬高，于是"原来够不着的层"后来够得着。
            _limit *= self._motion_eff()['jump']
            if abs(vy0) > _limit + 1e-6:
                self._jump_reject = ('too_high', abs(vy0), _limit)
                return False

            vx = abs(dx) / T
            v_max = self._max_run_px_s()
            if vx > v_max + 1e-6:
                self._jump_reject = ('too_far', vx, v_max)
                return False

            self._jump_reject = None
            return True
        except Exception as e:                        # noqa: BLE001
            _log.debug("起跳闸门判定异常（按放行处理）: %s", e)
            self._jump_reject = None
            return True

    def _start_floor_jump(self, floor, edge, land):
        """按楼层目标起跳（落点由楼层可见区域给出）。"""
        target_window = None
        if floor.get('type') == 'window':
            w = floor.get('window') or {}
            rect = w.get('rect')
            target_window = {
                'hwnd': w.get('hwnd'),
                'title': w.get('title', ''),
                'x': rect.x() if rect is not None else floor['rect'].x(),
                'y': rect.y() if rect is not None else floor['rect'].y(),
                'width': rect.width() if rect is not None else floor['rect'].width(),
                'height': rect.height() if rect is not None else floor['rect'].height(),
                'z_order': w.get('z_order', 0),
            }
        ok = self.start_jump(target_window, edge, target_floor=floor,
                             target_pos=land)
        if ok:
            # 起跳成功 ⇒ 清掉"助跑已试过"的计数（否则一次失败会永久禁用助跑）
            self._runup_tried = 0
            # ★★★ 第165轮：**真跳成功 = 练了一次**。
            #   用户口径「像是练习一样练出来」⇒ 日常动作本身就是练习，
            #   不新增行为、不改作息（否则会和漫游/差事/就寝抢时间）。
            self._motion_note_practice('jump_ok')
        else:
            # 够不着也是练（给得少）—— 失败不计就变成"撞墙永远不进步"，
            # 而那正好是"练习"最有价值的时刻。
            self._motion_note_practice('jump_fail')
            # ★ 第164轮：够不着（太高/太远）⇒ 不硬跳。
            #   **先试助跑**（只对"太远"有意义），助跑也不行才说一句求助。
            #   `edge` 必须一起传下去 —— 助跑跑完要**重放同一次起跳**，
            #   少一个参数就得靠猜（而 `edge` 会影响落点启发式）。
            self._on_jump_rejected(floor, land, edge)
        return ok

    def _on_jump_rejected(self, floor, land, edge=None):
        """起跳被闸门拒绝之后的收尾。顺序**硬性**，别调换：

          ① `too_far`（水平速度不够）⇒ 助跑**确实能解决** ⇒ `_try_runup`；
          ② `too_high` / 助跑也不行 ⇒ 看有没有**中途落脚板** ⇒ `_try_segment`（分段）；
          ③ 都没有 ⇒ 说一句求助。

        用户口径（2026-11-05）：「有中途落脚那就**分段**，无那就**放弃或向用户求助**」
        「**要有助跑距离哦**」「**要预留空间**」。

        `start_autonomous_speech` 自带 10 分钟闸门与"AI 不可用就沉默"两条设计，
        这里**不绕过**它们 —— 说不出来就只留日志，不回落内置台词。

        ★ `_segment_busy`：分段尝试内部那一跳失败时会**再进本函数**。
          那时候**不喊** —— 求助留给最外层统一喊一次，否则一次够不着会连说三句话。
        """
        reason, got, limit = (getattr(self, '_jump_reject', None)
                              or ('unknown', None, None))
        if reason == 'too_far' and getattr(self, '_runup', None) is None:
            if self._try_runup(floor, land, edge, got):
                return
        if self._try_segment(floor, land, edge):
            return
        _log.debug("够不着目标楼层（原因=%s，实得=%s，上限=%s），改为求助",
                   reason, got, limit)
        if getattr(self, '_segment_busy', False):
            # 内层（分段里某一跳）失败：求助由最外层统一喊
            return
        if reason in ('too_high', 'too_far', 'too_far_hard'):
            try:
                self.start_autonomous_speech('jump_blocked')
            except Exception as e:                    # noqa: BLE001
                _log.debug("求助语句未能发起: %s", e)

    def _segment_candidates(self, fm, cur_floor, target_floor):
        """一次跳不到时，能当中途落脚板的楼层（**先近后远**）。

        口径（用户 2026-11-05「做，按 2.5D 解」）：
          · 只取**严格夹在**当前层与目标层之间的层（"只能相邻"的物理含义）；
          · 且必须是**朝目标方向前进**的那一侧 —— 上楼只往更高层找，
            下楼只往更低层找，否则会在两层之间来回弹；
          · 排序按"离当前层最近"（爬楼是一层层往上，不是一次蹦到顶）。

        ⚠️ 这里**不判**中间层"在当前位置有没有可见区域" —— 那正是第十八轮
        "勿回退"论证里卡死的那一步。按 2.5D 口径，可见区域是**从落点探针**
        （`_climb_landing` 的 90px 让开）去问的，不是从"当前位置的垂直投影"去问的。
        """
        cur_h = cur_floor.get('platform_height', 0) or 0
        tgt_h = target_floor.get('platform_height', 0) or 0
        if cur_h == tgt_h:
            return []
        ups = tgt_h > cur_h
        lo, hi = min(cur_h, tgt_h), max(cur_h, tgt_h)
        out = []
        for f in (getattr(fm, 'floors', None) or []):
            try:
                h = f.get('platform_height', 0) or 0
            except Exception:                         # noqa: BLE001
                continue
            if not (lo < h < hi):
                continue
            if ups and h <= cur_h:
                continue
            if (not ups) and h >= cur_h:
                continue
            out.append(f)
        out.sort(key=lambda f: abs((f.get('platform_height', 0) or 0) - cur_h))
        return out

    def _try_segment(self, floor, land, edge):
        """够不着 ⇒ 拆成两跳：先跳到**中途落脚板**，到了再跳最终目标。

        True = 已接手（要么起跳了，要么这一步也排上了助跑）。
        下一跳不需要这里记账：宠物站到中途板上以后，`check_nearby_windows`
        那条既有链路会重新枚举候选，目标层仍在附近，于是自然再跳一次 ——
        一次只拆**一层**，不在这里写死"要跳几段"（那会变成第二个真源）。

        ★ "走到边缘外的预留点"这件事由 `_climb_landing` 的
          `CLIMB_HORIZONTAL_RUN = 90` 让开实现：它把落点探针先水平推开 90px
          再吸附进目标层可见区域 ⇒ 观感与判定都是**斜跳**，不是垂直起落。
          分段沿用它，**不另加**一套起跳侧的预留 —— 两侧都留会叠成 180px，
          把本来够得着的一跳推成够不着。
        """
        if getattr(self, '_segment_busy', False):
            return False                  # 递归闸：内层不再往下拆
        fm = getattr(self, 'floor_manager', None)
        if fm is None or floor is None:
            return False
        cur_floor = getattr(self, 'current_floor', None)
        if cur_floor is None:
            cur_floor = getattr(fm, 'desktop_floor', None)
        if cur_floor is None:
            return False
        cands = self._segment_candidates(fm, cur_floor, floor)
        if not cands:
            return False
        ups = ((floor.get('platform_height', 0) or 0)
               > (cur_floor.get('platform_height', 0) or 0))
        for mid in cands[:3]:
            mid_land, _dir = self._climb_landing(fm, mid)
            if mid_land is None:
                continue
            self._segment_busy = True
            try:
                ok = self._start_floor_jump(
                    mid, 'bottom' if ups else 'top', mid_land)
            except Exception as e:                    # noqa: BLE001
                _log.debug("[分段] 中途跳异常: %s", e)
                ok = False
            finally:
                self._segment_busy = False
            if ok or getattr(self, '_runup', None) is not None:
                _log.debug("[分段] 够不着 %s 层 ⇒ 先跳到 %s 层（落点 %s）",
                           floor.get('platform_height'),
                           mid.get('platform_height'), mid_land)
                return True
        return False


    # ------------------------------------------------------------------
    # 第164轮：助跑（"要有助跑距离哦"）
    # ------------------------------------------------------------------
    def _runup_tick(self):
        """助跑的看门狗：超时 / 被拖拽 / 施法 / 已经跳起来 ⇒ 整段作废。

        为什么要它：助跑是**两段移动**（退到起跑点 → 冲向起跳点），中间任何一步
        没走到却没了后续信号，`_runup` 就会永远挂着 ⇒ `_on_jump_rejected` 里
        "已经在助跑就别再试"那条永远成立 ⇒ **这一层楼以后再也上不去**（静默死锁）。
        本函数每帧跑一次，代价可忽略。
        """
        _ru = getattr(self, '_runup', None)
        if _ru is None:
            return
        _kill = False
        if float(getattr(self, 'is_jumping', False) or False):
            _kill = True                      # 已经跳了（手动/惊讶/别处触发）
        elif time.time() - float(_ru.get('t0', 0.0)) > RUNUP_TIMEOUT_S:
            _kill = True
        elif getattr(self, '_spell_stage', None) is not None:
            _kill = True
        elif getattr(self, '_is_being_dragged', False):
            _kill = True
        elif getattr(self, 'is_falling', False) or getattr(self, 'is_gravity_falling', False):
            _kill = True
        elif bool(getattr(self, 'game_state', {}).get('is_playing')):
            _kill = True
        if _kill:
            _log.debug("[助跑] 中止（腿=%s，已试 %s 次）",
                       _ru.get('leg'), getattr(self, '_runup_tried', 0))
            self._runup = None
            self._runup_dashing = False
            self._runup_ready = False

    def _try_runup(self, floor, land, edge, v_req):
        """够不着（水平速度不够）⇒ 退到起跑点、再冲刺回起跳点、然后重跳一次。

        True = 已经把助跑排上队了（调用方**不要**再走求助）。

        ★★★ 两个量绝不混用（用户原话：「这个预留点可别和助跑距离搞混了哦」）：
          · **起跳点** `to` —— 就是宠物**现在站的位置**。它相对目标层的
            "预留空间"由 `CLIMB_HORIZONTAL_RUN` 那套落点选择负责，**本函数不动它**。
          · **起跑点** `from` —— `to` 沿"远离落点"的方向退 `L` 米，
            `L = v²/(2a)`（速度差决定）。退多远跟目标几何**无关**。

        为什么方向取"远离落点"：助跑要**朝着**目标跑，冲到底才起跳；
        从侧后方绕过去会变成"边走边转向"，起跳那一刻速度又掉了。

        返回 False 的四种情形（都**不算**缺陷，属于物理上做不到）：
          ① 已经在助跑 / 已经试满 `RUNUP_MAX_TRIES` 次；
          ② 这一跳几乎**垂直**（水平分量 < 0.2）⇒ 助跑买不到任何横向速度；
          ③ 退后落不到**同一楼层的可见区域**（缩短到 `RUNUP_MIN_PX` 仍不行）；
          ④ 已经冲不到需要的那点速度（`RUNUP_SPEED_MAX` 都不够）。
        """
        if getattr(self, '_runup', None) is not None:
            return False
        if getattr(self, '_runup_tried', 0) >= RUNUP_MAX_TRIES:
            return False
        try:
            to = QPoint(self.pos().x(), self.pos().y())
            dx = float(land.x()) - float(to.x())
            dy = float(land.y()) - float(to.y())
            dist = math.hypot(dx, dy)
            if dist < 1.0:
                return False
            ux, uy = dx / dist, dy / dist
            if abs(ux) < 0.2:
                # 近乎垂直的跳 —— 助跑一点用没有（用户："没有水平初速度就只能跳高"）
                return False
            # 需要多少速度 → 要退多远。从**静止**起算（退到点后人就停住了）
            _v_req = float(v_req or 0.0)
            if _v_req > RUNUP_SPEED_MAX + 1e-6:
                return False                  # 冲刺也够不着 ⇒ 物理上做不到
            # ★ 第165轮：助跑加速度乘本人「accel」倍率。
            #   `L = v²/(2a)` ⇒ a 越大，达到同一个 `_v_req` 需要的助跑距离越**短**
            #   （起跑灵活的人少退几步就够）。倍率 1.0 时与原来逐值相同。
            _acc = RUNUP_ACCEL * self._motion_eff()['accel']
            L = motion2d.runup_distance(_v_req, 0.0, _acc)
            L = max(float(RUNUP_MIN_PX), min(float(RUNUP_MAX_PX), L))

            # 起跑点要落在**同一楼层的可见区域**里（否则退出去就掉下去了）
            fm = getattr(self, 'floor_manager', None)
            cur_floor = getattr(self, 'current_floor', None)
            from_pt = None
            # ⚠️ 缩短下限只到 `RUNUP_MIN_PX`：再短就不是助跑（而且会掉进
            #    "到达阈值 30px 比助跑距离还长"的陷阱 ⇒ 根本没跑就判定到了）。
            #    真的放不下就**放弃助跑**（返回 False，交给求助），不要凑合。
            for _scale in (1.0, 0.75, 0.5):
                _L = max(float(RUNUP_MIN_PX), L * _scale)
                _p = QPoint(int(round(to.x() - ux * _L)),
                            int(round(to.y() - uy * _L)))
                if fm is None or cur_floor is None:
                    from_pt = _p
                    break
                try:
                    if fm.floor_visible_contains(cur_floor, _p):
                        from_pt = _p
                        break
                except Exception as e:                # noqa: BLE001
                    _log.debug("[助跑] 起跑点校验异常（当作可行）: %s", e)
                    from_pt = _p
                    break
            if from_pt is None:
                return False

            self._runup_tried = int(getattr(self, '_runup_tried', 0)) + 1
            self._runup = {
                'from': from_pt,
                'to': to,
                'args': (floor, edge, land),
                'leg': 'back',
                't0': time.time(),
            }
            self._runup_dashing = False
            self._runup_ready = False
            # 第一腿：退回起跑点（不冲刺，慢慢退就行 —— 冲刺是用来"冲"的）
            self.target_pos = from_pt
            self._subpixel_x = 0.0
            self._subpixel_y = 0.0
            self._no_progress_frames = 0
            self.is_moving = True
            self.idle_timer = 0
            _log.debug("[助跑] 安排：起跳点 (%d,%d) 需要 %.0fpx/s "
                       "⇒ 退到 (%d,%d)（%.0fpx）再冲",
                       to.x(), to.y(), _v_req,
                       from_pt.x(), from_pt.y(), math.hypot(from_pt.x() - to.x(),
                                                           from_pt.y() - to.y()))
            return True
        except Exception as e:                        # noqa: BLE001
            _log.debug("[助跑] 规划失败（放弃助跑）: %s", e)
            self._runup = None
            self._runup_dashing = False
            return False

    def _runup_on_arrive(self):
        """到达 `target_pos` 时调用。True = 助跑接手了（别再按"到达"收尾）。

        `back` 腿走完 ⇒ 换目标到起跳点并**开冲刺**；
        `dash` 腿走完 ⇒ 用**同一组参数**重放那次起跳（此刻实测速度已经上来了）。
        """
        _ru = getattr(self, '_runup', None)
        if _ru is None:
            return False
        if _ru.get('leg') == 'back':
            _ru['leg'] = 'dash'
            self._runup_dashing = True
            # 冲刺腿开始 ⇒ 从 0 重新记"这一趟跑出过的最高速度"
            self._runup_best_px_s = 0.0
            self.target_pos = QPoint(_ru['to'].x(), _ru['to'].y())
            self._subpixel_x = 0.0
            self._subpixel_y = 0.0
            self._no_progress_frames = 0
            self.is_moving = True
            self._log_runup_dash()
            return True
        # dash 腿：**必须真的跑到起跳点**才起跳。
        # 理由（探针 `R6` 守这条）：通用到达阈值是 `max(speed*3, 30)` = 30px，
        # 若在 30px 外就起跳，`jump_start_pos → land` 的 dx 会比规划时大 30px
        # ⇒ 需要的水平速度更高 —— 正好把助跑换来的那点速度吃掉，
        # 于是助跑"看似做了、结果还是跳不过去"（假阴性，最难查）。
        _to = _ru.get('to')
        _d = math.hypot(self.pos().x() - _to.x(), self.pos().y() - _to.y())
        if _d > float(RUNUP_FIRE_PX):
            self.target_pos = QPoint(_to.x(), _to.y())
            self.is_moving = True
            return True
        # dash 腿真的到了 ⇒ 起跳
        self._runup = None
        self._runup_dashing = False
        self.is_moving = False
        self._runup_ready = True          # 闸门据此把冲刺速度算进上限
        try:
            _args = _ru.get('args') or ()
            self._start_floor_jump(*_args)
        except Exception as e:                        # noqa: BLE001
            _log.debug("[助跑] 重跳异常（按失败处理）: %s", e)
        finally:
            self._runup_ready = False
        # ⚠️ 失败**不在这里**补一次 `_on_jump_rejected`：
        #    `_start_floor_jump` 内部已经调过了（它才是拒绝的唯一收口）。
        #    这里再补一次会让"求助"说两遍（`_runup_tried` 已达上限，
        #    所以补的那次不会又排一次助跑，但会重复触发语音）。
        return True

    def _log_runup_dash(self):
        """冲刺开始时的日志（单独抽出来，便于探针打桩计数）。"""
        _ru = getattr(self, '_runup', None) or {}
        _to = _ru.get('to')
        _log.debug("[助跑] 起跑完成，冲向起跳点 (%s,%s)，实测 %.0fpx/s",
                   getattr(_to, 'x', lambda: -1)(), getattr(_to, 'y', lambda: -1)(),
                   float(getattr(self, '_last_move_speed_px_s', 0.0) or 0.0))


    # ------------------------------------------------------------------
    # 「建楼」批次 B（第十八轮）：层高闸门 —— "自己走出来的换层必须靠跳/攀爬"
    # ------------------------------------------------------------------
    # 用户口径见 main.py 头部 CLIMB_* 常量那一段。这里只放三块零件：
    #   · _climb_hdir              —— 往哪边让开（决定"预留水平距离"的方向）
    #   · _climb_probe_landing     —— 候选落点吸附进可见区域并校验
    #   · _climb_landing           —— 定落点 + 定爬向
    #   · _start_climb_transition  —— 真的起跳；返回 False = 够不着（调用方兜底）
    # 选择"跳还是爬"不在这里，而在 start_jump（它同时看得到起跳层与目标层，
    # 两条入口共用一份判据，见那里 `_jump_kind_for_span`）。
    def _climb_hdir(self, fm, target_floor):
        """让开的方向：优先沿用宠物当前朝向（走路的延续），否则按目标层的几何。"""
        prev = getattr(self, 'previous_direction', None)
        if prev in ('left', 'right'):
            return 1 if prev == 'right' else -1
        try:
            t_rect = (target_floor or {}).get('rect')
            if t_rect is not None and t_rect.center().x() >= self.pos().x():
                return 1
            if t_rect is not None:
                return -1
        except Exception as e:
            _log.debug("攀爬方向判定失败（默认向右）: %s", e)
        return 1

    def _climb_probe_landing(self, fm, target_floor, probe, cur):
        """把候选落点吸附进目标层的**可见区域**并校验"够不够得着"。

        要求原文："它只能跳到这个浏览器窗口没被其他东西挡住的那部分边缘上。"
        返回 None = 这次候选不成立（看不见 / 被推得太远）。
        """
        try:
            land = fm.nearest_visible_point(target_floor, probe)
            if land is None:
                land = fm.nearest_visible_point(target_floor, cur)
        except Exception as e:
            _log.debug("落点吸附失败（放弃本次衔接）: %s", e)
            return None
        if land is None:
            return None
        try:
            if not fm.floor_visible_contains(target_floor, land):
                return None
        except Exception as e:
            _log.debug("可见区域校验失败（放弃本次衔接）: %s", e)
            return None
        if (abs(land.x() - cur.x()) > CLIMB_LANDING_MAX_TRAVEL
                or abs(land.y() - cur.y()) > CLIMB_LANDING_MAX_TRAVEL):
            return None
        return land

    def _climb_landing(self, fm, target_floor):
        """定落点 + 定爬向。返回 (落点, 方向) 或 (None, None)。

        为什么要"先让开再吸附"（用户第十八轮）：
          "要预留一定距离哦，别看着和垂直起跳一样" —— 直接取正上方/正下方会让
          衔接看着像垂直弹跳；先在水平方向让开 `CLIMB_HORIZONTAL_RUN` 再吸附进可见
          区域，观感就是"斜着爬/跳过去"。吸附有可能把位移吃掉（目标层可见区域刚好
          在那一侧很窄），所以两个方向各试一次，取"位移更大"的那个。
        """
        cur = self.pos()
        primary = self._climb_hdir(fm, target_floor)
        best = None
        for hdir in (primary, -primary):
            probe = QPoint(cur.x() + hdir * CLIMB_HORIZONTAL_RUN, cur.y())
            land = self._climb_probe_landing(fm, target_floor, probe, cur)
            if land is None:
                continue
            dx = abs(land.x() - cur.x())
            key = (dx >= CLIMB_MIN_RESERVE, dx)      # 先要"留够距离"，其次越大越好
            if best is None or key > best[0]:
                best = (key, land)
        if best is None:
            return None, None
        land = best[1]
        return land, _jump_hdir_for(cur, land)

    def _start_climb_transition(self, old_floor, new_floor):
        """层高闸门：把"宠物自己走出来"的高低变换交给跳/攀爬衔接。
        True = 已接手（已经起跳，或**已排上助跑**）。

        用户口径："走进更低的楼层也是一样，反正只要是楼层高低变换就要通过跳来衔接，
        注意，下楼的时候别用掉落，也用跳"—— 所以上下行都走这里，**不走** `start_falling`。

        返回 False = 目标楼板够不着，**而且助跑也排不上**（吸附后被推得太远 / 不可见 /
        垂直跳 / 冲断腿也够不着）→ 由调用方兜底：
        · 上楼够不着 → 保持原楼层（"静默提升"是复检缺口 G3 本身，不能留着当兜底）；
        · 下楼够不着 → 服从重力（要求⑭："脚下没东西了就该直直掉下去"）。
        ★ 第164轮补：闸门拒绝"太远"时会先排助跑（`_try_runup`），这时本函数返回
          **True**（已接手），调用方据此不要走下楼的坠落兜底 —— 人正要退后助跑，
          当场判他"脚下没东西了"就把他扔下去了。

        ---- 为什么**不**把"跨度高"拆成逐层小跳（勿回退，第十八轮实测推理）----
        用户还说过"他也不能一次性跳上跨度很高的楼层……只能相邻"。直觉做法是把一次
        跨层拆成"先跳到隔壁那层、再跳下一层"。**在这套几何下这样做会卡死**：
        楼层名次就是 z 序，宠物之所以会被判到第 N 层，正因为它的位置落在**最前面**
        那块楼板的可见区域里 —— 而那正是"后面的第 N-1、N-2 层被它挡住"的地方，
        中间层在这个位置上**没有可见区域**。于是"逐层"的第一步就会吸附失败
        （`_climb_probe_landing` 的 `floor_visible_contains` 过不去）→ 每一步都
        返回 False → 宠物永远上不去，"静默提升"没了、换成"进不去窗口"，
        比原来更糟。所以这里对跨越采用：**换素材不换落点**
        —— 跨度 > 一层时用 `climb_*` 攀爬动画（`start_jump` 按跨度单点决定），
        落点仍取目标层的可见区域，并用 `CLIMB_LANDING_MAX_TRAVEL` 卡住位移上限，
        从观感上就是"爬上去"而不是"一步蹦到顶层"。
        如果以后要真做逐层攀爬，先解决"中间层被遮挡时怎么落脚"，再动这里。
        """
        fm = getattr(self, 'floor_manager', None)
        if fm is None:
            return False
        land, direction = self._climb_landing(fm, new_floor)
        if land is None:
            return False
        span = ((new_floor.get('platform_height', 0) or 0)
                - (old_floor.get('platform_height', 0) or 0))
        # 起跳：沿用第十/十四轮的楼层跳跃链路（目标楼层 + 由可见区域给出的落点）。
        # "跳还是爬"由 start_jump 按跨度单点决定（它同时看得到起跳层与目标层）。
        _ok = self._start_floor_jump(new_floor, 'bottom' if span > 0 else 'top',
                                     land)
        if not _ok:
            # ★ 第164轮：闸门拒绝（太高/太远）⇒ 交给调用方兜底：
            #   上楼保持原楼层、下楼服从重力。**不许**在这里"静默提升"。
            #   ⚠️ 但"拒绝"≠"放弃"：够不着（太远）时 `_on_jump_rejected` 已经
            #   **排上了助跑**（`_runup` 非空）。这时必须把"已接手"报给调用方，
            #   否则调用方会按"够不着"的兜底把这次助跑**当场作废** ——
            #   下楼那条更狠，会直接开始坠落（人还没跑起来就掉下去了）。
            if getattr(self, '_runup', None) is not None:
                _log.debug("层高闸门：%s → %s 够不着，已排助跑（落点 %s）",
                           old_floor.get('platform_height'),
                           new_floor.get('platform_height'), land)
                return True
            return False
        _log.debug("层高闸门：%s → %s（跨度 %s，%s，爬向 %s，落点 %s）",
                   old_floor.get('platform_height'), new_floor.get('platform_height'),
                   span, _jump_kind_for_span(span), direction, land)
        return True

    def _climb_approach_tick(self, ux, uy, distance):
        """★★★ 第234轮（用户 2026-12-28 `跳跃要求`）：**走到高层窗口边缘（预留出跳跃距离）再跳**。

        用户原话：「要走到高层窗口边缘（预留出跳跃距离）然后跳，如果低层窗口的范围不够
        他走过去，那就停在低层窗口的边缘跳」。

        判据只有一条（每拍问一次，放在位移之前）：**再往前 `CLIMB_HORIZONTAL_RUN`
        （90px，既有「预留」口径）是什么楼层？**
          · 还是脚下这层 ⇒ 还没走到起跳点，继续走；
          · 换了一层（更高/更低都算）⇒ **这里就是起跳点**：就地起跳，落点由
            `_climb_landing` 按"当前点 + 90px"吸附进目标层的可见区域（= 目标边缘）。
        两种情形于是自然分开：
          · 低层窗口够宽 ⇒ 他**走到**离换层边界 90px 的点再跳（"预留出跳跃距离"）；
          · 低层窗口太窄 / 已经贴着边 ⇒ 90px 外早就是别的楼层 ⇒ 在**低层窗口边缘**
            直接跳（"停在低层窗口的边缘跳"）。
        太远（> 3 个文件夹宽度 = 225px）不在这里判 —— `_jump_reach_ok` 的
        `too_far_hard` 是唯一判据（一处判据，不许两处算）。

        为什么挂在**每一拍**而不是 `check_window_movement`（2s 节拍）：等那个节拍他早就
        跨过边界了（2s 能走 100~400px），"预留"就无从谈起；那个节拍仍留着当兜底
        （走到半路被挪走 / 本函数被闸门拒了以后真的跨了过去）。

        返回 True = 本拍已经起跳（调用方**不要再**走这一拍的位移）。
        """
        if getattr(self, 'is_jumping', False) or getattr(self, 'is_falling', False):
            return False
        if getattr(self, 'is_gravity_falling', False):
            return False
        if getattr(self, '_spell_stage', None) is not None:
            return False
        if getattr(self, '_hide_stage', None) in ('moving_to_center', 'moving_to_folder'):
            return False
        if getattr(self, 'game_state', {}).get('is_playing'):
            return False
        if getattr(self, '_is_being_dragged', False):
            return False
        if getattr(self, '_runup', None) is not None:
            return False
        try:
            if float(distance or 0.0) <= float(CLIMB_HORIZONTAL_RUN):
                return False
        except (TypeError, ValueError):
            return False
        fm = getattr(self, 'floor_manager', None)
        if fm is None:
            return False
        cur_floor = getattr(self, 'current_floor', None) or getattr(fm, 'desktop_floor', None)
        if cur_floor is None:
            return False
        try:
            _now = float(time.time())
        except Exception:                             # noqa: BLE001
            _now = 0.0
        try:
            if _now - float(getattr(self, '_climb_approach_t', 0.0) or 0.0) < float(CLIMB_APPROACH_RETRY_S):
                return False
        except (TypeError, ValueError):
            pass
        try:
            _pos = self.pos()
            _ahead = QPoint(int(round(_pos.x() + ux * CLIMB_HORIZONTAL_RUN)),
                            int(round(_pos.y() + uy * CLIMB_HORIZONTAL_RUN)))
            ahead_floor = fm.get_current_floor(_ahead)
        except Exception as e:                        # noqa: BLE001
            _log.debug("[起跳点] 前探异常（本拍不起跳）: %s", e)
            return False
        if ahead_floor is None:
            return False
        if self._floor_identity_key(ahead_floor) == self._floor_identity_key(cur_floor):
            return False
        # 朝向对齐：`_climb_hdir` 读 `previous_direction`（"走路方向的延续"），
        # 这一步真正在走的方向才是它该有的值。
        try:
            if abs(ux) >= 0.2:
                self.previous_direction = 'right' if ux > 0 else 'left'
        except Exception as e:                        # noqa: BLE001
            _log.debug("[起跳点] 朝向对齐异常（已忽略）: %s", e)
        self._climb_approach_t = _now
        try:
            _ok = bool(self._start_climb_transition(cur_floor, ahead_floor))
        except Exception as e:                        # noqa: BLE001
            _log.debug("[起跳点] 衔接异常（按没接上处理）: %s", e)
            _ok = False
        if not _ok:
            return False
        _log.debug("[起跳点] 换层边界前 %dpx：(%d,%d) → (%d,%d) ⇒ 就地起跳",
                   int(CLIMB_HORIZONTAL_RUN), _pos.x(), _pos.y(), _ahead.x(), _ahead.y())
        return True

    def check_nearby_windows(self, current_pos):
        # 检查附近的窗口，判断是否需要跳跃
        # 如果已经在跳跃中，不再检测跳跃
        if self.is_jumping:
            return
        
        # ===== 关键过程保护：施法 / 躲猫猫 中 跳过窗口跳跃检测 =====
        if getattr(self, '_spell_stage', None) is not None:
            return
        if getattr(self, 'game_state', {}).get('is_playing'):
            return
        
        # 检查跳跃疲劳
        current_time = time.time()
        
        # 检查是否需要休息
        if self.needs_rest:
            # 检查休息是否完成
            if current_time - self.last_jump_time > self.rest_duration:
                # 休息完成，重置跳跃状态
                self.needs_rest = False
                self.jump_count = 0
                self.resting_time = 0
            else:
                # 继续休息
                return
        
        # 增加跳跃冷却时间，从默认的跳跃冷却时间基础上增加1秒
        jump_cooldown = max(self.jump_cooldown, 1.5)
        
        # 检查是否在跳跃冷却期
        if current_time - self.last_jump_time < jump_cooldown:
            return

        # ===== 建楼：跳跃决策**只**由楼层系统回答 =====
        # 判据全部来自 floor_manager：可见区域（"只能跳到没被挡住的那部分边缘"）
        # ＋ 相邻下层（"向下必须先到2楼"）。
        # 第十五轮：原来这里下面是**两条**路 —— 楼层不可用时回落到"裸窗口矩形 +
        # 10~30px 贴边"的老启发式。那条路是第十三轮口径错误的旧路（会跳到被挡住的部分、
        # 站在窗口上时把目标直接声明成桌面 = 穿透），已整体删除。
        # 现在只有一条路：**没有楼层 = 没有可跳的楼板**（floors 空 ⟺ 一个可见窗口都没有），
        # 直接返回。旧启发式在"无楼层"时本来也无对象可枚举，删掉不改变行为。
        ralsei_rect = QRect(current_pos.x(), current_pos.y(), self.width(), self.height())
        fm = self._floors_for_jump()
        if fm is None:
            return
        cur_floor = getattr(self, 'current_floor', None) or fm.desktop_floor
        plan = self._nearest_floor_jump(fm, cur_floor, ralsei_rect)
        if plan is not None:
            # ★★★ 第234轮（用户 2026-12-28 `跳跃要求`）：他这一趟**正朝**那块楼板
            #   走过去 ⇒ 让「走到边缘（预留 90px）再跳」接手（`_climb_approach_tick`
            #   每拍都在探），这里**不抢跑** —— 否则 2 秒节拍有时会让他从
            #   150~200px 外直接起跳：既没走到边缘、也没留出那 90px。
            #   擦边路过（线段不进那块楼板的可见区域）仍旧照跳 —— 那是「主动跳上去」。
            if _climb_walk_will_reach(self, plan[0]):
                return
            self._start_floor_jump(*plan)

    def _footstep_tick(self, now=None):
        """★★★ 第235轮（用户 2026-12-28「声音就用原作那样的」）：走路**脚步 SE**。

        `footstep.wav` = 原作 `snd_step1_L.wav`（第232轮已放上盘），但 `play_footstep()`
        全仓**零调用** ⇒ 一直是静默的。这里按**节拍**接线：

          · 只在**真的在走**时出声：`is_moving` 且当前动画是 `walk_*` / `run_*`；
          · 跳跃 / 坠落 / 施法 / 拖拽 / 站着 ⇒ 不响（并清掉节拍，下次起步立刻响）；
          · 走一步 `FOOTSTEP_INTERVAL_S`（0.36s），跑起来步子更密（×0.7）。

        返回 True = 这一拍播了一声。
        """
        try:
            _now = float(time.time() if now is None else now)
        except (TypeError, ValueError):
            return False
        _idle = (not getattr(self, 'is_moving', False)
                 or getattr(self, 'is_jumping', False)
                 or getattr(self, 'is_falling', False)
                 or getattr(self, 'is_gravity_falling', False)
                 or getattr(self, '_is_being_dragged', False)
                 or getattr(self, '_spell_stage', None) is not None)
        if _idle:
            self._last_footstep_t = 0.0
            return False
        _anim = str(getattr(self, 'current_animation', '') or '')
        if not (_anim.startswith('walk_') or _anim.startswith('run_')):
            self._last_footstep_t = 0.0
            return False
        _gap = float(FOOTSTEP_INTERVAL_S) * (0.7 if _anim.startswith('run_') else 1.0)
        _t0 = float(getattr(self, '_last_footstep_t', 0.0) or 0.0)
        if _t0 and (_now - _t0) < _gap:
            return False
        self._last_footstep_t = _now
        try:
            self.sound_manager.play_footstep()
        except Exception as e:                        # noqa: BLE001
            _log.debug("脚步音效未能播放: %s", e)
        return True

    def start_jump(self, target_window, window_edge, target_floor=None, target_pos=None):
        """开始跳跃。

        参数（第十四轮新增后两个）：
          · `target_window` —— 目标**窗口**（裸 dict，沿用历史调用）；跳桌面传 None。
          · `window_edge`   —— 进入目标楼板的那条边（"bottom"/"left"/"right"/"top"/
                               "down"/"up"），只影响落点启发式与日志。
          · `target_floor`  —— **目标楼层**（floor_manager 的权威对象）。给了就用它，
                               不再从裸窗口反查；这是"唯一真源"要求下的正路。
          · `target_pos`    —— **落点**（已经由调用方按可见区域选定）。给了就用它，
                               跳过下面那套"从裸窗口矩形推落点"的启发式。
        """
        # 开始跳跃
        self.is_jumping = True
        self.jump_start_time = time.time()
        self.jump_start_pos = self.pos()
        self.jump_target_window = target_window
        # ★ 第235轮：起跳音效挪到**闸门之后**（见 `_jump_reach_ok` 那一段）——
        #   被拒的这一跳什么都没发生，不该先响一声。这里只留注释，不再提前播。
        
        # 记录跳跃开始时的空间坐标
        self.jump_start_spatial = self.spatial_pos.copy()
        
        # 添加跳跃日志，记录起跳坐标和目标窗口
        start_pos_str = f"({self.jump_start_pos.x()}, {self.jump_start_pos.y()})"
        start_on_window = "窗口上" if self.current_window else "桌面上"
        target_info = f"窗口[{target_window['title'] if target_window else '桌面'}]"
        _log.debug(f"起跳: {start_pos_str}, 位置: {start_on_window}, 目标: {target_info}")
        
        # 计算目标平台的Z坐标
        self.jump_target_z = 0
        if target_floor is not None:
            # 楼层系统给出的目标：唯一权威编号（有效楼层名次，最前=最高）
            self.jump_target_z = target_floor.get('platform_height', 0)
        elif target_window:
            # 跳上窗口：用**楼层**的 platform_height 作为目标Z坐标。
            # 修复（第十三轮）：原来读的是裸窗口 dict 的 platform_height —— 那是
            # desktop_interaction 里的第二套编号口径（与 floor_manager 方向相反），
            # 已删除以免两套编号打架；现在唯一权威是楼层（有效楼层名次，最前=最高）。
            _tf = self.floor_manager.get_floor_by_window(target_window['hwnd'])
            self.jump_target_z = _tf['platform_height'] if _tf else 0
        else:
            # 跳到桌面，Z坐标为0
            self.jump_target_z = 0
        
        # 计算跳跃的Z轴高度差
        self.jump_z_diff = self.jump_target_z - self.jump_start_spatial['z']
        
        # 设置目标楼层，用于跳跃过程中的穿透检查
        self.jump_target_floor = None
        if target_floor is not None:
            self.jump_target_floor = target_floor
        elif target_window:
            # 查找目标窗口对应的楼层
            self.jump_target_floor = self.floor_manager.get_floor_by_window(target_window['hwnd'])
        else:
            # 跳到桌面，目标楼层为桌面
            self.jump_target_floor = self.floor_manager.desktop_floor

        # ===== 「建楼」批次 B（第十八轮）：按**跨度**选衔接动画 =====
        # 用户口径："在楼层跨度较低的时候跳，跨度高的时候爬"。
        # 判据只写这一处：本方法同时看得到"起跳前站在哪层"与"要跳到哪层"，而两个入口
        # （`_start_climb_transition` 的层高闸门 / `check_nearby_windows` 的贴边起跳）
        # 都会走到这里 —— 各写一份必然漂移（本项目反复踩的双真源坑）。
        # 用**模块级**函数而不是类方法：历史回归套件用轻量桩驱动 `RalseiPet.start_jump`，
        # 桩上不该再多一个要补转发的方法（第十七轮实测过这个坑）。
        self._jump_anim_override = None
        # ★ 第237轮：新的一跳 ⇒ 飞行途中的 z 序换层标记作废（每跳各算一次）
        self._jump_z_applied = None
        try:
            _cur_floor = getattr(self, 'current_floor', None)
            _tgt_floor = getattr(self, 'jump_target_floor', None)
            if _cur_floor is not None and _tgt_floor is not None:
                _span = ((_tgt_floor.get('platform_height', 0) or 0)
                         - (_cur_floor.get('platform_height', 0) or 0))
                if _jump_kind_for_span(_span) == 'climb':
                    # 跨度大 → 用攀爬素材（没有素材时 _climb_animation_name 返回 None，
                    # 自动回落下面的 jump 家族，不会切到不存在的动画）
                    self._jump_anim_override = _climb_animation_name(
                        self, _jump_hdir_for(self.jump_start_pos, target_pos))
        except Exception as e:
            _log.debug("跳跃动画选型失败（按 jump 家族处理）: %s", e)

        # 开始跳跃准备阶段
        self.jump_phase = "ready"
        # ★ 第235轮：动画切换 / 冷却 / 跳跃计数 全部挪到**闸门之后**（见下）——
        #   闸门拒绝的那一跳什么都没发生，不该先切 jump_ball、先吃冷却、先记一次数。
        
        # 计算跳跃目标位置，确保准确跳上窗口或桌面，避免在空中
        if target_pos is not None:
            # 落点已由调用方按**目标楼层的可见区域**选定（建楼要求：只能跳到
            # 没被挡住的那部分边缘）。这里只做屏幕夹紧，绝不重新按裸窗口矩形推落点 ——
            # 那正是会落到"看不见的地板"上的老路。
            target_x, target_y = self._clamp_pos_to_desktop(target_pos.x(), target_pos.y())
        elif target_window:
            window_rect = QRect(target_window['x'], target_window['y'], target_window['width'], target_window['height'])
            
            # 计算跳跃方向和距离，确保Ralsei被放置在窗口的内容区域
            title_bar_height = 30  # 估计的窗口标题栏高度，确保Ralsei被放置在内容区域
            
            if window_edge == "bottom":
                # 从下方跳上窗口顶部
                target_x = window_rect.center().x() - self.width() // 2
                # 确保x坐标在窗口范围内
                target_x = max(window_rect.left() + 20, min(window_rect.right() - self.width() - 20, target_x))
                # 确保y坐标在窗口内容区域，考虑标题栏高度
                target_y = window_rect.top() + title_bar_height + 10
            elif window_edge == "left":
                # 从左侧跳上窗口左侧
                target_y = window_rect.center().y() - self.height() // 2
                # 确保y坐标在窗口内容区域，考虑标题栏高度
                target_y = max(window_rect.top() + title_bar_height + 20, min(window_rect.bottom() - self.height() - 20, target_y))
                target_x = window_rect.left() + 10
            elif window_edge == "right":
                # 从右侧跳上窗口右侧
                target_y = window_rect.center().y() - self.height() // 2
                # 确保y坐标在窗口内容区域，考虑标题栏高度
                target_y = max(window_rect.top() + title_bar_height + 20, min(window_rect.bottom() - self.height() - 20, target_y))
                target_x = window_rect.right() - self.width() - 10
            elif window_edge == "top":
                # 从上方跳上窗口底部
                target_x = window_rect.center().x() - self.width() // 2
                # 确保x坐标在窗口范围内
                target_x = max(window_rect.left() + 20, min(window_rect.right() - self.width() - 20, target_x))
                target_y = window_rect.bottom() - self.height() - 10
            else:
                # 默认情况：直接跳上窗口中心附近
                target_x = window_rect.center().x() - self.width() // 2
                # 确保x坐标在窗口范围内
                target_x = max(window_rect.left() + 20, min(window_rect.right() - self.width() - 20, target_x))
                # 确保y坐标在窗口内容区域，考虑标题栏高度
                target_y = window_rect.center().y() - self.height() // 2 + title_bar_height
                target_y = max(window_rect.top() + title_bar_height + 20, min(window_rect.bottom() - self.height() - 20, target_y))
        else:
            # 跳到桌面，计算目标位置
            # 瞬移防治：着陆点按"Ralsei 所在的那块屏"算，避免副屏上被拉回主屏坐标
            desktop_edge = window_edge
            screen_geometry = self._current_screen_rect()
            _sg_left = screen_geometry.x() + 20
            _sg_right = screen_geometry.x() + screen_geometry.width() - self.width() - 20

            # 从窗口边缘跳到桌面，计算合适的着陆位置
            # 修复：check_nearby_windows 对"窗口顶部边缘"设置 jump_desktop_edge="up"，
            # 这里原来只匹配 "top"，导致从窗口顶跳回桌面落入 else 直接瞬移到屏幕底部。
            if desktop_edge in ("top", "up"):
                # 从窗口顶部跳到桌面下方
                target_x = self.jump_start_pos.x()
                # 确保x坐标在屏幕范围内
                target_x = max(_sg_left, min(_sg_right, target_x))
                target_y = self.jump_start_pos.y() + 50  # 从窗口顶部往下跳50像素，减少瞬移效果
            elif desktop_edge == "left" or desktop_edge == "right":
                # 从窗口侧面跳到桌面
                target_x = self.jump_start_pos.x()
                target_y = self.jump_start_pos.y()
            elif desktop_edge == "down":
                # 修复：从窗口底边跳回桌面——原代码把 "down" 落入 else 算到屏幕最底部，
                # 造成"在窗口底边起跳却落到屏幕底"的跨屏远跳。这里落在窗口下方一小段。
                target_x = self.jump_start_pos.x()
                target_x = max(_sg_left, min(_sg_right, target_x))
                target_y = self.jump_start_pos.y() + 50
            else:
                # 默认情况：从窗口下方跳到桌面
                target_x = self.jump_start_pos.x()
                target_y = screen_geometry.y() + screen_geometry.height() - self.height() - 20  # 桌面底部上方

        # 确保目标位置在屏幕范围内（虚拟桌面坐标系）
        target_x, target_y = self._clamp_pos_to_desktop(target_x, target_y)
        
        # 更新跳跃目标位置
        self.jump_target_pos = QPoint(target_x, target_y)

        # ★★★ 第233轮（`跳跃要求`）：「一定是面向要跳的目标窗口」
        #   朝向 = 目标相对起跳点的水平方向（横向为主）；垂直跳（dx == 0）不动朝向。
        try:
            _jdx = self.jump_target_pos.x() - self.jump_start_pos.x()
            if _jdx > 0:
                self.current_direction = 'right'
            elif _jdx < 0:
                self.current_direction = 'left'
        except Exception as e:
            _log.debug("起跳朝向设置异常（已忽略）: %s", e)

        # ★★★ 第164轮：**起跳闸门** —— 够不着就不许跳。
        #   以前这里（其实是一进函数就）无条件置 `is_jumping = True`，
        #   于是"跳不上也硬跳"：目标再高、再远都会被 `vy0` 公式自适应地飞过去
        #   ⇒ 等于既没有层高、也没有跳远极限（用户："不可能跳无限高"）。
        #   现在先算一次可达性；不通过就**回滚起跳状态**并返回 False，
        #   由调用方决定"换候选 / 分段 / 说一句求助"。
        # ★★★ 用 `getattr` 兜底，**不要**直接 `self._jump_reach_ok()`：
        #   本项目的老回归桩（`PetStub` / `MoveStub` 等）只代理了当年存在的方法，
        #   新增的链上方法它们没有 ⇒ 直接调会 `AttributeError` 把整套打崩
        #   （第156轮已栽过一次，这是第 4 次同款）。取不到就**按放行处理**，
        #   桩的行为与改动前完全一致（闸门本身由 `probe164_gate` 独立验证）。
        _gate = getattr(self, '_jump_reach_ok', None)
        if _gate is not None and not _gate():
            self.is_jumping = False
            self._jump_anim_override = None
            _rej = getattr(self, '_jump_reject', None) or ('unknown', None, None)
            _log.debug("起跳被闸门拒绝：%s（实得 %s，上限 %s）", *_rej)
            return False

        # ★★★ 第235轮（楼诊断 · 低「闸门拒绝前已切动画 / 吃冷却 / 计数」）：
        #   闸门**放行之后**才落这些副作用 —— 被拒的这一跳 = 什么都没发生：
        #   不响 `jump.wav`、不切 `jump_ball`、不吃冷却（`last_jump_time`）、不记一次跳跃数。
        #   原先它们全排在闸门之前：跳不上去时他会先摆出起跳姿势、白响一声、
        #   还白白把冷却顶掉（下一次真跳要等）。
        # 起跳音效 `jump.wav`（= 原作 `snd_jump_bc.wav`，第232轮接线）。
        try:
            self.sound_manager.play_jump()
        except Exception:
            pass
        # 强制切换到跳跃动画（跨度大时用攀爬素材替代）
        # 第三十四轮（用户口径）："跳跃这种动画统一用 jump_ball 代替，只有摔下去的时候
        # 用原来的" —— 起跳准备帧也从 `jump_ready` 改为 `jump_ball`，让整个跳跃过程
        # 只有一种素材（此前 ready 帧是 jump_ready、jumping 帧是 jump，两段不一致）。
        # 攀爬素材（`_jump_anim_override`）不受影响：那是"跨度大"这条独立机制的选型。
        self.change_animation(self._jump_anim_override or "jump_ball", force=True)
        # 更新跳跃时间
        self.last_jump_time = time.time()
        # 调整跳跃次数和休息逻辑
        # 当返回较低平台时，减少跳跃次数计数
        # 修复（第十四轮）：原来用裸窗口的 z_order 比大小，而"两个都是 None
        # （从桌面跳到桌面）"或"裸 dict 口径与楼层口径不一致"时会算错方向。
        # 改以**楼层编号**判方向（唯一真源），没有楼层可比时退回旧的 z_order 判据。
        _cur_floor = getattr(self, 'current_floor', None)
        if target_floor is not None and _cur_floor is not None:
            if target_floor.get('platform_height', 0) < _cur_floor.get('platform_height', 0):
                self.jump_count = max(0, self.jump_count - 1)   # 往下走，减计数
            else:
                self.jump_count += 1                            # 往上走，加计数
        elif self.current_window and target_window:
            if target_window['z_order'] < self.current_window['z_order']:
                # 返回较低平台，减少跳跃次数
                self.jump_count = max(0, self.jump_count - 1)
            else:
                # 跳上更高平台，增加跳跃次数
                self.jump_count += 1
        else:
            # 从平台跳到桌面或从桌面跳到平台，增加跳跃次数
            self.jump_count += 1
        # 确保跳跃次数不会超过最大值
        self.jump_count = min(self.jump_count, self.max_jumps)
        # 检查是否需要休息
        if self.jump_count >= self.max_jumps:
            self.needs_rest = True
        else:
            # 如果跳跃次数减少到阈值以下，取消休息需求
            self.needs_rest = False

        # ★★★ 第166轮（D1 修复）：**起跳瞬间锁存速度**。
        #   旧的 `handle_jump` 写的是 `vx = delta_x / jump_duration` ——
        #   横向速度由**目标位置反推**，于是"站着不动也能横移"，这正是 D1：
        #   距离成了输入，物理上不可能（`motion2d` 推论1：`v=0 ⇒ 位移=0`）。
        #   现在速度在**起跳这一刻**定死，之后飞行中只按 `x = x0 + vx0·t` 推进，
        #   落点由它**算出来**；`handle_jump` 只读不问。
        #   取值口径全在 `_lock_jump_velocity` 里（单一真源），这里只负责落位。
        # ★ 用 `getattr` 兜底：本项目老回归桩只代理当年存在的方法，
        #   新增的链上方法它们没有（第156轮栽过一次，这是同款防法）。
        _locker = getattr(self, '_lock_jump_velocity', None)
        if _locker is not None:
            self._jump_vx0, self._jump_vy0, self._jump_dur0 = _locker()
        else:
            self._jump_vx0 = None
            self._jump_vy0 = None
            self._jump_dur0 = None
        return True

    def _lock_jump_velocity(self):
        u"""起跳瞬间定死这一跳的弹道初速度 → `(vx0, vy0, T)`；失败给 `(None, None, None)`。

        两档口径（用户第166轮裁定「近跳豁免助跑」）
        ------------------------------------------
        · **助跑起跳**（`_runup_ready`）⇒ 用**实测峰值速度**：真跑出来多少就多少。
          助跑距离本来就是 `L = v_need²/(2a)` 反算的 ⇒ 冲到起跳点时末速
          `sqrt(2aL) == v_need`，于是落点差≈0，`JUMP_SNAP_PX` 兜浮点/峰值差。
          若实测比需要的快（还在冲刺、没进减速档）⇒ 就**冲过头**，
          那是真物理，**不**在这里偷偷削回 `v_need`（削回去又变成"距离当输入"）。
        · **近跳豁免**（未助跑）⇒ 沿用 `v_need = |dx|/T`：闸门已经保证
          `v_need ≤ _max_run_px_s()`（他的走路/配置上限）⇒ 这一段与改动前**逐值相同**，
          动作节奏零变化（用户口径：近跳不强制助跑）。

        `vx0` 带符号（与屏幕 X 一致）；`dx == 0` 时**恒为 0**（`motion2d` 推论1：
        原地起跳绝不横移）。`T` 与 `vy0` 同一时刻定 → 落地 `x = x0 + vx0·T` 才是自洽的。
        """
        try:
            _T0 = float(getattr(self, 'jump_duration', 0) or 0) or 1.0
            _g0 = float(getattr(self, 'gravity', 500.0) or 500.0)
            _dx0 = float(self.jump_target_pos.x() - self.jump_start_pos.x())
            _dy0 = float(self.jump_target_pos.y() - self.jump_start_pos.y())
            _v_need = abs(_dx0) / _T0
            _meas = max(float(getattr(self, '_last_move_speed_px_s', 0.0) or 0.0),
                        float(getattr(self, '_runup_best_px_s', 0.0) or 0.0))
            if getattr(self, '_runup_ready', False) and _meas > 0.0:
                try:
                    _cap0 = float(RUNUP_SPEED_MAX) * float(self._motion_eff()['run'])
                except Exception:                     # noqa: BLE001
                    _cap0 = float(RUNUP_SPEED_MAX)
                _v_lock = min(_meas, _cap0)           # 真跑出来的速度
            else:
                _v_lock = _v_need                     # 近跳豁免：与改动前逐值相同
            _vx0 = ((1.0 if _dx0 >= 0 else -1.0) * _v_lock) if abs(_dx0) > 0 else 0.0
            _vy0 = (_dy0 - 0.5 * _g0 * _T0 * _T0) / _T0
            return _vx0, _vy0, _T0
        except Exception as e:                        # noqa: BLE001
            # 锁存失败 ⇒ 全给 None，`handle_jump` 退回旧的"按目标反推"分支
            # （宁可回到改动前的行为，也不要带着半截状态飞出去）
            _log.debug("[起跳] 速度锁存失败（退回旧口径）: %s", e)
            return None, None, None

    def start_falling(self, fall_velocity=0, is_thrown=False, reason=None):
        # 开始重力掉落，实现"建楼"要求：没有支撑，就必须往下掉
        # ===== 关键过程保护：施法 / 躲猫猫 / 拖拽中，跳过重力掉落 =====
        if getattr(self, '_spell_stage', None) is not None:
            return
        if getattr(self, 'game_state', {}).get('is_playing'):
            return
        if getattr(self, '_is_being_dragged', False) or getattr(self, 'is_jumping', False):
            return
        self.is_gravity_falling = True
        self.fall_speed = 0.0  # 初始掉落速度为0
        self.fall_start_pos = self.pos()
        # 修复（状态互斥）：见 start_fall 注释——两种坠落状态同时为真会让
        # handle_fall 的分阶段流程被 handle_gravity_fall 顶掉，宠物卡在动画里。
        self.is_falling = False
        self.is_splat = False
        self._fall_velocity = fall_velocity  # 记录摔落时的速度（用于判断是否甩飞）
        # 第十四轮：记录这次坠落的**起因**。建楼要求第36行：
        #   "摔到桌面上的动画用的还是咱之前那个，但如果是我的行为导致他摔到桌面上的
        #     那就用生气的那个，这两个动画持续至少5s。"
        # 只有"用户把脚下的楼板抽走/关掉窗口"才算用户行为（reason='floor_removed'）；
        # 自己走到边缘掉下去、跳跃被判穿透，都算自己的问题，走常规动画。
        self._fall_reason = reason
        # ★ 第98轮：清掉上一次坠落的"偏俯视落点"，本次由 handle_gravity_fall 重算。
        #   （`_FALL_VELOCITY_ATTRS` 只在**正常落地**时清；被接住/异常路径不一定走到，
        #    所以入口这里再兜一次，与 `start_falling` 里 `is_falling=False` 同一条纪律。）
        for _a in ('_fall_land_y', '_fall_land_floor'):
            if hasattr(self, _a):
                delattr(self, _a)
        # 批次 B（第十八轮）：记下"从多高掉下来的"。落地时 `_should_splat_on_landing`
        # 用它算落差 —— 用户口径："摔扁只在**层数比较高**且掉下来而非主动下来时触发"。
        try:
            self._fall_from_height = int(
                (getattr(self, 'current_floor', None) or {}).get('platform_height', 0) or 0)
        except Exception:
            self._fall_from_height = 0
        # 第十六轮复检：这里原来写的是 `max_fall_duration` —— 那是**死参数**：全项目
        # 只有 handle_fall 读它，而本函数把 `is_falling` 置 False（坠落期间走
        # handle_gravity_fall）→ 永远读不到，于是"关窗掉下来生气至少 5s"从未生效。
        # 第十七轮定稿：时长不再另存实例属性，由 `_fall_reason` **纯派生**
        # （`_fall_splat_hold`），避免双真源。
        # 水平惯性：掉落时保留当前水平速度，形成2D抛物线坠落
        self.fall_velocity_x = self.current_speed_x * 0.5

        # 根据"起因 / 摔落速度"选择不同的动画
        if reason == 'floor_removed':
            # 用户抽走了脚下的楼板（关窗 / 移窗没跟上）→ 生气的那组，至少 5s
            if "fall_mad" in self.sprite_loader.sprites:
                self.change_animation("fall_mad", force=True)
            else:
                self.change_animation("fall", force=True)
        elif fall_velocity > 100 or is_thrown:
            # 高速摔落或被甩飞时，使用splat动画
            self.change_animation("fall", force=True)
        else:
            # 普通摔落时，使用常规掉落动画
            self.change_animation("fall", force=True)
        
        _log.debug(f"开始重力掉落，起始位置: {self.fall_start_pos}, 摔落速度: {fall_velocity}, 是否甩飞: {is_thrown}")
        
    def _is_falling_through_window(self, current_rect, new_rect, window_rect):
        # 检查Ralsei是否会穿过某个窗口
        # 这是一个简单的碰撞检测，检查从当前位置到新位置的路径是否与窗口相交
        
        # 检查当前位置是否已经在窗口上
        if window_rect.intersects(current_rect):
            return False
        
        # 检查新位置是否与窗口相交
        if window_rect.intersects(new_rect):
            return True
        
        # 检查从当前位置到新位置的线段是否与窗口相交
        # 简化处理：如果窗口在当前位置和新位置之间，就认为会相交
        if (current_rect.bottom() <= window_rect.top() and 
            new_rect.bottom() >= window_rect.top()):
            # 检查水平方向是否重叠
            if (current_rect.right() >= window_rect.left() and 
                current_rect.left() <= window_rect.right()):
                return True
        
        return False
    
    def handle_jump(self, elapsed_time, current_time):
        # 处理跳跃逻辑
        # 根据建楼要求：ralsei在跳跃过程中不会穿透任何楼板，必须准确落到目标窗口上
        # 防御：jump_duration 为 0 会导致下面多处除零崩溃，直接中止跳跃
        if not getattr(self, 'jump_duration', 0) or self.jump_duration <= 0:
            self.is_jumping = False
            self._jump_anim_override = None
            return
        elapsed = current_time - self.jump_start_time
        jump_progress = min(elapsed / self.jump_duration, 1.0)
        
        import math
        
        # 确保jump_target_pos已经设置
        if not hasattr(self, 'jump_target_pos'):
            # 如果没有设置，使用当前位置作为目标
            self.jump_target_pos = self.pos()
        
        # 计算跳跃的总距离向量（X, Y平面）
        delta_x = self.jump_target_pos.x() - self.jump_start_pos.x()
        delta_y = self.jump_target_pos.y() - self.jump_start_pos.y()
        
        # 计算水平速度
        # ★★★ 第166轮（D1 修复）：**读锁存值，不再按目标反推**。
        #   旧写法 `vx = delta_x / self.jump_duration` 让"横向速度"由目标位置决定
        #   ⇒ 站定起跳也能横移（`motion2d` 推论1 说这物理上不可能），
        #   而且这个值**不受任何速度上限约束**（外部入口直接调 start_jump 时更明显）。
        #   现在起跳那刻就定死了（`start_jump` 里锁存），飞行中只按它推进。
        #   `None` = 没走 `start_jump` 的入口 / 锁存失败 / 老回归桩
        #   ⇒ 退回旧口径，行为与改动前完全一致（桩没新增属性也不会崩）。
        _vx0 = getattr(self, '_jump_vx0', None)
        if _vx0 is None:
            vx = delta_x / self.jump_duration
        else:
            vx = float(_vx0)
        
        # 计算初始垂直速度：保证**精确落在** jump_target_pos
        g = self.gravity
        
        # ★★ 第90轮修复（P0）：**竖直方向的坐标系**。
        #   `self.jump_start_pos` 是 Qt 屏幕坐标 —— **Y 向下增大**。
        #   旧写法 `y = y0 + vy0*t - 0.5*g*t²`（配 `vy0 = (Δy + 0.5gT² + 50)/T`）
        #   是标准 **Y-up** 弹道公式 ⇒ 竖直加速度 `-0.5g t²` 恒朝**屏幕上方**
        #   （等于反重力），数学上**永远产生不了“先上后下”的抛物线**：
        #     · Δy > -0.5gT² ⇒ vy0 > 0，宠物先朝屏幕**下方**沉（同高跳先沉 90px）；
        #     · Δy ≤ -0.5gT² ⇒ vy0 ≤ 0，全程单调加速上升，顶点压根不存在；
        #     · `+50` 让公式落点**恒定**比目标低 50px，再靠末帧硬吸附补 ⇒ 落地跳变 50px。
        #   （数值仿真：code-quality-audit/第90轮-基础宠物审查/_evidence/sim_jump90.py）
        #   改为屏幕坐标下的正确形式，`vy0` **负 = 初速朝上**（与 `handle_fall` 的
        #   `_vy0` 同一约定）：此时 y(T) == y0 + Δy **恰好成立**，不再需要魔数，
        #   也不再需要末帧吸附来“补”落点。
        # ★ 第166轮：竖直初速同样优先用锁存值（`start_jump` 里与 `_jump_dur0` 一起定的）。
        #   公式与下面那句**完全一致**（`y(T) == y0 + Δy` 恒成立），锁存只是为了
        #   "飞行中 `jump_target_pos` 被别处改掉时，弹道不会跟着变"。
        _vy0 = getattr(self, '_jump_vy0', None)
        if _vy0 is None:
            vy0 = (delta_y - 0.5 * g * self.jump_duration * self.jump_duration) / self.jump_duration
        else:
            vy0 = float(_vy0)
        
        # 计算当前时间的位置
        x = self.jump_start_pos.x() + vx * elapsed
        y = self.jump_start_pos.y() + vy0 * elapsed + 0.5 * g * elapsed * elapsed
        
        # 检查跳跃过程中是否会穿透楼层
        current_pos = QPoint(int(x), int(y))
        current_rect = QRect(current_pos.x(), current_pos.y(), self.width(), self.height())
        
        # 检查是否与其他楼层相交（穿透检查）
        # 修复：楼层 dict 由 floor_manager.update_floors 每秒整体重建（新对象），
        # 用 `floor != self.current_floor` 做对象身份排除会因对象更替而失效 →
        # 跳跃飞行后段一旦跨越重建边界，与任意楼层相交即被误判"穿透"凭空坠落。
        # 改用稳定标识（window_hwnd / 'desktop'）比较。
        # 楼层身份统一走 _floor_identity_key（稳定标识：窗口 hwnd / 'desktop'），
        # 绝不能用 floor dict 的内容比较——floors 每秒由 update_floors 整体重建。
        cur_fid = self._floor_identity_key(getattr(self, 'current_floor', None))
        tgt_fid = self._floor_identity_key(getattr(self, 'jump_target_floor', None))
        # ★★★ 第236轮（楼诊断 · 中「穿透检查用整块 rect 且不限层间」）：
        #   这一跳的**层高区间** —— 只有夹在起跳层与目标层之间的楼层才谈得上"穿透"。
        #   比目标还高 / 比起跳还低的楼层根本不在这一跳的路径上（2.5D 的层高模型）。
        try:
            _h_cur = float((getattr(self, 'current_floor', None) or {}).get('platform_height', 0) or 0)
            _h_tgt = float((getattr(self, 'jump_target_floor', None) or {}).get('platform_height', 0) or 0)
        except Exception:                             # noqa: BLE001
            _h_cur, _h_tgt = 0.0, 0.0
        _h_lo, _h_hi = min(_h_cur, _h_tgt), max(_h_cur, _h_tgt)
        all_floors = self.floor_manager.get_all_floors()
        for floor in all_floors:
            # ★★★ 第164轮：惊讶时的**原地小跳**（`_hop_mode`）不参与楼层穿透判定。
            #   它原地起跳、原地下落，脚下那块楼板必然与自身矩形相交 ⇒
            #   旧判定会当场判成"穿透"并 `start_falling()`（等于一跳就摔）。
            #   跨层跳跃仍照旧逐层检查，这条只对日常小跳开。
            if getattr(self, '_hop_mode', False):
                break
            if self._floor_identity_key(floor) in (cur_fid, tgt_fid):
                continue
            # ★★★ 第97轮修复（用户真机原话："那个坠落的触发逻辑不对吧"）：
            # **桌面层不是"挡在路上的楼板"** —— 它是最底层的地板，宠物永远在它
            # **上方**跳跃，不可能"穿过"它。而 `desktop_floor['rect']` 恒等于
            # **整个虚拟屏幕**（`floor_manager.update_floors`，SM_*VIRTUALSCREEN），
            # 于是只要它留在循环里，`intersects(current_rect)` 就**恒为真**
            # （宠物矩形被 `_clamp_pos_to_desktop` 钉在屏幕内）。
            #
            # 旧写法只排除"起点/终点"两个 fid ⇒ **起点与终点都是窗口**时
            # （站在窗口 A 上跳到更高的窗口 B —— 这正是 `get_jump_destinations`
            # 给出的真实候选）桌面层留在名单里 ⇒ 起跳**第一帧**就被判"穿透"并
            # `start_falling()` 强制摔下来。用户视角 = "跳一半自己掉下来"。
            #
            # 复现取证：`code-quality-audit/第97轮-基础宠物排查/_tools/probe97b_pierce.py`
            # 回归锁：同目录 `check97.py` A 段。
            # 不变量：桌面层永远不参与"穿透"判定（它只可能是**落点**，不是障碍）。
            if floor.get('type') == 'desktop':
                continue
            # ★★★ 第236轮（楼诊断 · 中）：① 只认**夹在起跳层与目标层之间**的楼层；
            #   ② 只认它的**可见区域**（被别的窗口盖住的那部分本来就不是能站的楼板）。
            #   原写法对**所有**别的窗口的**整块 rect** 做相交判定 ⇒ 宠物 136x71 的身子
            #   只要在飞行途中蹭到任何一扇别的窗口（哪怕那扇在身后 / 在更下一层），
            #   就被判"穿透"并当场摔下去 —— 用户视角 = "跳一半自己掉下来"。
            try:
                _fh = float(floor.get('platform_height', 0) or 0)
            except (TypeError, ValueError):
                _fh = 0.0
            if not (_h_lo < _fh < _h_hi):
                continue
            _vis = floor.get('visible_rects') or [floor['rect']]
            if any(r.intersects(current_rect) for r in _vis):
                # 检测到穿透，取消跳跃，启动重力掉落
                _log.debug("跳跃过程中检测到楼层穿透，取消跳跃并启动重力掉落")
                self.is_jumping = False
                self._jump_anim_override = None
                self.start_falling()
                return
        
        # 确保跳跃结束时准确到达目标位置
        if jump_progress >= 1.0:
            # 跳跃完成，结算落点。
            # ★★★ 第166轮（D1 修复）：落点由**锁存的横向速度**算出来，不再强写目标。
            #   旧写法这里两句直接 `x = jump_target_pos.x()` —— 于是 ②里明明已经
            #   按速度算出了弹道，末帧又被"目标"覆盖回去 ⇒ 无论速度多少都落得准，
            #   等于把"距离是结果"这件事**又抹掉了**。现在：
            #     · 差 ≤ `JUMP_SNAP_PX` ⇒ 吸附（兜住末帧/浮点/`_runup_best_px_s` 峰值差）；
            #     · 差更大 ⇒ 落点就是落点（冲过头是物理结果，不是误差）。
            x = self.jump_target_pos.x()
            y = self.jump_target_pos.y()
            _vx_land = getattr(self, '_jump_vx0', None)
            _miss_px = 0.0
            if _vx_land is not None:
                _T_land = float(getattr(self, '_jump_dur0', None) or self.jump_duration)
                _x_calc = self.jump_start_pos.x() + float(_vx_land) * _T_land
                _miss_px = _x_calc - self.jump_target_pos.x()
                x = self.jump_target_pos.x() if abs(_miss_px) <= JUMP_SNAP_PX else _x_calc
            # ★ 第93轮修复（P1-6）：落地位置**在这里一次夹紧**。
            #   原来此处不夹，夹取被留到函数末尾（`_clamp_pos_to_desktop()` + 第二次
            #   `move()`）⇒ 落地帧位置被**写两遍**：夹紧一旦生效就把宠物从落点挪开，
            #   而此时 `spatial_pos["z"]` / `_apply_pet_z_order()` 已按"落点"结算过，
            #   层级与坐标自相矛盾（典型"改一处漏一处"隐患）。夹在此处 = 只有一份真值。
            x, y = self._clamp_pos_to_desktop(x, y)

            # 确保Ralsei可见，并把位置**写这一处**（落地帧不许写两遍，见上一段）
            # ★ 第166轮：位置必须在落空判定**之前**写 —— `start_falling()` 读的
            #   `self.pos()` 就是坠落起点，先写位置才能"从落点掉下去"。
            self.show()
            self.move(int(x), int(y))

            # ★★★ 第166轮：落空了怎么办。两档，都**不**偷偷拉回目标：
            #   · 落点仍在目标层的可见区域内 ⇒ 就地落（"他跳偏了但还站得住"）；
            #   · 出去了 ⇒ 真重力掉下去（2.5D：走出平台边缘就是掉）。
            #   ⚠️ 不在这里枚举"会不会落在别的楼板"——那会引入第二套落点归属真源，
            #      而且观感上是"跳错窗口"。交给重力链路，落地后自然重新枚举楼层。
            if abs(_miss_px) > JUMP_SNAP_PX:
                _inside = False
                _fm_land = getattr(self, 'floor_manager', None)
                _tf_land = getattr(self, 'jump_target_floor', None)
                if _fm_land is not None and _tf_land is not None:
                    try:
                        _inside = bool(_fm_land.floor_visible_contains(
                            _tf_land, QPoint(int(x), int(y))))
                    except Exception as e:            # noqa: BLE001
                        _log.debug("[落地] 落点可见区域校验异常（按落空处理）: %s", e)
                        _inside = False
                _log.debug("[落地] 偏离目标 %.1fpx（起跳锁存 vx=%s）⇒ %s",
                           _miss_px, _vx_land, '就地落' if _inside else '掉下去')
                if not _inside:
                    self.is_jumping = False
                    self._jump_anim_override = None
                    self._hop_mode = False
                    self._jump_vx0 = None
                    self._jump_vy0 = None
                    self._jump_dur0 = None
                    # `start_falling` 自带"正在跳就跳过"的守卫 ⇒ 必须先撤起跳标记
                    self.start_falling()
                    return

            # ===== 落地收口（第十四轮）："落到某一层楼"必须当场结算 =====
            # 原来这里只更新了 `current_window`（历史遗留的裸缓存），**没更新
            # `current_floor`** —— 于是落地后 current_floor 还是起跳前那块楼板，
            # 紧接着 `_apply_pet_z_order` 会按错楼层把宠物插进 Windows z 序
            # （要等下一个 1 秒节拍才纠正），表现为"刚跳上去的一瞬间层级是错的"。
            landed_floor = getattr(self, 'jump_target_floor', None)
            if landed_floor is not None:
                self.current_floor = landed_floor
                self.current_platform_z = landed_floor.get('platform_height', 0)
            # current_window 降级为派生缓存，统一由楼层刷新（与走路/坠落同一条路）
            self._sync_window_cache_from_floor(landed_floor)

            # 更新Z轴坐标为目标Z坐标
            self.spatial_pos["z"] = self.jump_target_z

            # ★★★ 第233轮（`跳跃要求`）：「如果要跳下去，那就一样，但如果目标窗口
            #   距离他所在的窗口层数差异超过3层，那就会触发splat动画，过2s左右恢复，
            #   注意，这只是跳下去会触发的」。
            #   `platform_height` 每层 +5 ⇒ 层数差 = (-jump_z_diff) / 5。
            _drop_layers = _jump_down_splat_drop(getattr(self, 'jump_z_diff', 0))
            if _drop_layers > 3.0:
                self._fall_reason = 'jump_down_far'
                self.is_jumping = False
                self._jump_anim_override = None
                self._jump_vx0 = None
                self._jump_vy0 = None
                self._jump_dur0 = None
                self._hop_mode = False
                try:
                    self.trigger_splat()
                except Exception as e:
                    _log.debug("向下跳 splat 触发异常（已忽略）: %s", e)
                return

            # 落定后立刻按"一层压一层"重排 z 序（show() 之后，理由同 handle_gravity_fall）
            self._apply_pet_z_order()

            # 播放落地动画（一次性：落地/站稳的动作播一遍就够，循环重播会"卡带"）
            self.play_animation_once("land", restore_to="idle")

            # 停止跳跃
            self.is_jumping = False
            # 清掉"跨度大用攀爬素材"的覆盖标记，避免残留到下一次跳跃
            self._jump_anim_override = None
            # ★ 第166轮：这次跳跃的弹道锁存到此失效 —— 不清的话，下一次**不走
            #   `start_jump`** 的跳（如惊讶小跳）会拿着上次的 `_jump_vx0` 横移出去。
            self._jump_vx0 = None
            self._jump_vy0 = None
            self._jump_dur0 = None
            # ★ 第164轮：惊讶小跳落地，撤掉"跳过楼层穿透判定"的标记。
            #   不撤的话，下一次**跨层跳跃**会继承它 ⇒ 穿透检查被静默关掉
            #   （"改一处漏一处"那类）：必须在落地这一处收干净。
            self._hop_mode = False
            # ★ 第93轮修复（P1-6）：落地分支在此**收口返回**。
            #   不返回就会**继续往下走**：函数末尾那段是"飞行中的每一帧"的兜底 ——
            #   它会按**弹道式**（用 `elapsed` 重算 x/y）再 `move()` 一次，于是刚落定的
            #   "目标落点"被**二次改写**成一个过冲值（`elapsed` 比 `T` 多出的那一截，
            #   实测量级 1~2px）；夹紧也同理 —— 上面夹的是**目标**，下面夹的是**弹道值**，
            #   两处判据不同源。这就是"改一处漏一处"的那类隐患。
            #   它下面两段在落地帧本来就短路（`is_jumping` 刚被置 False ⇒ 动画块跳过；
            #   `jump_progress < 1.0` 为假 ⇒ Z 块跳过），所以这次 `return` 去掉的
            #   **只有**那次多余的位置写入，不改变其它任何副作用。
            return
        
        # 边界检查：确保Ralsei不会跳到屏幕外
        # 瞬移防治：原用 availableGeometry()（只认主屏）且把原点钉在 (0,0)，
        # 宠物在副屏时会每帧被拉回主屏。改走多显示器虚拟桌面矩形。
        x, y = self._clamp_pos_to_desktop(x, y)
        
        # 更新Ralsei的位置
        self.move(x, y)
        
        # ★★★ 第237轮（用户 2026-12-28 `跳跃要求`：「不同层级的遮挡关系等等，都按照最
        #   严格的要求来」）：**飞行途中**就按"要落上去的那一层"排 z 序 —— 原来只有落地
        #   那一帧才 `_apply_pet_z_order()`，而它读的是 `current_floor`（起跳层）⇒ 从桌面
        #   跳上窗口时，他在空中一直待在"所有应用窗口之下"，被目标窗口挡个正着、落地才
        #   突然冒出来。这里每跳只换一次层（`_jump_z_applied` 按目标楼层对象去重）。
        if getattr(self, 'is_jumping', False) and getattr(self, 'jump_target_floor', None) is not None:
            try:
                if getattr(self, '_jump_z_applied', None) is not self.jump_target_floor:
                    self._jump_z_applied = self.jump_target_floor
                    self._apply_pet_z_order(floor=self.jump_target_floor)
            except Exception as e:                    # noqa: BLE001
                _log.debug("飞行途中 z 序调整异常（已忽略）: %s", e)
        
        # 更新动画
        if self.is_jumping:
            # 如果还在跳跃中，保持跳跃动画
            # 批次 B：跨度大的衔接用**攀爬素材**（`start_jump` 按跨度单点选定），
            # 这里必须先尊重它 —— 否则每帧都会被 jump_ball 顶掉，等于没切。
            _override = getattr(self, '_jump_anim_override', None)
            if _override:
                self.change_animation(_override, force=True)
            else:
                # 第三十四轮（用户口径）："跳跃这种动画统一用 jump_ball 代替，
                # 只有摔下去的时候用原来的" —— 跳跃一律 jump_ball。
                # 原写法是 `elif self.has_ball: jump_ball / else: jump`，但
                # `has_ball` 全项目只有 L1170 一处赋值（恒为 False），
                # 于是实际**永远走 jump**，jump_ball 这条分支是死的。
                # 现在去掉这个恒假条件，直接走 jump_ball。
                self.change_animation("jump_ball", force=True)
        
        # 优化Z轴计算，确保有足够的跳跃高度
        if jump_progress < 1.0:
            jump_sine = math.sin(math.pi * jump_progress)
            # 增加Z轴跳跃高度，确保能跳上窗口
            extra_z_height = 50  # 额外增加Z轴高度
            z = self.jump_start_spatial['z'] + (abs(self.jump_z_diff) * 0.5 + extra_z_height) * jump_sine + self.jump_z_diff * jump_progress
            self.spatial_pos["z"] = z
            
            # 更新空间坐标
            self.spatial_pos["x"] = self.pos().x()
            self.spatial_pos["y"] = self.pos().y()
    
    # ------------------------------------------------------------------
    # 楼层身份 / 楼板跟随（建楼要求：铁律"当前楼层原则"）
    # ------------------------------------------------------------------
    def _sync_window_cache_from_floor(self, floor):
        """把 `self.current_window`（老代码到处在用的裸窗口缓存）对齐到当前楼层。

        为什么必须同步（第十四轮）：建楼之后"当前站在哪"的唯一真源是 `current_floor`，
        而 `self.current_window` 是历史遗留的第二份状态，过去只在**跳跃落地 /
        重力落地**时被写。宠物**用脚走进**一块新楼板时（`check_window_movement` 里
        直接 `current_floor = new_floor`）它不会被更新 ——
        于是 `check_nearby_windows` 读到的"当前窗口"是 None 或过期的那块，
        层级过滤与跳跃方向全部算错（表现为"明明站上窗口了，却还按桌面判"）。
        这里把它降级成**派生缓存**：楼层一动就跟着刷，不再各写一份。
        （第十五轮：另一个"走路换楼板"的入口 `update_floor` 已作为死代码删除，
        本套同步现在只剩 `check_window_movement` 一个入口。）
        """
        if floor is None or floor.get('type') != 'window':
            self.current_window = None
            self.window_level = 0
            self.last_window_rect = None
            return
        w = floor.get('window') or {}
        rect = w.get('rect') or floor.get('rect')
        if rect is None:
            self.current_window = None
            self.window_level = 0
            self.last_window_rect = None
            return
        self.current_window = {
            'hwnd': w.get('hwnd', floor.get('window_hwnd')),
            'title': w.get('title', ''),
            'x': rect.x(),
            'y': rect.y(),
            'width': rect.width(),
            'height': rect.height(),
            'z_order': w.get('z_order', floor.get('z_order', 0)),
            'platform_height': floor.get('platform_height', 0),
        }
        self.window_level = self.current_window['z_order']
        self.last_window_rect = (rect.x(), rect.y(), rect.width(), rect.height())

    @staticmethod
    def _floor_identity_key(floor):
        """楼层的稳定标识：窗口用 hwnd、桌面用固定串。

        绝不能用两份 floor dict 的内容比较来判定"楼层有没有变"：floors 每轮由
        FloorManager.update_floors 整体重建，其中 platform_height 依赖"当前可见
        窗口数量"、z_order 随焦点变化、title 可能变动 —— 同一个窗口重建出来的
        dict 与缓存不等，就会被误判成"换了楼板"→ 直接摔倒。
        """
        if floor is None:
            return None
        if floor.get('type') == 'desktop':
            return 'desktop'
        return ('window', floor.get('window_hwnd'))

    @staticmethod
    def _floor_rect_changed(old_rect, new_rect):
        """楼板矩形是否变化（含尺寸）。任一侧为空按"变了"处理。"""
        if old_rect is None or new_rect is None:
            return True
        return (old_rect.left() != new_rect.left()
                or old_rect.top() != new_rect.top()
                or old_rect.width() != new_rect.width()
                or old_rect.height() != new_rect.height())

    def _follow_floor_move(self, old_floor, moved_floor):
        """楼板（窗口）被人挪走：把宠物按同样位移平移，保持它在楼板上的相对位置。

        对应建楼要求"我挪动窗口 = 我在空中挪动了一块楼板，宠物必须跟着楼板一起
        移动，别给我掉下来"。位移按两级阈值处理：
          · > 400px —— 视为"楼板被瞬间搬走"（最大化/还原/被系统挪走），不跟随，
            改为失足掉落；
          · > 30px  —— 跟随之后重心不稳摔倒（动画 ≥3s，符合要求）。
        """
        old_rect = old_floor.get('rect')
        new_rect = moved_floor.get('rect')
        if old_rect is None or new_rect is None:
            return
        x_diff = new_rect.left() - old_rect.left()
        y_diff = new_rect.top() - old_rect.top()
        if x_diff == 0 and y_diff == 0:
            return
        move_distance = (x_diff ** 2 + y_diff ** 2) ** 0.5

        # 无论是否跟随，都先把缓存的窗口位置刷成最新，避免下一轮重复判定
        if (self.current_window is not None
                and self.current_window.get('hwnd') == moved_floor.get('window_hwnd')):
            self.current_window['x'] = new_rect.left()
            self.current_window['y'] = new_rect.top()
            self.current_window['width'] = new_rect.width()
            self.current_window['height'] = new_rect.height()

        if move_distance > 400:
            _log.debug("窗口被大幅瞬移（%.0fpx），Ralsei 不跟随，改为失足掉落", move_distance)
            self.emotion_system.react_to_event('window_moved', {})
            if not self.is_falling:
                self.start_fall("window_move")
            return

        # 跟随楼板移动（同步平移，不做滑步）
        n_x = self.pos().x() + x_diff
        n_y = self.pos().y() + y_diff
        n_x, n_y = self._clamp_pos_to_desktop(n_x, n_y)
        self.move(int(n_x), int(n_y))

        if move_distance > 30 and not self.is_falling:
            _log.debug("窗口被大幅度移动（%.0fpx），Ralsei 重心不稳摔倒了", move_distance)
            self.emotion_system.react_to_event('window_moved', {})
            self.start_fall("window_move")

    # ------------------------------------------------------------------
    # 空中接住：坠落途中允许鼠标二次抓住 + 线速度缓冲减速
    # ------------------------------------------------------------------
    def _catch_falling_in_air(self):
        """鼠标按下时调用：如果宠物正在坠落，就"接住"它。

        用户反馈："他坠落过程中没办法用鼠标二次抓住他，记得改成能抓住的，并且要有
        一个针对他当时线速度的减速效果，而不是和撞上一堵墙毫无缓冲的感觉。"

        原来 is_falling 时 update_movement 会在拖拽保护**之前**就 handle_fall 并
        return，抛物线仍按旧速度移动宠物、与鼠标拖拽互相拉扯 → 抓不住，且一抓到就
        像撞墙一样瞬间静止。

        现在：结束坠落状态（两种坠落都清），把接住瞬间的线速度装进
        `_catch_brake` 缓冲窗口，由 `_tick_catch_brake` 让宠物按原速度方向再滑一段
        并线性减速到 0，减速结束后才真正 1:1 跟手。
        """
        was_falling = bool(getattr(self, 'is_falling', False)
                           or getattr(self, 'is_gravity_falling', False))
        if not was_falling:
            return False

        # 接住瞬间的线速度（px/s）：甩飞看 _fall_vx/_fall_vy，重力坠落看
        # fall_velocity_x/fall_speed。两者语义都是"每秒像素"。
        if getattr(self, 'is_gravity_falling', False):
            vx = float(getattr(self, 'fall_velocity_x', 0.0) or 0.0)
            vy = float(getattr(self, 'fall_speed', 0.0) or 0.0)
        else:
            vx = float(getattr(self, '_fall_vx', 0.0) or 0.0)
            vy = float(getattr(self, '_fall_vy', 0.0) or 0.0)

        # 结束坠落：两种状态都清，避免残留让 update_movement 继续走坠落分支
        self.is_falling = False
        self.is_gravity_falling = False
        self.is_recovering = False
        self.is_splat = False
        self.fall_velocity_x = 0.0
        self.fall_speed = 0.0
        self.fall_duration = 0.0
        for _a in _FALL_STATE_ATTRS:
            if hasattr(self, _a):
                delattr(self, _a)

        cur = self.pos()
        self._catch_brake = {
            't0': time.time(),
            'vx': vx,
            'vy': vy,
            'dur': float(getattr(self, '_CATCH_BRAKE_SECONDS', 0.28)),
            'x': cur.x(),
            'y': cur.y(),
        }
        _log.debug("在空中接住宠物：线速度 (%.0f, %.0f) px/s 进入 %.2fs 缓冲减速",
                   vx, vy, self._catch_brake['dur'])
        return True

    def _tick_catch_brake(self, elapsed_time):
        """缓冲减速窗口推进：按接住瞬间的线速度继续滑行并线性衰减到 0。

        位移用**速度线性衰减到 0 的积分**解析式，而不是逐帧累加，保证轨迹与帧率无关：
            速度 v(t) = v0 · (1 - t/dur)
            位移 s(t) = ∫v = v0 · t · (1 - t/(2·dur))
        收敛终点在 t=dur 处，总位移 = v0·dur/2（例：700px/s 接住 → 滑行 105px）。

        反例（勿回退）：曾误写 s(t) = v0 · t · (1 - t/dur)，那是**没有积分**的
        速度式乘时间 —— 轨迹成了顶点在 t=dur/2 的抛物线，宠物会先冲出去再**退回原地**。
        """
        cb = getattr(self, '_catch_brake', None)
        if not cb:
            self._catch_brake = None
            return
        elapsed = time.time() - cb['t0']
        if elapsed >= cb['dur']:
            # 缓冲结束：把拖拽锚点重设到"宠物此刻所在处"，否则下一帧鼠标一动
            # 宠物就被拉回光标处、跳一大截。
            try:
                self.drag_position = QCursor.pos() - self.frameGeometry().topLeft()
            except Exception as e:  # 修复：原先静默吞噬
                _log.debug("main 防御性异常（已忽略）: %s", e)
            self._catch_brake = None
            return
        _k = max(0.0, 1.0 - elapsed / (2.0 * cb['dur']))
        nx = cb['x'] + cb['vx'] * _k * elapsed
        ny = cb['y'] + cb['vy'] * _k * elapsed
        nx, ny = self._clamp_pos_to_desktop(int(nx), int(ny))
        self.move(nx, ny)

    def _apply_pet_z_order(self, floor=None):
        """把宠物窗口按"一层压一层"插进 Windows 的 z 序里。

        ★★★ 第237轮：多了一个可选 `floor` —— 不给时照旧读 `self.current_floor`
        （站定时用）；**飞行途中**由 `handle_jump` 传 `jump_target_floor` 进来：
        他要落上去的那一层才是这一拍该"站在谁上面"的答案。

        用 Windows 原生的 `SetWindowPos(pet, insertAfter=所站楼板窗口, ...)`：
        宠物紧贴在**它正站着的那块楼板之上**，于是任何排在楼板前面的窗口都会
        自然盖住宠物 —— 遮挡不需要我们自己算，系统会算。

        · 站在窗口楼板上 → 插到该窗口之上；
        · 站在桌面上（1楼） → 插到 WorkerW 之后 = 桌面图标之上、所有应用窗口之下。

        ★★★ 第178轮：改成**「遮挡 = 按屏幕 Y 排序」**（第164轮用户裁定 `BBA` 第三项，
        此前一直登记为 ❌ 未实现）。锚点不再看"宠物站在哪块楼板上"，而是看
        **宠物脚底的屏幕 Y** 与各窗口**下沿**谁大 —— 谁靠下谁在前，详见
        `floor_manager.pick_insert_after_by_foot_y`。
        脚底 = 窗口下沿（第163轮起本体下沿 = 画布底沿、`anchored_resize_xy` 固定
        底边 ⇒ 窗口 bottom 就是脚底，不再随动画高度浮动）。

        修复（第十三轮）：之前这里是 `setWindowFlags(... | Qt.WindowStaysOnTopHint)`，
        把宠物**永久置顶**，于是它永远画在所有窗口之上、遮挡关系完全失效
        （用户原话："他直接走到我的窗口上面了，根本没遮挡关系这类的"）。
        floor_manager 里早就写好了 `get_insert_after_hwnd` / `set_window_behind`
        这对 helper，但**全项目零调用**，是死代码 —— 这里把它接活。

        需要定时重刷的原因：窗口被激活/移动、用户切换前台窗口之后 z 序会变，
        宠物要重新归位（与楼层检查同节拍，1 秒一次）。
        """
        # ★★★ 第167轮：场景层置顶期间**禁止**把宠物插回普通层。
        #   本函数干的事是 `SetWindowPos(宠物, hWndInsertAfter=脚下的楼板)`，
        #   而 `hWndInsertAfter` 一旦给的是**非置顶**窗口，Windows 就会把宠物
        #   **移出置顶带**（这是 Win32 的既定语义，不是副作用）⇒ 场景层那块
        #   整屏不透明画布立刻反过来盖住宠物 ⇒ 用户看到"角色每秒闪一下没了"。
        #   ⇒ 置顶态下直接返回。退出置顶时 `_set_scene_topmost(False)` 会还原，
        #     下一个 1 秒节拍再自然归位，不需要在这里补偿。
        if getattr(self, '_scene_topmost_on', False):
            return False
        try:
            hwnd = int(self.winId())
        except Exception as e:
            _log.debug("拿不到宠物窗口句柄，跳过 z 序调整: %s", e)
            return False
        if not hwnd:
            return False
        # ★★★ 第233轮（用户 2026-12-28 `跳跃要求`）：
        #   「只有在我拖拽他的时候才是默认最高层级，其他时候都按照建楼要求的来，
        #     当然，不拖拽的时候他也能在最高层级，只不过在拖拽的时候不管是在哪个
        #     层级他都会在最高层级就是了」
        #   ⇒ 拖拽期间一律 HWND_TOPMOST；松手后 `mouseReleaseEvent` 会再调一次本函数
        #     （那时 `_is_being_dragged` 已清）⇒ 立刻回到建楼要求的层级。
        if getattr(self, '_is_being_dragged', False):
            return FloorManager.set_window_behind(
                hwnd, floor_manager_mod.HWND_TOPMOST)
        #: ★★★ 第178轮：脚底 Y = 窗口下沿（见 docstring）。给 `foot_y` 后
        #: `get_insert_after_hwnd` 走「按屏幕 Y 排序」；窗口表还没就绪时它自己
        #: 回退老逻辑，这里不需要再判一次。
        foot_y = self.pos().y() + self.height()
        # ★ 第237轮：`floor` 给了就用它（飞行途中 = 要落上去的那一层），没给照旧读 current_floor。
        insert_after = self.floor_manager.get_insert_after_hwnd(
            floor if floor is not None else getattr(self, 'current_floor', None),
            foot_y=foot_y)
        return FloorManager.set_window_behind(hwnd, insert_after)

    def check_window_movement(self):
        # 检查当前所在窗口是否移动，使用楼层系统处理
        
        # ===== 关键过程保护：施法 / 躲猫猫 中 跳过窗口跟随（避免瞬移和摔倒干扰游戏）=====
        if getattr(self, '_spell_stage', None) is not None:
            return
        if getattr(self, 'game_state', {}).get('is_playing'):
            return

        # ===== 空中/摔倒/被拖拽中：不做楼层判定 =====
        # 修复（"被甩飞时偶尔卡在一个动画里不继续" + "凭空掉到屏幕最底"）：
        # 本函数在 update_movement 里位于 is_jumping / is_gravity_falling / is_falling
        # 三个分支**之前**，所以摔倒飞行的途中它照样会跑。飞行中宠物会越过
        # "窗口→桌面"的边界 → 触发 start_falling() → is_gravity_falling 与 is_falling
        # 同时为真 → update_movement 优先走重力分支，handle_fall 的 _fall_phase
        # 再也不推进 → 宠物永久卡在 jump_ball 且一路掉到屏幕底。
        # 同理，拖拽中宠物位置由鼠标直接驱动，也不该被楼层跟随/失足打断。
        if (getattr(self, 'is_falling', False)
                or getattr(self, 'is_gravity_falling', False)
                or getattr(self, 'is_jumping', False)
                or getattr(self, '_is_being_dragged', False)):
            return

        # 更新楼层信息
        self.floor_manager.update_floors()

        # 获取Ralsei当前位置
        current_pos = self.pos()
        ralsei_rect = QRect(current_pos.x(), current_pos.y(), self.width(), self.height())
        
        # 获取当前所在楼层
        # ★★★ 第240轮（用户口径「用脚底是对的」）：楼层归属看**脚底**（底边中点），
        #   不看左上角（头顶）。见模块级 `_foot_point` 的说明。
        new_floor = self.floor_manager.get_current_floor(_foot_point(self, current_pos))
        old_floor = self.current_floor

        # ===== 1) 脚下的"楼板"被搬走？先跟随，而不是直接摔 =====
        # 建楼要求："我挪动窗口 = 我在空中挪动了一块楼板，宠物必须跟着楼板一起移动"。
        # 这里按**窗口句柄**找到那块楼板的最新矩形（哪怕宠物已经被落在后面、
        # get_current_floor 已经找不到它），再按位移决定"跟随"还是"失足"。
        followed = False
        if (old_floor is not None
                and old_floor.get('type') == 'window'
                and not self.is_falling
                and not self.is_jumping):
            moved = self.floor_manager.get_floor_by_window(old_floor.get('window_hwnd'))
            if moved is not None and self._floor_rect_changed(old_floor.get('rect'),
                                                              moved.get('rect')):
                followed = True
                self._follow_floor_move(old_floor, moved)
                current_pos = self.pos()
                # ★ 第240轮：跟随后重算归属同样按脚底
                new_floor = self.floor_manager.get_current_floor(
                    _foot_point(self, current_pos))

        # ★★★ 第242轮（楼诊断 · 中「walk_induced 用 is_floor_valid 误判」）：
        #   上一拍（上次检查）宠物站的位置，供下面判断"新楼层是自己走进去的，还是盖上来
        #   的"。**先读旧值、再把这一拍的位置记下来**（顺序不能倒）。
        _prev_pos = getattr(self, '_cwm_prev_pos', None)
        try:
            self._cwm_prev_pos = QPoint(current_pos)
        except Exception:                             # noqa: BLE001
            pass

        # ===== 2) 楼板是否真的换了：用稳定标识比较，绝不用 dict 内容 =====
        # 原写法 `new_floor != self.current_floor` 是拿两份 floor dict 比内容，而
        # floors 每轮由 update_floors 整体重建，platform_height（依赖当前可见窗口数量）
        # 与 z_order（随焦点变化）任一变，都会让"同一个窗口"重建出的 dict 与缓存不等
        # → 被误判成"楼层变化"→ 直接 start_fall("window_move") 摔倒。
        # 这正是用户看到的"看到窗口就摔倒"；同理，窗口被挪走时 get_current_floor
        # 找不到它、误判成"楼板消失"→ 一路掉到屏幕最底。
        if (not followed
                and old_floor is not None
                and self._floor_identity_key(new_floor) != self._floor_identity_key(old_floor)):
            # ===== 2a) "要不要掉"只看**层高比较**（第十六轮修复） =====
            # 原判据是 `old_floor 是窗口 and new_floor 不是窗口` —— 也就是说**只有
            # "下面变成桌面"才会掉**。可要求原文第 30 行给的例子恰恰是另一种情形：
            #   "如果我把窗口B（记事本）关掉，3楼消失，宠物如果原来在上面，
            #     就会掉到2楼（浏览器）上。"
            # 记事本关掉后下方还有浏览器 → `get_current_floor` 立刻把 current_floor
            # 换成浏览器（仍是窗口）→ 整段被跳过：不坠落、不播动画、不生气，
            # 宠物直接"瞬移"到了浏览器那一层（复检第十六轮 G2）。
            # 改成层高比较后，四种情形一次覆盖：
            #   · 走出窗口边缘，下面是桌面（5→0）  → 摔（常规动画）
            #   · 关掉窗口，下面是桌面（5→0）      → 摔（生气，起因=用户）
            #   · 关掉窗口，下面还有窗口（10→5）   → 摔（生气，起因=用户） ← 本次修复
            #   · 被更高的新窗口盖住（5→10）        → 不摔，直接站新板（要求 ⑪）
            old_h = old_floor.get('platform_height', 0) or 0
            new_h = new_floor.get('platform_height', 0) or 0

            # ===== 2b) 层高闸门（第十八轮 · 批次 B，修复检缺口 G3） =====
            # 缺口 G3：这一段原来只有"往低走才处理"，往高走直接落到下面的赋值
            # `self.current_floor = new_floor` —— 宠物站在桌面水平走进某个窗口的
            # 可见区域时被**静默提升**，不跳不落，只是一个瞬时的层级跳变。
            #
            # 用户口径（第十八轮）："走进更低的楼层也是一样，反正只要是楼层高低变换
            # 就要通过跳来衔接，注意，下楼的时候别用掉落，也用跳。"
            # 于是：**宠物自己走出来**的高低变换一律交给跳/攀爬（`_start_climb_transition`），
            # 上楼不再静默提升、下楼不再重力掉落；
            # 而**被动**成因（用户关窗抽走楼板 / 挪楼板 / 甩飞）仍旧走下面的坠落链路 ——
            # 这两条是要求 ⑩/⑪ 明确要的，不能一起改掉。
            #
            # "是不是自己走出来的"判据只有两条，且都用既有属性（历史回归套件的轻量桩
            # 没有 `is_moving` → `getattr` 取到 False → 不会走进闸门，桩继续测被动路径）：
            #   ① 宠物这一拍在走路；
            #   ② 旧楼板还有效（窗口还在）—— 被关掉的是被动，走 要求⑩ 的坠落。
            # ★★★ 第242轮（楼诊断 · 中「walk_induced 用 is_floor_valid 误判」）：
            #   `is_floor_valid(old_floor)` 只回答"旧楼板的窗口还在不在"，它**区分不了**
            #   这两种"层高变了"：
            #     · 宠物自己走进新楼层的可见区域（走路导致的换层 → 该走跳/攀爬衔接）；
            #     · 用户新开 / 拖来一扇更高的窗口，盖在**正在走路**的宠物头上（被动 →
            #       建楼要求 ⑪「直接站新板、不摔不跳」）。
            #   两种情形旧窗口都还活着 ⇒ `is_floor_valid` 都返回 True ⇒ 被动那一种也被
            #   当成"自己走上去的"：被闸门劫持去起跳（够不着时甚至 `return` 保持旧楼层，
            #   下一拍再判再跳，宠物一直挂在已经被盖住的旧楼板上）。
            #   判据：**上一拍宠物的脚底是否已经在"新楼层"的可见区域里** ——
            #   已经在了 ⇒ 新楼层是"盖上来"的（被动，`_appeared_over`）；
            #   不在 ⇒ 是自己走进去的（主动）。
            #   没有上一拍位置（刚启动 / 轻宿主桩没这属性）⇒ 退回旧判据，行为与改前一致。
            _appeared_over = False
            if _prev_pos is not None and new_h > old_h:
                try:
                    _appeared_over = bool(self.floor_manager.floor_visible_contains(
                        new_floor, _foot_point(self, _prev_pos)))
                except Exception:                     # noqa: BLE001
                    _appeared_over = False
            walk_induced = (new_h != old_h
                            and bool(getattr(self, 'is_moving', False))
                            and self.floor_manager.is_floor_valid(old_floor)
                            and not _appeared_over)
            if walk_induced and self._start_climb_transition(old_floor, new_floor):
                # 已经起跳：本拍不动 current_floor，落地时由 handle_jump 当场结算
                return
            if walk_induced and new_h > old_h:
                # 自己走上去、但上方那块楼板够不着（吸附后被推太远 / 不在可见区域）：
                # **保持原楼层**。"静默提升"正是缺口 G3 本身，不能拿它当兜底。
                _log.debug("层高闸门：够不着 %s 层（%s → %s）→ 保持原楼层",
                           new_h, old_h, new_h)
                return
            # 往下跌 + 够不着攀爬目标（例如走出侧面边缘、下方没有可进入的相邻层）
            # → 落到下面的坠落链路：重力必须赢（要求⑭）。

            if new_h < old_h:
                # 往下跌：脚下那一点已不在旧楼板的可见区域里，而新位置命中的是
                # **更低**的楼层 → 建楼要求第14行"直直掉下去，落到下面第一块能
                # 接住的楼板"。具体落到哪由 handle_gravity_fall 里的
                # `get_drop_destination` 按可见区域结算（已被复检 C3/C3c 锁住）。
                #
                # 起因分流（第十五轮接活 `is_floor_valid`，第十六轮才真正走到它）：
                #   · 窗口还在 → 宠物**自己走到了楼板边缘外** → 常规坠落动画
                #   · 窗口没了 → 用户把楼板抽走（关窗）    → 生气动画 ≥5s
                if self.floor_manager.is_floor_valid(old_floor):
                    _log.debug("宠物走出了楼板边缘（自身行为）→ 常规坠落动画")
                    self.start_falling()
                else:
                    _log.debug("脚下的窗口楼板已消失（用户行为）→ 生气动画 ≥5s")
                    self.start_falling(reason='floor_removed')
                # ★★★ 第232轮（子代理诊断 高 2）：坠落**已经开始** ⇒ 立刻返回。
                #   原来这里没有 return，紧接着就 `self.current_floor = new_floor`
                #   ⇒ 把「当前楼层」改成了**落点那一层**，而 `get_drop_destination`
                #   拿 `current_floor` 当起点 ⇒ 跳过第一块楼板（直接掉到第二块）。
                return
            elif new_h > old_h:
                # 更高：按"当前楼层原则"宠物现在直接站在新楼板上，不算楼板被搬走，
                # 不摔 —— 这是建楼要求 ⑪"新窗口盖住旧窗口"要的行为。
                # 走到这里只有一种情况：**不是宠物自己走上去的**（用户新开窗口盖上来），
                # 因为"自己走上去"已被上面的层高闸门接管。
                _log.debug("楼层升高（%s → %s）→ 直接站新板，不摔（要求 ⑪）", old_h, new_h)

        # 更新当前楼层信息
        self.current_floor = new_floor
        self.current_platform_z = new_floor['platform_height']
        self.spatial_pos["z"] = new_floor['platform_height']
        # 派生缓存同步：走路换上楼板时 current_window 也必须跟着换，
        # 否则它是 None/过期值，跳跃判定会按错的楼层算（见 _sync_window_cache_from_floor）
        self._sync_window_cache_from_floor(new_floor)
    
    # 摔倒判定相关代码 - 开始摔倒
    def start_fall(self, reason="window_move"):
        # 开始摔倒，添加状态检查，避免重复触发
        if self.is_falling:
            # 已经在摔倒状态，不重复触发
            _log.debug("已经在摔倒状态，不重复触发摔倒动作")
            return
        # ===== 关键过程保护：施法 / 躲猫猫 / 拖拽中，不触发摔倒 =====
        if getattr(self, '_spell_stage', None) is not None:
            return
        if getattr(self, 'game_state', {}).get('is_playing'):
            return
        if getattr(self, '_is_being_dragged', False) or getattr(self, 'is_jumping', False):
            return

        self.is_falling = True
        self.fall_duration = 0.0
        self.is_recovering = False
        self.recovery_duration = 0.0
        # 修复（状态互斥）：is_falling / is_gravity_falling 同时为真时，
        # update_movement 会优先走重力分支（handle_gravity_fall），handle_fall 的
        # 分阶段流程永远不推进 → 宠物卡在摔倒动画里不动。两种"坠落"必须互斥。
        self.is_gravity_falling = False
        # 修复：恢复时间从5秒降到2.5秒。
        # 人摔倒后晕一会就爬起来了，5秒恢复期+3-5秒摔倒=8-10秒趴在地上太久了。
        self.recovery_max_duration = 2.5

        # 第十六轮：把起因记下来（`start_falling` 那边同样处理）。
        # `_fall_reason` 原来只在 `start_falling` 里写，于是 window_move 这条路
        # 到了落地结算时读不到起因 → 生气素材被普通 splat 顶掉（要求第37行的 ≥3s 落空）。
        # 时长/素材都由它派生（`_fall_splat_hold` / `_splat_animation_name`）。
        self._fall_reason = reason

        # 批次 B（第十八轮）：与 `start_falling` 同一口径记下"从多高掉下来的"
        # （起点楼层的 platform_height），保持这个量的语义只有一份。
        try:
            self._fall_from_height = int(
                (getattr(self, 'current_floor', None) or {}).get('platform_height', 0) or 0)
        except Exception:
            self._fall_from_height = 0

        # 触发情绪反应：摔倒
        self.emotion_system.react_to_event('fell_down', {'reason': reason})

        # 第三十四轮：四个分支原本各自写一次 `self.is_moving = False`（4 处重复）。
        # 提为无条件统一赋值——四个分支的值完全一致，且后续无分支再改它。
        # ⚠️ 各分支的 `idle_timer = 0` 只在 fall_off / 默认 两处出现，属真实差异，
        #    不在此处合并（合并会改变 window_move / fall_from_window 的行为）。
        self.is_moving = False

        # 根据摔倒原因选择不同的动画、消息和持续时间
        if reason == "window_move":
            # 用户移动窗口导致摔倒——用户行为造成的，用生气的摔倒动画
            if "fall_mad" in self.sprite_loader.sprites:
                self.change_animation("fall_mad", force=True)
            else:
                self.change_animation("fall", force=True)
            self.max_fall_duration = 3.0
            # 修复：台词匹配生气动画——抱怨用户乱动窗口，而不是单纯惊讶
            # ★★ 第98轮：改走**台词唯一入口** `speak_event`（`instant=True` 保持"立刻说"，
            #   与甩飞 `main.py:11074` 同一口径），不再直写 `dialogue_ui`。
            #   为什么必须收口：用户口径是"所有对话全权交给 AI / 看不出哪句是他自己说的"，
            #   直写 `dialogue_ui` 会绕过 `_pick_event_line` 的去重与 AI 档位判定
            #   （96轮b 已在 `react_to_desktop_element` 修过同型 1 处，本处是同类遗漏）。
            #   台词与表情逐字不变 ⇒ 观感不变，只是回到唯一入口。
            self.speak_event("fall", ["喂！别乱动窗口呀！我站不稳了..."], "surprised",
                             instant=True)
        elif reason == "fall_from_window":
            # 从窗口掉落 —— 这是用户（关窗/移窗）造成的，按"建楼"要求用生气的那组动作
            if "fall_mad" in self.sprite_loader.sprites:
                self.change_animation("fall_mad", force=True)
            else:
                self.change_animation("fall", force=True)
            # 确保掉落动画持续时间至少5秒，符合要求文件第36行的要求
            self.max_fall_duration = 5.0
            # 显示掉落消息
            self.speak_event("fall", ["啊！我从窗口掉下来了！"], "surprised", instant=True)
        elif reason == "fall_off":
            # Ralsei自己从窗口边缘掉下去
            # 使用普通摔倒动画（spr_ralsei_splat_0.png），持续5秒
            self.change_animation("fall", force=True)
            # 设置较长的摔倒持续时间（5秒）
            self.max_fall_duration = 5.0
            # 显示摔倒消息
            self.speak_event("fall", ["哎呀！我掉下去了！"], "sad", instant=True)
            # 修复：与其他分支一致，摔倒时暂停行走
            self.idle_timer = 0
        else:
            # 默认情况，使用普通摔倒动画，持续5秒
            self.change_animation("fall", force=True)
            # 确保摔倒动画持续时间至少3秒
            self.max_fall_duration = 3.0
            # 显示摔倒消息
            self.speak_event("fall", ["哎呀！我摔倒了！"], "surprised", instant=True)
            self.idle_timer = 0
        
        # ★ 第98轮：上面四个分支的台词已全部改走 `speak_event`，而 `speak_event`
        #   →`_event_say` 内部就会 `add_dialogue + show_dialogue` ⇒ **这里不能再调一次**
        #   （重复 show 本身幂等，但保留会让"唯一出口"重新分叉）。
        
        # 重置当前窗口信息，Ralsei掉回桌面
        self.current_window = None
        self.window_level = 0
        self.last_window_rect = None
        
        # 重置空间坐标，掉回桌面
        self.spatial_pos["z"] = 0
        self.current_platform_z = 0
        
        # 添加摔倒惯性滑行效果
        # 保存当前速度用于滑行
        self.fall_slide_speed_x = self.current_speed_x * 0.5  # 保留一半的水平速度用于滑行
        self.fall_slide_speed_y = self.current_speed_y * 0.5  # 保留一半的垂直速度用于滑行
    
    def trigger_splat(self):
        """触发 splat 状态（先决条件：高速重力掉落/被甩飞等）。
        播放 snd_splat.wav 音效，然后走分阶段恢复：摔扁→晕乎揉头→爬起来。"""
        # 修复：不再用 is_splat 独立计时（2秒后直接切idle太突兀）。
        # 改为走 handle_fall 的 _fall_phase 分阶段流程，有完整的爬起过渡。
        self.is_splat = True
        self.splat_start_time = time.time()
        self.is_moving = False
        self.is_falling = True
        # 修复（状态互斥）：唯一调用点（handle_gravity_fall）确实在调用前清过
        # is_gravity_falling，但本方法若被其它路径调用就会出现 is_falling 与
        # is_gravity_falling 同时为真 → update_movement 走重力分支、splat 流程停滞。
        # 在这里显式清一次，把这个隐患从"靠调用方记得清"变成自洽。
        self.is_gravity_falling = False
        self.is_recovering = False
        self.fall_duration = 0.0
        self._fall_phase = "splat"  # 直接从摔扁阶段开始（已经落地了）
        self._fall_phase_start = 0.0
        # `max_fall_duration` 现在只服务"晕乎阶段何时结束"这个**旧**口径
        # （handle_fall: `max(1.0, max_fall_duration - 2.0)` → 1.0s）；
        # 摔扁阶段的最短停留由 `_fall_reason` 纯派生（`_fall_splat_hold`），
        # 两者各有各的口径、不再混用。
        self.max_fall_duration = 3.0
        self.recovery_max_duration = 1.5  # 爬起恢复1.5秒
        # 播放 splat 音效
        try:
            self.sound_manager.play_splat()
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
        # 切换到 splat 动画。第十六轮修复：原来恒切普通 `splat`，把坠落途中刚播上的
        # 生气素材（fall_mad）**在落地那一瞬换掉** —— 于是"生气动画至少 5s"根本不可能
        # 成立。现在按起因选（判定收在模块级 `_splat_animation_name`，与 handle_fall 共用）。
        self.change_animation(_splat_animation_name(self), force=True)
        # 显示惊讶对话（第98轮：改走台词唯一入口 `speak_event`，`instant=True` 立刻说）
        self.speak_event("fall", ["啊！摔扁了..."], "surprised", instant=True)

    def handle_gravity_fall(self, elapsed_time, current_time):
        # 处理重力掉落逻辑 —— 俯视2D游戏风格：带水平惯性的抛物线坠落，不坠出屏幕
        import math
        
        # 应用重力加速度
        self.fall_speed += self.gravity * elapsed_time
        
        # 计算掉落距离（垂直）
        fall_distance = self.fall_speed * elapsed_time
        
        # 水平惯性：掉落时保留水平速度，形成抛物线轨迹
        if not hasattr(self, 'fall_velocity_x'):
            self.fall_velocity_x = self.current_speed_x * 0.3  # 保留30%水平速度
        # 水平空气阻力（按时间衰减，避免帧率变化时轨迹忽长忽短）
        self.fall_velocity_x *= max(0.0, 1.0 - 0.7 * elapsed_time)
        horizontal_distance = self.fall_velocity_x * elapsed_time
        
        # 更新位置（抛物线：X有惯性，Y受重力）
        current_pos = self.pos()
        new_x = current_pos.x() + horizontal_distance
        new_y = current_pos.y() + fall_distance
        
        # 屏幕边界夹紧：绝不坠落到桌面底下（多显示器：按整块虚拟桌面夹紧）
        # 瞬移防治：原用 availableGeometry()（只认主屏，原点钉在 0,0），
        # 副屏上会横向被拉回主屏 = 瞬移。改用虚拟桌面矩形。
        new_x, _clamped_y = self._clamp_pos_to_desktop(int(new_x), int(new_y))
        new_y = _clamped_y
        # ★★★ 第98轮（用户口径）：**偏俯视**落点。
        #   改前 `max_y = self._desktop_floor_y()` = 屏幕最底边 ⇒ 把"高度 z 的下降"
        #   1:1 映射到屏幕 y（**侧视**），宠物一路掉到屏幕底、还沉到任务栏下面。
        #   现在 = 起点 y + 落差投影（`_fall_projection_px`）⇒ 落点是"脚下那块平面"。
        #   ⚠️ 只在**本次坠落的第一帧**算一次：下落途中 x 会因惯性漂移，逐帧重算会让
        #      "落到哪块平面"随位置抖动（同一次坠落的前后两帧给出不同落点）。
        # ★★★ 第232轮（死代码清理）：删掉 `_is_thrown` 那条分支 —— 全仓**没有**
        #   任何调用方传 `is_thrown=True`（`start_falling()` 默认 False，4 个调用点
        #   都没给这个参数）⇒ 那条分支永远走不到。
        if not hasattr(self, '_fall_land_y'):
            _y0 = int(current_pos.y())
            _lf, _ = self.floor_manager.get_drop_destination(
                QPoint(int(current_pos.x()), _y0), self.current_floor)
            if _lf is not None and (
                    _lf.get('type') == 'desktop'
                    or self._floor_identity_key(_lf)
                    == self._floor_identity_key(self.current_floor)):
                _lf = None
            if _lf is None:
                _lf = self.floor_manager.desktop_floor
            # ★ 缓存"落在哪块平面"：下面算"掉多远"、落地时算"落差/是否摔扁"，
            #   必须吃**同一份**判定，否则会出现"掉了 300px 却按一层楼判不扁"。
            self._fall_land_floor = _lf
            self._fall_land_y = _y0 + _fall_projection_px(self, _lf)
        max_y = int(self._fall_land_y)
        if int(new_y) > max_y:
            new_y = max_y
        
        # 检查是否落到了某个楼层上
        ralsei_pos = QPoint(int(new_x), int(new_y))
        drop_floor, _drop_pos = self.floor_manager.get_drop_destination(ralsei_pos, self.current_floor)
        
        # 落点判定：同样必须用"楼层稳定标识"比较，不能用 dict 内容（floors 每轮重建，
        # 内容必然不等 → 会把"还在自己脚下的那块楼板"误判成"落到了新楼层"）。
        # 另外把"桌面"排除在"落地"之外（`landed_floor` 只收**窗口楼板**）。
        # ★ 第98轮更新：`max_y` 已不再是"屏幕底边"，而是偏俯视落点（起点 y + 落差投影）
        #   ⇒ "落到桌面"不再等于"落到屏幕底边"，到达 `max_y` 即结算（见下一段）。
        landed_floor = None
        if (drop_floor is not None
                and drop_floor.get('type') != 'desktop'
                and self._floor_identity_key(drop_floor)
                != self._floor_identity_key(self.current_floor)):
            landed_floor = drop_floor

        # ★ 第98轮：落地条件统一成"**到达**偏俯视落点 max_y"。
        #   改前是 `landed_floor is not None` ⇒ **当帧立刻**落地，且 `new_y = drop_pos.y()`
        #   就是"原地"（dy=0）⇒ 用户看到的正是"关掉窗口那一瞬间就摔扁，根本没往下掉"。
        if int(new_y) >= max_y:
            new_y = max_y
            # 落点平面：普通坠落用**第一帧缓存**的那块（与 `_fall_land_y` 同源）；
            # 甩飞路径没缓存 ⇒ 回落改前的"按当前判定"。
            _settle = getattr(self, '_fall_land_floor', None)
            if _settle is None:
                _settle = (landed_floor if landed_floor is not None
                           else self.floor_manager.desktop_floor)
            self.is_gravity_falling = False
            self.fall_velocity_x = 0  # 落地清除水平惯性

            # 落点合法性：`get_drop_destination` 只在"宠物位置落在该层**可见区域**里"
            # 时才把这一层交出来（第十三轮的可见区域判定），所以这里不需要再吸附 ——
            # 能落到这一层，就说明脚下确实是一块看得见的地板。
            
            # 根据摔落速度决定落地表现
            # ★★★ 第238轮（楼诊断 · 中「关唯一窗口（落差一层）不 splat → fall_mad 被 idle 顶掉」）：
            #   用户行为抽走楼板（`floor_removed` / `window_move`）**不受层数门槛约束** ——
            #   建楼要求第36/37行：「如果是我的行为导致他摔到桌面上的那就用生气的那个，
            #   持续至少 5s」。原来落差只有一层（关掉唯一那扇窗口：5 → 0）时
            #   `_should_splat_on_landing` 为 False ⇒ 落到桌面走下面 `else` 的
            #   `change_animation("idle", force=True)` ⇒ 坠落途中刚播上的 `fall_mad`
            #   被 `idle` 当场顶掉，5s 生气动画一秒都没留下。
            #   现在：层数门槛只管「自己摔的」（低层摔不扁仍成立）；用户造成的照走
            #   `trigger_splat()`（素材 = `_splat_animation_name` → `splat_mad`，停留 =
            #   `_fall_splat_hold`：floor_removed 5s / window_move 3s）。
            if (_should_splat_on_landing(self, _settle)
                    or getattr(self, '_fall_reason', None) in FALL_MAD_REASONS):
                # 高速 + **层数比较高** → 触发 splat（批次 B：低层摔不扁）
                self.trigger_splat()
                # 添加摔倒惯性滑行效果
                self.fall_slide_speed_x = random.uniform(-20, 20)
                self.fall_slide_speed_y = random.uniform(-10, 10)
            elif landed_floor is not None and "land" in self.sprite_loader.sprites:
                # 低速落到**窗口楼层**（不是摔到桌面）：播一次落地动作再站稳。
                # "落到某一层楼"要有落地的交代 —— 原来直接切 idle，看着像平移过去的。
                # 一次性播放（与跳跃落地同一口径），循环重播会"卡带"。
                self.play_animation_once("land", restore_to="idle")
            else:
                # 低速摔落：先站稳(idle)，而不是立刻开始走路
                self.change_animation("idle", force=True)

            # 更新当前楼层信息
            self.current_floor = _settle
            self.current_platform_z = _settle['platform_height']
            self.spatial_pos["z"] = _settle['platform_height']
            # current_window 是派生缓存，统一由楼层刷新（第十四轮：消除双真源。
            # 原来这里有一份手写的裸 dict 构造，和 _sync_window_cache_from_floor
            # 是同一件事的两份实现 —— 正是这个项目反复踩的坑。）
            self._sync_window_cache_from_floor(_settle)

            self.show()
            # 落定后按"一层压一层"重排 z 序。
            # 顺序很关键：必须放在 show() **之后** —— show() 有把窗口提到前面的副作用，
            # 先定位再 show 会被它撤销。
            # 修复（第十三轮）：原来这里按"在窗口上/在桌面"分别 setWindowFlags，
            # 在窗口上用 Qt.WindowStaysOnTopHint 强制置顶 → 宠物永远画在所有窗口之上，
            # 遮挡关系完全失效（用户："他直接走到我的窗口上面了，根本没遮挡关系"）。
            self._apply_pet_z_order()
            # ★ 第98轮：落地清场（`_FALL_VELOCITY_ATTRS` 里已含 `_fall_land_y`）。
            for _a in _FALL_VELOCITY_ATTRS:
                if hasattr(self, _a):
                    delattr(self, _a)
        else:
            # ★ 第98轮：还没到偏俯视落点 ⇒ 继续下落（下一帧继续积分）。
            #   落地结算已统一到上面那个分支（"到达 max_y"）。
            pass

        # 移动Ralsei
        self.move(int(new_x), int(new_y))
    
    # 摔倒判定相关代码 - 处理摔倒逻辑
    def handle_fall(self, elapsed_time, current_time):
        # 处理摔倒逻辑（分阶段：flying → splat → dazed → recovering）
        if not self.is_recovering:
            self.fall_duration += elapsed_time

            # ===== 飞行阶段：抛物线（俯视 2D 风格）=====
            # 用户反馈"抛物路径按偏俯视 2D 游戏来"。原实现是纯水平/斜向滑行、
            # 速度按 `*= 0.8` 每帧指数衰减（帧率相关、且永远等不到"落地"，
            # 1 秒后原地摔扁 = 空中摔扁，看着像瞬移）。
            # 现在：水平速度带空气阻力线性衰减；竖直方向初速向上、受重力加速；
            # 回到起跳高度（或撞到桌面底边）即判定落地 → 立刻进 splat 阶段。
            # 这两个标志在下面两个分支里赋值，但阶段转换判断要用到，
            # 先给默认值，避免"非飞行阶段"时短路求值以外的情况出现未定义名。
            _timeout = False
            _is_ballistic = hasattr(self, '_fall_vy')

            if getattr(self, '_fall_phase', 'flying') == "flying":
                # 飞行计时（与 fall_duration 解耦：阶段切换以"本阶段已持续时长"为准）
                self._fall_flight_time = getattr(self, '_fall_flight_time', 0.0) + elapsed_time
                if _is_ballistic:
                    _vx0 = getattr(self, '_fall_vx', 0.0)
                    _vy0 = getattr(self, '_fall_vy', 0.0)
                    # 起跳竖直速度只取"飞行第一帧"那一次：self._fall_vy 每帧末尾都会
                    # 被写成当前速度，若每帧重读就会在下降段读到正数，
                    # "初速朝上才用起跳高度落地"的判定随之失效。
                    _vy0_launch = getattr(self, '_fall_vy0', None)
                    if _vy0_launch is None:
                        _vy0_launch = float(_vy0)
                        self._fall_vy0 = _vy0_launch
                    _gy = float(getattr(self, 'gravity', 500.0)) or 500.0
                    _drag = 1.9  # 空气阻力系数(1/s)
                    _vx = float(_vx0) * max(0.0, 1.0 - _drag * elapsed_time)
                    _vy = float(_vy0) + _gy * elapsed_time
                    _cur = self.pos()
                    _nx = int(_cur.x() + _vx * elapsed_time)
                    _ny = int(_cur.y() + _vy * elapsed_time)
                    _launch_y = int(getattr(self, '_fall_launch_y', _cur.y()))
                    # ★★★ 第226轮（用户口径）：**偏俯视**落点 —— 起点 y + 落差投影
                    #   （与 `handle_gravity_fall` 同一把尺），不再是 `_desktop_ground_y()`
                    #   （任务栏上沿 = 屏幕底）。用户原话：「偏俯视 2D 的坠落效果一直不行，
                    #   总是掉到屏幕底下（这明明是侧视 2D）」。
                    _floor_y = self._fall_ground_y(_launch_y)
                    _nx, _ny = self._clamp_pos_to_desktop(_nx, _ny)
                    # 落地判定：正在下落且回到起跳高度，或已经顶到桌面底边。
                    # 落点直接"吸附"到平面上，避免离散积分多冲出去一帧（几像素的抖动）
                    # 修复（斜抛）：只有**初速朝上**（_vy0 < 0）时才存在"升到最高点再
                    # 落回起跳高度"这一段；水平/向下甩的初速一上来 _vy 就 > 0，
                    # 若仍按"回到起跳高度"判定就会在第 1 帧原地判定落地（摔在松手点），
                    # 斜抛根本飞不起来。此时改为一路落到真正的实心地面。
                    # ★★★ 第226轮：偏俯视下**只有一块地面**（`_floor_y` = 起点 + 投影）——
                    #   上抛的宠物升到最高点后要一路落回那块地面，不再"回到起跳高度就算落地"
                    #   （那样投影落点永远用不上，等于没改）。
                    _hit_floor = _ny >= _floor_y
                    if _hit_floor:
                        self.move(_nx, _floor_y)
                        self._fall_vx = 0.0
                        self._fall_vy = 0.0
                        self._fall_landed = True
                    else:
                        self._fall_vx = _vx
                        self._fall_vy = _vy
                        self.move(_nx, _ny)
                    # 兜底：万一抛物线永远回不到起跳高度（被夹在屏幕顶等），
                    # 2.5 秒后也必须落地，绝不能空中摔扁。
                    _timeout = self._fall_flight_time >= 2.5
                else:
                    # 自己绊倒/从窗口掉下（start_fall）：保留原来的惯性滑行，
                    # 但滑行时间按"飞行计时"而不是旧的 fall_duration。
                    if hasattr(self, 'fall_slide_speed_x'):
                        _cur = self.pos()
                        _nx = int(_cur.x() + self.fall_slide_speed_x * elapsed_time)
                        _ny = int(_cur.y() + getattr(self, 'fall_slide_speed_y', 0.0) * elapsed_time)
                        _nx, _ny = self._clamp_pos_to_desktop(_nx, _ny)
                        self.move(_nx, _ny)
                        self.fall_slide_speed_x *= max(0.0, 1.0 - 2.0 * elapsed_time)
                        if getattr(self, 'fall_slide_speed_y', None) is not None:
                            self.fall_slide_speed_y *= max(0.0, 1.0 - 2.0 * elapsed_time)

            # 阶段转换（以"本阶段已持续时长"驱动，而不是全局 fall_duration）
            phase = getattr(self, '_fall_phase', 'flying')
            _phase_t = self.fall_duration - getattr(self, '_fall_phase_start', 0.0)
            if phase == "flying" and (getattr(self, '_fall_landed', False)
                                      or _timeout
                                      or (not _is_ballistic and getattr(self, '_fall_flight_time', 0.0) >= 1.0)):
                # 真正落地后 → 摔扁在地上
                self._fall_phase = "splat"
                self._fall_phase_start = self.fall_duration
                self.is_splat = True
                # 第十六轮：这里原来恒切普通 `splat` —— 于是 `start_fall("window_move")`
                # 在坠落途中播的 `fall_mad` 会在落地一瞬被顶掉（要求第37行 ≥3s 落空）。
                # 改用与 trigger_splat 共用的模块级 `_splat_animation_name(pet)`。
                _splat_anim = _splat_animation_name(self)
                if _splat_anim in self.sprite_loader.sprites:
                    self.change_animation(_splat_anim, force=True)
                try:
                    self.sound_manager.play_splat()
                except Exception:
                    pass
                # 清除滑行/抛物线速度与落地标记（注意：**不含** _fall_phase，
                # 它刚被置为 "splat"，下面还要靠它推进阶段机）
                for attr in _FALL_VELOCITY_ATTRS:
                    if hasattr(self, attr):
                        delattr(self, attr)
            elif phase == "splat" and _phase_t >= _fall_splat_hold(self):
                # 摔扁阶段结束 → 晕乎揉头。
                # 第十六轮：**时长改由 `_fall_splat_hold(pet)` 决定**（关窗 ≥5s / 挪楼板
                # ≥3s / 其余 1.0s，与改前逐字节一致）。这里原来硬编码 1.0s —— 那正是
                # "生气动画至少 5s"永远不成立的原因之一（复检 G1）。
                self._fall_phase = "dazed"
                self._fall_phase_start = self.fall_duration
                self.is_splat = False
                # ★★★ 第97轮（用户口径："他站起来不需要揉眼睛"）：
                # 晕乎阶段**不再播 `fall_back_rub`**。该素材的原始语义是
                # 「**坐在地上啜泣**」（仓库根 `要求:80`：使用条件为"触发轻微悲伤
                # 事件、角色处于坐在地上状态、非战斗"），拿来当"摔后恢复"会把
                # 呻吟演成啜泣揉眼。
                # 改用同样"躺在地上"的 `fall_back`（animations.json:545-547，
                # 注释即"地上状态动画"，5 帧）。
                # 两者都缺时**不切动画**（保持 landed 的 splat 躺姿），
                # 绝不回落到揉眼素材。
                # 回归锁：`code-quality-audit/第97轮-基础宠物排查/_tools/check97.py` B 段。
                if "fall_back" in self.sprite_loader.sprites:
                    self.change_animation("fall_back", force=True)
                dazed_msgs = ["呜...头好晕...", "诶...我在哪...", "浑身好痛..."]
                # ★ 第98轮：走台词唯一入口（`instant=True` 立刻说）。
                #   传**整池**而不是 `random.choice(...)`：入口内部自己会
                #   `_pick_event_line(pool)` 抽一条并记进去重窗口（`note`），
                #   把"随机且不与刚说过的重复"交回给唯一入口负责。
                self.speak_event("fall", dazed_msgs, "sad", instant=True)
            elif phase == "dazed" and _phase_t >= max(1.0, self.max_fall_duration - 2.0):
                # 晕乎1.5秒后 → 慢慢爬起来，进入恢复期
                # 注（第十六轮）：`max_fall_duration` 从这里起**只等于"晕乎时长 + 2.0"**
                # 这个旧口径（trigger_splat 固定给 3.0 → 晕乎 1.0s），它不再是
                # "摔扁最短停留"的载体 —— 那个已交给 `_fall_splat_hold(pet)`。
                # 两者分开是为了让"≥5s"只影响**生气动画本身**，不把晕乎/爬起一起拉长。
                self._fall_phase = "recovering"
                self.is_recovering = True
                self.recovery_duration = 0.0
                # 用户要求："站起身这类的动作播一次就好"。
                # 原来用 change_animation 会被动画循环反复重播（爬起来 → 又爬一次）。
                if "land" in self.sprite_loader.sprites:
                    self.play_animation_once("land", restore_to="idle")
                elif "pose" in self.sprite_loader.sprites:
                    self.play_animation_once("pose", restore_to="idle")
                else:
                    self.change_animation("idle", force=True)
                self.emotion_system.react_to_event('recovery_started', {})
                if random.random() < 0.7:
                    self.speak_event("fall", ["呼...我没事了...谢谢你的关心..."], "shy",
                                     instant=True)
            elif phase not in ("flying", "splat", "dazed") and self.fall_duration >= self.max_fall_duration:
                # 兼容旧逻辑（没有_fall_phase时按原流程）
                self.is_recovering = True
                self.recovery_duration = 0.0
                if "land" in self.sprite_loader.sprites:
                    self.play_animation_once("land", restore_to="idle")
                elif "pose" in self.sprite_loader.sprites:
                    self.play_animation_once("pose", restore_to="idle")
                else:
                    self.change_animation("idle", force=True)
                for attr in _FALL_VELOCITY_ATTRS:
                    if hasattr(self, attr):
                        delattr(self, attr)
                self.emotion_system.react_to_event('recovery_started', {})
                if random.random() < 0.7:
                    self.speak_event("fall", ["呼...我没事了...谢谢你的关心..."], "shy",
                                     instant=True)
        else:
            # 处理恢复期逻辑
            self.recovery_duration += elapsed_time
            
            # 检查是否完成恢复
            if self.recovery_duration >= self.recovery_max_duration:
                # 恢复完成，返回正常状态
                self.is_falling = False
                self.is_recovering = False
                for _a in _FALL_STATE_ATTRS:
                    if hasattr(self, _a):
                        delattr(self, _a)
                self.is_splat = False

                # 触发情绪反应：恢复完成
                self.emotion_system.react_to_event('recovery_complete', {})

                # ===== 躲猫猫 / Spell 移动阶段：不重置 is_moving，继续之前的移动 =====
                _in_critical_move = False
                _hs = getattr(self, '_hide_stage', None)
                if _hs in ('moving_to_center', 'moving_to_folder'):
                    _in_critical_move = True
                if getattr(self, '_spell_stage', None) == 'walking':
                    _in_critical_move = True

                if _in_critical_move:
                    # 恢复移动：不要重置 is_moving / 不要调 randomize_movement_pattern / 不要切 idle
                    if hasattr(self, '_speed_variation'):
                        del self._speed_variation
                    self._speed_variation = 1.0
                    # 用现有 target_pos 设置方向动画
                    try:
                        dx = self.target_pos.x() - self.x()
                        dy = self.target_pos.y() - self.y()
                        if abs(dx) > abs(dy):
                            d = 'right' if dx > 0 else 'left'
                        else:
                            d = 'down' if dy > 0 else 'up'
                        self.change_animation(f"walk_{d}", force=True)
                    except Exception as e:  # 修复：原先静默吞噬
                        _log.debug("main 防御性异常（已忽略）: %s", e)
                else:
                    # 恢复正常状态，但先休息一段时间，符合Ralsei温柔的性格
                    self.is_moving = False
                    self.max_idle_duration = random.uniform(3.0, 6.0)  # 恢复后先休息3-6秒
                    self.idle_timer = 0
                    self.randomize_movement_pattern()
                    
                    # 显示恢复完成消息，更加温柔和害羞
                    if random.random() < 0.5:  # 50%概率显示恢复完成消息
                        self.speak_event("fall", ["我已经完全恢复了...谢谢..."], "happy",
                                         instant=True)
                    
                    # 使用idle动画，让Ralsei先休息一下
                    self.change_animation("idle", force=True)
    
    
    def wake_up(self):
        # 唤醒Ralsei
        self.is_sleeping = False
        # ★ 第52轮：就寝睡结束（早上自动醒 / 被叫醒都算）
        self._bedtime_sleep = False
        # 清理睡眠迷糊状态
        for attr in ('_sleep_stir_time', '_sleep_stir_count'):
            if hasattr(self, attr):
                delattr(self, attr)
        # 修复：唤醒时也退出"小憩走路"状态、复位相关计时
        self.is_sleeping_walk = False
        self.idle_walk_timer = 0
        # 修复：唤醒时清理可能残留的物理中间态（重力掉落/恢复期）
        self.is_gravity_falling = False
        self.is_recovering = False
        
        # 切换到苏醒动画
        self.change_animation("pose", force=True)
        
        # ★★ 第52轮：`嗯？什么事？` 三句内置台词**已迁到事件通道**（同 `enter_sleep_mode`，
        #   用户口径「把他内置的对话去掉」「聊天系统全权由7B接管」）。
        try:
            self.speak_event("wake_up", None, "surprised")
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
        
        # 重置睡眠计时器
        self.last_interaction_time = time.time()
        self.sleep_timer = 0
        
    def start_dragging_play(self):
        """"走过去看看某个桌面图标"——不再假装搬动用户的文件。

        第六轮（"人会不会那么做"）：原实现把 Ralsei 内部模型里的图标坐标改成
        "被拖走"的样子，再让 Ralsei 每帧 self.move 追这个假坐标；但真实桌面图标
        根本没动，用户看到的是"对着空气搬东西"，而且追假坐标是一条实打实的瞬移来源。
        现在改成诚实的行为：随便挑一个图标，用正常走路系统走过去，到了歪头看一眼。
        """
        import random
        elements = list(getattr(self.desktop_interaction, 'desktop_elements', None) or [])
        if not elements:
            return
        el = random.choice(elements)
        try:
            tx = int(el.get('x', self.x())) + 60   # 站在图标旁边，不压住它
            ty = int(el.get('y', self.y()))
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
            return
        tx, ty = self._clamp_pos_to_desktop(tx, ty)
        self.target_pos = QPoint(tx, ty)
        self.is_moving = True
        self.current_activity = "looking_around"
        self._pending_look_at_element = True
        self.last_dragging_time = time.time()
        
    def trigger_laugh(self):
        # 触发笑的状态
        self.is_laughing = True
        self.is_happy = True
        self.happy_timer = 0
        # 修复：EmotionSystem 无 update_emotion 方法（接口失配会 AttributeError），
        # 统一走 add_emotion。
        self.emotion_system.add_emotion("happy", 50)
        
    def trigger_surprise(self):
        # 触发惊讶状态
        self.is_surprised = True
        self.surprised_timer = 0
        self.emotion_system.add_emotion("curious", 40)
        # ★★★ 第99轮：**立刻**把"惊讶"落到画面 —— 只置标志是不够的。
        #   理由与 `_use_force` 收纳 `idle`/`sleep` 同源（第98轮 A 段）：惊讶是**状态**，
        #   必须马上反映到画面上。原实现只置 `is_surprised`，等 `update_animation`
        #   的下一个 167ms tick 去算 —— 而 `pose → surprised_*` 属**跨组**切换
        #   （`is_same_category=False`，且 `surprised_*` 不在 `_use_force` 集合里）
        #   ⇒ 被 `change_animation` 的跨组冷却（0.8×2 = **1.6s**）拦下；
        #   而惊讶总共只持续 **2.0s**（`surprised_timer >= 2.0` 就清除）
        #   ⇒ 用户几乎看不到那张惊吓脸。所以本函数必须**自己**把画面切过去
        #   （不能指望 `update_animation`：第54轮契约写明"表演/情绪动画不在静止分支自动驱动"）。
        #   切法两条（见下方 `_target` 分支）：没有一次性动画在播 ⇒ 直接 `force=True` 切；
        #   有 ⇒ 不打断（第8轮契约），只把一次性的"回归目标"改成惊吓脸。
        #   ★ 方向照抄 `update_animation` 的同一分支：只有 down/up 有惊喜素材
        #     （`surprised_down` / `surprised_behind`），left/right 维持原动画（不猜）。
        _dir = getattr(self, 'current_direction', 'down')
        _target = {'down': 'surprised_down', 'up': 'surprised_behind'}.get(_dir)
        if _target and _target in self.sprite_loader.sprites:
            # ★★★ 第99轮（第二处）：**不许硬拆第8轮"特殊动画播完为止"契约**。
            #   真机链路（`check99` C 段实测）：睡着被点第一下时，第一拍调的是
            #   `play_animation_once("look_up")` —— 它把 `_play_once_active` 置 True，
            #   于是 `change_animation` 里那条"特殊 → 特殊不许打断"的守卫
            #   （第8轮用户契约，见 `change_animation` 的"关键 1.6"）会把
            #   `wake_up()` 里的 `pose` 与本函数的 `surprised_down` **一起**
            #   `return False` ⇒ 标志置上了、画面却还是 `look_up`（用户的"惊"看不见）。
            #   ⇒ 这里**不打断**，只把"一次性的回归目标"换成惊吓脸：复用
            #     `play_animation_once` 已有的 `next_animation` 机制 —— 帧走完时它以
            #     `change_animation(_restore, force=True)` 落地，而那一刻
            #     `_play_once_active` 已被清 ⇒ 守卫不再拦。
            #     `look_up` 只有几帧（<1s），而惊讶窗口有 2.0s ⇒ 脸一定来得及露。
            #   没有一次性动画在播时（站着被吓、AI 触发等）直接切 —— 那才是原意。
            if (getattr(self, '_play_once_active', False)
                    and self._is_special_anim(self.current_animation)):
                self.next_animation = _target
            else:
                try:
                    self.change_animation(_target, force=True)
                except Exception as e:
                    _log.debug("main 防御性异常（已忽略）: %s", e)

        # ★★★ 第164轮：把"跳一下"**真正**接上。
        #   挂在这里而不是 `update_animation`，有两个理由：
        #     ① `trigger_surprise()` 是惊讶的**唯一入口**，于是站着、窝着、睡着
        #        被吓到都会跳（旧实现在 `is_moving` 子树里，只有走路时可能走到）；
        #     ② 第54轮"表演/情绪动画不在静止分支自动驱动"约束的是**动画**，
        #        而跳跃是**位移**，不受那条约束 —— 所以这里可以直接起跳。
        self._start_surprised_hop()

    def _start_surprised_hop(self, duration=0.5):
        """★ 第164轮：惊讶时**真的**原地跳一小下（2.5D 真抛体）。

        为什么要有这个函数
        ------------------
        旧实现在 `update_animation` 的 `is_moving` 子树里只写
        `jump_height = 20` / `jump_duration = 0.5` 与 `jump_start_*`，
        **从不置 `is_jumping`**（第99轮 `A9` 登记为"未实现"）⇒ `handle_jump`
        一次都没被驱动过，"跳一小下"从来只是记账（`jump_count += 1`）。

        现在的口径（用户 2026-11-05）
        -----------------------------
        · 真正走 `handle_jump` 那条抛物线 —— **单一真源**，不另起一套积分；
        · **目标点 = 当前位置** ⇒ `dx = dy = 0` ⇒ 水平初速为 0
          ⇒ 只跳高、绝不横移（用户原话："没有水平初速度就只能跳高"）；
        · `_hop_mode = True` 让 `handle_jump` 跳过楼层穿透判定
          （原地跳脚下必然是**自己站的那块**楼板，旧判定会当场判成穿透并摔下来）。

        与 `is_moving` 解耦：本函数由 `trigger_surprise()` 直接调用，
        所以站着、窝着、睡着被吓到都会跳（旧实现只有走路时才可能走到那段）。
        """
        # 正在跳（跨层跳跃 / 上一次小跳还没落地）⇒ 不打断，也不叠加。
        # ★ 去重**只靠这一条**：不要另加时间窗 —— 小跳只有 0.5s，
        #   跳完之后再来一次惊讶**就该再跳**（`check99 B4` 守的就是这条）。
        if getattr(self, 'is_jumping', False):
            return
        self._hop_fired_at = time.time()

        # 还原点：`jump_duration` 是**全局**跳跃参数，小跳改完必须还原
        # （复用第99轮的 `_surprised_saved_jump` + `_restore_surprised_jump` 那条收尾路径）
        if not hasattr(self, '_surprised_saved_jump'):
            self._surprised_saved_jump = (
                getattr(self, 'jump_height', None),
                getattr(self, 'jump_duration', None))

        self._hop_mode = True
        self.is_jumping = True
        self.jump_start_time = time.time()
        self.jump_start_pos = self.pos()
        # ★ 第232轮：原地小跳也响一声（同 `start_jump`）。
        try:
            self.sound_manager.play_jump()
        except Exception:
            pass
        # ★ 原地：目标点就是起点 ⇒ `handle_jump` 里 `vx = delta_x / T = 0`
        self.jump_target_pos = QPoint(self.pos().x(), self.pos().y())
        # ★ 第166轮：原地小跳的横向初速**显式**写 0 —— 不能靠"上一次跳跃留下的
        #   锁存值"，那条路会让"被吓一跳"变成横向平移（本函数不走 `start_jump`）。
        #   竖直留着 `None` ⇒ `handle_jump` 按 `(Δy − 0.5gT²)/T` 自己算，与原来一致。
        self._jump_vx0 = 0.0
        self._jump_vy0 = None
        self._jump_dur0 = float(duration)
        self.jump_duration = duration
        self.jump_start_spatial = self.spatial_pos.copy()
        self.jump_target_z = self.spatial_pos.get('z', 0)
        self.jump_z_diff = 0
        self.jump_target_floor = None
        self.jump_target_window = None
        self._jump_anim_override = None
        self.jump_count += 1
        self.last_jump_time = time.time()
        self.needs_rest = False

    def _restore_surprised_jump(self):
        """★ 第99轮：还原"惊讶跳"临时改掉的跳跃参数，并复位一次性标志。

        两个必须做的收尾（否则都是**静默的永久副作用**）：
          ① **还原点**：`update_animation` 的 `is_surprised` 分支把
             `jump_height` / `jump_duration` 写死成 `20` / `0.5` 且**永不还原**
             ⇒ 只要惊讶过一次，之后**所有**跳跃都变成"矮而快"
             （第96b轮已登记为"接线前置①：接线前必须先加还原点"）。
          ② **复位 `surprised_jump`**：原实现是 `if not hasattr(self, 'surprised_jump')`
             ⇒ 一旦设上就**永不删除**（`reset_special_states` 也没清它）
             ⇒ **惊讶只会跳一次**，第二次只剩表情、不再跳。这是真缺陷。

        ★ 幂等：没有还原点、也没设过标志时是 no-op（可安全重复调用）。
        """
        _saved = getattr(self, '_surprised_saved_jump', None)
        if _saved is not None:
            if _saved[0] is not None:
                self.jump_height = _saved[0]
            if _saved[1] is not None:
                self.jump_duration = _saved[1]
            del self._surprised_saved_jump
        if hasattr(self, 'surprised_jump'):
            del self.surprised_jump
        
    def trigger_shy(self):
        # 触发害羞状态
        self.is_shy = True
        self.shy_timer = 0
        self.emotion_system.add_emotion("shy", 35)
        
    def trigger_unhappy(self):
        # 触发不开心状态
        self.is_unhappy = True
        self.unhappy_timer = 0
        self.emotion_system.add_emotion("sad", 30)
        
    def trigger_victory(self):
        # 触发胜利状态
        self.is_victorious = True
        self.emotion_system.add_emotion("happy", 60)
        
    def trigger_teasplash(self):
        # 触发被溅茶状态
        self.is_teasplashed = True
        self.emotion_system.add_emotion("surprised", 45)
        
    def reset_special_states(self):
        # 重置所有特殊状态
        self.is_laughing = False
        self.is_surprised = False
        self.is_shy = False
        self.is_unhappy = False
        self.is_victorious = False
        self.is_teasplashed = False
        self.is_sleeping_walk = False
        self.is_using_item = False
        self.is_spellcasting = False
        self.is_rolling = False
        self.is_sliding = False
        self.idle_walk_timer = 0
        # ★ 第99轮：惊讶的附产物一并复位（它上面已清 `is_surprised`，
        #   但临时改过的跳跃参数与一次性标志如果不还原，会**跨过这次 reset 留下来**）。
        self._restore_surprised_jump()
        
        # 开始移动
        self.randomize_movement_pattern()
        self.is_moving = True
    
    def climb_to_top_window(self):
        # 爬上最上层窗口
        
        # 获取所有可见窗口
        windows = self.desktop_interaction.get_all_visible_windows()
        if not windows:
            return
        
        # 选择最上层窗口（根据Z序，假设get_all_visible_windows返回的是按Z序排序的，最上层窗口在最前面）
        top_window = windows[0]
        
        # 跳上最上层窗口，默认从底部跳上
        self.start_jump(top_window, "bottom")
    
    def react_to_desktop_element(self, element):
        # 对桌面元素做出反应，考虑物体的现实属性
        # 修复：get_nearby_elements 返回的 window 元素没有 'path' 键、所有元素都没有顶层
        # 'x'/'width' 键（只有 'rect'），原实现直接索引会 KeyError。统一改用 .get + rect 防御，
        # 并对同一元素加 30 秒防抖（原实现永不重置，拖走再放回也不会再反应）。
        elem_path = element.get('path', '') if element.get('type') != 'window' else element.get('title', '')
        now = time.time()
        last = getattr(self, '_last_reacted_element', None)
        if isinstance(last, tuple) and last[0] == elem_path and now - last[1] < 30.0:
            return
        if not isinstance(last, tuple) and last is not None and last == elem_path:
            return
        self._last_reacted_element = (elem_path, now)
        
        # 获取物体的现实属性
        weight = element.get('weight', 1.0)
        material = element.get('material', 'paper')
        is_fragile = element.get('is_fragile', False)
        temperature = element.get('temperature', 20)
        texture = element.get('texture', 'smooth')
        
        # 根据物体属性生成更真实的反应
        reaction = self.desktop_interaction.get_special_file_reaction(elem_path)
        
        # 确保Ralsei面向图标
        # 获取图标位置（元素只有 'rect'，从 rect 取中心）
        elem_rect = element.get('rect')
        if elem_rect is not None:
            element_x = elem_rect.center().x()
            element_y = elem_rect.center().y()
        else:
            element_x = element.get('x', 0) + element.get('width', 40) // 2
            element_y = element.get('y', 0) + element.get('height', 40) // 2
            
        # 获取Ralsei中心位置
        ralsei_x = self.pos().x() + self.width() // 2
        ralsei_y = self.pos().y() + self.height() // 2
            
        # 计算方向
        dx = element_x - ralsei_x
        dy = element_y - ralsei_y
            
        # 根据方向调整Ralsei的面向
        if abs(dx) > abs(dy):
            # 水平方向差异更大
            if dx > 0:
                # 向右
                self.current_direction = "right"
            else:
                # 向左
                self.current_direction = "left"
        else:
            # 垂直方向差异更大
            if dy > 0:
                # 向下
                self.current_direction = "down"
            else:
                # 向上
                self.current_direction = "up"
            
        # 面向图标：只在 Ralsei 正在移动时同步走路/跑步动画方向。
        # 修复：原来无条件 change_animation("walk_<dir>")——静止(idle)时被
        # 附近桌面元素检测触发也会切到走路动画，站着播走路帧 → "动画播放错乱"。
        if self.is_moving and (self.current_animation.startswith('walk_')
                               or self.current_animation.startswith('run_')):
            self.change_animation(f"walk_{self.current_direction}", force=True)
            
        # 提取反应文案中"！"之后的部分（用于拼接"小心！这个X..."），
        # 修复：原 split('！')[1] 在 dialogue 不含"！"时 IndexError；含"！"但后面为空时
        # 得到空串。统一安全提取。
        #
        # ★★ 第96轮b 状态说明：下面 `reaction['dialogue']` 的拼接（9413/9419/9425/9431
        #   与 9437-9443）**自本轮起不再被任何地方显示**（原先唯一消费者是
        #   "直写 dialogue_ui" 那两行，已按口径删除）。
        #   此处**刻意保留**：① 改动最小（不动 dict 的既有形状，避免下游误伤）；
        #   ② 它们是"观察素材"的现成语义参考，将来若要把这类旁白并入 AI 上报
        #   （`_note_desktop_observation`）可直接取用。
        #   ❗ 谁要再拿 `reaction['dialogue']` 去显示，必须先回到 `speak_event` 口径
        #   （"全权交给 AI"，见该函数 docstring），别再直写 dialogue_ui。
        def _after_bang(text):
            return text.split('！', 1)[1] if '！' in text else text
            
        # 根据物体属性调整反应
        if is_fragile:
            # 对易碎物品的反应
            reaction['dialogue'] = f"小心！这个{_after_bang(reaction['dialogue'])}看起来很容易碎呢！"
            reaction['emotion'] = 'careful'
            reaction['action'] = 'look_up'
            
        elif weight > 1.5:
            # 对重物的反应
            reaction['dialogue'] = f"这个{_after_bang(reaction['dialogue'])}看起来很重，我可能搬不动呢！"
            reaction['emotion'] = 'surprised'
            reaction['action'] = 'act'
            
        elif temperature > 25:
            # 对高温物品的反应
            reaction['dialogue'] = f"这个{_after_bang(reaction['dialogue'])}摸起来有点热，小心烫手！"
            reaction['emotion'] = 'warning'
            reaction['action'] = 'surprised'
            
        elif temperature < 18:
            # 对低温物品的反应
            reaction['dialogue'] = f"这个{_after_bang(reaction['dialogue'])}摸起来凉凉的，好舒服！"
            reaction['emotion'] = 'happy'
            reaction['action'] = 'wave'
            
        # 根据材质调整反应
        if material == "metal":
            reaction['dialogue'] += " 金属做的东西总是感觉很坚固呢！"
        elif material == "wood":
            reaction['dialogue'] += " 木质的东西摸起来很温暖！"
        elif material == "plastic":
            reaction['dialogue'] += " 塑料做的东西很轻便呢！"
        elif material == "paper":
            reaction['dialogue'] += " 纸做的东西要小心处理哦！"
            
        # ★★★ 第96轮b 修复（口径违规 · 真机实证）：**删掉"直接弹罐头台词"**。
        #   原实现在这里 `dialogue_ui.add_dialogue("ralsei", reaction['dialogue'], …)`
        #   + `show_dialogue()`，**绕过了台词唯一入口 `speak_event`** ⇒ 宠物自主漫游
        #   靠近桌面图标时会冒出一句写死的话，例如实测抓到的
        #   「这是文本文件呢！ 纸做的东西要小心处理哦！」。
        #   这与用户 2026-09-19 定的口径**直接冲突**：
        #     `speak_event(pool=None)` 的 docstring 逐字 —— "不给内置台词：说不了就
        #     不说话，宁可安静也不甩一句写死的台词。这是'全权交给 AI'的口径"。
        #   真机三对照（`_tools/probe96b_canned.py`，落 `_evidence/probe96b_canned.txt`）：
        #     · A 正控制：本函数**确实**弹出台词，且 `speak_event` 增量 = 0（绕过实锤）
        #     · B 负控制：`speak_event(pool=None)` 确实沉默（口径本身没坏）
        #     · C 正控制：`speak_event(pool=[...])` 确实会说（入口可用）
        #   ⇒ 按第八轮同款思路（"规则系统只当眼睛，不当演员"）—— 观察已经由下面的
        #     `_note_desktop_observation` **完整上报**给 AI（质地/重量/温度/材质逐项对应），
        #     要不要开口、说什么，完全交给 AI。规则系统不再自己张嘴。
        #
        #   ★ 保留 `reaction['emotion']` 的赋值（下面 `add_emotion` 真消费它），
        #     只是**不再把它拼成台词显示出去**。
            
        # 播放相应动画
        # ===== 第八轮：特殊动画不再由规则引擎自行播放，只把观察上报给 AI =====
        # 用户要求："确保所有特殊动画，也就是除了走路、跑步、待机这几个动画，
        # 其余的都只交给 AI 判断是否播放，别和抽风似的突然一下。"
        # 这里原来是 play_animation_once(reaction['action'])，由"凑近桌面元素"
        # （update_movement 每 5 秒一次 check_nearby_desktop_elements）自动触发 ——
        # 宠物会站着毫无来由地突然抬头/比划/惊讶。现在规则系统只当"眼睛"：
        # 把"我凑近了什么、它是什么质地"写进 ai_driver 的事件队列，
        # 要不要做动作、做哪个动作，完全由 AI 决定；AI 未启用时不会有任何表演。
        self._note_desktop_observation(elem_path, element, reaction)
            
        # 更新情绪
        self.emotion_system.add_emotion(reaction['emotion'], 30)
            
        # ★★ 第51轮：**删除「与文件夹 / 文件交互」功能**（用户口径逐字：
        #    「并且去掉那个与文件夹交互的功能吧，感觉过于鸡肋了」）。
        #
        #    原实现：`random.random() < 0.25` 时按元素类型调
        #    `interact_with_folder()` / `interact_with_file()`，而那两个方法体里
        #    只有一串**按文件夹名硬编码的固定台词**
        #    （"哇，XX文件夹里有游戏吗？我也想玩~"、"XX文件夹里有很多重要的文件吧？" …）
        #    —— 既没有真实能力（"鸡肋"），又把罐头句子和 AI 生成的话混在同一个
        #    对话框里（用户："看不出哪句是他自己说的"）。整个删掉。
        #
        #    连带删除下面"看到浏览器文件就说一句固定观察"的分支 —— 它同样是硬编码
        #    台词，属用户「把他内置的对话去掉」的范围。
        #
        #    **保留**：上面已执行的 `_note_desktop_observation()`（把"我凑近了什么、
        #    它是什么质地"上报给 AI，第八轮的成果）与情绪累积 —— 那是**状态**，
        #    不是台词；AI 想说什么由它自己决定。
        # 如果是工作相关文件，可以提供帮助
        # ★ 第51轮起由 `SHOW_FILE_HELP_HINTS`（默认 False）总控 —— 用户要求
        #   「把他内置的对话去掉」。原来的 `else:` 改成开关判断，结构不变。
        if self.SHOW_FILE_HELP_HINTS:
            file_ext = os.path.splitext(elem_path)[1].lower()
            work_file_extensions = [
                '.pptx', '.ppt',  # PowerPoint文件
                '.xlsx', '.xls',   # Excel文件
                '.doc', '.docx',   # Word文件
                '.pdf',            # PDF文件
                '.txt',            # 文本文件
                '.md',             # Markdown文件
                '.py', '.js', '.java', '.cpp', '.c',  # 代码文件
                '.html', '.css'    # 网页文件
            ]
                
            if file_ext in work_file_extensions:
                # 根据不同文件类型提供不同的帮助信息
                help_messages = {
                    '.pptx': "需要我帮你控制这个PPT吗？我可以帮你播放、切换幻灯片哦！",
                    '.ppt': "需要我帮你控制这个PPT吗？我可以帮你播放、切换幻灯片哦！",
                    '.xlsx': "需要我帮你处理这个Excel表格吗？我可以帮你读取数据、写入数据哦！",
                    '.xls': "需要我帮你处理这个Excel表格吗？我可以帮你读取数据、写入数据哦！",
                    '.doc': "需要我帮你处理这个Word文档吗？我可以帮你查看内容哦！",
                    '.docx': "需要我帮你处理这个Word文档吗？我可以帮你查看内容哦！",
                    '.pdf': "需要我帮你查看这个PDF文件吗？我可以帮你读取内容哦！",
                    '.txt': "需要我帮你查看这个文本文件吗？我可以帮你读取内容哦！",
                    '.md': "需要我帮你查看这个Markdown文件吗？我可以帮你读取内容哦！",
                    '.py': "需要我帮你处理这个Python代码文件吗？我可以帮你查看、运行代码哦！",
                    '.js': "需要我帮你处理这个JavaScript代码文件吗？我可以帮你查看代码哦！",
                    '.java': "需要我帮你处理这个Java代码文件吗？我可以帮你查看代码哦！",
                    '.cpp': "需要我帮你处理这个C++代码文件吗？我可以帮你查看代码哦！",
                    '.c': "需要我帮你处理这个C代码文件吗？我可以帮你查看代码哦！",
                    '.html': "需要我帮你处理这个HTML文件吗？我可以帮你查看内容哦！",
                    '.css': "需要我帮你处理这个CSS文件吗？我可以帮你查看内容哦！"
                }
                    
                # 显示帮助询问
                self.dialogue_ui.add_dialogue("ralsei", help_messages[file_ext], "helpful")
                self.dialogue_ui.show_dialogue()
    
    
    
    #: ★★ 第51轮：按文件扩展名给"助手腔提示"的总开关（**默认关**）。
    #:
    #: 用户口径逐字：「把他内置的对话去掉！！！！…记住，**聊天系统全权由7B接管**，
    #: 别放内置对话了，太木讷了」。
    #: 关掉的是 `check_nearby_desktop_elements()` 里 `if file_ext in
    #: work_file_extensions` 那一整段 —— 16 条按扩展名写死的助手腔提示
    #: （"需要我帮你控制这个PPT吗？我可以帮你播放、切换幻灯片哦！"）。它们同时
    #: 踩了两条线：
    #:   ① persona 明令禁说的**助手腔**；
    #:   ② 与 AI 生成的句子混在同一个对话框里 ⇒ 用户"看不出哪句是他自己说的"。
    #:
    #: 为什么用**开关**而不是直接删掉那段：`check_nearby_desktop_elements()` 里
    #: 的 if/else 是**配对的**，本轮第一次改动只删了 `if` 分支、留下了悬空的
    #: `else:`，直接造成 `SyntaxError`（由 `ast.parse` 自检抓到）。改用开关 =
    #: 结构零变动、行为已停用、原文可回溯。
    SHOW_FILE_HELP_HINTS = False

    # 动画名 → 口语化的"心痒"描述（只作提示，AI 可以不理）
    _URGE_WORDS = {
        'look_up': '抬头看看', 'act': '比划一下', 'surprised': '惊讶一下',
        'wave': '挥挥手', 'pose': '摆个姿势', 'cry': '想哭',
        'happy': '开心一下', 'laugh': '笑一下',
    }

    def _note_desktop_observation(self, elem_path, element, reaction):
        """把"凑近桌面元素"这件事上报给 AI（只上报，不再自行表演特殊动画）。

        第八轮用户要求：特殊动画只能由 AI 判断是否播放。规则系统在这里的角色
        从"演员"降级为"眼睛"——描述事实（看到什么、什么质地、心里有点想怎样），
        由 AI 在下一拍决策时决定要不要回应（say / 小动作 / 什么都不做）。

        AI 未启用时，事件只会静静躺在队列里（上限 6 条），不产生任何可见行为。
        """
        try:
            driver = getattr(self, 'ai_driver', None)
            if driver is None or not callable(getattr(driver, 'note_event', None)):
                return
            name = os.path.basename(elem_path) or str(elem_path or '东西')
            traits = []
            try:
                if element.get('is_fragile'):
                    traits.append('看起来很脆、容易碎')
                _w = element.get('weight')
                if isinstance(_w, (int, float)) and _w > 1.5:
                    traits.append('挺重的')
                _t = element.get('temperature')
                if isinstance(_t, (int, float)):
                    if _t > 25:
                        traits.append('摸起来有点热')
                    elif _t < 18:
                        traits.append('摸起来凉凉的')
                _mat = {'metal': '金属的', 'wood': '木头的',
                        'plastic': '塑料的', 'paper': '纸做的'}.get(
                            element.get('material'))
                if _mat:
                    traits.append(_mat)
            except Exception as e:
                _log.debug("main 防御性异常（已忽略）: %s", e)

            desc = "我凑近了桌面上的「%s」" % name
            if traits:
                desc += "（%s）" % "，".join(traits)
            urge = self._URGE_WORDS.get(str(reaction.get('action') or '').strip())
            if urge:
                desc += "，心里有点想%s" % urge
            driver.note_event(desc, reaction.get('emotion', ''))
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)

    def open_browser_for_ralsei(self):
        # 为Ralsei打开浏览器，使用国内可用网站
        self.dialogue_ui.add_dialogue("ralsei", "我来帮你打开浏览器吧！", "happy")
        self.dialogue_ui.show_dialogue()
        self.desktop_interaction.open_browser("https://www.baidu.com")
    
    def close_bilibili(self):
        # 关闭B站浏览器窗口
        # 查找并关闭B站相关窗口
        windows = self.desktop_interaction.get_all_visible_windows()
        for window in windows:
            if any(keyword in window['title'] for keyword in ["哔哩哔哩", "B站", "bilibili"]):
                self.desktop_interaction.close_window(window['title'])
                break
    
    # ==============================================================
    # ★★ 第52轮：就寝（回房间睡觉）—— 常量与口径见 BEDTIME_* 区块
    # ==============================================================
    def _bedtime_target_time(self, date_obj):
        """当晚的就寝时刻（datetime）：23:00 ± BEDTIME_JITTER_MINUTES。

        用**日期做种**（`random.Random(YYYYMMDD)`）：同一天里反复调用得到同一个
        时刻，不同天不同 —— 既有"±10 分钟"的随机感，又不会在同一晚抖动。
        """
        import datetime as _dt
        seed = int(date_obj.strftime('%Y%m%d'))
        rnd = random.Random(seed)
        jitter = rnd.randint(-int(self.BEDTIME_JITTER_MINUTES),
                             int(self.BEDTIME_JITTER_MINUTES))
        base = _dt.datetime(date_obj.year, date_obj.month, date_obj.day,
                            int(self.BEDTIME_HOUR), 0, 0)
        return base + _dt.timedelta(minutes=jitter)

    def _bedtime_busy(self):
        """「有事」的判定 —— 逐条对应用户原话「除非有事（冒险，和我聊天等）」。

        ⚠️ **不含 `is_sleeping`**：白天的 5 分钟小憩（`max_sleep_idle_duration`）
        几乎必然覆盖 23:00，如果这里把"正在睡"当忙碌，就寝永远不会发生。
        就寝要做的是把小憩**升级**成就寝睡（见 `go_to_bed`），不是被它挡掉。
        """
        if getattr(self, 'game_state', {}).get('is_playing'):
            return True                       # 冒险 / 小游戏
        for attr in ('is_falling', 'is_recovering', 'is_splat', 'is_jumping',
                     'is_gravity_falling', '_is_being_dragged',
                     'is_following_mouse', 'is_watching_video'):
            if getattr(self, attr, False):
                return True
        if getattr(self, '_spell_stage', None) is not None:
            return True
        if getattr(self, '_hide_stage', None) is not None:
            return True
        dui = getattr(self, 'dialogue_ui', None)
        if dui is not None:
            try:
                if callable(getattr(dui, 'has_active_conversation', None)) \
                        and dui.has_active_conversation():
                    return True               # 正在聊天（有来有回 / 刚说完没静下来）
            except Exception as e:
                _log.debug("main 防御性异常（已忽略）: %s", e)
            try:
                if callable(getattr(dui, '_is_user_inputting', None)) \
                        and dui._is_user_inputting():
                    return True               # 用户正在打字
            except Exception as e:
                _log.debug("main 防御性异常（已忽略）: %s", e)
            if getattr(dui, '_ai_inflight', False):
                return True                   # 模型回复在途
        return False

    def go_to_bed(self):
        """回房间 + 就寝。返回 True 表示这一晚的就寝动作已执行。

        ★ 本函数服务**桌宠本人**（他住 `BEDTIME_HOME_SCENE` = 桌面）。
          NPC 的就寝是另一条路（`_npc_roam_sleep`，逐人决策）—— 见常量处声明。

        · 场景切换复用既有 `self.scene.switch()`（不新开通道、不绕过世界门控）；
        · 落点复用待机窝点（屏幕底部 · 快捷栏上沿）——"回房间"在视觉上就是
          走到屏幕下方他的位置躺下；
        · 已经在睡（白天小憩）⇒ 只**升级**成"就寝睡"，不重放一次入睡台词。
        """
        self._exit_idle_lounge("就寝")
        home = getattr(self, 'BEDTIME_HOME_SCENE', 'desktop')
        try:
            if getattr(self, 'current_scene', None) != home:
                ok = bool(self.scene.switch(home))
                _log.info("[就寝] 回房间 %s -> %s（%s）", getattr(self, 'current_scene', None),
                          home, "成功" if ok else "切换未成功，仍就地就寝")
        except Exception as e:
            _log.warning("[就寝] 回房间失败（忽略，就地就寝）: %s", e)
        # 走到窝点（快捷栏上沿）再睡
        try:
            perch = self._lounge_perch_point()
            if perch is not None:
                self.move(perch)
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
        if getattr(self, 'is_sleeping', False):
            # 已经是小憩睡 ⇒ 只升级标记，不重放入睡台词
            self._bedtime_sleep = True
            # ★ 第91轮：升级路径也要补"入睡日期"，否则跨天闸拿到 None ⇒ 永不自动醒。
            import datetime as _dt
            self._bedtime_sleep_date = _dt.datetime.now().date()
            _log.info("[就寝] 由小憩升级为就寝睡")
        else:
            self.enter_sleep_mode(bedtime=True)
        return True

    def _bedtime_tick(self, now=None):
        """就寝判定（节流 BEDTIME_CHECK_INTERVAL 秒调一次）。返回 True = 本次执行了就寝。"""
        try:
            if not getattr(self, 'BEDTIME_ENABLED', True):
                return False
            now_ts = time.time() if now is None else float(now)
            # 节流：窗口 ±10 分钟，5 秒一次足够
            if now_ts - float(getattr(self, '_last_bedtime_check', 0.0)) \
                    < float(getattr(self, 'BEDTIME_CHECK_INTERVAL', 5.0)):
                return False
            self._last_bedtime_check = now_ts

            import datetime as _dt
            dt_now = _dt.datetime.fromtimestamp(now_ts)

            # ---- ① 早上自动醒（**只**对"就寝睡"生效；小憩不自动醒）----
            # ★★★ 第91轮修复（真机日志实锤）：**必须再加一道"跨过一天"的日期闸**。
            #   就寝时刻是 23:00±10 分（BEDTIME_HOUR=23 / JITTER=10），而醒来的判据只有
            #   `hour >= BEDTIME_WAKE_HOUR(7)` —— 22:58 入睡时 hour=22 本来就 >= 7
            #   ⇒ 入睡后**第一次** `_bedtime_tick`（5 秒后）就把自己叫醒。
            #   真机日志（第89轮 launch_after_rollback.log）逐字：
            #     22:58:00 [就寝] 到点（目标 22:58），回房间睡觉
            #     22:58:00 [就寝] 由小憩升级为就寝睡
            #     22:58:05 [就寝] 早上 22 点，自动醒来      ← 同一分钟
            #   ⇒ "就寝睡"永远只持续 5 秒，夜间作息形同虚设。
            #   闸门口径：只有 `_bedtime_sleep_date`（入睡那天）**严格早于今天**才算
            #   "第二天早上"。跨零点也正确：23:05 入睡 → 次日 00:30 日期变了但
            #   hour=0 < 7 ⇒ 继续睡；次日 07:00 ⇒ 醒。同一天无论几点都不醒。
            _slept_on = getattr(self, '_bedtime_sleep_date', None)
            _next_morning = (_slept_on is not None) and (dt_now.date() > _slept_on)
            if getattr(self, '_bedtime_sleep', False) and getattr(self, 'is_sleeping', False) \
                    and _next_morning and dt_now.hour >= int(self.BEDTIME_WAKE_HOUR):
                _log.info("[就寝] 次日 %02d 点，自动醒来", dt_now.hour)
                self.wake_up()
                return False

            # ---- ② 到点就寝（每晚一次）----
            today = dt_now.strftime('%Y-%m-%d')
            if getattr(self, '_bedtime_fired_date', None) == today:
                return False
            date_obj = dt_now.date()
            target = self._bedtime_target_time(date_obj)
            # ★ 第248轮：窗口 = 「23:00 上下 10 分钟」= [base-jitter, base+jitter]。
            #   原来算成 `target + jitter`，而 target 本身已带 ±jitter ⇒ 最晚拖到 23:20。
            _base = _dt.datetime(date_obj.year, date_obj.month, date_obj.day,
                                 int(self.BEDTIME_HOUR), 0, 0)
            window_end = _base + _dt.timedelta(minutes=int(self.BEDTIME_JITTER_MINUTES))
            if dt_now < target:
                return False                      # 还没到今晚落点（窗口内随机、当日稳定）
            if dt_now > window_end:
                # 窗口已过（多半是"有事"占满了，或程序那时没运行）
                # ⇒ 记一笔今晚不再尝试，**不做"半夜补睡"**
                self._bedtime_fired_date = today
                _log.info("[就寝] 今晚（%s）窗口已过（%s 截止），不再补睡",
                          today, window_end.strftime('%H:%M'))
                return False
            if self._bedtime_busy():
                _log.debug("[就寝] 到点但「有事」（冒险/聊天中），本次推迟")
                return False                      # 窗口内继续等，不标记 fired
            # ★★★ 第149轮（§109.5 口径 1）：「显示切换只跟灵魂」。
            #   `current_scene` 就是「显示所在场景」（灵魂与他同址）。
            #   到点就寝走 `go_to_bed()` → `scene.switch(BEDTIME_HOME_SCENE)`：
            #   若此刻显示在别的场景，这一下会把画面**连显示一起拽回桌面**，
            #   而灵魂一步没动 —— 正是 §109.5 要禁的那一类。
            #   ⇒ 显示不在家时**不就寝**（今晚推迟）；等回到桌面、窗口内再走原逻辑。
            #   窗口过了仍是既有行为（记“不再补睡”）。
            #   ★ 只推迟、**不**标记 fired：窗口内每 tick 还会试，回桌面立刻生效。
            _home = getattr(self, 'BEDTIME_HOME_SCENE', 'desktop')
            _cur = getattr(self, 'current_scene', None)
            if _cur and _cur != _home:
                if getattr(self, '_bedtime_defer_logged', None) != _cur:
                    self._bedtime_defer_logged = _cur
                    _log.info("[就寝] 显示在 %s（≠ %s）：不切显示，回桌面再睡",
                              _cur, _home)
                return False
            self._bedtime_fired_date = today
            _log.info("[就寝] 到点（目标 %s），回房间睡觉", target.strftime('%H:%M'))
            return bool(self.go_to_bed())
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
            return False

    def enter_sleep_mode(self, bedtime=False):
        # 进入睡眠状态
        self.is_sleeping = True
        self.is_moving = False
        # ★ 第52轮：睡觉优先于"待机窝着"（别一边睡着一边还惦记着窝点）
        self._exit_idle_lounge("进入睡眠")
        # ★ 第52轮：区分"就寝睡"与"小憩睡" —— 只有就寝睡才会在早上
        #   `BEDTIME_WAKE_HOUR` 自动醒（见 `_bedtime_tick`）。
        self._bedtime_sleep = bool(bedtime)
        # ★★★ 第91轮：记下**入睡那天**，供 `_bedtime_tick` ① 的"跨天闸"使用。
        #   没有它的话 `hour >= BEDTIME_WAKE_HOUR(7)` 在 22:58 入睡时**立刻**成立
        #   ⇒ 睡 5 秒就醒（真机日志实锤，详见 `_bedtime_tick` 注释）。
        if bedtime:
            import datetime as _dt
            self._bedtime_sleep_date = _dt.datetime.now().date()
        # 清理睡眠迷糊状态
        for attr in ('_sleep_stir_time', '_sleep_stir_count'):
            if hasattr(self, attr):
                delattr(self, attr)
        # ★★ 第91轮修复（用户口径）：「**我记得他睡觉的这个动画不是这个吧，用另一个**」。
        #   原来这里播的是 `"idle"`（睁眼站着待机）—— 所以用户看到的是**站着不动**，
        #   也就是他说的"站桩"。而 `sprite_loader` 里**早就登记了 `"sleep"` 组**
        #   （`spr_ralsei_walk_down_sleep_*`，闭眼 + 头顶 zzz）却从未被调用 —— 是死数据。
        #   `force=True`：睡眠是状态切换，必须无视冷却期直接切过去。
        #   ⚠️ 只改这里**不够**：`update_animation`（另一个 167ms 定时器）没有 is_sleeping
        #   分支，会落进"静止分支"算出 idle 并以 `force=True` 覆盖回来。
        #   那一处已在第91轮一并补上 `elif self.is_sleeping: new_animation = "sleep"`。
        self.change_animation("sleep", force=True)  # force=True 确保即使冷却期内也切换
        # ★★ 第52轮：`zzz... 晚安，做个好梦！` 三句内置台词**已迁到事件通道**。
        #   用户口径逐字：「还有把他内置的对话去掉！！！！」／
        #   「记住，聊天系统全权由7B接管，别放内置对话了，太木讷了」。
        #   `pool=None` = 不给内置台词（AI 不可用就安静地睡，而不是甩一句写死的 zzz）。
        #   ⚠️ 本模块**不能**用 `_log_()`（那是 hide_controller 的私有方法），
        #   本文件用的是模块级 `_log`。
        try:
            self.speak_event("sleep_enter", None, "sleepy")
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
        # 重置各种状态
        self.is_watching_video = False
        self.is_moving = False
        self.is_jumping = False
        self.is_falling = False
        self.idle_timer = 0
        self.max_idle_duration = 3600.0  # 睡眠1小时
    
    def check_entertainment_needs(self):
        # 检查Ralsei自己的娱乐需求
        # 修复（guard）：睡眠中 / 游戏中 / 被拖拽中不插话（update_ai 每 3 秒调用，
        # 30% 概率会频繁打断）；对话框不可见时也不建议（避免突然弹窗）。
        try:
            if getattr(self, 'is_sleeping', False):
                return
            if getattr(self, 'game_state', {}).get('is_playing'):
                return
            if getattr(self, '_is_being_dragged', False):
                return
            if not self.dialogue_ui.isVisible():
                return
            # 正在给用户打字（含 AI 思考/回复中）不插话，避免打断当前消息
            if getattr(self.dialogue_ui, 'is_typing', False):
                return
            # ★ 第248轮：正在聊天中也不插话（有来有回 / 刚说完没静下来）
            if callable(getattr(self.dialogue_ui, 'has_active_conversation', None)) \
                    and self.dialogue_ui.has_active_conversation():
                return
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("main 防御性异常（已忽略）: %s", e)
        import random
        
        # 如果正在观看视频，检查是否结束
        if self.is_watching_video:
            elapsed = time.time() - self.video_start_time
            if elapsed > self.max_idle_duration:
                self.stop_watching_video()
            return
        
        # 根据时间和情绪决定是否需要娱乐
        if random.random() < 0.3:  # 30%的概率
            # 检查视频应用，有机会观看视频
            if random.random() < 0.5:  # 50%的概率选择视频娱乐
                self.check_video_apps()
            # ★ 第248轮：删掉罐头"娱乐建议"else 分支 —— 用户口径「内置对话全删，
            #   聊天系统全权由 AI 接管」，那几句写死的 add_dialogue 是漏网的罐头。
    
    def tell_joke(self):
        # 讲笑话功能
        jokes = [
            "为什么程序员总是分不清万圣节和圣诞节？因为 Oct 31 == Dec 25！",
            "我有一个关于算法的笑话，但它太复杂了，只有O(log n)的人能听懂。",
            "为什么电脑喜欢吃零食？因为它们有很多字节！",
            "为什么Ralsei喜欢在电脑上玩？因为他是个像素宠物！",
            "什么东西有键盘却不能打字？答案是钢琴！",
            "为什么书总是很有意见？因为它们有很多页（意见）！"
        ]
        import random
        joke = random.choice(jokes)
        self.dialogue_ui.add_dialogue("ralsei", joke, "happy")
        self.dialogue_ui.show_dialogue()
    
    def suggest_game(self):
        # 推荐游戏功能
        games = [
            "要不要玩个猜数字游戏？我想一个1-100的数字，你猜猜看！",
            "我们来玩石头剪刀布吧！你出什么？",
            "想不想玩2048游戏？这是个很有趣的数字游戏！",
            "要不要玩个文字游戏？我们轮流说一个词，必须以上一个词的最后一个字开头！",
            "我们来玩猜谜语吧！我出谜面，你猜谜底！"
        ]
        import random
        game = random.choice(games)
        self.dialogue_ui.add_dialogue("ralsei", game, "excited")
        self.dialogue_ui.show_dialogue()
    
    @monitor_performance
    def update_ai(self):
        # 更新AI状态
        self.pet_ai.update_state()
        
        # 检查Ralsei自己的娱乐需求
        self.check_entertainment_needs()
        
        # 本地 AI 状态轮询（协议留白端口）：
        # - HTTPLocalAI 默认骨架 / LocalAIStub 的 commands_endpoint 为 None，
        #   get_commands() 返回 None → 不发起任何轮询。
        # - 因此启用本地对话模型（Ollama / OpenAI 兼容，走 chat_with_ai 对话）后，
        #   不会每 3 秒 10% 概率把系统状态塞给对话模型（排队+打扰），
        #   模型未运行/模型名错误时也不会再弹"不太舒服"的错误框。
        # - 只有自定义实现（register_provider 或子类覆盖 *_endpoint）声明了命令
        #   协议端点后，此轮询才会真正发送，并由 _handle_agent_commands 消费。
        try:
            _cli = getattr(self, 'api_client', None)
            if (_cli is not None and getattr(_cli, 'enabled', False)
                    and callable(getattr(_cli, 'get_commands', None))):
                _cmds = _cli.get_commands(self.get_system_info())
                if _cmds and isinstance(_cmds, dict):
                    self._handle_agent_commands(_cmds)
        except Exception as _e:
            _log.warning(f"[本地AI] 状态轮询异常(忽略，不影响运行): {_e}")

        # 本地 AI 行动驱动：让模型周期性地给 Ralsei 挑一个白名单动作
        # （跳舞/唱歌/散步/睡觉/说句话…）。一切失败静默回退规则行为。
        try:
            if getattr(self, 'ai_driver', None) is not None:
                self.ai_driver.tick(time.time())
        except Exception as _e:
            _log.warning(f"[本地AI] 行动驱动异常(忽略): {_e}")

    def _handle_agent_commands(self, cmds):
        """消费自定义 agent 返回的命令 dict（本地 AI 协议留白处的接收端）。

        结构约定（与 api_client 文档一致）：
            {'reply': '想说的话',
             'commands': [{'action': ..., 'args': {...}}, ...]}
        - reply：直接让 Ralsei 说出来。
        - commands：逐个交给 api_client.execute_command() 处理；返回里带
          reply 时也说给用户。未约定的命令一律静默忽略，绝不崩溃。
        """
        try:
            reply = cmds.get('reply')
            if reply:
                self.dialogue_ui.add_dialogue("ralsei", str(reply), "happy")
                self.dialogue_ui.show_dialogue()
            for c in cmds.get('commands') or []:
                if not isinstance(c, dict):
                    continue
                try:
                    res = self.api_client.execute_command(c)
                except Exception:
                    res = None
                if res and isinstance(res, dict) and res.get('reply'):
                    self.dialogue_ui.add_dialogue("ralsei", str(res['reply']), "happy")
                    self.dialogue_ui.show_dialogue()
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("main 防御性异常（已忽略）: %s", e)
        
    @monitor_performance
    def update_stats(self):
        # 更新精力和饥饿度
        self.energy_hunger.update_stats()
        # 更新情绪状态
        self.emotion_system.update()
        # 更新记忆系统
        self.memory_system.update()
        # 更新社交成长系统
        # 根据情绪更新动画
        self.update_animation_by_emotion()
        # 文字游戏（石头剪刀布/猜数字）超时自动结束：
        # 修复边界——游戏进行中玩家若关闭对话框不再输入，game_state.is_playing 会
        # 一直为 True，触发 _agent_busy_flags/_in_critical 让 Ralsei 永久静止不动。
        # 5 分钟无输入自动结束并复位。
        try:
            _gs = self.game_state
            if _gs.get('is_playing'):
                _gt = _gs.get('game_type')
                if _gt in ('rock_paper_scissors', 'guess_number'):
                    _started = _gs.get('started_at', 0.0)
                    if time.time() - _started > 300.0:
                        _log.debug(f"[游戏] {_gt} 超过 5 分钟无输入，自动结束")
                        if _gt == 'rock_paper_scissors':
                            self.end_rock_paper_scissors()
                        else:
                            self.end_guess_number()
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("main 防御性异常（已忽略）: %s", e)
        
    def update_animation_by_emotion(self):
        """已废弃的"情绪自动切换动画"入口 —— 现在什么都不做（保留空实现以便不改调用点）。

        用户要求（第八轮）："确保所有特殊动画，也就是除了走路，跑步，待机这几个动画，
        其余的都只交给 AI 判断是否播放，别和抽风似的突然一下。"

        原实现里有两条**非 AI** 的特殊动画入口：
          · 情绪 → 动画映射（`emotion_system.get_animation_for_emotion`），强度 >20 就切；
          · `random.random() < 0.1` 的 10% 随机 `force=True` 切换。
        两者都会在宠物站着不动时突然切到 dance / sing / curtsy / sleep / hug / victory…
        —— 正是用户说的"抽风似的突然一下"。（强度 >50 时还是 force 硬切，
        会把走路/一次性动画一起打断。）

        现在：情绪照常累计与衰减（`emotion_system` 不依赖本函数），但**不再驱动动画**。
        特殊动画只允许两个来源：
          1) 本地 AI 决策（ai_driver → play_animation_once）；
          2) 用户的显式交互（右键菜单、抚摸/戳一戳等点击事件）。
        本函数保留为空实现，是为了不动 update 循环里的调用点。
        """
        return

    # ==============================================================
    # 自主开口（AI 接管）—— 第六轮
    #   用户要求：删掉"系统里自带的对话"，全权交给 AI；10 分钟内最多主动说 1 次。
    #   已删除的内置台词入口：
    #     · dialogue_system.should_initiate_conversation / initiate_conversation
    #       （模板库随机台词）
    #     · 17 个办公检查 check_browser_windows … check_work_life_balance
    #     · check_excel_table_needs / check_weather_response / check_interesting_files
    #   现在只剩一条通道 start_autonomous_speech()：让本地 AI 生成一句话。
    #   AI 未启用 / 请求失败 / 返回空 → **保持沉默**，绝不回落内置台词。
    # ==============================================================
    AUTONOMOUS_SPEECH_MIN_INTERVAL = 600.0  # 自主开口最小间隔：10 分钟
    # ★ 第247轮（借鉴 Lysmor 的 initiative_chat_policy / proactive_outcome /
    #   initiative_engine.derive_open_loop / recall._maybe_nudge）：主动开口除了
    #   10 分钟最小间隔，还要有"节律"与"分寸"——
    #     · 安静时段（本地 23:00–08:00）不主动开口（他在睡，人也在休息）；
    #     · 每日上限（6 次）：再闲也不刷屏；
    #     · 用户刚活跃（5 分钟内发过话/点过他）让位；
    #     · 被忽略退避：上一次主动开口宽限期内用户没搭理 ⇒ 下次间隔翻倍（最多 ×8），
    #       用户一开口就复位（"别太主动"）；
    #     · 未完成话题：上一句问出去还没被回的，下次开口优先接着问；
    #     · 「忽然想起」：冷却期外把一条重要记忆带进主动开口的素材里。
    AUTONOMOUS_QUIET_START = 23
    AUTONOMOUS_QUIET_END = 8
    AUTONOMOUS_MAX_PER_DAY = 6
    AUTONOMOUS_USER_ACTIVE_GAP = 300.0
    AUTONOMOUS_IGNORE_GRACE = 300.0      # 开口后多久没回算"被忽略"
    AUTONOMOUS_IGNORE_MULT = 2.0
    AUTONOMOUS_IGNORE_MAX_MULT = 8.0
    AUTONOMOUS_OPEN_LOOP_MAX_AGE = 6 * 3600.0
    AUTONOMOUS_NUDGE_MIN_SALIENCE = 0.8
    AUTONOMOUS_NUDGE_COOLDOWN = 1800.0

    # 待机动画（idle 的 5 帧循环）启动门限：必须**原地静止**满这么久才播。
    # 用户要求："待机动画要在原地不动3分钟以上才会播放哦，而不是停止就播"。
    # 单位秒；idle_timer 由 update_movement 维护，移动时清零。
    IDLE_LOOP_MIN_SECONDS = 600.0  # ★ 第51轮：10 分钟（用户口径「他待机只会在静止超过10分钟后触发」）

    # ==============================================================
    # ★★ 第52轮：「待机（窝着）」状态
    #   用户口径逐字：
    #     「他这一直站着不动是什么情况，像贴图似的，而且就算静止不动那也要来屏幕底下
    #       那个快捷栏上面待着吧，就偶尔聊几句天这样的感觉」
    #
    #   ❗先修**根因**（不然上面那句"待机只会在静止超过10分钟后触发"是句空话）：
    #     判据 `_idle_loop_active = idle_timer >= IDLE_LOOP_MIN_SECONDS` 在真机上
    #     **恒为假** —— `update_movement` 的空闲分支只要休息满 `max_idle_duration`
    #     就会调 `randomize_movement_pattern()` 并把 `idle_timer` 清零
    #     （见 2936~2954 行），而 `max_idle_duration` 被随机成 **2~12 秒**
    #     （见 `randomize_movement_pattern`）。⇒ `idle_timer` 最多涨到 ~12s，
    #     **永远够不到 600s** ⇒ "待机动画"结构性地从未播放过，宠物永远定格在
    #     最初那一帧站姿 —— 这正是用户看到的"像贴图似的"。
    #     （第51轮曾据此把休息时长从 25s 缩到 12s，方向是反的：休息越短、
    #       `idle_timer` 被清零得越勤，门限越不可能达成。）
    #
    #   ⇒ 判据改用「**距上次用户互动**已满多久」——这个量不会被自主漫游清零；
    #     并在进入待机后**关掉随机漫游**（否则刚坐下就又被赶走）。
    #
    #   进入后做什么：
    #     ① 走到「屏幕底部 · 任务栏（快捷栏）上沿之上」待着（用户原话）；
    #     ② 切到待机动画（idle 的 5 帧循环）；
    #     ③ "偶尔聊几句"沿用既有通道 `start_autonomous_speech`（10 分钟一次），
    #        **不新开第二条说话通道**；
    #     ④ 一有用户互动（或睡眠/游戏/拖拽等忙碌状态）立刻退出待机。
    # ==============================================================
    IDLE_LOUNGE_ENABLED = True
    IDLE_LOUNGE_AFTER_SECONDS = 600.0    # 与 IDLE_LOOP_MIN_SECONDS 同口径（10 分钟）
    IDLE_LOUNGE_PERCH_X_RATIO = 0.72     # 窝点横向位置：所在屏的 72% 处（偏右，不压桌面图标区）

    # ==============================================================
    # ★★ 第52轮：就寝（回房间睡觉）
    #   用户口径逐字：
    #     「在晚上的时候他会自己回到自己的房间里除非有事（冒险，和我聊天等），
    #       要他就会在晚上11点左右（也就是上下10分钟）的时候回去睡觉」
    #
    #   口径拆解（逐句对应）：
    #     · "晚上11点左右（上下10分钟）" ⇒ 触发窗口 = 23:00 ± `BEDTIME_JITTER_MINUTES`。
    #       每晚的落点**随机但当日稳定**（用日期做种）：否则天天同一秒回房，
    #       机械得像定时器崩了；日期内稳定是为了"同一晚多次 tick 不会算出不同时刻"。
    #     · "除非有事（冒险，和我聊天等）" ⇒ 窗口内只要处于忙碌状态就**推迟**
    #       （`_bedtime_busy()`：游戏/冒险、正在聊天/用户在打字、物理过程、拖拽…）。
    #       窗口过完还没空 ⇒ **当晚就不睡了**，不做"半夜补睡"（那是另一种吓人）。
    #     · "回到自己的房间里" ⇒ 走既有 `self.scene.switch()` 回 `BEDTIME_HOME_SCENE`。
    #       ★ 本项目的桌宠"家"就是**桌面**（`_index.json` 的 `default_scene`）。
    #         要改成某个城堡房间（如 `ch2.ralsei_room.dw_ralsei_castle_2f`）只改这一个
    #         常量——但**未经用户确认不擅自选**（已在第52轮报告里列为待裁定）。
    #       ★★★ 第80轮：**这一段只管桌宠本人**。NPC 的就寝走**逐人决策**
    #         （`npc_intent.choose_sleep_scene` → `main._npc_roam_sleep`），
    #         与本常量**无关** —— 旧的「NPC 也回 `BEDTIME_HOME_SCENE`」口径已废弃。
    #     · 早上 `BEDTIME_WAKE_HOUR` 自动醒；**只对"就寝睡"生效**，
    #       白天的 5 分钟小憩不自动醒（那样会变成"刚躺下就起来"）。
    # ==============================================================
    BEDTIME_ENABLED = True
    BEDTIME_HOUR = 23
    BEDTIME_JITTER_MINUTES = 10          # 23:00 ± 10 分钟
    BEDTIME_WAKE_HOUR = 7
    BEDTIME_HOME_SCENE = 'desktop'       # "他的房间"（本项目的家＝桌面）
    #: ★★★ 旧口径废弃声明（第80轮，用户裁决 ③「**废除**」）：
    #:   本常量**只服务桌宠本人**（`go_to_bed()` 读它；他住在桌面 = `_index.json`
    #:   的 `default_scene`）。
    #:   **NPC 完全不适用** —— NPC 的「今晚睡哪」是**逐人决策**，真源 =
    #:   `npc_intent.choose_sleep_scene()`（L4：不硬性回家，熟人够熟可睡朋友家），
    #:   经 `main._npc_roam_sleep` 注入 `npc_roam.step(sleep_fn=...)`。
    #:   ⇒ 别再往这里加 NPC 相关分支；改 NPC 就寝请改 `choose_sleep_scene`。
    BEDTIME_CHECK_INTERVAL = 5.0         # 判定节拍（秒）；窗口 ±10 分钟，5s 精度绰绰有余

    def _autonomous_daily_count(self, now=None, bump=False):
        """第247轮：今日（本地日期）已自主开口几次；跨天自动清零。"""
        try:
            now = float(now if now is not None else time.time())
            day = time.strftime('%Y-%m-%d', time.localtime(now))
            if getattr(self, '_autonomous_day', None) != day:
                self._autonomous_day = day
                self._autonomous_count = 0
            if bump:
                self._autonomous_count = int(getattr(self, '_autonomous_count', 0) or 0) + 1
            return int(getattr(self, '_autonomous_count', 0) or 0)
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
            return 0

    def note_user_active(self):
        """第247轮（借鉴 Lysmor proactive_outcome）：用户真的有过互动 —— 退避清零。

        由「点他 / 拖他」与 `dialogue_ui._note_memory`（用户发言）调；用户一开口，
        连续被忽略的计数就归零（"他搭理我了，下回不用那么小心翼翼"）。
        """
        try:
            _now = time.time()
            self._last_user_active_time = _now
            # ★ 第248轮：用户发话也算互动 —— 原来只有"他回完话"才刷新
            #   `last_interaction_time`（AI 思考中 / 规则回复 / 失败时不刷新）。
            self.last_interaction_time = _now
            self._proactive_ignored = 0
            self._proactive_pending = False
            self._proactive_settled_for = getattr(self, '_last_autonomous_speech_time', None)
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)

    def _note_proactive_outcome(self, now=None):
        """第247轮（借鉴 Lysmor proactive_outcome）：结算上一次主动开口的结果。

        上一次开口之后，宽限期内（`AUTONOMOUS_IGNORE_GRACE`）用户**有没有回过话**
        （`_proactive_pending` 还挂着 ⇒ 没回）：
          · 没回 ⇒ `_proactive_ignored += 1`（下次间隔 ×2，最多 ×8）；
          · 回过 ⇒ `note_user_active()` 里已经清零。
        同一次开口只结算一次（`_proactive_settled_for`），15 秒一拍轮询不会重复计数；
        宽限期内不结算（要给对方留回话的余地）。
        """
        try:
            last = getattr(self, '_last_autonomous_speech_time', None)
            if last is None:
                return 0
            if getattr(self, '_proactive_settled_for', None) == last:
                return int(getattr(self, '_proactive_ignored', 0) or 0)
            now = float(now if now is not None else time.time())
            if (now - float(last)) < float(getattr(self, 'AUTONOMOUS_IGNORE_GRACE', 300.0)):
                return int(getattr(self, '_proactive_ignored', 0) or 0)
            self._proactive_settled_for = last
            if getattr(self, '_proactive_pending', False):
                self._proactive_ignored = int(getattr(self, '_proactive_ignored', 0) or 0) + 1
            self._proactive_pending = False
            return int(getattr(self, '_proactive_ignored', 0) or 0)
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
            return 0

    def _open_loop_question(self, now=None):
        """第247轮（借鉴 Lysmor initiative_engine.derive_open_loop）：未完成的话题。

        他上一句问出去、对方还没回（`dialogue_ui.get_ai_history()` 最后一条是
        assistant 且以问号收尾）⇒ 返回那句问话（≤60 字）；否则 ''。
        太久（`AUTONOMOUS_OPEN_LOOP_MAX_AGE`）不算 —— 早就翻篇了，不能隔夜追着问。
        """
        try:
            dui = getattr(self, 'dialogue_ui', None)
            hist = dui.get_ai_history() if dui is not None else None
            if not hist:
                return ''
            _role, _text = hist[-1][0], hist[-1][1]
            if _role != 'assistant':
                return ''
            s = str(_text or '').strip()
            if not s or s[-1] not in ('？', '?'):
                return ''
            now = float(now if now is not None else time.time())
            _at = float(getattr(dui, '_last_activity', 0.0) or 0.0)
            if _at and (now - _at) > float(getattr(self, 'AUTONOMOUS_OPEN_LOOP_MAX_AGE', 21600.0)):
                return ''
            return s[:60]
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
            return ''

    def _maybe_recall_nudge(self, now=None):
        """第247轮（借鉴 Lysmor recall._maybe_nudge）：主动开口时「忽然想起」一件重要的事。

        从关键记忆里挑一条 `salience >= AUTONOMOUS_NUDGE_MIN_SALIENCE`、不是内在活动、
        没被取代、最久没被"忽然想起"过的；冷却期外才挑，挑中就记 `nudged_at`。
        没有就返回 ''（宁可不提，不硬编）。
        """
        try:
            now = float(now if now is not None else time.time())
            if (now - float(getattr(self, '_last_recall_nudge_time', 0.0) or 0.0)) < float(
                    getattr(self, 'AUTONOMOUS_NUDGE_COOLDOWN', 1800.0)):
                return ''
            ms = getattr(self, 'memory_system', None)
            keys = getattr(ms, 'keys', None) if ms is not None else None
            if not keys:
                return ''
            _floor = float(getattr(self, 'AUTONOMOUS_NUDGE_MIN_SALIENCE', 0.8))
            best, best_key = None, None
            for k in keys:
                try:
                    if str(k.get('kind')) == 'inner' or k.get('superseded'):
                        continue
                    _sal = float(k.get('salience', 0.0) or 0.0)
                    if _sal < _floor:
                        continue
                    # 先"最久没被忽然想起过"（没想过 = 0 排最前），再按显著度轮换
                    _rank = (float(k.get('nudged_at') or 0.0), -_sal,
                             float(k.get('t') or 0.0))
                    if best_key is None or _rank < best_key:
                        best, best_key = k, _rank
                except Exception:
                    continue
            if best is None:
                return ''
            self._last_recall_nudge_time = now
            best['nudged_at'] = now
            try:
                ms.autosave()
            except Exception as e:
                _log.debug("main 防御性异常（已忽略）: %s", e)
            return str(best.get('text') or '')[:40]
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
            return ''

    def _can_speak_now(self):
        """此刻开口是否"合时宜"（硬条件，与频率无关）。"""
        try:
            if self.is_sleeping:
                return False
            if getattr(self, 'game_state', {}).get('is_playing'):
                return False
            # 正在进行物理/交互过程时插话很突兀
            for attr in ('is_falling', 'is_recovering', 'is_splat',
                         'is_jumping', 'is_gravity_falling',
                         '_is_being_dragged', 'is_following_mouse'):
                if getattr(self, attr, False):
                    return False
            dui = self.dialogue_ui
            if hasattr(dui, '_is_user_inputting') and dui._is_user_inputting():
                return False          # 用户正在打字，绝不打断
            if getattr(dui, '_ai_inflight', False):
                return False          # 已有一个 AI 请求在飞
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
            return False
        return True

    def _autonomous_speech_allowed(self):
        """自主开口闸门：合时宜 + 距上次自主开口 ≥ 10 分钟 + **不在聊天中途**。"""
        if not self._can_speak_now():
            return False
        # 用户要求（第九轮）："确保那个 10 分钟自动触发一次聊天的机制不会打断
        # 当前进行的聊天。" —— 只要正在聊天（刚有来有回 / 模型还在回 / 用户在
        # 打字 / 静置不超过 150 秒），自主开口就让位。用户主动点"聊天"走的是
        # user_requested 分支，不受这条限制。
        try:
            dui = self.dialogue_ui
            if callable(getattr(dui, 'has_active_conversation', None)) \
                    and dui.has_active_conversation():
                _log.debug("[自主对话] 正在聊天中，本次不插话")
                return False
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
        now = time.time()
        # ★ 第247轮：安静时段（本地小时）不主动开口
        try:
            _hr = int(time.localtime(now).tm_hour)
            _qs = int(getattr(self, 'AUTONOMOUS_QUIET_START', 23))
            _qe = int(getattr(self, 'AUTONOMOUS_QUIET_END', 8))
            if _qs != _qe:
                # 跨零点（23→8）：≥23 或 <8；不跨零点：[_qs, _qe)
                _quiet = ((_hr >= _qs or _hr < _qe) if _qs > _qe
                          else (_qs <= _hr < _qe))
                if _quiet:
                    return False
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
        # ★ 第247轮：用户刚活跃（发过话 / 点过他）⇒ 让位
        _ua = getattr(self, '_last_user_active_time', None)
        if _ua is not None and (now - float(_ua)) < float(
                getattr(self, 'AUTONOMOUS_USER_ACTIVE_GAP', 300.0)):
            return False
        # ★ 第247轮：结算上一次主动开口的结果（没回 ⇒ 连续忽略 +1 ⇒ 间隔翻倍）
        #   （轻宿主桩没有这两个方法 ⇒ getattr 兜底，老夹具零改动也能跑）
        _settle = getattr(self, '_note_proactive_outcome', None)
        if callable(_settle):
            _settle(now)
        # ★ 第247轮：每日上限（本地日期）
        _cnt = getattr(self, '_autonomous_daily_count', None)
        if callable(_cnt) and _cnt(now) >= int(
                getattr(self, 'AUTONOMOUS_MAX_PER_DAY', 6)):
            return False
        last = getattr(self, '_last_autonomous_speech_time', None)
        interval = float(getattr(self, 'AUTONOMOUS_SPEECH_MIN_INTERVAL', 600.0))
        _ign = int(getattr(self, '_proactive_ignored', 0) or 0)
        try:
            _mult = min(float(getattr(self, 'AUTONOMOUS_IGNORE_MAX_MULT', 8.0)),
                        float(getattr(self, 'AUTONOMOUS_IGNORE_MULT', 2.0)) ** _ign)
        except Exception:
            _mult = 1.0
        if last is not None and (now - last) < interval * _mult:
            return False
        return True

    def start_autonomous_speech(self, reason="idle", user_requested=False):
        """开口的唯一入口：让 AI 生成一句话。

        - user_requested=False（自主触发）：受 10 分钟闸门限制；
        - user_requested=True（用户主动点"聊天"）：只做合时宜性检查，不计入闸门。
        返回 True 表示已发起，False 表示本次不开口。
        注意：AI 不可用时**什么都不说**——这是刻意设计（用户要求"全权由 AI 接管"）。
        """
        if user_requested:
            if not self._can_speak_now():
                return False
        elif not self._autonomous_speech_allowed():
            return False
        if not getattr(self, 'api_enabled', False) or not hasattr(self, 'chat_with_ai'):
            _log.debug("[自主对话] 未启用本地 AI，保持沉默（不回落内置台词）")
            return False

        # 立即计时：无论 AI 是否返回，都不应该在 10 分钟内再试，避免请求风暴
        if not user_requested:
            self._last_autonomous_speech_time = time.time()
            _bump = getattr(self, '_autonomous_daily_count', None)
            if callable(_bump):
                _bump(bump=True)
        _log.debug(f"[自主对话] 触发（reason={reason}, user_requested={user_requested}）")

        if user_requested:
            prompt = (
                "（对方主动来找你聊天了，你先开口打个招呼吧。"
                "简短地说一句话即可，只输出这一句话。）"
            )
        elif reason == 'jump_blocked':
            # ★★★ 第164轮：用户口径「无中途落脚那就**放弃或向用户求助**」。
            #   只有这一个 reason 走专用文案，其余分支一字不动（不动既有对话链）。
            #   措辞刻意"口语 + 短"，避免变成解释说明书（人设线要求）。
            prompt = (
                "（你想过去，但那边太高或者太远，你跳不过去。"
                "就着这件事说一句很短的口语，像自言自语那样——"
                "可以带一点不甘心，别解释原因，别说教。只输出这一句话。）"
            )
        else:
            # ★ 第247轮：有未完成话题（上一句问出去还没被回）就接着问；否则看有没有
            #   值得"忽然想起"的重要记忆。两者都没有 ⇒ 与旧版逐字相同。
            _hint = ''
            _oq_fn = getattr(self, '_open_loop_question', None)
            _oq = _oq_fn() if callable(_oq_fn) else ''
            if _oq:
                _hint = ("（你上一句问的是「%s」，对方还没回你。可以顺着这个问题轻轻接一句，"
                         "或者换个说法再问问。）" % _oq)
            else:
                _nd_fn = getattr(self, '_maybe_recall_nudge', None)
                _nd = _nd_fn() if callable(_nd_fn) else ''
                if _nd:
                    _hint = ("（你忽然想起：%s 如果自然的话可以提一句，别生硬复述。）" % _nd)
            prompt = (
                "（对方有一阵子没说话了。你可以主动开口，简短地说一句话——"
                "问问他好不好、说说你此刻的小心情，或者随口闲聊都行。"
                + _hint +
                "只输出这一句话，不要说别的；如果实在没什么想说的，就只回复一个「。」）"
            )

        def _on_reply(reply_text):
            # 先过公共输出护栏：去包裹引号 / 截掉自问自答续写 / 丢弃照抄 persona 示例
            # 的回复 / 超长截断（第十八轮统一到 _clean_ai_reply，与对话链路同一套规则）
            #
            # 防御：这个回调是从工作线程（或测试桩对象）上调过来的，护栏本身出问题
            # 也**绝不能**让异常冒泡到调用方 —— 否则 start_autonomous_speech 里那个
            # 宽 except 会把"已发起"误判成 False（第六轮回归 B2/B3/B7/B8 曾因此全挂）。
            # 取不到护栏就退回最朴素的清洗。
            try:
                # 修复：原先未传 recent → _clean_ai_reply 第 2 步（车轱辘话判定）
                # 整步跳过，自主开口永远不会被判退重采样，与对话链路不一致。
                # 取法与对话链路同源：AI 历史里 role=='assistant' 的文本。
                _rec = []
                try:
                    _dui = getattr(self, 'dialogue_ui', None)
                    _hist = _dui.get_ai_history() if _dui is not None else []
                    _rec = [c for _r, c in _hist if _r == 'assistant']
                except Exception:
                    _rec = []
                # ★★ 128 续：自主开口/事件台词也走**同一个**闸门 —— 否则它会顺手用上
                #   上一条对话留下的那个值（可能是 True），变成"没用额度就放行"。
                set_head_hesitation_allowance(
                    getattr(self, '_hes_gap', 0) >= getattr(self, 'HES_ALLOW_GAP', 50))
                text = self._clean_ai_reply(reply_text, recent=_rec) or ""
            except Exception as e:
                _log.debug("main 防御性异常（已忽略）: %s", e)
                try:
                    text = (reply_text or "").strip().strip('"\'“”「」『』《》')
                except Exception:
                    text = ""
            if not text or text in ("。", "…", "。。。", "（保持沉默）"):
                _log.debug("[自主对话] AI 选择沉默或不可用，本次不开口")
                return
            # 压到「主动开口」的长度上限内，且**切点一定落在句末**（保留句末标点）。
            # ⚠️ 这里原来是「只保留第一句，避免模型长篇大论撑爆对话框」——第136轮**改了口径**，
            #   理由写清楚，别让后来的人以为是顺手改的：
            #     ① 那句注释的**目的**是防撑爆，而 40 字上限本身就独立保证了这一点
            #        （对话链的 `AI_REPLY_MAX_CHARS` 是 220，气泡容得下，40 更不是问题）；
            #     ② 「只取第一句」这个**手段**在真实语料上代价太大：第131轮 84 条真机回复里，
            #        修掉吊尾巴之后只剩 10~12 字（例：「听说被领导训了一顿？」），
            #        把"追问一句 / 补一句在意"这层人味整个砍掉 —— 而那正是主动搭话里最像人的部分；
            #     ③ 所以改成"能说几句就说几句，但必须说完整"，上限仍是 40。
            #   ⇒ 既有回归锁 `round6_verify B7`（原期望"只取第一句"）随之更新，
            #     它现在守的是**新的**契约（显示一次 / ≤40 字 / 切点落在句末），不是被删掉。
            #     逐条对照见 `code-quality-audit/第136轮-截断单一真源/_evidence/diag136c.txt`。
            # ★★ 第136轮：这段原来是**自己写的** 8 行（`for sep in ('\n','。','！','？','!','?')`
            #   + `if len(text) > 40: text = text[:40]`），和事件链的截断**从来就不是同一份**
            #   （sep 顺序不同、一个换行优先一个句号优先、一个有 MIN 规则一个没有）。
            #   第136轮实测它在 98 条真实回复上产生 **11 条吊尾巴**（断在"我在这边听"这种半句上）。
            #   现在统一走 `event_speech.fit_sentences`：**长度上限守住、切点一定落在句末**。
            #   两条链的长度上限仍有差别（有意保留）—— 主动搭话 40 字，事件反应 24 字。
            text = fit_sentences(text, AUTO_SPEAK_MAX_CHARS)
            if not text:
                return
            # 二次校验：AI 思考期间用户可能已经自己打开了对话/开始打字
            try:
                dui = self.dialogue_ui
                if hasattr(dui, '_is_user_inputting') and dui._is_user_inputting():
                    return
                face = "happy"
                try:
                    current_emotion, emotion_value = self.emotion_system.get_current_emotion()
                    face = self.emotion_system.get_face_for_emotion(
                        current_emotion, abs(emotion_value))
                except Exception:
                    pass
                dui.add_dialogue("ralsei", text, face)
                dui.show_dialogue()
                self.last_interaction_time = time.time()
                if not user_requested:
                    # ★ 第247轮：记下"这次主动开口在等对方回应"（闸门结算被忽略退避）
                    self._proactive_pending = True
            except Exception as e:
                _log.warning(f"[自主对话] 显示失败: {e}")

        try:
            self.chat_with_ai(prompt, _on_reply)
            return True
        except Exception as e:
            _log.debug(f"[自主对话] 发起失败，保持沉默: {e}")
            return False

    def check_initiate_dialogue(self):
        """每 15 秒轮询一次"要不要主动开口"。频率控制由
        start_autonomous_speech 的 10 分钟闸门负责（轮询故意留高频，
        以保证"刚好满 10 分钟"能尽快开口，而不是再等一个长周期）。"""
        self.start_autonomous_speech("timer")


    # ------------------------------------------------------------------
    # 事件台词（S7）：社交反应走 AI，短促反应保持罐头
    #
    # 改造前事件台词 100% 写死（`main.py` 131 处 `add_dialogue`），同一句反复出现
    # （连着摸三次都是「嘿嘿~ 好舒服呀！」）—— 这是"没活人味"最直观的来源。
    # 全量清单与「触发来源 × 文本性质」分类见
    # `code-quality-audit/人味改造-2026-09-18/_evidence/event_lines.txt`（可复算）。
    #
    # 档位表在 `modules/event_speech.EVENT_TIERS`（纯逻辑模块，无 Qt）。三档行为：
    #   ① 未登记为 AI 档 / `instant=True` / AI 不可用 → **立刻说罐头**（= 改造前行为）
    #   ② AI 档 → 发请求并**流式**打出来；`EVENT_SPEAK_FIRST_TOKEN_MS` 内连首字都没到
    #      才用罐头兜底（兜底只判"首字"，不判整句 —— 整句由打字机慢慢打）
    #   ③ 已经说过话之后，AI 的迟到回复不再补第二次 —— 一次事件只给一个气泡
    # 为什么"短促反应"必须留在罐头：摔落/甩飞要求 0 延迟，而且它是物理状态机的输出，
    # 交模型只会变慢变差（报告 §5 S7 的原则）。
    #
    # 为什么 AI 档要用**流式**（真机实测逼出来的，见 _evidence/s7_e2e_event.txt）：
    # 整句耗时 1.13~1.65s（中位 1.27s），而**首字** 0.79~0.90s（中位 0.81s）。
    # 不流式的话只有两条路 —— 让主人干等 1.3s 没反应，或把兜底时限放到 2.5s
    # （那已经不是"即时反应"了）。所以：框子先冒出来 + 打出「……」，
    # 首字一到就开始逐字冒字，兜底只负责"连首字都没有"这一种情况。
    # ------------------------------------------------------------------
    # 1200 而不是 900：首字实测最慢 0.90s，900ms 只留 0~60ms 余量 ——
    # 实测 8 次事件里有 1 次正好卡在 0.903s 被误判超时（落回罐头）。
    # 等待期已经在显示「……」（见 speak_event），放宽不会让人觉得"没反应"。
    EVENT_SPEAK_FIRST_TOKEN_MS = 1200     # 首字兜底时限（流式；整句不设限）
    EVENT_SPEAK_MIN_INTERVAL = 2.0        # 两次 AI 档事件的最小间隔（防连戳请求风暴）
    EVENT_SPEAK_MAX_CHARS = EVENT_MAX_CHARS   # 与模块共用同一份长度口径（不写第二份）

    def _event_speech_enabled(self):
        """事件台词是否走 AI（config: `api.event_speech`，**缺省开启**）。

        S7 总开关：关掉即回到"事件台词全部罐头"的改造前行为（改 config 即可，无需回滚代码）。
        """
        if not getattr(self, 'api_enabled', False):
            return False
        try:
            cfg = getattr(self, 'api_config', None) or {}
            if isinstance(cfg, dict) and 'event_speech' in cfg:
                return bool(cfg.get('event_speech'))
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
        return True

    def _pick_event_line(self, pool):
        """从罐头池里挑一句**最近没说过**的。

        改造前是 `random.choice(pool)`，而池子常常只有 3~4 句 → 连戳三次很容易撞同一句。
        去重窗口见 `event_speech.RecentLinePicker`。
        """
        try:
            picker = getattr(self, '_event_line_picker', None)
            if picker is not None:
                return picker.pick(pool)
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
        try:
            items = [x for x in (pool or []) if isinstance(x, str) and x.strip()]
            return random.choice(items) if items else ""
        except Exception:
            return ""

    # ---- 表演层：内在活动的停顿 / 表情配动画（第190轮续二）----
    #: 「想一想」用哪个动画演。★ `assets/animations.json` 里**没有** `think` 组，
    #:   逐个比对后最贴的是 `look_up`（4 帧 × 0.13s ≈ 0.52s，抬头发呆/好奇）。
    INNER_THINK_ANIM = 'look_up'
    #: 每条内在活动的停顿（毫秒）；多条累加但封顶，免得一句话等太久。
    INNER_PAUSE_MS = 420
    INNER_PAUSE_MAX_MS = 900

    def _event_say(self, text, face="happy", streamed=False):
        """事件台词显示的唯一出口（`add_dialogue` + `show_dialogue` 成对，只写一次）。

        `streamed=True` 表示这句话在流式期间**已经逐字显示在前台**了 →
        交给 `dialogue_ui.add_dialogue(..., _streamed=True)` 走"定格"而不是"从头重打"。

        ★★★ 第190轮续二（用户：`但一定要留时间如果有，那就用动画表示哦`）：
        这一句若带**内在活动**（`（想了想）` 这类已被删掉、且不说成旁白的括号），
        开口之前先停一下，有动画就用动画演 —— 原作的"想一想"是**占时间**的，
        字删了不代表可以不花时间，句子直接蹦出来会显得太急。
        """
        if not text:
            return False
        try:
            dui = getattr(self, 'dialogue_ui', None)
            if dui is None:
                return False
            # ★★ 内在活动：先"想一想"再开口。
            #   三个前置条件缺一不可：
            #     ① 这一句真有内在活动（`peek` 只看不取，重采样时还能再判）
            #     ② 不是 streamed —— 那种情况字已经在屏幕上了，没法再"先停一下"
            #     ③ 当前没在打字 —— 否则会跟正在播的那句抢屏（同拍连说会乱序）
            _n_inner = 0
            try:
                _n_inner = len(self.peek_pending_inner_acts())
            except Exception:
                _n_inner = 0
            if (_n_inner > 0 and not streamed
                    and not bool(getattr(dui, 'is_typing', False))):
                if self._event_say_after_thinking(text, face, dui, _n_inner):
                    return True
            dui.add_dialogue("ralsei", text, face, _streamed=bool(streamed))
            dui.show_dialogue()
            self.last_interaction_time = time.time()
            return True
        except Exception as e:
            _log.warning(f"[事件台词] 显示失败: {e}")
            return False

    def _event_say_after_thinking(self, text, face, dui, n_inner):
        """先演"想一想"（有动画就演），过一段再开口。

        返回 `True` = 已经接手（台词会在定时器到点后显示）；
        `False` = 没接手，调用方照常立即显示（动画/定时器都不可用时走这条）。

        ★ 为什么用 `QTimer.singleShot` 而不是拿动画的完成回调来驱动说话：
          动画可能被 `change_animation` 的状态锁拦下（`play_animation_once` 返回
          False），那样回调永远不来，台词就**永远不显示**了 —— 沉默是这里最坏的
          失败方式。定时器不依赖动画是否播成功，最坏情况只是"停顿有了、动画没演"。
        """
        try:
            delay = min(self.INNER_PAUSE_MS * max(1, int(n_inner)),
                        self.INNER_PAUSE_MAX_MS)
            # 有动画就顺手演一个（失败完全不影响台词）
            try:
                self.play_animation_once(self.INNER_THINK_ANIM, restore_to='idle')
            except Exception as e:  # noqa: BLE001
                _log.debug("[台词] 想一想动画没播成（不影响台词）: %s", e)

            def _speak():
                try:
                    dui.add_dialogue("ralsei", text, face)
                    dui.show_dialogue()
                    self.last_interaction_time = time.time()
                except Exception as e:  # noqa: BLE001
                    _log.warning(f"[事件台词] 延迟显示失败: {e}")

            QTimer.singleShot(int(delay), _speak)
            return True
        except Exception as e:  # noqa: BLE001
            _log.debug("[台词] 想一想停顿没建起来，退回立即显示: %s", e)
            return False

    def play_expression_anim(self, emotion, char_id=None):
        """表情配一段外部动画（用户：`角色做出表情的时候原作有些时候也会
        配合一些外部动画来加强表示`）。

        ★★★ 第196轮改口径（用户纠正：`每个角色在原作可是都有自己的动画的，
          为啥要用 ralsei 的啊`）：以前这里第一行是 `if char_id: return False`，
          理由是"让 Ralsei 的身体替别人做动作是错的"。**那个理由本身成立，
          但结论错了** —— 正确的做法不是"别人不演"，而是"别人用**自己的**身体
          和**自己的**帧演"。所以：
            · `char_id` 为空 → 走 Ralsei 老路径（下面这段**逐字未改**）
            · `char_id` 非空 → 交给 `npc_body_render.NpcBodyLayer.play_once`，
              在**他自己那个小窗**里播**他自己**的帧
        ★ 三重节制，缺一条都会变成"每句话都在抖"：
            ① 只有 `dialogue_ui.DialogueUI.EXPRESSION_ANIM` 里那几个强情绪有动画
            ② 同一个表情 `EXPRESSION_ANIM_COOLDOWN` 秒内不重复
            ③ 表情没变就不演（缩放重贴、连续同情绪都不该触发）
          NPC 分支的 ②③ 是**按人分开记**的（`_expr_anim_at_by`），
          否则 A 说一句、B 立刻接着说，B 就会被 A 的冷却挡掉。
        """
        if char_id:
            return self._play_npc_expression_anim(emotion, char_id)
        try:
            key = str(emotion or '').lower()
            table = getattr(getattr(self, 'dialogue_ui', None),
                            'EXPRESSION_ANIM', None) or {}
            name = table.get(key)
            if not name:
                return False
            now = time.time()
            if now - float(getattr(self, '_expr_anim_at', 0.0)) < \
                    float(getattr(getattr(self, 'dialogue_ui', None),
                                 'EXPRESSION_ANIM_COOLDOWN', 2.5)):
                return False
            if getattr(self, '_expr_anim_face', None) == key:
                return False
            self._expr_anim_at = now
            self._expr_anim_face = key
            return bool(self.play_animation_once(name, restore_to='idle'))
        except Exception as e:  # noqa: BLE001
            _log.debug("[表情动画] 跳过: %s", e)
            return False

    def _play_npc_expression_anim(self, emotion, char_id):
        """NPC 用自己的帧、在自己的窗口里演一段表情动作（第196轮）。

        ★ 拿不到能力/素材就**安静返回 False**：不借 Ralsei 的身体，
          也不拿别人的帧顶——画错人比不画更糟。
        ★ 渲染层还没建（没人可画）⇒ 直接 False，**不为了演一格动画去建整个池**。
        """
        try:
            layer = self.__dict__.get('_npc_body_layer')
            if layer is None or not callable(getattr(layer, 'play_once', None)):
                return False
            dui = getattr(self, 'dialogue_ui', None)
            cd = float(getattr(dui, 'EXPRESSION_ANIM_COOLDOWN', 2.5))
            key = str(emotion or '').strip().lower()
            now = time.time()
            by = self.__dict__.get('_expr_anim_at_by')
            if not isinstance(by, dict):
                by = {}
                self._expr_anim_at_by = by
            last = by.get(char_id)
            if last is not None:
                if (now - float(last[0])) < cd:
                    return False        # ② 同一个人的冷却
                if last[1] == key:
                    return False        # ③ 表情没变不演
            if not layer.play_once(char_id, key):
                return False
            by[char_id] = (now, key)
            return True
        except Exception as e:  # noqa: BLE001
            _log.debug("[表情动画/NPC] 跳过: %s", e)
            return False

    def _event_ai_ready(self, kind, instant=False):
        """这个事件能不能走 AI 档。任一条件不满足 → 走罐头，**绝不阻塞主人**。"""
        if instant or not self._event_speech_enabled():
            return False
        if tier_of(kind) != TIER_AI:
            return False
        dui = getattr(self, 'dialogue_ui', None)
        if dui is None:
            return False
        try:
            # 主人正在自己打字 → 别抢话
            if callable(getattr(dui, '_is_user_inputting', None)) and dui._is_user_inputting():
                return False
            # 主人那条请求还在路上（`_ai_inflight` 是 dialogue_ui 自己的状态位）→ 让路。
            # 这里**不能**用 `_ai_delta_sink` 判"对话在流式"：按 S8 的设计它收尾后
            # **故意不清空**，用它做门 = 开过一次流式之后所有事件永远走罐头
            # （写本套件时自查出来的；D22 就是钉这条的）。
            if getattr(dui, '_ai_inflight', False):
                return False
            # 屏幕上正有东西在流式打（对话的或上一个事件的）→ 别插进去
            if getattr(dui, '_streaming', False):
                return False
            # 等着回复（还在等首字）：事件台词会把它顶掉。
            # ★★ 第75轮改判据：原来靠"前台是「……」占位串"来判断，
            #    但用户裁定关掉思考占位 ⇒ 占位串不再出现 ⇒ 该判据**会恒假**
            #    （等回复时事件台词就能插进来，把对话框顶掉）。
            #    正解 = `dialogue_ui._ai_pending`（显式状态位，与显示内容解耦）。
            #    兼容：老版本没有这个属性时，退回原来的占位串判据。
            if getattr(dui, '_ai_pending', None) is None:
                if getattr(dui, 'typing_text', '') == getattr(
                        dui, 'AI_THINKING_PLACEHOLDER', None):
                    return False
            elif dui._ai_pending:
                return False
            # 上一个事件还在等 AI（没到兜底时限）→ 不叠加第二个请求
            if getattr(self, '_event_speaking', False):
                return False
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
            return False
        # 频率闸：快速连戳不该连发请求（超限就当场说罐头）
        last = getattr(self, '_event_speak_last', None)
        if last is not None and (time.time() - last) < self.EVENT_SPEAK_MIN_INTERVAL:
            return False
        return True

    def speak_event(self, kind, pool=None, face="happy", instant=False):
        """事件台词唯一入口（S7）。三档行为见本节开头。

        **`pool` 的两种语义（2026-09-19 用户决定「所有对话全权交给 AI」后新增）**
        * 传了 `pool=[...]`：保留**内置台词**，AI 不可用/超时/判退时说出来。
          （batch 1/2 的历史调用点都走这条，行为与改造前一致。）
        * **不传（`pool=None`）**：**不给内置台词** —— 说不了就**不说话**，
          宁可安静也不甩一句写死的台词。这是"全权交给 AI"的口径，
          新迁移的台词一律走这条。返回值同样是 `""`（"这次什么都没说"）。
        """
        canned = self._pick_event_line(pool)
        # 有没有"内置台词可用"是后面所有退路的判据（空 = 允许沉默）
        has_canned = bool(canned)

        def _note(text):
            # 说过的话都要进去重窗口 —— 包括**罐头**。只在 AI 分支记的话，
            # "AI 关闭/超时"这条最常走的路径就永远学不到自己刚说过什么，
            # 去重形同虚设（这是写本套件时自查出来的）。
            try:
                self._event_line_picker.note(text)
            except Exception as e:
                _log.debug("main 防御性异常（已忽略）: %s", e)

        if not self._event_ai_ready(kind, instant):
            _note(canned)
            self._event_say(canned, face)
            return canned

        # 世代号：同一时间只认最新的一次事件，旧事件的迟到分片/回复直接丢弃
        self._event_speak_gen = getattr(self, '_event_speak_gen', 0) + 1
        gen = self._event_speak_gen
        self._event_speak_last = time.time()
        self._event_speaking = True
        dui = getattr(self, 'dialogue_ui', None)
        state = {'said': False, 'streaming': False}
        # 判退重采样只用一次（没有内置台词时才有意义，见 `_on_reply`）
        _retried = [False]

        def _fallback():
            """AI 这条走不通时的退路（超时 / 无响应 / 判退 / 发起失败都汇到这里）。

            `has_canned=False`（没给内置台词）时**什么都不说**：这不是漏了兜底，
            是"全权交给 AI"的口径 —— 沉默 > 甩一句写死的台词。
            唯一必做的清理是：若流式已经把半句画到屏幕上，先擦掉再退
            （否则屏幕上留着半句话，比不说更糟）。
            """
            self._event_speaking = False
            if state['said'] or gen != getattr(self, '_event_speak_gen', 0):
                return
            if state['streaming']:
                # 屏幕上已经打着半句 AI 台词 → 先擦掉再换罐头，
                # 否则罐头会接在半句后面像两句话黏一起（S8 的同一坑）
                try:
                    dui.stream_delta(None)
                    state['streaming'] = False
                except Exception as e:
                    _log.debug("main 防御性异常（已忽略）: %s", e)
            if not has_canned:
                return
            state['said'] = True
            _note(canned)
            self._event_say(canned, face)

        def _on_delta(chunk):
            # 主线程（`_api_delta` 信号）。世代号保证旧事件的分片不落到屏幕上。
            if gen != getattr(self, '_event_speak_gen', 0):
                return
            # **已经说过话了 → 迟到的分片一律丢弃**（真机 e2e 抓到的真 bug）。
            # 场景：首字超过兜底时限 → 先说了罐头 → 几百毫秒后模型的字才到。
            # 不丢的话有两个后果，第二个是致命的：
            #   ① 屏幕上会"罐头说完又冒出一句 AI 的话"（同一事件两句话）；
            #   ② `dui.stream_delta` 会把 dialogue_ui 切进流式态（`_streaming=True`），
            #      而这次事件之后**再没有人**去清它（`_on_reply` 因 `state['said']`
            #      提前返回）→ `_event_ai_ready` 的 `_streaming` 检查此后**永远为真**
            #      → 之后所有事件永久退回罐头（静默、无日志）。
            #      这与 D22 钉的 `_ai_delta_sink` 是同一类"永久挡死"，只是入口不同。
            if state['said']:
                return
            try:
                if chunk is None:
                    state['streaming'] = True
                    dui.stream_delta(None)      # 护栏判退 → 擦掉半句再重采样
                    return
                if not isinstance(chunk, str) or not chunk:
                    return
                state['streaming'] = True
                dui.stream_delta(chunk)
            except Exception as e:
                _log.debug("main 防御性异常（已忽略）: %s", e)

        def _on_reply(reply):
            # 回调由 `_api_result` 信号投递 → 主线程（chat_with_ai 的约定）
            self._event_speaking = False
            text = ""
            if reply is not None:
                try:
                    # 先截成一句、再过"出戏闸"（3B 实测会吐「我没有触觉无法感受…」）
                    text = guard_reaction(
                        first_sentence(reply, self.EVENT_SPEAK_MAX_CHARS))
                except Exception as e:
                    _log.debug("main 防御性异常（已忽略）: %s", e)
                    text = ""
            if not text:
                # 没拿到可用句子（AI 沉默 / 无响应 / 被判退）。三条路：
                #   ① 有内置台词 → 说罐头（batch 1/2 的历史口径，行为不变）
                #   ② **没有**内置台词且还没重试过 → 同一提示词再要一次
                #      （temperature 0.85 重采样；**不改提示词**是为了保住 KV 前缀缓存，
                #       改写提示词会让首字从 0.24s 掉回 0.85s 量级）
                #   ③ 没有内置台词且已重试过 → 沉默（`_fallback()` 里 has_canned=False 直接返回）
                if not has_canned and not _retried[0]:
                    _retried[0] = True
                    if state['streaming']:
                        # 上一轮已经把半句画上屏幕了 → 先擦掉再要一次，
                        # 否则新旧两句会黏在一起
                        try:
                            dui.stream_delta(None)
                            state['streaming'] = False
                        except Exception as e:
                            _log.debug("main 防御性异常（已忽略）: %s", e)
                    self._event_speaking = True
                    try:
                        self.chat_with_ai(build_prompt(kind), _on_reply, _on_delta, lean=True)
                    except Exception as e:
                        _log.debug(f"[事件台词] 重采样发起失败: {e}")
                        _fallback()
                    return
                _fallback()
                return
            if state['said'] or gen != getattr(self, '_event_speak_gen', 0):
                return
            state['said'] = True
            _note(text)
            # 流式期间已经打过字了 → 走"定格"；否则从头打字机
            self._event_say(text, face, streamed=state['streaming'])

        # 事件先行"开口"：流式要把字打进对话框，框子得先可见；同时打出「……」
        # （主人戳一下 → 框子立刻冒出来 + 显示 Ralsei 式省略号 → 0.8s 后开始出字，
        #  比"框子空着不动"自然；也让"等着首字"的那段时间有明确观感）。
        # `_ai_thinking_on()` 是对话链路（`send_message`）用的同一个等待态助手：
        # 它会先提交上一条前台消息、停掉自动隐藏，并把占位写进 typing_text ——
        # 占位**不会被并入历史**（`dialogue_ui.add_dialogue` 显式丢弃它）。
        try:
            if dui is not None:
                dui.show_dialogue()
                dui._ai_thinking_on()
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
        try:
            # `lean=True` 是 S7 的关键一笔：事件请求只发 persona、不发上下文与历史，
            # 这样 system **一词不变** → 每次事件都命中 Ollama 的 KV 前缀缓存 →
            # 首字从 2.5~3.0s 回到 0.6s 量级，才可能在 1200ms 内出字走 AI。
            # 不加这个词，本批 20 处迁移在生产里**全部**退化成罐头（已实测）。
            self.chat_with_ai(build_prompt(kind), _on_reply, _on_delta, lean=True)
        except Exception as e:
            _log.debug(f"[事件台词] 发起失败，退路处理: {e}")
            _fallback()
            return canned
        # 兜底：**首字**都没到（网络/模型无响应）才说罐头。时限只需覆盖首字。
        # 兜底：**首字**都没到（网络/模型无响应）才算这一轮没戏。时限只需覆盖首字。
        QTimer.singleShot(
            int(self.EVENT_SPEAK_FIRST_TOKEN_MS),
            lambda: None if (state['streaming'] or state['said']) else _fallback())
        return None

    def moveEvent(self, event):
        super().moveEvent(event)

    def paintEvent(self, event):
        # 绘制透明背景
        # 修复：原先无显式 end()，中途抛异常会留下 active painter，
        # Qt 会打印 "QPainter::begin: Painter already active"。
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.fillRect(self.rect(), QBrush(QColor(0, 0, 0, 0)))
        finally:
            painter.end()
        
    # ========================================================================
    # ★★ 宠物手势接线（第75轮 B3）—— 三件套：同步精灵 / 坐标换算 / 事件分派
    # ========================================================================
    #
    # 为什么需要"坐标换算"这一层：
    #   `pet_interaction` 收到的是**相对精灵左上角的像素**（它会用它去除以
    #   精灵宽高得到百分比，也会去查 alpha 遮罩）。而 Qt 给到事件回调的
    #   `event.pos()` 是**相对窗口**的。`sprite_label` 的 geometry 是
    #   `(0, 0, 100, 100)`，但 pixmap 是按角色 alpha 包围盒**居中锚定**的
    #   （见 `_compose_anchored_sprite`），所以不能简单用 `event.pos()`。
    #
    # 真源的一致性：
    #   改造前 `get_ralsei_body_part` 用的是
    #     `rel = pos / sprite_label.size() * 100`
    #   即"相对 label 的百分比"。本层同样换算到相对 label 的像素 ——
    #   与模块内 `classify()` 的 `x / self._width * 100` 复合后**完全等价**。

    def _sync_pet_tracker_sprite(self):
        """把当前精灵帧交给 tracker（重建 alpha 遮罩 + 尺寸）。

        ★ 调用时机：每次 `sprite_label.setPixmap(...)` 之后。
          不刷新的话，换动画后 tracker 仍按**上一帧的尺寸**算百分比，
          部位识别会在动画切换后整体偏移（改造前用 `sprite_label.size()`
          每次现算，所以没这个问题 —— 这是接线时**唯一必须补**的一环）。
        """
        try:
            pm = self.sprite_label.pixmap()
            if pm is None or pm.isNull():
                self._pet_tracker.set_sprite(None)
            else:
                self._pet_tracker.set_sprite(pm)
        except Exception as e:
            _log.debug("同步手势精灵失败（已忽略）: %s", e)

    def _pet_rel_pos(self, pos):
        """窗口坐标 → 相对精灵的像素坐标；不在精灵矩形内返回 None。"""
        try:
            geo = self.sprite_label.geometry()
            if not geo.contains(pos):
                return None
            return (float(pos.x() - geo.x()), float(pos.y() - geo.y()))
        except Exception:
            return None

    def _apply_pet_response(self, kind):
        """按 `kind` 查 `RESPONSE_SPEC` 执行情绪 / 动画 / 台词（第75轮 B3）。"""
        spec = RESPONSE_SPEC.get(kind)
        if spec is None:
            return
        emotions, anim, face, pool = spec
        try:
            for name, val in emotions:
                self.emotion_system.add_emotion(name, val)
            if anim:
                self.play_animation_once(anim)
            self.speak_event(kind, pool, face)
        except Exception as e:
            _log.debug("宠物回应执行失败（已忽略）: %s", e)

    def _dispatch_pet_event(self, ev):
        """`PetEvent` → 执行层。返回 True 表示"这个事件已被处理"。

        ★★★ 第226轮（用户口径）：「把那个对各部位的互动删掉，就比如什么摸头这类的删掉就好，
        只有点击他这样的能察觉到就是了（当然，只是察觉到，不是对部位的特殊互动）」。

        ⇒ 只保留**单击（PUSH）→ 通用"察觉到"**（`poke_default`：不按部位分、不播部位专属动画）；
          抚摸（STROKE）/ 双击（PAT）/ 长按（PINCH·PULL）/ 连击（FLICK）一律不再回应
          —— 手势机仍在跑（`handle_press/handle_move/handle_release`），但这里**只认 PUSH**。
        """
        if ev is None:
            return False
        if ev.gesture != Gesture.PUSH:
            return False
        self._apply_pet_response('poke_default')
        return True

    def get_ralsei_body_part(self, pos):
        """窗口坐标处的身体部位名（字符串）。**已委托给 tracker**（第75轮 B3）。

        ★ 改造前这里有 12 条区域的手写表 + 百分比换算（约 58 行），与
          `pet_interaction._REGIONS_PERCENT` 是**同一条规则的第三份拷贝**
          （第一份在模块、第二份在本文件）——两份区域表一旦不同步
          （改造前就有：本文件是 `belly`/`body`/`legs`，模块是 `torso`/`leg`，
          且阈值 25/10/75/50 vs 22/5/78/42 不同），"点击哪里"取决于走哪条路径。
          现统一走 `BodyRegionMapper.classify()`。

        ★ 本函数**保留为薄委托**而不是删除：它被 `mousePressEvent` 等处当
          "局部名"用过，且改造前返回的是**字符串**（`"ear"`），而模块返回
          `BodyPart` 枚举 ⇒ 这里做一次 `.value` 转换，保持调用方无需改动。

        ⚠️ 语义差异（**已登记，不是 bug**）：改造前本函数**不看 alpha 遮罩**
          （只要落在矩形里就算命中）；现在模块会先查 alpha —— 点在角色图
          **透明像素**上（如两耳之间的空隙）不再算"点在身上"。这正是
          `pet_interaction` 存在的价值（"只将鼠标落在非透明区域的事件视为
          在宠物身上"），但会让"点在空白处"从 `whole_body` 变成"未命中"。
        """
        rel = self._pet_rel_pos(pos)
        if rel is None:
            return BodyPart.WHOLE_BODY.value
        return self._pet_tracker.region.classify(rel[0], rel[1]).value

    def mousePressEvent(self, event):
        # 鼠标按下事件
        if event.button() == Qt.LeftButton:
            # 修复：用户触摸/按下 → 打断施法（_spell_touched_flag 之前从未被置 True，
            # "触摸打断施法"检查恒 False，施法无法被用户点击中断）
            if getattr(self, '_spell_stage', None) is not None:
                self._spell_touched_flag = True
            # 修复：按下即停走并标记拖拽——否则 Ralsei 走路中被抓取时 update_movement
            # 仍每 30ms 向旧 target_pos 平移（与用户拖动反向拉扯，"抓不住/自己跑"）。
            # _is_being_dragged 在 mouseMoveEvent 里才置真太晚（按住不动瞬间无保护）。
            self.is_moving = False
            self.current_speed_x = 0
            self.current_speed_y = 0
            self._is_being_dragged = True
            # ★ 第233轮：拖拽期间最高层级 —— 按下即生效（不等 1 秒节拍）。
            try:
                self._apply_pet_z_order()
            except Exception as e:
                _log.debug("拖拽置顶失败（已忽略）: %s", e)
            # 空中接住：坠落途中按下鼠标 = 抓住（含"线速度缓冲减速"，不做撞墙式急停）
            self._catch_falling_in_air()
            # 甩飞判定重做（用户反馈"判定范围太广"）：记录 (时间戳, x, y) 采样序列，
            # 松手时用"最近 120ms 内的真实速度 px/s"判定，而不是"相邻两次事件的像素差"。
            # 旧逻辑把位移当速度用，慢拖一大步也会 >150 被判甩飞；且最后两次采样可能是
            # 一秒前的老数据，用户拖完停住再松手照样飞出去。
            self._drag_samples = []
            # 修复：躲猫猫"走路阶段"（moving_to_center / moving_to_folder，无 spell 运行）
            # 一旦被用户按下（is_moving 被清 False 且不恢复）就永久卡死且无法退出。
            # 这里直接结束游戏，由 _abort_hide_and_seek 统一清理障碍与状态。
            if getattr(self, '_hide_stage', None) in ('moving_to_center', 'moving_to_folder'):
                QTimer.singleShot(0, lambda: self._abort_hide_and_seek(reason='user_interrupt'))
            # 拖动窗口，无论点击位置
            self.drag_position = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()
            # 检查是否点击了Ralsei
            if self.sprite_label.geometry().contains(event.pos()):
                # splat 形态下点击 → 播放 snd_splat.wav
                if getattr(self, 'is_splat', False):
                    try:
                        self.sound_manager.play_splat()
                    except Exception as e:  # 修复：原先静默吞噬
                        _log.debug("main 防御性异常（已忽略）: %s", e)
                    self.speak_event("splat_poked", ["别戳我啦...我都扁了..."], "sad", instant=True)
                    event.accept()
                    return
                # 点击了Ralsei
                self.pet_ai.react_to_event("user_clicked", None)

                # 更新互动时间
                self.last_interaction_time = time.time()
                # ★ 第247轮：用户点过他 ⇒ 主动开口退避清零、5 分钟内让位
                self.note_user_active()

                # ★★ 手势判定交给 tracker（第75轮 B3）。
                # 注意 `handle_press` 只记录"按下了哪里"、**不产生事件** ——
                # 事件（PUSH / PINCH / PULL）在 `mouseReleaseEvent` 里由时长与
                # 位移区分后一次性返回。这样"点一下"不会在按下瞬间就说话，
                # 也给"按住拖着走"留出了不误触的余地。
                rel = self._pet_rel_pos(event.pos())
                if rel is not None:
                    self._pet_tracker.handle_press(rel)
                # 即使点击了Ralsei，也允许拖拽
                event.accept()
        elif event.button() == Qt.RightButton:
            # 右键点击：弹出互动菜单（聊天/玩游戏/喂食/抚摸/配置等）。
            # 修复：此前右键只切换对话框显示，而 show_interaction_menu 从未被调用，
            # 聊天/游戏/喂食/抚摸等菜单功能全部无入口（死代码）。
            # 现在右键弹菜单；对话框的显示/隐藏改由"双击 sprite 外区域"触发。
            try:
                self.show_interaction_menu(event.globalPos())
            except Exception as e:
                _log.warning(f"显示互动菜单失败: {e}")
                # 兜底：菜单失败时退回原来的切对话框行为
                if self.dialogue_ui.isVisible():
                    self.dialogue_ui.hide_dialogue()
                else:
                    self.dialogue_ui.show_dialogue()
            event.accept()
    
    def start_following_mouse(self):
        """开始追着鼠标跑"""
        self.is_following_mouse = True
        # 修复：记录开始时间，配合 update_movement 里的超时自动停止——
        # 否则菜单/指令触发后若用户不再操作，Ralsei 会永远追鼠标。
        self._follow_mouse_start = time.time()
        self.speak_event("follow_mouse", None, "happy")
        # 设置初始方向为向下
        self.current_direction = "down"
        self.change_animation(f"run_{self.current_direction}", force=True)
    
    def stop_following_mouse(self, announce=True):
        """停止追着鼠标跑"""
        self.is_following_mouse = False
        self._follow_mouse_start = None
        if announce:
            self.speak_event("stop_follow_mouse", None, "tired")
        self.change_animation("idle", force=True)
    
    def mouseMoveEvent(self, event):
        # 鼠标移动事件，用于拖动窗口
        # ★★ 第96轮b 修复：`event.buttons() == Qt.LeftButton` 是**等值**判断，
        #   而 Qt 的 `buttons()` 返回的是**按位或**的组合值（`MouseButtons` 枚举）。
        #   用户在按住左键拖拽期间若**又按下右键**（多键鼠标 / 触控板 / 触屏常发生），
        #   `buttons()` 变成 `LeftButton | RightButton` ⇒ `== LeftButton` 为假 ⇒
        #   直接掉进 `else` 分支：清掉 `_is_being_dragged`、删 `_drag_speed`、
        #   并触发"悬停 + 抚摸检测"。用户视角 = **拖到一半突然松脱、跟着又乱动**。
        #   改成**位检测**（`&`）：只要左键仍在按下就继续拖拽，语义才是"左键拖着"。
        #   ⚠️ 这只是把"左键按下"的判定修正确，**不改变**单按左键的既有行为
        #   （单按时 `buttons()` 恰等于 `LeftButton`，`&` 与 `==` 结果相同）。
        if event.buttons() & Qt.LeftButton:
            # 标记为正在拖拽
            self._is_being_dragged = True
            
            # 计算目标位置
            target_pos = event.globalPos() - self.drag_position
            
            # 保存上次拖拽位置
            self._last_drag_pos = target_pos

            # 甩飞判定/速度判定用采样：时间戳 + 位置（保留最近 30 个足够覆盖 120ms 窗口）
            if not isinstance(getattr(self, '_drag_samples', None), list):
                self._drag_samples = []
            self._drag_samples.append((time.time(), target_pos.x(), target_pos.y()))
            if len(self._drag_samples) > 30:
                del self._drag_samples[:-30]

            # ===== 位置跟踪：1:1 跟随鼠标 =====
            # 第六轮（"动作的触发逻辑完全不对"）：原来每帧只移动与目标间距的 20%
            # （elastic_factor=0.2），被拖起来的东西却"粘不住手、还往回弹"——
            # 人拎起东西时东西是跟着手走的。现在直接跟随。
            self._drag_elastic_pos = target_pos
            # 拖拽位置也夹回虚拟桌面内：否则把桌宠拖出屏幕边缘后，
            # 鼠标无法再点中屏幕外的窗口，桌宠就"丢"了找不回来。
            clamped = self._clamp_pos_to_desktop(target_pos.x(), target_pos.y())
            self.move(clamped[0], clamped[1])

            # ===== 拖拽速度与方向：一律换算成 px/秒 =====
            # 旧实现把"相邻两次事件的像素差"当速度用，速度随鼠标事件频率变化，
            # 于是"慢慢拖一大步"也会被判成猛烈拖拽（惊讶表情乱触发）。
            drag_speed = 0.0            # px/s
            dx_prev = dy_prev = 0.0
            _sp = self._drag_samples
            if len(_sp) >= 2:
                _t0, _x0, _y0 = _sp[-2]
                _t1, _x1, _y1 = _sp[-1]
                _dt = max(1e-3, _t1 - _t0)
                dx_prev = float(_x1 - _x0)
                dy_prev = float(_y1 - _y0)
                drag_speed = ((dx_prev ** 2 + dy_prev ** 2) ** 0.5) / _dt
            self._drag_speed = drag_speed

            # 猛烈拖拽（>1200 px/s）才给"被甩来甩去"的惊讶反应
            if drag_speed > 1200.0:
                if not getattr(self, '_drag_surprised', False):
                    self._drag_surprised = True
                    self.pet_ai.react_to_event("user_dragged_forcefully", None)
            else:
                self._drag_surprised = False

            if abs(dx_prev) > abs(dy_prev):
                current_dir = "right" if dx_prev > 0 else "left"
            else:
                current_dir = "down" if dy_prev > 0 else "up"
            self.current_direction = current_dir

            # ===== 被拎起来时的动画 =====
            # 人在被拎着**挣扎**时腿才乱蹬；被稳稳拎着不动时是安静的。
            # 原来无论动没动都强制 run_*，于是"拎在半空原地跑"，很假。
            if drag_speed > 400.0:
                drag_animation = f"run_{current_dir}"
            else:
                drag_animation = "cower" if "cower" in self.sprite_loader.sprites else "idle"

            # 切换动画
            if self.current_animation != drag_animation:
                self.change_animation(drag_animation, force=True)
            
            event.accept()
        else:
            # 标记为不再拖拽
            if hasattr(self, '_is_being_dragged'):
                self._is_being_dragged = False
            if hasattr(self, '_drag_speed'):
                delattr(self, '_drag_speed')

            # 保存鼠标位置
            self._last_mouse_pos = event.pos()
            
            # 优化：减少鼠标样式改变的频率
            current_cursor = self.cursor()
            # 检查鼠标是否在Ralsei身上
            is_on_ralsei = self.sprite_label.geometry().contains(event.pos())
            
            if is_on_ralsei:
                # 鼠标在Ralsei身上，改变鼠标样式
                if current_cursor.shape() != Qt.PointingHandCursor:
                    self.setCursor(Qt.PointingHandCursor)

                # ★★ 抚摸 / 拖拽中的按下移动，一律交给 tracker（第75轮 B3）。
                # 改造前这里有一整套手写的"移动历史 + 方向反转计数 + 冷却"抚摸
                # 检测（约 100 行，含 15 条 history、changes>=2、1.5s 冷却），
                # 与 `pet_interaction._StrokeDetector`（30 条 history、
                # changes>=3、1.5s 冷却）是**同一条规则的第三份拷贝**。
                # 现统一走模块，并让 `_dispatch_pet_event` 执行。
                rel = self._pet_rel_pos(event.pos())
                if rel is not None:
                    ev = self._pet_tracker.handle_move(rel)
                    if ev is not None:
                        self._dispatch_pet_event(ev)

                # 优化：降低鼠标悬停事件的触发频率
                if not hasattr(self, '_last_hover_time') or time.time() - self._last_hover_time > 0.5:
                    self.on_mouse_hover()
                    self._last_hover_time = time.time()
            else:
                # 鼠标离开Ralsei，恢复默认鼠标样式
                if current_cursor.shape() != Qt.ArrowCursor:
                    self.setCursor(Qt.ArrowCursor)

                # ★ 离开精灵 ⇒ 也要告诉 tracker（它会复位抚摸检测器）。
                # 改造前是靠 `_pet_detection_state['on_ralsei']=False` + 清空
                # movement_history 达到同样效果。这里传"精灵外的坐标"即可让
                # `handle_move` 走 `is_on_pet=False` 分支并复位。
                self._pet_tracker.handle_move((-1.0, -1.0))

            # 记录当前鼠标位置（用于其他逻辑）
            self._last_mouse_pos = event.pos()

    def mouseReleaseEvent(self, event):
        # 鼠标释放事件
        if event.button() == Qt.LeftButton:
            # 修复：释放左键时清理拖拽状态（_is_being_dragged/_drag_speed 残留会导致
            # update_animation 在释放后仍按拖拽速度调整帧率）
            if hasattr(self, '_is_being_dragged'):
                self._is_being_dragged = False
            if hasattr(self, '_drag_speed'):
                delattr(self, '_drag_speed')
            # ===== 松手判定（第六轮从 mouseMoveEvent 搬来）=====
            # 原来这段写在 mouseMoveEvent 的"左键已松开"分支里：只有再动一次
            # 鼠标才会被处理。甩出去后手一停就永远不触发；松手后随便挪一下
            # 鼠标又会用过期采样补触发 —— 表现就是"过一会儿自己飞一下"。
            # 松手就该在 mouseReleaseEvent 处理。
            # 处理拖拽释放时的物理反馈效果
            if getattr(self, '_last_drag_pos', None) is not None:
                # ===== 释放速度：单位 px/秒（真实速度，而非"两次事件的像素差"）=====
                # 用户反馈"甩飞判定范围太广"：150 是像素差阈值，慢拖一步就能过。
                # 现在改为真实速度 + 时效性校验：
                #   ① 只取最近 120ms 窗口内的采样算速度；
                #   ② 若最后一次采样距松手超过 0.25s（已停住），速度视为 0 → 轻放。
                release_speed = 0.0   # px/s
                rel_vx = 0.0          # 释放瞬时水平速度 px/s（带符号）
                rel_vy = 0.0          # 释放瞬时竖直速度 px/s（带符号，负=向上）
                dx = 0.0
                dy = 0.0
                _samples = getattr(self, '_drag_samples', None)
                if isinstance(_samples, list) and len(_samples) >= 2:
                    _t_new, _x_new, _y_new = _samples[-1]
                    _idx = len(_samples) - 1
                    while _idx > 0 and (_t_new - _samples[_idx - 1][0]) <= 0.12:
                        _idx -= 1
                    _t_old, _x_old, _y_old = _samples[_idx]
                    _dt = max(1e-3, _t_new - _t_old)
                    if (time.time() - _t_new) <= 0.25:
                        dx = float(_x_new - _x_old)
                        dy = float(_y_new - _y_old)
                        rel_vx = dx / _dt
                        rel_vy = dy / _dt
                        release_speed = (rel_vx ** 2 + rel_vy ** 2) ** 0.5
                    else:
                        # 拖完停住再松手 = 轻放，绝不甩飞
                        release_speed = 0.0
                        rel_vx = rel_vy = 0.0
                        dx = dy = 0.0

                # 甩飞门槛：900 px/s（约"猛地一甩"的力度）。低于此值只是普通放下。
                _FLING_SPEED = 900.0
                # 弹跳门槛：250 px/s（轻甩一下的小跳，不会摔）
                _BOUNCE_SPEED = 250.0

                if release_speed > _FLING_SPEED:
                    # 极快释放，触发甩飞效果
                    # 分阶段：飞行(抛物线) → 摔扁splat → 晕乎揉头 → 爬起恢复
                    self.is_falling = True
                    self.is_recovering = False
                    self.fall_duration = 0.0
                    self._fall_phase = "flying"  # flying → splat → dazed → recovering
                    self._fall_phase_start = 0.0
                    self._fall_flight_time = 0.0
                    self._fall_landed = False
                    self.max_fall_duration = 3.5  # 总摔倒时长（飞行+摔扁+晕乎）
                    self.recovery_max_duration = 2.0
                    # ★ 第226轮：偏俯视落点要读"从多高掉下来的"（`_fall_projection_px`）——
                    #   甩飞这条原来不写 `_fall_from_height`（只有 start_fall/start_falling 写），
                    #   不写就会读到上一次坠落的残值 ⇒ 投影高度乱跳。
                    try:
                        self._fall_from_height = int(
                            (getattr(self, 'current_floor', None) or {}).get('platform_height', 0) or 0)
                    except Exception:
                        self._fall_from_height = 0
                    # 第十七轮：显式复位**坠落起因**。甩飞是另一套交互（抛物线 + 二次抓），
                    # 不属于建楼要求第36/37行的"我的行为导致他摔到楼板/桌面"。
                    # 不复位的话，上一次"关窗摔落"留下的 `_fall_reason='floor_removed'`
                    # 会让这次甩飞也栽进生气版 splat 并原地待满 5s（动画错了、时长也错了）。
                    # 时长/素材都由 `_fall_reason` 派生，所以只清这一个就够。
                    self._fall_reason = None

                    # 飞行阶段：jump_ball 动画
                    throw_animation = "jump_ball"
                    if throw_animation in self.sprite_loader.sprites:
                        self.change_animation(throw_animation, force=True)
                    else:
                        self.change_animation("fall", force=True)

                    # ===== 斜抛初速：完全由"松手瞬间的速度矢量"决定 =====
                    # 用户反馈："被甩飞时候的那个抛物线是斜抛运动，轨迹要由初速度方向
                    # 和大小决定"。原实现把竖直分量强行掰成向上：
                    #     if _vy > -350.0: _vy = -350.0 - abs(_vy) * 0.5
                    # 于是"横着甩"和"往下甩"都会被改成上抛，方向完全不对。
                    # 现在只做等比缩放 + 整体限幅：
                    #   · 等比缩放 → 保持方向（角度）不变，只改速度大小；
                    #   · 限幅按**矢量和**做 → 不会像逐分量限幅那样把角度掰弯。
                    # 不注入任何额外分量，水平甩就是水平斜抛，下甩就直接往下走。
                    _LAUNCH_SCALE = 0.55
                    _vx = rel_vx * _LAUNCH_SCALE
                    _vy = rel_vy * _LAUNCH_SCALE
                    _v_mag = (_vx ** 2 + _vy ** 2) ** 0.5
                    _MAX_LAUNCH_SPEED = 1600.0
                    if _v_mag > _MAX_LAUNCH_SPEED:
                        _k = _MAX_LAUNCH_SPEED / _v_mag
                        _vx *= _k
                        _vy *= _k
                    self._fall_vx = _vx
                    self._fall_vy = _vy
                    self._fall_launch_y = self.pos().y()
                    # 兼容旧的滑行字段（handle_fall 里已改用 _fall_vx/_fall_vy，
                    # 这里仍写入一份，防止其它分支读旧字段时为空）
                    self.fall_slide_speed_x = _vx
                    self.fall_slide_speed_y = 0.0

                    # 显示惊讶对话
                    self.speak_event("fling", ["哇啊——！"], "surprised", instant=True)
                elif release_speed > _BOUNCE_SPEED:
                    # 快速释放时，添加弹跳效果
                    try:
                        self._fall_from_height = int(
                            (getattr(self, 'current_floor', None) or {}).get('platform_height', 0) or 0)
                    except Exception:
                        self._fall_from_height = 0
                    self._bounce_params = {
                        'start_time': time.time(),
                        'start_pos': self.pos(),
                        'velocity_y': -min(600.0, release_speed * 0.5),  # 向上的初速度(px/s)
                        'gravity': 1800,  # 重力加速度(px/s^2)
                        'damping': 0.55,  # 阻尼系数
                        'bounce_count': 0,
                        'max_bounces': 3
                    }

                    # 启动弹跳定时器
                    if not hasattr(self, '_bounce_timer'):
                        self._bounce_timer = QTimer(self)
                        self._bounce_timer.timeout.connect(self.update_bounce)
                    self._bounce_timer.start(30)

                # 添加旋转阻尼效果
                if release_speed > 120.0:
                    self._rotation_damping = {
                        'start_time': time.time(),
                        'initial_angle': max(-25.0, min(25.0, dx * 0.08)),  # 初始旋转角度
                        'damping_factor': 0.9,
                        'target_angle': 0
                    }
                if isinstance(getattr(self, '_drag_samples', None), list):
                    del self._drag_samples
                
                # 移除拖拽相关属性
                if hasattr(self, '_drag_elastic_pos'):
                    delattr(self, '_drag_elastic_pos')
                if hasattr(self, '_drag_surprised'):
                    delattr(self, '_drag_surprised')
                if hasattr(self, '_last_drag_pos'):
                    delattr(self, '_last_drag_pos')
            # ★★ 手势结算交给 tracker（第75轮 B3）。
            # `handle_release` 会按"按下时长 + 期间是否移动"返回：
            #   时长 ≥ 0.5s 且移动过 → PULL；时长 ≥ 0.5s 未移动 → PINCH；
            #   未达时长 → PUSH / PAT / FLICK（连击）之一。
            # 改造前这里是一段 60 行的 `if press_duration >= 0.5:` + 6 个部位分支，
            # 与 `mousePressEvent` 里的单击分支、`pet_interaction.GestureTracker`
            # 三处各写一遍同一件事。现由模块统一判定，本函数只负责"执行"。
            #
            # ⚠️ 坠落 / 甩飞中不结算手势（改造前的同一保护：`not is_falling`）——
            #    否则"空中接住后再松手"会被当成一次点击。
            if not getattr(self, 'is_falling', False):
                rel = self._pet_rel_pos(event.pos())
                if rel is not None:
                    ev = self._pet_tracker.handle_release(rel)
                    self._dispatch_pet_event(ev)
                else:
                    # 在精灵外松手：仍然要清掉按下态（否则下一次按下会被
                    # 当成"同一次长按的延续"，改造前靠 `_pet_detection_state`
                    # 的 is_pressing 复位做到，这里等价处理）。
                    self._pet_tracker.gesture.is_pressing = False
    
        # 松手后立刻按"一层压一层"归位一次。
        # 必要性：用户拖动宠物时窗口会被激活 → Windows 把宠物提到同组最前，
        # 不重排的话它就一直浮在所站楼板前面的窗口之上了（遮挡关系失效）。
        # 这里不节流 —— 松手是低频事件，一次 SetWindowPos 可忽略不计。
        try:
            if not self.is_falling and not self.is_jumping:
                self._apply_pet_z_order()
        except Exception as e:
            _log.debug("松手后重排 z 序失败（已忽略）: %s", e)

    def mouseDoubleClickEvent(self, event):
        # 鼠标双击事件
        # ★★★ 第226轮（用户口径）：双击**不再**按部位给 `double_*` 反应
        #   （「把那个对各部位的互动删掉……只有点击他这样的能察觉到」）。
        #   双击只保留"双击精灵外区域 → 显示/隐藏对话框"这一条既有功能。
        if not self.sprite_label.geometry().contains(event.pos()):
            if self.dialogue_ui.isVisible():
                self.dialogue_ui.hide_dialogue()
            else:
                self.dialogue_ui.show_dialogue()
    
    # 第三十四轮删除：此前的 `mouseEnterEvent` / `mouseLeaveEvent` **不是 Qt 的事件钩子名**
    # （QWidget 的钩子是 `enterEvent` / `leaveEvent`），Qt 从不派发它们 —— 写得再对也永远不执行。
    # 三重实证见 code-quality-audit/第34轮-移动行为基础代码严查/_evidence/03_Qt事件钩子取证.txt。
    # 其唯一实质动作（光标手型切换）已由 `mouseMoveEvent` 里的
    # `setCursor(Qt.PointingHandCursor/ArrowCursor)`（见"检查鼠标是否在Ralsei身上"一段）逐帧覆盖，
    # 故删除不损失任何功能；保留则会误导后来者以为存在悬停钩子。
    def on_mouse_hover(self):
        # 鼠标悬停时的处理
        # 用户要求（第八轮）："所有特殊动画……都只交给 AI 判断是否播放，别和抽风似的突然一下。"
        # 原来这里有一个 `random.random() < 0.01` 的 1% 概率 `play_animation_once("look_up")`
        # —— 属于非 AI 的随机特殊动画（宠物会毫无来由地突然抬头），已删除。
        # 悬停只保留"光标变手型"这类纯 UI 反馈，实际由 `mouseMoveEvent` 逐帧施加。
        return
    
    def show_interaction_menu(self, pos):
        # 显示互动菜单
        from PyQt5.QtWidgets import QMenu, QAction
        
        menu = QMenu(self)
        
        # 添加互动选项
        talk_action = QAction("聊天", self)
        talk_action.triggered.connect(self.initiate_chat)
        menu.addAction(talk_action)

        # ★ 第76轮 R0-1：去别的场景（用户口径「一句话入口 + 能走能切」）。
        #   菜单里给的是**当前章内可达目的地**（数据来自 scene_controller，
        #   解析口径与"一句话入口"共用同一条 `resolve_destination`，不新造一套）。
        try:
            dests = self.scene.reachable_destinations(limit=20)
        except Exception:
            dests = []
        if dests:
            go_menu = menu.addMenu("去…")
            for rec in dests:
                act = QAction(rec.get('label') or rec.get('scene_id'), self)
                act.triggered.connect(
                    lambda _checked=False, sid=rec.get('scene_id'): self.travel_to_scene(sid))
                go_menu.addAction(act)
            back_action = QAction("回桌面", self)
            back_action.triggered.connect(lambda: self.travel_to_scene('desktop'))
            go_menu.addAction(back_action)
        
        play_action = QAction("玩游戏", self)
        play_action.triggered.connect(self.play_game)
        menu.addAction(play_action)
        
        feed_action = QAction("喂食", self)
        feed_action.triggered.connect(self.feed_ralsei)
        menu.addAction(feed_action)
        
        pet_action = QAction("抚摸", self)
        pet_action.triggered.connect(self.pet_ralsei)
        menu.addAction(pet_action)
        
        climb_action = QAction("爬上来", self)
        climb_action.triggered.connect(self.climb_to_top_window)
        menu.addAction(climb_action)
        
        change_animation_action = QAction("切换动画", self)
        change_animation_action.triggered.connect(self.change_animation_randomly)
        menu.addAction(change_animation_action)
        
        # 添加配置选项
        config_action = QAction("配置", self)
        config_action.triggered.connect(self.show_config_dialog)
        menu.addAction(config_action)
        
        hide_action = QAction("隐藏", self)
        hide_action.triggered.connect(self._hide_ralsei)
        menu.addAction(hide_action)

        # ★ 第162轮：右键菜单补"退出"。
        #   为什么补：全产品的退出入口只有托盘图标那一条（`_quit_from_tray`），
        #   而 Windows 11 默认把**新注册**的托盘图标收进"隐藏的图标"溢出区
        #   ⇒ 图标被折叠时，用户既不右键菜单里找不到退出、又不敢直接杀进程。
        #   （托盘首启气泡只提示一次，折叠之后仍是死路。）
        #   走**同一条**清理路径，不另开一份：`_quit_from_tray` 里就是
        #   `cleanup_on_exit()` + 隐藏托盘 + `QApplication.quit()`。
        menu.addSeparator()
        quit_action = QAction("退出 Ralsei", self)
        quit_action.triggered.connect(self._quit_from_tray)
        menu.addAction(quit_action)

        # 显示菜单
        menu.exec_(pos)
    
    def show_config_dialog(self):
        # 显示配置对话框
        from PyQt5.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QCheckBox, QGroupBox, QComboBox, QSpinBox, QDoubleSpinBox
        from PyQt5.QtCore import Qt
        
        # 创建对话框
        dialog = QDialog(self)
        dialog.setWindowTitle("Ralsei Pet 配置")
        # ★ 第107轮：多了一组「外观/缩放」，高度从 500 抬到 580 免得控件被挤掉。
        dialog.setFixedSize(400, 580)
        dialog.setWindowFlags(Qt.WindowSystemMenuHint | Qt.WindowTitleHint)
        
        # 创建主布局
        main_layout = QVBoxLayout(dialog)
        
        # API配置组（本地 Ralsei 模型 / OpenAI 兼容，如 Ollama http://localhost:11434）
        api_group = QGroupBox("Ralsei AI 配置（本地模型）")
        api_layout = QVBoxLayout(api_group)
        
        # API启用复选框
        self.api_enabled_checkbox = QCheckBox("启用AI对话（第六轮起：主动开口只走 AI；未启用时回复用内置规则、且从不主动搭话）")
        self.api_enabled_checkbox.setChecked(self.api_enabled)
        api_layout.addWidget(self.api_enabled_checkbox)
        
        # API密钥（本地 Ollama 可留空）
        api_key_layout = QHBoxLayout()
        api_key_layout.addWidget(QLabel("API密钥(可空):"))
        self.api_key_input = QLineEdit()
        self.api_key_input.setText(self.api_config.get('api_key', ''))
        self.api_key_input.setEchoMode(QLineEdit.Password)
        api_key_layout.addWidget(self.api_key_input)
        api_layout.addLayout(api_key_layout)
        
        # API基础URL
        base_url_layout = QHBoxLayout()
        base_url_layout.addWidget(QLabel("基础URL:"))
        self.base_url_input = QLineEdit()
        # 默认指向本机 Ollama 的 OpenAI 兼容端点
        self.base_url_input.setText(self.api_config.get('base_url', 'http://localhost:11434'))
        self.base_url_input.setToolTip("本机 Ollama：http://localhost:11434")
        base_url_layout.addWidget(self.base_url_input)
        api_layout.addLayout(base_url_layout)
        
        # 模型名称
        model_layout = QHBoxLayout()
        model_layout.addWidget(QLabel("模型名称:"))
        self.model_input = QLineEdit()
        self.model_input.setText(self.api_config.get('model', 'ralsei'))
        model_layout.addWidget(self.model_input)
        api_layout.addLayout(model_layout)
        
        # 提示文字：给出最快上手路径
        _hint = QLabel("提示：Ollama 填基础URL http://localhost:11434、模型 ralsei，"
                       "勾选启用后保存即生效；连不上会自动回退内置对话。")
        _hint.setWordWrap(True)
        _hint.setStyleSheet("color:#888888;font-size:9pt;")
        api_layout.addWidget(_hint)
        
        # 代理ID
        agent_id_layout = QHBoxLayout()
        agent_id_layout.addWidget(QLabel("代理ID:"))
        self.agent_id_input = QLineEdit()
        self.agent_id_input.setText(self.api_config.get('agent_id', ''))
        agent_id_layout.addWidget(self.agent_id_input)
        api_layout.addLayout(agent_id_layout)
        
        # API版本
        api_version_layout = QHBoxLayout()
        api_version_layout.addWidget(QLabel("API版本:"))
        self.api_version_input = QComboBox()
        self.api_version_input.addItem("v1")
        self.api_version_input.addItem("v2")
        current_api_version = self.api_config.get('api_version', 'v1')
        self.api_version_input.setCurrentText(current_api_version)
        api_version_layout.addWidget(self.api_version_input)
        api_layout.addLayout(api_version_layout)
        
        main_layout.addWidget(api_group)
        
        # 动画配置组
        animation_group = QGroupBox("动画配置")
        animation_layout = QVBoxLayout(animation_group)
        
        # 动画帧率
        fps_layout = QHBoxLayout()
        fps_layout.addWidget(QLabel("动画帧率:"))
        self.fps_spinbox = QSpinBox()
        self.fps_spinbox.setRange(1, 30)
        self.fps_spinbox.setValue(self.config_manager.get("animation.fps", 6))
        fps_layout.addWidget(self.fps_spinbox)
        animation_layout.addLayout(fps_layout)
        
        main_layout.addWidget(animation_group)
        
        # 运动配置组
        movement_group = QGroupBox("运动配置")
        movement_layout = QVBoxLayout(movement_group)
        
        # 最小速度
        min_speed_layout = QHBoxLayout()
        min_speed_layout.addWidget(QLabel("最小速度:"))
        self.min_speed_spinbox = QDoubleSpinBox()
        self.min_speed_spinbox.setRange(1.0, 20.0)
        self.min_speed_spinbox.setSingleStep(0.5)
        self.min_speed_spinbox.setValue(self.config_manager.get("movement.min_speed", 3.0))
        min_speed_layout.addWidget(self.min_speed_spinbox)
        movement_layout.addLayout(min_speed_layout)
        
        # 最大速度
        max_speed_layout = QHBoxLayout()
        max_speed_layout.addWidget(QLabel("最大速度:"))
        self.max_speed_spinbox = QDoubleSpinBox()
        self.max_speed_spinbox.setRange(1.0, 20.0)
        self.max_speed_spinbox.setSingleStep(0.5)
        self.max_speed_spinbox.setValue(self.config_manager.get("movement.max_speed", 8.0))
        max_speed_layout.addWidget(self.max_speed_spinbox)
        movement_layout.addLayout(max_speed_layout)
        
        main_layout.addWidget(movement_group)

        # ★★★ 第107轮：**外观 / 缩放**组（用户口径「全局都放大，也即半自动
        #   或者是手动可以调整宠物大小」+「UI，也就是我所说的游戏中的对话框
        #   之类的也要放大」）。
        #   一个 spinbox 同时驱动三者（宠物 / 场景 / UI）—— 见 `set_pet_scale`。
        appearance_group = QGroupBox("外观 / 缩放（宠物 · 场景 · UI 同源）")
        appearance_layout = QVBoxLayout(appearance_group)

        size_layout = QHBoxLayout()
        size_layout.addWidget(QLabel("宠物大小倍率:"))
        self.pet_scale_spinbox = QDoubleSpinBox()
        self.pet_scale_spinbox.setRange(float(self.PET_SCALE_MIN),
                                        float(self.PET_SCALE_MAX))
        self.pet_scale_spinbox.setSingleStep(float(self.PET_SCALE_STEP))
        self.pet_scale_spinbox.setDecimals(1)
        self.pet_scale_spinbox.setValue(float(self.pet_scale))
        size_layout.addWidget(self.pet_scale_spinbox)
        appearance_layout.addLayout(size_layout)

        _size_hint = QLabel(
            "调大后宠物与场景一起放大（约 %.1f× ~ %.1f×）。UI（对话框等）"
            "按平方根温和跟随，默认档不放大。改完点保存或直接实时预览。"
            % (self.PET_SCALE_MIN, self.PET_SCALE_MAX))
        _size_hint.setWordWrap(True)
        _size_hint.setStyleSheet("color:#888888;font-size:9pt;")
        appearance_layout.addWidget(_size_hint)

        # 实时预览：值一变就应用（"半自动调整"—— 用户不必先保存再看效果）
        try:
            self.pet_scale_spinbox.valueChanged.connect(
                lambda v: self.set_pet_scale(v, persist=False))
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)

        main_layout.addWidget(appearance_group)

        # 按钮布局
        button_layout = QHBoxLayout()
        
        # 保存按钮
        save_button = QPushButton("保存")
        save_button.clicked.connect(lambda: self.save_config(dialog))
        button_layout.addWidget(save_button)
        
        # 取消按钮
        cancel_button = QPushButton("取消")
        cancel_button.clicked.connect(dialog.reject)
        button_layout.addWidget(cancel_button)
        
        main_layout.addLayout(button_layout)
        
        # 显示对话框
        dialog.exec_()
    
    def save_config(self, dialog):
        # 保存配置
        
        # 更新API配置
        # 修复：timeout/max_retries/retry_delay 对话框没有对应控件，原实现固定
        # 写 30/3/1.0 会把用户在 config.json 手改的值覆盖掉。保存时保留现有值。
        # 第十八轮：options（对话采样参数）同样没有控件，一并按现有值保留 ——
        # 否则用户点一次"保存配置"就会把 temperature 悄悄打回旧行为。
        _cur_cfg = getattr(self, 'api_config', None) or {}
        # ★★★ 第243轮（全量审查 · 中）：以**现有配置为底**再覆盖对话框字段。
        #   原实现从零拼一个 dict 直接 `self.api_config = api_config` ⇒ 对话框里没有
        #   控件的键（`stream` / `event_speech` / `keep_alive` / `keep_warm` /
        #   `keep_warm_poll` / `headers`）在**内存快照**里被丢掉：点一次保存 ⇒
        #   保温看门狗被 `_sync_warm_keeper` 停掉且不再启动（keep_alive 变空串）、
        #   手设的 stream:false 被当缺省 True 重新打开。
        api_config = dict(_cur_cfg)
        api_config.update({
            'enabled': self.api_enabled_checkbox.isChecked(),
            'api_key': self.api_key_input.text(),
            'base_url': self.base_url_input.text(),
            'model': self.model_input.text(),
            'agent_id': self.agent_id_input.text(),
            'api_version': self.api_version_input.currentText(),
            'timeout': _cur_cfg.get('timeout', 30),
            'max_retries': _cur_cfg.get('max_retries', 3),
            'retry_delay': _cur_cfg.get('retry_delay', 1.0),
            'options': _cur_cfg.get('options', {'temperature': 0.85, 'max_tokens': 256})
        })
        
        # 保存API配置
        self.config_manager.update_api_config(api_config)
        
        # 更新动画配置 - 确保帧延迟与帧率匹配
        fps = self.fps_spinbox.value()
        frame_delay = int(1000 / fps)  # 确保帧延迟与帧率匹配
        self.config_manager.set("animation.fps", fps)
        self.config_manager.set("animation.frame_delay", frame_delay)
        
        # 更新运动配置
        self.config_manager.set("movement.min_speed", self.min_speed_spinbox.value())
        self.config_manager.set("movement.max_speed", self.max_speed_spinbox.value())

        # ★★★ 第107轮：宠物大小倍率（宠物 / 场景 / UI 同源，见 `set_pet_scale`）。
        #   对话框里已实时预览（`persist=False`），这里落盘。
        try:
            self.set_pet_scale(self.pet_scale_spinbox.value(), persist=True)
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
        
        # 更新应用配置
        self.api_enabled = api_config['enabled']
        self.api_config = api_config
        # 修复：重建 API 客户端（create_client 工厂）——配置对话框保存后本地 AI 立即热启用，
        # 无需重启程序。用户 register_provider 的自定义实现也会在此生效。
        try:
            self.api_client = create_client(api_config)
        except Exception as e:
            _log.warning(f"重建 API 客户端失败: {e}")
        # 第58轮：client 换了就必须同步保温看门狗（它握着 client 引用；
        # 不同步 = 旧看门狗继续对着旧 base_url 发请求）。
        self._sync_warm_keeper()
        self.animation_fps = fps
        self.animation_frame_delay = frame_delay
        # 让新的帧率立即生效：定时器周期需跟随重启（半周期，节拍由帧闸门决定）
        try:
            self._anim_tick_ms = max(16, int(self.animation_frame_delay * 0.5))
            self.animation_timer.start(self._anim_tick_ms)
        except Exception as e:  # 配置保存不能因为定时器重启失败而中断
            _log.debug("main 防御性异常（已忽略）: %s", e)
        self.min_speed = self.min_speed_spinbox.value()
        self.max_speed = self.max_speed_spinbox.value()
        
        # 关闭对话框
        dialog.accept()
        
        # 显示保存成功消息
        self.dialogue_ui.add_dialogue("ralsei", "配置已保存！", "happy")
        self.dialogue_ui.show_dialogue()
    
    def initiate_chat(self):
        # 发起聊天（用户主动点菜单）：开场白同样交给 AI，不再用内置模板台词。
        # 用户主动发起 → 不受 10 分钟自主开口闸门限制。
        if not self.dialogue_ui.isVisible():
            self.dialogue_ui.show_dialogue()
        if not self.start_autonomous_speech("user_chat", user_requested=True):
            _log.debug("[聊天] AI 未启用/此刻不适合开口——对话框已打开，用户可直接输入")
    
    def play_game(self):
        # 玩游戏
        # ★★ 第52轮：`hide_and_seek` **从"随机挑一个"的名单里移除**。
        # 用户口径逐字：「他捉迷藏只是用户提出来才能玩而且必须是在桌面上」。
        # 原实现是"点一次『玩游戏』随机抽"，抽到躲猫猫就会满地变出障碍物文件夹 ——
        # 那属于"没提也玩"。现在只有两条**明确提出**的路进来：
        #   ① 主人在输入框里说「躲猫猫 / 捉迷藏」（dialogue_ui 的 _HARD_CMDS）；
        #   ② 主人在输入框里说「玩躲猫猫」这类指令（command_manager）。
        # 两道门之外，hide_controller.start_hide_and_seek_game 还有"必须在桌面"的闸。
        games = ["dance", "sing", "chase_cursor", "rock_paper_scissors", "guess_number"]
        game = random.choice(games)
        if game == "dance":
            self.play_animation_once("dance")
            self.speak_event("dance_start", None, "happy")
        elif game == "sing":
            self.play_animation_once("sing")
            self.speak_event("sing_start", None, "happy")
        elif game == "chase_cursor":
            # 修复：原来只弹一句对话，从未调用 start_following_mouse()，
            # "追鼠标"游戏实际没有启动。现在真正启动追鼠标模式。
            self.start_following_mouse()
        # ★ 第52轮：原 `elif game == "hide_and_seek":` 整段已删除 ——
        #   `games` 名单里不再含躲猫猫，这个分支永远走不到；留着就是死代码。
        #   （历史说明：那一段原本修过"只弹对话不启动"的 bug，现在由
        #     "明确提出才玩"的新口径取代，弹的那句内置台词也一并去掉。）
        elif game == "rock_paper_scissors":
            # 开始石头剪刀布游戏
            self.start_rock_paper_scissors()
        elif game == "guess_number":
            # 开始猜数字游戏
            self.start_guess_number()
    
    def feed_ralsei(self):
        # 喂食Ralsei
        # 修复：energy_hunger 的方法是 eat() 不是 feed()（原代码 AttributeError，
        # 右键菜单"喂食"直接崩溃）；情绪增益 0.5 太弱改成 30；且 eat() 内部会自己
        # 弹"开动啦"对话，这里不再重复弹，统一由本条对话反馈。
        try:
            self.energy_hunger.eat()
        except Exception as e:
            _log.warning(f"[feed] energy_hunger.eat 异常: {e}")
        self.emotion_system.add_emotion("happy", 30)
        self.emotion_system.add_emotion("grateful", 15)
        self.play_animation_once("laugh")
        self.speak_event("feed", None, "happy")
    
    def pet_ralsei(self):
        # 抚摸Ralsei
        self.emotion_system.add_emotion("happy", 40)
        self.play_animation_once("nuzzle")
        self.speak_event("pet_menu", None, "happy")
    
    def change_animation_randomly(self):
        # 随机切换动画（用户主动从菜单点的，所以可以活泼一些）
        # 修复：只从适合主动表演的动画中选，不选 splat/fall/shocked 等受伤/摔倒状态。
        # 人不会主动把自己摔扁然后开心地说"看！我在做splat！"
        safe_performance_anims = [
            "dance", "sing", "wave", "bow", "laugh", "look_up", "pose",
            "curtsy", "spin", "hug", "tea", "slide", "roll", "nuzzle",
            "item", "act", "victory",
        ]
        available = [a for a in safe_performance_anims if a in self.sprite_loader.sprites]
        if available:
            new_animation = random.choice(available)
            self.play_animation_once(new_animation)
            self.speak_event("random_anim", None, "happy")
    
    # 本地 AI 接入（OpenAI 兼容 / register_provider 自定义实现）
    def init_api_client(self, api_key=None, base_url=None, model=None, agent_id=None, api_version=None):
        # 初始化本地 AI 客户端（对话走 chat_with_ai；自定义 agent 走协议轮询）
        _log.debug("正在初始化本地 AI 客户端...")
        
        # 从配置管理器获取当前API配置
        api_config = self.config_manager.get_api_config()
        
        # 完善API配置
        if api_key:
            api_config['api_key'] = api_key
        if base_url:
            api_config['base_url'] = base_url
        if model:
            api_config['model'] = model
        
        # 添加用户代理ID支持
        if agent_id:
            api_config['agent_id'] = agent_id
        
        # 添加API版本支持
        if api_version:
            api_config['api_version'] = api_version
        
        # 检查必要配置：云服务必须要有 API 密钥；本地模型（localhost/127.0.0.1 等
        # 本机地址，如 Ollama）无鉴权，允许空密钥直接启用。
        need_key = True
        try:
            _u = (api_config.get('base_url') or '').lower()
            if any(_u.startswith(p) for p in
                   ('http://localhost', 'http://127.0.0.1',
                    'http://0.0.0.0', 'http://[::1]')):
                need_key = False
        except Exception:
            need_key = True
        if need_key and (not api_config.get('api_key')):
            _log.warning("API初始化失败: 云服务缺少API密钥（本机 Ollama 等本地模型可留空）")
            self.api_enabled = False
            api_config['enabled'] = False
            return False
        
        # 测试API连接
        try:
            # 这里可以添加API连接测试
            self.api_enabled = True
            api_config['enabled'] = True
            # 修复：打印完整配置会把 api_key 明文写进日志。脱敏后只打印非敏感字段。
            safe_config = dict(api_config)
            if safe_config.get('api_key'):
                safe_config['api_key'] = '***'
            _log.debug(f"API客户端初始化完成，配置: {safe_config}")
            
            # 保存API配置到配置文件
            self.config_manager.update_api_config(api_config)
            self.api_config = api_config
            # 修复：重建客户端（本地 AI 端口）——启用后命令轮询/对话立即走真实实现
            try:
                self.api_client = create_client(api_config)
            except Exception as e:
                _log.warning(f"重建 API 客户端失败: {e}")
            # 第58轮：同"保存配置"那处 —— client 一换就得同步保温看门狗。
            self._sync_warm_keeper()
            
            return True
        except Exception as e:
            _log.warning(f"API连接测试失败: {e}")
            self.api_enabled = False
            api_config['enabled'] = False
            return False
    
    def send_api_request(self, prompt, **kwargs):
        # 发送API请求（OpenAI 兼容协议，本机 Ollama / 云服务均可）
        if not self.api_enabled:
            _log.debug("API未启用，请先初始化API客户端")
            return None
        
        import requests
        import json
        import time
        
        _log.debug(f"发送API请求: {prompt}")
        _log.debug(f"请求参数: {kwargs}")
        
        # 获取API版本
        api_version = self.api_config.get('api_version', 'v1')
        
        # 构建完整的API请求URL
        if 'agent_id' in self.api_config:
            # 如果有代理ID，使用代理对话接口
            url = f"{self.api_config['base_url']}/{api_version}/agents/{self.api_config['agent_id']}/chat/completions"
        else:
            # 否则使用普通对话接口
            url = f"{self.api_config['base_url']}/{api_version}/chat/completions"
        
        # 构建请求头
        headers = {
            'Authorization': f"Bearer {self.api_config['api_key']}",
            'Content-Type': 'application/json',
            'X-Ralsei-Source': 'ralsei_pet'
        }
        
        # 合并自定义头
        headers.update(self.api_config.get('headers', {}))
        
        # 构建请求体
        request_body = {
            'model': self.api_config['model'],
            'messages': [
                {
                    'role': 'system',
                    'content': '你是Deltarune中的Ralsei，一个善良、友好、害羞的角色。请以Ralsei的身份与用户对话，保持角色一致。'
                },
                {
                    'role': 'user',
                    'content': prompt
                }
            ],
            'temperature': 0.7,
            'max_tokens': 500,
            'top_p': 0.95,
            'stream': False
        }
        
        # 如果是代理请求，添加代理相关参数
        if 'agent_id' in self.api_config:
            request_body['agent_id'] = self.api_config['agent_id']
        
        # 添加额外参数
        for key, value in kwargs.items():
            if key in request_body or key == 'agent_id':
                request_body[key] = value
        
        # 实现重试机制
        retries = 0
        while retries < self.api_config['max_retries']:
            try:
                response = requests.post(
                    url, 
                    headers=headers, 
                    data=json.dumps(request_body),
                    timeout=self.api_config['timeout']
                )
                
                if response.status_code == 200:
                    # 解析响应
                    response_data = response.json()
                    # 修复：choices 为空列表时 [0] 会 IndexError，且该异常不是
                    # RequestException，不会被下面的 except 捕获。空列表时返回空内容。
                    choices = response_data.get('choices') or []
                    content = ''
                    if choices:
                        content = choices[0].get('message', {}).get('content', '')
                    api_response = {
                        'status': 'success',
                        'content': content,
                        'timestamp': time.time(),
                        'raw_response': response_data
                    }
                    _log.debug(f"API响应: {api_response}")
                    return api_response
                else:
                    _log.warning(f"API请求失败，状态码: {response.status_code}, 响应: {response.text}")
                    retries += 1
                    if retries < self.api_config['max_retries']:
                        _log.debug(f"将在 {self.api_config['retry_delay']} 秒后重试...")
                        time.sleep(self.api_config['retry_delay'])
            except requests.exceptions.RequestException as e:
                _log.warning(f"API请求异常: {e}")
                retries += 1
                if retries < self.api_config['max_retries']:
                    _log.debug(f"将在 {self.api_config['retry_delay']} 秒后重试...")
                    time.sleep(self.api_config['retry_delay'])
        
        _log.warning(f"API请求失败，已达到最大重试次数 ({self.api_config['max_retries']})")
        return {
            'status': 'error',
            'content': '',
            'timestamp': time.time(),
            'error': 'API请求失败'
        }
    
    def handle_api_response(self, response):
        # 处理API响应
        if response and response['status'] == 'success':
            content = response['content']
            _log.debug(f"处理API响应: {content}")
            
            # 根据响应内容执行相应操作
            self._execute_api_action(content)
            return True
        else:
            _log.warning(f"API响应处理失败: {response}")
            # 可以添加错误处理逻辑，例如显示错误消息
            error_msg = response.get('error', '未知错误') if response else '无效响应'
            self.dialogue_ui.add_dialogue("ralsei", f"抱歉，我现在有点不太舒服... ({error_msg})")
            self.dialogue_ui.show_dialogue()
            return False
    
    @staticmethod
    def _is_special_anim(name):
        """该动画是不是"特殊动画"（见模块级 _NON_SPECIAL_ANIM_GROUPS 的说明）。"""
        if not name:
            return False
        group = name.split('_')[0] if '_' in name else name
        return group not in _NON_SPECIAL_ANIM_GROUPS

    def _special_anim_locked(self):
        """当前是否处于"特殊动画正在播放"的锁定状态。

        锁定条件 = 一次性动画进行中（_play_once_active）**且**当前动画属于特殊类。
        walk/run/idle 与物理/施法动画即便走 play_animation_once 也不锁
        （例如 `play_animation_once("land")` 是摔倒恢复流程，必须能被后续状态接管）。
        """
        return bool(getattr(self, '_play_once_active', False)
                    and self._is_special_anim(self.current_animation))

    def change_animation(self, new_animation, force=False):
        # 安全地切换动画，带有冷却时间检查、优先级系统、spell 阶段硬拦截
        current_time = time.time()
        
        # 1) 动画不存在时：按 parts 从长到短回退到基础动画，仍找不到 → 拒绝
        #    H5 S1：这里是"静默退化"的主要发生地（回退 idle / 直接拒绝切换都不会有任何
        #    反馈）。在此记账 + 告警，行为与改造前完全一致，只是多了一条可见日志。
        if new_animation not in self.sprite_loader.sprites:
            _requested = new_animation
            base_parts = new_animation.split('_')
            found = None
            for i in range(len(base_parts), 1, -1):
                base_anim = '_'.join(base_parts[:i])
                if base_anim in self.sprite_loader.sprites:
                    found = base_anim
                    break
            if found is None and 'idle' in self.sprite_loader.sprites:
                found = 'idle'
            if found is None:
                self.sprite_loader.note_animation_miss(_requested, None, 'change_animation')
                return False
            self.sprite_loader.note_animation_miss(_requested, found, 'change_animation')
            new_animation = found
        
        # 2) 计算新动画优先级：先查 animation_priorities，否则按 group 兜底
        #    兜底优先级：spell=5, jump/splat/fall/land=4, run=3, walk=2, 其他=1
        new_group = new_animation.split('_')[0] if '_' in new_animation else new_animation
        group_priority_map = {
            'spell': 5,
            'jump': 4, 'splat': 4, 'fall': 4, 'land': 4,
            'run': 3,
            'walk': 2,
        }
        name_priority = self.animation_priorities.get(new_animation, None)
        if name_priority is not None:
            new_priority = name_priority
        else:
            new_priority = group_priority_map.get(new_group, 1)
        
        # 检查是否是不同分组的动画切换
        current_group = self.current_animation.split('_')[0] if '_' in self.current_animation else self.current_animation

        # ========== 关键 1：spell 流程阶段硬拦截 ==========
        #   walking 阶段：只允许 spell / walk 两类动画
        #   casting 阶段：只允许 spell 类（spell/spell_left）
        _spell_stage = getattr(self, '_spell_stage', None)
        if _spell_stage == 'walking':
            if new_group not in ('spell', 'walk'):
                return False
        elif _spell_stage == 'casting':
            if new_group != 'spell':
                return False
        
        # ========== 关键 1.5：躲猫猫游戏阶段硬拦截 ==========
        # 当游戏 is_playing 中，非 spell 阶段时：只允许 walk / idle / spell 三类（spell 留着给 hiding_spell 等）
        # 禁止 idle/laugh/其他 动画打断关键走路过程（尤其是 moving_to_center / moving_to_folder）
        if getattr(self, 'game_state', {}).get('is_playing') and _spell_stage is None:
            _hide_stage = getattr(self, '_hide_stage', None)
            # 只要还在走路相关阶段（moving_to_center / moving_to_folder / walking），就强制只能 walk_* 或 spell
            if _hide_stage in ('moving_to_center', 'moving_to_folder') and getattr(self, 'is_moving', False):
                if new_group not in ('walk', 'spell'):
                    return False
            else:
                # 其他游戏阶段（creating / hiding_spell 等）：禁止 laugh/dance/无聊的动画干扰
                if new_group in ('laugh', 'dance', 'sing', 'wave', 'eat'):
                    return False
        
        # ========== 关键 1.6：特殊动画"播完为止"，不允许被另一个特殊动画打断 ==========
        # 用户要求（第八轮）："如果要是播放，那就播完，不要打断……（注意，只针对特殊动画）"
        # 只拦"特殊 → 特殊"：目标是 idle/walk/run/jump/fall/splat/land/spell/item 时一律
        # 放行 —— 那些代表状态真的变了（开始走路、摔下去、AI 施法、一次性动画收尾），
        # 拦掉反而会让宠物卡在动作里。
        # `_play_once_arming` 是"正在发起这一次性动画"的短暂标记，用于放行
        # play_animation_once 自己那次 change_animation（否则会把自己锁在门外）。
        if (getattr(self, '_play_once_active', False)
                and not getattr(self, '_play_once_arming', False)
                and new_animation != self.current_animation
                and self._is_special_anim(self.current_animation)
                and self._is_special_anim(new_animation)):
            _log.debug("[动画] 特殊动画 %r 播放中，拒绝被 %r 打断",
                       self.current_animation, new_animation)
            return False

        # 检查冷却时间和优先级
        if not force:
            # 不同分组的动画切换需要更长的冷却时间
            if current_group != new_group:
                if current_time - self.last_animation_change < self.animation_change_cooldown * 2:
                    return False
            else:
                if current_time - self.last_animation_change < self.animation_change_cooldown:
                    return False
            # ========== 关键 2：优先级拦截：新动画优先级必须 >= 当前才允许覆盖 ==========
            cur_pri = getattr(self, 'current_priority', 1)
            if new_priority < cur_pri:
                return False
        
        # 执行动画切换
        is_same_group = (current_group == new_group)

        self.current_animation = new_animation
        self.current_priority = new_priority
        self.last_animation_change = current_time
        # 记录表演动画切换时间（用于最小持续时间保护）
        # 放在 change_animation 内部，确保不管谁调用（emotion_system/randomize/update_animation）
        # 都能正确记录时间。修复：此前只在 update_animation 中记录，导致其他系统触发的
        # 表演动画 _last_perf_anim_time 永远为0，最小持续时间保护失效。
        _is_perf = (new_animation not in (
            'idle', 'spell', 'spell_left', 'jump', 'jump_ready', 'jump_ball',
            'fall', 'fall_back', 'fall_mad', 'splat', 'splat_mad', 'land',
        ) and not new_animation.startswith(('walk_', 'run_')))
        if _is_perf and hasattr(self, '_last_perf_anim_time'):
            self._last_perf_anim_time = current_time

        # 从 walk_<dir> / run_<dir> / walk_<dir>_blush 等动画名里提取方向并同步
        if new_group in ('walk', 'run'):
            for d in ('down', 'up', 'left', 'right'):
                if f'_{d}' in new_animation:
                    self.previous_direction = self.current_direction
                    self.current_direction = d
                    break

        # 同组切换时保持帧索引（避免方向切换时动画从头开始），不同组重置为0
        if is_same_group:
            frame_count = len(self.sprite_loader.sprites.get(new_animation, []))
            if frame_count > 0:
                self.current_frame = min(self.current_frame, frame_count - 1)
        else:
            self.current_frame = 0
        return True
    
    def _execute_api_action(self, content):
        # 根据API响应执行相应操作
        _log.debug(f"执行API操作: {content}")
        
        # 动作映射
        action_keywords = {
            # 基本动画
            'dance': ['跳个舞', '跳舞', 'dance'],
            'sing': ['唱歌', '唱首歌', 'sing'],
            'idle': ['休息', '休息一下', 'rest'],
            'wave': ['挥手', '打招呼', 'wave'],
            'laugh': ['笑', '开心', 'laugh'],
            'cry': ['哭', '难过', 'cry'],
            'hug': ['拥抱', '抱一下', 'hug'],
            'tea': ['喝茶', 'tea'],
            'look_up': ['看上面', '向上看', 'look up'],
            'pose': ['摆姿势', 'pose'],
            'curtsy': ['行礼', 'curtsy'],
            # 窗口交互
            'jump': ['跳跃', '跳', 'jump'],
            'climb': ['爬', '爬上去', 'climb'],
            'fall': ['掉下来', '摔倒', 'fall'],
            # 应用控制
            'open_browser': ['打开浏览器', '浏览器'],
            'search': ['搜索', '查找'],
            'ppt': ['PPT', '演示文稿', '幻灯片'],
            'check_ppt': ['检查PPT', '检测演示文稿'],
            'check_browser': ['检查浏览器', '检测浏览器'],
            # 鼠标跟随
            'follow_mouse': ['追着鼠标跑', '跟随鼠标', '追鼠标'],
            'stop_follow_mouse': ['停止追鼠标', '不要追鼠标', '停止跟随']
        }
        
        # 检查动作关键词
        content_lower = content.lower()
        action_triggered = False
        
        # 检查搜索关键词
        search_keywords = ['搜索', '查找']
        search_query = None
        for keyword in search_keywords:
            if keyword in content_lower:
                # 提取搜索内容
                try:
                    search_query = content.split(keyword, 1)[1].strip()
                    if search_query:
                        self.desktop_interaction.search_in_browser(search_query)
                        self.dialogue_ui.add_dialogue("ralsei", f"我来帮你搜索关于{search_query}的内容！", "excited")
                        self.dialogue_ui.show_dialogue()
                        action_triggered = True
                except IndexError:
                    pass
                break
        
        # 检查PPT相关操作
        if not action_triggered:
            # 修复：'PPT' 大写关键词在 content_lower（全小写）中永远匹配不到，
            # 英文用户输入"ppt"时 PPT 分支失效。统一用小写关键词。
            ppt_keywords = ['ppt', '演示文稿', '幻灯片']
            for keyword in ppt_keywords:
                if keyword in content_lower:
                    # 检查具体PPT操作
                    if '播放' in content_lower or '开始' in content_lower:
                        # 查找PPT文件并播放
                        ppt_files = self.desktop_interaction.check_ppt_files()
                        if ppt_files:
                            self.desktop_interaction.ppt_control("start_slideshow", ppt_files[0]['path'])
                            self.dialogue_ui.add_dialogue("ralsei", f"开始播放{ppt_files[0]['name']}！", "happy")
                        else:
                            self.dialogue_ui.add_dialogue("ralsei", "没有找到PPT文件呢！", "sad")
                    elif '下一张' in content_lower:
                        # 需要获取当前打开的PPT并切换
                        self.desktop_interaction.ppt_control("next_slide")
                        self.dialogue_ui.add_dialogue("ralsei", "已切换到下一张幻灯片！", "happy")
                    elif '上一张' in content_lower:
                        self.desktop_interaction.ppt_control("previous_slide")
                        self.dialogue_ui.add_dialogue("ralsei", "已切换到上一张幻灯片！", "happy")
                    elif '停止' in content_lower or '结束' in content_lower:
                        self.desktop_interaction.ppt_control("stop_slideshow")
                        self.dialogue_ui.add_dialogue("ralsei", "已停止PPT放映！", "happy")
                    elif '检查' in content_lower or '检测' in content_lower:
                        # 检查PPT文件。修复：原来调用的 check_ppt_windows / check_ppt_files
                        # 都是 main 上不存在的方法（AttributeError），而且那两条是"内置台词"
                        # 生成器（第六轮已删）。这里只做事实性回答。
                        try:
                            _ppt = self.desktop_interaction.check_ppt_files()
                        except Exception as e:
                            _log.debug("main 防御性异常（已忽略）: %s", e)
                            _ppt = []
                        self.dialogue_ui.add_dialogue(
                            "ralsei", f"我找了一下，桌面上有 {len(_ppt or [])} 个 PPT 文件。", "curious")
                    else:
                        # 显示PPT帮助
                        self.dialogue_ui.add_dialogue("ralsei", "我可以帮你控制PPT，比如播放、切换幻灯片等！", "helpful")
                    self.dialogue_ui.show_dialogue()
                    action_triggered = True
                    break
        
        # 检查浏览器相关操作
        if not action_triggered:
            browser_keywords = ['浏览器']
            for keyword in browser_keywords:
                if keyword in content_lower:
                    if '打开' in content_lower:
                        self.open_browser_for_ralsei()
                    else:
                        # 原 check_browser_windows 是"内置台词"生成器（第六轮已删），
                        # 这里改成事实性回答：报出当前检测到的浏览器窗口数量。
                        try:
                            _bw = self.desktop_interaction.identify_browser_windows()
                        except Exception as e:
                            _log.debug("main 防御性异常（已忽略）: %s", e)
                            _bw = []
                        self.dialogue_ui.add_dialogue(
                            "ralsei", f"现在开着 {len(_bw or [])} 个浏览器窗口呢。", "curious")
                    action_triggered = True
                    break
        
        # 检查窗口跳跃操作
        if not action_triggered:
            jump_keywords = ['跳跃', '跳']
            for keyword in jump_keywords:
                if keyword in content_lower:
                    # 检查附近窗口并跳跃
                    self.check_nearby_windows(self.pos())
                    action_triggered = True
                    break
        
        # 检查爬窗操作
        if not action_triggered:
            climb_keywords = ['爬', '爬上去']
            for keyword in climb_keywords:
                if keyword in content_lower:
                    self.climb_to_top_window()
                    action_triggered = True
                    break
        
        # 检查鼠标跟随操作
        if not action_triggered:
            follow_keywords = ['追着鼠标跑', '跟随鼠标', '追鼠标']
            for keyword in follow_keywords:
                if keyword in content_lower:
                    self.start_following_mouse()
                    action_triggered = True
                    break
        
        if not action_triggered:
            stop_follow_keywords = ['停止追鼠标', '不要追鼠标', '停止跟随']
            for keyword in stop_follow_keywords:
                if keyword in content_lower:
                    self.stop_following_mouse()
                    action_triggered = True
                    break
        
        # 检查基本动画和其他动作
        if not action_triggered:
            for action, keywords in action_keywords.items():
                for keyword in keywords:
                    if keyword in content_lower:
                        # 处理特殊动作
                        if action == 'follow_mouse':
                            # 不允许跟随鼠标，忽略此命令
                            self.dialogue_ui.add_dialogue("ralsei", "我更喜欢自己走来走去呢！", "happy")
                            self.dialogue_ui.show_dialogue()
                            action_triggered = True
                        elif action == 'stop_follow_mouse':
                            # 停止跟随鼠标（如果正在跟随）
                            self.stop_following_mouse()
                            action_triggered = True
                        else:
                            # 安全切换动画
                            self.change_animation(action)
                            action_triggered = True
                        break
                if action_triggered:
                    break
        
        # 总是显示对话（除非已经显示过）
        if not action_triggered:
            self.dialogue_ui.add_dialogue("ralsei", content, "happy")
            self.dialogue_ui.show_dialogue()
    
    def get_system_info(self):
        # 获取系统信息，用于API请求
        import psutil
        import platform
        import datetime
        
        # 获取电脑状态信息
        cpu_usage = psutil.cpu_percent(interval=0.1)
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage('/')
        battery = psutil.sensors_battery()
        net = psutil.net_io_counters()
        boot_time = datetime.datetime.fromtimestamp(psutil.boot_time())
        uptime = datetime.datetime.now() - boot_time
        
        # 获取当前运行的进程数量
        process_count = len(psutil.pids())
        
        # 获取网络状态
        try:
            # 检查是否连接到网络
            import socket
            socket.create_connection(('www.baidu.com', 80), timeout=2)
            network_status = 'connected'
        except OSError:
            network_status = 'disconnected'
        
        # 构建电脑状态信息
        computer_info = {
            'cpu_usage': cpu_usage,
            'memory_usage': memory.percent,
            'memory_total': round(memory.total / (1024 ** 3), 2),  # 转换为GB
            'memory_available': round(memory.available / (1024 ** 3), 2),  # 转换为GB
            'disk_usage': disk.percent,
            'disk_total': round(disk.total / (1024 ** 3), 2),  # 转换为GB
            'disk_used': round(disk.used / (1024 ** 3), 2),  # 转换为GB
            'battery_percent': battery.percent if battery else None,
            'battery_plugged': battery.power_plugged if battery else None,
            'network_status': network_status,
            'network_sent': round(net.bytes_sent / (1024 ** 2), 2),  # 转换为MB
            'network_recv': round(net.bytes_recv / (1024 ** 2), 2),  # 转换为MB
            'uptime_hours': round(uptime.total_seconds() / 3600, 2),
            'process_count': process_count,
            'platform': platform.system(),
            'platform_version': platform.version(),
            'python_version': platform.python_version(),
            'current_time': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
        
        # 获取Ralsei的状态信息
        ralsei_info = {
            # 修复：pet_ai 没有 get_current_state() 方法（启用 AI 后 update_ai 周期性
            # AttributeError 崩溃）。pet_ai 有 state 属性（idle/move/interact/play/rest），
            # 直接读取并做容错。
            'pet_state': getattr(getattr(self, 'pet_ai', None), 'state', 'idle'),
            'energy': self.energy_hunger.get_energy(),
            'hunger': self.energy_hunger.get_hunger(),
            'current_animation': self.current_animation,
            'position': {
                'x': self.pos().x(),
                'y': self.pos().y()
            },
            'emotion': self.emotion_system.get_current_emotion(),
            'level': self.social_growth.get_level(),
            'experience': self.social_growth.get_experience()
        }
        
        # 组合系统信息
        system_info = {
            'ralsei': ralsei_info,
            'computer': computer_info,
            'weather': self.weather_system.get_current_weather(),
            'timestamp': time.time()
        }
        return system_info
    
    def _async_api_request(self, prompt, callback=None, **kwargs):
        # 异步发送API请求，避免阻塞主线程
        import threading
        
        def _request_thread():
            try:
                response = self.send_api_request(prompt, **kwargs)
                # 修复：原实现在线程内调用 QTimer.singleShot —— 工作线程没有 Qt 事件循环，
                # 定时器永不触发，API 响应被静默丢弃。改用 Qt Signal 跨线程投递到主线程。
                self._api_result.emit(response, callback)
            except Exception as e:
                _log.warning(f"[API请求] 线程异常: {e}")
                # 异常时也把错误结果发回主线程，避免静默失败
                self._api_result.emit({'status': 'error', 'content': '', 'timestamp': time.time(),
                                       'error': str(e)}, callback)
        
        # 启动异步线程
        thread = threading.Thread(target=_request_thread, daemon=True)
        thread.start()
        return thread

    def chat_with_ai(self, text, on_reply, on_delta=None, lean=False,
                     speaker=None, system_override=None, remember=True,
                     model=None):
        """把用户输入交给本地 AI（后台线程，不卡 UI），完成后在主线程回调
        on_reply(reply_str 或 None)。

        - 未启用 API / api_client 未实现 / 请求失败 / 超时：一律回调 None，
          由调用方回退到内置规则对话。
        - 这是"培养的本地 Ralsei"（Ollama / OpenAI 兼容端点）的主对话端口：
          配置对话框里填 base_url + model（如 http://localhost:11434 / ralsei）即可。
        - 训练调优：把「角色设定 + 当前状态上下文 + 最近对话历史」一起交给模型，
          让 Ralsei 的对话连贯、贴角色、能感知当下（时间/天气/心情/精力/记忆）。
        - **流式（S8）**：传了 `on_delta` 且配置开启 `api.stream` 时，模型每吐一段
          就回调一次（在主线程上），对话框可以"边收边打"，首字延迟从
          "整句生成完"（实测 0.9~6.0s）降到 ~0.23s；`on_delta(None)` 表示
          "把已经显示出去的半句擦掉"（护栏判退后要重采样）。
        - **lean（S7 事件台词专用）**：只发 persona，**不发**上下文/话题锚/记忆召回
          与对话历史。原因不是省 token，是**省 prefill**：Ollama 的 KV 前缀缓存只
          复用"从头逐字相同"的那一段，而上下文尾巴每轮都变（时段/精力/话题/回忆），
          实测让首字从 0.63s 涨到 1.82s（+1.19s），history 再 +0.52s —— 叠加后
          2.5~3.0s，**必超** S7 的 1200ms 首字兜底，事件 AI 等于永远不生效。
          证据：`code-quality-audit/人味改造-2026-09-18/_evidence/probe_prefix_cache.txt`。
          代价：事件回复不再知道"现在几点/刚才在聊什么"—— 事件是 ≤24 字的触觉反应，
          不需要这些；**对话路径（send_message）不传 lean，行为不变**。
        - ★ **`speaker`（第55轮）**：这一轮开口的是谁。
          `None` / `'ralsei'` ⇒ 老路径： system = persona 全文 **+ 训练纠正尾块**
          （`_with_ralsei_patch`，第137轮接上）；人设正文、上下文、话题锚、
          记忆召回、关系、历史、护栏比对集合全部照旧。
          （第137轮之前这里写的是"一个字节都不变" —— 现在 system 尾部多了那 160 字，
            它**不随轮次变**，所以 KV 前缀缓存语义没变，但"字节完全一致"不再成立。）
          传了别的 id ⇒ NPC 路径：system 只由 `npc_system_prompt()` 装配
          （人设 + 他自己的记忆 + 共有的环境），**且回复只写进他自己的记忆**。
          ★ 为什么 NPC 路径连"关系档位 / 世界观召回 / 话题锚"都跳过：
            这些状态全都归属 **Ralsei 本人**（信任度是对主人的、话题锚是这一场对话的）。
            给 NPC 挂上去，就会听到"苏西"用自己的口吻讲出 Ralsei 和主人的关系 ——
            那正是用户说的「葫芦娃千里眼顺风耳」。
        - ★ **`system_override`（第55轮）**：直接指定 system（用于"跟随决策"这种
          一问一答、不值得跑整套装配的场合）。给了它就**跳过全部装配**。
        - ★ **`remember`（第55轮）**：NPC 路径下"要不要把这一问一答记进他自己的记忆"。
          跟随决策是**内部问句**（"跟不跟？"不是台词），它必须显式传 `False`：
            ① 把"follow"这种单词记成他说过的话，下一次拼 prompt 会显得莫名其妙；
            ② 更要命的是护栏的"车轱辘话"判定会拿它当历史 —— 同一个决策词被问两次时
               第二次会被判成"重复自己"直接判退，决策就**静默退回分层策略**了。
        - ★ **`model`（第55轮）**：**按请求**覆盖 Ollama 模型名。
          `None` / 空串 ⇒ 不覆盖，用 `config.json` 的 `api.model`（**Ralsei 与 NPC
          共用同一个**）—— 也就是说 NPC 拿到的本就是 7B（`ralsei:v4` = qwen2.5:7b）。
          为什么保留这个口子：`assets/npc/_registry.json` 每条 NPC 都有自己的 `model`，
          不接线的字段就是"登记了没人读"的假账（见 `api_client._chat_payload` 的注释）。
          当前注册表里该字段**故意全为 `None`**：不额外常驻第二份 7B 权重，
          真需要单独换模型时填一个 Ollama 里真实存在的句柄即可。
        """
        # ★ 第55轮：这一轮是不是 NPC 在说话（`''` 与 `'ralsei'` 都算老路径）
        _npc_id = speaker if (isinstance(speaker, str) and speaker
                              and speaker != 'ralsei') else None
        _is_npc = _npc_id is not None
        _sys_fixed = _is_npc or (system_override is not None)
        # NPC 回复要在**主线程**里落进他自己的记忆（工作线程绝不碰共享状态）
        if _is_npc and remember:
            _npc_reply_cb = on_reply

            def on_reply(_resp, _npc_id=_npc_id, _cb=_npc_reply_cb):  # noqa: F811
                """★ NPC 的回复先落进**他自己**的记忆，再交给上层显示。

                为什么在这里（而不是工作线程里）：`MiniMemory` 不是线程安全的，
                而这条回调经 Qt 队列投递、**在主线程**执行；工作线程只负责推理。
                """
                try:
                    if isinstance(_resp, str) and _resp.strip() \
                            and self.npc_memory is not None:
                        self.npc_memory.remember(
                            _npc_id, _resp, who=_npc_id, scene=self._npc_scene_id())
                        self.npc_memory.save(_npc_id)
                except Exception as e:
                    _log.debug('NPC %s 记忆落盘异常（已忽略）: %s', _npc_id, e)
                if _cb is not None:
                    _cb(_resp)

        # 载体层状态：记下"主人刚开口"的时刻。主线程写、主线程读（本方法在主线程调用），
        # 供 _build_ai_context 派生"被冷落多久"这类语气 —— 模型自己看不到时钟，
        # 也看不到"主人已经很久没理我"这种**跨轮**事实，这类状态只有 App（载体）持有。
        # 刻意放在 api_enabled 判断**之前**：AI 关着的时候也要记，否则一关开关就"失忆"，
        # 再打开会立刻说"主人很久没跟我说话了"（把开关当成冷落）。
        # ★ 第55轮：**只对 Ralsei 记**。它是"主人和 Ralsei 之间"的事实，
        #   跟 NPC 聊两句不该让 Ralsei 觉得"刚才跟你聊过"（状态层面的串味）。
        if not _is_npc:
            try:
                self._last_user_chat_ts = time.time()
            except Exception as e:
                _log.debug("main 防御性异常（已忽略）: %s", e)
            # ★ 第243轮：用户又跟 Ralsei 说话了 ⇒「正在跟某个 NPC 说话」作废。
            self._npc_talking = None
        if not self.api_enabled:
            try:
                on_reply(None)
            except Exception as e:  # 修复：原先静默吞噬
                _log.debug("main 防御性异常（已忽略）: %s", e)
            return
        import threading

        # —— 流式接收方登记（只在主线程做，工作线程只读快照）——
        # 世代号：同一时间只允许一个请求往对话框写字。用户在新消息里已经
        # 递增过 dialogue_ui 的 _ai_seq，这里再发一道"分片级"的闸。
        _stream_on = bool(callable(on_delta)) and self._ai_stream_enabled()
        self._ai_delta_gen = getattr(self, '_ai_delta_gen', 0) + 1
        _gen = self._ai_delta_gen
        # ★ 第74轮（B9）：**只有带接收方的请求才占槽**（连"槽世代"一起推进）。
        #   无 on_delta 的后台请求以前会把槽覆盖成 None —— 前台的分片就再也写不出来。
        if _stream_on:
            self._ai_delta_sink = on_delta
            self._ai_delta_sink_gen = _gen

        # —— 主线程先准备好上下文与历史（避免工作线程跨线程读 UI/子系统状态）——
        # 第十八轮：用户消息保持**纯原话**。【此刻】/话题锚/记忆召回一律挂到 system 尾部。
        # 实测把它们拼在用户消息前面时，模型会把它当成"用户说的那段话"，
        # 甚至直接复述成回答（见 Ralsei对话人味诊断与训练方案_2026-09-18.md §E4-V0）。
        user_msg = text
        history = []
        # lean（事件台词）**不发历史**：历史每轮都在变，同样让前缀缓存失效
        # （实测 +0.52s），而且触点反应本来就不需要"接着上一句说"。
        # ★ 第55轮：`_sys_fixed`（NPC / 自定义 system）也不发 ——
        #   NPC 的历史已由 `npc_system_prompt()` 折进他自己的 system，
        #   而 `dialogue_ui` 的历史是 **Ralsei 的**，取来就是把别人的记忆喂给他。
        if not lean and not _sys_fixed:
            try:
                history = self.dialogue_ui.get_ai_history(limit=6) \
                    if getattr(self, 'dialogue_ui', None) else []
            except Exception as e:  # 修复：原先静默吞噬
                _log.debug("main 防御性异常（已忽略）: %s", e)
        # NPC 路径的护栏比对集合 = **他自己**说过的话（不是 Ralsei 的历史）。
        # 在主线程先取快照：`MiniMemory` 非线程安全，工作线程只读这份快照。
        _npc_recent = []
        if _is_npc:
            try:
                _npc_recent = [it.get('text') for it in
                               self.npc_memory.history(_npc_id, limit=12)
                               if isinstance(it, dict) and it.get('who') == _npc_id]
            except Exception as e:
                _log.debug("main 防御性异常（已忽略）: %s", e)
        # 角色系统提示词：**单一真源 = assets/ralsei_persona.md**（内含"我是谁 /
        # 我现在在哪 / 我怎么说 / 示范"四节）。
        # 为什么必须由 App 发过去：实测 Ollama 会用 messages 里的 system **整体替换**
        # Modelfile 的 SYSTEM（不传 system 时角色设定生效 prompt_eval_count=1237，
        # 传了之后骤降到 41）——也就是说，只把设定写在模型的 Modelfile 里，
        # 在真实应用里**一次都不会生效**。
        # ★ 第55轮：`_sys_fixed` 时 system 由别处给定，这里**不覆盖**。
        if _sys_fixed:
            if system_override is not None:
                system = str(system_override)
            else:
                system = self.npc_system_prompt(_npc_id, heard=text)
                if not system:
                    # 没登记 / 没装设定 ⇒ **明确沉默**。
                    # 不许退回 Ralsei 的人设：那会让"苏西"用雷尔赛的口吻说话，
                    # 而用户看不出这是降级（正是最该防的那种假象）。
                    _log.info('NPC %s 没有 system（未登记或没装设定）⇒ 这一句不说话', _npc_id)
                    on_reply(None)
                    return
        else:
            system = self._build_persona_prompt()
            # ★ 第137轮：把 `patches["ralsei"]` **真的接上**（第134轮登记的"零读取"缺口）。
            #   注意 `_build_persona_prompt()` 读盘失败会退回 `_PERSONA_FALLBACK`，
            #   这条补丁在**两种情况下都追加**：它讲的是"不造名字 / 两三句"，
            #   跟哪一份人设正文都无关。
            system = _with_ralsei_patch(system)
        # lean（事件台词）：只发 persona + 这一块**常量**训练纠正 → 逐字节稳定，
        # 每次事件仍命中 KV 前缀缓存 → 首字回到 0.6s 量级（实测见 docstring 的 probe 出处）。
        # （本次改动之前这里写的是"一个字节都不变"；现在多了这 160 字，
        #   但它**不随轮次变**，所以缓存语义不变。）
        # 注意这里连 `_build_ai_context()` 都跳过：它内部会读天气/情绪/记忆，
        # 开销虽小但**每轮结果不同**，挂了就等于把缓存打掉。
        _ctx = "" if (lean or _sys_fixed) else self._build_ai_context()
        # 环境信息作为独立小节挂在 system 尾部，而不是塞进用户消息
        if _ctx:
            system = system + "\n\n" + _ctx
            # ★ 第156轮：**欠账**也挂尾部（与 NPC 线同一条 `_errand_backlog_brief`）。
            #   为什么必须走 system 而不是只写记忆：`history_block` 只取最后 12 条，
            #   2 条改派痕迹 + 12 句闲聊就整段出窗（本轮探针 P1 实测）。
            #   ★ lean（事件台词）与 `_sys_fixed` 走不到这里 ⇒ 逐字节稳定不变；
            #     欠账为空时也不加 ⇒ 没被派过差事的人 prompt 一个字节都不变。
            _backlog = _errand_backlog_brief(self, 'ralsei')
            if _backlog:
                system = system + "\n\n" + _backlog
        # 对话注意力（第九轮）：把"我们现在在聊什么"交给模型。
        # 用户要求："把那个 AI 整的有些注意力哈，别到时候聊着一个话题呢突然就切换了。"
        # 只把最近的 6 轮原文交给模型，它每轮都要自己猜"该聊什么"，很容易被一句话带跑；
        # 这里补上显式的注意力焦点（当前话题 + 轮数 + 悬置问题），
        # 并明确要求"除非主人自己换话题，否则别跳"。见 modules/conversation_focus.py。
        try:
            _focus = (self.dialogue_ui.get_focus_brief()
                      if getattr(self, 'dialogue_ui', None) is not None else "")
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("main 防御性异常（已忽略）: %s", e)
            _focus = ""
        if _focus and not lean and not _sys_fixed:
            system = system + "\n\n" + _focus

        # 记忆（第九轮）：由主人这句话联想"零星的记忆片段"，让 Ralsei 自然地想起来。
        # 要求："在需要的时候脑子里会根据一些零星的记忆片段自动重构当时的场景"。
        # 只在真想起东西时才拼进提示词（recall_text 无命中返回空串），不会硬编。
        _recall_token = None
        _ms = None
        try:
            _ms = getattr(self, 'memory_system', None)
            # lean：recall_text 会跑记忆图检索（比其它几项都贵），事件也用不上
            _recall = (_ms.recall_text(text, limit=3)
                       if not lean and _ms is not None
                       and callable(getattr(_ms, 'recall_text', None)) else "")
            # ★ 第227轮：记下这次召回的 token —— 回复真出来以后回填 `recall_feedback`
            #   （反馈学习边权原来全仓零调用）。
            if _recall:
                _recall_token = getattr(_ms, '_last_recall_token', None)
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("main 防御性异常（已忽略）: %s", e)
            _recall = ""
        if _recall and not lean and not _sys_fixed:
            system = system + "\n\n" + _recall

        # 初始记忆（第二十轮）：世界观**不再常驻 system 前缀**，改成按需召回。
        # 用户口径：「没必要每次让他说话的时候都读取完整的世界观啊，可以按照语言的
        # 关联性去单个读取或是一定范围内读取，就和咱那个记忆系统一样，或是说这个
        # 世界观本就是他自己自带的初始记忆」。
        # 收益有两层，第二层更要紧：
        #   ① 常驻前缀 ~4380 → ~2800 tokens；
        #   ② **保 KV 前缀缓存** —— 世界观原是 system 中部的固定长文本，
        #      它一抽掉，骨架前缀更短且更稳，Ollama 复用的那一段更不容易被打断。
        # lean（事件台词）跳过：事件是 ≤24 字的触觉反应，聊不到"黑暗喷泉"这类话题，
        # 而它每轮都要跑一遍词表匹配 —— 省下的 prefill 比省 token 重要。
        # 失败一律静默：召回不到就当这轮没聊到那边（返回空串），绝不让链路掉线。
        try:
            _wv = ""
            if not lean and not _sys_fixed:
                _wv = getattr(self, '_worldview_recall_text', None)
                if not callable(_wv):
                    from modules import worldview_recall as _wr
                    _wv = _wr.recall_text
                    self._worldview_recall_text = _wv
                _wv = _wv(text, limit=2)
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
            _wv = ""
        if _wv and not _sys_fixed:
            system = system + "\n\n" + _wv

        # 关系（第二十轮）：把**当前档位**变成一句话挂进 system。
        # 位置刻意在所有"临时状态"（【此刻】/话题锚/回忆/想起的事）**之前** ——
        # 关系比这些变化得慢得多，放在前缀更靠前的位置，跨轮更容易保持逐字相同，
        # KV 缓存复用得更长（Ollama 只复用"从头逐字相同"的那一段）。
        # lean（事件台词）跳过：事件是 ≤24 字的触觉反应，装不下"态度的差别"，
        # 而且它每轮都要重算 —— 那正是 S7 首字兜底要避开的东西。
        # 记账也放在这里：**只有真发起了一轮对话才算一次相处**（见下）。
        _rel_brief = ""
        _nerv_brief = ""
        try:
            _rel = getattr(self, 'relationship', None)
            if _rel is not None and not lean and not _sys_fixed:
                # 先记账再取 brief：这样"这一轮"的影响立刻体现在语气上，
                # 而不是延迟一轮（用户能感知到的延迟 = "他反应慢半拍"）。
                # 事件类型由轻量规则判定（modules/relationship.classify），
                # 确定性、可回归；判错也只是多涨/少涨一点点，不会走样。
                from modules import relationship as _relmod
                _ev = _relmod.classify(text)
                _old_st, _new_st, _delta = _rel.note(_ev)
                # ★ B4（第75轮）：关系段之后追加**当下状态段**（紧张度）。
                #   用户口径「结巴…这有点不好」⇒ 减少但不许到 0；人设原文
                #   「越紧张越明显，平常聊天基本不结巴」⇒ 结巴由**紧张度**驱动。
                #   ⚠️ 两段**分开追加**而不是并进 `brief()`：它们变化节奏不同 ——
                #     关系档位很慢、紧张度逐轮跳动。KV 前缀复用只认"从头逐字相同"，
                #     把易变段并进稳定段会把整段关系前缀一起作废（第30轮的教训）。
                #   ⚠️ `_ev` 必须传进去：紧张度 = 档位基线 + 本轮事件瞬时影响，
                #      "被凶了会慌"这条正是由此落地（见 `_EVENT_NERVOUSNESS`）。
                _rel_brief = _rel.brief()
                _nerv_brief = _rel.nervous_brief(_ev)
                if _old_st != _new_st:
                    _log.info("[关系] 档位变化 %s → %s（%s）",
                              _old_st, _new_st, _rel.describe())
                try:
                    _log.debug("[关系] 紧张度=%.3f（事件=%s）",
                               _rel.nervousness(_ev), _ev)
                except Exception:
                    pass
                try:
                    _rel.save()
                except Exception as e:
                    _log.debug("main 防御性异常（已忽略）: %s", e)
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
            _rel_brief = ""
            _nerv_brief = ""
        if _rel_brief:
            system = system + "\n\n" + _rel_brief
        # ★ B4：当下状态段紧跟在关系段之后（同一处追加点，少一层心智负担）。
        if _nerv_brief:
            system = system + "\n\n" + _nerv_brief

        # ★★★ 第三十轮：把「每轮必变」的部分整体挪到 system **最末尾**，
        # 并且把对话历史也**折进 system**（不再作为独立 messages 送）。
        #
        # 为什么（实测证据 `_evidence/ttf_strategy_7b.txt`，7B 底座、真实轮次）：
        #   Ollama 只复用「从 prompt 开头起、逐字相同」的最长前缀。
        #   现状的 messages 顺序是 [system, history…, user]，而 system 里
        #   夹着【此刻】/话题焦点/记忆召回 —— 这些**每轮都变**，一变就把
        #   system 及其之后（含 history）全部作废，整段重算。
        #
        #   同一批 4 轮真实对话，两种排布的平均首字：
        #     变化段在中部（原样）        6.549s   ← 超用户 5s 目标
        #     变化段压末尾 + 历史折进 system  4.601s   ← 达标
        #   （另有「system 恒为 persona、状态塞进 user 消息」能到 2.808s，
        #     但那正是第十八轮否掉的做法 —— 模型会把贴在 user 前的状态
        #     当成"用户说的话"甚至复述出来，**不用**。）
        #
        # 为什么把历史也折进 system：历史同样是"每轮都在变"的东西。
        # 只要它出现在 system 之后，system 一变它照样全废；折进 system 尾部后，
        # 它和变化段同处"可变尾巴"，而 persona + 关系（稳定段）能被完整复用。
        # 副作用（真机核对过）：模型对"谁说了什么"的理解反而更准 ——
        # 历史带 [user]/[assistant] 前缀后，比裸 messages 更不容易张冠李戴。
        #
        # ★ 这一段只改**排布**，不改任何一段的内容 —— persona、上下文、
        #   焦点、记忆、关系、历史，一个字都没删（符合用户口径「prompt 尽量完整」）。
        _hist_block = ""
        if history and not lean and not _sys_fixed:
            _hist_lines = []
            for _hr, _hc in history:
                _hist_lines.append("[%s] %s" % (
                    '你' if _hr == 'assistant' else '他', _hc))
            if _hist_lines:
                _hist_block = "【我们刚才说的话】\n" + "\n".join(_hist_lines)
        if _hist_block:
            system = system + "\n\n" + _hist_block

        def _emit_delta(piece):
            """把一个分片投递到主线程（工作线程绝不直接碰 UI）。
            piece 为 None = 作废已显示内容（护栏判退 → 重采样）。"""
            self._api_delta.emit(_gen, piece)

        def _worker():
            try:
                cli = self.api_client
                if cli is None or not getattr(cli, 'enabled', False):
                    self._api_result.emit(None, on_reply)
                    return
                opts = self._ai_chat_options()
                # ★ 第55轮：按请求覆盖模型名（NPC 自己的 `model` 字段真被读到这里）。
                #   只在**给了非空字符串**时才塞进 opts —— 否则键都不出现，
                #   `api_client._chat_payload` 走"不覆盖"分支，老路径逐字不变。
                if isinstance(model, str) and model.strip():
                    opts['model'] = model
                # 最近说过的台词（车轱辘话判定的唯一比对集合，见 _is_repeat_of_recent）
                # ★ 第55轮：NPC 路径取**他自己**说过的话（`_npc_recent`，主线程取的快照）——
                #   拿 Ralsei 的历史来判，等于用别人的话去"抓"他的重复。
                recent = (list(_npc_recent) if _is_npc
                          else [c for _r, c in history if _r == 'assistant'])
                # ★ 第三十轮：历史已折进 system 尾部（见上方 _hist_block），
                # 这里**不再重复发** messages 形式的历史 —— 发两份既浪费 token，
                # 又会让"历史"重新出现在 system 之后、把缓存尾巴拉长。
                # lean（事件台词）本来就无历史，这里一律空。
                _hist_for_api = []
                # 能真流式就用流式；老 provider 没实现 chat_stream 时回落阻塞 chat
                # （基类给了一个"回落 chat + 单次回调"的默认实现，见 api_client）
                _sfn = getattr(cli, 'chat_stream', None) if _stream_on else None

                def _ask(sys_prompt, ask_opts):
                    """发一次对话请求（流式优先），返回原始文本或 None。"""
                    if callable(_sfn):
                        return _sfn(user_msg, system_prompt=sys_prompt,
                                    history=_hist_for_api, on_delta=_emit_delta, **ask_opts)
                    return cli.chat(user_msg, system_prompt=sys_prompt,
                                    history=_hist_for_api, **ask_opts)

                # ★★ 128 续：本回合**要不要放行那一句结巴** —— 必须在发请求**之前**定一次。
                #   为什么不能等到收尾护栏再定：流式层（`dialogue_ui._sanitize_stream`
                #   → `_sanitize_partial_reply`）在请求过程中就把字打到屏幕上了，
                #   两处若各算一次，会出现"流式削了、收尾又留下来"或反之 ⇒ 字缩回去/凭空多出来。
                _hes_allow = set_head_hesitation_allowance(
                    getattr(self, '_hes_gap', 0) >= getattr(self, 'HES_ALLOW_GAP', 50))
                reply = _ask(system, opts)
                # ★ 第208轮：AI 探活失败（没启动/连不上）⇒ 主线程弹一次降级提示，
                #   不再让用户对着"20 秒静默重试后沉默"猜原因。
                if reply is None and callable(getattr(cli, 'probe', None)):
                    try:
                        if not cli.probe():
                            self._ai_notice.emit(
                                '（本地 AI 没连上：%s 未启动，暂时说不了话）'
                                % getattr(cli, 'base_url', ''))
                    except Exception:
                        pass
                # 输出护栏：小模型（3B）会自问自答续写、把同一句话反复念，
                # 清洗后才交给 UI（见 _clean_ai_reply）
                # ★ 第140轮：把说话人一起传下去 —— 长度规格是**按角色卡**取的
                cleaned = self._clean_ai_reply(reply, recent=recent, speaker=speaker)
                # 护栏判退（重复自己的旧台词 / 整条续写 / 只有标点）时**重采样一次**，
                # 而不是直接沉默：这类判退的成因是"这一次采样又落在了记忆里那句上"，
                # 抬高温度 + 明确要求换个说法，重采样几乎必出一条新的。
                # 只有"模型确实说了话却被判退"才重试；模型主动沉默（空回复）不重试。
                if cleaned is None and isinstance(reply, str) and reply.strip():
                    try:
                        # 流式时被判退的那半句**已经打到屏幕上了**，必须先在 UI 上擦掉，
                        # 否则重采样出的新句子会接在旧句子后面（用户看到两句话黏一起）。
                        # 这个 None 与随后的分片走的是同一个信号连接，Qt 队列保证先后顺序。
                        if callable(_sfn):
                            _emit_delta(None)
                        retry_opts = dict(opts)
                        retry_opts['temperature'] = min(
                            1.0, float(opts.get('temperature', 0.85)) + 0.1)
                        reply2 = _ask(
                            system + "\n\n" + RalseiPet._RETRY_NUDGE, retry_opts)
                        cleaned = self._clean_ai_reply(reply2, recent=recent,
                                                      speaker=speaker)
                        _log.debug("[本地AI] 护栏判退后重采样：%r → %r",
                                   (reply or '')[:40], (cleaned or '')[:40])
                    except Exception as e:
                        _log.debug("main 防御性异常（已忽略）: %s", e)
                # ★ 第227轮：这轮回复真的说出来了 ⇒ 那次回忆算"用上了"（反馈学习）。
                if cleaned and _recall_token is not None and _ms is not None:
                    try:
                        _ms.recall_feedback(_recall_token, success=True, used=1)
                    except Exception as e:
                        _log.debug("main 召回反馈异常（已忽略）: %s", e)
                self._api_result.emit(cleaned, on_reply)
            except Exception as e:
                _log.warning(f"[本地AI] 对话请求异常: {e}")
                self._api_result.emit(None, on_reply)

        threading.Thread(target=_worker, daemon=True).start()

    def _build_ai_context(self) -> str:
        """构造发给本地 AI 的「此刻状态」上下文块（自然语言，非 JSON）。

        内容：时段、天气、心情、精力/饥饿、记忆到的用户偏好。
        任何子系统异常都静默降级为省略对应项，绝不让对话链路崩溃。
        """
        parts = []
        try:
            _h = time.localtime().tm_hour
            if 5 <= _h < 8:
                _tod = "清晨"
            elif 8 <= _h < 11:
                _tod = "上午"
            elif 11 <= _h < 13:
                _tod = "中午"
            elif 13 <= _h < 17:
                _tod = "下午"
            elif 17 <= _h < 19:
                _tod = "傍晚"
            elif 19 <= _h < 23:
                _tod = "晚上"
            else:
                _tod = "深夜"
            parts.append(f"现在是{_tod}")
        except Exception as e:
            _log.debug("AI 上下文：时段分片获取失败（已忽略）: %s", e)
        try:
            _w = self.weather_system.get_current_weather()
            if _w:
                parts.append(f"天气{_w}")
        except Exception as e:
            _log.debug("AI 上下文：天气分片获取失败（已忽略）: %s", e)
        try:
            _e, _ev = self.emotion_system.get_current_emotion()
            if _e:
                parts.append(f"心情{_e}")
        except Exception as e:
            _log.debug("AI 上下文：心情分片获取失败（已忽略）: %s", e)
        try:
            # 分档而不是只报"低"：状态越具体，语气才有得变 ——
            # "有点疲惫"和"累得快撑不住"该是两个不同的反应。
            _energy = self.energy_hunger.get_energy()
            _hunger = self.energy_hunger.get_hunger()
            if _energy < 20:
                parts.append("你累得快撑不住了")
            elif _energy < 45:
                parts.append("你有点疲惫")
            elif _energy > 85:
                parts.append("你精神很好")
            if _hunger < 20:
                parts.append("你肚子饿得厉害")
            elif _hunger < 45:
                parts.append("你肚子有点饿")
        except Exception as e:
            _log.debug("AI 上下文：精力/饥饿分片获取失败（已忽略）: %s", e)
        # 载体状态：此刻在哪儿、正在干什么。与驱动动画的是**同一份状态** ——
        # "站窗口上/在走动/正在掉下去"本来就该影响他怎么说话。
        try:
            if getattr(self, 'is_falling', False):
                parts.append("你正从高处往下掉")
            elif getattr(self, 'is_moving', False):
                parts.append("你正在走动")
            elif getattr(self, 'current_window', None) or getattr(self, 'window_level', 0):
                parts.append("你站在一个打开的窗口上")
            else:
                parts.append("你站在桌面上")
        except Exception as e:
            _log.debug("AI 上下文：载体状态分片获取失败（已忽略）: %s", e)
        # ★★ 场景分片（第75轮补）：**"我现在在哪"**。
        #
        # 为什么必须补：产品的核心口径是"把原作的世界搬到桌面上，桌面也是一个场景"
        # （第 42~50 轮已把 1,014 个原作场景接进来）。可 `_build_ai_context()`
        # 里**从来没有"我在哪"** —— AI 只知道"站在桌面上"，不知道桌面上开着的是
        # 城堡镇还是黑暗世界。于是用户说"咱要不去城堡镇吧"，AI 只能当成抽象愿望，
        # 回一句"不要放弃，继续努力"这种通用鼓励。
        #
        # ★ `SceneState.describe()` 是第 36 轮就写好的**唯一入口**（注释原文：
        #   "给 AI 上下文注入用的唯一入口"），但一直没有消费者 —— 这里把它接上，
        #   **不自己拼场景名**（规则只留一份真源）。
        # ★ 取空串/取不到 ⇒ **整段省略**（`describe()` 的契约），不注入
        #   "我在某个地方"这种废话。
        try:
            _scene = self.__dict__.get('_scene_state')
            _where = _scene.describe() if _scene is not None else ''
            if _where:
                if _where == '桌面':
                    parts.append("你在桌面上")
                else:
                    parts.append(f"你此刻在{_where}")
        except Exception as e:
            _log.debug("AI 上下文：场景分片获取失败（已忽略）: %s", e)
        # 被冷落多久：只有真的久（>30 分钟）才提 —— 每句都提就变成"每句都在撒娇"，
        # 那正是用户说的"不像 Ralsei"。两条互斥（elif），不会同时出现。
        try:
            _last = getattr(self, '_last_user_chat_ts', None)
            if _last:
                _idle = time.time() - _last
                if _idle > 1800:
                    parts.append("你有很久没跟对方说话了")
                elif _idle < 60:
                    parts.append("你刚跟对方说过话")
        except Exception as e:
            _log.debug("AI 上下文：冷落时长分片获取失败（已忽略）: %s", e)
        # 记忆：用户偏好（如果有），让 Ralsei 记住对方喜欢聊什么
        try:
            if getattr(self, 'memory_system', None) is not None:
                _name = self.memory_system.get_user_preference('user_name', '')
                if _name:
                    parts.append(f"对方的名字是{_name}")
                _prefs = self.memory_system.get_user_preferences_summary()
                _topics = [p[0] for p in _prefs[:2] if p[1] > 0.5]
                if _topics:
                    parts.append("记得你最近喜欢聊" + "、".join(_topics))
        except Exception as e:
            _log.debug("AI 上下文：记忆偏好分片获取失败（已忽略）: %s", e)
        if not parts:
            return ""
        # 尾部这句"用法约束"是必需的：状态是**给模型的背景**，不是话题。
        # 不写这句，模型会把它当清单念出来（"现在是深夜，你有点疲惫，你在走动……"），
        # 那就从"有状态的角色"退回成"会读报表的助手"。
        return "【此刻】" + "，".join(parts) + "。（这些是你现在的状态，可以自然地带一点出来，但别逐条念，也别硬把它转成话题。）"
    
    # ==================================================================
    # 第十八轮 · 对话 AI「人味」改造（诊断与证据见
    # Ralsei对话人味诊断与训练方案_2026-09-18.md，提交见同轮 commit）
    #
    # 一句话结论：人味不足的主因**不是模型不行**，而是提示词没接对 ——
    #   ① App 的 system 把模型里 2003 字的角色设定整体顶掉了（实测 1237 → 41 tokens）
    #   ② 旧 system 里把口头禅写成了示例，3B 直接当模板复读（4 题里 3 题复读同一句）
    #   ③ 【此刻】拼进用户消息，被模型当成"用户说的话"
    #   ④ num_ctx 只有 ~2048，人设+历史+记忆被静默截断
    # ==================================================================
    # ==================================================================
    # 第二十轮 · 关系演进（用户口径："关系是一步一步搭起来的，不是一开始就是朋友"）
    #
    # 要害只有一句：**关系不能写在 persona 里**。persona 每次读出来都一样，
    # 而关系必须随相处变化 —— 静态提示词写不出"从戒备到朋友"。
    # 所以信任度由 App 持有（modules/relationship.py），每轮按互动增减，
    # 每轮把它**当前档位**变成一句话挂进 system。
    #
    # 三条不能破的约束（都有回归锁）：
    #   ① **起始是戒备**（TRUST_INITIAL=0.12 → distrust 档），不是"我来陪你"；
    #   ② **信任度不可见**：数值绝不进提示词，只给"这个阶段是什么态度"的行为指令
    #      ＋ 一句显式禁令（否则 4B 一定会说"我现在信任你 60%"）；
    #   ③ **演进是离散四档**（害怕戒备 → 不愿多说 → 慢慢熟 → 朋友），顺序不许换。
    # ==================================================================
    RELATIONSHIP_FILE = 'relationship.json'

    #: ★★★ 第81轮（层4 存档）：NPC「生活档案」落盘文件（走 `data_store` 唯一存储入口，
    #:   与 `RELATIONSHIP_FILE` / `GHOST_FILE` 同规）。
    #:   装的东西 = 三份**此前只在内存**的状态：
    #:     · `npc_roam.RoamState` 的驻留覆盖表（"他此刻偏离了自己家"）；
    #:     · 每人的 `npc_intent.Plan`（今日意图 / 最近 12 条历史 / **昨晚睡哪**）。
    #:   ★★ 为什么必须有它：`choose_sleep_scene(last_sleep=...)` 的"连睡同一处 ×0.6
    #:      降权"在层4 之前**永远拿不到值**（`last_sleep` 恒 `None`）⇒ 降权形同虚设；
    #:      NPC 一重启就把"昨天睡在朋友家"忘干净。
    #:   ★ 真源文件名在 `npc_plan_store.FILENAME`（这里**不**复制一份，避免两处算）。
    #:     本常量只是给 host 侧一个"这套存档叫什么"的锚点（与 `GHOST_FILE` 同形），
    #:     `npc_plan_store.FILENAME` 与它**必须一致**（`check81` 会断言）。
    NPC_LIFE_FILE = 'npc_life.json'

    # 角色设定相对路径（相对 src/ 的上一级，即仓库内 ralsei_pet/assets/）
    PERSONA_REL_PATH = os.path.join('assets', 'ralsei_persona.md')

    # 兜底人设：persona 文件缺失/读失败时使用，保证对话链路不因人设丢失而失常
    # ⚠️ 这份兜底**必须和 assets/ralsei_persona.md 的关系口径保持一致**（在哪 / 平级 / 无使命），
    # 否则 persona 一旦读取失败，模型会立刻退回"主人/陪伴任务"那套旧叙事 ——
    # 而这条退化路径在正常运行时**看不见**（A 组锁测的是真源文件，不是这份字符串）。
    #
    # ★★ 第75轮同步：真源「我现在在哪」节已按用户裁定重写为
    #    「我住在黑暗世界，桌面是那扇窗」。兜底若还留着"你现在在这台电脑的桌面上"，
    #    就正好落在用户抱怨的那句「咱要不去城堡镇吧 → 不要放弃继续努力」的病根上
    #    （AI 不知道自己住在哪 ⇒ 把地名当抽象愿望）。**这份兜底也一起对齐。**
    # ⚠️ 注意：J1 判据（verify_persona_chat.py）钉的就是这份字符串，改的时候
    #    「不用叫他」/「仅此而已」/「平级」三个锚必须仍在，否则 J1 会连带报红。
    _PERSONA_FALLBACK = (
        "你是《Deltarune》中的 Ralsei：温柔、善良、害羞、体贴的和平主义者。"
        "你住在黑暗世界里（城堡、喷泉、那片没有星星的夜空），"
        "你现在待的地方是屏幕这一头的\"窗\"（对方的桌面）—— 你随时可以带他看看你那边。"
        # ★ 130：第115轮的口径（用户原话「他们知道他们是游戏，但并不对此感到悲观」）。
        #   这 3 行当时改在独立 worktree 里、从未合并回主工作区，`check115 B3/C2` 一直报红。
        #   兜底与真源必须同源：读不到 ralsei_persona.md 时不能"变成另一个人"。
        "你也知道自己是《Deltarune》里的一个角色、是被人写出来的 —— 这不让你难过，"
        "就当是出身，日子照样是真的过；被问到就平平淡淡认一句，认完顺着往下聊，"
        "别悲情，也别把话拐到\"设定\"\"程序\"\"模型\"上去。"
        "谁也没有非让你来不可的理由 —— 你就是来了，仅此而已。"
        "在屏幕另一头跟你说话的人是真实世界的人、不是 Kris，和你平级的，"
        "不用叫他\"主人\"，也不用替他操心什么；他有名字就叫名字，没名字就说\"你\"。"
        "\n\n【说话方式】一次只说 1~3 句，像真人在聊天框里随手打字，"
        "不要分点、不要小标题、不要总结；先接住你这句话里的情绪和具体那件事，"
        "再补一句自己的感受；不要每句都问“你还好吗”；不要说自己是在扮演 AI。"
    )

    def _build_persona_prompt(self) -> str:
        """读取角色设定**单一真源** assets/ralsei_persona.md（带缓存 + 兜底）。

        为什么由 App 读文件而不是让模型自带：实测 Ollama 会用请求里的 system
        整体替换 Modelfile 的 SYSTEM，所以写在模型里的设定在真实应用里不会生效。
        放在仓库文件里同时解决三件事：单一真源、可版本化、改人设不用重建模型。

        实现约定：本方法**只依赖类属性与局部量**（不读任何 `self.` 实例属性），
        以便在测试桩（SimpleNamespace + MethodType）上直接调用而不抛 AttributeError。
        """
        cache = getattr(self, '_persona_cache', None)
        if cache is not None:
            return cache
        rel = RalseiPet.PERSONA_REL_PATH
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', rel)
        text = ""
        try:
            with open(path, 'r', encoding='utf-8') as f:
                text = f.read().strip()
        except Exception as e:
            _log.warning(f"[人设] 读取 {rel} 失败，改用内置兜底: {e}")
        if not text:
            text = RalseiPet._PERSONA_FALLBACK
        self._persona_cache = text
        return text

    def _ai_chat_options(self) -> dict:
        """对话采样参数：读 config.json 的 api.options，缺省保持旧行为（0.7 / 256）。

        为什么 num_ctx / repeat_penalty **不在这里**：App 走 Ollama 的 OpenAI 兼容
        端点 /v1/chat/completions，实测该端点会**静默忽略**这两个参数 —— 无论放
        顶层还是塞进 options 都一样。所以只能写进 assets/ralsei_v4.modelfile 的
        PARAMETER（也只有那样才在换底座时不会被漏掉）。

        ⚠️ 第58轮更正：这里原先接着写"长提示词都恒定截断在 ~2050 tokens"，
        **对 Ollama 0.34.4 已经不成立**。同一段人设（3604 字）：兼容端点报
        `usage.prompt_tokens=2371`、原生端点报 `prompt_eval_count=2371`，
        **逐字相等、没有任何截断**；且兼容端点还会回
        `prompt_tokens_details.cached_tokens`（实测 2370）⇒ 说明
        num_ctx=8192 这条 PARAMETER 在兼容端点上**也生效了**。
        证据：code-quality-audit/第58轮-模型常驻与预热/_evidence/compat_truncation.json
        ⇒ 要判"到底喂进去多少 token"，直接读 `usage.prompt_tokens`，
        别再靠推断：把一个过期的数字当常量，会把"其实没被砍"误判成"反正会被砍"。
        """
        opts = {}
        try:
            cfg = getattr(self, 'api_config', None) or {}
            src = cfg.get('options') if isinstance(cfg, dict) else None
            if isinstance(src, dict):
                if 'temperature' in src:
                    opts['temperature'] = src['temperature']
                if 'max_tokens' in src:
                    opts['max_tokens'] = src['max_tokens']
        except Exception as e:  # 防御性：配置异常不能拖垮对话
            _log.debug("main 防御性异常（已忽略）: %s", e)
        opts.setdefault('temperature', 0.7)
        opts.setdefault('max_tokens', 256)
        return opts

    def _ai_stream_enabled(self) -> bool:
        """是否启用流式输出（S8）。读 config 的 `api.stream`，**缺省开启**。

        收益是"首字延迟"：实测同一句 ralsei:v2 回复，非流式要等整句生成完
        （热 0.9s / 冷 6.0s）才显示第一个字，流式 0.23s 就开始往外冒字。

        代价是**护栏只能等收完再判退**：流式期间已经把内容打到屏幕上了，
        万一判退（车轱辘话）就得把半句擦掉重来。判退本身罕见（端到端实测 9 次里 2 次），
        留这个开关是为了万一真机上观感不对，能一键退回旧行为（改 config 即可）。
        """
        try:
            cfg = getattr(self, 'api_config', None) or {}
            if isinstance(cfg, dict) and 'stream' in cfg:
                return bool(cfg.get('stream'))
        except Exception as e:  # 防御性：配置异常不能拖垮对话
            _log.debug("main 防御性异常（已忽略）: %s", e)
        return True

    # ---------------- 保温 / 预热（第58轮） ----------------
    def _sync_warm_keeper(self):
        """按配置启停保温看门狗（`api.keep_warm` / `api.keep_alive` / `api.keep_warm_poll`）。

        ★ 为什么必须"client 重建后立刻再调一次"：`self.api_client` 是**运行时快照**
          （见 api_client.py 文件头第 1 条注释）；配置一改就换了个新对象，
          旧看门狗还握着旧的 —— 又一处「函数写对了 ≠ 产品用上了」。
          所以 main.py 里 `create_client` 的**三个**调用点后面都跟了本方法。

        用**鸭子类型**而不是 isinstance：用户可以用 register_provider 注册自己的实现，
        只要实现了 loaded_models() / ensure_keep_alive() 这两个方法就自动获得保温能力
        （没实现就安静地不保温、绝不报错 —— 协议留白是 api_client 的既有约定）。
        """
        try:
            old = getattr(self, '_warm_keeper', None)
            if old is not None:
                old.stop()
            self._warm_keeper = None
            cfg = getattr(self, 'api_config', None)
            if not isinstance(cfg, dict) or not cfg.get('enabled'):
                return
            if not cfg.get('keep_warm', True):
                return
            ka = cfg.get('keep_alive', '')
            if ka is None or ka == 0 or (isinstance(ka, str) and not ka.strip()):
                return          # 留空/0 = 明确表示"不设"，回到 Ollama 默认 5 分钟
            cli = getattr(self, 'api_client', None)
            if cli is None or not hasattr(cli, 'loaded_models') \
                    or not hasattr(cli, 'ensure_keep_alive'):
                return
            self._warm_keeper = WarmKeeper(cli, keep_alive=ka,
                                           interval=cfg.get('keep_warm_poll', 30))
            self._warm_keeper.start()
            _log.info('保温看门狗已启动：keep_alive=%s（只在模型"新载入"时设一次）', ka)
        except Exception as e:   # 保温是优化，绝不能拖垮配置保存/启动
            _log.debug("main 防御性异常（已忽略）: %s", e)

    def _prewarm_ai_cache(self):
        """启动预热（`startup.prewarm`，默认 false）。

        口径与事件台词那条路径**完全一致**：都发 persona 全文 + 训练纠正尾块
        （`_with_ralsei_patch`，第137轮起两边同源；那块是常量、不随轮次变）
        （见 chat_with_ai 里 lean=True 的注释）—— 这样预热命中的前缀与真实对话
        是**同一段字节**，用户第一句话就直接吃缓存。

        实测代价（第58轮）：人设 2371 token 冷 prefill 55.8s（23.5 ms/token），
        热 0.149s（快 375 倍）。这个开关买的就是把"用户开口先等一分钟"
        换成"启动时后台付掉"。

        超时用 `startup.prewarm_timeout`（默认 180s）而**不是**对话的 timeout：
        冷 prefill 远超 30s，拿对话预算去发预热会被自己的客户端判成超时（假失败）
        —— 为此本轮顺便给 `chat()` 加了按请求超时（见 api_client.py）。
        """
        if getattr(self, '_prewarm_started', False):
            return
        self._prewarm_started = True
        try:
            if not bool(self.config_manager.get('startup.prewarm', False)):
                return
            cli = getattr(self, 'api_client', None)
            if cli is None or not getattr(cli, 'enabled', False):
                return
            timeout = float(self.config_manager.get(
                'startup.prewarm_timeout', 180) or 180)
        except Exception as e:   # 配置异常 ⇒ 静默不预热，绝不弹错
            _log.debug("main 防御性异常（已忽略）: %s", e)
            return

        def _worker():
            try:
                system = self._build_persona_prompt()
                # ★ 第137轮：**必须与对话链路同源** —— 否则预热喂进去的前缀
                #   比实际请求短 160 字，那 160 字每轮都要重新 prefill，预热白做一半。
                system = _with_ralsei_patch(system)
                opts = self._ai_chat_options()
                # 只发 persona（+常量纠正）、只要 1 个 token：目的是让 prefill 进缓存，不是要内容。
                t0 = time.time()
                cli.chat('嗯。', system_prompt=system,
                         temperature=opts.get('temperature', 0.7),
                         max_tokens=1, timeout=timeout)
                _log.info('启动预热已发出，用时 %.1fs（此后同一段 persona 前缀应命中缓存）',
                          time.time() - t0)
            except Exception as e:
                _log.info('启动预热失败（忽略，不影响使用）: %s', e)
            # ★ 第74轮（B8）：Ralsei 之后接着预热 NPC（**主角团 → 同场 → 其余**）。
            #   开关与范围各自独立：`startup.prewarm_npc` / `startup.prewarm_scope`。
            try:
                if bool(self.config_manager.get('startup.prewarm_npc', False)):
                    _scope = self.config_manager.get('startup.prewarm_scope', 'all') or 'all'
                    self._prewarm_npc_caches(cli, timeout, _scope)
            except Exception as e:
                _log.debug('NPC 预热异常（忽略）: %s', e)

        threading.Thread(target=_worker, name='AiPrewarm', daemon=True).start()

    # ---- ★ 第74轮（B8）：NPC 预热（主角团优先，尽量全）----
    def _prewarm_team_ids(self):
        """主角团 id。真源 = `_placement.json` 的 `groups[id=party].members`。

        ★ 不在这里另抄一份名单 —— 抄了就是**两个真相**（改一处漏一处）。
        取不到（数据缺/桩环境）⇒ 返回空表，预热退化成"同场优先"，不编造。
        """
        try:
            book = getattr(self, 'npc_placement', None)
            rig = book.rig('party') if book is not None else None
            members = [m for m in (getattr(rig, 'members', None) or ())
                       if isinstance(m, str) and m]
            if members:
                return members
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
        return []

    def _prewarm_should_yield(self):
        """预热要不要让路（= 用户此刻正在说话 / 等在回复 / 有事件台词在说）。

        ★ 判据只用**对话状态位**，**绝不**用 `_ai_delta_sink`：它收尾刻意不清空
          （见 `_on_api_delta` 的说明），拿它当门会**永久为真** —— 这正是 D22 钉的那类坑。
        """
        try:
            dui = getattr(self, 'dialogue_ui', None)
            if dui is not None:
                if getattr(dui, '_ai_inflight', False):
                    return True
                if getattr(dui, '_streaming', False):
                    return True
            if getattr(self, '_event_speaking', False):
                return True
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
        return False

    def _prewarm_npc_caches(self, cli, timeout, scope='all'):
        """★ 第74轮（B8）：一次一个 NPC 地预热（**串行 + 让路**），返回预热成功数。

        为什么"一次一个"而不是并发：Ollama 纯 CPU + `NUM_PARALLEL=1` ⇒ 并发只是
        **排队**（第57轮实测 `wall ≈ Σ(prefill+decode)`）；而且并发会让"让路"彻底失效 ——
        一次只发一个，用户开口时最多多付**当前这一个**的 prefill。

        ★ 如实标注物理上限：已经发出去的那个 HTTP 请求**无法中止**（`cli.chat` 是阻塞的）
          ⇒ "让路"的粒度 = 单个 NPC，而不是"立刻停"。这不是没做，是做不到。
        """
        try:
            ids = [n for n in (self.npc_personas or {}) if self.npc_persona_of(n)]
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
            return 0
        try:
            here = self._npc_life_ids()
        except Exception:
            here = []
        if scope == 'same_scene':
            _here = set(here)
            ids = [n for n in ids if n in _here]
        order = prewarm_order(ids, team=self._prewarm_team_ids(), here=here)
        if not order:
            _log.info('NPC 预热：没有可预热的对象（人设/场景为空）')
            return 0
        try:
            opts = self._ai_chat_options()
        except Exception:
            opts = {}
        t0 = time.time()
        done = skipped = 0
        for nid in order:
            if self._prewarm_should_yield():
                _log.info('NPC 预热让路：你开始说话了，剩余 %d 个不再预热',
                          len(order) - done - skipped)
                break
            try:
                system = self.npc_system_prompt(nid)
            except Exception as e:
                _log.debug('NPC %s 预热取 prompt 失败（跳过）: %s', nid, e)
                skipped += 1
                continue
            if not system:
                skipped += 1          # 没装人设 ⇒ 不预热（不许借别人的设定开口）
                continue
            try:
                # 与真实对话是**同一段 system**（`npc_system_prompt` 是唯一出口）⇒
                # 预热命中的前缀就是用户开口时要用的那一段。只要 1 个 token：目的是 prefill。
                cli.chat('嗯。', system_prompt=system,
                         temperature=opts.get('temperature', 0.7),
                         max_tokens=1, timeout=timeout)
                done += 1
            except Exception as e:
                _log.info('NPC %s 预热失败（忽略，不影响使用）: %s', nid, e)
        _log.info('NPC 预热结束：%d/%d 个（跳过无设定 %d），用时 %.1fs',
                  done, len(order), skipped, time.time() - t0)
        return done

    # 模型输出里出现这些"对话标记"，说明它在自问自答续写，从这里截断
    _AI_ROLE_MARKER = None      # 惰性编译（见 _role_marker_re）
    _MD_STRIP_RE = None         # 惰性编译（markdown 标记，见 _md_strip_re）
    # 单条回复硬上限（超长必是跑飞）。
    #
    # ⚠️ 第二十二轮**改数**：原值 150 **低于模型的实际输出长度** —— 它是 3B 时代
    # 定下的（那时 `num_predict` 更小），换成 4B（`PARAMETER num_predict 256`）之后
    # 没跟着改。后果不是"截断太严"，而是**这道闸根本没在管对话**：
    # 实测"问设定"的回复 214 / 129 字，两条都 > 150 → 都被从"最近的句末标点"截到
    # ~150 字，用户看到的是**被砍掉尾巴**的回答（他要的是"短一点"，不是"砍一半"）。
    # 真正跑飞的量级（自问自答续写、车轱辘话复读）在 300~256 token 上限附近，不是 214。
    #
    # 新值 220 的来源是**实测可算**的，不是拍的：Modelfile `num_predict=256`（token），
    # 用 Ollama 自己的 `prompt_eval_count` 实测中文换算率 **1 token ≈ 1.36 个中文字**
    #   （三种体裁各一条：口语闲聊 1.367 / 设定复述 1.348 / 追忆往事 1.360，
    #    取证 `code-quality-audit/人味改造-2026-09-18/_evidence/token_ratio_2026-09-20.txt`，
    #    复算脚本同目录 `measure_token_ratio.py`），于是
    #   256 token × 1.36 ≈ 348 字 = 模型**物理上**能吐出的上限；
    # 取 220 ≈ 这个上限的 63%，落在设计带 50%~75% 内 ——
    # 保得住"正常的 3~4 句"，同时砍掉真正的跑飞（实测跑飞样本 1200 字）。
    # 实测收益（同两份探针的"闸前长度"重放）：
    #   旧 150 → 会截断 10/12 条；新 220 → 只截断 4/12 条
    #   = 6 条回答不再被白白砍掉尾巴。
    # 若将来再换底座/调 num_predict，**必须重跑 measure_token_ratio.py 复核这个数**
    # （判据见 verify_persona_chat 的 M2：阈值须落在物理上限的 50%~75%）。
    AI_REPLY_MAX_CHARS = 220

    #: ★★ 128 续：「句首结巴」的**节流闸**（用户口径「不能为 0%」）。
    #:   含义 = 距上次放行已经过了多少条回复。主程序在每条回复的收尾护栏里结算：
    #:     · 本条被放行、且真留下了一条带停顿的卡壳 → 归零（额度用掉）
    #:     · 其余一切情况（被拦下 / 压根没结巴 / 只有 `哦，` 这类应答词） → +1
    #:   ★ 为什么"没结巴"也要 +1：额度按**条**回补才是 1/50 = 2%；
    #:     若只在"有结巴"时才 +1，回补周期会变成 1/(50×6) ≈ 0.3%
    #:     （本轮实测踩到过，见 audit 第 128 轮 report §10.3）。
    #:   ★ 为什么应答词不消耗：它不算结巴（`head_hesitation_pause_hit` 判带停顿），
    #:     若让它吃掉额度，真正该放行的那一声会永远轮不到（模拟 0/100）。
    #:   放行条件 = `>= HES_ALLOW_GAP`，即**最多每 50 条放行 1 条 ≈ 2%**。
    #:   ★ 初始值直接给足额度：用户是"补一句不能为 0%"，第一条就该能听见，
    #:     不该让他先安静 50 条才见到那一声。
    _hes_gap = 50
    #: 放行间隔（条）。50 ⇔ 2%，正是用户给的"100 句里 2 句"。
    HES_ALLOW_GAP = 50

    #: ★★ 129：车轱辘话"相似度"那条判据的**最小长度门槛**（归一化后的字数）。
    #:   为什么要有它：8~10 字的短句只要换一个词，difflib ratio 就 ≥ 0.82 ——
    #:   「我想和你一起走」vs「我想和你一起看」= **0.857**、「你笑起来真好看」vs
    #:   「你看起来真好看」= 0.857。而这类短句正是 Ralsei 最常见的台词，
    #:   判成复读 ⇒ 整句作废 ⇒ 白重采样（用户体感是"卡顿"或"回落到罐头"）。
    #:   第129轮实测：12 对"语义不同、字面相近"的短句里，旧判据**误伤 8 对**。
    #:   改成"12 字以下只认**去标点后逐字相同**"后，误伤 0/12，而"长句改两三字"
    #:   仍 6/6 全拦（那批 ratio 0.84~0.98、最长公共块 9~24 字）。
    #:   12 这个数和"最长公共块 ≥ 12"共用同一个数 —— 理由同一个：12 字以下
    #:   中文短句的字面重合度不足以证明"在重复自己"。
    REPEAT_MIN_CHARS = 12

    @classmethod
    def _md_strip_re(cls):
        """markdown 强调/列表标记的正则（**流式显示与收尾护栏共用同一份定义**）。

        为什么必须共用：流式期间屏幕上显示的是"按这条规则清洗过的前缀"，
        收尾时 `_clean_ai_reply` 还要再清洗一次定论。两处若各写一份、规则漂移，
        就会出现"字已经打出去了，最后又被改掉"的抖动。
        """
        if cls._MD_STRIP_RE is None:
            import re
            # 数字列表要求"点号后必须跟空白"，否则会把「1.5 倍」这类误伤成「5 倍」
            cls._MD_STRIP_RE = re.compile(
                r'\*{1,3}|`{1,3}|^[#>\-]\s*|^\d+[.、]\s+', re.M)
        return cls._MD_STRIP_RE

    @classmethod
    def _role_marker_re(cls):
        """自问自答续写标记（「你：」「Assistant:」…）的正则。

        注意 `主人` 仍留在候选里：它**不是**为了让模型自称主人，而是因为
        旧人设/旧记忆里可能残留这个词，模型续写时仍可能吐出「主人：」这种
        角色标记 —— 截断闸必须认得它，否则会漏掉一整条自问自答。
        （人设已改为平级口径，见 assets/ralsei_persona.md「我现在在哪」。）
        """
        if cls._AI_ROLE_MARKER is None:
            import re
            cls._AI_ROLE_MARKER = re.compile(
                r"(?:^|[\n\r])\s*(?:主人|对方|用户|你|Ralsei|ralsei|Assistant|User|Human)"
                r"\s*[：:]")
        return cls._AI_ROLE_MARKER

    @staticmethod
    def _sanitize_partial_reply(text) -> str:
        """流式显示用的**前缀安全**清洗：剥 markdown 标记 + 截断自问自答续写。

        「前缀安全」是这里的硬约束：对**已经收到的前半段**做清洗得到的文本，
        必须永远是"对完整文本做同样清洗"的**前缀**。否则流式过程中会出现
        "字已经冒出屏幕、后来又缩回去"的抖动。

        所以这里**故意不做**两件事（它们都必须先看到完整文本）：
          - 车轱辘话判退：要和 recent 比对，且判退后得把已显示内容整段擦掉重来
          - 超长截断：截断点取决于全文长度
        这两件留在收尾的 `_clean_ai_reply` 里做一次定论。
        分工就是：**流式负责"看着像人话"，护栏负责"最终算数"。**

        为什么写成 staticmethod 且用 `RalseiPet.` 取规则，而不是 `cls.`：
        与 `_clean_ai_reply` 保持一致，并且这段逻辑要能在测试桩上独立跑
        （项目教训：护栏方法**不依赖任何 `self.`/实例属性**，否则桩上
        取不到属性 → 宽 except 吞掉 → 表现为"流式屏幕上是未清洗的原文"）。

        两个已知的**非单调**边界情况（都靠调用方"不是前缀就整段替换"兜底，
        且都只在回复开头一两个字符的窗口内可见，最终态一定正确）：
          1) 行首数字列表标记：收到 `1` 时代码看不出它是列表标记（还没等到点号后的
             空白），已经显示出去了；等 `1. ` 到齐才被剥掉。
          2) 角色标记跨分片：`主人` 先到、`：` 后到，前半段已经显示出去。

        **第三个非单调情况是有意留在收尾层的**（2026-09-19 加）：句中「（括号动作）」
        的删除（见 `_clean_ai_reply` 的 0b）**故意不在这里做** —— 删掉句中一段文本
        天然不前缀安全（`（轻轻敲` 已显示、`)` 到齐后那一段才消失），
        而且这里若按"删除未闭合括号之后的内容"来保前缀安全，会误伤
        Ralsei 用括号讲心里话的正常写法（原作 26/853 条以括号开头）。
        代价：极少数（探针实测 1/34）回复的括号动作会在**收尾那一刻**被摘掉，
        屏幕上表现为那一段闪一下；收益是正式台词里不再出现舞台指示。
        若将来这条闪现被用户点名，再把它提升到本函数里做（届时需要改 C10 的边界清单）。
        """
        if not isinstance(text, str):
            return ""
        try:
            t = RalseiPet._md_strip_re().sub('', text).strip()
            # 去掉模型爱加的包裹引号/书名号（与 _clean_ai_reply 保持同步）
            t = t.strip('"\'“”「」『』《》').strip()
            # 句首迟疑起头（第128轮）：与 `_clean_ai_reply` 的 0d **同一个函数**。
            # ★ 前缀安全吗？安全 —— 它只按"开头那几个字"决定削不削，与后文无关，
            #   所以任何前缀削完都是完整文本削完后的前缀（不会出现缩字）。
            t = strip_head_hesitation(t)
            m = RalseiPet._role_marker_re().search(t)
            if m:
                t = t[:m.start()].strip()
            return t
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
            return text

    # 护栏判退后重采样时追加的系统提示（只在重试那一次出现，不污染常规对话）
    _RETRY_NUDGE = (
        "【这一次请特别注意】你刚才想说的那句话，和你记忆里的老句子几乎一模一样。"
        "主人已经听过了，再说一遍就没意思了。请**换一个说法**，"
        "用你自己的话重新回应主人刚刚说的那件事，不要沿用你想到的第一句。"
    )

    def _clean_ai_reply(self, reply, recent=None, speaker=None):
        """模型输出护栏（对话与自主开口共用）。返回清洗后的文本，或 None。

        小模型的几种已知失态靠提示词治不干净，必须在这里拦（顺序即优先级，别随便调）：
         0a) **句中括号动作旁白**（2026-09-19 加）：会吐「（轻轻敲了下键盘）」这类
             舞台指示 → **只删那一段**（判据与取舍见 `strip_action_parentheticals`）；
             删干净则判无效。规则只命中"括号内以动作/发声动词开头"的那一类。
             ⚠️ 这一步**必须排在 0b 之前**（星号版的星号会被 0b 吃掉，见下方实参处注释）。
         0b) **markdown / 格式残留**：实测会输出 `**加粗**`、`- 列表` 等 —— 对话框是
             逐字打字机渲染，这些标记会原样显示出来，必须先剥掉
         0c) **设定里明令不说的两类话**（2026-09-19 加，补上 §4.2 这个产品缺口）：
             出戏（"作为AI"/"我的设定"/"我只是个程序"）＋ 客服腔与空话安慰
             （"有什么可以帮你的吗"/"我理解你的感受"/"我相信你"/"首先…其次…"）
             → 判无效。判据与事件链路的 `_OOC_PATTERNS` / `_BANNED_PATTERNS`
             **共用同一份**，不另立一套。放在 0b 之后：先剥干净格式再匹配，免得
             `**有什么可以帮你的吗**` 这种漏网。
         0d) **句首迟疑起头**（2026-10-31 第128轮加）：`嗯……` / `诶？` / `哦...`
             → 削掉那一段（判据与实测量纲见 `strip_head_hesitation`）。
             实测依据：用户 vault 真实档位（distrust）下真机 50 条，
             **52% 的回复开口先垫一个迟疑词**，而"重复字"型结巴是 0 条 ——
             用户说的"结巴"就是这口气。削成空串 → 与其它判退走同一条重采样路径。
          1) **自问自答续写**：回复里冒出「主人：」「你：」「Assistant:」等对话标记
             → 截断到标记之前（实测 temperature 0.9 时 4 题里 2 题这么跑飞）
          2) **车轱辘话**：与**自己最近说过的某句**高度重合 → 判无效返回 None，
             交给调用方换说法重采样（判据与取舍见 `_is_repeat_of_recent`）
          3) **超长跑飞**：超过 max_chars → 从最近的句末标点处截断
             （max_chars 来自**角色卡**的 `length_policy.max_chars`，经
             `npc_persona.reply_length_limits()` 只许收紧 `AI_REPLY_MAX_CHARS`；
             卡缺失才回落 220。句数那一半**不执行**，理由写在那里）

        参数 `recent` = Ralsei 最近说过的回复文本（列表）；不传则**跳过第 2 步**
        （0a/0b/0c/1/3 都与 recent 无关）。
        参数 `speaker` = 这次是谁在说话（NPC id；`None` = 主宠 Ralsei），
        只用来决定第 3 步取哪张卡的 `length_policy`。

        实现约定：`_is_repeat_of_recent` 用 getattr 取、缺失即跳过该步，
        使本方法在测试桩上也能独立工作（桩只需绑本方法即可）。
        """
        try:
            import re
            if reply is None:
                return None
            if not isinstance(reply, str):
                reply = str(reply)
            t = reply.strip()
            if not t:
                return None
            # 0a) **先**删句中夹带的「括号动作旁白」（2026-09-19 加）
            #     ⚠️ 顺序是硬约束：**必须在剥 markdown 之前**。星号版的旁白
            #     （实测真出现过 `*轻轻敲了敲键盘*`）若先过 `_md_strip_re`，
            #     那对星号会被吃掉，只剩 `轻轻敲了敲键盘` 这段**裸旁白** ——
            #     既认不出是动作旁白，又更像一句真台词，比不处理更糟。
            #     为什么删而不整句作废：动作旁白通常只是句子的装饰
            #     （「（小声）其实我很害怕。」），整句作废要重采样、白等一两秒还未必更好。
            #     为什么不一刀切禁括号：Ralsei 原作里括号是他的正常表达手段
            #     （853 条里 35 条含括号、26 条以括号开头），见
            #     `code-quality-audit/人味改造-2026-09-18/_evidence/paren_usage_2026-09-19.txt`
            #     与命中/误伤量化 `_evidence/paren_gate_2026-09-19.txt`。
            #     删干净（整句只有一个括号动作）→ 判无效，与其它判退走同一条重采样路径。
            #
            # ★★★ 第190轮：删掉的那一段**不扔** —— 用 `sink` 收集起来驱动表情。
            #   用户口径：「括号里的内容也就是表情和动作，用人物动画和表情头像表示」
            #   以及「难匹配也得匹配，后期微调就好」⇒ `acts_to_emotion` 永远有返回值
            #   （兜底 neutral），不存在"这一句没表情"的情况。
            #   ★ 存到 `_pending_face_emotion` 由显示层 `pop_pending_face_emotion()`
            #     取走（取出即清）—— 一句一个表情，不会串到下一句。
            #   ★★ 第190轮续（用户：`括号里的东西有些没有表情的那就用旁白`）：
            #     **原始片段也要留一份** —— 显示层要逐条判断"这条能不能换出表情，
            #     换不出就交给旁白说出来"，光有标量情绪键做不到这件事。
            _paren_acts = []
            # ★★ 第190轮续二：内在活动走**另一个通道**（`pause_sink`）。
            #   它既不换表情、也不说成旁白，只让显示层"留时间"。
            _inner_acts = []
            t = strip_action_parentheticals(t, sink=_paren_acts,
                                            pause_sink=_inner_acts)
            self._pending_inner_acts = list(_inner_acts)
            if _paren_acts:
                self._pending_face_emotion = acts_to_emotion(_paren_acts)
                self._pending_paren_acts = list(_paren_acts)
            else:
                # ★ 显式清空：上一句若有括号而这一句没有，不清就会**串到下一句**
                #   （沉默的那一句忽然冒出一条上一句的旁白）。
                self._pending_paren_acts = []
            if not t:
                return None
            # 0b) 剥掉 markdown 强调/列表标记（对话框不做 markdown 渲染）
            #    规则与流式显示**共用同一份定义**（见 _md_strip_re / _sanitize_partial_reply）
            t = RalseiPet._md_strip_re().sub('', t).strip()
            # 去掉模型爱加的包裹引号/书名号
            t = t.strip('"\'“”「」『』《》').strip()
            if not t:
                return None
            # 只有标点、没有任何实义字符（如单回一个「。」）→ 视为无效
            if not re.search(r'[0-9A-Za-z\u4e00-\u9fff]', t):
                return None
            # 0d) **句首迟疑起头**（第128轮）：`嗯……` / `诶？` / `哦...` → 削掉
            #     ⚠️ 位置在 0c 之前：这一簇只是"清嗓子"，先削掉再判出戏/客服腔，
            #        免得「嗯……作为AI」这种因为前缀挡住正则而漏网（正则都是 ^ 起锚）。
            #     ★ 与 `_sanitize_partial_reply` **共用同一个函数**：流式期间屏幕上
            #       不会先把「嗯……」打出来、收尾再擦掉（前缀安全见该函数注释）。
            _before_head = t
            # ★★ 128 续：先记下"这一声到底出没出现"（与 strip 用**同一个正则**），
            #   再走 strip —— 放行与否由本回合的节流闸决定（见 `set_head_hesitation_allowance`）。
            #   ★ 额度只被**带停顿的卡壳**消耗：「哦，走得挺多的呢！」那种应答不算结巴，
            #     否则它会把额度白吃掉，真正该放行的那一声永远轮不到（本轮实测踩到）。
            _hes_hit = head_hesitation_hit(t)
            _hes_pause = head_hesitation_pause_hit(t)
            t = strip_head_hesitation(t)
            # ★ 削完可能只剩标点（`诶？？` → `？`）⇒ 必须**重跑一次**实义字符闸，
            #   否则一个孤零零的问号会被当成台词显示出来（第128轮踩到）。
            if not t or not re.search(r'[0-9A-Za-z\u4e00-\u9fff]', t):
                # 整条只有口气（单回一个「嗯」）→ 判无效，走既有的换说法重采样
                # （放行时也一样：一个「嗯」没有信息量，用户不会把它当人味）
                return None
            if t != _before_head:
                _log.debug("[本地AI] 削掉句首迟疑起头：%r → %r", _before_head[:8], t[:8])
            # ★★ 128 续：结算节流闸 —— **每条回复**都 +1（回补按"条"算，才是 1/50 = 2%）；
            #   放行并真留下一条**带停顿的卡壳** ⇒ 归零（额度用掉）。
            #   ★ 只有 `_hes_pause` 才算卡壳：`哦，走得挺多的呢！` 那种应答不算结巴，
            #     不该消耗额度，否则它会把下一次机会挤掉（本轮实测踩到：额度按"结巴次数"
            #     回补时会变成 1/300，可见率掉到 0.3%）。
            #   ★ 重采样会再走一次这里，可能多记一条 —— 方向是**更少**结巴，安全。
            if _hes_pause and t == _before_head:
                self._hes_gap = 0
                _log.debug("[本地AI] 放行句首迟疑（人味额度）：%r", t[:10])
            else:
                self._hes_gap = getattr(self, '_hes_gap', 0) + 1
                if _hes_hit and not _hes_pause:
                    # 应答词起头（`哦，走得挺多的呢！`）：不算结巴，削掉也不伤语气
                    _log.debug("[本地AI] 句首应答词（不算结巴，不占额度）：%r", t[:10])
            # 0c) 设定里明令不说的两类话（2026-09-19 补：与事件链路**共用同一份判据**）
            #     ① 出戏："作为AI"/"我的设定"/"我只是个程序"/“提示词” 这类自我指涉；
            #     ② 客服腔与空话安慰："有什么可以帮你的吗"/"我理解你的感受"/"我相信你"/
            #        "首先…其次…总结一下" 这类助手式组织语言。
            #     persona 第 57~63 行白纸黑字写着这些不说，但**提示词不是保证** ——
            #     3B 时代实测连着回「早安，有什么我可以帮忙的吗？」（见
            #     `_evidence/probe_vividness.txt`）。所以代码里兜一道，与 event_speech
            #     的 `_OOC_PATTERNS` / `_BANNED_PATTERNS` 同源，避免两处判据漂移。
            #     命中 → 判无效；由调用方走既有的"换一个说法重采样"路径（不是直接沉默）。
            #   ★ 第132轮补第三道：**元话语泄漏**（念规则/引用模板/括注自评）。
            #     证据：第131轮真机 42 条里 3 条这么干，且**全在缺身份抓手的那一臂**——
            #     「你说的是坏消息的时候我不该用亮起来的开头，先就着那件具体的事问一句」。
            #     ⚠️ 别用"与 system 的字面重合度"判：本轮实测，重合度最高的两条
            #     反而是**正常好答案**（人设本来就在讲城堡/喷泉/角色）。
            #     详见 `event_speech.looks_like_meta_leak` 的注释与
            #     `第132轮/_evidence/leak_scan_132.json`。
            if looks_out_of_character(t) or looks_like_assistant_speak(t) \
                    or looks_like_meta_leak(t):
                return None
            # 1) 自问自答续写 → 截到标记之前
            m = RalseiPet._role_marker_re().search(t)
            if m:
                # 标记出现在行首（m.start()==0）说明整条都是续写，截完为空 → 判无效
                t = t[:m.start()].strip()
            if not t:
                return None
            # 2) 车轱辘话：和自己最近说过的某句高度重合 → 判无效（调用方会重采样）
            _rec = getattr(self, '_is_repeat_of_recent', None)
            if callable(_rec) and _rec(t, recent):
                _log.debug("[本地AI] 回复与近期台词高度重合，判为重播，丢弃")
                return None
            # 3) 超长 → 从最近的句末标点截断
            #    ★★ 第140轮：阈值不再写死，改由**角色卡**决定 ——
            #      `npc_persona.reply_length_limits()` 读 `cards/<id>.json` 的
            #      `length_policy.max_chars`（目前 77 张卡都是 200），且只许**收紧**
            #      这里的 `AI_REPLY_MAX_CHARS`。改造前这一步硬写 220，
            #      与卡片里的 200 并存 ⇒ 卡片从来没生效过（96 张卡写了个寂寞）。
            #    ★ 走**模块级**函数而不是 `self.xxx()`：回归桩只绑本方法，
            #      挂在 self 上的新函数在桩上会 AttributeError，被下面的 except
            #      静默吞掉 ⇒ 整条护栏返回原文不洗（第140轮第一版实测，13 条判据一起红）。
            max_chars, _max_sent = npc_persona_mod.reply_length_limits(
                speaker or 'ralsei',
                getattr(self, 'AI_REPLY_MAX_CHARS', None) or RalseiPet.AI_REPLY_MAX_CHARS)
            if len(t) > max_chars:
                # ★★★ 第143轮：切点集补 ASCII `.`（原来只有中文标点 + `\n`）。
                #   病根（实测）：英文 NPC 的回复收句用 `.`，而这里不认它 ⇒
                #   `t.rfind('.')` 不存在那条路径 ⇒ `cut` 一直 −1 ⇒ 走 `t[:max_chars]`
                #   **硬截**，切在半个单词上（`…'tty fragile in'` / `'see beyond the'`）。
                #   语料实测（`第143轮/_evidence/lead143c.json`，77 人 / 5592 条）：
                #     · 超 `max_chars` 的 336 条 = 中文 170 / 英文 166
                #     · **中文 0 条硬截**（中文总有 `。`/`！`/`？`/换行可切）
                #     · **英文 61 条硬截 = 36.7%**，且 61 条的尾字符**没有一条**是句末标点
                #   四变体对照（同一批 336 条，`measure143b.py`）：
                #     切点集              硬截(中/英)   说明
                #     `。！？!?\n`（原）    0 / 61       —— 缺陷现状
                #     + `…`                0 / 59       —— **只解 2 条**，见下面为什么不加
                #     + `.`                0 / 2        —— ★ 采用
                #     + `…` + `.`          0 / 1        —— 多解 1 条，不值
                #   ⚠️ **为什么不同时补 `…`（明明事件链的 `_SENTENCE_ENDS` 里有它）**：
                #     ① 收益极小：只把 61 条硬截变 59 条；
                #     ② 有代价：`…` 在这里会**抢走** 8 条本该切在 `。` 上、5 条本该切在
                #        换行上的切点（切得更晚 ≠ 更完整 —— 第141轮实测 `…` 在语料里
                #        **97.4% 是当逗号用的**，切在它后面就是切在半句话上）；
                #     ③ 两条链的约束本来就不同：事件链上限 24 / 自主开口 40 字，
                #        切点本来就稀缺，第136轮实测 `…` 在那里**修掉过一条真吊尾巴**；
                #        对话链上限 200 字，句号供给充足 ⇒ 宁可切早、也要切在句号上。
                #     ⇒ 这是**刻意的分叉**，不是漏改。改动前 `check143 C2` 会钉住两边。
                cut = -1
                _dot = t.rfind('.', 0, max_chars)
                # 小数点守卫：`3.14` 的 `.` 后面跟数字 ⇒ 不是句末，往回再找一个
                # （上界统计：336 条里切在 `.` 上的 114 条，**疑似小数/缩写点 0 条**；
                #   这条守卫是为了"语料里没出现 ≠ 不会出现"，成本只有一次 rfind）
                while _dot > 0 and _dot + 1 < len(t) and t[_dot + 1].isdigit():
                    _dot = t.rfind('.', 0, _dot)
                if _dot > cut:
                    cut = _dot
                for sep in ('。', '！', '？', '!', '?', '\n'):
                    i = t.rfind(sep, 0, max_chars)
                    if i > cut:
                        cut = i
                t = (t[:cut + 1] if cut > 0 else t[:max_chars]).strip()
            return t or None
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
            return reply if isinstance(reply, str) and reply.strip() else None

    def _is_repeat_of_recent(self, text: str, recent=None) -> bool:
        """这条回复是不是**自己刚说过的话**的翻版（车轱辘话检测）。

        比对集合只有 `recent`（Ralsei 最近几轮说过的回复）。

        为什么**不把 persona 示范句放进比对集合**（这是本轮实测推翻了的设计）：
        3B 对「我好喜欢你呀」这类高频问题会**稳定地**吐出示范句，如果示范句一律判退，
        真机上就是"判退 → 重采样 → 还是照抄 → 交回 None → 观众看到的是内置规则台词"，
        比照抄本身更出戏。而示范句本身是句好台词，**第一次说出来完全没问题**；
        真正让人觉得"没活人味"的是**同一句反复出现**——这正是 recent 能覆盖的：
        第二次再想抄，它就落在 recent 里了，于是被拦下重采样。

        判据（129 修订，三条互补；顺序即优先级）：
          ⓪ 归一化后**逐字相同** —— 抓"整句原样再说一遍"（含只差标点）。
             零误伤，所以**短句也认**（下限 2 字）：连说两次「我在呢」确实是复读。
          1) 整体相似度 difflib ≥ 0.82（且长度差 ≤ 6）—— 抓"只改两三个字"的整句复用；
             ★ **只在 ≥ REPEAT_MIN_CHARS 字的句子上生效**。理由见该常量的注释：
               8~10 字的短句换个词 ratio 就 0.857，会把正常台词判成复读（实测误伤 8/12）。
          2) 最长公共匹配块 ≥ 12 字 —— 抓"整体相似度不到 0.82，但有一大段原样搬来"
             （实测 3B 会：开头换两个字、后半段照抄，整体 ratio 只有 0.74）。
        模糊判据（1/2）要求双方 ≥ 6 字：再短就没有分辨力（「我在呢」vs「我不在」也像）。
        归一化先去掉标点/空白，避免仅因标点差异漏判。

        ★ 129 之前只有 1) 2) 两条、没有长度门槛，也没有 ⓪；而且入口的 `len(t) < 6`
          会把 ⓪ 整个挡掉（这是 A5/A6 两条判据抓出来的）。
        """
        try:
            import re
            import difflib

            def _norm(s):
                return re.sub(r'[\s，。！？!?、~…—\-（）()「」“”"\'’*`]', '', str(s))

            t = _norm(text)
            # ★ 129：下限从 6 降到 2 —— 但**只有"逐字复用"这条吃这个下限**。
            #   为什么：旧代码 `len(t) < 6 → return False` 会把 ⓪ 这条整个挡在门外
            #   （「我在呢」3 字，连说两遍确实是复读，却永远判不出来）。
            #   模糊判据（相似度/公共块）仍要求 ≥ 6 字，理由见下面。
            if len(t) < 2 or not recent:
                return False
            # ★ 129：短句只认"逐字相同"，不认相似度（见 REPEAT_MIN_CHARS 的注释）。
            #   取 `type(self)` 而不是 `RalseiPet`：本方法在测试桩/抽出的副本上也要能跑
            #   （`getattr` 缺省即用 12，不会因为拿不到类而静默失效）。
            min_len = getattr(type(self), 'REPEAT_MIN_CHARS', 12)
            for sample in recent:
                s = _norm(sample)
                if not s:
                    continue
                # ⓪ 逐字复用（含只差标点）—— 零误伤，所以 2 字的短句也认
                if t == s:
                    return True
                # 模糊判据对 6 字以下的句子没有分辨力（「我在呢」vs「我不在」ratio 也高），
                # 所以从这里往下都要求"像样长度"
                if len(t) < 6 or len(s) < 6:
                    continue
                sm = difflib.SequenceMatcher(None, t, s)
                # 1) 整句改写：只在够长的句子上用相似度
                if min(len(t), len(s)) >= min_len and abs(len(s) - len(t)) <= 6 \
                        and sm.ratio() >= 0.82:
                    return True
                # 2) 大段原样搬运（与长度无关：12 字公共块在短句上几乎不可能出现）
                biggest = max(
                    (b.size for b in sm.get_matching_blocks()),
                    default=0)
                if biggest >= 12:
                    return True
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
        return False

    def pop_pending_face_emotion(self):
        """取走「这一句该配哪个表情」（**取出即清**）。没有就返回 None。

        ★★★ 第190轮：`_clean_ai_reply` 的 0a 步删括号时，把删掉的内容经
        `strip_action_parentheticals(sink=...)` + `acts_to_emotion()` 变成情绪键，
        暂存在 `_pending_face_emotion`。显示层（`dialogue_ui.show_dialogue`）来取。

        ★ 必须**取出即清**：不清的话，上一句的「（笑）」会一直挂着，
          下一句明明没括号也照样笑 —— 用户会立刻看出不对。
        ★ 返回 `None` 与返回 `'neutral'` **语义不同**：
          · `None`      = 这句压根没有括号 ⇒ 交给 `emotion_system` 按当前心情决定
          · `'neutral'` = 有括号但没匹配到具体情绪 ⇒ 就用正常脸
        """
        v = getattr(self, '_pending_face_emotion', None)
        self._pending_face_emotion = None
        # ★★ 第190轮续：两个出口共用**同一份状态**，取走任一个都要把另一个也清掉，
        #   否则"先取了情绪、片段还挂着"⇒ 下一句凭空多出一条上一句的旁白。
        self._pending_paren_acts = []
        # ★ 第243轮（全量审查 · 中）：内在活动（`_pending_inner_acts`）也归这一句 ——
        #   显示层取走这一句的括号料时一并消费掉，否则残留到下一句：
        #   之后任何 `_event_say` 罐头/instant 台词都会先停 420~900ms + 播 look_up。
        self._pending_inner_acts = []
        return v

    def pop_pending_paren_acts(self):
        """取走「这一句被删掉的括号**原始片段**」（**取出即清**）。没有就返回 `[]`。

        ★★★ 第190轮续（用户：`括号里的东西有些没有表情的那就用旁白，
          到时候就单独把那些括号交给旁白说就好`）：
          显示层要**逐条**判断"这条能不能换出表情、换不出就说成旁白"，
          所以不能只给一个标量情绪键，必须给原文。
        ★ 与 `pop_pending_face_emotion` 共用状态：取任一个都会把两边一起清掉。
        """
        v = getattr(self, '_pending_paren_acts', None)
        self._pending_paren_acts = []
        self._pending_face_emotion = None
        # ★ 第243轮：内在活动同属这一句，一并消费（见 pop_pending_face_emotion 注释）。
        self._pending_inner_acts = []
        return list(v or [])

    def peek_pending_paren_acts(self):
        """**只看不取**：这一句有没有括号片段。

        ★ `dialogue_ui.show_dialogue` 用它决定"要不要退回按当前心情取表情"，
          而真正的**取用**发生在 `add_dialogue` 里（那里才做表情/旁白分流）。
          给它一个会清状态的接口，等于让它在 add_dialogue 之前把料吃掉。
        """
        try:
            return list(getattr(self, '_pending_paren_acts', None) or [])
        except Exception as e:  # noqa: BLE001
            _log.debug("main peek_pending_paren_acts 异常: %s", e)
            return []

    def peek_pending_inner_acts(self):
        """**只看不取**：这一句里有几处"内在活动"（决定要不要留时间/演动画）。

        ★★★ 第190轮续二（用户：`但一定要留时间如果有，那就用动画表示哦`）：
          这些括号的字已经被删了、也不会变成旁白，但**不能当作没发生** ——
          原作的"想一想"是占了时间的，句子直接跳出来会显得太急。
        ★ 只看不取：真正的"停顿"发生在 `_event_say` / `add_npc_line` 那一层，
          那里可能被调用多次（比如重采样），提前清掉会让后一次判成"没有停顿"。
        """
        try:
            return list(getattr(self, '_pending_inner_acts', None) or [])
        except Exception as e:  # noqa: BLE001
            _log.debug("main peek_pending_inner_acts 异常: %s", e)
            return []

    def pop_pending_inner_acts(self):
        """取走内在活动片段（**取出即清**）。没有就返回 `[]`。"""
        v = getattr(self, '_pending_inner_acts', None)
        self._pending_inner_acts = []
        return list(v or [])

    def _on_api_result(self, response, callback):
        """主线程槽：处理工作线程返回的 API 结果（由 _api_result 信号触发）。"""
        try:
            if callback is not None:
                callback(response)
            else:
                self.handle_api_response(response)
        except Exception as e:
            _log.warning(f"[API结果] 处理异常: {e}")
            import traceback
            traceback.print_exc()

    def _on_ai_notice(self, text):
        """主线程槽（第208轮）：本地 AI 探活失败 ⇒ 气泡提示一次（60 秒内不重复）。

        替代原来的"20 秒静默重试"：AI 没启动时用户能立刻看到原因，而不是只看到
        桌宠不说话。提示走 `_item_menu_message`（全项目"说话"同一出口）。
        """
        try:
            now = time.time()
            if now - getattr(self, '_ai_notice_last', 0.0) < 60.0:
                return
            self._ai_notice_last = now
            self._item_menu_message(text)
        except Exception as e:
            _log.debug("AI 降级提示异常（已忽略）: %s", e)

    def _on_api_delta(self, generation, piece):
        """主线程槽：把工作线程发来的流式分片转发给当前请求的接收方（S8）。

        **世代号校验（第74轮 B9 收窄）**：比对的是 `_ai_delta_sink_gen`（"槽世代"），
        只有**带流式接收方**的请求才会推进它。这样：
        * 用户问了新问题（新请求带 sink）→ 槽世代 +1 → 旧请求的尾巴被丢弃，
          不会出现"新问题的回复里混着旧问题的半句话"（原设计意图不变）；
        * 后台请求（事件台词 / 跟随决策 / 自主发言，**不带** sink）→ 不推进槽世代
          → 前台正在流式的分片继续照写。这正是第58轮"17/42 次零分片"的修复点：
          以前比对的是"最后一次请求的世代"，后台请求一发就把前台的分片全判过期。

        注意：这里**故意不清理 `_ai_delta_sink`**。收尾时清理看着更"干净"，
        但 `_on_api_result` 拿不到世代号：一旦"旧请求的结果"和"新请求的登记"
        在主线程队列里交错，清理会误杀掉**新**请求的接收方。
        sink 由每个带接收方的新请求覆盖写，过期分片靠槽世代挡 —— 足够且无竞态。
        """
        try:
            if generation != getattr(self, '_ai_delta_sink_gen', 0):
                return
            sink = getattr(self, '_ai_delta_sink', None)
            if sink is not None:
                sink(piece)
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)

    # 帧动画播放相关代码 - 更新动画帧
    @monitor_performance
    def _anim_anchor_offset(self, animation, frame_index=None):
        """该动画**第 frame_index 帧**的"角色本体锚点"相对**该帧画布中心**的偏移（源像素）。

        ★★★ 第98轮重写（用户真机反馈：「**他在鞠躬那个动画的时候会自身位移**」）。
        旧口径 = **整个动画取一个常量偏移**：把"**并集** alpha 包围盒中心"钉到画布中心。
        它的隐含前提是"每一帧的 alpha 包围盒都等于/居中于自己的画布" —— 素材一旦出现
        **身体之外的粒子**（`act` 第 3~6 帧的粉色爱心、`battleintro` 的星星…），并集就被
        撑宽 ⇒ 常量偏移把**身体整体推走**。逐帧离线复算（`probe98_anchor_ab.py`；
        "身体" = 最大 8-连通块）：
            `act` 第 3~6 帧 本体中心 **左跳 20 屏幕px** / 下跳 5px（爱心在右侧撑宽并集）
            `battleintro` 26px ｜ `defend` 19px ｜ `throw_ball` 14px ｜ `victory` 13px
            `spell` 11px ｜ `land` 9px(纵向) ｜ `sit` 8px ｜ `item`/`hug`/`hug_stop`/`wave_down` 5px
            连最常用的 `walk_up`/`walk_down`/`run_*` 都有 **2~6px** 抖动
            ⇒ 全 115 组里 **26 组** 跳动 >1px。用户看到的就是 `act` 那 20px。
        新口径 = **逐帧**只取"**最大 alpha 连通块**"（=角色本体，粒子被排除）的包围盒中心，
        钉到该帧画布中心 ⇒ 本体中心恒等于画布中心（画布中心 == 窗口中心，窗口 resize 是
        "保中心"，见 `update_animation` 里 `old_center_*` 那段）。同一份复算下，新口径全
        115 组逐帧**最大残余偏移 = 0.0px**；且对"单连通块"动画（idle/walk/run/fall… 绝大
        多数）新旧公式**逐值等价**（`idle` 那份 −20.0 源像素补偿不变）⇒ 爆炸半径恰好是
        上面那 26 组。
        按动画缓存（首次渲染该动画时算一次，存"与帧数等长的偏移表"）。`frame_index=None`
        时退化为第 0 帧（兼容旧调用点）。
        """
        offs = self._anim_anchor_offsets(animation)
        if not offs:
            return (0.0, 0.0)
        i = 0 if frame_index is None else int(frame_index)
        i = max(0, min(len(offs) - 1, i))
        return offs[i]

    def _anim_anchor_offsets(self, animation):
        """按动画缓存的"**逐帧**锚点偏移表"（源像素）。口径见 `_anim_anchor_offset`。

        ★ 第163轮：顺带缓存"逐帧本体**下沿**"到 `self._anim_bottom_cache`，
          供 `_compose_anchored_sprite` 做垂直落位（见 `_anim_anchor_bottom`）。
          两个表同一次 `_alpha_row_bits` 循环算出来，不重复扫像素。
        """
        cache = getattr(self, '_anim_anchor_cache', None)
        if cache is None:
            cache = {}
            self._anim_anchor_cache = cache
        bcache = getattr(self, '_anim_bottom_cache', None)
        if bcache is None:
            bcache = {}
            self._anim_bottom_cache = bcache
        if animation in cache:
            return cache[animation]

        offs = []
        bottoms = []
        try:
            frames = self.sprite_loader.sprites.get(animation) or []
            for f in frames:
                if f is None or f.isNull():
                    offs.append((0.0, 0.0))
                    bottoms.append(None)
                    continue
                rows = self._alpha_row_bits(f)
                bb = self._main_component_bbox(rows, f.width())
                if bb is None:
                    offs.append((0.0, 0.0))
                    bottoms.append(None)
                else:
                    offs.append(((bb[0] + bb[2]) / 2.0 - f.width() / 2.0,
                                 (bb[1] + bb[3]) / 2.0 - f.height() / 2.0))
                    bottoms.append(float(bb[3]))
        except Exception as e:
            _log.debug("计算动画锚点偏移失败（按画布居中处理）: %s", e)
            offs = []
            bottoms = []
        cache[animation] = offs
        bcache[animation] = bottoms
        return offs

    def _anim_anchor_bottom(self, animation, frame_index=None):
        """该动画**第 frame_index 帧**"本体"（最大 alpha 连通块）的**下沿**（源像素，
        相对该帧画布顶端）。无像素/无缓存返回 None。

        ★★★ 第163轮新增。为什么垂直要单独给一个量：
          第98轮的锚点口径是"本体**中心**钉到画布中心"，水平方向没问题（那正是
          它要修的 20px 横跳）；但**垂直**用中心对齐，会让"本体高度变了多少"
          变成"脚底动了它的一半" —— 蹲下/落地/施法时本体变矮，脚底就会**离地抬起**。
          逐帧实测（`probe163_round2.py`，走产品自己的 `_compose_anchored_sprite` 合成后量）：
              跨动画（桌面会播的 34 个）视觉脚底 y 跨度 = 10.0 px
              （idle/neutral 悬空 4px、sit_rest 5px，其余多数贴底）
              同一动画内逐帧脚底抖动：act 10.0 / run_up 8.0 / fall_back 7.0 /
                                        land 6.0 / spell 5.0 / sit 5.0 px
          解析式：本体下沿在画布内的位置 = ch/2 + 本体高*s/2
                  ⇒ 距画布底空隙 = (ch − 本体高×s)/2 —— 只取决于本体高，
                     **与本体画在帧里的位置无关**。代入 act 的实测空隙 [1,2,9,10,9]
                     ⇒ 本体高 38→37→25→24，即"蹲下 14px、脚抬高 10px"。
          ⇒ 垂直改钉**本体下沿 = 画布底沿**：本体高度怎么变，脚底都不动；
            配合第162轮的 `anchored_resize_xy`（窗口底边固定）⇒ 脚底在屏幕上恒定。
          为什么不会裁头：本体下沿 ≤ 帧高 ≤ 容器高 ⇒ dy = ch − 下沿*s ≥ 0；
            本体特别高的帧顶多贴到画布顶，不会越界。
        """
        bcache = getattr(self, '_anim_bottom_cache', None)
        if bcache is None:
            self._anim_anchor_offsets(animation)      # 触发一次计算并填两份缓存
            bcache = getattr(self, '_anim_bottom_cache', None) or {}
        vals = bcache.get(animation)
        if not vals:
            return None
        i = 0 if frame_index is None else int(frame_index)
        i = max(0, min(len(vals) - 1, i))
        return vals[i]

    @staticmethod
    def _alpha_row_bits(pixmap):
        """把一帧的不透明像素压成"每行一个整数位掩码"（bit x = 该像素 alpha>0）。

        为什么不用 `QRegion`：它只给"不相交矩形列表"，**拿不到连通块**，而本轮口径恰恰
        要"最大连通块"（把爱心/星星等粒子排除）。
        为什么不用 numpy/cv2：产品**不依赖**它们（全包 `import numpy` 0 处），不为一个锚点
        计算引入新依赖。逐行扫 bit 是纯 Python，且**按动画只算一次**后进缓存。
        """
        qimg = pixmap.toImage().convertToFormat(QImage.Format_ARGB32)
        h, w = qimg.height(), qimg.width()
        ptr = qimg.constBits()
        ptr.setsize(qimg.byteCount())
        raw = bytes(ptr)
        bpl = qimg.bytesPerLine()
        rows = []
        for y in range(h):
            line = raw[y * bpl: y * bpl + w * 4]
            alpha = line[3::4]          # ARGB32 小端 ⇒ 每 4 字节的第 4 个是 alpha
            bits = 0
            for x, v in enumerate(alpha):
                if v:
                    bits |= (1 << x)
            rows.append(bits)
        return rows

    @staticmethod
    def _main_component_bbox(rows, w):
        """最大 8-连通块的包围盒（半开 `(x0,y0,x1,y1)`）；无像素时返回 None。

        逐行取"连续 1 段"（run），再与**上一行有重叠**的 run 合并（并查集）——
        run 数量级远小于像素数，纯 Python 也够快（且按动画缓存一次）。
        """
        if not rows:
            return None
        parent = []

        def _find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        def _union(a, b):
            ra, rb = _find(a), _find(b)
            if ra != rb:
                parent[rb] = ra

        runs = []
        prev = []
        for y, bits in enumerate(rows):
            cur = []
            x = 0
            while x < w:
                if (bits >> x) & 1:
                    x0 = x
                    while x < w and (bits >> x) & 1:
                        x += 1
                    idx = len(parent)
                    parent.append(idx)
                    cur.append((y, x0, x, idx))
                else:
                    x += 1
            for (_y, a0, a1, ai) in cur:
                for (_y2, b0, b1, bi) in prev:
                    # 8-邻域：两段只在对角相接（a0 == b1 或 b0 == a1）也必须合并。
                    # 首版写成严格重叠（小于号）等价 4-邻域，run_down / throw_ball 的
                    # 斜向像素被切成两块 ⇒ 锚点取错块 ⇒ 残 3px 位移（A/B 实测）。
                    if a0 <= b1 and b0 <= a1:
                        _union(ai, bi)
            runs.extend(cur)
            prev = cur
        if not runs:
            return None
        acc = {}
        for (y, x0, x1, idx) in runs:
            r = _find(idx)
            it = acc.get(r)
            if it is None:
                acc[r] = [x0, y, x1, y + 1, x1 - x0]
            else:
                if x0 < it[0]:
                    it[0] = x0
                if y < it[1]:
                    it[1] = y
                if x1 > it[2]:
                    it[2] = x1
                if y + 1 > it[3]:
                    it[3] = y + 1
                it[4] += x1 - x0
        best = None
        for it in acc.values():
            if best is None or it[4] > best[4]:
                best = it
        return (best[0], best[1], best[2], best[3])

    def _compose_anchored_sprite(self, sprite, container, animation, scale_factor,
                                 frame_index=None):
        """把已缩放（可选已倾斜）的精灵放进 container×scale 的透明画布，
        并按"角色 alpha 包围盒中心 = 画布中心"落位。

        为什么不能直接 setPixmap + AlignCenter：那等于按**画布**居中，而各动作
        画布对"角色在哪里"的约定并不一致（见 `_anim_anchor_offset` 的说明）。
        统一钉到角色包围盒中心后，切换动画时角色在屏幕上不会平移。
        ★ 第98轮：锚点改成**按帧**取（frame_index），且只取【角色本体】
        （最大 alpha 连通块）—— 否则同一动画里【身体之外的粒子】（爱心/星星）
        会把并集包围盒撑宽、把角色整体推走（act 实测 20 屏幕px）。
        """
        off_x, _off_y = self._anim_anchor_offset(animation, frame_index)
        if container:
            cw = int(container[0] * scale_factor)
            ch = int(container[1] * scale_factor)
        else:
            cw, ch = sprite.width(), sprite.height()
        # 画布不得小于精灵本身，否则会把角色裁掉
        cw = max(cw, sprite.width())
        ch = max(ch, sprite.height())
        canvas = QPixmap(cw, ch)
        canvas.fill(Qt.transparent)
        dx = (cw - sprite.width()) // 2 - int(round(off_x * scale_factor))
        # ★★★ 第163轮：垂直改成"本体下沿贴画布底沿"，不再"本体中心对齐画布中心"。
        #   水平仍保中心（第98轮的成果，专治 act 爱心撑宽导致的 20px 横跳）。
        #   理由与实测见 `_anim_anchor_bottom` 的 docstring。
        _bb_bottom = None
        # ★★ 用 getattr 而不是硬取：本轮之前写的桩（如 `verify_round8_anim.py` 的
        #   `types.SimpleNamespace`）只装了 `_anim_anchor_cache`，硬取会当场
        #   `AttributeError` 把整条老套件打崩（实测第163轮就崩了）。
        #   取不到就退回旧的中心口径 —— 老桩因此仍然可用，但也意味着**判据必须自己
        #   确认走的是新路径**（`check163` 的 A 段就是为此走产品真实方法链的）。
        _ab = getattr(self, '_anim_anchor_bottom', None)
        if callable(_ab):
            _bb_bottom = _ab(animation, frame_index)
        if _bb_bottom is None:
            # 拿不到本体（空帧/纯透明）⇒ 退回旧的中心口径，绝不让它跳到别处
            dy = (ch - sprite.height()) // 2 - int(round(_off_y * scale_factor))
        else:
            # sprite 已按 scale 缩放，本体下沿在 sprite 内的位置 ≈ 下沿*scale
            dy = ch - int(round(_bb_bottom * scale_factor))
            if dy < 0:
                dy = 0
        painter = QPainter(canvas)
        painter.drawPixmap(dx, dy, sprite)
        painter.end()
        return canvas

    def update_animation(self):
        # 更新动画帧，确保流畅的动画播放
        import math
        current_time = time.time()
        
        # 计算基础延迟
        base_delay = 1000.0 / self.animation_fps
        
        # 根据拖拽速度调整动画帧率
        if hasattr(self, '_is_being_dragged') and self._is_being_dragged and hasattr(self, '_drag_speed'):
            # 拖拽时，根据拖拽速度调整帧率（_drag_speed 单位已统一为 像素/秒）
            # 拖拽速度越快，动画播放越快；上限只加速到 base_delay 的 20%
            drag_delay = base_delay * (1.0 - min(0.8, self._drag_speed / 1200.0))
        else:
            # 正常情况下使用固定帧率
            drag_delay = base_delay
        
        # 检查是否达到了播放下一帧的时间
        # +1ms 容差：定时器按整数毫秒触发，而 drag_delay 是浮点（fps=6 → 166.67ms）。
        # 不留容差时，每个"刚好 166ms"的 tick 都会被挡掉，实际帧率掉一半且忽快忽慢。
        if (current_time - self._last_animation_time) * 1000.0 + 1.0 < drag_delay:
            return

        # ========== Spell 流程每帧 tick ==========
        # 注意：_tick_spell_flow() 被移到本函数末尾（帧推进/渲染之后）调用，
        # 确保 casting 的完成检测看到的是"已经渲染过的帧"——
        # 修复：此前在渲染前调用，第 11 帧（index 10）还没显示就触发回调，
        # 实际只播 10 帧就打开文件夹（需求要求 0~10 共 11 帧全部播放完）。
        # 打断检测与 walking 阶段推进放在渲染后执行不影响正确性。

        # ===== 一次性动画保护：如果正在播放一次性动画，跳过状态逻辑覆盖 =====
        _play_once = getattr(self, '_play_once_active', False)
        # 修复（"被甩飞时偶尔卡在一个动画里不继续"）：完成检测那边写的是
        # `_fc = len(sprites[current_animation]); if _fc > 0 and counter >= _fc`，
        # 所以当前动画的帧列表一旦为空（素材缺失 / 名字拼错 / 别名没解析出来），
        # 计数永远不满足 → _play_once_active 永久为真 → 本函数一直跳过正常状态逻辑，
        # 宠物就永久卡死在这一帧。这里做一次自检：数不出帧就解除保护。
        if _play_once and len(self.sprite_loader.sprites.get(self.current_animation, [])) == 0:
            _log.warning("[动画] 一次性动画 %r 没有可用帧，解除卡死保护并回落 idle",
                         self.current_animation)
            self._play_once_active = False
            self._play_once_frame_counter = 0
            self._play_once_callback = None
            self.next_animation = "idle"
            _play_once = False

        # 确定当前应该播放的动画
        new_animation = None
        
        # 优先处理特殊状态动画
        if self.is_jumping:
            # 检查跳跃阶段
            if not hasattr(self, 'jump_phase'):
                self.jump_phase = "ready"
            if self.jump_phase == "ready":
                # 准备跳跃阶段
                # 第三十四轮（用户口径）：跳跃动画统一 jump_ball，起跳准备帧不再是 jump_ready。
                new_animation = "jump_ball"
                self.jump_phase = "jumping"
            elif self.jump_phase == "jumping":
                # 跳跃阶段
                # 第三十四轮（用户口径）："跳跃这种动画统一用 jump_ball 代替，
                # 只有摔下去的时候用原来的" —— 跳跃一律 jump_ball。
                # 原来的 `if self.has_ball: jump_ball / else: jump` 因 has_ball 恒为 False
                # 而永远走 jump，jump_ball 分支是死的。
                new_animation = "jump_ball"
            else:
                # 落地阶段
                new_animation = "land"
                self.jump_phase = None
        elif self.is_falling:
            # 摔倒状态：动画由 handle_fall 管理。
            # 有 _fall_phase 时（甩飞/重力splat的分阶段流程：flying/splat/dazed），
            # handle_fall 会主动切换 jump_ball/splat/fall_back_rub，这里不要覆盖。
            # 无 _fall_phase 时（旧 start_fall 路径），保持 fall/fall_mad 不被覆盖。
            if getattr(self, '_fall_phase', None) is not None:
                new_animation = self.current_animation
            elif self.current_animation not in ('fall', 'fall_mad', 'fall_back'):
                new_animation = "fall_back"
            else:
                new_animation = self.current_animation
        # ★★★ 第98轮修复：**重力坠落（"建楼"）期间不许用 idle 覆盖坠落动画。**
        #   为什么必须加（不加 ⇒ 这条路上"坠落动画"等于不存在）：
        #   本函数的 if/elif 链原本覆盖了 is_jumping / is_falling / is_recovering /
        #   is_using_item / is_spellcasting / is_sleeping / is_moving，**唯独没有
        #   `is_gravity_falling`** ⇒ 坠落途中会一路落到链尾那个 `else` 算出 `idle`；
        #   而 `idle` 在 `_use_force` 集合里 ⇒ `force=True` **绕过优先级闸**
        #   （`change_animation` 的冷却/优先级检查整段在 `if not force:` 之内；
        #   `fall` 优先级 4 > `idle` 1）⇒ `start_falling` 刚播上的 `fall`/`fall_mad`
        #   在 ~167ms（本函数定时器周期）内被顶成站立 `idle`。
        #   用户视角 = "**从窗口上掉下来时保持站姿往下滑**"。
        #
        #   真机实证（第98轮 `code-quality-audit/第98轮-基础宠物排查/_evidence/`）：
        #     · `run_natural_postfix/rec97_frames.csv` f228-f234：
        #       `is_gravity_falling=True` 而 `anim='idle'`（y 15→1506，跨 3.5s）；
        #     · `_tools/montage98.py` 抽帧拼图确认为**站姿下坠**（背景图标一路掠过）。
        #
        #   修法 = **保持当前动画**（不在这里另选一个新的）：坠落动画的唯一维护者是
        #   `start_falling` 那一次 `change_animation("fall"/"fall_mad", force=True)`，
        #   `handle_gravity_fall` 只负责位移与落地结算、**不碰动画**。
        #   ⚠️ 不会每帧空转：下方有 `self.current_animation != new_animation` 守卫
        #   ⇒ 取"当前动画"时不会真的重复调 `change_animation`（也不会刷新冷却）。
        #   回归锁：`code-quality-audit/第98轮-基础宠物排查/_tools/check98.py` C 段。
        elif self.is_gravity_falling:
            new_animation = self.current_animation
        elif self.is_recovering:
            # 恢复期状态：时长由 handle_fall 按 recovery_max_duration（5 秒）管理，
            # 恢复完成时的动画/情绪/移动恢复逻辑都在 handle_fall 里执行，这里不干预。
            new_animation = self.current_animation
        elif self.is_using_item:
            new_animation = "item"
        elif self.is_spellcasting:
            new_animation = "spell"
        # ★★★ 第91轮新增：**睡眠**必须在这里钉住 `sleep`。
        #   为什么必须加（不改这里＝改了等于没改）：本函数是**独立的 167ms 定时器**，
        #   与 `update_movement` 无关。宠物睡着时 `update_movement` 在睡眠分支 `return`，
        #   但本函数照跑，且下方"静止分支"会算出 `new_animation = "idle"` 再以
        #   `force=True`（见 13030 行 `_use_force = ... or new_animation == 'idle'`）
        #   调 `change_animation` —— `sleep` 与 `idle` 优先级同为 1，挡不住 ⇒
        #   `enter_sleep_mode` 刚播上的睡眠帧会在 ~1 秒内被覆盖回站立 idle。
        #   （症状即用户看到的"睡着＝站着不动"。）
        elif self.is_sleeping:
            new_animation = "sleep"
        # ===== 表演/情绪动画不再由 update_animation 自动选择 =====
        # laugh/roll/slide/tea/victory/dance/sing/pose/wave 等一律由用户交互或 AI
        # 通过 play_animation_once 触发，避免"走着走着突然坐到地上跳舞"。
        # 基础行为（idle/walk/run/jump/fall/splat/spell）仍由本函数自动管理。
        elif self.is_moving:
            # 移动状态，根据速度大小决定是走还是跑
            # 优化：使用平方比较替代math.hypot，减少计算开销
            speed_sq = self.current_speed_x * self.current_speed_x + self.current_speed_y * self.current_speed_y
            speed_threshold = (self.speed * 1.5) ** 2
            
            if speed_sq > speed_threshold:
                base_animation = "run"
            else:
                base_animation = "walk"

            # ★★★ 第95轮修复：状态计时器与 `is_sleeping_walk` 必须**先算再读**。
            #   原顺序是「读 `is_sleeping_walk` 拼名字（下方 13415 一带）→ 再更新
            #   `idle_walk_timer` / 置位 `is_sleeping_walk`」，于是本帧拼名字时用的是
            #   **上一帧**的状态。后果（真机 recon 实证）：方向刚由 `down` 变成
            #   `left/right/up` 的那一拍，读到的仍是 True ⇒ 拼出
            #   `walk_left_sleep` / `walk_right_sleep` / `walk_up_sleep` ——
            #   而素材里**只有** `walk_down_sleep`（见 `animations.json`）⇒
            #   `[anim-miss]` 静默回退成普通走路帧，观感是"梦游步态只在下走时成立，
            #   一拐弯就闪回清醒步态"。
            #   实测：全部 56 个 `{walk,run}×{down,up,left,right}×后缀` 组合里，
            #   `_sleep` 只在 `walk_down` 存在（34 个组合不存在，含全部 `run_*`）。
            self.idle_walk_timer += (current_time - self._last_animation_time)

            # 小憩走路状态：连续"向下走"10 秒进入。
            # 修复（本就有的那条）：原逻辑只置真不清假——一旦进入就永久播"梦游走路帧"。
            # 只要不是"向下 walk"（方向变了/跑起来/动作被覆盖）就退出小憩。
            if base_animation == "walk" and self.current_direction == "down" and self.idle_walk_timer >= 10.0:
                self.is_sleeping_walk = True
            elif self.is_sleeping_walk:
                self.is_sleeping_walk = False
                self.idle_walk_timer = 0
            
            if self.is_wearing_suit:
                # 穿西装时的动画
                animation_suffix = f"_butler"
                if self.is_unhappy:
                    animation_suffix = f"_butler_unhappy"
            elif self.is_holding_cotton_candy:
                # 持有棉花糖时的动画
                animation_suffix = "_cotton_candy"
            elif self.is_shy:
                # 害羞时的动画
                animation_suffix = "_blush"
            elif self.is_unhappy:
                # 不开心时的动画
                animation_suffix = "_unhappy"
            elif self.is_sleeping_walk and self.current_direction == "down":
                # 走路时睡觉的动画
                # ★★★ 第95轮：除"先算再读"（见上方 13411 起的注释）外，这里还要**限定 `down`**：
                #   素材里只画了 `spr_ralsei_walk_down_sleep_*`，`walk_left/right/up_sleep`
                #   根本不存在（`animations.json` 的 115 组里只有 `sleep` 与 `walk_down_sleep`）。
                #   两道防线缺一不可：
                #     · 顺序修好 ⇒ 方向变开的那一拍不再读到陈旧的 True；
                #     · 本守卫 ⇒ 即便 `is_sleeping_walk` 因别处（如构造期/恢复期）残留为 True，
                #       也拼不出不存在的名字（静默回退 + `[anim-miss]` 告警都消除）。
                #   行为由 `check95` B 段锁死（B3/B4 三方向 + B1 down 正控 + B6 生成式负控制）。
                #   ⚠️ 日后若补齐 left/right/up 的小憩走路素材，应改为"按素材可用性判定"，
                #      而不是沿用本守卫。
                animation_suffix = "_sleep"
            else:
                animation_suffix = ""
            
            # 构建完整动画名称
            new_animation = f"{base_animation}_{self.current_direction}{animation_suffix}"
            
            # 检查是否触发惊讶事件
            # ===== 游戏阶段保护：跳过 is_surprised 等干扰状态，保持 walk =====
            if self.is_surprised and not getattr(self, 'game_state', {}).get('is_playing'):
                if self.current_direction == "down":
                    new_animation = "surprised_down"
                    # 添加向上跳一小下的效果
                    if not hasattr(self, 'surprised_jump'):
                        self.surprised_jump = True
                        # ★★★ 第164轮：这里**不再自己写跳跃参数**，改为调用统一入口。
                        #   旧写法只置 `jump_start_time/jump_start_pos` 加
                        #   `jump_height=20` / `jump_duration=0.5`，却**从不置 `is_jumping`**
                        #   ⇒ `handle_jump` 从不运行，"跳一小下"一次也没跳起来过
                        #   （第99轮 A9 登记的就是这个不变量，本轮把它翻面）。
                        #   现在：目标点 = 当前位置 ⇒ 水平初速 0 ⇒ **只跳高、不横移**；
                        #   `_hop_mode` 让 `handle_jump` 跳过楼层穿透判定。
                        #   去重交给 `_hop_fired_at` 的 1.5s 窗口 ——
                        #   `trigger_surprise()` 通常已经先调过一次，这里会直接返回。
                        self._start_surprised_hop()
                elif self.current_direction == "up":
                    new_animation = "surprised_behind"
                    # 修复：此前 up 方向用 surprised_start_time 1秒清除、down 方向只能靠
                    # 函数末尾 surprised_timer 2秒清除，两套逻辑导致上下方向惊讶持续时间不一致。
                    # 统一由函数末尾的 surprised_timer（2秒）清除，此处只负责选动画。
            
            # 检查是否触发被惊吓到的动作
            if hasattr(self, 'is_shocked') and self.is_shocked:
                if self.shock_direction == "left":
                    new_animation = "shocked_left"
                elif self.shock_direction == "right":
                    new_animation = "shocked_right"
                # 确保持续1秒
                if not hasattr(self, 'shocked_start_time') or self.shocked_start_time is None:
                    self.shocked_start_time = current_time
                if current_time - self.shocked_start_time >= 1.0:
                    self.is_shocked = False
                    # 修复：原来写的是 self.shocked_direction（拼写不一致），
                    # 清除永远无效，状态残留。统一为 shock_direction。
                    self.shock_direction = None
                    self.shocked_start_time = None
            
            # 重置静止时间计时器
            self.idle_timer = 0
        else:
            # 静止分支：停下来即退出"小憩走路"状态（修复 is_sleeping_walk 永真粘滞）
            if getattr(self, 'is_sleeping_walk', False):
                self.is_sleeping_walk = False
                self.idle_walk_timer = 0
            # ========== Spell casting 阶段：不要用 idle/laugh 覆盖施法动画 ==========
            _spell_stage = getattr(self, '_spell_stage', None)
            if _spell_stage == 'casting' and self.current_animation in ('spell', 'spell_left'):
                new_animation = self.current_animation
            else:
                # 静止状态：区分"普通站立"与"待机动画"。
                #
                # 用户要求："待机动画要在原地不动3分钟以上才会播放哦，而不是停止就播"。
                # 反例（勿回退）：原先写的是
                #     if self.idle_timer >= 180.0: new_animation = "idle"
                #     else:                         new_animation = "idle"
                # 两个分支给的是同一个值 —— 那个 3 分钟判断实际上是**死分支**，
                # 一停下就会走 idle 的 5 帧循环，正是用户说的"停止就播"。
                #
                # 现在：`idle` 的 5 帧循环只在原地静止 ≥ IDLE_LOOP_MIN_SECONDS 后播放；
                # 在此之前显示站立静帧（第 0 帧，由 _need_advance 抑制帧推进会自然停住）。
                # ★★ 第52轮：待机（窝着）状态**也算**待机动画的激活条件。
                #    为什么必须加这一项：`idle_timer >= IDLE_LOOP_MIN_SECONDS` 在真机上
                #    **恒为假**（随机漫游每次把 idle_timer 清零，而 max_idle_duration
                #    只有 2~12s，永远涨不到 600s —— 完整推导见常量区
                #    IDLE_LOUNGE_AFTER_SECONDS 的注释），所以只靠右边那一项，
                #    "待机动画"结构性地从未播放过。
                self._idle_loop_active = bool(
                    self._lounge_since is not None
                    or self.idle_timer >= self.IDLE_LOOP_MIN_SECONDS)
                if hasattr(self, 'is_being_thrown') and self.is_being_thrown:
                    new_animation = "hatless_throw"
                    # 确保图像始终向速度向量的方向冲着
                    # 这里可以添加旋转逻辑
                else:
                    # ===== 表演/情绪动画（laugh/surprised/smile/wave等）不再自动触发 =====
                    # 统一由用户交互或 AI 通过 play_animation_once 触发，避免"走着走着突然跳舞"。
                    # is_happy/is_surprised/is_shy/is_waving 状态标志仍可被设置（供对话/情绪系统使用），
                    # 但不再驱动动画自动切换。
                    #
                    # ★★ 第54轮：待机（窝着）时**不再是站着循环 idle**，改为保持"坐下"静帧
                    #   —— 原作 CH1 纸牌城堡电梯场景的 `spr_ralsei_sit`。用户第52轮问
                    #   "待机动画换成哪一组"、第54轮明确指认的就是这一组。
                    #   "站 → 坐"的过渡由 `_idle_lounge_tick` 走到窝点时用
                    #   `play_animation_once("sit")` 播一次，这里只负责"坐定后保持"。
                    #
                    # ★★ 第54轮复检修正：判据从 `_idle_loop_active` 收紧为 `_lounge_since`。
                    #   原来用 `_idle_loop_active`（= 窝着 **或** idle_timer>=600）会把
                    #   "只是原地静止满 10 分钟、并未进入窝着状态"那一支也变成坐姿 ——
                    #   等于把第52轮的"待机动画 = idle 5 帧循环"整条删掉了
                    #   （round8 E1.3 断言的正是这条：静止 700s 后帧必须会推进）。
                    #   实测该断言当时是靠"跨组切换冷却 1.6s 恰好挡住 sit_rest"才侥幸为绿的
                    #   （假绿）。现在只认真正的窝着标志 `_lounge_since`：
                    #     窝着 → sit_rest（坐定静帧，不再站着循环）；
                    #     仅静止满 10 分钟 → idle（第52轮原语义，5 帧循环照旧）。
                    if getattr(self, '_lounge_since', None) is not None \
                            and 'sit_rest' in self.sprite_loader.sprites:
                        new_animation = "sit_rest"
                    else:
                        new_animation = "idle"
        

        
        # splat 状态：由重力掉落/摔倒等先决条件触发（非随机）
        # 正常流程走 handle_fall 的 _fall_phase（splat→dazed→land），这里只做兜底：
        # 如果 is_splat 被外部直接设置（不走 _fall_phase），2秒后播 land 过渡再恢复。
        if hasattr(self, 'is_splat') and self.is_splat and not hasattr(self, '_fall_phase'):
            new_animation = "splat"
            if not hasattr(self, 'splat_start_time') or self.splat_start_time is None:
                self.splat_start_time = current_time
            if current_time - self.splat_start_time >= 2.0:
                self.is_splat = False
                self.splat_start_time = None
                # 摔扁后先播 land（爬起来），而不是直接切 idle
                if "land" in self.sprite_loader.sprites:
                    self.play_animation_once("land", restore_to="idle")
        
        # 平滑切换动画，避免频繁切换
        # ===== 一次性动画保护：播放期间不允许状态逻辑切换动画 =====
        # 修复：表演动画(laugh/tea/wave/dance等)被触发后至少播1.5秒才允许切回 idle，
        # 避免 is_happy 等状态只持续一帧导致表演动画"闪一下就没了"。
        _is_perf_anim = self.current_animation not in (
            'idle', 'spell', 'spell_left', 'jump', 'jump_ready', 'jump_ball',
            'fall', 'fall_back', 'fall_mad', 'splat', 'splat_mad', 'land',
        ) and not self.current_animation.startswith(('walk_', 'run_'))
        _perf_blocked = (_is_perf_anim and new_animation == 'idle'
                         and (current_time - self._last_perf_anim_time) < self._perf_anim_min_duration)
        if not _play_once and not _perf_blocked and self.current_animation != new_animation:
            # 确保new_animation不为None
            if new_animation is None:
                new_animation = 'idle'
            
            # 确保新动画存在，如果不存在则使用默认动画
            if new_animation not in self.sprite_loader.sprites:
                # 尝试获取基础动画（如去掉后缀）
                base_anim = 'idle'
                if len(new_animation.split('_')) >= 2:
                    base_anim = new_animation.split('_')[0] + '_' + new_animation.split('_')[1]
                    if base_anim not in self.sprite_loader.sprites:
                        base_anim = 'idle'
                # H5 S1：此处回退策略与 change_animation 的"从长到短"并不一致
                # （这里只取前两段：walk_up_blush_x → walk_up）。记一笔，便于日后统一。
                self.sprite_loader.note_animation_miss(new_animation, base_anim, 'update_animation')
                new_animation = base_anim
            
            # 检查是否是同一类动画（如walk_*到walk_*），这类切换不需要冷却
            is_same_category = False
            if self.current_animation and new_animation:
                # 检查是否都是移动类动画（walk_* 或 run_*）
                current_is_movement = self.current_animation.startswith('walk_') or self.current_animation.startswith('run_')
                new_is_movement = new_animation.startswith('walk_') or new_animation.startswith('run_')
                
                if current_is_movement and new_is_movement:
                    is_same_category = True
                # 检查是否都是同一类动画（如walk_*到walk_*）
                current_parts = self.current_animation.split('_')
                new_parts = new_animation.split('_')
                if len(current_parts) >= 2 and len(new_parts) >= 2:
                    if current_parts[0] == new_parts[0] and current_parts[0] in ['walk', 'run', 'idle', 'laugh', 'sing', 'pose']:
                        is_same_category = True
            
            # 对于同一类动画，强制切换；对于不同类动画，使用冷却时间
            # 注意：帧重置/保持由 change_animation 内部处理，不再额外覆盖
            # 修复：回到 idle 是"状态恢复"，必须 force=True——
            # 表演动画(sing/dance/laugh/pose/hug等)优先级=3，idle优先级=1，
            # 不带 force 会被 change_animation 的优先级拦截(new_pri<cur_pri)拒绝，
            # 导致宠物永远卡在表演动画里（"唱完歌后定住不动"）。
            # ★ 第94轮修复：`sleep` 也必须 force。
            #   为什么：睡眠是“状态恢复”，不是“新动作”——`enter_sleep_mode()` 用
            #   `force=True` 播上 `sleep`，但只要期间被任何东西顶掉一次（实测是
            #   `pet_ai.trigger_action('idle')`），这里用 `force=False` 就再也切不回去：
            #   `sleep` 与 `idle` 不同组 ⇒ 需要 `animation_change_cooldown * 2` 的冷却，
            #   于是“睡着却站着”要持续到冷却结束（并随 pet_ai 冷却反复复发）。
            #   与上面 `idle` 同一条理由（`idle` 是状态恢复所以 force=True）。
            #
            # ★★★ 第98轮修复（用户可见现象："**静止起身走路时，站着平移**"）：
            #   `walk_*` / `run_*` 与 `idle` / `sleep` 属于同一类 —— 它们是**状态**
            #   （"在不在移动"），不是"动作"。状态必须**立刻**反映到画面上。
            #   原式只放行 `idle`/`sleep` ⇒ `idle → walk_*` 落进 `force=False` 分支
            #   ⇒ 被 `change_animation` 的"跨组冷却 ×2"
            #      （`animation_change_cooldown = 0.8` ⇒ **1.6s**）拦下
            #   ⇒ 宠物**保持站立姿势原地平移**最多 1.6 秒。
            #
            #   真机实证（第98轮 `code-quality-audit/第98轮-基础宠物排查/_evidence/`）：
            #     · `run_natural/rec97_frames.csv`：`is_moving=True` 且窗口**持续位移**，
            #       而 `current_animation='idle'`（f116 约 1.0s、f542 约 1.4s）；
            #       同期抽帧（`_evidence/*.png`）确认是**站立姿势在滑**。
            #     · 产品自己的 reject 日志 `run_inj_fall/rec97_anim.txt`：
            #       `REJECT 'walk_up' (cur='idle') kw={'force': False}` **连续 8 次**
            #       （t=152.342~153.848 ≈ 1.5s），与 `2×冷却` 完全吻合；
            #       另有 t=7.180 / 54.117 / 143.412 三处同型。
            #
            #   为什么不干脆删冷却：冷却对**动作**（laugh/dance/wave…）防"抽搐"是对的，
            #   这里只把**移动状态**纳进 force 集合，与 `idle`/`sleep` 同一理由，改动最小。
            #   ❗ 安全性：本行位于 `if not _play_once and not _perf_blocked ...` 之内
            #     （见上方 13651），一次性动画（`play_animation_once`）播放期间根本不会
            #     走到这里 ⇒ 不会打断"表演/倒地恢复"等一次性动画。
            #   回归锁：`code-quality-audit/第98轮-基础宠物排查/_tools/check98.py` A 段。
            _use_force = (is_same_category
                          or new_animation in ('idle', 'sleep')
                          or new_animation.startswith(('walk_', 'run_')))
            self.change_animation(new_animation, force=_use_force)
        
        # 优化：参考niko_desktop_pet，只在移动时更新动画帧
        # 静止时保持特定帧，提高视觉一致性
        # ===== 修复：spell/spell_left 动画必须推进帧（casting 时 is_moving=False 但动画必须播放完 11 帧）=====
        # ===== 修复：idle/laugh/dance/sing/wave/pose/smile/surprised 等静止动画也需要循环播放帧 =====
        _cur_anim_group = self.current_animation.split('_')[0] if '_' in self.current_animation else self.current_animation
        # idle 的"待机循环"要静止满 IDLE_LOOP_MIN_SECONDS 才允许推进帧；
        # 未满时只显示站立静帧（见下面静态分支的 current_frame 归零）。
        _idle_advance = (_cur_anim_group != 'idle'
                         or getattr(self, '_idle_loop_active', False))
        _need_advance = (self.is_moving or self.is_jumping or self.is_falling or self.is_recovering
                         or _cur_anim_group == 'spell'
                         or _cur_anim_group == 'splat'
                         or getattr(self, 'is_splat', False)
                         or getattr(self, '_spell_stage', None) is not None
                         or _play_once
                         or _idle_advance
                         or _cur_anim_group in ('laugh', 'dance', 'sing', 'wave',
                                                'pose', 'smile', 'surprised', 'item',
                                                'roll', 'victory', 'tea', 'hug', 'nuzzle',
                                                'act', 'defend', 'attack', 'cry', 'fall',
                                                'happy', 'sad', 'neutral', 'look_up'))
        if _need_advance:
            # 移动或特殊状态时更新动画帧
            # 优化：只在有帧可播放时执行后续逻辑
            frames = self.sprite_loader.sprites.get(self.current_animation, [])
            frame_count = len(frames)
            
            if frame_count > 0:
                # 获取当前帧
                self.current_frame = self.current_frame % frame_count
                sprite = frames[self.current_frame]
                if sprite:
                    # 缓存缩放因子，避免重复计算
                    scale_factor = getattr(self, '_cached_scale_factor', 2.0)
                    
                    # 计算缩放后的目标大小
                    # ===== 修复：用「本动画所有帧的最大尺寸」作为固定容器，而不是当前帧尺寸 =====
                    # 同一个动画内各帧的像素尺寸并不一致（实测 run_right 有 28x33/28x35/
                    # 29x33/29x34/29x35 五种，act 有十种，dance 三种），而下面只要窗口尺寸
                    # 与目标不符就会 setGeometry（重建窗口 + 按中心回算位置）。
                    # 于是播放多帧动画时窗口每帧都在 resize、位置来回微移，表现就是
                    # Ralsei 跑步/跳舞/施法时"逐帧抽搐、抖动"，同时每帧一次 setGeometry
                    # 也是不必要的绘制开销。
                    # sprite_label 已设置为 AlignCenter，所以精灵会在固定容器里居中显示。
                    _cont_key = getattr(self, '_anim_container_key', None)
                    if _cont_key != self.current_animation:
                        _cw, _ch = 1, 1
                        for _f in self.sprite_loader.sprites.get(self.current_animation, []):
                            if _f is not None and not _f.isNull():
                                _cw = max(_cw, _f.width())
                                _ch = max(_ch, _f.height())
                        self._anim_container_size = (_cw, _ch)
                        self._anim_container_key = self.current_animation
                    _container = getattr(self, '_anim_container_size', None)
                    if _container:
                        target_width = int(_container[0] * scale_factor)
                        target_height = int(_container[1] * scale_factor)
                    else:
                        target_width = int(sprite.width() * scale_factor)
                        target_height = int(sprite.height() * scale_factor)
                    
                    # 优化：只有在窗口大小改变时才调整大小和位置，避免瞬移
                    if self.width() != target_width or self.height() != target_height:
                        # 保存当前位置、算新左上角（第162轮：水平保中心 / 垂直保底边）
                        # 细节与实测数据见模块级 `anchored_resize_xy`
                        old_pos = self.pos()
                        new_x, new_y = anchored_resize_xy(
                            old_pos.x(), old_pos.y(), self.width(), self.height(),
                            target_width, target_height)
                        
                        # ★★ 第94轮修复（拖拽“先窜后弹”）：拖拽期间唯一的不变量是
                        #   “窗口左上角 = 鼠标 − drag_position”（1:1 跟随），而上面这条
                        #   “保中心”会打破它 —— 下一个 mouseMoveEvent 会按**旧**
                        #   `drag_position` 把左上角拽回来，表现为宠物先朝鼠标方向窜出
                        #   (Δw/2, Δh/2)、下一步再弹回（实测 idle 138x94 → cower 50x58
                        #   约 44/18px，见 `_evidence/probe94_drag2.txt` 逐步对账）。
                        #   角色中心 = 窗口中心（`_compose_anchored_sprite` 把 alpha 包围盒中心
                        #   钉在画布中心 + `sprite_label` AlignCenter），所以把 `drag_position`
                        #   **同步平移同一个量**即可让后续鼠标事件不再回拽
                        #   ⇒ 角色在屏幕上真正连续、无抖动。
                        #   只在拖拽中生效：非拖拽时“保中心”正是防逐帧抽携的正确行为。
                        if (getattr(self, '_is_being_dragged', False)
                                and getattr(self, 'drag_position', None) is not None):
                            self.drag_position = QPoint(
                                self.drag_position.x()
                                + target_width // 2 - self.width() // 2,
                                self.drag_position.y()
                                + target_height - self.height())

                        # 批量更新大小和位置，减少重绘
                        self.setGeometry(new_x, new_y, target_width, target_height)
                        self.sprite_label.setGeometry(0, 0, target_width, target_height)
                    
                    # 检查是否正在被拖拽（第六轮：改用拖拽采样对；
                    # _last_drag_pos_prev 已随"弹性跟随"一起废弃）
                    _sp_t = getattr(self, '_drag_samples', None)
                    is_being_dragged = (isinstance(_sp_t, list) and len(_sp_t) >= 2
                                        and getattr(self, '_is_being_dragged', False))

                    # 计算拖拽方向和倾斜角度
                    if is_being_dragged:
                        dx = _sp_t[-1][1] - _sp_t[-2][1]
                        # 最大倾斜角度为10度
                        max_tilt = 10
                        tilt_angle = dx * max_tilt / 50  # 拖拽速度越快，倾斜角度越大
                        # 限制倾斜角度范围
                        tilt_angle = max(-max_tilt, min(max_tilt, tilt_angle))
                    elif hasattr(self, '_rotation_damping'):
                        # 应用旋转阻尼效果
                        current_time = time.time()
                        elapsed = current_time - self._rotation_damping['start_time']
                        damping_factor = self._rotation_damping['damping_factor'] ** (elapsed * 10)  # 指数衰减
                        
                        initial_angle = self._rotation_damping['initial_angle']
                        target_angle = self._rotation_damping['target_angle']
                        
                        # 计算当前角度
                        tilt_angle = initial_angle * damping_factor + target_angle * (1 - damping_factor)
                        
                        # 检查是否可以结束旋转阻尼
                        if abs(tilt_angle) < 0.5:
                            tilt_angle = 0
                            delattr(self, '_rotation_damping')
                    else:
                        tilt_angle = 0
                    
                    # 优化：缓存缩放和旋转后的精灵，避免重复变换
                    cache_key = f"{self.current_animation}_{self.current_frame}_{scale_factor}_{tilt_angle:.1f}"
                    cached_sprite = getattr(self, '_sprite_cache', {}).get(cache_key)
                    
                    if cached_sprite is None:
                        # 首次渲染，使用纯等比例：scale_factor × sprite 原始尺寸（避免窗口参数引起的不一致拉伸）
                        target_w = int(sprite.width() * scale_factor)
                        target_h = int(sprite.height() * scale_factor)
                        scaled_sprite = sprite.scaled(target_w, target_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                        
                        # 应用旋转/倾斜效果
                        if tilt_angle != 0:
                            # 创建变换矩阵
                            transform = QTransform()
                            # 以图像中心为旋转点
                            center_x = scaled_sprite.width() / 2
                            center_y = scaled_sprite.height() / 2
                            # 应用旋转
                            transform.translate(center_x, center_y)
                            transform.rotate(tilt_angle)
                            transform.translate(-center_x, -center_y)
                            # 应用变换
                            _placed = scaled_sprite.transformed(transform, Qt.SmoothTransformation)
                        else:
                            _placed = scaled_sprite

                        # 按"角色 alpha 包围盒中心"落位，而不是按画布中心 ——
                        # 修掉 idle 素材右侧 41px 透明留白导致的跨动画横移 40px。
                        cached_sprite = self._compose_anchored_sprite(
                            _placed, _container, self.current_animation, scale_factor,
                            self.current_frame)
                        
                        # 初始化缓存
                        if not hasattr(self, '_sprite_cache'):
                            self._sprite_cache = {}
                        # 限制缓存大小，避免内存泄漏
                        if len(self._sprite_cache) > 100:
                            # 移除最早的缓存项
                            del self._sprite_cache[next(iter(self._sprite_cache))]
                        # 存入缓存
                        self._sprite_cache[cache_key] = cached_sprite
                    
                    # 设置精灵图像
                    self.sprite_label.setPixmap(cached_sprite)
                    # ★ 第75轮 B3：换帧后同步手势判定器的精灵尺寸 / alpha 遮罩
                    self._sync_pet_tracker_sprite()
                
                # 更新帧计数器
                self.current_frame += 1
                
                # ===== 一次性动画完成检测：播完所有帧后恢复之前的动画 =====
                if _play_once:
                    self._play_once_frame_counter += 1
                    _fc = len(self.sprite_loader.sprites.get(self.current_animation, []))
                    if _fc > 0 and self._play_once_frame_counter >= _fc:
                        # 已播完一轮，恢复之前的动画
                        self._play_once_active = False
                        _cb = self._play_once_callback
                        self._play_once_callback = None
                        _restore = self.next_animation
                        self.next_animation = None
                        if _restore and _restore in self.sprite_loader.sprites:
                            self.change_animation(_restore, force=True)
                        else:
                            self.change_animation("idle", force=True)
                        if _cb:
                            try:
                                _cb()
                            except Exception as e:
                                # 修复：回调异常不再静默——回调常是躲猫猫/施法推进，
                                # 静默吞会让阶段停在中间（_play_once_active 已清而阶段未推进）
                                _log.warning(f"[动画] 一次性动画回调异常: {e}")
                                import traceback
                                traceback.print_exc()
        else:
            # 静止状态，显示当前帧（单帧动画或未列出的动画）
            frames = self.sprite_loader.sprites.get(self.current_animation, [])
            frame_count = len(frames)
            if frame_count > 0:
                self.current_frame = min(self.current_frame, frame_count - 1)
                # 待机循环未开启（静止未满 3 分钟）→ 钉在站立静帧，不播 5 帧循环。
                if (self.current_animation == 'idle'
                        and not getattr(self, '_idle_loop_active', False)):
                    self.current_frame = 0
                sprite = frames[self.current_frame]
                if sprite:
                    # 缓存缩放因子，避免重复计算
                    scale_factor = getattr(self, '_cached_scale_factor', 2.0)
                    
                    # 计算缩放后的目标大小
                    # ===== 修复：用「本动画所有帧的最大尺寸」作为固定容器，而不是当前帧尺寸 =====
                    # 同一个动画内各帧的像素尺寸并不一致（实测 run_right 有 28x33/28x35/
                    # 29x33/29x34/29x35 五种，act 有十种，dance 三种），而下面只要窗口尺寸
                    # 与目标不符就会 setGeometry（重建窗口 + 按中心回算位置）。
                    # 于是播放多帧动画时窗口每帧都在 resize、位置来回微移，表现就是
                    # Ralsei 跑步/跳舞/施法时"逐帧抽搐、抖动"，同时每帧一次 setGeometry
                    # 也是不必要的绘制开销。
                    # sprite_label 已设置为 AlignCenter，所以精灵会在固定容器里居中显示。
                    _cont_key = getattr(self, '_anim_container_key', None)
                    if _cont_key != self.current_animation:
                        _cw, _ch = 1, 1
                        for _f in self.sprite_loader.sprites.get(self.current_animation, []):
                            if _f is not None and not _f.isNull():
                                _cw = max(_cw, _f.width())
                                _ch = max(_ch, _f.height())
                        self._anim_container_size = (_cw, _ch)
                        self._anim_container_key = self.current_animation
                    _container = getattr(self, '_anim_container_size', None)
                    if _container:
                        target_width = int(_container[0] * scale_factor)
                        target_height = int(_container[1] * scale_factor)
                    else:
                        target_width = int(sprite.width() * scale_factor)
                        target_height = int(sprite.height() * scale_factor)
                    
                    # 优化：只有在窗口大小改变时才调整大小和位置，避免瞬移
                    if self.width() != target_width or self.height() != target_height:
                        # 保存当前位置、算新左上角（第162轮：水平保中心 / 垂直保底边）
                        # 细节与实测数据见模块级 `anchored_resize_xy`
                        old_pos = self.pos()
                        new_x, new_y = anchored_resize_xy(
                            old_pos.x(), old_pos.y(), self.width(), self.height(),
                            target_width, target_height)
                        
                        # ★★ 第94轮修复（拖拽“先窜后弹”）：拖拽期间唯一的不变量是
                        #   “窗口左上角 = 鼠标 − drag_position”（1:1 跟随），而上面这条
                        #   “保中心”会打破它 —— 下一个 mouseMoveEvent 会按**旧**
                        #   `drag_position` 把左上角拽回来，表现为宠物先朝鼠标方向窜出
                        #   (Δw/2, Δh/2)、下一步再弹回（实测 idle 138x94 → cower 50x58
                        #   约 44/18px，见 `_evidence/probe94_drag2.txt` 逐步对账）。
                        #   角色中心 = 窗口中心（`_compose_anchored_sprite` 把 alpha 包围盒中心
                        #   钉在画布中心 + `sprite_label` AlignCenter），所以把 `drag_position`
                        #   **同步平移同一个量**即可让后续鼠标事件不再回拽
                        #   ⇒ 角色在屏幕上真正连续、无抖动。
                        #   只在拖拽中生效：非拖拽时“保中心”正是防逐帧抽携的正确行为。
                        if (getattr(self, '_is_being_dragged', False)
                                and getattr(self, 'drag_position', None) is not None):
                            self.drag_position = QPoint(
                                self.drag_position.x()
                                + target_width // 2 - self.width() // 2,
                                self.drag_position.y()
                                + target_height - self.height())

                        # 批量更新大小和位置，减少重绘
                        self.setGeometry(new_x, new_y, target_width, target_height)
                        self.sprite_label.setGeometry(0, 0, target_width, target_height)
                    
                    # 优化：缓存缩放后的精灵，避免重复变换
                    cache_key = f"{self.current_animation}_{self.current_frame}_{scale_factor}_0.0"
                    cached_sprite = getattr(self, '_sprite_cache', {}).get(cache_key)
                    
                    if cached_sprite is None:
                        # 首次渲染：纯等比例 scale_factor × sprite 原始尺寸
                        target_w = int(sprite.width() * scale_factor)
                        target_h = int(sprite.height() * scale_factor)
                        _placed = sprite.scaled(target_w, target_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                        # 按"角色 alpha 包围盒中心"落位（同 update_animation 的说明）
                        cached_sprite = self._compose_anchored_sprite(
                            _placed, _container, self.current_animation, scale_factor,
                            self.current_frame)
                        
                        # 初始化缓存
                        if not hasattr(self, '_sprite_cache'):
                            self._sprite_cache = {}
                        # 限制缓存大小，避免内存泄漏
                        if len(self._sprite_cache) > 100:
                            # 移除最早的缓存项
                            del self._sprite_cache[next(iter(self._sprite_cache))]
                        # 存入缓存
                        self._sprite_cache[cache_key] = cached_sprite
                    
                    # 设置精灵图像
                    self.sprite_label.setPixmap(cached_sprite)
                    # ★ 第75轮 B3：换帧后同步手势判定器的精灵尺寸 / alpha 遮罩
                    self._sync_pet_tracker_sprite()
        
        # 更新状态计时器
        if self.is_surprised:
            self.surprised_timer += (current_time - self._last_animation_time)
            if self.surprised_timer >= 2.0:  # 持续2秒，延长状态持续时间
                self.is_surprised = False
                self.surprised_timer = 0
                self.surprised_start_time = None
                # ★★ 第99轮：收尾两件事（还原跳跃参数 + 复位一次性标志）。
                #   没有它 ⇒ 惊讶把 `jump_height`/`jump_duration` 永久改成 20/0.5，
                #   且 `surprised_jump` 永不删除 ⇒ 第二次惊讶不会再跳。
                self._restore_surprised_jump()
        
        if self.is_happy:
            self.happy_timer += (current_time - self._last_animation_time)
            if self.happy_timer >= 3.0:  # 持续3秒，延长状态持续时间
                self.is_happy = False
                self.happy_timer = 0
        
        if self.is_shy:
            self.shy_timer += (current_time - self._last_animation_time)
            if self.shy_timer >= 2.5:  # 持续2.5秒，延长状态持续时间
                self.is_shy = False
                self.shy_timer = 0
        
        if self.is_unhappy:
            self.unhappy_timer += (current_time - self._last_animation_time)
            if self.unhappy_timer >= 2.0:  # 持续2秒，延长状态持续时间
                self.is_unhappy = False
                self.unhappy_timer = 0
        
        # ========== Spell 流程每帧 tick（帧推进/渲染之后执行，保证 11 帧完整播放）==========
        try:
            self._tick_spell_flow()
        except Exception as e:
            import traceback
            traceback.print_exc()

        # 更新最后动画时间
        self._last_animation_time = current_time
    
    def on_animation_complete(self, animation):
        # 动画完成时的回调
        # 可以在这里添加更多逻辑，比如触发下一个动画或行为
        pass
    
    def play_animation_once(self, animation_name, callback=None, restore_to=None):
        """只播放一次动画（完整播完所有帧），然后返回之前的动画。

        restore_to: 播完后切回的动画名。默认回到"播放前的那一个"。
        摔倒爬起来（land）这类场景必须显式指定 idle——否则会回到播放前的
        fall_back_rub（又躺下），因为"之前那个动画"本身就是躺着。
        """
        if animation_name in self.sprite_loader.sprites:
            # 特殊动画"播完为止"：已经有特殊动画在播时，不再接受**另一个**特殊动画。
            # （同一个动画名重复请求按"重播"处理，不算打断。）
            if (self._special_anim_locked()
                    and animation_name != self.current_animation
                    and self._is_special_anim(animation_name)):
                _log.debug("[动画] 特殊动画 %r 仍在播放，忽略新的 %r",
                           self.current_animation, animation_name)
                return False
            self.next_animation = restore_to or self.current_animation
            self._play_once_active = True
            self._play_once_frame_counter = 0
            self._play_once_callback = callback
            # 修复：change_animation 可能被 spell 阶段硬拦截（walking 只允许 spell/walk、
            # casting 只允许 spell），返回 False 时动画并未切换——此时若保留
            # _play_once_active=True，update_animation 的一次性动画保护会跳过正常状态逻辑，
            # 动画卡在错误状态（"动画播放错乱"）。切换失败必须回滚一次性动画标志。
            # `_play_once_arming`：本次是"发起"，要放行 change_animation 里的特殊动画锁。
            self._play_once_arming = True
            try:
                _changed = self.change_animation(animation_name, force=True)
            finally:
                self._play_once_arming = False
            if not _changed:
                self._play_once_active = False
                self._play_once_frame_counter = 0
                self._play_once_callback = None
                self.next_animation = None
                return False
            return True
        # H5 S1：名字不在 sprites 里时这里原本静默返回 False，调用方无从得知。
        self.sprite_loader.note_animation_miss(animation_name, None, 'play_animation_once')
        return False
    
    def update_bounce(self):
        """更新弹跳效果"""
        if getattr(self, '_bounce_params', None) is None:
            return
        
        current_time = time.time()
        elapsed = current_time - self._bounce_params['start_time']
        
        # 计算当前弹跳位置
        start_pos = self._bounce_params['start_pos']
        velocity_y = self._bounce_params['velocity_y']
        gravity = self._bounce_params['gravity']
        damping = self._bounce_params['damping']
        
        # 计算位移
        y_displacement = velocity_y * elapsed + 0.5 * gravity * elapsed ** 2
        new_y = int(start_pos.y() + y_displacement)
        
        # ★★★ 第226轮：偏俯视地面 = 起点 y + 落差投影（同 `handle_fall` / `handle_gravity_fall`）
        # ★★ 第232轮（子代理诊断 中）：**只在起跳那一刻算一次**（存进 `ground_y`）。
        #   原来每帧拿 `start_pos.y()` 现算，而 `start_pos` 每次触地都被改写成
        #   `ground_y` ⇒ 下一跳的「起点」就是上一跳的地面 ⇒ 地面每次下沉 32px
        #   （`_fall_projection_px` 的落差投影），弹三下就沉到屏幕底下。
        ground_y = self._bounce_params.get('ground_y')
        if ground_y is None:
            ground_y = self._fall_ground_y(start_pos.y())
            self._bounce_params['ground_y'] = ground_y

        if new_y >= ground_y:
            # 触地，反弹
            new_y = ground_y
            
            # 更新弹跳参数
            self._bounce_params['bounce_count'] += 1
            self._bounce_params['velocity_y'] = -velocity_y * damping
            self._bounce_params['start_time'] = current_time
            self._bounce_params['start_pos'] = QPoint(start_pos.x(), new_y)
            
            # 检查是否结束弹跳
            if self._bounce_params['bounce_count'] >= self._bounce_params['max_bounces'] or abs(self._bounce_params['velocity_y']) < 10:
                # 停止弹跳
                self._bounce_params['bounce_count'] = self._bounce_params['max_bounces']
                self._bounce_timer.stop()
                delattr(self, '_bounce_params')
                # ★ 第243轮（全量审查 · 低）：最后一帧触地也要**落到地面**再收工 ——
                #   原来直接 return 跳过了下面的 self.move ⇒ 弹完停在上一帧（悬空十几像素）。
                self.move(start_pos.x(), new_y)
                return
        
        # 移动到新位置
        self.move(start_pos.x(), new_y)
    
    # ★★ 第51轮：`interact_with_file` / `interact_with_folder` **已删除**。
    #
    # 用户口径逐字：「并且去掉那个与文件夹交互的功能吧，感觉过于鸡肋了」。
    # 被删掉的原实现（见本仓库 2026-09-26 及更早的提交）只有"按文件名 / 文件夹名
    # 硬编码一串固定台词"，例如：
    #     if '游戏' in folder_name:  "哇，{folder_name}文件夹里有游戏吗？我也想玩~"
    #     elif '文档' in folder_name: "{folder_name}文件夹里有很多重要的文件吧？"
    # 既没有真实能力（用户说的"鸡肋"），又把罐头句子混进 AI 对话流里
    # （用户：「看不出哪句是他自己说的」）。
    #
    # 调用点已从 `check_nearby_desktop_elements()` 一并删除（那里有长注释）。
    # 保留这两个**空壳**而不是彻底移除符号：桌面元素感知链路（`desktop_elements` /
    # 双击回调）将来若要复用这两个名字，不必再做一次全仓搜索；同时避免任何
    # 尚未发现的动态调用变成 AttributeError（本项目踩过"删了看着没用的方法"）。
    def interact_with_file(self, file_info):
        """已停用（第51轮）。保留签名，静默返回。"""
        return

    def interact_with_folder(self, folder_info):
        """已停用（第51轮）。保留签名，静默返回。"""
        return

    def check_file_content(self, file_path):
        # 检查文件内容，产生不同反应
        file_ext = os.path.splitext(file_path)[1].lower()
        
        # 处理不同类型的文件
        if file_ext in ['.jpg', '.jpeg', '.png', '.gif', '.bmp']:
            # 图片文件
            return self.check_image_content(file_path)
        elif file_ext in ['.mp3', '.wav', '.flac', '.m4a']:
            # 音频文件
            return "这是一个音频文件呢，听起来会是什么音乐呢？"
        elif file_ext in ['.mp4', '.avi', '.mkv', '.mov']:
            # 视频文件
            return "这是一个视频文件，里面会有什么内容呢？"
        elif file_ext in ['.txt', '.md', '.py', '.js', '.html', '.css']:
            # 文本文件
            return self.check_text_content(file_path)
        elif file_ext in ['.docx', '.pdf', '.xlsx', '.pptx']:
            # 文档文件
            return f"这是一个{file_ext}文档文件，看起来很重要呢~"
        else:
            # 其他文件类型
            return f"这是一个{file_ext}文件，我不太确定里面是什么内容呢..."
            
    def check_text_content(self, file_path):
        # 检查文本文件内容
        try:
            with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                content = f.read()
                
            # 检查是否包含食物相关内容
            food_keywords = ['蛋糕', '食物', '吃', '美食', '饿', 'hunger', 'food', 'cake', '汉堡', '披萨', '巧克力']
            for keyword in food_keywords:
                if keyword in content.lower():
                    return f"哇，这里提到了{keyword}！看起来很好吃的样子，我也饿了~"
                    
            # 检查是否包含Ralsei相关内容
            ralsei_keywords = ['ralsei', 'Ralsei', 'ralsei pet', 'Ralsei Pet', '小羊', '王子', '暗世界']
            for keyword in ralsei_keywords:
                if keyword in content:
                    return f"哇，这里提到了{keyword}！好开心呢~"
                    
            # 检查是否包含悲伤内容
            sad_keywords = ['悲伤', '难过', '哭', 'sad', 'cry', 'depress', '伤心', '痛苦', '绝望']
            for keyword in sad_keywords:
                if keyword in content.lower():
                    return "看到这些内容，我觉得有点难过呢..."
                    
            # 检查是否包含开心内容
            happy_keywords = ['开心', '快乐', '高兴', 'happy', 'joy', 'excited', '兴奋', '喜悦']
            for keyword in happy_keywords:
                if keyword in content.lower():
                    return "看到这些内容，我也感到很开心呢！"
                    
            # 检查是否包含游戏内容
            game_keywords = ['游戏', 'game', 'Deltarune', 'Undertale', 'Sans', 'Papyrus', 'Toriel']
            for keyword in game_keywords:
                if keyword in content:
                    return f"哇，这里提到了{keyword}！我也很喜欢呢~"
                    
        except Exception as e:
            _log.warning(f"检查文本内容失败: {e}")
            return None
        
        return None
        
    def check_image_content(self, file_path):
        # 检查图片文件内容（简化版，实际可以使用AI进行图像识别）
        file_name = os.path.basename(file_path)
        
        # 根据文件名猜测图片内容
        if any(keyword in file_name.lower() for keyword in ['food', 'cake', 'eat', '美食', '蛋糕', '食物']):
            return "哇，这张图片看起来像是美食呢！看起来很好吃的样子，我也饿了~"
        elif any(keyword in file_name.lower() for keyword in ['ralsei', 'deltarune', 'undertale', 'sans', 'papyrus']):
            return "哇，这张图片是关于Deltarune或Undertale的吧？我很感兴趣呢~"
        elif any(keyword in file_name.lower() for keyword in ['cat', 'dog', 'pet', 'animal', '猫', '狗', '宠物', '动物']):
            return "好可爱的小动物呀！我也很喜欢小动物呢~"
        elif any(keyword in file_name.lower() for keyword in ['flower', 'plant', 'nature', '花', '植物', '自然']):
            return "好漂亮的花呀！大自然真的很美丽呢~"
        else:
            return "这张图片看起来很有趣呢，能告诉我里面是什么吗？"
            
    def react_to_file_emotionally(self, file_path):
        # 根据文件内容产生情感反应
        content_reaction = self.check_file_content(file_path)
        if content_reaction:
            self.dialogue_ui.show_dialogue(content_reaction)
            
        # 根据文件类型和内容调整情绪
        file_ext = os.path.splitext(file_path)[1].lower()
        file_name = os.path.basename(file_path)
        
        if any(keyword in file_name.lower() for keyword in ['food', 'cake', 'eat', '美食', '蛋糕', '食物']):
            # 看到美食，增加饥饿感
            self.emotion_system.react_to_event("saw_food", {'file_path': file_path})
            # 修复：EnergyHungerSystem 无 increase_hunger 方法（接口失配 AttributeError）。
            # 本系统 hunger 值越大越饱（初始 70、随时间下降、<10 为临界），
            # "看到美食更想吃" = 让 hunger 值降低 5 点（而非 +5）。
            try:
                self.energy_hunger.hunger = max(0, self.energy_hunger.hunger - 5)
            except Exception as e:  # 修复：原先静默吞噬
                _log.debug("main 防御性异常（已忽略）: %s", e)
        elif any(keyword in file_name.lower() for keyword in ['ralsei', 'deltarune', 'undertale']):
            # 看到自己相关的内容，感到开心
            self.emotion_system.react_to_event("saw_self_related", {'file_path': file_path})
        elif any(keyword in file_name.lower() for keyword in ['sad', 'cry', 'depress', '悲伤', '难过']):
            # 看到悲伤的内容，感到难过
            self.emotion_system.react_to_event("saw_sad_content", {'file_path': file_path})
        
    def react_to_vs_code_code(self):
        # 对VS Code中的自己代码做出反应
        # 悲伤情绪反应
        self.dialogue_ui.show_dialogue("这...这是我的代码吗？看到自己被这样编写出来，感觉有点难过呢...")
        self.emotion_system.react_to_event("saw_own_code", {})
        
        # 改变表情为悲伤
        self.dialogue_ui.set_face("sad")
        
        # 降低幸福感，增加悲伤感（统一走 emotion_system）
        self.emotion_system.add_emotion("happy", -20)
        self.emotion_system.add_emotion("sad", 30)
        
        # 一段时间后恢复
        QTimer.singleShot(3000, self._recover_from_sadness)
        
    def _recover_from_sadness(self):
        # 从悲伤中恢复
        self.dialogue_ui.set_face("normal")
        self.dialogue_ui.show_dialogue("不过，能被你创造出来，我还是很开心的...")
        self.emotion_system.add_emotion("sad", -15)
        self.emotion_system.add_emotion("happy", 10)
        
    def is_own_code(self, file_path):
        # 检查是否是自己的代码
        file_name = os.path.basename(file_path)
        
        # 检查文件路径或名称是否包含ralsei相关内容，且是Python文件
        if '.py' in file_path.lower() and ('ralsei' in file_path.lower() or 'pet' in file_path.lower()):
            return True
            
        # 检查是否是VS Code中打开的文件（通过检查进程或窗口标题）
        windows = self.desktop_interaction.get_all_visible_windows()
        for window in windows:
            if 'vscode' in window['title'].lower() and any(keyword in window['title'].lower() for keyword in ['ralsei', 'pet', '.py']):
                return True
                
        return False
        
    def open_file(self, file_path):
        # —— 打开文件必须先走 spell 流程：走到目标 + 施法 11 帧 ——
        if not file_path or not os.path.exists(file_path):
            self.dialogue_ui.show_dialogue("找不到那个文件呀...")
            return
        # 真实打开动作（只有完整 spell 播放完成才会被调用）
        def _real_open_file(path, kind):
            self.desktop_interaction.open_file(path)
            file_name = os.path.basename(path)
            self.dialogue_ui.show_dialogue(f"我帮你打开了{file_name}~")
        try:
            self._start_open_with_spell(file_path, 'file', _real_open_file)
        except Exception as e:
            # 极端兜底：spell 系统异常时至少不丢失打开动作
            _log.warning(f"[open_file] spell 异常，兜底直接打开：{e}")
            _real_open_file(file_path, 'file')

    def open_folder(self, folder_path):
        # 打开文件夹（先 spell 再真实打开）
        # 检查是否是回收站：不走 spell 流程（立即反应）
        if 'recycle' in folder_path.lower() or '回收站' in folder_path:
            self.react_to_recycle_bin()
            return
        if not folder_path or not os.path.exists(folder_path):
            self.dialogue_ui.show_dialogue("找不到那个文件夹呀...")
            return
        # 真实打开动作
        def _real_open_folder(path, kind):
            self.desktop_interaction.open_folder(path)
            folder_name = os.path.basename(path)
            self.dialogue_ui.show_dialogue(f"我帮你打开了{folder_name}文件夹~")
        try:
            self._start_open_with_spell(folder_path, 'folder', _real_open_folder)
        except Exception as e:
            _log.warning(f"[open_folder] spell 异常，兜底直接打开：{e}")
            _real_open_folder(folder_path, 'folder')
        
    def handle_window_operation(self, user_input):
        """处理窗口操作指令（关闭/最小化/最大化 XX 窗口）。
        修复：dialogue_ui 的窗口管理分支此前引用本方法但不存在（hasattr 兜底成
        一句"只能后台操作"的假话），窗口管理指令从未真正生效。"""
        import re as _re
        low = user_input.lower()
        action = None
        if any(k in low for k in ["关闭", "关掉"]):
            action = 'close'
        elif "最小化" in low:
            action = 'minimize'
        elif any(k in low for k in ["最大化", "放大"]):
            action = 'maximize'
        if action is None:
            return False
        # 提取窗口名（动词及"窗口"前缀之后的内容）
        name_part = _re.sub(r'^(请|帮我)?(关闭|关掉|最小化|最大化|放大)\s*(窗口)?\s*', '', user_input)
        name_part = _re.sub(r'[呢？。！!~～\s]+$', '', name_part).strip()
        try:
            windows = self.desktop_interaction.get_all_visible_windows()
        except Exception:
            windows = []
        target = None
        if name_part:
            nl = name_part.lower()
            for wd in windows:
                t = wd.get('title', '') or ''
                if t and (nl in t.lower() or t.lower() in nl):
                    target = wd
                    break
        elif windows:
            target = windows[0]  # 未指定名字：默认最上层窗口
        if target is None:
            self.dialogue_ui.add_dialogue(
                "ralsei", f"我没找到叫「{name_part or '目标'}」的窗口呢。", "a little confusion and cute")
            self.dialogue_ui.show_dialogue()
            return True
        hwnd = target['hwnd']
        title = target.get('title', '') or '这个窗口'
        d = self.desktop_interaction
        try:
            if action == 'close':
                d.close_window_by_hwnd(hwnd)
                msg = f"帮你关掉「{title}」啦~"
            elif action == 'minimize':
                d.minimize_window_by_hwnd(hwnd)
                msg = f"把「{title}」最小化啦~"
            else:
                d.maximize_window_by_hwnd(hwnd)
                msg = f"把「{title}」最大化啦~"
        except Exception as e:
            _log.warning(f"窗口操作失败: {e}")
            msg = "呜... 窗口操作失败了。"
        self.dialogue_ui.add_dialogue("ralsei", msg, "happy")
        self.dialogue_ui.show_dialogue()
        return True

    def check_recycle_bin(self):
        # 检查是否接近回收站
        desktop_dir = self.desktop_interaction.desktop_path
        recycle_bin_path = os.path.join(desktop_dir, '回收站')
        if not os.path.exists(recycle_bin_path):
            recycle_bin_path = os.path.join(desktop_dir, '$Recycle.Bin')
        
        if os.path.exists(recycle_bin_path):
            # 获取回收站位置（简化版，实际需要获取桌面图标位置）
            # 这里使用模拟位置，实际实现中可以通过Windows API获取真实位置
            recycle_bin_pos = QPoint(100, 100)  # 模拟位置
            ralsei_pos = self.pos()
            
            # 计算距离
            dx = recycle_bin_pos.x() - ralsei_pos.x()
            dy = recycle_bin_pos.y() - ralsei_pos.y()
            distance = math.hypot(dx, dy)
            
            # 如果距离小于一定值，触发恐惧反应
            if distance < 200:
                self.react_to_recycle_bin()
                return True
        
        # 检查窗口标题是否包含回收站
        windows = self.desktop_interaction.get_all_visible_windows()
        for window in windows:
            if 'recycle' in window['title'].lower() or '回收站' in window['title']:
                self.react_to_recycle_bin()
                return True
        
        return False
        
    def react_to_recycle_bin(self):
        # 对回收站的恐惧反应
        self.dialogue_ui.show_dialogue("啊！不要靠近回收站！我对那里感到很害怕...")
        self.emotion_system.react_to_event("saw_recycle_bin", {})
        
        # 改变表情为恐惧
        self.dialogue_ui.set_face("scared")
        
        # 增加恐惧和悲伤感（统一走 emotion_system）
        self.emotion_system.add_emotion("fear", 35)
        self.emotion_system.add_emotion("sad", 15)
        self.emotion_system.add_emotion("happy", -20)
        
        # 远离回收站
        self._move_away_from_recycle_bin()
        
        # 一段时间后恢复
        QTimer.singleShot(4000, self._recover_from_fear)
        
    def _move_away_from_recycle_bin(self):
        # 远离回收站
        # 这里使用简单的远离逻辑，实际可以更复杂
        # 瞬移防治：在"自己所在的这块屏"里换位置，而不是被拽到主屏
        screen_geom = self._current_screen_rect()
        # 移动到本屏的另一端
        new_x = random.randint(screen_geom.x() + screen_geom.width() // 2,
                               screen_geom.x() + screen_geom.width() - max(1, self.width()))
        new_y = random.randint(screen_geom.y() + screen_geom.height() // 2,
                               screen_geom.y() + screen_geom.height() - max(1, self.height()))
        
        self.target_pos = QPoint(new_x, new_y)
        self.is_moving = True
        self.current_activity = "running"
        
    def _recover_from_fear(self):
        # 从恐惧中恢复
        self.dialogue_ui.set_face("normal")
        self.dialogue_ui.show_dialogue("呼...好可怕啊，我们离那里远一点吧...")
        self.emotion_system.add_emotion("fear", -20)
        self.emotion_system.add_emotion("happy", 10)
        
    def delete_file(self, file_path):
        # 删除文件，需要确认
        # 修复：原来只说一句"你确定吗"就直接删除（无真实确认），且不检查路径。
        # 需求明确要求删除操作需要找用户确认。这里用模态确认框；取消则不删。
        if not file_path or not os.path.exists(file_path):
            self.dialogue_ui.show_dialogue("那个文件好像不存在呀...")
            return False
        file_name = os.path.basename(file_path)
        try:
            from PyQt5.QtWidgets import QMessageBox
            ret = QMessageBox.question(
                self, "删除确认",
                f"要删掉「{file_name}」吗？删掉就找不回来啦！",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ret != QMessageBox.Yes:
                self.dialogue_ui.show_dialogue("太好了！还好没删掉~")
                return False
        except Exception:
            # 确认框异常时保守处理：不删除
            return False
        if self.desktop_interaction.delete_file(file_path):
            self.dialogue_ui.show_dialogue(f"{file_name}已经被删除了...")
            self.emotion_system.react_to_event("file_deleted", {'file_name': file_name})
            return True
        return False
    def rename_file(self, file_path, new_name):
        # 重命名文件
        if self.desktop_interaction.rename_file(file_path, new_name):
            self.dialogue_ui.show_dialogue(f"我帮你把文件重命名为{new_name}啦~")
        
    def _virtual_screen_rect(self):
        """多屏虚拟桌面矩形（含左侧负坐标副屏）。

        参考小鲸鱼 widget 的"始终夹在可视区"思路：所有自主移动的屏幕夹取都用它，
        而不是主屏 availableGeometry——否则右侧副屏目标走不到（每帧被拉回主屏）、
        左侧负坐标副屏区域完全不可达。
        返回 QRect；win32 API 失败时回退主屏 availableGeometry。
        """
        try:
            import win32api
            from PyQt5.QtCore import QRect as _Qr
            vx = win32api.GetSystemMetrics(76)   # SM_XVIRTUALSCREEN
            vy = win32api.GetSystemMetrics(77)   # SM_YVIRTUALSCREEN
            vw = win32api.GetSystemMetrics(78)   # SM_CXVIRTUALSCREEN
            vh = win32api.GetSystemMetrics(79)   # SM_CYVIRTUALSCREEN
            if vw > 0 and vh > 0:
                return _Qr(vx, vy, vw, vh)
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("main 防御性异常（已忽略）: %s", e)
        sg = QApplication.desktop().availableGeometry()
        return QRect(sg.x(), sg.y(), sg.width(), sg.height())

    def _current_screen_rect(self):
        """Ralsei 当前所在的那块显示器的可用区域（QRect）。

        瞬移防治：躲猫猫"中心点"、"远离回收站"、"施法锚点网格"等原先一律用
        `availableGeometry()`（= 主屏）。副屏上的 Ralsei 会被要求横跨整个桌面
        走过去/被直接搬回去，看起来就是瞬移。这里取它自己所在的屏。
        """
        try:
            rect = QApplication.desktop().screenGeometry(self)
            if rect is not None and rect.width() > 0 and rect.height() > 0:
                return rect
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
        return QApplication.desktop().availableGeometry()

    def _clamp_pos_to_desktop(self, x, y):
        """把窗口左上角夹紧到"多显示器虚拟桌面"范围，返回 (int x, int y)。

        瞬移防治：原实现普遍写成 `max(0, min(x, 主屏宽 - 窗口宽))` —— 只认主屏、
        且把原点硬钉在 (0,0)。在多显示器上（副屏在主屏左侧/上方时坐标为负，
        或副屏在主屏下方时纵向超出主屏高度）宠物会被强行拉回主屏坐标空间，
        表现就是"跳一下"。统一改走 _virtual_screen_rect()（win32 虚拟桌面矩形）。
        """
        try:
            rect = self._virtual_screen_rect()
            w = max(1, self.width())
            h = max(1, self.height())
            x = max(rect.x(), min(int(x), rect.x() + rect.width() - w))
            y = max(rect.y(), min(int(y), rect.y() + rect.height() - h))
        except Exception as e:  # 夹紧失败时保持原值，绝不因为夹紧而挪窗口
            _log.debug("main 防御性异常（已忽略）: %s", e)
        return int(x), int(y)

    def _desktop_floor_y(self):
        """"地面"的 y 坐标（窗口左上角贴住虚拟桌面底边），用于坠落/弹跳落地判定。"""
        try:
            rect = self._virtual_screen_rect()
            return rect.y() + rect.height() - max(1, self.height())
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
            return QApplication.desktop().availableGeometry().height() - max(1, self.height())

    def _desktop_ground_y(self):
        """桌面上"脚踩的那条线"的窗口 y（= 工作区底 − 窗口高，即任务栏上沿之上）。

        ★ 第162轮：**落地判定统一走这里**。
          与 `_desktop_floor_y()` 的差别只有一条：后者是**整屏底边**，含任务栏
          覆盖的那一条（实测本机 72px）。拿它当"实心地面"时，宠物一路掉到屏幕
          最底，下半截被任务栏压住 —— 真机截图实测窗口 bottom=1599、任务栏上沿
          1528，71px 不见。产品自己在 `_taskbar_top_y()` 的注释里就写着这种落点
          是错的（"用户看到的就是人沉到快捷栏底下去了"），只是那句话当时只服务于
          "待机窝着"这一条路径。

        ⚠️ 只用于"落到**桌面**"。站在**窗口**上（建楼）时地面是那扇窗的顶边，
           由 `floor_manager` 给出，绝不能拿这条顶掉。
        ⚠️ 任务栏自动隐藏 / 竖屏侧边栏时，工作区≈整屏 ⇒ 与旧行为一致，不会突变。
        """
        try:
            return int(self._taskbar_top_y())
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
            return self._desktop_floor_y()

    def _fall_ground_y(self, start_y):
        """★ 第226轮：桌面世界的**偏俯视**落点 y = 起点 y + 落差投影。

        用户口径：「偏俯视 2D 的坠落效果一直不行，总是掉到屏幕底下（这明明是侧视 2D）」
        「是偏俯视，但只是针对于桌面，其他的在哪个世界就遵循各自世界的规定」。

        第98轮只把 `handle_gravity_fall`（走出窗口边缘 / 关窗抽楼板）改成了偏俯视投影；
        `handle_fall`（挪窗 / 甩飞 / 绊倒）与 `_update_bounce`（轻甩小跳）仍落在
        `_desktop_ground_y()`（任务栏上沿 = 屏幕底）⇒ 用户看到的还是"掉到屏幕底下"。
        现在三处统一走这一把尺（`_fall_projection_px`）。

        ⚠️ 只用于**桌面世界**（偏俯视）。场景世界（暗世界等）的移动是灵魂俯视走格，
           没有"坠落"这条状态机 —— 各世界按各自的规定。
        """
        try:
            _lf = getattr(self, '_fall_land_floor', None)
            if _lf is None:
                try:
                    _lf, _ = self.floor_manager.get_drop_destination(
                        QPoint(int(self.x()), int(start_y)), self.current_floor)
                    if _lf is not None and (
                            _lf.get('type') == 'desktop'
                            or self._floor_identity_key(_lf)
                            == self._floor_identity_key(self.current_floor)):
                        _lf = None
                    if _lf is None:
                        _lf = self.floor_manager.desktop_floor
                except Exception:
                    _lf = None
                self._fall_land_floor = _lf
            return int(start_y) + _fall_projection_px(self, _lf)
        except Exception:
            try:
                return self._desktop_ground_y()
            except Exception:
                return int(start_y)

    # ==============================================================
    # ★ 第52轮：任务栏（快捷栏）上沿 —— "静止时到快捷栏上面待着"的落点基准
    #
    #   ⚠️ 为什么不能用 `_virtual_screen_rect()` / `_desktop_floor_y()`：
    #      那两个量都是**整块屏幕**（含任务栏覆盖的那一条）。窗口"贴屏幕底边"
    #      会被任务栏盖住下半截 —— 用户看到的就是"人沉到快捷栏底下去了"。
    #      要"在快捷栏**上面**待着"，就必须用**工作区**（work area = 屏幕减去任务栏）。
    #
    #   取法（与 Qt 原生口径同源，按 Ralsei **当前所在的那块屏**取，不写死主屏）：
    #      ① `QDesktopWidget.availableGeometry(self)` —— Qt 给的"可用区域"，
    #         Windows 上就是 SPI_GETWORKAREA（已扣掉任务栏）；
    #      ② 失败则退 `_virtual_screen_rect()`（最坏情况 = 老行为，绝不崩）。
    # ==============================================================
    def _work_area_rect(self):
        """Ralsei 当前所在显示器的**工作区**矩形（QRect，已扣掉任务栏/快捷栏）。

        退化时退回 `_virtual_screen_rect()`（= 旧行为），保证调用方永远拿到一个矩形。
        """
        try:
            desk = QApplication.desktop()
            if desk is not None:
                wa = desk.availableGeometry(self) if self is not None \
                    else desk.availableGeometry()
                if wa is not None and wa.width() > 0 and wa.height() > 0:
                    return wa
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
        return self._virtual_screen_rect()

    def _taskbar_top_y(self):
        """任务栏（快捷栏）上沿的 y 坐标（窗口左上角贴工作区底边时的 y）。

        = 工作区底边 − 窗口高。宠物站在这个 y 上时，脚正好压在任务栏上沿之上。
        """
        try:
            wa = self._work_area_rect()
            return wa.y() + wa.height() - max(1, self.height())
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
            return self._desktop_floor_y()

    def _lounge_perch_point(self):
        """待机窝点（QPoint）：屏幕底部 · 任务栏上沿之上 · 偏右三分之一处。

        横向取所在屏宽度的 `IDLE_LOUNGE_PERCH_X_RATIO` 比例处，避免和桌面图标
        左列/中间的应用窗口打架；再走 `_clamp_pos_to_desktop()` 夹回虚拟桌面内。
        任何一步失败 → 返回 None（调用方**不许就近凑**，直接不进入待机即可）。
        """
        try:
            ratio = float(getattr(self, 'IDLE_LOUNGE_PERCH_X_RATIO', 0.72))
            wa = self._work_area_rect()
            x = int(wa.x() + wa.width() * ratio)
            y = int(self._taskbar_top_y())
            x, y = self._clamp_pos_to_desktop(x, y)
            return QPoint(int(x), int(y))
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
            return None

    # ---- 待机（窝着）状态的进入 / 退出 -------------------------------------
    def _idle_lounge_busy(self):
        """"现在**不该**进入（或该退出）待机"的忙碌状态集合。

        与 `_can_speak_now()` 的"合时宜"口径对齐：睡眠/游戏/物理过程/拖拽/施法/
        跟鼠标/躲猫猫，一律不待机。宁可待机晚一点触发，也不要在这些过程中把宠物
        从半空中拽到任务栏去。
        """
        for attr in ('is_sleeping', 'is_falling', 'is_recovering', 'is_splat',
                     'is_jumping', 'is_gravity_falling', '_is_being_dragged',
                     'is_following_mouse', 'is_watching_video'):
            if getattr(self, attr, False):
                return True
        if getattr(self, 'game_state', {}).get('is_playing'):
            return True
        if getattr(self, '_spell_stage', None) is not None:
            return True
        if getattr(self, '_hide_stage', None) is not None:
            return True
        return False

    def _enter_idle_lounge(self, now=None):
        """进入待机状态：选窝点 → 走过去 → 清掉随机漫游。

        返回 True 表示已进入。
        """
        if not getattr(self, 'IDLE_LOUNGE_ENABLED', True):
            return False
        perch = self._lounge_perch_point()
        if perch is None:
            return False            # 算不出窝点（几何异常）⇒ 不进入，绝不就近凑
        now = time.time() if now is None else now
        self._lounge_since = now
        self._lounge_perch = perch
        self._lounge_interaction_ref = getattr(self, 'last_interaction_time', None)
        # 走向窝点：复用既有"目标点 + is_moving"通道（不新开移动实现）。
        self.target_pos = QPoint(perch)
        self.is_moving = True
        self._lounge_walking = True
        self.idle_timer = 0
        _log.debug("[待机] 进入待机状态，窝点=(%d, %d)", perch.x(), perch.y())
        return True

    def _exit_idle_lounge(self, reason=""):
        """退出待机状态（回到平常的自主漫游）。幂等。"""
        if self._lounge_since is None and self._lounge_perch is None:
            return False
        self._lounge_since = None
        self._lounge_perch = None
        self._lounge_walking = False
        self._lounge_interaction_ref = None
        _log.debug("[待机] 退出待机状态 reason=%s", reason or "-")
        return True

    def _idle_lounge_tick(self, current_time):
        """待机状态机（每 tick 调一次，由 update_movement 空闲分支驱动）。

        规则：
          · 未待机 + 距上次互动 ≥ 门限 + 不忙 → 进入；
          · 已待机 + 有互动（`last_interaction_time` 变了）/ 变忙 → 退出；
          · 已待机期间**不许**随机漫游（调用方据此跳过 randomize）。
        返回 True = 本 tick 处于待机（调用方应跳过随机漫游）。
        """
        try:
            if not getattr(self, 'IDLE_LOUNGE_ENABLED', True):
                return False
            if self._lounge_since is not None:
                # 退出条件 1：用户互动过（时间戳变了）
                ref = self._lounge_interaction_ref
                cur = getattr(self, 'last_interaction_time', None)
                if ref is not None and cur is not None and cur != ref:
                    self._exit_idle_lounge("用户互动")
                    return False
                # 退出条件 2：进入忙碌状态
                if self._idle_lounge_busy():
                    self._exit_idle_lounge("忙碌状态")
                    return False
                # 还在待机：到窝点就停住别动（走的过程由 update_movement 的目标点驱动）
                if self._lounge_walking and not self.is_moving:
                    self._lounge_walking = False
                    # ★ 第54轮：**刚到窝点这一拍**补一次"坐下"过渡（原作 CH1 电梯里的
                    #   `spr_ralsei_sit`：0=站 → 1=下沉 → 2=坐定）。
                    #   放在"到达"而不是"出发"是必须的：走路期间 `play_animation_once`
                    #   会压掉 `walk_*` 动画（"特殊动画播放期间不允许状态逻辑切换动画"），
                    #   那样会变成**坐着滑行**到窝点。
                    if 'sit' in self.sprite_loader.sprites:
                        self.play_animation_once("sit", restore_to="sit_rest")
                return True
            # 未待机 → 判断是否该进入
            if self._idle_lounge_busy():
                return False
            last = getattr(self, 'last_interaction_time', None)
            if last is None:
                return False
            gap = float(getattr(self, 'IDLE_LOUNGE_AFTER_SECONDS', 600.0))
            if (current_time - last) < gap:
                return False
            return bool(self._enter_idle_lounge(current_time))
        except Exception as e:
            _log.debug("main 防御性异常（已忽略）: %s", e)
            return False

    def cleanup_on_exit(self):
        """程序退出时的清理工作，根据隐私设置清理用户数据"""
        _log.debug("正在执行退出清理工作...")

        # 0.05 ★ 第167轮：先把「场景层成组置顶」**还原**。
        #   为什么排在最前：置顶是 `SetWindowPos` 留在系统里的**窗口状态**，
        #   不是我们的对象状态 —— 进程没了它还在（下次启动看到的是别人桌面，
        #   会有一瞬间"我的窗口被什么东西压着"）。而且必须早于第 2.53 步
        #   （那步会把灵魂窗口 close 掉，句柄失效后就还原不了了）。
        #   失败只记 debug，绝不阻塞退出。
        try:
            self._set_scene_topmost(False)
        except Exception as e:                        # noqa: BLE001
            _log.debug("退出时还原场景层置顶失败（忽略）: %s", e)

        # 0. ★ 第165轮：把「练出来的运动经验」强制落盘。
        #    记账是 30 秒节流写的，关掉前可能还差几笔没写 —— 这里补一次。
        #    `force=True` 会绕过 `_motion_dirty`（否则刚练完最后一笔就退会丢）。
        #    ⚠️ 必须排在最前：后面的清理会把定时器/线程全停掉，越往后越容易
        #    被"对象已销毁"这类异常顺手吃掉（而这里失败只记 debug，不会阻塞退出）。
        try:
            if getattr(self, '_motion_progress_loaded', False):
                self._motion_progress_save(force=True)
        except Exception as e:                        # noqa: BLE001
            _log.debug("运动经验落盘失败（忽略）: %s", e)

        # 1. 停止所有定时器，防止退出后回调触发已销毁对象
        for timer_attr in ('animation_timer', 'ai_timer', 'stats_timer',
                           'dialogue_init_timer', 'weather_timer',
                           'auto_mouse_drag_timer', 'api_control_timer',
                           'placeholder_timer', 'movement_timer',
                           'mouse_drag_timer', 'video_watching_timer',
                           '_bounce_timer', '_hide_search_timer'):
            try:
                t = getattr(self, timer_attr, None)
                if t is not None:
                    t.stop()
            except Exception as e:  # 修复：原先静默吞噬
                _log.debug("main 防御性异常（已忽略）: %s", e)

        # 2. 停止后台线程
        try:
            if hasattr(self, 'ai_thread') and self.ai_thread is not None:
                self.ai_thread_running = False
                self.ai_thread.join(timeout=2)
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("main 防御性异常（已忽略）: %s", e)

        # 2.1 ★ 第58轮：停保温看门狗。它是守护线程，但**会真的发 HTTP 请求** ——
        #     不停掉的话，退出那一刻还可能对着正要关闭的网络再发一次。
        #     ⚠️ stop() **不会去卸载模型**：保温只负责"让它别过期"，
        #     过期后由 Ollama 自己回收（用户口径：不硬性占资源）。
        try:
            keeper = getattr(self, '_warm_keeper', None)
            if keeper is not None:
                keeper.stop()
                self._warm_keeper = None
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("main 防御性异常（已忽略）: %s", e)

        # 2.5 隐藏托盘图标（若有）
        try:
            if getattr(self, '_tray', None) is not None:
                self._tray.hide()
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("main 防御性异常（已忽略）: %s", e)

        # 2.53 ★ 第55轮：收起灵魂窗口。
        # ⚠️ 灵魂是 **parent=None 的独立顶层窗口**，不会随主窗口一起销毁 ——
        #    不显式收掉的话，宠物退出后桌面上会留一块 24×24 的红方块。
        #    （这是"独立窗口"的代价，必须在这里还上。）
        try:
            soul = getattr(self, 'soul', None)
            if soul is not None:
                soul.hide_soul()
                soul.close()
            # ★ 第67轮补：收完**置 None** —— 本函数有**两个**调用点（托盘/退出路径
            #   显式调一次 + `atexit` 再调一次），第二次会打在已经析构的窗口上，
            #   抛 `RuntimeError: wrapped C/C++ object ... has been deleted`
            #   并刷出一整片 traceback（真机实测）。置 None 后第二遍自然跳过，
            #   同时**不动**其余步骤 —— 那些步骤刻意保留"再跑一次"的兜底语义。
            self.soul = None
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("main 防御性异常（已忽略）: %s", e)

        # 2.54 ★ 第55轮：把每个 NPC 的独立记忆各写回**他自己的文件**。
        # ⚠️ 为什么在退出时还要再写一遍（对话后已经写过）：NPC 记忆是"一角色一文件"
        #    的物理隔离结构，这里做的是**收尾兜底** —— 万一某次落盘被占位/被拒，
        #    退出时还有一次机会。失败只记日志（绝不拖住退出流程）。
        try:
            mem = getattr(self, 'npc_memory', None)
            if mem is not None:
                n = mem.save_all()
                if n:
                    _log.debug('NPC 独立记忆已落盘 %d 份（%s）', n, mem.describe())
        except Exception as e:  # 观测代码绝不能影响退出流程
            _log.debug("main 防御性异常（已忽略）: %s", e)

        # 2.55 ★ 第67轮：幽灵收尾 —— ①把接触时长**强制**写一次盘（平时是按
        #      `GHOST_SAVE_EVERY` 节流的，退出时那一次可能还没到点）；
        #      ②收掉幽灵窗口。
        # ⚠️ 与灵魂同一个代价：幽灵是 **parent=None 的独立顶层窗口**，不会随主窗口
        #    一起销毁 —— 不显式收掉的话，宠物退出后桌面上会留一块 44×58 的空窗口。
        try:
            gh = getattr(self, 'ghost', None)
            if gh is not None:
                self._ghost_save(force=True)
                gh.hide_ghost()
                gh.close()
            self.ghost = None          # 同上：二次收尾直接跳过（见 2.53 的说明）
        except Exception as e:  # 观测代码绝不能影响退出流程
            _log.debug("main 防御性异常（已忽略）: %s", e)

        # 2.56 ★★★ 第81轮（层4 存档）：把 NPC 生活档案（驻留表 + 每人规划）**强制**
        #      写一次盘 —— 平时是按 `NPC_PLAN_SAVE_EVERY`（120s）节流的，退出时那一次
        #      可能还没到点；`force=True` 保证"关掉桌宠前发生的最后一件事"不丢。
        #      失败只记日志（绝不让"存不上档"拖住退出）。
        try:
            self._npc_plan_save(force=True)
        except Exception as e:  # 观测代码绝不能影响退出流程
            _log.debug("main 防御性异常（已忽略）: %s", e)

        # ★★ 第158轮：**差事档也强制写一次**。
        #   改前这里只写生活档案，差事档只靠 tick 的 120 秒节流
        #   ⇒ “临关窗口前发生的那一次变化”没地方落地（人下次上线发现他“又出门了”或“还没出门”）。
        #   两本档共同描述同一个世界 ⇒ 退出时**一起写**才不会一本新一本旧。
        #   失败只记日志（与上面同规：绝不让“存不上档”拖住退出）。
        try:
            self._npc_errand_save(force=True)
        except Exception as e:  # 观测代码绝不能影响退出流程
            _log.debug("main 防御性异常（已忽略）: %s", e)

        # 2.55 H5 S1：输出"动画名未命中"汇总（纯日志，不改任何状态）
        try:
            self.sprite_loader.log_animation_miss_summary()
        except Exception as e:  # 观测代码绝不能影响退出流程
            _log.debug("main 防御性异常（已忽略）: %s", e)

        # 2.6 躲猫猫残留的"障碍物N"文件夹清理（游戏中途退出会在桌面留下垃圾文件夹）
        try:
            for p in list(getattr(self, '_hide_obstacles', []) or []):
                try:
                    import shutil
                    if os.path.isdir(p):
                        shutil.rmtree(p, ignore_errors=True)
                        _log.debug(f"已清理躲猫猫残留文件夹: {p}")
                except Exception as e:  # 修复：原先静默吞噬
                    _log.debug("main 防御性异常（已忽略）: %s", e)
            self._hide_obstacles = []
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("main 防御性异常（已忽略）: %s", e)

        # 3. 检查是否需要在退出时清理数据
        privacy_config = self.config_manager.get_privacy_config()
        if privacy_config.get("clear_data_on_exit", False):
            _log.debug("根据隐私设置，正在清理用户数据...")

            # 清理记忆数据
            try:
                # 第九轮：记忆位置可能已迁到设备(E盘)或落在桌面兜底目录，
                # 且新增了片段/关键记忆/日摘要/留档副本 —— 统一交给 reset_all()，
                # 免得只删一个文件、留下一堆"记得一半"的残留。
                _ms = self.memory_system
                if callable(getattr(_ms, 'reset_all', None)):
                    _ms.reset_all()
                else:
                    memory_file = _ms.memory_file
                    if os.path.exists(memory_file):
                        os.remove(memory_file)
                _log.debug("记忆数据已清理")
            except Exception as e:
                _log.debug(f"清理记忆数据时出错: {e}")

            # 清理成长数据
            try:
                growth_file = self.social_growth.growth_data_path
                if os.path.exists(growth_file):
                    os.remove(growth_file)
                    _log.debug("成长数据已清理")
            except Exception as e:
                _log.debug(f"清理成长数据时出错: {e}")

            # 清理娱乐数据
            try:
                entertainment_file = self.entertainment_system.entertainment_data_path
                if os.path.exists(entertainment_file):
                    os.remove(entertainment_file)
                    _log.debug("娱乐数据已清理")
            except Exception as e:
                _log.debug(f"清理娱乐数据时出错: {e}")

        _log.debug("退出清理工作完成！")

    # ==============================================================
    # 施法流程 Spell Flow：文件/文件夹操作必须先走完 走过去+施法11帧 的仪式
    # ==============================================================

    def _resolve_target_screen_anchor(self, path):
        """给定文件/文件夹绝对路径，估算它在屏幕上的锚点坐标。
        优先用 desktop_elements 里缓存的真实图标位置；找不到再用真实桌面分块估计。"""
        # 1) 在桌面元素缓存里找真实图标位置（含 x/y/width/height）
        #    修复：原代码调用不存在的 get_item_position（AttributeError 被吞），
        #    fallback 又因桌面路径错误/找不到 path 时用 abs(hash(path)) 生成随机坐标，
        #    导致 Ralsei"打开东西时"走到随机位置（看起来像瞬移/乱走）。
        try:
            for el in self.desktop_interaction.desktop_elements:
                if el.get('path') == path:
                    return (int(el['x'] + el.get('width', 80) / 2),
                            int(el['y'] + el.get('height', 80) / 2))
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("main 防御性异常（已忽略）: %s", e)
        # 2) fallback：按路径在真实桌面目录列表里的索引分块估算（找不到就取第一个，
        #    不再用随机 hash 产生不稳定坐标）
        try:
            desktop_dir = self.desktop_interaction.desktop_path
            entries = []
            for name in sorted(os.listdir(desktop_dir)):
                full = os.path.join(desktop_dir, name)
                if os.path.isfile(full) or os.path.isdir(full):
                    entries.append(full)
            if not entries:
                raise RuntimeError('empty desktop')
            idx = entries.index(path) if path in entries else 0
            screen = self._current_screen_rect()
            cols = 8
            rows = 6
            col = idx % cols
            row = (idx // cols) % rows
            cell_w = screen.width() / cols
            cell_h = screen.height() / rows
            cx = int(screen.x() + col * cell_w + cell_w / 2)
            cy = int(screen.y() + row * cell_h + cell_h / 2)
            return (cx, cy)
        except Exception:
            screen = self._current_screen_rect()
            return (int(screen.x() + screen.width() / 2), int(screen.y() + screen.height() / 2))


    # ==============================================================
    # 躲猫猫游戏 Hide and Seek
    # 流程：start → 走到屏幕中央 → [spell] 创建 5 个障碍物文件夹（上 3 下 2）
    #       → [spell] 做躲藏仪式 → 移动到选中的文件夹前 → 打开文件夹 →
    #       → searching 阶段（用户点击正确文件夹 = 玩家赢，超时 = Ralsei 赢）
    #       → 结束：清理 5 个障碍物文件夹
    # ==============================================================

def install_crash_guard():
    """安装全局未捕获异常兜底（必须在 QApplication 创建之前调用）。

    背景：PyQt5 在"槽函数（定时器回调 / 信号处理）里抛出未捕获异常"时会调用
    qFatal() 直接终止进程（本机实测退出码 0xC0000409），表现就是桌宠毫无提示地
    消失、日志里连一行错误都没有。而本项目有 10+ 个高频定时器
    （update_movement 30ms、update_animation 100ms 等），任何一处意外异常
    都会直接杀掉整个程序。

    这里安装自定义 sys.excepthook（PyQt5 检测到非默认 excepthook 后不会再 qFatal）：
      1) 完整堆栈写入日志与 logs/crash.log，便于事后定位；
      2) 进程不再退出，单次异常不至于终结用户一整天的陪伴。
    """
    import traceback

    def _hook(exc_type, exc_value, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        try:
            _log.error("未捕获异常（已拦截，程序继续运行）:\n%s", text)
        except Exception:
            pass
        try:
            # 崩溃日志同样进"最终存储"（E 盘优先，见 data_store）；拿不到才回落程序目录
            try:
                import data_store
                crash_path = data_store.artifact_path(os.path.join("logs", "crash.log"))
            except Exception:
                crash_path = os.path.join(project_root, "logs", "crash.log")
            os.makedirs(os.path.dirname(crash_path), exist_ok=True)
            with open(crash_path, "a", encoding="utf-8") as f:
                f.write("\n===== %s =====\n%s" % (time.strftime("%Y-%m-%d %H:%M:%S"), text))
        except Exception:
            pass

    sys.excepthook = _hook
    _log.debug("全局异常兜底已安装")
    return _hook


def _pid_alive(pid):
    """进程是否还活着（Windows 安全版 —— **绝不能用 `os.kill(pid, 0)`**）。

    ★ 第243轮（全量审查 · 高）：Windows 上 `os.kill(pid, sig)` 除 Ctrl+C/Break 外
      一律 `TerminateProcess(handle, sig)` —— `sig=0` 会**杀掉**那个进程。
      这里用 `kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION)` +
      `GetExitCodeProcess == STILL_ACTIVE(259)` 判活；`OpenProcess` 失败时：
      ERROR_ACCESS_DENIED(5) ⇒ 进程存在但没权限（当活着）；其它 ⇒ 不存在。
      判活本身异常 ⇒ 当作**残留**（False），宁可让新实例起来也不误杀。
    """
    try:
        pid = int(pid)
    except Exception:                                 # noqa: BLE001
        return False
    if pid <= 0:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        h = k32.OpenProcess(0x1000, False, pid)       # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            err = ctypes.GetLastError()
            return err == 5                           # ERROR_ACCESS_DENIED ⇒ 进程在
        try:
            code = wintypes.DWORD()
            ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
            return bool(ok) and int(code.value) == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    except Exception as e:                            # noqa: BLE001
        _log.debug("pid 判活异常（按残留锁处理）: %s", e)
        return False


def _notify_already_running():
    """「已经在运行中」提示 —— **不依赖 Qt**（这里 `QApplication` 还没创建）。

    ★ 第243轮（全量审查 · 高）：原来两处直接 `QMessageBox.warning(...)`，而
      `__main__` 是先 `check_single_instance()` 再 `QApplication(sys.argv)` ⇒
      第二次启动必走这里 ⇒ Qt5 qFatal abort（用户看不到提示，崩溃日志也还没装）。
      Windows 上用 `user32.MessageBoxW`；其它平台或异常时，有 QApplication 才用 Qt。
    """
    msg = "Ralsei Pet 已经在运行中！"
    title = "提示"
    try:
        if os.name == 'nt':
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, msg, title, 0x40)
            return
    except Exception as e:                            # noqa: BLE001
        _log.debug("MessageBoxW 提示失败（已忽略）: %s", e)
    try:
        from PyQt5.QtWidgets import QApplication, QMessageBox
        if QApplication.instance() is not None:
            QMessageBox.warning(None, title, msg)
    except Exception:                                 # noqa: BLE001
        pass


def check_single_instance():
    """
    单实例检查 — 确保同时只有一个 Ralsei Pet 在运行。
    修复：从模块顶层移入函数，避免 import 时就执行并可能退出。
    优先使用 Windows 命名互斥量，失败时回退到文件锁。
    """
    global _single_instance_mutex
    import atexit

    _log.debug("正在进行单实例检查...")

    mutex_name = r"Global\RalseiPetMutex"

    # 方案1：Windows 命名互斥量（最可靠）
    try:
        import win32event
        import win32api
        import winerror

        mutex = win32event.CreateMutex(None, False, mutex_name)

        if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
            _log.warning("单实例检查失败，Ralsei Pet 已经在运行中了！")
            _log.debug(" Ralsei 是独一无二的哦~")
            win32api.CloseHandle(mutex)
            # ★ 第243轮（全量审查 · 高）：这里 `QApplication` 还没创建（`__main__` 里
            #   先调 `check_single_instance()` 再 `QApplication(sys.argv)`）——
            #   Qt5 无 QApplication 时构造 QWidget 直接 qFatal abort，用户连提示都看不到。
            _notify_already_running()
            sys.exit(0)
        else:
            _log.debug("单实例检查通过，互斥量已创建")
            # 修复：句柄必须保持存活到进程结束。局部变量在函数返回后被 GC
            # 关闭句柄，命名互斥量在最后一个句柄关闭时会被系统销毁，导致第二次
            # 启动可成功创建同名互斥量 → 单实例保护失效（双实例并存）。
            # 存入模块级引用，进程退出时由操作系统自动释放。
            _single_instance_mutex = mutex
            _log.debug("单实例检查通过，可以正常运行！")
            return True

    except Exception as e:
        _log.debug(f"互斥量单实例检查出错，改用文件锁: {e}")

    # 方案2：文件锁作为备选
    lock_file_path = os.path.join(os.getenv('TEMP', '.'), 'ralsei_pet.lock')

    def _cleanup_lock():
        try:
            if os.path.exists(lock_file_path):
                os.unlink(lock_file_path)
                _log.debug("单实例锁文件已清理")
        except Exception as e:  # 修复：原先静默吞噬
            _log.debug("main 防御性异常（已忽略）: %s", e)

    try:
        with open(lock_file_path, 'x') as lock_file:
            lock_file.write(str(os.getpid()))
        _log.debug("备选单实例检查通过，锁文件已创建")
        atexit.register(_cleanup_lock)
        _log.debug("单实例检查通过，可以正常运行！")
        return True

    except FileExistsError:
        _log.debug("备选单实例检查：发现已存在的锁文件")
        try:
            with open(lock_file_path, 'r') as lock_file:
                pid = int(lock_file.read().strip())
            # 检查进程是否还活着
            # ★★★ 第243轮（全量审查 · 高）：**Windows 上 `os.kill(pid, 0)` 不是探测** ——
            #   Python 文档：Windows 下除 CTRL_C_EVENT / CTRL_BREAK_EVENT 外一律
            #   TerminateProcess(handle, sig)。sig=0 会把正在运行的实例**直接杀掉**
            #   （退出码 0、不抛 OSError），然后本进程又 sys.exit(0) ⇒ 两个都没了；
            #   若 PID 被系统复用给别的进程，杀掉的就是无关进程。
            #   改用 kernel32.OpenProcess + GetExitCodeProcess 判活（ctypes，无新依赖）。
            if _pid_alive(pid):
                _log.debug("Ralsei Pet 已经在运行中了哦！")
                _notify_already_running()
                sys.exit(0)
        except (ValueError, OSError):
            pass

        # 清理残留锁文件并重新创建
        _log.debug("发现残留的锁文件，正在清理...")
        try:
            os.unlink(lock_file_path)
        except OSError:
            pass
        try:
            with open(lock_file_path, 'w') as lock_file:
                lock_file.write(str(os.getpid()))
            atexit.register(_cleanup_lock)
            _log.debug("锁文件已重新创建，单实例检查通过")
            _log.debug("单实例检查通过，可以正常运行！")
            return True
        except Exception as e:
            _log.warning(f"重新创建锁文件失败: {e}")
            # 最后兜底：允许运行（单实例检查失败不应阻止程序启动）
            _log.warning("警告：单实例检查失败，程序将继续运行")
            return True


if __name__ == "__main__":
    import traceback

    # 单实例检查（必须在最开始执行）
    check_single_instance()

    # 全局异常兜底：必须在 QApplication 之前安装，否则槽函数里的异常会直接 abort 进程
    install_crash_guard()

    # 分词引擎：接入 jieba（可选增强；没装/加载失败都会静默回落内置词法，不影响启动）
    try:
        import text_segmenter
        text_segmenter.install()
        _log.info("%s", text_segmenter.describe())
    except Exception as e:
        _log.debug("分词引擎接入失败（继续用内置词法）: %s", e)

    # 数据位置：E 盘在线就把本地中转站里的东西搬进最终存储（离线时它自己会跳过）
    try:
        import data_store
        _log.debug("数据存储: %s", data_store.describe())
        _rep = data_store.migrate_from_staging()
        if _rep.get('moved'):
            _log.info("已把本地中转站数据搬进最终存储: %s", _rep['moved'])
        if _rep.get('errors'):
            _log.debug("数据回迁未完成的部分: %s", _rep['errors'])
    except Exception as e:
        _log.debug("数据回迁检查失败（已忽略）: %s", e)

    try:
        app = QApplication(sys.argv)
        window = RalseiPet()
        window.show()
        result = app.exec_()
        # 程序退出时打印性能统计信息
        _log.debug("\n=== 正在打印性能统计信息 ===")
        perf_monitor.print_stats()
        _log.debug("=== 性能统计信息打印完成 ===")
        sys.exit(result)
    except Exception as e:
        _log.debug(f"程序运行时出错: {e}")
        _log.warning("详细错误信息:")
        traceback.print_exc()
        # 避免程序直接退出，让用户有时间查看错误信息
        QMessageBox.warning(None, "错误", f"程序运行时出错: {e}")
        sys.exit(1)