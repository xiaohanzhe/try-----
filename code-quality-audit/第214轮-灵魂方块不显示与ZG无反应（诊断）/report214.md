# 第214轮 · 灵魂方块不显示 + Z / G 无反应 · 诊断报告（路线图 206 主题）

> 类型：**诊断轮**（只出报告，不改代码）。`git status` 干净；所有探针脚本只在 `D:/_tmp/probe206_*.py`，未进仓库。
> 取证方式：真机起 `C:\Python311\python.exe ralsei_pet/src/main.py`，用 Win32 只读窗口枚举 / z 序链 / `WindowFromPoint` / 截屏像素统计，加真实键鼠模拟（`keybd_event` / `mouse_event`）。
> 原始记录：`_evidence/probe214_evidence.txt`；截图 6 张在 `_evidence/`。本机 2560×1600 @150% DPI，任务栏 72px（顶边 y=1528）。

---

## 1. 现象复现步骤

### A. 灵魂方块"整场没出现过" —— 可按下面复现

1. 起程序：`C:\Python311\python.exe ralsei_pet/src/main.py`。约 2 秒就绪，日志出现：
   `灵魂就绪：灵魂 (2475, 1488) 24x24 速度上限 180px/s；灵魂场景位置 0 个：`
2. **不按任何键**直接截图（`_evidence/206_before_wind_soul_crop.png`）：
   (2475,1488)-(2499,1512) 这个 24×24 矩形内有 **420 个纯红像素**，红心在任务栏时钟正上方 16px；
   `WindowFromPoint(2487,1500)` 命中灵魂窗口。
3. 按一次 **Win+D**（显示桌面）再截图（`_evidence/206_after_wind_soul_crop.png`）：
   同一矩形 **0 个红像素**；`WindowFromPoint(2487,1500)` 变成桌面 `SysListView32 FolderView`。
   - 灵魂窗口 `IsWindowVisible=True`、rect 不变，但 z 序落到桌面 `Progman` 之下：
     `pet=12 位，Shell_TrayWnd=13 位，Progman=118 位，soul=123 位`（数字越小越靠前）。
   - 同一瞬间宠物仍可见（`_evidence/206_after_wind_pet_crop.png`，z=12 位）；
     桌面场景的门**也一起消失**（顶门矩形 (1231,0,1329,124) 抽样像素 3038/3038 前后不同）。
4. 之后整个会话（不重启）桌面上再也看不到灵魂、点不到它；而 `soul.isVisible()` 恒为 True。

> 不按 Win+D 时灵魂是画出来的（420 红像素）。所以"不显示"不是"从没画过"，而是**被桌面层盖住**。

### B. Z / G 无反应 —— 按"焦点在谁身上"可复现

1. 启动后**不点任何窗口**（前台 = 桌面壳 `BkShadowWndClass`，非本进程）：合成按 Z、G → 日志新增 **0 行**。
2. **真实点击灵魂**（前台 = 灵魂窗口，`鼠标左键按下/松开` 于 (2487,1500)）：
   日志只多一行 `灵魂被点击（原地）⇒ 受击闪烁：灵魂 (2475, 1488) 24x24 …`；再按 Z、G → **无任何交互日志**。
   方向键有效：按右 0.5s，灵魂 rect (110,136,134,160) → (197,136,221,160)（+87px ≈ 174px/s，上限 180px/s）。
3. **真实点击宠物窗口**（前台 = `Ralsei Pet`）：
   - 按 Z → `交互 ⇒ 门(obj_doorD)（本场景共 4 件可交互物；按灵魂位置选最近那件（距离 144 逻辑单位））：发生了`，并切到 `ch1.hometown.town_mid`；
   - 按 G → `带路：向 kris 征求意见`；
   - 方向键也能动灵魂（+91px/0.5s）。
   ⇒ Z/G 的处理逻辑本身是通的，**只在宠物窗口有前台焦点时才响应**。

---

## 2. 已排除的可能（每条给证据）

