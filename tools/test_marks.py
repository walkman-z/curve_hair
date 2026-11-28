"""v0.26 轮廓点标记 → 转网格自动锐边/缝合边 测试。"""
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


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import marks as MK

    # ---- 1) 标记存取
    c = bpy.data.curves.new('p', 'CURVE'); c.dimensions = '2D'
    sp = c.splines.new('POLY'); sp.points.add(7)
    for i in range(8):
        import math
        a = 2 * math.pi * i / 8
        sp.points[i].co = (0.05 * math.cos(a), 0.03 * math.sin(a), 0, 1)
    sp.use_cyclic_u = True
    prof = bpy.data.objects.new('p', c)
    bpy.context.scene.collection.objects.link(prof)

    MK.set_marks(prof, {1, 3}, {5})
    s, h = MK.get_marks(prof)
    check('标记存取', s == {1, 3} and h == {5})

    MK.toggle_mark(prof, [1], 'seam')
    s, h = MK.get_marks(prof)
    check('切换取消标记', 1 not in s and s == {3})

    MK.toggle_mark(prof, [5], 'seam')
    s, h = MK.get_marks(prof)
    check('换类会移除另一类', 5 in s and 5 not in h)

    MK.set_marks(prof, {1, 3, 5}, {2})
    MK.remap_after_insert(prof, 2)          # 在索引 2 处插入新点（旧 3,4,... 后移）
    s, h = MK.get_marks(prof)
    check('插入点后索引重映射', s == {1, 4, 6} and h == {2})

    MK.set_marks(prof, {1, 3, 5}, {2, 4})
    MK.remap_after_delete(prof, [2, 3])     # 删 2、3
    s, h = MK.get_marks(prof)
    check('删除点后索引重映射', s == {1, 3} and h == {2})

    # ---- 2) 端到端：C&T 转网格并按标记加边
    asset = os.path.join(bpy.utils.system_resource('DATAFILES', path='assets'),
                         'nodes', 'geometry_nodes_essentials.blend')
    with bpy.data.libraries.load(asset) as (df, dt):
        dt.node_groups = ['Curve to Tube']
    g = dt.node_groups[0]

    hc = bpy.data.curves.new('hair', 'CURVE'); hc.dimensions = '3D'
    hs = hc.splines.new('POLY'); hs.points.add(4)
    for i in range(5):
        hs.points[i].co = (0, 0, i * 0.3, 1)
    hair = bpy.data.objects.new('hair', hc)
    bpy.context.scene.collection.objects.link(hair)
    mod = hair.modifiers.new('Tube', 'NODES')
    mod.node_group = g
    mod.properties.inputs.Socket_4.value = 'Custom'
    mod.properties.inputs.Socket_26.value = 'Object'
    mod.properties.inputs.Socket_3.value = prof

    check('识别 Curve to Tube 修改器', getattr(MK.c2t_modifier(hair), 'name', None) == mod.name)
    check('取到轮廓对象', MK.profile_object_of(mod) is prof)
    n = MK.ring_n_of(mod)
    check('Custom 模式 N = 轮廓点数(8)', n == 8)

    # 轮廓第 1、3 点标缝合边，第 5 点标锐边
    MK.set_marks(prof, {1, 3}, {5})

    bpy.context.view_layer.objects.active = hair
    hair.select_set(True)
    r = bpy.ops.curve_hair.c2t_bake_marked()
    check('转为网格成功', 'FINISHED' in r)
    ob = bpy.context.view_layer.objects.active or bpy.data.objects.get('hair')
    check('结果对象是网格', ob is not None and ob.type == 'MESH')

    me = ob.data
    nv = len(me.vertices)
    check(f'顶点数整除 N', nv % n == 0)
    if 'use_seam' in me.attributes and 'sharp_edge' in me.attributes:
        seam_attr = me.attributes['use_seam']
        sharp_attr = me.attributes['sharp_edge']
        n_seam = sum(1 for d in seam_attr.data if d.value)
        n_sharp = sum(1 for d in sharp_attr.data if d.value)
        K = nv // n
        expect_seam = 2 * (K - 1)      # 2 个标记列 × (环数-1) 条边
        expect_sharp = 1 * (K - 1)     # 1 个标记列 × (环数-1)
        print(f'   网格 {nv} 顶点, {K} 环; 缝合边 {n_seam} (期望 {expect_seam}), '
              f'锐边 {n_sharp} (期望 {expect_sharp})')
        check('缝合边数量正确', n_seam == expect_seam)
        check('锐边数量正确', n_sharp == expect_sharp)
        # 验证标的是纵边（两顶点环号差 1）
        ok_vertical = True
        bad = 0
        for e in me.edges:
            if seam_attr.data[e.index].value or sharp_attr.data[e.index].value:
                a, b = e.vertices
                if abs(a - b) != n:
                    bad += 1
                    ok_vertical = False
        check('标记的都落在纵向边', ok_vertical)
        if bad:
            print(f'   {bad} 条标记边不是纵向边')
    else:
        check('边属性已创建', False)

    curve_hair.unregister()
    print(f'\n== 轮廓标记测试: {ok[0]} 通过, {fail[0]} 失败 ==')
    sys.exit(1 if fail[0] else 0)


try:
    main()
except Exception as e:
    import traceback
    traceback.print_exc()
    print(f'\n== 异常: {e!r} ==')
    sys.exit(1)
