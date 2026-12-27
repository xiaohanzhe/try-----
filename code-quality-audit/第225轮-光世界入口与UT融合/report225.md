# 第225轮 · 光世界入口 + UT/UTY 融合 + Outertale 电梯

> 类型：执行（用户口述裁定 + 方案批准）
> 基线：`main` = `d4120503`（第224轮）
> 证据：`_evidence/`（`uty_doorinst65.json`、`check225_run.txt`、`regress_after.txt`）
> 工具：`_tools/apply225.py`（`--check` / `--write`，幂等）、`_tools/check225.py`（47 条）

---

## 0. 用户口径（逐字）

- 「ut和ot我是想做的放在ut地图里面的」
- 「ot是宇宙世界观的，所以，把他的入口做一个有很长的上升电梯的动画的效果好让我知道那很高」
- 「把三角符文各个章节根据原作用光世界串联起来」
- 「不是啊，那个各个章节在原作里的光世界都有属于各自入口的触发点，你按照那样做」
- 「ut和uty就和ut原作融合即可」
- 「对了，暗世界和光世界的连接可能吞掉一些光世界的场景，所以，当光世界的相对应入口可以独立做出来一个暗门放在那，这样保留了光世界，也不至于进不去暗世界」
- 「ok，对了，有些触发点是在光世界对应场景的入口，所以，把他适当的挪个地方，以不至于挡着玩家」

---

## 1. 改了什么

### 1.1 数据侧（`apply225.py --write`，幂等；`--check` 复跑统计一致）

| 文件 | 变化 |
|---|---|
| `ralsei_pet/assets/scenes/_routes.json` | 2843 → **3302** 条（+459，priority **9111~9569** 连续无洞） |
| `_zone.ch1.hometown.json` / `_zone.ch3.home.json` / `_zone.ch4.home.json` / `ch2.kris_room.kris_s_room.json` / `ch5.kris_room.kris_s_room.json` | 各补 1 扇 `obj_dark_door`（sprite `objs/spr_darkdoor_0.png`，落点避开门口 ≥40px） |
| `ralsei_pet/assets/scenes/_extra_ops.json`（**新文件**） | 239 场景 / 463 条：电梯外景 6 件 ×2 处 + 虚拟门贴图（只画不交互的叠加层） |
| `ralsei_pet/assets/elevator/_link.json` | `wiring.status` `spec_only` → **`wired`**（`wired_round=225` / `wired_by` / `wired_how` / `not_yet=[]`） |

新段 459 条分账：

| 族 | 条数 | priority | 说明 |
|---|---|---|---|
| `light_entry` | 6 | 9111~9116 | 五章各一条「光世界 → 暗世界」原作触发点（ch1 两条：校门 → 储物间 → 暗世界） |
| `uty_doorway` | 441 | 9117~9557 | 第65轮 `uty_topology65.json` 的 444 条 resolved 边 **去掉 3 条自环**；门坐标取第65轮实例表 |
| `uty_link` | 10 | 9558~9567 | UT↔UTY 5 对（遗迹/雪镇/瀑布/热域/新家）双向 |
| `elevator_link` | 2 | 9568~9569 | `ut.rooms.room_area1` ↔ `outertale.wastelands.w_start`（up / down） |

光世界入口 6 条：

| 章 | 场景 | 门对象 | 目标 |
|---|---|---|---|
| ch1 | `ch1.hometown.schooldoor` | `obj_darkdoor`（**既有**，原作就是它） | `ch1.hometown.insidecloset` |
| ch1 | `ch1.hometown.insidecloset` | `obj_dark_door`（新放） | `ch1.dark_world.dark1` |
| ch2 | `ch2.kris_room.kris_s_room` | `obj_dark_door`（新放） | `ch2.cyber_field.dw_cyber_intro_1` |
| ch3 | `ch3.home.torhouse` | `obj_dark_door`（新放） | `ch3.tv_world.dw_tv_cutscene1g` |
| ch4 | `ch4.home.torhouse` | `obj_dark_door`（新放） | `ch4.dark_sanctuary.dark_sanctuary_1_atrium` |
| ch5 | `ch5.kris_room.kris_s_room` | `obj_dark_door`（新放） | `ch5.dark_world.dark_world` |

