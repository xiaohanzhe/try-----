# 第228轮 · 口语化按角色特色（语体登记表 + 口语覆盖句 + 正式角色撤口语正例）

> 类型：执行（用户 2026-12-28 裁定）
> 基线：`main` = `028dc788`（第227轮）
> 证据：`D:/_tmp/regress228_a.txt` / `D:/_tmp/regress228_b.txt`（全量回归输出）、
> `D:/_tmp/audit228_formal.py`（人设书面语标记统计）、`D:/_tmp/audit228_corpus.py`（语料书面语率）
> 工具：`_tools/check228.py`（40 条）

---

## 0. 用户口径（逐字）

「1里面有些人本身特色就是不怎么口语」

---

## 1. 先量：书面语长什么样，以及为什么**不能**拿语料当验收

### 1.1 人设侧（`audit228_formal.py`，76 份）

| 角色 | 命中 | 首先其次 | 书面连词 | 不是而是 | 书面副词 | 四字堆叠 |
|---|---|---|---|---|---|---|
| os_rowbot | 18 | 5 | 1 | 3 | 0 | 9 |
| os_niko | 17 | 1 | 4 | 4 | 0 | 8 |
| ut_undyne | 15 | 0 | 4 | 0 | 1 | 10 |
| os_the_author | 15 | 0 | 3 | 3 | 0 | 9 |
| hy_martlet | 15 | 2 | 4 | 0 | 1 | 8 |
| … | | | | | | |

★ 这些标记**大多落在"你会说……"的说明文字里**，不是角色台词 —— 拿它当"角色说话书面"的读数会错。

### 1.2 语料侧（`audit228_corpus.py`，77 角色 × 48 条）

| 角色 | 书面词率（/千字） | 备注 |
|---|---|---|
| ut_alphys | 6.36 | 44 次全是「虽然…但是…」类连词 |
| hy_guardener | 5.08 | machine 档（已由 `_kinds.json` 管） |
| berdly | 4.13 | 人设明写「学术化的词汇」 |
| os_lamplighter | 3.83 | |
| rouxls | 3.74 | 文言 / 文白混用 |
| os_cedric | 2.14 | 人设明写「不会使用随意的口语」 |
| os_the_author | 0.99 | 人设明写「书面的、笔记式的语言」 |
| os_the_world_machine | 0.42 | 人设明写「正式但疏离」 |
| ut_sans / os_silver / os_prototype | 0.00 | |

★★ **两个反证，说明语料只能定位候选、不能当验收**：

1. **词表误报**：`hy_flowey` 原表 8.77/千字（最高），40 次命中里 **33 次是「再次」**
   —— 那是他的口头禅 `again.` 的翻译（「再次经历了这么多之后…」），不是书面连词。
   把「再次」从连词表里拿掉后是 **0.21/千字**。
2. **语料是 2026-10-29 的**，早于第199轮人设改动（2026-11-18）⇒ 它量的是**改之前**的 prompt。

⇒ 本轮**不按语料批量刷名单**（`_register.json` 的 `how_to_add` 里把这条写成禁令）；
名单只认**人设原文里明写的语体依据**。

---

## 2. 名单：6 个「本身就不口语」的角色（每条都有人设原文依据）

| id | 人设原文依据 | 语料书面词率 |
|---|---|---|
| `rouxls` | 「以“吾”作为自称，以“汝”或“尔等”称呼对方…你会用“文白混用”的方式说话」 | 3.74 |
| `os_cedric` | 「你的说话方式正式、礼貌、经过思考。你不会使用随意的口语或缩写」；【禁忌】「不要表现得随意、口语化或过于活泼」 | 2.14 |
| `os_the_author` | 「你的回复应该以书面的、笔记式的语言呈现…你的语气应该是写下来的，而不是说出来的」 | 0.99 |
| `hy_guardener` | 「你在故障前是礼貌而正式的…你的正式是你作为防御机器人的尊严」（且 `_kinds.json` = machine） | 5.08 |
| `berdly` | 「你喜欢使用夸张的、学术化的词汇」；第189轮实测 27.1% 书面词 —— 爱用大词是他的性格 | 4.13 |
| `os_the_world_machine` | 「你喜欢正式但疏离的称呼」；每句话单独一条弹窗（格式型） | 0.42 |

**没进名单的边界**（逐条说明，防"看着像就刷"）：

- `flowery`：「语气华丽、从容、带着一种刻意的优雅」—— 是**舞台腔**（夸张停顿、戏剧化重音），不是书面语。
- `ot_muffet` / `ut_muffet`：「维多利亚式的优雅」—— 是**待客腔**（轻柔、从容），台词仍是口语。
- `queen`：人设明写「不要使用复杂的长句或书面语」⇒ 反而**是**口语档（格式型由第199轮排除名单管）。
- `os_kelvin` / `hy_axis` / `os_rowbot` / `os_prophetbot` / `os_prototype`：机器档由 `_kinds.json` 管，**不**进语体名单（两轴正交）。

