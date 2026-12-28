# 第226轮 · 坠落偏俯视（桌面）+ 删部位互动 + 「楼」待诊断

> 类型：执行（用户口述裁定）
> 基线：`main` = `1c3ef8b8`（第225轮）
> 证据：`D:/_tmp/regress226_b.txt`（全量回归输出）
> 工具：`D:/_tmp/patch225.py`（保留 EOL 的锚点替换）

---

## 0. 用户口径（逐字）

- 「偏俯视 2D 的坠落效果一直不行，总是掉到屏幕底下（这明明是侧视 2D）」
- 「是偏俯视，但只是针对于桌面，其他的在哪个世界就遵循那个世界的规定」
- 「把那个对各部位的互动删掉，就比如什么摸头这类的删掉就好，只有点击他这样的能察觉到就是了（当然，只是察觉到，不是对部位的特殊互动）」
- 「那个'楼'也没做好，你记得看看」

---

## 1. 坠落：三处落点统一走偏俯视投影（只桌面）

### 1.1 病根

第 98 轮只把 `handle_gravity_fall`（走出窗口边缘 / 关窗抽楼板）改成了偏俯视投影
（`_fall_land_y = 起点 y + _fall_projection_px(...)`）。另外两条坠落链路仍落在
`_desktop_ground_y()`（任务栏上沿 = 屏幕底）：

| 链路 | 改前落点 | 改后落点 |
|---|---|---|
| `handle_fall`（挪窗 / 甩飞 / 绊倒，抛物线） | `_desktop_ground_y()` | `self._fall_ground_y(_launch_y)` |
| `_update_bounce`（轻甩小跳） | `_desktop_ground_y()` | `self._fall_ground_y(start_pos.y())` |
| `handle_gravity_fall`（走出边缘 / 关窗） | 已是偏俯视（第98轮） | 不变 |

### 1.2 改法（`ralsei_pet/src/main.py`，CRLF 保持）

1. **新增 `RalseiPet._fall_ground_y(start_y)`**（放在 `_desktop_ground_y` 之后）：
   落点 y = `start_y + _fall_projection_px(self, _lf)`；`_lf` 取 `_fall_land_floor`，
   没有就按 `get_drop_destination` 现算（桌面 / 同层 ⇒ 回落 `desktop_floor`）。
   与 `handle_gravity_fall` 用**同一把尺**（`_fall_projection_px`，每层 32px、下限 32、上限 320）。
2. **`handle_fall`**：`_floor_y` 从 `_desktop_ground_y()` 改为 `self._fall_ground_y(_launch_y)`；
   删掉 `_hit_launch`（"回到起跳高度就算落地"）—— 偏俯视下只有一块地面，上抛也要一路落回那块地面，
   否则投影落点永远用不上。
3. **`_update_bounce`**：`ground_y` 改为 `self._fall_ground_y(start_pos.y())`。
4. **甩飞 / 弹跳两条分支补写 `_fall_from_height`**（取 `current_floor.platform_height`）——
   原来只有 `start_fall` / `start_falling` 写，甩飞读到的是上一次坠落的残值 ⇒ 投影高度乱跳。

### 1.3 口径边界

- 只用于**桌面世界**（偏俯视）。场景世界（暗世界等）的移动是灵魂俯视走格，没有"坠落"这条状态机。
- `_is_thrown` 分支（`handle_gravity_fall` 里 `_fall_land_y = self._desktop_ground_y()`）全仓无 True 调用方，
  属死分支，`check162 C7` 仍锁它，本轮未动。

---

## 2. 删掉对各部位的互动，只留「点击察觉」

### 2.1 改法

- **`ralsei_pet/src/main.py`**：
  - 导入从 `(PetInteractionTracker, PetEvent, BodyPart, Gesture, kind_for, RESPONSE_SPEC, STROKE_EMOTIONS, STROKE_POOL, STROKE_POOL_OTHER)`
    收成 `(PetInteractionTracker, PetEvent, BodyPart, Gesture, RESPONSE_SPEC)`。
  - `_dispatch_pet_event`：只认 `Gesture.PUSH`（单击）→ `self._apply_pet_response('poke_default')`；
    抚摸（STROKE）/ 双击（PAT）/ 长按（PINCH·PULL）/ 连击（FLICK）一律返回 False。
  - `mouseDoubleClickEvent`：删掉按部位取 `double_*` 的反应，只保留「双击精灵外区域 → 显示/隐藏对话框」。
- **`ralsei_pet/modules/dialogue_ui.py`**：删掉「抚摸」「摸摸头」「摸我」三条罐头动作，
  以及 `_HARD_CMDS` 里的三个关键词。

### 2.2 边界（如实登记）

- `pet_interaction.py` 的部位手势表（`kind_for` / `STROKE_POOL` / `_PRESS_KINDS` / `RESPONSE_SPEC` 15 条）
  **仍在模块里**，产品不再消费（行为已删、数据未删）；`check76 A/B` 段仍锁模块本身。
- 手势机仍在跑（`handle_press/handle_move/handle_release`），只是执行层只认 PUSH。

---

## 3. 回归锁对账（引账不调数）

| 套件 | 改了什么 |
|---|---|
| `check162` | C5 改为 `_ground_calls == 2`；新增 C5b（`_fall_ground_y` 在位且真调 `_fall_projection_px`） |
| `第六轮/verify_round6_fixes.py` | 桩加 `o._fall_ground_y = lambda y: int(y) + 32`；D6b 期望 500→532；E4 改 `_fall_ground_y` |
| `第八轮/verify_round8_fling.py` | 桩加 `_fall_ground_y`（+32）；F1.3 改为「只有一块地面、不再 `_hit_launch`」；F3.1 改「第 1 帧不落地，至少飞 2 帧」；F3.2/F4.1/F5/F11.2 期望改偏俯视落点 |
| `check76` | C1 `want={'PetInteractionTracker','RESPONSE_SPEC'}`；C12b 改为「不调 classify 也不调 handle_release/handle_press」 |
| `人味改造-2026-09-18/verify_s7_event_speech.py` | `_S7_MAIN_SPEAK_CALLS` 25→24；C3 反向守 |
| `baseline.json` | 12 个套件 `--update`：round6_verify / round8_fling / s7_event_speech / check76 / check162 + 7 个回显类（check182/185/186/190/191/192/194：行号位移 / 行数 / sha1） |

---

## 4. 回归

- 改前：`PASS=8825 FAIL=0 套件=202`（第225轮基线）
- 改后：**`PASS=8826 FAIL=0 套件=202`，202/202 IDENTICAL，EXIT=0**
  （`D:/_tmp/regress226_b.txt`；首遍 1 个真红 `round8_fling` 已按上表修桩后转绿）

---

## 5. 遗留

- **「楼」诊断**：已派只读子代理（排队中未返回）；本轮未改楼层代码。
- 待拍板项不变（见 STATE.md §待拍板）。
