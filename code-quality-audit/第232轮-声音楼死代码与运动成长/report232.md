# 第232轮 · 声音 / 楼 / 死代码 / 运动成长

> 类型：执行（用户 2026-12-28 裁定「7，该删的就删」「声音就用原作那样的」「楼你就做吧」「12,那就做」）
> 基线：`main` = `44466996`（第231轮）
> 证据：`D:/_tmp/regress232_b.txt`（全量回归输出，最终绿）、`D:/_tmp/regress232.txt`（首遍）
> 工具：`_tools/check232.py`（23 条）

---

## 1. 楼（子代理诊断的 3 条，真机语义实测过）

### 1.1 高 1 · 站在窗口上时锚点反了（`floor_manager.get_insert_after_hwnd`）

Win32 的 `hWndInsertAfter` 是「排在它**前面**（上面）」的窗口 —— 传谁，宠物就插到谁**后面**。
原实现站在窗口 A 上时直接 `return A` ⇒ 宠物被**自己站的那块板**挡住。

- 实测（`D:/_tmp/zorder_probe.py`，三个真窗口）：
  `SetWindowPos(P, A)` ⇒ P 在 A **下面**；`SetWindowPos(P, GetWindow(A, GW_HWNDPREV))` ⇒ P 在 A **上面**。
- 改法：站在窗口上 ⇒ 锚点 = `GetWindow(A, GW_HWNDPREV)`（A 上面那一个）；它已经是 z 序最前 ⇒ `HWND_TOP`。
- 新增常量 `GW_HWNDPREV = 3`（本模块不引入 win32con，与 `GW_HWNDNEXT` 同规）。
- `check179` 的 A1 / C1 / D1 / D3 与 `_W32` 桩（加 `GetWindow` + `C_HWND`）跟着改口径。

### 1.2 高 2 · 坠落已开始却又把 `current_floor` 写成落点层（`check_window_movement`）

`if new_h < old_h:` 里 `start_falling()` 之后**没有 return**，紧接着 `self.current_floor = new_floor`
⇒ 把「当前楼层」改成落点那一层，而 `get_drop_destination` 拿 `current_floor` 当起点
⇒ 跳过第一块楼板。改法：`start_falling(...)` 之后立刻 `return`。

### 1.3 中 · 弹跳地面每次下沉 32px（`update_bounce`，第226轮回归）

`ground_y = self._fall_ground_y(start_pos.y())` 每帧现算，而 `start_pos` 每次触地都被改写成
`ground_y` ⇒ 下一跳的「起点」就是上一跳的地面 ⇒ 地面每次下沉 32px（落差投影），弹三下就沉到屏幕底下。
改法：**只在起跳那一刻算一次**，存进 `_bounce_params['ground_y']`。

---

## 2. 运动成长（`move_ok` 接线）

`motion_profile.EXP_MOVE_OK = 4.0`（「一次跨场景移动走完」）第165轮就定义了，但全仓**零调用**（死常量）。
`_npc_roam_tick` 的 `moved` 循环里补上 `self._motion_note_practice('move_ok', npc_id=nid)`。

---

## 3. 死代码（「7，该删的就删」）

| 删掉 | 依据 |
|---|---|
| `_apply_scale_to_scene` | 全仓零调用（第137轮就登记为「疑零调用」） |
| `move_to_edge_and_shrink` | 全仓零调用 |
| `_is_thrown` 分支 + 属性赋值 | `start_falling(is_thrown=False)` 默认 False，4 个调用点都没给这个参数 ⇒ 永远走不到 |

`check162` 跟着改：C5 `_desktop_ground_y` 调用点 2 → 1；C7 从「甩飞落点逐帧重算」改成
**负控制**「`_is_thrown` 分支 0 处」。

★ `take_results()`（`npc_errand.py`）**没删**：`result_of()` 必须跨拍存活（check152 A5 钉着
「办完的结果撤不回来」），在 tick 里 `take_results()` 会把 `done` 清空 ⇒ 那条锁会红。
它留在机制层当 API，**裁定：留**（不是死代码，是「宿主不消费的 API」）。

