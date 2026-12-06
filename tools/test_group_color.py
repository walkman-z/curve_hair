"""v0.65.0 分组着色（实体模式按分区分色）。

实测依据：实体模式 shading.color_type='OBJECT' 时按对象的 ob.color 上色，
曲线 / 带倒角曲线 / C&T 管体 / 烘焙网格全部有效。

blender -b --factory-startup -P tools/test_group_color.py
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_group_color.txt')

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
    ss = cc.splines.new('POLY')
    ss.points.add(1)
    for i in range(2):
        ss.points[i].co = (0.5, 0, z + i * 0.4, 1)
    ob = bpy.data.objects.new(nm, cc)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def mkmesh(nm):
    import bpy
    me = bpy.data.meshes.new(nm)
    me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                   [(0, 1), (1, 2), (2, 0)], [])
    me.update()
    ob = bpy.data.objects.new(nm, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def col_of(ob):
    return tuple(round(c, 3) for c in ob.color[:3])


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import hair_sets as HS

    sc = bpy.context.scene

    # ============ 准备：两个分组先建对象，再设颜色
    P('--- 准备')
    HS.ensure_group('前发')
    HS.ensure_group('后发')

    c1 = mkcurve('gc.front_c', 0.0)
    HS.migrate_object(c1, '前发')
    m1 = mkmesh('gc.front_m')
    m1['hc_baked_from'] = 'x'
    m1['hc_baked_from_name'] = 'x'
    HS.move_object_to_group(m1, '前发')
    HS.tag_object(m1, HS.T_MESH, '前发')

    c2 = mkcurve('gc.back_c', 1.0)
    HS.migrate_object(c2, '后发')

    # 用户自己的对象（不该被碰）
    user_ob = mkmesh('gc.user')
    user_ob.color = (0.3, 0.3, 0.3, 1.0)
    user_col_before = col_of(user_ob)

    # 设颜色（v0.65.1：这会自动开启着色并刷到对象上）
    HS.set_group_color('前发', (1.0, 0.2, 0.2))     # 红
    HS.set_group_color('后发', (0.2, 0.4, 1.0))     # 蓝

    # ============ 1) 改色自动开启（v0.65.1）
    # 注意：上面「准备」阶段调 set_group_color 就已经自动开启了着色
    # —— 这正是 v0.65.1 修的 UX：改颜色不用先点总开关。
    P('--- 1) 改色自动开启')
    check('准备阶段改色后已自动开启着色',
          HS.color_tint_enabled() is True, str(HS.color_tint_enabled()))
    check('改色后颜色已刷到对象', col_of(c1) == (1.0, 0.2, 0.2),
          str(col_of(c1)))

    # 关掉开关、清色，验证关闭状态
    HS.set_color_tint(False)
    for _o in (c1, m1, c2):
        _o.color = (1.0, 1.0, 1.0, 1.0)
    check('关闭后开关为关', HS.color_tint_enabled() is False,
          str(HS.color_tint_enabled()))

    # ============ 2) 打开着色
    P('\n=== 2) 打开分组着色')
    n = HS.set_color_tint(True)
    P(f'  上色对象数: {n}')
    check('开关已打开', HS.color_tint_enabled() is True)
    check('前发曲线上了红色', col_of(c1) == (1.0, 0.2, 0.2), str(col_of(c1)))
    check('前发网格上了红色', col_of(m1) == (1.0, 0.2, 0.2), str(col_of(m1)))
    check('后发曲线上了蓝色', col_of(c2) == (0.2, 0.4, 1.0), str(col_of(c2)))
    check('用户对象颜色未变', col_of(user_ob) == user_col_before,
          f'{col_of(user_ob)} vs {user_col_before}')
    check('alpha 被设为 1', all(abs(o.color[3] - 1.0) < 1e-6
                                for o in (c1, m1, c2)))

    # ============ 3) 分组颜色不一致时能区分
    P('\n=== 3) 不同分组颜色不同')
    check('两个分组颜色不同', col_of(c1) != col_of(c2),
          f'{col_of(c1)} vs {col_of(c2)}')
    check('group_color 读取正确', HS.group_color('前发') == (1.0, 0.2, 0.2),
          str(HS.group_color('前发')))
    check('未设色分组用默认色',
          HS.group_color('不存在的组') == HS.DEFAULT_GROUP_COLOR,
          str(HS.group_color('不存在的组')))

    # ============ 4) 开着的时候改组颜色 → 立刻刷新
    P('\n=== 4) 改组色实时刷新')
    HS.set_group_color('前发', (0.2, 1.0, 0.2))     # 改绿
    check('改色后曲线跟着变', col_of(c1) == (0.2, 1.0, 0.2), str(col_of(c1)))
    check('改色后网格跟着变', col_of(m1) == (0.2, 1.0, 0.2), str(col_of(m1)))

    # ============ 5) 关闭：只切模式，保留颜色
    P('\n=== 5) 关闭着色')
    HS.set_color_tint(False)
    check('开关已关闭', HS.color_tint_enabled() is False)
    check('关闭后颜色值保留（用户要求）',
          col_of(c1) == (0.2, 1.0, 0.2), str(col_of(c1)))

    # ============ 6) 再打开：不用重设也能恢复
    P('\n=== 6) 重新打开')
    HS.set_color_tint(True)
    check('重开后颜色正确', col_of(c1) == (0.2, 1.0, 0.2), str(col_of(c1)))
    check('重开后其它组也正确', col_of(c2) == (0.2, 0.4, 1.0), str(col_of(c2)))

    # ============ 7) 根集合里未分组的对象
    P('\n=== 7) 根集合未分组对象')
    bpy.ops.object.mode_set(mode='OBJECT')
    r = bpy.ops.curve_hair.create_initial_hair('EXEC_DEFAULT')
    bpy.ops.object.mode_set(mode='OBJECT')
    nh = bpy.data.objects.get('hair_001')
    check('初始化样条已创建', nh is not None)
    if nh is not None:
        check('新曲线在根集合（无分组）', HS.group_of_object(nh) is None)
        HS.apply_group_colors()
        check('未分组对象用默认色',
              col_of(nh) == tuple(round(c, 3) for c in HS.DEFAULT_GROUP_COLOR),
              f'{col_of(nh)} vs {HS.DEFAULT_GROUP_COLOR}')

    # ============ 8) 轮廓不参与着色
    P('\n=== 8) 轮廓不参与')
    pc = HS.profiles_collection(create=False)
    if pc is not None and len(pc.objects):
        prof = pc.objects[0]
        prof_color = tuple(round(c, 3) for c in prof.color[:3])
        HS.apply_group_colors()
        check('轮廓颜色不被改动',
              tuple(round(c, 3) for c in prof.color[:3]) == prof_color,
              str(prof_color))
        check('轮廓仍是隐藏的', prof.hide_viewport is True)

    # ============ 9) 还原功能
    P('\n=== 9) 原色还原')
    n_r = HS.reset_group_colors()
    P(f'  还原了 {n_r} 个对象')
    check('还原后曲线回到白色', col_of(c1) == (1.0, 1.0, 1.0), str(col_of(c1)))
    check('还原后用户对象仍不受影响',
          col_of(user_ob) == user_col_before, str(col_of(user_ob)))

    # ============ 10) v0.65.2：开关必须在视图区且带文字（用户找不到的回归）
    P('--- 10) UI 可见性')
    from curve_hair import hair_outliner as HO

    class _Op2:
        def __setattr__(self, k, v):
            object.__setattr__(self, k, v)

    class _L2:
        def __init__(self, rec=None):
            self.rec = rec if rec is not None else []

        def row(self, align=False):
            return _L2(self.rec)

        def column(self, align=False):
            return _L2(self.rec)

        def box(self):
            return _L2(self.rec)

        def separator(self):
            pass

        def label(self, text='', icon='NONE'):
            self.rec.append(('label', text, icon))

        def operator(self, idname, **kw):
            self.rec.append(('op', idname, kw.get('text', ''),
                             kw.get('icon', ''), kw.get('depress', False)))
            return _Op2()

        def prop(self, *a, **k):
            pass

    class _C2:
        def __init__(self, scene):
            self.scene = scene

    HS.set_color_tint(False)
    rec = _L2()
    HO.draw_outliner(rec, _C2(sc))
    tint_ops = [r for r in rec.rec
                if r[0] == 'op' and 'color_tint_toggle' in r[1]]
    check('着色开关存在', len(tint_ops) == 1, str(len(tint_ops)))
    if tint_ops:
        t = tint_ops[0]
        check('开关有文字（不是纯图标）', bool(t[2]), repr(t[2]))
        check('关闭时文字显示「关」', '关' in t[2], repr(t[2]))
        check('关闭时用未勾选图标', t[3] == 'CHECKBOX_DEHLT', t[3])

    # 开启后应显示「开」且勾选
    HS.set_color_tint(True)
    rec2 = _L2()
    HO.draw_outliner(rec2, _C2(sc))
    tint_ops2 = [r for r in rec2.rec
                 if r[0] == 'op' and 'color_tint_toggle' in r[1]]
    if tint_ops2:
        t2 = tint_ops2[0]
        check('开启时文字显示「开」', '开' in t2[2], repr(t2[2]))
        check('开启时用勾选图标', t3ok(t2[3]), t2[3])
        check('开启时按钮高亮', t2[4] is True, str(t2[4]))
    HS.set_color_tint(False)

    curve_hair.unregister()


def t3ok(icon):
    return icon == 'CHECKBOX_HLT'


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
