# 第216轮 · NPC 门图可达 / 越界驻留清洗 / 访客落点 —— 执行报告

> 类型：**执行轮**（用户已批 P1 + P2 + V1，且要求「先按记忆里之前对场景系统的要求做」）。
> 依据：`report215.md` 诊断（只出方案）+ `.workbuddy/memory/MEMORY.md` §7 / §52 / §87 / §109.2 / §109.5 / §117 / §124.4 / §164 / §191 / §196。
> 改动范围：`ralsei_pet/src/main.py`（+259/-4）· `ralsei_pet/modules/npc_placement.py`（+21/-5）· `regress/run_all.py`（+24）· `regress/baseline.json` · `第56轮/_tools/mutate56.py`（工具修复）· 本轮新增 `check216.py` / `_evidence/` / 本报告。
> **未动**：`npc_roam.py` / `npc_intent.py` / `npc_system.py` / `scene_routing.py` / `scene_controller.py` / `scene_system.py` / 任何素材 / 任何已有判据的断言语义（只刷新了行号回显型基线）。

---

## 1. 记忆里的规则 → 与本轮落地方式对照

| 记忆条目 | 原文口径（摘） | 本轮怎么落 |
|---|---|---|
| §7 最高口径 | 「把原作的世界搬到桌面（桌面即场景）·一切根据原作·素材都从这里找」 | 不改素材、不改场景数据；只改 NPC 的「去哪、在哪生成」 |
| **§109.2 桌面 4 门** | 「不是桌面只有一扇门……**记住这 4 个门挨着屏幕边框**」「**当作原作门一样逐门寻路**」「其他的维持原作玩家视角下的门的样子就好」 | **可达集改为门图 BFS（逐门寻路）**，`_routes.json` 的 `when_scene→to` 构成有向邻接；**不做 report215 原推荐的「章节池 A」**（章节池=瞬移，违背「逐门寻路」）。桌面 4 门（A→oneshot、B→oneshot、C→ut、D→ch1）保留现状不动，`desktop` 场景本身不从门图外扩（跨章与 desktop 边在邻接构建时跳过） |
| **§117** | 「门全 `visible:False`、落点=`obj_marker*`」「**无门 = 不可达**」「可信层＝锚点/校验（禁裁剪）」 | BFS 只走 `_routes.json` 真实边；**站点筛选仍只认既有 `world_gate`（锚点/校验），不新造规则**；uty 无路由、671 场景无出边如实接受为不可达 |
| §109.5 灵魂视角 | 「**我的视角只和灵魂一起，他们自己移动不会导致场景显示切换，但这不意味着他们离开桌面就不存在**」「任何人都可以派去做任务」 | 本轮不加视角切换、不设「主角专属」；34 名有站位者**一视同仁**用各自门图可达集 |
| §52 / 第56轮 | 「参考原作给他们设定的初始在城堡镇里的位置…**只有主角团最多加个 lancer 能来电脑桌面**，其余不能」 | 桌面闸 `world_gate` 第 0 条原样复用（先于光世界判）；桌面可达集在 `reachable_for` 里恒排除 `desktop`（先把 `desktop` 从邻接跳过 + 结果里跳过） |
| §87 每人一个家 | `scene`=当前站位、`home`=静态归属；`home_of()` 优先 home > scene > None | `reachable_for` 起点 = `book.home_of(nid) or book.scene_of(nid)`；清洗掉的驻留回落家（`drop` 后 `resident_of` 为 None ⇒ 走静态归属） |
| §124.4 可达账 | A OneShot 160 / B Niko 家 6 / C UT 33 / D Deltarune 6 / 并集 **199** | 本轮把可达口径从「章节池 130~1015/人」收紧到「门图 BFS 1~60/人，并集 **328**」（含 2168 场景中所有章节的房门连通者，与 124 的 199 是不同口径，见 §5 遗留 V3） |
| §164 2.5D | 桌面＝世界的一间房、窗口＝悬空的板 | 未动渲染/遮挡 |
| §191 / §196 | 「79% 的人原作就不动」「站位照原作」 | **P3 不做**：27 个 `stand` 仍 `stand`，不给他们加踱步 |

