# 第218轮 · 进入对应世界后能否正常切换场景 · 真机实验 + 根因诊断（未改产品代码）

> 类型：**实验/诊断轮**（用户 2026-12-27 指令：「你自己实验他能不能在进入对应的世界后正常切换场景吧」）。
> 取证方式：① **真机**（隔离库 `D:/_tmp/iso218gui`，`RALSEI_MEMORY_DIR` 指向副本，真 Qt 窗口 2560×1600，pid 65372，合成键盘 Z + 截图）；② **离线隔离**（`D:/_tmp/iso218` / `iso218b`，offscreen 构造真 `RalseiPet()`）；③ 静态 grep + 场景/路由/世界表数据核对；④ 全量回归复核基线。
> 证据：`_evidence/probe218_evidence.txt` + 4 份原始输出 + 3 张真机截图（`real218_*.png`）。
> **`git status`：产品代码 0 改动。** 真库 `D:/RalseiMemory` 未被写（mtime 仍为 01:05~01:06，早于实验 01:49）。

---

## 1. 一句话结论

**不能。** 第一次推门进世界是成功的（真机 Z#1：`desktop → ch1.hometown.town_mid`），但**从此以后所有"按 Z 推门/读可读物/存档点"全部变成「什么也没发生」**——世界内的门、回桌面后的桌面门都再也推不开。
根因不是门数据、不是路由、不是 Z 键：**全局交互锁 `InteractBus` 在第一次成功交互后只拿不放**（`Interactable.interact()` 成功后不释放，只有 `Interactable.update(dt)` 才会释放，而产品代码 **0 处**调用 `prop.update()`；切场景重建 props 又复用同一把进程级 `default_bus()`）。
另外还查出两个**独立于锁**的问题：OneShot 入口房间 **0 扇门 prop**（进得去、推不开下一扇）；`ch1.hometown.*` 入口场景 **bg=None**（切过去了但屏幕上只有壁纸）。

---

## 2. 真机实验（`_evidence/probe218_real_machine.txt`）

**环境**：`C:\Python311\python.exe src/main.py`，`RALSEI_MEMORY_DIR=D:/_tmp/iso218gui`（复制真库后清空其 `logs/`），真实 Windows 会话（非 offscreen），屏幕 2560×1600@150%DPI。

| 步骤 | 时间 | 现象 / 日志（逐字） |
|---|---|---|
| 启动就绪 | 01:51:07 | `灵魂就绪：灵魂 (2475, 1488) 24x24 速度上限 180px/s`；场景层第 1 帧 `view=(2560,1600) obj数=4`，门 rect 顶 `(1231,0,98,124)` / 底 `(1231,1476,98,124)` / 左 `(0,690,98,220)` / 右（截图 `real218_01_boot_doors.png` 中四边都能看到门） |
| 宠物窗/焦点 | — | `hwnd=10421964 rect=(2260,1360,2302,1448)` 42×88 `ex=0x80088`；前台初始 = `Program Manager(65844)`；`AttachThreadInput + SetForegroundWindow` 后 = `'Ralsei Pet'(10421964)`（直接鼠标点宠物中心会被桌面截走前台） |
| **Z#1** | 01:51:12 | `交互 ⇒ 门(obj_doorD)（本场景共 4 件可交互物；按灵魂位置选最近那件（距离 144 逻辑单位））：发生了`<br>`灵魂第一次到场景 ch1.hometown.town_mid ⇒ 按"宠物 + 原作偏移"出生`<br>`走动完成 ⇒ ch1.hometown.town_mid（家乡、家乡·town_mid）` → **进门成功（desktop → Deltarune 光世界）** |
| **Z#2** | 01:51:15 | `交互 ⇒ 可读物(obj_readable_room1)（本场景共 11 件可交互物；按灵魂位置选最近那件（距离 177 逻辑单位））：什么也没发生` |
| **Z#3** | 01:51:18 | 与 Z#2 **逐字相同**：`…什么也没发生`；场景未再变化 |

**截图核对**（`_evidence/real218_02_after_z1_town_mid.png` / `real218_03_after_z23_stuck.png`）：
- 02 与 03 逐像素 diff 只有 (1838,1091)–(2435,1304) 一块 = 聊天气泡字幕从「工作了一段时间，该休息一下啦！」变成空白；**场景/人物区域零变化**，仍停在 `ch1.hometown.town_mid` 状态。
- 进入 `town_mid` 后世界区域**没有场景背景图**（只有桌面壁纸）——原因见 §4 R3（`bg=None`）。
- 日志尾部 `exit 1` 是探针 `p.terminate()` 的返回码，不是崩溃（无 traceback、无 crash.log）。

