# 第247轮 · Lysmor 非记忆可借鉴点：主动开口节律

> 类型：执行（用户 2027-01-02「ok，除了记忆方面还有其他能参考的也放进来就好」）
> 基线：`main` = `b18088f0`（第246轮）
> 证据：`D:/_tmp/regress247_full2.txt`（全量回归输出；`regress247_full.txt` 为首次全量，暴露夹具/回显问题）
> 工具：`_tools/check247.py`（48 条）

Lysmor 是 AGPL-3.0 且已归档 —— 只借思路、不抄代码。对应它的
`initiative_chat_policy.py` / `proactive_outcome.py` / `outcome_tracker.py` /
`initiative_engine.derive_open_loop` / `recall._maybe_nudge`，按本项目口径落在
`main.RalseiPet`（主动开口唯一通道 `start_autonomous_speech`）与
`dialogue_ui._note_memory`（用户发言入口）。

---

## 1. 本轮落地的 6 件事

| # | 位置 | 借鉴点 | 做法 |
|---|---|---|---|
| 1 | `_autonomous_speech_allowed` | 安静时段 `QUIET_START=23 / QUIET_END=8` | 本地小时落在安静时段（跨零点：≥23 或 <8）不主动开口；起止相等 = 不启用 |
| 2 | 同上 + `_autonomous_daily_count` | 每日上限 `MAX_PER_DAY=6` | 按本地日期计数（跨天清零）；`start_autonomous_speech` 非 user_requested 发起时 `bump=True`；满了就沉默到明天 |
| 3 | 同上 + `note_user_active` | 用户刚活跃让位 `USER_ACTIVE_GAP=300s` | 用户发话（`dialogue_ui._note_memory` speaker=='user'）或点他（`mousePressEvent`）→ `note_user_active()` 记时刻并清零退避；5 分钟内不主动 |
| 4 | 同上 + `_note_proactive_outcome` | 被忽略退避（proactive_outcome） | 主动开口**显示成功**时挂 `_proactive_pending`；宽限期 `IGNORE_GRACE=300s` 后闸门结算：没回 ⇒ `_proactive_ignored+1`、下次间隔 `×2`（封顶 ×8）；回过话 ⇒ 清零。同一次开口只结算一次（`_proactive_settled_for`），宽限期内不结算 |
| 5 | `_open_loop_question` + timer prompt | 未完成话题（derive_open_loop） | `dialogue_ui.get_ai_history()` 最后一条是 assistant 且以问号收尾、6h 内 ⇒ timer prompt 追加「你上一句问的是「…」，对方还没回你…」；user 收尾 / 无问号 / 过期 ⇒ 无 |
| 6 | `_maybe_recall_nudge` + timer prompt | 「忽然想起」重要记忆（recall._maybe_nudge） | 无 open-loop 时，从关键记忆挑 `salience ≥ 0.8`、非 inner、未取代、最久没被想起过（`nudged_at` 升序，再按显著度）的一条，冷却 1800s，记 `nudged_at` 并 `autosave()`；prompt 追加「你忽然想起：… 如果自然的话可以提一句，别生硬复述」 |

**兼容性**：轻宿主桩（`SimpleNamespace`，如 `round6_verify`）没有新方法 ⇒ 闸门与
`start_autonomous_speech` 里对新助手一律 `getattr(..., None)` 兜底；两者都没有时
prompt 与旧版**逐字相同**（check247 F7 负控制）。

## 2. 回归锁对账

| 套件 | 改了什么 |
|---|---|
| `check247`（新，48 条） | A 常量 3 · B 安静时段 6（假时钟）· C 每日上限 3 · D 用户活跃让位 3 · E 被忽略退避 11 · F 未完成话题 7 · G nudge 5 · H 接线 6 · K 自检 4 |
| `round6_verify`（夹具） | `make_speech_stub` 里加 `AUTONOMOUS_QUIET_START = AUTONOMOUS_QUIET_END = 0`（关掉安静时段）—— 否则这组 10 分钟闸门判据在夜里跑会假红；判据口径不变，只去墙钟依赖 |
| `check246`（判据回显） | D6/D7/D8/E2 的 detail 原来回显 `recall_text` 原文（含"刚刚的**傍晚**/**晚上**"⇒ 跨时段 DIFF）⇒ 改布尔/计数回显 |
| `check136` | 回显：`start_autonomous_speech` 的 AST 名字表（+`_hint/_nd/_oq`） |
| `check190` | 回显：main 行号（+198 行） |
| `check192` | 回显：dialogue_ui 行数 / 行号 / sha1 |
| `check194` / `check195` | 回显：`_note_memory` AST 名字表（+`_note_active`）/ main 赋值属性数 / 源码 sha1 |
| `run_all.py` | 登记 `check247`（套件 222 → 223） |

## 3. 回归

- 改前：`PASS=9424 FAIL=0 套件=222`（第246轮基线）
- 改后：**`PASS=9472 FAIL=0 套件=223`，223/223 IDENTICAL，EXIT=0**（`D:/_tmp/regress247_full2.txt`）
  - 首轮全量（`D:/_tmp/regress247_full.txt`）暴露 3 类问题，均已修：
    1. `round6_verify` 崩：SimpleNamespace 桩没有 `_note_proactive_outcome` ⇒ 改 getattr 兜底 + 夹具关安静时段
    2. `check246` 回显墙钟时段（"傍晚"→"晚上"）⇒ detail 改布尔
    3. 回显 DIFF：check136/190/192/194/195 ⇒ 确认语义未变后 `--update`
  - 首版 check247 自身修过：B2/B3（安静时段跨零点判定写反 ⇒ 修 main 为 `≥23 or <8`）· F5（截断断言）· G4（nudge 排序改为先"最久没被想起"再显著度，轮换不总提同一条）· H1/C3（getattr 兜底后改扫字符串常量）· K3（条数 46）

## 4. 下一轮（已排）

- 第248轮：回到 `main.py` 剩余 bug 修复（附身/带路同意流程 + Ctrl+Z 入口 · 剧情标记落盘 ·
  小憩判定/清理 · 聊天刷新互动时间 · 罐头台词 · 惊讶小跳 · 就寝窗口 · 脚底落点 ·
  过渡/电梯 · snd_squeak · npc_speak transmit 等）
