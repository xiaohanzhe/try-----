# 第221轮 · X3 诊断：OneShot「0 门」（进 OneShot 后无门可推）—— 只读诊断 + 口径方案（未改产品代码）

> 依据：218 轮 R3-a 登记「OneShot INIT/Start 0 门对象 ⇒ 走 A 门进 OneShot 仍无门可推」，本轮把 X3 查到底。
> 类型：**诊断 + 口径确认轮**（产品代码 0 改动；只新增报告、只读分析工具与证据）。

---

## 1. 一句话结论

**不是只坏在 INIT**：263 个 OneShot 场景用真 `_routes.json` 跑 `build_props` 合计 **0 件可交互物 / 0 扇门**。
根因是 **OneShot 的原作出口是 RPG Maker 的「事件格」而不是 `obj_door<A~F>` 门对象**：
420 条 `oneshot_transfer` 路由 / 730 条跨房事件里，**321 条边是"踩上去就传送"的不可见格**、**82 条是按键事件**、**16 条是进房自动（autorun）**；
而场景 `objects` 只收了可见 sprite 格、路由 `when_door` 又是事件名 slug（`south_door` / `north_door` / `exit` / `EV001`…）而非门字母，`_original` 里也没有 `trigger`。
⇒ `build_props` 现有的两条门路径（字母门 / `when_src` 对象门）一路都建不出来；另外 INIT 是"全是 autorun 边"的启动路由房。
**方案见 §6（推荐 X3-A：产品侧按路由+trigger 建"虚拟门"，数据只给 `_original` 补 `trigger` 一个字段），待批准；本轮未改一行产品码。**

---

## 2. 现象复现（真 `RalseiPet()` 离线隔离，`_evidence/probe221_offline.txt`）

环境：`D:/_tmp/exp221_off.py`，`QT_QPA_PLATFORM=offscreen` 800×600，`RALSEI_MEMORY_DIR=D:/_tmp/iso221`（真库复制件、清空 logs），`api_enabled=False`，pump 4.5s 等开场自动台词打完。

| 步骤 | 操作 | 结果（逐字摘录 / 实测值） |
|---|---|---|
| 0 | 启动桌面 | `props=4 ['DoorProp:desktop#0', 'NikoHomeDoorProp:desktop#1', 'DoorProp:desktop#2', 'DoorProp:desktop#3']`；`bus locked=False holder=None`；`_desktop_door_rects` 键=`desk_door_deltarune / desk_door_niko_home / desk_door_oneshot / desk_door_ut`，**A 门 rect=(382, 0, 37, 47)** |
| 1 | 宠物移到 A 门中心（间距 0 px）→ `interact_scene_prop()` | 日志：`交互 ⇒ 门(obj_doorA)（本场景共 4 件可交互物；桌面门 A（宠物↔门 屏幕间距 0 px））：发生了` → `走动完成 ⇒ oneshot.mainline.INIT（主线 · 家/塔/终局、INIT）`；返回 `True scene='oneshot.mainline.INIT'`；**`props=0 []`**；`_tick_item_props()` 后 `locked=False holder=None`（219/220 修好的锁在本轮没有退化） |
| 2 | INIT 里再按一次 Z | 日志：`交互请求：当前场景 oneshot.mainline.INIT 没有可交互物` → **`False`**（不是被锁，真的没有可交互物） |
| 3 | `travel_to_scene('oneshot.mainline.Start')` 后 Z | 过渡成功（`场景过渡换房 ⇒ oneshot.mainline.Start（成功）`）但 `props=0`；Z → `交互请求：当前场景 oneshot.mainline.Start 没有可交互物` → `False` |
| 4 | `travel_to_scene('oneshot.mainline.Livingroom')` 后 Z | 过渡成功；构建时日志：**`门 north door（字母 None）在场景 oneshot.mainline.Livingroom 查不到路由 ⇒ 不建（不造假门）`**；`props=0`；Z → 同上，`False` |
| 5 | `travel_to_scene('oneshot.mainline.Bathroom')` 后 Z | 过渡成功；`props=0`；Z → 同上，`False` |
| 6 | 纯数据（全 263 场景） | `oneshot scenes=263  build_props 合计=0  有物场景=0`；INIT objects=0；Start objects=4（`classified_door=[]`）；Livingroom objects=2（`classified_door=['north door']`）；Bathroom objects=2（`classified_door=[]`） |

