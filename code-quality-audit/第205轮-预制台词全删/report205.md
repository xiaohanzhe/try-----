# 第205轮 · 预制台词全删（躲猫猫桌面闸）报告

## 结论

| 改动点 | 内容 | 状态 |
|---|---|---|
| hide_controller.py | 躲猫猫非桌面拒绝路径从 `speak_event("hide_seek_not_desktop", pool=[...])` 改为直接 `dialogue_ui.add_dialogue + show_dialogue` | ✅ 已改 |
| event_speech.py | `EVENT_TIERS` / `EVENT_DIRECTIVES` 删除 `hide_seek_not_desktop` 登记（含注释） | ✅ 已改 |
| check52b.py A6/A7/A8 | `_NEW_KINDS` 删 `hide_seek_not_desktop`（8→7），A6/A7 标题「8 个」→「7 个」，A8 不动 | ✅ 已改 |
| check52b.py D1/D4/D7 | 判据从 `speak_event` 桩演进为 `dialogue_ui.calls` 桩，`_StubDialogueUI` 用实例属性 `self.calls` | ✅ 已改 |

范围说明：本轮**只删躲猫猫桌面闸这一处**。`energy_hunger.py` 里 `rest_start`/`eat_start` 两处 `pool=[...]` 属历史口径，不在本轮方案范围内，保持不动。

## 一、改动明细

### 1. `ralsei_pet/modules/hide_controller.py`（+7/-5）

拒绝路径（`start_hide_and_seek_game` 内非桌面分支）：

```python
# 改前
self.speak_event(
    "hide_seek_not_desktop",
    pool=["这里不是桌面呀，等我们回到桌面上再玩躲猫猫好不好？"],
    face="confused")

# 改后
self.dialogue_ui.add_dialogue(
    "ralsei", "这里不是桌面呀，等我们回到桌面上再玩躲猫猫好不好？", "confused")
self.dialogue_ui.show_dialogue()
```

这是「为什么没反应」的**功能说明**（不是闲聊），与 `energy_hunger` 里 `rest()`/`eat()` 的拒绝原因同一口径：直接经 `dialogue_ui` 弹出，不再走 `speak_event` 的 `pool` 罐头兜底。防御性 `try/except` 保留，异常提示改为「宿主没接 dialogue_ui 也不能炸」。

### 2. `ralsei_pet/modules/event_speech.py`（-5 行）

- `EVENT_TIERS`：删除 `"hide_seek_not_desktop": TIER_AI` 及其上方 3 行注释（「—— 第四批（第52轮）：躲猫猫的"桌面闸"拒绝说明 ——」等）。
- `EVENT_DIRECTIVES`：删除 `"hide_seek_not_desktop": "（主人想和你玩躲猫猫，可你们现在不在桌面上。）"`。

grep 核验：`hide_seek_not_desktop` 在两文件中零残留。

### 3. `code-quality-audit/第52轮-对话与人味收口/_tools/check52b.py`（dialog_clean52 套件，+27/-25）

- `_NEW_KINDS`：删除 `"hide_seek_not_desktop"`（8 个 → 7 个）。
- A6 标题「8 个新事件名…」→「7 个新事件名…」；A7 标题同改；A8 本身不动。
- D1：判据从查 `hide_seek_not_desktop` 改为查 `这里不是桌面呀`（源码级，仍 `current_scene` + `return False`）。
- 新增 `_StubDialogueUI` 类：`__init__` 里 `self.calls = []`（**实例属性**，保证 `_h1.dialogue_ui` / `_h2.dialogue_ui` 各自独立），`add_dialogue` 记录调用、`show_dialogue` pass。
- `_make_host`：移除 `speak_event` 桩与 `calls` 闭包，改挂 `h.dialogue_ui = _StubDialogueUI()`，返回值由 `(h, calls)` 改为单值 `h`。
- `_h1, _c1 =` → `_h1 =`；`_h2, _c2 =` → `_h2 =`。
- D4：判据改 `len(_h1.dialogue_ui.calls) == 1 and '这里不是桌面呀' in _h1.dialogue_ui.calls[0]['text']`。
- D7：判据改 `len(_h1.dialogue_ui.calls) == 1 and len(_h2.dialogue_ui.calls) == 0`（恒真判据自查，防空跑）。

单跑 `check52b.py`：PASS=25 FAIL=0。

### 4. `code-quality-audit/regress/baseline.json`（哨兵值刷新）

4 个套件 sha256 更新（均为哨兵值，非断言逻辑变化）：

- `check188`（event_speech.py 行号回显，删除 5 行后 `_rescue_voice` 等行号 1087→1082）
- `check189`（event_speech.py 行号回显，同上）
- `check194`（event_speech.py 源码 sha1 回显）
- `dialog_clean52`（A6/A7 标题、D1/D4/D7 判据文本演进）

## 二、回归

- **首跑**：4 个 DIFF，全部属于两类——「断言演进（dialog_clean52）」+「哨兵值（check188/189/194）」，无方案外 FAIL/DIFF。
- **刷基线**：`--only dialog_clean52 --only check188 --only check189 --only check194 --update`，PASS=106 FAIL=0。
- **终跑**：`合计 PASS=8571 FAIL=0 套件=196`，全 IDENTICAL，无【问题】段。

## 三、EOL 核验

三文件（`hide_controller.py` / `event_speech.py` / `check52b.py`）均纯 LF，全程用 Edit 工具编辑。`git status` 的「LF will be replaced by CRLF」是 `core.autocrlf=true` 的 Git 配置警告，实际工作区文件仍为纯 LF（已用 Python 字节统计 + `git show HEAD:` 双向核验，HEAD 中亦为纯 LF，未破坏 EOL）。

## 四、遗留 + 下一步

1. **真机手动复测**：躲猫猫非桌面拒绝说明改为直接 `dialogue_ui` 弹出，建议真机确认：非桌面触发躲猫猫 → 对话气泡正常弹出「这里不是桌面呀…」且不炸。
2. `energy_hunger.py` 的 `rest_start`/`eat_start` 两处 `pool=[...]` 罐头兜底仍在（属历史口径），若后续要「预制台词**全删**」，需单独一轮裁定是否一并迁到 `dialogue_ui` 直弹。
