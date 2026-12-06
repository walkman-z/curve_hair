"""v0.65.3 回归：HC 轮廓集合被 exclude 时，编辑轮廓不能崩。

用户报错（真实文件 hibiki.blend）：
  RuntimeError: 错误: 视图层 'ViewLayer' 不包含对象 'BézierCircle'
  File profiles.py:237  context.view_layer.objects.active = prof

根因：轮廓集合在大纲里被取消勾选（exclude=True），里面的对象不属于
view_layer.objects，设 active 直接抛错。

blender -b --factory-startup -P tools/test_profile_exclude.py
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_profile_exclude.txt')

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
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import hair_sets as HS
    from curve_hair import profiles as PR
    from curve_hair import marks as MK

    sc = bpy.context.scene
    vl = bpy.context.view_layer
    HS.ensure_group('G')

    # 建轮廓 + 带 C&T 的曲线
    pc = bpy.data.curves.new('px_prof', 'CURVE')
    pc.dimensions = '2D'
    sp = pc.splines.new('POLY')
    sp.points.add(2)
    for i, (x, y) in enumerate(((-0.1, 0.1), (0.1, 0.1), (0.0, -0.1))):
        sp.points[i].co = (x, y, 0, 1)
    sp.use_cyclic_u = True
    prof = bpy.data.objects.new('px_prof', pc)
    sc.collection.objects.link(prof)

    hc = bpy.data.curves.new('px_hair', 'CURVE')
    hc.dimensions = '3D'
    hs = hc.splines.new('POLY')
    hs.points.add(3)
    for i in range(4):
        hs.points[i].co = (0.3, 0, i * 0.5, 1)
    hair = bpy.data.objects.new('px_hair', hc)
    sc.collection.objects.link(hair)

    path = os.path.join(bpy.utils.system_resource('DATAFILES'),
                        'assets', 'nodes', 'geometry_nodes_essentials.blend')
    ng_name = None
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        names = [n for n in src.node_groups if 'Curve to Tube' in n]
        if names:
            ng_name = names[0]
            dst.node_groups = [ng_name]
    ng = bpy.data.node_groups.get(ng_name)
    mod = hair.modifiers.new('Curve to Tube', 'NODES')
    mod.node_group = ng
    mod.properties.inputs['Socket_4']['value'] = 1
    mod.properties.inputs['Socket_26']['value'] = 0
    mod.properties.inputs['Socket_3']['value'] = prof

    HS.migrate_object(hair, 'G')
    HS.move_object_to_profiles(prof)

    pcol = HS.profiles_collection(create=False)
    check('轮廓集合存在', pcol is not None)
    if pcol is None:
        return

    def find_lc(lc, target):
        if lc.collection == target:
            return lc
        for ch in lc.children:
            r = find_lc(ch, target)
            if r is not None:
                return r
        return None

    # ============ 1) 故意把轮廓集合排除
    P('\n=== 1) 模拟用户把轮廓集合排除')
    lc = find_lc(vl.layer_collection, pcol)
    check('找到轮廓集合的 layer_collection', lc is not None)
    if lc is None:
        return
    lc.exclude = True
    vl.update()
    check('集合已被排除', lc.exclude is True)
    check('排除后对象不在 view layer', prof.name not in vl.objects,
          f'in_vl={prof.name in vl.objects}')

    # 此刻设 active 应该抛错（复现用户现象）
    try:
        vl.objects.active = prof
        raised = False
    except RuntimeError:
        raised = True
    check('排除状态下设 active 会抛 RuntimeError（复现用户报错）', raised)

    # ============ 2) ensure_in_view_layer 应修好
    P('\n=== 2) ensure_in_view_layer 修复')
    r = PR.ensure_in_view_layer(prof)
    check('ensure_in_view_layer 返回 True', r is True, str(r))
    check('集合已被解除排除', find_lc(vl.layer_collection, pcol).exclude is False,
          str(find_lc(vl.layer_collection, pcol).exclude))
    check('对象回到 view layer', prof.name in vl.objects)
    try:
        vl.objects.active = prof
        fixed = True
    except RuntimeError:
        fixed = False
    check('修复后能设 active', fixed)

    # ============ 3) unhide_profile_collection 直接调用
    P('\n=== 3) unhide_profile_collection')
    find_lc(vl.layer_collection, pcol).exclude = True
    vl.update()
    check('再次排除', find_lc(vl.layer_collection, pcol).exclude is True)
    r2 = HS.unhide_profile_collection()
    check('调用返回 True', r2 is True, str(r2))
    check('排除被解除', find_lc(vl.layer_collection, pcol).exclude is False)

    # 幂等
    for _ in range(3):
        HS.unhide_profile_collection()
    check('幂等：连调 3 次仍是 False',
          find_lc(vl.layer_collection, pcol).exclude is False)

    # ============ 4) EDIT 模式下也能设 active
    P('\n=== 4) 曲线编辑模式下')
    bpy.ops.object.select_all(action='DESELECT')
    hair.hide_viewport = False
    hair.select_set(True)
    vl.objects.active = hair
    try:
        bpy.ops.object.mode_set(mode='EDIT')
        in_edit = bpy.context.mode == 'EDIT_CURVE'
    except Exception:
        in_edit = False
    check('进入了曲线编辑模式', in_edit, str(bpy.context.mode))
    if in_edit:
        try:
            PR.ensure_in_view_layer(prof)
            vl.objects.active = prof
            ok_edit = True
        except RuntimeError:
            ok_edit = False
        check('EDIT 模式下能设 active', ok_edit)
        try:
            bpy.ops.object.mode_set(mode='OBJECT')
        except Exception:
            pass

    # ============ 5) move_object_to_profiles 会自动解除排除
    P('\n=== 5) move_object_to_profiles 自动修复')
    find_lc(vl.layer_collection, pcol).exclude = True
    vl.update()
    check('先排除集合', find_lc(vl.layer_collection, pcol).exclude is True)
    # 再造一个轮廓搬进去
    pc2 = bpy.data.curves.new('px_prof2', 'CURVE')
    pc2.dimensions = '2D'
    sp2 = pc2.splines.new('POLY')
    sp2.points.add(2)
    for i, (x, y) in enumerate(((-0.1, 0.1), (0.1, 0.1), (0.0, -0.1))):
        sp2.points[i].co = (x, y, 0, 1)
    sp2.use_cyclic_u = True
    prof2 = bpy.data.objects.new('px_prof2', pc2)
    sc.collection.objects.link(prof2)
    HS.move_object_to_profiles(prof2)
    check('搬入轮廓后集合自动解除排除',
          find_lc(vl.layer_collection, pcol).exclude is False,
          str(find_lc(vl.layer_collection, pcol).exclude))
    check('新轮廓可访问', prof2.name in vl.objects)

    HS.apply_view_mode('MESH')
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
