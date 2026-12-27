# 第224轮 · 附身宿主范围扩大（51 个）

> 类型：执行（用户 2026-12-27 口述裁定 + 对方案回「ok」）
> 基线：`main` = `fc6beda7`（第223轮）
> 证据：`_evidence/`（check82_run.txt、check84_run.txt、probe224_run.txt、regress_after.txt）

---

## 0. 用户裁定（2026-12-27 口述）

1. **三角符文（Deltarune）**：每一章的**主线 boss + 主角团**可附身。
2. **UT 系列**（含同人：undertale / undertale_yellow / outertale）：**除了小怪基本都可**。
3. **OneShot**：**只有 Niko**，其余万万不可。

方案（本文件上一版）写完后用户回「ok」⇒ 按方案原样执行：确定名单 51（不加边界候选
`lancer` / `berdly` / `rouxls`），带路（G 键）复用 `_possession_targets` 随附身一起扩大。

## 1. 改了什么

### 1.1 `ralsei_pet/modules/possession.py`（LF 保持）

- `POSSESSION_KINDS` 从 3 个扩到 **51 个**（全部 `KIND_CONSENT`，第84轮「所有人先问」不变）：
  - Deltarune 主角团（3）：`kris`、`susie`、`ralsei`
  - Deltarune 各章主线 Boss（7）：`king`、`queen`、`spamton`、`tenna`、`mike`、`flowery`、`knight`
  - UT 系列（40）：`ut_` 14 + `hy_` 15 + `ot_` 11（登记表里 UT 系列 40 条全是有名有姓的角色，无小怪条目）
  - OneShot（1）：`os_niko`
- 头部口径注释更新（第76轮 → 第84轮 → 第224轮三代演进）；`request()` docstring 同步。
- `build_targets` / `kind_of` / `is_possessable` / `needs_consent` 逻辑**未改**（只改数据表）。

### 1.2 回归锁对账口径

- `code-quality-audit/第82轮-灵魂附身R5/_tools/check82.py`（CRLF 保持）：
  - 新增 `_EXPECT_224`（51 个 id 的期望名单）；
  - 新增：类别表恰 51 个、成员全 = KIND_CONSENT、6 个新成员抽样需征求同意；
  - `build_targets` 期望从 `['kris','os_niko','ut_frisk']` 改为 `_EXPECT_224`（dict 形状 + NpcRegistry 对象形状两处）；
  - 负控制 `susie` 已入表 ⇒ 换成 `berdly` / `rouxls` / `os_the_world_machine`（+ 保留 `toriel`：Deltarune 的 toriel 不在名单内）；
  - C4b 真表口径循环从 3 个扩到 8 个（加 susie / king / ut_sans / hy_clover / ot_sans）。
- `code-quality-audit/第84轮-原作互动技能取证/_tools/check84.py`（CRLF 保持）：同口径更新
  （`_EXPECT_224`、恰 51 个、负控制换人、真表行为循环扩到 8 个）。
- `code-quality-audit/regress/run_all.py`：check82 的 desc 文案同步（「第224轮扩表 51 个 · 全需同意 · build_targets 恰 51 个」）。
- `code-quality-audit/regress/baseline.json`：更新 10 个键 ——
  `check82`、`check84`（判据变化）+ 8 个启动日志回显套件（`附身就绪：可附身目标 3 个` → `51 个`、
  `带路就绪：可请求带路目标 3 个` → `51 个`）：`round8_anim`、`soul_round55`、`npc_persona55`、
  `npc_place56`、`check67`、`check73`、`check89`、`check99`。

### 1.3 探针

- 新增 `_tools/probe224.py`：真模块 + 真登记表，38 条（表 51 / build_targets 51 / 新成员抽样 /
  名单外负控制 / 真表请求 ⇒ MODE_ASKING）。

## 2. 名单（51）

| 组 | 数量 | id |
|---|---|---|
| Deltarune 主角团 | 3 | `kris` `susie` `ralsei` |
| Deltarune 各章主线 Boss | 7 | `king` `queen` `spamton` `tenna` `mike` `flowery` `knight` |
| undertale | 14 | `ut_toriel` `ut_sans` `ut_papyrus` `ut_undyne` `ut_alphys` `ut_mettaton` `ut_muffet` `ut_napstablook` `ut_monster_kid` `ut_asgore` `ut_flowey` `ut_frisk` `ut_chara` `ut_gaster` |
| undertale_yellow | 15 | `hy_ace` `hy_axis` `hy_bowll` `hy_ceroba_ketsukane` `hy_chujin_ketsukane` `hy_clover` `hy_dalv` `hy_ed` `hy_flowey` `hy_guardener` `hy_martlet` `hy_mooch` `hy_moray` `hy_sousborg` `hy_starlo` |
| outertale | 11 | `ot_alphys` `ot_asgore` `ot_asriel_twinkly` `ot_kidd` `ot_mettaton` `ot_muffet` `ot_napstablook` `ot_papyrus` `ot_sans` `ot_toriel` `ot_undyne` |
| OneShot | 1 | `os_niko` |

**未列入（名单外）**：`lancer` / `berdly` / `rouxls`（边界候选，待拍板；加则 54）、
`toriel` / `asgore` / `noelle` / `gerson`（非 boss）、17 个 plain NPC、OneShot 其余 20 条。

## 3. 回归结果

- 改前基线：`PASS=8743 FAIL=0 套件=201`（第223轮）。
- 改后全量（`_evidence/regress_after.txt`）：`PASS=8771 FAIL=0 套件=201`，**201/201 IDENTICAL**。
- 单套件：check82 `PASS=106 FAIL=0`、check84 `PASS=116 FAIL=0`、probe224 `PASS=38 FAIL=0`。

## 4. 真机验证点

- 启动日志：`附身就绪：可附身目标 51 个（…）`；`带路就绪：可请求带路目标 51 个（…）`。
- Z 键对名单内角色请求 → `MODE_ASKING`（先问同意）；名单外 → `KIND_FORBIDDEN`。

## 5. 不做 / 遗留

- 边界候选 `lancer` / `berdly` / `rouxls` 未列入（待用户拍板）。
- 带路（G 键）目标随 `_possession_targets` 一起扩大（方案已写明，用户回 ok）。
- 不改 `KIND_CONSENT` 口径、不改 `build_targets` 逻辑、不改素材。
