"""v0.47.0 移除旧 N 面板分组功能验证。

旧分组 = 按类型（profile/hair/haircurve）在各自根集合下建子集合。
现在统一走「发型集合」大纲（hair_sets / hair_outliner）。

验证：
  1) 分组菜单类不再注册（CH_MT_group_* / CH_MT_assign_*）
  2) 分组算子仍在（避免别处引用崩溃），但面板不再显示
  3) 面板 draw 不崩溃
  4) 老文件里残留的 hc_group_active_* 不再影响列表显示
  5) 新的「发型集合」功能不受影响

blender -b --factory-startup -P tools/test_panel_nogroup.py
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_nogroup.txt')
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

    # ============ 1) 分组菜单类已移除
    for cap in ('Profile', 'Hair', 'Haircurve'):
        check(f'CH_MT_group_{cap} 已移除',
              not hasattr(bpy.types, f'CH_MT_group_{cap}'), cap)
        check(f'CH_MT_assign_{cap} 已移除',
              not hasattr(bpy.types, f'CH_MT_assign_{cap}'), cap)

    # ============ 2) 分组算子还在（向后兼容）
    for opname in ('group_new', 'group_set', 'group_delete',
                   'item_assign_group', 'item_remove_group'):
        exists = hasattr(bpy.types, 'CURVE_HAIR_OT_' + opname)
        check(f'算子 {opname} 仍在（兼容）', exists, opname)

    # ============ 3) UIList 还在
    for cap in ('Profile', 'Hair', 'Haircurve'):
        check(f'CH_UL_{cap} 仍注册', hasattr(bpy.types, f'CH_UL_{cap}'), cap)

    # ============ 4) 残留分组状态不影响列表
    from curve_hair import items as IT
    from curve_hair import panel as PN
    sc = bpy.context.scene
    # 造两个轮廓对象
    made = []
    for i in range(2):
        c = bpy.data.curves.new(f'p{i}', 'CURVE')
        c.dimensions = '2D'
        sp = c.splines.new('POLY')
        sp.points.add(2)
        for j in range(3):
            sp.points[j].co = (0.1 * j, 0, 0, 1)
        ob = bpy.data.objects.new(f'p{i}', c)
        sc.collection.objects.link(ob)
        ob['hc_profile'] = 1
        made.append(ob)

    rows_all = IT.display_rows(bpy.context, 'profile')
    P(f'\n正常列表: {rows_all}')
    check('列表能看到两个轮廓', len(rows_all) >= 2, str(rows_all))

    # 模拟老文件里的残留分组过滤状态
    sc[IT._GROUP_ACTIVE_KEY.format(t='profile')] = '不存在的分组'
    rows_after = IT.display_rows(bpy.context, 'profile')
    P(f'残留分组状态后的列表: {rows_after}')
    check('残留分组状态不影响列表', rows_after == rows_all,
          f'{rows_after} vs {rows_all}')

    # ============ 5) 面板能正常绘制
    class FakeRow:
        def __init__(self, sink):
            self._s = sink
            self.active = True
            self.alignment = 'LEFT'
        def operator(self, idname, text='', icon='', emboss=True,
                     depress=False):
            self._s.append(('op', idname))
            class O:
                def __setattr__(self, k, v):
                    pass
            return O()
        def label(self, text='', icon=''):
            self._s.append(('label', text))
        def prop(self, data, attr, text='', icon=''):
            self._s.append(('prop', str(attr)))
        def menu(self, idname, text='', icon=''):
            self._s.append(('menu', idname))
        def template_list(self, *a, **kw):
            self._s.append(('tlist', a[0] if a else '?'))
        def row(self, align=False):
            return FakeRow(self._s)
        def box(self):
            return FakeRow(self._s)
        def column(self, align=False):
            return FakeRow(self._s)
        def separator(self, factor=1.0):
            self._s.append(('sep',))
        def prop_search(self, *a, **kw):
            self._s.append(('psearch',))

    class FakeLayout(FakeRow):
        def __init__(self):
            self._s = []

    lay = FakeLayout()
    ok_draw = True
    err = ''
    try:
        # 直接调面板的 _draw_common（绕开 Panel 类无法实例化的问题）
        class FakeSelf:
            layout = lay
        PN._PT_main_draw_common(FakeSelf(), bpy.context, lay, 'profile')
    except Exception as e:
        ok_draw = False
        err = repr(e)[:80]
    check('面板 draw 不崩溃', ok_draw, err)
    if ok_draw:
        menus = [it[1] for it in lay._s if it[0] == 'menu']
        P(f'  面板里的菜单: {menus}')
        check('面板里没有旧分组菜单',
              not any('CH_MT_group' in str(m) or 'CH_MT_assign' in str(m)
                      for m in menus), str(menus))

    # ============ 6) 新的发型集合功能正常
    from curve_hair import hair_sets as HS
    col = HS.ensure_group('测试组')
    check('新分组功能仍可用', col is not None and col.name == 'HC_测试组',
          col.name if col else '')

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
