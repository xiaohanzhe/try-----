# 第220轮 · 修 R2：`_item_prop_present` 返回对话句柄（`_ItemBubbleHandle`）· 执行

> 类型：**执行轮**（用户 2026-12-27 「继续，对了，你可以实际验证一下的，我要睡了」⇒ 自主按第218轮方案 **X2** 落地并真机 + 离线实测）。
> 依据：`report218.md` §4 R2 / §6 X2 ＋ `report219.md` §6（真机 Z#2「发生了」后 Z#3/#4 又「什么也没发生」，离线坐实 `dialog='str'`、`dialog_done=False`）。
> 证据：`_evidence/probe220_real_machine.txt`、`probe220_offline.txt`、`regress220_before/after1/update/after2.txt`、`real220_01_boot.png` / `real220_02_after_z1.png` / `real220_03_after_z234.png`（1280×800）。
> 探针（未进仓库）：`D:/_tmp/exp220_gui.py`（真机，隔离库 `D:/_tmp/iso220gui`）、`D:/_tmp/exp220_off2.py`（离线 `D:/_tmp/iso220d`，offscreen）、`D:/_tmp/diag220.py`（翻页队列诊断）。

---

## 0. 一句话结论

第218/219轮遗留的 **R2 修掉了**：`_item_prop_present` 不再返回台词原文（非空 str 恒真 ⇒ `dialog_done()` 恒 False ⇒ 全局交互锁只拿不放），改为返回 **`_ItemBubbleHandle` 对话句柄** —— 这句话还在展示（打字中/流式中/排在旁白页后且翻页计时在走）为真，展示完/被别的说话挤掉/被新提示顶掉/气泡收起即判假，`_tick_item_props()` 的 `update(0.03)` 随即释放锁。
**真机复测：Z#1 桌面门 D → `ch1.hometown.town_mid`；Z#2 可读物「发生了」；Z#3 仍「发生了」；Z#4 仍「发生了」**（219 轮 Z#3/#4 是「什么也没发生」）。全量回归 **199 套件 / 199 IDENTICAL / PASS=8683 / FAIL=0**（新增 `check220` 30 条）。

---

## 1. 改了哪些文件 / 函数 / 行数（五条回报①）

| 文件 | 改动 | 行数 |
|---|---|---|
| `ralsei_pet/src/main.py` | 见下表 3 处 | **+98 / -3** |
| `code-quality-audit/regress/run_all.py` | `SUITES` 末尾登记 `check220`（`offscreen: True`） | +24 |
| `code-quality-audit/regress/baseline.json` | 新登记 `check220`（30/0）+ 6 条回显类基线重建（`check182/185/186/190/191/195`） | +12 / -6 |
| `code-quality-audit/第220轮-修R2对话句柄/_tools/check220.py` | **新增**回归锁（30 条判据） | 新增 |
| `code-quality-audit/第220轮-修R2对话句柄/report220.md` | 本文件 | 新增 |
| 同目录 `_evidence/` | 4 文本 + 3 截图（1280×800） | 新增 |

**`main.py` 的 3 处：**

| # | 位置（当前行号） | 改法 |
|---|---|---|
| 1 | 新增模块级类 `_ItemBubbleHandle(object)`（L1141，`class RalseiPet` 之前） | `__slots__=('_ui','_seq','_text','_box')`；`__bool__`：① 世代盒 `_box[0] != _seq` ⇒ False（被新提示顶掉）；② `ui is None` ⇒ False；③ `ui.typing_text != 这句` ⇒ False（被别的说话/用户回显挤掉）；④ `is_typing` 或 `_streaming` ⇒ True；⑤ `_typing_page > _page_idx`（排在旁白页后还没轮到）⇒ 看 `_page_timer.isActive()`；否则 False（展示完）。`__str__` 返回原文（日志/旧用法兼容）；`__repr__` 回显 seq/alive。**只持世代盒，不持宿主**（不造 pet→prop→handle→pet 循环引用） |
| 2 | `_item_menu_message()`（L7854 起） | 弹提示**之前**把 `self._item_bubble_seq`（单元素 list 世代盒，缺则建 `[0]`）+1 ⇒ 旧句柄立刻失效（被新提示顶掉的老对话算已结束） |
| 3 | `_item_prop_present()`（L7879 起） | 调 `_item_menu_message(text)` 后**返回 `_ItemBubbleHandle(dialogue_ui, seq, text, seq_box=box)`**（不再 `return text`）；气泡弹不出（异常被 `_item_menu_message` 记日志吞掉）⇒ `typing_text != text` ⇒ 句柄判假 ⇒ `on_interact` 如实返 False「什么也没发生」 |

