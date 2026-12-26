# 第215轮 · NPC「无法自主移动 + 不在各自世界场景生成」· 诊断报告 + 方案（待批）

> 类型：**诊断轮**（只出报告与方案，**未改产品代码**）。`git status` 干净；探针脚本只在 `D:/_tmp/probe215_npc.py`，未进仓库。
> 取证方式：真机起 `C:\Python311\python.exe ralsei_pet/src/main.py`（pid 52692，当前场景 `scene_id='desktop'`），只读枚举本进程顶层窗口（hwnd/rect/visible）、`PrintWindow` 抓小窗、读 `D:\RalseiMemory\npc_life.json`、读 `D:\RalseiMemory\logs\ralsei_pet.log` 与本次启动 stdout 重定向 `D:\_tmp\probe215_start.log`。
> 原始记录：`_evidence/probe215_evidence.txt`。回归基线：7 套件 `PASS=751 FAIL=0` 全 IDENTICAL（见 §5）。

---

## 1. 实测到的事实

### A. 桌面场景：窗口层 **没有**任何 NPC 体型窗

启动后逐窗枚举（共 7 个顶层窗）：

| 窗口 | 尺寸 | 说明 |
|---|---|---|
| `Ralsei Pet` | 153×104 | 桌宠本体 |
| 对话 UI | 620×255 | 启动后 hidden |
| 场景层 | 2560×1600 | 桌面 4 扇门的画布 |
| 灵魂 | 24×24 | `soul_overlay` |
| 托盘 / IME | — | 常驻隐藏窗 |
| **44×58 小窗 ×1** | 44×58 | **幽灵**（不是 NPC） |

★ 那个 44×58 的小窗是**幽灵**：`ghost_overlay.py L103-107` `GHOST_NATIVE_W=22.0 / GHOST_NATIVE_H=29.0 / GHOST_SCALE=2.0` → 22×2.0=44、29×2.0=58 逐值吻合；日志同时写着 `幽灵定点在 模式=follow alpha=0.000 档=dim`。它跟着桌宠走（多次采样中 rect 始终 = 桌宠 rect + 固定偏移）。

**⇒ 「NPC 全部在桌面上生成」按窗口层不成立：桌面场景上 NPC 体型窗 = 0。**
桌面 roster 的判据是 `_npc_desktop_roster()`（main.py L4411）= `DESKTOP_ALLOWED_IDS ∩ npc_followers.is_following()`，启动时 `FollowerBoard` 为空 ⇒ 桌面 roster 为空。

### B. 但 34 个 NPC 全部**不在自己家**，且一半跨了作品

`_placement.json` 34 条站位（全是 ch1~ch5 的真实房间，**没有一条是 desktop**）。读 `npc_life.json` 的 `roam.stays`（34 条）：

- **在家 0 人 / 不在家 34 人**；同作品 17 人、**跨作品 17 人**（`ut.rooms.room_start` / `uty.rooms.rm_intro` / `oneshot.barrens.Blue` / `outertale.wastelands.w_start`）。
- 停留时长 `until - since` 全是 **180 秒**（= `npc_roam.MIN_DWELL_SECONDS`）。
- 原因分布：`visit_friend_away` 17、`wander` 8、`no_favorite_reachable` 5、`home_unreachable` 3、`unknown_place` 1。
- 例：`ralsei` 家在 `ch2.ralsei_room.dw_ralsei_castle_front` → 实际在 `oneshot.barrens.Blue`；`kris` 家在 `ch2.my_castle_town.dw_castle_rooms_kris` → 在 `ut.rooms.room_start`；`susie` 家 `ch2...susie` → 在 `oneshot.barrens.Blue`。

### C. 挪窝日志：**每 30 秒都有 2~13 人被重新洗牌，目的地只会是 9 个「章节入口」**

本次启动 23:39~23:49 的日志共 **172 条** `NPC X 自己挪到了 Y`（第 1 拍 34 人全员重决策），去重后目的地 **恰好 9 个**：

```
ch3.dark_world.dark_world      x27      ut.rooms.room_start        x23
uty.rooms.rm_intro             x20      oneshot.barrens.Blue       x20
ch2.kris_room.kris_s_room      x19      ch4.kris_room.kris_s_room  x18
ch1.kris_room.kris_s_room      x17      outertale.wastelands.w_start x16
ch5.kris_room.kris_s_room      x12
```

