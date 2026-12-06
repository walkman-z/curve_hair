"""端到端验证：H / Alt+H 与插件显隐开关的交互（v0.56.0）。

用 --background 跑：H/Alt+H 的效果用 hide_set() 模拟（两者都只写 hide_get），
capture_user_hide() 负责把它们并入插件开关。真实按键路径已在 GUI 下实测过
（H = hide_view_set 只写 hide_get；Alt+H = hide_view_clear 只清 hide_get）。

核心语义（按用户要求「以用户为准」）：
  · 用户按 H → 捕获为 hc_obj_hidden=True，之后任何插件操作都不会点亮它
  · 用户按 Alt+H → 清掉 hc_obj_hidden，回到 desired_visible 判定
  · 插件自己的批量操作（组眼睛/视图模式）不写 hide_get，不影响用户状态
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


def mk(nm):
    sc = bpy.context.scene
    me = bpy.data.meshes.new(nm)
    me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1), (1, 2), (2, 0)], [])
    me.update()
    ob = bpy.data.objects.new(nm, me)
    sc.collection.objects.link(ob)
    return ob


def mkcurve(nm):
    sc = bpy.context.scene
    cc = bpy.data.curves.new(nm, 'CURVE')
    cc.dimensions = '3D'
    ss = cc.splines.new('POLY')
    ss.points.add(1)
    for i in range(2):
        ss.points[i].co = (0.5, 0, i * 0.4, 1)
    ob = bpy.data.objects.new(nm, cc)
    sc.collection.objects.link(ob)
    return ob


def main():
    curve_hair.register()
    HS.ensure_group('H键测试组')
    HS.apply_view_mode('MESH')

    m = mk('h.mesh')
    HS.move_object_to_group(m, 'H键测试组')
    HS.tag_object(m, HS.T_MESH, 'H键测试组')
    HS.prime_user_hide()

    check('初始可见', m.visible_get() is True, str(m.visible_get()))

    # ---- 1) 用户按 H
    m.hide_set(True)
    HS.capture_user_hide()
    check('H 后看不见', m.visible_get() is False)
    check('H 被捕获为插件开关', HS.object_hidden(m) is True,
          str(m.get(HS.OBJ_HIDDEN)))
    check('H 后自检一致（H 已在开关体系里）', not HS.check_consistency(),
          str(HS.check_consistency()))

    # ---- 2) v0.59.0：视图模式改成【强制】语义，会清掉个体开关。
    #     优先级变化（按用户最新要求）：
    #       组眼睛 / 收纳 / resync  → 仍尊重 H（不冲掉用户的决定）
    #       视图模式按钮           → 强制按类型一刀切，清掉 H 标记
    HS.set_group_visible('H键测试组', False)
    HS.set_group_visible('H键测试组', True)
    check('切组眼睛后 H 仍生效（组操作尊重用户）', m.visible_get() is False,
          f'visible={m.visible_get()}')
    HS.resync_all()
    check('resync 后 H 仍生效（resync 尊重用户）', m.visible_get() is False,
          f'visible={m.visible_get()}')
    # 视图模式强制：H 标记被清，网格重新显示
    HS.apply_view_mode('MESH')
    check('强制视图模式清掉 H 标记', m.get(HS.OBJ_HIDDEN) is None,
          str(m.get(HS.OBJ_HIDDEN)))
    check('强制视图模式下网格显示', m.visible_get() is True,
          f'visible={m.visible_get()}')
    # 重新按一次 H，供后续用例使用
    m.hide_set(True)
    HS.capture_user_hide()
    check('再次 H 后仍被捕捉', HS.object_hidden(m) is True)

    # ---- 3) 用户按 Alt+H（清 hide_get）
    m.hide_set(False)
    HS.capture_user_hide()
    check('Alt+H 后开关被清掉', HS.object_hidden(m) is False,
          str(m.get(HS.OBJ_HIDDEN)))
    check('Alt+H 后恢复可见', m.visible_get() is True,
          f'visible={m.visible_get()} hide_viewport={m.hide_viewport}')

    # ---- 4) 插件隐藏的对象，Alt+H 不能复活
    # 用一个【烘焙网格】来测：无源独立网格在只看曲线时是显示的，
    # 只有烘焙网格才会被「只看曲线」隐藏。
    bm = mk('h.baked')
    bm['hc_baked_from'] = 'h.mesh'
    HS.move_object_to_group(bm, 'H键测试组')
    HS.tag_object(bm, HS.T_MESH, 'H键测试组')
    HS.prime_user_hide()
    HS.apply_view_mode('CURVE')          # 只看曲线 → 烘焙网格被插件隐藏
    check('只看曲线：烘焙网格被插件隐藏', HS.plugin_visible(bm) is False,
          str(HS.plugin_visible(bm)))
    bm.hide_set(False)                   # Alt+H
    HS.capture_user_hide()
    check('Alt+H 不能复活插件隐藏的网格', bm.visible_get() is False,
          f'visible={bm.visible_get()} hide_viewport={bm.hide_viewport}')
    HS.apply_view_mode('MESH')
    check('切到只看网格后网格可见（Alt+H 已清开关）', bm.visible_get() is True,
          f'visible={bm.visible_get()}')

    # ---- 5) 大纲眼睛与 H 是同一个开关
    HS.set_object_hidden(m, True)
    check('大纲眼睛关掉：不可见', m.visible_get() is False)
    check('大纲眼睛关掉：标记就位', HS.object_hidden(m) is True)
    m.hide_set(False)                    # 用户按 Alt+H
    HS.capture_user_hide()
    check('Alt+H 会同时打开大纲眼睛的开关', HS.object_hidden(m) is False,
          str(m.get(HS.OBJ_HIDDEN)))

    # ---- 6) 曲线对象同样适用
    c = mkcurve('h.curve')
    HS.move_object_to_group(c, 'H键测试组')
    HS.tag_object(c, HS.T_CURVE, 'H键测试组')
    HS.prime_user_hide()
    HS.apply_view_mode('MESH')
    c.hide_set(True)
    HS.capture_user_hide()
    check('曲线 H 也被捕获', HS.object_hidden(c) is True)
    HS.apply_view_mode('MESH')
    HS.apply_view_mode('MESH')
    check('曲线 H 后切模式不被点亮', c.visible_get() is False,
          f'visible={c.visible_get()}')

    # ---- 7) 散落对象（不归插件管）不被捕获
    loose = mk('h.loose')
    loose.hide_set(True)
    HS.capture_user_hide()
    check('未收纳的散落对象不被捕获', loose.get(HS.OBJ_HIDDEN) is None,
          str(loose.get(HS.OBJ_HIDDEN)))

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
    with open(os.path.join(ROOT, '_test_h_alt_h.txt'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(L))
