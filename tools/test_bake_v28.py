"""v0.28.0 五项改动验证：
  3) 重复转换覆盖已有网格对象（不新增）
  4) 转换后原曲线视口+渲染隐藏
  5) 命名 曲线名_mesh
  1/2) 标记颜色互不冲突（颜色常量与选中/悬停色不同）

blender -b "D:/tmp/curve.blend" --factory-startup -P tools/test_bake_v28.py
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))

OUT = os.path.join(ROOT, '_bake_v28.txt')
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


def ensure_c2t_scene():
    """测试文件里没有 C&T 曲线时，自己造一条（3 点轮廓 + Curve to Tube）。"""
    import os
    import bpy
    from curve_hair import marks as MK
    for ob in bpy.data.objects:
        if ob.type == 'CURVE' and MK.c2t_modifier(ob) is not None:
            return ob
    sc = bpy.context.scene
    pc = bpy.data.curves.new('t_prof', 'CURVE')
    pc.dimensions = '2D'
    sp = pc.splines.new('POLY')
    sp.points.add(2)
    for i, (x, y) in enumerate(((-0.1, 0.1), (0.1, 0.1), (0.0, -0.1))):
        sp.points[i].co = (x, y, 0, 1)
    sp.use_cyclic_u = True
    prof = bpy.data.objects.new('t_prof', pc)
    sc.collection.objects.link(prof)

    hc = bpy.data.curves.new('t_hair', 'CURVE')
    hc.dimensions = '3D'
    hs = hc.splines.new('POLY')
    hs.points.add(3)
    for i, z in enumerate((0.0, 0.5, 1.0, 1.5)):
        hs.points[i].co = (0.3, 0, z, 1)
    hair = bpy.data.objects.new('t_hair', hc)
    sc.collection.objects.link(hair)

    path = os.path.join(bpy.utils.system_resource('DATAFILES'),
                        'assets', 'nodes', 'geometry_nodes_essentials.blend')
    name = None
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        names = [n for n in src.node_groups if 'Curve to Tube' in n]
        if names:
            name = names[0]
            dst.node_groups = [name]
    ng = bpy.data.node_groups.get(name)
    mod = hair.modifiers.new('Curve to Tube', 'NODES')
    mod.node_group = ng
    mod.properties.inputs.Socket_4.value = 'Custom'
    mod.properties.inputs.Socket_26.value = 'Object'
    mod.properties.inputs.Socket_3.value = prof
    return hair


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import marks as MK
    from curve_hair import profile_frame as PF

    # ================= 1/2) 颜色不冲突 =================
    pair = lambda a, b: max(abs(x - y) for x, y in zip(a[:3], b[:3]))
    P('色板: PT', PF.PT[:3], 'HOVER', PF.HOVER[:3],
      'SELECTED', PF.SELECTED[:3], 'SEAM', PF.SEAM[:3], 'SHARP', PF.SHARP[:3])
    check('缝合边色 != 锐边色', PF.SEAM[:3] != PF.SHARP[:3])
    check('锐边色与选中色明显不同', pair(PF.SHARP, PF.SELECTED) > 0.35,
          f'最大分量差 {pair(PF.SHARP, PF.SELECTED):.2f}')
    check('锐边色与悬停色明显不同', pair(PF.SHARP, PF.HOVER) > 0.25,
          f'最大分量差 {pair(PF.SHARP, PF.HOVER):.2f}')
    check('缝合边色与选中色明显不同', pair(PF.SEAM, PF.SELECTED) > 0.35,
          f'最大分量差 {pair(PF.SEAM, PF.SELECTED):.2f}')
    check('缝合边色与普通点色明显不同', pair(PF.SEAM, PF.PT) > 0.4,
          f'最大分量差 {pair(PF.SEAM, PF.PT):.2f}')
    check('两标记共存色 BOTH 独立于前两者',
          PF.BOTH[:3] != PF.SEAM[:3] and PF.BOTH[:3] != PF.SHARP[:3])
    check('标记环半径比选中环大（可同时看清）', PF.MARK_RING_PX > PF.SEL_RING_PX,
          f'{PF.MARK_RING_PX} > {PF.SEL_RING_PX}')

    # ================= 找一个带 C&T 的曲线 =================
    src = None
    for ob in bpy.data.objects:
        if ob.type == 'CURVE' and MK.c2t_modifier(ob) is not None:
            src = ob
            break
    if src is None:
        P('（测试文件里没有 C&T 曲线，自建一条）')
        src = ensure_c2t_scene()
    check('找到带 C&T 的曲线', src is not None, src.name if src else '')
    if src is None:
        return
    mod = MK.c2t_modifier(src)
    prof = MK.profile_object_of(mod)
    n = MK.ring_n_of(mod)
    MK.set_marks(prof, {1}, {0})
    P('轮廓', prof.name, '| N =', n)

    # ================= 5) 命名 =================
    n_obj0 = len(bpy.data.objects)
    bpy.context.view_layer.objects.active = src
    src.select_set(True)
    res = bpy.ops.curve_hair.c2t_bake_marked()
    check('首次转换 FINISHED', res == {'FINISHED'}, str(res))
    first = bpy.context.view_layer.objects.active
    expect = f'{src.name}_mesh'
    check('命名规则 曲线名_mesh', first is not None and first.name == expect,
          f'{getattr(first,"name",None)} (期望 {expect})')
    check('对象数 +1', len(bpy.data.objects) == n_obj0 + 1,
          f'{n_obj0} -> {len(bpy.data.objects)}')

    # ================= 4) 原曲线隐藏 =================
    # v0.57.1：烘焙后用【插件开关层】hide_viewport 隐藏源曲线，不再写 hide_get。
    # 原因：hide_get 是用户层，会被 capture_user_hide 当成"用户按了 H"，
    # 导致源曲线被永久标记不显示，切回「只看曲线」也看不见。
    check('原曲线视口隐藏', src.hide_viewport is True,
          f'hide_viewport={src.hide_viewport}')
    check('原曲线渲染隐藏', src.hide_render is True, f'hide_render={src.hide_render}')
    check('网格对象可见', first.hide_get() is False)

    # ================= 覆盖行为 =================
    # 改标记再转一次：应复用同一个对象，不新增
    MK.set_marks(prof, {0}, {1})
    bpy.context.view_layer.objects.active = src
    src.select_set(True)
    n_obj1 = len(bpy.data.objects)
    n_mesh1 = len(bpy.data.meshes)
    res2 = bpy.ops.curve_hair.c2t_bake_marked()
    check('二次转换 FINISHED', res2 == {'FINISHED'}, str(res2))
    second = bpy.context.view_layer.objects.active
    check('覆盖：对象没有新增', len(bpy.data.objects) == n_obj1,
          f'{n_obj1} -> {len(bpy.data.objects)}')
    check('覆盖：网格数据也没泄漏', len(bpy.data.meshes) <= n_mesh1,
          f'{n_mesh1} -> {len(bpy.data.meshes)}')
    check('覆盖：还是同一个对象', second == first,
          f'{getattr(second,"name",None)} vs {first.name}')
    check('覆盖：名字仍是 _mesh', second.name == expect, second.name)

    me = second.data
    n_sharp = sum(1 for e in me.edges if e.use_edge_sharp)
    n_seam = sum(1 for e in me.edges if e.use_seam)
    rings = len(me.vertices) // n
    P(f'二次结果: 顶点 {len(me.vertices)} 锐边 {n_sharp} 缝合边 {n_seam} 环数 {rings}')
    check('覆盖后标记按新数据生效 锐边整列', n_sharp == rings - 1,
          f'{n_sharp} vs {rings - 1}')
    check('覆盖后标记按新数据生效 缝合边整列', n_seam == rings - 1,
          f'{n_seam} vs {rings - 1}')

    # 验证标记位置真的换了：第二次是 sharp={1}, seam={0}
    # v0.38.0：用 UV 的 V 值判断（这是与轮廓点号的真实对应，不再依赖顶点索引）
    from curve_hair import marks as _MK
    vmap2 = _MK._uv_vertex_map(me)
    v2p = _MK.solve_v_to_prof(me, prof2d, vmap2)
    P(f'V→轮廓点映射: {v2p}')
    sharp_pts = set()
    seam_pts = set()
    for e in me.edges:
        uv = vmap2.get(e.vertices[0])
        if uv is None:
            continue
        v = round(uv[1], 4)
        pi = (v2p or {}).get(v)
        if pi is None:
            continue
        if e.use_edge_sharp:
            sharp_pts.add(pi)
        if e.use_seam:
            seam_pts.add(pi)
    check('二次转换后锐边落在 p1', sharp_pts == {1}, str(sorted(sharp_pts)))
    check('二次转换后缝合边落在 p0', seam_pts == {0}, str(sorted(seam_pts)))

    # 原曲线仍然隐藏
    check('二次转换后原曲线仍隐藏',
          src.hide_viewport is True and src.hide_render is True,
          f'hide_viewport={src.hide_viewport} hide_render={src.hide_render}')

    # ================= 同一点同时标两类 =================
    MK.set_marks(prof, {0}, {0})          # 点 0 同时是缝合边和锐边
    bpy.context.view_layer.objects.active = src
    src.select_set(True)
    bpy.ops.curve_hair.c2t_bake_marked()
    me2 = bpy.context.view_layer.objects.active.data
    both_edge = [e for e in me2.edges if e.use_seam and e.use_edge_sharp]
    n_sharp2 = sum(1 for e in me2.edges if e.use_edge_sharp)
    n_seam2 = sum(1 for e in me2.edges if e.use_seam)
    rings2 = len(me2.vertices) // n
    P(f'同点双标记: 锐边 {n_sharp2} 缝合边 {n_seam2} 同时两种 {len(both_edge)} 环数 {rings2}')
    check('同一点双标记：锐边整列', n_sharp2 == rings2 - 1, f'{n_sharp2} vs {rings2-1}')
    check('同一点双标记：缝合边整列', n_seam2 == rings2 - 1, f'{n_seam2} vs {rings2-1}')
    check('同一点双标记：同一条边两者兼有', len(both_edge) == rings2 - 1,
          f'{len(both_edge)} vs {rings2-1}')

    # ================= 平滑着色 =================
    bpy.context.view_layer.objects.active = src
    src.select_set(True)
    MK.set_marks(prof, {1}, {0})
    bpy.ops.curve_hair.c2t_bake_marked()
    sm = bpy.context.view_layer.objects.active.data
    n_poly = len(sm.polygons)
    n_smooth = sum(1 for p in sm.polygons if p.use_smooth)
    P(f'平滑着色: {n_smooth}/{n_poly} 个面 use_smooth=True')
    check('所有面都是平滑着色', n_poly > 0 and n_smooth == n_poly, f'{n_smooth}/{n_poly}')
    # 平滑之后锐边标记仍在
    n_sharp3 = sum(1 for e in sm.edges if e.use_edge_sharp)
    n_seam3 = sum(1 for e in sm.edges if e.use_seam)
    rings3 = len(sm.vertices) // n
    check('平滑后锐边仍整列', n_sharp3 == rings3 - 1, f'{n_sharp3} vs {rings3-1}')
    check('平滑后缝合边仍整列', n_seam3 == rings3 - 1, f'{n_seam3} vs {rings3-1}')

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
