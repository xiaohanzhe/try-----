# -*- coding: utf-8 -*-
r"""check239 —— `pick_insert_after_by_foot_y` 下沿并列时取 z 序更靠后的那扇当锚点（第239轮）。

楼诊断 · 低「`pick_insert_after_by_foot_y` 并列取 z 更前」。

Y 排序口径（第178轮）：窗口下沿 > 宠物脚底 ⇒ 窗口在宠物前面（挡住它）。
Win32 的 z 链（`z_order` 0 = 最前，越大越靠后）里「插到 A 之后」= 紧贴 A 的**后面**。
两扇前挡者下沿并列时：
  · 锚点取**更靠前**的 A（`z_order` 更小，改前）⇒ 宠物排在 A 后面、却仍在 B **前面**
    ⇒ B 照样挡住宠物（与 Y 排序矛盾）；
  · 锚点取**更靠后**的 B（`z_order` 更大，本轮）⇒ A … B, 宠物 … ⇒ 两扇都在宠物前面 ✓。

改法：`key = (bottom, -(w.get('z_order') or 0))`（原来 `(bottom, w.get('z_order') or 0)`）。
`check178 A12` 原来断言 anchor == 52（z 更小）并写「宠物落在两者之后」—— 该理由不成立，
本轮按真实语义把 A12 的期望改成 51（z 更大）。

★ 零网络、零外部盘、零 Qt 构造。
"""
import ast
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

HERE = os.path.abspath(os.path.dirname(__file__))
ROUND = os.path.abspath(os.path.join(HERE, '..'))
REPO = os.path.abspath(os.path.join(ROUND, '..', '..'))
PET = os.path.join(REPO, 'ralsei_pet')
MODS = os.path.join(PET, 'modules')
FM_PY = os.path.join(MODS, 'floor_manager.py')

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
for _p in (os.path.join(PET, 'src'), MODS):
    if _p not in sys.path:
        sys.path.append(_p)

import floor_manager as FM  # noqa: E402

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


SRC = _read(FM_PY)
PICK = FM.pick_insert_after_by_foot_y
HWND_TOP = FM.HWND_TOP


def _w(hwnd, z=None, bottom=800):
    d = {'hwnd': hwnd, 'rect': (0, 0, 10, bottom)}
    if z is not None:
        d['z_order'] = z
    return d


def t_behavior():
    print('\n[A] 行为级（纯函数 pick_insert_after_by_foot_y）')
    a, info = PICK(500, [_w(51, 5), _w(52, 2)])
    check('A1 下沿并列（z 5 vs 2）⇒ 取 z 更大（更靠后）的 51 当锚点',
          a == 51 and info.get('n_front') == 2, (a, info))

    a2, _i2 = PICK(500, [_w(61, 1), _w(62, 9)])
    check('A2 反序（z 1 vs 9）⇒ 取 z=9 的 62', a2 == 62, a2)

    a3, _i3 = PICK(500, [_w(71, 1), _w(72, 4), _w(73, 7)])
    check('A3 三扇并列（z 1/4/7）⇒ 取 z 最大的 73', a3 == 73, a3)

    a4, _i4 = PICK(500, [_w(81, 9, bottom=900), _w(82, 1, bottom=700)])
    check('A4 下沿不同 ⇒ 仍取下沿最小的 82（与 z 无关）', a4 == 82, a4)

    a5, i5 = PICK(500, [_w(91, 1, bottom=400)])
    check('A5 负控制：没有前挡者（下沿 400 <= 脚底 500）⇒ HWND_TOP',
          a5 == HWND_TOP and i5.get('reason') == 'frontmost', (a5, i5))

    a6, i6 = PICK(500, [_w(101, 1, bottom=500), _w(102, 2, bottom=501)])
    check('A6 下沿 == 脚底 不算前挡者（只有 501 那扇算）⇒ anchor=102, n_front=1',
          a6 == 102 and i6.get('n_front') == 1, (a6, i6))

    a7, i7 = PICK(500, [_w(111), _w(112)])
    check('A7 z_order 缺失（None）并列 ⇒ 不崩，n_front=2，anchor 是其中一扇',
          a7 in (111, 112) and i7.get('n_front') == 2, (a7, i7))

    # A8 语义核验：模拟 Win32 z 链（0 = 最前）。把宠物插到 anchor 之后，
    #    「在两扇之后」⇔ 宠物在链上的下标 > 两扇的下标。
    wins = [_w(51, 5), _w(52, 2)]
    chain = [52, 51]                       # z_order 2 在前、5 在后
    anchor, _i8 = PICK(500, wins)
    pet_at = chain.index(anchor) + 1       # 插到 anchor 后面
    zmap = {52: 0, 51: 1}
    check('A8 语义：插到锚点之后 ⇒ 宠物排在两扇前挡者之后（下标 > 两扇）',
          pet_at > zmap[52] and pet_at > zmap[51], (anchor, pet_at, zmap))


def t_source():
    print('\n[B] 源码级（剥注释）')
    code = _func_code(SRC, 'pick_insert_after_by_foot_y').replace(' ', '')
    check('B1 排序键用 `-(w.get(z_order) or 0)`（z 越大越优先）',
          "key=(bottom,-(w.get('z_order')or0))" in code, None)
    code_gi = _func_code(SRC, 'get_insert_after_hwnd')
    check('B2 接线未断：get_insert_after_hwnd 仍调用 pick_insert_after_by_foot_y',
          'pick_insert_after_by_foot_y(foot_y,self.floors)' in code_gi.replace(' ', ''), None)


def t_selfcheck():
    print('\n[C] 自检')
    raw = open(FM_PY, 'rb').read()
    check('C1 floor_manager.py 无 BOM', not raw.startswith(b'\xef\xbb\xbf'), None)
    names = [n for _ok, n, _d in RESULTS]
    check('C2 判据名无重复', len(names) == len(set(names)), len(names))
    check('C3 判据条数固定（不随环境变）', len(RESULTS) == 12, len(RESULTS))
    _src = _read(__file__)
    _bad = [x + y for x in ('E', 'D') for y in (':/', ':\\')]
    check('C4 零外部盘（不依赖 E/D 盘绝对路径）',
          not any(b in _src for b in _bad), None)


def main():
    t_behavior()
    t_source()
    t_selfcheck()
    total = len(RESULTS)
    passed = sum(1 for ok, _n, _d in RESULTS if ok)
    print('-' * 68)
    print('第239轮 并列锚点：%d/%d PASS, %d FAIL' % (passed, total, total - passed))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
