# 第203轮 · 输入框三 bug 诊断与修复报告

## 结论速览

| Bug | 现象 | 状态 |
|---|---|---|
| 1 | 粘贴一次出两份 | **取证完成，未修**：根因指向中文输入法（IME），待真机复现定修法 |
| 2 | 提交后不清空 | **已修**：`clear()` 后重置 IME 预编辑缓冲 |
| 3 | 长文本与角色重叠 | **已修**：对话框贴宠物头顶定位，不再盖住桌宠本体 |

提交：`660dc1c7`（`main` → `origin/local-203`，双向一致已核验）。

## 一、诊断结论

### Bug1「粘贴一次出两份」—— 根因不在代码，指向 IME

- 全仓 `insertFromMimeData` / `QClipboard` / `clipboard()` / `QShortcut` **零命中**，`eventFilter` 只拦回车和 X 键，Ctrl+V 走 Qt 默认粘贴只插一次。
- 独立探针实测：`te.paste()` 与 `QTest` 发 Ctrl+V 均 `textChanged=1` 次、内容恰一份、`等于两份=False`。
- ⇒ 排除「代码级双发」，最可能是中文输入法（拼音）下粘贴触发「IME 内部处理 + Qt 默认粘贴」两次，或 IME 组合态把一次粘贴 commit 两遍。与 Bug2 同源（都是 IME 预编辑缓冲不随 Qt 控件清空/不参与控件粘贴计数）。

### Bug2「提交后不清空」—— IME 预编辑回灌

- `send_message` 里 `self.input_field.clear()` **本来就存在**（L2722），且全仓无「清空后再回填」代码（`textChanged` 只连了 20s 倒计时定时器）。
- ⇒ 唯一能解释「发完字还在」的机制：`QTextEdit.clear()` 只清文档、不清中文输入法的组合串，拼音串在 `clear()` 后又被 IME commit 回来。

### Bug3「长文本与角色重叠」—— 函数名与实现不符（结构性）

- 「角色」= Ralsei 桌宠本体（代码佐证：头像 `face_label` 在左侧独立列，与正文分栏，物理上叠不到；而对话框是独立置顶工具窗，贴屏幕底部会压住站在底部的桌宠）。
- `_position_above_ralsei` 名字叫「贴 ralsei 上方」，实际只做屏幕底部居中，从不读宠物位置。

## 二、修复内容

仅改 `ralsei_pet/modules/dialogue_ui.py` 两处（+31/−3 行，保持 CRLF）：

1. `send_message`：`clear()` 后追加
   ```python
   try:
       from PyQt5.QtGui import QGuiApplication
       QGuiApplication.inputMethod().reset()
   except Exception:
       pass
   ```
2. `_position_above_ralsei`：优先读 `self.parent.frameGeometry()`（宠物本体矩形，实测 `153×104` 动画帧），
   对话框底边贴宠物头顶上方 4px（`bottom_y = pet_geom.top() - 4 - dh`），拿不到宠物矩形时退回原「屏幕底部居中」，加水平 clamp 不出屏。
   保留 `_user_moved`（用户拖过不自动定位）与 `_last_anchor_pos` 去重。

> ⚠️ 执行时发现方案初稿公式漏 `- dh`（`bottom_y` 变量实为左上角 y），已由执行方（Flash）在真机取证时抓出并修正，修正前后对比如下：
> - 修正前：框顶贴在宠物头顶上方 4px → 框向下延伸，垂直重叠 232px；
> - 修正后：框底边贴宠物头顶上方 4px → `OVERLAP=False`，`GAP=4px`。

## 三、回归

```
合计：PASS=8571 FAIL=0  套件=196
```
全 IDENTICAL / FAIL=0。`check192`/`check194` 两个哨兵套件因被测源码 sha1 与行号变化，按既定流程 `--update` 刷新了基线（**只刷哨兵值，零断言逻辑改动**），`baseline.json` 随提交。

## 四、证据（`_evidence/`）

- `dialog_position_203.png`（全屏同框，646KB）—— 修正后：`DUI_BOTTOM=1370  PET_TOP=1374  OVERLAP=False  GAP=4`
- `dialog_self_203.png` / `pet_self_203.png`（对话框 / 宠物各自自截）
- `paste_probe_203.txt`（Bug1 探针完整输出，已进 git）

> 说明：`_evidence/*.png` 按 `.gitignore`（第 98 轮加的规则）**只留本地、不进 git**，避免二进制截图撑爆仓库；文本证据进 git。

## 五、遗留 + 下一步

1. **Bug1 未修**：需在真机用中文输入法复现「粘贴一次出两份」，确认是 IME 双提交后，再定修法（候选：重写 `insertFromMimeData` 去重 / 粘贴前 `reset()` IME）。本轮只取证、不改。
2. **Bug2 是假设根因**：代码层面已排除其他可能，但「发完字还在」是否真为 IME 预编辑回灌，仍需用户真机确认（中文输入法下发送后应彻底清空）。
3. 下一轮建议：204（菜单两 bug）或先闭环 Bug1。
