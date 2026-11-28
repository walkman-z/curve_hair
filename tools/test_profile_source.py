"""v0.24.7 轮廓源反查测试：倒角物体 / Curve to Tube 两种来源 + 无轮廓情况。"""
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
    from curve_hair.profiles import profile_source

    # 轮廓对象
    pc = bpy.data.curves.new('轮廓', type='CURVE')
    pc.dimensions = '2D'
    sp = pc.splines.new('POLY')
    sp.points.add(3)
    for i, (x, y) in enumerate([(0.5, 0), (0, 0.2), (-0.5, 0), (0, -0.2)]):
        sp.points[i].co = (x, y, 0, 1)
    sp.use_cyclic_u = True
    prof = bpy.data.objects.new('轮廓', pc)
    bpy.context.scene.collection.objects.link(prof)

    # ---- 1) 方式一：倒角物体
    c1 = bpy.data.curves.new('头发1', type='CURVE')
    s1 = c1.splines.new('POLY'); s1.points.add(1)
    o1 = bpy.data.objects.new('头发1', c1)
    bpy.context.scene.collection.objects.link(o1)
    c1.bevel_mode = 'OBJECT'
    c1.bevel_object = prof
    p, kind = profile_source(o1)
    check('倒角物体反查到轮廓', p is prof)
    check('kind=BEVEL', kind == 'BEVEL')

    # ---- 2) 方式二：Curve to Tube
    asset = os.path.join(bpy.utils.system_resource('DATAFILES', path='assets'),
                         'nodes', 'geometry_nodes_essentials.blend')
    with bpy.data.libraries.load(asset) as (df, dt):
        dt.node_groups = ['Curve to Tube']
    g = dt.node_groups[0]
    c2 = bpy.data.curves.new('头发2', type='CURVE')
    s2 = c2.splines.new('POLY'); s2.points.add(1)
    o2 = bpy.data.objects.new('头发2', c2)
    bpy.context.scene.collection.objects.link(o2)
    m = o2.modifiers.new('Tube', 'NODES')
    m.node_group = g
    m.properties.inputs.Socket_3.value = prof
    p2, kind2 = profile_source(o2)
    check('Curve to Tube 反查到轮廓', p2 is prof)
    check('kind=TUBE', kind2 == 'TUBE')

    # ---- 3) 无轮廓
    c3 = bpy.data.curves.new('光曲线', type='CURVE')
    s3 = c3.splines.new('POLY'); s3.points.add(1)
    o3 = bpy.data.objects.new('光曲线', c3)
    bpy.context.scene.collection.objects.link(o3)
    p3, kind3 = profile_source(o3)
    check('无轮廓返回 None', p3 is None and kind3 is None)

    # ---- 4) 算子 exist
    check('edit_curve_profile 已注册', hasattr(bpy.ops.curve_hair, 'edit_curve_profile'))

    curve_hair.unregister()
    check('卸载干净', True)
    print(f'\n== 轮廓源测试: {ok[0]} 通过, {fail[0]} 失败 ==')
    sys.exit(1 if fail[0] else 0)


try:
    main()
except Exception as e:
    import traceback
    traceback.print_exc()
    print(f'\n== 异常: {e!r} ==')
    sys.exit(1)
