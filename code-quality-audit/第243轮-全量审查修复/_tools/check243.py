# -*- coding: utf-8 -*-
r"""check243 —— 全量审查后的第一批 bug 修复（第243轮，全部在 main.py）。

1. 模块级补 `import json`（`_scene_label_map` 的 `json.load` 原抛 NameError 被吞 ⇒ 场景标签恒空）
2. `_npc_talking` 只在用户真的对 NPC 说话（`text` 非空）时写；跟 Ralsei 说话（`chat_with_ai` 非 NPC 分支）时清
3. `world_of_scene` 传 `_scene_state`（SceneState）而不是 `current_scene` 字符串（恒 None）
4. `_npc_life_speak_main`：模型回复走 `_npc_say_line` 显示；删掉重复的 transmit/meet
5. 单实例：`os.kill(pid, 0)` 在 Windows 上是 TerminateProcess ⇒ 换 ctypes 判活；QMessageBox 换 `_notify_already_running()`
6. `save_config`：以现有 api_config 为底合并（不再丢 stream / keep_alive / headers 等）
7. `pop_pending_face_emotion` / `pop_pending_paren_acts` 一并清 `_pending_inner_acts`
8. `update_bounce` 最后一帧触地也 move 到地面

★ 零网络、零外部盘、零 Qt 构造。
"""
import ast
import io
import os
import sys
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

HERE = os.path.abspath(os.path.dirname(__file__))
ROUND = os.path.abspath(os.path.join(HERE, '..'))
REPO = os.path.abspath(os.path.join(ROUND, '..', '..'))
PET = os.path.join(REPO, 'ralsei_pet')
MODS = os.path.join(PET, 'modules')
MAIN_PY = os.path.join(PET, 'src', 'main.py')

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
for _p in (os.path.join(PET, 'src'), MODS):
    if _p not in sys.path:
        sys.path.append(_p)

from PyQt5.QtCore import QPoint  # noqa: E402
import main as MAIN  # noqa: E402
from main import RalseiPet  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((bool(ok), name, detail))
    print("[%s] %s%s" % ("PASS" if ok else "FAIL", name,
                         ("  <- " + str(detail)) if detail else ""))


def _read(p):
    with io.open(p, 'r', encoding='utf-8', newline='') as fh:
        return fh.read()


def _func_code(src, name):
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            try:
                return ast.unparse(node)
            except Exception:                         # noqa: BLE001
                return ''
    return ''


SRC = _read(MAIN_PY)


def t_json():
    print('\n[A] `import json` / `_scene_label_map`')
    check('A1 模块级有 json（MAIN.json 可用）', getattr(MAIN, 'json', None) is not None, None)
    code = _func_code(SRC, '_scene_label_map').replace(' ', '')
    check('A2 `_scene_label_map` 仍走 json.load（不是别的解析器）', 'json.load(fh)' in code, None)

    class _P(object):
        pass

    p = _P()
    m = RalseiPet._scene_label_map(p)
    check('A3 真跑 `_scene_label_map`：能读出场景索引（非空）',
          isinstance(m, dict) and len(m) > 100, len(m) if isinstance(m, dict) else m)
    rooms = RalseiPet._scene_rooms(p)
    check('A4 `_scene_rooms()` 非空（原来的 NameError 已修）',
          isinstance(rooms, dict) and len(rooms) > 50, len(rooms) if isinstance(rooms, dict) else rooms)


def t_talking():
    print('\n[B] `_npc_talking`')
    ns = _func_code(SRC, 'npc_speak').replace(' ', '')
    check('B1 npc_speak 里 `_npc_talking` 的赋值在 `if text:` 之下',
          'iftext:' + chr(10) + 'self._npc_talking=npc_id' in ns, None)
    cw = _func_code(SRC, 'chat_with_ai').replace(' ', '')
    check('B2 chat_with_ai 非 NPC 分支清 `_npc_talking = None`',
          'self._npc_talking=None' in cw and 'ifnot_is_npc:' in cw, None)


def t_world():
    print('\n[C] `world_of_scene` 入参')
    ps = _func_code(SRC, '_possession_sync_world').replace(' ', '')
    check('C1 `_possession_sync_world` 取 `_scene_state` 并传给 world_of_scene',
          "scene=self.__dict__.get('_scene_state')" in ps and 'world_of_scene(scene)' in ps, None)
    dz = _func_code(SRC, '_npc_interact_darkzone').replace(' ', '')
    check('C2 `_npc_interact_darkzone` 传 `self.__dict__.get(\'_scene_state\')`',
          "world_of_scene(self.__dict__.get('_scene_state'))" in dz, None)
    try:
        import scene_system as SS
        w_str = SS.world_of_scene('ch1.castle_town.castle_outskirts')
    except Exception as e:                            # noqa: BLE001
        w_str = 'err:%s' % e
    check('C3 负控制：world_of_scene 对字符串恒 None（证明原来的入参就是错的）',
          w_str is None, w_str)


