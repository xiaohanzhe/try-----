# 第212轮：删内置台词（第2批 pet_ai 自主行为 + video 深夜晚安）

## 1. 改了哪些文件、哪些函数、多少行

| 文件 | 函数 | 改动 |
|---|---|---|
| `ralsei_pet/modules/pet_ai.py` | `check_special_events`（问候 4 处）、`interact_with_something`（观察桌面 3 处）、`play_something`（想玩 5 处）、`trigger_event`（响应邀请 2 处） | 14 处「add_dialogue + show_dialogue」两行整体替换成 `self.parent.speak_event(kind, None, face)` 单行 |
| `ralsei_pet/modules/video_controller.py` | `_update_video_watching`（深夜分支） | 直接删 2 行（`add_dialogue("...晚安...")` + `show_dialogue()`），复用 `enter_sleep_mode()` 内部的 `speak_event("sleep_enter")` |
| `ralsei_pet/modules/event_speech.py` | `EVENT_TIERS`、`EVENT_DIRECTIVES` | 新登记 `greet_time` / `observe_desktop` / `want_play` / `join_activity` 4 事件（各 4+4 行 + 注释） |
| `code-quality-audit/regress/baseline.json` | — | 刷新 check194 基线（F3 指纹） |

git diff --stat：3 个源码文件 `+26 −30`（pet_ai 14 处两行并一行；video_controller 只删 2 行；event_speech 新增 4+4 行+注释）。零整文件重写、零 EOL 翻转（三文件仍全 LF）。

## 2. 回归结果（刷基线后终态）

```
suite            exit   PASS   FAIL   比对
s7_event_speech  0      139    0      IDENTICAL
dialog_clean52   0      25     0      IDENTICAL
check194         0      28     0      IDENTICAL
合计：PASS=192 FAIL=0  套件=3
```

改动后第一跑 check194 为 DIFF（仅 F3 一行：sha1 `962757730ff4d2f7` → `ff63a2a9a5b3948e`，是事件指纹哨兵值变化，非断言报红），`--update` 刷基线后复跑全 IDENTICAL。s7_event_speech / dialog_clean52 自始至终 IDENTICAL，未刷。

## 3. 截图 / 取证

未截图（offscreen 冒烟）。真机冒烟：`QT_QPA_PLATFORM=offscreen` 启动 `ralsei_pet/src/main.py`，正常初始化到 NPC 系统就绪（sprite 115 组动画 / NPC 96 人 / 幽灵 / 道具系统均就绪），无 traceback、无 ERROR。命令尾部出现沙箱「安全策略拦截」提示（疑似 timeout 终止信号触发），启动与日志本身正常。

## 4. 关键日志行

```
2026-12-13 22:32:44 [INFO] ralsei_pet.modules.sprite_loader — [anim-config] 已从 animations.json 加载 115 组动画
2026-12-13 22:32:45 [INFO] ralsei_pet.__main__ — NPC 系统就绪：登记 96 个（主线 78 / 纯 NPC 18）
2026-12-13 22:32:45 [INFO] ralsei_pet.__main__ — 幽灵就绪：模式=follow ...
2026-12-13 22:32:44 [WARNING] ralsei_pet.modules.global_hotkey — RegisterHotKey 失败（可能已被别的程序占用）  ← 环境占用，非崩溃
```

## 5. 遗留问题 + 下一轮该做什么

- 无代码遗留。pet_ai / video 的「纯情绪」内置台词本批已清；video 深夜晚安删掉后由 `sleep_enter` 兜住睡前话。
- 下一轮（第 3 批，待设计师定方案）：`stop_watching_video` / `start_watching_video` / `suggest_watching_video` 里仍有多条写死罐头（watch/stop/suggestion 消息表），属同一「纯情绪、每次同一句」性质，可考虑迁 `speak_event`。这些不在本批方案内，未动。
- 注意：提交会包含 `baseline.json`（check194 基线刷新），属预期。
