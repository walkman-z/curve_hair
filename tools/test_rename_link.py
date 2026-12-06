"""v0.63.0 对象改名不破坏关联（UID 方案）。

排查结论：全项目里唯一的「持久名字关联」是 hc_baked_from（网格记住源曲线）。
其余要么用对象指针（倒角/轮廓引用）、要么是 UI 瞬时传参、要么是已废弃的旧系统。

验证：
  1) 烘焙写入 UID，改名后 baked_by 仍成立
  2) 曲线改名后 migrate_object 仍能找到网格
  3) 曲线改名后再烘焙覆盖旧网格，不产生重复
  4) 独立网格判定不受影响
  5) 旧文件（只有名字）能升级成 UID
  6) 两条曲线各自烘焙互不干扰

blender -b --factory-startup -P tools/test_rename_link.py
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_rename_link.txt')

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


def mkcurve(nm, z=0.0):
    import bpy
    cc = bpy.data.curves.new(nm, 'CURVE')
    cc.dimensions = '3D'
    cc.bevel_depth = 0.05
    ss = cc.splines.new('POLY')
    ss.points.add(1)
    for i in range(2):
        ss.points[i].co = (0.5, 0, z + i * 0.4, 1)
    ob = bpy.data.objects.new(nm, cc)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def bake(ob):
    import bpy
    bpy.ops.object.select_all(action='DESELECT')
    ob.hide_viewport = False
    ob.hide_set(False)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    try:
        return bpy.ops.curve_hair.c2t_bake_marked('EXEC_DEFAULT')
    except Exception as e:
        return f'ERR {type(e).__name__}: {e}'


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import hair_sets as HS
    from curve_hair import marks as MK

    sc = bpy.context.scene
    HS.ensure_group('UID组')

    # ============ 1) 烘焙写入 UID
    P('\n=== 1) 烘焙写入 UID')
    c = mkcurve('uid.a')
    HS.migrate_object(c, 'UID组')
    res = bake(c)
    check('烘焙成功', res == {'FINISHED'}, str(res))

    uid = MK.curve_uid(c)
    check('曲线被分配 UID', bool(uid), str(uid))
    P(f'  曲线 uid = {uid}')

    m = bpy.data.objects.get('uid.a_mesh')
    check('网格已生成', m is not None, getattr(m, 'name', None))
    if m is None:
        return
    check('网格记录 UID', m.get(MK.BAKED_FROM) == uid,
          f'{m.get(MK.BAKED_FROM)} vs {uid}')
    check('网格也记录名字（兜底）', m.get(MK.BAKED_FROM_NAME) == 'uid.a',
          str(m.get(MK.BAKED_FROM_NAME)))
    check('baked_by 成立', MK.baked_by(m, c) is True)

    # ============ 2) 曲线改名，关联不断
    P('\n=== 2) 曲线改名')
    c.name = 'uid.a_renamed'
    check('改名后曲线 UID 不变', MK.curve_uid(c) == uid,
          f'{MK.curve_uid(c)} vs {uid}')
    check('改名后 baked_by 仍成立', MK.baked_by(m, c) is True)
    check('改名后网格仍属烘焙网格（非独立网格）',
          HS.is_standalone_mesh(m) is False)

    # ============ 3) 改名后 migrate 仍能带走网格
    P('\n=== 3) 改名后 migrate')
    gcol = HS.get_group('UID组')
    for cc in list(m.users_collection):
        cc.objects.unlink(m)
    sc.collection.objects.link(m)
    r = HS.migrate_object(c, 'UID组')
    check('migrate 报告找到了网格', r and r.get('mesh') is True, str(r))
    check('网格被收回分组', HS.group_of_object(m) == 'UID组',
          str(HS.group_of_object(m)))

    # ============ 4) 改名后再烘焙：覆盖而非新建
    P('\n=== 4) 改名后再烘焙')
    n_before = len(bpy.data.objects)
    res2 = bake(c)
    n_after = len(bpy.data.objects)
    check('二次烘焙成功', res2 == {'FINISHED'}, str(res2))
    check('不产生重复网格对象', n_after == n_before,
          f'{n_before} -> {n_after}')
    same = bpy.data.objects.get('uid.a_renamed_mesh')
    check('新网格按新名字生成', same is not None,
          getattr(same, 'name', None))
    # 旧名字的网格应该被复用（改名了但 UID 相同）
    leftovers = [o for o in bpy.data.objects
                 if o.type == 'MESH' and o.get(MK.BAKED_FROM) == uid]
    check('同一 UID 只对应一个网格', len(leftovers) == 1,
          str([o.name for o in leftovers]))

    # ============ 5) 两条曲线互不干扰
    P('\n=== 5) 两条曲线各自烘焙')
    c2 = mkcurve('uid.b', 1.0)
    HS.migrate_object(c2, 'UID组')
    bake(c2)
    m2 = bpy.data.objects.get('uid.b_mesh')
    check('第二条曲线有独立网格', m2 is not None, getattr(m2, 'name', None))
    uid2 = MK.curve_uid(c2)
    check('两条曲线 UID 不同', uid != uid2, f'{uid} vs {uid2}')
    check('网格 A 不认曲线 B', MK.baked_by(m, c2) is False)
    check('网格 B 不认曲线 A', MK.baked_by(m2, c) is False)

    # ============ 6) 旧文件升级（只有名字，没有 UID）
    P('\n=== 6) 旧文件升级')
    oldc = mkcurve('legacy.curve')
    HS.migrate_object(oldc, 'UID组')
    oldm = bpy.data.objects.get('legacy.curve_mesh')
    if oldm is None:
        me = bpy.data.meshes.new('legacy.curve_mesh')
        me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                       [(0, 1), (1, 2), (2, 0)], [])
        me.update()
        oldm = bpy.data.objects.new('legacy.curve_mesh', me)
        sc.collection.objects.link(oldm)
    # 模拟旧格式：只有名字，没有 UID
    oldm[MK.BAKED_FROM] = 'legacy.curve'
    if MK.BAKED_FROM_NAME in oldm.keys():
        del oldm[MK.BAKED_FROM_NAME]
    # 曲线此时还没有 UID
    if MK.CURVE_UID in oldc.keys():
        del oldc[MK.CURVE_UID]

    check('升级前 baked_from 是名字',
          oldm.get(MK.BAKED_FROM) == 'legacy.curve',
          str(oldm.get(MK.BAKED_FROM)))
    check('升级前能按名字兜底匹配', MK.baked_by(oldm, oldc) is True)

    n_up = MK.migrate_baked_from_names()
    P(f'  升级了 {n_up} 个网格')
    check('升级后 baked_from 变成 UID',
          oldm.get(MK.BAKED_FROM) == MK.curve_uid(oldc),
          f'{oldm.get(MK.BAKED_FROM)} vs {MK.curve_uid(oldc)}')
    check('升级后保留名字字段',
          oldm.get(MK.BAKED_FROM_NAME) == 'legacy.curve',
          str(oldm.get(MK.BAKED_FROM_NAME)))
    check('升级后 baked_by 仍成立', MK.baked_by(oldm, oldc) is True)

    # 升级后改名也应该断不了
    oldc.name = 'legacy.renamed'
    check('升级后改名仍能匹配', MK.baked_by(oldm, oldc) is True)

    # ============ 7) 升级是幂等的
    P('\n=== 7) 升级幂等')
    n2 = MK.migrate_baked_from_names()
    check('再次升级不再改动', n2 == 0, str(n2))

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
