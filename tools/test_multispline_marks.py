"""v0.40.0 多 spline 轮廓的标记支持（索引法）验证。

核心：C&T 输出是 spline-major + ring-major 布局，靠顶点索引就能定位
(spline, point)，不依赖 UV。UV 在多 spline 时会因 V 值重复而失效。

验证各种 spline 组合：
  单条 4/5/6 点、4+2、3+3、4+3+2
每种都检查：
  1) solve_by_index 能解析出映射
  2) 标记的边都是纵向边（同 spline、同 point、相邻 ring）
  3) 标记落在预期的轮廓点上
  4) 没有横向边被误标

blender -b --factory-startup -P tools/test_multispline_marks.py
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_multispline.txt')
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


def build(bpy, MK, splines, tag):
    """splines = [(points, cyclic), ...] → (profile_obj, evaluated_mesh)"""
    sc = bpy.context.scene
    pc = bpy.data.curves.new(f'prof_{tag}', 'CURVE')
    pc.dimensions = '2D'
    for pts, cyc in splines:
        s = pc.splines.new('POLY')
        s.points.add(max(0, len(pts) - 1))
        for i, (x, y) in enumerate(pts):
            s.points[i].co = (x, y, 0, 1)
        s.use_cyclic_u = cyc
    prof = bpy.data.objects.new(f'prof_{tag}', pc)
    sc.collection.objects.link(prof)

    hc = bpy.data.curves.new(f'hair_{tag}', 'CURVE')
    hc.dimensions = '3D'
    hs = hc.splines.new('POLY')
    hs.points.add(3)
    for i, z in enumerate((0.0, 0.5, 1.0, 1.5)):
        hs.points[i].co = (0.3, 0, z, 1)
    hair = bpy.data.objects.new(f'hair_{tag}', hc)
    sc.collection.objects.link(hair)

    path = os.path.join(bpy.utils.system_resource('DATAFILES'),
                        'assets', 'nodes', 'geometry_nodes_essentials.blend')
    nm = None
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        ns = [n for n in src.node_groups if 'Curve to Tube' in n]
        if ns:
            nm = ns[0]
            dst.node_groups = [nm]
    ng = bpy.data.node_groups.get(nm)
    m = hair.modifiers.new('Curve to Tube', 'NODES')
    m.node_group = ng
    m.properties.inputs.Socket_4.value = 'Custom'
    m.properties.inputs.Socket_26.value = 'Object'
    m.properties.inputs.Socket_3.value = prof
    m.properties.inputs.Socket_39.value = False

    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(
        hair.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
    return prof, hair, me


def cleanup(bpy, objs):
    for o in objs:
        if o is not None and o.name in bpy.data.objects:
            d = o.data
            bpy.data.objects.remove(o, do_unlink=True)
            if d is not None and d.users == 0:
                try:
                    if hasattr(d, 'splines'):
                        bpy.data.curves.remove(d)
                    else:
                        bpy.data.meshes.remove(d)
                except Exception:
                    pass


def run_case(bpy, MK, splines, sharp_pts, seam_pts, tag):
    """sharp_pts/seam_pts 是 (spline_i, point_j) 或全局 prof_idx 列表。

    这里用「全局索引」：第 i 条 spline 的第 j 点 = sum(lens[:i]) + j
    """
    P(f'\n===== {tag}')
    lens = [len(p) for p, _c in splines]
    P(f'  spline 点数: {lens}')

    prof, hair, me = build(bpy, MK, splines, tag)
    try:
        sp = MK.profile_spline_points(prof)
        check(f'{tag} · profile_spline_points 分组正确',
              [len(p) for p, _c in sp] == lens,
              str([len(p) for p, _c in sp]))

        idx_map = MK.solve_by_index(me, sp)
        check(f'{tag} · solve_by_index 解析成功', idx_map is not None)
        if idx_map is None:
            return

        # 全局索引 → (spline, local)
        def to_local(g):
            acc = 0
            for si, n in enumerate(lens):
                if g < acc + n:
                    return (si, g - acc)
                acc += n
            return None

        sharp_local = [to_local(g) for g in sharp_pts]
        seam_local = [to_local(g) for g in seam_pts]
        P(f'  标记: sharp={sharp_pts} → {sharp_local}')
        P(f'         seam={seam_pts} → {seam_local}')

        # 先清空
        for e in me.edges:
            e.use_edge_sharp = False
            e.use_seam = False
        # 用全局索引集合去标（mark_longitudinal 内部用 prof_idx 判断，
        # 这里的 prof_idx 是「按 spline 顺序拍平」的全局号）
        ns, nse, hit, total = MK.mark_longitudinal(
            me, None, set(seam_pts), set(sharp_pts),
            MK.profile_points2d(prof), spline_points=sp)
        P(f'  标记结果: 锐边 {ns} 缝合 {nse} 命中 {hit}/{total}')

        # ---- 校验：所有被标记的边必须是纵边
        R = len(me.vertices) // sum(lens)
        v2sp = {}
        base = 0
        for si, n_i in enumerate(lens):
            for r in range(R):
                for j in range(n_i):
                    v2sp[base + r * n_i + j] = (si, j)
            base += n_i * R
        bad = 0
        for e in me.edges:
            if not (e.use_edge_sharp or e.use_seam):
                continue
            a, b = e.vertices
            sa, sb = v2sp.get(a), v2sp.get(b)
            if sa is None or sb is None or sa != sb:
                bad += 1
        check(f'{tag} · 被标的都是纵向边', bad == 0, f'{bad} 条横向边被误标')

        # ---- 校验：标记落在预期点
        # 注意要经过 idx_map 换算：网格的 point_j 对应的是轮廓的 local 号，
        # 再转成全局号。直接用 (si, j) 会把「网格 point 序」当成「轮廓点序」。
        got_sharp, got_seam = set(), set()
        acc = 0
        g_of = {}
        for si, n_i in enumerate(lens):
            for lp in range(n_i):
                g_of[(si, lp)] = acc + lp
            acc += n_i
        for e in me.edges:
            a, b = e.vertices
            sp_a = v2sp.get(a)
            if sp_a is None:
                continue
            si, pj = sp_a
            local_prof = idx_map.get((si, pj))
            if local_prof is None:
                continue
            g = g_of[(si, local_prof)]
            if e.use_edge_sharp:
                got_sharp.add(g)
            if e.use_seam:
                got_seam.add(g)
        P(f'  实际锐边落在全局点 {sorted(got_sharp)}（期望 {sorted(sharp_pts)}）')
        P(f'  实际缝合落在全局点 {sorted(got_seam)}（期望 {sorted(seam_pts)}）')
        check(f'{tag} · 锐边落在预期点', got_sharp == set(sharp_pts),
              f'{sorted(got_sharp)} vs {sorted(sharp_pts)}')
        check(f'{tag} · 缝合边落在预期点', got_seam == set(seam_pts),
              f'{sorted(got_seam)} vs {sorted(seam_pts)}')
    finally:
        cleanup(bpy, [hair, prof])


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import marks as MK

    # 单条 4 点
    run_case(bpy, MK,
             [([(0.1, 0.0), (0.0, 0.1), (-0.1, 0.0), (0.0, -0.1)], True)],
             sharp_pts=[1], seam_pts=[3], tag='单条4点')

    # 单条 6 点（用户实际用例）
    run_case(bpy, MK,
             [([(0.1, 0.0), (0.07, 0.07), (0.0, 0.1),
                (-0.07, 0.07), (-0.1, 0.0), (0.0, -0.1)], True)],
             sharp_pts=[0, 2], seam_pts=[1, 3], tag='单条6点')

    # 4 闭合 + 2 开放
    run_case(bpy, MK,
             [([(0.1, 0.0), (0.0, 0.1), (-0.1, 0.0), (0.0, -0.1)], True),
              ([(0.2, 0.2), (0.25, 0.2)], False)],
             sharp_pts=[1], seam_pts=[4, 5], tag='4+2')

    # 3 + 3
    run_case(bpy, MK,
             [([(0.1, 0.0), (0.0, 0.08), (-0.1, 0.0)], True),
              ([(0.0, -0.08), (0.08, -0.12), (0.1, -0.2)], True)],
             sharp_pts=[2], seam_pts=[3, 4], tag='3+3')

    # 4 + 3 + 2
    run_case(bpy, MK,
             [([(0.12, 0.0), (0.0, 0.1), (-0.12, 0.0), (0.0, -0.1)], True),
              ([(0.2, 0.15), (0.24, 0.18), (0.26, 0.12)], True),
              ([(0.0, 0.16), (0.03, 0.18)], False)],
             sharp_pts=[0, 6], seam_pts=[3, 8], tag='4+3+2')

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
