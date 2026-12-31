# 第240轮 · 楼层归属改用脚底（底边中点）

> 类型：执行（用户口径 2026-12-31「然后用脚底是对的」· 楼诊断 · 中「楼层归属用左上角 `self.pos()` 而非脚底」）
> 基线：`main` = `794c0c05`（第239轮）
> 证据：`D:/_tmp/regress240_b.txt`（全量回归输出）
> 工具：`_tools/check240.py`（15 条）

---

## 1. 问题

`check_window_movement` 里问的是 `get_current_floor(self.pos())` —— 那是宠物的**左上角（头顶）**：

- 站在窗口上沿附近：头顶探出窗口上沿 ⇒ 判成「不在窗口上」⇒ **凭空掉下去**；
- 站在窗口下沿内侧：头顶还在窗口里、脚已经出了窗口 ⇒ 明明悬空还算站着。

脚底（底边中点）才是「站在哪块楼板上」的代表点，与 `_apply_pet_z_order` 的
`foot_y = pos().y() + height()` 同一口径。

## 2. 改法（`main.py`）

1. 新增模块级 `_foot_point(pet, pos=None)`：
   `(x + w//2, y + h - 1)`（`-1` 对齐 `QRect.contains` 的闭区间语义；缺 `width/height` 的桩回退成 `pos`）。
   放模块级 ⇒ 轻宿主桩不需要转发方法。
2. `check_window_movement` 两处 `get_current_floor(current_pos)` 改走 `_foot_point(self, current_pos)`
   （初始归属 + 跟随楼板后重算）。

## 3. 回归锁对账

| 套件 | 改了什么 |
|---|---|
| `check240`（新，15 条） | A `_foot_point` 3 · B 行为级 6 · C 源码级 2 · D 自检 4 |
| `check232` | 回显：`check_window_movement` 字符下标（5843/5973/6186 → 6044/6174/6387） |
| `check182/185/186/190/191` | 回显：main.py 行号（main.py 变长 25 行） |
| `run_all.py` | 登记 `check240`（套件 215 → 216） |

既有锁全部逐字 IDENTICAL：`round8_floor` · `round8_fling` · `round13_build` · `round14_move` ·
`round15_cleanup` · `round17_build_fall` · `round18_climb` · `round34_movement` ·
`round34_floor_manager` · `check97` · `check98` · `check162` · `check233`–`check239`。

## 4. 回归

- 改前：`PASS=9232 FAIL=0 套件=215`（第239轮基线）
- 改后：**`PASS=9247 FAIL=0 套件=216`，216/216 IDENTICAL，EXIT=0**（`D:/_tmp/regress240_b.txt`）
  - 子集（`D:/_tmp/regress240_sub.txt`）：只有 `check232` 下标回显 DIFF ⇒ `--update` 后全绿。
  - 注：全量回归跑到一半设备掉线（08:54Z），重连后确认输出完整（`合计：PASS=9247 … EXIT=0`）。
