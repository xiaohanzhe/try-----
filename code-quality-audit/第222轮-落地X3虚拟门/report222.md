# 第222轮 · 落地 X3：OneShot 出口虚拟门 + `trigger` 回填 + INIT autorun 续走

- 类型：执行（方案来自第221轮诊断 `report221.md` §§X3-A，三处口径由用户 2026-12-27 批准「三点都同意，直接做第222轮」）
- 分支：`local-222`（基于 `0a7378fb` `local-221`）
- 结论：**通过**。回归 200 套件 / 8,723 判据 / 全 IDENTICAL / FAIL=0；真机取证：桌面 A 门按 Z →（`INIT` autorun）→ `oneshot.mainline.Start` → Z → `Livingroom` → Z → `Start` → Z → `Livingroom`。

## 1. 改了什么（文件 / 函数 / 行数）

| 文件 | 改动 | 行数 |
|---|---|---|
| `ralsei_pet/assets/scenes/_routes.json` | 420 条 `kind=oneshot_transfer` 规则的 `_original` 末尾各加一个 `"trigger": <int>`；其余字段/顺序/排版一字未动（2,223,150 → 2,232,810 字节，+9,660）；分布 `{0:82, 1:321, 2:1, 3:16}` | +840 / −420（JSON 行） |
| `ralsei_pet/modules/item_interact.py` | 新增 `ONESHOT_TILE_PX = 16`、`_oneshot_transfer_edges(routes, scene_id)`、`build_oneshot_doors(scene, routes, on_enter=None, present=None, bus=None)`；`DoorProp.__init__` 增 `pos=None` 并落 `self.pos = pos`；`build_props(...)` 末尾 `out.extend(build_oneshot_doors(...))` | +91 / −1 |
| `ralsei_pet/src/main.py` | 新增静态方法 `_prop_room_pos(prop, objs)`、方法 `_oneshot_autorun_follow(scene_id)`；`_soul_pick_prop` / `_npc_interact_pick_prop` 改走 `_prop_room_pos`（不再按 key 下标只认 `objects[i].pos`）；`_item_enter_scene` 在 `switch` 成功后调 `_oneshot_autorun_follow(target)`（try/except 记日志） | +107 / −16 |
| `code-quality-audit/第105轮-OneShot房间连接/_tools/check105.py` | 新增 B4b（420 条 `_original.trigger` 逐条 == 证据事件 trigger）、B4c（负控制：改成 99 必不符） | +25 |
| `code-quality-audit/regress/run_all.py` | `SUITES` 登记 `check221`（offscreen） | +30 |
| `code-quality-audit/第222轮-落地X3虚拟门/_tools/check221.py` | 新判据文件 38 条（A 数据面 / F 可导入 / B 构建 / C 选门与锁 / D 接线 AST+行为 / E 自检） | 新 588 行 |
| `code-quality-audit/第222轮-落地X3虚拟门/_tools/backfill_trigger222.py` | 数据回填器（写前/写后双向自证；`--check` 只读核对） | 新 143 行 |
| `code-quality-audit/第149轮-显示只跟灵魂/_tools/check149.py` | **用户 2026-12-27 批准**：`EXPECT_SHAPE` 登记第 5 个显示切换宿主 `'_oneshot_autorun_follow': ['switch']`（推门链内续走） | +4 |
| `code-quality-audit/第176轮-订正172误标边/_tools/check176.py` | **用户 2026-12-27 批准**：新增 `_strip_trigger_222(rows)`，B5 比较前剥掉本轮新加的 `_original.trigger`（其余字段仍逐字节 sha1 对账）；B6 负控制未动 | +28 / −6 |
| `code-quality-audit/regress/baseline.json` | 刷新 15 个键（见 §2） | 32 行 |
| `.workbuddy/memory/2026-12-04.md` | 追加「附身宿主范围」用户裁定（待立轮） | +3 |
| `ralsei_pet/src/__pycache__/main.cpython-311.pyc` | 历史跟踪的编译产物（`py_compile` 后变化，照惯例随轮提交） | 二进制 |