**现象一句话**：桌面 A 门 → INIT 能进；**进去之后、以及后续每一个 OneShot 房间，Z 一律「当前场景 … 没有可交互物」**。

---

## 3. 数据盘点（`_evidence/analysis221.txt`，只读）

### 3.1 存量

| 项 | 值 |
|---|---|
| OneShot 场景 | **263**（`_zone.oneshot.*.json`；`_room_geometry` 263 间有 w/h；bg 齐全） |
| 有出边的场景 | 196 |
| `oneshot_transfer` 路由边 | **420**（`_original.kind` 全为 `oneshot_transfer`；`_original` 字段=`chapter, dst_map, dst_room_name, event, event_xy, graphic, kind, n_events, src_map, src_room_name` —— **无 `trigger`**） |
| 原作 code-201 事实（105 轮证据） | `code201_total=826` → `doors_page0_uncond=749` → 去掉自环 19 → 跨房 730 事件 → 按 `(src,dst)` 去重 **420 边**（`_evidence/oneshot_transfers.json`） |

### 3.2 420 条边按触发类型（trigger 只在证据里）

| trigger | 含义 | 边数 | graphic 非空（列联） |
|---|---|---|---|
| 0 | 动作键（对着事件按确认） | **82** | 75 非空 / 7 空 |
| 1 | 玩家踩格（Player Touch） | **321** | 4 非空 / 317 空 |
| 2 | 事件碰触 | **1** | 0 非空 |
| 3 | 进房自动（**Autorun**） | **16** | 3 非空 / 13 空 |

⇒ **`graphic` 不能当 trigger 的代理**（trigger=0 有 7 条空、trigger=1 有 4 条非空）；要区分"玩家可触发"与"自动传送"必须在运行时拿到 `trigger`。

**只有 trigger=3 边的"纯自动房" 7 个**：`oneshot.mainline.INIT`（5 条）、`oneshot.barrens.Docks_2`、`oneshot.glen.Birdhall_3`、`oneshot.refuge.Elevator_Deck_3`、`oneshot.refuge.Elevator_inside`、`oneshot.unzoned.pshot`、`oneshot.unzoned.pshot_2`。
（另有 5 个场景同时有 trigger=3 边与玩家边：`collapse`、`server_room_3`、`Gate_2`、`burial_grounds_PLANE_FIXED`、`Vendor_Street`。）

### 3.3 物件里的"门"

- `objects` 里被 `classify(src)` 判成 `kind='door'` 的实例共 **48 个 / 28 个场景**（`door left`13、`tower door right`7、`elevator doors`5、`elevator door`3、`north door`2、`elevatordoor`2、`countdown door`2、`elevator door left`2，其余各 1）。
- 但其中 **`when_door` slug 与对象名 slug 相同的只有 9 条边**：`Livingroom/Livingroom_2` 的 `north door`、`Water2` 的 `door`、`Hall1` 的 `door 1/2/3`、`Hall2` 的 `door4/Door5/door6`。
- **主线住宅的其余出口在 objects 里根本不存在**：`Start` 的 `south_door`/`west_door`、`Bathroom` 的 `east_door`、`Livingroom` 的 `east_door` 都是 graphic=`''` 的踩格/不可见格。

### 3.4 主线住宅（家）的全部边（原作事实）

| 场景 | when_door | → 目标 | priority | trigger | 事件格 xy（tile） | graphic |
|---|---|---|---|---|---|---|
| INIT | `init` | Start | 3219 | **3** | [0,0] | '' |
| INIT | `init__2` | DEBUG | 3220 | **3** | [0,0] | '' |
| INIT | `init__3` | Last_room | 3221 | **3** | [0,0] | '' |
| INIT | `init__4` | Memory | 3222 | **3** | [0,0] | '' |
| INIT | `init__5` | language_debug | 3223 | **3** | [0,0] | '' |
| Start | `south_door` | Livingroom | 3229 | 1 | [19,22] | '' |
| Start | `west_door` | Bathroom | 3230 | 1 | [11,18] | '' |
| Livingroom | `east_door` | Basement_Stairs | 3224 | 1 | [35,12] | '' |
| Livingroom | `north_door` | Start | 3225 | 1 | [21,9] | `DOORS2` |
| Bathroom | `east_door` | Start | 3142 | 1 | [24,16] | '' |