★ 这 9 个 = `scene_controller._entry_scenes()` 每章取 1 个「代表场景」的**跨章/跨作品入口**（桌面章只有 `desktop` 自己 ⇒ 同章段为空，只剩这 9 个）。9 个里有 4 个属于别的作品（ut / uty / oneshot / outertale）。

### D. 对照：用户 22:34 进门到 `ch1.hometown.town_mid` 后

日志 22:34:40~22:35:40：**30 次**挪窝，目的地 **24 个**，是 `ch1.*` 的**随机房间**（castle_outskirts、beach、flowershop_2f、hospital_lobby、hospital_room2、alphysalley、town_krisyard、diner…）+ 9 个章节入口（含 `ut.rooms.room_start`）。同样没有一个人被选回自己家。

### E. 场景内「不动」是模式设计

`_placement.json` 84 条站位：`stand 77 / patrol 4 / pace 3`。`npc_placement.Body.step()`（L479）：`mode == MODE_STAND` 直接 `return False`。即 **34 个有站位的人里只有 7 个（4 patrol + 3 pace）在场景里会走动**；其余 27 人静止是照原作的设定。而 `roam` 的「自主移动」并不产生场景内位移：它只改 `npc_life.json` 的 `stays`，再 `_npc_seed_bodies(当前场景)` 重建——**瞬移换场**，没有走路动画（`_npc_seed_bodies` 还会把 `_npc_bodies_moved` 清空为 `[]`，L4470）。

---

## 2. 已排除的可能

| # | 假设 | 反证 |
|---|---|---|
| 1 | 自主移动开关没开 | 日志：`NPC 自主移动：**开**（驻留层已启用）`；`NPC_AUTONOMOUS_MOVE=True`（L3554），30s 节拍在跑（172 条挪窝日志） |
| 2 | 34 人没有"家"、placement 里 scene 全是 null | `_placement.json` 34 条 `scene` 都非空且都是 ch1~ch5 真实场景；只有另外 50 条「家条目」`scene=None`（且 `_npc_roam_roster()` L6991 已排除它们，不入 roam 候选池） |
| 3 | 桌面 NPC 白名单逻辑把所有人放上桌面 | `_npc_desktop_roster()`（L4411）要求 `is_following`；启动时 FollowerBoard 为空；实测桌面 NPC 窗 = 0（44×58 那个是幽灵） |
| 4 | `npc_followers` 有残留、导致有人站桌面 | `FollowerBoard` 是运行时状态、不落盘；窗口枚举里无第二个 NPC 体型窗 |
| 5 | 场景层画布把 NPC 画进了 2560×1600 全屏窗 | NPC 本体走 `NpcBodyLayer` 每人一个 `BodyWindow`（`npc_body_render.py`）；场景层只画门/物件（第1帧指令 `obj数=4`） |
| 6 | 世界门控（`world_gate`）把 34 人挡在自家之外 | 门控只在**出 roster**时按「玩家当前 world」筛；desktop 场景下 `_current_world()` 走 `world_of_scene` → `overrides.desktop`（未必为 dark）——不是"人不来"的原因；真正原因是 roam 没把人放回家（见 §3 R1） |
| 7 | `_npc_roam_reachable()` 返回空 ⇒ 没人有地方去 | 返回非空（9 个入口），且日志证明每天都在用 |
| 8 | `npc_roam.step` 的 `decide_fn` 注入参数错了（如第87轮 lambda 两参坑） | 日志证明 `decide` 确实产出场景并落表；`_npc_roam_decide` 的 `reachable` 入参是 `_call(reachable_of, nid, None)` 给的 `list`，已被正确传入（9 个入口） |

---

## 3. 根因（按主次）

### R1（主因）· `roam` 的「可达目的地」用错了语义：拿的是**玩家菜单**的可达集，不是 **NPC 自己世界**的可达集

