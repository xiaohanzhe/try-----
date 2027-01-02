# 第244轮 · 全量审查后的第二批 bug 修复（main.py 中危 10 处）

> 类型：执行（用户 2027-01-01「先修理一轮 bug，全量审查一遍」）
> 基线：`main` = `7df09934`（第243轮）
> 证据：`D:/_tmp/regress244_full.txt`（全量回归输出）
> 工具：`_tools/check244.py`（46 条）

第243轮修了 main.py 最硬的 8 处；本轮继续把**审查报告里 main.py 中危那批**里
"读错属性 / 传错类型被 except 吞掉"这类静默失效一次清掉（10 处，全在 `main.py`）。
modules 层（遗忘曲线重复衰减 / UTC 时段 / consent 流程等）留下一轮。

---

## 1. 本轮修的 10 处

| # | 位置 | 问题 | 修法 |
|---|---|---|---|
| 1 | `_npc_scene_of` | 无参调 `_npc_scene_roster()`（它**必须传 `scene_id`** 且返回 **list**）⇒ `TypeError` 被 `except` 吞掉 ⇒ **恒 None**（"附身要求同场景"的校验形同虚设） | 委托 `_npc_roam_scene_of(npc_id)`（驻留覆盖优先、回落 `book.scene_of` —— 全仓"他现在在哪"的唯一口径；轻桩没有它 ⇒ 返 None 不炸） |
| 2 | `npc_placement_tick` | `bond.resolve(ba.pos, bb.pos, ...)` 传的是**绑定方法**（`Body.pos` 是方法）⇒ `float(pos_a[0])` TypeError 被外层 `except` 吞掉 ⇒ **结对永远不动**（也不转朝向） | 传 `ba.pos(), bb.pos()` |
| 3 | `_npc_anchor_pos` | 房间分支 `return b.pos`（绑定方法）⇒ 调用方解包 / 下标 TypeError 被上层吞掉 ⇒ 锚点静默退回 `(0,0)` | 调 `b.pos()`（callable 判断；兜底 `(b.x, b.y)`；异常回 `(0.0, 0.0)`）；桌面分支不动 |
| 4 | `_npc_body_center` | `Body` 既没有 `center` 也没有 `rect`（`__slots__` 里没有这两个名字）⇒ 两次 `getattr` 都拿 None ⇒ **恒 None** ⇒ `_npc_relative_positions` / 生活块【你周围】永远空 | 读 `pos()`（兜底 `x`/`y`，异常 None） |
| 5 | `_npc_life_gate` | 读宿主上**从不写入**的 `_ai_inflight` / `is_dragging` ⇒ "模型忙 / 正在拖拽"两条让路条件形同虚设 | 同时看 `dialogue_ui._ai_inflight` 与 `is_dragging_mouse` / `_is_being_dragged`（`_busy` 保留，全仓仍无写入方） |
| 6 | `_on_scene_switched_npc` | `board is None or registry is None` 一起 return ⇒ `FollowerBoard` 降级为 None 时**连 `_npc_seed_bodies(scene_id)` 都跳过**（新场景没居民、旧场景 NPC 残留） | 只在 `npc_registry is None` 时 return；board 为 None 只跳过 `board.tick` 与 follow-ask 循环，站位照常重建 |
| 7 | `_npc_errand_tick`（dropped） | 差事被门控作废时**漏 `roam.drop`**（finished / cancel 都有）⇒ 他被钉在去不了的场景里直到驻留到期（默认 180s） | dropped 循环里补 `roam.drop(nid)`（try/except，先 drop 再记"去不了"） |
| 8 | `_npc_interact_actor_room_xy` | docstring 说"灵魂不可见时用桌宠本身"，实现却直接 `return None` ⇒ 房间内收起灵魂后 Z/E 交互全哑 | 灵魂不可见时取桌宠窗口中心（`pos() + w/2, h/2`）走同一条 `screen_to_room` 映射（与 `_pet_target_rect` 同口径） |
| 9 | `_floor_entry_plan`（桌面 + 四条边） | `land` 是**宠物左上角**（`_visible_landing` 按点吸附、`_land_cx = land.x() + w//2` 也按左上角算），却把**中心**填进另一半坐标（`x = center.x` / `y = center.y`）⇒ 落点整只偏半个身宽 | 桌面分支 x 改 `ralsei_rect.left()`；四条边用 `_land_x = left()` / `_land_y = top()`（不用 `center() - w//2`：`QRect.center()` 整数除会少 1px） |
| 10 | `DESKTOP_PARTY_OFFSETS` | 3 元组 + `(i + 1) % len` ⇒ 第 3 个跟随者（i=2）落到下标 0 = `0.0`，正好**叠在桌宠锚点上** | 补第 4 位 `(0.0, -44.0, 44.0, -88.0)` ⇒ 三个跟随者 −44 / +44 / −88 |

