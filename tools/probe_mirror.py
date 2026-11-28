"""探针：曲线 + Curve to Tube + 镜像修改器，看求值网格的顶点排布。

覆盖几种常见顺序：
  A) 镜像 在 C&T 之前（镜像曲线本身）
  B) 镜像 在 C&T 之后（镜像生成的管）
并检查 mark_longitudinal 的 abs(a-b)==n 判据是否还成立。

blender -b --factory-startup -P tools/probe_mirror.py
"""
import collections
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
sys.path.insert(0, ROOT)   # 让 curve_hair 能在 src 下被 import
OUT = os.path.join(ROOT, '_mirror_probe.txt')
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

    sc = bpy.context.scene
    N = 3

    # 三角形轮廓
    pc = bpy.data.curves.new('profM', 'CURVE')
    pc.dimensions = '2D'
    sp = pc.splines.new('POLY')
    sp.points.add(2)
    for i, (x, y) in enumerate(((-0.1, 0.1), (0.1, 0.1), (0.0, -0.1))):
        sp.points[i].co = (x, y, 0, 1)
    sp.use_cyclic_u = True
    prof = bpy.data.objects.new('profM', pc)
    sc.collection.objects.link(prof)

    # 头部曲线（偏离镜像平面，才看得到镜像效果）
    hc = bpy.data.curves.new('hairM', 'CURVE')
    hc.dimensions = '3D'
    hs = hc.splines.new('POLY')
    hs.points.add(3)
    for i, (x, z) in enumerate(((0.3, 0.0), (0.28, 0.5), (0.22, 1.0), (0.15, 1.5))):
        hs.points[i].co = (x, 0, z, 1)
    hc.bevel_mode = 'OBJECT'
    hc.bevel_object = prof
    hair = bpy.data.objects.new('hairM', hc)
    sc.collection.objects.link(hair)

    def stats(tag):
        dg = bpy.context.evaluated_depsgraph_get()
        ev = hair.evaluated_get(dg)
        me = ev.to_mesh()
        if me is None:
            P(tag, '求值无网格')
            return
        nv, ne = len(me.vertices), len(me.edges)
        hist = collections.Counter(abs(e.vertices[0] - e.vertices[1]) for e in me.edges)
        P('')
        P(f'=== {tag}')
        P('  顶点', nv, '边', ne, '面', len(me.polygons))
        P('  边索引差直方图:', dict(sorted(hist.items())))
        P('  顶点数 %', N, '=', nv % N, '| 环数(若连续)=', nv // N)
        # abs 差 == N 的边数 vs 理论纵边数
        exact = sum(c for d, c in hist.items() if d == N)
        P(f'  差值=={N} 的边: {exact} 条（单段应为 (环数-1)*{N}）')
        # 按 min(a,b)%N 分列
        cols = collections.Counter()
        for e in me.edges:
            a, b = e.vertices
            if abs(a - b) == N:
                cols[min(a, b) % N] += 1
        P('  差值==N 的边按 (min%N) 分列:', dict(sorted(cols.items())))
        # 边界：有多少顶点是"镜像出来"的（索引 >= 原始顶点数）
        P('  末尾 4 个顶点坐标:',
          [tuple(round(v, 3) for v in me.vertices[i].co) for i in range(max(0, nv - 4), nv)])
        P('  开头 4 个顶点坐标:',
          [tuple(round(v, 3) for v in me.vertices[i].co) for i in range(min(4, nv))])
        # UV 信息
        if me.uv_layers:
            uvl = me.uv_layers[0].data
            us = sorted({round(d.uv[0], 3) for d in uvl})
            vs = sorted({round(d.uv[1], 3) for d in uvl})
            P('  UV U 取值数', len(us), '前几个', us[:5])
            P('  UV V 取值数', len(vs), '取值', vs[:8])
        # 真正调用标记函数，看它报什么
        ns, nse, hit, total = MK.mark_longitudinal(me, None, {0}, {1}, [(0, 0)] * N)
        P(f'  mark_longitudinal 试运行: 锐边 {ns} 缝合边 {nse} 命中 {hit}/{total} 列')
        ev.to_mesh_clear()

    # ---- A) 无镜像（基线）
    stats('无镜像（基线）')

    # ---- B) 镜像 在 C&T 之后
    m1 = hair.modifiers.new('Mirror', 'MIRROR')
    m1.use_axis = (True, False, False)
    stats('镜像在 C&T 之后（Mirror 在修改器栈末尾）')
    hair.modifiers.remove(m1)

    # ---- C) 镜像 在 C&T 之前
    m2 = hair.modifiers.new('Mirror', 'MIRROR')
    m2.use_axis = (True, False, False)
    hair.modifiers.move(hair.modifiers.find('Mirror'), 0)
    P('')
    P('修改器顺序:', [(m.name, m.type) for m in hair.modifiers])
    stats('镜像在 C&T 之前（Mirror 在栈首）')
    hair.modifiers.remove(m2)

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
