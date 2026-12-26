# 第219轮 · 移植第118轮修复（僵尸锁 + 桌面门屏幕选取 + 原作式选择框）· 执行

> 类型：**执行轮**（用户 2026-12-27 批准方案 A：从 `75802512` / `origin/main` 选择性移植第118轮修复 + `dr_choice.py` 一并移植）。
> 依据：`report218.md` §4（R1/R2 根因）＋`git show 75802512` / `ad27958b`（118 分支修复，merge-base `0efda6b5`，**从未合入当前主线**）。
> 证据：`_evidence/probe219_real_machine.txt`、`probe219_offline.txt`、`probe219_regress.txt`、`real219_01_boot.png` / `real219_02_after_z1.png` / `real219_03_after_z234.png`。
> 探针（未进仓库）：`D:/_tmp/exp219_gui.py`（真机）、`D:/_tmp/exp219_off.py`（离线隔离 `D:/_tmp/iso219b`）。

---

## 0. 一句话结论

把第118轮丢失在未合并分支上的修复**移植回当前主线**：桌面门按屏幕几何选取、每帧 `prop.update(dt)` 驱动、重建道具前按持有者释放旧锁、桌面交互主体 `'pet'`、`QMessageBox` → 原作式 `dr_choice` 选择框；**回归 198 套件全 IDENTICAL（PASS=8653 / FAIL=0）**。
**真机复测：Z#1 桌面正确选到门 D 并进入 `ch1.hometown.town_mid` 且旧锁被释放；Z#2 可读物「发生了」；Z#3/#4 又变「什么也没发生」——第218轮预言的 R2（`_item_prop_present` 返回 `str` ⇒ `dialog_done()` 恒 False）准时出现，本轮方案未覆盖、未改，待批 X2。**

---

## 1. 改了哪些文件 / 函数 / 行数（五条回报①）

| 文件 | 改动 | 行数 |
|---|---|---|
| `ralsei_pet/src/main.py` | 见下表 7 处 | **+203 / -20** |
| `ralsei_pet/modules/dr_choice.py` | **新增**（逐字节 = `origin/main` 最终版 `b72be46e`，含 118续「对话气泡在显示 ⇒ 选择框让到上方」） | **294 行** |
| `code-quality-audit/regress/run_all.py` | `SUITES` 末尾登记 `check118`（`offscreen: True`） | +26 |
| `code-quality-audit/regress/baseline.json` | 新登记 `check118`（31/0）+ 7 条回显类基线重建 | +14 / -8 |
| `code-quality-audit/第219轮-移植118修复（僵尸锁与选择框）/report219.md` | 本文件 | 新增 |
| 同目录 `_evidence/` | 3 文本 + 3 截图（1280×800） | 新增 |

**`main.py` 的 7 处：**

| # | 位置（当前行号） | 改法 | 来源 |
|---|---|---|---|
| 1 | `_rebuild_item_props()` L7626 起（docstring 后） | 清空列表**之前**：对旧 `item_props` 逐个 `bus.release(_old)`（按持有者身份；`release(别人)` 无效不会误放） | 118 原样 |
| 2 | `interact_scene_prop()` L8043 起 | 新增 `_desktop_door_pick(props)` 优先；原射线 `_npc_interact_pick_prop` 收进 `if prop is None:` ⇒ **接线顺序：桌面门选取排在射线之前** | 118 原样 |
| 3 | 同函数 actor 判定 | `if self._scene_is_desktop_scene(): _actor='pet' else: 'soul' if _soul_visible() else 'pet'` | 118 原样 |
| 4 | 新增 `_pet_screen_rect()`（L8155） | 宠物**窗口**屏幕矩形 `(l,t,r,b)`（窗口中心=绘制中心；尺寸≤0 ⇒ `None`） | 适配（见下） |
| 5 | 新增 `_desktop_screen_doors()`（L8176） | 返回本帧四门屏幕矩形表 `{oid: (x,y,w,h)}`（读 `_desktop_door_rects`，本帧 `_rewrite_desktop_door_rects` 写入） | 适配（见下） |
| 6 | 新增 `_desktop_door_pick(props)`（L8190） | 只桌面生效；`_soul_prop_index(key)`→`objects[i]`→`doors[oid]`；`door_reveal.rect_gap(pet, door)` 选最近；日志说明 `桌面门 <字母>（宠物↔门 屏幕间距 N px）` | 118（适配门矩形来源） |
| 7 | 新增 `_tick_item_props()`（L10432）＋ `update_movement` 30ms 钩子 | `_advance_scene_transition(current_time*1000.0)` 之后加 `self._tick_item_props()`；循环体逐件 `p.update(0.03)` + `try/except` | 118 原样 |
| 8 | `_rewrite_desktop_door_rects()`（L10584） | 每帧先清 `self._desktop_door_rects={}`；把四门改写后的 `it['rect']` 按 `o.get('id')` 记入 `self._desktop_door_rects` | 适配（新增） |
| 9 | `_niko_home_ask()`（L7915 起） | 删 `QMessageBox`；改 `dr_choice.choose(self, [yes_label,'我再考虑考虑'], scale=self.ui_scale(), default_index=1, cancel_index=1, prompt='（门纹丝不动。）')`；`return idx == 0` | 118 原样 |

