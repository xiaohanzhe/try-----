# -*- coding: utf-8 -*-
u"""第225轮 · UT↔Outertale 电梯的**乘坐动画**（纯数据层：零 Qt、零项目内 import）。

规格真源：`ralsei_pet/assets/elevator/_link.json`
------------------------------------------------
  · `shaft`：`speed_px_per_s = 60` × `ascend_s = 72` = `height_px = 4320`
    = `screens = 18`（屏高 240）—— 三个数互为校验（`check71` G4/G5 钉着）。
  · `interior.animation`：四拍 `door_close 800 / ascend 72000 / arrive 1200 /
    door_open 800`，合计 `total_ms = 74800`（`check71` G7 钉着）。
  · 零件：轿厢 `spr_elevatordoor / spr_elevatordoorframe / spr_elevatorpanel /
    spr_elevatorgem_l / spr_elevatorgem_r`；井道 `bg_elevbelow /
    spr_darkelevator_l / spr_darkelevator_r`；到顶外景 `bg_elevtop`。

为什么单独一个模块
------------------
`scene_render.plan_frame` 画的是**房间**（相机变换 + 物件剔除 + 背景铺排），
而电梯里没有房间 —— 是一段 320×240 的固定演出。把它塞进 `plan_frame` 会让
"房间渲染"多一条与房间无关的分支；单独一个纯函数模块，`main._update_scene_layer`
在乘坐期间**整段替换** plan 即可（与 `scene_render` 同一套指令格式）。

坐标口径
--------
`plan_ride(elapsed_ms, view_w, view_h)` 的 `view_w/view_h` = 画布绘制坐标空间
（= `scene.plan_viewport()`，输出像素）。内部按 320×240 逻辑画布排版，再乘
`k = view_w / 320` —— 与 `scene_render.to_output` 同一口径（逻辑 × scale）。

零依赖纪律：只 import 标准库（与 `scene_render` / `scene_camera` 同源）。
"""
import logging


def _pet_logger_name(_name):
    if not _name or _name == '__main__':
        return 'ralsei_pet.main'
    if _name.startswith('ralsei_pet.'):
        return _name
    if _name.startswith('modules.'):
        return 'ralsei_pet.' + _name
    return 'ralsei_pet.' + _name


_log = logging.getLogger(_pet_logger_name(__name__))

#: 四拍（顺序即时间顺序）。与 `_link.json#interior.animation.phases` 逐项一致。
PHASES = (
    ('door_close', 800),
    ('ascend', 72000),
    ('arrive', 1200),
    ('door_open', 800),
)
TOTAL_MS = sum(ms for _pid, ms in PHASES)          # 74800
SPEED_PX_PER_S = 60.0
SCREEN_PX = 240.0
SHAFT_H = SPEED_PX_PER_S * (72000 / 1000.0)        # 4320.0
LOGICAL_W = 320.0
LOGICAL_H = 240.0

#: 零件像素尺寸（取自 `_source.json`，与磁盘 PNG 一致）。
TILE_W, TILE_H = 82, 42          # bg_elevbelow
WALL_W, WALL_H = 20, 60          # spr_darkelevator_l / _r
FRAME_W, FRAME_H = 57, 55        # spr_elevatordoorframe_0
LEAF_W, LEAF_H = 20, 50          # spr_elevatordoor_0
PANEL_W, PANEL_H = 40, 20        # spr_elevatorpanel_0
GEM_W, GEM_H = 6, 15             # spr_elevatorgem_l / _r
TOP_W, TOP_H = 118, 100          # bg_elevtop_0
GEM_FRAMES = 6
GEM_FRAME_MS = 120

#: 轿厢门（门框 + 两片门扇）在 320×240 逻辑画布上的落点。
FRAME_X, FRAME_Y = 132, 93
LEAF_Y = 96
LEAF_OPEN_L, LEAF_CLOSED_L = 121, 141
LEAF_OPEN_R, LEAF_CLOSED_R = 181, 161
PANEL_X, PANEL_Y = 200, 110
GEM_L_X, GEM_R_X, GEM_Y = 120, 194, 100
TOP_X, TOP_Y = 101, 0

#: 井道平铺：4 列 × 8 行（含顶部一行滚动补位）。
TILE_COLS = 4
TILE_ROWS = 8
WALL_ROWS = 4


def _asset(name):
    """零件名 → 相对 `assets/scenes/` 的素材名（`SceneAssetCache` 认 `..`）。"""
    return '../elevator/%s_0.png' % name


def phase_at(elapsed_ms):
    """`elapsed_ms` → `{'phase', 'index', 't_ms', 'ms', 'elapsed_ms'}`。

    超出总时长 ⇒ `phase='done'`（调用方据此收尾换房）。
    """
    try:
        t = float(elapsed_ms)
    except (TypeError, ValueError):
        t = 0.0
    if t < 0.0:
        t = 0.0
    acc = 0.0
    for i, (pid, ms) in enumerate(PHASES):
        if t < acc + ms:
            return {'phase': pid, 'index': i, 't_ms': t - acc, 'ms': ms,
                    'elapsed_ms': t}
        acc += ms
    return {'phase': 'done', 'index': len(PHASES), 't_ms': t - acc, 'ms': 0,
            'elapsed_ms': t}


