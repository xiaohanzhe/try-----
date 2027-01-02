"""原作 Deltarune 对话框（textbox）渲染 —— 按反编译源码逐行复刻。

依据（第 44 轮反编译 chapter1_windows/data.win，源码见
`code-quality-audit/第44轮-原作对话框复刻/_evidence/gml_GlobalScript_scr_darkbox.gml`）：

    function scr_darkbox(arg0, arg1, arg2, arg3)      // (x1, y1, x2, y2)
    {
        cur_jewel += 1;
        textbox_width  = arg2 - arg0 - 63;            // 63 = 2*32 - 1
        textbox_height = arg3 - arg1 - 63;
        if (textbox_width > 0) {
            draw_sprite_stretched(spr_textbox_top, 0, arg0 + 32, arg1, textbox_width, 32);
            draw_sprite_ext(spr_textbox_top, 0, arg0 + 32, arg3 + 1, textbox_width, -2, 0, c_white, 1);
        }
        if (textbox_height > 0) {
            draw_sprite_ext(spr_textbox_left, 0, arg2 + 1, arg1 + 32, -2, textbox_height, 0, c_white, 1);
            draw_sprite_ext(spr_textbox_left, 0, arg0, arg1 + 32, 2, textbox_height, 0, c_white, 1);
        }
        draw_sprite_ext(spr_textbox_topleft, cur_jewel / 10, arg0, arg1, 2, 2, 0, c_white, 1);
        draw_sprite_ext(spr_textbox_topleft, cur_jewel / 10, arg2 + 1, arg1, -2, 2, 0, c_white, 1);
        draw_sprite_ext(spr_textbox_topleft, cur_jewel / 10, arg0, arg3 + 1, 2, -2, 0, c_white, 1);
        draw_sprite_ext(spr_textbox_topleft, cur_jewel / 10, arg2 + 1, arg3 + 1, -2, -2, 0, c_white, 1);
    }
    // ★ 原文这里还包着一层 `if (global.flag[8] == 0) { 上面那 4 行动画 } else { 同样 4 行但帧号写死 0 }`
    //   ⇒ flag[8] != 0 时四角**静止在第 0 帧**。桌宠没有 flag 体系，用
    //   `DrTextboxFrame.set_animation_enabled()` 表达同一语义（默认开 = flag[8]==0）。
}

配套参数（`obj_dialoguer` + `scr_texttype` typer=5 + `scr_textsetup`）：
    · 字体 `fnt_main`（8bitoperator JVE, em=12）、颜色 c_white、`draw_text_shadow`（黑影 +1,+1 再白字）
    · `rate = 1` ⇒ 打字机约 1 字符/帧 @30fps ≈ 33 ms/字
    · hspace=8 / vspace=18 / charline=33 / special=0
    · 文字相对框左上的内缩 = 34 px（= 32 边框 + 2）：`obj_dialoguer_Other_10` 里
      `xx = 19*f + view_x`、`yy = 20*f + view_y`，writer 建在 `xx + 10*f`；
      框左边界 = `xxx + 32 - 8` 且 xxx == view_x ⇒ 相对占位差 32+2 = 34。
    · 黑底：`scr_dbox` 用 `draw_rectangle` 各内缩 14 px（与边框图案的黑色段落对齐）——
      推导：框矩形 = (xxx+32-8, yyy+10-8)..(xxx+608+8, yyy+160+8)，
      黑矩形 = (xxx+38, yyy+16)..(xxx+602, yyy+154) ⇒ 四条边各差 14。
    · 打字音：`scr_textsound()` 里空格与标点（`& " " ^ ! . ? , : / \ | *`）静音。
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

from PyQt5.QtCore import Qt, QRect, QTimer
from PyQt5.QtGui import QColor, QPainter, QPixmap
from PyQt5.QtWidgets import QWidget

try:
    from logger_utils import get_logger
except ImportError:  # 允许被包外单独导入
    import logging

    def get_logger(name):
        return logging.getLogger(_pet_logger_name(name))

_log = logging.getLogger(_pet_logger_name(__name__))

# ---------------------------------------------------------------------------
# 原作常量（全部来自反编译实测，勿凭感觉改）
# ---------------------------------------------------------------------------
BAND = 32                  # 边框带厚度 = 2 帧缩放 × 16px 精灵
STRETCH_GAP = 63           # 原作减数：2 * 32 - 1
CORNER_SIZE = 32           # 角块实绘尺寸 = 16px 精灵 × 2
BLACK_INSET = 14           # 黑底相对框矩形各内缩
CORNER_FRAMES = 8          # spr_textbox_topleft 共 8 帧
JEWEL_TICKS_PER_FRAME = 10  # 帧号 = cur_jewel / 10 ⇒ 每 10 帧换一帧
ENGINE_FPS = 30            # data.win GeneralInfo.GMS2FPS
TYPE_INTERVAL_MS = round(1000.0 / ENGINE_FPS)   # 33 ms/字（rate = 1）
CONTENT_INSET = BAND + 2   # 文字相对框左上内缩（原作实测 34）

ASSET_SUBPATH = os.path.join('assets', 'ui', 'textbox')
CORNER_FMT = 'spr_textbox_topleft_%d.png'
TOP_NAME = 'spr_textbox_top_0.png'
LEFT_NAME = 'spr_textbox_left_0.png'


def jewel_frame(tick):
    """cur_jewel / 10 的等价：每 JEWEL_TICKS_PER_FRAME 帧前进一帧，8 帧循环。"""
    return (int(tick) // JEWEL_TICKS_PER_FRAME) % CORNER_FRAMES


def textbox_metrics(x1, y1, x2, y2):
    """等价原作的 textbox_width / textbox_height（含下限 0 钳制）。"""
    w = (x2 - x1) - STRETCH_GAP
    h = (y2 - y1) - STRETCH_GAP
    return (w if w > 0 else 0), (h if h > 0 else 0)


def assets_dir():
    """对话框素材目录：<repo>/ralsei_pet/assets/ui/textbox。"""
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, '..', ASSET_SUBPATH)


class TextboxSprites(object):
    """素材容器：一次性加载 + 预翻转（原作靠负 scale 翻转，这里预生成等价图）。"""

    def __init__(self, base_dir=None):
        self.base = base_dir or assets_dir()
        self._corner = []
        self._corner_h = []
        self._corner_v = []
        self._corner_hv = []
        self._top = None
        self._top_v = None
        self._left = None
        self._left_h = None
        self.loaded = False
        self.missing = []

    # -- 内部：加载 ------------------------------------------------------
    def _pm(self, name):
        p = os.path.join(self.base, name)
        if not os.path.exists(p):
            self.missing.append(name)
            return None
        pm = QPixmap(p)
        if pm.isNull():
            self.missing.append(name)
            return None
        pm.setDevicePixelRatio(1.0)   # 像素图按 1:1 绘制，禁平滑缩放
        return pm

    def load(self):
        if self.loaded:
            return self
        for i in range(CORNER_FRAMES):
            pm = self._pm(CORNER_FMT % i)
            if pm is None:
                pm = QPixmap(CORNER_SIZE // 2, CORNER_SIZE // 2)
                pm.fill(Qt.transparent)
            self._corner.append(pm)
            img = pm.toImage()
            self._corner_h.append(QPixmap.fromImage(img.mirrored(True, False)))
            self._corner_v.append(QPixmap.fromImage(img.mirrored(False, True)))
            self._corner_hv.append(QPixmap.fromImage(img.mirrored(True, True)))
        self._top = self._pm(TOP_NAME) or QPixmap(1, 16)
        self._left = self._pm(LEFT_NAME) or QPixmap(16, 1)
        img_t = self._top.toImage()
        img_l = self._left.toImage()
        self._top_v = QPixmap.fromImage(img_t.mirrored(False, True))
        self._left_h = QPixmap.fromImage(img_l.mirrored(True, False))
        self.loaded = True
        if self.missing:
            _log.warning("dr_textbox 缺少素材: %s", self.missing)
        return self

    # -- 取值 -----------------------------------------------------------
    def corner(self, frame, hflip=False, vflip=False):
        self.load()
        f = int(frame) % CORNER_FRAMES
        if hflip and vflip:
            return self._corner_hv[f]
        if hflip:
            return self._corner_h[f]
        if vflip:
            return self._corner_v[f]
        return self._corner[f]

    def top(self, vflip=False):
        self.load()
        return self._top_v if vflip else self._top

    def left(self, hflip=False):
        self.load()
        return self._left_h if hflip else self._left


_SPRITES = None


def default_sprites():
    global _SPRITES
    if _SPRITES is None:
        _SPRITES = TextboxSprites().load()
    return _SPRITES


# ---------------------------------------------------------------------------
# 绘制：等价 scr_darkbox
# ---------------------------------------------------------------------------
def darkbox_blits(x1, y1, x2, y2, frame):
    """返回 [(kind, rect_args, which)] —— 纯几何，供测试与绘制共用。

    kind = 'fill'（黑底）| 'top' | 'top_v' | 'left' | 'left_h' | 'corner'
    which = corner 的 (hflip, vflip)
    """
    w, h = textbox_metrics(x1, y1, x2, y2)
    out = [('fill', (x1 + BLACK_INSET, y1 + BLACK_INSET,
                     (x2 - x1) - 2 * BLACK_INSET, (y2 - y1) - 2 * BLACK_INSET))]
    if w > 0:
        out.append(('top', (x1 + BAND, y1, w, BAND)))
        out.append(('top_v', (x1 + BAND, y2 + 1 - BAND, w, BAND)))
    if h > 0:
        out.append(('left_h', (x2 + 1 - BAND, y1 + BAND, BAND, h)))
        out.append(('left', (x1, y1 + BAND, BAND, h)))
    out.append(('corner', (x1, y1, CORNER_SIZE, CORNER_SIZE), (False, False)))
    out.append(('corner', (x2 + 1 - CORNER_SIZE, y1, CORNER_SIZE, CORNER_SIZE), (True, False)))
    out.append(('corner', (x1, y2 + 1 - CORNER_SIZE, CORNER_SIZE, CORNER_SIZE), (False, True)))
    out.append(('corner', (x2 + 1 - CORNER_SIZE, y2 + 1 - CORNER_SIZE,
                           CORNER_SIZE, CORNER_SIZE), (True, True)))
    return out


def paint_dark_box(painter, x1, y1, x2, y2, frame, sprites=None):
    """等价 scr_darkbox：黑底 + 上下 top / 左右 left / 四角 topleft[frame]。

    只使用 painter.fillRect / painter.drawPixmap 两个原语，便于测试注入假画笔。
    """
    sp = sprites or default_sprites()
    painter.fillRect(QRect(int(x1 + BLACK_INSET), int(y1 + BLACK_INSET),
                           int((x2 - x1) - 2 * BLACK_INSET),
                           int((y2 - y1) - 2 * BLACK_INSET)), QColor(0, 0, 0))
    for item in darkbox_blits(x1, y1, x2, y2, frame):
        kind = item[0]
        r = item[1]
        rect = QRect(int(r[0]), int(r[1]), int(r[2]), int(r[3]))
        if kind == 'fill':
            continue
        if kind == 'top':
            pm = sp.top(False)
        elif kind == 'top_v':
            pm = sp.top(True)
        elif kind == 'left':
            pm = sp.left(False)
        elif kind == 'left_h':
            pm = sp.left(True)
        else:
            hf, vf = item[2]
            pm = sp.corner(frame, hf, vf)
        painter.drawPixmap(rect, pm)


def paint_dark_box_scaled(painter, x1, y1, x2, y2, frame, scale, sprites=None):
    """★★ 第108轮：`paint_dark_box` 的**等比放大版**（框体随 UI 倍率放大）。

    ★ 做法：把"框矩形"的四个边**按倍率换算**，其余公式**逐字不动** ——
      这样"边框带厚度 / 角块尺寸 / 黑底内缩"全部自动等比：
          边厚 BAND(32) → BAND×s；角块 32 → 32×s；黑底内缩 14 → 14×s。
      ⇒ 不重写一份几何公式（那才会有"两份真源"的裂缝）。

    ★ 与 `paint_dark_box` 的关系：`scale == 1.0` 时两者**逐像素等价**
      （`int(round(v*1.0)) == v` 对整数 v 恒成立）—— 判据 G 段会真跑对拍。

    ⚠️ 入参 `x1/y1/x2/y2` 与 `paint_dark_box` 同义（**未缩放**的绘制区），
       缩放发生在本函数内部 —— 调用方不必先乘，避免"乘两遍"。
    """
    try:
        s = float(scale)
    except (TypeError, ValueError):
        s = 1.0
    if s != s or s <= 0.0:
        s = 1.0

    def _m(v):
        return int(round(float(v) * s))

    sp = sprites or default_sprites()
    # 黑底：按**未缩放**几何算完再整体乘倍率（与 paint_dark_box 同构）
    painter.fillRect(QRect(_m(x1 + BLACK_INSET), _m(y1 + BLACK_INSET),
                           max(0, _m((x2 - x1) - 2 * BLACK_INSET)),
                           max(0, _m((y2 - y1) - 2 * BLACK_INSET))),
                     QColor(0, 0, 0))
    # 框体：几何在**未缩放**空间里跑同一套 darkbox_blits（BAND / CORNER_SIZE /
    # BLACK_INSET 都是未缩放常量 ⇒ 位置与宽高口径一致），再把每个矩形整体过 _m。
    # ★★ 第245轮（全量审查 · 中）：原来把**已乘倍率**的边界传进 darkbox_blits、
    #   再只把带厚/角块宽高补乘一次 ⇒ 偏移量没按倍率（`x1*s + BAND` 而不是
    #   `x1*s + BAND*s`、右角 `x2*s + 1 - CORNER_SIZE` 而不是 `- CORNER_SIZE*s`）
    #   ⇒ s≠1 时框体错位/重叠（"二次缩放"）。现在所有偏移都来自未缩放几何、
    #   统一过 `_m`；s == 1.0 时 `_m(v) == v` ⇒ 与 `paint_dark_box` 仍逐值等价。
    for item in darkbox_blits(x1, y1, x2, y2, frame):
        kind = item[0]
        r = item[1]
        if kind == 'fill':
            continue
        if kind in ('top', 'top_v'):
            rect = QRect(_m(r[0]), _m(r[1]), _m(r[2]), _m(BAND))
        elif kind in ('left', 'left_h'):
            rect = QRect(_m(r[0]), _m(r[1]), _m(BAND), _m(r[3]))
        else:
            _cs = _m(CORNER_SIZE)
            rect = QRect(_m(r[0]), _m(r[1]), _cs, _cs)
        if kind == 'top':
            pm = sp.top(False)
        elif kind == 'top_v':
            pm = sp.top(True)
        elif kind == 'left':
            pm = sp.left(False)
        elif kind == 'left_h':
            pm = sp.left(True)
        else:
            hf, vf = item[2]
            pm = sp.corner(frame, hf, vf)
        painter.drawPixmap(rect, pm)


class DrTextboxFrame(QWidget):
    """自绘原作对话框：黑底 + 32px 白边框 + 8 帧动画角。

    只负责"画框"；内容布局由调用方按 CONTENT_INSET 内缩摆放。

    ★★ 第108轮追加：`set_content_scale(s)` —— 框体（黑底/边框带/角块）按倍率
       绘制。**不改素材**（不做 pixmap 预缩放），只在**绘制矩形**上乘倍率，
       原因有二：
         ① 角块是 32px 的像素图，Qt 的 `drawPixmap(rect, pm)` 会把 16px 精灵
            拉伸到目标矩形 —— 放大时与 `draw_sprite_ext(..., 2, 2, ...)` 同语义；
         ② 预缩放要缓存 8 帧 × 4 翻转 = 32 张 bitmap/倍率，倍率连续变化时是
            无界缓存。绘制期乘倍率则零缓存、零状态。
    """

    CONTENT_INSET = CONTENT_INSET

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("drTextbox")
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._tick = 0
        self._frame = 0
        self._sprites = None
        # ★ 第108轮：框体内容倍率（1.0 = 原作像素；宿主 `ui_scale()` 下发）。
        #   `None` 表示"还没设过" ⇒ 绘制走原路径（逐字节等价于第44轮行为）。
        self._content_scale = None
        self._timer = QTimer(self)
        self._timer.setInterval(TYPE_INTERVAL_MS)
        self._timer.timeout.connect(self._advance)
        self._timer.start()

    # -- 缩放 -----------------------------------------------------------
    def set_content_scale(self, scale):
        """设置框体绘制倍率。非法值（`None`/`NaN`/`<=0`）⇒ 退回 1.0 语义。

        :return: 实际生效的倍率（`None` = 未启用缩放，走原路径）。
        """
        try:
            s = float(scale)
        except (TypeError, ValueError):
            self._content_scale = None
            self.update()
            return None
        if s != s or s <= 0.0:
            self._content_scale = None
            self.update()
            return None
        self._content_scale = s
        self.update()
        return s

    def content_scale(self):
        """当前框体倍率；`None` = 未启用（原路径）。"""
        return self._content_scale

    # -- 动画 -----------------------------------------------------------
    def _advance(self):
        self._tick += 1
        f = jewel_frame(self._tick)
        if f != self._frame:
            self._frame = f
            self.update()

    def current_frame(self):
        return self._frame

    def set_animation_enabled(self, enabled):
        """等价原作 `scr_darkbox` 里的 `global.flag[8]` 门控。

        原作：`global.flag[8] == 0` → 四角取 `cur_jewel/10`（动画）；
        非 0 → 四角固定取第 0 帧（静止）。桌宠没有 flag 体系，改用本开关表示
        "停止角饰动画"；**默认开启**（与 flag[8]==0 一致）。
        隐藏时由 hideEvent 自动停表 —— 对话框大部分时间是不可见的（20s 自动
        隐藏），停表省掉 33ms×N 的空转重绘。
        """
        if enabled:
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    def animation_enabled(self):
        return self._timer.isActive()

    # -- 生命周期：不可见时不必空转 --------------------------------------
    def hideEvent(self, event):  # noqa: N802
        self.set_animation_enabled(False)
        super().hideEvent(event)

    def showEvent(self, event):  # noqa: N802
        self.set_animation_enabled(True)
        super().showEvent(event)

    # -- 绘制 -----------------------------------------------------------
    def paintEvent(self, event):  # noqa: N802 (Qt 命名)
        try:
            p = QPainter(self)
            p.setRenderHint(QPainter.SmoothPixmapTransform, False)
            # ★★ 第108轮：有倍率 ⇒ 把框体矩形整体按倍率放大后再画。
            #   原路径（`_content_scale is None`）**一个字节没变** ——
            #   这正是"零回归"的做法：不走新分支就等于第44轮的老行为。
            _s = getattr(self, '_content_scale', None)
            if _s is None or _s == 1.0:
                paint_dark_box(p, 0, 0, self.width(), self.height(),
                               self._frame, self._sprites)
            else:
                paint_dark_box_scaled(p, 0, 0, self.width(), self.height(),
                                      self._frame, _s, self._sprites)
            p.end()
        except Exception as e:  # 防御性：绘制失败不能拖垮主窗口
            _log.debug("dr_textbox 绘制异常（已忽略）: %s", e)
