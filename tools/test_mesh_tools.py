"""v0.58.0 网格统一管理：细分修改器 + 着色。

1) 细分：添加 / 移除 / 统一层级，只作用于插件管理的网格
2) 着色：平滑 / 平直 / 按角度自动平滑
3) 自动平滑要保留锐边标记（ignore_sharpness=False）

blender -b --factory-startup -P tools/test_mesh_tools.py
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_mesh_tools.txt')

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


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import hair_sets as HS
    from curve_hair import mesh_tools as MT

    sc = bpy.context.scene
    HS.ensure_group('网格管理组')

    a = mkbox('mt.a')
    b = mkbox('mt.b')
    for ob in (a, b):
        HS.move_object_to_group(ob, '网格管理组')
        HS.tag_object(ob, HS.T_MESH, '网格管理组')

    # 一个不受管的对象，用来验证"不碰用户对象"
    outside = mkbox('mt.outside')

    meshes = [o.name for o in MT.managed_meshes()]
    P('受管网格:', meshes)
    check('受管网格只含插件对象',
          sorted(meshes) == ['mt.a', 'mt.b'], str(meshes))
    check('不含未收纳对象', 'mt.outside' not in meshes)

    # ============ 1) 细分 0/1/2/3 四档（v0.60.0）
    P('--- 细分（0/1/2/3）')
    check('初始无细分', MT.find_subdiv(a) is None)

    # 0 档：无细分 → 不动
    r0 = MT.set_subdiv_uniform(0)
    check('0 档：无可移除的', r0['removed'] == 0, str(r0))
    check('0 档后仍无细分', MT.find_subdiv(a) is None)

    # 2 档：缺的自动添加
    r2 = MT.set_subdiv_uniform(2, 3)
    check('2 档：两个都新增', r2['created'] == 2 and r2['updated'] == 0, str(r2))
    has, lv, rlv = MT.subdiv_info(a)
    check('层级已设 2/3', has and lv == 2 and rlv == 3, f'{has} {lv} {rlv}')
    check('修改器类型是 SUBSURF',
          MT.find_subdiv(a).type == 'SUBSURF', MT.find_subdiv(a).type)
    check('b 也是 2 档', MT.subdiv_info(b)[1] == 2, str(MT.subdiv_info(b)))
    check('未收纳对象没有细分',
          MT.find_subdiv(outside) is None,
          str([m.type for m in outside.modifiers]))

    # 3 档：已有的算更新
    r3 = MT.set_subdiv_uniform(3, 3)
    check('3 档：两个都是更新',
          r3['created'] == 0 and r3['updated'] == 2, str(r3))
    check('a 层级为 3', MT.subdiv_info(a)[1] == 3, str(MT.subdiv_info(a)))

    # 1 档
    r1 = MT.set_subdiv_uniform(1, 1)
    check('1 档：两个都是更新', r1['updated'] == 2, str(r1))
    check('a 层级为 1', MT.subdiv_info(a)[1] == 1, str(MT.subdiv_info(a)))

    # 0 档：全部移除
    rz = MT.set_subdiv_uniform(0)
    check('0 档：移除两个', rz['removed'] == 2, str(rz))
    check('a 已无细分', MT.find_subdiv(a) is None)
    check('b 已无细分', MT.find_subdiv(b) is None)
    check('未收纳对象仍无细分（本来就没有）',
          MT.find_subdiv(outside) is None)

    # 混合状态 → 再点 2 档应补齐缺失的
    MT.set_subdiv_uniform(2)
    b.modifiers.remove(MT.find_subdiv(b))
    rmix = MT.set_subdiv_uniform(2)
    check('混合状态点 2 档：补 1 个、更新 1 个',
          rmix['created'] == 1 and rmix['updated'] == 1, str(rmix))


    # ============ 4) 着色：平滑
    P('\n--- 着色')
    MT.set_subdiv_uniform(1)
    r = MT.set_shade('SMOOTH')
    check('平滑作用于 2 个网格', r['changed'] == 2, str(r))
    check('a 面全平滑', all(p.use_smooth for p in a.data.polygons))
    check('状态为 SMOOTH', MT.shade_state(a) == 'SMOOTH', MT.shade_state(a))
    check('未收纳对象仍是平直（默认）',
          not any(p.use_smooth for p in outside.data.polygons))

    # ============ 5) 着色：平直
    r = MT.set_shade('FLAT')
    check('平直作用于 2 个网格', r['changed'] == 2, str(r))
    check('a 面全平直', not any(p.use_smooth for p in a.data.polygons))
    check('状态为 FLAT', MT.shade_state(a) == 'FLAT', MT.shade_state(a))

    # ============ 6) 着色：自动平滑
    r = MT.set_shade('AUTO', angle=0.7854)     # 45°
    check('自动平滑作用于 2 个网格', r['changed'] == 2, str(r))
    m = MT.find_smooth_by_angle(a)
    check('a 有 Smooth by Angle 修改器', m is not None,
          m.node_group.name if m else None)
    check('状态为 AUTO', MT.shade_state(a) == 'AUTO', MT.shade_state(a))
    ang = MT.auto_smooth_angle(a)
    check('角度写进修改器（45°）', ang is not None and abs(ang - 45.0) < 0.1,
          str(ang))
    check('面已设为平滑（自动平滑的前提）',
          all(p.use_smooth for p in a.data.polygons))

    # 关键：锐边标记要保留
    e = a.data.edges[0]
    e.use_edge_sharp = True
    ign = MT._node_input(m, MT.IGNORE_SHARP_ID, 'value')
    check('Ignore Sharpness = False（锐边继续生效）', ign is False, str(ign))
    check('锐边标记仍在', a.data.edges[0].use_edge_sharp is True)

    # 重复设置不叠加修改器
    MT.set_shade('AUTO', angle=0.5)
    n_sba = len([x for x in a.modifiers
                 if x.type == 'NODES' and x.node_group
                 and MT.SMOOTH_BY_ANGLE in x.node_group.name])
    check('重复自动平滑不叠加修改器', n_sba == 1, str(n_sba))

    # ============ 7) 切回平滑/平直会移除自动平滑修改器
    MT.set_shade('SMOOTH')
    check('切平滑后自动平滑修改器被移除',
          MT.find_smooth_by_angle(a) is None)
    check('切平滑后状态为 SMOOTH', MT.shade_state(a) == 'SMOOTH',
          MT.shade_state(a))
    MT.set_shade('AUTO', angle=0.5)
    MT.set_shade('FLAT')
    check('切平直后自动平滑修改器被移除',
          MT.find_smooth_by_angle(a) is None)
    check('切平直后状态为 FLAT', MT.shade_state(a) == 'FLAT',
          MT.shade_state(a))

    # ============ 8) 细分与自动平滑共存
    MT.set_subdiv_uniform(1)
    MT.set_shade('AUTO', angle=0.5)
    kinds = [m.type for m in a.modifiers]
    check('细分和自动平滑可以共存',
          'SUBSURF' in kinds and any(
              m.type == 'NODES' for m in a.modifiers), str(kinds))

    # ============ 9) common_shade_state
    check('两者状态一致时返回该状态',
          MT.common_shade_state() == 'AUTO', MT.common_shade_state())
    MT.set_shade('FLAT')
    a.data.polygons[0].use_smooth = True     # 人为弄成混合
    a.data.update()
    check('状态不一致返回 MIXED',
          MT.common_shade_state() == 'MIXED', MT.common_shade_state())

    # ============ 10) 算子缺失时面板绘制不能崩（v0.58.1 回归）
    #     根因：layout.operator() 在算子未注册时返回 None，
    #     直接 op.levels = ... 会抛 AttributeError 让整个面板中断。
    P('\n--- 面板绘制健壮性')

    class _Op(object):
        def __setattr__(self, k, v):
            object.__setattr__(self, k, v)

    class _L:
        """operator() 一律返回 None，模拟算子未注册。"""

        def __init__(self, rec=None):
            self.rec = rec if rec is not None else []

        def row(self, align=False):
            return _L(self.rec)

        def column(self, align=False):
            return _L(self.rec)

        def box(self):
            return _L(self.rec)

        def separator(self):
            pass

        def label(self, text='', icon='NONE'):
            self.rec.append(text)

        def operator(self, idname, **kw):
            return None         # 关键：模拟未注册

        def operator_menu_enum(self, idname, prop, **kw):
            return None

        def prop(self, *a, **k):
            pass

    class _Ctx:
        def __init__(self, scene):
            self.scene = scene

    from curve_hair import hair_outliner as HO
    try:
        HO.draw_mesh_tools(_L(), _Ctx(sc))
        ok_draw = True
        err = ''
    except Exception as e:
        ok_draw = False
        err = f'{type(e).__name__}: {e}'
    check('算子全缺失时 draw_mesh_tools 不抛异常', ok_draw, err)

    try:
        HO.draw_outliner(_L(), _Ctx(sc))
        ok_full = True
        err2 = ''
    except Exception as e:
        ok_full = False
        err2 = f'{type(e).__name__}: {e}'
    check('算子全缺失时整个大纲绘制不抛异常', ok_full, err2)

    # 正常情况下仍要能画出按钮
    class _OpObj(object):
        def __setattr__(self, k, v):
            object.__setattr__(self, k, v)

    class _L2(_L):
        def row(self, align=False):
            return _L2(self.rec)

        def column(self, align=False):
            return _L2(self.rec)

        def box(self):
            return _L2(self.rec)

        def operator(self, idname, **kw):
            self.rec.append(idname)
            return _OpObj()

    rec = _L2()
    HO.draw_mesh_tools(rec, _Ctx(sc))
    check('正常时画出 0/1/2/3 四个细分按钮',
          rec.rec.count('curve_hair.mesh_subdiv') == 4,
          str([x for x in rec.rec if 'subdiv' in x]))
    check('正常时画出着色按钮',
          rec.rec.count('curve_hair.mesh_shade') == 3,
          str([x for x in rec.rec if 'shade' in x]))

    # ============ 9b) v0.61.0：曲线也管细分，按视图模式切换目标
    P('--- 曲线细分 / 模式切换')

    def mkcurve(nm):
        import bpy as B
        cc = B.data.curves.new(nm, 'CURVE')
        cc.dimensions = '3D'
        ss = cc.splines.new('POLY')
        ss.points.add(1)
        for i in range(2):
            ss.points[i].co = (0.5, 0, i * 0.4, 1)
        oo = B.data.objects.new(nm, cc)
        sc.collection.objects.link(oo)
        return oo

    cv = mkcurve('mt.curve')
    HS.move_object_to_group(cv, '网格管理组')
    HS.tag_object(cv, HS.T_CURVE, '网格管理组')

    # 目标列表按模式切换
    HS.apply_view_mode('MESH')
    t_mesh = [o.name for o in MT.subdiv_targets('MESH')]
    check('MESH 模式目标是网格', 'mt.a' in t_mesh and 'mt.curve' not in t_mesh,
          str(t_mesh))
    HS.apply_view_mode('CURVE')
    t_curve = [o.name for o in MT.subdiv_targets('CURVE')]
    check('CURVE 模式目标是曲线', 'mt.curve' in t_curve and 'mt.a' not in t_curve,
          str(t_curve))
    check('HIDEALL 模式无目标', not MT.subdiv_targets('HIDEALL'),
          str([o.name for o in MT.subdiv_targets('HIDEALL')]))

    # 着色可用性
    check('MESH 模式着色可用', MT.shade_available('MESH') is True)
    check('CURVE 模式着色不可用', MT.shade_available('CURVE') is False)
    check('HIDEALL 模式着色不可用', MT.shade_available('HIDEALL') is False)

    # 曲线细分：0/1/2/3 生效
    check('曲线初始无细分', MT.find_subdiv(cv) is None)
    # 先记下网格当前的细分状态（前面的用例可能给网格加过）
    mesh_subdiv_before = MT.subdiv_info(a)
    r_c2 = MT.set_subdiv_uniform(2, 2, mode='CURVE')
    check('曲线设 2 档：新增 1 个', r_c2['created'] == 1, str(r_c2))
    check('曲线有细分且层级 2',
          MT.subdiv_info(cv)[0] and MT.subdiv_info(cv)[1] == 2,
          str(MT.subdiv_info(cv)))
    check('曲线细分修改器类型 SUBSURF',
          MT.find_subdiv(cv).type == 'SUBSURF')
    # 曲线细分不应影响网格（层级保持不变）
    check('设曲线细分不动网格', MT.subdiv_info(a) == mesh_subdiv_before,
          f'{mesh_subdiv_before} -> {MT.subdiv_info(a)}')

    # 网格细分不应影响曲线
    MT.set_subdiv_uniform(1, 1, mode='MESH')
    check('设网格细分不动曲线层级', MT.subdiv_info(cv)[1] == 2,
          str(MT.subdiv_info(cv)))

    # 曲线 0 档移除
    r_c0 = MT.set_subdiv_uniform(0, mode='CURVE')
    check('曲线 0 档移除', r_c0['removed'] == 1, str(r_c0))
    check('曲线已无细分', MT.find_subdiv(cv) is None)

    # 曲线细分必须排在 Curve to Tube【之后】（否则细化的是原始曲线）
    # 这里用修改器顺序断言：细分追加在栈末尾
    MT.set_subdiv_uniform(1, 1, mode='CURVE')
    idx = [i for i, m in enumerate(cv.modifiers) if m.type == 'SUBSURF']
    check('曲线细分在修改器栈末尾',
          idx and idx[0] == len(cv.modifiers) - 1,
          str([m.type for m in cv.modifiers]))

    # 面板内容随模式切换
    class _Op2(object):
        def __setattr__(self, k, v):
            object.__setattr__(self, k, v)

    class _LP(object):
        def __init__(self, rec=None):
            self.rec = rec if rec is not None else []

        def row(self, align=False):
            return _LP(self.rec)

        def column(self, align=False):
            return _LP(self.rec)

        def box(self):
            return _LP(self.rec)

        def separator(self):
            pass

        def label(self, text='', icon='NONE'):
            self.rec.append(('label', text))

        def operator(self, idname, **kw):
            self.rec.append(('op', idname))
            return _Op2()

        def prop(self, *a, **k):
            pass

    class _CP(object):
        def __init__(self, scene):
            self.scene = scene

    from curve_hair import hair_outliner as HO

    HS.apply_view_mode('MESH')
    r1 = _LP()
    HO.draw_mesh_tools(r1, _CP(sc))
    l1 = [x[1] for x in r1.rec if x[0] == 'label']
    o1 = [x[1] for x in r1.rec if x[0] == 'op']
    check('MESH 模式标题是「网格管理」',
          any('网格管理' in t for t in l1), str(l1))
    check('MESH 模式显示着色按钮',
          'curve_hair.mesh_shade' in o1, str(o1))

    HS.apply_view_mode('CURVE')
    r2 = _LP()
    HO.draw_mesh_tools(r2, _CP(sc))
    l2 = [x[1] for x in r2.rec if x[0] == 'label']
    o2 = [x[1] for x in r2.rec if x[0] == 'op']
    check('CURVE 模式标题是「曲线管理」',
          any('曲线管理' in t for t in l2), str(l2))
    check('CURVE 模式不显示着色按钮',
          'curve_hair.mesh_shade' not in o2, str(o2))
    check('CURVE 模式仍显示细分按钮',
          o2.count('curve_hair.mesh_subdiv') == 4, str(o2))

    HS.apply_view_mode('HIDEALL')
    r3 = _LP()
    HO.draw_mesh_tools(r3, _CP(sc))
    check('HIDEALL 模式整个区不绘制', not r3.rec, str(r3.rec))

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
