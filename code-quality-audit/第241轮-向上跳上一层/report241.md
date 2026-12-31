# 第241轮 · 向上跳：相邻的上一层从四条边都能进（不穿墙）

> 类型：执行（用户口径 2026-12-31「能跳上上一层，但不能说穿墙的那种跳法」· 楼诊断 · 中「`get_jump_destinations` 向上候选过滤使 left/right 分支成死代码」）
> 基线：`main` = `248d5559`（第240轮）
> 证据：`D:/_tmp/regress241_b.txt`（全量回归输出）
> 工具：`_tools/check241.py`（24 条）

---

## 1. 问题

`get_jump_destinations` 的向上候选只给「宠物在它**正下方**（x 在跨度内、y 在下沿之下）」那一种
⇒ `_floor_entry_plan` 的**左 / 右 / 上边**三条分支对向上跳永远走不到（死代码）：
宠物站在上一层窗口**旁边**时跳不上去，只能从正下方跳。

另：`_floor_entry_plan` 的「吸附后被推得太远」拿 `land.x()`（落点处宠物的**左上角**）去比
`ralsei_rect.center().x()` ⇒ 从窗口**右边**进时落点左上角天然偏一个身宽
（`rect.right() - width - 10`），176px 的合法位移会被算成 244px 而**误拒** —— 左右不对称。

## 2. 改法

1. `floor_manager.py`：新增 `FloorManager.adjacent_upper_floor(current_floor)` —— 与
   `adjacent_lower_floor` 对称（按 `platform_height` 降序取 idx-1；已是最顶层 / stale ⇒ `None`）。
2. `main.py::_nearest_floor_jump`：把**相邻的上一层**显式加进候选（`getattr` 取，老
   `FakeFloorManager` 桩没有这个方法 ⇒ 按"没有上一层"处理，不炸）。
   ⚠️ **不**过滤 `get_jump_destinations` 原有的向上候选 —— `round14 B2b` 锁死：从正下方跳
   「最高的那块可见楼板」（102），把它压着的下层（103）才是穿墙（宠物会从 102 的身体里飞过去）。
3. `main.py::_floor_entry_plan`：「推得太远」改成比**落点处宠物的中心** vs 当前宠物中心
   （x、y 都比中心），左右两条边对称。

## 3. 回归锁对账

| 套件 | 改了什么 |
|---|---|
| `check241`（新，24 条） | A FloorManager 6 · B 行为级 9 · C 源码级 5 · D 自检 4 |
| `check190` | 回显：`sink=` 行号 [20136] → [20168] |
| `run_all.py` | 登记 `check241`（套件 216 → 217） |

既有锁全部逐字 IDENTICAL：`round13_build` · `round14_move`（B2b 口径不变）· `round15_cleanup` ·
`round17_build_fall` · `round18_climb` · `round34_*` · `check97` · `check98` · `check232`–`check240`。

## 4. 回归

- 改前：`PASS=9247 FAIL=0 套件=216`（第240轮基线）
- 改后：**`PASS=9271 FAIL=0 套件=217`，217/217 IDENTICAL，EXIT=0**（`D:/_tmp/regress241_b.txt`）
  - 子集（`D:/_tmp/regress241_sub.txt`）：先试过「更高的候选只留相邻上一层」⇒ `round14 B2b` 红
    （从正下方改跳到被压着的 103）⇒ 判定该过滤方向错（那是穿墙），回退成"只加不过滤"，
    复跑子集（`D:/_tmp/regress241_sub2.txt`）只剩 `check190` 行号回显 DIFF ⇒ `--update` 后全绿。
