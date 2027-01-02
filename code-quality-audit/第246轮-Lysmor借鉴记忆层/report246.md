# 第246轮 · 借鉴 Lysmor 的记忆层升级（元记忆 + 冲突护栏 + 归档不删）

> 类型：执行（用户 2027-01-02 让参考 `https://github.com/Lingximo/Lysmor` 的记忆架构，并批准「除了记忆方面还有其他能参考的也放进来」）
> 基线：`main` = `2f4ef832`（第245轮）
> 证据：`D:/_tmp/regress246_full.txt`（全量回归输出）
> 工具：`_tools/check246.py`（36 条）

Lysmor 是 **AGPL-3.0 且已归档** —— 只借思路、不抄代码；按本项目口径在
`ralsei_pet/modules/memory_system.py` 里重写。它开源包里没有写入引擎（私有侧），
可借的是 `memory_claim.py` / `persona_guard.py` / 「归档不删」三条设计。

---

## 1. 本轮落地的 3 件事（全在 `memory_system.py`）

| # | 位置 | 借鉴点 | 做法 |
|---|---|---|---|
| 1 | `classify_claim` + `add_fragment` / `remember_key` / `_digest_item` / `recall` / `recall_text` | 元记忆：事实 / 偏好 / 推断 + 置信度 | 纯规则（不调模型）：推断词（大概/好像/可能…）→ `inference` 0.55（带"说不清/记不清"→ 0.45）；偏好词（喜欢/讨厌/爱吃…）→ `preference` 0.80；其余 `fact` 0.90。写入时落到片段与关键记忆（`inner` 保持原记录形状）；召回渲染：推断（或 `confidence < 0.7`）尾注「（这句是猜的，不一定准）」，不能把猜的当原话复述；老记忆没有字段 ⇒ 按 fact / 1.0，不惩罚、渲染逐字不变 |
| 2 | `claim_kind` / `_claim_polarity` / `_claim_subject` / `claim_conflict` + `_reconcile_claims` | 事件 vs 主张冲突护栏 | 主张（总是/从来/再也不… 或 偏好句）vs 主张、同主题、反极性 ⇒ 旧的标 `superseded` / `superseded_by` / `superseded_at` / `superseded_reason`；否定事件 vs 肯定主张 ⇒ **不改写**主张，只记 `challenges`（≤6 条），攒够 2 条才 `challenged=True`、置信度 ×0.6；事件之间永不互相取代；被取代的片段/关键记忆不再被召回、不参与渲染。渲染：被挑战主张尾注「（不过后来好像不是这样了）」（优先于"猜的"） |
| 3 | `_archive_fragment` + `forget_cycle` ③④ + `_memory_payload` / `_apply_loaded` / `_apply_defaults` / `reset_all` / `get_memory_stats` | 归档不删 | `forget_cycle` 忘掉（`forgotten`）与硬上限溢出（`overflow`）的片段不再物理消失：带 `archived_at` / `archive_reason` 副本进 `self.archive`（上限 `MAX_ARCHIVE=200`，丢最旧），不参与召回/索引；落盘读回保留；`reset_all` 隐私清理连归档一起清；`stats['archive']` 可查 |

### 为什么这样定（口径）

- **推断不是原话**：`recall_text` 原来对普通片段逐字引用；模型若把"我猜的"当"他说过的"复述，
  就是编造。元记忆让渲染层自己带上不确定口径（`confidence < 0.7` 即触发）。
- **事件不改写主张**：一次"昨天没早起"不能推翻"我总是早起"；两次才把主张标 `challenged`
  （置信度 ×0.6），主张本身仍保留（人不轻易改观，但会起疑）。
- **主题词**：`_claim_subject` = 去掉极性/主张/程度词后的双字切片（"我喜欢喝奶茶" →
  {喝奶, 奶茶}），比 `_kw_of` 的 6 词截断更稳；"不错/特别"先剔掉再判极性（假否定）。
- **归档不删**：忘掉 ≠ 消失 —— 召回/索引/摘要都不再碰它，但可追溯、可恢复；隐私清理仍清干净。

## 2. 回归锁对账

| 套件 | 改了什么 |
|---|---|
| `check246`（新，36 条） | A 元记忆纯函数 6 · B 写入落字段 4 · C 冲突护栏纯函数 8（含 4 条负控制）· D 行为级 8（取代 / 不再被想起 / 1 条张力 / 2 条挑战 / 三种渲染 + 负控制）· E 归档不删 6 · K 自检 4 |
| `check194` / `check195` | 回显：被测源码 sha1（`memory_system.py` 改了） |
| `check227` | 回显：`add_fragment` 的 AST 调用名单（+`_reconcile_claims`） |
| `round5_verify` | 回显：V5 落盘键列表（+`archive`） |
| `run_all.py` | 登记 `check246`（套件 221 → 222） |

## 3. 回归

- 改前：`PASS=9388 FAIL=0 套件=221`（第245轮基线）
- 改后：**`PASS=9424 FAIL=0 套件=222`，222/222 IDENTICAL，EXIT=0**（`D:/_tmp/regress246_full.txt`）
  - 子集 1（`D:/_tmp/regress246_sub1.txt`，9 个记忆相关套件）：`check194/195/227` 回显 DIFF（sha1 / AST 名单），确认语义未变后 `--update`
  - 首轮 `check246` 33/36：D7（被挑战主张被 `confidence<0.7` 抢先判成"猜的" ⇒ 尾注优先级改 challenged 先）· D8（夹具句 `_kw_of` 截断没含"公园" ⇒ 换句）· E2（日摘要按设计保留梗概 ⇒ 断言改成"归档片段本身不再被召回"）—— 均为判据/夹具问题，已修
  - 全量首跑 `round5_verify` V5 回显 DIFF（落盘键 +`archive`）⇒ `--update` 后 IDENTICAL

## 4. 下一轮（已排）

- 第247轮：Lysmor 的**非记忆**可借鉴点 —— 主动开口节律（安静时段 23–8 / 每日上限 / 用户刚活跃让位 /
  被忽略退避 / 未完成话题 open-loop / 「忽然想起」重要记忆 nudge）
- 第248轮：回到 `main.py` 剩余 bug 修复（附身/带路同意流程、剧情标记落盘等）