**为什么判据是"这句话还在展示"而不是"气泡 `isVisible()`"**：
- 气泡是**旁白式字幕**（`AUTO_HIDE_MS=20s` 才收起），Z 键不推进/不关闭它；若拿 20s 的可视期当锁期，读一次告示后 20 秒内 Z 全是「什么也没发生」—— 用户要的是「下一次 Z 仍可用」。
- 也不拿 `dialogue_ui.isVisible()` 当唯一判据：离屏（offscreen，无真实窗口）宿主里 `isVisible()` 恒 False，会把"交互发生了"判成 False（不太可行）。
- 选中「打字机打完 + 轮到它那一页」为"展示完"：既守住「文字还在打时别再触发一次交互」（原作 Z 在文本未打完时也是推进文本而非开新交互），又让文本一打完（兜底台词 18 字 ≈0.63s）锁就释放。`stop_typing()`（X 键跳过/点击跳过/`hide_dialogue()`）立即判假；被新消息顶掉/被别的说话挤掉也立即判假。

**未动**：`item_interact.py`（契约本来就是 `present(text, actor) -> handle`，零改动）、`companion.py`（协议层 `dialog_done()=not self.dialog` 原样）、`dialogue_ui.py`（零改动）、素材（零像素）、相机/取景/置顶契约。

---

## 2. 回归结果（五条回报② · 原样）

**改动前**（施工前基线确认）：

```
C:\Python311\python.exe code-quality-audit\regress\run_all.py
RC=0
合计：PASS=8653 FAIL=0  套件=198        （198/198 IDENTICAL）
```

**改动后（第一次全量）**：`RC=1`，`PASS=8682 FAIL=1 套件=199`；逐条核对：

| 套件 | 结果 | 原因 |
|---|---|---|
| `check220`（新） | BASELINE | 新套件尚未固化进 `baseline.json` |
| `check81` | 51 PASS / **1 FAIL**（G5） | G5「新套件必须已固化进基线」报 `缺=['check220']` —— 即上一条的后果，不是产品红 |
| `check182` | DIFF（0 FAIL） | 行号回显位移（`travel/divert/resolve/commit`: 8462→8557 等） |
| `check185` | DIFF（0 FAIL） | 行号回显位移（掷骰/switch/收尾 7833→7928 等） |
| `check186` | DIFF（0 FAIL） | 行号回显位移（`_scene_prev` 预声明 1812→1883、`prev=` 7705→7776） |
| `check190` | DIFF（0 FAIL） | 行号回显位移（`sink=` 19130→19225） |
| `check191` | DIFF（0 FAIL） | 行号回显位移（本体/场景 11415→11510 等、camera/cached 4658→4729 等） |
| `check195` | DIFF（0 FAIL） | 「赋值的属性数」470→475（新增 `_ItemBubbleHandle` 的 4 个 `self._*` + `self._item_bubble_seq`） |

⇒ 只重建这 7 个键（`--only check220 --only check182 --only check185 --only check186 --only check190 --only check191 --only check195 --update`；`check190` 子串同时命中 `check190b`，其输出未变、重录一致）。

**改动后（收尾全量）**：

```
C:\Python311\python.exe code-quality-audit\regress\run_all.py
RC=0
合计：PASS=8683 FAIL=0  套件=199        （199/199 IDENTICAL，0 DIFF）
```

