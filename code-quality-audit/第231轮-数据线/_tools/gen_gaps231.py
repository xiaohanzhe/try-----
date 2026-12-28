# -*- coding: utf-8 -*-
"""第231轮 · 生成 `ralsei_pet/assets/scenes/_gaps.json`（数据线缺口登记）。

用户口径（2026-12-28 逐条裁定）：「8，9,10,11，12,那就做」—— 数据线四项。
本轮**只登记、不猜**：
  · `_worlds.json` 1156 间 unknown —— 第48轮纪律 2「不猜」+ 第77轮 C3/C4 + 第80轮 E 锁死；
  · bg=None 1330 间 —— 838 张 bg 全部已接线（0 张闲置）⇒ 没有可接的现成素材；
  · `_routes.json` 437 间无出边 —— 只有 21 间有门对象，其余 416 间连门都没有。

用法（仓库根）::

    C:\\Python311\\python.exe "code-quality-audit/第231轮-数据线/_tools/gen_gaps231.py"
"""
import io
import json
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

HERE = os.path.abspath(os.path.dirname(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
PET = os.path.join(ROOT, 'ralsei_pet')
SCN = os.path.join(PET, 'assets', 'scenes')
MODS = os.path.join(PET, 'modules')
if MODS not in sys.path:
    sys.path.append(MODS)

import scene_system as SS  # noqa: E402


def _load(p):
    with io.open(p, 'r', encoding='utf-8') as fh:
        return json.load(fh)


def main():
    idx = SS.load_index()
    scenes = idx.get('scenes') or {}

    # ---- 1) _worlds.json unknown
    w = _load(os.path.join(SCN, '_worlds.json'))
    unk_by = {}
    dr_unk = []
    for ch, m in (w.get('rooms') or {}).items():
        n = sum(1 for v in m.values() if v == 'unknown')
        if n:
            unk_by[ch] = n
        if ch in ('ch1', 'ch2', 'ch3', 'ch4', 'ch5'):
            for rid, v in m.items():
                if v == 'unknown':
                    dr_unk.append('%s:%s' % (ch, rid))
    dr_unk.sort()

    # ---- 2) bg=None
    nobg_by = {}
    withbg = 0
    used = set()
    for sid, ent in scenes.items():
        sc = SS.load_scene(sid, entry=ent)
        bg = getattr(sc, 'bg', None) if sc is not None else None
        if bg:
            withbg += 1
            used.add(os.path.basename(bg))
        else:
            ch = sid.split('.')[0]
            nobg_by[ch] = nobg_by.get(ch, 0) + 1
    bgdir = os.path.join(SCN, 'bg')
    files = set(f for f in os.listdir(bgdir) if f.lower().endswith('.png'))

    # ---- 3) 无出边
    routes = _load(os.path.join(SCN, '_routes.json'))['routes']
    outdeg = {}
    for r in routes:
        s = r.get('when_scene')
        if s:
            outdeg[s] = outdeg.get(s, 0) + 1
    no_out = [sid for sid in scenes if outdeg.get(sid, 0) == 0]
    no_out_by = {}
    with_door = 0
    for sid in no_out:
        ch = sid.split('.')[0]
        no_out_by[ch] = no_out_by.get(ch, 0) + 1
        sc = SS.load_scene(sid, entry=scenes[sid])
        objs = getattr(sc, 'objects', None) or () if sc is not None else ()
        if any(isinstance(o, dict) and 'door' in str(o.get('src', '')).lower() for o in objs):
            with_door += 1

    doc = {
        'schema_version': 1,
        'note': ('第231轮：数据线缺口登记（只登记，不猜）。'
                 '生成器 = code-quality-audit/第231轮-数据线/_tools/gen_gaps231.py；'
                 '判据 = check231（数字必须与现网一致）。'),
        'worlds_unknown': {
            'total': sum(unk_by.values()),
            'by_chapter': dict(sorted(unk_by.items())),
            'deltarune': dr_unk,
            'why': ('第48轮纪律 2「不猜」+ 第77轮 C3/C4 + 第80轮 E：跨作品没有 '
                    'global.darkzone 取证；Deltarune 那 4 间是光区域里名字带 _dark 的'
                    '可疑房间（room_krisroom_dark / room_town_krisyard_dark）。'),
        },
        'bg_missing': {
            'total': sum(nobg_by.values()),
            'by_chapter': dict(sorted(nobg_by.items())),
            'bg_with_image': withbg,
            'bg_files': len(files),
            'bg_files_unused': len(files - used),
            'why': ('838 间有 bg（其中 desktop 是 __transparent__，837 个 png 文件'
                    '全部已接线、0 张闲置）⇒ 这 1330 间没有可接的现成素材；'
                    'uty 287 / outertale 244 无任何素材源；Deltarune 779 的补图要动 '
                    'E 盘备份（待拍板 4，素材零像素改红线）。'),
        },
        'routes_no_out': {
            'total': len(no_out),
            'by_chapter': dict(sorted(no_out_by.items())),
            'with_door_object': with_door,
            'why': ('437 间里只有 21 间有门对象（obj_door*），其余 416 间连门都没有 '
                    '⇒ 补边 = 编造。'),
        },
    }
    out = os.path.join(SCN, '_gaps.json')
    with io.open(out, 'w', encoding='utf-8', newline='\n') as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write('\n')
    print('wrote', out)
    print(json.dumps(doc, ensure_ascii=False, indent=2)[:1200])


if __name__ == '__main__':
    main()