**为什么第 4/5/8 处是适配而非原样**：118 原版 `_desktop_door_pick` 依赖 `_desktop_layer_size()` / `_desktop_screen_doors(sw,sh)` / `_pet_screen_box()`（`desk_doors` 模块）—— 第201轮「门贴屏幕边」把这些旧屏幕层实现重构掉了：现在门 rect 在 `_update_scene_layer` 里经 `_rewrite_desktop_door_rects` 就地写入 plan。故改为「**读本帧改写进 plan 的 rect**（实际画出来的位置，单一真源）＋ 宠物窗口矩形」。
判据侧不改一字：保留 `_pet_screen_rect` / `rect_gap` / `_desktop_screen_doors` 三个被 `check118` A3 断言的名字，**`check118.py` 原文件直接跑 31 PASS / 0 FAIL**（文件来自 5f5d898b 取回的 118 最终版，含 G11/G12）。

**未动**：`companion.py`（118 的修法**不改协议层**）、素材（零像素）、相机/取景/置顶契约、`_item_prop_present`。

---

## 2. 回归结果（五条回报② · 原样）

**改动前**（施工前基线确认）：

```
C:\Python311\python.exe code-quality-audit\regress\run_all.py
rc=0
合计：PASS=8621 FAIL=0  套件=197        （全部 IDENTICAL）
```

**改动后（第一次全量）**：`rc=1`，7 条 DIFF，逐条看 diff 全部是**回显数字**（详见 `_evidence/probe219_regress.txt`）：

| 套件 | PASS | DIFF 内容 |
|---|---|---|
| `round5_smoke` | 78→79 | 待导入模块数 78→79，多一行 `[ OK ] dr_choice`（合法上移） |
| `check182` | 32→32 | main.py 行号回显（8318/8323/8331/8401 → 8462/8467/8475/8545） |
| `check185` | 41→41 | main.py 行号回显（掷骰@7815/switch@7819/收尾@7822 → 7833/7837/7840） |
| `check186` | 33→33 | main.py 行号回显（build_props 调用 7687 → 7705） |
| `check190` | 57→57 | main.py 行号回显（18947 → 19130） |
| `check191` | 69→69 | main.py 行号回显（11232/11224 → 11415/11407） |
| `check195` | 23→23 | 「赋值的属性数」469→470（新增 `self._desktop_door_rects`） |

逐条核对后只重建这 7 条基线 + 新登记 `check118`（`--only … --update`，8 个键变化，其余 190 套件基线未动）。

**改动后（收尾全量）**：

```
C:\Python311\python.exe code-quality-audit\regress\run_all.py
rc=0
合计：PASS=8653 FAIL=0  套件=198        （198/198 IDENTICAL，0 DIFF）
```

`check118` 单跑：`结论：31 PASS / 0 FAIL`（A 屏幕几何 5 · B 帧钩子 4 · C 重建释放 2 · D 主体 1 · E 行为级 4 · G 选择框 11 · F 自检 3）。

---

## 3. 真机取证（五条回报③）

**环境**：`C:\Python311\python.exe src/main.py`，隔离库 `D:/_tmp/iso219gui`（真库 `D:/RalseiMemory` 复制件并清空其 `logs/`；`RALSEI_MEMORY_DIR=ISO`），真实 Windows 会话 2560×1600@150%。

