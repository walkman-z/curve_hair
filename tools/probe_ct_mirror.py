"""探针：在用户真实文件（含 C&T 曲线）上添加 Mirror(X)。

blender -b "D:/tmp/curve.blend" --factory-startup -P tools/probe_ct_mirror.py
"""
import collections
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_ct_mirror_probe.txt')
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

    # 找带 C&T 的曲线
    hair = None
    for ob in bpy.data.objects:
        if ob.type == 'CURVE' and MK.c2t_modifier(ob) is not None:
            hair = ob
            break
    P('曲线:', hair.name if hair else '未找到')
    if hair is None:
        return
    mod = MK.c2t_modifier(hair)
    prof = MK.profile_object_of(mod)
    N = MK.ring_n_of(mod)
    P('C&T 修改器:', mod.name, '| 轮廓:', prof.name if prof else None, '| N =', N)
    P('原始修改器顺序:', [(m.name, m.type) for m in hair.modifiers])

    def stats(tag):
        dg = bpy.context.evaluated_depsgraph_get()
        ev = hair.evaluated_get(dg)
        me = ev.to_mesh()
        if me is None:
            P(tag, '无网格')
            return
        nv, ne = len(me.vertices), len(me.edges)
        hist = collections.Counter(abs(e.vertices[0] - e.vertices[1]) for e in me.edges)
        P('')
        P(f'=== {tag}')
        P(f'  顶点 {nv} 边 {ne} | UV {[l.name for l in me.uv_layers]}')
        P(f'  差值=={N}: {sum(c for d,c in hist.items() if d==N)} 条 | '
          f'顶点%{N} = {nv % N}')
        vmap = MK._uv_vertex_map(me)
        P(f'  有UV顶点 {len(vmap)}/{nv}')
        if vmap:
            vs = sorted({round(uv[1], 3) for uv in vmap.values()})
            P(f'  V 取值 {vs}')
        idx = [(e, min(e.vertices)) for e in me.edges
               if abs(e.vertices[0] - e.vertices[1]) == N
               and (me.vertices[e.vertices[0]].co - me.vertices[e.vertices[1]].co).length > 1e-6]
        P(f'  索引法纵边 {len(idx)}')
        if idx:
            base = min(m for _e, m in idx)
            P(f'    base={base} 列分布 {dict(sorted(collections.Counter((m-base)%N for _e,m in idx).items()))}')
        d = MK._dominant_dir(me)
        P(f'  主方向 {tuple(round(v,2) for v in d) if d else None}')
        uv = MK._uv_vertical_edges(me, vmap)
        P(f'  UV法纵边 {len(uv)}')
        if uv:
            P(f'    UV列分布 {dict(sorted(collections.Counter(round(v*N)%N for _e,v in uv).items()))}')
        ns, nse, hit, total = MK.mark_longitudinal(me, None, {0}, {1}, [(0, 0)] * N)
        P(f'  【标记】锐边 {ns} 缝合边 {nse} 命中 {hit}/{total} 列')
        if uv:
            vset = {e.index for e, _v in uv}
            marked = {e.index for e in me.edges if e.use_edge_sharp or e.use_seam}
            P(f'    漏标 {len(vset - marked)}/{len(vset)} 条 UV纵边')
            # 按 V 分组看漏在哪
            miss_v = collections.Counter()
            for e, v in uv:
                if e.index not in marked:
                    miss_v[round(v, 3)] += 1
            if miss_v:
                P(f'    漏标按 V: {dict(sorted(miss_v.items()))}')
        ev.to_mesh_clear()

    stats('原始（无镜像）')

    m = hair.modifiers.new('Mirror', 'MIRROR')
    m.use_axis[0] = True
    m.use_axis[1] = False
    m.use_axis[2] = False
    P('')
    P('加镜像后顺序:', [(mm.name, mm.type) for mm in hair.modifiers])
    stats('C&T + Mirror(X) 默认（merge 0.001）')

    m.use_mirror_merge = False
    stats('C&T + Mirror(X) 不合并')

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
