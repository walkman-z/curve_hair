"""在你的场景里跑：输出轮廓标记 + 转网格后的列/边分布，写到 _marks_dump.txt。
用法（Blender Python Console）:
    exec(open(r"D:\DEEPSEEK\曲线头发插件\tools\dump_marks.py").read())
"""
import bpy
import json
import math

OUT = r'D:\DEEPSEEK\曲线头发插件\_marks_dump.txt'
L = []


def P(*a):
    L.append(' '.join(str(x) for x in a))


from curve_hair import marks as MK  # noqa: E402

P('=== 输出时间: 见文件 mtime ===')
for ob in bpy.data.objects:
    if ob.type != 'CURVE' and not (ob.type == 'MESH' and ob.get('hc2_tube_mesh')):
        continue
    P('---- 对象:', ob.name, ob.type)
    mod = MK.c2t_modifier(ob) if ob.type == 'CURVE' else None
    P('  有 C&T 修改器:', bool(mod))
    if ob.type == 'CURVE':
        P('  splines:', len(ob.data.splines), '| 类型:', [s.type for s in ob.data.splines])
        P('  点数:', [len(s.points) if s.type != 'BEZIER' else len(s.bezier_points)
                      for s in ob.data.splines])
        P('  曲线对象变换: loc=%s rot=%s scale=%s' % (
            tuple(round(v, 3) for v in ob.location),
            tuple(round(math.degrees(v), 1) for v in ob.rotation_euler),
            tuple(round(v, 3) for v in ob.scale)))
        if mod is not None:
            prof = MK.profile_object_of(mod)
            P('  轮廓对象:', prof.name if prof else None)
            if prof:
                seam, sharp = MK.get_marks(prof)
                P('  标记: seam=%s sharp=%s' % (sorted(seam), sorted(sharp)))
                p2d = MK.profile_points2d(prof)
                P('  轮廓点数:', len(p2d), '| 类型:', prof.data.splines[0].type if prof.data.splines else None)
                P('  轮廓点坐标:', [(round(x, 4), round(y, 4)) for x, y in p2d][:12])
            P('  Profile Mode:', MK._input(mod, 'Socket_4'))
            P('  Profile Resolution:', MK._input(mod, 'Socket_2'))
            P('  Caps:', MK._input(mod, 'Socket_39'), '| Resample:', MK._input(mod, 'Socket_36'))
    elif ob.type == 'MESH':
        me = ob.data
        P('  顶点:', len(me.vertices), '边:', len(me.edges))
        nprof = 0
        owner = bpy.data.objects.get(ob.get('hc2_tube_mesh') or '')
        if owner is not None:
            pass
        if 'sharp_edge' in me.attributes:
            a = me.attributes['sharp_edge']
            idx = [i for i, d in enumerate(a.data) if d.value]
            P('  已标锐边数:', len(idx))
        if 'use_seam' in me.attributes:
            a = me.attributes['use_seam']
            idx = [i for i, d in enumerate(a.data) if d.value]
            P('  已标缝合边数:', len(idx))
    P('')

# 关键：在当前选中的曲线上跑一遍分析（不修改数据）
act = bpy.context.active_object
P('=== 当前活动对象:', act.name if act else None, act.type if act else None)
if act is not None and act.type == 'CURVE':
    mod = MK.c2t_modifier(act)
    if mod is not None:
        prof = MK.profile_object_of(mod)
        seam, sharp = MK.get_marks(prof)
        p2d = MK.profile_points2d(prof)
        poly = MK.curve_polyline(act)
        pts, tans = poly
        P('曲线采样点数:', len(pts))
        P('曲线首尾:', tuple(round(v, 3) for v in pts[0]) if pts else None,
          tuple(round(v, 3) for v in pts[-1]) if pts else None)
        # 求值网格（不转换，只看列结构）
        dg = bpy.context.evaluated_depsgraph_get()
        ev = act.evaluated_get(dg)
        me = ev.to_mesh()
        P('求值网格顶点:', len(me.vertices), '边:', len(me.edges))
        # 分环统计
        ring_of = {}
        for v in me.vertices:
            co = v.co
            ring_of[v.index] = MK._nearest(pts, (co.x, co.y, co.z))
        from collections import Counter
        rc = Counter(ring_of.values())
        P('按环号分布的顶点数:', dict(sorted(rc.items())[:15]))
        # 纵向边计数
        longs = 0
        for e in me.edges:
            a, b = e.vertices
            ra, rb = ring_of.get(a), ring_of.get(b)
            if ra is not None and rb is not None and ra != rb and abs(ra - rb) <= 2:
                longs += 1
        P('纵向边（相邻环之间）:', longs)
        # 列的连通分量数
        adj = {}
        for e in me.edges:
            a, b = e.vertices
            ra, rb = ring_of.get(a), ring_of.get(b)
            if ra is not None and rb is not None and ra != rb and abs(ra - rb) <= 2:
                adj.setdefault(a, []).append(b); adj.setdefault(b, []).append(a)
        seen, cols = set(), []
        for v in adj:
            if v in seen: continue
            stack, vs = [v], []
            while stack:
                c = stack.pop()
                if c in seen: continue
                seen.add(c); vs.append(c); stack.extend(adj.get(c, ()))
            cols.append(vs)
        P('列数（连通分量）:', len(cols), '| 各列点数:', [len(c) for c in cols][:20])
        ev.to_mesh_clear()

with open(OUT, 'w', encoding='utf-8') as f:
    f.write(chr(10).join(L))
print('MARKS_DUMP_DONE ->', OUT)