| 步骤 | 时间 | 日志 / 现象（逐字，`_evidence/probe219_real_machine.txt`） |
|---|---|---|
| 启动就绪 | 02:48:53 | `灵魂就绪：灵魂 (2475, 1488) 24x24 速度上限 180px/s`；场景层第1帧 `view=(2560,1600) behind=4 obj数=4 前3个rect=[(1231, 0, 98, 124), (1231, 1476, 98, 124), (0, 690, 98, 220)]` |
| 宠物窗/焦点 | — | 宠物窗 `hwnd=77861342 rect=(2384,1374,2537,1478) 153×104 ex=0x80088`（**本次宠物窗口是 153×104 不是 218 的 42×88**；探针第一版按 42×88 筛⇒找不到窗，改成按标题 `'Ralsei Pet'` 轮询后成功——探针适配，非缺陷）；`force_fg` 后 `fg='Ralsei Pet'` |
| **Z#1** | 02:48:58 | `交互 ⇒ 门(obj_doorD)（本场景共 4 件可交互物；桌面门 D（宠物↔门 屏幕间距 516 px））：发生了`<br>`灵魂第一次到场景 ch1.hometown.town_mid ⇒ 按"宠物 + 原作偏移"出生`<br>`走动完成 ⇒ ch1.hometown.town_mid（家乡、家乡·town_mid）` → **切场景成功** |
| **Z#2** | 02:49:01 | `交互 ⇒ 可读物(obj_readable_room1)（本场景共 11 件可交互物；按灵魂位置选最近那件（距离 179 逻辑单位））：发生了` |
| **Z#3** | 02:49:04 | 同 Z#2 逐字 ⇒ `：什么也没发生` |
| **Z#4** | 02:49:07 | 同 Z#3 逐字 ⇒ `：什么也没发生` |

**截图**（`_evidence/real219_*.png`，1280×800 缩放件）：`01_boot.png`（启动四门贴边）、`02_after_z1.png`（Z#1 进 town_mid 后）、`03_after_z234.png`（Z#2~#4 后）。
- `02` 画面仍只有桌面壁纸（`ch1.hometown.town_mid` 的 `bg=None`，即 218 R3-c，**非本轮范围**）；宠物在右下角、对话气泡可见。
- 与 218 的差别只在 Z#2：**218 是「什么也没发生」→ 本轮是「发生了」**（旧门锁已被正确释放，可读物拿到锁）。

**离线隔离（offscreen 真 `RalseiPet()`，`D:/_tmp/iso219b`，800×600 离屏屏；`_evidence/probe219_offline.txt`）**：

| 验证 | 结果 |
|---|---|
| `_update_scene_layer()` 后 `_desktop_door_rects`（真实门屏幕 rect） | `{'desk_door_oneshot': (382,0,37,47), 'desk_door_niko_home': (382,553,37,47), 'desk_door_ut': (0,258,37,83), 'desk_door_deltarune': (770,278,30,43)}` |
| 把宠物窗分别摆到四门 rect 中心 → `_desktop_door_pick` | 四门各自选中正确字母 A / B / C / D（间距 0 px，OK×4） |
| 摆到 D 门 → 完整 `interact_scene_prop()` | `True`；`scene='ch1.hometown.town_mid'`；`locked=False holder=None myinteract=None dialog=None blocked=0`（旧锁被 `_rebuild_item_props` 释放） |
| town_mid 再按 Z（可读物） | `发生了`；`locked=True holder=('ch1.hometown.town_mid#14','readable') myinteract=3 dialog='str' blocked=0`；`holder.dialog_done()=False`；连续 5 次 `_tick_item_props()` 后仍 `locked=True` ⇒ **R2 复现** |

---

## 4. 关键日志行（五条回报④ · 逐字）

```
02:48:58 [INFO] ralsei_pet.__main__ — 交互 ⇒ 门(obj_doorD)（本场景共 4 件可交互物；桌面门 D（宠物↔门 屏幕间距 516 px））：发生了
02:48:58 [INFO] ralsei_pet.__main__ — 走动完成 ⇒ ch1.hometown.town_mid（家乡、家乡·town_mid）
02:49:01 [INFO] ralsei_pet.__main__ — 交互 ⇒ 可读物(obj_readable_room1)（本场景共 11 件可交互物；按灵魂位置选最近那件（距离 179 逻辑单位））：发生了
02:49:04 [INFO] ralsei_pet.__main__ — 交互 ⇒ 可读物(obj_readable_room1)（本场景共 11 件可交互物；按灵魂位置选最近那件（距离 179 逻辑单位））：什么也没发生
```
离线：`interact_scene_prop -> True scene='ch1.hometown.town_mid' | locked=False holder=None ... blocked=0`；
`interact_scene_prop -> True scene='ch1.hometown.town_mid' | locked=True holder=('ch1.hometown.town_mid#14', 'readable') myinteract=3 dialog='str' blocked=0`；`holder.dialog 值类型=str 真值=True dialog_done=False`；5 次 `_tick_item_props()` 后 `locked=True`。

