# 第239轮 · `pick_insert_after_by_foot_y` 下沿并列时取 z 序更靠后的那扇当锚点

> 类型：执行（楼诊断 · 低「`pick_insert_after_by_foot_y` 并列取 z 更前」）
> 基线：`main` = `b09d0bf1`（第238轮）
> 证据：`D:/_tmp/regress239_b.txt`（全量回归输出）
> 工具：`_tools/check239.py`（14 条）

---

## 1. 问题

Y 排序口径（第178轮）：窗口下沿 > 宠物脚底 ⇒ 窗口在宠物**前面**（挡住它）。
Win32 的 z 链（`z_order` 0 = 最前，越大越靠后）里「插到 A 之后」= 紧贴 A 的**后面**。

`pick_insert_after_by_foot_y` 原来：

```python
key = (bottom, w.get('z_order') or 0)
```

两扇前挡者下沿**并列**时取的是 `z_order` 更小（更靠前）的 A：

- 宠物插到 A 后面 ⇒ 链上 `A … 宠物 … B`；
- 但 B 的下沿同样 > 脚底（B 也在宠物前面）⇒ **B 照样挡住宠物**，与 Y 排序矛盾。

## 2. 改法（`floor_manager.py::pick_insert_after_by_foot_y`）

```python
key = (bottom, -(w.get('z_order') or 0))
```

下沿并列时取 `z_order` 更大（更靠后）的 B 当锚点：链上 `A … B, 宠物 …` ⇒ 两扇前挡者
都在宠物前面。下沿不同时仍取下沿最小（最近的前挡者），其余逻辑一字未动。

`check178 A12` 原来断言 `anchor == 52`（z 更小）并写「宠物落在两者之后」—— 该理由不成立
（见上），本轮按真实语义把 A12 的期望改成 `51`（z 更大）并改写说明。

## 3. 回归锁对账

| 套件 | 改了什么 |
|---|---|
| `check239`（新，14 条） | A 行为级 8 · B 源码级 2 · C 自检 4 |
| `check178` | A12 语义修正：并列锚点 52 → 51（理由改写） |
| `check179` | 回显：floor_manager.py 行号（473/475 → 479/481） |
| `run_all.py` | 登记 `check239`（套件 214 → 215） |

既有锁全部逐字 IDENTICAL：`round13_build` · `round18_climb` · `check166` · `check182/185/186/190/191/195` · `check232` · `check234` · `check237` · `check238`。

## 4. 回归

- 改前：`PASS=9218 FAIL=0 套件=214`（第238轮基线）
- 改后：**`PASS=9232 FAIL=0 套件=215`，215/215 IDENTICAL，EXIT=0**（`D:/_tmp/regress239_b.txt`）
  - 子集（`D:/_tmp/regress239_sub.txt`）：`check178`（A12 语义）与 `check179`（行号回显）两项 DIFF ⇒ `--update` 后全绿。
