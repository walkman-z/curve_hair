"""v0.64.0 初始化样条：创建结果要与 hibiki.blend 的实际用例一致。

blender -b --factory-startup -P tools/test_hair_init.py
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_hair_init.txt')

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
    from curve_hair import hair_init as HI
    from curve_hair import marks as MK

    sc = bpy.context.scene

    # ============ 1) 基本创建
    P('\n=== 1) 创建一个初始化样条')
    res = bpy.ops.curve_hair.create_initial_hair('EXEC_DEFAULT')
    check('算子 FINISHED', res == {'FINISHED'}, str(res))

    hair = bpy.context.view_layer.objects.active
    check('创建后曲线是活动对象', hair is not None and hair.type == 'CURVE',
          getattr(hair, 'name', None))
    if hair is None:
        return
    P(f'  曲线: {hair.name}')

    # ============ 2) 命名
    P('\n=== 2) 命名')
    check('曲线名 hair_001', hair.name == 'hair_001', hair.name)
    profs = [o for o in bpy.data.objects
             if o.type == 'CURVE' and o.get(HS.TYPE_TAG) == HS.T_PROFILE]
    check('创建了 1 个轮廓', len(profs) == 1, str([p.name for p in profs]))
    prof = profs[0] if profs else None
    if prof:
        check('轮廓名 profile_001', prof.name == 'profile_001', prof.name)

    # ============ 3) 集合归属（按用户选择）
    P('\n=== 3) 集合归属')
    cols = [c.name for c in hair.users_collection]
    check('曲线在角色根集合', cols == [HS.ROOT_COLL_NAME], str(cols))
    if prof:
        pcols = [c.name for c in prof.users_collection]
        check('轮廓在 HC 轮廓集合', pcols == ['HC 轮廓'], str(pcols))

    # ============ 4) 曲线数据与 hibiki 一致
    P('\n=== 4) 曲线数据')
    cu = hair.data
    check('dimensions=3D', cu.dimensions == '3D', cu.dimensions)
    check('resolution_u=12', cu.resolution_u == 12, str(cu.resolution_u))
    check('render_resolution_u=0', cu.render_resolution_u == 0,
          str(cu.render_resolution_u))
    check('use_path=True', cu.use_path is True)
    check('twist_mode=MINIMUM', cu.twist_mode == 'MINIMUM', cu.twist_mode)
    check('只有一条样条', len(cu.splines) == 1, str(len(cu.splines)))

    sp = cu.splines[0]
    check('样条类型 NURBS', sp.type == 'NURBS', sp.type)
    check('4 个控制点', len(sp.points) == 4, str(len(sp.points)))
    check('order_u=4', sp.order_u == 4, str(sp.order_u))
    check('use_endpoint_u=True', sp.use_endpoint_u is True)
    check('不闭合', sp.use_cyclic_u is False)

    # 点坐标逐一比对（容差）
    pts_ok = True
    detail = []
    for i, (x, y, z) in enumerate(HI.HAIR_POINTS):
        p = sp.points[i].co
        d = max(abs(p.x - x), abs(p.y - y), abs(p.z - z))
        detail.append(round(d, 8))
        if d > 1e-6:
            pts_ok = False
    check('控制点坐标与 hibiki 一致', pts_ok, str(detail))
    check('所有点 w=1', all(abs(p.co.w - 1.0) < 1e-9 for p in sp.points))

    # ============ 5) 轮廓数据
    P('\n=== 5) 轮廓数据')
    if prof:
        pcu = prof.data
        check('轮廓 dimensions=3D', pcu.dimensions == '3D',
              pcu.dimensions)
        check('轮廓只有一条样条', len(pcu.splines) == 1,
              str(len(pcu.splines)))
        psp = pcu.splines[0]
        check('轮廓样条是 POLY', psp.type == 'POLY', psp.type)
        check('轮廓 4 点', len(psp.points) == 4, str(len(psp.points)))
        check('轮廓闭合', psp.use_cyclic_u is True)
        pp_ok = True
        ppd = []
        for i, (x, y) in enumerate(HI.PROFILE_POINTS):
            p = psp.points[i].co
            d = max(abs(p.x - x), abs(p.y - y), abs(p.z))
            ppd.append(round(d, 8))
            if d > 1e-6:
                pp_ok = False
        check('轮廓点坐标与 hibiki 一致', pp_ok, str(ppd))

    # ============ 6) Curve to Tube 修改器
    P('\n=== 6) C&T 修改器')
    mods = [m for m in hair.modifiers if m.type == 'NODES']
    check('有一个几何节点修改器', len(mods) == 1, str(len(mods)))
    if mods:
        m = mods[0]
        check('节点组是 Curve to Tube',
              m.node_group is not None and 'Curve to Tube' in m.node_group.name,
              m.node_group.name if m.node_group else None)
        inp = m.properties.inputs

        def val(ident):
            try:
                return inp[ident]['value']
            except Exception:
                return None

        # NodeSocketMenu 存的是菜单索引：['Round','Custom'] → Custom=1
        check('Profile Mode = Custom（索引 1）', val('Socket_4') == 1,
              f'{val("Socket_4")!r}')
        # ['Object','Geometry'] → Object=0
        check('Profile Input = Object（索引 0）', val('Socket_26') == 0,
              f'{val("Socket_26")!r}')
        check('Profile Resolution = 8', val('Socket_2') == 8,
              str(val('Socket_2')))
        check('Shade Smooth = True', val('Socket_11') is True,
              str(val('Socket_11')))
        check('Resample = True', val('Socket_36') is True,
              str(val('Socket_36')))
        check('Resample Count = 10', val('Socket_33') == 10,
              str(val('Socket_33')))
        check('Caps = True', val('Socket_39') is True, str(val('Socket_39')))
        check('Caps Resolution = 12', val('Socket_28') == 12,
              str(val('Socket_28')))
        check('UV Map = True', val('Socket_31') is True, str(val('Socket_31')))
        check("UV Map Name = 'UVMap'", val('Socket_17') == 'UVMap',
              str(val('Socket_17')))
        check('Consider Curve Radius = True', val('Socket_29') is True,
              str(val('Socket_29')))

        # Profile Object 指向新轮廓
        prof_ref = None
        try:
            prof_ref = inp['Socket_3']['value']
        except Exception:
            try:
                prof_ref = inp['Socket_3']
            except Exception:
                pass
        check('Profile Object 指向新建的轮廓',
              prof_ref is not None and prof is not None
              and getattr(prof_ref, 'name', None) == prof.name,
              getattr(prof_ref, 'name', 'None'))

    # ============ 7) 标记与显隐
    P('\n=== 7) 标记与显隐')
    check('曲线标记 hc_type=curve',
          hair.get(HS.TYPE_TAG) == HS.T_CURVE, str(hair.get(HS.TYPE_TAG)))
    if prof:
        check('轮廓标记 hc_type=profile',
              prof.get(HS.TYPE_TAG) == HS.T_PROFILE,
              str(prof.get(HS.TYPE_TAG)))
        check('轮廓隐藏', prof.hide_viewport is True)
    check('曲线可见（立刻能编辑）',
          hair.hide_viewport is False and hair.hide_render is False,
          f'vp={hair.hide_viewport} render={hair.hide_render}')
    check('曲线 not standalone_mesh 影响（是曲线）',
          HS.is_standalone_mesh(hair) is False)

    # ============ 8) 连续创建会递增
    P('\n=== 8) 连续创建')
    bpy.ops.object.mode_set(mode='OBJECT')
    r2 = bpy.ops.curve_hair.create_initial_hair('EXEC_DEFAULT')
    check('第二次创建成功', r2 == {'FINISHED'}, str(r2))
    names = sorted(o.name for o in bpy.data.objects
                   if o.type == 'CURVE' and o.get(HS.TYPE_TAG) == HS.T_CURVE)
    check('曲线名递增', names == ['hair_001', 'hair_002'], str(names))
    pnames = sorted(o.name for o in bpy.data.objects
                    if o.type == 'CURVE' and o.get(HS.TYPE_TAG) == HS.T_PROFILE)
    check('轮廓名递增', pnames == ['profile_001', 'profile_002'], str(pnames))

    # 每次新建独立轮廓（不复用）
    h2 = bpy.context.view_layer.objects.active
    mods2 = [m for m in h2.modifiers if m.type == 'NODES']
    if mods2:
        p2ref = None
        try:
            p2ref = mods2[0].properties.inputs['Socket_3']['value']
        except Exception:
            pass
        check('第二条曲线用独立轮廓（不复用第一条）',
              p2ref is not None and prof is not None
              and getattr(p2ref, 'name', None) != prof.name,
              f'{getattr(p2ref, "name", None)} vs {prof.name}')

    # ============ 9) 曲线能被烘焙流程识别
    P('\n=== 9) 与烘焙流程兼容')
    check('_can_bake 认为可烘焙', MK._can_bake(hair) is True)

    # ============ 10) 与视图模式/一致性自检兼容
    P('\n=== 10) 显隐体系兼容')
    HS.apply_view_mode('MESH')
    check('MESH 模式下新曲线按规则隐藏', hair.hide_viewport is True,
          str(hair.hide_viewport))
    HS.apply_view_mode('CURVE')
    check('CURVE 模式下新曲线显示', hair.hide_viewport is False,
          str(hair.hide_viewport))
    check('一致性自检为空', not HS.check_consistency(),
          str(HS.check_consistency()))

    bpy.ops.object.mode_set(mode='OBJECT')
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
