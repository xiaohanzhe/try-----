# 第230轮 · NPC 行为补全（I3 / I9 / stand 踱步 / 无 marker 落点）

> 类型：执行（用户 2026-12-28 裁定「5，你看着办」「13，你看着办」+ I3 纠正）
> 基线：`main` = `b370cfdb`（第229轮）
> 证据：`D:/_tmp/regress230_b.txt`（全量回归输出，最终绿）、`D:/_tmp/regress230.txt`（首遍）
> 工具：`_tools/check230.py`（57 条）

---

## 0. 用户口径（逐字）

- 「5，你看着办」（审计清单第 5 条 = I3 + I9 两条一起做）
- 「I3这个不是这意思，他们只是在说话的时候会看向对方而不是说一直看着主角，那样太诡异了一点吧」
- 「13，你看着办」（无 marker 回退最近可见点）

---

## 1. 四项改动

### 1.1 I3 · 说话时看向对方（不是一直看着主角）

用户纠正后的口径：**只在说话那一刻**，说话的人和听的人互相转头；不是"一直盯着主角"。

- `main.py` 新增 `RalseiPet._npc_face_pair(a, b)`：
  取 `self.npc_bodies` 里两人的坐标 → `npc_interact_mod.facing_toward(0, 0, dx, dy)` 与反向
  → 各调一次 `_npc_face_actor`（**复用**同一条写朝向的路，不另写一套）。
  两人重合 / 缺一人 ⇒ 返回 `False`（不编朝向）。
- 接线：`_npc_life_speak_plain` 与 `_npc_life_speak_main` 的 `others = [n for n in ids if n != speaker]`
  块里各调一次 `self._npc_face_pair(speaker, others[0])`（包在 `try/except` 里 —— 轻宿主桩没有这个方法）。
- ★ 只改运行时 `Body.facing`，**不写回** `_placement.json`。

### 1.2 I9 · 待机朝向回落（`home_facing` / `reset_facing`）

- `npc_placement.Body` 新增 `home_facing`（= 构造时的 `facing`，即原作 `dfacing`）
  与 `reset_facing()`（回到 `home_facing`，返回是否真的改了）。
- `main.py` 类属性 `NPC_FACE_HOLD = 6.0`；`__init__` 新增 `self._npc_face_hold = {}`。
- `_npc_face_actor` 成功时写 `hold[npc_id] = NPC_FACE_HOLD`。
- `npc_placement_tick` 在**结对循环之后**按 `dt` 递减，到期 `body.reset_facing()` 并把 nid 加进 `moved`。
  ★ 排在结对之后：结对每帧都会把朝向设成"看着对方"（`bond.resolve`），
  先回落再结对 = 白回落 ⇒ 只有**没被结对接管**的人才会回头。

### 1.3 stand 低频踱步（用户「5，你看着办」）

站着的人不是雕像：隔一阵子挪一小步，然后继续站着。

| 常量 | 值 | 含义 |
|---|---|---|
| `STAND_SHUFFLE_PERIOD` | `24.0` 秒 | 多久才动一次 |
| `STAND_SHUFFLE_PX` | `14.0` px | 一步最多挪多远 |
| `STAND_SHUFFLE_SPEED` | `18.0` px/s | 挪动速度（比巡逻 60px/s 慢一档） |

- `Body.__slots__` 新增 `home_facing` / `shuffle_t` / `shuffle_target` / `shuffle_dir`。
- `step()` 分派：`dt <= 0` ⇒ `False`；`MODE_STAND` ⇒ `_step_stand(dt)`（原来是直接 `return False`）。
- `_step_stand`：按 `dt` 累加 `shuffle_t`（**不用墙钟** ⇒ 可判据），到 24s 才 `_pick_shuffle_target()`；
  走完（`_movetowards` 精确落点）就 `shuffle_target = None` 继续站着。
- `_pick_shuffle_target`：**左右交替**（`shuffle_dir` 每走一步取反），钳在 `box` 里；
  贴墙那一侧被压平 ⇒ 换另一侧。
- ★ 老锁 `npc_place56` W1/W1b（stand 推进 1 秒不动、`step(0.1) is False`）仍绿：
  `_safe_dt` 把单帧钳到 0.1s，24s 周期在单帧里永远到不了。

