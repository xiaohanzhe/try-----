# -*- coding: utf-8 -*-
u"""check220.py —— 第220轮回归锁：**`_item_prop_present` 返回对话句柄（修第218轮 R2）**。

起因（第219轮移植 118 修复后的真机 + 离线复测，见 `第219轮-…/report219.md`）
----------------------------------------------------------------
推门（`DoorProp`，无对话）之后锁能放；但**读可读物 / 存档点 / 调查物 / 拾取提示**之后
锁永远不放：`_item_prop_present` 返回的是台词原文（非空 str），而 `item_interact`
各 Prop 把返回值存进 `self.dialog`，`Interactable.dialog_done()` 判的是 `not self.dialog`
—— 非空 str 恒真 ⇒ `dialog_done()` 恒 False ⇒ `update(dt)` 永远走不到"解锁"。
真机表现：Z#2 可读物「发生了」，Z#3/#4 又「什么也没发生」。

修法（X2）
----------
`_item_prop_present` 改返回 `_ItemBubbleHandle`（`main.py` 模块级）：
  · 世代盒 `_item_bubble_seq`（单元素 list）在 `_item_menu_message` 里 +1 ⇒ 被新提示顶掉即失效；
  · 只有**这句话还在展示**时才为真：`typing_text == 这句` 且（打字中 / 流式中 /
    排在旁白页后且翻页计时在走）；展示完（打字停 + 轮到它那一页）即为假；
  · `dialog_done()` 在展示完后变真 ⇒ `_tick_item_props()` 的 `update(0.03)` 释放全局锁。

判据（五组）
------------
  A 接线（AST）：`_item_prop_present` 不再 `return text`，改返回 `_ItemBubbleHandle`，
    且先调 `_item_menu_message`；`_item_menu_message` 推进世代盒；类定义了 `__bool__`
  B 行为（真类 + 假 UI）：打字中/流式中/翻页等待 ⇒ 真；打完/被顶掉/被别的说话挤掉 ⇒ 假；
    `str(handle) == 台词原文`（旧用法兼容）
  C 端到端（真 `ReadableProp` + 真 `Interactable` + 真句柄）：打字中 update 不解锁（负控制）；
    展示完 update 解锁；冷却后下一次交互仍成立；**对照**：返回 str 的老行为永不解锁
  D 方法体接线（真 `RalseiPet._item_menu_message` / `_item_prop_present`，假宿主）：
    返回句柄、真值、顶掉失效、弹不出时如实判假（不假装"发生了"）
  E 守卫：句柄读的 `dialogue_ui` 字段（`typing_text`/`is_typing`/`_streaming`/
    `_typing_page`/`_page_idx`/`_page_timer`）在 `dialogue_ui.py` 里真的存在（防改名漂移）
  F 自身体检（无恒真、计数）

跑法
----
  C:\\Python311\\python.exe code-quality-audit\\第220轮-修R2对话句柄\\_tools\\check220.py
"""
import ast
import io
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.environ.get('RALSEI_ROUND220_ROOT')
                       or os.path.join(HERE, '..', '..', '..'))
PKG = os.path.join(ROOT, 'ralsei_pet')
MAIN = os.path.join(PKG, 'src', 'main.py')
COMP = os.path.join(PKG, 'modules', 'companion.py')
ITEMS = os.path.join(PKG, 'modules', 'item_interact.py')
DLG = os.path.join(PKG, 'modules', 'dialogue_ui.py')

ok = fail = 0
L = []


def check(name, cond, star=False, detail=None):
    global ok, fail
    line = ('[PASS] %s' % name) if cond else ('[FAIL] %s' % name)
    cond = bool(cond)
    if cond:
        ok += 1
    else:
        fail += 1
    L.append(line)
    print(line)
    if not cond and detail:
        d = '       detail: %s' % (detail,)
        L.append(d)
        print(d)


