"""v0.46.0 从快照签出单个对象。

验证（类似 git checkout <commit> -- <path>）：
  1) 签出单个对象：只有它被还原，其它对象保持当前状态
  2) 对象在当前不存在时能新建（曲线）
  3) 快照里没有的对象 → 跳过并报告
  4) 网格签出（只覆盖已有，不新建）
  5) snapshot_object_names 能列出快照内容
  6) 批量签出多个对象

blender -b --factory-startup -P tools/test_snapshot_checkout.py
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_checkout.txt')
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


def make_curve(name, z=0.0, pt0=(0.3, 0.0)):
    import bpy
    c = bpy.data.curves.new(name, 'CURVE')
    c.dimensions = '3D'
    sp = c.splines.new('NURBS')
    sp.points.add(3)
    sp.points[0].co = (pt0[0], pt0[1], z, 1)
    for i in range(1, 4):
        sp.points[i].co = (0.3 + i * 0.01, 0, z + i * 0.5, 1)
    sp.use_endpoint_u = True
    ob = bpy.data.objects.new(name, c)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def make_mesh(name, x=0.0):
    import bpy
    me = bpy.data.meshes.new(name)
    me.from_pydata([(x, 0, 0), (x + 1, 0, 0), (x, 1, 0)],
                   [(0, 1), (1, 2), (2, 0)], [])
    me.update()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def cx(ob):
    return round(ob.data.splines[0].points[0].co.x, 6)


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import snapshots as SN

    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    for t in list(bpy.data.texts):
        if t.name.startswith(SN.TEXT_PREFIX):
            bpy.data.texts.remove(t)

    # 三个对象：A 曲线、B 曲线、M 网格
    a = make_curve('objA', 0.0, (0.10, 0.0))
    b = make_curve('objB', 1.0, (0.20, 0.0))
    m = make_mesh('objMesh', 0.0)

    txt1, st1 = SN.capture(include_meshes=True, note='初始状态')
    P(f'快照 #{st1["id"]}: {st1["curves"]} 曲线, {st1["meshes"]} 网格')

    # 全部改掉
    a.data.splines[0].points[0].co.x = 9.0
    b.data.splines[0].points[0].co.x = 9.0
    m.data.vertices[0].co.x = 9.0

    # ============ 1) 快照内容列表
    names = SN.snapshot_object_names(txt1)
    P(f'\n快照内容: 曲线 {names["curves"]}, 网格 {names["meshes"]}')
    check('列出曲线', set(names['curves']) == {'objA', 'objB'},
          str(names['curves']))
    check('列出网格', names['meshes'] == ['objMesh'], str(names['meshes']))

    # ============ 2) 签出单个对象
    r = SN.checkout_object(txt1, 'objA')
    P(f'\n签出 objA: {r}')
    check('签出返回 restored', r == 'restored', str(r))
    check('objA 已还原', cx(a) == 0.1, str(cx(a)))
    check('objB 未受影响（仍是 9.0）', cx(b) == 9.0, str(cx(b)))
    check('网格未受影响',
          abs(m.data.vertices[0].co.x - 9.0) < 1e-6,
          str(round(m.data.vertices[0].co.x, 3)))

    # ============ 3) 签出网格
    r2 = SN.checkout_object(txt1, 'objMesh')
    P(f'签出 objMesh: {r2}')
    check('网格签出成功', r2 == 'restored', str(r2))
    check('网格顶点已还原',
          abs(m.data.vertices[0].co.x) < 1e-6,
          str(round(m.data.vertices[0].co.x, 6)))
    check('objB 仍未受影响', cx(b) == 9.0, str(cx(b)))

    # ============ 4) 快照里没有的对象
    c = make_curve('objC', 2.0)
    r3 = SN.checkout_object(txt1, 'objC')
    P(f'\n签出快照里没有的 objC: {r3}')
    check('不在快照里返回 None', r3 is None, str(r3))

    # ============ 5) 对象被删掉后签出 → 新建
    bpy.data.objects.remove(b, do_unlink=True)
    check('objB 已删除', bpy.data.objects.get('objB') is None)
    r4 = SN.checkout_object(txt1, 'objB')
    P(f'签出已删除的 objB: {r4}')
    check('已删除对象能重建', r4 == 'created', str(r4))
    b2 = bpy.data.objects.get('objB')
    check('重建的对象存在', b2 is not None)
    if b2 is not None:
        check('重建的曲线数据正确', cx(b2) == 0.2, str(cx(b2)))

    # ============ 6) 批量签出
    a.data.splines[0].points[0].co.x = 7.0
    m.data.vertices[0].co.x = 7.0
    res = SN.checkout_objects(txt1, ['objA', 'objMesh'])
    P(f'\n批量签出: {res}')
    check('批量签出两个', len(res) == 2, str(res))
    check('objA 还原', cx(a) == 0.1, str(cx(a)))
    check('objMesh 还原', abs(m.data.vertices[0].co.x) < 1e-6,
          str(round(m.data.vertices[0].co.x, 6)))

    # ============ 7) 算子：签出选中对象
    a.data.splines[0].points[0].co.x = 5.0
    bpy.ops.object.select_all(action='DESELECT')
    a.select_set(True)
    bpy.context.view_layer.objects.active = a
    res_op = bpy.ops.curve_hair.snapshot_checkout(
        'EXEC_DEFAULT', name=txt1.name, restore_meshes=True)
    check('签出算子 FINISHED', res_op == {'FINISHED'}, str(res_op))
    check('算子签出后 objA 已还原', cx(a) == 0.1, str(cx(a)))

    # ============ 8) 无快照时签出
    for t in list(bpy.data.texts):
        if t.name.startswith(SN.TEXT_PREFIX):
            bpy.data.texts.remove(t)
    try:
        res2 = bpy.ops.curve_hair.snapshot_checkout('EXEC_DEFAULT', name='')
        rejected = res2 == {'CANCELLED'}
        err = ''
    except RuntimeError as e:
        rejected = True
        err = str(e)[:40]
    check('无快照时签出被拒绝', rejected, err)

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
