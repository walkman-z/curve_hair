"""探针：干净网格（关闭镜像）上学习 V→列 映射，再套到镜像后的网格。

用户 hair.back 配置：C&T(N=6) → 镜像(X, merge)。标记 seam=[1,3], sharp=[1,2,3]。
预期列：
  sharp 列 = n-1-idx for idx in {1,2,3} → {4,3,2}
  seam  列 = n-1-idx for idx in {1,3}   → {4,2}
"""
import collections
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_learn_probe.txt')
L = []


def P(*a):
    s = ' '.join(str(x) for x in a)
    print(s)
    L.append(s)


def eval_mesh(ob):
    import bpy
    dg = bpy.context.evaluated_depsgraph_get()
    return bpy.data.meshes.new_from_object(
        ob.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)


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
    c2_idx = list(src.modifiers).index(c2)
    after = [m for m in list(src.modifiers)[c2_idx + 1:]]
    P('C&T 索引', c2_idx, '| 之后的修改器:', [(m.name, m.type) for m in after])
    P('N =', n, '| 轮廓点:', [tuple(round(x, 3) for x in p)
                              for p in MK.profile_points2d(prof)])

    # ---- 1) 暂时关闭 C&T 之后的所有修改器 → 干净网格
    saved = [(m, m.show_viewport) for m in after]
    for m in after:
        m.show_viewport = False
    bpy.context.view_layer.update()
    clean = eval_mesh(src)
    for m, v in saved:
        m.show_viewport = v
    bpy.context.view_layer.update()

    P('')
    P('=== 干净网格（只 C&T）')
    P('  顶点', len(clean.vertices), '| 顶点%N =', len(clean.vertices) % n,
      '| 环数', len(clean.vertices) // n)
    vmap_c = MK._uv_vertex_map(clean)
    P('  V 取值:', sorted({round(uv[1], 4) for uv in vmap_c.values()}))

    # 索引法（干净网格上可信）
    idx = [(e, min(e.vertices)) for e in clean.edges
           if abs(e.vertices[0] - e.vertices[1]) == n
           and (clean.vertices[e.vertices[0]].co - clean.vertices[e.vertices[1]].co).length > 1e-6]
    P('  索引法纵边', len(idx))
    base = min(m for _e, m in idx)
    P('  base =', base)
    col_of = {}
    for e, m in idx:
        col_of[e.index] = (m - base) % n
    P('  列分布:', dict(sorted(collections.Counter(col_of.values()).items())))

    # 学习 V → 列
    learn = collections.defaultdict(collections.Counter)
    for e, _m in idx:
        v = MK._edge_v(vmap_c, e)
        if v is None:
            continue
        learn[v][col_of[e.index]] += 1
    P('')
    P('  === 学习到的 V → 列 映射')
    v2col = {}
    for v in sorted(learn):
        cnt = learn[v]
        best = max(cnt, key=cnt.get)
        v2col[v] = best
        P(f'    V={v:.4f} → 列 {best}  (投票 {dict(sorted(cnt.items()))})')
    P('')
    P('  对照 round(V*N)%N：')
    for v in sorted(v2col):
        P(f'    V={v:.4f}: 学习={v2col[v]}  round={round(v*n) % n}')

    # ---- 2) 最终网格（含镜像）
    final = eval_mesh(src)
    P('')
    P('=== 最终网格（含镜像）')
    P('  顶点', len(final.vertices), '| 顶点%N =', len(final.vertices) % n)
    vmap_f = MK._uv_vertex_map(final)
    uvv = MK._uv_vertical_edges(final, vmap_f)
    P('  UV 纵边', len(uvv))
    cols = collections.Counter()
    miss_v = collections.Counter()
    for e, v in uvv:
        c = v2col.get(v)
        if c is None:
            miss_v[v] += 1
            continue
        cols[c] += 1
    P('  用学习映射换算的列分布:', dict(sorted(cols.items())))
    if miss_v:
        P('  映射里没有的 V:', dict(sorted(miss_v.items())))

    # ---- 3) 按用户标记验证
    seam, sharp = MK.get_marks(prof)
    P('')
    P('=== 用户标记 seam', sorted(seam), 'sharp', sorted(sharp))
    sharp_cols = {n - 1 - i for i in sharp}
    seam_cols = {n - 1 - i for i in seam}
    P('  预期 锐边列:', sorted(sharp_cols), '| 缝合列:', sorted(seam_cols))
    P('  预期边数: 锐边', sum(cols[c] for c in sharp_cols),
      '| 缝合', sum(cols[c] for c in seam_cols))

    # 实际按映射标记
    ns = nse = 0
    for e, v in uvv:
        c = v2col.get(v)
        if c is None:
            continue
        pi = n - 1 - c
        if pi in sharp:
            e.use_edge_sharp = True
            ns += 1
        if pi in seam:
            e.use_seam = True
            nse += 1
    P('  实际标记: 锐边', ns, '缝合', nse)
    # 验证分布
    sc = collections.Counter()
    sec = collections.Counter()
    for e, v in uvv:
        c = v2col.get(v)
        if c is None:
            continue
        if e.use_edge_sharp:
            sc[c] += 1
        if e.use_seam:
            sec[c] += 1
    P('  锐边按列:', dict(sorted(sc.items())))
    P('  缝合按列:', dict(sorted(sec.items())))
    ok_sharp = set(sc) == sharp_cols
    ok_seam = set(sec) == seam_cols
    P('  锐边列正确:', ok_sharp, '| 缝合列正确:', ok_seam)

    bpy.data.meshes.remove(clean)
    bpy.data.meshes.remove(final)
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
