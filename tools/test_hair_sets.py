"""v0.43.0 发型集合管理验证。

验证：
  1) 根集合 / 分组集合 / 轮廓集合的创建
  2) 分组的新建/改名/删除（删除时对象上移到根集合，不删对象）
  3) 单分组：对象移入新组时从旧组移除
  4) 迁移：选中曲线 → 曲线 + 轮廓 + 烘焙网格一起进分组
  5) 显示控制：组显隐、按类型显隐（只看网格/只看曲线）
  6) hide_viewport 和 hide_render 同步（HairMesh 漏了 hide_render）
  7) 轮廓集合永不显示

blender -b --factory-startup -P tools/test_hair_sets.py
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_hair_sets.txt')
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


def make_curve(name, z=0.0):
    import bpy
    c = bpy.data.curves.new(name, 'CURVE')
    c.dimensions = '3D'
    sp = c.splines.new('NURBS')
    sp.points.add(3)
    for i in range(4):
        sp.points[i].co = (0.3, 0, z + i * 0.5, 1)
    sp.use_endpoint_u = True
    ob = bpy.data.objects.new(name, c)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def make_profile(name):
    import bpy
    c = bpy.data.curves.new(name, 'CURVE')
    c.dimensions = '2D'
    sp = c.splines.new('POLY')
    sp.points.add(5)
    for i in range(6):
        import math
        a = 2 * math.pi * i / 6
        sp.points[i].co = (0.1 * math.cos(a), 0.1 * math.sin(a), 0, 1)
    sp.use_cyclic_u = True
    ob = bpy.data.objects.new(name, c)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def make_mesh(name, baked_from):
    import bpy
    me = bpy.data.meshes.new(name)
    me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1), (1, 2), (2, 0)], [])
    me.update()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    ob['hc_baked_from'] = baked_from
    return ob


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import hair_sets as HS

    sc = bpy.context.scene

    # ============ 1) 集合创建
    root = HS.root_collection()
    check('根集合已创建', root is not None and root.name == HS.ROOT_NAME,
          root.name if root else '')
    check('根集合在场景下', root.name in sc.collection.children)

    # ============ 2) 分组增删改
    col = HS.ensure_group('前发')
    check('新建分组', col is not None and col.name == 'HC_前发',
          col.name if col else '')
    check('集合名带 HC_ 前缀', col.name.startswith('HC_'), col.name)
    check('分组标记存短名', col.get(HS.GROUP_TAG) == '前发',
          str(col.get(HS.GROUP_TAG)))
    check('分组在根集合下', col.name in root.children)

    HS.ensure_group('侧发')
    HS.ensure_group('后发')
    names = HS.group_names()
    P(f'分组列表（短名）: {names}')
    check('group_names 返回短名', names == sorted(['前发', '侧发', '后发']), str(names))

    # 删除分组不删对象
    c1 = make_curve('hair.test')
    HS.move_object_to_group(c1, '前发')
    check('曲线已移入前发', HS.group_of_object(c1) == '前发',
          str(HS.group_of_object(c1)))
    HS.remove_group('前发')
    check('删组后曲线还在', bpy.data.objects.get('hair.test') is not None)
    check('删组后曲线回到根集合', 'hair.test' in bpy.data.objects
          and bpy.data.collections[HS.ROOT_NAME].objects.get('hair.test') is not None)
    check('删组后残留标记已清', c1.get(HS.GROUP_OF) is None,
          str(c1.get(HS.GROUP_OF)))

    # ============ 3) 单分组
    HS.ensure_group('A组')
    HS.ensure_group('B组')
    c2 = make_curve('hair.multi')
    HS.move_object_to_group(c2, 'A组')
    HS.move_object_to_group(c2, 'B组')
    groups_of = [c.get(HS.GROUP_TAG) for c in c2.users_collection if c.get(HS.GROUP_TAG)]
    P(f'对象所属分组（短名）: {groups_of}')
    check('单分组：只在一个组里', len(groups_of) == 1 and groups_of[0] == 'B组',
          str(groups_of))

    # ============ 4) 迁移（曲线+轮廓+网格）
    HS.ensure_group('后发')
    c3 = make_curve('hair.mig')
    prof = make_profile('prof.mig')
    mesh = make_mesh('hair.mig_mesh', 'hair.mig')
    # 模拟曲线用这个轮廓（用 C&T 修改器）
    import os as _os
    path = _os.path.join(bpy.utils.system_resource('DATAFILES'),
                         'assets', 'nodes', 'geometry_nodes_essentials.blend')
    nm = None
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        ns = [n for n in src.node_groups if 'Curve to Tube' in n]
        if ns:
            nm = ns[0]
            dst.node_groups = [nm]
    ng = bpy.data.node_groups.get(nm)
    if ng:
        m = c3.modifiers.new('Curve to Tube', 'NODES')
        m.node_group = ng
        m.properties.inputs.Socket_4.value = 'Custom'
        m.properties.inputs.Socket_26.value = 'Object'
        m.properties.inputs.Socket_3.value = prof

    bpy.ops.object.select_all(action='DESELECT')
    c3.select_set(True)
    bpy.context.view_layer.objects.active = c3
    res = bpy.ops.curve_hair.move_to_group('EXEC_DEFAULT', group='后发')
    check('迁移算子 FINISHED', res == {'FINISHED'}, str(res))

    check('迁移：曲线进分组', HS.group_of_object(c3) == '后发',
          str(HS.group_of_object(c3)))
    check('迁移：曲线类型标记', HS.object_type(c3) == HS.T_CURVE,
          str(HS.object_type(c3)))
    pc = HS.profiles_collection()
    check('迁移：轮廓进轮廓集合', pc is not None and prof.name in pc.objects)
    check('迁移：轮廓类型标记', HS.object_type(prof) == HS.T_PROFILE)
    check('迁移：网格进同一分组', HS.group_of_object(mesh) == '后发',
          str(HS.group_of_object(mesh)))
    check('迁移：网格类型标记', HS.object_type(mesh) == HS.T_MESH)

    # ============ 5) 显示控制（v0.57.0 默认模式 MESH）
    HS.apply_view_mode('CURVE')      # 先切到能看见曲线的模式
    HS.set_group_visible('后发', False)
    check('隐藏组：曲线 hide_viewport',
          c3.hide_viewport is True)
    check('隐藏组：曲线 hide_render（HairMesh 漏的）',
          c3.hide_render is True)
    check('隐藏组：网格也隐藏',
          mesh.hide_viewport is True and mesh.hide_render is True)
    check('隐藏组：轮廓本来就不显示',
          prof.hide_viewport is True and prof.hide_render is True)

    HS.set_group_visible('后发', True)
    check('显示组：曲线恢复可见',
          c3.hide_viewport is False and c3.hide_render is False)

    # 轮廓集合永远不显示
    HS.apply_view_mode('CURVE')
    check('视图模式 CURVE：轮廓仍隐藏', prof.hide_viewport is True)

    # ============ 6) 视图模式
    HS.apply_view_mode('MESH')
    check('只看网格：曲线隐藏', c3.hide_viewport is True)
    check('只看网格：网格可见', mesh.hide_viewport is False)
    check('只看网格：轮廓隐藏', prof.hide_viewport is True)

    HS.apply_view_mode('CURVE')
    check('只看曲线：曲线可见', c3.hide_viewport is False)
    # mesh 带 hc_baked_from → 是烘焙网格，只看曲线时应隐藏
    check('只看曲线：烘焙网格隐藏', mesh.hide_viewport is True,
          f'is_standalone={HS.is_standalone_mesh(mesh)}')

    HS.apply_view_mode('HIDEALL')
    check('全部隐藏：曲线不可见', c3.hide_viewport is True)
    check('全部隐藏：网格不可见', mesh.hide_viewport is True)

    # ============ 7) 改名
    HS.ensure_group('待改名')
    HS.move_object_to_group(c3, '待改名')
    op = bpy.ops.curve_hair.group_rename('EXEC_DEFAULT',
                                         group='待改名', name='新名字')
    col2 = HS.get_group('新名字')
    check('改名成功', col2 is not None, str(HS.group_names()))
    check('改名后集合真名带前缀', col2.name == 'HC_新名字',
          col2.name if col2 else '')
    check('改名后对象标记跟着改',
          c3.get(HS.GROUP_OF) == '新名字', str(c3.get(HS.GROUP_OF)))

    # ============ 8) 前缀隔离：绝不动用户的同名集合
    user_col = bpy.data.collections.new('用户的前发')
    sc.collection.children.link(user_col)
    g = HS.ensure_group('用户的前发')
    check('不占用用户同名集合', g != user_col, f'{g.name} vs {user_col.name}')
    check('插件集合带前缀', g.name == 'HC_用户的前发', g.name)
    check('用户集合没被标记', not user_col.get(HS.GROUP_TAG))
    check('用户集合仍在原位置', '用户的前发' in sc.collection.children)
    check('用户集合内容不受影响', len(user_col.objects) == 0)

    # ============ 9) 不把已存在的集合从用户父集合里搬走
    sub = bpy.data.collections.new('HC_侧发_已存在')
    user_col.children.link(sub)
    g2 = HS.ensure_group('侧发_已存在')
    check('撞名时编号避让', g2.name != 'HC_侧发_已存在', g2.name)
    check('用户的集合没被搬走', 'HC_侧发_已存在' in user_col.children)
    check('> 新集合在根下', g2.name in HS.root_collection().children, g2.name)
    check('短名标记正确', g2.get(HS.GROUP_TAG) == '侧发_已存在',
          str(g2.get(HS.GROUP_TAG)))
    bpy.data.collections.remove(sub)

    # ============ 10) 视图模式也管不在分组里的对象
    loose = make_curve('hair.loose')
    HS.tag_object(loose, HS.T_CURVE)
    check('散落曲线不属于任何分组', HS.group_of_object(loose) is None)
    # v0.53.1：散落对象（不在分组里）不受视图模式影响
    HS.apply_view_mode('MESH')
    check('散落曲线不受 MESH 模式影响', loose.hide_viewport is False,
          str(loose.hide_viewport))
    HS.apply_view_mode('CURVE')
    check('散落曲线不受 CURVE 模式影响', loose.hide_viewport is False,
          str(loose.hide_viewport))

    # ============ 11) 隐藏的组不被视图模式强制显示
    HS.ensure_group('隐藏测试')
    hc = make_curve('hair.hidden')
    HS.move_object_to_group(hc, '隐藏测试')
    HS.tag_object(hc, HS.T_CURVE, '隐藏测试')
    HS.set_group_visible('隐藏测试', False)
    check('组已隐藏', hc.hide_viewport is True)
    # v0.59.0：视图模式改为强制 —— 会把组眼睛一并打开再按类型显隐
    HS.apply_view_mode('CURVE')
    check('强制模式会打开组眼睛', HS.group_visible('隐藏测试') is True,
          str(HS.group_visible('隐藏测试')))
    check('曲线在只看曲线下显示', hc.hide_viewport is False,
          str(hc.hide_viewport))

    # ============ 12) 网格独立收纳（有些发型用网格做的，没有源曲线）
    HS.ensure_group('网格组')
    standalone = make_mesh('hair.standalone', '不存在的曲线')
    del standalone['hc_baked_from']      # 没有源曲线
    check('网格不属于任何分组', HS.group_of_object(standalone) is None)

    bpy.ops.object.select_all(action='DESELECT')
    standalone.select_set(True)
    bpy.context.view_layer.objects.active = standalone
    res = bpy.ops.curve_hair.move_to_group('EXEC_DEFAULT', group='网格组')
    check('网格收纳 FINISHED', res == {'FINISHED'}, str(res))
    check('网格进分组', HS.group_of_object(standalone) == '网格组',
          str(HS.group_of_object(standalone)))
    check('网格类型标记', HS.object_type(standalone) == HS.T_MESH,
          str(HS.object_type(standalone)))

    # ============ 13) 曲线 + 网格混合收纳
    HS.ensure_group('混合组')
    c5 = make_curve('hair.mix')
    m5 = make_mesh('hair.mix_extra', '不存在的')
    del m5['hc_baked_from']
    bpy.ops.object.select_all(action='DESELECT')
    c5.select_set(True)
    m5.select_set(True)
    bpy.context.view_layer.objects.active = c5
    res = bpy.ops.curve_hair.move_to_group('EXEC_DEFAULT', group='混合组')
    check('混合收纳 FINISHED', res == {'FINISHED'}, str(res))
    check('曲线进分组', HS.group_of_object(c5) == '混合组')
    check('网格也进同一个组', HS.group_of_object(m5) == '混合组',
          str(HS.group_of_object(m5)))

    # ============ 14) 轮廓不会被误收纳进分组
    prof2 = make_profile('prof.keep')
    prof2['hc_profile'] = 1
    HS.move_object_to_profiles(prof2)
    bpy.ops.object.select_all(action='DESELECT')
    prof2.select_set(True)
    bpy.context.view_layer.objects.active = prof2
    before = HS.migratable_objects(bpy.context)
    check('轮廓不在可收纳列表里', prof2 not in before,
          f'{len(before)} 个可收纳')
    res = bpy.ops.curve_hair.move_to_group('EXEC_DEFAULT', group='混合组')
    check('只选轮廓时收纳被拒绝', res == {'CANCELLED'}, str(res))

    # ============ 15) 收纳时解绑原集合 + 网格回退匹配
    HS.ensure_group('收纳组')
    user_col = bpy.data.collections.new('用户的集合')
    sc.collection.children.link(user_col)

    c6 = make_curve('hair.nest')
    user_col.objects.link(c6)          # 故意放在用户的集合里
    prof6 = make_profile('prof.nest')
    user_col.objects.link(prof6)
    # 用命名约定建网格（不写 hc_baked_from，测回退匹配）
    mesh6 = bpy.data.meshes.new('hair.nest_mesh')
    mesh6.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                      [(0, 1), (1, 2), (2, 0)], [])
    mesh6.update()
    m6 = bpy.data.objects.new('hair.nest_mesh', mesh6)
    user_col.objects.link(m6)

    # 给曲线挂倒角轮廓
    c6.data.bevel_mode = 'OBJECT'
    c6.data.bevel_object = prof6

    P(f'收纳前: 曲线在 {[x.name for x in c6.users_collection]}')
    r = HS.migrate_object(c6, '收纳组')
    P(f'收纳结果: {r}')
    P(f'收纳后: 曲线在 {[x.name for x in c6.users_collection]}')

    check('曲线移进分组', HS.group_of_object(c6) == '收纳组',
          str(HS.group_of_object(c6)))
    check('曲线已解绑用户集合',
          '用户的集合' not in [x.name for x in c6.users_collection],
          str([x.name for x in c6.users_collection]))
    check('轮廓移进轮廓集合',
          HS.profiles_collection() is not None
          and prof6.name in HS.profiles_collection().objects)
    check('轮廓已解绑用户集合',
          '用户的集合' not in [x.name for x in prof6.users_collection],
          str([x.name for x in prof6.users_collection]))
    check('网格按名字回退匹配到', r and r.get('mesh') is True, str(r))
    check('网格移进同一分组', HS.group_of_object(m6) == '收纳组',
          str(HS.group_of_object(m6)))
    check('网格已解绑用户集合',
          '用户的集合' not in [x.name for x in m6.users_collection],
          str([x.name for x in m6.users_collection]))

    # ============ 16) 组行收纳图标（move_to_group）也要连带轮廓和网格
    HS.ensure_group('组行收纳')
    c7 = make_curve('hair.grouprow')
    prof7 = make_profile('prof.grouprow')
    c7.data.bevel_mode = 'OBJECT'
    c7.data.bevel_object = prof7
    # 造一个带 hc_baked_from 的网格
    me7 = bpy.data.meshes.new('hair.grouprow_mesh')
    me7.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                    [(0, 1), (1, 2), (2, 0)], [])
    me7.update()
    m7 = bpy.data.objects.new('hair.grouprow_mesh', me7)
    sc.collection.objects.link(m7)
    m7['hc_baked_from'] = 'hair.grouprow'

    # 放在散落的用户集合里
    loose = bpy.data.collections.new('散落集合')
    sc.collection.children.link(loose)
    for o in (c7, prof7, m7):
        for cc in list(o.users_collection):
            cc.objects.unlink(o)
        loose.objects.link(o)

    # 模拟：选中曲线 → 点组行收纳图标（走 move_to_group）
    bpy.ops.object.select_all(action='DESELECT')
    c7.select_set(True)
    bpy.context.view_layer.objects.active = c7
    res_m = bpy.ops.curve_hair.move_to_group('EXEC_DEFAULT',
                                             group='组行收纳')
    P(f'组行收纳: {res_m}')
    check('组行收纳 FINISHED', res_m == {'FINISHED'}, str(res_m))
    check('曲线进分组', [x.name for x in c7.users_collection] == ['HC_组行收纳'],
          str([x.name for x in c7.users_collection]))
    check('轮廓进轮廓集合',
          [x.name for x in prof7.users_collection] == ['HC 轮廓'],
          str([x.name for x in prof7.users_collection]))
    check('网格进同一分组',
          [x.name for x in m7.users_collection] == ['HC_组行收纳'],
          str([x.name for x in m7.users_collection]))
    check('三者都从散落集合移出',
          all('散落集合' not in [x.name for x in o.users_collection]
              for o in (c7, prof7, m7)),
          str([[x.name for x in o.users_collection] for o in (c7, prof7, m7)]))

    # ============ 17) 临时隐藏（H 键）的网格，只看网格时要能显示
    # 先把视图模式复位到能看到网格的模式（v0.57.0 默认 MESH）
    HS.apply_view_mode('MESH')
    HS.ensure_group('隐藏测试组')
    c8 = make_curve('hair.hid')
    me8 = bpy.data.meshes.new('hair.hid_mesh')
    me8.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                    [(0, 1), (1, 2), (2, 0)], [])
    me8.update()
    m8 = bpy.data.objects.new('hair.hid_mesh', me8)
    sc.collection.objects.link(m8)
    m8['hc_baked_from'] = 'hair.hid'

    HS.migrate_object(c8, '隐藏测试组')
    check('网格已收纳', HS.group_of_object(m8) == '隐藏测试组',
          str(HS.group_of_object(m8)))

    # 模拟用户在大纲里按 H 临时隐藏网格
    m8.hide_set(True)
    check('网格处于临时隐藏', m8.hide_get() is True)
    check('hide_viewport 仍是 False', m8.hide_viewport is False)

    # v0.56.0：用户按 H 会被捕获并入插件开关（hc_obj_hidden）
    HS.capture_user_hide()
    check('H 已被捕获为插件不显示标记',
          bool(m8.get(HS.OBJ_HIDDEN, False)) is True,
          str(m8.get(HS.OBJ_HIDDEN)))
    HS.apply_view_mode('MESH')
    P(f'只看网格后: hide_viewport={m8.hide_viewport} '
      f'hide_get={m8.hide_get()} visible_get={m8.visible_get()}')
    # v0.59.0：视图模式改为强制 —— H 标记被清掉，网格重新显示
    check('强制视图模式清掉 H 标记并显示', m8.visible_get() is True,
          f'visible={m8.visible_get()} hc_obj_hidden={m8.get(HS.OBJ_HIDDEN)}')
    check('曲线已隐藏', c8.hide_viewport is True)

    # 用例想显示它：点大纲眼睛（等价 Alt+H）→ 开关打开，恢复可见
    HS.set_object_hidden(m8, False)
    HS.apply_view_mode('MESH')
    check('显式打开后网格可见', m8.visible_get() is True,
          f'visible={m8.visible_get()} hide_get={m8.hide_get()}')

    # v0.59.0：视图模式强制，不再看个体开关
    HS.apply_view_mode('MESH')
    check('切到只看网格后网格可见', m8.visible_get() is True)

    # ============ 18) 没有 hc_type 标记的老对象也能被视图模式处理
    old_mesh = bpy.data.objects.new('old_untagged_mesh',
                                    bpy.data.meshes.new('old_untagged_mesh'))
    sc.collection.objects.link(old_mesh)
    check('老网格没有 hc_type', old_mesh.get(HS.TYPE_TAG) is None)
    check('object_type 按类型回退为 mesh',
          HS.object_type(old_mesh) == HS.T_MESH,
          str(HS.object_type(old_mesh)))
    # v0.53.1：不在分组里的对象【不受】视图模式影响（只处理插件管理的）
    HS.apply_view_mode('MESH')
    check('不在分组的老网格不受只看网格影响',
          old_mesh.hide_viewport is False, str(old_mesh.hide_viewport))
    HS.apply_view_mode('CURVE')
    check('不在分组的老网格不受只看曲线影响（不隐藏）',
          old_mesh.hide_viewport is False, str(old_mesh.hide_viewport))

    # ============ 19) 视图模式绝不能碰用户自己的网格/曲线
    # 造用户自己的模型（在插件分组之外）
    user_mesh = bpy.data.objects.new('user_body',
                                     bpy.data.meshes.new('user_body'))
    sc.collection.objects.link(user_mesh)
    user_curve_c = bpy.data.curves.new('user_curve', 'CURVE')
    user_curve_c.dimensions = '3D'
    _sp = user_curve_c.splines.new('POLY')
    _sp.points.add(1)
    user_curve = bpy.data.objects.new('user_curve', user_curve_c)
    sc.collection.objects.link(user_curve)
    P(f'用户的网格 {user_mesh.name}: 分组={HS.group_of_object(user_mesh)}')
    P(f'用户的曲线 {user_curve.name}: 分组={HS.group_of_object(user_curve)}')

    HS.ensure_group('插件组')
    pc9 = make_curve('plugin.curve')
    pm9 = bpy.data.meshes.new('plugin.mesh')
    pm9.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                    [(0, 1), (1, 2), (2, 0)], [])
    pm9.update()
    pmesh = bpy.data.objects.new('plugin.mesh', pm9)
    sc.collection.objects.link(pmesh)
    HS.move_object_to_group(pc9, '插件组')
    HS.move_object_to_group(pmesh, '插件组')
    HS.tag_object(pc9, HS.T_CURVE, '插件组')
    HS.tag_object(pmesh, HS.T_MESH, '插件组')

    # 只看网格
    HS.apply_view_mode('MESH')
    P(f'只看网格后:')
    P(f'  插件网格 visible={pmesh.hide_viewport is False}')
    P(f'  插件曲线 hidden={pc9.hide_viewport is True}')
    P(f'  用户网格 hide_viewport={user_mesh.hide_viewport} '
      f'hide_get={user_mesh.hide_get()}')
    P(f'  用户曲线 hide_viewport={user_curve.hide_viewport}')

    check('插件网格显示', pmesh.hide_viewport is False)
    check('插件曲线隐藏', pc9.hide_viewport is True)
    check('用户网格不受影响', user_mesh.hide_viewport is False
          and user_mesh.hide_get() is False,
          f'hide_viewport={user_mesh.hide_viewport} hide_get={user_mesh.hide_get()}')
    check('用户曲线不受影响', user_curve.hide_viewport is False,
          str(user_curve.hide_viewport))

    # 只看曲线（pmesh 无 hc_baked_from → 独立网格，两种模式都显示）
    HS.apply_view_mode('CURVE')
    check('只看曲线：插件曲线显示', pc9.hide_viewport is False)
    check('只看曲线：独立网格也显示', pmesh.hide_viewport is False,
          f'standalone={HS.is_standalone_mesh(pmesh)}')
    check('只看曲线：用户网格仍不受影响',
          user_mesh.hide_viewport is False and user_mesh.hide_get() is False)
    check('只看曲线：用户曲线仍不受影响',
          user_curve.hide_viewport is False)
    # 全部隐藏：两者都不可见
    HS.apply_view_mode('HIDEALL')
    check('全部隐藏：曲线和网格都不可见',
          pmesh.hide_viewport is True and pc9.hide_viewport is True)
    check('全部：用户对象仍不受影响',
          user_mesh.hide_viewport is False and user_curve.hide_viewport is False)

    # ============ 20) 新收纳的对象要跟随分组显隐 + 视图模式
    HS.ensure_group('同步测试组')

    def _mk_curve(nm):
        cc = bpy.data.curves.new(nm, 'CURVE')
        cc.dimensions = '3D'
        ss = cc.splines.new('POLY')
        ss.points.add(1)
        for i in range(2):
            ss.points[i].co = (0.3, 0, i * 0.5, 1)
        oo = bpy.data.objects.new(nm, cc)
        sc.collection.objects.link(oo)
        return oo

    def _mk_mesh(nm):
        mm = bpy.data.meshes.new(nm)
        mm.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                       [(0, 1), (1, 2), (2, 0)], [])
        mm.update()
        oo = bpy.data.objects.new(nm, mm)
        sc.collection.objects.link(oo)
        return oo

    # ---- a) 分组隐藏时收纳 → 新对象应立刻隐藏
    HS.set_group_visible('同步测试组', False)
    HS.apply_view_mode('MESH')
    ca = _mk_curve('sync.a')
    HS.move_object_to_group(ca, '同步测试组')
    P(f'\n[a] 分组隐藏时收纳: hide={ca.hide_viewport} hide_get={ca.hide_get()}')
    check('隐藏分组里收纳的曲线立刻隐藏',
          ca.hide_viewport is True or ca.hide_get() is True,
          f'hide_viewport={ca.hide_viewport} hide_get={ca.hide_get()}')
    HS.set_group_visible('同步测试组', True)

    # ---- b) 只看网格模式时收纳曲线 → 曲线应隐藏
    HS.apply_view_mode('MESH')
    cb = _mk_curve('sync.b')
    HS.move_object_to_group(cb, '同步测试组')
    check('只看网格模式下收纳的曲线立刻隐藏', cb.hide_viewport is True,
          str(cb.hide_viewport))

    # ---- c) 只看网格模式时收纳网格 → 网格应显示
    mb = _mk_mesh('sync.b_mesh')
    HS.move_object_to_group(mb, '同步测试组')
    check('只看网格模式下收纳的网格立刻显示', mb.hide_viewport is False,
          str(mb.hide_viewport))

    # ---- d) 只看曲线模式时收纳【烘焙网格】→ 应隐藏
    HS.apply_view_mode('CURVE')
    md = _mk_mesh('sync.d_mesh')
    md['hc_baked_from'] = 'sync.d_src'      # 标记为烘焙网格
    HS.move_object_to_group(md, '同步测试组')
    check('只看曲线模式下收纳的烘焙网格立刻隐藏', md.hide_viewport is True,
          str(md.hide_viewport))

    # ---- d2) 独立网格（饰品）在只看曲线时也显示
    md2 = _mk_mesh('sync.d2_standalone')
    HS.move_object_to_group(md2, '同步测试组')
    check('独立网格在只看曲线时也显示', md2.hide_viewport is False,
          f'standalone={HS.is_standalone_mesh(md2)} '
          f'hide={md2.hide_viewport}')

    # ---- e) 分组可见 + 曲线模式 → 收纳后应显示
    HS.apply_view_mode('CURVE')
    ce = _mk_curve('sync.e')
    HS.move_object_to_group(ce, '同步测试组')
    check('全部模式下收纳的曲线立刻显示', ce.hide_viewport is False,
          str(ce.hide_viewport))

    # ---- f) 已收纳的对象被用户 H 后，切模式也不该被点亮（以用户为准）
    cf = _mk_curve('sync.f')
    HS.move_object_to_group(cf, '同步测试组')
    cf.hide_set(True)               # 收纳后用户按 H
    HS.capture_user_hide()
    check('H 过的对象收纳后仍不显示（以用户为准）',
          bool(cf.get(HS.OBJ_HIDDEN, False)) is True,
          f'hc_obj_hidden={cf.get(HS.OBJ_HIDDEN)} '
          f'hide_viewport={cf.hide_viewport}')
    # v0.59.0：强制语义下 H 标记被清，对象按类型重新显示
    HS.apply_view_mode('CURVE')
    check('强制视图模式清掉 H 标记', cf.get(HS.OBJ_HIDDEN) is None,
          str(cf.get(HS.OBJ_HIDDEN)))
    check('曲线在只看曲线下显示', cf.visible_get() is True,
          f'visible={cf.visible_get()}')
    # 显式打开后应当真的可见
    HS.set_object_hidden(cf, False)
    check('显式打开后可见',
          cf.hide_get() is False and cf.hide_viewport is False,
          f'hide_get={cf.hide_get()} hide_viewport={cf.hide_viewport}')

    # ---- g) migrate_object（曲线带轮廓/网格）也同步
    HS.apply_view_mode('MESH')
    cg = _mk_curve('sync.g')
    prof_g = make_profile('sync.g_prof')
    cg.data.bevel_mode = 'OBJECT'
    cg.data.bevel_object = prof_g
    mg = _mk_mesh('sync.g_mesh')
    mg['hc_baked_from'] = 'sync.g'
    HS.migrate_object(cg, '同步测试组')
    check('migrate：曲线在只看网格时隐藏', cg.hide_viewport is True,
          str(cg.hide_viewport))
    check('migrate：网格在只看网格时显示', mg.hide_viewport is False,
          str(mg.hide_viewport))
    check('migrate：轮廓始终隐藏',
          prof_g.hide_viewport is True and HS.is_hidden(prof_g) is True,
          f'hide_viewport={prof_g.hide_viewport} is_hidden={HS.is_hidden(prof_g)} '
          f'hide_get={prof_g.hide_get()}（hide_get 归用户，插件不写）')

    # ============ 21) 视图层与开关状态一致性（v0.55.0）
    P('\n=== 21) 视图层 ⇄ 开关状态一致性')
    HS.ensure_group('一致组')

    def _mk(nm, kind):
        if kind == 'MESH':
            mm = bpy.data.meshes.new(nm)
            mm.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                           [(0, 1), (1, 2), (2, 0)], [])
            mm.update()
            oo = bpy.data.objects.new(nm, mm)
        else:
            cc = bpy.data.curves.new(nm, 'CURVE')
            cc.dimensions = '3D'
            ss = cc.splines.new('POLY')
            ss.points.add(1)
            for i in range(2):
                ss.points[i].co = (0.5, 0, i * 0.4, 1)
            oo = bpy.data.objects.new(nm, cc)
        sc.collection.objects.link(oo)
        HS.move_object_to_group(oo, '一致组')
        HS.tag_object(oo, HS.T_CURVE if kind == 'CURVE' else HS.T_MESH,
                      '一致组')
        return oo

    kc = _mk('cons.curve', 'CURVE')
    km = _mk('cons.mesh', 'MESH')
    km['hc_baked_from'] = 'cons.curve'   # 标为烘焙网格，才受类型模式限制

    # a) 每个模式切换后，所有对象实际显隐 == desired_visible
    for mode in ('MESH', 'CURVE', 'HIDEALL', 'MESH'):
        HS.apply_view_mode(mode)
        bad = HS.check_consistency()
        check(f'[{mode}] 一致性自检为空', not bad, str(bad))

    # b) 组眼睛打开时，视图模式仍然生效（关键回归：以前开组眼睛会点亮所有类型）
    HS.apply_view_mode('MESH')
    HS.set_group_visible('一致组', False)
    HS.set_group_visible('一致组', True)
    check('开组眼睛后曲线仍隐藏（尊重只看网格）',
          HS.is_hidden(kc) is True and HS.desired_visible(kc, '一致组') is False,
          f'hidden={HS.is_hidden(kc)} desired={HS.desired_visible(kc, "一致组")}')
    check('开组眼睛后网格可见',
          HS.is_hidden(km) is False, str(HS.is_hidden(km)))
    check('开组眼睛后一致性自检为空', not HS.check_consistency(),
          str(HS.check_consistency()))

    # c) 反向：只看曲线 → 网格隐藏、曲线显示（强制按类型）
    HS.apply_view_mode('CURVE')
    check('只看曲线：网格隐藏、曲线显示',
          HS.is_hidden(km) is True and HS.is_hidden(kc) is False,
          f'mesh_hidden={HS.is_hidden(km)} curve_hidden={HS.is_hidden(kc)}')

    # d) v0.59.0：隐藏组在强制视图模式下会被打开（组眼睛一并打开）
    HS.set_group_visible('一致组', False)
    check('组已隐藏', HS.is_hidden(kc) is True)
    HS.apply_view_mode('MESH')
    check('强制模式打开组眼睛', HS.group_visible('一致组') is True,
          str(HS.group_visible('一致组')))
    check('强制模式下网格显示、曲线隐藏',
          HS.is_hidden(km) is False and HS.is_hidden(kc) is True,
          f'curve_hidden={HS.is_hidden(kc)} mesh_hidden={HS.is_hidden(km)}')
    check('强制后一致性自检为空', not HS.check_consistency(),
          str(HS.check_consistency()))

    # e) 轮廓在任何操作后都不显示
    prof_e = make_profile('cons.profile')
    HS.move_object_to_profiles(prof_e)
    for mode in ('MESH', 'CURVE', 'HIDEALL', 'MESH'):
        HS.apply_view_mode(mode)
        if not HS.is_hidden(prof_e):
            break
    check('轮廓在任何视图模式后都隐藏', HS.is_hidden(prof_e) is True,
          f'hide_viewport={prof_e.hide_viewport} hide_get={prof_e.hide_get()}')

    # f) resync_all() 能把手动搞乱的状态归位
    HS.apply_view_mode('MESH')
    # 模拟绕过规则把曲线强行点亮（三种隐藏状态全清，否则 is_hidden 仍为 True）
    HS._set_visible(kc, True)
    check('手动破坏后状态不一致', bool(HS.check_consistency()),
          str(HS.check_consistency()))
    fixed = HS.resync_all()
    check('resync_all 修正了状态', not HS.check_consistency(),
          f'修正 {fixed} 个 | {HS.check_consistency()}')

    # g) H 键临时隐藏【不算】不一致（那是用户合法操作，不归插件管）
    HS.apply_view_mode('CURVE')
    kc.hide_set(True)             # 只在临时隐藏，hide_viewport 仍是 False
    check('H 键临时隐藏后插件开关仍一致', not HS.check_consistency(),
          str(HS.check_consistency()))
    check('H 键临时隐藏被 is_hidden 看到（大纲该显示隐藏态）',
          HS.is_hidden(kc) is True, str(HS.is_hidden(kc)))
    check('H 键不影响插件开关判定 plugin_visible',
          HS.plugin_visible(kc) is True, str(HS.plugin_visible(kc)))

    # h) H 隐藏的对象点「显示」（对象开关打开）时必须真的出现
    HS.set_object_hidden(kc, False)
    check('对象开关打开后临时隐藏被清掉', HS.is_hidden(kc) is False,
          f'hide_get={kc.hide_get()} hide_viewport={kc.hide_viewport}')

    # i) 对象级眼睛是持久开关，参与 desired_visible，跨视图模式保留
    HS.apply_view_mode('MESH')
    HS.set_object_hidden(km, True)
    check('对象开关关上后不可见', HS.is_hidden(km) is True,
          str(HS.is_hidden(km)))
    check('对象开关关上后自检一致', not HS.check_consistency(),
          str(HS.check_consistency()))
    # v0.59.0：视图模式强制会清掉对象开关
    HS.apply_view_mode('MESH')
    check('强制模式清掉对象眼睛开关', km.get(HS.OBJ_HIDDEN) is None,
          str(km.get(HS.OBJ_HIDDEN)))
    check('强制模式下网格可见', HS.is_hidden(km) is False,
          str(HS.is_hidden(km)))

    # j) Alt+H 不会复活插件隐藏的对象（hide_viewport 仍压着）
    HS.apply_view_mode('MESH')
    check('只看网格：曲线被插件隐藏', HS.plugin_visible(kc) is False,
          str(HS.plugin_visible(kc)))
    kc.hide_set(False)            # 模拟 Alt+H 清掉临时隐藏
    check('Alt+H 后插件隐藏的对象仍隐藏', HS.is_hidden(kc) is True,
          f'hide_viewport={kc.hide_viewport}')
    check('Alt+H 后插件开关仍未变', HS.plugin_visible(kc) is False,
          str(HS.plugin_visible(kc)))

    # ============ 22) 分组折叠：写入端和读取端必须用同一把键（v0.56.1）
    P('\n=== 22) 分组折叠键一致性')
    from curve_hair import hair_outliner as HO

    HS.ensure_group('折叠组')
    col_f = HS.get_group('折叠组')
    short_f = col_f.get(HS.GROUP_TAG) or HS.short_name(col_f)
    check('分组短名不含前缀', short_f == '折叠组',
          f'short={short_f} real={col_f.name}')

    # 默认展开
    check('默认展开', HO.is_expanded(short_f) is True,
          str(HO.is_expanded(short_f)))

    # 折叠
    HO.toggle_expanded(short_f)
    check('折叠后短名查询为折叠', HO.is_expanded(short_f) is False,
          str(HO.is_expanded(short_f)))

    # 关键回归：用集合真名查询（旧 bug 的读取端）不应该是折叠状态的来源；
    # 真正要保证的是 draw_outliner 内部用短名。这里直接验证真名/短名键不同，
    # 并确认短名键确实被写进去了。
    check('折叠状态存在短名键上',
          (HO.EXPAND_PREFIX + '折叠组') in sc.keys(),
          str([k for k in sc.keys() if k.startswith(HO.EXPAND_PREFIX)]))

    # 展开回来
    HO.toggle_expanded(short_f)
    check('再切换回展开', HO.is_expanded(short_f) is True,
          str(HO.is_expanded(short_f)))

    # 重命名分组时折叠状态跟着搬（已有的行为，顺手锁住）
    HO.toggle_expanded(short_f)           # 折叠
    bpy.ops.curve_hair.group_rename('EXEC_DEFAULT', group='折叠组',
                                    name='折叠组2')
    check('重命名后折叠状态跟着搬',
          (HO.EXPAND_PREFIX + '折叠组2') in sc.keys()
          and HO.is_expanded('折叠组2') is False,
          str([k for k in sc.keys() if k.startswith(HO.EXPAND_PREFIX)]))
    check('旧键已清理',
          (HO.EXPAND_PREFIX + '折叠组') not in sc.keys())

    # 删除分组时折叠状态清掉
    bpy.ops.curve_hair.group_remove('EXEC_DEFAULT', group='折叠组2')
    check('删除分组后折叠键已清理',
          (HO.EXPAND_PREFIX + '折叠组2') not in sc.keys(),
          str([k for k in sc.keys() if k.startswith(HO.EXPAND_PREFIX)]))

    # ---- 绘制级验证：折叠后组内对象行真的不画（这一条才能抓住
    #      「写入用短名、读取用真名」那个 bug）
    class _Op:
        def __init__(self, rec, idname, text):
            self.rec, self.idname, self.text = rec, idname, text
        def __setattr__(self, k, v):
            object.__setattr__(self, k, v)

    class _Layout:
        def __init__(self, rec=None):
            self.rec = rec if rec is not None else []
        def row(self, align=False):
            return _Layout(self.rec)
        def column(self, align=False):
            return _Layout(self.rec)
        def box(self):
            return _Layout(self.rec)
        def separator(self):
            pass
        def label(self, text='', icon='NONE'):
            self.rec.append(('label', text))
        def operator(self, idname, text='', icon='NONE', emboss=True,
                    depress=False):
            self.rec.append(('op', idname, text))
            return _Op(self.rec, idname, text)
        def prop(self, *a, **k):
            pass

    class _Ctx:
        def __init__(self, scene):
            self.scene = scene

    HS.ensure_group('折叠绘制组')
    cc22 = bpy.data.curves.new('fold.a', 'CURVE')
    cc22.dimensions = '3D'
    sp22 = cc22.splines.new('POLY')
    sp22.points.add(1)
    for i in range(2):
        sp22.points[i].co = (0.5, 0, i * 0.4, 1)
    ob22 = bpy.data.objects.new('fold.a', cc22)
    sc.collection.objects.link(ob22)
    HS.move_object_to_group(ob22, '折叠绘制组')
    HS.tag_object(ob22, HS.T_CURVE, '折叠绘制组')

    def _texts(rec):
        return [r[1] if r[0] == 'label' else r[2]
                for r in rec if r[0] in ('label', 'op')]

    ctx22 = _Ctx(sc)
    rec_exp = _Layout()
    HO.draw_outliner(rec_exp, ctx22)
    check('展开时绘制了组内对象行',
          any('fold.a' in t for t in _texts(rec_exp.rec)),
          str([t for t in _texts(rec_exp.rec) if 'fold' in t]))

    HO.toggle_expanded('折叠绘制组')
    rec_col = _Layout()
    HO.draw_outliner(rec_col, ctx22)
    check('折叠后不绘制组内对象行',
          not any('fold.a' in t for t in _texts(rec_col.rec)),
          str([t for t in _texts(rec_col.rec) if 'fold' in t]))
    check('折叠后仍然绘制分组行',
          any('折叠绘制组' in t for t in _texts(rec_col.rec)))
    HO.toggle_expanded('折叠绘制组')     # 复原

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
