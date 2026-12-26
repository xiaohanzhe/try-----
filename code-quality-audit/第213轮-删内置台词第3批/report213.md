# 第213轮：删内置台词（第3批 视频/躲猫猫/游戏开场/灵魂推动）

> 说明：本批由设计师（Pro）在用户授权「直接上手改，改完再汇报」下直接执行。
> 口径沿用第52轮/第211轮：**纯情绪 → `speak_event(kind, None, face)`（pool=None，AI 不可用就安静）；
> 规则/操作提示/带数值的说明 → 保留写死（功能反馈）**。

## 1. 改了哪些文件、哪些函数、多少行

git diff --stat（源码 6 文件 + baseline）：

```
ralsei_pet/modules/event_speech.py                 | 38 ++++++++++++++++++++++
ralsei_pet/modules/games_controller.py             |  9 +++---
ralsei_pet/modules/hide_controller.py              | 31 ++++++-----------
ralsei_pet/modules/video_controller.py             | 37 ++++-----------------
ralsei_pet/src/main.py                             | 10 +++---
verify_s7_event_speech.py                          |  7 ++--
code-quality-audit/regress/baseline.json           |  6 ++--
```

### video_controller.py（3 处，全部迁移）

| 函数 | 原写死消息表 | 改后 |
|---|---|---|
| `start_watching_video` | `watch_messages` 4 条 f-string + random.choice | `self.speak_event("video_watch", None, "happy")` |
| `stop_watching_video` | `stop_messages` 4 条 + random.choice | `self.speak_event("video_stop", None, "content")` |
| `suggest_watching_video` | `suggestion_messages` 4 条 f-string + random.choice | `self.speak_event("video_suggest", None, "excited")` |

### hide_controller.py（11 处台词 → 迁 10 处、保留 1 处规则）

| 行（原） | 台词 | 处理 |
|---|---|---|
| L245 开局 | 「好~ 我先准备 5 个藏身的地方…你来找我好不好？」 | → `hide_start` |
| L285 被打断 | 「呜…游戏被打断啦！下次再玩吧~」 | → `hide_interrupt` |
| L315 变盒子 | 「魔法~ 变出 5 个小盒子！✨」 | → `hide_cast` |
| L360 创建失败 | 「呜…怎么变不出来呢…下次再玩吧。」 | → `hide_cast_fail` |
| L371 开始藏 | 「我要开始藏啦~ 不许偷看哦！」 | → `hide_hiding` |
| **L397 规则** | 「藏好啦~ 快点点桌面上的文件夹来找我吧！（20 秒内找不到算我赢哦）」 | **保留写死**（操作规则＋20 秒限时，是用户唯一的玩法说明） |
| L416 超时 | 「啦啦啦~ 时间到！你找不到我！我赢啦~ 嘻嘻！」 | → `hide_timeout` |
| L448 自动开错文件夹 | 「你点的这个…我不在这儿呀~」 | → `hide_wrong` |
| L468 被找到(结算) | 「哎？！被你发现了…真厉害呀~  你赢啦！」 | → `hide_caught` |
| L544 点对文件夹 | 「你找到我啦！真厉害！」 | → `hide_found` |
| L558 用户点错文件夹 | 「这里没有我~ 再找找！」 | → `hide_wrong`（与 L448 共用） |

非桌面拒绝（L217-226）是固定功能反馈，未动（check52b D1/D4 锁）。

### games_controller.py（开场 2 处 + 躲猫猫退出 1 处）

| 函数 | 改动 |
|---|---|
| `start_rock_paper_scissors` | 邀请句「我们来玩石头剪刀布吧！」→ `speak_event("rps_start", None, "excited")`；**选项提示「你要出什么呢？石头、剪刀还是布？」保留写死**（操作规则） |
| `start_guess_number` | 邀请句「我们来玩猜数字游戏吧！」→ `speak_event("guess_number_start", None, "excited")`；**范围/次数说明与「请输入你猜的数字：」保留写死**（数值规则+输入提示） |
| `handle_game_input` 躲猫猫退出 | 「好吧，那这次就不躲啦~ 下次再一起玩！」→ `speak_event("hide_quit", None, "sad")`；RPS 规则提示（L491）**保留写死** |

### main.py（灵魂 2 处）

| 函数 | 原台词 | 改后 |
|---|---|---|
| `start_mouse_drag` | 「我来帮你把灵魂推过去吧！」(playful) | `speak_event("soul_push_start", None, "playful")` |
| `stop_mouse_drag` | 「推到位啦！」(happy) | `speak_event("soul_push_done", None, "happy")` |

### event_speech.py（新登记 17 个事件，各 TIER_AI + 旁白）

`video_watch / video_stop / video_suggest / hide_start / hide_interrupt / hide_cast /
hide_cast_fail / hide_hiding / hide_timeout / hide_wrong / hide_caught / hide_found /
hide_quit / rps_start / guess_number_start / soul_push_start / soul_push_done`

