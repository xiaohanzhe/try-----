# 第211轮：删内置台词（第1批 运动/动画/互动 7处）报告

> 执行方（工人）回报。注：接手时工作区已存在与本方案**完全一致**的 3 个文件改动（上一执行被中断遗留），
> 我逐 hunk 核对与方案一致、确认 EOL 未翻，随后完成回归、刷基线、真机冒烟、提交推送。

## 一、改了哪些文件 / 函数 / 多少行

1. `ralsei_pet/src/main.py`（CRLF，7 处，diff 19 行 = -12/+7）
   - `start_following_mouse`：`add_dialogue + show_dialogue` → `speak_event("follow_mouse", None, "happy")`
   - `stop_following_mouse`：→ `speak_event("stop_follow_mouse", None, "tired")`
   - `play_game`(dance 分支)：→ `speak_event("dance_start", None, "happy")`
   - `play_game`(sing 分支)：→ `speak_event("sing_start", None, "happy")`
   - `feed_ralsei`：`pool=[...]` → `None`（调用点不变）
   - `pet_ralsei`：`pool=[...]` → `None`（调用点不变）
   - `change_animation_randomly`：→ `speak_event("random_anim", None, "happy")`
2. `ralsei_pet/modules/event_speech.py`（LF，+15 行）
   - `EVENT_TIERS` 新登记 5 事件 `follow_mouse / stop_follow_mouse / dance_start / sing_start / random_anim`（均为 TIER_AI）
   - `EVENT_DIRECTIVES` 新登记 5 条旁白
3. `code-quality-audit/人味改造-2026-09-18/verify_s7_event_speech.py`（+6/-2）
   - C1 计数锁 `_S7_MAIN_SPEAK_CALLS` 18→23、`_S7_MAIN_LITERAL_KINDS` 16→21 + 追加注释块
4. `code-quality-audit/regress/baseline.json`（2 条 sha256 更新：s7_event_speech、check194）

## 二、回归结果（原样）

```
suite            exit   PASS   FAIL   比对
s7_event_speech  0      139    0      IDENTICAL
dialog_clean52   0      25     0      IDENTICAL
check194         0      28     0      IDENTICAL
合计：PASS=192 FAIL=0  套件=3
```

## 三、真机取证

`QT_QPA_PLATFORM=offscreen C:\Python311\python.exe ralsei_pet/src/main.py` 启动 18 秒（timeout 主动结束，EXIT=124），
全程无 Traceback/ERROR/Exception，仅 3 条无害 WARNING（RegisterHotKey 被占用 + 热键未装上）。

## 四、关键日志行

```
Loading model cost 0.856 seconds.
2026-12-10 23:45:14 [INFO] ralsei_pet.__main__ — 保温看门狗已启动：keep_alive=30m
2026-12-10 23:45:14 [INFO] ralsei_pet.modules.scene_controller — 场景全屏化：画面 267x200 ... scale=0.834
2026-12-10 23:45:15 [INFO] ralsei_pet.__main__ — NPC 系统就绪：登记 96 个 ...
2026-12-10 23:45:15 [INFO] ralsei_pet.__main__ — 场景层自省（第1帧）：{... 'scene_id': 'desktop' ...}
（冒烟全文 65 行，grep -iE 'error|exception|traceback' 零命中）
```

## 五、遗留问题 + 下一轮

1. **方案里 `--only` 套件名与实际不符**（本次已按实际 id 纠正执行）：方案写
   `verify_s7_event_speech` / `check52b`，但 run_all.py 的套件 id 是 `s7_event_speech`（对应 verify_s7_event_speech.py）
   与 `dialog_clean52`（对应 check52b.py）。原样跑会「套件=0」。
2. **check194 基线也需刷（方案第 5 步遗漏）**：check194 的 F3 对 `memory_system.py + dialogue_ui.py + event_speech.py`
   取 sha1 指纹，本轮回改了 `event_speech.py`，其基线必然 DIFF（仅 F3 一行 sha1 变化、28 判据全 PASS）。
   为满足方案第 4 步「全部必须 IDENTICAL」，我在 s7 之外**额外刷了 check194 基线**（2 条 sha256 一并提交）。
3. 下一轮（若还有第 2 批）：按「resume 派单须把全部待改文件重新完整列一遍」的教训，把改动清单 + 正确的套件 id +
   需刷基线的套件（含会指纹到被改文件的套件）一次性写全。
