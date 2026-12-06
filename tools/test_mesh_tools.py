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

    # ============ 1) 细分添加
    P('\n--- 细分')
    check('初始无细分', not MT.has_subdiv(a) if hasattr(MT, 'has_subdiv')
          else MT.find_subdiv(a) is None)
    created, updated = MT.add_subdiv_all(levels=2, render_levels=3)
    check('两个都新增细分', created == 2 and updated == 0,
          f'created={created} updated={updated}')
    has, lv, rlv = MT.subdiv_info(a)
    check('层级已设 2/3', has and lv == 2 and rlv == 3, f'{has} {lv} {rlv}')
    check('修改器类型是 SUBSURF',
          MT.find_subdiv(a).type == 'SUBSURF',
          MT.find_subdiv(a).type)
    check('未收纳对象没有细分',
          MT.find_subdiv(outside) is None,
          str([m.type for m in outside.modifiers]))

    # ============ 2) 统一层级
    n, skipped = MT.set_subdiv_levels(3, 3)
    check('统一层级改到 3', n == 2, f'n={n} skipped={skipped}')
    check('a 层级为 3', MT.subdiv_info(a)[1] == 3, str(MT.subdiv_info(a)))
    check('b 层级为 3', MT.subdiv_info(b)[1] == 3, str(MT.subdiv_info(b)))

    # b 移除细分后再统一层级 → 应被跳过
    b.modifiers.remove(MT.find_subdiv(b))
    n2, skipped2 = MT.set_subdiv_levels(2, 2)
    check('只改有细分的', n2 == 1 and skipped2 == 1,
          f'n={n2} skipped={skipped2}')

    # 重新加回（已有 a 时应算更新）
    created2, updated2 = MT.add_subdiv_all(levels=1, render_levels=2)
    check('补回缺失的细分、更新已有的',
          created2 == 1 and updated2 == 1,
          f'created={created2} updated={updated2}')

    # ============ 3) 移除细分
    removed = MT.remove_subdiv_all()
    check('移除两个细分的', removed == 2, str(removed))
    check('a 已无细分', MT.find_subdiv(a) is None)
    check('未收纳对象仍无细分（本来就没有）',
          MT.find_subdiv(outside) is None)

    # ============ 4) 着色：平滑
    P('\n--- 着色')
    MT.add_subdiv_all(levels=1)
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
    MT.add_subdiv_all(levels=1)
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
    check('正常时画出细分层级按钮',
          rec.rec.count('curve_hair.mesh_subdiv') == 3,
          str([x for x in rec.rec if 'subdiv' in x]))
    check('正常时画出着色按钮',
          rec.rec.count('curve_hair.mesh_shade') == 3,
          str([x for x in rec.rec if 'shade' in x]))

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