---

## 3. 改了什么

### 3.1 新登记表 `ralsei_pet/assets/npc/_register.json`

与 `_kinds.json` 的 kinds / caps **正交**的第三条轴：`register`（`colloquial` / `formal`），
`default = colloquial`，`registers` 里 6 个 `formal`，`why` 逐条写人设原文依据。

### 3.2 `ralsei_pet/modules/npc_persona.py`

- `REGISTER_FILENAME = '_register.json'`、`REGISTERS = ('colloquial', 'formal')`
- `COLLOQUIAL_RULE`（67 字，正例「这事儿我也说不好，先试试呗」）
- `register_path()` / `load_registers()`（读不到 ⇒ `{}`；坏 JSON ⇒ warning + 全 colloquial）/ `register_of()`
- `build_system_prompt()`：在 `speak_rules_for()` + `CAPS_RULE` **之后**注入
  `COLLOQUIAL_RULE`，条件 = `kind != 'machine'` 且 `register_of(npc_id) != 'formal'`。
  - formal 角色的 prompt **逐字等于旧版结构**（人设 + `WHO_IS_TALKING` + `SPEAK_RULES`）
  - machine 档**不**加（机器人不要活人感）
  - `SPEAK_RULES` **一个字没动**（check113g 按 AST 钉着）

### 3.3 4 份 formal 人设撤掉第199轮补的口语正例

第199轮按「全员口语化」给 64 份人设各补了 2 条中性口语正例；其中 4 份 formal 角色
（`rouxls` / `os_cedric` / `os_the_author` / `berdly`）挂着「平常接话的样子：「嗯，我想想啊。」」
—— 与 `os_cedric` 人设「不要表现得随意、口语化或过于活泼」**直接打架**。本轮撤掉（各 2 条）。

- `apply199.py` 的 `SKIP_EX` 加这 4 份（排除名单 12 → 16），施工脚本第二遍仍幂等。
- `_personas.json` 索引同步（`sync_index113i.py --write`，4 份 chars/bytes/sha256/sha256_lf）。
- 4 张训练卡重建（`cards113.py` 的 `build_card` + `carry_trained`，只动这 4 张；
  `patch` / `eval` 原样带过来，`_index.json` 的 `persona_chars` / `markers` 同步）。

---

## 4. 回归锁对账

| 套件 | 改了什么 |
|---|---|
| `check228`（新，40 条） | A 登记表 8 · B 查询 6 · C 注入 7 · D 规则自身 6 · E 落盘 5 · F 回归锁 4 · G 自检 4 |
| `check199` | A5 排除名单 12→16；B5 正例 64/12 → 60/16；`apply199.SKIP_EX` +4（`--update`） |
| `check113h` | A7 改成「两档 prompt 只差 tone 段 + 口语覆盖句（human 有、machine 没有）」（`--update`） |
| `check113` | 4 张卡重建后 A4 回绿（**判据未改**） |
| `check134` | B1b 回显 5383→5452 字（`--update`） |
| `model_conc57` | A9 回显 avg 7682→7679（`--update`） |
| `run_all.py` | 登记 `check228`（套件 203 → 204） |

---

## 5. 回归

- 改前：`PASS=8864 FAIL=0 套件=203`（第227轮基线）
- 改后：**`PASS=8904 FAIL=0 套件=204`，204/204 IDENTICAL，EXIT=0**（`D:/_tmp/regress228_b.txt`）
  - 首遍 `PASS=8904 FAIL=0 套件=204` 但 EXIT=1：仅 `model_conc57` A9 回显 avg 7682→7679 → `--update --only model_conc57` → 复跑全绿。

---

## 6. 诚实说明 / 遗留

1. **没有 A/B**：本地 ollama 的模型 blob 不在（`~/.ollama/models` 0 字节），7B CPU 的 A/B（第189轮那种 3 人 × 48 轮 × 2 臂 ≈ 4h16m）跑不了
   ⇒ `COLLOQUIAL_RULE` 的**实际效果未实测**。按 §192.4 的经验，提示词层对"格式类"要求常常无效，
   真杠杆是人设例句（第199轮已做）。本轮把"语体"做成**可登记、可注入、可回滚**的一条轴，
   等有模型时再 A/B（改 `_register.json` 一行即可开关）。
2. **语料是 2026-10-29 的**（早于第199轮人设改动），第 1.2 节的书面词率**不代表现状**。
3. 第228轮起：差事外包 / NPC 行为补全 / 数据线 / 声音 + 楼 + 死代码 + 运动成长。