---

## 2. 改码清单

### 2.1 `ralsei_pet/src/main.py`

| 函数 | 位置 | 做了什么 | 大约行数 |
|---|---|---|---|
| `_npc_scene_markers(self, scene_id, entry=None)`（**新增**） | ~L4458 | `scene_system_mod.load_scene(scene_id, entry=entry)` 收集 `src.startswith('obj_marker')` 的 `pos` → 排序 `[(x,y)]`；读不到 ⇒ `[]` | +22 |
| `_npc_place_visitors(self, scene_id, ids)`（**新增**） | ~L4490 | 访客（`ids` 里 `book.scene_of(nid) != scene_id` 者）**按目标场景重定位**：`box = book.box_in_scene(scene_id, entry['original_room_id'])`；`markers` 非空 ⇒ 按 `sum((i+1)*ord(ch)) % len(markers)` 选一个 `obj_marker` 坐标、`mode=stand`；无 marker 但有盒 ⇒ 盒中心；两者皆无 ⇒ 不重定位（返回 0）。返回落位数 | +65 |
| `_npc_seed_bodies`（改房间分支） | ~L4556 | ★ **空名册守卫**：`_ids = self._npc_scene_roster(scene_id)`；`self.npc_bodies = book.initial_bodies(_ids) if _ids else {}`（旧 `initial_bodies([])` 语义=「没给名单⇒全体 84 人」，无居民房间会全员上阵——本轮自查抓到）；随后 `try: self._npc_place_visitors(scene_id, _ids)`，异常只记 debug 不崩 | +14/-4 |
| `_npc_roam_tick`（改） | ~L5809 | ① `book is None` 早退后先 `self._npc_roam_clean_stays()`；② 去掉 `reach = self._npc_roam_reachable()`，改传 `reachable_of=self._npc_roam_reachable_for`（`npc_roam.step` 的 `_call(fn,nid)` 两参约定） | +9/-3 |
| `_npc_roam_route_graph(self)`（**新增**） | ~L7102 | 从 `self.scene.load_routes()`（拿不到/不 ok 时回落 `scene_routing.load_routes()`）构建有向邻接：**跳过 desktop 与跨章边**，缓存 `self._npc_roam_adj_cache`；异常 ⇒ `{}` | +40 |
| `_npc_roam_reachable_for(self, npc_id, _default=None)`（**新增**） | ~L7146 | 从 `book.home_of(nid) or book.scene_of(nid)` 沿门图 BFS；对每个可达 `sid`（排序、跳过 desktop）现算 `world = scene_system_mod.world_of_scene(rec) or 'dark'` 与 `npc_system_mod.world_gate(npc, world, scene_id=sid)`，过闸才进结果；缓存 `self._npc_roam_reach_cache[npc_id]` | +55 |
| `_npc_roam_clean_stays(self)`（**新增**） | ~L7218 | 首拍执行一次：`roam.ids()` 里每人的 `resident_of(nid)` 若不在 `_npc_roam_reachable_for(nid)` ⇒ `roam.drop(nid)` + `_log.info('NPC %s 的驻留 %s 不在其门图可达集（原原因 %s）⇒ 清除，回落静态归属')`；若有清 ⇒ 重建当前场景身体 + `self._npc_plan_save()`（**不用 `force=True`**：首拍 `last_save==0.0` 仍立刻落盘，保住 `check158 B7` 「全文件 `force=True` 生产路径唯一=退出兜底」） | +55 |
| `_npc_roam_reachable`（**保留未动**） | — | 旧方法原样在（`check79 W4` 锁其存在）；但 `_npc_roam_tick` 已不再调用它 | 0 |

### 2.2 `ralsei_pet/modules/npc_placement.py`（纯 LF，未改 EOL）

