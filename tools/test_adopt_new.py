"""v0.62.0 新对象自动纳管：复制 / 分离两条路径。

blender -b --factory-startup -P tools/test_adopt_new.py
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_adopt_new.txt')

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


def mkcurve(nm, nsplines=2):
    import bpy
    cc = bpy.data.curves.new(nm, 'CURVE')
    cc.dimensions = '3D'
    cc.bevel_depth = 0.05
    for i in range(nsplines):
        ss = cc.splines.new('NURBS')
        ss.points.add(3)
        for j in range(4):
            ss.points[j].co = (0.3 + i * 0.5, 0, j * 0.5, 1)
        ss.use_endpoint_u = True
    ob = bpy.data.objects.new(nm, cc)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def info(ob):
    import bpy
    return {
        'name': ob.name,
        'cols': [c.name for c in ob.users_collection],
        'group_of': ob.get('hc_group_of'),
        'hc_type': ob.get('hc_type'),
        'hide_vp': ob.hide_viewport,
        'hide_render': ob.hide_render,
        'hide_get': ob.hide_get(),
        'visible': ob.visible_get(),
    }


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import hair_sets as HS
    from curve_hair import mesh_tools as MT

    sc = bpy.context.scene
    HS.ensure_group('纳管组')
    HS.prime_known_objects()

    # ============ 1) 复制已有曲线
    P('\n=== 1) 复制曲线对象')
    src = mkcurve('adopt.src', 2)
    HS.migrate_object(src, '纳管组')
    MT.set_subdiv_uniform(2, 2, mode='CURVE')
    HS.apply_view_mode('MESH')      # 曲线被隐藏（模拟真实工作场景）
    HS.prime_known_objects()
    check('源曲线在只看网格下被隐藏', src.hide_viewport is True,
          str(src.hide_viewport))

    bpy.ops.object.select_all(action='DESELECT')
    src.hide_viewport = False       # 复制前得能选中
    src.select_set(True)
    bpy.context.view_layer.objects.active = src
    before = {o.name for o in bpy.data.objects}
    bpy.ops.object.duplicate()
    bpy.context.view_layer.update()
    new_names = {o.name for o in bpy.data.objects} - before
    check('复制产生了新对象', len(new_names) == 1, str(new_names))
    dup = bpy.data.objects[next(iter(new_names))]

    # depsgraph handler 可能已经抢先采纳了，再调一次是幂等的
    adopted = HS.adopt_new_objects()
    P(f'  显式采纳结果: {adopted}')
    check('复制体已被纳入管理（handler 或显式调用）',
          HS._oid(dup) in HS._known_object_ids or dup.name in adopted,
          f'known={HS._oid(dup) in HS._known_object_ids} adopted={adopted}')

    d = info(dup)
    P(f'  复制体状态: {d}')
    check('复制体继承了分组标记', d['group_of'] == '纳管组', str(d['group_of']))
    check('复制体在插件分组集合里', 'HC_纳管组' in d['cols'], str(d['cols']))
    check('复制体类型标记正确', d['hc_type'] == 'CURVE'.lower()
          or d['hc_type'] == 'curve', str(d['hc_type']))
    check('复制体继承了细分修改器', MT.find_subdiv(dup) is not None,
          str(MT.subdiv_info(dup)))

    # v0.62.0：刚采纳的对象【强制可见】，哪怕当前模式不容许它
    # （用户刚复制出来，必须能看见才能操作）
    check('复制体立即可见（不按视图模式隐藏）',
          dup.hide_viewport is False and dup.hide_render is False,
          f'hide_vp={dup.hide_viewport} hide_render={dup.hide_render}')
    check('刚采纳对象带临时可见标记',
          bool(dup.get(HS.JUST_ADOPTED)), str(dup.get(HS.JUST_ADOPTED)))
    check('自检不为刚采纳对象报错', not HS.check_consistency(),
          str(HS.check_consistency()))

    # 切换视图模式后应回归正常规则
    HS.apply_view_mode('CURVE')
    check('切模式后临时标记被清',
          not dup.get(HS.JUST_ADOPTED), str(dup.get(HS.JUST_ADOPTED)))
    check('切模式后复制体按规则显示（曲线模式→可见）',
          dup.hide_viewport is False, str(dup.hide_viewport))
    HS.apply_view_mode('MESH')
    check('MESH 模式下复制体按规则隐藏',
          dup.hide_viewport is True, str(dup.hide_viewport))

    # ============ 2) 分离 spline
    P('\n=== 2) 分离 spline')
    HS.apply_view_mode('CURVE')
    HS.prime_known_objects()
    src2 = mkcurve('adopt.sep', 2)
    HS.migrate_object(src2, '纳管组')
    MT.set_subdiv_uniform(1, 1, mode='CURVE')
    HS.prime_known_objects()

    check('分离前源有 2 条 spline', len(src2.data.splines) == 2,
          str(len(src2.data.splines)))

    bpy.ops.object.select_all(action='DESELECT')
    src2.hide_viewport = False
    src2.hide_set(False)
    src2.select_set(True)
    bpy.context.view_layer.objects.active = src2
    before2 = {o.name for o in bpy.data.objects}
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.curve.select_all(action='DESELECT')
    sp = src2.data.splines[0]
    for pt in sp.points:
        pt.select = True
    sep = bpy.ops.curve.separate()
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.context.view_layer.update()
    new2 = {o.name for o in bpy.data.objects} - before2
    check('分离产生了新对象', len(new2) == 1, str(new2))
    check('分离算子成功', sep == {'FINISHED'}, str(sep))

    sepob = bpy.data.objects[next(iter(new2))]
    adopted2 = HS.adopt_new_objects()
    P(f'  显式采纳结果: {adopted2}')
    check('分离体已被纳入管理',
          HS._oid(sepob) in HS._known_object_ids or sepob.name in adopted2,
          f'known={HS._oid(sepob) in HS._known_object_ids} adopted={adopted2}')

    s2 = info(sepob)
    P(f'  分离体状态: {s2}')
    check('分离体继承了分组标记', s2['group_of'] == '纳管组', str(s2['group_of']))
    check('分离体在插件分组集合里', 'HC_纳管组' in s2['cols'], str(s2['cols']))
    check('分离体只有 1 条 spline', len(sepob.data.splines) == 1)
    check('分离体继承了细分', MT.find_subdiv(sepob) is not None,
          str(MT.subdiv_info(sepob)))

    # 分离后立刻可见（用户要操作它）
    check('分离体立即可见', sepob.visible_get() is True,
          f'visible={sepob.visible_get()} hide_vp={sepob.hide_viewport} '
          f'hide_render={sepob.hide_render}')

    # ============ 3) 不误伤：用户对象不被采纳
    P('\n=== 3) 不误碰用户对象')
    usr = mkcurve('user.curve', 1)
    HS.prime_known_objects()
    HS.adopt_new_objects()
    check('用户的曲线不被采纳', usr.get('hc_group_of') is None,
          str(usr.get('hc_group_of')))
    check('用户对象不在插件集合里',
          'HC_纳管组' not in [c.name for c in usr.users_collection],
          str([c.name for c in usr.users_collection]))

    # ============ 4) 新对象补标记（模拟标记丢失）
    P('\n=== 4) 标记补全')
    lost = mkcurve('adopt.lost', 1)
    gcol = HS.get_group('纳管组')
    gcol.objects.link(lost)
    # 故意不写 hc_type / hc_group_of
    # 注意：prime 之前不能让它被 handler 抢走，直接手动采纳
    HS.adopt_new_objects()
    check('补全了 hc_type', lost.get('hc_type') == 'curve',
          str(lost.get('hc_type')))
    check('补全了 hc_group_of', lost.get('hc_group_of') == '纳管组',
          str(lost.get('hc_group_of')))

    # ============ 5) 采纳是幂等的
    P('\n=== 5) 幂等')
    n1 = len(HS.adopt_new_objects())
    n2 = len(HS.adopt_new_objects())
    check('第二次采纳无新对象', n1 == 0 and n2 == 0, f'{n1}, {n2}')

    # ============ 6) v0.62.1 review 回归：改名 / 换文件 / 同名重建
    P('--- review 回归')

    # 6a) 改名不能被当成新对象（用名字做键时的 bug）
    P('')
    rn = mkcurve('adopt.rename', 1)
    HS.migrate_object(rn, '纳管组')
    HS.apply_view_mode('MESH')
    HS.prime_known_objects()
    check('改名前置为隐藏', rn.hide_viewport is True, str(rn.hide_viewport))
    rn.name = 'adopt.renamed'
    HS.adopt_new_objects()
    check('改名不会被当成新对象（不被强制显示）',
          rn.hide_viewport is True and not rn.get(HS.JUST_ADOPTED),
          f'hide_vp={rn.hide_viewport} just={rn.get(HS.JUST_ADOPTED)}')

    # 6b) 删除后同名重建要能被采纳（指针键能区分不同对象）
    P('')
    old = mkcurve('adopt.samename', 1)
    HS.migrate_object(old, '纳管组')
    HS.prime_known_objects()
    old_pid = HS._oid(old)
    HS.apply_view_mode('MESH')
    old.hide_viewport = True
    bpy.data.objects.remove(old, do_unlink=True)
    # 同名重建，但【不走】move_object_to_group（直接进组集合，模拟外部创建）
    reborn = mkcurve('adopt.samename', 1)
    gcol = HS.get_group('纳管组')
    for cc in list(reborn.users_collection):
        cc.objects.unlink(reborn)
    gcol.objects.link(reborn)
    reborn['hc_type'] = 'curve'
    reborn['hc_group_of'] = '纳管组'
    reborn.hide_viewport = True
    check('重建对象指针与旧对象不同', HS._oid(reborn) != old_pid,
          f'{old_pid} vs {HS._oid(reborn)}')
    adopted6 = HS.adopt_new_objects()
    check('同名重建能被采纳', reborn.name in adopted6, str(adopted6))
    check('同名重建被强制可见', reborn.hide_viewport is False,
          str(reborn.hide_viewport))

    # 6c) 换文件后不应把已有对象全点亮（load_post 重建名单）
    P('')
    HS.apply_view_mode('MESH')
    existing = [o for o in HS._all_plugin_objects()]
    check('换文件前有插件对象', len(existing) > 0, str(len(existing)))
    # 模拟 load_post：重新 prime（这才是正确行为）
    HS.prime_known_objects()
    # 把某些对象设为隐藏，模拟文件里保存的状态
    for o in existing:
        o.hide_viewport = True
    adopted_load = HS.adopt_new_objects()
    check('prime 后既有对象不会被当成新建', not adopted_load, str(adopted_load))
    still_hidden = all(o.hide_viewport for o in existing
                       if o in HS._all_plugin_objects())
    check('既有对象的隐藏状态未被改动', still_hidden)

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