### 1.4 无 marker 回退最近可见点（用户「13，你看着办」）

- `main.py` 新增**模块级**函数 `_npc_nearest_visible_point(scene_id, entry, box)`：
  从 `box` 几何中心螺旋向外（步长 16px，半径 0..12 圈）找第一个
  `scene_walk.blocks_at(obs, px, py) == False` 且在 `box` 内的点；
  读不到障碍表 / 非 ch 场景 / 整间房都被挡 ⇒ 原样回几何中心（能力降级，不编坐标）。
- `_npc_place_visitors` 的 `else` 分支改调它（原来一律 `box.w / 2.0, box.h / 2.0`）。
- ★ 为什么是**模块级函数**而不是方法：`_npc_place_visitors` 会被轻宿主桩
  （`SimpleNamespace`，check216 D7/D8）调用，桩上没有这个方法 ⇒ `AttributeError`
  （第一版实测：check216 D7 直接炸）。与第229轮 `_errand_try_outsource` 同一条教训。
- 实测：383 间有障碍的房间中 **77 间**中心被挡；这 77 间全部找到了可站点（0 失败）。

---

## 2. 改了什么（文件清单）

| 文件 | 改动 |
|---|---|
| `ralsei_pet/modules/npc_placement.py` | 三个常量 · `Body.__slots__` +4 · `home_facing`/`shuffle_*` 初始化 · `step()` 分派 · `reset_facing` / `_pick_shuffle_target` / `_step_stand` |
| `ralsei_pet/src/main.py` | `NPC_FACE_HOLD` 类属性 · `_npc_face_hold` · `_npc_face_actor` 写 hold · `_npc_face_pair` · 两条说话路径接线 · `npc_placement_tick` 到期回落 · 模块级 `_npc_nearest_visible_point` · `_npc_place_visitors` else 分支 |
| `code-quality-audit/第230轮-NPC行为补全/_tools/check230.py` | 新套件（57 条） |
| `code-quality-audit/regress/run_all.py` | 登记 `check230`（套件 205 → 206） |
| `code-quality-audit/regress/baseline.json` | `--update --only check230` |

---

## 3. 回归锁对账

| 套件 | 改了什么 |
|---|---|
| `check230`（新，57 条） | A 常量 6 · B stand 踱步 15 · C 默认朝向 5 · D 宿主接线 14 · E 无 marker 回退 13 · F 自检 4 |
| `run_all.py` | 登记 `check230`（套件 205 → 206） |

★ 本轮**没有**改任何既有判据（`check216` D7/D8 原样通过 —— 说明 `cc_fountain` 那间房中心本来就没被挡）。

---

## 4. 回归

- 改前：`PASS=8942 FAIL=0 套件=205`（第229轮基线）
- 改后：**`PASS=8999 FAIL=0 套件=206`，206/206 IDENTICAL，EXIT=0**（`D:/_tmp/regress230_b.txt`）
  - 首遍 `PASS=8999 FAIL=0 套件=206` 但 6 个套件 DIFF（`check182/185/186/190/191/195`）：
    全是 main.py 变长后的**行号回显**（+ 一处 `__init__` 赋值属性数 479→480）⇒ `--update` 后复跑全绿。

---

## 5. 遗留 / 诚实说明

- `NPC_FACE_HOLD = 6.0` 是我定的默认：原作是 `if (myinteract == 0) facing = dfacing;`
  （对话结束立刻回落），本项目的对话是**异步气泡**（没有明确的"结束"回调）⇒ 用"保持 6 秒"近似。
- 踱步的 24s / 14px / 18px·s⁻¹ 也是我定的默认（用户只说"你看着办"）。
- `_npc_nearest_visible_point` 用 `blocks_at`（主角 bbox 19×13、`off_y=25`）近似判断"可站"，
  没有做精确的 NPC 体积 —— 与主角走路**同一套**障碍表，不另造一份。
- 第231轮起：数据线（50 跨作品 NPC / `_worlds.json` / bg=None / 无出边场景）→ 第232轮（声音 / 楼 / 死代码 / 运动成长）。