def rd(p):
    return io.open(p, 'r', encoding='utf-8', newline='').read()


def funcs_of(tree, cls=None):
    out = {}
    for n in ast.walk(tree):
        if cls is None:
            if isinstance(n, ast.FunctionDef):
                out.setdefault(n.name, n)
        elif isinstance(n, ast.ClassDef) and n.name == cls:
            for m in n.body:
                if isinstance(m, ast.FunctionDef):
                    out.setdefault(m.name, m)
    return out


def call_names(node):
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Attribute):
                out.append(f.attr)
            elif isinstance(f, ast.Name):
                out.append(f.id)
    return out


def class_node(tree, name):
    for n in ast.walk(tree):
        if isinstance(n, ast.ClassDef) and n.name == name:
            return n
    return None


# ===========================================================================
#  F0 · 被测文件在盘且可解析
# ===========================================================================
try:
    _src = rd(MAIN)
    _tree = ast.parse(_src)
    _ok_parse = True
    _err = None
except Exception as e:                                            # noqa: BLE001
    _src, _tree, _ok_parse, _err = '', None, False, repr(e)

check('F1 被测文件在盘且可解析（main.py）', _ok_parse, star=True, detail=_err)
if not _ok_parse:
    print('\r\n%d PASS / %d FAIL' % (ok, fail))
    sys.exit(1)

_F = funcs_of(_tree)

# ===========================================================================
#  A · 接线（AST）
# ===========================================================================
_cls = class_node(_tree, '_ItemBubbleHandle')
check('A1 ★★★ `main.py` 有 `_ItemBubbleHandle`（对话句柄类）', _cls is not None, star=True)
if _cls is not None:
    _m = funcs_of(_cls)
    check('A2 ★★★ 句柄类定义了 `__bool__`（`dialog_done()` 靠它判真假）',
          '__bool__' in _m, star=True, detail=str(sorted(_m)))
else:
    check('A2（缺 _ItemBubbleHandle）', False)

_pres = _F.get('_item_prop_present')
if _pres is not None:
    _ret_names = []
    _bad_ret_text = False
    for n in ast.walk(_pres):
        if isinstance(n, ast.Return) and n.value is not None:
            if isinstance(n.value, ast.Name) and n.value.id == 'text':
                _bad_ret_text = True
            if isinstance(n.value, ast.Call):
                f = n.value.func
                _ret_names.append(f.id if isinstance(f, ast.Name)
                                  else (f.attr if isinstance(f, ast.Attribute) else '?'))
    check('A3 ★★★ `_item_prop_present` 不再 `return text`（旧的 str 恒真 ⇒ 锁永不释放）',
          not _bad_ret_text, star=True)
    check('A4 ★★★ `_item_prop_present` 真返回 `_ItemBubbleHandle(...)`',
          '_ItemBubbleHandle' in _ret_names, star=True, detail='returns=%r' % (_ret_names,))
    _cn = call_names(_pres)
    check('A5 ★★ `_item_prop_present` 先弹提示（`_item_menu_message`）再取句柄',
          '_item_menu_message' in _cn and '_ItemBubbleHandle' in _cn,
          star=True, detail=str(sorted(set(_cn))))
else:
    for k in ('A3', 'A4', 'A5'):
        check('%s（缺 _item_prop_present）' % k, False)

_mm = _F.get('_item_menu_message')
if _mm is not None:
    _bump = False
    for n in ast.walk(_mm):
        if isinstance(n, ast.Attribute) and n.attr == '_item_bubble_seq':
            _bump = True
    check('A6 ★★★ `_item_menu_message` 推进气泡世代盒（`_item_bubble_seq`）',
          _bump, star=True)
else:
    check('A6（缺 _item_menu_message）', False)

# ===========================================================================
#  B/C/D · 行为级（真 main 模块；不构造 RalseiPet）
# ===========================================================================
_M = None
_imp_err = None
try:
    sys.path.insert(0, PKG)
    sys.path.insert(0, os.path.join(PKG, 'src'))
    import main as _M                                   # noqa: E402
