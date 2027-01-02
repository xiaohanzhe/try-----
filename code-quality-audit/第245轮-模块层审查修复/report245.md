# 第245轮 · 全量审查后的第三批 bug 修复（modules 层 5 处 + main.py 1 处）

> 类型：执行（用户 2027-01-01「先修理一轮 bug，全量审查一遍」）
> 基线：`main` = `b5d0fbe1`（第244轮）
> 证据：`D:/_tmp/regress245_full.txt`（全量回归输出）
> 工具：`_tools/check245.py`（26 条）

第243/244轮把 `main.py` 的静默失效清完；本轮开始清 **modules 层**（审查报告里那批
"逻辑写错但不报错"的模块 bug），外加 `main.py` 里与模块同源的一处开关继承。

---

## 1. 本轮修的 6 处

| # | 位置 | 问题 | 修法 |
|---|---|---|---|
| 1 | `modules/memory_system.py` `forget_cycle`（+ `_reinforce`） | 衰减基准用 `seen`（只在写入 / 复习时更新），而 `update()` **每 10 秒**调一次 `forget_cycle` ⇒ 每拍都拿 `now - seen` 去乘**已经衰减过的** `strength` ⇒ 衰减被反复叠乘（几分钟就把几天的记忆抹成 0） | 基准改记 `decay_at`（每拍写回 `now`），逐段衰减：逐次相乘 == 一次衰减到同一时刻；首次无 `decay_at` 回落 `seen`/`t` ⇒ **单次结果与旧公式逐值相同**；`_reinforce` 把 `decay_at` 归零到强化时刻 |
| 2 | `modules/npc_intent.py` `decide` | 时段小时 = `(now % 86400) / 3600`（**UTC**）⇒ Asia/Shanghai 偏 8 小时（本地 22:00 被判成 14:00 = `day`，夜里回家全落在白天） | 新增 `_local_hour(now)`（`time.localtime`，含分秒小数；坏输入 12.0），`decide` 改 `phase_of(_local_hour(now))`；顶层 `import time`（标准库，零依赖纪律不变） |
| 3 | `modules/npc_roam.py` `_phase_name` | 同上（UTC 小时） | 同样加 `_local_hour`；`_phase_name(now)` 改用它（与 `npc_intent` 仍逐时同值） |
| 4 | `main.py` `init_npc_systems`（层4 读回 `roam`） | 照搬书里的 `enabled` ⇒ 本次把 `NPC_AUTONOMOUS_MOVE` 关掉后，旧档里的 `stays` 照样生效（"关了还自己挪窝"） | 继承**当前**开关：`_roam_from_book.enabled = bool(RalseiPet.NPC_AUTONOMOUS_MOVE)`，关 ⇒ `clear()` 清空驻留表（与下面差事看板同一口径） |
| 5 | `modules/dr_textbox.py` `paint_dark_box_scaled` | 把**已乘倍率**的边界传进 `darkbox_blits`（内部 `BAND`/`CORNER_SIZE` 是未缩放常量），再只把带厚/角块宽高补乘一次 ⇒ 偏移量没按倍率（`x1*s + BAND` 而不是 `x1*s + BAND*s`、右角 `x2*s + 1 - CORNER_SIZE` 而不是 `- CORNER_SIZE*s`）⇒ `s≠1` 时框体错位/重叠 | 几何在**未缩放**空间跑同一套 `darkbox_blits`，返回的每个矩形整体过 `_m`；`s == 1.0` 时 `_m(v) == v` ⇒ 与 `paint_dark_box` 仍逐值等价（check108 F5 过） |
| 6 | `modules/scene_controller.py` `context_snapshot` | `ctx['mood']` 只探 `current_mood` 属性 / `get_mood()` 方法（全仓都不存在）⇒ 恒 `None`（`when_mood` 规则永不命中） | 补第三条探测 `EmotionSystem.get_current_emotion()` → `(主导情绪, 强度)` 取 `[0]`（前两条兼容面保持原样，取不到仍是 `None` 不伪造） |

## 2. 回归锁对账