def door_closed_p(elapsed_ms):
    """轿厢门「合上」进度：0 = 全开，1 = 全关。"""
    ph = phase_at(elapsed_ms)
    pid = ph['phase']
    if pid == 'door_close':
        return max(0.0, min(1.0, ph['t_ms'] / float(ph['ms'] or 1)))
    if pid in ('ascend', 'arrive'):
        return 1.0
    if pid == 'door_open':
        return max(0.0, min(1.0, 1.0 - ph['t_ms'] / float(ph['ms'] or 1)))
    return 0.0


def shaft_offset(elapsed_ms, direction='up'):
    """井道滚动距离（px，带符号）。`up` ⇒ 井道相对轿厢向下滚（正）。"""
    ph = phase_at(elapsed_ms)
    pid = ph['phase']
    if pid == 'ascend':
        v = ph['t_ms'] / 1000.0 * SPEED_PX_PER_S
    elif pid in ('arrive', 'door_open', 'done'):
        v = SHAFT_H
    else:
        v = 0.0
    return v if direction != 'down' else -v


def _op(name, x, y, w, h, k, alpha=1.0):
    return {'kind': 'obj', 'name': name,
            'rect': (int(round(x * k)), int(round(y * k)),
                     int(round(w * k)), int(round(h * k))),
            'depth': 0, 'alpha': alpha}


def plan_ride(elapsed_ms, view_w, view_h, direction='up'):
    """产出这一帧的绘制指令（与 `scene_render.plan_frame` 同格式，从后到前）。

    :param elapsed_ms: 从按下电梯起算的毫秒数（`now_ms - t0`）。
    :param view_w, view_h: 画布绘制坐标空间（`scene.plan_viewport()`）。
    :param direction: `'up'`（UT→Outertale）/ `'down'`（回程）。
    :return: `[dict]`；`view_w/view_h` 非法 ⇒ `[]`（不画，不抛）。
    """
    try:
        vw = float(view_w)
        vh = float(view_h)
    except (TypeError, ValueError):
        return []
    if vw <= 0 or vh <= 0:
        return []
    k = vw / LOGICAL_W
    ph = phase_at(elapsed_ms)
    pid = ph['phase']
    t = ph['t_ms']
    out = []

    # 1) 井道（bg_elevbelow 平铺 + 滚动）
    off = shaft_offset(elapsed_ms, direction) % TILE_H
    for col in range(TILE_COLS):
        for row in range(-1, TILE_ROWS - 1):
            out.append(_op(_asset('bg_elevbelow'), col * TILE_W,
                           row * TILE_H + off, TILE_W, TILE_H, k))

    # 2) 两侧暗壁
    for row in range(WALL_ROWS):
        out.append(_op(_asset('spr_darkelevator_l'), 0, row * WALL_H,
                       WALL_W, WALL_H, k))
        out.append(_op(_asset('spr_darkelevator_r'), LOGICAL_W - WALL_W,
                       row * WALL_H, WALL_W, WALL_H, k))

    # 3) 到顶：外景（宇宙）淡入 —— 井道压黑 + 电梯顶
    if pid in ('arrive', 'door_open', 'done'):
        a = 1.0 if pid != 'arrive' else max(0.0, min(1.0, t / 1200.0))
        out.append({'kind': 'room_fill',
                    'rect': (0, 0, int(round(vw)), int(round(vh))),
                    'color': [0, 0, 0, int(round(255 * a))]})
        out.append(_op(_asset('bg_elevtop'), TOP_X, TOP_Y, TOP_W, TOP_H, k,
                       alpha=a))

    # 4) 门扇（画在门框**后面** —— 门框开口是透明的，门扇从开口里露出来）
    p = door_closed_p(elapsed_ms)
    lx = LEAF_OPEN_L + (LEAF_CLOSED_L - LEAF_OPEN_L) * p
    rx = LEAF_OPEN_R + (LEAF_CLOSED_R - LEAF_OPEN_R) * p
    out.append(_op(_asset('spr_elevatordoor'), lx, LEAF_Y, LEAF_W, LEAF_H, k))
    out.append(_op(_asset('spr_elevatordoor'), rx, LEAF_Y, LEAF_W, LEAF_H, k))

    # 5) 门框
    out.append(_op(_asset('spr_elevatordoorframe'), FRAME_X, FRAME_Y,
                   FRAME_W, FRAME_H, k))

    # 6) 面板
    out.append(_op(_asset('spr_elevatorpanel'), PANEL_X, PANEL_Y,
                   PANEL_W, PANEL_H, k))

    # 7) 指示灯（上升时跑帧；其余拍停在 0 帧）
    fi = int(t // GEM_FRAME_MS) % GEM_FRAMES if pid == 'ascend' else 0
    out.append(_op('../elevator/spr_elevatorgem_l_%d.png' % fi,
                   GEM_L_X, GEM_Y, GEM_W, GEM_H, k))
    out.append(_op('../elevator/spr_elevatorgem_r_%d.png' % fi,
                   GEM_R_X, GEM_Y, GEM_W, GEM_H, k))
    return out


def describe(elapsed_ms):
    """一行自省文本（日志用）。"""
    ph = phase_at(elapsed_ms)
    return '电梯 %s（第 %d 拍，%.0f/%.0f ms，门合 %.0f%%）' % (
        ph['phase'], ph['index'] + 1, ph['t_ms'], ph['ms'],
        door_closed_p(elapsed_ms) * 100.0)
