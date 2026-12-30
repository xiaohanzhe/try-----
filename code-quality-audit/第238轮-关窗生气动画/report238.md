# 第238轮 · 用户抽走楼板的坠落不受「落差 ≥ 2 层」门槛约束

> 类型：执行（楼诊断 · 中「关唯一窗口（落差一层）不 splat → fall_mad 被 idle 顶掉」）
> 基线：`main` = `da19f292`（第237轮）
> 证据：`D:/_tmp/regress238_b.txt`（全量回归输出）
> 工具：`_tools/check238.py`（16 条）

---

## 1. 问题

建楼要求第36/37行：

> 「摔到桌面上的动画用的还是咱之前那个，但如果是我的行为导致他摔到桌面上的那就用生气的那个，这两个动画持续至少5s。」
> 「挪动楼板把人掀倒 → 生气 ≥3s」

`handle_gravity_fall` 的落地分支原来只认 `_should_splat_on_landing(self, _settle)`
（落差 ≥ `FALL_SPLAT_MIN_DROP` = 两层 **且** `fall_speed > 150`）：

- 关掉**唯一**那扇窗口：落差只有一层（5 → 0）⇒ 判 False；
- `landed_floor` 只收窗口楼板（桌面排除）⇒ 走 `else: change_animation("idle", force=True)`；
- 坠落途中 `start_falling(reason='floor_removed')` 刚播上的 `fall_mad`
  **被 `idle` 当场顶掉** —— 5s 生气动画一秒都没留下。

## 2. 改法（`main.py::handle_gravity_fall` 落地分支）

```python
if (_should_splat_on_landing(self, _settle)
        or getattr(self, '_fall_reason', None) in FALL_MAD_REASONS):
    self.trigger_splat()
    ...
```

- 层数门槛只管「**自己摔的**」——低层摔不扁（第十八轮口径）仍成立；
- 用户造成的（`FALL_MAD_REASONS = ('floor_removed', 'window_move')`）照走 `trigger_splat()`：
  素材由 `_splat_animation_name` 给出 `splat_mad`（= `fall_mad` 同一张
  `spr_cutscene_24e_ralsei_splat_mad.png`），停留由 `_fall_splat_hold` 给出
  （floor_removed 5.0s / window_move 3.0s）；
- `_should_splat_on_landing` 纯函数本身**一字未改**；低速落到窗口楼层的
  `play_animation_once("land", restore_to="idle")` 与 `else` 的 `idle` 都原样保留。

## 3. 回归锁对账

| 套件 | 改了什么 |
|---|---|
| `check238`（新，16 条） | A 源码级 6 · B 行为级 6 · C 自检 4 |
| `run_all.py` | 登记 `check238`（套件 213 → 214） |
| `check190` | 回显：`sink=` 调用行号 [20100] → [20111] |

既有锁全部逐字 IDENTICAL：`round8_floor` · `round8_fling` · `round8_anim` · `round13_build` ·
`round14_move`（G4b `land` 仍走）· `round15_cleanup` · `round17_build_fall` · `round18_climb` ·
`check98` · `check232` · `check233` · `check235` · `check236` · `check237`。

## 4. 回归

- 改前：`PASS=9202 FAIL=0 套件=213`（第237轮基线）
- 改后：**`PASS=9218 FAIL=0 套件=214`，214/214 IDENTICAL，EXIT=0**（`D:/_tmp/regress238_b.txt`）
  - 子集（`D:/_tmp/regress238_sub.txt`）：只有回显 `check190` DIFF ⇒ `--update` 后全绿。
