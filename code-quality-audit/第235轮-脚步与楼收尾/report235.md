# 第235轮 · 脚步 SE 接线 / 「设置」过滤精确化 / 起跳闸门拒绝无副作用

> 类型：执行（用户 2026-12-28「声音就用原作那样的」+「楼你就做吧」遗留清单）
> 基线：`main` = `51bf285a`（第234轮）
> 证据：`D:/_tmp/regress235_a.txt`（全量回归输出）
> 工具：`_tools/check235.py`（37 条）

---

## 1. 走路脚步 SE（`play_footstep()` 接线）

- 第232轮把原作 `snd_step1_L.wav` 放成 `assets/sounds/footstep.wav`，但 `play_footstep()`
  **全仓零调用** ⇒ 一直是静默的。
- 新增常量 `FOOTSTEP_INTERVAL_S = 0.36`（一步的间隔；跑起来 `run_*` 按 0.7 折 = 0.252s）。
- 新增方法 `_footstep_tick(now=None)`：
  - 只在**真的在走**时出声：`is_moving` 且当前动画是 `walk_*` / `run_*`；
  - 跳跃 / 坠落 / 施法 / 拖拽 / 站着 ⇒ 不响，并清掉节拍（下次起步立刻响一声）；
  - 返回 True = 这一拍播了一声。
- 接线点：`update_movement` 的移动分支、`self.move(new_x, new_y)` 之后（与 `_last_move_speed_px_s` 同处）；
  用 `getattr(self, '_footstep_tick', None)` 兜底（老回归桩没有这个方法）。

## 2. `"设置" in title` 过滤过宽（楼诊断 · 中）

- 原：`desktop_interaction.get_all_visible_windows` 里 `if "设置" in title: return True` ——
  **任何标题里带「设置」二字的用户窗口**（浏览器标签页「设置 - Chrome」、记事本「设置说明.txt」、
  聊天窗口「系统设置讨论」…）都被当成系统窗口滤掉 ⇒ 那些窗口不建楼、宠物永远站不上去。
- 新：模块级 `is_windows_settings_window(title, class_name)` —— 只认 Windows 设置应用本身
  （UWP：类名 `ApplicationFrameWindow` **且** 标题恰为「设置」/「Settings」）。
- 过滤处改调该函数（注释里写明原写法错在哪）。

## 3. 起跳闸门拒绝前已切动画 / 吃冷却 / 计数（楼诊断 · 低）

`start_jump` 原来把下面四件事全排在 `_jump_reach_ok` **之前**：

| 副作用 | 原来的后果（被拒时） |
|---|---|
| `sound_manager.play_jump()` | 白响一声 |
| `change_animation(jump_ball)` | 摆出起跳姿势（动画被切走） |
| `last_jump_time = time.time()` | 白吃冷却（下一次真跳要等） |
| `jump_count += 1` / `needs_rest` | 白记一次数、可能提前进入「要休息」 |

- 改法：把 `play_jump()`、`change_animation(...)`、`last_jump_time` 与整段「跳跃次数 / 休息」
  挪到闸门 `return False` 之后（闸门放行才落副作用）。
- 闸门判定本身不依赖这些副作用（只用 `jump_start_pos` / `jump_target_pos` / `jump_duration` /
  `gravity` / `_max_run_px_s` / `_motion_eff`），所以顺序可换。
- 被拒的那一跳现在 = **什么都没发生**：不响、不切动画、不吃冷却、不计数。

---

## 4. 回归锁对账

| 套件 | 改了什么 |
|---|---|
| `check235`（新，37 条） | A 脚步 14 · B 「设置」过滤 9 · C 闸门无副作用 9 · D 自检 5 |
| `check232` | D5 的 `src.count('play_jump()')` 3 → 2（原先那条注释里也有一处 `play_jump()`，本轮删了该注释；真实调用仍是 2 处：`start_jump` + `_hop_mode`）⇒ `--update` |
| `check233` | C2 回显的 `(i_dir, i_lock)` 字符下标随 `start_jump` 重排而变 ⇒ `--update` |
| `run_all.py` | 登记 `check235`（套件 210 → 211） |

---

## 5. 回归

- 改前：`PASS=9130 FAIL=0 套件=210`（第234轮基线）
- 改后：**`PASS=9167 FAIL=0 套件=211`，211/211 IDENTICAL，EXIT=0**（`D:/_tmp/regress235_b.txt`）
  - 首遍（`D:/_tmp/regress235_a.txt`）：`PASS=9167 FAIL=0 套件=211`，6 个套件 DIFF —— 全是回显类键：
    `check182` / `check185` / `check186` / `check190` / `check191` 的 main.py 行号，
    `check195` 的「赋值的属性数 480 → 481」（`_footstep_tick` 里的 `self._last_footstep_t` 赋值）。
    ⇒ `--update` 这 6 个的回显基线后复跑全绿（`check190b` 顺带同批重建，sha 未变）。
  - ★ 中间一次子集跑里 `check99` 的 C3b 红过一次（`anim='idle'`），单独跑 5 次 / 全量 2 次都绿 ⇒
    判为**时序抖动**（C3b 用墙钟驱动 `update_animation` 的 400 次循环），非本轮改动引入。
