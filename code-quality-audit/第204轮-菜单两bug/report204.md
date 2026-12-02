# 第204轮 · 菜单两 bug 修复报告

## 结论

| Bug | 现象 | 状态 |
|---|---|---|
| Esc 关不掉 | 全局热键开菜单后按 Esc 无反应 | ✅ 已修（开菜单抢焦点 + 根页 Esc 关闭） |
| Enter 进「道具」无反应 | 按 Enter 进不去道具页 | ✅ 已修（同上，焦点修复后 Enter 正常） |

提交：`1b9d69b4`（`main` → `origin/local-204`，双向一致已核验）。

## 一、根因

两个 bug 同一个主因 + 一个次因：

- **主因 = 键盘焦点**：菜单（`ItemMenuUI`）与宠物（`RalseiPet`）都是 `Qt.FramelessWindowHint | Qt.Tool` 窗口。经全局热键 `Ctrl+Alt+S` 开菜单时，`show_frame` 只 `show()+raise_()`、不抢焦点，而 `Qt.Tool` 的 `show()` 默认不夺焦点 ⇒ 宠物和菜单都没键盘焦点 ⇒ Esc/Enter/方向键全漏进用户正在用的别的程序。菜单按键处理有两处（`ItemMenuUI.keyPressEvent` 需菜单焦点、`RalseiPet.keyPressEvent` 需宠物焦点），两处都没焦点就都不触发。
- **次因（只影响 Esc）= 根页 cancel 空操作**：`item_menu.key()` 里只有 `'menu'`（S/Ctrl+Alt+S）会 `close()`；根页 `_key_root` 不处理 `'cancel'`，所以即便有焦点，Esc 在根页也是空操作。

## 二、修复

两处、各一个函数，纯插入（零重写，EOL 未破坏）：

1. `ralsei_pet/src/main.py` `toggle_item_menu()`（+8 行）：`handle_key('menu')` 后，若菜单已打开则 `self.raise_()` + `self.activateWindow()` 抢焦点（try/except 包裹）。
2. `ralsei_pet/modules/item_menu.py` `key()`（+3 行）：`if k == 'menu'` 分支后新增 `if k == 'cancel' and self.page == PAGE_ROOT: return self.close()`。

## 三、回归

- 基线：`合计 PASS=8571 FAIL=0 套件=196`，全 IDENTICAL。
- 改后：4 个哨兵套件 DIFF（check182/185/190/191），全部是 main.py 插入 8 行导致的**纯行号位移（+8）**，零断言逻辑变化；逐个 `--update` 刷基线（只刷哨兵值）。
- 终跑：全 IDENTICAL / FAIL=0。

## 四、证据（`_evidence/`）

- `menu_probe_204.txt`（探针完整输出，已进 git）
- `menu_open_204.png`（根菜单打开全屏截图，按 .gitignore 只留本地）

关键探针值：

```
after_open_active       = True     ← activateWindow() 真拿到焦点（方案标明的风险点未发生）
after_confirm_page      = items    ← Enter 进「道具」✓
after_cancel_root_page  = closed   ← 根页 Esc 关菜单 ✓
after_close_ui_visible  = False
```

## 五、遗留 + 下一步

1. **真机手动复测**：探针是程序内驱动，无法模拟「用户正在别的程序里按 Ctrl+Alt+S」的真实前台抢占场景。建议用户真机手动：开别的程序 → Ctrl+Alt+S 开菜单 → 方向键/Enter/Esc，确认焦点在真实场景下仍抢得到。
2. `focusWidget()` 恒为 None（宠物 QMainWindow 无可聚焦子控件，属正常）；`isActiveWindow()=True` 已证明键盘事件落回宠物窗口 → `keyPressEvent` → `item_menu_key` 转发链路。
3. 环境事实修正：`item_menu.py` 实为纯 LF（非 CRLF），`main.py` 为纯 CRLF；全程用 Edit 工具，EOL 均未变。
4. 下一轮建议：闭环 203 遗留的 Bug1（粘贴两份，待真机 IME 复现），或 205（预制台词全删）。
