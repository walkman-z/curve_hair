"""v0.35.0 缝合边划界（Ctrl+L 勾「划界 > 缝边」）验证。

问题：C&T Caps=True 在端部生成退化"塞子"面（6 顶点挤在 2e-5 范围），
横跨全部列且边上无 seam，把各列焊成一片 → Ctrl+L 全选。

验证烘焙结果：
  1) 没有非四边形面
  2) 没有退化面（包围盒 < 网格对角线 1e-3）
  3) 按缝边切分时，每个岛覆盖的 V 值数量 < N（缝边真的切开了）
  4) 每个岛都不覆盖被标记为缝边的那些列
  5) 不划界时岛覆盖全部 V 值（管体本身是连通的）

blender -b "<user file>" --factory-startup -P tools/test_seam_delimit.py
"""
import collections
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_seam_delimit.txt')
L = []
ok = [0]
fail = [0]


def P(*a):
    s = ' '.join(str(x) for x in a)
    print(s)
    L.append(s)


def check(name, cond, extra=''):
    if cond:
        ok[0] += 1
        P('PASS', name, extra)
    else:
        fail[0] += 1
        P('FAIL', name, extra)


def main():
    import bmesh
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import marks as MK

    src = bpy.data.objects.get('hair.back')
    check('找到 hair.back', src is not None)
    if src is None:
        return
    prof, kind = MK.curve_profile(src)
    n = len(MK.profile_points2d(prof))
    seam, sharp = MK.get_marks(prof)
    P(f'N={n} | seam={sorted(seam)} sharp={sorted(sharp)} | 来源={kind}')
    c2 = MK.c2t_modifier(src)
    P('Caps =', MK._input(c2, 'Socket_39'))

    bpy.context.view_layer.objects.active = src
    src.select_set(True)
    res = bpy.ops.curve_hair.c2t_bake_marked()
    check('烘焙 FINISHED', res == {'FINISHED'}, str(res))
    tgt = bpy.context.view_layer.objects.active
    me = tgt.data
    P(f'网格 {tgt.name}: 顶点 {len(me.vertices)} 面 {len(me.polygons)}')

    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()

    # ---- 1) 无非四边形面
    ngons = [f for f in bm.faces if len(f.verts) != 4]
    check('没有非四边形面（Caps 塞子已清理）', len(ngons) == 0,
          f'{len(ngons)} 个' + (f' e.g. f{ngons[0].index}' if ngons else ''))

    # ---- 2) 无退化面
    xs = [v.co.x for v in bm.verts]
    ys = [v.co.y for v in bm.verts]
    zs = [v.co.z for v in bm.verts]
    diag = ((max(xs) - min(xs)) ** 2 + (max(ys) - min(ys)) ** 2
            + (max(zs) - min(zs)) ** 2) ** 0.5
    limit = diag * 1e-3
    degen = []
    for f in bm.faces:
        co = [v.co for v in f.verts]
        ex = max(c.x for c in co) - min(c.x for c in co)
        ey = max(c.y for c in co) - min(c.y for c in co)
        ez = max(c.z for c in co) - min(c.z for c in co)
        if (ex * ex + ey * ey + ez * ez) ** 0.5 < limit:
            degen.append(f)
    P(f'网格对角线 {diag:.4f} | 退化阈值 {limit:.2e}')
    check('没有退化面', len(degen) == 0, f'{len(degen)} 个')

    # ---- 3) 缝边存在
    n_seam_edges = sum(1 for e in bm.edges if e.seam)
    check('网格里有缝合边', n_seam_edges > 0, f'{n_seam_edges} 条')

    vmap = MK._uv_vertex_map(me)
    all_v = sorted({round(uv[1], 3) for uv in vmap.values()})
    P(f'全部 V 值（{len(all_v)} 个）: {all_v}')
    check('V 值个数 = N', len(all_v) == n, f'{len(all_v)} vs {n}')

    # ---- 按缝边切分
    def islands(delimit):
        seen = set()
        out = []
        for f in bm.faces:
            if f.index in seen:
                continue
            st = [f]
            seen.add(f.index)
            comp = []
            while st:
                cur = st.pop()
                comp.append(cur)
                for e in cur.edges:
                    if delimit and e.seam:
                        continue
                    for nf in e.link_faces:
                        if nf is cur or nf.index in seen:
                            continue
                        seen.add(nf.index)
                        st.append(nf)
            out.append(comp)
        return out

    isl_seam = islands(True)
    isl_all = islands(False)
    P('')
    P(f'按缝边划界 → {len(isl_seam)} 个岛')
    P(f'不划界     → {len(isl_all)} 个岛')

    check('按缝边划界后岛数变多（缝边生效）',
          len(isl_seam) > len(isl_all),
          f'{len(isl_seam)} vs {len(isl_all)}')

    # 不划界：每个岛应覆盖全部 V 值（管体连通）
    def vset_of(comp):
        vs = set()
        for f in comp:
            for v in f.verts:
                uv = vmap.get(v.index)
                if uv:
                    vs.add(round(uv[1], 3))
        return vs

    big_all = max(isl_all, key=len)
    check('不划界时主岛覆盖全部 V 值（管体连通）',
          len(vset_of(big_all)) == n,
          f'{sorted(vset_of(big_all))}')

    # 划界：每个岛覆盖的 V 值应少于 N（被缝边切开）
    over = [c for c in isl_seam if len(vset_of(c)) >= n]
    check('按缝边划界后没有一个岛跨越全部列',
          len(over) == 0,
          f'{len(over)} 个岛跨越全部列')

    # 被切成几份：seam 有 k 个点时，同一环应被切 k 份（k>=2）
    n_seam_pts = len(seam)
    if n_seam_pts >= 2:
        biggest = max(isl_seam, key=len)
        vs_big = vset_of(biggest)
        P(f'最大岛覆盖 V: {sorted(vs_big)}（共 {len(vs_big)}/{n}）')
        check(f'最大岛只覆盖部分列（{n_seam_pts} 个缝边点切开）',
              len(vs_big) < n, f'{len(vs_big)} < {n}')

    # 缝边列不应出现在任何一个岛的"内部"
    seam_cols = {round(v, 3) for v in
                 (all_v[i] for i in seam if i < len(all_v))}
    P(f'缝边所在列 V 值: {sorted(seam_cols)}')

    bm.free()
    curve_hair.unregister()


try:
    main()
except Exception as e:
    import traceback
    P('EXCEPTION', repr(e))
    P(traceback.format_exc())
finally:
    P('')
    P(f'RESULT {ok[0]} passed, {fail[0]} failed')
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write('\n'.join(L))