设计要点（与第221轮方案逐条对应）：
- **虚拟门**：`build_oneshot_doors` 只认 `when_scene == scene_id` 且 `_original.kind == 'oneshot_transfer'` 的边；`trigger` 必须是非 bool int；`trigger == 3`（进房自动）不造门；`trigger` 缺省或非 0/1/2 跳过并记日志（不猜）；`when_door`/`to` 非空 str、`event_xy` 两个 int，否则跳过。
- **key / 位置**：`key = '<sid>#route:<when_door>'`（`_soul_prop_index` 对非数字后缀返 None ⇒ 走第②路）；`pos = (event_xy[0]*16, event_xy[1]*16)`（原作事件格 → 像素）；`door_letter=None`（不是字母门）。可见门对象（`obj_doorX`）那条路一条未改，查不到路由仍记「不造假门」。
- **选门**：`_prop_room_pos` 两路 —— 老路（key 下标有效且 `objects[i]['pos']` 合法）优先，否则回退 `prop.pos`；两路都没有 ⇒ `None`（不拿 `(0,0)` 顶替）。`_soul_pick_prop` 的「objects 空即早退」改成「既无 objects 又无任何带 `pos` 的 prop 才早退」，因此 **OneShot 场景 objects 为空时虚拟门照样参与按灵魂位置选最近**；`_npc_interact_pick_prop` 同步。
- **autorun**：`_oneshot_autorun_follow` 最多 2 跳、`seen` 防环；目标场景若还有 `trigger != 3` 的边（有玩家可触发口）就**不续走**；多候选按 priority 升序取第一条（= INIT 的 5 条 `init*` 取 `init` → `Start`）；`switch` 失败即停。
- **零回归保护**：只有 `kind == 'oneshot_transfer'` 且 `when_scene` 命中当前场景才会造门；Deltarune 场景 `town_mid` 删掉 oneshot 路由前后逐件相同（check221 B11）。

## 2. 回归

**首遍**（改动后、刷基线前，`D:/_tmp/regress222_1.txt`；摘要 `_evidence/regress222_pass1_summary.txt`）：

```
合计：PASS=8720 FAIL=3  套件=200
```
- `check221` 38/0 但 BASELINE（新套件未固化）、`check81` G5 报「缺=['check221']」⇒ 刷基线即消；
- 两条**真红**均为老锁拦住本轮新增、已在汇报里停下请批，用户回复「改后」批准后按 §1 改动：
  - `check149 A1`：新函数 `_oneshot_autorun_follow` 调 `scene.switch` 成为第 5 个显示切换宿主（锁文写「新增必须回来登记」）→ 登记；
  - `check176 B5`：规范化 sha1 因 420 条 `_original` 多 `trigger` 而变 → 比较前两侧对齐（剥掉 trigger）。
- 其余 12 条 DIFF（check105/125/126/168/172/182/185/186/190/191 等）逐条看过 diff，全是回显类：`crlf 60532→60952`、文件大小 `2455403→2465063`、行号 `8557→8648`、`south_door` 新增 2 条判据行，PASS/FAIL 计数与退出码未变。

**刷新基线**（`--update --only` 15 个键）：`check81·105·125·126·149·168·172·176·182·185·186·190·190b·191·221`。

**复核**（`D:/_tmp/regress222_2.txt`；摘要 `_evidence/regress222_final_summary.txt`）：

```
合计：PASS=8723 FAIL=0  套件=200
200/200 IDENTICAL
```
（8723 = 首遍 8720 + check105 新增 2 条 + check176 B5 那条由红转绿 + check221 38 条已固化 vs 首遍里 check221 未计入…按回归口径 PASS=各套件 PASS 之和，差 3 条 = +2（check105 B4b/B4c）+1（check176 B5 恢复 PASS）。）

## 3. 真机取证（隔离库 `D:/_tmp/iso222gui`，2560×1600）