坐标换算实证：`_room_geometry` `oneshot:2`=Start `w=800,h=480`（=50×30 格 ⇒ **16 px/格**）；Livingroom 事件 [21,9]×16=(336,144)，与场景对象 `north door` 的 `pos=[336,128]` 同列（对象 pos 是 sprite 顶、事件格在下方）。

---

## 4. 根因（代码级，逐条给证据）

### R3-a1 门实体缺席（直接原因：263/263 场景 props=0）

`item_interact.build_props()`（L433）只遍历 `scene['objects']`；OneShot 的 `objects` 是第 81 轮从 TMX **可见 sprite 格**抽的（`pc`/`remote`/`EV*`/`north door`…）。321 条 trigger=1 边（踩格出口）与多数 trigger=0 边的事件格在 `objects` 里没有条目 ⇒ 根本没有可被遍历的"门对象"。
证据：§2 步骤 6；§3.3。

### R3-a2 即使遍历到"门名对象"也配不上路由（日志已实证）

`build_props` 门分支（L535 起）走 `door_letter_of(src)`（L784：只认 `obj_door<单字母 A~F>`）→ `route_for_door(routes, sid, letter, src=..., pos=...)`（L888）：
- `door_letter_of('north door')` → **`None`**；
- 对象级 `_pick(lambda r: r.get('when_src') == src)`：OneShot 420 条边**没有 `when_src`** ⇒ `None`；`letter` 为 None ⇒ 字母级直接 `return None`。
⇒ `门 north door（字母 None）在场景 oneshot.mainline.Livingroom 查不到路由 ⇒ 不建（不造假门）`（§2 步骤 4，逐字）。

**但查表能力其实已经在**：把 `when_door` slug 当 `letter` 参数传进 `route_for_door`，6 例全命中：

| 调用 | 返回 |
|---|---|
| `route_for_door(Start, 'south_door')` | `oneshot.mainline.Livingroom` |
| `route_for_door(Start, 'west_door')` | `oneshot.mainline.Bathroom` |
| `route_for_door(Livingroom, 'north_door')` | `oneshot.mainline.Start` |
| `route_for_door(Livingroom, 'east_door')` | `oneshot.mainline.Basement_Stairs` |
| `route_for_door(Bathroom, 'east_door')` | `oneshot.mainline.Start` |
| `route_for_door(INIT, 'init')` | `oneshot.mainline.Start` |

⇒ **缺的是"建门实体 + 选择器"，不是路由**（`scene_routing` / `_routes.json` 的数据是通的）。

### R3-a3 INIT 是启动路由房（autorun，不是门）

- 桌面 A 门数据 `desktop/A → oneshot.mainline.INIT`（priority 200，`desktop_portal`）是既有口径，且被回归判据钉住：`check111 C2b`「desktop 的 A 门 target = oneshot.mainline.INIT」（另 `check111` 多处用 `obj_doorA`→INIT；`check105 D2` 的既有段指纹含 desktop 段）⇒ **改桌面 A 门落点会动回归判据，不能悄悄做**。
- INIT：`objects=0`；5 条出边全是 `init`、trigger=3、xy [0,0]，目标 {Start, DEBUG, Last_room, Memory, language_debug}。
- 触发条件没入库：105 生成器只收「page0 且无任何触发条件」的 code-201；且源 OSD 目录（`C:\Users\23002\Desktop\项目文件夹\niko的秘密\gamedata\maps`）**现已不在盘上**（`os.path.isdir = False`）⇒ `gen_routes105.py` 不可重跑，`trigger` 只能从证据回填。

### R3-a4 `trigger` 不在运行时路由里

`_routes.json` 420 条 oneshot `_original` 只有 `event/event_xy/graphic/n_events`（见 §3.1）；trigger 只在审计证据 `第105轮…/_evidence/oneshot_transfers.json`。产品要按"玩家可触发 vs 自动"分流，必须把 `trigger` 带进运行时数据（或另建旁表，属重复真源）。

### R3-a5（附属，不属本轮）

`_worlds.json` 对 oneshot 全 `unknown` ⇒ 每次切进切出刷 `WARNING 场景 oneshot.mainline.X 判不出明/暗世界 ⇒ 道具域保持不变（当前=light）`（§2 日志可见）—— 218 轮 R3-b，X4 另立轮，本轮不动。

---

## 5. 已排除的可能（每条给证据）

