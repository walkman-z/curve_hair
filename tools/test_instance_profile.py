"""v0.34.0 实例化轮廓（当前曲线独享）验证。

场景：一条轮廓被两条曲线共享 → 对其中一条实例化
  1) 新轮廓对象被创建，名字带 .独享
  2) 新轮廓与原轮廓在【同一个集合】
  3) 当前曲线的 C&T 轮廓输入改成新轮廓
  4) 另一条曲线的轮廓输入【不变】仍指向原轮廓
  5) 新轮廓的 spline 数据与原轮廓一致，但改它不影响原轮廓（数据已独立）
  6) 轮廓只被一条曲线用时，不复制（返回 CANCELLED）
  7) Ctrl+Z 能撤销整个操作（对象消失、曲线输入回到原轮廓）

blender -b --factory-startup -P tools/test_instance_profile.py
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_instance.txt')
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
    """给曲线挂官方 Curve to Tube（从 Essentials 资产加载）。"""
    import bpy
    path = os.path.join(bpy.utils.system_resource('DATAFILES'),
                        'assets', 'nodes', 'geometry_nodes_essentials.blend')
    ng = None
    name = None
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        names = [n for n in src.node_groups if 'Curve to Tube' in n]
        if names:
            name = names[0]
            dst.node_groups = [name]
    if name:
        ng = bpy.data.node_groups.get(name)
    if ng is None:
        return None
    mod = obj.modifiers.new('Curve to Tube', 'NODES')
    mod.node_group = ng
    mod.properties.inputs.Socket_4.value = 'Custom'
    mod.properties.inputs.Socket_26.value = 'Object'
    mod.properties.inputs.Socket_3.value = prof
    return mod


def c2t_profile(obj):
    from curve_hair import marks as MK
    m = MK.c2t_modifier(obj)
    return MK.profile_object_of(m) if m else None


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import profiles as PR

    sc = bpy.context.scene
    col = bpy.data.collections.new('HC_TestColl')
    sc.collection.children.link(col)

    # ---- 轮廓（三角形 3 点）
    pc = bpy.data.curves.new('sharedProf', 'CURVE')
    pc.dimensions = '2D'
    sp = pc.splines.new('POLY')
    sp.points.add(2)
    for i, (x, y) in enumerate(((-0.1, 0.1), (0.1, 0.1), (0.0, -0.1))):
        sp.points[i].co = (x, y, 0, 1)
    sp.use_cyclic_u = True
    prof = bpy.data.objects.new('sharedProf', pc)
    col.objects.link(prof)
    prof['hc_profile'] = 1

    # ---- 两条曲线共享这一条轮廓
    curves = []
    for k in range(2):
        c = bpy.data.curves.new(f'curve{k}', 'CURVE')
        c.dimensions = '3D'
        s = c.splines.new('POLY')
        s.points.add(2)
        for i in range(3):
            s.points[i].co = (0.3 * k, 0, i * 0.5, 1)
        ob = bpy.data.objects.new(f'curve{k}', c)
        col.objects.link(ob)
        make_c2t(ob, prof)
        curves.append(ob)

    # 曲线 0 是"当前选中/编辑目标"
    bpy.context.view_layer.objects.active = curves[0]
    curves[0].select_set(True)

    # ---- 前置检查
    users = PR.curves_using_profile(prof)
    check('轮廓被 2 条曲线共享', len(users) == 2, str([o.name for o in users]))
    check('曲线0 用 sharedProf', c2t_profile(curves[0]) == prof)
    check('曲线1 用 sharedProf', c2t_profile(curves[1]) == prof)

    n_obj0 = len(bpy.data.objects)
    n_curve0 = len(bpy.data.curves)

    # ---- 运行实例化
    res = bpy.ops.curve_hair.profile_instance_for_curve(
        profile=prof.name, curve=curves[0].name)
    check('实例化 FINISHED', res == {'FINISHED'}, str(res))

    new_prof = c2t_profile(curves[0])
    check('曲线0 的轮廓已换', new_prof is not None and new_prof != prof,
          new_prof.name if new_prof else None)
    check('新轮廓名含 .独享',
          new_prof is not None and '独享' in new_prof.name,
          new_prof.name if new_prof else '')
    check('曲线1 的轮廓没变（仍是原轮廓）', c2t_profile(curves[1]) == prof,
          c2t_profile(curves[1]).name if c2t_profile(curves[1]) else None)
    check('对象数 +1', len(bpy.data.objects) == n_obj0 + 1,
          f'{n_obj0} -> {len(bpy.data.objects)}')
    check('曲线数据 +1（数据已独立）', len(bpy.data.curves) == n_curve0 + 1,
          f'{n_curve0} -> {len(bpy.data.curves)}')

    # ---- 同一集合
    if new_prof is not None:
        sets_old = {c.name for c in prof.users_collection}
        sets_new = {c.name for c in new_prof.users_collection}
        P(f'原轮廓集合 {sets_old} | 新轮廓集合 {sets_new}')
        check('新轮廓与原轮廓在同一集合',
              sets_old == sets_new and 'HC_TestColl' in sets_new,
              f'{sets_new} vs {sets_old}')
        check('新轮廓被标记为轮廓项', bool(new_prof.get('hc_profile')))
        # 数据独立性
        a = [(p.co.x, p.co.y) for p in prof.data.splines[0].points]
        b = [(p.co.x, p.co.y) for p in new_prof.data.splines[0].points]
        check('新轮廓几何与原轮廓一致', a == b, f'{len(a)} vs {len(b)} 点')
        # 改新轮廓不应影响原轮廓
        new_prof.data.splines[0].points[0].co.x += 0.05
        a2 = [(p.co.x, p.co.y) for p in prof.data.splines[0].points]
        check('修改新轮廓不影响原轮廓', a2 == a)

    # ---- 只有一条曲线在用时不复制
    new_prof2 = c2t_profile(curves[0])
    n_obj1 = len(bpy.data.objects)
    res2 = bpy.ops.curve_hair.profile_instance_for_curve(
        profile=new_prof2.name, curve=curves[0].name)
    check('独享后再实例化 → CANCELLED', res2 == {'CANCELLED'}, str(res2))
    check('独享后再实例化不新增对象', len(bpy.data.objects) == n_obj1,
          f'{n_obj1} -> {len(bpy.data.objects)}')

    # ================= edit_curve_profile 的 target_curve 传递 =================
    # v0.34.1 修复的崩溃点：这里曾把 profile_source 的 2 个返回值解包成 3 个
    import curve_hair.profiles as PR2
    c0 = bpy.data.objects.get('curve0')
    c1 = bpy.data.objects.get('curve1')
    if c0 is not None and c1 is not None:
        p0, k0 = PR2.profile_source(c0)
        check('profile_source 返回 2 值', isinstance(p0, object) and k0 is not None,
              f'{k0}')
        # 后台没有 3D 视口，poll 会失败。这里用 ast 静态检查替代运行：
        # 确认调用点解包数量正确（v0.34.1 崩溃的就是这里）
        import ast as _ast
        import inspect
        src_txt = inspect.getsource(PR2.CH_OT_edit_curve_profile.execute)
        tree = _ast.parse(src_txt.strip())
        ok3 = True
        err3 = ''
        for node in _ast.walk(tree):
            if isinstance(node, _ast.Assign) and isinstance(node.value, _ast.Call):
                fname = getattr(node.value.func, 'id', None)
                if fname in ('profile_source', 'selected_curve_profile'):
                    want = 2 if fname == 'profile_source' else 3
                    tgt = node.targets[0]
                    if isinstance(tgt, _ast.Tuple) and len(tgt.elts) != want:
                        ok3 = False
                        err3 = (f'{fname} 返回 {want} 值却解包 {len(tgt.elts)} 个'
                                f' (行 {node.lineno})')
        check('edit_curve_profile 解包数量正确', ok3, err3 or '通过静态检查')
        # 帧编辑器开起来了就把 target_curve 带上了
        from curve_hair import profile_frame as PF
        op = PF.STATE.get('op')
        if op is not None:
            P(f'  帧编辑器已开 | target_curve={getattr(op, "target_curve", None)!r}'
              f' | prof={op.prof.name}')
            check('target_curve 已传递到帧编辑器',
                  getattr(op, 'target_curve', '') == c1.name,
                  getattr(op, 'target_curve', ''))
            op._end(None, commit=False)
        else:
            P('  注：无 GUI 上下文时帧编辑器不启动（bpy.ops 在后台不 invoke）')

    curve_hair.unregister()
    P('')
    P('注：Ctrl+Z 的验证需要 GUI，见 tools/test_instance_undo.py')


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
