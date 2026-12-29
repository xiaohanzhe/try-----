# 第233轮 · `跳跃要求`（用户 2026-12-28 21:52 的文件）

> 类型：执行（用户 `跳跃要求` 文件，2026-12-28 21:52）
> 基线：`main` = `f5f43dfb`（第232轮）
> 证据：`D:/_tmp/regress233_b.txt`（全量回归输出，最终绿）、`D:/_tmp/regress233.txt`（首遍）
> 工具：`_tools/check233.py`（24 条）

---

## 0. 用户口径（逐字，`跳跃要求` 文件）

> 「只有在我拖拽他的时候才是默认最高层级，其他时候都按照建楼要求的来，当然，不拖拽的时候他也能在最高层级，只不过在拖拽的时候不管是在哪个层级他都会在最高层级就是了，记住，重点优化他在不同窗口间的移动衔接，不同层级的遮挡关系等等，都按照最严格的要求来，而且，他在要进入不同层级时会有动画衔接，就比如从低层窗口跳到高层窗口，要走到高层窗口边缘（预留出跳跃距离）然后跳，如果低层窗口的范围不够他走过去，那就停在低层窗口的边缘跳，但如果距离太远也就是超过3个文件夹的宽度那就不能跳过去，具体用什么动画我记得我在要求里说了，一定是面向要跳的目标窗口，走到边缘，以2D游戏跳跃的呈现轨迹运动过去。如果要跳下去，那就一样，但如果目标窗口距离他所在的窗口层数差异超过3层，那就会触发splat动画，过2s左右恢复，注意，这只是跳下去会触发的」

---

## 1. 本轮做的四件

### 1.1 拖拽时最高层级（`main.py`）

- `_apply_pet_z_order`：`if getattr(self, '_is_being_dragged', False)` ⇒
  `FloorManager.set_window_behind(hwnd, floor_manager_mod.HWND_TOPMOST)`（拖拽期间一律置顶）。
- `mousePressEvent`：置 `_is_being_dragged = True` 之后**立刻**调一次 `_apply_pet_z_order()`
  （不等 1 秒节拍）；松手时 `mouseReleaseEvent` 本来就会再调一次（那时拖拽标记已清）
  ⇒ 立刻回到建楼要求的层级。

### 1.2 3 个文件夹宽度硬上限（`main.py`）

| 常量 | 值 | 含义 |
|---|---|---|
| `DESKTOP_FOLDER_WIDTH_PX` | `75.0` | Windows 桌面图标网格格子宽（100% 缩放 ≈ 75px：48px 图标 + 文字留白） |
| `JUMP_MAX_FOLDER_WIDTHS` | `3` | 用户口径「超过 3 个文件夹的宽度就不能跳过去」 |
| `JUMP_MAX_DISTANCE_PX` | `225.0` | `= 75 × 3` |

- `_jump_reach_ok`：`abs(dx) > 225` ⇒ 拒绝，`_jump_reject = ('too_far_hard', dx, 225.0)`。
  ★ 这是**硬上限**（不是「速度不够」那种能靠助跑补上的），`_on_jump_rejected` 里不进 `_try_runup`。
- `_on_jump_rejected` 的求助元组加 `'too_far_hard'`（够不着也说一句，不静默）。
- ★ 后果：默认 `jump_duration = 1.0`、`v_walk ≈ 242 px/s` ⇒ 225px 的硬上限比「走路速度能跳的 242px」还小
  ⇒ `too_far`（助跑那条路）在默认参数下基本触发不到；助跑只在 `jump_duration` 更短时才用得上。

### 1.3 起跳面向目标窗口（`main.py`）

- `start_jump`：设完 `jump_target_pos` 之后按 `dx = target.x - start.x` 设
  `self.current_direction = 'right' / 'left'`（写在 `_lock_jump_velocity` 之前 ⇒ 起跳那一刻就面向目标）。

### 1.4 向下跳 > 3 层 ⇒ splat（约 2s 恢复）（`main.py`）

- 新增模块级纯函数 `_jump_down_splat_drop(jump_z_diff)`：
  `platform_height` 每层 +5 ⇒ 层数差 = `(-jump_z_diff) / 5`；`jump_z_diff >= 0`（向上 / 平跳）⇒ 0。
- `handle_jump` 落地分支：`_drop_layers > 3.0` ⇒
  `_fall_reason = 'jump_down_far'` → 清起跳标记 → `trigger_splat()`（走 `handle_fall` 的分阶段流程）。
- `FALL_SPLAT_HOLD['jump_down_far'] = 2.0` ⇒ splat 阶段停留 2 秒，然后 dazed(1.0s) → recovering(1.5s)。

---

## 2. 没做的（诚实说）

- **「走到高层窗口边缘（预留出跳跃距离）然后跳」/「低层窗口范围不够就停在边缘跳」**：
  没有做「先走到起跳点再跳」的状态机。现状是：宠物走到**跨进新楼层可见区域**那一刻
  `_start_climb_transition` 直接起跳，而「预留跳跃距离」体现在**落点选择**上
  （`CLIMB_HORIZONTAL_RUN = 90px` / `CLIMB_MIN_RESERVE = 24px`，第18轮）；
  真的「不够走过去」时是 `_try_runup` 退后助跑（第164轮）。
- 「不同窗口间的移动衔接 / 不同层级的遮挡关系」：沿用第178/179轮（按屏幕 Y 排序 + 站在谁上面优先）
  与第232轮（站在窗口上时锚点 = `GW_HWNDPREV`）的既有实现，本轮**没有**再改。
- 「以 2D 游戏跳跃的呈现轨迹运动过去」：既有 `handle_jump` 的抛物线弹道（第166轮锁存横向速度）就是，
  本轮没动。

---

## 3. 回归锁对账

| 套件 | 改了什么 |
|---|---|
| `check233`（新，24 条） | A 拖拽 5 · B 硬上限 7 · C 朝向 2 · D splat 6 · E 自检 4 |
| `check164` | B4b 改成「超 225 ⇒ too_far_hard」+ 新增 B4c「150px/T=0.5s ⇒ 仍是 too_far」；B6 的夹具改 T=0.5s（否则 dx 会撞上硬上限）（`--update`） |
| `run_all.py` | 登记 `check233`（套件 208 → 209） |

---

## 4. 回归

- 改前：`PASS=9052 FAIL=0 套件=208`（第232轮基线）
- 改后：**`PASS=9077 FAIL=0 套件=209`，209/209 IDENTICAL，EXIT=0**（`D:/_tmp/regress233_b.txt`）
  - 首遍 `PASS=9077 FAIL=0 套件=209` 但 5 个套件 DIFF（`check182/185/186/190/191`）：
    全是 main.py 变长后的行号回显 ⇒ `--update` 后复跑全绿。