| # | 排查点 | 结论 | 证据 |
|---|---|---|---|
| 1 | 灵魂素材缺失 / 损坏（137 字节太小） | ❌ 排除 | 两张 PNG 都是合法 16×16 RGBA：解码 `spr_heart_0.png` 188 个不透明像素、纯 (255,0,0)；`spr_heart_1.png` 188 个 (128,0,0)。日志无"灵魂素材缺失"警告 |
| 2 | `SOUL_ENABLED` 关掉 / `init_soul` 抛异常 | ❌ 排除 | `SOUL_ENABLED = True`（main.py L1996）；日志有"灵魂就绪"；窗口句柄存在 |
| 3 | `paintEvent` 画不出来 / 缺素材画品红框 | ❌ 排除 | 启动后截屏灵魂矩形 420 个红像素，裁片是红心；`last_drawn` 走 pixmap 分支（素材有效） |
| 4 | 灵魂窗口没 `show` / `hide` 了 | ❌ 排除 | 启动即 `WS_VISIBLE=True`，rect=(2475,1488,2499,1512)，`WindowFromPoint` 命中它 |
| 5 | 桌面场景 `_set_scene_topmost(False)` 把它藏了 | ❌ 排除 | 该函数只发 `SetWindowPos` 的 topmost 开关、不改可见性；桌面场景 `want=False` 是第167轮裁定设计 |
| 6 | 灵魂应当跟随宠物 | ❌ 排除（设计如此） | 出生一次后不跟随；出生点 = 宠物窗口中心 + (10,40)×1.5。启动时宠物 (2410,1378,100,100) ⇒ 2475=2410+50+15、1488=1378+50+60，与日志逐字一致（main.py L1494-1497、L2054-2080；`spawn_point` soul_entity.py L489-501） |
| 7 | Z / G 没接线 / 绑错函数 | ❌ 排除 | 真机点击宠物后 Z 触发门交互还切了场景、G 发起带路征求；`check82/83/84/89` 回归全 IDENTICAL |
| 8 | 附身 / 带路系统未就绪 | ❌ 排除 | 日志 `附身就绪：可附身目标 3 个（kris、os_niko、ut_frisk）`、`带路就绪：可请求带路目标 3 个…` |
| 9 | Z / G 被全局热键抢占 | ❌ 排除 | 全局热键只注册了 `ctrl+alt+s / ctrl+alt+e / ctrl+alt+h`；Z/G 不走 `RegisterHotKey` |
| 10 | 只是 `SetForegroundWindow` 被拦导致"看着像没焦点" | ❌ 排除 | 合成 `SetForegroundWindow(pet)` 确实被 Win 前台锁拒（fg 不变）；但真实鼠标点击后 fg == pet 且 Z/G 立即生效 ⇒ 焦点就是闸门 |

---

## 3. 候选根因（各 2~3 条）

### A. 灵魂方块不显示

**R1（主嫌，实测可复现）—— 灵魂窗口没有周期性 z 序维护，Win+D 把桌面抬到它上面后永久埋住。**

- `SoulOverlay` flags = `FramelessWindowHint | Tool`、非置顶（契约设计）；只有 `show_soul(activate=True)` 里一次 `raise_()`（soul_overlay.py L369-384）。
- 对照：宠物窗口 `_apply_pet_z_order()`（main.py L13643-13691）每 `floor_check_interval = 2.0s`（L9011）用 `SetWindowPos` 把宠物插回楼层之上（L11091 调用点），所以 Win+D 后宠物仍在（z=12，截图可见）。
- 灵魂 / 桌面场景画布 / 幽灵都没有这个维护 ⇒ Win+D 后 z 序跌到 `Progman` 之下（soul=123 vs 桌面=118），画面全被桌面层盖住。
- 连带的"判据与事实脱节"：`soul.isVisible()` 仍为 True ⇒ `_soul_visible()`（L2150-2155）为真 ⇒ 方向键仍喂给看不见的灵魂、Z 仍用看不见的灵魂位置选交互目标（实测日志 `按灵魂位置选最近那件（距离 144 逻辑单位）`）、鼠标点不到（`WindowFromPoint` 命中桌面）。不重启不会自愈。

**R2（成立，只解释"看不见/没注意到"）—— 出生点在屏幕右下角任务栏时钟正上方，且不跟宠物走。**

- 宠物初始几何 `init_x = work.w-150, init_y = work.h-150, 100×100` = (2410,1378,100,100)（main.py L1494-1497）；
- 灵魂出生 = (2410+50+15, 1378+50+60) = (2475,1488)，24×24、距任务栏顶 16px、紧挨托盘时钟；
- 宠物几秒内缩到 42×88 并走开，灵魂留在原地。用户看宠物附近时很难发现它。这解释"整场没出现"的观感，但不解释"彻底没有"（不按 Win+D 时它可见）。

**R3（次要辅证）—— `raise_()` 不足以把它从桌面层下救回来。**

- Win+D 后合成 Ctrl+Alt+H 两次：窗口仍 `IsWindowVisible=True`，z 序只从 123 挪到 120/121，仍在 `Progman(118)` 之下；红像素 0。
- 即 `show_soul(activate=True)` 的单次 `raise_()` 不够，不能指望"隐藏再叫出来"自愈。
- （合成按键是否真被 `WM_HOTKEY` 吃掉未确证，此条只作辅证，不作主根因。）

