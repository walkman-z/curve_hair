"""全流程 GUI 探针 v2：逐步模拟用户操作（新建→打开面板→等待→检查 modal/事件/Esc），
并检测双 modal、异常与事件路由。结果写 _probe_result2.txt。
用法: "D:/SOFTWEAR/blender-5.2-stock/blender.exe" --python tools/probe_flow2.py
"""
import os
import sys

import bpy

bpy.ops.preferences.addon_enable(module='bl_ext.user_default.curve_hair')

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
OUT = os.path.join(ROOT, '_probe_result2.txt')
LOG = []


def P(tag, *a):
    line = ' '.join(str(x) for x in (tag,) + a)
    LOG.append(line)
    print('FLOW2::' + line, flush=True)


def after(delay):
    def deco(fn):
        fn.delay = delay
        bpy.app.timers.register(fn, first_interval=delay)
        return fn
    return deco


@after(0.8)
def _new_profile():
    r = bpy.ops.curve_hair.item_new(ptype='profile')
    prof = bpy.context.view_layer.objects.active
    P('1_new_profile', r, prof.name if prof else None)


@after(1.6)
def _open_panel():
    area = next((a for a in bpy.context.screen.areas if a.type == 'VIEW_3D'), None)
    region = next(r for r in area.regions if r.type == 'WINDOW')
    with bpy.context.temp_override(area=area, region=region):
        r = bpy.ops.curve_hair.profile_edit_window()
    P('2_open_panel', r)
    # 面板布局: 记录当前 VIEW_3D areas 数量与尺寸
    areas = [a for a in bpy.context.screen.areas if a.type == 'VIEW_3D']
    P('2b_view3d_areas', len(areas), [(int(a.width), int(a.height)) for a in areas])


@after(3.2)
def _inspect():
    from bl_ext.user_default.curve_hair import profile_frame as PF
    op = PF.STATE.get('op')
    P('3_editor_state', 'running' if op else 'dead')
    if op is not None:
        try:
            P('3b_area_ptr', op._area_ptr)
            # 该指针对应哪个面板?
            for w in bpy.context.window_manager.windows:
                for a in w.screen.areas:
                    if str(a.as_pointer()) == op._area_ptr:
                        P('3c_bound_area', int(a.width), int(a.height), 'x=', int(a.x))
            # 轮廓点数(ensure_poly 之后)
            P('3d_points', [len(s.points) for s in op.prof.data.splines])
        except Exception as e:
            P('3e_err', repr(e)[:100])
    # Blender 层面: 挂着的 modal 算子有几个(查别的扩展抢事件!)
    mods = []
    for w in bpy.context.window_manager.windows:
        try:
            mods += [o.bl_idname for o in w.modal_operators]
        except Exception:
            pass
    P('3f_modal_operators', len(mods), mods[:6])
    # wm 指针键
    wm = bpy.context.window_manager
    P('3g_wm_keys', bool(wm.get('hc_profile_area_ptr')), bool(wm.get('hc_profile_area_win')))
    bpy.app.timers.register(_try_event, first_interval=1.2)


def _try_event():
    # 直接给 modal 发一个 Esc 事件(模拟按键) — 用 event_simulate 不可用,
    # 改为调用 op.modal 一次(手工构造 Esc) 看行为
    from bl_ext.user_default.curve_hair import profile_frame as PF
    op = PF.STATE.get('op')

    class E:
        type = 'ESC'
        value = 'PRESS'
        mouse_region_x = 0
        mouse_region_y = 0
        shift = False
        ctrl = False
    if op is None:
        P('4_no_editor_to_test')
    else:
        try:
            r = op.modal(bpy.context, E())
            P('4_esc_result', r)
        except Exception as e:
            P('4_esc_error', repr(e)[:120])
    P('5_after_esc_state', 'running' if PF.STATE.get('op') else 'dead')
    _end()


def _end():
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write(chr(10).join(LOG))
    P('result_written', OUT)
    bpy.ops.wm.quit_blender()
