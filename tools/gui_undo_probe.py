"""GUI 验证实例化轮廓的 Ctrl+Z（背景模式 undo 不可靠，必须真窗口）。

用法：
  blender --factory-startup -P tools/gui_undo_probe.py
脚本会自己建场景、调算子、撤销，然后把结果写到 _gui_undo.txt 并退出。
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_gui_undo.txt')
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


def make_c2t(obj, prof):
    import bpy
    path = os.path.join(bpy.utils.system_resource('DATAFILES'),
                        'assets', 'nodes', 'geometry_nodes_essentials.blend')
    name = None
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        names = [n for n in src.node_groups if 'Curve to Tube' in n]
        if names:
            name = names[0]
            dst.node_groups = [name]
    ng = bpy.data.node_groups.get(name)
    if ng is None:
        return None
    mod = obj.modifiers.new('Curve to Tube', 'NODES')
    mod.node_group = ng
    mod.properties.inputs.Socket_4.value = 'Custom'
    mod.properties.inputs.Socket_26.value = 'Object'
    mod.properties.inputs.Socket_3.value = prof
    return mod


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import profiles as PR
    from curve_hair import marks as MK

    sc = bpy.context.scene
    col = bpy.data.collections.new('HC_UndoColl')
    sc.collection.children.link(col)

    pc = bpy.data.curves.new('undoProf', 'CURVE')
    pc.dimensions = '2D'
    sp = pc.splines.new('POLY')
    sp.points.add(2)
    for i, (x, y) in enumerate(((-0.1, 0.1), (0.1, 0.1), (0.0, -0.1))):
        sp.points[i].co = (x, y, 0, 1)
    sp.use_cyclic_u = True
    prof = bpy.data.objects.new('undoProf', pc)
    col.objects.link(prof)

    curves = []
    for k in range(2):
        c = bpy.data.curves.new(f'ucurve{k}', 'CURVE')
        c.dimensions = '3D'
        s = c.splines.new('POLY')
        s.points.add(2)
        for i in range(3):
            s.points[i].co = (0.3 * k, 0, i * 0.5, 1)
        ob = bpy.data.objects.new(f'ucurve{k}', c)
        col.objects.link(ob)
        make_c2t(ob, prof)
        curves.append(ob)

    def prof_of(ob):
        m = MK.c2t_modifier(ob)
        return MK.profile_object_of(m) if m else None

    bpy.context.view_layer.objects.active = curves[0]
    curves[0].select_set(True)

    # 建立基线：先做一次真实的状态变更再压栈，确保 undo 能回到"场景已建好"。
    # （直接 undo_push 在脚本里不可靠——实测会退回到场景创建之前。）
    for ob in bpy.data.objects:
        ob.select_set(False)
    sc.frame_set(sc.frame_current)      # 触发一次 depsgraph 更新
    bpy.context.view_layer.objects.active = curves[0]
    curves[0].select_set(True)
    bpy.ops.ed.undo_push(message='baseline')
    bpy.context.view_layer.update()
    P('基线已压栈')

    # 造一个可观测的状态变更，确保基线是一个独立的 undo 步骤
    prof['undo_baseline_marker'] = 1
    bpy.ops.ed.undo_push(message='baseline')

    n_obj0 = len(bpy.data.objects)
    n_curve0 = len(bpy.data.curves)
    P(f'初始: 对象 {n_obj0} 曲线数据 {n_curve0} | curve0 轮廓 {prof_of(curves[0]).name}')

    res = bpy.ops.curve_hair.profile_instance_for_curve(
        profile=prof.name, curve=curves[0].name)
    check('实例化 FINISHED', res == {'FINISHED'}, str(res))

    new_prof = prof_of(curves[0])
    P(f'实例化后: 对象 {len(bpy.data.objects)} 曲线数据 {len(bpy.data.curves)}'
      f' | curve0 轮廓 {new_prof.name if new_prof else None}')
    check('实例化确实改变了 curve0 的轮廓',
          new_prof is not None and new_prof != prof,
          new_prof.name if new_prof else '')
    name_after = new_prof.name if new_prof else ''

    # ---- Ctrl+Z
    # 注意：undo 之后所有 Python 对象引用都会失效（StructRNA removed），
    # 必须按名字重新获取，不能复用旧变量。
    bpy.ops.ed.undo()
    P('已执行 undo')

    c0 = bpy.data.objects.get('ucurve0')
    prof_orig = bpy.data.objects.get('undoProf')
    check('撤销后曲线对象仍在', c0 is not None)
    check('撤销后原轮廓仍在', prof_orig is not None)
    prof_now = prof_of(c0) if c0 is not None else None
    P(f'撤销后: 对象 {len(bpy.data.objects)} 曲线数据 {len(bpy.data.curves)}'
      f' | curve0 轮廓 {prof_now.name if prof_now else None}')

    check('撤销：curve0 的轮廓恢复为原轮廓', prof_now is not None and prof_now == prof_orig,
          prof_now.name if prof_now else None)
    check('撤销：对象数回到初始', len(bpy.data.objects) == n_obj0,
          f'{n_obj0} -> {len(bpy.data.objects)}')
    check('撤销：曲线数据数回到初始', len(bpy.data.curves) == n_curve0,
          f'{n_curve0} -> {len(bpy.data.curves)}')
    check('撤销：新轮廓对象已不存在',
          name_after and bpy.data.objects.get(name_after) is None,
          name_after)

    curve_hair.unregister()
    P('')
    P(f'RESULT {ok[0]} passed, {fail[0]} failed')
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write('\n'.join(L))
    bpy.ops.wm.quit_blender()


try:
    main()
except Exception as e:
    import traceback
    P('EXCEPTION', repr(e))
    P(traceback.format_exc())
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write('\n'.join(L))
    try:
        import bpy
        bpy.ops.wm.quit_blender()
    except Exception:
        pass