except Exception as e:                                            # noqa: BLE001
    _M, _imp_err = None, repr(e)

_H = getattr(_M, '_ItemBubbleHandle', None) if _M is not None else None
_COMP = None
_IT = None
try:
    sys.path.insert(0, PKG)
    from modules import companion as _COMP              # noqa: E402
    from modules import item_interact as _IT            # noqa: E402
except Exception as e:                                            # noqa: BLE001
    _IT_ERR = repr(e)
else:
    _IT_ERR = None


class _FakeTimer(object):
    def __init__(self, active=False):
        self.active = bool(active)

    def isActive(self):                      # noqa: N802 (Qt 命名)
        return self.active


class _FakeUI(object):
    """够 `_ItemBubbleHandle` + `_item_menu_message` 用的最小 UI 桩。"""

    def __init__(self):
        self.typing_text = ''
        self.is_typing = False
        self._streaming = False
        self._typing_page = -1
        self._page_idx = 0
        self._page_timer = _FakeTimer(False)
        self.fail_add = False

    def add_dialogue(self, speaker, text, face_type='normal'):
        if self.fail_add:
            raise RuntimeError('fake dialogue boom')
        self.typing_text = text
        self.is_typing = True
        self._streaming = False
        self._typing_page = self._page_idx

    def show_dialogue(self):
        pass