| 假设 | 结论 | 证据 |
|---|---|---|
| 又被交互锁/冷却卡住（219/220 退化） | ❌ 排除 | §2 步骤 1：A 门成功 后 `locked=False holder=None`，tick 后仍空闲；INIT 的 Z 返回 False 的日志是「**没有可交互物**」而非 `什么也没发生`/`blocked` |
| 路由表没有 OneShot 边 / 目标是孤儿 | ❌ 排除 | 420 边在表；105 轮 B1/B5 全量通过；本轮 `analysis221` 复核 `_original.kind` 全 `oneshot_transfer` |
| `route_for_door` 不认 `when_door` slug | ❌ 排除 | §4 表：传 slug 当 `letter` 6 例全命中 |
| 场景数据/背景/几何缺失 | ❌ 排除 | 263/263 `_room_geometry` 有 w/h；bg 有 `oneshot_map*.png`；§2 进出过渡均成功 |
| 场景切换/travel 失败 | ❌ 排除 | 日志 `场景过渡换房 ⇒ …（成功）`、`走动完成 ⇒ …`；`current_scene` 与目标一致 |
| `_worlds.json` 警告导致无 props | ❌ 排除 | 只是 `world_of_scene` 的 WARNING（兜底 dark），不参与 `build_props`；且 props=0 是纯数据面复现（不依赖运行期） |
| 是 `objects` 为空导致（只有 INIT 空） | ❌ 排除 | Start objects=4 / Livingroom 2 / Bathroom 2，仍 props=0；且 263 场景全为 0 |

---

## 6. 方案（**待批准；本轮未改产品代码**）

### ★ 推荐：X3-A「产品侧虚拟门 + trigger 回填 + 纯自动房续走」

**口径**：原作里 OneShot 的出口 = 事件格（放对位置按 Z / 走到格上 / 进房自动）。本产品是 Z 交互 ⇒
① trigger∈{0,1,2} 的边 → 在产品里建一扇**虚拟 `DoorProp`**（位置 = 原作事件格 `event_xy × 16`，目标 = 路由 `to`，一扇门只属于一条边）；
② trigger=3 的边**不造门**（原作不是玩家推的）→ 落到"纯自动房"时自动续走；
③ 不改素材像素、不改 `_zone.oneshot.*` 的 objects/bg、不改 desktop A→INIT 数据。

| 步骤 | 文件 / 函数 | 怎么改 |
|---|---|---|
| D1 数据 | `ralsei_pet/assets/scenes/_routes.json`（420 条 oneshot 的 `_original`） | 每条 `_original` **增补 `"trigger": <int>`**（取 `第105轮/_evidence/oneshot_transfers.json` 同 `(src_scene,dst_scene)` 边的 `events[].trigger`；实测每条边内部一致：0×82 / 1×321 / 2×1 / 3×16）。由一次性回填脚本写（本轮 `_tools/` 留脚本、可复核），保持 2 空格缩进 / CRLF / 原键序；**不改**条数、`when_door`、`priority`、`to` 或既有 447 条段。`check105` 追加一条「oneshot 每条 `_original.trigger` == 证据 events 的 trigger」（既有 B1~B5/C1~C6/D 一条不动、无需改指纹）。 |
| P1 建门 | `ralsei_pet/modules/item_interact.py` `DoorProp.__init__`（+`pos=None` 可选） & `build_props()`（objects 循环之后） | 若 `routes` 里存在 `when_scene==sid` 且 `_original.kind=='oneshot_transfer'` 的边 ⇒ 为每条 **trigger≠3** 的边建 `DoorProp(key='%s#route:%s' % (sid, when_door), src=(event or 'oneshot_transfer'), door_letter=None, target_scene=r['to'], on_enter=on_enter, present=present, bus=bus, pos=(event_xy[0]*16, event_xy[1]*16))`；**缺 trigger 的边一律跳过并记日志**（宁缺不猜）。TILE=16（实证 §3.4）。key 用非数字后缀 ⇒ `_soul_prop_index` 判不出数字、不撞 `<sid>#<idx>` 既有契约。 |
| P2 选门 | `ralsei_pet/src/main.py` `_soul_pick_prop()`、`_npc_interact_pick_prop()` | 取每件 prop 的坐标：`_soul_prop_index(key)` → `objects[i].pos`（老路优先）；认不出 ⇒ 回退 `getattr(prop,'pos',None)`；并去掉"objects 为空 ⇒ 直接返回"的早退（有 `pos` 的虚拟门仍能被选）。Deltarune 门仍走原路，行为不变。 |
| P3 自动房 | `ralsei_pet/src/main.py` `_item_enter_scene()`（`scene.switch()` 成功之后） + 新 `_oneshot_autorun_follow(sid)` | 若目标房间**没有玩家可触发的 oneshot 边（trigger≠3）**、且有 `trigger==3` 的 oneshot 边 ⇒ 取 **priority 最小**的目标自动再 `switch`（最多 2 跳、visited 防环、每次记日志 `纯自动房 … autorun ⇒ X（候选 N 条，取 priority 最小）`）。实测只命中 7 个纯自动房；INIT（5 条）→ Start（3219 最小）；其余 6 个各只有 1 条候选。 |
| T1 判据 | 新增 `code-quality-audit/第222轮…/_tools/check221.py`，登记 `run_all.py` + `baseline.json` | A 数据：420 条 `_original.trigger` 与证据逐条一致、其余字段不变；B 构建（真数据+真 `build_props`）：Start=2 门 {south_door→Livingroom, west_door→Bathroom}、Livingroom=2 门（`north door` 不重复造）、Bathroom=1 门→Start、INIT=0 门、全 263 场景门数合计 **404**（=420−16）、无 trigger-3 门、门 `pos==event_xy*16`；负控制：某条 trigger 改 3 ⇒ 少 1 门；去 routes ⇒ 虚拟门 0 且 Deltarune 门数与改前逐条相同；C 选门/锁：假宿主假 bus 下虚拟门进候选，`interact` 换房后不留僵尸锁；D 端到端（offscreen 真 `RalseiPet()`）：桌面 A 门 →（INIT 自动过）→ `oneshot.mainline.Start` → Z → `Livingroom` → Z → `Start`；E 真机截图：A 门进 Start（画面=OneShot 房间）、Z 推门后日志 `走动完成 ⇒ oneshot.mainline.Livingroom`。 |

