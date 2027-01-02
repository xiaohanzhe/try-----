# 第243轮 · 全量审查后的第一批 bug 修复（main.py）

> 类型：执行（用户 2027-01-01「先修理一轮 bug，全量审查一遍」）
> 基线：`main` = `35a28a6b`（第242轮）
> 证据：`D:/_tmp/regress243_b.txt`（全量回归输出）
> 工具：`_tools/check243.py`（30 条）

审查方式：4 个只读子代理把 `ralsei_pet/src/main.py` 两半（1–11500 / 11500–末尾）与
`ralsei_pet/modules/*.py` 两层逐段通读（未改任何文件），共报回 30+ 条；本轮先修
**main.py 里最硬的 8 处**，modules 层与其余 main.py 条目留下一批。

---

## 1. 本轮修的 8 处

| # | 位置 | 问题 | 修法 |
|---|---|---|---|
| 1 | `main.py` 模块顶部 / `_scene_label_map` | 模块级从未 `import json`，`json.load` 抛 `NameError` 被 except 吞掉、缓存成 `{}` 再也不重试 ⇒ 场景标签 / `_scene_rooms()` / `_activity_places()` 恒空 | 模块级补 `import json` |
| 2 | `npc_speak` / `chat_with_ai` | `_npc_talking` 只写不清（全仓无清零点）：第一次 NPC 开口后 `_npc_life_gate` 恒 False（自主开口整场停摆），差事解析把用户当成还在跟那个 NPC 说话 | 只在 `text` 非空（`@某人 内容`）时写；`chat_with_ai` 非 NPC 分支清成 None |
| 3 | `_possession_sync_world` / `_npc_interact_darkzone` | `world_of_scene(current_scene)` 传的是**字符串**（只认 SceneState / dict）⇒ 恒 None（附身速度表退回常量、暗世界 Z 射线变短） | 改传 `self.__dict__.get('_scene_state')` |
| 4 | `_npc_life_speak_main` | 模型回复只写进局部 `_text` 就再没读过 —— 屏幕上看不到；`transmit`/`meet` 与 `npc_speak` 里重复一次 | `_on_reply` 里走 `_npc_say_line(speaker, _text)`；删掉重复块 |
| 5 | `check_single_instance` | ① `os.kill(pid, 0)` 在 Windows 上是 `TerminateProcess`（会杀掉正在运行的实例）；② 「已在运行」弹 `QMessageBox` 而 `QApplication` 还没创建 ⇒ Qt qFatal abort | 新增 `_pid_alive`（ctypes `OpenProcess`+`GetExitCodeProcess`）与 `_notify_already_running`（`user32.MessageBoxW`） |
| 6 | `save_config` | 用不完整 dict 覆盖 `api_config` ⇒ 丢 `stream`/`event_speech`/`keep_alive`/`keep_warm`/`keep_warm_poll`/`headers`（保温看门狗被停且不再启动） | 以 `dict(_cur_cfg)` 为底再 `update` 对话框字段 |
| 7 | `pop_pending_face_emotion` / `pop_pending_paren_acts` | `_pending_inner_acts` 只 peek 不 pop ⇒ 一次带「（想了想）」的回复后，之后所有罐头/instant 台词都要先停 420~900ms | 两个 pop 一并清 `_pending_inner_acts` |
| 8 | `update_bounce` | 最后一帧触地直接 `return`，跳过 `self.move` ⇒ 弹完悬空十几像素 | 结束分支先 `self.move(start_pos.x(), new_y)` |

## 2. 回归锁对账

| 套件 | 改了什么 |
|---|---|
| `check243`（新，30 条） | 8 组（含真跑 `_scene_label_map` / `_npc_life_speak_main` / `update_bounce` 的行为判据）+ 自检 4 |
| `check73` | 回显：E4/E4b 的提示词里场景标签真的生效了（「Torielclass」→「家乡（第一章 · 黑暗世界）」） |
| `check182/185/186/190/191/195` | 回显：main.py 行号 / 属性数 |
| `run_all.py` | 登记 `check243`（套件 218 → 219） |

## 3. 回归

- 改前：`PASS=9286 FAIL=0 套件=218`（第242轮基线）
- 改后：**`PASS=9316 FAIL=0 套件=219`，219/219 IDENTICAL，EXIT=0**（`D:/_tmp/regress243_b.txt`）
  - 子集（`D:/_tmp/regress243_sub.txt`）：只有 `check73`（场景标签生效）与 6 个行号回显 DIFF ⇒ `--update` 后全绿。
  - 注：全量回归 16:31Z 跑完，设备 16:41Z 掉线，01:22Z 重连后确认输出完整（`PASS=9316 … EXIT=0`）。