## 2. 回归锁对账

| 套件 | 改了什么 |
|---|---|
| `check244`（新，46 条） | A `_npc_scene_of` 4（源码 + 委托 + 真跑 `_npc_roam_scene_of` + 轻桩负控）· B 结对 4（含真 Body 走近/朝向 + 传绑定方法必 TypeError 的原 bug 实证）· C 锚点 5（真 Body / 鸭子类型兜底 / 不在场 / 桌面分支）· D 身体中心 4（含 `_npc_relative_positions` 真跑）· E 让路闸 6（三种真位 + 原有条件负控）· F 切场景钩子 4（board=None 仍重建 / 注册表也没有不重建 / board 在场 tick+follow-ask）· G 差事作废 3（假宿主真跑：drop+abort+记一句；放行负控不 drop）· H 交互发起者 4（桌宠兜底真值 / 灵魂优先 / 无房间矩形 ⇒ None）· I 落点 5（桌面 + top/left/right/bottom 各一条）· J 站位 3（偏移互异非 0 + 行为 [456, 544, 412]）· K 自检 4 |
| `check230` | 回显：D11 的 `bond.resolve` / `reset_facing` 源下标（插了注释行后位移，顺序断言仍绿） |
| `check241` | 回显：B1/B2/B3/B5/B8 的落点坐标 —— left/right 的 y 435 → 400（= `top()`）、top 的 x 567 → 500（= `left()`）；断言本身（edge / 可见性 / 左缘 x=410）全部原样通过 |
| `check182/185/186/190/191` | 回显：main.py 行号（+39 行注释/代码后整体后移） |
| `run_all.py` | 登记 `check244`（套件 219 → 220） |

## 3. 回归

- 改前：`PASS=9316 FAIL=0 套件=219`（第243轮基线）
- 改后：**`PASS=9362 FAIL=0 套件=220`，220/220 IDENTICAL，EXIT=0**（`D:/_tmp/regress244_full.txt`）
  - 子集 1（`D:/_tmp/regress244_sub1.txt`，30 套件）：`check230` / `check241` 两处回显 DIFF ⇒ 核对语义未变后 `--update`。
  - 子集 2（`D:/_tmp/regress244_sub2.txt`，20 套件）：`check182/185/186/190/191` 行号回显 DIFF ⇒ `--update`。

## 4. 下一批（未做，留档）

- **modules 层**（第245轮候选）：`memory_system.py` 遗忘曲线对已衰减 `strength` 重复相乘（每 10s `update_stats→forget_cycle` 二次衰减）· `npc_intent`/`npc_roam` 时段按 UTC 取小时（Asia/Shanghai 偏 8 小时）· `npc_roam` 关掉 `NPC_AUTONOMOUS_MOVE` 后旧档 `stays` 仍生效 · `dr_textbox.paint_dark_box_scaled` 二次缩放 · `possession`/`escort` 同意流程无产品 `grant()/refuse()` 调用点 · `scene_controller` `ctx['mood']` 恒 None。
- **main.py 剩余**：`_climb_approach_tick` 前探用左上角 vs 脚底 · 落点可见性校验左上角 vs 脚底 · 小憩判定排在物理分支前 + `enter_sleep_mode` 清理不全 · 聊天不刷新 `last_interaction_time` · 娱乐罐头在对话中插入 · 惊讶小跳改全局 `jump_duration` · 就寝窗口 `[target, target+10min]` · `handle_gravity_fall`/`_fall_ground_y` 三处 `get_drop_destination` 仍传左上角 · 剧情标记不落盘 · `travel_to_scene` 过渡中回落同步切换 · `_item_enter_scene` 无过渡动画 · 电梯到点不走 `_travel_feedback_done` · `snd_squeak` 播放器方法不存在 · 虚拟屏负坐标原点映射 · `npc_speak` 的 `transmit` 重复/署名。