**预期用户可见**：桌面 A 门按 Z ⇒ 过渡后**直接站在 Start 卧室**（背景 `oneshot_map2.png` + 4 个物件）；
在 Start 按 Z ⇒ 推最近的门（南门→Livingroom / 西门→Bathroom）；Livingroom Z→Start 或 Basement_Stairs；Bathroom Z→Start；
全 OneShot 404 条玩家可触发边（82 按键 + 321 踩格 + 1 事件碰触）都可推；16 条 autorun 不造门。

**风险 / 不做 / 已知限制（如实登记）**：
- 不改 `assets/faces` 与任何素材像素；不改 `_zone.oneshot.*`（objects/bg/几何）；不改 `_worlds.json`（X4）；不改 desktop A→INIT 数据（check111 C2b 原样绿）；不动 `scene_routing.match` 聊天寻路；不改 Deltarune 门路径/规则。
- 限制①：321 条踩格出口在画面上**无提示**（原作也没有，要踩上去）；本产品用 Z 选最近的门 ⇒ 能交互，但画面上看不见门。
- 限制②：合并边（`n_events>1`，如 `X_room→study` 7 个 `exit` 格合 1 条边）只在**代表事件格**（events 按 (名,x,y) 最小）有 1 个交互点。
- 限制③：INIT 的 5 个 `init` 分支缺触发条件（原 OSD 已失、生成器不可重跑）⇒ 取 priority 最小 = Start；DEBUG / Last_room / Memory / language_debug 不另开入口（也已不在正常玩家路径上）。
- 需要动的旧套件：行号回显类（`check182/185/186/190/191/195` 等）改后按老规矩逐条核对再 `--update`；`check105` 仅新增一条，其余判据零改动；`check111` 零改动。

### 备选：X3-B「数据侧补门对象」（不推荐）

在 `_zone.oneshot.*.json` 的 `objects` 里为事件格补 `obj_door_*` 条目（可见 82 条复用 `oneshot_cells/` 现成 sprite，不可见 321 条需要新 `invisible` 语义），并给 420 条路由补 `when_src`。
代价：改 263 个场景分片 + 渲染/物件普查/分类检查大面积；`objects` 的语义是"可见 sprite 格"，塞不可见门是语义污染；第 81 轮生成器依赖的源数据已不在盘上。

### 备选：X3-C「只做可见门（trigger=0）+ 踩格」（不推荐）