探针 `D:/_tmp/exp222_gui.py`（沿用第220轮流程：`force_fg` + 真实 `keybd_event` Z；本轮多一步把宠物窗口用 `SetWindowPos` 挪到屏幕上边居中 —— 桌面门 A 画在**上边**，`_desktop_door_pick` 按「宠物↔门」屏幕间距选门）。

| 步 | 操作 | 画面（`_evidence/`） | 关键结果 |
|---|---|---|---|
| 启动 | — | `real_01_boot_desktop.png` | 桌面四扇门；宠物窗口 `(2384,1374)-(2537,1478)` |
| 挪位 | `SetWindowPos(h, ... 1203, 4)` | `real_01b_pet_at_top.png` | `force_fg: (True, True, False)`；`fg after= Ralsei Pet`；宠物 `(1203,20)-(1356,124)` |
| Z#1 | 桌面 A 门 | `real_02_after_z1_Start.png` | `交互 ⇒ 门(obj_doorA)（…桌面门 A（宠物↔门 屏幕间距 0 px））` → `INIT` 首到 → autorun ⇒ `Start` → 画面已是 OneShot `Start` 房（蜡烛/紫窗/地板） |
| Z#2 | Start 按 Z | `real_03_after_z2_Livingroom.png` | `交互 ⇒ 门(south door)（…按灵魂位置选最近那件（距离 324 逻辑单位））` → `Livingroom`（沙发/电脑/灯） |
| Z#3 | Livingroom 按 Z | `real_04_after_z3_Start.png` | `交互 ⇒ 门(north door)（…距离 133 逻辑单位）` → 回 `Start`（`灵魂回到场景 oneshot.mainline.Start 的原位置 (1295, 132)`） |
| Z#4 | Start 再按 Z | `real_05_after_z4_Livingroom.png` | 再次 `south door` → `Livingroom` |

真机关键日志（`_evidence/probe222_real_machine.txt`）：
```
[INFO] — 灵魂第一次到场景 oneshot.mainline.INIT ⇒ 按"宠物 + 原作偏移"出生
[INFO] — 灵魂第一次到场景 oneshot.mainline.Start ⇒ 按"宠物 + 原作偏移"出生
[INFO] — OneShot 纯自动房 oneshot.mainline.INIT：autorun ⇒ oneshot.mainline.Start（候选 5 条，取 priority 最小；成功）
[INFO] — 走动完成 ⇒ oneshot.mainline.Start（主线 · 家/塔/终局、Start）
[INFO] — 交互 ⇒ 门(obj_doorA)（本场景共 4 件可交互物；桌面门 A（宠物↔门 屏幕间距 0 px））：发生了
[WARNING] — 场景 oneshot.mainline.INIT 判不出明/暗世界 ⇒ 道具域保持不变（当前=light）    ← 既有 X4，非本轮引入
```

## 4. 离线取证（`offscreen` 真 `RalseiPet()`，隔离库 `D:/_tmp/iso222`；`_evidence/probe222_offline.txt`）

- 启动：`scene='desktop' props=4`（`DoorProp:desktop#0->oneshot.mainline.INIT` 等）。
- A 门：`interact -> True scene='oneshot.mainline.Start' props=2 ['…Start#route:south_door->…Livingroom@(304, 352)', '…Start#route:west_door->…Bathroom@(176, 288)']`，`after tick: locked=False holder=None`。
- Start→Z：`Livingroom` props=2 `[east_door→Basement_Stairs@(560,192), north_door→Start@(336,144)]`；再 Z 回 `Start`；Z#4~#6 交替成功，每次 `locked=False`。
- `_prop_room_pos`：`east_door -> (560, 192)`、`north_door -> (336, 144)`。

判据层（`_evidence/check221_run.txt`）：**38 PASS / 0 FAIL**。全量构建：263 场景 → 虚拟门 **404**（= 420 − 16 autorun）、有门场景 **189**、无非门 prop；`INIT` 0 门、`Start` 2 门、`Bathroom` 1 门、`Livingroom` 2 门；`B8/B9/B10` 负控制（改 3 / 缺 trigger / 不给 routes ⇒ 404→403→403→0）；`B11` Deltarune `town_mid` 11 件 4 门删 oneshot 路由后逐件同；`C7/C8` 真协议持锁/释放/无僵尸锁。

