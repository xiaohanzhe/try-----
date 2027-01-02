# 第248轮 · main.py 剩余 bug 修复（第一批 6 处）

> 类型：执行（承第245轮报告「待修（下一批）」与用户 2027-01-02「修」）
> 基线：`main` = `41a58bb7`（第247轮）
> 证据：`D:/_tmp/regress248_full3.txt`（全量回归输出；`full.txt`/`full2.txt` 为前两次全量）
> 工具：`_tools/check248.py`（36 条）

---

## 1. 本轮修的 6 处（全在 `main.py`）

| # | 位置 | 问题 | 修法 |
|---|---|---|---|
| 1 | `_npc_consent_verdict`（新）+ `_possession_ask_consent` + `_escort_ask_consent` | 附身/带路征求**没有下文**：`possession.request()` 进 `MODE_ASKING` 后只弹一句问话，全仓没有 `grant()` / `refuse()` 的产品调用点 ⇒ 51 个需同意的角色永远附身不了、带路同理 | 规则判定 `_npc_consent_verdict(npc_id)`：他自己那份记忆 `npc_memory.history(npc_id)` 里有 `who == 'player'`（聊过）⇒ 同意；没聊过 / 记忆未就绪 ⇒ 不同意（不编"熟络度"数值）。征求里：同意 ⇒ `grant()` + 成立收尾（`_possession_on_begin` / `_escort_on_begin`）；不同意 ⇒ `refuse()` + 弹一句「摇了摇头」 |
| 2 | `keyPressEvent` Z 分支 | 第88轮把未附身时的 Z 分给"场景交互/搭话"后，**未附身状态没有发起附身的入口** | Z 分支里加 `if event.modifiers() & _Qt.ControlModifier: self.toggle_possession()`（Ctrl+Z = 请求附身；已附身时与 Z 同义 = 交回灵魂）。放在同一个 Z 分支里 ⇒ 第83轮 F2b（Z 键令牌只出现一次）与第88轮 E5（嵌套 if/else 结构）都一字不动 |
| 3 | `_possession_play_squeak` / `_escort_play_squeak` | 试的是 `play_sfx` / `play_sound` / `play_effect` —— `SoundManager` 上**都不存在**（真实 API 是 `play_file`）⇒ 恒 False，"补了音效"其实从没响过 | 先调 `play_file('snd_squeak.wav')`（素材缺失时 play_file 自己静默）；旧链保留给老桩兜底 |
| 4 | `_bedtime_tick` ② | 窗口算成 `[target, target + jitter]`，而 `target` 本身已带 ±jitter ⇒ 最晚拖到 23:20，不是用户口径「23:00 上下 10 分钟」 | `window_end = base(23:00) + jitter`（窗口 = `[base-jitter, base+jitter]`）；落点 `target` 仍是窗口内随机、当日稳定的就寝时刻 |
| 5 | `note_user_active` | 只在"他回完话"时刷新 `last_interaction_time`（AI 思考中 / 规则回复 / 失败时不刷新） | `note_user_active()` 同时刷新 `last_interaction_time`（用户发话、点他都算互动） |
| 6 | `check_entertainment_needs` | 还留着写死的"娱乐建议"罐头 `add_dialogue`（违反用户口径「内置对话全删，聊天系统全权由 AI 接管」）；且没挡"正在聊天中" | 删掉罐头 else 分支；补 `has_active_conversation()` 守卫（`is_typing` 之后） |

## 2. 回归锁对账

| 套件 | 改了什么 |
|---|---|
| `check248`（新，36 条） | A 同意判定 6 · B 附身征求落定 4（真 `PossessionState`）· C 带路征求落定 4 · D Ctrl+Z 入口 3（AST）· E snd_squeak 5 · F 就寝窗口 5（夹具日 2026-10-12 落点 23:03）· G `note_user_active` 1 · H 娱乐需求 3 · K 自检 4 |
| `dialog_lounge52`（夹具） | C6「窗口已过 ⇒ 不补睡」的夹具时刻由 `target + 11 分钟`（旧公式）改为 `base + 10 分钟 + 1 分钟`；判据本意不变 |
| `check91`（夹具 + 回显） | `_END` 同理由 `target + jitter` 改为 `base + jitter`；打印的窗口范围 `22:57 ~ 23:07` → `22:57 ~ 23:10`（回显） |
| `check182/185/186/190/191` | 回显：main.py 行号（+56 行） |
| `run_all.py` | 登记 `check248`（套件 223 → 224） |

## 3. 回归

- 改前：`PASS=9472 FAIL=0 套件=223`（第247轮基线）
- 改后：**`PASS=9508 FAIL=0 套件=224`，224/224 IDENTICAL，EXIT=0**（`D:/_tmp/regress248_full3.txt`）
  - 首跑 `regress248_full.txt`：`dialog_lounge52` C6 / `check91` F3 红 —— 两个老夹具的"窗口末"写的是旧公式 `target + jitter` ⇒ 按新口径改夹具（判据口径不变），`check91` 窗口范围回显 `--update`
  - 二跑 `regress248_full2.txt`：`check99` C3b 偶发时序抖动（`anim='land'` vs 基线 `jump_back…`，机器当时很慢；单跑 `--only check99` 36/36 IDENTICAL，非本轮引入）
  - 首版 check248 自修：D3（CRLF 下 `find` 带 `\n` 找不到）· K3 条数（34）· Ctrl+Z 原本写成独立分支导致 `check83` F2b 红（Z 键令牌计数变 2）⇒ 并进同一个 Z 分支，并删掉注释里的令牌字面量

## 4. 下一轮（已排）

- 第249轮：main.py 剩余（小憩判定 `_nap_blocked()` + `enter_sleep_mode` 清物理状态 · `get_drop_destination`
  三处传脚底 · `npc_speak` transmit 只转告新增且保留 who · `travel_to_scene` 过渡中不回落 · 电梯过渡 +
  回落补 `_travel_feedback_done` · 剧情标记落盘 · 惊讶小跳不改全局 `jump_duration` · 落点可见性校验
  左上角 vs 脚底 · `_item_enter_scene` 走过渡 · 虚拟屏负坐标原点映射）