（旁白全部是「（…）」动作描述，不含台词示范；详见文件。）

### verify_s7_event_speech.py

- C1 计数锁：`_S7_MAIN_SPEAK_CALLS` 23→25、`_S7_MAIN_LITERAL_KINDS` 21→23（main.py 新增 2 处字面量调用），并追加第213轮注释。

### baseline.json

- 刷新 3 条：`s7_event_speech`（C1 计数变）、`check194`（F3 哨兵指纹变）、`dialog_lounge52`（见「遗留」）。
- 改动文件经 `py_compile` 编译通过；EOL 未被改写（modules 三文件仍 LF；`main.py`/`verify_s7` 仍 CRLF，与 HEAD 一致；`video_controller` 工作副本按 `core.autocrlf=true` 呈现 CRLF，git diff 仅 6+/31− 真实改动，无整文件翻行）。

## 2. 回归结果（原样）

改动后、刷基线前：`s7_event_speech` 与 `check194` 均 exit 0 / FAIL 0 / 仅预期内 DIFF
（C1 计数 23→25、21→23；check194 仅 F3 `sha1=ff63a2a9a5b3948e` → `b37966f4474c1ec4`）。

`--update` 刷新后复跑：

```
suite            exit   PASS   FAIL   比对
s7_event_speech  0      139    0      IDENTICAL
dialog_clean52   0      25     0      IDENTICAL
dialog_lounge52  0      83     0      IDENTICAL
check194         0      28     0      IDENTICAL
合计：PASS=275 FAIL=0  套件=4
```

连带套件（改动后首跑）：

```
round5_smoke     0      78     0      IDENTICAL
round8_dialogue  0      20     0      IDENTICAL
round8_anim      0      29     0      IDENTICAL
dialog_turn52    0      25     0      IDENTICAL
check75c         0      37     0      IDENTICAL
check76          0      64     0      IDENTICAL
round5_verify / round6_verify 等不含于本次 --only 列表，未跑
```

## 3. 截图 / 取证

无截图（offscreen 冒烟，非真机 GUI 截图）。冒烟命令：

`QT_QPA_PLATFORM=offscreen timeout 20 C:\Python311\python.exe ralsei_pet/src/main.py`

- EXIT=124（timeout 主动结束，正常）
- `grep -icE "traceback|error|exception"` = **0**
- 启动日志关键数值：`cam_scale=0.834`、`objects=4`、场景 `desktop`。

冒烟全文已存：`code-quality-audit/第213轮-删内置台词第3批/_evidence/smoke213.log`
（`*.log` 被 .gitignore 忽略，仅在本地留档）。

## 4. 关键日志行

```
2026-12-26 20:47:05 [INFO] ralsei_pet.__main__ — NPC 系统就绪（大量 NPC 自主挪位日志）
2026-12-26 20:47:05 [INFO] ralsei_pet.__main__ — 场景层自省（第1帧）：{'enabled': True, 'canvas_cls': 'SceneCanvas', ... 'cam_scale': 0.834, 'state_cls': 'SceneState', 'scene_id': 'desktop', 'objects': 4, ...}
2026-12-26 20:47:05 [INFO] ralsei_pet.__main__ — 桌面门登记边：{'desk_door_oneshot': 'top', 'desk_door_niko_home': 'bottom', 'desk_door_ut': 'left', 'desk_door_deltarune': 'right'}
2026-12-26 20:47:05 [INFO] ralsei_pet.__main__ — 场景层指令（第1帧）：view=(800, 600) behind=4 kinds=['obj'] obj数=4 前3个rect=[(382, 0, 37, 47), (382, 553, 37, 47), (0, 258, 37, 83)]
```

## 5. 遗留问题 + 下一轮

1. **先说明一条之前就存在的基线漂移（非本轮引入）**：`dialog_lounge52` 的基线仍是第 206 轮
   「旁白主人→他」之前的快照（206 轮报告里只刷了 check194，漏了这个套件）。本轮跑它时 DIFF 仅两处：
   `sleep_stir` / `wake_up` 旁白里基线是「主人」、源码（自 206 起）是「他」，83 条断言全 PASS、FAIL=0。
   已在本轮 `--update` 刷掉该套件基线并在此留痕；**不是本轮改动引起，也不是判据放宽**。
2. 本轮迁移的 17 个事件 `pool=None`：AI 不可用时**安静**（尤其躲猫猫/石头剪刀布/猜数字开局会没有开场白，
   但规则提示行仍保留写死，用户仍能看到玩法）。
3. 「游戏结束后」的「赢/输/平局」结算句与比分、统计仍写死保留（带数值/结果，属功能播报，第52轮口径）。
4. 下一轮建议：`event_speech` 侧无需再补；按路线图可推进到 **209 声音（等用户裁定 SE vs TTS）** 或
   **210 open_browser 裁定 + 全量收尾**；另请在无沙箱环境补跑一次全量 196 套件确认。