## 5. 数据回填自证（`_evidence/backfill222.txt`）

```
written: len 2223150 -> 2232810 (+9660 bytes) ok=True {'n': 420, 'bad': [], 'n_bad': 0, 'dist': {1: 321, 0: 82, 3: 16, 2: 1}}
```
写前断言「原文件 == `json.dumps(ensure_ascii=False, indent=2)` + CRLF 往返」且「原文件 == 把 trigger 全剥掉后的往返」；写后断言「剥掉 trigger 能逐字节还原原文件」。

## 6. 限制与遗留

- **INIT 仍是当前场景一瞬**：日志里能看到 `灵魂第一次到场景 oneshot.mainline.INIT` 与两行 `判不出明/暗世界` 警告（`_worlds.json` 没登记 oneshot/ut/uty/outertale ⇒ 归 X4，不在本轮）；随后 autorun 才切到 `Start`。行为符合「到达即续走」口径。
- **trigger=0/1/2 都造成可推 Z 的虚拟门**（含 321 条原作「踩格」出口）—— 这是本轮批准的口径①（不可见踩格出口以「看不见的门」存在，贴近按 Z），不是 bug。
- 虚拟门不画任何贴图/新素材（素材零像素改未触碰）；`assets/faces/` 零改动。
- 本轮改了 `check149 A1`（登记第 5 个宿主）与 `check176 B5`（剥 `trigger` 比较）两处老锁判据，均经用户 2026-12-27「改后」批准；不涉其它判据口径。
- **待立轮**：用户 2026-12-27 口述裁定「全部 boss 和主角团都为宿主」——Z 键附身（R5）`POSSESSION_KINDS` 扩范围，需先出方案（跨作品 id 名单 + `check82/check84` 对账口径），已记 `.workbuddy/memory/2026-12-04.md`。
- 既有遗留未动：X4（`_worlds.json` oneshot/ut/uty/outertale 全 unknown 警告、`ch1.hometown.*` bg=None、`'电脑桌面'` 别名）、真库 `npc_life.json` 33 条旧越界、路线图 202/208/209/210/217 F1 待批。

## 7. 五条回报

1. **改动**：见 §1 表（`_routes.json` 420 条 trigger；`item_interact.py` +91/−1；`main.py` +107/−16；`check105` +25；`run_all.py` +30；新 `check221.py` 588 行；按批准改 `check149` +4 / `check176` +28−6；`baseline.json` 15 键；记忆 +3）。
2. **回归**：首遍 `合计：PASS=8720 FAIL=3 套件=200`（两真红 = check149 A1 / check176 B5，停下获批后改）→ 刷基线 15 键 → 复核 `合计：PASS=8723 FAIL=0 套件=200`，**200/200 IDENTICAL**。
3. **证据**：真机 6 张截图 + `probe222_real_machine.txt`（见 §3，`_evidence/real_0*.png`）；离线 `probe222_offline.txt`；判据 `check221_run.txt` 38/0；数值：404 门 / 189 场景 / Start 2 门 `(304,352)/(176,288)` / Livingroom 2 门 `(560,192)/(336,144)` / 虚拟门 world-pos == event_xy×16；签名坐标：宠物挪到 `(1203,20)-(1356,124)`、门 A 屏幕间距 0 px、Start 出生 `(1295,132)`。
4. **关键日志**：见 §3（`OneShot 纯自动房 oneshot.mainline.INIT：autorun ⇒ oneshot.mainline.Start（候选 5 条，取 priority 最小；成功）` 等）。
5. **遗留 + 下轮建议**：§6。下一轮建议按用户裁定先做「附身宿主范围扩大」的方案轮（只出方案：名单来源、`POSSESSION_KINDS` 扩法、`check82/84` 对账与 `_registry.json` 校验、真机验证点）；X4 可并行另立。
