"""诊断用户真实文件：hair.back / hair.back_mesh 的标记状况。

blender -b "<file>" --factory-startup -P tools/diag_user_file.py
只读，不保存。
"""
import collections
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_diag_user.txt')
L = []


def P(*a):
    s = ' '.join(str(x) for x in a)
    print(s)
    L.append(s)


def v(xs, nd=4):
    return tuple(round(float(x), nd) for x in xs)


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import marks as MK

    P('=== Blender', bpy.app.version_string, '| 文件:',
      bpy.data.filepath)

    names = [n for n in bpy.data.objects.keys()
             if 'hair.back' in n or 'hair_back' in n]
    P('相关对象:', names)

    src = bpy.data.objects.get('hair.back')
    mesh_ob = bpy.data.objects.get('hair.back_mesh')

    if src is not None:
        P('')
        P('---- 源曲线 hair.back')
        P('  type:', src.type)
        P('  矩阵位置:', v(src.location), '| 旋转(度):',
          v([__import__('math').degrees(a) for a in src.rotation_euler], 2),
          '| 缩放:', v(src.scale))
        P('  父级:', src.parent.name if src.parent else None)
        P('  视口隐藏:', src.hide_get(), '| 渲染隐藏:', src.hide_render)
        P('  修改器:')
        for i, m in enumerate(src.modifiers):
            ng = getattr(m, 'node_group', None)
            P(f'    [{i}] {m.name} | type={m.type} | show_viewport={m.show_viewport}'
              f' | show_render={m.show_render}'
              + (f' | 节点组={ng.name}' if ng else ''))
            if m.type == 'MIRROR':
                P(f'          use_axis={tuple(m.use_axis)}'
                  f' mirror_object={getattr(getattr(m,"mirror_object",None),"name",None)}'
                  f' use_bisect_axis={tuple(getattr(m,"use_bisect_axis",(0,0,0)))}'
                  f' use_clip={m.use_clip}'
                  f' use_mirror_merge={m.use_mirror_merge}'
                  f' merge_threshold={m.merge_threshold}')
        prof, kind = MK.curve_profile(src)
        P('  轮廓来源:', kind, '|', prof.name if prof else None)
        if prof is not None:
            seam, sharp = MK.get_marks(prof)
            P('  标记: 缝合', sorted(seam), '| 锐边', sorted(sharp))
            P('  轮廓点数:', len(MK.profile_points2d(prof)))
            P('  轮廓点坐标:', [v(p, 3) for p in MK.profile_points2d(prof)])
        c2 = MK.c2t_modifier(src)
        if c2 is not None:
            P('  C&T N =', MK.ring_n_of(c2),
              '| ProfileMode =', MK._input(c2, 'Socket_4'),
              '| Caps =', MK._input(c2, 'Socket_39'))
        P('  标记属性 hc_marks:', prof.get(MK.MARK_PROP) if prof else None)

    if mesh_ob is not None:
        P('')
        P('---- 网格 hair.back_mesh')
        me = mesh_ob.data
        P('  type:', mesh_ob.type, '| 顶点', len(me.vertices), '| 边', len(me.edges),
          '| 面', len(me.polygons))
        P('  视口隐藏:', mesh_ob.hide_get(), '| 渲染隐藏:', mesh_ob.hide_render)
        P('  修改器:', [(m.name, m.type) for m in mesh_ob.modifiers])
        P('  来源标记 hc_baked_from:', mesh_ob.get(MK.BAKED_FROM))
        n_sharp = sum(1 for e in me.edges if e.use_edge_sharp)
        n_seam = sum(1 for e in me.edges if e.use_seam)
        P(f'  锐边 {n_sharp} 条 | 缝合边 {n_seam} 条')
        P('  平滑面:', sum(1 for p in me.polygons if p.use_smooth), '/', len(me.polygons))
        uvl = [ul.name for ul in me.uv_layers]
        P('  UV 层:', uvl)

        # 分析实际网格布局
        vmap = MK._uv_vertex_map(me)
        P('  有 UV 顶点:', len(vmap), '/', len(me.vertices))
        if vmap:
            vs = collections.Counter(round(uv[1], 4) for uv in vmap.values())
            P('  V 分布:', dict(sorted(vs.items())))
            us = sorted({round(uv[0], 4) for uv in vmap.values()})
            P('  U 取值数:', len(us), '前5', us[:5], '后3', us[-3:])

        n = 3
        if prof is not None:
            n = len(MK.profile_points2d(prof)) or 3
        P('  假定轮廓点数 N =', n)
        uvv = MK._uv_vertical_edges(me, vmap)
        P('  UV 法纵边:', len(uvv))
        if uvv:
            P('    UV 列分布:',
              dict(sorted(collections.Counter(round(vv * n) % n for _e, vv in uvv).items())))
        idxv = [(e, min(e.vertices)) for e in me.edges
                if abs(e.vertices[0] - e.vertices[1]) == n
                and (me.vertices[e.vertices[0]].co - me.vertices[e.vertices[1]].co).length > 1e-6]
        P('  索引法纵边:', len(idxv))
        if idxv:
            base = min(m2 for _e, m2 in idxv)
            P('    base =', base, '| 列分布:',
              dict(sorted(collections.Counter((m2 - base) % n for _e, m2 in idxv).items())))

        # 已被标记的边属于哪些列
        if uvv:
            sharp_cols = collections.Counter()
            seam_cols = collections.Counter()
            for e, vv in uvv:
                col = round(vv * n) % n
                if e.use_edge_sharp:
                    sharp_cols[col] += 1
                if e.use_seam:
                    seam_cols[col] += 1
            P('  已标锐边按列:', dict(sorted(sharp_cols.items())))
            P('  已标缝合边按列:', dict(sorted(seam_cols.items())))
            marked = {e.index for e in me.edges if e.use_edge_sharp or e.use_seam}
            uvset = {e.index for e, _v in uvv}
            P('  纵边被标:', len(uvset & marked), '/', len(uvset),
              '| 非纵边被标:', len(marked - uvset))
            # 非纵边被标的具体 V
            extra = [e for e in me.edges
                     if (e.use_edge_sharp or e.use_seam) and e.index not in uvset]
            if extra:
                P('  被误标的非纵边 V 值:',
                  collections.Counter(
                      round(vmap.get(e.vertices[0], (0, -1))[1], 3) for e in extra))
                P('  前5条误标边:')
                for e in extra[:5]:
                    a, b = e.vertices
                    P(f'    e{e.index} a={a} b={b} |a-b|={abs(a-b)}'
                      f' ua={v(vmap.get(a,(0,0)),3)} ub={v(vmap.get(b,(0,0)),3)}')

    # 现场重算一次，看 mark_longitudinal 给出什么
    if src is not None:
        P('')
        P('---- 现场重算（不改文件）')
        prof, kind = MK.curve_profile(src)
        seam, sharp = MK.get_marks(prof)
        n = 3
        if prof is not None:
            n = len(MK.profile_points2d(prof)) or 3
        dg = bpy.context.evaluated_depsgraph_get()
        try:
            me2 = bpy.data.meshes.new_from_object(
                src.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
        except Exception as e:
            P('  求值失败:', repr(e))
            me2 = None
        if me2 is not None:
            P('  求值网格: 顶点', len(me2.vertices), '边', len(me2.edges))
            ns, nse, hit, total = MK.mark_longitudinal(
                me2, None, seam, sharp, MK.profile_points2d(prof))
            P(f'  mark_longitudinal → 锐边 {ns} 缝合边 {nse} 命中 {hit}/{total} 列')
            vmap2 = MK._uv_vertex_map(me2)
            uvv2 = MK._uv_vertical_edges(me2, vmap2)
            P('  求值网格 UV 纵边:', len(uvv2))
            if uvv2:
                cols = collections.Counter(round(vv * n) % n for _e, vv in uvv2)
                P('  按列:', dict(sorted(cols.items())))
                marked2 = {e.index for e in me2.edges if e.use_edge_sharp or e.use_seam}
                P('  覆盖:', len({e.index for e, _v in uvv2} & marked2), '/',
                  len(uvv2))
            sharp_m = sum(1 for e in me2.edges if e.use_edge_sharp)
            seam_m = sum(1 for e in me2.edges if e.use_seam)
            P(f'  重算后: 锐边 {sharp_m} 缝合边 {seam_m}')
            bpy.data.meshes.remove(me2)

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
