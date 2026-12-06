"""GUI 端到端验证：H / Alt+H 与插件显隐开关的交互（v0.55.1）。

需要真实 VIEW_3D 上下文（hide_view_clear 在后台 poll 失败），所以开窗口跑。
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))

import bpy

import curve_hair
from curve_hair import hair_sets as HS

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


def find_view3d():
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                region = next((r for r in area.regions if r.type == 'WINDOW'), None)
                return win, area, region
    return None, None, None


def mk(nm):
    sc = bpy.context.scene
    me = bpy.data.meshes.new(nm)
    me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1), (1, 2), (2, 0)], [])
    me.update()
    ob = bpy.data.objects.new(nm, me)
    sc.collection.objects.link(ob)
    return ob


def main():
    curve_hair.register()
    win, area, region = find_view3d()
    if area is None:
        P('SKIP: 没有 VIEW_3D')
        return
    ov = dict(window=win, area=area, region=region, screen=win.screen,
              view_layer=bpy.context.view_layer, scene=bpy.context.scene)

    HS.ensure_group('H键测试组')
    HS.apply_view_mode('BOTH')

    m = mk('h.mesh')
    HS.move_object_to_group(m, 'H键测试组')
    HS.tag_object(m, HS.T_MESH, 'H键测试组')

    check('初始可见', m.visible_get() is True, str(m.visible_get()))

    # ---- 1) 用户按 H（hide_view_set）
    with bpy.context.temp_override(**ov):
        bpy.ops.object.select_all(action='DESELECT')
        m.select_set(True)
        bpy.context.view_layer.objects.active = m
        bpy.ops.object.hide_view_set(unselected=False)
    check('H 后看不见', m.visible_get() is False, str(m.visible_get()))
    check('H 后 hide_get=True', m.hide_get() is True)
    check('H 后插件开关仍为可见', HS.plugin_visible(m) is True,
          str(HS.plugin_visible(m)))
    check('H 不触发一致性告警', not HS.check_consistency(),
          str(HS.check_consistency()))

    # ---- 2) 用户按 Alt+H（hide_view_clear）
    with bpy.context.temp_override(**ov):
        bpy.ops.object.hide_view_clear()
    check('Alt+H 后恢复可见', m.visible_get() is True, str(m.visible_get()))

    # ---- 3) 插件隐藏后，用户 Alt+H 不能复活
    HS.apply_view_mode('CURVE')      # 只看曲线 → 网格被插件隐藏
    check('只看曲线：网格被插件隐藏', HS.plugin_visible(m) is False,
          str(HS.plugin_visible(m)))
    with bpy.context.temp_override(**ov):
        bpy.ops.object.hide_view_clear()
    check('Alt+H 不能复活插件隐藏的网格', m.visible_get() is False,
          str(m.visible_get()))
    check('Alt+H 后插件开关未变', HS.plugin_visible(m) is False,
          str(HS.plugin_visible(m)))
    check('Alt+H 后一致性仍为空', not HS.check_consistency(),
          str(HS.check_consistency()))

    # ---- 4) 插件重新显示时，能清掉残留的 H 临时隐藏
    HS.apply_view_mode('BOTH')       # 网格应显示
    with bpy.context.temp_override(**ov):
        bpy.ops.object.select_all(action='DESELECT')
        m.select_set(True)
        bpy.context.view_layer.objects.active = m
        bpy.ops.object.hide_view_set(unselected=False)   # 用户又按 H
    check('再次 H 后看不见', m.visible_get() is False)
    HS.apply_view_mode('MESH')       # 插件要求显示网格
    check('插件显示时清掉用户临时隐藏', m.visible_get() is True,
          f'visible={m.visible_get()} hide_get={m.hide_get()}')

    # ---- 5) 对象级眼睛是持久开关
    HS.set_object_hidden(m, True)
    check('对象开关关上：不可见', m.visible_get() is False)
    check('对象开关关上：自检一致', not HS.check_consistency(),
          str(HS.check_consistency()))
    HS.apply_view_mode('BOTH')
    check('切视图模式后对象开关仍生效',
          HS.desired_visible(m, 'H键测试组') is False,
          str(HS.desired_visible(m, 'H键测试组')))
    with bpy.context.temp_override(**ov):
        bpy.ops.object.hide_view_clear()      # Alt+H
    check('Alt+H 不能复活对象级关掉的对象', m.visible_get() is False)
    HS.set_object_hidden(m, False)
    check('对象开关打开后可见', m.visible_get() is True)

    HS.apply_view_mode('BOTH')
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
    with open(os.path.join(ROOT, '_test_h_alt_h.txt'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(L))
    bpy.ops.wm.quit_blender()
