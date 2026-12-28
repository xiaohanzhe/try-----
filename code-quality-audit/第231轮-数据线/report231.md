# 第231轮 · 数据线（跨作品 50 人真的生成 + 缺口登记）

> 类型：执行（用户 2026-12-28 裁定「8，9,10,11，12,那就做」）
> 基线：`main` = `84b7f7c2`（第230轮）
> 证据：`D:/_tmp/regress231_b.txt`（全量回归输出，最终绿）、`D:/_tmp/regress231.txt`（首遍）
> 工具：`_tools/check231.py`（30 条）、`_tools/gen_gaps231.py`（缺口登记生成器）

---

## 0. 四项里只有一件有证据，其余三件**只登记、不猜**

| 项 | 现状 | 本轮处置 |
|---|---|---|
| 50 个跨作品 NPC 永不生成 | `scene=None`、只有 `home`；`_npc_scene_roster` 用 `scene_of` ⇒ 名册恒空 | **做**（见 §1） |
| `_worlds.json` 1156 间 unknown | 跨作品 1152（第77轮 C3/C4 + 第80轮 E 锁死「不猜」）+ Deltarune 4 间（第48轮纪律 2「不猜」） | **登记**（`_gaps.json`） |
| bg=None 1330 间 | 838 间有 bg（837 个 png **全部已接线、0 张闲置**）⇒ 没有可接的现成素材 | **登记** |
| `_routes.json` 437 间无出边 | 只有 21 间有门对象，其余 416 间连门都没有 ⇒ 补边 = 编造 | **登记** |

---

## 1. 跨作品 50 人：在自己家那一间真的生成

### 1.1 根因

`_placement.json` 里 50 个跨作品 NPC（ut 14 / hy 15 / os 21）的条目是**只有 `home`、没有 `scene`**
（第87轮加的"家"列）。而 `_npc_scene_roster()` 判"他在不在这一间"用的是 `book.scene_of(nid)`
（= `scene` 列）⇒ 恒 `None` ⇒ 这 50 人**永远不进任何名册**，也就永远没有身体。

`world_gate` 那边**本来就是通的**（实测 50/50 放行，reason = `home_production:ut` 等）：
`_current_world()` 对 ut/uty/oneshot 场景回落 `'dark'`，而 `world_gate` 的跨作品分支
（第72轮 `RoamScope` + 第114轮 `chapter_matches`）认"自己作品那一侧"。

### 1.2 改法（`ralsei_pet/src/main.py`）

- `_npc_scene_roster()`：`here = roam.resident_of(nid)` → `book.scene_of(nid)` →
  **`book.home_declared(nid)`**（只认**显式登记**的 `home`）。
  ★ 34 条 Deltarune 站位**没有** `home` 这一列 ⇒ `home_declared` 恒 `None` ⇒ **零变化**。
- 落点：这 50 人 `scene_of` 为 `None` ≠ 当前场景 ⇒ 被 `_npc_place_visitors` 当**访客**重定位
  （第216轮 V1 那条路）⇒ 拿到目标场景的 `box` 与坐标。
- ★ 同场景多人会叠在一个点上：`oneshot.mainline.FINALE` 一间 320×240 的房住了 **21 个**
  OneShot 角色，没有 marker ⇒ 21 个人全落在几何中心。
  ⇒ `_npc_nearest_visible_point(scene_id, entry, box, k=0, step=16.0)` 加两个参数：
  - `k` = 取螺旋序里的**第 k 个**可站点（`k=0` 与第230轮**逐值相同**）；
  - `step` = 格距（`_npc_place_visitors` 在**多人**时用 32px，单人仍 16px）；
  - 跨作品场景没有障碍表 ⇒ `obs = []` 也照样按螺旋散开（原来 `if not obs: return 中心`）。

### 1.3 实测

| 场景 | 名册 | body | 落点 |
|---|---|---|---|
| `ut.rooms.room_torhouse1` | 1（ut_toriel） | 1 | (160, 120) |
| `oneshot.mainline.FINALE` | 21 | 21 | **21 个互不相同的点** |
| `uty.rooms.rm_dunes_01` | 2（hy_clover / hy_flowey） | 2 | 2 个不同点 |
| `ch1.kris_room.kris_s_room`（负控制） | 0 | 0 | — |

