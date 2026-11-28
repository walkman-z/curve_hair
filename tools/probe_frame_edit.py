"""GUI 真实环境验证帧编辑器调起（background 下 INVOKE_DEFAULT 永远 PASS_THROUGH，
modal 调起只能在 GUI 里验）。开一个窗口自动跑：建轮廓→打开面板→等 auto 探针调起
→报告 STATE 状态→截图退出。运行后看控制台 FRAME_PROBE 输出。"""
import os
import sys

import bpy

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'src'))
import curve_hair
curve_hair.register()


def P(tag, *a):
    print(f'FRAME_PROBE::{tag}', *a, flush=True)


def _step(timing):
    """把动作排进未来帧（GUI 有事件循环，timer 可用）"""
    bpy.app.timers.register(timing, first_interval=timing.delay)


def after(delay):
    def deco(fn):
        fn.delay = delay
        bpy.app.timers.register(fn, first_interval=delay)
        return fn
    return deco


@after(0.5)
def _make_profile():
    bpy.ops.curve_hair.item_new(ptype='profile')
    P('profile_created', bpy.context.view_layer.objects.active.name)


@after(1.0)
def _open_panel():
    area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    with bpy.context.temp_override(area=area, region=region):
        r = bpy.ops.curve_hair.profile_edit_window()
    P('panel_open', r)


@after(2.5)
def _check_state():
    from curve_hair import profile_frame as PF
    op = PF.STATE.get('op')
    P('editor_running', op is not None)
    if op is not None:
        P('editor_prof', op.prof.name)
        P('editor_area', op._area_ptr)
    # 再等几帧探针跑
    bpy.app.timers.register(_final, first_interval=2.0)


def _final():
    from curve_hair import profile_frame as PF
    op = PF.STATE.get('op')
    P('editor_running_final', op is not None)
    if op is None:
        # 手动调起再试一次记录报错
        try:
            area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
            region = next(r for r in area.regions if r.type == 'WINDOW')
            with bpy.context.temp_override(area=area, region=region):
                r = bpy.ops.curve_hair.profile_frame_edit('INVOKE_DEFAULT')
            P('manual_invoke', r, 'editor_now', PF.STATE.get('op') is not None)
        except Exception as e:
            P('manual_invoke_error', repr(e)[:120])
    P('DONE')
    bpy.ops.wm.quit_blender()