---

## 4. 声音 = 原作 SE

- 盘上原有：`snd_spellcast.wav`（88364 B）、`snd_splat.wav`（55084 B）—— 与 E 盘备份里的原作文件
  **字节数一致**（本来就是原作 SE）；`txtralsei.ogg` 也是原作文本音。
- 补上（从 `D:/EdriveBackup_20261108/项目文件夹/deltarune/音效/` 复制，**零改字节**）：
  - `jump.wav` ← `2audiogroup_default/snd_jump_bc.wav`（194952 B）
  - `footstep.wav` ← `4audiogroup_default/snd_step1_L.wav`（302444 B）
- 接线：`start_jump` 与原地小跳（`_hop_mode`）各调一次 `self.sound_manager.play_jump()`。
  ★ `play_jump()` / `play_footstep()` 第51轮就写好了，但文件一直不在盘上 ⇒ 静默。
- ⚠️ **`play_footstep()` 仍未接线**（`update_movement` 太大，本轮不动；文件已就位）。

---

## 5. 回归锁对账

| 套件 | 改了什么 |
|---|---|
| `check232`（新，23 条） | A 楼 7 · B 运动成长 4 · C 死代码 3 · D 声音 5 · E 自检 4 |
| `check179` | A1 / C1 / D1 / D3 锚点口径改成「所站窗口上面那一个」；`_W32` 桩加 `GetWindow` + `C_HWND`；B1 的 AST 判据改成认 `_prev`（`--update`） |
| `check162` | C5 `_desktop_ground_y` 调用点 2 → 1；C7 改成负控制「`_is_thrown` 分支 0 处」（`--update`） |
| `warm58` | C6b 回显的 `singleShot` 回调表里 `_move_step` 没了（它就在被删的 `move_to_edge_and_shrink` 里）（`--update`） |
| `check182/185/186/190/191/195` | main.py 变短后的行号回显 + `__init__` 赋值属性数 480→479（`--update`） |
| `run_all.py` | 登记 `check232`（套件 207 → 208） |

---

## 6. 回归

- 改前：`PASS=9029 FAIL=0 套件=207`（第231轮基线）
- 改后：**`PASS=9052 FAIL=0 套件=208`，208/208 IDENTICAL，EXIT=0**（`D:/_tmp/regress232_b.txt`）
  - 首遍 `PASS=9052 FAIL=0 套件=208` 但 6 个套件 DIFF（`warm58/check182/185/186/190/191/195`）：
    全是 main.py 变短后的行号回显 + `_move_step` 回调消失 + 属性数 480→479 ⇒ `--update` 后复跑全绿。

---

## 7. 遗留 / 诚实说明

- 子代理诊断的 5 高 8 中 4 低里，本轮只做了 **高 1 / 高 2 / 中（弹跳地面）** 三条；
  其余（`_index_of_floor` 的 `i==0` 跳过最高活楼层 —— 被第34轮 B2 锁死、2.0s 轮询太慢、
  走出窗口边缘原地横跳 90px、`walk_induced` 误判、跳跃穿透用旧楼层、`handle_jump` 穿透检查用整块 rect、
  `get_jump_destinations` 向上候选过滤使 left/right 成死代码、楼层归属用左上角而非脚底、
  关唯一窗口不 splat、`"设置" in title` 过滤过宽、低 4 条）**未做**。
- 用户 2026-12-28 21:52 的 `跳跃要求`（拖拽默认最高层级 / 跨层走到边缘预留跳跃距离再 2D 跳跃轨迹 /
  超 3 个文件夹宽度不能跳 / 向下跳层数差超 3 层 splat 约 2s 恢复）**未做** —— 那是新需求，不是本轮范围。
- `play_footstep()` 未接线（文件已就位）。
- 高 1 的修法在真机窗口上实测过 z 序语义（`D:/_tmp/zorder_probe.py`），但没有在真机上跑桌宠验证观感。
