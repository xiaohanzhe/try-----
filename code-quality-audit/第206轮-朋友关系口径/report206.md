# 第206轮：朋友关系口径（旁白「主人」→「他」）

## 结论

把 `EVENT_DIRECTIVES` 事件旁白里通篇的「主人」改成「他」，与 Ralsei 人设
`ralsei_pet/assets/ralsei_persona.md` 的「平级朋友、不用管他叫主人」对齐，
不再诱导 AI 生成主从关系台词。用户口径：「我和他是朋友，不是主仆」。

## 改动明细（`ralsei_pet/modules/event_speech.py`，共 35 处替换）

- **EVENT_DIRECTIVES 旁白值 32 处**：「主人 + 动作」→「他 + 动作」
  （poke/pinch/pull/press/pat/pet/feed/rest_start/eat_start/ate_enough/
  game_thanks/sleep_stir/wake_up/fling/splat_poked/ear_ruffle 等全部动作旁白）。
- **build_prompt 通用兜底 1 处**：`"主人和你互动了一下。"` → `"他和你互动了一下。"`
- **注释 1 处**：`# 不会退化成"（主人和你互动了一下。）"` → `"（他和你互动了一下。）"`
- **docstring 1 处**：`"对主人说的台词"` → `"对他说的台词"`
- **测试样本保留**：L1530 `("嘿嘿~ 好舒服呀！谢谢你主人！", ...)` 是 `first_sentence`
  截断逻辑的测试样本、不是喂给 AI 的旁白，按用户默认保留不动。

## 回归验证

- 关键套件单独跑 **全 IDENTICAL**：s7_event_speech(139)、dialog_clean52(25)、
  persona_chat(156)、check188(26)、check189(27)、round5_smoke(78)、round5_verify(16)、
  round6_verify(41)、round7_launch(5)、round8_anim(29)。
- `check194` F3 哨兵（回显 memory_system + dialogue_ui + event_speech 组合 sha1）
  因 event_speech.py 改动而变化：`b0e57050` → `add7f1d6`，纯哨兵值、零断言逻辑，
  已 `--update` 刷基线（合并模式，只动 check194）。

## 环境问题与遗留

- 全量回归（196 套件）在「实例化整个 App」的套件（round8_anim 等）**退出收尾阶段**
  被沙箱「安全策略」拦截（SIGTERM、Sandbox 未返回具体资源、`dangerouslyDisableSandbox`
  无效）。诊断确认 Python / subprocess / tempfile / E 盘读 均正常，拦截是环境级、非代码回归。
- 已用 `--only` 单独验证关键套件（10 个）全 IDENTICAL / 已刷基线。
- **遗留**：需在本地（无沙箱环境）补跑
  `C:\Python311\python.exe code-quality-audit/regress/run_all.py` 确认全量 196 套件全绿。
