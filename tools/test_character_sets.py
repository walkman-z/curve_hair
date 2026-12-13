"""v0.70.0 批次 1：角色集合树 / HC_Root / Solo / 骨架 / 工具作用域。

覆盖：
  1) 默认角色集合树：HC 角色、HC_Root、6 顶层组 + 5 头发子组、hair 角色标记
  2) 任意多层嵌套：cloth -> upper -> jacket 的创建、遍历、删除中间层不丢子组/对象
  3) HC_Root 父级：Keep Transform、已有父级保护、轮廓绝不挂
  4) ARMATURE 收纳到「骨骼」组，MESH/CURVE 可见、HIDEALL 隐藏
  5) 累加五角星 Solo：单组/多组/父组/子组穿透/取消恢复/父子眼睛继承
  6) mesh_tools 作用域：只动头发集合，body 网格毫发无损

blender -b --factory-startup -P tools/test_character_sets.py
"""
import math
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_character_sets.txt')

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


def mkbox(nm):
    import bpy
    me = bpy.data.meshes.new(nm)
    me.from_pydata(
        [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
         (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)],
        [], [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4),
             (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)])
    me.update()
    ob = bpy.data.objects.new(nm, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def mkcurve(nm):
    import bpy
    cc = bpy.data.curves.new(nm, 'CURVE')
    cc.dimensions = '3D'
    sp = cc.splines.new('POLY')
    sp.points.add(1)
    for i in range(2):
        sp.points[i].co = (0.5, 0, i * 0.4, 1)
    ob = bpy.data.objects.new(nm, cc)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def mw_delta(a, b):
    """两个 Matrix 的最大元素差。"""
    return max(abs(a[r][c] - b[r][c]) for r in range(4) for c in range(4))


def main():
    import bpy
    from mathutils import Euler, Matrix
    import curve_hair
    curve_hair.register()
    from curve_hair import hair_sets as HS
    from curve_hair import mesh_tools as MT
    from curve_hair import hair_init as HI

    sc = bpy.context.scene
    vl = bpy.context.view_layer

    # ============ 1) 默认角色集合树
    P('\n=== 1) 默认角色集合树')
    made, existed = HS.init_default_groups()
    P(f'新建: {made}')
    P(f'已存在: {existed}')
    root = HS.root_collection(create=False)
    check('角色根集合存在且名为 HC 角色',
          root is not None and root.name == HS.ROOT_COLL_NAME,
          root.name if root else None)
    check('角色根集合带 hc_root 标记', bool(root.get('hc_root')))
    check('默认组共 11 个', len(HS.DEFAULT_GROUPS) == 11,
          str(HS.DEFAULT_GROUPS))
    check('首次初始化创建了所有默认组',
          set(made) == set(HS.DEFAULT_GROUPS) and not existed, str(made))

    cr = HS.char_root_empty(create=False)
    check('HC_Root 空物体已创建',
          cr is not None and cr.type == 'EMPTY', getattr(cr, 'name', None))
    check('HC_Root 打了角色根标记', cr is not None and bool(cr.get(HS.CHAR_ROOT_TAG)))
    check('HC_Root 链入角色根集合',
          cr is not None and cr.name in root.objects)
    check('HC_Root 显示为普通坐标轴',
          cr is not None and cr.empty_display_type == 'PLAIN_AXES'
          and abs(cr.empty_display_size - 0.5) < 1e-9,
          f'{cr.empty_display_type} {cr.empty_display_size}')
    check('HC_Root 不被当成普通对象',
          HS.object_type(cr) is None and not HS.is_snapshot(cr))

    top_names = ['body', 'head', 'cloth', 'item', '骨骼', 'hair']
    for name in top_names:
        col = HS.get_group(name)
        check(f'顶层组「{name}」存在', col is not None)
        if col is not None:
            check(f'顶层组「{name}」在根集合下', col.name in root.children,
                  col.name)
    hair = HS.get_group('hair')
    check('hair 带 hc_role=hair',
          hair is not None and hair.get(HS.GROUP_ROLE) == 'hair',
          str(hair.get(HS.GROUP_ROLE) if hair else None))
    for name in ('hair_front', 'hair_side', 'hair_back',
                 'hair_detail', 'hair_inside'):
        col = HS.get_group(name)
        check(f'头发子组「{name}」存在', col is not None)
        if col is not None and hair is not None:
            check(f'头发子组「{name}」挂在 hair 下',
                  col.name in hair.children, col.name)
    check('hair_group_collections 覆盖总组与子组',
          set(c.name for c in HS.hair_group_collections())
          == {'HC_hair', 'HC_hair_front', 'HC_hair_side', 'HC_hair_back',
              'HC_hair_detail', 'HC_hair_inside'},
          str([c.name for c in HS.hair_group_collections()]))
    check('分组默认色生效',
          HS.group_color('hair') == HS.DEFAULT_GROUP_COLORS['hair'],
          str(HS.group_color('hair')))
    made2, existed2 = HS.init_default_groups()
    check('重复初始化是幂等的',
          made2 == [] and set(existed2) == set(HS.DEFAULT_GROUPS),
          f'{made2} / {len(existed2)}')

    # ============ 2) 任意三层嵌套 + 删除中间层
    P('\n=== 2) 三层嵌套 / 删除中间层')
    cloth = HS.get_group('cloth')
    upper = HS.ensure_group('upper', parent='cloth')
    check('第二层 upper 创建成功', upper is not None)
    check('upper 挂在 cloth 下',
          upper is not None and upper.name in cloth.children)
    jacket = HS.ensure_group('jacket', parent=upper)
    check('第三层 jacket 创建成功', jacket is not None)
    check('jacket 挂在 upper 下',
          jacket is not None and jacket.name in upper.children)

    tree = {it['name']: it for it in HS.iter_group_tree()}
    check('iter_group_tree 顶层顺序自然',
          [it['name'] for it in HS.iter_group_tree()
           if it['depth'] == 0] == top_names,
          str([it['name'] for it in HS.iter_group_tree()
               if it['depth'] == 0]))
    check('cloth 深度 0', tree['cloth']['depth'] == 0, str(tree['cloth']))
    check('upper 深度 1', tree['upper']['depth'] == 1, str(tree['upper']))
    check('jacket 深度 2', tree['jacket']['depth'] == 2, str(tree['jacket']))
    check('parent_group_of_coll(jacket) = upper',
          HS.parent_group_of_coll(jacket) is upper)
    check('ancestor_group_colls(jacket) 含 upper 与 cloth',
          [c.name for c in HS.ancestor_group_colls(jacket)][:2]
          == [upper.name, cloth.name],
          str([c.name for c in HS.ancestor_group_colls(jacket)]))
    check('descendant_group_colls(cloth) 含 upper/jacket',
          {c.name for c in HS.descendant_group_colls(cloth)}
          >= {upper.name, jacket.name})

    jbox = mkbox('char.jacket')
    HS.move_object_to_group(jbox, 'upper')
    HS.tag_object(jbox, HS.T_MESH, 'upper')
    check('对象可收进第二层组', HS.group_of_object(jbox) == 'upper',
          str(HS.group_of_object(jbox)))

    ok_rm = HS.remove_group('upper')
    check('删除中间层返回成功', ok_rm)
    check('中间层已删除', HS.get_group('upper') is None)
    jacket2 = HS.get_group('jacket')
    check('子组 jacket 未丢失', jacket2 is not None)
    check('jacket 上移到 cloth', jacket2 is not None
          and jacket2.name in cloth.children,
          str([c.name for c in cloth.children]))
    check('对象上移到 cloth', jbox.name in cloth.objects,
          str([o.name for o in cloth.objects]))
    check('对象归属标记更新为 cloth',
          HS.group_of_object(jbox) == 'cloth', str(HS.group_of_object(jbox)))
    check('jacket 新深度为 1',
          {it['name']: it['depth'] for it in HS.iter_group_tree()}['jacket'] == 1)

    # ============ 3) HC_Root 父级管理
    P('\n=== 3) HC_Root 父级 / Keep Transform')
    cr = HS.char_root_empty(create=True)
    cr.location = (1.0, 2.0, 3.0)
    cr.rotation_euler = Euler((0.3, 0.4, 0.5), 'XYZ')
    vl.update()

    moved = mkbox('char.moved')
    moved.matrix_world = (Matrix.Translation((4.0, 5.0, 6.0))
                          @ Euler((0.2, 0.1, -0.3), 'XYZ').to_matrix().to_4x4())
    before = moved.matrix_world.copy()
    HS.migrate_object(moved, 'body')
    check('无父级对象收纳后挂到 HC_Root', moved.parent is cr,
          getattr(moved.parent, 'name', None))
    check('挂父级后世界坐标不变（Keep Transform）',
          mw_delta(before, moved.matrix_world) < 1e-5,
          str(mw_delta(before, moved.matrix_world)))

    # 已有父级（骨架/骨骼）绝不被篡改
    arm_data = bpy.data.armatures.new('char.rig')
    arm = bpy.data.objects.new('char.rig', arm_data)
    sc.collection.objects.link(arm)
    HS.migrate_object(arm, '骨骼')
    bound = mkbox('char.bound')
    bound.parent = arm
    bound.matrix_parent_inverse = Matrix.Identity(4)
    bound.matrix_world = Matrix.Translation((2.0, -1.0, 0.5))
    before_bound = bound.matrix_world.copy()
    HS.migrate_object(bound, 'body')
    check('已有父级的网格保留原父级', bound.parent is arm,
          getattr(bound.parent, 'name', None))
    check('已有父级对象世界坐标不变',
          mw_delta(before_bound, bound.matrix_world) < 1e-5,
          str(mw_delta(before_bound, bound.matrix_world)))
    check('attach_to_char_root 对已有父级返回 False',
          HS.attach_to_char_root(bound) is False)

    # 轮廓绝不挂 HC_Root
    prof = mkcurve('char.prof')
    prof[HS.TYPE_TAG] = HS.T_PROFILE
    HS.move_object_to_profiles(prof)
    check('轮廓不挂 HC_Root', HS.attach_to_char_root(prof) is False
          and prof.parent is None, getattr(prof.parent, 'name', None))

    # 初始化样条在已有集合树里直接进 hair 组
    hs = HI.create_initial_hair()
    hair_ob = hs['hair']
    check('初始化曲线链入 HC_hair', HS.get_group('hair') is not None
          and hair_ob.name in HS.get_group('hair').objects,
          str([c.name for c in hair_ob.users_collection]))
    check('初始化曲线归属标记 hair',
          HS.group_of_object(hair_ob) == 'hair',
          str(HS.group_of_object(hair_ob)))
    check('初始化曲线挂到 HC_Root', hair_ob.parent is cr,
          getattr(hair_ob.parent, 'name', None))
    check('初始化轮廓不挂 HC_Root',
          hs['profile'].parent is None,
          getattr(hs['profile'].parent, 'name', None))

    # ============ 4) ARMATURE 对象
    P('\n=== 4) ARMATURE 收纳 / 视图模式')
    check('骨架分类为 T_ARMATURE',
          HS.object_type(arm) == HS.T_ARMATURE, str(HS.object_type(arm)))
    check('骨架收进骨骼组', HS.group_of_object(arm) == '骨骼',
          str(HS.group_of_object(arm)))
    bpy.ops.object.select_all(action='DESELECT')
    arm.select_set(True)
    vl.objects.active = arm
    check('骨架在可收纳列表里', arm in HS.migratable_objects(bpy.context),
          str([o.name for o in HS.migratable_objects(bpy.context)]))

    HS.apply_view_mode('MESH')
    check('只看网格：骨架可见', arm.hide_viewport is False,
          str(arm.hide_viewport))
    HS.apply_view_mode('CURVE')
    check('只看曲线：骨架可见', arm.hide_viewport is False,
          str(arm.hide_viewport))
    HS.apply_view_mode('HIDEALL')
    check('全部隐藏：骨架隐藏', arm.hide_viewport is True,
          str(arm.hide_viewport))
    HS.apply_view_mode('MESH')

    # ============ 5) 累加五角星 Solo
    P('\n=== 5) 累加 Solo / 父子眼睛')
    bodies = {}
    for gname in ('body', 'head', 'hair_front', 'hair_side', 'hair_back'):
        ob = mkbox(f'solo.{gname}')
        HS.move_object_to_group(ob, gname)
        HS.tag_object(ob, HS.T_MESH, gname)
        bodies[gname] = ob

    HS.apply_view_mode('MESH')
    HS.set_group_visible('hair_back', False)
    baseline = {g: HS.desired_visible(o, g) for g, o in bodies.items()}
    check('基线：hair_back 闭眼，其余可见',
          baseline['hair_back'] is False
          and all(baseline[g] for g in ('body', 'head', 'hair_front',
                                       'hair_side')),
          str(baseline))

    # a) 单组 Solo
    HS.set_group_solo('head', True)
    check('单组 Solo：只有 head 可见',
          all(HS.desired_visible(o, g) == (g == 'head')
              for g, o in bodies.items()),
          str({g: HS.desired_visible(o, g) for g, o in bodies.items()}))
    check('Solo 是累加语义（没有自动关闭自己）',
          HS.group_solo('head') is True and HS.any_solo_active())

    # b) 累加多组 Solo：head + hair_front
    HS.set_group_solo('hair_front', True)
    check('累加 Solo 后两组都点亮',
          HS.group_solo('head') and HS.group_solo('hair_front')
          and len(HS.solo_groups()) == 2,
          str([c.name for c in HS.solo_groups()]))
    check('累加 Solo：head + hair_front 并集可见',
          all(HS.desired_visible(o, g) == (g in ('head', 'hair_front'))
              for g, o in bodies.items()),
          str({g: HS.desired_visible(o, g) for g, o in bodies.items()}))

    # c) 取消全部 Solo → 完整恢复原来眼睛状态
    HS.clear_all_solo()
    check('clear_all_solo 清空标记', not HS.any_solo_active(),
          str([c.name for c in HS.solo_groups()]))
    check('取消 Solo 后恢复各组原眼睛状态',
          {g: HS.desired_visible(o, g) for g, o in bodies.items()} == baseline,
          str({g: HS.desired_visible(o, g) for g, o in bodies.items()}))

    # d) 父组 hair Solo → 所有子组一起显示
    HS.set_group_visible('hair_back', True)
    HS.set_group_solo('hair', True)
    hair_kids = ('hair_front', 'hair_side', 'hair_back')
    check('父组 Solo：头发子组全部可见',
          all(HS.desired_visible(bodies[g], g) for g in hair_kids),
          str({g: HS.desired_visible(bodies[g], g) for g in hair_kids}))
    check('父组 Solo：非头发组隐藏',
          not HS.desired_visible(bodies['body'], 'body')
          and not HS.desired_visible(bodies['head'], 'head'))

    # e) 子组 Solo 穿透父组闭眼
    HS.clear_all_solo()
    HS.set_group_visible('hair', False)
    HS.set_group_solo('hair_front', True)
    check('子组 Solo 穿透父组闭眼：hair_front 可见',
          HS.desired_visible(bodies['hair_front'], 'hair_front') is True)
    check('子组 Solo 时其它子组隐藏',
          not HS.desired_visible(bodies['hair_side'], 'hair_side')
          and not HS.desired_visible(bodies['hair_back'], 'hair_back'))

    # f) 取消 Solo 后，父组仍闭眼 → 子树继承隐藏
    HS.clear_all_solo()
    check('取消子组 Solo 后父组闭眼仍生效',
          not HS.desired_visible(bodies['hair_front'], 'hair_front'),
          str(HS.desired_visible(bodies['hair_front'], 'hair_front')))

    # g) 树形眼睛继承：父组 hair 闭眼 → 子组隐藏
    HS.set_group_visible('hair', False)
    check('父组闭眼 → 子组全部隐藏',
          not any(HS.desired_visible(bodies[g], g) for g in hair_kids),
          str({g: HS.desired_visible(bodies[g], g) for g in hair_kids}))
    check('group_effective_visible 反映继承',
          HS.group_effective_visible('hair_front') is False)
    HS.set_group_visible('hair', True)
    HS.set_group_visible('hair_back', False)
    check('父组重开 → 未单独闭眼的子组恢复',
          HS.desired_visible(bodies['hair_front'], 'hair_front') is True
          and HS.desired_visible(bodies['hair_back'], 'hair_back') is False)
    HS.set_group_visible('hair_back', True)
    HS.resync_all()
    check('Solo/眼睛操作后一致性自检为空', not HS.check_consistency(),
          str(HS.check_consistency()))

    # ============ 6) mesh_tools 作用域隔离
    P('\n=== 6) mesh_tools 只作用于头发集合')
    body_ob = mkbox('scope.body')
    HS.move_object_to_group(body_ob, 'body')
    HS.tag_object(body_ob, HS.T_MESH, 'body')
    hair_ob2 = mkbox('scope.hair')
    HS.move_object_to_group(hair_ob2, 'hair_front')
    HS.tag_object(hair_ob2, HS.T_MESH, 'hair_front')

    names = [o.name for o in MT.managed_meshes()]
    check('managed_meshes 含头发网格', 'scope.hair' in names, str(names))
    check('managed_meshes 排除 body 网格', 'scope.body' not in names, str(names))

    HS.apply_view_mode('MESH')
    r_sub = MT.set_subdiv_uniform(2)
    check('细分作用于头发网格',
          MT.subdiv_info(hair_ob2)[0] and MT.subdiv_info(hair_ob2)[1] == 2,
          str(MT.subdiv_info(hair_ob2)))
    check('body 网格没有被加细分', MT.find_subdiv(body_ob) is None,
          str([m.type for m in body_ob.modifiers]))
    check('细分统计没有把 body 算进去', r_sub['created'] >= 1, str(r_sub))

    r_shade = MT.set_shade('SMOOTH')
    check('平滑作用于头发网格',
          all(p.use_smooth for p in hair_ob2.data.polygons))
    check('body 网格着色毫发无损（仍平直）',
          not any(p.use_smooth for p in body_ob.data.polygons),
          str([p.use_smooth for p in body_ob.data.polygons]))
    check('着色统计没有把 body 算进去', r_shade['changed'] >= 1, str(r_shade))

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