- `PlacementBook.scene_room_wh(self, scene_id, room_id)`（新增）：按**指定场景**几何取 `(w,h,name)`（走 `_room_geometry` 的 `ch{n}:{计数}` 键，未知/无 ⇒ None）。
- `PlacementBook.box_in_scene(self, scene_id, room_id, margin=None)`（新增）：`WanderBox(w, h, margin=m, name=name)`。
- `room_wh(npc_id)` 委托 `scene_room_wh(p.scene, p.room_id)`（行为不变）；`box_of` / `body_of` / `initial_bodies` 未动。

### 2.3 回归夹具 / 判据

- `regress/run_all.py`：`SUITES` 新增 `check216`（`offscreen:True`，**不入 `HERMETIC_IDS`**：不构造 `RalseiPet`、不碰 `data_store`/`D:/RalseiMemory`，只读 JSON + AST）。
- `第216轮-NPC门图可达与访客落点/_tools/check216.py`（**新增 475 行，50 条**）：
  - A 门图可达（16）：34 人可达非空、邻接 >1000 节点、全同章、无 desktop、含家、全过 `world_gate`、锚点值（dumpster=1 / ralsei=8 / spamton=60）、并集 328、328 间全有几何、`_call` 两参调用、缓存同一对象、旧方法仍在、负控制（玩家菜单 reach 不属 ralsei 门图）。
  - B 接线 AST（12）：六方法存在、`reachable_of=self._npc_roam_reachable_for`、tick 不再调 `_npc_roam_reachable`、tick 调 `_npc_roam_clean_stays`、seed 的空名册守卫 IfExp、visitors 三件套调用、clean 调 `reachable_for`+`drop`、reachable_for 调 `_npc_roam_route_graph`+`world_gate`、route_graph 调 `load_routes`。
  - C 清洗（7）：kris/susie 越界被清、ralsei 在家 & toriel 在其可达处保留、被清者 `resident_of` 为 None、plans 不动、第二次 `[]`、之后新塞不再清、关闸负控制不置标记。
  - D 访客落点（12）：真场景 `ch2.my_castle_town.my_castle_town`（3 markers）访客 ralsei 的 `scene`/盒（1520×1600）/坐标（marker `(746.0,1495.0)`）/`mode==stand`；同场景居民 kris 走原盒；两者并存；无 marker 场景 `ch1.card_castle.cc_fountain` 落中心 (320,240)/(640×480)；未知场景不重定位；**空名册房间 `ch2.kris_room.kris_s_room` 0 body**；`scene_room_wh` 正/负控制。
  - E 自检（3）：文件在盘、方法属于 `RalseiPet`、判据名唯一且 ≥30。
- `regress/baseline.json`：新增 `check216`（PASS=50）；刷新 6 个**行号回显型**套件（`check182/185/186/190/191/195`，逐条看过 diff 全是行号/计数回显漂移，非行为变化）；`check158` 修复后直接 IDENTICAL 无需刷新。
- `第56轮/_tools/mutate56.py`（工具修复，不影响产品）：① M11 锚点改配新 `_npc_seed_bodies` 单行；② 多行锚点按文件自身 EOL 适配（`main.py`/`npc_system.py` 是 CRLF）；③ `run_check` 强制隔离 `RALSEI_MEMORY_DIR` 并 `cwd=套件目录`（当前 shell 带 `RALSEI_MEMORY_DIR=D:\RalseiMemory` 时真机段会读到真实 `npc_life.json` 的驻留覆盖 ⇒ 假红）。修后 **12/12 全命中，还原后全绿**。

---

## 3. 验收 · 回归（原样）

### 3.1 全量回归（改后，第二次：`D:/_tmp/full216b.txt`）

```
合计：PASS=8621 FAIL=0  套件=197
EXIT=0
```

逐行 `IDENTICAL`（含 `check216 0 50 0 IDENTICAL`、`npc_place56 0 139 0 IDENTICAL`、`check158 0 25 0 IDENTICAL`）。首跑出现过 3+6 条 DIFF，全部为回显型（见 §3.2），无一条行为断言变化。

### 3.2 首跑 DIFF 归因