- 调用链：`_npc_roam_tick`（L5730）→ `reach = self._npc_roam_reachable()` → **`scene_controller.reachable_destinations(limit=64)`**（L1192）。
- 该函数 docstring 第一行就写着「★ R0-1 **菜单用**」：返回的是**从玩家当前场景出发**「同章所有其它场景 + 每章 1 个跨章/跨作品代表场景」。
- 在 `desktop` 场景下：`_scene_chapter_id='desktop'`，该章只有它自己 ⇒ 同章为空，只剩 `_entry_scenes()` 的 **9 个跨章/跨作品入口**。**34 个人的家一个都不在 `reach` 里** ⇒ `npc_intent.decide()`（L349）里 `go_home` 一律退化成 `wander`（原因 `home_unreachable`）；`_pick_friend` 找不到朋友场景也退化成随机（`visit_friend_away`）⇒ **全体被随机丢到 9 个入口场景**。
- 进了 `ch1`（D 段）同章段是 ch1 的 64 个场景，于是又变成「在 ch1 的 24 个随机房间里乱跳」，仍然不会优先回家。
- 效果：**(a) 不在各自世界的场景生成；(b) 永远飘在别处，且 `stay` 只有 180 秒 + `leave_probability` 随 dwell 上升（30s 步进下 dwell 60s 就有 ~11%/拍）⇒ 每 30 秒都有 3~13 人瞬移换场**。所以看起来"不安分地到处冒"，不是"在某地生活"。

### R2 · 「无法自主移动」= 两件事叠出来的观感

1. **场景内 77/84 站位是 `stand`**，`Body.step()` 对 `stand` 恒 `return False`（原作里站桩的人本来不走）——34 人里只有 7 个会巡逻/踱步；
2. **roam 的「移动」只是改表 + 重建**（瞬移换场），既不改 `NpcBodyLayer` 的行走帧，也没走路动画（`_npc_seed_bodies` 清空了 `_npc_bodies_moved`）——即使被"挪窝"的人在当前场景里出现，也是**直接站在**他 placement 的坐标（哪怕那是他"家"房间里的坐标）。所以你在当前场景看不到「某人自己走过来」。
3. 这 7 个会动的（如 `ralsei` patrol）又被 R1 洗到别处 ⇒ 留在自家房间的那几个场景里，看到的多半是 `stand` 的人。

### R3（次要/佐证）· 「全在桌面上生成」的用户体感来源

字面不成立（§1A：桌面 0 个 NPC 体型窗；44×58=幽灵）。能对应的真实事实是：**34 人全被 R1 洗到 9 个跨章/跨作品入口场景（其中 4 个是 ut/uty/oneshot/outertale 的世界）**，而在**桌面场景**时这 9 个入口恰恰就是 `reachable` 的全部内容——看起来就像"NPC 都围着桌面/入口生成"，进到各自的房间反而没人（0 人在家）。这条我按「体感解释」记录，不作为独立缺陷。

### R4（机制隐患，未触发）· 「世界归属」只在场前门控里用过

`world_gate(npc, world, scene_id)` 只在 `_npc_scene_roster/_npc_desktop_roster` 出 roster 时按**玩家所在 world**筛人；roam 决策（`reachable`）完全没有「这个 NPC 属于哪个世界/章节」的约束 ⇒ NPC 可以被子派去 ut/oneshot/outertale 的场景（实测 17/34 跨作品），到那儿还会被按该处的 world 再挡一次（也许不出现），雪上加霜。

---

## 4. 方案（**待你批准后才动代码**；不批准不改）

### P1（核心）· 给 roam 一把「以 NPC 自己为中心」的可达集

- 文件/函数：`ralsei_pet/src/main.py`
  - 新增 `_npc_roam_reachable_for(self, npc_id)`：以该 NPC 的**家**（`book.home_of(npc_id)`，缺则 `book.scene_of`，再缺则当前驻留）所在**章节（作品）**为域，从 `_scene_index` 现算该域内场景列表，剔除 `npc_id == 当前驻留`、剔除 `world_gate(npc, world_of_scene(scene), scene_id=...)` 不通过的，**禁止跨作品/跨章节**；不写死名单（从索引算）。
  - 改 `_npc_roam_decide(self, npc_id, now, *, ...)`：把外部传进来的 `reachable` 换成 `self._npc_roam_reachable_for(npc_id)`（`npc_roam.step` 的签名/纯函数契约**不动**，单测不需要改形状）。
  - 改 `_npc_roam_tick`：`reach = self._npc_roam_reachable()` 一行**保留作 fallback** 或直接删；改为不再传全长 `reach` 到 `step`（若 `step` 需 `reachable_of`，返回 `None` 让 `decide_fn` 自己算也行，或按 npc 给）。
  - `scene_controller.reachable_destinations()` **一字不动**（菜单在用）。