`check220` 单跑：`结论：30 PASS / 0 FAIL`（A 接线 AST 6 · B 句柄语义 10 · C 端到端 5 · D 方法体接线 4 · E 守卫 2 · F 自检 2 + F1）。

---

## 3. 真机取证（五条回报③）

**环境**：`C:\Python311\python.exe src/main.py`，隔离库 `D:/_tmp/iso220gui`（真库 `D:/RalseiMemory` 复制件并清空其 `logs/`；`RALSEI_MEMORY_DIR=ISO`），真实 Windows 会话 2560×1600@150%，`D:/_tmp/exp220_gui.py`（与 219 同一套流程：按标题 `'Ralsei Pet'` 找窗 → `force_fg` → 合成 `VK_Z` → 抓日志 + 截图）。

| 步骤 | 时间 | 日志 / 现象（逐字，`_evidence/probe220_real_machine.txt`） |
|---|---|---|
| 启动就绪 | 03:11:56 | `灵魂就绪：灵魂 (2475, 1488) 24x24 速度上限 180px/s；灵魂场景位置 0 个：` |
| 宠物窗/焦点 | — | 宠物窗 `hwnd=98243360 rect=(2389,1371,2542,1475)` 153×104 `ex=0x80088`；`force_fg: (True, True, False)` ⇒ `fg='Ralsei Pet'`（0.5s 后仍为 `'Ralsei Pet'`） |
| **Z#1** | 03:12:01 | `交互 ⇒ 门(obj_doorD)（本场景共 4 件可交互物；桌面门 D（宠物↔门 屏幕间距 513 px））：发生了`<br>`灵魂第一次到场景 ch1.hometown.town_mid ⇒ 按"宠物 + 原作偏移"出生`<br>`走动完成 ⇒ ch1.hometown.town_mid（家乡、家乡·town_mid）` → **进世界成功** |
| **Z#2** | 03:12:05 | `交互 ⇒ 可读物(obj_readable_room1)（本场景共 11 件可交互物；按灵魂位置选最近那件（距离 181 逻辑单位））：发生了` |
| **Z#3** | 03:12:07 | 同上逐字 ⇒ `：发生了`（**219 轮此处是「什么也没发生」**） |
| **Z#4** | 03:12:10 | 同上逐字 ⇒ `：发生了` |

**截图**（`_evidence/real220_*.png`，1280×800 缩放件，原件在 `D:/_tmp/ev220/`）：
- `real220_01_boot.png`：启动桌面四边门可见；
- `real220_02_after_z1.png`：Z#1 后（town_mid，bg 仍 None ⇒ 画面仍是壁纸，R3-c 另立轮）；
- `real220_03_after_z234.png`：Z#2~#4 后 —— 宠物在右下世界区，对话气泡显示 `RALSeI: * 上面写着些什么，但字迹已经模糊了。`（可读物兜底正文），证明 Z#3/#4 的反复交互真的各有一次新的「发生了」并重新弹了气泡。

**关键数值**：宠物窗 `(2389,1371,2542,1475)` 153×104；Z#1 门 D 桌面间距 513 px；Z#2~#4 选中可读物距离 181 逻辑单位（逐字相同 ⇒ 同一目标连读三次）；进程退出 `exit 1` 为探针 `terminate()` 返回码（非崩溃，无 traceback）。

---

## 4. 离线隔离验证（`_evidence/probe220_offline.txt`，`D:/_tmp/exp220_off2.py`，offscreen 真 `RalseiPet()`）

先 pump 4s 等开场自动台词（`工作了一段时间，该休息一下啦！`）打完（避免下一条排进同轮翻页队列），再走真路径：