def t_speak_main():
    print('\n[D] `_npc_life_speak_main`')
    sm = _func_code(SRC, '_npc_life_speak_main')
    check('D1 回复走 `_npc_say_line(speaker, _text)` 显示',
          '_npc_say_line(speaker, _text)' in sm, None)
    check('D2 不再重复 transmit（npc_speak 已做过一次）', 'transmit(' not in sm, None)
    check('D3 不再重复 meet', 'bonds.meet' not in sm, None)

    class _Loop(object):
        def __init__(self):
            self.finished = []
            self.aborted = []

        def tick(self, now, ids):
            return 'susie'

        def finish(self, now, speaker):
            self.finished.append(speaker)

        def abort(self, now):
            self.aborted.append(now)

    class _Pet(object):
        def __init__(self):
            self.said = []
            self.npc_memory = None
            self.npc_bonds = None
            self._npc_main_last = 0.0

        def _npc_main_ids(self, ids):
            return list(ids)

        def npc_speak(self, npc_id, text, cb):
            cb('你好呀，今天也一起走吧')
            return True

        def _npc_face_pair(self, a, b):
            pass

        def _npc_say_line(self, npc_id, text):
            self.said.append((npc_id, text))

    pet = _Pet()
    loop = _Loop()
    got = RalseiPet._npc_life_speak_main(pet, loop, ['susie', 'ralsei'], 1000.0)
    check('D4 行为：自主开口的回复真的显示出来了（_npc_say_line 被调）',
          pet.said == [('susie', '你好呀，今天也一起走吧')] and got == ['susie'],
          (pet.said, got, loop.finished))


def t_single_instance():
    print('\n[E] 单实例检查')
    pa = getattr(MAIN, '_pid_alive', None)
    check('E1 `_pid_alive` 在模块级', callable(pa), pa)
    check('E2 行为：自己的 pid 判活 ⇒ True', pa(os.getpid()) is True, pa(os.getpid()))
    check('E3 行为：不存在的 pid（999999）⇒ False', pa(999999) is False, pa(999999))
    csi = _func_code(SRC, 'check_single_instance')
    check('E4 check_single_instance 里不再有 `os.kill(`', 'os.kill(' not in csi, None)
    check('E5 check_single_instance 里不再直接 QMessageBox.warning',
          'QMessageBox.warning' not in csi, None)
    check('E6 两处「已在运行」都走 `_notify_already_running()`',
          csi.count('_notify_already_running()') == 2, csi.count('_notify_already_running()'))
    n = getattr(MAIN, '_notify_already_running', None)
    check('E7 `_notify_already_running` 在模块级（不依赖 QApplication）', callable(n), n)
    nsrc = _func_code(SRC, '_notify_already_running')
    check('E8 它走 user32.MessageBoxW（不构造 QWidget）', 'MessageBoxW' in nsrc, None)


def t_save_config():
    print('\n[F] `save_config` 合并 api_config')
    sc = _func_code(SRC, 'save_config').replace(' ', '')
    check('F1 以现有 api_config 为底：`api_config = dict(_cur_cfg)`',
          'api_config=dict(_cur_cfg)' in sc, None)
    check('F2 再 update 对话框字段（不是整份替换）', 'api_config.update({' in sc, None)


def t_inner_acts():
    print('\n[G] `_pending_inner_acts` 随这一句一起消费')

    class _P(object):
        pass

    p = _P()
    p._pending_face_emotion = 'happy'
    p._pending_paren_acts = ['笑']
    p._pending_inner_acts = ['想了想']
    RalseiPet.pop_pending_face_emotion(p)
    check('G1 pop_pending_face_emotion 也清 `_pending_inner_acts`',
          p._pending_inner_acts == [], p._pending_inner_acts)
    p._pending_face_emotion = 'happy'
    p._pending_paren_acts = ['笑']
    p._pending_inner_acts = ['犹豫']
    RalseiPet.pop_pending_paren_acts(p)
    check('G2 pop_pending_paren_acts 也清 `_pending_inner_acts`',
          p._pending_inner_acts == [], p._pending_inner_acts)


def t_bounce():
    print('\n[H] `update_bounce` 最后一帧落到地面')

    class _Timer(object):
        def __init__(self):
            self.stopped = False

        def stop(self):
            self.stopped = True

    class _P(object):
        def __init__(self):
            self._bounce_timer = _Timer()
            self.moved = []
            self._bounce_params = {
                'start_time': time.time() - 1.0,
                'start_pos': QPoint(100, 100),
                'velocity_y': 300.0, 'gravity': 900.0, 'damping': 0.5,
                'bounce_count': 2, 'max_bounces': 3, 'ground_y': 150,
            }

        def _fall_ground_y(self, y):
            return 150

        def move(self, x, y):
            self.moved.append((int(x), int(y)))

    p = _P()
    RalseiPet.update_bounce(p)
    check('H1 行为：最后一次触地也 move 到 ground_y（(100,150)）',
          p.moved == [(100, 150)] and p._bounce_timer.stopped and not hasattr(p, '_bounce_params'),
          (p.moved, p._bounce_timer.stopped))


def t_selfcheck():
    print('\n[I] 自检')
    raw = open(MAIN_PY, 'rb').read()
    check('I1 main.py 无 BOM', not raw.startswith(b'\xef\xbb\xbf'), None)
    names = [n for _ok, n, _d in RESULTS]
    check('I2 判据名无重复', len(names) == len(set(names)), len(names))
    check('I3 判据条数固定（不随环境变）', len(RESULTS) == 28, len(RESULTS))
    _src = _read(__file__)
    _bad = [x + y for x in ('E', 'D') for y in (':/', ':\\')]
    check('I4 零外部盘（不依赖 E/D 盘绝对路径）', not any(b in _src for b in _bad), None)


def main():
    t_json()
    t_talking()
    t_world()
    t_speak_main()
    t_single_instance()
    t_save_config()
    t_inner_acts()
    t_bounce()
    t_selfcheck()
    total = len(RESULTS)
    passed = sum(1 for ok, _n, _d in RESULTS if ok)
    print('-' * 68)
    print('第243轮 全量审查修复①：%d/%d PASS, %d FAIL' % (passed, total, total - passed))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
