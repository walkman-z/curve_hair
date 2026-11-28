"""探针2：曲线穿过镜像平面 / 开启 merge / clip 时，顶点排布会怎样。"""
import collections
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_mirror_probe2.txt')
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

    pc = bpy.data.curves.new('profM', 'CURVE')
    pc.dimensions = '2D'
    sp = pc.splines.new('POLY'); sp.points.add(2)
    for i, (x, y) in enumerate(((-0.1, 0.1), (0.1, 0.1), (0.0, -0.1))):
        sp.points[i].co = (x, y, 0, 1)
    sp.use_cyclic_u = True
    prof = bpy.data.objects.new('profM', pc)
    sc.collection.objects.link(prof)

    # 曲线穿过 x=0 平面（从 -0.3 到 +0.3）
    hc = bpy.data.curves.new('hairX', 'CURVE')
    hc.dimensions = '3D'
    hs = hc.splines.new('POLY'); hs.points.add(3)
    for i, (x, z) in enumerate(((-0.3, 0.0), (-0.1, 0.5), (0.1, 1.0), (0.3, 1.5))):
        hs.points[i].co = (x, 0, z, 1)
    hc.bevel_mode = 'OBJECT'
    hc.bevel_object = prof
    hair = bpy.data.objects.new('hairX', hc)
    sc.collection.objects.link(hair)

    def stats(tag, use_clip=None, use_mirror_merge=None):
        dg = bpy.context.evaluated_depsgraph_get()
        ev = hair.evaluated_get(dg)
        me = ev.to_mesh()
        if me is None:
            P(tag, '无网格')
            return
        nv, ne = len(me.vertices), len(me.edges)
        hist = collections.Counter(abs(e.vertices[0] - e.vertices[1]) for e in me.edges)
        exact = sum(c for d, c in hist.items() if d == N)
        cols = collections.Counter()
        for e in me.edges:
            a, b = e.vertices
            if abs(a - b) == N:
                cols[min(a, b) % N] += 1
        # 用同一段代码判定：base 偏移
        verts = [(e, min(e.vertices)) for e in me.edges
                 if abs(e.vertices[0] - e.vertices[1]) == N
                 and (me.vertices[e.vertices[0]].co - me.vertices[e.vertices[1]].co).length > 1e-6]
        base = min(m for _e, m in verts) if verts else -1
        cols_base = collections.Counter((m - base) % N for _e, m in verts) if verts else {}
        P('')
        P(f'=== {tag}')
        P(f'  顶点 {nv} | 边 {ne} | 顶点%{N}={nv % N} | 顶点/{N}={nv / N:.2f}')
        P('  直方图:', dict(sorted(hist.items())))
        P(f'  差值=={N}: {exact} 条')
        P('  按 min%N 分列:', dict(sorted(cols.items())))
        P('  base =', base, '| 按 (min-base)%N 分列:', dict(sorted(cols_base.items())))
        ns, nse, hit, total = MK.mark_longitudinal(me, None, {0}, {1}, [(0, 0)] * N)
        P(f'  【实际标记结果】锐边 {ns} 缝合边 {nse} 命中 {hit}/{total} 列')
        ev.to_mesh_clear()

    stats('穿过镜像平面 · 无镜像（基线）')

    m = hair.modifiers.new('Mirror', 'MIRROR')
    m.use_axis = (True, False, False)
    stats('穿过镜像平面 · 镜像默认设置')

    m.use_clip = True
    stats('穿过镜像平面 · 镜像 + use_clip')

    m.use_mirror_merge = False
    stats('穿过镜像平面 · 镜像 + clip + 不合并')

    m.use_clip = False
    m.use_mirror_merge = True
    m.merge_threshold = 0.5
    stats('穿过镜像平面 · 镜像 + merge 阈值 0.5')

    curve_hair.unregister()


try:
    main()
except Exception as e:
    import traceback
    P('EXCEPTION', repr(e)); P(traceback.format_exc())
finally:
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write('\n'.join(L))
    print('->', OUT)