全量：50/50 在各自 home 场景的名册里、50/50 的 body 在 box 内、同场景无重叠点。

---

## 2. 缺口登记 `ralsei_pet/assets/scenes/_gaps.json`

由 `_tools/gen_gaps231.py` 生成（可重跑），`check231` D 段钉"数字必须与现网一致"：

```json
{
  "worlds_unknown": {"total": 1156, "by_chapter": {"ch1":1,"ch3":1,"ch4":2,"ut":358,"uty":287,"oneshot":263,"outertale":244},
                     "deltarune": ["ch1:136","ch3:110","ch4:159","ch4:166"]},
  "bg_missing":     {"total": 1330, "by_chapter": {"ch1":89,"ch2":178,"ch3":149,"ch4":208,"ch5":155,"ut":20,"uty":287,"outertale":244},
                     "bg_with_image": 838, "bg_files": 837, "bg_files_unused": 0},
  "routes_no_out":  {"total": 437, "by_chapter": {"ch1":3,"ch2":29,"ch3":47,"ch4":46,"ch5":21,"ut":87,"uty":55,"oneshot":67,"outertale":82},
                     "with_door_object": 21}
}
```

★ 为什么**不**填：
- `_worlds.json`：跨作品没有 `global.darkzone` 取证（第77轮 C3/C4、第80轮 E 锁着「一个 light/dark 都不许有」）；
  Deltarune 那 4 间是**光区域里名字带 `_dark`** 的可疑房间（`room_krisroom_dark` / `room_town_krisyard_dark`），
  第48轮纪律 2 明写「不猜」。猜错的后果是「回到光世界」在不该触发时触发、把玩家道具变成垃圾。
- bg：838 间有图、837 个 png **全部已接线**（`bg_files_unused == 0`）⇒ 1330 间里没有一间有现成素材可接；
  uty 287 / outertale 244 无任何素材源；Deltarune 779 的补图要动 E 盘备份（**待拍板 4**，素材零像素改红线）。
- 路由：437 间里只有 21 间有门对象（`obj_door*`），其余 416 间连门都没有 ⇒ 补边就是编造。

---

## 3. 回归锁对账

| 套件 | 改了什么 |
|---|---|
| `check231`（新，30 条） | A 名册回落 8 · B 身体落点 8 · C 全量 50 人 4 · D 缺口登记 6 · E 自检 4 |
| `check230` | E12 的 AST 断言从「`_npc_nearest_visible_point(scene_id, entry, box)` 逐字」改成「真调 + 传 `scene_id, entry, box`」（调用现在带 `k=i, step=...` 跨行）（`--update`） |
| `run_all.py` | 登记 `check231`（套件 206 → 207） |

---

## 4. 回归

- 改前：`PASS=8999 FAIL=0 套件=206`（第230轮基线）
- 改后：**`PASS=9029 FAIL=0 套件=207`，207/207 IDENTICAL，EXIT=0**（`D:/_tmp/regress231_b.txt`）
  - 首遍 `PASS=9029 FAIL=0 套件=207` 但 5 个套件 DIFF（`check182/185/186/190/191`）：
    全是 main.py 变长后的**行号回显** ⇒ `--update` 后复跑全绿。

---

## 5. 遗留 / 诚实说明

- 50 人现在**能生成**了，但只在**自己家那一间**（`home`）；他们**不进 `_npc_roam_roster`**
  （第87轮的口径：进了就会有一群"不在这个世界"的人游荡到 Deltarune 场景里）⇒ 不会自主串门。
- 21 个 OneShot 角色同住 `FINALE` 是按 `_placement.json` 的 `home` 数据来的（不是我编的）。
- `_gaps.json` 是**登记**，不是修复：三件数据缺口仍要用户拍板（见 §2）。
- 第232轮起：声音（原作 SE）/ 楼修复 / 死代码 / 运动成长。
