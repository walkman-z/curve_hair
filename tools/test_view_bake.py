"""v0.57.0 三项新功能验证。

1) 视图模式「全部」→「全部隐藏」
2) 独立网格（无源曲线的网格：后脑勺头发/饰品）在「只看网格」「只看曲线」都显示
3) 批量烘焙：一键把受管曲线烘成网格，复用 c2t_bake_marked，轮廓不参与

blender -b --factory-startup -P tools/test_view_bake.py
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_view_bake.txt')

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


def mk_mesh(nm):
    import bpy
    me = bpy.data.meshes.new(nm)
    me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                   [(0, 1), (1, 2), (2, 0)], [])
    me.update()
    ob = bpy.data.objects.new(nm, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def mk_poly_curve(nm):
    import bpy
    cc = bpy.data.curves.new(nm, 'CURVE')
    cc.dimensions = '3D'
    ss = cc.splines.new('POLY')
    ss.points.add(1)
    for i in range(2):
        ss.points[i].co = (0.5, 0, i * 0.4, 1)
    ob = bpy.data.objects.new(nm, cc)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def make_c2t_hair(nm):
    """造一条带 Curve to Tube + 轮廓的曲线（复用 Essentials 节点组）。"""
    import bpy
    sc = bpy.context.scene

    pc = bpy.data.curves.new(nm + '_prof', 'CURVE')
    pc.dimensions = '2D'
    sp = pc.splines.new('POLY')
    sp.points.add(2)
    for i, (x, y) in enumerate(((-0.1, 0.1), (0.1, 0.1), (0.0, -0.1))):
        sp.points[i].co = (x, y, 0, 1)
    sp.use_cyclic_u = True
    prof = bpy.data.objects.new(nm + '_prof', pc)
    sc.collection.objects.link(prof)

    hc = bpy.data.curves.new(nm, 'CURVE')
    hc.dimensions = '3D'
    hs = hc.splines.new('POLY')
    hs.points.add(3)
    for i, z in enumerate((0.0, 0.5, 1.0, 1.5)):
        hs.points[i].co = (0.3, 0, z, 1)
    hair = bpy.data.objects.new(nm, hc)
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
    if ng is None:
        return hair, prof, False
    mod = hair.modifiers.new('Curve to Tube', 'NODES')
    mod.node_group = ng
    mod.properties.inputs.Socket_4.value = 'Custom'
    mod.properties.inputs.Socket_26.value = 'Object'
    mod.properties.inputs.Socket_3.value = prof
    return hair, prof, True


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import hair_sets as HS

    sc = bpy.context.scene

    # ============ 1) 视图模式定义
    keys = [k for k, _l, _d in HS.VIEW_MODES]
    labels = {k: l for k, l, _d in HS.VIEW_MODES}
    P('视图模式:', HS.VIEW_MODES)
    check('三档模式', keys == ['HIDEALL', 'MESH', 'CURVE'], str(keys))
    check('第一档叫「全部隐藏」', labels.get('HIDEALL') == '全部隐藏',
          str(labels.get('HIDEALL')))
    check('默认模式不是全显示', HS.DEFAULT_VIEW_MODE == 'MESH',
          str(HS.DEFAULT_VIEW_MODE))
    check('current_view_mode 默认值可用',
          HS.current_view_mode() in keys, HS.current_view_mode())

    # ============ 2) 独立网格判定
    HS.ensure_group('测试组')

    baked = mk_mesh('t.baked')
    baked['hc_baked_from'] = 't.src'
    HS.move_object_to_group(baked, '测试组')
    HS.tag_object(baked, HS.T_MESH, '测试组')

    alone = mk_mesh('t.alone')          # 无 hc_baked_from
    HS.move_object_to_group(alone, '测试组')
    HS.tag_object(alone, HS.T_MESH, '测试组')

    cur = mk_poly_curve('t.curve')
    HS.move_object_to_group(cur, '测试组')
    HS.tag_object(cur, HS.T_CURVE, '测试组')

    check('烘焙网格不算独立', HS.is_standalone_mesh(baked) is False)
    check('无源网格算独立', HS.is_standalone_mesh(alone) is True)

    # ---- 只看网格
    HS.apply_view_mode('MESH')
    check('MESH：曲线隐藏', baked_view(HS, cur) is False)
    check('MESH：烘焙网格显示', baked_view(HS, baked) is True)
    check('MESH：独立网格显示', baked_view(HS, alone) is True)

    # ---- 只看曲线
    HS.apply_view_mode('CURVE')
    check('CURVE：曲线显示', baked_view(HS, cur) is True)
    check('CURVE：烘焙网格隐藏', baked_view(HS, baked) is False)
    check('CURVE：独立网格仍显示（关键需求）',
          baked_view(HS, alone) is True)

    # ---- 全部隐藏
    HS.apply_view_mode('HIDEALL')
    check('HIDEALL：曲线隐藏', baked_view(HS, cur) is False)
    check('HIDEALL：烘焙网格隐藏', baked_view(HS, baked) is False)
    check('HIDEALL：独立网格也隐藏', baked_view(HS, alone) is False)

    # ---- 一致性自检在各模式下都为空
    for m in ('HIDEALL', 'MESH', 'CURVE'):
        HS.apply_view_mode(m)
        bad = HS.check_consistency()
        check(f'{m} 一致性自检为空', not bad, str(bad))

    # ============ 3) 批量烘焙
    P('\n--- 批量烘焙')
    hair1, prof1, ok1 = make_c2t_hair('bulk.hair1')
    hair2, prof2, ok2 = make_c2t_hair('bulk.hair2')
    if not (ok1 and ok2):
        check('C&T 场景创建成功', False, '找不到 Curve to Tube 节点组')
    else:
        check('C&T 场景创建成功', True)

        HS.ensure_group('烘焙组')
        # 用 migrate_object：曲线会带着它的轮廓一起进管理（轮廓进轮廓集合）
        HS.migrate_object(hair1, '烘焙组')
        HS.migrate_object(hair2, '烘焙组')

        # 轮廓应进轮廓集合（不参与烘焙）
        pc = HS.profiles_collection(create=False)
        prof_names = {o.name for o in pc.objects} if pc else set()
        check('轮廓在轮廓集合里',
              prof1.name in prof_names or prof2.name in prof_names,
              str(sorted(prof_names)))

        targets = HS_bake_targets(HS)
        P('烘焙目标:', [o.name for o in targets])
        check('烘焙目标含两条曲线',
              hair1.name in [o.name for o in targets]
              and hair2.name in [o.name for o in targets],
              str([o.name for o in targets]))
        check('烘焙目标不含轮廓',
              prof1.name not in [o.name for o in targets]
              and prof2.name not in [o.name for o in targets])

        res = bpy.ops.curve_hair.bake_all_curves('EXEC_DEFAULT')
        check('批量烘焙 FINISHED', res == {'FINISHED'}, str(res))

        m1 = bpy.data.objects.get(f'{hair1.name}_mesh')
        m2 = bpy.data.objects.get(f'{hair2.name}_mesh')
        check('曲线1 生成了网格', m1 is not None and m1.type == 'MESH',
              getattr(m1, 'name', None))
        check('曲线2 生成了网格', m2 is not None and m2.type == 'MESH',
              getattr(m2, 'name', None))
        if m1 is not None:
            check('网格有顶点', len(m1.data.vertices) > 0,
                  str(len(m1.data.vertices)))
            check('网格有面', len(m1.data.polygons) > 0,
                  str(len(m1.data.polygons)))
            # v0.63.0：来源改存 UID，用 baked_by 判断（改名也不会断）
            from curve_hair import marks as MK
            check('网格记录了来源', MK.baked_by(m1, hair1) is True,
                  f'uid={m1.get("hc_baked_from")} '
                  f'name={m1.get("hc_baked_from_name")}')
            check('网格是独立判定之外（有源）',
                  HS.is_standalone_mesh(m1) is False)

        # 重复烘焙应覆盖而非新增
        n_before = len(bpy.data.objects)
        bpy.ops.curve_hair.bake_all_curves('EXEC_DEFAULT')
        n_after = len(bpy.data.objects)
        check('重复烘焙不新增对象', n_after == n_before,
              f'{n_before} -> {n_after}')

        # ============ 4) review 发现的问题（v0.57.1 回归）
        P('\n--- review 回归')

        # 4a) hide_viewport=True 时必须仍能求值出实体管
        #     （Blender 会跳过隐藏对象的整个修改器栈）
        HS.apply_view_mode('MESH')      # 曲线被插件隐藏
        check('曲线当前 hide_viewport=True', hair1.hide_viewport is True,
              str(hair1.hide_viewport))
        bpy.ops.object.select_all(action='DESELECT')
        hair1.select_set(True)
        bpy.context.view_layer.objects.active = hair1
        try:
            r1 = bpy.ops.curve_hair.c2t_bake_marked('EXEC_DEFAULT')
        except Exception as e:
            r1 = None
            P('  单条烘焙抛异常:', e)
        check('隐藏状态下单条烘焙仍成功', r1 == {'FINISHED'}, str(r1))
        m1b = bpy.data.objects.get(f'{hair1.name}_mesh')
        check('隐藏状态下烘焙出实体网格',
              m1b is not None and len(m1b.data.polygons) > 0,
              f'polys={len(m1b.data.polygons) if m1b else "无对象"}')

        # 4b) 烘焙不能把源曲线误标成「用户 H 隐藏」
        #     （烘焙内部曾用 hide_set(True)，会被 capture_user_hide 捕获）
        try:
            hair1.hide_set(False)
        except Exception:
            pass
        HS._last_hide_get.clear()
        HS.capture_user_hide()
        bpy.ops.object.select_all(action='DESELECT')
        hair1.select_set(True)
        bpy.context.view_layer.objects.active = hair1
        try:
            bpy.ops.curve_hair.c2t_bake_marked('EXEC_DEFAULT')
        except Exception:
            pass
        HS.capture_user_hide()
        check('烘焙不会给源曲线打「用户隐藏」标记',
              hair1.get(HS.OBJ_HIDDEN) is None,
              str(hair1.get(HS.OBJ_HIDDEN)))
        HS.apply_view_mode('CURVE')
        check('切到只看曲线时源曲线可显示（能继续编辑）',
              hair1.visible_get() is True,
              f'visible={hair1.visible_get()} '
              f'hide_viewport={hair1.hide_viewport} '
              f'hc_obj_hidden={hair1.get(HS.OBJ_HIDDEN)}')

        # 4c) 无倒角的普通曲线不应进入烘焙目标（烘出来只有线条没面）
        plain_c = bpy.data.curves.new('bulk.plain', 'CURVE')
        plain_c.dimensions = '3D'
        ps = plain_c.splines.new('POLY')
        ps.points.add(1)
        for i in range(2):
            ps.points[i].co = (1, 0, i, 1)
        plain_ob = bpy.data.objects.new('bulk.plain', plain_c)
        sc.collection.objects.link(plain_ob)
        HS.move_object_to_group(plain_ob, '烘焙组')
        HS.tag_object(plain_ob, HS.T_CURVE, '烘焙组')
        t2 = [o.name for o in HS_bake_targets(HS)]
        check('无倒角曲线被排除出烘焙目标',
              'bulk.plain' not in t2, str(t2))
        check('可烘焙曲线仍在目标里',
              hair1.name in t2, str(t2))

    # ============ 5) v0.59.0：视图模式改为【强制】语义
    P('\n--- 强制视图模式')
    HS.ensure_group('强制组')
    fc = mk_poly_curve('force.curve')
    HS.move_object_to_group(fc, '强制组')
    HS.tag_object(fc, HS.T_CURVE, '强制组')

    fm = mk_mesh('force.mesh')
    fm['hc_baked_from'] = 'force.curve'      # 烘焙网格
    HS.move_object_to_group(fm, '强制组')
    HS.tag_object(fm, HS.T_MESH, '强制组')

    fa = mk_mesh('force.alone')              # 独立网格（饰品）
    HS.move_object_to_group(fa, '强制组')
    HS.tag_object(fa, HS.T_MESH, '强制组')

    # 制造各种「个体不想显示」的状态，验证强制会清掉
    HS.set_object_hidden(fm, True)
    fc.hide_set(True)
    HS.set_group_visible('强制组', False)

    HS.apply_view_mode('MESH')
    check('强制 MESH：曲线隐藏', fc.hide_viewport is True, str(fc.hide_viewport))
    check('强制 MESH：烘焙网格显示（清掉对象开关）',
          fm.hide_viewport is False and fm.get(HS.OBJ_HIDDEN) is None,
          f'hide={fm.hide_viewport} flag={fm.get(HS.OBJ_HIDDEN)}')
    check('强制 MESH：独立网格显示', fa.hide_viewport is False)
    check('强制 MESH：组眼睛被打开', HS.group_visible('强制组') is True)
    check('强制 MESH：H 标记被清', fc.hide_get() is False, str(fc.hide_get()))
    check('强制 MESH 后一致性为空', not HS.check_consistency(),
          str(HS.check_consistency()))

    HS.apply_view_mode('CURVE')
    check('强制 CURVE：曲线显示', fc.hide_viewport is False)
    check('强制 CURVE：烘焙网格隐藏', fm.hide_viewport is True)
    check('强制 CURVE：独立网格仍显示（饰品）',
          fa.hide_viewport is False, str(fa.hide_viewport))
    check('强制 CURVE 后一致性为空', not HS.check_consistency(),
          str(HS.check_consistency()))

    HS.apply_view_mode('HIDEALL')
    check('强制 HIDEALL：曲线隐藏', fc.hide_viewport is True)
    check('强制 HIDEALL：烘焙网格隐藏', fm.hide_viewport is True)
    check('强制 HIDEALL：独立网格也隐藏', fa.hide_viewport is True)
    check('强制 HIDEALL 后一致性为空', not HS.check_consistency(),
          str(HS.check_consistency()))

    # 反复切换结果稳定（幂等）
    HS.apply_view_mode('MESH')
    state1 = (fc.hide_viewport, fm.hide_viewport, fa.hide_viewport)
    HS.apply_view_mode('MESH')
    state2 = (fc.hide_viewport, fm.hide_viewport, fa.hide_viewport)
    check('重复点同一模式结果稳定', state1 == state2, f'{state1} vs {state2}')

    # 强制只影响插件对象，不碰用户对象
    user = mk_mesh('force.user')
    user.hide_viewport = False
    HS.apply_view_mode('CURVE')
    check('强制不碰非插件对象', user.hide_viewport is False,
          str(user.hide_viewport))

    # ============ 6) 走【真实算子路径】（v0.59.1 回归）
    # v0.59.0 的 bug：算子只写了 scene[key] 就指望触发 bpy.props 的 setter，
    # 但实测 ID 属性写入不会触发 setter，导致点按钮完全没反应。
    # 之前的测试全部直接调 apply_view_mode，所以没抓到这个 bug。
    P('\n--- 真实算子路径')
    HS.apply_view_mode('MESH')
    check('算子前：MESH 模式下曲线隐藏', fc.hide_viewport is True,
          str(fc.hide_viewport))

    res = bpy.ops.curve_hair.view_mode('EXEC_DEFAULT', mode='CURVE')
    check('算子 CURVE 返回 FINISHED', res == {'FINISHED'}, str(res))
    check('算子切 CURVE 后曲线显示', fc.hide_viewport is False,
          f'curve_hide={fc.hide_viewport} mode={HS.current_view_mode()}')
    check('算子切 CURVE 后网格隐藏', fm.hide_viewport is True,
          str(fm.hide_viewport))
    check('算子切 CURVE 后模式已记录',
          HS.current_view_mode() == 'CURVE', HS.current_view_mode())

    res = bpy.ops.curve_hair.view_mode('EXEC_DEFAULT', mode='HIDEALL')
    check('算子 HIDEALL 返回 FINISHED', res == {'FINISHED'}, str(res))
    check('算子切 HIDEALL 后都隐藏',
          fc.hide_viewport and fm.hide_viewport and fa.hide_viewport,
          f'curve={fc.hide_viewport} mesh={fm.hide_viewport} '
          f'alone={fa.hide_viewport}')

    res = bpy.ops.curve_hair.view_mode('EXEC_DEFAULT', mode='MESH')
    check('算子切回 MESH 后网格显示', fm.hide_viewport is False,
          str(fm.hide_viewport))
    check('算子切回 MESH 后曲线隐藏', fc.hide_viewport is True,
          str(fc.hide_viewport))

    # 重复点同一个不该失效（值没变也要生效）
    HS.set_object_hidden(fm, True)
    bpy.ops.curve_hair.view_mode('EXEC_DEFAULT', mode='MESH')
    check('重复点同一模式也能复位个体开关',
          fm.get(HS.OBJ_HIDDEN) is None and fm.hide_viewport is False,
          f'flag={fm.get(HS.OBJ_HIDDEN)} hide={fm.hide_viewport}')

    # scene 上的模式值也要对得上（UI 按钮的 depress 依赖它）
    check('scene 存值与当前模式一致',
          bpy.context.scene.get(HS.VIEW_MODE_KEY) == 'MESH',
          str(bpy.context.scene.get(HS.VIEW_MODE_KEY)))

    HS.apply_view_mode('MESH')
    curve_hair.unregister()


def baked_view(HS, ob):
    """对象在当前视图模式下是否应该可见（按插件开关层判断）。"""
    return HS.desired_visible(ob)


def HS_bake_targets(HS):
    from curve_hair import marks as MK
    return MK._bake_targets(HS)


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