| 套件 | 现象 | 归因 | 处置 |
|---|---|---|---|
| check188/189/190（行号） | 回显行号位移 | main.py 插入 ~250 行（diff +259/-4） | `--update` 刷新，复跑 IDENTICAL |
| check158 | **真 FAIL**：`生活档强写=2 处` | 本轮误在 `_npc_roam_clean_stays` 里写了 `_npc_plan_save(force=True)`，打破 B7「全文件 force=True 唯一=退出兜底」 | **改代码**（改非 force，首拍 `last_save==0.0` 仍即刻落盘）→ check158 25 PASS IDENTICAL |
| check182/185/186/190/195/191 | 行号/C1~C6 回显（如 本体@10977→11226、camera@4572→4655、属性数 466→469） | 同上，插入行引起 | `--update` 刷新，复跑 IDENTICAL |

### 3.3 隔离真机冒烟（不碰 `D:/RalseiMemory`，`RALSEI_MEMORY_DIR=D:/_tmp/iso216`，offscreen）

证据：`_evidence/probe216_boot.txt`（101 行）、`_evidence/probe216_visit.txt`（101 行）、`_evidence/iso216_npc_life_after_first_tick.json`。

```
probe216_boot: scene=desktop roam_enabled=True stays_before=34
... 33 条 'NPC X 的驻留 Y 不在其门图可达集（原原因 …）⇒ 清除，回落静态归属'
first tick out: decided=33 expired=1 moved=33
stays_after=33 out_of_reach_after=[]
sample stays: [('ralsei', 'ch2.ralsei_room.dw_ralsei_castle_front'), ('kris', 'ch2.card_castle.cc_lancer'), ('susie', 'ch2.ralsei_room.dw_ralsei_castle_2f'), ('toriel', 'ch1.hometown.town_shelter'), ...]
probe216_boot: DONE
```

```
picked visitor: ('ralsei', 'ch2.ralsei_room.dw_ralsei_castle_2f', 'ch2.ralsei_room.dw_ralsei_castle_front')
visitor body: ('ch2.ralsei_room.dw_ralsei_castle_2f', 551.0, 226.0, '<WanderBox room_dw_ralsei_castle_2f 1280x480 [24..1256, 24..456]>')
home_wh=(1000.0, 1000.0, 'room_dw_ralsei_castle_front') target_wh=(1280.0, 480.0, 'room_dw_ralsei_castle_2f')
markers=3 sample=[(120.0, 361.0), (551.0, 226.0), (823.0, 230.0)]
body box == target box: True
body xy == marker point: True
```

- 首拍：34 条旧驻留中 33 条越界被清（仅 berdly→`ch2.kris_room.kris_s_room` 原本就在其门图内，保留后又被正常重决策），新驻留 **0 条越界**；每一条 `自己挪到了` 的目标均在该 NPC 自己门图可达集内（`probe216_evidence.txt §1` 给出每人 `n=1~60`）。
- 访客落点：ralsei 作为访客进 `dw_ralsei_castle_2f`，身体盒 = 目标场景几何 1280×480（**不是**他家的 1000×1000），坐标落在 `obj_marker*` 点 (551,226)。
- `_evidence/probe216_evidence.txt`（73 行）：门图 nodes=1496 / edges=2825；34 人每人 `home / n / home_in=True`；现盘 `D:/RalseiMemory/npc_life.json` 34 条驻留逐条判定 **33 False / 1 True（berdly）**。

### 3.4 check56 变异体检（`mutate56.py`）

```
== 基线 ==  rc=0 FAIL=0 []
[PASS] M1 … [PASS] M11 房间站位不再按场景筛 ⇒ 报红 1 条，命中期望(T16)：['T16']
[PASS] M12 开局不播身体 ⇒ 报红 2 条，命中期望(T13)：['T13'] ['T13', 'T5']
== 还原后 ==  FAIL=0 (全绿)
==== 鉴别力体检通过 ====
```

---

## 4. 本轮 5 条回报（按项目指令 §4）

