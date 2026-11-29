"""探针：镜像修改器在 C&T 之前（镜像曲线本身，再转管型）。

对比三种顺序：
  A) 只有 C&T                    —— 干净单段
  B) C&T → 镜像（镜像管型）        —— 已支持（v0.31.0）
  C) 镜像 → C&T（镜像曲线再转管）  —— 本次要查

重点看 C 的顶点布局：两条 spline 拼接后，索引法等列是否仍成立。

blender -b "<user file>" --factory-startup -P tools/probe_mirror_before.py
"""
import collections
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_mirror_before.txt')
L = []


def P(*a):
    s = ' '.join(str(x) for x in a)
    print(s)
    L.append(s)


def analyze(tag, src, n, vmap_fn, uv_fn):
    import bpy
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(
        src.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
    nv, ne = len(me.vertices), len(me.edges)
    P('')
    P(f'=== {tag}')
    P(f'  修改器顺序: {[(m.name, m.type) for m in src.modifiers]}')
    P(f'  顶点 {nv} 边 {ne} | 顶点%N = {nv % n} | 若单段环数 {nv // n}')

    idx = [(e, min(e.vertices)) for e in me.edges
           if abs(e.vertices[0] - e.vertices[1]) == n
           and (me.vertices[e.vertices[0]].co - me.vertices[e.vertices[1]].co).length > 1e-6]
    P(f'  索引差==N 的边: {len(idx)}')
    if idx:
        base = min(m for _e, m in idx)
        cols = collections.Counter((m - base) % n for _e, m in idx)
        P(f'    base={base} (base%N={base % n}) | 列分布 {dict(sorted(cols.items()))}')
        # 严格"单一连续段"判据（旧 clean 检查）
        rings = nv // n
        strict = (nv % n == 0 and len(idx) == (rings - 1) * n)
        P(f'    旧 clean 判据（len==(环数-1)*N）: {strict}  '
          f'({len(idx)} vs {(rings - 1) * n})')

    vmap = vmap_fn(me)
    uv = uv_fn(me, vmap)
    P(f'  UV 纵边: {len(uv)}')
    if uv:
        P(f'    V 值: {sorted({round(v, 4) for _e, v in uv}, reverse=True)}')

    # V → 列 投票（用索引法定列）
    if idx and vmap:
        votes = {}
        base = min(m for _e, m in idx)
        for e, m in idx:
            v = None
            uv0 = vmap.get(e.vertices[0])
            if uv0 is not None:
                v = round(uv0[1], 4)
            if v is None:
                continue
            col = (m - base) % n
            votes.setdefault(v, collections.Counter())[col] += 1
        P('  V → 列 投票:')
        for v in sorted(votes, reverse=True):
            c = votes[v]
            tot = sum(c.values())
            best, hit = max(c.items(), key=lambda kv: kv[1])
            P(f'    V={v}: 列{best} {hit}/{tot} = {hit / tot:.1%}')
        # 一致性
        consistent = all(
            max(c.items(), key=lambda kv: kv[1])[1] >= sum(c.values()) * 0.9
            for c in votes.values())
        covers = len({max(c.items(), key=lambda kv: kv[1])[0]
                      for c in votes.values()}) == n
        P(f'    映射可信: {consistent and covers} (一致={consistent} 覆盖={covers})')

    # 当前 mark_longitudinal 实际效果
    from curve_hair import marks as MK
    prof, _k = MK.curve_profile(src)
    seam, sharp = MK.get_marks(prof)
    ns, nse, hit, total = MK.mark_longitudinal(
        me, None, seam, sharp, MK.profile_points2d(prof))
    P(f'  mark_longitudinal → 锐边 {ns} 缝合 {nse} 命中 {hit}/{total} 列')
    sharp_cols = {n - 1 - i for i in sharp}
    seam_cols = {n - 1 - i for i in seam}
    P(f'  预期锐边列 {sorted(sharp_cols)} | 缝合列 {sorted(seam_cols)}')
    if uv:
        sc = collections.Counter()
        sec = collections.Counter()
        v2c = {}
        if idx and vmap:
            votes = {}
            base = min(m for _e, m in idx)
            for e, m in idx:
                uv0 = vmap.get(e.vertices[0])
                if uv0 is None:
                    continue
                v = round(uv0[1], 4)
                votes.setdefault(v, collections.Counter())[(m - base) % n] += 1
            v2c = {v: max(c.items(), key=lambda kv: kv[1])[0] for v, c in votes.items()}
        for e, v in uv:
            c = v2c.get(v)
            if c is None:
                continue
            if e.use_edge_sharp:
                sc[c] += 1
            if e.use_seam:
                sec[c] += 1
        P(f'  实际锐边按列 {dict(sorted(sc.items()))}')
        P(f'  实际缝合按列 {dict(sorted(sec.items()))}')
        P(f'  锐边列正确: {set(sc) == sharp_cols} | 缝合列正确: {set(sec) == seam_cols}')

    bpy.data.meshes.remove(me)


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import marks as MK

    src = bpy.data.objects.get('hair.back')
    if src is None:
        P('没找到 hair.back')
        return
    prof, _k = MK.curve_profile(src)
    n = len(MK.profile_points2d(prof))
    P('源:', src.name, '| N =', n, '| 标记 seam', sorted(MK.get_marks(prof)[0]),
      'sharp', sorted(MK.get_marks(prof)[1]))

    c2 = MK.c2t_modifier(src)
    mir = next((m for m in src.modifiers if m.type == 'MIRROR'), None)
    P('C&T:', c2.name if c2 else None, '| 镜像:', mir.name if mir else None)

    analyze('A) 只有 C&T（基线）', src, n, MK._uv_vertex_map, MK._uv_vertical_edges)

    # B) C&T → 镜像（当前用户配置）
    if mir is not None:
        analyze('B) C&T → 镜像（镜像在管型之后）', src, n,
                MK._uv_vertex_map, MK._uv_vertical_edges)

    # C) 镜像 → C&T
    if mir is not None:
        src.modifiers.move(src.modifiers.find(mir.name), 0)
        bpy.context.view_layer.update()
        analyze('C) 镜像 → C&T（镜像在管型之前）', src, n,
                MK._uv_vertex_map, MK._uv_vertical_edges)

    curve_hair.unregister()


try:
    main()
except Exception as e:
    import traceback
    P('EXCEPTION', repr(e))
    P(traceback.format_exc())
finally:
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write('\n'.join(L))
    print('->', OUT)