只建 82 条动作键门（且其中仅 9 条与现成 door 对象 slug 对上），其余 321 条要新写"角色站在出口格即传送"的逐帧重叠判定（本产品场景交互模型是 Z 选物，没有踩格物理）。Start 的两扇出口全是不可见踩格，INIT 仍是 autorun ⇒ 家还是走不通，复杂度更高。

---

## 7. 等用户拍板（一句话批准即可 ⇒ 第222轮纯执行）

1. **口径**：OneShot 出口做成「可推的虚拟门（Z 交互，按原作事件格定位）」；321 条不可见踩格出口也以"看不见的门"存在（贴近按 Z）——同意吗？
2. **数据**：允许给 `_routes.json` 420 条 oneshot `_original` 补 `"trigger"` 一个字段（不改其他），并在 `check105` 加一条核对？
3. **INIT**：按「纯自动房到达即续走（取 priority 最小 = Start）」处理，**不**改 desktop A→INIT（`check111` 原样绿）——同意吗？

---

## 8. 本轮 5 条回报

1. **改了哪些文件 / 函数 / 多少行**：**产品代码 0 行改动**。新增（2 文件 + 3 证据）：
   - `code-quality-audit/第221轮-OneShot门诊断/report221.md`（本文件）
   - `code-quality-audit/第221轮-OneShot门诊断/_tools/analyze221.py`（只读统计工具）
   - `_evidence/analysis221.txt`、`_evidence/probe221_offline.txt`、`_evidence/regress221_readonly.txt`
   - 探针（未进仓库）：`D:/_tmp/exp221_off.py`、`D:/_tmp/exp221_off.out`、`D:/_tmp/regress221_readonly.txt`
2. **回归结果原样贴出**（未改码，只读全量）：
   ```
   C:\Python311\python.exe code-quality-audit\regress\run_all.py
   合计：PASS=8683 FAIL=0  套件=199        （199/199 IDENTICAL，0 DIFF，RC=0）
   ```
3. **截图路径 + 关键坐标 / 数值**：本轮为诊断轮、未改码、**无新增真机截图**（现象用离线真产品路径复现，见 §2；218 轮真机 `real218_02_after_z1_town_mid.png` 已录 A 门→INIT 成功）。关键数值：A 门 rect=(382,0,37,47)（离线 800×600，按引擎原生 2560×1600 比例见 219/220 轮真机 `real220`）；Start 事件格 `south_door [19,22]×16=(304,352)`、`west_door [11,18]×16=(176,288)`；Livingroom `east_door (560,192)`、`north_door (336,144)`；Bathroom `east_door (384,256)`；INIT `init [0,0]`。
4. **关键日志行**（逐字，`probe221_offline.txt`）：
   - `交互 ⇒ 门(obj_doorA)（本场景共 4 件可交互物；桌面门 A（宠物↔门 屏幕间距 0 px））：发生了`
   - `走动完成 ⇒ oneshot.mainline.INIT（主线 · 家/塔/终局、INIT）`
   - `交互请求：当前场景 oneshot.mainline.INIT 没有可交互物`
   - `门 north door（字母 None）在场景 oneshot.mainline.Livingroom 查不到路由 ⇒ 不建（不造假门）`
   - `交互请求：当前场景 oneshot.mainline.Start 没有可交互物`（Livingroom / Bathroom 同句）
   - `oneshot scenes=263  build_props 合计=0  有物场景=0`
5. **遗留问题 + 下一轮建议**：
   - **下一轮（222）**：若 §7 三条批准 ⇒ 按 **X3-A** 执行（D1 trigger 回填 + P1 虚拟门 + P2 选门坐标回退 + P3 纯自动房续走 + `check221` + 全量回归 + 真机「A 门进 Start → Z 推门到 Livingroom」双截图）。
   - 遗留：R3-a 之外仍有 218 的 **R3-b**（`_worlds.json` unknown 警告）/ **R3-c**（`ch1.hometown.*` bg=None）/ **R3-d**（`'电脑桌面'` 别名）= X4 另立轮；`assets/faces` 零像素改红线不碰；真库 `npc_life.json` 33 条旧越界与真库 log 被 `check162` 追加为既有遗留；路线图 202/208/209/210/217 F1 仍待批；OneShot 进/出仍会刷 `判不出明/暗世界` 警告（X4 时一并清）。
