"""v0.48.0 面板精简验证。

旧的三 tab 面板（轮廓曲线/发型/发型曲线）已删除，改为「轮廓 Shape」单面板，
只保留三个功能：编辑 shape / 实例化 shape / 热重载。

验证：
  1) 旧面板类和 tab 算子已移除
  2) 新面板只有三个控件
  3) 面板 draw 不崩溃（有/无选中曲线两种情况）
  4) 发型集合 / 对象快照 / 参考图面板仍在

blender -b --factory-startup -P tools/test_panel_slim.py
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_slim.txt')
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


class FakeRow:
    def __init__(self, sink):
        self._s = sink
        self.active = True
        self.enabled = True
        self.alignment = 'LEFT'

    def operator(self, idname, text='', icon='', emboss=True, depress=False):
        self._s.append(('op', idname, text))
        class O:
            def __setattr__(self, k, v):
                pass
        return O()

    def label(self, text='', icon=''):
        self._s.append(('label', text))

    def prop(self, d, a, text='', icon=''):
        self._s.append(('prop', str(a)))

    def row(self, align=False):
        return FakeRow(self._s)

    def column(self, align=False):
        return FakeRow(self._s)

    def box(self):
        return FakeRow(self._s)

    def separator(self, factor=1.0):
        self._s.append(('sep', ''))


class FakeLayout(FakeRow):
    def __init__(self):
        self._s = []


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import panel as PN

    # ---- 1) 旧面板已移除
    for gone in ('CH_PT_main', 'CH_OT_tab_set',
                 'CH_MT_specials_profile', 'CH_MT_specials_hair',
                 'CH_MT_specials_haircurve',
                 'CH_UL_Profile', 'CH_UL_Hair', 'CH_UL_Haircurve',
                 'CH_PT_tube2_tools', 'CH_PT_curve_tools'):
        check(f'{gone} 已移除', not hasattr(bpy.types, gone), gone)

    # ---- 2) 新面板在
    check('轮廓 Shape 面板已注册', hasattr(bpy.types, 'CH_PT_profile_tools'))
    check('发型集合面板仍在', hasattr(bpy.types, 'CH_PT_sets'))
    # v0.67.0：旧的 Text 快照面板已移除，改为对象快照面板
    check('对象快照面板已注册', hasattr(bpy.types, 'CH_PT_object_snaps'))
    check('参考图面板已注册', hasattr(bpy.types, 'CH_PT_reference'))

    # ---- 3) 面板绘制（无选中曲线）
    lay = FakeLayout()

    class Self:
        layout = lay

    bpy.ops.object.select_all(action='DESELECT')
    try:
        PN.CH_PT_profile_tools.draw(Self(), bpy.context)
        ok1 = True
        err1 = ''
    except Exception as e:
        ok1 = False
        err1 = repr(e)[:60]
    check('无选中时 draw 不崩溃', ok1, err1)
    ops1 = [it[1] for it in lay._s if it[0] == 'op']
    P(f'  无选中时的算子: {ops1}')
    check('无选中时只有热重载按钮', ops1 == ['curve_hair.hot_reload'], str(ops1))

    # ---- 4) 面板绘制（选中一条带轮廓的曲线）
    c = bpy.data.curves.new('tst', 'CURVE')
    c.dimensions = '3D'
    sp = c.splines.new('POLY')
    sp.points.add(2)
    for i in range(3):
        sp.points[i].co = (0.1 * i, 0, 0, 1)
    prof = bpy.data.objects.new('testProf', c)
    bpy.context.scene.collection.objects.link(prof)
    prof['hc_profile'] = 1

    hc = bpy.data.curves.new('hairT', 'CURVE')
    hc.dimensions = '3D'
    hs = hc.splines.new('POLY')
    hs.points.add(2)
    for i in range(3):
        hs.points[i].co = (0.3, 0, i * 0.5, 1)
    hc.bevel_mode = 'OBJECT'
    hc.bevel_object = prof
    hair = bpy.data.objects.new('hairT', hc)
    bpy.context.scene.collection.objects.link(hair)
    bpy.context.view_layer.objects.active = hair
    hair.select_set(True)

    lay2 = FakeLayout()

    class Self2:
        layout = lay2

    try:
        PN.CH_PT_profile_tools.draw(Self2(), bpy.context)
        ok2 = True
        err2 = ''
    except Exception as e:
        ok2 = False
        err2 = repr(e)[:60]
    check('有选中时 draw 不崩溃', ok2, err2)
    ops2 = [it[1] for it in lay2._s if it[0] == 'op']
    P(f'  有选中时的算子: {ops2}')
    check('有选中时有编辑按钮',
          'curve_hair.edit_curve_profile' in ops2, str(ops2))
    check('有热重载按钮', 'curve_hair.hot_reload' in ops2, str(ops2))
    check('只有 2~3 个算子（精简）', len(ops2) <= 3, str(ops2))

    labels = [it[1] for it in lay2._s if it[0] == 'label']
    P(f'  标签: {labels}')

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