1. **改了哪些文件/函数/行数**：`main.py` +259/-4（新增 `_npc_scene_markers` / `_npc_place_visitors` / `_npc_roam_route_graph` / `_npc_roam_reachable_for` / `_npc_roam_clean_stays`，改 `_npc_seed_bodies` 房间分支、`_npc_roam_tick`）×`npc_placement.py` +21/-5（新增 `scene_room_wh` / `box_in_scene`）×`run_all.py` +24 ×`baseline.json` ×`mutate56.py`（工具）×新增 `check216.py`（475 行 50 条）+ 证据 4 份 + 本报告。
2. **回归结果**：`合计：PASS=8621 FAIL=0  套件=197`、`EXIT=0`（全部 IDENTICAL；`check216` 50/0）。
3. **截图路径 + 关键坐标/数值**：本轮无截图（改的是门图可达与落点判定，肉眼可见效果要在「走进目标场景」画面才能看到，留待用户真机确认）；数值证据：`stays_before=34 → 清除 33 → stays_after=33 / out_of_reach=[]`；访客体盒 1280×480（目标 `room_dw_ralsei_castle_2f`）vs 家 1000×1000，坐标 (551.0, 226.0) ∈ markers。
4. **关键日志行**：`NPC ralsei 的驻留 ch4.kris_room.kris_s_room 不在其门图可达集（原原因 wander）⇒ 清除，回落静态归属`；`first tick out: decided=33 expired=1 moved=33`；`body box == target box: True`。
5. **遗留问题 + 下一轮建议**：见 §5。

---

## 5. 遗留（如实登记，未做）

| # | 事项 | 现状 / 原因 | 影响 |
|---|---|---|---|
| G1 | `dumpster` 可达=**1**（只在家 `ch2.hometown.town_apartments`） | 该场景在 `_routes.json` 无任何门边（第215轮勘察已知） | 他只能在家，不会出门也不再被丢去跨作品入口——按「无门=不可达」是正确结果 |
| G2 | uty 路由 **0 条** / 671/2168 场景无出边 | 数据层缺口，本轮不补（补边=改场景数据，超本轮范围） | 落在这些场景里的 NPC 即便有站位也不可达；本轮只保证不越界 |
| G3 | 115/328 可达目的地**无 `obj_marker*`** | V1 回退：落房间几何中心 | 能用；如要全按 §117「落点=obj_marker」需补 marker 数据（可选 V2 后续） |
| G4 | 50 条跨作品「家条目」`scene=None` | 仍永不入 roster/不入世界（§87） | 可选遗留 V2（补站位）= 另一轮「扩编」，需用户拍板 |
| G5 | 27 个 `stand` 仍站桩（P3 不做） | 按 §191「79% 的人原作就不动」 | 若用户希望「看得见的走动」需另立轮（"踱步"是行为变更） |
| G6 | 旧 `_npc_roam_reachable()`（玩家菜单视角）保留但无人调用 | `check79 W4` 锁其存在 | 保留即可；可选 V5`destinations()` 收窄，未做 |
| G7 | 真机真库 `D:/RalseiMemory/npc_life.json` 仍是 33 条旧越界驻留 | 本轮**只在隔离库**跑了首拍（未启动真实桌宠） | **下次真实启动时首拍会自动清洗并落盘**，属预期行为；先告知用户 |

**下一轮建议**：按轮次表 201 的桌面四扇门贴屏已裁定在先？本轮为「场景系统」插入执行（用户直接批示），未动 201。建议用户真机启动一次确认：① 日志出现 33 条「清除，回落静态归属」且之后目的地不再出现 ut/uty/oneshot/outertale（桌面闸）；② 进入一个有人驻留的 ch 房间看到访客按 marker 站好。其后按原轮次表推进（202 本体消失诊断 / 203 输入框三 bug）。

---

## 6. 待用户裁定（未变，未猜）

1. 声音 209：原作 SE 音效 vs 系统 TTS。
2. `open_browser`：开网址算不算「开文件」。
3. 若 202 之后要动 `assets/faces/`：素材零像素改属红线，需先裁定。