- 预期：on desktop 时 34 人的 `reach` = 他们各自章节里的场景集合（ch1 的人只拿 ch1 场景，ch2 的人只拿 ch2…），**家一定在 `reach` 里** ⇒ `go_home` 生效；不再出现 ut/uty/oneshot/outertale 的入口；`visit_friend_away` 只在朋友场景真的不可达时出现。
- 风险：`reachable` 变成「整章所有场景」后，`wander` 仍可能在同章内随机乱窜（范围 64 个）——但只在自己章节、且 `go_home` 有真实概率权重（需看 `npc_intent.action_weights` 权重后再定，实施时先打日志看 dest 分布）。不碰菜单。

### P2（必要）· 启动时清洗越界驻留

- `D:\RalseiMemory\npc_life.json` 现有 34 条 `stays` 全是 R1 的产物（跨作品/不在家）。只在加载后不清洗的话，重启后头 180 秒仍会"维持"上一轮的错位。
- 在 `npc_roam` 读回/`_npc_roam_tick` 首拍：某条 stay 的 `scene` 若 `!=` 该 NPC 章节的合法场景（或 `world_gate` 不过）⇒ `drop`（回落静态归属 = 回家）。措辞/落盘沿用 `_npc_plan_save`。
- 预期：首次重启后 `stays` 归零 → 全员按家生成（`_npc_scene_roster` 回落 `book.scene_of`）；之后只有合法的「同章节内串门」。
- 风险：读回清洗会改写 `npc_life.json`——只删不合法条目，不动 `plans`。

### P3 · 「场景内会动」要不要动 —— 需你拍板

- 现状：只有 7 个 patrol/pace 会动；其余 27 人照原作 `stand` 不动。P1 修完后这 7 个会回到自己家并能被看到走动（`ralsei` 城堡正门、`asgore`、`king`、`flowery`、`hammerguy`、`rabbits`、`wrapper`）。
- 若你要「所有 NPC 看着都会动」→ 需给 `stand` 的人加小范围 wander（改动 `_placement.json` 或渲染层），这**改原作观感**，我没有默认做；默认**不做**（保持 `stand` 不动）。
- 不做：`npc_errand` 的跨世界差事（显式"可派任意角色去别世界办事"，独立开关，与 roam 无关）；桌面白名单/跟随规则；`scene_controller.reachable_destinations`。

### 验收（方案批准、改完之后）

1. 重启后 30s 内日志：不再出现 `ut.* / uty.* / oneshot.* / outertale.*` 的 `自己挪到了`；目的地只能是该 NPC 自己章节内的场景；
2. `npc_life.json` 读回：`stays` 中所有人 `scene` 与其 `home` 同章节（`sameWork`）；`home_unreachable` 消失；
3. 进 `ch1.hometown.town_mid` / 各 NPC 自家场景：能看到对应的人（且 7 个 patrol/pace 会移动）；
4. 回归：相关 7 套件（§5）仍全 IDENTICAL；若 `npc_intent`/`npc_roam` 相关断言需更新，列出改哪条、为什么（不擅改判据）；
5. 桌面场景 NPC 体型窗仍 = 0（白名单/跟随规则不动）。

### 需要你拍板的三件（不答按默认推进）

1. **跨作品 roaming 是否一律禁止**（只允许在自己作品的章节内活动）？默认：**是**（P1 就这样写）。
2. **`npc_errand` 跨世界差事保持原样**？默认：**是**（它本来写着"可派任意角色去别世界办事"）。
3. **27 个 `stand` 要不要加小范围踱步**？默认：**不加**（照原作站桩）。

---

## 5. 本轮回归基线（只读跑，未改断言）

```
命令：code-quality-audit/regress/run_all.py --only npc_round49 --only npc_persona55 --only npc_place56 \
      --only scene_p0 --only scene_routing --only scene_route_original --only verify_scene_fit99
结果：合计 PASS=751 FAIL=0 套件=7（全部 IDENTICAL）
```

---

## 6. 证据文件清单（`_evidence/`）