if _H is not None and _COMP is not None and _IT is not None:
    # ---- B 句柄真假语义 ----
    try:
        _u = _FakeUI()
        _u.typing_text = '* 告示'
        _u.is_typing = True
        _box = [1]
        _h = _H(_u, 1, '* 告示', seq_box=_box)
        _b1 = bool(_h)
        _u.is_typing = False
        _b2 = bool(_h)                     # 打完（tp == pi）⇒ 假
        _u._streaming = True
        _u.is_typing = False
        _b3 = bool(_h)                     # 流式中 ⇒ 真
        _u._streaming = False
        _u._typing_page = 2
        _u._page_idx = 0
        _u._page_timer = _FakeTimer(True)
        _b4 = bool(_h)                     # 排在旁白页后、翻页计时在走 ⇒ 真
        _u._page_timer = _FakeTimer(False)
        _b5 = bool(_h)                     # 计时停了（被收起）⇒ 假
        _u._page_timer = _FakeTimer(True)
        _u.typing_text = '* 别的话'
        _b6 = bool(_h)                     # 被别的说话挤掉 ⇒ 假
        _u.typing_text = '* 告示'
        _u.is_typing = True
        _u._typing_page = 0
        _u._page_idx = 0
        _b7 = bool(_h)
        _box[0] = 2
        _b8 = bool(_h)                     # 被新提示顶掉（世代盒 +1）⇒ 假
        _b9 = (str(_h) == '* 告示')
        _b10 = (bool(_H(None, 1, '* 告示', seq_box=None)) is False)
        check('B1 ★★★ 句柄语义：打字中 ⇒ 真', _b1 is True, star=True, detail='got %r' % (_b1,))
        check('B2 ★★★ 句柄语义：打完（不在打字/翻页/流式）⇒ 假（`dialog_done()` 才为真）',
              _b2 is False, star=True, detail='got %r' % (_b2,))
        check('B3 ★★ 句柄语义：流式中 ⇒ 真', _b3 is True, detail='got %r' % (_b3,))
        check('B4 ★★ 句柄语义：排在旁白页后且翻页计时在走 ⇒ 真', _b4 is True, detail='got %r' % (_b4,))
        check('B5 ★★ 句柄语义：翻页计时停了（气泡被收起）⇒ 假', _b5 is False, detail='got %r' % (_b5,))
        check('B6 ★★ 句柄语义：被别的说话挤掉（typing_text 变了）⇒ 假', _b6 is False, detail='got %r' % (_b6,))
        check('B7 ★★ 配对对照：未顶掉/仍在打字时 ⇒ 真（B8 有鉴别力）', _b7 is True, detail='got %r' % (_b7,))
        check('B8 ★★★ 句柄语义：被新提示顶掉（世代盒 +1）⇒ 旧句柄立刻判假', _b8 is False,
              star=True, detail='got %r' % (_b8,))
        check('B9 ★★ `str(handle)` 仍等于台词原文（日志/旧用法兼容）', _b9 is True)
        check('B10 ★★ 没有 dialogue_ui（None）⇒ 如实判假（不假装"发生了"）', _b10 is True)
    except Exception as e:                                        # noqa: BLE001
        check('B 行为级（构造失败）', False, detail=repr(e))

    # ---- C 端到端：真 ReadableProp + 真 Interactable + 真句柄 ----
    try:
        _u2 = _FakeUI()
        _box2 = [1]

        def _present(text, actor=None, _u=_u2, _b=_box2):
            _u.add_dialogue('ralsei', text, 'normal')
            return _H(_u, _b[0], text, seq_box=_b)

        _bus = _COMP.InteractBus()
        _pr = _IT.ReadableProp('t#r', '* 上面写着些什么。', present=_present, bus=_bus)
        _c1 = (_pr.interact(None) is True and _bus.locked is True
               and _pr.myinteract == _COMP.Interactable.MYINTERACT_DIALOG
               and isinstance(_pr.dialog, _H) and bool(_pr.dialog) is True)
        for _i in range(3):
            _pr.update(0.03)
        _c2 = (_bus.locked is True and _pr.dialog_done() is False)
        _u2.is_typing = False            # 展示完（当场打完，tp == pi）
        _done_now = _pr.dialog_done()
        _rel = _pr.update(0.03)
        _c3 = (_done_now is True and _rel is True and _bus.locked is False
               and _pr.myinteract == _COMP.Interactable.MYINTERACT_IDLE
               and _pr.cooldown > 0)
        _pr.update(0.2)                  # 冷却走完
        _u2.is_typing = False
        _c4 = (_pr.interact(None) is True and _bus.locked is True)

        # 对照：老行为（present 返回 str）⇒ dialog_done 恒 False、update 永不解锁
        _bus2 = _COMP.InteractBus()
        _old = _IT.ReadableProp('t#old', '* 上面写着些什么。',
                                present=lambda t, a=None: t, bus=_bus2)
        _o1 = _old.interact(None)
        for _i in range(5):
            _old.update(0.03)
        _c5 = (_o1 is True and _old.dialog_done() is False and _bus2.locked is True)

        check('C1 ★★★ 端到端：ReadableProp 交互成功 ⇒ 持锁、状态=DIALOG、dialog 是句柄',
              _c1, star=True)
        check('C2 ★★★ 负控制：还在打字时 update ×3 **不**解锁（不许提前放锁）', _c2, star=True)
        check('C3 ★★★ 展示完 ⇒ `dialog_done()` 真 ⇒ `update(0.03)` 解锁（进冷却）', _c3, star=True)
        check('C4 ★★★ 冷却走完 ⇒ 下一次交互仍成立（"下一次 Z 仍可用"）', _c4, star=True)
        check('C5 ★★★ 对照：present 返回 str（老行为）⇒ dialog_done 恒假、update ×5 仍锁死（重现 R2）',
              _c5, star=True)
    except Exception as e:                                        # noqa: BLE001
        check('C 端到端（构造失败）', False, detail=repr(e))

    # ---- D 方法体接线：真 RalseiPet 方法 + 假宿主 ----
    try:
        _u3 = _FakeUI()
        _host = types.SimpleNamespace(dialogue_ui=_u3)
        _host._item_menu_message = types.MethodType(
            _M.RalseiPet._item_menu_message, _host)
        _h1 = _M.RalseiPet._item_prop_present(_host, '* 告示 A')
        _d1 = (isinstance(_h1, _H) and bool(_h1) is True
               and _u3.typing_text == '* 告示 A')
        _h2 = _M.RalseiPet._item_prop_present(_host, '* 告示 B')
        _d2 = (bool(_h1) is False and isinstance(_h2, _H) and bool(_h2) is True
               and _u3.typing_text == '* 告示 B')
        _u3.is_typing = False
        _d3 = (_h2.dialog_done() if hasattr(_h2, 'dialog_done')
               else (not bool(_h2))) is True
        _u4 = _FakeUI()
        _u4.fail_add = True
        _host4 = types.SimpleNamespace(dialogue_ui=_u4)
        _host4._item_menu_message = types.MethodType(
            _M.RalseiPet._item_menu_message, _host4)
        _h4 = _M.RalseiPet._item_prop_present(_host4, '* 弹不出来的告示')
        _d4 = (isinstance(_h4, _H) and bool(_h4) is False)
        check('D1 ★★★ 真 `_item_prop_present`（假宿主）⇒ 返回句柄、真值、前台文本对得上',
              _d1, star=True)
        check('D2 ★★★ 再弹一条 ⇒ 旧句柄立刻判假、新句柄为真（世代盒推进）', _d2, star=True)
        check('D3 ★★ 展示完 ⇒ 句柄判假（`not dialog` 真）', _d3 is True, detail='got %r' % (_d3,))
        check('D4 ★★ 气泡弹不出来（add_dialogue 抛异常）⇒ 如实判假（不假装"发生了"）',
              _d4 is True)
    except Exception as e:                                        # noqa: BLE001
        check('D 方法体接线（构造失败）', False, detail=repr(e))