### 1.2 代码侧

- **`ralsei_pet/modules/elevator_ride.py`（新模块，216 行）**：`PHASES`（door_close 800 / ascend 72000 /
  arrive 1200 / door_open 800）、`TOTAL_MS=74800`、`SHAFT_H=4320`（60px/s × 72s）、`phase_at` /
  `door_closed_p` / `shaft_offset` / `plan_ride(elapsed_ms, view_w, view_h, direction)` / `describe`。
- **`ralsei_pet/modules/item_interact.py`**：`KIND_LABEL['elevator']='电梯'`、
  `PROP_CLASSES['obj_elevator']={'kind':'elevator','in_data':True}`、`build_props(..., on_ride=None)`、
  `VIRTUAL_DOOR_KINDS=('uty_doorway','uty_link')`、`ELEVATOR_KINDS=('elevator_link',)`、
  `_route_edges_of_kind` / `_door_xy_of` / `build_virtual_doors` / `build_elevator_props` / `ElevatorProp`。
- **`ralsei_pet/src/main.py`**：`_elevator_ride_start` / `_advance_elevator_ride` / `_load_extra_ops` /
  `_inject_extra_ops`；`_rebuild_item_props` 传 `on_ride=self._elevator_ride_start`；
  `update_movement` 每帧推进；`_update_scene_layer` 乘坐中整段替换 plan、平时注入叠加层。

### 1.3 回归锁对账（引账不调数）

| 套件 | 改法 |
|---|---|
| `check71` G8 | 翻面：`wired` / `not_yet` 空 / `wired_round==225` / `wired_by` 非空 |
| `check122` / `check123` / `verify_routes_order44` C1b | UT 选择器收窄为「两端都以 `ut.` 开头」 |
| `verify_scene_route_original` | 新增 `_KIND_225` / `_r225_bad` / `_n225` + C3a23（逐族样本）+ C3a24（正负控制） |
| `check173` / `check174` | `MAN_225 = 5`（五章各 1 扇 `obj_dark_door`） |
| `verify_objects44` | `MAN_225 = 5` / `MAN_225_EXTRA = 5`（C2/C3 守恒账 + 标签） |
| `check149` A1 | 登记 `_advance_elevator_ride: ['switch']`（电梯到点兜底直切，与 `request_scene_transition` 文档同口径） |
| `check105` D2e/D2e2 | ut 段收窄为 ut 内部边（525 条不变）；新增 **D2e3** 守 ut 场景上的 6 条跨作品边 |
| `check_objs121` B2b | `_routed_doors()` 只算 ut 内部边；新增 **B2c**：6 条跨作品边真建得出虚拟门/电梯（不是幽灵规则） |
| `verify_items48` E3 | 虚拟物件类 `obj_elevator` 单独记账；新增 **E3c** 正/负控制（建得出 1 部 / 没接 `on_ride` ⇒ 0 部） |
| `check170` D2c | 第225轮 459 条手工边**按段登记**（区间 9111~9569 + 四族 kind + 条数） |
| `check172` C5/C5c/E2 | 排除第225轮四族出"零影响"分母；新增 **C5c**（UTY 152 个多候选组全有门坐标、按坐标逐条挑得出唯一）；E2 排除 `light_entry`；修掉报错格式化 `k`→`_k` 的 NameError |
| `check175` C2~C4 | ch2/ch5 两个独立场景文件显式记账：去掉 `obj_dark_door` 后 `h_rest` == 第175轮快照，行数/字节 = 快照 + rid 行 + 物件块 |
| `check176` B3 | `EXPECT_185 = 2 + 11 + 459` |
| `check181` D8 | `obj_darkdoor` 已接线（`con == 25` 分支）⇒ 从"有 goto 却未接线"白名单移除 |
| `check183` / `check184` / `check185` / `check186` | 各叠一笔 `_ADDED_225 = 459` 新账（历史读数 2830/2831/2832/2843 不动） |
| `check216` A9/A11 | 门图可达并集 328 → **365**、单人最大 60 → **66**（asgore 经光世界入口进暗世界） |
| `check221` A4 | 非 oneshot 段 2423 → 2423 + 459 |
| `run_all.py` | 登记 `check225`（套件 201 → **202**）+ desc 同步 |