- `probe215_evidence.txt` —— A 窗口枚举 / B 34 人 home↔stay 对照 / C 172 条挪窝日志节拍与 9 目的地统计 / D 代码定位 / E 回归基线。
- `scene_system_survey.txt` —— 场景系统勘察（§7）：章节/场景计数、路由图统计、world 判定分布、34 人候选池对比、50 家条目、访客落点、可复用接口。

---

## 7. 场景系统勘察（只读；给 P1 选型与「完善场景系统」划边界）

数据源：`ralsei_pet/assets/scenes/_index.json`、`_routes.json`、`_worlds.json`、`_room_geometry.json`、`assets/npc/_placement.json`、`_registry.json`；代码 `modules/scene_system.py / scene_controller.py / scene_routing.py / scene_pathfind.py / scene_walk.py`、`modules/npc_placement.py`、`main.py`。

### 7.1 数据模型（现状）

- **10 章 / 2168 场景**：`desktop`(1) + Deltarune `ch1~ch5`(130/236/187/261/201) + 迁入作品 `ut`(358) / `uty`(287) / `oneshot`(263) / `outertale`(244)。`load_index()` 已把 2168 条展平到 `scenes[scene_id]`，每条带 `chapter_id/area_id/area_name`——**按章节筛场景不需要新建数据**。
- **路由 `_routes.json` 2843 条**（`when_scene → to`，另有 `when_door/when_src/priority/reason/_original`）：
  - 章内 distinct 有向边 2824，其中**有反向边 2252 / 单行边 572**；
  - **跨章边只有 4 条，且全是 `desktop` 的传送门**（→ oneshot×2 / ut×1 / ch1×1；**没有** uty / outertale 的物理门，它们只是 `reachable_destinations()` 菜单列出的入口）；
  - **671/2168 场景没有任何出边路由**；**`uty` 路由 = 0 条**（该章门图全孤立）；`ch2.hometown.town_apartments`（dumpster 家）零门边。
- **明暗世界 `_worlds.json`**：`light 203 / dark 810 / None 1155`。**迁入四作品（ut 358 + uty 287 + oneshot 263 + outertale 244 = 1152）全部是 unknown**（加之 ch3 有 1、ch4 有 2 个 None）。`main._current_world()` 把 None 兜底成 `'dark'`；`_npc_errand_world()` 也把 unknown 归 dark。34 个有站位 NPC 的**家都有明确 light/dark**（表见 `scene_system_survey.txt` §4）。
- **门图（从各自家门出发的 BFS）**：有向可达 **1~60 个场景**（无向分量 1~112）；只有 `dumpster` 是 1（家 `town_apartments` 无门边）。典型：`ralsei/kris/susie/king/addison_tea`（ch2 暗·城堡镇）有向 8~9、无向 21；ch2 光世界（`berdly/noelle/catti/rudy/conbini/police`）有向 32；`toriel/hammerguy/sign` 有向 28、无向 111；`puzzlemaster1` 42；`spamton` 60、`mansion_room` 58；`flowery` 60。**门图是可用的、但很局域**。
- **章节池（章节 ∈ `npc.chapters` 且过 `world_gate`）**：每 NPC **130~1015** 个场景（均值 395）。它比门图大一个量级，且天然含「家」。
- **50 个跨作品「家条目」**（`os_*` 21 / `ut_*` 14 / `hy_*` 15）：`home` 50/50 都在 index 里，**43/50 有立绘帧**，但 `scene=None`（被记为未安置：非 Deltarune 房间、无 `obj_npc_*` 站位脚本，不编坐标）⇒ `_npc_scene_roster()` 的 `book.scene_of()` 恒 None ⇒ **永远不会在任何场景生成身体**。另有 `knight`（刻意不出现）+ `ot_*` 11 人无 home 条目（`unplaced` 共 62 = 50 + knight + ot_* 11）。
- **访客落点（真缺陷）**：`_npc_seed_bodies(scene_id)` 对房间走 `book.initial_bodies(roster)` → `body_of(nid)` 用**该 NPC 站位条目里「家」的 pos 与房间盒**（`box_of → room_wh` 读的是家场景几何），**不按当前 `scene_id` 重定位**。例：`ralsei` 的 pos=[500,620]、家房 1000×1000；若按 stay 出现在 `ch2.kris_room.kris_s_room`（320×240）身体仍是 (500,620)/1000 盒 → 出界。**即使 X1 修好「能去哪」，访客站哪也是错的**。
- **玩家侧「走过去」有真实现**：`scene_controller.travel_to / walk_steps / walk_route_home`（沿途逐跳走门）；**NPC 侧没有**（roam 只改表 + 重建 = 瞬移）。

