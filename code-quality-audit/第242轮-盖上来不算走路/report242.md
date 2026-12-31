# 第242轮 · `walk_induced` 不再把「新窗口盖在正在走路的宠物头上」当成「自己走上去」

> 类型：执行（楼诊断 · 中「`walk_induced` 用 `is_floor_valid` 误判」）
> 基线：`main` = `a27365b1`（第241轮）
> 证据：`D:/_tmp/regress242_b.txt`（全量回归输出）
> 工具：`_tools/check242.py`（15 条）

---

## 1. 问题

```python
walk_induced = (new_h != old_h
                and bool(getattr(self, 'is_moving', False))
                and self.floor_manager.is_floor_valid(old_floor))
```

`is_floor_valid(old_floor)` 只回答「旧楼板的窗口还在不在」，区分不了：

- 宠物**自己走进**新楼层的可见区域（主动 → 走跳 / 攀爬衔接）；
- 用户新开 / 拖来一扇更高的窗口，**盖在正在走路**的宠物头上（被动 → 建楼要求 ⑪「直接站新板」）。

两种情形旧窗口都还活着 ⇒ 都被判成「自己走上去的」：被动那一种也被闸门劫持去起跳；
够不着时还 `return` 保持旧楼层（宠物一直挂在已经被盖住的旧楼板上，下一拍再判再跳）。

## 2. 改法（`main.py::check_window_movement`）

- 每拍把当前 `pos` 记进 `self._cwm_prev_pos`（先读旧值、再记新值，顺序不能倒）；
- 判据补一条：**上一拍宠物的脚底是否已经在「新楼层」的可见区域里**
  （`floor_visible_contains(new_floor, _foot_point(self, _prev_pos))`）——
  在 ⇒ 新楼层是「盖上来」的（`_appeared_over`，被动）；
  不在 ⇒ 是自己走进去的（主动）；
- `walk_induced = ... and not _appeared_over`；
- 没有上一拍位置（刚启动 / 轻宿主桩没这属性）⇒ 退回旧判据，行为与改前一致。

## 3. 回归锁对账

| 套件 | 改了什么 |
|---|---|
| `check242`（新，15 条） | A 行为级 7 · B 源码级 4 · C 自检 4 |
| `check190` | 回显：`sink=` 行号 [20168] → [20198] |
| `check195` | 回显：赋值的属性数 482 → 483（`_cwm_prev_pos`） |
| `check232` | 回显：`check_window_movement` 字符下标 (6044/6174/6387 → 7554/7684/7897) |
| `run_all.py` | 登记 `check242`（套件 217 → 218） |

既有锁全部逐字 IDENTICAL：`round8_floor` · `round13_build` · `round14_move` · `round15_cleanup` ·
`round17_build_fall` · `round18_climb` · `round34_movement` · `check97` · `check98` · `check166` ·
`check182/185/186/191` · `check233`–`check241`。

## 4. 回归

- 改前：`PASS=9271 FAIL=0 套件=217`（第241轮基线）
- 改后：**`PASS=9286 FAIL=0 套件=218`，218/218 IDENTICAL，EXIT=0**（`D:/_tmp/regress242_b.txt`）
  - 子集（`D:/_tmp/regress242_sub.txt`）：只有 3 项回显 DIFF（check190 / check195 / check232）⇒ `--update` 后全绿。
