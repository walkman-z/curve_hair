"""诊断：烘焙出的网格在"缝合边划界"下的连通岛情况。

回答两个问题：
  1) 烘焙结果里 use_seam 的边到底在不在
  2) 按缝合边切分，这个网格应该分成几块？（Ctrl+L 勾「划界>缝边」的预期）
     如果只有 1 块，说明封盖（Caps）把各列连通了

blender -b "<user file>" --factory-startup -P tools/probe_seam_islands.py
"""
import collections
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_seam_islands.txt')
L = []


def P(*a):
    s = ' '.join(str(x) for x in a)
    print(s)
    L.append(s)


def islands_of(bm, delimit_seam=True):
    """按缝合边切分连通岛，返回 [[face,...], ...]"""
    seen = set()
    out = []
    for f in bm.faces:
        if f.index in seen:
            continue
        stack = [f]
        seen.add(f.index)
        comp = []
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for e in cur.edges:
                if delimit_seam and e.seam:
                    continue
                for nf in e.link_faces:
                    if nf is cur or nf.index in seen:
                        continue
                    seen.add(nf.index)
                    stack.append(nf)
        out.append(comp)
    return out


def main():
    import bmesh
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import marks as MK

    src = bpy.data.objects.get('hair.back')
    if src is None:
        for ob in bpy.data.objects:
            if ob.type == 'CURVE' and MK.c2t_modifier(ob) is not None:
                src = ob
                break
    P('源曲线:', src.name if src else '未找到')
    if src is None:
        return
    c2 = MK.c2t_modifier(src)
    prof, kind = MK.curve_profile(src)
    n = len(MK.profile_points2d(prof))
    seam, sharp = MK.get_marks(prof)
    P(f'N={n} | 轮廓 {prof.name} | seam标记 {sorted(seam)} sharp标记 {sorted(sharp)}')
    P('修改器:', [(m.name, m.type) for m in src.modifiers])
    P('C&T Caps =', MK._input(c2, 'Socket_39'),
      '| Resample =', MK._input(c2, 'Socket_36'))

    # 烘焙
    bpy.context.view_layer.objects.active = src
    src.select_set(True)
    res = bpy.ops.curve_hair.c2t_bake_marked()
    P('烘焙:', res)
    tgt = bpy.context.view_layer.objects.active
    me = tgt.data
    P('网格:', tgt.name, '| 顶点', len(me.vertices), '边', len(me.edges),
      '面', len(me.polygons))

    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    bm.edges.ensure_lookup_table()

    n_seam = sum(1 for e in bm.edges if e.seam)
    n_sharp = sum(1 for e in bm.edges if e.smooth is False)
    P('')
    P(f'网格里 use_seam 的边: {n_seam} 条')
    P(f'网格里 锐边(smooth=False): {n_sharp} 条')
    P('面顶点数分布:', dict(sorted(collections.Counter(len(f.verts) for f in bm.faces).items())))

    # 封盖识别：面法线是否近似平行于曲线方向 / 顶点是否都在端部环上
    zs = [v.co.z for v in bm.verts]
    zmin, zmax = min(zs), max(zs)
    P(f'Z 范围 {zmin:.3f} .. {zmax:.3f}')
    cap_faces = []
    for f in bm.faces:
        span = max(v.co.z for v in f.verts) - min(v.co.z for v in f.verts)
        if span < 1e-6:
            cap_faces.append(f)
    P(f'疑似封盖面（所有顶点同一 Z）: {len(cap_faces)} 个'
      f'，顶点数 {dict(sorted(collections.Counter(len(f.verts) for f in cap_faces).items()))}')

    # ---- 按缝合边切分
    isl = islands_of(bm, delimit_seam=True)
    sizes = sorted((len(c) for c in isl), reverse=True)
    P('')
    P(f'按缝合边切分 → {len(isl)} 个岛')
    P('  岛大小前 10:', sizes[:10])
    P('  岛大小分布:', dict(sorted(collections.Counter(sizes).items())))

    # ---- 不划界
    isl2 = islands_of(bm, delimit_seam=False)
    P('')
    P(f'不划界（Ctrl+L 默认）→ {len(isl2)} 个岛，大小 {[len(c) for c in isl2][:5]}')

    # ---- 若把封盖面排除后再按缝合边切分
    if cap_faces:
        cap_ids = {f.index for f in cap_faces}
        seen = set()
        isl3 = []
        for f in bm.faces:
            if f.index in cap_ids or f.index in seen:
                continue
            stack = [f]
            seen.add(f.index)
            comp = []
            while stack:
                cur = stack.pop()
                comp.append(cur)
                for e in cur.edges:
                    if e.seam:
                        continue
                    for nf in e.link_faces:
                        if nf is cur or nf.index in seen or nf.index in cap_ids:
                            continue
                        seen.add(nf.index)
                        stack.append(nf)
            isl3.append(comp)
        s3 = sorted((len(c) for c in isl3), reverse=True)
        P('')
        P(f'排除封盖面后按缝合边切分 → {len(isl3)} 个岛')
        P('  岛大小前 10:', s3[:10])

    # ---- 每个岛横跨哪些列（用 UV 的 V 判断）
    vmap = MK._uv_vertex_map(me)
    if vmap and len(isl) <= 12:
        P('')
        P('各岛覆盖的 V 值（列）:')
        for k, comp in enumerate(isl[:12]):
            vs = set()
            for f in comp:
                for v in f.verts:
                    uv = vmap.get(v.index)
                    if uv:
                        vs.add(round(uv[1], 3))
            P(f'  岛{k}: {len(comp)} 面, V={sorted(vs)}')

    bm.free()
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