else:
    for _k in ('B1~B10', 'C1~C5', 'D1~D4'):
        check('%s（import main/companion/item_interact 失败）' % _k, False,
              detail=_imp_err or _IT_ERR)

# ===========================================================================
#  E · 守卫：句柄读的 dialogue_ui 字段真的存在（防改名漂移）
# ===========================================================================
try:
    _dui = rd(DLG)
    _dt = ast.parse(_dui)
    _self_attrs = set()
    for n in ast.walk(_dt):
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) \
                and n.value.id == 'self':
            _self_attrs.add(n.attr)
    _want = {'typing_text', 'is_typing', '_streaming', '_typing_page',
             '_page_idx', '_page_timer'}
    _miss = sorted(_want - _self_attrs)
    check('E1 ★★★ 句柄读的 dialogue_ui 字段全在盘上（typing_text/is_typing/…）',
          not _miss, star=True, detail='缺=%r' % (_miss,))
    check('E2 ★★ `dialogue_ui` 有 `isActive` 计时器（`_page_timer` 是 QTimer）',
          'isActive' in _dui or 'QTimer' in _dui, star=True)
except Exception as e:                                            # noqa: BLE001
    check('E 守卫（dialogue_ui.py 不可解析）', False, detail=repr(e))

# ===========================================================================
#  F · 判据自身体检
# ===========================================================================
_taut = []
_self = ast.parse(rd(os.path.abspath(__file__)))
for n in ast.walk(_self):
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'check':
        if len(n.args) >= 2 and isinstance(n.args[1], ast.Constant) \
                and n.args[1].value is True:
            _taut.append(getattr(n, 'lineno', '?'))
check('F2 ★★★ 本文件**无恒真判据**（AST 查 `check(..., True)`）', not _taut,
      star=True, detail='命中行=%r' % (_taut,))
check('F3 ★ 断言条数记账一致', ok + fail >= 25, detail='ok=%d fail=%d' % (ok, fail))

print('')
print(u'结论：%d PASS / %d FAIL' % (ok, fail))
sys.exit(1 if fail else 0)
