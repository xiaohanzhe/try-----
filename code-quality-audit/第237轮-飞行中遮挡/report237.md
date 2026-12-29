# 第237轮 · 飞行途中按「要落上去的那一层」排 z 序

> 类型：执行（`跳跃要求` 遮挡关系 · 楼诊断续）
> 基线：`main` = `e7baa798`（第236轮）
> 证据：`D:/_tmp/regress237_b.txt`（全量回归输出）
> 工具：`_tools/check237.py`（17 条）

---

## 1. 问题

用户 `跳跃要求`（2026-12-28 21:52）原话：

> 「重点优化他在不同窗口间的移动衔接，**不同层级的遮挡关系**等等，都按照最严格的要求来」

改前 z 序只在**落地那一帧**调 `_apply_pet_z_order()`，而它读的是 `current_floor`（**起跳层**）：

| 场景 | 飞行途中（原来） | 落地那一帧 |
|---|---|---|
| 桌面（1楼）→ 窗口（5楼） | 按 1楼 排 ⇒ 待在「所有应用窗口之下」，被**目标窗口挡个正着** | 才突然冒到窗口之上 |
| 窗口（5楼）→ 桌面（1楼） | 按 5楼 排 ⇒ 一直「站在」那扇窗口之上 | 才落回桌面层 |

⇒ 用户视角 = **「跳上窗口时人在窗户后面飞，落到窗口上才突然出现」**。

## 2. 改法（`main.py`）

1. `_apply_pet_z_order(self, floor=None)` —— 多一个**可选** `floor`：
   `get_insert_after_hwnd(floor if floor is not None else getattr(self, 'current_floor', None), foot_y=foot_y)`。
   不给时行为与改前**一字不变**（站定/拖拽/老桩无参调用都不受影响）。
2. `handle_jump` 飞行段（`self.move(x, y)` 之后）：
   ```python
   if getattr(self, 'is_jumping', False) and getattr(self, 'jump_target_floor', None) is not None:
       if getattr(self, '_jump_z_applied', None) is not self.jump_target_floor:
           self._jump_z_applied = self.jump_target_floor
           self._apply_pet_z_order(floor=self.jump_target_floor)
   ```
   - 按**目标楼层对象**去重（`_jump_z_applied`）⇒ 每跳只换一次层，不是每帧都 SetWindowPos；
   - 整段 `try/except` 兜住（轻宿主桩没有新方法/新参数时不炸）；
   - 惊讶原地小跳（`_hop_mode`）也走这里 —— 它 `jump_target_floor` 就是自己站的板，换层后不再被自己站的板挡。
3. `start_jump` 里 `self._jump_z_applied = None` —— 新的一跳各算一次（同一块楼层对象连跳两次也照换）。

落地那一帧的 `self._apply_pet_z_order()`（不带参数、读 `current_floor`）**原样保留**。

## 3. 回归锁对账

| 套件 | 改了什么 |
|---|---|
| `check237`（新，17 条） | A 源码级 6 · B 行为级 7 · C 自检 4 |
| `run_all.py` | 登记 `check237`（套件 212 → 213） |
| `check166` | 回显：AST 读到的 `handle_jump` 内 self 属性集合多了 `_jump_z_applied` |
| `check190` | 回显：`sink=` 调用行号 [20079] → [20100] |
| `check195` | 回显：`赋值的属性数` 481 → 482 |
| `check233` | 回显：字符下标（A2 / C2） |
| `check235` | 回显：字符下标（C1 / C2 / C3） |
| `check236` | 回显：剥注释源码长度 5878 → 6290 |

既有锁全部逐字 IDENTICAL：`check97`（桌面层排除仍在）· `check90` · `check164` · `check178/179` ·
`round18_climb` · `check232/233/234/235/236`。

## 4. 回归

- 改前：`PASS=9185 FAIL=0 套件=212`（第236轮基线）
- 改后：**`PASS=9202 FAIL=0 套件=213`，213/213 IDENTICAL，EXIT=0**（`D:/_tmp/regress237_b.txt`）
  - 子集（`D:/_tmp/regress237_sub.txt`）：只有回显 6 项 DIFF（check166/190/195/233/235/236，全 PASS 计数不变）⇒ `--update` 后复跑全绿。
