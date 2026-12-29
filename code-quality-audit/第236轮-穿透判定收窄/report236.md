# 第236轮 · `handle_jump` 穿透检查只认「中间层 + 可见区域」

> 类型：执行（楼诊断 · 中「`handle_jump` 穿透检查用整块 rect 且不限层间」）
> 基线：`main` = `95a1540a`（第235轮）
> 证据：`D:/_tmp/regress236_a.txt`（全量回归输出）
> 工具：`_tools/check236.py`（18 条）

---

## 1. 问题（楼诊断 · 中）

`handle_jump` 的飞行段原来对所有**别的窗口**做：

```python
if floor['rect'].intersects(current_rect):
    ... start_falling() ...
```

两处过宽：

1. **不限层间** —— 比目标还高 / 比起跳还低的楼层也查（2.5D 里它们根本不在这一跳的路径上）；
2. **用整块 rect** —— 不是可见区域。宠物窗口 136x71，飞行途中只要蹭到任何一扇别的窗口
   （哪怕那扇在身后 / 在更下一层 / 被盖住的那部分），就被判"穿透"并当场 `start_falling()`
   ⇒ 用户视角 = **"跳一半自己掉下来"**。

★ 这一条与第234轮直接相关：本轮之前起跳点挪到了「换层边界前 90px」，
飞行途中的宠物矩形更容易蹭到旁边/身后的窗口 ⇒ 误判概率比原来更高。

## 2. 改法（`main.py::handle_jump`）

- 进循环前先算这一跳的**层高区间**（`current_floor` / `jump_target_floor` 的 `platform_height`）：
  `_h_lo, _h_hi = min(_h_cur, _h_tgt), max(_h_cur, _h_tgt)`。
- 循环里：
  - 桌面层排除（第97轮不变量）**原样保留**；
  - `if not (_h_lo < _fh < _h_hi): continue` —— 只认**夹在起跳层与目标层之间**的楼层；
  - 相交判定改用 `floor.get('visible_rects') or [floor['rect']]`，`any(r.intersects(current_rect) ...)`。
- `_hop_mode`（惊讶原地小跳）仍整段跳过（第164轮不变量）。

## 3. 回归锁对账

| 套件 | 改了什么 |
|---|---|
| `check236`（新，18 条） | A 源码级 7 · B 行为级 7 · C 自检 4 |
| `run_all.py` | 登记 `check236`（套件 211 → 212） |

既有锁全部逐字 IDENTICAL：`check97`（桌面层排除仍在）· `check90` · `check164` · `check166` ·
`round18_climb` · `round14_move` · `check232/233/234`。

## 4. 回归

- 改前：`PASS=9167 FAIL=0 套件=211`（第235轮基线）
- 改后：**`PASS=9185 FAIL=0 套件=212`，212/212 IDENTICAL，EXIT=0**（`D:/_tmp/regress236_b.txt`）
  - 首遍（`D:/_tmp/regress236_a.txt`）：`PASS=9185 FAIL=0 套件=212`，只有 `check190` DIFF ——
    回显 `sink=` 调用行号 [20058] → [20079]（main.py 变长）⇒ `--update` 后复跑全绿。