---

## 3. 离线隔离实验（`probe218_offline_doors_filtered.txt` / `probe218_offline_lock_causal_filtered.txt`）

### 3.1 四个桌面门的真实去向 + 场内可交互物

| 桌面门 | 路由目标 | 进入后 `current_scene` | 场内 props 数 | 场内门 prop | 场景 objects | bg |
|---|---|---|---|---|---|---|
| A 正上 | `oneshot.mainline.INIT` | ✅ 进入成功 | **0** | **0 扇** | 0 | `bg/oneshot_map1.png` |
| B 正下 | `None`（Niko 家彩蛋） | ❌ 设计上永不进入 | — | — | — | — |
| C 正左 | `ut.rooms.room_area1` | ✅ 进入成功 | 2 | 1 扇：A → `ut.rooms.room_area1_2` | 2 | `bg/ut_room_area1.png` |
| D 正右 | `ch1.hometown.town_mid` | ✅ 进入成功 | 11 | **4 扇**：C→town_south / D→town_north / X→diner / W→alphysalley | 15 | **`None`** |

- B 门：灵魂（用户）按 Z 被拒（`Niko 的家门：发起者是用户（灵魂）⇒ 拒绝进入`）——设计如此，非故障。
- 每个世界入口的 `reachable_destinations()` 都含「桌面 · 桌面」（`desktop_in_list=True`），即右键菜单的「回桌面」始终在列表里。

### 3.2 因果验证：锁泄漏 → 后续推门全灭；手动 `update(0.1)` 后全部恢复

同一进程（`iso218b`，offscreen 真 `RalseiPet()`）：

1. **桌面按 D 门** → `interact=True`，场景 = `ch1.hometown.town_mid`；
   `interact_bus`: **`locked=True holder=('desktop#3', 'door', 3) blocked=0`**。
2. **立刻再按 Z**（走完整 `interact_scene_prop()`）→ `False`；日志 `交互 ⇒ 可读物(obj_readable_room1)（…）：什么也没发生`；**`blocked=1`**，`holder` 仍是 `desktop#3`（旧场景旧 prop）。
3. **模拟"每帧 update"**：`holder.update(0.1)` → **`released=True`**、`locked=False`（`dialog` 为 `None` ⇒ `dialog_done()` 真 ⇒ `bulk` 释放，`companion.py` L453-469）。
4. **解锁后，世界内门全部恢复**（同一会话连续验）：
   - `town_mid` 四门全通：C → `ch1.hometown.town_south` ✅；D → `ch1.hometown.town_north` ✅；X → `ch1.hometown.diner` ✅；W → `ch1.hometown.alphysalley` ✅
   - 每个新房间的**二跳**门也通：`town_south` 的 X→`ch1.hometown.library` ✅；`town_north` 的 C→`town_mid` ✅；`diner` 的 X→`town_mid` ✅；`alphysalley` 的 W→`town_mid` ✅
   - `ut.rooms.room_area1` 的 A 门 → `ut.rooms.room_area1_2` ✅
5. **回桌面路径**（不走 `prop.interact`，因此不受锁影响）：`travel_to_scene('desktop')`（= 右键菜单「回桌面」`main.py L16875` 同一个调用）→ `场景过渡开始 ⇒ desktop` → `场景过渡换房 ⇒ desktop（成功）` → `走动完成 ⇒ desktop（桌面）` ✅。
   - 旁支：`travel_to_scene('电脑桌面')` → `走动失败：电脑桌面 ⇒ 没有场景匹配 '电脑桌面'`（仅中文别名无匹配；菜单用的是 `'desktop'`，不影响菜单）。

---

## 4. 根因剖析（代码级，逐条给行号）

### R1（主因，直接解释真机 Z#2/#3）：`InteractBus` 全局锁只拿不放

- `companion.py` `Interactable.interact()`（L399-443）：
  - `opened = True` → `self.myinteract = MYINTERACT_DIALOG(3)`（L437），**不释放** bus（只有 `opened=False` 才 L441 `bus.release(self)`）。
  - 释放只发生在 `Interactable.update(dt)`（L453-469）：`myinteract == DIALOG and self.dialog_done()` → `release`。