### B. Z / G 无反应

**R1（主嫌，与 203/204 同根）—— `Qt.Tool` 主窗口 `show()` 不夺焦点；Z/G 只在 `RalseiPet.keyPressEvent` 里处理。**

- 启动 `window.show()`（main.py L21120-21121）没有 `activateWindow()` / `setFocus()`；`Qt.Tool` 窗口 `show()` 不激活。实测启动后前台是桌面壳 `BkShadowWndClass`（非我方），Z/G 全部落空（日志 0 行）。
- 也解释了"点了宠物才有反应"：真实点击后 fg == pet，Z/G 立刻生效（实测）。
- 关键位置：`keyPressEvent` main.py L8374-8465，Z = L8438-8455、G = L8456-8462；无全局热键、无应用级 shortcut。

**R2 —— 点过灵魂后焦点在灵魂窗口；灵魂的 keyPressEvent 不认 Z/G、也不转发回宿主。**

- `SoulOverlay.keyPressEvent`（soul_overlay.py L294-317）只认方向键与 Esc，其余 `event.ignore()`；不同顶层窗口之间不会冒泡回 `RalseiPet.keyPressEvent`。
- 实测：点灵魂后按 Z/G 无任何交互日志（只有点击那行受击闪烁）。用户若为了拖动经验去点灵魂，之后 Z/G 就"哑"了且无任何提示。

**R3（叠加，非主因）—— Win+D 后灵魂被盖但 `_soul_visible()` 恒 True。**

- Z 走 `interact_scene_prop()` 时 `_npc_interact_actor_room_xy()` 优先用灵魂位置当发起者（main.py L7860-7870），行为与"在宠物身上按 Z"的直觉不一致。

---

## 4. 建议怎么验 / 下一步

1. **先拍口径（留给下一轮方案，不是本轮执行）**：
   - Z/G 想要"必须点一下宠物/灵魂才有键盘焦点"（现状），还是"应用活着就全局响应"（需 low-level hook / 全局热键）？
   - "灵魂不显示"是否要求 Win+D 后也可见？（若要求，牵涉桌面场景画布/门/幽灵同批被盖的连带问题。）
2. **修法方向（仅建议，下轮出方案再动）**：给灵魂加与 `_apply_pet_z_order` 同节拍/同机制的 z 序维护（`SetWindowPos` 插回桌面之上、保持非置顶、禁 `WindowStaysOnTopHint`），并覆盖桌面画布门与幽灵；Z/G 则考虑让灵魂窗口 `keyPressEvent` 把未处理键转发宿主，或走应用级快捷键。注意与契约「桌面场景不置顶」不冲突 —— 那是"不置顶"，这里是"非置顶带内的 z 序归位"。
3. **验收判据建议（下一轮可落）**：
   - 起程序 → Win+D → 截屏：灵魂矩形内红色像素 > 0；`WindowFromPoint` 命中灵魂窗口；顶/底两扇门重新可见；
   - 点灵魂 → 方向键 → 灵魂 rect 移动（+87px/0.5s 量级）；点宠物 → Z/G → 日志出现 `交互 ⇒` / `带路：向 …`；
   - `soul_round55 / check82 / check83 / check84 / check89` 全 IDENTICAL。
4. 可选体验项（口径待定）：初始化后把灵魂出生在宠物旁而不是任务栏时钟上方（非故障）。

---

## 5. 本轮回归（未改代码）

```
suite            exit   PASS   FAIL   比对
s7_event_speech  0      139    0      IDENTICAL
dialog_clean52   0      25     0      IDENTICAL
dialog_lounge52  0      83     0      IDENTICAL
soul_round55     0      44     0      IDENTICAL
check82          0      91     0      IDENTICAL
check83          0      74     0      IDENTICAL
check84          0      103    0      IDENTICAL
check89          0      80     0      IDENTICAL
check194         0      28     0      IDENTICAL
合计：PASS=667 FAIL=0  套件=9
```

## 6. 证据文件清单（`_evidence/`）

- `probe214_evidence.txt` —— 全部探针原始输出 + 代码定位
- `206_before_wind_soul_crop.png` —— 启动态：灵魂红心在任务栏时钟上方（420 红像素）
- `206_after_wind_soul_crop.png` —— Win+D 后同位置：红心消失（0 红像素）
- `206_before_wind_small.jpg` / `206_after_wind_small.jpg` —— 全景对照（Win+D 前后门也没了）
- `206_before_wind_pet_crop.png` / `206_after_wind_pet_crop.png` —— 宠物仍在