### 7.2 这解释了「场景系统哪里不完整」

| # | 缺口 | 证据 |
|---|---|---|
| G1 | roam 的目的地语义用成了「玩家菜单可达」而非「NPC 自己的世界」 | §3 R1 + §7.1（desktop 下只剩 9 入口） |
| G2 | NPC 没有「自己的世界」场景池：章节 ∈ `npc.chapters` ∩ `world_gate` 的过滤没接进 roam | 34 人 chapter 池 130~1015，家 100% 在内；门图 1~60 |
| G3 | 访客没有落点（在家坐标硬套别场景） | `body_of → box_of → room_wh` 读家几何；例 ralsei (500,620) vs kris_room 320×240 |
| G4 | 跨作品 50 人永远不生成（无「家条目」→ 场景站位） | home 50/50 在 index、43/50 有立绘，但 scene=None 永不入 roster |
| G5 | 门图不完整（数据面）：671 场景无出边、`uty` 零路由、`town_apartments` 孤立 | §7.1 统计；所以「门可达」不能单独当唯一可达定义 |
| G6 | 迁入四作品明暗 world 全 unknown → `world_gate` 对它们只能兜底 dark | `_worlds.json`：ut/uty/oneshot/outertale 全 None |
| G7 |「场景内自主走」只覆盖 placement 里 7 个 patrol/pace；且 `_npc_seed_bodies` 会清 `_npc_bodies_moved` | §3 R2 |

### 7.3 P1 选型：两种可达集（都要批）

| 方案 | 定义 | 每人池大小 | 优点 | 缺点 |
|---|---|---|---|---|
| **A（推荐先做）章节池** | 场景 `chapter_id ∈ npc.chapters` 且 `world_gate(npc, world_of_scene)` 通过，排除 desktop | 130~1015 | 数据现有即可算；家 100% 在内；简单、可测、不会有人卡死；同作品内不会去别的作品 | 一夜之间能在整章乱跳（可加「浅跳」限制） |
| **B 门池** | 从家（或当前驻留）出发按 `_routes.json` 同章门图 BFS 可达 | 1~60（dumpster=1） | 更「生活圈」，不跨区 | uty 无路由、671 场景无出边、dumpster 卡死、ch2 光/暗被切两半；需先补数据 |

**建议**：P1 按 **A** 落地（章节 ∈ `npc.chapters` + `world_gate` + 非 desktop），并把「门图」留作**二期**（若要更真实，先补 G5 数据）。P1 本身不改 `scene_controller.reachable_destinations`（菜单仍用 9 入口）。

### 7.4 「完善场景系统」的可选追加项（每项都要单独批，不默认做）

- **V1（建议并入 P1）访客落点**：给 `_npc_seed_bodies` 里「不在自己 placement 场景」的在场者一个**按目标场景**的落点：可用 `(leader pos)`（`_npc_anchor_pos` 对房间 = 主控位置）或场景中心/首个门锚点；盒用**目标场景**的 geometry。不做则访客站错位/出界。
- **V2（需拍板）给 50 个跨作品 NPC 补场景站位**：`home` 场景在 index 且 43/50 有帧 ⇒ 可以按各自作品原作场景数据补 `scene`/`pos`（工作量：50 人的原作物件坐标取证；此前因「不编坐标」挂未安置）。不做则他们永远只在 `unplaced`。
- **V3（需拍板）门图数据补全**（uty 287 场景零路由、671 场景无出边、town_apartments 孤立）—— 这是数据工程，属于「场景系统」更深的洞，但和本轮 NPC bug 可分开。
- **V4（需拍板）迁入作品 world 判定**（ut/uty/oneshot/outertale 明暗表未建）—— 只影响 `world_gate`/道具域，不阻塞 P1（`npc.chapters` 已把 Deltarune NPC 关在 ch1~ch5）。
- **V5** `scene_controller.destinations()`（= `scene_routing.destinations`，**全路由表所有 `to` 场景**，跨全部章节/作品）也被当「我能去哪」给 AI 注入（`destinations_text`）——是否收窄到当前作品，另议（不在本轮 roam 主因内）。
