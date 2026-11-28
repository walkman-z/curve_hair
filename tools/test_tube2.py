"""v0.25 两段轮廓管型：纯几何 + 对象级数值测试。
关键断言：根部窄厚、梢部宽平（形状沿长度插值成立）。
"""
import math
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))

ok = [0]
fail = [0]


def check(name, cond):
    if cond:
        ok[0] += 1
        print(f'PASS {name}')
    else:
        fail[0] += 1
        print(f'FAIL {name}')


def bbox_2d(verts, start, count):
    """某一环顶点的截面尺寸（在世界 XY 上量，曲线沿 +Z 时有效）。"""
    xs = [v[0] for v in verts[start:start + count]]
    ys = [v[1] for v in verts[start:start + count]]
    return max(xs) - min(xs), max(ys) - min(ys)


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import tube2 as T

    # ===== 纯几何层 =====
    # 根：窄(0.02) 厚(0.08)；梢：宽(0.16) 薄(0.01)
    def rect(w, h):
        return [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]

    root = rect(0.02, 0.08)
    tip = rect(0.16, 0.01)
    line = [(0.0, 0.0, i * 0.1) for i in range(11)]        # 沿 +Z 的直线
    verts, faces = T.sweep(line, root, tip, 8, scale=1.0)
    check('扫掠顶点数 = 11*8', len(verts) == 88)
    check('面数 = 10*8', len(faces) == 80)
    check('不封口（面都是四边）', all(len(f) == 4 for f in faces))

    rw, rh = bbox_2d(verts, 0, 8)
    tw, th = bbox_2d(verts, 80, 8)
    print(f'  根部截面 {rw:.3f} x {rh:.3f} | 梢部截面 {tw:.3f} x {th:.3f}')
    check('根部 窄而厚 (宽<高)', rw < rh)
    check('梢部 宽而平 (宽>高)', tw > th)
    check('根部宽 ≈ 0.02', abs(rw - 0.02) < 0.005)
    check('梢部宽 ≈ 0.16', abs(tw - 0.16) < 0.01)
    check('根部厚 ≈ 0.08', abs(rh - 0.08) < 0.01)
    check('梢部厚 ≈ 0.01', abs(th - 0.01) < 0.005)

    # 中间环应是插值（宽在两端之间）
    mw, mh = bbox_2d(verts, 40, 8)
    print(f'  中间截面 {mw:.3f} x {mh:.3f}')
    check('中间宽度在两端之间', 0.02 < mw < 0.16)
    check('中间厚度在两端之间', 0.01 < mh < 0.08)

    # ===== 重采样 =====
    rs = T.resample_polyline(line, 5)
    check('重采样到 5 点', len(rs) == 5)
    check('重采样保留首尾', abs(rs[0][2]) < 1e-6 and abs(rs[-1][2] - 1.0) < 1e-6)
    rp = T.resample_profile(root, 12)
    check('轮廓重采样到 12 点', len(rp) == 12)

    # ===== 帧（平行传输，无扭转）=====
    fr = T.frames(line)
    check('帧数 = 点数', len(fr) == 11)
    same = all(abs(fr[i][1][0] - fr[0][1][0]) < 1e-6 and abs(fr[i][1][1] - fr[0][1][1]) < 1e-6 for i in range(11))
    check('直线段法向不扭转', same)

    # ===== 对象层：曲线 + 两轮廓 → 子网格 =====
    def mk_curve(name, pts):
        c = bpy.data.curves.new(name, 'CURVE')
        c.dimensions = '3D'
        sp = c.splines.new('POLY')
        sp.points.add(len(pts) - 1)
        for i, p in enumerate(pts):
            sp.points[i].co = (p[0], p[1], p[2], 1.0)
        ob = bpy.data.objects.new(name, c)
        bpy.context.scene.collection.objects.link(ob)
        return ob

    def mk_prof(name, pts2d):
        c = bpy.data.curves.new(name, 'CURVE')
        c.dimensions = '2D'
        sp = c.splines.new('POLY')
        sp.points.add(len(pts2d) - 1)
        for i, (x, y) in enumerate(pts2d):
            sp.points[i].co = (x, y, 0.0, 1.0)
        sp.use_cyclic_u = True
        ob = bpy.data.objects.new(name, c)
        bpy.context.scene.collection.objects.link(ob)
        return ob

    hair = mk_curve('测试头发', line)
    proot = mk_prof('根轮廓', root)
    ptip = mk_prof('梢轮廓', tip)

    bpy.context.view_layer.objects.active = hair
    r = bpy.ops.curve_hair.hair2_add(root=proot.name, tip=ptip.name)
    check('hair2_add 成功', 'FINISHED' in r)
    child = T._child_of(hair)
    check('子网格已创建', child is not None and child.type == 'MESH')
    check('子网格有几何', child is not None and len(child.data.vertices) > 0)
    if child is not None:
        nv = len(child.data.vertices)
        rings = hair.get(T.P_RINGS)
        rsv = hair.get(T.P_RS_COUNT)
        check(f'顶点数 = {rsv}*{rings}', nv == rsv * rings)
        # 关 Resample → 点数 = 曲线采样点数
        hair[T.P_RESAMPLE] = False
        T._cache.pop(hair.name, None)
        T.rebuild(hair, force=True)
        check('关 Resample 后顶点数 = 曲线点数*环数', len(child.data.vertices) == 11 * rings)
        hair[T.P_RESAMPLE] = True

    # Profile Resolution 参数生效
    hair[T.P_RINGS] = 6
    T._cache.pop(hair.name, None)
    T.rebuild(hair, force=True)
    check('Profile Resolution 生效（6 环点）', len(child.data.vertices) == hair.get(T.P_RS_COUNT) * 6)
    hair[T.P_RINGS] = 12
    T._cache.pop(hair.name, None)
    T.rebuild(hair, force=True)

    # Scale 参数生效
    hair[T.P_SCALE] = 2.0
    T._cache.pop(hair.name, None)
    T.rebuild(hair, force=True)
    v2, _f = T.sweep(line, root, tip, 12, scale=2.0)
    w2, h2 = bbox_2d(v2, 0, 12)
    check('Scale 2.0 截面放大一倍', abs(w2 - 0.04) < 0.01 and abs(h2 - 0.16) < 0.02)
    hair[T.P_SCALE] = 1.0

    # ===== 多 spline（分离/合并场景）=====
    multi = bpy.data.curves.new('多股', 'CURVE')
    multi.dimensions = '3D'
    for k in range(3):
        sp = multi.splines.new('POLY')
        sp.points.add(3)
        for i in range(4):
            sp.points[i].co = (k * 0.3, 0.0, i * 0.2, 1.0)
    mob = bpy.data.objects.new('多股', multi)
    bpy.context.scene.collection.objects.link(mob)
    dg2 = bpy.context.evaluated_depsgraph_get()
    chains = T._ordered_curve_chains(mob, dg2)
    check('3 条 spline → 3 条链', len(chains) == 3)
    check('每条链 4 点', all(len(c) == 4 for c in chains))

    mob[T.P_TAG] = True
    mob[T.P_ROOT] = ''
    mob[T.P_TIP] = ''
    for kk, vv in T.DEFAULTS.items():
        mob[kk] = vv
    T._cache.pop(mob.name, None)
    child2 = T.rebuild(mob, force=True)
    check('多 spline 子网格已建', child2 is not None)
    if child2 is not None:
        exp = 3 * mob.get(T.P_RS_COUNT) * mob.get(T.P_RINGS)
        check(f'多 spline 顶点数 = 3*{mob.get(T.P_RS_COUNT)}*{mob.get(T.P_RINGS)}',
              len(child2.data.vertices) == exp)

    # 内置默认轮廓（无外部对象）也有形状
    check('内置默认头尾同一轮廓', T.DEFAULT_ROOT is T.DEFAULT_TIP)
    check('内置默认是方形截面', abs(T.DEFAULT_PROFILE[1][0] - 0.03) < 1e-6)

    # 链条数量变化（合并/拆分 spline）→ 重建签名变化
    sig_before = T._signature(mob, bpy.context.evaluated_depsgraph_get(), T.params(mob))[1]
    sp4 = multi.splines.new('POLY')
    sp4.points.add(3)
    for i in range(4):
        sp4.points[i].co = (1.0, 0.0, i * 0.2, 1.0)
    sig_after = T._signature(mob, bpy.context.evaluated_depsgraph_get(), T.params(mob))[1]
    check('新增 spline 使签名变化（会触发重建）', sig_before != sig_after)

    # ===== 内置轮廓可编辑（无外部物体）=====
    hair2 = mk_curve('内置轮廓测试', line)
    bpy.context.view_layer.objects.active = hair2
    bpy.ops.curve_hair.hair2_add(root='', tip='')
    check('未指定轮廓也能建（用内置）', T.is_tube2(hair2))
    pts0 = T.builtin_profile(hair2, 'root')
    check('内置轮廓有默认值', len(pts0) >= 3)
    T.set_builtin_profile(hair2, 'root', [(0.1, -0.01), (0.1, 0.01), (-0.1, 0.01), (-0.1, -0.01)])
    pts1 = T.builtin_profile(hair2, 'root')
    check('内置轮廓可改写', abs(pts1[0][0] - 0.1) < 1e-6)

    # ===== 半径 / 倾斜 生效 =====
    hc3 = mk_curve('半径测试', [(0, 0, i * 0.2) for i in range(5)])
    bpy.context.view_layer.objects.active = hc3
    bpy.ops.curve_hair.hair2_add(root='', tip='')
    ch3 = T._child_of(hc3)
    rings3 = hc3.get(T.P_RINGS)

    def ring_r(idx):
        vs = ch3.data.vertices[idx * rings3:(idx + 1) * rings3]
        return max(math.hypot(v.co.x, v.co.y) for v in vs)

    r0 = ring_r(0)
    hc3.data.splines[0].points[2].radius = 2.0
    T._cache.pop(hc3.name, None)
    T.rebuild(hc3, force=True)
    r_mid = ring_r(24)
    check('radius=2 使中段变粗', r_mid > r0 * 1.5)

    hc3.data.splines[0].points[2].radius = 1.0
    hc3.data.splines[0].points[2].tilt = math.radians(45)
    T._cache.pop(hc3.name, None)
    T.rebuild(hc3, force=True)
    vs = ch3.data.vertices[24 * rings3:25 * rings3]
    xs = [v.co.x for v in vs]
    check('tilt=45° 旋转截面', (max(xs) - min(xs)) > 0.07)

    # ===== 曲线变换传递到网格（顶点写成世界坐标，重建后应放大）=====
    w_before_w = (ch3.matrix_world @ ch3.data.vertices[0].co).x
    v_before = ch3.data.vertices[0].co.copy()
    hc3.scale = (2.0, 2.0, 2.0)
    T._cache.pop(hc3.name, None)
    T.rebuild(hc3, force=True)
    bpy.context.view_layer.update()
    v_after = ch3.data.vertices[0].co.copy()
    # 子对象绑定后：顶点是父级局部坐标不变，但世界坐标随父级缩放
    w_after = (ch3.matrix_world @ ch3.data.vertices[0].co).x
    check('曲线缩放传递到网格', abs(w_after - w_before_w * 2) < 0.02)
    hc3.scale = (1.0, 1.0, 1.0)
    T._cache.pop(hc3.name, None)
    T.rebuild(hc3, force=True)

    # ===== 子网格防误操作 =====
    check('子网格不可选（防误选）', ch3.hide_select is True)
    check('子网格留在原点（世界坐标写入）',
          ch3.matrix_world.translation.length < 1e-6)

    # ===== 曲线挂着修改器时不受影响（关键回归：曾有网格偏移 bug）=====
    asset = os.path.join(bpy.utils.system_resource('DATAFILES', path='assets'),
                         'nodes', 'geometry_nodes_essentials.blend')
    with bpy.data.libraries.load(asset) as (df, dt):
        dt.node_groups = ['Curve to Tube']
    gn = dt.node_groups[0]

    hc4 = mk_curve('带修改器', [(5.0, 3.0, i * 0.3) for i in range(5)])
    mod = hc4.modifiers.new('Tube', 'NODES')
    mod.node_group = gn
    bpy.context.view_layer.objects.active = hc4

    # 采样必须是曲线路径（5 点），不是修改器输出的管网格
    chains4 = T._ordered_curve_chains(hc4)
    check('带修改器时仍采样到曲线路径', len(chains4) == 1 and len(chains4[0]) == 5)

    bpy.ops.curve_hair.hair2_add(root='', tip='')
    ch4 = T._child_of(hc4)
    check('带修改器也能生成子网格', ch4 is not None)
    if ch4 is not None:
        import mathutils
        rings4 = hc4.get(T.P_RINGS)
        vs4 = [v.co.copy() for v in ch4.data.vertices[:rings4]]
        c4 = sum(vs4, mathutils.Vector((0, 0, 0))) / len(vs4)
        expect4 = mathutils.Vector((5.0, 3.0, 0.0))
        check('网格贴合曲线起点（无偏移）', (c4 - expect4).length < 0.01)
        print(f'  首环中心 {tuple(round(v,2) for v in c4)} vs 预期 {tuple(expect4)}')

    # ===== 内置轮廓编辑对象不外露 =====
    ed = T.editor_object(hair2, 'root')
    check('编辑对象在隐藏集合', all(c.name == T.HIDDEN_COLL_NAME for c in ed.users_collection))
    check('编辑对象 hide_viewport', ed.hide_viewport is True)
    check('编辑对象 hide_select', ed.hide_select is True)
    vis_names = [o.name for o in bpy.context.view_layer.objects if o.visible_get()]
    check('编辑对象不在可见列表', ed.name not in vis_names)
    col = bpy.data.collections.get(T.HIDDEN_COLL_NAME)
    check('隐藏集合 hide_viewport', col is not None and col.hide_viewport is True)
    ed_name = ed.name
    T.drop_editor_objects()
    check('清理后对象消失', bpy.data.objects.get(ed_name) is None)
    check('清理后集合消失', bpy.data.collections.get(T.HIDDEN_COLL_NAME) is None)

    # ===== 烘焙 =====
    hair_name = hair.name
    child_name = child.name
    bpy.context.view_layer.objects.active = hair
    r2 = bpy.ops.curve_hair.hair2_bake()
    check('烘焙成功', 'FINISHED' in r2)
    baked = bpy.context.view_layer.objects.active
    check('烘焙结果是网格', baked is not None and baked.type == 'MESH')
    check('源曲线已移除', hair_name not in bpy.data.objects)
    check('子网格已移除', child_name not in bpy.data.objects)
    check('烘焙网格有点', baked is not None and len(baked.data.vertices) > 0)

    curve_hair.unregister()
    print(f'\n== 两段轮廓管型测试: {ok[0]} 通过, {fail[0]} 失败 ==')
    sys.exit(1 if fail[0] else 0)


try:
    main()
except Exception as e:
    import traceback
    traceback.print_exc()
    print(f'\n== 异常: {e!r} ==')
    sys.exit(1)