---

## 5. 本轮不做的 / 已排除

| 项 | 状态 |
|---|---|
| **R2（X2）**：`_item_prop_present` 返回 `text`（str）⇒ `dialog_done()` 恒 False ⇒ 可读物/存档点/可拾取/调查物/招牌交互一次后仍占死锁 | **未改**（方案未覆盖；218 §6 X2 有两解：真 handle 或气泡收尾释放；影响用户可见行为 ⇒ 等批） |
| R3-a OneShot INIT/Start 0 门 prop；R3-b `_worlds.json` 跨作品 unknown；R3-c `ch1.hometown.*` bg=None；R3-d `travel_to_scene('电脑桌面')` 别名 | 未改（218 既定另立轮） |
| `companion.py` 协议层 | 未动（118 修法不依赖它） |
| 素材像素 / `WindowStaysOnTopHint` / 320×240 相机 / 取景 `_virtual_screen_rect` / `floor_visible_contains` / `data_store` 入口 | 未动 |
| `_niko_home_ask` 的 G 段真机弹窗视觉 | 离线行为级由 `check118` G8~G12 验（按键/默认项/气泡让位），真机人工弹窗未做 |

---

## 6. 五条回报⑤ · 遗留问题 + 下一轮

1. **改了哪些文件 / 函数 / 行数**：`main.py`（`_rebuild_item_props` 前释放旧锁、`interact_scene_prop` 加 `_desktop_door_pick` 接线与桌面 `actor='pet'`、新增 `_pet_screen_rect` / `_desktop_screen_doors` / `_desktop_door_pick` / `_tick_item_props`、`update_movement` 挂 `_tick_item_props()`、`_rewrite_desktop_door_rects` 写 `_desktop_door_rects`、`_niko_home_ask` 改 `dr_choice.choose`）**+203/-20**；新增 `ralsei_pet/modules/dr_choice.py` **294 行**；`run_all.py` +26；`baseline.json` +14/-8。
2. **回归**：改动前 `合计：PASS=8621 FAIL=0  套件=197`；改动后 `合计：PASS=8653 FAIL=0  套件=198`（**198/198 IDENTICAL**；中途 7 条回显类 DIFF 已逐条核对后 `--update`，见 §2）。
3. **截图 + 关键数值**：`_evidence/real219_01_boot.png`、`real219_02_after_z1.png`、`real219_03_after_z234.png`；宠物窗 `(2384,1374,2537,1478)` 153×104；Z#1 门 D 间距 516 px；离线 `_desktop_door_rects` 四门 rect 与四门选对 A/B/C/D（0 px）。
4. **关键日志行**：见 §4。
5. **遗留问题 + 下一轮建议**：
   - **R2 仍在（本轮最大遗留）**：真机 Z#2 可读物「发生了」之后 Z#3/#4 又「什么也没发生」，离线坐实 `dialog='str'`、`dialog_done=False`、5 次 tick 不释放。**建议第220轮 = X2**：`main._item_prop_present`（及按需 `item_interact` 对应 Prop）改成"会话柄"语义——气泡真正结束/关闭后 `dialog_done()` 为真（或气泡收尾处显式释放该 prop），然后 `_tick_item_props` 的 `update` 才能解锁；改完按本套 `exp219_*.py` 复测：预期 Z#3 仍选可读物「发生了」（不再「什么也没发生」），且**再往后不再全灭**；全量回归须 IDENTICAL。
   - 真机连按 Z 在 town_mid 只会重复命中"离灵魂最近"的可读物（射线打不中房间四角门）——要真机验 C/D/X/W 四门，需先把宠物/灵魂走到门旁，属验证方法（非本轮缺陷）；离线已用真 `interact_scene_prop()` 验 D 门成功。
   - R3-a/b/c/d 仍挂账（OneShot 0 门、`_worlds.json` unknown、`town_mid` 无背景、`'电脑桌面'` 别名）。
   - 真库 `npc_life.json` 33 条旧越界未清（216 遗留，下次真实启动首拍自动清）；真库 `logs/ralsei_pet.log` 在本次全量回归期间被既有非隔离套件 `check162` 追加了几行警告（与 219 改动无关，`RALSEI_MEMORY_DIR` 环境变量直指 D 盘时它照写）。