- **产品代码里 `prop.update(dt)` / `Interactable.update` 调用 = 0 处**（全仓 grep，排除 `__pycache__`；`interact_bus` 在 `main.py` 只出现 3 次：L7534 置空、L7554 `companion_mod.default_bus()`（进程级单例）、L7695 传给 `build_props`）。
- 切场景时 `_rebuild_item_props()`（`main.py` L7626-7696）会重建一套新 prop，但 `bus=` 仍传**同一把** `self.interact_bus`（L7695），所以**换场景/回桌面都解不了锁**。
- 结论：**任意一次成功的可交互物交互（门 / 暗之泉 / 存档点 / 可读物 / 招牌 / 调查物）之后，`bus.holder` 永远停在那个旧 prop 上**；之后所有 `prop.interact()` 都在 `bus.try_acquire()` 返回 False（`blocked_count++`），`interact_scene_prop` 照常选目标并记日志 `交互 ⇒ …：什么也没发生`。
- 真实日志侧的历史互证：12-26 22:34:10 真库日志里唯一一次 `交互 ⇒ 门(obj_doorD)…：发生了` 之后（进入 `ch1.hometown.town_mid`），此后再无第二条「发生了」。

### R2（次因：修了 R1 后还会咬"可读物/存档点"）：`dialog_done()` 恒 False

- `main.py` `_item_prop_present`（L7778-7781）**返回的是 `text`（str）**，而 `item_interact.py` 的注释约定 `present(text, actor) -> handle`；`SavePointProp` / `ReadableProp` / `InspectProp` 等把 `self.dialog = self.present(...)`（`item_interact.py` L298/326/356/362/388/425/710）。
- `dialog_done()` = `not self.dialog` → 非空字符串恒为 False ⇒ **即使把 `prop.update(dt)` 每帧接上，对可读物/存档点等也永远释放不了锁**（只有门类 `dialog` 保持 None，能在 update 时释放）。
- 即：`present` 的"句柄"语义与实现不一致（注释说 handle，实际是文本）。

### R3（与锁无关的数据/结构缺口，决定"进去之后还能不能玩"）

| # | 现象 | 证据 |
|---|---|---|
| R3-a | **OneShot 入口没有门可推**：A 门落到 `oneshot.mainline.INIT`，该场景 `objects=0`、props=0；`oneshot.mainline.Start` 只有 4 个对象（`pc/remote/EV020/EV021`，0 门）。`_routes.json` 里 INIT 有 5 条出边、Start 有 2 条，但 `when_door` 是连接器名（`init` / `init__2` / … / `south_door` / `west_door`），**不是 `obj_door<字母>`** ⇒ `build_props` 建不出 `DoorProp`。「修好 R1 后走 A 门进 OneShot 仍无门可推，只能靠菜单 travel」。 | `probe218_static_checks.txt` §C/§D；离线 A 门结果 `props=0` |
| R3-b | **跨作品世界归属全是 `unknown`**：`_worlds.json` 里 oneshot 263 / ut 358 / uty 287 / outertale 244 条房间全为 `'unknown'`，`world_of_scene()` 返回 None ⇒ 每次进出这些场景都会 `WARNING 场景 X 判不出明/暗世界 ⇒ 道具域保持不变（当前=light）`；道具域因此恒停 light。 | `probe218_static_checks.txt` §E；离线日志 |
| R3-c | **`ch1.hometown.*` 入口无背景图**：`town_mid` / `town_south` 的 `bg=None`（对照 `ut.rooms.room_area1` 有 `bg/ut_room_area1.png`；`oneshot` 有 `bg/oneshot_map*.png`）⇒ 真机进入 town_mid 后屏幕中央仍只有壁纸，没有世界画面。 | 同 §C；真机截图 02 |
| R3-d | `travel_to_scene('电脑桌面')` 无匹配（`没有场景匹配 '电脑桌面'`）——仅 AI/别名入口可能踩；菜单用 `'desktop'` 正常。 | 离线输出 |

---

## 5. 已排除的可能（每条给证据）