| 套件 | 改了什么 |
|---|---|
| `check245`（新，26 条） | A 遗忘曲线 6（真 `MemorySystem`：单次逐值一致 / 同刻重复幂等 / 两段≈一段 / `_reinforce` 归零 / 强化后只按 10s 衰减 / 源码）· B 本地时段 5（localtime 小时 / 24 整点同源 / 本地 22:00=night 12:00=day / 坏输入 / `decide` 实传本地小时）· C 开关继承 3（两处源码 + `RoamState.clear()` 行为）· D 框体缩放 4（s=1 与原版 9 条指令逐值相等 / s=2 顶带 x=64 / 右下角 (1178,378) / 全部矩形在放大外框内）· E ctx mood 4（假情绪对象 / 无对象 None / `current_mood` 兼容 / 真 `EmotionSystem`）· K 自检 4 |
| `check79` | **判据夹具**：时段已从 UTC 改成**本地时钟** ⇒ G1/G1n/G2/J7p 的时间戳改由 `time.mktime` 造**本地整点**（判据本意不变：24 整点同值 / 5 点不是 day / 四时段齐 / 冻在本地 22:00 的 night）；其余仅回显 import 列表 |
| `check78` / `check113p` | 回显：A1 顶层 import 列表 +`time`；E3/E5 计数随本地时段变化（断言仍成立） |
| `check182/185/186/190/191` | 回显：main.py 行号（+7 行） |
| `check194/195` | 回显：被测源码 sha1（`memory_system.py` 改了） |
| `run_all.py` | 登记 `check245`（套件 220 → 221） |

## 3. 回归

- 改前：`PASS=9362 FAIL=0 套件=220`（第244轮基线）
- 改后：**`PASS=9388 FAIL=0 套件=221`，221/221 IDENTICAL，EXIT=0**（`D:/_tmp/regress245_full.txt`）
  - 子集 1（`D:/_tmp/regress245_sub1.txt`，27 套件）：`check79` 4 条 FAIL（夹具按 UTC 造时间戳）⇒ 改夹具为本地整点后 78/0；`check78` / `check113p` 回显 DIFF ⇒ `--update`。
  - 子集 2（`D:/_tmp/regress245_sub2.txt`，38 套件）：`check182/185/186/190/191/194/195` 回显 DIFF、`check245` A2/A4/A5 回显墙钟时间戳 ⇒ 去掉墙钟回显 + `--update`。

## 4. 诚实说明 / 未做

- **附身 / 带路的同意流程**（`possession.py:604-627` / `escort.py:271-298`）：`request()` 进 `MODE_ASKING` 后没有任何产品代码调 `grant()`/`refuse()` ⇒ 51 个角色（第224轮起全走 `KIND_CONSENT`）现在 Z 键附身永远停在"征求意见"。这需要一个产品口径（NPC 怎么回答"同不同意"：走他自己的 AI 对话回复，还是按熟络度规则判定），**未擅自定**，留待用户拍板。
- 时段改成**本地时钟**后，判据绑本地时间（`time.mktime` 造时间戳），换时区跑结果仍一致；`_phase_name` / `phase_of` 的数值语义不再依赖机器时区写死 UTC。
- `check108`（未登记进 run_all）的 E2 早已是红（`dialogue_ui.set_face` 没用 `_ui_scale`），与本轮无关，未动。
- main.py 剩余条目（`_climb_approach_tick` 前探左上角 vs 脚底 · 落点可见性校验 · 小憩判定顺序 + `enter_sleep_mode` 清理 · 聊天不刷新 `last_interaction_time` · 娱乐罐头在对话中插入 · 惊讶小跳改全局 `jump_duration` · 就寝窗口 · `handle_gravity_fall`/`_fall_ground_y` 的 `get_drop_destination` 左上角 · 剧情标记不落盘 · `travel_to_scene` 过渡中回落同步切换 · `_item_enter_scene` 无过渡动画 · 电梯到点不走 `_travel_feedback_done` · `snd_squeak` 播放器方法不存在 · 虚拟屏负坐标原点映射 · `npc_speak` 的 `transmit` 重复/署名）留下一轮。