| 步骤 | 结果（逐字） |
|---|---|
| 1) 桌面推 D 门 | `interact_scene_prop -> True scene='ch1.hometown.town_mid' \| locked=False holder=None ... blocked=0` |
| 2) town_mid 读可读物（第1次 Z） | `interact_scene_prop -> True \| locked=True holder=('ch1.hometown.town_mid#14','readable') myinteract=3 dialog=_ItemBubbleHandle bool=True blocked=0`；`isinstance(handle)=True repr="<_ItemBubbleHandle seq=1 alive=True text='* 上面写着些什么，但字迹已经模糊了。'>"`；`dialog_done=False is_typing=True` |
| 3) 正在打字：tick ×5（负控制） | `5 次后 \| locked=True holder=… myinteract=3 dialog=_ItemBubbleHandle bool=True blocked=0`（**不提前放锁**） |
| 4) X 跳过打字 `stop_typing()` | `stop_typing 后：is_typing=False 旧句柄 bool=False dialog_done=True`；`tick 后 \| locked=False holder=None myinteract=None dialog=None blocked=0` |
| 5) 冷却走完 + 隔 1.7s ⇒ 第2次 Z | `interact_scene_prop -> True \| locked=True holder=('ch1.hometown.town_mid#14','readable') myinteract=3 dialog=_ItemBubbleHandle bool=True`；新句柄 `seq=2` |
| 6) 不跳过、自然打完（pump 1.5s） | `pump 后：is_typing=False typing_text='* 上面写着些什么，但字迹已经模糊了。' 旧句柄 bool=False dialog_done=True`；`tick 后 \| locked=False holder=None ...` |
| 7) 第3次 Z 后被新提示顶掉 | `第3次 Z -> True \| locked=True holder=… dialog=_ItemBubbleHandle bool=True`；`_item_menu_message('（新的一条提示）')` 后 `旧句柄 bool=False dialog_done=True`；`tick 后 \| locked=False holder=None ...` |

**翻页队列边角（非缺陷，记录备查）**：`dialogue_ui` 同轮（`TURN_GAP_SECONDS=1.5s` 内）的连续消息会排进 `_pages`（`PAGE_DWELL_MS=2s` 翻一页）；若可读物的这条恰好排在前一条同轮消息后面，句柄会在"排队 + 翻到它 + 打完"这段展示期内保持真（锁不放），排完即判假释放 —— 这是「对话还在展示」的正确语义，不是新的死锁（`diag220.py` 实测：排队消息 2s 后开打、打完即 `locked=False`；隔 >1.5s 的角色是新轮，直接开打）。

---

## 5. 关键日志行（五条回报④ · 逐字）

```
03:12:01 [INFO] ralsei_pet.__main__ — 交互 ⇒ 门(obj_doorD)（本场景共 4 件可交互物；桌面门 D（宠物↔门 屏幕间距 513 px））：发生了
03:12:01 [INFO] ralsei_pet.__main__ — 走动完成 ⇒ ch1.hometown.town_mid（家乡、家乡·town_mid）
03:12:05 [INFO] ralsei_pet.__main__ — 交互 ⇒ 可读物(obj_readable_room1)（本场景共 11 件可交互物；按灵魂位置选最近那件（距离 181 逻辑单位））：发生了
03:12:07 [INFO] ralsei_pet.__main__ — 交互 ⇒ 可读物(obj_readable_room1)（本场景共 11 件可交互物；按灵魂位置选最近那件（距离 181 逻辑单位））：发生了
03:12:10 [INFO] ralsei_pet.__main__ — 交互 ⇒ 可读物(obj_readable_room1)（本场景共 11 件可交互物；按灵魂位置选最近那件（距离 181 逻辑单位））：发生了
```
离线：`interact_scene_prop -> True | locked=True holder=('ch1.hometown.town_mid#14','readable') myinteract=3 dialog=_ItemBubbleHandle bool=True blocked=0`；`stop_typing 后：is_typing=False 旧句柄 bool=False dialog_done=True`；`tick 后 | locked=False holder=None myinteract=None dialog=None bool=None blocked=0`。

---

## 6. 本轮不做的 / 遗留