| 假设 | 结论 | 证据 |
|---|---|---|
| 门路由表坏了 / 目标场景不存在 | ❌ 排除 | `_routes.json` 桌面 4 条全在（priority 200）；解锁后 `town_mid` 4 门 + 二跳 + UT A 门全部 True |
| 切场景钩子/`_rebuild_item_props` 没跑 | ❌ 排除 | 切到 `town_mid` 后 props 4→11（门 4 扇），切到 `ut.room_area1` props=2（含门 A），均按当场景重建 |
| Z 键没送达 / 焦点丢了 | ❌ 排除 | 同一焦点下（`fg='Ralsei Pet'`）Z#1 成功进门；Z#2/#3 也进了 `interact_scene_prop` 并记了 `交互 ⇒ …：什么也没发生` |
| 场景切换本身失败/未登记 | ❌ 排除 | 无 `切换到场景 … 失败` / `未登记` 告警；`走动完成 ⇒ ch1.hometown.town_mid` 与 `current_scene` 一致；无 traceback |
| 是「Niko 家的门」卡住了整条链路 | ❌ 排除 | B 门按设计拒绝灵魂（日志 `Niko 的家门：发起者是用户（灵魂）⇒ 拒绝进入`），且返回 False 会正常 `bus.release`；故障门是 D（普通门，返回 True 才占锁） |
| 回桌面也被锁死 | ❌ 排除（菜单路径） | `travel_to_scene('desktop')` 走过渡成功（它不走 `prop.interact`/bus）；被锁死的只是「场景物件交互」这一整条 |

---

## 6. 方案（**待批准，本轮未改一行码**）

| 编号 | 改哪 | 怎么改 | 预期 | 风险 / 不做 |
|---|---|---|---|---|
| **X1（推荐先做，修 R1 最小面）** | `ralsei_pet/modules/companion.py` `Interactable.interact()` | `opened=True` 且 `self.dialog is None`（门/暗之泉这类无对话锁的）⇒ 直接 `myinteract=IDLE` + `bus.release(self)`（不再进 DIALOG 态等一个不会来的 `update`） | 推门成功 → 同一场景立刻可再推下一扇门、可读可读物 | 改的是全项目共用协议层；`check46/84/79` 等涉及 myinteract/锁的断言需先只读核对；若门类确实需要"过场锁"，改为 main 侧在 `_item_enter_scene` 成功后显式 `release` |
| **X2（修 R2，配合 X1）** | `main.py` `_item_prop_present` / `item_interact.py` 各 Prop 的 `dialog` 语义 | 二选一：① `_item_prop_present` 返回能判"已显示/关闭"的句柄对象（真按注释 `present -> handle`）；② 或给可读物/存档点也加"气泡显示完就释放"的收尾（例如 `_item_menu_message` 后不置 truthy 的 `dialog`，改走 `dialog=None`+`present()` 自身释放）。并接一条每帧 `for p in item_props: p.update(dt)` 的节拍（30ms `update_movement` 或专用 timer） | 读可读物/存档点 / 拾取 / 调查物之后，下一次 Z 仍可用（不再"只读一次就全锁死"） | 改 `item_interact`（L1 零依赖硬闸不动 import 面）；回归涉及若干 dialog/prop 套件；需全量复跑 |
| **X3（另立轮，R3-a）** | OneShot 门数据（`_routes.json` / 场景 objects / `door_letter_of`/`build_props`） | 需先定口径：把 `when_door` 的连接器名（`init`/`south_door`…）当门实体建 `DoorProp`？还是在 OneShot 数据里补 `obj_door*` 对象？（不改素材像素；`assets/faces` 零像素改红线不碰） | 进 OneShot（A 门）后也能按 Z 逐门走 | **口径未定，本轮只登记**；还要确认 OneShot 其他房间是否同样缺门 |
| **X4（另立轮，R3-b/R3-c）** | `_worlds.json` 跨作品 `unknown` / `ch1.hometown.*` 的 `bg` | 补世界归属判定（光/暗）与 hometown 背景图（从原始素材取，零像素改） | 切到 ut/oneshot 不再刷"判不出明/暗世界"警告；进 town_mid 能看到世界画面 | 数据补齐范围大，建议单独立轮并先盘点缺口 |
| **不做** | 素材像素、`WindowStaysOnTopHint`、320×240 相机契约 | — | — | 属不可回退契约，无裁定不碰 |

