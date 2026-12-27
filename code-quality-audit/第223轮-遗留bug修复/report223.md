# 第223轮 · 遗留 bug 修复（X4 桌面别名 + 208 AI 探活降级）

> 类型：执行（用户 2026-12-27「修一下bug，不符合常理的地方（最后列举出来）」）
> 基线：`main` = `6c7b694e`（第222轮）
> 证据：`_evidence/`（check223_run.txt、probe223_old_retry_storm.txt、probe223_new.txt、regress_before.txt、regress_after.txt）

---

## 1. 修了什么

### 1.1 X4 / R3-d：`_aliases.json` 缺「电脑桌面 / 桌面」两条别名

- **现象**：`travel_to_scene('电脑桌面')` 零命中（`resolve_target` 返回 `ok=False`）。
  派活别名表 `ERRAND_PLACE_ALIASES` 里早就有 `('电脑桌面', 'desktop')`，两处口径不一致
  （"同一件事两个真相"）。
- **改法**：`ralsei_pet/assets/scenes/_aliases.json` 的 `entries` 末尾补两条：
  `"电脑桌面": ["desktop"]`、`"桌面": ["desktop"]`（LF 保持，+3/−1 行）。
- **验证**：`resolve_target('电脑桌面')` → `desktop`（tier 2，唯一不歧义）；
  `resolve_target('桌面')` → `desktop`（tier 0）；别名表零命中词条 = 0。

### 1.2 第208轮：AI 探活与降级提示（替代 20 秒静默重试）

- **现象**（真机日志，`_evidence/probe223_old_retry_storm.txt`）：
  Ollama 没启动时，`_post_json` 按 `max_retries=3` 重试 4 次（15:53:06 → 15:53:21，约 20 秒）
  才放弃；`chat_stream` 直接失败；用户只看到桌宠沉默，没有任何提示。
- **改法**：
  - `ralsei_pet/modules/api_client.py`（+54 行）：
    - 新增 `_tcp_probe(base_url, timeout=1.0)`：TCP 连一下 host:port（不发 HTTP、不触发推理）。
    - `LocalAIBase.rebuild` 加探活缓存字段（`_probe_ok` / `_probe_at` / `_probe_log_at`）。
    - `HTTPLocalAI.probe(timeout=1.0, cache_seconds=5.0)`：结果缓存 5 秒。
    - `HTTPLocalAI._log_unreachable()`：探活失败 30 秒内只记一条 WARNING。
    - `_post_json` / `chat_stream` 开头：`if not self.probe(): self._log_unreachable(); return None`
      ⇒ 探活失败快速失败，不再睡 3×5 秒重试。
  - `ralsei_pet/src/main.py`（+31 行，CRLF 保持）：
    - `RalseiPet._ai_notice = pyqtSignal(str)` 跨线程信号；`__init__` 连接 `_on_ai_notice`。
    - `_on_ai_notice(text)`：60 秒节流，走 `_item_menu_message` 弹气泡提示。
    - `chat_with_ai` 的 worker：`reply is None` 且 `cli.probe()` 为 False 时
      emit `_ai_notice`（「（本地 AI 没连上：<base_url> 未启动，暂时说不了话）」）。
- **验证**（`_evidence/probe223_new.txt`）：关闭端口 `chat()` 1.36s 返回 None（原约 20s）、
  `chat_stream()` 1.01s 返回 None；监听端口 `probe()` 为 True（负控制：不会误跳过）。

### 1.3 回归锁与归一化

- 新增 `code-quality-audit/第223轮-遗留bug修复/_tools/check223.py`（20 条：A 别名 5 / B 探活 7 /
  C main 接线 6 / D 自检 2），登记进 `run_all.py` 的 `SUITES`。
- `run_all.py` 的 `_LOCAL_AI_NOISE` 正则补 `探活失败` 分支（与既有「本地 AI 流式失败」同属
  环境噪声：本机此刻连不上 Ollama，与被测行为无关）。
- `baseline.json` 更新 10 个键：`pathfind_round45`、`check77`（别名条数 64→66 回显）、
  `check182/185/186/190/191`（main.py 行号位移回显）、`check195`（属性数 475→476 回显）、
  `check223`（新套件）。

## 2. 回归结果

- 改前基线（`_evidence/regress_before.txt`）：`PASS=8723 FAIL=0 套件=200`；
  唯一 DIFF 是 `check73`（运行中的桌宠占着全局热键，属环境噪声，停掉桌宠后 IDENTICAL）。
- 改后全量（`_evidence/regress_after.txt`）：`PASS=8743 FAIL=0 套件=201`，**201/201 IDENTICAL**。
  （中间一次全量里 `round10_graph` 出现一次 `[WinError 5] 拒绝访问` 的临时文件写失败，
  单套件复跑 98 PASS / IDENTICAL，属环境抖动，非本轮改动。）

## 3. 关键日志

```
2026-12-27 15:53:06 [INFO] ralsei_pet.LocalAI — 本地 AI http://localhost:11434/v1/chat/completions 请求失败（重试 1/4）...
2026-12-27 15:53:11 [INFO] ralsei_pet.LocalAI — ...（重试 2/4）
2026-12-27 15:53:16 [INFO] ralsei_pet.LocalAI — ...（重试 3/4）
2026-12-27 15:53:21 [INFO] ralsei_pet.LocalAI — ...（重试 4/4）
```
（改后：探活失败只记一条 `[WARNING] 本地 AI 探活失败（...）⇒ 跳过请求（不重试）`，30 秒内不重复。）

## 4. 本轮不做的 / 遗留

- `_worlds.json` 跨作品（ut/uty/oneshot/outertale）全 `unknown`：check77 C / check80 E 明确锁
  「一个 light/dark 都不许猜」，改它要动回归判据 ⇒ 需先裁定。
- `ch1.hometown.*` 室外场景 bg=None：E 盘备份（`D:\EdriveBackup_20261108\项目文件夹\deltarune\room\光世界\`）
  里有 `room_town_mid.png` 等 34 张原作房间图，但 E 盘当前未挂载、且素材零像素改红线 ⇒ 需先裁定。
- 202 R1 任务栏遮挡（下门 72px 沉进任务栏）：需裁定「屏幕四边 = 整屏还是工作区」。
- 217 F1（记忆回溯兜底）、209 声音（SE vs TTS）、210 `open_browser`：仍待批。
- 真库 `npc_life.json` 33 条旧越界：本次真实启动首拍已自动清（33 条「清除，回落静态归属」）。

## 5. 下轮建议

按 STATE.md：第224轮 · 附身宿主范围扩大（先出方案，见 `report224.md`）。