### 1.4 本轮修掉的 bug

1. **`main._load_extra_ops` 缺 `import json`** ⇒ 每帧一条 `WARNING _extra_ops.json 读取失败…name 'json' is not defined`
   （叠加层整轮不生效）。已补 `import json`，警告消失（check67/89/99/round8_anim 的 DIFF 随之消失）。
2. **3 条 UTY 自环边**（`rm_snowdin_07_yellow` / `rm_dunes_07` / `rm_flashback_01` 的 `obj_doorway`，
   `nextroom` 指回自己）：原作 `room_goto(同一间)` = 重开房间，本项目 `switch(同一间)` 玩家看不出任何变化
   ⇒ 落成虚拟门就是"按了没反应"的假门。**不生成路由、不画门贴图**（459 而非 462；`_extra_ops` 239 场景 / 463 条）。
3. **`check172` 报错格式化 `NameError: name 'k' is not defined`**（`_k` 写成 `k`，只在 C5 判红时才触发）—— 已修。

---

## 2. 回归结果

- 改前基线（第224轮）：`PASS=8771 FAIL=0 套件=201`。
- 改后全量（`_evidence/regress_after.txt`）：**`PASS=8825 FAIL=0 套件=202`**，**202/202 IDENTICAL**。
- 单套件：`check225` **47 PASS / 0 FAIL**（`_evidence/check225_run.txt`）。
- `apply225.py --check` 复跑：`route_add=459 / route_total=3302 / self_loop=3 / link_already=1`（幂等）。

---

## 3. 已知边界 / 不做

- **UTY 连通性**：441 条内部边只连成 **11 个连通块**（最大 128 间）。从 `ut.rooms.room_ruins1`
  只能走到 `rm_ruins00`~`rm_ruins04`（5 间）—— 这是第65轮拓扑证据的现状，不是本轮漏做。
- **47 条 unresolved 边**（`to: null`，no-rule）不生成（第65轮口径：证据不足不猜）。
- **3 条自环边**不生成（见 §1.4-2）。
- **ch2/ch3/ch5 光世界入口的 GML 条件分支未确认**（E 盘 UTMT 反编译卡 I/O）：依据是第42轮 `conn42b`
  的 `room_goto` 证据（`obj_krisroom_Step_0`→`room_dw_cyber_intro_1`；`obj_ch3_couch_video_Other_70`→
  `room_dw_tv_cutscene1g`；`obj_room_krisroom_Step_0`→`room_dw_garden_intro`）。
- **`obj_darkdoor` 只接了 `con == 25` 一支**（校门 → 储物间）；其余剧情分支仍未接。
- **电梯外景装配**（vertical_stack 总高 312 > 房间 260，leg 与 bottom 叠 13px）与电梯内部动画布局
  均为本项目设计（`_link.json` 已注明 derived_by）。
- **NPC 门图可达并集 328 → 365**（asgore 66）：新边带来的预期后果，`check216` A4~A8 仍逐条过。

---

## 4. 真机验证点

- 启动桌宠：`ch1.hometown.schooldoor` 的暗门 → `insidecloset` → `ch1.dark_world.dark1`。
- `ut.rooms.room_area1` 按 E 坐电梯 → 74800ms 四拍动画（门合 800 / 上升 72000 / 到顶 1200 / 门开 800）
  → `outertale.wastelands.w_start`；回程同一条 link 反向。
- `ut.rooms.room_ruins1` 的 `obj_uty_door` → `uty.rooms.rm_ruins00` → … → `rm_ruins04`。
- 日志：`电梯乘坐开始 ⇒ outertale.wastelands.w_start（方向 up，总时长 74800 ms）`。