**建议验收（X1+X2 落地后复测本实验）**：同一套 `exp218_gui2.py` 真机复跑——预期 Z#1 进门 `ch1.hometown.town_mid`，Z#2 按最近可读物 → 日志 `发生了`（弹出气泡）而非 `什么也没发生`；连按能走到 `town_south/north/diner/alphysalley`，回桌面按 Z 能再次推门进 C/A；全量回归须全 IDENTICAL。

---

## 7. 本轮 5 条回报

1. **改了哪些文件 / 函数 / 行数**：**产品代码 0 改动**（工作区只有新增的 1 份报告 + 1 个证据目录）。新增：
   - `code-quality-audit/第218轮-进入世界后场景切换实测/report218.md`（本文件）
   - `_evidence/probe218_evidence.txt`、`probe218_real_machine.txt`、`probe218_offline_doors_filtered.txt`、`probe218_offline_lock_causal_filtered.txt`、`probe218_static_checks.txt`、`real218_01_boot_doors.png`、`real218_02_after_z1_town_mid.png`、`real218_03_after_z23_stuck.png`
   - 探针（未进仓库）：`D:/_tmp/exp218_off.py`、`exp218_off2.py`、`exp218_gui2.py`
2. **回归结果**（未改码，全量只读复核）：
   ```
   C:\Python311\python.exe code-quality-audit\regress\run_all.py
   合计：PASS=8621 FAIL=0  套件=197   （全部 IDENTICAL，0 DIFF，RC=0）
   ```
3. **截图路径 + 关键坐标 / 数值**：
   - 截图：`_evidence/real218_01_boot_doors.png`（启动时桌面四边门可见）；`real218_02_after_z1_town_mid.png`（Z#1 后进入 town_mid 状态）；`real218_03_after_z23_stuck.png`（Z#2/#3 后；与 02 仅聊天气泡区 diff `(1838,1091)-(2435,1304)`）。
   - 数值：宠物窗 `(2260,1360,2302,1448)` 42×88；灵魂 `(2475,1488)` 24×24；门 rect 顶 `(1231,0,98,124)` / 底 `(1231,1476,98,124)` / 左 `(0,690,98,220)`；Z#1 选中门 D 距离 144 逻辑单位；Z#2/#3 选中可读物距离 177；bus `locked=True holder=('desktop#3','door',3)`，`blocked=1`；`holder.update(0.1) → released=True`。
   - 世界入口实测：A`oneshot.mainline.INIT` props=0（objects=0）/ C`ut.rooms.room_area1` props=2（门 A→`room_area1_2`）/ D`ch1.hometown.town_mid` props=11（门 C/D/X/W 四条）；解锁后 4 门 + 4 个二跳 + UT A 门均 True。
4. **关键日志行（逐字）**：
   - Z#1：`交互 ⇒ 门(obj_doorD)（本场景共 4 件可交互物；按灵魂位置选最近那件（距离 144 逻辑单位））：发生了`
   - Z#1：`走动完成 ⇒ ch1.hometown.town_mid（家乡、家乡·town_mid）`
   - Z#2：`交互 ⇒ 可读物(obj_readable_room1)（本场景共 11 件可交互物；按灵魂位置选最近那件（距离 177 逻辑单位））：什么也没发生`
   - 离线：`holder.update(0.1) -> released=True | locked=False holder=None myinteract=None blocked=1`
   - 回桌面：`场景过渡换房 ⇒ desktop（成功）` / `走动完成 ⇒ desktop（桌面）`
5. **遗留问题 + 下一轮建议**：
   - **R1 锁泄漏（主因）待批 X1/X2**：先批 `companion.py` 的"无 dialog 成功交互即释放"（最小改），再接 `prop.update(dt)` 节拍 + `present` 句柄语义（R2）；改完按 §6 用同一真机脚本复测并全量回归。
   - **R3-a OneShot 0 门**：另立轮，需先定口径（连接器路由是否建门 / 是否补 `obj_door*` 数据）。
   - **R3-b/c**：`_worlds.json` 跨作品 unknown（1152 间）与 `ch1.hometown.*` bg=None 建议各立数据补全轮。
   - 真库 `npc_life.json` 仍 33 条旧越界（216 遗留，下次真实启动首拍自动清，未在本轮触碰）。
   - 路线图未做项不变：202 本体立绘消失修复、208 AI 探活与降级提示、209 声音（等裁定 SE vs TTS）、210 `open_browser` 裁定 + 收尾；217 的 F1（记忆回溯兜底）仍待批。
