# 第224轮 · 附身宿主范围扩大 · 方案（待批准，未改码）

> 类型：**方案轮**（只出方案，不落盘、不改码）
> 依据：用户 2026-12-27 口述裁定（见 STATE.md「下一轮」）+ `ralsei_pet/assets/npc/_registry.json` 96 条
> 现状：`ralsei_pet/modules/possession.py` 的 `POSSESSION_KINDS` 只有 3 个（`kris` / `ut_frisk` / `os_niko`，全 `KIND_CONSENT`）

---

## 0. 用户裁定（2026-12-27 口述）

1. **三角符文（Deltarune）**：每一章的**主线 boss + 主角团**可附身。
2. **UT 系列**（含同人：undertale / undertale_yellow / outertale）：**除了小怪基本都可**。
3. **OneShot**：**只有 Niko**，其余万万不可。

## 1. 现状（改哪里）

| 位置 | 现状 |
|---|---|
| `ralsei_pet/modules/possession.py` `POSSESSION_KINDS` | 只有 `kris` / `ut_frisk` / `os_niko` 三个，全 `KIND_CONSENT` |
| `possession.build_targets(registry)` | 按 `is_possessable` 过滤登记表 → 目标列表（不用改） |
| `main.init_possession` | `build_targets(reg, scene_of=...)` → `_possession_targets`；日志「附身就绪：可附身目标 N 个（…）」 |
| `main.init_escort` | `_escort_targets = dict(_possession_targets)`（**带路复用同一份**）；日志「带路就绪：可请求带路目标 N 个（…）」 |
| `check82` / `check84` | 硬编码：`build_targets` 恰挑出 3 个 `['kris','os_niko','ut_frisk']`；负控制 `susie` / `toriel` 不可附身 |

## 2. 名单（数据真源 = `_registry.json` 96 条）

### 2.1 Deltarune（35 条里选）

**主角团（3）**：`kris`、`susie`、`ralsei`

**各章主线 Boss（按 registry `notes` 原文）**：
- ch1 Boss = `king`
- ch2 Boss = `queen`
- ch2 隐藏 Boss = `spamton`
- ch3 Boss = `tenna`
- ch4 对手/主持人 = `mike`
- ch5 Boss = `flowery`
- 主线反派 = `knight`

**边界候选（需拍板）**：
- `lancer` —— 黑桃王之子；记忆口径「只有主角团（最多加 Lancer）能上电脑桌面」⇒ 算不算主角团？
- `berdly` —— ch2 自命不凡的优等生（原作 ch2 有 Boss 战）⇒ 算不算「主线 boss」？
- `rouxls` —— ch3 自封「谜题公爵」的滑稽反派（小 Boss？）
- `noelle` / `toriel` / `asgore` / `gerson` —— 非 boss（默认不收）

**明确不可（plain NPC / 杂项，17）**：`hammerguy`、`puzzlemaster1`、`puzzlemaster2`、`sign`、`npc_room`、`conbini`、`police`、`catti`、`rudy`、`dumpster`、`addison_tea`、`castle_cafe`、`rabbits`、`wrapper`、`doubter`、`zapper`、`susiedark`、`mansion_room`

### 2.2 UT 系列（40 条）

- **undertale（14）**：`ut_toriel`、`ut_sans`、`ut_papyrus`、`ut_undyne`、`ut_alphys`、`ut_mettaton`、`ut_muffet`、`ut_napstablook`、`ut_monster_kid`、`ut_asgore`、`ut_flowey`、`ut_frisk`、`ut_chara`、`ut_gaster`
- **undertale_yellow（15）**：`hy_ace`、`hy_axis`、`hy_bowll`、`hy_ceroba_ketsukane`、`hy_chujin_ketsukane`、`hy_clover`、`hy_dalv`、`hy_ed`、`hy_flowey`、`hy_guardener`、`hy_martlet`、`hy_mooch`、`hy_moray`、`hy_sousborg`、`hy_starlo`
- **outertale（11）**：`ot_alphys`、`ot_asgore`、`ot_asriel_twinkly`、`ot_kidd`、`ot_mettaton`、`ot_muffet`、`ot_napstablook`、`ot_papyrus`、`ot_sans`、`ot_toriel`、`ot_undyne`

说明：registry 里 UT 系列 40 条**全是有名有姓的角色**，没有「小怪」条目（Froggit / Whimsun 之类不在登记表）⇒ 按「除了小怪基本都可」= 40 条全收。

### 2.3 OneShot（21 条）

- **只有 `os_niko`**（已在表内）；其余 20 条（`os_the_world_machine`、`os_the_author`、`os_prophetbot`、`os_silver`、`os_rowbot`、`os_prototype`、`os_calamus`、`os_alula`、`os_maize`、`os_magpie`、`os_shepherd`、`os_cedric`、`os_lamplighter`、`os_watcher`、`os_ling`、`os_mason`、`os_kelvin`、`os_kip`、`os_george`、`os_rue`）一律 `KIND_FORBIDDEN`。

### 2.4 合计

- **确定名单**：Deltarune 10（kris/susie/ralsei + king/queen/spamton/tenna/mike/flowery/knight）+ UT 系列 40 + os_niko 1 = **51**
- 若加 `lancer` / `berdly` / `rouxls` → **54**

## 3. 改法

1. **`ralsei_pet/modules/possession.py`**：`POSSESSION_KINDS` 扩表（全部 `KIND_CONSENT`，保持第84轮「所有人先问」）；`build_targets` / `kind_of` / `is_possessable` 不改。
2. **`check82` / `check84`**：对账口径更新 —— `build_targets` 期望列表从 3 个改为新名单（51 或 54）；负控制 `susie` / `toriel` 不可附身改为名单外角色（如 `berdly` / `rouxls` 或 `os_the_world_machine`）；`len(POSSESSION_KINDS) >= 3` 保持。
3. **其它引用**：`main.py` 的附身/带路就绪日志自动跟随（`_possession_targets` / `_escort_targets` 从 `build_targets` 来）；核对 `check149` 等对目标数有断言的套件。
4. **文档**：`possession.py` 头部口径注释更新（第84轮 → 第224轮扩表）。

## 4. 预期

- 启动日志：`附身就绪：可附身目标 51 个（…）`；`带路就绪：可请求带路目标 51 个（…）`。
- Z 键对名单内角色请求 → `MODE_ASKING`（先问同意）；名单外 → `KIND_FORBIDDEN`。
- 回归全 IDENTICAL（更新 check82/check84 后）。

## 5. 风险 / 不做

- 不改 `KIND_CONSENT` 口径（所有人先问）。
- 不改 `build_targets` 逻辑、不改素材。
- **带路（G 键）目标随 `_possession_targets` 一起扩大** —— 若只想扩附身不扩带路，需要另拆一份表（请拍板）。
- 名单边界（`lancer` / `berdly` / `rouxls` / `mike` / `knight`）需拍板。

## 6. 验收

- 回归：`PASS=… FAIL=0 套件=…` 全 IDENTICAL。
- 真机：附身就绪日志目标数；对名单内角色 Z 请求 → `MODE_ASKING`；名单外 → 拒绝。
- 判据：check82/check84 对账 + 负控制。
