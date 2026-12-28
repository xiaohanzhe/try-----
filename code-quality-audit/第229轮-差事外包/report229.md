# 第229轮 · 差事外包（概率 + 冷却 + 同时上限）

> 类型：执行（用户 2026-12-28 裁定）
> 基线：`main` = `c2960ad4`（第228轮）
> 证据：`D:/_tmp/regress229_a.txt`（全量回归输出）、`D:/_tmp/probe229.py`（探针）
> 工具：`_tools/check229.py`（38 条）

---

## 0. 用户口径（逐字）

- 「我希望做到能和你一样会外包（也就是你在互联网上的大肥鱼那样的会主动找外包的，但，别太主动了，要么过于懒了就）」
- 「简单任务你也可以外包，加油吧，相信自己」

---

## 1. 设计：外包是什么、节流在哪

**外包** = 被派活的人把**简单任务**转手给另一个**空闲**的 NPC 去办（活从 A 的看板条目变成 B 的）。

三条节流（缺一条就会变成"见活就推"）：

| 节流 | 常量 | 值 | 为什么 |
|---|---|---|---|
| 概率 | `OUTSOURCE_CHANCE` | `0.35` | 「别太主动了」——不是每件都外包 |
| 冷却 | `OUTSOURCE_COOLDOWN` | `900.0` 秒 | 同一个人两次外包之间至少隔 15 分钟 |
| 同时上限 | `MAX_OUTSOURCED` | `3` | 全看板最多 3 条外包在办 |

另加一条**范围**闸：`OUTSOURCE_MAX_WORK = 300.0`（= `DEFAULT_WORK_SECONDS`）——
只外包"简单任务"（办事时长 ≤ 5 分钟）。

掷骰用**稳定哈希**（`_roll(key, chance)`，与第198轮记错机制同规）：同一件事每次掷出同一个结果
⇒ 可重放、可判据；不用 `random`（"有时红"的判据等于没有判据），也不用 `hashlib`
（`npc_errand.py` 顶层只许 `import collections`，check113 A1 按 AST 钉）。

---

## 2. 改了什么

### 2.1 机制层 `ralsei_pet/modules/npc_errand.py`

- 常量：`OUTSOURCE_CHANCE` / `OUTSOURCE_COOLDOWN` / `MAX_OUTSOURCED` / `OUTSOURCE_MAX_WORK`
- `_roll(key, chance)`：稳定哈希掷骰
- `Errand.delegated_by`（`''` = 直接派的；否则 = 外包者 id）+ `to_dict` / `from_dict`（老档缺字段 ⇒ `''`）
- `ErrandBoard.__init__(..., outsource=None)` + `self._outsource_at`（冷却表，随档落盘）
- `ErrandBoard.outsource(now, from_npc, to_npc, dest_scene, what, travel=, work=, result=, chance=)`：
  九道闸 —— ① 看板开着 ② 名字合法（同 `assign` 的 strip 规则）③ 不是外包给自己
  ④ 接手人手上没有在办 ⑤ 同时外包数 < `MAX_OUTSOURCED` ⑥ 外包者冷却已过
  ⑦ 只外包简单任务（`work <= OUTSOURCE_MAX_WORK`）⑧ 掷骰命中 ⑨ 名额未满（`MAX_ERRANDS`）
- `can_outsource(now, from_npc)` / `outsource_cooldown_left(now, from_npc)` / `outsourced_count()`
- `to_dict` / `from_dict` 带 `outsource` 键（`WIRING` **七键不变** —— check150 A25 钉着）

### 2.2 宿主 `ralsei_pet/src/main.py`

- 类属性 `NPC_ERRAND_OUTSOURCE = True`（**只认实例上真有这个属性**的宿主：
  第150~158轮那些轻宿主桩没有它 ⇒ 不外包 ⇒ 老锁零回归）
- 模块级函数 `_errand_outsource_pick(owner, npc_id, dest_scene)`：挑候选人 ——
  不是自己 / 手上没有在办 / 过得了 `_npc_errand_gate`；**同世界优先**，再按 id（确定性）
- 模块级函数 `_errand_try_outsource(owner, npc_id, dest_scene, what, now, errand)`：
  调 `board.outsource(...)`；成功 ⇒ `board.abort(npc_id)`（原被派者那条撤掉）+
  给原被派者记一条「我把「…」交给 X 去办了」
  ★ 为什么是**模块级函数**而不是方法：轻宿主直接挂 `assign_errand = RalseiPet.assign_errand`，
  桩上没有这个方法 ⇒ `AttributeError` 会被 `_npc_errand_demo` 的 `except` 吞掉
  （第一版实测症状：check151「示范差事派不出去」）—— 与 `_errand_given_up_add` 同一条理由
- `assign_errand()` 末尾：派成之后试一次外包；成功 ⇒ 返回接手人那条 `Errand`
- `_npc_errand_tick()`：`finished` 里 `delegated_by` 非空 ⇒ 给**外包者**记一条
  「X 帮我把「…」办完了」（外包闭环：他托出去的事有回音）

---

## 3. 回归锁对账

| 套件 | 改了什么 |
|---|---|
| `check229`（新，38 条） | A 常量 4 · B 机制层 14 · C 持久化 4 · D 宿主接线 12 · E 自检 4 |
| `check150` | F7 门控调用点 3 → 4 处（外包挑人也要过门控）（`--update`） |
| `check157` | B1 顶层键 4 → 5（+`outsource`）；B4 `to_dict` 三键 → 四键（`--update`） |
| `check158` | A10 键列表回显（`--update`） |
| `check227` | E2 detail 原来回显 `digests.keys()`（相对 `time.time()` 算的日期）⇒ 跨零点跑基线就 DIFF（第194轮"回显墙钟值"老坑），改成只回显计数/布尔（`--update`） |
| `check182` / `check185` / `check186` / `check190` / `check191` | main.py 变长后的行号回显（`--update`） |
| `run_all.py` | 登记 `check229`（套件 204 → 205） |

---

## 4. 回归

- 改前：`PASS=8904 FAIL=0 套件=204`（第228轮基线）
- 改后：**`PASS=8942 FAIL=0 套件=205`，205/205 IDENTICAL，EXIT=0**（`D:/_tmp/regress229_b.txt`）
  - 首遍 `PASS=8941 FAIL=1`：`check81 G5`（check229 还没 `--update` 进基线）+ `check227 E2` 跨零点日期回显 → 修 detail + `--update` → 复跑全绿。

---

## 5. 遗留 / 诚实说明

- `take_results()` 仍是机制层 API（宿主不消费它）：`result_of()` 必须跨拍存活
  （check152 A5 钉着"办完的结果撤不回来"），在 tick 里 `take_results()` 会把 `done` 清空 ⇒ 那条锁会红。
  它留在第232轮死代码清单里一起裁定（删 / 留）。
- 外包的"主动"是**概率触发**（0.35），不是模型决定 —— 没有 A/B（本地模型 blob 不在）。
- 第230轮起：NPC 行为补全 / 数据线 / 声音 + 楼 + 死代码 + 运动成长。