| 项 | 状态 |
|---|---|
| R3-a OneShot `mainline.INIT` / `Start` 0 门 prop | 未改（需先定口径：连接器名是否当门建 `DoorProp`，还是补 `obj_door*` 数据；另立轮） |
| R3-b `_worlds.json` 跨作品 `unknown`（oneshot/ut/uty/outertale） | 未改（另立轮） |
| R3-c `ch1.hometown.*` `bg=None` | 未改（截图 02/03 可见画面仍是壁纸；另立轮） |
| R3-d `travel_to_scene('电脑桌面')` 别名缺失 | 未改（菜单用 `'desktop'` 正常） |
| `dialogue_ui` 同轮翻页排队（2s/页） | 未改（既有设计；句柄已按"还在展示"正确等待，非死锁） |
| `item_interact.py` / `companion.py` / `dialogue_ui.py` | 未动 |
| 素材像素 / `WindowStaysOnTopHint` / 320×240 相机 / 取景 `_virtual_screen_rect` / `floor_visible_contains` / `data_store` 入口 | 未动 |
| 真机在 town_mid 连按 Z 只命中"离灵魂最近"的可读物 | 验证方法限制（射线打不中房间四角门）；四门真机验证需先把宠物/灵魂走到门旁 |
| 真库 `npc_life.json` 33 条旧越界；真库 `logs/ralsei_pet.log` 被既有非隔离套件 `check162` 在回归期间追加的行 | 216/219 已登记，本轮未碰（隔离库 `D:/_tmp/iso220*` 未写真库业务数据） |

---

## 7. 五条回报⑤ · 遗留问题 + 下一轮建议

1. **改了哪些文件 / 函数 / 行数**：`ralsei_pet/src/main.py` **+98 / -3**（新增模块级 `_ItemBubbleHandle`（L1141）；`_item_menu_message`（L7854）推进世代盒；`_item_prop_present`（L7879）返回句柄）；`code-quality-audit/regress/run_all.py` +24（登记 `check220`）；`code-quality-audit/regress/baseline.json` +12/-6（`check220` + 6 条回显类）；新增 `code-quality-audit/第220轮-修R2对话句柄/_tools/check220.py`（30 条）与 `report220.md` + `_evidence/`。
2. **回归**：改动前 `合计：PASS=8653 FAIL=0  套件=198`；改动后首遍 `PASS=8682 FAIL=1 套件=199`（`check81` G5 报 `check220` 未固化 + 6 条回显 DIFF）⇒ 只重建 7 个键 ⇒ 收尾全量 `合计：PASS=8683 FAIL=0  套件=199`（**199/199 IDENTICAL，0 DIFF**）；`check220` 30 PASS / 0 FAIL。
3. **截图 + 关键数值**：`_evidence/real220_01_boot.png` / `real220_02_after_z1.png` / `real220_03_after_z234.png`（1280×800）；宠物窗 `(2389,1371,2542,1475)` 153×104；Z#1 桌面门 D 间距 513 px；Z#2~#4 可读物距离 181 逻辑单位（三次逐字相同）；离线句柄 `seq=1/2/3`、`locked` 状态见 §4。
4. **关键日志行**：见 §5（Z#2/Z#3/Z#4 三次 `可读物(obj_readable_room1) … ：发生了`，219 轮 Z#3/#4 为「什么也没发生」）。
5. **遗留问题 + 下一轮建议**：
   - **X2 已落地且真机证实**：读可读物之后下一次 Z 仍可用，连按不再全灭；R2 关闭。
   - **下一轮建议按路线图做 X3（OneShot 0 门）或 X4（`_worlds.json` / `ch1.hometown.*` bg）**：这两条都涉及**口径裁定 + 数据补齐**（X3 要定"连接器名是否当门建 prop"还是补 `obj_door*` 数据；X4 要补跨作品世界归属与 hometown 背景图，涉及素材零像素改红线 ⇒ 需先裁定），建议先做 **X3 口径确认**（A 门进 OneShot 后能逐门走），再做 X4。
   - 路线图其余仍挂账：202（本体立绘消失/尺寸异常，诊断轮）、208（AI 探活与降级提示）、209（声音 SE vs TTS，等裁定）、210（`open_browser` 裁定 + 收尾）、217 F1（记忆回溯兜底，待批）。
   - 真库 `npc_life.json` 33 条旧越界（216 遗留，下次真实启动首拍自动清）、真库日志被非隔离 `check162` 追加（既有行为，本轮未碰）。
