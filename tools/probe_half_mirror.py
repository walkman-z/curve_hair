"""探针：先标半网格，再加镜像修改器 —— 验证镜像是否保留锐边/缝合边属性。

用户思路：不要事后猜列号，而是
  1) 关掉 C&T 之后的修改器 → 求值出"干净半网格"
  2) 在干净网格上标边（布局规整，索引法 100% 可信）
  3) 把源曲线的镜像修改器设置搬到这个半网格对象上
  4) 应用（或保留）镜像 → 属性是否被复制？

用真实文件 hair.back 验证。

blender -b "<user file>" --factory-startup -P tools/probe_half_mirror.py
"""
import collections
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_half_mirror.txt')
L = []


def P(*a):
    s = ' '.join(str(x) for x in a)
    print(s)
    L.append(s)


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import marks as MK

    src = bpy.data.objects.get('hair.back')
    if src is None:
        P('没找到 hair.back')
        return
    c2 = MK.c2t_modifier(src)
    prof, kind = MK.curve_profile(src)
    n = len(MK.profile_points2d(prof))
    seam, sharp = MK.get_marks(prof)
    P('源:', src.name, '| N =', n, '| seam', sorted(seam), '| sharp', sorted(sharp))

    mods = list(src.modifiers)
    ci = mods.index(c2)
    after = mods[ci + 1:]
    P('C&T 之后的修改器:', [(m.name, m.type) for m in after])
    mir_src = next((m for m in after if m.type == 'MIRROR'), None)
    P('镜像设置: axis', tuple(mir_src.use_axis) if mir_src else None,
      '| merge', mir_src.use_mirror_merge if mir_src else None,
      '| threshold', mir_src.merge_threshold if mir_src else None)

    # ---- 1) 关掉 C&T 之后的修改器，求值出干净半网格
    saved = [(m, m.show_viewport) for m in after]
    for m in after:
        m.show_viewport = False
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    half = bpy.data.meshes.new_from_object(
        src.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
    for m, v in saved:
        m.show_viewport = v
    bpy.context.view_layer.update()

    P('')
    P('=== 干净半网格')
    P('  顶点', len(half.vertices), '边', len(half.edges), '| 顶点%N =', len(half.vertices) % n)

    # ---- 2) 在干净网格上标边（现有索引法）
    ns, nse, hit, total = MK.mark_longitudinal(half, None, seam, sharp,
                                              MK.profile_points2d(prof))
    P(f'  标记: 锐边 {ns} 缝合边 {nse} 命中 {hit}/{total} 列')
    # 列分布校验（干净网格上索引法可信）
    idx = [(e, min(e.vertices)) for e in half.edges
           if abs(e.vertices[0] - e.vertices[1]) == n
           and (half.vertices[e.vertices[0]].co - half.vertices[e.vertices[1]].co).length > 1e-6]
    base = min(m for _e, m in idx)
    sc = collections.Counter()
    sec = collections.Counter()
    for e, m in idx:
        col = (m - base) % n
        if e.use_edge_sharp:
            sc[col] += 1
        if e.use_seam:
            sec[col] += 1
    P('  锐边按列:', dict(sorted(sc.items())))
    P('  缝合按列:', dict(sorted(sec.items())))
    sharp_cols = {n - 1 - i for i in sharp}
    seam_cols = {n - 1 - i for i in seam}
    P('  预期 锐边列', sorted(sharp_cols), '缝合列', sorted(seam_cols))
    P('  列正确:', set(sc) == sharp_cols, set(sec) == seam_cols)
    half_ok = (set(sc) == sharp_cols and set(sec) == seam_cols)

    # ---- 3) 建半网格对象 + 镜像修改器
    ob = bpy.data.objects.new('__half_test', half)
    bpy.context.scene.collection.objects.link(ob)
    ob.matrix_world = src.matrix_world.copy()
    if mir_src is not None:
        mm = ob.modifiers.new('Mirror', 'MIRROR')
        mm.use_axis[0] = mir_src.use_axis[0]
        mm.use_axis[1] = mir_src.use_axis[1]
        mm.use_axis[2] = mir_src.use_axis[2]
        mm.use_mirror_merge = mir_src.use_mirror_merge
        mm.merge_threshold = mir_src.merge_threshold
        mm.use_clip = mir_src.use_clip
        mm.mirror_object = mir_src.mirror_object
        for a in ('use_bisect_axis', 'use_bisect_flip_axis'):
            if hasattr(mir_src, a):
                tgt = getattr(mm, a)
                srcv = getattr(mir_src, a)
                for k in range(3):
                    tgt[k] = srcv[k]
        P('')
        P('=== 半网格 + 镜像修改器（求值，不应用）')
        dg2 = bpy.context.evaluated_depsgraph_get()
        ev = ob.evaluated_get(dg2)
        me2 = ev.to_mesh()
        P('  顶点', len(me2.vertices), '边', len(me2.edges))
        ns2 = sum(1 for e in me2.edges if e.use_edge_sharp)
        nse2 = sum(1 for e in me2.edges if e.use_seam)
        P(f'  锐边 {ns2} 缝合边 {nse2}  （半网格上是 {ns} / {nse}）')
        P('  镜像是否复制了属性:', ns2 > ns and nse2 > nse)
        # 用 UV 校验列分布
        vmap = MK._uv_vertex_map(me2)
        uvv = MK._uv_vertical_edges(me2, vmap)
        P('  UV 纵边', len(uvv))
        if uvv:
            sc2 = collections.Counter()
            sec2 = collections.Counter()
            for e, v in uvv:
                col = round(v * n) % n if False else None
            ev.to_mesh_clear()
        else:
            ev.to_mesh_clear()

        # ---- 4) 应用镜像
        P('')
        P('=== 应用镜像后（bake 出来）')
        bpy.context.view_layer.objects.active = ob
        ob.select_set(True)
        try:
            bpy.ops.object.modifier_apply(modifier=mm.name)
            P('  应用成功')
        except Exception as e:
            P('  应用失败:', repr(e))
        me3 = ob.data
        ns3 = sum(1 for e in me3.edges if e.use_edge_sharp)
        nse3 = sum(1 for e in me3.edges if e.use_seam)
        P('  顶点', len(me3.vertices), '边', len(me3.edges))
        P(f'  锐边 {ns3} 缝合边 {nse3}')
        P(f'  相对半网格翻倍: 锐边 {ns}→{ns3}（{ns3 / max(ns,1):.2f}x）'
          f' 缝合 {nse}→{nse3}（{nse3 / max(nse,1):.2f}x）')
        # 平滑
        n_sm = sum(1 for p in me3.polygons if p.use_smooth)
        P(f'  平滑面 {n_sm}/{len(me3.polygons)}')

    bpy.data.objects.remove(ob, do_unlink=True)
    curve_hair.unregister()
    P('')
    P('半网格标记是否正确:', half_ok)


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
